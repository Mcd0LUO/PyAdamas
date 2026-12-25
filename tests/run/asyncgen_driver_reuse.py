import asyncio

async def stream():
    try:
        yield 1
    except GeneratorExit:
        yield 2

async def main() -> None:
    g = stream()
    step = g.__anext__()
    print(await step)
    try:
        print(await step)
    except RuntimeError:
        print("reused")
    try:
        await g.aclose()
    except RuntimeError:
        print("ignored")
    print(await anext(g, 9))

asyncio.run(main())

# --- expect ---
# 1
# reused
# ignored
# 9
