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

def ptr_elem_load(m: IrMod, f: IrFn, base: int, idx: int, elem: str) -> int:
    if elem in ("f32", "float32"):
        return builder_def(m, f, IR_FLOAT, rec_index("ptr.load4f", base, idx, -1))
    return builder_def(m, f, elem, rec_index("ptr.load", base, idx, -1))

def ptr_elem_store(m: IrMod, f: IrFn, base: int, idx: int, v: int, elem: str) -> None:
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
