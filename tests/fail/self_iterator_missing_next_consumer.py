# expect: unsupported: iterable type NoNextSum
# 只有 __iter__ 而没有 __next__ 的类不是经典迭代器，sum/set/sorted 等
# 消费方必须继续编译期 fail-closed，不能按静态对象指针物化。
class NoNextSum:
    def __init__(self) -> None:
        self.items = [1, 2]

    def __iter__(self):
        return self


print(sum(NoNextSum()))
