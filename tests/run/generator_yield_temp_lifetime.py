# P35-B：next(g).tag 中 yield 出来的对象是表达式临时值。当前 PyAdamas
# 把它保守地存活到整条 print 语句结束（先打印 "got yielded"，再析构）；
# CPython 3.13 在属性读取完成、语句参数求值结束时即释放（先 del 后 got）。
# 该差异只影响临时对象的精确释放时机，不改变可见值或清理次数；Python
# 语言不保证该临时对象的释放点，按当前确定性 RC 实现固化。
class D:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        print("del", self.tag)


def gen():
    try:
        yield D("yielded")
    finally:
        print("gen-fin")


g = gen()
print("got", next(g).tag)
g = None
print("dropped")

# --- expect ---
# got yielded
# del yielded
# gen-fin
# dropped
