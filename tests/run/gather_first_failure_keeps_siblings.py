# P35-B：gather 中某个子任务先失败（且未设 return_exceptions）时，
# CPython 3.13 不会取消其余兄弟任务；当前 PyAdamas 实测同构。
# 只有 gather 自身（或外层等待链）被取消时，runtime 的 gather 取消路径
# （rt_task.c gather_cancel）才级联取消全部子任务。文档“gather 取消全部
# 子任务”的表述应限定为“gather 被取消时”，见报告文档建议 D-2。
import asyncio


async def main() -> None:
    log: list[str] = []
    ev = asyncio.Event()

    async def long_task() -> None:
        try:
            await ev.wait()
        finally:
            log.append("long-fin")

    async def bad_task() -> None:
        await asyncio.sleep(0)
        raise ValueError("boom")

    lt = asyncio.create_task(long_task())
    bt = asyncio.create_task(bad_task())
    try:
        await asyncio.gather(lt, bt)
        log.append("gather-return")
    except ValueError:
        log.append("gather-raised")

    for _ in range(5):
        await asyncio.sleep(0)
    print("after-raise", log)

    if not lt.done():
        lt.cancel()
        try:
            await lt
        except BaseException:
            pass
    print("after-explicit-cancel", log)


asyncio.run(main())

# --- expect ---
# after-raise ['gather-raised']
# after-explicit-cancel ['gather-raised', 'long-fin']
