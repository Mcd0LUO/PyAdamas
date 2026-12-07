# unknown 域 len() 的两条配套回归：
#   ① 长度语义必须是**码点数**，不是字节数；
#   ② unknown 的 len 是运行时调用，调用点的块内临时寄存器(r8/r9)必须被保护。
#
# 背景：0.951 修 `len(7)` 段错误时新增了运行时 `pa_any_len`，第一版有两处疏漏：
#   ① 用了 `pa_len_bytes`（+8 字节数）而不是 `pub`（+0 码点数），
#      于是 `len('中文')` 报 6、`len('中文')` 静态路径报 2 —— 同一对象两个答案；
#   ② codegen 改成发 `call pa_any_len` 后，`IrOp::Len` 仍留在
#      `regalloc_temp.cpp` 的「无调用指令」白名单里，块内临时值 r8/r9
#      在调用点既不 spill 也不屏蔽，被 pa_any_len 的调用链静默改掉
#      （GDB 实测 r9: 0x29 → 0x…d000）→ 后续把活值当指针解引用。
#
# 对拍：python3 tests/run/unknown_len_semantics.py 逐字节一致。


def length(x) -> int:
    return len(x)


def compute(a: int, b: int, g) -> int:
    # a*b 的结果要在 len(g) 这个调用前后都活着 —— 正是 r9 被破坏的形态。
    return a * b + len(g)


def main() -> None:
    # 先让 length 被 list 调一次，形参才退化 unknown。
    print('list', length([1, 2, 3]))

    # ① 码点数：非 ASCII 时码点数 != 字节数。
    print('ascii', length('abc'))
    print('cjk', length('中文'))
    print('cjk3', length('中文字'))
    print('mixed', length('a中b'))

    # ② 块内临时值跨调用存活。
    items: list[int] = [0, 0, 0, 0]
    print('compute', compute(5, 7, items))
    print('compute2', compute(3, 4, items))


main()

# --- expect ---
# list 3
# ascii 3
# cjk 2
# cjk3 3
# mixed 3
# compute 39
# compute2 16
