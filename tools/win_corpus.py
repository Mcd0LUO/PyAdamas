#!/usr/bin/env python3
"""Full-corpus acceptance runner for native Windows (Win64).

Builds with the local pyadamas.exe using --target=win64, runs the PE directly, and
compares merged stdout/stderr (CRLF normalized to LF) against `# --- expect ---` and
built-in nqueens expectations, using the same select_cases set as Linux
tools/selfhost_standalone.py (tests/run plus the 10 fixed EXTRA cases).
Differences from Linux --merge must stay explicit: posix-only, requires-openblas
(without --with-openblas), requires-curl (without --with-curl), and requires-symlink
when the process lacks symlink privilege are recorded as state="skipped" with a reason,
never as passed. ALLOWED_SKIP_REASONS fixes the allowed reasons; verify_report rejects
undeclared skip reasons, count mismatches, or compiler/runtime hash drift.
Native Windows hosts only; does not replace the Linux --merge gate.
"""
import argparse
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import selfhost_standalone as corpus  # noqa: E402
import win_fastcc  # noqa: E402

matrix = corpus.matrix
ROOT = corpus.ROOT
_COMMON_WIN_LIBS = win_fastcc._COMMON_WIN_LIBS
_find_rust_lld = win_fastcc._find_rust_lld
prepare_fast_cc = win_fastcc.prepare_fast_cc
ALLOWED_SKIP_REASONS = frozenset({
    "posix-only", "requires-openblas", "requires-curl", "symlink-privilege",
})


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tags_of(src: Path) -> list[str]:
    head = src.read_text(encoding="utf-8", errors="replace").splitlines()[:8]
    return [ln[len("# pyadamas:"):].strip() for ln in head if ln.startswith("# pyadamas:")]


def skip_reason(tags: list[str], symlink_ok: bool,
                with_openblas: bool = False, with_curl: bool = False) -> str:
    if "posix-only" in tags:
        return "posix-only"
    if "requires-openblas" in tags and not with_openblas:
        return "requires-openblas"
    if "requires-curl" in tags and not with_curl:
        return "requires-curl"
    if "requires-symlink" in tags and not symlink_ok:
        return "symlink-privilege"
    return ""


def can_symlink() -> bool:
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        target_file = d / "target.txt"
        target_file.write_text("x", encoding="utf-8")
        target_dir = d / "target_dir"
        target_dir.mkdir()
        try:
            os.symlink(target_file, d / "link.txt")
            os.symlink(target_dir, d / "link_dir", target_is_directory=True)
            return True
        except OSError:
            return False


def make_tests_link(work: Path) -> None:
    # Expose tests/ and README.md in the cwd via directory junctions (prefer _winapi.CreateJunction to avoid spawning cmd.exe).
    link = work / "tests"
    target = ROOT / "tests"
    try:
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    except Exception:
        rc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
        ).returncode
        if rc != 0 and not link.exists():
            os.symlink(str(target), str(link), target_is_directory=True)
    shutil.copyfile(ROOT / "README.md", work / "README.md")


def expected_for(src: Path) -> bytes:
    want = "14200\n" if src == corpus.QUEENS else matrix.expected_stdout(str(src))
    if want is None:
        raise ValueError(f"missing expectation: {src}")
    return want.encode("utf-8")


def clean_base_env(work: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYADAMAS_")}
    env.update(LC_ALL="C", TZ="CST-8", TMPDIR=str(work), TEMP=str(work), TMP=str(work))
    return env


_BUNDLE_EXCLUDE = tuple(re.compile(p) for p in (
    r"sys\.argv", r"(?<!\.)__name__", r"__file__", r"__package__", r"__main__",
    r"\bglobals\s*\(", r"\blocals\s*\(", r"\bvars\s*\(", r"\bdir\s*\(",
    r"\btraceback\b", r"\binspect\b", r"\bpickle\b", r"sys\.modules",
    r"\bcimport\b", r"sys\.exit", r"__getframe|_current_frames",
    r"\bimportlib\b", r"\bbuiltins\b", r"__dict__", r"__class__",
))
_BUNDLE_HEAVY = ("zipfile", "tarfile", "pathlib", "shutil", "tempfile", "argparse",
                 "subprocess", "urllib", "glob", "gzip", "email", "http", "dataclasses",
                 "typing")
_TOP_BYTES_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\s*:\s*[^=]+)?\s*=\s*b(['\"])(.*?)\2")
_NONASCII_BYTE_ESC = re.compile(r"\\x[89a-fA-F][0-9a-fA-F]")


def bundle_eligible(src: Path) -> bool:
    try:
        text = src.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    if any(rx.search(text) for rx in _BUNDLE_EXCLUDE):
        return False
    for line in text.splitlines():
        if not line or line[0].isspace():
            continue
        m = _TOP_BYTES_ASSIGN.match(line)
        if m:
            inner = m.group(3)
            if any(ord(c) >= 128 for c in inner) or _NONASCII_BYTE_ESC.search(inner):
                return False
    want = matrix.expected_stdout(str(src))
    if want is None or "__main__" in want:
        return False
    return True


def _case_weight(src: Path) -> int:
    try:
        text = src.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0
    weight = len(text)
    for mod in _BUNDLE_HEAVY:
        if f"import {mod}" in text or f"from {mod} " in text:
            weight += 12000
    return weight


def _build_env(args, base_env: dict[str, str], extra: dict[str, str], modcache: Path) -> dict[str, str]:
    fast_env = win_fastcc.fastcc_env(getattr(args, "fast_cc", None))
    return dict(
        base_env,
        **extra,
        PYADAMAS_WIN64_RT=str(args.runtime),
        PYADAMAS_STDLIB_DIR=str(ROOT / "stdlib"),
        PYADAMAS_MODCACHE=str(modcache),
        PYADAMAS_NO_FALLBACK="1",
        PYADAMAS_GC_THRESHOLD_MB="256",
        **fast_env,
    )


def _cache_dir(cache_root: Path, opt: int, extra: dict[str, str]) -> Path:
    env_hash = hashlib.sha256(
        repr(sorted((k, v) for k, v in extra.items())).encode("utf-8")
    ).hexdigest()[:16]
    modcache = cache_root / f"opt{opt}" / env_hash
    modcache.mkdir(parents=True, exist_ok=True)
    return modcache


def run_one(task) -> dict:
    src, opt, args, cache_root, compiler_sha = task
    tags = tags_of(src)
    extra, flags = matrix.case_env(str(src))
    row = {"file": src.name, "opt": opt, "tags": tags, "flags": flags}
    with tempfile.TemporaryDirectory(prefix="case-", dir=args.work_dir,
                                     ignore_cleanup_errors=True) as td:
        work = Path(td)
        exe = work / "case.exe"
        base_env = clean_base_env(work)
        modcache = _cache_dir(cache_root, opt, extra)
        build_env = _build_env(args, base_env, extra, modcache)
        cmd = [str(args.compiler), "build", "--target=win64", f"-O{opt}", "-o", str(exe), str(src)]
        rc, _, err, build_ms, timed = matrix.run_cmd(cmd, args.compile_timeout, str(ROOT), build_env)
        row["build_ms"] = build_ms
        if timed:
            return dict(row, state="build_timeout", rc=rc, detail="compile timeout")
        if rc != 0:
            return dict(row, state="build_error", rc=rc, detail=err[-900:])
        if not exe.is_file():
            return dict(row, state="build_error", rc=1, detail="missing executable")
        with exe.open("rb") as f:
            if f.read(2) != b"MZ":
                return dict(row, state="build_error", rc=1, detail="not a PE executable")

        run_dir = work / "run"
        run_dir.mkdir()
        try:
            make_tests_link(run_dir)
        except OSError as exc:
            return dict(row, state="runtime_error", rc=1, detail=f"workspace setup failed: {exc}")
        run_env = dict(base_env, **extra)
        with corpus.execution_guard(src):
            rrc, out, rerr, run_ms, truncated, rtimed = matrix.run_prog(
                str(exe), str(run_dir), run_env, args.timeout, merge_stderr=True,
            )
        row["run_ms"] = run_ms
        row["rc"] = rrc
        if rtimed or truncated or rrc != 0:
            detail = (out + b"\n[stderr]\n" + rerr.encode("utf-8", "replace")).decode("utf-8", "replace")
            state = "timeout" if rtimed else "runtime_error"
            return dict(row, state=state, detail=detail[-1200:])
        want_raw = expected_for(src)
        want = want_raw.replace(b"\r\n", b"\n")
        actual = out.replace(b"\r\n", b"\n")
        if actual != want:
            return dict(row, state="mismatch", detail=corpus.first_diff(want, actual))
        row["raw_lf_exact"] = out == want_raw
        return dict(row, state="ok", detail="")


def _run_bundle_members(exe: Path, bdir: Path, mapping: list[tuple], opt: int, args,
                        cache_root: Path, compiler_sha: str, build_ms: float,
                        bundle_tag: str) -> list[dict]:
    rows: list[dict] = []
    share_ms = round(build_ms / max(1, len(mapping)), 2)
    for idx, (src, extra, flags) in enumerate(mapping):
        row = {
            "file": src.name, "opt": opt, "tags": tags_of(src), "flags": flags,
            "build_ms": share_ms, "bundle": bundle_tag,
        }
        cdir = bdir / f"c{idx}"
        cdir.mkdir()
        run_dir = cdir / "run"
        run_dir.mkdir()
        try:
            make_tests_link(run_dir)
        except OSError as exc:
            rows.append(dict(row, state="runtime_error", rc=1,
                             detail=f"workspace setup failed: {exc}"))
            continue
        run_env = dict(clean_base_env(cdir), **extra, PA_BUNDLE_CASE=src.name)
        with corpus.execution_guard(src):
            rrc, out, rerr, run_ms, truncated, rtimed = matrix.run_prog(
                str(exe), str(run_dir), run_env, args.timeout, merge_stderr=True,
            )
        row["run_ms"] = run_ms
        row["rc"] = rrc
        ok = False
        if not (rtimed or truncated or rrc != 0):
            want_raw = expected_for(src)
            if out.replace(b"\r\n", b"\n") == want_raw.replace(b"\r\n", b"\n"):
                row["raw_lf_exact"] = out == want_raw
                rows.append(dict(row, state="ok", detail=""))
                ok = True
        if ok:
            continue
        # Bundles are an acceleration layer only; re-verify any failed member standalone.
        fb = run_one((src, opt, args, cache_root, compiler_sha))
        if fb.get("state") == "ok":
            fb["bundle_fallback"] = True
        rows.append(fb)
    return rows


def run_bundle(task):
    bundle_id, members, opt, args, cache_root, compiler_sha = task
    extra0 = members[0][1]
    with tempfile.TemporaryDirectory(prefix=f"bundle-{bundle_id}-", dir=args.work_dir,
                                     ignore_cleanup_errors=True) as td:
        bdir = Path(td)
        build_work = bdir / "build"
        build_work.mkdir()
        lines = [
            "import os\n",
            'key = os.getenv("PA_BUNDLE_CASE", "")\n',
            'os.environ.pop("PA_BUNDLE_CASE", "")\n',
        ]
        mapping = []
        for i, (src, extra, flags) in enumerate(members):
            mod = f"case_{bundle_id}_{i}"
            dst = bdir / (mod + ".py")
            shutil.copyfile(src, dst)
            kw = "if" if i == 0 else "elif"
            lines.append(f"{kw} key == {json.dumps(src.name)}:\n    import {mod}\n")
            mapping.append((src, extra, flags))
        main_py = bdir / "main.py"
        main_py.write_text("".join(lines), encoding="utf-8")
        exe = bdir / "bundle.exe"
        modcache = _cache_dir(cache_root, opt, extra0)
        build_env = _build_env(args, clean_base_env(build_work), extra0, modcache)
        cmd = [str(args.compiler), "build", "--target=win64", f"-O{opt}", "-o", str(exe), str(main_py)]
        bundle_timeout = max(args.compile_timeout, args.compile_timeout * len(members) // 16)
        rc, _, err, build_ms, timed = matrix.run_cmd(cmd, bundle_timeout, str(ROOT), build_env)
        if timed or rc != 0 or not exe.is_file():
            tail = err[-300:].replace("\n", " ")
            print(f"win_corpus bundle {bundle_id} compile failed (rc={rc}); fallback {len(members)} cases: {tail}",
                  flush=True)
            return ("fallback",
                    [(src, opt, args, cache_root, compiler_sha) for src, _, _ in members])
        return _run_bundle_members(exe, bdir, mapping, opt, args, cache_root, compiler_sha,
                                   build_ms, f"b{bundle_id}")


def verify_report(report: dict, compiler_sha: str, rt_sha: str, opt: int,
                  expected_files: list[str] | None = None) -> None:
    if not isinstance(report, dict) or report.get("host") != "windows":
        raise ValueError("invalid Windows corpus report")
    if report.get("compiler_sha256") != compiler_sha or report.get("runtime_sha256") != rt_sha:
        raise ValueError("compiler or runtime sha256 mismatch")
    if type(report.get("opt")) is not int or report["opt"] != opt or report.get("target") != "x86_64-win64":
        raise ValueError("wrong opt or target in report")
    cases = report.get("cases")
    if not isinstance(cases, list) or type(report.get("selected")) is not int or report["selected"] != len(cases):
        raise ValueError("selected count does not match cases list")
    names = set()
    totals = Counter()
    reasons = Counter()
    for row in cases:
        if not isinstance(row, dict):
            raise ValueError("invalid case row")
        name = row.get("file")
        if not isinstance(name, str) or not name or name in names:
            raise ValueError("missing or duplicate case file")
        names.add(name)
        if type(row.get("opt")) is not int or row["opt"] != opt:
            raise ValueError(f"{name}: wrong opt")
        state = row.get("state")
        if state == "ok":
            if type(row.get("rc")) is not int or row["rc"] != 0 or "reason" in row:
                raise ValueError(f"{name}: invalid success evidence")
        elif state == "skipped":
            reason = row.get("reason")
            if not isinstance(reason, str) or reason not in ALLOWED_SKIP_REASONS or "rc" in row:
                raise ValueError(f"{name}: invalid skip evidence")
            tags = row.get("tags")
            required_tag = "requires-symlink" if reason == "symlink-privilege" else reason
            if not isinstance(tags, list) or required_tag not in tags:
                raise ValueError(f"{name}: skip reason not supported by tags")
            if reason == "symlink-privilege" and report.get("symlink_ok") is not False:
                raise ValueError(f"{name}: inconsistent symlink privilege")
            reasons[reason] += 1
        else:
            raise ValueError(f"{name}: unexpected state {state!r}")
        totals[state] += 1
    for field, counts in (("totals", totals), ("skipped_by_reason", reasons)):
        declared = report.get(field)
        if (not isinstance(declared, dict) or any(type(n) is not int for n in declared.values())
                or declared != dict(counts)):
            raise ValueError(f"{field} does not match case rows")
    if type(report.get("runnable")) is not int or report["runnable"] != totals["ok"]:
        raise ValueError("runnable count mismatch")
    if expected_files is not None and sorted(names) != sorted(expected_files):
        raise ValueError("corpus membership does not match full selection")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--compiler", type=Path, default=ROOT / "build/win/pyadamas.exe")
    ap.add_argument("--runtime", type=Path, help="默认取编译器同目录 rt_win64_full.a")
    ap.add_argument("--opt", type=int, choices=(0, 2, 3), default=2)
    ap.add_argument("--jobs", type=int, default=min(16, os.cpu_count() or 4))
    ap.add_argument("--timeout", type=int, default=30)
    ap.add_argument("--compile-timeout", type=int, default=180)
    ap.add_argument("--subset", choices=("micro", "smoke"))
    ap.add_argument("--core", action="store_true",
                    help="只跑 REQUIRED+EXTRA 核心集（与 Linux --merge 同口径），不替代 --win64 全量验收")
    ap.add_argument("--case", action="append", default=[])
    ap.add_argument("--with-openblas", action="store_true")
    ap.add_argument("--with-curl", action="store_true")
    ap.add_argument("--work", type=Path, help="临时工作目录根（默认系统临时目录）")
    ap.add_argument("--modcache", type=Path, help="可选的当次共享模块缓存根（同编译器 sha256 内复用）")
    ap.add_argument("--fast-cc", type=str, help="可选的预构建 fastcc.exe 路径（跳过缓存探测）")
    ap.add_argument("--json", type=Path, help="报告输出路径")
    ap.add_argument("--no-bundle", action="store_true",
                    help="禁用模块合并，逐例独立编译链接")
    ap.add_argument("--bundle-size", type=int, default=32,
                    help="每个模块 bundle 的目标用例数（默认 32）")
    args = ap.parse_args(argv)
    if args.jobs < 1 or args.timeout < 1 or args.compile_timeout < 1:
        ap.error("--jobs/--timeout/--compile-timeout must be positive")
    if args.bundle_size < 2:
        ap.error("--bundle-size must be >= 2")
    if args.core and (args.subset or args.case):
        ap.error("--core cannot be combined with --subset or --case")
    if os.name != "nt":
        raise SystemExit("win_corpus.py 仅用于原生 Windows 宿主；Linux 请用 bash tools/checkall.sh")

    args.compiler = args.compiler.resolve(strict=True)
    args.runtime = (args.runtime or (args.compiler.parent / "rt_win64_full.a")).resolve(strict=True)
    full = not args.core and not args.subset and not args.case
    try:
        paths = corpus.select_cases(full=full, subset=args.subset, names=args.case)
    except ValueError as exc:
        ap.error(str(exc))

    symlink_ok = can_symlink()
    runnable, skipped = [], []
    for src in paths:
        reason = skip_reason(tags_of(src), symlink_ok, args.with_openblas, args.with_curl)
        if reason:
            skipped.append({"file": src.name, "opt": args.opt, "state": "skipped",
                            "reason": reason, "tags": tags_of(src), "detail": ""})
        else:
            runnable.append(src)

    if args.work is not None:
        args.work = args.work.resolve()
        args.work.mkdir(parents=True, exist_ok=True)
    cache_tmp = None
    if args.modcache is not None:
        cache_root = args.modcache.resolve()
        cache_root.mkdir(parents=True, exist_ok=True)
    else:
        cache_tmp = tempfile.TemporaryDirectory(prefix="pa-wincache-", dir=str(args.work) if args.work else None,
                                                ignore_cleanup_errors=True)
        cache_root = Path(cache_tmp.name)
    work_tmp = tempfile.TemporaryDirectory(prefix="pa-winwork-", dir=str(args.work) if args.work else None,
                                           ignore_cleanup_errors=True)
    args.work_dir = work_tmp.name
    # Absolute /tmp fixture paths resolve on the child process working drive.
    Path(args.work_dir).resolve().parents[-1].joinpath("tmp").mkdir(exist_ok=True)
    if args.fast_cc and os.path.isfile(args.fast_cc):
        args.fast_cc = str(Path(args.fast_cc).resolve())
    else:
        args.fast_cc = win_fastcc.prepare_fast_cc()
    compiler_sha = sha256_file(args.compiler)
    rt_sha = sha256_file(args.runtime)

    single_srcs: list[Path] = []
    grouped: dict[tuple, list[tuple]] = {}
    if args.no_bundle:
        single_srcs = list(runnable)
    else:
        for src in runnable:
            if not bundle_eligible(src):
                single_srcs.append(src)
                continue
            extra, flags = matrix.case_env(str(src))
            key = tuple(sorted(extra.items()))
            grouped.setdefault(key, []).append((src, extra, flags))

    bundle_tasks = []
    bundle_id = 0
    for _env_key, items in sorted(grouped.items()):
        if len(items) < 2:
            single_srcs.extend(src for src, _, _ in items)
            continue
        # Pack small env groups into one bundle instead of fragmenting them into
        # jobs tiny 1-2 case builds; only enforce args.jobs-way split on large groups.
        k = (len(items) + args.bundle_size - 1) // args.bundle_size
        if len(items) >= args.jobs * 4:
            k = max(args.jobs, k)
        k = min(k, len(items))
        buckets: list[list[tuple]] = [[] for _ in range(k)]
        loads = [0] * k
        weighted = sorted(
            ((_case_weight(src), i, item) for i, item in enumerate(items)),
            key=lambda t: (-t[0], t[1]),
        )
        for w, _, item in weighted:
            j = min(range(k), key=lambda t: (loads[t], t))
            buckets[j].append(item)
            loads[j] += w
        for bucket in buckets:
            if not bucket:
                continue
            bucket.sort(key=lambda it: it[0].name)
            bundle_tasks.append((bundle_id, bucket, args.opt, args, cache_root, compiler_sha))
            bundle_id += 1
    tasks: list[tuple] = [("bundle", t) for t in bundle_tasks]
    for src in sorted(single_srcs, key=corpus.cost, reverse=True):
        tasks.append(("single", (src, args.opt, args, cache_root, compiler_sha)))

    def execute(task):
        kind, payload = task
        if kind == "bundle":
            return run_bundle(payload)
        return [run_one(payload)]

    total_runnable = len(runnable)
    rows = list(skipped)
    done = 0
    try:
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = {pool.submit(execute, t) for t in tasks}
            while futures:
                done_set, futures = wait(futures, return_when=FIRST_COMPLETED)
                for fut in done_set:
                    result = fut.result()
                    if isinstance(result, tuple) and result and result[0] == "fallback":
                        for payload in result[1]:
                            futures.add(pool.submit(execute, ("single", payload)))
                        continue
                    for row in result:
                        rows.append(row)
                        done += 1
                        if row["state"] != "ok":
                            print(json.dumps({"file": row["file"], "state": row["state"], "rc": row.get("rc"),
                                              "detail": row.get("detail", "")[:600]}, ensure_ascii=True), flush=True)
                        elif done % 50 == 0 or done == total_runnable:
                            print(f"win_corpus progress: {done}/{total_runnable} runnable "
                                  f"(opt={args.opt})", flush=True)
    finally:
        work_tmp.cleanup()
        if cache_tmp is not None:
            cache_tmp.cleanup()

    rows.sort(key=lambda r: (r["file"], r["opt"]))
    totals = dict(Counter(r["state"] for r in rows))
    by_reason = dict(Counter(r["reason"] for r in skipped))
    report = dict(
        host="windows", target="x86_64-win64", opt=args.opt, jobs=args.jobs,
        compiler_sha256=compiler_sha, runtime_sha256=rt_sha, symlink_ok=symlink_ok,
        selected=len(rows), runnable=len(runnable), bundles=len(bundle_tasks),
        totals=totals, skipped_by_reason=by_reason, cases=rows,
    )
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=args.json.parent, encoding="utf-8", delete=False) as tf:
            tf.write(text)
        os.replace(tf.name, args.json)
    failed = report["selected"] - totals.get("ok", 0) - totals.get("skipped", 0)
    print(
        f"win_corpus: opt=O{args.opt} target=x86_64-win64 selected={report['selected']} "
        f"ok={totals.get('ok', 0)} skipped={totals.get('skipped', 0)} failed={failed} "
        f"skipped_by_reason={by_reason}",
        flush=True,
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
