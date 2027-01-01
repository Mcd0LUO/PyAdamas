"""End-to-end single-file codegen tests against the selected native compiler."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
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

O3_SOURCE = """class Point:
    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

def hot(n: int) -> int:
    s: int = 0
    i: int = 0
    while i < n:
        s = (s + Point(i, i + 1).x) % 1000003
        i = i + 1
    return s

print(hot(1000))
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

    @unittest.skipUnless(sys.platform.startswith("linux"), "requires GNU ld --wrap")
    def test_sort_workspace_failure(self):
        exe = self.root / "sort_oom"
        src = build.ROOT / "tests/runtime/sort_allocation_failure.c"
        subprocess.run(["cc", "-I", build.ROOT / "runtime", src, COMPILER.parent / "rt.o",
                        "-Wl,--wrap=malloc", "-lm", "-ldl", "-lpthread", "-o", exe], check=True)
        for args in ([], ["copy"]):
            with self.subTest(args=args):
                run = subprocess.run([exe, *args], env=self.env, capture_output=True, timeout=10)
                self.assertEqual(run.returncode, 1, run.stderr)
                self.assertIn(b"out of memory", run.stderr)

    def test_source_diagnostics(self):
        src = self.root / '错误"输入.py'
        cmd = [COMPILER, "check", "--diagnostics=json", src]
        def failure(code, rc=2, **options):
            p = subprocess.run(cmd, env=dict(self.env, **options), capture_output=True, timeout=20)
            self.assertEqual((p.returncode, p.stdout), (rc, b""), p.stderr)
            data = json.loads(p.stderr)
            self.assertEqual((data["code"], data["severity"], data["path"]), (code, "error", str(src)))
            self.assertTrue(data["message"] and data["hint"])
            return data
        self.assertIsNone(failure("E4005", 1)["range"])
        src.write_text("if True print(1)\n")
        self.assertIn("colon", failure("E1002")["hint"])
        self.assertEqual(failure("E1002")["range"],
                         dict(line=1, column=9, endLine=1, endColumn=14))
        plain = subprocess.run([COMPILER, "check", src], capture_output=True, env=self.env, timeout=20)
        self.assertIn(b": error: expected : got NAME", plain.stderr)
        self.assertTrue(plain.stderr.endswith(b"1 error\n"))
        src.write_text("x = 'bad\n")
        self.assertEqual(failure("E1001")["range"]["column"], 5)
        src.write_text("def f() -> int:\n    return missing_name\n")
        self.assertEqual(failure("E2001")["range"]["line"], 2)
        self.assertEqual(failure("E4001", PYADAMAS_PASS_TRACE="1")["stage"], "options")
        src.write_text("print(1)\n")
        cmd.insert(2, "-O2")
        for value in ("-1", "1x", "9999"):
            self.assertEqual(failure("E4001", PYADAMAS_PASS_LIMIT=value)["stage"], "options")
        self.assertIsNone(failure("E4001", PYADAMAS_DUMP_DIR=str(self.root / "absent"))["range"])
        ok = subprocess.run(cmd, env=self.env, capture_output=True, timeout=20)
        self.assertEqual((ok.returncode, ok.stdout, ok.stderr), (0, b"", b""))

    def test_fstring_diagnostic_range(self):
        self.src.write_text('a = 1\nb = 2\nprint(f"{a+}")\n')
        p = subprocess.run([COMPILER, "check", "--diagnostics=json", self.src],
                           env=self.env, capture_output=True, timeout=20)
        self.assertEqual((p.returncode, p.stdout), (2, b""), p.stderr)
        data = json.loads(p.stderr)
        self.assertEqual(data["code"], "E1002")
        self.assertEqual(data["range"],
                         dict(line=3, column=12, endLine=3, endColumn=13))

    def test_pass_snapshots_and_limits(self):
        self.src.write_text("def add(x: int) -> int:\n    return x + 3\nprint(add(5))\n")
        cmd = [COMPILER, "asm", "-O2", "-o", self.out, self.src]
        subprocess.run(cmd, env=self.env, capture_output=True, check=True, timeout=30)
        original = self.out.read_bytes()
        for limit in (None, 0, 2):
            directory = self.root / str(limit)
            directory.mkdir()
            env = dict(self.env, PYADAMAS_VERIFY_IR="2", PYADAMAS_PASS_TRACE="1",
                       PYADAMAS_DUMP_DIR=str(directory))
            if limit is not None:
                env["PYADAMAS_PASS_LIMIT"] = str(limit)
            p = subprocess.run(cmd, env=env, capture_output=True, timeout=30)
            self.assertEqual(p.returncode, 0, p.stderr)
            lines = p.stderr.decode().splitlines()
            passes = [s for s in lines if s.startswith("pass-trace ")]
            stages = [s.split()[1] for s in lines if s.startswith("stage-trace ")]
            self.assertEqual(stages, ["name=frontend", "name=lower", "name=opt", "name=backend"])
            if limit is None:
                self.assertEqual(self.out.read_bytes(), original)
                self.assertEqual(sum("name=fold " in s for s in passes), 2)
            else:
                self.assertEqual(len(passes), limit)
            self.assertEqual(len(list(directory.glob("pass-*.ir"))), len(passes))
            for index, line in enumerate(passes, 1):
                self.assertRegex(line, rf"^pass-trace index={index} name=\w+ us=\d+$")
                name = line.split()[2].split("=")[1]
                last = directory / f"pass-{index}-{name}.ir"
                self.assertTrue(last.read_bytes())
            if passes:
                self.assertEqual(last.read_bytes(), (directory / "optimized.ir").read_bytes())
            if limit == 0:
                self.assertEqual((directory / "input.ir").read_bytes(), (directory / "optimized.ir").read_bytes())
            self.assertTrue((directory / "desugar.ast").read_bytes())
            self.assertTrue((directory / "parse.ast").read_bytes())
            self.assertTrue((directory / "lower.ir").read_bytes())
            self.assertEqual((directory / "output.s").read_bytes(), self.out.read_bytes())

    def test_bisect_actual_pipeline(self):
        # Artificial predicate: the real compiler has completed its second pass.
        self.src.write_text("print(1 + 2)\n")
        predicate = self.root / "predicate.py"
        predicate.write_text("import subprocess, sys\n"
                             "p = subprocess.run(sys.argv[1:], capture_output=True)\n"
                             "sys.stderr.buffer.write(p.stderr)\n"
                             "assert p.returncode == 0, p.stderr\n"
                             "raise SystemExit(b'opt=pipe passes=0 ' not in p.stderr and "
                             "b'opt=pipe passes=1 ' not in p.stderr)\n")
        cmd = [sys.executable, build.ROOT / "tools/bisect_passes.py", "--", sys.executable,
               predicate, COMPILER, "check", "-O2", self.src]
        p = subprocess.run(cmd, env=self.env, capture_output=True, timeout=45)
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        result = json.loads(p.stdout)
        self.assertEqual(result["status"], "found")
        self.assertEqual(result["first_failure"]["index"], 2)
        self.assertEqual(result["first_failure"]["name"], "inline")


    def test_incompatible_numeric_dictionary_rebinding(self):
        self.src.write_text('d = {"a": 1}\nd = {"b": -2.25}\nprint(d.get("b"))\n')
        rejected = subprocess.run([COMPILER, "check", self.src], env=self.env, capture_output=True, timeout=20)
        self.assertEqual(rejected.returncode, 2)
        self.assertIn(b"incompatible numeric dictionary rebinding: d", rejected.stderr)

    def test_implicit_fields_preserve_list_slices(self):
        self.src.write_text("""class Snapshot:
    def __init__(self) -> None:
        self.names: list[str] = []
        self.rest: list[str] = []
        self.first: str = ""

    def freeze(self, names: list[str]) -> None:
        self.names = names[:]
        tail = names[1:]
        self.rest = tail
        self.first = names[0]

s = Snapshot()
data = ["a", "b", "c"]
s.freeze(data)
data[0] = "changed"
print(s.first, s.names[0], s.rest[0])
""")
        expected = subprocess.check_output([sys.executable, self.src], timeout=10)
        for level in ("-O0", "-O2"):
            actual = subprocess.check_output([COMPILER, "run", level, self.src], cwd=self.root,
                                             env=self.env, timeout=30, stderr=subprocess.PIPE)
            self.assertEqual(actual, expected)
        self.src.write_text(self.src.read_text().replace("self.names = names[:]", "self.names = names[0]"))
        rejected = subprocess.run([COMPILER, "check", self.src], env=self.env, capture_output=True, timeout=20)
        self.assertEqual(rejected.returncode, 2)
        self.assertIn(b"implicit field Snapshot.names", rejected.stderr)

    def test_module_cache_includes_register_policy(self):
        src = build.ROOT / "tests/run/textwrap_fill_basic.py"
        cache = self.root / "modules"
        for index, flags in enumerate(({}, {"PYADAMAS_NO_RA": ""}, {"PYADAMAS_RA_CALLER": "1"}), 1):
            env = dict(self.env, PYADAMAS_MODCACHE=str(cache))
            env.pop("PYADAMAS_NO_RA", None)
            env.pop("PYADAMAS_RA_CALLER", None)
            env.update(flags)
            subprocess.run([COMPILER, "check", "-O2", src], env=env, cwd=self.root,
                           capture_output=True, timeout=30, check=True)
            self.assertEqual(len(list(cache.glob("textwrap-*/mod.o"))), index)

    def test_single_module_producer(self):
        from concurrent.futures import ThreadPoolExecutor
        src = build.ROOT / "tests/run/stdlib_string_ospath_mix.py"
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
        src = build.ROOT / "tests/run/generator_throw_yield_from.py"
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
        other = build.ROOT / "tests/run/stdlib_string_ospath_mix.py"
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
        subprocess.run([COMPILER, "batch", build.ROOT / "tests/run/extern_var_global_access.py", earlier,
                        self.src, self.out], env=self.env, cwd=self.root, check=True, timeout=30, capture_output=True)
        self.assertEqual(solo.with_suffix(".s.ir").read_bytes(), self.out.with_suffix(".s.ir").read_bytes())
        self.assertTrue(solo.read_bytes() == self.out.read_bytes())

    def test_imported_enum_preserves_nominal_type(self):
        (self.root / "colors.py").write_text("from enum import Enum\nclass Color(Enum):\n    RED = 1\n")
        self.src.write_text("import colors\nfor color in colors.Color:\n    print(color.name)\n")
        for level in ("-O0", "-O2"):
            subprocess.run([COMPILER, "asm", level, "-o", self.out, self.src], env=self.env,
                           cwd=self.root, capture_output=True, timeout=30, check=True)
            ir = self.out.with_suffix(".s.ir").read_text()
            self.assertRegex(ir, r"(?m)^global g[0-9]+ color : colors[.]Color$")

    def test_semantic_state_is_per_module(self):
        # Same process, no fork between modules. A prior big literal once
        # changed whether the *next* source accepted dynamic bitwise AND.
        big = self.root / "big.py"
        big.write_text("print(99999999999999999999999999999999999999)\n")
        self.src.write_text("def fun(a: object, b: object) -> object:\n"
                            "    return a & b\nprint(fun(5, 3))\n")
        first, last = self.root / "before.s", self.root / "after.s"
        p = subprocess.run([COMPILER, "batch", self.src, first, big, self.out, self.src, last],
                           env=self.env, cwd=self.root, capture_output=True, timeout=30)
        self.assertTrue(self.out.exists(), p.stderr)
        self.assertEqual(first.exists(), last.exists(), p.stderr)
        if first.exists():
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(first.read_bytes(), last.read_bytes())
        else:
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertIn(b"failures=2 of 3", p.stderr)

    def test_cli_last_level_wins(self):
        def assembly(*flags):
            subprocess.run([COMPILER, "asm", *flags, "-o", self.out, self.src], env=self.env,
                           cwd=self.root, capture_output=True, timeout=30, check=True)
            return self.out.read_bytes()
        plain = assembly()
        optimized = assembly("-O2")
        unoptimized = assembly("-O0")
        self.assertEqual(plain, optimized)
        self.assertNotEqual(unoptimized, optimized)
        self.assertEqual(unoptimized, assembly("-O2", "-O0"))
        self.assertEqual(optimized, assembly("-O0", "-O2"))

    def test_batch_rejects_threaded_parent(self):
        p = subprocess.run([COMPILER, "build-batch"], input=b"", capture_output=True,
                           env=dict(self.env, PYADAMAS_VT_M="2"), timeout=15)
        self.assertEqual(p.returncode, 2)
        self.assertIn(b"single-threaded", p.stderr)

    def test_imported_ctor_sites_do_not_escape_across_tag_restart(self):
        # At O0 a pending synthetic ctor site from the last cold import
        # used to append another unknown release to the recompiled wlen.
        src = build.ROOT / "tests/run/stdlib_batch_shutil_heapq.py"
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

    def test_runtime_trailing_arguments(self):
        self.src.write_text("import re\nprint(re.subn(\"a\", \"X\", \"AaA\", 0, re.I))\nprint(re.subn(\"^x\", \"Y\", \"x\\nx\", 0, re.M))\n")
        expected = subprocess.check_output([sys.executable, "-Wignore", self.src], timeout=10)
        for level in ("-O0", "-O2"):
            actual = subprocess.check_output([COMPILER, "run", level, self.src], cwd=self.root,
                                             env=self.env, timeout=30, stderr=subprocess.PIPE)
            self.assertEqual(actual, expected)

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
        self.src = build.ROOT / "tests/run/intloop_bce_dedup.py"
        flags = ("--opt-level=2",)
        expected, _ = self.generate(1, parallel=False, flags=flags)
        self.out.with_suffix(".s.ir").unlink()
        direct, ir = self.generate(1, parallel=False, flags=flags, extra={"CANON_IR_TEXT":"0"})
        self.assertIsNone(ir)
        self.assertTrue(direct == expected, "O2 memory and text handoff differ")

    def test_hidden_index_in_class_bodies(self):
        self.src.write_text((build.ROOT / "tests/run/mro_super_calls.py").read_text())
        self.assertEqual(self.generate(1, parallel=False), self.generate(3))

    def test_serial_fallback(self):
        ref = self.generate(1, parallel=False)
        self.assertEqual(ref, self.generate(4, parallel=False, extra={"PYADAMAS_VT_M":"1"}))
        self.assertEqual(self.generate(1, parallel=False, flags=("--opt=pipe",)),
                         self.generate(4, parallel=False, flags=("--opt=pipe",)))

    def test_tuple_projection_without_removing_escaping_tuple(self):
        self.src.write_text("""def project(a: int, b: int) -> int:
    return (a + 1, b * 3)[1]

def publish(a: int, b: int) -> tuple[int, int]:
    return (a, b)

print(project(3, 5), publish(4, 9))
""")
        _, ir = self.generate(1, parallel=False, flags=("--opt-level=2", "--opt=scalar_replace", "--opt-report"),
                              extra={"PYADAMAS_VERIFY_IR": "1"})
        self.assertIn(b"opt=scalar_replace tuples=1", self.trace)
        self.assertNotIn(b"tuple.new", ir.split(b" project_", 1)[1].split(b"\n}", 1)[0])
        self.assertIn(b"tuple.new", ir.split(b" publish_", 1)[1])
        exe = self.root / "projection"
        subprocess.run(["cc", "-o", exe, self.out, COMPILER.parent/"rt.o", "-lm", "-ldl",
                        "-lpthread"], check=True, cwd=self.root)
        self.assertEqual(subprocess.check_output([exe], timeout=10),
                         subprocess.check_output([sys.executable, self.src], timeout=10))

    def test_scalar_across_call_and_mutation(self):
        self.src.write_text("""def mixed(xs: list[int], n: int) -> int:
    current = n + 2
    if n > 0:
        current = n * 5
    xs.append(n)
    print(len(xs))
    return current + xs[0]

values = [11]
left = mixed(values, -2)
right = mixed(values, 6)
print(left, right, values)
""")
        expected = subprocess.check_output([sys.executable, self.src], timeout=10)
        for opt in ("none", "scalar_ssa"):
            self.out.with_suffix(".s.ir").unlink(missing_ok=True)
            _, ir = self.generate(1, parallel=False, flags=("--opt-level=2", "--opt=" + opt, "--opt-report"),
                                  extra={"PYADAMAS_VERIFY_IR": "1"})
            if opt == "scalar_ssa":
                self.assertIn(b"(ssa.edge)", ir.split(b" mixed_", 1)[1].split(b"\n}", 1)[0])
            exe = self.root / opt
            subprocess.run(["cc", "-o", exe, self.out, COMPILER.parent/"rt.o", "-lm", "-ldl",
                            "-lpthread"], check=True, cwd=self.root)
            self.assertEqual(subprocess.check_output([exe], timeout=10), expected)

    def test_scalar_ssa_swap_and_critical_edges(self):
        self.src.write_text("""def swap(n: int) -> int:
    x = 2
    y = 7
    i = 0
    while i < n:
        tmp = x
        x = y
        y = tmp
        i += 1
    return x * 10 + y

def choose(n: int) -> int:
    x = 6
    if n > 0:
        x = n + 1
    return x

for n in range(8):
    print(swap(n), choose(n))
""")
        expected = subprocess.check_output([sys.executable, self.src], timeout=10)
        for mode in ("0", "1"):
            env = {"PYADAMAS_VERIFY_IR": "1", "PYADAMAS_SCALAR_SSA": mode}
            self.out.with_suffix(".s.ir").unlink(missing_ok=True)
            _, ir = self.generate(1, parallel=False, flags=("--opt-level=2", "--opt-report"), extra=env)
            if mode == "1":
                self.assertRegex(self.trace, rb"opt=scalar_ssa promoted=[1-9][0-9]* phis=[1-9][0-9]* splits=[1-9]")
                self.assertIn(b"(ssa.edge)", ir)
            else:
                self.assertNotIn(b"scalar_ssa", self.trace)
                self.assertNotIn(b"(ssa.edge)", ir)
            exe = self.root / ("swap" + mode)
            subprocess.run(["cc", "-o", exe, self.out, COMPILER.parent/"rt.o", "-lm", "-ldl",
                            "-lpthread"], check=True, cwd=self.root)
            self.assertEqual(subprocess.check_output([exe], timeout=10), expected)

    def test_analysis_cache_matches_recomputation(self):
        self.src.write_text(SOURCE + "\ndef sum_items(xs: list[int]) -> int:\n"
                            "    value = 0\n    i = 0\n    while i < len(xs):\n"
                            "        value += xs[i]\n        i += 1\n"
                            "    return value\nprint(sum_items([1, 2, 3]))\n")
        flags = ("--opt-level=2", "--opt=pipe")
        env = {"PYADAMAS_VERIFY_IR": "1", "PYADAMAS_TRACE_ANALYSES": "1",
               "PYADAMAS_RECOMPUTE_ANALYSES": "0"}
        expected = self.generate(1, parallel=False, flags=flags, extra=env)
        self.assertTrue(expected[1])
        self.assertIn(b"analysis pass=licm", self.trace)
        self.assertRegex(self.trace, rb"hits=[1-9]")
        env["PYADAMAS_RECOMPUTE_ANALYSES"] = "1"
        self.out.with_suffix(".s.ir").unlink()
        self.assertEqual(expected, self.generate(1, parallel=False, flags=flags, extra=env))
        self.assertIn(b"analysis pass=licm", self.trace)
        self.assertNotRegex(self.trace, rb"hits=[1-9]")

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

    def test_global_created_by_another_function(self):
        self.src.write_text("def write() -> None:\n    global y\n    y = 2\n"
                            "def read() -> int:\n    local = y + 1\n    return local\n"
                            "write()\nprint(read())\n")
        for level in ("-O0", "-O2"):
            exe = self.root / ("global" + level)
            subprocess.run([COMPILER, "build", level, "-o", exe, self.src], env=self.env,
                           cwd=self.root, check=True, timeout=60, capture_output=True)
            self.assertEqual(subprocess.check_output([exe], timeout=20), b"3\n")

    def test_closure_shadowing_and_inferred_empty_containers(self):
        # Nested closures with same-name locals plus unannotated empty
        # list/dict/set inference, checked at both optimization levels.
        self.src.write_text("""def shadow(seed: int) -> int:
    x: int = seed
    def inner(x: int) -> int:
        def bump() -> int:
            return x + 1
        return bump()
    def outer_get() -> int:
        return x
    x = x + inner(4)
    return outer_get() * 10 + inner(2)

def empty_flow(n: int) -> str:
    xs = []
    ys = []
    for i in range(n):
        xs.append(i)
        ys.append(str(i))
    d = {}
    d["k"] = len(xs)
    s = set()
    s.add(n)
    return str(len(xs)) + ":" + ",".join(ys) + ":" + str(d["k"]) + ":" + str(len(s))

print(shadow(3), empty_flow(4))
""")
        expected = subprocess.check_output([sys.executable, self.src], timeout=15)
        for level in ("-O0", "-O2"):
            exe = self.root / ("closures" + level)
            subprocess.run([COMPILER, "build", level, "-o", exe, self.src], env=self.env,
                           cwd=self.root, check=True, timeout=60, capture_output=True)
            self.assertEqual(subprocess.check_output([exe], timeout=20), expected)

    def test_method_and_generator_captures(self):
        # Methods returning nested closures capture self/parameters; a
        # generator method and a generator function capture local state.
        self.src.write_text("""class Bag:
    def __init__(self, base: int) -> None:
        self.base: int = base
    def stream(self, n: int):
        i: int = n
        while i > 0:
            yield self.base + i
            i -= 1

class Maker:
    def __init__(self, k: int) -> None:
        self.k: int = k
    def make(self, offset: int):
        def add(extra: int) -> int:
            def leaf() -> int:
                return self.k + offset + extra
            return leaf()
        return add

def gen_pairs(base: int):
    def add(i: int) -> int:
        return base + i
    total: int = 0
    for i in range(3):
        total = total + add(i)
        yield total

for v in Bag(10).stream(3):
    print(v)
m = Maker(5)
f = m.make(2)
print(f(7))
for v in gen_pairs(5):
    print(v)
""")
        expected = subprocess.check_output([sys.executable, self.src], timeout=15)
        for level in ("-O0", "-O2"):
            exe = self.root / ("captures" + level)
            subprocess.run([COMPILER, "build", level, "-o", exe, self.src], env=self.env,
                           cwd=self.root, check=True, timeout=60, capture_output=True)
            self.assertEqual(subprocess.check_output([exe], timeout=20), expected)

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

    def test_sccp_gvn_dse_native_equivalence(self):
        positive = """def sccp_case(n: int) -> int:
    if 3 < 2:
        return n + 1
    return n - 1

def gvn_case(x: int) -> int:
    a: int = x + 1
    b: int = a + a
    return b

def dse_case() -> int:
    a: int = 1
    a = 2
    return a

print(sccp_case(5), gvn_case(3), dse_case())
"""
        negative = """def diamond(flag: int) -> int:
    a: int = 1
    if flag > 0:
        a = 5
    return a

def loop_write(n: int) -> int:
    s: int = 0
    total: int = 0
    while n > 0:
        total = total + s
        s = s + 1
        n = n - 1
    return total

def exception_recovery(n: int) -> int:
    a: int = 1
    try:
        if n == 0:
            raise ValueError("x")
        a = 2
    except ValueError:
        return a
    return a

print(diamond(0), diamond(1), loop_write(4), exception_recovery(0), exception_recovery(1))
"""

        def run_opt(flags, tag):
            self.out.with_suffix(".s.ir").unlink(missing_ok=True)
            _, ir = self.generate(1, parallel=False, flags=flags)
            trace = self.trace
            exe = self.root / tag
            subprocess.run(["cc", "-o", exe, self.out, COMPILER.parent / "rt.o",
                            "-lm", "-ldl", "-lpthread"], check=True, cwd=self.root)
            return ir, trace, subprocess.check_output([exe], timeout=10)

        self.src.write_text(positive)
        expected = subprocess.check_output([sys.executable, self.src], timeout=10)
        base_ir, _, base_out = run_opt((), "p22_base")
        self.assertEqual(base_out, expected)
        reports = {
            "sccp": (rb"opt=sccp folded_branches=[1-9][0-9]* unreachable_blocks=[0-9]+ changed_funcs=[1-9][0-9]*", b"branch "),
            "gvn": (rb"opt=gvn reused_exprs=[0-9]+ reused_loads=[1-9][0-9]* changed_funcs=[1-9][0-9]*", b"load.slot"),
            "dse": (rb"opt=dse deleted_stores=[1-9][0-9]* changed_funcs=[1-9][0-9]*", b"store.slot"),
        }
        for name, (pattern, opcode) in reports.items():
            with self.subTest(positive_pass=name):
                ir, trace, out = run_opt(("--opt=" + name, "--opt-report"), "p22_" + name)
                self.assertRegex(trace, pattern)
                self.assertEqual(out, expected)
                self.assertNotEqual(ir, base_ir)
                self.assertLess(ir.count(opcode), base_ir.count(opcode),
                                name + " did not change " + opcode.decode())
        chain_ir, chain_trace, chain_out = run_opt(
            ("--opt=sccp,gvn,dse", "--opt-report"), "p22_chain")
        self.assertEqual(chain_out, expected)
        self.assertIn(b"opt=chain sccp,gvn,dse", chain_trace)
        for pattern, _ in reports.values():
            self.assertRegex(chain_trace, pattern)
        self.assertLess(chain_ir.count(b"branch "), base_ir.count(b"branch "))
        self.assertLess(chain_ir.count(b"load.slot"), base_ir.count(b"load.slot"))
        self.assertLess(chain_ir.count(b"store.slot"), base_ir.count(b"store.slot"))

        # These passes are opt-in: the default -O2 pipeline must not report them.
        _, o2_trace, o2_out = run_opt(("--opt-level=2", "--opt-report"), "p22_o2")
        self.assertEqual(o2_out, expected)
        self.assertNotIn(b"opt=sccp", o2_trace)
        self.assertNotIn(b"opt=gvn", o2_trace)
        self.assertNotIn(b"opt=dse", o2_trace)

        self.src.write_text(negative)
        expected_negative = subprocess.check_output([sys.executable, self.src], timeout=10)
        for name in ("sccp", "gvn", "dse", "sccp,gvn,dse"):
            with self.subTest(negative_pass=name):
                _, trace, out = run_opt(("--opt=" + name, "--opt-report"),
                                        "p22_neg_" + name.replace(",", "_"))
                self.assertEqual(out, expected_negative, trace)

    def test_escape_native_equivalence(self):
        positive = """def list_case(x: int) -> int:
    return [x, x + 1, x + 2][1]

def len_case(x: int) -> int:
    return len([x, x + 1])

def tuple_case(flag: bool, x: int) -> int:
    return (flag, x + 1)[1]

def side(x: int) -> int:
    print("side", x)
    return x

def effect_case(x: int) -> int:
    return [side(x), side(x + 1)][1]

print(list_case(4), len_case(7), tuple_case(True, 3), tuple_case(False, 9))
print(effect_case(5))
"""
        negative = """def escape_case(x: int) -> int:
    xs: list[int] = [x, x + 1]
    return xs[1]

def mutate_case(x: int) -> int:
    xs: list[int] = [x, x + 1]
    xs[0] = 9
    return xs[0] + xs[1]

def index_case(x: int) -> int:
    return [x, x + 1][-1]

print(escape_case(4), mutate_case(4), index_case(5))
"""

        def run_opt(flags, tag):
            self.out.with_suffix(".s.ir").unlink(missing_ok=True)
            _, ir = self.generate(1, parallel=False, flags=flags)
            trace = self.trace
            exe = self.root / tag
            subprocess.run(["cc", "-o", exe, self.out, COMPILER.parent / "rt.o",
                            "-lm", "-ldl", "-lpthread"], check=True, cwd=self.root)
            return ir, trace, subprocess.check_output([exe], timeout=10)

        self.src.write_text(positive)
        expected = subprocess.check_output([sys.executable, self.src], timeout=10)
        base_ir, _, base_out = run_opt((), "esc_base")
        self.assertEqual(base_out, expected)
        esc_ir, esc_trace, esc_out = run_opt(("--opt=escape", "--opt-report"), "esc_single")
        self.assertEqual(esc_out, expected)
        self.assertRegex(esc_trace,
                         rb"opt=escape lists=[1-9][0-9]* tuples=[1-9][0-9]* changed_funcs=[1-9][0-9]*")
        self.assertLess(esc_ir.count(b"list.new"), base_ir.count(b"list.new"))
        self.assertLess(esc_ir.count(b"tuple.new"), base_ir.count(b"tuple.new"))
        effect_base = base_ir.split(b"effect_case_", 1)[1].split(b"\n}", 1)[0]
        effect_esc = esc_ir.split(b"effect_case_", 1)[1].split(b"\n}", 1)[0]
        self.assertIn(b"list.new", effect_base)
        self.assertNotIn(b"list.new", effect_esc)
        self.assertEqual(effect_esc.count(b"call.direct"), 2)
        chain_ir, chain_trace, chain_out = run_opt(
            ("--opt=sccp,gvn,dse,escape,scalar_ssa", "--opt-report"), "esc_chain")
        self.assertEqual(chain_out, expected)
        self.assertIn(b"opt=chain sccp,gvn,dse,escape,scalar_ssa", chain_trace)
        self.assertRegex(chain_trace,
                         rb"opt=escape lists=[1-9][0-9]* tuples=[1-9][0-9]* changed_funcs=[1-9][0-9]*")
        self.assertLess(chain_ir.count(b"list.new"), base_ir.count(b"list.new"))
        self.assertLess(chain_ir.count(b"tuple.new"), base_ir.count(b"tuple.new"))
        effect_chain = chain_ir.split(b"effect_case_", 1)[1].split(b"\n}", 1)[0]
        self.assertNotIn(b"list.new", effect_chain)
        self.assertEqual(effect_chain.count(b"call.direct"), 2)
        _, o2_trace, o2_out = run_opt(("--opt-level=2", "--opt-report"), "esc_o2")
        self.assertEqual(o2_out, expected)
        self.assertNotIn(b"opt=escape", o2_trace)

        self.src.write_text(negative)
        expected_negative = subprocess.check_output([sys.executable, self.src], timeout=10)
        _, neg_trace, neg_out = run_opt(("--opt=escape", "--opt-report"), "esc_neg")
        self.assertEqual(neg_out, expected_negative)
        self.assertIn(b"opt=escape lists=0 tuples=0 changed_funcs=0", neg_trace)

    def test_o2_slot_alias_clobber_reproducers(self):
        branch = """def branch_step(flag: int, x: int) -> int:
    a: int = 1
    a = 2
    if 2 < 3:
        b: int = x + a
    else:
        b = x - a
    if flag > 0:
        c: int = b * 2
    else:
        c = b + 3
    d: int = c + c
    e: int = d + 1
    f: int = e + e
    return b + f

def branch_loop(n: int) -> int:
    total: int = 0
    i: int = 0
    while i < n:
        x: int = (i * 19 + 5) % 101
        flag: int = i % 2
        total = (total + branch_step(flag, x)) % 1000003
        i = i + 1
    return total

print(branch_loop(100))
"""
        scalar = """def scalar(x: int) -> int:
    y: int = 2
    a: int = x + y
    return a + y

def loop(n: int) -> int:
    t: int = 0
    i: int = 0
    while i < n:
        x: int = (i * 37 + 11) % 1009
        t = (t + scalar(x)) % 1000003
        i = i + 1
    return t

print(loop(100))
"""
        branch_float = """def branch_step(flag: int, x: float) -> float:
    a: float = 1.0
    a = 2.0
    if 2 < 3:
        b: float = x + a
    else:
        b = x - a
    if flag > 0:
        c: float = b * 2.0
    else:
        c: float = b + 3.0
    d: float = c + c
    e: float = d + 1.0
    f: float = e + e
    return b + f

def branch_loop(n: int) -> float:
    total: float = 0.0
    i: int = 0
    while i < n:
        x: float = float((i * 19 + 5) % 101)
        flag: int = i % 2
        total = (total + branch_step(flag, x)) % 1000003.0
        i = i + 1
    return total

print(branch_loop(100))
"""
        scalar_float = """def scalar(x: float) -> float:
    y: float = 2.0
    a: float = x + y
    return a + y

def loop(n: int) -> float:
    t: float = 0.0
    i: int = 0
    while i < n:
        x: float = float((i * 37 + 11) % 1009)
        t = t + scalar(x)
        i = i + 1
    return t

print(loop(100))
"""
        cases = [
            ("branch_int", branch, ("10", "11"), b"36619\n"),
            ("scalar_int", scalar, ("1", "2"), b"47426\n"),
            ("branch_float", branch_float, ("10", "11"), b"36619.0\n"),
            ("scalar_float", scalar_float, ("1", "2"), b"47426.0\n"),
        ]
        for name, source, limits, expected in cases:
            with self.subTest(case=name):
                self.src.write_text(source)
                cpython = subprocess.check_output([sys.executable, self.src], timeout=10)
                self.assertEqual(cpython, expected)
                checks = [("limit_" + lim, {"PYADAMAS_PASS_LIMIT": lim}) for lim in limits]
                checks.append(("full_o2", {}))
                for label, extra in checks:
                    with self.subTest(case=name, check=label):
                        self.out.with_suffix(".s.ir").unlink(missing_ok=True)
                        self.generate(1, parallel=False,
                                      flags=("--opt-level=2", "--opt=pipe"),
                                      extra=extra)
                        exe = self.root / (name + "_" + label)
                        subprocess.run(["cc", "-o", exe, self.out,
                                        COMPILER.parent / "rt.o", "-lm", "-ldl", "-lpthread"],
                                       check=True, cwd=self.root)
                        self.assertEqual(subprocess.check_output([exe], timeout=10), cpython)

    def test_guarded_receiver_list_fold(self):
        source = (build.ROOT / "tests/run/guarded_receiver.py").read_text()
        self.src.write_text(source)
        expected = subprocess.check_output([sys.executable, self.src], timeout=10)
        asm, _ = self.generate(1, parallel=False,
                               flags=("--opt-level=2", "--opt=pipe"))
        for name in (b"check_positive", b"check_mixed"):
            start = asm.find(b"# ---- " + name)
            self.assertGreaterEqual(start, 0, name)
            end = asm.find(b"# ---- ", start + 1)
            section = asm[start:end if end >= 0 else len(asm)]
            self.assertIn(b"vsum_loop", section, name)
            self.assertIn(b"vsum_slow", section, name)
        exe = self.root / "guarded_receiver"
        subprocess.run(["cc", "-o", exe, self.out, COMPILER.parent / "rt.o",
                        "-lm", "-ldl", "-lpthread"], check=True, cwd=self.root)
        self.assertEqual(subprocess.check_output([exe], timeout=10), expected)

    def test_obj_dispatch_list_fold_hits(self):
        self.src.write_text((build.ROOT / "bench/realistic/obj_dispatch.py").read_text())
        asm, _ = self.generate(1, parallel=False,
                               flags=("--opt-level=2", "--opt=pipe"))
        self.assertIn(b"vsum_loop", asm)
        self.assertIn(b"vsum_slow", asm)

    def test_o3_pipeline_aliases_and_report(self):
        self.src.write_text(O3_SOURCE)
        expected = subprocess.check_output([sys.executable, self.src], timeout=10)
        asm2, ir2 = self.generate(1, parallel=False,
                                  flags=("--opt-level=2", "--opt-report"))
        trace2 = self.trace
        self.assertIn(b"opt=pipe passes=32", trace2)
        self.assertNotIn(b"opt=escape", trace2)
        asm3, ir3 = self.generate(1, parallel=False,
                                  flags=("--opt-level=3", "--opt-report"))
        trace3 = self.trace
        self.assertIn(b"opt=pipe3 passes=33", trace3)
        self.assertRegex(trace3, rb"opt=escape .*objects=[1-9][0-9]*")
        self.assertIn(b"opt=scalar_ssa", trace3)
        for opt in (b"opt=sccp", b"opt=gvn", b"opt=dse"):
            self.assertNotIn(opt, trace3)
        self.assertLess(ir3.count(b"obj.new"), ir2.count(b"obj.new"))
        asm_alias, ir_alias = self.generate(
            1, parallel=False, flags=("--opt=pipe3", "--opt-report"))
        self.assertEqual(asm3, asm_alias)
        self.assertEqual(ir3, ir_alias)
        self.assertIn(b"opt=pipe3 passes=33", self.trace)
        self.assertIn(b"opt=escape", self.trace)
        subprocess.run([COMPILER, "asm", "-O3", "-o", self.out, self.src],
                       cwd=self.root, env=self.env, check=True,
                       capture_output=True, timeout=30)
        self.assertEqual(self.out.read_bytes(), asm3)
        for flags, want in ((("-O3", "-O2"), asm2), (("-O2", "-O3"), asm3)):
            subprocess.run([COMPILER, "asm", *flags, "-o", self.out, self.src],
                           cwd=self.root, env=self.env, check=True,
                           capture_output=True, timeout=30)
            self.assertEqual(self.out.read_bytes(), want)
        self.generate(1, parallel=False,
                      flags=("--lower-opt=3", "--opt-report"))
        self.assertNotIn(b"opt=pipe3", self.trace)
        self.assertNotIn(b"opt=escape", self.trace)
        exe = self.root / "o3"
        subprocess.run([COMPILER, "build", "-O3", "-o", exe, self.src],
                       cwd=self.root, env=self.env, check=True,
                       capture_output=True, timeout=30)
        self.assertEqual(subprocess.check_output([exe], timeout=10), expected)
        self.assertEqual(subprocess.check_output(
            [COMPILER, "run", "-O3", self.src], cwd=self.root, env=self.env,
            timeout=30, stderr=subprocess.PIPE), expected)
        subprocess.run([COMPILER, "check", "-O3", self.src], cwd=self.root,
                       env=self.env, check=True, capture_output=True, timeout=30)
        for bad in ("-O1", "-Os", "-Ofast"):
            p = subprocess.run([COMPILER, "build", bad, "-o", self.root / "bad",
                                self.src], cwd=self.root, env=self.env,
                               capture_output=True, timeout=30)
            self.assertEqual(p.returncode, 3, p.stderr)
            self.assertIn(bad.encode(), p.stderr)

    def test_o3_batch_cache_and_pass_limit(self):
        self.src.write_text("print(42)\n")
        out = self.root / "batch"
        p = subprocess.run([COMPILER, "build-batch"],
                           input="-O3\t" + str(self.src) + "\t" + str(out) + "\n",
                           text=True, cwd=self.root, env=self.env,
                           capture_output=True, timeout=60)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "0"), p.stderr)
        self.assertEqual(subprocess.check_output([out], timeout=10), b"42\n")
        cmd = [COMPILER, str(self.src), str(self.out), "--mode=canonical",
               "--opt-report"]
        for flag, limit, report in (
                ("--opt-level=2", "32", b"opt=pipe passes=32"),
                ("--opt-level=3", "33", b"opt=pipe3 passes=33")):
            q = subprocess.run([*cmd, flag], cwd=self.root,
                               env=dict(self.env, PYADAMAS_PASS_LIMIT=limit),
                               capture_output=True, timeout=30)
            self.assertEqual(q.returncode, 0, q.stderr)
            self.assertIn(report, q.stderr)
        for flag, limit, length in (
                ("--opt-level=2", "33", "32"),
                ("--opt-level=3", "34", "33")):
            q = subprocess.run([*cmd, flag], cwd=self.root,
                               env=dict(self.env, PYADAMAS_PASS_LIMIT=limit),
                               capture_output=True, timeout=30)
            self.assertEqual(q.returncode, 2, q.stderr)
            self.assertIn(("pipeline length " + length).encode(), q.stderr)
        mod = self.root / "o3mod.py"
        mod.write_text(O3_SOURCE.rsplit("print", 1)[0])
        use = self.root / "use_o3mod.py"
        use.write_text("import o3mod\nprint(o3mod.hot(1000))\n")
        expected = subprocess.check_output([sys.executable, use], cwd=self.root, timeout=10)
        cache = self.root / "modcache"
        env = dict(self.env, PYADAMAS_MODCACHE=str(cache))
        counts = []
        for level in ("-O2", "-O3", "-O3"):
            exe = self.root / ("mod" + str(len(counts)))
            subprocess.run([COMPILER, "build", level, "-o", exe, use],
                           cwd=self.root, env=env, check=True,
                           capture_output=True, timeout=60)
            self.assertEqual(subprocess.check_output([exe], timeout=10), expected)
            counts.append(len(list(cache.glob("*/mod.o"))))
        self.assertGreater(counts[0], 0)
        self.assertGreater(counts[1], counts[0])
        self.assertEqual(counts[2], counts[1])

    def test_gvn_native_cross_call(self):
        root = build.ROOT / "bootstrap/effects40"
        cases = (("gvn_positive.py", b"reused_loads=1 "),
                 ("gvn_crossblock.py", b"reused_loads=1 "),
                 ("gvn_negative.py", b"reused_loads=0 "))
        for name, want in cases:
            with self.subTest(case=name):
                self.src.write_text((root / name).read_text())
                expected = subprocess.check_output([sys.executable, self.src], timeout=10)
                _, base_ir = self.generate(1, parallel=False)
                _, ir = self.generate(1, parallel=False,
                                      flags=("--opt=gvn", "--opt-report"))
                self.assertIn(want, self.trace)
                def hot(text):
                    at = text.find(b" hot_")
                    self.assertGreaterEqual(at, 0)
                    at = text.rfind(b"func f", 0, at)
                    return text[at:text.find(b"\n}\n", at)]
                before, after = hot(base_ir), hot(ir)
                self.assertIn(b"call.direct", after)
                if name == "gvn_negative.py":
                    self.assertEqual(after.count(b"load.slot"), before.count(b"load.slot"))
                else:
                    self.assertLess(after.count(b"load.slot"), before.count(b"load.slot"))
                exe = self.root / name
                subprocess.run(["cc", "-o", exe, self.out, COMPILER.parent / "rt.o",
                                "-lm", "-ldl", "-lpthread"], check=True, cwd=self.root)
                self.assertEqual(subprocess.check_output([exe], timeout=10), expected)

    def test_arm64_emission_without_toolchain(self):
        tools = str(build.ROOT / "tools")
        if tools not in sys.path:
            sys.path.insert(0, tools)
        import check_arm64_target
        for index, text in enumerate(check_arm64_target.CASES):
            self.src.write_text(text, encoding="utf8")
            for level in ("-O0", "-O2"):
                with self.subTest(case=index, level=level):
                    out = self.root / ("arm" + str(index) + level + ".s")
                    p = subprocess.run(
                        [COMPILER, "asm", "--target=aarch64-linux", level, "-o", out, self.src],
                        cwd=self.root, env=self.env, capture_output=True, timeout=30)
                    self.assertEqual(p.returncode, 0, p.stderr)
                    asm = out.read_text(encoding="utf8")
                    self.assertIn(".arch armv8-a", asm)
                    self.assertNotIn("__package__", asm)
        self.src.write_text(
            "def pick(x: float) -> str:\n"
            "    if x:\n"
            "        return \"big\"\n"
            "    return \"zero\"\n"
            "def s(x: str) -> str:\n"
            "    return x if x else \"empty\"\n"
            "print(pick(0.0), pick(2.5), s(\"\"), s(\"a\"))\n",
            encoding="utf8")
        for level in ("-O0", "-O2"):
            with self.subTest(truth=level):
                out = self.root / ("armtruth" + level + ".s")
                p = subprocess.run(
                    [COMPILER, "asm", "--target=aarch64-linux", level, "-o", out, self.src],
                    cwd=self.root, env=self.env, capture_output=True, timeout=30)
                self.assertEqual(p.returncode, 0, p.stderr)
                asm = out.read_text(encoding="utf8")
                self.assertIn("fcmp d0, #0.0", asm)
                self.assertIn("ldr x9, [x9]", asm)


def _run_parallel_tests(jobs):
    names = unittest.defaultTestLoader.getTestCaseNames(CodegenTests)
    if jobs <= 1 or len(names) <= 1:
        unittest.main()
        return
    t0 = time.monotonic()

    def run_one(name):
        proc = subprocess.run(
            [sys.executable, __file__, str(COMPILER), f"CodegenTests.{name}"],
            capture_output=True, text=True,
        )
        return name, proc.returncode, proc.stdout, proc.stderr

    failed = []
    with ThreadPoolExecutor(max_workers=min(jobs, len(names))) as pool:
        for name, rc, out, err in pool.map(run_one, names):
            if rc == 0:
                sys.stderr.write(".")
                sys.stderr.flush()
            else:
                sys.stderr.write("F")
                sys.stderr.flush()
                failed.append((name, rc, out, err))
    elapsed = time.monotonic() - t0
    sys.stderr.write("\n")
    for name, rc, out, err in failed:
        sys.stderr.write(f"=== FAIL CodegenTests.{name} (rc={rc}) ===\n{out}{err}\n")
    sys.stderr.write("-" * 70 + f"\nRan {len(names)} tests in {elapsed:.3f}s (jobs={min(jobs, len(names))})\n\n")
    if failed:
        sys.stderr.write(f"FAILED (failures={len(failed)})\n")
        sys.exit(1)
    sys.stderr.write("OK\n")


COMPILER = Path(os.environ.get("PYADAMAS_BUILD_DIR", "build/native")).resolve() / "pyadamas"
if __name__ == "__main__":
    argv = sys.argv[1:]
    jobs = 1
    rest = []
    i = 0
    while i < len(argv):
        if argv[i] == "--jobs" and i + 1 < len(argv):
            jobs = max(1, int(argv[i + 1]))
            i += 2
        elif argv[i].startswith("--jobs="):
            jobs = max(1, int(argv[i].split("=", 1)[1]))
            i += 1
        else:
            rest.append(argv[i])
            i += 1
    if rest and not rest[0].startswith("-"):
        COMPILER = Path(rest.pop(0)).resolve()
    sys.argv = [sys.argv[0], *rest]
    if jobs > 1 and not rest:
        _run_parallel_tests(jobs)
    else:
        unittest.main()
