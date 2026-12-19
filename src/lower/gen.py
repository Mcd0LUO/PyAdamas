# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_gen.py ——新增段：B08 生成器最小子集（module 级 def + yield 的
# resume 状态机 / 生成器堆帧 / for-gen 生成器迭代分支）。参考 stage0 cpp-final:src/lower/gen.cpp
# 的 lower_yield/emit_yield 与 gen_suspend.cpp 的 compile_suspendable_function(frame_kind=0)。
# 顺序契约：lower_async2.py → lower_gen.py → lower_gen2.py → lower_closure.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


def gen_frame_slot_ok(t: str) -> bool:
    # 生成器 resume 帧的槽类型面：标量域 + 堆域（str/容器/类实例/生成器）。
    # 堆槽由 release_heap_slots 在 gen_finish/close 路径按 rc_dec 释放（stage0
    # release_slots 的堆槽口径）；unknown 槽只释放 owned 的（slot_owned=1）。
    if async_scalar_ty(t):
        return True
    if t == "unknown":
        return True
    return is_heap(t) == 1


def gen_params_ok(n: Node) -> bool:
    # 形参面：位置形参（varargs/kwonly/kwargs 子集外）。缺注解允许：precompute
    # 之后 infer_missing_annot 会回填，仍未回填的由 compile 期槽类型校验兜底。
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind != "posonly" and a.kind != "arg":
            return False
        t: str = hole_ann_safe(a.ann)
        if t != "" and not async_scalar_ty(t) and is_heap(t) == 0 and t != "unknown":
            return False
        i += 1
    return True


def gen_is_num_ty(t: str) -> bool:
    # 数值域（int/bool/float）：join 规则与 stage0 typecheck 的窄子集对齐。
    if t == IR_INT or t == IR_BOOL or t == IR_FLOAT:
        return True
    return False


def gen_join_elem(a: str, b: str) -> str:
    # stage0 typecheck join 的窄子集：同类型直通；int/bool/float 数值域按
    # float 优先；u64 与其它类型混合、str/None 与其它类型混合一律 ""（未建模，
    # 语法上仍可定型但生成器元素类型会变成联合/unknown 的单子集外形态）。
    if a == "":
        return b
    if b == "":
        return a
    if a == b:
        return a
    if a == "unknown" or b == "unknown":
        return "unknown"
    if gen_is_num_ty(a) and gen_is_num_ty(b):
        if a == IR_FLOAT or b == IR_FLOAT:
            return IR_FLOAT
        return IR_INT
    return ""


def gen_value_ty(env: Env, e: Node) -> str:
    # 生成器元素类型的窄语法定型（仅用于「注解不是 Generator[...]」时从
    # yield 值推导 generator[Y]）：name/常量/数值算术/布尔/比较/一元/条件式；
    # 其余形态返回 ""（该 def 不按生成器建模，yield 处 fail-closed）。
    if e.kind == "LEAF":
        h: str = e.head
        if h.startswith("Name("):
            nm: str = head_args(h)
            vi: int = env.find(nm)
            if vi >= 0:
                return env.tys[vi]
            return ""
        if h.startswith("Constant("):
            inner: str = const_inner(h)
            if inner in ("True", "False"):
                return IR_BOOL
            if inner == "None":
                return IR_NONE
            if node_has_label(e, "float"):
                return IR_FLOAT
            if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
                return IR_STR
            if len(inner) > 1 and inner[0] == "b":
                return ""
            if inner.startswith("big "):
                return ""
            if len(inner) > 3 and inner.endswith("u64"):
                return "u64"
            return IR_INT
        return ""
    # 脱糖合成的调用是 LABELED/Call（parser 原生是 CALL/Call）；两种都认。
    if e.kind == "CALL" or node_class(e) == "Call":
        # T-COV B08：yield 值的窄类型推断补内建调用（len/str/int/float/
        # bool/abs）——stage0 typecheck 的内建返回类型口径。
        fk0: list[Node] = maybe_grp(e, "func:")
        if len(fk0) == 1 and is_name_expr(fk0[0]):
            bn: str = head_args(fk0[0].head)
            if bn in ("len", "int"):
                return IR_INT
            if bn == "str":
                return IR_STR
            if bn == "float":
                return IR_FLOAT
            if bn == "bool":
                return IR_BOOL
            if bn == "abs":
                args0: list[Node] = maybe_grp(e, "args:")
                if len(args0) == 1:
                    return gen_value_ty(env, args0[0])
            # 推导式脱糖后的容器构造调用 list/set/dict/tuple(<生成器调用>)，
            # 以及生成器函数值调用。元素类型来自生成器元素域（stage0 typecheck
            # 对 list(gen)/dict(gen) 的内建返回类型口径；dict 的元素是 (k, v)
            # 元组）。推断不出的仍是 ""（不猜）。
            args1: list[Node] = maybe_grp(e, "args:")
            if len(args1) == 1 and (bn == "list" or bn == "set" or bn == "dict" or
                                    bn == "tuple"):
                at1: str = gen_value_ty(env, args1[0])
                if at1.startswith("generator[") and at1[len(at1) - 1:len(at1)] == "]":
                    in1: str = at1[10:len(at1) - 1]
                    if bn == "list":
                        return "list[" + in1 + "]"
                    if bn == "set":
                        return "set[" + in1 + "]"
                    if bn == "dict" and ty_is_tuple_ty(in1) == 1:
                        es1: list[str] = tuple_elem_tys(in1)
                        if len(es1) == 2:
                            return "dict[" + es1[0] + ", " + es1[1] + "]"
                return ""
            # 生成器函数值调用（合成 __pyadamas$gen_N / lambda 名已在 Y 推导
            # 环境里登记）：返回类型取函数值类型文本的返回段；未登记不猜。
            vi0: int = env.find(bn)
            if vi0 >= 0:
                parts0: list[str] = ty_func_parts(env.tys[vi0])
                if parts0:
                    return parts0[len(parts0) - 1]
        return ""
    if e.kind == "SEQ" and (e.head == "Tuple" or e.head == "List" or e.head == "Set"):
        # 容器字面量 yield 值（dict 推导式合成生成器的元素是 (key, value)
        # 元组）——按元素类型 join 出容器类型；任一元素定不出就不猜。
        parts: list[str] = []
        i2: int = 0
        while i2 < len(e.kids):
            t4: str = gen_value_ty(env, e.kids[i2])
            if t4 == "":
                return ""
            parts.append(t4)
            i2 += 1
        if e.head == "Tuple":
            nm4: str = "tuple"
        elif e.head == "List":
            nm4 = "list"
        else:
            nm4 = "set"
        s4: str = nm4 + "["
        i2 = 0
        while i2 < len(parts):
            if i2 > 0:
                s4 += ", "
            s4 += parts[i2]
            i2 += 1
        return s4 + "]"
    if e.kind != "BIN":
        return ""
    h2: str = e.head
    if h2 == "Compare":
        return IR_BOOL
    if h2.startswith("UnaryOp("):
        op2: str = head_args(h2)
        t2: str = gen_value_ty(env, e.kids[0])
        if t2 == "":
            return ""
        if op2 == "not":
            return IR_BOOL
        if op2 in ("-", "~"):
            if t2 == IR_FLOAT and op2 == "-":
                return IR_FLOAT
            if gen_is_num_ty(t2):
                return IR_INT
        return ""
    if h2.startswith("BinOp("):
        op: str = head_args(h2)
        ta: str = gen_value_ty(env, e.kids[0])
        tb: str = gen_value_ty(env, e.kids[1])
        if ta == "" or tb == "":
            return ""
        if op == "+" and ta == IR_STR and tb == IR_STR:
            return IR_STR
        if op not in ("+", "-", "*", "//", "%", "**"):
            return ""
        if gen_is_num_ty(ta) and gen_is_num_ty(tb):
            if ta == IR_FLOAT or tb == IR_FLOAT:
                return IR_FLOAT
            return IR_INT
        return ""
    if h2.startswith("BoolOp("):
        out: str = ""
        i: int = 0
        while i < len(e.kids):
            t3: str = gen_value_ty(env, e.kids[i])
            if t3 != IR_INT and t3 != IR_BOOL:
                return ""
            if out == "":
                out = t3
            else:
                out = gen_join_elem(out, t3)
                if out == "":
                    return ""
            i += 1
        return out
    if h2 == "IfExp":
        body: list[Node] = maybe_grp(e, "body:")
        orelse: list[Node] = maybe_grp(e, "orelse:")
        if len(body) != 1 or len(orelse) != 1:
            return ""
        tb2: str = gen_value_ty(env, body[0])
        te2: str = gen_value_ty(env, orelse[0])
        if tb2 == "" or te2 == "":
            return ""
        return gen_join_elem(tb2, te2)
    return ""




def synth_def_fty(n: Node) -> str:
    # 未登记合成 def（生成器体里的 lambda/生成器表达式，precompute 要等
    # 外层生成器占槽后才登记）的函数值类型文本：形参面照 ABI（缺注解 =
    # unknown，含默认值/*args/**kwargs 标记），返回类型记 unknown（此时还没有
    # infer_returns_mod 的证据；只用于函数值静态分派，不当作调用结果类型）。
    ps: list[str] = abi_param_types(n, head_args(n.head))
    i: int = 0
    while i < len(ps):
        if ps[i] == "":
            ps[i] = "unknown"
        i += 1
    meta: list[int] = abi_param_meta(n)
    npos: int = meta[0]
    nkw: int = meta[1]
    hv: int = meta[2]
    hk: int = meta[3]
    pdefs: list[int] = meta[4:len(meta)]
    s: str = "func("
    first: bool = True
    i = 0
    while i < npos:
        if not first:
            s += ", "
        s += ps[i]
        if i < len(pdefs) and pdefs[i] == 1:
            s += "=?"
        first = False
        i += 1
    if nkw > 0:
        if not first:
            s += ", "
        s += "*"
        first = False
        i = 0
        while i < nkw:
            s += ", " + ps[npos + i]
            if npos + i < len(pdefs) and pdefs[npos + i] == 1:
                s += "=?"
            i += 1
    if hv == 1:
        if not first:
            s += ", "
        s += "*" + list_inner_ty(ps[npos + nkw])
        first = False
    if hk == 1:
        if not first:
            s += ", "
        s += "**"
        din: str = dict_inner_ty(ps[npos + nkw + hv])
        p: int = din.find(", ")
        if p >= 0:
            s += din[p + 2:len(din)]
        else:
            s += "unknown"
    s += ") -> unknown"
    return s


def gen_ann_collect(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # 生成器 body 里的局部类型（Y 推导用）：标注赋值 + 单名普通赋值（stage0
    # typecheck 的「首次绑定定型」顺序口径）+ 循环变量（按迭代源元素类型）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and is_name_expr(tg[0]):
                t: str = hole_ann_safe(grp(st, "annotation:")[0])
                if t != "":
                    env.set(head_args(tg[0].head), t)
                else:
                    vals: list[Node] = maybe_grp(st, "value:")
                    if len(vals) == 1:
                        t2: str = gen_value_ty(env, vals[0])
                        if t2 != "":
                            env.set(head_args(tg[0].head), t2)
        elif k == "LABELED" and st.head == "Assign":
            tg2: list[Node] = maybe_grp(st, "target:")
            vals2: list[Node] = maybe_grp(st, "value:")
            if len(tg2) == 1 and len(vals2) == 1 and is_name_expr(tg2[0]):
                nm2: str = head_args(tg2[0].head)
                if env.find(nm2) < 0:
                    t3: str = gen_value_ty(env, vals2[0])
                    if vals2[0].kind == "BIN" and vals2[0].head == "Yield":
                        t3 = "unknown"
                    if t3 != "":
                        env.set(nm2, t3)
        elif k == "FUNCDEF":
            # 生成器体里的嵌套 def/lambda（推导式脱糖合成）名字也要进
            # Y 推导环境，否则 yield 值引用它时维度丢失（dict 推导式的值
            # 是 lambda → generator[tuple[unknown, unknown]]）。已登记项按
            # （名字, 行）取函数值类型；本生成器还在 gen_detect 阶段、体内
            # 合成 def 尚未登记时按形参面直接构造（返回类型记 unknown，只
            # 用于函数值静态分派，不猜调用结果类型）。
            nmf: str = head_args(st.head)
            if env.find(nmf) < 0:
                ffi: int = inf_fn_find_node(m, st)
                if ffi > 0:
                    pfi: list[str] = m.fn_info[ffi - 1].params
                    okfi: bool = True
                    for item in pfi:
                        if item == "":
                            okfi = False
                    if okfi:
                        env.set(nmf, inf_fn_fty(m, ffi, m.fn_info[ffi - 1].abi_return))
                else:
                    env.set(nmf, synth_def_fty(st))
        elif k == "IF":
            j: int = 0
            while j < len(st.groups):
                if st.groups[j].label != "branch(test):":
                    gen_ann_collect(m, env, st.groups[j].kids)
                j += 1
        elif k == "WHILE":
            gen_ann_collect(m, env, grp(st, "body:"))
            og: list[Node] = maybe_grp(st, "orelse:")
            if og:
                gen_ann_collect(m, env, og)
        elif k == "FOR":
            tgf: list[Node] = maybe_grp(st, "target:")
            itf: list[Node] = maybe_grp(st, "iter:")
            if len(tgf) == 1 and len(itf) == 1 and is_name_expr(tgf[0]):
                ety: str = gen_iter_elem_ty(m, env, itf[0])
                if ety != "":
                    env.set(head_args(tgf[0].head), ety)
            gen_ann_collect(m, env, grp(st, "body:"))
            og2: list[Node] = maybe_grp(st, "orelse:")
            if og2:
                gen_ann_collect(m, env, og2)
        i += 1


def gen_yields_collect(stmts: list[Node], out: list[Node]) -> None:
    # 收集 body 里的 yield 表达式节点：此后按表达式子树递归收集（yield 允许
    # 出现在任意子表达式位置，如 three(1, (yield 1), 3)），嵌套函数/类/lambda/
    # 推导式属于别的作用域，不下探。
    i: int = 0
    while i < len(stmts):
        gen_yield_nodes(stmts[i], out)
        i += 1


def gen_yield_nodes(n: Node, out: list[Node]) -> None:
    if n.kind == "BIN" and (n.head == "Yield" or n.head == "YieldFrom"):
        out.append(n)
    if (n.kind == "FUNCDEF" or n.kind == "CLASSDEF" or n.kind == "LAMBDA" or
            n.kind == "LC" or n.kind == "DCMP" or n.kind == "SCGE"):
        return
    i: int = 0
    while i < len(n.kids):
        gen_yield_nodes(n.kids[i], out)
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            gen_yield_nodes(gk[ii], out)
            ii += 1
        j += 1


def gen_infer_elem_ty(m: IrMod, n: Node, body: list[Node]) -> str:
    # 注解不是 Generator[...] 时（如 -> int / 无返回注解），stage0 typecheck 的
    # 生成器元素类型 = 各 yield 值类型的 join。本函数按窄语法定型 + join 复刻；
    # 任何 yield 值定型不出/join 落在子集外都返回 ""（该 def 不按生成器建模）。
    env: Env = Env()
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            t: str = hole_ann_safe(a.ann)
            if t == "":
                # stage0 typecheck 第一阶段：缺注解形参先按 unknown 定型。
                t = "unknown"
            env.set(a.name, t)
        i += 1
    return gen_infer_elem_ty_env(m, env, body)




def gen_expr_ok(e: Node) -> int:
    # T-COV B08：生成器体内的表达式——不再按标量白名单收窄：表达式走
    # gen_stmt_inner 的通用降级（与普通函数同一份代码，is_generator 只改水位/
    # 清理口径）。yield 允许出现在任意子表达式（挂起/续跑由 spill 溢出处理）；
    # await 在同步生成器里是语义错误，仍拒绝；嵌套作用域（lambda/推导式）
    # 要独立的函数槽，也拒绝。
    if gen_node_has_await(e):
        return 0
    if e.kind == "LAMBDA" or e.kind == "LC" or e.kind == "SCGE" or e.kind == "DCMP":
        return 0
    return 1


def gen_expr_has_yield(e: Node) -> int:
    # 表达式子树里是否含 yield/yield from（嵌套 def/class/推导式不算）。
    return cov_has_yield_node(e)


def gen_node_has_await(n: Node) -> bool:
    # 表达式子树里是否含 await（普通生成器里 await 是语义错误；本编译器的 canonical
    # 路径没有 typecheck 段，必须在生成器子集判定里显式拒绝，避免发 gen.await）。
    if n.kind == "BIN" and n.head == "Await":
        return True
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF" or n.kind == "LAMBDA":
        return False
    i: int = 0
    while i < len(n.kids):
        if gen_node_has_await(n.kids[i]):
            return True
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            if gen_node_has_await(gk[ii]):
                return True
            ii += 1
        j += 1
    return False


def gen_try_has_susp(n: Node) -> bool:
    # try 子树里是否有 yield/await（嵌套 def/class/lambda 内部的属于别的作用域）。
    if n.kind == "BIN" and (n.head == "Yield" or n.head == "YieldFrom" or n.head == "Await"):
        return True
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF" or n.kind == "LAMBDA":
        return False
    i: int = 0
    while i < len(n.kids):
        if gen_try_has_susp(n.kids[i]):
            return True
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            if gen_try_has_susp(gk[ii]):
                return True
            ii += 1
        j += 1
    return False


def gen_block_ok(stmts: list[Node]) -> bool:
    i: int = 0
    while i < len(stmts):
        if gen_stmt_ok(stmts[i]) == 0:
            return False
        if stmts[i].kind == "BIN" and stmts[i].head == "Return":
            # 同块 return 之后的语句是死代码（stage0 的终结块语义不建模），
            # 子集外 fail-closed（保留该 return 作为块尾）。
            if i + 1 != len(stmts):
                return False
        i += 1
    return True


def gen_stmt_ok(st: Node) -> int:
    # 生成器 body 的语句白名单（未列出的语句形态一律子集外，退回 yield 处 fail-closed）。
    k: str = st.kind
    # 嵌套 def/class 是别的作用域（不挂起）；stage0 的生成器子集允许它们
    # （推导式里的 lambda 脱糖成嵌套 def，见 desugar_class.desugar_genexpr）。
    if k in ("FUNCDEF", "CLASSDEF"):
        return 1
    if k == "LEAF":
        if st.head == "Pass" or st.head == "Break" or st.head == "Continue":
            return 1
        return 0
    if k == "LABELED":
        h: str = st.head
        if h == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) != 1:
                return 0
            if not is_name_expr(tg[0]):
                return 0
            vals: list[Node] = maybe_grp(st, "value:")
            if not vals:
                return 1
            return gen_expr_ok(vals[0])
        if h == "Assign":
            ntgt: int = 0
            j: int = 0
            while j < len(st.groups):
                if st.groups[j].label == "target:":
                    ntgt += 1
                    if not is_name_expr(st.groups[j].kids[0]):
                        return 0
                j += 1
            if ntgt != 1:
                return 0
            vals2: list[Node] = maybe_grp(st, "value:")
            if len(vals2) != 1:
                return 0
            if vals2[0].kind == "BIN" and vals2[0].head == "Yield":
                # send 接收：x = yield v（值类型 unknown；挂起值面同 ExprStmt 口径）。
                y: Node = vals2[0]
                if len(y.kids) > 0:
                    if gen_expr_has_yield(y.kids[0]) == 1:
                        return 0
                    if gen_node_has_await(y.kids[0]):
                        return 0
                return 1
            return gen_expr_ok(vals2[0])
        if h.startswith("AugAssign("):
            # 增量赋值：单名目标 + 简单右值（循环累加形态）。
            ntgt2: int = 0
            j2: int = 0
            while j2 < len(st.groups):
                if st.groups[j2].label == "target:":
                    ntgt2 += 1
                    if not is_name_expr(st.groups[j2].kids[0]):
                        return 0
                j2 += 1
            if ntgt2 != 1:
                return 0
            vals3: list[Node] = maybe_grp(st, "value:")
            if len(vals3) != 1:
                return 0
            return gen_expr_ok(vals3[0])
        return 0
    if k == "BIN":
        h2: str = st.head
        if h2 == "ExprStmt":
            v: Node = st.kids[0]
            if v.kind == "BIN" and v.head == "Yield":
                # yield 表达式语句：挂起值允许任意可降级表达式，但不允许再嵌套 yield。
                if len(v.kids) > 0:
                    if gen_expr_has_yield(v.kids[0]) == 1:
                        return 0
                    if gen_node_has_await(v.kids[0]):
                        return 0
                return 1
            if v.kind == "BIN" and v.head == "YieldFrom":
                # yield from 最小子集（序列形态；生成器委托下一波）：
                # 委托源只允许简单表达式（不含 yield/await）。
                if len(v.kids) < 1:
                    return 0
                return gen_yfrom_src_ok(v.kids[0])
            return gen_expr_ok(v)
        if h2 in ("Raise", "Assert"):
            # T-COV B08：生成器体内的 raise/assert（非挂起；gen_stmt_inner
            # 与普通函数同一份降级）。
            return 1
        if h2 == "Delete":
            return 1
        if h2 == "Return":
            # T-COV：生成器 return 值（gen.done 带操作数）——stage0 的
            # Return 值与裸 return 同一条 gen_finish 收尾，值类型由 gen_expr
            # 定型；yield from 的委托返回值另说（此处只放行普通表达式）。
            if len(st.kids) == 0:
                return 1
            return gen_expr_ok(st.kids[0])
        return 0
    if k == "IF":
        j2: int = 0
        while j2 < len(st.groups):
            g: Group = st.groups[j2]
            if g.label == "branch(test):":
                if gen_expr_ok(g.kids[0]) == 0:
                    return 0
            else:
                if not gen_block_ok(g.kids):
                    return 0
            j2 += 1
        return 1
    if k == "WHILE":
        conds: list[Node] = maybe_grp(st, "cond:")
        if len(conds) != 1 or gen_expr_ok(conds[0]) == 0:
            return 0
        if not gen_block_ok(grp(st, "body:")):
            return 0
        og: list[Node] = maybe_grp(st, "orelse:")
        if len(og) > 0 and not gen_block_ok(og):
            return 0
        return 1
    if k == "TRY":
        # T-COV B08：生成器体内的 try/except——跨挂起的 handler 已由挂起点
        # 快照/suspend/rearm/close 建模（stage0 gen_suspend）。
        # finally 体在挂起点按 cleanup 快照记录，close 路径逐层重放
        # （stage0 gen_suspend.cpp close_targets），因此不再 fail-closed。
        i3: int = 0
        while i3 < len(st.groups):
            if not gen_block_ok(st.groups[i3].kids):
                return 0
            i3 += 1
        return 1
    if k == "FOR":
        tgs: list[Node] = maybe_grp(st, "target:")
        its: list[Node] = maybe_grp(st, "iter:")
        if len(tgs) != 1 or len(its) != 1:
            return 0
        if not is_name_expr(tgs[0]):
            return 0
        if gen_for_src_ok(its[0]) == 0:
            return 0
        if not gen_block_ok(grp(st, "body:")):
            return 0
        og2: list[Node] = maybe_grp(st, "orelse:")
        if len(og2) > 0 and not gen_block_ok(og2):
            return 0
        return 1
    if k == "WITH":
        # with 体里可以有挂起点。管理器/目标/__exit__ 由 gen_with 在降级期
        # 定型（定不出就在那里 fail-closed）；close 路径按 cleanup 快照重放
        # __exit__（stage0 gen_suspend close 的 With 分支）。
        if st.head != "With":
            return 0
        i4: int = 0
        while i4 < len(st.kids):
            if gen_expr_ok(st.kids[i4]) == 0:
                return 0
            i4 += 1
        if not gen_block_ok(grp(st, "")):
            return 0
        return 1
    return 0






def gen_detect(m: IrMod, n: Node, top: int, rtx: str) -> list[str]:
    # precompute 期生成器判定：命中返回 [generator[Y], pending]，否则 []（退回普通
    # 函数路径，yield 处按既有文本 fail-closed）。必须无副作用：不抛异常。
    # pending=1 表示形参缺注解导致 Y 暂时推不出：先把函数槽位按生成器占位，
    # 等 infer_missing_annot 回填形参类型后由 gen_finalize_y 补算 Y。
    # 嵌套 def 里的 yield 同样按生成器建模（生成器表达式由 desugar 合成为
    # 嵌套 def）。嵌套形态的闭包环境由 compile_gen_pair 的 caps/env 槽承载，
    # 绑定侧与普通嵌套 def 同一条闭包路径（bind_nested_func）。
    if not gen_params_ok(n):
        return []
    body: list[Node] = grp(n, "body:")
    if cov_has_yield_block(body) == 0:
        return []
    y: str = gen_decl_elem_ty(rtx)
    pending: int = 0
    if y == "":
        # 注解不是 Generator[...]（或未注解）：按第一阶段的形参类型（缺注解 =
        # unknown）从 yield 值推导元素类型；推断回填后由 gen_finalize_y 按
        # 回填后的形参类型重算（stage0 typecheck 的两阶段口径）。
        y = gen_infer_elem_ty(m, n, body)
        if y == "":
            return []
        pending = 1
    if not gen_block_ok(body):
        return []
    return ["generator[" + y + "]", str(pending)]




def gen_yield_dispatch(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # gen_expr 的 BIN 分派入口：Yield 走挂起；YieldFrom 走委托降级。
    if n.head == "YieldFrom":
        return gen_yield_from(m, f, env, n)
    return gen_yield_expr(m, f, env, n)


def gen_yield_expr(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 gen.cpp lower_yield / emit_yield：值所有权交 out -> 摘异常上下文 ->
    # 清临时栈 -> gen.yield -> 续跑块入口 gen.sent（send 值为 unknown 机器字）。
    if f.is_coro != 1:
        unsup("expr bin Yield outside generator")
    if f.replaying_close:
        # close 重放 finally 体时又遇到 yield：CPython 报 RuntimeError 而不是
        # 真的挂起（stage0 gen.cpp reject_suspend_in_close）；Raise 是 noreturn。
        e_raise_runtime(m, f, "generator ignored GeneratorExit")
        e_end_unreachable(m, f)
        return e_const_none(m, f)
    v: int = -1
    vt: str = IR_NONE
    if len(n.kids) > 0:
        v = gen_expr(m, f, env, n.kids[0])
        vt = expr_type(m, env, n.kids[0])
    else:
        v = e_const_none(m, f)
        vt = IR_NONE
    return emit_yield_v(m, f, v, vt)






def gen_for_generator(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, iter_n: Node,
                      ity: str) -> None:
    # stage0 lower_for_seq 的 Generator 分支前半：求值迭代源 + 循环期持有一份引用
    # （新分配值已在临时栈上，借用值补 rc_inc + pa_rc_temp）→ lower_for_gen。
    m.cur_line = n.line
    seq: int = gen_expr(m, f, env, iter_n)
    # stage0 判据是 fresh_vregs.count(seq)（只查不删）；fresh 值的 take 留给
    # 后面 store_slot 的 move_fresh（否则临时栈净 push 数错、语句末多一次 cleanup）。
    if is_heap(ity) == 1 and not fresh_has(f, seq):
        rc_inc(m, f, seq)
        e_call_rt_void(m, f, "pa_rc_temp", [seq])
        f.rc_pushes += 1
    gen_for_gen(m, f, env, n, tg, seq, ity)






def compile_gen_fn(m: IrMod, n: Node, fi: int) -> None:
    # 模块级生成器 def：label = <名字>_<fidx>，形参/返回来自顶层函数表。
    nm: str = m.fn_names[fi - 1]
    fidx: int = m.fn_expected[fi - 1]
    gty: str = m.fn_info[fi - 1].abi_return
    if gen_decl_elem_ty(gty) == "":
        gen_unsup("generator element type " + gty)
    compile_gen_pair(m, nm + "_" + str(fidx), fidx, gty, grp(n, "body:"),
                     arg_pos_params(n), m.fn_info[fi - 1].params, [], [], [], [])








def gen_funcdef_gen_hook(m: IrMod, f: IrFn, env: Env, n: Node, nm: str,
                         fi: int, fidx: int) -> None:
    # 模块级生成器 def：编译 resume+包装，函数值指向包装（stage0 同口径）。
    if f.idx != 0:
        # 嵌套生成器（含生成器表达式合成的 __pyadamas$gen_N）。闭包捕获
        # 与普通嵌套 def 同一口径：caps/captys 由外层 compute_child_caps 给出，
        # 生成器帧里存一份 env 引用（wrapper gen.set env 槽，resume 从该槽读）。
        if f.is_method == 1:
            gen_unsup("nested generator function in method")
        child: ChildCaps = next_child_caps(f)
        caps: list[str] = child.names
        captys: list[str] = child.tys
        capann: list[int] = child.ann
        if len(caps) > 0 and f.env_slot >= 0:
            gen_unsup("nested generator inside closure function")
        refs: list[str] = []
        cap_stmt_names_list(grp(n, "body:"), refs)
        if idx_in_list(nm, refs) >= 0:
            gen_unsup("nested generator self-reference")
        gty2: str = m.fn_info[fi - 1].abi_return
        if gen_decl_elem_ty(gty2) == "":
            gen_unsup("generator element type " + gty2)
        compile_gen_pair(m, nm + "_" + str(fidx), fidx, gty2, grp(n, "body:"),
                         arg_pos_params(n), m.fn_info[fi - 1].params, caps, captys, capann, checked_captures(f, caps))
        suspend_defaults(m, f, env, fi, nm, fidx + 1, caps)
        if cm_func_has(fi) == 1:
            s_cm: int = fn_slot_find(f, nm)
            if s_cm < 0:
                gen_unsup("contextmanager nested bind missing")
            cm_apply(m, f, env, n, nm, -1, s_cm)
        return
    compile_gen_fn(m, n, fi)
    gfty: str = fn_fty(m, fi)
    gfv: int = e_func_addr(m, f, fidx + 1, gfty)
    gi: int = gfind(m, nm)
    if gi < 0:
        unsup("function global not found: " + nm)
    store_global(m, f, gi, gfv)
    if cm_func_has(fi) == 1:
        cm_apply(m, f, env, n, nm, gi, -1)


# ── T-COV covasync3：跨挂起 vreg 溢出（stage0 cpp-final:src/lower/gen_spill.cpp 移植）──
# resume 每次被调用都重建 C 栈帧：await/yield 之后栈上的 vreg 值就没了。续跑块的
# live-in 就是「挂起期间必须继续活着」的值——挂起前 retain 一份写进堆帧槽，恢复后
# 装回 vreg 并交给临时栈。槽在帧体降级之后分配（stage0 同序：形参槽/命名局部槽/
# mark/exc 固定槽/体内临时槽之后），因此槽号与 stage0 逐字节一致。
# 失效分析口径同 C++：块内 use/def + 挂起块的后继记为续跑块 + 支配集过滤（只溢出
# 「定义块支配挂起点」的 vreg；降低期 vreg 不是 SSA，后置块可能复用编号）。
def spill_vregs_of(text: str) -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < len(text):
        if text[i] == "%":
            j: int = i + 1
            num: int = 0
            got: bool = False
            while j < len(text) and text[j] >= "0" and text[j] <= "9":
                num = num * 10 + ord(text[j]) - 48
                got = True
                j += 1
            if got:
                out.append(num)
                i = j
                continue
        i += 1
    return out


def spill_reads(r: Rec) -> list[int]:
    # 指令读的 vreg：有 dst 时只看 `=` 右侧（左侧是定义）；无 dst 的全算读。
    text: str = r.text
    if r.dst >= 0:
        p: int = text.find("=")
        if p >= 0:
            text = text[p + 1:]
    return spill_vregs_of(text)


def spill_bbs(text: str) -> list[int]:
    # 文本里的全部 `bbN` 块引用（jump/branch 目标）。
    out: list[int] = []
    i: int = 0
    while i + 1 < len(text):
        if text[i] == "b" and text[i + 1] == "b":
            j: int = i + 2
            num: int = 0
            got: bool = False
            while j < len(text) and text[j] >= "0" and text[j] <= "9":
                num = num * 10 + ord(text[j]) - 48
                got = True
                j += 1
            if got:
                out.append(num)
            i = j
            continue
        i += 1
    return out


def spill_state_of(text: str) -> int:
    # `gen.await %v, state=K` / `gen.yield %v, state=K` 的状态号。
    p: int = text.find("state=")
    if p < 0:
        return -1
    i: int = p + 6
    num: int = 0
    got: bool = False
    while i < len(text) and text[i] >= "0" and text[i] <= "9":
        num = num * 10 + ord(text[i]) - 48
        got = True
        i += 1
    if not got:
        return -1
    return num


def spill_rec(op: str, text: str, dst: int, typ: str) -> Rec:
    r: Rec = Rec()
    r.op = op
    r.text = text
    r.dst = dst
    r.typ = typ
    r.line = 0
    return r


def spill_slot_index(vs: list[int], sls: list[int], v: int) -> int:
    for i, item in enumerate(vs):
        if item == v:
            return sls[i]
    return -1


def spill_uses(f: IrFn, uses: list[list[int]], defs: list[list[int]]) -> None:
    # 同一块内先读后写的值才是入口使用。
    for block in f.blocks:
        used: list[int] = [0] * f.nv
        defined: list[int] = [0] * f.nv
        for inst in block.insts:
            for value in spill_reads(inst):
                if value < f.nv and not defined[value]:
                    used[value] = 1
            if inst.dst >= 0 and inst.dst < f.nv:
                defined[inst.dst] = 1
        uses.append(used)
        defs.append(defined)


def spill_successors(f: IrFn) -> list[list[int]]:
    successors: list[list[int]] = []
    for index, block in enumerate(f.blocks):
        edges: list[int] = []
        successors.append(edges)
        if not block.insts:
            if index + 1 < len(f.blocks):
                edges.append(index + 1)
            continue
        last: Rec = block.insts[-1]
        if last.op in ("jump", "branch"):
            targets: list[int] = spill_bbs(last.text)
            if targets:
                edges.append(targets[0])
            if last.op == "branch" and len(targets) > 1:
                edges.append(targets[1])
        elif last.op in ("gen.yield", "gen.await"):
            state: int = spill_state_of(last.text)
            for pos, candidate in enumerate(f.gen_states):
                if candidate == state:
                    edges.append(f.gen_cont[pos])
        elif last.op not in ("return", "gen.rethrow", "gen.done") and index + 1 < len(f.blocks):
            edges.append(index + 1)
    return successors


def spill_dominators(successors: list[list[int]]) -> list[list[int]]:
    count: int = len(successors)
    predecessors: list[list[int]] = []
    dom: list[list[int]] = []
    for index in range(count):
        incoming: list[int] = []
        predecessors.append(incoming)
        row: list[int] = [1] * count
        if index == 0:
            row = [0] * count
            row[0] = 1
        dom.append(row)
    for source, targets in enumerate(successors):
        for target in targets:
            if target >= 0 and target < count:
                predecessors[target].append(source)

    changed: bool = True
    while changed:
        changed = False
        for block in range(1, count):
            common: list[int] = [1] * count
            for parent in predecessors[block]:
                for candidate in range(count):
                    if not dom[parent][candidate]:
                        common[candidate] = 0
            common[block] = 1
            if common != dom[block]:
                dom[block] = common
                changed = True
    return dom


def spill_liveness(f: IrFn, successors: list[list[int]]) -> list[list[int]]:
    uses: list[list[int]] = []
    defs: list[list[int]] = []
    spill_uses(f, uses, defs)
    live_in: list[list[int]] = []
    for block in f.blocks:
        live_in.append([0] * f.nv)
    # IN = USE ∪ (各后继 IN 的并集 − DEF)。只需跟踪入口集合是否变化。
    changed: bool = True
    while changed:
        changed = False
        for index in range(len(f.blocks) - 1, -1, -1):
            incoming: list[int] = uses[index].copy()
            for target in successors[index]:
                for value in range(f.nv):
                    if live_in[target][value] and not defs[index][value]:
                        incoming[value] = 1
            if incoming != live_in[index]:
                live_in[index] = incoming
                changed = True
    return live_in


def spill_has_definition(f: IrFn, dominators: list[int], value: int) -> bool:
    for index, dominates in enumerate(dominators):
        if dominates:
            for inst in f.blocks[index].insts:
                if inst.dst == value:
                    return True
    return False


def spill_rewrite(f: IrFn, b: int, c: int, insts: list[Rec], live: list[int],
                  spill_vs: list[int], spill_sl: list[int]) -> None:
    # 恢复代码必须先分配帧槽；保存代码插在 cleanup 之前。
    post: list[Rec] = []
    for v2 in live:
        ty: str = f.vtypes[v2]
        # stage0 new_slot(vreg_ty)/retain_for_store：无类型 vreg 按
        # unknown 域处理（!vt 走 rc_inc_unknown / 注册表探测）。不归一
        # 的话空类型会落进「帧槽类型面」校验（123 等生成器拒绝）。
        if ty == "":
            ty = "unknown"
        slot: int = spill_slot_index(spill_vs, spill_sl, v2)
        if slot < 0:
            slot = fn_slot_new(f, ty)
            spill_vs.append(v2)
            spill_sl.append(slot)
        ld: Rec = spill_rec("load.slot", vs(v2) + " = load.slot s" + str(slot), v2, ty)
        post.append(ld)
        if is_heap(ty) == 1:
            post.append(spill_rec("call.rt",
                                  "_ = call.rt pa_rc_temp(" + vs(v2) + ")", -1, ""))
            z: int = f.nv
            f.nv += 1
            f.vtypes.append(IR_INT)
            post.append(spill_rec("const.int", vs(z) + " = const.int 0", z, IR_INT))
            post.append(spill_rec("store.slot", "store.slot s" + str(slot) +
                                  ", " + vs(z), -1, ""))
        elif ty == "unknown":
            post.append(spill_rec("call.rt", "_ = call.rt pa_rc_temp_unknown(" +
                                  vs(v2) + ")", -1, ""))
    if post:
        old: list[Rec] = f.blocks[c].insts
        merged: list[Rec] = []
        k5: int = 0
        while k5 < len(post):
            merged.append(post[k5])
            k5 += 1
        k5 = 0
        while k5 < len(old):
            merged.append(old[k5])
            k5 += 1
        f.blocks[c].insts = merged
    cleanup_pos: int = -1
    i2: int = len(insts) - 2
    while i2 >= 0:
        r2: Rec = insts[i2]
        if r2.op == "call.rt" and r2.text.find("pa_rc_cleanup") >= 0:
            cleanup_pos = i2
            break
        i2 -= 1
    at: int = cleanup_pos
    if at < 0:
        at = len(insts) - 1
    pre: list[Rec] = []
    for v3 in live:
        ty2: str = f.vtypes[v3]
        if ty2 == "":
            ty2 = "unknown"
        slot2: int = spill_slot_index(spill_vs, spill_sl, v3)
        if is_heap(ty2) == 1:
            pre.append(spill_rec("call.rt", "_ = call.rt pa_rc_inc(" + vs(v3) + ")",
                                 -1, ""))
        elif ty2 == "unknown":
            pre.append(spill_rec("call.rt", "_ = call.rt pa_rc_inc_unknown(" +
                                 vs(v3) + ")", -1, ""))
        pre.append(spill_rec("store.slot", "store.slot s" + str(slot2) + ", " +
                             vs(v3), -1, ""))
    merged2: list[Rec] = []
    k6: int = 0
    while k6 < at:
        merged2.append(insts[k6])
        k6 += 1
    k6 = 0
    while k6 < len(pre):
        merged2.append(pre[k6])
        k6 += 1
    while at < len(insts):
        merged2.append(insts[at])
        at += 1
    f.blocks[b].insts = merged2


def spill_across_suspends(m: IrMod, f: IrFn) -> None:
    if not f.blocks or not f.nv or not f.gen_states:
        return
    successors: list[list[int]] = spill_successors(f)
    dom: list[list[int]] = spill_dominators(successors)
    live_in: list[list[int]] = spill_liveness(f, successors)
    spill_vs: list[int] = []
    spill_sl: list[int] = []
    for b, block in enumerate(f.blocks):
        insts: list[Rec] = block.insts
        if not insts or insts[-1].op not in ("gen.yield", "gen.await"):
            continue
        if not successors[b]:
            continue
        c: int = successors[b][-1]
        if c < 0 or c >= len(f.blocks):
            continue
        # 重写会生成新的临时寄存器；只遍历分析时的原始编号。
        live: list[int] = []
        for value, needed in enumerate(live_in[c]):
            if needed and spill_has_definition(f, dom[b], value):
                live.append(value)
        if live:
            spill_rewrite(f, b, c, insts, live, spill_vs, spill_sl)
