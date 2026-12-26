# async with on native asyncio.Lock, same as custom __aenter__: the acquire Future
# is done while the parent coroutine has not yet resumed to install cleanup
# (main yields with sleep(0) then cancels); release must not be skipped or the lock stays locked forever.
import asyncio


async def worker(lock: asyncio.Lock) -> None:
    async with lock:
        print("body")
        await asyncio.sleep(0.02)


async def main() -> None:
    lock: asyncio.Lock = asyncio.Lock()
    task = asyncio.create_task(worker(lock))
    await asyncio.sleep(0)
    task.cancel()
    try:
        await task
    except BaseException as caught:
        print("outer", type(caught).__name__)
    print("locked", lock.locked())


asyncio.run(main())

# --- expect ---
# body
# outer CancelledError
# locked False
