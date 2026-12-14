# R60 B07：协程里的 raise 与 try/except（可挂起函数固定走老 setjmp 路径）。
import asyncio


async def pick(n: int) -> int:
    r = 0
    try:
        if n > 0:
            raise ValueError("bad")
        r = 1
    except ValueError:
        r = 2
    return r


async def main() -> None:
    print(await pick(0))
    print(await pick(5))
    v: int = await pick(-1)
    print(v)


asyncio.run(main())
