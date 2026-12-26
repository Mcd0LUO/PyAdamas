# asyncio.create_task (task[int] heap local + own_kind argument) +
# await on the task (gen.await task result type = element type).
import asyncio


async def one(x: int) -> int:
    return x


async def main() -> int:
    t = asyncio.create_task(one(1))
    v = await t
    return v


print(asyncio.run(main()))
