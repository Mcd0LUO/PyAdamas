# R51 P3：unknown 域算术 + 控制流（continue/else）+ tag。
#
# tag 区分配/清零要跨块保持；for 类迭代的 handler 区与 tag 区共存。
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
