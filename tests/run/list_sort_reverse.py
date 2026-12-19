# `list.sort(reverse=)`（0.952）。
#
# 原来报 `list.sort() key=/reverse= are not supported yet`（`sort()` 本身可用）。
# 实现：`reverse=` 只接受字面量 True/False（与 `sorted` 同口径），排完整体反转；
# `key=` 仍明确报不支持（复用 `sorted` 的键排序机制，留待后续）。
xs = [3, 1, 2]
xs.sort(reverse=True)
print(xs)

ys = [5, 2, 9]
ys.sort(reverse=False)
print(ys)

zs = [1]
zs.sort(reverse=True)
print(zs)

empty = []
empty.sort(reverse=True)
print(empty)

ws = ['b', 'a', 'c']
ws.sort(reverse=True)
print(ws)

# --- expect ---
# [3, 2, 1]
# [2, 5, 9]
# [1]
# []
# ['c', 'b', 'a']
