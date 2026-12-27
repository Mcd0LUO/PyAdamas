# pyadamas: simd
# SIMD nbody vectorization regression (0.334, PYADAMAS_SIMD): pairwise force loop (component axis [x,y]+z,
# order-preserving d2 horizontal sum + sqrtsd/divsd) + position update stride-7 map. 5 bodies 25 steps pin the output,
# 3-body/2-body small trip-count variants; bit-identical -> compared with CPython.
import math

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

def energy(b: list[float], nb: int) -> float:
    e = 0.0
    for i in range(nb):
        e += 0.5 * b[i * 7 + 6] * (b[i * 7 + 3] * b[i * 7 + 3] +
                                   b[i * 7 + 4] * b[i * 7 + 4] +
                                   b[i * 7 + 5] * b[i * 7 + 5])
        for j in range(i + 1, nb):
            dx = b[i * 7] - b[j * 7]
            dy = b[i * 7 + 1] - b[j * 7 + 1]
            dz = b[i * 7 + 2] - b[j * 7 + 2]
            d = math.sqrt(dx * dx + dy * dy + dz * dz)
            e -= b[i * 7 + 6] * b[j * 7 + 6] / d
    return e

b = []
for _ in range(35):
    b.append(0.0)
b[6] = 39.47841760435743
b[7] = 4.841431442464721
b[8] = -1.1603200440274284
b[9] = -0.10362204447112311
b[10] = 0.606326392995832
b[11] = 0.019301642645413026
b[12] = 0.0379118670433766
b[13] = 8.34336671824458
b[14] = 4.124798564124305
b[15] = -0.4035234171143214
b[16] = 0.010518566837692432
b[17] = 0.2046927615536005
b[18] = 0.0031132583343902
b[19] = 12.894369562139131
b[20] = -15.111151401698631
b[21] = -0.22330757889265574
b[22] = 0.015611249589010908
b[23] = 0.044136246667619354
b[24] = 0.002122611299774
b[25] = 15.379697114850917
b[26] = -25.919314609987964
b[27] = 0.17925877295037118
b[28] = 0.010300551650376
b[29] = 0.15024187765192692
b[30] = 0.002058885949389
b[31] = 19.9214925362507
b[32] = -20.0893886122242
b[33] = -0.052887120235923
b[34] = 0.015200054700887
advance(b, 0.01, 25, 5)
print(int(energy(b, 5) * 1000000.0))
s = 0.0
for k in range(35):
    s += b[k] * (k + 1)
print(int(s * 1000000.0))
# 3 bodies (j loop trips 2/1) and 2 bodies (trip 1): small trip-count vector path
c = []
for _ in range(21):
    c.append(0.0)
c[6] = 39.47841760435743
c[7] = 4.841431442464721
c[13] = 8.34336671824458
c[14] = 4.124798564124305
c[19] = 12.894369562139131
c[20] = -15.111151401698631
advance(c, 0.01, 10, 3)
print(int(energy(c, 3) * 1000000.0))
d = []
for _ in range(14):
    d.append(0.0)
d[6] = 39.47841760435743
d[7] = 4.841431442464721
d[13] = 8.34336671824458
d[8] = 4.124798564124305
advance(d, 0.01, 10, 2)
print(int(energy(d, 2) * 1000000.0))
# 1 body: j loop zero trips, position update still runs
e = []
for _ in range(7):
    e.append(0.0)
e[6] = 39.47841760435743
e[3] = 0.5
advance(e, 0.01, 10, 1)
print(int(e[0] * 1000000.0), int(energy(e, 1) * 1000000.0))

# --- expect ---
# -986795500
# -386319581
# -1008027106
# -51792145
# 49999 4934802
