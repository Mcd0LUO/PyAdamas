# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_decl.py —— R50 新增段：lower_ir.py 尾段按原行序切出（顶层函数表/类声明辅助），
# 单文件 <=1200 行硬限；逻辑不变，纯文本切片。
# 顺序契约：lower_ir.py → lower_decl.py → lower_import.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
    # unknown 槽沿用 lowering 记账的 store 标记（stage0 同口径）。必须在 borrow 遍
    # 之后调用（owner=false 的覆盖来自那一遍）。asm 侧按 f.idx 取用，内联追加的
    # 槽超出池长时回退文本启发式（见 asm_o2.o2_frame_owned_overrides）。
    while len(OWNED_FLAT) > 0:
        OWNED_FLAT.pop()
    while len(OWNED_OFF) > 0:
        OWNED_OFF.pop()
    i: int = 0
    while i < len(m.funcs):
        OWNED_OFF.append(len(OWNED_FLAT))
        of: IrFn = m.funcs[i]
        s: int = 0
        while s < len(of.slot_ty):
            own: int = 0
            if is_heap(of.slot_ty[s]) == 1:
                own = 1
            if s < len(of.slot_owned) and of.slot_owned[s] == 1:
                own = 1
            k: int = 0
            while k < len(of.borrow_slots):
                if of.borrow_slots[k] == s:
                    own = 0
                k += 1
            k = 0
            while k < len(of.params):
                if of.params[k] == s and param_slot_stored(of, s) == 0:
                    own = 0
                k += 1
            k = 0
            while k < len(of.owned_false):
                if of.owned_false[k] == s:
                    own = 0
                k += 1
            OWNED_FLAT.append(own)
            s += 1
        i += 1
    OWNED_OFF.append(len(OWNED_FLAT))
def decode_bytes_inner(inner: str) -> str:
    # bytes 字面量的 AST 内容：ASCII 原样；字节值 128..255 被 parser 编码成
    # chr(57344+o)（quote_bytes）。IR string 表存原始字节，但 pa 的 str 是
    # UTF-8 —— 高位字节无法无损表示，先 fail-closed（前端 bytes 字面量全 ASCII）。
    out: str = ""
    i: int = 0
    while i < len(inner):
        c: str = inner[i]
        o: int = ord(c)
        if o >= 128:
            unsup("non-ascii bytes literal")
        if c == chr(92) and i + 1 < len(inner):
            nx: str = inner[i + 1]
            if nx == chr(92):
                out += chr(92)
            elif nx == chr(34):
                out += chr(34)
            elif nx == "n":
                out += chr(10)
            elif nx == "t":
                out += chr(9)
            else:
                unsup("unsupported escape in bytes literal")
            i += 2
        else:
            out += c
            i += 1
    return out


def ret_ty(n: Node) -> str:
    rg: list[Node] = maybe_grp(n, "returns:")
    if len(rg) == 0:
        return IR_NONE
    return ann_ty(rg[0])


def arg_pos_params(n: Node) -> list[str]:
    names: list[str] = []
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            names.append(a.name)
        elif a.kind == "kwonly":
            unsup("keyword-only parameter" + a.name)
        else:
            unsup("*args/**kwargs parameter" + a.name)
        i += 1
    return names
def arg_pos_types(n: Node) -> list[str]:
    # R57 T-COV covinf：缺注解记 ""（推断期回填；旧路径收到 "" 时由调用方
    # fail-closed）。已注解形态照旧 ann_ty（未建模形态抛错）。
    tys: list[str] = []
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            tys.append(inf_ann_safe(a.ann))
        i += 1
    return tys


def abi_param_names(n: Node) -> list[str]:
    # R62 T-COV B12：完整 ABI 形参名序列 = posonly/arg、kwonly、*args、**kwargs
    #（stage0 lower.cpp add_param 顺序；函数体里它们都是普通槽）。
    names: list[str] = []
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if (a.kind == "posonly" or a.kind == "arg" or a.kind == "kwonly" or
                a.kind == "vararg" or a.kind == "kwarg"):
            names.append(a.name)
        i += 1
    return names


def abi_param_types(n: Node, nm: str) -> list[str]:
    # R62 T-COV B12：ABI 形参类型（缺注解记 ""，推断期回填）：*args 的槽是
    # list[T]、**kwargs 的槽是 dict[str, T]（stage0 lower.cpp add_param 口径）。
    tys: list[str] = []
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg" or a.kind == "kwonly":
            tys.append(inf_ann_safe(a.ann))
        elif a.kind == "vararg":
            t: str = inf_ann_safe(a.ann)
            if t == "":
                t = "unknown"
            tys.append("list[" + t + "]")
        elif a.kind == "kwarg":
            t = inf_ann_safe(a.ann)
            if t == "":
                t = "unknown"
            tys.append("dict[str, " + t + "]")
        i += 1
    return tys


def abi_param_meta(n: Node) -> list[int]:
    # R62 T-COV B12：[npos, nkwonly, has_vararg, has_kwarg, 每个 pos/kwonly
    # 形参的默认值标记 0/1 ...]。默认值标记顺序与 fn_pnames 的前 npos+nkw 项一致。
    npos: int = 0
    nkw: int = 0
    hv: int = 0
    hk: int = 0
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            npos += 1
        elif a.kind == "kwonly":
            nkw += 1
        elif a.kind == "vararg":
            hv = 1
        elif a.kind == "kwarg":
            hk = 1
        i += 1
    out: list[int] = [npos, nkw, hv, hk]
    # labels 与 args_info 同序（'posd'/'kwd' 表默认值）。
    i = 0
    while i < len(n.args_info):
        a = n.args_info[i]
        kind: str = ""
        if i < len(n.labels):
            kind = n.labels[i]
        if a.kind == "posonly" or a.kind == "arg":
            out.append(1 if kind == "posd" else 0)
        elif a.kind == "kwonly":
            out.append(1 if kind == "kwd" else 0)
        i += 1
    return out


def fn_meta(m: IrMod, fi: int) -> list[int]:
    # R62 T-COV B12：函数 ABI 形参边界元信息（[npos, nkw, has_vararg, has_kwarg,
    # 默认值标记...]），按 fn_nodes 现算（不占 IrMod 字段）。
    return abi_param_meta(m.fn_nodes[fi - 1])


def fn_pnames_of(m: IrMod, fi: int) -> list[str]:
    # R62 T-COV B12：函数 ABI 形参名（按 fn_nodes 现算，不占 IrMod 字段）。
    return abi_param_names(m.fn_nodes[fi - 1])
# ── 顶层函数表 ──────────────────────────────────────────────────────
def fn_find(m: IrMod, name: str) -> int:
    i: int = 0
    while i < len(m.fn_names):
        if m.fn_names[i] == name:
            return i + 1
        i += 1
    return -1


def fn_name_count(m: IrMod, name: str) -> int:
    # 同名 def 的个数（不同作用域/分支允许重名；>1 时绑定不是单一已知目标）。
    n: int = 0
    i: int = 0
    while i < len(m.fn_names):
        if m.fn_names[i] == name:
            n += 1
        i += 1
    return n


def fn_find_at(m: IrMod, name: str, idx: int) -> int:
    # R56 T-COV-2：按「名字 + 预期函数下标」找函数表项。嵌套 def 允许不同作用域
    # 重名（pick_2/pick_3），编译顺序（= m.funcs 当前长度）唯一确定是哪一项。
    i: int = 0
    while i < len(m.fn_names):
        if m.fn_names[i] == name and m.fn_expected[i] == idx:
            return i + 1
        i += 1
    return -1


def precompute_funcs(m: IrMod, body: list[Node]) -> None:
    # R56 T-COV-2：函数下标按 stage0 lower 的**编译顺序**分配（def 语句出现序 +
    # 函数体 DFS 先序）。嵌套 def 也要登记（stage0 在函数体降级到该语句时
    # 编译并 append mod_.funcs），否则 f2 起的下标全部错位。
    m.fn_scan_count = 1  # f0 = __pa_main
    precompute_stmts(m, body, 1)


def precompute_stmts(m: IrMod, stmts: list[Node], top: int) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "CLASSDEF":
            if top == 0:
                unsup("class definition inside function")
            ci: int = cls_find(head_args(st.head))
            if ci < 0:
                unsup("class not prescanned: " + head_args(st.head))
            # R55 cover2：平自定义异常类不生成方法/ctor 包装（stage0 早退分支），
            # 函数下标不占位；普通类 = 自有方法 + ctor 包装（继承方法不重编）。
            # R56 T-COV-2：类方法整块占下标；方法体里的嵌套 def 未建模。
            if CLASSES[ci].is_exc == 0:
                # R73 B12：方法体里的嵌套 def/lambda 也要按**编译序**占槽：
                # stage0 降级类体时逐个编译方法（async/生成器 = 2 槽），方法体
                # 里遇到的 def/lambda 就地 append mod_.funcs（实测 f1 init、
                # f2 lambda、f3 run、f4 ctor wrapper）。这里按同一顺序交错
                # 扫描方法体，再补 ctor 包装的 1 槽。
                mi_c: int = 0
                while mi_c < len(CLASSES[ci].methods):
                    if (method_is_async(CLASSES[ci], mi_c) == 1 or
                            CLASSES[ci].method_gen[mi_c] == 1):
                        m.fn_scan_count += 2
                    else:
                        m.fn_scan_count += 1
                        precompute_stmts(
                            m, grp(CLASSES[ci].method_defs[mi_c], "body:"), 0)
                    mi_c += 1
                m.fn_scan_count += 1
            elif CLASSES[ci].rich == 1:
                # R57 R-COV：富异常编方法但无 ctor 包装（stage0 class_lower 的
                # rich 分支不 compile_ctor_wrapper）。
                m.fn_scan_count += ci_fn_slots(CLASSES[ci])
        elif k == "FUNCDEF":
            nm: str = head_args(st.head)
            # R62 T-COV B12：完整 ABI 形参面（pos/kwonly/*args/**kwargs）。
            names: list[str] = abi_param_names(st)
            ptypes: list[str] = abi_param_types(st, nm)
            if len(names) != len(ptypes):
                unsup("parameter annotation count mismatch: " + nm)
            pmeta: list[int] = abi_param_meta(st)
            _check_func_stream(m, st)
            # R57 T-COV async：协程占两个函数槽（stage0 compile_suspendable_function
            # 先 add_func(label+"$resume")、再 add_func(label)）。协程返回类型在
            # fn_rets 里存 coroutine[元素类型]；函数体里的嵌套 def 由 async_body_ok
            # 拒绝，不递归。
            asy0: int = 0
            if st.head.find(" async") >= 0:
                asy0 = 1
            rtx0: str = inf_ret_or_empty(st)
            if asy0 == 1:
                body0: list[Node] = grp(st, "body:")
                if rtx0 == "" and cov_has_yield_block(body0) == 0:
                    if async_ret_missing_none(body0) == 1:
                        # 无返回注解且没有带值 return：stage0 推断为 None。
                        rtx0 = IR_NONE
                    else:
                        # 未注解/裸容器注解：按带值 return 的 join 推断。
                        rtx0 = async_infer_ret(m, st, body0)
                        if rtx0 == "":
                            async_unsup()
                rtx0 = async_ret_fill(rtx0)
                # R80 asyncgen：体内有 yield → 异步生成器（返回 asyncgen[Y]，
                # stage0 info->ret = mk_async_generator(Y)，frame_kind=2）；
                # 否则是按注解的协程 coroutine[元素类型]。
                agd0: list[str] = agen_detect(m, st, top, rtx0)
                if len(agd0) > 0:
                    rtx0 = agd0[0]
                else:
                    if rtx0 == "":
                        async_unsup()
                    rtx0 = "coroutine[" + rtx0 + "]"
            # R59 T-COV B08：生成器与协程一样占两个函数槽（stage0
            # compile_suspendable_function 先 add_func(label+"$resume")、再
            # add_func(label)）。fn_rets 存 generator[Y]（Y = 返回注解里
            # Generator[Y, ...] 的 Y）；未命中生成器子集时保持普通函数路径，
            # 由 yield 降级处按既有文本 fail-closed（corpus B08 归桶不变）。
            gen0: int = 0
            genp0: int = 0
            if asy0 == 0:
                gd0: list[str] = gen_detect(m, st, top, rtx0)
                if len(gd0) > 0:
                    gen0 = 1
                    rtx0 = gd0[0]
                    genp0 = int(gd0[1])
            m.fn_names.append(nm)
            m.fn_params.append(ptypes)
            m.fn_rets.append(rtx0)
            m.fn_call_rets.append(rtx0)
            m.fn_ret_null.append(0)
            m.fn_expected.append(m.fn_scan_count)
            # fn_async = 双函数槽偏移（协程/生成器都为 1）；fn_gen = 种类标记。
            m.fn_async.append(asy0 + gen0)
            m.fn_gen.append(gen0)
            m.fn_gen_pending.append(genp0)
            m.fn_nodes.append(st)
            m.fn_lines.append(st.line)
            if asy0 == 1 or gen0 == 1:
                m.fn_scan_count += 2
            else:
                m.fn_scan_count += 1
                # 嵌套 def：先序递归（stage0 在函数体里降级到 def 时编译它）。
                precompute_stmts(m, grp(st, "body:"), 0)
        elif k == "IF":
            j: int = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:" or st.groups[j].label == "orelse:":
                    precompute_stmts(m, st.groups[j].kids, top)
                j += 1
        elif k == "WHILE":
            precompute_stmts(m, grp(st, "body:"), top)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                precompute_stmts(m, og, top)
        elif k == "FOR":
            precompute_stmts(m, grp(st, "body:"), top)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                precompute_stmts(m, og2, top)
        elif k == "TRY":
            precompute_stmts(m, grp(st, "body:"), top)
            j = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab[0:7] == "except " or lab == "finally:":
                    precompute_stmts(m, st.groups[j].kids, top)
                j += 1
            precompute_stmts(m, st.elsebody, top)
        elif k == "WITH":
            j = 0
            while j < len(st.groups):
                precompute_stmts(m, st.groups[j].kids, top)
                j += 1
        i += 1


# ── R56 covunk：裸 list 注解的洞填充（stage0 typecheck fill_holes_recursive 窄子集）──
# 语料里的「def f(xs: list)」/「def f() -> list」在 stage0 是「洞」：形参洞由
# 调用点实参类型单类型收敛（多类型退化成 list[unknown]，保住容器外壳），返回洞
# 由函数体 return 表达式定型。lower 是注解驱动的，此前一律停在 list[unknown]，
# IR 因此与 stage0 不逐字节。这里只建模可证明的窄子集，任何不确定形态保持
# list[unknown]（fail-closed，不猜类型）。
def hole_ann_safe(n: Node) -> str:
    # 只做「已建模注解」的安全解码：未建模形态返回 ""（不抛异常）。
    try:
        return ann_ty(n)
    except ValueError:
        return ""


def hole_is_bare_list(n: Node) -> int:
    if n.kind == "LEAF" and (n.head == "Name(list)" or n.head == "Name(List)"):
        return 1
    return 0


def hole_expr_ty(m: IrMod, env: Env, e: Node) -> str:
    # 洞填充用的极窄表达式定型：Name（窄环境里）/ 同构 list 字面量 / sorted(list)。
    if e.kind == "LEAF" and e.head[0:5] == "Name(":
        nm: str = head_args(e.head)
        if env.find(nm) >= 0:
            return env.get(nm)
        return ""
    if e.kind == "SEQ" and e.head == "List":
        if len(e.kids) == 0:
            return ""
        et0: str = hole_expr_ty(m, env, e.kids[0])
        if et0 == "" or ty_is_list_ty(et0) == 1:
            return ""
        i: int = 1
        while i < len(e.kids):
            if hole_expr_ty(m, env, e.kids[i]) != et0:
                return ""
            i += 1
        return "list[" + et0 + "]"
    if e.kind == "CALL":
        fk: list[Node] = maybe_grp(e, "func:")
        args: list[Node] = maybe_grp(e, "args:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head[0:5] == "Name(":
            cn: str = head_args(fk[0].head)
            if cn == "sorted" and len(args) == 1:
                at: str = hole_expr_ty(m, env, args[0])
                if ty_is_list_ty(at) == 1:
                    return at
            # R57 T-COV：返回表达式是「唯一同名、已注解函数的直接调用」时，洞由
            # 被调函数的返回类型定型（stage0 fill_holes_recursive 取 call 结果类型；
            # tests/run/vect_stride_scatter.py 的 `-> list` 返回 stride_const 的 list[int]）。
            # 被调返回含 unknown / 非 list 时不猜（保持 fail-closed）。
            if fn_name_count(m, cn) == 1:
                fi: int = fn_find(m, cn)
                if fi > 0 and len(args) == len(m.fn_params[fi - 1]):
                    rt: str = m.fn_rets[fi - 1]
                    if ty_is_list_ty(rt) == 1 and rt.find("unknown") < 0:
                        return rt
    return ""


def hole_infer_locals(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # 线性收集显式注解绑定的局部类型（覆盖「xs: list[int] = []」形态）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and tg[0].kind == "LEAF" and tg[0].head[0:5] == "Name(":
                at: str = hole_ann_safe(grp(st, "annotation:")[0])
                if at != "":
                    env.set(head_args(tg[0].head), at)
        elif k == "IF" or k == "WHILE" or k == "FOR" or k == "TRY" or k == "WITH":
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab == "body:" or lab == "orelse:" or lab[0:7] == "except " or lab == "finally:":
                    hole_infer_locals(m, env, st.groups[j].kids)
                j += 1
            if k == "TRY":
                hole_infer_locals(m, env, st.elsebody)
        i += 1


def hole_scan_returns(m: IrMod, env: Env, stmts: list[Node], out: list[str], deep: int) -> None:
    # 收集函数体里所有 return 表达式的证据类型（递归进入嵌套块，跳过嵌套函数/类）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "FUNCDEF" or k == "CLASSDEF":
            i += 1
            continue
        if k == "BIN" and st.head == "Return":
            if len(st.kids) == 1:
                out.append(hole_expr_ty_deep(m, env, st.kids[0]) if deep == 1 else hole_expr_ty(m, env, st.kids[0]))
            else:
                out.append("")
        elif k == "IF" or k == "WHILE" or k == "FOR" or k == "TRY" or k == "WITH":
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab == "body:" or lab == "orelse:" or lab[0:7] == "except " or lab == "finally:":
                    hole_scan_returns(m, env, st.groups[j].kids, out, deep)
                j += 1
            if k == "TRY":
                hole_scan_returns(m, env, st.elsebody, out, deep)
        i += 1


def hole_walk_calls_coll(m: IrMod, env: Env, n: Node, fidx: list[int],
                         hpos: list[int], hty: list[str]) -> None:
    # 在模块级语句树里收集「裸 list 形参洞」的调用点实参窄类型。
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head[0:5] == "Name(":
            fi: int = fn_find(m, head_args(fk[0].head))
            if fi > 0:
                ai: int = 0
                while ai < len(args):
                    fidx.append(fi - 1)
                    hpos.append(ai)
                    hty.append(hole_expr_ty(m, env, args[ai]))
                    ai += 1
    i: int = 0
    while i < len(n.kids):
        hole_walk_calls_coll(m, env, n.kids[i], fidx, hpos, hty)
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            hole_walk_calls_coll(m, env, gk[ii], fidx, hpos, hty)
            ii += 1
        j += 1


def hole_list_replace(xs: list[str], pos: int, val: str) -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(xs):
        if i == pos:
            out.append(val)
        else:
            out.append(xs[i])
        i += 1
    return out


# ── R61 T-COV B15：局部空容器字面量的类型洞回填（stage0 fill_hole 窄子集）──
# stage0 typecheck 里 "x = []" 的类型是 list[洞]（不是 list[int]）：洞由后续
# 使用点证据（x.append/extend/insert 的元素类型）按 merge_elem/fill_hole 填上，
# 函数返回的裸 list 注解洞也随之定型。此前局部空 list 一律按 list[int] 降级，
# 于是 "xs = []; xs.append('s')" 在 append 处报 "append value type"（B15 容器族
# 最大子族）。这里只建模可证明的窄子集：该名字的**所有**绑定都是空 list 字面量、
# 且 append 证据单类型收敛；证据缺失/冲突/unknown 时保持原默认（fail-closed）。
def loc_hole_is_empty_list(lit: Node) -> int:
    if lit.kind == "SEQ" and lit.head == "List" and len(lit.kids) == 0:
        return 1
    return 0


def loc_hole_mark_targets(tg: Node, dirty: list[str]) -> None:
    # 绑定目标：Name / 解包元组里的名字 → dirty；下标/属性目标只是写元素，
    # 不重绑基名（元素写另行当证据，见 loc_hole_sub_evidence）。
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        nm: str = head_args(tg.head)
        if idx_in_list(nm, dirty) < 0:
            dirty.append(nm)
        return
    if tg.kind == "SEQ" and (tg.head == "Tuple" or tg.head == "List"):
        i: int = 0
        while i < len(tg.kids):
            loc_hole_mark_targets(tg.kids[i], dirty)
            i += 1


def loc_hole_sub_evidence(m: IrMod, env: Env, st: Node, cand: list[str],
                          evs: list[str]) -> None:
    # 下标写证据 x[i] = <expr>：元素类型由值定型（stage0 merge_elem 同口径）。
    vals: list[Node] = maybe_grp(st, "value:")
    if len(vals) != 1:
        return
    vt: str = inf_ty_safe(m, env, vals[0])
    if vt == "" or vt == "unknown":
        return
    j: int = 0
    while j < len(st.groups):
        if st.groups[j].label == "target:":
            tg: Node = st.groups[j].kids[0]
            if tg.kind == "BIN" and tg.head == "Subscript" and len(tg.kids) == 2:
                base: Node = tg.kids[0]
                if base.kind == "LEAF" and base.head[0:5] == "Name(":
                    ci: int = idx_in_list(head_args(base.head), cand)
                    if ci >= 0:
                        # R74 P0：切片赋值 a[l:r] = <list> 的元素证据 = 右值
                        # list 的元素类型（stage0 merge_elem(ot->sub[0], value->sub[0])
                        # 口径）；把整个 list 类型当元素证据会污染成 unknown。
                        ix: Node = tg.kids[1]
                        et: str = vt
                        if ix.kind == "LABELED" and ix.head == "Slice":
                            et = ""
                            if vt[0:5] == "list[" and vt[5:len(vt) - 1] != "unknown":
                                et = vt[5:len(vt) - 1]
                        loc_hole_join_ev(evs, ci, et)
        j += 1


def loc_hole_mark(stmts: list[Node], cand: list[str], dirty: list[str]) -> None:
    # 收集「只被空 list 字面量赋值」的局部名字；其它任何绑定（含解包目标/
    # 下标/属性写/for 目标/注解绑定）都记 dirty 排除。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign" or h[0:10] == "AugAssign(":
                vals: list[Node] = maybe_grp(st, "value:")
                ntg: int = 0
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        ntg += 1
                    j += 1
                j = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg: Node = st.groups[j].kids[0]
                        if (h == "Assign" and len(vals) == 1 and ntg == 1 and
                                tg.kind == "LEAF" and tg.head[0:5] == "Name(" and
                                loc_hole_is_empty_list(vals[0]) == 1):
                            nm: str = head_args(tg.head)
                            if idx_in_list(nm, dirty) < 0 and idx_in_list(nm, cand) < 0:
                                cand.append(nm)
                        else:
                            if (tg.kind == "LEAF" and tg.head[0:5] == "Name(" and
                                    idx_in_list(head_args(tg.head), cand) >= 0):
                                j += 1
                                continue
                            loc_hole_mark_targets(tg, dirty)
                    j += 1
            else:
                j = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        loc_hole_mark_targets(st.groups[j].kids[0], dirty)
                    j += 1
        elif k == "FOR":
            loc_hole_mark_targets(grp(st, "target:")[0], dirty)
            loc_hole_mark(grp(st, "body:"), cand, dirty)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                loc_hole_mark(og, cand, dirty)
        elif k == "IF" or k == "WHILE" or k == "TRY" or k == "WITH":
            j2: int = 0
            while j2 < len(st.groups):
                lab: str = st.groups[j2].label
                if (lab == "body:" or lab == "orelse:" or lab[0:7] == "except " or
                        lab == "finally:"):
                    loc_hole_mark(st.groups[j2].kids, cand, dirty)
                j2 += 1
            if k == "TRY":
                loc_hole_mark(st.elsebody, cand, dirty)
        i += 1


def loc_hole_assign_ty(m: IrMod, env: Env, st: Node) -> None:
    # 证据扫描的顺序前置绑定：简单赋值 x = <expr> 的名字类型（不覆盖已有）。
    vals: list[Node] = maybe_grp(st, "value:")
    if len(vals) != 1:
        return
    j: int = 0
    while j < len(st.groups):
        if st.groups[j].label == "target:":
            tg: Node = st.groups[j].kids[0]
            if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
                nm: str = head_args(tg.head)
                if env.find(nm) < 0:
                    if loc_hole_is_empty_list(vals[0]) == 1:
                        env.set(nm, "list[unknown]")
                    else:
                        vt: str = inf_ty_safe(m, env, vals[0])
                        if vt != "":
                            env.set(nm, vt)
        j += 1


def loc_hole_join_ev(evs: list[str], ci: int, et: str) -> None:
    # 证据 join：类型冲突时 stage0 的 open 容器会扩宽成 unknown（merge_elem
    # 的 widen_slot），这里同口径记为 unknown（list[unknown]）；未知证据忽略。
    if et == "" or et == "unknown":
        return
    if evs[ci] == "unknown":
        return
    jt: str = inf_join(evs[ci], et)
    if jt == "":
        evs[ci] = "unknown"
        return
    evs[ci] = jt


def loc_hole_apply(env: Env, cand: list[str], evs: list[str]) -> None:
    # 逐步把已收敛的证据写回证据环境（stage0 typecheck 是原地填洞，后续
    # 语句能看见已填好的元素类型）。
    i: int = 0
    while i < len(cand):
        et: str = evs[i]
        if et != "":
            env.set(cand[i], "list[" + et + "]")
        i += 1


def loc_hole_evidence(m: IrMod, env: Env, n: Node, cand: list[str],
                      evs: list[str]) -> None:
    # 容器洞的使用点证据：recv.append(x) / recv.insert(i, x) / recv.extend(list[T])。
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF":
        return
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        if len(fk) == 1 and fk[0].kind == "BIN" and fk[0].head[0:11] == "Attribute(.":
            recv: Node = fk[0].kids[0]
            if recv.kind == "LEAF" and recv.head[0:5] == "Name(":
                ci: int = idx_in_list(head_args(recv.head), cand)
                if ci >= 0:
                    attr: str = method_attr_name(fk[0])
                    et: str = ""
                    if attr == "append" and len(args) == 1:
                        et = inf_ty_safe(m, env, args[0])
                    elif attr == "insert" and len(args) == 2:
                        et = inf_ty_safe(m, env, args[1])
                    elif attr == "extend" and len(args) == 1:
                        at: str = inf_ty_safe(m, env, args[0])
                        if at[0:5] == "list[" and at[5:len(at) - 1] != "unknown":
                            et = at[5:len(at) - 1]
                    loc_hole_join_ev(evs, ci, et)
    i: int = 0
    while i < len(n.kids):
        loc_hole_evidence(m, env, n.kids[i], cand, evs)
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            loc_hole_evidence(m, env, gk[ii], cand, evs)
            ii += 1
        j += 1


def loc_hole_for_bind(m: IrMod, env: Env, st: Node) -> None:
    # for 目标（单名）的元素类型，供证据表达式里的循环变量定型。
    tg: list[Node] = maybe_grp(st, "target:")
    ig: list[Node] = maybe_grp(st, "iter:")
    if len(tg) != 1 or len(ig) != 1:
        return
    if tg[0].kind != "LEAF" or tg[0].head[0:5] != "Name(":
        return
    nm: str = head_args(tg[0].head)
    if env.find(nm) >= 0:
        return
    isr: int = 0
    if ig[0].kind == "CALL":
        rf: list[Node] = maybe_grp(ig[0], "func:")
        if len(rf) == 1 and rf[0].kind == "LEAF" and rf[0].head == "Name(range)":
            isr = 1
    if isr == 1:
        env.set(nm, IR_INT)
        return
    ety: str = inf_iter_elem_ty(inf_ty_safe(m, env, ig[0]))
    if ety != "" and ety != "unknown":
        env.set(nm, ety)


def loc_hole_rebind(m: IrMod, env: Env, st: Node, cand: list[str],
                    evs: list[str], bad: list[int]) -> None:
    # 候选名的非空字面量重绑定：RHS 是 list[T] 时把 T 当证据；否则记 bad
    # （stage0 的赋值/调用点洞填充只在我们能证明的单类型情形建模）。
    vals: list[Node] = maybe_grp(st, "value:")
    if len(vals) != 1:
        return
    tg: list[Node] = maybe_grp(st, "target:")
    if len(tg) != 1:
        return
    t0: Node = tg[0]
    if t0.kind != "LEAF" or t0.head[0:5] != "Name(":
        return
    ci: int = idx_in_list(head_args(t0.head), cand)
    if ci < 0:
        return
    if loc_hole_is_empty_list(vals[0]) == 1:
        return
    vt: str = inf_ty_safe(m, env, vals[0])
    if vt[0:5] != "list[" or vt[5:len(vt) - 1] == "unknown" or vt == "":
        # 非 list 重绑定（如 junk = None）：stage0 局部槽类型保持首次绑定，
        # 不改变洞的元素类型，也不是负面证据。
        return
    loc_hole_join_ev(evs, ci, vt[5:len(vt) - 1])
    if evs[ci] == "unknown":
        bad[ci] = 1


def loc_hole_ev_stmts(m: IrMod, env: Env, stmts: list[Node], cand: list[str],
                      evs: list[str], bad: list[int]) -> None:
    # 按语句顺序：先绑定简单赋值/for 目标的窄类型，再收集本语句的 append 证据，
    # 最后递归进嵌套块（跳过嵌套 def/class 的作用域）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "FUNCDEF" or k == "CLASSDEF":
            i += 1
            continue
        if k == "LABELED":
            if st.head == "Assign":
                loc_hole_rebind(m, env, st, cand, evs, bad)
                loc_hole_assign_ty(m, env, st)
                loc_hole_sub_evidence(m, env, st, cand, evs)
            loc_hole_evidence(m, env, st, cand, evs)
        elif k == "FOR":
            loc_hole_for_bind(m, env, st)
            loc_hole_evidence(m, env, grp(st, "target:")[0], cand, evs)
            loc_hole_evidence(m, env, grp(st, "iter:")[0], cand, evs)
            loc_hole_ev_stmts(m, env, grp(st, "body:"), cand, evs, bad)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                loc_hole_ev_stmts(m, env, og, cand, evs, bad)
        elif k == "IF" or k == "WHILE" or k == "TRY" or k == "WITH":
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if (lab == "body:" or lab == "orelse:" or lab[0:7] == "except " or
                        lab == "finally:"):
                    loc_hole_ev_stmts(m, env, st.groups[j].kids, cand, evs, bad)
                else:
                    loc_hole_evidence(m, env, st.groups[j].kids[0], cand, evs)
                j += 1
            if k == "TRY":
                loc_hole_ev_stmts(m, env, st.elsebody, cand, evs, bad)
        else:
            loc_hole_evidence(m, env, st, cand, evs)
        loc_hole_apply(env, cand, evs)
        i += 1


def refine_empty_locals(m: IrMod, env: Env, stmts: list[Node], skip: list[str]) -> None:
    # R73 P0：函数体显式标注名预扫（for 目标重绑定保持声明类型）。
    ann_scan_locals(stmts, env)
    # 局部空 list 洞按 append 证据回填（无证据/冲突/unknown 保持原默认）。
    cand: list[str] = []
    dirty: list[str] = []
    loc_hole_mark(stmts, cand, dirty)
    if len(cand) == 0:
        return
    keep: list[str] = []
    i: int = 0
    while i < len(cand):
        nm: str = cand[i]
        ok: int = 1
        if idx_in_list(nm, dirty) >= 0 or idx_in_list(nm, skip) >= 0:
            ok = 0
        vi: int = env.find(nm)
        if vi >= 0 and env.get(nm) != "list[unknown]":
            ok = 0
        if ok == 1:
            keep.append(nm)
        i += 1
    if len(keep) == 0:
        return
    evs: list[str] = []
    bad: list[int] = []
    i = 0
    while i < len(keep):
        evs.append("")
        bad.append(0)
        i += 1
    ev_env: Env = inf_env_copy(env)
    loc_hole_ev_stmts(m, ev_env, stmts, keep, evs, bad)
    i = 0
    while i < len(keep):
        et: str = evs[i]
        if bad[i] == 0 and et != "":
            env.set(keep[i], "list[" + et + "]")
        i += 1


def fill_bare_list_holes(m: IrMod, body: list[Node]) -> None:
    fns: list[Node] = []
    bare_p: list[list[int]] = []
    bare_r: list[int] = []
    anymark: int = 0
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "FUNCDEF":
            fns.append(st)
            fi: int = fn_find(m, head_args(st.head))
            while len(bare_p) < fi:
                bare_p.append([])
                bare_r.append(0)
            if fi > 0:
                pos: int = 0
                ai: int = 0
                while ai < len(st.args_info):
                    a: ArgRec = st.args_info[ai]
                    if a.kind == "posonly" or a.kind == "arg":
                        while len(bare_p[fi - 1]) <= pos:
                            bare_p[fi - 1].append(0)
                        if hole_is_bare_list(a.ann) == 1:
                            bare_p[fi - 1][pos] = 1
                            anymark = 1
                        pos += 1
                    ai += 1
                rg: list[Node] = maybe_grp(st, "returns:")
                if len(rg) > 0 and hole_is_bare_list(rg[0]) == 1:
                    bare_r[fi - 1] = 1
                    anymark = 1
                # R76：返回注解里的**嵌套**洞（dict[str, list] / set / tuple[int, list]）
                # 也走本段尾部的 ret_hole_fill（否则 anymark==0 直接早退，洞停在
                # unknown，调用点把浮点元素当整数机器字，见 tests/run/202）。
                if len(rg) > 0 and hole_ann_has(rg[0]) == 1:
                    anymark = 1
        i += 1
    if anymark == 0:
        return
    gty: Env = Env()
    i = 0
    while i < len(body):
        st = body[i]
        if st.kind == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and tg[0].kind == "LEAF" and tg[0].head[0:5] == "Name(":
                at: str = hole_ann_safe(grp(st, "annotation:")[0])
                if at != "":
                    gty.set(head_args(tg[0].head), at)
        elif st.kind == "LABELED" and st.head == "Assign":
            # R61 T-COV B15：模块级简单赋值的窄类型也是裸 list 形参洞的调用点
            # 证据来源（stage0 typecheck 全程序遍历，如 cols = [0] * N）。
            tg2: list[Node] = maybe_grp(st, "target:")
            vg2: list[Node] = maybe_grp(st, "value:")
            if (len(tg2) == 1 and len(vg2) == 1 and tg2[0].kind == "LEAF" and
                    tg2[0].head[0:5] == "Name("):
                nm2: str = head_args(tg2[0].head)
                if gty.find(nm2) < 0:
                    vt2: str = inf_ty_safe(m, gty, vg2[0])
                    if vt2 != "":
                        gty.set(nm2, vt2)
        i += 1
    rnd: int = 0
    while rnd < 2:
        cfi: list[int] = []
        cpos: list[int] = []
        cty: list[str] = []
        i = 0
        while i < len(body):
            hole_walk_calls_coll(m, gty, body[i], cfi, cpos, cty)
            i += 1
        # R61 T-COV B15：函数体内的调用点证据（局部实参类型由窄推断给出，
        # 如 295 的 place 只在 count 里被调用）。证据不可定的函数跳过。
        i = 0
        while i < len(fns):
            stf: Node = fns[i]
            fif: int = fn_find(m, head_args(stf.head))
            if fif > 0:
                try:
                    envf: Env = Env()
                    pnf: list[str] = abi_param_names(stf)
                    ptf: list[str] = m.fn_params[fif - 1]
                    kf: int = 0
                    while kf < len(pnf) and kf < len(ptf):
                        envf.set(pnf[kf], ptf[kf])
                        kf += 1
                    bf: list[Node] = grp(stf, "body:")
                    inf_collect_locals(m, envf, bf)
                    refine_empty_locals(m, envf, bf, [])
                    kf = 0
                    while kf < len(bf):
                        hole_walk_calls_coll(m, envf, bf[kf], cfi, cpos, cty)
                        kf += 1
                except ValueError:
                    pass
            i += 1
        i = 0
        while i < len(cfi):
            fi = cfi[i]
            pos = cpos[i]
            t: str = cty[i]
            if (fi < len(bare_p) and pos < len(bare_p[fi]) and bare_p[fi][pos] == 1 and
                    t != "" and t != "list[unknown]"):
                # 单类型收敛：该洞的**已知**调用点证据必须同类且都是 list[T]；
                # 证据不可定的调用点（函数体局部实参）不参与否决，"" 不 poison
                # （R61 T-COV B15：513 的模块级访问与 run_case 内调用混合形态）。
                agree: int = 1
                if ty_is_list_ty(t) == 0:
                    agree = 0
                j: int = 0
                while j < len(cfi):
                    if cfi[j] == fi and cpos[j] == pos:
                        if cty[j] != "" and cty[j] != "list[unknown]" and cty[j] != t:
                            agree = 0
                    j += 1
                if agree == 1 and m.fn_params[fi][pos] == "list[unknown]":
                    m.fn_params[fi] = hole_list_replace(m.fn_params[fi], pos, t)
            i += 1
        ret_hole_fill(m, fns, bare_r)
        rnd += 1


def async_prim_heap(t: str) -> int:
    # R59 B07：任务/Future/asyncio 原语都是 RC 堆值（stage0 traits heap 口径）；
    # 文本 = typecheck/query.h 的 type_name_impl（task[T]/future[T]/asyncio.*）。
    if t == "task" or t[0:5] == "task[" or t == "future" or t[0:7] == "future[":
        return 1
    if (t == "asyncio.Event" or t == "asyncio.Lock" or t == "asyncio.Semaphore" or
            t == "asyncio.Timeout" or t == "asyncio.TaskGroup" or
            t == "asyncio.Queue" or t[0:14] == "asyncio.Queue["):
        return 1
    return 0


def _check_func_stream(m: IrMod, n: Node) -> None:
    # R57 T-COV covinf：precompute 期的结构检查（默认值/async/装饰器）保留；
    # 形参/返回的类型支持面检查推迟到 infer_validate（缺注解要等推断回填）。
    # R62 T-COV B12：默认参数值在调用点补（stage0 bind_args 的 default_of 口径）；
    # 这里不再整函数拒绝，只要求默认值形态可发射（字面量或模块级全局名）。
    if n.head.find(" async") >= 0:
        async_body_ok(m, n)
    if len(n.dec_exprs) > 0:
        unsup("decorator")


def _check_func_body(m: IrMod, n: Node) -> None:
    # 兼容旧调用点：结构 + 已注解部分的类型面（缺注解跳过，交给 infer_validate）。
    _check_func_stream(m, n)
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            t: str = inf_ann_safe(a.ann)
            if t != "" and sup_ty(t) == 0:
                unsup("non-int parameter type " + t)
        i += 1
    r: str = inf_ret_or_empty(n)
    if r != "" and sup_ty(r) == 0:
        unsup("non-int return type " + r)


def ty_is_cls(t: str) -> int:
    i: int = 0
    while i < len(CLASS_TYS):
        if CLASS_TYS[i] == t:
            return 1
        i += 1
    return 0


def cls_node_used(n: Node, cname: str) -> int:
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head == "Name(" + cname + ")":
            return 1
        # R60 cov-class：类泛型下标构造 `C[int](...)`（类型参数擦除后仍构造）。
        if len(fk) == 1 and fk[0].kind == "BIN" and fk[0].head == "Subscript":
            if (len(fk[0].kids) > 0 and fk[0].kids[0].kind == "LEAF" and
                    fk[0].kids[0].head == "Name(" + cname + ")"):
                return 1
    if n.kind == "BIN" and n.head[0:11] == "Attribute(.":
        # R60 cov-class：类名当属性接收者（`C.x` 读类属性）也算类被使用
        #（stage0 need_class_obj 会为它建类对象单例）。
        if len(n.kids) == 1 and n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(" + cname + ")":
            return 1
    if n.kind == "BIN" and n.head == "Raise" and len(n.kids) >= 1:
        # R57 R-COV：裸类名 raise（raise MyError / raise MyError from None）也算
        # 类被使用（否则平异常类会被「never constructed」fail-closed 误杀）。
        if n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(" + cname + ")":
            return 1
    i: int = 0
    while i < len(n.groups):
        if cls_node_used_list(n.groups[i].kids, cname) == 1:
            return 1
        i += 1
    return cls_node_used_list(n.kids, cname)


def cls_node_used_list(ns: list[Node], cname: str) -> int:
    i: int = 0
    while i < len(ns):
        if cls_node_used(ns[i], cname) == 1:
            return 1
        i += 1
    return 0


def cls_used_as_base(ns: list[Node], cname: str) -> int:
    # R55 cover2：作为别的类的基类出现 = stage0 侧「类对象/方法都被降级」的
    # 使用形态（即便本类从没被构造）。只扫模块级 class 行的 bases。
    i: int = 0
    while i < len(ns):
        st: Node = ns[i]
        if st.kind == "CLASSDEF":
            k: int = 0
            while k < len(st.kids):
                b: Node = st.kids[k]
                if b.kind == "LEAF" and b.head == "Name(" + cname + ")":
                    return 1
                k += 1
        i += 1
    return 0


def cls_ann_ty(n: Node, ctx: str) -> str:
    # R57 T-COV covinf：缺注解记 ""（方法形参推断期回填，infer_validate 兜底）。
    if n.kind == "":
        return ""
    t: str = ann_ty(n)
    # R61 B01：object/Any 注解 → stage0 unknown 域字段（field_heap=2，按注册表
    # 保守释放；值面由 lower 的 unknown 路径处理）。
    if t == "unknown":
        return t
    if sup_ty(t) == 0:
        # R46 b02ann：错误文本保持 "annotation " 前缀（桶归因与 ann_ty 同口径），
        # 但明确区分「注解形状已解码、下游类型面未建模」的 fail-closed 边界。
        unsup("annotation class member type " + t + " (" + ctx + ")")
    return t


# ── R38 G21：隐式字段（__init__/方法体里 self.x = v，类体无标注）──────────
# stage0 typecheck 语义（src/typecheck/stmt.cpp add_implicit_field +
# fieldtype.cpp R31 定型）：
#   * 写点 = 声明类自己方法里的 self.x = v（任意方法，检查序 = 方法声明序）；
#   * 类体无标注的字段类型由写点值类型定；R31 hint 可定型时字段在方法体检查
#     前按名字字典序预建（apply_field_hints），不可定型时按首写序追加；
#   * 外部写（o.x = v）会让该字段整条放弃定型 → 首写序。
# 本实现只建模可证明的形态，其余 fail-closed：写点类型互不相同 / 值类型推不出 /
# 空 list 字面量（类型洞要等使用点回填，未建模）/ None 初值。


def attr_self_name(tg: Node) -> str:
    # 赋值目标 self.<name> → name；其余（局部/全局/下标/其他属性）→ ""。
    if tg.kind != "BIN" or tg.head[0:11] != "Attribute(.":
        return ""
    if len(tg.kids) != 1:
        return ""
    b: Node = tg.kids[0]
    if b.kind == "LEAF" and b.head == "Name(self)":
        return tg.head[11:len(tg.head) - 1]
    return ""


# ── R60 cov-class：类属性 / 字段默认值 / 类体求值命名空间 ──────────────
# stage0 口径（src/lower/class_lower.cpp）：类体里无标注的赋值是类属性，存
# 隐藏全局 __pa_cattr_<Cls>_<name>（方法体/实例读到的也是这一份）；带标注的
# 赋值是字段，类体求值结果存 __pyadamas$cbv$<Cls>$<field> 供构造点直接读。
# 本轮只建模「声明类自己那份 + 无派生覆盖」的窄子集：派生类覆盖同名类属性
# （运行期按类号派发 class_attr_load_dyn）与继承属性的 COW 写（子类第一次写
# 时建自己那份 + flag）一律 fail-closed。
def cls_lit_ty(n: Node) -> str:
    # 常量字面量的 stage0 类型文本；非字面量返回 ""（调用方 fail-closed）。
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return ""
    inner: str = const_inner(n.head)
    if inner == "None":
        return IR_NONE
    if inner == "True" or inner == "False":
        return IR_BOOL
    if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
        return IR_STR
    if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
        return "bytes"
    if node_has_label(n, "float") == 1:
        return IR_FLOAT
    if inner[0:4] == "big ":
        return "big"
    if len(inner) > 3 and inner[len(inner) - 3:] == "u64":
        return "u64"
    if inner.find(".") >= 0 or inner.find("e") >= 0:
        return ""
    return IR_INT


def cls_cattr_decl(ci: Cls, name: str) -> int:
    # 本类自己声明的类属性下标；-1 = 本类没声明（可能继承）。
    i: int = 0
    while i < len(ci.class_attrs):
        if ci.class_attrs[i] == name:
            return i
        i += 1
    return -1


def cls_cattr_owner(ci: Cls, name: str) -> int:
    # 沿 base 链找声明该属性的类下标；-1 = 整条链都没声明。
    k: int = ci.cid
    while k >= 0:
        if cls_cattr_decl(CLASSES[k], name) >= 0:
            return k
        k = CLASSES[k].base_cid
    return -1


def cls_cattr_ty(ci: Cls, name: str) -> str:
    oi: int = cls_cattr_owner(ci, name)
    if oi < 0:
        return ""
    return CLASSES[oi].class_attr_tys[cls_cattr_decl(CLASSES[oi], name)]


def cls_cattr_global(m: IrMod, owner: Cls, name: str) -> int:
    di: int = cls_cattr_decl(owner, name)
    if di < 0:
        unsup("class attribute not declared: " + owner.name + "." + name)
    gi: int = owner.class_attr_gis[di]
    if gi < 0:
        gi = gadd(m, "__pa_cattr_" + owner.name + "_" + name,
                  owner.class_attr_tys[di])
        owner.class_attr_gis[di] = gi
    return gi
