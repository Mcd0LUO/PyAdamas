# R59 T-COV cov-unk：未知函数值（多调用点退化 unknown）的动态调用。
# 两个调用点的 func 类型不同 => stage0 typecheck join 成 unknown，被调者
# 静态类型 unknown：IR 形态 = call %callee(args)，返回类型 unknown。


def twice(x: int) -> int:
    return x * 2


def greet(s: str) -> str:
    return 'hi ' + s


def call_it(f, x):
    return f(x)


print('twice', call_it(twice, 3))
print('greet', call_it(greet, 'a'))