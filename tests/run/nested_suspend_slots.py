# Values alive across multiple suspension points must live in slots: both await chains and generators require store before
# suspension and load after resuming. Before 0.163 liveness treated the resume block of a suspension as having no successor,
# so reads after the second suspension point saw garbage from the previous round (use-after-free or segfault).
import asyncio


async def add(a: int, b: int) -> int:
    return a + b


async def main() -> None:
    r = await add(await add(1, 2), await add(3, 4))
    print("nested", r)
    total = 0
    i = 0
    while i < 3:
        total = total + await add(i, 10)
        i += 1
    print("loop", total)


def gen(n: int) -> int:
    acc = n
    for i in range(3):
        got = yield acc + i
        acc = acc + got
    return acc


def drive() -> None:
    g = gen(100)
    print("g1", next(g))
    print("g2", g.send(1))
    print("g3", g.send(2))
    try:
        g.send(3)
    except StopIteration:
        print("stop")


asyncio.run(main())
drive()

# --- expect ---
# nested 10
# loop 33
# g1 100
# g2 102
# g3 105
# stop
