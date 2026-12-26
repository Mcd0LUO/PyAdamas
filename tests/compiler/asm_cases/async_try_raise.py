# raise and try/except in coroutines (suspendable functions use the legacy setjmp path).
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
