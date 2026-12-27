# A holey field (bare list annotation) iterated in an earlier method of the same class and refined
# in a later method: f() inside count must receive the add() append(_Fn(...)) refinement, otherwise f stays
# unknown and f() degrades to a generic indirect call (call *(%r11)) -> jumps to a non-executable address.
# Regression anchor (EXPORT_INFER field-read isolation granularity: shared aliases persist during the class check).


class _Fn:
    def __init__(self, v):
        self.v = v

    def __call__(self):
        return self.v


class Box:
    items: list

    def __init__(self):
        self.items = []

    def count(self):
        n = 0
        for f in self.items:
            if f() is not None:
                n += 1
        return n

    def add(self, v):
        self.items.append(_Fn(v))


b = Box()
b.add(1)
b.add(2)
print(b.count(), b.add(3) is None, b.count())

# --- expect ---
# 2 True 3
