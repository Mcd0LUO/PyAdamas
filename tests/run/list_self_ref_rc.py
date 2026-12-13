# 列表自环 / 别名 / clear 的 RC 与析构（R72 P0 清单 #8/#3，204/487 同族）。
#
# 历史形态：自举前端在自环列表（a.append(a)）+ 别名（b = [a, a]）+ clear 的
# 组合下 RC 失配（SIGSEGV / refcount decrement on a freed object）。C++ 产物
# 正常打印。本用例只打印长度与元素，不打印地址/墙钟。输出与 CPython 3.14
# 逐字节一致。

def build() -> None:
    a: list[object] = []
    a.append(1)
    a.append("s" + "x")
    a.append(a)
    print(len(a), a[0], a[1], len(a[2]))
    b = [a, a]
    print(len(b), len(b[0]), len(b[1]))
    a.clear()
    print(len(a), len(b), len(b[0]))


build()

# --- expect ---
# 3 1 sx 3
# 2 3 3
# 0 2 0
