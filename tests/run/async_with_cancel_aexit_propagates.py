# P35-B: 取消发生在 async with 体的 await 上时，取消展开必须驱动
# __aexit__ 协程；__aexit__ 内部可以继续 await。返回 False 时原
# CancelledError 继续向外传播。
#
# 时间窗只用于保证任务已经进入 with 体：worker 进入后在 0.02s 睡眠，
# main 在 0.01s 后取消；打印顺序不依赖具体墙钟值。
import asyncio


class CancelExitManager:
    async def __aenter__(self) -> int:
        print("enter")
        return 1

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool:
        print("aexit-enter")
        await asyncio.sleep(0)
        print("aexit-done")
        return False


async def worker() -> None:
    async with CancelExitManager():
        print("body")
        await asyncio.sleep(0.02)


async def main() -> None:
    task = asyncio.create_task(worker())
    await asyncio.sleep(0.01)
    task.cancel()
    try:
        await task
    except BaseException as caught:
        print("outer", type(caught).__name__)


asyncio.run(main())

# --- expect ---
# enter
# body
# aexit-enter
# aexit-done
# outer CancelledError
