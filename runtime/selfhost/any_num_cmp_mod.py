# Self-hosted dynamic numeric comparison, arithmetic, boxing and decode module
# (Phase 7 Wave 4).
#
# Replaces bootstrap/runtime_selfhost_any_num_cmp.c (30 exports). PyAdamas
# functions return one register, so the four PaAnyPair-returning *_t entries
# keep tiny C wrappers in bootstrap/runtime_selfhost_any_finish.c; the helper
# exports here write the tag through an out pointer instead.
# RC kinds: STR=0, LIST=1, DICT=4, INSTANCE=5, CPYFLOAT=8, BIGINT=9,
# JSONNULL=10, JSONBOOL=11, ANYINT=40.
cimport rt_abi as rt


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _wr64(addr: int, v: int) -> None:
    p: ptr[int] = addr
    p[0] = v


def _rd32(addr: int) -> int:
    p: ptr[i32] = addr
    v: int = p[0]
    return v


def _wr32(addr: int, v: int) -> None:
    p: ptr[i32] = addr
    p[0] = v


def _rd8(addr: int) -> int:
    p: ptr[u8] = addr
    v: int = p[0]
    return v


def _bits_from_f64(v: float) -> int:
    p: ptr[float] = rt.malloc(8)
    p[0] = v
    b = _rd64(p)
    rt.free(p)
    return b


def _f64_from_bits(bits: int) -> float:
    p: ptr[float] = rt.malloc(8)
    _wr64(p, bits)
    v: float = p[0]
    rt.free(p)
    return v


def _isfinite(x: float) -> int:
    if x <= 1.7976931348623157e308 and x >= -1.7976931348623157e308:
        return 1
    return 0


# ── NaN-boxing / heap probes ─────────────────────────────────────────────────
def _nb_is_ptr(v: int) -> int:
    if rt.pa_nanbox_on == 0 and rt.pa_nanbox_int_tag == 0:
        return 0
    if ((v >> 48) & 65535) == 65528:
        return 1
    return 0


def _nb_is_int(v: int) -> int:
    if rt.pa_nanbox_on == 0 and rt.pa_nanbox_int_tag == 0:
        return 0
    if ((v >> 48) & 65535) == 65529:
        return 1
    return 0


def _nb_is_imm(v: int) -> int:
    if ((v >> 48) & 65535) == 65530:
        return 1
    return 0


def _nb_imm_payload(v: int) -> int:
    return v & 281474976710655


def _nb_untag_ptr(v: int) -> int:
    return v & 281474976710655


def _nb_untag_int(v: int) -> int:
    return (v << 16) >> 16


def _nb_tag_class(w: int) -> int:
    wu: u64 = w
    t: u64 = (wu >> 48) & 65535
    if rt.pa_nanbox_int_tag != 0 and t == 65529:
        return 1
    if rt.pa_nanbox_int_tag != 0 and t == 65530:
        return 2
    if (rt.pa_nanbox_on != 0 or rt.pa_nanbox_int_tag != 0) and t == 65528:
        return 3
    return 0


def _unknown_is_heap(v: int) -> int:
    if rt.pa_any_stats_on != 0:
        rt.pa_stat_unknown_is_heap = rt.pa_stat_unknown_is_heap + 1
    if _nb_is_ptr(v) != 0:
        return 1
    if rt.pa_nanbox_int_tag != 0 and v < 0:
        return 0
    if v >= 0 and v < 65536:
        return 0
    h: ptr = v - 32
    if rt.rc_index_off == 0:
        return rt.rc_index_has(h)
    return rt.pa_unknown_is_heap_slow(v)


def _heap_kind(v: int) -> int:
    return _rd8(v - 32 + 24)


def _gc_pin(p: int) -> None:
    if p != 0:
        rt.pa_rc_inc(p)
        rt.pa_rc_temp(p)


def _gc_unpin(p: int) -> None:
    if p != 0:
        rt.pa_rc_temp_take(p)
        rt.pa_rc_dec(p)


# ── Unknown-domain census ────────────────────────────────────────────────────
def _census(w: int) -> None:
    uw: u64 = w
    hi: u64 = (uw >> 48) & 65535
    if hi >= 65528 and hi <= 65530:
        rt.pa_stat_any_tagged = rt.pa_stat_any_tagged + 1
        return
    if w == 0:
        rt.pa_stat_any_raw_word = rt.pa_stat_any_raw_word + 1
        return
    if _unknown_is_heap(w) != 0:
        rt.pa_stat_any_heap_legacy = rt.pa_stat_any_heap_legacy + 1
        return
    if w > -4294967296 and w < 4294967296:
        rt.pa_stat_any_small_int = rt.pa_stat_any_small_int + 1
        return
    rt.pa_stat_any_raw_word = rt.pa_stat_any_raw_word + 1
    exp: u64 = (uw >> 52) & 2047
    if exp >= 2032:
        rt.pa_stat_any_raw_double_like = rt.pa_stat_any_raw_double_like + 1
        if rt.pa_nanbox_check_on != 0:
            buf: int = rt.malloc(128)
            rt.snprintf_i64(
                buf, 128,
                "[nanbox-check] raw double-like word in unknown domain: 0x%016llx\n",
                w)
            rt.fputs(buf, rt.stderr)
            rt.free(buf)


# ── Decode helpers ───────────────────────────────────────────────────────────
# Kind codes: 0 INT, 1 FLOAT (word holds raw IEEE-754 bits), 2 STR, 3 OTHER,
# 4 BIG (word holds the PyAdamasBig pointer for 2/3/4).
def _kind_of(v: int) -> int:
    if rt.pa_any_stats_on != 0:
        _census(v)
    cls = _nb_tag_class(v)
    if cls == 1 or cls == 2:
        return 0
    if cls == 3:
        hk = _heap_kind(_nb_untag_ptr(v))
        if hk == 9:
            return 4
        if hk == 8:
            return 1
        if hk == 0:
            return 2
        if hk == 40:
            return 0
        return 3
    if _unknown_is_heap(v) == 0:
        return 0
    hk = _heap_kind(v)
    if hk == 40 or hk == 11:
        return 0
    if hk == 9:
        return 4
    if hk == 8:
        return 1
    if hk == 0:
        return 2
    return 3


def _word_of(v: int, kind: int) -> int:
    if kind == 1:
        if _nb_tag_class(v) == 3:
            return _rd64(_nb_untag_ptr(v))
        return _rd64(v)
    if kind == 0:
        cls = _nb_tag_class(v)
        if cls == 1:
            return _nb_untag_int(v)
        if cls == 2:
            p = _nb_imm_payload(v)
            if p == 0:
                return 0
            return p - 1
        if cls == 3:
            return _rd64(_nb_untag_ptr(v))
        if _unknown_is_heap(v) != 0:
            hk = _heap_kind(v)
            if hk == 40 or hk == 11:
                return _rd64(v)
        return v
    if _nb_tag_class(v) == 3:
        return _nb_untag_ptr(v)
    return v


def _dec_typed_kind(v: int, desc: int) -> int:
    if desc == 102:
        return 1
    if _nb_is_ptr(v) != 0:
        v = _nb_untag_ptr(v)
    if desc == 105:
        return 0
    if desc == 115:
        return 2
    if desc == 98:
        return 4
    if desc == 111:
        return 3
    return _kind_of(v)


def _dec_typed_word(v: int, desc: int, kind: int) -> int:
    if desc == 102:
        return v
    if _nb_is_ptr(v) != 0:
        v = _nb_untag_ptr(v)
    if desc == 105:
        if _nb_is_int(v) != 0:
            v = _nb_untag_int(v)
        return v
    if desc == 115 or desc == 98 or desc == 111:
        return v
    return _word_of(v, kind)


def _dec_tag_kind(v: int, tag: int) -> int:
    if tag == 5:
        if v != 0:
            hk = _heap_kind(v)
            if hk == 40 or hk == 11:
                return 0
            if hk == 10:
                return 3
            if hk == 8:
                return 1
            if hk == 9:
                return 4
            if hk == 0:
                return 2
            return 3
        return 3
    if tag == 1 or tag == 7:
        return 0
    if tag == 2 or tag == 3:
        return 1
    if tag == 4 or tag == 10:
        return 2
    if tag == 6:
        return 3
    if tag == 8 or tag == 9 or tag == 11:
        return 3
    if tag == 12:
        return 4
    return _kind_of(v)


def _dec_tag_word(v: int, tag: int, kind: int) -> int:
    if tag == 5:
        if v != 0:
            hk = _heap_kind(v)
            if hk == 40:
                v = _rd64(v)
                tag = 1
            elif hk == 11:
                v = _rd64(v)
                tag = 7
            elif hk == 10:
                v = 0
                tag = 6
    if tag == 1 or tag == 7:
        if _nb_is_int(v) != 0:
            v = _nb_untag_int(v)
        return v
    if tag == 2:
        return v
    if tag == 3:
        return _rd64(v)
    if tag == 5:
        if kind == 1:
            return _rd64(v)
        return v
    if tag == 4 or tag == 10:
        return v
    if tag == 6:
        return 0
    if tag == 8 or tag == 9 or tag == 11:
        return v
    if tag == 12:
        return v
    return _word_of(v, kind)


# ── Boxing / numeric helpers ─────────────────────────────────────────────────
def _float_box(d: float) -> int:
    p: int = rt.rc_alloc(8, 0, 0, 8)
    fp: ptr[float] = p
    fp[0] = d
    return p


def _is_num(kind: int) -> int:
    if kind == 0 or kind == 1 or kind == 4:
        return 1
    return 0


def _num_cmp_i64_f64(i: int, bits_in: int) -> int:
    bits: u64 = bits_in
    exp: u64 = (bits >> 52) & 2047
    frac: u64 = bits & 4503599627370495
    neg: u64 = (bits >> 63) & 1
    if exp == 2047:
        if frac != 0:
            return -2
        if neg != 0:
            return 1
        return -1
    if exp < 1023:
        if i > 0:
            return 1
        if i < 0:
            return -1
        if exp == 0 and frac == 0:
            return 0
        if neg != 0:
            return 1
        return -1
    e: u64 = exp - 1023
    if e >= 63:
        if neg == 0:
            return -1
        if e > 63 or frac != 0:
            return 1
        min_i64: int = -9223372036854775807 - 1
        if i == min_i64:
            return 0
        return 1
    sig: u64 = frac | 4503599627370496
    mag: u64 = 0
    has_frac: u64 = 0
    if e >= 52:
        mag = sig << (e - 52)
    else:
        shift: u64 = 52 - e
        mag = sig >> shift
        one: u64 = 1
        mask: u64 = (one << shift) - 1
        has_frac = sig & mask
    if neg == 0:
        whole: int = mag
        if i < whole:
            return -1
        if i > whole:
            return 1
        if has_frac != 0:
            return -1
        return 0
    whole_neg: int = 0 - mag
    if i < whole_neg:
        return -1
    if i > whole_neg:
        return 1
    if has_frac != 0:
        return 1
    return 0


def _word_bitop(op: int, a: int, b: int) -> int:
    ua: u64 = a
    ub: u64 = b
    n: u64 = ub & 63
    if op == 0:
        return a & b
    if op == 1:
        return a | b
    if op == 2:
        return a ^ b
    if op == 4:
        shl_r: u64 = ua << n
        return shl_r
    if op == 5:
        if a >= 0:
            shr_p: u64 = ua >> n
            return shr_p
        na: u64 = ~ua
        shr_n: u64 = ~(na >> n)
        return shr_n
    return 0


def _int_floordiv_ok(a: int, b: int) -> int:
    if b == 0:
        return -1
    min_i64: int = -9223372036854775807 - 1
    if a == min_i64 and b == -1:
        return -2
    return 0


def _arith_use_float(op: int, ka: int, kb: int) -> int:
    if op == 3 or ka == 1 or kb == 1:
        return 1
    return 0


def _encode_int_word(v: int, on: int, int_tag_on: int) -> int:
    if on == 0 or int_tag_on == 0 or v == 0:
        uv: u64 = v
        return uv
    lo: int = -140737488355328
    hi: int = 140737488355328
    if v >= lo and v < hi:
        tag: u64 = 65529
        payload: u64 = v
        return (tag << 48) | (payload & 281474976710655)
    uv2: u64 = v
    return uv2


def _nanbox_tagged_ptr(p: int) -> int:
    pu: u64 = p
    tag: u64 = 0xFFF8
    return (tag << 48) | (pu & 0xFFFFFFFFFFFF)


def _int_floordiv(a: int, b: int) -> int:
    st = _int_floordiv_ok(a, b)
    if st == -1:
        rt.pa_panic_div0()
        return 0
    if st == -2:
        rt.pa_panic_overflow()
        return 0
    return a // b


def _int_mod(a: int, b: int) -> int:
    st = _int_floordiv_ok(a, b)
    if st == -1:
        rt.pa_panic_div0()
        return 0
    if st == -2:
        return 0
    return a % b


def _reuse_float_box_untagged(v: int, d: float) -> int:
    if rt.pa_rc_stats_on_fast != 0 or rt.gc_sweeping != 0:
        return 0
    if _unknown_is_heap(v) == 0:
        return 0
    if _heap_kind(v) != 8:
        return 0
    if _rd32(v - 32 + 16) != 1:
        return 0
    fp: ptr[float] = v
    fp[0] = d
    _wr32(v - 32 + 16, 2)
    return v


def _reuse_float_box(v: int, tag: int, d: float, reuse_ok: int) -> int:
    if reuse_ok == 0 or tag != 3:
        return 0
    if rt.pa_rc_stats_on_fast != 0 or rt.gc_sweeping != 0:
        return 0
    if _heap_kind(v) != 8:
        return 0
    if _rd32(v - 32 + 16) != 1:
        return 0
    fp: ptr[float] = v
    fp[0] = d
    _wr32(v - 32 + 16, 2)
    return v


def _big_operand(kind: int, word: int) -> int:
    if kind == 4:
        return word
    b: int = 0
    if kind == 0:
        b = rt.pa_big_from_i64(word)
    else:
        b = rt.pa_big_from_f64(_f64_from_bits(word))
    rt.pa_rc_temp(b)
    return b


def _big_arith_pair(op: int, xk: int, xw: int, yk: int, yw: int, out_tag: int) -> int:
    if _is_num(xk) == 0 or _is_num(yk) == 0:
        rt.pa_raise_c("TypeError", "unsupported operand type(s)")
        return 0
    mark = rt.pa_rc_mark()
    a = _big_operand(xk, xw)
    b = _big_operand(yk, yw)
    r = 0
    if op == 0:
        r = rt.pa_big_add(a, b)
    elif op == 1:
        r = rt.pa_big_sub(a, b)
    elif op == 2:
        r = rt.pa_big_mul(a, b)
    elif op == 4:
        r = rt.pa_big_floordiv(a, b)
    elif op == 5:
        r = rt.pa_big_mod(a, b)
    elif op == 3:
        d = rt.pa_big_truediv(a, b)
        rt.pa_rc_cleanup(mark)
        if out_tag != 0:
            _wr64(out_tag, 3)
        return _float_box(d)
    else:
        rt.pa_raise_c("TypeError", "unsupported big arithmetic operation")
    rt.pa_rc_cleanup(mark)
    if out_tag != 0:
        _wr64(out_tag, 12)
    return r


def _numeric_compare(xk: int, xw: int, yk: int, yw: int) -> int:
    if xk == 4:
        if yk == 4:
            return rt.pa_big_cmp(xw, yw)
        if yk == 1:
            return rt.pa_big_cmp_f64(xw, _f64_from_bits(yw))
        return rt.pa_big_cmp_i64(xw, yw)
    if yk == 4 or (xk == 1 and yk == 0):
        c = _numeric_compare(yk, yw, xk, xw)
        if c == -2:
            return c
        return -c
    if xk == 0 and yk == 0:
        if xw > yw:
            return 1
        if xw < yw:
            return -1
        return 0
    if xk == 0:
        return pa_num_cmp_i64_f64(xw, _f64_from_bits(yw))
    xf = _f64_from_bits(xw)
    yf = _f64_from_bits(yw)
    if xf != xf or yf != yf:
        return -2
    if xf > yf:
        return 1
    if xf < yf:
        return -1
    return 0


def _cmp_result(op: int, c: int) -> int:
    eq = 0
    lt = 0
    gt = 0
    if c == 0:
        eq = 1
    elif c == -1:
        lt = 1
    elif c == 1:
        gt = 1
    if op == 0:
        return eq
    if op == 1:
        return 1 - eq
    if op == 2:
        return lt
    if op == 3:
        return lt | eq
    if op == 4:
        return gt
    if op == 5:
        return gt | eq
    return 0


def _unknown_eq(a: int, b: int, depth: int) -> int:
    if a == b:
        return 1
    abox = 0
    bbox = 0
    av = 0
    bv = 0
    x = a
    if _nb_is_ptr(x) != 0:
        x = _nb_untag_ptr(x)
    if _unknown_is_heap(x) != 0:
        hk = _heap_kind(x)
        if hk == 40 or hk == 11:
            abox = 1
            av = _rd64(x)
    y = b
    if _nb_is_ptr(y) != 0:
        y = _nb_untag_ptr(y)
    if _unknown_is_heap(y) != 0:
        hk2 = _heap_kind(y)
        if hk2 == 40 or hk2 == 11:
            bbox = 1
            bv = _rd64(y)
    if abox != 0 or bbox != 0:
        if abox != 0 and bbox != 0:
            return 1 if av == bv else 0
        if abox != 0:
            if _unknown_is_heap(b) == 0 and _nb_is_int(b) == 0 and av == b:
                return 1
            return 0
        if _unknown_is_heap(a) == 0 and _nb_is_int(a) == 0 and bv == a:
            return 1
        return 0
    if _unknown_is_heap(a) == 0:
        return 0
    if _unknown_is_heap(b) == 0:
        return 0
    if _nb_is_ptr(a) != 0:
        a = _nb_untag_ptr(a)
    if _nb_is_ptr(b) != 0:
        b = _nb_untag_ptr(b)
    hka = _heap_kind(a)
    hkb = _heap_kind(b)
    if hka == 5 and hkb == 5:
        fn = rt.pa_instance_dunder_fn(a, 0)
        if fn != 0:
            return 1 if rt.pa_call_fn2(fn, a, b) != 0 else 0
        return 0
    if hka == 0 and hkb == 0:
        return 1 if rt.pa_str_eq(a, b) != 0 else 0
    if hka == 40 or hkb == 40:
        av2 = a
        bv2 = b
        if hka == 40:
            av2 = _rd64(a)
        if hkb == 40:
            bv2 = _rd64(b)
        if (hka == 40 or _unknown_is_heap(a) == 0) and (hkb == 40 or _unknown_is_heap(b) == 0):
            return 1 if av2 == bv2 else 0
        return rt.unknown_kind_value_eq(a, b, depth)
    if hka == 9 and hkb == 9:
        return 1 if rt.pa_big_cmp(a, b) == 0 else 0
    if hka == 1 and hkb == 1:
        return rt.unknown_kind_value_eq(a, b, depth)
    return 0


def _any_compare(op: int, a: int, b: int, xk: int, xw: int, yk: int, yw: int) -> int:
    c = -2
    if _is_num(xk) != 0 and _is_num(yk) != 0:
        c = _numeric_compare(xk, xw, yk, yw)
    elif xk == 2 and yk == 2:
        sc = rt.pa_str_cmp(xw, yw)
        if sc < 0:
            c = -1
        elif sc > 0:
            c = 1
        else:
            c = 0
    elif op == 0 or op == 1:
        if _unknown_eq(a, b, 0) != 0:
            c = 0
        else:
            c = -2
    else:
        fa = rt.pa_instance_dunder_fn(a, 1)
        fb = rt.pa_instance_dunder_fn(b, 1)
        if fa == 0 and fb == 0:
            rt.pa_raise_c("TypeError", "unsupported comparison between different types")
        if fa != 0:
            if rt.pa_call_fn2(fa, a, b) != 0:
                c = -1
        if c == -2 and fb != 0:
            if rt.pa_call_fn2(fb, b, a) != 0:
                c = 1
        if c == -2:
            if _unknown_eq(a, b, 0) != 0:
                c = 0
            else:
                c = 1
    return _cmp_result(op, c)


def _big_binary_pair(op: int, a: int, b: int, xk: int, xw: int, yk: int, yw: int,
                     u64_a: int, u64_b: int, out_tag: int) -> int:
    if xk != 4 and yk != 4:
        r = 0
        if op == 3:
            r = rt.pa_pow_i64(a, b)
        else:
            r = _word_bitop(op, a, b)
        if op > 5 or op < 0:
            rt.panic_c("invalid dynamic bit operator")
        if out_tag != 0:
            _wr64(out_tag, 1)
        return r
    if _is_num(xk) == 0 or _is_num(yk) == 0 or (op != 3 and (xk == 1 or yk == 1)):
        rt.pa_raise_c("TypeError", "unsupported operand type(s)")
        return 0
    mark = rt.pa_rc_mark()
    p = 0
    if u64_a != 0:
        p = rt.pa_big_from_u64(a)
        rt.pa_rc_temp(p)
    else:
        p = _big_operand(xk, xw)
    q = 0
    if u64_b != 0:
        q = rt.pa_big_from_u64(b)
        rt.pa_rc_temp(q)
    else:
        q = _big_operand(yk, yw)
    r2 = 0
    if op == 0:
        r2 = rt.pa_big_and(p, q)
    elif op == 1:
        r2 = rt.pa_big_or(p, q)
    elif op == 2:
        r2 = rt.pa_big_xor(p, q)
    elif op == 3:
        r2 = rt.pa_big_pow(p, q)
    elif op == 4:
        r2 = rt.pa_big_lshift(p, q)
    elif op == 5:
        r2 = rt.pa_big_rshift(p, q)
    else:
        rt.panic_c("invalid dynamic big operator")
    rt.pa_rc_cleanup(mark)
    if out_tag != 0:
        _wr64(out_tag, 12)
    return r2


def _arith_raw(op: int, a: int, b: int, desc_a: int, desc_b: int) -> int:
    xk = _dec_typed_kind(a, desc_a)
    xw = _dec_typed_word(a, desc_a, xk)
    yk = _dec_typed_kind(b, desc_b)
    yw = _dec_typed_word(b, desc_b, yk)
    if xk == 4 or yk == 4:
        return _big_arith_pair(op, xk, xw, yk, yw, 0)
    if xk == 2 or yk == 2:
        if op == 2:
            l_str = xk == 2
            ok = 1
            n = 0
            ow = 0
            okk = 0
            if l_str:
                okk = yk
                ow = yw
            else:
                okk = xk
                ow = xw
            if okk == 0:
                n = ow
            elif okk == 1:
                n = int(_f64_from_bits(ow))
            elif okk == 3 and _unknown_is_heap(ow) == 0:
                n = ow
            else:
                ok = 0
            if ok == 0:
                rt.pa_raise_c("TypeError", "can't multiply sequence by non-int of type 'object'")
                return 0
            if l_str:
                return rt.pa_str_repeat(xw, n)
            return rt.pa_str_repeat(yw, n)
        if op != 0 or xk != 2 or yk != 2:
            rt.pa_raise_c("TypeError", "unsupported operand type(s) for str")
            return 0
        return rt.pa_str_concat(xw, yw)
    if not ((xk == 0 or xk == 1) and (yk == 0 or yk == 1)):
        rt.pa_raise_c("TypeError", "unsupported operand type(s)")
        return 0
    if _arith_use_float(op, xk, yk) == 0:
        if op == 0:
            return xw + yw
        if op == 1:
            return xw - yw
        if op == 2:
            return xw * yw
        if op == 4:
            return _int_floordiv(xw, yw)
        if op == 5:
            return _int_mod(xw, yw)
    da = 0.0
    if xk == 1:
        da = _f64_from_bits(xw)
    else:
        da = float(xw)
    db = 0.0
    if yk == 1:
        db = _f64_from_bits(yw)
    else:
        db = float(yw)
    r = 0.0
    if op == 0:
        r = da + db
    elif op == 1:
        r = da - db
    elif op == 2:
        r = da * db
    elif op == 3:
        if db == 0.0:
            rt.pa_raise_c("ZeroDivisionError", "float division by zero")
            return 0
        r = da / db
    elif op == 4:
        if db == 0.0:
            rt.pa_raise_c("ZeroDivisionError", "float floor division by zero")
            return 0
        r = rt.pa_math_floor_div(da, db)
    elif op == 5:
        if db == 0.0:
            rt.pa_raise_c("ZeroDivisionError", "float modulo")
            return 0
        r = rt.pa_math_float_mod(da, db)
    else:
        return 0
    reused = _reuse_float_box_untagged(a, r)
    if reused == 0:
        reused = _reuse_float_box_untagged(b, r)
    if reused != 0:
        return reused
    return _float_box(r)


# ── Public exports ───────────────────────────────────────────────────────────
def pa_dyn_unbox_f64(w: int) -> float:
    if rt.pa_any_stats_on != 0:
        _census(w)
    if w == 0:
        return 0.0
    if w > 0 and w < 65536:
        return float(w)
    if _unknown_is_heap(w) == 0:
        return float(w)
    if _heap_kind(w) != 8:
        return 0.0
    return _f64_from_bits(_rd64(w))


def pa_any_box_int(v: int) -> int:
    p: int = rt.rc_alloc(8, 0, 0, 40)
    _wr64(p, v)
    return p


def pa_any_int_box_value(v: int, out: int) -> int:
    if _nb_is_ptr(v) != 0:
        v = _nb_untag_ptr(v)
    if _unknown_is_heap(v) == 0:
        return 0
    if _heap_kind(v) != 40:
        return 0
    if out != 0:
        _wr64(out, _rd64(v))
    return 1


def pa_any_intlike_box_value(v: int, out: int) -> int:
    if pa_any_int_box_value(v, out) != 0:
        return 1
    if _unknown_is_heap(v) == 0:
        return 0
    if _heap_kind(v) != 11:
        return 0
    if out != 0:
        _wr64(out, _rd64(v))
    return 1


def pa_any_is_str(v: int) -> int:
    if _kind_of(v) == 2:
        return 1
    return 0


def pa_any_encode_int(v: int) -> int:
    if rt.pa_nanbox_on == 0 or rt.pa_nanbox_int_tag == 0 or v == 0:
        return v
    if rt.pa_unknown_is_heap_slow(v) != 0:
        if _heap_kind(v) == 9:
            return _nanbox_tagged_ptr(v)
        return v
    return _encode_int_word(v, rt.pa_nanbox_on, rt.pa_nanbox_int_tag)


def pa_any_encode_f64(v: float) -> int:
    return rt.pa_any_from_f64(v)


def pa_any_kind_probe(v: int) -> int:
    return _kind_of(v)


def pa_any_is_float(v: int) -> int:
    if _unknown_is_heap(v) == 0:
        return 0
    if _heap_kind(v) == 8:
        return 1
    return 0


def pa_any_is_float_t(v: int, tag: int) -> int:
    if tag == 3 or tag == 2:
        return 1
    if tag == 5:
        if _heap_kind(v) == 8:
            return 1
        return 0
    if tag == 0:
        return pa_any_is_float(v)
    return 0


def pa_nanbox_print_prep(v: int) -> int:
    if rt.pa_nanbox_on == 0:
        return v
    if v == 0:
        rt.pa_print_i64(0)
        return 0
    cls = _nb_tag_class(v)
    if cls == 1:
        rt.pa_print_i64(_nb_untag_int(v))
        return 0
    if cls == 3:
        return _nb_untag_ptr(v)
    if cls == 2:
        p = _nb_imm_payload(v)
        if p == 0:
            rt.pa_print_str(rt.pa_str_from_none())
        else:
            rt.pa_print_str(rt.pa_str_from_bool(1 if p == 2 else 0))
        return 0
    return v


def pa_any_to_f64(v: int) -> float:
    if rt.pa_any_stats_on != 0:
        rt.pa_stat_any_to_f64 = rt.pa_stat_any_to_f64 + 1
    k = _kind_of(v)
    if k == 1:
        return _f64_from_bits(_word_of(v, 1))
    if k == 0:
        return float(_word_of(v, 0))
    if k == 4:
        return rt.pa_big_to_f64(_word_of(v, 4))
    if k == 2:
        rt.pa_raise_c("TypeError", "must be real number, not str")
        return 0.0
    if k == 3:
        buf: int = rt.malloc(8)
        ok: int = rt.pa_dyn_call_float(_word_of(v, 3), buf)
        if ok != 0:
            fp: ptr[float] = buf
            dv: float = fp[0]
            rt.free(buf)
            return dv
        rt.free(buf)
    rt.pa_raise_c("TypeError", "must be real number, not object")
    return 0.0


def pa_any_to_f64_t(v: int, tag: int) -> float:
    k = _dec_tag_kind(v, tag)
    w = _dec_tag_word(v, tag, k)
    if k == 1:
        return _f64_from_bits(w)
    if k == 0:
        return float(w)
    if k == 4:
        return rt.pa_big_to_f64(w)
    if k == 2:
        rt.pa_raise_c("TypeError", "must be real number, not str")
        return 0.0
    if k == 3:
        buf: int = rt.malloc(8)
        ok: int = rt.pa_dyn_call_float(w, buf)
        if ok != 0:
            fp: ptr[float] = buf
            dv: float = fp[0]
            rt.free(buf)
            return dv
        rt.free(buf)
    rt.pa_raise_c("TypeError", "must be real number, not object")
    return 0.0


def pa_any_to_i64(v: int) -> int:
    k = _kind_of(v)
    if k == 1:
        f = _f64_from_bits(_word_of(v, 1))
        if _isfinite(f) == 0 or f >= 9223372036854775808.0 or f < -9223372036854775808.0:
            rt.pa_int_from_f64_check(f)
        return int(f)
    if k == 0:
        return _word_of(v, 0)
    if k == 4:
        return rt.pa_big_to_i64(_word_of(v, 4))
    if k == 2:
        rt.pa_raise_c("TypeError", "int() argument must be a number, not str")
        return 0
    rt.pa_raise_c("TypeError", "int() argument must be a number, not object")
    return 0


def pa_any_to_i64_t(v: int, tag: int) -> int:
    k = _dec_tag_kind(v, tag)
    w = _dec_tag_word(v, tag, k)
    if k == 1:
        f = _f64_from_bits(w)
        if _isfinite(f) == 0 or f >= 9223372036854775808.0 or f < -9223372036854775808.0:
            rt.pa_int_from_f64_check(f)
        return int(f)
    if k == 0:
        return w
    if k == 4:
        return rt.pa_big_to_i64(w)
    if k == 2:
        rt.pa_raise_c("TypeError", "int() argument must be a number, not str")
        return 0
    rt.pa_raise_c("TypeError", "int() argument must be a number, not object")
    return 0


def pa_any_index_i64(v: int) -> int:
    k = _kind_of(v)
    if k == 0:
        return _word_of(v, 0)
    if k == 4:
        return rt.pa_big_to_i64(_word_of(v, 4))
    if k == 1:
        rt.pa_raise_c("TypeError", "indices must be integers or slices, not float")
        return 0
    if k == 2:
        rt.pa_raise_c("TypeError", "indices must be integers or slices, not str")
        return 0
    rt.pa_raise_c("TypeError", "indices must be integers or slices, not object")
    return 0


def pa_any_to_big(v: int) -> int:
    k = _kind_of(v)
    if k == 4:
        b = _word_of(v, 4)
        rt.pa_rc_inc(b)
        return b
    if k == 0:
        return rt.pa_big_from_i64(_word_of(v, 0))
    if k == 1:
        return rt.pa_big_from_f64(_f64_from_bits(_word_of(v, 1)))
    rt.pa_raise_c("TypeError", "cannot convert object to big")
    return 0


def pa_num_cmp_i64_f64(i: int, d: float) -> int:
    return _num_cmp_i64_f64(i, _bits_from_f64(d))


def pa_num_cmp_words(a: int, ka: int, b: int, kb: int) -> int:
    xk = 0
    xw = a
    if ka == 0:
        xk = 0
        xw = a
    elif ka == 4:
        xk = 1
        xw = a
    else:
        xk = _kind_of(a)
        xw = _word_of(a, xk)
    yk = 0
    yw = b
    if kb == 0:
        yk = 0
        yw = b
    elif kb == 4:
        yk = 1
        yw = b
    else:
        yk = _kind_of(b)
        yw = _word_of(b, yk)
    if _is_num(xk) == 0 or _is_num(yk) == 0:
        return -3
    return _numeric_compare(xk, xw, yk, yw)


def pa_num_probe_key(word: int, kind: int, key: int) -> int:
    xk = _kind_of(word)
    xw = _word_of(word, xk)
    if _is_num(xk) == 0:
        return 0
    if kind == 2:
        d = 0.0
        if xk == 1:
            d = _f64_from_bits(xw)
        elif xk == 4:
            buf: int = rt.malloc(8)
            ok = rt.pa_big_exact_f64(xw, buf)
            if ok == 0:
                rt.free(buf)
                return 0
            fp: ptr[float] = buf
            d = fp[0]
            rt.free(buf)
        else:
            d = float(xw)
            if pa_num_cmp_i64_f64(xw, d) != 0:
                return 0
        kp: ptr[float] = key
        kp[0] = d
        return 1
    if xk == 1:
        xf = _f64_from_bits(xw)
        if not (xf >= -9223372036854775808.0 and xf < 9223372036854775808.0):
            return 0
        iv = int(xf)
        _wr64(key, iv)
        if pa_num_cmp_i64_f64(iv, xf) == 0:
            return 1
        return 0
    if xk == 4:
        iv2 = rt.pa_big_to_i64(xw)
        _wr64(key, iv2)
        if rt.pa_big_cmp_i64(xw, iv2) == 0:
            return 1
        return 0
    _wr64(key, xw)
    return 1


def pa_any_arith(op: int, a: int, b: int, desc_a: int, desc_b: int) -> int:
    if rt.pa_nanbox_int_tag != 0 and op <= 2:
        a_int = 1 if (a == 0 or _nb_is_int(a) != 0) else 0
        b_int = 1 if (b == 0 or _nb_is_int(b) != 0) else 0
        if a_int != 0 and b_int != 0:
            x = 0 if a == 0 else _nb_untag_int(a)
            y = 0 if b == 0 else _nb_untag_int(b)
            r = 0
            if op == 0:
                r = x + y
            elif op == 1:
                r = x - y
            else:
                r = x * y
            return pa_any_encode_int(r)
    r2 = _arith_raw(op, a, b, desc_a, desc_b)
    if rt.pa_nanbox_int_tag == 0 or r2 == 0 or rt.pa_unknown_is_heap_slow(r2) != 0:
        return r2
    return pa_any_encode_int(r2)


def pa_any_arith_t_v(op: int, a: int, tag_a: int, b: int, tag_b: int,
                     reuse_ok: int, out_tag: int) -> int:
    # Fast path for small non-negative ints in untyped/int arithmetic (+, -, *):
    # avoids _dec_tag_kind/_unknown_is_heap probes and guarantees no int64 overflow.
    if (rt.pa_nanbox_on == 0 and rt.pa_nanbox_int_tag == 0 and rt.pa_any_stats_on == 0
            and op <= 2 and (tag_a == 0 or tag_a == 1) and (tag_b == 0 or tag_b == 1)
            and a >= 0 and a < 65536 and b >= 0 and b < 65536):
        _wr64(out_tag, 1)
        if op == 0:
            return a + b
        if op == 1:
            return a - b
        return a * b
    xk = _dec_tag_kind(a, tag_a)
    xw = _dec_tag_word(a, tag_a, xk)
    yk = _dec_tag_kind(b, tag_b)
    yw = _dec_tag_word(b, tag_b, yk)
    if xk == 4 or yk == 4:
        return _big_arith_pair(op, xk, xw, yk, yw, out_tag)
    if xk == 2 or yk == 2:
        if op == 2:
            l_str = xk == 2
            ok = 1
            n = 0
            ow = 0
            okk = 0
            if l_str:
                okk = yk
                ow = yw
            else:
                okk = xk
                ow = xw
            if okk == 0:
                n = ow
            elif okk == 1:
                n = int(_f64_from_bits(ow))
            elif okk == 3 and _unknown_is_heap(ow) == 0:
                n = ow
            else:
                ok = 0
            if ok == 0:
                rt.pa_raise_c("TypeError", "can't multiply sequence by non-int of type 'object'")
                return 0
            rp = 0
            if l_str:
                rp = rt.pa_str_repeat(xw, n)
            else:
                rp = rt.pa_str_repeat(yw, n)
            _wr64(out_tag, 4)
            return rp
        if op != 0 or xk != 2 or yk != 2:
            rt.pa_raise_c("TypeError", "unsupported operand type(s) for str")
            return 0
        sp = rt.pa_str_concat(xw, yw)
        _wr64(out_tag, 4)
        return sp
    if not ((xk == 0 or xk == 1) and (yk == 0 or yk == 1)):
        rt.pa_raise_c("TypeError", "unsupported operand type(s)")
        return 0
    if _arith_use_float(op, xk, yk) == 0:
        if op == 0:
            _wr64(out_tag, 1)
            return xw + yw
        if op == 1:
            _wr64(out_tag, 1)
            return xw - yw
        if op == 2:
            _wr64(out_tag, 1)
            return xw * yw
        if op == 4:
            _wr64(out_tag, 1)
            return _int_floordiv(xw, yw)
        if op == 5:
            _wr64(out_tag, 1)
            return _int_mod(xw, yw)
    da = 0.0
    if xk == 1:
        da = _f64_from_bits(xw)
    else:
        da = float(xw)
    db = 0.0
    if yk == 1:
        db = _f64_from_bits(yw)
    else:
        db = float(yw)
    r = 0.0
    if op == 0:
        r = da + db
    elif op == 1:
        r = da - db
    elif op == 2:
        r = da * db
    elif op == 3:
        if db == 0.0:
            rt.pa_raise_c("ZeroDivisionError", "float division by zero")
            return 0
        r = da / db
    elif op == 4:
        if db == 0.0:
            rt.pa_raise_c("ZeroDivisionError", "float floor division by zero")
            return 0
        r = rt.pa_math_floor_div(da, db)
    elif op == 5:
        if db == 0.0:
            rt.pa_raise_c("ZeroDivisionError", "float modulo")
            return 0
        r = rt.pa_math_float_mod(da, db)
    reused = _reuse_float_box(a, tag_a, r, reuse_ok)
    if reused == 0:
        reused = _reuse_float_box(b, tag_b, r, reuse_ok)
    _wr64(out_tag, 3)
    if reused != 0:
        return reused
    return _float_box(r)


def pa_any_neg(v: int, dv: int) -> int:
    k = _dec_typed_kind(v, dv)
    w = _dec_typed_word(v, dv, k)
    if k == 4:
        return rt.pa_big_neg(w)
    if k == 1:
        return _float_box(-_f64_from_bits(w))
    if k == 0:
        return 0 - w
    rt.pa_raise_c("TypeError", "bad operand type for unary -")
    return 0


def pa_any_neg_t_v(v: int, tag: int, reuse_ok: int, out_tag: int) -> int:
    k = _dec_tag_kind(v, tag)
    w = _dec_tag_word(v, tag, k)
    if k == 1:
        d = -_f64_from_bits(w)
        reused = _reuse_float_box(v, tag, d, reuse_ok)
        _wr64(out_tag, 3)
        if reused != 0:
            return reused
        return _float_box(d)
    if k == 4:
        _wr64(out_tag, 12)
        return rt.pa_big_neg(w)
    if k == 0:
        _wr64(out_tag, 1)
        return 0 - w
    rt.pa_raise_c("TypeError", "bad operand type for unary -")
    _wr64(out_tag, 1)
    return 0


def pa_any_cmp(op: int, a: int, b: int, desc_a: int, desc_b: int) -> int:
    xk = _dec_typed_kind(a, desc_a)
    xw = _dec_typed_word(a, desc_a, xk)
    yk = _dec_typed_kind(b, desc_b)
    yw = _dec_typed_word(b, desc_b, yk)
    return _any_compare(op, a, b, xk, xw, yk, yw)


def pa_any_cmp_t(op: int, a: int, tag_a: int, b: int, tag_b: int) -> int:
    xk = _dec_tag_kind(a, tag_a)
    xw = _dec_tag_word(a, tag_a, xk)
    yk = _dec_tag_kind(b, tag_b)
    yw = _dec_tag_word(b, tag_b, yk)
    return _any_compare(op, a, b, xk, xw, yk, yw)


def pa_any_big_binary(op: int, a: int, b: int, da: int, db: int) -> int:
    d1 = 105 if da == 117 else da
    d2 = 105 if db == 117 else db
    xk = _dec_typed_kind(a, d1)
    xw = _dec_typed_word(a, d1, xk)
    yk = _dec_typed_kind(b, d2)
    yw = _dec_typed_word(b, d2, yk)
    ua = 1 if da == 117 else 0
    ub = 1 if db == 117 else 0
    return _big_binary_pair(op, a, b, xk, xw, yk, yw, ua, ub, 0)


def pa_any_big_binary_t_v(op: int, a: int, tag_a: int, b: int, tag_b: int,
                          out_tag: int) -> int:
    ta = 1 if tag_a == -1 else tag_a
    tb = 1 if tag_b == -1 else tag_b
    xk = _dec_tag_kind(a, ta)
    xw = _dec_tag_word(a, ta, xk)
    yk = _dec_tag_kind(b, tb)
    yw = _dec_tag_word(b, tb, yk)
    ua = 1 if tag_a == -1 else 0
    ub = 1 if tag_b == -1 else 0
    return _big_binary_pair(op, a, b, xk, xw, yk, yw, ua, ub, out_tag)


def pa_any_invert(v: int, desc: int) -> int:
    k = _dec_typed_kind(v, desc)
    if k == 4:
        return rt.pa_big_not(_dec_typed_word(v, desc, k))
    return ~v


def pa_any_invert_t_v(v: int, tag: int, out_tag: int) -> int:
    k = _dec_tag_kind(v, tag)
    if k == 4:
        w = _dec_tag_word(v, tag, k)
        _wr64(out_tag, 12)
        return rt.pa_big_not(w)
    _wr64(out_tag, 1)
    return ~v
