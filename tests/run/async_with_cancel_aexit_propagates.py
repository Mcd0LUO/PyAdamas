# Cancel while awaiting in an async with body must drive the __aexit__
# coroutine during unwinding; __aexit__ may await further. Returning False lets the
# original CancelledError propagate out.
#
# Timing only ensures the task has entered the with body: worker sleeps 0.02s after
# entering, main cancels after 0.01s; printed order does not depend on wall clock.
import asyncio


class CancelExitManager:
    async def __aenter__(self) -> int:
        print("enter")
        return 1

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool:
        print("aexit-enter")
        await asyncio.sleep(0)
        print("aexit-done")
        return False


async def worker() -> None:
    async with CancelExitManager():
        print("body")
        await asyncio.sleep(0.02)


async def main() -> None:
    task = asyncio.create_task(worker())
    await asyncio.sleep(0.01)
    task.cancel()
    try:
        await task
    except BaseException as caught:
        print("outer", type(caught).__name__)


asyncio.run(main())

# --- expect ---
# enter
# body
# aexit-enter
# aexit-done
# outer CancelledError
