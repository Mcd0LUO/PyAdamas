# await in arbitrary expression position (vregs live across suspend spilled to frame slots).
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
