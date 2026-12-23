# P35-B: 与 async_with_cancel_aexit_propagates.py 同构，但 __aexit__
# 完成内部 await 后返回 True。CancelledError 被 async with 吞掉，worker
# 继续执行 with 之后的代码并正常结束；main 不应再捕获取消。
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
    print("after-with")


async def main() -> None:
    task = asyncio.create_task(worker())
    await asyncio.sleep(0.01)
    task.cancel()
    result = await task
    print("task-result", result)


asyncio.run(main())

# --- expect ---
# enter
# body
# aexit-enter
# aexit-done
# after-with
# task-result None
