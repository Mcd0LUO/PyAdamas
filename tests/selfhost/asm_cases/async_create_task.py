# R59 T-COV B07：asyncio.create_task（task[int] 堆局部 + own_kind 实参）+
# await 任务（gen.await 的 task 结果类型 = 元素类型）。
import asyncio


async def one(x: int) -> int:
    return x


async def main() -> int:
    t = asyncio.create_task(one(1))
    v = await t
    return v


print(asyncio.run(main()))
