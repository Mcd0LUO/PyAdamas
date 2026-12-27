# Coroutine/async generator parameter forms and call unpacking rules: defaults, keyword-only, *args, **kwargs,
# star/keyword unpacking, exception exit, leftover background tasks and repeated event-loop starts.
import asyncio


async def add(a: int, b: int = 10, *, c: int = 1) -> int:
    await asyncio.sleep(0)
    return a * 100 + b * 10 + c


async def pack(*args: int, **kw: int) -> int:
    await asyncio.sleep(0)
    return len(args) * 10 + len(kw)


async def agen(*args: int, tag: int = 0, **kw: int):
    await asyncio.sleep(0)
    yield tag * 100 + len(args) * 10 + len(kw)


async def two(a: int, b: int = 0) -> int:
    await asyncio.sleep(0)
    return a * 10 + b


async def worker(ready, *args: int, **kw: int) -> None:
    try:
        ready.set_result(len(args) + len(kw))
        await asyncio.sleep(60)
    finally:
        await asyncio.sleep(0)
        print("drained", len(args), len(kw))


async def root(fail: bool, *args: int, **kw: int) -> int:
    ready = asyncio.Future()
    task = asyncio.create_task(worker(ready, *args, **kw))
    await ready
    if fail:
        raise ValueError("root")
    return 10 + len(args) + len(kw)


async def main() -> int:
    print("add1", await add(1))
    print("add2", await add(1, 2, c=3))
    print("add3", await add(1, **{"b": 2, "c": 3}))
    xs: list[int] = [1, 2]
    print("add4", await add(*xs, c=4))
    print("pack", await pack(1, 2, 3, a=4, b=5))
    total = 0
    async for v in agen(1, 2, tag=7, x=9):
        total += v
    print("agen", total)
    return 5


def deco(fn):
    async def wrapper(*args: int, **kw: int) -> int:
        await asyncio.sleep(0)
        return await fn(*args, **kw)
    return wrapper


@deco
async def inc(a: int, b: int = 5) -> int:
    return a * 10 + b


print("run", asyncio.run(main()))
try:
    asyncio.run(two())
except TypeError:
    print("missing blocked")
d1: dict[str, int] = {"a": 2}
try:
    asyncio.run(two(1, **d1))
except TypeError:
    print("positional-dup blocked")
d2: dict[str, int] = {"a": 2}
try:
    asyncio.run(two(a=1, **d2))
except TypeError:
    print("keyword-dup blocked")
print("deco", asyncio.run(inc(1, b=2)))
print("root1", asyncio.run(root(False, 1, 2, x=3)))
try:
    asyncio.run(root(True, 1, x=2))
except ValueError:
    print("root-err")
print("root2", asyncio.run(root(False, 4)))


def gforms(a: int, *args: int, tag: int = 0, **kw: int):
    yield a * 100 + len(args) * 10 + tag + len(kw)


def gdefault(a: int, b: int = 5):
    yield a * 10 + b


print("gen", list(gforms(1, 2, 3, tag=4, x=5, y=6)))
gx: list[int] = [2, 3]
print("genx", list(gforms(1, *gx, tag=4, z=5)))
print("gend", list(gdefault(1)), list(gdefault(1, 2)))

# --- expect ---
# add1 201
# add2 123
# add3 123
# add4 124
# pack 32
# agen 721
# run 5
# missing blocked
# positional-dup blocked
# keyword-dup blocked
# deco 12
# drained 2 1
# root1 13
# drained 1 1
# root-err
# drained 1 0
# root2 11
# gen [126]
# genx [125]
# gend [15] [12]
