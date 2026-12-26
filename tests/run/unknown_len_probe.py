# unknown 域上的 len()：必须有运行时类型探针，不能按 list 布局硬解引用。
#
# 缺陷（0.951 修）：`IrOp::Len` 的 codegen 原是无条件两条指令
#   movq a, %rax ; movq (%rax), %rax
# 即直接按 PyAdamasList 布局读 +0 的 len 字段，不做任何类型判定。于是多态函数
#   def h(x): return len(x)
#   h([1,2])   # OK
#   h(7)       # 把整数 7 当指针解引用 → SIGSEGV（不可捕获、无 traceback）
# 0.476 / 0.558 / 0.924 / 0.951 四个自包含构建全部复现，是长期既有缺陷。
#
# 修法：静态类型是 unknown 时改走运行时的 pa_any_len（按 RC 头的 kind 分派
# list/dict/str/range，其余抛 TypeError）—— 与同族的 x[0]（pa_any_index）、
# x + 1（算术探针）同一套做法。
#
# 注意：单态调用 `sizeof(7)` 在**编译期**就被拒绝（静态类型是 int），
# 走不到运行时探针；只有多态调用（同一函数被 list 与 int 各调一次）才会
# 让形参退化成 unknown。所以每种类型都必须先让函数走一次 list 调用定型。
#
# 对拍：python3 tests/run/unknown_len_probe.py 逐字节一致。


def sizeof(x) -> int:
    return len(x)


def main() -> None:
    # 多态调用：先 list（定型），后续 int/None 才会走 unknown 探针。
    print('list', sizeof([1, 2, 3]))
    print('empty', sizeof([]))
    print('dict', sizeof({'a': 1}))
    print('str', sizeof('hello'))

    # int 必须抛 TypeError（修复前是段错误）。
    # 单独取返回值再 print：print 的实参求值顺序与 CPython 不同（已判负的
    # 已知差异，见 docs/reference/compatibility.md），不要在 print 里直接写会抛异常的调用。
    try:
        n = sizeof(7)
        print('int', n)
    except TypeError as e:
        print('int-raises', 'has no len()' in str(e))

    try:
        n2 = sizeof(None)
        print('none', n2)
    except TypeError as e:
        print('none-raises', 'has no len()' in str(e))


main()

# --- expect ---
# list 3
# empty 0
# dict 1
# str 5
# int-raises True
# none-raises True
