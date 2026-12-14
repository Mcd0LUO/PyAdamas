# R59 T-COV B07：asyncio.wait_for（i1f1 编组：协程指针 + double 秒数）在
# await 位置；结果类型 = 被等待协程的元素类型。
import asyncio


async def one() -> int:
    return 1


async def main() -> int:
    v = await asyncio.wait_for(one(), 0.5)
    return v


print(asyncio.run(main()))
