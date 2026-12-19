# copy.copy / deepcopy 按实参静态类型特化返回类型（0.952）。
#
# 缺陷：`copy.copy` 的返回类型原来是 `Any`，于是
#     b = copy.copy([1, 2, 3])
#     b.append(4)
# → `TypeError: dynamic method call: receiver is not an instance`。
#
# 根因在运行期的动态方法分派：`pa_dyn_resolve_site`（runtime/rt_dyn.c）只认
# `PYADAMAS_RC_INSTANCE`（用户类实例），内建容器整条车道没实现 —— 而那条车道
# **今天做不健全**：tuple/list、set/dict、bytes/str 运行期共用同一个 RC kind，
# 分不清就会把 tuple 上的 append 静默变成可变操作（违反「不静默错值」）。
# 详见 docs/archive/next-round-plan.md §2.7。
#
# 但 copy 的语义本身就是「按类型分派」：list→`xs[:]`（元素类型不变）、
# dict→`d.copy()`、set→`set(s)`、其余原值返回。**实参静态类型已知**时运行期
# 必然走对应分支，所以返回类型等于实参类型是正确的。只特化值语义容器/标量；
# Class/Struct/Unknown 仍返回 Any（copy 对类实例是 `return x`，与 CPython 不同，
# 保持 Any 更诚实）。

import copy

# list：拷贝后改副本不影响原表
a = [1, 2, 3]
b = copy.copy(a)
b.append(4)
print('list:', b, a)

# dict
d = {'a': 1}
e = copy.copy(d)
e['b'] = 2
print('dict:', e, d)

# set
s = {1, 2}
t = copy.copy(s)
t.add(3)
print('set:', sorted(t), sorted(s))

# 不可变值语义
print('str:', copy.copy('ab').upper())
print('int:', copy.copy(5) + 1)

# deepcopy 递归复制
n = [[1], [2]]
m = copy.deepcopy(n)
m[0].append(9)
print('deep:', m, n)

# Any 实参保持原路径（返回 Any，不崩）
def via_any(x):
    return copy.copy(x)

print('any:', via_any([1]) == [1])

# --- expect ---
# list: [1, 2, 3, 4] [1, 2, 3]
# dict: {'a': 1, 'b': 2} {'a': 1}
# set: [1, 2, 3] [1, 2]
# str: AB
# int: 6
# deep: [[1, 9], [2]] [[1], [2]]
# any: True
