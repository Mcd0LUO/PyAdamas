#!/usr/bin/env python3
import ast
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from modernize_compiler import DEFAULT_RULES, rewrite


def sample(*body):
    return "def run(xs: list[int]):\n" + "".join("    " + s + "\n" for s in body)


class ModernizeTests(unittest.TestCase):
    def test_default_preserves_readable_alternatives(self):
        src = ("def accept(s: str, xs: list[int]) -> bool:\n"
               "    if s == 'on' or s == 'off':\n        return True\n"
               "    if len(xs) == 0:\n        return False\n"
               "    if s != 'skip':\n        return False\n    return True\n")
        self.assertEqual(rewrite([src], DEFAULT_RULES)[0], [src])
        (changed,), counts = rewrite([src], ["choice"])
        self.assertEqual(counts, {"choice": 1})
        self.assertIn("if len(xs) == 0:", changed)
        self.assertIn("if s != 'skip':", changed)

    def test_default_can_still_remove_manual_resets(self):
        src = sample("while len(xs) > 0:", "    xs.pop()")
        self.assertIn("xs.clear()", rewrite([src], DEFAULT_RULES)[0][0])

    def test_flag_truth_table_and_offsets(self):
        for op, value, expected in [("==", 0, "not ok"), ("!=", 0, "ok"),
                                    ("==", 1, "ok"), ("!=", 1, "not ok")]:
            source = sample("ok: int = 0  # 注释保留", "if xs:", "    ok = 1",
                            f'if "值" and ok {op} {value}:', "    return 5", "return 9")
            (new,), stats = rewrite([source], ["flag"])
            self.assertIn("ok: bool = False  # 注释保留", new)
            self.assertIn(f'if "值" and {expected}:', new)
            self.assertEqual(stats["flag"], 1)
            self.check_equivalent(source, new)

    def check_equivalent(self, before, after):
        outputs = []
        for src in (before, after):
            ns = {}
            exec(src, ns)
            outputs.append([ns["run"](xs) for xs in ([], [0], [1, 0], [0, 1, 2])])
        self.assertEqual(*outputs)
        self.assertEqual(rewrite([after], ["loop", "flag"])[0], [after])

    def test_numeric_escape(self):
        for use in ("return ok", "return ok and 3", "print(ok)", "ok = 2",
                    "ok += 1", "ok = True", "xs.append(ok)", "del ok",
                    "return str(ok)", "return 1 - ok", "fn = lambda: ok"):
            src = sample("ok: int = 0", "if ok:", "    pass", use)
            self.assertEqual(rewrite([src], ["flag"])[0], [src], use)

    def test_split_function(self):
        parts = [sample("i: int = 0", "while i < len(xs):"),
                 "        if xs[i]:\n            return i\n        i += 1\n    return -1"]
        result, stats = rewrite(parts, ["loop"])
        self.assertEqual(stats["loop"], 1)
        self.assertIn("for i in range(len(xs)):", result[0])
        self.assertFalse(result[1].endswith("\n"))
        self.check_equivalent("".join(parts), "".join(result))

    def test_direct_and_indexed_iteration(self):
        for result, header in [("xs[i]", "for item in xs:"), ("i", "for i, item in enumerate(xs):")]:
            original = sample("i: int = 0", "while i < len(xs):", "    if xs[i]:",
                              "        return " + result, "    i += 1", "return -1")
            (new,), counts = rewrite([original], ["iterate", "loop"])
            self.assertEqual(counts, {"loop": 1, "iterate": 1})
            self.assertIn(header, new)
            self.check_equivalent(original, new)
            self.assertEqual(rewrite([new], ["iterate"])[0], [new])

    def test_no_variable_capture_or_mutation(self):
        for body in ("xs.append(xs[i])", "i = xs[i]", "xs[i] = 2", "yield xs[i]",
                     "return str(xs[i])", "xs = xs[i]"):
            src = sample("for i in range(len(xs)):", "    " + body)
            self.assertEqual(rewrite([src], ["iterate"])[0], [src], body)
        src = sample("item = 1", "for i in range(len(xs)):", "    return xs[i] + item")
        self.assertIn("for xs_item in xs:", rewrite([src], ["iterate"])[0][0])
        for extra in ("    return i", "    xs_item = 3", "    enumerate = None"):
            unsafe = src + extra + "\n"
            self.assertEqual(rewrite([unsafe], ["iterate"])[0], [unsafe])

    def test_prefix_suffix_and_return(self):
        for expr, want in [('s[0:2] == "xy"', 's.startswith("xy")'),
                           ('s[len(s) - 2:] == "xy"', 's.endswith("xy")'),
                           ('s[-2:] != "xy"', 'not s.endswith("xy")')]:
            src = "def f(s: str) -> bool:\n    if " + expr + ":\n        return True\n    return False\n"
            (new,), _ = rewrite([src], ["predicate", "affix"])
            self.assertIn(want, new)
            for value in ("", "x", "xy", "xya", "axy", "中文"):
                results = []
                for code in (src, new):
                    ns = {}
                    exec(code, ns)
                    results.append(ns["f"](value))
                self.assertEqual(*results)

    def test_ambiguous_checks_stay_intact(self):
        for expr in ('s[:1] == "ab"', 's[1:3] == "ab"', 's[-0:] == ""',
                     's[:2:2] == "xy"', 's[:1] == "中"', 's[:2] == b"ab"'):
            src = "def f(s: str):\n    return " + expr + "\n"
            self.assertEqual(rewrite([src], ["affix"])[0], [src])
        for expr in ("xs", "xs and True", "xs == []  # comment"):
            src = "def f(xs) -> bool:\n    if " + expr.replace("  # comment", "") + ":\n        return True  # keep\n    return False\n"
            self.assertEqual(rewrite([src], ["predicate"])[0], [src])

    def test_nested_loops_reach_fixed_point(self):
        src = sample("i: int = 0", "while i < len(xs):",
                     "    for j in range(len(xs)):", "        if xs[j] == xs[i]:",
                     "            return i", "    i += 1", "return -1")
        (new,), counts = rewrite([src], ["loop", "iterate"])
        self.assertEqual(counts, {"iterate": 1, "loop": 1})
        self.assertEqual(rewrite([new], ["loop", "iterate"])[1], {})
        self.check_equivalent(src, new)

    def test_simple_checks_preserve_truth_and_skipped_reads(self):
        src = ("def f(s: str, xs: list[str], ready: bool) -> bool:\n"
               "    if ready == False:\n        return False\n"
               "    if len(xs) == 0:\n        return False\n"
               "    if s == 'x' or s == 'y':\n        return False\n"
               "    for item in xs:\n        if item == s:\n            return True\n    return False\n")
        rules = ["member", "empty", "truth", "choice"]
        (out,), counts = rewrite([src], rules)
        self.assertEqual(counts, dict.fromkeys(rules, 1))
        self.assertEqual(rewrite([out], rules)[1], {})
        results = []
        for text in (src, out):
            namespace = {}
            exec(text, namespace)
            results.append([namespace["f"](s, xs, ready) for s in ("x", "z")
                            for xs in ([], ["x"], ["z"]) for ready in (True, False)])
        self.assertEqual(*results)

    def test_unsafe_checks_are_untouched(self):
        guarded = sample("if len(xs) > 0 and xs[0]:", "    return 1")
        self.assertEqual(rewrite([guarded], ["empty"])[0], [guarded])
        for expr in ("len(xs) == 1", "len(fetch()) == 0", "count == True",
                     "f() == 1 or f() == 2", "s == 'x' or s == fetch()",
                     "s == 'x' or count == 2", "s == 'x' and s == 'y'"):
            src = f"def f(xs: list[int], s: str, count: int):\n    if {expr}:\n        return 1\n"
            self.assertEqual(rewrite([src], ["empty", "truth", "choice"])[0], [src])
        src = sample("return len(xs) == 0 or xs")
        self.assertEqual(rewrite([src], ["empty"])[0], [src])

    def test_clear_primitive_list_only(self):
        src = sample("while len(xs) > 0:", "    xs.pop()")
        self.assertIn("xs.clear()", rewrite([src], ["clear"])[0][0])
        for unsafe in (src.replace("int", "Node"), src.replace("pop()", "pop(0)"),
                       src + "        ys.pop()\n", src.replace("pop()", "pop()  # keep"),
                       src.replace("xs.pop()", "use(xs.pop())"),
                       src.replace("xs: list[int]", "xs: list[int], len")):
            self.assertEqual(rewrite([unsafe], ["clear"])[0], [unsafe])

    def test_clear_global_list_unless_shadowed(self):
        src = "xs: list[str] = []\ndef reset():\n    while len(xs) > 0:\n        xs.pop()\n"
        self.assertIn("xs.clear()", rewrite([src], ["clear"])[0][0])
        shadow = src.replace("reset()", "reset(xs)")
        self.assertEqual(rewrite([shadow], ["clear"])[0], [shadow])

    def test_predicate_keeps_reverse_and_chained_branches(self):
        for expr, first, last in [("x != 0", False, True), ("0 < x < 10", True, False)]:
            src = (f"def check(x: int) -> bool:\n    if {expr}:\n"
                   f"        return {first}\n    return {last}\n")
            self.assertEqual(rewrite([src], ["predicate"])[0], [src])

    def test_loop_hazards(self):
        for stmt in ("xs.append(i)", "xs = []", "i += 1", "i = 1", "continue",
                     "xs[i] = 1", "unknown(xs)", "del xs[i]", "yield xs[i]"):
            src = sample("i: int = 0", "while i < len(xs):", "    " + stmt, "    i += 1")
            self.assertEqual(rewrite([src], ["loop"])[0], [src], stmt)
        src = sample("i: int = 0", "while i < len(xs):", "    pass", "    i += 1")
        for unsafe in (src + "    return i\n", src + "    else:\n        pass\n",
                       src.replace("i += 1", "i += 1  # keep"), src.replace("i += 1", "i += 2"),
                       src.replace("xs: list[int]", "xs")):
            ast.parse(unsafe)
            self.assertEqual(rewrite([unsafe], ["loop"])[0], [unsafe])


if __name__ == "__main__":
    unittest.main()
