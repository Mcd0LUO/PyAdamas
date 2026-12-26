# Same shape as async_with_cancel_aexit_propagates.py, but __aexit__
# returns True after its inner await. CancelledError is swallowed by async with, worker
# continues after the with body and exits normally; main must not catch a cancel.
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
    print("after-with")


async def main() -> None:
    task = asyncio.create_task(worker())
    await asyncio.sleep(0.01)
    task.cancel()
    result = await task
    print("task-result", result)


asyncio.run(main())

# --- expect ---
# enter
# body
# aexit-enter
# aexit-done
# after-with
# task-result None
