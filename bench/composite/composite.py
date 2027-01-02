# Composite mixed workload: integer/float numeric loop, record sorting, string build.

def numeric_kernel(n: int, acc: int) -> int:
    h = acc & 0xffffffff
    x = 1234567
    f = 0.0
    i = 0
    while i < n:
        x = (x * 1103515245 + 12345) & 0x7fffffff
        m = x & 3
        if m == 0:
            h = (h ^ (x >> 2)) & 0xffffffff
        elif m == 1:
            h = (h + x) & 0xffffffff
        else:
            h = (h * 3 + (x & 65535)) & 0xffffffff
        f = f + 1.0 / float((i & 1023) + 1)
        i += 1
    return (h ^ int(f * 1000.0)) & 0xffffffff


def sort_kernel(rounds: int, acc: int) -> int:
    h = acc & 0xffffffff
    seed = 0
    while seed < rounds:
        rows = []
        x = seed
        i = 0
        while i < 500:
            x = (x * 1103515245 + 12345) % 2147483648
            a = x % 1000
            x = (x * 1103515245 + 12345) % 2147483648
            b = x % 1000
            rows.append((a, b, a + b))
            i += 1
        rows.sort()
        i = 0
        while i < 500:
            a, b, c = rows[i]
            h = (h * 31 + a * 1000003 + b * 1009 + c) & 0xffffffff
            i += 1
        seed += 1
    return h


def string_kernel(rounds: int, acc: int) -> int:
    h = acc & 0xffffffff
    total_len = 0
    seed = 0
    while seed < rounds:
        x = seed
        parts = []
        i = 0
        while i < 60:
            x = (x * 1103515245 + 12345) % 2147483648
            parts.append(str(x % 10))
            i += 1
        line = "".join(parts)
        out = []
        i = 0
        while i < 60:
            ch = line[i]
            if ch == "0":
                out.append("_")
            else:
                out.append(ch)
            i += 1
        transformed = "".join(out)
        total_len += 60
        i = 0
        while i < 60:
            h = ((h ^ ord(transformed[i])) * 16777619) & 0xffffffff
            i += 1
        h = ((h ^ 10) * 16777619) & 0xffffffff
        seed += 1
    return (h ^ total_len) & 0xffffffff


def main() -> None:
    h = numeric_kernel(2000000, 2166136261)
    h = sort_kernel(1200, h)
    h = string_kernel(60000, h)
    print(h)


main()
