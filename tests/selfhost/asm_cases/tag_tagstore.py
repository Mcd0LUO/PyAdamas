# R51 P3：unknown 全局之间的 tag 搬运（内存源 tag store）。
#
# `y = x`（x/y 都是 unknown 全局）：store.global y 的 tag 来自 x 的 tag
# 字（不是立即数）→ stage0 的 mangled 符号 Raw 路径发两条：
#   movq <tag 源>, %rax
#   movq %rax, <y>$t(%rip)      # 列 0（无缩进）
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
