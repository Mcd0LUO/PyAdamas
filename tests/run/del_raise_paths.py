# `__del__` 抛异常：必须被吞掉、打一行、程序继续，**不能崩溃**。
#
# 缺陷（0.951 修）：`pa_eh_throw` 违反了自己的所有权契约。该文件头部写明
# 「exc 借住在包装里，抛出时从 pending_exc 搬进包装并**发空全局**」，
# 但实现最后多了一句 `pending_exc = e;` —— 展开期间全局与包装同时持有同一
# 对象。`__del__` 出现（0.539）后变成 UAF：
#
#   leaf() 抛异常 -> _Unwind 展开释放 mid() 帧 -> mid 里的对象 __del__ 抛异常
#   -> rt_del.c 兜底调 pa_exc_clear() -> exc_free(pending_exc)
#   **把正在展开的那个异常释放掉**，而 w->exc 还指着它
#   -> 落地时 pending_exc = w->exc 是悬垂指针 -> except 匹配读它 = UAF
#
# 实测：-O0/-O1 SIGSEGV（-O2/-O3 因内联躲过）、ASan 报
#   heap-use-after-free in pa_exc_matches。
#
# ## 为什么这个用例不进 quick 闸门
#
# `__del__` 的触发时机随 RC 归零顺序与优化档位变化（-O0/-O1 在 caught 之前，
# -O2/-O3 在之后）。这是既有语义（docs/language.md 只说「RC 归零时触发」，
# 没承诺相对顺序），不是缺陷。闸门的 diff 是逐字节的，会因此误红 ——
# 所以本用例是**定向用例**，由 tests/run_tests.sh 的 run 目录自动带上，
# 断言方式是「退出码 0 + 关键行齐全」，不是逐字节。
#
# 与 CPython 也不对拍：本项目 __del__ 是 RC 归零时确定性触发，CPython 时机不同。


class Noisy:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        raise ValueError('del boom')


def normal_path() -> None:
    n = Noisy('a')
    print('normal body')


def leaf() -> None:
    m = Noisy('b')
    raise RuntimeError('leaf boom')


def mid() -> None:
    leaf()


def unwind_path() -> None:
    # 关键场景：异常展开期间释放帧 -> 触发 __del__ -> 它又抛异常。
    try:
        mid()
    except RuntimeError:
        print('caught leaf boom')
    print('after catch')


def main() -> None:
    normal_path()
    print('after normal')
    unwind_path()
    print('done')


main()

# --- expect ---
# normal body
# after normal
# caught leaf boom
# after catch
# done
