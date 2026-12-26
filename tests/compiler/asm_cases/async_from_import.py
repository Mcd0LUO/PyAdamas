# from asyncio import gather/run/sleep bound-name calls (global type
# text follows builtin sigs; calls use the asyncio path, same shape as asyncio.<member>).
from asyncio import gather, run, sleep


async def one(x: int) -> int:
    return x


async def main() -> int:
    vals = await gather(one(1), one(2))
    await sleep(0)
    return 3


print(run(main()))
