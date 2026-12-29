# Pure print-bytes quoting/escape, float-info and recursion-limit decisions for runtime/rt_math.c.
def rt_print_bytes_quote(has_single: int, has_double: int) -> int:
    if has_single != 0 and has_double == 0:
        return 34
    return 39


# 0 raw byte, 1 quote, 2 backslash, 3 newline, 4 carriage return, 5 tab, 6 hex escape.
def rt_print_bytes_action(c: int, quote: int) -> int:
    if c == quote:
        return 1
    if c == 92:
        return 2
    if c == 10:
        return 3
    if c == 13:
        return 4
    if c == 9:
        return 5
    if c >= 32 and c < 127:
        return 0
    return 6


def rt_sys_float_info_i(which: int) -> int:
    if which == 0:
        return 15
    if which == 1:
        return 53
    if which == 2:
        return 1024
    if which == 3:
        return 308
    if which == 4:
        return -1021
    if which == 5:
        return -307
    if which == 6:
        return 2
    return 1


def rt_sys_recursion_limit_ok(n: int) -> int:
    if n < 1:
        return 0
    return 1
