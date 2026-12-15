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

    def test_single_module_producer(self):
        from concurrent.futures import ThreadPoolExecutor
        src = build.ROOT / "tests/run/54_stdlib.py"
        cache = self.root / "modules"
        wrapper = self.root / "count-as"
        wrapper.write_text('#!/bin/sh\ncase "$5" in */mod.tmp.*.s) echo m >> "$COUNTS";; esac\nexec as "$@"\n')
        wrapper.chmod(0o755)
        counts = self.root / "asm-count"
        env = dict(self.env, PYADAMAS_AS=str(wrapper), PYADAMAS_MODCACHE=str(cache), COUNTS=str(counts))
        def build_one(i):
            exe = self.root / f"test-{i}"
            subprocess.run([COMPILER,"build","-O0","-o",exe,src], env=env, cwd=self.root,
                           check=True, capture_output=True, timeout=60)
            return exe.read_bytes()
        with ThreadPoolExecutor(max_workers=3) as pool:
            images = list(pool.map(build_one, range(3)))
        self.assertTrue(images[0] == images[1] == images[2])
        produced = len(list(cache.glob("*/mod.o")))
        self.assertGreater(produced, 0)
        self.assertEqual(produced, len(counts.read_text().splitlines()))

    def test_nested_preheader_word_boundary(self):
        # Multiple sequential preheaders and > 1 word of dominator bits.
        body = "".join(f"    if n > {k}:\n        a += {k}\n" for k in range(31))
        body += "".join(f"    for j in range(n):\n        a += j * (n + {k})\n" for k in range(12))
        self.src.write_text("def loops(n: int) -> int:\n    a: int = 0\n" + body +
                            "    return a\nprint(loops(0), loops(7), loops(42))\n")
        expected = subprocess.check_output([sys.executable, self.src], timeout=10)
        exe = self.root / "nested"
        subprocess.run([COMPILER,"build","-O2","-o",exe,self.src], env=self.env, cwd=self.root,
                       check=True, timeout=60, capture_output=True)
        self.assertEqual(subprocess.check_output([exe], timeout=20), expected)

    def test_lld_is_link_only(self):
        self.src.write_text("print(42)\n")
        exe = self.root / "program"
        cmd = [COMPILER, "build", "-O0", "-o", exe, self.src]
        bad = subprocess.run(cmd, env=dict(self.env, PYADAMAS_LINKER="unknown"),
                             cwd=self.root, capture_output=True, timeout=30)
        self.assertEqual(bad.returncode, 2)
        self.assertNotIn(b"assembler failed", bad.stderr)
        self.assertFalse(exe.exists())
        if not shutil.which("ld.lld"):
            return
        shim = self.root / "cc-check"
        shim.write_text("#!/bin/sh\nset -eu\nprintf '%s\\n' \"$@\" > flags\nexec cc \"$@\"\n")
        shim.chmod(0o755)
        env = dict(self.env, PYADAMAS_LINKER="lld", PYADAMAS_CC=str(shim))
        subprocess.run(cmd, env=env, cwd=self.root, check=True, timeout=30)
        flags = (self.root / "flags").read_text().splitlines()
        self.assertIn("-fuse-ld=lld", flags)
        self.assertIn("-Wl,--threads=1", flags)
        self.assertEqual(subprocess.check_output([exe], timeout=20), b"42\n")
        # A trivial binary can work even if LLD lays out the LSDA below text.
        src = build.ROOT / "tests/run/122_gen_throw.py"
        subprocess.run([*cmd[:-1], src], env=env, cwd=self.root, check=True, timeout=30)
        self.assertEqual(subprocess.check_output([exe], timeout=20),
                         subprocess.check_output([sys.executable, src], timeout=20))

    def test_loop_cfg_after_multiple_edits(self):
        # More than one dominator word; multiple latches, an early exit and
        # a no-loop follower. Repeated rotations must discard stale edges.
        body = "".join(f"        if i == {n}:\n            result += {n}\n" for n in range(70))
        self.src.write_text(
            "def calc(n: int) -> int:\n    result: int = 0\n    i: int = 0\n"
            "    while i < n:\n        i += 1\n        if i % 5 == 0:\n            continue\n" + body +
            "        j: int = 0\n        while j < 3:\n            result += n * 3 + j\n"
            "            j += 1\n            if i == 3:\n                break\n"
            "    for k in range(n):\n        result += k * 2\n    return result\n"
            "def after(x: int) -> int:\n    return x + 1\nprint(after(calc(80)), calc(0))\n")
        expected = subprocess.check_output([sys.executable, self.src], timeout=15)
        for level in ("-O0", "-O2"):
            exe = self.root / ("program" + level)
            subprocess.run([COMPILER, "build", level, "-o", exe, self.src], env=self.env,
                           cwd=self.root, check=True, timeout=60, capture_output=True)
            self.assertEqual(subprocess.check_output([exe], timeout=20), expected)

    def test_resident_isolation_and_recovery(self):
        # A failed request, an imported module and an O2 build must not
        # affect the next O0 program. Each result is checked against exec.
        src = self.root / "text with spaces.py"
        src.write_text("print(42)\n")
        other = build.ROOT / "tests/run/54_stdlib.py"
        invalid = self.root / "bad.py"
        invalid.write_text("def broken(\n")
        env = dict(self.env, PYADAMAS_MODCACHE=str(self.root / "cache"))
        requests = [("-O0", src), ("-O2", other), ("-O2", invalid), ("-O0", src)]
        writes, codes = [], []
        for i, (level, case) in enumerate(requests):
            dest = self.root / f"ref{i}"
            proc = subprocess.run([COMPILER, "build", level, "-o", dest, case], env=env,
                                  cwd=self.root, capture_output=True, timeout=60)
            codes.append(str(proc.returncode))
            writes.append(f"{level}\t{case}\t{self.root / str(i)}\n")
        self.assertEqual(codes, ["0", "0", "2", "0"])
        p = subprocess.run([COMPILER, "build-batch"], input="invalid\n"+"".join(writes),
                           text=True, cwd=self.root, env=env, capture_output=True, timeout=120)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(p.stdout.splitlines(), ["2", *codes])
        for i in (0, 1, 3):
            self.assertTrue((self.root/str(i)).read_bytes() == (self.root/f"ref{i}").read_bytes())
        self.assertFalse((self.root/"2").exists())
        self.assertEqual(subprocess.check_output([self.root/"3"], timeout=20), b"42\n")

        # Unlike build-batch, canonical batch handles several files in one
        # process. A prior optind access must not renumber stdout in the next file.
        shutil.copy2(build.ROOT / "tests/run/cstdio.cpya", self.root)
        self.src.write_text("cimport cstdio as s\nf = s.stdout\nprint(f is None)\n")
        solo, earlier = self.root / "solo.s", self.root / "first.s"
        subprocess.run([COMPILER, self.src, solo, "--mode=canonical"], env=self.env,
                       cwd=self.root, check=True, timeout=30, capture_output=True)
        subprocess.run([COMPILER, "batch", build.ROOT / "tests/run/109_extern_var.py", earlier,
                        self.src, self.out], env=self.env, cwd=self.root, check=True, timeout=30, capture_output=True)
        self.assertEqual(solo.with_suffix(".s.ir").read_bytes(), self.out.with_suffix(".s.ir").read_bytes())
        self.assertTrue(solo.read_bytes() == self.out.read_bytes())

    def test_batch_rejects_threaded_parent(self):
        p = subprocess.run([COMPILER, "build-batch"], input=b"", capture_output=True,
                           env=dict(self.env, PYADAMAS_VT_M="2"), timeout=15)
        self.assertEqual(p.returncode, 2)
        self.assertIn(b"single-threaded", p.stderr)

    def test_imported_ctor_sites_do_not_escape_across_tag_restart(self):
        # At O0 a pending synthetic ctor site from the last cold import
        # used to append another unknown release to the recompiled wlen.
        src = build.ROOT / "tests/run/518_stdlib_b.py"
        for wrapper in (False, True):
            work = self.root / str(wrapper)
            work.mkdir()
            env = dict(self.env, PYADAMAS_MODCACHE=str(work/"modules"),
                       PYADAMAS_SELFHOST_BIN=str(COMPILER))
            cmd = ["bash", build.ROOT/"tools/pyadamas_selfhost.sh"] if wrapper else [COMPILER]
            binaries = []
            for tag in ("cold", "warm"):
                exe = work/tag
                subprocess.run([*cmd, "build", "-O0", "-o", exe, src], cwd=work, env=env,
                               check=True, capture_output=True, timeout=120)
                binaries.append(exe.read_bytes())
            self.assertTrue(list((work/"modules").glob("*/mod.o")))
            self.assertTrue(binaries[0] == binaries[1], f"cold/warm mismatch: wrapper={wrapper}")

    def generate(self, jobs, *, parallel=True, extra=None, flags=()):
        self.out.unlink(missing_ok=True)
        env = dict(self.env, PYADAMAS_CODEGEN_JOBS=str(jobs))
        env.update(extra or {})
        p = subprocess.run([COMPILER, self.src, self.out, "--mode=canonical", *flags],
                           cwd=self.root, env=env, capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.trace = p.stderr
        if parallel:
            self.assertIn(f"parallel codegen: {jobs} workers,".encode(), p.stderr)
        else:
            self.assertNotIn(b"parallel codegen:", p.stderr)
        data = self.out.read_bytes()
        self.assertNotIn(b"\x01", data)
        self.assertNotIn(b"\x02", data)
        ir = self.out.with_suffix(".s.ir")
        return data, ir.read_bytes() if ir.exists() else None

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

        # Rotation can reorder blocks without updating .number; compare
        # the existing integer loop against canonical text numbering.
        self.src = build.ROOT / "tests/run/293_intloop.py"
        flags = ("--opt-level=2",)
        expected, _ = self.generate(1, parallel=False, flags=flags)
        self.out.with_suffix(".s.ir").unlink()
        direct, ir = self.generate(1, parallel=False, flags=flags, extra={"CANON_IR_TEXT":"0"})
        self.assertIsNone(ir)
        self.assertTrue(direct == expected, "O2 memory and text handoff differ")

    def test_hidden_index_in_class_bodies(self):
        self.src.write_text((build.ROOT / "tests/run/40_mro_super.py").read_text())
        self.assertEqual(self.generate(1, parallel=False), self.generate(3))

    def test_serial_fallback(self):
        ref = self.generate(1, parallel=False)
        self.assertEqual(ref, self.generate(4, parallel=False, extra={"PYADAMAS_VT_M":"1"}))
        self.assertEqual(self.generate(1, parallel=False, flags=("--opt=pipe",)),
                         self.generate(4, parallel=False, flags=("--opt=pipe",)))

    def test_parallel_lower(self):
        # The entry mark of each method depends on the previous method’s
        # last line. Exercise a ctor call both before and after registration.
        methods = """class Wrap:
    def __init__(self, s: str) -> None:
        self.s = s
    def first(self) -> str:
        return "one" + self.s
    def second(self) -> str:
        return self.first() + "two"
"""
        defs = "".join(f'def do_{i}(n: int) -> str:\n    return Wrap("a{i%5}" + str(n)).second()\n'
                       for i in range(72))
        self.src.write_text(SOURCE + methods + defs + "print(do_71(4))\n")
        expected = self.generate(1, parallel=False)
        for jobs in (2, 4):
            with self.subTest(jobs=jobs):
                actual = self.generate(jobs, extra={"PYADAMAS_PARALLEL_LOWER": "1"})
                self.assertIn(f"parallel lower: {jobs} workers,".encode(), self.trace)
                self.assertEqual(expected, actual)
        # Production does not write textual IR: cover direct packet decoding.
        self.out.with_suffix(".s.ir").unlink()
        data, ir = self.generate(3, extra={"CANON_IR_TEXT":"0", "PYADAMAS_PARALLEL_LOWER":"1"})
        self.assertIn(b"parallel lower: 3 workers,", self.trace)
        self.assertIsNone(ir)
        self.assertEqual(expected[0], data)

    def test_parallel_lower_unsafe_global(self):
        defs = "".join(f"def value_{i}() -> int:\n    return {i}\n" for i in range(66))
        self.src.write_text(defs + "x: int = 1\ndef change() -> None:\n    global x\n    x = 4\nchange()\nprint(x)\n")
        expected = self.generate(1, parallel=False)
        self.assertEqual(expected, self.generate(3, extra={"PYADAMAS_PARALLEL_LOWER":"1"}))
        self.assertNotIn(b"parallel lower:", self.trace)

    def test_parser_spans_and_link(self):
        # Unicode, f-string expressions, defaults, floats, lambdas, exceptions
        # and nested definitions must survive transfer with original lines.
        rows = [SOURCE]
        for i in range(330):
            rows.append(f'def text_{i}(n: int, msg: str = "例{i}") -> str:\n'
                        '    value: float = 1.25\n    if n < 0:\n        return "empty"\n'
                        '    return msg + f"={n}"\n')
        rows.extend(['def wrap(n: int) -> int:\n    def plus(v: int) -> int:\n        return v + n\n    return plus(5)\n',
                     'print(text_244(6), wrap(9))\n'])
        self.src.write_text("".join(rows))
        reference = self.generate(1, parallel=False)
        actual = self.generate(4, extra={"PYADAMAS_PARALLEL_PARSE":"1", "PYADAMAS_PARALLEL_LOWER":"1"})
        self.assertIn(b"parallel parse: 4 processes,", self.trace)
        self.assertIn(b"parallel lower: 4 workers,", self.trace)
        self.assertEqual(reference, actual)
        if not shutil.which("clang"):
            return
        driver = build.ROOT / "bootstrap/span_assembler.py"
        args = [sys.executable, driver, "--jobs", "3", "-o", "out.o", self.out]
        expected = subprocess.check_output([sys.executable, self.src], timeout=15)
        for option, objects in [([], ["out.o"]), (["--parts"], ["out.o.0", "out.o.1", "out.o.2"])]:
            subprocess.run(args + option, cwd=self.root, check=True, timeout=30)
            subprocess.run(["cc", "-o", "program", *objects, COMPILER.parent / "rt.o",
                            "-lm", "-ldl", "-lpthread"], cwd=self.root, check=True, timeout=30)
            self.assertEqual(subprocess.check_output([self.root / "program"], timeout=15), expected)

    def test_false_boundary_and_original_diagnostics(self):
        # The only candidate after the midpoint lies inside a string.
        prefix = ("#" + "x" * 400 + "\n") * 90
        block = 's: str = """start\ndef fake():\nend"""\nprint(s)\n'
        self.src.write_text(SOURCE + prefix + block)
        baseline = self.generate(1, parallel=False)
        self.assertEqual(baseline, self.generate(2, extra={"PYADAMAS_PARALLEL_PARSE":"1"}))
        self.assertNotIn(b"parallel parse:", self.trace)
        self.src.write_text(prefix + "def broken(x: int) -> int:\n    return (x +\n")
        errors = []
        for jobs in (1, 2):
            self.out.unlink(missing_ok=True)
            env = dict(self.env, PYADAMAS_PARALLEL_PARSE="1", PYADAMAS_CODEGEN_JOBS=str(jobs))
            result = subprocess.run([COMPILER, self.src, self.out, "--mode=canonical"],
                                    env=env, cwd=self.root, capture_output=True, timeout=20)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(self.out.exists())
            errors.append((result.returncode, result.stderr))
        self.assertEqual(*errors)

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
