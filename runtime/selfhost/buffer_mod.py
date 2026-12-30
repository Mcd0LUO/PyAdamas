# Non-leaf self-hosted buffer module replacing:
#   bootstrap/runtime_selfhost_buffer_finish.c
#   buffer half of bootstrap/runtime_selfhost_buffer_complex.c
cimport rt_abi as rt

# PYADAMAS_BUFFER_MAGIC = 0x4255464600000001
# PYADAMAS_RC_BUFFER = 12


def buffer_destroy(p: ptr) -> None:
    b: ptr[PaBuffer] = p
    if b.data != 0:
        rt.free(b.data)
    b.data = 0
    b.len = 0


def _elem_size(kind: int) -> int:
    if kind == 1 or kind == 2:
        return 4
    return 8


def _f64_to_i64_bits(v: float) -> int:
    p: ptr[float] = rt.malloc(8)
    p[0] = v
    ip: ptr[int] = p
    b: int = ip[0]
    rt.free(p)
    return b


def _i64_bits_to_f64(b: int) -> float:
    p: ptr[int] = rt.malloc(8)
    p[0] = b
    fp: ptr[float] = p
    v: float = fp[0]
    rt.free(p)
    return v


def _f32_bits_to_f64(bits: u32) -> float:
    # IEEE 754 binary32 -> binary64 exact widening (handles normals, subnormals, inf, NaN, -0.0).
    sign: u64 = (bits >> 31) & 1
    exp: int = (bits >> 23) & 255
    frac: u64 = bits & 8388607
    if exp == 255:
        d_exp: u64 = 2047
        d_frac: u64 = frac << 29
        return _i64_bits_to_f64((sign << 63) | (d_exp << 52) | d_frac)
    if exp == 0:
        if frac == 0:
            return _i64_bits_to_f64(sign << 63)
        # Normalize subnormal
        shift = 0
        f = frac
        while (f & 8388608) == 0:
            f = f << 1
            shift += 1
        f = f & 8388607
        d_exp = 1023 - 126 - shift
        return _i64_bits_to_f64((sign << 63) | (d_exp << 52) | (f << 29))
    d_exp = exp - 127 + 1023
    return _i64_bits_to_f64((sign << 63) | (d_exp << 52) | (frac << 29))


def _f64_to_f32_bits(v: float) -> u32:
    # IEEE 754 binary64 -> binary32 round-to-nearest-even.
    b: u64 = _f64_to_i64_bits(v)
    sign: u64 = (b >> 63) & 1
    exp: int = (b >> 52) & 2047
    frac: u64 = b & 4503599627370495
    if exp == 2047:
        if frac != 0:
            return (sign << 31) | 0x7fc00000 | ((frac >> 29) & 0x7fffff)
        return (sign << 31) | 0x7f800000
    unbiased = exp - 1023
    f_exp = unbiased + 127
    if f_exp >= 255:
        return (sign << 31) | 0x7f800000
    if f_exp <= 0:
        if f_exp < -24:
            return sign << 31
        mant: u64 = frac | 4503599627370496
        shift = 30 - f_exp
        q: u64 = mant >> shift
        rem_mask: u64 = (1 << shift) - 1
        rem: u64 = mant & rem_mask
        half: u64 = 1 << (shift - 1)
        if rem > half or (rem == half and (q & 1) != 0):
            q += 1
        return (sign << 31) | q
    # Normal binary32 with round-to-nearest-even.
    mant = frac >> 29
    rem = frac & 536870911
    if rem > 268435456 or (rem == 268435456 and (mant & 1) != 0):
        mant += 1
        if mant >= 8388608:
            mant = 0
            f_exp += 1
            if f_exp >= 255:
                return (sign << 31) | 0x7f800000
    return (sign << 31) | (f_exp << 23) | mant


def pa_buffer_new(n: int, elem_kind: int) -> ptr[PaBuffer]:
    if n < 0:
        rt.panic_c("negative buffer size")
    es = _elem_size(elem_kind)
    b: ptr[PaBuffer] = rt.rc_alloc(32, 0, 0, 12)
    b.magic = 0x4255464600000001
    b.len = n
    b.elem_kind = elem_kind
    cnt = n if n > 0 else 1
    d = rt.calloc(cnt, es)
    if d == 0:
        rt.panic_c("buffer allocation failed")
    b.data = d
    return b


def pa_buffer_release_data(p: ptr) -> None:
    b: ptr[PaBuffer] = p
    if b != 0 and b.magic == 0x4255464600000001 and b.data != 0:
        rt.free(b.data)
        b.data = 0


def pa_buffer_data(p: ptr) -> ptr:
    b: ptr[PaBuffer] = p
    if b != 0 and b.magic == 0x4255464600000001:
        return b.data
    return 0


def pa_buffer_len(p: ptr) -> int:
    b: ptr[PaBuffer] = p
    if b != 0 and b.magic == 0x4255464600000001:
        return b.len
    return 0


def pa_buffer_elem_kind(p: ptr) -> int:
    b: ptr[PaBuffer] = p
    if b != 0 and b.magic == 0x4255464600000001:
        return b.elem_kind
    return 0


def _buf_check_idx(p: ptr, i: int) -> int:
    b: ptr[PaBuffer] = p
    if b == 0 or b.magic != 0x4255464600000001:
        rt.panic_c("not a buffer")
    idx = i + b.len if i < 0 else i
    if idx < 0 or idx >= b.len:
        rt.panic_c("buffer index out of range")
    return idx


def pa_buffer_get_i64(p: ptr, i: int) -> int:
    idx = _buf_check_idx(p, i)
    b: ptr[PaBuffer] = p
    if b.elem_kind == 1:
        d32: ptr[i32] = b.data
        v: int = d32[idx]
        return v
    if b.elem_kind == 2:
        du32: ptr[u32] = b.data
        return _f64_to_i64_bits(_f32_bits_to_f64(du32[idx]))
    d64: ptr[int] = b.data
    return d64[idx]


def pa_buffer_set_i64(p: ptr, i: int, v: int) -> None:
    idx = _buf_check_idx(p, i)
    b: ptr[PaBuffer] = p
    if b.elem_kind == 1:
        du32: ptr[u32] = b.data
        du32[idx] = v & 4294967295
        return
    if b.elem_kind == 2:
        du32: ptr[u32] = b.data
        du32[idx] = _f64_to_f32_bits(_i64_bits_to_f64(v))
        return
    d64: ptr[int] = b.data
    d64[idx] = v


def pa_buffer_get_f64(p: ptr, i: int) -> float:
    idx = _buf_check_idx(p, i)
    b: ptr[PaBuffer] = p
    if b.elem_kind == 2:
        du32: ptr[u32] = b.data
        return _f32_bits_to_f64(du32[idx])
    if b.elem_kind == 1:
        d32: ptr[i32] = b.data
        v: int = d32[idx]
        return float(v)
    df64: ptr[float] = b.data
    return df64[idx]


def pa_buffer_set_f64(p: ptr, i: int, v: float) -> None:
    idx = _buf_check_idx(p, i)
    b: ptr[PaBuffer] = p
    if b.elem_kind == 2:
        du32: ptr[u32] = b.data
        du32[idx] = _f64_to_f32_bits(v)
        return
    if b.elem_kind == 1:
        du32: ptr[u32] = b.data
        du32[idx] = int(v) & 4294967295
        return
    df64: ptr[float] = b.data
    df64[idx] = v
