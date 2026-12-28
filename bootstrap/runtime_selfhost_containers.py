# CPython oracle for scalar list algorithms and range queries.
import math


def joined_text(values: list[int]) -> str:
    text = ""
    for value in values:
        text += str(value) + ","
    return text


def check_int(values: list[int], probes: list[int]) -> None:
    print(len(values), joined_text(values))
    for probe in probes:
        print(probe in values, values.count(probe))
        try:
            print(values.index(probe))
        except ValueError:
            print("missing")
        for start in [-6, -1, 0, 1, 3, 12]:
            for stop in [-7, -2, 0, 2, 5, 12]:
                try:
                    print(values.index(probe, start, stop))
                except ValueError:
                    print("missing")


def check_floats() -> None:
    values = [0.0, 1.5, -2.25, math.inf, -math.inf, 1.5]
    for probe in [0.0, -0.0, 1.5, 2.5, -2.25, math.inf, -math.inf]:
        print(probe in values, values.count(probe))
    print(math.nan in [0.0, 1.0], math.nan in values)
    more = [0.0, 1.5, -2.25, math.inf, -math.inf, 1.5, 0.0, 2.5, -3.5, math.inf]
    for probe in [0.0, -0.0, 2.5, -3.5, 9.0, math.nan]:
        print(probe in more, more.count(probe))


def check_reverse(values: list[int]) -> None:
    result = list(reversed(values))
    print(len(result), joined_text(result))


def check_reverse_float(values: list[float]) -> None:
    result = list(reversed(values))
    print(len(result), result[0] == -3.0, result[2] == 1.5)


def check_reverse_text(values: list[str]) -> None:
    result = list(reversed(values))
    print(len(result), "|".join(result))


def check_text_index() -> None:
    words = ["a", "b", "a", "c"]
    print(words.index("a"), words.index("a", 1), words.count("a"), words.count("z"))
    try:
        print(words.index("z"))
    except ValueError:
        print("missing")


def check_range(start: int, stop: int, step: int, probes: list[int]) -> None:
    r = range(start, stop, step)
    print(len(r), sum(r), sum(r, 3), any(r), all(r))
    for probe in probes:
        print(probe in r)


check_int([], [0])
check_int([5], [5, 0])
check_int([4, -1, 7, 4, 0, 7, 9], [4, 7, 0, 9, 10, -1])
check_int([-3, 8, 1, 8, -3, 0, 5], [-3, 8, 0, 2])
check_int([9, 8, 7, 6, 5, 4, 3, 2, 1, 0, -1, -2, 3, 5, 8, 9], [9, 5, -2, 0, 10])
check_floats()
check_reverse([])
check_reverse([7])
check_reverse([1, 2, 3, 4, 5])
check_reverse_float([1.5, 2.5, -3.0])
check_reverse_text(["a", "bb", "c"])
check_text_index()
check_range(0, 6, 1, [-1, 0, 1, 5, 6])
check_range(-3, 10, 2, [-3, -2, 0, 7, 9, 10])
check_range(5, 0, -2, [5, 4, 3, 1, 0, -1])
check_range(0, 0, 1, [0, 1])
check_range(3, 3, -1, [3])
check_range(1, 1, 2, [1])
check_range(1, 100, 2, [1, 2, 99, 100])
check_range(100, 0, -3, [100, 1, 0, 99])
