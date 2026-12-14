# R51 P3：unknown 域算术触发 shadow tag。
#
# for 循环目标是模块级全局（无注解 → 静态类型 unknown），`x OP k` 任一侧
# unknown → stage0 降级成 pa_any_arith；模块含 AnyArith 即打开 P3 门控，
# asm 走 tag 区清零/tag 装填/pa_any_arith_t/%rdx 回 tag/unknown RC 内联。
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
