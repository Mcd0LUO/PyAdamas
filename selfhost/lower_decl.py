# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_decl.py —— R50 新增段：lower_ir.py 尾段按原行序切出（顶层函数表/类声明辅助），
# 单文件 <=1200 行硬限；逻辑不变，纯文本切片。
# 顺序契约：lower_ir.py → lower_decl.py → lower_import.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── 顶层函数表 ──────────────────────────────────────────────────────
def fn_find(m: IrMod, name: str) -> int:
    i: int = 0
    while i < len(m.fn_names):
        if m.fn_names[i] == name:
            return i + 1
        i += 1
    return -1


def precompute_funcs(m: IrMod, body: list[Node]) -> None:
    fn_count: int = 1  # f0 = __pa_main
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "CLASSDEF":
            ci: int = cls_find(head_args(st.head))
            if ci < 0:
                unsup("class not prescanned: " + head_args(st.head))
            # R55 cover2：平自定义异常类不生成方法/ctor 包装（stage0 早退分支），
            # 函数下标不占位；普通类 = 自有方法 + ctor 包装（继承方法不重编）。
            if CLASSES[ci].is_exc == 0:
                fn_count += len(CLASSES[ci].methods) + 1
        elif st.kind == "FUNCDEF":
            nm: str = head_args(st.head)
            names: list[str] = arg_pos_params(st)
            ptypes: list[str] = arg_pos_types(st)
            if len(names) != len(ptypes):
                unsup("parameter annotation count mismatch: " + nm)
            _check_func_body(st)
            m.fn_names.append(nm)
            m.fn_params.append(ptypes)
            m.fn_rets.append(ret_ty(st))
            m.fn_expected.append(fn_count)
            fn_count += 1
        i += 1


def _check_func_body(n: Node) -> None:
    # 只接受「形参全 int/bool、返回 int/None、无装饰器、非 async、无默认值」的函数。
    if len(n.defaults) > 0 or len(n.kw_defaults) > 0:
        unsup("default parameter value")
    if n.head.find(" async") >= 0:
        unsup("async function")
    if len(n.dec_exprs) > 0:
        unsup("decorator")
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            t: str = ann_ty(a.ann)
            if sup_ty(t) == 0:
                unsup("non-int parameter type " + t)
        i += 1
    r: str = ret_ty(n)
    if sup_ty(r) == 0:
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
    t: str = ann_ty(n)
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
