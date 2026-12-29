# Pure generator frame magic, dynamic boxing and default-flag kernels for runtime/rt_gen.c.
def rt_gen_magic(kind: int) -> int:
    if kind == 1:
        return 0x434F524F00000001
    if kind == 2:
        return 0x4147454E00000001
    return 0


def rt_gen_is_await_magic(magic: int) -> int:
    if magic == 0x4157414954000001:
        return 1
    return 0


# 0 raw word, 1 float bits, 2 bool, 3 zero int box, 4 none.
def rt_dynamic_scalar_action(v: int, box: int) -> int:
    if box & 16:
        return 4
    if (box & 4) and v == 0:
        return 3
    if box & 8:
        return 2
    if box & 1:
        return 1
    return 0


def rt_next_default_none(box: int) -> int:
    if box & 2:
        return 1
    return 0
