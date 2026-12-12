# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_mod_a.py —— selfhost/lower_mod.py 尾段（R60 行限再切，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_mod.py → lower_mod_a.py → lower_mod2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
        unsup("class body statement")
        j += 1
    cb_reset(m)


def compile_ctor(m: IrMod, fmain: IrFn, ci: Cls) -> None:
    # __pa_new_<C>：obj.new → 字段默认值 → vcall __init__ → 返回实例。
    fidx: int = len(m.funcs)
    fty: str = ty_func(ci.init_ptys, IR_NONE)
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
    if ci.base_cid >= 0:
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
    fty: str = ty_func(ci.init_ptys, IR_NONE)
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
    gadd(m, "__pyadamas$class$" + ci.name, cty)
    gci: int = gfind(m, "__pyadamas$class$" + ci.name)
    if gci < 0:
