
import asyncio
async def child() -> int:
    return 5
async def main(fail: bool) -> int:
    t = asyncio.create_task(child())
    n = await child()
    if fail:
        raise ValueError("boom")
    return n
print(asyncio.run(main(False)))
try:
    print(asyncio.run(main(True)))
except ValueError:
    print("caught")
print(asyncio.run(child()))

# --- expect ---
# 5
# caught
# 5
