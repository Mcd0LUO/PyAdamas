import sys
import time


def main() -> None:
    n: int = int(sys.argv[1])
    total: int = n * n
    a = buffer(total)
    b = buffer(total)
    c = buffer(total)
    i: int = 0
    while i < total:
        a[i] = float((i * 17 + 3) % 100) / 10.0
        b[i] = float((i * 23 + 7) % 100) / 10.0
        i += 1
    t0: float = time.perf_counter()
    i = 0
    while i < n:
        row_i: int = i * n
        k: int = 0
        while k < n:
            aik: float = a[row_i + k]
            row_k: int = k * n
            j: int = 0
            while j < n:
                c[row_i + j] = c[row_i + j] + aik * b[row_k + j]
                j += 1
            k += 1
        i += 1
    ns: int = int((time.perf_counter() - t0) * 1e9)
    h: int = 0
    p: int = 0
    while p < total:
        h = h + int(c[p] * 1e6)
        p += 1
    print("A5", h, ns)


main()
