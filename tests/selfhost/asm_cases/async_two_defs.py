# R57 T-COV async：多个协程（resume+wrapper 各占两个函数槽，下标不串）。
import asyncio


async def one() -> int:
    return 1


async def three() -> int:
    return 3


print(asyncio.run(one()) + asyncio.run(three()))
