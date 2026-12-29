# Pure decimal length/writer helper for PEP 750 Template repr (runtime/rt_templ.c).
def rt_templ_write_u64(v: u64, out: ptr[u8], cap: int) -> int:
    if v == 0:
        if cap > 0:
            out[0] = 48
        return 1
    ten: u64 = 10
    n = 0
    t: u64 = v
    while t > 0:
        t = t // ten
        n += 1
    pos = n - 1
    t = v
    while t > 0:
        d: int = t % ten
        if pos < cap:
            out[pos] = 48 + d
        pos -= 1
        t = t // ten
    return n
