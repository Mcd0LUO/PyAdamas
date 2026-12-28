# A nested sort must not replace the active comparator or its key table.
from __future__ import annotations


class Item:
    def __init__(self, value: int) -> None:
        self.value = value

    def __lt__(self, other: Item) -> bool:
        if self.value > 2:
            row = [Item(2), Item(1)]
            row.sort()
            if row[0].value != 1:
                raise ValueError("inner order")
            keys = sorted([1, 2, 3], key=lambda v: -v)
            if keys != [3, 2, 1]:
                raise ValueError("inner keys")
        if self.value == 77:
            raise ValueError("stop")
        return self.value < other.value


def key(item: Item) -> Item:
    return item


def show(items: list[Item]) -> None:
    print([item.value for item in items])


values = [Item(6), Item(4), Item(5), Item(3)]
values.sort()
show(values)
show(sorted(values, key=key, reverse=True))
values.sort(key=key, reverse=True)
show(values)
bad = [Item(5), Item(77), Item(3)]
try:
    bad.sort(key=key)
except ValueError:
    print("raised")
show(bad)
show(sorted(values, key=key))

# Force more than one run; the second run raises after earlier comparisons.
large: list[Item] = []
for i in range(128):
    large.append(Item(100 + i if i < 64 else i - 50))
try:
    large.sort()
except ValueError:
    print("late failure", len(large), sum([item.value for item in large]))
large.pop()
large.sort(key=key)
print(large[0].value, large[62].value, large[-1].value)
ids = list(range(150))
ids.sort(key=lambda index: index % 3, reverse=True)
print(ids[0], ids[49], ids[50], ids[99], ids[100], ids[-1])


class ByParity:
    def __init__(self, v: int) -> None:
        self.v = v
    def __lt__(self, other: ByParity) -> bool:
        return self.v % 2 < other.v % 2


a = [ByParity(4), ByParity(2), ByParity(1), ByParity(3)]
print([x.v for x in sorted(a, reverse=True)])
a.sort(reverse=True)
print([x.v for x in a])

# --- expect ---
# [3, 4, 5, 6]
# [6, 5, 4, 3]
# [6, 5, 4, 3]
# raised
# [5, 77, 3]
# [3, 4, 5, 6]
# late failure 128 11328
# 14 76 163
# 2 149 1 148 0 147
# [1, 3, 4, 2]
# [1, 3, 4, 2]
