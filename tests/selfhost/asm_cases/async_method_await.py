# R59 T-COV B07：async 方法（resume 状态机 + 创建包装双函数槽）+ await 方法
# 返回的协程（stage0 compile_suspendable_function 的 owner 分支）。
import asyncio


class Worker:
    def __init__(self, n: int) -> None:
        self.n = n

    async def get(self) -> int:
        await asyncio.sleep(0)
        return self.n + 1


async def main(w: Worker) -> int:
    v = await w.get()
    return v


print(asyncio.run(main(Worker(9))))
