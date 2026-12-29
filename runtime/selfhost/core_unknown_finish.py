# Pure heap probe range/alignment decisions for runtime/rt_core_unknown.c.
def rt_unknown_probe_ok(addr: int) -> int:
    if addr < 65536:
        return 0
    if (addr & 15) != 0:
        return 0
    return 1
