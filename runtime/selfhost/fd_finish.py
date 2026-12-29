# Pure fd range validation for runtime/rt_fd.c.
def rt_wait_fd_valid(fd: int, max_fd: int) -> int:
    if fd < 0 or fd > max_fd:
        return 0
    return 1
