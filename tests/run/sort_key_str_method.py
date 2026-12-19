# sorted/list.sort 的 key= 支持「类型名上的绑定方法」（0.952）：str.lower 等。
print(sorted(["b", "A", "c"], key=str.lower))
print(sorted(["  b", "a "], key=str.strip))
print(sorted(["b", "A"], key=str.upper))
print(sorted(["ab", "A"], key=str.capitalize))

xs = ["Bb", "aa"]
xs.sort(key=str.lower, reverse=True)
print(xs)

# 旧形态回归
print(sorted([3, 1, 2], key=abs))
print(sorted(["bbb", "a"], key=len))
ys = [3, 1, 2]
ys.sort(key=lambda v: -v)
print(ys)

# --- expect ---
# ['A', 'b', 'c']
# ['a ', '  b']
# ['A', 'b']
# ['A', 'ab']
# ['Bb', 'aa']
# [1, 2, 3]
# ['a', 'bbb']
# [3, 2, 1]
