# The asyncio event loop is process-global: two vthreads calling asyncio.run concurrently must
# **deterministically** reject, not randomly smash memory.
#
# Defect: all event loop state (loop_ready / loop_timers /
# loop_pending / loop_fds / loop_root...) is process-global while asyncio.run can be called from any vthread.
# The old `if (loop_running)` was a **non-atomic** check; under M>1 two vthreads could both read 0 and smash each other.
# Two vthreads could both read 0 and smash each other.
#
# Measured (M=2, 10 runs): 4 successes, 4 `event loop is already running`,
# 2 `event loop stalled: root coroutine is pending` -- random and unpredictable.
#
# Fix: an **atomic test-and-set** to claim the event loop. The second caller deterministically gets
# 'already running', matching CPython semantics (only one loop at a time).
#
# Why not per-vthread event loops: of the 5 globals loop_ready/loop_timers etc. are
# GC roots (loop_roots); moving them to TLS would make non-main M's loop objects invisible to main M's GC,
# risk far outweighing benefit. So this is an **intentional capability limit** (not a bug), documented.
#
# This case guards the normal M=1 path. The M>1 rejection path is verified by the mn gate and targeted scripts
# (see docs/reference/compatibility.md 'asyncio and multithreading').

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

    # After finishing, the loop must be able to start again (loop_running reset correctly).
    print('again', asyncio.run(work(10)))


main()

# --- expect ---
# single 6
# chain 14
# again 20
