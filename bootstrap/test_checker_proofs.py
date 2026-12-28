"""Exercise the standalone checker directly, without production lowering."""
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import patch


class CheckerProofs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        try:
            import selfhost_manifest as manifest
            cls.model = ModuleType("parser")
            cls.model.len_bytes = lambda text: len(text.encode())
            with patch.dict(sys.modules, {"parser": cls.model}):
                for group in ("shared", "parser", "typecheck"):
                    source = manifest.group_text(group, cut_main=True, standalone=False)
                    exec(compile(source, group, "exec"), vars(cls.model))
        finally:
            sys.path.pop(0)

    def check(self, source, expected=""):
        m = self.model
        tree = m.Parser(m.Lexer(source + "\n").run()).parse()
        checker = m.Checker("proof.py")
        try:
            checker.check_module(tree)
        except ValueError:
            if not checker.err_seen:
                raise
        if expected:
            self.assertIn(expected, checker.err_msg, source)
        else:
            self.assertEqual(checker.err_msg, "", source)

    def test_union(self):
        for src, dst, valid in [
            ("int | str", "int", False),
            ("int | str", "int | bytes", False),
            ("int | str", "str | float", True),
            ("bool | int", "float", True),
            ("list[int | str]", "list[int]", False),
            ("int | None", "int", False),
            ("int", "int | None", True),
        ]:
            with self.subTest(src=src, dst=dst):
                self.check(f"def f(x:{src})->{dst}:\n    return x",
                           "declared to return" if not valid else "")
        self.check("def f(x:int | str):\n    y:int=x", "annotated as")
        self.check("def take(x:int): pass\ndef f(y:int | str): take(y)", "expects")
        self.check("def f(x:int | str)->int:\n    match x:\n        case _: return x",
                   "declared to return")
        self.check("def f(x:int | None)->int:\n    if x is None: return 0\n    return x")
        self.check("def f(x:int | str | None)->int:\n    if x is None: return 0\n    return x",
                   "declared to return")
        self.check("def f(x:int | None)->int:\n    if x is not None: print(x)\n    return x",
                   "declared to return")

    def test_classes(self):
        base = "class A: pass\nclass B(A): pass\nclass C: pass\nclass D(C, B): pass\n"
        self.check(base + "def f(x:D)->A:\n    return x")
        self.check(base + "def f(x:D | C)->A | C:\n    return x")
        self.check(base + "def f(x:list[D])->list[A]:\n    return x")
        self.check(base + "def take(x:A): pass\ntake(D())")
        self.check(base + "def take(x:A): pass\ntake(C())", "expects")
        self.check("def f(x:C)->A: return x\n" + base, "declared to return")
        for src, dst in [("A", "B"), ("C", "A"), ("D | C", "A"), ("list[C]", "list[A]")]:
            with self.subTest(src=src, dst=dst):
                self.check(base + f"def f(x:{src})->{dst}:\n    return x", "declared to return")

    def test_fallthrough(self):
        for body in [
            "for i in range(x):\n    return i",
            "for i in range(0): return i",
            "while x: return 1",
            "for i in range(x):\n    break\nelse: return 0",
            "while True:\n    try: return 1\n    finally: break",
            "try:\n    if x: return 1\nexcept ValueError: return 2",
            "try: return x\nexcept ValueError: pass",
            "match x:\n    case 1: return 1\n    case _ if x: return 0",
            "with open('x') as f:\n    if x: return 1",
        ]:
            with self.subTest(body=body):
                self.check("def f(x:int)->int:\n    " + body.replace("\n", "\n    "),
                           "may not return")

    def test_complete_paths(self):
        for body in [
            "for i in range(x):\n    return i\nelse: return 0",
            "for i in range(3): return i",
            "if True: return 1",
            "match x:\n    case object(): return 0",
            "while True:\n    while x: break\n    return x",
            "while True:\n    try: break\n    finally: continue",
            "try: print(x)\nexcept ValueError: return 1\nelse: return 2",
            "try: print(x)\nfinally: return 1",
            "return 1\nprint(x)",
            "match x:\n    case 1: return 1\n    case _: return 2",
            "with open('x') as f: return 1",
        ]:
            with self.subTest(body=body):
                self.check("def f(x:int)->int:\n    " + body.replace("\n", "\n    "))
        self.check("def f(x:bool)->int:\n    match x:\n        case True: return 1\n        case False: return 0")
        self.check("def f(x:int)->int | None:\n    if x: return 1")

    def test_loop_scope(self):
        for jump in ("break", "continue"):
            self.check(f"while True:\n    def bad(): {jump}", "outside loop")
            self.check(f"def outer():\n    while True:\n        def bad(): {jump}", "outside loop")
        self.check("def outer():\n    while True:\n        def good():\n            while True: break\n        break")


if __name__ == "__main__":
    unittest.main()
