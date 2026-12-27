# 263_p3_call_tag -- 0.328 P3-1b: tags across direct-call parameters/returns (two-word ABI bypass)
#
# Gated module-local direct calls to local functions: the tag of an unknown parameter travels through a parallel tag array + %r11 pointer
# channel (payload placement unchanged byte for byte); the callee's $pt entry prologue loads parameter tags; the old entry
# (indirect/closure/function-value calls) clears %r11 -> parameter tags all UNK and probes fall back. An unknown
# return carries its tag via %rdx (old convention: callers ignored rdx). Covers:
#   1) parameter tag -> arithmetic/RC in the callee skip probes (int/float/str mixed);
#   2) return tag -> caller RC/arithmetic skip probes (including return of borrowed value pick(xs,i));
#   3) 8 object parameters (stack arguments + tag array coexist in the outgoing argument area);
#   4) mixed-type parameters (str/object/int interleaved; the tag array counts only unknown);
#   5) recursive object parameters/returns; loop accumulators across call boundaries;
#   6) nested direct calls (outer->ident) tag chain;
#   7) indirect function-value calls (fcl = cl) -> old entry UNK fallback, correctness does not depend on propagation.
# All compared with CPython first then expect pinned; output identical across O0/O1/O2.
def addu(a: object, b: object) -> object:
    return a + b
def ident(x: object) -> object:
    return x
def mkfloat(x: float) -> object:
    return x * 2.0
def pick(xs: list[object], i: int) -> object:
    return xs[i]
def many(a: object, b: object, c: object, d: object, e: object, f: object, g: object, h: object) -> object:
    return a + b + c + d + e + f + g + h
def mix(s: str, x: object, n: int) -> object:
    return s + str(x) + str(n)
def recu(n: int, acc: object) -> object:
    if n == 0:
        return acc
    return recu(n - 1, acc + n)
def cl(v: object) -> object:
    return v + 1
print(addu(1, 2.5))
print(addu("ab", "cd"))
print(addu(2.5, 2.5))
print(ident(7))
print(ident("s"))
print(ident(1.25))
print(mkfloat(0.5))
print(mkfloat(1.5) + 1)
xs: list[object] = [10, 2.5, "z"]
print(pick(xs, 0))
print(pick(xs, 1))
print(pick(xs, 2))
print(pick(xs, 1) + 0.5)
print(many(1, 2.5, 3, 4.5, 5, 6.5, 7, 8.5))
print(mix("v=", 3.5, 2))
print(recu(5, 0))
print(recu(4, 0.5))
acc: object = 0
i: int = 0
while i < 6:
    acc = addu(acc, i)
    i = i + 1
print(acc)
def outer(x: object) -> object:
    return ident(x)
print(outer(9.5))
print(outer("q"))
fcl = cl
print(fcl(4))
print(fcl(2.5))
def usecl(x: object) -> object:
    return fcl(x)
print(usecl(3))
print(usecl(0.25))
# --- expect ---
# 3.5
# abcd
# 5.0
# 7
# s
# 1.25
# 1.0
# 4.0
# 10
# 2.5
# z
# 3.0
# 38.0
# v=3.52
# 15
# 10.5
# 15
# 9.5
# q
# 5
# 3.5
# 4
# 1.25
