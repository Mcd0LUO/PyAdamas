import asyncio

async def g():
    try:
        yield 1
    finally:
        print("done")

async def run() -> None:
    it = aiter(g())
    print(await anext(it))
    await it.aclose()
    await it.aclose()

asyncio.run(run())


async def task():
    try:
        await asyncio.sleep(1)
    finally:
        print("finish")

async def cancel_task() -> None:
    t = asyncio.create_task(task())
    await asyncio.sleep(0)
    t.cancel()
    try:
        await t
    except BaseException:
        print("cancelled")

asyncio.run(cancel_task())

# --- expect ---
# 1
# done
# finish
# cancelled
