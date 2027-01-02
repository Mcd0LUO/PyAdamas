# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

# Expression lowering (returns a vreg).
# scalar/ptr: C pointer type text and dereference (same as PtrLoad/PtrStore).
def ty_ptr_inner(ty: str) -> str:
    # `ptr[T]` / `ptr[T] | None` / bare `ptr` -> T; "" for non-pointers.
    t: str = ty
    oi: str = ty_opt_inner(t)
    if oi != "":
        t = oi
    if t == "ptr":
        return IR_INT
    if len(t) > 5 and t[0:4] == "ptr[" and t[len(t) - 1:len(t)] == "]":
        return t[4:len(t) - 1]
    return ""

def ty_ptr_ty(elem: str) -> str:
    return "ptr[" + elem + "]"

def ty_ptr_opt_ty(elem: str) -> str:
    return ty_ptr_ty(elem) + " | None"

def ptr_none_guard(m: IrMod, f: IrFn, base: int) -> int:
    # guard_not_none: null check before Optional pointer deref; NULL raises AttributeError.
    ok: int = fn_new_block(f, "nn.ok")
    bad: int = fn_new_block(f, "nn.bad")
    e_branch(m, f, base, ok, bad)
    fn_switch(f, bad)
    cls: int = e_const_str(m, f, intern_str(m, "AttributeError"))
    msg: int = e_const_str(m, f, intern_str(m, "NoneType object has no pointer to dereference"))
    e_call_rt_void(m, f, "pa_raise", [cls, msg])
    end_unreachable(f)
    fn_switch(f, ok)
    return base

def ptr_elem_norm(nm: str) -> str:
    if nm in ("int8", "i8", "char"):
        return "i8"
    if nm in ("uint8", "u8", "uchar"):
        return "u8"
    if nm in ("int16", "i16", "short"):
        return "i16"
    if nm in ("uint16", "u16", "ushort"):
        return "u16"
    if nm in ("int32", "i32"):
        return "i32"
    if nm in ("uint32", "u32"):
        return "u32"
    if nm in ("float32", "f32"):
        return "f32"
    if nm in ("int64", "i64", "int"):
        return IR_INT
    if nm in ("float64", "f64", "double", "float"):
        return IR_FLOAT
    if nm in ("uint64", "u64"):
        return "u64"
    if nm == "bool":
        return IR_BOOL
    if nm == "ptr":
        return "ptr"
    return ""

def ptr_idx_ty(ty: str) -> bool:
    return ty in (IR_INT, "u64", "i32", "u32", "i16", "u16", "i8", "u8", IR_BOOL)

def ptr_arith_ty(op: str, lt: str, rt: str) -> str:
    if op == "+" or op == "-":
        if ty_ptr_inner(lt) != "" and ptr_idx_ty(rt):
            return ty_opt_strip(lt)
    if op == "+" and ptr_idx_ty(lt) and ty_ptr_inner(rt) != "":
        return ty_opt_strip(rt)
    if op == "-" and ty_ptr_inner(lt) != "" and ty_ptr_inner(rt) != "":
        return IR_INT
    return ""

def ptr_elem_size(m: IrMod, elem: str) -> int:
    ss: int = struct_size(m.semantic.c_imports, elem)
    if ss >= 0:
        return ss
    norm: str = ptr_elem_norm(elem)
    if norm != "":
        return ty_elem_size(norm)
    return ty_elem_size(elem)

def ptr_addr_container_off(ty: str) -> int:
    if ty == "list[int]" or ty == "list[float]":
        return 16
    if ty in ("buffer[int]", "buffer[i32]", "buffer[float]", "buffer[f32]"):
        return 8
    if ty == "bytes" or ty == IR_STR:
        return 24
    return -1

def ptr_addr_container_ty(ty: str) -> str:
    if ty == "list[int]" or ty == "buffer[int]":
        return "ptr[int]"
    if ty == "buffer[i32]":
        return "ptr[i32]"
    if ty == "list[float]" or ty == "buffer[float]":
        return "ptr[float]"
    if ty == "buffer[f32]":
        return "ptr[f32]"
    if ty == "bytes" or ty == IR_STR:
        return "ptr[u8]"
    return ""

def ptr_arith_gen(m: IrMod, f: IrFn, env: Env, n: Node, op: str, lt: str, rt: str) -> int:
    rty: str = ptr_arith_ty(op, lt, rt)
    if rty == "":
        return -1
    a: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
    b: int = gen_expr(m, f, env, n.kids[1])
    if op == "-" and ty_ptr_inner(lt) != "" and ty_ptr_inner(rt) != "":
        sl: int = ptr_elem_size(m, ty_ptr_inner(lt))
        sr: int = ptr_elem_size(m, ty_ptr_inner(rt))
        if sl != sr:
            unsup("pointer subtraction element size mismatch")
        if ty_opt_inner(lt) != "":
            a = ptr_none_guard(m, f, a)
        if ty_opt_inner(rt) != "":
            b = ptr_none_guard(m, f, b)
        diff: int = e_bin_ty(m, f, "sub", IR_INT, a, b)
        if sl <= 1:
            return diff
        return e_bin_ty(m, f, "floordiv", IR_INT, diff, e_const_int(m, f, sl))
    pv: int = a
    iv: int = b
    pty: str = lt
    ity: str = rt
    if op == "+" and ty_ptr_inner(lt) == "" and ty_ptr_inner(rt) != "":
        pv = b
        iv = a
        pty = rt
        ity = lt
    if ty_opt_inner(pty) != "":
        pv = ptr_none_guard(m, f, pv)
    iv = coerce(m, f, iv, ity, IR_INT)
    scale: int = ptr_elem_size(m, ty_ptr_inner(pty))
    off: int = iv
    if scale != 1:
        off = e_bin_ty(m, f, "mul", IR_INT, iv, e_const_int(m, f, scale))
    bop: str = "add" if op == "+" else "sub"
    res: int = e_bin_ty(m, f, bop, IR_INT, pv, off)
    return e_mov(m, f, res, rty)

def ptr_cast_src_ok(st: str) -> bool:
    if st == IR_NONE or ty_ptr_inner(st) != "" or ptr_idx_ty(st):
        return True
    oi: str = ty_opt_inner(st)
    if oi != "" and (oi == IR_INT or ty_ptr_inner(oi) != ""):
        return True
    return False

def ptr_unwrap_none(m: IrMod, f: IrFn, v: int, st: str) -> int:
    if st == IR_NONE:
        return e_const_int(m, f, 0) if m.policy.dynamic_values else v
    if m.policy.dynamic_values:
        oi: str = ty_opt_inner(st)
        if oi == IR_INT or oi == "ptr" or oi.startswith("ptr["):
            return e_call_rt(m, f, "pa_dyn_to_optional", IR_INT, [v])
    return v

def ptr_scalar_addr_ty(ty: str) -> bool:
    return ty in (IR_INT, IR_FLOAT, IR_BOOL, "u64", "i32", "u32", "i16", "u16", "i8", "u8")

def ptr_augassign_gen(m: IrMod, f: IrFn, env: Env, tg: Node, val: Node,
                      tty: str, vty: str, op: str) -> bool:
    if ty_ptr_inner(tty) == "":
        return False
    if op != "+=" and op != "-=":
        unsup("augassign on ptr: " + op)
    if not ptr_idx_ty(vty):
        unsup("pointer augassign rhs " + vty)
    cur: int = aug_read(m, f, env, tg)
    iv: int = gen_expr(m, f, env, val)
    if ty_opt_inner(tty) != "":
        cur = ptr_none_guard(m, f, cur)
    iv = coerce(m, f, iv, vty, IR_INT)
    scale: int = ptr_elem_size(m, ty_ptr_inner(tty))
    off: int = iv
    if scale != 1:
        off = e_bin_ty(m, f, "mul", IR_INT, iv, e_const_int(m, f, scale))
    bop: str = "add" if op == "+=" else "sub"
    res: int = e_bin_ty(m, f, bop, IR_INT, cur, off)
    pv: int = e_mov(m, f, res, ty_opt_strip(tty))
    gen_assign_to(m, f, env, tg, pv, tty)
    return True

def struct_scalar_kind(nm: str) -> str:
    norm: str = ptr_elem_norm(nm)
    if norm == IR_INT:
        return "i"
    if norm == "u64":
        return "W"
    if norm == IR_FLOAT:
        return "f"
    if norm == "f32":
        return "F"
    if norm == "i32":
        return "d"
    if norm == "u32":
        return "u"
    if norm == "i16":
        return "h"
    if norm == "u16":
        return "H"
    if norm == "i8":
        return "x"
    if norm == "u8":
        return "X"
    if norm == IR_BOOL:
        return "B"
    if norm == "ptr":
        return "b"
    return ""

def struct_field_meta(table: CDeclarations, n: Node, known: list[str]) -> list[str]:
    if is_name_expr(n):
        nm: str = head_args(n.head)
        sk: str = struct_scalar_kind(nm)
        if sk != "":
            norm: str = ptr_elem_norm(nm)
            ft: str = IR_FLOAT if norm == "f32" else norm
            return [ft, sk]
        if struct_find(table, nm) >= 0:
            return [nm, "T" + nm]
        return ["", ""]
    if n.kind == "BIN" and n.head == "Subscript" and len(n.kids) == 2:
        if is_name_expr(n.kids[0]) and head_args(n.kids[0].head) == "ptr":
            arg: Node = n.kids[1]
            if is_name_expr(arg):
                anm: str = head_args(arg.head)
                pn: str = ptr_elem_norm(anm)
                if pn != "":
                    return ["ptr[" + pn + "]", "b"]
                if struct_find(table, anm) >= 0 or (anm in known):
                    return ["ptr[" + anm + "]", "b"]
    return ["", ""]

def struct_collect_names(stmts: list[Node], out: list[str]) -> None:
    for st in stmts:
        if st.kind == "STRUCTDEF":
            nm: str = head_args(st.head)
            if nm in out:
                unsup("duplicate struct definition " + nm)
            out.append(nm)
        elif st.kind == "FUNCDEF" or st.kind == "ASYNCFUNCDEF" or st.kind == "CLASSDEF":
            continue
        else:
            for grp_n in st.groups:
                struct_collect_names(grp_n.kids, out)
            struct_collect_names(st.kids, out)
            struct_collect_names(st.elsebody, out)

def struct_copy_bytes(m: IrMod, f: IrFn, dst: int, src: int, nbytes: int) -> None:
    # Snapshot all chunks before storing so overlapping copies and unions stay exact.
    qoffs: list[int] = []
    qvals: list[int] = []
    boffs: list[int] = []
    bvals: list[int] = []
    off: int = 0
    while off + 8 <= nbytes:
        iv: int = e_const_int(m, f, off // 8)
        qoffs.append(iv)
        qvals.append(ptr_elem_load(m, f, src, iv, IR_INT))
        off += 8
    while off < nbytes:
        iv1: int = e_const_int(m, f, off)
        boffs.append(iv1)
        bvals.append(ptr_elem_load(m, f, src, iv1, "u8"))
        off += 1
    i: int = 0
    while i < len(qoffs):
        ptr_elem_store(m, f, dst, qoffs[i], qvals[i], IR_INT)
        i += 1
    i = 0
    while i < len(boffs):
        ptr_elem_store(m, f, dst, boffs[i], bvals[i], "u8")
        i += 1

def struct_copy_into(m: IrMod, f: IrFn, dst: int, src: int, layout: CLayout) -> None:
    struct_copy_bytes(m, f, dst, src, layout.size)

def ptr_elem_load(m: IrMod, f: IrFn, base: int, idx: int, elem: str) -> int:
    if elem in ("f32", "float32"):
        return builder_def(m, f, IR_FLOAT, rec_index("ptr.load4f", base, idx, -1))
    norm: str = ptr_elem_norm(elem)
    if norm != "":
        elem = norm
    return builder_def(m, f, elem, rec_index("ptr.load", base, idx, -1))

def ptr_elem_store(m: IrMod, f: IrFn, base: int, idx: int, v: int, elem: str) -> None:
    norm: str = ptr_elem_norm(elem)
    if norm != "":
        elem = norm
    sz: int = ty_elem_size(elem)
    op: str = "ptr.store"
    if elem in ("f32", "float32"):
        op = "ptr.store4f"
    elif sz == 1:
        op = "ptr.store1"
    elif sz == 2:
        op = "ptr.store2"
    elif sz == 4:
        op = "ptr.store4"
    builder_emit(m, f, rec_index(op, base, idx, v))

def round_signed_input(n: Node, ty: str) -> bool:
    if ty == IR_INT or ty == IR_BOOL:
        return True
    if ty == "u64" and n.head == "UnaryOp(-)" and is_u64_const_leaf(n.kids[0]):
        if big_norm_dec(const_inner(n.kids[0].head)) == "9223372036854775808":
            return True
    return False


class NumericCallPlan:
    # The runtime operation may need a wider representation than the result.
    def __init__(self, args: list[Node], types: list[str], action: str, result: str) -> None:
        self.args: list[Node] = args
        self.types: list[str] = types
        self.action: str = action
        self.result: str = result
        self.unary: UnaryTarget = NO_UNARY_TARGET


def numeric_call_plan(m: IrMod, env: Env, n: Node, name: str) -> NumericCallPlan:
    args: list[Node] = maybe_grp(n, "args:")
    if name == "pow":
        if len(args) != 2 and len(args) != 3:
            unsup("pow argument count")
        types: list[str] = []
        for arg in args:
            types.append(expr_type(m, env, arg))
        if "big" in types:
            return NumericCallPlan(args, types, "big", "big")
        if len(args) == 3:
            return NumericCallPlan(args, types, "widen_after_eval", IR_INT)
        return NumericCallPlan(args, types, "scalar", IR_FLOAT if IR_FLOAT in types else IR_INT)
    if name == "round":
        if len(args) == 0 or len(args) > 2:
            unsup("round argument count")
        # Query ndigits only after emitting the first argument.
        ty: str = expr_type(m, env, args[0])
        if ty == "big":
            return NumericCallPlan(args, [ty], "big", "big")
        if round_signed_input(args[0], ty):
            return NumericCallPlan(args, [ty], "signed", IR_INT)
        if ty == IR_FLOAT:
            return NumericCallPlan(args, [ty], "float", IR_INT if len(args) == 1 else IR_FLOAT)
        return NumericCallPlan(args, [ty], "reject", "")
    if len(args) != 1:
        unsup("abs argument count")
    return abs_call_plan(m.imports, args, expr_type(m, env, args[0]), False)


def abs_call_plan(imports: PyImportContext, args: list[Node], operand: str,
                  operator_form: bool) -> NumericCallPlan:
    # operator.abs retains its own query fallback and narrower integer contract.
    fallback: str = operand if operator_form else IR_INT
    if operand == "complex":
        return NumericCallPlan(args, [operand], "complex", IR_FLOAT)
    method: UnaryTarget = unary_target(imports, "__abs__", operand)
    if method.result != "" or method.error != "":
        plan: NumericCallPlan = NumericCallPlan(args, [operand], "method", method.result)
        plan.unary = method
        if plan.result == "":
            plan.result = fallback
        return plan
    if operand == IR_FLOAT or operand == "big":
        return NumericCallPlan(args, [operand], operand, operand)
    if operand == IR_INT or operand == IR_BOOL or (not operator_form and operand != "u64" and is_fixed_wide_ty(operand)):
        return NumericCallPlan(args, [operand], "signed", fallback)
    # Preserve the early query result; the emitter diagnoses after evaluation.
    return NumericCallPlan(args, [operand], "reject", fallback)


def emit_abs_plan(m: IrMod, f: IrFn, env: Env, absolute: NumericCallPlan, label: str) -> int:
    operand: Node = absolute.args[0]
    if absolute.action == "method":
        return emit_unary_target(m, f, env, operand, absolute.unary)
    av5: int = gen_expr(m, f, env, operand)
    if absolute.action == "complex":
        return e_call_rt(m, f, "pa_complex_abs", IR_FLOAT, [av5])
    if absolute.action == "big":
        r5b: int = e_call_rt(m, f, "pa_big_abs", "big", [av5])
        rc_temp_push(m, f, r5b)
        return r5b
    if absolute.action == IR_FLOAT:
        return e_call_rt(m, f, "pa_math_fabs", IR_FLOAT, [av5])
    if absolute.action == "reject":
        unsup(label + " on " + absolute.types[0])
    return e_call_rt(m, f, "pa_abs_i64", IR_INT, [av5])


def is_u64_const_leaf(n: Node) -> bool:
    # typecheck rewrites big u64 literals in big contexts to CK::Big
    # (unsigned decimal value; the bit pattern as i64 would be negative).
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return False
    inner: str = const_inner(n.head)
    if len(inner) > 3 and inner.endswith("u64"):
        return True
    return False
def gen_big_ann_value(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # AnnAssign big annotation uses syntax-level desugaring (fold_big_ann):
    #   * int literal -> Constant(big <positive decimal>);
    #   * negative literal -> UnaryOp(- Constant(big <abs>)) (then pa_big_neg);
    #   * unary plus literal -> Constant(big <positive decimal>).
    if is_int_const_leaf(n):
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if is_u64_const_leaf(n):
        # Big u64 literal under a big annotation is rewritten to CK::Big as an unsigned value.
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if n.kind == 'BIN' and n.head[0:8] == 'UnaryOp(' and len(n.kids) == 1 and is_int_const_leaf(n.kids[0]):
        op: str = head_args(n.head)
        lit: str = const_inner(n.kids[0].head)
        if op == '-':
            vb: int = e_const_big(m, f, big_norm_dec(lit))
            rb: int = e_call_rt(m, f, 'pa_big_neg', 'big', [vb])
            rc_temp_push(m, f, rb)
            return rb
        if op == '+':
            return e_const_big(m, f, big_norm_dec(lit))
    return gen_expr(m, f, env, n)
def gen_big_value(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Direct value of a typed literal targeting Big:
    #   * plain int literal -> const.big #decimal (ct->Big branch of lower_constant);
    #   * unary +/- int literal: only the unary node is typed, the operand stays int
    #     -> const.int then widen via pa_big_from_i64, negate via pa_big_neg;
    #   * other expressions -> normal gen_expr (caller coerces as needed).
    if is_int_const_leaf(n):
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if is_u64_const_leaf(n):
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if n.kind == 'BIN' and n.head[0:8] == 'UnaryOp(':
        op: str = head_args(n.head)
        if (op in ('-', '+')) and len(n.kids) == 1 and is_int_const_leaf(n.kids[0]):
            v: int = e_const_int(m, f, int(const_inner(n.kids[0].head)))
            bv: int = big_from_i64(m, f, v)
            if op == '-':
                r: int = e_call_rt(m, f, 'pa_big_neg', 'big', [bv])
                rc_temp_push(m, f, r)
                return r
            return bv
    return gen_expr(m, f, env, n)
