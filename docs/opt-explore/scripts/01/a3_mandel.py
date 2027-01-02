import sys
import time


def main() -> None:
    w: int = int(sys.argv[1])
    hh: int = w
    max_iter: int = 256
    t0: float = time.perf_counter()
    count: int = 0
    y: int = 0
    while y < hh:
        ci: float = 2.0 * float(y) / float(hh) - 1.0
        x: int = 0
        while x < w:
            cr: float = 3.0 * float(x) / float(w) - 2.0
            zr: float = 0.0
            zi: float = 0.0
            it: int = 0
            while it < max_iter and zr * zr + zi * zi <= 4.0:
                nzr: float = zr * zr - zi * zi + cr
                nzi: float = 2.0 * zr * zi + ci
                zr = nzr
                zi = nzi
                it += 1
            if it == max_iter:
                count += 1
            x += 1
        y += 1
    ns: int = int((time.perf_counter() - t0) * 1e9)
    print("A3", count, ns)


main()
