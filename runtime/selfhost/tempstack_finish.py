# Pure temporary-stack cleanup and take-scan decisions for runtime/rt_tempstack.c.
def rt_temp_cleanup_action(mark: int, n: int) -> int:
    if mark == n:
        return 0
    if mark < 0 or mark > n:
        return -1
    return 1


def rt_temp_take_scan(stack: ptr[int], n: int, p: int) -> int:
    if n <= 0:
        return -1
    if stack[n - 1] == p:
        return n - 1
    i: int = n - 2
    while i >= 0:
        if stack[i] == p:
            return i
        i -= 1
    return -1
