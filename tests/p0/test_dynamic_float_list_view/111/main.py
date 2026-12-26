
class Holder:
    def __init__(self, xs: list[float]) -> None:
        self.items: list[object] = xs

def make() -> list[object]:
    a: list[float] = [2.5]
    return a

xs: list[float] = [2.5, 1.5]
ys: list[object] = xs
print(xs is ys, ys[0], ys[1])
ys[0] = 7.5
print(xs[0], ys[0])
xs[0] = 3.5
print(xs[0], ys[0])
ys.append(4.5)
print(xs, ys)
print(2.5 in ys, 3.5 in ys, ys.index(3.5), ys.count(4.5))
print(ys.pop(), xs)
ys.sort()
print(xs, ys)
print(make()[0], Holder([2.5]).items[0])

# --- expect ---
# True 2.5 1.5
# 7.5 7.5
# 3.5 3.5
# [3.5, 1.5, 4.5] [3.5, 1.5, 4.5]
# False True 0 1
# 4.5 [3.5, 1.5]
# [1.5, 3.5] [1.5, 3.5]
# 2.5 2.5
