# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_mod_a.py —— selfhost/lower_mod.py 尾段（行限再切，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_mod.py → lower_mod_a.py → lower_mod2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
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
    CUR_PARAM0[0] = ci.name
    label: str = ci.name + "_" + ci.methods[j] + "_" + str(fi)
    mret: str = ci.method_rets[j]
    if ci.methods[j] == "__iter__":
        # 未注解 __iter__ 的返回类型推断（stage0 typecheck join(rets)）——
        # 协议方法体 `return self` ⇒ 返回类自身；IR 的函数返回类型要一致。
        mret = cls_method_ret_inferred(ci, j)
    f: IrFn = IrFn(fi, label, mret)
    f.is_method = 1
    state: list[int] = []
    if m.lower_count > 0:
        # Method entry marks inherit the preceding method’s final line.
        # Keep a class together; the enclosing class statement resets it.
        if cls_find(ci.name) % m.lower_count != m.lower_rank:
            lower_skip_fn(m, f)
            return
        state = lower_start_packet(m)
    elif len(m.packets) > fi and m.packets[fi] != "":
        lower_restore_body(m, f)
        return
    m.funcs.append(f)
    # qdebt：同 compile_fn，接管 ctor 泄漏的 release 站点。
    consume_leaks(m, f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    entry_line: int = m.cur_line
    pn: list[str] = ci.method_pnames[j]
    pt: list[str] = ci.method_ptys[j]
    f.pnames = pn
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
        if i < len(n.args_info) and n.args_info[i].kind == "vararg":
            f.vararg_slots.append(s)
        i += 1
    body: list[Node] = grp(n, "body:")
    hn: list[str] = []
    hoist_collect(body, hn)
    gnames: list[str] = []
    collect_global_names(body, gnames)
    if m.lower_count > 0 and len(gnames) != 0:
        unsup("parallel body declares globals")
    if gnames:
        hn2: list[str] = []
        ig: int = 0
        while ig < len(hn):
            isg: bool = False
            for gnames_item in gnames:
                if gnames_item == hn[ig]:
                    isg = True
            if not isg:
                hn2.append(hn[ig])
            ig += 1
        hn = hn2
    refine_empty_locals(m, env, body, gnames)
    infer_stmts(m, env, body)
    hoist_handler_cells(body, hn, env)
    for global_nm in gnames:
        if gfind(m, global_nm) < 0 and env.find(global_nm) >= 0:
            gty_new: str = env.get(global_nm)
            if gty_new != "" and gty_new != IR_NONE:
                gadd(m, global_nm, gty_new)
    allnames: list[str] = []
    i = 0
    while i < len(pn):
        allnames.append(pn[i])
        i += 1
    i = 0
    while i < len(hn):
        j2: int = 0
        found: bool = False
        while j2 < len(allnames):
            if allnames[j2] == hn[i]:
                found = True
            j2 += 1
        if not found:
            allnames.append(hn[i])
        i += 1
    compute_child_caps(m, env, allnames, body, f)
    prealloc_param_cells(f, pn)
    order: list[str] = um_order(allnames)
    i = 0
    while i < len(order):
        nm2: str = order[i]
        is_param: bool = False
        for item in pn:
            if item == nm2:
                is_param = True
        if not is_param:
            alloc_local_slot(env, f, nm2)
        i += 1
    f.fn_mark = fn_alloc(f)
    f.param_stored = param_stored_list(pn, pt, body)
    emit_param_prolog(m, f)
    emit_cells(m, f)
    gen_stmts(m, f, env, body)
    if not fn_term(f):
        if f.rc_pushes > 0 and f.fn_mark >= 0:
            rc_cleanup(m, f, f.fn_mark)
            f.fn_mark_used = 1
        record_early_site(m, f)
        release_heap_slots(m, f)
        if is_dyn_ty(f.ret) or ty_union_domain(f.ret) == 1:
            rv_imp: int = e_call_rt(m, f, "pa_dyn_none", "unknown", [])
            e_return(m, f, rv_imp)
        else:
            e_return(m, f, -1)
    # stage0 的判据：函数结束时 rc_pushes>0 就保留入口 mark（erase_mark 只在
    # rc_pushes==0 时删）；提前 raise 的方法没有 fall-through cleanup，但 push
    # 过的临时值仍需要入口水位 mark。
    if f.fn_mark_used == 1 or (fn_term(f) == 1 and f.rc_pushes > 0):
        insert_fn_mark(f, entry_line)
    guard_locals(m, f)
    if len(state) > 0:
        lower_end_packet(m, state)

# ── cov-class：字段默认值 / 隐式字段遮蔽类属性 / 类体求值 ─────────────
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
    if node_has_label(node, "float"):
        return e_const_float(m, f, float(node.ftext))
    if inner.startswith("big "):
        return e_const_big(m, f, big_norm_dec(inner[4:len(inner)]))
    if len(inner) > 3 and inner.endswith("u64"):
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


# ──自定义方法装饰器（mkind=9）的类定义点应用 ────────────────────
# 类体求值时从下到上真实调用装饰器链，结果存 __pa_cattr_<C>_<m>（类型在
# fill_class_deco_tys 里按装饰器返回类型链算出）；vtable 槽改指向一个转发
# trampoline：trampoline 按原方法签名收参，转去间接调用类属性里的包装函数。
# 这样普通调用/绑定方法/dunder 分派/构造器都沿用既有 vtable 路径，装饰器
# 的副作用与包装语义不被绕过（不是把方法体直接内联）。
def deco_cattr_name(ci: Cls, j: int) -> str:
    return "__pa_cattr_" + ci.name + "_" + ci.methods[j]


def deco_cattr_g(m: IrMod, ci: Cls, j: int) -> int:
    ty: str = ci.method_deco_tys[j]
    if ty == "":
        unsup("method decorator type not inferred: " + ci.name + "." + ci.methods[j])
    return gadd(m, deco_cattr_name(ci, j), ty)


def deco_ret_ty(m: IrMod, env: Env, dec: Node) -> str:
    # 装饰器表达式的值类型 = func(参数...) -> 包装后函数类型；应用结果类型是
    # 该函数类型的返回段（stage0 typecheck 的同一口径）。unknown 保持 unknown。
    dty: str = expr_type(m, env, dec)
    if dty == "unknown":
        return "unknown"
    parts: list[str] = ty_func_parts(dty)
    if len(parts) < 1:
        unsup("method decorator is not callable")
    return parts[len(parts) - 1]


def fill_class_deco_tys(m: IrMod, env: Env) -> None:
    # 在所有函数签名/全局类型定稿之后、任何方法体降级之前调用：算出每个自定义
    # 装饰器方法的最终类属性类型（方法体里引用它时类型必须已知）。
    ci: int = 0
    while ci < len(CLASSES):
        cl: Cls = CLASSES[ci]
        while len(cl.method_deco_tys) > 0:
            cl.method_deco_tys.pop()
        j: int = 0
        while j < len(cl.methods):
            cl.method_deco_tys.append("")
            j += 1
        j = 0
        while j < len(cl.methods):
            if j < len(cl.method_kinds) and cl.method_kinds[j] == METHOD_DECORATED:
                ty: str = ty_func(cl.method_ptys[j], cl.method_rets[j])
                decs: list[Node] = grp_all(cl.method_defs[j], "decorator:")
                if not decs:
                    unsup("custom method decorator chain empty")
                k: int = len(decs) - 1
                while k >= 0:
                    ty = deco_ret_ty(m, env, decs[k])
                    k -= 1
                cl.method_deco_tys[j] = ty
            j += 1
        ci += 1


def compile_deco_method_trampoline(m: IrMod, ci: Cls, j: int) -> int:
    # 转发函数：签名/形参类型与声明方法一致；调用 __pa_cattr_<C>_<m> 里的
    # 包装函数（首参仍是 self）。cattr 类型已知时按该签名 coerce 实参；类型
    # unknown 时按动态调用口径转发（float 形参未建模则 fail-closed）。
    idx: int = len(m.funcs)
    mn: str = ci.methods[j]
    dty: str = ci.method_deco_tys[j]
    pt: list[str] = ci.method_ptys[j]
    ret: str = ci.method_rets[j]
    parts: list[str] = []
    if dty != "unknown":
        parts = ty_func_parts(dty)
        if len(parts) != len(pt) + 1:
            unsup("decorated method signature mismatch: " + ci.name + "." + mn)
        ret = parts[len(parts) - 1]
    else:
        k0: int = 0
        while k0 < len(pt):
            if pt[k0] == IR_FLOAT:
                unsup("decorated method with float arg under unknown decorator: " + mn)
            k0 += 1
    # 名字必须保持 asm_data.ir_method_name_opt 的「Cls_method_数字」形状，
    # 否则类元数据会把 trampoline 的槽算成无名方法（vtable/method 数不匹配）。
    f: IrFn = IrFn(idx, ci.name + "_" + mn + "_" + str(idx), ret)
    m.funcs.append(f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    i: int = 0
    while i < len(pt):
        s: int = fn_slot_new(f, pt[i])
        f.params.append(s)
        f.param_ty.append(pt[i])
        f.slot_names[s] = ci.method_pnames[j][i]
        i += 1
    cg: int = deco_cattr_g(m, ci, j)
    callee: int = e_load_global(m, f, cg, dty)
    argv: list[int] = []
    i = 0
    while i < len(pt):
        av: int = e_load_slot(m, f, f.params[i], pt[i])
        if dty != "unknown":
            av = coerce(m, f, av, pt[i], parts[i])
        argv.append(av)
        i += 1
    if dty == "unknown":
        res: int = e_call_ind(m, f, callee, "unknown", argv)
    else:
        res = e_call_ind(m, f, callee, ret, argv)
    e_return(m, f, res)
    return idx


def gen_method_deco(m: IrMod, f: IrFn, env: Env, ci: Cls, j: int) -> None:
    # 类体求值点：原方法函数值 -> 从下到上应用装饰器链 -> 存 cattr 全局。
    mn: str = ci.methods[j]
    base: str = ty_func(ci.method_ptys[j], ci.method_rets[j])
    cur: str = "__pyadamas$deco$" + ci.name + "$" + mn
    g: int = gadd(m, cur, base)
    fv: int = e_func_addr(m, f, ci.method_fidx[j], base)
    store_global(m, f, g, fv)
    decs: list[Node] = grp_all(ci.method_defs[j], "decorator:")
    k: int = len(decs) - 1
    step: int = 0
    v: int = -1
    while k >= 0:
        arg: Node = mk_name(cur)
        call: Node = mk_call(decs[k], [arg])
        dty: str = expr_type(m, env, call)
        nxt: str = cur + "$" + str(step + 1)
        ng: int = gadd(m, nxt, dty)
        v = gen_expr(m, f, env, call)
        store_global(m, f, ng, v)
        cur = nxt
        k -= 1
        step += 1
    if v < 0:
        unsup("method decorator chain empty: " + ci.name + "." + mn)
    cty: str = ci.method_deco_tys[j]
    v = coerce(m, f, v, expr_type(m, env, mk_name(cur)), cty)
    cg: int = deco_cattr_g(m, ci, j)
    store_global(m, f, cg, v)



def cls_body_alias(ci: Cls, anm: str, aj: int) -> None:
    # 类体方法别名的第二个方法槽（CPython 的类体是顺序求值：def 当场绑定
    # 名字，别名只是同一个函数对象的第二个名字）。别名与源方法共享 def/签名/种类
    # 与 ABI 元信息；槽号独立分配，vtable 指向同一份实现（编译期复制实现体）。
    # 自定义装饰器链的结果在类体内是运行期值，别名暂不建模 → fail-closed。
    kd: int = ci.method_kinds[aj]
    if kd == 9:
        unsup("alias of custom-decorated method")
    ci.methods.append(anm)
    ci.method_defs.append(ci.method_defs[aj])
    ci.method_pnames.append(ci.method_pnames[aj])
    ci.method_ptys.append(ci.method_ptys[aj])
    ci.method_rets.append(ci.method_rets[aj])
    if kd == 3:
        ci.method_slots.append(slot_for("@get:" + anm))
    elif kd == 4:
        ci.method_slots.append(slot_for("@set:" + anm))
    elif kd == 5:
        ci.method_slots.append(slot_for("@del:" + anm))
    else:
        ci.method_slots.append(slot_for(anm))
    ci.method_fidx.append(-1)
    ci.method_meta.append(ci.method_meta[aj])
    ci.method_kinds.append(kd)
    ci.method_deco_tys.append("")
    ci.method_flags.append(MethodFlags(ci.method_flags[aj].is_generator, True))


def cls_alias_slot(ci: Cls, nm: str) -> bool:
    # 类体赋值目标是否是 prescan 建好的方法别名槽（类体求值点跳过该条 IR）。
    j0: int = cls_method_find(ci, nm)
    if j0 >= 0 and j0 < len(ci.method_flags) and ci.method_flags[j0].is_alias:
        return True
    return False

def gen_class_body(m: IrMod, f: IrFn, env: Env, ci: Cls, n: Node) -> None:
    # 类体语句在类定义点求值（stage0 class_lower 的 class_body_vals/attrs 设计）：
    # 带标注赋值 = 字段默认值（存 cbv 全局）；无标注赋值 = 类属性（存 cattr 全局）。
    bs: list[Node] = grp(n, "body:")
    cb_reset(m)
    j: int = 0
    while j < len(bs):
        b: Node = bs[j]
        if b.kind == "FUNCDEF":
            # 自定义装饰器方法在类体求值点真实应用装饰器链。
            mnf: str = head_args(b.head)
            jf: int = cls_method_find(ci, mnf)
            if jf >= 0 and b.line > 0:
                init_defaults(m, f, env, -b.line, b)
            if jf >= 0 and jf < len(ci.method_kinds) and ci.method_kinds[jf] == METHOD_DECORATED:
                gen_method_deco(m, f, env, ci, jf)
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
            if not vals:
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
            # 类体方法别名（prescan 已建成第二个方法槽）→ 求值点不发 IR。
            if cls_alias_slot(ci, nm2):
                j += 1
                continue
            # cov-class：双下划线类变量（__slots__ 等）按模块级语句降级
            # （stage0 class_lower：不是类属性 -> L_.stmt(*s)，无语句 mark）。
            if (nm2.startswith("__") and len(nm2) > 3 and
                    nm2[len(nm2) - 2:len(nm2)] == "__" and nm2 != "__match_args__"):
                if gfind(m, nm2) < 0:
                    # stage0：类体里的模块级赋值在降级时按值类型建模块全局。
                    gadd(m, nm2, expr_type(m, env, vals2[0]))
                gen_stmt(m, f, env, b)
                j += 1
                continue
            vt2: str = expr_type(m, env, vals2[0])
            v2: int = gen_expr(m, f, env, vals2[0])
            if ci.is_enum == 1:
                # 枚举成员的类体求值 = 构造成员对象（name/value 字段）
                # 并存进类属性全局（stage0 class_lower.cpp 的 is_enum 分支：
                # obj.new + 写 value/name 字段槽 + class_attr_store）。
                v2 = enum_member_build(m, f, ci, nm2)
                vt2 = ci.name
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
        # T-COV B12：带默认值/仅关键字/*args/**kwargs 的 __init__ →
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
    # cov-class：字段默认值（基类链 root→derived 顺序；stage0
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
    # qdebt：stage0 compile_ctor_wrapper 不 fixup → 站点泄漏给下一个函数。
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
    # 类对象全局不在此处建（stage0 在类体求值之后才创建，隐藏全局顺序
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
        # cover2：平自定义异常类 = 只登记父子名（stage0 class_lower.cpp
        # 早退分支：无 vtable 实例布局、无类对象、无 ctor 包装）。
        ns: int = e_const_str(m, f, intern_str(m, ci.name))
        ps: int = e_const_str(m, f, intern_str(m, ci.exc_parent))
        e_call_rt_void(m, f, "pa_exc_register", [ns, ps])
        if ci.rich == 0:
            return
        # R-COV：富异常继续走普通类布局（方法/vtable/类元数据）；不建 ctor
        # 包装与类对象单例（stage0 entry 模块且类值未使用时的形态）。
    # cover2：单继承——vtable 先继承基类（基类 classdef 已先降级完），
    # 继承来的 __init__ 直接调用目标 = 声明类的实现。
    # T-COV B05：多继承按 MRO 序合并各基类 vtable（槽按方法名全局分配，
    # MRO 前者胜；无 adjustor thunk —— 需要移位的形态在 prescan 已拒绝）。
    if len(ci.mro) > 1:
        mi_merge_vtable(ci)
    elif ci.base_cid >= 0:
        b: Cls = CLASSES[ci.base_cid]
        jb: int = 0
        while jb < len(b.vtable):
            ci.vtable[jb] = b.vtable[jb]
            jb += 1
    if ci.modcls_base_ci >= 0:
        # 导入基类的方法实现符号先填 ext 槽；本类覆盖稍后清空。
        pymodcls_fill_vtable(ci)
    mi0: int = cls_lk_find(ci, "__init__")
    if mi0 >= 0:
        oi0: int = ci.lk_owner[mi0]
        if oi0 >= 0 and oi0 != ci.cid:
            # 继承来的自定义装饰器 __init__ 必须走 vtable 槽（转发
            # trampoline），构造点不能直调原实现。
            if CLASSES[oi0].method_kinds[ci.lk_own[mi0]] == METHOD_DECORATED:
                ci.init_fidx = -1
            else:
                ci.init_fidx = CLASSES[oi0].method_fidx[ci.lk_own[mi0]]
    # 1) 方法体（声明序编译；vtable 槽在编译时填充 → 决定后续 devirt 形态）。
    j: int = 0
    while j < ci.own_n:
        fi: int = len(m.funcs)
        if ci.method_flags[j].is_generator:
            # 生成器方法 = resume（fi）+ 创建包装（fi+1）；vtable 槽指向包装。
            wfi2: int = compile_gen_method(m, ci, j, fi)
            ci.method_fidx[j] = wfi2
            if ci.method_kinds[j] == METHOD_DECORATED:
                ci.vtable[ci.method_slots[j]] = compile_deco_method_trampoline(m, ci, j)
            else:
                ci.vtable[ci.method_slots[j]] = wfi2
        elif method_is_async(ci, j):
            # B07：async 方法 = resume（fi）+ 创建包装（fi+1）；vtable 槽指向
            # 包装（stage0 class_lower：compile_function_body 返回 cidx=包装下标）。
            wfi: int = compile_async_method(m, ci, j, fi)
            ci.method_fidx[j] = wfi
            if ci.method_kinds[j] == METHOD_DECORATED:
                ci.vtable[ci.method_slots[j]] = compile_deco_method_trampoline(m, ci, j)
            else:
                ci.vtable[ci.method_slots[j]] = wfi
        else:
            compile_method(m, ci, j, fi)
            ci.method_fidx[j] = fi
            if ci.method_kinds[j] == METHOD_DECORATED:
                ci.vtable[ci.method_slots[j]] = compile_deco_method_trampoline(m, ci, j)
            else:
                ci.vtable[ci.method_slots[j]] = fi
            if ci.methods[j] == "__init__":
                # 装饰后的 __init__ 也必须走 vtable 槽（trampoline）；直调
                # 原实现会静默跳过装饰器（副作用与包装语义都丢失）。
                if ci.method_kinds[j] == METHOD_DECORATED:
                    ci.init_fidx = -1
                else:
                    ci.init_fidx = fi
                ci.init_slot = ci.method_slots[j]
        j += 1
    j = 0
    while j < ci.own_n:
        s0: int = ci.method_slots[j]
        if s0 >= 0 and s0 < len(ci.vtable_ext):
            ci.vtable_ext[s0] = ""
        j += 1
    # m4-parity：类方法运行期登记（stage0 cpp-final:src/lower/class_lower.cpp 0.951）：把本类
    # 声明的普通方法按「限定名.方法名 → 槽」写进运行期动态分派表；FileLike 类
    # （同时有 read+write 方法面）无条件登记，其余类在 lang_gaps 门控开时登记
    # （门控关时 asm 逐字节不变）。位置：方法体编译之后、ctor 包装之前。
    has_read: bool = False
    has_write: bool = False
    jr: int = 0
    while jr < ci.own_n:
        if ci.methods[jr] == "read":
            has_read = True
        elif ci.methods[jr] == "write":
            has_write = True
        jr += 1
    reg_lg: int = lg_on()
    if reg_lg == 0 and has_read and has_write:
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
    if ci.rich == 1 and m.identity.entry == 1:
        # 富异常类没有 __pa_new 包装/类对象全局（raise 构造点直接 obj.new）。
        return
    # cov-class：字段默认值的类体求值隐藏全局先登记（ctor 包装要读它们；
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
    if not ci.need_class_obj:
        return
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
    # 类对象全局在类体求值之后创建（隐藏全局顺序 = stage0）。
    # P0：有类装饰器时类对象先绑隐藏全局 __pyadamas$classdeco$C（stage0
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
            unsup("class global missing: " + ci.name)
        store_global(m, f, gci, obj)

# ── 模块级全局扫描（复刻 lower hoist_globals / scan_globals）──────────────
def scan_add_name(tg: Node, out: list[str]) -> None:
    scan_add_target(tg, out)

def scan_add_str(out: list[str], nm: str) -> None:
    # 网关：from-import 绑定名占模块级全局槽（stage0 hoist_globals 同口径）。
    for item in out:
        if item == nm:
            return
    out.append(nm)

def scan_globals(stmts: list[Node], out: list[str], hout: list[str]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        scan_add_name(st.groups[j].kids[0], out)
                    j += 1
            elif h == "AnnAssign" or h.startswith("AugAssign("):
                scan_add_name(grp(st, "target:")[0], out)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    scan_globals(st.groups[j].kids, out, hout)
                elif st.groups[j].label == "orelse:":
                    scan_globals(st.groups[j].kids, out, hout)
                j += 1
        elif k == "WHILE":
            scan_globals(grp(st, "body:"), out, hout)
            og: list[Node] = maybe_grp(st, "orelse:")
            if og:
                scan_globals(og, out, hout)
        elif k == "FOR":
            scan_add_name(grp(st, "target:")[0], out)
            scan_globals(grp(st, "body:"), out, hout)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if og2:
                scan_globals(og2, out, hout)
        elif k == "TRY":
            # stage0 lower hoist_globals：模块级 try 的 except-as 绑定名也占
            # 一个模块级全局槽（IR 类型 unknown），且其顺序在 try.body 的
            # 名字之后、orelse/finalbody 之前。handler 体同样扫。
            scan_globals(grp(st, "body:"), out, hout)
            j = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab.startswith("except "):
                    hn: str = strip_sp_l(lab[7:len(lab) - 1])
                    if hn != "":
                        scan_add_str(out, hn)
                        scan_add_str(hout, hn)
                    scan_globals(st.groups[j].kids, out, hout)
                j += 1
            scan_globals(st.elsebody, out, hout)
            fin: list[Node] = maybe_grp(st, "finally:")
            if fin:
                scan_globals(fin, out, hout)
        elif k == "WITH":
            # stage0：with ... as x 的目标名占模块级全局槽，然后扫 with.body。
            j = 0
            while j < len(st.labels):
                scan_add_str(out, st.labels[j])
                j += 1
            j = 0
            while j < len(st.groups):
                scan_globals(st.groups[j].kids, out, hout)
                j += 1
        elif k == "MATCH":
            j = 0
            while j < len(st.groups):
                scan_globals(st.groups[j].kids, out, hout)
                j += 1
        elif k == "FUNCDEF":
            nm: str = head_args(st.head)
            j2: int = 0
            while j2 < len(out):
                if out[j2] == nm:
                    break
                j2 += 1
            if j2 >= len(out):
                out.append(nm)
        elif k == "CLASSDEF":
            nmc: str = head_args(st.head)
            jc: int = 0
            foundc: bool = False
            while jc < len(out):
                if out[jc] == nmc:
                    foundc = True
                jc += 1
            if not foundc:
                out.append(nmc)
        elif k == "LEAF" and st.head[0:7] == "Import ":
            # 网关：native 模块 import 只是名字声明，不产生全局名
            # （stage0 IR 的 globals 表也只有 __name__/__file__/用户全局）。
            # 非 native 模块在 mod_scan_imports 里 fail-closed。
            pass
        elif k == "LEAF" and st.head[0:11] == "ImportFrom(":
            # 网关：可建模的 from-import 绑定名占模块级全局槽（stage0
            # hoist_globals 同口径）；未建模成员不进 globals，留给 gen_stmt
            # 在语句顺序处 fail-closed（保持首错口径）。
            labs: list[str] = st.imp_names if len(st.imp_names) == len(st.labels) else st.labels
            j: int = 0
            while j < len(labs):
                if labs[j] == "*":
                    k2: int = 0
                    while k2 < len(PY_STAR_BIND):
                        scan_add_str(out, PY_STAR_BIND[k2])
                        k2 += 1
                    j += 1
                    continue
                # native 成员表优先；纯 Python 模块 from-import 绑定按
                # 模块接口类型占全局槽（stage0 hoist_globals 同口径）。
                gty_f: str = mod_glob_ty(labs[j])
                if gty_f == "":
                    gty_f = pymod_from_ty(labs[j])
                if gty_f == "":
                    # m4-parity：lang_gaps 的 `from dataclasses import
                    # dataclass` 绑定占模块级全局槽（stage0 native import）。
                    gty_f = lg_binding_of(labs[j], st.head[11:len(st.head) - 1])
                if gty_f != "":
                    scan_add_str(out, labs[j])
                j += 1
        i += 1
