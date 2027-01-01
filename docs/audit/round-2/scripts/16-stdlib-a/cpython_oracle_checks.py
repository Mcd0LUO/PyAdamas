"""Round-2 stdlib-A oracle checks (CPython only; does NOT import PyAdamas).

Purpose: pin the upstream semantics for the first-round findings whose fix is
hard to verify by static reading alone, and for residual edge cases.
Run:  python cpython_oracle_checks.py
"""
from __future__ import annotations

import copy
import csv
import decimal
import fnmatch
import fractions
import io
import locale
import os
import statistics
import sys


def section(name: str) -> None:
    print(f"\n== {name} ==")


def main() -> None:
    print("python", sys.version.split()[0], "os.name=", os.name,
          "preferredencoding=", locale.getpreferredencoding(False))

    section("F-01 fnmatch normcase (Windows target)")
    print("fnmatch(FOO.TXT,*.txt) =", fnmatch.fnmatch("FOO.TXT", "*.txt"))
    print("fnmatchcase(FOO.TXT,*.txt) =",
          fnmatch.fnmatchcase("FOO.TXT", "*.txt"))
    print("fnmatch(a/b,a\\b) =", fnmatch.fnmatch("a/b", "a\\b"))
    print("fnmatch.filter =", fnmatch.filter(["FOO.TXT", "x.txt"], "*.txt"))

    section("F-03 copy tuple memo + frozenset deep copy")
    a = ([1],)
    root = (a, a)
    c = copy.deepcopy(root)
    print("shared tuple preserved:", c[0] is c[1])

    class MutableHashable:
        def __init__(self, v):
            self.v = v

        def __hash__(self):
            return hash(self.v)

        def __eq__(self, other):
            return isinstance(other, MutableHashable) and self.v == other.v

    fs = frozenset([MutableHashable(1)])
    cfs = copy.deepcopy(fs)
    print("frozenset rebuilt:", type(cfs) is frozenset,
          "member copied:", next(iter(cfs)) is not next(iter(fs)))

    # Tuple reachable through a mutable container. CPython inserts the tuple
    # into the memo *before* recursing, so the copied cycle keeps the root
    # tuple identity (c[0][0] is c). PyAdamas only writes tmemo after building
    # the tuple (copy.py:84-85), which can yield an extra tuple layer.
    cyc: list = []
    tup = (cyc,)
    cyc.append(tup)
    ccyc = copy.deepcopy(tup)
    print("tuple-through-list cycle root identity preserved:",
          ccyc[0][0] is ccyc)

    section("F-07 Decimal large integral to_integral_value")
    d = decimal.Decimal("1" * 30)
    print("exp =", d.as_tuple().exponent)
    try:
        r = d.to_integral_value()
        print("returned digits:", len(r.as_tuple().digits), "exp:",
              r.as_tuple().exponent)
    except Exception as e:  # noqa: BLE001
        print("RAISED", type(e).__name__, str(e)[:80])

    section("F-08 Fraction huge balanced ratio -> float")
    fr = fractions.Fraction(10 ** 400, 10 ** 400)
    print("float =", float(fr))

    section("F-09 csv extrasaction validation at construction")
    for cls in (csv.DictWriter,):
        buf = io.StringIO()
        try:
            cls(buf, fieldnames=["a"], extrasaction="bogus")
            print("NO ERROR (unexpected)")
        except ValueError as e:
            print("ValueError:", e)

    section("F-12 configparser read_dict None with allow_no_value=False")
    import configparser
    cp = configparser.ConfigParser()
    try:
        cp.read_dict({"s": {"k": None}})
        print("accepted; get =", repr(cp.get("s", "k", fallback="<missing>")))
    except Exception as e:  # noqa: BLE001
        print("RAISED", type(e).__name__, str(e)[:80])

    section("F-10 open(encoding='') behavior")
    try:
        with open(os.devnull, "r", encoding=""):
            print("empty encoding accepted")
    except Exception as e:  # noqa: BLE001
        print("RAISED", type(e).__name__, str(e)[:80])

    section("F-02 mode / multimode tie order (first occurrence wins)")
    print("mode([2,2,1,1]) =", statistics.mode([2, 2, 1, 1]))
    print("multimode([2,1,2,1,3]) =",
          statistics.multimode([2, 1, 2, 1, 3]))

    section("heapq keyed stability (tie keeps input order)")
    import heapq
    rows = [{"k": 1, "id": "a"}, {"k": 1, "id": "b"}, {"k": 0, "id": "c"}]
    # Replicate stable sort expectation (CPython sorted reverse=True).
    desc = [x["id"] for x in sorted(rows, key=lambda x: x["k"], reverse=True)]
    asc = [x["id"] for x in sorted(rows, key=lambda x: x["k"])]
    print("sorted desc:", desc, " asc:", asc)


if __name__ == "__main__":
    main()
