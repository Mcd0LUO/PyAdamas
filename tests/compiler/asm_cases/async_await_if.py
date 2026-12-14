# R57 T-COV async：挂起点在 if 分支里（续跑块嵌在分支内）。
import asyncio


async def inc(x: int) -> int:
    return x + 1


async def pick(x: int) -> int:
    if x > 0:
        return await inc(x)
    return 0


print(asyncio.run(pick(4)))
print(asyncio.run(pick(-1)))
