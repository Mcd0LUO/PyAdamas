import asyncio

async def stream(ready):
    try:
        ready.set_result(1)
        await asyncio.sleep(30)
        yield 1
    finally:
        await asyncio.sleep(0)
        print("released")

async def pull(it) -> None:
    print(await anext(it))

async def run_case(background: bool) -> None:
    ready = asyncio.Future()
    it = stream(ready)
    if background:
        t = asyncio.create_task(anext(it))
        await ready
        return
    other = asyncio.create_task(pull(it))
    await ready
    other.cancel()
    try:
        await other
    except asyncio.CancelledError:
        print("outer cancelled")

asyncio.run(run_case(False))
asyncio.run(run_case(True))
print("finished")

# --- expect ---
# released
# outer cancelled
# released
# finished
