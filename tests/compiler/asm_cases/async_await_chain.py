# async: two sequential suspension points in one coroutine (state 1/2 dispatch).
import asyncio


async def step(x: int) -> int:
    await asyncio.sleep(0)
    return x + 10


async def chain(a: int, b: int) -> int:
    x = await step(a)
    y = await step(b)
    return x + y


print(asyncio.run(chain(1, 2)))
