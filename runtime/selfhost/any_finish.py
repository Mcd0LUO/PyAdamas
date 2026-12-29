# Pure cache/flag decisions for runtime/rt_any.c.
def rt_any_fcache_slot(bits: u64) -> int:
    h = bits ^ (bits >> 32)
    h = h * 11400714819323198485
    return (h >> 56) & 255


def rt_any_flag_bool(on: int) -> int:
    if on != 0:
        return 1
    return 0


def rt_any_stats_init_should(done: int) -> int:
    if done != 0:
        return 1
    return 0


# -1 already dumped, 0 mark dumped but skip, 1 print stats.
def rt_any_stats_dump_action(dumped: int, stats_on: int) -> int:
    if dumped != 0:
        return -1
    if stats_on == 0:
        return 0
    return 1
