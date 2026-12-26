# async: multiple coroutines (resume+wrapper each take two function slots, indices stay distinct).
import asyncio


async def one() -> int:
    return 1


async def three() -> int:
    return 3


print(asyncio.run(one()) + asyncio.run(three()))
