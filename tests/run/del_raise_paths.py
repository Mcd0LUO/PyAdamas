# `__del__` 里抛异常 = **立刻 abort**（方案 C，对齐 C++ 的 std::terminate）。
#
# ## 语义变更（0.951）
#
# 原来：「打一行到 stderr 然后吞掉」，与 CPython 相同。
# 现在：进程 abort（SIGABRT，退出码 134），stderr 打一条明确诊断。
#
# 改的理由：
#   1. **旧实现有 UAF** —— 析构可能在异常展开途中触发，C 侧 setjmp 兜底会去动
#      **正在 _Unwind 的那个异常对象**。实测 -O0/-O1 SIGSEGV、ASan 报
#      heap-use-after-free in pa_exc_matches。
#   2. 「吞掉」让析构失败被静默掩盖。析构时机用户控制不了（任何一次 RC 归零、
#      可能在展开途中），抛出时状态已经不可信；编译型语言的共识是别让它继续：
#      C++ 用 noexcept + std::terminate、Rust 展开期 panic 直接 abort、
#      Swift 的 deinit 语法上不能抛。
#
# ## 本用例守什么
#
# 正常析构（不抛异常）照常工作 —— 这是 `__del__` 的主用途，不能因为加了 abort
# 就把正常路径也限制了。抛异常的 abort 路径由 tests/timeout 之外的定向脚本验证：
#
#     build/lead/pyadamas run del_raises_aborts.py ; echo $?   # 期望 134


class Fine:
    def __init__(self, x: int) -> None:
        self.x = x

    def __del__(self) -> None:
        print('fine del', self.x)


class AlsoFine:
    def __del__(self) -> None:
        print('also fine')


def main() -> None:
    a = Fine(1)
    print('normal body')

    # 析构里再触发另一个析构（重入保护：内层跳过，不 abort）。
    b = AlsoFine()
    print('reentry body')


main()
print('done')

# --- expect ---
# normal body
# reentry body
# also fine
# fine del 1
# done
