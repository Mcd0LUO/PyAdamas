# Pure stat mode classification decisions for runtime/rt_os.c.
def rt_os_mode_is_dir(mode: int) -> int:
    if (mode & 61440) == 16384:
        return 1
    return 0


def rt_os_mode_is_reg(mode: int) -> int:
    if (mode & 61440) == 32768:
        return 1
    return 0


def rt_os_mode_is_lnk(mode: int) -> int:
    if (mode & 61440) == 40960:
        return 1
    return 0
