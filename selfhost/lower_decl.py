# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_decl.py —— R50 新增段：lower_ir.py 尾段按原行序切出（顶层函数表/类声明辅助），
# 单文件 <=1200 行硬限；逻辑不变，纯文本切片。
# 顺序契约：lower_ir.py → lower_decl.py → lower_import.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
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
                m.fn_scan_count += ci_fn_slots(CLASSES[ci]) + 1
            elif CLASSES[ci].rich == 1:
                # R57 R-COV：富异常编方法但无 ctor 包装（stage0 class_lower 的
                # rich 分支不 compile_ctor_wrapper）。
                m.fn_scan_count += ci_fn_slots(CLASSES[ci])
        elif k == "FUNCDEF":
            nm: str = head_args(st.head)
            names: list[str] = arg_pos_params(st)
            ptypes: list[str] = arg_pos_types(st)
            if len(names) != len(ptypes):
                unsup("parameter annotation count mismatch: " + nm)
            _check_func_stream(st)
            # R57 T-COV async：协程占两个函数槽（stage0 compile_suspendable_function
            # 先 add_func(label+"$resume")、再 add_func(label)）。协程返回类型在
            # fn_rets 里存 coroutine[元素类型]；函数体里的嵌套 def 由 async_body_ok
            # 拒绝，不递归。
            asy0: int = 0
            if st.head.find(" async") >= 0:
                asy0 = 1
            rtx0: str = inf_ret_or_empty(st)
            if asy0 == 1:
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


def hole_scan_returns(m: IrMod, env: Env, stmts: list[Node], out: list[str]) -> None:
    # 收集函数体里所有 return 表达式的窄类型（递归进入嵌套块，跳过嵌套函数/类）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "FUNCDEF" or k == "CLASSDEF":
            i += 1
            continue
        if k == "BIN" and st.head == "Return":
            if len(st.kids) == 1:
                out.append(hole_expr_ty(m, env, st.kids[0]))
            else:
                out.append("")
        elif k == "IF" or k == "WHILE" or k == "FOR" or k == "TRY" or k == "WITH":
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab == "body:" or lab == "orelse:" or lab[0:7] == "except " or lab == "finally:":
                    hole_scan_returns(m, env, st.groups[j].kids, out)
                j += 1
            if k == "TRY":
                hole_scan_returns(m, env, st.elsebody, out)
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
        i = 0
        while i < len(cfi):
            fi = cfi[i]
            pos = cpos[i]
            t: str = cty[i]
            if fi < len(bare_p) and pos < len(bare_p[fi]) and bare_p[fi][pos] == 1:
                # 单类型收敛：该洞的**所有**调用点证据必须同类且都是 list[T]；
                # 多类型/证据不可定时保持 list[unknown]（stage0 same_degradable_shell）。
                agree: int = 1
                if t == "" or ty_is_list_ty(t) == 0:
                    agree = 0
                j: int = 0
                while j < len(cfi):
                    if cfi[j] == fi and cpos[j] == pos:
                        if cty[j] != t:
                            agree = 0
                    j += 1
                if agree == 1 and m.fn_params[fi][pos] == "list[unknown]":
                    m.fn_params[fi] = hole_list_replace(m.fn_params[fi], pos, t)
            i += 1
        i = 0
        while i < len(fns):
            st: Node = fns[i]
            fi: int = fn_find(m, head_args(st.head))
            if fi > 0 and bare_r[fi - 1] == 1:
                env: Env = Env()
                pn: list[str] = arg_pos_params(st)
                pt: list[str] = m.fn_params[fi - 1]
                ai: int = 0
                while ai < len(pn) and ai < len(pt):
                    env.set(pn[ai], pt[ai])
                    ai += 1
                bstmts: list[Node] = grp(st, "body:")
                hole_infer_locals(m, env, bstmts)
                rets: list[str] = []
                hole_scan_returns(m, env, bstmts, rets)
                if len(rets) > 0:
                    t0: str = rets[0]
                    ok: int = 0
                    if t0 != "" and ty_is_list_ty(t0) == 1:
                        ok = 1
                        ri: int = 1
                        while ri < len(rets):
                            if rets[ri] != t0:
                                ok = 0
                            ri += 1
                    if ok == 1:
                        m.fn_rets[fi - 1] = t0
            i += 1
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


def _check_func_stream(n: Node) -> None:
    # R57 T-COV covinf：precompute 期的结构检查（默认值/async/装饰器）保留；
    # 形参/返回的类型支持面检查推迟到 infer_validate（缺注解要等推断回填）。
    if len(n.defaults) > 0 or len(n.kw_defaults) > 0:
        unsup("default parameter value")
    if n.head.find(" async") >= 0:
        async_body_ok(n)
    if len(n.dec_exprs) > 0:
        unsup("decorator")


def _check_func_body(n: Node) -> None:
    # 兼容旧调用点：结构 + 已注解部分的类型面（缺注解跳过，交给 infer_validate）。
    _check_func_stream(n)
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


def cls_cattr_dyn_ok(ci: Cls, name: str) -> int:
    # 实例读类属性时 stage0 按运行期类号派发（class_attr_load_dyn）：只要某个
    # 本地派生类重新声明了同名属性，静态读就不等价。窄子集遇到即 fail-closed。
    i: int = 0
    while i < len(CLASSES):
        k: Cls = CLASSES[i]
        if k.cid != ci.cid and cls_cattr_decl(k, name) >= 0:
            q: int = k.base_cid
            while q >= 0:
                if q == ci.cid:
                    return 0
                q = CLASSES[q].base_cid
        i += 1
    return 1


def cls_cattr_load(m: IrMod, f: IrFn, ci: Cls, name: str) -> int:
    if cls_cattr_dyn_ok(ci, name) == 0:
        unsup("class attribute dynamic dispatch " + ci.name + "." + name)
    oi: int = cls_cattr_owner(ci, name)
    if oi < 0:
        unsup("class attribute not declared: " + ci.name + "." + name)
    owner: Cls = CLASSES[oi]
    di: int = cls_cattr_decl(owner, name)
    ty: str = owner.class_attr_tys[di]
    if ty == "":
        # 非字面量类属性值延迟到类体求值点定型：方法体（先于类体求值编译）
        # 引用它时类型还不知道 -> fail-closed。
        unsup("class attribute type not inferred: " + owner.name + "." + name)
    gi: int = cls_cattr_global(m, owner, name)
    return e_load_global(m, f, gi, ty)


def cls_cattr_store(m: IrMod, f: IrFn, ci: Cls, name: str, v: int, vty: str) -> None:
    # 只建模「声明类自己写自己那份」。继承属性的 COW 写（子类建自己那份 +
    # __pa_cattr_own_<Cls>_<name> 标志）未建模 -> fail-closed。
    di: int = cls_cattr_decl(ci, name)
    if di < 0:
        unsup("class attribute assignment to inherited " + ci.name + "." + name)
    ty: str = ci.class_attr_tys[di]
    if ty == "":
        # 首次（类体）求值：值静态类型即类属性类型（stage0 typecheck 同口径）。
        ci.class_attr_tys[di] = vty
        ty = vty
    v = coerce(m, f, v, vty, ty)
    gi: int = cls_cattr_global(m, ci, name)
    store_global(m, f, gi, v)


def cb_reset(m: IrMod) -> None:
    while len(m.cb_names) > 0:
        m.cb_names.pop()
    while len(m.cb_vals) > 0:
        m.cb_vals.pop()
    while len(m.cb_tys) > 0:
        m.cb_tys.pop()
    while len(m.cb_attr_names) > 0:
        m.cb_attr_names.pop()
    while len(m.cb_attr_gis) > 0:
        m.cb_attr_gis.pop()
    while len(m.cb_attr_tys) > 0:
        m.cb_attr_tys.pop()


def cb_val_find(m: IrMod, name: str) -> int:
    i: int = 0
    while i < len(m.cb_names):
        if m.cb_names[i] == name:
            return i
        i += 1
    return -1


def cb_attr_find(m: IrMod, name: str) -> int:
    i: int = 0
    while i < len(m.cb_attr_names):
        if m.cb_attr_names[i] == name:
            return i
        i += 1
    return -1


def cb_note_val(m: IrMod, name: str, v: int, ty: str) -> None:
    i: int = cb_val_find(m, name)
    if i >= 0:
        m.cb_vals[i] = v
        m.cb_tys[i] = ty
        return
    m.cb_names.append(name)
    m.cb_vals.append(v)
    m.cb_tys.append(ty)


def cb_note_attr(m: IrMod, name: str, gi: int, ty: str) -> None:
    i: int = cb_attr_find(m, name)
    if i >= 0:
        m.cb_attr_gis[i] = gi
        m.cb_attr_tys[i] = ty
        return
    m.cb_attr_names.append(name)
    m.cb_attr_gis.append(gi)
    m.cb_attr_tys.append(ty)
