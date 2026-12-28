"""Exercise the real cache and graph walk with a model frontend and assembler."""

import os
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch


SRC = Path(__file__).resolve().parents[1] / "src"


def refs(*names):
    return "".join(f"\tleaq pyadamas${name}$v$0$ready(%rip)\n" for name in names)


class ModuleCacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.sub = self.root / "sub"
        self.sub.mkdir()
        self.entry = self.sub / "entry.s"
        self.entry.write_text(refs("a"))
        self.cache = self.root / "cache"
        self.a = self.sub / "a.py"
        self.a.write_text("import b")
        self.b = self.root / "b.py"
        self.b.write_text("T = 1")
        self.calls = []
        self.errors = []
        self.build = NS(lower=NS(stdlib="", module_map={}, exit_elide=False, list_suffix=True),
                        level="0", opt2=0, passes="", tags=1, pkg_stamp="", json_errors=False,
                        tools=NS(object_key=lambda: "tools"))
        # The native makedirs second argument is exist_ok, not a POSIX mode.
        native_os = NS(path=os.path, name="posix", getpid=os.getpid, rename=os.rename,
                       replace=lambda *args: os.replace(*args),
                       makedirs=lambda path, ok: os.makedirs(path, exist_ok=ok))
        self.d = d = dict(os=native_os, CLI_NL="\n")
        for shard in ("driver/mod.py", "lower/pymod.py"):
            path = SRC / shard
            exec(compile(path.read_text(), str(path), "exec"), d)
        d.update(read_source=lambda path: Path(path).read_text(),
                 cli_modcache_dir=lambda: str(self.cache), cli_env=lambda name: "",
                 cli_rm=lambda path: Path(path).unlink(missing_ok=True),
                 cli_err=self.fail, pc_module_failure=lambda build, src, msg: self.errors.append(msg),
                 vt_isolated=lambda: False, cli_compiler_stamp=lambda: "stamp", tt_env=lambda: -1,
                 mangle_component=str, lto_build_ok=lambda build: 0,
                 u_utf8=lambda s: s.encode(), u_mul64=lambda x, y: (x * y) % (1 << 64),
                 pa_jobs=NS(open_directory=lambda *args: -1),
                 PyImportContext=lambda *args: NS(source_inputs=[]),
                 ModuleContext=lambda build, name: NS(name=name, cache_source=[], cache_inputs=[]),
                 pc_compile_file=self.compile, cli_assemble_for=self.assemble,
                 mod_split=str.split, PY_MODULE_PATHS={})

    def compile(self, ctx, src, out, stats):
        self.calls.append(ctx.name)
        imports = NS(options=self.build.lower, source_inputs=ctx.cache_inputs)
        names = []
        for line in ctx.cache_source[0].splitlines():
            if line.startswith("import "):
                name = line.split()[1]
                names.append(name)
                path = self.d["pymod_find_source"](imports, src, name)
                if path:
                    self.d["pymod_read_input"](imports, src, name, path)
        Path(out).write_text(refs(*names))
        return 0

    def assemble(self, src, obj, build):
        Path(obj).write_text(Path(src).read_text())
        return 0

    def walk(self, rc=0):
        objects, status = self.d["cli_module_objects"](str(self.entry), str(self.sub), self.build)
        self.assertEqual(status, rc, self.errors)
        return objects

    def test_commit_empty_and_partial(self):
        self.a.write_text("pass")
        objects = self.walk()
        manifest, = self.cache.glob("*/current")
        self.assertTrue(manifest.read_text().endswith("\ncomplete:0"))
        self.assertEqual(objects, self.walk())
        self.assertEqual(self.calls, ["a"])
        for malformed in ("", "1-0\n", "1-0\ncomplete:1"):
            manifest.write_text(malformed)
            self.assertNotEqual(objects, self.walk())
        self.assertEqual(len(self.calls), 4)

    def test_failed_closure_and_abi_retry_never_publish(self):
        self.b.unlink()
        self.walk(3)
        self.b.write_text("import a")
        self.build.lower.module_map["a"] = str(self.a)
        self.walk(3)
        self.assertIn("circular", self.errors[-1])
        self.build.tags = 0
        self.b.write_text("isinstance(1, int)")
        self.walk(4)
        self.assertFalse(list(self.cache.glob("*/current")))
        self.build.tags = 1
        self.walk()
        self.assertEqual(self.calls.count("a"), 4)

    def test_changed_interface_before_child_compile(self):
        def mutate(src, obj, build):
            if Path(src).read_text():
                self.b.write_text("T = 2")
            return self.assemble(src, obj, build)
        self.d["cli_assemble_for"] = mutate
        self.walk(3)
        self.assertFalse(list(self.cache.glob("*/current")))
        self.walk()
        self.assertEqual(self.calls.count("a"), 2)

    def test_source_changed_before_commit(self):
        def mutate(src, obj, build):
            self.a.write_text("pass")
            return self.assemble(src, obj, build)
        self.d["cli_assemble_for"] = mutate
        self.walk(3)
        self.assertFalse(list(self.cache.glob("*/current")))

    def test_negative_lookup_and_interface_only_import(self):
        def compile_interface(ctx, src, out, stats):
            self.calls.append(ctx.name)
            imports = NS(options=self.build.lower, source_inputs=ctx.cache_inputs)
            path = self.d["pymod_find_source"](imports, src, "optional")
            if path:
                self.d["pymod_read_input"](imports, src, "optional", path)
            Path(out).write_text("")
            return 0
        self.d["pc_compile_file"] = compile_interface
        first = self.walk()
        self.assertEqual(first, self.walk())
        optional = self.root / "optional.py"
        optional.write_text("T = 1")
        second = self.walk()
        self.assertNotEqual(first, second)
        optional.write_text("T = 2")
        self.assertNotEqual(second, self.walk())

    def test_shadow_same_content_and_immutable_readers(self):
        first = self.walk()
        self.assertEqual(first, self.walk())
        (self.sub / "b.py").write_text(self.b.read_text())
        second = self.walk()
        self.assertNotEqual(first[0], second[0])
        self.assertTrue(all(Path(p).exists() for p in first))
        self.b.write_text("T = 2")
        self.assertEqual(second, self.walk())
        self.assertEqual(self.calls, ["a", "b", "a", "b"])

    def test_failed_switch_preserves_old_manifest(self):
        first = self.walk()
        self.b.write_text("T = 2")
        with patch.object(os, "replace", side_effect=OSError):
            self.assertNotEqual(first, self.walk())
        self.b.write_text("T = 1")
        self.assertEqual(first, self.walk())

    def test_transitive_change_does_not_invalidate_unrelated_module(self):
        self.entry.write_text(refs("a", "other"))
        (self.sub / "other.py").write_text("pass")
        self.b.write_text("import c")
        c = self.root / "c.py"
        c.write_text("T = 1")
        self.walk()
        self.calls.clear()
        c.write_text("T = 2")
        self.walk()
        self.assertEqual(self.calls, ["a", "b", "c"])


if __name__ == "__main__":
    unittest.main()
