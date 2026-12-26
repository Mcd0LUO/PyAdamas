# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def find_module_ann(stmts: list[Node], name: str) -> Node:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "LABELED" and st.head == "AnnAssign":
            tg: Node = grp(st, "target:")[0]
            if tg.kind == "LEAF" and tg.head == "Name(" + name + ")":
                return grp(st, "annotation:")[0]
        i += 1
    return Node()

def ann_explicit_unknown_elem(imports_ctx: PyImportContext, n: Node) -> bool:
    # Explicit list[object]/Any/unknown is already typed, not a hole; append
    # evidence must not refine it into a concrete element type.
    if n.kind == "BIN" and n.head == "Subscript" and len(n.kids) == 2:
        if ann_ty(imports_ctx, n.kids[1]) == "unknown":
            return True
    return False

def is_empty_dict_lit(n: Node) -> int:
    if n.kind == "LABELED" and n.head == "Dict":
        if len(grp_all(n, "key:")) == 0:
            return 1
    return 0

def infer_module_globals(m: IrMod, stmts: list[Node], env: Env) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "BIN" and st.head == "Assert" and len(st.kids) > 0:
            # Module-level assert narrowing updates the resulting global symbol type
            # (e.g. assert v is not None narrows v from int | None to int).
            infer_assert_narrow_glob(m, st.kids[0], env)
        if k == "LABELED":
            h: str = st.head
            if h == "AnnAssign":
                tg: Node = grp(st, "target:")[0]
                if is_name_expr(tg):
                    nm: str = head_args(tg.head)
                    ty: str = ann_ty(m.imports, grp(st, "annotation:")[0])
                    # Fail closed on decoded types that downstream lowering does not model.
                    if sup_ty(m.imports, ty) == 0:
                        unsup("annotation type " + ty)
                    gi: int = gfind(m, nm)
                    if gi >= 0 and m.globals_t[gi] == "":
                        m.globals_t[gi] = ty
                        env.set(nm, ty)
                        # Bare list/dict annotation with empty literal is a fillable hole.
                        vs0: list[Node] = maybe_grp(st, "value:")
                        if (len(vs0) == 1 and ty == "list[unknown]" and is_empty_list_lit(vs0[0]) and
                                not ann_explicit_unknown_elem(m.imports, grp(st, "annotation:")[0])):
                            m.empty_literals.add(nm)
            elif h == "Assign":
                vals: list[Node] = grp(st, "value:")
                vty: str = expr_type(m, env, vals[0])
                # Module-level b = [] starts as list[unknown] and may be refined later
                # by refine_empty_globals from use-site evidence.
                holeg: bool = False
                if is_empty_list_lit(vals[0]):
                    vty = "list[unknown]"
                    holeg = True
                elif vals[0].kind == "LABELED" and vals[0].head == "Dict":
                    # Only empty dicts or dicts with all-unknown keys are fillable holes.
                    if m.semantic.types.dict_key(vty) == "unknown":
                        holeg = True
                # Module-level d = {} holes are filled by refine_empty_globals from writes;
                # otherwise they stay dict[unknown, unknown].
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg2: Node = st.groups[j].kids[0]
                        if tg2.kind == "SEQ" and tg2.head == "Tuple":
                            tt2: list[str] = m.semantic.types.tuple_elements(vty)
                            tk2: int = 0
                            while tk2 < len(tg2.kids) and tk2 < len(tt2):
                                ck2: Node = tg2.kids[tk2]
                                if is_name_expr(ck2):
                                    gk2: int = gfind(m, head_args(ck2.head))
                                    if gk2 >= 0:
                                        jk2: str = mod_assign_join(m, head_args(ck2.head), m.globals_t[gk2], tt2[tk2])
                                        if jk2 != m.globals_t[gk2]:
                                            m.globals_t[gk2] = jk2
                                            env.set(head_args(ck2.head), jk2)
                                tk2 += 1
                            j += 1
                            continue
                        if is_name_expr(tg2):
                            nm2: str = head_args(tg2.head)
                            gi2: int = gfind(m, nm2)
                            if gi2 >= 0 and m.globals_t[gi2] == "":
                                m.globals_t[gi2] = vty
                                env.set(nm2, vty)
                                if holeg:
                                    m.empty_literals.add(nm2)
                            elif gi2 >= 0:
                                jt2: str = mod_assign_join(m, nm2, m.globals_t[gi2], vty)
                                # Conflicting concrete assignments are evidence, not an inference hole.
                                if jt2 == "unknown" and vty != "unknown" and m.globals_t[gi2] != "unknown":
                                    if idx_in_list(nm2, m.mixed_globals) < 0:
                                        m.mixed_globals.append(nm2)
                                if idx_in_list(nm2, m.mixed_globals) >= 0:
                                    jt2 = "unknown"
                                m.globals_t[gi2] = jt2
                                env.set(nm2, jt2)
                    j += 1
            elif h.startswith("AugAssign("):
                # Widen global slot on module-level AugAssign; skip if RHS type is not
                # yet resolvable before body lowering.
                try:
                    tgm: Node = grp(st, "target:")[0]
                    vnm: Node = grp(st, "value:")[0]
                    aug_widen_global(m, env, tgm, expr_type(m, env, vnm),
                                     h[10:len(h) - 1])
                except ValueError:
                    pass
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:" or st.groups[j].label == "orelse:":
                    infer_module_globals(m, st.groups[j].kids, env)
                j += 1
        elif k == "WHILE":
            infer_module_globals(m, grp(st, "body:"), env)
        elif k == "TRY":
            # Infer module-level try bodies in order: body, excepts, else, finally.
            infer_module_globals(m, grp(st, "body:"), env)
            jt: int = 0
            ecm: int = 0
            while jt < len(st.groups):
                labt: str = st.groups[jt].label
                if labt.startswith("except "):
                    # Keep module-level handler binding in env for body inference.
                    hnm: str = strip_sp_l(labt[7:len(labt) - 1])
                    htm: Node = Node()
                    if ecm < len(st.exc_types):
                        htm = st.exc_types[ecm]
                    ecm += 1
                    if hnm != "":
                        btm: str = exc_handler_bind_ty(m.imports, htm)
                        vim: int = env.find(hnm)
                        if vim >= 0:
                            savedm: str = env.tys[vim]
                            env.set(hnm, btm)
                            infer_module_globals(m, st.groups[jt].kids, env)
                            env.set(hnm, savedm)
                        else:
                            env.set(hnm, btm)
                            infer_module_globals(m, st.groups[jt].kids, env)
                            env.drop_at(len(env.names) - 1)
                    else:
                        infer_module_globals(m, st.groups[jt].kids, env)
                elif labt == "finally:":
                    infer_module_globals(m, st.groups[jt].kids, env)
                jt += 1
            infer_module_globals(m, st.elsebody, env)
        elif k == "WITH":
            # Module-level with-as names occupy global slots; infer target then body.
            if len(st.labels) != 0 and len(st.labels) != len(st.kids):
                unsup("with: mixed/tuple as targets")
            jw: int = 0
            while jw < len(st.kids):
                tw: str = with_item_target(st, jw)
                if tw != "":
                    etw: str = with_enter_ret_ty(m, env, st.kids[jw])
                    giw: int = gfind(m, tw)
                    if giw >= 0 and m.globals_t[giw] == "":
                        m.globals_t[giw] = etw
                        env.set(tw, etw)
                jw += 1
            jw = 0
            while jw < len(st.groups):
                infer_module_globals(m, st.groups[jw].kids, env)
                jw += 1
        elif k == "MATCH":
            jm: int = 0
            while jm < len(st.groups):
                infer_module_globals(m, st.groups[jm].kids, env)
                jm += 1
        elif k == "FOR":
            tgf: Node = grp(st, "target:")[0]
            if not for_target_ok(tgf):
                unsup("non-name for target")
            ftyf: str = IR_INT
            itf: Node = grp(st, "iter:")[0]
            is_rngf: bool = False
            if itf.kind == "CALL":
                rfkg: list[Node] = grp(itf, "func:")
                if len(rfkg) == 1 and rfkg[0].kind == "LEAF" and rfkg[0].head == "Name(range)":
                    is_rngf = True
            if not is_rngf:
                ityf: str = expr_type(m, env, itf)
                if ty_is_cls(m.imports, ityf) or pymodcls_is_ty(m.imports, ityf):
                    # Extract T only from raw __iter__ -> list[T] annotation, else unknown.
                    ftyf = "unknown"
                    rit: str = iter_ann_ret(m.imports, ityf, "__iter__")
                    if ty_is_list_ty(rit) == 1:
                        eit: str = container_elem_ty(m.imports, rit)
                        if eit != "":
                            ftyf = eit
                    elif generator_elem_ty(rit) != "":
                        # __iter__ returns generator[Y].
                        ftyf = generator_elem_ty(rit)
                    for_target_infer_globals(m, env, tgf, ftyf)
                    infer_module_globals(m, grp(st, "body:"), env)
                    i += 1
                    continue
                # Match infer_stmt FOR element types for module-level loops.
                etyf: str = container_elem_ty2(m.imports, ityf)
                if etyf != "":
                    ftyf = etyf
                elif ityf == IR_STR:
                    ftyf = IR_STR
                elif ityf == "bytes":
                    ftyf = IR_INT
                elif ty_is_tuple_ty(ityf) == 1:
                    # Variadic tuple[T, ...] iterates as T.
                    tvalf: str = tuple_iter_elem_ty(m.imports, ityf)
                    if tvalf == "":
                        unsup("for iterable type " + ityf)
                    ftyf = tvalf
                elif ty_is_dict_ty(ityf) or ty_is_set_ty(ityf):
                    ftyf = keyed_elem_ty(m.imports, ityf)
                elif ty_is_list_ty(ityf) == 1 and m.semantic.types.list_element(ityf) == "unknown":
                    ftyf = "unknown"
                elif generator_elem_ty(ityf) != "":
                    # Module-level generator loop yields Y from generator[Y].
                    ftyf = generator_elem_ty(ityf)
                elif ty_is_range_ty(ityf):
                    ftyf = IR_INT
                elif ityf == "unknown":
                    # Unknown iterable yields unknown elements.
                    ftyf = "unknown"
                elif ityf == "collections.deque":
                    ftyf = IR_INT  # Materialize deque as list[int] before iterating.
                elif ityf == IR_FILE:
                    # File iteration yields str lines.
                    ftyf = IR_STR
                else:
                    eci4: int = enum_cls_of_ty(m.imports, ityf)
                    if eci4 >= 0:
                        # Iterating an enum class yields member objects.
                        ftyf = m.imports.registry.items[eci4].name
                    else:
                        eci4m: int = pymodcls_enum_of_class_ty(m.imports, ityf)
                        if eci4m >= 0:
                            ftyf = m.imports.layouts[eci4m].ty
                        else:
                            unsup("for iterable type " + ityf)
            for_target_infer_globals(m, env, tgf, ftyf)
            infer_module_globals(m, grp(st, "body:"), env)
        i += 1

def setup_globals(m: IrMod, body: list[Node]) -> Env:
    names: list[str] = []
    hnames: list[str] = []
    scan_globals(m, body, names, hnames)
    i: int = 0
    while i < len(names):
        nm: str = names[i]
        pty: str = mod_glob_ty(m.imports, nm)
        if pty == "":
            pty = pymod_from_ty(m.imports, nm)
        if pty == "" and m.facts.language_gaps == 1 and nm == "dataclass":
            # lang_gaps dataclasses.dataclass binding type.
            pty = lg_func_ty()
        if pty != "":
            # Native from-import global type text (includes "=?" default markers).
            m.globals_n.append(nm)
            m.globals_t.append(pty)
            i += 1
            continue
        fi: int = fn_find(m, nm)
        if cls_find(m.imports, nm) >= 0:
            m.globals_n.append(nm)
            m.globals_t.append(nm)
        elif fi > 0:
            m.globals_n.append(nm)
            m.globals_t.append(fn_fty(m, fi))
        else:
            m.globals_n.append(nm)
            m.globals_t.append("")
        i += 1
    env: Env = Env()
    ann_scan_locals(body, env)
    # Fix module annotations before inference so local bindings cannot shadow them.
    for annotated_name in env.ann:
        m.annotated_globals.add(annotated_name)
    i = 0
    while i < len(names):
        gi: int = gfind(m, names[i])
        if m.globals_t[gi] != "":
            env.set(names[i], m.globals_t[gi])
        i += 1
    infer_module_globals(m, body, env)
    # Refine empty list global holes from use-site evidence.
    refine_empty_globals(m, env, body)
    if m.options.level >= 2:
        refine_receiver_lists(m, env, body)
    # Recheck whether module-level loop targets must revert to dynamic after refinement.
    for_fix_after_refine(m, body, env)
    # except-as bindings live in handler sub-scope, so module global slot stays unknown.
    i = 0
    while i < len(hnames):
        gi = gfind(m, hnames[i])
        if gi >= 0 and m.globals_t[gi] == "":
            m.globals_t[gi] = "unknown"
        i += 1
    # Store explicit union globals as unknown in IR while keeping the union text
    # in env for typing and domain checks.
    i = 0
    while i < len(names):
        gi = gfind(m, names[i])
        if m.globals_t[gi] != "" and m.globals_t[gi] != "unknown":
            if ty_union_domain(m.globals_t[gi]) == 1:
                m.globals_t[gi] = "unknown"
        i += 1
    i = 0
    while i < len(names):
        gi = gfind(m, names[i])
        if m.globals_t[gi] == "":
            unsup("cannot infer type of global " + names[i])
        i += 1
    return env

def quote_ir(s: str) -> str:
    out: str = chr(34)
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c == chr(34):
            out += "\\" + chr(34)
        elif c == "\\":
            out += "\\\\"
        elif c == chr(10):
            out += "\\n"
        elif c == chr(9):
            out += "\\t"
        else:
            out += c
        i += 1
    return out + chr(34)

def dump_ir(m: IrMod) -> str:
    lines: list[str] = []
    lines.append("; globals: " + str(len(m.globals_n)))
    i: int = 0
    while i < len(m.globals_n):
        lines.append("global g" + str(i) + " " + m.globals_n[i] + " : " + m.globals_t[i])
        i += 1
    i = 0
    while i < len(m.strings):
        # Quote pool entries by byte (bytes raw, str UTF-8); pub is byte len for
        # bytes and code-point count for str.
        lines.append("string #" + str(i) + " = " + quote_pool_str(m.strings[i]) + " (pub " +
                     str(pool_pub_len(m, i)) + ")")
        i += 1
    i = 0
    while i < len(m.facts.classes):
        cl: ClassLayout = m.facts.classes[i]
        vl: str = ""
        j: int = 0
        while j < len(cl.vtable):
            vl += " f" + str(cl.vtable[j])
            j += 1
        lines.append("class c" + str(i) + " " + cl.name + " (" + str(cl.field_count) +
                     " fields, vtable:" + vl + ")")
        i += 1
    lines.append("")
    fi: int = 0
    while fi < len(m.funcs):
        f: IrFn = m.funcs[fi]
        ptxt: str = ""
        i = 0
        while i < len(f.params):
            if i > 0:
                ptxt += ", "
            ptxt += "s" + str(f.params[i]) + ":" + f.param_ty[i]
            i += 1
        lines.append("func f" + str(fi) + " " + f.label + "(" + ptxt + ") -> " + f.ret + " {")
        stxt: str = "  slots:"
        i = 0
        while i < len(f.slot_ty):
            stxt += " s" + str(i) + "=" + f.slot_ty[i]
            i += 1
        lines.append(stxt)
        bi: int = 0
        while bi < len(f.blocks):
            b: BBlk = f.blocks[bi]
            lines.append("bb" + str(bi) + " (" + b.name + "):")
            ii: int = 0
            while ii < len(b.insts):
                r: Rec = b.insts[ii]
                line: str = "  " + r.text
                note: str = ""
                if r.dst >= 0 and r.typ != "":
                    note = r.typ
                if r.line > 0:
                    if note != "":
                        note += " @" + str(r.line)
                    else:
                        note = "@" + str(r.line)
                if note != "":
                    line += "  ; " + note
                lines.append(line)
                ii += 1
            bi += 1
        lines.append("}")
        lines.append("")
        fi += 1
    return chr(10).join(lines) + chr(10)

# Check use-after-del and missing returns before lowering to IR.

def cov_in_list(x: str, xs: list[str]) -> int:
    for i, item in enumerate(xs):
        if item == x:
            return i
    return -1

def cov_undel(xs: list[str], nm: str) -> None:
    i: int = 0
    while i < len(xs):
        if xs[i] == nm:
            xs.pop(i)
            return
        i += 1

def cov_copy_list(xs: list[str]) -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(xs):
        out.append(xs[i])
        i += 1
    return out

def cov_reads(n: Node, deleted: list[str]) -> None:
    # Report name error when reading a deleted name before rebinding.
    if n.kind == 'LEAF':
        if n.head[0:5] == 'Name(':
            nm: str = head_args(n.head)
            if cov_in_list(nm, deleted) >= 0:
                raise ValueError("name '" + nm + "' is not defined (deleted above)")
        return
    if n.kind == 'LAMBDA' or n.kind == 'LC' or n.kind == 'DCMP' or n.kind == 'SCGE':
        return
    i: int = 0
    while i < len(n.kids):
        cov_reads(n.kids[i], deleted)
        i += 1
    i = 0
    while i < len(n.groups):
        j: int = 0
        while j < len(n.groups[i].kids):
            cov_reads(n.groups[i].kids[j], deleted)
            j += 1
        i += 1

def cov_bind(n: Node, deleted: list[str]) -> None:
    # Rebinding revives a deleted name (declare semantics).
    if n.kind == 'LEAF' and n.head[0:5] == 'Name(':
        cov_undel(deleted, head_args(n.head))
        return
    if n.kind == 'SEQ' and (n.head == 'Tuple' or n.head == 'List'):
        i: int = 0
        while i < len(n.kids):
            cov_bind(n.kids[i], deleted)
            i += 1
        return
    if n.kind == 'BIN' and n.head == 'Starred':
        i = 0
        while i < len(n.kids):
            cov_bind(n.kids[i], deleted)
            i += 1

def cov_reads_group(n: Node, label: str, deleted: list[str]) -> None:
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == label:
            j: int = 0
            while j < len(n.groups[i].kids):
                cov_reads(n.groups[i].kids[j], deleted)
                j += 1
        i += 1

def cov_bind_group(n: Node, label: str, deleted: list[str]) -> None:
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == label:
            j: int = 0
            while j < len(n.groups[i].kids):
                cov_bind(n.groups[i].kids[j], deleted)
                j += 1
        i += 1

def cov_del_target(t: Node, deleted: list[str]) -> None:
    # del checks target reads first, then marks only Name targets deleted.
    if t.kind == 'LEAF' and t.head[0:5] == 'Name(':
        nm: str = head_args(t.head)
        if cov_in_list(nm, deleted) >= 0:
            raise ValueError("name '" + nm + "' is not defined (deleted above)")
        deleted.append(nm)
        return
    cov_reads(t, deleted)

def cov_block(stmts: list[Node], deleted: list[str]) -> None:
    # Nested blocks inherit deleted state and restore snapshot on exit, minus
    # names revived inside the block (conservative: avoids false positives).
    d2: list[str] = cov_copy_list(deleted)
    cov_stmts(stmts, d2)
    i: int = 0
    while i < len(deleted):
        if cov_in_list(deleted[i], d2) < 0:
            cov_undel(deleted, deleted[i])
        else:
            i += 1

def cov_stmts(stmts: list[Node], deleted: list[str]) -> None:
    i: int = 0
    while i < len(stmts):
        cov_stmt(stmts[i], deleted)
        i += 1

def cov_stmt(n: Node, deleted: list[str]) -> None:
    k: str = n.kind
    if k == 'LEAF':
        if n.head[0:11] == 'ImportFrom(':
            i: int = 0
            while i < len(n.labels):
                cov_undel(deleted, n.labels[i])
                i += 1
        return
    if k == 'BIN':
        h: str = n.head
        if h == 'Delete':
            i: int = 0
            while i < len(n.kids):
                cov_del_target(n.kids[i], deleted)
                i += 1
            return
        i = 0
        while i < len(n.kids):
            cov_reads(n.kids[i], deleted)
            i += 1
        return
    if k == 'LABELED':
        h = n.head
        if h == 'Assign':
            cov_reads_group(n, 'value:', deleted)
            cov_bind_group(n, 'target:', deleted)
            return
        if h == 'AnnAssign':
            cov_reads_group(n, 'value:', deleted)
            cov_bind_group(n, 'target:', deleted)
            return
        if h[0:9] == 'AugAssign':
            cov_reads_group(n, 'target:', deleted)
            cov_reads_group(n, 'value:', deleted)
            cov_bind_group(n, 'target:', deleted)
            return
        i = 0
        while i < len(n.kids):
            cov_reads(n.kids[i], deleted)
            i += 1
        return
    if k in ('IF', 'WHILE'):
        j: int = 0
        while j < len(n.groups):
            lab: str = n.groups[j].label
            if lab == 'branch(test):' or lab == 'cond:':
                x: int = 0
                while x < len(n.groups[j].kids):
                    cov_reads(n.groups[j].kids[x], deleted)
                    x += 1
            elif lab == 'body:' or lab == 'orelse:':
                cov_block(n.groups[j].kids, deleted)
            j += 1
        return
    if k == 'FOR':
        cov_reads_group(n, 'iter:', deleted)
        cov_bind_group(n, 'target:', deleted)
        j = 0
        while j < len(n.groups):
            if n.groups[j].label == 'body:' or n.groups[j].label == 'orelse:':
                cov_block(n.groups[j].kids, deleted)
            j += 1
        return
    if k == 'TRY':
        cov_block(grp(n, 'body:'), deleted)
        j = 0
        while j < len(n.groups):
            lab = n.groups[j].label
            if lab[0:7] == 'except ' and lab != 'finally:':
                # Handler body is a nested block; `as e` is scoped only to the handler.
                d2: list[str] = cov_copy_list(deleted)
                hn: str = lab[7:len(lab) - 1]
                if hn:
                    cov_undel(d2, hn)
                cov_stmts(n.groups[j].kids, d2)
                i: int = 0
                while i < len(deleted):
                    if cov_in_list(deleted[i], d2) < 0:
                        cov_undel(deleted, deleted[i])
                    else:
                        i += 1
            elif lab == 'finally:':
                cov_block(n.groups[j].kids, deleted)
            j += 1
        cov_block(n.elsebody, deleted)
        return
    if k == 'WITH':
        j = 0
        while j < len(n.kids):
            cov_reads(n.kids[j], deleted)
            j += 1
        # with evaluates contexts then assigns as-targets (reviving at function scope).
        i = 0
        while i < len(n.labels):
            cov_undel(deleted, n.labels[i])
            i += 1
        i = 0
        while i < len(n.groups):
            if n.groups[i].label == '':
                cov_block(n.groups[i].kids, deleted)
            i += 1
        return
    if k == 'MATCH':
        j = 0
        while j < len(n.kids):
            cov_reads(n.kids[j], deleted)
            j += 1
        i = 0
        while i < len(n.groups):
            cov_block(n.groups[i].kids, deleted)
            i += 1
        return
    if k == 'FUNCDEF':
        cov_undel(deleted, head_args(n.head))
        cov_func(n)
        return
    if k == 'CLASSDEF':
        cov_undel(deleted, head_args(n.head))
        cov_stmts(grp(n, 'body:'), [])
        return
    if k == 'STRUCTDEF':
        cov_undel(deleted, head_args(n.head))
        return

def cov_const_truthy(n: Node) -> bool:
    if n.kind != 'LEAF':
        return False
    h: str = n.head
    if not h.startswith('Constant('):
        return False
    inner: str = const_inner(h)
    if inner == 'True':
        return True
    if inner == 'False' or inner == 'None' or len(inner) == 0:
        return False
    c0: str = inner[0]
    if c0 == chr(34) or c0 == chr(39) or c0 == 'b':
        return False
    if inner.find('u64') >= 0 or inner.startswith('big '):
        return False
    if inner.find('.') >= 0 or inner.find('e') >= 0:
        fv: float = float(inner)
        return fv != 0.0
    iv: int = int(inner)
    return iv != 0

def cov_break_node(n: Node) -> bool:
    if n.kind == 'LEAF':
        return n.head == 'Break'
    if n.kind == 'WHILE' or n.kind == 'FOR':
        return False
    if n.kind == 'FUNCDEF' or n.kind == 'CLASSDEF' or n.kind == 'LAMBDA':
        return False
    i: int = 0
    while i < len(n.groups):
        j: int = 0
        while j < len(n.groups[i].kids):
            if cov_break_node(n.groups[i].kids[j]):
                return True
            j += 1
        i += 1
    return False

def cov_break_block(stmts: list[Node]) -> bool:
    i: int = 0
    while i < len(stmts):
        if cov_break_node(stmts[i]):
            return True
        i += 1
    return False

def cov_term_node(n: Node) -> int:
    k: str = n.kind
    if k == 'BIN':
        if n.head == 'Return' or n.head == 'Raise':
            return 1
        return 0
    if k == 'IF':
        orelse: list[Node] = maybe_grp(n, 'orelse:')
        if not orelse:
            return 0
        j: int = 0
        while j < len(n.groups):
            if n.groups[j].label == 'body:':
                if cov_term_block(n.groups[j].kids) == 0:
                    return 0
            j += 1
        return cov_term_block(orelse)
    if k == 'WHILE':
        conds: list[Node] = grp(n, 'cond:')
        if len(conds) != 1:
            return 0
        if not cov_const_truthy(conds[0]):
            return 0
        if cov_break_block(grp(n, 'body:')):
            return 0
        return 1
    if k == 'WITH':
        j = 0
        while j < len(n.groups):
            if n.groups[j].label == '':
                return cov_term_block(n.groups[j].kids)
            j += 1
        return 0
    if k == 'TRY':
        fb: list[Node] = maybe_grp(n, 'finally:')
        if len(fb) > 0 and cov_term_block(fb) == 1:
            return 1
        bodies: list[Node] = grp(n, 'body:')
        if cov_term_block(bodies) == 0:
            return 0
        nh: int = 0
        j = 0
        while j < len(n.groups):
            lab: str = n.groups[j].label
            if lab.startswith('except ') and lab != 'finally:':
                nh += 1
                if cov_term_block(n.groups[j].kids) == 0:
                    return 0
            j += 1
        if nh == 0:
            return 0
        return 1
    return 0

def cov_term_block(stmts: list[Node]) -> int:
    i: int = 0
    while i < len(stmts):
        if cov_term_node(stmts[i]) == 1:
            return 1
        i += 1
    return 0

def cov_hard_node(n: Node) -> bool:
    if n.kind == 'TRY' or n.kind == 'MATCH' or n.kind == 'FOR':
        return True
    if n.kind == 'FUNCDEF' or n.kind == 'CLASSDEF' or n.kind == 'LAMBDA':
        return False
    i: int = 0
    while i < len(n.groups):
        j: int = 0
        while j < len(n.groups[i].kids):
            if cov_hard_node(n.groups[i].kids[j]):
                return True
            j += 1
        i += 1
    return False

def cov_hard_block(stmts: list[Node]) -> bool:
    i: int = 0
    while i < len(stmts):
        if cov_hard_node(stmts[i]):
            return True
        i += 1
    return False

def cov_has_yield_node(n: Node) -> int:
    if n.kind == 'BIN':
        if n.head == 'Yield' or n.head == 'YieldFrom':
            return 1
    if n.kind == 'FUNCDEF' or n.kind == 'CLASSDEF' or n.kind == 'LAMBDA':
        return 0
    if n.kind == 'LC' or n.kind == 'DCMP' or n.kind == 'SCGE':
        return 0
    i: int = 0
    while i < len(n.kids):
        if cov_has_yield_node(n.kids[i]) == 1:
            return 1
        i += 1
    i = 0
    while i < len(n.groups):
        j: int = 0
        while j < len(n.groups[i].kids):
            if cov_has_yield_node(n.groups[i].kids[j]) == 1:
                return 1
            j += 1
        i += 1
    return 0

def cov_has_yield_block(stmts: list[Node]) -> int:
    i: int = 0
    while i < len(stmts):
        if cov_has_yield_node(stmts[i]) == 1:
            return 1
        i += 1
    return 0

def cov_stub_block(stmts: list[Node]) -> bool:
    i: int = 0
    while i < len(stmts):
        s: Node = stmts[i]
        if s.kind == 'LEAF' and s.head == 'Pass':
            i += 1
        elif s.kind == 'BIN' and s.head == 'ExprStmt' and len(s.kids) == 1 and s.kids[0].kind == 'LEAF' and s.kids[0].head[0:9] == 'Constant(':
            i += 1
        else:
            return False
    return True

def cov_ret_skip(ann: Node) -> bool:
    # 1 skips missing-return check (None return or unprovably non-None annotation).
    if ann.kind == 'LEAF':
        h: str = ann.head
        if h.startswith('Constant('):
            return True
        if h.startswith('Name('):
            nm: str = head_args(h)
            if nm in ('int', 'str', 'float', 'bool', 'big', 'u64', 'bytes'):
                return False
        return True
    if ann.kind == 'BIN' and ann.head == 'Subscript':
        return False
    return True

def cov_missing_return(n: Node, body: list[Node]) -> None:
    if n.head.find(' async') >= 0:
        return
    rets: list[Node] = maybe_grp(n, 'returns:')
    if len(rets) != 1:
        return
    if cov_ret_skip(rets[0]):
        return
    # Cheap statement-only checks before the recursive yield search.
    if cov_term_block(body) == 1:
        return
    if cov_stub_block(body):
        return
    if cov_hard_block(body):
        return
    if cov_has_yield_block(body) == 1:
        return
    nm: str = head_args(n.head)
    raise ValueError("'" + nm + "' may not return a value on all paths")

def cov_func(n: Node) -> None:
    body: list[Node] = grp(n, 'body:')
    cov_stmts(body, [])
    cov_missing_return(n, body)

def cov_precheck_module(mod: Node) -> None:
    # Pre-lowering fail-closed semantic check; does not mutate IR.
    if mod.kind == 'SEQ' and mod.head == 'Module':
        cov_stmts(mod.kids, [])

def lower_module_ir(mod: Node, srcpath: str) -> str:
    # Standalone oracle: use the same environment overrides as executable builds.
    options: LowerOptions = LowerOptions()
    lower_read_overrides(options)
    return dump_ir(lower_result(mod, srcpath, options))


def lower_result(mod: Node, srcpath: str, options: LowerOptions) -> IrMod:
    links: list[str] = []
    (m, env, f0) = lower_prepare_module(mod, srcpath, 0, links, ModuleIdentity(""), options, EmissionPolicy(False))
    lower_finish_module(m, env, f0, mod.kids)
    return m


def analyze_module(mod: Node, srcpath: str, program_tags: int, links: list[str],
                   identity: ModuleIdentity, options: LowerOptions, policy: EmissionPolicy) -> tuple[IrMod, Env]:
    if mod.kind != "SEQ" or mod.head != "Module":
        unsup("module AST shape")
    # Semantic precheck must run before emitting any IR.
    cov_precheck_module(mod)
    m: IrMod = IrMod(srcpath, identity)
    m.policy = policy
    m.options = options
    m.imports.options = options
    body: list[Node] = mod.kids
    # lang_gaps trigger check must precede prescan (dc_expand) and mod_scan.
    dynbig_scan_stmts(m, body)
    lg_setup(m, body, srcpath, program_tags)
    # Build value-struct layout tables before annotations/constructs/sizeof.
    struct_prescan(m.semantic.c_imports, body)
    cabi_scan_into(m.semantic.c_imports, options, body, srcpath, links)
    m.facts.has_callback = m.semantic.c_imports.has_callback
    mod_scan_imports(m.imports, body)
    pymod_scan_imports(m.imports, body, srcpath)
    prescan_classes(m, body)
    precompute_funcs(m, body)
    # Force re.Pattern.sub repl callback's first param to re.Match before
    # infer_missing_annot so hole filling does not overwrite it.
    natcls_sub_cb_param_scan(m, body)
    # Infer missing param/return annotations before finalizing module globals.
    infer_missing_annot(m, body)
    # Fill bare list param/return holes (no-op when none exist).
    fill_bare_list_holes(m, body)
    # Backfill container holes: params before locals so local inference can
    # use finalized callee parameter types as call-site evidence.
    gty_lh: Env = Env()
    inf_globals_narrow(m, body, gty_lh)
    infer_param_use_holes(m, gty_lh)
    infer_local_holes(m, body, gty_lh)
    reset_globals(m)
    # Sync call-site return snapshots and refine generator element types
    # after hole filling and before infer_validate.
    gen_finalize_y(m)
    # Fail closed on remaining unannotated/unsupported functions.
    infer_validate(m)
    env: Env = setup_globals(m, body)
    reserve_defaults(m, body)
    # Register decorator-rebound value types and class attr types before
    # lowering any function or method body.
    decor_rebound_ty_scan(m, env, body)
    fill_class_deco_tys(m, env)
    # Widen global/class-field slots from AugAssign before lowering.
    aug_prescan_module(m, body)
    m.semantic.functions.extend(m.fn_names)
    # Function bodies can read the module identity before entry code exists.
    gadd(m, "__name__", IR_STR)
    gadd(m, "__file__", IR_STR)
    # Entry scripts have __package__ == __spec__ == None.  Imported modules
    # always have a string package coordinate (empty for top-level modules).
    # Legacy canonical serializer omits these two metadata globals.
    if policy.module_metadata:
        package_ty: str = "str | None" if identity.entry == 1 else IR_STR
        gadd(m, "__package__", package_ty)
        if identity.entry == 1:
            gadd(m, "__spec__", IR_NONE)
    m.semantic.signatures_ready = True
    analyze_bodies(m)
    m.semantic.variables.extend(m.globals_n)
    return (m, env)


def lower_prepare_module(mod: Node, srcpath: str, program_tags: int, links: list[str],
                         identity: ModuleIdentity, options: LowerOptions,
                         policy: EmissionPolicy) -> tuple[IrMod, Env, IrFn]:
    # No entry instructions until binding, inference and decorator analysis finish.
    (m, env) = analyze_module(mod, srcpath, program_tags, links, identity, options, policy)
    # Module entry is __pa_main(int); imported modules use __pa_init(None).
    f0: IrFn = IrFn(0, m.identity.label, m.identity.return_type)
    m.funcs.append(f0)
    fn_new_block(f0, "entry")
    fn_switch(f0, 0)
    f0.fn_mark = fn_alloc(f0)  # fn_mark entry watermark vreg (%0)
    # Entry-only runtime lang_gaps gate, emitted before __name__/__file__ and user code.
    mod_lang_gaps_enable(m, f0)
    gi_name: int = gfind(m, "__name__")
    store_global(m, f0, gi_name, e_const_str(m, f0, intern_str(m, m.identity.runtime_name)))
    gi_file: int = gfind(m, "__file__")
    file_v: int = e_const_str(m, f0, intern_str(m, srcpath))
    if policy.module_metadata:
        # Normalize __file__ to an absolute path at runtime so compile-time
        # constants remain reproducible across build directories.
        file_v = e_call_rt(m, f0, "pa_os_path_abspath", IR_STR, [file_v])
        rc_temp_push_borrowed(m, f0, file_v)
    store_global(m, f0, gi_file, file_v)
    if policy.module_metadata:
        gi_package: int = gfind(m, "__package__")
        if identity.entry == 1:
            package_value: int = e_const_none(m, f0)
        else:
            package_name: str = pymod_package_name(m.identity.runtime_name, srcpath)
            package_value = e_const_str(m, f0, intern_str(m, package_name))
        store_global(m, f0, gi_package, package_value)
        if identity.entry == 1:
            gi_spec: int = gfind(m, "__spec__")
            store_global(m, f0, gi_spec, e_const_none(m, f0))
    return (m, env, f0)

# Capture semantic facts before local cleanup rewrites. Strings, generator
# descriptions and big integers already belong to IrMod. Only copy data
# that the next invocation of lower_prepare_module will clear or mutate.
def lower_capture_facts(m: IrMod) -> None:
    out: LoweringFacts = m.facts
    out.aliases = []
    out.imported_classes = []
    seen_classes: set[str] = set()
    for layout0 in m.imports.layouts:
        out.imported_classes.append(layout0.ty)
        if layout0.ty not in seen_classes:
            seen_classes.add(layout0.ty)
            out.aliases.append(layout0.ty)
    out.structs = []
    for record in m.semantic.c_imports.layouts:
        out.structs.append(record.name)
    for cl in m.imports.registry.items:
        layout: ClassLayout = ClassLayout(cl.name)
        layout.field_count = len(cl.fields)
        layout.field_tys = cl.field_tys[:]
        layout.own_fields = cl.own_fields[:]
        layout.own_field_tys = cl.own_field_tys[:]
        layout.pre_field_n = cl.pre_field_n
        layout.methods = cl.methods[:]
        if m.policy.dynamic_values:
            layout.method_kinds = cl.method_kinds[:]
            layout.method_slots = cl.method_slots[:]
        for sig in cl.method_meta:
            layout.method_meta.append(sig[:])
        for method in cl.method_defs:
            layout.factory.append(is_class_factory_method(method))
        layout.vtable = cl.vtable[:]
        layout.vtable_ext = cl.vtable_ext[:]
        for base in cl.ext_bases:
            layout.ext_bases.append(BaseSymbols(base.qual, pymodcls_vt_symbol(base.mod, base.cls),
                                                pymodcls_os_symbol(base.mod, base.cls)))
        layout.mro = cl.mro[:]
        layout.base_cid = cl.base_cid
        layout.dyn_meta = cl.dyn_meta
        layout.needs_dict = cl.needs_dict
        plain_dyn: bool = cl.dyn_meta == 0 and cl.needs_dict == 0
        if m.policy.dynamic_values:
            # Reserve dynamic slot and field-type bits in normal builds so importers
            # never alter compiled layouts; plain_class_fields still uses source evidence.
            layout.dyn_meta = 1
            layout.needs_dict = 1
        layout.slot_names = m.imports.registry.slots[:]
        layout.plain_base_free = cl.plain_base_free
        ok: int = 1
        if layout.plain_base_free != True:
            ok = 0
        if cl.base_cid != -1 or len(cl.bases) != 0 or cl.modcls_base != 0 or cl.modcls_base_ci >= 0:
            ok = 0
        if cl.is_exc != 0 or cl.is_enum != 0 or cl.rich != 0:
            ok = 0
        if layout.base_cid != -1 or len(layout.ext_bases) != 0:
            ok = 0
        cid_idx: int = len(out.classes)
        if len(layout.mro) != 1 or layout.mro[0] != cid_idx:
            ok = 0
        if layout.pre_field_n != 0 or plain_dyn != True:
            ok = 0
        if len(layout.methods) != 1 or layout.methods[0] != "__init__":
            ok = 0
        if len(layout.method_meta) != 1:
            ok = 0
        if len(cl.method_kinds) != 1 or cl.method_kinds[0] != 0:
            ok = 0
        jd: int = 0
        while jd < len(cl.method_deco_tys):
            if cl.method_deco_tys[jd] != "":
                ok = 0
            jd += 1
        if len(layout.factory) != 1 or layout.factory[0] != 0:
            ok = 0
        if len(layout.vtable) != 1 or layout.vtable[0] < 0:
            ok = 0
        if len(layout.vtable_ext) > len(layout.vtable):
            ok = 0
        jv: int = 0
        while jv < len(layout.vtable_ext):
            if layout.vtable_ext[jv] != "":
                ok = 0
            jv += 1
        if len(layout.slot_names) != 1 or layout.slot_names[0] != "__init__":
            ok = 0
        if layout.field_count <= 0 or len(layout.field_tys) != layout.field_count:
            ok = 0
        if len(layout.own_fields) != layout.field_count or len(layout.own_field_tys) != layout.field_count:
            ok = 0
        jf: int = 0
        while jf < len(layout.field_tys):
            ft: str = layout.field_tys[jf]
            if ft != "int" and ft != "bool" and ft != "float":
                ok = 0
            jf += 1
        if ok == 1:
            out.plain_class_fields.append(layout.field_tys[:])
        else:
            out.plain_class_fields.append([])
        out.classes.append(layout)
    for fn in m.funcs:
        out.handlers.append(fn.has_handlers)
        out.vreg_sizes.append(fn.nv)
        out.env_slots.append(fn.env_slot)
        out.cells.append(1 if len(fn.cells) > 0 else 0)
        out.frames.append(FrameFacts())
        out.gen_flags.append(0)
    for meta in m.gen_meta:
        resume: int = int(meta.split("|")[1])
        if resume >= 0 and resume < len(out.gen_flags):
            out.gen_flags[resume] = 1
        if resume + 1 >= 0 and resume + 1 < len(out.gen_flags):
            out.gen_flags[resume + 1] = 2


def lower_finish_module(m: IrMod, env: Env, f0: IrFn, body: list[Node]) -> None:
    gen_stmts(m, f0, env, body)
    ft_emit_wrappers(m)
    mi_install_all_thunks(m)  # Synthesize multiple-inheritance thunks after all classes/funcs lower.
    # Exit cleanup: release_slots always; shutdown/global release only in entry.
    mod_entry_tail(m, f0)
    lower_capture_facts(m)
    i: int = 0
    # -O2 post-lowering refinements (str_iadd_refine, list_suffix, borrow_opt);
    # skipped for coroutine functions (resume bodies only run release_slots).
    if m.options.level >= 2:
        i = 0
        while i < len(m.funcs):
            if m.funcs[i].is_coro == 0:
                str_iadd_refine_fn(m.funcs[i])
            i += 1
        # In-place unique-owner list suffix shrink (runs after str_iadd, before borrow;
        # -O2 only, skipped in canonical -O0 builds).
        if m.options.list_suffix:
            i = 0
            while i < len(m.funcs):
                list_suffix_refine_fn(m.imports, m.funcs[i])
                i += 1
        # Read-only borrow slot refinement (after str_iadd; removes inc/old-load/dec
        # pairs and exit decs, keeping clearing stores; non-PARAM roots fail closed).
        i = 0
        while i < len(m.funcs):
            borrow_readonly_slots_fn(m.imports, m.funcs[i])
            i += 1
    # Patch early-exit slot releases after borrow refinement.
    fixup_early_releases(m)
    # Unconditional devirtualization pass at module lowering end.
    devirt_irmod(m)
    # Frame flags depend on the final ownership and borrow refinements.
    lower_owned_facts(m)
    lower_frame_facts(m)

def lower_source_text(src: str, srcpath: str) -> str:
    mod: Node = parse_source(src)
    return lower_module_ir(mod, srcpath)
