class Item:
    def __init__(self, value: int):
        self.value = value

    def __del__(self):
        print("drop", self.value)

    def plus(self, x: int = 0) -> int:
        return self.value + x


def change(xs: list[Item]) -> int:
    xs[0] = Item(8)
    print("changed")
    return 1


def pick(x: Item, other: int) -> int:
    return x.value + other


def consume(x: Item, owner: list[Item]) -> int:
    owner.clear()
    print("callee")
    return x.value


class Box:
    def __init__(self, x: Item):
        self.x = x


def replace(box: Box) -> Box:
    box.x = Item(9)
    return box


def run() -> None:
    xs = [Item(1), Item(2)]
    xs[change(xs)] = xs[0]
    print(xs[0].value, xs[1].value)
    xs.clear()
    ys = [Item(3)]
    print(pick(ys[0], change(ys)))
    print(pick(x=ys[0], other=change(ys)))
    print(ys[0].plus(x=change(ys)))
    print(consume(ys[0], ys))
    b = Box(Item(4))
    replace(b).x = b.x
    print(b.x.value)


run()


def fail(xs: list[Item]) -> int:
    xs.clear()
    raise ValueError("stop")

def check_arg(a: Item, n: int) -> int:
    return a.value + n

def unwind() -> None:
    xs = [Item(2)]
    try:
        print(check_arg(xs[0], fail(xs)))
    except ValueError:
        print("caught")

unwind()

# --- expect ---
# changed
# drop 2
# 8 1
# drop 1
# drop 8
# changed
# drop 3
# 4
# changed
# drop 8
# 9
# changed
# drop 8
# 9
# callee
# drop 8
# 8
# drop 9
# 4
# drop 4
# drop 2
# caught
