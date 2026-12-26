# asyncio 事件循环是**进程全局**的：两个 vthread 同时 asyncio.run 必须
# **确定性地**拒绝，而不是随机踩内存。
#
# 缺陷（0.951 修）：事件循环的全部状态（loop_ready / loop_timers /
# loop_pending / loop_fds / loop_root…）都是进程全局，而 asyncio.run 可以在
# 任意 vthread 里调用。原来的 `if (loop_running)` 是**非原子**检查，M>1 下
# 两个 vthread 可以同时读到 0，然后互相踩。
#
# 实测（M=2，10 次）：4 次成功、4 次 `event loop is already running`、
# 2 次 `event loop stalled: root coroutine is pending` —— 随机的，不可预期。
#
# 修法：**原子 test-and-set** 抢事件循环。第二个调用方确定地拿到
# 「already running」，与 CPython 语义一致（同一时刻只有一个 loop）。
#
# 为什么不做 per-vthread 事件循环：5 个全局里 loop_ready/loop_timers 等是
# GC 根（loop_roots），改成 TLS 会让非主 M 的循环对象对主 M 的 GC 不可见，
# 风险远大于收益。所以这是**有意的能力限制**（不是 bug），文档已写明。
#
# 本用例守 M=1 的正常路径。M>1 的拒绝路径由 mn 闸门与定向脚本验证
# （见 docs/reference/compatibility.md「asyncio 与多线程」）。

import asyncio


async def work(n: int) -> int:
    await asyncio.sleep(0)
    return n * 2


async def chain(a: int, b: int) -> int:
    x = await work(a)
    y = await work(b)
    return x + y


def main() -> None:
    print('single', asyncio.run(work(3)))
    print('chain', asyncio.run(chain(2, 5)))

    # 跑完之后循环必须能再次启动（loop_running 复位正确）。
    print('again', asyncio.run(work(10)))


main()

# --- expect ---
# single 6
# chain 14
# again 20
