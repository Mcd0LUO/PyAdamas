# R57 T-COV async：print(await f(x))（挂起点位于 print.item 块）。
import asyncio


async def twice(x: int) -> int:
    return x + x


async def show(x: int) -> None:
    print(await twice(x))


asyncio.run(show(9))
