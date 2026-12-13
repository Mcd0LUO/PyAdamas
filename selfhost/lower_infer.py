# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_infer.py —— R57 T-COV covinf 新增段：缺注解形参/返回的窄推断
# （lower_mod2.py 的 lower_module_ir 调用；与 lower_ir/lower_decl/lower_expr 的
# 现有类型表衔接）。单文件 <=1200 行硬限。
# 顺序契约：lower_stmt2.py → lower_for_cls.py → lower_infer.py → lower_with.py →
# lower_mod.py → lower_mod2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── R57 T-COV covinf：缺注解推断（stage0 typecheck 的窄子集）──
# 语料是 stage0 的「推断风格」，而 canonical lower 是全注解驱动。本段在
# precompute 之后、setup_globals 之前运行：只为**可证明**的缺注解形参/返回
# 填类型，任何证据不足的形态保持 ""，由 infer_validate 统一 fail-closed（不
# 猜类型；唯一例外是「方法体内从未引用的未注解形参」按 stage0 实测口径记
# unknown）。
#
# 推断口径（与 stage0 对齐的窄子集）：
#   * 未注解返回：函数体（跳过嵌套 def/class）所有 return 表达式类型 join；
#     无 return → 模块函数记 None，方法记 unknown（stage0 classdef.cpp：未标
#     注方法 ret 由 body 检查回填，无 return 时不回填 → unknown）。
#   * 未注解形参：声明作用域内调用点实参类型证据；全部同类且非空才填。
#     关键字实参/*args 证据不完整 → 该函数整体放弃（fail-closed）。
#   * 局部/全局窄类型环境：注解绑定 + 简单赋值 + for 目标 + 空 list 的
#     append 证据（仅为调用点实参定型服务；真实全局定型仍由 setup_globals
#     负责，本段结束清空临时表）。
#   * 方法：只做「方法体内从未引用 → unknown」这一条 stage0 实测口径
#     （__exit__ 的 (t, v, tb) 形态）。

def inf_ann_safe(n: Node) -> str:
    # 缺注解 → ""；已注解沿用 ann_ty（未建模形态照旧抛 fail-closed）。
    if n.kind == "":
        return ""
    return ann_ty(n)


def inf_ret_or_empty(n: Node) -> str:
    # 未注解返回 → ""（推断期回填）；已注解沿用 ann_ty。
    rg: list[Node] = maybe_grp(n, "returns:")
    if len(rg) == 0:
        return ""
    return ann_ty(rg[0])


def inf_env_copy(src: Env) -> Env:
    out: Env = Env()
    i: int = 0
    while i < len(src.names):
        out.names.append(src.names[i])
        out.tys.append(src.tys[i])
        i += 1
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


def inf_coll_bind(env: Env, st: Node) -> None:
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
        if coll_is_member(md0, st.labels[j0]) == 1:
            nm0: str = st.labels[j0]
            if j0 < len(st.imp_names):
                nm0 = st.imp_names[j0]
            inf_env_set_opt(env, nm0, coll_glob_ty(st.labels[j0]))
        j0 += 1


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
            nmf: str = head_args(st.head)
            ff: int = fn_find(m, nmf)
            if ff > 0 and fn_name_count(m, nmf) == 1:
                pf: list[str] = m.fn_params[ff - 1]
                rf: str = m.fn_rets[ff - 1]
                okf: int = 1
                kf: int = 0
                while kf < len(pf):
                    if pf[kf] == "":
                        okf = 0
                    kf += 1
                if rf == "":
                    okf = 0
                if okf == 1:
                    env.set(nmf, fn_fty(m, ff))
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
        inf_scan_calls_node(m, env, stmts[i], local_fis, local_names)
        i += 1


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
        if m.fn_rets[fi] == "":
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
            if len(rets0) == 0 and m.fn_async[fi] == 0 and m.fn_gen[fi] == 0:
                # stage0 typecheck：未注解且无 return 语句 → FuncInfo.ret 保持
                # null → IRFunction.ret（ABI）是 unknown，而类型文本/调用点类型
                # 按 None（stage0 lower 的 info->ret 空分支 + type_name 的
                # "ret ? ... : None" 口径 = 262 的 ABI-ret/call-ret 两表）。
                m.fn_rets[fi] = "unknown"
                m.fn_ret_null[fi] = 1
                ch += 1
            else:
                rt: str = inf_ret_of_stmts(m, env, body, 0)
                if rt != "":
                    m.fn_rets[fi] = rt
                    ch += 1
        fi += 1
    return ch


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
                                  (synthetic == 1 and pt[pos] == "generator[unknown]")):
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
                while k < len(pn) and k < len(pt):
                    ty: str = pt[k]
                    if k == 0:
                        ty = cl.name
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
        mj = 0
        while mj < cl.own_n:
            nm: str = cl.methods[mj]
            pos: int = cls_lk_find(cl, nm)
            if pos >= 0:
                cl.lk_rets[pos] = cl.method_rets[mj]
                cl.lk_ptys[pos] = cl.method_ptys[mj]
                cl.lk_pnames[pos] = cl.method_pnames[mj]
            mj += 1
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
    while len(m.globals_n) > 0:
        m.globals_n.pop()
    while len(m.globals_t) > 0:
        m.globals_t.pop()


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


def infer_validate(m: IrMod) -> None:
    # 推断收尾后的 fail-closed 检查：仍为 "" 的缺注解或不可支持类型一律拒绝
    # （错误文本沿用既有桶口径，便于 corpus 工具归因）。
    # R80：洞填充可能覆盖 async 函数的返回外壳，先补回 coroutine[...]/asyncgen[...]。
    async_retype_rets(m)
    fi: int = 0
    while fi < len(m.fn_nodes):
        node: Node = m.fn_nodes[fi]
        nm: str = m.fn_names[fi]
        pn: list[str] = abi_param_names(node)
        pt: list[str] = m.fn_params[fi]
        k: int = 0
        while k < len(pn) and k < len(pt):
            if pt[k] == "":
                unsup("cannot infer parameter type of " + nm + "." + pn[k])
            # R59 T-COV cov-unk：推断出的 unknown / func(...) 允许进入 lower；
            # 其余不可支持类型仍 fail-closed。

            if sup_ty_final(pt[k]) == 0:
                unsup("non-int parameter type " + pt[k])
            k += 1
        if m.fn_rets[fi] == "":
            unsup("cannot infer return type of " + nm)
        # R59 T-COV B08：生成器函数 fn_rets 是 generator[元素类型]（与协程同占
        # 双函数槽，fn_async 也置 1；先按 fn_gen 分流校验）。
        if fi < len(m.fn_gen) and m.fn_gen[fi] == 1:
            gie: str = gen_decl_elem_ty(m.fn_rets[fi])
            if gie == "":
                gen_unsup("generator element type")
            if sup_ty_final(gie) == 0:
                gen_unsup("generator element type " + gie)
            fi += 1
            continue
        # R57 T-COV async：协程函数的 fn_rets 是 coroutine[元素类型]；校验元素
        # 类型面（fail-closed 文本沿用 async function 归桶）。
        if fi < len(m.fn_async) and m.fn_async[fi] == 1:
            # R80 asyncgen：fn_rets 是 asyncgen[Y]，校验元素类型面（unknown 放行）。
            if ty_is_asyncgen(m.fn_rets[fi]) == 1:
                agie: str = asyncgen_inner(m.fn_rets[fi])
                if agie == "":
                    async_unsup()
                if agie != "unknown" and sup_ty_final(agie) == 0:
                    async_unsup()
                fi += 1
                continue
            inner: str = coroutine_inner(m.fn_rets[fi])
            if inner == "":
                async_unsup()
            if sup_ty_final(inner) == 0:
                async_unsup()
            fi += 1
            continue
        if sup_ty_final(m.fn_rets[fi]) == 0:
            unsup("non-int return type " + m.fn_rets[fi])
        fi += 1
    ci: int = 0
    while ci < len(CLASSES):
        cl: Cls = CLASSES[ci]
        mj: int = 0
        while mj < len(cl.methods):
            mn: str = cl.methods[mj]
            pn2: list[str] = cl.method_pnames[mj]
            pt2: list[str] = cl.method_ptys[mj]
            k2: int = 0
            while k2 < len(pn2) and k2 < len(pt2):
                if k2 > 0:
                    if pt2[k2] == "":
                        unsup("cannot infer parameter type of " + cl.name + "." + mn + "." + pn2[k2])
                    if sup_ty_final(pt2[k2]) == 0:
                        unsup("annotation class member type " + pt2[k2] + " (param " + cl.name + "." + mn + "." + pn2[k2] + ")")
                k2 += 1
            if cl.method_rets[mj] == "":
                unsup("cannot infer return type of " + cl.name + "." + mn)
            # R60：生成器方法返回 generator[Y]（双函数槽；与模块级生成器同口径）。
            if cl.method_gen[mj] == 1:
                gie_m: str = gen_decl_elem_ty(cl.method_rets[mj])
                if gie_m == "":
                    gen_unsup("generator element type")
                if sup_ty_final(gie_m) == 0:
                    gen_unsup("generator element type " + gie_m)
                mj += 1
                continue
            # R59 B07：async 方法的返回类型文本是 coroutine[元素类型]；只校验
            # 元素类型面（fail-closed 文本沿用 async function 归桶）。
            if method_is_async(cl, mj) == 1:
                inner_m: str = coroutine_inner(cl.method_rets[mj])
                if inner_m == "" or async_scalar_ty(inner_m) == 0:
                    async_unsup()
                mj += 1
                continue
            if sup_ty_final(cl.method_rets[mj]) == 0:
                unsup("method return type " + cl.method_rets[mj] + " (" + cl.name + "." + mn + ")")
            mj += 1
        ci += 1
