# R57 T-COV：内建 dict()/dict(d) —— 空 dict 构造（pa_dict_new 同 dict 字面量口径）
# 与 dict(other) 浅拷贝（pa_dict_copy，结果类型沿用实参）。
d = {"a": 1, "b": 2}
e = dict(d)
e["c"] = 3
print(len(d), len(e))
print(e["a"], e["b"])
empty: dict[str, int] = dict()
print(len(empty))
print(dict())
print(e)
