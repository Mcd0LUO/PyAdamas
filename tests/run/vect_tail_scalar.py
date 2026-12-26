# Vectorized odd-tail (PYADAMAS_VECT_TAIL_SCALAR) semantics pin: 2-lane loops cannot cover the
# remaining 1 odd element, which goes through a single-lane scalar body; float results must match -O0 bit for bit.
# Covered shapes (all output via float.hex(), comparable with CPython):
#   1) nbody j loop shape: float map + sqrt + odd trip + coef=0 repeated-address accumulation;
#   2) position-update shape: coef=7 strided map, trip=5 (2 vector rounds + 1 odd tail);
#   3) contiguous index (coef=1) odd-trip map;
#   4) trip==1 loop (entry tf_odd dispatch) with sqrt;
#   5) coef==0 repeated-address accumulation store (AccStore role) odd trip.
import math


def main() -> None:
    b = [0.0] * 40
    for i in range(35):
        b[i] = float(i) * 0.5 - 3.0
    for _ in range(3):
        for i in range(5):
            for j in range(i + 1, 5):
                dx = b[i * 7] - b[j * 7]
                dy = b[i * 7 + 1] - b[j * 7 + 1]
                dz = b[i * 7 + 2] - b[j * 7 + 2]
                d2 = dx * dx + dy * dy + dz * dz
                mag = 0.01 / (d2 * math.sqrt(d2))
                b[i * 7 + 3] -= dx * b[j * 7 + 6] * mag
                b[i * 7 + 4] -= dy * b[j * 7 + 6] * mag
                b[i * 7 + 5] -= dz * b[j * 7 + 6] * mag
                b[j * 7 + 3] += dx * b[i * 7 + 6] * mag
                b[j * 7 + 4] += dy * b[i * 7 + 6] * mag
                b[j * 7 + 5] += dz * b[i * 7 + 6] * mag
        for i in range(5):
            b[i * 7] += 0.01 * b[i * 7 + 3]
            b[i * 7 + 1] += 0.01 * b[i * 7 + 4]
            b[i * 7 + 2] += 0.01 * b[i * 7 + 5]
    for i in range(40):
        print(b[i].hex(), end=" ")
    print()

    a = [0.0] * 64
    for i in range(64):
        a[i] = float(i) * 0.25
    for r in range(4):
        for k in range(1 + r, 20):
            a[k] = a[k] * 1.5 + a[k - 1] * 0.5
    for i in range(64):
        print(a[i].hex(), end=" ")
    print()

    for _ in range(3):
        for j in range(6, 7):
            a[j] = math.sqrt(a[j] * a[j] + 1.0)
    print(a[6].hex())

    acc = [0.0] * 16
    for r in range(4):
        for j in range(r, 5):
            acc[0] += a[j] * 0.5
            acc[1] -= a[j] * 0.25
    print(acc[0].hex(), acc[1].hex())


main()

# --- expect ---
# -0x1.85c0564fcdb38p+1 -0x1.43d4d13115619p+1 -0x1.01e94c125d0fbp+1 -0x1.7f232c5bcfca0p+0 -0x1.fe4658b79f942p-1 -0x1.fc8cb16f3f286p-2 0x0.0p+0 0x1.1ec5f4179043fp-1 0x1.133a044938c5dp+0 0x1.97110e86a969cp+0 0x1.00a94d1c5c341p+1 0x1.40a94d1c5c341p+1 0x1.80a94d1c5c341p+1 0x1.c000000000000p+1 0x1.0a90f5e0a950ap+2 0x1.2b86b87005799p+2 0x1.4c7c7aff61a29p+2 0x1.604f7f9dbae5bp+2 0x1.804f7f9dbae5bp+2 0x1.a04f7f9dbae5bp+2 0x1.c000000000000p+2 0x1.f1489d1645ed1p+2 0x1.091f2fd2d10b1p+3 0x1.199a111a7f1f8p+3 0x1.2017301715073p+3 0x1.3017301715073p+3 0x1.4017301715073p+3 0x1.5000000000000p+3 0x1.6bff0968b6cb7p+3 0x1.7c79eab064e00p+3 0x1.8cf4cbf812f46p+3 0x1.8fd027357bbdep+3 0x1.9fd027357bbdep+3 0x1.afd027357bbdep+3 0x1.c000000000000p+3 0x0.0p+0 0x0.0p+0 0x0.0p+0 0x0.0p+0 0x0.0p+0 
# 0x0.0p+0 0x1.8000000000000p-2 0x1.9800000000000p+0 0x1.6500000000000p+2 0x1.24f8000000000p+4 0x1.0650000000000p+5 0x1.86c0000000000p+5 0x1.08ae000000000p+6 0x1.51cc200000000p+6 0x1.9da0c00000000p+6 0x1.eb50500000000p+6 0x1.1d1d580000000p+7 0x1.44f8430000000p+7 0x1.6d13900000000p+7 0x1.9556e50000000p+7 0x1.bdb2be0000000p+7 0x1.e61d685000000p+7 0x1.0748769000000p+8 0x1.1b84d73c00000p+8 0x1.2fc2c0c400000p+8 0x1.4000000000000p+2 0x1.5000000000000p+2 0x1.6000000000000p+2 0x1.7000000000000p+2 0x1.8000000000000p+2 0x1.9000000000000p+2 0x1.a000000000000p+2 0x1.b000000000000p+2 0x1.c000000000000p+2 0x1.d000000000000p+2 0x1.e000000000000p+2 0x1.f000000000000p+2 0x1.0000000000000p+3 0x1.0800000000000p+3 0x1.1000000000000p+3 0x1.1800000000000p+3 0x1.2000000000000p+3 0x1.2800000000000p+3 0x1.3000000000000p+3 0x1.3800000000000p+3 0x1.4000000000000p+3 0x1.4800000000000p+3 0x1.5000000000000p+3 0x1.5800000000000p+3 0x1.6000000000000p+3 0x1.6800000000000p+3 0x1.7000000000000p+3 0x1.7800000000000p+3 0x1.8000000000000p+3 0x1.8800000000000p+3 0x1.9000000000000p+3 0x1.9800000000000p+3 0x1.a000000000000p+3 0x1.a800000000000p+3 0x1.b000000000000p+3 0x1.b800000000000p+3 0x1.c000000000000p+3 0x1.c800000000000p+3 0x1.d000000000000p+3 0x1.d800000000000p+3 0x1.e000000000000p+3 0x1.e800000000000p+3 0x1.f000000000000p+3 0x1.f800000000000p+3 
# 0x1.86fedfeaa24fep+5
# 0x1.9458000000000p+5 -0x1.9458000000000p+4
