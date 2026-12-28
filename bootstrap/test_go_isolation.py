"""Check isolation against bound go arguments in the Python lowering model."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


class GoIsolationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        try:
            import selfhost_manifest as manifest
            cls.ns = {"os": os, "len_bytes": lambda text: len(text.encode())}
            for group in ("shared", "parser", "facts", "lower"):
                source = manifest.group_text(group, cut_main=True, standalone=False)
                exec(compile(source, group, "exec"), cls.ns)
        finally:
            sys.path.pop(0)

    def lower(self, imported, params, args):
        n = self.ns
        source = f"def f({params})->None:\n    print(v)\n"
        call = "go " + ("lib." if imported else "") + f"f({args})\n"
        n["read_source"] = lambda path: source + call
        tree = n["parse_source"](source)
        m, env, f = n["lower_prepare_module"](
            tree, "sample.py", 0, [], n["ModuleIdentity"](""),
            n["LowerOptions"](), n["EmissionPolicy"](False))
        if imported:
            n["pymod_alias_add"](m.imports, "lib", "lib")
            n["pymod_scan_fn"](m.imports, "lib", tree.kids[0], "None")
        n["lower_finish_module"](m, env, f, tree.kids + n["parse_source"](call).kids)
        return [c.ty for c in m.vt_wrappers[0].captures[1:]]

    @patch.dict(os.environ, {"PYADAMAS_VT_ISOLATE": "0"})
    def test_bound_arguments(self):
        for imported in (False, True):
            for ty, value in (("int", "3"), ("list[int]", "[1]"), ("str", '"ok"')):
                for params, args in (
                    (f"v:{ty}", value),
                    (f"v:{ty}", f"v={value}"),
                    (f"i:int, *, v:{ty}", f"v={value}, i=2"),
                    (f"v:{ty}={value}", ""),
                ):
                    with self.subTest(imported=imported, params=params, args=args):
                        if ty == "int":
                            self.assertEqual(self.lower(imported, params, args)[-1], ty)
                        else:
                            with self.assertRaises(ValueError) as error:
                                self.lower(imported, params, args)
                            expected = "isolated go cannot transfer " + ty
                            if imported and not args and ty == "list[int]":
                                # Mutable imported defaults fail binding before capture.
                                expected = "go import lib member f default value is not literalizable"
                            self.assertEqual(str(error.exception), "unsupported: " + expected)

    @patch.dict(os.environ, {"PYADAMAS_VT_ISOLATE": "1"})
    def test_unknown_is_checked_at_runtime(self):
        f = self.ns["IrFn"](0, "sample", "None")
        f.vtypes.extend(["unknown", "str"])
        self.ns["vt_check_transfers"](f, [0], ["unknown"])
        with self.assertRaisesRegex(ValueError, "cannot transfer str"):
            self.ns["vt_check_transfers"](f, [1], ["unknown"])

    @patch.dict(os.environ)
    def test_unset_allows_heap_arguments(self):
        os.environ.pop("PYADAMAS_VT_ISOLATE", None)
        for imported in (False, True):
            self.assertEqual(self.lower(imported, "v:str", 'v="ok"'), ["str"])


if __name__ == "__main__":
    unittest.main()
