# Optimised equivalent composite workload:
# numeric loop, 20-bit packed-record 3-pass radix sort, byte-buffer line hash.

def radix_pass(src_l: list[int], dst_l: list[int], cnt: list[int], sh: int) -> None:
    for i in range(128):
        cnt[i] = 0
    for i in range(500):
        d = (src_l[i] >> sh) & 127
        cnt[d] += 1
    s = 0
    for i in range(128):
        c = cnt[i]
        cnt[i] = s
        s += c
    for i in range(500):
        v = src_l[i]
        d = (v >> sh) & 127
        dst_l[cnt[d]] = v
        cnt[d] += 1


def numeric_kernel(n: int, acc: int) -> int:
    h = acc & 0xffffffff
    x = 1234567
    f = 0.0
    for i in range(n):
        x = (x * 1103515245 + 12345) & 0x7fffffff
        m = x & 3
        if m == 0:
            h = (h ^ (x >> 2)) & 0xffffffff
        elif m == 1:
            h = (h + x) & 0xffffffff
        else:
            h = (h * 3 + (x & 65535)) & 0xffffffff
        f = f + 1.0 / ((i & 1023) + 1)
    return (h ^ int(f * 1000.0)) & 0xffffffff


def sort_kernel(rounds: int, acc: int) -> int:
    h = acc & 0xffffffff
    rows = [0] * 500
    tmp = [0] * 500
    cnt = [0] * 128
    for seed in range(rounds):
        x = seed
        for i in range(500):
            x = (x * 1103515245 + 12345) & 0x7fffffff
            q = (x * 274877907) >> 38
            a = x - q * 1000
            x = (x * 1103515245 + 12345) & 0x7fffffff
            q = (x * 274877907) >> 38
            b = x - q * 1000
            rows[i] = (a << 10) | b
        radix_pass(rows, tmp, cnt, 0)
        radix_pass(tmp, rows, cnt, 7)
        radix_pass(rows, tmp, cnt, 14)
        for k in tmp:
            a = k >> 10
            b = k & 1023
            c = a + b
            h = (h * 31 + a * 1000003 + b * 1009 + c) & 0xffffffff
    return h


def string_kernel(rounds: int, acc: int) -> int:
    h = acc & 0xffffffff
    total_len = 0
    buf = [0] * 60
    tbl = [0] * 128
    for i in range(128):
        tbl[i] = i
    tbl[48] = 95
    for seed in range(rounds):
        x = seed
        for i in range(60):
            x = (x * 1103515245 + 12345) & 0x7fffffff
            q = (x * 1717986919) >> 34
            buf[i] = 48 + (x - q * 10)
        total_len += 60
        for b in buf:
            h = ((h ^ tbl[b]) * 16777619) & 0xffffffff
        h = ((h ^ 10) * 16777619) & 0xffffffff
    return (h ^ total_len) & 0xffffffff


def main() -> None:
    h = numeric_kernel(2000000, 2166136261)
    h = sort_kernel(1200, h)
    h = string_kernel(60000, h)
    print(h)


main()
