# Closure payload byte size: code word, capture count, then one word per cell.
def rt_closure_size(n_caps: int) -> int:
    if n_caps < 0:
        return -1
    return 16 + 8 * n_caps
