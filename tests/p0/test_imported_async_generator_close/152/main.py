
import asyncio
import producer

async def consume() -> None:
    it = producer.values()
    print(await anext(it, "empty"))
    try:
        await it.aclose()
    except ValueError as e:
        print(str(e))
    print(await anext(it, "empty"))

asyncio.run(consume())

# --- expect ---
# 2.5
# from module
# empty
