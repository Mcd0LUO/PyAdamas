# expect: await in generator close cleanup
# P35-B：异步生成器的 finally 清理体内出现 await 时，close 重放路径当前
# fail-closed（src/lower/async_ops.py: async_suspend_owned 中
# "unsupported: await in generator close cleanup"）。
# 普通协程取消后在 except/finally 中 await 检查点是支持的（见
# tests/run/cancel_catch_await_return.py）；本限制仅针对异步生成器 aclose
# 的关闭清理重放（replaying_close 状态）。
import asyncio


async def gen():
    try:
        yield 1
    finally:
        await asyncio.sleep(0)


async def main() -> None:
    g = gen()
    await anext(g)
    await g.aclose()


asyncio.run(main())
