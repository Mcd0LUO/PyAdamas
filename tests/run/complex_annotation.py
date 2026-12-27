# 434: complex used as return/parameter/variable annotation must not silently degrade to unknown.
# parse_annotation had no complex branch, so `-> complex` degraded to unknown and
# callers printed the pointer as an integer (like 94718388971600).


def pick(flag: bool) -> complex:
    if flag:
        return 1j
    return 2 + 3j


def scale(z: complex, k: float) -> complex:
    return z * k


def mag2(z: complex) -> float:
    a: float = abs(z)
    return a * a


z: complex = 3 + 4j
print(pick(True))
print(pick(False))
print(scale(z, 2.0))
print(mag2(z))
print(isinstance(z, complex))
# --- expect ---
# 1j
# (2+3j)
# (6+8j)
# 25.0
# True
