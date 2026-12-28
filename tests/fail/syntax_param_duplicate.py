# expect: duplicate argument 'a' in function definition
def f(a:int, a:int) -> int:
    return a
