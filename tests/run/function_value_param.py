# 函数值形参调用：未标注形参从调用点证据得到函数类型（含未标注形参/返回的被传函数），
# 经间接调用返回正确结果；变量持有的函数值同样可用。
def mysum(a):
    return 1.0


def apply_one(func, x):
    return func(x)


print(apply_one(mysum, [1.0, 2.0]))


def double(x: int) -> int:
    return x * 2


def apply_int(func, x):
    return func(x)


print(apply_int(double, 21))
f = double
print(apply_int(f, 4))

# --- expect ---
# 1.0
# 42
# 8
