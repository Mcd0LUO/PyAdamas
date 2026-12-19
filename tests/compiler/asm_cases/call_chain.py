def inc(x: int) -> int:
    return x + 1

def twice(x: int) -> int:
    return inc(inc(x))

print(twice(5))
