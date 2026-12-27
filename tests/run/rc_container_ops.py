# 237_rc_container_ops -- 0.315: four container RC / semantics holes (N10/N16/N17/N18)
#
# Up to 0.314:
#   * N10  list += / *= segfault (lowering took bin.add, the backend fell back to pointer arithmetic)
#   * N16  dict.setdefault(k, []) double free (default temporary vs return value refcount accounting wrong)
#   * N17  s: set[str] = set() ignored the annotation: dynamic strings not deduplicated, RC crash at exit
#   * N18  sorted(xs, key=returns-heap-str) double free at scale (key table did not retain heap keys)
# Compared with CPython; O0/O1/O2 all agree.

# 1) list in-place += / *= (CPython __iadd__/__imul__: same object)
l: list[int] = [1, 2]
l += [3, 4]
print(l)
m: list[int] = [1, 2]
m *= 2
print(m)
# Aliases see it too (in-place semantics)
a: list[int] = [1]
alias: list[int] = a
a += [2, 3]
print(alias)
# tuple as the right operand (list.__iadd__ accepts any iterable's list form)
c: list[int] = [1, 2]
c += (5, 6)
print(c)
# 0 / negative multiple clears
d: list[int] = [1, 2]
d *= 0
print(d)
e: list[int] = [1, 2]
e *= -3
print(e)
# Repeating heap elements: refcounts must follow
f: list[str] = ["a"]
falias: list[str] = f
f *= 3
print(falias)
g: list[int] = []
g *= 4
print(g)
# Repeated in-place appends inside a loop
h: list[int] = []
for i in range(4):
    h += [i * i]
print(h)

# 2) dict.setdefault: hit returns the existing value, miss inserts and returns the default
d2: dict[str, list[int]] = {}
d2.setdefault("k", []).append(1)
d2.setdefault("k", []).append(2)
print(d2["k"])
# Bound to a variable (hit path)
v2: list[int] = d2.setdefault("k", [9])
print(v2)
# Miss path: returns the very object just inserted
v3: list[int] = d2.setdefault("z", [7, 8])
v3.append(9)
print(d2["z"])
# Default is not a literal (references an existing list directly)
shared: list[int] = [4]
d2.setdefault("w", shared)
print(d2["w"])
print(len(d2))
# Scalar defaults as before
d3: dict[str, int] = {}
print(d3.setdefault("a", 5))
print(d3.setdefault("a", 6))
print(d3)
# defaultdict control
import collections
dd = collections.defaultdict(list)
dd["q"].append(1)
dd["q"].append(2)
print(dd["q"])

# 3) empty set[str] / dict[str, *] use the annotated element type: dynamic strings deduplicate by content
s: set[str] = set()
x1: str = "x" + "y"
x2: str = "x" + "y"
s.add(x1)
s.add(x2)
s.add("ab" + "c")
print(len(s), sorted(s))
# dict() empty construction also honors the annotation
dd2: dict[str, int] = dict()
dd2["p" + "q"] = 1
dd2["pq"] = 2
print(dd2)
# Construction with elements / comprehensions (existing path) control
print(sorted(set([x1, x2, "q" + "r"])))
print(sorted({t + "!" for t in ["m", "m", "n"]}))
print(len(s))

# 4) sorted(key=returns heap str): at scale (key table heap-key RC accounting)
def idk(t: str) -> str:
    return t

rows: list[str] = []
i: int = 0
while i < 2000:
    rows.append("s" + str((i * 37) % 2000))
    i += 1
ordered: list[str] = sorted(rows, key=idk)
print(len(ordered), ordered[0], ordered[1999])
# Small scale + stability (equal keys keep original order)
pairs: list[str] = ["bb", "a", "cc", "d", "ee"]
def first(t: str) -> str:
    return t[0:1]

print(sorted(pairs, key=first))
print(sorted(pairs, key=first, reverse=True))
print(sorted(pairs, key=len))
# key returns a tuple: kind-4 lexicographic comparison path (implemented 0.312, usable since 0.315)
def pair(t: str) -> tuple[int, str]:
    return (len(t), t)

print(sorted(pairs, key=pair))
# Natural ordering control
print(sorted(rows)[0], sorted(rows)[1999])
print(rows[0], rows[1999])

# 5) in-place set operations on set / dict (&= -= ^= |=): the backend has no set bin ops;
#    falling to the integer path computed the hash table pointer as an integer (`s |= {2}` once printed set() and crashed RC)
st: set[int] = {1, 2, 3}
st |= {2, 4}
print(sorted(st))
st &= {2, 4, 9}
print(sorted(st))
st -= {4}
print(sorted(st))
st ^= {2, 5}
print(sorted(st))
# Symmetric difference both ways: intersection removals + difference additions (in one pass, not remove-then-add)
sa: set[int] = {1, 2}
sb: set[int] = {2, 3}
sa ^= sb
print(sorted(sa))
# Empty set participation
se: set[int] = set()
se |= {7}
print(sorted(se))
se &= {8}
print(sorted(se))
# Heap elements
ss: set[str] = {"a" + "b", "c"}
ss |= {"a" + "b", "d"}
ss -= {"c"}
print(len(ss), sorted(ss))
# dict |=
dm: dict[str, int] = {"a": 1}
dm |= {"b": 2}
print(dm)
# set.update control (existing path)
su: set[int] = {1}
su.update({1, 2})
print(sorted(su))

# --- expect ---
# [1, 2, 3, 4]
# [1, 2, 1, 2]
# [1, 2, 3]
# [1, 2, 5, 6]
# []
# []
# ['a', 'a', 'a']
# []
# [0, 1, 4, 9]
# [1, 2]
# [1, 2]
# [7, 8, 9]
# [4]
# 3
# 5
# 5
# {'a': 5}
# [1, 2]
# 2 ['abc', 'xy']
# {'pq': 2}
# ['qr', 'xy']
# ['m!', 'n!']
# 2
# 2000 s0 s999
# ['a', 'bb', 'cc', 'd', 'ee']
# ['ee', 'd', 'cc', 'bb', 'a']
# ['a', 'd', 'bb', 'cc', 'ee']
# ['a', 'd', 'bb', 'cc', 'ee']
# s0 s999
# s0 s1963
# [1, 2, 3, 4]
# [2, 4]
# [2]
# [5]
# [1, 3]
# [7]
# []
# 2 ['ab', 'd']
# {'a': 1, 'b': 2}
# [1, 2]
