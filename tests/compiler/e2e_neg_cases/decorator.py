def deco(f: int) -> int:
    return f

@deco
def g() -> int:
    return 1

print(g())
