# P35-B: during normal exception unwinding (not cancellation), async with __aexit__ can await
# a checkpoint and complete normally; returning False does not swallow the exception, so the caller still catches the original ValueError.
# Contrasts with the known defect where async __aexit__ is not driven on task cancellation
# (see the known-issue case for cancelled async __aexit__).
import asyncio


class CM:
    async def __aenter__(self) -> int:
        return 1

    async def __aexit__(self, t: object, v: object, tb: object) -> bool:
        await asyncio.sleep(0)
        print("aexit")
        return False


async def worker() -> None:
    async with CM():
        raise ValueError("boom")


async def main() -> None:
    try:
        await worker()
    except ValueError:
        print("caught")


asyncio.run(main())

# --- expect ---
# aexit
# caught
