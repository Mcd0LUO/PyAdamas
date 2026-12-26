# P35-B：异步生成器在 yield 挂起、finally 只做同步打印时，引用归零触发的
# 关闭清理在当前实现中同步完成（先于下一条 print）。
# CPython 3.13 会把 aclose 调度到事件循环、在当前协程让出/关闭时才执行，
# 因而 "dropped"/"after-sleep" 可能先于 "ag-fin"；这是已声明的最终化时机
# 差异（docs/reference/language.md 生成器/异步生成器节），本用例固定 PyAdamas 口径。
import asyncio


async def gen():
    try:
        yield 1
    finally:
        print("ag-fin")


async def main() -> None:
    g = gen()
    print("val", await anext(g))
    g = None
    print("dropped")
    await asyncio.sleep(0)
    print("after-sleep")


asyncio.run(main())

# --- expect ---
# val 1
# ag-fin
# dropped
# after-sleep
