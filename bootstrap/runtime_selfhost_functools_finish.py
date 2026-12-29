import functools


def add(a: int, b: int) -> int:
    return a + b


def fadd(a: float, b: float) -> float:
    return a + b


print(functools.reduce(add, [1, 2, 3, 4]))
print(functools.reduce(add, [1, 2, 3], 10))
print(functools.reduce(add, [42]))
print(functools.reduce(add, [], 9))
print(functools.reduce(fadd, [1.5, 2.5, 4.0]))
print(functools.reduce(fadd, [1.5, 2.5], 0.5))
print(functools.reduce(fadd, [7.5]))
try:
    functools.reduce(add, [])
except TypeError:
    print("empty-int")
try:
    functools.reduce(fadd, [])
except TypeError:
    print("empty-float")
