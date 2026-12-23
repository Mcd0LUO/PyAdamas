# P35-B：普通异常展开（非取消）时，async with 的 __aexit__ 内可以 await
# 一个检查点并正常完成；返回 False 不吞异常，调用方仍捕获原 ValueError。
# 与“任务取消时异步 __aexit__ 不被驱动”的未决缺陷形成对照
# （见 build/p35/b/cases/known_issue_cancel_async_aexit.py）。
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
