# asyncio primitive constructors (Future/Event/Lock/Queue/Semaphore/
# TaskGroup/timeout) IR shape and asyncio.* type text.
import asyncio


async def main() -> int:
    f = asyncio.Future()
    ev = asyncio.Event()
    lk = asyncio.Lock()
    q = asyncio.Queue()
    s = asyncio.Semaphore()
    g = asyncio.TaskGroup()
    to = asyncio.timeout(1.5)
    return 0


print(asyncio.run(main()))
