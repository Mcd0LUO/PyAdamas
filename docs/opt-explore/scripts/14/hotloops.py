import math


def a1_mix(n: int) -> int:
    h: int = 2166136261
    x: int = 1234567
    f: float = 0.0
    i: int = 0
    while i < n:
        x = (x * 1103515245 + 12345) & 0x7fffffff
        m: int = x & 3
        if m == 0:
            h = (h ^ (x >> 2)) & 0xFFFFFFFF
        elif m == 1:
            h = (h + x) & 0xFFFFFFFF
        else:
            h = (h * 3 + (x & 65535)) & 0xFFFFFFFF
        f = f + 1.0 / float((i & 1023) + 1)
        i += 1
    return h + int(f)


def a2_fp(n: int) -> float:
    s: float = 0.0
    i: int = 1
    while i <= n:
        d: float = float(i)
        s += math.sqrt(d) / (d + 0.5)
        i += 1
    return s


def b8_utf8(buf: bytes, n: int) -> int:
    i: int = 0
    ascii_: int = 0
    c2: int = 0
    c3: int = 0
    c4: int = 0
    invalid: int = 0
    cp_sum: int = 0
    while i < n:
        b0: int = buf[i]
        if b0 < 0x80:
            ascii_ += 1
            cp_sum += b0
            i += 1
            continue
        if (b0 & 0xE0) == 0xC0 and i + 1 < n and (buf[i + 1] & 0xC0) == 0x80:
            cp: int = ((b0 & 0x1F) << 6) | (buf[i + 1] & 0x3F)
            c2 += 1
            cp_sum += cp
            i += 2
            continue
        if (b0 & 0xF0) == 0xE0 and i + 2 < n and (buf[i + 1] & 0xC0) == 0x80 and (buf[i + 2] & 0xC0) == 0x80:
            cp2: int = ((b0 & 0x0F) << 12) | ((buf[i + 1] & 0x3F) << 6) | (buf[i + 2] & 0x3F)
            c3 += 1
            cp_sum += cp2
            i += 3
            continue
        if (b0 & 0xF8) == 0xF0 and i + 3 < n and (buf[i + 1] & 0xC0) == 0x80 and (buf[i + 2] & 0xC0) == 0x80 and (buf[i + 3] & 0xC0) == 0x80:
            cp3: int = ((b0 & 0x07) << 18) | ((buf[i + 1] & 0x3F) << 12) | ((buf[i + 2] & 0x3F) << 6) | (buf[i + 3] & 0x3F)
            c4 += 1
            cp_sum += cp3
            i += 4
            continue
        invalid += 1
        i += 1
    return cp_sum + ascii_ * 3 + c2 * 5 + c3 * 7 + c4 * 11 + invalid * 13


def str_scan(s: str, n: int) -> int:
    i: int = 0
    c: int = 0
    while i < n:
        ch: str = s[i]
        if ch == "\n":
            c += 1
        i += 1
    return c


def g13_life(w: int, hh: int, gens: int) -> int:
    total: int = w * hh
    grid = buffer_i32(total)
    nxt = buffer_i32(total)
    y: int = 0
    while y < hh:
        xm: int = 0
        ym0: int = y * w
        dn: int = (y + 1) * w
        xi: int = 0
        while xi < w:
            l: int = xi - 1
            r: int = xi + 1
            if l < 0:
                l = w - 1
            if r >= w:
                r = 0
            nn: int = grid[ym0 + l] + grid[ym0 + xi] + grid[ym0 + r]
            nn = nn + grid[ym0 - w + l] + grid[ym0 - w + r]
            nn = nn + grid[dn + l] + grid[dn + xi] + grid[dn + r]
            cur: int = grid[ym0 + xi]
            nv: int = 0
            if cur == 1:
                if nn == 2 or nn == 3:
                    nv = 1
            elif nn == 3:
                nv = 1
            nxt[ym0 + xi] = nv
            xi += 1
        y += 1
    return nxt[0]
