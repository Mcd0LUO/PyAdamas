# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


# In-place string append at optimized levels.
# Rewrites `s = s + t` (s = uniquely owned str local slot) into
#   slot.addr s ; <keep load of t in place> ; call.rt pa_str_iadd_slot(%slotaddr, %t)
# Only when the instruction window proves unique ownership:
#   load.slot s | load.slot t(!=s,str) or const.str | bin.add(str) | rc_temp |
#   rc_temp_take | load.slot s | store.slot s | rc_dec(old),
# and each of the two load.slot s vregs is used once. Rewrite: line i becomes slot.addr
# (reuse its dst; leave type comment empty if unset), i+2 becomes call.rt (dst = -1),
# delete i+3..i+7; i+1 (load of t) must stay in place so its operand stays defined.
# vreg numbering is unchanged (bin result becomes a ghost vreg; vreg_ty is not shrunk).
# The global-slot version (load/store.global window) is not ported: 0 hits in 42 -O2 diffs.

def rec_count_use(f: IrFn, v: int) -> int:
    count: int = 0
    for block in f.blocks:
        for rec in block.insts:
            for reg in borrow_operands(rec):
                if reg == v:
                    count += 1
    return count

# Helpers for bounds-check-free sequence element loads under -O2 lowering.
# Criterion: with opt_level >= 1, a (materialized) list/tuple element load emits
# index.get.unchecked. Decided from original and materialized type text: str/bytes
# materialized to list also qualify (seq_ty rewritten after conversion); dict/set/range
# materialize to list but do not use indexed loads, so exclude them by original type.
def opt_seq_unchk(m: IrMod, orig_ty: str, conv_ty: str) -> int:
    if m.options.level < 1 or not conv_ty.startswith("list["):
        return 0
    if ty_is_list_ty(orig_ty) == 1 or orig_ty == IR_STR or orig_ty == "bytes":
        return 1
    return 0

def e_index_get_opt(m: IrMod, f: IrFn, base: int, idx: int, ty: str, unchk: int) -> int:
    if unchk == 1:
        return e_index_get_unchecked(m, f, base, idx, ty)
    return e_index_get(m, f, base, idx, ty)


# bytes / bytes.decode / str.encode argument binding: evaluate each argument once in
# source order, then place by parameter name and validate (side effects precede binding errors).
def codec_raise_type_si(m: IrMod, f: IrFn, si: int) -> int:
    tv: int = e_const_str(m, f, intern_str(m, "TypeError"))
    mv: int = e_const_str(m, f, si)
    nm: str = "pa_raise"
    if f.zc_depth > 0:
        nm = "pa_eh_raise"
    e_call_rt_void(m, f, nm, [tv, mv])
    return e_const_int(m, f, 0)


def codec_raise_type_text(m: IrMod, f: IrFn, msg: str) -> int:
    return codec_raise_type_si(m, f, intern_str(m, msg))


def codec_arg_tc(m: IrMod, ty: str) -> int:
    if ty == IR_STR:
        return 1
    if ty == "unknown" or ty == "object" or ty_union_domain(ty) == 1:
        return 0
    if ty == IR_NONE:
        return 2
    if ty == IR_INT:
        return 3
    if ty == IR_FLOAT:
        return 4
    if ty == IR_BOOL:
        return 5
    if ty == "bytes":
        return 6
    if ty_is_list_ty(ty) == 1:
        return 7
    if ty_is_tuple_ty(ty) == 1:
        return 8
    if ty_is_dict_ty(ty):
        return 9
    if ty_is_set_ty(ty):
        return 10
    return 11


def codec_kw_param_index(kind: int, kname: str) -> int:
    if kind == 2:
        if kname == "source":
            return 0
        if kname == "encoding":
            return 1
        if kname == "errors":
            return 2
        return -1
    if kname == "encoding":
        return 0
    if kname == "errors":
        return 1
    return -1


def codec_bind_call(m: IrMod, f: IrFn, env: Env, n: Node, kind: int) -> list[int]:
    # Returns [v0, v1, v2, tc0, tc1, tc2, bind_err_si]; bytes slots 0/1/2 are source/encoding/errors,
    # decode/encode slots 0/1 are encoding/errors (slot 2 unused). tc == -1 means not passed.
    fname: str = "decode"
    if kind == 1:
        fname = "encode"
    elif kind == 2:
        fname = "bytes"
    nparams: int = 3 if kind == 2 else 2
    vals: list[int] = [-1, -1, -1]
    tcs: list[int] = [-1, -1, -1]
    kbound: list[int] = [0, 0, 0]
    npos: int = 0
    nkw: int = 0
    emsg: str = ""
    ag: list[Node] = maybe_grp(n, "args:")
    i: int = 0
    while i < len(ag):
        kid: Node = ag[i]
        if kid.kind == "BIN" and kid.head == "Starred":
            unsup(fname + " starred argument")
        v: int = gen_expr(m, f, env, kid)
        if npos < nparams:
            vals[npos] = v
            tcs[npos] = codec_arg_tc(m, expr_type(m, env, kid))
        npos += 1
        i += 1
    gi: int = 0
    while gi < len(n.groups):
        lab: str = n.groups[gi].label
        if lab.startswith("keyword "):
            nkw += 1
            kname: str = lab[8:len(lab) - 1]
            kv: list[Node] = n.groups[gi].kids
            if len(kv) != 1:
                unsup(fname + " keyword shape")
            if kname == "**":
                gen_expr(m, f, env, kv[0])
                if emsg == "":
                    emsg = fname + "() does not support ** keyword unpacking"
            else:
                v = gen_expr(m, f, env, kv[0])
                tc: int = codec_arg_tc(m, expr_type(m, env, kv[0]))
                pi: int = codec_kw_param_index(kind, kname)
                if pi < 0:
                    if emsg == "":
                        emsg = "'" + kname + "' is an invalid keyword argument for " + fname + "()"
                else:
                    if kbound[pi] == 1:
                        if emsg == "":
                            emsg = fname + "() got multiple values for keyword argument '" + kname + "'"
                    elif pi < npos:
                        if emsg == "":
                            emsg = ("argument for " + fname + "() given by name ('" + kname +
                                    "') and position (" + str(pi + 1) + ")")
                    vals[pi] = v
                    tcs[pi] = tc
                    kbound[pi] = 1
        gi += 1
    if npos + nkw > nparams:
        emsg = (fname + "() takes at most " + str(nparams) + " arguments (" +
                str(npos + nkw) + " given)")
    esi: int = -1
    if emsg != "":
        esi = intern_str(m, emsg)
    out: list[int] = [vals[0], vals[1], vals[2], tcs[0], tcs[1], tcs[2], esi]
    return out


def codec_opt_str_arg(m: IrMod, f: IrFn, v: int, tc: int, which: int, fn_kind: int) -> int:
    # Omitted returns NULL (const.int 0); static str passes through; others go to the runtime
    # check (raises TypeError for non-str).
    if tc < 0:
        return e_const_int(m, f, 0)
    if tc == 1:
        return v
    w: int = v
    if tc != 0:
        w = e_const_int(m, f, 0)
    return e_call_rt(m, f, "pa_codec_arg_str", IR_STR,
                     [w, e_const_int(m, f, tc), e_const_int(m, f, which),
                      e_const_int(m, f, fn_kind)])


def gen_bytes_decode_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    if len(maybe_grp(n, "args:")) == 0 and call_has_keywords(n) == 0:
        # Fast path without args keeps the legacy canonical IR (pa_bytes_decode now does strict UTF-8).
        rv0: int = e_call_rt(m, f, "pa_bytes_decode", IR_STR, [recv])
        rc_temp_push_borrowed(m, f, rv0)
        return rv0
    b: list[int] = codec_bind_call(m, f, env, n, 0)
    if b[6] >= 0:
        return codec_raise_type_si(m, f, b[6])
    encv: int = codec_opt_str_arg(m, f, b[0], b[3], 0, 0)
    errv: int = codec_opt_str_arg(m, f, b[1], b[4], 1, 0)
    rv: int = e_call_rt(m, f, "pa_bytes_decode_ex", IR_STR, [recv, encv, errv])
    rc_temp_push_borrowed(m, f, rv)
    return rv


def gen_str_encode_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    if len(maybe_grp(n, "args:")) == 0 and call_has_keywords(n) == 0:
        rve0: int = e_call_rt(m, f, "pa_str_encode", "bytes", [recv])
        rc_temp_push_borrowed(m, f, rve0)
        return rve0
    b: list[int] = codec_bind_call(m, f, env, n, 1)
    if b[6] >= 0:
        return codec_raise_type_si(m, f, b[6])
    encv: int = codec_opt_str_arg(m, f, b[0], b[3], 0, 1)
    errv: int = codec_opt_str_arg(m, f, b[1], b[4], 1, 1)
    rv: int = e_call_rt(m, f, "pa_str_encode_ex", "bytes", [recv, encv, errv])
    rc_temp_push_borrowed(m, f, rv)
    return rv


def codec_pure_const_seq(n: Node) -> bool:
    # Re-materializing a pure constant list/tuple literal has no observable side effects; keep the
    # legacy canonical IR to preserve the asm contract.
    if n.kind != "SEQ" or (n.head != "List" and n.head != "Tuple"):
        return False
    i: int = 0
    while i < len(n.kids):
        k: Node = n.kids[i]
        if k.kind != "LEAF":
            return False
        h: str = k.head
        if not h.startswith("Constant(") and h != "Name(True)" and h != "Name(False)" and h != "Name(None)":
            return False
        i += 1
    return True


def gen_bytes_builtin_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    argsb: list[Node] = maybe_grp(n, "args:")
    if len(argsb) == 1 and call_has_keywords(n) == 0:
        atb0: str = expr_type(m, env, argsb[0])
        if ((atb0 == "list[int]" or atb0 == "list[bool]" or bytes_tuple_ok(m, atb0)) and
                codec_pure_const_seq(argsb[0])):
            gen_expr(m, f, env, argsb[0])
            itemb: int = gen_expr(m, f, env, argsb[0])
            rvb0: int = e_call_rt(m, f, "pa_bytes_from_list", "bytes", [itemb])
            rc_temp_push_borrowed(m, f, rvb0)
            return rvb0
    b: list[int] = codec_bind_call(m, f, env, n, 2)
    if b[6] >= 0:
        return codec_raise_type_si(m, f, b[6])
    encv: int = codec_opt_str_arg(m, f, b[1], b[4], 0, 2)
    errv: int = codec_opt_str_arg(m, f, b[2], b[5], 1, 2)
    src_v: int = b[0]
    if b[3] < 0:
        if b[4] >= 0:
            return codec_raise_type_text(m, f, "encoding without a string argument")
        if b[5] >= 0:
            return codec_raise_type_text(m, f, "errors without a string argument")
        rve: int = e_call_rt(m, f, "pa_bytes_zeros", "bytes", [e_const_int(m, f, 0)])
        rc_temp_push_borrowed(m, f, rve)
        return rve
    src_node: Node = Node()
    if len(argsb) > 0:
        src_node = argsb[0]
    else:
        gi: int = 0
        while gi < len(n.groups):
            if n.groups[gi].label == "keyword source:" and len(n.groups[gi].kids) == 1:
                src_node = n.groups[gi].kids[0]
            gi += 1
    atb: str = expr_type(m, env, src_node)
    if atb == IR_STR:
        if b[4] < 0:
            return codec_raise_type_text(m, f, "string argument without an encoding")
        rvs: int = e_call_rt(m, f, "pa_str_encode_ex", "bytes", [src_v, encv, errv])
        rc_temp_push_borrowed(m, f, rvs)
        return rvs
    if b[4] >= 0:
        return codec_raise_type_text(m, f, "encoding without a string argument")
    if b[5] >= 0:
        return codec_raise_type_text(m, f, "errors without a string argument")
    if atb == "bytes":
        return src_v
    if atb == IR_INT or atb == IR_BOOL or atb == "u64":
        avz: int = coerce(m, f, src_v, atb, IR_INT)
        rvz: int = e_call_rt(m, f, "pa_bytes_zeros", "bytes", [avz])
        rc_temp_push_borrowed(m, f, rvz)
        return rvz
    if atb == "list[int]" or atb == "list[bool]" or bytes_tuple_ok(m, atb):
        rvl: int = e_call_rt(m, f, "pa_bytes_from_list", "bytes", [src_v])
        rc_temp_push_borrowed(m, f, rvl)
        return rvl
    if ty_is_range_ty(atb):
        lstr: int = e_call_rt(m, f, "pa_range_to_list", "list[int]", [src_v])
        rc_temp_push_borrowed(m, f, lstr)
        rvr: int = e_call_rt(m, f, "pa_bytes_from_list", "bytes", [lstr])
        rc_temp_push_borrowed(m, f, rvr)
        return rvr
    unsup("bytes(" + atb + ")")
    return src_v


def str_iadd_refine_fn(f: IrFn) -> None:
    bi: int = 0
    while bi < len(f.blocks):
        ins: list[Rec] = f.blocks[bi].insts
        i: int = 0
        while i + 7 < len(ins):
            l1: Rec = ins[i]
            l2: Rec = ins[i + 1]
            bn: Rec = ins[i + 2]
            t1: Rec = ins[i + 3]
            t2: Rec = ins[i + 4]
            l3: Rec = ins[i + 5]
            st: Rec = ins[i + 6]
            dc: Rec = ins[i + 7]
            ok: bool = False
            s: int = -1
            if bn.op == "bin.add" and bn.typ == IR_STR and l1.op == "load.slot" and l1.dst >= 0:
                s = rec_slot(l1)
                if s >= 0 and s < len(f.slot_ty) and f.slot_ty[s] == IR_STR:
                    b_ok: bool = False
                    if l2.op == "const.str" and l2.dst >= 0:
                        b_ok = True
                    elif l2.op == "load.slot" and l2.dst >= 0:
                        s2: int = rec_slot(l2)
                        if s2 >= 0 and s2 != s and s2 < len(f.slot_ty) and f.slot_ty[s2] == IR_STR:
                            b_ok = True
                    if b_ok:
                        ab: list[int] = borrow_operands(bn)
                        ok = len(ab) == 2 and ab[0] == l1.dst and ab[1] == l2.dst
            if ok:
                if ls_unary_rt(t1, "pa_rc_temp", bn.dst):
                    if ls_unary_rt(t2, "pa_rc_temp_take", bn.dst):
                        if l3.op == "load.slot" and rec_slot(l3) == s and st.op == "store.slot":
                            if (rec_slot(st) == s and rec_value(st) == bn.dst
                                    and ls_unary_rt(dc, "pa_rc_dec", l3.dst)
                                    and rec_count_use(f, l1.dst) == 1
                                    and rec_count_use(f, l3.dst) == 1):
                                addr: Rec = rec_storage("slot.addr", s, -1)
                                addr.dst = l1.dst
                                addr.line = l1.line
                                rec_seal(addr)
                                ins[i] = addr
                                append: Rec = rec_call("call.rt", "pa_str_iadd_slot", [l1.dst, l2.dst])
                                append.dash = 1
                                append.line = bn.line
                                rec_seal(append)
                                ins[i + 2] = append
                                kd: int = 0
                                while kd < 5:
                                    ins.pop(i + 3)
                                    kd += 1
            i += 1
        bi += 1

# Container element kinds, slice types, and dynamic element writes.
# Helper tables matching lower list_kind/store_list_elem/heap_arg. Previously append/index
# writes only accepted known matching element types; list[unknown] writes (bare list
# annotations or mixed literals) must dispatch pa_list_prep by container kind.
def tuple_dynamic_get(m: IrMod, f: IrFn, seq: int, index: int, ty: str) -> int:
    et: str = m.semantic.types.tuple_variadic_element(ty)
    if et != "" and et != "unknown":
        return e_index_get(m, f, seq, index, et)
    if m.policy.dynamic_values:
        # Positions are runtime-determined; encode raw float/bool/None per position, others stay machine words.
        tags: str = ""
        for item in m.semantic.types.tuple_elements(ty):
            if item == IR_FLOAT:
                tags += "f"
            elif item == IR_BOOL:
                tags += "b"
            elif item == IR_NONE:
                tags += "n"
            else:
                tags += "w"
        if "f" in tags or "b" in tags or "n" in tags:
            descriptor: int = e_const_str(m, f, intern_str(m, tags))
            result: int = e_call_rt(m, f, "pa_tuple_dynamic_get", "unknown", [seq, index, descriptor])
            rc_temp_push_unknown(m, f, result)
            return result
    return e_index_get(m, f, seq, index, et)


def tuple_iteration_source(m: IrMod, f: IrFn, seq: int, ty: str, et: str) -> int:
    # Materializing consumers cannot recover per-position types from the tuple header.
    if et != "unknown" or ty.endswith(", ...]") or not m.policy.iterator_protocol:
        return seq
    values: list[int] = []
    for i in range(len(m.semantic.types.tuple_elements(ty))):
        v: int = tuple_dynamic_get(m, f, seq, e_const_int(m, f, i), ty)
        rc_inc_unknown(m, f, v)
        values.append(v)
    out: int = e_list_new(m, f, values, "list[unknown]")
    rc_temp_push(m, f, out)
    return out


def unpack_source(m: IrMod, f: IrFn, v: int, ty: str, count: int) -> int:
    # Check length before writing any target. Fixed tuples known to match add no runtime work.
    if not m.policy.dynamic_values:
        return v
    if ty_is_tuple_ty(ty) == 1 and ty.find("...") < 0 and len(m.semantic.types.tuple_elements(ty)) == count:
        return v
    if ty == "unknown":
        v = e_call_rt(m, f, "pa_any_iter_list", "list[unknown]", [v])
        rc_temp_push_borrowed(m, f, v)
    elif ty_is_tuple_ty(ty) == 0 and ty_is_list_ty(ty) == 0:
        return v
    have: int = e_len(m, f, v)
    want: int = e_const_int(m, f, count)
    ok: int = fn_new_block(f, "unpack.ok")
    bad: int = fn_new_block(f, "unpack.mismatch")
    e_branch(m, f, e_cmp(m, f, "eq", have, want), ok, bad)
    fn_switch(f, bad)
    mod_raise_type_msg(m, f, "ValueError", "unpack length mismatch: expected " + str(count))
    fn_switch(f, ok)
    return v


def tuple_slice_ty(scope_ctx: PyImportContext, ty: str) -> str:
    # Result type of a static tuple slice: variadic tuple[E, ...].
    ets: list[str] = scope_ctx.semantic.types.tuple_elements(ty)
    e0: str = ""
    i: int = 0
    while i < len(ets):
        t: str = ets[i]
        if t == "...":
            i += 1
            continue
        if e0 == "":
            e0 = t
        elif e0 != t:
            unsup("slice of " + ty)
        i += 1
    if e0 == "":
        unsup("slice of " + ty)
    return "tuple[" + e0 + ", ...]"


def nonlist_slice_ty(scope_ctx: PyImportContext, bt: str) -> str:
    # Slice result type for non-str/list bases: bytes -> bytes; homogeneous tuple -> tuple[E, ...].
    if bt == "bytes":
        return "bytes"
    if ty_is_tuple_ty(bt) == 1:
        return tuple_slice_ty(scope_ctx, bt)
    unsup("slice of " + bt)
    return ""


def write_kind_of(imports_ctx: PyImportContext, ty: str) -> int:
    # Write-site value kind: 0 non-heap scalar / 1 heap / 2 unknown / 4 float.
    if ty == IR_FLOAT:
        return 4
    return own_kind_of(imports_ctx, ty)


def heap_arg_of(imports_ctx: PyImportContext, ty: str) -> int:
    # Heap argument for ListAppend/ListPrep: 0 / 1 / 2 / 4.
    if ty in ("", "unknown"):
        return 2
    if ty == IR_FLOAT:
        return 4
    if is_heap(imports_ctx, ty) == 1:
        return 1
    return 0


def seq_list_kind(imports_ctx: PyImportContext, ty: str) -> int:
    # list_kind: 0 non-heap / 1 heap / 2 unknown or mixed / 3 undecided (hole) / 4 all float.
    if not ty.startswith("list["):
        return -1
    inner: str = ty[5:len(ty) - 1]
    if inner in ("", "unknown"):
        return 3
    if inner == IR_FLOAT:
        return 4
    return own_kind_of(imports_ctx, inner)


def dict_mark_bits(m: IrMod, ty: str) -> int:
    # Key/value domain flag bits for the target dict (same values as runtime DICT_F_*); only float/bool/big.
    if not ty.startswith("dict[") or len(ty) <= 6:
        return 0
    kt: str = m.semantic.types.dict_key(ty)
    vt: str = m.semantic.types.dict_value(ty)
    bits: int = 0
    if kt == IR_FLOAT:
        bits = bits | 4
    elif kt == IR_BOOL:
        bits = bits | 8
    elif kt == "big":
        bits = bits | 16
    if vt == IR_FLOAT:
        bits = bits | 32
    elif vt == IR_BOOL:
        bits = bits | 64
    elif vt == "big":
        bits = bits | 128
    return bits

def mark_dict_typed(m: IrMod, f: IrFn, d: int, ty: str) -> None:
    if m.policy.canonical_serialization:
        return
    bits: int = dict_mark_bits(m, ty)
    if bits != 0:
        e_call_rt_void(m, f, "pa_dict_mark_flags", [d, e_const_int(m, f, bits)])

def cls_boundary_hash(m: IrMod, t: str) -> int:
    # Stable class-boundary id: local classes use qual, imported user classes use layout.key;
    # both match the FNV-1a 64 word 8 in runtime class metadata. Native stdlib classes are skipped.
    if ty_is_cls(m.imports, t):
        ci: int = cls_find(m.imports, t)
        if ci >= 0:
            q: str = m.imports.registry.items[ci].qual
            if q == "":
                q = m.identity.runtime_name + "." + t
            return cls_id_hash(q)
    pci: int = pymodcls_by_ty(m.imports, t)
    if pci >= 0:
        lay: PyClassLayout = m.imports.layouts[pci]
        if lay.mod not in PY_MODULE_PATHS:
            return cls_id_hash(lay.key)
    return 0

def dyn_desc_of(m: IrMod, t: str) -> str:
    # Target type -> runtime nested descriptor string; "" means unsupported/skip (Optional/union/tuple, etc.).
    if t == "" or t == "unknown" or t == "object" or t == "Any":
        return "?"
    if t == IR_INT:
        return "i"
    if t == IR_STR:
        return "s"
    if t == "bytes":
        return "b"
    if t == IR_FLOAT:
        return "f"
    if t == IR_BOOL:
        return "o"
    if t == "big":
        return "g"
    if ty_opt_inner(t) != "" or t.find(" | ") >= 0:
        return ""
    if t in ("list", "dict", "set", "tuple"):
        return "?"
    if ty_is_list_ty(t) == 1:
        d: str = dyn_desc_of(m, t[5:len(t) - 1])
        if d == "":
            return ""
        return "l" + d
    if ty_is_dict_ty(t):
        dp: list[str] = ty_split_top(t[5:len(t) - 1])
        if len(dp) < 2:
            return ""
        kd: str = dyn_desc_of(m, dp[0])
        vd: str = dyn_desc_of(m, dp[1])
        if kd == "" or vd == "":
            return ""
        return "d" + kd + vd
    ch: int = cls_boundary_hash(m, t)
    if ch != 0:
        return "c" + str(ch) + ";"
    return ""

def dyn_target_needs_desc(m: IrMod, t: str) -> bool:
    # Nested container elements/key-values or class targets need recursive descriptor checks (scalars keep existing guards).
    if t == "" or t == "unknown" or t == "object" or t == "Any":
        return False
    if ty_opt_inner(t) != "" or t.find(" | ") >= 0:
        return False
    if t in ("list", "dict", "set", "tuple"):
        return False
    if ty_is_list_ty(t) == 1 or ty_is_dict_ty(t):
        return True
    return cls_boundary_hash(m, t) != 0

def dyn_emit_nested_check(m: IrMod, f: IrFn, v: int, target: str) -> bool:
    desc: str = dyn_desc_of(m, target)
    if desc == "" or desc == "?":
        return False
    e_call_rt_void(m, f, "pa_dyn_check_nested",
                   [v, e_const_str(m, f, intern_str(m, desc))])
    return True

def check_list_bulk_write(m: IrMod, f: IrFn, env: Env, target: Node, dst: str, src: str, v: int) -> None:
    # Slice and extend copy only the outer layer. Validate dynamic ints before writing; nested rows still alias.
    if src == dst or not src.startswith("list[") or not dst.startswith("list["):
        return
    if is_name_expr(target) and not name_declared_ann(m, f, env, head_args(target.head)):
        return
    if dst == "list[int]":
        decl_cross_guard(src, dst, "integer list bulk write")
        check_int_list_words(m, f, v, src, dst)
    elif dst == "list[str]" or dst == "list[bytes]":
        if src == "list[unknown]":
            code: int = tt_type_code(dst[5:len(dst) - 1])
            if code > 0:
                e_call_rt_void(m, f, "pa_dyn_check",
                               [v, e_const_int(m, f, 6), e_const_int(m, f, code)])
    elif dst.startswith("list[") and len(dst) > 6 and dyn_target_needs_desc(m, dst[5:len(dst) - 1]):
        check_dynamic_list_alias(src, dst)
        decl_cross_guard(src, dst, "nested list bulk write")
        check_int_list_words(m, f, v, src, dst)


def take_owned_fresh(m: IrMod, f: IrFn, v: int, dst_ty: str, src_ty: str) -> int:
    # move_fresh: fresh with either side heap -> rc_temp_take transfers ownership (net push -1).
    if is_heap(m.imports, dst_ty) == 0 and is_heap(m.imports, src_ty) == 0:
        return 0
    if fresh_take(f, v) == 0:
        return 0
    rc_temp_take(m, f, v)
    f.rc_pushes -= 1
    return 1


def store_list_elem_pa(m: IrMod, f: IrFn, recv: int, recv_ty: str, v: int,
                       vty: str, owned: int) -> None:
    # store_list_elem: undecided container (3), kind conflict, or unknown value goes to runtime
    # pa_list_prep to fix the kind and retain; mixed containers (2) retain by heap-ness only.
    lk: int = seq_list_kind(m.imports, recv_ty)
    if lk <= 0:
        # Non-heap element container (lk 0): writes need no retain/prep (retain_elem(0) returns directly).
        return
    vk: int = write_kind_of(m.imports, vty)
    if lk == 2:
        if owned == 0:
            retain_elem_kind(m, f, v, 2, vty)
        return
    if lk == 3 or lk != vk:
        e_call_rt_void(m, f, "pa_list_prep",
                       [recv, v, e_const_int(m, f, vk), e_const_int(m, f, owned)])
        return
    if owned == 0:
        retain_elem_kind(m, f, v, lk, vty)


def retain_elem_kind(m: IrMod, f: IrFn, v: int, kind: int, vty: str) -> None:
    # retain_elem(v, kind): kind 0 returns directly; heap sources rc_inc; unknown sources retain
    # via the registry (float kind 4 is non-heap -> no retain).
    if kind == 0:
        return
    # Check the post-coerce value actually stored; float -> unknown is already boxed, so the
    # original float type cannot decide ownership. The container must still own this ref after temp cleanup.
    if kind == 2 and vty == IR_FLOAT and fn_vty(f, v) == "unknown":
        rc_inc_unknown(m, f, v)
        return
    if is_heap(m.imports, vty) == 1:
        rc_inc(m, f, v)
        return
    if vty in ("unknown", ""):
        rc_inc_unknown(m, f, v)
