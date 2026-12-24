# async with 原生 asyncio.Lock 与自定义 __aenter__ 同理：acquire 的 Future
# 已完成但父协程尚未恢复安装清理时（main 用 sleep(0) 让出后立即 cancel），
# 不能跳过 release，否则锁永久 locked。
import asyncio


async def worker(lock: asyncio.Lock) -> None:
    async with lock:
        print("body")
        await asyncio.sleep(0.02)


async def main() -> None:
    lock: asyncio.Lock = asyncio.Lock()
    task = asyncio.create_task(worker(lock))
    await asyncio.sleep(0)
    task.cancel()
    try:
        await task
    except BaseException as caught:
        print("outer", type(caught).__name__)
    print("locked", lock.locked())


asyncio.run(main())

# --- expect ---
# body
# outer CancelledError
# locked False
