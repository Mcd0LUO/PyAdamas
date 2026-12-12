# 多位置实参 raise：stage0 ExcValueNewArgs（e.args 全量；元素逐个打印）。
def check(n: int) -> int:
    try:
        if n == 0:
            raise ValueError("a", "b")
        if n == 1:
            raise TypeError("x", "y")
    except ValueError as e:
        print(len(e.args), e.args[0], e.args[1])
    except TypeError as e2:
        print(len(e2.args), e2.args[0], e2.args[1])
    return n


print(check(0))
print(check(1))
print(check(2))