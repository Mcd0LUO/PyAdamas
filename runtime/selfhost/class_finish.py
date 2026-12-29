# Pure class/object metadata decisions for runtime/rt_class.c.
def rt_class_size_ok(size: int, min_size: int) -> int:
    if size < min_size:
        return 0
    return 1


def rt_class_slot_valid(slot: int) -> int:
    if slot < 0:
        return 0
    return 1


def rt_class_dunder_slot_ok(which: int) -> int:
    if which < 0 or which > 5:
        return 0
    return 1


def rt_class_name_cap_next(cur_cap: int, cid: int) -> int:
    cap = cur_cap
    if cap <= 0:
        cap = 8
    while cap <= cid:
        cap = cap * 2
    return cap


# Offset just past the last '.' before NUL or n bytes; 0 when no dot.
def rt_class_tail_off(s: ptr[u8], n: int) -> int:
    i = 0
    off = 0
    while i < n:
        c = s[i]
        if c == 0:
            break
        if c == 46:
            off = i + 1
        i += 1
    return off


def rt_class_attr_off_ok(off: int) -> int:
    if off > 0:
        return 1
    return 0


def rt_class_kind_eq(kind: int, want: int) -> int:
    if kind == want:
        return 1
    return 0


def rt_class_exc_len_ok(n: int) -> int:
    if n < 0 or n >= 128:
        return 0
    return 1


def rt_class_mro_len_ok(n: int) -> int:
    if n >= 1:
        return 1
    return 0


def rt_class_reg_ok(cid: int, has_name: int) -> int:
    if cid < 0 or has_name == 0:
        return 0
    return 1
