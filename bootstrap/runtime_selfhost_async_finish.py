import asyncio


async def value(x: int) -> int:
    await asyncio.sleep(0)
    return x + 1


async def failer() -> int:
    await asyncio.sleep(0)
    raise ValueError("boom")


async def sleeper() -> int:
    try:
        await asyncio.sleep(10)
        return 1
    except asyncio.CancelledError:
        print("cancelled")
        return 0


async def cancel_main() -> int:
    t = asyncio.create_task(sleeper())
    await asyncio.sleep(0)
    t.cancel()
    v = await t
    return v


print(asyncio.run(value(4)))
print(asyncio.run(value(10)))
try:
    asyncio.run(failer())
except ValueError as e:
    print("caught", str(e))
print(asyncio.run(cancel_main()))
