# `@decorator` + 变参包装（0.952）。
#
# 原来是**段错误**：脱糖把「未知简单名字装饰器」搬到 `__pyadamas$dec_N = deco`
# 临时变量 + `add = __pyadamas$dec_N(add)`，而经临时变量调用会丢掉 Func 类型，
# 于是 `add` 保留原签名 —— 调用点按 2 个定参装配实参，包装器的 `*args` 把第一个
# 实参当列表指针解引用，`len(args)` 读 0x1 崩。
#
# 修法两处：
# 1. desugar 里简单名字装饰器**直接用名字调用**（`add = deco(add)`），不经临时变量；
# 2. `TypeChecker::assign` 里函数名重绑定到另一个函数时换签名（Python 允许，
#    两个 Func 类型默认不互相 assignable）。
from functools import wraps


def deco(f):
    @wraps(f)
    def wrap(*args):
        return f(*args) + 1
    return wrap


@deco
def add(a: int, b: int) -> int:
    return a + b


print(add(1, 2))
print(add(10, 20))


def counter(f):
    @wraps(f)
    def wrap2(*args):
        print('calling', len(args))
        return f(*args)
    return wrap2


@counter
def triple(a: int, b: int, c: int) -> int:
    return a * 100 + b * 10 + c


print(triple(1, 2, 3))

# 多层装饰器


def plus1(f):
    def w(*a):
        return f(*a) + 1
    return w


def times2(f):
    def w(*a):
        return f(*a) * 2
    return w


@plus1
@times2
def base(x: int) -> int:
    return x


print(base(5))

# --- expect ---
# 4
# 31
# calling 3
# 123
# 11
