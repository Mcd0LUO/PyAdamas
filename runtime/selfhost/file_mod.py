# Self-hosted file object runtime module (Phase 5 Wave 2).
#
# Replaces bootstrap/runtime_selfhost_file_finish.c.
#
# PyAdamasFile layout (160B):
#   fp@0, fd@8, closed@16, closefd@24, binary@32, readable@40, writable@48,
#   newline@56, vbuf@64, name@72, mode@80, encoding@88, errors@96,
#   dec_cd@104, enc_cd@112, dbuf@120, dlen@128, dpos@136, dcap@144,
#   rawleft[16]@152, rawleft_len@168, pending_cr@176, eof@184, text_off@192,
#   raw_base@200, streaming@208 -> total 216 bytes!
#
# Linux x86_64: _IOFBF=0, _IOLBF=1, _IONBF=2, SEEK_SET=0, SEEK_CUR=1, SEEK_END=2.
# errno: E2BIG=7, EINVAL=22, EILSEQ=84, ENOENT=2, EEXIST=17, EACCES=13, EPERM=1, ENOTDIR=20, EISDIR=21.
# struct stat (144B): st_mode@24(u32), S_IFMT=0xf000, S_IFREG=0x8000.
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


def _rd32u(addr: int) -> int:
    p: ptr[i32] = addr
    v: int = p[0]
    return v & 0xFFFFFFFF


def _wr32(addr: int, v: int) -> None:
    p: ptr[i32] = addr
    p[0] = v


def _rd8(addr: int) -> int:
    p: ptr[u8] = addr
    v: int = p[0]
    return v


def _wr8(addr: int, v: int) -> None:
    p: ptr[u8] = addr
    p[0] = v


def _errno() -> int:
    ep: int = rt.__errno_location()
    return _rd32(ep)


def _gc_pin(p: int) -> None:
    if p != 0:
        rt.pa_rc_inc(p)
        rt.pa_rc_temp(p)


def _gc_unpin(p: int) -> None:
    if p != 0:
        rt.pa_rc_temp_take(p)
        rt.pa_rc_dec(p)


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


def _fd_streaming(fd: int) -> int:
    if fd < 0:
        return 0
    st: int = rt.malloc(144)
    res = 0
    if rt.fstat(fd, st) == 0:
        res = 1 if (_rd32u(st + 24) & 0xF000) != 0x8000 else 0
    rt.free(st)
    return res


def _file_cstr(s: int) -> int:
    n = _rd64(s + 8)
    p: int = rt.malloc(n + 1)
    if p == 0:
        rt.panic_c("out of memory")
    if n > 0:
        rt.memcpy(p, _rd64(s + 24), n)
    _wr8(p + n, 0)
    return p


def _norm_lower(s: int) -> int:
    n = _rd64(s + 8)
    sd = _rd64(s + 24)
    out: int = rt.str_alloc_raw(n)
    od = _rd64(out + 24)
    i = 0
    while i < n:
        c = _rd8(sd + i)
        if c >= 65 and c <= 90:
            c += 32
        _wr8(od + i, c)
        i += 1
    return rt.str_seal_n(out, _rd64(s + 0))


def _str_is(s: int, lit: str) -> int:
    if s == 0:
        return 0
    ln: int = rt.strlen_cstr(lit)
    if _rd64(s + 8) != ln:
        return 0
    if ln == 0:
        return 1
    r: int = rt.strncmp(_rd64(s + 24), lit, ln)
    return 1 if r == 0 else 0


def _mode_parse(mode: int, n: int) -> int:
    if mode == 0 or n <= 0:
        return -1
    base = 0
    plus = 0
    binm = 0
    textm = 0
    i = 0
    while i < n:
        c = _rd8(mode + i)
        if c == 114 or c == 119 or c == 97 or c == 120:  # r/w/a/x
            if base != 0:
                return -2
            if c == 114:
                base = 1
            elif c == 119:
                base = 2
            elif c == 97:
                base = 3
            else:
                base = 4
        elif c == 43:  # +
            if plus != 0:
                return -3
            plus = 1
        elif c == 98:  # b
            if binm != 0:
                return -3
            binm = 1
        elif c == 116:  # t
            if textm != 0:
                return -3
            textm = 1
        elif c != 85:  # ignore 'U'
            return -1
        i += 1
    if base == 0:
        return -2
    if binm != 0 and textm != 0:
        return -4
    return base | (plus << 8) | (binm << 9)


def _open_raise(path: int, err: int) -> None:
    exc = "OSError"
    if err == 2:
        exc = "FileNotFoundError"
    elif err == 17:
        exc = "FileExistsError"
    elif err == 13 or err == 1:
        exc = "PermissionError"
    elif err == 20:
        exc = "NotADirectoryError"
    elif err == 21:
        exc = "IsADirectoryError"
    msg: int = rt.strerror(err)
    buf: int = rt.malloc(1200)
    pd = _rd64(path + 24) if path != 0 else 0
    if pd != 0 and msg != 0:
        rt.snprintf_iss(buf, 1200, "[Errno %d] %s: '%s'", err, msg, pd)
    elif msg != 0:
        rt.snprintf_ics(buf, 1200, "[Errno %d] %s: ''", err, "", msg)
    else:
        rt.snprintf_i64(buf, 1200, "[Errno %d]", err)
    rt.pa_raise_c_ptr(exc, buf)
    rt.free(buf)


def _file_check(f: int) -> int:
    if f == 0 or _rd64(f + 0) == 0 or _rd64(f + 16) != 0:
        rt.pa_raise_c("ValueError", "I/O operation on closed file")
        return 0
    return _rd64(f + 0)


def _dbuf_append(f: int, p: int, n: int, translate: int) -> None:
    if n <= 0:
        return
    dlen = _rd64(f + 128)
    dcap = _rd64(f + 144)
    pcr = _rd64(f + 176)
    need = dlen + n + (1 if (translate != 0 and pcr != 0) else 0)
    if need > dcap:
        ncap = dcap if dcap > 0 else 8192
        while ncap < need:
            ncap *= 2
        nb: int = rt.realloc(_rd64(f + 120), ncap)
        if nb == 0:
            rt.panic_c("out of memory")
        _wr64(f + 120, nb)
        _wr64(f + 144, ncap)
    dbuf = _rd64(f + 120)
    if translate == 0:
        rt.memcpy(dbuf + dlen, p, n)
        _wr64(f + 128, dlen + n)
        return
    i = 0
    while i < n:
        c = _rd8(p + i)
        if _rd64(f + 176) != 0:
            _wr64(f + 176, 0)
            _wr8(dbuf + dlen, 10)
            dlen += 1
            if c == 10:
                i += 1
                continue
        if c == 13:
            _wr64(f + 176, 1)
            i += 1
            continue
        _wr8(dbuf + dlen, c)
        dlen += 1
        i += 1
    _wr64(f + 128, dlen)


def _utf8_seq_len(c0: int) -> int:
    if c0 >= 0xF0:
        return 4
    if c0 >= 0xE0:
        return 3
    if c0 >= 0xC0:
        return 2
    return 1


def _file_fill(f: int) -> int:
    if _rd64(f + 184) != 0:
        return 0
    _wr64(f + 136, 0)
    _wr64(f + 128, 0)
    raw: int = rt.malloc(8192)
    rn = _rd64(f + 168)
    if rn > 0:
        rt.memcpy(raw, f + 152, rn)
        _wr64(f + 168, 0)
    want = 8192 - rn
    if _rd64(f + 208) != 0:
        r: int = rt.read(_rd64(f + 8), raw + rn, want)
        got = r if r > 0 else 0
    else:
        got = rt.fread(raw + rn, 1, want, _rd64(f + 0))
    total = rn + got
    pos: int = rt.ftello(_rd64(f + 0))
    _wr64(f + 200, pos - total)
    if total == 0:
        if _rd64(f + 176) != 0:
            _wr64(f + 176, 0)
            nb: int = rt.malloc(1)
            _wr8(nb, 10)
            _dbuf_append(f, nb, 1, 0)
            rt.free(nb)
        rt.free(raw)
        _wr64(f + 184, 1)
        return 1 if _rd64(f + 128) > 0 else 0
    translate = 1 if (_rd64(f + 32) == 0 and _rd64(f + 56) == 0) else 0
    dec_cd = _rd64(f + 104)
    if dec_cd == 0:
        _dbuf_append(f, raw, total, translate)
    else:
        outbuf: int = rt.malloc(16384)
        st: int = rt.malloc(32)
        _wr64(st + 0, raw)
        _wr64(st + 8, total)
        while 1 == 1:
            _wr64(st + 16, outbuf)
            _wr64(st + 24, 16384)
            rc: int = rt.iconv(dec_cd, st, st + 8, st + 16, st + 24)
            produced = 16384 - _rd64(st + 24)
            if produced > 0:
                _dbuf_append(f, outbuf, produced, translate)
            if rc != -1:
                break
            e = _errno()
            if e == 7:  # E2BIG
                continue
            if e == 22:  # EINVAL
                inleft = _rd64(st + 8)
                if inleft > 0 and inleft <= 16:
                    rt.memcpy(f + 152, _rd64(st + 0), inleft)
                    _wr64(f + 168, inleft)
                break
            if e == 84:  # EILSEQ
                errs = _rd64(f + 96)
                if _str_is(errs, "strict") != 0:
                    rt.free(st)
                    rt.free(outbuf)
                    rt.free(raw)
                    rt.pa_raise_c("UnicodeDecodeError", "invalid byte sequence")
                    return 0
                if _str_is(errs, "replace") != 0:
                    rep: int = rt.malloc(3)
                    _wr8(rep, 0xEF)
                    _wr8(rep + 1, 0xBF)
                    _wr8(rep + 2, 0xBD)
                    _dbuf_append(f, rep, 3, translate)
                    rt.free(rep)
                inp = _rd64(st + 0)
                inleft = _rd64(st + 8)
                skip = _utf8_seq_len(_rd8(inp))
                inp += 1
                inleft -= 1
                while skip > 1 and inleft > 0 and (_rd8(inp) & 0xC0) == 0x80:
                    inp += 1
                    inleft -= 1
                    skip -= 1
                _wr64(st + 0, inp)
                _wr64(st + 8, inleft)
                continue
            break
        rt.free(st)
        rt.free(outbuf)
    rt.free(raw)
    eof_now = 1 if (got == 0 if _rd64(f + 208) != 0 else got < want) else 0
    if eof_now != 0:
        _wr64(f + 184, 1)
        if _rd64(f + 176) != 0:
            _wr64(f + 176, 0)
            nb2: int = rt.malloc(1)
            _wr8(nb2, 10)
            _dbuf_append(f, nb2, 1, 0)
            rt.free(nb2)
        if _rd64(f + 168) > 0:
            errs = _rd64(f + 96)
            if _str_is(errs, "strict") != 0:
                rt.pa_raise_c("UnicodeDecodeError", "unexpected end of data")
                return 0
            if _str_is(errs, "replace") != 0:
                rep2: int = rt.malloc(3)
                _wr8(rep2, 0xEF)
                _wr8(rep2 + 1, 0xBF)
                _wr8(rep2 + 2, 0xBD)
                _dbuf_append(f, rep2, 3, 0)
                rt.free(rep2)
            _wr64(f + 168, 0)
    return 1 if _rd64(f + 128) > 0 else 0


def _takec(f: int) -> int:
    if _rd64(f + 136) >= _rd64(f + 128) and _file_fill(f) == 0:
        return -1
    dpos = _rd64(f + 136)
    c = _rd8(_rd64(f + 120) + dpos)
    _wr64(f + 136, dpos + 1)
    _wr64(f + 192, _rd64(f + 192) + 1)
    return c


def _sync_raw(f: int) -> None:
    if _rd64(f + 32) != 0:
        return
    if _rd64(f + 136) >= _rd64(f + 128) and _rd64(f + 168) == 0 and _rd64(f + 176) == 0:
        return
    target = _rd64(f + 200) + _rd64(f + 136) + _rd64(f + 168)
    if rt.fseeko(_rd64(f + 0), target, 0) != 0:
        rt.pa_raise_c("OSError", "seek failed")
        return
    _wr64(f + 128, 0)
    _wr64(f + 136, 0)
    _wr64(f + 168, 0)
    _wr64(f + 176, 0)
    _wr64(f + 184, 0)
    _wr64(f + 200, target)
    if _rd64(f + 104) != 0:
        rt.iconv(_rd64(f + 104), 0, 0, 0, 0)
    if _rd64(f + 112) != 0:
        rt.iconv(_rd64(f + 112), 0, 0, 0, 0)


def _text_reset(f: int) -> None:
    fp = _rd64(f + 0)
    rt.fflush(fp)
    if rt.fseeko(fp, 0, 0) != 0:
        rt.pa_raise_c("OSError", "seek failed")
        return
    _wr64(f + 128, 0)
    _wr64(f + 136, 0)
    _wr64(f + 168, 0)
    _wr64(f + 176, 0)
    _wr64(f + 184, 0)
    _wr64(f + 192, 0)
    _wr64(f + 200, 0)
    if _rd64(f + 104) != 0:
        rt.iconv(_rd64(f + 104), 0, 0, 0, 0)
    if _rd64(f + 112) != 0:
        rt.iconv(_rd64(f + 112), 0, 0, 0, 0)


def _text_skip(f: int, target: int) -> int:
    while _rd64(f + 192) < target:
        if _rd64(f + 136) >= _rd64(f + 128) and _file_fill(f) == 0:
            break
        take = target - _rd64(f + 192)
        avail = _rd64(f + 128) - _rd64(f + 136)
        if take > avail:
            take = avail
        _wr64(f + 136, _rd64(f + 136) + take)
        _wr64(f + 192, _rd64(f + 192) + take)
    return _rd64(f + 192)


def _raw_pos(fp: int) -> int:
    pos: int = rt.ftello(fp)
    if pos < 0:
        rt.pa_raise_c("OSError", "tell failed")
    return pos


# ── Public exports ───────────────────────────────────────────────────────────
def file_destroy(p: int) -> None:
    fp = _rd64(p + 0)
    if fp != 0:
        rt.fclose(fp)
        _wr64(p + 0, 0)
    vb = _rd64(p + 64)
    if vb != 0:
        rt.free(vb)
    db = _rd64(p + 120)
    if db != 0:
        rt.free(db)
    if _rd64(p + 72) != 0:
        rt.pa_rc_dec(_rd64(p + 72))
    if _rd64(p + 80) != 0:
        rt.pa_rc_dec(_rd64(p + 80))
    if _rd64(p + 88) != 0:
        rt.pa_rc_dec(_rd64(p + 88))
    if _rd64(p + 96) != 0:
        rt.pa_rc_dec(_rd64(p + 96))
    if _rd64(p + 104) != 0:
        rt.iconv_close(_rd64(p + 104))
    if _rd64(p + 112) != 0:
        rt.iconv_close(_rd64(p + 112))


def pa_is_file(v: int) -> int:
    if _is_heap_val(v) == 0:
        return 0
    kind = _rd8(v - 32 + 24)
    sz = _rd32u(v - 32 + 20)
    return 1 if (kind == 18 and sz >= 216) else 0


def pa_file_open(path: int, fd: int, mode: int, buffering: int, newline: int, closefd: int) -> int:
    mp = _rd64(mode + 24) if mode != 0 else 0
    mlen = _rd64(mode + 8) if mode != 0 else 0
    if mode == 0:
        mres = 1
    else:
        mres = _mode_parse(mp, mlen)
    if mres == -1:
        rt.pa_raise_c("ValueError", "invalid open() mode")
        return 0
    if mres == -2:
        rt.pa_raise_c("ValueError", "invalid mode: exactly one of r/w/a/x expected")
        return 0
    if mres == -3:
        rt.pa_raise_c("ValueError", "invalid open() mode")
        return 0
    if mres == -4:
        rt.pa_raise_c("ValueError", "can't have text and binary mode at once")
        return 0
    base_code = mres & 255
    plus = (mres >> 8) & 1
    binm = (mres >> 9) & 1
    if buffering == 0 and binm == 0:
        rt.pa_raise_c("ValueError", "can't have unbuffered text I/O")
        return 0
    cmode: int = rt.malloc(8)
    cn = 0
    bch = 114 if base_code == 1 else (119 if base_code == 2 else (97 if base_code == 3 else 120))
    _wr8(cmode + cn, 119 if base_code == 4 else bch)
    cn += 1
    if base_code == 4:
        _wr8(cmode + cn, 120)
        cn += 1
    if plus != 0:
        _wr8(cmode + cn, 43)
        cn += 1
    if binm != 0:
        _wr8(cmode + cn, 98)
        cn += 1
    _wr8(cmode + cn, 0)
    fp = 0
    fdnum = fd
    if fd >= 0:
        fdc = fd
        if closefd == 0:
            fdc = rt.dup(fdc)
            if fdc < 0:
                rt.free(cmode)
                rt.pa_raise_c("OSError", "bad file descriptor")
                return 0
        fdnum = fdc
        fp = rt.fdopen(fdc, cmode)
        if fp == 0:
            rt.free(cmode)
            if closefd == 0:
                rt.close(fdc)
            rt.pa_raise_c("OSError", "cannot open file descriptor")
            return 0
    else:
        cp = _file_cstr(path)
        fp = rt.fopen(cp, cmode)
        err = _errno()
        rt.free(cp)
        if fp == 0:
            rt.free(cmode)
            _open_raise(path, err)
            return 0
        fdnum = rt.fileno(fp)
    rt.free(cmode)
    f: int = rt.rc_alloc(216, 0, 0, 18)
    rt.memset(f, 0, 216)
    _gc_pin(f)
    _wr64(f + 0, fp)
    _wr64(f + 8, fdnum)
    _wr64(f + 24, closefd)
    _wr64(f + 32, binm)
    st: int = rt.malloc(144)
    have_stat = 1 if (fdnum >= 0 and rt.fstat(fdnum, st) == 0) else 0
    is_reg = 1 if (have_stat != 0 and (_rd32u(st + 24) & 0xF000) == 0x8000) else 0
    rt.free(st)
    _wr64(f + 208, 1 if (have_stat != 0 and is_reg == 0) else 0)
    readable = 1 if (base_code == 1 or plus != 0) else 0
    writable = 1 if (base_code != 1 or plus != 0) else 0
    _wr64(f + 40, readable)
    _wr64(f + 48, writable)
    nl_mode = 1 if binm != 0 else (newline if (newline >= 0 and newline <= 4) else 0)
    _wr64(f + 56, nl_mode)
    _wr64(f + 72, path)
    if path != 0:
        rt.pa_rc_inc(path)
    nb: int = rt.malloc(4)
    nn = 0
    _wr8(nb + nn, bch)
    nn += 1
    if plus != 0:
        _wr8(nb + nn, 43)
        nn += 1
    if binm != 0:
        _wr8(nb + nn, 98)
        nn += 1
    mstr: int = rt.str_new_bytes(nb, nn)
    rt.free(nb)
    _wr64(f + 80, mstr)
    _wr64(f + 88, rt.str_new_c("utf-8", 5))
    _wr64(f + 96, rt.str_new_c("strict", 6))
    _gc_unpin(f)
    if buffering == 0:
        rt.setvbuf(fp, 0, 2, 0)
    elif buffering == 1:
        rt.setvbuf(fp, 0, 1, 0)
    elif buffering > 1:
        vb: int = rt.malloc(buffering)
        if vb == 0:
            rt.panic_c("out of memory")
        _wr64(f + 64, vb)
        rt.setvbuf(fp, vb, 0, buffering)
    elif is_reg != 0:
        vb2: int = rt.malloc(4096)
        if vb2 == 0:
            rt.panic_c("out of memory")
        _wr64(f + 64, vb2)
        rt.setvbuf(fp, vb2, 0, 4096)
    return f


def pa_file_config(f: int, enc: int, errors: int) -> None:
    if f == 0:
        return
    if enc != 0 and rt.pa_any_is_none(enc) != 0:
        enc = 0
    if errors != 0 and rt.pa_any_is_none(errors) != 0:
        errors = 0
    if _rd64(f + 32) != 0:
        if enc != 0 or errors != 0:
            rt.pa_raise_c("ValueError", "binary mode doesn't take an encoding/errors argument")
        return
    if enc != 0:
        e: int = _norm_lower(enc)
    else:
        e = rt.str_new_c("utf-8", 5)
    _gc_pin(e)
    if errors != 0:
        er: int = _norm_lower(errors)
    else:
        er = rt.str_new_c("strict", 6)
    _gc_unpin(e)
    if _str_is(er, "strict") == 0 and _str_is(er, "ignore") == 0 and _str_is(er, "replace") == 0:
        rt.pa_rc_dec(e)
        rt.pa_rc_dec(er)
        rt.pa_raise_c("LookupError", "unknown error handler name")
        return
    norm: int = rt.malloc(64)
    ed = _rd64(e + 24)
    el = _rd64(e + 8)
    nn = 0
    i = 0
    while i < el and nn < 63:
        c = _rd8(ed + i)
        if c == 45 or c == 95 or c == 32:
            i += 1
            continue
        if c >= 97 and c <= 122:
            c -= 32
        _wr8(norm + nn, c)
        nn += 1
        i += 1
    _wr8(norm + nn, 0)
    mapped = ""
    if rt.strcmp(norm, "LATIN1") == 0 or rt.strcmp(norm, "L1") == 0 or rt.strcmp(norm, "ISO88591") == 0 or rt.strcmp(norm, "88591") == 0:
        mapped = "ISO-8859-1"
    elif rt.strcmp(norm, "UTF16") == 0:
        mapped = "UTF-16"
    elif rt.strcmp(norm, "UTF16LE") == 0:
        mapped = "UTF-16LE"
    elif rt.strcmp(norm, "UTF16BE") == 0:
        mapped = "UTF-16BE"
    elif rt.strcmp(norm, "UTF32") == 0:
        mapped = "UTF-32"
    elif rt.strcmp(norm, "UTF32LE") == 0:
        mapped = "UTF-32LE"
    elif rt.strcmp(norm, "UTF32BE") == 0:
        mapped = "UTF-32BE"
    elif rt.strcmp(norm, "ASCII") == 0 or rt.strcmp(norm, "USASCII") == 0 or rt.strcmp(norm, "646") == 0:
        mapped = "ASCII"
    orig = _file_cstr(e)
    d = 0
    en = 0
    cd: int = rt.iconv_open_cc("UTF-8", orig)
    if cd != -1:
        ce: int = rt.iconv_open_cp(orig, "UTF-8")
        if ce != -1:
            d = cd
            en = ce
        else:
            rt.iconv_close(cd)
    if d == 0:
        cd = rt.iconv_open_cc("UTF-8", norm)
        if cd != -1:
            ce = rt.iconv_open_cp(norm, "UTF-8")
            if ce != -1:
                d = cd
                en = ce
            else:
                rt.iconv_close(cd)
    if d == 0 and rt.strlen_cstr(mapped) > 0:
        mp_buf: int = rt.malloc(32)
        ml = rt.strlen_cstr(mapped)
        rt.memcpy_cstr(mp_buf, mapped, ml + 1)
        cd = rt.iconv_open_cc("UTF-8", mp_buf)
        if cd != -1:
            ce = rt.iconv_open_cp(mp_buf, "UTF-8")
            if ce != -1:
                d = cd
                en = ce
            else:
                rt.iconv_close(cd)
        rt.free(mp_buf)
    rt.free(orig)
    rt.free(norm)
    if d == 0:
        rt.pa_rc_dec(e)
        rt.pa_rc_dec(er)
        rt.pa_raise_c("LookupError", "unknown encoding")
        return
    if _rd64(f + 104) != 0:
        rt.iconv_close(_rd64(f + 104))
    if _rd64(f + 112) != 0:
        rt.iconv_close(_rd64(f + 112))
    _wr64(f + 104, d)
    _wr64(f + 112, en)
    if _rd64(f + 88) != 0:
        rt.pa_rc_dec(_rd64(f + 88))
    if _rd64(f + 96) != 0:
        rt.pa_rc_dec(_rd64(f + 96))
    _wr64(f + 88, e)
    _wr64(f + 96, er)


def pa_file_read(f: int, n: int) -> int:
    if f != 0 and pa_is_file(f) == 0:
        return rt.pa_fileinst_read(f, n)
    fp = _file_check(f)
    if _rd64(f + 32) != 0:
        if n == 0:
            return rt.str_new_c("", 0)
        direct_n: int = -1
        if n > 0 and n <= 65536:
            direct_n = n
        else:
            cur: int = rt.ftello(fp)
            if cur >= 0 and rt.fseeko(fp, 0, 2) == 0:
                end: int = rt.ftello(fp)
                rt.fseeko(fp, cur, 0)
                if end > cur:
                    rem: int = end - cur
                    direct_n = n if (n >= 0 and n < rem) else rem
        if direct_n > 0:
            s: int = rt.str_alloc_raw(direct_n)
            sd: int = _rd64(s + 24)
            got: int = rt.fread(sd, 1, direct_n, fp)
            if got == 0:
                rt.pa_rc_dec(s)
                return rt.str_new_c("", 0)
            if got * 2 < direct_n:
                s2: int = rt.str_new_bytes(sd, got)
                rt.pa_rc_dec(s)
                return s2
            _wr64(s + 8, got)
            _wr64(s + 0, got)
            _wr8(sd + got, 0)
            return s
        buf = 0
        ln = 0
        cap = 0
        remain = 9223372036854775807 if n < 0 else n
        chunk: int = rt.malloc(65536)
        while remain > 0:
            want = remain if remain < 65536 else 65536
            got = rt.fread(chunk, 1, want, fp)
            if got == 0:
                break
            if ln + got > cap:
                ncap = cap if cap > 0 else 65536
                while ncap < ln + got:
                    ncap *= 2
                buf = rt.realloc(buf, ncap)
                if buf == 0:
                    rt.free(chunk)
                    rt.panic_c("out of memory")
                cap = ncap
            rt.memcpy(buf + ln, chunk, got)
            ln += got
            if n >= 0:
                remain -= got
            if got < want:
                break
        rt.free(chunk)
        if buf != 0:
            s = rt.str_new_bytes(buf, ln)
            rt.free(buf)
        else:
            s = rt.str_new_c("", 0)
        return s
    out = 0
    ln = 0
    cap = 0
    if n < 0:
        while 1 == 1:
            if _rd64(f + 136) >= _rd64(f + 128) and _file_fill(f) == 0:
                break
            take = _rd64(f + 128) - _rd64(f + 136)
            if ln + take > cap:
                ncap = cap if cap > 0 else 8192
                while ncap < ln + take:
                    ncap *= 2
                out = rt.realloc(out, ncap)
                if out == 0:
                    rt.panic_c("out of memory")
                cap = ncap
            rt.memcpy(out + ln, _rd64(f + 120) + _rd64(f + 136), take)
            _wr64(f + 136, _rd64(f + 136) + take)
            _wr64(f + 192, _rd64(f + 192) + take)
            ln += take
    else:
        chars = 0
        pend = 0
        while 1 == 1:
            if chars >= n and pend == 0:
                break
            if _rd64(f + 136) >= _rd64(f + 128) and _file_fill(f) == 0:
                break
            avail = _rd64(f + 128) - _rd64(f + 136)
            if ln + avail > cap:
                ncap = cap if cap > 0 else 8192
                while ncap < ln + avail:
                    ncap *= 2
                out = rt.realloc(out, ncap)
                if out == 0:
                    rt.panic_c("out of memory")
                cap = ncap
            dbuf = _rd64(f + 120)
            while _rd64(f + 136) < _rd64(f + 128):
                c = _rd8(dbuf + _rd64(f + 136))
                if (c & 0xC0) == 0x80:
                    if pend > 0:
                        pend -= 1
                else:
                    if pend > 0:
                        pend = 0
                    if chars >= n:
                        break
                    chars += 1
                    sl: int = rt.str_seq_len(c)
                    pend = sl - 1
                _wr8(out + ln, c)
                ln += 1
                _wr64(f + 136, _rd64(f + 136) + 1)
                _wr64(f + 192, _rd64(f + 192) + 1)
    if out != 0:
        s2: int = rt.str_new(out, ln)
        rt.free(out)
    else:
        s2 = rt.str_new_c("", 0)
    return s2


def pa_file_readline(f: int, size: int) -> int:
    if f != 0 and pa_is_file(f) == 0:
        return rt.pa_fileinst_readline(f, size)
    fp = _file_check(f)
    if _rd64(f + 32) != 0:
        buf = 0
        ln = 0
        cap = 0
        while size < 0 or ln < size:
            c: int = rt.fgetc(fp)
            if c == -1:
                break
            if ln + 1 > cap:
                ncap = cap * 2 if cap > 0 else 128
                buf = rt.realloc(buf, ncap)
                if buf == 0:
                    rt.panic_c("out of memory")
                cap = ncap
            _wr8(buf + ln, c)
            ln += 1
            if c == 10:
                break
        if buf != 0:
            s: int = rt.str_new_bytes(buf, ln)
            rt.free(buf)
        else:
            s = rt.str_new_c("", 0)
        return s
    buf = 0
    ln = 0
    cap = 0
    chars = 0
    pend = 0
    while 1 == 1:
        if size >= 0 and chars >= size and pend == 0:
            break
        c = _takec(f)
        if c < 0:
            break
        if ln + 1 > cap:
            ncap = cap * 2 if cap > 0 else 128
            buf = rt.realloc(buf, ncap)
            if buf == 0:
                rt.panic_c("out of memory")
            cap = ncap
        _wr8(buf + ln, c)
        ln += 1
        if (c & 0xC0) == 0x80:
            if pend > 0:
                pend -= 1
        else:
            if pend > 0:
                pend = 0
            chars += 1
            sl: int = rt.str_seq_len(c)
            pend = sl - 1
        if c == 10:
            break
    if buf != 0:
        s2: int = rt.str_new(buf, ln)
        rt.free(buf)
    else:
        s2 = rt.str_new_c("", 0)
    return s2


def pa_file_readlines(f: int, hint: int) -> int:
    if f != 0 and pa_is_file(f) == 0:
        return rt.pa_fileinst_readlines(f, hint)
    out: int = rt.pa_list_new(4, 1)
    _gc_pin(out)
    total = 0
    while 1 == 1:
        line = pa_file_readline(f, -1)
        if _rd64(line + 8) == 0:
            rt.pa_rc_dec(line)
            break
        rt.pa_list_append(out, line, 2)
        total += _rd64(line + 0)
        if hint > 0 and total >= hint:
            break
    _gc_unpin(out)
    return out


def _translate_write(f: int, s: int) -> int:
    nl = _rd64(f + 56)
    if nl != 3 and nl != 4:
        return s
    sn = _rd64(s + 8)
    sd = _rd64(s + 24)
    if nl == 3:
        out: int = rt.str_new(sd, sn)
        od = _rd64(out + 24)
        i = 0
        while i < sn:
            if _rd8(od + i) == 10:
                _wr8(od + i, 13)
            i += 1
        return out
    extra = 0
    i = 0
    while i < sn:
        if _rd8(sd + i) == 10:
            extra += 1
        i += 1
    out2: int = rt.str_alloc_raw(sn + extra)
    od2 = _rd64(out2 + 24)
    j = 0
    i = 0
    while i < sn:
        c = _rd8(sd + i)
        if c == 10:
            _wr8(od2 + j, 13)
            _wr8(od2 + j + 1, 10)
            j += 2
        else:
            _wr8(od2 + j, c)
            j += 1
        i += 1
    return rt.str_seal_n(out2, _rd64(s + 0) + extra)


def _write_bytes(f: int, p: int, n: int) -> None:
    if n <= 0:
        return
    fp = _rd64(f + 0)
    enc_cd = _rd64(f + 112)
    if enc_cd == 0:
        rt.fwrite(p, 1, n, fp)
        return
    outbuf: int = rt.malloc(16384)
    st: int = rt.malloc(32)
    _wr64(st + 0, p)
    _wr64(st + 8, n)
    while 1 == 1:
        _wr64(st + 16, outbuf)
        _wr64(st + 24, 16384)
        r: int = rt.iconv(enc_cd, st, st + 8, st + 16, st + 24)
        produced = 16384 - _rd64(st + 24)
        if produced > 0:
            rt.fwrite(outbuf, 1, produced, fp)
        if r != -1:
            break
        e = _errno()
        if e == 7:  # E2BIG
            continue
        if e == 22:  # EINVAL
            if _str_is(_rd64(f + 96), "strict") != 0:
                rt.free(st)
                rt.free(outbuf)
                rt.pa_raise_c("UnicodeEncodeError", "invalid UTF-8 input")
                return
            break
        if e == 84:  # EILSEQ
            errs = _rd64(f + 96)
            if _str_is(errs, "strict") != 0:
                rt.free(st)
                rt.free(outbuf)
                rt.pa_raise_c("UnicodeEncodeError", "character cannot be encoded in the target encoding")
                return
            if _str_is(errs, "replace") != 0:
                rt.fputc(63, fp)
            inp = _rd64(st + 0)
            inleft = _rd64(st + 8)
            skip = _utf8_seq_len(_rd8(inp))
            inp += 1
            inleft -= 1
            while skip > 1 and inleft > 0 and (_rd8(inp) & 0xC0) == 0x80:
                inp += 1
                inleft -= 1
                skip -= 1
            _wr64(st + 0, inp)
            _wr64(st + 8, inleft)
            continue
        break
    rt.free(st)
    rt.free(outbuf)


def pa_file_write(f: int, s: int) -> int:
    if f != 0 and pa_is_file(f) == 0:
        return rt.pa_fileinst_write(f, s)
    fp = _file_check(f)
    if _rd64(f + 32) != 0:
        return rt.fwrite(_rd64(s + 24), 1, _rd64(s + 8), fp)
    _sync_raw(f)
    t = _translate_write(f, s)
    _write_bytes(f, _rd64(t + 24), _rd64(t + 8))
    if t != s:
        rt.pa_rc_dec(t)
    _wr64(f + 192, _rd64(f + 192) + _rd64(s + 8))
    return _rd64(s + 0)


def pa_file_writelines(f: int, lines: int) -> None:
    if f != 0 and pa_is_file(f) == 0:
        rt.pa_fileinst_writelines(f, lines)
        return
    n = _rd64(lines + 0)
    d = _rd64(lines + 16)
    i = 0
    while i < n:
        pa_file_write(f, _rd64(d + i * 8))
        i += 1


def pa_file_seek(f: int, off: int, whence: int) -> int:
    if f != 0 and pa_is_file(f) == 0:
        return rt.pa_fileinst_seek(f, off, whence)
    fp = _file_check(f)
    if _rd64(f + 32) == 0 and _rd64(f + 40) != 0:
        if whence == 2:
            _text_reset(f)
            total = _text_skip(f, 9223372036854775807)
            target = total + off
            if target < 0:
                rt.pa_raise_c("OSError", "negative seek position")
                return 0
            if off != 0:
                _text_reset(f)
                _text_skip(f, target)
        else:
            cur = _rd64(f + 192) if whence == 1 else 0
            target = cur + off
            if target < 0:
                rt.pa_raise_c("OSError", "negative seek position")
                return 0
            _text_reset(f)
            _text_skip(f, target)
        return _rd64(f + 192)
    w = 1 if whence == 1 else (2 if whence == 2 else 0)
    if rt.fseeko(fp, off, w) != 0:
        rt.pa_raise_c("OSError", "seek failed")
        return 0
    _wr64(f + 128, 0)
    _wr64(f + 136, 0)
    _wr64(f + 168, 0)
    _wr64(f + 176, 0)
    _wr64(f + 184, 0)
    _wr64(f + 192, 0)
    if _rd64(f + 104) != 0:
        rt.iconv(_rd64(f + 104), 0, 0, 0, 0)
    if _rd64(f + 112) != 0:
        rt.iconv(_rd64(f + 112), 0, 0, 0, 0)
    return _raw_pos(fp)


def pa_file_tell(f: int) -> int:
    if f != 0 and pa_is_file(f) == 0:
        return rt.pa_fileinst_tell(f)
    fp = _file_check(f)
    if _rd64(f + 32) != 0 or _rd64(f + 40) == 0:
        return _raw_pos(fp)
    return _rd64(f + 192)


def pa_file_truncate(f: int, size: int) -> int:
    if f != 0 and pa_is_file(f) == 0:
        return rt.pa_fileinst_truncate(f, size)
    fp = _file_check(f)
    if size < 0:
        size = _raw_pos(fp)
    else:
        _sync_raw(f)
    rt.fflush(fp)
    if rt.ftruncate(rt.fileno(fp), size) != 0:
        rt.pa_raise_c("OSError", "truncate failed")
    return size


def pa_file_fileno(f: int) -> int:
    if f != 0 and pa_is_file(f) == 0:
        return rt.pa_fileinst_fileno(f)
    return rt.fileno(_file_check(f))


def pa_file_isatty(f: int) -> int:
    if f != 0 and pa_is_file(f) == 0:
        return rt.pa_fileinst_isatty(f)
    return 1 if rt.isatty(rt.fileno(_file_check(f))) != 0 else 0


def pa_file_readable(f: int) -> int:
    if f != 0 and pa_is_file(f) == 0:
        return rt.pa_fileinst_readable(f)
    return _rd64(f + 40) if f != 0 else 0


def pa_file_writable(f: int) -> int:
    if f != 0 and pa_is_file(f) == 0:
        return rt.pa_fileinst_writable(f)
    return _rd64(f + 48) if f != 0 else 0


def pa_file_seekable(f: int) -> int:
    if f != 0 and pa_is_file(f) == 0:
        return rt.pa_fileinst_seekable(f)
    if f == 0 or _rd64(f + 0) == 0 or _rd64(f + 16) != 0:
        return 0
    return 1 if rt.fseeko(_rd64(f + 0), 0, 1) == 0 else 0


def pa_file_closed(f: int) -> int:
    if f != 0 and pa_is_file(f) == 0:
        return rt.pa_fileinst_closed(f)
    return _rd64(f + 16) if f != 0 else 1


def pa_file_name(f: int) -> int:
    if f != 0 and pa_is_file(f) == 0:
        return rt.pa_fileinst_name(f)
    if f == 0:
        return rt.str_new_c("", 0)
    nm = _rd64(f + 72)
    if nm != 0:
        return rt.str_new(_rd64(nm + 24), _rd64(nm + 8))
    return rt.pa_str_from_i64(_rd64(f + 8))


def pa_file_mode(f: int) -> int:
    if f != 0 and pa_is_file(f) == 0:
        return rt.pa_fileinst_mode(f)
    m = _rd64(f + 80) if f != 0 else 0
    if m == 0:
        return rt.str_new_c("", 0)
    return rt.str_new(_rd64(m + 24), _rd64(m + 8))


def pa_file_encoding(f: int) -> int:
    if f != 0 and pa_is_file(f) == 0:
        return rt.pa_fileinst_encoding(f)
    e = _rd64(f + 88) if f != 0 else 0
    if e == 0:
        return rt.str_new_c("", 0)
    return rt.str_new(_rd64(e + 24), _rd64(e + 8))


def pa_file_errors(f: int) -> int:
    if f != 0 and pa_is_file(f) == 0:
        return rt.pa_fileinst_errors(f)
    e = _rd64(f + 96) if f != 0 else 0
    if e == 0:
        return rt.str_new_c("", 0)
    return rt.str_new(_rd64(e + 24), _rd64(e + 8))


def pa_file_close(f: int) -> None:
    if f != 0 and pa_is_file(f) == 0:
        rt.pa_fileinst_close(f)
        return
    if f == 0 or _rd64(f + 0) == 0:
        return
    rt.fclose(_rd64(f + 0))
    _wr64(f + 0, 0)
    _wr64(f + 16, 1)


def pa_file_flush(f: int) -> None:
    if f != 0 and pa_is_file(f) == 0:
        rt.pa_fileinst_flush(f)
        return
    rt.fflush(_file_check(f))


def pa_sys_stream(which: int) -> int:
    if which < 0 or which > 2:
        return 0
    tab: int = rt.pa_sh_sys_streams_ptr
    cached = _rd64(tab + which * 8)
    if cached != 0:
        return cached
    fp: int = rt.stdin if which == 0 else (rt.stdout if which == 1 else rt.stderr)
    f: int = rt.rc_alloc(216, 0, 0, 18)
    rt.memset(f, 0, 216)
    _gc_pin(f)
    _wr64(f + 0, fp)
    _wr64(f + 8, which)
    _wr64(f + 24, 1)
    _wr64(f + 208, _fd_streaming(which))
    _wr64(f + 40, 1 if which == 0 else 0)
    _wr64(f + 48, 0 if which == 0 else 1)
    _wr64(f + 56, 0)
    if which == 0:
        nm: int = rt.str_new_c("<stdin>", 7)
    elif which == 1:
        nm = rt.str_new_c("<stdout>", 8)
    else:
        nm = rt.str_new_c("<stderr>", 8)
    _wr64(f + 72, nm)
    _wr64(f + 80, rt.str_new_c("r" if which == 0 else "w", 1))
    _gc_unpin(f)
    _wr32(f - 32 + 16, -2147483648)  # 0x80000000 IMMORTAL
    _wr64(tab + which * 8, f)
    return f


def pa_input(prompt: int) -> int:
    so: int = rt.stdout
    if prompt != 0 and _rd64(prompt + 8) > 0:
        rt.fwrite(_rd64(prompt + 24), 1, _rd64(prompt + 8), so)
        rt.fflush(so)
    f = pa_sys_stream(0)
    line = pa_file_readline(f, -1)
    if _rd64(line + 8) == 0 and _rd64(f + 184) != 0:
        rt.pa_rc_dec(line)
        rt.pa_raise_c("EOFError", "EOF when reading a line")
        return 0
    ln = _rd64(line + 8)
    ld = _rd64(line + 24)
    if ln > 0 and _rd8(ld + ln - 1) == 10:
        out: int = rt.str_new(ld, ln - 1)
        rt.pa_rc_dec(line)
        return out
    return line
