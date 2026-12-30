# Self-hosted regex compiler, cache, backtracking VM, and cursor operations.
# Replaces bootstrap/runtime_selfhost_re_finish.c (closing Phase 2, 0 C bridge).
# Uses private .bss globals (pa_sh_re_cache, pa_sh_re_cache_stamp,
# pa_sh_re_cache_mutex) plus .data pointer aliases emitted by compile_module().
cimport rt_abi as rt


# ── Flags & Limits ───────────────────────────────────────────────────────────
# RE_I=2, RE_M=8, RE_S=16, RE_X=64, RE_STEP_LIMIT=200000000
# RE_CACHE_SLOTS=8, PYADAMAS_RC_OBJ_MATCH=26, PYADAMAS_RC_OBJ_REGEX=27

# Opcodes:
# RE_CHAR=1, RE_ANY=2, RE_CLASS=3, RE_SPLIT=4, RE_JMP=5, RE_SAVE=6,
# RE_MATCH=7, RE_MATCH_TOP=8, RE_BOL=9, RE_EOL=10, RE_WORDB=11,
# RE_BOS=12, RE_EOS=13, RE_BACKREF=14, RE_ASSERT=15, RE_ATOMIC=16, RE_LOOP=17
#
# Assert kinds: AS_LA_POS=0, AS_LA_NEG=1, AS_LB_POS=2, AS_LB_NEG=3
#
# AST node kinds:
# N_EMPTY=1, N_CHAR=2, N_ANY=3, N_CLASS=4, N_ALT=5, N_STAR=6, N_PLUS=7,
# N_OPT=8, N_REPEAT=9, N_GROUP=10, N_BOL=11, N_EOL=12, N_WORDB=13,
# N_BOS=14, N_EOS=15, N_BACKREF=16, N_ASSERT=17, N_ATOMIC=18

# ── Layouts (all 8-byte aligned integer words for simplicity & safety) ───────
# ReInst (80B): [0]=op, [1]=x, [2]=y, [3]=ch, [4]=flags, [5]=aux, [48..79]=cls[32]
# ReAnalysis (56B): [0]=first_kind, [1]=litlen, [2]=lit_ptr, [24..55]=first[32]
# ReProg (64B): [0]=code, [1]=n, [2]=cap, [3]=ngroups, [4]=flags, [5]=names, [6]=nnames, [7]=an
# ReNode (128B): [0]=kind, [1]=ch, [2]=min, [3]=max, [4]=greedy, [5]=group,
#                [6]=negate, [7]=flags, [8]=sub, [9]=a, [10]=b, [11]=next, [96..127]=cls[32]
# ReParser (88B): [0]=p, [1]=len, [2]=pos, [3]=flags, [4]=ngroups, [5]=err,
#                 [6]=err_code, [7]=started, [8]=names, [9]=nnames, [10]=names_cap
# ReCtx (96B): [0]=s, [1]=len, [2]=pos, [3]=flags, [4]=caps, [5]=ncap,
#              [6]=steps, [7]=err, [8]=ep_pc, [9]=ep_pos, [10]=full, [11]=reject_empty
# ReCacheEnt (104B): [0]=key, [1]=keylen, [2]=flags, [3]=refs, [4]=stamp, [40..103]=prog
# PyAdamasRegex (72B): [0..63]=prog, [64]=pat
# ReMatchCursor (56B): [0]=lease, [1]=prog, [2]=text, [3]=mark, [4]=pos, [5]=retry, [6]=caps
# ReBuf (24B): [0]=p, [1]=n, [2]=cap


def _re_alloc(n: int) -> int:
    sz = n if n > 0 else 1
    p: int = rt.malloc(sz)
    if p == 0:
        rt.panic_c("out of memory")
    return p


def _re_calloc(n: int) -> int:
    sz = n if n > 0 else 1
    p: int = rt.calloc(sz, 1)
    if p == 0:
        rt.panic_c("out of memory")
    return p


def _re_realloc(p: int, n: int) -> int:
    sz = n if n > 0 else 1
    q: int = rt.realloc(p, sz)
    if q == 0:
        rt.panic_c("out of memory")
    return q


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


def _re_raise_err(code: int) -> None:
    if code == 1:
        rt.pa_raise_c("ValueError", "redefinition of group name")
    elif code == 2:
        rt.pa_raise_c("ValueError", "bad escape at end of pattern")
    elif code == 3:
        rt.pa_raise_c("ValueError", "unterminated character set")
    elif code == 4:
        rt.pa_raise_c("ValueError", "unterminated group name")
    elif code == 5:
        rt.pa_raise_c("ValueError", "unknown group name")
    elif code == 6:
        rt.pa_raise_c("ValueError", "unknown extension ?P")
    elif code == 7:
        rt.pa_raise_c("ValueError", "unknown extension ?<")
    elif code == 8:
        rt.pa_raise_c("ValueError", "conditional groups are not supported yet")
    elif code == 9:
        rt.pa_raise_c("ValueError", "unknown extension")
    elif code == 10:
        rt.pa_raise_c("ValueError", "global flags not at the start of the expression")
    elif code == 11:
        rt.pa_raise_c("ValueError", "missing ')'")
    elif code == 12:
        rt.pa_raise_c("ValueError", "bad inline flags")
    elif code == 13:
        rt.pa_raise_c("ValueError", "invalid group reference")
    elif code == 14:
        rt.pa_raise_c("ValueError", "nothing to repeat")
    elif code == 15:
        rt.pa_raise_c("ValueError", "bad repeat count")
    elif code == 16:
        rt.pa_raise_c("ValueError", "bad repeat range")
    elif code == 17:
        rt.pa_raise_c("ValueError", "unexpected ')'")
    else:
        rt.pa_raise_c("ValueError", "bad pattern")


# ── Pure VM primitives (from runtime/selfhost/re_finish.py) ──────────────────

def _is_word(c: int) -> int:
    if c >= 48 and c <= 57:
        return 1
    if c >= 65 and c <= 90:
        return 1
    if c >= 97 and c <= 122:
        return 1
    if c == 95:
        return 1
    return 0


def _fold_eq(a: int, b: int) -> int:
    if a >= 65 and a <= 90:
        a += 32
    if b >= 65 and b <= 90:
        b += 32
    if a == b:
        return 1
    return 0


def _utf8_step(s: ptr[u8], pos: int, n: int) -> int:
    if pos < 0 or pos >= n:
        return 1
    b: int = s[pos]
    if b < 128:
        return 1
    w = 1
    if b >= 194 and b <= 223:
        w = 2
    elif b >= 224 and b <= 239:
        w = 3
    elif b >= 240 and b <= 244:
        w = 4
    else:
        return 1
    if pos + w > n:
        return 1
    i = 1
    while i < w:
        if (s[pos + i] & 192) != 128:
            return 1
        i += 1
    return w


def _utf8_prev(s: ptr[u8], pos: int, floor: int) -> int:
    if pos <= floor:
        return floor
    q = pos - 1
    while q > floor and (s[q] & 192) == 128:
        q -= 1
    return q


def _test_bit(cls: ptr[u8], c: int) -> int:
    if c < 0 or c > 255:
        return 0
    b: int = cls[c >> 3]
    return (b >> (c & 7)) & 1


def _set_bit(cls: ptr[u8], c: int) -> None:
    if c < 0 or c > 255:
        return
    idx = c >> 3
    b: int = cls[idx]
    cls[idx] = b | (1 << (c & 7))


def _add_range(cls: ptr[u8], lo: int, hi: int) -> None:
    c = lo
    while c <= hi:
        _set_bit(cls, c)
        c += 1


def _add_fold(cls: ptr[u8], c: int, flags: int) -> None:
    _set_bit(cls, c)
    if (flags & 2) != 0:
        if c >= 65 and c <= 90:
            _set_bit(cls, c + 32)
        if c >= 97 and c <= 122:
            _set_bit(cls, c - 32)


def _add_class_set(cls: ptr[u8], kind: int, negate: int) -> None:
    tmp: ptr[u8] = _re_calloc(32)
    if kind == 100:
        _add_range(tmp, 48, 57)
    elif kind == 119:
        _add_range(tmp, 48, 57)
        _add_range(tmp, 65, 90)
        _add_range(tmp, 97, 122)
        _set_bit(tmp, 95)
    elif kind == 115:
        _set_bit(tmp, 32)
        _set_bit(tmp, 9)
        _set_bit(tmp, 10)
        _set_bit(tmp, 13)
        _set_bit(tmp, 12)
        _set_bit(tmp, 11)
    else:
        rt.free(tmp)
        return
    i = 0
    if negate != 0:
        while i < 32:
            tv: int = tmp[i]
            cv: int = cls[i]
            cls[i] = cv | ((tv ^ 255) & 255)
            i += 1
    else:
        while i < 32:
            tv: int = tmp[i]
            cv: int = cls[i]
            cls[i] = cv | tv
            i += 1
    rt.free(tmp)


# ── AST nodes ────────────────────────────────────────────────────────────────

def _node_new(kind: int) -> ptr[int]:
    n: ptr[int] = _re_calloc(128)
    n[0] = kind
    n[2] = 1
    n[3] = 1
    n[4] = 1
    n[5] = -1
    n[8] = -1
    return n


def _node_free(n_addr: int) -> None:
    cur = n_addr
    while cur != 0:
        n: ptr[int] = cur
        nxt = n[11]
        _node_free(n[9])
        _node_free(n[10])
        rt.free(cur)
        cur = nxt


def _node_maxlen1(n: ptr[int]) -> int:
    kind = n[0]
    if kind == 2 or kind == 3 or kind == 4:
        return 1
    if (kind == 1 or kind == 11 or kind == 12 or kind == 14 or
        kind == 15 or kind == 13 or kind == 17):
        return 0
    if kind == 16:
        return -1
    if kind == 10 or kind == 18:
        return _node_maxlen(n[9])
    if kind == 5:
        a = _node_maxlen(n[9])
        b = _node_maxlen(n[10])
        if a < 0 or b < 0:
            return -1
        if a > b:
            return a
        return b
    if kind == 6 or kind == 7:
        return -1
    if kind == 8:
        return _node_maxlen(n[9])
    if kind == 9:
        if n[3] < 0:
            return -1
        a = _node_maxlen(n[9])
        if a < 0:
            return -1
        return a * n[3]
    return -1


def _node_maxlen(n_addr: int) -> int:
    total = 0
    cur = n_addr
    while cur != 0:
        n: ptr[int] = cur
        m = _node_maxlen1(n)
        if m < 0:
            return -1
        total += m
        cur = n[11]
    return total


# ── Parser ───────────────────────────────────────────────────────────────────

def _peek(P: ptr[int]) -> int:
    pos = P[2]
    if pos < P[1]:
        s: ptr[u8] = P[0]
        c: int = s[pos]
        return c
    return -1


def _perr(P: ptr[int], code: int) -> None:
    if P[5] == 0:
        P[5] = 1
        P[6] = code


def _name_add(P: ptr[int], s_addr: int, slen: int, grp: int) -> None:
    nnames = P[9]
    names_base = P[8]
    i = 0
    while i < nnames:
        en = _rd64(names_base + i * 16)
        if rt.strlen(en) == slen and rt.memcmp(en, s_addr, slen) == 0:
            _perr(P, 1)
            return
        i += 1
    cap = P[10]
    if nnames == cap:
        cap = cap * 2 if cap != 0 else 4
        names_base = _re_realloc(names_base, cap * 16)
        P[8] = names_base
        P[10] = cap
    d: ptr[u8] = _re_alloc(slen + 1)
    if slen > 0:
        rt.memcpy(d, s_addr, slen)
    d[slen] = 0
    da: int = d
    _wr64(names_base + nnames * 16, da)
    _wr32(names_base + nnames * 16 + 8, grp)
    P[9] = nnames + 1


def _name_find(P: ptr[int], s_addr: int, slen: int) -> int:
    nnames = P[9]
    names_base = P[8]
    i = 0
    while i < nnames:
        en = _rd64(names_base + i * 16)
        if rt.strlen(en) == slen and rt.memcmp(en, s_addr, slen) == 0:
            return _rd32(names_base + i * 16 + 8)
        i += 1
    return -1


def _name_free_list(names_base: int, nnames: int) -> None:
    if names_base == 0:
        return
    i = 0
    while i < nnames:
        en = _rd64(names_base + i * 16)
        if en != 0:
            rt.free(en)
        i += 1
    rt.free(names_base)


def _skip_ws(P: ptr[int]) -> None:
    if (P[3] & 64) == 0:
        return
    s: ptr[u8] = P[0]
    ln = P[1]
    while True:
        c = _peek(P)
        if c == 32 or c == 9 or c == 10 or c == 13 or c == 12 or c == 11:
            P[2] = P[2] + 1
            continue
        if c == 35:
            while P[2] < ln and s[P[2]] != 10:
                P[2] = P[2] + 1
            continue
        return


def _hex_val(c: int) -> int:
    if c >= 48 and c <= 57:
        return c - 48
    if c >= 97 and c <= 102:
        return c - 87
    if c >= 65 and c <= 70:
        return c - 55
    return -1


def _flag_bit(c: int) -> int:
    if c == 105:
        return 2
    if c == 109:
        return 8
    if c == 115:
        return 16
    if c == 120:
        return 64
    if c == 97 or c == 76 or c == 117:
        return 0
    return -1


def _parse_escape(P: ptr[int], cls: ptr[u8], in_class: int) -> int:
    if P[2] >= P[1]:
        _perr(P, 2)
        return 92
    s: ptr[u8] = P[0]
    c: int = s[P[2]]
    P[2] = P[2] + 1
    if c == 100:
        _add_class_set(cls, 100, 0)
        return -1
    if c == 68:
        _add_class_set(cls, 100, 1)
        return -1
    if c == 119:
        _add_class_set(cls, 119, 0)
        return -1
    if c == 87:
        _add_class_set(cls, 119, 1)
        return -1
    if c == 115:
        _add_class_set(cls, 115, 0)
        return -1
    if c == 83:
        _add_class_set(cls, 115, 1)
        return -1
    if c == 110:
        return 10
    if c == 116:
        return 9
    if c == 114:
        return 13
    if c == 102:
        return 12
    if c == 118:
        return 11
    if c == 97:
        return 7
    if c == 98:
        if in_class != 0:
            return 8
        return -2
    if c == 66:
        if in_class != 0:
            return 66
        return -3
    if c == 65:
        if in_class != 0:
            return 65
        return -4
    if c == 90:
        if in_class != 0:
            return 90
        return -5
    if c == 122:
        if in_class != 0:
            return 122
        return -5
    if c == 120:
        if P[2] + 1 < P[1]:
            h = _hex_val(s[P[2]])
            l = _hex_val(s[P[2] + 1])
            if h >= 0 and l >= 0:
                P[2] = P[2] + 2
                return h * 16 + l
        return 120
    if c == 48:
        v = 0
        cnt = 0
        while cnt < 2:
            pc = _peek(P)
            if pc < 48 or pc > 55:
                break
            v = v * 8 + (pc - 48)
            P[2] = P[2] + 1
            cnt += 1
        return v
    if c >= 49 and c <= 57:
        if in_class != 0:
            v = c - 48
            cnt = 1
            while cnt < 3:
                pc = _peek(P)
                if pc < 48 or pc > 55:
                    break
                v = v * 8 + (pc - 48)
                P[2] = P[2] + 1
                cnt += 1
            return v & 255
        n = c - 48
        while True:
            pc = _peek(P)
            if pc < 48 or pc > 57:
                break
            d = n * 10 + (pc - 48)
            if d > 99:
                break
            n = d
            P[2] = P[2] + 1
        return -100 - n
    return c


def _parse_class(P: ptr[int]) -> int:
    n: ptr[int] = _node_new(4)
    n_addr: int = n
    n[7] = P[3]
    cls: ptr[u8] = n_addr + 96
    neg = 0
    if _peek(P) == 94:
        neg = 1
        P[2] = P[2] + 1
    s: ptr[u8] = P[0]
    ln = P[1]
    while P[2] < ln and _peek(P) != 93:
        c: int = s[P[2]]
        P[2] = P[2] + 1
        if c == 92:
            e = _parse_escape(P, cls, 1)
            if e >= 0:
                _add_fold(cls, e, P[3])
            continue
        if _peek(P) == 45 and P[2] + 1 < ln and s[P[2] + 1] != 93:
            P[2] = P[2] + 1
            hi: int = s[P[2]]
            P[2] = P[2] + 1
            if hi == 92:
                e = _parse_escape(P, cls, 1)
                hi = e if e >= 0 else 0
            if hi >= c:
                x = c
                while x <= hi:
                    _add_fold(cls, x, P[3])
                    x += 1
            else:
                _add_fold(cls, c, P[3])
                _add_fold(cls, 45, P[3])
                _add_fold(cls, hi, P[3])
            continue
        _add_fold(cls, c, P[3])
    if _peek(P) != 93:
        _perr(P, 3)
        _node_free(n_addr)
        e_node: int = _node_new(1)
        return e_node
    P[2] = P[2] + 1
    if neg != 0:
        i = 0
        while i < 32:
            cv: int = cls[i]
            cls[i] = (cv ^ 255) & 255
            i += 1
    return n_addr


def _parse_atom(P: ptr[int]) -> int:
    _skip_ws(P)
    c = _peek(P)
    if c < 0:
        e_node: int = _node_new(1)
        return e_node
    s: ptr[u8] = P[0]
    ln = P[1]
    if c == 40:
        P[2] = P[2] + 1
        grp = -1
        akind = -1
        atomic = 0
        if _peek(P) == 63:
            P[2] = P[2] + 1
            d = _peek(P)
            if d == 58:
                P[2] = P[2] + 1
            elif d == 35:
                P[2] = P[2] + 1
                while P[2] < ln and s[P[2]] != 41:
                    P[2] = P[2] + 1
                if P[2] < ln:
                    P[2] = P[2] + 1
                e_node: int = _node_new(1)
                return e_node
            elif d == 80:
                P[2] = P[2] + 1
                if _peek(P) == 60:
                    P[2] = P[2] + 1
                    ns = P[2]
                    while P[2] < ln and s[P[2]] != 62:
                        P[2] = P[2] + 1
                    if P[2] >= ln:
                        _perr(P, 4)
                        e_node: int = _node_new(1)
                        return e_node
                    nlen = P[2] - ns
                    P[2] = P[2] + 1
                    P[4] = P[4] + 1
                    grp = P[4]
                    _name_add(P, P[0] + ns, nlen, grp)
                elif _peek(P) == 61:
                    P[2] = P[2] + 1
                    ns = P[2]
                    while P[2] < ln and s[P[2]] != 41:
                        P[2] = P[2] + 1
                    nlen = P[2] - ns
                    if _peek(P) != 41:
                        _perr(P, 4)
                        e_node: int = _node_new(1)
                        return e_node
                    P[2] = P[2] + 1
                    g = _name_find(P, P[0] + ns, nlen)
                    if g < 0:
                        _perr(P, 5)
                        e_node: int = _node_new(1)
                        return e_node
                    r: ptr[int] = _node_new(16)
                    r[5] = g
                    r[7] = P[3]
                    ra: int = r
                    return ra
                else:
                    _perr(P, 6)
                    e_node: int = _node_new(1)
                    return e_node
            elif d == 61:
                P[2] = P[2] + 1
                akind = 0
            elif d == 33:
                P[2] = P[2] + 1
                akind = 1
            elif d == 60:
                P[2] = P[2] + 1
                if _peek(P) == 61:
                    P[2] = P[2] + 1
                    akind = 2
                elif _peek(P) == 33:
                    P[2] = P[2] + 1
                    akind = 3
                else:
                    _perr(P, 7)
                    e_node: int = _node_new(1)
                    return e_node
            elif d == 62:
                P[2] = P[2] + 1
                atomic = 1
            elif d == 40:
                _perr(P, 8)
                e_node: int = _node_new(1)
                return e_node
            else:
                add_f = 0
                del_f = 0
                neg_f = 0
                any_f = 0
                while True:
                    f = _peek(P)
                    if f == 45:
                        neg_f = 1
                        P[2] = P[2] + 1
                        continue
                    bit = _flag_bit(f)
                    if bit < 0:
                        break
                    any_f = 1
                    if neg_f != 0:
                        del_f = del_f | bit
                    else:
                        add_f = add_f | bit
                    P[2] = P[2] + 1
                if any_f == 0:
                    _perr(P, 9)
                    e_node: int = _node_new(1)
                    return e_node
                if _peek(P) == 41:
                    P[2] = P[2] + 1
                    if P[7] != 0:
                        _perr(P, 10)
                        e_node: int = _node_new(1)
                        return e_node
                    P[3] = (P[3] | add_f) & (del_f ^ (-1))
                    e_node: int = _node_new(1)
                    return e_node
                if _peek(P) == 58:
                    P[2] = P[2] + 1
                    saved = P[3]
                    P[3] = (P[3] | add_f) & (del_f ^ (-1))
                    child = _parse_alt(P)
                    if _peek(P) != 41:
                        _perr(P, 11)
                        _node_free(child)
                        e_node: int = _node_new(1)
                        return e_node
                    P[2] = P[2] + 1
                    P[3] = saved
                    gnode: ptr[int] = _node_new(10)
                    gnode[5] = -1
                    if child != 0:
                        gnode[9] = child
                    else:
                        ca: int = _node_new(1)
                        gnode[9] = ca
                    ga: int = gnode
                    return ga
                _perr(P, 12)
                e_node: int = _node_new(1)
                return e_node
        else:
            P[4] = P[4] + 1
            grp = P[4]
        child = _parse_alt(P)
        if _peek(P) != 41:
            _perr(P, 11)
            _node_free(child)
            e_node: int = _node_new(1)
            return e_node
        P[2] = P[2] + 1
        if akind >= 0:
            anode: ptr[int] = _node_new(17)
            anode[8] = akind
            anode[9] = child
            aa: int = anode
            return aa
        if atomic != 0:
            anode: ptr[int] = _node_new(18)
            anode[9] = child
            aa: int = anode
            return aa
        if grp < 0:
            gnode: ptr[int] = _node_new(10)
            gnode[5] = -1
            if child != 0:
                gnode[9] = child
            else:
                ca: int = _node_new(1)
                gnode[9] = ca
            ga: int = gnode
            return ga
        gnode: ptr[int] = _node_new(10)
        gnode[5] = grp
        gnode[9] = child
        ga: int = gnode
        return ga
    if c == 91:
        P[2] = P[2] + 1
        return _parse_class(P)
    if c == 46:
        P[2] = P[2] + 1
        n: ptr[int] = _node_new(3)
        n[7] = P[3]
        na: int = n
        return na
    if c == 94:
        P[2] = P[2] + 1
        n: ptr[int] = _node_new(11)
        n[7] = P[3]
        na: int = n
        return na
    if c == 36:
        P[2] = P[2] + 1
        n: ptr[int] = _node_new(12)
        n[7] = P[3]
        na: int = n
        return na
    if c == 92:
        P[2] = P[2] + 1
        tmp: ptr[u8] = _re_calloc(32)
        e = _parse_escape(P, tmp, 0)
        if e == -1:
            n: ptr[int] = _node_new(4)
            na: int = n
            n[7] = P[3]
            rt.memcpy(na + 96, tmp, 32)
            rt.free(tmp)
            return na
        rt.free(tmp)
        if e == -2:
            n: ptr[int] = _node_new(13)
            n[6] = 0
            na: int = n
            return na
        if e == -3:
            n: ptr[int] = _node_new(13)
            n[6] = 1
            na: int = n
            return na
        if e == -4:
            na: int = _node_new(14)
            return na
        if e == -5:
            na: int = _node_new(15)
            return na
        if e <= -100:
            g = -100 - e
            if g > P[4]:
                _perr(P, 13)
                e_node: int = _node_new(1)
                return e_node
            n: ptr[int] = _node_new(16)
            n[5] = g
            n[7] = P[3]
            na: int = n
            return na
        n: ptr[int] = _node_new(2)
        n[1] = e
        n[7] = P[3]
        na: int = n
        return na
    P[2] = P[2] + 1
    n: ptr[int] = _node_new(2)
    n[1] = c
    n[7] = P[3]
    na: int = n
    return na


def _atom_is_anchor(n_addr: int) -> int:
    if n_addr == 0:
        return 1
    n: ptr[int] = n_addr
    k = n[0]
    if k == 11 or k == 12 or k == 13 or k == 14 or k == 15 or k == 1:
        return 1
    return 0


def _parse_term(P: ptr[int]) -> int:
    atom = _parse_atom(P)
    _skip_ws(P)
    c = _peek(P)
    if (c == 42 or c == 43 or c == 63) and _atom_is_anchor(atom) != 0:
        _perr(P, 14)
        _node_free(atom)
        P[2] = P[2] + 1
        e_node: int = _node_new(1)
        return e_node
    if c == 42 or c == 43 or c == 63:
        P[2] = P[2] + 1
        lazy = 0
        poss = 0
        pc = _peek(P)
        if pc == 63:
            P[2] = P[2] + 1
            lazy = 1
        elif pc == 43:
            P[2] = P[2] + 1
            poss = 1
        nk = 6 if c == 42 else (7 if c == 43 else 8)
        n: ptr[int] = _node_new(nk)
        n[9] = atom
        n[4] = 0 if lazy != 0 else 1
        na: int = n
        if poss != 0:
            a: ptr[int] = _node_new(18)
            a[9] = na
            aa: int = a
            return aa
        return na
    if c == 123:
        save = P[2]
        P[2] = save + 1
        m = 0
        digits = 0
        while True:
            pc = _peek(P)
            if pc < 48 or pc > 57:
                break
            m = m * 10 + (pc - 48)
            P[2] = P[2] + 1
            digits = 1
        if digits == 0:
            P[2] = save
            return atom
        rn = m
        if _peek(P) == 44:
            P[2] = P[2] + 1
            if _peek(P) == 125:
                rn = -1
            else:
                rn = 0
                digits = 0
                while True:
                    pc = _peek(P)
                    if pc < 48 or pc > 57:
                        break
                    rn = rn * 10 + (pc - 48)
                    P[2] = P[2] + 1
                    digits = 1
                if digits == 0:
                    _perr(P, 15)
                    _node_free(atom)
                    e_node: int = _node_new(1)
                    return e_node
        if _peek(P) != 125:
            _perr(P, 15)
            _node_free(atom)
            e_node: int = _node_new(1)
            return e_node
        P[2] = P[2] + 1
        if rn >= 0 and rn < m:
            _perr(P, 16)
            _node_free(atom)
            e_node: int = _node_new(1)
            return e_node
        lazy = 0
        poss = 0
        pc = _peek(P)
        if pc == 63:
            P[2] = P[2] + 1
            lazy = 1
        elif pc == 43:
            P[2] = P[2] + 1
            poss = 1
        if _atom_is_anchor(atom) != 0:
            _perr(P, 14)
            _node_free(atom)
            e_node: int = _node_new(1)
            return e_node
        r: ptr[int] = _node_new(9)
        r[9] = atom
        r[2] = m
        r[3] = rn
        r[4] = 0 if lazy != 0 else 1
        ra: int = r
        if poss != 0:
            a: ptr[int] = _node_new(18)
            a[9] = ra
            aa: int = a
            return aa
        return ra
    return atom


def _parse_seq(P: ptr[int]) -> int:
    head = 0
    tail = 0
    ln = P[1]
    while True:
        _skip_ws(P)
        if P[2] >= ln:
            break
        c = _peek(P)
        if c == 124 or c == 41:
            break
        t = _parse_term(P)
        if t == 0:
            break
        if head == 0:
            head = t
        else:
            tp: ptr[int] = tail
            tp[11] = t
        tail = t
        while True:
            tp: ptr[int] = tail
            nxt = tp[11]
            if nxt == 0:
                break
            tail = nxt
        tn: ptr[int] = t
        if tn[0] != 1:
            P[7] = 1
    if head != 0:
        return head
    e_node: int = _node_new(1)
    return e_node


def _parse_alt(P: ptr[int]) -> int:
    left = _parse_seq(P)
    while _peek(P) == 124:
        P[2] = P[2] + 1
        right = _parse_seq(P)
        n: ptr[int] = _node_new(5)
        n[9] = left
        n[10] = right
        na: int = n
        left = na
    return left


# ── Bytecode compiler & analysis ─────────────────────────────────────────────

def _inst_at(g: ptr[int], idx: int) -> ptr[int]:
    p: ptr[int] = g[0] + idx * 80
    return p


def _emit(g: ptr[int], op: int) -> int:
    n = g[1]
    cap = g[2]
    if n == cap:
        cap = cap * 2 if cap != 0 else 64
        g[0] = _re_realloc(g[0], cap * 80)
        g[2] = cap
    g[1] = n + 1
    ins_addr = g[0] + n * 80
    rt.memset(ins_addr, 0, 80)
    ins: ptr[int] = ins_addr
    ins[0] = op
    return n


def _compile_node(g: ptr[int], n_addr: int) -> None:
    cur = n_addr
    while cur != 0:
        n: ptr[int] = cur
        kind = n[0]
        if kind == 1:
            pass
        elif kind == 2:
            i = _emit(g, 1)
            ins = _inst_at(g, i)
            ins[3] = n[1]
            ins[4] = n[7]
        elif kind == 3:
            i = _emit(g, 2)
            ins = _inst_at(g, i)
            ins[4] = n[7]
        elif kind == 4:
            i = _emit(g, 3)
            rt.memcpy(g[0] + i * 80 + 48, cur + 96, 32)
        elif kind == 11:
            i = _emit(g, 9)
            ins = _inst_at(g, i)
            ins[4] = n[7]
        elif kind == 12:
            i = _emit(g, 10)
            ins = _inst_at(g, i)
            ins[4] = n[7]
        elif kind == 14:
            _emit(g, 12)
        elif kind == 15:
            _emit(g, 13)
        elif kind == 13:
            i = _emit(g, 11)
            ins = _inst_at(g, i)
            ins[1] = n[6]
        elif kind == 16:
            i = _emit(g, 14)
            ins = _inst_at(g, i)
            ins[1] = n[5]
            ins[4] = n[7]
        elif kind == 10:
            grp = n[5]
            if grp < 0:
                _compile_node(g, n[9])
            else:
                s0 = _emit(g, 6)
                ins0 = _inst_at(g, s0)
                ins0[1] = 2 * grp
                _compile_node(g, n[9])
                s1 = _emit(g, 6)
                ins1 = _inst_at(g, s1)
                ins1[1] = 2 * grp + 1
        elif kind == 17:
            ai = _emit(g, 15)
            sub = n[8]
            ins = _inst_at(g, ai)
            ins[1] = sub
            if sub >= 2:
                ins[5] = _node_maxlen(n[9])
            ins[2] = g[1]
            _compile_node(g, n[9])
            _emit(g, 7)
            ins = _inst_at(g, ai)
            ins[3] = g[1]
        elif kind == 18:
            ai = _emit(g, 16)
            ins = _inst_at(g, ai)
            ins[1] = g[1]
            _compile_node(g, n[9])
            _emit(g, 7)
            ins = _inst_at(g, ai)
            ins[2] = g[1]
        elif kind == 5:
            sp = _emit(g, 4)
            ins = _inst_at(g, sp)
            ins[1] = g[1]
            _compile_node(g, n[9])
            jp = _emit(g, 5)
            ins = _inst_at(g, sp)
            ins[2] = g[1]
            _compile_node(g, n[10])
            jins = _inst_at(g, jp)
            jins[1] = g[1]
        elif kind == 6:
            sp = _emit(g, 4)
            body = g[1]
            _compile_node(g, n[9])
            jp = _emit(g, 5)
            jins = _inst_at(g, jp)
            jins[1] = sp
            after = g[1]
            greedy = n[4]
            ins = _inst_at(g, sp)
            ins[1] = body if greedy != 0 else after
            ins[2] = after if greedy != 0 else body
            ins[3] = 1 if greedy != 0 else 2
        elif kind == 7:
            body = g[1]
            _compile_node(g, n[9])
            sp = _emit(g, 4)
            after = g[1]
            greedy = n[4]
            ins = _inst_at(g, sp)
            ins[1] = body if greedy != 0 else after
            ins[2] = after if greedy != 0 else body
            ins[3] = 1 if greedy != 0 else 2
        elif kind == 8:
            sp = _emit(g, 4)
            body = g[1]
            _compile_node(g, n[9])
            after = g[1]
            greedy = n[4]
            ins = _inst_at(g, sp)
            ins[1] = body if greedy != 0 else after
            ins[2] = after if greedy != 0 else body
        elif kind == 9:
            rmin = n[2]
            rmax = n[3]
            i = 0
            while i < rmin:
                _compile_node(g, n[9])
                i += 1
            if rmax < 0:
                star: ptr[int] = _re_calloc(128)
                star[0] = 6
                star[9] = n[9]
                star[4] = n[4]
                sa: int = star
                _compile_node(g, sa)
                rt.free(sa)
            else:
                cnt = rmax - rmin
                if cnt > 0:
                    opt: ptr[int] = _re_calloc(128)
                    opt[0] = 8
                    opt[9] = n[9]
                    opt[4] = n[4]
                    oa: int = opt
                    j = 0
                    while j < cnt:
                        _compile_node(g, oa)
                        j += 1
                    rt.free(oa)
        cur = n[11]


def _prog_free(g: ptr[int]) -> None:
    if g[0] != 0:
        rt.free(g[0])
        g[0] = 0
    g[1] = 0
    g[2] = 0
    _name_free_list(g[5], g[6])
    g[5] = 0
    g[6] = 0
    an_addr = g[7]
    if an_addr != 0:
        an: ptr[int] = an_addr
        if an[2] != 0:
            rt.free(an[2])
        rt.free(an_addr)
        g[7] = 0


def _lit_find(h_addr: int, hn: int, n_addr: int, nn: int) -> int:
    if nn == 0:
        return h_addr
    if nn > hn:
        return 0
    ns: ptr[u8] = n_addr
    n0: int = ns[0]
    p = h_addr
    left = hn - nn + 1
    while left > 0:
        q: int = rt.memchr(p, n0, left)
        if q == 0:
            return 0
        if rt.memcmp(q, n_addr, nn) == 0:
            return q
        left = left - ((q - p) + 1)
        p = q + 1
    return 0


def _prog_first(g: ptr[int], pc: int, out: ptr[u8], kind_p: ptr[int], depth: int) -> int:
    if depth > 64:
        return 0
    gn = g[1]
    guard = 0
    while guard < 4096:
        if pc < 0 or pc >= gn:
            return 0
        ins = _inst_at(g, pc)
        op = ins[0]
        if op == 6:
            pc += 1
            guard += 1
            continue
        if op == 5:
            pc = ins[1]
            guard += 1
            continue
        if op == 12:
            kind_p[0] = 2
            return 1
        if op == 9:
            kind_p[0] = 3 if (ins[4] & 8) != 0 else 2
            return 1
        if op == 1:
            kind_p[0] = 1
            ch = ins[3]
            _set_bit(out, ch)
            if (ins[4] & 2) != 0:
                if ch >= 65 and ch <= 90:
                    _set_bit(out, ch + 32)
                if ch >= 97 and ch <= 122:
                    _set_bit(out, ch - 32)
            return 1
        if op == 2:
            kind_p[0] = 1
            rt.memset(out, 255, 32)
            if (ins[4] & 16) == 0:
                b: int = out[1]
                out[1] = b & 251
            return 1
        if op == 3:
            kind_p[0] = 1
            rt.memcpy(out, g[0] + pc * 80 + 48, 32)
            return 1
        if op == 4:
            l: ptr[u8] = _re_calloc(32)
            r: ptr[u8] = _re_calloc(32)
            lk_p: ptr[int] = _re_calloc(8)
            rk_p: ptr[int] = _re_calloc(8)
            ok = 0
            if _prog_first(g, ins[1], l, lk_p, depth + 1) != 0:
                if _prog_first(g, ins[2], r, rk_p, depth + 1) != 0:
                    if lk_p[0] == 1 and rk_p[0] == 1:
                        kind_p[0] = 1
                        i = 0
                        while i < 32:
                            lv: int = l[i]
                            rv: int = r[i]
                            out[i] = lv | rv
                            i += 1
                        ok = 1
            rt.free(l)
            rt.free(r)
            rt.free(lk_p)
            rt.free(rk_p)
            return ok
        return 0
    return 0


def _prog_build(g: ptr[int], pat_addr: int, plen: int, flags: int, err_out: ptr[int]) -> int:
    rt.memset(g, 0, 64)
    g[4] = flags
    P: ptr[int] = _re_calloc(88)
    P[0] = pat_addr
    P[1] = plen
    P[3] = flags
    root = _parse_alt(P)
    if P[5] != 0:
        err_out[0] = P[6]
        _node_free(root)
        _name_free_list(P[8], P[9])
        rt.free(P)
        return 0
    if P[2] != P[1]:
        err_out[0] = 17
        _node_free(root)
        _name_free_list(P[8], P[9])
        rt.free(P)
        return 0
    g[3] = P[4]
    g[5] = P[8]
    g[6] = P[9]
    rt.free(P)
    s0 = _emit(g, 6)
    ins0 = _inst_at(g, s0)
    ins0[1] = 0
    _compile_node(g, root)
    s1 = _emit(g, 6)
    ins1 = _inst_at(g, s1)
    ins1[1] = 1
    _emit(g, 8)
    _node_free(root)
    return 1


def _is_consumer(op: int) -> int:
    if op == 1 or op == 3 or op == 2:
        return 1
    return 0


def _consumer_match(ins_addr: int, ch: int) -> int:
    ins: ptr[int] = ins_addr
    op = ins[0]
    if op == 1:
        if (ins[4] & 2) != 0:
            return _fold_eq(ch, ins[3])
        return 1 if ch == ins[3] else 0
    if op == 3:
        cls: ptr[u8] = ins_addr + 48
        return _test_bit(cls, ch)
    if op == 2:
        if (ins[4] & 16) != 0 or ch != 10:
            return 1
        return 0
    return 0


def _loop_shape(g: ptr[int], pc: int, out_pair: ptr[int]) -> int:
    gn = g[1]
    sp = _inst_at(g, pc)
    if pc + 2 < gn:
        b = pc + 1
        bi = _inst_at(g, b)
        ji = _inst_at(g, b + 1)
        if _is_consumer(bi[0]) != 0 and ji[0] == 5 and ji[1] == pc and pc + 3 < gn:
            if sp[1] == b and sp[2] == b + 2:
                out_pair[0] = b
                out_pair[1] = b + 2
                return 1
            if sp[2] == b and sp[1] == b + 2:
                out_pair[0] = b
                out_pair[1] = b + 2
                return 1
    if pc >= 1:
        b = pc - 1
        bi = _inst_at(g, b)
        if _is_consumer(bi[0]) != 0 and pc + 1 < gn:
            if sp[1] == b and sp[2] == pc + 1:
                out_pair[0] = b
                out_pair[1] = pc + 1
                return 1
            if sp[2] == b and sp[1] == pc + 1:
                out_pair[0] = b
                out_pair[1] = pc + 1
                return 1
    return 0


def _loop_precompute(g: ptr[int]) -> None:
    gn = g[1]
    pair: ptr[int] = _re_alloc(16)
    pc = 0
    while pc < gn:
        ins = _inst_at(g, pc)
        if ins[0] == 4:
            if _loop_shape(g, pc, pair) != 0:
                body = pair[0]
                after = pair[1]
                if after + 1 < gn:
                    aop = _inst_at(g, after + 1)[0]
                    if aop == 7 or aop == 8:
                        ins[5] = ((after & 4294967295) << 32) | ((body + 1) & 4294967295)
                        ins[0] = 17
        pc += 1
    rt.free(pair)


def _prog_analyze(g: ptr[int]) -> None:
    an: ptr[int] = _re_calloc(56)
    an_addr: int = an
    g[7] = an_addr
    kind_p: ptr[int] = _re_calloc(8)
    first_p: ptr[u8] = an_addr + 24
    if _prog_first(g, 0, first_p, kind_p, 0) != 0:
        an[0] = kind_p[0]
    rt.free(kind_p)
    _loop_precompute(g)
    gn = g[1]
    if gn >= 4:
        i0 = _inst_at(g, 0)
        if i0[0] == 6 and i0[1] == 0:
            i1 = _inst_at(g, 1)
            flags0 = i1[4]
            i = 1
            while i < gn:
                ii = _inst_at(g, i)
                if ii[0] == 1 and ii[4] == flags0 and ii[3] >= 0 and ii[3] <= 255:
                    i += 1
                else:
                    break
            nlit = i - 1
            if nlit > 0 and i + 2 == gn:
                ii = _inst_at(g, i)
                ii1 = _inst_at(g, i + 1)
                if ii[0] == 6 and ii[1] == 1 and (ii1[0] == 7 or ii1[0] == 8) and (flags0 & 2) == 0:
                    lit: ptr[u8] = _re_alloc(nlit)
                    k = 0
                    while k < nlit:
                        lit[k] = _inst_at(g, 1 + k)[3]
                        k += 1
                    la: int = lit
                    an[2] = la
                    an[1] = nlit


# ── Thread-safe 8-slot compiled regex cache ──────────────────────────────────

def _cache_lock() -> None:
    rt.pthread_mutex_lock(rt.pa_sh_re_cache_mutex_ptr)


def _cache_unlock() -> None:
    rt.pthread_mutex_unlock(rt.pa_sh_re_cache_mutex_ptr)


def _cache_release(e_addr: int) -> None:
    if e_addr == 0:
        return
    e: ptr[int] = e_addr
    _cache_lock()
    refs = e[3] - 1
    e[3] = refs
    _cache_unlock()
    if refs == 0:
        prog: ptr[int] = e_addr + 40
        _prog_free(prog)
        if e[0] != 0:
            rt.free(e[0])
        rt.free(e_addr)


def _cache_lookup(pat_addr: int, plen: int, flags: int) -> int:
    slots: ptr[int] = rt.pa_sh_re_cache_ptr
    i = 0
    while i < 8:
        ea = slots[i]
        if ea != 0:
            e: ptr[int] = ea
            if e[2] == flags and e[1] == plen:
                if plen == 0 or rt.memcmp(e[0], pat_addr, plen) == 0:
                    st = rt.pa_sh_re_cache_stamp + 1
                    rt.pa_sh_re_cache_stamp = st
                    e[4] = st
                    e[3] = e[3] + 1
                    return ea
        i += 1
    return 0


def _cache_acquire(pattern_addr: int, flags: int) -> int:
    pat_addr = _rd64(pattern_addr + 24)
    plen = _rd64(pattern_addr + 8)
    _cache_lock()
    hit = _cache_lookup(pat_addr, plen, flags)
    _cache_unlock()
    if hit != 0:
        return hit

    fresh_addr = _re_calloc(104)
    fresh: ptr[int] = fresh_addr
    fprog: ptr[int] = fresh_addr + 40
    err_p: ptr[int] = _re_calloc(8)
    ok = _prog_build(fprog, pat_addr, plen, flags, err_p)
    err_code = err_p[0]
    rt.free(err_p)
    if ok == 0:
        _prog_free(fprog)
        rt.free(fresh_addr)
        _re_raise_err(err_code)
    _prog_analyze(fprog)
    key = _re_alloc(plen)
    if plen > 0:
        rt.memcpy(key, pat_addr, plen)
    fresh[0] = key
    fresh[1] = plen
    fresh[2] = flags
    fresh[3] = 1

    _cache_lock()
    hit = _cache_lookup(pat_addr, plen, flags)
    if hit != 0:
        _cache_unlock()
        _cache_release(fresh_addr)
        return hit
    slots: ptr[int] = rt.pa_sh_re_cache_ptr
    slot = 0
    best_stamp = 0
    i = 0
    while i < 8:
        ea = slots[i]
        if ea == 0:
            slot = i
            break
        e: ptr[int] = ea
        if i == 0 or e[4] < best_stamp:
            slot = i
            best_stamp = e[4]
        i += 1
    old = slots[slot]
    st = rt.pa_sh_re_cache_stamp + 1
    rt.pa_sh_re_cache_stamp = st
    fresh[4] = st
    fresh[3] = fresh[3] + 1
    slots[slot] = fresh_addr
    _cache_unlock()
    _cache_release(old)
    return fresh_addr


def pa_re_purge() -> None:
    old: ptr[int] = _re_calloc(64)
    slots: ptr[int] = rt.pa_sh_re_cache_ptr
    _cache_lock()
    rt.memcpy(old, slots, 64)
    rt.memset(slots, 0, 64)
    rt.pa_sh_re_cache_stamp = 0
    _cache_unlock()
    i = 0
    while i < 8:
        _cache_release(old[i])
        i += 1
    rt.free(old)


# ── Backtracking VM ──────────────────────────────────────────────────────────

def _run_loop(g: ptr[int], ins_addr: int, pc: int, c: ptr[int]) -> int:
    ins: ptr[int] = ins_addr
    ls = ins[5]
    body = (ls & 4294967295) - 1
    after = (ls >> 32) & 4294967295
    greedy = 1 if _inst_at(g, pc)[1] == body else 0
    p = c[2]
    e = p
    ln = c[1]
    s: ptr[u8] = c[0]
    bi_addr = g[0] + body * 80
    bi: ptr[int] = bi_addr
    bop = bi[0]
    if bop == 3:
        cls: ptr[u8] = bi_addr + 48
        while e < ln and _test_bit(cls, s[e]) != 0:
            e += 1
    elif bop == 1:
        ch = bi[3]
        if (bi[4] & 2) != 0:
            while e < ln and _fold_eq(s[e], ch) != 0:
                e += 1
        else:
            while e < ln and s[e] == ch:
                e += 1
    else:
        dotall = bi[4] & 16
        while e < ln and (dotall != 0 or s[e] != 10):
            e += _utf8_step(s, e, ln)
    steps = c[6] + (e - p)
    c[6] = steps
    if steps > 200000000:
        c[7] = 1
        return 0
    if greedy != 0:
        k0 = -1
        if bop != 2 and after + 1 < g[1]:
            yi_addr = g[0] + after * 80
            yi_op = _inst_at(g, after)[0]
            a1_op = _inst_at(g, after + 1)[0]
            if _is_consumer(yi_op) != 0 and (a1_op == 7 or a1_op == 8):
                while e >= p:
                    if e >= ln:
                        e -= 1
                        continue
                    if _consumer_match(yi_addr, s[e]) != 0:
                        k0 = e
                        break
                    e -= 1
        k = e
        while True:
            c[2] = k
            if _run(g, after, c) != 0:
                return 1
            if c[7] != 0:
                return 0
            if k <= p or (k0 >= 0 and k <= k0):
                break
            k = _utf8_prev(s, k, p) if bop == 2 else k - 1
    else:
        k = p
        while True:
            c[2] = k
            if _run(g, after, c) != 0:
                return 1
            if c[7] != 0:
                return 0
            if k >= e:
                break
            k = k + (_utf8_step(s, k, ln) if bop == 2 else 1)
    c[2] = p
    return 0


def _run_subprogram(g: ptr[int], ins_addr: int, c: ptr[int]) -> int:
    ins: ptr[int] = ins_addr
    save = c[2]
    ncap = c[5]
    nbytes = ncap * 8
    snap = _re_alloc(nbytes)
    caps_addr = c[4]
    rt.memcpy(snap, caps_addr, nbytes)
    ok = 0
    if ins[0] == 16:
        if _run(g, ins[1], c) != 0:
            ok = _run(g, ins[2], c)
    else:
        kind = ins[1]
        positive = 1 if (kind == 0 or kind == 2) else 0
        if kind < 2:
            ok = _run(g, ins[2], c)
        else:
            maxw = ins[5]
            lo = 0 if (maxw < 0 or save < maxw) else save - maxw
            sv = lo
            while sv <= save and c[7] == 0:
                c[2] = sv
                if _run(g, ins[2], c) != 0 and c[2] == save:
                    ok = 1
                    break
                rt.memcpy(caps_addr, snap, nbytes)
                sv += 1
        c[2] = save
        if positive == 0:
            rt.memcpy(caps_addr, snap, nbytes)
        if c[7] == 0 and ok == positive:
            ok = _run(g, ins[3], c)
        else:
            ok = 0
    if ok == 0:
        c[2] = save
        rt.memcpy(caps_addr, snap, nbytes)
    rt.free(snap)
    return ok


def _run(g: ptr[int], pc: int, c: ptr[int]) -> int:
    s: ptr[u8] = c[0]
    ln = c[1]
    caps: ptr[int] = c[4]
    code_base = g[0]
    while True:
        steps = c[6] + 1
        c[6] = steps
        if steps > 200000000:
            c[7] = 1
            return 0
        ins_addr = code_base + pc * 80
        ins: ptr[int] = ins_addr
        op = ins[0]
        if op == 1:
            pos = c[2]
            if pos >= ln:
                return 0
            ch: int = s[pos]
            if (ins[4] & 2) != 0:
                if _fold_eq(ch, ins[3]) == 0:
                    return 0
            elif ch != ins[3]:
                return 0
            c[2] = pos + 1
            pc += 1
        elif op == 2:
            pos = c[2]
            if pos >= ln:
                return 0
            if (ins[4] & 16) == 0 and s[pos] == 10:
                return 0
            c[2] = pos + _utf8_step(s, pos, ln)
            pc += 1
        elif op == 3:
            pos = c[2]
            if pos >= ln:
                return 0
            cls: ptr[u8] = ins_addr + 48
            if _test_bit(cls, s[pos]) == 0:
                return 0
            c[2] = pos + 1
            pc += 1
        elif op == 9:
            pos = c[2]
            if pos != 0:
                if (ins[4] & 8) == 0 or s[pos - 1] != 10:
                    return 0
            pc += 1
        elif op == 10:
            pos = c[2]
            if (ins[4] & 8) != 0:
                if pos != ln and s[pos] != 10:
                    return 0
            else:
                if pos != ln and not (pos == ln - 1 and s[pos] == 10):
                    return 0
            pc += 1
        elif op == 12:
            if c[2] != 0:
                return 0
            pc += 1
        elif op == 13:
            if c[2] != ln:
                return 0
            pc += 1
        elif op == 11:
            pos = c[2]
            prev = _is_word(s[pos - 1]) if pos > 0 else 0
            cur = _is_word(s[pos]) if pos < ln else 0
            b = 1 if prev != cur else 0
            if ins[1] != 0:
                b = 1 - b
            if b == 0:
                return 0
            pc += 1
        elif op == 14:
            gi = ins[1]
            a = caps[2 * gi]
            b = caps[2 * gi + 1]
            if a < 0 or b < 0:
                return 0
            n = b - a
            if n == 0:
                pc += 1
                continue
            pos = c[2]
            if pos + n > ln:
                return 0
            if (ins[4] & 2) != 0:
                i = 0
                while i < n:
                    if _fold_eq(s[a + i], s[pos + i]) == 0:
                        return 0
                    i += 1
            elif rt.memcmp(c[0] + a, c[0] + pos, n) != 0:
                return 0
            c[2] = pos + n
            pc += 1
        elif op == 15 or op == 16:
            return _run_subprogram(g, ins_addr, c)
        elif op == 4:
            save = c[2]
            if ins[3] != 0:
                greedy = 1 if ins[3] == 1 else 0
                body_pc = ins[1] if greedy != 0 else ins[2]
                exit_pc = ins[2] if greedy != 0 else ins[1]
                if c[8] == pc and c[9] == save:
                    pc = exit_pc
                    continue
                opc = c[8]
                opos = c[9]
                if greedy == 0:
                    if _run(g, exit_pc, c) != 0:
                        return 1
                    c[2] = save
                c[8] = pc
                c[9] = save
                r = _run(g, body_pc, c)
                c[8] = opc
                c[9] = opos
                if r != 0:
                    return 1
                c[2] = save
                if greedy != 0:
                    pc = exit_pc
                    continue
                return 0
            if _run(g, ins[1], c) != 0:
                return 1
            c[2] = save
            pc = ins[2]
        elif op == 17:
            return _run_loop(g, ins_addr, pc, c)
        elif op == 5:
            pc = ins[1]
        elif op == 6:
            slot = ins[1]
            last_idx = c[5] - 1
            old = caps[slot]
            old_last = caps[last_idx]
            caps[slot] = c[2]
            if (slot & 1) != 0 and slot > 1:
                caps[last_idx] = slot >> 1
            if _run(g, pc + 1, c) != 0:
                return 1
            caps[slot] = old
            caps[last_idx] = old_last
            return 0
        elif op == 7:
            return 1
        elif op == 8:
            if c[10] != 0 and c[2] != ln:
                return 0
            if c[2] == c[11] and caps[0] == c[2]:
                return 0
            return 1
        else:
            return 0


def _caps_fill(caps: ptr[int], ncap: int, v: int) -> None:
    i = 0
    while i < ncap:
        caps[i] = v
        i += 1


def _find_from(g: ptr[int], text_addr: int, start: int, mode: int,
               caps: ptr[int], must_advance: int) -> int:
    an_addr = g[7]
    an: ptr[int] = an_addr
    ncap = 2 * (g[3] + 1) + 1
    s_addr = _rd64(text_addr + 24)
    s: ptr[u8] = s_addr
    ln = _rd64(text_addr + 8)
    if start < 0:
        start = 0
    if start > ln:
        return 0
    lit_addr = an[2]
    litlen = an[1]
    if lit_addr != 0 and litlen > 0 and mode != 2:
        if litlen > ln - start:
            return 0
        if mode == 1:
            if rt.memcmp(s_addr + start, lit_addr, litlen) != 0:
                return 0
        else:
            p = _lit_find(s_addr + start, ln - start, lit_addr, litlen)
            if p == 0:
                return 0
            start = p - s_addr
        _caps_fill(caps, ncap, -1)
        caps[0] = start
        caps[1] = start + litlen
        return 1
    c: ptr[int] = _re_calloc(96)
    c[0] = s_addr
    c[1] = ln
    c[3] = g[4]
    ca: int = caps
    c[4] = ca
    c[5] = ncap
    c[8] = -1
    c[10] = 1 if mode == 2 else 0
    c[11] = start if must_advance != 0 else -1
    fk = an[0]
    fb: ptr[u8] = an_addr + 24
    s0 = start
    while s0 <= ln:
        if fk == 2:
            if s0 > 0:
                rt.free(c)
                return 0
        elif fk == 3:
            if s0 > 0 and s[s0 - 1] != 10:
                s0 += _utf8_step(s, s0, ln)
                continue
        elif fk == 1 and s0 < ln:
            if mode != 0:
                if _test_bit(fb, s[s0]) == 0:
                    rt.free(c)
                    return 0
            else:
                while s0 < ln and _test_bit(fb, s[s0]) == 0:
                    s0 += _utf8_step(s, s0, ln)
                if s0 > ln:
                    break
        _caps_fill(caps, ncap, -1)
        c[2] = s0
        c[6] = 0
        if _run(g, 0, c) != 0:
            rt.free(c)
            return 1
        if c[7] != 0:
            rt.free(c)
            return -1
        if mode != 0:
            rt.free(c)
            return 0
        s0 += _utf8_step(s, s0, ln)
    rt.free(c)
    return 0


# ── GC destructors & public regex/match constructors ─────────────────────────

def regex_dtor(p: int) -> None:
    if p == 0:
        return
    prog: ptr[int] = p
    _prog_free(prog)
    r: ptr[int] = p
    pat = r[8]
    if pat != 0:
        rt.pa_rc_dec(pat)


def match_dtor(p: int) -> None:
    if p == 0:
        return
    txt = _rd64(p)
    if txt != 0:
        rt.pa_rc_dec(txt)
    caps = _rd64(p + 16)
    if caps != 0:
        rt.free(caps)
    names_base = _rd64(p + 24)
    nnames = _rd32(p + 32)
    _name_free_list(names_base, nnames)


def _names_copy(src_base: int, n: int) -> int:
    if n <= 0:
        return 0
    dst_base = _re_alloc(n * 16)
    i = 0
    while i < n:
        sn = _rd64(src_base + i * 16)
        l = rt.strlen(sn)
        dn = _re_alloc(l + 1)
        rt.memcpy(dn, sn, l + 1)
        _wr64(dst_base + i * 16, dn)
        _wr32(dst_base + i * 16 + 8, _rd32(src_base + i * 16 + 8))
        i += 1
    return dst_base


def _match_new(text_addr: int, ngroups: int, caps_addr: int,
               names_base: int, nnames: int) -> int:
    m_addr: int = rt.rc_alloc(40, 0, 0, 26)
    _wr64(m_addr, text_addr)
    rt.pa_rc_inc(text_addr)
    _wr64(m_addr + 8, ngroups)
    ncap = 2 * (ngroups + 1) + 1
    mcaps = _re_alloc(ncap * 8)
    rt.memcpy(mcaps, caps_addr, ncap * 8)
    _wr64(m_addr + 16, mcaps)
    _wr64(m_addr + 24, _names_copy(names_base, nnames))
    _wr32(m_addr + 32, nnames)
    return m_addr


def pa_re_compile(pat_addr: int, flags: int) -> int:
    r_addr: int = rt.rc_alloc(72, 0, 0, 27)
    r: ptr[int] = r_addr
    r[8] = 0
    err_p: ptr[int] = _re_calloc(8)
    ok = _prog_build(r, _rd64(pat_addr + 24), _rd64(pat_addr + 8), flags, err_p)
    err_code = err_p[0]
    rt.free(err_p)
    if ok == 0:
        rt.pa_rc_dec(r_addr)
        _re_raise_err(err_code)
    _prog_analyze(r)
    r[8] = pat_addr
    rt.pa_rc_inc(pat_addr)
    return r_addr


def pa_re_pattern_groups(re_addr: int) -> int:
    if re_addr == 0:
        return 0
    g: ptr[int] = re_addr
    return g[3]


def pa_re_pattern_flags(re_addr: int) -> int:
    if re_addr == 0:
        return 0
    g: ptr[int] = re_addr
    return g[4]


def pa_re_pattern_str(re_addr: int) -> int:
    if re_addr == 0:
        e: int = rt.str_new_c("", 0)
        return e
    r: ptr[int] = re_addr
    pat = r[8]
    if pat == 0:
        e: int = rt.str_new_c("", 0)
        return e
    rt.pa_rc_inc(pat)
    return pat


# ── Match cursor & exception-safe buffer ─────────────────────────────────────

def _gc_pin(p: int) -> None:
    if p != 0:
        rt.pa_rc_inc(p)
        rt.pa_rc_temp(p)


def _gc_unpin(p: int) -> None:
    if p != 0:
        rt.pa_rc_temp_take(p)
        rt.pa_rc_dec(p)


def _cursor_open(cur: ptr[int], re_addr: int, pat_addr: int, text_addr: int, flags: int) -> None:
    if re_addr == 0 and pat_addr == 0:
        rt.pa_raise_c("AttributeError", "NoneType has no regex method")
    cur[3] = rt.pa_rc_mark()
    lease = _cache_acquire(pat_addr, flags) if pat_addr != 0 else 0
    cur[0] = lease
    prog_addr = (lease + 40) if pat_addr != 0 else re_addr
    cur[1] = prog_addr
    cur[2] = text_addr
    cur[4] = 0
    cur[5] = 0
    g: ptr[int] = prog_addr
    n = 2 * (g[3] + 1) + 1
    sa: int = rt.pa_list_new(n, 0)
    rt.pa_rc_temp(sa)
    cur[6] = _rd64(sa + 16)


def _cursor_close(cur: ptr[int]) -> None:
    _cache_release(cur[0])
    rt.pa_rc_cleanup(cur[3])


def _cursor_next(cur: ptr[int], mode: int) -> int:
    g: ptr[int] = cur[1]
    caps: ptr[int] = cur[6]
    ok = _find_from(g, cur[2], cur[4], mode, caps, cur[5])
    if ok < 0:
        _cursor_close(cur)
        rt.pa_raise_c("RuntimeError", "regex step limit exceeded")
    if ok == 0:
        return 0
    cur[4] = caps[1]
    cur[5] = 1 if caps[0] == caps[1] else 0
    return 1


def _cursor_match(cur: ptr[int]) -> int:
    g: ptr[int] = cur[1]
    return _match_new(cur[2], g[3], cur[6], g[5], g[6])


def _search_impl(re_addr: int, pat_addr: int, text_addr: int, flags: int, mode: int) -> int:
    cur: ptr[int] = _re_calloc(56)
    _cursor_open(cur, re_addr, pat_addr, text_addr, flags)
    m = _cursor_match(cur) if _cursor_next(cur, mode) != 0 else 0
    _cursor_close(cur)
    rt.free(cur)
    return m


def pa_re_search_str(pat: int, text: int, flags: int, mode: int) -> int:
    return _search_impl(0, pat, text, flags, mode)


def pa_re_search(re_addr: int, text: int, mode: int) -> int:
    return _search_impl(re_addr, 0, text, 0, mode)


def _buf_add(b: ptr[int], src_addr: int, n: int) -> None:
    if n <= 0:
        return
    cur_n = b[1]
    cur_cap = b[2]
    if n > (9223372036854775807 - cur_n):
        rt.panic_c("regex output too large")
    if cur_n + n > cur_cap:
        cap = cur_cap if cur_cap != 0 else 128
        while cap < cur_n + n:
            cap = cap * 2
        words = (cap + 7) // 8
        sa: int = rt.pa_list_new(words, 0)
        rt.pa_rc_temp(sa)
        new_p = _rd64(sa + 16)
        if b[0] != 0 and cur_n > 0:
            rt.memcpy(new_p, b[0], cur_n)
        b[0] = new_p
        b[2] = cap
    rt.memcpy(b[0] + cur_n, src_addr, n)
    b[1] = cur_n + n


def _buf_ch(b: ptr[int], ch: int) -> None:
    cur_n = b[1]
    cur_cap = b[2]
    if cur_n + 1 > cur_cap:
        cap = cur_cap if cur_cap != 0 else 128
        while cap < cur_n + 1:
            cap = cap * 2
        words = (cap + 7) // 8
        sa: int = rt.pa_list_new(words, 0)
        rt.pa_rc_temp(sa)
        new_p = _rd64(sa + 16)
        if b[0] != 0 and cur_n > 0:
            rt.memcpy(new_p, b[0], cur_n)
        b[0] = new_p
        b[2] = cap
    dst: ptr[u8] = b[0]
    dst[cur_n] = ch
    b[1] = cur_n + 1


def _findall_push(out: ptr[PaList], text_addr: int, ngroups: int, caps: ptr[int]) -> None:
    a = caps[0]
    b = caps[1]
    if ngroups == 1:
        if caps[2] >= 0 and caps[3] >= caps[2]:
            a = caps[2]
            b = caps[3]
        else:
            a = caps[0]
            b = caps[0]
    td = _rd64(text_addr + 24)
    s: int = rt.str_new(td + a, b - a)
    rt.pa_list_append(out, s, 2)


def _findall_push_tuple(out: ptr[PaList], text_addr: int, ngroups: int, caps: ptr[int]) -> None:
    t: ptr[PaList] = rt.pa_list_new(ngroups, 1)
    ta: int = t
    _gc_pin(ta)
    td = _rd64(text_addr + 24)
    gi = 1
    while gi <= ngroups:
        ga = caps[2 * gi]
        gb = caps[2 * gi + 1]
        gs = 0
        if ga >= 0 and gb >= ga:
            gs = rt.str_new(td + ga, gb - ga)
        else:
            gs = rt.str_new_c("", 0)
        rt.pa_list_append(t, gs, 1)
        gi += 1
    _gc_unpin(ta)
    rt.pa_list_append(out, ta, 2)


def _collect_impl(re_addr: int, pat_addr: int, text_addr: int, flags: int, kind: int) -> int:
    cur: ptr[int] = _re_calloc(56)
    _cursor_open(cur, re_addr, pat_addr, text_addr, flags)
    out: ptr[PaList] = rt.pa_list_new(0, 1)
    out_a: int = out
    rt.pa_rc_temp(out_a)
    while _cursor_next(cur, 0) != 0:
        if kind == 0:
            rt.pa_list_append(out, _cursor_match(cur), 2)
        elif kind == 2:
            g: ptr[int] = cur[1]
            _findall_push_tuple(out, text_addr, g[3], cur[6])
        else:
            g: ptr[int] = cur[1]
            _findall_push(out, text_addr, g[3], cur[6])
    rt.pa_rc_temp_take(out_a)
    _cursor_close(cur)
    rt.free(cur)
    return out_a


def pa_re_finditer(re_addr: int, text: int) -> int:
    return _collect_impl(re_addr, 0, text, 0, 0)


def pa_re_finditer_str(pat: int, text: int, flags: int) -> int:
    return _collect_impl(0, pat, text, flags, 0)


def pa_re_findall_str(pat: int, text: int, flags: int) -> int:
    return _collect_impl(0, pat, text, flags, 1)


def pa_re_findall_groups_str(pat: int, text: int, flags: int) -> int:
    return _collect_impl(0, pat, text, flags, 2)


def pa_re_findall(re_addr: int, text: int) -> int:
    return _collect_impl(re_addr, 0, text, 0, 1)


def _match_group_str(m_addr: int, idx: int) -> int:
    if m_addr == 0:
        e: int = rt.str_new_c("", 0)
        return e
    ng = _rd64(m_addr + 8)
    if idx < 0 or idx > ng:
        e: int = rt.str_new_c("", 0)
        return e
    caps: ptr[int] = _rd64(m_addr + 16)
    a = caps[2 * idx]
    b = caps[2 * idx + 1]
    if a < 0 or b < a:
        e: int = rt.str_new_c("", 0)
        return e
    txt = _rd64(m_addr)
    td = _rd64(txt + 24)
    res: int = rt.str_new(td + a, b - a)
    return res


def _group_index_by_name(m_addr: int, s_addr: int, slen: int) -> int:
    if m_addr == 0:
        return -1
    nnames = _rd32(m_addr + 32)
    names_base = _rd64(m_addr + 24)
    i = 0
    while i < nnames:
        en = _rd64(names_base + i * 16)
        if rt.strlen(en) == slen and rt.memcmp(en, s_addr, slen) == 0:
            return _rd32(names_base + i * 16 + 8)
        i += 1
    return -1


def _add_repl(b: ptr[int], r_addr: int, rlen: int, m_addr: int) -> None:
    r: ptr[u8] = r_addr
    i = 0
    while i < rlen:
        c: int = r[i]
        if c == 92 and i + 1 < rlen:
            d: int = r[i + 1]
            if d >= 48 and d <= 57:
                sa = _match_group_str(m_addr, d - 48)
                _buf_add(b, _rd64(sa + 24), _rd64(sa + 8))
                rt.pa_rc_dec(sa)
                i += 2
                continue
            if d == 103 and i + 2 < rlen and r[i + 2] == 60:
                j = i + 3
                ns = i + 3
                while j < rlen and r[j] != 62:
                    j += 1
                if j < rlen and j > ns:
                    digits = 1
                    k = ns
                    while k < j:
                        rk: int = r[k]
                        if rk < 48 or rk > 57:
                            digits = 0
                            break
                        k += 1
                    gi = -1
                    if digits != 0:
                        k = ns
                        while k < j:
                            if gi < 0:
                                gi = 0
                            rk: int = r[k]
                            gi = gi * 10 + (rk - 48)
                            k += 1
                    else:
                        gi = _group_index_by_name(m_addr, r_addr + ns, j - ns)
                    if gi >= 0:
                        sa = _match_group_str(m_addr, gi)
                        _buf_add(b, _rd64(sa + 24), _rd64(sa + 8))
                        rt.pa_rc_dec(sa)
                        i = j + 1
                        continue
            if d == 92:
                _buf_ch(b, 92)
                i += 2
                continue
        _buf_ch(b, c)
        i += 1


def pa_re_expand(m_addr: int, tmpl_addr: int) -> int:
    mark = rt.pa_rc_mark()
    b: ptr[int] = _re_calloc(24)
    _add_repl(b, _rd64(tmpl_addr + 24), _rd64(tmpl_addr + 8), m_addr)
    out = 0
    if b[0] != 0:
        out = rt.str_new(b[0], b[1])
    else:
        out = rt.str_new_c("", b[1])
    rt.free(b)
    rt.pa_rc_cleanup(mark)
    return out


def _sub_impl(re_addr: int, pat_addr: int, repl_addr: int, closure: int,
              text_addr: int, count: int, flags: int, with_count: int) -> int:
    cur: ptr[int] = _re_calloc(56)
    _cursor_open(cur, re_addr, pat_addr, text_addr, flags)
    b: ptr[int] = _re_calloc(24)
    td = _rd64(text_addr + 24)
    tlen = _rd64(text_addr + 8)
    last = 0
    done = 0
    while (count == 0 or done < count) and _cursor_next(cur, 0) != 0:
        caps: ptr[int] = cur[6]
        _buf_add(b, td + last, caps[0] - last)
        if closure != 0:
            mark = rt.pa_rc_mark()
            m = _cursor_match(cur)
            rt.pa_rc_temp(m)
            r_addr = rt.pa_call1(closure, m)
            rt.pa_rc_cleanup(mark)
            if r_addr != 0:
                _buf_add(b, _rd64(r_addr + 24), _rd64(r_addr + 8))
                rt.pa_rc_dec(r_addr)
        else:
            g: ptr[int] = cur[1]
            va = _re_alloc(40)
            _wr64(va, text_addr)
            _wr64(va + 8, g[3])
            _wr64(va + 16, cur[6])
            _wr64(va + 24, g[5])
            _wr32(va + 32, g[6])
            _add_repl(b, _rd64(repl_addr + 24), _rd64(repl_addr + 8), va)
            rt.free(va)
        last = cur[4]
        done += 1
    _buf_add(b, td + last, tlen - last)
    out = 0
    if b[0] != 0:
        out = rt.str_new(b[0], b[1])
    else:
        out = rt.str_new_c("", b[1])
    rt.free(b)
    _cursor_close(cur)
    rt.free(cur)
    if with_count == 0:
        return out
    tup: int = rt.pa_tuple_new_filled(2, 2, out, done, 0, 0)
    return tup


def pa_re_sub_str(pat: int, repl: int, text: int, count: int, flags: int) -> int:
    return _sub_impl(0, pat, repl, 0, text, count, flags, 0)


def pa_re_sub(re_addr: int, repl: int, text: int, count: int) -> int:
    return _sub_impl(re_addr, 0, repl, 0, text, count, 0, 0)


def pa_re_subn_str(pat: int, repl: int, text: int, count: int, flags: int) -> int:
    return _sub_impl(0, pat, repl, 0, text, count, flags, 1)


def pa_re_subn(re_addr: int, repl: int, text: int, count: int) -> int:
    return _sub_impl(re_addr, 0, repl, 0, text, count, 0, 1)


def pa_re_sub_fn(re_addr: int, closure: int, text: int, count: int) -> int:
    _gc_pin(re_addr)
    _gc_pin(text)
    res = _sub_impl(re_addr, 0, 0, closure, text, count, 0, 0)
    _gc_unpin(text)
    _gc_unpin(re_addr)
    return res


def _split_impl(re_addr: int, pat_addr: int, text_addr: int, maxsplit: int, flags: int) -> int:
    cur: ptr[int] = _re_calloc(56)
    _cursor_open(cur, re_addr, pat_addr, text_addr, flags)
    out: ptr[PaList] = rt.pa_list_new(0, 1)
    out_a: int = out
    rt.pa_rc_temp(out_a)
    td = _rd64(text_addr + 24)
    tlen = _rd64(text_addr + 8)
    last = 0
    done = 0
    while (maxsplit == 0 or done < maxsplit) and _cursor_next(cur, 0) != 0:
        caps: ptr[int] = cur[6]
        piece: int = rt.str_new(td + last, caps[0] - last)
        rt.pa_list_append(out, piece, 2)
        g: ptr[int] = cur[1]
        ng = g[3]
        i = 1
        while i <= ng:
            a = caps[2 * i]
            b = caps[2 * i + 1]
            grp = 0
            if a >= 0 and b >= a:
                grp = rt.str_new(td + a, b - a)
            else:
                grp = rt.str_new_c("", 0)
            rt.pa_list_append(out, grp, 2)
            i += 1
        last = cur[4]
        done += 1
    tail_s: int = rt.str_new(td + last, tlen - last)
    rt.pa_list_append(out, tail_s, 2)
    rt.pa_rc_temp_take(out_a)
    _cursor_close(cur)
    rt.free(cur)
    return out_a


def pa_re_split_str(pat: int, text: int, maxsplit: int, flags: int) -> int:
    return _split_impl(0, pat, text, maxsplit, flags)


def pa_re_split(re_addr: int, text: int, maxsplit: int) -> int:
    return _split_impl(re_addr, 0, text, maxsplit, 0)
