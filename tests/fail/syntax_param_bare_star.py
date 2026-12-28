# expect: named arguments must follow bare *
def f(a:int, *) -> int:
    return a
