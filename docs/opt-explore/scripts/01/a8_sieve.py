import sys
import time


def main() -> None:
    limit: int = int(sys.argv[1])
    sieve = buffer_i32(limit + 1)
    sieve[0] = 1
    sieve[1] = 1
    t0: float = time.perf_counter()
    i: int = 2
    while i * i <= limit:
        if sieve[i] == 0:
            j: int = i * i
            while j <= limit:
                sieve[j] = 1
                j += i
        i += 1
    count: int = 0
    total: int = 0
    i = 2
    while i <= limit:
        if sieve[i] == 0:
            count += 1
            total += i
        i += 1
    ns: int = int((time.perf_counter() - t0) * 1e9)
    print("A8", count * 1000003 ^ total, ns)


main()
