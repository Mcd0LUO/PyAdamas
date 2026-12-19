def total() -> int:
    r: range = range(5)
    s: int = 0
    for i in r:
        s = s + i
    return s

def total2() -> int:
    r: range = range(2, 8, 2)
    s: int = 0
    for i in r:
        s = s + i
    return s

def dyn_step(lo: int, hi: int, step: int) -> int:
    s: int = 0
    for i in range(lo, hi, step):
        s = s + i
    return s

print(total())
print(total2())
print(dyn_step(0, 10, 3))
print(dyn_step(10, 0, -2))
