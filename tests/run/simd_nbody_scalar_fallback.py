# pyadamas: simd
# SIMD nbody scalar fallback / boundary regression: guard failure runs whole segment scalar, exception timing unchanged.
# Expected output flag-on==off==O0==O1. d2=0 case: pyadamas float div by zero gives inf/nan (divsd),
# CPython raises ZeroDivisionError -- design difference (docs section 10), not compared with CPython for that case.
import math


# int(NaN)/int(inf) now raise per CPython semantics (previously UB
# sentinel garbage, expect block used to pin garbage). Here "non-finite/out-of-range"
# is uniformly recorded as -1 to avoid relying on UB; rest remains exact int(x*1e9).
def i9(x: float) -> int:
    try:
        return int(x * 1e9)
    except ValueError:
        return -1
    except OverflowError:
        return -1

def advance(b: list[float], dt: float, steps: int, nb: int) -> None:
    for _ in range(steps):
        for i in range(nb):
            for j in range(i + 1, nb):
                dx = b[i * 7] - b[j * 7]
                dy = b[i * 7 + 1] - b[j * 7 + 1]
                dz = b[i * 7 + 2] - b[j * 7 + 2]
                d2 = dx * dx + dy * dy + dz * dz
                mag = dt / (d2 * math.sqrt(d2))
                b[i * 7 + 3] -= dx * b[j * 7 + 6] * mag
                b[i * 7 + 4] -= dy * b[j * 7 + 6] * mag
                b[i * 7 + 5] -= dz * b[j * 7 + 6] * mag
                b[j * 7 + 3] += dx * b[i * 7 + 6] * mag
                b[j * 7 + 4] += dy * b[i * 7 + 6] * mag
                b[j * 7 + 5] += dz * b[i * 7 + 6] * mag
        for i in range(nb):
            b[i * 7] += dt * b[i * 7 + 3]
            b[i * 7 + 1] += dt * b[i * 7 + 4]
            b[i * 7 + 2] += dt * b[i * 7 + 5]

def advanceu(b, dt: float, steps: int, nb: int) -> None:
    for _ in range(steps):
        for i in range(nb):
            for j in range(i + 1, nb):
                dx = b[i * 7] - b[j * 7]
                dy = b[i * 7 + 1] - b[j * 7 + 1]
                dz = b[i * 7 + 2] - b[j * 7 + 2]
                d2 = dx * dx + dy * dy + dz * dz
                mag = dt / (d2 * math.sqrt(d2))
                b[i * 7 + 3] -= dx * b[j * 7 + 6] * mag
                b[i * 7 + 4] -= dy * b[j * 7 + 6] * mag
                b[i * 7 + 5] -= dz * b[j * 7 + 6] * mag
                b[j * 7 + 3] += dx * b[i * 7 + 6] * mag
                b[j * 7 + 4] += dy * b[i * 7 + 6] * mag
                b[j * 7 + 5] += dz * b[i * 7 + 6] * mag
        for i in range(nb):
            b[i * 7] += dt * b[i * 7 + 3]
            b[i * 7 + 1] += dt * b[i * 7 + 4]
            b[i * 7 + 2] += dt * b[i * 7 + 5]

# 1) len < 7n -> range guard fallback, IndexError thrown at first out-of-bounds access (timing pinned)
b = []
for _ in range(34):
    b.append(0.0)
b[6] = 39.47841760435743
b[7] = 4.841431442464721
b[13] = 8.34336671824458
b[19] = 12.894369562139131
b[25] = 15.379697114850917
try:
    advance(b, 0.01, 1, 5)
except IndexError:
    print('idx', i9(b[3]), i9(b[10]), i9(b[31]))
# 2) mixed kind (b has int elements) -> kind!=0 guard fallback
c = []
for _ in range(14):
    c.append(0.0)
c[6] = 39.47841760435743
c[7] = 4.841431442464721
c[13] = 8.34336671824458
c[8] = 1
advanceu(c, 0.01, 3, 2)
print('kind', i9(c[7]), i9(c[10]))
# 3) coincident bodies d2=0 -> mag=inf -> nan propagation (divsd semantics, on==off pinned)
d = []
for _ in range(14):
    d.append(0.0)
d[6] = 39.47841760435743
d[13] = 8.34336671824458
advance(d, 0.01, 1, 2)
print('zero', d[3] != d[3], d[10] != d[10])
# 4) negative dt: vector path normal (mag sign flips)
e = []
for _ in range(14):
    e.append(0.0)
e[6] = 39.47841760435743
e[7] = 4.841431442464721
e[13] = 8.34336671824458
e[8] = 4.124798564124305
advance(e, -0.01, 5, 2)
print('negdt', i9(e[7]), i9(e[10]))

# --- expect ---
# idx -1 -16842717 0
# kind 4840482202 -47463882
# zero True True
# negdt 4840317072 37147981
