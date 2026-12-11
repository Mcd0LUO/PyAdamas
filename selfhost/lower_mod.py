# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_mod.py —— selfhost/lower_stmt.py 第 2/2 段（原行 1058-2113，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_stmt.py → lower_mod.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def gen_try(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    body: list[Node] = grp(n, "body:")
    orelse: list[Node] = n.elsebody
    fin: list[Node] = maybe_grp(n, "finally:")
    has_fin: int = 0
    if has_group(n, "finally:") == 1:
        has_fin = 1
    # handler 名单：组标签 'except <name>:'，类型在 n.exc_types 里按顺序。
    hnames: list[str] = []
    hbodies: list[list[Node]] = []
    gi: int = 0
    while gi < len(n.groups):
        lab: str = n.groups[gi].label
        if lab[0:7] == "except ":
            hnames.append(strip_sp_l(lab[7:len(lab) - 1]))
            hbodies.append(n.groups[gi].kids)
        gi += 1
    htypes: list[Node] = []
    gi = 0
    while gi < len(hnames):
        if gi < len(n.exc_types):
            htypes.append(n.exc_types[gi])
        else:
            htypes.append(Node())
        gi += 1
    # 块创建顺序 = stage0 lower_try_zero_cost：else → finally → body。
    else_block: int = -1
    if len(orelse) > 0:
        else_block = fn_new_block(f, "try.else")
    fin_block: int = -1
    if has_fin == 1:
        fin_block = fn_new_block(f, "try.finally")
    body_b: int = fn_new_block(f, "try.body")
    mark: int = e_call_rt(m, f, "pa_rc_mark", IR_INT, [])
    mark_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, mark_slot, mark)
    e_jump(m, f, body_b)
    fn_switch(f, body_b)
    fn_emit(m, f, "eh.begin", "eh.begin")
    clean_push(f, "zc", mark_slot, fin)
    f.zc_depth += 1
    gen_stmts(m, f, env, body)
    f.zc_depth -= 1
    clean_pop(f)
    body_end: int = fn_new_block(f, "try.body.end")
    land: int = fn_new_block(f, "try.land")
    end: int = fn_new_block(f, "try.end")
    if not fn_term(f):
        e_jump(m, f, body_end)
    fn_switch(f, body_end)
    fn_emit(m, f, "eh.end", "eh.end")
    mv: int = e_load_slot(m, f, mark_slot, IR_INT)
    rc_cleanup(m, f, mv)
    tgt: int = end
    if len(orelse) > 0:
        tgt = else_block
    elif has_fin == 1:
        tgt = fin_block
    e_jump(m, f, tgt)
    # landing pad：personality 把展开包装指针放进 %rax；pa_eh_land 取回。
    fn_switch(f, land)
    fn_emit(m, f, "eh.landing.pad", "eh.landing.pad")
    e_call_rt_void(m, f, "pa_eh_land", [])
    e_call_rt_void(m, f, "pa_eh_leave", [])
    mv2: int = e_load_slot(m, f, mark_slot, IR_INT)
    rc_cleanup(m, f, mv2)
    # 异常分发链（与 lower_try_core 的 land 块逐句一致）。
    hb_blocks: list[int] = []
    bare: int = 0
    hi: int = 0
    while hi < len(hnames):
        hb: int = fn_new_block(f, "except.body")
        hb_blocks.append(hb)
        if bare == 1:
            hi += 1
            continue
        if htypes[hi].kind != "":
            mres: int = gen_exc_match(m, f, htypes[hi])
            nxt: int = fn_new_block(f, "except.next")
            e_branch(m, f, mres, hb, nxt)
            fn_switch(f, nxt)
        else:
            bare = 1
            e_jump(m, f, hb)
        hi += 1
    if bare == 0:
        if has_fin == 1:
            gen_stmts(m, f, env, fin)
        if not fn_term(f):
            e_call_rt_void(m, f, "pa_eh_rethrow", [])
            end_unreachable(f)
    # handler 体。
    hi = 0
    while hi < len(hb_blocks):
        fn_switch(f, hb_blocks[hi])
        ev: int = e_call_rt(m, f, "pa_exc_accept_value", IR_EXC, [])
        shadow: int = -1
        saved_t: str = ""
        has_saved: int = 0
        vi0: int = -1
        if hnames[hi] != "":
            shadow = fn_slot_new(f, IR_EXC)
            store_exc_slot(m, f, shadow, ev)
            vi0 = env.find(hnames[hi])
            if vi0 >= 0:
                saved_t = env.tys[vi0]
                has_saved = 1
            env.set(hnames[hi], IR_EXC)
            # 绑定名解析成 shadow 槽（stage0 comp_slots_ 同口径）。已被同名
            # 局部/形参占用时 fail-closed（作用域遮蔽未建模）。
            if fn_slot_find(f, hnames[hi]) >= 0:
                unsup("except binding shadows an existing local: " + hnames[hi])
            f.slot_names[shadow] = hnames[hi]
        rc_dec(m, f, ev)
        clean_push(f, "done", -1, [])
        if has_fin == 1:
            clean_push(f, "fin", -1, fin)
        gen_stmts(m, f, env, hbodies[hi])
        if has_fin == 1:
            clean_pop(f)
        clean_pop(f)
        if shadow >= 0:
            if has_saved == 1:
                env.set(hnames[hi], saved_t)
            else:
                vi2: int = env.find(hnames[hi])
                if vi2 >= 0:
                    env.names.pop(vi2)
                    env.tys.pop(vi2)
            f.slot_names[shadow] = ""
        if fn_term(f):
            hi += 1
            continue
        e_call_rt_void(m, f, "pa_exc_done", [])
        jt: int = end
        if has_fin == 1:
            jt = fin_block
        e_jump(m, f, jt)
        hi += 1
    # try-else 体（保护区外）。
    if else_block >= 0:
        fn_switch(f, else_block)
        if has_fin == 1:
            clean_push(f, "fin", -1, fin)
        gen_stmts(m, f, env, orelse)
        if has_fin == 1:
            clean_pop(f)
        if not fn_term(f):
            jt2: int = end
            if has_fin == 1:
                jt2 = fin_block
            e_jump(m, f, jt2)
    # finally 正常路径。
    if has_fin == 1:
        fn_switch(f, fin_block)
        gen_stmts(m, f, env, fin)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)




def gen_stmt(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # 语句级临时栈水位（stage0 lower/stmt.cpp）：先分配 mark vreg；语句结束
    # 若临时栈净 push 数变了，才真的发 %m = call.rt pa_rc_mark() + cleanup(m)，
    # 否则 mark 指令被删、只剩 vreg 空洞。
    m.cur_line = n.line
    m.expr_line = n.line
    mark_v: int = fn_alloc(f)
    blk0: int = f.cur
    pos0: int = len(f.blocks[blk0].insts)
    pushes_before: int = f.rc_pushes
    gen_stmt_inner(m, f, env, n)
    if f.rc_pushes == pushes_before:
        return
    r: Rec = Rec()
    r.op = "call.rt"
    r.text = vs(mark_v) + " = call.rt pa_rc_mark()"
    r.dst = mark_v
    r.typ = IR_INT
    r.line = n.line
    f.blocks[blk0].insts.insert(pos0, r)
    if fn_term(f):
        # 终止语句（return/break）：cleanup 由 return 路径的 fn_mark 兜底，
        # 语句 mark 指令仍保留（stage0 stmt() 同口径）。
        return
    rc_cleanup(m, f, mark_v)


def is_empty_list_lit(n: Node) -> int:
    if n.kind == "SEQ" and n.head == "List" and len(n.kids) == 0:
        return 1
    return 0


def is_int_const_leaf(n: Node) -> int:
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return 0
    inner: str = const_inner(n.head)
    if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
        return 0
    if inner == "True" or inner == "False" or inner == "None":
        return 0
    if inner[0:4] == "big " or len(inner) > 3 and inner[len(inner) - 3:] == "u64":
        return 0
    if inner.find(".") >= 0 or inner.find("e") >= 0:
        return 0
    return 1


def is_big_typed_lit(n: Node) -> int:
    # stage0 accept_literal_into 目标 Big 的形态：普通整型字面量，或一元 +/- 的
    # 整型字面量（一元节点被定型为 big、操作数仍是 int）。
    if is_int_const_leaf(n) == 1:
        return 1
    if n.kind == "BIN" and n.head[0:8] == "UnaryOp(":
        op: str = head_args(n.head)
        if op == "-" or op == "+":
            if len(n.kids) == 1 and is_int_const_leaf(n.kids[0]) == 1:
                return 1
    return 0


def gen_empty_list_want(m: IrMod, f: IrFn, want: str) -> int:
    # stage0 typed_literal：空 list 字面量按标注构造（list.new{} ; list[T]）。
    v: int = e_list_new(m, f, [], want)
    rc_temp_push(m, f, v)
    return v


def target_want_ty(m: IrMod, env: Env, f: IrFn, tg: Node) -> str:
    # 赋值/标注目标的静态类型（空 list 字面量的期望类型来源）。
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        nm: str = head_args(tg.head)
        s: int = fn_slot_find(f, nm)
        if s >= 0:
            return f.slot_ty[s]
        gi: int = gfind(m, nm)
        if gi >= 0:
            return m.globals_t[gi]
        vi: int = env.find(nm)
        if vi >= 0:
            return env.tys[vi]
        return ""
    if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
        attr: str = tg.head[11:len(tg.head) - 1]
        bt: str = expr_type(m, env, tg.kids[0])
        ci: int = cls_find(bt)
        if ci < 0:
            return ""
        fi: int = cls_field_find(CLASSES[ci], attr)
        if fi < 0:
            return ""
        return CLASSES[ci].field_tys[fi]
    if tg.kind == "BIN" and tg.head == "Subscript":
        bt2: str = expr_type(m, env, tg.kids[0])
        return container_elem_ty(bt2)
    return ""


def gen_stmt_inner(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    k: str = n.kind
    if k == "LABELED":
        h: str = n.head
        if h == "AnnAssign":
            ty: str = ann_ty(grp(n, "annotation:")[0])
            vals: list[Node] = maybe_grp(n, "value:")
            if len(vals) == 0:
                return
            # R48 P0：裸 `x: list = []` 的注解没有元素类型，但 stage0 typecheck
            # 会按使用点把洞细化（x.append(1) → list[int]），lowering 按**细化后**
            # 的目标类型建表。目标当前类型已是具体 list[T] 时优先用它。
            if is_empty_list_lit(vals[0]) == 1 and ty[0:5] == "list[" and ty[5:len(ty) - 1] == "unknown":
                tgw: Node = grp(n, "target:")[0]
                want1: str = target_want_ty(m, env, f, tgw)
                if want1[0:5] == "list[" and want1[5:len(want1) - 1] != "unknown":
                    ty = want1
            v: int = -1
            vty0: str = ""
            exp0: str = m.expect
            m.expect = ty
            if is_empty_list_lit(vals[0]) == 1 and ty[0:5] == "list[":
                v = gen_empty_list_want(m, f, ty)
                vty0 = ty
            elif ty == "u64" and is_int_const_leaf(vals[0]) == 1:
                # stage0 typed literal：u64 标注下的整型常量直接以 u64 发射。
                v = e_const_int_ty(m, f, int(const_inner(vals[0].head)), "u64")
                vty0 = "u64"
            elif ty == "big" and is_big_typed_lit(vals[0]) == 1:
                # R39 G10：big 标注下的整型字面量 → const.big（stage0 desugar
                # fold_big_ann 的折叠形态；负字面量是 const.big + pa_big_neg）。
                v = gen_big_ann_value(m, f, env, vals[0])
                vty0 = "big"
            else:
                v = gen_expr(m, f, env, vals[0])
                vty0 = expr_type(m, env, vals[0])
            m.expect = exp0
            gen_assign_to(m, f, env, grp(n, "target:")[0], v, vty0)
            return
        if h == "Assign":
            vals2: list[Node] = grp(n, "value:")
            v2: int = -1
            vty2: str = ""
            want0: str = ""
            tg_first: Node = Node()
            ntgt: int = 0
            jw: int = 0
            while jw < len(n.groups):
                if n.groups[jw].label == "target:":
                    ntgt += 1
                    tg_first = n.groups[jw].kids[0]
                jw += 1
            if ntgt == 1:
                want0 = target_want_ty(m, env, f, tg_first)
            exp2: str = m.expect
            expt: str = ""
            if ntgt == 1:
                expt = assign_target_ty(m, env, tg_first)
                if expt != "":
                    m.expect = expt
                if want0 == "":
                    want0 = expt
            is_attr_tg: int = 0
            if ntgt == 1 and tg_first.kind == "BIN" and tg_first.head[0:11] == "Attribute(.":
                is_attr_tg = 1
            if is_empty_list_lit(vals2[0]) == 1 and want0[0:5] == "list[":
                v2 = gen_empty_list_want(m, f, want0)
                vty2 = want0
            elif expt == "big" and is_attr_tg == 1 and is_big_typed_lit(vals2[0]) == 1:
                # R39 G10：stage0 对定宽/big 字段目标的字面量做 accept_literal_into；
                # 属主字段目标的整型字面量直接以 const.big 发射。
                v2 = gen_big_value(m, f, env, vals2[0])
                vty2 = "big"
            else:
                v2 = gen_expr(m, f, env, vals2[0])
                vty2 = expr_type(m, env, vals2[0])
            m.expect = exp2
            j: int = 0
            while j < len(n.groups):
                if n.groups[j].label == "target:":
                    gen_assign_to(m, f, env, n.groups[j].kids[0], v2, vty2)
                j += 1
            return
        if h[0:10] == "AugAssign(":
            gen_augassign(m, f, env, n)
            return
        unsup("statement " + h)
    if k == "IF":
        gen_if(m, f, env, n)
        return
    if k == "WHILE":
        gen_while(m, f, env, n)
        return
    if k == "FOR":
        gen_for(m, f, env, n)
        return
    if k == "TRY":
        gen_try(m, f, env, n)
        return
    if k == "BIN":
        if n.head == "ExprStmt":
            gen_expr(m, f, env, n.kids[0])
            return
        if n.head == "Raise":
            gen_raise(m, f, env, n)
            return
        if n.head == "Return":
            rv2: int = -1
            rty2: str = IR_NONE
            if len(n.kids) > 0:
                if is_empty_list_lit(n.kids[0]) == 1 and f.ret[0:5] == "list[":
                    rv2 = gen_empty_list_want(m, f, f.ret)
                    rty2 = f.ret
                elif f.ret == "u64" and is_int_const_leaf(n.kids[0]) == 1:
                    rv2 = e_const_int_ty(m, f, int(const_inner(n.kids[0].head)), "u64")
                    rty2 = "u64"
                elif f.ret == "big" and is_big_typed_lit(n.kids[0]) == 1:
                    # R39 G10：返回类型 big 的字面量 → const.big（accept_literal_into）。
                    rv2 = gen_big_value(m, f, env, n.kids[0])
                    rty2 = "big"
                else:
                    rv2 = gen_expr(m, f, env, n.kids[0])
                    rty2 = expr_type(m, env, n.kids[0])
                if f.ret != IR_NONE:
                    rv2 = coerce(m, f, rv2, rty2, f.ret)
                if is_heap(rty2):
                    # own_return_value：fresh 值 take 转移（净 push 不减，与
                    # stage0 的直接 rc_temp_take 同口径），其余 retain 一份。
                    if fresh_take(f, rv2) == 1:
                        rc_temp_take(m, f, rv2)
                    else:
                        rc_inc(m, f, rv2)
            emit_cleanup_exits(m, f, env, 0)
            if f.rc_pushes > 0 and f.fn_mark >= 0:
                rc_cleanup(m, f, f.fn_mark)
                f.fn_mark_used = 1
            release_heap_slots(m, f)
            e_return(m, f, rv2)
            return
        unsup("statement " + n.head)
    if k == "LEAF":
        if n.head[0:7] == "Import ":
            # R45 网关：native 模块 import 只是名字声明，stage0 -O0 IR 不发指令
            #（语句级 mark vreg 空洞仍消耗一个，由 gen_stmt 统一分配）；别名/
            # 合法性已在 mod_scan_imports 校验。非 native 模块这里再兜底一次
            #（函数内 import 不走预扫描），保证不静默接受 import.module 形态。
            # R46：纯 Python stdlib 源模块（ModuleKind::Python）走模块编译管线
            #（pymod_gen_import：登记别名 + 发 import.module，stage0 同口径）。
            if pymod_gen_import(m, f, n) == 1:
                return
            nimp: int = mod_import_items(n.head)
            return
        if n.head[0:11] == "ImportFrom(":
            # R45 网关：native from-import。函数名绑定无 IR（stage0 同口径）；
            # 常量在 import 语句处初始化模块级全局（const + store.global）。
            # R49：纯 Python 模块 from-import（成员绑定全局 + 初始化 IR）。
            if pymod_fromimport(m, f, n) == 1:
                return
            mod0: str = n.head[11:len(n.head) - 1]
            if mod0 == "":
                unsup("from-import (relative)")
            if mod_is_native(mod0) == 0:
                unsup("from-import " + mod0)
            labs0: list[str] = n.labels
            if len(labs0) == 1:
                if labs0[0] == "*":
                    unsup("from-import " + mod0 + " *")
            j0: int = 0
            while j0 < len(labs0):
                nm0: str = labs0[j0]
                if mod0 == "os.path" and nm0 == "join":
                    pass
                elif mod_fn_row(mod0, nm0) == "":
                    if mod_const_row(mod0, nm0) == "":
                        unsup("from-import " + mod0 + " member " + nm0)
                    if f.label != "__pa_main":
                        unsup("from-import " + mod0 + " member " + nm0 +
                              " (函数内常量导入未建模)")
                    gv: int = mod_const_emit(m, f, mod0, nm0)
                    gi0: int = gfind(m, nm0)
                    if gi0 < 0:
                        unsup("from-import " + mod0 + " member " + nm0)
                    store_global(m, f, gi0, gv)
                elif f.label != "__pa_main":
                    # 函数内 from-import 函数名：stage0 无 IR（编译期别名），接受。
                    pass
                j0 += 1
            return
        if n.head[0:7] == "Global ":
            # global 声明只在类型检查阶段生效：stage0 的 -O0 IR 不发射指令，但语句级
            # mark vreg 空洞仍消耗一个 vreg（与 lower/stmt.cpp 的每语句 mark 同口径）。
            return
        if n.head == "Pass":
            return
        if n.head == "Break":
            if len(f.loops_end) == 0:
                unsup("break outside loop")
            if len(f.ck_kind) > 0:
                unsup("break crossing exception region")
            e_jump(m, f, f.loops_end[len(f.loops_end) - 1])
            return
        if n.head == "Continue":
            if len(f.loops_cont) == 0:
                unsup("continue outside loop")
            if len(f.ck_kind) > 0:
                unsup("continue crossing exception region")
            e_jump(m, f, f.loops_cont[len(f.loops_cont) - 1])
            return
        unsup("statement leaf " + n.head)
    if k == "FUNCDEF":
        gen_funcdef(m, f, n)
        return
    if k == "CLASSDEF":
        gen_classdef(m, f, env, n)
        return
    unsup("statement kind " + k)


def gen_funcdef(m: IrMod, f: IrFn, n: Node) -> None:
    if f.idx != 0:
        unsup("nested function definition")
    nm: str = head_args(n.head)
    fi: int = fn_find(m, nm)
    if fi <= 0:
        unsup("function not precomputed: " + nm)
    fidx: int = m.fn_expected[fi - 1]
    if len(m.funcs) != fidx:
        unsup("function index order mismatch: " + nm)
    compile_fn(m, n, fi)
    fty: str = ty_func(m.fn_params[fi - 1], m.fn_rets[fi - 1])
    fv: int = e_func_addr(m, f, fidx, fty)
    gi: int = gfind(m, nm)
    if gi < 0:
        unsup("function global not found: " + nm)
    store_global(m, f, gi, fv)


def compile_fn(m: IrMod, n: Node, fi: int) -> None:
    nm: str = m.fn_names[fi - 1]
    fidx: int = m.fn_expected[fi - 1]
    f: IrFn = IrFn(fidx, nm + "_" + str(fidx), m.fn_rets[fi - 1])
    m.funcs.append(f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    pn: list[str] = arg_pos_params(n)
    pt: list[str] = arg_pos_types(n)
    env: Env = Env()
    i: int = 0
    while i < len(pn):
        s: int = fn_slot_new(f, pt[i])
        f.slot_names[s] = pn[i]
        f.params.append(s)
        f.param_ty.append(pt[i])
        env.set(pn[i], pt[i])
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
    infer_stmts(m, env, body)
    allnames: list[str] = []
    i = 0
    while i < len(pn):
        allnames.append(pn[i])
        i += 1
    i = 0
    while i < len(hn):
        j: int = 0
        found: int = 0
        while j < len(allnames):
            if allnames[j] == hn[i]:
                found = 1
            j += 1
        if found == 0:
            allnames.append(hn[i])
        i += 1
    order: list[str] = um_order(allnames)
    i = 0
    while i < len(order):
        nm2: str = order[i]
        is_param: int = 0
        j = 0
        while j < len(pn):
            if pn[j] == nm2:
                is_param = 1
            j += 1
        if is_param == 0:
            ty: str = env.get(nm2)
            s2: int = fn_slot_new(f, ty)
            f.slot_names[s2] = nm2
        i += 1
    f.fn_mark = fn_alloc(f)  # fn_mark（不产生临时值时只剩 vreg 空洞 %0）
    # 堆形参入口 retain/release 的最终形态由「函数体是否写过」决定。
    f.param_stored = param_stored_list(pn, pt, body)
    emit_param_prolog(m, f)
    gen_stmts(m, f, env, body)
    if not fn_term(f):
        if f.rc_pushes > 0 and f.fn_mark >= 0:
            rc_cleanup(m, f, f.fn_mark)
            f.fn_mark_used = 1
        release_heap_slots(m, f)
        e_return(m, f, -1)
    if f.fn_mark_used == 1 or (fn_term(f) == 1 and f.rc_pushes > 0):
        # 函数入口的水位 mark：rc_pushes>0 时保留（stage0 lower.cpp 同判据）。
        r0: Rec = Rec()
        r0.op = "call.rt"
        r0.text = vs(f.fn_mark) + " = call.rt pa_rc_mark()"
        r0.dst = f.fn_mark
        r0.typ = IR_INT
        r0.line = n.line
        f.blocks[0].insts.insert(0, r0)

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
    f: IrFn = IrFn(fi, label, ci.method_rets[j])
    m.funcs.append(f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    entry_line: int = m.cur_line
    pn: list[str] = ci.method_pnames[j]
    pt: list[str] = ci.method_ptys[j]
    env: Env = Env()
    i: int = 0
    while i < len(pn):
        s: int = fn_slot_new(f, pt[i])
        f.slot_names[s] = pn[i]
        f.params.append(s)
        f.param_ty.append(pt[i])
        env.set(pn[i], pt[i])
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
        release_heap_slots(m, f)
        e_return(m, f, -1)
    if f.fn_mark_used == 1:
        insert_fn_mark(f, entry_line)


def compile_ctor(m: IrMod, fmain: IrFn, ci: Cls) -> None:
    # __pa_new_<C>：obj.new → 字段默认值（子集无）→ vcall __init__ → 返回实例。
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
    args: list[int] = [obj]
    i = 0
    while i < len(f.params):
        args.append(e_load_slot(m, f, f.params[i], f.param_ty[i]))
        i += 1
    mi: int = cls_method_find(ci, "__init__")
    if mi >= 0 and ci.init_slot >= 0:
        e_vcall(m, f, ci.init_slot, ci.method_rets[mi], args)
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
    gadd(m, "__pyadamas$class$" + ci.name, "type[" + ci.name + "]")


def gen_classdef(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    nm: str = head_args(n.head)
    ci0: int = cls_find(nm)
    if ci0 < 0:
        unsup("class not prescanned: " + nm)
    ci: Cls = CLASSES[ci0]
    if ci.ctor_fidx >= 0:
        unsup("duplicate class definition: " + nm)
    # 1) 方法体（声明序编译；vtable 槽在编译时填充 → 决定后续 devirt 形态）。
    j: int = 0
    while j < len(ci.methods):
        fi: int = len(m.funcs)
        compile_method(m, ci, j, fi)
        ci.method_fidx[j] = fi
        ci.vtable[ci.method_slots[j]] = fi
        if ci.methods[j] == "__init__":
            ci.init_fidx = fi
            ci.init_slot = ci.method_slots[j]
        j += 1
    # 2) ctor 包装（同时把 __new 函数值写进主函数当前帧）。
    compile_ctor(m, f, ci)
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
    gci: int = gfind(m, "__pyadamas$class$" + ci.name)
    if gci < 0:
        unsup("class global missing: " + ci.name)
    store_global(m, f, gci, obj)


# ── 模块级全局扫描（复刻 lower hoist_globals / scan_globals）──────────────
def scan_add_name(tg: Node, out: list[str]) -> None:
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        return
    nm: str = head_args(tg.head)
    i: int = 0
    while i < len(out):
        if out[i] == nm:
            return
        i += 1
    out.append(nm)


def scan_add_str(out: list[str], nm: str) -> None:
    # R45 网关：from-import 绑定名占模块级全局槽（stage0 hoist_globals 同口径）。
    i: int = 0
    while i < len(out):
        if out[i] == nm:
            return
        i += 1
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
            elif h == "AnnAssign" or h[0:10] == "AugAssign(":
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
            if len(og) > 0:
                scan_globals(og, out, hout)
        elif k == "FOR":
            scan_add_name(grp(st, "target:")[0], out)
            scan_globals(grp(st, "body:"), out, hout)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                scan_globals(og2, out, hout)
        elif k == "TRY":
            # stage0 lower hoist_globals：模块级 try 的 except-as 绑定名也占
            # 一个模块级全局槽（IR 类型 unknown），且其顺序在 try.body 的
            # 名字之后、orelse/finalbody 之前。handler 体同样扫。
            scan_globals(grp(st, "body:"), out, hout)
            j = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab[0:7] == "except ":
                    hn: str = strip_sp_l(lab[7:len(lab) - 1])
                    if hn != "":
                        scan_add_str(out, hn)
                        scan_add_str(hout, hn)
                    scan_globals(st.groups[j].kids, out, hout)
                j += 1
            scan_globals(st.elsebody, out, hout)
            fin: list[Node] = maybe_grp(st, "finally:")
            if len(fin) > 0:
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
            foundc: int = 0
            while jc < len(out):
                if out[jc] == nmc:
                    foundc = 1
                jc += 1
            if foundc == 0:
                out.append(nmc)
        elif k == "LEAF" and st.head[0:7] == "Import ":
            # R45 网关：native 模块 import 只是名字声明，不产生全局名
            #（stage0 IR 的 globals 表也只有 __name__/__file__/用户全局）。
            # 非 native 模块在 mod_scan_imports 里 fail-closed。
            pass
        elif k == "LEAF" and st.head[0:11] == "ImportFrom(":
            # R45 网关：可建模的 from-import 绑定名占模块级全局槽（stage0
            # hoist_globals 同口径）；未建模成员不进 globals，留给 gen_stmt
            # 在语句顺序处 fail-closed（保持首错口径）。
            labs: list[str] = st.labels
            j: int = 0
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
    return dump_ir(m)


def lower_source_text(src: str, srcpath: str) -> str:
    mod: Node = parse_source(src)
    return lower_module_ir(mod, srcpath)


def lower_file_ir(path: str) -> str:
    return lower_source_text(read_source(path), path)
