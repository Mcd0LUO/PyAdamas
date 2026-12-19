# 向量化 predicate 归约：count += (v[i] == c) / (v[i] != c)
# 覆盖 R9 的 4-lane 整数 Eq/Ne 比较序列（SSE2 2-lane 与 AVX2 4-lane 两条路径
# 的语义必须与标量逐字节一致：bool 参与整数加法，0/1 与 C 语义同）。
# 数据含负数/大数/边界值，步长与长度混合（非 4 倍数 + 4 倍数 + 1）。

v: list[int] = []
n = 5003
i = 0
x = 12345
while i < n:
    x = (x * 1103515245 + 12345) % 2147483648
    v.append(x % 17 - 8)
    i = i + 1

targets = [-8, -3, 0, 1, 8, 16, -9, 7]
t = 0
while t < len(targets):
    c = targets[t]
    eq = 0
    ne = 0
    i = 0
    while i < n:
        eq = eq + (v[i] == c)
        ne = ne + (v[i] != c)
        i = i + 1
    print(c, eq, ne)
    t = t + 1

# 长度恰为 4 的倍数（无标量余数）
m = 4000
eq4 = 0
i = 0
while i < m:
    eq4 = eq4 + (v[i] == 0)
    i = i + 1
print('m', eq4)

# 长度 1（向量段不进入，全走标量）
z = 0
i = 0
while i < 1:
    z = z + (v[i] == -8)
    i = i + 1
print('one', z)

# --- expect ---
# -8 280 4723
# -3 307 4696
# 0 306 4697
# 1 287 4716
# 8 315 4688
# 16 0 5003
# -9 0 5003
# 7 284 4719
# m 244
# one 0
