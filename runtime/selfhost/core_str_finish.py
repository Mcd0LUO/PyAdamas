# Pure helpers for runtime/rt_core_str.c static string tables.
def rt_core_str_char_index(c: int) -> int:
    return c & 255


def rt_core_str_small_slot(v: int) -> int:
    if v >= 0:
        return v
    return 1000 + (-v - 1)


def rt_core_str_env_match(s: ptr[u8], n: int, ch: int) -> int:
    if n == 1 and s[0] == ch:
        return 1
    return 0


# uint32 mix used by the astral single-codepoint table.
def rt_core_str_astral_hash(cp: int) -> int:
    h = cp & 4294967295
    h = (h ^ (h >> 16)) & 4294967295
    h = (h * 2146121005) & 4294967295
    h = (h ^ (h >> 15)) & 4294967295
    return h
