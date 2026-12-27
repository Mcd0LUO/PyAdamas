# Cancellation while __aenter__ has not completed (its inner await point): __aexit__ must not
# be called -- cleanup is only needed after entering the with body successfully.
import asyncio


class SlowEnterManager:
    async def __aenter__(self) -> int:
        print("start")
        await asyncio.sleep(0.02)
        print("enter")
        return 1

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool:
        print("aexit-enter")
        await asyncio.sleep(0)
        print("aexit-done")
        return False


async def worker() -> None:
    async with SlowEnterManager():
        print("body")
        await asyncio.sleep(0.02)


async def main() -> None:
    task = asyncio.create_task(worker())
    await asyncio.sleep(0)
    task.cancel()
    try:
        await task
    except BaseException as caught:
        print("outer", type(caught).__name__)


asyncio.run(main())

# --- expect ---
# start
# outer CancelledError
