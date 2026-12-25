import asyncio

async def stream(ready):
    try:
        ready.set_result(1)
        await asyncio.sleep(30)
        yield 1
    finally:
        await asyncio.sleep(0)
        print("released")

async def main() -> None:
    ready = asyncio.Future()
    it = stream(ready)
    task = asyncio.create_task(anext(it))
    await ready
    task.cancel()
    try:
        print(await task)
    except asyncio.CancelledError:
        print("cancelled")
    print(await anext(it, 9))
    started = asyncio.Future()
    other = stream(started)
    try:
        print(await asyncio.wait_for(anext(other), 0.01))
    except TimeoutError:
        print("timeout")
    print(await anext(other, 8))

asyncio.run(main())

# --- expect ---
# released
# cancelled
# 9
# released
# timeout
# 8
