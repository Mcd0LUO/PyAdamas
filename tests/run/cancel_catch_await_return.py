# After a task is cancelled, await another checkpoint in except CancelledError and
# return normally. Cancellation is delivered once at the nearest await point; a new suspension
# inside the handler must not be cancelled again (same as CPython 3.13; see docs/reference/language.md cancel semantics).
import asyncio


async def child() -> int:
    try:
        await asyncio.sleep(60)
    except asyncio.CancelledError:
        await asyncio.sleep(0)
        print("handler-checkpoint")
        return 42


async def main() -> None:
    t = asyncio.create_task(child())
    await asyncio.sleep(0)
    t.cancel()
    print("result", await t)


asyncio.run(main())

# --- expect ---
# handler-checkpoint
# result 42
