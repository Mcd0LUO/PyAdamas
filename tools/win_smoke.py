"""Run native Windows Win64 smoke checks for pyadamas.exe against expectations or CPython."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]

CASES = (
    ("tests/run/01_basics.py", "expect"),
    ("tests/run/22_exception.py", "expect"),
    ("tests/run/23_generator.py", "expect"),
    ("tests/run/38_match.py", "expect"),
    ("tests/run/39_match_advanced.py", "expect"),
    ("tests/run/53_json.py", "expect"),
    ("tests/run/101_cimport_struct.py", "expect"),
    ("tests/run/107_cstruct_byval.py", "expect"),
    ("tests/run/108_structabi.py", "expect"),
    ("tests/run/368_cimport_fixed_width.py", "expect"),
    ("tests/run/carray_var.py", "expect"),
    ("tests/run/buffer_cinterop.py", "expect"),
    ("tests/run/file_position_unicode.py", "expect"),
    ("tests/run/516_stdin_streaming.py", "expect"),
    ("tests/run/net_sockopt.py", "expect"),
    ("tests/run/212_c_lazy.py", "expect"),
    ("tests/run/subprocess_run_streams.py", "expect"),
    ("tests/run/112_callbacks.py", "expect"),
    ("tests/run/122_gen_throw.py", "expect"),
    ("tests/run/generator_close_order.py", "expect"),
    ("tests/run/short_circuit_mixed_operands.py", "expect"),
    ("tests/run/async_frame_binding.py", "expect"),
    ("tests/run/143_datetime_timedelta.py", "expect"),
    ("tests/run/163_stdlib_typing.py", "expect"),
    ("tests/run/173_exc_loop_100k.py", "expect"),
    ("tests/run/215_c_float32.py", "expect"),
    ("tests/run/274_tempfile.py", "cpython"),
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
    compiler = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "build/win/pyadamas.exe").resolve()
    if not compiler.is_file():
        raise SystemExit(f"compiler not found: {compiler}")
    rt = compiler.parent / "rt_win64_full.a"
    env = dict(os.environ, PYADAMAS_WIN64_RT=str(rt), PYADAMAS_STDLIB_DIR=str(ROOT / "stdlib"))
    py_env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")

    ver = subprocess.run([compiler, "--version"], cwd=ROOT, env=env, capture_output=True, text=True, check=True)
    print(ver.stdout.strip(), flush=True)

    deps = subprocess.run([compiler, "deps", "--json", r"tests\run\01_basics.py"], cwd=ROOT, env=env,
                          capture_output=True, encoding="utf-8", check=True)
    target = json.loads(deps.stdout)["compiler"]["target"]
    if target != "x86_64-win64":
        raise SystemExit(f"expected deps target x86_64-win64, got {target!r}")

    subprocess.run([compiler, "check", r"tests\run\101_cimport_struct.py"], cwd=ROOT, env=env, check=True)

    total = 0
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        # Exercise quoting, CRLF input, UTF-8 paths and subprocess status together.
        folder = tmp_dir / "编译 smoke"
        folder.mkdir()
        source = folder / "参数 test.py"
        source.write_bytes(b"import sys\r\nprint(sys.argv[1:])\r\nsys.exit(7)\r\n")
        for opt in ("-O0", "-O2"):
            program = folder / "参数 test.exe"
            subprocess.run([compiler, "build", opt, "-o", program, source], cwd=ROOT, env=env, check=True)
            args = ["two words", "", "-O2", "abc\\def", "测 验🙂"]
            run = subprocess.run([program, *args], capture_output=True, cwd=folder, env=env)
            if run.returncode != 7 or run.stdout.splitlines() != [repr(args).encode()]:
                raise RuntimeError(f"argument/exit smoke failed: {run!r}")
            total += 1
        for rel, oracle in CASES:
            src = ROOT / rel
            if oracle == "cpython":
                expected = subprocess.run([sys.executable, str(src)], cwd=ROOT, env=py_env,
                                          capture_output=True, check=True).stdout.replace(b"\r\n", b"\n")
            else:
                expected = parse_expect(src).replace(b"\r\n", b"\n")
            src_arg = rel.replace("/", os.sep)
            for opt in ("-O0", "-O2"):
                exe = tmp_dir / f"{src.stem}{opt}.exe"
                subprocess.run([compiler, "build", opt, "-o", exe, src_arg], cwd=ROOT, env=env, check=True)
                got = subprocess.run([exe], cwd=ROOT, capture_output=True, check=True).stdout.replace(b"\r\n", b"\n")
                if got != expected:
                    exp_s = expected[:400].decode("utf-8", errors="replace")
                    got_s = got[:400].decode("utf-8", errors="replace")
                    print(f"FAIL {rel} {opt}:\nEXPECTED:\n{exp_s}\nGOT:\n{got_s}", file=sys.stderr)
                    return 1
                total += 1
    print(f"win_smoke: {total}/{total} passed (deps target={target})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
