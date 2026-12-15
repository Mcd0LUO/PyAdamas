import asyncio

class Exit:
    def __init__(self, mode: int):
        self.mode = mode

    async def __aenter__(self) -> int:
        return 1

    async def __aexit__(self, t, v, tb) -> bool:
        await asyncio.sleep(0)
        if self.mode == 2:
            raise KeyError("replacement")
        return self.mode == 1


async def run(mode: int) -> None:
    original = ValueError("body")
    cause = TypeError("root")
    try:
        async with Exit(mode):
            raise original from cause
    except ValueError as err:
        print("reraised", err is original, err.__cause__ is cause)
    except KeyError as err:
        print("replacement", err.__context__ is original, original.__cause__ is cause)
    else:
        print("suppressed")


for mode in range(3):
    asyncio.run(run(mode))

# --- expect ---
# reraised True True
# suppressed
# replacement True True
