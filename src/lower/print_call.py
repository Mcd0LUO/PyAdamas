# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_print.py —— R49：print/repr/容器打印降级（gen_print/print_elem/print_seq/dict）。
# 顺序契约：lower_expr.py → lower_op.py → lower_print.py → lower_op_method.py → lower_call.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def print_cls_one_dunder(m: IrMod, f: IrFn, v: int, ci: Cls, nm: str) -> int:
    # stage0 lower/expr_dunder.cpp dunder_str 的单方法探测（dunder_call 口径）：
    # 方法必须在继承展开表里、槽已分配、返回类型精确 str，否则视为「没有实现」
    #（调用点退回 class_default_str）。VCall 的堆返回进临时栈（def_heap 同口径）。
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
    # dunder_str(prefer_repr=0)：__str__ → __repr__；prefer_repr=1：只用 __repr__。
    lci: int = cls_find(ty)
    if lci < 0:
        # R88：纯 Python 模块类（decimal.Decimal 等）：__str__ → __repr__
        # 同口径（stage0 print_value 的 TyKind::Class 分支走 vcall）。
        pci: int = pymodcls_by_ty(ty)
        if pci >= 0:
            if prefer_repr == 0:
                s1m: int = pymodcls_one_dunder(m, f, v, ty, "__str__")
                if s1m >= 0:
                    return s1m
            return pymodcls_one_dunder(m, f, v, ty, "__repr__")
        return -1
    ci: Cls = CLASSES[lci]
    if prefer_repr == 0:
        s1: int = print_cls_one_dunder(m, f, v, ci, "__str__")
        if s1 >= 0:
            return s1
    return print_cls_one_dunder(m, f, v, ci, "__repr__")


def print_cls_default_str(m: IrMod, f: IrFn, ty: str) -> int:
    # stage0 class_default_str 的普通类分支：常量 "<Name object>"（interned）。
    lci: int = cls_find(ty)
    nm: str = "object"
    if lci >= 0:
        nm = CLASSES[lci].name
    elif pymodcls_by_ty(ty) >= 0:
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
    eci: int = enum_cls_inst_of_ty(ty)
    if eci >= 0:
        # R88：枚举成员的 str = `ClassName.member`；repr = `<ClassName.member: value>`
        #（stage0 expr_dunder.cpp 的 class_default_str / class_default_repr）。
        if prefer_repr == 1:
            return enum_repr_of(m, f, CLASSES[eci], v)
        return enum_str_of(m, f, CLASSES[eci], v)
    s: int = print_cls_dunder_v(m, f, v, ty, prefer_repr)
    if s >= 0:
        return s
    return print_cls_default_str(m, f, ty)


def print_cls_ok(ty: str) -> int:
    # 用户类打印面：非异常类（异常值走 is_exc_name / pymodcls 的异常分支），
    # 且类定义在本模块的 CLASSES 表里。
    if is_exc_ty_text(ty) == 1:
        return 0
    if cls_find(ty) >= 0:
        return 1
    # R88：纯 Python 模块类（decimal.Decimal 等）也是类实例，打印面与
    # 用户类同口径（stage0 print_value 的 TyKind::Class 分支）。
    if pymodcls_is_ty(ty) == 1 and pymodcls_is_exc_ty(ty) == 0:
        return 1
    return 0


def print_separator(m: IrMod, f: IrFn, first: int, fslot: int, sep_slot: int) -> None:
    need: int = fn_new_block(f, "print.sep")
    done: int = fn_new_block(f, "print.item")
    flag: int = e_load_slot(m, f, first, IR_INT)
    e_branch(m, f, flag, done, need)
    fn_switch(f, need)
    if fslot >= 0:
        # stage0 before_item 的 file 分支：先 load 文件槽，再写 sep（或默认空格）。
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
    own: int = own_kind_of(ty)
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


def print_filelike_ok(fty: str) -> int:
    # stage0 print_call.cpp 的 FileLike 判据：lang_gaps 下，带 read+write 方法面
    # 的类实例可作 print(file=...)。纯 Python 模块类（StringIO/BytesIO）走
    # pymodcls 方法表；用户类走 CLASSES 的 MRO 方法表。
    if lg_on() == 0:
        return 0
    pci: int = pymodcls_by_ty(fty)
    if pci >= 0:
        if pymodcls_method_row(pci, "read") >= 0 and pymodcls_method_row(pci, "write") >= 0:
            return 1
        return 0
    ci: int = cls_find(fty)
    if ci >= 0:
        if cls_lk_find(CLASSES[ci], "read") >= 0 and cls_lk_find(CLASSES[ci], "write") >= 0:
            return 1
    return 0


def gen_print(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Evaluate the call before dispatching output; never emit a partial prefix on argument failure.
    kw_sep: list[Node] = []
    kw_end: list[Node] = []
    kw_flush: list[Node] = []
    kw_file: list[Node] = []
    i2: int = 0
    while i2 < len(n.groups):
        lab2: str = n.groups[i2].label
        if lab2[0:8] == "keyword " and lab2 != "args:":
            kn2: str = lab2[8:len(lab2) - 1]
            if kn2 == "sep":
                kw_sep.append(n.groups[i2].kids[0])
            elif kn2 == "end":
                kw_end.append(n.groups[i2].kids[0])
            elif kn2 == "flush":
                kw_flush.append(n.groups[i2].kids[0])
            elif kn2 == "file":
                kw_file.append(n.groups[i2].kids[0])
            else:
                unsup("print keyword argument " + kn2)
        i2 += 1
    if len(kw_file) > 1 or len(kw_sep) > 1 or len(kw_end) > 1 or len(kw_flush) > 1:
        unsup("duplicate print keyword")
    if len(kw_file) > 0:
        if len(kw_sep) > 0 and expr_type(m, env, kw_sep[0]) != IR_STR:
            unsup("print file separator must be str")
        if len(kw_end) > 0 and expr_type(m, env, kw_end[0]) != IR_STR:
            unsup("print file end must be str")
    args: list[Node] = maybe_grp(n, "args:")
    values: list[int] = []
    kinds: list[str] = []
    file_v: int = -1
    sep_v: int = -1
    end_v: int = -1
    flush_v: int = -1
    if m.legacy_canonical == 0:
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
                if len(args) > 1 or len(kw_file) + len(kw_sep) + len(kw_end) + len(kw_flush) > 0:
                    print_pin(m, f, val, ty)
                values.append(val)
                kinds.append(ty)
            pos += 1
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
    # 只支持静态 file（open()/sys.stdout/stderr/stdin）。
    fslot: int = -1
    if len(kw_file) > 0:
        fty: str = expr_type(m, env, kw_file[0])
        if fty != IR_FILE:
            # P4（lang_gaps）stage0 print_call.cpp：file= 也收 FileLike（有
            # read+write 方法面的类实例，io.StringIO 等）；运行期 pa_file_write
            # 按值分派（rt_file.c 的 pa_fileinst_*）。门控关时保持原 fail-closed。
            if print_filelike_ok(fty) == 0:
                unsup("print(file=...) 只支持 file 对象，得到 " + fty)
        fv: int = file_v if m.legacy_canonical == 0 else gen_expr(m, f, env, kw_file[0])
        fslot = fn_slot_new(f, IR_FILE)
        store_tmp_slot(m, f, fslot, fv, IR_FILE)
    # Keyword expressions were evaluated in source order above.
    sep_slot: int = -1
    if len(kw_sep) > 0:
        sv: int = sep_v if m.legacy_canonical == 0 else gen_expr(m, f, env, kw_sep[0])
        sep_slot = fn_slot_new(f, IR_STR)
        store_tmp_slot(m, f, sep_slot, sv, IR_STR)
    first: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, first, e_const_int(m, f, 1))
    i: int = 0
    while i < len(args):
        if args[i].kind == "BIN" and args[i].head == "Starred" and len(args[i].kids) == 1:
            if m.legacy_canonical == 1:
                print_starred(m, f, env, args[i].kids[0], first, fslot, sep_slot)
            else:
                emit_print_star(m, f, values[i], kinds[i], first, fslot, sep_slot)
            i += 1
            continue
        print_separator(m, f, first, fslot, sep_slot)
        v: int = values[i] if m.legacy_canonical == 0 else gen_expr(m, f, env, args[i])
        aty: str = kinds[i] if m.legacy_canonical == 0 else expr_type(m, env, args[i])
        if fslot >= 0:
            # stage0 print_value_to_file 的完整分派（写文件，不写 stdout）。
            gen_print_val_file(m, f, v, aty, fslot)
            e_store_slot(m, f, first, e_const_int(m, f, 0))
            i += 1
            continue
        if aty == IR_STR:
            e_call_rt_void(m, f, "pa_print_str", [v])
        elif aty == IR_INT:
            e_call_rt_void(m, f, "pa_print_i64", [v])
        elif is_fixed_wide_ty(aty) == 1 and aty != "u64":
            # R63 B02：宽度 <64 的定宽整数按有符号 64 位打印（槽内恒为规范值）。
            e_call_rt_void(m, f, "pa_print_i64", [v])
        elif aty == IR_BOOL:
            e_call_rt_void(m, f, "pa_print_bool", [v])
        elif aty == IR_FLOAT:
            e_call_rt_void(m, f, "pa_print_f64", [v])
        elif aty == "u64":
            e_call_rt_void(m, f, "pa_print_u64", [v])
        elif aty == "big":
            # stage0 print_value：big → pa_big_str + push_temp + print_str。
            bs: int = e_call_rt(m, f, "pa_big_str", IR_STR, [v])
            rc_temp_push(m, f, bs)
            e_call_rt_void(m, f, "pa_print_str", [bs])
        elif aty == "complex":
            # R73 B17：stage0 print_value 的 Complex 分支（pa_complex_str）。
            cs: int = e_call_rt(m, f, "pa_complex_str", IR_STR, [v])
            rc_temp_push(m, f, cs)
            e_call_rt_void(m, f, "pa_print_str", [cs])
        elif ty_is_tuple_ty(aty) == 1 or ty_is_list_ty(aty) == 1:
            gen_print_seq(m, f, v, aty, ty_is_tuple_ty(aty))
        elif ty_is_dict_ty(aty) == 1:
            gen_print_dict(m, f, v, aty)
        elif ty_is_set_ty(aty) == 1:
            gen_print_set(m, f, v, aty)
        elif aty == "bytes":
            # stage0 print_value：bytes → pa_print_bytes(v)。
            e_call_rt_void(m, f, "pa_print_bytes", [v])
        elif aty == "type":
            e_call_rt_void(m, f, "pa_print_str", [builtin_type_repr(m, f, v)])
        elif aty[0:5] == "type[":
            # R71 B06：类对象打印 = pa_class_repr（stage0 print_value ClassObj 分支）。
            cs0: int = e_call_rt(m, f, "pa_class_repr", IR_STR, [v])
            rc_temp_push_borrowed(m, f, cs0)
            e_call_rt_void(m, f, "pa_print_str", [cs0])
        elif aty == "unknown" or aty == "re.Match" or ty_union_domain(aty) == 1:
            # R48：unknown 域动态打印（stage0 print_value 的 pa_print_any）。
            e_call_rt_void(m, f, "pa_print_any", [v])
        elif aty == IR_NONE:
            # stage0 print_value：None → pa_print_none()（无实参）。
            e_call_rt_void(m, f, "pa_print_none", [])
        elif is_exc_name(aty) == 1:
            # stage0 print_value：异常值 → pa_exc_value_str + push_temp + print_str。
            es: int = e_call_rt(m, f, "pa_exc_value_str", IR_STR, [v])
            rc_temp_push(m, f, es)
            e_call_rt_void(m, f, "pa_print_str", [es])
        elif len(aty) > 7 and aty[len(aty) - 7:len(aty)] == " | None" and is_exc_name(aty[0:len(aty) - 7]) == 0:
            # R60 T-COV B04：stage0 print_value 的通用 Optional 分支（itertools
            # zip_longest 的下标取值列）：有值按内层类型打印 / None 打 none。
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
            # R57 R-COV：stage0 print_value 的 Optional 分支（可选异常）：
            # branch v, some, none；some → ExcValueStr+push_temp+print_str，
            # none → pa_print_none；汇合块继续（first 标志复位在汇合后）。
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
            # R57 T-COV B04：原生类打印（datetime/timedelta 走 pa_*_str；Path 走
            # pa_path_str，stage0 print_value 的 convert_to 分支）。
            nps: int = e_call_rt(m, f, natcls_str_conv_fn(natcls_strip_opt(aty)),
                                IR_STR, [v])
            rc_temp_push_borrowed(m, f, nps)
            e_call_rt_void(m, f, "pa_print_str", [nps])
        elif pymodcls_by_ty(aty) >= 0:
            # R56 covunk：stage0 print_value 的类分支：vcall __str__ + push_temp。
            # 类未显式定义 __str__ 时沿继承链取 __repr__（CPython object.__str__
            # 即 repr 口径；stage0 的槽来自基类方法表）。
            pci_p: int = pymodcls_by_ty(aty)
            dunder_p: str = "__str__"
            if pymodcls_method_row(pci_p, "__str__") < 0:
                dunder_p = "__repr__"
            psv: int = pymodcls_dunder_str_v(m, f, v, aty, dunder_p)
            e_call_rt_void(m, f, "pa_print_str", [psv])
        elif print_cls_ok(aty) == 1:
            # R73 B17：stage0 print_value 的**用户类**分支（expr_dunder.cpp
            # dunder_str）：有 __str__/__repr__ 就 vcall，否则按 CPython 形状打
            # "<ClassName object>"（class_default_str）。此前统一 fail-closed。
            pcs: int = print_cls_str_v(m, f, v, aty, 0)
            e_call_rt_void(m, f, "pa_print_str", [pcs])
        else:
            unsup("print(" + aty + ")")
        e_store_slot(m, f, first, e_const_int(m, f, 0))
        i += 1
    # end 在参数全部输出后才求值（然后才是 flush 求值/调用）。
    fw2: int = -1
    if fslot >= 0:
        fw2 = e_load_slot(m, f, fslot, IR_FILE)
        if len(kw_end) > 0:
            if m.legacy_canonical == 1:
                end_v = gen_expr(m, f, env, kw_end[0])
            e_call_rt_void(m, f, "pa_file_write", [fw2, end_v])
        else:
            e_call_rt_void(m, f, "pa_file_write",
                           [fw2, e_const_str(m, f, intern_str(m, "\n"))])
    elif len(kw_end) > 0:
        ev: int = end_v if m.legacy_canonical == 0 else gen_expr(m, f, env, kw_end[0])
        e_call_rt_void(m, f, "pa_print_str", [ev])
    else:
        e_call_rt_void(m, f, "pa_print_end", [])
    if len(kw_flush) > 0:
        if m.legacy_canonical == 1:
            gen_expr(m, f, env, kw_flush[0])
        if kw_flush[0].head != "Constant(False)":
            skip_flush: int = -1
            if flush_v >= 0 and expr_type(m, env, kw_flush[0]) == IR_BOOL:
                do_flush: int = fn_new_block(f, "print.flush")
                skip_flush = fn_new_block(f, "print.flushed")
                e_branch(m, f, flush_v, do_flush, skip_flush)
                fn_switch(f, do_flush)
            if fslot >= 0:
                e_call_rt_void(m, f, "pa_file_flush", [fw2])
            else:
                e_call_rt_void(m, f, "pa_print_flush", [])
            if skip_flush >= 0:
                e_jump(m, f, skip_flush)
                fn_switch(f, skip_flush)
    e_call_rt_void(m, f, "pa_print_unlock", [])
    return e_const_none(m, f)




def print_elem_op(ety: str) -> str:
    # stage0 lower/print_seq.cpp print_elem：容器元素按 repr 语义打印。
    if ety == IR_STR:
        return "repr"
    if ety == IR_INT:
        return "i64"
    if is_fixed_wide_ty(ety) == 1 and ety != "u64":
        return "i64"
    if ety == IR_BOOL:
        return "bool"
    if ety == IR_FLOAT:
        return "f64"
    if ety == "u64":
        return "u64"
    if ety == "big":
        return "big"
    # R48 P0：unknown 元素域（空 list 的洞未细化，如 list[unknown]）按 repr 打印
    # （stage0 lower/print_seq.cpp print_elem 的 unknown 分支：pa_print_any_repr）。
    if ety == "unknown":
        return "any_repr"
    return ""


def gen_print_elem(m: IrMod, f: IrFn, ev: int, ety: str) -> None:
    # R60 T-COV B04：空 tuple 元素（itertools.product() → list[tuple[]]）。
    if ety == "tuple[]":
        gen_print_seq(m, f, ev, "tuple[]", 1)
        return
    # R60 T-COV B04：Optional 元素（zip_longest 的 "T | None"）：stage0
    # print_elem 的 Optional 分支（branch 值：有值按内层类型打印 / None 打 none）。
    if len(ety) > 7 and ety[len(ety) - 7:len(ety)] == " | None":
        in_ty: str = ety[0:len(ety) - 7]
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
        # R49：容器元素的递归 print_value（stage0 print_elem 的 else 分支：
        # list/tuple 元素走 print_seq 递归、None/bytes 有独立 rt 调用）。
        if ty_is_list_ty(ety) == 1:
            gen_print_seq(m, f, ev, ety, 0)
            return
        if ty_is_tuple_ty(ety) == 1:
            gen_print_seq(m, f, ev, ety, 1)
            return
        if ty_is_dict_ty(ety) == 1:
            gen_print_dict(m, f, ev, ety)
            return
        if ty_is_set_ty(ety) == 1:
            gen_print_set(m, f, ev, ety)
            return
        if ety == IR_NONE:
            e_call_rt_void(m, f, "pa_print_none", [])
            return
        if ety == "bytes":
            e_call_rt_void(m, f, "pa_print_bytes", [ev])
            return
        if print_cls_ok(ety) == 1:
            # R73 B17：stage0 print_elem 的类分支（repr 语义：只 __repr__，
            # 没有就走 class_default_str）。容器里放用户类实例（含异构容器）。
            pce: int = print_cls_str_v(m, f, ev, ety, 1)
            e_call_rt_void(m, f, "pa_print_str", [pce])
            return
        if ety == "complex":
            # R73 B17：容器元素里的 complex（stage0 print_elem → print_value 的
            # TyKind::Complex 分支）。
            pce2: int = e_call_rt(m, f, "pa_complex_str", IR_STR, [ev])
            rc_temp_push(m, f, pce2)
            e_call_rt_void(m, f, "pa_print_str", [pce2])
            return
    if mode == "repr":
        # CPython 打印容器用元素 repr：字符串带引号。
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


def print_elem_ok(ety: str) -> int:
    # 容器元素是否可打印：标量（print_elem_op）+ 嵌套容器 / None / bytes。
    # R60 T-COV B04：itertools 产出的 Optional 列（"T | None"）与空 tuple（tuple[]）。
    if len(ety) > 7 and ety[len(ety) - 7:len(ety)] == " | None":
        return print_elem_ok(ety[0:len(ety) - 7])
    if ety == "tuple[]":
        return 1
    if print_elem_op(ety) != "":
        return 1
    if ty_is_list_ty(ety) == 1 or ty_is_tuple_ty(ety) == 1:
        return 1
    if ty_is_dict_ty(ety) == 1:
        return 1
    if ety == IR_NONE or ety == "bytes":
        return 1
    if print_cls_ok(ety) == 1:
        return 1
    if ety == "complex":
        return 1
    return 0


def gen_print_val(m: IrMod, f: IrFn, v: int, aty: str) -> None:
    # R60 T-COV B04：print_value 的单值打印分派（Optional 内层复用；与 gen_print
    # 的标量/容器口径一致：str 顶层不加引号、容器走 print_seq/print_dict）。
    if aty == IR_STR:
        e_call_rt_void(m, f, "pa_print_str", [v])
        return
    if aty == IR_INT:
        e_call_rt_void(m, f, "pa_print_i64", [v])
        return
    if is_fixed_wide_ty(aty) == 1 and aty != "u64":
        e_call_rt_void(m, f, "pa_print_i64", [v])
        return
    if aty == IR_BOOL:
        e_call_rt_void(m, f, "pa_print_bool", [v])
        return
    if aty == IR_FLOAT:
        e_call_rt_void(m, f, "pa_print_f64", [v])
        return
    if aty == "unknown" or aty == "re.Match" or ty_union_domain(aty) == 1:
        e_call_rt_void(m, f, "pa_print_any", [v])
        return
    if aty == IR_NONE:
        e_call_rt_void(m, f, "pa_print_none", [])
        return
    if aty == "bytes":
        e_call_rt_void(m, f, "pa_print_bytes", [v])
        return
    if aty == "big":
        # R74 p0-c：Optional/容器内层的 big（print(Optional[big]) 的 some 分支，
        # stage0 print_value 的 Big → big_str + push_temp + print_str）。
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
    if ty_is_dict_ty(aty) == 1:
        gen_print_dict(m, f, v, aty)
        return
    if print_cls_ok(aty) == 1:
        # R73 B17：Optional 内层的用户类（stage0 print_value 递归，str 语义）。
        pcv: int = print_cls_str_v(m, f, v, aty, 0)
        e_call_rt_void(m, f, "pa_print_str", [pcv])
        return
    unsup("print(" + aty + ")")


def gen_print_dict(m: IrMod, f: IrFn, v: int, aty: str) -> None:
    # 复刻 stage0 lower/print_seq.cpp print_dict(-O0 IR)：{key: value, ...}。
    # 键/值都按 repr 语义；未知元素域走 pa_repr_dict_any（运行期探针分派）。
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
    # 复刻 stage0 lower/print_seq.cpp 的 print_seq(-O0 IR)：
    #   开括号 -> idx 槽 -> len -> cond/body/comma/elem/end 五块循环
    #   （body 内 idx>0 时打 ", "，elem 打元素 repr）-> 闭括号。
    # 只建模**元素同构**的 list/tuple（异构定长 tuple 的按常量下标展开路径
    # 未建模，fail-closed）。
    ets: list[str] = []
    if is_tuple == 1:
        ets = tuple_elem_tys(aty)
    else:
        ets = [list_inner_ty(aty)]
    variadic: int = 0
    empty_tuple: int = 0
    if is_tuple == 1 and len(ets) == 2 and ets[1] == "...":
        # stage0：变长 tuple[T, ...] 的打印按同构元素循环（不是定长展开）。
        variadic = 1
        ets = [ets[0]]
    if is_tuple == 1 and len(ets) == 0:
        # stage0：静态空 tuple 按 unknown 元素循环（0 次）+ 无单元素逗号。
        empty_tuple = 1
        ets = ["unknown"]
    if len(ets) == 0:
        unsup("print(" + aty + ")")
    ety: str = ets[0]
    hetero: int = 0
    j0: int = 1
    while j0 < len(ets):
        if ets[j0] != ety:
            hetero = 1
        j0 += 1
    if is_tuple == 1 and hetero == 1:
        # stage0 print_seq：异构定长 tuple 按常量下标展开，每个元素用自己
        # 的静态类型打印（loop 体只能承载单一静态类型）。
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, "("))])
        j1: int = 0
        while j1 < len(ets):
            if j1 > 0:
                e_call_rt_void(m, f, "pa_print_str",
                               [e_const_str(m, f, intern_str(m, ", "))])
            ety1: str = ets[j1]
            if print_elem_ok(ety1) == 0:
                unsup("print sequence element " + ety1)
            ev1: int = e_index_get(m, f, v, e_const_int(m, f, j1), ety1)
            if ety1 == "unknown":
                # stage0 异构定长 tuple 的展开走 print_value（不是容器元素的
                # print_elem）：unknown → pa_print_any（原样输出，不带 repr 引号）。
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
    if print_elem_ok(ety) == 0:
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
    # stage0 print_each 把 load_slot(idx) 作为回调第二实参求值（值未使用但
    # 指令必须发）——IR 逐字节要求这条 load。
    e_load_slot(m, f, idx, IR_INT)
    gen_print_elem(m, f, ev, ety)
    inc: int = e_bin(m, f, "add", e_load_slot(m, f, idx, IR_INT),
                     e_const_int(m, f, 1))
    e_store_slot(m, f, idx, inc)
    e_jump(m, f, cond)
    fn_switch(f, end)
    if is_tuple == 1 and variadic == 1:
        # stage0：变长 tuple 的运行时单元素逗号检查（len == 1 时补 ","）。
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
    if is_tuple == 1 and len(ets) == 1 and empty_tuple == 0:
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, ","))])
    if is_tuple == 1:
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, ")"))])
    else:
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, "]"))])


# ── R78：print(..., file=f) 的文件定向打印 ───────────────────────────────
# 逐条复刻 stage0 -O0 IR（lower/print.cpp print_value_to_file + print_seq.cpp
# 的 to_file 分支）。两条硬约束：
#   1) print_value_to_file 入口**无条件**发一次 load.slot（stage0 的
#      `VReg f = load_slot(print_file_slot_, t_file())`）；默认分支随后再 load
#      一次——两条 load 都必须在，逐字节对拍要求保留。
#   2) file 槽在 gen_print 里求值一次落临时槽（store_tmp_slot：file 是堆类型，
#      retain/读旧/写/dec 旧）。
# 未建模的类型（u64/None/bytes/set/natcls/pymodcls/type[...]/异常 Optional）
# 一律 unsup（fail-closed，绝不回落到 stdout 打印）。
def print_write_f(m: IrMod, f: IrFn, sv: int, fslot: int) -> None:
    # stage0：call_void(FileWrite, {load_slot(file_slot), s})（先 load 文件槽）。
    e_call_rt_void(m, f, "pa_file_write",
                   [e_load_slot(m, f, fslot, IR_FILE), sv])


def print_const_f(m: IrMod, f: IrFn, s: str, fslot: int) -> None:
    print_write_f(m, f, e_const_str(m, f, intern_str(m, s)), fslot)


def gen_print_val_file(m: IrMod, f: IrFn, v: int, aty: str, fslot: int) -> None:
    # stage0 print_value_to_file 的分派。
    e_load_slot(m, f, fslot, IR_FILE)
    if aty == IR_STR:
        print_write_f(m, f, v, fslot)
        return
    if aty == IR_INT or aty == IR_BOOL or aty == IR_FLOAT:
        # stage0 default → convert_to(v, ty, t_str())：标量走 convert 指令。
        cv: int = explicit_convert(m, f, v, aty, IR_STR)
        rc_temp_push(m, f, cv)
        print_write_f(m, f, cv, fslot)
        return
    if is_fixed_wide_ty(aty) == 1 and aty != "u64":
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
    if is_exc_name(aty) == 1:
        es: int = e_call_rt(m, f, "pa_exc_value_str", IR_STR, [v])
        rc_temp_push(m, f, es)
        print_write_f(m, f, es, fslot)
        return
    if aty == "unknown" or ty_union_domain(aty) == 1:
        # stage0 convert_to(unknown→str) = pa_str_any + push_temp。
        us: int = e_call_rt(m, f, "pa_str_any", IR_STR, [v])
        rc_temp_push(m, f, us)
        print_write_f(m, f, us, fslot)
        return
    # Optional / 用户类 / 原生类 / 类型对象 / set / None / bytes / u64 的 file 分支
    # 未建模：一律 fail-closed（unsup），绝不回落到 stdout。
    if ty_is_tuple_ty(aty) == 1 or ty_is_list_ty(aty) == 1:
        gen_print_seq_file(m, f, v, aty, ty_is_tuple_ty(aty), fslot)
        return
    if ty_is_dict_ty(aty) == 1:
        gen_print_dict_file(m, f, v, aty, fslot)
        return
    unsup("print(" + aty + ", file=...)")


def gen_print_elem_file(m: IrMod, f: IrFn, ev: int, ety: str, fslot: int) -> None:
    # stage0 print_elem(to_file=true)：str 走 ReprStr、unknown 走 ReprAny（都是
    # 元素 repr 语义），类实例只用 __repr__，其余递归 print_value_to_file。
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
    # stage0 print_dict(to_file=true)：键/值都按 repr 语义。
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
    # 序列与字典共用逗号和索引循环；values < 0 时没有字典值列。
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
    # stage0 print_seq(to_file=true)：入口 load 已由 print_value_to_file 发过。
    ets: list[str] = []
    if is_tuple == 1:
        ets = tuple_elem_tys(aty)
    else:
        ets = [list_inner_ty(aty)]
    variadic: int = 0
    empty_tuple: int = 0
    if is_tuple == 1 and len(ets) == 2 and ets[1] == "...":
        variadic = 1
        ets = [ets[0]]
    if is_tuple == 1 and len(ets) == 0:
        empty_tuple = 1
        ets = ["unknown"]
    if len(ets) == 0:
        unsup("print(" + aty + ", file=...)")
    ety: str = ets[0]
    hetero: int = 0
    j0: int = 1
    while j0 < len(ets):
        if ets[j0] != ety:
            hetero = 1
        j0 += 1
    if is_tuple == 1 and hetero == 1:
        print_const_f(m, f, "(", fslot)
        j1: int = 0
        while j1 < len(ets):
            if j1 > 0:
                print_const_f(m, f, ", ", fslot)
            ety1: str = ets[j1]
            ev1: int = e_index_get(m, f, v, e_const_int(m, f, j1), ety1)
            if ety1 == IR_STR:
                # stage0 异构 tuple：字符串元素直接 ReprStr + FileWrite。
                rs1: int = e_call_rt(m, f, "pa_repr_str", IR_STR, [ev1])
                rc_temp_push(m, f, rs1)
                print_write_f(m, f, rs1, fslot)
            else:
                # stage0：非字符串元素走 print_value_to_file（含入口 load）。
                gen_print_val_file(m, f, ev1, ety1, fslot)
            j1 += 1
        if len(ets) == 1:
            print_const_f(m, f, ",", fslot)
        print_const_f(m, f, ")", fslot)
        return
    if print_elem_ok(ety) == 0:
        unsup("print sequence element " + ety + ", file=...")
    if is_tuple == 1:
        print_const_f(m, f, "(", fslot)
    else:
        print_const_f(m, f, "[", fslot)
    print_file_items(m, f, fslot, v, ety, -1, "")
    if is_tuple == 1 and variadic == 1:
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
    if is_tuple == 1 and len(ets) == 1 and empty_tuple == 0:
        print_const_f(m, f, ",", fslot)
    if is_tuple == 1:
        print_const_f(m, f, ")", fslot)
    else:
        print_const_f(m, f, "]", fslot)

# ── str/int 方法调用（复刻 stage0 lower/method/method_str.cpp 的 -O0 IR）───
# pa_str_method(recv, op, a0, a1, a2)：操作码见 src/ir/ops.h 的 StrOp（序号必须
# 与 runtime/rt_obj.c 一致）。这里只覆盖「静态返回标量/str、无关键字实参」的方法。
