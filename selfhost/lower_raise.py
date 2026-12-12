# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_raise.py —— R50 setjmp1 新增段：lower_stmt.py 尾段按原行序切出（for-dict 降级 +
# G15 异常处理/raise 降级 → 单文件 <=1200 行硬限）；逻辑不变，纯文本切片。
# 顺序契约：lower_stmt.py → lower_raise.py → lower_stmt2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


def e_end_unreachable(m: IrMod, f: IrFn) -> None:
    # stage0 end_unreachable：raise 之后开一个无终结指令的死块（块名 unreachable）。
    fn_switch(f, fn_new_block(f, "unreachable"))


def e_raise_runtime(m: IrMod, f: IrFn, msg: str) -> None:
    # stage0 raise_rt(Raise)：pa_raise(const str "RuntimeError", const str msg)。
    t: int = e_const_str(m, f, intern_str(m, "RuntimeError"))
    mv: int = e_const_str(m, f, intern_str(m, msg))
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
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        env.set(head_args(tg.head), kty)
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


def raise_rt_name(f: IrFn) -> str:
    # stage0 raise_rt：保护区里用 _Unwind 版（pa_eh_*），否则老 setjmp 版。
    if f.zc_depth > 0:
        return "pa_eh_raise_value_from"
    return "pa_raise_value_from"


def gen_raise_ctor(m: IrMod, f: IrFn, env: Env, call: Node, cname: str) -> None:
    # stage0 lower/call.cpp 的扁平异常构造：
    #   %t = const.str <type>; %z = const.int 0; %m = <msg expr>;
    #   %v = call.rt pa_exc_value_new(%t, %m) ; rc_temp(%v);
    #   %c = const.int 0; call.rt pa_[eh_]raise_value_from(%v, %c)
    tv: int = e_const_str(m, f, intern_str(m, cname))
    zero: int = e_const_int(m, f, 0)
    args: list[Node] = maybe_grp(call, "args:")
    if has_group(call, "keywords:") == 1:
        unsup("raise does not accept keyword arguments")
    if len(args) > 1:
        unsup("multiple exception constructor arguments")
    msg: int = zero
    if len(args) == 1:
        aty: str = expr_type(m, env, args[0])
        if aty != IR_STR:
            unsup("exception message type " + aty)
        msg = gen_expr(m, f, env, args[0])
    v: int = e_call_rt(m, f, "pa_exc_value_new", cname, [tv, msg])
    rc_temp_push(m, f, v)
    c0: int = e_const_int(m, f, 0)
    e_call_rt_void(m, f, raise_rt_name(f), [v, c0])


def gen_raise_exc_mod(m: IrMod, f: IrFn, env: Env, exc: Node, en: str) -> None:
    # stage0 exc_raise.cpp 的模块异常类分支：msg = 唯一位置实参（转 str），
    # 缺省 const.str ""；随后发 type 常量；最后 pa_[eh_]raise(type, msg)。
    msg: int = -1
    if exc.kind == "CALL":
        if has_group(exc, "keywords:") == 1:
            unsup("raise does not accept keyword arguments")
        args: list[Node] = maybe_grp(exc, "args:")
        if len(args) > 1:
            # R50：多位置实参（stage0 exc_raise.cpp 的 RaiseArgs 分支）：
            # 逐个 convert_to(str) 收集成 list[str]，最后 pa_raise_args(type, list)。
            gen_raise_args_multi(m, f, env, args, en)
            return
        if len(args) == 1:
            aty: str = expr_type(m, env, args[0])
            if aty != IR_STR:
                unsup("exception message type " + aty)
            msg = gen_expr(m, f, env, args[0])
    if msg < 0:
        msg = e_const_str(m, f, intern_str(m, ""))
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
    if from_ty == IR_EXC:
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
