import asyncio


async def agen(n: int):
    i = 0
    while i < n:
        yield i + 1
        i = i + 1


async def collect() -> None:
    out = []
    async for v in agen(3):
        out.append(v)
    print(out[0], out[1], out[2], len(out))
    g = agen(2)
    a = await g.__anext__()
    b = await g.asend(None)
    print(a, b)
    try:
        await g.__anext__()
    except StopAsyncIteration:
        print("done")
    g2 = agen(5)
    print(await g2.__anext__())
    await g2.aclose()
    print("closed")


asyncio.run(collect())
