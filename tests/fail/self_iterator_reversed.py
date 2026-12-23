# expect: unsupported: reversed() over iterator without __reversed__
# CPython 对只有 __iter__/__next__（无 __reversed__ 或 __len__/__getitem__
# 序列协议）的迭代器调用 reversed() 会抛 TypeError，不能静默物化成 list 反转。
class It:
    def __init__(self) -> None:
        self.i = 0

    def __iter__(self):
        return self

    def __next__(self) -> int:
        if self.i >= 3:
            raise StopIteration()
        self.i = self.i + 1
        return self.i


print(list(reversed(It())))
