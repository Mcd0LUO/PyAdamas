# aclose 必须等待 finally 中的挂起点，并向调用方传递清理异常。
import asyncio
async def rows(fail: bool):
    try:
        yield 4
    finally:
        print("start")
        await asyncio.sleep(0)
        print("end")
        if fail:
            raise ValueError("cleanup")

async def main() -> None:
    g = rows(False)
    print(await anext(g))
    await g.aclose()
    print("closed")
    await g.aclose()
    h = rows(True)
    print(await anext(h))
    try:
        await h.aclose()
    except ValueError:
        print("caught")
    print(await anext(h, 9))

asyncio.run(main())

# --- expect ---
# 4
# start
# end
# closed
# 4
# start
# end
# caught
# 9
