"""Exercise prescan, local evidence, expression typing and IR emission together."""
from pathlib import Path
import sys
import unittest


class SemanticFactsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        try:
            import selfhost_manifest as manifest
            cls.ns = {"len_bytes": lambda text: len(text.encode())}
            for group in ("shared", "parser", "facts", "lower"):
                source = manifest.group_text(group, cut_main=True, standalone=False)
                exec(compile(source, group, "exec"), cls.ns)
        finally:
            sys.path.pop(0)

    def setUp(self):
        self.m = self.ns["IrMod"]("sample.py", self.ns["ModuleIdentity"](""))
        self.owner = self.ns["Cls"](0, "Box")

    def expression(self, text):
        tree = self.ns["parse_source"]("result = " + text + "\n")
        return self.ns["grp"](tree.kids[0], "value:")[0]

    def field(self, node, ty):
        return self.ns["imp_rhs_ty"](self.m.imports, node, ["x"], [ty], [], [],
                                     self.owner, [], [], "Box.item")

    def local(self, node, ty):
        return self.ns["imp_use_expr_ty"](self.m.imports, node, [], [], ["x"], [ty])

    def check_routes(self, text, ty, expected):
        node = self.expression(text)
        self.assertEqual(self.field(node, ty), expected)
        self.assertEqual(self.local(node, ty), expected)
        env = self.ns["Env"]()
        env.set("x", ty)
        self.assertEqual(self.ns["expr_type"](self.m, env, node), expected)
        f = self.ns["IrFn"](0, "sample", "None")
        self.ns["fn_new_block"](f, "entry")
        self.ns["alloc_local_slot"](env, f, "x")
        value = self.ns["gen_expr"](self.m, f, env, node)
        self.assertEqual(f.vtypes[value], expected)

    def test_subscript_routes(self):
        for text, ty, expected in (
            ("x[:]", "list[str]", "list[str]"),
            ("x[1:3:2]", "list[int]", "list[int]"),
            ("x[0]", "list[str]", "str"),
            ("x[-1]", "list[list[int]]", "list[int]"),
            ("x[:][0][0]", "list[list[int]]", "int"),
            ("x[0]", "list[unknown]", "unknown"),
            ("x[0]", "str", "str"),
            ("x[::-1]", "str", "str"),
            ("x[1]", "dict[int, list[str]]", "list[str]"),
            ("x[1][:]", "dict[int, list[str]]", "list[str]"),
        ):
            with self.subTest(text=text, ty=ty):
                self.check_routes(text, ty, expected)

    def test_prescan_does_not_invent_evidence(self):
        for text, ty in (("x[0]", "unknown"), ("x[0]", "tuple[int]"),
                         ("x[:]", "dict[int, str]"), ("x[:]", "list[]"),
                         ("x[0]", "list"), ("x[:]", "bytes")):
            with self.subTest(text=text, ty=ty):
                node = self.expression(text)
                self.assertEqual(self.local(node, ty), "")
                with self.assertRaisesRegex(ValueError, "implicit field"):
                    self.field(node, ty)

    def test_branch_evidence(self):
        self.check_routes("x[:] if True else x", "list[str]", "list[str]")
        self.check_routes("x if True else 1", "bool", "int")
        node = self.expression("x if True else 1")
        self.assertEqual(self.field(node, "unknown"), "unknown")
        self.assertEqual(self.local(node, "unknown"), "")

    def test_conflicting_writes(self):
        for rhs in ("x[0]", "item"):
            with self.subTest(rhs=rhs):
                tree = self.ns["parse_source"](
                    "self.item = x[:]\nitem = x[0]\nself.item = " + rhs + "\n")
                with self.assertRaisesRegex(ValueError,
                                            r"implicit field Box\.item write-site type mismatch: list\[str\] / str"):
                    self.ns["imp_scan_stmts"](self.m.imports, tree.kids, self.owner,
                                              ["x"], ["list[str]"], [], [], [], [], [], [])

    def test_validation_is_not_bypassed(self):
        env = self.ns["Env"]()
        for ty in ("list[int]", "str"):
            env.set("x", ty)
            with self.assertRaisesRegex(ValueError, "index type str"):
                self.ns["expr_type"](self.m, env, self.expression("x['bad']"))

    def test_binary_decisions_after_signatures(self):
        model = self.m.semantic
        self.check_routes("x + 1", "int", "int")
        self.assertFalse(model.binary_results)
        model.signatures_ready = True
        self.check_routes("x + 1", "int", "int")
        self.check_routes("x + 1", "float", "float")
        self.check_routes("x / 1", "int", "float")
        self.assertEqual(len(model.binary_results), 3)

        # Repeated probes and IR emission must not resolve the same operands again.
        def unexpected(*args):
            self.fail("recomputed an already resolved binary operation")

        resolve = self.ns["resolve_binary_type"]
        arith = self.ns["arith_ty"]
        self.ns["resolve_binary_type"] = unexpected
        self.ns["arith_ty"] = unexpected
        try:
            self.check_routes("x + 1", "int", "int")
        finally:
            self.ns["resolve_binary_type"] = resolve
            self.ns["arith_ty"] = arith


if __name__ == "__main__":
    unittest.main()
