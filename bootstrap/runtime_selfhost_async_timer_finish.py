import asyncio


async def quick() -> int:
    await asyncio.sleep(0)
    return 3


async def slow() -> int:
    await asyncio.sleep(10)
    return 9


async def main() -> None:
    print(await quick())
    print(await asyncio.wait_for(quick(), 1.0))
    try:
        await asyncio.wait_for(slow(), 0.01)
        print("no-timeout")
    except TimeoutError:
        print("timeout")


asyncio.run(main())
