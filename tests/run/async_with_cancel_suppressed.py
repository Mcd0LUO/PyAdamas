# Same as async_with_cancel_propagates.py, but __aexit__ returns True after its inner await:
# CancelledError is swallowed by async with, worker continues after the with body and exits normally;
# main must not catch a cancel. Both cancellation windows are covered.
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


async def run_cancel(wait: float) -> None:
    task = asyncio.create_task(worker())
    await asyncio.sleep(wait)
    task.cancel()
    result = await task
    print("task-result", result)


async def main() -> None:
    print("== immediate window")
    await run_cancel(0)
    print("== mid-body window")
    await run_cancel(0.01)


asyncio.run(main())

# --- expect ---
# == immediate window
# enter
# body
# aexit-enter
# aexit-done
# after-with
# task-result None
# == mid-body window
# enter
# body
# aexit-enter
# aexit-done
# after-with
# task-result None
