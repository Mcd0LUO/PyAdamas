# __aenter__ 已完成但父协程尚未恢复安装 async with 清理时（main 用
# await asyncio.sleep(0) 让出后立即 cancel），取消不能跳过 __aexit__。
# 与 async_with_cancel_aexit_propagates.py 同构，只把 main 的等待改为
# 零延迟 sleep(0)，直接命中该调度窗口；__aexit__ 仍可继续 await，
# 返回 False 时 CancelledError 继续向外传播。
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
    await asyncio.sleep(0)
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
