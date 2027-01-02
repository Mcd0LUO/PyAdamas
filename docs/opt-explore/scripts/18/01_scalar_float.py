import math


def int_loop(n: int) -> int:
    s: int = 0
    for i in range(n):
        s += i
    return s


def float_loop(n: int) -> float:
    s: float = 0.0
    d: float = 1.0
    for i in range(n):
        d += 1.0
        s += math.sqrt(d) / d
    return s


def main() -> None:
    print(int_loop(1000))
    print(float_loop(1000))
