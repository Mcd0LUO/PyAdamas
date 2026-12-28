# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def narrow_optional_cmp(m: IrMod, env: Env, cond: Node) -> list[str]:
    # Flow-sensitive is/is not None narrowing changes expr static type only;
    # IR slot and global vreg types stay as declared.
    if cond.kind != "CMP" or len(cond.labels) != 1 or len(cond.kids) != 2:
        return []
    op: str = cond.labels[0]
    if op not in ("is", "is not"):
        return []
    a: Node = cond.kids[0]
    b: Node = cond.kids[1]
    nm: str = ""
    other: Node = Node()
    if is_name_expr(a):
        nm = head_args(a.head)
        other = b
    elif is_name_expr(b):
        nm = head_args(b.head)
        other = a
    else:
        # Narrow the assigned variable when a walrus expression is compared to None.
        a2: Node = a
        b2: Node = b
        if (a2.kind == "BIN" and a2.head == "NamedExpr" and len(a2.kids) > 0 and
                is_name_expr(a2.kids[0])):
            nm = head_args(a2.kids[0].head)
            other = b2
        elif (b2.kind == "BIN" and b2.head == "NamedExpr" and len(b2.kids) > 0 and
                is_name_expr(b2.kids[0])):
            nm = head_args(b2.kids[0].head)
            other = a2
        else:
            return []
    if other.kind != "LEAF" or other.head != "Constant(None)":
        return []
    cur: str = ""
    vi: int = env.find(nm)
    if vi >= 0:
        cur = env.tys[vi]
    else:
        gi: int = gfind(m, nm)
        if gi < 0:
            return []
        cur = m.globals_t[gi]
    oi: str = ty_opt_inner(cur)
    if oi == "":
        return []
    out: list[str] = []
    out.append(nm)
    if op == "is":
        out.append(IR_NONE)
        out.append(oi)
    else:
        out.append(oi)
        out.append(IR_NONE)
    return out

def narrow_optional_truth(m: IrMod, env: Env, cond: Node) -> list[str]:
    # Truthiness narrowing on Optional[T] narrows only the then-branch (else may be falsy T or None).
    nm: str = ""
    if is_name_expr(cond):
        nm = head_args(cond.head)
    elif cond.kind == "BIN" and cond.head == "UnaryOp(not)" and len(cond.kids) == 1:
        kid: Node = cond.kids[0]
        if is_name_expr(kid):
            nm = head_args(kid.head)
    if nm == "":
        return []
    cur: str = ""
    vi: int = env.find(nm)
    if vi >= 0:
        cur = env.tys[vi]
    else:
        gi: int = gfind(m, nm)
        if gi < 0:
            return []
        cur = m.globals_t[gi]
    oi: str = ty_opt_inner(cur)
    if oi == "":
        return []
    out: list[str] = []
    out.append(nm)
    if cond.head == "UnaryOp(not)":
        out.append(cur)
        out.append(oi)
        return out
    out.append(oi)
    out.append(cur)
    return out

def infer_assert_narrow_glob(m: IrMod, cond: Node, env: Env) -> None:
    # Module-level assert x is not None narrows global declaration type only.
    if cond.kind != "CMP" or len(cond.labels) != 1 or len(cond.kids) != 2:
        return
    op: str = cond.labels[0]
    if op not in ("is", "is not"):
        return
    a: Node = cond.kids[0]
    b: Node = cond.kids[1]
    nm: str = ""
    other: Node = Node()
    if is_name_expr(a):
        nm = head_args(a.head)
        other = b
    elif is_name_expr(b):
        nm = head_args(b.head)
        other = a
    else:
        return
    if other.kind != "LEAF" or other.head != "Constant(None)":
        return
    gi: int = gfind(m, nm)
    if gi < 0:
        return
    cur: str = m.globals_t[gi]
    if ty_opt_inner(cur) == "":
        return
    # A proof about one read cannot change the representation of earlier or later stores.
    if numeric_optional(m, cur):
        return
    # Keep gen env type as Optional so is None does not fold; load.global uses narrowed decl type.
    if op == "is not":
        m.globals_t[gi] = ty_opt_strip(cur)
        return
    m.globals_t[gi] = IR_NONE


def typing_seed(imports_ctx: PyImportContext) -> None:
    # Synthetic typing stubs: annotation aliases emit no IR; cast is unknown->unknown; TYPE_CHECKING is bool.
    if imports_ctx.typing_seeded:
        return
    imports_ctx.typing_seeded = True
    i: int = 0
    while i < len(TYPING_ALIASES):
        nm: str = TYPING_ALIASES[i]
        pymod_from_add(imports_ctx, nm, "typing", nm, 3, nm)
        i += 1
    pymod_add_fn(imports_ctx, "typing", "cast", ["unknown", "unknown"], ["", ""],
                 ["typ", "val"], "unknown")
    pymod_from_add(imports_ctx, "cast", "typing", "cast", 1,
                   "func(unknown, unknown) -> unknown")
    pymod_add_const(imports_ctx, "typing", "TYPE_CHECKING", "bool")
    pymod_from_add(imports_ctx, "TYPE_CHECKING", "typing", "TYPE_CHECKING", 2, "bool")


def gen_assert(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # Fail block calls pa_raise("AssertionError", msg) (noreturn; unreachable merge block).
    test: Node = n.kids[0]
    c: int = gen_expr(m, f, env, test)
    c = truth_val(m, f, env, c, expr_type(m, env, test))
    ok: int = fn_new_block(f, "assert.ok")
    bad: int = fn_new_block(f, "assert.fail")
    e_branch(m, f, c, ok, bad)
    fn_switch(f, bad)
    mg: list[Node] = maybe_grp(n, "msg:")
    mv: int = -1
    if mg:
        mt: str = expr_type(m, env, mg[0])
        if raise_msg_bad_ty(m.imports, mt):
            unsup("assert msg type " + mt)
        mv = gen_expr(m, f, env, mg[0])
        mv = convert_to_str(m, f, mv, mt)
    else:
        mv = e_const_str(m, f, intern_str(m, "assertion failed"))
    cls: int = e_const_str(m, f, intern_str(m, "AssertionError"))
    e_call_rt_void(m, f, "pa_raise", [cls, mv])
    end_unreachable(f)
    fn_switch(f, ok)

def ann_optional_of(t: str) -> str:
    if t == IR_NONE or ty_opt_inner(t) != "":
        return t
    return t + " | None"

def ann_union_join(l: str, r: str) -> str:
    # Union construction: None builds Optional; numeric tower joins only when both sides are numeric;
    # remaining members deduplicate in declaration order as "A | B".
    if l == r:
        return l
    # Handle X | None as Optional before numeric tower so big/complex do not absorb None.
    if l == IR_NONE:
        return ann_optional_of(r)
    if r == IR_NONE:
        return ann_optional_of(l)
    lo: str = ty_opt_inner(l)
    ro: str = ty_opt_inner(r)
    if lo != "" or ro != "":
        l2: str = lo if lo != "" else l
        r2: str = ro if ro != "" else r
        return ann_optional_of(ann_union_join(l2, r2))
    # Numeric tower join applies only when both operands are numeric.
    ln: int = is_num_ty(l)
    rn: int = is_num_ty(r)
    if l == "complex" or r == "complex":
        # complex absorbs all numeric tower members, including big.
        if ln == 1 or rn == 1 or l == "big" or r == "big":
            return "complex"
    elif l == "big" or r == "big":
        if ln == 1 or rn == 1:
            return "big"
    elif ln == 1 and rn == 1:
        if l == "float" or r == "float":
            return "float"
        return "int"
    lm: list[str] = ty_union_split(l)
    rm: list[str] = ty_union_split(r)
    out: list[str] = []
    i: int = 0
    while i < len(lm):
        if lm[i] not in out:
            out.append(lm[i])
        i += 1
    j: int = 0
    while j < len(rm):
        if rm[j] not in out:
            out.append(rm[j])
        j += 1
    if len(out) == 1:
        return out[0]
    txt: str = out[0]
    k: int = 1
    while k < len(out):
        txt += " | " + out[k]
        k += 1
    return txt


# Parse type syntax only. Quoted and unquoted generics share ann_sub_ty;
# never parse or run a user expression to resolve a forward reference.
def ann_text_node(imports_ctx: PyImportContext, text: str, depth: int) -> Node:
    if depth > 64 or text == "":
        return Node()
    terms: list[str] = ann_split_bar(text)
    if len(terms) > 1:
        left: Node = ann_text_node(imports_ctx, terms[0], depth + 1)
        if left.kind == "" or len(terms) > 64:
            return Node()
        for i in range(1, len(terms)):
            right: Node = ann_text_node(imports_ctx, terms[i], depth + 1)
            if right.kind == "":
                return Node()
            union_node: Node = new_node("BIN", "BinOp(|)")
            union_node.kids = [left, right]
            left = union_node
        return left
    part: str = terms[0]
    at: int = part.find("[")
    if at < 0:
        if part == "None":
            return new_node("LEAF", "Constant(None)")
        if ann_name_ty(imports_ctx, part) == "":
            return Node()
        return new_node("LEAF", "Name(" + part + ")")
    if at == 0 or part[len(part)-1] != "]":
        return Node()
    base: str = strip_sp_l(part[:at])
    alias: str = ann_tbl_find(ANN_ALIAS_BASE, base)
    if alias != "":
        base = alias
    if base not in ["Optional", "Union", "list", "dict", "tuple", "set"]:
        return Node()
    args: list[str] = ty_split_top(part[at+1:len(part)-1])
    if base == "dict":
        if len(args) != 2:
            return Node()
    elif base != "tuple" and base != "Union" and len(args) != 1:
        return Node()
    group: Node = new_node("SEQ", "Tuple")
    for arg in args:
        child: Node = ann_text_node(imports_ctx, arg, depth + 1)
        if child.kind == "":
            return Node()
        group.kids.append(child)
    result: Node = new_node("BIN", "Subscript")
    result.kids.append(new_node("LEAF", "Name(" + base + ")"))
    if len(group.kids) == 1:
        result.kids.append(group.kids[0])
    else:
        result.kids.append(group)
    return result


def ann_text_join(imports_ctx: PyImportContext, txt: str) -> str:
    if "[" in txt:
        node: Node = ann_text_node(imports_ctx, txt, 0)
        if node.kind == "":
            return ""
        return ann_ty(imports_ctx, node)
    # Preserve the original lightweight path for plain names and unions.
    parts: list[str] = ann_split_bar(txt)
    if not parts:
        return ""
    first: str = ann_name_ty(imports_ctx, parts[0])
    if first == "":
        return ""
    if len(parts) == 1:
        return first
    out: str = first
    i: int = 1
    while i < len(parts):
        t: str = ann_name_ty(imports_ctx, parts[i])
        if t == "":
            return ""
        out = ann_union_join(out, t)
        i += 1
    return out


def ann_union_list_join(imports_ctx: PyImportContext, outer: list[Node]) -> str:
    if not outer:
        return ""
    out: str = ann_ty(imports_ctx, outer[0])
    i: int = 1
    while i < len(outer):
        out = ann_union_join(out, ann_ty(imports_ctx, outer[i]))
        i += 1
    return out


def sup_ty_union_ok(imports_ctx: PyImportContext, t: str) -> bool:
    # Union members share unknown 8-byte word representation; X | None is Optional instead.
    if t.find(" | None") >= 0:
        return False
    us: list[str] = ty_union_split(t)
    if len(us) <= 1:
        return False
    i: int = 0
    while i < len(us):
        if sup_ty(imports_ctx, us[i]) == 0:
            return False
        i += 1
    return True


def cls_sub_of(scope_ctx: PyImportContext, ci: int, want: int) -> bool:
    if ci < 0 or want < 0:
        return False
    m: list[int] = scope_ctx.registry.items[ci].mro
    return want in m


def narrow_isinstance(m: IrMod, env: Env, cond: Node) -> list[str]:
    # isinstance narrowing returns [name, then_ty, else_ty], or [] when inconclusive.
    # Else-branch removes target and its subclasses; unknown only narrows on then-branch.
    neg: bool = False
    c: Node = cond
    if c.kind == "BIN" and c.head == "UnaryOp(not)" and len(c.kids) == 1:
        neg = True
        c = c.kids[0]
    if c.kind != "CALL":
        return []
    fk: list[Node] = maybe_grp(c, "func:")
    if len(fk) != 1 or fk[0].kind != "LEAF" or fk[0].head != "Name(isinstance)":
        return []
    args: list[Node] = maybe_grp(c, "args:")
    if len(args) != 2:
        return []
    a0: Node = args[0]
    tn: Node = args[1]
    if not is_name_expr(a0):
        return []
    nm: str = head_args(a0.head)
    tag: str = ""
    want: int = -1
    want_pm: int = -1
    if is_name_expr(tn):
        tag = head_args(tn.head)
        want = cls_find(m.imports, tag)
    elif is_attribute_expr(tn):
        tmod: str = pymod_node_module(m.imports, tn.kids[0])
        if tmod == "":
            return []
        tmem: str = tn.head[11:len(tn.head) - 1]
        want_pm = pymodcls_of_attr(m.imports, tmod, tmem)
        if want_pm < 0:
            return []
        tag = m.imports.layouts[want_pm].ty
    else:
        return []
    if nm == "isinstance":
        return []
    cur: str = ""
    vi: int = env.find(nm)
    if vi >= 0:
        cur = env.tys[vi]
    else:
        gi: int = gfind(m, nm)
        if gi < 0:
            return []
        cur = m.globals_t[gi]
    if cur == "":
        return []
    mem: list[str] = ty_union_split(cur)
    if cur == "unknown":
        # unknown narrows on then-branch for class targets and slice, keeping else as unknown.
        if tag == "slice":
            oux: list[str] = []
            oux.append(nm)
            oux.append(tag)
            oux.append(cur)
            if neg:
                oux[1] = cur
                oux[2] = tag
            return oux
        if want < 0 and want_pm < 0:
            return []
        out: list[str] = []
        out.append(nm)
        out.append(tag)
        out.append(cur)
        if neg:
            out[1] = cur
            out[2] = tag
        return out
    if want_pm >= 0:
        return []
    keep: list[str] = []
    drop: list[str] = []
    compat: bool = False
    i: int = 0
    while i < len(mem):
        mt: str = mem[i]
        hit: bool = False
        exact: bool = False
        ci: int = -1
        if want >= 0:
            if ty_is_cls(m.imports, mt):
                ci = cls_find(m.imports, mt)
                if ci >= 0 and (mt == tag or cls_sub_of(m.imports, ci, want)):
                    exact = True
                if ci >= 0 and (exact or cls_sub_of(m.imports, want, ci)):
                    hit = True
        elif tag == "object":
            hit = True
        elif tag == "int":
            if mt == IR_INT or mt == IR_BOOL or mt == "big" or is_fixed_wide_ty(mt):
                hit = True
        elif mt == tag:
            hit = True
        elif tag == "list" and ty_is_list_ty(mt) == 1:
            hit = True
        elif tag == "dict" and ty_is_dict_ty(mt):
            hit = True
        elif tag == "tuple" and ty_is_tuple_ty(mt) == 1:
            hit = True
        elif tag == "set" and ty_is_set_ty(mt):
            hit = True
        elif tag == "range" and ty_is_range_ty(mt):
            hit = True
        if hit:
            compat = True
            keep.append(mt)
        if want >= 0:
            # Keep non-target and non-subclass members on else-branch.
            if not exact:
                drop.append(mt)
        elif not hit:
            drop.append(mt)
        i += 1
    then_ty: str = ""
    else_ty: str = ""
    if want >= 0:
        if not compat:
            return []
        then_ty = tag
        if len(drop) == 0 or len(drop) == len(mem):
            return []
        else_ty = drop[0]
        j: int = 1
        while j < len(drop):
            else_ty = ann_union_join(else_ty, drop[j])
            j += 1
    else:
        if not compat:
            return []
        then_ty = keep[0]
        j = 1
        while j < len(keep):
            then_ty = ann_union_join(then_ty, keep[j])
            j += 1
        # Leave else-branch unchanged if filtering would empty the union.
        else_ty = ""
        j = 0
        while j < len(mem):
            if mem[j] not in keep:
                if else_ty == "":
                    else_ty = mem[j]
                else:
                    else_ty = ann_union_join(else_ty, mem[j])
            j += 1
        if else_ty == "":
            return []
    out2: list[str] = []
    out2.append(nm)
    if neg:
        out2.append(else_ty)
        out2.append(then_ty)
    else:
        out2.append(then_ty)
        out2.append(else_ty)
    return out2



def gen_namedexpr(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Walrus evaluates value first, assigns target (allocating slot if new), and returns value.
    tg: Node = n.kids[0]
    vty: str = expr_type(m, env, n.kids[1])
    v: int = gen_expr(m, f, env, n.kids[1])
    if not is_name_expr(tg):
        unsup("NamedExpr target")
    nm: str = head_args(tg.head)
    if env.find(nm) < 0:
        env.set(nm, vty)
    if (fn_slot_find(f, nm) < 0 and gfind(m, nm) < 0 and
            closure_index(nm, f.captures) < 0 and closure_index(nm, f.cells) < 0):
        alloc_local_slot(env, f, nm)
    gen_assign_to(m, f, env, tg, v, vty)
    return v
