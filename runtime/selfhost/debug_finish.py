# Pure traceback commit policy decisions for runtime/rt_debug.c.
def rt_trace_commit_keep_all(has_hcfa: int, anchored: int, all_outer: int) -> int:
    if has_hcfa == 0:
        return 1
    if anchored == 0 and all_outer == 0:
        return 1
    return 0
