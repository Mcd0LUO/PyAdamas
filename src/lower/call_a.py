# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_call_a.py —— selfhost/lower_call.py 尾段（行限再切，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_call.py → lower_call_a.py → lower_call2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
                if gl != "keyword reverse:":
                    unsup("sorted keyword")
                kv: list[Node] = n.groups[ig8].kids
                if len(kv) != 1:
                    unsup("sorted keyword reverse shape")
                ktxt: str = kv[0].head
                if ktxt == "Constant(True)":
                    rev8 = True
                elif ktxt == "Constant(False)":
                    rev8 = False
                else:
                    unsup("sorted reverse value")
            ig8 += 1
        sv8: int = sorted_src_value(m, f, env, args8[0], st8)
        if hask8:
            # T-COV B17：sorted(key=) —— 先按 key 建键表，再 pa_list_sorted_by。
            et8: str = sk_seq_elem_ty(m.imports, st8n)
            if et8 == "":
                unsup("sorted on " + st8)
            out8: str = st8n
            if ty_is_list_ty(st8n) == 0:
                out8 = "list[" + et8 + "]"
            kinfo8: list[str] = ["unknown", "unknown", "-1", "0"]
            sk_key_info(m, env, keyn8, et8, kinfo8)
            sop8: int = -1
            if kinfo8[2] != "-1":
                sop8 = int(kinfo8[2])
            keys8: int = sk_build_keys(m, f, env, sv8, et8, keyn8, kinfo8[0],
                                       kinfo8[1], sop8, int(kinfo8[3]))
            # stage0 builtin_seq.cpp：key= 路径的 reverse 用 ~kind 编码（负数 =
            # 按键降序，相等键仍按原下标升序），不再排完再 pa_list_reverse。
            kav8: int = seq_sort_kind(kinfo8[0])
            if rev8:
                kav8 = -kav8 - 1
            kdv8: int = e_const_int(m, f, kav8)
            dcs8: int = e_const_str(m, f, intern_str(m, seq_sort_desc(m.imports, kinfo8[0])))
            r8k: int = e_call_rt(m, f, "pa_list_sorted_by", out8,
                                 [sv8, keys8, kdv8, dcs8])
            rc_temp_push_borrowed(m, f, r8k)
            return r8k
        kind8: int = 0
        keytxt8: str = ""
        out8b: str = st8n
        if ty_is_list_ty(st8n) == 1:
            kind8 = sorted_kind_ty(m.imports, st8n)
            keytxt8 = sorted_key_text(m.imports, st8n)
        elif ty_is_tuple_ty(st8) == 1:
            # T-COV B17：sorted(tuple) —— stage0 seq_as_list 直接把 tuple
            # 交给 pa_sorted_list（运行期 tuple/list 同表示），结果 list[元素]。
            et8t: str = sk_seq_elem_ty(m.imports, st8)
            if et8t == "":
                unsup("sorted on " + st8)
            kind8 = seq_sort_kind(et8t)
            keytxt8 = seq_sort_desc(m.imports, et8t)
            out8b = "list[" + et8t + "]"
        else:
            unsup("sorted on " + st8)
        if kind8 < 0:
            unsup("sorted on " + st8)
        # stage0 的 pa_sorted_list 第 2 实参 = 元素 kind（见 sorted_kind_ty）；
        # reverse=True 是排序后再发 pa_list_reverse（见 backend 的 sorted 调用序列）。
        kindv8: int = e_const_int(m, f, kind8)
        key8: int = e_const_str(m, f, intern_str(m, keytxt8))
        r8: int = e_call_rt(m, f, "pa_sorted_list", out8b, [sv8, kindv8, key8])
        rc_temp_push_borrowed(m, f, r8)
        if rev8:
            e_call_rt_void(m, f, "pa_list_reverse", [r8])
        return r8
    return gen_call_bound_name(m, f, env, n, fn0, cnm)


def gen_call_bound_name(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, cnm: str) -> int:
    # 名字调用的用户绑定尾段：contextmanager / 用户函数 / 函数值 / 动态调用 / 内建杂项。
    if cm_name_has(m, cnm):
        # @contextmanager 重绑定后的调用（静态类型 = 包装签名；被局部同名
        # 绑定遮蔽时按原路径处理，不静默套用 *args 包装 ABI）。
        if value_func_ty(m, env, cnm) == cm_wrap_ty():
            return gen_cm_call(m, f, env, n, fn0)
    fi: int = fn_find(m, cnm)
    origin: int = f.value_defs.get(cnm, -1)
    if fi > 0 and origin <= 0 and fn_slot_find(f, cnm) >= 0:
        # 局部槽/形参遮蔽同名模块函数：按局部值（函数值/动态）调用。
        fi = 0
    if m.policy.call_binding and origin > 0:
        return gen_call_bind(m, f, env, n, fn0, origin, cnm, 0, 1)
    # A returned closure can be unpacked under its original nested name.
    # Its code symbol alone is not callable: load the bound environment too.
    if m.policy.call_binding and fi > 0 and fn_name_count(m, cnm) == 1:
        target_idx: int = m.fn_expected[fi - 1] + m.fn_async[fi - 1]
        if (target_idx >= 0 and target_idx < len(m.funcs) and m.funcs[target_idx].env_slot >= 0 and
                not has_child_def(f, cnm) and value_func_ty(m, env, cnm) == fn_fty(m, fi)):
            return gen_call_bind(m, f, env, n, fn0, fi, cnm, 0, 1)
    if fi <= 0:
        # R-COV：函数值间接调用（局部/全局变量持有 func(...) -> R；
        # stage0 的 IR 形态 = %r = call %callee(args)）。按名直调优先（fn_find）。
        vfty2: str = value_func_ty(m, env, cnm)
        if vfty2 != "":
            wrapper: int = ft_bind_fi(m.imports, cnm)
            if wrapper > 0:
                return gen_call_bind(m, f, env, n, fn0, wrapper, cnm, 0, 1)
            dyn: int = bind_dynamic_value(m, f, env, n, fn0, vfty2)
            if dyn != -2:
                return dyn
            fparts2: list[str] = m.semantic.types.signature(vfty2)
            if len(fparts2) < 1:
                unsup("call of non-function value " + cnm)
            wantf: list[str] = fparts2[0:len(fparts2) - 1]
            retf: str = fparts2[len(fparts2) - 1]
            return gen_indirect_value_call(m, f, env, n, fn0, cnm, wantf, retf)
        # T-COV cov-unk：未知签名的函数值（形参退化成 unknown 的回调/
        # 装饰器链）→ 动态调用（stage0 lower_call 的 !info 通用路径）。
        if name_val_ty(m, env, cnm) == "unknown":
            return gen_dyn_unknown_call(m, f, env, n, fn0)
        return gen_builtin_misc(m, f, env, n, cnm)
    ind_res: int = try_indirect_call(m, f, env, n, fn0, cnm, fi)
    if ind_res != -2:
        return ind_res
    # T-COV B12/B13：完整实参绑定（关键字/默认值/*args/**kwargs 打包；
    # 实现见 lower_call2.gen_call_bind，与 stage0 cpp-final:src/lower/call.cpp 同口径）。
    return gen_call_bind(m, f, env, n, fn0, fi, cnm, 0)

# ── 局部名收集（复刻 typecheck hoist_scope_bindings 的遍历顺序）────────────
def hoist_add_target(tg: Node, out: list[str]) -> None:
    hoist_add_target2(tg, out)


def hoist_collect(stmts: list[Node], out: list[str]) -> None:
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
                        hoist_add_target(st.groups[j].kids[0], out)
                    j += 1
            elif h == "AnnAssign" or h.startswith("AugAssign("):
                hoist_add_target(grp(st, "target:")[0], out)
            else:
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
            if og:
                hoist_collect(og, out)
        elif k == "FOR":
            hoist_add_target(grp(st, "target:")[0], out)
            hoist_collect(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if og2:
                hoist_collect(og2, out)
        elif k == "FUNCDEF":
            # T-COV-2：嵌套 def 在**外层**函数里是一个局部名绑定（func 类型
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
            # T-COV B04：函数体内 from-import collections 构造型成员在 stage0
            # 是局部 func 绑定槽（无 IR）；名字参与 um_order 槽序。
            md1: str = st.head[11:len(st.head) - 1]
            j1: int = 0
            while j1 < len(st.labels):
                if coll_is_member(md1, st.labels[j1]):
                    nm1: str = st.labels[j1]
                    if j1 < len(st.imp_names):
                        nm1 = st.imp_names[j1]
                    hoist_add_name(nm1, out)
                j1 += 1
        elif k == "WITH":
            # stage0 typecheck hoist_for_locals 的 With：先 as 目标名，
            # 再 with.body。
            j = 0
            while j < len(st.labels):
                hoist_add_target(with_name_node(st.labels[j]), out)
                j += 1
            j = 0
            while j < len(st.groups):
                hoist_collect(st.groups[j].kids, out)
                j += 1
        elif k == "MATCH":
            j = 0
            while j < len(st.groups):
                hoist_collect(st.groups[j].kids, out)
                j += 1
        i += 1


def written_names_add(tg: Node, out: list[str]) -> None:
    # 函数体内的 StoreSlot 目标名（属性/下标目标不是槽写）。
    if tg.kind == "BIN":
        return
    if not is_name_expr(tg):
        return
    nm: str = head_args(tg.head)
    for item in out:
        if item == nm:
            return
    out.append(nm)


def written_names(stmts: list[Node], out: list[str], mode: int) -> None:
    # 本子集可能写槽的名字来源：Assign/AnnAssign/AugAssign 目标、for 目标，
    # 以及 if/while/for 的各分支体。mode：0=全部、1=只算重绑定写（排除
    # AugAssign）、2=只算 AugAssign 写。 covmod：list 的 +=/*= 是原地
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
            elif h.startswith("AugAssign("):
                if mode != 1:
                    written_names_add(grp(st, "target:")[0], out)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                gl: str = st.groups[j].label
                if gl in ("body:", "orelse:"):
                    written_names(st.groups[j].kids, out, mode)
                j += 1
        elif k == "WHILE":
            written_names(grp(st, "body:"), out, mode)
            og: list[Node] = maybe_grp(st, "orelse:")
            if og:
                written_names(og, out, mode)
        elif k == "FOR":
            if mode != 2:
                written_names_add(grp(st, "target:")[0], out)
            written_names(grp(st, "body:"), out, mode)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if og2:
                written_names(og2, out, mode)
        elif k == "BIN" and st.head == "Delete" and mode != 2:
            for target in st.kids:
                written_names_add(target, out)
        elif k == "TRY":
            for group in st.groups:
                if group.label[0:7] == "except " and mode != 2:
                    name: str = strip_sp_l(group.label[7:len(group.label) - 1])
                    if name != "":
                        hoist_add_name(name, out)
                written_names(group.kids, out, mode)
            written_names(st.elsebody, out, mode)
        elif k == "WITH":
            # with ... as x 写 x（同 hoist 顺序：as 名 → body）。
            if mode != 2:
                j = 0
                while j < len(st.labels):
                    written_names_add(with_name_node(st.labels[j]), out)
                    j += 1
            j = 0
            while j < len(st.groups):
                written_names(st.groups[j].kids, out, mode)
                j += 1
        elif k == "MATCH":
            j = 0
            while j < len(st.groups):
                written_names(st.groups[j].kids, out, mode)
                j += 1
        i += 1


def name_in_list(xs: list[str], nm: str) -> int:
    for item in xs:
        if item == nm:
            return 1
    return 0


def param_stored_list(imports_ctx: PyImportContext, pn: list[str], pt: list[str], body: list[Node]) -> list[int]:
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
        if is_heap(imports_ctx, pt[i]) == 1:
            stored: int = name_in_list(w, pn[i])
            # list 形参只有「原地 +=/*=」时不算重绑定（stage0 不 retain）。
            if (ty_is_list_ty(pt[i]) == 1 and name_in_list(wn, pn[i]) == 0 and
                    name_in_list(wa, pn[i]) == 1):
                stored = 0
            if stored == 1:
                out.append(i)
        i += 1
    return out
