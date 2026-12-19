# `dict(other_dict)` 拷贝构造（0.952）。
#
# 原来报 `dict() cannot iterate over 'dict[...]'` —— 而 `dict(d)` 是 CPython 里
# 拷贝字典的标准写法。结果是**浅拷贝**（与 CPython 一致）。
d = {'a': 1}
e = dict(d)
e['b'] = 2
print(sorted(d.items()), sorted(e.items()))

print(dict({}))

# 拷贝后改副本不影响原字典
src = {'k': 'v'}
dst = dict(src)
dst['k'] = 'changed'
print(src['k'], dst['k'])

# --- expect ---
# [('a', 1)] [('a', 1), ('b', 2)]
# {}
# v changed
