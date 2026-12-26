# P35-B：任务被取消后，在 except CancelledError 里再 await 一个检查点并
# 正常 return。取消请求只在最近的 await 点投递一次；处理器内的新挂起不应
# 被再次取消（CPython 3.13 同构；对应 docs/reference/language.md 取消语义、P20-P21）。
import asyncio


async def child() -> int:
    try:
        await asyncio.sleep(60)
    except asyncio.CancelledError:
        await asyncio.sleep(0)
        print("handler-checkpoint")
        return 42


async def main() -> None:
    t = asyncio.create_task(child())
    await asyncio.sleep(0)
    t.cancel()
    print("result", await t)


asyncio.run(main())

# --- expect ---
# handler-checkpoint
# result 42
