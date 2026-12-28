# Narrow the read, not the slot: subsequent writes must still own boxes.
class Pair:
    a: float | None
    b: bool | None

    def __init__(self, a: float | None, b: bool | None) -> None:
        self.a = a
        self.b = b


def echo(x: float | None = None) -> float | None:
    return x


def probe(x: float | None, b: bool | None) -> None:
    print(x, x is None, x == None, x == 0.0, x != 0.0, bool(x), str(x), repr(x))
    print(b, b is None, b == None, b == False, b is False, bool(b), str(b), repr(b))
    if x is not None:
        print(x + 1.0, x * 2.0)
    if b is not None:
        print(not b, int(b))
    print(echo(x), echo())
    a = Pair(x, b)
    print(a.a, a.b, a.a is None, a.b is None)
    a.a = 0.0
    a.b = False
    print(a.a, a.b)
    a.a = None
    a.b = None
    print(a.a, a.b)


probe(None, None)
probe(0.0, False)
probe(-0.0, True)
probe(3.5, False)
probe(float("nan"), None)
xs: list[float | None] = [None, 0.0, 2.0]
bs: list[bool | None] = [False, None, True]
print(xs, bs)
xs[1] = 0.25
xs.append(None)
print(xs, xs[1], xs[0] is None, xs[1] is None)
d: dict[str, float | None] = {"a": None, "b": 0.0}
print(d["a"], d["b"])


def choose(x: float | None) -> float:
    return x if x is not None else -1.0


def repeat() -> None:
    v: float | None = None
    for i in range(1500):
        v = i * 0.5
        if i % 3 == 0:
            v = None
    print(choose(v), choose(None), choose(0.0))


repeat()

# --- expect ---
# None True True False True False None None
# None True True False False False None None
# None None
# None None True True
# 0.0 False
# None None
# 0.0 False False True False False 0.0 0.0
# False False False True True False False False
# 1.0 0.0
# True 0
# 0.0 None
# 0.0 False False False
# 0.0 False
# None None
# -0.0 False False True False False -0.0 -0.0
# True False False False False True True True
# 1.0 -0.0
# False 1
# -0.0 None
# -0.0 True False False
# 0.0 False
# None None
# 3.5 False False False True True 3.5 3.5
# False False False True True False False False
# 4.5 7.0
# True 0
# 3.5 None
# 3.5 False False False
# 0.0 False
# None None
# nan False False False True True nan nan
# None True True False False False None None
# nan nan
# nan None
# nan None False True
# 0.0 False
# None None
# [None, 0.0, 2.0] [False, None, True]
# [None, 0.25, 2.0, None] 0.25 True False
# None 0.0
# 749.5 -1.0 0.0
