# async method (resume state machine + wrapper function slots) + awaiting a coroutine
# returned by a method (owner branch of stage0 compile_suspendable_function).
import asyncio


class Worker:
    def __init__(self, n: int) -> None:
        self.n = n

    async def get(self) -> int:
        await asyncio.sleep(0)
        return self.n + 1


async def main(w: Worker) -> int:
    v = await w.get()
    return v


print(asyncio.run(main(Worker(9))))
