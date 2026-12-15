def deco(fn):
    def wrap(*args: int, **kwargs: int) -> int:
        print("wrap")
        return fn(*args, **kwargs)
    return wrap

@deco
def add(a: int, b: int = 2) -> int:
    return a + b

print(add(5), add(1,b=6))


def f(a: int, b: float, c: str) -> None:
    print(a, b, c)

xs = [2]
ys = [1.25]
f(*xs, *ys, "last")
f(**{"a": 4}, **{"b": 2.5}, **{"c": "end"})


def factory(n: int):
    def add(x: int = 2) -> int:
        return x + n
    return add

def run() -> None:
    a = factory(1)
    b = a
    a = factory(7)
    print(a(), b(), a(x=2))

run()

# --- expect ---
# wrap
# wrap
# 7 7
# 2 1.25 last
# 4 2.5 end
# 9 3 9
