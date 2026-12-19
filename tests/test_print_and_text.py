"""Exercise evaluation order and packed-string lifetimes against CPython.

Run with: python3 tests/test_print_and_text.py build/native/pyadamas
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest


COMPILER = Path("build/native/pyadamas").resolve()
if __name__ == "__main__" and len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
    COMPILER = Path(sys.argv.pop(1)).resolve()


ORDER = r'''
def mark(tag: str) -> str:
    print("inside", tag)
    return tag

def fail() -> int:
    print("about to raise")
    raise ValueError("bad")

def replace(items: list[str]) -> str:
    items[0] = "new"
    items.append("tail")
    return "after"

print("outer", mark("A"), mark("B"))
print(mark("first"), mark("last"), end=mark("!"), sep=mark("/"))
print()
items = ["old-" + str(2033)]
print(items[0], replace(items), items)
print(*items, replace(items))
try:
    print("must not appear", fail())
except ValueError:
    print("caught")
print("done")
'''

TEXT = r'''
def checksum(step: int, rows: list[str], bias: int) -> int:
    score = bias
    for item in rows:
        score += len(item)
    for i in range(0, len(rows), step):
        score += len(rows[i])
    for j in range(0, len(rows), 5):
        if rows[j] == "中文":
            score += 1
    return score

def spans(n: int) -> int:
    source = ("中文|a\x00b||z|") * n
    rows = source.split("|")
    source += "changed"
    print(rows[1], rows[0], rows[-1])
    print(len(rows), len("!".join(rows)))
    return checksum(3,rows,11)

def writable(n: int) -> str:
    xs = ("11:22:33:" * n).split(":")
    xs[0] = "first"
    xs[-1] = "last"
    return "#".join(xs)

def scalar(n: int) -> int:
    d: dict[str, int] = {}
    value = 0
    for i in range(n):
        key = "数据\x00" + str(i)
        d[key] = -i
        value += d[key] + d.get(key, 2)
        d[key] = i
        if key in d:
            value += d[key]
    return value + len(d)

score = spans(611)
print(score, len(writable(803)),scalar(10031))
print("|".join(("r" * 70000+"|q").split("|"))[-3:])
'''

AGGREGATES = r'''
def summary(n: int) -> int:
    table: dict[str, int] = {}
    total = 0
    for i in range(n):
        k = "key" + str(i % 2053)
        table[k] = table.get(k, 0) + 1
        if k in table:
            total += table[k]
    return total

def copy_values(x: object) -> int:
    copied = list(x)
    copied.append("independent")
    return len(copied)

values = ["one"]
print(values, copy_values(values), values, summary(25000))
'''


class PrintAndText(unittest.TestCase):
    def compare(self, source):
        with tempfile.TemporaryDirectory() as directory:
            program = Path(directory) / "example.py"
            program.write_text(source, encoding="utf-8")
            expected = subprocess.check_output([sys.executable, str(program)])
            for level in ("-O0", "-O2"):
                exe = Path(directory) / "sample"
                subprocess.run([COMPILER, "build", level, "-o", exe, program], check=True)
                for overrides in ({}, {"PYADAMAS_TEXT_SPAN":"0", "PYADAMAS_TEXT_REGION":"0",
                                      "PYADAMAS_DICT_REUSE":"0"}):
                    with self.subTest(level=level, overrides=overrides):
                        result = subprocess.check_output([exe], env={**os.environ, **overrides})
                        self.assertEqual(result, expected)

    def test_argument_order_and_partial_output(self):
        self.compare(ORDER)

    def test_span_owner_and_materialization(self):
        self.compare(TEXT)

    def test_alias_and_probe_validity(self):
        self.compare(AGGREGATES)


if __name__ == "__main__":
    unittest.main()
