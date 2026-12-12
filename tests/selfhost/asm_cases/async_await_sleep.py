# R57 T-COV async：await asyncio.sleep(0) 整句挂起（mark/exc 上下文交接）。
import asyncio


async def tick(n: int) -> int:
    await asyncio.sleep(0)
    return n + 7


print(asyncio.run(tick(3)))
