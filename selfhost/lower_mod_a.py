# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_mod_a.py —— selfhost/lower_mod.py 尾段（R60 行限再切，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_mod.py → lower_mod_a.py → lower_mod2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def insert_fn_mark(f: IrFn, line: int) -> None:
    r0: Rec = Rec()
    r0.op = "call.rt"
    r0.text = vs(f.fn_mark) + " = call.rt pa_rc_mark()"
    r0.dst = f.fn_mark
    r0.typ = IR_INT
    r0.line = line
    f.blocks[0].insts.insert(0, r0)

def compile_method(m: IrMod, ci: Cls, j: int, fi: int) -> None:
    # 方法体：self 是第一个形参（类型=类名，借用），其余与顶层函数同口径。
    n: Node = ci.method_defs[j]
    label: str = ci.name + "_" + ci.methods[j] + "_" + str(fi)
    mret: str = ci.method_rets[j]
    if ci.methods[j] == "__iter__":
        # R50：未注解 __iter__ 的返回类型推断（stage0 typecheck join(rets)）——
        # 协议方法体 `return self` ⇒ 返回类自身；IR 的函数返回类型要一致。
        mret = cls_method_ret_inferred(ci, j)
    f: IrFn = IrFn(fi, label, mret)
    f.is_method = 1
    m.funcs.append(f)
    # R71 qdebt：同 compile_fn，接管 ctor 泄漏的 release 站点。
    consume_leaks(m, f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    entry_line: int = m.cur_line
    pn: list[str] = ci.method_pnames[j]
    pt: list[str] = ci.method_ptys[j]
    env: Env = Env()
    if len(pn) > 0 and is_class_factory_method(n) == 1:
        env.class_receiver = pn[0]
    i: int = 0
    while i < len(pn):
        s: int = fn_slot_new(f, pt[i])
        f.slot_names[s] = pn[i]
        f.params.append(s)
        f.param_ty.append(pt[i])
        env.set(pn[i], pt[i])
        env_ann_add(env, pn[i])
        i += 1
    body: list[Node] = grp(n, "body:")
    hn: list[str] = []
    hoist_collect(body, hn)
    gnames: list[str] = []
    collect_global_names(body, gnames)
    if len(gnames) > 0:
        hn2: list[str] = []
        ig: int = 0
        while ig < len(hn):
            isg: int = 0
            jg: int = 0
            while jg < len(gnames):
                if gnames[jg] == hn[ig]:
                    isg = 1
                jg += 1
            if isg == 0:
                hn2.append(hn[ig])
            ig += 1
        hn = hn2
    refine_empty_locals(m, env, body, gnames)
    infer_stmts(m, env, body)
    allnames: list[str] = []
    i = 0
    while i < len(pn):
        allnames.append(pn[i])
        i += 1
    i = 0
    while i < len(hn):
        j2: int = 0
        found: int = 0
        while j2 < len(allnames):
            if allnames[j2] == hn[i]:
                found = 1
            j2 += 1
        if found == 0:
            allnames.append(hn[i])
        i += 1
    order: list[str] = um_order(allnames)
    i = 0
    while i < len(order):
        nm2: str = order[i]
        is_param: int = 0
        j3: int = 0
        while j3 < len(pn):
            if pn[j3] == nm2:
                is_param = 1
            j3 += 1
        if is_param == 0:
            ty2: str = env.get(nm2)
            s2: int = fn_slot_new(f, ty2)
            f.slot_names[s2] = nm2
        i += 1
    f.fn_mark = fn_alloc(f)
    f.param_stored = param_stored_list(pn, pt, body)
    emit_param_prolog(m, f)
    gen_stmts(m, f, env, body)
    if not fn_term(f):
        if f.rc_pushes > 0 and f.fn_mark >= 0:
            rc_cleanup(m, f, f.fn_mark)
            f.fn_mark_used = 1
        record_early_site(m, f)
        release_heap_slots(m, f)
        e_return(m, f, -1)
    # stage0 的判据：函数结束时 rc_pushes>0 就保留入口 mark（erase_mark 只在
    # rc_pushes==0 时删）；提前 raise 的方法没有 fall-through cleanup，但 push
    # 过的临时值仍需要入口水位 mark。
    if f.fn_mark_used == 1 or (fn_term(f) == 1 and f.rc_pushes > 0):
        insert_fn_mark(f, entry_line)

# ── R60 cov-class：字段默认值 / 隐式字段遮蔽类属性 / 类体求值 ─────────────
def e_field_default_lit(m: IrMod, f: IrFn, node: Node) -> int:
    # 字面量默认值直接发射（stage0 const_literal：**不改 cur_line**，构造点/
    # ctor 的行号注释保持当前语句行）。
    inner: str = const_inner(node.head)
    if inner == "None":
        return e_const_none(m, f)
    if inner == "True":
        return e_const_bool(m, f, 1)
    if inner == "False":
        return e_const_bool(m, f, 0)
    if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
        return e_const_str(m, f, intern_str(m, decode_str_inner(inner[1:len(inner) - 1])))
    if node_has_label(node, "float") == 1:
        return e_const_float(m, f, float(node.ftext))
    if inner[0:4] == "big ":
        return e_const_big(m, f, big_norm_dec(inner[4:len(inner)]))
    if len(inner) > 3 and inner[len(inner) - 3:] == "u64":
        return e_const_int_ty(m, f, parse_u64_text(inner[0:len(inner) - 3]), "u64")
    return e_const_int(m, f, int(inner))

def gen_field_defaults(m: IrMod, f: IrFn, ci: Cls, obj: int, env: Env) -> None:
    # stage0 lower_construct / compile_ctor_wrapper：基类链 root→derived，按每个
    # 声明类的自有字段序打默认值。字面量默认值在构造点/ctor 重算（const 直接
    # 发射）；非字面量读声明类类体求值那份（__pyadamas$cbv$<Decl>$<field>）。
    chain: list[int] = []
    k: int = ci.cid
    while k >= 0:
        chain.append(k)
        k = CLASSES[k].base_cid
    i: int = len(chain) - 1
    while i >= 0:
        kc: Cls = CLASSES[chain[i]]
        j: int = 0
        while j < kc.own_field_n:
            if kc.own_defaults[j] == 1:
                fname: str = kc.fields[kc.pre_field_n + j]
                fty: str = kc.field_tys[kc.pre_field_n + j]
                fi: int = cls_field_find(ci, fname)
                if fi < 0:
                    unsup("field default layout mismatch: " + fname)
                node: Node = kc.own_default_nodes[j]
                v: int = -1
                lty: str = cls_lit_ty(node)
                if lty != "":
                    vt: str = lty
                    v = e_field_default_lit(m, f, node)
                    v = coerce(m, f, v, vt, fty)
                else:
                    gi: int = gfind(m, "__pyadamas$cbv$" + kc.name + "$" + fname)
                    if gi < 0:
                        unsup("field default global missing: " + kc.name + "." + fname)
                    v = e_load_global(m, f, gi, fty)
                store_field(m, f, fty, obj, 8 * (1 + fi), v, fty)
            j += 1
        i -= 1

def gen_shadow_fields(m: IrMod, f: IrFn, ci: Cls, obj: int) -> None:
    # 隐式字段遮蔽了同名类属性（方法里写 self.x = ...，x 是类属性）：构造时先
    # 把类属性当前值拷进字段（stage0 lower_construct 同口径；只在本模块构造点）。
    chain: list[int] = []
    k: int = ci.cid
    while k >= 0:
        chain.append(k)
        k = CLASSES[k].base_cid
    i: int = len(chain) - 1
    while i >= 0:
        kc: Cls = CLASSES[chain[i]]
        q: int = kc.pre_field_n + kc.own_field_n
        while q < len(kc.fields):
            fname: str = kc.fields[q]
            oi: int = cls_cattr_owner(ci, fname)
            if oi >= 0:
                fi: int = cls_field_find(ci, fname)
                fty: str = ci.field_tys[fi]
                cty: str = cls_cattr_ty(ci, fname)
                cv: int = cls_cattr_load(m, f, ci, fname)
                cv = coerce(m, f, cv, cty, fty)
                store_field(m, f, fty, obj, 8 * (1 + fi), cv, cty)
            q += 1
        i -= 1

def gen_class_body(m: IrMod, f: IrFn, env: Env, ci: Cls, n: Node) -> None:
    # 类体语句在类定义点求值（stage0 class_lower 的 class_body_vals/attrs 设计）：
    # 带标注赋值 = 字段默认值（存 cbv 全局）；无标注赋值 = 类属性（存 cattr 全局）。
    bs: list[Node] = grp(n, "body:")
    cb_reset(m)
    j: int = 0
    while j < len(bs):
        b: Node = bs[j]
        if b.kind == "FUNCDEF":
            j += 1
            continue
        if b.kind == "LEAF" and b.head == "Pass":
            j += 1
            continue
        if b.kind == "LABELED" and b.head == "ExprStmt" and len(b.kids) == 1:
            e0: Node = b.kids[0]
            if e0.kind == "LEAF" and cls_lit_ty(e0) == IR_STR:
                j += 1
                continue
            unsup("class body expression statement")
            j += 1
            continue
        if b.kind == "LABELED" and b.head == "AnnAssign":
            tgs: list[Node] = grp(b, "target:")
            vals: list[Node] = maybe_grp(b, "value:")
            if len(vals) == 0:
                j += 1
                continue
            nm: str = head_args(tgs[0].head)
            vt: str = expr_type(m, env, vals[0])
            v: int = gen_expr(m, f, env, vals[0])
            ai: int = cls_cattr_decl(ci, nm)
            if ai >= 0:
                cls_cattr_store(m, f, ci, nm, v, vt)
                cb_note_attr(m, nm, cls_cattr_global(m, ci, nm), ci.class_attr_tys[ai])
            else:
                gi2: int = gfind(m, "__pyadamas$cbv$" + ci.name + "$" + nm)
                if gi2 < 0:
                    unsup("field default global missing: " + ci.name + "." + nm)
                fty2: str = m.globals_t[gi2]
                cb_note_val(m, nm, v, vt)
                v = coerce(m, f, v, vt, fty2)
                store_global(m, f, gi2, v)
            j += 1
            continue
        if b.kind == "LABELED" and b.head == "Assign":
            tgs2: list[Node] = grp(b, "target:")
            vals2: list[Node] = grp(b, "value:")
            nm2: str = head_args(tgs2[0].head)
            # R60 cov-class：双下划线类变量（__slots__ 等）按模块级语句降级
            # （stage0 class_lower：不是类属性 -> L_.stmt(*s)，无语句 mark）。
            if (nm2[0:2] == "__" and len(nm2) > 3 and
                    nm2[len(nm2) - 2:len(nm2)] == "__" and nm2 != "__match_args__"):
                if gfind(m, nm2) < 0:
                    # stage0：类体里的模块级赋值在降级时按值类型建模块全局。
                    gadd(m, nm2, expr_type(m, env, vals2[0]))
                gen_stmt(m, f, env, b)
                j += 1
                continue
            vt2: str = expr_type(m, env, vals2[0])
            v2: int = gen_expr(m, f, env, vals2[0])
            cls_cattr_store(m, f, ci, nm2, v2, vt2)
            cb_note_attr(m, nm2, cls_cattr_global(m, ci, nm2),
                         ci.class_attr_tys[cls_cattr_decl(ci, nm2)])
            j += 1
            continue
        unsup("class body statement")
        j += 1
    cb_reset(m)


def compile_ctor(m: IrMod, fmain: IrFn, ci: Cls) -> None:
    # __pa_new_<C>：obj.new → 字段默认值 → vcall __init__ → 返回实例。
    fidx: int = len(m.funcs)
    fty: str = ""
    if len(ci.init_meta) > 0:
        # R63 T-COV B12：带默认值/仅关键字/*args/**kwargs 的 __init__ →
        # 全局类型文本带 =?/*/** 标记（stage0 call_sig 的 type_name 口径）。
        fty = meth_fty(ci.init_ptys, ci.init_meta, IR_NONE)
    else:
        fty = ty_func(ci.init_ptys, IR_NONE)
    f: IrFn = IrFn(fidx, "__pa_new_" + ci.name + "_" + str(fidx), ci.name)
    m.funcs.append(f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    entry_line: int = m.cur_line
    i: int = 0
    while i < len(ci.init_pnames):
        s: int = fn_slot_new(f, ci.init_ptys[i])
        f.slot_names[s] = ci.init_pnames[i]
        f.params.append(s)
        f.param_ty.append(ci.init_ptys[i])
        i += 1
    f.fn_mark = fn_alloc(f)
    # ctor 的形参只用于 obj.new/vcall，从不写槽 → 全按只读形参（空洞）。
    emit_param_prolog(m, f)
    obj: int = e_obj_new(m, f, ci)
    # R60 cov-class：字段默认值（基类链 root→derived 顺序；stage0
    # compile_ctor_wrapper 同口径）。字面量重算，非字面量读类体求值那份。
    gen_field_defaults(m, f, ci, obj, Env())
    args: list[int] = [obj]
    i = 0
    while i < len(f.params):
        args.append(e_load_slot(m, f, f.params[i], f.param_ty[i]))
        i += 1
    mi: int = cls_lk_find(ci, "__init__")
    if mi >= 0 and ci.init_slot >= 0:
        e_vcall(m, f, ci.init_slot, ci.lk_rets[mi], args)
    rc_temp_take(m, f, obj)
    if f.rc_pushes > 0 and f.fn_mark >= 0:
        rc_cleanup(m, f, f.fn_mark)
        f.fn_mark_used = 1
    # R71 qdebt：stage0 compile_ctor_wrapper 不 fixup → 站点泄漏给下一个函数。
    leak_early_site(f)
    release_heap_slots(m, f)
    e_return(m, f, obj)
    if f.fn_mark_used == 1:
        insert_fn_mark(f, entry_line)
    ci.ctor_fidx = fidx
    # 隐藏全局：__new 包装函数值 + 类对象槽（顺序：先 __new 后 __class）。
    ngi: int = gadd(m, "__pyadamas$new$" + ci.name, fty)
    fv: int = e_func_addr(m, fmain, fidx, fty)
    store_global(m, fmain, ngi, fv)
    # R60：类对象全局不在此处建（stage0 在类体求值之后才创建，隐藏全局顺序
    # 影响 IR 逐字节：类属性全局必须排在 __pyadamas$class$ 之前）。


def gen_classdef(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    nm: str = head_args(n.head)
    ci0: int = cls_find(nm)
    if ci0 < 0:
        unsup("class not prescanned: " + nm)
    ci: Cls = CLASSES[ci0]
    if ci.ctor_fidx >= 0:
        unsup("duplicate class definition: " + nm)
    if ci.is_exc == 1:
        # R55 cover2：平自定义异常类 = 只登记父子名（stage0 class_lower.cpp
        # 早退分支：无 vtable 实例布局、无类对象、无 ctor 包装）。
        ns: int = e_const_str(m, f, intern_str(m, ci.name))
        ps: int = e_const_str(m, f, intern_str(m, ci.exc_parent))
        e_call_rt_void(m, f, "pa_exc_register", [ns, ps])
        if ci.rich == 0:
            return
        # R57 R-COV：富异常继续走普通类布局（方法/vtable/类元数据）；不建 ctor
        # 包装与类对象单例（stage0 entry 模块且类值未使用时的形态）。
    # R55 cover2：单继承——vtable 先继承基类（基类 classdef 已先降级完），
    # 继承来的 __init__ 直接调用目标 = 声明类的实现。
    # R68 T-COV B05：多继承按 MRO 序合并各基类 vtable（槽按方法名全局分配，
    # MRO 前者胜；无 adjustor thunk —— 需要移位的形态在 prescan 已拒绝）。
    if len(ci.mro) > 1:
        mi_merge_vtable(ci)
    elif ci.base_cid >= 0:
        b: Cls = CLASSES[ci.base_cid]
        jb: int = 0
        while jb < len(b.vtable):
            ci.vtable[jb] = b.vtable[jb]
            jb += 1
    mi0: int = cls_lk_find(ci, "__init__")
    if mi0 >= 0:
        oi0: int = ci.lk_owner[mi0]
        if oi0 != ci.cid:
            ci.init_fidx = CLASSES[oi0].method_fidx[ci.lk_own[mi0]]
    # 1) 方法体（声明序编译；vtable 槽在编译时填充 → 决定后续 devirt 形态）。
    j: int = 0
    while j < ci.own_n:
        fi: int = len(m.funcs)
        if ci.method_gen[j] == 1:
            # R60：生成器方法 = resume（fi）+ 创建包装（fi+1）；vtable 槽指向包装。
            wfi2: int = compile_gen_method(m, ci, j, fi)
            ci.method_fidx[j] = wfi2
            ci.vtable[ci.method_slots[j]] = wfi2
        elif method_is_async(ci, j) == 1:
            # R59 B07：async 方法 = resume（fi）+ 创建包装（fi+1）；vtable 槽指向
            # 包装（stage0 class_lower：compile_function_body 返回 cidx=包装下标）。
            wfi: int = compile_async_method(m, ci, j, fi)
            ci.method_fidx[j] = wfi
            ci.vtable[ci.method_slots[j]] = wfi
        else:
            compile_method(m, ci, j, fi)
            ci.method_fidx[j] = fi
            ci.vtable[ci.method_slots[j]] = fi
            if ci.methods[j] == "__init__":
                ci.init_fidx = fi
                ci.init_slot = ci.method_slots[j]
        j += 1
    # R59 m4-parity：类方法运行期登记（stage0 lower/class_lower.cpp 0.951）：把本类
    # 声明的普通方法按「限定名.方法名 → 槽」写进运行期动态分派表；FileLike 类
    # （同时有 read+write 方法面）无条件登记，其余类在 lang_gaps 门控开时登记
    # （门控关时 asm 逐字节不变）。位置：方法体编译之后、ctor 包装之前。
    has_read: int = 0
    has_write: int = 0
    jr: int = 0
    while jr < ci.own_n:
        if ci.methods[jr] == "read":
            has_read = 1
        elif ci.methods[jr] == "write":
            has_write = 1
        jr += 1
    reg_lg: int = lg_on()
    if reg_lg == 0 and has_read == 1 and has_write == 1:
        reg_lg = 1
    if reg_lg == 1:
        jr = 0
        while jr < ci.own_n:
            ms: int = ci.method_slots[jr]
            if ms >= 0:
                qv: int = e_const_str(m, f, intern_str(m, ci.qual))
                mv: int = e_const_str(m, f, intern_str(m, ci.methods[jr]))
                sv: int = e_const_int(m, f, ms)
                e_call_rt_void(m, f, "pa_method_register", [qv, mv, sv])
            jr += 1
    if ci.rich == 1:
        # 富异常类没有 __pa_new 包装/类对象全局（raise 构造点直接 obj.new）。
        return
    # R60 cov-class：字段默认值的类体求值隐藏全局先登记（ctor 包装要读它们；
    # stage0 class_lower 的 0.579 预登记循环）。
    jd0: int = 0
    while jd0 < ci.own_field_n:
        if ci.own_defaults[jd0] == 1:
            gd: str = ("__pyadamas$cbv$" + ci.name + "$" +
                       ci.fields[ci.pre_field_n + jd0])
            gadd(m, gd, ci.field_tys[ci.pre_field_n + jd0])
        jd0 += 1
    # 2) ctor 包装（同时把 __new 函数值写进主函数当前帧）。
    compile_ctor(m, f, ci)
    # 2.5) 类体语句求值（stage0：ctor 之后、类对象创建之前）。
    gen_class_body(m, f, env, ci, n)
    # 3) 类对象注册（stage0 lower_classdef 尾段）。
    fty: str = ""
    if len(ci.init_meta) > 0:
        fty = meth_fty(ci.init_ptys, ci.init_meta, IR_NONE)
    else:
        fty = ty_func(ci.init_ptys, IR_NONE)
    ngi: int = gfind(m, "__pyadamas$new$" + ci.name)
    if ngi < 0:
        unsup("ctor global missing: " + ci.name)
    ctor: int = e_load_global(m, f, ngi, fty)
    vtable: int = fn_def(m, f, IR_INT, "class.addr c" + str(ci.cid))
    cidv: int = e_const_int(m, f, ci.cid)
    namev: int = e_const_str(m, f, intern_str(m, ci.qual))
    cty: str = "type[" + ci.name + "]"
    obj: int = e_call_rt(m, f, "pa_class_new", cty, [cidv, ctor, vtable, namev])
    rc_temp_push_borrowed(m, f, obj)
    # R60：类对象全局在类体求值之后创建（隐藏全局顺序 = stage0）。
    # R74 P0：有类装饰器时类对象先绑隐藏全局 __pyadamas$classdeco$C（stage0
    # bind_name_value(hidden) 口径；classdeco 全局先于 class 全局登记），装饰器链
    # 结果最后由 gen_class_decos 存 __pyadamas$class$C。
    gci: int = -1
    if len(ci.dec_nodes) > 0:
        gdi: int = gadd(m, "__pyadamas$classdeco$" + ci.name, "unknown")
        store_global_src(m, f, gdi, obj, cty)
    else:
        gadd(m, "__pyadamas$class$" + ci.name, cty)
        gci = gfind(m, "__pyadamas$class$" + ci.name)
        if gci < 0:
