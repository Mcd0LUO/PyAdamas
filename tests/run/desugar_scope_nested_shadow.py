from typing import Callable

def add(x: int) -> int:
    return x + 1

def big(x: int) -> bool:
    return x > 1

print(list(map(add, [1, 2])))
a = [1, 2, 3]
print(a[slice(1)])
print(list(filter(big, a)))
for i in range(3):
    print(i)

def unused_slice(slice: int) -> int:
    return slice

def unused_map(map: int) -> int:
    return map

def unused_filter(filter: int) -> int:
    return filter

def unused_range(range: int) -> int:
    return range

def apply_map(map: Callable[[int], int]) -> int:
    return map(4)

print(apply_map(add))

# --- expect ---
# [2, 3]
# [1]
# [2, 3]
# 0
# 1
# 2
# 5
