# P35-B: when a task is cancelled inside a synchronous with body, __exit__ still runs and receives
# CancelledError (same as CPython 3.13; consistent across O0/O2/O3).
# Contrast: if async-with's __aexit__ itself awaits, the current cancellation path will not drive that
# nested coroutine (not even an entry print); see build/p35/b/cases/probe_aexit_cancel.py
# and report 'open defect P35B-1'; that is an async cancellation scheduling issue, not pinned here.
import asyncio


class CM:
    def __enter__(self) -> int:
        print("enter")
        return 1

    def __exit__(self, t: object, v: object, tb: object) -> bool:
        print("exit")
        return False


async def worker() -> None:
    with CM():
        await asyncio.sleep(60)


async def main() -> None:
    t = asyncio.create_task(worker())
    await asyncio.sleep(0)
    t.cancel()
    try:
        await t
    except BaseException:
        print("outer-cancelled")


asyncio.run(main())

# --- expect ---
# enter
# exit
# outer-cancelled
