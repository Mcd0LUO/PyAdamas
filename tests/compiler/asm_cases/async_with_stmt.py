# plain with inside a coroutine (no suspend; __enter__/__exit__ legacy setjmp path).
import asyncio


class CM:
    def __enter__(self) -> int:
        return 7

    def __exit__(self, t: int, v: int, tb: int) -> bool:
        return False


async def main() -> None:
    with CM() as v:
        print(v)
    print("done")


asyncio.run(main())
