import math


def quotient(x: float, y: float) -> None:
    print(x // y, x % y)

quotient(1.0, 0.1)
quotient(5.0, 0.1)
quotient(-1.0, 0.1)
quotient(1.0, -0.1)
quotient(-1.0, -0.1)
quotient(3.0, 0.5)


def signs(x: float, y: float) -> None:
    q, r = divmod(x, y)
    print(q == x // y, r == x % y, math.copysign(1.0, q), math.copysign(1.0, r))

signs(-0.0, 1.0)
signs(1.0, -0.1)
signs(0.0, -1.0)


def dynamic(x: object, y: object) -> None:
    print(x // y, x % y)

dynamic(1.0, 0.1)


def add_object(x: float, n: object) -> None:
    x += n
    print(x)

add_object(2.0, 3.5)


def floor_inplace(x: float, y: float) -> None:
    x //= y
    print(x)

floor_inplace(1.0, 0.1)

# --- expect ---
# 9.0 0.09999999999999995
# 49.0 0.09999999999999973
# -10.0 5.551115123125783e-17
# -10.0 -5.551115123125783e-17
# 9.0 -0.09999999999999995
# 6.0 0.0
# True True -1.0 1.0
# True True -1.0 -1.0
# True True -1.0 -1.0
# 9.0 0.09999999999999995
# 5.5
# 9.0
