# R60 B07：await 出现在任意表达式位置（跨挂起活跃 vreg 由 spill 落帧槽）。
import asyncio


async def add(a: int, b: int) -> int:
    return a + b


async def main() -> None:
    r = 1 + await add(2, 3)
    print(r)
    v = await add(await add(1, 2), await add(3, 4))
    print(v)
    w = (await add(10, 1)) + (await add(20, 2)) * 2
    print(w)
    print(await add(4, 5), await add(6, 7))


asyncio.run(main())
