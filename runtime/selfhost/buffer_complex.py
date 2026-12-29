# Pure kernels for scalar buffers (8-byte and 4-byte) and complex arithmetic.
# Caller validates buffer magic, elem_kind, and normalized non-negative index.
def rt_buffer_get_i64(data: ptr[int], i: int) -> int:
    return data[i]


def rt_buffer_set_i64(data: ptr[int], i: int, v: int) -> int:
    data[i] = v
    return 1


def rt_buffer_get_f64(data: ptr[float], i: int) -> float:
    return data[i]


def rt_buffer_set_f64(data: ptr[float], i: int, v: float) -> int:
    data[i] = v
    return 1


def rt_buffer_get_i32(data: ptr[u32], i: int) -> int:
    w: u32 = data[i]
    v: int = w
    if v >= 2147483648:
        return v - 4294967296
    return v


def rt_buffer_get_u32(data: ptr[u32], i: int) -> int:
    w: u32 = data[i]
    v: int = w
    return v


def rt_buffer_set_u32(data: ptr[u32], i: int, v: int) -> int:
    data[i] = v & 4294967295
    return 1


# Complex operations: op 0=add, 1=sub, 2=mul, 3=div, 4=neg, 5=conj; part 0=re, 1=im.
# Expression order matches runtime/rt_complex.c; caller checks divisor == 0.0.
def rt_complex_component(op: int, ar: float, ai: float, br: float, bi: float,
                         part: int) -> float:
    if op == 0:
        return (ar + br) if part == 0 else (ai + bi)
    if op == 1:
        return (ar - br) if part == 0 else (ai - bi)
    if op == 2:
        return (ar * br - ai * bi) if part == 0 else (ar * bi + ai * br)
    if op == 3:
        d = br * br + bi * bi
        return ((ar * br + ai * bi) / d) if part == 0 else ((ai * br - ar * bi) / d)
    if op == 4:
        return (-ar) if part == 0 else (-ai)
    return ar if part == 0 else (-ai)


def rt_complex_eq(ar: float, ai: float, br: float, bi: float) -> int:
    return 1 if (ar == br and ai == bi) else 0


def rt_complex_truth(ar: float, ai: float) -> int:
    return 1 if (ar != 0.0 or ai != 0.0) else 0
