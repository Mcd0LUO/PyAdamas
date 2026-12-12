# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_call2.py —— R56：lower_call.py 尾段按原行序切出（covunk 数值/devirt 面接入后超 1200 行硬限；纯文本切片）。
# 顺序契约：lower_call.py → lower_call2.py → lower_fill.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
                unsup("statement " + h)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    hoist_collect(st.groups[j].kids, out)
                elif st.groups[j].label == "orelse:":
                    # stage0 typecheck 的 hoist 走 if/else 两个体：else 里
                    # 首次绑定的局部名也必须进槽集合（否则赋值落到全局表）。
                    hoist_collect(st.groups[j].kids, out)
                j += 1
        elif k == "WHILE":
            hoist_collect(grp(st, "body:"), out)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                hoist_collect(og, out)
        elif k == "FOR":
            hoist_add_target(grp(st, "target:")[0], out)
            hoist_collect(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                hoist_collect(og2, out)
        elif k == "FUNCDEF":
            # R56 T-COV-2：嵌套 def 在**外层**函数里是一个局部名绑定（func 类型
            # 槽）；它的函数体属于被嵌套函数自己，不在外层 hoist。
            hoist_add_name(head_args(st.head), out)
        elif k == "TRY":
            hoist_collect(grp(st, "body:"), out)
            j = 0
            while j < len(st.groups):
                if st.groups[j].label[0:7] == "except ":
                    hoist_collect(st.groups[j].kids, out)
                elif st.groups[j].label == "finally:":
                    hoist_collect(st.groups[j].kids, out)
                j += 1
            hoist_collect(st.elsebody, out)
        elif k == "LEAF" and st.head[0:11] == "ImportFrom(":
            # R60 T-COV B04：函数体内 from-import collections 构造型成员在 stage0
            # 是局部 func 绑定槽（无 IR）；名字参与 um_order 槽序。
            md1: str = st.head[11:len(st.head) - 1]
            j1: int = 0
            while j1 < len(st.labels):
                if coll_is_member(md1, st.labels[j1]) == 1:
                    nm1: str = st.labels[j1]
                    if j1 < len(st.imp_names):
                        nm1 = st.imp_names[j1]
                    hoist_add_name(nm1, out)
                j1 += 1
        elif k == "WITH":
            # R50：stage0 typecheck hoist_for_locals 的 With：先 as 目标名，
            # 再 with.body。
            j = 0
            while j < len(st.labels):
                hoist_add_target(with_name_node(st.labels[j]), out)
                j += 1
            j = 0
            while j < len(st.groups):
                hoist_collect(st.groups[j].kids, out)
                j += 1
        i += 1


def written_names_add(tg: Node, out: list[str]) -> None:
    # 函数体内的 StoreSlot 目标名（属性/下标目标不是槽写）。
    if tg.kind == "BIN":
        return
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        return
    nm: str = head_args(tg.head)
    i: int = 0
    while i < len(out):
        if out[i] == nm:
            return
        i += 1
    out.append(nm)


def written_names(stmts: list[Node], out: list[str], mode: int) -> None:
    # 本子集可能写槽的名字来源：Assign/AnnAssign/AugAssign 目标、for 目标，
    # 以及 if/while/for 的各分支体。mode：0=全部、1=只算重绑定写（排除
    # AugAssign）、2=只算 AugAssign 写。R56 covmod：list 的 +=/*= 是原地
    # 操作（stage0 不把它当堆形参重绑定），str/bytes 的增量赋值仍是重绑定。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                if mode != 2:
                    j: int = 0
                    while j < len(st.groups):
                        if st.groups[j].label == "target:":
                            written_names_add(st.groups[j].kids[0], out)
                        j += 1
            elif h == "AnnAssign":
                if mode != 2:
                    written_names_add(grp(st, "target:")[0], out)
            elif h[0:10] == "AugAssign(":
                if mode != 1:
                    written_names_add(grp(st, "target:")[0], out)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                gl: str = st.groups[j].label
                if gl == "body:" or gl == "orelse:":
                    written_names(st.groups[j].kids, out, mode)
                j += 1
        elif k == "WHILE":
            written_names(grp(st, "body:"), out, mode)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                written_names(og, out, mode)
        elif k == "FOR":
            if mode != 2:
                written_names_add(grp(st, "target:")[0], out)
            written_names(grp(st, "body:"), out, mode)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                written_names(og2, out, mode)
        elif k == "WITH":
            # R50：with ... as x 写 x（同 hoist 顺序：as 名 → body）。
            if mode != 2:
                j = 0
                while j < len(st.labels):
                    written_names_add(with_name_node(st.labels[j]), out)
                    j += 1
            j = 0
            while j < len(st.groups):
                written_names(st.groups[j].kids, out, mode)
                j += 1
        i += 1


def name_in_list(xs: list[str], nm: str) -> int:
    i: int = 0
    while i < len(xs):
        if xs[i] == nm:
            return 1
        i += 1
    return 0


def param_stored_list(pn: list[str], pt: list[str], body: list[Node]) -> list[int]:
    # 被函数体写过的堆形参（形参序号）→ f.param_stored。
    w: list[str] = []
    written_names(body, w, 0)
    wn: list[str] = []
    written_names(body, wn, 1)
    wa: list[str] = []
    written_names(body, wa, 2)
    out: list[int] = []
    i: int = 0
    while i < len(pn):
        if is_heap(pt[i]) == 1:
            stored: int = name_in_list(w, pn[i])
            # list 形参只有「原地 +=/*=」时不算重绑定（stage0 不 retain）。
            if (ty_is_list_ty(pt[i]) == 1 and name_in_list(wn, pn[i]) == 0 and
                    name_in_list(wa, pn[i]) == 1):
                stored = 0
            if stored == 1:
                out.append(i)
        i += 1
    return out


def emit_param_prolog(m: IrMod, f: IrFn) -> None:
    # stage0 inc_params：入口按形参序对每个堆形参发 `load.slot + pa_rc_inc`；
    # 只读形参这一对随后被 finalize_param_borrows 删除（只剩 load 的 vreg
    # 空洞），被写过的形参保留。两种形态各消耗一个 vreg，编号必须一致。
    f.param_slots = f.params
    i: int = 0
    while i < len(f.param_ty):
        if is_heap(f.param_ty[i]) == 1:
            if param_slot_stored(f, f.params[i]) == 1:
                lv: int = e_load_slot(m, f, f.params[i], f.param_ty[i])
                rc_inc(m, f, lv)
            else:
                fn_alloc(f)
        elif f.param_ty[i] == "unknown":
            # R57 T-COV covinf：unknown 形参归形参槽所有（stage0 inc_params 的
            # unknown 分支）：入口永远 retain（finalize_param_borrows 只删堆形态），
            # 出口 release_slots 按 owned 发 dec_unknown + 清零。
            lvu: int = e_load_slot(m, f, f.params[i], "unknown")
            rc_inc_unknown(m, f, lvu)
            f.slot_owned[f.params[i]] = 1
        i += 1


def collect_global_names(stmts: list[Node], out: list[str]) -> None:
    # 函数体内的 global 声明：这些名字不得在局部提升（stage0 typecheck 的
    # hoist_globals 同口径）。本子集只用于把 global 名字从局部槽集合里排除。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LEAF" and st.head[0:7] == "Global ":
            j: int = 0
            while j < len(st.imp_names):
                nmg: str = st.imp_names[j]
                v: int = 0
                foundg: int = 0
                while v < len(out):
                    if out[v] == nmg:
                        foundg = 1
                    v += 1
                if foundg == 0:
                    out.append(nmg)
                j += 1
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    collect_global_names(st.groups[j].kids, out)
                j += 1
        elif k == "WHILE":
            collect_global_names(grp(st, "body:"), out)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                collect_global_names(og, out)
        elif k == "FOR":
            collect_global_names(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                collect_global_names(og2, out)
        elif k == "TRY":
            collect_global_names(grp(st, "body:"), out)
            j = 0
            while j < len(st.groups):
                if st.groups[j].label[0:7] == "except ":
                    collect_global_names(st.groups[j].kids, out)
                elif st.groups[j].label == "finally:":
                    collect_global_names(st.groups[j].kids, out)
                j += 1
            collect_global_names(st.elsebody, out)
        i += 1


def gen_range_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower/builtin/builtin_seq.cpp range() 的 -O0 指令序：
    #   start=const0 → 求值 arg0 → step=const1 → (2+ 参时 start/stop 轮换) →
    #   3 参时再求值 step；最后 pa_range_new(start, stop, step)（push_temp）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 3:
        unsup("range() 参数个数")
    start: int = e_const_int(m, f, 0)
    stop: int = gen_expr(m, f, env, args[0])
    at0: str = expr_type(m, env, args[0])
    stop = coerce(m, f, stop, at0, IR_INT)
    step: int = e_const_int(m, f, 1)
    if len(args) >= 2:
        start = stop
        stop = gen_expr(m, f, env, args[1])
        at1: str = expr_type(m, env, args[1])
        stop = coerce(m, f, stop, at1, IR_INT)
    if len(args) == 3:
        step = gen_expr(m, f, env, args[2])
        at2: str = expr_type(m, env, args[2])
        step = coerce(m, f, step, at2, IR_INT)
    v: int = e_call_rt(m, f, "pa_range_new", "range[int]", [start, stop, step])
    rc_temp_push_borrowed(m, f, v)
    return v


def dict_get_ty(m: IrMod, env: Env, n: Node, bty: str) -> str:
    # stage0 method_containers.cpp dict.get：两参形态直接返回 dict 值类型
    # （DictGetOr）；单参返回可选 int | None，可选值类型下游未建模 → fail-closed。
    ad: list[Node] = maybe_grp(n, "args:")
    if len(ad) != 2:
        unsup("dict.get 单参（可选返回）未建模")
    return dict_val_ty(bty)


def gen_dict_get(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, bty: str) -> int:
    # stage0 method_containers.cpp：recv 先求值，key/default 依次 coerce 到
    # dict 的键/值类型，pa_dict_get_or(recv, key, default)。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 2:
        unsup("dict.get 单参（可选返回）未建模")
    kt: str = dict_key_ty(bty)
    vt: str = dict_val_ty(bty)
    base: int = gen_expr(m, f, env, fn0.kids[0])
    kty: str = expr_type(m, env, args[0])
    kv: int = gen_expr(m, f, env, args[0])
    kv = coerce(m, f, kv, kty, kt)
    dty: str = expr_type(m, env, args[1])
    dv: int = gen_expr(m, f, env, args[1])
    dv = coerce(m, f, dv, dty, vt)
    return e_call_rt(m, f, "pa_dict_get_or", vt, [base, kv, dv])
