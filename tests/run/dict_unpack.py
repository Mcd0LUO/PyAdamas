# `{**a, **b}` 字典解包（0.952）。
#
# 原来报 `'**' dict unpacking is not supported by the code generator yet`。
#
# 修法三处：
# 1. 类型检查：解包项取**被解包字典**的 key/value 类型（原来把那个字典类型本身当成
#    值类型，得到 `dict[unknown, dict[str,int]]`，下游 `.items()` 推成 unknown、
#    `sorted()` 走动态路径把 list 当 dict 读 → 段错误，ASan 定位在 `pa_dict_keys`）；
# 2. 降级：空 keys 的项用 `DictUpdate`（`d1 | d2` 同一入口，右侧覆盖左侧）合并；
# 3. 降级：结果类型也从解包源借用。
a = {'x': 1, 'y': 2}
b = {'y': 3, 'z': 4}

print(sorted({**a, **b}.items()))
print(sorted({**b, **a}.items()))
print(sorted({**a}.items()))
print({**{}})

# 与显式键混用，顺序按源码
c = {'k': 9}
print(sorted({**a, 'w': 0, **c}.items()))

# 解包不改原字典
print(sorted(a.items()), sorted(b.items()))

d = {**a}
print(d['x'])

# --- expect ---
# [('x', 1), ('y', 3), ('z', 4)]
# [('x', 1), ('y', 2), ('z', 4)]
# [('x', 1), ('y', 2)]
# {}
# [('k', 9), ('w', 0), ('x', 1), ('y', 2)]
# [('x', 1), ('y', 2)] [('y', 3), ('z', 4)]
# 1
