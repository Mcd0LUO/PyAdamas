"""Replay compiler fixtures without the archived reference compiler.

Usage: python bootstrap/check_cases.py <build-dir> <jobs>; runs under build.environment
plus CANON_IR_TEXT=1 and the canonical contract env. e2e_neg/io_neg must be rejected
cleanly (rc=2, no asm, pa_compiler diagnostic); asm_cases must match the pinned seed's
.s and .s.ir byte for byte (known pinned-emitter argument omissions are patched on the
reference, never the candidate); e2e/io must match CPython output and exit code, with
stable assembly across two builds. Fails when a fixture group is below its minimum.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import tempfile

import build


CASES = build.ROOT / "tests/compiler"
CONTRACT = {"PYADAMAS_NO_RA":"1","PYADAMAS_FWD_TEMP":"0","PYADAMAS_SLOT_FWD":"0","PYADAMAS_FWD_GLOBAL":"0","PYADAMAS_CALL_LEA":"0","PYADAMAS_INT_TESTFUSE":"0","PYADAMAS_STG_FWD":"0","PYADAMAS_LEN_CMP":"0","PYADAMAS_IDX_FAST":"0","PYADAMAS_RA_SLOTALIAS":"0","PYADAMAS_EXIT_DEC_ELIDE":"0","PYADAMAS_STR_INT_INLINE":"1","PYADAMAS_I2S_RANGE":"0","PYADAMAS_TYPE_TAGS":"0"}


def run(cmd, cwd, env, *, check=True):
    p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, timeout=60)
    if check and p.returncode:
        raise RuntimeError(f"{cmd}: {p.returncode}: {p.stderr[:300]!r}")
    return p


# The pinned emitter dropped these arguments. Patch the reference, not the
# candidate: every byte, including the additional argument value, is checked.
def expected_assembly(src, data):
    corrections = {
        "async_prim_methods.py": [(b"pa_queue_new", b"$0, %rsi"), (b"pa_queue_new", b"$1, %rsi")],
        "async_primitives.py": [(b"pa_queue_new", b"$1, %rsi")],
        "natcls_re_module.py": [(b"pa_re_subn_str", b"$0, %r8")],
    }
    offset = 0
    for symbol, arg in corrections.get(src.name, ()):
        call = b"\tcall " + symbol + b"\n"
        pos = data.index(call, offset)
        move = b"\tmovq " + arg + b"\n"
        data = data[:pos] + move + data[pos:]
        offset = pos + len(move) + len(call)
    return data


def replay(src, compiler, seed, rt, env):
    group = src.parent.name
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        asm = work / "out.s"
        if "_neg_" in group:
            p = run([compiler, src, asm, "--mode=native"], work, env, check=False)
            if p.returncode != 2 or asm.exists() or b"pa_compiler: " not in p.stderr:
                raise RuntimeError(f"{src}: expected clean rejection, got {p.returncode}: {p.stderr[:120]!r}")
            return
        if group == "asm_cases":
            ref = work / "ref.s"
            for driver, out in ((seed, ref), (compiler, asm)):
                run([driver, src, out, "--mode=canonical"], work, env)
            for ext in (".s", ".s.ir"):
                got = asm.with_suffix(ext).read_bytes()
                expected = ref.with_suffix(ext).read_bytes()
                if ext == ".s":
                    expected = expected_assembly(src, expected)
                if not got or got != expected:
                    raise RuntimeError(f"{src}: differs from pinned seed {ext}")
            return
        args_path = src.with_suffix(".args")
        args = args_path.read_text().splitlines() if args_path.exists() else []
        def output(cmd):
            with tempfile.TemporaryDirectory(dir=work) as wd:
                p = run([*cmd, *args], wd, env, check=False)
                return p.returncode, p.stdout
        expected = output([sys.executable, src])
        # Negative I/O paths can legitimately return a nonzero code. Compare
        # the exact code and stdout together; only reject a killed oracle.
        if expected[0] < 0:
            raise RuntimeError(f"{src}: invalid CPython reference {expected}")
        for mode in (["native", "canonical", "auto"] if group == "io_cases" else ["native"]):
            run([compiler, src, asm, "--mode="+mode], work, env)
            again = work / "repeat.s"
            run([compiler, src, again, "--mode="+mode], work, env)
            if asm.read_bytes() != again.read_bytes():
                raise RuntimeError(f"{src}: unstable {mode} assembly")
            exe = work / "test"
            run(["cc", "-o", exe, asm, rt, "-lm", "-lpthread", "-ldl"], work, env)
            if output([exe]) != expected:
                raise RuntimeError(f"{src}: {mode} differs from CPython")


def main():
    directory = Path(sys.argv[1]).resolve()
    env = dict(build.environment(directory), CANON_IR_TEXT="1", **CONTRACT)
    plan = []
    for name, minimum in [("e2e_neg", 26), ("io_neg", 3), ("e2e", 36), ("io", 10), ("asm", 572)]:
        files = sorted((CASES / (name + "_cases")).glob("*.py"))
        if len(files) < minimum:
            raise SystemExit(f"missing {name} fixtures, expected at least {minimum}")
        plan.append((name, files))
    with tempfile.TemporaryDirectory() as td, ThreadPoolExecutor(int(sys.argv[2])) as pool:
        seed = Path(td) / "seed"
        build.unpack_current(seed)
        def check(item):
            name, src = item
            replay(src, directory / "pyadamas", seed, directory / "rt.o", env)
            return name
        # One queue for every group. Per-group pool.map barriers drained the
        # workers between groups while the remaining fixtures still waited.
        counts = {}
        for name in pool.map(check, [(name, src) for name, files in plan for src in files]):
            counts[name] = counts.get(name, 0) + 1
        for name, files in plan:
            print(f"{name}: {counts.get(name, 0)} verified", flush=True)


if __name__ == "__main__":
    main()
