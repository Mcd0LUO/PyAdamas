# R57 T-COV async：await 直接协程调用（返回值经 gen.sent 交接）。
import asyncio


async def double(x: int) -> int:
    return x * 2


async def main(n: int) -> int:
    r = await double(n)
    return r + 1


print(asyncio.run(main(20)))
