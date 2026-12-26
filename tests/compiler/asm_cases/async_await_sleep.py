# async: await asyncio.sleep(0) full-statement suspend (mark/exc context handoff).
import asyncio


async def tick(n: int) -> int:
    await asyncio.sleep(0)
    return n + 7


print(asyncio.run(tick(3)))
