# dict(other_dict) 拷贝（0.952 修 P0）：元素类型必须沿用实参。
# 原来类型推断退成 dict[unknown, unknown]，print 把值当机器字打印。
d1 = {1: "a"}
x1 = dict(d1)
print(x1)
print(list(x1.items()))

d2 = {"a": 1}
x2 = dict(d2)
print(x2)
print(x2["a"])
print(len(x2))

# 拷贝独立：改副本不影响原字典
x2["b"] = 2
print(d2)
print(x2)

# --- expect ---
# {1: 'a'}
# [(1, 'a')]
# {'a': 1}
# 1
# 1
# {'a': 1}
# {'a': 1, 'b': 2}
