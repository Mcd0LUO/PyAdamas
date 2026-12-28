"""Production Lower precheck: reachable function exits, independent of Checker."""
from pathlib import Path
import sys
from textwrap import indent
import unittest


class ReturnCoverageTests(unittest.TestCase):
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

    def check(self, body, *, arg="int", ret="int", missing=False):
        src = f"def f(x: {arg}) -> {ret}:\n" + indent(body, "    ") + "\n"
        tree = self.ns["parse_source"](src)
        if missing:
            with self.assertRaisesRegex(ValueError, "'f' may not return a value on all paths"):
                self.ns["lower_result"](tree, "input.py", self.ns["LowerOptions"]())
        else:
            self.ns["cov_precheck_module"](tree)

    def test_loop_exits(self):
        for body in (
            "for i in range(0): return i",
            "for i in range(x): return i",
            "for i in range(1): continue",
            "for i in range(x):\n    if i: break\n    return i\nelse: return 1",
            "while True:\n    for i in range(0): pass\n    else: break",
        ):
            with self.subTest(body=body):
                self.check(body, missing=True)
        for body in (
            "for i in range(x): return i\nelse: return 0",
            "for i in range(0): break\nelse: return 0",
            "for i in range(2, 0, -1): return i",
            "for i in [1]: return i",
            "while True:\n    for i in range(x): break\n    return 1",
            "while x: continue\nelse: return 2",
        ):
            with self.subTest(body=body):
                self.check(body)

    def test_handlers_else_and_finally(self):
        for body in (
            "try:\n    if x: return 1\nexcept ValueError: return 2",
            "try: return x\nexcept ValueError: pass\nelse: return 2",
            "try: pass\nfinally:\n    if x: return 2",
            "while True:\n    try: return 1\n    finally: break",
        ):
            with self.subTest(body=body):
                self.check(body, missing=True)
        for body in (
            "try: pass\nexcept ValueError: raise\nelse: return x",
            "try: return x\nfinally: pass",
            "try: pass\nfinally: return x",
            "while True:\n    try: break\n    finally: return 1",
            "try: pass\nexcept ValueError: pass\nelse: yield x",
        ):
            with self.subTest(body=body):
                self.check(body)

    def test_match(self):
        self.check("match x:\n    case 1: return 1", missing=True)
        self.check("match x:\n    case _ if x: return 1", missing=True)
        self.check("match x:\n    case 1: pass\n    case _: return 2", missing=True)
        self.check("match x:\n    case 1: return 1\n    case _: return 2")
        self.check("match x:\n    case y: return y")
        self.check("match x:\n    case object(): return 1")
        both = "match x:\n    case True: return 1\n    case False: return 0"
        self.check(both, arg="bool")
        self.check(both, missing=True)

    def test_nested_scopes_and_nullable_results(self):
        self.check("def g() -> int: return 1\nfor i in range(x): return i", missing=True)
        self.check("for i in range(x): return i", ret="Optional[int]")
        self.check("for i in range(x): return i", ret="Union[int, None]")
        self.check("for i in range(x): return [i]", ret="list[int]", missing=True)


if __name__ == "__main__":
    unittest.main()
