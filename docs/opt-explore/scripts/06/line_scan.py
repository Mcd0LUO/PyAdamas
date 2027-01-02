import os
import sys
import time


def scan_slice(fd: int, limit: int) -> tuple[int, int, int, int]:
    lines: int = 0
    chars: int = 0
    xs: int = 0
    total: int = 0
    rem: bytes = b""
    while total < limit:
        b: bytes = os.read(fd, 1 << 20)
        m: int = len(b)
        if m == 0:
            break
        total += m
        data: bytes = rem + b
        pos: int = 0
        while True:
            nl: int = data.find(b"\n", pos)
            if nl < 0:
                break
            line: bytes = data[pos:nl]
            lines += 1
            chars += len(line)
            xs += line.count(b"x")
            pos = nl + 1
        rem = data[pos:]
    return lines, chars, xs, total


def scan_range(fd: int, limit: int) -> tuple[int, int, int, int]:
    lines: int = 0
    chars: int = 0
    xs: int = 0
    total: int = 0
    rem: bytes = b""
    while total < limit:
        b: bytes = os.read(fd, 1 << 20)
        m: int = len(b)
        if m == 0:
            break
        total += m
        data: bytes = rem + b
        pos: int = 0
        while True:
            nl: int = data.find(b"\n", pos)
            if nl < 0:
                break
            lines += 1
            chars += nl - pos
            xs += data.count(b"x", pos, nl)
            pos = nl + 1
        rem = data[pos:]
    return lines, chars, xs, total


def scan_split(fd: int, limit: int) -> tuple[int, int, int, int]:
    lines: int = 0
    chars: int = 0
    xs: int = 0
    total: int = 0
    rem: bytes = b""
    while total < limit:
        b: bytes = os.read(fd, 1 << 20)
        m: int = len(b)
        if m == 0:
            break
        total += m
        data: bytes = rem + b
        pos: int = 0
        parts: list[bytes] = data.split(b"\n")
        n: int = len(parts) - 1
        i: int = 0
        while i < n:
            line: bytes = parts[i]
            lines += 1
            chars += len(line)
            xs += line.count(b"x")
            i += 1
        if n > 0:
            pos = data.rfind(b"\n") + 1
        rem = data[pos:]
    return lines, chars, xs, total


def scan_block(fd: int, limit: int) -> tuple[int, int, int, int]:
    lines: int = 0
    chars: int = 0
    xs: int = 0
    total: int = 0
    rem: bytes = b""
    while total < limit:
        b: bytes = os.read(fd, 1 << 20)
        m: int = len(b)
        if m == 0:
            break
        total += m
        data: bytes = rem + b
        cut: int = data.rfind(b"\n")
        if cut < 0:
            rem = data
            continue
        end: int = cut + 1
        lines += data.count(b"\n", 0, end)
        chars += end - data.count(b"\n", 0, end)
        xs += data.count(b"x", 0, end)
        rem = data[end:]
    return lines, chars, xs, total


def scan_readline(path: str, limit: int) -> tuple[int, int, int, int]:
    f = open(path, "rb")
    lines: int = 0
    chars: int = 0
    xs: int = 0
    total: int = 0
    while total < limit:
        line: bytes = f.readline()
        m: int = len(line)
        if m == 0:
            break
        total += m
        lines += 1
        chars += m - 1
        xs += line.count(b"x")
    f.close()
    return lines, chars, xs, total


def main() -> None:
    path: str = sys.argv[1]
    mode: str = sys.argv[2]
    limit: int = int(sys.argv[3])
    t0: float = time.perf_counter()
    if mode == "readline":
        r: tuple[int, int, int, int] = scan_readline(path, limit)
    else:
        fd: int = os.open(path, 0 | 32768)
        if mode == "range":
            r = scan_range(fd, limit)
        elif mode == "split":
            r = scan_split(fd, limit)
        elif mode == "block":
            r = scan_block(fd, limit)
        else:
            r = scan_slice(fd, limit)
        os.close(fd)
    ms: float = (time.perf_counter() - t0) * 1000.0
    print(f"LINE mode={mode} bytes={r[3]} lines={r[0]} chars={r[1]} xs={r[2]} ms={ms:.3f}")


main()
