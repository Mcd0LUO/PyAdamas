# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_infer.py —— R57 T-COV covinf 新增段：缺注解形参/返回的窄推断
# （lower_mod2.py 的 lower_module_ir 调用；与 lower_ir/lower_decl/lower_expr 的
# 现有类型表衔接）。单文件 <=1200 行硬限。
# 顺序契约：lower_stmt2.py → lower_for_cls.py → lower_infer.py → lower_with.py →
# lower_mod.py → lower_mod2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


def inf_ret_or_empty(n: Node) -> str:
    # 未注解返回 → ""（推断期回填）；已注解沿用 ann_ty。
    rg: list[Node] = maybe_grp(n, "returns:")
    if len(rg) == 0:
        return ""
    return ann_ty(rg[0])


def inf_fn_fty(m: IrMod, fi: int, rf: str) -> str:
    # R87：函数值类型文本（fn_fty 的推断期变体）。fn_fty 读 m.fn_rets[fi-1]，
    # 而嵌套 def 的返回类型在登记局部函数值时**可能还没推断出来**（闭包工厂
    # `def make(): def inc(): ...; return inc` 的 inc 此刻 ret 仍是 ""）。
    # 这里把返回类型参数化：rf == "" 表示「未注解且无 return」（stage0 的
    # ret == null → 类型文本按 None，见 fn_fty 尾部的 fn_ret_null 分支），
    # 其余按已知返回类型登记。
    if rf != "":
        return fn_fty(m, fi)
    # ret 尚未推断：临时按 "unknown" 视图构造类型文本（形参面照常）。
    old: str = m.fn_rets[fi - 1]
    m.fn_rets[fi - 1] = "unknown"
    s: str = fn_fty(m, fi)
    m.fn_rets[fi - 1] = old
    return s


def inf_env_copy(src: Env) -> Env:
    out: Env = Env()
    out.names = src.names[:]
    out.tys = src.tys[:]
    # The source and copy share one immutable prefix. Later writes are local.
    # Nested copies duplicate just the small overlay, not every module global.
    if len(src.prefix) == 0:
        src.prefix = src.idx
        src.idx = {}
    out.prefix = src.prefix
    out.idx = src.idx.copy()
    return out


def inf_env_set_opt(env: Env, name: str, ty: str) -> None:
    if ty != "":
        env.set(name, ty)


def inf_ty_safe(m: IrMod, env: Env, n: Node) -> str:
    # 表达式窄定型：复用 lower 的 expr_type（IR 上下文口径），未建模形态吞掉
    # ValueError 记 ""（调用方 fail-closed）。expr_type 在推断阶段只读。
    try:
        return expr_type(m, env, n)
    except ValueError:
        return ""


def inf_join(a: str, b: str) -> str:
    if a == "":
        return b
    if b == "":
        return a
    if a == b:
        return a
    if is_num_ty(a) == 1 and is_num_ty(b) == 1:
        if a == IR_FLOAT or b == IR_FLOAT:
            return IR_FLOAT
        return IR_INT
    return ""


def inf_iter_elem_ty(ity: str) -> str:
    if ity == "":
        return ""
    if ty_is_range_ty(ity) == 1:
        return IR_INT
    ety: str = container_elem_ty(ity)
    if ety != "":
        return ety
    if ity == IR_STR:
        return IR_STR
    if ity == "bytes":
        return IR_INT
    return ""


def inf_coll_bind(env: Env, st: Node, srcpath: str = "") -> None:
    # R60 T-COV B04：函数体内 from-import collections 构造型成员（Counter/
    # defaultdict/OrderedDict）→ 局部 func 绑定（stage0 槽类型 = 全局 func 文本，
    # 无 IR 指令）。名字/类型进窄局部环境，供槽分配与调用点解析。
    if st.head[0:7] == "Import ":
        # 函数体内 import 原生模块：只登记别名（惰性、不报错；校验留给 gen）。
        mod_scan_import_lazy(st.head)
        return
    md0: str = st.head[11:len(st.head) - 1]
    j0: int = 0
    while j0 < len(st.labels):
        # R88：函数体内 from-import **纯 Python 模块类**（from decimal import
        # Decimal）：绑定名进窄局部环境（类型 = 类名），并把模块加载进来 ——
        # 后续 `d: Decimal` 注解要靠模块类表解析类名。
        if pymod_is_module(md0) == 1:
            if pymod_ensure(srcpath, md0) == 1:
                nm1: str = st.labels[j0]
                if j0 < len(st.imp_names):
                    nm1 = st.imp_names[j0]
                if pymodcls_of_attr(md0, st.labels[j0]) >= 0:
                    inf_env_set_opt(env, nm1, st.labels[j0])
                    pymod_from_register(md0, st.labels[j0])
                    j0 += 1
                    continue
                # R88：模块**常量**（from decimal import ROUND_HALF_UP）：
                # 绑定名进窄局部环境（类型 = 常量类型），与 stage0 的
                # from-import 常量绑定同口径。
                ci1: int = pymod_const_idx(md0, st.labels[j0])
                if ci1 >= 0:
                    inf_env_set_opt(env, nm1, PY_CNST_TY[ci1])
                    pymod_from_register(md0, st.labels[j0])
                    j0 += 1
                    continue
                # R88：模块**函数**（from decimal import getcontext）：绑定名进
                # 窄局部环境（类型 = 函数值文本 func(...) -> R），与 stage0 的
                # from-import 函数绑定同口径。
                fi1: int = pymod_fn_row(md0, st.labels[j0])
                if fi1 >= 0:
                    inf_env_set_opt(env, nm1,
                                    pymod_ftype(PY_FN_PARAMS[fi1], PY_FN_DEFS[fi1],
                                                PY_FN_RET[fi1]))
                    pymod_from_register(md0, st.labels[j0])
            j0 += 1
            continue
        if coll_is_member(md0, st.labels[j0]) == 1:
            nm0: str = st.labels[j0]
            if j0 < len(st.imp_names):
                nm0 = st.imp_names[j0]
            inf_env_set_opt(env, nm0, coll_glob_ty(st.labels[j0]))
            # R87：构造调用点还要按工厂特化结果类型（defaultdict(float) →
            # dict[unknown, float]），那靠绑定表 coll_imp_member 解析 —— 不登记
            # 的话推断期拿不到值类型，defaultdict(float) 的元素槽退成 unknown，
            # 后续 f[k] += 1.5 这类增量赋值就被判「augassign on unknown」。
            coll_imp_add(nm0, st.labels[j0])
        j0 += 1


def inf_fn_find_node(m: IrMod, st: Node) -> int:
    # R89：按（名字, 源码行）定位嵌套 def 的登记项。stage0 typecheck 用作用域查
    # 嵌套函数；selfhost 侧函数表是全局平铺的，同名 def 出现在不同作用域（多个
    # 工厂里的 get/inc/add）时 fn_find/fn_name_count 会误判为歧义而放弃登记，
    # 导致闭包工厂的返回类型推不出来（调用点退化成 indirect call）。def/lambda
    # 的合成行来自各自表达式行，名字+行在源文件内唯一。
    nm: str = head_args(st.head)
    i: int = 0
    while i < len(m.fn_names):
        if m.fn_names[i] == nm and m.fn_lines[i] == st.line:
            return i + 1
        i += 1
    return -1


def inf_collect_locals(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # 窄局部环境：注解绑定 / 简单赋值 / for 目标。跳过嵌套 def/class 的函数体。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and tg[0].kind == "LEAF" and tg[0].head[0:5] == "Name(":
                at: str = inf_ann_safe(grp(st, "annotation:")[0])
                inf_env_set_opt(env, head_args(tg[0].head), at)
        elif k == "LABELED" and st.head == "Assign":
            tg2: list[Node] = maybe_grp(st, "target:")
            vg: list[Node] = maybe_grp(st, "value:")
            if len(tg2) == 1 and len(vg) == 1 and tg2[0].kind == "LEAF" and tg2[0].head[0:5] == "Name(":
                if decor_apply_shape(vg[0]) == 1:
                    # R89：装饰器重绑定 `f = D(f)` 的目标类型由调用证据扫描按
                    # **语句顺序**推进（inf_scan_calls_scope）；这里不能先用最终
                    # 包装类型覆盖 f，否则 D 的形参证据会拿到包装后的类型而
                    # 自我循环（变参包装 func(*unknown) 把形参也推成变参）。
                    i += 1
                    continue
                # 空 list 字面量：已有类型（模块推断/形参）不被改写；否则记洞。
                hold: str = inf_empty_list_hole(vg[0])
                if hold != "":
                    if env.find(head_args(tg2[0].head)) < 0:
                        env.set(head_args(tg2[0].head), hold)
                else:
                    vt: str = inf_ty_safe(m, env, vg[0])
                    inf_env_set_opt(env, head_args(tg2[0].head), vt)
            elif (len(tg2) == 1 and len(vg) == 1 and tg2[0].kind == "BIN" and
                    tg2[0].head == "Subscript" and len(tg2[0].kids) == 2):
                # R74 P0 283：下标写目标的容器元素槽加宽（stage0 merge_elem/
                # widen_slot）：c[1] = 0.5 使局部 c 的窄类型 list[int] ->
                # list[float]，调用点实参证据随之更新。
                vt2: str = inf_ty_safe(m, env, vg[0])
                if vt2 != "" and vt2 != "unknown":
                    base2: Node = tg2[0].kids[0]
                    if base2.kind == "LEAF" and base2.head[0:5] == "Name(":
                        vi2: int = env.find(head_args(base2.head))
                        if vi2 >= 0:
                            nw2: str = aug_widen_container(env.tys[vi2], vt2)
                            if nw2 != "" and nw2 != env.tys[vi2]:
                                env.set(head_args(base2.head), nw2)
        elif k == "LEAF" and st.head[0:11] == "ImportFrom(":
            # R60 T-COV B04：函数体内 from-import collections 构造型成员。
            inf_coll_bind(env, st)
        elif k == "FUNCDEF":
            # R59 T-COV cov-unk：嵌套 def 是局部函数值（stage0 typecheck 给
            # 它 func(形参...) -> 返回 的类型文本）；登记到局部窄环境，返回
            # 推断/函数值调用点才能拿到返回类型。同名 def 不唯一时不登记。
            #
            # R87：**唯一**的嵌套 def（同一作用域内同名 def 只有一个）即使
            # 它自己的返回类型此刻还没推断出来，也要登记成函数值类型：
            # 闭包工厂（`def make(): def inc(): ...; return inc`）的返回
            # 类型正是这个嵌套 def 的函数类型。此前这里要求 rf != ""
            # （已推断的返回类型），而返回类型要到 infer_returns_mod 才有，
            # 于是闭包工厂的返回类型永远推不出来 → 调用点只能 fail-closed
            # 成 "indirect call"。
            #
            # 口径：rf == "" 时按「未注解且无 return」= unknown 的返回类型
            # 登记（stage0 typecheck 的 ret == null → unknown 口径，见
            # infer_returns_mod 里的同一分支）；rf 已有值时按已有值登记。
            # 形参有洞（pf[k] == ""）时不登记（洞未回填 → 函数值不可定型）。
            nmf: str = head_args(st.head)
            # R89：按（名字, 行）定位本作用域的 def；同名 def 在不同作用域
            # （多个闭包工厂里的 get/inc/add）不再是歧义。
            ff: int = inf_fn_find_node(m, st)
            if ff > 0:
                pf: list[str] = m.fn_params[ff - 1]
                rf: str = m.fn_rets[ff - 1]
                okf: int = 1
                kf: int = 0
                # R89：脱糖合成的 lambda 的未注解形参是 stage0 第一阶段的
                # unknown（不是待回填的洞）：`lambda y: x + y` 的形参没有调用
                # 点证据，若按洞拒绝登记，返回函数值的工厂（h = lambda x:
                # (lambda y: x + y)）的返回类型永远推不出来，外层再调用就退
                # 化成 indirect call。这里只在构造类型文本时按 unknown 视图
                # 登记，不回写 m.fn_params（后续轮次的调用点证据回填仍有效）。
                synth_lam: int = 0
                if nmf[0:18] == "__pyadamas$lambda_":
                    synth_lam = 1
                while kf < len(pf):
                    if pf[kf] == "":
                        okf = 0
                    kf += 1
                # R89：未注解形参的**用户嵌套 def** 也按 stage0 第一阶段的
                # unknown 视图登记函数值类型。闭包工厂返回两层嵌套 def 时，
                # 内层 def 的形参常没有直接调用点证据（形参由外层装饰器/工厂
                # 传入），按洞拒绝登记会让工厂返回类型退成 unknown，外层
                # `make(100)(base)` / `@make_adder(100)` 的调用点只能 fail-closed
                # 成 indirect call。只在构造类型文本时用 unknown 视图，不回写
                # m.fn_params（后续调用点证据回填仍有效）。
                if okf == 0:
                    # 只对**嵌套** def（含脱糖合成的 lambda/gen）用 unknown 视图；
                    # 模块级 def 的全局类型由 gty/setup_globals 定稿，提前登记成
                    # func(...)->unknown 会让 `b = mk(35, 0.5)` 的全局 b 先落成
                    # unknown（之后不再被 setup_globals 修正），调用点实参洞填不上。
                    if (gfind(m, nmf) < 0 or nmf[0:18] == "__pyadamas$lambda_" or
                            nmf[0:15] == "__pyadamas$gen_"):
                        synth_lam = 1
                if synth_lam == 1:
                    saved_pf: list[str] = m.fn_params[ff - 1]
                    view_pf: list[str] = []
                    kf = 0
                    while kf < len(saved_pf):
                        if saved_pf[kf] == "":
                            view_pf.append("unknown")
                        else:
                            view_pf.append(saved_pf[kf])
                        kf += 1
                    m.fn_params[ff - 1] = view_pf
                    env.set(nmf, inf_fn_fty(m, ff, rf))
                    m.fn_params[ff - 1] = saved_pf
                elif okf == 1:
                    env.set(nmf, inf_fn_fty(m, ff, rf))
        elif k == "FOR":
            tg3: list[Node] = maybe_grp(st, "target:")
            ig: list[Node] = maybe_grp(st, "iter:")
            if len(tg3) == 1 and len(ig) == 1 and tg3[0].kind == "LEAF" and tg3[0].head[0:5] == "Name(":
                ity: str = inf_ty_safe(m, env, ig[0])
                ety: str = inf_iter_elem_ty(ity)
                if ety != "":
                    env.set(head_args(tg3[0].head), ety)
            # R60 B13：for i, v in enumerate/zip(...)（2 名元组目标）的逐元素
            # 类型（stage0 typecheck 的 tuple 目标定型；快路径元素类型按 lower
            # 的 ety 口径，与 stage0 实测槽类型一致）。
            if (len(tg3) == 1 and len(ig) == 1 and tg3[0].kind == "SEQ" and
                    tg3[0].head == "Tuple" and len(tg3[0].kids) == 2):
                pty: list[str] = for_pair_target_tys(m, env, ig[0],
                                                     inf_ty_safe(m, env, ig[0]))
                if len(pty) == 2:
                    pj: int = 0
                    while pj < 2:
                        ck2: Node = tg3[0].kids[pj]
                        if ck2.kind == "LEAF" and ck2.head[0:5] == "Name(":
                            inf_env_set_opt(env, head_args(ck2.head), pty[pj])
                        pj += 1
            inf_collect_locals(m, env, grp(st, "body:"))
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                inf_collect_locals(m, env, og)
        elif k == "IF" or k == "WHILE" or k == "TRY" or k == "WITH":
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab == "body:" or lab == "orelse:" or lab[0:7] == "except " or lab == "finally:":
                    inf_collect_locals(m, env, st.groups[j].kids)
                j += 1
            if k == "TRY":
                inf_collect_locals(m, env, st.elsebody)
        i += 1


def inf_body_node(stmts: list[Node]) -> Node:
    # 伪模块节点：把语句列表包成可递归的 Node（仅推断内部用）。
    n: Node = Node()
    n.kind = "SEQ"
    n.head = "InferBody"
    i: int = 0
    while i < len(stmts):
        n.kids.append(stmts[i])
        i += 1
    return n


def inf_global_names(body: list[Node], m: IrMod) -> None:
    # 模块级赋值/for 目标名（stage0 全局表需要；仅推断期占位）。
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "LABELED" and st.head == "Assign":
            tg0: list[Node] = maybe_grp(st, "target:")
            if len(tg0) == 1 and tg0[0].kind == "LEAF" and tg0[0].head[0:5] == "Name(":
                nm0: str = head_args(tg0[0].head)
                if gfind(m, nm0) < 0:
                    m.globals_n.append(nm0)
                    m.globals_t.append("")
        elif st.kind == "FOR":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and tg[0].kind == "LEAF" and tg[0].head[0:5] == "Name(":
                nm: str = head_args(tg[0].head)
                if gfind(m, nm) < 0:
                    m.globals_n.append(nm)
                    m.globals_t.append("")
            inf_global_names(grp(st, "body:"), m)
        elif st.kind == "IF" or st.kind == "WHILE" or st.kind == "TRY" or st.kind == "WITH":
            j: int = 0
            while j < len(st.groups):
                inf_global_names(st.groups[j].kids, m)
                j += 1
            if st.kind == "TRY":
                inf_global_names(st.elsebody, m)
        i += 1


def inf_empty_list_hole(n: Node) -> str:
    if n.kind == "SEQ" and n.head == "List" and len(n.kids) == 0:
        return "list[unknown]"
    if n.kind == "SEQ" and n.head == "Dict" and len(n.kids) == 0:
        return "dict[unknown, unknown]"
    return ""


def imp_rhs_ext_ty(n: Node, pn: list[str], pt: list[str], ns: list[str],
                   ts: list[str], ci: Cls, cn: list[str], cty: list[str],
                   ctx: str) -> str:
    # R86：隐式字段初值的扩展定型（lower_import.imp_rhs_ty 的首个分派点）。
    # 返回 "" = 本助手不处理，交回原分支；unknown = 动态对象装箱字段。
    k: str = n.kind
    h: str = n.head
    if k == "LABELED" and h == "Dict":
        return "unknown"
    if k == "SEQ" and h == "Set":
        return "unknown"
    if k == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head[0:5] == "Name(":
            cnm: str = head_args(fk[0].head)
            # 内建标量构造/查询的返回类型（len(items)、str(n)、int(x)…）。
            if cnm == "len" or cnm == "ord" or cnm == "int":
                return IR_INT
            if cnm == "float":
                return IR_FLOAT
            if cnm == "str" or cnm == "chr" or cnm == "repr" or cnm == "format":
                return IR_STR
            if cnm == "bytes":
                return "bytes"
            # 容器构造器返回动态对象（元素类型由使用点决定）。
            if cnm == "list" or cnm == "dict" or cnm == "set" or cnm == "tuple" or cnm == "frozenset" or cnm == "range" or cnm == "object" or cnm == "bytearray":
                return "unknown"
        return ""
    if k == "BIN" and h == "Subscript":
        bt: str = imp_rhs_ty(n.kids[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        if bt == IR_STR:
            return IR_STR
        if ty_is_list_ty(bt) == 1:
            return list_inner_ty(bt)
        dv: str = dict_val_ty(bt)
        if dv != "":
            return dv
        return ""
    if k == "LABELED" and h == "IfExp":
        bt1: str = imp_rhs_ty(grp(n, "body:")[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        bt2: str = imp_rhs_ty(grp(n, "orelse:")[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        if bt1 == bt2:
            return bt1
        if (bt1 == IR_INT or bt1 == IR_BOOL) and (bt2 == IR_INT or bt2 == IR_BOOL):
            return IR_INT
        if bt1 == "unknown" or bt2 == "unknown":
            return "unknown"
        return ""
    return ""


def inf_scan_append_evidence(m: IrMod, gty: Env, n: Node, enames: list[str],
                             emulti: list[int], etypes: list[str]) -> None:
    # 空 list 全局的类型洞证据：name.append(expr)。
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        if len(fk) == 1 and fk[0].kind == "BIN" and fk[0].head[0:11] == "Attribute(.":
            attr: str = fk[0].head[11:len(fk[0].head) - 1]
            b: Node = fk[0].kids[0]
            if attr == "append" and len(args) == 1 and b.kind == "LEAF" and b.head[0:5] == "Name(":
                nm: str = head_args(b.head)
                vi: int = -1
                i: int = 0
                while i < len(enames):
                    if enames[i] == nm:
                        vi = i
                    i += 1
                if vi >= 0:
                    et: str = inf_ty_safe(m, gty, args[0])
                    if et == "":
                        emulti[vi] = 1
                    else:
                        etypes[vi] = inf_join(etypes[vi], et)
                        if etypes[vi] == "":
                            emulti[vi] = 1
    i2: int = 0
    while i2 < len(n.kids):
        inf_scan_append_evidence(m, gty, n.kids[i2], enames, emulti, etypes)
        i2 += 1
    j2: int = 0
    while j2 < len(n.groups):
        gk: list[Node] = n.groups[j2].kids
        i3: int = 0
        while i3 < len(gk):
            inf_scan_append_evidence(m, gty, gk[i3], enames, emulti, etypes)
            i3 += 1
        j2 += 1


def inf_globals_narrow(m: IrMod, body: list[Node], gty: Env) -> None:
    # 模块作用域窄类型表（推断期临时用；结束后清空，真实定型在 setup_globals）。
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "FUNCDEF":
            nm: str = head_args(st.head)
            fi: int = fn_find(m, nm)
            if fi > 0 and gfind(m, nm) < 0:
                m.globals_n.append(nm)
                m.globals_t.append(fn_fty(m, fi))
        elif st.kind == "CLASSDEF":
            nm2: str = head_args(st.head)
            if gfind(m, nm2) < 0:
                m.globals_n.append(nm2)
                m.globals_t.append(nm2)
        elif st.kind == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and tg[0].kind == "LEAF" and tg[0].head[0:5] == "Name(":
                at: str = inf_ann_safe(grp(st, "annotation:")[0])
                if at != "" and gfind(m, head_args(tg[0].head)) < 0:
                    m.globals_n.append(head_args(tg[0].head))
                    m.globals_t.append(at)
        i += 1
    inf_global_names(body, m)
    i = 0
    while i < len(m.globals_n):
        gty.set(m.globals_n[i], m.globals_t[i])
        i += 1
    rnd: int = 0
    while rnd < 2:
        i = 0
        while i < len(body):
            st = body[i]
            if st.kind == "LABELED" and st.head == "Assign":
                tg2: list[Node] = maybe_grp(st, "target:")
                vg: list[Node] = maybe_grp(st, "value:")
                if len(tg2) == 1 and len(vg) == 1 and tg2[0].kind == "LEAF" and tg2[0].head[0:5] == "Name(":
                    gi: int = gfind(m, head_args(tg2[0].head))
                    if gi >= 0 and m.globals_t[gi] == "":
                        vt: str = inf_empty_list_hole(vg[0])
                        if vt == "":
                            vt = inf_ty_safe(m, gty, vg[0])
                        if vt != "":
                            m.globals_t[gi] = vt
                            gty.set(m.globals_n[gi], vt)
            i += 1
        rnd += 1
    # 空 list 全局的 append 证据细化（仅为调用点实参定型）。
    enames: list[str] = []
    emulti: list[int] = []
    etypes: list[str] = []
    i = 0
    while i < len(m.globals_n):
        if m.globals_t[i] == "list[unknown]":
            enames.append(m.globals_n[i])
            emulti.append(0)
            etypes.append("")
        i += 1
    if len(enames) > 0:
        inf_scan_append_evidence(m, gty, inf_body_node(body), enames, emulti, etypes)
        i = 0
        while i < len(enames):
            if emulti[i] == 0 and etypes[i] != "":
                gi2: int = gfind(m, enames[i])
                if gi2 >= 0:
                    m.globals_t[gi2] = "list[" + etypes[i] + "]"
                    gty.set(enames[i], m.globals_t[gi2])
            i += 1


# ── 调用点证据 ────────────────────────────────────────────────────
EV_FI: list[int] = []
EV_POS: list[int] = []
EV_TY: list[str] = []
EV_BAD: list[int] = []


def infer_ev_reset() -> None:
    while len(EV_FI) > 0:
        EV_FI.pop()
    while len(EV_POS) > 0:
        EV_POS.pop()
    while len(EV_TY) > 0:
        EV_TY.pop()
    while len(EV_BAD) > 0:
        EV_BAD.pop()


def infer_ev_bad(fi: int) -> None:
    i: int = 0
    while i < len(EV_BAD):
        if EV_BAD[i] == fi:
            return
        i += 1
    EV_BAD.append(fi)


def infer_ev_add(fi: int, pos: int, ty: str) -> None:
    EV_FI.append(fi)
    EV_POS.append(pos)
    EV_TY.append(ty)


def inf_scan_calls_scope(m: IrMod, env: Env, stmts: list[Node],
                         local_fis: list[int], local_names: list[str]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        # R89：装饰器重绑定按语句顺序推进：先用当前（装饰前）的类型记 D 的
        # 形参证据，再把目标名更新成 D 的返回类型（链式装饰器下一层看到的是
        # 上一层包装后的类型，stage0 typecheck 从下到上重绑定的同一口径）。
        if st.kind == "LABELED" and st.head == "Assign":
            vs: list[Node] = maybe_grp(st, "value:")
            if len(vs) == 1 and decor_apply_shape(vs[0]) == 1:
                inf_scan_calls_node(m, env, vs[0], local_fis, local_names)
                tg: list[Node] = maybe_grp(st, "target:")
                if (len(tg) == 1 and tg[0].kind == "LEAF" and
                        tg[0].head[0:5] == "Name("):
                    vt: str = decor_call_ret_ty(m, env, vs[0])
                    if vt != "":
                        env.set(head_args(tg[0].head), vt)
                i += 1
                continue
        inf_scan_calls_node(m, env, st, local_fis, local_names)
        i += 1


def decor_call_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    # R89：装饰器应用 `D(f)` 之后被装饰名的类型 = D 的返回类型（stage0
    # typecheck 逐层重绑定口径）。D 是简单名字且已登记 def 时直接读 m.fn_rets，
    # 避免「实参正是被重绑定的同名全局」时递归解析调用返回类型而拿不到
    # （链式变参包装的下一层装饰器会因此把形参推成上一层未包装的签名）。
    fs: list[Node] = maybe_grp(n, "func:")
    if len(fs) == 1 and fs[0].kind == "LEAF" and fs[0].head[0:5] == "Name(":
        dfi: int = fn_find(m, head_args(fs[0].head))
        if dfi > 0:
            r: str = m.fn_rets[dfi - 1]
            if r != "":
                return r
    return inf_ty_safe(m, env, n)


def inf_scan_calls_node(m: IrMod, env: Env, n: Node,
                        local_fis: list[int], local_names: list[str]) -> None:
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF":
        return
    # 生成器表达式的合成调用也是类型证据，特别是 list[float] 不能当 list[unknown] 读取。
    if n.kind == "CALL" or (n.kind == "LABELED" and n.head == "Call" and desugar_call_ok(n) == 1):
        inf_scan_one_call(m, env, n, local_fis, local_names)
    i: int = 0
    while i < len(n.kids):
        inf_scan_calls_node(m, env, n.kids[i], local_fis, local_names)
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            inf_scan_calls_node(m, env, gk[ii], local_fis, local_names)
            ii += 1
        j += 1


def inf_scan_one_call(m: IrMod, env: Env, n: Node,
                      local_fis: list[int], local_names: list[str]) -> None:
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return
    fn0: Node = fk[0]
    if fn0.kind != "LEAF" or fn0.head[0:5] != "Name(":
        return
    cnm: str = head_args(fn0.head)
    fi: int = -1
    i: int = 0
    while i < len(local_names):
        if local_names[i] == cnm:
            fi = local_fis[i]
        i += 1
    if fi < 0:
        fi = fn_find(m, cnm)
    if fi <= 0:
        return
    # R63 T-COV B12：关键字实参按形参名记证据（此前任何关键字都把整个调用点
    # 判为坏证据，suffix("hi") 的位置证据会被 render(..., tag="?") 一起废掉）。
    pn_t: list[str] = []
    if fi > 0 and fi <= len(m.fn_nodes):
        pn_t = abi_param_names(m.fn_nodes[fi - 1])
    j: int = 0
    while j < len(n.groups):
        lab: str = n.groups[j].label
        if lab[0:8] == "keyword ":
            if lab == "keyword **:":
                infer_ev_bad(fi)
                return
            knm: str = lab[8:len(lab) - 1]
            ki: int = -1
            kk: int = meth_nposonly(m.fn_nodes[fi - 1], 0)
            while kk < len(pn_t):
                if pn_t[kk] == knm:
                    ki = kk
                kk += 1
            kv: list[Node] = n.groups[j].kids
            if ki < 0 or len(kv) != 1:
                infer_ev_bad(fi)
                return
            kt: str = inf_ty_safe(m, env, kv[0])
            if kt == "":
                infer_ev_bad(fi)
                return
            infer_ev_add(fi, ki, kt)
        j += 1
    args: list[Node] = maybe_grp(n, "args:")
    k: int = 0
    pi: int = 0
    while k < len(args):
        an: Node = args[k]
        if an.kind == "BIN" and an.head == "Starred":
            # 定长 tuple 的 *展开：逐元素记位置证据（render(*pair())）；
            # 空 tuple 展开 0 项、不算坏证据（stage0 bind_args 允许）。
            inner: Node = an.kids[0]
            stt: str = inf_ty_safe(m, env, inner)
            if ty_is_tuple_ty(stt) == 1 and stt.find("...") < 0:
                ets: list[str] = tuple_elem_tys(stt)
                jj: int = 0
                while jj < len(ets):
                    infer_ev_add(fi, pi + jj, ets[jj])
                    jj += 1
                pi += len(ets)
                k += 1
                continue
            infer_ev_bad(fi)
            return
        at: str = inf_ty_safe(m, env, an)
        if at == "":
            infer_ev_bad(fi)
            return
        infer_ev_add(fi, pi, at)
        pi += 1
        k += 1


def infer_params_scope(m: IrMod, parent_env: Env, stmts: list[Node]) -> None:
    # 为一个作用域收集调用证据：本作用域直接声明的嵌套 def 表 + 全局函数。
    local_names: list[str] = []
    local_fis: list[int] = []
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "FUNCDEF":
            nm: str = head_args(st.head)
            fi: int = fn_find(m, nm)
            if fi > 0:
                local_names.append(nm)
                local_fis.append(fi)
        i += 1
    env: Env = inf_env_copy(parent_env)
    inf_collect_locals(m, env, stmts)
    inf_scan_calls_scope(m, env, stmts, local_fis, local_names)
    i = 0
    while i < len(stmts):
        st = stmts[i]
        if st.kind == "FUNCDEF":
            nm2: str = head_args(st.head)
            fi2: int = fn_find(m, nm2)
            if fi2 > 0:
                cenv: Env = inf_env_copy(env)
                pn: list[str] = abi_param_names(st)
                pt: list[str] = m.fn_params[fi2 - 1]
                k: int = 0
                while k < len(pn) and k < len(pt):
                    inf_env_set_opt(cenv, pn[k], pt[k])
                    k += 1
                infer_params_scope(m, cenv, grp(st, "body:"))
        i += 1


# ── 返回类型推断 ──────────────────────────────────────────────────
def inf_collect_rets(m: IrMod, stmts: list[Node], out: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "FUNCDEF" or st.kind == "CLASSDEF":
            i += 1
            continue
        if st.kind == "BIN" and st.head == "Return":
            out.append(st)
        else:
            inf_collect_rets_node(m, st, out)
        i += 1


def inf_collect_rets_node(m: IrMod, n: Node, out: list[Node]) -> None:
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF":
        return
    if n.kind == "BIN" and n.head == "Return":
        out.append(n)
        return
    i: int = 0
    while i < len(n.kids):
        inf_collect_rets_node(m, n.kids[i], out)
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            inf_collect_rets_node(m, gk[ii], out)
            ii += 1
        j += 1


def inf_ret_of_stmts(m: IrMod, env: Env, stmts: list[Node], is_method: int) -> str:
    rets: list[Node] = []
    inf_collect_rets(m, stmts, rets)
    if len(rets) == 0:
        if is_method == 1:
            return "unknown"
        return IR_NONE
    out: str = ""
    first: int = 1
    i: int = 0
    while i < len(rets):
        r: Node = rets[i]
        rt: str = IR_NONE
        if len(r.kids) > 0:
            rt = inf_ty_safe(m, env, r.kids[0])
            if rt == "":
                return ""
        if first == 1:
            out = rt
            first = 0
        else:
            out = inf_join(out, rt)
            if out == "":
                return ""
        i += 1
    return out


def infer_returns_mod(m: IrMod, gty: Env) -> int:
    ch: int = 0
    fi: int = 0
    while fi < len(m.fn_nodes):
        if inf_ret_refinable(m.fn_rets[fi]) == 1:
            node: Node = m.fn_nodes[fi]
            env: Env = inf_env_copy(gty)
            pn: list[str] = abi_param_names(node)
            pt: list[str] = m.fn_params[fi]
            k: int = 0
            while k < len(pn) and k < len(pt):
                inf_env_set_opt(env, pn[k], pt[k])
                k += 1
            body: list[Node] = grp(node, "body:")
            inf_collect_locals(m, env, body)
            refine_empty_locals(m, env, body, [])
            rets0: list[Node] = []
            inf_collect_rets(m, body, rets0)
            if m.fn_rets[fi] == "" and len(rets0) == 0 and m.fn_async[fi] == 0 and m.fn_gen[fi] == 0:
                # stage0 typecheck：未注解且无 return 语句 → FuncInfo.ret 保持
                # null → IRFunction.ret（ABI）是 unknown，而类型文本/调用点类型
                # 按 None（stage0 lower 的 info->ret 空分支 + type_name 的
                # "ret ? ... : None" 口径 = 262 的 ABI-ret/call-ret 两表）。
                m.fn_rets[fi] = "unknown"
                m.fn_ret_null[fi] = 1
                ch += 1
            else:
                rt: str = inf_ret_of_stmts(m, env, body, 0)
                if rt != "" and rt != m.fn_rets[fi]:
                    take: int = 0
                    if m.fn_rets[fi] == "":
                        take = 1
                    elif ty_is_tuple_ty(rt) == 1 and rt.find("...") < 0:
                        take = 1
                    elif (m.fn_rets[fi][0:5] == "func(" and rt[0:5] == "func(" and
                          m.fn_rets[fi] != ""):
                        # R89：第一轮把函数值返回类型记成 func(...) -> unknown
                        # （返回的嵌套 def 自身返回类型还没定稿）；嵌套 def 定稿
                        # 后这里再用更具体的函数值类型覆盖。两层闭包工厂
                        # （带参装饰器工厂 `@make_adder(100)`）的调用点类型靠它
                        # 从 unknown 收敛到 func(...)->R。
                        oldp: list[str] = ty_func_parts(m.fn_rets[fi])
                        if len(oldp) > 0 and oldp[len(oldp) - 1] == "unknown":
                            take = 1
                    if take == 1:
                        m.fn_rets[fi] = rt
                        ch += 1
        fi += 1
    return ch


def inf_ret_refinable(old: str) -> int:
    # R89：需要（或可能需要）重新推断返回类型的函数：空注解 / 变长 unknown
    # 元组洞 / **嵌套 def 尚未定稿时的 func(...) -> unknown 快照**。只放宽
    # 最后一种可证伪快照，已定稿的精确类型不再重算。
    if old == "" or old == "tuple[unknown, ...]":
        return 1
    if old[0:5] == "func(":
        parts: list[str] = ty_func_parts(old)
        if len(parts) > 0 and parts[len(parts) - 1] == "unknown":
            return 1
    return 0


def inf_is_hole_ty(t: str) -> int:
    # R59 T-COV cov-unk：裸容器注解（list/dict/tuple/set 的裸名 => 元素洞）
    # 在 stage0 typecheck 里是「待填洞」，由调用点实参类型单类型收敛填充。
    if t == "":
        return 1
    if t == "list[unknown]" or t == "dict[unknown, unknown]":
        return 1
    return 0


def inf_hole_fill_ok(hole: str, ty: str) -> int:
    # 洞填充的外壳一致性：list 洞只能收敛成 list[...]，dict 洞只能收敛成 dict[...]
    # （stage0 fill_holes_recursive 同口径；外壳不同不猜，保持 fail-closed）。
    if hole == "list[unknown]":
        if ty[0:5] == "list[":
            return 1
        return 0
    if hole == "dict[unknown, unknown]":
        if ty[0:5] == "dict[":
            return 1
        return 0
    return 1


def infer_params_mod(m: IrMod, gty: Env) -> int:
    infer_ev_reset()
    if inf_needs_call_evidence(m) == 0:
        return 0
    infer_params_scope(m, gty, m.mod_body)
    ch: int = 0
    i: int = 0
    while i < len(EV_FI):
        fi: int = EV_FI[i]
        pos: int = EV_POS[i]
        bad: int = 0
        j: int = 0
        while j < len(EV_BAD):
            if EV_BAD[j] == fi:
                bad = 1
            j += 1
        if bad == 0 and fi > 0 and fi <= len(m.fn_params):
            pt: list[str] = m.fn_params[fi - 1]
            # 内层 genexpr 首轮的 generator[unknown] 是占位符。只对合成函数
            # 允许下一轮细化，显式声明的用户形参始终不改。
            synthetic: int = 0
            if m.fn_gen_pending[fi - 1] == 1 and m.fn_names[fi - 1][0:15] == "__pyadamas$gen_":
                synthetic = 1
            if pos < len(pt) and (inf_is_hole_ty(pt[pos]) == 1 or
                                  (synthetic == 1 and pt[pos] == "generator[unknown]") or
                                  pt[pos] == "generator[unknown]"):
                ty: str = EV_TY[i]
                agree: int = 1
                j = 0
                while j < len(EV_FI):
                    if EV_FI[j] == fi and EV_POS[j] == pos and EV_TY[j] != ty:
                        agree = 0
                    j += 1
                if agree == 1 and ty != "" and ty != pt[pos] and inf_hole_fill_ok(pt[pos], ty) == 1:
                    pt[pos] = ty
                    if synthetic == 1:
                        refine_genexpr_y(m, fi - 1)
                    elif async_genexpr_def(m.fn_nodes[fi - 1]) == 1:
                        refine_async_genexpr(m, fi - 1)
                    ch += 1
        i += 1
    return ch


# ── 方法 ──────────────────────────────────────────────────────────
def infer_method_returns(m: IrMod, gty: Env) -> int:
    ch: int = 0
    ci: int = 0
    while ci < len(CLASSES):
        cl: Cls = CLASSES[ci]
        mj: int = 0
        while mj < len(cl.method_defs):
            if cl.method_rets[mj] == "":
                node: Node = cl.method_defs[mj]
                env: Env = inf_env_copy(gty)
                pn: list[str] = cl.method_pnames[mj]
                pt: list[str] = cl.method_ptys[mj]
                k: int = 0
                # R87：@classmethod 的首参是 cls（类对象），不是实例。
                cmkind: int = 0
                if mj < len(cl.method_kinds):
                    cmkind = cl.method_kinds[mj]
                while k < len(pn) and k < len(pt):
                    ty: str = pt[k]
                    if k == 0 and cmkind != 1:
                        ty = cl.name
                        if cmkind == 2:
                            ty = "type[" + cl.name + "]"
                    inf_env_set_opt(env, pn[k], ty)
                    k += 1
                body: list[Node] = grp(node, "body:")
                inf_collect_locals(m, env, body)
                refine_empty_locals(m, env, body, [])
                rt: str = inf_ret_of_stmts(m, env, body, 1)
                if rt != "":
                    cl.method_rets[mj] = rt
                    ch += 1
            mj += 1
        ci += 1
    return ch


def inf_name_used(body: list[Node], nm: str) -> int:
    i: int = 0
    while i < len(body):
        if inf_name_used_node(body[i], nm) == 1:
            return 1
        i += 1
    return 0


def inf_name_used_node(n: Node, nm: str) -> int:
    if n.kind == "LEAF" and n.head[0:5] == "Name(" and head_args(n.head) == nm:
        return 1
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF":
        return 0
    i: int = 0
    while i < len(n.kids):
        if inf_name_used_node(n.kids[i], nm) == 1:
            return 1
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            if inf_name_used_node(gk[ii], nm) == 1:
                return 1
            ii += 1
        j += 1
    return 0


def infer_unknown_unused_methods(m: IrMod) -> None:
    # stage0 实测口径：未注解、方法体内从未引用的方法形参 → unknown 槽
    # （__exit__(self, t, v, tb)）。仅此一条；被引用但无证据的仍 fail-closed。
    ci: int = 0
    while ci < len(CLASSES):
        cl: Cls = CLASSES[ci]
        mj: int = 0
        while mj < len(cl.method_defs):
            node: Node = cl.method_defs[mj]
            pn: list[str] = cl.method_pnames[mj]
            pt: list[str] = cl.method_ptys[mj]
            body: list[Node] = grp(node, "body:")
            k: int = 0
            while k < len(pn) and k < len(pt):
                if k > 0 and pt[k] == "":
                    if inf_name_used(body, pn[k]) == 0:
                        pt[k] = "unknown"
                k += 1
            mj += 1
        ci += 1


def infer_sync_class_tables(m: IrMod) -> None:
    ci: int = 0
    while ci < len(CLASSES):
        cl: Cls = CLASSES[ci]
        mj: int = 0
        while mj < len(cl.methods):
            if cl.methods[mj] == "__init__":
                while len(cl.init_ptys) > 0:
                    cl.init_ptys.pop()
                k: int = 1
                while k < len(cl.method_ptys[mj]):
                    cl.init_ptys.append(cl.method_ptys[mj][k])
                    k += 1
            mj += 1
        # R63 T-COV B12：方法形参/返回推断结果回灌继承查找表（prescan 建的
        # lk_* 是推断前的快照；调用点的实参绑定与返回类型要用定稿值）。
        pos: int = 0
        while pos < len(cl.lk_names):
            # 继承项也来自预扫描快照；按 MRO 已选定的定义者回填，不重选槽。
            if cl.lk_owner[pos] <= -2:
                # R89：导入基类项（lk_owner = -2-pci）的签名来自模块接口，
                # 不参与本模块的方法体推断回填。
                pos += 1
                continue
            owner: Cls = CLASSES[cl.lk_owner[pos]]
            mj = cl.lk_own[pos]
            cl.lk_rets[pos] = owner.method_rets[mj]
            cl.lk_ptys[pos] = owner.method_ptys[mj]
            cl.lk_pnames[pos] = owner.method_pnames[mj]
            pos += 1
        # R89：构造形参表用**推断后**的 lk_* 表重算（prescan 快照里未注解
        # 形参还是 ""，继承构造点 FastConfig("f") 会误报类型不匹配）。
        ii: int = cls_lk_find(cl, "__init__")
        if ii >= 0 and cl.lk_owner[ii] >= 0:
            oi2: Cls = CLASSES[cl.lk_owner[ii]]
            oj2: int = cl.lk_own[ii]
            cl.init_meta = oi2.method_meta[oj2]
            while len(cl.init_pnames) > 0:
                cl.init_pnames.pop()
            while len(cl.init_ptys) > 0:
                cl.init_ptys.pop()
            k2: int = 1
            while k2 < len(cl.lk_pnames[ii]):
                cl.init_pnames.append(cl.lk_pnames[ii][k2])
                cl.init_ptys.append(cl.lk_ptys[ii][k2])
                k2 += 1
        ci += 1


def inf_fill_unknown(m: IrMod) -> None:
    # R59 T-COV cov-unk：推断后仍为 "" 的缺注解形参/返回按 stage0 口径记
    # unknown —— stage0 typecheck 的未标注形参默认就是 unknown，返回值在
    # join 不收敛/无证据时也保持 unknown。真实值面由 lower 的 unknown 域路径
    # 处理（处理不了的形态在 lower 内部 fail-closed，不会静默出 IR）。

    fi: int = 0
    while fi < len(m.fn_nodes):
        pt: list[str] = m.fn_params[fi]
        k: int = 0
        while k < len(pt):
            if pt[k] == "":
                pt[k] = "unknown"
            k += 1
        if m.fn_rets[fi] == "":
            m.fn_rets[fi] = "unknown"
        fi += 1
    ci: int = 0
    while ci < len(CLASSES):
        cl: Cls = CLASSES[ci]
        mj: int = 0
        while mj < len(cl.methods):
            pt2: list[str] = cl.method_ptys[mj]
            k2: int = 0
            while k2 < len(pt2):
                if pt2[k2] == "":
                    pt2[k2] = "unknown"
                k2 += 1
            if cl.method_rets[mj] == "":
                cl.method_rets[mj] = "unknown"
            mj += 1
        ci += 1


def infer_defaults_fn(m: IrMod, st: Node) -> None:
    fi: int = fn_find(m, head_args(st.head))
    if fi <= 0:
        return
    pt: list[str] = m.fn_params[fi - 1]
    meta: list[int] = abi_param_meta(st)
    npos: int = meta[0]
    nd: int = len(st.defaults)
    pi: int = 0
    kwc: int = 0
    k: int = 0
    while k < len(st.args_info) and k < len(pt):
        a: ArgRec = st.args_info[k]
        dn: Node = Node()
        if a.kind == "posonly" or a.kind == "arg":
            if meta[4 + pi] == 1:
                di: int = pi - (npos - nd)
                if di >= 0 and di < nd:
                    dn = st.defaults[di]
            pi += 1
        elif a.kind == "kwonly":
            if meta[4 + npos + kwc] == 1:
                if kwc < len(st.kw_defaults):
                    dn = st.kw_defaults[kwc]
                kwc += 1
        if a.ann.kind == "" and dn.head == "Constant(None)":
            pt[k] = "unknown"
        if pt[k] == "" and dn.kind != "":
            et: str = inf_ty_safe(m, Env(), dn)
            if et != "":
                pt[k] = et
        k += 1


def infer_defaults_stmts(m: IrMod, stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "FUNCDEF":
            infer_defaults_fn(m, st)
            infer_defaults_stmts(m, grp(st, "body:"))
        elif st.kind == "IF" or st.kind == "WHILE" or st.kind == "FOR" or st.kind == "TRY" or st.kind == "WITH":
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab == "body:" or lab == "orelse:" or lab[0:7] == "except " or lab == "finally:":
                    infer_defaults_stmts(m, st.groups[j].kids)
                j += 1
            if st.kind == "TRY":
                infer_defaults_stmts(m, st.elsebody)
        i += 1


def infer_defaults_mod(m: IrMod, body: list[Node]) -> None:
    infer_defaults_stmts(m, body)


def infer_missing_annot(m: IrMod, body: list[Node]) -> None:
    m.mod_body = body
    gty: Env = Env()
    inf_globals_narrow(m, body, gty)
    rounds: int = 0
    while rounds < 4:
        ch: int = 0
        ch += infer_returns_mod(m, gty)
        ch += infer_params_mod(m, gty)
        ch += infer_method_returns(m, gty)
        if ch == 0:
            break
        rounds += 1
    # R63 T-COV B12：调用点证据/return 推断之后，仍缺注解的形参若带字面量
    # 默认值 → 取默认值类型（suffix 的 tag="ok" 是 str；有调用证据的形参
    # 已定稿，不会被默认值覆盖，保证 override(3) 这类 int 证据优先）。
    infer_defaults_mod(m, body)
    infer_unknown_unused_methods(m)
    inf_fill_unknown(m)
    infer_sync_class_tables(m)
    # 清空推断期临时全局表：setup_globals 会按 stage0 口径重建。
    reset_globals(m)


def sup_ty_final(t: str) -> int:
    # R59 T-COV cov-unk：推断出的 unknown / 函数值类型允许进入 lower（stage0
    # 未标注形参/返回默认 unknown；嵌套 def 的值类型是 func(...) -> R）。值面
    # 由降级器的 unknown 域/函数值路径处理，处理不了时 lower 内部 fail-closed。

    if t == "unknown":
        return 1
    if t[0:5] == "func(":
        return 1
    # R60 covasync3：asyncio 原语（Event/Lock/Queue/Semaphore/Timeout/TaskGroup）
    # 与 task/future 是 RC 堆签名类型（stage0 traits heap）。
    if async_prim_heap(t) == 1:
        return 1
    return sup_ty(t)
