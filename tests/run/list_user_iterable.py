# `list(obj)` 支持用户类可迭代对象（0.952，docs/reference/compatibility.md 0.490 缺口）。
#
# `for x in obj` 早就支持（走 __iter__），但 list()/sorted() 这些构造函数只认内建
# 容器。这里复用同一条迭代器构造：调 __iter__ 拿到生成器，逐元素收进新列表。
class Box:
    def __init__(self, n: int) -> None:
        self.n = n

    def __iter__(self):
        for i in range(self.n):
            yield i * i


b = Box(4)
print(list(b))
print(list(Box(1)))
print(list(Box(0)))
print(len(list(b)))

# --- expect ---
# [0, 1, 4, 9]
# [0]
# []
# 4
