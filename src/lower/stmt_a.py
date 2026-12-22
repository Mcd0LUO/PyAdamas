# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_stmt_a.py —— selfhost/lower_stmt.py 尾段（行限再切，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_stmt.py → lower_stmt_a.py → lower_stmt_z.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

# A target read and its write-back share evaluated operands. Synthetic nodes
# are private to this statement; the source AST can be lowered again for
# an inlined finally or a generator close path.
def aug_operand(m: IrMod, f: IrFn, env: Env, node: Node) -> Node:
    ty: str = expr_type(m, env, node)
    v: int = gen_expr(m, f, env, node)
    # Keep the temporary-stack reference but disallow consuming it on
    # the read (e.g. extracting a scalar field from a fresh instance).
    if fresh_take(f, v) == 0:
        pin_borrow(m, f, v)
    saved: Node = Node()
    saved.kind = "AUG_VALUE"
    saved.head = ty
    saved.params = str(v)
    saved.line = node.line
    return saved


def aug_target(m: IrMod, f: IrFn, env: Env, tg: Node) -> Node:
    if not m.policy.single_evaluation or tg.kind != "BIN":
        return tg
    base: Node = tg.kids[0]
    if tg.head[0:11] == "Attribute(." and is_name_expr(base):
        # Class/module names can be compile-time namespaces, not values.
        nm: str = head_args(base.head)
        if nm == env.class_receiver or class_val_ty(m, env, base) != "":
            return tg
        if cls_find(m.imports, nm) >= 0 or mod_node_module(m.imports, base) != "" or pymod_node_module(m.imports, base) != "":
            return tg
    saved: Node = Node()
    saved.kind = tg.kind
    saved.head = tg.head
    saved.line = tg.line
    saved.kids.append(aug_operand(m, f, env, base))
    if tg.head == "Subscript":
        key: Node = tg.kids[1]
        if is_slice_node(key):
            sl: Node = Node()
            sl.kind = key.kind
            sl.head = key.head
            for part in key.groups:
                group: Group = Group()
                group.label = part.label
                for bound in part.kids:
                    group.kids.append(aug_operand(m, f, env, bound))
                sl.groups.append(group)
            saved.kids.append(sl)
        else:
            saved.kids.append(aug_operand(m, f, env, key))
    return saved


def aug_writeback(f: IrFn, target: Node) -> bool:
    if target.kind != "LEAF":
        return True
    name: str = head_args(target.head)
    # A non-captured local slot cannot be rebound by another function.
    if fn_slot_find(f, name) >= 0 and closure_index(name, f.cells) < 0:
        return False
    return True


def aug_read(m: IrMod, f: IrFn, env: Env, target: Node) -> int:
    value: int = gen_expr(m, f, env, target)
    if m.policy.single_evaluation and not fresh_has(f, value):
        print_pin(m, f, value, fn_vty(f, value))
    return value


def aug_text(m: IrMod, f: IrFn, env: Env, tg: Node, val: Node,
             ty: str, vt: str, op: str) -> None:
    if op == "+=" and vt == ty:
        sym: str = "pa_str_concat" if ty == IR_STR else "pa_bytes_concat"
    elif op == "*=" and (vt == IR_INT or vt == IR_BOOL):
        sym = "pa_str_repeat" if ty == IR_STR else "pa_bytes_repeat"
    else:
        unsup("invalid text augassign " + op + " " + vt)
        return
    left: int = aug_read(m, f, env, tg)
    right: int = gen_expr(m, f, env, val)
    if op == "*=":
        right = coerce(m, f, right, vt, IR_INT)
    result: int = e_call_rt(m, f, sym, ty, [left, right])
    rc_temp_push(m, f, result)
    gen_assign_to(m, f, env, tg, result, ty)


def narrow_pop(env: Env, nm: str, st: list[str]) -> None:
    if st[0] == "1":
        env.set(nm, st[1])
        return
    vi: int = env.find(nm)
    if vi >= 0:
        env.drop_at(vi)
def rebinds_optional(m: IrMod, env: Env, body: list[Node], nm: str, ty: str) -> bool:
    # Only a single unconditional store to this local can prove the join.
    if nm == "" or env.find(nm) < 0 or len(body) != 1 or body[0].head != "Assign":
        return False
    targets: list[Node] = grp(body[0], "target:")
    if len(targets) != 1 or targets[0].head != "Name(" + nm + ")":
        return False
    rhs: Node = grp(body[0], "value:")[0]
    if is_empty_list_lit(rhs) and ty_is_list_ty(ty) == 1:
        return True
    return expr_type(m, env, rhs) == ty


def gen_if(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    end: int = fn_new_block(f, "if.end")
    i: int = 0
    # 上一分支条件的 else 侧窄化（elif 链/else 落在同一路径上）。
    pend_n: str = ""
    pend_t: str = ""
    # B02：then 终止且无 else 时，else 侧窄化延续到 if 之后（stage0 流敏感窄化）。
    then_term: bool = False
    last_else: bool = False
    while i < len(n.groups):
        g: Group = n.groups[i]
        if g.label == "branch(test):":
            then_term = False
            if i + 1 >= len(n.groups):
                unsup("malformed if")
            # 分支条件按「分支自身」的行号发射：stage0 对 elif 展开成嵌套 If，
            # 自举 AST 每个分支的行号记在 branch_lines（第 i//2 个分支）。
            bi_line: int = i // 2
            if bi_line < len(n.branch_lines):
                m.cur_line = n.branch_lines[bi_line]
                # gen_expr 入口会用 m.expr_line 覆盖 cur_line（模拟 stage0 表达式
                # 节点自带行号）；elif 分支必须把它一起改成 elif 行，否则会被
                # 上一个语句的 expr_line（then 体最后一句）覆盖。
                m.expr_line = n.branch_lines[bi_line]
            c: int = gen_expr(m, f, env, g.kids[0])
            cty: str = expr_type(m, env, g.kids[0])
            c = truth_val(m, f, env, c, cty)
            nv: list[str] = narrow_opt_exc(m, env, g.kids[0])
            if len(nv) != 3:
                nv = narrow_optional_cmp(m, env, g.kids[0])
            if len(nv) != 3:
                nv = narrow_optional_truth(m, env, g.kids[0])
            if len(nv) != 3:
                # B02：isinstance(x, T) 的 then/else 成员窄化。
                nv = narrow_isinstance(m, env, g.kids[0])
            then_n: str = ""
            then_t: str = ""
            next_n: str = ""
            next_t: str = ""
            if len(nv) == 3:
                then_n = nv[0]
                then_t = nv[1]
                next_n = nv[0]
                next_t = nv[2]
            then_b: int = fn_new_block(f, "if.then")
            has_more: bool = False
            has_else: bool = False
            if i + 2 < len(n.groups):
                if n.groups[i + 2].label == "branch(test):":
                    has_more = True
                elif n.groups[i + 2].label == "orelse:":
                    has_else = True
            next_b: int = end
            if has_more:
                next_b = fn_new_block(f, "if.next")
            elif has_else:
                next_b = fn_new_block(f, "if.else")
            e_branch(m, f, c, then_b, next_b)
            fn_switch(f, then_b)
            sp_st: list[str] = []
            if pend_n != "":
                sp_st = narrow_push(env, pend_n, pend_t)
            st_st: list[str] = []
            if then_n != "":
                st_st = narrow_push(env, then_n, then_t)
            gen_stmts(m, f, env, n.groups[i + 1].kids)
            if then_n != "":
                narrow_pop(env, then_n, st_st)
            if pend_n != "":
                narrow_pop(env, pend_n, sp_st)
            if i == 0 and not has_else and not has_more and then_n != "":
                inner: str = ty_opt_inner(then_t)
                if then_t == IR_NONE or inner == next_t:
                    if next_t != IR_NONE and rebinds_optional(m, env, n.groups[1].kids, then_n, next_t):
                        narrow_push(env, then_n, next_t)
            if fn_term(f):
                then_term = True
            if not fn_term(f):
                e_jump(m, f, end)
            fn_switch(f, next_b)
            pend_n = next_n
            pend_t = next_t
            last_else = False
            i += 2
        elif g.label == "orelse:":
            sp_st2: list[str] = []
            if pend_n != "":
                sp_st2 = narrow_push(env, pend_n, pend_t)
            gen_stmts(m, f, env, g.kids)
            if pend_n != "":
                narrow_pop(env, pend_n, sp_st2)
            pend_n = ""
            pend_t = ""
            last_else = True
            if not fn_term(f):
                e_jump(m, f, end)
            i += 1
        else:
            unsup("if group " + g.label)
    if pend_n != "" and not last_else and then_term:
        narrow_push(env, pend_n, pend_t)
    fn_switch(f, end)

def rc_mark_emit(m: IrMod, f: IrFn) -> list[int]:
    # rc_mark_at：在当前块尾发 `%m = call.rt pa_rc_mark()`，记下 (vreg, block, pos)
    # 供循环水位「完全无临时堆值时整条删除」用（vreg 编号空洞保留）。
    v: int = fn_alloc(f)
    b: int = f.cur
    r: Rec = rec_mark(v, m.cur_line)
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
    bi: int = 0
    while bi < len(f.blocks):
        src: list[Rec] = f.blocks[bi].insts
        dst: list[Rec] = []
        ii: int = 0
        while ii < len(src):
            if (src[ii].op == "call.rt" and src[ii].operands.symbol == "pa_rc_cleanup" and
                    len(src[ii].uses) == 1 and src[ii].uses[0] == v):
                ii += 1
                continue
            dst.append(src[ii])
            ii += 1
        f.blocks[bi].insts = dst
        bi += 1

def gen_while(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # P0：while i < N：xs.append(v); i += 1 的批量填充惯用法（stage0
    # lower_append_fill_idiom 同口径）。匹配失败无副作用，退回通用 while 降级。
    if lower_append_fill_idiom(m, f, env, n):
        return
    # covmod：while i<N：dst.append(src[i]); i+=1 → pa_list_copy_range
    # （stage0 lower_copy_range_while_idiom；匹配失败退回通用 while）。
    if lower_copy_range_while_idiom(m, f, env, n):
        return
    cond: int = fn_new_block(f, "while.cond")
    body: int = fn_new_block(f, "while.body")
    end: int = fn_new_block(f, "while.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if og:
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
    f.loops_ck.append(len(f.cleanups))
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    f.loops_ck.pop()
    if not fn_term(f):
        e_jump(m, f, cond)
    fn_switch(f, orelse)
    coro_loop_clean(m, f, loop_mark)
    if og:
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
    if not for_target_ok(tg):
        unsup("non-name for target")
    is_range: bool = False
    if iter_n.kind == "CALL":
        rfk: list[Node] = grp(iter_n, "func:")
        if len(rfk) == 1 and rfk[0].kind == "LEAF" and rfk[0].head == "Name(range)":
            # 海象或局部赋值可以遮蔽 range；这时迭代实际调用结果。
            if builtin_name_free(m, f, "range"):
                is_range = True
    if not is_range:
        # enumerate/zip 快路径（stage0 for 源特例：计数循环不物化）。
        if for_pair_fast(m, f, env, n, tg, iter_n):
            return
        ity: str = expr_type(m, env, iter_n)
        # T-COV B08：生成器迭代（stage0 lower_for_seq 的 Generator 分支：
        # 迭代源求值 + 循环期持有一份引用后走 lower_for_gen 的流式取值）。
        if generator_elem_ty(ity) != "":
            gen_for_generator(m, f, env, n, tg, iter_n, ity)
            return
        if ty_is_range_ty(ity):
            # range 对象作迭代源（stage0 lower_for_range_obj，动态步长）。
            gen_for_range_obj(m, f, env, n, tg, iter_n)
            return
        # heapval：序列迭代（list[...] / str）统一走 index 循环
        # （stage0 lower_for_seq）。元素是堆值（str/类/list/dict/tuple）时
        # 循环变量按借用 rc_inc 一次再覆盖旧值 —— 与 list[str] 同口径。
        if ty_is_list_ty(ity) == 1:
            # T-COV B05：container_elem_ty2 增补原生类元素（list[pathlib.Path]；
            # B18 邻段迁移时退回旧 helper，本轨恢复）。
            if container_elem_ty2(m.imports, ity) == "":
                # covunk：list[unknown] 迭代（元素域是洞，stage0 循环变量 unknown）。
                if m.semantic.types.list_element(ity) == "unknown":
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
        if ty_is_dict_ty(ity):
            gen_for_dict(m, f, env, n, tg, iter_n)
            return
        if ty_is_set_ty(ity):
            gen_for_set(m, f, env, n, tg, iter_n)
            return
        if ity == "bytes":
            # stage0：bytes 迭代先物化成 list[int]（BytesToList）再走 list 路径。
            gen_for_seq(m, f, env, n, tg, iter_n, 2)
            return
        if ity == "collections.deque":
            # B04：deque 迭代先 pa_deque_to_list 物化（stage0 lower_for_seq）。
            gen_for_seq(m, f, env, n, tg, iter_n, 4)
            return
        if ty_is_tuple_ty(ity) == 1:
            # stage0：定长 tuple 迭代按下标取；元素类型不同时 stage0 推 unknown
            # （本子集不建模 unknown 循环变量）→ 只支持同构 tuple，异构 fail-closed。
            gen_for_seq(m, f, env, n, tg, iter_n, 3)
            return
        eci2: int = enum_cls_of_ty(m.imports, ity)
        if eci2 >= 0:
            # 枚举类对象迭代（stage0 stmt_for.cpp 的 enum 类对象分支）：
            # 物化成员表后按 list 迭代。
            gen_for_enum(m, f, env, n, tg, m.imports.registry.items[eci2])
            return
        eci2m: int = pymodcls_enum_of_class_ty(m.imports, ity)
        if eci2m >= 0:
            pymodcls_gen_for_enum(m, f, env, n, tg, eci2m)
            return
        if ty_is_cls(m.imports, ity) or pymodcls_is_ty(m.imports, ity):
            # 用户类/模块类的经典迭代器协议（stage0 lower_for_seq 的
            # TyKind::Class 分支）：先调 __iter__，返回含 __next__ 的类实例时
            # 每轮在 handler 保护区里调 __next__（老 setjmp 路径）。
            gen_for_iter_proto(m, f, env, n, tg, iter_n, ity)
            return
        if ity == "unknown":
            # cover1：unknown 可迭代源 → AnyIterList 物化 + list[unknown]
            # index 循环（stage0 lower_for_seq 的 Unknown 分支）。
            gen_for_any_iter(m, f, env, n, tg)
            return
        unsup("for iterable type " + ity)
    # range 源分派（常量步长/动态步长/range 对象；体见 lower_for_cls）。
    gen_for_range_call(m, f, env, n, tg, iter_n)
# ──用户类/模块类经典迭代器协议（stage0 gen_for.cpp lower_for_iter_class）──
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
        elif k in ("WHILE", "FOR"):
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
                if labw.startswith("except ") or labw == "finally:":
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
        elif k == "WITH" or k == "MATCH":
            j = 0
            while j < len(sn.groups):
                r2 = cls_ret_scan(sn.groups[j].kids, self_nm)
                if r2 < 0:
                    return -1
                if r2 == 1:
                    res = 1
                j += 1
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

def iter_m_nparams(imports_ctx: PyImportContext, ity: str, name: str) -> int:
    # 方法除 self 外的显式形参数（未建模返回 -1）。
    if ty_is_cls(imports_ctx, ity):
        ci: int = cls_find(imports_ctx, ity)
        mi: int = cls_method_find(imports_ctx.registry.items[ci], name)
        if mi < 0:
            return -1
        return len(imports_ctx.registry.items[ci].method_ptys[mi]) - 1
    pci: int = pymodcls_by_ty(imports_ctx, ity)
    if pci < 0:
        return -1
    row: int = pymodcls_method_row(imports_ctx, pci, name)
    if row < 0:
        return -1
    return len(imports_ctx.methods[row].signature.params)

def iter_m_total(imports_ctx: PyImportContext, ity: str, name: str, nparams: int) -> bool:
    # 方法可当迭代器协议用（stage0 dunder_call / lower_for_iter_class 判据）：
    # 普通方法、槽可用、返回类型已建模、除 self 外无位置形参。
    if ty_is_cls(imports_ctx, ity):
        ci: int = cls_find(imports_ctx, ity)
        if ci < 0:
            return False
        mi: int = cls_method_find(imports_ctx.registry.items[ci], name)
        if mi < 0:
            return False
        if len(imports_ctx.registry.items[ci].method_ptys[mi]) != nparams + 1:
            return False
        return cls_method_ret_inferred(imports_ctx.registry.items[ci], mi) != ""
    pci: int = pymodcls_by_ty(imports_ctx, ity)
    if pci < 0:
        return False
    row: int = pymodcls_method_row(imports_ctx, pci, name)
    if row < 0:
        return False
    if imports_ctx.methods[row].kind != 0:
        return False
    if len(imports_ctx.methods[row].signature.params) != nparams:
        return False
    return imports_ctx.methods[row].signature.ret != ""

def iter_m_ret(imports_ctx: PyImportContext, ity: str, name: str) -> str:
    if ty_is_cls(imports_ctx, ity):
        ci: int = cls_find(imports_ctx, ity)
        mi: int = cls_method_find(imports_ctx.registry.items[ci], name)
        return cls_method_ret_inferred(imports_ctx.registry.items[ci], mi)
    pci: int = pymodcls_by_ty(imports_ctx, ity)
    row: int = pymodcls_method_row(imports_ctx, pci, name)
    return imports_ctx.methods[row].signature.ret
def iter_ann_ret(imports_ctx: PyImportContext, ity: str, name: str) -> str:
    # __iter__ 的**原始注解**返回类型（hoist 全局推断口径；不做推断）。
    if ty_is_cls(imports_ctx, ity):
        ci: int = cls_find(imports_ctx, ity)
        mi: int = cls_method_find(imports_ctx.registry.items[ci], name)
        return imports_ctx.registry.items[ci].method_rets[mi]
    pci: int = pymodcls_by_ty(imports_ctx, ity)
    row: int = pymodcls_method_row(imports_ctx, pci, name)
    return imports_ctx.methods[row].annotation


def iter_m_slot(imports_ctx: PyImportContext, ity: str, name: str) -> int:
    if ty_is_cls(imports_ctx, ity):
        ci: int = cls_find(imports_ctx, ity)
        mi: int = cls_method_find(imports_ctx.registry.items[ci], name)
        return imports_ctx.registry.items[ci].method_slots[mi]
    pci: int = pymodcls_by_ty(imports_ctx, ity)
    row: int = pymodcls_method_row(imports_ctx, pci, name)
    return imports_ctx.methods[row].slot


# ──继承展开后的 dunder 分发（lk_* 表口径）─────────────────────────
# stage0 的「类实例下标 → __getitem__/__setitem__ vcall」按 MRO 解析方法（继承
# 来的 dunder 同样生效）。iter_m_* 只查自有方法（声明类语义），这里补一组
# lk_* 查询：仅在自有方法缺失时作为回退，不改变既有自有方法路径。
def lk_dunder_total(ci: Cls, name: str, nparams: int) -> bool:
    mi: int = cls_lk_find(ci, name)
    if mi < 0:
        return False
    if ci.lk_kinds[mi] != 0:
        return False
    if len(ci.lk_ptys[mi]) != nparams + 1:
        return False
    if ci.lk_rets[mi] == "":
        return False
    return not (ci.lk_slots[mi] < 0)


def lk_param_ty(ci: Cls, name: str, idx: int) -> str:
    # 第 idx 个显式形参（不含 self）的类型；表外/缺注解返回 ""。
    mi: int = cls_lk_find(ci, name)
    if mi < 0 or idx + 1 >= len(ci.lk_ptys[mi]):
        return ""
    return ci.lk_ptys[mi][idx + 1]


def lk_slot_of(ci: Cls, name: str) -> int:
    mi: int = cls_lk_find(ci, name)
    if mi < 0:
        return -1
    return ci.lk_slots[mi]


def lk_ret_of(ci: Cls, name: str) -> str:
    mi: int = cls_lk_find(ci, name)
    if mi < 0:
        return ""
    return ci.lk_rets[mi]
