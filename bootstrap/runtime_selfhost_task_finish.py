import asyncio


async def lock_demo() -> None:
    lock: asyncio.Lock = asyncio.Lock()
    print(lock.locked())
    async with lock:
        print(lock.locked())
    print(lock.locked())


async def event_demo() -> None:
    ev = asyncio.Event()
    print(ev.is_set())

    async def setter() -> None:
        await asyncio.sleep(0)
        ev.set()

    t = asyncio.create_task(setter())
    await ev.wait()
    await t
    print(ev.is_set())


async def queue_demo() -> None:
    q: asyncio.Queue[int] = asyncio.Queue(2)
    print(q.empty(), q.full(), q.qsize())
    q.put_nowait(1)
    q.put_nowait(2)
    print(q.empty(), q.full(), q.qsize())
    try:
        q.put_nowait(3)
    except Exception as e:
        print(type(e).__name__)
    print(q.get_nowait(), q.get_nowait())
    try:
        q.get_nowait()
    except Exception as e:
        print(type(e).__name__)


async def future_demo() -> None:
    f = asyncio.Future()
    print(f.done(), f.cancelled())
    f.set_result(42)
    print(f.done(), f.result())
    f2 = asyncio.Future()
    print(f2.cancel())
    print(f2.done(), f2.cancelled())


async def sem_demo() -> None:
    sem: asyncio.Semaphore = asyncio.Semaphore(1)
    await sem.acquire()
    print(sem.locked())
    sem.release()
    print(sem.locked())


async def main() -> None:
    await lock_demo()
    await event_demo()
    await queue_demo()
    await future_demo()
    await sem_demo()


asyncio.run(main())
