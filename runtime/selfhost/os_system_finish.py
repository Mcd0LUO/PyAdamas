# Pure environment, urandom and CPU-count decisions for runtime/rt_os_system.c.
def rt_os_urandom_ok(n: int) -> int:
    if n < 0:
        return 0
    return 1


def rt_os_cpu_clamp(n: int) -> int:
    if n <= 0:
        return 1
    return n


def rt_os_env_name_ok(n: int, has_eq: int, c_len: int) -> int:
    if n <= 0:
        return 0
    if has_eq != 0:
        return 0
    if c_len != n:
        return 0
    return 1
