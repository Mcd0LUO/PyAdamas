# R60 cov-class：类名泛型下标构造（类型参数擦除，stage0 按普通构造降级）。
# CPython 不支持类对象下标（运行期 TypeError: type 'Box' is not subscriptable），
# 因此泛型构造放在**未调用**的辅助函数里：canonical 的 IR/asm 仍完整覆盖该降级
# 路径；run-ok（stage0 build -O0 的 stdout vs CPython）只执行普通构造，输出一致。
class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


def make_generic(x: int) -> int:
    box: Box = Box[int](x)
    return box.v


b: Box = Box(3)
print(b.v)
