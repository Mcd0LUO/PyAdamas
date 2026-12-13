# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_call_b.py —— R73 新增段：lower_call 头部（repr(tuple)/str(tuple) 助手 + 构造降级）。
# 顺序契约：lower_op_method.py → lower_call_b.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
            refine_stmts(m, env, st.elsebody)
        elif k == "WITH":
            j = 0
            while j < len(st.kids):
                refine_expr(m, env, st.kids[j])
                j += 1
            j = 0
            while j < len(st.groups):
                refine_stmts(m, env, st.groups[j].kids)
                j += 1
        elif k == "FUNCDEF" or k == "CLASSDEF":
            pass
        else:
            j = 0
            while j < len(st.groups):
                refine_expr(m, env, st.groups[j].kids[0])
                j += 1
            # ExprStmt / Return / Raise 这类语句的表达式在 kids 里（parser
            # 的 BIN 语句节点），也要走一遍细化证据扫描。
            j = 0
            while j < len(st.kids):
                refine_expr(m, env, st.kids[j])
                j += 1
        i += 1


def refine_empty_globals(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # 按模块级语句顺序收集 list[unknown] 全局的细化证据（stage0 typecheck 的
    # 洞回填口径：append/insert/extend 的元素类型、已知 list[T] 形参的实参、
    # 下标写/重绑定的值类型）。无证据时保持 list[unknown]（542_bisect_accept
    # 里 `b = []` 只被未知签名函数消费，stage0 就停在 list[unknown]）。
    refine_stmts(m, env, stmts)
def tuple_repr_scalar_kind(et: str) -> int:
    # stage0 lower/builtin_text.cpp tuple_text 的 scalar_kind：
    # int→0 / float→1 / str→2 / bool→3 / None→4，其它 -1。
    if et == IR_INT:
        return 0
    if et == IR_FLOAT:
        return 1
    if et == IR_STR:
        return 2
    if et == IR_BOOL:
        return 3
    if et == IR_NONE:
        return 4
    return -1


def tuple_repr_piece(m: IrMod, f: IrFn, ev: int, et: str) -> int:
    # 固定长度元组元素的 repr 片段（stage0 tuple_repr_any 的分支）。
    if et == IR_STR:
        p: int = e_call_rt(m, f, "pa_repr_str", IR_STR, [ev])
        rc_temp_push(m, f, p)
        return p
    sk: int = tuple_repr_scalar_kind(et)
    if sk >= 0:
        p2: int = explicit_convert(m, f, ev, et, IR_STR)
        rc_temp_push(m, f, p2)
        return p2
    if ty_is_tuple_ty(et) == 1:
        return tuple_repr_v(m, f, ev, et)
    if ty_is_range_ty(et) == 1:
        p3: int = e_call_rt(m, f, "pa_range_repr", IR_STR, [ev])
        rc_temp_push(m, f, p3)
        return p3
    if et == "complex":
        p4: int = e_call_rt(m, f, "pa_complex_str", IR_STR, [ev])
        rc_temp_push(m, f, p4)
        return p4
    if et == "big":
        p5: int = e_call_rt(m, f, "pa_big_str", IR_STR, [ev])
        rc_temp_push(m, f, p5)
        return p5
    if print_cls_ok(et) == 1:
        return print_cls_str_v(m, f, ev, et, 1)
    unsup("repr of tuple element type " + et)
    return 0


def tuple_repr_v(m: IrMod, f: IrFn, v: int, ty: str) -> int:
    # stage0 lower/builtin_text.cpp tuple_text 的 -O0 降级（repr(tuple)/str(tuple)）：
    # 同构标量元组走 pa_repr_tuple(v, kind) 快路径；其余定长元组逐元素取下标、
    # 按各自静态类型转 repr 片段再 pa_str_concat（借用：concat 结果进临时栈）。
    ets: list[str] = tuple_elem_tys(ty)
    variadic: int = 0
    if len(ets) > 0 and ets[len(ets) - 1] == "...":
        variadic = 1
        ets = ets[0:len(ets) - 1]
    same: int = 1
    k: int = 1
    while k < len(ets):
        if ets[k] != ets[0]:
            same = 0
        k += 1
    if same == 1 and len(ets) > 0 and tuple_repr_scalar_kind(ets[0]) >= 0:
        s: int = e_call_rt(m, f, "pa_repr_tuple", IR_STR,
                          [v, e_const_int(m, f, tuple_repr_scalar_kind(ets[0]))])
        rc_temp_push(m, f, s)
        return s
    if variadic == 1:
        unsup("repr of variadic tuple " + ty)
    acc: int = e_const_str(m, f, intern_str(m, "("))
    i: int = 0
    while i < len(ets):
        if i > 0:
            c0: int = e_call_rt(m, f, "pa_str_concat", IR_STR,
                                [acc, e_const_str(m, f, intern_str(m, ", "))])
            rc_temp_push_borrowed(m, f, c0)
            acc = c0
        ev: int = e_index_get(m, f, v, e_const_int(m, f, i), ets[i])
        pc: int = tuple_repr_piece(m, f, ev, ets[i])
        c1: int = e_call_rt(m, f, "pa_str_concat", IR_STR, [acc, pc])
        rc_temp_push_borrowed(m, f, c1)
        acc = c1
        i += 1
    if len(ets) == 1:
        c2: int = e_call_rt(m, f, "pa_str_concat", IR_STR,
                            [acc, e_const_str(m, f, intern_str(m, ","))])
        rc_temp_push_borrowed(m, f, c2)
        acc = c2
    c3: int = e_call_rt(m, f, "pa_str_concat", IR_STR,
                        [acc, e_const_str(m, f, intern_str(m, ")"))])
    rc_temp_push_borrowed(m, f, c3)
    return c3


def gen_construct(m: IrMod, f: IrFn, env: Env, ci: Cls, n: Node) -> int:
    # R58 T-COV strict：没有 __init__ 的类带实参实例化 —— stage0 typecheck
    # 报 "'C' takes no arguments (no __init__)"；canonical 路径以前静默丢参。
    # CPython 是 TypeError，静默丢参会算出错值（tests/strict/s04_no_init_args.py）。
    if ci.init_slot < 0 and len(maybe_grp(n, "args:")) > 0:
        raise ValueError("'" + ci.name + "' takes no arguments (no __init__)")
    obj: int = e_obj_new(m, f, ci)  # stage0：先 obj.new，再求实参
    # R60 cov-class：字段默认值 + 隐式字段遮蔽类属性（stage0 lower_construct
    # 在 obj.new 之后、__init__ 之前求值；默认值顺序 = 基类链 root→derived）。
    gen_field_defaults(m, f, ci, obj, env)
    gen_shadow_fields(m, f, ci, obj)
    if ci.init_slot >= 0:
        mi: int = cls_lk_find(ci, "__init__")
        if meth_simple(ci.init_meta) == 0:
            meth_ctor_abi(m, f, env, n, ci, mi, obj)
            return obj
        if call_has_keywords(n) == 1:
            unsup("constructor keyword argument")
        args: list[Node] = maybe_grp(n, "args:")
        if len(args) != len(ci.init_ptys):
            unsup("constructor argument count mismatch: " + ci.name)
        argv: list[int] = [obj]
        i: int = 0
        while i < len(args):
            # R39：构造实参里的空 list 字面量按 __init__ 形参类型定型。
            expw4: str = m.expect
            m.expect = ci.init_ptys[i]
            aty: str = ""
            av4: int = -1
            if ci.init_ptys[i] == "big":
                aty = "big"
                av4 = gen_big_value(m, f, env, args[i])
            else:
                aty = expr_type(m, env, args[i])
                av4 = gen_expr(m, f, env, args[i])
            m.expect = expw4
            if aty != ci.init_ptys[i]:
                if not (aty == IR_BOOL and ci.init_ptys[i] == IR_INT):
                    unsup("constructor argument type mismatch: " + ci.name)
            argv.append(av4)
            i += 1
        if ci.init_fidx >= 0:
            e_call_direct(m, f, ci.init_fidx, ci.lk_rets[mi], argv)
        else:
            e_vcall(m, f, ci.init_slot, ci.lk_rets[mi], argv)
    return obj

