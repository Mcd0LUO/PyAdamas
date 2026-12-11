def check(x: int) -> int:
    if x < 0:
        raise ValueError("negative")
    return x

print(check(3))
print(check(9))
