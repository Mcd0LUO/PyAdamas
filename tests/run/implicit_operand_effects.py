class Accessor:
    def __init__(self, xs: list[str]):
        self.xs = xs

    @property
    def right(self) -> str:
        self.xs[0] = "changed"
        return "!"

def check_property(n: int) -> None:
    xs = ["old" + str(n)]
    a = Accessor(xs)
    print(xs[0] + a.right)

check_property(42)


class Indexer:
    def __init__(self, xs: list[str]):
        self.xs = xs

    def __getitem__(self, i: int) -> str:
        self.xs[0] = "changed"
        return "!"

def check_index(n: int) -> None:
    xs = ["old" + str(n)]
    a = Indexer(xs)
    print(xs[0] + a[1])

check_index(42)


class Target:
    def __init__(self, targets: list[str]):
        self.targets = targets
    @property
    def target(self) -> int:
        self.targets[0] = "replaced"
        return 1

targets = ["first" + str(2), "second"]
side = Target(targets)
targets[side.target] = targets[0]
print(targets)


class Check:
    def __init__(self, texts: list[str]):
        self.texts = texts
    def __bool__(self) -> bool:
        self.texts[0] = "changed"
        return True

texts = ["old" + str(2)]
c = Check(texts)
print(texts[0] + ("!" if c else "?"))


class Value:
    def __init__(self, n: int):
        self.n = n
    def __eq__(self, other: int) -> bool:
        print("compare", other)
        return self.n == other
    def __bool__(self) -> bool:
        print("truth")
        return self.n != 0

v = Value(1)
if v and v == 1:
    print("ok")


class Total:
    def __init__(self, item: Value, delta: int):
        self.amount = item.n + delta

print(Total(v, 5).amount)

# --- expect ---
# old42!
# old42!
# ['replaced', 'first2']
# old2!
# truth
# compare 1
# ok
# 6
