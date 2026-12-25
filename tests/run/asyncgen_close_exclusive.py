import asyncio

async def rows(ready, release):
    try:
        yield 1
    finally:
        ready.set_result(1)
        v = await release
        print("cleanup", v)

async def main() -> None:
    ready = asyncio.Future()
    release = asyncio.Future()
    g = rows(ready, release)
    print(await anext(g))
    t = asyncio.create_task(g.aclose())
    await ready
    try:
        await g.aclose()
    except RuntimeError:
        print("busy")
    try:
        await g.athrow(ValueError("bad"))
    except RuntimeError:
        print("busy throw")
    release.set_result(42)
    await t
    print(await anext(g, 8))

asyncio.run(main())

# --- expect ---
# 1
# busy
# busy throw
# cleanup 42
# 8
