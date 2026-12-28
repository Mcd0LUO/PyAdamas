# expect: / may appear only once in parameter list
def f(a:int, /, b:int, /) -> int:
    return a+b
