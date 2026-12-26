# asyncio primitives (Event/Lock/Queue/Semaphore) annotations and instance method table.
import asyncio


async def with_lock(lock: asyncio.Lock) -> None:
    await lock.acquire()
    print(lock.locked())
    lock.release()


async def main() -> None:
    q: asyncio.Queue[float] = asyncio.Queue()
    await q.put(2.5)
    await q.put(1.5)
    print(await q.get())
    print(await q.get())
    s: asyncio.Queue[str] = asyncio.Queue(2)
    s.put_nowait("a")
    print(s.get_nowait())
    print(s.qsize(), s.empty(), s.full())
    e: asyncio.Event = asyncio.Event()
    e.set()
    print(e.is_set())
    lock: asyncio.Lock = asyncio.Lock()
    await with_lock(lock)
    sem: asyncio.Semaphore = asyncio.Semaphore(1)
    await sem.acquire()
    print(sem.locked())
    sem.release()


asyncio.run(main())
