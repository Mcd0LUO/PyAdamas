# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# while append fill idiom (lower_append_fill_idiom).
#
# Shape (loop body has exactly two statements, in either order):
#
#     while i < N:                 # i static int loop var (global or local), N pure expr without i
#         xs.append(v)             # xs static list[T], v pure expr without i
#         i = i + 1                # or i += 1 / i = 1 + i
#
# Condition i < N + per-iteration i += 1 means exactly n = N - i0 iterations, so
# the whole loop becomes one pa_list_fill (capacity at once, batch write, len
# published once). Emitted shape: condition evaluated in the current block then
# branch fast/slow; fast has list.fill + i=N + jump end; slow is the generic loop
# lowering (subtraction overflow/negative step edges); end joins.
#
# Guards (all before any IR emission; failure leaves no trace and falls back):
#   1) body is exactly one append + one i increment, i is not a cell/env/comp slot,
#      and not inside a try/with/finally cleanup stack (cleanups empty);
#   2) appended value and bound N are pure expressions (constant/name/unary/binary/
#      compare/bool combinations) not referencing i (same result each round);
#   3) static types of i and N are int (trip count / comparison semantics);
#   4) element type int/bool/None/fixed-width/float, or provably heap with a
#      non-allocating fill value (constant/name; per-round append writes the same
#      object, so batch fill is identity-equivalent).
# Byte contract: block creation order fast->slow->end->cond->body, vreg order
# (i0, N, N-i0, 0, cmp, list, value, heap tag), line numbers (cond/append lines).
def lower_fill_is_one(e: Node) -> bool:
    # Increment step is exactly the int constant 1 (is_one of fill_inc_name).
    if e.kind != "LEAF" or e.head[0:9] != "Constant(":
        return False
    if node_has_label(e, "float") or node_has_label(e, "complex"):
        return False
    inner: str = const_inner(e.head)
    if inner in ("True", "False", "None"):
        return False
    if inner.find(".") >= 0 or inner.find("e") >= 0 or inner.startswith("big "):
        return False
    return inner == "1"


def lower_fill_inc_name(s: Node) -> str:
    # Increment statement in the loop body: i = i + 1 / i = 1 + i / i += 1; "" if no match.
    if s.kind != "LABELED":
        return ""
    if s.head == "Assign":
        tgs: list[Node] = grp(s, "target:")
        if len(tgs) != 1 or not is_name_expr(tgs[0]):
            return ""
        vals: list[Node] = grp(s, "value:")
        if len(vals) != 1 or vals[0].kind != "BIN" or vals[0].head[0:6] != "BinOp(":
            return ""
        if head_args(vals[0].head) != "+" or len(vals[0].kids) != 2:
            return ""
        nm: str = head_args(tgs[0].head)
        l: Node = vals[0].kids[0]
        r: Node = vals[0].kids[1]
        if is_name_expr(l) and head_args(l.head) == nm:
            if lower_fill_is_one(r):
                return nm
        if is_name_expr(r) and head_args(r.head) == nm:
            if lower_fill_is_one(l):
                return nm
        return ""
    if s.head[0:10] == "AugAssign(":
        if s.head[10:len(s.head) - 1] != "+=":
            return ""
        tgs2: list[Node] = grp(s, "target:")
        vals2: list[Node] = grp(s, "value:")
        if len(tgs2) != 1 or len(vals2) != 1:
            return ""
        if not is_name_expr(tgs2[0]):
            return ""
        if not lower_fill_is_one(vals2[0]):
            return ""
        return head_args(tgs2[0].head)
    return ""


def lower_fill_pure(e: Node) -> int:
    # Pure expression whitelist: recursive constants/names/unary/binary/compare/bool
    # (no calls, attr reads, yield/await). Anything else is rejected conservatively.
    if e.kind == "LEAF":
        return 1
    if e.kind != "BIN" and e.kind != "CMP":
        return 0
    h: str = e.head
    if h.startswith("UnaryOp("):
        if len(e.kids) != 1:
            return 0
        return lower_fill_pure(e.kids[0])
    if h.startswith("BinOp(") or h.startswith("BoolOp(") or h == "Compare":
        i: int = 0
        while i < len(e.kids):
            if lower_fill_pure(e.kids[i]) == 0:
                return 0
            i += 1
        return 1
    return 0


def lower_fill_refs(e: Node, nm: str) -> bool:
    # Whether e references name nm; nodes outside the whitelist count as references (so the caller rejects).
    if e.kind == "LEAF":
        if e.head[0:5] == "Name(":
            return head_args(e.head) == nm
        return False
    h: str = e.head
    if h.startswith("UnaryOp(") or h.startswith("BinOp(") or h.startswith("BoolOp(") or h == "Compare":
        i: int = 0
        while i < len(e.kids):
            if lower_fill_refs(e.kids[i], nm):
                return True
            i += 1
        return False
    return True


def lower_fill_noalloc(e: Node) -> bool:
    # Heap element fill value must not allocate: constant literals (immortal module
    # objects) and name loads (borrowed existing object) -- per-round append writes
    # the same object, so batch fill is identity-equivalent.
    return e.kind == "LEAF"


def lower_append_fill_idiom(m: IrMod, f: IrFn, env: Env, n: Node) -> bool:
    # Returns 1 when matched and all IR for the while is emitted; returns 0 with no side effects on failure.
    if len(f.cleanups) != 0:
        return False
    og: list[Node] = maybe_grp(n, "orelse:")
    if og:
        return False
    cond: Node = grp(n, "cond:")[0]
    if cond.kind != "CMP" or len(cond.labels) != 1 or cond.labels[0] != "<":
        return False
    if len(cond.kids) != 2:
        return False
    left: Node = cond.kids[0]
    if not is_name_expr(left):
        return False
    loop_var: str = head_args(left.head)
    bound: Node = cond.kids[1]
    body: list[Node] = grp(n, "body:")
    if len(body) != 2:
        return False
    app: Node = Node()
    app_line: int = 0
    found: bool = False
    inc_name: str = ""
    i: int = 0
    while i < len(body):
        sp: Node = body[i]
        if sp.kind == "BIN" and sp.head == "ExprStmt":
            if found:
                return False
            found = True
            app = sp.kids[0]
            app_line = sp.line
            i += 1
            continue
        if inc_name != "":
            return False
        inc_name = lower_fill_inc_name(sp)
        if inc_name == "":
            return False
        i += 1
    if not found or inc_name != loop_var:
        return False
    if app.kind != "CALL":
        return False
    fk: list[Node] = grp(app, "func:")
    if len(fk) != 1:
        return False
    fn0: Node = fk[0]
    if not is_attribute_expr(fn0):
        return False
    if fn0.head[11:len(fn0.head) - 1] != "append":
        return False
    recv: Node = fn0.kids[0]
    if not is_name_expr(recv):
        return False
    if head_args(recv.head) == loop_var:
        return False
    j: int = 0
    while j < len(app.groups):
        if app.groups[j].label[0:8] == "keyword ":
            return False
        j += 1
    args: list[Node] = maybe_grp(app, "args:")
    if len(args) != 1:
        return False
    value: Node = args[0]
    ity: str = expr_type(m, env, left)
    bty: str = expr_type(m, env, bound)
    if ity != IR_INT or bty != IR_INT:
        return False
    lt: str = expr_type(m, env, recv)
    if ty_is_list_ty(lt) != 1:
        return False
    et: str = container_elem_ty(m.imports, lt)
    if et in ("", "unknown"):
        return False
    heap: int = 0
    if is_heap(m.imports, et) == True:
        heap = 1
    elif et == IR_FLOAT:
        heap = 4
    vty: str = expr_type(m, env, value)
    if heap == 1:
        if et == IR_NONE:
            return False
        if vty == "" or vty == "unknown" or vty == IR_NONE:
            return False
        if is_heap(m.imports, vty) == False:
            return False
        if not lower_fill_noalloc(value):
            return False
    if lower_fill_pure(bound) != 1 or lower_fill_refs(bound, loop_var):
        return False
    if lower_fill_pure(value) != 1 or lower_fill_refs(value, loop_var):
        return False
    if fn_slot_find(f, loop_var) < 0 and gfind(m, loop_var) < 0:
        return False
    # Emission (same order/line numbers/vreg allocation).
    m.cur_line = n.line
    i0: int = gen_expr(m, f, env, left)
    nv: int = gen_expr(m, f, env, bound)
    sub: int = e_bin(m, f, "sub", nv, i0)
    zero: int = e_const_int(m, f, 0)
    cc: int = e_cmp(m, f, "gt", sub, zero)
    fast: int = fn_new_block(f, "fill.fast")
    slow: int = fn_new_block(f, "fill.slow")
    end: int = fn_new_block(f, "fill.end")
    e_branch(m, f, cc, fast, slow)
    fn_switch(f, fast)
    m.cur_line = app_line
    lv: int = gen_expr(m, f, env, recv)
    vv: int = gen_expr(m, f, env, value)
    vv = coerce(m, f, vv, vty, et)
    hc: int = e_const_int(m, f, heap)
    e_call_rt_void(m, f, "pa_list_fill", [lv, vv, sub, hc])
    gen_assign_to(m, f, env, left, nv, ity)
    e_jump(m, f, end)
    fn_switch(f, slow)
    scond: int = fn_new_block(f, "fill.cond")
    sbody: int = fn_new_block(f, "fill.body")
    e_jump(m, f, scond)
    fn_switch(f, scond)
    m.cur_line = n.line
    c2: int = gen_expr(m, f, env, cond)
    c2 = truth_val(m, f, env, c2, expr_type(m, env, cond))
    e_branch(m, f, c2, sbody, end)
    fn_switch(f, sbody)
    gen_stmts(m, f, env, grp(n, "body:"))
    if not fn_term(f):
        e_jump(m, f, scond)
    fn_switch(f, end)
    return True


def lower_copy_range_while_idiom(m: IrMod, f: IrFn, env: Env, n: Node) -> bool:
    # while-form slice copy idiom:
    #     while i < N: dst.append(src[i]); i += 1
    # -> i0=load i; nv=load N; cmp.lt; branch fast/end; fast block (line = append line):
    #   dv=load dst; sv=load src; pa_list_copy_range(dv, sv, i0, nv, heap);
    #   store i, nv; jump end. Returns 0 on mismatch (no IR emitted), falls back.
    if len(f.cleanups) != 0:
        return False
    og: list[Node] = maybe_grp(n, "orelse:")
    if og:
        return False
    cond: Node = grp(n, "cond:")[0]
    if cond.kind != "CMP" or len(cond.labels) != 1 or cond.labels[0] != "<":
        return False
    if len(cond.kids) != 2:
        return False
    left: Node = cond.kids[0]
    if not is_name_expr(left):
        return False
    loop_var: str = head_args(left.head)
    bound: Node = cond.kids[1]
    body: list[Node] = grp(n, "body:")
    if len(body) != 2:
        return False
    a0: Node = body[0]
    if a0.kind != "BIN" or a0.head != "ExprStmt" or len(a0.kids) != 1:
        return False
    app: Node = a0.kids[0]
    if app.kind != "CALL":
        return False
    if lower_fill_inc_name(body[1]) != loop_var:
        return False
    fk: list[Node] = grp(app, "func:")
    if len(fk) != 1:
        return False
    fn0: Node = fk[0]
    if not is_attribute_expr(fn0):
        return False
    if fn0.head[11:len(fn0.head) - 1] != "append":
        return False
    recv: Node = fn0.kids[0]
    if not is_name_expr(recv):
        return False
    if head_args(recv.head) == loop_var:
        return False
    args: list[Node] = maybe_grp(app, "args:")
    if len(args) != 1:
        return False
    value: Node = args[0]
    if value.kind != "BIN" or value.head != "Subscript" or len(value.kids) != 2:
        return False
    sv: Node = value.kids[0]
    sx: Node = value.kids[1]
    if not is_name_expr(sv):
        return False
    if not is_name_expr(sx):
        return False
    if head_args(sx.head) != loop_var or head_args(sv.head) == loop_var:
        return False
    # Type guards: i/N int, dst/src both list with the same element kind, not
    # unknown/Optional/None; N pure and not referencing i; i a local slot.
    if expr_type(m, env, left) != IR_INT or expr_type(m, env, bound) != IR_INT:
        return False
    lt: str = expr_type(m, env, recv)
    st: str = expr_type(m, env, sv)
    if ty_is_list_ty(lt) != 1 or ty_is_list_ty(st) != 1:
        return False
    dt: str = container_elem_ty(m.imports, lt)
    et: str = container_elem_ty(m.imports, st)
    if et == "" or dt == "" or et != dt:
        return False
    if et == "unknown" or et == IR_NONE or et.find("| None") >= 0:
        return False
    if lower_fill_pure(bound) != 1 or lower_fill_refs(bound, loop_var):
        return False
    if fn_slot_find(f, loop_var) < 0:
        return False
    heap: int = 0
    if is_heap(m.imports, et) == True:
        heap = 1
    elif et == IR_FLOAT:
        heap = 4
    # Emission (block order fast->end, line numbers while/append).
    m.cur_line = n.line
    i0: int = gen_expr(m, f, env, left)
    nv: int = gen_expr(m, f, env, bound)
    cc: int = e_cmp(m, f, "lt", i0, nv)
    fast: int = fn_new_block(f, "copyrange.fast")
    end: int = fn_new_block(f, "copyrange.end")
    e_branch(m, f, cc, fast, end)
    fn_switch(f, fast)
    m.cur_line = a0.line
    dv: int = gen_expr(m, f, env, recv)
    svv: int = gen_expr(m, f, env, sv)
    hv: int = e_const_int(m, f, heap)
    e_call_rt_void(m, f, "pa_list_copy_range", [dv, svv, i0, nv, hv])
    gen_assign_to(m, f, env, left, nv, IR_INT)
    e_jump(m, f, end)
    fn_switch(f, end)
    return True


def lower_copy_range_idiom(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                           args: list[Node]) -> bool:
    # for-form slice copy idiom:
    #     for k in range(lo, hi): dst.append(src[k])
    # -> one pa_list_copy_range + loop var final-value diamond (kfinal writes k=hi-1).
    # Returns 0 on mismatch (no IR emitted); the caller falls back to generic for-range.
    # Byte contract: block order kfinal->end, vreg order (lo, hi, dst, src, heap, cmp, 1, sub),
    # line numbers (lo/hi use range line, others body line).
    og: list[Node] = maybe_grp(n, "orelse:")
    if og:
        return False
    body: list[Node] = grp(n, "body:")
    if len(body) != 1:
        return False
    if not is_name_expr(tg):
        return False
    kid: str = head_args(tg.head)
    if len(args) < 1 or len(args) > 3:
        return False
    if len(args) == 3:
        # Step must be the int/bool constant 1 (as_const subset).
        if is_const_int_node(args[2]) == 0:
            return False
        if const_int_node(args[2]) != 1:
            return False
    stmt0: Node = body[0]
    if stmt0.kind != "BIN" or stmt0.head != "ExprStmt" or len(stmt0.kids) != 1:
        return False
    call: Node = stmt0.kids[0]
    if call.kind != "CALL":
        return False
    cargs: list[Node] = maybe_grp(call, "args:")
    if len(cargs) != 1:
        return False
    if len(call.groups) > 2:
        return False
    fk: list[Node] = grp(call, "func:")
    if len(fk) != 1:
        return False
    fn0: Node = fk[0]
    if not is_attribute_expr(fn0):
        return False
    if fn0.head[11:len(fn0.head) - 1] != "append":
        return False
    recv: Node = fn0.kids[0]
    if not is_name_expr(recv):
        return False
    dst_nm: str = head_args(recv.head)
    sub: Node = cargs[0]
    if sub.kind != "BIN" or sub.head != "Subscript" or len(sub.kids) != 2:
        return False
    sv: Node = sub.kids[0]
    sx: Node = sub.kids[1]
    if not is_name_expr(sv):
        return False
    if not is_name_expr(sx):
        return False
    src_nm: str = head_args(sv.head)
    if head_args(sx.head) != kid:
        return False
    if dst_nm == kid or src_nm == kid:
        return False
    # Static types: both sides are list (builtin append, subscript is a list read).
    dt: str = expr_type(m, env, recv)
    st: str = expr_type(m, env, sv)
    if ty_is_list_ty(dt) != 1 or ty_is_list_ty(st) != 1:
        return False
    # Semantic guards: not in a cleanup stack, k is a plain local slot.
    if len(f.cleanups) != 0:
        return False
    if gfind(m, kid) >= 0:
        return False
    if fn_slot_find(f, kid) < 0:
        return False
    if closure_index(kid, f.cells) >= 0:
        return False
    if closure_index(kid, f.captures) >= 0:
        return False
    if comp_slot_find(m, kid) >= 0:
        return False
    # Emission (vreg order lo->hi->dv->sv->heap->cmp->1->sub).
    lo: int = 0
    if len(args) >= 2:
        lo = gen_expr(m, f, env, args[0])
    else:
        lo = e_const_int(m, f, 0)
    hi_node: Node = args[0]
    if len(args) > 1:
        hi_node = args[1]
    hi: int = gen_expr(m, f, env, hi_node)
    dv: int = gen_expr(m, f, env, recv)
    svv: int = gen_expr(m, f, env, sv)
    # heap arg = static kind of the source element (same as append lowering heap_arg):
    # 0 non-heap / 1 heap / 2 unknown / 4 float.
    et: str = container_elem_ty(m.imports, st)
    heap: int = 0
    if et in ("", "unknown"):
        heap = 2
    elif et == IR_FLOAT:
        heap = 4
    elif is_heap(m.imports, et) == True:
        heap = 1
    hv: int = e_const_int(m, f, heap)
    e_call_rt_void(m, f, "pa_list_copy_range", [dv, svv, lo, hi, hv])
    setblk: int = fn_new_block(f, "copyrange.kfinal")
    endblk: int = fn_new_block(f, "copyrange.end")
    cc: int = e_cmp(m, f, "lt", lo, hi)
    e_branch(m, f, cc, setblk, endblk)
    fn_switch(f, setblk)
    c1: int = e_const_int(m, f, 1)
    sb: int = e_bin(m, f, "sub", hi, c1)
    gen_assign_to(m, f, env, tg, sb, IR_INT)
    e_jump(m, f, endblk)
    fn_switch(f, endblk)
    return True
