import os
import sys
import time

FNV_OFF: u64 = 14695981039346656037
FNV_PRIME: u64 = 1099511628211


def main() -> None:
    path: str = sys.argv[1]
    block_size: int = int(sys.argv[2])
    limit: int = int(sys.argv[3])
    sample: int = int(sys.argv[4])
    fd: int = os.open(path, 0 | 32768)
    total: int = 0
    off: int = 0
    h: u64 = FNV_OFF
    t0: float = time.perf_counter()

    while total < limit:
        want: int = block_size
        if limit - total < want:
            want = limit - total
        b: bytes = os.read(fd, want)
        m: int = len(b)
        if m == 0:
            break
        total += m
        if sample != 0:
            start: int = (4096 - off % 4096) % 4096
            i: int = start
            while i < m:
                h = (h ^ cast_u64(b[i])) * FNV_PRIME
                i += 4096
        off += m

    ms: float = (time.perf_counter() - t0) * 1000.0
    os.close(fd)
    print(f"READ_BLOCK bs={block_size} sample={sample} bytes={total} ms={ms:.3f} h={h}")


main()
