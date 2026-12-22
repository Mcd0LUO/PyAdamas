# Deterministic P22 benchmark: branch-local scalar slots and dead stores.
N = 4000000


def branch_step(flag: int, x: int) -> int:
    a: int = 1
    a = 2
    if flag > 0:
        b: int = x + a
    else:
        b = x - a
    c: int = b * 2
    d: int = c + c
    e: int = d + 1
    f: int = e + e
    return b + f


def sccp_fold(n: int) -> int:
    if 2 < 3:
        return n + 1
    return n - 1


def branch_loop(n: int) -> int:
    total: int = 0
    i: int = 0
    while i < n:
        x: int = (i * 19 + 5) % 101
        flag: int = i % 2
        total = (total + branch_step(flag, x)) % 1000003
        i = i + 1
    return total


print(branch_loop(N), sccp_fold(5))
