# class __iter__ returning a builtin container (list): for-loop continuation path.
items: list[int] = [3, 4, 10]


class Bag:
    def __iter__(self) -> list[int]:
        return iter(items)


b = Bag()
n = 0
for x in b:
    n += x
print(n)

