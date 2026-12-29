# Pure NaN-boxing bit-manipulation leaf kernels (runtime/rt_any.c).
# Tags: PTR=0xFFF8 (65528), INT=0xFFF9 (65529), IMM=0xFFFA (65530).
def rt_nb_encode_none(int_tag: int, imm: int) -> int:
    if int_tag != 0 and imm != 0:
        tag: u64 = 65530
        w: u64 = tag << 48
        r: int = w
        return r
    return 0


def rt_nb_encode_bool(b: int, int_tag: int, imm: int) -> int:
    if int_tag == 0 or imm == 0:
        if b != 0:
            return 1
        return 0
    tag: u64 = 65530
    payload: u64 = 1
    if b != 0:
        payload = 2
    w: u64 = (tag << 48) | payload
    r: int = w
    return r


def rt_nb_untag_int(v: u64) -> int:
    mask: u64 = 281474976710655
    u: u64 = v & mask
    sign_bit: u64 = 140737488355328
    if (u & sign_bit) != 0:
        hi: u64 = 65535
        u = u | (hi << 48)
    r: int = u
    return r


def rt_nb_tag_ptr(p: u64) -> u64:
    tag: u64 = 65528
    mask: u64 = 281474976710655
    return (tag << 48) | (p & mask)


def rt_nb_untag_ptr(w: u64) -> u64:
    mask: u64 = 281474976710655
    return w & mask
