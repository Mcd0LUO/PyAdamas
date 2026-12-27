# B3b (0.533): when annotated as an asyncio primitive, async with / acquire / release must also work.
# Previously the annotation degraded the type to unknown and async with was rejected at lowering (unannotated worked).
import asyncio


async def use_param(lock: asyncio.Lock) -> None:
    async with lock:
        print(0)


async def main() -> None:
    lock: asyncio.Lock = asyncio.Lock()
    async with lock:
        print(1)
    sem: asyncio.Semaphore = asyncio.Semaphore(1)
    async with sem:
        print(2)
    await lock.acquire()
    print(3)
    lock.release()
    await sem.acquire()
    print(4)
    sem.release()
    await use_param(asyncio.Lock())


asyncio.run(main())

# --- expect ---
# 1
# 2
# 3
# 4
# 0
