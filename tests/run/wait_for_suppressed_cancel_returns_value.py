# P35-B: wait_for cancels the inner task on timeout; but if the inner task catches CancelledError,
# finishes its cleanup and returns a value normally, CPython 3.13 docs state explicitly:
# “If fut suppresses the cancellation and returns a value instead, that value
# is returned." So the outer call here gets the inner return value, not TimeoutError.
# Only when the inner task re-raises CancelledError (or is still cancelled after cleanup) does wait_for
# convert to TimeoutError (see wait_for_timeout_finally-style cases).
import asyncio


async def inner() -> str:
    try:
        await asyncio.sleep(60)
    except asyncio.CancelledError:
        await asyncio.sleep(0)
        print("inner-suppressed")
        return "value"


async def main() -> None:
    value = await asyncio.wait_for(inner(), 0.01)
    print("waitfor-return", value)


asyncio.run(main())

# --- expect ---
# inner-suppressed
# waitfor-return value
