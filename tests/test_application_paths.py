"""Application loops: character content, keyed updates and receiver lifetimes."""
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


TEXT = '''
def render(s: str) -> str:
    out = []
    for i in range(len(s)):
        c = s[i]
        if c == "a":
            out.append("!")
        else:
            out.append(c)
    return "".join(out)

def digits(n: int) -> str:
    parts = []
    for k in range(n):
        parts.append(str(k % 7))
    return "|".join(parts)

def check_text() -> None:
    for s in ["", "a", "ba", "aaBaaa", "北a京", "ßaa", "🍵a🍵"]:
        print(render(s))
    for n in [0, 1, 2, 6, 7, 8, 9, 13, 14, 31, 63, 64, 65, 97, 130]:
        print(digits(n), render("ab" * n + "a"))
    print(digits(52))

check_text()
'''


KEYS = '''
def tally(items: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for k in items:
        counts[k] = counts.get(k, 0) + 1
    return counts

def keys() -> None:
    parts: list[str] = []
    for i in range(300):
        parts.append("w" + str(i % 79))
    data = parts + parts + ["", "汉字", "", "é", "汉字"]
    d = tally(data)
    print(len(d), d[""], d["汉字"], d["é"])
    for i in range(79):
        print(i, d["w" + str(i)])

keys()
'''


OBJECTS = '''
class Cost:
    def __init__(self, n: int) -> None:
        self.n = n
    def amount(self) -> int:
        return self.n

class Double(Cost):
    def amount(self) -> int:
        return self.n + self.n

class Change(Cost):
    def amount(self) -> int:
        self.n += 1
        return self.n

def bill(rows: list[Cost]) -> int:
    total = 3
    for row in rows:
        total += row.amount()
    return total

def objects() -> None:
    a = Cost(7)
    x = Change(17)
    b = Double(9)
    rows: list[Cost] = [a, b, b, a, x, b, a, x, a]
    print(bill(rows), bill(rows), x.n)
    print(bill([a, a, a]), bill([x, x, a]), bill([]))

objects()
'''


MODULAR = '''
def modular(x: int) -> int:
    result = 0
    if x % 3 == 0:
        result += 1
    if x % 7 != 0:
        result += 2
    if x % 2147483647 == 0:
        result += 4
    return result

for j in [-9223372036854775807 - 1, -9223372036854775807, -2147483647, -9, -1, 0, 3, 7, 21, 2147483647, 9223372036854775807]:
    print(j, modular(j))
'''


# Keep inline probes in sync with the native dictionary layout.
LAYOUT = r"""
#include "rt_internal.h"
_Static_assert(offsetof(PyAdamasStr, chash) == 16, "hash");
_Static_assert(offsetof(PyAdamasDict, entries) == 8 && offsetof(PyAdamasDict, index) == 16, "tables");
_Static_assert(offsetof(PyAdamasDict, icap) == 36 && offsetof(PyAdamasDict, nent) == 40, "bounds");
_Static_assert(offsetof(PyAdamasDict, flags) == 96 && offsetof(PyAdamasDict, packed_keys) == 100, "domain");
_Static_assert(sizeof(PyAdamasDictEntry) == 32 && offsetof(PyAdamasDictEntry, key) == 8 &&
               offsetof(PyAdamasDictEntry, val) == 16, "entry");
"""


class ApplicationPaths(unittest.TestCase):
    def test_layout(self):
        subprocess.run(["cc", "-std=gnu11", "-I", ROOT / "runtime", "-x", "c", "-fsyntax-only", "-"],
                       input=LAYOUT.encode(), check=True, timeout=30)

    def test_optimized_and_checked_paths(self):
        cases = [(TEXT, (".Lchar_run_", ".Ldigit_period_")), (KEYS, (".Lbump_hit_",)),
                 (OBJECTS, (".Lvsum_publish_",)), (MODULAR, ("imulq .Ldivm_",))]
        with TemporaryDirectory() as tmp:
            for i, (source, labels) in enumerate(cases):
                with self.subTest(labels=labels):
                    self.check_case(Path(tmp) / str(i), source, labels)

    def check_case(self, exe, source, labels):
        src, asm = exe.with_suffix(".py"), exe.with_suffix(".s")
        src.write_text(source, encoding="utf-8")
        expected = subprocess.check_output([sys.executable, "-I", src], timeout=30)
        env = os.environ.copy()
        for flag in ("PYADAMAS_NO_RA", "PYADAMAS_RA_CALLER", "PYADAMAS_RA_SLOTALIAS",
                     "PYADAMAS_SUFFIX_ITUP_FAST", "PYADAMAS_RC_STATS"):
            env.pop(flag, None)
        subprocess.run([CC, src, asm, "--mode=canonical", "--opt-level=2"],
                       cwd=ROOT, env=env, check=True, timeout=90)
        text = asm.read_text()
        for label in labels:
            self.assertIn(label, text)
        for opt in ("-O0", "-O2"):
            subprocess.run([CC, "build", opt, "-o", exe, src], cwd=ROOT, env=env, check=True, timeout=90)
            for flags in ({}, {"PYADAMAS_SUFFIX_ITUP_FAST": "0", "PYADAMAS_JOIN_FLAT": "0"}):
                with self.subTest(level=opt, flags=flags):
                    self.assertEqual(subprocess.check_output([exe], cwd=exe.parent, env={**env, **flags},
                                                             timeout=30), expected)


if __name__ == "__main__":
    unittest.main()
