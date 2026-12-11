# R52 cover1 canonical：类 __iter__ 返回内建容器（list）的 for 续接路径。
items: list[int] = [3, 4, 10]


class Bag:
    def __iter__(self) -> list[int]:
        return iter(items)


b = Bag()
n = 0
for x in b:
    n += x
print(n)

