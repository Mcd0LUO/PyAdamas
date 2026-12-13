# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_op_method_a.py —— R74 从 lower_op_method.py 尾段切出（原行 1189-1211：
# 全局空容器洞细化 refine_* 助手；纯文本切片，<=1200 行硬限）。
# 顺序契约：lower_op_method.py → lower_op_method_a.py → lower_call_b.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
                j += 1
        elif k == "FUNCDEF" or k == "CLASSDEF":
            pass
        else:
            j = 0
            while j < len(st.groups):
                refine_expr(m, env, st.groups[j].kids[0])
                j += 1
            # ExprStmt / Return / Raise 这类语句的表达式在 kids 里（parser
            # 的 BIN 语句节点），也要走一遍细化证据扫描。
            j = 0
            while j < len(st.kids):
                refine_expr(m, env, st.kids[j])
                j += 1
        i += 1


def refine_empty_globals(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # 按模块级语句顺序收集 list[unknown] 全局的细化证据（stage0 typecheck 的
    # 洞回填口径：append/insert/extend 的元素类型、已知 list[T] 形参的实参、
    # 下标写/重绑定的值类型）。无证据时保持 list[unknown]（542_bisect_accept
    # 里 `b = []` 只被未知签名函数消费，stage0 就停在 list[unknown]）。
    refine_stmts(m, env, stmts)


# ── R80：unknown / 联合接收者的动态方法调用（stage0
# src/lower/method/method.cpp 的 lower_dynamic_method_call）────────────
# 接收者静态类型 unknown（Any / 容器元素 / 回调形参）或联合（C | D）时编译期
# 不知道命中哪个类的方法，改由运行期按 MRO 名字表解析槽号并做 2 路单态缓存
# （pa_dyn_resolve_site）。求值顺序与 stage0 一致：接收者先求值，再从左到右
# 求位置实参；float 实参按 unknown 域装箱（pa_any_from_f64），由方法入口
# 包装器（.Ldynw）解盒/装箱，返回统一按 unknown 域接管（rc_temp_push_unknown）。
# 站点号只需模块内唯一（运行期 g_dyn_sites 按站点索引；与 stage0 的
# next_dyn_site_ 同口径）。用单元素全局表做计数器：selfhost 子集只支持
# 值绑定，不依赖 `global` 语句。
DYN_SITE_N: list[int] = [0]


def dyn_site_next() -> int:
    s: int = DYN_SITE_N[0]
    DYN_SITE_N[0] = s + 1
    return s


def dyn_adapter_fn(m: IrMod, argc: int) -> int:
    # 静态转发函数 __pa$dynbound_<argc>(self, a0..a_{argc-1})（stage0
    # Lowerer::dyn_bound_adapter）：统一约定收 unknown 机器字，丢掉 self，
    # 从闭包捕获的 cell[0] 取目标可调用值，按原样转发 a0..；返回 unknown。
    # 附在函数表末尾（与 go 包装同一队列），FuncCode 按该下标发射。
    nm: str = "__pa$dynbound_" + str(argc)
    i: int = 0
    while i < len(m.vt_wrappers):
        if m.vt_wrappers[i].label == nm:
            return m.vt_wrappers[i].idx
        i += 1
    idx: int = m.fn_scan_count + len(m.vt_wrappers)
    wf: IrFn = IrFn(idx, nm, "unknown")
    m.vt_wrappers.append(wf)
    fn_new_block(wf, "entry")
    fn_switch(wf, 0)
    wf.fn_mark = fn_alloc(wf)
    k: int = 0
    while k <= argc:
        s: int = fn_slot_new(wf, "unknown")
        if k == 0:
            wf.slot_names[s] = "self"
        else:
            wf.slot_names[s] = "a" + str(k - 1)
        wf.params.append(s)
        wf.param_ty.append("unknown")
        k += 1
    # 闭包环境槽（入口 %r10 写入）：唯一捕获 = 运行期造的 [目标闭包] cell。
    wf.env_slot = fn_slot_new(wf, "unknown")
    wf.borrow_slots.append(wf.env_slot)
    wf.cap_tys.append("unknown")
    emit_param_prolog(m, wf)
    target: int = env_read(m, wf, 0)
    # float 实参在调用点已按 unknown 域装箱；目标 shim 需要 pa_dyn_argbox=1
    # 才会解盒（与 stage0 适配器内部调用的 dyn_boxed_args 同口径）。后端
    # gen_call_indirect 按函数名前缀 __pa$dynbound_ 在本次间接调用前置位、
    # 调用后复原（保存并清理被继承的 TLS），故这里不发射显式置位指令。
    argv: list[int] = []
    k = 1
    while k <= argc:
        argv.append(e_load_slot(m, wf, wf.params[k], "unknown"))
        k += 1
    res: int = e_call_ind(m, wf, target, "unknown", argv)
    rc_temp_push_unknown(m, wf, res)
    # 返回口径与普通函数 return 一致：unknown 返回 retain 一份，再收临时栈/
    # 释放形参槽，最后 return。
    rc_inc_unknown(m, wf, res)
    if wf.rc_pushes > 0 and wf.fn_mark >= 0:
        rc_cleanup(m, wf, wf.fn_mark)
        wf.fn_mark_used = 1
    release_heap_slots(m, wf)
    e_return(m, wf, res)
    if wf.fn_mark_used == 1:
        r0: Rec = Rec()
        r0.op = "call.rt"
        r0.text = vs(wf.fn_mark) + " = call.rt pa_rc_mark()"
        r0.dst = wf.fn_mark
        r0.typ = IR_INT
        r0.line = m.cur_line
        wf.blocks[0].insts.insert(0, r0)
    return idx


def dyn_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # 元数据登记：方法 ABI（默认值/varargs/kwonly/kwargs 的运行期拒绝位）与
    # float 形参/返回包装器；方法调用路径不需要实例字典槽（need_dict=0）。
    dyn_meta_enable(-1, 0)
    if call_has_keywords(n) == 1:
        # 关键字实参要按运行期形参名表重排（pa_dyn_call_kw），本轮未建模：
        # 保持 fail-closed（此前这些调用是编译期错误，没有行为回退）。
        unsup("dynamic method call '" + attr + "' with keyword arguments")
    args: list[Node] = maybe_grp(n, "args:")
    # Python 求值顺序：接收者先求值（stage0 的 VReg self = expr(*at.value)）。
    recv: Node = fn0.kids[0]
    self_v: int = gen_expr(m, f, env, recv)
    self_v = coerce(m, f, self_v, expr_type(m, env, recv), "unknown")
    argvs: list[int] = []
    i: int = 0
    while i < len(args):
        a: Node = args[i]
        if a.kind == "BIN" and a.head == "Starred":
            unsup("dynamic method call '" + attr + "' with *args expansion")
        aty: str = expr_type(m, env, a)
        if aty == "unknown" or ty_union_domain(aty) == 1:
            # stage0：被调签名未知，实参静态类型必须可知（float 需要装箱），
            # 否则运行期无法按值种类分派；fail-closed。
            unsup("dynamic method call '" + attr + "' needs a statically-known argument type")
        av: int = gen_expr(m, f, env, a)
        av = coerce(m, f, av, aty, "unknown")
        argvs.append(av)
        i += 1
    sitev: int = e_const_int(m, f, dyn_site_next())
    namev: int = e_const_str(m, f, intern_str(m, attr))
    argc: int = e_const_int(m, f, len(args))
    # 兜底适配器（实例 dict / __getattr__ 取到的已绑定可调用值）：实参数
    # <= 5（统一调用约定只有 6 个整型寄存器，含 self）；超过时传 0，运行期
    # 在该路径报清晰 TypeError，不会按错位寄存器静默错值。
    adap: int = e_const_int(m, f, 0)
    if len(args) <= 5:
        adap = fn_def(m, f, IR_INT, "func.code f" + str(dyn_adapter_fn(m, len(args))))
    clos: int = e_call_rt(m, f, "pa_dyn_resolve_site", "unknown",
                          [sitev, self_v, namev, argc, adap])
    # 站点统一约定：self 排第 0 个实参（未绑定方法体需要它）。
    call_args: list[int] = [self_v]
    i = 0
    while i < len(argvs):
        call_args.append(argvs[i])
        i += 1
    res: int = e_call_ind(m, f, clos, "unknown", call_args)
    rc_temp_push_unknown(m, f, res)
    return res
