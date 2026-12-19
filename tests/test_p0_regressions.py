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
    def run_program(self, source, level, workers=1):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "example.py"
            if isinstance(source, Path):
                path = source
            else:
                path.write_text(source, encoding="utf-8")
            exe = Path(temp) / "test"
            subprocess.run([CC, "build", level, "-o", exe, path], cwd=ROOT, check=True, timeout=90)
            env = dict(os.environ, PYADAMAS_VT_M=str(workers))
            return subprocess.check_output([exe], cwd=temp, env=env, timeout=30)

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


if __name__ == "__main__":
    unittest.main()
