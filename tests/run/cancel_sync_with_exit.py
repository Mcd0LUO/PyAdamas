# P35-B：任务在同步 with 体内被取消时，__exit__ 仍会执行，且收到的是
# CancelledError（CPython 3.13 同构；O0/O2/O3 一致）。
# 对照：异步 with 的 __aexit__ 若内部还要 await，当前取消路径不会驱动该
# 嵌套协程（连入口打印都没有），见 build/p35/b/cases/probe_aexit_cancel.py
# 与报告“未决缺陷 P35B-1”；那是异步取消调度问题，不在本用例固化。
import asyncio


class CM:
    def __enter__(self) -> int:
        print("enter")
        return 1

    def __exit__(self, t: object, v: object, tb: object) -> bool:
        print("exit")
        return False


async def worker() -> None:
    with CM():
        await asyncio.sleep(60)


async def main() -> None:
    t = asyncio.create_task(worker())
    await asyncio.sleep(0)
    t.cancel()
    try:
        await t
    except BaseException:
        print("outer-cancelled")


asyncio.run(main())

# --- expect ---
# enter
# exit
# outer-cancelled
