# 取消发生在 __aenter__ 尚未完成时（其内部 await 点），__aexit__ 不得
# 被调用：只有成功进入 with 体后才需要清理。
import asyncio


class SlowEnterManager:
    async def __aenter__(self) -> int:
        print("start")
        await asyncio.sleep(0.02)
        print("enter")
        return 1

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool:
        print("aexit-enter")
        await asyncio.sleep(0)
        print("aexit-done")
        return False


async def worker() -> None:
    async with SlowEnterManager():
        print("body")
        await asyncio.sleep(0.02)


async def main() -> None:
    task = asyncio.create_task(worker())
    await asyncio.sleep(0)
    task.cancel()
    try:
        await task
    except BaseException as caught:
        print("outer", type(caught).__name__)


asyncio.run(main())

# --- expect ---
# start
# outer CancelledError
