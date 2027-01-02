# Self-hosted string core, methods, indexing, UTF-8, and strvec split.
#
# Replaces bootstrap/runtime_selfhost_str_core_finish.c,
# bootstrap/runtime_selfhost_str_extra.c,
# bootstrap/runtime_selfhost_str_methods_finish.c, and the string entry points
# of bootstrap/runtime_selfhost_text.c.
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


def _rd32u(addr: int) -> int:
    v = _rd32(addr)
    return v & 4294967295


def _rd8(addr: int) -> int:
    p: ptr[u8] = addr
    v: int = p[0]
    return v


def _wr8(addr: int, v: int) -> None:
    p: ptr[u8] = addr
    p[0] = v


def _gc_pin(p: int) -> None:
    if p != 0:
        rt.pa_rc_inc(p)
        rt.pa_rc_temp(p)


def _gc_unpin(p: int) -> None:
    if p != 0:
        rt.pa_rc_temp_take(p)
        rt.pa_rc_dec(p)


def _is_space(c: int) -> int:
    if c == 32 or c == 9 or c == 10 or c == 13 or c == 11 or c == 12:
        return 1
    return 0


def _is_digit(c: int) -> int:
    if c >= 48 and c <= 57:
        return 1
    return 0


def _is_alpha(c: int) -> int:
    if (c >= 97 and c <= 122) or (c >= 65 and c <= 90):
        return 1
    return 0


def _is_alnum(c: int) -> int:
    if _is_digit(c) != 0 or _is_alpha(c) != 0:
        return 1
    return 0


def _ascii_lower(c: int) -> int:
    if c >= 65 and c <= 90:
        return c + 32
    return c


def _ascii_upper(c: int) -> int:
    if c >= 97 and c <= 122:
        return c - 32
    return c


def _cp_is_letter(cp: int) -> int:
    if cp < 128:
        return _is_alpha(cp)
    if cp == 0xAA or cp == 0xB5 or cp == 0xBA:
        return 1
    if cp >= 0xC0 and cp <= 0xD6:
        return 1
    if cp >= 0xD8 and cp <= 0xF6:
        return 1
    if cp >= 0xF8 and cp <= 0x2FF:
        return 1
    if cp >= 0x370 and cp <= 0x3FF:
        return 1
    if cp >= 0x400 and cp <= 0x52F:
        return 1
    if cp >= 0x531 and cp <= 0x58F:
        return 1
    if cp >= 0x5D0 and cp <= 0x5EA:
        return 1
    if cp >= 0x620 and cp <= 0x64A:
        return 1
    if cp >= 0x900 and cp <= 0x97F:
        return 1
    if cp >= 0xE00 and cp <= 0xE7F:
        return 1
    if cp >= 0x1E00 and cp <= 0x1FFF:
        return 1
    if cp >= 0x3040 and cp <= 0x30FF:
        return 1
    if cp >= 0x3400 and cp <= 0x4DBF:
        return 1
    if cp >= 0x4E00 and cp <= 0x9FFF:
        return 1
    if cp >= 0xAC00 and cp <= 0xD7A3:
        return 1
    if cp >= 0xF900 and cp <= 0xFAFF:
        return 1
    if cp >= 0xFF21 and cp <= 0xFF3A:
        return 1
    if cp >= 0xFF41 and cp <= 0xFF5A:
        return 1
    if cp >= 0x20000 and cp <= 0x2FA1F:
        return 1
    return 0


def _output(n: int) -> int:
    s: int = rt.str_alloc_raw(n)
    rt.pa_rc_temp(s)
    return s


def _publish(s: int, count: int) -> int:
    rt.str_seal_n(s, count)
    rt.pa_rc_temp_take(s)
    return s


def _str_is_view(h: int) -> int:
    marked = _rd8(h + 25)
    size = _rd32u(h + 20)
    if (marked & 64) != 0 and size == 40:
        return 1
    return 0


def _str_index_slot(s: int, create: int) -> int:
    h = s - 32
    rc = _rd32u(h + 16)
    kind = _rd8(h + 24)
    if rc == 2147483648 or kind != 0:
        return 0
    marked = _rd8(h + 25)
    size = _rd32u(h + 20)
    if (marked & 64) != 0:
        if size == 40:
            return h
        if size == 32:
            return 0
        slot: int = rt.pa_str_slab_index(h, create)
        return slot
    if size <= 48:
        return 0
    if (marked & (2 | 16)) != 0:
        return h
    return s + 32


def _seq_len(b: int) -> int:
    if b < 0x80:
        return 1
    if (b & 0xE0) == 0xC0:
        return 2
    if (b & 0xF0) == 0xE0:
        return 3
    if (b & 0xF8) == 0xF0:
        return 4
    return 1


def _prev_cp(s_a: int, off: int) -> int:
    r: int = rt.str_prev_cp(s_a, off)
    return r


def _cp_at(s_a: int, off: int, out_len_a: int) -> int:
    cp: int = rt.str_cp_at(s_a, off, out_len_a)
    return cp & 4294967295


def _cp_index_ensure(s_a: int, cp: int) -> int:
    if rt.pa_rc_atomic_enabled != 0:
        return 0
    slot = _str_index_slot(s_a, 1)
    if slot == 0:
        return 0
    slen = _rd64(s_a + 8)
    sdata = _rd64(s_a + 24)
    ix = _rd64(slot)
    if ix == 0:
        ix = rt.malloc(40 + 32 * 4)
        if ix == 0:
            return 0
        _wr64(ix, 32)
        _wr64(ix + 8, 0)
        _wr64(ix + 16, -1)
        _wr64(ix + 24, 0)
        _wr64(ix + 32, 0)
        _wr64(slot, ix)
    count = _rd64(ix + 8)
    if cp < count:
        return ix
    if slen > 2147483639:
        return ix
    cap = _rd64(ix)
    want = cp + 1
    if want > cap and cap < 1048576:
        ncap = cap
        while ncap < want and ncap < 1048576:
            ncap = ncap << 1
        if ncap > 1048576:
            ncap = 1048576
        nix: int = rt.realloc(ix, 40 + ncap * 4)
        if nix == 0:
            return ix
        ix = nix
        cap = ncap
        _wr64(ix, ncap)
        _wr64(slot, ix)
    if want > cap:
        return ix
    k = count
    off = 0
    if k > 0:
        off = _rd32(ix + 40 + (k - 1) * 4)
        if off < slen:
            off += _seq_len(_rd8(sdata + off))
    irregular = _rd64(ix + 32)
    while k <= cp:
        _wr32(ix + 40 + k * 4, off)
        k += 1
        if off < slen:
            b = _rd8(sdata + off)
            n = _seq_len(b)
            if (b & 0xC0) == 0x80:
                irregular = 1
            t = 1
            while t < n and off + t < slen:
                if (_rd8(sdata + off + t) & 0xC0) != 0x80:
                    irregular = 1
                    break
                t += 1
            off += n
    _wr64(ix + 8, k)
    _wr64(ix + 32, irregular)
    return ix


def str_cp_to_byte(s_a: int, cp: int) -> int:
    spub = _rd64(s_a)
    slen = _rd64(s_a + 8)
    if spub == slen:
        return cp
    sdata = _rd64(s_a + 24)
    if cp >= 0 and cp <= spub:
        ix = _cp_index_ensure(s_a, cp)
        if ix != 0:
            count = _rd64(ix + 8)
            if cp < count:
                return _rd32(ix + 40 + cp * 4)
            hint_cp = _rd64(ix + 16)
            hint_off = _rd64(ix + 24)
            if hint_cp - cp <= 4096 and hint_cp > cp and hint_off >= 0 and hint_off <= slen:
                back = hint_cp - cp
                off = hint_off
                k = 0
                while k < back and off > 0:
                    off = _prev_cp(s_a, off)
                    k += 1
                if k == back:
                    t = off
                    m = 0
                    while m < back and t < slen:
                        t += _seq_len(_rd8(sdata + t))
                        m += 1
                    if t == hint_off:
                        _wr64(ix + 16, cp)
                        _wr64(ix + 24, off)
                        return off
            start_cp = 0
            start_off = 0
            if count > 0:
                start_cp = count - 1
                start_off = _rd32(ix + 40 + start_cp * 4)
            if hint_cp > start_cp and hint_cp <= cp:
                start_cp = hint_cp
                start_off = hint_off
            off = start_off
            steps = cp - start_cp
            while steps > 0 and off < slen:
                off += _seq_len(_rd8(sdata + off))
                steps -= 1
            _wr64(ix + 16, cp)
            _wr64(ix + 24, off)
            return off
    off = 0
    rem = cp
    while rem > 0 and off < slen:
        off += _seq_len(_rd8(sdata + off))
        rem -= 1
    return off


def str_cp_encode(cp: int, out_a: int) -> int:
    u = cp & 4294967295
    if u < 0x80:
        _wr8(out_a, u)
        return 1
    if u < 0x800:
        _wr8(out_a, 0xC0 | (u >> 6))
        _wr8(out_a + 1, 0x80 | (u & 0x3F))
        return 2
    if u < 0x10000:
        _wr8(out_a, 0xE0 | (u >> 12))
        _wr8(out_a + 1, 0x80 | ((u >> 6) & 0x3F))
        _wr8(out_a + 2, 0x80 | (u & 0x3F))
        return 3
    _wr8(out_a, 0xF0 | (u >> 18))
    _wr8(out_a + 1, 0x80 | ((u >> 12) & 0x3F))
    _wr8(out_a + 2, 0x80 | ((u >> 6) & 0x3F))
    _wr8(out_a + 3, 0x80 | (u & 0x3F))
    return 4


def _cp_index_of(s_a: int, off: int) -> int:
    if _rd64(s_a) == _rd64(s_a + 8):
        return off
    n: int = rt.str_count_cp(_rd64(s_a + 24), off)
    return n


def _cp_index_from(s_a: int, start: int, bstart: int, off: int) -> int:
    if _rd64(s_a) == _rd64(s_a + 8):
        return off
    sdata = _rd64(s_a + 24)
    ix = _cp_index_ensure(s_a, start)
    if ix != 0 and _rd64(ix + 32) == 0 and _rd64(ix + 8) > start and _rd32(ix + 40 + start * 4) == bstart:
        c: int = rt.str_count_cp(sdata + bstart, off - bstart)
        return start + c
    c = rt.str_count_cp(sdata, off)
    return c


def _find_bytes(hay_a: int, hlen: int, needle_a: int, nlen: int, start: int) -> int:
    if start < 0:
        start = 0
    if nlen == 0:
        return start if start <= hlen else -1
    if start > hlen or nlen > hlen - start:
        return -1
    if nlen == 1:
        found: int = rt.memchr(hay_a + start, _rd8(needle_a), hlen - start)
        if found == 0:
            return -1
        return found - hay_a
    found = rt.memmem(hay_a + start, hlen - start, needle_a, nlen)
    if found == 0:
        return -1
    return found - hay_a


def _cp_in_set(cp: int, set_a: int) -> int:
    slen = _rd64(set_a + 8)
    nb: ptr[i32] = rt.malloc(4)
    off = 0
    found = 0
    while off < slen:
        nb[0] = 0
        c = _cp_at(set_a, off, nb)
        if c == cp:
            found = 1
            break
        step: int = nb[0]
        off += step if step > 0 else 1
    rt.free(nb)
    return found


def _push_str(out_a: int, item: int) -> None:
    ln = _rd64(out_a)
    cap = _rd64(out_a + 8)
    if ln < cap:
        data = _rd64(out_a + 16)
        _wr64(data + ln * 8, item)
        _wr64(out_a, ln + 1)
        return
    rt.pa_list_append(out_a, item, 2)


def _split_push(out_a: int, bytes_a: int, n: int, packed: int) -> None:
    if packed != 0:
        rt.pa_strvec_push_span(out_a, bytes_a, n)
    else:
        item: int = rt.str_new(bytes_a, n)
        _push_str(out_a, item)


def _slice_bounds(length: int, start: int, stop: int, step: int, out_a: int) -> None:
    has_start = 1 if start != (-9223372036854775807 - 1) else 0
    has_stop = 1 if stop != (-9223372036854775807 - 1) else 0
    has_step = 1 if step != (-9223372036854775807 - 1) else 0
    if has_step == 0:
        step = 1
    if step == 0:
        rt.pa_raise_c("ValueError", "slice step cannot be zero")
    if step > 0:
        if has_start == 0:
            start = 0
        else:
            if start < 0:
                start += length
            if start < 0:
                start = 0
            if start > length:
                start = length
        if has_stop == 0:
            stop = length
        else:
            if stop < 0:
                stop += length
            if stop < 0:
                stop = 0
            if stop > length:
                stop = length
    else:
        if has_start == 0:
            start = length - 1
        else:
            if start < 0:
                start += length
            if start < 0:
                start = -1
            if start >= length:
                start = length - 1
        if has_stop == 0:
            stop = -1
        else:
            if stop < 0:
                stop += length
            if stop < 0:
                stop = -1
            if stop >= length:
                stop = length - 1
    _wr64(out_a, start)
    _wr64(out_a + 8, stop)
    _wr64(out_a + 16, step)


def _slice_norm_step(step: int) -> int:
    if step == (-9223372036854775807 - 1):
        return 1
    if step == 0:
        rt.pa_raise_c("ValueError", "slice step cannot be zero")
    return step


def _slice_norm_start(length: int, start: int, step: int) -> int:
    has_start = 1 if start != (-9223372036854775807 - 1) else 0
    if step > 0:
        if has_start == 0:
            return 0
        if start < 0:
            start += length
        if start < 0:
            return 0
        if start > length:
            return length
        return start
    if has_start == 0:
        return length - 1
    if start < 0:
        start += length
    if start < 0:
        return -1
    if start >= length:
        return length - 1
    return start


def _slice_norm_stop(length: int, stop: int, step: int) -> int:
    has_stop = 1 if stop != (-9223372036854775807 - 1) else 0
    if step > 0:
        if has_stop == 0:
            return length
        if stop < 0:
            stop += length
        if stop < 0:
            return 0
        if stop > length:
            return length
        return stop
    if has_stop == 0:
        return -1
    if stop < 0:
        stop += length
    if stop < 0:
        return -1
    if stop >= length:
        return length - 1
    return stop


def _slice_count(lo: int, hi: int, stride: int) -> int:
    span = (hi - lo) if stride > 0 else (lo - hi)
    if span <= 0:
        return 0
    ast = stride if stride > 0 else -stride
    return 1 + (span - 1) // ast


def _cp_step(sdata: int, slen: int, s_a: int, off: int, st: int) -> int:
    if st > 0:
        k = 0
        while k < st and off < slen:
            off += _seq_len(_rd8(sdata + off))
            k += 1
        return off
    k = 0
    lim = -st
    while k < lim and off > 0:
        off = _prev_cp(s_a, off)
        k += 1
    return off


def _text_word(off: int, n: int, pub: int) -> int:
    return (1 << 63) | ((pub & 32767) << 48) | ((n & 65535) << 32) | (off & 4294967295)


def _text_read_info(arena_a: int, word: int, out_a: int) -> None:
    if word >= 0:
        _wr64(out_a, _rd64(word))
        _wr64(out_a + 8, _rd64(word + 8))
        _wr64(out_a + 16, _rd64(word + 24))
        return
    owner = _rd64(arena_a)
    base = _rd64(owner + 24) if owner != 0 else (arena_a + 64)
    pub = (word >> 48) & 32767
    n = (word >> 32) & 65535
    off = word & 4294967295
    _wr64(out_a, pub)
    _wr64(out_a + 8, n)
    _wr64(out_a + 16, base + off)


def _hash_bytes(data_a: int, n: int) -> int:
    h = 1469598103934665603
    i = 0
    while i < n:
        h = ((h ^ _rd8(data_a + i)) * 1099511628211)
        i += 1
    h = (h ^ ((h >> 30) & 0x3FFFFFFFF)) * -4658895280553007687
    h = (h ^ ((h >> 27) & 0x1FFFFFFFFF)) * -7723592293110705685
    h = h ^ ((h >> 31) & 0x1FFFFFFFF)
    if h == 0:
        return 1
    return h


def _linebreak_width(p: int, left: int) -> int:
    c = _rd8(p)
    if c == 10:
        return 1
    if c == 13:
        if left > 1 and _rd8(p + 1) == 10:
            return 2
        return 1
    if c == 11 or c == 12 or (c >= 0x1C and c <= 0x1E):
        return 1
    if c == 0xC2 and left >= 2 and _rd8(p + 1) == 0x85:
        return 2
    if c == 0xE2 and left >= 3 and _rd8(p + 1) == 0x80:
        c2 = _rd8(p + 2)
        if c2 == 0xA8 or c2 == 0xA9:
            return 3
    return 0


def _sm_split_to(s_a: int, op: int, a0: int, a1: int, packed: int) -> int:
    slen = _rd64(s_a + 8)
    sdata = _rd64(s_a + 24)
    if op == 8:
        count = 0
        i = 0
        while i < slen:
            while i < slen and _is_space(_rd8(sdata + i)) != 0:
                i += 1
            if i >= slen:
                break
            count += 1
            while i < slen and _is_space(_rd8(sdata + i)) == 0:
                i += 1
        out: int = rt.pa_list_new(count, 1)
        _gc_pin(out)
        i = 0
        while i < slen:
            while i < slen and _is_space(_rd8(sdata + i)) != 0:
                i += 1
            if i >= slen:
                break
            b = i
            while i < slen and _is_space(_rd8(sdata + i)) == 0:
                i += 1
            _split_push(out, sdata + b, i - b, packed)
        _gc_unpin(out)
        return out
    sep = a0
    maxsplit = a1
    seplen = _rd64(sep + 8)
    if seplen == 0:
        rt.pa_raise_c("ValueError", "empty separator")
    sepdata = _rd64(sep + 24)
    out = rt.pa_list_new(8, 1)
    _gc_pin(out)
    i = 0
    done = 0
    while i <= slen:
        if maxsplit >= 0 and done >= maxsplit:
            break
        j = _find_bytes(sdata, slen, sepdata, seplen, i)
        if j < 0:
            break
        _split_push(out, sdata + i, j - i, packed)
        i = j + seplen
        done += 1
    _split_push(out, sdata + i, slen - i, packed)
    _gc_unpin(out)
    return out


def _split_spans(src: int, op: int, sep: int, limit: int) -> int:
    if rt.pa_text_span_on == 0 or rt.pa_rc_atomic_enabled != 0:
        return 0
    slen = _rd64(src + 8)
    if slen < 256 or slen > 4294967295:
        return 0
    if op == 9 and (sep == 0 or _rd64(sep + 8) == 0):
        return 0
    h = src - 32
    rc = _rd32u(h + 16)
    if rc != 2147483648:
        if _str_is_view(h) != 0:
            return 0
        if (_rd8(h + 25) & (2 | 16)) == 0:
            return 0
    sdata = _rd64(src + 24)
    spub = _rd64(src)
    seplen = _rd64(sep + 8) if (op != 8 and sep != 0) else 0
    sepdata = _rd64(sep + 24) if (op != 8 and sep != 0) else 0
    out = 0
    odata = 0
    count = 0
    pass_i = 0
    while pass_i < 2:
        start = 0
        fields = 0
        retained = 0
        while start <= slen:
            end = slen
            if op == 8:
                while start < slen and _is_space(_rd8(sdata + start)) != 0:
                    start += 1
                if start == slen:
                    break
                end = start
                while end < slen and _is_space(_rd8(sdata + end)) == 0:
                    end += 1
            else:
                if limit < 0 or fields < limit:
                    end = _find_bytes(sdata, slen, sepdata, seplen, start)
                    if end < 0:
                        end = slen
                else:
                    end = slen
            n = end - start
            if pass_i == 0:
                if n > 32767:
                    return 0
                retained += n
            else:
                pub = n if spub == slen else rt.str_count_cp(sdata + start, n)
                _wr64(odata + fields * 8, _text_word(start, n, pub))
            fields += 1
            if end == slen:
                break
            start = end + (1 if op == 8 else seplen)
        if pass_i == 0:
            if fields < 16 or 2 * (retained + 8 * fields) < slen:
                return 0
            if rc != 2147483648 and _rd32u(h + 20) > 2 * (retained + 8 * fields + 32):
                return 0
            count = fields
            rt.pa_rc_inc(src)
            out = rt.pa_list_new(count, 1)
            arena: int = rt.calloc(1, 64)
            if arena == 0:
                rt.panic_c("out of memory")
            _wr64(arena, src)
            _wr64(out + 32, arena)
            _wr64(out + 24, 5)
            odata = _rd64(out + 16)
        pass_i += 1
    _wr64(out, count)
    return out


def _sm_strip(s_a: int, op: int, chars: int) -> int:
    slen = _rd64(s_a + 8)
    spub = _rd64(s_a)
    sdata = _rd64(s_a + 24)
    left = 1 if (op == 2 or op == 3 or op == 5 or op == 6) else 0
    right = 1 if (op == 2 or op == 4 or op == 5 or op == 7) else 0
    b = 0
    e = slen
    nb = 0
    ne = spub
    lenp: ptr[i32] = rt.malloc(4)
    if left != 0:
        while b < e:
            lenp[0] = 0
            cp = _cp_at(s_a, b, lenp)
            hit = _cp_in_set(cp, chars) if chars != 0 else (1 if (cp < 128 and _is_space(cp) != 0) else 0)
            if hit != 0:
                step: int = lenp[0]
                b += step if step > 0 else 1
                nb += 1
            else:
                break
    if right != 0:
        while e > b:
            off = _prev_cp(s_a, e)
            lenp[0] = 0
            cp = _cp_at(s_a, off, lenp)
            hit = _cp_in_set(cp, chars) if chars != 0 else (1 if (cp < 128 and _is_space(cp) != 0) else 0)
            if hit != 0:
                e = off
                ne -= 1
            else:
                break
    rt.free(lenp)
    if b == 0 and e == slen:
        rt.pa_rc_inc(s_a)
        return s_a
    out = _output(e - b)
    if e > b:
        rt.memcpy(_rd64(out + 24), sdata + b, e - b)
    return _publish(out, ne - nb)


def _sm_join_packed(sep: int, parts: int) -> int:
    arena = _rd64(parts + 32)
    plen = _rd64(parts)
    pdata = _rd64(parts + 16)
    slen = _rd64(sep + 8)
    spub = _rd64(sep)
    sdata = _rd64(sep + 24)
    info: int = rt.malloc(24)
    total = 0
    pub = 0
    i = 0
    while i < plen:
        _text_read_info(arena, _rd64(pdata + i * 8), info)
        total += _rd64(info + 8) + (slen if i > 0 else 0)
        if total > 4294967295:
            rt.free(info)
            rt.panic_c("string too large")
        pub += _rd64(info) + (spub if i > 0 else 0)
        i += 1
    out = _output(total)
    p = _rd64(out + 24)
    i = 0
    while i < plen:
        if i > 0 and slen > 0:
            rt.memcpy(p, sdata, slen)
            p += slen
        _text_read_info(arena, _rd64(pdata + i * 8), info)
        ilen = _rd64(info + 8)
        if ilen > 0:
            rt.memcpy(p, _rd64(info + 16), ilen)
            p += ilen
        i += 1
    rt.free(info)
    return _publish(out, pub)


def _sm_join(s_a: int, parts: int) -> int:
    pk = _rd64(parts + 24)
    if pk == 5:
        return _sm_join_packed(s_a, parts)
    plen = _rd64(parts)
    slen = _rd64(s_a + 8)
    spub = _rd64(s_a)
    sdata = _rd64(s_a + 24)
    pdata = _rd64(parts + 16)
    if plen == 1 and slen == 0:
        only = _rd64(pdata)
        rt.pa_rc_inc(only)
        return only
    if rt.pa_rt_join_flat != 0 and slen == 0 and plen > 0:
        lw: ptr[int] = parts
        pdata_p: ptr[int] = lw[2]
        first_w: ptr[int] = pdata_p[0]
        if first_w[1] == 1:
            out = _output(plen)
            ow: ptr[int] = out
            out_b: ptr[u8] = ow[3]
            i = 0
            while i < plen:
                pw: ptr[int] = pdata_p[i]
                if pw[1] != 1:
                    break
                dp: ptr[u8] = pw[3]
                out_b[i] = dp[0]
                i += 1
            if i == plen:
                return _publish(out, plen)
            rt.pa_rc_temp_take(out)
            rt.pa_rc_dec(out)
    total = 0
    total_cp = 0
    i = 0
    while i < plen:
        part = _rd64(pdata + i * 8)
        total += _rd64(part + 8)
        total_cp += _rd64(part)
        i += 1
    if plen > 1:
        total += slen * (plen - 1)
        total_cp += spub * (plen - 1)
    out = _output(total)
    p = _rd64(out + 24)
    pos = 0
    i = 0
    while i < plen:
        if i > 0 and slen > 0:
            rt.memcpy(p + pos, sdata, slen)
            pos += slen
        part = _rd64(pdata + i * 8)
        pn = _rd64(part + 8)
        if pn == 1:
            _wr8(p + pos, _rd8(_rd64(part + 24)))
        elif pn == 4:
            wp: ptr[i32] = p + pos
            rp: ptr[i32] = _rd64(part + 24)
            wp[0] = rp[0]
        elif pn > 0:
            rt.memcpy(p + pos, _rd64(part + 24), pn)
        pos += pn
        i += 1
    return _publish(out, total_cp)


def _sm_join_owned(s_a: int, parts: int) -> int:
    plen = _rd64(parts)
    slen = _rd64(s_a + 8)
    if plen == 1 and slen == 0:
        only = _rd64(_rd64(parts + 16))
        rt.pa_rc_inc(only)
        rt.pa_rc_dec(parts)
        return only
    if rt.pa_rt_join_flat != 0 and slen == 0 and plen > 0 and _rd64(parts + 24) == 1 and rt.pa_rc_atomic_enabled == 0:
        if _rd32u(parts - 32 + 16) == 1:
            pdata = _rd64(parts + 16)
            first = _rd64(pdata)
            if _rd64(first + 8) == 1:
                out = _output(plen)
                w = _rd64(out + 24)
                i = 0
                while i < plen:
                    part = _rd64(pdata + i * 8)
                    if _rd64(part + 8) != 1:
                        break
                    if _rd32u(part - 32 + 16) != 2147483648:
                        break
                    _wr8(w + i, _rd8(_rd64(part + 24)))
                    i += 1
                if i == plen:
                    _wr64(parts, 0)
                    rt.pa_rc_dec(parts)
                    return _publish(out, plen)
                rt.pa_rc_temp_take(out)
                rt.pa_rc_dec(out)
    res = _sm_join(s_a, parts)
    rt.pa_rc_dec(parts)
    return res


def _sm_replace(s_a: int, old_a: int, new_a: int, count: int) -> int:
    slen = _rd64(s_a + 8)
    spub = _rd64(s_a)
    sdata = _rd64(s_a + 24)
    olen = _rd64(old_a + 8)
    opub = _rd64(old_a)
    odata = _rd64(old_a + 24)
    nlen = _rd64(new_a + 8)
    npub = _rd64(new_a)
    ndata = _rd64(new_a + 24)
    hits = 0
    if olen == 0:
        hits = spub + 1
        if count >= 0 and hits > count:
            hits = count
    elif count != 0:
        i = 0
        while i + olen <= slen:
            j = _find_bytes(sdata, slen, odata, olen, i)
            if j < 0:
                break
            hits += 1
            if count >= 0 and hits >= count:
                break
            i = j + olen
    if olen == 0:
        newlen = slen + hits * nlen
        newcp = spub + hits * npub
    else:
        newlen = slen + hits * (nlen - olen)
        newcp = spub + hits * (npub - opub)
    out = _output(newlen)
    p = _rd64(out + 24)
    pos = 0
    used = 0
    if olen == 0:
        off = 0
        while off < slen:
            if used < hits:
                if nlen > 0:
                    rt.memcpy(p + pos, ndata, nlen)
                    pos += nlen
                used += 1
            n = _seq_len(_rd8(sdata + off))
            rt.memcpy(p + pos, sdata + off, n)
            pos += n
            off += n
        if used < hits:
            if nlen > 0:
                rt.memcpy(p + pos, ndata, nlen)
                pos += nlen
            used += 1
    else:
        i = 0
        while i < slen:
            if used >= hits or i + olen > slen:
                rt.memcpy(p + pos, sdata + i, slen - i)
                pos += slen - i
                break
            j = _find_bytes(sdata, slen, odata, olen, i)
            if j < 0:
                rt.memcpy(p + pos, sdata + i, slen - i)
                pos += slen - i
                break
            if j > i:
                rt.memcpy(p + pos, sdata + i, j - i)
                pos += j - i
                i = j
            if nlen > 0:
                rt.memcpy(p + pos, ndata, nlen)
                pos += nlen
            i += olen
            used += 1
    return _publish(out, newcp)


def _sm_zfill(s_a: int, width: int) -> int:
    slen = _rd64(s_a + 8)
    spub = _rd64(s_a)
    sdata = _rd64(s_a + 24)
    if width <= spub:
        res: int = rt.str_new(sdata, slen)
        return res
    pad = width - spub
    out = _output(slen + pad)
    p = _rd64(out + 24)
    pos = 0
    start = 0
    if slen > 0:
        c0 = _rd8(sdata)
        if c0 == 43 or c0 == 45:
            _wr8(p, c0)
            pos = 1
            start = 1
    if pad > 0:
        rt.memset(p + pos, 48, pad)
        pos += pad
    if slen > start:
        rt.memcpy(p + pos, sdata + start, slen - start)
    return _publish(out, width)


def _sm_justify(s_a: int, op: int, width: int, fill: int) -> int:
    fbuf: int = rt.malloc(8)
    flen = 1
    _wr8(fbuf, 32)
    if fill != 0:
        if _rd64(fill) != 1:
            rt.free(fbuf)
            rt.pa_raise_c("TypeError", "The fill character must be exactly one character long")
        lenp: ptr[i32] = rt.malloc(4)
        lenp[0] = 0
        cp = _cp_at(fill, 0, lenp)
        rt.free(lenp)
        flen = str_cp_encode(cp, fbuf)
    slen = _rd64(s_a + 8)
    spub = _rd64(s_a)
    sdata = _rd64(s_a + 24)
    if width <= spub:
        rt.free(fbuf)
        res: int = rt.str_new(sdata, slen)
        return res
    pad = width - spub
    if op == 18:
        left = 0
    elif op == 19:
        left = pad
    else:
        left = pad // 2 + (pad & width & 1)
    right = pad - left
    out = _output(slen + (left + right) * flen)
    p = _rd64(out + 24)
    pos = 0
    i = 0
    while i < left:
        if flen == 1:
            _wr8(p + pos, _rd8(fbuf))
        else:
            rt.memcpy(p + pos, fbuf, flen)
        pos += flen
        i += 1
    if slen > 0:
        rt.memcpy(p + pos, sdata, slen)
        pos += slen
    i = 0
    while i < right:
        if flen == 1:
            _wr8(p + pos, _rd8(fbuf))
        else:
            rt.memcpy(p + pos, fbuf, flen)
        pos += flen
        i += 1
    rt.free(fbuf)
    return _publish(out, width)


def _sm_expandtabs(s_a: int, tabs: int) -> int:
    if tabs < 0:
        tabs = 0
    slen = _rd64(s_a + 8)
    sdata = _rd64(s_a + 24)
    cap = slen + 16
    buf_a: int = rt.malloc(cap)
    o = 0
    col = 0
    i = 0
    while i < slen:
        ch = _rd8(sdata + i)
        if ch == 9:
            if tabs > 0:
                n = tabs - (col % tabs)
                if o + n + 1 > cap:
                    ncap = cap * 2
                    while o + n + 1 > ncap:
                        ncap *= 2
                    buf_a = rt.realloc(buf_a, ncap)
                    cap = ncap
                rt.memset(buf_a + o, 32, n)
                o += n
                col += n
        else:
            if o + 2 > cap:
                cap *= 2
                buf_a = rt.realloc(buf_a, cap)
            _wr8(buf_a + o, ch)
            o += 1
            if ch == 10 or ch == 13:
                col = 0
            elif (ch & 0xC0) != 0x80:
                col += 1
        i += 1
    res: int = rt.str_new(buf_a, o)
    rt.free(buf_a)
    return res


def _sm_translate(s_a: int, table: int) -> int:
    if table == 0:
        rt.pa_rc_inc(s_a)
        return s_a
    slen = _rd64(s_a + 8)
    cap = slen + 16
    buf_a: int = rt.malloc(cap)
    o = 0
    off = 0
    val_own = _rd32(table + 72)
    lenp: ptr[i32] = rt.malloc(4)
    ivp: ptr[int] = rt.malloc(8)
    eb: int = rt.malloc(8)
    while off < slen:
        lenp[0] = 0
        cp = _cp_at(s_a, off, lenp)
        n: int = lenp[0]
        if n <= 0:
            n = 1
        if rt.pa_dict_contains(table, cp) != 0:
            v: int = rt.pa_dict_get(table, cp)
            tr_del = 0
            tr_int = 0
            tr_iv = 0
            tr_rs = 0
            if val_own == 2:
                if rt.pa_any_is_none(v) != 0:
                    tr_del = 1
                elif rt.pa_any_intlike_box_value(v, ivp) != 0:
                    tr_iv = ivp[0]
                    tr_int = 1
                elif _is_heap_val(v) != 0:
                    pv = v
                    if pv < 0 and ((pv >> 48) & 0xFFFF) == 0xFFF8:
                        pv = pv & 0x0000FFFFFFFFFFFF
                    if _rd8(pv - 32 + 24) != 0:
                        rt.free(eb)
                        rt.free(ivp)
                        rt.free(lenp)
                        rt.free(buf_a)
                        rt.pa_raise_c("TypeError", "character mapping must return integer, None or str")
                    tr_rs = pv
                else:
                    tr_iv = v
                    tr_int = 1
            elif val_own == 1:
                if v == 0:
                    tr_del = 1
                else:
                    if _rd8(v - 32 + 24) != 0:
                        rt.free(eb)
                        rt.free(ivp)
                        rt.free(lenp)
                        rt.free(buf_a)
                        rt.pa_raise_c("TypeError", "character mapping must return integer, None or str")
                    tr_rs = v
            else:
                tr_iv = v
                tr_int = 1
            if tr_del != 0:
                off += n
                continue
            if tr_rs != 0:
                rlen = _rd64(tr_rs + 8)
                while o + rlen + 1 > cap:
                    cap *= 2
                    buf_a = rt.realloc(buf_a, cap)
                if rlen > 0:
                    rt.memcpy(buf_a + o, _rd64(tr_rs + 24), rlen)
                o += rlen
            elif tr_int != 0:
                en = str_cp_encode(tr_iv, eb)
                while o + en + 1 > cap:
                    cap *= 2
                    buf_a = rt.realloc(buf_a, cap)
                rt.memcpy(buf_a + o, eb, en)
                o += en
        else:
            while o + n + 1 > cap:
                cap *= 2
                buf_a = rt.realloc(buf_a, cap)
            rt.memcpy(buf_a + o, _rd64(s_a + 24) + off, n)
            o += n
        off += n
    rt.free(eb)
    rt.free(ivp)
    rt.free(lenp)
    res: int = rt.str_new(buf_a, o)
    rt.free(buf_a)
    return res


def _is_heap_val(v: int) -> int:
    if v >= 0 and v < 65536:
        return 0
    if rt.pa_nanbox_on != 0 and v < 0:
        tag = (v >> 48) & 0xFFFF
        if tag == 0xFFF8:
            return 1
        if rt.pa_nanbox_int_tag != 0 or tag == 0xFFF9 or tag == 0xFFFA:
            return 0
    if rt.rc_index_off == 0:
        r: int = rt.rc_index_has(v - 32)
        return 1 if r != 0 else 0
    r = rt.pa_unknown_is_heap_slow(v)
    return 1 if r != 0 else 0


def _sm_splitlines(s_a: int, keepends: int) -> int:
    slen = _rd64(s_a + 8)
    sdata = _rd64(s_a + 24)
    out: int = rt.pa_list_new(4, 1)
    _gc_pin(out)
    start = 0
    while start < slen:
        end = start
        w = 0
        while end < slen:
            w = _linebreak_width(sdata + end, slen - end)
            if w != 0:
                break
            end += 1
        n = end - start + (w if keepends != 0 else 0)
        item: int = rt.str_new(sdata + start, n)
        _push_str(out, item)
        start = end + w
    _gc_unpin(out)
    return out


def _sm_rsplit(s_a: int, sep: int, maxsplit: int) -> int:
    seplen = _rd64(sep + 8)
    if seplen == 0:
        rt.pa_raise_c("ValueError", "empty separator")
    sdata = _rd64(s_a + 24)
    sepdata = _rd64(sep + 24)
    out: int = rt.pa_list_new(8, 1)
    _gc_pin(out)
    pos = _rd64(s_a + 8)
    while maxsplit < 0 or _rd64(out) < maxsplit:
        if pos < seplen:
            break
        k = -1
        i = pos - seplen
        while i >= 0:
            if rt.memcmp(sdata + i, sepdata, seplen) == 0:
                k = i
                break
            i -= 1
        if k < 0:
            break
        start = k + seplen
        item: int = rt.str_new(sdata + start, pos - start)
        _push_str(out, item)
        pos = k
    item = rt.str_new(sdata, pos)
    _push_str(out, item)
    rt.pa_list_reverse(out)
    _gc_unpin(out)
    return out


def _sm_split_space(s_a: int, maxsplit: int) -> int:
    sdata = _rd64(s_a + 24)
    n = _rd64(s_a + 8)
    out: int = rt.pa_list_new(8, 1)
    _gc_pin(out)
    i = 0
    done = 0
    while i < n and _is_space(_rd8(sdata + i)) != 0:
        i += 1
    while i < n and (maxsplit < 0 or done < maxsplit):
        j = i
        while j < n and _is_space(_rd8(sdata + j)) == 0:
            j += 1
        item: int = rt.str_new(sdata + i, j - i)
        _push_str(out, item)
        done += 1
        while j < n and _is_space(_rd8(sdata + j)) != 0:
            j += 1
        i = j
    if i < n:
        item = rt.str_new(sdata + i, n - i)
        _push_str(out, item)
    _gc_unpin(out)
    return out


def _sm_rsplit_space(s_a: int, maxsplit: int) -> int:
    sdata = _rd64(s_a + 24)
    n = _rd64(s_a + 8)
    out: int = rt.pa_list_new(8, 1)
    _gc_pin(out)
    e = n
    done = 0
    while e > 0 and _is_space(_rd8(sdata + e - 1)) != 0:
        e -= 1
    cap = 8
    cnt = 0
    starts: ptr[int] = rt.malloc(cap * 8)
    ends: ptr[int] = rt.malloc(cap * 8)
    while e > 0 and (maxsplit < 0 or done < maxsplit):
        a = e
        while a > 0 and _is_space(_rd8(sdata + a - 1)) == 0:
            a -= 1
        if cnt == cap:
            cap *= 2
            starts = rt.realloc(starts, cap * 8)
            ends = rt.realloc(ends, cap * 8)
        starts[cnt] = a
        ends[cnt] = e
        cnt += 1
        done += 1
        e = a
        while e > 0 and _is_space(_rd8(sdata + e - 1)) != 0:
            e -= 1
    if e > 0:
        item: int = rt.str_new(sdata, e)
        _push_str(out, item)
    i = cnt - 1
    while i >= 0:
        st = starts[i]
        en = ends[i]
        item = rt.str_new(sdata + st, en - st)
        _push_str(out, item)
        i -= 1
    rt.free(starts)
    rt.free(ends)
    _gc_unpin(out)
    return out


def _sm_classify(s_a: int, op: int) -> int:
    if _rd64(s_a) == 0:
        return 0
    slen = _rd64(s_a + 8)
    cased = 0
    off = 0
    lenp: ptr[i32] = rt.malloc(4)
    ok = 1
    while off < slen:
        lenp[0] = 0
        cp = _cp_at(s_a, off, lenp)
        c = cp if cp < 128 else 1
        uni_alpha = _cp_is_letter(cp)
        tok = 0
        if op == 23:
            tok = _is_digit(c)
        elif op == 24:
            tok = _is_alpha(c) if cp < 128 else uni_alpha
        elif op == 25:
            tok = _is_space(c)
        elif op == 26:
            if _is_alpha(c) != 0:
                cased += 1
                tok = 0 if (c >= 97 and c <= 122) else 1
            else:
                tok = 1
        elif op == 27:
            if _is_alpha(c) != 0:
                cased += 1
                tok = 0 if (c >= 65 and c <= 90) else 1
            else:
                tok = 1
        else:
            tok = _is_alnum(c) if cp < 128 else uni_alpha
        if tok == 0:
            ok = 0
            break
        step: int = lenp[0]
        off += step if step > 0 else 1
    rt.free(lenp)
    if ok == 0:
        return 0
    if (op == 26 or op == 27) and cased == 0:
        return 0
    return 1


def _sm_affix_any(s_a: int, cands: int, is_end: int) -> int:
    if cands == 0:
        return 0
    slen = _rd64(s_a + 8)
    sdata = _rd64(s_a + 24)
    clen = _rd64(cands)
    cdata = _rd64(cands + 16)
    i = 0
    while i < clen:
        aff = _rd64(cdata + i * 8)
        if aff != 0:
            alen = _rd64(aff + 8)
            if alen == 0:
                return 1
            if alen <= slen:
                at = (slen - alen) if is_end != 0 else 0
                if rt.memcmp(sdata + at, _rd64(aff + 24), alen) == 0:
                    return 1
        i += 1
    return 0


# ── Public exports ───────────────────────────────────────────────────────────

def pa_len_bytes(s_a: int) -> int:
    if s_a == 0:
        return 0
    return _rd64(s_a + 8)


def pa_chr(c: int) -> int:
    if c < 0 or c >= 0x110000:
        rt.pa_raise_c("ValueError", "chr() arg not in range(0x110000)")
    res: int = rt.pa_cp_str(c)
    return res


def pa_sys_intern(s_a: int) -> int:
    rt.pa_rc_inc(s_a)
    return s_a


def pa_text_shutdown() -> None:
    rt.pthread_mutex_lock(rt.pa_sh_spare_text_mutex_ptr)
    p = rt.pa_sh_spare_text
    rt.pa_sh_spare_text = 0
    rt.pthread_mutex_unlock(rt.pa_sh_spare_text_mutex_ptr)
    if p != 0:
        rt.free(p)


def pa_text_release(a: int) -> None:
    if a == 0:
        return
    owner = _rd64(a)
    cap = _rd64(a + 24)
    if rt.pa_region_on != 0 and owner == 0 and cap >= 0 and cap <= 65536:
        rt.pthread_mutex_lock(rt.pa_sh_spare_text_mutex_ptr)
        if rt.pa_sh_spare_text == 0:
            rt.memset(a, 0, 64)
            _wr64(a + 24, cap)
            rt.pa_sh_spare_text = a
            rt.pthread_mutex_unlock(rt.pa_sh_spare_text_mutex_ptr)
            return
        rt.pthread_mutex_unlock(rt.pa_sh_spare_text_mutex_ptr)
    rt.free(a)


def pa_text_reserve(a: int, extra: int) -> int:
    if a == 0:
        rt.pthread_mutex_lock(rt.pa_sh_spare_text_mutex_ptr)
        sp = rt.pa_sh_spare_text
        if sp != 0 and extra <= _rd64(sp + 24):
            rt.pa_sh_spare_text = 0
            rt.pthread_mutex_unlock(rt.pa_sh_spare_text_mutex_ptr)
            return sp
        rt.pthread_mutex_unlock(rt.pa_sh_spare_text_mutex_ptr)
    used = _rd64(a + 8) if a != 0 else 0
    if used < 0 or extra < 0 or extra > 4294967295 - used:
        return 0
    cur_cap = _rd64(a + 24) if a != 0 else 0
    if a != 0 and used + extra <= cur_cap:
        return a
    need = used + extra
    cap = (cur_cap + cur_cap // 2) if a != 0 else 4096
    if cap < need:
        cap = need
    if cap > 4294967295:
        cap = 4294967295
    b: int = rt.realloc(a, 64 + cap)
    if b == 0:
        return 0
    if a == 0:
        rt.memset(b, 0, 64)
    _wr64(b + 24, cap)
    return b


def pa_str_eq(a: int, b: int) -> int:
    if a == b:
        return 1
    al = _rd64(a + 8)
    bl = _rd64(b + 8)
    if al != bl:
        return 0
    if al == 0:
        return 1
    return 1 if rt.memcmp(_rd64(a + 24), _rd64(b + 24), al) == 0 else 0


def pa_str_cmp(a: int, b: int) -> int:
    al = _rd64(a + 8)
    bl = _rd64(b + 8)
    ml = al if al < bl else bl
    if ml > 0:
        c = rt.memcmp(_rd64(a + 24), _rd64(b + 24), ml)
        if c < 0:
            return -1
        if c > 0:
            return 1
    if al < bl:
        return -1
    if al > bl:
        return 1
    return 0


def pa_ord(s_a: int) -> int:
    if _rd64(s_a) != 1 or _rd64(s_a + 8) < 1:
        rt.pa_raise_c("TypeError", "ord() expected a character, but string length differs")
    if _rd64(s_a + 8) == 1:
        b: int = _rd8(_rd64(s_a + 24))
        if b < 128:
            return b
    lenp: ptr[i32] = rt.malloc(4)
    lenp[0] = 0
    cp = _cp_at(s_a, 0, lenp)
    rt.free(lenp)
    return cp


def pa_str_concat(a: int, b: int) -> int:
    al = _rd64(a + 8)
    bl = _rd64(b + 8)
    if al < 0 or bl < 0 or bl > 9223372036854775807 - al:
        rt.panic_c("string too large")
    n = al + bl
    out: int = rt.str_alloc_raw(n)
    p = _rd64(out + 24)
    if al == 1:
        _wr8(p, _rd8(_rd64(a + 24)))
    elif al > 0:
        rt.memcpy(p, _rd64(a + 24), al)
    if bl == 1:
        _wr8(p + al, _rd8(_rd64(b + 24)))
    elif bl > 0:
        rt.memcpy(p + al, _rd64(b + 24), bl)
    if rt.pa_env_str_fused != 0 and n == 8:
        _wr64(out + 16, _hash_bytes(p, n))
        _wr64(out, _rd64(a) + _rd64(b))
        return out
    _wr64(out, _rd64(a) + _rd64(b))
    return out


def pa_str_slice(src: int, start: int, stop: int, step: int) -> int:
    spub = _rd64(src)
    slen = _rd64(src + 8)
    sdata = _rd64(src + 24)
    st = _slice_norm_step(step)
    lo = _slice_norm_start(spub, start, st)
    hi = _slice_norm_stop(spub, stop, st)
    count = _slice_count(lo, hi, st)
    if st == 1 and lo == 0 and hi == spub:
        rt.pa_rc_inc(src)
        return src
    if count == 0:
        res: int = rt.str_new_c("", 0)
        return res
    if count == 1:
        if spub == slen:
            b: int = _rd8(sdata + lo)
            if b < 128:
                ch: int = rt.pa_char_str(b)
                return ch
        off = str_cp_to_byte(src, lo)
        lenp: ptr[i32] = rt.malloc(4)
        lenp[0] = 0
        cp = _cp_at(src, off, lenp)
        n: int = lenp[0]
        rt.free(lenp)
        if cp < 128:
            ch: int = rt.pa_char_str(cp)
            return ch
        one = _output(n)
        rt.memcpy(_rd64(one + 24), sdata + off, n)
        return _publish(one, 1)
    blo = str_cp_to_byte(src, lo)
    if st == 1:
        bhi = str_cp_to_byte(src, hi)
        if bhi == slen:
            view: int = rt.pa_str_suffix_view(src, blo, count)
            if view != 0:
                return view
        out = _output(bhi - blo)
        rt.memcpy(_rd64(out + 24), sdata + blo, bhi - blo)
        return _publish(out, count)
    if spub == slen:
        out = _output(count)
        od = _rd64(out + 24)
        j = 0
        i = lo
        if st > 0:
            while i < hi:
                _wr8(od + j, _rd8(sdata + i))
                j += 1
                i += st
        else:
            while i > hi:
                _wr8(od + j, _rd8(sdata + i))
                j += 1
                i += st
        return _publish(out, count)
    need = 0
    off = blo
    k = 0
    while k < count:
        need += _seq_len(_rd8(sdata + off))
        off = _cp_step(sdata, slen, src, off, st)
        k += 1
    out = _output(need)
    p = _rd64(out + 24)
    j = 0
    off = blo
    k = 0
    while k < count:
        n = _seq_len(_rd8(sdata + off))
        rt.memcpy(p + j, sdata + off, n)
        j += n
        off = _cp_step(sdata, slen, src, off, st)
        k += 1
    return _publish(out, count)


def pa_str_capwords(s_a: int) -> int:
    slen = _rd64(s_a + 8)
    sdata = _rd64(s_a + 24)
    out = _output(slen)
    p = _rd64(out + 24)
    i = 0
    pos = 0
    first = 1
    while i < slen:
        while i < slen and _is_space(_rd8(sdata + i)) != 0:
            i += 1
        if i >= slen:
            break
        if first == 0:
            _wr8(p + pos, 32)
            pos += 1
        first = 0
        lead = 1
        while i < slen and _is_space(_rd8(sdata + i)) == 0:
            c = _rd8(sdata + i)
            i += 1
            if lead != 0:
                c = _ascii_upper(c)
                lead = 0
            else:
                c = _ascii_lower(c)
            _wr8(p + pos, c)
            pos += 1
    _wr64(out + 8, pos)
    _wr8(p + pos, 0)
    rt.str_seal(out)
    rt.pa_rc_temp_take(out)
    return out


def pa_str_char_at(s_a: int, i: int) -> int:
    spub = _rd64(s_a)
    slen = _rd64(s_a + 8)
    if i < 0:
        i += spub
    if i < 0 or i >= spub:
        rt.pa_raise_c("IndexError", "string index out of range")
    if spub == slen:
        res: int = rt.pa_char_str(_rd8(_rd64(s_a + 24) + i))
        return res
    off = str_cp_to_byte(s_a, i)
    lenp: ptr[i32] = rt.malloc(4)
    lenp[0] = 0
    cp = _cp_at(s_a, off, lenp)
    rt.free(lenp)
    if cp < 128:
        res = rt.pa_char_str(cp)
        return res
    res = rt.pa_cp_str(cp)
    return res


def pa_str_char_at_cursor(s_a: int, i: int, cur: int) -> int:
    spub = _rd64(s_a)
    slen = _rd64(s_a + 8)
    if i < 0:
        i += spub
    if i < 0 or i >= spub:
        rt.pa_raise_c("IndexError", "string index out of range")
    if spub == slen:
        res: int = rt.pa_char_str(_rd8(_rd64(s_a + 24) + i))
        return res
    if cur != 0 and i == _rd64(cur) + 1:
        coff = _rd64(cur + 8)
        if coff >= 0 and coff <= slen:
            off = coff
        else:
            off = str_cp_to_byte(s_a, i)
    else:
        off = str_cp_to_byte(s_a, i)
    lenp: ptr[i32] = rt.malloc(4)
    lenp[0] = 0
    cp = _cp_at(s_a, off, lenp)
    w: int = lenp[0]
    rt.free(lenp)
    if cur != 0:
        _wr64(cur, i)
        _wr64(cur + 8, off + w)
    if cp < 128:
        res = rt.pa_char_str(cp)
        return res
    res = rt.pa_cp_str(cp)
    return res


def pa_strvec_split(s_a: int, op: int, a0: int, a1: int, a2: int) -> int:
    return _sm_split_to(s_a, op, a0, a1, 1 if rt.pa_strvec_enabled != 0 else 0)


def pa_strvec_split_read(s_a: int, op: int, a0: int, a1: int, a2: int) -> int:
    spans = _split_spans(s_a, op, a0, a1)
    if spans != 0:
        return spans
    return pa_strvec_split(s_a, op, a0, a1, a2)


def pa_str_method(s_a: int, op: int, a0: int, a1: int, a2: int) -> int:
    if op == 10:
        jr: int = rt.pa_str_join_fast(s_a, a0)
        if jr >= 0:
            return jr
    slen = _rd64(s_a + 8)
    spub = _rd64(s_a)
    sdata = _rd64(s_a + 24)
    if op == 0 or op == 1:
        out = _output(slen)
        p = _rd64(out + 24)
        i = 0
        while i < slen:
            c = _rd8(sdata + i)
            _wr8(p + i, _ascii_upper(c) if op == 0 else _ascii_lower(c))
            i += 1
        return _publish(out, spub)
    if op >= 2 and op <= 7:
        return _sm_strip(s_a, op, a0)
    if op == 8 or op == 9:
        return _sm_split_to(s_a, op, a0, a1, 0)
    if op == 10:
        return _sm_join(s_a, a0)
    if op == 11:
        return _sm_replace(s_a, a0, a1, a2)
    if op == 12:
        sublen = _rd64(a0 + 8)
        subdata = _rd64(a0 + 24)
        start = a1
        end = a2
        if start < 0:
            start += spub
        if start < 0:
            start = 0
        if end < 0:
            end += spub
        if end > spub:
            end = spub
        if end < 0:
            end = 0
        if sublen == 0:
            return start if start <= end else -1
        if start > end:
            return -1
        bstart = str_cp_to_byte(s_a, start)
        bend = str_cp_to_byte(s_a, end)
        hit = _find_bytes(sdata, bend, subdata, sublen, bstart)
        if hit < 0:
            return -1
        return _cp_index_from(s_a, start, bstart, hit)
    if op == 13:
        sublen = _rd64(a0 + 8)
        subdata = _rd64(a0 + 24)
        start = a1
        end = a2
        if start < 0:
            start += spub
        if start < 0:
            start = 0
        if end < 0:
            end += spub
        if end > spub:
            end = spub
        if end < 0:
            end = 0
        if sublen == 0:
            return end if end >= start else -1
        if start > end:
            return -1
        bstart = str_cp_to_byte(s_a, start)
        bend = str_cp_to_byte(s_a, end)
        i = bend - sublen
        while i >= bstart:
            if (_rd8(sdata + i) & 0xC0) != 0x80:
                if sublen == 0 or rt.memcmp(sdata + i, subdata, sublen) == 0:
                    return _cp_index_of(s_a, i)
            i -= 1
        return -1
    if op == 14 or op == 15:
        alen = _rd64(a0 + 8)
        if alen > slen:
            return 0
        if alen == 0:
            return 1
        at = 0 if op == 14 else (slen - alen)
        return 1 if rt.memcmp(sdata + at, _rd64(a0 + 24), alen) == 0 else 0
    if op == 16:
        sublen = _rd64(a0 + 8)
        subdata = _rd64(a0 + 24)
        start = a1
        end = a2
        if start < 0:
            start += spub
        if start < 0:
            start = 0
        if end < 0:
            end += spub
        if end > spub:
            end = spub
        if end < 0:
            end = 0
        if start > end:
            return 0
        if sublen == 0:
            return end - start + 1
        bstart = str_cp_to_byte(s_a, start)
        bend = str_cp_to_byte(s_a, end)
        cnt = 0
        i = bstart
        while 1 == 1:
            j = _find_bytes(sdata, bend, subdata, sublen, i)
            if j < 0:
                break
            cnt += 1
            i = j + sublen
        return cnt
    if op == 17:
        return _sm_zfill(s_a, a0)
    if op >= 18 and op <= 20:
        return _sm_justify(s_a, op, a0, a1)
    if op == 21:
        out = _output(slen)
        p = _rd64(out + 24)
        i = 0
        while i < slen:
            c = _rd8(sdata + i)
            _wr8(p + i, _ascii_upper(c) if i == 0 else _ascii_lower(c))
            i += 1
        return _publish(out, spub)
    if op == 22:
        out = _output(slen)
        p = _rd64(out + 24)
        word = 1
        off = 0
        while off < slen:
            n = _seq_len(_rd8(sdata + off))
            if n == 1:
                c = _rd8(sdata + off)
                _wr8(p + off, _ascii_upper(c) if word != 0 else _ascii_lower(c))
                word = 1 if _is_alpha(c) == 0 else 0
            else:
                rt.memcpy(p + off, sdata + off, n)
                word = 0
            off += n
        return _publish(out, spub)
    if op >= 23 and op <= 28:
        return _sm_classify(s_a, op)
    if op == 29 or op == 30:
        alen = _rd64(a0 + 8)
        apub = _rd64(a0)
        if alen > slen:
            res: int = rt.str_new(sdata, slen)
            return res
        at = 0 if op == 29 else (slen - alen)
        if alen > 0 and rt.memcmp(sdata + at, _rd64(a0 + 24), alen) != 0:
            res = rt.str_new(sdata, slen)
            return res
        remain = slen - alen
        out = _output(remain)
        if remain > 0:
            base = (sdata + alen) if op == 29 else sdata
            rt.memcpy(_rd64(out + 24), base, remain)
        return _publish(out, spub - apub)
    if op == 31:
        return _sm_splitlines(s_a, 1 if a0 != 0 else 0)
    if op == 32:
        res = rt.pa_str_encode(s_a)
        return res
    if op == 34:
        i = 0
        while i < slen:
            if _rd8(sdata + i) >= 128:
                return 0
            i += 1
        return 1
    if op == 35:
        sublen = _rd64(a0 + 8)
        subdata = _rd64(a0 + 24)
        start = a1
        end = a2
        if start < 0:
            start += spub
        if start < 0:
            start = 0
        if end < 0:
            end += spub
        if end > spub:
            end = spub
        if end < 0:
            end = 0
        if sublen == 0 and end >= start:
            return end
        if start <= end:
            bstart = str_cp_to_byte(s_a, start)
            bend = str_cp_to_byte(s_a, end)
            i = bend - sublen
            while i >= bstart:
                if (_rd8(sdata + i) & 0xC0) != 0x80:
                    if rt.memcmp(sdata + i, subdata, sublen) == 0:
                        return _cp_index_of(s_a, i)
                i -= 1
        rt.pa_raise_c("ValueError", "substring not found")
    if op == 36:
        out = _output(slen)
        p = _rd64(out + 24)
        i = 0
        while i < slen:
            c = _rd8(sdata + i)
            if c >= 97 and c <= 122:
                c -= 32
            elif c >= 65 and c <= 90:
                c += 32
            _wr8(p + i, c)
            i += 1
        return _publish(out, spub)
    if op == 37:
        return _sm_expandtabs(s_a, a0)
    if op == 38:
        return _sm_translate(s_a, a0)
    if op == 39:
        return _sm_rsplit(s_a, a0, a1)
    if op == 40:
        return _sm_split_space(s_a, a0)
    if op == 41:
        return _sm_rsplit_space(s_a, a0)
    if op == 42 or op == 43:
        return _sm_affix_any(s_a, a0, 1 if op == 43 else 0)
    if op == 44:
        return _sm_join_owned(s_a, a0)
    if op == 45:
        res = rt.pa_sb_finish(a0)
        return res
    if op == 46:
        res = rt.pa_sb_finish2(a0)
        return res
    rt.pa_raise_c("ValueError", "unknown string method")
    return 0
