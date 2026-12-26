# Eagerly consuming builtins and primitives for classic __iter__/__next__ iterators.
# Covers set/frozenset/sorted/sum/min/max/any/all/zip/enumerate/dict(pairs)/dict.fromkeys,
# functools.reduce, itertools.chain.from_iterable and eagerly evaluated map/filter.
# Expected output matches CPython 3.14 byte-for-byte (zip/map/filter results wrapped in list first).

from functools import reduce
import itertools


class IntSeq:
    # Re-iterable object: __iter__ returns a fresh iterator each time, multiple consumptions independent.
    def __init__(self, n: int) -> None:
        self.n = n

    def __iter__(self):
        return IntIter(self.n)


class IntIter:
    def __init__(self, n: int) -> None:
        self.n = n
        self.i = 0

    def __iter__(self):
        return self

    def __next__(self) -> int:
        if self.i >= self.n:
            raise StopIteration()
        v = self.i
        self.i = self.i + 1
        return v


class Words:
    def __init__(self, n: int) -> None:
        self.n = n
        self.i = 0

    def __iter__(self):
        return self

    def __next__(self) -> str:
        if self.i >= self.n:
            raise StopIteration()
        pool = ["pear", "fig", "apple", "kiwi"]
        w = pool[self.i]
        self.i = self.i + 1
        return w


class Floats:
    def __init__(self, vals: list[float]) -> None:
        self.vals = vals
        self.i = 0

    def __iter__(self):
        return self

    def __next__(self) -> float:
        if self.i >= len(self.vals):
            raise StopIteration()
        v = self.vals[self.i]
        self.i = self.i + 1
        return v


class Pairs:
    def __init__(self, n: int) -> None:
        self.n = n
        self.i = 0

    def __iter__(self):
        return self

    def __next__(self) -> tuple[str, int]:
        if self.i >= self.n:
            raise StopIteration()
        v = self.i
        self.i = self.i + 1
        return ("k" + str(v), v * 10)


class Once:
    # Single-pass iterator: __iter__ returns self, consumption state advances with next.
    def __init__(self, n: int) -> None:
        self.n = n
        self.i = 0

    def __iter__(self):
        return self

    def __next__(self) -> int:
        if self.i >= self.n:
            raise StopIteration()
        v = self.i
        self.i = self.i + 1
        return v


class RowLists:
    def __init__(self, n: int) -> None:
        self.n = n
        self.i = 0

    def __iter__(self):
        return self

    def __next__(self) -> list[int]:
        if self.i >= self.n:
            raise StopIteration()
        v = [self.i, self.i + 10]
        self.i = self.i + 1
        return v


def plus(a: int, b: int) -> int:
    return a + b


def inc(x: int) -> int:
    return x + 100


def odd(x: int) -> bool:
    return x % 2 == 1


def consume_typed(it: IntSeq) -> int:
    return sum(it)


d = IntSeq(5)
print("set", sorted(set(d)), sorted(frozenset(d)))
print("sorted", sorted(d), sorted(d, reverse=True), sorted(d, reverse=False))
print("sum", sum(d), sum(d, 10), sum(d, 1.5), sum(IntSeq(0)), sum(IntSeq(0), 42))
print("minmax", min(d), max(d))
# any/all materialize to list then evaluate here, so assert truth only on fresh or fully exhausted instances
print("anyall", any(IntSeq(3)), all(IntSeq(3)), any(IntSeq(0)), all(IntSeq(0)), any(Words(2)), all(Words(2)))
print("anyall-float", any(Floats([0.0, 1.5])), all(Floats([0.0, 1.5])), any(Floats([0.5, 1.5])), all(Floats([0.5, 1.5])))
print("zip2", list(zip(d, [10, 20, 30])), list(zip(d, [7, 8])))
print("zip3", list(zip([1, 2], d, ["a", "b", "c", "d"])))
print("enum", list(enumerate(d)), list(enumerate(d, 5)))
print("reduce", reduce(plus, d), reduce(plus, d, 10), reduce(plus, IntSeq(0), 7))
print("typed-param", consume_typed(d))
print("mapfilter", list(map(inc, d)), list(filter(odd, d)), list(filter(None, IntSeq(3))))
print("iter-tools", list(itertools.chain.from_iterable(RowLists(3))), list(itertools.islice(d, 1, 4)))

# Note: PyAdamas zip is eagerly evaluated; partially consumed zip affects the remaining state
# of the same iterator differently from CPython lazy zip (see docs/reference/compatibility.md); here
# for shared single-pass iterators only observe state after full consumption, zip truncation observed via temp iterators.
it = Once(5)
print("once next", next(it))
print("once list rest", list(it), sum(it), sum(Once(4), 100))
print("zip fresh", list(zip(Once(5), [7, 8])), list(zip([1, 2, 3], Once(2))))
print("once enum", list(enumerate(Once(3), 10)))

print("wsorted", sorted(Words(4)), sorted(Words(4), reverse=True), sorted(Words(4), key=len))
print("wset", sorted(set(Words(4))))
print("wminmax", min(Words(4)), max(Words(4)), min(Words(4), key=len), max(Words(4), key=len))
print("fl", sum(Floats([0.5, 1.5, 2.0])), min(Floats([3.5, 1.5, 2.5])), max(Floats([3.5, 1.5, 2.5])))
print("dict pairs", sorted(dict(Pairs(3)).items()))
print("fromkeys", sorted(dict.fromkeys(Words(4), 9).items()), sorted(dict.fromkeys(Words(4)).items()))

for i, x in enumerate(d, 1):
    print("for-enum", i, x)
for a, b in zip(d, [9, 8, 7]):
    print("for-zip", a, b)

# --- expect ---
# set [0, 1, 2, 3, 4] [0, 1, 2, 3, 4]
# sorted [0, 1, 2, 3, 4] [4, 3, 2, 1, 0] [0, 1, 2, 3, 4]
# sum 10 20 11.5 0 42
# minmax 0 4
# anyall True False False True True True
# anyall-float True False True True
# zip2 [(0, 10), (1, 20), (2, 30)] [(0, 7), (1, 8)]
# zip3 [(1, 0, 'a'), (2, 1, 'b')]
# enum [(0, 0), (1, 1), (2, 2), (3, 3), (4, 4)] [(5, 0), (6, 1), (7, 2), (8, 3), (9, 4)]
# reduce 10 20 7
# typed-param 10
# mapfilter [100, 101, 102, 103, 104] [1, 3] [1, 2]
# iter-tools [0, 10, 1, 11, 2, 12] [1, 2, 3]
# once next 0
# once list rest [1, 2, 3, 4] 0 106
# zip fresh [(0, 7), (1, 8)] [(1, 0), (2, 1)]
# once enum [(10, 0), (11, 1), (12, 2)]
# wsorted ['apple', 'fig', 'kiwi', 'pear'] ['pear', 'kiwi', 'fig', 'apple'] ['fig', 'pear', 'kiwi', 'apple']
# wset ['apple', 'fig', 'kiwi', 'pear']
# wminmax apple pear fig apple
# fl 4.0 1.5 3.5
# dict pairs [('k0', 0), ('k1', 10), ('k2', 20)]
# fromkeys [('apple', 9), ('fig', 9), ('kiwi', 9), ('pear', 9)] [('apple', None), ('fig', None), ('kiwi', None), ('pear', None)]
# for-enum 1 0
# for-enum 2 1
# for-enum 3 2
# for-enum 4 3
# for-enum 5 4
# for-zip 0 9
# for-zip 1 8
# for-zip 2 7
