# 用户类的经典迭代器协议（__iter__ 返回 self + __next__，老 setjmp 保护）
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
    print(x)

k: int = 0
for x in Counter(5):
    print('e', x)
    if k == 1:
        break
    k = k + 1

for x in Counter(2):
    print('all', x)
else:
    print('done')
