# expect: keyword argument repeated: x
def f(x: int) -> int:
    return x
f(x=1, x=2)
