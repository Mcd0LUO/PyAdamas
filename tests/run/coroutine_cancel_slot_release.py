# Coroutine frame gcrel slots must be cleared after release.
# pa_gen_slot_release only clears slots during GC sweep, so the normal destroy path leaves
# a freed pointer in the slot. Both the exception unwind (coro_step setjmp fallback) and normal unwind
# (release_slots) run gcrel, so the second run hits a dangling pointer:
#   pyadamas: runtime error: refcount decrement on a freed object
import asyncio


class CM:
    async def __aenter__(self) -> int:
        return 1

    async def __aexit__(self, a: object, b: object, c: object) -> bool:
        return False

    async def close(self) -> int:
        return 3


async def plain() -> str:
    cm = CM()
    v: int = await cm.close()
    await asyncio.sleep(10)
    return "plain"


async def with_finally() -> str:
    cm = CM()
    v: int = await cm.close()
    try:
        await asyncio.sleep(10)
    finally:
        await cm.close()
    return "finally"


async def ctx() -> str:
    cm = CM()
    async with CM() as v:
        await asyncio.sleep(10)
    return "ctx"


async def run_one(coro: Coroutine[Any, Any, str]) -> None:
    task = asyncio.create_task(coro)
    await asyncio.sleep(0)
    task.cancel()
    try:
        await task
    except BaseException:
        print("cancelled")
    await asyncio.sleep(0)


async def main() -> None:
    await run_one(plain())
    await run_one(with_finally())
    await run_one(ctx())
    print("end")


asyncio.run(main())
# --- expect ---
# cancelled
# cancelled
# cancelled
# end
