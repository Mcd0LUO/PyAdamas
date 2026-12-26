# unknown-domain arithmetic + control flow (continue/else) + tag.
#
# tag area allocation/clear must persist across blocks; for class-iteration handler region coexists with tag area.
class Counter:
    def __init__(self, n: int) -> None:
        self.n: int = n
        self.i: int = 0

    def __iter__(self):
        return self

    def __next__(self) -> int:
        if self.i >= self.n:
            raise StopIteration()
        v: int = self.i
        self.i = self.i + 1
        return v


total: int = 0
for x in Counter(6):
    if x % 2 == 0:
        continue
    print("odd", x)
else:
    print("done")
