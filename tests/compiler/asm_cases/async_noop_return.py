# async minimal coroutine subset: async def without suspension points + asyncio.run.
import asyncio


async def answer() -> int:
    return 42


async def noop() -> None:
    pass


print(asyncio.run(answer()))
asyncio.run(noop())
print("done")
