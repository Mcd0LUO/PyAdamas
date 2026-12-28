# Float and complex literal precision: canonical .6g display stays, exact payload
# (ftext + category labels) drives lowering, folding, defaults, and match.

from dataclasses import dataclass

print(1.0000001 + 2.0)
print(1.0000001)
print(1234567j)
print((1234567j).imag)
print(1.234567891234567j)
print((1.234567891234567j).imag)
print(-1.234567891234567j)

@dataclass
class D:
    a: float = 1.0000001 + 2.0
    b: float = -1.5
    c: float = 1 / 4
    d: float = 2.5 * 2
    e: float = 1 + 2.0
    n: int = 1 << 62

d = D()
print(d.a, d.b, d.c, d.d, d.e, d.n)

def fd(x: float = 1.0000001) -> float:
    return x

def fc(z: complex = 1.234567891234567j) -> complex:
    return z

print(fd())
print(fc())

f = lambda x=1.0000001 + 2.0: x
print(f())

def mt(x: float) -> str:
    match x:
        case 1.234567891234567:
            return 'hit'
        case _:
            return 'miss'

print(mt(1.234567891234567))
print(mt(1.234567891234566))

def mc(x: complex) -> str:
    match x:
        case 1.234567891234567j:
            return 'hit'
        case _:
            return 'miss'

print(mc(1.234567891234567j))
print(mc(1234567j))

# --- expect ---
# 3.0000001000000003
# 1.0000001
# 1234567j
# 1234567.0
# 1.234567891234567j
# 1.234567891234567
# (-0-1.234567891234567j)
# 3.0000001000000003 -1.5 0.25 5.0 3.0 4611686018427387904
# 1.0000001
# 1.234567891234567j
# 3.0000001000000003
# hit
# miss
# hit
# miss
