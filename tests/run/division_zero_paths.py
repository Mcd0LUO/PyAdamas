def floordiv(x: float, y: float) -> None:
    try:
        print(x // y)
    except ZeroDivisionError:
        print("caught")

floordiv(1.0, 0.0)


def mod(x: float, y: float) -> None:
    try:
        print(x % y)
    except ZeroDivisionError:
        print("caught")

mod(1.0, 0.0)


def fpower(x: float, y: float) -> None:
    try:
        print(x ** y)
    except ZeroDivisionError:
        print("caught")

fpower(0.0, -1.0)


def intmod(x: int, y: int) -> None:
    try:
        print(x % y)
    except OverflowError:
        print("caught")

intmod(-9223372036854775808, -1)


def f(n: object, m: object) -> None:
    print(n % m)

f(-9223372036854775808,-1)

# --- expect ---
# caught
# caught
# caught
# 0
# 0
