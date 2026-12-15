def f(a: int, b: int, c: int = 30) -> None:
    print(a, b, c)

x = [1]
y = [2]
f(*x, *y)
f(*x, 2)
f(1, *y, 3)
f(*x, *y, c=4)
f(*x, **{"b": 8})


def mutate(xs: list[str]) -> list[str]:
    xs.clear()
    return ["last"]

def show(a: str, b: str) -> None:
    print(a, b)

xs = ["first" + str(1)]
show(*xs, *mutate(xs))


def gather(a: int, *rest: int, b: int = 4, **kw: int) -> None:
    print(a, rest, b, kw)

gather(1, 2, 3, b=5, k=9)
gather(2)
nums = [1, 2, 3]
d = {"b": 5, "k": 9}
gather(*nums, **d)

# --- expect ---
# 1 2 30
# 1 2 30
# 1 2 3
# 1 2 4
# 1 8 30
# first1 last
# 1 (2, 3) 5 {'k': 9}
# 2 () 4 {}
# 1 (2, 3) 5 {'k': 9}
