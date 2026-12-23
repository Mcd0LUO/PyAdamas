# P35-B：wait_for 超时会取消内部任务；但如果内部捕获 CancelledError、
# 完成必要清理并正常返回一个值，CPython 3.13 官方文档明确：
# “If fut suppresses the cancellation and returns a value instead, that value
# is returned.” 因此这里外层拿到的是内部返回值，而不是 TimeoutError。
# 若内部重新抛出 CancelledError（或清理后仍处于取消态），才由 wait_for 转成
# TimeoutError（见 wait_for_timeout_finally 一类用例）。
import asyncio


async def inner() -> str:
    try:
        await asyncio.sleep(60)
    except asyncio.CancelledError:
        await asyncio.sleep(0)
        print("inner-suppressed")
        return "value"


async def main() -> None:
    value = await asyncio.wait_for(inner(), 0.01)
    print("waitfor-return", value)


asyncio.run(main())

# --- expect ---
# inner-suppressed
# waitfor-return value
