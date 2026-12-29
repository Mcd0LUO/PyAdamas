def rt_dd_parse_all(data: ptr[u8], n: int, buf: ptr[int]) -> int:
    if n <= 0:
        return -1
    pos: int = 0
    used: int = 0
    sp: int = 0
    root: int = -1
    while sp > 0 or root < 0:
        if pos >= n or used >= 64:
            return -1
        idx: int = used
        used = used + 1
        base: int = idx * 4
        c: int = data[pos]
        pos = pos + 1
        kind: int = -1
        cid: int = 0
        if c == 63:
            kind = 0
        elif c == 73:
            kind = 10
            cid = 2
        elif c == 79:
            kind = 10
            cid = 1
        elif c == 70:
            kind = 10
            cid = 3
        elif c == 105:
            kind = 1
        elif c == 115:
            kind = 2
        elif c == 98:
            kind = 3
        elif c == 102:
            kind = 4
        elif c == 111:
            kind = 5
        elif c == 103:
            kind = 6
        elif c == 99:
            neg: int = 0
            if pos < n and data[pos] == 45:
                neg = 1
                pos = pos + 1
            u: u64 = 0
            digits: int = 0
            while pos < n and data[pos] >= 48 and data[pos] <= 57:
                dv: u64 = data[pos] - 48
                u = u * 10 + dv
                pos = pos + 1
                digits = digits + 1
            if digits == 0 or pos >= n or data[pos] != 59:
                return -1
            pos = pos + 1
            kind = 7
            if neg != 0:
                cid = 0 - u
            else:
                cid = u
        elif c == 108:
            kind = 8
        elif c == 100:
            kind = 9
        else:
            return -1
        buf[base] = kind
        buf[base + 1] = cid
        buf[base + 2] = -1
        buf[base + 3] = -1
        if sp > 0:
            sp = sp - 1
            pslot: int = buf[256 + sp]
            buf[pslot] = idx
        elif root < 0:
            root = idx
        else:
            return -1
        if kind == 9:
            if sp + 2 > 72:
                return -1
            buf[256 + sp] = base + 3
            sp = sp + 1
            buf[256 + sp] = base + 2
            sp = sp + 1
        elif kind == 8:
            if sp + 1 > 72:
                return -1
            buf[256 + sp] = base + 2
            sp = sp + 1
    if pos != n:
        return -1
    return used
