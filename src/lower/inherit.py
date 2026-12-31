# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Expand dataclasses before class layout analysis, synthesizing init/repr/eq methods in field order.
def dc_dec_head(d: Node) -> str:
    # Decorator expression -> decorated name (bare name and dotted form only; "" otherwise).
    h: str = d.head
    if d.kind == "LEAF" and h.startswith("Name("):
        return head_args(h)
    if d.kind == "BIN" and h.startswith("Attribute(."):
        b: Node = d.kids[0]
        if is_name_expr(b):
            return head_args(b.head) + "." + h[11:len(h) - 1]
    return ""

def dc_is_dataclass_dec(d: Node) -> bool:
    n: str = dc_dec_head(d)
    if n in ("dataclass", "dataclasses.dataclass"):
        return True
    return False

def dc_is_dc_import(n: Node) -> bool:
    # `from dataclasses import dataclass` (bare name only): expanded at compile time, no runtime meaning.
    if n.kind != "LEAF" or n.head != "ImportFrom(dataclasses)":
        return False
    if len(n.labels) != 1:
        return False
    return n.labels[0] == "dataclass"

def dc_module_has_dataclass(body: list[Node]) -> bool:
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "CLASSDEF":
            j: int = 0
            while j < len(st.dec_exprs):
                if dc_is_dataclass_dec(st.dec_exprs[j]):
                    return True
                j += 1
        i += 1
    return False


def dc_display_name(m: IrMod, st: Node) -> str:
    nm: str = head_args(st.head)
    return m.semantic.local_names.get(nm, nm)


# Function-local class layouts are needed by inference, but their statements must
# execute inside the declaring function. Do not insert them into module.kids.
def local_class_mentions(n: Node, name: str) -> bool:
    if n.kind == "LEAF" and n.head == "Name(" + name + ")":
        return True
    if n.kind == "FUNCDEF" and head_args(n.head) == name:
        return True
    if n.kind == "CLASSDEF" and head_args(n.head) == name:
        return True
    for ch in n.kids:
        if local_class_mentions(ch, name):
            return True
    for g in n.groups:
        for kid in g.kids:
            if local_class_mentions(kid, name):
                return True
    return False


def local_class_uses(n: Node, name: str) -> None:
    # Local class values cannot be passed around as a singleton module class.
    if n.kind == "LEAF" and n.head == "Name(" + name + ")":
        unsup("local class escapes constructor/type position: " + name)
    if n.kind == "CLASSDEF":
        return
    check: bool = False
    if n.kind == "CALL":
        callee: list[Node] = maybe_grp(n, "func:")
        check = len(callee) == 1 and callee[0].head == "Name(isinstance)"
    for group in n.groups:
        if group.label == "annotation:" or group.label == "returns:":
            continue
        for i in range(len(group.kids)):
            child: Node = group.kids[i]
            if group.label == "func:" and child.head == "Name(" + name + ")":
                continue
            if check and group.label == "args:" and i == 1:
                continue
            local_class_uses(child, name)
    for ch in n.kids:
        local_class_uses(ch, name)


def local_class_check(st: Node, owner: Node, body: list[Node], pos: int) -> None:
    name: str = head_args(st.head)
    # Layout indices are still module-wide. Reject conflicting uses rather than
    # letting a lexical definition capture a global (or vice versa).
    for top in body:
        if top.kind != "FUNCDEF" or head_args(top.head) != head_args(owner.head):
            if local_class_mentions(top, name):
                unsup("local class name reused outside declaring function: " + name)
    if idx_in_list(name, arg_pos_params(owner)) >= 0:
        unsup("local class shadows parameter " + name)
    stmts: list[Node] = grp(owner, "body:")
    for i in range(pos):
        if local_class_mentions(stmts[i], name):
            unsup("local class referenced before definition: " + name)
    for j in range(pos + 1, len(stmts)):
        local_class_uses(stmts[j], name)
    # A method closure would need a per-invocation environment, not just a vtable.
    outer: list[str] = def_local_names(owner)
    for item in grp(st, "body:"):
        if item.kind == "FUNCDEF":
            refs: list[str] = []
            nested_free_names(item, refs)
            for ref in refs:
                if idx_in_list(ref, outer) >= 0:
                    unsup("local method captures outer variable " + ref)
        elif item.kind == "LABELED" and item.head == "AnnAssign":
            vs: list[Node] = maybe_grp(item, "value:")
            if len(vs) > 0 and cls_lit_ty(vs[0]) == "":
                unsup("nonliteral class default in local class " + name)
        elif item.kind != "LEAF" or item.head != "Pass":
            unsup("unsupported local class statement " + item.head)


def bytes_tuple_ok(m: IrMod, ty: str) -> bool:
    if ty_is_tuple_ty(ty) == 0:
        return False
    for element in m.semantic.types.tuple_elements(ty):
        if element != IR_INT and element != IR_BOOL:
            return False
    return True


def gen_empty_list_call(m: IrMod, f: IrFn, n: Node) -> int:
    if call_has_keywords(n) == 1:
        unsup("list() keyword arguments")
    out: int = e_list_new(m, f, [], "list[unknown]")
    rc_temp_push(m, f, out)
    return out


def class_layout_nodes(m: IrMod, body: list[Node]) -> list[Node]:
    layouts: list[Node] = []
    for top in body:
        layouts.append(top)
        if top.kind != "FUNCDEF":
            continue
        stmts: list[Node] = grp(top, "body:")
        for i in range(len(stmts)):
            st: Node = stmts[i]
            if st.kind == "CLASSDEF":
                local_class_check(st, top, body, i)
                if len(st.dec_exprs) == 1 and dc_is_dataclass_dec(st.dec_exprs[0]):
                    local: str = head_args(st.head)
                    m.semantic.local_names[local] = head_args(top.head) + ".<locals>." + local
                    dc_expand_class(m, st)
                layouts.append(st)
    return layouts

def dc_field_option_error(tg: Node, dv: Node) -> None:
    # field(...) options beyond default/default_factory (or positional args) are not modeled.
    if dv.kind != "CALL":
        return
    fk: list[Node] = maybe_grp(dv, "func:")
    if len(fk) != 1:
        return
    nm: str = ""
    if is_name_expr(fk[0]):
        nm = head_args(fk[0].head)
    elif is_attribute_expr(fk[0]):
        nm = fk[0].head[11:len(fk[0].head) - 1]
    if nm != "field":
        return
    for g in dv.groups:
        if g.label == "args:" and len(g.kids) > 0:
            unsup("dataclass field " + head_args(tg.head) + " positional field() arguments are not supported")
        if g.label.startswith("keyword "):
            kn: str = g.label[8:len(g.label) - 1]
            if kn != "default" and kn != "default_factory":
                unsup("dataclass field " + head_args(tg.head) + " option '" + kn + "' is not supported")

def dc_init_node(st: Node, bs: list[Node]) -> Node:
    # Synthesize __init__(self, f1: T1, ...) body = self.f1 = f1 ... (field declaration order).
    # Only literal defaults are accepted; call sites fill them in declaration order.
    fn: Node = new_node("FUNCDEF", "FunctionDef(__init__)")
    fn.line = st.line
    fn.args_info.append(make_arg("self", "arg"))
    fn.pannot.append(Node())
    fnames: list[str] = []
    anns: list[Node] = []
    defs: list[Node] = []
    ndef: int = 0
    j: int = 0
    while j < len(bs):
        b: Node = bs[j]
        if b.kind == "LABELED" and b.head == "AnnAssign":
            tg: Node = grp(b, "target:")[0]
            if not is_name_expr(tg):
                unsup("dataclass field target")
            fnames.append(head_args(tg.head))
            anns.append(grp(b, "annotation:")[0])
            vg: list[Node] = maybe_grp(b, "value:")
            if vg:
                dv: Node = vg[0]
                if dv.kind == "LEAF" and dv.head[0:9] == "Constant(":
                    defs.append(dv)
                    ndef += 1
                else:
                    dc_field_option_error(tg, dv)
                    unsup("dataclass field " + head_args(tg.head) +
                          " default is not a literal constant")
            else:
                defs.append(Node())
        j += 1
    k: int = 0
    while k < len(fnames):
        a: ArgRec = make_arg(fnames[k], "arg")
        a.ann = anns[k]
        fn.args_info.append(a)
        fn.pannot.append(anns[k])
        k += 1
    fn.params = format_params(fn.args_info)
    one_group(fn, "returns:", new_node("LEAF", "Constant(None)"))
    # Defaults may only appear on trailing fields.
    seen_def: bool = False
    k2: int = 0
    while k2 < len(fnames):
        dv2: Node = defs[k2]
        if dv2.kind != "":
            seen_def = True
            fn.defaults.append(dv2)
        elif seen_def:
            unsup("dataclass non-default field " + fnames[k2] + " after default")
        k2 += 1
    body2: list[Node] = []
    k = 0
    while k < len(fnames):
        an: Node = new_node("LABELED", "Assign")
        an.line = st.line
        tg2: Node = new_node("BIN", "Attribute(." + fnames[k] + ")")
        tg2.kids.append(new_node("LEAF", "Name(self)"))
        one_group(an, "target:", tg2)
        one_group(an, "value:", new_node("LEAF", "Name(" + fnames[k] + ")"))
        body2.append(an)
        k += 1
    has_post: bool = False
    jp: int = 0
    while jp < len(bs):
        bp: Node = bs[jp]
        if bp.kind == "FUNCDEF" and head_args(bp.head) == "__post_init__":
            has_post = True
        jp += 1
    if has_post:
        pc: Node = new_node("CALL", "Call")
        pc.line = st.line
        pfn: Node = new_node("BIN", "Attribute(.__post_init__)")
        pfn.kids.append(new_node("LEAF", "Name(self)"))
        add_group(pc, "func:", [pfn])
        add_group(pc, "args:", [])
        pcs: Node = new_node("BIN", "ExprStmt")
        pcs.line = st.line
        pcs.kids.append(pc)
        body2.append(pcs)
    if not body2:
        ps: Node = new_node("LEAF", "Pass")
        ps.line = st.line
        body2.append(ps)
    add_group(fn, "body:", body2)
    return fn

def dc_expand_class(m: IrMod, st: Node) -> None:
    m.semantic.dataclasses.add(head_args(st.head))
    if len(st.kids) > 0:
        unsup("dataclass inheritance")
    bs: list[Node] = grp(st, "body:")
    has_init: bool = False
    j: int = 0
    while j < len(bs):
        b: Node = bs[j]
        if b.kind == "FUNCDEF" and head_args(b.head) == "__init__":
            has_init = True
        j += 1
    if not has_init:
        bs.append(dc_init_node(st, bs))
    dc_expand_repr_eq(m, st, bs)
    # Decorator is resolved: the prescan class-decorator fail-closed path remains for other decorators.
    st.dec_exprs = []
    st.decorators = []


def dc_expand_module(m: IrMod, body: list[Node]) -> None:
    # Only resolve the dataclasses from-import when the module actually has @dataclass (to avoid
    # relaxing the ordinary from-import fail-closed path); then expand each @dataclass class in declaration order.
    if not dc_module_has_dataclass(body):
        return
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if dc_is_dc_import(st):
            # The decorator is expanded at compile time; leave no runtime module symbol.
            body.pop(i)
            continue
        if st.kind == "CLASSDEF" and len(st.dec_exprs) == 1 and dc_is_dataclass_dec(st.dec_exprs[0]):
            dc_expand_class(m, st)
        i += 1

# Multiple inheritance: the first base with fields provides the layout prefix; same-named methods follow MRO.
def cls_name_in(ns: list[str], nm: str) -> bool:
    return nm in ns

def mi_mro_has(ms: list[int], c: int) -> int:
    for item in ms:
        if item == c:
            return 1
    return 0

def cls_mro_build(scope_ctx: PyImportContext, ci: Cls) -> None:
    # C3 merge of base MROs and the direct base list; runtime super() uses the same order.
    while len(ci.mro) > 0:
        ci.mro.pop()
    # Fast path: no bases / single inheritance skip seqs (C3 degenerates to a direct prefix).
    if len(ci.bases) == 0:
        ci.mro.append(ci.cid)
        return
    if len(ci.bases) == 1:
        b0: int = ci.bases[0]
        ci.mro.append(ci.cid)
        if b0 >= 0 and b0 < len(scope_ctx.registry.items) and len(scope_ctx.registry.items[b0].mro) > 0:
            k0: int = 0
            while k0 < len(scope_ctx.registry.items[b0].mro):
                ci.mro.append(scope_ctx.registry.items[b0].mro[k0])
                k0 += 1
        else:
            ci.mro.append(b0)
        return
    seqs: list[list[int]] = []
    bi: int = 0
    while bi < len(ci.bases):
        b: int = ci.bases[bi]
        bm: list[int] = []
        if b >= 0 and b < len(scope_ctx.registry.items) and len(scope_ctx.registry.items[b].mro) > 0:
            k: int = 0
            while k < len(scope_ctx.registry.items[b].mro):
                bm.append(scope_ctx.registry.items[b].mro[k])
                k += 1
        else:
            bm.append(b)
        seqs.append(bm)
        bi += 1
    kb: list[int] = []
    bi = 0
    while bi < len(ci.bases):
        kb.append(ci.bases[bi])
        bi += 1
    seqs.append(kb)
    linear: list[int] = []
    if not c3_merge(seqs, linear):
        unsup("cannot create a consistent method resolution order for class " + ci.name)
    ci.mro.append(ci.cid)
    k = 0
    while k < len(linear):
        ci.mro.append(linear[k])
        k += 1

def c3_merge(seqs: list[list[int]], out: list[int]) -> bool:
    # Pick a head not appearing in any sequence tail.
    # seqs is a mutable copy (already copied by the caller); heads are popped in place.
    while 1:
        any_left: bool = False
        i: int = 0
        while i < len(seqs):
            if len(seqs[i]) > 0:
                any_left = True
            i += 1
        if not any_left:
            return True
        picked: bool = False
        i = 0
        while i < len(seqs):
            if len(seqs[i]) == 0:
                i += 1
                continue
            cand: int = seqs[i][0]
            in_tail: bool = False
            j: int = 0
            while j < len(seqs):
                other: list[int] = seqs[j]
                k: int = 1
                while k < len(other):
                    if other[k] == cand:
                        in_tail = True
                        break
                    k += 1
                if in_tail:
                    break
                j += 1
            if in_tail:
                i += 1
                continue
            out.append(cand)
            j = 0
            while j < len(seqs):
                other = seqs[j]
                if len(other) > 0 and other[0] == cand:
                    other.pop(0)
                j += 1
            picked = True
            break
        if not picked:
            return False

def mi_scan_prefix(scope_ctx: PyImportContext, ci: Cls) -> None:
    # Inherited field names before implicit field scanning (approximate prefix before layout; deduped in MRO order).
    nf: list[str] = []
    nft: list[str] = []
    k: int = 1
    while k < len(ci.mro):
        bc: Cls = scope_ctx.registry.items[ci.mro[k]]
        j: int = 0
        while j < len(bc.fields):
            if not cls_name_in(nf, bc.fields[j]):
                nf.append(bc.fields[j])
                nft.append(bc.field_tys[j])
            j += 1
        j = 0
        while j < len(bc.imp_names):
            if not cls_name_in(nf, bc.imp_names[j]):
                nf.append(bc.imp_names[j])
                nft.append(bc.imp_tys[j])
            j += 1
        k += 1
    own: int = len(ci.fields)
    k = 0
    while k < len(ci.fields):
        nf.append(ci.fields[k])
        nft.append(ci.field_tys[k])
        k += 1
    ci.pre_field_n = len(nf) - own
    ci.fields = nf
    ci.field_index = BindingIndex(0)
    ci.field_tys = nft

def mi_layout_base(scope_ctx: PyImportContext, ci: Cls) -> int:
    # The layout base is the first MRO base with fields.
    k: int = 1
    while k < len(ci.mro):
        if len(scope_ctx.registry.items[ci.mro[k]].fields) > 0:
            return ci.mro[k]
        k += 1
    return -1

def mi_finalize_layout(scope_ctx: PyImportContext, ci: Cls) -> None:
    # Finalize layout (bases finalized, definition order): [layout base whole prefix] + [full field
    # blocks of other non-prefix bases (declaration order)] + own class (explicit + implicit).
    # Record non-layout base block starts. Each block uses the base's full layout (including its own
    # prefix/blocks), not just own_fields, so base methods computing offsets from their own layout
    # keep relative offsets after the whole block shifts into this class (needed for thunk deltas).
    while len(ci.blk_cids) > 0:
        ci.blk_cids.pop()
    while len(ci.blk_starts) > 0:
        ci.blk_starts.pop()
    lb: int = mi_layout_base(scope_ctx, ci)
    ci.layout_base_cid = lb
    nf: list[str] = []
    nft: list[str] = []
    if lb >= 0:
        bc0: Cls = scope_ctx.registry.items[lb]
        k: int = 0
        while k < len(bc0.fields):
            nf.append(bc0.fields[k])
            nft.append(bc0.field_tys[k])
            k += 1
    # Non-layout direct bases append whole field blocks in declaration order (first wins, matching Python shadowing).
    bi: int = 0
    while bi < len(ci.bases):
        b: int = ci.bases[bi]
        if b != lb and b >= 0 and b < len(scope_ctx.registry.items):
            bc: Cls = scope_ctx.registry.items[b]
            start: int = len(nf)
            skipped: int = 0
            j: int = 0
            while j < len(bc.fields):
                if not cls_name_in(nf, bc.fields[j]):
                    nf.append(bc.fields[j])
                    nft.append(bc.field_tys[j])
                else:
                    skipped += 1
                j += 1
            if skipped > 0:
                # Offset thunks shift self by one block start; dropping a duplicate
                # breaks the base's local field indices unless the whole base layout
                # equals the prefix at the same positions (e.g. a diamond ancestor).
                if len(nf) > start:
                    unsup("multiple inheritance conflicting field layout: " + bc.name)
                k0: int = 0
                while k0 < len(bc.fields):
                    if k0 >= len(nf) or nf[k0] != bc.fields[k0] or nft[k0] != bc.field_tys[k0]:
                        unsup("multiple inheritance conflicting field layout: " + bc.name)
                    k0 += 1
            if len(nf) > start:
                ci.blk_cids.append(b)
                ci.blk_starts.append(start)
        bi += 1
    np0: int = ci.pre_field_n
    own: int = len(ci.fields) - np0
    k = np0
    while k < len(ci.fields):
        nf.append(ci.fields[k])
        nft.append(ci.field_tys[k])
        k += 1
    ci.fields = nf
    ci.field_index = BindingIndex(0)
    ci.field_tys = nft
    ci.pre_field_n = len(nf) - own

def mi_check_layout(ci: Cls) -> None:
    # Fail-closed self-check after layout materialization: non-layout base blocks must start after 0,
    # fall inside this layout, and have strictly increasing starts (blocks are physically ordered).
    prev: int = 0
    k: int = 0
    while k < len(ci.blk_cids):
        start: int = ci.blk_starts[k]
        if start <= prev or start >= len(ci.fields):
            unsup("multiple inheritance layout block out of range")
        prev = start
        k += 1

def mi_merge_vtable(scope_ctx: PyImportContext, ci: Cls) -> None:
    # vtable slot merge: earlier in MRO wins (slots are allocated globally by method name).
    k: int = 1
    while k < len(ci.mro):
        b: Cls = scope_ctx.registry.items[ci.mro[k]]
        j: int = 0
        while j < len(b.vtable) and j < len(ci.vtable):
            if ci.vtable[j] < 0 and b.vtable[j] >= 0:
                ci.vtable[j] = b.vtable[j]
            j += 1
        k += 1

def mi_sealed_remove(scope_ctx: PyImportContext, ci: Cls) -> None:
    # Every ancestor of a local subclass still needs virtual dispatch.
    for parent in ci.mro[1:]:
        scope_ctx.registry.items[parent].sealed = False


def mi_flatten_class_bodies(body: list[Node]) -> None:
    # Move executable class-body statements after the class definition so global scanning and lowering keep their order.
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "CLASSDEF":
            bs: list[Node] = grp(st, "body:")
            keep: list[Node] = []
            moved: list[Node] = []
            j: int = 0
            while j < len(bs):
                b: Node = bs[j]
                ok: bool = False
                if b.kind == "FUNCDEF":
                    ok = True
                elif b.kind == "LEAF":
                    ok = True
                elif b.kind == "LABELED" and (b.head == "AnnAssign" or b.head == "Assign"):
                    ok = True
                # A bare string in a class body is neither a field nor moved to module top level.
                if ok:
                    keep.append(b)
                elif not (b.head == "ExprStmt" and len(b.kids) == 1 and
                          b.kids[0].kind == "LEAF" and cls_lit_ty(b.kids[0]) == IR_STR):
                    moved.append(b)
                j += 1
            if len(keep) != len(bs):
                while bs:
                    bs.pop()
                j = 0
                while j < len(keep):
                    bs.append(keep[j])
                    j += 1
                j = 0
                while j < len(moved):
                    body.insert(i + 1 + j, moved[j])
                    j += 1
                i += len(moved)
        i += 1

# Construction of a user class inheriting an imported (module) class: obj.new -> field defaults ->
# vcall base __init__ (slot = imported method slot; vtable_ext points to the defining module).
def gen_construct_modbase(m: IrMod, f: IrFn, env: Env, ci: Cls, n: Node) -> int:
    obj: int = e_obj_new(m, f, ci)
    gen_field_defaults(m, f, ci, obj, env)
    if ci.init_slot < 0:
        return obj
    if ci.init_pm_row >= 0:
        row: int = ci.init_pm_row
        diag: str = "class " + ci.name + ".__init__"
        avs: list[int] = pymodcls_bind_args(m, f, env, n, m.imports.methods[row].signature, diag)
        argv: list[int] = [obj]
        i: int = 0
        while i < len(avs):
            argv.append(avs[i])
            i += 1
        e_vcall(m, f, ci.init_slot, IR_NONE, argv)
        return obj
    mi: int = cls_lk_find(ci, "__init__")
    if not meth_simple(ci.init_meta) or needs_binding(m, n) == 1:
        meth_ctor_abi(m, f, env, n, ci, mi, obj)
        return obj
    if call_has_keywords(n) == 1:
        unsup("constructor keyword argument")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != len(ci.init_ptys):
        unsup("constructor argument count mismatch: " + ci.name)
    argv2: list[int] = [obj]
    pins: list[int] = []
    i = 0
    while i < len(args):
        expw4: str = m.expect
        m.expect = ci.init_ptys[i]
        aty: str = ""
        av4: int = -1
        if ci.init_ptys[i] == "big":
            aty = "big"
            av4 = gen_big_value(m, f, env, args[i])
        elif dynamic_dict_literal(args[i], ci.init_ptys[i]):
            av4 = gen_dict_literal(m, f, env, args[i], ci.init_ptys[i])
            aty = ci.init_ptys[i]
        else:
            aty = expr_type(m, env, args[i])
            av4 = gen_expr(m, f, env, args[i])
        m.expect = expw4
        pin_argument(m, f, av4, pins)
        want: str = ci.init_ptys[i]
        if aty != want and (ty_is_list_ty(want) == 1 or ty_is_dict_ty(want) or ty_is_set_ty(want)):
            av4 = bind_method_list_arg(m, f, env, ci, mi, i, args[i], av4, aty, want)
        elif aty != want:
            if aty == "unknown" or want == "unknown" or (want == IR_FLOAT and (aty == IR_INT or aty == IR_BOOL)):
                av4 = coerce(m, f, av4, aty, want)
            elif not (aty == IR_BOOL and want == IR_INT):
                unsup("constructor argument type mismatch: " + ci.name)
        argv2.append(av4)
        i += 1
    if ci.init_fidx >= 0 and ci.lk_kinds[mi] != METHOD_DECORATED:
        e_call_direct(m, f, ci.init_fidx, ci.lk_rets[mi], argv2)
    else:
        e_vcall(m, f, ci.init_slot, ci.lk_rets[mi], argv2)
    release_arguments(m, f, pins)
    return obj

# abc.ABC empty base / @abstractmethod helpers (private to prescan_classes).
# `from abc import ABC` + `class X(ABC)`: ABC is a module class with no fields/methods.
# If the name ABC appears in a value position (isinstance(x, ABC), etc.), module-class identity is
# unmodeled -> fail-closed rather than silently wrong. Abstract marks belong to the declaring class;
# whether a class is still abstract is decided by the final MRO.
def abs_own_mark(ci: Cls, mn: str) -> None:
    ci.abstract_methods.add(mn)


def abs_own_has(ci: Cls, mn: str) -> int:
    return 1 if mn in ci.abstract_methods else 0


def abs_unimpl(scope_ctx: PyImportContext, ci: Cls) -> str:
    # Earlier in MRO wins: a same-named implementation (abstract or plain) in a derived class decides.
    names: list[str] = []
    flags: list[int] = []
    k: int = 0
    while k < len(ci.mro):
        c: Cls = scope_ctx.registry.items[ci.mro[k]]
        j: int = 0
        while j < c.own_n:
            mn: str = c.methods[j]
            seen: bool = False
            p: int = 0
            while p < len(names):
                if names[p] == mn:
                    seen = True
                p += 1
            if not seen:
                names.append(mn)
                flags.append(abs_own_has(c, mn))
            j += 1
        k += 1
    p = 0
    while p < len(flags):
        if flags[p] == 1:
            return names[p]
        p += 1
    return ""

def abs_dec_name(d: Node) -> str:
    # Decorator node -> name (bare name / dotted name / call form; "" otherwise).
    if is_name_expr(d):
        return head_args(d.head)
    if is_attribute_expr(d):
        return d.head[11:len(d.head) - 1]
    if d.kind == "CALL":
        fk: list[Node] = maybe_grp(d, "func:")
        if len(fk) == 1:
            return abs_dec_name(fk[0])
    return ""

def abs_decs_abstract(fn: Node) -> bool:
    decs: list[Node] = grp_all(fn, "decorator:")
    i: int = 0
    while i < len(decs):
        dn: str = abs_dec_name(decs[i])
        if (dn == "abstractmethod" or dn == "abstractclassmethod" or
                dn == "abstractstaticmethod"):
            return True
        i += 1
    return False

def abs_import_bind(body: list[Node], mod: str, member: str, bind: str) -> bool:
    # `from <mod> import <member> [as <bind>]`: labels are original names, imp_names are bound names.
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "LEAF" and st.head == "ImportFrom(" + mod + ")":
            j: int = 0
            while j < len(st.labels):
                nm: str = st.labels[j]
                bd: str = nm
                if j < len(st.imp_names):
                    bd = st.imp_names[j]
                if nm == member and bd == bind:
                    return True
                j += 1
        i += 1
    return False

def abs_base_mark(ci: Cls, bnm: str) -> None:
    # abc.ABC is an empty base (no fields/methods/vtable slots): treat it as a marked base without
    # adding a CLASSES entity (the source class count must equal the lowered class count, one per
    # classdef). Observable identity uses (value position / instantiating ABC) already fail-closed
    # in prescan, so class identity does not silently change.
    ci.base_name = bnm

def abs_try_base(scope_ctx: PyImportContext, body: list[Node], ci: Cls, bnm: str) -> bool:
    # Prescan base-resolution hook: `class X(ABC)` (from abc import ABC) returns 1 and marks an
    # empty base; other names return 0 (caller keeps the original fail-closed error). If ABC appears
    # in a value position its identity cannot be a local cid -> unsup instead of a silent wrong answer.
    if not abs_import_bind(body, "abc", "ABC", bnm):
        return False
    if cls_name_in(scope_ctx.registry.names, bnm) or cls_find(scope_ctx, bnm) >= 0:
        return False
    if cls_val_used_list(body, bnm) == 1:
        unsup("abc base used as value: " + bnm)
    abs_base_mark(ci, bnm)
    return True

def abs_check_ctors(scope_ctx: PyImportContext, body: list[Node]) -> None:
    # Called after the lk table is built: reject direct construction of classes with unimplemented abstract methods.
    i: int = 0
    while i < len(scope_ctx.registry.items):
        ci: Cls = scope_ctx.registry.items[i]
        am: str = abs_unimpl(scope_ctx, ci)
        if am != "" and abs_ctor_used(body, ci.name):
            unsup("cannot instantiate abstract class " + ci.name +
                  " (abstract method " + am + " is not implemented)")
        i += 1

def abs_ctor_used(ns: list[Node], cname: str) -> bool:
    # Direct construction call `C(...)` anywhere in module/class/function bodies (recursive over the AST).
    i: int = 0
    while i < len(ns):
        n: Node = ns[i]
        if n.kind == "CALL":
            fk: list[Node] = maybe_grp(n, "func:")
            if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head == "Name(" + cname + ")":
                return True
        if len(n.dec_exprs) > 0 and abs_ctor_used(n.dec_exprs, cname):
            return True
        j: int = 0
        while j < len(n.groups):
            if abs_ctor_used(n.groups[j].kids, cname):
                return True
            j += 1
        if abs_ctor_used(n.kids, cname):
            return True
        i += 1
    return False

# Multiple-inheritance adjustor thunks / call-site self adjustment.
# After layout materialization, a non-layout base field block starts at blk_starts[k] in the
# subclass layout. That base's methods compute self.<field> offsets from its own layout, so:
#   * direct calls (including explicit Base.m(obj) and sealed direct calls) shift self += 8*block_start;
#   * virtual calls place a thunk in the vtable slot (shift self, then call the real implementation);
#   * super() statically resolved to a non-layout base shifts self at the call site too.
# delta is always a field index difference; bytes = 8 * index difference.
def mi_is_thunk_fidx(m: IrMod, fidx: int) -> bool:
    if fidx >= 0 and fidx < len(m.funcs) and m.funcs[fidx].mi_thunk == 1:
        return True
    return False

def mi_block_offset(scope_ctx: PyImportContext, cid: int, target: int) -> int:
    # At which field index does target's layout start inside cid's layout?
    # Walk cid's layout_base chain (prefix offset 0) plus non-layout base blocks recursively: a
    # base block may nest its own non-layout base blocks (block starts add up). -1 = not in layout.
    if cid < 0 or target < 0 or cid >= len(scope_ctx.registry.items) or target >= len(scope_ctx.registry.items):
        return -1
    if cid == target:
        return 0
    k: int = cid
    while k >= 0:
        # Reaching target on the layout_base chain means prefix offset 0: recursion on a non-layout
        # base's own prefix ancestors must return 0 so the outer block start can be added.
        if k == target:
            return 0
        ci: Cls = scope_ctx.registry.items[k]
        j: int = 0
        while j < len(ci.blk_cids):
            b: int = ci.blk_cids[j]
            start: int = ci.blk_starts[j]
            if b == target:
                return start
            if mi_mro_has(scope_ctx.registry.items[b].mro, target) == 1:
                sub: int = mi_block_offset(scope_ctx, b, target)
                if sub >= 0:
                    return start + sub
            j += 1
        k = ci.layout_base_cid
    return -1

def mi_call_self_adjust(m: IrMod, f: IrFn, recv: int, recv_cid: int,
                        want_cid: int) -> int:
    # Before a direct call, shift self by the layout difference between the receiver's static class and the target class.
    if recv < 0 or recv_cid < 0 or want_cid < 0 or recv_cid == want_cid:
        return recv
    off: int = mi_block_offset(m.imports, recv_cid, want_cid)
    if off <= 0:
        return recv
    return e_bin(m, f, "add", recv, e_const_int(m, f, 8 * off))

def mi_thunk_reuse(scope_ctx: PyImportContext, ci: Cls, slot: int, target: int) -> int:
    # A single-inheritance subclass layout prefix equals layout_base's layout, so a thunk installed
    # on the prefix chain keeps the same delta and can be reused (the target must also match).
    k: int = ci.layout_base_cid
    while k >= 0:
        kc: Cls = scope_ctx.registry.items[k]
        j: int = 0
        while j < len(kc.thunk_slots):
            if kc.thunk_slots[j] == slot and kc.thunk_targets[j] == target:
                return kc.thunk_fidxs[j]
            j += 1
        k = kc.layout_base_cid
    return -1

def mi_build_thunk(m: IrMod, target_fidx: int, delta: int,
                   bname: str, mname: str) -> int:
    # Synthesize a forwarding function: self += 8*delta, then direct-call target (return ownership
    # passes through). The label keeps `<declaring_class>_<method>_<index>` form so asm inheritance
    # slot ownership checks recognize the ancestor prefix (the thunk belongs to that non-layout base).
    target: IrFn = m.funcs[target_fidx]
    fi: int = len(m.funcs)
    wf: IrFn = IrFn(fi, bname + "_" + mname + "_" + str(fi), target.ret)
    wf.mi_thunk = 1
    wf.mi_thunk_target = target_fidx
    m.funcs.append(wf)
    fn_new_block(wf, "entry")
    fn_switch(wf, 0)
    i: int = 0
    while i < len(target.params):
        ty: str = target.param_ty[i]
        s: int = fn_slot_new(wf, ty)
        wf.slot_names[s] = target.slot_names[target.params[i]]
        wf.params.append(s)
        wf.param_ty.append(ty)
        i += 1
    emit_param_prolog(m, wf)
    args: list[int] = []
    i = 0
    while i < len(wf.params):
        args.append(e_load_slot(m, wf, wf.params[i], wf.param_ty[i]))
        i += 1
    if delta != 0 and len(args) > 0:
        args[0] = e_bin(m, wf, "add", args[0], e_const_int(m, wf, delta))
    rv: int = e_call_direct(m, wf, target_fidx, target.ret, args)
    e_return(m, wf, rv)
    return fi

def mi_install_thunks(m: IrMod, ci: Cls) -> None:
    # Collect non-layout base blocks on this class's layout prefix chain (subclasses/single-inheritance prefixes reuse them).
    blocks: list[int] = []
    k: int = ci.cid
    while k >= 0:
        kc: Cls = m.imports.registry.items[k]
        j: int = 0
        while j < len(kc.blk_cids):
            b: int = kc.blk_cids[j]
            if kc.blk_starts[j] > 0:
                seen: bool = False
                for item in blocks:
                    if item == b:
                        seen = True
                if not seen:
                    blocks.append(b)
            j += 1
        k = kc.layout_base_cid
    bi: int = 0
    while bi < len(blocks):
        b: int = blocks[bi]
        bc: Cls = m.imports.registry.items[b]
        i: int = 0
        while i < len(bc.lk_names):
            if bc.lk_kinds[i] == 0:
                owner: int = bc.lk_owner[i]
                oj: int = bc.lk_own[i]
                slot: int = bc.lk_slots[i]
                fidx: int = -1
                # The real implementation comes from the declaring class's method_fidx (bc's vtable slot
                # may already hold bc's own multiple-inheritance thunk and cannot be the target).
                if owner >= 0 and oj >= 0 and oj < len(m.imports.registry.items[owner].method_fidx):
                    fidx = m.imports.registry.items[owner].method_fidx[oj]
                if fidx >= 0 and slot >= 0 and slot < len(ci.vtable):
                    cur: int = ci.vtable[slot]
                    # The slot must still be the base's real implementation (not overridden by an earlier MRO class);
                    # an existing thunk reuses the ancestor's (single-inheritance prefix delta is unchanged).
                    if cur == fidx and not mi_is_thunk_fidx(m, cur):
                        tgt: int = mi_block_offset(m.imports, ci.cid, owner)
                        if tgt > 0:
                            use: int = mi_thunk_reuse(m.imports, ci, slot, fidx)
                            if use < 0:
                                use = mi_build_thunk(m, fidx, 8 * tgt,
                                                     m.imports.registry.items[owner].name, bc.lk_names[i])
                            ci.vtable[slot] = use
                            ci.thunk_slots.append(slot)
                            ci.thunk_fidxs.append(use)
                            ci.thunk_targets.append(fidx)
            i += 1
        bi += 1

def mi_install_all_thunks(m: IrMod) -> None:
    # Class definition order puts bases before subclasses (prescan layouts order): bases install thunks
    # first, single-inheritance subclasses reuse the same fidx via the layout prefix.
    i: int = 0
    while i < len(m.imports.registry.items):
        ci: Cls = m.imports.registry.items[i]
        if len(ci.mro) > 1:
            mi_install_thunks(m, ci)
        i += 1
