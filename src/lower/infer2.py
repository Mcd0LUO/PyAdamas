# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_infer2.py —— R61 B01 新增段：容器类型洞的使用点回填
# （lower_infer.py 窄推断的补充段；lower_module_ir 在 fill_bare_list_holes 之后、
# gen_finalize_y/infer_validate 之前调用 infer_param_use_holes/infer_local_holes）。
# 顺序契约：lower_infer.py → lower_infer2.py → lower_for_cls.py（各 harness 用显式
# 文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


def infer_validate(m: IrMod) -> None:
    # 推断收尾后的 fail-closed 检查：仍为 "" 的缺注解或不可支持类型一律拒绝
    # （错误文本沿用既有桶口径，便于 corpus 工具归因）。
    # R80：洞填充可能覆盖 async 函数的返回外壳，先补回 coroutine[...]/asyncgen[...]。
    async_retype_rets(m)
    fi: int = 0
    while fi < len(m.fn_nodes):
        node: Node = m.fn_nodes[fi]
        nm: str = m.fn_names[fi]
        pn: list[str] = abi_param_names(node)
        pt: list[str] = m.fn_params[fi]
        k: int = 0
        while k < len(pn) and k < len(pt):
            if pt[k] == "":
                unsup("cannot infer parameter type of " + nm + "." + pn[k])
            # R59 T-COV cov-unk：推断出的 unknown / func(...) 允许进入 lower；
            # 其余不可支持类型仍 fail-closed。

            if sup_ty_final(pt[k]) == 0:
                unsup("non-int parameter type " + pt[k])
            k += 1
        if m.fn_rets[fi] == "":
            unsup("cannot infer return type of " + nm)
        # R59 T-COV B08：生成器函数 fn_rets 是 generator[元素类型]（与协程同占
        # 双函数槽，fn_async 也置 1；先按 fn_gen 分流校验）。
        if fi < len(m.fn_gen) and m.fn_gen[fi] == 1:
            gie: str = gen_decl_elem_ty(m.fn_rets[fi])
            if gie == "":
                gen_unsup("generator element type")
            if sup_ty_final(gie) == 0:
                gen_unsup("generator element type " + gie)
            fi += 1
            continue
        # R57 T-COV async：协程函数的 fn_rets 是 coroutine[元素类型]；校验元素
        # 类型面（fail-closed 文本沿用 async function 归桶）。
        if fi < len(m.fn_async) and m.fn_async[fi] == 1:
            # R80 asyncgen：fn_rets 是 asyncgen[Y]，校验元素类型面（unknown 放行）。
            if ty_is_asyncgen(m.fn_rets[fi]) == 1:
                agie: str = asyncgen_inner(m.fn_rets[fi])
                if agie == "":
                    async_unsup()
                if agie != "unknown" and sup_ty_final(agie) == 0:
                    async_unsup()
                fi += 1
                continue
            inner: str = coroutine_inner(m.fn_rets[fi])
            if inner == "":
                async_unsup()
            if sup_ty_final(inner) == 0:
                async_unsup()
            fi += 1
            continue
        if sup_ty_final(m.fn_rets[fi]) == 0:
            unsup("non-int return type " + m.fn_rets[fi])
        fi += 1
    ci: int = 0
    while ci < len(CLASSES):
        cl: Cls = CLASSES[ci]
        mj: int = 0
        while mj < len(cl.methods):
            mn: str = cl.methods[mj]
            pn2: list[str] = cl.method_pnames[mj]
            pt2: list[str] = cl.method_ptys[mj]
            k2: int = 0
            while k2 < len(pn2) and k2 < len(pt2):
                if k2 > 0:
                    if pt2[k2] == "":
                        unsup("cannot infer parameter type of " + cl.name + "." + mn + "." + pn2[k2])
                    if sup_ty_final(pt2[k2]) == 0:
                        unsup("annotation class member type " + pt2[k2] + " (param " + cl.name + "." + mn + "." + pn2[k2] + ")")
                k2 += 1
            if cl.method_rets[mj] == "":
                unsup("cannot infer return type of " + cl.name + "." + mn)
            # R60：生成器方法返回 generator[Y]（双函数槽；与模块级生成器同口径）。
            if cl.method_gen[mj] == 1:
                gie_m: str = gen_decl_elem_ty(cl.method_rets[mj])
                if gie_m == "":
                    gen_unsup("generator element type")
                if sup_ty_final(gie_m) == 0:
                    gen_unsup("generator element type " + gie_m)
                mj += 1
                continue
            # R59 B07：async 方法的返回类型文本是 coroutine[元素类型]；只校验
            # 元素类型面（fail-closed 文本沿用 async function 归桶）。
            if method_is_async(cl, mj) == 1:
                inner_m: str = coroutine_inner(cl.method_rets[mj])
                if inner_m == "" or async_scalar_ty(inner_m) == 0:
                    async_unsup()
                mj += 1
                continue
            if sup_ty_final(cl.method_rets[mj]) == 0:
                unsup("method return type " + cl.method_rets[mj] + " (" + cl.name + "." + mn + ")")
            mj += 1
        ci += 1
# ── R61 T-COV B01：局部空容器/裸容器注解的类型洞填充 ────────────────
# stage0 typecheck 对「x = [] / x: list = [] / d = {} / d: dict = {}」和裸容器
# 形参记元素洞，按同作用域使用点（append/insert/extend 实参、下标写、调用点
# 期望类型、返回注解期望类型、字面量元素）单类型收敛回填。lower 是注解驱动
# 的：此前裸注解停在 list[unknown]（append 直接 fail-closed）、无注解空表默认
# list[int]（元素类型不符时 append/传参 fail-closed）。本段在 lower 之前预计算
LH_FILLS: list[str] = []
LH_APPLIED: list[int] = []


def store_field_unknown(m: IrMod, f: IrFn, obj: int, off: int, v: int,
                        vty: str) -> None:
    # R61 B01：stage0 lower/impl_slots.cpp store_field 的 unknown 域分支：
    # move_fresh(v, unknown) → retain_for_store（堆源 rc_inc / unknown 源
    # rc_inc_unknown / 标量不 retain）→ 读旧值 → 写 → rc_dec_unknown 旧值。
    # 由 lower_ir.store_field 在字段类型 unknown 时调用（析构/GC 按
    # field_heap=2 注册表释放，见 asm 侧）。
    moved: int = 0
    if fresh_take(f, v) == 1:
        rc_temp_take(m, f, v)
        f.rc_pushes -= 1
        moved = 1
    if moved == 0:
        # 字段写前可能已把 float 装成 unknown，不能再按原标量跳过 retain。
        if ty_union_domain(fn_vty(f, v)) == 1 or vty == "":
            rc_inc_unknown(m, f, v)
        elif is_heap(vty) == True:
            rc_inc(m, f, v)
    oldu: int = e_field_get(m, f, obj, off, "unknown")
    e_field_set(m, f, obj, off, v)
    rc_dec_unknown(m, f, oldu)


def lh_reset() -> None:
    while len(LH_FILLS) > 0:
        LH_FILLS.pop()
    while len(LH_APPLIED) > 0:
        LH_APPLIED.pop()


def lh_set(line: int, name: str, ty: str) -> None:
    LH_FILLS.append(str(line) + "|" + name + "|" + ty)


def lh_get(line: int, name: str) -> str:
    pre: str = str(line) + "|" + name + "|"
    i: int = 0
    while i < len(LH_FILLS):
        r: str = LH_FILLS[i]
        if r[0:len(pre)] == pre:
            return r[len(pre):]
        i += 1
    return ""


def lh_shell_ok(cur: str, fill: str) -> int:
    if cur == "list[unknown]":
        if fill[0:5] == "list[":
            return 1
        return 0
    if cur == "dict[unknown, unknown]":
        if fill[0:5] == "dict[":
            return 1
        return 0
    return 0


def lh_lit_ok(kind: str, ty: str, fill: str) -> int:
    if kind == "list":
        if fill[0:5] == "list[" and ty[0:5] == "list[":
            return 1
        return 0
    if kind == "dict":
        if fill[0:5] == "dict[" and ty[0:5] == "dict[":
            return 1
        return 0
    return 0


def lh_lit_kind(n: Node) -> str:
    if n.kind == "SEQ" and n.head == "List":
        return "list"
    if n.kind == "LABELED" and n.head == "Dict":
        return "dict"
    return ""


def lh_cand_find(cands: list[list[str]], name: str) -> int:
    i: int = 0
    while i < len(cands):
        if cands[i][0] == name:
            return i
        i += 1
    return -1


def lh_cand_add(cands: list[list[str]], line: int, name: str, kind: str) -> None:
    ci: int = lh_cand_find(cands, name)
    if ci >= 0:
        cands[ci].append(str(line))
        return
    row: list[str] = []
    row.append(name)
    row.append(kind)
    row.append(str(line))
    cands.append(row)


def lh_ann_explicit_unknown(n: Node) -> int:
    # R74 P0：显式 list[object]/list[Any]/list[unknown] 的空字面量元素 unknown 是
    # stage0 typecheck 的已定型类型（不是待填洞）。只看语法形态，避免候选收集阶段
    # 提前解码注解（dict[...] 的 Tuple 子节点会让 ann_ty fail-closed）。
    if n.kind == "BIN" and n.head == "Subscript" and len(n.kids) == 2:
        a: Node = n.kids[1]
        if a.kind == "LEAF" and a.head[0:5] == "Name(":
            nm: str = head_args(a.head)
            if nm == "object" or nm == "Any" or nm == "unknown":
                return 1
    return 0


def lh_collect_cands(stmts: list[Node], cands: list[list[str]]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED" and (st.head == "AnnAssign" or st.head == "Assign"):
            tg: list[Node] = maybe_grp(st, "target:")
            vg: list[Node] = maybe_grp(st, "value:")
            if len(tg) == 1 and len(vg) == 1 and tg[0].kind == "LEAF" and tg[0].head[0:5] == "Name(":
                lk: str = lh_lit_kind(vg[0])
                if lk != "":
                    # R74 模块链：**显式**容器注解（list[unknown]/dict[unknown, unknown]）
                    # 是 stage0 的 t_unknown() 全局单例（fill_hole 显式跳过），不能按使用点
                    # 证据回填；只有裸 `list`/`dict` 注解（fresh_hole）或无注解的空字面量
                    # 才是可回填的洞。此前把 struct.py 的 `vals: list[unknown] = []` 按
                    # append 证据细化成 list[bytes]，bool 追加按 bytes 元素 retain（对裸 1
                    # 做 rc_inc）→ 退出释放时 list_destroy 段错误。
                    addc: int = 0
                    if st.head == "Assign":
                        if len(vg[0].kids) == 0:
                            addc = 1
                    else:
                        ag0: list[Node] = maybe_grp(st, "annotation:")
                        if (len(ag0) == 1 and ag0[0].kind == "LEAF" and
                                ag0[0].head[0:5] == "Name("):
                            anm0: str = head_args(ag0[0].head)
                            if anm0 == "list" or anm0 == "dict":
                                addc = 1
                    if addc == 1:
                        lh_cand_add(cands, st.line, head_args(tg[0].head), lk)
        if k == "IF" or k == "WHILE" or k == "FOR" or k == "TRY" or k == "WITH":
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab == "body:" or lab == "orelse:" or lab[0:7] == "except " or lab == "finally:":
                    lh_collect_cands(st.groups[j].kids, cands)
                j += 1
            if k == "TRY":
                lh_collect_cands(st.elsebody, cands)
        i += 1


def lh_ev_list(etys: list[list[str]], bad: list[int], ci: int, ty: str) -> None:
    if ty == "" or ty == "unknown":
        bad[ci] = 1
        return
    etys[ci].append(ty)


def lh_ev_dict(ktys: list[list[str]], vtys: list[list[str]], bad: list[int],
               ci: int, kt: str, vt: str) -> None:
    if kt == "" or vt == "" or kt == "unknown" or vt == "unknown":
        bad[ci] = 1
        return
    ktys[ci].append(kt)
    vtys[ci].append(vt)


def lh_expect_add(cands: list[list[str]], etys: list[list[str]],
                  ktys: list[list[str]], vtys: list[list[str]],
                  bad: list[int], ci: int, pty: str) -> None:
    if pty == "" or pty == "unknown":
        return
    if cands[ci][1] == "list":
        if pty[0:5] == "list[":
            e: str = container_elem_ty(pty)
            if e != "" and e != "unknown":
                etys[ci].append(e)
        return
    if ty_is_dict_ty(pty) == 1:
        kt: str = dict_key_ty(pty)
        vt: str = dict_val_ty(pty)
        if kt != "" and vt != "" and kt != "unknown" and vt != "unknown":
            ktys[ci].append(kt)
            vtys[ci].append(vt)


def lh_call_expect(m: IrMod, env: Env, n: Node, f0: Node, args: list[Node],
                   cands: list[list[str]], etys: list[list[str]],
                   ktys: list[list[str]], vtys: list[list[str]],
                   bad: list[int]) -> None:
    if f0.kind == "LEAF" and f0.head[0:5] == "Name(":
        cnm: str = head_args(f0.head)
        fi: int = fn_find(m, cnm)
        if fi > 0 and fn_name_count(m, cnm) == 1:
            pt0: list[str] = m.fn_params[fi - 1]
            k0: int = 0
            while k0 < len(args) and k0 < len(pt0):
                an0: Node = args[k0]
                if an0.kind == "LEAF" and an0.head[0:5] == "Name(":
                    ci0: int = lh_cand_find(cands, head_args(an0.head))
                    if ci0 >= 0:
                        lh_expect_add(cands, etys, ktys, vtys, bad, ci0, pt0[k0])
                k0 += 1
        return
    if f0.kind == "BIN" and f0.head[0:11] == "Attribute(." and len(f0.kids) == 1:
        bt: str = inf_ty_safe(m, env, f0.kids[0])
        ci1: int = cls_find(bt)
        if ci1 < 0:
            return
        mn: str = f0.head[11:len(f0.head) - 1]
        cl: Cls = CLASSES[ci1]
        mj: int = 0
        while mj < len(cl.methods):
            if cl.methods[mj] == mn:
                pt1: list[str] = cl.method_ptys[mj]
                k1: int = 1
                while k1 < len(args) + 1 and k1 < len(pt1):
                    an1: Node = args[k1 - 1]
                    if an1.kind == "LEAF" and an1.head[0:5] == "Name(":
                        ci2: int = lh_cand_find(cands, head_args(an1.head))
                        if ci2 >= 0:
                            lh_expect_add(cands, etys, ktys, vtys, bad, ci2, pt1[k1])
                    k1 += 1
                return
            mj += 1


def lh_lit_ev(m: IrMod, env: Env, v: Node, cands: list[list[str]],
              etys: list[list[str]], ktys: list[list[str]],
              vtys: list[list[str]], bad: list[int], ci: int) -> None:
    if cands[ci][1] == "list":
        if v.kind == "SEQ" and v.head == "List":
            i: int = 0
            while i < len(v.kids):
                lh_ev_list(etys, bad, ci, inf_ty_safe(m, env, v.kids[i]))
                i += 1
        return
    if v.kind == "LABELED" and v.head == "Dict":
        gi: int = 0
        while gi < len(v.groups):
            if v.groups[gi].label == "key:":
                kn: Node = v.groups[gi].kids[0]
                gi += 1
                vn: Node = v.groups[gi].kids[0]
                lh_ev_dict(ktys, vtys, bad, ci, inf_ty_safe(m, env, kn),
                           inf_ty_safe(m, env, vn))
                gi += 1
                continue
            gi += 1


def lh_scan_node(m: IrMod, env: Env, n: Node, cands: list[list[str]],
                 etys: list[list[str]], ktys: list[list[str]],
                 vtys: list[list[str]], bad: list[int], ret_ty: str) -> None:
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF":
        return
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        if len(fk) == 1:
            f0: Node = fk[0]
            if f0.kind == "BIN" and f0.head[0:11] == "Attribute(." and len(f0.kids) == 1:
                attr: str = f0.head[11:len(f0.head) - 1]
                b0: Node = f0.kids[0]
                if b0.kind == "LEAF" and b0.head[0:5] == "Name(":
                    ci: int = lh_cand_find(cands, head_args(b0.head))
                    if ci >= 0:
                        if cands[ci][1] == "list":
                            if attr == "append" or attr == "insert":
                                ai: int = 0
                                if attr == "insert":
                                    ai = 1
                                if len(args) <= ai:
                                    bad[ci] = 1
                                else:
                                    lh_ev_list(etys, bad, ci, inf_ty_safe(m, env, args[ai]))
                            elif attr == "extend":
                                if len(args) != 1:
                                    bad[ci] = 1
                                else:
                                    at: str = inf_ty_safe(m, env, args[0])
                                    if at[0:5] == "list[":
                                        lh_ev_list(etys, bad, ci, container_elem_ty(at))
                                    else:
                                        bad[ci] = 1
                            elif (attr == "pop" or attr == "remove" or attr == "sort" or
                                  attr == "reverse" or attr == "clear" or attr == "count" or
                                  attr == "index" or attr == "copy"):
                                pass
                            else:
                                bad[ci] = 1
                        else:
                            if (attr == "get" or attr == "keys" or attr == "values" or
                                    attr == "items" or attr == "clear" or attr == "pop" or
                                    attr == "popitem" or attr == "setdefault" or attr == "copy"):
                                pass
                            else:
                                bad[ci] = 1
            lh_call_expect(m, env, n, f0, args, cands, etys, ktys, vtys, bad)
    if n.kind == "LABELED" and n.head == "Assign":
        tg: list[Node] = maybe_grp(n, "target:")
        vg: list[Node] = maybe_grp(n, "value:")
        if (len(tg) == 1 and len(vg) == 1 and tg[0].kind == "BIN" and
                tg[0].head == "Subscript" and len(tg[0].kids) == 2):
            b1: Node = tg[0].kids[0]
            if b1.kind == "LEAF" and b1.head[0:5] == "Name(":
                ci3: int = lh_cand_find(cands, head_args(b1.head))
                if ci3 >= 0:
                    if cands[ci3][1] == "dict":
                        lh_ev_dict(ktys, vtys, bad, ci3,
                                   inf_ty_safe(m, env, tg[0].kids[1]),
                                   inf_ty_safe(m, env, vg[0]))
                    else:
                        lh_ev_list(etys, bad, ci3, inf_ty_safe(m, env, vg[0]))
    if n.kind == "LABELED" and n.head == "AnnAssign":
        tg2: list[Node] = maybe_grp(n, "target:")
        vg2: list[Node] = maybe_grp(n, "value:")
        if len(tg2) == 1 and len(vg2) == 1 and tg2[0].kind == "LEAF" and tg2[0].head[0:5] == "Name(":
            ci4: int = lh_cand_find(cands, head_args(tg2[0].head))
            if ci4 >= 0:
                lh_lit_ev(m, env, vg2[0], cands, etys, ktys, vtys, bad, ci4)
                an: list[Node] = maybe_grp(n, "annotation:")
                if len(an) == 1 and vg2[0].kind == "LEAF" and vg2[0].head[0:5] == "Name(":
                    aty: str = inf_ann_safe(an[0])
                    if aty != "":
                        ci5: int = lh_cand_find(cands, head_args(vg2[0].head))
                        if ci5 >= 0:
                            lh_expect_add(cands, etys, ktys, vtys, bad, ci5, aty)
        if len(tg2) == 1 and len(vg2) == 1 and vg2[0].kind == "LEAF" and vg2[0].head[0:5] == "Name(":
            ci6: int = lh_cand_find(cands, head_args(vg2[0].head))
            if ci6 >= 0:
                an2: list[Node] = maybe_grp(n, "annotation:")
                if len(an2) == 1:
                    aty2: str = inf_ann_safe(an2[0])
                    if aty2 != "":
                        lh_expect_add(cands, etys, ktys, vtys, bad, ci6, aty2)
    if n.kind == "BIN" and n.head == "Return":
        if len(n.kids) == 1 and ret_ty != "" and n.kids[0].kind == "LEAF" and n.kids[0].head[0:5] == "Name(":
            ci7: int = lh_cand_find(cands, head_args(n.kids[0].head))
            if ci7 >= 0:
                lh_expect_add(cands, etys, ktys, vtys, bad, ci7, ret_ty)
    i: int = 0
    while i < len(n.kids):
        lh_scan_node(m, env, n.kids[i], cands, etys, ktys, vtys, bad, ret_ty)
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            lh_scan_node(m, env, gk[ii], cands, etys, ktys, vtys, bad, ret_ty)
            ii += 1
        j += 1


def lh_finalize(cands: list[list[str]], etys: list[list[str]],
                ktys: list[list[str]], vtys: list[list[str]],
                bad: list[int], filled: list[int]) -> None:
    i: int = 0
    while i < len(cands):
        if bad[i] == 0 and filled[i] == 0:
            if cands[i][1] == "list":
                if len(etys[i]) > 0:
                    ty: str = etys[i][0]
                    j: int = 1
                    while j < len(etys[i]):
                        ty = inf_join(ty, etys[i][j])
                        j += 1
                    if ty != "" and ty != "unknown" and sup_ty_final(ty) == 1:
                        fill: str = "list[" + ty + "]"
                        LH_APPLIED.append(i)
                        li: int = 2
                        while li < len(cands[i]):
                            lh_set(int(cands[i][li]), cands[i][0], fill)
                            li += 1
            else:
                if len(ktys[i]) > 0 and len(vtys[i]) > 0:
                    kt: str = ktys[i][0]
                    j: int = 1
                    while j < len(ktys[i]):
                        kt = inf_join(kt, ktys[i][j])
                        j += 1
                    vt: str = vtys[i][0]
                    j = 1
                    while j < len(vtys[i]):
                        vt = inf_join(vt, vtys[i][j])
                        j += 1
                    if kt == IR_BOOL:
                        kt = IR_INT
                    if ((kt == IR_INT or kt == IR_STR) and vt != "" and
                            vt != "unknown" and sup_ty_final(vt) == 1):
                        fill2: str = "dict[" + kt + ", " + vt + "]"
                        LH_APPLIED.append(i)
                        li2: int = 2
                        while li2 < len(cands[i]):
                            lh_set(int(cands[i][li2]), cands[i][0], fill2)
                            li2 += 1
        i += 1


def lh_env_for_one(m: IrMod, env: Env, tg: Node, ety: str) -> None:
    if ety == "" or ety == "unknown":
        return
    if tg.kind == "SEQ" and tg.head == "Tuple":
        ets: list[str] = tuple_elem_tys(ety)
        if len(ets) == 0:
            return
        k: int = 0
        while k < len(tg.kids) and k < len(ets):
            ck: Node = tg.kids[k]
            if ck.kind == "LEAF" and ck.head[0:5] == "Name(":
                inf_env_set_opt(env, head_args(ck.head), ets[k])
            k += 1
        return
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        inf_env_set_opt(env, head_args(tg.head), ety)


def lh_env_fors(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # 证据环境补强：for 循环目标名类型（range→int / 容器元素 / dict 键）。
    # inf_collect_locals 偏保守，range 循环变量未登记会让 append 实参退化成
    # 未定型（证据直接丢弃）。本函数只补「能证明」的循环变量。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "FOR":
            tg: list[Node] = maybe_grp(st, "target:")
            ig: list[Node] = maybe_grp(st, "iter:")
            if len(tg) == 1 and len(ig) == 1:
                ity: str = inf_ty_safe(m, env, ig[0])
                ety: str = ""
                if ity[0:6] == "range[" or ity == "range":
                    ety = IR_INT
                else:
                    ety = inf_iter_elem_ty(ity)
                    if ety == "" and ty_is_dict_ty(ity) == 1:
                        ety = dict_key_ty(ity)
                lh_env_for_one(m, env, tg[0], ety)
            lh_env_fors(m, env, grp(st, "body:"))
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                lh_env_fors(m, env, og)
        elif st.kind == "IF" or st.kind == "WHILE" or st.kind == "WITH":
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab == "body:" or lab == "orelse:":
                    lh_env_fors(m, env, st.groups[j].kids)
                j += 1
        elif st.kind == "TRY":
            lh_env_fors(m, env, grp(st, "body:"))
            jt: int = 0
            while jt < len(st.groups):
                labt: str = st.groups[jt].label
                if labt[0:7] == "except " or labt == "finally:" or labt == "orelse:":
                    lh_env_fors(m, env, st.groups[jt].kids)
                jt += 1
            lh_env_fors(m, env, st.elsebody)
        i += 1



# A call can contribute evidence only for a refinable parameter. Retain
# environments along the whole ancestor path when any nested call qualifies.
def inf_call_target(m: IrMod, fi: int) -> int:
    for t in m.fn_params[fi-1]:
        if inf_is_hole_ty(t) == 1 or t == "generator[unknown]":
            return 1
    return 0

def inf_contains_target(m: IrMod, n: Node) -> int:
    if n.kind == "CLASSDEF":
        return 0
    if n.kind == "CALL" or (n.kind == "LABELED" and n.head == "Call"):
        refs: list[Node] = maybe_grp(n, "func:")
        if len(refs) == 1 and refs[0].kind == "LEAF" and refs[0].head[0:5] == "Name(":
            fi: int = fn_find(m, head_args(refs[0].head))
            if fi > 0 and inf_call_target(m, fi) == 1:
                return 1
    for child in n.kids:
        if inf_contains_target(m, child) == 1:
            return 1
    for g in n.groups:
        for part in g.kids:
            if inf_contains_target(m, part) == 1:
                return 1
    return 0

# No refinable parameter means no evidence pass at all.
def inf_needs_call_evidence(m: IrMod) -> int:
    for params in m.fn_params:
        for t in params:
            if inf_is_hole_ty(t) == 1 or t == "generator[unknown]":
                return 1
    return 0


def lh_scope_run(m: IrMod, gty: Env, pn: list[str], pt: list[str],
                 stmts: list[Node], ret_ty: str, src: str) -> None:
    cands: list[list[str]] = []
    lh_collect_cands(stmts, cands)
    if len(cands) == 0:
        return
    env: Env = inf_env_copy(gty)
    k: int = 0
    while k < len(pn) and k < len(pt):
        env.set(pn[k], pt[k])
        k += 1
    inf_collect_locals(m, env, stmts)
    lh_env_fors(m, env, stmts)
    gnames: list[str] = []
    collect_global_names(stmts, gnames)
    filled: list[int] = []
    i: int = 0
    while i < len(cands):
        if idx_in_list(cands[i][0], gnames) >= 0:
            filled.append(2)
        else:
            filled.append(0)
        i += 1
    # 多轮：本轮回填出的候选类型进证据环境，供「容器里装容器」等链式证据收敛。
    rnd: int = 0
    while rnd < 4:
        etys: list[list[str]] = []
        ktys: list[list[str]] = []
        vtys: list[list[str]] = []
        bad: list[int] = []
        i = 0
        while i < len(cands):
            if filled[i] == 2:
                bad.append(1)
            else:
                bad.append(0)
            e1: list[str] = []
            etys.append(e1)
            e2: list[str] = []
            ktys.append(e2)
            e3: list[str] = []
            vtys.append(e3)
            i += 1
        i = 0
        while i < len(cands):
            if filled[i] == 1:
                fv0: str = lh_get(int(cands[i][2]), cands[i][0])
                if fv0 != "":
                    env.set(cands[i][0], fv0)
            i += 1
        while len(LH_APPLIED) > 0:
            LH_APPLIED.pop()
        i = 0
        while i < len(stmts):
            lh_scan_node(m, env, stmts[i], cands, etys, ktys, vtys, bad, ret_ty)
            i += 1
        lh_finalize(cands, etys, ktys, vtys, bad, filled)
        if len(LH_APPLIED) == 0:
            break
        i = 0
        while i < len(LH_APPLIED):
            ai: int = LH_APPLIED[i]
            filled[ai] = 1
            fv1: str = lh_get(int(cands[ai][2]), cands[ai][0])
            if fv1 != "":
                env.set(cands[ai][0], fv1)
            i += 1
        rnd += 1


def lh_param_run(m: IrMod, gty: Env, pn: list[str], pt: list[str],
                 stmts: list[Node], ret_ty: str, skip0: int) -> None:
    # 裸容器形参洞：按函数体内使用点证据回填（stage0 fill_holes_recursive 的
    # 使用点方向）。行号 0 作为「非局部绑定」的占位键，回填后由调用方取走。
    base: int = len(LH_FILLS)
    cands: list[list[str]] = []
    k: int = 0
    while k < len(pn) and k < len(pt):
        if k >= skip0:
            if pt[k] == "list[unknown]":
                lh_cand_add(cands, 0, pn[k], "list")
            elif pt[k] == "dict[unknown, unknown]":
                lh_cand_add(cands, 0, pn[k], "dict")
        k += 1
    if len(cands) == 0:
        return
    env: Env = inf_env_copy(gty)
    k = 0
    while k < len(pn) and k < len(pt):
        env.set(pn[k], pt[k])
        k += 1
    inf_collect_locals(m, env, stmts)
    lh_env_fors(m, env, stmts)
    etys: list[list[str]] = []
    ktys: list[list[str]] = []
    vtys: list[list[str]] = []
    bad: list[int] = []
    filled: list[int] = []
    i: int = 0
    while i < len(cands):
        bad.append(0)
        filled.append(0)
        e1: list[str] = []
        etys.append(e1)
        e2: list[str] = []
        ktys.append(e2)
        e3: list[str] = []
        vtys.append(e3)
        i += 1
    i = 0
    while i < len(stmts):
        lh_scan_node(m, env, stmts[i], cands, etys, ktys, vtys, bad, ret_ty)
        i += 1
    lh_finalize(cands, etys, ktys, vtys, bad, filled)
    k = 0
    while k < len(pn) and k < len(pt):
        if k >= skip0:
            fv: str = lh_get(0, pn[k])
            if fv != "":
                pt[k] = fv
        k += 1
    # 非局部绑定的占位键（行号 0）跨函数会撞名：本次回填条目用完即清。
    while len(LH_FILLS) > base:
        LH_FILLS.pop()


def infer_param_use_holes(m: IrMod, gty: Env) -> None:
    # 裸容器形参洞的使用点回填（模块函数 + 方法；方法首参 self 跳过）。
    lh_reset()
    fi: int = 0
    while fi < len(m.fn_nodes):
        node: Node = m.fn_nodes[fi]
        lh_param_run(m, gty, abi_param_names(node), m.fn_params[fi],
                     grp(node, "body:"), m.fn_rets[fi], 0)
        fi += 1
    ci: int = 0
    while ci < len(CLASSES):
        cl: Cls = CLASSES[ci]
        mj: int = 0
        while mj < len(cl.method_defs):
            lh_param_run(m, gty, cl.method_pnames[mj], cl.method_ptys[mj],
                         grp(cl.method_defs[mj], "body:"),
                         cl.method_rets[mj], 1)
            mj += 1
        ci += 1
    infer_sync_class_tables(m)


def infer_local_holes(m: IrMod, body: list[Node], gty: Env) -> None:
    # 局部空容器字面量/裸容器注解的类型洞使用点回填（lower 前调用）。
    lh_reset()
    fi: int = 0
    while fi < len(m.fn_nodes):
        node: Node = m.fn_nodes[fi]
        lh_scope_run(m, gty, abi_param_names(node), m.fn_params[fi],
                     grp(node, "body:"), m.fn_rets[fi], "fn")
        fi += 1
    ci: int = 0
    while ci < len(CLASSES):
        cl: Cls = CLASSES[ci]
        mj: int = 0
        while mj < len(cl.method_defs):
            lh_scope_run(m, gty, cl.method_pnames[mj], cl.method_ptys[mj],
                         grp(cl.method_defs[mj], "body:"),
                         cl.method_rets[mj], "method")
            mj += 1
        ci += 1

# R62 T-COV B18：Assign 的容器 typed literal 决策（stage0 stmt.cpp：want =
# storage_ty(target)，与字面量同容器种类 → lower_list_like / lower_dict(want)）。
# 由 lower_mod 的 Assign 分支调用（本段在 lower_mod 之前，运行时解析后段符号）。
TW_V: list[int] = []
TW_T: list[str] = []

def typed_container_want(m: IrMod, f: IrFn, env: Env, v0: Node, ntgt: int,
                         want0: str) -> int:
    if ntgt != 1:
        return 0
    if v0.kind == "LABELED" and v0.head == "Dict" and want0[0:5] == "dict[":
        if dict_val_ty(want0) != dict_val_ty(dict_literal_ty(m, env, v0)):
            TW_V.append(gen_dict_literal(m, f, env, v0, want0))
            TW_T.append(want0)
            return 1
        return 0
    if (v0.kind == "SEQ" and v0.head == "List" and len(v0.kids) > 0 and
            want0[0:5] == "list[" and
            want0[5:len(want0) - 1] != list_elem_ty(m, env, v0)):
        TW_V.append(gen_list_typed_literal(m, f, env, v0, want0))
        TW_T.append(want0)
        return 1
    return 0

def own_ret_ty(f: IrFn, v: int, ast_ty: str) -> str:
    # own_return_value 的判据类型 = coerce 后 vreg 的静态类型（stage0 vreg_ty）。
    t: str = fn_vty(f, v)
    if t == "":
        t = ast_ty
    return t
