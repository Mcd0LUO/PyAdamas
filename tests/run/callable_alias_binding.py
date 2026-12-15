def inc(x: int = 1) -> int:
    return x + 1

def dec(x: int = 5) -> int:
    return x - 1

def run(flag: bool) -> None:
    f = inc
    if flag:
        f = dec
    print(f())

run(False)
run(True)


def a(n: int = 1) -> int:
    return n

def b(n: int = 3) -> int:
    return n + 2

saved = a
a = b
print(a(), saved())


class Box:
    def __init__(self, n: int):
        self.n = n
    def add(self, n: int) -> int:
        return self.n + n

def bound() -> None:
    box = Box(1)
    fn = box.add
    box = Box(4)
    print(fn(2), box.add(2))

bound()

# --- expect ---
# 2
# 4
# 5 1
# 3 6
