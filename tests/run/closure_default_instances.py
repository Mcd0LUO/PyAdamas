def factory():
    def append(x: int, items: list[int] = []) -> list[int]:
        items.append(x)
        return items
    return append

a = factory()
b = factory()
print(a(1))
print(a(2))
print(b(3))
print(a is b)


def build(n: int):
    def add(v: int, xs: list[int] = []) -> list[int]:
        xs.append(v + n)
        return xs
    return add

left = build(1)
right = build(10)
print(left(2), right(3), left(4))
print(left(*[6]))


def run() -> None:
    for n in range(3):
        def read(k: int = n) -> int:
            return k
        print(read())

run()

# --- expect ---
# [1]
# [1, 2]
# [3]
# False
# [3, 5] [13] [3, 5]
# [3, 5, 7]
# 0
# 1
# 2
