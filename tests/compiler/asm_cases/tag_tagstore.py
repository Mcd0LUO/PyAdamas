# tag move between unknown globals (memory-source tag store).
#
# y = x (x/y are unknown globals): store.global y takes its tag from x's tag
# word (not an immediate) -> stage0 mangled-symbol Raw path emits two instructions:
#   movq <tag source>, %rax
#   movq %rax, <y>$t(%rip)      # column 0 (no indent)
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


for x in Counter(3):
    y = x
    print(y)
    print(y + 1)
