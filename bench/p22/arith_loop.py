# Deterministic P22 benchmark: arithmetic loop with local scalar reuse.
N = 4000000


def arith_step(x: int, i: int) -> int:
    a: int = (x * 3 + i) % 97
    b: int = a + a
    d: int = 1
    d = 2
    c: int = b + d
    return c + (x ^ i)


def sccp_fold(n: int) -> int:
    if 1 < 2:
        return n + 1
    return n - 1


def arith_loop(n: int) -> int:
    acc: int = 0
    i: int = 0
    while i < n:
        x: int = (i * 41 + 7) % 1009
        acc = (acc + arith_step(x, i)) % 1000003
        i = i + 1
    return acc


print(arith_loop(N), sccp_fold(5))
