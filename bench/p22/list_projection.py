# Deterministic P22 benchmark: temporary list/tuple projections and len().
N = 2000000


def escape_hot(x: int) -> int:
    return ([x, x + 1, x + 2][1] + len([x, x + 1]) +
            (True, x, 7)[1] + (False, x + 3)[1])


def projection_scalar(x: int) -> int:
    y: int = 1
    y = 2
    a: int = x + 1
    b: int = a + a
    return b


def sccp_fold(n: int) -> int:
    if 2 < 3:
        return n + 1
    return n - 1


def projection_loop(n: int) -> int:
    total: int = 0
    i: int = 0
    while i < n:
        x: int = (i * 37 + 11) % 1009
        total = (total + escape_hot(x) + projection_scalar(x)) % 1000003
        i = i + 1
    return total


print(projection_loop(N), sccp_fold(5))
