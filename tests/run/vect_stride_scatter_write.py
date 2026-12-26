# Scatter write (stride write, coef>1): write address of `out[j*2] = e` strides 2 elements, x86 has no
# packed scatter -> two movsd per lane (low lane direct store, high lane extracted via movhlps then stored).
# Compute and loads are still vectorized, only stores degrade to 2 scalars.
#
# Coverage: coef=2/3, n=0/1/2/3/5, float elements, mixed with map/reduction,
# and out-of-bounds IndexError (guard fails -> scalar tail, exception timing unchanged).


def stride2(out: list[float], a: list[float], n: int) -> None:
    for j in range(n):
        out[j * 2] = a[j] + 1.0


def stride3(out: list[float], a: list[float], n: int) -> None:
    for j in range(n):
        out[j * 3] = a[j] * 2.0 - 0.5


def stride_mix(out: list[float], a: list[float], s: list[float], n: int) -> None:
    for j in range(n):
        out[j * 2] = a[j] + 1.0
        s[0] += a[j]


def run(n: int) -> None:
    a = []
    for j in range(8):
        a.append(float(j) - 3.0)
    o2 = [0.0] * 20
    stride2(o2, a, n)
    print("s2", n, o2[0], o2[1], o2[2], o2[8], o2[9])
    o3 = [0.0] * 30
    stride3(o3, a, n)
    print("s3", n, o3[0], o3[3], o3[6], o3[12], o3[13])
    o4 = [0.0] * 20
    sm = [0.0]
    stride_mix(o4, a, sm, n)
    print("sx", n, sm[0], o4[0], o4[2], o4[8])


for n in (0, 1, 2, 3, 5, 8):
    run(n)

# Out of bounds: out has only 4 elements, j*2 goes out of bounds at j=2 -> IndexError
try:
    o = [0.0] * 4
    stride2(o, [1.0, 2.0, 3.0], 3)
    print("no raise")
except IndexError:
    print("IndexError")

# --- expect ---
# s2 0 0.0 0.0 0.0 0.0 0.0
# s3 0 0.0 0.0 0.0 0.0 0.0
# sx 0 0.0 0.0 0.0 0.0
# s2 1 -2.0 0.0 0.0 0.0 0.0
# s3 1 -6.5 0.0 0.0 0.0 0.0
# sx 1 -3.0 -2.0 0.0 0.0
# s2 2 -2.0 0.0 -1.0 0.0 0.0
# s3 2 -6.5 -4.5 0.0 0.0 0.0
# sx 2 -5.0 -2.0 -1.0 0.0
# s2 3 -2.0 0.0 -1.0 0.0 0.0
# s3 3 -6.5 -4.5 -2.5 0.0 0.0
# sx 3 -6.0 -2.0 -1.0 0.0
# s2 5 -2.0 0.0 -1.0 2.0 0.0
# s3 5 -6.5 -4.5 -2.5 1.5 0.0
# sx 5 -5.0 -2.0 -1.0 2.0
# s2 8 -2.0 0.0 -1.0 2.0 0.0
# s3 8 -6.5 -4.5 -2.5 1.5 0.0
# sx 8 4.0 -2.0 -1.0 2.0
# IndexError
