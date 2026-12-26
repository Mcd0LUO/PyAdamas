# sorted(key= returns user-class instances): sort by __lt__ (the old implementation sorted by heap address, silently unsorted).
# Also covers kind 3 (key return type not inferable) numeric/str families, stability, TypeError,
# and pa_list_sort's kind-3 instance path (regression after extracting uk_sort_family).

class P:
    x: int
    name: str
    def __init__(self, x: int, name: str) -> None:
        self.x = x
        self.name = name
    def __lt__(self, other: P) -> bool:
        return self.x < other.x
    def __repr__(self) -> str:
        return self.name

# 1) construction order is opposite to expected order: the old implementation returned the original order by heap address
a: P = P(3, "a")
b: P = P(1, "b")
c: P = P(2, "c")
ps: list[P] = [a, b, c]

def ident(p: P) -> P:
    return p
print(sorted(ps, key=ident))
print(ps)

# 2) unannotated return type (kind 3) takes the same object comparison path
def ident2(p: P):
    return p
print(sorted(ps, key=ident2))

# 3) key creates a new instance each time (key object RC/lifetime)
def fresh(p: P) -> P:
    return P(p.x, p.name)
print(sorted(ps, key=fresh))

# 4) stability: equal keys keep their original relative order
ps2: list[P] = [P(2, "x"), P(1, "y"), P(2, "z"), P(1, "w")]
print(sorted(ps2, key=ident))

# 5) reverse=True
print(sorted(ps, key=ident, reverse=True))

# 6) kind 3 numeric family: float keys no longer compared by bit pattern/pointer
def half(v: int):
    return v / 2.0
print(sorted([3, 1, 2], key=half))
print(sorted([-3, 1, -2], key=half))

# 7) kind 3 str family
def tail(s: str):
    return s[1:]
print(sorted(["za", "ab", "bc", "aa"], key=tail))

# 8) class without __lt__: TypeError instead of silently sorting by address
class Q:
    x: int
    def __init__(self, x: int) -> None:
        self.x = x

def qkey(v: int) -> Q:
    return Q(v)
try:
    sorted([2, 1], key=qkey)
    print("no error")
except TypeError:
    print("TypeError")

# 9) large table (>64) stability: equal-key groups keep original order
big: list[P] = []
i: int = 0
while i < 200:
    big.append(P((i * 37) % 5, "p" + str(i)))
    i += 1
sb = sorted(big, key=ident)
ok: bool = True
j: int = 1
while j < len(sb):
    if sb[j].x < sb[j - 1].x:
        ok = False
    if sb[j].x == sb[j - 1].x:
        n0: int = int(sb[j - 1].name[1:])
        n1: int = int(sb[j].name[1:])
        if n1 < n0:
            ok = False
    j += 1
print(len(sb), sb[0].x, sb[-1].x, ok)

# 10) in-place list.sort() kind-3 instance path (pa_list_sort) still uses __lt__
raw: list[P] = [P(2, "m"), P(3, "n"), P(1, "o")]
raw.sort()
print(raw)
# --- expect ---
# [b, c, a]
# [a, b, c]
# [b, c, a]
# [b, c, a]
# [y, w, x, z]
# [a, c, b]
# [1, 2, 3]
# [-3, -2, 1]
# ['za', 'aa', 'ab', 'bc']
# TypeError
# 200 0 4 True
# [o, m, n]
