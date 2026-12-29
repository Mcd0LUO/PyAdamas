import math


def main() -> None:
    print((7).as_integer_ratio(), (1.5).as_integer_ratio(), (-0.25).as_integer_ratio(), (0.0).as_integer_ratio())
    print(math.floor(-1.2), math.ceil(-1.2), math.trunc(-1.9))
    print(math.frexp(8.0), math.modf(3.25), math.ldexp(1.5, 3))
    print(math.remainder(5.5, 2.0), math.fma(2.0, 3.0, 4.0))
    print(math.nextafter(1.0, 2.0) > 1.0)


main()
