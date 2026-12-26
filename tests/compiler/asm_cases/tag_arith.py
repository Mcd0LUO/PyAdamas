# unknown-domain arithmetic triggers shadow tag.
#
# for-loop target is a module global (no annotation -> static type unknown); x OP k with either
# side unknown -> stage0 lowers to pa_any_arith; AnyArith in module enables shadow-tag gate,
# asm clears tag area / fills tags / pa_any_arith_t / %rdx tag restore / inline unknown RC.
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


for x in Counter(6):
    print(x + 100, x - 1, x % 3, x // 2, x * 10)
