# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def print_cls_one_dunder(m: IrMod, f: IrFn, v: int, ci: Cls, nm: str) -> int:
    # Only allocated slots returning str can be used for printing.
    mi: int = cls_lk_find(ci, nm)
    if mi < 0:
        return -1
    slot: int = ci.lk_slots[mi]
    if slot < 0:
        return -1
    if ci.lk_rets[mi] != IR_STR:
        return -1
    res: int = e_vcall(m, f, slot, IR_STR, [v])
    rc_temp_push(m, f, res)
    return res


def print_cls_dunder_v(m: IrMod, f: IrFn, v: int, ty: str, prefer_repr: int) -> int:
    # prefer_repr=0 tries __str__ then __repr__; prefer_repr=1 uses __repr__ only.
    lci: int = cls_find(m.imports, ty)
    if lci < 0:
        pci: int = pymodcls_by_ty(m.imports, ty)
        if pci >= 0:
            if prefer_repr == 0:
                s1m: int = pymodcls_one_dunder(m, f, v, ty, "__str__")
                if s1m >= 0:
                    return s1m
            return pymodcls_one_dunder(m, f, v, ty, "__repr__")
        return -1
    ci: Cls = m.imports.registry.items[lci]
    if prefer_repr == 0:
        s1: int = print_cls_one_dunder(m, f, v, ci, "__str__")
        if s1 >= 0:
            return s1
    return print_cls_one_dunder(m, f, v, ci, "__repr__")


def print_cls_default_str(m: IrMod, f: IrFn, ty: str) -> int:
    lci: int = cls_find(m.imports, ty)
    nm: str = "object"
    if lci >= 0:
        nm = m.imports.registry.items[lci].name
    elif pymodcls_by_ty(m.imports, ty) >= 0:
        nm = ty
    return e_const_str(m, f, intern_str(m, "<" + nm + " object>"))


def builtin_type_repr(m: IrMod, f: IrFn, v: int) -> int:
    nm: int = e_mov(m, f, v, IR_STR)
    head: int = e_const_str(m, f, intern_str(m, "<class '"))
    tail: int = e_const_str(m, f, intern_str(m, "'>"))
    prefix: int = e_bin_ty(m, f, "add", IR_STR, head, nm)
    rc_temp_push(m, f, prefix)
    text: int = e_bin_ty(m, f, "add", IR_STR, prefix, tail)
    rc_temp_push(m, f, text)
    return text


def print_cls_str_v(m: IrMod, f: IrFn, v: int, ty: str, prefer_repr: int) -> int:
    eci: int = enum_cls_inst_of_ty(m.imports, ty)
    if eci >= 0:
        # Enum str is ClassName.member; repr is <ClassName.member: value>.
        if prefer_repr == 1:
            return enum_repr_of(m, f, m.imports.registry.items[eci], v)
        return enum_str_of(m, f, m.imports.registry.items[eci], v)
    s: int = print_cls_dunder_v(m, f, v, ty, prefer_repr)
    if s >= 0:
        return s
    return print_cls_default_str(m, f, ty)


def print_cls_ok(imports_ctx: PyImportContext, ty: str) -> bool:
    # User-class printing applies to non-exception classes in module CLASSES.
    if is_exc_ty_text(imports_ctx, ty):
        return False
    if cls_find(imports_ctx, ty) >= 0:
        return True
    if pymodcls_is_ty(imports_ctx, ty) and not pymodcls_is_exc_ty(imports_ctx, ty):
        return True
    return False


def print_separator(m: IrMod, f: IrFn, first: int, fslot: int, sep_slot: int) -> None:
    need: int = fn_new_block(f, "print.sep")
    done: int = fn_new_block(f, "print.item")
    flag: int = e_load_slot(m, f, first, IR_INT)
    e_branch(m, f, flag, done, need)
    fn_switch(f, need)
    if fslot >= 0:
        fw: int = e_load_slot(m, f, fslot, IR_FILE)
        if sep_slot >= 0:
            e_call_rt_void(m, f, "pa_file_write",
                           [fw, e_load_slot(m, f, sep_slot, IR_STR)])
        else:
            e_call_rt_void(m, f, "pa_file_write",
                           [fw, e_const_str(m, f, intern_str(m, " "))])
    elif sep_slot >= 0:
        e_call_rt_void(m, f, "pa_print_str", [e_load_slot(m, f, sep_slot, IR_STR)])
    else:
        e_call_rt_void(m, f, "pa_print_sep", [])
    e_jump(m, f, done)
    fn_switch(f, done)


# A print call evaluates all arguments before acquiring the output lock.
# An argument may be a borrowed element overwritten by a subsequent call.
def print_pin(m: IrMod, f: IrFn, v: int, ty: str) -> None:
    own: int = own_kind_of(m.imports, ty)
    if own == 1:
        rc_inc(m, f, v)
        rc_temp_push_borrowed(m, f, v)
    elif own == 2:
        rc_inc_unknown(m, f, v)
        rc_temp_push_unknown(m, f, v)

def print_starred(m: IrMod, f: IrFn, env: Env, arg: Node, first: int,
                  fslot: int, sep_slot: int) -> None:
    elem: list[str] = [""]
    seq: int = zip_seq_lower(m, f, env, arg, elem)
    emit_print_star(m, f, seq, elem[0], first, fslot, sep_slot)

def emit_print_star(m: IrMod, f: IrFn, seq: int, et: str, first: int,
                    fslot: int, sep_slot: int) -> None:
    size: int = e_len(m, f, seq)
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    test: int = fn_new_block(f, "print.more")
    item: int = fn_new_block(f, "print.star")
    done: int = fn_new_block(f, "print.after")
    e_jump(m, f, test)
    fn_switch(f, test)
    k: int = e_load_slot(m, f, idx, IR_INT)
    e_branch(m, f, e_cmp(m, f, "lt", k, size), item, done)
    fn_switch(f, item)
    print_separator(m, f, first, fslot, sep_slot)
    val: int = e_index_get(m, f, seq, k, et)
    if fslot >= 0:
        gen_print_val_file(m, f, val, et, fslot)
    else:
        gen_print_val(m, f, val, et)
    e_store_slot(m, f, first, e_const_int(m, f, 0))
    e_store_slot(m, f, idx, e_bin(m, f, "add", k, e_const_int(m, f, 1)))
    e_jump(m, f, test)
    fn_switch(f, done)


def print_filelike_ok(m: IrMod, fty: str) -> bool:
    # FileLike requires both read and write; module and user classes differ.
    if m.facts.language_gaps == 0:
        return False
    imports_ctx: PyImportContext = m.imports
    pci: int = pymodcls_by_ty(imports_ctx, fty)
    if pci >= 0:
        if pymodcls_method_row(imports_ctx, pci, "read") >= 0 and pymodcls_method_row(imports_ctx, pci, "write") >= 0:
            return True
        return False
    ci: int = cls_find(m.imports, fty)
    if ci >= 0:
        if cls_lk_find(m.imports.registry.items[ci], "read") >= 0 and cls_lk_find(m.imports.registry.items[ci], "write") >= 0:
            return True
    return False


def print_collect_keywords(m: IrMod, env: Env, n: Node, kw_sep: list[Node],
                           kw_end: list[Node], kw_flush: list[Node], kw_file: list[Node]) -> None:
    idx: int = 0
    while idx < len(n.groups):
        label: str = n.groups[idx].label
        if label.startswith("keyword ") and label != "args:":
            key: str = label[8:len(label) - 1]
            if key == "sep":
                kw_sep.append(n.groups[idx].kids[0])
            elif key == "end":
                kw_end.append(n.groups[idx].kids[0])
            elif key == "flush":
                kw_flush.append(n.groups[idx].kids[0])
            elif key == "file":
                kw_file.append(n.groups[idx].kids[0])
            else:
                unsup("print keyword argument " + key)
        idx += 1
    if len(kw_file) > 1 or len(kw_sep) > 1 or len(kw_end) > 1 or len(kw_flush) > 1:
        unsup("duplicate print keyword")
    # Non-str sep/end must fail at compile time (not only for file=).
    if len(kw_sep) > 0:
        st_sep: str = expr_type(m, env, kw_sep[0])
        if st_sep != IR_STR:
            unsup("print() 'sep' must be a string, got '" + st_sep + "'")
    if len(kw_end) > 0:
        st_end: str = expr_type(m, env, kw_end[0])
        if st_end != IR_STR:
            unsup("print() 'end' must be a string, got '" + st_end + "'")


def print_eval_args(m: IrMod, f: IrFn, env: Env, args: list[Node], keyword_count: int,
                    values: list[int], kinds: list[str]) -> None:
    pos: int = 0
    while pos < len(args):
        arg: Node = args[pos]
        if arg.kind == "BIN" and arg.head == "Starred" and len(arg.kids) == 1:
            elem_ty: list[str] = [""]
            seq: int = zip_seq_lower(m, f, env, arg.kids[0], elem_ty)
            # Expansion observes the elements now, not the list after later effects.
            snap: int = e_call_rt(m, f, "pa_list_copy", "list[" + elem_ty[0] + "]", [seq])
            rc_temp_push(m, f, snap)
            values.append(snap)
            kinds.append(elem_ty[0])
        else:
            val: int = gen_expr(m, f, env, arg)
            ty: str = expr_type(m, env, arg)
            if ty_is_list_ty(ty) == 1 and ty_is_tuple_ty(fn_vty(f, val)) == 1:
                ty = fn_vty(f, val)
            if len(args) > 1 or keyword_count > 0:
                print_pin(m, f, val, ty)
            values.append(val)
            kinds.append(ty)
        pos += 1


def print_file_slot(m: IrMod, f: IrFn, env: Env, kw_file: list[Node], file_v: int) -> int:
    fslot: int = -1
    if kw_file:
        fty: str = expr_type(m, env, kw_file[0])
        if fty != IR_FILE:
            if not print_filelike_ok(m, fty):
                unsup("print(file=...) only supports a file object, got " + fty)
        fv: int = file_v if m.policy.single_evaluation else gen_expr(m, f, env, kw_file[0])
        fslot = fn_slot_new(f, IR_FILE)
        store_tmp_slot(m, f, fslot, fv, IR_FILE)
    return fslot


def print_sep_slot(m: IrMod, f: IrFn, env: Env, kw_sep: list[Node], sep_v: int) -> int:
    sep_slot: int = -1
    if kw_sep:
        sv: int = sep_v if m.policy.single_evaluation else gen_expr(m, f, env, kw_sep[0])
        sep_slot = fn_slot_new(f, IR_STR)
        store_tmp_slot(m, f, sep_slot, sv, IR_STR)
    return sep_slot


def print_stdout_value(m: IrMod, f: IrFn, v: int, aty: str) -> None:
    if aty == IR_STR:
        e_call_rt_void(m, f, "pa_print_str", [v])
    elif aty == IR_INT:
        e_call_rt_void(m, f, "pa_print_i64", [v])
    elif is_fixed_wide_ty(aty) and aty != "u64":
        # Narrow integer slots are canonicalized and print directly as i64.
        e_call_rt_void(m, f, "pa_print_i64", [v])
    elif aty == IR_BOOL:
        e_call_rt_void(m, f, "pa_print_bool", [v])
    elif aty == IR_FLOAT:
        e_call_rt_void(m, f, "pa_print_f64", [v])
    elif aty == "u64":
        e_call_rt_void(m, f, "pa_print_u64", [v])
    elif aty == "big":
        bs: int = e_call_rt(m, f, "pa_big_str", IR_STR, [v])
        rc_temp_push(m, f, bs)
        e_call_rt_void(m, f, "pa_print_str", [bs])
    elif aty == "complex":
        cs: int = e_call_rt(m, f, "pa_complex_str", IR_STR, [v])
        rc_temp_push(m, f, cs)
        e_call_rt_void(m, f, "pa_print_str", [cs])
    elif ty_is_tuple_ty(aty) == 1 or ty_is_list_ty(aty) == 1:
        gen_print_seq(m, f, v, aty, ty_is_tuple_ty(aty))
    elif ty_is_dict_ty(aty):
        gen_print_dict(m, f, v, aty)
    elif ty_is_set_ty(aty):
        gen_print_set(m, f, v, aty)
    elif aty == "bytes":
        e_call_rt_void(m, f, "pa_print_bytes", [v])
    elif aty == "type":
        e_call_rt_void(m, f, "pa_print_str", [builtin_type_repr(m, f, v)])
    elif aty.startswith("type["):
        cs0: int = e_call_rt(m, f, "pa_class_repr", IR_STR, [v])
        rc_temp_push_borrowed(m, f, cs0)
        e_call_rt_void(m, f, "pa_print_str", [cs0])
    elif aty == "unknown" or aty == "re.Match" or ty_union_domain(aty) == 1 or ty_opt_inner(aty) == "unknown" or numeric_optional(m, aty):
        e_call_rt_void(m, f, "pa_print_any", [v])
    elif aty == IR_NONE:
        e_call_rt_void(m, f, "pa_print_none", [])
    elif is_exc_name(aty):
        es: int = e_call_rt(m, f, "pa_exc_value_str", IR_STR, [v])
        rc_temp_push(m, f, es)
        e_call_rt_void(m, f, "pa_print_str", [es])
    elif len(aty) > 7 and aty[len(aty) - 7:len(aty)] == " | None" and not is_exc_name(aty[0:len(aty) - 7]):
        in_ty0: str = aty[0:len(aty) - 7]
        some0: int = fn_new_block(f, "print.opt.some")
        none0: int = fn_new_block(f, "print.opt.none")
        oend0: int = fn_new_block(f, "print.opt.end")
        e_branch(m, f, v, some0, none0)
        fn_switch(f, some0)
        gen_print_val(m, f, v, in_ty0)
        e_jump(m, f, oend0)
        fn_switch(f, none0)
        e_call_rt_void(m, f, "pa_print_none", [])
        e_jump(m, f, oend0)
        fn_switch(f, oend0)
    elif aty == IR_EXC_OPT:
        some: int = fn_new_block(f, "print.opt.some")
        none: int = fn_new_block(f, "print.opt.none")
        oend: int = fn_new_block(f, "print.opt.end")
        e_branch(m, f, v, some, none)
        fn_switch(f, some)
        os_: int = e_call_rt(m, f, "pa_exc_value_str", IR_STR, [v])
        rc_temp_push(m, f, os_)
        e_call_rt_void(m, f, "pa_print_str", [os_])
        e_jump(m, f, oend)
        fn_switch(f, none)
        e_call_rt_void(m, f, "pa_print_none", [])
        e_jump(m, f, oend)
        fn_switch(f, oend)
    elif natcls_str_conv_fn(natcls_strip_opt(aty)) != "":
        nps: int = e_call_rt(m, f, natcls_str_conv_fn(natcls_strip_opt(aty)),
                            IR_STR, [v])
        rc_temp_push_borrowed(m, f, nps)
        e_call_rt_void(m, f, "pa_print_str", [nps])
    elif pymodcls_by_ty(m.imports, aty) >= 0:
        pci_p: int = pymodcls_by_ty(m.imports, aty)
        dunder_p: str = "__str__"
        if pymodcls_method_row(m.imports, pci_p, "__str__") < 0:
            dunder_p = "__repr__"
        psv: int = pymodcls_dunder_str_v(m, f, v, aty, dunder_p)
        e_call_rt_void(m, f, "pa_print_str", [psv])
    elif print_cls_ok(m.imports, aty):
        pcs: int = print_cls_str_v(m, f, v, aty, 0)
        e_call_rt_void(m, f, "pa_print_str", [pcs])
    else:
        unsup("print(" + aty + ")")


def print_emit_args(m: IrMod, f: IrFn, env: Env, args: list[Node], values: list[int],
                    kinds: list[str], fslot: int, sep_slot: int) -> None:
    first: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, first, e_const_int(m, f, 1))
    i: int = 0
    while i < len(args):
        if args[i].kind == "BIN" and args[i].head == "Starred" and len(args[i].kids) == 1:
            if not m.policy.single_evaluation:
                print_starred(m, f, env, args[i].kids[0], first, fslot, sep_slot)
            else:
                emit_print_star(m, f, values[i], kinds[i], first, fslot, sep_slot)
            i += 1
            continue
        print_separator(m, f, first, fslot, sep_slot)
        v: int = values[i] if m.policy.single_evaluation else gen_expr(m, f, env, args[i])
        aty: str = kinds[i] if m.policy.single_evaluation else expr_type(m, env, args[i])
        if fslot >= 0:
            gen_print_val_file(m, f, v, aty, fslot)
        else:
            print_stdout_value(m, f, v, aty)
        e_store_slot(m, f, first, e_const_int(m, f, 0))
        i += 1


def print_emit_end(m: IrMod, f: IrFn, env: Env, fslot: int, kw_end: list[Node], end_v: int) -> int:
    file_reg: int = -1
    if fslot >= 0:
        file_reg = e_load_slot(m, f, fslot, IR_FILE)
        if kw_end:
            if not m.policy.single_evaluation:
                end_v = gen_expr(m, f, env, kw_end[0])
            e_call_rt_void(m, f, "pa_file_write", [file_reg, end_v])
        else:
            e_call_rt_void(m, f, "pa_file_write",
                           [file_reg, e_const_str(m, f, intern_str(m, "\n"))])
    elif kw_end:
        ev: int = end_v if m.policy.single_evaluation else gen_expr(m, f, env, kw_end[0])
        e_call_rt_void(m, f, "pa_print_str", [ev])
    else:
        e_call_rt_void(m, f, "pa_print_end", [])
    return file_reg


def print_emit_flush(m: IrMod, f: IrFn, env: Env, fslot: int, file_reg: int,
                     kw_flush: list[Node], flush_v: int) -> None:
    if not kw_flush:
        return
    if not m.policy.single_evaluation:
        # Legacy canonical serialization keeps its exact instruction stream.
        gen_expr(m, f, env, kw_flush[0])
        if kw_flush[0].head == "Constant(False)":
            return
        if fslot >= 0:
            e_call_rt_void(m, f, "pa_file_flush", [file_reg])
        else:
            e_call_rt_void(m, f, "pa_print_flush", [])
        return
    h: str = kw_flush[0].head
    if h == "Constant(False)":
        return
    if flush_v < 0:
        return
    fty: str = expr_type(m, env, kw_flush[0])
    if fty == IR_NONE:
        return
    skip_flush: int = -1
    if h != "Constant(True)":
        cond: int = truth_val(m, f, env, flush_v, fty)
        do_flush: int = fn_new_block(f, "print.flush")
        skip_flush = fn_new_block(f, "print.flushed")
        e_branch(m, f, cond, do_flush, skip_flush)
        fn_switch(f, do_flush)
    if fslot >= 0:
        e_call_rt_void(m, f, "pa_file_flush", [file_reg])
    else:
        e_call_rt_void(m, f, "pa_print_flush", [])
    if skip_flush >= 0:
        e_jump(m, f, skip_flush)
        fn_switch(f, skip_flush)


def gen_print(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    kw_sep: list[Node] = []
    kw_end: list[Node] = []
    kw_flush: list[Node] = []
    kw_file: list[Node] = []
    print_collect_keywords(m, env, n, kw_sep, kw_end, kw_flush, kw_file)
    args: list[Node] = maybe_grp(n, "args:")
    values: list[int] = []
    kinds: list[str] = []
    file_v: int = -1
    sep_v: int = -1
    end_v: int = -1
    flush_v: int = -1

    # Normal mode evaluates all pos/kw args before locking; legacy keeps per-site eval.
    if m.policy.single_evaluation:
        keyword_count: int = len(kw_file) + len(kw_sep) + len(kw_end) + len(kw_flush)
        print_eval_args(m, f, env, args, keyword_count, values, kinds)
        for group in n.groups:
            if group.label[0:8] != "keyword ":
                continue
            key: str = group.label[8:len(group.label)-1]
            kv: int = gen_expr(m, f, env, group.kids[0])
            print_pin(m, f, kv, expr_type(m, env, group.kids[0]))
            if key == "file":
                file_v = kv
            elif key == "sep":
                sep_v = kv
            elif key == "end":
                end_v = kv
            elif key == "flush":
                flush_v = kv

    e_call_rt_void(m, f, "pa_print_lock", [])
    fslot: int = print_file_slot(m, f, env, kw_file, file_v)
    sep_slot: int = print_sep_slot(m, f, env, kw_sep, sep_v)
    print_emit_args(m, f, env, args, values, kinds, fslot, sep_slot)
    file_reg: int = print_emit_end(m, f, env, fslot, kw_end, end_v)
    print_emit_flush(m, f, env, fslot, file_reg, kw_flush, flush_v)
    e_call_rt_void(m, f, "pa_print_unlock", [])
    return e_const_none(m, f)


def print_elem_op(ety: str) -> str:
    if ety == IR_STR:
        return "repr"
    if ety == IR_INT:
        return "i64"
    if is_fixed_wide_ty(ety) and ety != "u64":
        return "i64"
    if ety == IR_BOOL:
        return "bool"
    if ety == IR_FLOAT:
        return "f64"
    if ety == "u64":
        return "u64"
    if ety == "big":
        return "big"
    if ety == "unknown":
        return "any_repr"
    return ""


def gen_print_elem(m: IrMod, f: IrFn, ev: int, ety: str) -> None:
    if ety == "tuple[]":
        gen_print_seq(m, f, ev, "tuple[]", 1)
        return
    if len(ety) > 7 and ety[len(ety) - 7:len(ety)] == " | None":
        in_ty: str = ety[0:len(ety) - 7]
        if in_ty == "unknown" or numeric_optional(m, ety):
            e_call_rt_void(m, f, "pa_print_any", [ev])
            return
        some: int = fn_new_block(f, "print.opt.some")
        none: int = fn_new_block(f, "print.opt.none")
        oend: int = fn_new_block(f, "print.opt.end")
        e_branch(m, f, ev, some, none)
        fn_switch(f, some)
        gen_print_elem(m, f, ev, in_ty)
        e_jump(m, f, oend)
        fn_switch(f, none)
        e_call_rt_void(m, f, "pa_print_none", [])
        e_jump(m, f, oend)
        fn_switch(f, oend)
        return
    mode: str = print_elem_op(ety)
    if mode == "":
        if ty_is_list_ty(ety) == 1:
            gen_print_seq(m, f, ev, ety, 0)
            return
        if ty_is_tuple_ty(ety) == 1:
            gen_print_seq(m, f, ev, ety, 1)
            return
        if ty_is_dict_ty(ety):
            gen_print_dict(m, f, ev, ety)
            return
        if ty_is_set_ty(ety):
            gen_print_set(m, f, ev, ety)
            return
        if ety == IR_NONE:
            e_call_rt_void(m, f, "pa_print_none", [])
            return
        if ety == "bytes":
            e_call_rt_void(m, f, "pa_print_bytes", [ev])
            return
        if print_cls_ok(m.imports, ety):
            pce: int = print_cls_str_v(m, f, ev, ety, 1)
            e_call_rt_void(m, f, "pa_print_str", [pce])
            return
        if ety == "complex":
            pce2: int = e_call_rt(m, f, "pa_complex_str", IR_STR, [ev])
            rc_temp_push(m, f, pce2)
            e_call_rt_void(m, f, "pa_print_str", [pce2])
            return
    if mode == "repr":
        # Container printing uses element repr (strings are quoted).
        rs: int = e_call_rt(m, f, "pa_repr_str", IR_STR, [ev])
        rc_temp_push(m, f, rs)
        e_call_rt_void(m, f, "pa_print_str", [rs])
        return
    if mode == "i64":
        e_call_rt_void(m, f, "pa_print_i64", [ev])
        return
    if mode == "bool":
        e_call_rt_void(m, f, "pa_print_bool", [ev])
        return
    if mode == "f64":
        e_call_rt_void(m, f, "pa_print_f64", [ev])
        return
    if mode == "u64":
        e_call_rt_void(m, f, "pa_print_u64", [ev])
        return
    if mode == "big":
        bs: int = e_call_rt(m, f, "pa_big_str", IR_STR, [ev])
        rc_temp_push(m, f, bs)
        e_call_rt_void(m, f, "pa_print_str", [bs])
        return
    if mode == "any_repr":
        e_call_rt_void(m, f, "pa_print_any_repr", [ev])
        return
    unsup("print sequence element " + ety)


def print_elem_ok(imports_ctx: PyImportContext, ety: str) -> int:
    if len(ety) > 7 and ety[len(ety) - 7:len(ety)] == " | None":
        return print_elem_ok(imports_ctx, ety[0:len(ety) - 7])
    if ety == "tuple[]":
        return 1
    if print_elem_op(ety) != "":
        return 1
    if ty_is_list_ty(ety) == 1 or ty_is_tuple_ty(ety) == 1:
        return 1
    if ty_is_dict_ty(ety):
        return 1
    if ety == IR_NONE or ety == "bytes":
        return 1
    if print_cls_ok(imports_ctx, ety):
        return 1
    if ety == "complex":
        return 1
    return 0


def gen_print_val(m: IrMod, f: IrFn, v: int, aty: str) -> None:
    # Inner Optional value prints as top-level (strings unquoted).
    if aty == IR_STR:
        e_call_rt_void(m, f, "pa_print_str", [v])
        return
    if aty == IR_INT:
        e_call_rt_void(m, f, "pa_print_i64", [v])
        return
    if is_fixed_wide_ty(aty) and aty != "u64":
        e_call_rt_void(m, f, "pa_print_i64", [v])
        return
    if aty == IR_BOOL:
        e_call_rt_void(m, f, "pa_print_bool", [v])
        return
    if aty == IR_FLOAT:
        e_call_rt_void(m, f, "pa_print_f64", [v])
        return
    if aty == "unknown" or aty == "re.Match" or ty_union_domain(aty) == 1 or ty_opt_inner(aty) == "unknown" or numeric_optional(m, aty):
        e_call_rt_void(m, f, "pa_print_any", [v])
        return
    if aty == IR_NONE:
        e_call_rt_void(m, f, "pa_print_none", [])
        return
    if aty == "bytes":
        e_call_rt_void(m, f, "pa_print_bytes", [v])
        return
    if aty == "big":
        bs2: int = e_call_rt(m, f, "pa_big_str", IR_STR, [v])
        rc_temp_push(m, f, bs2)
        e_call_rt_void(m, f, "pa_print_str", [bs2])
        return
    if aty == "complex":
        cv2: int = e_call_rt(m, f, "pa_complex_str", IR_STR, [v])
        rc_temp_push(m, f, cv2)
        e_call_rt_void(m, f, "pa_print_str", [cv2])
        return
    if ty_is_tuple_ty(aty) == 1 or ty_is_list_ty(aty) == 1:
        gen_print_seq(m, f, v, aty, ty_is_tuple_ty(aty))
        return
    if ty_is_dict_ty(aty):
        gen_print_dict(m, f, v, aty)
        return
    if print_cls_ok(m.imports, aty):
        pcv: int = print_cls_str_v(m, f, v, aty, 0)
        e_call_rt_void(m, f, "pa_print_str", [pcv])
        return
    unsup("print(" + aty + ")")


def gen_print_dict(m: IrMod, f: IrFn, v: int, aty: str) -> None:
    # Keys and values use repr; unknown elements dispatch at runtime.
    ps: list[str] = ty_split_top(aty[5:len(aty) - 1])
    if len(ps) != 2:
        unsup("print(" + aty + ")")
    kt: str = ps[0]
    vt: str = ps[1]
    if kt == "unknown" or vt == "unknown":
        sun: int = e_call_rt(m, f, "pa_repr_dict_any", IR_STR, [v])
        rc_temp_push_borrowed(m, f, sun)
        e_call_rt_void(m, f, "pa_print_str", [sun])
        return
    e_call_rt_void(m, f, "pa_print_str", [e_const_str(m, f, intern_str(m, "{"))])
    keys: int = e_call_rt(m, f, "pa_dict_keys", "list[" + kt + "]", [v])
    rc_temp_push_borrowed(m, f, keys)
    vals: int = e_call_rt(m, f, "pa_dict_values", "list[" + vt + "]", [v])
    rc_temp_push_borrowed(m, f, vals)
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    nv: int = e_len(m, f, keys)
    cond: int = fn_new_block(f, "print.each.cond")
    bodyb: int = fn_new_block(f, "print.each.body")
    comma: int = fn_new_block(f, "print.each.comma")
    elem: int = fn_new_block(f, "print.each.elem")
    end: int = fn_new_block(f, "print.each.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    more_v: int = e_cmp(m, f, "lt", e_load_slot(m, f, idx, IR_INT), nv)
    e_branch(m, f, more_v, bodyb, end)
    fn_switch(f, bodyb)
    nz_v: int = e_cmp(m, f, "gt", e_load_slot(m, f, idx, IR_INT), e_const_int(m, f, 0))
    e_branch(m, f, nz_v, comma, elem)
    fn_switch(f, comma)
    e_call_rt_void(m, f, "pa_print_str", [e_const_str(m, f, intern_str(m, ", "))])
    e_jump(m, f, elem)
    fn_switch(f, elem)
    ev: int = e_index_get(m, f, keys, e_load_slot(m, f, idx, IR_INT), kt)
    iv: int = e_load_slot(m, f, idx, IR_INT)
    gen_print_elem(m, f, ev, kt)
    e_call_rt_void(m, f, "pa_print_str", [e_const_str(m, f, intern_str(m, ": "))])
    vv: int = e_index_get(m, f, vals, iv, vt)
    gen_print_elem(m, f, vv, vt)
    inc: int = e_bin(m, f, "add", e_load_slot(m, f, idx, IR_INT), e_const_int(m, f, 1))
    e_store_slot(m, f, idx, inc)
    e_jump(m, f, cond)
    fn_switch(f, end)
    e_call_rt_void(m, f, "pa_print_str", [e_const_str(m, f, intern_str(m, "}"))])

def gen_print_seq(m: IrMod, f: IrFn, v: int, aty: str, is_tuple: int) -> None:
    # Homogeneous sequences loop; heterogeneous fixed tuples unroll statically.
    ets: list[str] = []
    if is_tuple == 1:
        ets = m.semantic.types.tuple_elements(aty)
    else:
        ets = [m.semantic.types.list_element(aty)]
    variadic: bool = False
    empty_tuple: bool = False
    if is_tuple == 1 and len(ets) == 2 and ets[1] == "...":
        variadic = True
        ets = [ets[0]]
    if is_tuple == 1 and len(ets) == 0:
        empty_tuple = True
        ets = ["unknown"]
    if len(ets) == 0:
        unsup("print(" + aty + ")")
    ety: str = ets[0]
    hetero: bool = False
    j0: int = 1
    while j0 < len(ets):
        if ets[j0] != ety:
            hetero = True
        j0 += 1
    if is_tuple == 1 and hetero:
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, "("))])
        j1: int = 0
        while j1 < len(ets):
            if j1 > 0:
                e_call_rt_void(m, f, "pa_print_str",
                               [e_const_str(m, f, intern_str(m, ", "))])
            ety1: str = ets[j1]
            if print_elem_ok(m.imports, ety1) == 0:
                unsup("print sequence element " + ety1)
            ev1: int = e_index_get(m, f, v, e_const_int(m, f, j1), ety1)
            if ety1 == "unknown" and not m.policy.dynamic_values:
                # Legacy canonical serialization keeps old format; dynamic strings use repr.
                e_call_rt_void(m, f, "pa_print_any", [ev1])
            else:
                gen_print_elem(m, f, ev1, ety1)
            j1 += 1
        if len(ets) == 1:
            e_call_rt_void(m, f, "pa_print_str",
                           [e_const_str(m, f, intern_str(m, ","))])
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, ")"))])
        return
    if print_elem_ok(m.imports, ety) == 0:
        unsup("print sequence element " + ety)
    if is_tuple == 1:
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, "("))])
    else:
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, "["))])
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    nv: int = e_len(m, f, v)
    cond: int = fn_new_block(f, "print.each.cond")
    bodyb: int = fn_new_block(f, "print.each.body")
    comma: int = fn_new_block(f, "print.each.comma")
    elem: int = fn_new_block(f, "print.each.elem")
    end: int = fn_new_block(f, "print.each.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    more_v: int = e_cmp(m, f, "lt", e_load_slot(m, f, idx, IR_INT), nv)
    e_branch(m, f, more_v, bodyb, end)
    fn_switch(f, bodyb)
    nz_v: int = e_cmp(m, f, "gt", e_load_slot(m, f, idx, IR_INT),
                      e_const_int(m, f, 0))
    e_branch(m, f, nz_v, comma, elem)
    fn_switch(f, comma)
    e_call_rt_void(m, f, "pa_print_str",
                   [e_const_str(m, f, intern_str(m, ", "))])
    e_jump(m, f, elem)
    fn_switch(f, elem)
    ev: int = e_index_get(m, f, v, e_load_slot(m, f, idx, IR_INT), ety)
    # Keep the callback arg load even when unused to preserve IR order.
    e_load_slot(m, f, idx, IR_INT)
    gen_print_elem(m, f, ev, ety)
    inc: int = e_bin(m, f, "add", e_load_slot(m, f, idx, IR_INT),
                     e_const_int(m, f, 1))
    e_store_slot(m, f, idx, inc)
    e_jump(m, f, cond)
    fn_switch(f, end)
    if is_tuple == 1 and variadic:
        # Variadic tuple runtime check appends "," when len == 1.
        lv: int = e_len(m, f, v)
        one: int = e_const_int(m, f, 1)
        eqv: int = e_cmp(m, f, "eq", lv, one)
        t1: int = fn_new_block(f, "print.tuple1")
        tend: int = fn_new_block(f, "print.tuple.end")
        e_branch(m, f, eqv, t1, tend)
        fn_switch(f, t1)
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, ","))])
        e_jump(m, f, tend)
        fn_switch(f, tend)
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, ")"))])
        return
    if is_tuple == 1 and len(ets) == 1 and not empty_tuple:
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, ","))])
    if is_tuple == 1:
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, ")"))])
    else:
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, "]"))])


# File output loads the file slot unconditionally and again in default branch;
# keep both loads. Unsupported types fail closed (never fall back to stdout).
def print_write_f(m: IrMod, f: IrFn, sv: int, fslot: int) -> None:
    e_call_rt_void(m, f, "pa_file_write",
                   [e_load_slot(m, f, fslot, IR_FILE), sv])


def print_const_f(m: IrMod, f: IrFn, s: str, fslot: int) -> None:
    print_write_f(m, f, e_const_str(m, f, intern_str(m, s)), fslot)


def gen_print_val_file(m: IrMod, f: IrFn, v: int, aty: str, fslot: int) -> None:
    e_load_slot(m, f, fslot, IR_FILE)
    if aty == IR_STR:
        print_write_f(m, f, v, fslot)
        return
    if aty == IR_INT or aty == IR_BOOL or aty == IR_FLOAT:
        cv: int = explicit_convert(m, f, v, aty, IR_STR)
        rc_temp_push(m, f, cv)
        print_write_f(m, f, cv, fslot)
        return
    if is_fixed_wide_ty(aty) and aty != "u64":
        cw: int = explicit_convert(m, f, v, aty, IR_STR)
        rc_temp_push(m, f, cw)
        print_write_f(m, f, cw, fslot)
        return
    if aty == "big":
        bs: int = e_call_rt(m, f, "pa_big_str", IR_STR, [v])
        rc_temp_push(m, f, bs)
        print_write_f(m, f, bs, fslot)
        return
    if aty == "complex":
        cs: int = e_call_rt(m, f, "pa_complex_str", IR_STR, [v])
        rc_temp_push(m, f, cs)
        print_write_f(m, f, cs, fslot)
        return
    if is_exc_name(aty):
        es: int = e_call_rt(m, f, "pa_exc_value_str", IR_STR, [v])
        rc_temp_push(m, f, es)
        print_write_f(m, f, es, fslot)
        return
    if aty == "unknown" or ty_union_domain(aty) == 1 or ty_opt_inner(aty) == "unknown" or numeric_optional(m, aty):
        us: int = e_call_rt(m, f, "pa_str_any", IR_STR, [v])
        rc_temp_push(m, f, us)
        print_write_f(m, f, us, fslot)
        return
    if ty_is_tuple_ty(aty) == 1 or ty_is_list_ty(aty) == 1:
        gen_print_seq_file(m, f, v, aty, ty_is_tuple_ty(aty), fslot)
        return
    if ty_is_dict_ty(aty):
        gen_print_dict_file(m, f, v, aty, fslot)
        return
    unsup("print(" + aty + ", file=...)")


def gen_print_elem_file(m: IrMod, f: IrFn, ev: int, ety: str, fslot: int) -> None:
    mode: str = print_elem_op(ety)
    if mode == "repr":
        rs: int = e_call_rt(m, f, "pa_repr_str", IR_STR, [ev])
        rc_temp_push(m, f, rs)
        print_write_f(m, f, rs, fslot)
        return
    if mode == "any_repr":
        rv: int = e_call_rt(m, f, "pa_repr_any", IR_STR, [ev])
        rc_temp_push(m, f, rv)
        print_write_f(m, f, rv, fslot)
        return
    gen_print_val_file(m, f, ev, ety, fslot)


def gen_print_dict_file(m: IrMod, f: IrFn, v: int, aty: str, fslot: int) -> None:
    ps: list[str] = ty_split_top(aty[5:len(aty) - 1])
    if len(ps) != 2:
        unsup("print(" + aty + ", file=...)")
    kt: str = ps[0]
    vt: str = ps[1]
    if kt == "unknown" or vt == "unknown":
        sun: int = e_call_rt(m, f, "pa_repr_dict_any", IR_STR, [v])
        rc_temp_push(m, f, sun)
        print_write_f(m, f, sun, fslot)
        return
    print_const_f(m, f, "{", fslot)
    keys: int = e_call_rt(m, f, "pa_dict_keys", "list[" + kt + "]", [v])
    rc_temp_push_borrowed(m, f, keys)
    vals: int = e_call_rt(m, f, "pa_dict_values", "list[" + vt + "]", [v])
    rc_temp_push_borrowed(m, f, vals)
    print_file_items(m, f, fslot, keys, kt, vals, vt)
    print_const_f(m, f, "}", fslot)


def print_file_items(m: IrMod, f: IrFn, fslot: int, items: int, ety: str,
                     values: int, vty: str) -> None:
    # Sequences and dicts share comma/index loop; values < 0 omits dict values.
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    nv: int = e_len(m, f, items)
    cond: int = fn_new_block(f, "print.each.cond")
    bodyb: int = fn_new_block(f, "print.each.body")
    comma: int = fn_new_block(f, "print.each.comma")
    elem: int = fn_new_block(f, "print.each.elem")
    end: int = fn_new_block(f, "print.each.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    more_v: int = e_cmp(m, f, "lt", e_load_slot(m, f, idx, IR_INT), nv)
    e_branch(m, f, more_v, bodyb, end)
    fn_switch(f, bodyb)
    nz_v: int = e_cmp(m, f, "gt", e_load_slot(m, f, idx, IR_INT), e_const_int(m, f, 0))
    e_branch(m, f, nz_v, comma, elem)
    fn_switch(f, comma)
    print_const_f(m, f, ", ", fslot)
    e_jump(m, f, elem)
    fn_switch(f, elem)
    ev: int = e_index_get(m, f, items, e_load_slot(m, f, idx, IR_INT), ety)
    iv: int = e_load_slot(m, f, idx, IR_INT)
    gen_print_elem_file(m, f, ev, ety, fslot)
    if values >= 0:
        print_const_f(m, f, ": ", fslot)
        vv: int = e_index_get(m, f, values, iv, vty)
        gen_print_elem_file(m, f, vv, vty, fslot)
    inc: int = e_bin(m, f, "add", e_load_slot(m, f, idx, IR_INT), e_const_int(m, f, 1))
    e_store_slot(m, f, idx, inc)
    e_jump(m, f, cond)
    fn_switch(f, end)


def gen_print_seq_file(m: IrMod, f: IrFn, v: int, aty: str, is_tuple: int,
                       fslot: int) -> None:
    ets: list[str] = []
    if is_tuple == 1:
        ets = m.semantic.types.tuple_elements(aty)
    else:
        ets = [m.semantic.types.list_element(aty)]
    variadic: bool = False
    empty_tuple: bool = False
    if is_tuple == 1 and len(ets) == 2 and ets[1] == "...":
        variadic = True
        ets = [ets[0]]
    if is_tuple == 1 and len(ets) == 0:
        empty_tuple = True
        ets = ["unknown"]
    if len(ets) == 0:
        unsup("print(" + aty + ", file=...)")
    ety: str = ets[0]
    hetero: bool = False
    j0: int = 1
    while j0 < len(ets):
        if ets[j0] != ety:
            hetero = True
        j0 += 1
    if is_tuple == 1 and hetero:
        print_const_f(m, f, "(", fslot)
        j1: int = 0
        while j1 < len(ets):
            if j1 > 0:
                print_const_f(m, f, ", ", fslot)
            ety1: str = ets[j1]
            ev1: int = e_index_get(m, f, v, e_const_int(m, f, j1), ety1)
            if ety1 == IR_STR:
                rs1: int = e_call_rt(m, f, "pa_repr_str", IR_STR, [ev1])
                rc_temp_push(m, f, rs1)
                print_write_f(m, f, rs1, fslot)
            elif ety1 == "unknown" and m.policy.dynamic_values:
                gen_print_elem_file(m, f, ev1, ety1, fslot)
            else:
                gen_print_val_file(m, f, ev1, ety1, fslot)
            j1 += 1
        if len(ets) == 1:
            print_const_f(m, f, ",", fslot)
        print_const_f(m, f, ")", fslot)
        return
    if print_elem_ok(m.imports, ety) == 0:
        unsup("print sequence element " + ety + ", file=...")
    if is_tuple == 1:
        print_const_f(m, f, "(", fslot)
    else:
        print_const_f(m, f, "[", fslot)
    print_file_items(m, f, fslot, v, ety, -1, "")
    if is_tuple == 1 and variadic:
        lv: int = e_len(m, f, v)
        one: int = e_const_int(m, f, 1)
        eqv: int = e_cmp(m, f, "eq", lv, one)
        t1: int = fn_new_block(f, "print.tuple1")
        tend: int = fn_new_block(f, "print.tuple.end")
        e_branch(m, f, eqv, t1, tend)
        fn_switch(f, t1)
        print_const_f(m, f, ",", fslot)
        e_jump(m, f, tend)
        fn_switch(f, tend)
        print_const_f(m, f, ")", fslot)
        return
    if is_tuple == 1 and len(ets) == 1 and not empty_tuple:
        print_const_f(m, f, ",", fslot)
    if is_tuple == 1:
        print_const_f(m, f, ")", fslot)
    else:
        print_const_f(m, f, "]", fslot)


def fmt_fn_for(ty: str) -> str:
    if ty == IR_INT:
        return "pa_fmt_i64"
    if ty == IR_BOOL:
        return "pa_fmt_bool"
    if ty == IR_STR:
        return "pa_fmt_str"
    if ty == IR_FLOAT:
        return "pa_fmt_f64"
    if ty == "u64":
        # Fixed-width u64 uses unsigned FmtU64.
        return "pa_fmt_u64"
    # 8/16/32-bit fixed-width ints are canonicalized in slots and format as i64;
    # big ints use pa_big_fmt.
    if ty in ("i8", "i16", "i32"):
        return "pa_fmt_i64"
    if ty in ("u8", "u16", "u32"):
        return "pa_fmt_i64"
    if ty == "big":
        return "pa_big_fmt"
    unsup("f-string format of " + ty)
    return ""


def template_member(ty: str, attr: str) -> list[str]:
    if ty == "tstring.template":
        if attr == "strings":
            return ["pa_template_strings", "list[str]"]
        if attr == "interpolations":
            return ["pa_template_interps", "list[tstring.interpolation]"]
        if attr == "values":
            return ["pa_template_values", "list[unknown]"]
    if ty == "tstring.interpolation":
        if attr == "expression":
            return ["pa_interp_expr", IR_STR]
        if attr == "value":
            return ["pa_interp_value", "unknown"]
        if attr == "conversion":
            return ["pa_interp_conv", IR_STR]
        if attr == "format_spec":
            return ["pa_interp_fmt", IR_STR]
    unsup("unsupported template attribute " + attr)
    return []


def template_list(m: IrMod, f: IrFn, items: list[int], ty: str) -> int:
    seq: int = e_call_rt(m, f, "pa_list_new", ty,
                         [e_const_int(m, f, len(items)), e_const_int(m, f, 1)])
    rc_temp_push(m, f, seq)
    for item in items:
        rc_inc(m, f, item)
        e_call_rt_void(m, f, "pa_list_append", [seq, item, e_const_int(m, f, 1)])
    return seq


def gen_template(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    texts: list[int] = []
    holes: list[int] = []
    literal: str = ""
    for part in n.kids:
        if part.kind == "LEAF":
            inner: str = const_inner(part.head)
            literal += decode_str_inner(inner[1:len(inner) - 1])
        elif part.kind == "FMT":
            texts.append(e_const_str(m, f, intern_str(m, literal)))
            literal = ""
            arg: Node = grp(part, "value:")[0]
            aty: str = expr_type(m, env, arg)
            # The interpolation ABI borrows its value. Do not pass temporary
            # heap results or use it to transport a raw floating point register.
            if aty != IR_INT and aty != IR_BOOL and not (aty == IR_STR and arg.kind == "LEAF"):
                unsup("template expression of type " + aty)
            value: int = gen_expr(m, f, env, arg)
            code: str = head_args(part.head)
            number: int = int(code[code.find("=") + 1:])
            conv: str = "" if number < 0 else chr(number)
            fmt: int = e_const_str(m, f, intern_str(m, ""))
            spec: list[Node] = maybe_grp(part, "format_spec:")
            if len(spec) == 1:
                fmt = gen_joined(m, f, env, spec[0])
            cv: int = e_const_str(m, f, intern_str(m, conv))
            text: int = e_const_str(m, f, intern_str(m, part.params))
            hole: int = e_call_rt(m, f, "pa_interp_new", "tstring.interpolation", [value, text, cv, fmt])
            rc_temp_push(m, f, hole)
            holes.append(hole)
        else:
            unsup("template component")
    texts.append(e_const_str(m, f, intern_str(m, literal)))
    raw: int = template_list(m, f, texts, "list[str]")
    args: int = template_list(m, f, holes, "list[tstring.interpolation]")
    result: int = e_call_rt(m, f, "pa_template_new", "tstring.template", [raw, args])
    rc_temp_push(m, f, result)
    return result
