# AVX-512F 8-lane float-only map: element-wise loop out[i] = xs[i] * a + b.
# Reduction loops remain 2-lane order-preserving; this checks map semantics and instantiation (output compared with -O0).
N = 50000

xs: list[float] = []
ys: list[float] = []
for i in range(N):
    xs.append(float(i - N // 2) * 0.5)
    ys.append(0.0)


def mix(xs: list[float], ys: list[float], n: int) -> None:
    for i in range(n):
        ys[i] = xs[i] * 1.5 + 2.0


for _ in range(5):
    mix(xs, ys, N)

s = 0.0
for i in range(N):
    s += ys[i]
print(int(s))

# --- expect ---
# 81250
