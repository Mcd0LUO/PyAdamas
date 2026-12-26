# P35-B: breaking out of an async for inside a consumer async with exits the async with first;
# then explicitly aclose the async generator so its finally runs exactly once.
# Note: the async with is in a normal coroutine (consumer), not inside the async generator.
import asyncio


class CM:
    async def __aenter__(self) -> int:
        print("enter")
        return 1

    async def __aexit__(self, t: object, v: object, tb: object) -> bool:
        print("aexit")
        return False


async def gen():
    try:
        yield 1
        yield 2
    finally:
        print("gen-fin")


async def main() -> None:
    g = gen()
    async with CM():
        async for x in g:
            print("x", x)
            break
    print("after-loop")
    await g.aclose()
    print("closed")


asyncio.run(main())

# --- expect ---
# enter
# x 1
# aexit
# after-loop
# gen-fin
# closed
