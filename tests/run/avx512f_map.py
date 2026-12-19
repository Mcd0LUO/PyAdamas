# AVX-512F 8-lane 纯浮点 map（0.748）：out[i] = xs[i] * a + b 的元素级映射循环。
# 归约循环仍是 2-lane 保序；这里只验证 map 的语义与实例化（输出与 -O0 对拍）。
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
