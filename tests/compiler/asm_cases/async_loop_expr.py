# while/for-range and await inside a coroutine loop (frame watermark via gen_mark).
import asyncio


async def add(a: int, b: int) -> int:
    return a + b


async def main() -> None:
    i = 0
    while i < 3:
        i += 1
    print(i)
    total = 0
    for k in range(4):
        total += k
    print(total)
    j = 0
    while j < 2:
        j = j + await add(1, 0)
    print(j)
    s = 0
    for k2 in range(3):
        s = s + await add(k2, 10)
    print(s)


asyncio.run(main())
