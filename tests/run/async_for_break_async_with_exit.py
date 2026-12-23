# P35-B：消费侧 async with 中 async for 提前 break，先退出 async with；
# 随后显式 aclose 异步生成器，其 finally 恰好执行一次。
# 注意：async with 位于普通协程（消费者），不是异步生成器内部。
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
