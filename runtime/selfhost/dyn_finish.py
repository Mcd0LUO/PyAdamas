# Pure dispatch/cache decisions for runtime/rt_dyn.c.
def rt_dyn_method_shape_ok(flags: int, min_args: int, max_args: int, has_wrapper: int) -> int:
    kind = (flags >> 6) & 3
    if kind != 0:
        return 0
    if (flags & 60) != 0:
        return 0
    if (flags & 3) != 0 and has_wrapper == 0:
        return 0
    if min_args != max_args or max_args > 5:
        return 0
    return 1


def rt_dyn_field_kind(flags: int) -> int:
    return (flags >> 6) & 3


def rt_dyn_field_type(word: int) -> int:
    return (word >> 56) & 255


def rt_dyn_field_off(word: int) -> int:
    return word & 72057594037927935


def rt_dyn_name_ok(n: int) -> int:
    if n < 0 or n >= 255:
        return 0
    return 1


def rt_dyn_site_ok(site: int, max_sites: int) -> int:
    if site < 0 or site >= max_sites:
        return 0
    return 1


def rt_dyn_dunder_slot(cid: int) -> int:
    return cid & 127
