# Self-hosted language-gaps module (Phase 7 Wave 3).
#
# Replaces the registry, exception-class and file-like dispatch parts of
# bootstrap/runtime_selfhost_lang_finish.c; traceback RC objects (pa_exc_info,
# pa_tb_frames) stay in the thin C bridge.
# .bss globals: pa_lang_gaps_rt (4B, exported), pa_sh_exc_class_regs (8B),
# pa_sh_method_regs (8B); pointer aliases are emitted by runtime_selfhost_modules.py.
cimport rt_abi as rt


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _wr64(addr: int, v: int) -> None:
    p: ptr[int] = addr
    p[0] = v


def _rd8(addr: int) -> int:
    p: ptr[u8] = addr
    v: int = p[0]
    return v


def _wr32(addr: int, v: int) -> None:
    p: ptr[i32] = addr
    p[0] = v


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


def _cstr_eq(a: int, b: int) -> int:
    na: int = rt.strlen(a)
    nb: int = rt.strlen(b)
    if na != nb:
        return 0
    if na == 0:
        return 1
    if rt.memcmp(a, b, na) == 0:
        return 1
    return 0


def _tail_off(s: int, n: int) -> int:
    i = 0
    off = 0
    while i < n:
        c = _rd8(s + i)
        if c == 0:
            return off
        if c == 46:
            off = i + 1
        i += 1
    return off


def _lang_as_class(p: int) -> int:
    if _is_heap_val(p) == 0:
        return 0
    if _rd64(p) == 0x434C415300000001:
        return p
    return 0


def _lang_plain_name(q: int) -> int:
    if rt.pa_exc_is_registered(q) != 0:
        return q
    n: int = rt.strlen(q)
    return q + _tail_off(q, n)


def _exc_type_name(c: int) -> int:
    cn = _rd64(c + 32)
    plain = _lang_plain_name(_rd64(cn + 24))
    n: int = rt.strlen(plain)
    return rt.str_new(plain, n)


def pa_lang_gaps_enable() -> None:
    _wr32(rt.pa_sh_lang_gaps_rt_ptr, 1)


def pa_exc_class_obj(name: int) -> int:
    if name == 0:
        rt.pa_raise_c("ValueError", "exception class name too long")
        return 0
    ln = _rd64(name + 8)
    if ln < 0 or ln >= 128:
        rt.pa_raise_c("ValueError", "exception class name too long")
        return 0
    buf: int = rt.malloc(128)
    rt.memcpy(buf, _rd64(name + 24), ln)
    p: ptr[u8] = buf + ln
    p[0] = 0
    head_ptr: int = rt.pa_sh_exc_class_regs_ptr
    r = _rd64(head_ptr)
    while r != 0:
        if _cstr_eq(_rd64(r + 0), buf) != 0:
            cls = _rd64(r + 8)
            rt.pa_rc_inc(cls)
            rt.free(buf)
            return cls
        r = _rd64(r + 16)
    node: int = rt.malloc(24)
    nbuf: int = rt.malloc(ln + 1)
    rt.memcpy(nbuf, buf, ln + 1)
    _wr64(node + 0, nbuf)
    _wr64(node + 8, 0)
    _wr64(node + 16, _rd64(head_ptr))
    _wr64(head_ptr, node)
    rt.pa_gc_add_roots(node + 8, 1)
    nm = rt.str_new(buf, ln)
    cls = rt.pa_class_new(-1, 0, 0, nm)
    _wr64(node + 8, cls)
    rt.pa_rc_inc(cls)
    rt.free(buf)
    return cls


def pa_is_class_obj(v: int) -> int:
    if _lang_as_class(v) != 0:
        return 1
    return 0


def pa_exc_class_is_a(name: int, cls: int) -> int:
    if name == 0:
        return 0
    if rt.pa_is_str(name) == 0:
        rt.pa_raise_c("TypeError", "issubclass() arg 1 must be a class")
        return 0
    c = _lang_as_class(cls)
    if c == 0 or _rd64(c + 32) == 0:
        rt.pa_raise_c("TypeError", "issubclass() arg 2 must be a class or tuple of classes")
        return 0
    ln = _rd64(name + 8)
    if ln < 0 or ln >= 128:
        return 0
    buf: int = rt.malloc(128)
    rt.memcpy(buf, _rd64(name + 24), ln)
    p: ptr[u8] = buf + ln
    p[0] = 0
    cn = _rd64(c + 32)
    plain = _lang_plain_name(_rd64(cn + 24))
    res = rt.exc_is_a(buf, plain)
    rt.free(buf)
    if res != 0:
        return 1
    return 0


def pa_exc_subclass(a: int, b: int) -> int:
    ca = _lang_as_class(a)
    cb = _lang_as_class(b)
    if ca == 0 or _rd64(ca + 32) == 0:
        rt.pa_raise_c("TypeError", "issubclass() arg 1 must be a class")
        return 0
    if cb == 0 or _rd64(cb + 32) == 0:
        rt.pa_raise_c("TypeError", "issubclass() arg 2 must be a class or tuple of classes")
        return 0
    pa = _lang_plain_name(_rd64(_rd64(ca + 32) + 24))
    pb = _lang_plain_name(_rd64(_rd64(cb + 32) + 24))
    if rt.exc_is_a(pa, pb) != 0:
        return 1
    return 0


def pa_exc_class_value_new(cls: int, msg: int) -> int:
    c = _lang_as_class(cls)
    if c == 0 or _rd64(c + 32) == 0:
        rt.pa_raise_c("TypeError", "exceptions must derive from BaseException")
        return 0
    tn = _exc_type_name(c)
    rt.pa_rc_temp(tn)
    v = rt.pa_exc_value_new(tn, msg)
    rt.pa_rc_temp_take(tn)
    rt.pa_rc_dec(tn)
    return v


def pa_exc_class_value_new_args(cls: int, args: int) -> int:
    c = _lang_as_class(cls)
    if c == 0 or _rd64(c + 32) == 0:
        rt.pa_raise_c("TypeError", "exceptions must derive from BaseException")
        return 0
    tn = _exc_type_name(c)
    rt.pa_rc_temp(tn)
    v = rt.pa_exc_value_new_args(tn, args)
    rt.pa_rc_temp_take(tn)
    rt.pa_rc_dec(tn)
    return v


def _strdup(s: int) -> int:
    n = _rd64(s + 8)
    buf: int = rt.malloc(n + 1)
    rt.memcpy(buf, _rd64(s + 24), n)
    p: ptr[u8] = buf + n
    p[0] = 0
    return buf


def pa_method_register(qual: int, meth: int, slot: int) -> None:
    if qual == 0 or meth == 0 or slot < 0:
        return
    node: int = rt.malloc(32)
    _wr64(node + 0, _strdup(qual))
    _wr64(node + 8, _strdup(meth))
    _wr64(node + 16, slot)
    head_ptr: int = rt.pa_sh_method_regs_ptr
    _wr64(node + 24, _rd64(head_ptr))
    _wr64(head_ptr, node)


def _method_lookup(qual: int, meth: int) -> int:
    head_ptr: int = rt.pa_sh_method_regs_ptr
    r = _rd64(head_ptr)
    while r != 0:
        if _cstr_eq(_rd64(r + 0), qual) != 0 and _cstr_eq(_rd64(r + 8), meth) != 0:
            return r
        r = _rd64(r + 24)
    return 0


def _method_fn(obj: int, meth: int) -> int:
    if _is_heap_val(obj) != 0:
        h = obj - 32
        if _rd8(h + 24) == 5:
            vt = _rd64(obj)
            if vt != 0:
                mro = _rd64(vt - 80)
                n = _rd64(mro) if mro != 0 else 0
                i = 1
                while i <= n:
                    m = _rd64(mro + i * 8)
                    if m != 0:
                        cn = _rd64(m + 32)
                        if cn != 0:
                            r = _method_lookup(cn, meth)
                            if r != 0:
                                own = _rd64(m + 24)
                                k = _rd64(own) if own != 0 else 0
                                found = 0
                                j = 1
                                while j <= k and found == 0:
                                    if _rd64(own + j * 8) == _rd64(r + 16):
                                        found = 1
                                    j += 1
                                if found != 0:
                                    ovt = _rd64(m + 16)
                                    if ovt != 0:
                                        fn = _rd64(ovt + _rd64(r + 16) * 8)
                                        if fn != 0:
                                            return fn
                    i += 1
    buf: int = rt.malloc(192)
    rt.snprintf_s(buf, 192, "object has no attribute '%s'", meth)
    rt.pa_raise_c_ptr("AttributeError", buf)
    return 0


def pa_method_call0(obj: int, name: int) -> int:
    if name == 0:
        rt.pa_raise_c("AttributeError", "method name too long")
        return 0
    ln = _rd64(name + 8)
    if ln < 0 or ln >= 128:
        rt.pa_raise_c("AttributeError", "method name too long")
        return 0
    meth: int = rt.malloc(128)
    rt.memcpy(meth, _rd64(name + 24), ln)
    p: ptr[u8] = meth + ln
    p[0] = 0
    if obj == 0:
        buf: int = rt.malloc(192)
        rt.snprintf_s(buf, 192, "'NoneType' object has no attribute '%s'", meth)
        rt.pa_raise_c_ptr("AttributeError", buf)
        return 0
    if rt.pa_is_file(obj) != 0:
        if rt.strcmp(meth, "close") == 0:
            rt.pa_file_close(obj)
            return 0
        buf2: int = rt.malloc(192)
        rt.snprintf_s(buf2, 192, "'file' object has no attribute '%s'", meth)
        rt.pa_raise_c_ptr("AttributeError", buf2)
        return 0
    fn = _method_fn(obj, meth)
    rt.free(meth)
    return rt.pa_call_fn1(fn, obj)


def _method_name_buf(code: int) -> int:
    buf: int = rt.malloc(16)
    if code == 0:
        rt.memcpy_cstr(buf, "read", 5)
    elif code == 1:
        rt.memcpy_cstr(buf, "readline", 9)
    elif code == 2:
        rt.memcpy_cstr(buf, "readlines", 10)
    elif code == 3:
        rt.memcpy_cstr(buf, "write", 6)
    elif code == 4:
        rt.memcpy_cstr(buf, "writelines", 11)
    elif code == 5:
        rt.memcpy_cstr(buf, "seek", 5)
    elif code == 6:
        rt.memcpy_cstr(buf, "tell", 5)
    elif code == 7:
        rt.memcpy_cstr(buf, "truncate", 9)
    elif code == 8:
        rt.memcpy_cstr(buf, "close", 6)
    elif code == 9:
        rt.memcpy_cstr(buf, "flush", 6)
    elif code == 10:
        rt.memcpy_cstr(buf, "closed", 7)
    elif code == 11:
        rt.memcpy_cstr(buf, "fileno", 7)
    elif code == 12:
        rt.memcpy_cstr(buf, "isatty", 7)
    elif code == 13:
        rt.memcpy_cstr(buf, "readable", 9)
    elif code == 14:
        rt.memcpy_cstr(buf, "writable", 9)
    else:
        rt.memcpy_cstr(buf, "seekable", 9)
    return buf


def pa_fileinst_read(v: int, n: int) -> int:
    meth = _method_name_buf(0)
    fn = _method_fn(v, meth)
    rt.free(meth)
    return rt.pa_call_fn2(fn, v, n)


def pa_fileinst_readline(v: int, n: int) -> int:
    meth = _method_name_buf(1)
    fn = _method_fn(v, meth)
    rt.free(meth)
    return rt.pa_call_fn2(fn, v, n)


def pa_fileinst_readlines(v: int, hint: int) -> int:
    meth = _method_name_buf(2)
    fn = _method_fn(v, meth)
    rt.free(meth)
    return rt.pa_call_fn2(fn, v, hint)


def pa_fileinst_write(v: int, s: int) -> int:
    meth = _method_name_buf(3)
    fn = _method_fn(v, meth)
    rt.free(meth)
    return rt.pa_call_fn2(fn, v, s)


def pa_fileinst_writelines(v: int, l: int) -> None:
    meth = _method_name_buf(4)
    fn = _method_fn(v, meth)
    rt.free(meth)
    rt.pa_call_fn2(fn, v, l)


def pa_fileinst_seek(v: int, off: int, whence: int) -> int:
    meth = _method_name_buf(5)
    fn = _method_fn(v, meth)
    rt.free(meth)
    return rt.pa_call_fn3(fn, v, off, whence)


def pa_fileinst_tell(v: int) -> int:
    meth = _method_name_buf(6)
    fn = _method_fn(v, meth)
    rt.free(meth)
    return rt.pa_call_fn1(fn, v)


def pa_fileinst_truncate(v: int, size: int) -> int:
    meth = _method_name_buf(7)
    fn = _method_fn(v, meth)
    rt.free(meth)
    return rt.pa_call_fn2(fn, v, size)


def pa_fileinst_close(v: int) -> None:
    meth = _method_name_buf(8)
    fn = _method_fn(v, meth)
    rt.free(meth)
    rt.pa_call_fn1(fn, v)


def pa_fileinst_flush(v: int) -> None:
    meth = _method_name_buf(9)
    fn = _method_fn(v, meth)
    rt.free(meth)
    rt.pa_call_fn1(fn, v)


def pa_fileinst_closed(v: int) -> int:
    meth = _method_name_buf(10)
    fn = _method_fn(v, meth)
    rt.free(meth)
    return rt.pa_call_fn1(fn, v)


def pa_fileinst_fileno(v: int) -> int:
    meth = _method_name_buf(11)
    fn = _method_fn(v, meth)
    rt.free(meth)
    return rt.pa_call_fn1(fn, v)


def pa_fileinst_isatty(v: int) -> int:
    meth = _method_name_buf(12)
    fn = _method_fn(v, meth)
    rt.free(meth)
    return rt.pa_call_fn1(fn, v)


def pa_fileinst_readable(v: int) -> int:
    meth = _method_name_buf(13)
    fn = _method_fn(v, meth)
    rt.free(meth)
    return rt.pa_call_fn1(fn, v)


def pa_fileinst_writable(v: int) -> int:
    meth = _method_name_buf(14)
    fn = _method_fn(v, meth)
    rt.free(meth)
    return rt.pa_call_fn1(fn, v)


def pa_fileinst_seekable(v: int) -> int:
    meth = _method_name_buf(15)
    fn = _method_fn(v, meth)
    rt.free(meth)
    return rt.pa_call_fn1(fn, v)


def pa_fileinst_name(v: int) -> int:
    rt.pa_raise_c("AttributeError", "file-like object has no attribute 'name'")
    return 0


def pa_fileinst_mode(v: int) -> int:
    rt.pa_raise_c("AttributeError", "file-like object has no attribute 'mode'")
    return 0


def pa_fileinst_encoding(v: int) -> int:
    rt.pa_raise_c("AttributeError", "file-like object has no attribute 'encoding'")
    return 0


def pa_fileinst_errors(v: int) -> int:
    rt.pa_raise_c("AttributeError", "file-like object has no attribute 'errors'")
    return 0
