import math


def ratio(x: float) -> None:
    print(x.as_integer_ratio())

ratio(0.001953125)
ratio(0.0009765625)
ratio(-0.0009765625)
ratio(2.0 ** -62)
ratio(-9223372036854775808.0)


def nonfinite(x: float) -> None:
    try:
        print(x.as_integer_ratio())
    except OverflowError:
        print("overflow")
    except ValueError:
        print("nan")

nonfinite(float("inf"))
nonfinite(float("nan"))


def to_int(x: float) -> None:
    try:
        print(int(x))
    except OverflowError:
        print("overflow")
    except ValueError:
        print("nan")

to_int(float("inf"))
to_int(float("nan"))
to_int(-9223372036854775808.0)


print(math.ulp(-1.0) == math.ulp(1.0))
print(math.ulp(-2.0) == math.ulp(2.0))


print(math.ulp(1.7976931348623157e308) == 2.0 ** 971)

# --- expect ---
# (1, 512)
# (1, 1024)
# (-1, 1024)
# (1, 4611686018427387904)
# (-9223372036854775808, 1)
# overflow
# nan
# overflow
# nan
# -9223372036854775808
# True
# True
# True
