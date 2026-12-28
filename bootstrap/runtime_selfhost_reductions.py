# CPython oracle for list reductions, in-place reversal and float range sums.
import math


def joined(values: list[int]) -> str:
    text = ""
    for value in values:
        text += str(value) + ","
    return text


def check_int(values: list[int]) -> None:
    print(len(values), sum(values), sum(values, 17), min(values), max(values))
    copy = values[:]
    copy.reverse()
    print(joined(copy))


def check_empty(values: list[int]) -> None:
    print(len(values), sum(values), sum(values, 17))
    try:
        print(min(values))
    except ValueError as err:
        print(str(err))
    try:
        print(max(values))
    except ValueError as err:
        print(str(err))
    copy = values[:]
    copy.reverse()
    print(len(copy))


def check_float(values: list[float]) -> None:
    total = sum(values, 0.0)
    print(math.isnan(total), math.isinf(total), total == 0.0, total)
    total2 = sum(values, 0.5)
    print(math.isnan(total2), math.isinf(total2), total2 == 0.5, total2)


def check_range(start: int, stop: int, step: int) -> None:
    r = range(start, stop, step)
    print(len(r), sum(r), sum(r, 0.5))


check_int([7])
check_int([4, -1, 7, 4, 0, 7, 9])
check_int([1, 2, 3, 4, 5, 6, 7, 8])
check_int([-3, 8, 1, 8, -3, 0, 5, 2, -10, 11])
check_int([-(1 << 63), (1 << 63) - 1, 1, -1, 0, 5, 6, 7, 8, 9])
empty: list[int] = []
check_empty(empty)
empty_f: list[float] = []
check_float(empty_f)
check_float([0.5, 0.25, 1.5, -0.75, 2.0, 0.125, -1.0, 3.5, 0.0, -0.125])
check_float([1e16, 1.0, -1e16, 1.0, 0.5, 0.5, -0.25, 0.25, 2.0, -2.0])
check_float([math.inf, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0])
check_float([-math.inf, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0])
check_float([math.nan, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0])
check_range(0, 0, 1)
check_range(1, 2, 1)
check_range(0, 20, 3)
check_range(-5, 12, 4)
check_range(9, -7, -3)
check_range(0, 100, 3)
check_range(-20, 30, 2)
check_range(30, -20, -3)
