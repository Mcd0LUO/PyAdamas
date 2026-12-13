# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_stmt_a.py —— selfhost/lower_stmt.py 尾段（R60 行限再切，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_stmt.py → lower_stmt_a.py → lower_stmt_z.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

def rc_mark_emit(m: IrMod, f: IrFn) -> list[int]:
    # rc_mark_at：在当前块尾发 `%m = call.rt pa_rc_mark()`，记下 (vreg, block, pos)
    # 供循环水位「完全无临时堆值时整条删除」用（vreg 编号空洞保留）。
    v: int = fn_alloc(f)
    b: int = f.cur
    r: Rec = Rec()
    r.op = "call.rt"
    r.text = vs(v) + " = call.rt pa_rc_mark()"
    r.dst = v
    r.typ = IR_INT
    r.line = m.cur_line
    f.blocks[b].insts.append(r)
    return [v, b, len(f.blocks[b].insts) - 1]

def rc_mark_erase(f: IrFn, info: list[int]) -> None:
    v: int = info[0]
    b: int = info[1]
    p: int = info[2]
    insts: list[Rec] = f.blocks[b].insts
    if p >= 0 and p < len(insts):
        if insts[p].op == "call.rt" and insts[p].dst == v:
            insts.pop(p)
    target: str = "_ = call.rt pa_rc_cleanup(" + vs(v) + ")"
    bi: int = 0
    while bi < len(f.blocks):
        src: list[Rec] = f.blocks[bi].insts
        dst: list[Rec] = []
        ii: int = 0
        while ii < len(src):
            if src[ii].op == "call.rt" and src[ii].text == target:
                ii += 1
                continue
            dst.append(src[ii])
            ii += 1
        f.blocks[bi].insts = dst
        bi += 1

def gen_while(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # R49 P0：while i < N: xs.append(v); i += 1 的批量填充惯用法（stage0
    # lower_append_fill_idiom 同口径）。匹配失败无副作用，退回通用 while 降级。
    if lower_append_fill_idiom(m, f, env, n) == 1:
        return
    # R56 covmod：while i<N: dst.append(src[i]); i+=1 → pa_list_copy_range
    #（stage0 lower_copy_range_while_idiom；匹配失败退回通用 while）。
    if lower_copy_range_while_idiom(m, f, env, n) == 1:
        return
    cond: int = fn_new_block(f, "while.cond")
    body: int = fn_new_block(f, "while.body")
    end: int = fn_new_block(f, "while.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if len(og) > 0:
        orelse = fn_new_block(f, "while.else")
    # 循环水位 mark（stage0 lower_while）：body 入口 + orelse/end 各一次 cleanup；
    # 条件与循环体都不产生临时堆值时整条脚手架删除（只留 vreg 空洞）。
    loop_mark: list[int] = coro_loop_mark_emit(m, f)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    m.cur_line = n.line
    pushes_before_cond: int = f.rc_pushes
    c: int = gen_expr(m, f, env, grp(n, "cond:")[0])
    cty: str = expr_type(m, env, grp(n, "cond:")[0])
    c = truth_val(m, f, env, c, cty)
    e_branch(m, f, c, body, orelse)
    fn_switch(f, body)
    coro_loop_clean(m, f, loop_mark)
    f.loops_end.append(end)
    f.loops_cont.append(cond)
    f.loops_ck.append(len(f.ck_kind))
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    f.loops_ck.pop()
    if not fn_term(f):
        e_jump(m, f, cond)
    fn_switch(f, orelse)
    coro_loop_clean(m, f, loop_mark)
    if len(og) > 0:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    coro_loop_done(m, f, loop_mark, pushes_before_cond)
def const_int_node(n: Node) -> int:
    if n.kind == "LEAF" and n.head[0:9] == "Constant(":
        inner: str = const_inner(n.head)
        if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
            unsup("expected int constant")
        if inner.find(".") >= 0 or inner.find("big") >= 0 or inner.find("u64") >= 0 or inner.find("e") >= 0:
            unsup("expected int constant")
        return int(inner)
    if n.kind == "BIN" and n.head == "UnaryOp(-)":
        return -const_int_node(n.kids[0])
    unsup("expected int constant")
    return 0

def range_call_args(n: Node) -> list[Node]:
    if n.kind != "CALL":
        unsup("for 迭代源（只支持 range）")
    fk: list[Node] = grp(n, "func:")
    if len(fk) != 1:
        unsup("range call shape")
    if fk[0].kind != "LEAF" or fk[0].head != "Name(range)":
        unsup("for 迭代源（只支持 range）")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 3:
        unsup("range() 参数个数（只支持 1~3）")
    if len(n.groups) > 2:
        unsup("range() keyword 参数")
    return args

def gen_for(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    tg: Node = grp(n, "target:")[0]
    iter_n: Node = grp(n, "iter:")[0]
    if for_target_ok(tg) == 0:
        unsup("non-name for target")
    is_range: int = 0
    if iter_n.kind == "CALL":
        rfk: list[Node] = grp(iter_n, "func:")
        if len(rfk) == 1 and rfk[0].kind == "LEAF" and rfk[0].head == "Name(range)":
            # 海象或局部赋值可以遮蔽 range；这时迭代实际调用结果。
            if builtin_name_free(m, f, "range") == 1:
                is_range = 1
    if is_range == 0:
        # R60：enumerate/zip 快路径（stage0 for 源特例：计数循环不物化）。
        if for_pair_fast(m, f, env, n, tg, iter_n) == 1:
            return
        ity: str = expr_type(m, env, iter_n)
        # R59 T-COV B08：生成器迭代（stage0 lower_for_seq 的 Generator 分支：
        # 迭代源求值 + 循环期持有一份引用后走 lower_for_gen 的流式取值）。
        if generator_elem_ty(ity) != "":
            gen_for_generator(m, f, env, n, tg, iter_n, ity)
            return
        if ty_is_range_ty(ity) == 1:
            # R60：range 对象作迭代源（stage0 lower_for_range_obj，动态步长）。
            gen_for_range_obj(m, f, env, n, tg, iter_n)
            return
        # R38 heapval：序列迭代（list[...] / str）统一走 index 循环
        # （stage0 lower_for_seq）。元素是堆值（str/类/list/dict/tuple）时
        # 循环变量按借用 rc_inc 一次再覆盖旧值 —— 与 list[str] 同口径。
        if ty_is_list_ty(ity) == 1:
            # R62 T-COV B05：container_elem_ty2 增补原生类元素（list[pathlib.Path]；
            # R62 B18 邻段迁移时退回旧 helper，本轨恢复）。
            if container_elem_ty2(ity) == "":
                # R56 covunk：list[unknown] 迭代（元素域是洞，stage0 循环变量 unknown）。
                if list_inner_ty(ity) == "unknown":
                    gen_for_seq(m, f, env, n, tg, iter_n, 0)
                    return
                unsup("for element type " + ity)
            gen_for_seq(m, f, env, n, tg, iter_n, 0)
            return
        if ity == IR_STR:
            gen_for_seq(m, f, env, n, tg, iter_n, 1)
            return
        if ity == IR_FILE:
            gen_for_file(m, f, env, n, tg, iter_n)
            return
        if ty_is_dict_ty(ity) == 1:
            gen_for_dict(m, f, env, n, tg, iter_n)
            return
        if ty_is_set_ty(ity) == 1:
            gen_for_set(m, f, env, n, tg, iter_n)
            return
        if ity == "bytes":
            # stage0：bytes 迭代先物化成 list[int]（BytesToList）再走 list 路径。
            gen_for_seq(m, f, env, n, tg, iter_n, 2)
            return
        if ity == "collections.deque":
            # R60 B04：deque 迭代先 pa_deque_to_list 物化（stage0 lower_for_seq）。
            gen_for_seq(m, f, env, n, tg, iter_n, 4)
            return
        if ty_is_tuple_ty(ity) == 1:
            # stage0：定长 tuple 迭代按下标取；元素类型不同时 stage0 推 unknown
            # （本子集不建模 unknown 循环变量）→ 只支持同构 tuple，异构 fail-closed。
            gen_for_seq(m, f, env, n, tg, iter_n, 3)
            return
        if ty_is_cls(ity) == 1 or pymodcls_is_ty(ity) == 1:
            # R50：用户类/模块类的经典迭代器协议（stage0 lower_for_seq 的
            # TyKind::Class 分支）：先调 __iter__，返回含 __next__ 的类实例时
            # 每轮在 handler 保护区里调 __next__（老 setjmp 路径）。
            gen_for_iter_proto(m, f, env, n, tg, iter_n, ity)
            return
        if ity == "unknown":
            # R52 cover1：unknown 可迭代源 → AnyIterList 物化 + list[unknown]
            # index 循环（stage0 lower_for_seq 的 Unknown 分支）。
            gen_for_any_iter(m, f, env, n, tg)
            return
        unsup("for iterable type " + ity)
    # R60：range 源分派（常量步长/动态步长/range 对象；体见 lower_for_cls）。
    gen_for_range_call(m, f, env, n, tg, iter_n)
# ── R50：用户类/模块类经典迭代器协议（stage0 gen_for.cpp lower_for_iter_class）──
def cls_ret_scan(stmts: list[Node], self_nm: str) -> int:
    # -1 = 出现非 self 的 return（不可推断）；0 = 没有任何 return；1 = 全部 return self。
    res: int = 0
    i: int = 0
    while i < len(stmts):
        sn: Node = stmts[i]
        k: str = sn.kind
        r2: int = 0
        if k == "BIN" and sn.head == "Return":
            if len(sn.kids) != 1:
                return -1
            e0: Node = sn.kids[0]
            if e0.kind != "LEAF" or e0.head != "Name(" + self_nm + ")":
                return -1
            res = 1
        elif k == "IF":
            j: int = 0
            while j < len(sn.groups):
                if sn.groups[j].label != "branch(test):":
                    r2 = cls_ret_scan(sn.groups[j].kids, self_nm)
                    if r2 < 0:
                        return -1
                    if r2 == 1:
                        res = 1
                j += 1
        elif k == "WHILE" or k == "FOR":
            r2 = cls_ret_scan(maybe_grp(sn, "body:"), self_nm)
            if r2 < 0:
                return -1
            if r2 == 1:
                res = 1
            r2 = cls_ret_scan(maybe_grp(sn, "orelse:"), self_nm)
            if r2 < 0:
                return -1
            if r2 == 1:
                res = 1
        elif k == "TRY":
            r2 = cls_ret_scan(grp(sn, "body:"), self_nm)
            if r2 < 0:
                return -1
            if r2 == 1:
                res = 1
            j = 0
            while j < len(sn.groups):
                labw: str = sn.groups[j].label
                if labw[0:7] == "except " or labw == "finally:":
                    r2 = cls_ret_scan(sn.groups[j].kids, self_nm)
                    if r2 < 0:
                        return -1
                    if r2 == 1:
                        res = 1
                j += 1
            r2 = cls_ret_scan(sn.elsebody, self_nm)
            if r2 < 0:
                return -1
            if r2 == 1:
                res = 1
        elif k == "WITH":
            r2 = cls_ret_scan(maybe_grp(sn, "body:"), self_nm)
            if r2 < 0:
                return -1
            if r2 == 1:
                res = 1
        i += 1
    return res

def cls_method_ret_inferred(ci: Cls, mi: int) -> str:
    # 未注解方法的返回类型推断（stage0 typecheck join(rets) 的最小子集）：
    # 只认「方法体所有 return 都是 self」→ 类自身；其余 fail-closed（返回 ""）。
    ret: str = ci.method_rets[mi]
    # 用户类方法的无注解返回在 ret_ty 里是 None（不是 ""）：先按 None 走推断；
    # 真返回 None 的方法扫描不到 self return，原样返回 None。
    if ret != "" and ret != IR_NONE:
        return ret
    self_nm: str = "self"
    if len(ci.method_pnames[mi]) > 0:
        self_nm = ci.method_pnames[mi][0]
    if cls_ret_scan(grp(ci.method_defs[mi], "body:"), self_nm) == 1:
        return ci.name
    return ret

def iter_m_nparams(ity: str, name: str) -> int:
    # 方法除 self 外的显式形参数（未建模返回 -1）。
    if ty_is_cls(ity) == 1:
        ci: int = cls_find(ity)
        mi: int = cls_method_find(CLASSES[ci], name)
        if mi < 0:
            return -1
        return len(CLASSES[ci].method_ptys[mi]) - 1
    pci: int = pymodcls_by_ty(ity)
    if pci < 0:
        return -1
    row: int = pymodcls_method_row(pci, name)
    if row < 0:
        return -1
    return len(PM_M_PTYS[row])

def iter_m_total(ity: str, name: str, nparams: int) -> int:
    # 方法可当迭代器协议用（stage0 dunder_call / lower_for_iter_class 判据）：
    # 普通方法、槽可用、返回类型已建模、除 self 外无位置形参。
    if ty_is_cls(ity) == 1:
        ci: int = cls_find(ity)
        if ci < 0:
            return 0
        mi: int = cls_method_find(CLASSES[ci], name)
        if mi < 0:
            return 0
        if len(CLASSES[ci].method_ptys[mi]) != nparams + 1:
            return 0
        if cls_method_ret_inferred(CLASSES[ci], mi) == "":
            return 0
        return 1
    pci: int = pymodcls_by_ty(ity)
    if pci < 0:
        return 0
    row: int = pymodcls_method_row(pci, name)
    if row < 0:
        return 0
    if PM_M_KIND[row] != 0:
        return 0
    if len(PM_M_PTYS[row]) != nparams:
        return 0
    if PM_M_RET[row] == "":
        return 0
    return 1

def iter_m_ret(ity: str, name: str) -> str:
    if ty_is_cls(ity) == 1:
        ci: int = cls_find(ity)
        mi: int = cls_method_find(CLASSES[ci], name)
        return cls_method_ret_inferred(CLASSES[ci], mi)
    pci: int = pymodcls_by_ty(ity)
    row: int = pymodcls_method_row(pci, name)
    return PM_M_RET[row]
def iter_ann_ret(ity: str, name: str) -> str:
    # __iter__ 的**原始注解**返回类型（hoist 全局推断口径；不做推断）。
    if ty_is_cls(ity) == 1:
        ci: int = cls_find(ity)
        mi: int = cls_method_find(CLASSES[ci], name)
        return CLASSES[ci].method_rets[mi]
    pci: int = pymodcls_by_ty(ity)
    row: int = pymodcls_method_row(pci, name)
    return PM_M_RET_ANN[row]


def iter_m_slot(ity: str, name: str) -> int:
    if ty_is_cls(ity) == 1:
        ci: int = cls_find(ity)
        mi: int = cls_method_find(CLASSES[ci], name)
        return CLASSES[ci].method_slots[mi]
    pci: int = pymodcls_by_ty(ity)
    row: int = pymodcls_method_row(pci, name)
    return PM_M_SLOT[row]
