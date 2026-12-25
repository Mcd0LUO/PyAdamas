import asyncio

class Manager:
    async def __aenter__(self) -> int:
        return 5

    async def __aexit__(self, t: object, v: object, tb: object) -> bool:
        await asyncio.sleep(0)
        print("exit")
        return False

async def items():
    async with Manager() as value:
        yield value

async def main() -> None:
    it = items()
    print(await anext(it))
    await it.aclose()
    print("closed")

asyncio.run(main())

# --- expect ---
# 5
# exit
# closed
