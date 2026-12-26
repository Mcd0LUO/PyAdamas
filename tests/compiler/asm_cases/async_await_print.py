# async: print(await f(x)) (suspension point in print.item block).
import asyncio


async def twice(x: int) -> int:
    return x + x


async def show(x: int) -> None:
    print(await twice(x))


asyncio.run(show(9))
