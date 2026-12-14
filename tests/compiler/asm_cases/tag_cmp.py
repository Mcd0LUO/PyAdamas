# R51 P3：unknown 域比较触发 shadow tag。
#
# 六种比较都落在 pa_any_cmp → pa_any_cmp_t：tag 从全局 $t/tag 区装填，
# 结果 bool 不带 tag。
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


for x in Counter(5):
    if x < 3:
        print("lt")
    if x <= 2:
        print("le")
    if x == 2:
        print("eq")
    if x != 0:
        print("ne")
    if x > 1:
        print("gt")
    if x >= 3:
        print("ge")
