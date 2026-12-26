# P35-B: when one child task fails first in gather (without return_exceptions),
# CPython 3.13 does not cancel the remaining sibling tasks; PyAdamas matches.
# Only when gather itself (or the outer wait chain) is cancelled does the runtime gather cancellation path
# (rt_task.c gather_cancel) cascade-cancel all child tasks. The docs' "gather cancels all
# child tasks" statement should be qualified as "when gather is cancelled"; see report suggestion D-2.
import asyncio


async def main() -> None:
    log: list[str] = []
    ev = asyncio.Event()

    async def long_task() -> None:
        try:
            await ev.wait()
        finally:
            log.append("long-fin")

    async def bad_task() -> None:
        await asyncio.sleep(0)
        raise ValueError("boom")

    lt = asyncio.create_task(long_task())
    bt = asyncio.create_task(bad_task())
    try:
        await asyncio.gather(lt, bt)
        log.append("gather-return")
    except ValueError:
        log.append("gather-raised")

    for _ in range(5):
        await asyncio.sleep(0)
    print("after-raise", log)

    if not lt.done():
        lt.cancel()
        try:
            await lt
        except BaseException:
            pass
    print("after-explicit-cancel", log)


asyncio.run(main())

# --- expect ---
# after-raise ['gather-raised']
# after-explicit-cancel ['gather-raised', 'long-fin']
