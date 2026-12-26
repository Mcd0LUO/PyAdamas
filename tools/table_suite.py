#!/usr/bin/env python3
"""P0 regression table runner (tests/p0/ + tests/table/manifest.json).

The manifest is an index: each case points to a source file under
tests/p0/<method>/<id>/main.py plus options and reject metadata. Run cases carry
their expect block in the source file. The runner merges cases by topic into a
few executables, runs each case in isolation, and emits results in a unified
JSON schema. `--check-manifest` validates the index against the files.
"""
import argparse
import ast
import base64
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
import selfhost_fallback_matrix as matrix  # noqa: E402
import win_fastcc  # noqa: E402

SCHEMA = "pyadamas-table-suite-v1"
REPORT_SCHEMA = "pyadamas-table-report-v1"
DEFAULT_MANIFEST = ROOT / "tests/table/manifest.json"
DEFAULT_COMPILER = ROOT / ("build/win/pyadamas.exe" if os.name == "nt" else "build/native/pyadamas")
ALLOWED_SKIP = {"posix-only", "requires-openblas", "requires-curl", "symlink-privilege",
                "legacy-drift"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_manifest(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != SCHEMA:
        raise ValueError(f"unsupported manifest schema: {data.get('schema')!r}")
    if not isinstance(data.get("cases"), dict):
        raise ValueError("manifest missing cases object")
    return data


def source_text(case: dict) -> str:
    if "source_text" in case:
        return case["source_text"]
    return (ROOT / case["source"]).read_text(encoding="utf-8")


def expected_bytes(case: dict) -> bytes:
    if "expect_b64" in case:
        return base64.b64decode(case["expect_b64"])
    if "expect" in case:
        return case["expect"].encode("utf-8")
    src = ROOT / case["source"]
    text = matrix.expected_stdout(str(src))
    if text is None:
        raise ValueError(f"{case.get('id', case['source'])}: missing expect block")
    return text.encode("utf-8")


def skip_reason(case: dict, symlink_ok: bool, with_openblas: bool, with_curl: bool) -> str:
    tags = case.get("tags") or []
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
        f = d / "t.txt"
        f.write_text("x", encoding="utf-8")
        try:
            os.symlink(f, d / "l.txt")
            return True
        except OSError:
            return False


def make_tests_link(work: Path) -> None:
    link = work / "tests"
    target = ROOT / "tests"
    try:
        if os.name == "nt":
            try:
                import _winapi
                _winapi.CreateJunction(str(target), str(link))
            except Exception:
                rc = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30).returncode
                if rc != 0 and not link.exists():
                    os.symlink(str(target), str(link), target_is_directory=True)
        else:
            os.symlink(str(target), str(link), target_is_directory=True)
    except OSError:
        pass
    try:
        shutil.copyfile(ROOT / "README.md", work / "README.md")
    except OSError:
        pass


def compiler_env(work: Path, runtime: Path | None, *, fast_cc: str | None = None,
                 modcache: Path | None = None) -> dict[str, str]:
    env = matrix.base_env()
    env["PYADAMAS_STDLIB_DIR"] = str(ROOT / "stdlib")
    env["PYADAMAS_NO_FALLBACK"] = "1"
    cache = modcache if modcache is not None else (work / "modcache")
    cache.mkdir(parents=True, exist_ok=True)
    env["PYADAMAS_MODCACHE"] = str(cache)
    if runtime is not None:
        if os.name == "nt":
            env["PYADAMAS_WIN64_RT"] = str(runtime)
        else:
            env["PYADAMAS_RT_O"] = str(runtime)
    if os.name == "nt" and fast_cc:
        env.update(win_fastcc.fastcc_env(fast_cc))
    return env


def build_command(compiler: Path, opt: str, src: Path, exe: Path) -> list[str]:
    cmd = [str(compiler), "build"]
    if os.name == "nt":
        cmd.append("--target=win64")
    cmd.extend([f"-O{opt}", "-o", str(exe), str(src)])
    return cmd


def write_modules(work: Path, modules: dict) -> None:
    for name, text in (modules or {}).items():
        (work / (name + ".py")).write_text(text, encoding="utf-8")


def run_process(argv, cwd, env, timeout, merge_stderr=False) -> tuple:
    """Return (rc, stdout_bytes, stderr_text, ms, timed_out)."""
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            argv, cwd=str(cwd), env=env, timeout=timeout,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if merge_stderr else subprocess.PIPE,
        )
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or b""
        err = "" if merge_stderr else (exc.stderr or b"").decode("utf-8", "replace")
        return 124, out, err, (time.perf_counter() - t0) * 1000.0, True
    dt = (time.perf_counter() - t0) * 1000.0
    if merge_stderr:
        return proc.returncode, proc.stdout or b"", "", dt, False
    return proc.returncode, proc.stdout or b"", (proc.stderr or b"").decode("utf-8", "replace"), dt, False


def transform_bundle_source(case: dict, index: int) -> str:
    src = source_text(case)
    if case.get("wrap") == "top_if":
        return transform_top_if_source(src, index)
    if not case.get("rename_top"):
        return src
    tree = ast.parse(src)
    names = {
        node.name for node in tree.body
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
    }
    mapping = {name: f"_b{index}_{name}" for name in names}

    class Renamer(ast.NodeTransformer):
        def visit_ClassDef(self, node):
            self.generic_visit(node)
            if node.name in mapping:
                node.name = mapping[node.name]
            return node

        def visit_FunctionDef(self, node):
            self.generic_visit(node)
            if node.name in mapping:
                node.name = mapping[node.name]
            return node

        def visit_AsyncFunctionDef(self, node):
            self.generic_visit(node)
            if node.name in mapping:
                node.name = mapping[node.name]
            return node

        def visit_Name(self, node):
            if node.id in mapping:
                node.id = mapping[node.id]
            return node

    tree = Renamer().visit(tree)
    ast.fix_missing_locations(tree)
    return ast.unparse(tree) + "\n"


def transform_top_if_source(src: str, index: int) -> str:
    tree = ast.parse(src)
    bound = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            bound.add(node.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                bound.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    raise ValueError("star import cannot be renamed")
                bound.add(alias.asname or alias.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bound.add(node.id)
    mapping = {name: f"_t{index}_{name}" for name in bound}

    class Renamer(ast.NodeTransformer):
        def visit_Import(self, node):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if alias.asname:
                    if alias.asname in mapping:
                        alias.asname = mapping[alias.asname]
                elif root in mapping:
                    alias.asname = mapping[root]
            return node

        def visit_ImportFrom(self, node):
            for alias in node.names:
                if alias.asname:
                    if alias.asname in mapping:
                        alias.asname = mapping[alias.asname]
                elif alias.name in mapping:
                    alias.asname = mapping[alias.name]
            return node

        def visit_Name(self, node):
            if node.id in mapping:
                node.id = mapping[node.id]
            return node

    tree = Renamer().visit(tree)
    ast.fix_missing_locations(tree)
    body = ast.unparse(tree).splitlines()
    out = []
    for ln in body:
        out.append(("    " + ln if ln.strip() else "") + "\n")
    return "".join(out)


def bundle_source_text(cases: list[dict]) -> str:
    if any(c.get("wrap") == "top_if" for c in cases):
        if not all(c.get("wrap") == "top_if" for c in cases):
            raise ValueError("cannot mix top_if and function bundle cases")
        lines = ["import sys\n", "key = sys.argv[1]\n"]
        for i, case in enumerate(cases):
            body = transform_top_if_source(source_text(case), i)
            lines.append(f"if key == {json.dumps(case['id'])}:\n")
            lines.append(body)
            lines.append("\n")
        return "".join(lines)
    lines = ["import sys\n"]
    dispatch = []
    for i, case in enumerate(cases):
        ident = f"_case_{i}"
        src = transform_bundle_source(case, i)
        # Strip the expected block after `# --- expect ---` to avoid blocking the function
        # body (the comments themselves are harmless, but keep artifacts clean).
        src_lines = src.splitlines()
        cut = len(src_lines)
        for j, ln in enumerate(src_lines):
            if ln.strip() == "# --- expect ---":
                cut = j
                break
        lines.append(f"def {ident}() -> None:\n")
        body_lines = src_lines[:cut]
        if not body_lines:
            body_lines = ["pass"]
        for ln in body_lines:
            lines.append(("    " + ln if ln.strip() else "") + "\n")
        lines.append("\n")
        dispatch.append((case["id"], ident))
    lines.append("def _table_dispatch() -> None:\n    key = sys.argv[1]\n")
    for case_id, ident in dispatch:
        lines.append(f"    if key == {json.dumps(case_id)}:\n        {ident}()\n        return\n")
    lines.append("    sys.exit(2)\n\n_table_dispatch()\n")
    return "".join(lines)


def compile_one(compiler, src_path, exe, opt, cenv, timeout) -> tuple:
    rc, _out, err, ms, timed = run_process(
        build_command(compiler, opt, src_path, exe), ROOT, cenv, timeout)
    return rc, err, ms, timed


def run_single_case(case: dict, opt: str, compiler: Path, runtime: Path | None,
                    work_root: Path, timeout: int, compile_timeout: int,
                    cenv: dict) -> list[dict]:
    rows = []
    suite = case["suite"]
    kind = case["kind"]
    cid = case["id"]
    tags = case.get("tags") or []
    if kind == "reject":
        with tempfile.TemporaryDirectory(prefix="table-rej-", dir=str(work_root)) as td:
            work = Path(td)
            if "source" in case:
                src_path = ROOT / case["source"]
            else:
                src_path = work / "negative.py"
                src_path.write_text(source_text(case), encoding="utf-8")
            write_modules(work, case.get("modules"))
            level = case.get("level", "-O0")
            mode = case.get("reject_mode", "check")
            if mode == "build_unsupported":
                cmd = [str(compiler), "build", level, "-o", str(work / "negative_bin"), str(src_path)]
                rc_env = cenv
            else:
                cmd = [str(compiler), "check", level, str(src_path)]
                rc_env = dict(cenv)
                if "source" in case:
                    extra, _flags = matrix.case_env(str(src_path))
                    rc_env.update(extra)
                else:
                    rc_env.update(case.get("env") or {})
            rc, _out, err, ms, timed = run_process(cmd, ROOT, rc_env, compile_timeout)
            state = "ok"
            detail = ""
            if timed:
                state, detail = "timeout", "reject check timeout"
            elif mode == "build_unsupported":
                if rc != 2:
                    state, detail = "wrong_rc", f"expected rc=2 got {rc}: {err[-600:]}"
                elif "Traceback (most recent call last)" in err:
                    state, detail = "traceback", err[-600:]
                elif "unsupported:" not in err:
                    state, detail = "missing_unsupported", err[-600:]
                else:
                    for needle in case.get("needles") or [case.get("expect", "")]:
                        if needle and needle not in err:
                            state, detail = "wrong_diagnostic", f"missing {needle!r}: {err[-600:]}"
                            break
            else:
                want = case.get("expect", "")
                first = next((ln for ln in err.splitlines() if ln.strip()), "")
                if rc == 0 or not want or want not in first:
                    state, detail = "missed_or_wrong", f"rc={rc} first={first!r} want={want!r}"
            rows.append({
                "id": cid, "suite": suite, "topic": case.get("topic", ""),
                "kind": "reject", "opt": level.lstrip("-O"), "tags": tags,
                "state": state, "rc": rc, "ms": round(ms, 2), "detail": detail,
            })
        return rows

    with tempfile.TemporaryDirectory(prefix="table-run-", dir=str(work_root)) as td:
        work = Path(td)
        if "source" in case:
            src_path = ROOT / case["source"]
        else:
            src_path = work / "main.py"
            src_path.write_text(source_text(case), encoding="utf-8")
        write_modules(work, case.get("modules"))
        exe = work / "case.exe"
        extra_env = {}
        if "source" in case:
            extra_env, _flags = matrix.case_env(str(src_path))
        compile_env = dict(cenv, **extra_env)
        rc, err, comp_ms, timed = compile_one(
            compiler, src_path, exe, opt, compile_env, compile_timeout)
        if timed:
            state, detail = "compile_timeout", "compile timeout"
        elif rc != 0:
            state, detail = "compile_error", err[-900:]
        else:
            run_dir = work / "run"
            run_dir.mkdir()
            if case.get("with_tests_link", suite in ("run", "fail")):
                make_tests_link(run_dir)
            env = matrix.base_env()
            env["TZ"] = "CST-8"
            env["TMPDIR"] = str(run_dir)
            env["TMP"] = str(run_dir)
            env["TEMP"] = str(run_dir)
            env.update(extra_env)
            if case.get("workers"):
                env["PYADAMAS_VT_M"] = str(case["workers"])
            merge = suite == "run"
            try:
                want = expected_bytes(case)
            except Exception as exc:  # manifest/expect errors are treated as failures
                want = b""
                err = str(exc)
            rrc, out, rerr, run_ms, rtimed = run_process(
                [str(exe)], run_dir, env, timeout, merge_stderr=merge)
            if rtimed:
                state, detail = "timeout", "run timeout"
            elif rrc != 0:
                state, detail = "runtime_error", (out + b"\n" + rerr.encode("utf-8", "replace")).decode("utf-8", "replace")[-800:]
            elif out.replace(b"\r\n", b"\n") != want.replace(b"\r\n", b"\n"):
                state = "mismatch"
                detail = matrix.first_diff(want, out) if hasattr(matrix, "first_diff") else f"expected {want[:120]!r} got {out[:120]!r}"
            else:
                state, detail = "ok", ""
            rc = rrc
            ms = comp_ms + run_ms
            rows.append({
                "id": cid, "suite": suite, "topic": case.get("topic", ""),
                "kind": "run", "opt": opt, "tags": tags,
                "state": state, "rc": rc, "ms": round(ms, 2), "detail": detail,
            })
            return rows
        rows.append({
            "id": cid, "suite": suite, "topic": case.get("topic", ""),
            "kind": "run", "opt": opt, "tags": tags,
            "state": state, "rc": rc, "ms": round(comp_ms, 2), "detail": detail,
        })
        return rows


def run_bundle(bundle_id: str, opt: str, cases: list[dict], compiler: Path,
               work_root: Path, timeout: int, compile_timeout: int,
               cenv: dict) -> list[dict]:
    with tempfile.TemporaryDirectory(prefix="table-bundle-", dir=str(work_root)) as td:
        work = Path(td)
        bundle_src = work / f"bundle_{bundle_id}.py"
        bundle_src.write_text(bundle_source_text(cases), encoding="utf-8")
        exe = work / f"bundle_{bundle_id}.exe"
        rc, err, comp_ms, timed = compile_one(
            compiler, bundle_src, exe, opt, cenv, compile_timeout)
        if timed or rc != 0:
            state = "compile_timeout" if timed else "compile_error"
            detail = "bundle compile timeout" if timed else err[-900:]
            return [{
                "id": c["id"], "suite": c["suite"], "topic": c.get("topic", bundle_id),
                "kind": "run", "opt": opt, "tags": c.get("tags") or [],
                "state": state, "rc": rc, "ms": round(comp_ms, 2), "detail": detail,
            } for c in cases]
        rows = []
        for c in cases:
            run_dir = work / ("run_" + re.sub(r"[^A-Za-z0-9_.-]", "_", c["id"]))
            run_dir.mkdir()
            env = matrix.base_env()
            env["TZ"] = "CST-8"
            env["TMPDIR"] = str(run_dir)
            env["TMP"] = str(run_dir)
            env["TEMP"] = str(run_dir)
            if "source" in c:
                extra, _flags = matrix.case_env(str(ROOT / c["source"]))
                env.update(extra)
            if c.get("workers"):
                env["PYADAMAS_VT_M"] = str(c["workers"])
            try:
                want = expected_bytes(c)
            except Exception as exc:
                want = b""
                err = str(exc)
            rrc, out, rerr, run_ms, rtimed = run_process(
                [str(exe), c["id"]], run_dir, env, timeout,
                merge_stderr=(c["suite"] == "run"))
            if rtimed:
                state, detail = "timeout", "run timeout"
            elif rrc != 0:
                state, detail = "runtime_error", (out + b"\n" + rerr.encode("utf-8", "replace")).decode("utf-8", "replace")[-800:]
            elif out.replace(b"\r\n", b"\n") != want.replace(b"\r\n", b"\n"):
                state = "mismatch"
                detail = f"expected {want[:200]!r} got {out[:200]!r}"
            else:
                state, detail = "ok", ""
            rows.append({
                "id": c["id"], "suite": c["suite"], "topic": c.get("topic", bundle_id),
                "kind": "run", "opt": opt, "tags": c.get("tags") or [],
                "state": state, "rc": rrc, "ms": round(comp_ms + run_ms, 2),
                "detail": detail,
            })
        return rows


def check_manifest_index(manifest: dict) -> int:
    """Validate that the manifest is a complete index of tests/p0/ sources."""
    cases = manifest["cases"]
    indexed = set()
    for cid, case in cases.items():
        if "source_text" in case or "expect_b64" in case or "modules" in case:
            raise ValueError(f"{cid}: inline source/expect/modules data is not allowed in the index")
        source = case.get("source")
        if not source:
            raise ValueError(f"{cid}: missing source path")
        path = ROOT / source
        if not path.is_file():
            raise ValueError(f"{cid}: missing source file {source}")
        indexed.add(path.resolve())
        if case.get("kind") == "run" and matrix.expected_stdout(str(path)) is None:
            raise ValueError(f"{cid}: run case missing expect block")
        if case.get("kind") == "reject":
            for key in ("level", "reject_mode", "needles"):
                if key not in case:
                    raise ValueError(f"{cid}: reject case missing {key}")
    p0_dir = ROOT / "tests" / "p0"
    actual = set()
    if p0_dir.is_dir():
        for main in p0_dir.glob("*/*/main.py"):
            actual.add(main.resolve())
    missing = sorted(str(p.relative_to(ROOT)) for p in actual - indexed)
    if missing:
        raise ValueError("unindexed tests/p0 sources: " + ", ".join(missing[:5]))
    return len(cases)


def verify_report(report: dict) -> None:
    if report.get("schema") != REPORT_SCHEMA:
        raise ValueError("bad report schema")
    selected = report.get("selected")
    rows = report.get("cases")
    if not isinstance(rows, list) or selected != len(rows):
        raise ValueError("selected/cases mismatch")
    for row in rows:
        if row.get("state") not in ("ok", "skipped"):
            raise ValueError(f"non-ok state: {row.get('state')}")
        if row.get("state") == "skipped" and row.get("reason") not in ALLOWED_SKIP:
            raise ValueError(f"bad skip reason: {row.get('reason')}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--compiler", type=Path, default=DEFAULT_COMPILER)
    ap.add_argument("--runtime", type=Path)
    ap.add_argument("--suite", action="append", default=[])
    ap.add_argument("--topic", action="append", default=[])
    ap.add_argument("--case", action="append", default=[])
    ap.add_argument("--opt", action="append", choices=["0", "2", "3"])
    ap.add_argument("--jobs", type=int, default=int(os.environ.get("PYADAMAS_TEST_JOBS", "0") or 0))
    ap.add_argument("--timeout", type=int, default=30)
    ap.add_argument("--compile-timeout", type=int, default=180)
    ap.add_argument("--work", type=Path)
    ap.add_argument("--modcache", type=Path)
    ap.add_argument("--fast-cc", type=str)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--no-bundle", action="store_true")
    ap.add_argument("--bundled-only", action="store_true")
    ap.add_argument("--include-legacy", action="store_true")
    ap.add_argument("--with-openblas", action="store_true")
    ap.add_argument("--with-curl", action="store_true")
    ap.add_argument("--check-manifest", action="store_true")
    args = ap.parse_args(argv)

    manifest = load_manifest(args.manifest.resolve())
    if args.check_manifest:
        try:
            count = check_manifest_index(manifest)
        except ValueError as exc:
            print(f"table_suite: manifest check failed: {exc}", file=sys.stderr)
            return 1
        print(f"table_suite: manifest ok ({count} cases)")
        return 0
    cases = manifest["cases"]
    compiler = args.compiler.resolve()
    if not compiler.is_file():
        raise SystemExit(f"compiler not found: {compiler}")
    runtime = args.runtime.resolve() if args.runtime else None
    if runtime is None:
        cand = compiler.parent / ("rt_win64_full.a" if os.name == "nt" else "rt.o")
        if cand.is_file():
            runtime = cand
    jobs = args.jobs if args.jobs > 0 else min(8, os.cpu_count() or 1)
    if args.list:
        rows = []
        for cid, case in sorted(cases.items()):
            rows.append({"id": cid, "suite": case.get("suite"), "kind": case.get("kind"),
                         "topic": case.get("topic"), "bundle": case.get("bundle"),
                         "tags": case.get("tags") or []})
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0

    selected = []
    symlink_ok = can_symlink()
    for cid, case in sorted(cases.items()):
        if args.suite and case.get("suite") not in args.suite:
            continue
        if args.topic and case.get("topic") not in args.topic:
            continue
        if args.case and cid not in args.case:
            continue
        if args.bundled_only and not case.get("bundle"):
            continue
        if case.get("legacy") and not args.include_legacy:
            selected.append({"id": cid, "suite": case.get("suite"), "kind": case.get("kind"),
                             "topic": case.get("topic"), "opt": "", "tags": case.get("tags") or [],
                             "state": "skipped", "reason": "legacy-drift", "detail": ""})
            continue
        reasons = skip_reason(case, symlink_ok, args.with_openblas, args.with_curl)
        if reasons:
            selected.append({"id": cid, "suite": case.get("suite"), "kind": case.get("kind"),
                             "topic": case.get("topic"), "opt": "", "tags": case.get("tags") or [],
                             "state": "skipped", "reason": reasons, "detail": ""})
            continue
        opts = case.get("opts") or (["0", "2"] if case.get("kind") == "run" else ["0"])
        for opt in opts:
            if args.opt and opt not in args.opt:
                continue
            selected.append((cid, case, opt))

    work_root = args.work.resolve() if args.work else Path(tempfile.mkdtemp(prefix="pya-table-"))
    work_root.mkdir(parents=True, exist_ok=True)
    fast_cc = None
    if os.name == "nt":
        if args.fast_cc and os.path.isfile(args.fast_cc):
            fast_cc = str(Path(args.fast_cc).resolve())
        elif os.environ.get("PYADAMAS_CC") and os.path.isfile(os.environ["PYADAMAS_CC"]):
            fast_cc = os.environ["PYADAMAS_CC"]
        else:
            fast_cc = win_fastcc.prepare_fast_cc()
    modcache = args.modcache.resolve() if args.modcache else None
    if modcache is None and os.environ.get("PYADAMAS_MODCACHE"):
        modcache = Path(os.environ["PYADAMAS_MODCACHE"]).resolve()
    cenv = compiler_env(work_root, runtime, fast_cc=fast_cc, modcache=modcache)
    compiler_sha = sha256_file(compiler)
    runtime_sha = sha256_file(runtime) if runtime is not None else ""

    # Collect work items to run
    bundle_groups = defaultdict(list)
    single_items = []
    skipped_rows = []
    for item in selected:
        if isinstance(item, dict):
            skipped_rows.append(item)
            continue
        cid, case, opt = item
        if (not args.no_bundle and case.get("bundle") and case.get("kind") == "run"
                and not case.get("modules")):
            bundle_groups[(case["bundle"], opt)].append((cid, case))
        else:
            single_items.append((cid, case, opt))

    tasks = []
    for (bundle_id, opt), members in sorted(bundle_groups.items()):
        cases_list = [dict(case, id=cid) for cid, case in members]
        tasks.append(("bundle", (bundle_id, opt, cases_list)))
    for cid, case, opt in sorted(single_items, key=lambda x: x[0]):
        tasks.append(("single", (dict(case, id=cid), opt)))

    def execute(task):
        kind, payload = task
        if kind == "bundle":
            bundle_id, opt, cases_list = payload
            rows = run_bundle(bundle_id, opt, cases_list, compiler, work_root,
                              args.timeout, args.compile_timeout, cenv)
            # On bundle compile failure, fall back to per-case independent compile so
            # bundles are only an accelerator, not an error source.
            if rows and all(r["state"] == "compile_error" for r in rows):
                out = []
                for case in cases_list:
                    out.extend(run_single_case(dict(case, bundle=None), opt, compiler,
                                               runtime, work_root, args.timeout,
                                               args.compile_timeout, cenv))
                return out
            return rows
        case, opt = payload
        return run_single_case(case, opt, compiler, runtime, work_root,
                               args.timeout, args.compile_timeout, cenv)

    started = time.perf_counter()
    rows = list(skipped_rows)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = [pool.submit(execute, t) for t in tasks]
        for future in as_completed(futures):
            rows.extend(future.result())
    elapsed = time.perf_counter() - started
    rows.sort(key=lambda r: (r["suite"], r.get("topic", ""), r["id"], r.get("opt", "")))
    totals = defaultdict(int)
    for row in rows:
        totals[row["state"]] += 1
    report = {
        "schema": REPORT_SCHEMA,
        "compiler_sha256": compiler_sha,
        "runtime_sha256": runtime_sha,
        "host": "windows" if os.name == "nt" else "posix",
        "selected": len(rows),
        "elapsed_seconds": round(elapsed, 3),
        "jobs": jobs,
        "bundles": len(bundle_groups),
        "totals": dict(totals),
        "cases": rows,
    }
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    failures = [r for r in rows if r["state"] not in ("ok", "skipped")]
    for row in failures[:20]:
        print(f"FAIL {row['id']} opt={row.get('opt')} state={row['state']}: {str(row.get('detail',''))[:500]}", flush=True)
    print(f"table_suite: selected={len(rows)} ok={totals.get('ok',0)} skipped={totals.get('skipped',0)} "
          f"failed={len(failures)} bundles={len(bundle_groups)} elapsed={elapsed:.2f}s jobs={jobs}", flush=True)
    ok = not failures
    if args.json and ok:
        verify_report(report)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
