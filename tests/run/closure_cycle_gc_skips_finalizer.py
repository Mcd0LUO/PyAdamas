# P35-B：相互引用的闭包/实例环由分代 GC 回收。当前契约（docs/reference/language.md
# __del__ 节、docs/reference/compatibility.md 内存回收行）：GC 环回收不调用 __del__，
# 但弱引用在对象确认死亡后失效。CPython 3.13 按 PEP 442 会先执行环上对象的
# __del__（本用例因此与 CPython 输出不同，属已声明差异）。
# 用足够大的分配压力触发 major GC；被压力对象不含 __del__，只有目标环含。
import weakref


class Box:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        print("box-finalizer")


class Node:
    def __init__(self) -> None:
        self.nxt = None


def make_cycle():
    box = Box("cyclic")

    def a():
        b()
        return box

    def b():
        a()

    return a, b, box


a, b, box = make_cycle()
ref = weakref.ref(box)
a = None
b = None
box = None

i = 0
while i < 400000:
    x = Node()
    y = Node()
    x.nxt = y
    y.nxt = x
    i += 1

print("weak-dead", ref() is None)
print("done")

# --- expect ---
# weak-dead True
# done
