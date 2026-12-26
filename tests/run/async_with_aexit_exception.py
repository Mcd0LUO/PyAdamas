# async with __aexit__ exception path.
# These two strings (type name + message) used to live in temp slots: Raise is noreturn,
# so after longjmp the slots never reach their release point and the temp stack pushed before suspend is lost -> 224B each time.
import asyncio


class CM:
    def __init__(self, swallow: bool) -> None:
        self.swallow: bool = swallow

    async def __aenter__(self) -> int:
        return 1

    async def __aexit__(self, t: object, v: object, tb: object) -> bool:
        return self.swallow


async def worker(sw: bool) -> str:
    async with CM(sw):
        raise ValueError("boom")
    return "survived"


async def nested() -> str:
    async with CM(False):
        async with CM(True):
            raise KeyError("inner")
        return "after-inner"


async def main() -> None:
    print(await worker(True))
    try:
        await worker(False)
    except ValueError as e:
        print("caught", e)
    try:
        await nested()
    except KeyError as e:
        print("nested", e)


asyncio.run(main())
# --- expect ---
# survived
# caught boom
