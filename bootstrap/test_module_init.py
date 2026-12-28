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
    def test_eager_aliases_follow_only_called_functions(self):
        for code in ("B = get_limit()", "read = get_limit; B = read()",
                     "read = get_limit\nagain: object = read\nB = again()",
                     "def go():\n    read = get_limit\n    return read()\nB = go()",
                     "def go():\n    def local(): return get_limit()\n"
                     "    read = local\n    def nested(): return read()\n    return nested()\nB = go()",
                     "read = get_limit\ndef go(): return read()\nB = go()"):
            src = {"use": code, "api": "def get_limit(): return A + 1", "base": "A = 41"}
            imports = {"use": {"api": "get_limit"}, "api": {"base": "A"}, "base": {}}
            for stripped in (False, True):
                with self.subTest(code=code, stripped=stripped):
                    order = bind(src, imports, stripped=stripped)
                    self.assertEqual(order, ["api", "base", "use"])
                    ns = {}
                    for name in order:
                        exec(src[name], ns)
                    self.assertEqual(ns["B"], 42)

    def test_indirect_or_mutable_calls_fail_at_original_site(self):
        for code, site in (
            ("def call(fn): return fn()\nB = call(get_limit)", r"use:3: .*line 2: fn"),
            ("def go():\n    f = get_limit\n    f = len\n    return f()\nB = go()",
             r"use:6: .*line 5: f"),
            ("f = get_limit\nif True: f = len\nB = f()", r"use:4: .*through f"),
            ("if True: f = get_limit\nB = f()", r"use:3: .*through f"),
            ("f = get_limit\ndef change():\n    global f\n    f = len\nchange()\nB = f()",
             r"use:7: .*through f"),
            ("B = [get_limit][0]()", r"indirect initializer call at line 2"),
        ):
            for stripped in (False, True):
                with self.subTest(code=code, stripped=stripped), self.assertRaisesRegex(ValueError, site):
                    bind({"use": "\n" + code, "api": "def get_limit(): return 42"},
                         {"use": {"api": "get_limit"}, "api": {}}, stripped=stripped)

    def test_loaded_alias_and_uncalled_callback_do_not_create_cycles(self):
        src = {"use": "read = get_limit\ndef call(fn): return fn()\nB = 1",
               "api": "def get_limit(): return A", "base": "A = B"}
        imports = {"use": {"api": "get_limit"}, "api": {"base": "A"}, "base": {"use": "B"}}
        for stripped in (False, True):
            self.assertEqual(bind(src, imports, stripped=stripped), ["api", "use", "base"])
            with self.assertRaisesRegex(ValueError, "initializer cycle"):
                bind(dict(src, use="read = get_limit\nB = read()"), imports, stripped=stripped)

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
