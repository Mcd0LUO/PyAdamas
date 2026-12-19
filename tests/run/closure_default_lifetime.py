class Item:
    def __init__(self, n: int):
        self.n = n
    def __del__(self):
        print("drop", self.n)

def make(n: int):
    def f(x: Item = Item(n)) -> int:
        return x.n
    return f

def run() -> None:
    a = make(4)
    b = a
    del a
    print(b())
    del b
    print("end")

run()


def fail() -> int:
    print("init")
    raise ValueError("stop")

def unwind() -> None:
    try:
        def f(xs: list[int] = [], n: int = fail()) -> int:
            return n
        print(f())
    except ValueError:
        print("caught")

unwind()


def fresh():
    def f(x: int) -> int:
        return x + 1
    return f

a = fresh()
b = fresh()
print(a is b, a(2), b(3))

# --- expect ---
# 4
# drop 4
# end
# init
# caught
# False 3 4
