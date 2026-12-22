# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_stmt2.py ——语句降级尾部（raise/generate/store_exc_slot，从 lower_stmt.py 按行序切出第二段）。
# 顺序契约：lower_stmt.py → lower_stmt2.py → lower_mod.py → lower_mod2.py（显式文件列表按序 cat，禁止 glob）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def nested_def_fty(m: IrMod, st: Node) -> str:
    # T-COV covinf：嵌套 def 的 func(...) 类型取 precompute 推断表
    # （缺注解形参/返回已回填），不重解码注解。(名字, 行) 定位（推断期的
    # infer_stmts 早于嵌套 def 的编译，不能按 m.funcs 长度定位）。
    nm: str = head_args(st.head)
    i: int = 0
    while i < len(m.fn_names):
        if m.fn_names[i] == nm and m.fn_info[i].line == st.line:
            return fn_fty(m, i + 1)
        i += 1
    unsup("nested function not precomputed: " + nm)
    return ""


def ir_int_at(s: str, i: int) -> int:
    v: int = 0
    while i < len(s):
        c: str = s[i]
        if c < "0" or c > "9":
            break
        v = v * 10 + (ord(c) - 48)
        i += 1
    return v


def ir_blk_term(b: BBlk) -> int:
    if len(b.insts) == 0:
        return 0
    last: Rec = b.insts[len(b.insts) - 1]
    if last.op == "jump" or last.op == "branch" or last.op == "return":
        return 1
    if last.op == "call.rt" and is_noreturn_rt(last):
        return 1
    return 0


def ir_remap_bb(r: Rec, to_new: list[int]) -> None:
    rec_sync(r)
    first: int = r.operands.target
    if first < 0 or first >= len(to_new):
        unsup("invalid block target")
    r.operands.target = to_new[first]
    if r.op == "branch":
        second: int = r.operands.target2
        if second < 0 or second >= len(to_new) or len(r.uses) != 1:
            unsup("invalid branch operands")
        r.operands.target2 = to_new[second]
    rec_seal(r)


def ir_relocate_early_fin(f: IrFn) -> None:
    # stage0 删除 relocate_early_fin_blocks（零开销 finally 改由外层
    # lower_finally 承担，不再把 finalbody 内联进早退块）。自举侧保留同名空
    # 实现，只为维持拆分段顶层名字序列（tools/selfhost_split_check.py 口径）。
    return


def raise_cause_v(m: IrMod, f: IrFn, env: Env, c: Node) -> int:
    # stage0 lower_cause：先求 cause 表达式（副作用/求值序），显式 None 用哨兵
    # const.int 1（0 = 省略 from，保留旧 cause）。
    cty: str = expr_type(m, env, c)
    v: int = gen_expr(m, f, env, c)
    if cty == IR_NONE:
        return e_const_int(m, f, 1)
    if cty.startswith("type[") and flat_exception_type(m.imports, cty[5:len(cty) - 1]):
        obj: int = e_call_rt(m, f, "pa_exc_class_value_new", IR_EXC, [v, e_const_int(m, f, 0)])
        rc_temp_push(m, f, obj)
        return obj
    if cty == IR_EXC_OPT or cty == "unknown" or cty == "":
        return e_call_rt(m, f, "pa_exc_explicit_cause", IR_INT, [v])
    if not is_exc_value_ty(m.imports, cty):
        unsup("raise from requires an exception or None")
    return v



def gen_raise(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # stage0 Lowerer::lower_raise：先异常对象、后 cause；富异常实例 / 扁平异常值 /
    # 按注册名抛出三条路径（形状判据见 lower_raise.gen_raise_ctor/_exc_mod）。
    kids: list[Node] = n.kids
    if not kids:
        # 裸 raise：直接 pa_[eh_]reraise（当前异常由运行时维护）。
        nm: str = "pa_reraise"
        if f.zc_depth > 0:
            nm = "pa_eh_reraise"
        e_call_rt_void(m, f, nm, [])
        return
    exc: Node = kids[0]
    has_cause: int = 0
    cause: Node = Node()
    if len(kids) > 1:
        has_cause = 1
        cause = kids[1]
    # stage0 的 expr(*r.exc) 会把 cur_line 设成异常表达式节点行。
    m.cur_line = exc.line
    m.expr_line = exc.line
    ty: str = expr_type(m, env, exc)
    # 富异常（自定义异常类有字段/方法）：构造真实例后抛实例。
    cix: int = cls_find(m.imports, ty)
    module_ci: int = pymodcls_by_ty(m.imports, ty)
    if ((cix >= 0 and m.imports.registry.items[cix].is_exc == 1 and m.imports.registry.items[cix].rich == 1) or
            (module_ci >= 0 and m.imports.layouts[module_ci].is_exc == 1 and m.imports.layouts[module_ci].rich == 1)):
        inst: int = gen_expr(m, f, env, exc)
        if has_cause == 1:
            raise_cause_v(m, f, env, cause)
        key: str = exc_local_key(m, ty)
        if cix < 0:
            key = m.imports.layouts[module_ci].key
        nv0: int = e_const_str(m, f, intern_str(m, key))
        e_call_rt_void(m, f, "pa_raise_instance", [inst, nv0])
        return
    # 扁平异常值：xt 是 Exception，或 xt 是平异常类且名字形态不是异常类名
    # （实例变量）；裸类名/直接构造仍按注册名抛出。
    if ty.startswith("type[") and exc.kind == "LEAF":
        bare_name: str = ty[5:len(ty) - 1]
        bare_ci: int = cls_find(m.imports, bare_name)
        if is_exc_name(bare_name) or (bare_ci >= 0 and m.imports.registry.items[bare_ci].is_exc == 1 and m.imports.registry.items[bare_ci].rich == 0):
            cls_obj: int = gen_expr(m, f, env, exc)
            empty_msg: int = e_const_int(m, f, 0)
            obj0: int = e_call_rt(m, f, "pa_exc_class_value_new", bare_name, [cls_obj, empty_msg])
            rc_temp_push(m, f, obj0)
            cause0: int = e_const_int(m, f, 0)
            if has_cause == 1:
                cause0 = raise_cause_v(m, f, env, cause)
            e_call_rt_void(m, f, raise_rt_name(f), [obj0, cause0])
            return
    flat_val: bool = False
    if ty == IR_EXC or is_exc_name(ty):
        flat_val = True
    else:
        ciy: int = cls_find(m.imports, ty)
        if ciy >= 0 and m.imports.registry.items[ciy].is_exc == 1 and m.imports.registry.items[ciy].rich == 0:
            ctor: Node = exc
            if exc.kind == "CALL":
                fkc: list[Node] = maybe_grp(exc, "func:")
                if len(fkc) == 1:
                    ctor = fkc[0]
            cname_v: list[str] = [""]
            named: int = 0
            if is_name_expr(ctor):
                named = exc_type_name_self(m, f, head_args(ctor.head), cname_v)
            elif is_attribute_expr(ctor):
                if pymodcls_exc_of_node(m, ctor) != "":
                    named = 1
            if named == 0:
                flat_val = True
    if flat_val:
        gen_raise_ctor(m, f, env, exc, has_cause, cause)
        return
    gen_raise_exc_mod(m, f, env, exc, has_cause, cause)


def store_exc_slot(m: IrMod, f: IrFn, s: int, v: int, ty: str) -> None:
    # stage0 store_slot（堆槽）：retain 一份 → 读旧值 → 写 → dec 旧值。
    retain_elem(m, f, v)
    old: int = e_load_slot(m, f, s, ty)
    e_store_slot(m, f, s, v)
    rc_dec(m, f, old)
# ── T-COV covinf：缺注解推断（stage0 typecheck 的窄子集）──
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

def inf_ann_safe(imports_ctx: PyImportContext, n: Node) -> str:
    # 缺注解 → ""；已注解沿用 ann_ty（未建模形态照旧抛 fail-closed）。
    if n.kind == "":
        return ""
    return ann_ty(imports_ctx, n)
