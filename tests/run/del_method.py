# __del__（0.539）：RC 归零、dtor 之前调用一次；GC 环回收不调用（与 CPython 的差异）。
#
# 0.951 语义变更（方案 C）：**__del__ 里抛异常 = 立刻 abort**（对齐 C++ 的
# std::terminate）。原来「打一行吞掉」的做法有 UAF：析构可能在异常展开途中
# 触发，C 侧 setjmp 兜底会去动正在 _Unwind 的异常对象。
#
# 本用例只覆盖**正常析构**（不抛异常）。抛异常的场合见
# tests/fail/del_raises_aborts.py（那里断言退出码 134 且不产生静默错值）。


class Plain:
    def __init__(self, x: int) -> None:
        self.x = x

    def __del__(self) -> None:
        print("plain del", self.x)


class Node:
    def __init__(self) -> None:
        self.peer: Node | None = None

    def __del__(self) -> None:
        print("node del")


a: Plain = Plain(1)
print("before")

# 环：GC 回收不调 __del__（文档写明的差异），所以这里没有 node del。
n1: Node = Node()
n2: Node = Node()
n1.peer = n2
n2.peer = n1
print("cycle ok")

# --- expect ---
# before
# cycle ok
# plain del 1
