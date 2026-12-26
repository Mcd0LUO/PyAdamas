# dynamic call of an unknown function value (multi-call-site degradation to unknown).
# two call sites have different func types => stage0 typecheck joins to unknown; callee
# static type unknown: IR shape = call %callee(args), return type unknown.


def twice(x: int) -> int:
    return x * 2


def greet(s: str) -> str:
    return 'hi ' + s


def call_it(f, x):
    return f(x)


print('twice', call_it(twice, 3))
print('greet', call_it(greet, 'a'))