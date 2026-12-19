class Watch:
    def __init__(self, n: int):
        self.n = n
    def __del__(self):
        if self.n == 1:
            print("observed", table[0].n)
            table[0] = Watch(3)

table: dict[int, Watch] = {}
table[0] = Watch(1)
table[0] = Watch(2)
print("after", table[0].n)
table.clear()


class Item:
    def __init__(self, value: int):
        self.value = value

    def __del__(self):
        print("drop", self.value)


def key(d: dict[str, Item]) -> str:
    d["a"] = Item(8)
    print("changed")
    return "b"


def run() -> None:
    d = {"a": Item(1)}
    d[key(d)] = d["a"]
    print(d["a"].value, d["b"].value)
    d.clear()
    other = {1: Item(5)}
    v = other.pop(1, Item(6))
    print(v.value)
    del v
    print("after")


run()


def pick(flag: bool) -> Item:
    d = {1: Item(1)}
    x = d.setdefault(1, Item(2))
    if flag:
        return x
    return d[1]

print(pick(True).value)
print(pick(False).value)


def same_type(flag: int) -> int:
    d = {1: 3}
    v = d.setdefault(1, 4)
    return v + flag

print(same_type(10))

# --- expect ---
# observed 2
# after 3
# changed
# 8 1
# drop 8
# drop 1
# drop 6
# 5
# drop 5
# after
# drop 2
# drop 1
# 1
# drop 2
# drop 1
# 1
# 13
