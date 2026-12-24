"""Semantic oracles independent of O0/O2 agreement. See also pending_free_test.c."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
CC = ROOT / "build/native/pyadamas"
if __name__ == "__main__" and len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
    CC = Path(sys.argv.pop(1)).resolve()


FLOATS = '''
d: dict[str, object] = {"a": 1.5, "b": -2.25}
v: object = d["a"]
print(v, v == 1.5, d["b"] == -2.25)
d["a"] = -0.5
print(d["a"], v)
def local() -> None:
    x: dict[int, object] = {1: 3.125, 2: -5.5}
    print(x[1], x[2], x[1] + x[2])
    y: dict[str, object] = {"f": 1.5, "i": 7, "s": "ok"}
    print(y["f"], y["i"], y["s"])
    z: dict[str, float] = {"a": 1.5}
    print(z["a"])
    separate: dict[str, object] = {}
    separate["x"] = 9.25
    print(separate["x"])
local()
'''

BOUNDARIES = '''
def make() -> dict[str, object]:
    return {"x": 1.5}

def read(d: dict[str, object]) -> None:
    print(d["x"])

class Reader:
    def __init__(self, v: dict[str, object]) -> None:
        self.v = v
    def emit(self, x: dict[str, object]) -> None:
        print(self.v["x"], x["x"])

table = make()
print(table["x"])
read({"x": 1.5})
read(d={"x": -1.25})
reader = Reader({"x": 3.5})
reader.emit({"x": 4.25})
s: dict[str, float] = {"x": 1.5, "y": -2.5}
d: dict[str, object] = {**s, "y": 2.5}
print(d["x"], d["y"], s["y"])
d.update(s)
print(d["x"], d["y"])
d |= {"x": 22.5}
print(d["x"], s["x"])
'''

ACK = '''
def worker(ch, ack) -> None:
    x = ch.recv()
    ack.send(x)

def run(n: int) -> None:
    ch = make_chan(int, 0)
    ack = make_chan(int, n)
    for i in range(n):
        go worker(ch, ack)
    sleep(50)
    for i in range(n):
        ch.send(i)
    seen = [0] * n
    for i in range(n):
        v = ack.recv()
        seen[v] += 1
    errors = 0
    for i in range(n):
        if seen[i] != 1:
            errors += 1
    print(n, errors)

run(12000)
'''


class RuntimeRegression(unittest.TestCase):
    def run_program(self, source, level, workers=1, modules=None):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "example.py"
            if isinstance(source, Path):
                path = source
            else:
                path.write_text(source, encoding="utf-8")
            for name, text in (modules or {}).items():
                (Path(temp) / (name + ".py")).write_text(text, encoding="utf-8")
            exe = Path(temp) / "test"
            subprocess.run([CC, "build", level, "-o", exe, path], cwd=ROOT, check=True, timeout=90)
            env = dict(os.environ, PYADAMAS_VT_M=str(workers))
            return subprocess.check_output([exe], cwd=temp, env=env, timeout=30)

    def check_levels(self, source, expected, **modules):
        for level in ("-O0", "-O2"):
            with self.subTest(level=level):
                self.assertEqual(self.run_program(source, level, modules=modules), expected)

    def test_import_scope(self):
        self.check_levels('''
import redfn as lib
from redfn import fetch
def blue() -> int:
    import bluefn as lib
    return lib.fetch()
def red() -> int:
    return lib.fetch()
def local() -> int:
    from bluefn import fetch
    return fetch()
def unused() -> int:
    import bluefn as lib
    return lib.fetch()
class Box:
    def __init__(self) -> None:
        self.value = 1
def set_value(lib: Box) -> None:
    lib.value = 9
box = Box()
set_value(box)
print(box.value, lib.value)
print(red(), blue(), lib.fetch())
print(blue(), red(), lib.fetch())
print(fetch(), local(), fetch())
''', b"9 100\n11 22 11\n22 11 11\n11 22 11\n",
            redfn="value = 100\ndef fetch() -> int:\n    return 11\n",
            bluefn="def fetch() -> int:\n    return 22\n")

    def test_thread_capture(self):
        self.check_levels('''
import kwmod
items = [1, 2, 3]
h = go kwmod.receive(seq=items)
items = [4, 5, 6]
join(h)
print(items)
''', b"[1, 2, 3]\n[4, 5, 6]\n",
            kwmod="def receive(*, seq: list[int]) -> None:\n    print(seq)\n")

    def test_dynamic_static(self):
        self.check_levels('''
class C:
    @staticmethod
    def get(x: int) -> int:
        return x
    @staticmethod
    def plus(x: float) -> float:
        return x + 1.0
    @staticmethod
    def mix(x: float, i: int, y: float, j: int, z: float) -> float:
        return x + y + z + float(i + j)
def invoke(c: object) -> None:
    print(c.get(42), c.plus(42.5), c.mix(1.5, 2, 3.5, 4, 5.5))
invoke(C())
''', b"42 43.5 16.5\n")

    def test_exception_identity(self):
        self.check_levels('''
from alpha import Oops as A
from beta import Oops as B
class Oops(A):
    pass
try:
    raise Oops("hi")
except Exception:
    print("yes")
try:
    raise A("one")
except B:
    print("wrong")
except A as err:
    print("right", type(err).__name__)
try:
    raise Oops("two")
except A:
    print("parent")
''', b"yes\nright Oops\nparent\n",
            alpha="class Oops(Exception):\n    pass\n",
            beta="class Oops(Exception):\n    pass\n")

    def test_same_name_base(self):
        self.check_levels('''
import derived
print(42)
''', b"42\n",
            rbase="class Parent:\n    pass\n",
            derived="from rbase import Parent\nclass Parent(Parent):\n    pass\n")

    def test_base_order(self):
        self.check_levels('''
import derived
import rbase
print(issubclass(derived.Child, rbase.Parent))
''', b"True\n",
            rbase="class Parent:\n    pass\n",
            derived="from rbase import Parent\nclass Child(Parent):\n    pass\n")

    def test_callback_choice(self):
        self.check_levels('''
import defaults
def invoke(flag: bool) -> int:
    callback = defaults.one
    if flag:
        callback = defaults.two
    return callback()
print(invoke(False), invoke(True))
cb = defaults.text
print(defaults.text(), cb())
''', b"11 22\n%0041 %0041\n",
            defaults=("def one(x: int = 11) -> int:\n    return x\n"
                      "def two(x: int = 22) -> int:\n    return x\n"
                      'def text(x: str = "%0041") -> str:\n    return x\n'))

    def test_module_side_effects(self):
        self.check_levels('''
import boxes
def side() -> int:
    print("side")
    return 1
print(boxes.Box().value)
print(isinstance(side(), int))
''', b"init\n42\nside\nTrue\n",
            boxes="class Box:\n    value = 42\n    def __init__(self) -> None:\n        print(\"init\")\n")

    def test_enum_identity(self):
        self.check_levels('''
from enum import Enum
import colors
class Color(Enum):
    ONE = 1
print(len(Color), len(colors.Color))
''', b"1 2\n",
            colors="from enum import Enum\nclass Color(Enum):\n    ONE = 1\n    TWO = 2\n")

    def test_match_alias(self):
        self.check_levels('''
import redmod as other
import bluemod as redmod
obj = redmod.Box()
match obj:
    case redmod.Box():
        print("yes")
    case _:
        print("no")
''', b"yes\n",
            redmod="class Box:\n    pass\n",
            bluemod="class Box:\n    pass\n")

    def test_bulk_boxing(self):
        self.check_levels('''
s: set[object] = set()
s.add(None)
print(None in s)
s.clear()
s.add(0)
print(None in s)
src: list[bool] = [False, True]
dst: list[object] = [None]
dst.extend(src)
print(dst, dst[1] is False, dst[2] is True)
d: dict[str, object] = {}
b: dict[str, bool] = {"a": False, "b": True}
d.update(b)
print(d["a"] is False, d["b"] is True)
''', b"True\nFalse\n[None, False, True] True True\nTrue True\n")


    def test_branch(self):
        self.check_levels('''
def run(flag: bool) -> int:
    if flag:
        import redtest as lib
    else:
        import bluetest as lib
    return lib.fetch()
print(run(True), run(False))
''', b"11 22\n",
            redtest="def fetch() -> int:\n    return 11\n",
            bluetest="def fetch() -> int:\n    return 22\n")

    def test_frombranch(self):
        self.check_levels('''
def run(flag: bool) -> int:
    if flag:
        from redtest import fetch
    else:
        from bluetest import fetch
    return fetch()
print(run(True), run(False))
''', b"11 22\n",
            redtest="def fetch() -> int:\n    return 11\n",
            bluetest="def fetch() -> int:\n    return 22\n")

    def test_shadow(self):
        self.check_levels('''
import redtest as lib
class Box:
    def __init__(self) -> None:
        self.value = 1
def run() -> int:
    lib = Box()
    lib.value = 9
    return lib.value
print(run(), lib.value)
''', b"9 100\n",
            redtest="value = 100\ndef fetch(x: int = 11) -> int:\n    return x\n")

    def test_cbcopy(self):
        self.check_levels('''
import redtest
cb = redtest.fetch
other = cb
print(other())
''', b"11\n",
            redtest="value = 100\ndef fetch(x: int = 11) -> int:\n    return x\n")

    def test_branch_defaults(self):
        self.check_levels('''
def run(flag: bool) -> int:
    if flag:
        import redtest as lib
    else:
        import bluetest as lib
    return lib.fetch()
print(run(True), run(False))
''', b"11 22\n",
            redtest="value = 100\ndef fetch(x: int = 11) -> int:\n    return x\n",
            bluetest="def fetch(x: int = 22) -> int:\n    return x\n")

    def test_frombranch_defaults(self):
        self.check_levels('''
def run(flag: bool) -> int:
    if flag:
        from redtest import fetch
    else:
        from bluetest import fetch
    return fetch()
print(run(True), run(False))
''', b"11 22\n",
            redtest="value = 100\ndef fetch(x: int = 11) -> int:\n    return x\n",
            bluetest="def fetch(x: int = 22) -> int:\n    return x\n")

    def test_callback_copy_branch(self):
        self.check_levels('''
import redtest
import bluetest
def run(flag: bool) -> int:
    cb = redtest.fetch
    if flag:
        cb = bluetest.fetch
    copy = cb
    return copy()
print(run(True), run(False))
''', b"22 11\n",
            redtest="value = 100\ndef fetch(x: int = 11) -> int:\n    return x\n",
            bluetest="def fetch(x: int = 22) -> int:\n    return x\n")

    def test_alias_properties(self):
        self.check_levels('''
import redtest as red
import bluetest as blue
def run(flag: bool) -> int:
    if flag:
        import redtest as lib
    else:
        import bluetest as lib
    lib.value = lib.value + 1
    return lib.value
print(run(True), run(False), red.value, blue.value)
''', b"12 23 12 23\n",
            redtest="value = 11\n",
            bluetest="value = 22\n")

    def test_alias_loop(self):
        self.check_levels('''
def run() -> None:
    for i in range(4):
        if i % 2 == 0:
            import redtest as lib
        else:
            import bluetest as lib
        print(lib.fetch())
run()
''', b"11\n22\n11\n22\n",
            redtest="def fetch() -> int:\n    return 11\n",
            bluetest="def fetch() -> int:\n    return 22\n")

    def test_alias_missing(self):
        self.check_levels('''
def run(flag: bool) -> int:
    if flag:
        import redtest as lib
    return lib.fetch()
try:
    print(run(False))
except UnboundLocalError:
    print("unbound")
''', b"unbound\n",
            redtest="def fetch() -> int:\n    return 11\n")

    def test_alias_copied(self):
        self.check_levels('''
def run(flag: bool) -> int:
    if flag:
        import redtest as lib
    else:
        import bluetest as lib
    a = lib.fetch
    b = a
    c = b
    return c()
print(run(False), run(True))
''', b"22 11\n",
            redtest="value = 100\ndef fetch(x: int = 11) -> int:\n    return x\n",
            bluetest="def fetch(x: int = 22) -> int:\n    return x\n")

    def test_alias_from_copy(self):
        self.check_levels('''
def run(flag: bool) -> int:
    if flag:
        from redtest import fetch as cb
    else:
        from bluetest import fetch as cb
    other = cb
    return other()
print(run(False), run(True))
''', b"22 11\n",
            redtest="value = 100\ndef fetch(x: int = 11) -> int:\n    return x\n",
            bluetest="def fetch(x: int = 22) -> int:\n    return x\n")


    def test_copied_global_import(self):
        self.check_levels('''
from redtest import fetch
alternate = fetch
print(alternate())
''', b"11\n",
            redtest="value = 100\ndef fetch(x: int = 11) -> int:\n    return x\n")

    def test_from_import_missing(self):
        self.check_levels('''
def run(flag: bool) -> int:
    if flag:
        from redtest import fetch
    return fetch()
try:
    print(run(False))
except UnboundLocalError:
    print("unbound")
''', b"unbound\n",
            redtest="def fetch() -> int:\n    return 11\n")

    def test_nested_import_defaults(self):
        self.check_levels('''
import outerdefs
print(outerdefs.read(), outerdefs.imported())
''', b"11 22\n",
            outerdefs="LIMIT = 11\nfrom innerdefs import read as imported\ndef read(x: int = LIMIT) -> int:\n    return x\n",
            innerdefs="LIMIT = 22\ndef read(x: int = LIMIT) -> int:\n    return x\n")

    def test_multiple_import_items(self):
        self.check_levels('''
import outerdefs as first, sibling as second
print(first.read(), second.read())
''', b"11 33\n",
            outerdefs="from innerdefs import read as imported\ndef read(x: int = 11) -> int:\n    return x\n",
            innerdefs="def read() -> int:\n    return 22\n",
            sibling="def read() -> int:\n    return 33\n")

    def test_intrinsic_local_import(self):
        self.check_levels('''
from itertools import combinations as pick
def local() -> int:
    from itertools import permutations as pick
    return len(list(pick([1, 2, 3], 2)))
def outer() -> int:
    return len(list(pick([1, 2, 3], 2)))
print(outer(), local(), outer())
''', b"3 6 3\n")

    def test_imported_slot_layout(self):
        self.check_levels('''
import layoutchild
import layoutbase
a = layoutchild.Child(10)
a.extra = 6
b = layoutbase.Root(20)
print(a.count, a.alpha, a.zeta, a.extra)
print(a.total(), a.factor(), a.plus(), a.plus(1))
print(b.total(1), b.factor())
''', b"10 2 4 6\n19 9 13 7\n27 5\n",
            layoutbase=(
                "class Root:\n"
                "    count: int\n"
                "    def __init__(self, x: int) -> None:\n"
                "        self.count = x\n"
                "        self.zeta = 4\n"
                "        self.alpha = 2\n"
                "    def total(self, offset: int = 3) -> int:\n"
                "        return self.count + self.alpha + self.zeta + offset\n"
                "    def factor(self) -> int:\n"
                "        return 5\n"
            ),
            layoutchild=(
                "from layoutbase import Root\n"
                "class Child(Root):\n"
                "    extra: int\n"
                "    def factor(self) -> int:\n"
                "        return 9\n"
                "    def plus(self, delta: int = 7) -> int:\n"
                "        return self.extra + delta\n"
            ))

    def test_independent_module_slots(self):
        self.check_levels('''
import northslots
import southslots
a = northslots.North()
b = southslots.South()
print(a.first(), a.second(), b.first(), b.second())
''', b"1 2 3 4\n",
            northslots=(
                "class North:\n"
                "    def first(self) -> int:\n"
                "        return 1\n"
                "    def second(self) -> int:\n"
                "        return 2\n"
            ),
            southslots=(
                "class South:\n"
                "    def second(self) -> int:\n"
                "        return 4\n"
                "    def first(self) -> int:\n"
                "        return 3\n"
            ))

    def test_module_property_layout(self):
        self.check_levels('''
import marked
obj = marked.Point(8)
print(obj.start, obj.end, obj.width, obj.scale())
''', b"8 10 2 6\n",
            marked=(
                "class Point:\n"
                "    def __init__(self, x: int) -> None:\n"
                "        self.start = x\n"
                "        self.end = 10\n"
                "    @property\n"
                "    def width(self) -> int:\n"
                "        return self.end - self.start\n"
                "    def scale(self, by: int = 3) -> int:\n"
                "        return self.width * by\n"
            ))

    def test_module_enum_entries(self):
        self.check_levels('''
import states
print(len(states.Status))
for entry in states.Status:
    print(entry.name, entry.value)
print(states.Status(5).name)
''', b"2\nREADY 5\nSTOP 2\nREADY\n",
            states=(
                "from enum import Enum\n"
                "class Status(Enum):\n"
                "    READY = 5\n"
                "    STOP = 2\n"
            ))

    def test_inherited_class_methods(self):
        self.check_levels('''
from childmod import Child
print(Child.adjust(9), Child.label(6))
''', b"12 12\n",
            basemod=(
                "class Parent:\n"
                "    @staticmethod\n"
                "    def adjust(x: int, scale: int = 3) -> int:\n"
                "        return x + scale\n"
                "    @classmethod\n"
                "    def label(cls, x: int) -> int:\n"
                "        return x * 2\n"
            ),
            childmod=(
                "from basemod import Parent\n"
                "class Child(Parent):\n"
                "    pass\n"
            ))

    def test_native_function_scope(self):
        self.check_levels('''
from math import floor as rounder
def inside() -> int:
    from math import ceil as rounder
    return rounder(1.25)
print(rounder(1.25), inside(), rounder(1.25))
''', b"1 2 1\n")

    def test_native_parameter_mask(self):
        self.check_levels('''
from typing import Callable
from math import floor as adjust
def plus(x: int) -> int:
    return x + 4
def use(adjust: Callable[[int], int]) -> int:
    return adjust(3)
print(use(plus), adjust(2.5))
''', b"7 2\n")

    def test_native_join_alias(self):
        self.check_levels('''
from os.path import join as combine
print(combine("aa", "bb"))
''', b"aa/bb\n")

    def test_native_class_scope(self):
        self.check_levels('''
from pathlib import Path as Maker
def make() -> int:
    from collections import Counter as Maker
    return Maker([2, 2, 3])[2]
print(make(), str(Maker("x")))
''', b"2 x\n")

    def test_qualified_peer_classes(self):
        self.check_levels('''
import eastside as left
import westside as right
a = left.Box(7)
b = right.Box("ok")
print(a.value(), b.value(), a.n, b.s)
''', b"8 ok! 7 ok\n",
            eastside=(
                "class Box:\n"
                "    n: int\n"
                "    def __init__(self, n: int) -> None:\n"
                "        self.n = n\n"
                "    def value(self) -> int:\n"
                "        return self.n + 1\n"
            ),
            westside=(
                "class Box:\n"
                "    s: str\n"
                "    def __init__(self, s: str) -> None:\n"
                "        self.s = s\n"
                "    def value(self) -> str:\n"
                "        return self.s + \"!\"\n"
            ))

    def test_partial_scopes(self):
        self.check_levels('''
from functools import partial
def left(a: int, extra: int = 7) -> int:
    return a + extra
def right(a: int, extra: int = 2) -> int:
    return a * extra
p = partial(left, 3)
def inside() -> int:
    p = partial(right, 4)
    return p()
print(p(), inside(), p())
''', b"10 8 10\n")

    def test_callback_parameter(self):
        self.check_levels('''
import redlib
import bluelib
def invoke(cb) -> int:
    return cb()
print(invoke(redlib.fetch), invoke(bluelib.fetch))
''', b"11 22\n",
            redlib=(
                "def fetch(x: int = 11) -> int:\n"
                "    return x\n"
            ),
            bluelib=(
                "def fetch(x: int = 22) -> int:\n"
                "    return x\n"
            ))

    def test_callback_result(self):
        self.check_levels('''
import redlib
import bluelib
def select(flag: bool):
    if flag:
        return redlib.fetch
    return bluelib.fetch
f = select(True)
print(f(), select(False)())
''', b"11 22\n",
            redlib=(
                "def fetch(x: int = 11) -> int:\n"
                "    return x\n"
            ),
            bluelib=(
                "def fetch(x: int = 22) -> int:\n"
                "    return x\n"
            ))

    def test_callback_list(self):
        self.check_levels('''
import redlib
import bluelib
fns = [redlib.fetch, bluelib.fetch]
print(fns[0](), fns[1]())
''', b"11 22\n",
            redlib=(
                "def fetch(x: int = 11) -> int:\n"
                "    return x\n"
            ),
            bluelib=(
                "def fetch(x: int = 22) -> int:\n"
                "    return x\n"
            ))

    def test_callback_dict(self):
        self.check_levels('''
import redlib
import bluelib
fns = {"r": redlib.fetch, "b": bluelib.fetch}
cb = fns["b"]
print(fns["r"](), cb())
''', b"11 22\n",
            redlib=(
                "def fetch(x: int = 11) -> int:\n"
                "    return x\n"
            ),
            bluelib=(
                "def fetch(x: int = 22) -> int:\n"
                "    return x\n"
            ))

    def test_callback_explicit(self):
        self.check_levels('''
import redlib
import bluelib
from typing import Callable
def invoke(cb: Callable[[int], int]) -> int:
    return cb()
print(invoke(redlib.fetch), invoke(bluelib.fetch))
''', b"11 22\n",
            redlib=(
                "def fetch(x: int = 11) -> int:\n"
                "    return x\n"
            ),
            bluelib=(
                "def fetch(x: int = 22) -> int:\n"
                "    return x\n"
            ))

    def test_callback_mixed_sources(self):
        self.check_levels('''
import redlib
import bluelib
def local(x: int = 33) -> int:
    return x
def run(cb) -> int:
    return cb()
print(run(local), run(redlib.fetch), run(bluelib.fetch))
''', b"33 11 22\n",
            redlib=(
                "def fetch(x: int = 11) -> int:\n"
                "    return x\n"
            ),
            bluelib=(
                "def fetch(x: int = 22) -> int:\n"
                "    return x\n"
            ))

    def test_callback_keyword(self):
        self.check_levels('''
import options
def run(cb) -> int:
    return cb(y=7)
print(run(options.add))
''', b"18\n",
            options=(
                "def add(x: int = 11, y: int = 3) -> int:\n"
                "    return x + y\n"
            ))

    def test_callback_identity_once(self):
        self.check_levels('''
import redlib
import bluelib
calls = 0
def pick(flag: bool):
    global calls
    calls += 1
    if flag:
        return redlib.fetch
    return bluelib.fetch
print(pick(False)(), calls, pick(True)(), calls)
''', b"22 1 11 2\n",
            redlib=(
                "def fetch(x: int = 11) -> int:\n"
                "    return x\n"
            ),
            bluelib=(
                "def fetch(x: int = 22) -> int:\n"
                "    return x\n"
            ))

    def test_qualified_peer_annotations(self):
        self.check_levels('''
from eastside import Box as Number
from westside import Box as Word
def use(a: Number, b: Word) -> str:
    return b.value() + str(a.value())
print(use(Number(7), Word("ok")))
''', b"ok!8\n",
            eastside=(
                "class Box:\n"
                "    n: int\n"
                "    def __init__(self, n: int) -> None:\n"
                "        self.n = n\n"
                "    def value(self) -> int:\n"
                "        return self.n + 1\n"
            ),
            westside=(
                "class Box:\n"
                "    s: str\n"
                "    def __init__(self, s: str) -> None:\n"
                "        self.s = s\n"
                "    def value(self) -> str:\n"
                "        return self.s + \"!\"\n"
            ))

    def test_callback_local_closure(self):
        self.check_levels('''
from typing import Callable
def factory(n: int):
    def calc(x: int = 4) -> int:
        return x + n
    return calc
def run(cb: Callable[[int], int]) -> int:
    return cb()
print(run(factory(9)))
''', b"13\n")

    def test_mixed_wrappers(self):
        self.check_levels('''
from functools import partial
def plus(a: int, b: int) -> int:
    return a + b
class Mul:
    def twice(self, x: int) -> int:
        return x * 2
p = partial(plus, 5)
m = Mul()
q = m.twice
r = partial(plus, 7)
print(p(1), q(4), r(3))
''', b"6 8 10\n")

    def test_float_literals(self):
        expected = b"1.5 True True\n-0.5 1.5\n3.125 -5.5 -2.375\n1.5 7 ok\n1.5\n9.25\n"
        for level in ("-O0", "-O2"):
            with self.subTest(level=level):
                self.assertEqual(self.run_program(FLOATS, level), expected)
                original = ROOT / "bench/unknown/u5_dict_multiuse.py"
                self.assertEqual(self.run_program(original, level), b"700000.0\n")

    def test_float_call_and_merge(self):
        expected = b"1.5\n1.5\n-1.25\n3.5 4.25\n1.5 2.5 -2.5\n1.5 -2.5\n22.5 1.5\n"
        for level in ("-O0", "-O2"):
            with self.subTest(level=level):
                self.assertEqual(self.run_program(BOUNDARIES, level), expected)

    def test_cross_worker_receipts(self):
        self.assertEqual(self.run_program(ACK, "-O2", workers=8), b"12000 0\n")

    def assert_clean_reject(self, source, needles, level="-O0"):
        # unsup 走驱动正常诊断路径：退出码 2、stderr 含 unsupported、无 Python 异常栈。
        with TemporaryDirectory() as temp:
            path = Path(temp) / "negative.py"
            path.write_text(source, encoding="utf-8")
            exe = Path(temp) / "negative_bin"
            r = subprocess.run(
                [CC, "build", level, "-o", exe, path],
                cwd=ROOT, capture_output=True, timeout=90,
            )
            stderr = r.stderr.decode("utf-8", "replace")
            self.assertEqual(r.returncode, 2, msg=f"expected rc=2, got {r.returncode}:\n{stderr}")
            self.assertNotIn("Traceback (most recent call last)", stderr)
            self.assertIn("unsupported:", stderr)
            for needle in needles:
                self.assertIn(needle, stderr)

    def test_decl_init_cross_type_rejects(self):
        cases = [
            ('x: int = "s"\nprint(x)\n', ("str -> int",)),
            ('def main() -> None:\n    x: int = "s"\n    print(x)\nmain()\n', ("str -> int",)),
            ('x: str = 123\nprint(x)\n', ("int -> str",)),
            ('x: float = "s"\nprint(x)\n', ("str -> float",)),
            ('x: str = None\nprint(x)\n', ("None -> str",)),
            ('x: int = None\nprint(x)\n', ("None -> int",)),
            ('x: int = 1.5\nprint(x)\n', ("float -> int",)),
        ]
        for src, needles in cases:
            with self.subTest(src=src.strip()):
                self.assert_clean_reject(src, needles)

    def test_decl_reassign_cross_type_rejects(self):
        cases = [
            ('x: str = "a"\nx = 123\nprint(x)\n', ("int -> str",)),
            ('def main() -> None:\n    x: str = "a"\n    x = 123\n    print(x)\nmain()\n', ("int -> str",)),
            ('def main() -> None:\n    x: int = 1\n    x = 1.5\n    print(x)\nmain()\n', ("float -> int",)),
            ('def main() -> None:\n    x: int\n    x = "s"\n    print(x)\nmain()\n', ("str -> int",)),
        ]
        for src, needles in cases:
            with self.subTest(src=src.strip()):
                self.assert_clean_reject(src, needles)

    def test_return_ann_cross_type_rejects(self):
        cases = [
            ('def f() -> int:\n    return "s"\nprint(f())\n', ("return statement", "str -> int")),
            ('def f() -> int:\n    return 1.5\nprint(f())\n', ("return statement", "float -> int")),
            ('def f() -> str:\n    return None\nprint(f())\n', ("return statement", "None -> str")),
            ('class C:\n    def f(self) -> int:\n        return "s"\nprint(C().f())\n', ("return statement", "str -> int")),
        ]
        for src, needles in cases:
            with self.subTest(src=src.strip()):
                self.assert_clean_reject(src, needles, level="-O2" if "1.5" in src else "-O0")

    def test_param_ann_cross_type_rejects(self):
        cases = [
            ('def take(n: int) -> None:\n    print(n)\ntake("s")\n', ("argument", "str -> int")),
            ('def take(n: int) -> None:\n    print(n)\ntake(1.5)\n', ("argument", "float -> int")),
            ('def take(n: int) -> None:\n    print(n)\ntake(n="s")\n', ("argument", "str -> int")),
            ('class C:\n    def take(self, n: int) -> None:\n        print(n)\nC().take(n=1.5)\n', ("argument", "float -> int")),
        ]
        for src, needles in cases:
            with self.subTest(src=src.strip()):
                self.assert_clean_reject(src, needles)

    def test_field_ann_cross_type_rejects(self):
        cases = [
            ('class C:\n    x: int\n    def __init__(self) -> None:\n        self.x = 1\nc = C()\nc.x = "s"\nprint(c.x)\n', ("str -> int",)),
            ('class C:\n    x: int\n    def __init__(self) -> None:\n        self.x = "s"\n', ("str -> int",)),
            ('class C:\n    def __init__(self) -> None:\n        self.x: int = 1\nc = C()\nc.x = "s"\nprint(c.x)\n', ("str -> int",)),
            ('class C:\n    x: int\n    def __init__(self) -> None:\n        self.x = 1\nc = C()\nc.x = 1.5\nprint(c.x)\n', ("float -> int",)),
        ]
        for src, needles in cases:
            with self.subTest(src=src.strip()):
                self.assert_clean_reject(src, needles)

    def test_annotated_list_element_rejects(self):
        cases = [
            ('xs: list[int] = ["s"]\nprint(xs[0])\n', ("list literal element", "str -> int")),
            ('xs: list[int] = []\nxs.append("s")\nprint(xs[0])\n', ("list.append", "str -> int")),
            ('xs: list[int] = []\nxs.append(1.5)\n', ("list.append", "float -> int")),
            ('xs: list[int] = [1]\nxs[0] = "s"\nprint(xs[0])\n', ("subscript element", "str -> int")),
        ]
        for src, needles in cases:
            with self.subTest(src=src.strip()):
                self.assert_clean_reject(src, needles)

    def test_star_default_checks_only_present_arguments(self):
        self.check_levels('''
def f(x: str, y: int = 7) -> int:
    return y
xs: list[str] = ["ok"]
print(f(*xs))
xs.append("bad")
try:
    print(f(*xs))
except TypeError:
    print("rejected")
def same(x: str, y: str = "default") -> str:
    return y
print(same(*xs))
''', b"7\nrejected\nbad\n")

    def test_run_resets_ready_queue(self):
        self.check_levels('''
import asyncio
async def child() -> int:
    return 5
async def main(fail: bool) -> int:
    t = asyncio.create_task(child())
    n = await child()
    if fail:
        raise ValueError("boom")
    return n
print(asyncio.run(main(False)))
try:
    print(asyncio.run(main(True)))
except ValueError:
    print("caught")
print(asyncio.run(child()))
''', b"5\ncaught\n5\n")

    def test_dynamic_container_boundaries(self):
        cases = [
            ('a: list[int] = [1]\nb: list[object] = a\nb.append(3.0)\n', 'int list cannot share'),
            ('def f(a: list[int]) -> list[object]:\n    return a\nprint(f([1]))\n', 'int list cannot share'),
            ('d: dict[str, int] = {}\nd = {"x": "bad"}\n', 'dict literal value'),
            ('def f() -> dict[str, int]:\n    return {"x": "bad"}\nprint(f()["x"])\n', 'dict literal value'),
            ('class C:\n    items: dict[str, int]\n    def __init__(self) -> None:\n        self.items = {"x": "bad"}\nprint(C().items["x"])\n', 'dict literal value'),
            ('a: dict[str, str] = {"k": "s"}\nd: dict[str, int] = {**a}\n', 'dict unpack'),
            ('a: list[object] = [2.5, 3.5]\nb: list[float] = a\nprint(b[0])\n', 'dynamic list elements'),
            ('def f(a: list[object]) -> list[float]:\n    return a\nprint(f([2.5])[0])\n', 'dynamic list elements'),
            ('def f(x: list[object]) -> None:\n    x.append(3.0)\n    x[0] = 2.5\na: list[int] = [1]\nf(a)\nprint(a[0], a[1])\n', 'int list cannot share'),
        ]
        for src, diagnostic in cases:
            for level in ('-O0', '-O2'):
                with self.subTest(src=src, level=level):
                    self.assert_clean_reject(src, (diagnostic,), level)

    def test_dynamic_list_word_check(self):
        self.check_levels('''
def first(a: list[object]) -> int:
    xs: list[int] = a
    return xs[0]
ok: list[object] = [3]
bad: list[object] = [2.5]
print(first(ok))
try:
    print(first(bad))
except TypeError:
    print("rejected")
''', b"3\nrejected\n")

    def test_float_slice_conversion(self):
        self.check_levels('''
xs: list[float] = [2.5, 1.5]
ys: list[object] = xs
zs: list[object] = [3.75]
ys[0:1] = zs
print(xs[0], ys[0], ys[1])
bad: list[object] = [9.5, "bad"]
try:
    ys[:] = bad
except TypeError:
    print(xs, ys)
ys[::-1] = [4, 5]
print(xs, ys)
zs[:] = xs
print(zs[0], zs[1])
''', b"3.75 3.75 1.5\n[3.75, 1.5] [3.75, 1.5]\n[5.0, 4.0] [5.0, 4.0]\n5.0 4.0\n")

    def test_dynamic_float_list_view(self):
        self.check_levels('''
class Holder:
    def __init__(self, xs: list[float]) -> None:
        self.items: list[object] = xs

def make() -> list[object]:
    a: list[float] = [2.5]
    return a

xs: list[float] = [2.5, 1.5]
ys: list[object] = xs
print(xs is ys, ys[0], ys[1])
ys[0] = 7.5
print(xs[0], ys[0])
xs[0] = 3.5
print(xs[0], ys[0])
ys.append(4.5)
print(xs, ys)
print(2.5 in ys, 3.5 in ys, ys.index(3.5), ys.count(4.5))
print(ys.pop(), xs)
ys.sort()
print(xs, ys)
print(make()[0], Holder([2.5]).items[0])
''', b"True 2.5 1.5\n7.5 7.5\n3.5 3.5\n[3.5, 1.5, 4.5] [3.5, 1.5, 4.5]\nFalse True 0 1\n4.5 [3.5, 1.5]\n[1.5, 3.5] [1.5, 3.5]\n2.5 2.5\n")

    def test_return_list_float_widen(self):
        self.check_levels('''
def make() -> list[float]:
    return [1, 2]
print(make()[0], make()[1])
''', b"1.0 2.0\n")

    def test_explicit_container_cross_rejects(self):
        cases = [
            ('a: list[str] = ["bad"]\nb: list[int] = a\nprint(b[0])\n',
             ("list[str] -> list[int]", "str/bytes assigned to numeric type")),
            ('def f(xs: list[int]) -> int:\n    return xs[0]\nprint(f(["bad"]))\n',
             ("argument", "list[str] -> list[int]")),
            ('def f() -> list[int]:\n    return ["bad"]\nprint(f()[0])\n',
             ("return statement", "list[str] -> list[int]")),
            ('a: list[list[int]] = [["bad"]]\nprint(a[0][0])\n',
             ("list literal element", "list[str] -> list[int]")),
            ('xs: list[int] = 7\nprint(xs)\n',
             ("scalar assigned to container type",)),
            ('d: dict[str, int] = [1]\nprint(len(d))\n',
             ("container kind mismatch",)),
            ('class C:\n    items: list[int]\n    def __init__(self) -> None:\n        self.items = [1]\nC().items.append("bad")\n',
             ("list.append of 'items'", "str -> int")),
            ('s: dict[str, float] = {"x": 2.5}\nd: dict[str, object] = s\nprint(d["x"])\n',
             ("dict[str, float] -> dict[str, unknown]", "float dict_value")),
        ]
        for src, needles in cases:
            with self.subTest(src=src.strip()):
                self.assert_clean_reject(src, needles)

    def test_print_sep_end_non_string_rejects(self):
        self.assert_clean_reject('print("a", sep=2)\n', ("print() 'sep' must be a string",))
        self.assert_clean_reject('print("a", end=1)\n', ("print() 'end' must be a string",))
        self.assert_clean_reject('print("a", sep=None)\n', ("print() 'sep' must be a string",))

    def test_unbound_global_subscript_clean_reject(self):
        self.assert_clean_reject('zzz["x"] = "1"\n', ("unknown name zzz",))

    def test_decl_explicit_cast_and_legal_rebind_ok(self):
        self.check_levels(
            'print(int(3.7), cast_int(3.7), cast_u8(3.7))\n',
            b"3 3 3\n",
        )
        self.check_levels(
            'x: float = 1\nassert x == 1.0\nv = "a"\nv = 1.5\nprint(x == 1.0, v == 1.5)\n',
            b"True True\n",
        )

    def test_annotated_dict_key_value_rejects(self):
        cases = [
            ('a: dict[str, int] = {"x": "bad"}\nprint(a["x"])\n',
             ("dict literal value", "str -> int")),
            ('a: dict[str, int] = {1: 2}\nprint(len(a))\n',
             ("dict literal key", "int -> str")),
            ('a: dict[str, int] = {"x": 1.5}\nprint(a["x"])\n',
             ("dict literal value", "float -> int")),
            ('a: dict[str, int] = {}\na["x"] = "bad"\nprint(a["x"])\n',
             ("subscript value", "str -> int")),
            ('a: dict[str, int] = {}\na[1] = 2\nprint(len(a))\n',
             ("subscript key", "int -> str")),
            ('def main() -> None:\n    a: dict[str, int] = {}\n    a["x"] = "bad"\nmain()\n',
             ("subscript value", "str -> int")),
            ('def main() -> None:\n    a: dict[str, int] = {"x": "bad"}\nmain()\n',
             ("dict literal value", "str -> int")),
        ]
        for src, needles in cases:
            with self.subTest(src=src.strip()):
                self.assert_clean_reject(src, needles)
        # 合法数值提升与未标注开放容器保持放行。
        self.check_levels(
            'a: dict[str, float] = {"x": 1}\nprint(a["x"])\nb = {"x": 1}\nb["y"] = "s"\nprint(len(b))\n',
            b"1.0\n2\n",
        )

    def test_environ_alias_assign_rejects(self):
        # 别名赋值会把每次访问重建的快照固化成一次性副本，后续 d[k]=v 静默丢失；
        # 编译期显式拒绝，引导改用 dict(os.environ) 或直接写 os.environ[k]。
        cases = [
            ('import os\nd = os.environ\nd["K"] = "1"\nprint(d)\n',
             ("os.environ is a process-environment snapshot",)),
            ('import os\nd: dict[str, str] = os.environ\nprint(d)\n',
             ("os.environ is a process-environment snapshot",)),
            ('import os\ndef f() -> None:\n    d = os.environ\n    d["K"] = "1"\nf()\n',
             ("os.environ is a process-environment snapshot",)),
            ('import os as o\nd = o.environ\nd["K"] = "1"\n',
             ("os.environ is a process-environment snapshot",)),
            ('from os import environ\nprint(environ)\n',
             ("from-import os member environ",)),
        ]
        for src, needles in cases:
            with self.subTest(src=src.strip()):
                self.assert_clean_reject(src, needles)

    def test_environ_mutators_reject(self):
        cases = [
            ('import os\nos.environ.clear()\n', ("os.environ.clear() is not supported",)),
            ('import os\nos.environ.popitem()\n', ("os.environ.popitem() is not supported",)),
            ('import os\nos.environ.setdefault("K", "V")\n', ("os.environ.setdefault() is not supported",)),
            ('import os\nd: dict[str, str] = {"A": "1"}\nos.environ.update(**d)\n',
             ("os.environ.update() does not support ** unpacking",)),
            ('import os\nos.environ.pop("K", 1)\n', ("os.environ.pop() default must be str",)),
            ('import os\nos.environ.update({"A": 1})\n', ("os.environ.update() requires dict[str, str]",)),
        ]
        for src, needles in cases:
            with self.subTest(src=src.strip()):
                self.assert_clean_reject(src, needles)


if __name__ == "__main__":
    unittest.main()
