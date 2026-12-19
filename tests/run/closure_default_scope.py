def make(x: int):
    def inner():
        def read(n: int = x) -> int:
            return n
        return read
    return inner

a = make(4)
b = a()
print(b())


def mark(x: int) -> int:
    print("make", x)
    return x

def pair(n: int):
    def f(a: int = mark(n), *, b: int = mark(n + 1)) -> int:
        return a + b
    return f

first = pair(4)
second = pair(8)
print(first(), second(), first(b=5))


def scaled(n: float):
    def f(factor: float = n) -> float:
        return factor * 2.0
    return f

fn = scaled(1.25)
print(fn(), fn(3.5))

# --- expect ---
# 4
# make 4
# make 5
# make 8
# make 9
# 9 17 9
# 2.5 7.0
