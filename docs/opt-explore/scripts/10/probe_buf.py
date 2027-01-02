import time


def run_buf(n: int, rounds: int) -> float:
    best: float = 1e9
    r: int = 0
    while r < rounds:
        a = buffer(n)
        i: int = 0
        t0: float = time.perf_counter()
        while i < n:
            a[i] = float(i) * 0.5
            i += 1
        s: float = 0.0
        i = 0
        while i < n:
            s += a[i]
            i += 1
        t1: float = time.perf_counter()
        if t1 - t0 < best:
            best = t1 - t0
        if s <= 0.0:
            print("bad", s)
        r += 1
    return best


def run_list(n: int, rounds: int) -> float:
    best: float = 1e9
    r: int = 0
    while r < rounds:
        a: list[float] = [0.0] * n
        i: int = 0
        t0: float = time.perf_counter()
        while i < n:
            a[i] = float(i) * 0.5
            i += 1
        s: float = 0.0
        i = 0
        while i < n:
            s += a[i]
            i += 1
        t1: float = time.perf_counter()
        if t1 - t0 < best:
            best = t1 - t0
        if s <= 0.0:
            print("bad", s)
        r += 1
    return best


n: int = 2000000
tb: float = run_buf(n, 3)
tl: float = run_list(n, 3)
print("buffer_ms", tb * 1000.0)
print("list_ms", tl * 1000.0)
print("ratio", tl / tb)
