# R60 B07：协程里的普通 with（无挂起；__enter__/__exit__ 老 setjmp 路径）。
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
