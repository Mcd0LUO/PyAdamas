# chr() codepoint validation: 0..0x10FFFF excluding UTF-16 surrogates.
def rt_chr_valid(c: int) -> int:
    if c < 0 or c > 1114111:
        return 0
    if c >= 55296 and c <= 57343:
        return 0
    return 1


# Text arena spare-region reuse predicate.
def rt_text_park_ok(has_owner: int, capacity: int, has_spare: int, region_on: int) -> int:
    if region_on == 0 or has_owner != 0 or has_spare != 0:
        return 0
    if capacity < 0 or capacity > 65536:
        return 0
    return 1


# Reserve size overflow check: extra must fit in UINT32_MAX - used.
def rt_text_reserve_limit(used: int, extra: int) -> int:
    if used < 0 or extra < 0:
        return 0
    if extra > 4294967295 - used:
        return 0
    return 1


# Arena growth capacity: 1.5x current (4096 initial), at least need, clamped to UINT32_MAX.
def rt_text_grow_cap(has_a: int, cur_cap: int, need: int) -> int:
    if cur_cap < 0 or need < 0:
        return -1
    cap = 4096
    if has_a != 0:
        cap = cur_cap + cur_cap // 2
    if cap < need:
        cap = need
    if cap > 4294967295:
        cap = 4294967295
    return cap
