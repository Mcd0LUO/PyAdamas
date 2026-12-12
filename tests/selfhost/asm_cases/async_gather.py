# R59 T-COV B07：asyncio.gather（实参列表 list.new + pa_asyncio_gather）在
# await 位置的整句形态（结果 list[int] 落帧槽）。
import asyncio


async def one(x: int) -> int:
    return x


async def main() -> int:
    vals = await asyncio.gather(one(1), one(2))
    return 3


print(asyncio.run(main()))
