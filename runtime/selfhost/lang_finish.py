# Pure helpers for runtime/rt_lang.c registries and traceback wrappers.
def rt_lang_name_fits(n: int, limit: int) -> int:
    if n < 0 or n >= limit:
        return 0
    return 1


def rt_lang_method_slot_ok(slot: int) -> int:
    if slot < 0:
        return 0
    return 1


# Offset just past the last '.' before NUL or n bytes; 0 when no dot.
def rt_lang_tail_off(s: ptr[u8], n: int) -> int:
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


def rt_lang_magic_eq(magic: int, want: int) -> int:
    if magic == want:
        return 1
    return 0
