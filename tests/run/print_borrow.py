# print 族屏障与借用分析（PYADAMAS_BORROW_OPT）：语义对拍
# pyadamas: borrow
#
# 背景：0.899 的 print 语句级输出锁（pa_print_lock/pa_print_unlock）与
# flush 是不接收对象实参的同步入口。它们原先落 classify_rt 的 default
# 分支 → Bad，于是含 print 的整个函数被借用分析跳过（obj_dispatch 的
# __pa_main 就是这样 0 收益）。本用例钉死：借用窗口内 print 借用值、
# print 之后继续使用同一借用值、循环结束后 print 循环变量（借用值跨
# print 使用）、print(sep=/end=/flush=) 的 PrintStr/PrintFlush 路径，
# 以及容器在循环内被修改时必须拒绝借用的对抗形态。

class Shape:
    def __init__(self, w: int) -> None:
        self.w = w

    def area(self) -> int:
        return self.w


def print_each(xs: list[str]) -> int:
    """借用元素后直接 print 它（PrintStr 纯写），每轮都过一遍锁/解锁。"""
    total = 0
    for i in range(len(xs)):
        s = xs[i]
        total += len(s)
        print(s, end=";")
    print()
    return total


def print_then_use(xs: list[str]) -> int:
    """借出后先 print 再用（print 不得使借用值失效/被接管）。"""
    total = 0
    for s in xs:
        print(len(s), end=":")
        total += len(s)
    print()
    return total


def sum_then_print(xs: list[str]) -> int:
    """循环结束后 print 循环变量：最后一次借到的元素必须仍有效。"""
    total = 0
    for s in xs:
        total += len(s)
    print(s)
    return total


def debug_print(xs: list[int]) -> int:
    """print(sep=/end=/flush=)：PrintStr/PrintFlush 无实参屏障路径。"""
    total = 0
    for v in xs:
        total += v
        print(v, end=",", flush=True)
    print("|")
    return total


def pop_with_print(xs: list[str]) -> int:
    """容器在循环内被修改（pop）→ 借用必须拒绝，输出仍与 CPython 一致。"""
    n = 0
    while xs:
        s = xs[-1]
        print(s, end=" ")
        xs.pop()
        n += 1
    print()
    return n


print(print_each(["a", "bb", "ccc"]))
print(print_then_use(["x", "yy", "zzz"]))
print(sum_then_print(["u", "vv"]))
print(debug_print([1, 2, 3]))
print(pop_with_print(["p", "q"]))

# 模块顶层（obj_dispatch 形态）：入口私有全局容器 + 全局循环变量 + print。
shapes = []
for i in range(5):
    shapes.append(Shape(i * 3))

total = 0
for r in range(2):
    for s in shapes:
        total += s.area()
        print(s.area(), end=" ")
print()
print(total)
print(s.area())

# --- expect ---
# a;bb;ccc;
# 6
# 1:2:3:
# 6
# vv
# 3
# 1,2,3,|
# 6
# q p 
# 2
# 0 3 6 9 12 0 3 6 9 12 
# 60
# 12
