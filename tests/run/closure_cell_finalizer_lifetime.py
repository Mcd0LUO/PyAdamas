# P35-B：闭包 cell 按引用共享。两个闭包 f/g 持有同一个 Box 时，仅置空 f
# 不会析构（g 仍经 cell 持有）；g 也置空后 cell 释放，Box 恰好析构一次。
# 对捕获变量重新赋值时，旧值在赋值瞬间释放（del old 先于后续打印）。
class Box:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        print("box-del", self.tag)


def make() -> tuple:
    x = Box("shared")

    def f():
        return x

    def g():
        return x

    return f, g


f, g = make()
print("made")
f = None
print("after-f")
g = None
print("after-g")


def outer() -> None:
    x = Box("old")

    def get():
        return x

    print("before")
    x = Box("new")
    print("after-assign")


outer()
print("outer-returned")

# --- expect ---
# made
# after-f
# box-del shared
# after-g
# before
# box-del old
# after-assign
# box-del new
# outer-returned
