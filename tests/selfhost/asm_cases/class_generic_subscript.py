# R60 cov-class：类名泛型下标构造（类型参数擦除，stage0 按普通构造降级）。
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
