# expect: declared type mismatch at declaration: float -> int
def outer() -> int:
    n: int = 0
    def inner() -> int:
        nonlocal n
        n = 1.5
        return n
    return inner()
