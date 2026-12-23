# P35-B：函数形参与局部变量在帧销毁时按槽位逆序（LIFO）释放：
# 两个形参 y 先于 x，局部 c/b/a 依次释放。CPython 3.13 的帧局部数组按
# 形参/局部声明顺序正向回收（实测 x,y / a,b,c）；跨独立对象的析构先后
# 不是 Python 语言承诺，本用例固定 PyAdamas 的确定性顺序，避免误改成
# 依赖析构次序的代码。
class D:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        print("del", self.tag)


def args_only(x: D, y: D) -> None:
    print("args-body")


def locals_only() -> None:
    a = D("a")
    b = D("b")
    c = D("c")
    print("locals-body")


args_only(D("x"), D("y"))
locals_only()

# --- expect ---
# args-body
# del y
# del x
# locals-body
# del c
# del b
# del a
