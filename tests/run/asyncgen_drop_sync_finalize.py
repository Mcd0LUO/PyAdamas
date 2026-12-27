# P35-B: an async generator suspended at yield whose finally only prints synchronously gets its close cleanup
# synchronously completed when the refcount reaches zero in the current implementation (before the next print).
# CPython 3.13 schedules aclose onto the event loop and runs it only when the current coroutine yields/closes,
# so "dropped"/"after-sleep" may precede "ag-fin"; this is a declared finalization timing
# difference (docs/reference/language.md generators/async generators section) and this case pins the PyAdamas contract.
import asyncio


async def gen():
    try:
        yield 1
    finally:
        print("ag-fin")


async def main() -> None:
    g = gen()
    print("val", await anext(g))
    g = None
    print("dropped")
    await asyncio.sleep(0)
    print("after-sleep")


asyncio.run(main())

# --- expect ---
# val 1
# ag-fin
# dropped
# after-sleep
