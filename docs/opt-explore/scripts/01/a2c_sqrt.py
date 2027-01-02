import sys
import time
import math


def main() -> None:
    n: int = int(sys.argv[1])
    t0: float = time.perf_counter()
    s: float = 0.0
    i: int = 1
    while i <= n:
        d: float = float(i)
        s = s + math.sqrt(d)
        i += 1
    ns: int = int((time.perf_counter() - t0) * 1e9)
    print("SQRT", int(s * 1000.0), ns)


main()
