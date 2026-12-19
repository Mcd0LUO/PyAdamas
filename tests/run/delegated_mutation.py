def g(xs: list[int]):
    yield from xs

xs = [1,2]
it = g(xs)
print(next(it))
xs.append(3)
print(list(it))


xs = [1,2]
it = g(xs)
print(next(it))
xs.clear()
print(next(it,99))


def keys(d: dict[int,int]):
    yield from d

d = {1:2,3:4}
keys_it = keys(d)
print(next(keys_it))
d[5] = 6
try:
    print(next(keys_it,99))
except RuntimeError:
    print("changed")


def forward():
    try:
        yield from [1,2]
    except AttributeError:
        yield 9

forward_it = forward()
print(next(forward_it))
print(forward_it.send(0))
print(next(forward_it,99))

# --- expect ---
# 1
# [2, 3]
# 1
# 99
# 1
# changed
# 1
# 9
# 99
