import asyncio

async def handles(ready):
    try:
        ready.set_result(1)
        await asyncio.sleep(30)
    except asyncio.CancelledError:
        await asyncio.sleep(0)
        yield 42

async def main() -> None:
    ready = asyncio.Future()
    g = handles(ready)
    t = asyncio.create_task(anext(g))
    await ready
    t.cancel()
    print(await t, t.cancelled())
    await g.aclose()

asyncio.run(main())

# --- expect ---
# 42 False
