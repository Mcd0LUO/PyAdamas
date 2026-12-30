# Non-leaf self-hosted BigInt module replacing:
#   bootstrap/runtime_selfhost_bigint_core.c
#   bootstrap/runtime_selfhost_bigint_ops.c
#   bootstrap/runtime_selfhost_bigint_extra.c  (also eliminates all 4 original_* fallbacks)
#   bootstrap/runtime_selfhost_bigint_finish.c
cimport rt_abi as rt

# PYADAMAS_RC_BIGINT = 9
# BIG_MAX_LIMBS = 1 << 28


def _big_limbs(a: int) -> ptr[u32]:
    p: ptr[u32] = a + 8
    return p


def _big_nd(a: int) -> int:
    p: ptr[int] = a
    return p[0]


def _big_set_nd(a: int, nd: int) -> None:
    p: ptr[int] = a
    p[0] = nd


def _big_len(a: int) -> int:
    nd = _big_nd(a)
    return -nd if nd < 0 else nd


def _big_sign(a: int) -> int:
    nd = _big_nd(a)
    if nd > 0:
        return 1
    if nd < 0:
        return -1
    return 0


def _big_alloc(n: int) -> int:
    if n < 0 or n > 268435456:
        rt.panic_c("big: allocation too large")
    r: int = rt.rc_alloc(8 + n * 4, 0, 0, 9)
    _big_set_nd(r, 0)
    return r


def _big_pin(p: int) -> None:
    if p != 0:
        rt.pa_rc_inc(p)
        rt.pa_rc_temp(p)


def _big_unpin(p: int) -> None:
    if p != 0:
        rt.pa_rc_temp_take(p)
        rt.pa_rc_dec(p)


def _big_strip(d: ptr[u32], n: int) -> int:
    k = n
    while k > 0 and d[k - 1] == 0:
        k -= 1
    return k


def _big_finish_sign(r: int, n: int, sign: int) -> None:
    k = _big_strip(_big_limbs(r), n)
    if k == 0:
        _big_set_nd(r, 0)
    elif sign < 0:
        _big_set_nd(r, -k)
    else:
        _big_set_nd(r, k)


def _big_limbs_buf(n: int) -> ptr[u32]:
    sz = n if n > 0 else 1
    p: ptr[u32] = rt.calloc(sz, 4)
    if p == 0:
        rt.panic_c("out of memory")
    return p


def _big_bitlen_raw(a: ptr[u32], na: int) -> int:
    if na <= 0:
        return 0
    top: u32 = a[na - 1]
    bits = (na - 1) * 32
    while top != 0:
        bits += 1
        top = (top >> 1) & 2147483647
    return bits


def _big_bitlen(a: int) -> int:
    return _big_bitlen_raw(_big_limbs(a), _big_len(a))


def _big_copy(a: int) -> int:
    n = _big_len(a)
    r = _big_alloc(n)
    if n > 0:
        rt.memcpy(_big_limbs(r), _big_limbs(a), n * 4)
    _big_set_nd(r, _big_nd(a))
    return r


def _mag_cmp(a: ptr[u32], na: int, b: ptr[u32], nb: int) -> int:
    if na != nb:
        return -1 if na < nb else 1
    i = na - 1
    while i >= 0:
        va: u32 = a[i]
        vb: u32 = b[i]
        if va != vb:
            return -1 if va < vb else 1
        i -= 1
    return 0


def _mag_add(out: ptr[u32], a: ptr[u32], na: int, b: ptr[u32], nb: int) -> int:
    carry: u64 = 0
    i = 0
    while i < nb:
        va: u64 = a[i]
        vb: u64 = b[i]
        s: u64 = va + vb + carry
        out[i] = s & 4294967295
        carry = (s >> 32) & 4294967295
        i += 1
    while i < na and carry != 0:
        va: u64 = a[i]
        s: u64 = va + carry
        out[i] = s & 4294967295
        carry = (s >> 32) & 4294967295
        i += 1
    while i < na:
        out[i] = a[i]
        i += 1
    return carry


def _mag_sub(out: ptr[u32], a: ptr[u32], na: int, b: ptr[u32], nb: int) -> None:
    borrow = 0
    i = 0
    while i < nb:
        va: int = a[i]
        vb: int = b[i]
        t = va - vb - borrow
        out[i] = t & 4294967295
        borrow = 1 if t < 0 else 0
        i += 1
    while i < na:
        va: int = a[i]
        t = va - borrow
        out[i] = t & 4294967295
        borrow = 1 if t < 0 else 0
        i += 1


def _mag_mul(out: ptr[u32], a: ptr[u32], na: int, b: ptr[u32], nb: int) -> None:
    i = 0
    while i < na:
        ai: u64 = a[i]
        if ai != 0:
            carry: u64 = 0
            j = 0
            while j < nb:
                cur_o: u64 = out[i + j]
                bj: u64 = b[j]
                cur: u64 = cur_o + ai * bj + carry
                out[i + j] = cur & 4294967295
                carry = (cur >> 32) & 4294967295
                j += 1
            out[i + nb] = carry & 4294967295
        i += 1


def _mag_div1(q: ptr[u32], a: ptr[u32], na: int, d: u64) -> u64:
    if d == 0 or na <= 0:
        return 0
    rem: u64 = 0
    i = na - 1
    while i >= 0:
        ai: u64 = a[i]
        cur: u64 = (rem << 32) | ai
        qv: u64 = cur // d
        rem = cur % d
        q[i] = qv & 4294967295
        i -= 1
    return rem


def _mag_lshift_bits(out: ptr[u32], a: ptr[u32], n: int, s: int) -> int:
    if n <= 0 or s < 0 or s >= 32:
        return 0
    if s == 0:
        i = 0
        while i < n:
            out[i] = a[i]
            i += 1
        return 0
    carry: u64 = 0
    i = 0
    while i < n:
        ai: u64 = a[i]
        cur: u64 = (ai << s) | carry
        out[i] = cur & 4294967295
        carry = (cur >> 32) & 4294967295
        i += 1
    return carry & 4294967295


def _mag_rshift_bits(out: ptr[u32], u: ptr[u32], m: int, s: int) -> None:
    if m <= 0 or s < 0 or s >= 32:
        return
    if s == 0:
        i = 0
        while i < m:
            out[i] = u[i]
            i += 1
        return
    mask: u64 = (1 << s) - 1
    rs = 32 - s
    i = m - 1
    while i >= 0:
        lo: u64 = u[i]
        hi: u64 = u[i + 1]
        cur: u64 = ((lo >> s) & 4294967295) | ((hi & mask) << rs)
        out[i] = cur & 4294967295
        i -= 1


def _mag_knuth_step(u: ptr[u32], v: ptr[u32], m: int, j: int) -> u64:
    vm1: u64 = v[m - 1]
    uhi: u64 = u[j + m]
    ulo: u64 = u[j + m - 1]
    num: u64 = (uhi << 32) | ulo
    qhat: u64 = num // vm1
    rhat: u64 = num % vm1
    vm2: u64 = v[m - 2]
    um2: u64 = u[j + m - 2]
    while True:
        too_big = 0
        if qhat > 4294967295:
            too_big = 1
        else:
            lhs: u64 = qhat * vm2
            rhs: u64 = (rhat << 32) | um2
            if lhs > rhs:
                too_big = 1
        if too_big == 0:
            break
        qhat -= 1
        rhat += vm1
        if rhat > 4294967295:
            break
    carry: u64 = 0
    borrow = 0
    i = 0
    while i < m:
        vi: u64 = v[i]
        p: u64 = qhat * vi + carry
        carry = (p >> 32) & 4294967295
        plo: int = p & 4294967295
        ui: int = u[j + i]
        t = ui - plo - borrow
        u[j + i] = t & 4294967295
        borrow = 1 if t < 0 else 0
        i += 1
    utop: int = u[j + m]
    cs: int = carry
    t = utop - cs - borrow
    u[j + m] = t & 4294967295
    if t < 0:
        qhat -= 1
        c: u64 = 0
        i = 0
        while i < m:
            ua: u64 = u[j + i]
            va: u64 = v[i]
            sm: u64 = ua + va + c
            u[j + i] = sm & 4294967295
            c = (sm >> 32) & 4294967295
            i += 1
        ut: u64 = u[j + m]
        u[j + m] = (ut + c) & 4294967295
    return qhat & 4294967295


def _divmod_multi(a: ptr[u32], na: int, b: ptr[u32], nb: int,
                  q: ptr[u32], r: ptr[u32]) -> None:
    if _mag_cmp(a, na, b, nb) < 0:
        if na > 0:
            rt.memcpy(r, a, na * 4)
        return
    if nb == 1:
        dv: u64 = b[0]
        r[0] = _mag_div1(q, a, na, dv) & 4294967295
        return
    s = 0
    top: u32 = b[nb - 1]
    while (top & 0x80000000) == 0:
        top = top << 1
        s += 1
    u = _big_limbs_buf(na + 1)
    v = _big_limbs_buf(nb)
    uc: int = _mag_lshift_bits(u, a, na, s)
    mask32: u64 = 4294967295
    u[na] = uc & mask32
    _mag_lshift_bits(v, b, nb, s)
    j = na - nb
    while j >= 0:
        qj: u64 = _mag_knuth_step(u, v, nb, j)
        q[j] = qj & mask32
        j -= 1
    _mag_rshift_bits(r, u, nb, s)
    rt.free(u)
    rt.free(v)


def _lshift_buf(a: ptr[u32], n: int, k: int, out_n: ptr[int]) -> ptr[u32]:
    limb_sh = k // 32
    bit_sh = k % 32
    rn = n + limb_sh + 1
    r = _big_limbs_buf(rn)
    if n > 0:
        dst: ptr[u32] = r
        base_addr: int = dst
        shifted: ptr[u32] = base_addr + limb_sh * 4
        carry = _mag_lshift_bits(shifted, a, n, bit_sh)
        if carry != 0:
            r[n + limb_sh] = carry & 4294967295
    rn = _big_strip(r, rn)
    out_n[0] = rn
    return r


def _big_low_nonzero(a: ptr[u32], n: int, drop: int) -> int:
    if n <= 0 or drop <= 0:
        return 0
    limb_off = drop >> 5
    bit_off = drop & 31
    i = 0
    while i < limb_off and i < n:
        if a[i] != 0:
            return 1
        i += 1
    if bit_off != 0 and limb_off < n:
        low: u32 = a[limb_off]
        mask: u32 = (1 << bit_off) - 1
        if (low & mask) != 0:
            return 1
    return 0


def _big_top64_sticky(a: ptr[u32], n: int, shift: int) -> u64:
    if n <= 0:
        return 0
    if shift < 0:
        shift = 0
    limb_off = shift >> 5
    bit_off = shift & 31
    top: u64 = 0
    k = 0
    while k < 2:
        idx = limb_off + k
        part: u64 = 0
        if idx < n:
            lo: u64 = a[idx]
            part = (lo >> bit_off) & 4294967295
        if bit_off != 0 and idx + 1 < n:
            hi: u64 = a[idx + 1]
            part = part | (hi << (32 - bit_off))
        top = top | ((part & 4294967295) << (32 * k))
        k += 1
    sticky: u64 = 0
    i = 0
    while i < limb_off and i < n and sticky == 0:
        if a[i] != 0:
            sticky = 1
        i += 1
    if sticky == 0 and bit_off != 0 and limb_off < n:
        low: u32 = a[limb_off]
        mask: u32 = (1 << bit_off) - 1
        if (low & mask) != 0:
            sticky = 1
    return top | sticky


def _big_add_signed(a: int, sa: int, b: int, sb: int) -> int:
    na = _big_len(a)
    nb = _big_len(b)
    ad = _big_limbs(a)
    bd = _big_limbs(b)
    if sa == sb:
        x = ad if na >= nb else bd
        y = bd if na >= nb else ad
        nx = na if na >= nb else nb
        ny = nb if na >= nb else na
        r = _big_alloc(nx + 1)
        rd = _big_limbs(r)
        carry = _mag_add(rd, x, nx, y, ny)
        rd[nx] = carry & 4294967295
        _big_finish_sign(r, nx + 1, sa)
        return r
    c = _mag_cmp(ad, na, bd, nb)
    if c == 0:
        return _big_alloc(0)
    x = ad if c > 0 else bd
    y = bd if c > 0 else ad
    nx = na if c > 0 else nb
    ny = nb if c > 0 else na
    r = _big_alloc(nx)
    _mag_sub(_big_limbs(r), x, nx, y, ny)
    _big_finish_sign(r, nx, sa if c > 0 else sb)
    return r


# ── Core exports (bigint_core) ───────────────────────────────────────────────
def pa_big_cmp(a: int, b: int) -> int:
    sa = _big_sign(a)
    sb = _big_sign(b)
    if sa != sb:
        return -1 if sa < sb else 1
    c = _mag_cmp(_big_limbs(a), _big_len(a), _big_limbs(b), _big_len(b))
    return -c if sa < 0 else c


def pa_big_neg(a: int) -> int:
    n = _big_len(a)
    r = _big_alloc(n)
    if n > 0:
        rt.memcpy(_big_limbs(r), _big_limbs(a), n * 4)
    _big_set_nd(r, -_big_nd(a))
    return r


def pa_big_abs(a: int) -> int:
    if _big_nd(a) >= 0:
        rt.pa_rc_inc(a)
        return a
    return pa_big_neg(a)


def pa_big_add(a: int, b: int) -> int:
    sa = _big_sign(a)
    sb = _big_sign(b)
    if sa == 0:
        rt.pa_rc_inc(b)
        return b
    if sb == 0:
        rt.pa_rc_inc(a)
        return a
    return _big_add_signed(a, sa, b, sb)


def pa_big_sub(a: int, b: int) -> int:
    sa = _big_sign(a)
    sb = -_big_sign(b)
    if sa == 0:
        return pa_big_neg(b)
    if sb == 0:
        rt.pa_rc_inc(a)
        return a
    return _big_add_signed(a, sa, b, sb)


def pa_big_mul(a: int, b: int) -> int:
    na = _big_len(a)
    nb = _big_len(b)
    if na == 0 or nb == 0:
        return _big_alloc(0)
    r = _big_alloc(na + nb)
    rd = _big_limbs(r)
    rt.memset(rd, 0, (na + nb) * 4)
    _mag_mul(rd, _big_limbs(a), na, _big_limbs(b), nb)
    _big_finish_sign(r, na + nb, _big_sign(a) * _big_sign(b))
    return r


# ── Conversions & comparisons (bigint_finish) ────────────────────────────────
def pa_big_from_u64(mag: u64) -> int:
    if mag == 0:
        return _big_alloc(0)
    lo: u64 = mag & 4294967295
    hi: u64 = (mag >> 32) & 4294967295
    n = 2 if hi != 0 else 1
    r = _big_alloc(n)
    rd = _big_limbs(r)
    rd[0] = lo & 4294967295
    if n == 2:
        rd[1] = hi & 4294967295
    _big_set_nd(r, n)
    return r


def pa_big_from_i64(v: int) -> int:
    if v == 0:
        return _big_alloc(0)
    vu: u64 = v
    mag: u64 = (0 - vu) if v < 0 else vu
    r = pa_big_from_u64(mag)
    if v < 0:
        _big_set_nd(r, -_big_nd(r))
    return r


def pa_big_to_i64(a: int) -> int:
    na = _big_len(a)
    if na == 0:
        return 0
    ad = _big_limbs(a)
    v: u64 = ad[0]
    if na >= 2:
        hi: u64 = ad[1]
        v = v | (hi << 32)
    if _big_sign(a) < 0:
        v = 0 - v
    return v


def pa_big_cmp_i64(a: int, b: int) -> int:
    sa = _big_sign(a)
    sb = 1 if b > 0 else (-1 if b < 0 else 0)
    if sa != sb:
        return -1 if sa < sb else 1
    if sa == 0:
        return 0
    na = _big_len(a)
    bu: u64 = b
    mag: u64 = (0 - bu) if b < 0 else bu
    lo: u64 = mag & 4294967295
    hi: u64 = (mag >> 32) & 4294967295
    nb = 2 if hi != 0 else 1
    if na != nb:
        c = -1 if na < nb else 1
    else:
        ad = _big_limbs(a)
        c = 0
        if nb == 2:
            a1: u64 = ad[1]
            if a1 != hi:
                c = -1 if a1 < hi else 1
        if c == 0:
            a0: u64 = ad[0]
            if a0 != lo:
                c = -1 if a0 < lo else 1
    return -c if sa < 0 else c


def pa_big_eq(a: int, b: int) -> int:
    return 1 if pa_big_cmp(a, b) == 0 else 0


def pa_big_truth(a: int) -> int:
    return 1 if _big_nd(a) != 0 else 0


def pa_big_from_f64(d: float) -> int:
    if d != d:
        rt.pa_raise_c("ValueError", "cannot convert float NaN to integer")
    if d > 1.7976931348623157e308 or d < -1.7976931348623157e308:
        rt.pa_raise_c("OverflowError", "cannot convert float infinity to integer")
    sign = -1 if d < 0.0 else 1
    ad = -d if d < 0.0 else d
    if ad < 9223372036854775808.0:
        return pa_big_from_i64(sign * int(ad))
    ep: ptr[i32] = rt.malloc(4)
    m = rt.frexp(ad, ep)
    e: int = ep[0]
    rt.free(ep)
    # Extract 53-bit exact mantissa (fits cleanly in signed i64).
    mant53: u64 = int(m * 9007199254740992.0)
    sh = e - 53
    cap = sh // 32 + 3
    r = _big_alloc(cap)
    rd = _big_limbs(r)
    rt.memset(rd, 0, cap * 4)
    limb_sh = sh // 32
    bit_sh = sh % 32
    w0: u64 = mant53 << bit_sh
    rd[limb_sh] = w0 & 4294967295
    w1: u64 = (w0 >> 32) & 4294967295
    rd[limb_sh + 1] = w1 & 4294967295
    if bit_sh != 0:
        w2: u64 = (mant53 >> (64 - bit_sh)) & 4294967295
        rd[limb_sh + 2] = w2 & 4294967295
    _big_finish_sign(r, cap, sign)
    return r


def pa_big_not(a: int) -> int:
    n = pa_big_neg(a)
    _big_pin(n)
    one = pa_big_from_i64(1)
    _big_pin(one)
    r = pa_big_sub(n, one)
    _big_unpin(one)
    rt.pa_rc_dec(one)
    _big_unpin(n)
    rt.pa_rc_dec(n)
    return r


# ── Divmod, bitwise, shifts, formatting (bigint_ops) ─────────────────────────
def _shift_count(cnt: int) -> int:
    if _big_sign(cnt) < 0:
        rt.pa_raise_c("ValueError", "negative shift count")
    if _big_bitlen(cnt) > 31:
        rt.pa_raise_c("ValueError", "shift count too large")
    return pa_big_to_i64(cnt)


def pa_big_floordiv(a: int, b: int) -> int:
    nb = _big_len(b)
    if nb == 0:
        rt.pa_raise_c("ZeroDivisionError", "integer division or modulo by zero")
    na = _big_len(a)
    if na == 0:
        return _big_alloc(0)
    q = 0
    rem_nz = 0
    if nb > 1:
        qbuf = _big_limbs_buf(na)
        rbuf = _big_limbs_buf(nb)
        _divmod_multi(_big_limbs(a), na, _big_limbs(b), nb, qbuf, rbuf)
        i = 0
        while i < nb:
            if rbuf[i] != 0:
                rem_nz = 1
                break
            i += 1
        rt.free(rbuf)
        q = _big_alloc(na)
        rt.memcpy(_big_limbs(q), qbuf, na * 4)
        rt.free(qbuf)
    else:
        q = _big_alloc(na)
        bd = _big_limbs(b)
        dv: u64 = bd[0]
        rem = _mag_div1(_big_limbs(q), _big_limbs(a), na, dv)
        rem_nz = 1 if rem != 0 else 0
    _big_finish_sign(q, na, 1)
    sign = _big_sign(a) * _big_sign(b)
    if rem_nz != 0 and sign < 0:
        _big_pin(q)
        one = pa_big_from_i64(1)
        _big_pin(one)
        q1 = pa_big_add(q, one)
        _big_unpin(one)
        rt.pa_rc_dec(one)
        _big_unpin(q)
        rt.pa_rc_dec(q)
        q = q1
        sign = -1
    qn = _big_len(q)
    _big_set_nd(q, 0 if qn == 0 else (-qn if sign < 0 else qn))
    return q


def pa_big_mod(a: int, b: int) -> int:
    nb = _big_len(b)
    if nb == 0:
        rt.pa_raise_c("ZeroDivisionError", "integer division or modulo by zero")
    na = _big_len(a)
    if na == 0:
        return _big_alloc(0)
    r = 0
    if nb > 1:
        qtmp = _big_limbs_buf(na)
        rbuf = _big_limbs_buf(nb)
        _divmod_multi(_big_limbs(a), na, _big_limbs(b), nb, qtmp, rbuf)
        rt.free(qtmp)
        r = _big_alloc(nb)
        rt.memcpy(_big_limbs(r), rbuf, nb * 4)
        rt.free(rbuf)
        _big_finish_sign(r, nb, 1)
        if _big_len(r) == 0:
            return r
    else:
        qtmp = _big_limbs_buf(na)
        bd = _big_limbs(b)
        dv: u64 = bd[0]
        rem = _mag_div1(qtmp, _big_limbs(a), na, dv)
        rt.free(qtmp)
        if rem == 0:
            return _big_alloc(0)
        r = pa_big_from_u64(rem)
    sa = _big_sign(a)
    sb = _big_sign(b)
    if sa != sb:
        rnd = _big_nd(r)
        _big_set_nd(r, -rnd if sa < 0 else rnd)
        _big_pin(r)
        r2 = pa_big_add(r, b)
        _big_unpin(r)
        rt.pa_rc_dec(r)
        return r2
    rnd = _big_nd(r)
    _big_set_nd(r, -rnd if sb < 0 else rnd)
    return r


def _big_bitop(a: int, b: int, op: int) -> int:
    na = _big_len(a)
    nb = _big_len(b)
    sa = 1 if _big_nd(a) < 0 else 0
    sb = 1 if _big_nd(b) < 0 else 0
    n = (na if na > nb else nb) + 1
    out = _big_alloc(n)
    od = _big_limbs(out)
    ad = _big_limbs(a)
    bd = _big_limbs(b)
    sr = (sa & sb) if op == 0 else ((sa | sb) if op == 1 else (sa ^ sb))
    ca: u64 = 1
    cb: u64 = 1
    i = 0
    while i < n:
        xa: u64 = 0
        if sa != 0:
            ma: u64 = 0
            if i < na:
                ma = ad[i]
            va: u64 = (ma ^ 4294967295) + ca
            ca = (va >> 32) & 4294967295
            xa = va & 4294967295
        elif i < na:
            xa = ad[i]
        xb: u64 = 0
        if sb != 0:
            mb: u64 = 0
            if i < nb:
                mb = bd[i]
            vb: u64 = (mb ^ 4294967295) + cb
            cb = (vb >> 32) & 4294967295
            xb = vb & 4294967295
        elif i < nb:
            xb = bd[i]
        rv: u64 = (xa & xb) if op == 0 else ((xa | xb) if op == 1 else (xa ^ xb))
        od[i] = rv & 4294967295
        i += 1
    if sr != 0:
        carry: u64 = 1
        i = 0
        while i < n:
            cur: u64 = od[i]
            vv: u64 = (cur ^ 4294967295) + carry
            carry = (vv >> 32) & 4294967295
            od[i] = vv & 4294967295
            i += 1
    k = _big_strip(od, n)
    _big_set_nd(out, 0 if k == 0 else (-k if sr != 0 else k))
    return out


def pa_big_and(a: int, b: int) -> int:
    return _big_bitop(a, b, 0)


def pa_big_or(a: int, b: int) -> int:
    return _big_bitop(a, b, 1)


def pa_big_xor(a: int, b: int) -> int:
    return _big_bitop(a, b, 2)


def pa_big_lshift(a: int, cnt: int) -> int:
    k = _shift_count(cnt)
    na = _big_len(a)
    if na == 0 or k == 0:
        rt.pa_rc_inc(a)
        return a
    limb_sh = k // 32
    bit_sh = k % 32
    n = na + limb_sh + 1
    r = _big_alloc(n)
    rd = _big_limbs(r)
    rt.memset(rd, 0, n * 4)
    ad = _big_limbs(a)
    carry: u64 = 0
    i = 0
    while i < na:
        ai: u64 = ad[i]
        cur: u64 = (ai << bit_sh) | carry
        rd[i + limb_sh] = cur & 4294967295
        if bit_sh != 0:
            carry = (cur >> 32) & 4294967295
        else:
            carry = 0
        i += 1
    if carry != 0:
        rd[na + limb_sh] = carry & 4294967295
    _big_finish_sign(r, n, -1 if _big_nd(a) < 0 else 1)
    return r


def pa_big_rshift(a: int, cnt: int) -> int:
    k = _shift_count(cnt)
    na = _big_len(a)
    if na == 0 or k == 0:
        rt.pa_rc_inc(a)
        return a
    limb_sh = k // 32
    bit_sh = k % 32
    if limb_sh >= na:
        return pa_big_from_i64(-1 if _big_nd(a) < 0 else 0)
    n = na - limb_sh
    r = _big_alloc(n)
    rd = _big_limbs(r)
    ad = _big_limbs(a)
    i = 0
    while i < n:
        lo: u64 = ad[i + limb_sh]
        cur: u64 = (lo >> bit_sh) & 4294967295
        if bit_sh != 0 and i + limb_sh + 1 < na:
            hi: u64 = ad[i + limb_sh + 1]
            cur = cur | (hi << (32 - bit_sh))
        rd[i] = cur & 4294967295
        i += 1
    sticky = _big_low_nonzero(ad, na, k)
    rn = _big_strip(rd, n)
    _big_set_nd(r, rn)
    if _big_nd(a) < 0:
        if sticky != 0:
            _big_pin(r)
            one = pa_big_from_i64(1)
            _big_pin(one)
            r2 = pa_big_add(r, one)
            _big_unpin(one)
            rt.pa_rc_dec(one)
            _big_unpin(r)
            rt.pa_rc_dec(r)
            _big_set_nd(r2, -_big_len(r2))
            return r2
        _big_set_nd(r, -rn)
    return r


def pa_big_pow(a: int, b: int) -> int:
    if _big_sign(b) < 0:
        if _big_len(a) == 0:
            rt.pa_raise_c("ZeroDivisionError", "0.0 cannot be raised to a negative power")
        rt.pa_raise_c("ValueError", "big ** negative exponent is not supported (CPython returns float)")
    if _big_bitlen(b) > 31:
        rt.pa_raise_c("ValueError", "big exponent too large")
    e = pa_big_to_i64(b)
    acc = pa_big_from_i64(1)
    _big_pin(acc)
    base = a
    rt.pa_rc_inc(base)
    _big_pin(base)
    while e > 0:
        if (e & 1) != 0:
            t = pa_big_mul(acc, base)
            _big_unpin(acc)
            rt.pa_rc_dec(acc)
            acc = t
            _big_pin(acc)
        e = e >> 1
        if e > 0:
            t = pa_big_mul(base, base)
            _big_unpin(base)
            rt.pa_rc_dec(base)
            base = t
            _big_pin(base)
    _big_unpin(base)
    rt.pa_rc_dec(base)
    _big_unpin(acc)
    return acc


def pa_big_pow_mod(base: int, exp: int, mod: int) -> int:
    if _big_len(mod) == 0:
        rt.pa_raise_c("ValueError", "pow() 3rd argument cannot be 0")
    if _big_sign(exp) < 0:
        rt.pa_raise_c(
            "ValueError",
            "pow() with negative exponent and modulus is not supported "
            "(CPython 3.8+ computes the modular inverse)")
    m = _big_copy(mod)
    _big_set_nd(m, _big_len(mod))
    _big_pin(m)
    b = pa_big_mod(base, m)
    _big_pin(b)
    one = pa_big_from_i64(1)
    _big_pin(one)
    acc = pa_big_mod(one, m)
    _big_pin(acc)
    bits = _big_bitlen(exp) if _big_len(exp) > 0 else 0
    ed = _big_limbs(exp)
    i = bits - 1
    while i >= 0:
        sq = pa_big_mul(acc, acc)
        _big_pin(sq)
        red = pa_big_mod(sq, m)
        _big_unpin(sq)
        rt.pa_rc_dec(sq)
        _big_unpin(acc)
        rt.pa_rc_dec(acc)
        acc = red
        _big_pin(acc)
        w: u64 = ed[i >> 5]
        if ((w >> (i & 31)) & 1) != 0:
            mul = pa_big_mul(acc, b)
            _big_pin(mul)
            red2 = pa_big_mod(mul, m)
            _big_unpin(mul)
            rt.pa_rc_dec(mul)
            _big_unpin(acc)
            rt.pa_rc_dec(acc)
            acc = red2
            _big_pin(acc)
        i -= 1
    if _big_sign(mod) < 0 and _big_len(acc) != 0:
        neg = pa_big_sub(acc, m)
        _big_unpin(acc)
        rt.pa_rc_dec(acc)
        acc = neg
        _big_pin(acc)
    _big_unpin(b)
    rt.pa_rc_dec(b)
    _big_unpin(one)
    rt.pa_rc_dec(one)
    _big_unpin(m)
    rt.pa_rc_dec(m)
    _big_unpin(acc)
    return acc


def _big_pow10(k: int) -> int:
    acc = pa_big_from_i64(1)
    _big_pin(acc)
    base = pa_big_from_i64(10)
    _big_pin(base)
    e = k
    while e > 0:
        if (e & 1) != 0:
            t = pa_big_mul(acc, base)
            _big_unpin(acc)
            rt.pa_rc_dec(acc)
            acc = t
            _big_pin(acc)
        e = e >> 1
        if e > 0:
            t = pa_big_mul(base, base)
            _big_unpin(base)
            rt.pa_rc_dec(base)
            base = t
            _big_pin(base)
    _big_unpin(base)
    rt.pa_rc_dec(base)
    _big_unpin(acc)
    return acc


def pa_big_round(a: int, nd: int) -> int:
    if a == 0:
        return pa_big_from_i64(0)
    if nd >= 0:
        return _big_copy(a)
    if nd == -9223372036854775807 - 1 or (-nd) // 10 > _big_len(a):
        return pa_big_from_i64(0)
    k = -nd
    if k > 1000000:
        rt.pa_raise_c("ValueError", "round() ndigits too large")
    d = _big_pow10(k)
    _big_pin(d)
    q = pa_big_floordiv(a, d)
    _big_pin(q)
    r = pa_big_mod(a, d)
    _big_pin(r)
    twice = pa_big_add(r, r)
    _big_pin(twice)
    c = pa_big_cmp(twice, d)
    nq = _big_len(q)
    q0: u64 = 0
    if nq > 0:
        ql: ptr[u32] = _big_limbs(q)
        q0 = ql[0]
    bump = 1 if (c > 0 or (c == 0 and (q0 & 1) != 0)) else 0
    _big_unpin(twice)
    rt.pa_rc_dec(twice)
    if bump != 0:
        one = pa_big_from_i64(1)
        _big_pin(one)
        q1 = pa_big_add(q, one)
        _big_unpin(one)
        rt.pa_rc_dec(one)
        _big_unpin(q)
        rt.pa_rc_dec(q)
        q = q1
        _big_pin(q)
    out = pa_big_mul(q, d)
    _big_unpin(q)
    rt.pa_rc_dec(q)
    _big_unpin(r)
    rt.pa_rc_dec(r)
    _big_unpin(d)
    rt.pa_rc_dec(d)
    return out


def pa_big_str(a: int) -> ptr[PaStr]:
    n = _big_len(a)
    if n == 0:
        return rt.pa_char_str(48)
    cap = n * 10 + 2
    buf: ptr[u8] = rt.malloc(cap + 1)
    cur: ptr[u32] = rt.malloc(n * 4)
    if buf == 0 or cur == 0:
        rt.panic_c("out of memory")
    rt.memcpy(cur, _big_limbs(a), n * 4)
    cn = n
    pos = cap
    while cn > 0:
        rem: u64 = _mag_div1(cur, cur, cn, 1000000000)
        cn = _big_strip(cur, cn)
        if cn > 0:
            k = 0
            while k < 9:
                pos -= 1
                buf[pos] = 48 + (rem % 10)
                rem = rem // 10
                k += 1
        else:
            while rem != 0:
                pos -= 1
                buf[pos] = 48 + (rem % 10)
                rem = rem // 10
    if _big_nd(a) < 0:
        pos -= 1
        buf[pos] = 45
    baddr: int = buf
    out = rt.str_new_ascii(baddr + pos, cap - pos)
    rt.free(cur)
    rt.free(buf)
    return out


def pa_big_to_base(a: int, base: int) -> ptr[PaStr]:
    if base == 10:
        return pa_big_str(a)
    if base != 2 and base != 8 and base != 16:
        rt.pa_raise_c("ValueError", "big base conversion supports 2/8/10/16")
    n = _big_len(a)
    if n == 0:
        if base == 16:
            return rt.str_new_ascii_c("0x0", 3)
        if base == 8:
            return rt.str_new_ascii_c("0o0", 3)
        return rt.str_new_ascii_c("0b0", 3)
    bits_per = 4 if base == 16 else (3 if base == 8 else 1)
    ad = _big_limbs(a)
    bl = _big_bitlen_raw(ad, n)
    ndig = (bl + bits_per - 1) // bits_per
    pref = (1 if _big_nd(a) < 0 else 0) + 2
    buf: ptr[u8] = rt.malloc(pref + ndig + 1)
    if buf == 0:
        rt.panic_c("out of memory")
    p = 0
    if _big_nd(a) < 0:
        buf[p] = 45
        p += 1
    buf[p] = 48
    p += 1
    buf[p] = 120 if base == 16 else (111 if base == 8 else 98)
    p += 1
    mask: u64 = (1 << bits_per) - 1
    j = 0
    while j < ndig:
        bitpos = j * bits_per
        idx = bitpos >> 5
        off = bitpos & 31
        w: u64 = 0
        if idx < n:
            ai: u64 = ad[idx]
            w = (ai >> off) & 4294967295
        if off != 0 and idx + 1 < n:
            hi: u64 = ad[idx + 1]
            w = w | (hi << (32 - off))
        v: int = w & mask
        buf[p + ndig - 1 - j] = (48 + v) if v < 10 else (87 + v)
        j += 1
    out = rt.str_new_ascii(buf, pref + ndig)
    rt.free(buf)
    return out


# ── Float conversion & comparison (bigint_extra) ─────────────────────────────
def pa_big_to_f64(a: int) -> float:
    n = _big_len(a)
    if n == 0:
        return 0.0
    sign = _big_sign(a)
    ad = _big_limbs(a)
    mag = 0.0
    if n <= 2:
        v: u64 = ad[0]
        if n == 2:
            hi: u64 = ad[1]
            v = v | (hi << 32)
        mag = float(v)
        if v >= 9223372036854775808:
            # Convert unsigned >= 2^63 via two halves to avoid signed cast.
            mag = float(v >> 1) * 2.0
    else:
        bl = _big_bitlen_raw(ad, n)
        shift = bl - 64
        top: u64 = _big_top64_sticky(ad, n, shift)
        if top >= 9223372036854775808:
            mag = rt.ldexp(float((top >> 1) | (top & 1)), shift + 1)
        else:
            mag = rt.ldexp(float(top), shift)
    if mag > 1.7976931348623157e308 or mag < -1.7976931348623157e308:
        rt.pa_raise_c("OverflowError", "int too large to convert to float")
    return -mag if sign < 0 else mag


def pa_big_exact_f64(a: int, out: ptr[float]) -> int:
    bits = _big_bitlen(a)
    if bits > 1024:
        return 0
    drop = bits - 53
    if drop > 0 and _big_low_nonzero(_big_limbs(a), _big_len(a), drop) != 0:
        return 0
    out[0] = pa_big_to_f64(a)
    return 1


def pa_big_cmp_f64(a: int, d: float) -> int:
    if d != d:
        return -2  # PA_NUM_UNORDERED
    if d > 1.7976931348623157e308:
        return -1
    if d < -1.7976931348623157e308:
        return 1
    sa = _big_sign(a)
    sd = 1 if d > 0.0 else (-1 if d < 0.0 else 0)
    if sa == 0 and sd == 0:
        return 0
    if sa != sd:
        if sa == 0:
            return -1 if sd > 0 else 1
        if sd == 0:
            return 1 if sa > 0 else -1
        return -1 if sa < sd else 1
    ep: ptr[i32] = rt.malloc(4)
    ad_f = -d if d < 0.0 else d
    m = rt.frexp(ad_f, ep)
    e: int = ep[0]
    rt.free(ep)
    # 53-bit exact mantissa (shift by 53 instead of 64 to keep int() in signed i64 range).
    mant: u64 = int(m * 9007199254740992.0)
    na = _big_len(a)
    ad = _big_limbs(a)
    c = 0
    if e >= 53:
        sh = e - 53
        limb_sh = sh // 32
        bit_sh = sh % 32
        rn = limb_sh + 3
        rbuf = _big_limbs_buf(rn)
        lo: u64 = mant << bit_sh
        rbuf[limb_sh] = lo & 4294967295
        rbuf[limb_sh + 1] = (lo >> 32) & 4294967295
        if bit_sh != 0:
            rbuf[limb_sh + 2] = (mant >> (64 - bit_sh)) & 4294967295
        rn = _big_strip(rbuf, rn)
        c = _mag_cmp(ad, na, rbuf, rn)
        rt.free(rbuf)
    else:
        ln_p: ptr[int] = rt.malloc(8)
        l = _lshift_buf(ad, na, 53 - e, ln_p)
        ln = ln_p[0]
        rt.free(ln_p)
        mb = _big_limbs_buf(2)
        mb[0] = mant & 4294967295
        mb[1] = (mant >> 32) & 4294967295
        mn = _big_strip(mb, 2)
        c = _mag_cmp(l, ln, mb, mn)
        rt.free(mb)
        rt.free(l)
    return -c if sa < 0 else c


def pa_big_truediv(a: int, b: int) -> float:
    nb = _big_len(b)
    if nb == 0:
        rt.pa_raise_c("ZeroDivisionError", "division by zero")
    na = _big_len(a)
    sign = _big_sign(a) * _big_sign(b)
    if na == 0:
        return -0.0 if _big_sign(b) < 0 else 0.0
    ad = _big_limbs(a)
    bd = _big_limbs(b)
    abl = _big_bitlen_raw(ad, na)
    bbl = _big_bitlen_raw(bd, nb)
    if abl - bbl < -1075:
        return -0.0 if sign < 0 else 0.0
    if abl - bbl > 1024:
        rt.pa_raise_c("OverflowError", "integer division result too large for a float")
    ln_p: ptr[int] = rt.malloc(8)
    if abl - bbl < -1021:
        as2 = _lshift_buf(ad, na, 1074, ln_p)
        asn2 = ln_p[0]
        q2 = _big_limbs_buf(asn2 if asn2 > 0 else 1)
        r2 = _big_limbs_buf(nb)
        _divmod_multi(as2, asn2, bd, nb, q2, r2)
        qn2 = _big_strip(q2, asn2)
        rn2 = _big_strip(r2, nb)
        cmp_v = -1
        if rn2 > 0:
            rx = _lshift_buf(r2, rn2, 1, ln_p)
            rxn = ln_p[0]
            cmp_v = _mag_cmp(rx, rxn, bd, nb)
            rt.free(rx)
        qv: u64 = 0
        if qn2 > 0:
            qv = q2[0]
        if qn2 > 1:
            hi2: u64 = q2[1]
            qv = qv | (hi2 << 32)
        if cmp_v > 0 or (cmp_v == 0 and (qv & 1) != 0):
            qv += 1
        rt.free(ln_p)
        rt.free(as2)
        rt.free(q2)
        rt.free(r2)
        mag = rt.ldexp(float(qv), -1074)
        return -mag if sign < 0 else mag
    shift = 64 - (abl - bbl)
    sticky = 0
    as_buf: ptr[u32] = 0
    asn = 0
    if shift >= 0:
        as_buf = _lshift_buf(ad, na, shift, ln_p)
        asn = ln_p[0]
    else:
        k = -shift
        limb_sh = k // 32
        bit_sh = k % 32
        sticky = _big_low_nonzero(ad, na, k)
        asn = 0 if limb_sh >= na else na - limb_sh
        as_buf = _big_limbs_buf(asn if asn > 0 else 1)
        i = 0
        while i < asn:
            lo: u64 = ad[i + limb_sh]
            cur: u64 = (lo >> bit_sh) & 4294967295
            if bit_sh != 0 and i + limb_sh + 1 < na:
                hi: u64 = ad[i + limb_sh + 1]
                cur = cur | (hi << (32 - bit_sh))
            as_buf[i] = cur & 4294967295
            i += 1
        asn = _big_strip(as_buf, asn)
    rt.free(ln_p)
    q = _big_limbs_buf(asn if asn > 0 else 1)
    r = _big_limbs_buf(nb)
    _divmod_multi(as_buf, asn, bd, nb, q, r)
    qn = _big_strip(q, asn)
    if sticky == 0:
        i = 0
        while i < nb:
            if r[i] != 0:
                sticky = 1
                break
            i += 1
    e = -shift
    if qn > 2:
        sticky = sticky | (q[0] & 1)
        carry: u64 = 0
        i = qn - 1
        while i >= 0:
            qi: u64 = q[i]
            cur: u64 = (carry << 32) | qi
            q[i] = ((cur >> 1) & 4294967295)
            carry = cur & 1
            i -= 1
        qn = _big_strip(q, qn)
        e += 1
    top: u64 = 0
    if qn > 0:
        top = q[0]
    if qn > 1:
        hi3: u64 = q[1]
        top = top | (hi3 << 32)
    top = top | sticky
    rt.free(as_buf)
    rt.free(q)
    rt.free(r)
    if top >= 9223372036854775808:
        mag = rt.ldexp(float((top >> 1) | (top & 1)), e + 1)
    else:
        mag = rt.ldexp(float(top), e)
    if mag > 1.7976931348623157e308 or mag < -1.7976931348623157e308:
        rt.pa_raise_c("OverflowError", "integer division result too large for a float")
    return -mag if sign < 0 else mag


# ── Text parsing (zero original_* fallback!) ─────────────────────────────────
def _parse_space(c: int) -> int:
    return 1 if (c == 32 or c == 9 or c == 10 or c == 13 or c == 12 or c == 11) else 0


def _digit_val(c: int) -> int:
    if c >= 48 and c <= 57:
        return c - 48
    if c >= 97 and c <= 122:
        return c - 87
    if c >= 65 and c <= 90:
        return c - 55
    return -1


def _big_from_text(s: ptr[u8], n: int, base: int) -> int:
    if base != 0 and (base < 2 or base > 36):
        rt.pa_raise_c("ValueError", "int() base must be >= 2 and <= 36, or 0")
    start = 0
    end = n
    while start < end and _parse_space(s[start]) != 0:
        start += 1
    while start < end and _parse_space(s[end - 1]) != 0:
        end -= 1
    sign = 1
    if start < end:
        c = s[start]
        if c == 43:
            start += 1
        elif c == 45:
            sign = -1
            start += 1
    leading_zero = 1 if (base == 0 and start < end and s[start] == 48) else 0
    if end - start >= 2 and s[start] == 48:
        c1 = s[start + 1]
        prefix = 16 if (c1 == 120 or c1 == 88) else (8 if (c1 == 111 or c1 == 79) else (2 if (c1 == 98 or c1 == 66) else 0))
        if prefix != 0 and (base == 0 or base == prefix):
            base = prefix
            leading_zero = 0
            start += 2
            if start < end and s[start] == 95:
                start += 1
    if base == 0:
        base = 10
    digit = 0
    p = start
    while p < end:
        ch = s[p]
        dv = _digit_val(ch)
        if ch == 95 and digit != 0:
            digit = 0
        elif dv >= 0 and dv < base and (leading_zero == 0 or dv == 0):
            digit = 1
        else:
            rt.pa_raise_c("ValueError", "invalid literal for big()")
        p += 1
    if digit == 0:
        rt.pa_raise_c("ValueError", "invalid literal for big()")
    cap = (end - start) * 6 // 32 + 2
    acc = _big_limbs_buf(cap)
    limbs_n = 0
    p = start
    while p < end:
        ch = s[p]
        if ch != 95:
            mul: u64 = base
            carry: u64 = _digit_val(ch)
            i = 0
            while i < limbs_n:
                ai: u64 = acc[i]
                cur: u64 = ai * mul + carry
                acc[i] = cur & 4294967295
                carry = (cur >> 32) & 4294967295
                i += 1
            while carry != 0:
                if limbs_n >= cap:
                    rt.free(acc)
                    rt.panic_c("big: parse overflow")
                acc[limbs_n] = carry & 4294967295
                limbs_n += 1
                carry = (carry >> 32) & 4294967295
        p += 1
    limbs_n = _big_strip(acc, limbs_n)
    r = _big_alloc(limbs_n)
    if limbs_n > 0:
        rt.memcpy(_big_limbs(r), acc, limbs_n * 4)
    rt.free(acc)
    _big_set_nd(r, 0 if limbs_n == 0 else (-limbs_n if sign < 0 else limbs_n))
    return r


def pa_big_from_str(s: ptr[PaStr], base: int) -> int:
    return _big_from_text(s.data, s.len, base)


def pa_big_from_cstr(s: ptr[u8], base: int) -> int:
    return _big_from_text(s, rt.strlen(s), base)
