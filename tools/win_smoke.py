"""Run native Windows Win64 smoke checks for pyadamas.exe against expectations or CPython."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))
import win_fastcc  # noqa: E402

CASES = (
    ("tests/run/scalar_ops_strings.py", "expect"),
    ("tests/run/exception_flow_basics.py", "expect"),
    ("tests/run/generator_yield_send_close.py", "expect"),
    ("tests/run/match_pattern_basics.py", "expect"),
    ("tests/run/match_class_patterns.py", "expect"),
    ("tests/run/json_dumps_loads_options.py", "expect"),
    ("tests/run/cimport_struct_pointer.py", "expect"),
    ("tests/run/cstruct_by_value_abi.py", "expect"),
    ("tests/run/struct_aggregate_abi.py", "expect"),
    ("tests/run/cimport_fixed_width_types.py", "expect"),
    ("tests/run/carray_var.py", "expect"),
    ("tests/run/buffer_cinterop.py", "expect"),
    ("tests/run/file_position_unicode.py", "expect"),
    ("tests/run/stdin_pipe_streaming.py", "expect"),
    ("tests/run/net_sockopt.py", "expect"),
    ("tests/run/c_lazy_dlsym_calls.py", "expect"),
    ("tests/run/subprocess_run_streams.py", "expect"),
    ("tests/run/c_callbacks_closures.py", "expect"),
    ("tests/run/generator_throw_yield_from.py", "expect"),
    ("tests/run/generator_close_order.py", "expect"),
    ("tests/run/short_circuit_mixed_operands.py", "expect"),
    ("tests/run/async_frame_binding.py", "expect"),
    ("tests/run/datetime_timedelta_arith.py", "expect"),
    ("tests/run/stdlib_typing_annotations.py", "expect"),
    ("tests/run/exception_loop_gc_roots.py", "expect"),
    ("tests/run/c_float32_marshaling.py", "expect"),
    ("tests/run/tempfile_objects.py", "cpython"),
    ("tests/compiler/standalone_cases/cimport_buffers.py", "expect"),
    ("tests/compiler/standalone_cases/tagged_returns.py", "expect"),
)


def parse_expect(path: Path) -> bytes:
    lines = path.read_text(encoding="utf-8").splitlines()
    for idx, line in enumerate(lines):
        if line.strip() == "# --- expect ---":
            text = "\n".join(x[2:] if x.startswith("# ") else x[1:] for x in lines[idx + 1 :]) + "\n"
            return text.encode("utf-8")
    raise ValueError(f"missing '# --- expect ---' block in {path}")


def main() -> int:
    argv = list(sys.argv[1:])
    compiler = Path(argv.pop(0) if argv and not argv[0].startswith("-") else ROOT / "build/win/pyadamas.exe").resolve()
    jobs = 0
    if "--jobs" in argv:
        idx = argv.index("--jobs")
        jobs = int(argv[idx + 1]) if idx + 1 < len(argv) else 0
        del argv[idx:idx + 2]
    fast_cc = None
    if "--fast-cc" in argv:
        idx = argv.index("--fast-cc")
        fast_cc = argv[idx + 1] if idx + 1 < len(argv) else None
        del argv[idx:idx + 2]
    modcache_opt = None
    if "--modcache" in argv:
        idx = argv.index("--modcache")
        modcache_opt = Path(argv[idx + 1]).resolve() if idx + 1 < len(argv) else None
        del argv[idx:idx + 2]
    if jobs <= 0:
        raw = os.environ.get("PYADAMAS_TEST_JOBS", "")
        try:
            jobs = int(raw) if raw else 0
        except ValueError:
            jobs = 0
        if jobs <= 0:
            jobs = min(8, os.cpu_count() or 1)
    if not compiler.is_file():
        raise SystemExit(f"compiler not found: {compiler}")
    rt = compiler.parent / "rt_win64_full.a"
    if not fast_cc:
        env_cc = os.environ.get("PYADAMAS_CC", "")
        fast_cc = env_cc if env_cc and os.path.isfile(env_cc) else win_fastcc.prepare_fast_cc()
    env = dict(os.environ, PYADAMAS_WIN64_RT=str(rt), PYADAMAS_STDLIB_DIR=str(ROOT / "stdlib"))
    if fast_cc:
        env.update(win_fastcc.fastcc_env(fast_cc))
    py_env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")

    ver = subprocess.run([compiler, "--version"], cwd=ROOT, env=env, capture_output=True, text=True, check=True)
    print(ver.stdout.strip(), flush=True)

    deps = subprocess.run([compiler, "deps", "--json", r"tests\run\scalar_ops_strings.py"], cwd=ROOT, env=env,
                          capture_output=True, encoding="utf-8", check=True)
    target = json.loads(deps.stdout)["compiler"]["target"]
    if target != "x86_64-win64":
        raise SystemExit(f"expected deps target x86_64-win64, got {target!r}")

    subprocess.run([compiler, "check", r"tests\run\cimport_struct_pointer.py"], cwd=ROOT, env=env, check=True)

    total = 0
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        # Isolate module cache to avoid reusing stale vtables from %TEMP%/pyadamas-sh-modcache.
        modcache = modcache_opt or (tmp_dir / "modcache")
        modcache.mkdir(parents=True, exist_ok=True)
        env["PYADAMAS_MODCACHE"] = str(modcache)
        # Build the args/exit-code cases in parallel with normal cases first, then run them
        # in fixed order, avoiding behavioral differences from concurrent execution of test
        # programs (file/port/stdin cases).
        folder = tmp_dir / "编译 smoke"
        folder.mkdir()
        source = folder / "参数 test.py"
        source.write_bytes(b"import sys\r\nprint(sys.argv[1:])\r\nsys.exit(7)\r\n")
        args_opt = {"-O0", "-O2"}
        compile_jobs = []
        for opt in sorted(args_opt):
            exe = folder / f"args_{opt}.exe"
            compile_jobs.append((["--args", opt], exe, source))
        expected = {}
        for idx, (rel, oracle) in enumerate(CASES):
            src = ROOT / rel
            if oracle == "cpython":
                expected[rel] = subprocess.run([sys.executable, str(src)], cwd=ROOT, env=py_env,
                                               capture_output=True, check=True).stdout.replace(b"\r\n", b"\n")
            else:
                expected[rel] = parse_expect(src).replace(b"\r\n", b"\n")
            for opt in ("-O0", "-O2"):
                exe = tmp_dir / f"{idx}_{opt}.exe"
                compile_jobs.append(([rel, opt], exe, src))

        def build_one(job):
            key, exe, src = job
            opt = key[1]
            src_arg = src if key[0] == "--args" else key[0].replace("/", os.sep)
            p = subprocess.run([str(compiler), "build", opt, "-o", str(exe), str(src_arg)],
                               cwd=ROOT, env=env, capture_output=True, text=True)
            return key, exe, p.returncode, p.stderr

        build_failures = []
        with ThreadPoolExecutor(max_workers=max(1, min(jobs, len(compile_jobs)))) as pool:
            for key, exe, rc, err in pool.map(build_one, compile_jobs):
                if rc != 0:
                    build_failures.append((key, err))
        if build_failures:
            for key, err in build_failures[:5]:
                print(f"FAIL build {key}:\n{err[-1200:]}", file=sys.stderr)
            return 1

        args = ["two words", "", "-O2", "abc\\def", "测 验🙂"]
        for opt in sorted(args_opt):
            exe = folder / f"args_{opt}.exe"
            run = subprocess.run([str(exe), *args], capture_output=True, cwd=folder, env=env)
            if run.returncode != 7 or run.stdout.splitlines() != [repr(args).encode()]:
                raise RuntimeError(f"argument/exit smoke failed: {run!r}")
            total += 1
        for idx, (rel, oracle) in enumerate(CASES):
            for opt in ("-O0", "-O2"):
                exe = tmp_dir / f"{idx}_{opt}.exe"
                try:
                    proc = subprocess.run([str(exe)], cwd=ROOT, capture_output=True, check=True, timeout=60)
                except subprocess.TimeoutExpired:
                    print(f"FAIL {rel} {opt}: timeout after 60s", file=sys.stderr)
                    return 1
                got = proc.stdout.replace(b"\r\n", b"\n")
                if got != expected[rel]:
                    exp_s = expected[rel][:400].decode("utf-8", errors="replace")
                    got_s = got[:400].decode("utf-8", errors="replace")
                    print(f"FAIL {rel} {opt}:\nEXPECTED:\n{exp_s}\nGOT:\n{got_s}", file=sys.stderr)
                    return 1
                total += 1
    print(f"win_smoke: {total}/{total} passed (deps target={target}, jobs={jobs})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
