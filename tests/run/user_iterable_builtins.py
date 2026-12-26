# 用户类可迭代对象接进各内置构造函数（0.952，docs/reference/compatibility.md 0.490 缺口）。
#
# `for x in obj` 早就支持（走 __iter__），但 list/tuple/set/sorted/sum/min/max 这些
# 构造函数只认内建容器。现在统一先调 `user_iter_to_list` 物化成 list 再走原路径。
class Box:
    def __init__(self, n: int) -> None:
        self.n = n

    def __iter__(self):
        for i in range(self.n):
            yield i * i


b = Box(4)
print(list(b))
print(tuple(b))
print(sorted(b))
print(sorted(b, reverse=True))
print(sum(b))
print(min(b), max(b))
print(set(b) == {0, 1, 4, 9})

# 空迭代器
e = Box(0)
print(list(e), tuple(e), sorted(e), sum(e))

# 字符串元素 + key
class Words:
    def __iter__(self):
        yield 'bb'
        yield 'a'


print(sorted(Words(), key=len))

# --- expect ---
# [0, 1, 4, 9]
# (0, 1, 4, 9)
# [0, 1, 4, 9]
# [9, 4, 1, 0]
# 14
# 0 9
# True
# [] () [] 0
# ['a', 'bb']
