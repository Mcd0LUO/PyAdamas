# R59 T-COV B07：asyncio 原语构造表（Future/Event/Lock/Queue/Semaphore/
# TaskGroup/timeout/wait_readable）的 IR 形态与 asyncio.* 类型文本。
import asyncio


async def main() -> int:
    f = asyncio.Future()
    ev = asyncio.Event()
    lk = asyncio.Lock()
    q = asyncio.Queue()
    s = asyncio.Semaphore()
    g = asyncio.TaskGroup()
    to = asyncio.timeout(1.5)
    w = asyncio.wait_readable(1)
    return 0


print(asyncio.run(main()))
