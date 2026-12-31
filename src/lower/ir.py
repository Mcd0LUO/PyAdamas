# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def e_const_int(m: IrMod, f: IrFn, v: int) -> int:
    return builder_def(m, f, IR_INT, rec_number("const.int", str(v)))


def e_const_int_ty(m: IrMod, f: IrFn, v: int, ty: str) -> int:
    return builder_def(m, f, ty, rec_number("const.int", str(v)))

def parse_u64_text(s: str) -> int:
    # Parse unsigned literal (with 0x/0o/0b and underscores) into i64 two's complement.
    t: str = ""
    i0: int = 0
    while i0 < len(s):
        if s[i0] != "_":
            t += s[i0]
        i0 += 1
    base: int = 10
    if len(t) > 2 and t[0] == "0" and (t[1] == "x" or t[1] == "X"):
        base = 16
        t = t[2:]
    elif len(t) > 2 and t[0] == "0" and (t[1] == "o" or t[1] == "O"):
        base = 8
        t = t[2:]
    elif len(t) > 2 and t[0] == "0" and (t[1] == "b" or t[1] == "B"):
        base = 2
        t = t[2:]
    mag: u64 = cast_u64(0)
    base64: u64 = cast_u64(base)
    i1: int = 0
    while i1 < len(t):
        c: str = t[i1]
        dv: int = 0
        if c >= "0" and c <= "9":
            dv = ord(c) - 48
        elif c >= "a" and c <= "f":
            dv = ord(c) - 87
        elif c >= "A" and c <= "F":
            dv = ord(c) - 55
        else:
            unsup("bad digit in integer literal")
        mag = mag * base64 + cast_u64(dv)
        i1 += 1
    return cast_i64(mag)


def dec_mul_add(s: str, mul: int, add: int) -> str:
    # Multiply non-negative decimal string s by mul and add add.
    digs: list[int] = []
    i: int = len(s) - 1
    carry: int = add
    while i >= 0:
        cur: int = (ord(s[i]) - 48) * mul + carry
        digs.append(cur % 10)
        carry = cur // 10
        i -= 1
    while carry > 0:
        digs.append(carry % 10)
        carry = carry // 10
    out: str = ""
    k: int = len(digs) - 1
    while k >= 0:
        out += chr(48 + digs[k])
        k -= 1
    if out == "":
        return "0"
    return out


def big_norm_dec(txt: str) -> str:
    # Normalize big literal text (sign, underscores, radix prefix, trailing 'u64')
    # into canonical decimal without leading zeros.
    t: str = ""
    i: int = 0
    while i < len(txt):
        if txt[i] != "_":
            t += txt[i]
        i += 1
    neg: bool = False
    if len(t) > 0 and t[0] == "-":
        neg = True
        t = t[1:]
    if len(t) > 3 and t[len(t) - 3:] == "u64":
        t = t[0:len(t) - 3]
    base: int = 10
    if len(t) > 2 and t[0] == "0" and (t[1] == "x" or t[1] == "X"):
        base = 16
        t = t[2:]
    elif len(t) > 2 and t[0] == "0" and (t[1] == "o" or t[1] == "O"):
        base = 8
        t = t[2:]
    elif len(t) > 2 and t[0] == "0" and (t[1] == "b" or t[1] == "B"):
        base = 2
        t = t[2:]
    if t == "":
        unsup("empty big literal")
    dec: str = "0"
    i = 0
    while i < len(t):
        c: str = t[i]
        dv: int = 0
        if c >= "0" and c <= "9":
            dv = ord(c) - 48
        elif c >= "a" and c <= "f":
            dv = ord(c) - 87
        elif c >= "A" and c <= "F":
            dv = ord(c) - 55
        else:
            unsup("bad digit in big literal")
        if dv >= base:
            unsup("bad digit in big literal")
        dec = dec_mul_add(dec, base, dv)
        i += 1
    if neg and dec != "0":
        return "-" + dec
    return dec


def e_const_bool(m: IrMod, f: IrFn, v: int) -> int:
    return builder_def(m, f, IR_BOOL, rec_number("const.int", str(v)))


def e_const_none(m: IrMod, f: IrFn) -> int:
    r: Rec = Rec()
    r.op = "const.none"
    return builder_def(m, f, IR_NONE, r)


def e_const_str(m: IrMod, f: IrFn, si: int) -> int:
    return builder_def(m, f, IR_STR, rec_pool("const.str", si))


def e_const_str_ty(m: IrMod, f: IrFn, si: int, ty: str) -> int:
    return builder_def(m, f, ty, rec_pool("const.str", si))


def e_const_big(m: IrMod, f: IrFn, dec: str) -> int:
    # Big literals are borrowed from the module pool.
    return builder_def(m, f, "big", rec_pool("const.big", intern_big(m, dec)))


def e_const_float(m: IrMod, f: IrFn, v: float) -> int:
    return builder_def(m, f, IR_FLOAT, rec_number("const.float", float_ir_text(v)))


def e_func_addr(m: IrMod, f: IrFn, fidx: int, ty: str) -> int:
    return builder_def(m, f, ty, rec_reference("func.addr", fidx))


def e_load_slot(m: IrMod, f: IrFn, s: int, ty: str) -> int:
    return builder_def(m, f, ty, rec_storage("load.slot", s, -1))


def e_store_slot(m: IrMod, f: IrFn, s: int, v: int) -> None:
    builder_emit(m, f, rec_storage("store.slot", s, v))


def e_push_handler(m: IrMod, f: IrFn) -> int:
    # The handler lives in a temporary slot across non-local control flow.
    f.has_handlers = 1
    h: int = e_call_rt(m, f, "pa_handler_push", IR_INT, [])
    slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, slot, h)
    return slot


def e_setjmp_handler(m: IrMod, f: IrFn, slot: int) -> int:
    hv: int = e_load_slot(m, f, slot, IR_INT)
    return builder_def(m, f, IR_INT, rec_unary("setjmp", hv))


def store_tmp_slot(m: IrMod, f: IrFn, s: int, v: int, ty: str) -> None:
    # Heap temp slots retain new value, load old, store, and decrement old.
    if is_heap(m.imports, ty):
        retain_elem(m, f, v)
        old: int = e_load_slot(m, f, s, ty)
        e_store_slot(m, f, s, v)
        rc_dec(m, f, old)
        return
    e_store_slot(m, f, s, v)


def e_slot_addr(m: IrMod, f: IrFn, slot: int) -> int:
    # slot.addr yields the address of a str-iteration cursor slot (typed unknown).
    v: int = fn_alloc(f)
    r: Rec = rec_storage("slot.addr", slot, -1)
    r.dst = v
    rec_seal(r)
    r.typ = "unknown"
    r.line = m.cur_line
    f.blocks[f.cur].insts.append(r)
    return v


def e_load_global(m: IrMod, f: IrFn, gi: int, ty: str) -> int:
    return builder_def(m, f, ty, rec_storage("load.global", gi, -1))


# Loads from mutable owners are borrowed. A later operand or the callee
# can overwrite that owner before the current value is consumed. Ordinary
# local slots and fresh temporaries already own their values.
def pin_borrow(m: IrMod, f: IrFn, v: int) -> int:
    # Preserve the frozen unoptimized canonical serialization ABI.
    if not m.policy.owned_temporaries or v < 0 or fresh_has(f, v):
        return 0
    ty: str = fn_vty(f, v)
    if own_kind_of(m.imports, ty) == 0:
        return 0
    ins: list[Rec] = f.blocks[f.cur].insts
    i: int = len(ins) - 1
    while i >= 0:
        r: Rec = ins[i]
        if r.dst == v:
            if r.op == "load.slot" or r.op[0:6] == "const." or r.op == "func.addr":
                return 0
            break
        i -= 1
    print_pin(m, f, v, ty)
    return 1


# Attribute/index reads and operators can execute user code without an
# explicit call (property, __getitem__, comparison and truth protocols).
def may_reenter(n: Node) -> bool:
    if n.kind == "BIN" or n.kind == "CALL" or n.kind == "LABELED":
        return True
    for kid in n.kids:
        if may_reenter(kid):
            return True
    for group in n.groups:
        for child in group.kids:
            if may_reenter(child):
                return True
    return False


def eval_before_effect(m: IrMod, f: IrFn, env: Env, left: Node, right: Node) -> int:
    v: int = gen_expr(m, f, env, left)
    if may_reenter(right):
        pin_borrow(m, f, v)
    return v


def eval_before_args(m: IrMod, f: IrFn, env: Env, node: Node, args: list[Node], start: int) -> int:
    v: int = gen_expr(m, f, env, node)
    i: int = start
    while i < len(args):
        if may_reenter(args[i]):
            pin_borrow(m, f, v)
            break
        i += 1
    return v


def pin_argument(m: IrMod, f: IrFn, v: int, pins: list[int]) -> None:
    # Suspended arguments are spilled to frame slots, whose cleanup owns
    # the restored value. Never take their pre-suspend temporary again.
    if pin_borrow(m, f, v) == 1 and f.is_coro == 0 and is_heap(m.imports, fn_vty(f, v)) == 1:
        pins.append(v)


def release_arguments(m: IrMod, f: IrFn, pins: list[int]) -> None:
    # On exception the normal temporary unwind consumes these references.
    # On success release before evaluating the next enclosing expression.
    while pins:
        v: int = pins.pop()
        rc_temp_take(m, f, v)
        rc_dec(m, f, v)


def e_bin(m: IrMod, f: IrFn, op: str, a: int, b: int) -> int:
    return builder_def(m, f, IR_INT, rec_pair("bin." + op, a, b))


def e_un_neg(m: IrMod, f: IrFn, a: int, ty: str) -> int:
    return builder_def(m, f, ty, rec_unary("un.neg", a))


def e_un_bitnot(m: IrMod, f: IrFn, a: int, ty: str) -> int:
    return builder_def(m, f, ty, rec_unary("un.bitnot", a))


def e_un_not(m: IrMod, f: IrFn, a: int) -> int:
    return builder_def(m, f, IR_BOOL, rec_unary("un.not", a))


def e_cmp(m: IrMod, f: IrFn, kind: str, a: int, b: int) -> int:
    return builder_def(m, f, IR_BOOL, rec_pair("cmp." + kind, a, b))


def e_mov(m: IrMod, f: IrFn, a: int, ty: str) -> int:
    return builder_def(m, f, ty, rec_unary("mov", a))


def numeric_optional(m: IrMod, ty: str) -> bool:
    return m.policy.dynamic_values and (ty == "int | None" or boxed_optional(ty))


def box_optional(m: IrMod, f: IrFn, v: int, src: str, dst: str) -> int:
    # None and bool are immortal. A float box owns one reference, including
    # cache hits; keep it rooted until the consuming store or return.
    if src == IR_NONE:
        return e_call_rt(m, f, "pa_dyn_none", dst, [])
    inner: str = ty_opt_inner(dst)
    if src == "unknown" or numeric_optional(m, src):
        box: int = e_call_rt(m, f, "pa_dyn_box_optional", dst,
                             [v, e_const_int(m, f, 1 if inner == IR_BOOL else 0)])
    elif inner == IR_BOOL:
        return e_call_rt(m, f, "pa_dyn_bool", dst, [coerce(m, f, v, src, IR_BOOL)])
    else:
        box = e_call_rt(m, f, "pa_any_from_f64", dst, [coerce(m, f, v, src, IR_FLOAT)])
    if inner == IR_FLOAT:
        rc_temp_push(m, f, box)
    return box


def optional_read(m: IrMod, f: IrFn, env: Env, nm: str, v: int, ty: str) -> int:
    # Narrowing changes expression facts, never the physical slot layout.
    if m.policy.dynamic_values and boxed_optional(ty):
        vi: int = env.find(nm)
        if vi >= 0 and env.tys[vi] == ty_opt_inner(ty):
            return coerce(m, f, v, ty, env.tys[vi])
        if vi >= 0 and env.tys[vi] == IR_NONE:
            return e_const_none(m, f)
    return v


def cmp_as_bits(m: IrMod, f: IrFn, v: int, ty: str) -> int:
    # Identity compares raw bits: mov heap/unknown/float to int to avoid value comparison.
    if (ty != "" and ty != "unknown" and ty != IR_FLOAT and
            ty_opt_inner(ty) != IR_FLOAT and is_heap(m.imports, ty) == False):
        return v
    return e_mov(m, f, v, IR_INT)


def gen_identity_compare(m: IrMod, f: IrFn, env: Env, n: Node, op: str) -> int:
    # Evaluate both sides of 'is'/'is not' for side effects before folding or bit compare.
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    a0: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
    b0: int = gen_expr(m, f, env, n.kids[1])
    is_not: int = 0
    if op == "is not":
        is_not = 1
    if m.policy.dynamic_values and boxed_optional(lt):
        lt = "unknown"
    if m.policy.dynamic_values and boxed_optional(rt):
        rt = "unknown"
    if m.policy.dynamic_values and ((is_dyn_ty(lt) and rt == IR_NONE) or (is_dyn_ty(rt) and lt == IR_NONE)):
        val: int = a0 if is_dyn_ty(lt) else b0
        none: int = e_call_rt(m, f, "pa_any_is_none", IR_BOOL, [val])
        # A next(..., None) fallback is boxed. A raw zero from a typed
        # integer iterator is a successful yield, never that sentinel.
        item: Node = n.kids[0] if is_dyn_ty(lt) else n.kids[1]
        if iterator_has_boxed_none(m, env, item) == 1:
            nonzero: int = e_cmp(m, f, "ne", e_mov(m, f, val, IR_INT), e_const_int(m, f, 0))
            none = e_bin_ty(m, f, "and", IR_BOOL, none, nonzero)
        return e_cmp(m, f, "eq", none, e_const_bool(m, f, 1 - is_not))
    if m.policy.dynamic_values and ((is_dyn_ty(lt) and rt == IR_BOOL) or (is_dyn_ty(rt) and lt == IR_BOOL)):
        # Boxed JSONBOOL in unknown domain matches static bool under 'is'.
        val_b: int = a0 if is_dyn_ty(lt) else b0
        want_b: int = b0 if is_dyn_ty(lt) else a0
        same_b: int = e_call_rt(m, f, "pa_dyn_is_bool", IR_BOOL, [val_b, want_b])
        return e_cmp(m, f, "eq", same_b, e_const_bool(m, f, 1 - is_not))
    # Optional[int] uses pa_dyn_none() to distinguish None from integer 0;
    # canonical serialization retains the zero sentinel representation.
    if rt == IR_NONE and ty_opt_inner(lt) == IR_INT:
        if m.policy.dynamic_values:
            ni: int = e_call_rt(m, f, "pa_any_is_none", IR_BOOL, [a0])
            return e_cmp(m, f, "eq", ni, e_const_bool(m, f, 1 - is_not))
        a0 = cmp_as_bits(m, f, a0, lt)
        return e_cmp(m, f, "ne" if is_not else "eq", a0,
                     e_const_int(m, f, 0))
    if lt == IR_NONE and ty_opt_inner(rt) == IR_INT:
        if m.policy.dynamic_values:
            ni2: int = e_call_rt(m, f, "pa_any_is_none", IR_BOOL, [b0])
            return e_cmp(m, f, "eq", ni2, e_const_bool(m, f, 1 - is_not))
        b0 = cmp_as_bits(m, f, b0, rt)
        return e_cmp(m, f, "ne" if is_not else "eq", b0,
                     e_const_int(m, f, 0))
    fold: bool = False
    if rt == IR_NONE and is_num_ty(lt) == 1:
        fold = True
    if lt == IR_NONE and is_num_ty(rt) == 1:
        fold = True
    if fold:
        return e_const_bool(m, f, is_not)
    if (lt == IR_BOOL and rt == IR_INT) or (lt == IR_INT and rt == IR_BOOL):
        # bool and int share a machine word statically but have distinct object identity.
        return e_const_bool(m, f, is_not)
    if lt.startswith("type[") or rt.startswith("type["):
        # Class objects may be separate wrappers for the same class across modules;
        # identity compares the canonical class qualname instead of raw pointers.
        ceq: int = e_call_rt(m, f, "pa_class_eq_any", IR_BOOL, [a0, b0])
        return e_cmp(m, f, "eq", ceq, e_const_bool(m, f, 1 - is_not))
    a: int = cmp_as_bits(m, f, a0, lt)
    b: int = cmp_as_bits(m, f, b0, rt)
    if is_not == 1:
        return e_cmp(m, f, "ne", a, b)
    return e_cmp(m, f, "eq", a, b)


def e_branch(m: IrMod, f: IrFn, v: int, b1: int, b2: int) -> None:
    r: Rec = rec_unary("branch", v)
    r.operands.target = b1
    r.operands.target2 = b2
    builder_emit(m, f, r)


def e_jump(m: IrMod, f: IrFn, b: int) -> None:
    r: Rec = Rec()
    r.op = "jump"
    r.operands.target = b
    builder_emit(m, f, r)


def implicit_return(m: IrMod, f: IrFn) -> None:
    # A fall-through has no AST value to pass through the ordinary coercion.
    if numeric_optional(m, f.ret):
        e_return(m, f, e_call_rt(m, f, "pa_dyn_none", f.ret, []))
    elif is_dyn_ty(f.ret) or ty_union_domain(f.ret) == 1:
        e_return(m, f, e_call_rt(m, f, "pa_dyn_none", "unknown", []))
    else:
        e_return(m, f, -1)


def e_return(m: IrMod, f: IrFn, v: int) -> None:
    if v < 0:
        r: Rec = Rec()
        r.op = "return"
        builder_emit(m, f, r)
    else:
        builder_emit(m, f, rec_unary("return", v))


def e_call_rt_void(m: IrMod, f: IrFn, name: str, args: list[int]) -> None:
    runtime_check_call(name, len(args))
    r: Rec = rec_call("call.rt", name, args)
    r.dash = 1
    builder_emit(m, f, r)


def e_call_rt(m: IrMod, f: IrFn, name: str, ty: str, args: list[int]) -> int:
    runtime_check_call(name, len(args))
    return builder_def(m, f, ty, rec_call("call.rt", name, args))


def fn_vty(f: IrFn, v: int) -> str:
    # vreg static type may change domain after coercion (e.g. unknown -> float).
    if v >= 0 and v < len(f.vtypes):
        return f.vtypes[v]
    return ""


def e_call_direct(m: IrMod, f: IrFn, fidx: int, ty: str, args: list[int]) -> int:
    r: Rec = rec_call("call.direct", "", args)
    r.operands.function = fidx
    return builder_def(m, f, ty, r)


def e_call_ind(m: IrMod, f: IrFn, callee: int, ty: str, args: list[int]) -> int:
    r: Rec = rec_call("call", "", args)
    r.uses.insert(0, callee)
    return builder_def(m, f, ty, r)


def e_obj_new(m: IrMod, f: IrFn, ci: Cls) -> int:
    v: int = builder_def(m, f, ci.name, rec_reference("obj.new", ci.cid))
    rc_temp_push(m, f, v)
    return v


def e_vcall(m: IrMod, f: IrFn, slot: int, ty: str, args: list[int]) -> int:
    return builder_def(m, f, ty, rec_dispatch("vcall", args[0], slot, -1, args))


def e_vcall_static(m: IrMod, f: IrFn, slot: int, ty: str, recv: int,
                   args: list[int]) -> int:
    # Static dispatch uses the receiver for lookup, not as an ABI argument.
    return builder_def(m, f, ty, rec_dispatch("vcall.static", recv, slot, -1, args))


def e_super_vcall(m: IrMod, f: IrFn, cid: int, slot: int, ty: str,
                  args: list[int]) -> int:
    return builder_def(m, f, ty, rec_dispatch("super.vcall", args[0], slot, cid, args))

def e_field_get(m: IrMod, f: IrFn, base: int, off: int, ty: str) -> int:
    return builder_def(m, f, ty, rec_field("field.get", base, off, -1))


def e_field_set(m: IrMod, f: IrFn, base: int, off: int, v: int) -> None:
    builder_emit(m, f, rec_field("field.set", base, off, v))


def retain_elem(m: IrMod, f: IrFn, v: int) -> None:
    if fresh_take(f, v) == 1:
        rc_temp_take(m, f, v)
        f.rc_pushes -= 1
    else:
        rc_inc(m, f, v)


def store_field(m: IrMod, f: IrFn, fty: str, obj: int, off: int, v: int, vty: str) -> None:
    # store_field uses move_fresh + retain_for_store (scalars/None do not retain).
    if fty == "unknown":
        return store_field_unknown(m, f, obj, off, v, vty)
    if is_heap(m.imports, fty):
        if fresh_take(f, v) == 1:
            rc_temp_take(m, f, v)
            f.rc_pushes -= 1
        elif is_heap(m.imports, vty) == 1:
            rc_inc(m, f, v)
        elif vty in ("unknown", ""):
            rc_inc_unknown(m, f, v)
        old: int = e_field_get(m, f, obj, off, fty)
        e_field_set(m, f, obj, off, v)
        rc_dec(m, f, old)
        return
    e_field_set(m, f, obj, off, v)

def rc_inc(m: IrMod, f: IrFn, v: int) -> None:
    e_call_rt_void(m, f, "pa_rc_inc", [v])


def rc_dec(m: IrMod, f: IrFn, v: int) -> None:
    e_call_rt_void(m, f, "pa_rc_dec", [v])


# Exit cleanup defaults to pa_rc_dec_exit (pa_gc_shutdown sweeps remaining instances;
# classes with __del__ fall back). PYADAMAS_EXIT_DEC_ELIDE=0 emits pa_rc_dec for
# deterministic canonical output.
def rc_dec_exit(m: IrMod, f: IrFn, v: int) -> None:
    e_call_rt_void(m, f, "pa_rc_dec_exit", [v])


def store_global(m: IrMod, f: IrFn, gi: int, v: int) -> None:
    ty: str = m.globals_t[gi]
    if ty == "unknown":
        # Unknown global slots use conservative rc_inc_unknown and dec_unknown.
        rc_inc_unknown(m, f, v)
        oldu: int = e_load_global(m, f, gi, ty)
        e_store_global_raw(m, f, gi, v)
        rc_dec_unknown(m, f, oldu)
        return
    store_global_known(m, f, gi, v)


def store_global_src(m: IrMod, f: IrFn, gi: int, v: int, src_ty: str) -> None:
    # Unknown target slots dispatch retain by source type: heap rc_inc, unknown rc_inc_unknown, scalar noop.
    ty: str = m.globals_t[gi]
    if ty != "unknown":
        store_global_known(m, f, gi, v)
        return
    moved: bool = False
    if fresh_take(f, v) == 1:
        # move_fresh transfers temp-stack ownership to the global (take).
        rc_temp_take(m, f, v)
        f.rc_pushes -= 1
        moved = True
    if not moved:
        if src_ty in ("unknown", ""):
            rc_inc_unknown(m, f, v)
        elif is_heap(m.imports, src_ty) == 1:
            rc_inc(m, f, v)
    oldu: int = e_load_global(m, f, gi, ty)
    e_store_global_raw(m, f, gi, v)
    rc_dec_unknown(m, f, oldu)


def store_global_known(m: IrMod, f: IrFn, gi: int, v: int) -> None:
    ty: str = m.globals_t[gi]
    if is_heap(m.imports, ty):
        if fresh_take(f, v) == 1:
            rc_temp_take(m, f, v)
            f.rc_pushes -= 1
        else:
            rc_inc(m, f, v)
        old: int = e_load_global(m, f, gi, ty)
        e_store_global_raw(m, f, gi, v)
        rc_dec(m, f, old)
    else:
        e_store_global_raw(m, f, gi, v)


def release_globals(m: IrMod, f: IrFn) -> None:
    gi: int = 0
    while gi < len(m.globals_n):
        ty: str = m.globals_t[gi]
        # Skip exit release for cross-module extern globals and ctor extern globals.
        if extern_global_name(m.globals_n[gi]) == 1:
            gi += 1
            continue
        # Scalar profile omits proven-unused metadata initialization/release.
        nm_meta: str = m.globals_n[gi]
        if m.policy.scalar_profile and (nm_meta == "__name__" or nm_meta == "__file__" or
                nm_meta == "__package__" or nm_meta == "__spec__"):
            gi += 1
            continue
        # Unknown globals (including module-level except-as bindings) use registry release.
        if ty == "unknown":
            rc_dec_unknown(m, f, e_load_global(m, f, gi, ty))
            gi += 1
            continue
        if is_heap(m.imports, ty):
            if m.options.exit_elide:
                rc_dec_exit(m, f, e_load_global(m, f, gi, ty))
            else:
                rc_dec(m, f, e_load_global(m, f, gi, ty))
        gi += 1


def fresh_add(f: IrFn, v: int) -> None:
    f.fresh.append(v)


def fresh_take(f: IrFn, v: int) -> int:
    i: int = 0
    while i < len(f.fresh):
        if f.fresh[i] == v:
            f.fresh.pop(i)
            return 1
        i += 1
    return 0


def rc_temp_push(m: IrMod, f: IrFn, v: int) -> None:
    f.rc_pushes += 1
    e_call_rt_void(m, f, "pa_rc_temp", [v])
    fresh_add(f, v)


def rc_temp_push_borrowed(m: IrMod, f: IrFn, v: int) -> None:
    # call.rt heap returns are pushed as borrowed temps (store uses rc_inc, not take).
    f.rc_pushes += 1
    e_call_rt_void(m, f, "pa_rc_temp", [v])


def rc_temp_take(m: IrMod, f: IrFn, v: int) -> None:
    e_call_rt_void(m, f, "pa_rc_temp_take", [v])


def rc_temp_push_unknown(m: IrMod, f: IrFn, v: int) -> None:
    # push_temp_unknown uses conservative RcTempUnknown and is never marked fresh.
    f.rc_pushes += 1
    e_call_rt_void(m, f, "pa_rc_temp_unknown", [v])


def rc_inc_unknown(m: IrMod, f: IrFn, v: int) -> None:
    e_call_rt_void(m, f, "pa_rc_inc_unknown", [v])


def rc_dec_unknown(m: IrMod, f: IrFn, v: int) -> None:
    e_call_rt_void(m, f, "pa_rc_dec_unknown", [v])


def rc_cleanup(m: IrMod, f: IrFn, mark: int) -> None:
    e_call_rt_void(m, f, "pa_rc_cleanup", [mark])


def e_bin_ty(m: IrMod, f: IrFn, op: str, ty: str, a: int, b: int) -> int:
    return builder_def(m, f, ty, rec_pair("bin." + op, a, b))


def e_index_get(m: IrMod, f: IrFn, base: int, idx: int, ty: str) -> int:
    if fn_vty(f, base) == "bytes" and ty == IR_INT:
        return e_call_rt(m, f, "pa_bytes_at", IR_INT, [base, idx])
    # list[unknown] may back a raw double list[float]; pa_any_index boxes on read
    # and pushes an owned reference onto the unknown temp stack.
    bt: str = fn_vty(f, base)
    if (m.policy.owned_temporaries and ty == "unknown" and ty_is_list_ty(bt) == 1 and
            m.semantic.types.list_element(bt) == "unknown"):
        dv: int = e_call_rt(m, f, "pa_any_index", "unknown", [base, idx])
        rc_temp_push_unknown(m, f, dv)
        return dv
    return builder_def(m, f, ty, rec_index("index.get", base, idx, -1))


def e_index_get_unchecked(m: IrMod, f: IrFn, base: int, idx: int, ty: str) -> int:
    return builder_def(m, f, ty, rec_index("index.get.unchecked", base, idx, -1))


def e_tuple_new(m: IrMod, f: IrFn, args: list[int], ty: str) -> int:
    return builder_def(m, f, ty, rec_call_sequence("tuple.new", args))


def e_index_set(m: IrMod, f: IrFn, base: int, idx: int, v: int) -> None:
    builder_emit(m, f, rec_index("index.set", base, idx, v))


def e_list_new(m: IrMod, f: IrFn, args: list[int], ty: str) -> int:
    return builder_def(m, f, ty, rec_call_sequence("list.new", args))


def e_len(m: IrMod, f: IrFn, a: int) -> int:
    return builder_def(m, f, IR_INT, rec_unary("len", a))



def e_store_global_raw(m: IrMod, f: IrFn, gi: int, v: int) -> None:
    builder_emit(m, f, rec_storage("store.global", gi, v))



class Env:
    def __init__(self) -> None:
        self.names: list[str] = []
        self.tys: list[str] = []
        self.idx: dict[str, int] = {}
        self.prefix: dict[str, int] = {}
        # Explicitly annotated names keep declared types across for-target rebinding.
        self.ann: list[str] = []
        self.class_receiver: str = ""  # First parameter of a bare @classmethod only.
        self.receiver_type: str = ""
        self.declared_globals: list[str] = []  # Destination determined after match succeeds.

    def find(self, name: str) -> int:
        # -1 is a removal tombstone; -2 means consult the shared prefix.
        local: int = self.idx.get(name, -2)
        if local != -2:
            return local
        return self.prefix.get(name, -1)

    def drop_at(self, i: int) -> None:
        # Keep the lookup index complete, including after except-as cleanup.
        self.idx[self.names[i]] = -1
        self.names.pop(i)
        self.tys.pop(i)
        while i < len(self.names):
            self.idx[self.names[i]] = i
            i += 1

    def get(self, name: str) -> str:
        i: int = self.find(name)
        if i < 0:
            unsup("unknown name " + name)
        return self.tys[i]

    def set(self, name: str, ty: str) -> None:
        i: int = self.find(name)
        if i < 0:
            self.idx[name] = len(self.names)
            self.names.append(name)
            self.tys.append(ty)
            return
        self.tys[i] = ty


def strip_sp_l(s: str) -> str:
    return type_trim(s)


def ty_split_top(inner: str) -> list[str]:
    return type_split_args(inner)


def container_shape(t: str, bare: str, prefix: str, allow_empty: bool) -> bool:
    # list[] and dict[] are invalid element types; set[] is the empty-set placeholder.
    if t == bare:
        return True
    if not t.startswith(prefix) or not t.endswith("]"):
        return False
    return allow_empty or len(t) > len(prefix) + 1


def ty_is_list_ty(t: str) -> int:
    return 1 if container_shape(t, "list", "list[", False) else 0


def ty_is_tuple_ty(t: str) -> int:
    return tuple_shape(t)


def ty_is_dict_ty(t: str) -> bool:
    return container_shape(t, "dict", "dict[", False)


def dict_inner_ty(t: str) -> str:
    if t == "dict":
        return ""
    return t[5:len(t) - 1]


# Binding is independent of the slot payload (zero, False and None are values).
# Mark only source reads; retains, overwrites and exit cleanup use e_load_slot.
def local_read(m: IrMod, f: IrFn, s: int, ty: str) -> int:
    v: int = e_load_slot(m, f, s, ty)
    if not fn_term(f):
        rs: list[Rec] = f.blocks[f.cur].insts
        r: Rec = rs[len(rs) - 1]
        r.local_read = s
        r.local_zc = f.zc_depth
    return v


def local_clear(m: IrMod, f: IrFn, s: int, zero: int) -> None:
    e_store_slot(m, f, s, zero)
    if not fn_term(f):
        rs: list[Rec] = f.blocks[f.cur].insts
        rs[len(rs) - 1].local_clear = 1


# Resume dispatch itself does not carry a fresh activation. Propagate facts
# from the suspended frame to its continuation, injected exception handlers,
# delegate and state-specific close cleanup. These are analysis-only edges.
def local_suspend_edges(f: IrFn, last: Rec, close_states: list[int],
                        close_blocks: list[int]) -> list[int]:
    state: int = last.operands.state
    i: int = 0
    while i < len(f.gen_states):
        if f.gen_states[i] == state:
            out: list[int] = [f.gen_cont[i]]
            for land in gen_snap_hl(f, i):
                if land >= 0:
                    out.append(land)
            delegate: int = delegate_at(f, i).resume_block
            if delegate >= 0:
                out.append(delegate)
            j: int = 0
            while j < len(close_states):
                if close_states[j] == state:
                    out.append(close_blocks[j])
                j += 1
            return out
        i += 1
    unsup("missing continuation for suspended local analysis")
    return []


# Forward may-unbound analysis. A successful store kills the fact; del generates
# it. Union at joins, including loop backedges. Handlers inherit the state
# at try entry, not assignments that might be bypassed. Any deleted slot may
# additionally be absent at a landing pad (including legacy setjmp exits).
def local_checks(f: IrFn, entry: list[int], flags: list[int], start: int,
                 close_states: list[int], close_blocks: list[int]) -> int:
    incoming: list[list[int]] = []
    edges: list[list[int]] = []
    deleted: list[int] = borrow_zero_list(len(entry))
    landings: list[int] = []
    for b in f.blocks:
        state: list[int] = borrow_zero_list(len(entry))
        succ: list[int] = []
        if len(b.insts) > 0:
            last: Rec = b.insts[len(b.insts) - 1]
            if last.op == "branch" or last.op == "jump":
                succ = borrow_bb_targets(last)
            elif last.op == "gen.yield" or last.op == "gen.await":
                succ = local_suspend_edges(f, last, close_states, close_blocks)
            if b.local_land >= 0:
                succ.append(b.local_land)
                landings.append(b.local_land)
            if last.op == "branch" and len(b.insts) >= 2 and b.insts[len(b.insts) - 2].op == "setjmp":
                landings.append(succ[0])
        incoming.append(state)
        edges.append(succ)
        for r in b.insts:
            if r.op == "store.slot":
                r.local_store = lower_store_slot_idx(r)
                if r.local_clear == 1:
                    deleted[r.local_store] = 1
    incoming[start] = entry[:]
    for land in landings:
        incoming[land] = deleted[:]
    changed: bool = True
    count: int = 0
    while changed:
        changed = False
        bi: int = 0
        while bi < len(f.blocks):
            live: list[int] = incoming[bi][:]
            for rec in f.blocks[bi].insts:
                s: int = rec.local_read
                if s >= 0 and live[s] == 1:
                    if rec.local_guard == 0:
                        rec.local_guard = 1
                        flags[s] = 1
                        count += 1
                if rec.local_store >= 0:
                    live[rec.local_store] = rec.local_clear
            for target in edges[bi]:
                dest: list[int] = incoming[target]
                j: int = 0
                while j < len(live):
                    if live[j] == 1 and dest[j] == 0:
                        dest[j] = 1
                        changed = True
                    j += 1
            bi += 1
    return count


def guard_locals(m: IrMod, f: IrFn) -> None:
    guard_frame_locals(m, f, 0, [], [])


def guard_frame_locals(m: IrMod, f: IrFn, start: int, close_states: list[int],
                       close_blocks: list[int]) -> None:
    if len(f.blocks) == 0:
        return
    entry: list[int] = borrow_zero_list(len(f.slot_ty))
    for b in f.blocks:
        for r in b.insts:
            if r.local_read >= 0:
                entry[r.local_read] = 1
    for p in f.params:
        entry[p] = 0
    flags: list[int] = borrow_zero_list(len(entry))
    if local_checks(f, entry, flags, start, close_states, close_blocks) == 0:
        return
    # Keep split blocks adjacent, inside their original eh.begin/eh.end range.
    # Branch targets refer to the first piece; pending releases to the last.
    first: list[int] = []
    tail: list[int] = []
    pos: int = 0
    for block in f.blocks:
        first.append(pos)
        for inst in block.insts:
            pos += 2 * inst.local_guard
        tail.append(pos)
        pos += 1
    i: int = 0
    while i < len(m.releases.functions):
        if m.releases.functions[i] == f.idx and m.releases.blocks[i] < len(tail):
            m.releases.blocks[i] = tail[m.releases.blocks[i]]
        i += 1
    # Resolve every flag before rewriting g.entry: its stores must never
    # interpret a pending 0/1 marker as the index of a parameter slot.
    i = 0
    while i < len(flags):
        if flags[i] == 1:
            flags[i] = fn_slot_new(f, IR_BOOL)
        else:
            flags[i] = -1
        i += 1
    old: list[BBlk] = f.blocks
    saved: int = f.cur
    line: int = m.cur_line
    f.blocks = []
    for src in old:
        fn_switch(f, fn_new_block(f, src.name))
        # g.entry runs on every resume. Initialize only at g.start, so the
        # ordinary scalar frame slots retain their bits across suspensions.
        if f.cur == first[start]:
            i = 0
            while i < len(flags):
                if flags[i] >= 0:
                    e_store_slot(m, f, flags[i], e_const_bool(m, f, 1 - entry[i]))
                i += 1
        for rec in src.insts:
            m.cur_line = rec.line
            if rec.local_guard == 1:
                s: int = rec.local_read
                ok: int = e_load_slot(m, f, flags[s], IR_BOOL)
                fail: int = fn_new_block(f, "local.unbound")
                cont: int = fn_new_block(f, "local.bound")
                e_branch(m, f, ok, cont, fail)
                fn_switch(f, fail)
                f.zc_depth = rec.local_zc
                msg: str = "cannot access local variable '" + f.slot_names[s] + "' where it is not associated with a value"
                mod_raise_type_msg(m, f, "UnboundLocalError", msg)
                f.zc_depth = 0
                fn_switch(f, cont)
            if rec.op == "branch" or rec.op == "jump":
                ir_remap_bb(rec, first)
            f.blocks[f.cur].insts.append(rec)
            slot: int = rec.local_store
            if slot >= 0 and flags[slot] >= 0:
                e_store_slot(m, f, flags[slot], e_const_bool(m, f, 1 - rec.local_clear))
    f.cur = tail[saved]
    m.cur_line = line
