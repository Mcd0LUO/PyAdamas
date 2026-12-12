# 混合数值容器的成员/计数/索引判等（R63 审计 149 boxed/mix 回归）。
#
# unknown 元素的容器不带逐字 tag：float 是 CPYFLOAT 盒，同一字面量的两次
# 装箱可能因缓存槽冲突拿到不同地址。成员/计数/索引必须按数值比（int 精确，
# int/float 混比按 double 提升，与 pa_any_cmp 同口径），不能按盒地址比；
# 同一对象（含同一 float 盒，例如 NaN）仍走快捷路径。
#
# 对拍：python3 tests/run/list_mixed_numeric_eq.py 逐字节一致。

xs = [1.0, "x", 2.5, 2.5]
print(xs[2] == xs[3], xs.count(xs[2]), xs.index(xs[3]))
print(2.5 in xs, xs.count(2.5), 1 in xs)

ys = [1.0, "x"]
print(ys[0] == 1, 1 in ys, ys.count(1))
print(ys[0] == 1.0, 1.0 in ys, ys.count(1.0))

# 同一浮点盒（NaN != NaN）仍按对象同一性命中。
nan = float("nan")
zs = [nan, "x"]
print(nan in zs, zs.count(nan), zs.index(nan))

# --- expect ---
# True 2 2
# True 2 True
# True True 1
# True True 1
# True 1 0
