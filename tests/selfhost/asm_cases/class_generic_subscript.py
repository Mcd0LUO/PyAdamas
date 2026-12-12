# R60 cov-class：类名泛型下标构造（类型参数擦除，stage0 按普通构造降级）。
class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

b: Box = Box[int](3)
print(b.v)
