# Self-hosted NaN-boxing bit helpers module (Phase 7 Wave 1).
#
# Replaces bootstrap/runtime_selfhost_any_nanbox.c.
# Tags: PTR=0xFFF8, INT=0xFFF9, IMM=0xFFFA.
cimport rt_abi as rt


def _is_int_tag(v: int) -> int:
    vu: u64 = v
    return 1 if ((vu >> 48) & 0xFFFF) == 0xFFF9 else 0


def _untag_int(v: int) -> int:
    return (v << 16) >> 16


def pa_nanbox_encode_none(unused: int) -> int:
    if rt.pa_nanbox_int_tag != 0 and rt.pa_nanbox_imm != 0:
        return (-251658240) << 24  # 0xFFFA000000000000
    return 0


def pa_nanbox_encode_bool(b: int) -> int:
    if rt.pa_nanbox_int_tag != 0 and rt.pa_nanbox_imm != 0:
        base = (-251658240) << 24  # 0xFFFA000000000000
        return base | (2 if b != 0 else 1)
    return 1 if b != 0 else 0


def pa_nanbox_int_lenient(v: int) -> int:
    if rt.pa_nanbox_int_tag != 0 and _is_int_tag(v) != 0:
        return _untag_int(v)
    return v


def pa_nanbox_untag_value(v: int) -> int:
    if _is_int_tag(v) != 0:
        return _untag_int(v)
    return v


def pa_nanbox_tagged_ptr(p: int) -> int:
    pu: u64 = p
    tag: u64 = 0xFFF8
    return (tag << 48) | (pu & 0xFFFFFFFFFFFF)


def pa_nanbox_untag_ptr_raw(w: int) -> int:
    wu: u64 = w
    return wu & 0xFFFFFFFFFFFF


def pa_any_encode_heap(p: int) -> int:
    if rt.pa_nanbox_int_tag != 0:
        return pa_nanbox_tagged_ptr(p)
    return p
