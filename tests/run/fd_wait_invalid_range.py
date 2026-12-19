# asyncio.wait_writable 的 fd 范围检查（149 审计 invalidfd）。
# poll 的 fd 字段是 int：4294967297 截断后变成可写的 1，负值被 poll 静默忽略
# （只能靠外部超时结束）。两者都不是“等待这个 fd”，按 language.md:656-659 的
# 约定都以 OSError 结束等待；999999 仍在 int 范围内，由 poll 的 POLLNVAL 报错。
import asyncio


async def probe(fd: int) -> None:
    try:
        await asyncio.wait_for(asyncio.wait_writable(fd), 0.05)
        print("ready")
    except TimeoutError:
        print("timeout")
    except OSError:
        print("bad")


asyncio.run(probe(999999))
asyncio.run(probe(4294967297))
asyncio.run(probe(-1))
# 合法 fd 不能被范围检查误伤
asyncio.run(probe(1))

# --- expect ---
# bad
# bad
# bad
# ready
