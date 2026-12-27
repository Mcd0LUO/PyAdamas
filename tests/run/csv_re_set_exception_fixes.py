# 245_regressions -- 0.322 second batch of correctness fixes (P0/P1)
#
# Covers:
#   * csv.writer accepting mixed [str, int] rows (list[str] parameters read ints as str pointers,
#     SIGSEGV; now writerow accepts list[object] and str()s each field).
#   * re zero-width repetition: `\b+` reports nothing to repeat per CPython (was infinite recursion
#     SIGSEGV); legal forms `(\b)+` / `(?:\b)+` / `(a*)+` / `(?=a)+` match
#     CPython (stop repeating when the loop body matches an empty string).
#   * re multi-capture findall: with >= 2 groups each element is a tuple (it used to infer the whole match).
#   * type(e).__name__: returns the real exception class name after except Exception.
#   * heterogeneous dict repr: {str: int|str} prints `{'a': 1, 'b': 'x'}` (it used to
#     `<dict object>`）。
#   * non-in-place set operations s | t / s & t / s - t / s ^ t (were 'not supported by the backend').
#   * generator expression element type: for v in (x for x in list[float]) keeps float.
#   * N19b: inlined float-return call + loop read of a copy slot (O2 read 0).
#
# All compared with CPython 3.14 first then expect pinned; O0/O1/O2 output identical.

import csv
import math
import re

# -- 1) csv.writer mixed rows ([str, int]) --
p: str = "/tmp/pa245_csv.csv"
f = open(p, "w", newline="")
w = csv.writer(f)
w.writerow(["x", 1])
w.writerow(["y", 3])
f.close()
g = open(p, "r", newline="")
body: str = g.read()
g.close()
print(body.replace("\r", "<CR>").replace("\n", "<LF>"))

# Row given by a list[object] variable (not a literal)
row: list[object] = ["a", 7]
q: str = "/tmp/pa245_csv2.csv"
f2 = open(q, "w", newline="")
w2 = csv.writer(f2, lineterminator="\n")
w2.writerow(row)
w2.writerows([["m", "n"], ["o", "p"]])
f2.close()
g2 = open(q)
print(g2.read().replace("\n", "|"))
g2.close()

# -- 2) re zero-width repetition --
try:
    re.findall(r"\b+", "ab")
    print("no error")
except Exception:
    print("error")

try:
    re.findall(r"\b*", "ab")
    print("no error")
except Exception:
    print("error")

try:
    re.findall(r"\b{2}", "ab")
    print("no error")
except Exception:
    print("error")

print(re.findall(r"(\b)+", "ab"))
print(re.findall(r"(?:\b)+", "ab"))
print(re.findall(r"(?:\b)*", "ab"))
print(re.findall(r"(a*)+", "ab"))
print(re.findall(r"(?=a)+", "aab"))
print(re.findall(r"(?<=a)+", "aab"))
print(re.findall(r"a*", "ab"))
print(re.findall(r"(?:a|)*?b", "aab"))
print(re.findall(r"(a*)*?b", "aab"))
print(re.findall(r"(\b|b)", "ab"))

# -- 3) re multi-capture findall (>= 2 groups -> tuple) --
print(re.findall(r"(a)(b)", "ab ab"))
print(re.findall(r"(a)?(b)", "b"))
print(re.findall(r"(a)|(b)", "ab"))
print(re.findall(r"(a)(b)?(c)", "abc ac"))
print(re.findall(r"([0-9]+)-([a-z]+)", "12-ab 34-cd"))
for k, v in re.findall(r"(\d+)-(\w+)", "1-x 2-y"):
    print("pair", k, v)
pairs: list[tuple[str, str]] = re.findall(r"(\d+)-(\w+)", "1-x")
print(pairs)
print(re.findall(r"(a)(b)(c)", "abc"))
print(re.findall(r"x", "x x"))
print(re.findall(r"(x)", "x x"))

# ── 4) type(e).__name__ ─────────────────────────────────────────
try:
    1 // 0
except Exception as e:
    print("zde", type(e).__name__)
try:
    {}["k"]
except Exception as e:
    print("key", type(e).__name__)
try:
    [1][5]
except Exception as e:
    print("idx", type(e).__name__)
try:
    raise ValueError("boom")
except Exception as e:
    print("val", type(e).__name__, str(e))
try:
    raise KeyError("a")
except KeyError as e:
    print("key2", type(e).__name__)
try:
    raise ValueError("x")
except Exception as e:
    print("wrap", type(e).__name__, str(e))
print(type(1).__name__, type("s").__name__, type(2.5).__name__)

# -- 5) heterogeneous dict repr --
d = {"a": 1, "b": "x"}
print(d)
e2 = {"k": [1, 2], "m": {"n": 2}, "s": "t"}
print(e2)
empty: dict[str, object] = {}
print(empty)
fp: str = "/tmp/pa245_dict.txt"
hf = open(fp, "w")
print(d, file=hf)
hf.close()
hr = open(fp)
print(hr.read().replace("\n", "|"))
hr.close()

# -- 6) non-in-place set operations --
s: set[int] = {1, 2, 3}
t: set[int] = {3, 4}
print(sorted(s | t), sorted(s & t), sorted(s - t), sorted(s ^ t))
print(sorted(t | s), sorted(s | set()), sorted(s - set()))
u: set[str] = {"a", "b"}
print(sorted(u | {"c"}), sorted(u & {"b"}), sorted(u - {"a"}), sorted(u ^ {"b", "c"}))
print(len(s), len(t), s)

# -- 7) generator expression element type (float) --
xs: list[float] = [1.5, 2.5]
for fv in (x for x in xs):
    print(fv)
print(sum(gx for gx in xs))
print([z for z in (x for x in xs)])

# -- 8) N19b: inlined float-return call + loop read of a copy slot --
def monthly_payment(principal: float, annual_rate: float, months: int) -> float:
    r: float = annual_rate / 12.0
    if r == 0.0:
        return principal / float(months)
    factor: float = math.pow(1.0 + r, float(months))
    num: float = principal * r * factor
    den: float = factor - 1.0
    return num / den

def amortize(principal: float, annual_rate: float, months: int) -> list[float]:
    r: float = annual_rate / 12.0
    pay: float = monthly_payment(principal, annual_rate, months)
    bal: float = principal
    interest_total: float = 0.0
    rows: list[float] = []
    for m in range(months):
        interest: float = bal * r
        principal_part: float = pay - interest
        bal = bal - principal_part
        interest_total += interest
        if m < 2 or m >= months - 2:
            rows.append(float(m + 1))
            rows.append(interest)
            rows.append(principal_part)
            rows.append(bal)
    rows.append(interest_total)
    rows.append(bal)
    return rows

print("pay", monthly_payment(300000.0, 0.045, 360))
for x in amortize(300000.0, 0.045, 360):
    print(x)

# --- expect ---
# x,1<CR><LF>y,3<CR><LF>
# a,7|m,n|o,p|
# error
# error
# error
# ['', '']
# ['', '']
# ['', '', '']
# ['', '', '']
# ['', '']
# ['', '']
# ['a', '', '']
# ['aab']
# ['aa']
# ['', 'b', '']
# [('a', 'b'), ('a', 'b')]
# [('', 'b')]
# [('a', ''), ('', 'b')]
# [('a', 'b', 'c'), ('a', '', 'c')]
# [('12', 'ab'), ('34', 'cd')]
# pair 1 x
# pair 2 y
# [('1', 'x')]
# [('a', 'b', 'c')]
# ['x', 'x']
# ['x', 'x']
# zde ZeroDivisionError
# key KeyError
# idx IndexError
# val ValueError boom
# key2 KeyError
# wrap ValueError x
# int str float
# {'a': 1, 'b': 'x'}
# {'k': [1, 2], 'm': {'n': 2}, 's': 't'}
# {}
# {'a': 1, 'b': 'x'}|
# [1, 2, 3, 4] [3] [1, 2] [1, 2, 4]
# [1, 2, 3, 4] [1, 2, 3] [1, 2, 3]
# ['a', 'b', 'c'] ['b'] ['b'] ['a', 'c']
# 3 2 {1, 2, 3}
# 1.5
# 2.5
# 4.0
# [1.5, 2.5]
# pay 1520.0559294776574
# 1.0
# 1125.0
# 395.0559294776574
# 299604.9440705223
# 2.0
# 1123.5185402644586
# 396.5373892131988
# 299208.4066813091
# 359.0
# 11.336611252060228
# 1508.7193182255971
# 1514.3770156571306
# 360.0
# 5.67891380871424
# 1514.3770156689432
# -1.1812517186626792e-08
# 247220.1346119449
# -1.1812517186626792e-08
