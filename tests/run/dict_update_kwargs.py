# `dict.update(**kwargs)`（0.952）。
#
# 原来报 `dict.update() does not take keyword arguments`（只收一个位置参数）。
# 现在支持 0/1 个位置参数 + 任意关键字，两者可混用（CPython 口径）。
d = {'a': 1}
d.update(b=2, c=3)
print(sorted(d.items()))

# 位置参数 + 关键字混用
d.update({'e': 5}, f=6)
print(sorted(d.items()))

# 只给位置参数（原有行为）
d.update({'g': 7})
print(sorted(d.items()))

# 空调用
d.update()
print(sorted(d.items()))

# 堆值（覆盖引用计数路径）
s = {}
s.update(k='v1', j='v2')
print(sorted(s.items()))
s.update(k='v3')
print(sorted(s.items()))

# --- expect ---
# [('a', 1), ('b', 2), ('c', 3)]
# [('a', 1), ('b', 2), ('c', 3), ('e', 5), ('f', 6)]
# [('a', 1), ('b', 2), ('c', 3), ('e', 5), ('f', 6), ('g', 7)]
# [('a', 1), ('b', 2), ('c', 3), ('e', 5), ('f', 6), ('g', 7)]
# [('j', 'v2'), ('k', 'v1')]
# [('j', 'v2'), ('k', 'v3')]
