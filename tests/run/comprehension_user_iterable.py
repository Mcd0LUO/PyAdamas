# 推导式迭代用户类可迭代对象（0.952）。
#
# 与内置构造函数（list/sorted/sum/...）走同一个 helper：`__iter__` 返回生成器时
# 先物化成 list 再按普通 list 迭代。原来报 `cannot iterate over 'Box' in a`
# `comprehension`。
class Box:
    def __init__(self, n: int) -> None:
        self.n = n

    def __iter__(self):
        for i in range(self.n):
            yield i * i


b = Box(4)
print([x for x in b])
print([x * 2 for x in b if x > 1])
print({x for x in b})
print(sorted([x + 1 for x in b]))
print([y for x in [1, 2] for y in b])
print([x for x in Box(0)])

# --- expect ---
# [0, 1, 4, 9]
# [8, 18]
# {0, 1, 4, 9}
# [1, 2, 5, 10]
# [0, 1, 4, 9, 0, 1, 4, 9]
# []
