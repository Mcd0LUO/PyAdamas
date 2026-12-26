# unknown slot ownership (double-inc leak) + re empty-match advancement
#
# Both parts are checked with ASan detect_leaks=1 (the suite defaults to detect_leaks=0):
#   1) unknown element written to slot / for loop variable / global / field / unknown param:
#      the old scheme double-inc'd pa_rc_inc_unknown on every global/field write, and slot-like paths
#      "retain on write, no release on exit"; after strings became index leaves these were visible leaks.
#   2) re.findall / re.finditer empty-match advancement: after an empty match the next search starts from
#      the same position and rejects another empty match there (CPython 3.7+); otherwise a non-empty branch
#      at the same start position is missed.
import re

# -- 1) unknown slot / for variable (local) --
def local_unknown() -> None:
    xs: list[object] = []
    i: int = 0
    while i < 200:
        xs.append("local-" + str(i) + "-xxxxxxxx")
        i = i + 1
    s: object = xs[0]
    t: object = xs[199]
    print(s)
    print(t)
    total: int = 0
    for v in xs:
        total = total + len(str(v))
    print(total)
    last: object = xs[100]
    print(last)

local_unknown()

# -- 2) unknown global (store_global double-inc path) --
GS: list[object] = []
j: int = 0
while j < 150:
    GS.append("global-" + str(j) + "-yyyyyyyy")
    j = j + 1
GV: object = GS[0]
print(GV)
for gv in GS:
    if len(str(gv)) < 10:
        print("bad")
print(GS[149])

# -- 3) unknown field (store_field double-inc path) --
# The class-level annotation keeps the field's static type unknown (a `self.v: object = 0` written in __init__
# would be narrowed to int by typecheck from the first assignment and not test the unknown field path).
class Box:
    v: object

b: Box = Box()
b.v = GS[149]
print(b.v)
b.v = 42
print(b.v)

# -- 4) unknown param (entry retain / exit release symmetric) --
def pick(x: object) -> object:
    if str(x) == "none":
        return 1
    return x

a: object = pick(GS[3])
print(a)
c: object = pick(42)
print(c)

# -- 5) re.findall / finditer empty-match advancement --
print(re.findall(r"\b|a", "ab"))
print(re.findall(r"|a", "ab"))
print(re.findall(r"a*|b", "ab"))
print(re.findall(r"\b|ab", "ab"))
print(re.findall(r"(?=a)|a", "ab"))
print(re.findall(r"(?=a)a", "aab"))
print(re.findall(r"(?<=a)b", "aab"))
print(re.findall(r"\b|.", "ab"))
print(re.findall(r"(\b)+", "ab"))
print(re.findall(r"(a*)+", "aaa"))
print(re.findall(r"x*|y", "xaby"))
spans: list[tuple[int, int]] = []
for m in re.finditer(r"\b|a", "ab"):
    spans.append(m.span())
print(spans)
spans2: list[tuple[int, int]] = []
for m in re.finditer(r"a*|b", "ab"):
    spans2.append(m.span())
print(spans2)
print(re.findall(r"^", ""))
print(re.findall(r"\A", ""))
print(re.findall(r"$", ""))
print(re.findall(r"", "ab"))
print(re.findall(r"\b", "ab"))
# --- expect ---
# local-0-xxxxxxxx
# local-199-xxxxxxxx
# 3490
# local-100-xxxxxxxx
# global-0-yyyyyyyy
# global-149-yyyyyyyy
# global-149-yyyyyyyy
# 42
# global-3-yyyyyyyy
# 42
# ['', 'a', '']
# ['', 'a', '', '']
# ['a', '', 'b', '']
# ['', 'ab', '']
# ['', 'a']
# ['a', 'a']
# ['b']
# ['', 'a', 'b', '']
# ['', '']
# ['', '']
# ['x', '', '', '', 'y', '']
# [(0, 0), (0, 1), (2, 2)]
# [(0, 1), (1, 1), (1, 2), (2, 2)]
# ['']
# ['']
# ['']
# ['', '', '']
# ['', '']
