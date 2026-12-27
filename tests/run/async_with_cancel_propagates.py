# Cancel while awaiting inside an async with body must drive the __aexit__ coroutine during unwinding.
# Two scheduling windows are covered: cancel right after peer coroutine yields (sleep(0) window) and
# cancel mid-body (sleep(0.01) while body sleeps 0.02). __aexit__ may await further; returning False
# lets the original CancelledError propagate out. Printed order does not depend on wall clock.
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


async def run_cancel(wait: float) -> None:
    task = asyncio.create_task(worker())
    await asyncio.sleep(wait)
    task.cancel()
    try:
        await task
    except BaseException as caught:
        print("outer", type(caught).__name__)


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
# outer CancelledError
# == mid-body window
# enter
# body
# aexit-enter
# aexit-done
# outer CancelledError
