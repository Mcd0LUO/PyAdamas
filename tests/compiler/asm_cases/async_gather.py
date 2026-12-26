# asyncio.gather (arg list via list.new + pa_asyncio_gather) in
# await position (result list[int] stored in a frame slot).
import asyncio


async def one(x: int) -> int:
    return x


async def main() -> int:
    vals = await asyncio.gather(one(1), one(2))
    return 3


print(asyncio.run(main()))
