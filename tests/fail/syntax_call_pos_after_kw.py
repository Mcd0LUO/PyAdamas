# expect: positional argument follows keyword argument
def f(a: int, b: int) -> int:
    return a + b
f(b=1, 2)
