# asyncio.TimeoutError alias: wait_for timeout raises the builtin
# TimeoutError, so `except asyncio.TimeoutError` must catch it (matches CPython 3.11+:
# asyncio.TimeoutError is a synonym for builtin TimeoutError).
import asyncio

async def slow() -> None:
    await asyncio.sleep(0.05)

async def probe(sec: float) -> str:
    try:
        await asyncio.wait_for(slow(), sec)
        return "no-timeout"
    except asyncio.TimeoutError:
        return "asyncio.TimeoutError"

async def main() -> None:
    print(await probe(0.01))
    print(await probe(1.0))
    # Builtin name and module alias are the same exception type: the reversed catch order also matches
    try:
        await asyncio.wait_for(slow(), 0.01)
    except TimeoutError:
        print("builtin TimeoutError")

asyncio.run(main())
# --- expect ---
# asyncio.TimeoutError
# no-timeout
# builtin TimeoutError
