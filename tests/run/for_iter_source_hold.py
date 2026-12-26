# for_iter_source_hold.py -- hold the for-loop iterable source: rebinding the iterable inside the body must not dangle
#
# Historical bug: in `for x in a: a = [...]`, the sequence a was only borrowed (load.slot /
# load.global did not increment the count); rebinding a in the body decremented the last reference and freed the old list,
# so later iterations read a freed object. Measured a=[1,2,3] iterated only 2 elements (the freed block was reused
# by the next allocation, len became another value); ASan missed it due to allocator pooling.
# Fix: before the loop, add a reference for borrowed-form sequences and register it on the temp stack,
# released by rc_cleanup at statement boundaries; freshly allocated values are already held by the temp stack.

a = [1, 2, 3]
out = []
for x in a:
    a = []
    out.append(x)
print(out, a)

b = [4, 5, 6]
s = 0
for y in b:
    b = [9]
    s = s + y
print(s, b)

def rebind(xs: list[int]) -> list[int]:
    ys = []
    for x in xs:
        xs = [7]
        ys.append(x)
    return ys

print(rebind([1, 2, 3]))

def shrink(xs: list[int]) -> list[int]:
    ys = []
    for x in xs:
        ys.append(x)
        xs.pop()
    return ys

print(shrink([1, 2, 3, 4]))

# Attribute sources are borrowed too: rebinding the host object's field in the body must not dangle the sequence
class Box:
    def __init__(self) -> None:
        self.items: list[int] = [10, 20, 30]

box = Box()
got = []
for v in box.items:
    got.append(v)
    box.items = []
print(got, box.items)

# Normal (no rebinding) loop results are unchanged
total = 0
for q in [1, 2, 3, 4]:
    total += q
print(total)

def keep(xs: list[int]) -> int:
    acc = 0
    for x in xs:
        acc += x
    return acc
print(keep([5, 6, 7]))

# --- expect ---
# [1, 2, 3] []
# 15 [9]
# [1, 2, 3]
# [1, 2]
# [10, 20, 30] []
# 10
# 18
