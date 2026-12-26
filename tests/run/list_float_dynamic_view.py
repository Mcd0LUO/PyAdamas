# list[float] to dynamic element domain (list[object]) must keep aliasing and consistent read/write.
# Dynamic view boxes/unboxes via elem_kind=4; nesting, fields, returns, and numeric widening also covered.

class Holder:
    def __init__(self, xs: list[float]) -> None:
        self.items: list[object] = xs

def make_boxed() -> list[object]:
    a: list[float] = [2.5]
    return a

def widen_return() -> list[float]:
    return [1, 2]

xs: list[float] = [2.5, 1.5]
ys: list[object] = xs
print(xs is ys, ys[0], ys[1])
ys[0] = 7.5
print(xs[0], ys[0])
xs[0] = 3.5
print(xs[0], ys[0])
ys.append(4.5)
print(xs, ys)
for v in ys:
    print(v)
print(2.5 in ys, 3.5 in ys, ys.index(3.5), ys.count(4.5))
print(ys.pop(), xs)
ys.sort()
print(xs, ys)
print(make_boxed()[0])
print(Holder([2.5]).items[0])
print(widen_return()[0], widen_return()[1])
nested: list[list[float]] = [[2.5]]
dyn_nested: list[list[object]] = nested
print(dyn_nested[0][0])
literals: list[object] = [2.5, False, None]
print(literals[0], literals[1], literals[2])

# --- expect ---
# True 2.5 1.5
# 7.5 7.5
# 3.5 3.5
# [3.5, 1.5, 4.5] [3.5, 1.5, 4.5]
# 3.5
# 1.5
# 4.5
# False True 0 1
# 4.5 [3.5, 1.5]
# [1.5, 3.5] [1.5, 3.5]
# 2.5
# 2.5
# 1.0 2.0
# 2.5
# 2.5 False None
