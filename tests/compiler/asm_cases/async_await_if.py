# async: suspension point inside an if branch (resume block nested in branch).
import asyncio


async def inc(x: int) -> int:
    return x + 1


async def pick(x: int) -> int:
    if x > 0:
        return await inc(x)
    return 0


print(asyncio.run(pick(4)))
print(asyncio.run(pick(-1)))
