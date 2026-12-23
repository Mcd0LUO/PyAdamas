#!/usr/bin/env python3
"""原生 Windows Win64 全量语料验收器。

用本机 pyadamas.exe 以 --target=win64 编译并直接运行 PE，stdout/stderr 合并输出
（CRLF 归一化为 LF 后）对照 `# --- expect ---` 与内置 nqueens 期望值，与 Linux
`selfhost_standalone.py` 使用同一 `select_cases` 全集（默认 874 个 tests/run + 10 个 EXTRA）。

与 Linux `--merge` 的口径差异必须显式可见：
- `posix-only`、`requires-openblas`（未加 --with-openblas）、`requires-curl`
  （未加 --with-curl）以及探测到当前进程无符号链接权限时的 `requires-symlink`
  用例记为 `state="skipped"` 并写明 `reason`，不伪装成已测通过。
- 允许的跳过原因集合由 `ALLOWED_SKIP_REASONS` 固定，`verify_report` 拒绝任何
  未声明跳过原因、数量不符或编译器/运行库哈希漂移的报告。

本工具只用于原生 Windows 宿主，不替代 Linux `--merge` 闸门。
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import selfhost_standalone as corpus  # noqa: E402

matrix = corpus.matrix
ROOT = corpus.ROOT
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
    # 与 Linux run_lane 一致：工作目录提供 tests/ 与 README.md 供相对路径用例读取。
    # Windows 目录 junction 不需要管理员/开发者模式权限。
    link = work / "tests"
    target = ROOT / "tests"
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


def run_one(task) -> dict:
    src, opt, args, cache_root, compiler_sha = task
    tags = tags_of(src)
    extra, flags = matrix.case_env(str(src))
    row = {"file": src.name, "opt": opt, "tags": tags, "flags": flags}
    with tempfile.TemporaryDirectory(prefix="case-", dir=args.work_dir) as td:
        work = Path(td)
        exe = work / "case.exe"
        base_env = clean_base_env(work)
        env_hash = hashlib.sha256(
            repr(sorted((k, v) for k, v in extra.items())).encode("utf-8")
        ).hexdigest()[:16]
        modcache = cache_root / f"opt{opt}" / env_hash
        modcache.mkdir(parents=True, exist_ok=True)
        build_env = dict(
            base_env,
            **extra,
            PYADAMAS_WIN64_RT=str(args.runtime),
            PYADAMAS_STDLIB_DIR=str(ROOT / "stdlib"),
            PYADAMAS_MODCACHE=str(modcache),
            PYADAMAS_NO_FALLBACK="1",
        )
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
        want = expected_for(src).replace(b"\r\n", b"\n")
        actual = out.replace(b"\r\n", b"\n")
        if actual != want:
            return dict(row, state="mismatch", detail=corpus.first_diff(want, actual))
        row["raw_lf_exact"] = out == expected_for(src)
        return dict(row, state="ok", detail="")


def verify_report(report: dict, compiler_sha: str, rt_sha: str, opt: int,
                  expected_files: list[str] | None = None) -> None:
    if report.get("compiler_sha256") != compiler_sha or report.get("runtime_sha256") != rt_sha:
        raise ValueError("compiler or runtime sha256 mismatch")
    if report.get("opt") != opt or report.get("target") != "x86_64-win64":
        raise ValueError("wrong opt or target in report")
    totals = report.get("totals") or {}
    bad_states = set(totals) - {"ok", "skipped"}
    if bad_states:
        raise ValueError(f"non-ok states present: {sorted(bad_states)}")
    selected = report.get("selected")
    cases = report.get("cases") or []
    if not isinstance(selected, int) or selected != len(cases):
        raise ValueError("selected count does not match cases list")
    if totals.get("ok", 0) + totals.get("skipped", 0) != selected:
        raise ValueError("totals do not add up to selected")
    skipped = [r for r in cases if r.get("state") == "skipped"]
    if len(skipped) != totals.get("skipped", 0):
        raise ValueError("skipped total mismatch")
    bad_reasons = {r.get("reason", "") for r in skipped} - ALLOWED_SKIP_REASONS
    if bad_reasons:
        raise ValueError(f"unexpected skip reasons: {sorted(bad_reasons)}")
    if expected_files is not None:
        if sorted(r.get("file", "") for r in cases) != sorted(expected_files):
            raise ValueError("corpus membership does not match full selection")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--compiler", type=Path, default=ROOT / "build/win/pyadamas.exe")
    ap.add_argument("--runtime", type=Path, help="默认取编译器同目录 rt_win64_full.a")
    ap.add_argument("--opt", type=int, choices=(0, 2, 3), default=2)
    ap.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 4))
    ap.add_argument("--timeout", type=int, default=30)
    ap.add_argument("--compile-timeout", type=int, default=180)
    ap.add_argument("--subset", choices=("micro", "smoke"))
    ap.add_argument("--case", action="append", default=[])
    ap.add_argument("--with-openblas", action="store_true")
    ap.add_argument("--with-curl", action="store_true")
    ap.add_argument("--work", type=Path, help="临时工作目录根（默认系统临时目录）")
    ap.add_argument("--json", type=Path, help="报告输出路径")
    args = ap.parse_args(argv)
    if args.jobs < 1 or args.timeout < 1 or args.compile_timeout < 1:
        ap.error("--jobs/--timeout/--compile-timeout must be positive")
    if os.name != "nt":
        raise SystemExit("win_corpus.py 仅用于原生 Windows 宿主；Linux 请用 bash tools/checkall.sh")

    args.compiler = args.compiler.resolve(strict=True)
    args.runtime = (args.runtime or (args.compiler.parent / "rt_win64_full.a")).resolve(strict=True)
    full = not args.subset and not args.case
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
    cache_tmp = tempfile.TemporaryDirectory(prefix="pa-wincache-", dir=str(args.work) if args.work else None)
    work_tmp = tempfile.TemporaryDirectory(prefix="pa-winwork-", dir=str(args.work) if args.work else None)
    cache_root = Path(cache_tmp.name)
    args.work_dir = work_tmp.name
    compiler_sha = sha256_file(args.compiler)
    rt_sha = sha256_file(args.runtime)

    tasks = [(src, args.opt, args, cache_root, compiler_sha)
             for src in sorted(runnable, key=corpus.cost, reverse=True)]
    rows = list(skipped)
    done = 0
    try:
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = [pool.submit(run_one, t) for t in tasks]
            for fut in as_completed(futures):
                row = fut.result()
                rows.append(row)
                done += 1
                if row["state"] != "ok":
                    print(json.dumps({"file": row["file"], "state": row["state"], "rc": row.get("rc"),
                                      "detail": row.get("detail", "")[:600]}, ensure_ascii=False), flush=True)
                elif done % 50 == 0 or done == len(tasks):
                    print(f"win_corpus progress: {done}/{len(tasks)} runnable (opt={args.opt})", flush=True)
    finally:
        work_tmp.cleanup()
        cache_tmp.cleanup()

    rows.sort(key=lambda r: (r["file"], r["opt"]))
    totals = dict(Counter(r["state"] for r in rows))
    by_reason = dict(Counter(r["reason"] for r in skipped))
    report = dict(
        host="windows", target="x86_64-win64", opt=args.opt, jobs=args.jobs,
        compiler_sha256=compiler_sha, runtime_sha256=rt_sha, symlink_ok=symlink_ok,
        selected=len(rows), runnable=len(runnable), totals=totals,
        skipped_by_reason=by_reason, cases=rows,
    )
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(text, encoding="utf-8")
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
