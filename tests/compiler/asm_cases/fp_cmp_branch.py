def cls(a: float, b: float) -> int:
    if a > b:
        return 1
    else:
        if a == b:
            return 0
        return -1

print(cls(2.5, 1.5))
print(cls(1.5, 1.5))
print(cls(1.5, 2.5))
print(cls(1.5, 1))
print(cls(1, 1.5))
