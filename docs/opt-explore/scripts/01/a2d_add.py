import sys
import time


def main() -> None:
    n: int = int(sys.argv[1])
    t0: float = time.perf_counter()
    s: float = 0.0
    i: int = 1
    while i <= n:
        s = s + 1.0
        i += 1
    ns: int = int((time.perf_counter() - t0) * 1e9)
    print("ADD", int(s), ns)


main()
