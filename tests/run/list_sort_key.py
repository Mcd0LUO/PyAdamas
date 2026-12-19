# list.sort(key=...) / reverse=（0.952）：键表复用 sorted 的实现，原地重排。
xs = [3, 1, 2]
xs.sort(key=lambda v: -v)
print(xs)

ys = ["bbb", "a", "cc"]
ys.sort(key=len)
print(ys)

zs = [(2, "b"), (1, "a")]
zs.sort(key=lambda p: p[0], reverse=True)
print(zs)

# 无 key 的旧路径回归
ws = [3, 1, 2]
ws.sort()
print(ws)
ws.sort(reverse=True)
print(ws)

# 别名可见（原地语义）
a = [2, 1]
b = a
a.sort(key=lambda v: -v)
print(b)

# --- expect ---
# [3, 2, 1]
# ['a', 'cc', 'bbb']
# [(2, 'b'), (1, 'a')]
# [1, 2, 3]
# [3, 2, 1]
# [2, 1]
