# Same shape as async_with_cancel_sleep0_propagates.py: __aexit__ completes its inner
# await then returns True: cancellation is swallowed, worker ends normally, main catches nothing.
import asyncio


class SuppressingExitManager:
    async def __aenter__(self) -> int:
        print("enter")
        return 1

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool:
        print("aexit-enter")
        await asyncio.sleep(0)
        print("aexit-done")
        return True


async def worker() -> None:
    async with SuppressingExitManager():
        print("body")
        await asyncio.sleep(0.02)


async def main() -> None:
    task = asyncio.create_task(worker())
    await asyncio.sleep(0)
    task.cancel()
    result = await task
    print("task-result", result)


asyncio.run(main())

# --- expect ---
# enter
# body
# aexit-enter
# aexit-done
# task-result None
