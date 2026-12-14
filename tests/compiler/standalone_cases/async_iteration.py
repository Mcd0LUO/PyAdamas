import asyncio


async def ticks(n: int):
    for i in range(n):
        await asyncio.sleep(0)
        yield i


async def labels():
    yield "pea"
    await asyncio.sleep(0)
    yield "plum"


async def main() -> None:
    i = 37
    for turn in range(3):
        words = [s + "!" async for s in labels()]
        pairs = [i * 10 + j async for i in ticks(4) if i % 2 == 1 for j in [0, 1]]
        counts = {s: len(s) async for s in labels()}
        print(i, words[1], pairs[2], counts["pea"])
    none = [v async for v in ticks(0)]
    print(len(none))


asyncio.run(main())

# --- expect ---
# 37 plum! 30 3
# 37 plum! 30 3
# 37 plum! 30 3
# 0
