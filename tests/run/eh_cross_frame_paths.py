# 跨帧 EH 路径：被调方走 setjmp 的 try/with 必须由它自己接住，
# 不能被调用方的零开销 try「抢」走。
#
# 缺陷（0.951 修）：`exc_longjmp` 原判据是进程级 `pa_eh_depth > 0`，
# 而 pa_eh_depth 会**跨函数动态继承**（只有 rt_gen/rt_async/rt_agen/
# rt_vthread 四处 C 帧显式存-清-恢复，生成代码的被调函数从不屏蔽）。
# 于是：
#
#     def callee():
#         try:
#             with g: raise ValueError('boom')   # 本帧 try 含 with -> setjmp
#         except ValueError: return 11           # ← 被跳过
#     def caller():
#         try: return callee()                   # 零开销 -> pa_eh_depth > 0
#         except ValueError: return 99           # ← 错误地接住了
#
# 后果：`return 99` 而不是 11、with 的 __exit__ 不执行（静默资源泄漏）、
# handler 记录留在链上（后续 longjmp 进已返回的帧 → panic）。
#
# 修法（纯运行时，不改 codegen）：handler 记录压入时的 pa_eh_depth，
# 抛出时比较「最深 handler 的压入深度」与「当前深度」——相等说明是本层
# 自己贡献的（该 longjmp），不等说明是外层继承的（该 _Unwind）。
#
# 对拍：python3 tests/run/eh_cross_frame_paths.py 逐字节一致。


class Probe:
    def __init__(self) -> None:
        pass

    def __enter__(self) -> Probe:
        print('enter')
        return self

    def __exit__(self, t, v, tb) -> bool:
        print('exit')
        return False


probe = Probe()


def callee() -> int:
    try:
        with probe:
            raise ValueError('boom')
    except ValueError:
        return 11
    return 0


def caller() -> int:
    try:
        return callee()
    except ValueError:
        return 99


def two_with() -> int:
    # 两层嵌套 with：两个 __exit__ 都必须跑。
    try:
        with probe:
            with probe:
                raise ValueError('deep')
    except ValueError:
        return 7
    return 0


def main() -> None:
    # 先取结果再 print：print 的实参求值顺序与 CPython 不同（已知差异，
    # 见 docs/reference/compatibility.md），不要让 side-effect 藏在实参里。
    r1 = caller()
    print('caller ->', r1)
    r2 = two_with()
    print('two_with ->', r2)

    # 纯零开销路径不受影响：没有 with 的 try 仍然正常。
    def plain() -> int:
        try:
            raise ValueError('x')
        except ValueError:
            return 5
        return 0

    print('plain ->', plain())


main()

# --- expect ---
# enter
# exit
# caller -> 11
# enter
# enter
# exit
# exit
# two_with -> 7
# plain -> 5
