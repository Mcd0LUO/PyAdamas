# P35-B: when a task is cancelled inside a synchronous with body, __exit__ still runs and receives
# CancelledError (same as CPython 3.13; consistent across O0/O2/O3).
# Note: async with __aexit__ awaiting during cancellation has since been verified to match CPython.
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
