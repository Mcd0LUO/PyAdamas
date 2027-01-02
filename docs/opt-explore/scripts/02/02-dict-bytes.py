import time

def lcg_next(x: u64) -> u64:
    return x * 6364136223846793005 + 1442695040888963407

def main() -> None:
    vocab_size: int = 4096
    total: int = 2000000
    vocab: list[bytes] = []
    x: u64 = 12345
    i: int = 0
    while i < vocab_size:
        x = lcg_next(x)
        ln: int = 3 + ((x >> 33) % 6)
        w: list[int] = []
        k: int = 0
        while k < ln:
            x = lcg_next(x)
            w.append(97 + ((x >> 33) % 26))
            k += 1
        vocab.append(bytes(w))
        i += 1

    counts: dict[bytes, int] = {}
    t0: float = time.perf_counter()
    i = 0
    while i < total:
        x = lcg_next(x)
        idx: int = (x >> 33) % vocab_size
        key: bytes = vocab[idx]
        if key in counts:
            counts[key] = counts[key] + 1
        else:
            counts[key] = 1
        i += 1
    ms: float = (time.perf_counter() - t0) * 1000.0

    checksum: int = 0
    for key in counts:
        checksum += counts[key]
    print("dict_bytes", len(counts), checksum, round(ms, 3))

main()
