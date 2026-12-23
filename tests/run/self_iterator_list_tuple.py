# 经典 __iter__/__next__ 协议的 list()/tuple() 物化。
# __iter__ 既可以返回 self，也可以返回独立迭代器；空迭代器与耗尽后的
# 重复构造都应得到空序列，非 StopIteration 异常必须继续传播。

class Count:
    def __init__(self, n: int) -> None:
        self.n = n
        self.i = 0

    def __iter__(self):
        return self

    def __next__(self) -> int:
        if self.i >= self.n:
            raise StopIteration()
        value = self.i
        self.i += 1
        return value


class IndependentIter:
    def __init__(self, n: int) -> None:
        self.n = n
        self.i = 0

    def __next__(self) -> int:
        if self.i >= self.n:
            raise StopIteration()
        value = self.i + 10
        self.i += 1
        return value


class Iterable:
    def __init__(self, n: int) -> None:
        self.n = n

    def __iter__(self):
        return IndependentIter(self.n)


class StringIter:
    def __init__(self, n: int) -> None:
        self.n = n
        self.i = 0

    def __iter__(self):
        return self

    def __next__(self) -> str:
        if self.i >= self.n:
            raise StopIteration()
        value = "v" + str(self.i)
        self.i += 1
        return value


class IterError(Exception):
    pass


class RaisingIter:
    def __iter__(self):
        return self

    def __next__(self) -> int:
        raise IterError("boom")


print(list(Count(4)))
print(tuple(Count(4)))

empty = Count(0)
print(list(empty), tuple(empty))

independent = Iterable(3)
print(list(independent))
print(tuple(independent))

# 同一个 self 迭代器耗尽后，后续 list/tuple 都应正常得到空序列。
exhausted = Count(4)
print(list(exhausted))
print(tuple(exhausted))
print(list(exhausted))

# 堆元素（字符串）的槽位、append 引用计数和重复物化压力。
print(list(StringIter(2)))
print(tuple(StringIter(2)))
for _ in range(200):
    values = list(StringIter(4))
    if len(values) != 4 or values[3] != "v3":
        raise AssertionError("string element materialization failed")
print("heap-element-ok")

try:
    list(RaisingIter())
except IterError:
    print("list-exception-propagated")

try:
    tuple(RaisingIter())
except IterError:
    print("tuple-exception-propagated")

# --- expect ---
# [0, 1, 2, 3]
# (0, 1, 2, 3)
# [] ()
# [10, 11, 12]
# (10, 11, 12)
# [0, 1, 2, 3]
# ()
# []
# ['v0', 'v1']
# ('v0', 'v1')
# heap-element-ok
# list-exception-propagated
# tuple-exception-propagated
