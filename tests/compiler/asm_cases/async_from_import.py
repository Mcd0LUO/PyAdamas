# R59 T-COV B07：from asyncio import gather/run/sleep 的绑定名调用（全局类型
# 文本按 builtin_sigs.cpp；调用走 asyncio 专路径，与 asyncio.<member> 同形）。
from asyncio import gather, run, sleep


async def one(x: int) -> int:
    return x


async def main() -> int:
    vals = await gather(one(1), one(2))
    await sleep(0)
    return 3


print(run(main()))
