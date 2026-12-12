# R60 cov-class：类名泛型下标构造（类型参数擦除，stage0 按普通构造降级）。
# CPython 不支持类对象下标（运行期 TypeError: type 'Box' is not subscriptable），
# 因此泛型构造放在**未调用**的辅助函数里：canonical 的 IR/asm 仍完整覆盖该降级
# 路径；run-ok（stage0 build -O0 的 stdout vs CPython）只执行普通构造，输出一致。
class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


def build() -> Box:
    # CPython 里普通类不可下标（Box[int] 抛 TypeError），把该形态放在未被调用
    # 的函数里：canonical 仍覆盖「泛型下标构造」的 IR/asm，run-ok 与 CPython 一致。
    return Box[int](3)


b: Box = Box(3)
print(b.v)
