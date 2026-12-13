# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_mod2.py —— R49：模块注解/全局推断/IR dump/入口（从原 lower_mod.py 按行序切出第二段）。
# 顺序契约：lower_stmt.py → lower_mod.py → lower_mod2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
        unsup("class global missing: " + ci.name)
    store_global(m, f, gci, obj)

# ── 模块级全局扫描（复刻 lower hoist_globals / scan_globals）──────────────
def scan_add_name(tg: Node, out: list[str]) -> None:
    scan_add_target(tg, out)

def scan_add_str(out: list[str], nm: str) -> None:
    # R45 网关：from-import 绑定名占模块级全局槽（stage0 hoist_globals 同口径）。
    i: int = 0
    while i < len(out):
        if out[i] == nm:
            return
        i += 1
    out.append(nm)

def scan_globals(stmts: list[Node], out: list[str], hout: list[str]) -> None:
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
                        scan_add_name(st.groups[j].kids[0], out)
                    j += 1
            elif h == "AnnAssign" or h[0:10] == "AugAssign(":
                scan_add_name(grp(st, "target:")[0], out)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    scan_globals(st.groups[j].kids, out, hout)
                elif st.groups[j].label == "orelse:":
                    scan_globals(st.groups[j].kids, out, hout)
                j += 1
        elif k == "WHILE":
            scan_globals(grp(st, "body:"), out, hout)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                scan_globals(og, out, hout)
        elif k == "FOR":
            scan_add_name(grp(st, "target:")[0], out)
            scan_globals(grp(st, "body:"), out, hout)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                scan_globals(og2, out, hout)
        elif k == "TRY":
            # stage0 lower hoist_globals：模块级 try 的 except-as 绑定名也占
            # 一个模块级全局槽（IR 类型 unknown），且其顺序在 try.body 的
            # 名字之后、orelse/finalbody 之前。handler 体同样扫。
            scan_globals(grp(st, "body:"), out, hout)
            j = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab[0:7] == "except ":
                    hn: str = strip_sp_l(lab[7:len(lab) - 1])
                    if hn != "":
                        scan_add_str(out, hn)
                        scan_add_str(hout, hn)
                    scan_globals(st.groups[j].kids, out, hout)
                j += 1
            scan_globals(st.elsebody, out, hout)
            fin: list[Node] = maybe_grp(st, "finally:")
            if len(fin) > 0:
                scan_globals(fin, out, hout)
        elif k == "WITH":
            # stage0：with ... as x 的目标名占模块级全局槽，然后扫 with.body。
            j = 0
            while j < len(st.labels):
                scan_add_str(out, st.labels[j])
                j += 1
            j = 0
            while j < len(st.groups):
                scan_globals(st.groups[j].kids, out, hout)
                j += 1
        elif k == "FUNCDEF":
            nm: str = head_args(st.head)
            j2: int = 0
            while j2 < len(out):
                if out[j2] == nm:
                    break
                j2 += 1
            if j2 >= len(out):
                out.append(nm)
        elif k == "CLASSDEF":
            nmc: str = head_args(st.head)
            jc: int = 0
            foundc: int = 0
            while jc < len(out):
                if out[jc] == nmc:
                    foundc = 1
                jc += 1
            if foundc == 0:
                out.append(nmc)
        elif k == "LEAF" and st.head[0:7] == "Import ":
            # R45 网关：native 模块 import 只是名字声明，不产生全局名
            #（stage0 IR 的 globals 表也只有 __name__/__file__/用户全局）。
            # 非 native 模块在 mod_scan_imports 里 fail-closed。
            pass
        elif k == "LEAF" and st.head[0:11] == "ImportFrom(":
            # R45 网关：可建模的 from-import 绑定名占模块级全局槽（stage0
            # hoist_globals 同口径）；未建模成员不进 globals，留给 gen_stmt
            # 在语句顺序处 fail-closed（保持首错口径）。
            labs: list[str] = st.labels
            j: int = 0
            while j < len(labs):
                # R49：native 成员表优先；纯 Python 模块 from-import 绑定按
                # 模块接口类型占全局槽（stage0 hoist_globals 同口径）。
                gty_f: str = mod_glob_ty(labs[j])
                if gty_f == "":
                    gty_f = pymod_from_ty(labs[j])
                if gty_f == "":
                    # R59 m4-parity：lang_gaps 的 `from dataclasses import
                    # dataclass` 绑定占模块级全局槽（stage0 native import）。
                    gty_f = lg_binding_of(labs[j], st.head[11:len(st.head) - 1])
                if gty_f != "":
                    scan_add_str(out, labs[j])
                j += 1
        i += 1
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

def ann_explicit_unknown_elem(n: Node) -> int:
    # R67 B02：显式 `list[object]` / `list[Any]` / `list[unknown]` 的 unknown
    # 元素是 stage0 typecheck 的**已定型**类型（不是待填洞）：空 list 字面量的
    # append 证据不能再把它细化成 list[str]（240/246 的 IR 逐字节口径）。
    if n.kind == "BIN" and n.head == "Subscript" and len(n.kids) == 2:
        if ann_ty(n.kids[1]) == "unknown":
            return 1
    return 0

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
            # R63 B02：模块级 assert 的流敏感窄化会影响全局表类型（stage0
            # hoist_globals 取检查收尾时的符号类型：`v = d.get(k)` 后
            # `assert v is not None` → 全局 v 类型 int 而非 int | None）。
            infer_assert_narrow_glob(m, st.kids[0], env)
        if k == "LABELED":
            h: str = st.head
            if h == "AnnAssign":
                tg: Node = grp(st, "target:")[0]
                if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
                    nm: str = head_args(tg.head)
                    ty: str = ann_ty(grp(st, "annotation:")[0])
                    # R46 b02ann：解码成功但下游未建模的类型（unknown/union/
                    # 导入类型等）在这里就 fail-closed，避免把未建模类型当成
                    # 已建模 IR 类型发射（静默错值比拒编更糟）。
                    if sup_ty(ty) == 0:
                        unsup("annotation type " + ty)
                    gi: int = gfind(m, nm)
                    if gi >= 0 and m.globals_t[gi] == "":
                        m.globals_t[gi] = ty
                        env.set(nm, ty)
                        # R61 T-COV B15：裸 list/dict 注解 + 空字面量 = 可填洞
                        vs0: list[Node] = maybe_grp(st, "value:")
                        if (len(vs0) == 1 and ty == "list[unknown]" and is_empty_list_lit(vs0[0]) == 1 and
                                ann_explicit_unknown_elem(grp(st, "annotation:")[0]) == 0):
                            empty_glob_add(nm)
            elif h == "Assign":
                vals: list[Node] = grp(st, "value:")
                vty: str = expr_type(m, env, vals[0])
                # R48 P0：模块级 `b = []` 的 stage0 类型是 list[unknown]（空
                # 字面量 = 待填的洞），后续使用点可能把它细化成具体元素类型（见
                # refine_empty_globals）。这里先按未细化口径记 unknown。
                holeg: int = 0
                if is_empty_list_lit(vals[0]) == 1:
                    vty = "list[unknown]"
                    holeg = 1
                elif vals[0].kind == "LABELED" and vals[0].head == "Dict":
                    # 空 dict / 全 unknown 键的 dict 字面量才是洞（{**d} 从解包源定型）
                    if dict_key_ty(vty) == "unknown":
                        holeg = 1
                # R56 covmod：模块级裸 `d = {}` 的键/值类型洞由 refine_empty_globals
                # 按后续 d[k]=v 写回证据回填（stage0 typecheck 同口径）；无证据保持
                # dict[unknown, unknown]（canonical dict_unknown_param 同口径）。
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg2: Node = st.groups[j].kids[0]
                        if tg2.kind == "SEQ" and tg2.head == "Tuple":
                            tt2: list[str] = tuple_elem_tys(vty)
                            tk2: int = 0
                            while tk2 < len(tg2.kids) and tk2 < len(tt2):
                                ck2: Node = tg2.kids[tk2]
                                if ck2.kind == "LEAF" and ck2.head[0:5] == "Name(":
                                    gk2: int = gfind(m, head_args(ck2.head))
                                    if gk2 >= 0 and m.globals_t[gk2] == "":
                                        m.globals_t[gk2] = tt2[tk2]
                                        env.set(head_args(ck2.head), tt2[tk2])
                                tk2 += 1
                            j += 1
                            continue
                        if tg2.kind == "LEAF" and tg2.head[0:5] == "Name(":
                            nm2: str = head_args(tg2.head)
                            gi2: int = gfind(m, nm2)
                            if gi2 >= 0 and m.globals_t[gi2] == "":
                                m.globals_t[gi2] = vty
                                env.set(nm2, vty)
                                if holeg == 1:
                                    empty_glob_add(nm2)
                            elif gi2 >= 0:
                                jt2: str = infer_join(m.globals_t[gi2], vty)
                                m.globals_t[gi2] = jt2
                                env.set(nm2, jt2)
                    j += 1
            elif h[0:10] == "AugAssign(":
                # R62 T-COV B18：模块级 AugAssign 的全局槽加宽（stage0 typecheck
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
                if st.groups[j].label == "body:":
                    infer_module_globals(m, st.groups[j].kids, env)
                j += 1
        elif k == "WHILE":
            infer_module_globals(m, grp(st, "body:"), env)
        elif k == "TRY":
            # R49：模块级 try 体的赋值也推断全局类型（stage0 hoist_globals 同序：
            # body -> 各 except -> else -> finally）。
            infer_module_globals(m, grp(st, "body:"), env)
            jt: int = 0
            ecm: int = 0
            while jt < len(st.groups):
                labt: str = st.groups[jt].label
                if labt[0:7] == "except ":
                    # R57 R-COV：模块级 handler 绑定名同样要入 env（e.args 等
                    # 在 handler 内赋值语句的推断里要用到类型）。
                    hnm: str = strip_sp_l(labt[7:len(labt) - 1])
                    htm: Node = Node()
                    if ecm < len(st.exc_types):
                        htm = st.exc_types[ecm]
                    ecm += 1
                    if hnm != "":
                        btm: str = exc_handler_bind_ty(htm)
                        vim: int = env.find(hnm)
                        if vim >= 0:
                            savedm: str = env.tys[vim]
                            env.set(hnm, btm)
                            infer_module_globals(m, st.groups[jt].kids, env)
                            env.set(hnm, savedm)
                        else:
                            env.set(hnm, btm)
                            infer_module_globals(m, st.groups[jt].kids, env)
                            env.names.pop(len(env.names) - 1)
                            env.tys.pop(len(env.tys) - 1)
                    else:
                        infer_module_globals(m, st.groups[jt].kids, env)
                elif labt == "finally:":
                    infer_module_globals(m, st.groups[jt].kids, env)
                jt += 1
            infer_module_globals(m, st.elsebody, env)
        elif k == "WITH":
            # R50：模块级 with 的 as 绑定名占模块级全局槽（scan_globals 已登记
            # 名字），类型 = __enter__ 返回类型（文件对象是 file）；随后推断
            # with.body 的赋值（stage0 hoist_globals 同序：as 名 → body）。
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
        elif k == "FOR":
            tgf: Node = grp(st, "target:")[0]
            if for_target_ok(tgf) == 0:
                unsup("non-name for target")
            ftyf: str = IR_INT
            itf: Node = grp(st, "iter:")[0]
            is_rngf: int = 0
            if itf.kind == "CALL":
                rfkg: list[Node] = grp(itf, "func:")
                if len(rfkg) == 1 and rfkg[0].kind == "LEAF" and rfkg[0].head == "Name(range)":
                    is_rngf = 1
            if is_rngf == 0:
                ityf: str = expr_type(m, env, itf)
                if ty_is_cls(ityf) == 1 or pymodcls_is_ty(ityf) == 1:
                    # R50：类实例迭代（stage0 hoist_globals 的类分支）：按 __iter__
                    # 的**原始返回注解**取元素类型——注解为 list[T] 时是 T，其余
                    # 一律 unknown（与 stage0 实测：StringIO/Counter 的循环变量
                    # 全局是 unknown，TarFile 的 list[TarInfo] 是 TarInfo）。
                    ftyf = "unknown"
                    rit: str = iter_ann_ret(ityf, "__iter__")
                    if ty_is_list_ty(rit) == 1:
                        eit: str = container_elem_ty(rit)
                        if eit != "":
                            ftyf = eit
                    elif generator_elem_ty(rit) != "":
                        # R60：__iter__ 是生成器方法（返回 generator[Y]）。
                        ftyf = generator_elem_ty(rit)
                    for_target_infer_globals(m, env, tgf, ftyf)
                    infer_module_globals(m, grp(st, "body:"), env)
                    i += 1
                    continue
                # R49：与 infer_stmt 的 FOR 同口径（容器元素类型/str/bytes/
                # 同构 tuple/dict 键；模块级 for 此前只认 4 种 list[T]）。
                etyf: str = container_elem_ty2(ityf)
                if etyf != "":
                    ftyf = etyf
                elif ityf == IR_STR:
                    ftyf = IR_STR
                elif ityf == "bytes":
                    ftyf = IR_INT
                elif ty_is_tuple_ty(ityf) == 1:
                    # R62 T-COV B05：tuple[T, ...] 变长形态按元素 T 迭代。
                    tvalf: str = tuple_iter_elem_ty(ityf)
                    if tvalf == "":
                        unsup("for iterable type " + ityf)
                    ftyf = tvalf
                elif ty_is_dict_ty(ityf) == 1 or ty_is_set_ty(ityf) == 1:
                    ftyf = keyed_elem_ty(ityf)
                elif ty_is_list_ty(ityf) == 1 and list_inner_ty(ityf) == "unknown":
                    # R56 covunk：list[unknown] 迭代 → 循环变量 unknown（模块级同口径）。
                    ftyf = "unknown"
                elif generator_elem_ty(ityf) != "":
                    # R59 T-COV B08：模块级 for-gen 的循环变量 = generator[Y] 的 Y。
                    ftyf = generator_elem_ty(ityf)
                elif ty_is_range_ty(ityf) == 1:
                    # R60：range 对象作迭代源（stage0 iter_elem(Range) = int）。
                    ftyf = IR_INT
                elif ityf == "unknown":
                    # R52 cover1：unknown 可迭代源 → 循环变量 unknown（模块级同口径）。
                    ftyf = "unknown"
                elif ityf == "collections.deque":
                    ftyf = IR_INT  # R60 B04：deque 物化 list[int] 后迭代
                elif ityf == IR_FILE:
                    # R62 T-COV B05：for 文件对象（stage0 lower_for_file）行值 str。
                    ftyf = IR_STR
                else:
                    unsup("for iterable type " + ityf)
            for_target_infer_globals(m, env, tgf, ftyf)
            infer_module_globals(m, grp(st, "body:"), env)
        i += 1

def setup_globals(m: IrMod, body: list[Node]) -> Env:
    names: list[str] = []
    hnames: list[str] = []
    scan_globals(body, names, hnames)
    i: int = 0
    while i < len(names):
        nm: str = names[i]
        pty: str = mod_glob_ty(nm)
        if pty == "":
            # R49：纯 Python 模块 from-import 绑定（函数/常量/类）。
            pty = pymod_from_ty(nm)
        if pty == "" and lg_on() == 1 and nm == "dataclass":
            # R59 m4-parity：lang_gaps 的 dataclasses.dataclass 绑定类型。
            pty = lg_func_ty()
        if pty != "":
            # R45 网关：from-import native 成员的全局类型来自成员表
            #（函数 = func(...) 文本，含默认参数 `=?` 标记）。
            m.globals_n.append(nm)
            m.globals_t.append(pty)
            i += 1
            continue
        fi: int = fn_find(m, nm)
        if cls_find(nm) >= 0:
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
    i = 0
    while i < len(names):
        gi: int = gfind(m, names[i])
        if m.globals_t[gi] != "":
            env.set(names[i], m.globals_t[gi])
        i += 1
    infer_module_globals(m, body, env)
    # R48 P0：空 list 全局的洞按使用点证据细化（无证据时保持 list[unknown]）。
    refine_empty_globals(m, env, body)
    # R48 P0：模块级 try 的 except-as 绑定名：typecheck 的模块作用域里没有它
    # （handler 绑定在子作用域），stage0 global_idx 取到默认 unknown。
    i = 0
    while i < len(hnames):
        gi = gfind(m, hnames[i])
        if gi >= 0 and m.globals_t[gi] == "":
            m.globals_t[gi] = "unknown"
        i += 1
    # R71 qdebt：显式联合类型全局的 IR 声明类型按 stage0 归一成 unknown
    #（stage0 全局表里联合 = TyKind::Unknown + 成员表，IR dump 是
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
        # R62 T-COV B05：池项按字节口径 quote（bytes 项是原始字节；str 项 UTF-8
        # 字节原样）；pub = bytes 项的字节数 / str 项的码点数（stage0 IRStringLit）。
        lines.append("string #" + str(i) + " = " + quote_pool_str(m.strings[i]) + " (pub " +
                     str(pool_pub_len(m, i)) + ")")
        i += 1
    i = 0
    while i < len(CLASSES):
        cl: Cls = CLASSES[i]
        vl: str = ""
        j: int = 0
        while j < len(cl.vtable):
            vl += " f" + str(cl.vtable[j])
            j += 1
        lines.append("class c" + str(i) + " " + cl.name + " (" + str(len(cl.fields)) +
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

# R58 T-COV strict: canonical 路径 fail-closed 语义预扫（del 后读名字 / 漏 return）。
# 背景：pa canonical 全链没有 typecheck 段，stage0 在 typecheck 期拒绝的这些语义
# 错误在 pa 里会被静默降级（del 写 0 后读到 0、漏 return 返回 0）。本预扫按 stage0
# 口径（typecheck/stmt.cpp 的 DelGuard、typecheck/func.cpp 的 block_terminates）
# 在 lower 前拒绝，错误文本与 stage0 一致。

def cov_in_list(x: str, xs: list[str]) -> int:
    i: int = 0
    while i < len(xs):
        if xs[i] == x:
            return i
        i += 1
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
    # 读位置的 Name：在 deleted 集合里 -> 按 stage0 同文报错（NameError 语义）。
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
    # 绑定目标（stage0 declare 语义）：重新赋值即复活 del 名字。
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
    # stage0 stmt_delete：先 expr(target)（读检查），再只对 Name 目标登记 deleted。
    if t.kind == 'LEAF' and t.head[0:5] == 'Name(':
        nm: str = head_args(t.head)
        if cov_in_list(nm, deleted) >= 0:
            raise ValueError("name '" + nm + "' is not defined (deleted above)")
        deleted.append(nm)
        return
    cov_reads(t, deleted)

def cov_block(stmts: list[Node], deleted: list[str]) -> None:
    # stage0 DelGuard(inherit=true)：嵌套块继承可见性；出块恢复快照，但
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
    if k == 'IF' or k == 'WHILE':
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
                # `as e` 绑定只在 handler 体内可见（stage0 临时作用域）。
                d2: list[str] = cov_copy_list(deleted)
                hn: str = lab[7:len(lab) - 1]
                if len(hn) > 0:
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
        # stage0 stmt_with：先求每个 item 的 context，再 assign(as 目标) ——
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

def cov_const_truthy(n: Node) -> int:
    if n.kind != 'LEAF':
        return 0
    h: str = n.head
    if h[0:9] != 'Constant(':
        return 0
    inner: str = const_inner(h)
    if inner == 'True':
        return 1
    if inner == 'False' or inner == 'None' or len(inner) == 0:
        return 0
    c0: str = inner[0]
    if c0 == chr(34) or c0 == chr(39) or c0 == 'b':
        return 0
    if inner.find('u64') >= 0 or inner[0:4] == 'big ':
        return 0
    if inner.find('.') >= 0 or inner.find('e') >= 0:
        fv: float = float(inner)
        if fv != 0.0:
            return 1
        return 0
    iv: int = int(inner)
    if iv != 0:
        return 1
    return 0

def cov_break_node(n: Node) -> int:
    if n.kind == 'LEAF':
        if n.head == 'Break':
            return 1
        return 0
    if n.kind == 'WHILE' or n.kind == 'FOR':
        return 0
    if n.kind == 'FUNCDEF' or n.kind == 'CLASSDEF' or n.kind == 'LAMBDA':
        return 0
    i: int = 0
    while i < len(n.groups):
        j: int = 0
        while j < len(n.groups[i].kids):
            if cov_break_node(n.groups[i].kids[j]) == 1:
                return 1
            j += 1
        i += 1
    return 0

def cov_break_block(stmts: list[Node]) -> int:
    i: int = 0
    while i < len(stmts):
        if cov_break_node(stmts[i]) == 1:
            return 1
        i += 1
    return 0

def cov_term_node(n: Node) -> int:
    k: str = n.kind
    if k == 'BIN':
        if n.head == 'Return' or n.head == 'Raise':
            return 1
        return 0
    if k == 'IF':
        orelse: list[Node] = maybe_grp(n, 'orelse:')
        if len(orelse) == 0:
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
        if cov_const_truthy(conds[0]) == 0:
            return 0
        if cov_break_block(grp(n, 'body:')) == 1:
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
            if lab[0:7] == 'except ' and lab != 'finally:':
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

def cov_hard_node(n: Node) -> int:
    if n.kind == 'TRY' or n.kind == 'MATCH' or n.kind == 'FOR':
        return 1
    if n.kind == 'FUNCDEF' or n.kind == 'CLASSDEF' or n.kind == 'LAMBDA':
        return 0
    i: int = 0
    while i < len(n.groups):
        j: int = 0
        while j < len(n.groups[i].kids):
            if cov_hard_node(n.groups[i].kids[j]) == 1:
                return 1
            j += 1
        i += 1
    return 0

def cov_hard_block(stmts: list[Node]) -> int:
    i: int = 0
    while i < len(stmts):
        if cov_hard_node(stmts[i]) == 1:
            return 1
        i += 1
    return 0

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

def cov_stub_block(stmts: list[Node]) -> int:
    i: int = 0
    while i < len(stmts):
        s: Node = stmts[i]
        if s.kind == 'LEAF' and s.head == 'Pass':
            i += 1
        elif s.kind == 'BIN' and s.head == 'ExprStmt' and len(s.kids) == 1 and s.kids[0].kind == 'LEAF' and s.kids[0].head[0:9] == 'Constant(':
            i += 1
        else:
            return 0
    return 1

def cov_ret_skip(ann: Node) -> int:
    # 1 = 不做漏 return 检查（返回 None / 无法证明非 None 的注解）。
    if ann.kind == 'LEAF':
        h: str = ann.head
        if h[0:9] == 'Constant(':
            return 1
        if h[0:5] == 'Name(':
            nm: str = head_args(h)
            if nm == 'int' or nm == 'str' or nm == 'float' or nm == 'bool' or nm == 'big' or nm == 'u64' or nm == 'bytes':
                return 0
        return 1
    if ann.kind == 'BIN' and ann.head == 'Subscript':
        return 0
    return 1

def cov_missing_return(n: Node, body: list[Node]) -> None:
    if n.head.find(' async') >= 0:
        return
    rets: list[Node] = maybe_grp(n, 'returns:')
    if len(rets) != 1:
        return
    if cov_ret_skip(rets[0]) == 1:
        return
    if cov_has_yield_block(body) == 1:
        return
    if cov_hard_block(body) == 1:
        return
    if cov_stub_block(body) == 1:
        return
    if cov_term_block(body) == 1:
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
    if mod.kind != "SEQ" or mod.head != "Module":
        unsup("module AST shape")
    # R58 T-COV strict：stage0 typecheck 期拒绝的语义错误在 canonical 路径
    # （无 typecheck 段）会静默降级；lower 前按 stage0 口径 fail-closed。
    cov_precheck_module(mod)
    m: IrMod = IrMod(srcpath)
    body: list[Node] = mod.kids
    # R59 m4-parity：lang_gaps 触发判定必须在 prescan（dc_expand 消解 dataclasses
    # import）与 mod_scan（绑定全局）之前。
    lg_setup(body, srcpath)
    cls_clear()
    empty_glob_reset()
    mod_native_reset()
    pymod_reset()
    natcls_reset()
    mod_scan_imports(body)
    pymod_scan_imports(body, srcpath)
    prescan_classes(m, body)
    precompute_funcs(m, body)
    # R57 T-COV covinf：缺注解形参/返回的窄推断（调用点证据 + return 表达式）。
    # 放在 globals 定型前：函数签名先定稿，模块全局的调用返回类型才可见。
    infer_missing_annot(m, body)
    # R56 covunk：裸 list 注解的形参/返回洞按 stage0 fill_holes 口径填充
    # （无裸 list 注解的文件零成本直接返回）。
    fill_bare_list_holes(m, body)
    # R61 B01：容器类型洞的使用点回填（形参先于局部：局部填充分支要用被调函数
    # 定稿后的形参类型做「调用点期望类型」证据）。
    gty_lh: Env = Env()
    inf_globals_narrow(m, body, gty_lh)
    infer_param_use_holes(m, gty_lh)
    infer_local_holes(m, body, gty_lh)
    while len(m.globals_n) > 0:
        m.globals_n.pop()
    while len(m.globals_t) > 0:
        m.globals_t.pop()
    # R60：调用点返回类型快照同步 + 生成器元素类型 refine（必须在所有形参/返回
    # 洞填充之后、infer_validate 之前定稿）。
    gen_finalize_y(m)
    # R57：推断收尾 fail-closed（仍缺注解/类型面不支持的函数在此拒绝）。
    infer_validate(m)
    env: Env = setup_globals(m, body)
    # R62 T-COV B18：全局/类字段的 AugAssign 槽加宽先于任何 lowering（stage0 的
    # typecheck 在全量 lower 之前把槽定稿）。
    aug_prescan_module(m, body)
    f0: IrFn = IrFn(0, "__pa_main", IR_INT)
    m.funcs.append(f0)
    fn_new_block(f0, "entry")
    fn_switch(f0, 0)
    f0.fn_mark = fn_alloc(f0)  # fn_mark（入口水位 mark 的 vreg %0）
    # R59 m4-parity：lang_gaps 运行期门控（stage0 lower.cpp：入口模块体首发，
    # 早于 __name__/__file__ 与任何用户代码/import）。
    if lg_on() == 1:
        e_call_rt_void(m, f0, "pa_lang_gaps_enable", [])
    gi_name: int = gadd(m, "__name__", IR_STR)
    store_global(m, f0, gi_name, e_const_str(m, f0, intern_str(m, "__main__")))
    gi_file: int = gadd(m, "__file__", IR_STR)
    store_global(m, f0, gi_file, e_const_str(m, f0, intern_str(m, srcpath)))
    gen_stmts(m, f0, env, body)
    if not fn_term(f0):
        retv: int = e_const_int(m, f0, 0)
        if f0.rc_pushes > 0 and f0.fn_mark >= 0:
            rc_cleanup(m, f0, f0.fn_mark)
            f0.fn_mark_used = 1
        # stage0 emit_return（is_entry 分支）：先 release_slots（模块级 except-as
        # 的 shadow 槽是堆类型，出口要 load/dec/清零），再 vt_shutdown/全局释放。
        record_early_site(m, f0)
        release_heap_slots(m, f0)
        e_call_rt_void(m, f0, "pa_vt_shutdown", [])
        release_globals(m, f0)
        e_call_rt_void(m, f0, "pa_gc_shutdown", [])
        e_call_rt_void(m, f0, "pa_rc_shutdown", [])
        e_return(m, f0, retv)
    if f0.fn_mark_used == 1:
        # __pa_main 的入口 mark 行号为 0（IR dump 里 `; int` 不带 @N）。
        r1: Rec = Rec()
        r1.op = "call.rt"
        r1.text = vs(f0.fn_mark) + " = call.rt pa_rc_mark()"
        r1.dst = f0.fn_mark
        r1.typ = IR_INT
        r1.line = 0
        f0.blocks[0].insts.insert(0, r1)
    # R39 G10：big 字面量池（IR dump 不含）供 asm canonical 路径取用。
    while len(BIG_POOL) > 0:
        BIG_POOL.pop()
    i = 0
    while i < len(m.bigs):
        BIG_POOL.append(m.bigs[i])
        i += 1
    # R50：每函数 has_handlers（IR dump 不含）供 asm 的 regalloc hazard 判据取用。
    while len(HANDLER_POOL) > 0:
        HANDLER_POOL.pop()
    i = 0
    while i < len(m.funcs):
        HANDLER_POOL.append(m.funcs[i].has_handlers)
        i += 1
    # R57 T-OPT：每函数真实 vreg 尺寸（IR dump 不含；C++ vreg_ty.size() 口径）
    # 供 --opt=* 的新 vreg 编号取用。
    while len(VREG_POOL) > 0:
        VREG_POOL.pop()
    i = 0
    while i < len(m.funcs):
        VREG_POOL.append(m.funcs[i].nv)
        i += 1
    # R57c T-OPT：字符串池 is_bytes 标志（IR dump 不打印；rc_immortal 的
    # char_tab_const 判据要；与 VREG_POOL 同机制进程内交接）。
    while len(STRBYTES_POOL) > 0:
        STRBYTES_POOL.pop()
    i = 0
    while i < len(m.str_bytes):
        STRBYTES_POOL.append(m.str_bytes[i])
        i += 1
    # R61 M2：每函数闭包形态（C++ env_slot / cells 非空；IR dump 不含），供 --opt=* 的
    # inline can_inline 与 rewrite_direct_calls 判据取用（与 VREG_POOL 同机制交接）。
    while len(ENV_SLOT_POOL) > 0:
        ENV_SLOT_POOL.pop()
    i = 0
    while i < len(m.funcs):
        ENV_SLOT_POOL.append(m.funcs[i].env_slot)
        i += 1
    while len(CELL_FLAG_POOL) > 0:
        CELL_FLAG_POOL.pop()
    i = 0
    while i < len(m.funcs):
        cf: int = 0
        if len(m.funcs[i].cell_names) > 0:
            cf = 1
        CELL_FLAG_POOL.append(cf)
        i += 1
    # R57 T-COV async：生成器/协程元数据（IR dump 不含）供 asm 的 gen 帧发射取用。
    while len(GEN_META_POOL) > 0:
        GEN_META_POOL.pop()
    i = 0
    while i < len(m.gen_meta):
        GEN_META_POOL.append(m.gen_meta[i])
        i += 1
    while len(GEN_FUNC_POOL) > 0:
        GEN_FUNC_POOL.pop()
    i = 0
    while i < len(m.funcs):
        GEN_FUNC_POOL.append(0)
        i += 1
    i = 0
    while i < len(m.gen_meta):
        gparts: list[str] = m.gen_meta[i].split("|")
        grf: int = int(gparts[1])
        if grf >= 0 and grf < len(GEN_FUNC_POOL):
            GEN_FUNC_POOL[grf] = 1
        # R60：创建包装（resume+1）的槽表是从 resume 抄来的但 slot_owned 为空
        #（stage0 cw->slot_owned 未拷贝）→ GC 帧记录/槽扫描必须跳过。
        if grf + 1 >= 0 and grf + 1 < len(GEN_FUNC_POOL):
            GEN_FUNC_POOL[grf + 1] = 2
        i += 1
    # R61 M2：-O2 lowering 后置精化（stage0 finalize_borrow_slots 的
    # str_iadd_refine；R62 追加 borrow_opt 移植；list_suffix/join_own 仍未移植）。
    # stage0 只对「可挂起函数之外」的函数跑该遍（gen.cpp 的 resume 体只做
    # release_slots），这里按 is_coro==0 同口径；入口 __pa_main 也跑。
    if lower_opt_level() >= 2:
        i = 0
        while i < len(m.funcs):
            if m.funcs[i].is_coro == 0:
                str_iadd_refine_fn(m.funcs[i])
            i += 1
        # R62 M2：borrow.cpp 只读借用槽细化（同 stage0 finalize_borrow_slots 的
        # 位置：str_iadd 之后；删 store 形状 inc/old-load/dec 与出口 load/dec，
        # 保留清零 store；PARAM 根之外的候选 fail-closed，见 lower_borrow.py 头注释）。
        i = 0
        while i < len(m.funcs):
            borrow_readonly_slots_fn(m.funcs[i])
            i += 1
    # R55 cover2：零开销 finally 早退的 fin.early 块挪到函数末尾并重编块下标。
    # 注意：stage0 只在 compile_function_body 里重排，入口 __pa_main **不重排**
    # （lower.cpp run() 没有 relocate 调用）→ 模块级 try/finally 的块留在原位。
    # stage0 fixup_early_releases：在 borrow 遍之后、块重排之前给早退出口补齐
    # 槽释放（compile_function_body 的收尾顺序同口径）。
    fixup_early_releases(m)
    i = 1
    while i < len(m.funcs):
        ir_relocate_early_fin(m.funcs[i])
        i += 1
    # R69 qdebt：stage0 lower_module 收尾的无条件 devirt（call -> call.direct）。
    devirt_irmod(m)
    # R63 M4 RA：采集每函数基础槽的 slot_owned 静态标记（见 lower_ir.lower_owned_pool_fill）。
    lower_owned_pool_fill(m)
    # R68 M4：采集每函数基础槽 slot_unknown 与基础 vreg maybe-pointer 历史位
    #（帧记录 scan 清单 / 临时区扫描位图的 stage0 进程内元数据，见 lower_base_a）。
    lower_meta_pools_fill(m)
    # R68 IR 内存交接：本次 IrMod 存池（替旧值）；交接+.ir 不落盘时跳过 dump_ir 文本装配。
    while len(LOWER_IRMOD_POOL) > 0:
        LOWER_IRMOD_POOL.pop()
    LOWER_IRMOD_POOL.append(m)
    if LOWER_HANDOFF_SKIP[0] == 1:
        return ""
    return dump_ir(m)

def lower_source_text(src: str, srcpath: str) -> str:
    mod: Node = parse_source(src)
    return lower_module_ir(mod, srcpath)

def lower_file_ir(path: str) -> str:
    return lower_source_text(read_source(path), path)

# ── R68 IR 内存交接（路线 B，docs/arch/156-r67-ir-handoff.md §5.1）──────────────
# lower_module_ir 尾把本次 IrMod 存进本池，canonical 路径的 asm 侧用 irf_from_lower 直构
# Module（跳过 IR 文本解析）。与 BIG_POOL 同机制（每次替旧值，batch 多文件不泄漏）；
# 默认路径（交接关）dump_ir/返回值逐字节不变，仅多存一个池引用。
# 注：本段是 lower.py 的行序切片（文件首行不是顶层边界），池声明放文件尾（顶层）。
LOWER_IRMOD_POOL: list[IrMod] = []
LOWER_HANDOFF_SKIP: list[int] = [0]

def lower_irmod_pool() -> IrMod:
    return LOWER_IRMOD_POOL[0]

def lower_handoff_set(v: int) -> None:
    # 1 = 交接且 .ir 不落盘：lower_module_ir 跳 dump_ir 文本装配（省 29MB join），返回空串。
    LOWER_HANDOFF_SKIP[0] = v
