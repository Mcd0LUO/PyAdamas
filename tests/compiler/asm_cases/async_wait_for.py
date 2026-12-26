# asyncio.wait_for (i1f1 signature: coroutine pointer + double seconds) in
# await position; result type = element type of the awaited coroutine.
import asyncio


async def one() -> int:
    return 1


async def main() -> int:
    v = await asyncio.wait_for(one(), 0.5)
    return v


print(asyncio.run(main()))
