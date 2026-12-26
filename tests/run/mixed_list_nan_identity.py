# 异构 list 字面量的成员/计数/索引判等：NaN 同一性快捷 + 数值比较（P0-3，
# historical design notes §4.3）。
#
# 历史形态：`nan = float('nan'); zs = [nan, 'x']` 被自举前端推成 list[float]，
# 成员/计数/索引走浮点值比较（NaN != NaN）→ False/0/ValueError。C++ 把异构
# 字面量推成 list[unknown]，同一 float 盒走对象同一性快捷，其余按数值比。
#
# 覆盖：NaN 同一性命中（in/count/index）、混合数值容器、int/float 跨类型比、
# NaN 自身 == 为 False、缺失元素仍抛 ValueError。输出与 CPython 3.14 逐字节一致。

nan = float('nan')
zs = [nan, 'x']
print(nan in zs, zs.count(nan), zs.index(nan))

xs = [1.0, 'x', 2.5, 2.5]
print(xs[2] == xs[3], xs.count(xs[2]), xs.index(xs[3]))
print(2.5 in xs, xs.count(2.5), 1 in xs)

ys = [1.0, 'x']
print(ys[0] == 1, 1 in ys, ys.count(1))
print(ys[0] == 1.0, 1.0 in ys, ys.count(1.0))

print(nan == nan)
try:
    zs.index('missing')
except ValueError:
    print('ValueError')

# --- expect ---
# True 1 0
# True 2 2
# True 2 True
# True True 1
# True True 1
# False
# ValueError
