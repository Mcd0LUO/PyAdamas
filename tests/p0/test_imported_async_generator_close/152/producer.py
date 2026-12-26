
import asyncio

async def values():
    try:
        yield 2.5
    finally:
        await asyncio.sleep(0)
        raise ValueError("from module")
