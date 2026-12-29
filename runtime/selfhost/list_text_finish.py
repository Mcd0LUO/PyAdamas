# Text-vector storage decisions for runtime/rt_list_text.c.
def rt_strvec_should_compact(used: int, live: int, length: int) -> int:
    if used < 0 or live < 0 or length < 0:
        return 0
    dead = used - live
    if dead > used // 2 and dead > length:
        return 1
    return 0


# True when append must fall back to the generic list path.
def rt_strvec_append_fallback(enabled: int, elem_kind: int, length: int, has_bits: int) -> int:
    if elem_kind != 5 and (enabled == 0 or elem_kind != 1 or length < 64 or has_bits != 0):
        return 1
    return 0


# True when an existing negative arena word has exactly the new byte size.
def rt_strvec_put_plan(old_word: int, bytes: int) -> int:
    if old_word >= 0 or bytes <= 0:
        return 0
    size = ((old_word >> 32) & 65535) + 1
    if size == bytes:
        return 1
    return 0


# Gate for packed span insertion: enabled, long enough, and fits 16-bit length.
def rt_strvec_push_span_ok(enabled: int, length: int, n: int) -> int:
    if enabled == 0 or length < 64:
        return 0
    if n < 0 or n > 65535:
        return 0
    return 1
