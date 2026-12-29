# Pure dispatch decisions for runtime/rt_core_print.c.
def rt_print_heap_action(kind: int) -> int:
    if kind == 0:
        return 1
    if kind == 16:
        return 2
    if kind == 9:
        return 3
    if kind == 8 or kind == 1 or kind == 4:
        return 4
    if kind == 10:
        return 5
    if kind == 11:
        return 6
    if kind == 40:
        return 7
    return 0


def rt_print_cpy_is_float(kind: int) -> int:
    if kind == 8:
        return 1
    return 0


def rt_print_is_zero(v: int) -> int:
    if v == 0:
        return 1
    return 0


def rt_print_concurrent(concurrent: int) -> int:
    if concurrent != 0:
        return 1
    return 0
