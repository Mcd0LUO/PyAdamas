# expect: async with across generator close
# P35-B：异步生成器内含 async with 时，其退出清理要在 close 路径以异步方式
# 重放；当前编译器在生成 close 清理时直接 fail-closed（src/lower/
# generator_frames.py，诊断 "unsupported: async with across generator close"）。
# 普通协程中的 async with 不受影响（见 tests/run/async_for_break_async_with_exit.py）。
import asyncio


class CM:
    async def __aenter__(self) -> int:
        return 1

    async def __aexit__(self, t: object, v: object, tb: object) -> bool:
        return False


async def gen():
    async with CM():
        yield 1


async def main() -> None:
    g = gen()
    await anext(g)
    await g.aclose()


asyncio.run(main())
