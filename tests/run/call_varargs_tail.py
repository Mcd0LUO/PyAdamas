# Dynamic *args followed by positional args keeps the expanded sequence tail.
def gather(a: int, *rest: int) -> None:
    print(a, rest)


def gather2(a: int, b: int, *rest: int) -> None:
    print(a, b, rest)


def run(xs: list, x: int) -> None:
    gather(*xs, x)
    gather2(*xs, 9, 10)


def run_indirect(xs: list, x: int) -> None:
    g = gather
    g(*xs, x)
    h = gather2
    h(*xs, 7)


def run_tuple_tail() -> None:
    h = gather2
    t = (1, 2, 3, 4)
    h(*t)


run([1, 2, 3], 4)
run([5], 6)
run_indirect([7, 8, 9], 10)
run_tuple_tail()

# --- expect ---
# 1 (2, 3, 4)
# 1 2 (3, 9, 10)
# 5 (6,)
# 5 9 (10,)
# 7 (8, 9, 10)
# 7 8 (9, 7)
# 1 2 (3, 4)
