# 与 async_with_cancel_sleep0_propagates.py 同构，__aexit__ 完成内部
# await 后返回 True：取消被吞掉，worker 正常结束，main 不再捕获异常。
import asyncio


class SuppressingExitManager:
    async def __aenter__(self) -> int:
        print("enter")
        return 1

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool:
        print("aexit-enter")
        await asyncio.sleep(0)
        print("aexit-done")
        return True


async def worker() -> None:
    async with SuppressingExitManager():
        print("body")
        await asyncio.sleep(0.02)


async def main() -> None:
    task = asyncio.create_task(worker())
    await asyncio.sleep(0)
    task.cancel()
    result = await task
    print("task-result", result)


asyncio.run(main())

# --- expect ---
# enter
# body
# aexit-enter
# aexit-done
# task-result None
