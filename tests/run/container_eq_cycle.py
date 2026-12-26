# 容器相等：自引用容器不能把比较栈打爆（0.951 补完，C2 边界审查）。
#
# 背景：一边元素类型未知时，lower_container_eq 把两边都降级成全 'x' 链，
# 运行期的 unknown_kind_value_eq 因此会按内容递归比较子容器。没有深度上限时
# `a.append(b); b.append(a); a == b` 会栈溢出（ASan 实测 stack-overflow；
# 基线 0.950 因为退回指针比较，返回 False 不崩）。
#
# 判据：不崩 + 返回保守值 False。
# ⚠️ 与 CPython 的差异（故意）：CPython 对自引用列表相等抛 RecursionError，
# PyAdamas 没有解释器递归计数，按「宁可保守判不等，不可崩」处理；
# 这条差异记在 docs/reference/compatibility.md，本用例不做 CPython 逐字节对拍。


def cycle_eq() -> None:
    a: list = []
    b: list = []
    a.append(b)
    b.append(a)
    print('cycle', a == b)


def self_cycle() -> None:
    # 自引用 + 与自身比较：必须走 a == a 的快路，同样不能递归。
    c: list = []
    c.append(c)
    print('self', c == c)


cycle_eq()
self_cycle()

# --- expect ---
# cycle False
# self True
