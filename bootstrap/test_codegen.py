"""End-to-end single-file codegen tests against the selected native compiler."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import build


SOURCE = """class Box:
    def __init__(self, x: int) -> None:
        self.x = x

def bump(z: int) -> int:
    k: int = 2
    def inner(x: int) -> int:
        return x + k
    return inner(z)

def catch1(n: int) -> str:
    try:
        if n < 0:
            raise ValueError("bad")
    except ValueError as e:
        return str(e)
    return "ok"

def catch2(n: int) -> int:
    try:
        if n == 0:
            raise ValueError("fail")
    except ValueError:
        return 42
    return n

def total(n: int) -> int:
    s: int = 0
    for i in range(n):
        s += i % 3
    return s

v: Box = Box(bump(9))
print(".Ldbg0 .Ldecslow_1 .LLSDA0", v.x, catch1(-1), catch2(0), total(27))
"""


class CodegenTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.src = self.root / "unit.py"
        self.out = self.root / "out.s"
        self.src.write_text(SOURCE)
        self.env = dict(build.environment(COMPILER.parent), PYADAMAS_CODEGEN_TRACE="1",
                        CANON_IR_TEXT="1")

    def generate(self, jobs, *, parallel=True, extra=None, flags=()):
        self.out.unlink(missing_ok=True)
        env = dict(self.env, PYADAMAS_CODEGEN_JOBS=str(jobs))
        env.update(extra or {})
        p = subprocess.run([COMPILER, self.src, self.out, "--mode=canonical", *flags],
                           cwd=self.root, env=env, capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        if parallel:
            self.assertIn(f"parallel codegen: {jobs} workers,".encode(), p.stderr)
        else:
            self.assertNotIn(b"parallel codegen:", p.stderr)
        data = self.out.read_bytes()
        self.assertNotIn(b"\x01", data)
        self.assertNotIn(b"\x02", data)
        return data, self.out.with_suffix(".s.ir").read_bytes()

    def test_function_order_and_offsets(self):
        reference = self.generate(1, parallel=False)
        self.assertIn(b".LLSDA", reference[0])
        for jobs in (2, 4, 3, 4):
            with self.subTest(jobs=jobs):
                self.assertEqual(reference, self.generate(jobs))
        exe = self.root / "test"
        subprocess.run(["cc", "-o", exe, self.out, COMPILER.parent/"rt.o", "-lm", "-ldl",
                        "-lpthread"], check=True, cwd=self.root)
        self.assertEqual(subprocess.check_output([exe], timeout=10),
                         subprocess.check_output([sys.executable, self.src], timeout=10))

    def test_classless_and_text_handoff(self):
        self.src.write_text("def f(n: int) -> int:\n    return n + 1\nprint(f(3))\n")
        ref = self.generate(1, parallel=False)
        self.assertEqual(ref, self.generate(2))
        self.assertEqual(ref, self.generate(2, extra={"PYADAMAS_IR_HANDOFF":"0"}))

    def test_hidden_index_in_class_bodies(self):
        self.src.write_text((build.ROOT / "tests/run/40_mro_super.py").read_text())
        self.assertEqual(self.generate(1, parallel=False), self.generate(3))

    def test_serial_fallback(self):
        ref = self.generate(1, parallel=False)
        self.assertEqual(ref, self.generate(4, parallel=False, extra={"PYADAMAS_VT_M":"1"}))
        self.assertEqual(self.generate(1, parallel=False, flags=("--opt=pipe",)),
                         self.generate(4, parallel=False, flags=("--opt=pipe",)))

    def test_no_partial_output_on_failure(self):
        env = dict(self.env, PYADAMAS_CODEGEN_JOBS="4")
        # With only a few spare descriptors allocation cannot complete.
        if shutil.which("prlimit"):
            p = subprocess.run(["prlimit", "--nofile=12:12", "--", COMPILER, self.src, self.out,
                                "--mode=canonical"], cwd=self.root, env=env, capture_output=True, timeout=20)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn(b"parallel code generation failed", p.stderr)
            self.assertFalse(self.out.exists())
        env["PYADAMAS_CODEGEN_JOBS"] = "999"
        p = subprocess.run([COMPILER, self.src, self.out, "--mode=canonical"], cwd=self.root,
                           env=env, capture_output=True, timeout=20)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(b"PYADAMAS_CODEGEN_JOBS", p.stderr)
        self.assertFalse(self.out.exists())


COMPILER = Path(os.environ.get("PYADAMAS_BUILD_DIR", "build/native")).resolve() / "pyadamas"
if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        COMPILER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
