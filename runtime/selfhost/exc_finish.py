# Pure NUL-terminated exception name comparison for runtime/rt_exc.c.
def rt_exc_cstr_eq(a: ptr[u8], b: ptr[u8]) -> int:
    i: int = 0
    while a[i] == b[i]:
        if a[i] == 0:
            return 1
        i += 1
    return 0
