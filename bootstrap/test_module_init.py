"""Initializer dependencies for compiler modules; no seed or native build needed."""
import ast
import unittest

import units


def bind(sources, contracts, *, stripped=False, external=None):
    graph = units.module_graph
    modules = []
    for name, text in sources.items():
        tree = ast.parse(text)
        if stripped:
            # The parallel and cached production planner only keeps declarations.
            tree = ast.Module(body=units._declarations(text, 0), type_ignores=[])
        modules.append(graph.parse(name, text, tree))
    return [m.name for m in graph.resolve(modules, contracts, external or {})]


class ModuleInitTests(unittest.TestCase):
    def test_reachable_nested_sibling_and_imported_call(self):
        src = {
            "use": ("def init():\n"
                    "    def read():\n        return get_limit()\n"
                    "    def invoke():\n        return read()\n"
                    "    return invoke()\n"
                    "B = init()\n"),
            "api": "def get_limit():\n    return A + 1\n",
            "base": "A = 41\n",
        }
        contracts = {"use": {"api": "get_limit"}, "api": {"base": "A"}, "base": {}}
        for stripped in (False, True):
            order = bind(src, contracts, stripped=stripped)
            self.assertEqual(order, ["api", "base", "use"])
            ns = {}
            for name in order:
                exec(src[name], ns)
            self.assertEqual(ns["B"], 42)

    def test_local_helper_in_default_and_constructor(self):
        for code in ("B = init()", "def f(b=init()): pass",
                     "class C:\n    def __init__(self): self.read()\n"
                     "    def read(self): self.b = init()\nB = C()"):
            src = {"use": "def init(): return A\n" + code, "api": "A = 1"}
            self.assertEqual(bind(src, {"use": {"api": "A"}, "api": {}}, stripped=True),
                             ["api", "use"])

    def test_indirect_cycle(self):
        src = {"one": "def get_b(): return B\nA = get_b()",
               "two": "def get_a(): return A\nB = get_a()"}
        with self.assertRaisesRegex(ValueError, "initializer cycle"):
            bind(src, {"one": {"two": "B"}, "two": {"one": "A"}})

    def test_call_back_to_uninitialized_binding(self):
        src = {"use": "B = init()", "api": "def init(): return B"}
        imports = {"use": {"api": "init"}, "api": {"use": "B"}}
        with self.assertRaisesRegex(ValueError, "initializer cycle"):
            bind(src, imports)
        src["use"] = "B = 1\nC = init()"
        self.assertEqual(bind(src, imports), ["api", "use"])

    def test_unreached_functions_and_shadowed_names_do_not_order_modules(self):
        src = {"use": ("def init(A):\n"
                       "    def later(): return other()\n"
                       "    return A\n"
                       "B = init(1)\n"
                       "def other(): return A\n"),
               "api": "A = B"}
        imports = {"use": {"api": "A"}, "api": {"use": "B"}}
        self.assertEqual(bind(src, imports), ["use", "api"])

    def test_write_only_nested_globals_are_not_read_imports(self):
        for stmt in ("A = 999", "A += 1", "del A", "A, b = 1, 2"):
            src = {"use": ("def outer():\n    def inner():\n"
                           "        global A\n        " + stmt), "api": "A = 1"}
            for imports in ({}, {"api": "A"}):
                with self.assertRaisesRegex(ValueError, r"cross-module global write api.A"):
                    bind(src, {"use": imports, "api": {}}, stripped=True)

    def test_external_import_and_missing_owner(self):
        src = {"use": "def change():\n    global A\n    A = 2"}
        with self.assertRaisesRegex(ValueError, "cross-module global write runtime[.]A"):
            bind(src, {"use": {"runtime": "A"}}, external={"runtime": {"A"}})
        with self.assertRaisesRegex(ValueError, "undeclared global write A"):
            bind(src, {"use": {}})

    def test_local_write_and_owned_global_are_allowed(self):
        src = {"use": "def f():\n    A = 2\n    return A",
               "api": "A = 1\ndef set_a():\n    global A\n    A = 3"}
        self.assertEqual(bind(src, {"use": {}, "api": {}}), ["use", "api"])


if __name__ == "__main__":
    unittest.main()
