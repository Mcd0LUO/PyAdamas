# Consumption of classic __iter__/__next__ protocol iterators in comprehensions.
# Covers list/set/dict comprehensions, if filters, tuple target unpacking, nesting and multi-level for,
# dynamically typed elements from unannotated __next__, non-StopIteration exception propagation, and resource safety for repeated materialization in loops.
# Expected output is byte-comparable with CPython 3.14.

class Nat:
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
    def __init__(self) -> None:
        self.i = 0

    def __iter__(self):
        return self

    def __next__(self) -> str:
        if self.i >= 4:
            raise StopIteration()
        pool = ["pear", "fig", "apple", "kiwi"]
        w = pool[self.i]
        self.i = self.i + 1
        return w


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


class DynPairs:
    def __init__(self, n: int) -> None:
        self.n = n
        self.i = 0

    def __iter__(self):
        return self

    def __next__(self):
        if self.i >= self.n:
            raise StopIteration()
        k = "x" + str(self.i)
        v = self.i * self.i
        self.i = self.i + 1
        return (k, v)


class BadIter:
    def __init__(self, fail_at: int) -> None:
        self.fail_at = fail_at
        self.i = 0

    def __iter__(self):
        return self

    def __next__(self) -> int:
        if self.i == self.fail_at:
            raise ValueError("boom-" + str(self.i))
        if self.i >= 6:
            raise StopIteration()
        v = self.i
        self.i = self.i + 1
        return v


print("lc", [x * 2 + 1 for x in Nat(4)])
print("lc if", [x * 3 for x in Nat(6) if x % 2 == 0])
print("setcomp", sorted({x % 3 for x in Nat(7)}))
print("dictcomp", {str(x): x * x for x in Nat(4)})
print("wcomp", [w.upper() + "!" for w in Words() if len(w) > 3])
print("wsetdict", sorted({k: len(k) for k in Words()}.items()))
print("tuple target", [a + str(v) for (a, v) in Pairs(3)], [str(v) + a for a, v in Pairs(3)])
print("nested", [[x + y for y in Nat(3)] for x in Nat(2)])
print("flat", [x * 10 + y for x in Nat(3) for y in Nat(x)])
print("dyn comp", [p[0] for p in DynPairs(3)])

def double(x: int) -> int:
    return x * 2

print("mapfilter", list(map(double, Nat(4))), list(filter(double, Nat(4))))

for consumer in ["listcomp", "setcomp", "dictcomp", "sum", "sorted"]:
    b = BadIter(2)
    try:
        if consumer == "listcomp":
            r = [x for x in b]
        elif consumer == "setcomp":
            r = {x for x in b}
        elif consumer == "dictcomp":
            r = {x: x for x in b}
        elif consumer == "sum":
            r = sum(b)
        else:
            r = sorted(b)
        print("unexpected", consumer, r)
    except ValueError as e:
        print("caught", consumer, str(e), b.i)

# Empty iterators and min/max on empty sequences raise ValueError
print("empty", [x for x in Nat(0)], sorted({x for x in Nat(0)}), sum(Nat(0)))
for fn in ["min", "max"]:
    try:
        if fn == "min":
            min(Nat(0))
        else:
            max(Nat(0))
        print("no ValueError", fn)
    except ValueError as e:
        print("empty raises", fn, str(e))

# Repeated temporary iterator materialization in a loop: the temp stack and element refcounts must not accumulate across rounds or free early.
acc = 0
for k in range(200):
    acc = acc + sum([x * k + len(w) for x in Nat(3) for w in Words() if len(w) == 4])
print("loop total", acc)

# --- expect ---
# lc [1, 3, 5, 7]
# lc if [0, 6, 12]
# setcomp [0, 1, 2]
# dictcomp {'0': 0, '1': 1, '2': 4, '3': 9}
# wcomp ['PEAR!', 'APPLE!', 'KIWI!']
# wsetdict [('apple', 5), ('fig', 3), ('kiwi', 4), ('pear', 4)]
# tuple target ['k00', 'k110', 'k220'] ['0k0', '10k1', '20k2']
# nested [[0, 1, 2], [1, 2, 3]]
# flat [10, 20, 21]
# dyn comp ['x0', 'x1', 'x2']
# mapfilter [0, 2, 4, 6] [1, 2, 3]
# caught listcomp boom-2 2
# caught setcomp boom-2 2
# caught dictcomp boom-2 2
# caught sum boom-2 2
# caught sorted boom-2 2
# empty [] [] 0
# empty raises min min() iterable argument is empty
# empty raises max max() iterable argument is empty
# loop total 124200
