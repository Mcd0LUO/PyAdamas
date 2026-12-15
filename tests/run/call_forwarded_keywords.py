def add(a: int, b: int = 1) -> int:
    return a + b

def forward(*xs: int, **kw: int) -> int:
    return add(*xs, **kw)

print(forward(3, b=4))
print(forward(1, 5))


class Pair:
    def __init__(self, a: int, b: int):
        self.a = a
        self.b = b
    def add(self, a: int, b: int) -> int:
        return self.a + self.b + a + b

coords = {"b": 2, "a": 3}
p = Pair(**coords)
xs = [4, 5]
print(p.add(*xs), p.add(**coords))


def show(a: str, **extra: str) -> None:
    words.clear()
    print(a, extra)

words = ["old" + str(3)]
d = {"name": "ok"}
show(*words, **d)


def show_more(a: str, b: str = "ok", **kw: str) -> None:
    print(a, b, kw)

d = {"a": "test" + str(5), "c": "more"}
show_more(**d)
print(d)

# --- expect ---
# 7
# 6
# 14 10
# old3 {'name': 'ok'}
# test5 ok {'c': 'more'}
# {'a': 'test5', 'c': 'more'}
