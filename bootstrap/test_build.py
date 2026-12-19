"""The seed is checked before execution; a raw offline copy follows the same rule."""
from pathlib import Path
import tempfile
import unittest

import build


class SeedTests(unittest.TestCase):
    def test_reject_wrong_binary(self):
        with tempfile.TemporaryDirectory() as work:
            source = Path(work) / "wrong"
            source.write_bytes(b"not a verified compiler")
            target = Path(work) / "seed"
            with self.assertRaisesRegex(SystemExit, "digest mismatch"):
                build.unpack(source, target)
            self.assertFalse(target.stat().st_mode & 0o111)

    def test_distinct_seed_roles(self):
        import hashlib
        import lzma
        from unittest.mock import patch
        current = build.seed_info()
        historical = build.seed_info(build.REFERENCE)
        self.assertNotEqual(current["seed_sha256"], historical["seed_sha256"])
        with tempfile.TemporaryDirectory() as tmp, patch.object(build, "BOOT", Path(tmp)):
            root = Path(tmp)
            for revision, path in build.SEED_LOCKS.items():
                data = revision.encode()
                digest = hashlib.sha256(data).hexdigest()
                (root / path).write_text(f"seed_file={revision}.xz\nseed_sha256={digest}\n")
                (root / (revision + ".xz")).write_bytes(lzma.compress(data))
            build.unpack_reference(root / "reference")
            self.assertEqual((root / "reference").read_bytes(), b"R89")
            build.unpack(root / f"{build.CURRENT}.xz", root / "candidate")
            self.assertEqual((root / "candidate").read_bytes(), build.CURRENT.encode())
            with self.assertRaisesRegex(SystemExit, "digest mismatch"):
                build.unpack(root / "R89.xz", root / "wrong")
            self.assertFalse((root / "wrong").stat().st_mode & 0o111)

    def test_seed_cache_hit_and_tamper_recovery(self):
        import hashlib
        import lzma
        from unittest.mock import patch
        payload = b"verified-seed-binary"
        digest = hashlib.sha256(payload).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "seed.xz"
            src.write_bytes(lzma.compress(payload))
            cache = root / "seed-cache"
            calls = []
            orig_unpack = build.unpack
            def tracked(s, t, e=None):
                calls.append(t)
                return orig_unpack(s, t, e)
            with patch.object(build, "unpack", tracked):
                p1, got1, _ = build.ensure_seed(src, cache, digest, "seed.exe")
                self.assertEqual(got1, digest)
                self.assertEqual(len(calls), 1)
                p2, got2, _ = build.ensure_seed(src, cache, digest, "seed.exe")
                self.assertEqual((p1, got2), (p2, digest))
                self.assertEqual(len(calls), 1)
                # Tampering with cached executable must re-verify/re-unpack, never trust stale bytes.
                p2.write_bytes(b"tampered")
                p3, got3, _ = build.ensure_seed(src, cache, digest, "seed.exe")
                self.assertEqual(got3, digest)
                self.assertEqual(p3.read_bytes(), payload)
                self.assertEqual(len(calls), 2)


    def test_environment_isolation(self):
        from unittest.mock import patch
        with patch.dict("os.environ", PYADAMAS_FORCE_STAGE0="1", PYADAMAS_RT_O="wrong", CANON_IR_TEXT="1"):
            env = build.environment(Path("out"))
        self.assertNotIn("PYADAMAS_FORCE_STAGE0", env)
        self.assertNotIn("CANON_IR_TEXT", env)
        self.assertEqual(env["PYADAMAS_RT_O"], str(Path("out") / "rt.o"))
        self.assertEqual(env["PYADAMAS_NO_FALLBACK"], "1")


class PlanningTests(unittest.TestCase):
    def compile_plan(self, text):
        import ast
        import units
        from unittest.mock import patch
        def inputs(_workers):
            yield ast.parse(text), text.splitlines(keepends=True)
        with patch.object(units, "sources", inputs):
            return units.plan(8)[0]

    def test_body_signature_and_global_dependencies(self):
        text = ("OFFSET: int = 11\n"
                "def target(x: int) -> int:\n    return x + OFFSET\n"
                "def caller() -> int:\n    return target(3)\n"
                "def spare() -> int:\n    return 20\n")
        old = self.compile_plan(text)
        body = self.compile_plan(text.replace("x + OFFSET", "x - OFFSET"))
        self.assertEqual([a.owned for a,b in zip(old, body) if a != b],
                         [a.owned for a in old if "target" in a.owned])
        sig = self.compile_plan(text.replace("x: int", "x: float"))
        for a,b in zip(old, sig):
            self.assertEqual(a != b, "target" in a.owned + a.imports)
        self.assertEqual(old[1:], self.compile_plan(text.replace("11", "17"))[1:])
        for unit in old[1:]:
            self.assertEqual(b"OFFSET: int" in unit.source, "target" in unit.owned)

    def test_layout_and_nested_scope(self):
        source = ("class Item:\n    def __init__(self, value: int) -> None:\n"
                  "        self.x = value\n    def get(self) -> int:\n        return self.x\n"
                  "def wrap() -> int:\n    def inner() -> int:\n        return 1\n    return inner()\n")
        plan = self.compile_plan(source)
        self.assertIn("Item___init__", plan[0].owned)
        for unit in plan:
            self.assertIn(b"    x: int\n", unit.source)
            self.assertEqual("wrap" in unit.owned, "inner" in unit.owned)
        self.assertEqual(sum("wrap" in t.owned for t in plan), 1)

    def test_invalid_interface_rejected(self):
        with self.assertRaisesRegex(ValueError, "signature"):
            self.compile_plan("def ambiguous(x) -> int:\n    return x\n")
        with self.assertRaisesRegex(ValueError, "explicit field type"):
            self.compile_plan("class A:\n    def __init__(self) -> None:\n        self.x = f()\n")

    def test_assembler_contract(self):
        import objects
        with self.assertRaisesRegex(ValueError, "seed ABI"):
            objects.split(b"no labels", objects.ENTRY)
        with self.assertRaisesRegex(ValueError, "seed ABI"):
            objects.split(objects.ENTRY * 2, objects.ENTRY)
        with self.assertRaisesRegex(ValueError, "debug"):
            objects.debug_table(b".Ldbg_entries:\n\t.quad .LdbgStart2\n", {b"0"}, 1)

    def test_cache_and_object_integrity(self):
        import parallel
        import units
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            objdir = root / "bootstrap/objects"
            objdir.mkdir(parents=True)
            ctx = parallel.Build(objdir, root/"seed", root/"as", {}, b"build", 2)
            unit = units.Unit(0, b"def f() -> int:\n    return 1\n", ("f",), ())
            def fake_run(cmd, **kw):
                if cmd[0] == ctx.seed:
                    (kw["cwd"] / "native.s").write_bytes(b"example")
                elif cmd[0] == ctx.assembler:
                    Path(cmd[-1]).write_bytes(b"assembled")
                else:
                    self.fail("corrupt input should never reach the linker")
            with patch.object(parallel.subprocess, "run", fake_run), patch.object(
                    parallel.objects, "assemble_unit", return_value=(b"body", "layout")):
                record = ctx.compile(unit)
                self.assertTrue(ctx.compile(unit)["hit"])
                path = objdir / "unit-000/code.o"
                path.write_bytes(b"corrupt")
                with self.assertRaisesRegex(ValueError, "object changed"):
                    parallel.link(root, {"units": [record]}, {}, "cc")
                self.assertFalse(ctx.compile(unit)["hit"])
                (path.parent/"record.json").write_text("not JSON")
                self.assertFalse(ctx.compile(unit)["hit"])
                ctx.key = b"new toolchain"
                self.assertFalse(ctx.compile(unit)["hit"])


    def test_inconsistent_units_rejected(self):
        import parallel
        with self.assertRaisesRegex(ValueError, "reordered"):
            parallel.validate_objects([dict(unit=1, layout="b")])
        with self.assertRaisesRegex(ValueError, "ABI"):
            parallel.validate_objects([dict(unit=0, layout="x"), dict(unit=1, layout="y")])

    def test_parallel_headers_and_serial_match(self):
        import ast
        import units
        text = "def foo(n: int) -> int:\n    return n + 1\n" + "# filler\n"*16000
        text += "def bar(n: int) -> int:\n    return foo(n)\n"
        def headers(workers):
            return [(fn.lineno, fn.end_lineno, ast.unparse(fn.args), ast.unparse(fn.returns))
                    for fn in units.compiler_tree(text, workers).body]
        self.assertEqual(headers(1), headers(2))

    def test_plan_cache_matches_uncached_compiler_tree(self):
        import ast
        import units
        text = "def foo(n: int) -> int:\n    return n + 1\n" + "# filler\n" * 16000
        text += "def bar(n: int) -> int:\n    return foo(n)\n"
        ref = [(fn.lineno, fn.end_lineno, ast.unparse(fn.args), ast.unparse(fn.returns))
               for fn in units.compiler_tree(text, 1).body]
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            cold = [(fn.lineno, fn.end_lineno, ast.unparse(fn.args), ast.unparse(fn.returns))
                    for fn in units.compiler_tree(text, 1, cache_dir=cache).body]
            warm = [(fn.lineno, fn.end_lineno, ast.unparse(fn.args), ast.unparse(fn.returns))
                    for fn in units.compiler_tree(text, 1, cache_dir=cache).body]
            self.assertEqual(cold, ref)
            self.assertEqual(warm, ref)

    def test_plan_cache_preserves_module_renamer_in_bodies(self):
        import collections
        from unittest.mock import patch
        import units
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            src.mkdir()
            (src / "mod_a.py").write_text(
                "def helper() -> int:\n    return 1\n"
                "def call_a() -> int:\n    return helper()\n",
                encoding="utf-8",
            )
            (src / "mod_cmp.py").write_text(
                "def helper() -> int:\n    return 2\n",
                encoding="utf-8",
            )
            modules = collections.OrderedDict([
                ("mod_a", dict(file="mod_a.py", tag="ma")),
                ("mod_cmp", dict(file="mod_cmp.py", tag="cmp", dedupe_shadowed=True)),
            ])
            layers = collections.OrderedDict([
                ("L5_full", dict(modules=["mod_a", "mod_cmp"], driver="full", bare_deps={})),
            ])
            drivers = collections.OrderedDict([
                ("full", dict(modes=[("full", [])], lines=[
                    "",
                    "def main() -> int:",
                    "    return @mod_a.call_a@() + helper()",
                ])),
            ])
            with patch.object(units.splice, "SELFHOST", str(src)), \
                 patch.dict(units.splice.MODULES, modules, clear=True), \
                 patch.dict(units.splice.LAYERS, layers, clear=True), \
                 patch.dict(units.splice.DRIVERS, drivers, clear=True):
                ref_units, ref_digest = units.plan(2, 1)
                cache = root / "plan-cache"
                cold_units, cold_digest = units.plan(2, 1, cache_dir=cache)
                warm_units, warm_digest = units.plan(2, 1, cache_dir=cache)
            self.assertEqual(cold_digest, ref_digest)
            self.assertEqual(warm_digest, ref_digest)
            self.assertEqual(cold_units, ref_units)
            self.assertEqual(warm_units, ref_units)
            combined = b"".join(u.source for u in cold_units)
            self.assertIn(b"return helper_ma()", combined)


if __name__ == "__main__":
    unittest.main()
