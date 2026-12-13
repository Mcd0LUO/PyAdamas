# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_raise.py —— R50 setjmp1 新增段：lower_stmt.py 尾段按原行序切出（for-dict 降级 +
# G15 异常处理/raise 降级 → 单文件 <=1200 行硬限）；逻辑不变，纯文本切片。
# 顺序契约：lower_stmt.py → lower_raise.py → lower_stmt2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

def iter_m_param_ty(ity: str, name: str, pos: int) -> str:
    # 方法第 pos 个显式形参（不含 self）的静态类型；未注解/未建模返回 ""。
    if ty_is_cls(ity) == 1:
        ci: int = cls_find(ity)
        mi: int = cls_method_find(CLASSES[ci], name)
        if mi < 0:
            return ""
        if pos + 1 >= len(CLASSES[ci].method_ptys[mi]):
            return ""
        return CLASSES[ci].method_ptys[mi][pos + 1]
    pci: int = pymodcls_by_ty(ity)
    if pci < 0:
        return ""
    row: int = pymodcls_method_row(pci, name)
    if row < 0:
        return ""
    if pos >= len(PM_M_PTYS[row]):
        return ""
    return PM_M_PTYS[row][pos]


def gen_for_iter_class(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                       it: int, it_ty: str, et: str) -> None:
    # stage0 Lowerer::lower_for_iter_class 的逐句复刻。注意 handler push 这里
    # **不走** e_push_handler（stage0 直接 call_runtime(HandlerPush) 不置
    # has_handlers → asm 的 regalloc hazard 判据不生效，逐字节契约要求一致）。
    next_try: int = fn_new_block(f, "for.iter.next")
    fetch: int = fn_new_block(f, "for.iter.fetch")
    land: int = fn_new_block(f, "for.iter.land")
    reraise_b: int = fn_new_block(f, "for.iter.reraise")
    body: int = fn_new_block(f, "for.iter.body")
    end: int = fn_new_block(f, "for.iter.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if len(og) > 0:
        orelse = fn_new_block(f, "for.iter.else")
    hs_slot: int = fn_slot_new(f, IR_INT)
    e_jump(m, f, next_try)
    fn_switch(f, next_try)
    h: int = e_call_rt(m, f, "pa_handler_push", IR_INT, [])
    e_store_slot(m, f, hs_slot, h)
    sj: int = e_setjmp_handler(m, f, hs_slot)
    e_branch(m, f, sj, land, fetch)
    fn_switch(f, fetch)
    slot: int = iter_m_slot(it_ty, "__next__")
    ev: int = e_vcall(m, f, slot, et, [it])
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs_slot, IR_INT)])
    if is_heap(et) == 1:
        # stage0 push_temp（不是 def_heap）：进临时栈但不进 fresh —— 随后
        # store_global 的 move_fresh 不命中，走 retain（rc_inc）。
        rc_temp_push_borrowed(m, f, ev)
    gen_assign_to(m, f, env, tg, ev, et)
    # 局部循环变量按元素类型流敏感窄化；全局保持声明的静态类型（stage0
    # 的全局类型不随循环变量回写：print(全局) 按 unknown 走 pa_print_any）。
    for_target_set_env(m, f, env, tg, et, 1)
    e_jump(m, f, body)
    fn_switch(f, land)
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs_slot, IR_INT)])
    stop_s: int = e_const_str(m, f, intern_str(m, "StopIteration"))
    mm: int = e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [stop_s])
    stop_ok: int = fn_new_block(f, "for.iter.stop")
    e_branch(m, f, mm, stop_ok, reraise_b)
    fn_switch(f, reraise_b)
    e_call_rt_void(m, f, "pa_exc_reraise", [])
    e_end_unreachable(m, f)
    fn_switch(f, stop_ok)
    e_call_rt_void(m, f, "pa_exc_clear", [])
    e_jump(m, f, orelse)
    fn_switch(f, body)
    f.loops_end.append(end)
    f.loops_cont.append(next_try)
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    if not fn_term(f):
        e_jump(m, f, next_try)
    fn_switch(f, orelse)
    if len(og) > 0:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)


def gen_for_iter_proto(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                       iter_n: Node, ity: str) -> None:
    # stage0 lower_for_seq 的 TyKind::Class 分支：序列求值 + 循环期持有引用 →
    # 调 __iter__（heap 返回进临时栈）→ 返回类型含 __next__ 时走经典协议。
    if iter_m_total(ity, "__iter__", 0) == 0:
        unsup("for iterable type " + ity + " (no usable __iter__)")
    m.cur_line = n.line
    seq: int = gen_expr(m, f, env, iter_n)
    if is_heap(ity) == 1 and fresh_take(f, seq) == 0:
        rc_inc(m, f, seq)
        e_call_rt_void(m, f, "pa_rc_temp", [seq])
        f.rc_pushes += 1
    it_ty: str = iter_m_ret(ity, "__iter__")
    it: int = e_vcall(m, f, iter_m_slot(ity, "__iter__"), it_ty, [seq])
    if is_heap(it_ty) == 1:
        rc_temp_push(m, f, it)
    elif it_ty == "unknown":
        # stage0 dunder_call 的 def_heap：unknown 返回走保守 RcTempUnknown。
        rc_temp_push_unknown(m, f, it)
    if ty_is_cls(it_ty) == 1 or pymodcls_is_ty(it_ty) == 1:
        if iter_m_total(it_ty, "__next__", 0) == 1:
            et: str = iter_m_ret(it_ty, "__next__")
            if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
                tt: str = for_target_ty(m, f, env, tg)
                if tt != "" and tt != "unknown":
                    et = tt
            gen_for_iter_class(m, f, env, n, tg, it, it_ty, et)
            return
    # R52 cover1：__iter__ 返回 generator/list/str/bytes/tuple/unknown 的续接
    # 路径（stage0 lower_for_seq 在 dunder 之后按返回类型继续；dict/set 仍未建模）。
    gen_for_iter_cont(m, f, env, n, tg, it, it_ty)
def gen_for_seq(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, iter_n: Node,
                kind: int) -> None:
    # R38 heapval：stage0 lower_for_seq 的逐字节复刻（序列求值 + 循环期持有一份
    # 引用）。循环体公共后缀见 lower_for_cls.gen_for_seq_iter（R52 cover1 抽出，
    # 供「类 __iter__ 返回内建容器」的续接路径共用；两条路径的后缀 IR 完全同形）。
    ity: str = expr_type(m, env, iter_n)
    ety: str = for_seq_elem_ty(ity, kind)
    m.cur_line = n.line
    it: int = gen_expr(m, f, env, iter_n)
    if fresh_take(f, it) == 0:
        # 借用序列补一份引用交给临时栈（循环期间持有，语句边界 cleanup 释放）；
        # 新分配的值已经在临时栈上，无需再补。
        rc_inc(m, f, it)
        e_call_rt_void(m, f, "pa_rc_temp", [it])
        f.rc_pushes += 1
    gen_for_seq_iter(m, f, env, n, tg, it, ity, kind, ety)

def e_end_unreachable(m: IrMod, f: IrFn) -> None:
    # stage0 end_unreachable：raise 之后开一个无终结指令的死块（块名 unreachable）。
    fn_switch(f, fn_new_block(f, "unreachable"))


def e_raise_runtime(m: IrMod, f: IrFn, msg: str) -> None:
    # stage0 raise_rt(Raise)：pa_raise(const str "RuntimeError", const str msg)；
    # 零开销 try 保护区内映射成 _Unwind 版 pa_eh_raise（raise_rt 的 zc 口径）。
    t: int = e_const_str(m, f, intern_str(m, "RuntimeError"))
    mv: int = e_const_str(m, f, intern_str(m, msg))
    if f.zc_depth > 0:
        e_call_rt_void(m, f, "pa_eh_raise", [t, mv])
        return
    e_call_rt_void(m, f, "pa_raise", [t, mv])


def gen_for_dict(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, iter_n: Node) -> None:
    # R38 heapval：stage0 lower_for_seq 的 dict 形态（按键插入序迭代 key）。
    # 条件块里先查「大小变化 → RuntimeError」，再查「key 集合变化 → RuntimeError」
    # （pa_dict_version 版本槽），之后才是 i < len 的下标循环；key_at 返回借用。
    ity: str = expr_type(m, env, iter_n)
    kty: str = dict_key_ty(ity)
    if kty == "":
        unsup("dict key type " + ity)
    m.cur_line = n.line
    it: int = gen_expr(m, f, env, iter_n)
    if fresh_take(f, it) == 0:
        rc_inc(m, f, it)
        e_call_rt_void(m, f, "pa_rc_temp", [it])
        f.rc_pushes += 1
    nv: int = e_len(m, f, it)
    ctr: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ctr, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "for.cond")
    body: int = fn_new_block(f, "for.body")
    incr: int = fn_new_block(f, "for.incr")
    end: int = fn_new_block(f, "for.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if len(og) > 0:
        orelse = fn_new_block(f, "for.else")
    loop_mark: list[int] = rc_mark_emit(m, f)
    pushes_before_loop: int = f.rc_pushes
    # 版本槽：入口处记一次 pa_dict_version（循环内变 key 集合 → RuntimeError）。
    ver: int = fn_slot_new(f, IR_INT)
    ver0: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [it])
    e_store_slot(m, f, ver, ver0)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    m.cur_line = n.line
    cur_len: int = e_len(m, f, it)
    ne: int = e_cmp(m, f, "ne", cur_len, nv)
    changed: int = fn_new_block(f, "for.iter.changed")
    okb: int = fn_new_block(f, "for.iter.ok")
    e_branch(m, f, ne, changed, okb)
    fn_switch(f, changed)
    e_raise_runtime(m, f, "dictionary changed size during iteration")
    e_end_unreachable(m, f)
    fn_switch(f, okb)
    cur_v: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [it])
    old_v: int = e_load_slot(m, f, ver, IR_INT)
    ve: int = e_cmp(m, f, "ne", cur_v, old_v)
    kch: int = fn_new_block(f, "for.iter.keys")
    kok: int = fn_new_block(f, "for.iter.keys_ok")
    e_branch(m, f, ve, kch, kok)
    fn_switch(f, kch)
    e_raise_runtime(m, f, "dictionary keys changed during iteration")
    e_end_unreachable(m, f)
    fn_switch(f, kok)
    m.cur_line = n.line
    cv: int = e_load_slot(m, f, ctr, IR_INT)
    cc_rec: Rec = Rec()
    cc_rec.op = "cmp.lt"
    cc_rec.typ = IR_BOOL
    cc_rec.line = n.line
    cc: int = fn_alloc(f)
    cc_rec.dst = cc
    cc_rec.text = vs(cc) + " = cmp.lt " + vs(cv) + ", " + vs(nv)
    f.blocks[kok].insts.append(cc_rec)
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
    iv: int = e_load_slot(m, f, ctr, IR_INT)
    ev: int = e_call_rt(m, f, "pa_dict_key_at", kty, [it, iv])
    gen_assign_to(m, f, env, tg, ev, kty)
    for_target_set_env(m, f, env, tg, kty, 0)
    f.loops_end.append(end)
    f.loops_cont.append(incr)
    f.loops_ck.append(len(f.ck_kind))
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    f.loops_ck.pop()
    if not fn_term(f):
        e_jump(m, f, incr)
    fn_switch(f, incr)
    rc_cleanup(m, f, loop_mark[0])
    iv2: int = e_load_slot(m, f, ctr, IR_INT)
    one: int = e_const_int(m, f, 1)
    iv3: int = e_bin(m, f, "add", iv2, one)
    e_store_slot(m, f, ctr, iv3)
    e_jump(m, f, cond)
    fn_switch(f, orelse)
    rc_cleanup(m, f, loop_mark[0])
    if len(og) > 0:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    rc_cleanup(m, f, loop_mark[0])
    if f.rc_pushes == pushes_before_loop:
        rc_mark_erase(f, loop_mark)


# ── G15：异常处理（raise / try-except-finally，零开销表驱动路径）───────────
# 与 stage0 lower/exc.cpp 的 lower_try_zero_cost 逐句对齐：保护区标记
# eh.begin/eh.end/eh.landing.pad、临时水位清理、异常分发链与 landing pad 里
# 的 finally 内联，全部按同一顺序发 IR。


def has_group(n: Node, label: str) -> int:
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == label:
            return 1
        i += 1
    return 0


def end_unreachable(f: IrFn) -> None:
    # stage0 end_unreachable：noreturn 调用之后建一个死块占位（当前块已
    # 终止，Jump 会被丢弃），后续 switch_to 用它当落点。
    fn_new_block(f, "unreachable")


def clean_push(f: IrFn, kind: str, slot: int, body: list[Node]) -> None:
    f.ck_kind.append(kind)
    f.ck_slot.append(slot)
    f.ck_body.append(body)
    # R50 With：四个附属数组与 ck_kind 等长（非 with 项填占位值）。
    f.ck_mgr.append(-1)
    f.ck_exit.append(-1)
    f.ck_ret.append("")
    f.ck_nargs.append(0)


def clean_pop(f: IrFn) -> None:
    f.ck_kind.pop()
    f.ck_slot.pop()
    f.ck_body.pop()
    f.ck_mgr.pop()
    f.ck_exit.pop()
    f.ck_ret.pop()
    f.ck_nargs.pop()


def find_cleanup(f: IrFn, kind: str) -> int:
    # 最内层指定 kind 的下标（stage0 的「从后往前找」）。
    i: int = len(f.ck_kind) - 1
    while i >= 0:
        if f.ck_kind[i] == kind:
            return i
        i -= 1
    return -1


def emit_cleanup_exits(m: IrMod, f: IrFn, env: Env, down_to: int) -> None:
    # stage0 stmt_with.cpp emit_cleanup_exits：内到外，只发射不改编译期栈。
    i: int = len(f.ck_kind) - 1
    while i >= down_to:
        k: str = f.ck_kind[i]
        if k == "done":
            e_call_rt_void(m, f, "pa_exc_done", [])
        elif k == "fin":
            body: list[Node] = f.ck_body[i]
            # stage0 跑内联 finally 体前把编译期栈截断到本项之前（避免重入）：
            # 体内 return/raise 的清理只看到更外层的项，之后恢复原栈。
            saved_k: list[str] = f.ck_kind
            saved_s: list[int] = f.ck_slot
            saved_b: list[list[Node]] = f.ck_body
            f.ck_kind = []
            f.ck_slot = []
            f.ck_body = []
            jj: int = 0
            while jj < i:
                f.ck_kind.append(saved_k[jj])
                f.ck_slot.append(saved_s[jj])
                f.ck_body.append(saved_b[jj])
                jj += 1
            j: int = 0
            while j < len(body):
                gen_stmt(m, f, env, body[j])
                j += 1
            f.ck_kind = saved_k
            f.ck_slot = saved_s
            f.ck_body = saved_b
        elif k == "zc":
            e_call_rt_void(m, f, "pa_eh_leave", [])
            mv: int = e_load_slot(m, f, f.ck_slot[i], IR_INT)
            rc_cleanup(m, f, mv)
            if len(f.ck_body[i]) > 0:
                # stage0 零开销 finally 早退：先 EhLeave + 水位清理，再把
                # finalbody 放进独立块 fin.early（函数末尾重排，见
                # ir_relocate_early_fin），之后 caller 在 fin.early 里接着发
                # return/raise。
                body3: list[Node] = f.ck_body[i]
                saved_k: list[str] = f.ck_kind
                saved_s: list[int] = f.ck_slot
                saved_b: list[list[Node]] = f.ck_body
                saved_m: list[int] = f.ck_mgr
                saved_e: list[int] = f.ck_exit
                saved_r: list[str] = f.ck_ret
                saved_n: list[int] = f.ck_nargs
                saved_z: int = f.zc_depth
                f.ck_kind = []
                f.ck_slot = []
                f.ck_body = []
                f.ck_mgr = []
                f.ck_exit = []
                f.ck_ret = []
                f.ck_nargs = []
                jj: int = 0
                while jj < i:
                    f.ck_kind.append(saved_k[jj])
                    f.ck_slot.append(saved_s[jj])
                    f.ck_body.append(saved_b[jj])
                    f.ck_mgr.append(saved_m[jj])
                    f.ck_exit.append(saved_e[jj])
                    f.ck_ret.append(saved_r[jj])
                    f.ck_nargs.append(saved_n[jj])
                    jj += 1
                f.zc_depth = 0
                if not fn_term(f):
                    fin: int = fn_new_block(f, "fin.early")
                    f.early_fin_blocks.append(fin)
                    e_jump(m, f, fin)
                    fn_switch(f, fin)
                    j = 0
                    while j < len(body3):
                        gen_stmt(m, f, env, body3[j])
                        j += 1
                else:
                    j = 0
                    while j < len(body3):
                        gen_stmt(m, f, env, body3[j])
                        j += 1
                f.zc_depth = saved_z
                f.ck_kind = saved_k
                f.ck_slot = saved_s
                f.ck_body = saved_b
                f.ck_mgr = saved_m
                f.ck_exit = saved_e
                f.ck_ret = saved_r
                f.ck_nargs = saved_n
        elif k == "handler":
            # stage0 emit_cleanup_exits 的 Handler 项：早退（return/break/continue
            # 穿出老 setjmp 保护区）先 HandlerDiscard（不 leave，异常路径由 land
            # 块的 HandlerLeave 负责）。
            e_call_rt_void(m, f, "pa_handler_discard",
                           [e_load_slot(m, f, f.ck_slot[i], IR_INT)])
        elif k == "with":
            # stage0 emit_cleanup_exits 的 With 分支：先弹 handler 再调 __exit__
            #（__exit__ 自己抛的异常应交给外层，不能被本 with 再抓一次）。
            # FileClose 分支：弹 handler + pa_file_close。
            hs: int = f.ck_slot[i]
            e_call_rt_void(m, f, "pa_handler_discard", [e_load_slot(m, f, hs, IR_INT)])
            if f.ck_exit[i] < 0:
                with_emit_file_close(m, f, f.ck_mgr[i])
            else:
                with_emit_exit_call(m, f, f.ck_mgr[i], f.ck_exit[i], f.ck_ret[i],
                                    f.ck_nargs[i], 0)
        i -= 1


def exc_match_one(m: IrMod, f: IrFn, e: Node) -> int:
    # R48：模块扁平异常类（except queue.Empty）按异常名匹配（stage0 同口径）。
    en: str = pymodcls_exc_of_node(e)
    if en != "":
        s0: int = e_const_str(m, f, intern_str(m, en))
        return e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [s0])
    # R73 T-COV B07：模块表里的**内置异常别名**（asyncio.TimeoutError /
    # CancelledError 是内置异常的同义词，stage0 builtin_sigs.cpp 挂进模块表）；
    # except mod.Exc 落到同名内置异常的 pa_exc_matches。
    if e.kind == "BIN" and e.head[0:11] == "Attribute(.":
        mod1: str = mod_node_module(e.kids[0])
        if mod1 == "asyncio":
            at1: str = e.head[11:len(e.head) - 1]
            if is_exc_name(at1) == 1:
                s1: int = e_const_str(m, f, intern_str(m, at1))
                return e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [s1])
    if e.kind != "LEAF" or e.head[0:5] != "Name(":
        unsup("except requires a built-in exception name")
    nm: str = head_args(e.head)
    if is_exc_name(nm) == 0:
        # R55 cover2：平自定义异常类按类名匹配（运行期 pa_exc_register 登记了
        # 父子名，pa_exc_matches 走名字链）。
        cix: int = cls_find(nm)
        if cix < 0 or CLASSES[cix].is_exc == 0:
            unsup("except of non-builtin exception " + nm)
    s: int = e_const_str(m, f, intern_str(m, nm))
    return e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [s])


def gen_exc_match(m: IrMod, f: IrFn, e: Node) -> int:
    # stage0 lower_exc_match：单类型一次 matches；tuple 逐项 matches 后 bin.or
    #（首项之前的 acc 是 const bool False）。
    if e.kind == "SEQ" and e.head == "Tuple":
        acc: int = e_const_bool(m, f, 0)
        i: int = 0
        while i < len(e.kids):
            m1: int = exc_match_one(m, f, e.kids[i])
            acc = e_bin(m, f, "or", acc, m1)
            i += 1
        return acc
    return exc_match_one(m, f, e)


def exc_handler_bind_ty(ht: Node) -> str:
    # R57 R-COV：except [as e] 的绑定类型（stage0 typecheck stmt_try.cpp 的
    # resolve_exc）：富异常类 → 类实例类型；其余（内建/平异常类）→ Exception。
    # 元组 handler：逐项解析，全部是同一个富异常类时才用它，否则 Exception。
    if ht.kind == "LEAF" and ht.head[0:5] == "Name(":
        nm: str = head_args(ht.head)
        if is_exc_name(nm) == 1:
            return IR_EXC
        cix: int = cls_find(nm)
        if cix >= 0 and CLASSES[cix].is_exc == 1 and CLASSES[cix].rich == 1:
            return CLASSES[cix].name
        return IR_EXC
    if ht.kind == "SEQ" and ht.head == "Tuple":
        same: str = ""
        i: int = 0
        while i < len(ht.kids):
            one: str = exc_handler_bind_ty(ht.kids[i])
            if one == IR_EXC:
                return IR_EXC
            if same == "":
                same = one
            elif same != one:
                return IR_EXC
            i += 1
        return same
    return IR_EXC


def raise_rt_name(f: IrFn) -> str:
    # stage0 raise_rt：保护区里用 _Unwind 版（pa_eh_*），否则老 setjmp 版。
    if f.zc_depth > 0:
        return "pa_eh_raise_value_from"
    return "pa_raise_value_from"


def gen_raise_ctor(m: IrMod, f: IrFn, env: Env, call: Node, cname: str,
                   has_cause: int, cause: int) -> None:
    # stage0 lower/call.cpp 的扁平异常构造 + lower_raise 的 Exception 分支：
    #   cause 已先求值；%t = const.str <type>; %z = const.int 0; %m = <msg expr>;
    #   %v = call.rt pa_exc_value_new(%t, %m) ; rc_temp(%v);
    #   call.rt pa_[eh_]raise_value_from(%v, cause 或 const.int 0)
    # 多位置实参（R57 余项）：stage0 的 ExcValueNewArgs 分支 —— list[str] 收集。
    tv: int = e_const_str(m, f, intern_str(m, cname))
    args: list[Node] = maybe_grp(call, "args:")
    if has_group(call, "keywords:") == 1:
        unsup("raise does not accept keyword arguments")
    if len(args) > 1:
        avail: int = e_call_rt(m, f, "pa_list_new", "list[str]",
                              [e_const_int(m, f, len(args)), e_const_int(m, f, 1)])
        rc_temp_push(m, f, avail)
        i: int = 0
        while i < len(args):
            aty0: str = expr_type(m, env, args[i])
            av0: int = gen_expr(m, f, env, args[i])
            sm0: int = convert_to_str(m, f, av0, aty0)
            rc_inc(m, f, sm0)
            k1: int = e_const_int(m, f, 1)
            e_call_rt_void(m, f, "pa_list_append", [avail, sm0, k1])
            i += 1
        v0: int = e_call_rt(m, f, "pa_exc_value_new_args", cname, [tv, avail])
        rc_temp_push(m, f, v0)
        cv0: int = cause
        if has_cause == 0:
            cv0 = e_const_int(m, f, 0)
        e_call_rt_void(m, f, raise_rt_name(f), [v0, cv0])
        return
    zero: int = e_const_int(m, f, 0)
    msg: int = zero
    if len(args) == 1:
        aty: str = expr_type(m, env, args[0])
        msg = convert_to_str(m, f, gen_expr(m, f, env, args[0]), aty)
    v: int = e_call_rt(m, f, "pa_exc_value_new", cname, [tv, msg])
    rc_temp_push(m, f, v)
    cv: int = cause
    if has_cause == 0:
        cv = e_const_int(m, f, 0)
    e_call_rt_void(m, f, raise_rt_name(f), [v, cv])


def gen_exc_value(m: IrMod, f: IrFn, env: Env, n: Node, cname: str) -> int:
    # R60 cov-exc2：内建异常值构造（非 raise 的表达式位置），复刻 stage0
    # lower/call.cpp 的扁平异常构造口径：
    #   0 参 → %t = const.str <type>; %z = const.int 0; %v = pa_exc_value_new(t, z)
    #   1 参 → 实参求值 + convert_to(str) 当 message
    #   多参 → list[str] 收集（retain_elem kind=1）后 pa_exc_value_new_args
    # 构造结果是 def_heap（rc_temp + fresh，写槽时 move_fresh take）。
    tv: int = e_const_str(m, f, intern_str(m, cname))
    if has_group(n, "keywords:") == 1:
        unsup("exception value does not accept keyword arguments")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        avail: int = e_call_rt(m, f, "pa_list_new", "list[str]",
                              [e_const_int(m, f, len(args)), e_const_int(m, f, 1)])
        rc_temp_push(m, f, avail)
        i: int = 0
        while i < len(args):
            aty0: str = expr_type(m, env, args[i])
            av0: int = gen_expr(m, f, env, args[i])
            sm0: int = convert_to_str(m, f, av0, aty0)
            rc_inc(m, f, sm0)
            k1: int = e_const_int(m, f, 1)
            e_call_rt_void(m, f, "pa_list_append", [avail, sm0, k1])
            i += 1
        v0: int = e_call_rt(m, f, "pa_exc_value_new_args", cname, [tv, avail])
        rc_temp_push(m, f, v0)
        return v0
    msg: int = e_const_int(m, f, 0)
    if len(args) == 1:
        aty: str = expr_type(m, env, args[0])
        msg = convert_to_str(m, f, gen_expr(m, f, env, args[0]), aty)
    v: int = e_call_rt(m, f, "pa_exc_value_new", cname, [tv, msg])
    rc_temp_push(m, f, v)
    return v


def gen_raise_exc_mod(m: IrMod, f: IrFn, env: Env, exc: Node, en: str,
                      has_cause: int, cause: int) -> None:
    # stage0 exc_raise.cpp 的「按名抛出」分支（模块/自定义平异常类、裸类名）：
    # msg = 唯一位置实参（转 str），缺省 const.str ""；随后发 type 常量，最后
    # pa_[eh_]raise(type, msg)。带 cause 时按 stage0 构造扁平异常值再
    # raise_value_from(v, cause)（此时 msg 值被丢弃）。
    msg: int = -1
    if exc.kind == "CALL":
        if has_group(exc, "keywords:") == 1:
            unsup("raise does not accept keyword arguments")
        args: list[Node] = maybe_grp(exc, "args:")
        if len(args) > 1:
            # R50：多位置实参（stage0 exc_raise.cpp 的 RaiseArgs 分支）：
            # 逐个 convert_to(str) 收集成 list[str]，最后 pa_raise_args(type, list)。
            # stage0 在该分支提前 return，cause 求值后被丢弃。
            gen_raise_args_multi(m, f, env, args, en)
            return
        if len(args) == 1:
            aty: str = expr_type(m, env, args[0])
            if aty != IR_STR:
                unsup("exception message type " + aty)
            msg = gen_expr(m, f, env, args[0])
    if msg < 0:
        msg = e_const_str(m, f, intern_str(m, ""))
    if has_cause == 1:
        tv0: int = e_const_str(m, f, intern_str(m, en))
        zero0: int = e_const_int(m, f, 0)
        v0: int = e_call_rt(m, f, "pa_exc_value_new", en, [tv0, zero0])
        rc_temp_push(m, f, v0)
        e_call_rt_void(m, f, raise_rt_name(f), [v0, cause])
        return
    tv: int = e_const_str(m, f, intern_str(m, en))
    # 按名抛出（stage0 exc_raise.cpp 的 Raise 分支）：保护区里用 pa_eh_raise，
    # 否则 pa_raise —— 不是 ValueFrom 变体。
    nm_rt: str = "pa_raise"
    if f.zc_depth > 0:
        nm_rt = "pa_eh_raise"
    e_call_rt_void(m, f, nm_rt, [tv, msg])


def convert_to_str(m: IrMod, f: IrFn, v: int, from_ty: str) -> int:
    # stage0 Lowerer::convert_to 的 str 目标可见子集（多参 raise 的实参字符串化）。
    # 数值源走 convert 指令（asm 侧已复刻 str(int) 内联/浮点分支），异常值走
    # pa_exc_value_str，big 走 pa_big_str；新堆串进临时栈（str(int) 结果口径 =
    # def_heap：push_temp + fresh）。
    if from_ty == IR_STR:
        return v
    if from_ty == IR_EXC or is_exc_name(from_ty) == 1:
        r: int = e_call_rt(m, f, "pa_exc_value_str", IR_STR, [v])
        rc_temp_push_borrowed(m, f, r)
        return r
    if from_ty == "big":
        r2: int = e_call_rt(m, f, "pa_big_str", IR_STR, [v])
        rc_temp_push(m, f, r2)
        return r2
    if (from_ty == IR_INT or from_ty == IR_BOOL or from_ty == "u64" or
            from_ty == IR_FLOAT or from_ty == IR_NONE):
        r3: int = fn_def(m, f, IR_STR, "convert " + vs(v))
        rc_temp_push(m, f, r3)
        return r3
    unsup("exception argument type " + from_ty)
    return v


def gen_raise_args_multi(m: IrMod, f: IrFn, env: Env, args: list[Node], en: str) -> None:
    # stage0 exc_raise.cpp 多位置实参 raise 的逐句复刻：
    #   %l = call.rt pa_list_new(n, 1) ; rc_temp(%l)
    #   每个实参：求值 → convert_to(str) → retain_elem(kind=1) → pa_list_append(%l, s, 1)
    #   %t = const.str <异常名> ; call.rt pa_raise_args(%t, %l)
    n: int = len(args)
    avail: int = e_call_rt(m, f, "pa_list_new", "list[str]",
                          [e_const_int(m, f, n), e_const_int(m, f, 1)])
    rc_temp_push(m, f, avail)
    i: int = 0
    while i < n:
        aty: str = expr_type(m, env, args[i])
        av: int = gen_expr(m, f, env, args[i])
        sm: int = convert_to_str(m, f, av, aty)
        # stage0 retain_elem(kind=1)：堆值只补一份引用（**不**走 fresh take ——
        # 与 move_fresh 不同，convert 出的新串仍留在临时栈上）。
        rc_inc(m, f, sm)
        k1: int = e_const_int(m, f, 1)
        e_call_rt_void(m, f, "pa_list_append", [avail, sm, k1])
        i += 1
    tv: int = e_const_str(m, f, intern_str(m, en))
    e_call_rt_void(m, f, "pa_raise_args", [tv, avail])
