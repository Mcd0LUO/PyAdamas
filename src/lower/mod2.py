# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_mod2.py ——模块注解/全局推断/IR dump/入口（从原 lower_mod.py 按行序切出第二段）。
# 顺序契约：lower_stmt.py → lower_mod.py → lower_mod2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def find_module_ann(stmts: list[Node], name: str) -> Node:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "LABELED" and st.head == "AnnAssign":
            tg: Node = grp(st, "target:")[0]
            if tg.kind == "LEAF" and tg.head == "Name(" + name + ")":
                return grp(st, "annotation:")[0]
        i += 1
    return Node()

def ann_explicit_unknown_elem(imports_ctx: PyImportContext, n: Node) -> bool:
    # B02：显式 `list[object]` / `list[Any]` / `list[unknown]` 的 unknown
    # 元素是 typecheck 的**已定型**类型（不是待填洞）：空 list 字面量的
    # append 证据不能再把它细化成 list[str]（240/246 的 IR 逐字节口径）。
    if n.kind == "BIN" and n.head == "Subscript" and len(n.kids) == 2:
        if ann_ty(imports_ctx, n.kids[1]) == "unknown":
            return True
    return False

def is_empty_dict_lit(n: Node) -> int:
    if n.kind == "LABELED" and n.head == "Dict":
        if len(grp_all(n, "key:")) == 0:
            return 1
    return 0

def infer_module_globals(m: IrMod, stmts: list[Node], env: Env) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "BIN" and st.head == "Assert" and len(st.kids) > 0:
            # B02：模块级 assert 的流敏感窄化会影响全局表类型（
            # 全局提升取检查收尾时的符号类型：`v = d.get(k)` 后
            # `assert v is not None` → 全局 v 类型 int 而非 int | None）。
            infer_assert_narrow_glob(m, st.kids[0], env)
        if k == "LABELED":
            h: str = st.head
            if h == "AnnAssign":
                tg: Node = grp(st, "target:")[0]
                if is_name_expr(tg):
                    nm: str = head_args(tg.head)
                    ty: str = ann_ty(m.imports, grp(st, "annotation:")[0])
                    # b02ann：解码成功但下游未建模的类型（unknown/union/
                    # 导入类型等）在这里就 fail-closed，避免把未建模类型当成
                    # 已建模 IR 类型发射（静默错值比拒编更糟）。
                    if sup_ty(m.imports, ty) == 0:
                        unsup("annotation type " + ty)
                    gi: int = gfind(m, nm)
                    if gi >= 0 and m.globals_t[gi] == "":
                        m.globals_t[gi] = ty
                        env.set(nm, ty)
                        # T-COV B15：裸 list/dict 注解 + 空字面量 = 可填洞
                        vs0: list[Node] = maybe_grp(st, "value:")
                        if (len(vs0) == 1 and ty == "list[unknown]" and is_empty_list_lit(vs0[0]) and
                                not ann_explicit_unknown_elem(m.imports, grp(st, "annotation:")[0])):
                            m.empty_literals.add(nm)
            elif h == "Assign":
                vals: list[Node] = grp(st, "value:")
                vty: str = expr_type(m, env, vals[0])
                # P0：模块级 `b = []` 的类型是 list[unknown]（空
                # 字面量 = 待填的洞），后续使用点可能把它细化成具体元素类型（见
                # refine_empty_globals）。这里先按未细化口径记 unknown。
                holeg: bool = False
                if is_empty_list_lit(vals[0]):
                    vty = "list[unknown]"
                    holeg = True
                elif vals[0].kind == "LABELED" and vals[0].head == "Dict":
                    # 空 dict / 全 unknown 键的 dict 字面量才是洞（{**d} 从解包源定型）
                    if m.semantic.types.dict_key(vty) == "unknown":
                        holeg = True
                # covmod：模块级裸 `d = {}` 的键/值类型洞由 refine_empty_globals
                # 按后续 d[k]=v 写回证据回填（typecheck 同口径）；无证据保持
                # dict[unknown, unknown]（canonical dict_unknown_param 同口径）。
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg2: Node = st.groups[j].kids[0]
                        if tg2.kind == "SEQ" and tg2.head == "Tuple":
                            tt2: list[str] = m.semantic.types.tuple_elements(vty)
                            tk2: int = 0
                            while tk2 < len(tg2.kids) and tk2 < len(tt2):
                                ck2: Node = tg2.kids[tk2]
                                if is_name_expr(ck2):
                                    gk2: int = gfind(m, head_args(ck2.head))
                                    if gk2 >= 0:
                                        jk2: str = mod_assign_join(m, head_args(ck2.head), m.globals_t[gk2], tt2[tk2])
                                        if jk2 != m.globals_t[gk2]:
                                            m.globals_t[gk2] = jk2
                                            env.set(head_args(ck2.head), jk2)
                                tk2 += 1
                            j += 1
                            continue
                        if is_name_expr(tg2):
                            nm2: str = head_args(tg2.head)
                            gi2: int = gfind(m, nm2)
                            if gi2 >= 0 and m.globals_t[gi2] == "":
                                m.globals_t[gi2] = vty
                                env.set(nm2, vty)
                                if holeg:
                                    m.empty_literals.add(nm2)
                            elif gi2 >= 0:
                                jt2: str = mod_assign_join(m, nm2, m.globals_t[gi2], vty)
                                # Conflicting concrete assignments are evidence, not an inference hole.
                                if jt2 == "unknown" and vty != "unknown" and m.globals_t[gi2] != "unknown":
                                    if idx_in_list(nm2, m.mixed_globals) < 0:
                                        m.mixed_globals.append(nm2)
                                if idx_in_list(nm2, m.mixed_globals) >= 0:
                                    jt2 = "unknown"
                                m.globals_t[gi2] = jt2
                                env.set(nm2, jt2)
                    j += 1
            elif h.startswith("AugAssign("):
                # T-COV B18：模块级 AugAssign 的全局槽加宽（typecheck
                # 在全量 lowering 前把 x += 0.5 的 x 槽加宽成 float）。RHS 类型求值
                # 失败时跳过（此处求值比正文 lowering 更早，可能还没有局部类型）。
                try:
                    tgm: Node = grp(st, "target:")[0]
                    vnm: Node = grp(st, "value:")[0]
                    aug_widen_global(m, env, tgm, expr_type(m, env, vnm),
                                     h[10:len(h) - 1])
                except ValueError:
                    pass
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:" or st.groups[j].label == "orelse:":
                    infer_module_globals(m, st.groups[j].kids, env)
                j += 1
        elif k == "WHILE":
            infer_module_globals(m, grp(st, "body:"), env)
        elif k == "TRY":
            # 模块级 try 体的赋值也推断全局类型（全局提升同序：
            # body -> 各 except -> else -> finally）。
            infer_module_globals(m, grp(st, "body:"), env)
            jt: int = 0
            ecm: int = 0
            while jt < len(st.groups):
                labt: str = st.groups[jt].label
                if labt.startswith("except "):
                    # R-COV：模块级 handler 绑定名同样要入 env（e.args 等
                    # 在 handler 内赋值语句的推断里要用到类型）。
                    hnm: str = strip_sp_l(labt[7:len(labt) - 1])
                    htm: Node = Node()
                    if ecm < len(st.exc_types):
                        htm = st.exc_types[ecm]
                    ecm += 1
                    if hnm != "":
                        btm: str = exc_handler_bind_ty(m.imports, htm)
                        vim: int = env.find(hnm)
                        if vim >= 0:
                            savedm: str = env.tys[vim]
                            env.set(hnm, btm)
                            infer_module_globals(m, st.groups[jt].kids, env)
                            env.set(hnm, savedm)
                        else:
                            env.set(hnm, btm)
                            infer_module_globals(m, st.groups[jt].kids, env)
                            env.drop_at(len(env.names) - 1)
                    else:
                        infer_module_globals(m, st.groups[jt].kids, env)
                elif labt == "finally:":
                    infer_module_globals(m, st.groups[jt].kids, env)
                jt += 1
            infer_module_globals(m, st.elsebody, env)
        elif k == "WITH":
            # 模块级 with 的 as 绑定名占模块级全局槽（scan_globals 已登记
            # 名字），类型 = __enter__ 返回类型（文件对象是 file）；随后推断
            # with.body 的赋值（全局提升同序：as 名 → body）。
            if len(st.labels) != 0 and len(st.labels) != len(st.kids):
                unsup("with: mixed/tuple as targets")
            jw: int = 0
            while jw < len(st.kids):
                tw: str = with_item_target(st, jw)
                if tw != "":
                    etw: str = with_enter_ret_ty(m, env, st.kids[jw])
                    giw: int = gfind(m, tw)
                    if giw >= 0 and m.globals_t[giw] == "":
                        m.globals_t[giw] = etw
                        env.set(tw, etw)
                jw += 1
            jw = 0
            while jw < len(st.groups):
                infer_module_globals(m, st.groups[jw].kids, env)
                jw += 1
        elif k == "MATCH":
            jm: int = 0
            while jm < len(st.groups):
                infer_module_globals(m, st.groups[jm].kids, env)
                jm += 1
        elif k == "FOR":
            tgf: Node = grp(st, "target:")[0]
            if not for_target_ok(tgf):
                unsup("non-name for target")
            ftyf: str = IR_INT
            itf: Node = grp(st, "iter:")[0]
            is_rngf: bool = False
            if itf.kind == "CALL":
                rfkg: list[Node] = grp(itf, "func:")
                if len(rfkg) == 1 and rfkg[0].kind == "LEAF" and rfkg[0].head == "Name(range)":
                    is_rngf = True
            if not is_rngf:
                ityf: str = expr_type(m, env, itf)
                if ty_is_cls(m.imports, ityf) or pymodcls_is_ty(m.imports, ityf):
                    # 类实例迭代只从 __iter__ 的原始 list[T] 返回注解提取 T，否则保留 unknown。
                    ftyf = "unknown"
                    rit: str = iter_ann_ret(m.imports, ityf, "__iter__")
                    if ty_is_list_ty(rit) == 1:
                        eit: str = container_elem_ty(m.imports, rit)
                        if eit != "":
                            ftyf = eit
                    elif generator_elem_ty(rit) != "":
                        # __iter__ 是生成器方法（返回 generator[Y]）。
                        ftyf = generator_elem_ty(rit)
                    for_target_infer_globals(m, env, tgf, ftyf)
                    infer_module_globals(m, grp(st, "body:"), env)
                    i += 1
                    continue
                # 与 infer_stmt 的 FOR 同口径（容器元素类型/str/bytes/
                # 同构 tuple/dict 键；模块级 for 此前只认 4 种 list[T]）。
                etyf: str = container_elem_ty2(m.imports, ityf)
                if etyf != "":
                    ftyf = etyf
                elif ityf == IR_STR:
                    ftyf = IR_STR
                elif ityf == "bytes":
                    ftyf = IR_INT
                elif ty_is_tuple_ty(ityf) == 1:
                    # T-COV B05：tuple[T, ...] 变长形态按元素 T 迭代。
                    tvalf: str = tuple_iter_elem_ty(m.imports, ityf)
                    if tvalf == "":
                        unsup("for iterable type " + ityf)
                    ftyf = tvalf
                elif ty_is_dict_ty(ityf) or ty_is_set_ty(ityf):
                    ftyf = keyed_elem_ty(m.imports, ityf)
                elif ty_is_list_ty(ityf) == 1 and m.semantic.types.list_element(ityf) == "unknown":
                    # covunk：list[unknown] 迭代 → 循环变量 unknown（模块级同口径）。
                    ftyf = "unknown"
                elif generator_elem_ty(ityf) != "":
                    # T-COV B08：模块级 for-gen 的循环变量 = generator[Y] 的 Y。
                    ftyf = generator_elem_ty(ityf)
                elif ty_is_range_ty(ityf):
                    # range 对象作迭代源（迭代元素类型(Range) = int）。
                    ftyf = IR_INT
                elif ityf == "unknown":
                    # cover1：unknown 可迭代源 → 循环变量 unknown（模块级同口径）。
                    ftyf = "unknown"
                elif ityf == "collections.deque":
                    ftyf = IR_INT  # B04：deque 物化 list[int] 后迭代
                elif ityf == IR_FILE:
                    # T-COV B05：for 文件对象（文件迭代）行值 str。
                    ftyf = IR_STR
                else:
                    eci4: int = enum_cls_of_ty(m.imports, ityf)
                    if eci4 >= 0:
                        # 枚举类对象迭代 -> 循环变量 = 成员对象类型。
                        ftyf = m.imports.registry.items[eci4].name
                    else:
                        eci4m: int = pymodcls_enum_of_class_ty(m.imports, ityf)
                        if eci4m >= 0:
                            ftyf = m.imports.layouts[eci4m].ty
                        else:
                            unsup("for iterable type " + ityf)
            for_target_infer_globals(m, env, tgf, ftyf)
            infer_module_globals(m, grp(st, "body:"), env)
        i += 1

def setup_globals(m: IrMod, body: list[Node]) -> Env:
    names: list[str] = []
    hnames: list[str] = []
    scan_globals(m, body, names, hnames)
    i: int = 0
    while i < len(names):
        nm: str = names[i]
        pty: str = mod_glob_ty(m.imports, nm)
        if pty == "":
            # 纯 Python 模块 from-import 绑定（函数/常量/类）。
            pty = pymod_from_ty(m.imports, nm)
        if pty == "" and m.facts.language_gaps == 1 and nm == "dataclass":
            # m4-parity：lang_gaps 的 dataclasses.dataclass 绑定类型。
            pty = lg_func_ty()
        if pty != "":
            # 网关：from-import native 成员的全局类型来自成员表
            # （函数 = func(...) 文本，含默认参数 `=?` 标记）。
            m.globals_n.append(nm)
            m.globals_t.append(pty)
            i += 1
            continue
        fi: int = fn_find(m, nm)
        if cls_find(m.imports, nm) >= 0:
            m.globals_n.append(nm)
            m.globals_t.append(nm)
        elif fi > 0:
            m.globals_n.append(nm)
            m.globals_t.append(fn_fty(m, fi))
        else:
            m.globals_n.append(nm)
            m.globals_t.append("")
        i += 1
    env: Env = Env()
    ann_scan_locals(body, env)
    # 模块的注解在推断前固定，不能被后续局部作用域的同名绑定覆盖。
    for annotated_name in env.ann:
        m.annotated_globals.add(annotated_name)
    i = 0
    while i < len(names):
        gi: int = gfind(m, names[i])
        if m.globals_t[gi] != "":
            env.set(names[i], m.globals_t[gi])
        i += 1
    infer_module_globals(m, body, env)
    # P0：空 list 全局的洞按使用点证据细化（无证据时保持 list[unknown]）。
    refine_empty_globals(m, env, body)
    if m.options.level >= 2:
        refine_receiver_lists(m, env, body)
    # 类型洞细化后重新检查模块级循环目标是否需要退回动态类型。
    for_fix_after_refine(m, body, env)
    # P0：模块级 try 的 except-as 绑定名：typecheck 的模块作用域里没有它
    # （handler 绑定在子作用域），全局索引取到默认 unknown。
    i = 0
    while i < len(hnames):
        gi = gfind(m, hnames[i])
        if gi >= 0 and m.globals_t[gi] == "":
            m.globals_t[gi] = "unknown"
        i += 1
    # 显式联合类型全局的 IR 存储类型归一为 unknown
    # （全局表里联合 = unknown + 成员表，IR dump 是
    # "global gN x : unknown"）；env 仍保留联合文本，供表达式定型/联合域
    # 判定使用。load.global / store.global / release_globals 都按 unknown 口径。
    i = 0
    while i < len(names):
        gi = gfind(m, names[i])
        if m.globals_t[gi] != "" and m.globals_t[gi] != "unknown":
            if ty_union_domain(m.globals_t[gi]) == 1:
                m.globals_t[gi] = "unknown"
        i += 1
    i = 0
    while i < len(names):
        gi = gfind(m, names[i])
        if m.globals_t[gi] == "":
            unsup("cannot infer type of global " + names[i])
        i += 1
    return env

# ── dump ───────────────────────────────────────────────────────────
def quote_ir(s: str) -> str:
    out: str = chr(34)
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c == chr(34):
            out += "\\" + chr(34)
        elif c == "\\":
            out += "\\\\"
        elif c == chr(10):
            out += "\\n"
        elif c == chr(9):
            out += "\\t"
        else:
            out += c
        i += 1
    return out + chr(34)

def dump_ir(m: IrMod) -> str:
    lines: list[str] = []
    lines.append("; globals: " + str(len(m.globals_n)))
    i: int = 0
    while i < len(m.globals_n):
        lines.append("global g" + str(i) + " " + m.globals_n[i] + " : " + m.globals_t[i])
        i += 1
    i = 0
    while i < len(m.strings):
        # T-COV B05：池项按字节口径 quote（bytes 项是原始字节；str 项 UTF-8
        # 字节原样）；pub = bytes 项的字节数 / str 项的码点数（字符串字面量）。
        lines.append("string #" + str(i) + " = " + quote_pool_str(m.strings[i]) + " (pub " +
                     str(pool_pub_len(m, i)) + ")")
        i += 1
    i = 0
    while i < len(m.facts.classes):
        cl: ClassLayout = m.facts.classes[i]
        vl: str = ""
        j: int = 0
        while j < len(cl.vtable):
            vl += " f" + str(cl.vtable[j])
            j += 1
        lines.append("class c" + str(i) + " " + cl.name + " (" + str(cl.field_count) +
                     " fields, vtable:" + vl + ")")
        i += 1
    lines.append("")
    fi: int = 0
    while fi < len(m.funcs):
        f: IrFn = m.funcs[fi]
        ptxt: str = ""
        i = 0
        while i < len(f.params):
            if i > 0:
                ptxt += ", "
            ptxt += "s" + str(f.params[i]) + ":" + f.param_ty[i]
            i += 1
        lines.append("func f" + str(fi) + " " + f.label + "(" + ptxt + ") -> " + f.ret + " {")
        stxt: str = "  slots:"
        i = 0
        while i < len(f.slot_ty):
            stxt += " s" + str(i) + "=" + f.slot_ty[i]
            i += 1
        lines.append(stxt)
        bi: int = 0
        while bi < len(f.blocks):
            b: BBlk = f.blocks[bi]
            lines.append("bb" + str(bi) + " (" + b.name + "):")
            ii: int = 0
            while ii < len(b.insts):
                r: Rec = b.insts[ii]
                line: str = "  " + r.text
                note: str = ""
                if r.dst >= 0 and r.typ != "":
                    note = r.typ
                if r.line > 0:
                    if note != "":
                        note += " @" + str(r.line)
                    else:
                        note = "@" + str(r.line)
                if note != "":
                    line += "  ; " + note
                lines.append(line)
                ii += 1
            bi += 1
        lines.append("}")
        lines.append("")
        fi += 1
    return chr(10).join(lines) + chr(10)

# 在生成 IR 前检查删除后读取和缺少返回值，避免将未定义的值静默降级为 0。

def cov_in_list(x: str, xs: list[str]) -> int:
    for i, item in enumerate(xs):
        if item == x:
            return i
    return -1

def cov_undel(xs: list[str], nm: str) -> None:
    i: int = 0
    while i < len(xs):
        if xs[i] == nm:
            xs.pop(i)
            return
        i += 1

def cov_copy_list(xs: list[str]) -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(xs):
        out.append(xs[i])
        i += 1
    return out

def cov_reads(n: Node, deleted: list[str]) -> None:
    # 若已删除的名字在重新绑定前被读取，报告名字错误。
    if n.kind == 'LEAF':
        if n.head[0:5] == 'Name(':
            nm: str = head_args(n.head)
            if cov_in_list(nm, deleted) >= 0:
                raise ValueError("name '" + nm + "' is not defined (deleted above)")
        return
    if n.kind == 'LAMBDA' or n.kind == 'LC' or n.kind == 'DCMP' or n.kind == 'SCGE':
        return
    i: int = 0
    while i < len(n.kids):
        cov_reads(n.kids[i], deleted)
        i += 1
    i = 0
    while i < len(n.groups):
        j: int = 0
        while j < len(n.groups[i].kids):
            cov_reads(n.groups[i].kids[j], deleted)
            j += 1
        i += 1

def cov_bind(n: Node, deleted: list[str]) -> None:
    # 绑定目标（declare 语义）：重新赋值即复活 del 名字。
    if n.kind == 'LEAF' and n.head[0:5] == 'Name(':
        cov_undel(deleted, head_args(n.head))
        return
    if n.kind == 'SEQ' and (n.head == 'Tuple' or n.head == 'List'):
        i: int = 0
        while i < len(n.kids):
            cov_bind(n.kids[i], deleted)
            i += 1
        return
    if n.kind == 'BIN' and n.head == 'Starred':
        i = 0
        while i < len(n.kids):
            cov_bind(n.kids[i], deleted)
            i += 1

def cov_reads_group(n: Node, label: str, deleted: list[str]) -> None:
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == label:
            j: int = 0
            while j < len(n.groups[i].kids):
                cov_reads(n.groups[i].kids[j], deleted)
                j += 1
        i += 1

def cov_bind_group(n: Node, label: str, deleted: list[str]) -> None:
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == label:
            j: int = 0
            while j < len(n.groups[i].kids):
                cov_bind(n.groups[i].kids[j], deleted)
                j += 1
        i += 1

def cov_del_target(t: Node, deleted: list[str]) -> None:
    # del 语句：先 expr(target)（读检查），再只对 Name 目标登记 deleted。
    if t.kind == 'LEAF' and t.head[0:5] == 'Name(':
        nm: str = head_args(t.head)
        if cov_in_list(nm, deleted) >= 0:
            raise ValueError("name '" + nm + "' is not defined (deleted above)")
        deleted.append(nm)
        return
    cov_reads(t, deleted)

def cov_block(stmts: list[Node], deleted: list[str]) -> None:
    # del 检查(inherit=true)：嵌套块继承可见性；出块恢复快照，但
    # **块内被重新赋值的名字（复活）要从恢复集合里去掉**（赋值可能没执行，
    # 保守放过不误杀——见 tests/run/del_nested_block_scope.py 的前三例）。
    d2: list[str] = cov_copy_list(deleted)
    cov_stmts(stmts, d2)
    i: int = 0
    while i < len(deleted):
        if cov_in_list(deleted[i], d2) < 0:
            cov_undel(deleted, deleted[i])
        else:
            i += 1

def cov_stmts(stmts: list[Node], deleted: list[str]) -> None:
    i: int = 0
    while i < len(stmts):
        cov_stmt(stmts[i], deleted)
        i += 1

def cov_stmt(n: Node, deleted: list[str]) -> None:
    k: str = n.kind
    if k == 'LEAF':
        if n.head[0:11] == 'ImportFrom(':
            i: int = 0
            while i < len(n.labels):
                cov_undel(deleted, n.labels[i])
                i += 1
        return
    if k == 'BIN':
        h: str = n.head
        if h == 'Delete':
            i: int = 0
            while i < len(n.kids):
                cov_del_target(n.kids[i], deleted)
                i += 1
            return
        i = 0
        while i < len(n.kids):
            cov_reads(n.kids[i], deleted)
            i += 1
        return
    if k == 'LABELED':
        h = n.head
        if h == 'Assign':
            cov_reads_group(n, 'value:', deleted)
            cov_bind_group(n, 'target:', deleted)
            return
        if h == 'AnnAssign':
            cov_reads_group(n, 'value:', deleted)
            cov_bind_group(n, 'target:', deleted)
            return
        if h[0:9] == 'AugAssign':
            cov_reads_group(n, 'target:', deleted)
            cov_reads_group(n, 'value:', deleted)
            cov_bind_group(n, 'target:', deleted)
            return
        i = 0
        while i < len(n.kids):
            cov_reads(n.kids[i], deleted)
            i += 1
        return
    if k in ('IF', 'WHILE'):
        j: int = 0
        while j < len(n.groups):
            lab: str = n.groups[j].label
            if lab == 'branch(test):' or lab == 'cond:':
                x: int = 0
                while x < len(n.groups[j].kids):
                    cov_reads(n.groups[j].kids[x], deleted)
                    x += 1
            elif lab == 'body:' or lab == 'orelse:':
                cov_block(n.groups[j].kids, deleted)
            j += 1
        return
    if k == 'FOR':
        cov_reads_group(n, 'iter:', deleted)
        cov_bind_group(n, 'target:', deleted)
        j = 0
        while j < len(n.groups):
            if n.groups[j].label == 'body:' or n.groups[j].label == 'orelse:':
                cov_block(n.groups[j].kids, deleted)
            j += 1
        return
    if k == 'TRY':
        cov_block(grp(n, 'body:'), deleted)
        j = 0
        while j < len(n.groups):
            lab = n.groups[j].label
            if lab[0:7] == 'except ' and lab != 'finally:':
                # handler 体是同一函数的嵌套块（继承 + 出块恢复/复活传播）；
                # `as e` 绑定只在 handler 体内可见（临时作用域）。
                d2: list[str] = cov_copy_list(deleted)
                hn: str = lab[7:len(lab) - 1]
                if hn:
                    cov_undel(d2, hn)
                cov_stmts(n.groups[j].kids, d2)
                i: int = 0
                while i < len(deleted):
                    if cov_in_list(deleted[i], d2) < 0:
                        cov_undel(deleted, deleted[i])
                    else:
                        i += 1
            elif lab == 'finally:':
                cov_block(n.groups[j].kids, deleted)
            j += 1
        cov_block(n.elsebody, deleted)
        return
    if k == 'WITH':
        j = 0
        while j < len(n.kids):
            cov_reads(n.kids[j], deleted)
            j += 1
        # with 语句：先求每个 item 的 context，再 assign(as 目标) ——
        # 赋值走 declare，在当前序列里复活名字（函数级作用域，出块不消失）。
        i = 0
        while i < len(n.labels):
            cov_undel(deleted, n.labels[i])
            i += 1
        i = 0
        while i < len(n.groups):
            if n.groups[i].label == '':
                cov_block(n.groups[i].kids, deleted)
            i += 1
        return
    if k == 'MATCH':
        j = 0
        while j < len(n.kids):
            cov_reads(n.kids[j], deleted)
            j += 1
        i = 0
        while i < len(n.groups):
            cov_block(n.groups[i].kids, deleted)
            i += 1
        return
    if k == 'FUNCDEF':
        cov_undel(deleted, head_args(n.head))
        cov_func(n)
        return
    if k == 'CLASSDEF':
        cov_undel(deleted, head_args(n.head))
        cov_stmts(grp(n, 'body:'), [])
        return
    if k == 'STRUCTDEF':
        cov_undel(deleted, head_args(n.head))
        return

def cov_const_truthy(n: Node) -> bool:
    if n.kind != 'LEAF':
        return False
    h: str = n.head
    if not h.startswith('Constant('):
        return False
    inner: str = const_inner(h)
    if inner == 'True':
        return True
    if inner == 'False' or inner == 'None' or len(inner) == 0:
        return False
    c0: str = inner[0]
    if c0 == chr(34) or c0 == chr(39) or c0 == 'b':
        return False
    if inner.find('u64') >= 0 or inner.startswith('big '):
        return False
    if inner.find('.') >= 0 or inner.find('e') >= 0:
        fv: float = float(inner)
        return fv != 0.0
    iv: int = int(inner)
    return iv != 0

def cov_break_node(n: Node) -> bool:
    if n.kind == 'LEAF':
        return n.head == 'Break'
    if n.kind == 'WHILE' or n.kind == 'FOR':
        return False
    if n.kind == 'FUNCDEF' or n.kind == 'CLASSDEF' or n.kind == 'LAMBDA':
        return False
    i: int = 0
    while i < len(n.groups):
        j: int = 0
        while j < len(n.groups[i].kids):
            if cov_break_node(n.groups[i].kids[j]):
                return True
            j += 1
        i += 1
    return False

def cov_break_block(stmts: list[Node]) -> bool:
    i: int = 0
    while i < len(stmts):
        if cov_break_node(stmts[i]):
            return True
        i += 1
    return False

def cov_term_node(n: Node) -> int:
    k: str = n.kind
    if k == 'BIN':
        if n.head == 'Return' or n.head == 'Raise':
            return 1
        return 0
    if k == 'IF':
        orelse: list[Node] = maybe_grp(n, 'orelse:')
        if not orelse:
            return 0
        j: int = 0
        while j < len(n.groups):
            if n.groups[j].label == 'body:':
                if cov_term_block(n.groups[j].kids) == 0:
                    return 0
            j += 1
        return cov_term_block(orelse)
    if k == 'WHILE':
        conds: list[Node] = grp(n, 'cond:')
        if len(conds) != 1:
            return 0
        if not cov_const_truthy(conds[0]):
            return 0
        if cov_break_block(grp(n, 'body:')):
            return 0
        return 1
    if k == 'WITH':
        j = 0
        while j < len(n.groups):
            if n.groups[j].label == '':
                return cov_term_block(n.groups[j].kids)
            j += 1
        return 0
    if k == 'TRY':
        fb: list[Node] = maybe_grp(n, 'finally:')
        if len(fb) > 0 and cov_term_block(fb) == 1:
            return 1
        bodies: list[Node] = grp(n, 'body:')
        if cov_term_block(bodies) == 0:
            return 0
        nh: int = 0
        j = 0
        while j < len(n.groups):
            lab: str = n.groups[j].label
            if lab.startswith('except ') and lab != 'finally:':
                nh += 1
                if cov_term_block(n.groups[j].kids) == 0:
                    return 0
            j += 1
        if nh == 0:
            return 0
        return 1
    return 0

def cov_term_block(stmts: list[Node]) -> int:
    i: int = 0
    while i < len(stmts):
        if cov_term_node(stmts[i]) == 1:
            return 1
        i += 1
    return 0

def cov_hard_node(n: Node) -> bool:
    if n.kind == 'TRY' or n.kind == 'MATCH' or n.kind == 'FOR':
        return True
    if n.kind == 'FUNCDEF' or n.kind == 'CLASSDEF' or n.kind == 'LAMBDA':
        return False
    i: int = 0
    while i < len(n.groups):
        j: int = 0
        while j < len(n.groups[i].kids):
            if cov_hard_node(n.groups[i].kids[j]):
                return True
            j += 1
        i += 1
    return False

def cov_hard_block(stmts: list[Node]) -> bool:
    i: int = 0
    while i < len(stmts):
        if cov_hard_node(stmts[i]):
            return True
        i += 1
    return False

def cov_has_yield_node(n: Node) -> int:
    if n.kind == 'BIN':
        if n.head == 'Yield' or n.head == 'YieldFrom':
            return 1
    if n.kind == 'FUNCDEF' or n.kind == 'CLASSDEF' or n.kind == 'LAMBDA':
        return 0
    if n.kind == 'LC' or n.kind == 'DCMP' or n.kind == 'SCGE':
        return 0
    i: int = 0
    while i < len(n.kids):
        if cov_has_yield_node(n.kids[i]) == 1:
            return 1
        i += 1
    i = 0
    while i < len(n.groups):
        j: int = 0
        while j < len(n.groups[i].kids):
            if cov_has_yield_node(n.groups[i].kids[j]) == 1:
                return 1
            j += 1
        i += 1
    return 0

def cov_has_yield_block(stmts: list[Node]) -> int:
    i: int = 0
    while i < len(stmts):
        if cov_has_yield_node(stmts[i]) == 1:
            return 1
        i += 1
    return 0

def cov_stub_block(stmts: list[Node]) -> bool:
    i: int = 0
    while i < len(stmts):
        s: Node = stmts[i]
        if s.kind == 'LEAF' and s.head == 'Pass':
            i += 1
        elif s.kind == 'BIN' and s.head == 'ExprStmt' and len(s.kids) == 1 and s.kids[0].kind == 'LEAF' and s.kids[0].head[0:9] == 'Constant(':
            i += 1
        else:
            return False
    return True

def cov_ret_skip(ann: Node) -> bool:
    # 1 = 不做漏 return 检查（返回 None / 无法证明非 None 的注解）。
    if ann.kind == 'LEAF':
        h: str = ann.head
        if h.startswith('Constant('):
            return True
        if h.startswith('Name('):
            nm: str = head_args(h)
            if nm in ('int', 'str', 'float', 'bool', 'big', 'u64', 'bytes'):
                return False
        return True
    if ann.kind == 'BIN' and ann.head == 'Subscript':
        return False
    return True

def cov_missing_return(n: Node, body: list[Node]) -> None:
    if n.head.find(' async') >= 0:
        return
    rets: list[Node] = maybe_grp(n, 'returns:')
    if len(rets) != 1:
        return
    if cov_ret_skip(rets[0]):
        return
    # Cheap statement-only checks before the recursive yield search.
    if cov_term_block(body) == 1:
        return
    if cov_stub_block(body):
        return
    if cov_hard_block(body):
        return
    if cov_has_yield_block(body) == 1:
        return
    nm: str = head_args(n.head)
    raise ValueError("'" + nm + "' may not return a value on all paths")

def cov_func(n: Node) -> None:
    body: list[Node] = grp(n, 'body:')
    cov_stmts(body, [])
    cov_missing_return(n, body)

def cov_precheck_module(mod: Node) -> None:
    # canonical 路径进入 lower 前调用：只做 fail-closed 语义检查，不改 IR 形态。
    if mod.kind == 'SEQ' and mod.head == 'Module':
        cov_stmts(mod.kids, [])

# ── 入口 ───────────────────────────────────────────────────────────
def lower_module_ir(mod: Node, srcpath: str) -> str:
    # Standalone oracle: use the same environment overrides as executable builds.
    options: LowerOptions = LowerOptions()
    lower_read_overrides(options)
    return dump_ir(lower_result(mod, srcpath, options))


def lower_result(mod: Node, srcpath: str, options: LowerOptions) -> IrMod:
    links: list[str] = []
    (m, env, f0) = lower_prepare_module(mod, srcpath, 0, links, ModuleIdentity(""), options, EmissionPolicy(False))
    lower_finish_module(m, env, f0, mod.kids)
    return m


def analyze_module(mod: Node, srcpath: str, program_tags: int, links: list[str],
                   identity: ModuleIdentity, options: LowerOptions, policy: EmissionPolicy) -> tuple[IrMod, Env]:
    if mod.kind != "SEQ" or mod.head != "Module":
        unsup("module AST shape")
    # 语义预检必须在发射任何指令前完成。
    cov_precheck_module(mod)
    m: IrMod = IrMod(srcpath, identity)
    m.policy = policy
    m.options = options
    m.imports.options = options
    body: list[Node] = mod.kids
    # m4-parity：lang_gaps 触发判定必须在 prescan（dc_expand 消解 dataclasses
    # import）与 mod_scan（绑定全局）之前。
    dynbig_scan_stmts(m, body)
    lg_setup(m, body, srcpath, program_tags)
    # 值类型 struct 声明先建布局表（注解/构造/字段/sizeof 共用）。
    struct_prescan(m.semantic.c_imports, body)
    cabi_scan_into(m.semantic.c_imports, options, body, srcpath, links)
    m.facts.has_callback = m.semantic.c_imports.has_callback
    mod_scan_imports(m.imports, body)
    pymod_scan_imports(m.imports, body, srcpath)
    prescan_classes(m, body)
    precompute_funcs(m, body)
    # re.Pattern.sub(repl, ...) 的 repl 回调首参按类型检查口径补成 re.Match。
    # 放在 precompute_funcs 之后、
    # infer_missing_annot 之前（推断期会把 unknown 形参按调用点证据回填，
    # 这里定的 re.Match 优先级最高：推断期的 inf_hole_fill_ok 不覆盖已定稿
    # 的非 unknown 形参）。
    natcls_sub_cb_param_scan(m, body)
    # T-COV covinf：缺注解形参/返回的窄推断（调用点证据 + return 表达式）。
    # 放在 globals 定型前：函数签名先定稿，模块全局的调用返回类型才可见。
    infer_missing_annot(m, body)
    # covunk：裸 list 注解的形参/返回洞按洞填充口径填充
    # （无裸 list 注解的文件零成本直接返回）。
    fill_bare_list_holes(m, body)
    # B01：容器类型洞的使用点回填（形参先于局部：局部填充分支要用被调函数
    # 定稿后的形参类型做「调用点期望类型」证据）。
    gty_lh: Env = Env()
    inf_globals_narrow(m, body, gty_lh)
    infer_param_use_holes(m, gty_lh)
    infer_local_holes(m, body, gty_lh)
    reset_globals(m)
    # 调用点返回类型快照同步 + 生成器元素类型 refine（必须在所有形参/返回
    # 洞填充之后、infer_validate 之前定稿）。
    gen_finalize_y(m)
    # 推断收尾 fail-closed（仍缺注解/类型面不支持的函数在此拒绝）。
    infer_validate(m)
    env: Env = setup_globals(m, body)
    reserve_defaults(m, body)
    # 装饰器重绑定值类型（变参包装 func(*T) -> R 的调用点打包依据）。
    # 必须在任何函数体降级之前登记；所有函数签名/全局类型此时已定稿。
    decor_rebound_ty_scan(m, env, body)
    # 方法装饰器应用结果的类属性类型（必须在任何方法体降级前定稿）。
    fill_class_deco_tys(m, env)
    # T-COV B18：全局/类字段的 AugAssign 槽加宽先于任何 lowering
    # （类型检查在全量 lower 之前把槽定稿）。
    aug_prescan_module(m, body)
    m.semantic.functions.extend(m.fn_names)
    # Function bodies can read the module identity before entry code exists.
    gadd(m, "__name__", IR_STR)
    gadd(m, "__file__", IR_STR)
    # Entry scripts have __package__ == __spec__ == None.  Imported modules
    # always have a string package coordinate (empty for top-level modules).
    # canonical 序列化锁定 R89 全局表，不注入这两个元数据全局。
    if policy.module_metadata:
        package_ty: str = "str | None" if identity.entry == 1 else IR_STR
        gadd(m, "__package__", package_ty)
        if identity.entry == 1:
            gadd(m, "__spec__", IR_NONE)
    m.semantic.signatures_ready = True
    analyze_bodies(m)
    m.semantic.variables.extend(m.globals_n)
    return (m, env)


def lower_prepare_module(mod: Node, srcpath: str, program_tags: int, links: list[str],
                         identity: ModuleIdentity, options: LowerOptions,
                         policy: EmissionPolicy) -> tuple[IrMod, Env, IrFn]:
    # No entry instructions until binding, inference and decorator analysis finish.
    (m, env) = analyze_module(mod, srcpath, program_tags, links, identity, options, policy)
    # 模块模式：入口 __pa_main(int) / 被导入模块 __pa_init(None)（mod_* 助手）。
    f0: IrFn = IrFn(0, m.identity.label, m.identity.return_type)
    m.funcs.append(f0)
    fn_new_block(f0, "entry")
    fn_switch(f0, 0)
    f0.fn_mark = fn_alloc(f0)  # fn_mark（入口水位 mark 的 vreg %0）
    # m4-parity：lang_gaps 运行期门控（入口模块体首发，
    # 早于 __name__/__file__ 与任何用户代码/import；非入口模块不发）。
    mod_lang_gaps_enable(m, f0)
    gi_name: int = gfind(m, "__name__")
    store_global(m, f0, gi_name, e_const_str(m, f0, intern_str(m, m.identity.runtime_name)))
    gi_file: int = gfind(m, "__file__")
    file_v: int = e_const_str(m, f0, intern_str(m, srcpath))
    if policy.module_metadata:
        # 运行期按当前工作目录归一化为绝对路径（与 os.path.abspath 调用点同口径）；
        # 不在编译期把绝对路径烧进常量池，保证同一源码在不同目录编译出的常量一致（三代固定点可复现）。
        file_v = e_call_rt(m, f0, "pa_os_path_abspath", IR_STR, [file_v])
        rc_temp_push_borrowed(m, f0, file_v)
    store_global(m, f0, gi_file, file_v)
    if policy.module_metadata:
        gi_package: int = gfind(m, "__package__")
        if identity.entry == 1:
            package_value: int = e_const_none(m, f0)
        else:
            package_name: str = pymod_package_name(m.identity.runtime_name, srcpath)
            package_value = e_const_str(m, f0, intern_str(m, package_name))
        store_global(m, f0, gi_package, package_value)
        if identity.entry == 1:
            gi_spec: int = gfind(m, "__spec__")
            store_global(m, f0, gi_spec, e_const_none(m, f0))
    return (m, env, f0)

# Capture semantic facts before local cleanup rewrites. Strings, generator
# descriptions and big integers already belong to IrMod. Only copy data
# that the next invocation of lower_prepare_module will clear or mutate.
def lower_capture_facts(m: IrMod) -> None:
    out: LoweringFacts = m.facts
    out.aliases = []
    out.imported_classes = []
    seen_classes: set[str] = set()
    for layout0 in m.imports.layouts:
        out.imported_classes.append(layout0.ty)
        if layout0.ty not in seen_classes:
            seen_classes.add(layout0.ty)
            out.aliases.append(layout0.ty)
    out.structs = []
    for record in m.semantic.c_imports.layouts:
        out.structs.append(record.name)
    for cl in m.imports.registry.items:
        layout: ClassLayout = ClassLayout(cl.name)
        layout.field_count = len(cl.fields)
        layout.field_tys = cl.field_tys[:]
        layout.own_fields = cl.own_fields[:]
        layout.own_field_tys = cl.own_field_tys[:]
        layout.pre_field_n = cl.pre_field_n
        layout.methods = cl.methods[:]
        if m.policy.dynamic_values:
            layout.method_kinds = cl.method_kinds[:]
            layout.method_slots = cl.method_slots[:]
        for sig in cl.method_meta:
            layout.method_meta.append(sig[:])
        for method in cl.method_defs:
            layout.factory.append(is_class_factory_method(method))
        layout.vtable = cl.vtable[:]
        layout.vtable_ext = cl.vtable_ext[:]
        for base in cl.ext_bases:
            layout.ext_bases.append(BaseSymbols(base.qual, pymodcls_vt_symbol(base.mod, base.cls),
                                                pymodcls_os_symbol(base.mod, base.cls)))
        layout.mro = cl.mro[:]
        layout.base_cid = cl.base_cid
        layout.dyn_meta = cl.dyn_meta
        layout.needs_dict = cl.needs_dict
        plain_dyn: bool = cl.dyn_meta == 0 and cl.needs_dict == 0
        if m.policy.dynamic_values:
            # 正常构建统一预留动态槽与字段类型位：导入方不能回写已编译类布局。
            # plain_class_fields 仍按原文动态使用证据判定，保留优化器契约。
            layout.dyn_meta = 1
            layout.needs_dict = 1
        layout.slot_names = m.imports.registry.slots[:]
        layout.plain_base_free = cl.plain_base_free
        ok: int = 1
        if layout.plain_base_free != True:
            ok = 0
        if cl.base_cid != -1 or len(cl.bases) != 0 or cl.modcls_base != 0 or cl.modcls_base_ci >= 0:
            ok = 0
        if cl.is_exc != 0 or cl.is_enum != 0 or cl.rich != 0:
            ok = 0
        if layout.base_cid != -1 or len(layout.ext_bases) != 0:
            ok = 0
        cid_idx: int = len(out.classes)
        if len(layout.mro) != 1 or layout.mro[0] != cid_idx:
            ok = 0
        if layout.pre_field_n != 0 or plain_dyn != True:
            ok = 0
        if len(layout.methods) != 1 or layout.methods[0] != "__init__":
            ok = 0
        if len(layout.method_meta) != 1:
            ok = 0
        if len(cl.method_kinds) != 1 or cl.method_kinds[0] != 0:
            ok = 0
        jd: int = 0
        while jd < len(cl.method_deco_tys):
            if cl.method_deco_tys[jd] != "":
                ok = 0
            jd += 1
        if len(layout.factory) != 1 or layout.factory[0] != 0:
            ok = 0
        if len(layout.vtable) != 1 or layout.vtable[0] < 0:
            ok = 0
        if len(layout.vtable_ext) > len(layout.vtable):
            ok = 0
        jv: int = 0
        while jv < len(layout.vtable_ext):
            if layout.vtable_ext[jv] != "":
                ok = 0
            jv += 1
        if len(layout.slot_names) != 1 or layout.slot_names[0] != "__init__":
            ok = 0
        if layout.field_count <= 0 or len(layout.field_tys) != layout.field_count:
            ok = 0
        if len(layout.own_fields) != layout.field_count or len(layout.own_field_tys) != layout.field_count:
            ok = 0
        jf: int = 0
        while jf < len(layout.field_tys):
            ft: str = layout.field_tys[jf]
            if ft != "int" and ft != "bool" and ft != "float":
                ok = 0
            jf += 1
        if ok == 1:
            out.plain_class_fields.append(layout.field_tys[:])
        else:
            out.plain_class_fields.append([])
        out.classes.append(layout)
    for fn in m.funcs:
        out.handlers.append(fn.has_handlers)
        out.vreg_sizes.append(fn.nv)
        out.env_slots.append(fn.env_slot)
        out.cells.append(1 if len(fn.cells) > 0 else 0)
        out.frames.append(FrameFacts())
        out.gen_flags.append(0)
    for meta in m.gen_meta:
        resume: int = int(meta.split("|")[1])
        if resume >= 0 and resume < len(out.gen_flags):
            out.gen_flags[resume] = 1
        if resume + 1 >= 0 and resume + 1 < len(out.gen_flags):
            out.gen_flags[resume + 1] = 2


def lower_finish_module(m: IrMod, env: Env, f0: IrFn, body: list[Node]) -> None:
    gen_stmts(m, f0, env, body)
    ft_emit_wrappers(m)
    mi_install_all_thunks(m)  # 全部类/函数降级后合成多继承 thunk（见 lower_inherit）
    # 返回发射：exit 清理（release_slots 恒做；shutdown/全局释放只在入口）。
    mod_entry_tail(m, f0)
    lower_capture_facts(m)
    i: int = 0
    # M2：-O2 lowering 后置精化（str_iadd_refine、borrow_opt、list_suffix；
    # join_own 仍未移植）。
    # 只对「可挂起函数之外」的函数跑该遍（resume 体只做
    # release_slots），这里按 is_coro==0 同口径；入口 __pa_main 也跑。
    if m.options.level >= 2:
        i = 0
        while i < len(m.funcs):
            if m.funcs[i].is_coro == 0:
                str_iadd_refine_fn(m.funcs[i])
            i += 1
        # M2：唯一持有者 list 后缀原地收缩（str_iadd 之后、borrow 之前；
        # 本块只在 -O2 lowering 进入，canonical(-O0) 路径零调用、产物逐字节不变）。
        if m.options.list_suffix:
            i = 0
            while i < len(m.funcs):
                list_suffix_refine_fn(m.imports, m.funcs[i])
                i += 1
        # M2：只读借用槽细化（str_iadd 之后；删 store 形状 inc/old-load/dec 与出口 load/dec，
        # 保留清零 store；PARAM 根之外的候选 fail-closed，见 lower_borrow.py 头注释）。
        i = 0
        while i < len(m.funcs):
            borrow_readonly_slots_fn(m.imports, m.funcs[i])
            i += 1
    # 早退释放修正：在 borrow 遍之后给早退出口补齐槽释放
    # （函数体编译的收尾顺序同口径）。
    fixup_early_releases(m)
    # qdebt：模块降级收尾的无条件 devirt（call -> call.direct）。
    devirt_irmod(m)
    # Frame flags depend on the final ownership and borrow refinements.
    lower_owned_facts(m)
    lower_frame_facts(m)

def lower_source_text(src: str, srcpath: str) -> str:
    mod: Node = parse_source(src)
    return lower_module_ir(mod, srcpath)
