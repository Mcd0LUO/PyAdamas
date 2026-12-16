import asyncio

def make(n: int):
    async def fn(xs: list[int] = []) -> int:
        xs.append(n)
        return len(xs)
    return fn

a = make(3)
b = make(4)
print(asyncio.run(a()), asyncio.run(a()), asyncio.run(b()))


def generators(n: int):
    def counter(items: list[int] = []):
        items.append(n)
        yield len(items)
    return counter

left = generators(2)
right = generators(3)
print(next(left()), next(left()), next(right()))


def closing(n: int):
    def gen(x: int = n):
        try:
            yield x
        finally:
            print("close", x)
    return gen

f = closing(4)
g = f()
del f
print(next(g))
g.close()

# --- expect ---
# 1 2 1
# 1 2 1
# 4
# close 4
