# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_mod2.py —— R49：模块注解/全局推断/IR dump/入口（从原 lower_mod.py 按行序切出第二段）。
# 顺序契约：lower_stmt.py → lower_mod.py → lower_mod2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
            while j < len(labs):
                # R49：native 成员表优先；纯 Python 模块 from-import 绑定按
                # 模块接口类型占全局槽（stage0 hoist_globals 同口径）。
                gty_f: str = mod_glob_ty(labs[j])
                if gty_f == "":
                    gty_f = pymod_from_ty(labs[j])
                if gty_f != "":
                    scan_add_str(out, labs[j])
                j += 1
        i += 1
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
        if k == "LABELED":
            h: str = st.head
            if h == "AnnAssign":
                tg: Node = grp(st, "target:")[0]
                if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
                    nm: str = head_args(tg.head)
                    ty: str = ann_ty(grp(st, "annotation:")[0])
                    # R46 b02ann：解码成功但下游未建模的类型（unknown/union/
                    # 导入类型等）在这里就 fail-closed，避免把未建模类型当成
                    # 已建模 IR 类型发射（静默错值比拒编更糟）。
                    if sup_ty(ty) == 0:
                        unsup("annotation type " + ty)
                    gi: int = gfind(m, nm)
                    if gi >= 0 and m.globals_t[gi] == "":
                        m.globals_t[gi] = ty
                        env.set(nm, ty)
            elif h == "Assign":
                vals: list[Node] = grp(st, "value:")
                vty: str = expr_type(m, env, vals[0])
                # R48 P0：模块级 `b = []` 的 stage0 类型是 list[unknown]（空
                # 字面量 = 待填的洞），后续使用点可能把它细化成具体元素类型（见
                # refine_empty_globals）。这里先按未细化口径记 unknown。
                if is_empty_list_lit(vals[0]) == 1:
                    vty = "list[unknown]"
                # R56 covmod：模块级裸 `d = {}` 的键/值类型洞由 refine_empty_globals
                # 按后续 d[k]=v 写回证据回填（stage0 typecheck 同口径）；无证据保持
                # dict[unknown, unknown]（canonical dict_unknown_param 同口径）。
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg2: Node = st.groups[j].kids[0]
                        if tg2.kind == "LEAF" and tg2.head[0:5] == "Name(":
                            nm2: str = head_args(tg2.head)
                            gi2: int = gfind(m, nm2)
                            if gi2 >= 0 and m.globals_t[gi2] == "":
                                m.globals_t[gi2] = vty
                                env.set(nm2, vty)
                            elif gi2 >= 0:
                                jt2: str = infer_join(m.globals_t[gi2], vty)
                                m.globals_t[gi2] = jt2
                                env.set(nm2, jt2)
                    j += 1
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    infer_module_globals(m, st.groups[j].kids, env)
                j += 1
        elif k == "WHILE":
            infer_module_globals(m, grp(st, "body:"), env)
        elif k == "TRY":
            # R49：模块级 try 体的赋值也推断全局类型（stage0 hoist_globals 同序：
            # body -> 各 except -> else -> finally）。
            infer_module_globals(m, grp(st, "body:"), env)
            jt: int = 0
            while jt < len(st.groups):
                labt: str = st.groups[jt].label
                if labt[0:7] == "except ":
                    infer_module_globals(m, st.groups[jt].kids, env)
                elif labt == "finally:":
                    infer_module_globals(m, st.groups[jt].kids, env)
                jt += 1
            infer_module_globals(m, st.elsebody, env)
        elif k == "WITH":
            # R50：模块级 with 的 as 绑定名占模块级全局槽（scan_globals 已登记
            # 名字），类型 = __enter__ 返回类型（文件对象是 file）；随后推断
            # with.body 的赋值（stage0 hoist_globals 同序：as 名 → body）。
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
        elif k == "FOR":
            tgf: Node = grp(st, "target:")[0]
            if tgf.kind != "LEAF" or tgf.head[0:5] != "Name(":
                unsup("non-name for target")
            nmf: str = head_args(tgf.head)
            gif: int = gfind(m, nmf)
            ftyf: str = IR_INT
            itf: Node = grp(st, "iter:")[0]
            is_rngf: int = 0
            if itf.kind == "CALL":
                rfkg: list[Node] = grp(itf, "func:")
                if len(rfkg) == 1 and rfkg[0].kind == "LEAF" and rfkg[0].head == "Name(range)":
                    is_rngf = 1
            if is_rngf == 0:
                ityf: str = expr_type(m, env, itf)
                if ty_is_cls(ityf) == 1 or pymodcls_is_ty(ityf) == 1:
                    # R50：类实例迭代（stage0 hoist_globals 的类分支）：按 __iter__
                    # 的**原始返回注解**取元素类型——注解为 list[T] 时是 T，其余
                    # 一律 unknown（与 stage0 实测：StringIO/Counter 的循环变量
                    # 全局是 unknown，TarFile 的 list[TarInfo] 是 TarInfo）。
                    ftyf = "unknown"
                    rit: str = iter_ann_ret(ityf, "__iter__")
                    if ty_is_list_ty(rit) == 1:
                        eit: str = container_elem_ty(rit)
                        if eit != "":
                            ftyf = eit
                    if gif >= 0 and m.globals_t[gif] == "":
                        m.globals_t[gif] = ftyf
                        env.set(nmf, ftyf)
                    infer_module_globals(m, grp(st, "body:"), env)
                    i += 1
                    continue
                # R49：与 infer_stmt 的 FOR 同口径（容器元素类型/str/bytes/
                # 同构 tuple/dict 键；模块级 for 此前只认 4 种 list[T]）。
                etyf: str = container_elem_ty(ityf)
                if etyf != "":
                    ftyf = etyf
                elif ityf == IR_STR:
                    ftyf = IR_STR
                elif ityf == "bytes":
                    ftyf = IR_INT
                elif ty_is_tuple_ty(ityf) == 1:
                    etsf: list[str] = tuple_elem_tys(ityf)
                    if len(etsf) == 0:
                        unsup("for iterable type " + ityf)
                    ftyf = etsf[0]
                    eif: int = 1
                    while eif < len(etsf):
                        if etsf[eif] != ftyf:
                            unsup("for iterable type " + ityf)
                        eif += 1
                elif ty_is_dict_ty(ityf) == 1:
                    ftyf = dict_key_ty(ityf)
                elif ty_is_list_ty(ityf) == 1 and list_inner_ty(ityf) == "unknown":
                    # R56 covunk：list[unknown] 迭代 → 循环变量 unknown（模块级同口径）。
                    ftyf = "unknown"
                elif ityf == "unknown":
                    # R52 cover1：unknown 可迭代源 → 循环变量 unknown（模块级同口径）。
                    ftyf = "unknown"
                else:
                    unsup("for iterable type " + ityf)
            if gif >= 0 and m.globals_t[gif] == "":
                m.globals_t[gif] = ftyf
                env.set(nmf, ftyf)
            infer_module_globals(m, grp(st, "body:"), env)
        i += 1

def setup_globals(m: IrMod, body: list[Node]) -> Env:
    names: list[str] = []
    hnames: list[str] = []
    scan_globals(body, names, hnames)
    i: int = 0
    while i < len(names):
        nm: str = names[i]
        pty: str = mod_glob_ty(nm)
        if pty == "":
            # R49：纯 Python 模块 from-import 绑定（函数/常量/类）。
            pty = pymod_from_ty(nm)
        if pty != "":
            # R45 网关：from-import native 成员的全局类型来自成员表
            #（函数 = func(...) 文本，含默认参数 `=?` 标记）。
            m.globals_n.append(nm)
            m.globals_t.append(pty)
            i += 1
            continue
        fi: int = fn_find(m, nm)
        if cls_find(nm) >= 0:
            m.globals_n.append(nm)
            m.globals_t.append(nm)
        elif fi > 0:
            m.globals_n.append(nm)
            m.globals_t.append(ty_func(m.fn_params[fi - 1], m.fn_rets[fi - 1]))
        else:
            m.globals_n.append(nm)
            m.globals_t.append("")
        i += 1
    env: Env = Env()
    i = 0
    while i < len(names):
        gi: int = gfind(m, names[i])
        if m.globals_t[gi] != "":
            env.set(names[i], m.globals_t[gi])
        i += 1
    infer_module_globals(m, body, env)
    # R48 P0：空 list 全局的洞按使用点证据细化（无证据时保持 list[unknown]）。
    refine_empty_globals(m, env, body)
    # R48 P0：模块级 try 的 except-as 绑定名：typecheck 的模块作用域里没有它
    # （handler 绑定在子作用域），stage0 global_idx 取到默认 unknown。
    i = 0
    while i < len(hnames):
        gi = gfind(m, hnames[i])
        if gi >= 0 and m.globals_t[gi] == "":
            m.globals_t[gi] = "unknown"
        i += 1
    i = 0
    while i < len(names):
        gi = gfind(m, names[i])
        if m.globals_t[gi] == "":
            unsup("cannot infer type of global " + names[i])
        i += 1
    return env


# ── dump ───────────────────────────────────────────────────────────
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
        lines.append("string #" + str(i) + " = " + quote_ir(m.strings[i]) + " (pub " +
                     str(len(m.strings[i])) + ")")
        i += 1
    i = 0
    while i < len(CLASSES):
        cl: Cls = CLASSES[i]
        vl: str = ""
        j: int = 0
        while j < len(cl.vtable):
            vl += " f" + str(cl.vtable[j])
            j += 1
        lines.append("class c" + str(i) + " " + cl.name + " (" + str(len(cl.fields)) +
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


# ── 入口 ───────────────────────────────────────────────────────────
def lower_module_ir(mod: Node, srcpath: str) -> str:
    if mod.kind != "SEQ" or mod.head != "Module":
        unsup("module AST shape")
    m: IrMod = IrMod(srcpath)
    body: list[Node] = mod.kids
    cls_clear()
    mod_native_reset()
    pymod_reset()
    mod_scan_imports(body)
    pymod_scan_imports(body, srcpath)
    prescan_classes(body)
    precompute_funcs(m, body)
    # R56 covunk：裸 list 注解的形参/返回洞按 stage0 fill_holes 口径填充
    # （无裸 list 注解的文件零成本直接返回）。
    fill_bare_list_holes(m, body)
    env: Env = setup_globals(m, body)
    f0: IrFn = IrFn(0, "__pa_main", IR_INT)
    m.funcs.append(f0)
    fn_new_block(f0, "entry")
    fn_switch(f0, 0)
    f0.fn_mark = fn_alloc(f0)  # fn_mark（入口水位 mark 的 vreg %0）
    gi_name: int = gadd(m, "__name__", IR_STR)
    store_global(m, f0, gi_name, e_const_str(m, f0, intern_str(m, "__main__")))
    gi_file: int = gadd(m, "__file__", IR_STR)
    store_global(m, f0, gi_file, e_const_str(m, f0, intern_str(m, srcpath)))
    gen_stmts(m, f0, env, body)
    if not fn_term(f0):
        retv: int = e_const_int(m, f0, 0)
        if f0.rc_pushes > 0 and f0.fn_mark >= 0:
            rc_cleanup(m, f0, f0.fn_mark)
            f0.fn_mark_used = 1
        # stage0 emit_return（is_entry 分支）：先 release_slots（模块级 except-as
        # 的 shadow 槽是堆类型，出口要 load/dec/清零），再 vt_shutdown/全局释放。
        release_heap_slots(m, f0)
        e_call_rt_void(m, f0, "pa_vt_shutdown", [])
        release_globals(m, f0)
        e_call_rt_void(m, f0, "pa_gc_shutdown", [])
        e_call_rt_void(m, f0, "pa_rc_shutdown", [])
        e_return(m, f0, retv)
    if f0.fn_mark_used == 1:
        # __pa_main 的入口 mark 行号为 0（IR dump 里 `; int` 不带 @N）。
        r1: Rec = Rec()
        r1.op = "call.rt"
        r1.text = vs(f0.fn_mark) + " = call.rt pa_rc_mark()"
        r1.dst = f0.fn_mark
        r1.typ = IR_INT
        r1.line = 0
        f0.blocks[0].insts.insert(0, r1)
    # R39 G10：big 字面量池（IR dump 不含）供 asm canonical 路径取用。
    while len(BIG_POOL) > 0:
        BIG_POOL.pop()
    i = 0
    while i < len(m.bigs):
        BIG_POOL.append(m.bigs[i])
        i += 1
    # R50：每函数 has_handlers（IR dump 不含）供 asm 的 regalloc hazard 判据取用。
    while len(HANDLER_POOL) > 0:
        HANDLER_POOL.pop()
    i = 0
    while i < len(m.funcs):
        HANDLER_POOL.append(m.funcs[i].has_handlers)
        i += 1
    # R57 T-OPT：每函数真实 vreg 尺寸（IR dump 不含；C++ vreg_ty.size() 口径）
    # 供 --opt=* 的新 vreg 编号取用。
    while len(VREG_POOL) > 0:
        VREG_POOL.pop()
    i = 0
    while i < len(m.funcs):
        VREG_POOL.append(m.funcs[i].nv)
        i += 1
    # R57c T-OPT：字符串池 is_bytes 标志（IR dump 不打印；rc_immortal 的
    # char_tab_const 判据要；与 VREG_POOL 同机制进程内交接）。
    while len(STRBYTES_POOL) > 0:
        STRBYTES_POOL.pop()
    i = 0
    while i < len(m.str_bytes):
        STRBYTES_POOL.append(m.str_bytes[i])
        i += 1
    # R55 cover2：零开销 finally 早退的 fin.early 块挪到函数末尾并重编块下标。
    # 注意：stage0 只在 compile_function_body 里重排，入口 __pa_main **不重排**
    # （lower.cpp run() 没有 relocate 调用）→ 模块级 try/finally 的块留在原位。
    i = 1
    while i < len(m.funcs):
        ir_relocate_early_fin(m.funcs[i])
        i += 1
    return dump_ir(m)


def lower_source_text(src: str, srcpath: str) -> str:
    mod: Node = parse_source(src)
    return lower_module_ir(mod, srcpath)


def lower_file_ir(path: str) -> str:
    return lower_source_text(read_source(path), path)
