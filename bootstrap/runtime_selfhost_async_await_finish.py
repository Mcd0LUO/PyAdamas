import asyncio


async def value(x: int) -> int:
    await asyncio.sleep(0)
    return x * 2


async def failer() -> int:
    await asyncio.sleep(0)
    raise ValueError("bad")


async def main() -> None:
    r = await asyncio.gather(value(1), value(2), value(3))
    print(r[0], r[1], r[2], len(r))
    r2 = await asyncio.gather(value(5))
    print(r2[0], len(r2))
    try:
        await asyncio.gather(value(1), failer())
    except ValueError as e:
        print("caught", str(e))


asyncio.run(main())
