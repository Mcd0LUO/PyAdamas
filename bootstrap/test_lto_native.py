"""P32 native cross-module LTO checks (accepts a candidate compiler path)."""

from pathlib import Path
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

MODULE_POS = """def add(a: int, b: int) -> int:
    return a + b

def xor(a: int, b: int) -> int:
    return a ^ b

def const_step() -> int:
    return 7

def ident(a: int) -> int:
    return a

def const_one(a: int) -> int:
    return 7
"""

ENTRY_POS = """from lto_lib import add, xor, const_step, ident, const_one

def bump() -> int:
    print("bump")
    return 5

s = 0
i = 0
while i < 1000:
    s = add(s, i)
    s = xor(s, const_step())
    s = ident(s)
    i += 1
print(s)
print(const_one(bump()))
"""

MODULE_REBIND = """def add(a: int, b: int) -> int:
    return a + b

add = add
"""
ENTRY_REBIND = """from bad_lib import add
print(add(3, 4))
"""

MODULE_FLOAT = """def add(a: float, b: float) -> float:
    return a + b
"""
ENTRY_FLOAT = """from bad_lib import add
print(add(1.5, 2.5))
"""

ENTRY_TWO_IMPORTS = """from lto_lib import add
from lto_lib import const_step
print(add(3, 4))
"""


class LtoNativeTests(unittest.TestCase):
    def make_as_wrapper(self, root, capture):
        real_as = shutil.which("as")
        if not real_as:
            self.skipTest("as not found")
        path = root / "aswrap.sh"
        script = ["#!/bin/sh",
                  "last=\"\"",
                  "for a in \"$@\"; do last=\"$a\"; done",
                  "if [ -n \"$LTO_CAPTURE_DIR\" ] && [ -n \"$last\" ]; then",
                  "  b=$(basename \"$last\")",
                  "  if [ \"$b\" = \"prog.s\" ]; then cp \"$last\" \"$LTO_CAPTURE_DIR/entry.s\"; fi",
                  "  case \"$b\" in mod-*.s) cp \"$last\" \"$LTO_CAPTURE_DIR/$b\";; esac",
                  "fi",
                  "exec " + shlex.quote(real_as) + " \"$@\""]
        path.write_text("\n".join(script) + "\n")
        path.chmod(0o755)
        return path

    def build_env(self, root, capture, modcache, lto):
        wrapper = self.make_as_wrapper(root, capture)
        env = {k: v for k, v in os.environ.items()
               if k != "PYADAMAS_LTO" and not k.startswith("PYADAMAS_PGO")}
        env["PYADAMAS_AS"] = str(wrapper)
        env["LTO_CAPTURE_DIR"] = str(capture)
        env["PYADAMAS_MODCACHE"] = str(modcache)
        env["TMPDIR"] = str(root)
        if lto:
            env["PYADAMAS_LTO"] = "1"
        return env

    def build_case(self, module_name, module_src, entry_src, level, lto,
                   root=None, modcache=None, capture=None, exe_name="case.out"):
        if root is None:
            td = tempfile.TemporaryDirectory()
            self.addCleanup(td.cleanup)
            root = Path(td.name)
        (root / (module_name + ".py")).write_text(module_src)
        entry = root / "entry.py"
        entry.write_text(entry_src)
        if capture is None:
            capture = root / "cap"
        capture.mkdir(exist_ok=True)
        if modcache is None:
            modcache = root / "modcache"
        modcache.mkdir(exist_ok=True)
        env = self.build_env(root, capture, modcache, lto)
        exe = root / exe_name
        proc = subprocess.run(
            [str(COMPILER), "build", "-O" + str(level), "-o", str(exe), str(entry)],
            env=env, capture_output=True, timeout=180)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        entry_asm = (capture / "entry.s").read_text(encoding="utf-8") if (capture / "entry.s").exists() else ""
        mod_asms = [p.read_text(encoding="utf-8") for p in sorted(capture.glob("mod-*.s"))]
        return exe, entry_asm, mod_asms, proc.stderr.decode("utf-8", "replace"), root

    def expected(self, root):
        return subprocess.check_output([sys.executable, str(root / "entry.py")],
                                       cwd=str(root), timeout=120)

    def run_exe(self, exe):
        return subprocess.check_output([str(exe)], timeout=120)

    def test_positive_lto_o2_o3_and_o0_fallback(self):
        for level in (2, 3):
            with self.subTest(level=level):
                exe0, asm0, _, _, root = self.build_case("lto_lib", MODULE_POS, ENTRY_POS, level, False)
                expected = self.expected(root)
                self.assertEqual(self.run_exe(exe0), expected)
                self.assertGreater(asm0.count("call *"), 0)
                exe1, asm1, mod1, report, root = self.build_case("lto_lib", MODULE_POS, ENTRY_POS, level, True)
                self.assertEqual(self.run_exe(exe1), expected)
                self.assertEqual(asm1.count("call *"), 0, report)
                self.assertIn("call pa_import_module", asm1)
                self.assertTrue(any("pyadamas$lto_1lib$v$0$g$add" in t for t in mod1))
                self.assertTrue(any("pyadamas$lto_1lib$v$0$init" in t for t in mod1))
        exe_o0, asm_o0, _, _, root = self.build_case("lto_lib", MODULE_POS, ENTRY_POS, 0, True)
        self.assertEqual(self.run_exe(exe_o0), self.expected(root))
        self.assertGreater(asm_o0.count("call *"), 0)

    def test_negative_closed_world_cases_keep_indirect_call(self):
        cases = [
            ("bad_lib", MODULE_REBIND, ENTRY_REBIND),
            ("bad_lib", MODULE_FLOAT, ENTRY_FLOAT),
            ("lto_lib", MODULE_POS, ENTRY_TWO_IMPORTS),
        ]
        for module_name, module_src, entry_src in cases:
            with self.subTest(entry=entry_src.splitlines()[0]):
                exe0, asm0, _, _, root = self.build_case(module_name, module_src, entry_src, 2, False)
                expected = self.expected(root)
                self.assertEqual(self.run_exe(exe0), expected)
                exe1, asm1, _, report, root = self.build_case(module_name, module_src, entry_src, 2, True)
                self.assertEqual(self.run_exe(exe1), expected)
                self.assertEqual(asm1.count("call *"), asm0.count("call *"), report)
                self.assertGreater(asm1.count("call *"), 0)

    def test_shared_modcache_source_change_and_cleanup(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        modcache = root / "shared-modcache"
        modcache.mkdir()
        old_src = "def add(a: int, b: int) -> int:\n    return a + b\n"
        new_src = "def add(a: int, b: int) -> int:\n    return a - b\n"
        entry_src = "from cache_lib import add\nprint(add(10, 7))\n"
        exe0, asm0, _, _, _ = self.build_case(
            "cache_lib", old_src, entry_src, 2, False, root=root,
            modcache=modcache, capture=root / "cap0", exe_name="case0.out")
        self.assertEqual(self.run_exe(exe0), b"17\n")
        self.assertGreater(asm0.count("call *"), 0)
        (root / "cache_lib.py").write_text(new_src)
        exe1, asm1, _, report, _ = self.build_case(
            "cache_lib", new_src, entry_src, 2, True, root=root,
            modcache=modcache, capture=root / "cap1", exe_name="case1.out")
        self.assertEqual(self.run_exe(exe1), b"3\n")
        self.assertEqual(asm1.count("call *"), 0, report)
        self.assertEqual(list(root.glob("**/lto-*")), [])
        # A failing LTO module compile must not leave the exclusive temp tree behind.
        (root / "bad_cache_lib.py").write_text("def add(a: int, b: int) -> int:\n    return a +\n")
        (root / "entry.py").write_text("from bad_cache_lib import add\nprint(add(1, 2))\n")
        cap2 = root / "cap2"
        cap2.mkdir()
        env = self.build_env(root, cap2, modcache, True)
        proc = subprocess.run(
            [str(COMPILER), "build", "-O2", "-o", str(root / "case2.out"), str(root / "entry.py")],
            env=env, capture_output=True, timeout=180)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(list(root.glob("**/lto-*")), [])
        self.assertEqual(list(root.glob("pyadamas-sh-*")), [])


COMPILER = Path(os.environ.get("PYADAMAS_BUILD_DIR", "build/native")).resolve() / "pyadamas"
if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        COMPILER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
