# async: await on a direct coroutine call (return value handed over via gen.sent).
import asyncio


async def double(x: int) -> int:
    return x * 2


async def main(n: int) -> int:
    r = await double(n)
    return r + 1


print(asyncio.run(main(20)))
