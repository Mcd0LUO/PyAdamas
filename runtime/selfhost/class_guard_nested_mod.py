# Self-hosted dynamic annotation guards (Phase 7 Wave 3).
#
# Replaces bootstrap/runtime_selfhost_class_guard_nested.c:
# pa_dyn_check, pa_dyn_check_dict and pa_dyn_check_nested (descriptor parser
# included, no leaf kernel).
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


def _rd8(addr: int) -> int:
    p: ptr[u8] = addr
    v: int = p[0]
    return v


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


# ── pa_dyn_check ─────────────────────────────────────────────────────────────
def pa_dyn_check(v: int, kind: int, cid: int) -> None:
    if kind == 5 and cid == 2 and rt.pa_any_stats_on == 0 and v != 0 and _is_heap_val(v) != 0:
        h = v - 32
        if _rd8(h + 24) == 1:
            if _rd64(v + 24) == 2:
                ln = _rd64(v + 0)
                data = _rd64(v + 16)
                ok = 1
                i = 0
                while i < ln:
                    w = _rd64(data + i * 8)
                    if w < 0 or w >= 65536:
                        ok = 0
                        i = ln
                    else:
                        i += 1
                if ok != 0:
                    return
    if kind == 1:
        if v == 0 or rt.pa_isinstance(v, cid) == 0:
            rt.pa_raise_c("TypeError", "dynamic value is not an instance of the annotated class")
        return
    if v == 0 or _is_heap_val(v) == 0:
        rt.pa_raise_c("TypeError", "dynamic value is not a list for the annotated container")
        return
    h2 = v - 32
    if _rd8(h2 + 24) != 1:
        rt.pa_raise_c("TypeError", "dynamic value is not a list for the annotated container")
        return
    ln2 = _rd64(v + 0)
    ek = _rd64(v + 24)
    data2 = _rd64(v + 16)
    if kind == 5:
        if cid == 3:
            if ek == 4 or (ek == 3 and ln2 == 0):
                return
            rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
            return
        if ek == 4:
            rt.pa_raise_c("TypeError", "raw float list requires element conversion")
            return
        if ek == 0:
            return
        if ek == 1:
            i = 0
            while i < ln2:
                if rt.pa_any_type(_rd64(data2 + i * 8), 5) != cid:
                    rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
                    return
                i += 1
            return
        i = 0
        while i < ln2:
            w = _rd64(data2 + i * 8)
            if _is_heap_val(w) != 0 or rt.pa_any_type(w, 0) != cid:
                rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
                return
            i += 1
        return
    if kind == 6:
        if ek == 4:
            rt.pa_raise_c("TypeError", "raw float list requires element conversion")
            return
        if ek == 3 and ln2 == 0:
            return
        if ek != 1 and ek != 2:
            rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
            return
        if ek == 1:
            i = 0
            while i < ln2:
                if rt.pa_any_type(_rd64(data2 + i * 8), 5) != cid:
                    rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
                    return
                i += 1
            return
        i = 0
        while i < ln2:
            w = _rd64(data2 + i * 8)
            if _is_heap_val(w) == 0 or rt.pa_any_type(w, 0) != cid:
                rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
                return
            i += 1
        return
    if kind == 2:
        i = 0
        while i < ln2:
            e = _rd64(data2 + i * 8)
            if e == 0 or rt.pa_isinstance(e, cid) == 0:
                rt.pa_raise_c("TypeError", "dynamic list element is not an instance of the annotated class")
                return
            i += 1
        return
    if kind == 3:
        if ek != 0 and ek != 4 and not (ek == 3 and ln2 == 0):
            rt.pa_raise_c("TypeError", "dynamic list element kind does not match the annotated scalar type")
        return
    if kind == 4:
        if ek != 1 and not (ek == 3 and ln2 == 0):
            rt.pa_raise_c("TypeError", "dynamic list element kind does not match the annotated heap type")
        return


# ── pa_dyn_check_dict ────────────────────────────────────────────────────────
def _dict_mark_ok(d: int, code: int, is_key: int) -> int:
    if code != 1 and code != 3 and code != 6:
        return 0
    flags = _rd32(d + 96)
    key_own = _rd32(d + 68)
    key_kind = _rd32(d + 64)
    val_own = _rd32(d + 72)
    if is_key != 0:
        if code == 3:
            if key_own != 0:
                return 0
            if key_kind == 2 or (flags & 4) != 0:
                return 1
            return 0
        if code == 1:
            if key_own != 0:
                return 0
            if (flags & 8) != 0:
                return 1
            return 0
        if key_own != 1:
            return 0
        if (flags & 16) != 0:
            return 1
        return 0
    if code == 3:
        if val_own != 0:
            return 0
        if (flags & 32) != 0:
            return 1
        return 0
    if code == 1:
        if val_own != 0:
            return 0
        if (flags & 64) != 0:
            return 1
        return 0
    if val_own != 1:
        return 0
    if (flags & 128) != 0:
        return 1
    return 0


def _dict_scalar_matches(word: int, cid: int) -> int:
    if word >= 0 and word < 65536 and rt.pa_any_stats_on == 0:
        if cid == 2:
            return 1
        return 0
    if _is_heap_val(word) == 0 and rt.pa_any_type(word, 0) == cid:
        return 1
    return 0


def _dict_check_key(d: int, kind: int, cid: int) -> None:
    ln = _rd64(d + 0)
    if kind == 0 or ln == 0:
        return
    key_kind = _rd32(d + 64)
    packed = _rd32(d + 100)
    if kind == 7:
        if _dict_mark_ok(d, cid, 1) == 0:
            rt.pa_raise_c("TypeError", "dynamic dict elements require explicit conversion")
        return
    nent = _rd32(d + 40)
    entries = _rd64(d + 8)
    if kind == 6 and cid == 4:
        if key_kind == 1:
            return
        if packed == 0 and key_kind == 3:
            i = 0
            while i < nent:
                e = entries + i * 32
                if _rd64(e + 0) != 0:
                    k = _rd64(e + 8)
                    if _is_heap_val(k) == 0 or rt.pa_any_type(k, 0) != cid:
                        rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
                        return
                i += 1
            return
        rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
        return
    if kind == 5 and cid == 2:
        if key_kind == 0:
            return
        if packed == 0 and key_kind == 3:
            i = 0
            while i < nent:
                e = entries + i * 32
                if _rd64(e + 0) != 0:
                    if _dict_scalar_matches(_rd64(e + 8), cid) == 0:
                        rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
                        return
                i += 1
            return
        rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
        return
    if packed != 0:
        rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
        return
    i = 0
    while i < nent:
        e = entries + i * 32
        if _rd64(e + 0) != 0:
            kw = _rd64(e + 8)
            if kind == 2:
                if kw == 0 or rt.pa_isinstance(kw, cid) == 0:
                    rt.pa_raise_c("TypeError", "dynamic dict element is not an instance of the annotated class")
                    return
            elif kind == 5:
                if _dict_scalar_matches(kw, cid) == 0:
                    rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
                    return
            elif kind == 6:
                if _is_heap_val(kw) == 0 or rt.pa_any_type(kw, 0) != cid:
                    rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
                    return
        i += 1


def _dict_check_val(d: int, kind: int, cid: int) -> None:
    ln = _rd64(d + 0)
    if kind == 0 or ln == 0:
        return
    if kind == 7:
        if _dict_mark_ok(d, cid, 0) == 0:
            rt.pa_raise_c("TypeError", "dynamic dict elements require explicit conversion")
        return
    val_own = _rd32(d + 72)
    packed = _rd32(d + 100)
    if packed != 0:
        if kind == 5 and val_own == 0:
            return
        rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
        return
    nent = _rd32(d + 40)
    entries = _rd64(d + 8)
    if kind == 5:
        if val_own == 0:
            return
        if val_own == 1:
            rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
            return
        i = 0
        while i < nent:
            e = entries + i * 32
            if _rd64(e + 0) != 0:
                if _dict_scalar_matches(_rd64(e + 16), cid) == 0:
                    rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
                    return
            i += 1
        return
    if kind == 6:
        if val_own == 0:
            rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
            return
        i = 0
        while i < nent:
            e = entries + i * 32
            if _rd64(e + 0) != 0:
                vw = _rd64(e + 16)
                if _is_heap_val(vw) != 0:
                    if rt.pa_any_type(vw, 0) != cid:
                        rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
                        return
                elif val_own != 1:
                    rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
                    return
            i += 1
        return
    if kind == 2:
        i = 0
        while i < nent:
            e = entries + i * 32
            if _rd64(e + 0) != 0:
                vw = _rd64(e + 16)
                if vw == 0 or rt.pa_isinstance(vw, cid) == 0:
                    rt.pa_raise_c("TypeError", "dynamic dict element is not an instance of the annotated class")
                    return
            i += 1


def pa_dyn_check_dict(v: int, kk: int, kc: int, vk: int, vc: int) -> None:
    if v == 0:
        return
    if kk == 5 and kc == 2 and vk == 5 and vc == 2 and rt.pa_any_stats_on == 0:
        if _rd32(v + 100) == 0 and _rd32(v + 64) == 3 and _rd32(v + 72) == 2:
            if _rd64(v + 0) == _rd32(v + 40):
                nent = _rd32(v + 40)
                entries = _rd64(v + 8)
                ok = 1
                i = 0
                while i < nent and ok != 0:
                    e = entries + i * 32
                    k = _rd64(e + 8)
                    val = _rd64(e + 16)
                    if k < 0 or k >= 65536 or val < 0 or val >= 65536:
                        ok = 0
                    i += 1
                if ok != 0:
                    return
    _dict_check_key(v, kk, kc)
    _dict_check_val(v, vk, vc)


# ── pa_dyn_check_nested ──────────────────────────────────────────────────────
def _dd_parse_all(data: int, n: int, buf: int) -> int:
    if n <= 0:
        return -1
    pos = 0
    used = 0
    sp = 0
    root = -1
    while sp > 0 or root < 0:
        if pos >= n or used >= 64:
            return -1
        idx = used
        used += 1
        base = idx * 4
        c = _rd8(data + pos)
        pos += 1
        kind = -1
        cid = 0
        if c == 63:
            kind = 0
        elif c == 73:
            kind = 10
            cid = 2
        elif c == 79:
            kind = 10
            cid = 1
        elif c == 70:
            kind = 10
            cid = 3
        elif c == 105:
            kind = 1
        elif c == 115:
            kind = 2
        elif c == 98:
            kind = 3
        elif c == 102:
            kind = 4
        elif c == 111:
            kind = 5
        elif c == 103:
            kind = 6
        elif c == 99:
            neg = 0
            if pos < n and _rd8(data + pos) == 45:
                neg = 1
                pos += 1
            u = 0
            digits = 0
            while pos < n and _rd8(data + pos) >= 48 and _rd8(data + pos) <= 57:
                dv = _rd8(data + pos) - 48
                u = u * 10 + dv
                pos += 1
                digits += 1
            if digits == 0 or pos >= n or _rd8(data + pos) != 59:
                return -1
            pos += 1
            kind = 7
            if neg != 0:
                cid = 0 - u
            else:
                cid = u
        elif c == 108:
            kind = 8
        elif c == 100:
            kind = 9
        else:
            return -1
        _wr64(buf + base * 8, kind)
        _wr64(buf + (base + 1) * 8, cid)
        _wr64(buf + (base + 2) * 8, -1)
        _wr64(buf + (base + 3) * 8, -1)
        if sp > 0:
            sp -= 1
            pslot = _rd64(buf + (256 + sp) * 8)
            _wr64(buf + pslot * 8, idx)
        elif root < 0:
            root = idx
        else:
            return -1
        if kind == 9:
            if sp + 2 > 72:
                return -1
            _wr64(buf + (256 + sp) * 8, base + 3)
            sp += 1
            _wr64(buf + (256 + sp) * 8, base + 2)
            sp += 1
        elif kind == 8:
            if sp + 1 > 72:
                return -1
            _wr64(buf + (256 + sp) * 8, base + 2)
            sp += 1
    if pos != n:
        return -1
    return used


def _dd_kind(nodes: int, idx: int) -> int:
    return _rd64(nodes + idx * 32)


def _dd_cid(nodes: int, idx: int) -> int:
    return _rd64(nodes + idx * 32 + 8)


def _dd_a(nodes: int, idx: int) -> int:
    return _rd64(nodes + idx * 32 + 16)


def _dd_b(nodes: int, idx: int) -> int:
    return _rd64(nodes + idx * 32 + 24)


def _dd_nullable(word: int, code: int) -> None:
    if rt.pa_any_is_none(word) != 0:
        return
    if (code != 2 and _is_heap_val(word) == 0) or rt.pa_any_type(word, 0) != code:
        rt.pa_raise_c("TypeError", "dynamic element does not match nullable annotation")


def _dd_word_type_is(word: int, code: int) -> int:
    if _is_heap_val(word) != 0 and rt.pa_any_type(word, 0) == code:
        return 1
    return 0


def _dd_check_value_obj(word: int, nodes: int, idx: int, depth: int) -> None:
    if depth > 24:
        rt.pa_raise_c("TypeError", "nested container annotation too deep")
        return
    kind = _dd_kind(nodes, idx)
    cid = _dd_cid(nodes, idx)
    if kind == 0:
        return
    if kind == 10:
        _dd_nullable(word, cid)
        return
    if kind == 1:
        if _is_heap_val(word) != 0 or rt.pa_any_type(word, 0) != 2:
            rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
        return
    if kind == 2 or kind == 3:
        code = 4 if kind == 2 else 5
        if _dd_word_type_is(word, code) == 0:
            rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
        return
    if kind == 4 or kind == 5 or kind == 6:
        rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
        return
    if kind == 7:
        if word == 0 or rt.pa_is_instance_of(word, cid) == 0:
            rt.pa_raise_c("TypeError", "dynamic list element is not an instance of the annotated class")
        return
    if kind == 8:
        _dd_check_list_obj(word, nodes, idx, depth + 1)
        return
    if kind == 9:
        _dd_check_dict_obj(word, nodes, idx, depth + 1)


def _dd_check_dict_word(word: int, nodes: int, idx: int, depth: int) -> None:
    kind = _dd_kind(nodes, idx)
    cid = _dd_cid(nodes, idx)
    if kind == 0:
        return
    if kind == 10:
        _dd_nullable(word, cid)
        return
    if kind == 1:
        if _is_heap_val(word) != 0 or rt.pa_any_type(word, 0) != 2:
            rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
        return
    if kind == 2 or kind == 3:
        code = 4 if kind == 2 else 5
        if _dd_word_type_is(word, code) == 0:
            rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
        return
    if kind == 4 or kind == 5 or kind == 6:
        rt.pa_raise_c("TypeError", "dynamic dict elements require explicit conversion")
        return
    if kind == 7:
        if word == 0 or rt.pa_is_instance_of(word, cid) == 0:
            rt.pa_raise_c("TypeError", "dynamic dict element is not an instance of the annotated class")
        return
    if kind == 8:
        _dd_check_list_obj(word, nodes, idx, depth + 1)
        return
    if kind == 9:
        _dd_check_dict_obj(word, nodes, idx, depth + 1)


def _dd_check_list_obj(p: int, nodes: int, idx: int, depth: int) -> None:
    if depth > 24:
        rt.pa_raise_c("TypeError", "nested container annotation too deep")
        return
    if p == 0 or _is_heap_val(p) == 0:
        rt.pa_raise_c("TypeError", "dynamic value is not a list for the annotated container")
        return
    if _rd8(p - 32 + 24) != 1:
        rt.pa_raise_c("TypeError", "dynamic value is not a list for the annotated container")
        return
    ln = _rd64(p + 0)
    data = _rd64(p + 16)
    ek = _rd64(p + 24)
    child = _dd_a(nodes, idx)
    kind = _dd_kind(nodes, child)
    cid = _dd_cid(nodes, child)
    if kind == 0:
        return
    if kind == 10:
        if ln != 0 and (ek == 4 or (cid != 2 and ek == 0)):
            rt.pa_raise_c("TypeError", "raw list requires nullable element conversion")
            return
        i = 0
        while i < ln:
            _dd_nullable(_rd64(data + i * 8), cid)
            i += 1
        return
    if kind == 1:
        if ek == 4:
            rt.pa_raise_c("TypeError", "raw float list requires element conversion")
            return
        if ek == 0:
            return
        if ek == 1:
            i = 0
            while i < ln:
                if rt.pa_any_type(_rd64(data + i * 8), 5) != 2:
                    rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
                    return
                i += 1
            return
        i = 0
        while i < ln:
            w = _rd64(data + i * 8)
            if _is_heap_val(w) != 0 or rt.pa_any_type(w, 0) != 2:
                rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
                return
            i += 1
        return
    if kind == 2 or kind == 3:
        code = 4 if kind == 2 else 5
        if ek == 4:
            rt.pa_raise_c("TypeError", "raw float list requires element conversion")
            return
        if ek == 3 and ln == 0:
            return
        if ek != 1 and ek != 2:
            rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
            return
        if ek == 1:
            i = 0
            while i < ln:
                if rt.pa_any_type(_rd64(data + i * 8), 5) != code:
                    rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
                    return
                i += 1
            return
        i = 0
        while i < ln:
            if _dd_word_type_is(_rd64(data + i * 8), code) == 0:
                rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
                return
            i += 1
        return
    if kind == 7:
        i = 0
        while i < ln:
            e = _rd64(data + i * 8)
            if e == 0 or rt.pa_is_instance_of(e, cid) == 0:
                rt.pa_raise_c("TypeError", "dynamic list element is not an instance of the annotated class")
                return
            i += 1
        return
    if kind == 4:
        if ln == 0 or ek == 4:
            return
        rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
        return
    if kind == 5:
        if ln == 0:
            return
        if ek == 1 or ek == 4:
            rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
        return
    if kind == 6:
        if ln == 0:
            return
        if ek == 0 or ek == 4:
            rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
        return
    if kind == 8 or kind == 9:
        if ek == 4:
            rt.pa_raise_c("TypeError", "raw float list requires element conversion")
            return
        if ek == 0:
            rt.pa_raise_c("TypeError", "dynamic list element does not match annotation")
            return
        i = 0
        while i < ln:
            _dd_check_value_obj(_rd64(data + i * 8), nodes, child, depth + 1)
            i += 1


def _dd_check_dict_obj(p: int, nodes: int, idx: int, depth: int) -> None:
    if depth > 24:
        rt.pa_raise_c("TypeError", "nested container annotation too deep")
        return
    if p == 0 or _is_heap_val(p) == 0:
        rt.pa_raise_c("TypeError", "dynamic value is not a dict for the annotated container")
        return
    if _rd8(p - 32 + 24) != 4:
        rt.pa_raise_c("TypeError", "dynamic value is not a dict for the annotated container")
        return
    ln = _rd64(p + 0)
    if ln == 0:
        return
    ki = _dd_a(nodes, idx)
    vi = _dd_b(nodes, idx)
    kk = _dd_kind(nodes, ki)
    kcid = _dd_cid(nodes, ki)
    vk = _dd_kind(nodes, vi)
    vcid = _dd_cid(nodes, vi)
    packed = _rd32(p + 100)
    key_kind = _rd32(p + 64)
    val_own = _rd32(p + 72)
    nent = _rd32(p + 40)
    entries = _rd64(p + 8)
    if kk == 4 or kk == 5 or kk == 6:
        code = 3 if kk == 4 else (1 if kk == 5 else 6)
        if _dict_mark_ok(p, code, 1) == 0:
            rt.pa_raise_c("TypeError", "dynamic dict elements require explicit conversion")
            return
    elif kk != 0:
        if packed != 0:
            if kk != 2:
                rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
                return
        elif not ((kk == 1 and key_kind == 0) or (kk == 2 and key_kind == 1)):
            i = 0
            while i < nent:
                e = entries + i * 32
                if _rd64(e + 0) != 0:
                    _dd_check_dict_word(_rd64(e + 8), nodes, ki, depth + 1)
                i += 1
    if vk == 4 or vk == 5 or vk == 6:
        code2 = 3 if vk == 4 else (1 if vk == 5 else 6)
        if _dict_mark_ok(p, code2, 0) == 0:
            rt.pa_raise_c("TypeError", "dynamic dict elements require explicit conversion")
            return
    elif vk != 0:
        if packed != 0:
            if not (vk == 1 and val_own == 0):
                rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
                return
        elif vk == 1 and val_own == 0:
            return
        elif vk == 1 and val_own == 1:
            rt.pa_raise_c("TypeError", "dynamic dict element does not match annotation")
            return
        else:
            i = 0
            while i < nent:
                e = entries + i * 32
                if _rd64(e + 0) != 0:
                    _dd_check_dict_word(_rd64(e + 16), nodes, vi, depth + 1)
                i += 1


def pa_dyn_check_nested(v: int, desc: int) -> None:
    if desc == 0:
        return
    data = _rd64(desc + 24)
    ln = _rd64(desc + 8)
    if data == 0 or ln <= 0:
        return
    buf: int = rt.malloc(328 * 8)
    used = _dd_parse_all(data, ln, buf)
    if used <= 0:
        rt.free(buf)
        rt.pa_raise_c("TypeError", "invalid nested container type descriptor")
        return
    kind = _dd_kind(buf, 0)
    cid = _dd_cid(buf, 0)
    if kind == 8:
        _dd_check_list_obj(v, buf, 0, 0)
    elif kind == 9:
        _dd_check_dict_obj(v, buf, 0, 0)
    elif kind == 7:
        if v == 0 or rt.pa_is_instance_of(v, cid) == 0:
            rt.free(buf)
            rt.pa_raise_c("TypeError", "dynamic value is not an instance of the annotated class")
            return
    elif kind != 0:
        _dd_check_value_obj(v, buf, 0, 0)
    rt.free(buf)
