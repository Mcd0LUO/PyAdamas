# Imported as source by the pilot; the native factorial wraps at 64 bits.
import math


def show_math(x: float, n: int) -> None:
    print(math.isnan(x), math.isinf(x), math.isfinite(x))
    print(math.degrees(x), math.radians(x))
    print(math.factorial(n), math.isqrt(n))


def errors(n: int) -> None:
    try:
        print(math.factorial(n))
    except ValueError as err:
        print(str(err))
    try:
        print(math.isqrt(n))
    except ValueError as err:
        print(str(err))


def check_math() -> None:
    show_math(0.0, 0)
    show_math(-1.25, 20)
    show_math(180.0, 65)
    show_math(math.inf, 66)
    show_math(math.nan, 9223372036854775807)
    errors(-1)
    errors(-9223372036854775807 - 1)
    show_math(1.0, 9)


def show_hash(text: str) -> None:
    print(hash(text), hash(text))


def check_hash() -> None:
    show_hash("")
    show_hash("abc")
    show_hash("a\x00b")
    show_hash("中文🙂")
    print(hash(42), hash(-17))
