# list()/tuple() materialization through the classic __iter__/__next__ protocol.
# __iter__ may return self or a separate iterator; an empty iterator and repeated construction after exhaustion
# must both give empty sequences; non-StopIteration exceptions must propagate.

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

# After the same self iterator is exhausted, subsequent list/tuple calls should return empty sequences normally.
exhausted = Count(4)
print(list(exhausted))
print(tuple(exhausted))
print(list(exhausted))

# Heap elements (strings): slots, append refcounting and repeated materialization stress.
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
