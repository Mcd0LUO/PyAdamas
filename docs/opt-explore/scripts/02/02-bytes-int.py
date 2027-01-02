import time

def bench_bytes_for(b: bytes) -> tuple[int, float]:
    t0 = time.perf_counter()
    h: int = 2166136261
    for c in b:
        h = ((h ^ c) * 16777619) & 4294967295
    return h, (time.perf_counter() - t0) * 1000.0

def bench_bytes_index(b: bytes) -> tuple[int, float]:
    t0 = time.perf_counter()
    h: int = 2166136261
    i: int = 0
    n: int = len(b)
    while i < n:
        c: int = b[i]
        h = ((h ^ c) * 16777619) & 4294967295
        i += 1
    return h, (time.perf_counter() - t0) * 1000.0

def bench_format(n: int) -> tuple[int, float]:
    h: int = 2166136261
    t0 = time.perf_counter()
    i: int = 0
    while i < n:
        v: int = ((i * 2654435761 + 12345) & 0x7fffffff)
        s: str = str(v)
        h = ((h ^ len(s)) * 16777619) & 4294967295
        i += 1
    return h, (time.perf_counter() - t0) * 1000.0

def bench_parse(n: int, values: list[str]) -> tuple[int, float]:
    total: int = 0
    t0 = time.perf_counter()
    i: int = 0
    while i < n:
        total += int(values[i & 1023])
        i += 1
    return total, (time.perf_counter() - t0) * 1000.0

def bench_roundtrip(n: int) -> tuple[int, float]:
    h: int = 2166136261
    total: int = 0
    t0 = time.perf_counter()
    i: int = 0
    while i < n:
        v: int = ((i * 2654435761 + 12345) & 0x7fffffff)
        s: str = str(v)
        for c in s.encode():
            h = ((h ^ c) * 16777619) & 4294967295
        total += int(s)
        i += 1
    return (h ^ total), (time.perf_counter() - t0) * 1000.0

def main() -> None:
    pat: bytes = bytes([65, 195, 169, 228, 184, 173, 240, 159, 152, 128])
    data: bytes = pat * (16 * 1024 * 1024 // len(pat))
    h1, ms1 = bench_bytes_for(data)
    h2, ms2 = bench_bytes_index(data)
    print("bytes_for", h1, round(ms1, 3))
    print("bytes_index", h2, round(ms2, 3))

    hf, msf = bench_format(300000)
    print("int_format", hf, round(msf, 3))

    values: list[str] = []
    i: int = 0
    while i < 1024:
        v: int = ((i * 2654435761 + 12345) & 0x7fffffff)
        values.append(str(v))
        i += 1
    hp, msp = bench_parse(300000, values)
    print("int_parse", hp, round(msp, 3))

    hr, msr = bench_roundtrip(300000)
    print("roundtrip_encode_bytes", hr, round(msr, 3))

main()
