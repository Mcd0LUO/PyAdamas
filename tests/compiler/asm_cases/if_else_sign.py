def sign(n: int) -> int:
    if n > 0:
        return 1
    else:
        if n < 0:
            return -1
        return 0

print(sign(5))
print(sign(-3))
print(sign(0))
