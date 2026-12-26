# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_expr2.py —— gen_expr 之后的容器与 dataclass 助手。
# 顺序契约：lower_expr.py → lower_expr_type.py → lower_expr_a.py → lower_expr_gen.py → lower_expr2.py → lower_sequence_ops.py
# ── R43-SPLIT-HEADER 结束 ──


def container_elem_ty_unk(imports_ctx: PyImportContext, ty: str) -> str:
    # T-COV cov-unk：list 下标/迭代专用的元素类型查询。元素是 typecheck
    # 的洞（list[unknown]：裸 list 注解或混合字面量）时返回 unknown —— stage0
    # 的下标读出静态类型就是 unknown（index.get 的 unknown 值面已建模），不是
    # 未建模形态；容器构造/写入面的未知元素仍走原 container_elem_ty 的
    # fail-closed（void 路径不能静默按机器字推断元素所有权）。
    et: str = container_elem_ty(imports_ctx, ty)
    if et == "":
        # 原生类元素（如 list[pathlib.Path]）的下标读出/写入走 container_elem_ty2 扩展。
        et = container_elem_ty2(imports_ctx, ty)
    if et == "" and imports_ctx.semantic.types.list_element(ty) == "unknown":
        return "unknown"
    # T-COV B15：unknown 接收者的下标读/写结果域是 unknown（stage0 同口径）。
    if et == "" and ty == "unknown":
        return "unknown"
    return et


def list_elem_ty2(m: IrMod, env: Env, n: Node) -> str:
    # list 字面量的元素类型：int/bool 归一为 int，出现 float 则整体 float
    # （stage0 的 usual arithmetic conversions）。 T-COV cov-unk：其余
    # 不同元素类型的 join 按 stage0 typecheck 退化成 unknown（混合字面量 =
    # list[unknown]；元素可能是标量/堆指针，所有权按元素静态类型分别算）。
    et: str = IR_INT
    if len(n.kids) > 0:
        if n.kids[0].kind == "BIN" and n.kids[0].head == "Starred":
            et = star_elem_ty(m, env, n.kids[0])
        else:
            et = expr_type(m, env, n.kids[0])
        if et == IR_NONE:
            # stage0 typecheck：[None] 的元素 join 退化成 unknown。
            et = "unknown"
        if (et != IR_INT and et != IR_STR and et != IR_BOOL and et != IR_FLOAT and
                et != "unknown" and et != "bytes" and et != "big" and not ty_is_range_ty(et)):
            # list[类] / list[dict[...]] 字面量（前端 [kid] / [d]）。
            # T-COV cov-unk：函数值（func(...) -> R）是堆元素，可入列表。
            if (not ty_is_cls(m.imports, et) and ty_is_list_ty(et) != 1 and not ty_is_dict_ty(et) and
                    not pymodcls_is_ty(m.imports, et) and ty_is_tuple_ty(et) != 1 and et[0:5] != "func(" and
                    et != "vthread" and et[0:5] != "chan[" and
                    # 生成器是 RC 堆对象（stage0 traits_of(Generator).heap），
                    # 可作列表元素（如 [g1(), g1()]）。
                    ty_is_generator_ty(et) == 0 and
                    # datetime / timedelta 是原生类堆对象（stage0
                    # ty_kind_traits.heap = true），可作列表元素。
                    not natcls_is_heap_ty(et)):
                unsup("list literal element type " + et)
    i: int = 0
    while i < len(n.kids):
        ti: str = ""
        if n.kids[i].kind == "BIN" and n.kids[i].head == "Starred":
            ti = star_elem_ty(m, env, n.kids[i])
        else:
            ti = expr_type(m, env, n.kids[i])
        if ti == IR_NONE:
            ti = "unknown"
        if ti != et:
            if et == "unknown" or ti == "unknown":
                et = "unknown"
            elif et == IR_FLOAT or ti == IR_FLOAT:
                if et == IR_BOOL or ti == IR_BOOL:
                    unsup("list literal bool/float mix")
                # P0：只有 int/float 数值组合归一为 float；float 与
                # str/容器等异构组合按 stage0 typecheck join 退化成 unknown
                # （此前一律 float，导致 [nan, 'x'] 推成 list[float]。
                if (et == IR_INT and ti == IR_FLOAT) or (et == IR_FLOAT and ti == IR_INT):
                    et = IR_FLOAT
                else:
                    et = "unknown"
            elif (et == "big" and ti in [IR_INT, IR_BOOL]) or (ti == "big" and et in [IR_INT, IR_BOOL]):
                for part in n.kids:
                    if part.head == "Starred":
                        unsup("mixed big sequence expansion")
                et = "big"
            elif (et == IR_INT and ti == IR_BOOL) or (et == IR_BOOL and ti == IR_INT):
                et = IR_INT
            else:
                et = "unknown"
        i += 1
    return et


# ── 0.904 B1 运行期健全性检查（stage0 lower/expr_assign_target emit_dyn_assign_check）──
def dyn_heap_elem(scope_ctx: PyImportContext, et: str) -> bool:
    # stage0 只对「堆元素列表」做运行期检查：class/str/bytes/list/dict/set/
    # tuple/Exception/file/generator/coroutine/func/type 对象（标量列表不拦）。
    if ty_is_cls(scope_ctx, et) or is_exc_name(et):
        return True
    if et == IR_STR or et == "bytes" or et == IR_FILE:
        return True
    if (ty_is_list_ty(et) == 1 or ty_is_dict_ty(et) or
            ty_is_set_ty(et) or ty_is_tuple_ty(et) == 1):
        return True
    if et[0:10] == "generator" or et[0:10] == "coroutine":
        return True
    if et.startswith("func(") or et.startswith("type[") or et == "type":
        return True
    return False


def dyn_assign_check(m: IrMod, f: IrFn, v: int, src_ty: str, want: str) -> None:
    # Any/unknown 值写入有标注目标时的运行期检查：list[类] 逐元素按类 id
    # isinstance（kind=2/cid），其他堆元素列表按 elem_kind==1（kind=4）。
    # 类实例本身不检查（cast/isinstance 动态写法不误伤，stage0 同口径）。
    if src_ty != "unknown" or not want.startswith("list[") or len(want) <= 6:
        return
    et: str = want[5:len(want) - 1]
    if dyn_target_needs_desc(m, et) and dyn_emit_nested_check(m, f, v, want):
        return
    if not dyn_heap_elem(m.imports, et):
        return
    if et == IR_STR or et == "bytes":
        code: int = tt_type_code(et)
        if code > 0:
            e_call_rt_void(m, f, "pa_dyn_check",
                           [v, e_const_int(m, f, 6), e_const_int(m, f, code)])
            return
    if ty_is_cls(m.imports, et):
        ci: int = cls_find(m.imports, et)
        if ci >= 0:
            e_call_rt_void(m, f, "pa_dyn_check",
                           [v, e_const_int(m, f, 2), e_const_int(m, f, m.imports.registry.items[ci].cid)])
            return
    e_call_rt_void(m, f, "pa_dyn_check", [v, e_const_int(m, f, 4), e_const_int(m, f, 0)])


# 按数据类的字段声明顺序合成方法，保留源码行号。
#   __repr__: return "<Qual>(" + "f=" + repr(self.f) + ", " + ... + ")"
#   __eq__  : if isinstance(other, <Qual>):
#                 __pa_dc_o: <Qual> = other
#                 return self.f == __pa_dc_o.f and ...
#             return False
# 合成节点行号统一 = 类定义行（stage0 同口径；IR 的 @行号契约）。
def dc_str_leaf(s: str, line: int) -> Node:
    n: Node = new_node("LEAF", "Constant(" + quote_str(s) + ")")
    n.line = line
    return n

def dc_name_leaf(nm: str, line: int) -> Node:
    n: Node = new_node("LEAF", "Name(" + nm + ")")
    n.line = line
    return n

def dc_self_attr(field: str, line: int) -> Node:
    n: Node = new_node("BIN", "Attribute(." + field + ")")
    n.line = line
    n.kids.append(dc_name_leaf("self", line))
    return n

def dc_bin_add(l: Node, r: Node, line: int) -> Node:
    n: Node = new_node("BIN", "BinOp(+)")
    n.line = line
    n.kids.append(l)
    n.kids.append(r)
    return n

def dc_call1(fname: str, arg: Node, line: int) -> Node:
    n: Node = new_node("CALL", "Call")
    n.line = line
    n.kids.append(dc_name_leaf(fname, line))
    add_group(n, "func:", n.kids)
    n.kids = []
    add_group(n, "args:", [arg])
    return n

def dc_fields_of(bs: list[Node]) -> list[str]:
    out: list[str] = []
    j: int = 0
    while j < len(bs):
        b: Node = bs[j]
        if b.kind == "LABELED" and b.head == "AnnAssign":
            tg: Node = grp(b, "target:")[0]
            if not is_name_expr(tg):
                unsup("dataclass field target")
            out.append(head_args(tg.head))
        j += 1
    return out

def dc_repr_node(m: IrMod, st: Node, bs: list[Node]) -> Node:
    line: int = st.line
    fn: Node = new_node("FUNCDEF", "FunctionDef(__repr__)")
    fn.line = line
    fn.dc_synth = 1
    fn.args_info.append(make_arg("self", "arg"))
    fn.pannot.append(Node())
    fn.params = format_params(fn.args_info)
    one_group(fn, "returns:", dc_name_leaf("str", line))
    fnames: list[str] = dc_fields_of(bs)
    acc: Node = dc_str_leaf(dc_display_name(m, st) + "(", line)
    j: int = 0
    while j < len(fnames):
        if j > 0:
            acc = dc_bin_add(acc, dc_str_leaf(", ", line), line)
        acc = dc_bin_add(acc, dc_str_leaf(fnames[j] + "=", line), line)
        acc = dc_bin_add(acc, dc_call1("repr", dc_self_attr(fnames[j], line), line), line)
        j += 1
    acc = dc_bin_add(acc, dc_str_leaf(")", line), line)
    ret: Node = new_node("BIN", "Return")
    ret.line = line
    ret.kids.append(acc)
    add_group(fn, "body:", [ret])
    return fn

def dc_eq_node(st: Node, bs: list[Node]) -> Node:
    line: int = st.line
    cname: str = head_args(st.head)
    fn: Node = new_node("FUNCDEF", "FunctionDef(__eq__)")
    fn.line = line
    fn.dc_synth = 1
    fn.args_info.append(make_arg("self", "arg"))
    fn.pannot.append(Node())
    # stage0：other 无注解（typecheck 后是 unknown 域，isinstance 走运行期探针）。
    fn.args_info.append(make_arg("other", "arg"))
    fn.pannot.append(Node())
    fn.params = format_params(fn.args_info)
    one_group(fn, "returns:", dc_name_leaf("bool", line))
    guard: Node = new_node("CALL", "Call")
    guard.line = line
    guard.kids.append(dc_name_leaf("isinstance", line))
    add_group(guard, "func:", guard.kids)
    guard.kids = []
    add_group(guard, "args:", [dc_name_leaf("other", line), dc_name_leaf(cname, line)])
    ifn: Node = new_node("IF", "If")
    ifn.line = line
    one_group(ifn, "branch(test):", guard)
    bd: list[Node] = []
    bind: Node = new_node("LABELED", "AnnAssign")
    bind.line = line
    one_group(bind, "target:", dc_name_leaf("__pa_dc_o", line))
    one_group(bind, "annotation:", dc_name_leaf(cname, line))
    one_group(bind, "value:", dc_name_leaf("other", line))
    bd.append(bind)
    ret: Node = new_node("BIN", "Return")
    ret.line = line
    fnames: list[str] = dc_fields_of(bs)
    if not fnames:
        ret.kids.append(dc_name_leaf("True", line))
    else:
        conj: Node = new_node("BIN", "BoolOp(and)")
        conj.line = line
        j: int = 0
        while j < len(fnames):
            cmp: Node = new_node("CMP", "Compare")
            cmp.line = line
            cmp.labels.append("==")
            cmp.kids.append(dc_self_attr(fnames[j], line))
            rhs: Node = new_node("BIN", "Attribute(." + fnames[j] + ")")
            rhs.line = line
            rhs.kids.append(dc_name_leaf("__pa_dc_o", line))
            cmp.kids.append(rhs)
            conj.kids.append(cmp)
            j += 1
        ret.kids.append(conj.kids[0] if len(conj.kids) == 1 else conj)
    bd.append(ret)
    add_group(ifn, "body:", bd)
    retf: Node = new_node("BIN", "Return")
    retf.line = line
    retf.kids.append(dc_name_leaf("False", line))
    add_group(ifn, "orelse:", [retf])
    add_group(fn, "body:", [ifn])
    return fn

def dc_expand_repr_eq(m: IrMod, st: Node, bs: list[Node]) -> None:
    has_repr: bool = False
    has_eq: bool = False
    j: int = 0
    while j < len(bs):
        b: Node = bs[j]
        if b.kind == "FUNCDEF":
            mn: str = head_args(b.head)
            if mn == "__repr__":
                has_repr = True
            elif mn == "__eq__":
                has_eq = True
        j += 1
    if not has_repr:
        bs.append(dc_repr_node(m, st, bs))
    if not has_eq:
        bs.append(dc_eq_node(st, bs))
