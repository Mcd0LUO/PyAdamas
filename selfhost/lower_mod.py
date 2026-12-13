# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_mod.py —— R49：语句降级（try/for/函数/类/全局扫描；从原 lower_mod.py 切出第一段）。
# 顺序契约：lower_stmt.py → lower_mod.py → lower_mod2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── R50：try 路径选择（stage0 collect_zero_cost_tries 的逐 try 判定）──────
# 老 setjmp 路径（lower_try_core）的可用形状：try 体/各 except 体子树里没有
# with、没有多位置实参 raise、没有 * 实参 raise。其余（含可挂起函数整体排除，
# 本子集无生成器）都走零开销表驱动路径。判据逐条对应 src/lower/exc.cpp。
def zc_raise_rich(m: IrMod, env: Env, ex: Node) -> int:
    # R57 R-COV：raise 目标是富异常实例时 stage0 没有 _Unwind 版 → 排除出零开销集合。
    if ex.kind == "CALL":
        rf: list[Node] = maybe_grp(ex, "func:")
        if len(rf) == 1 and rf[0].kind == "LEAF" and rf[0].head[0:5] == "Name(":
            rci: int = cls_find(head_args(rf[0].head))
            if rci >= 0 and CLASSES[rci].is_exc == 1 and CLASSES[rci].rich == 1:
                return 1
        return 0
    if ex.kind == "LEAF" and ex.head[0:5] == "Name(":
        vi: int = env.find(head_args(ex.head))
        if vi < 0:
            return 0
        ty: str = env.tys[vi]
        rci2: int = cls_find(ty)
        if rci2 >= 0 and CLASSES[rci2].is_exc == 1 and CLASSES[rci2].rich == 1:
            return 1
    return 0

def zc_bad_list(m: IrMod, env: Env, stmts: list[Node]) -> int:
    i: int = 0
    while i < len(stmts):
        if zc_bad_one(m, env, stmts[i]) == 1:
            return 1
        i += 1
    return 0

def zc_bad_one(m: IrMod, env: Env, n: Node) -> int:
    k: str = n.kind
    if k == "WITH":
        return 1
    if k == "BIN" and n.head == "Raise":
        if len(n.kids) >= 1:
            # R57 R-COV：富异常 raise（含 from 形态）→ 老 setjmp 路径。
            if zc_raise_rich(m, env, n.kids[0]) == 1:
                return 1
        if len(n.kids) >= 1 and n.kids[0].kind == "CALL":
            args: list[Node] = maybe_grp(n.kids[0], "args:")
            if len(args) > 1:
                return 1
            j: int = 0
            while j < len(args):
                aj: Node = args[j]
                if aj.kind == "BIN" and aj.head[0:7] == "Starred":
                    return 1
                if aj.kind == "LEAF" and aj.head[0:8] == "Starred(":
                    return 1
                j += 1
    if k == "TRY":
        if zc_bad_list(m, env, grp(n, "body:")) == 1:
            return 1
        j2: int = 0
        while j2 < len(n.groups):
            lab: str = n.groups[j2].label
            if lab[0:7] == "except " or lab == "finally:":
                if zc_bad_list(m, env, n.groups[j2].kids) == 1:
                    return 1
            j2 += 1
        return zc_bad_list(m, env, n.elsebody)
    if k == "IF":
        j3: int = 0
        while j3 < len(n.groups):
            if n.groups[j3].label != "branch(test):":
                if zc_bad_list(m, env, n.groups[j3].kids) == 1:
                    return 1
            j3 += 1
        return 0
    if k == "WHILE" or k == "FOR":
        if zc_bad_list(m, env, maybe_grp(n, "body:")) == 1:
            return 1
        return zc_bad_list(m, env, maybe_grp(n, "orelse:"))
    if k == "MATCH":
        j4: int = 0
        while j4 < len(n.groups):
            if zc_bad_list(m, env, n.groups[j4].kids) == 1:
                return 1
            j4 += 1
        return 0
    if k == "CLASSDEF":
        return zc_bad_list(m, env, maybe_grp(n, "body:"))
    return 0

def try_is_zero_cost(m: IrMod, env: Env, n: Node) -> int:
    if zc_bad_list(m, env, grp(n, "body:")) == 1:
        return 0
    i: int = 0
    while i < len(n.groups):
        lab: str = n.groups[i].label
        if lab[0:7] == "except ":
            if zc_bad_list(m, env, n.groups[i].kids) == 1:
                return 0
        i += 1
    return 1

def gen_try(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # stage0 lower_try 的分派：finally 存在且不走零开销路径时逐句移植的
    # 老路径 finally 未建模（fail-closed）；其余按零开销/老 setjmp 二选一。
    # R60 covasync3：可挂起函数整体排除零开销 try（stage0 collect_zero_cost_tries
    # 对 is_generator/is_coroutine 直接 return），固定走老 setjmp 路径。
    if f.is_coro == 1:
        if len(maybe_grp(n, "finally:")) > 0:
            unsup("coroutine try/finally")
        gen_try_legacy(m, f, env, n)
        return
    if try_is_zero_cost(m, env, n) == 1:
        gen_try_zc(m, f, env, n)
        return
    if len(maybe_grp(n, "finally:")) > 0:
        # stage0 的老路径 finally（lower_finally，双份内联 + ExcTakeValue）
        # 本轮未建模：fail-closed，绝不发错 IR。
        unsup("legacy try/finally")
    gen_try_legacy(m, f, env, n)

def gen_try_legacy(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # stage0 exc.cpp lower_try_core（老 setjmp 路径）逐句复刻：
    #   hs = push_handler(); sj = setjmp(hs); branch sj, land, body
    #   body: [Handler 清理项] try 体; HandlerLeave; jump else/end
    #   land: HandlerLeave; except 分发链（ExcMatches/Branch → body/next）;
    #         无裸 except 时 ExcReraise + 死块
    #   except 体: ExcAcceptValue → （绑定槽）→ 体; ExcDone; jump end
    body: list[Node] = grp(n, "body:")
    orelse: list[Node] = n.elsebody
    hnames: list[str] = []
    hbodies: list[list[Node]] = []
    gi: int = 0
    while gi < len(n.groups):
        lab: str = n.groups[gi].label
        if lab[0:7] == "except ":
            hnames.append(strip_sp_l(lab[7:len(lab) - 1]))
            hbodies.append(n.groups[gi].kids)
        gi += 1
    if len(hnames) == 0:
        gen_stmts(m, f, env, body)
        gen_stmts(m, f, env, orelse)
        return
    htypes: list[Node] = []
    gi = 0
    while gi < len(hnames):
        if gi < len(n.exc_types):
            htypes.append(n.exc_types[gi])
        else:
            htypes.append(Node())
        gi += 1
    hs: int = e_push_handler(m, f)
    sj: int = e_setjmp_handler(m, f, hs)
    body_b: int = fn_new_block(f, "try.body")
    land: int = fn_new_block(f, "try.land")
    end: int = fn_new_block(f, "try.end")
    else_b: int = end
    if len(orelse) > 0:
        else_b = fn_new_block(f, "try.else")
    e_branch(m, f, sj, land, body_b)
    fn_switch(f, body_b)
    clean_push(f, "handler", hs, [])
    gen_stmts(m, f, env, body)
    clean_pop(f)
    if not fn_term(f):
        e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
        e_jump(m, f, else_b)
    fn_switch(f, land)
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
    hb_blocks: list[int] = []
    bare: int = 0
    hi: int = 0
    while hi < len(hnames):
        hb: int = fn_new_block(f, "except.body")
        hb_blocks.append(hb)
        if bare == 1:
            hi += 1
            continue
        if htypes[hi].kind != "":
            mres: int = gen_exc_match(m, f, htypes[hi])
            nxt: int = fn_new_block(f, "except.next")
            e_branch(m, f, mres, hb, nxt)
            fn_switch(f, nxt)
        else:
            bare = 1
            e_jump(m, f, hb)
        hi += 1
    if bare == 0:
        e_call_rt_void(m, f, "pa_exc_reraise", [])
        end_unreachable(f)
    hi = 0
    while hi < len(hb_blocks):
        fn_switch(f, hb_blocks[hi])
        bty0: str = exc_handler_bind_ty(htypes[hi])
        ev: int = 0
        if bty0 != IR_EXC:
            # R57 R-COV：富异常绑定取真实例（stage0 pa_exc_accept_instance）。
            ev = e_call_rt(m, f, "pa_exc_accept_instance", bty0, [])
        else:
            ev = e_call_rt(m, f, "pa_exc_accept_value", IR_EXC, [])
        shadow: int = -1
        saved_t: str = ""
        has_saved: int = 0
        vi0: int = -1
        if hnames[hi] != "":
            shadow = fn_slot_new(f, bty0)
            store_exc_slot(m, f, shadow, ev, bty0)
            vi0 = env.find(hnames[hi])
            if vi0 >= 0:
                saved_t = env.tys[vi0]
                has_saved = 1
            env.set(hnames[hi], bty0)
            if fn_slot_find(f, hnames[hi]) >= 0:
                unsup("except binding shadows an existing local: " + hnames[hi])
            f.slot_names[shadow] = hnames[hi]
        rc_dec(m, f, ev)
        clean_push(f, "done", -1, [])
        gen_stmts(m, f, env, hbodies[hi])
        clean_pop(f)
        if shadow >= 0:
            if has_saved == 1:
                env.set(hnames[hi], saved_t)
            else:
                vi2: int = env.find(hnames[hi])
                if vi2 >= 0:
                    env.names.pop(vi2)
                    env.tys.pop(vi2)
            f.slot_names[shadow] = ""
        if not fn_term(f):
            e_call_rt_void(m, f, "pa_exc_done", [])
            e_jump(m, f, end)
        hi += 1
    if else_b != end:
        fn_switch(f, else_b)
        gen_stmts(m, f, env, orelse)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)

def gen_exceptional_finally(m: IrMod, f: IrFn, env: Env,
                            fin: list[Node]) -> None:
    # stage0 lower_exceptional_finally：清理代码能再进入 try/except，不能把
    # 待重抛异常留在共享 pending 槽。临时建立和 except 相同的活动异常；正常
    # 落下就裸重抛（pa_reraise），finalbody 提前退出则靠 ExcDone 清理项收尾。
    ev: int = e_call_rt(m, f, "pa_exc_accept", IR_STR, [])
    rc_dec(m, f, ev)
    clean_push(f, "done", -1, [])
    gen_stmts(m, f, env, fin)
    clean_pop(f)
    if not fn_term(f):
        e_call_rt_void(m, f, "pa_reraise", [])
        end_unreachable(f)

def gen_try_zc(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # R51：零开销 try 也置 has_handlers（stage0 src/lower/lower.cpp 的
    # 「与老路径的 has_handlers 语义保持一致」：函数里不再有 HandlerPush，
    # 但槽位提升 / 序言清零 / 循环优化的门禁照旧）。-O0 下它只影响
    # regalloc 的 handler-hazard 判据 —— 同一函数里若有 for 类迭代的
    # HandlerPush，保护区内写的 handler 槽不能再提升到 callee-saved。
    f.has_handlers = 1
    body: list[Node] = grp(n, "body:")
    orelse: list[Node] = n.elsebody
    fin: list[Node] = maybe_grp(n, "finally:")
    has_fin: int = 0
    if has_group(n, "finally:") == 1:
        has_fin = 1
    # handler 名单：组标签 'except <name>:'，类型在 n.exc_types 里按顺序。
    hnames: list[str] = []
    hbodies: list[list[Node]] = []
    gi: int = 0
    while gi < len(n.groups):
        lab: str = n.groups[gi].label
        if lab[0:7] == "except ":
            hnames.append(strip_sp_l(lab[7:len(lab) - 1]))
            hbodies.append(n.groups[gi].kids)
        gi += 1
    htypes: list[Node] = []
    gi = 0
    while gi < len(hnames):
        if gi < len(n.exc_types):
            htypes.append(n.exc_types[gi])
        else:
            htypes.append(Node())
        gi += 1
    # 块创建顺序 = stage0 lower_try_zero_cost：else → finally → body。
    else_block: int = -1
    if len(orelse) > 0:
        else_block = fn_new_block(f, "try.else")
    fin_block: int = -1
    if has_fin == 1:
        fin_block = fn_new_block(f, "try.finally")
    body_b: int = fn_new_block(f, "try.body")
    mark: int = e_call_rt(m, f, "pa_rc_mark", IR_INT, [])
    mark_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, mark_slot, mark)
    e_jump(m, f, body_b)
    fn_switch(f, body_b)
    fn_emit(m, f, "eh.begin", "eh.begin")
    clean_push(f, "zc", mark_slot, fin)
    f.zc_depth += 1
    gen_stmts(m, f, env, body)
    f.zc_depth -= 1
    clean_pop(f)
    body_end: int = fn_new_block(f, "try.body.end")
    land: int = fn_new_block(f, "try.land")
    end: int = fn_new_block(f, "try.end")
    if not fn_term(f):
        e_jump(m, f, body_end)
    fn_switch(f, body_end)
    fn_emit(m, f, "eh.end", "eh.end")
    mv: int = e_load_slot(m, f, mark_slot, IR_INT)
    rc_cleanup(m, f, mv)
    tgt: int = end
    if len(orelse) > 0:
        tgt = else_block
    elif has_fin == 1:
        tgt = fin_block
    e_jump(m, f, tgt)
    # landing pad：personality 把展开包装指针放进 %rax；pa_eh_land 取回。
    fn_switch(f, land)
    fn_emit(m, f, "eh.landing.pad", "eh.landing.pad")
    e_call_rt_void(m, f, "pa_eh_land", [])
    e_call_rt_void(m, f, "pa_eh_leave", [])
    mv2: int = e_load_slot(m, f, mark_slot, IR_INT)
    rc_cleanup(m, f, mv2)
    # 异常分发链（与 lower_try_core 的 land 块逐句一致）。
    hb_blocks: list[int] = []
    bare: int = 0
    hi: int = 0
    while hi < len(hnames):
        hb: int = fn_new_block(f, "except.body")
        hb_blocks.append(hb)
        if bare == 1:
            hi += 1
            continue
        if htypes[hi].kind != "":
            mres: int = gen_exc_match(m, f, htypes[hi])
            nxt: int = fn_new_block(f, "except.next")
            e_branch(m, f, mres, hb, nxt)
            fn_switch(f, nxt)
        else:
            bare = 1
            e_jump(m, f, hb)
        hi += 1
    if bare == 0:
        if has_fin == 1:
            gen_exceptional_finally(m, f, env, fin)
        else:
            e_call_rt_void(m, f, "pa_eh_rethrow", [])
            end_unreachable(f)
    # handler 体。
    hi = 0
    while hi < len(hb_blocks):
        fn_switch(f, hb_blocks[hi])
        bty0: str = exc_handler_bind_ty(htypes[hi])
        ev: int = 0
        if bty0 != IR_EXC:
            ev = e_call_rt(m, f, "pa_exc_accept_instance", bty0, [])
        else:
            ev = e_call_rt(m, f, "pa_exc_accept_value", IR_EXC, [])
        shadow: int = -1
        saved_t: str = ""
        has_saved: int = 0
        vi0: int = -1
        if hnames[hi] != "":
            shadow = fn_slot_new(f, bty0)
            store_exc_slot(m, f, shadow, ev, bty0)
            vi0 = env.find(hnames[hi])
            if vi0 >= 0:
                saved_t = env.tys[vi0]
                has_saved = 1
            env.set(hnames[hi], bty0)
            # 绑定名解析成 shadow 槽（stage0 comp_slots_ 同口径）。已被同名
            # 局部/形参占用时 fail-closed（作用域遮蔽未建模）。
            if fn_slot_find(f, hnames[hi]) >= 0:
                unsup("except binding shadows an existing local: " + hnames[hi])
            f.slot_names[shadow] = hnames[hi]
        rc_dec(m, f, ev)
        clean_push(f, "done", -1, [])
        if has_fin == 1:
            clean_push(f, "fin", -1, fin)
        gen_stmts(m, f, env, hbodies[hi])
        if has_fin == 1:
            clean_pop(f)
        clean_pop(f)
        if shadow >= 0:
            if has_saved == 1:
                env.set(hnames[hi], saved_t)
            else:
                vi2: int = env.find(hnames[hi])
                if vi2 >= 0:
                    env.names.pop(vi2)
                    env.tys.pop(vi2)
            f.slot_names[shadow] = ""
        if fn_term(f):
            hi += 1
            continue
        e_call_rt_void(m, f, "pa_exc_done", [])
        jt: int = end
        if has_fin == 1:
            jt = fin_block
        e_jump(m, f, jt)
        hi += 1
    # try-else 体（保护区外）。
    if else_block >= 0:
        fn_switch(f, else_block)
        if has_fin == 1:
            clean_push(f, "fin", -1, fin)
        gen_stmts(m, f, env, orelse)
        if has_fin == 1:
            clean_pop(f)
        if not fn_term(f):
            jt2: int = end
            if has_fin == 1:
                jt2 = fin_block
            e_jump(m, f, jt2)
    # finally 正常路径。
    if has_fin == 1:
        fn_switch(f, fin_block)
        gen_stmts(m, f, env, fin)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)

# ── R71 B06：类对象值模型（stage0 need_class_obj / ClassObj 值面）──────────
def cls_val_used_list(ns: list[Node], cname: str) -> int:
    i: int = 0
    while i < len(ns):
        if cls_val_used(ns[i], cname) == 1:
            return 1
        i += 1
    return 0


def cls_val_used(n: Node, cname: str) -> int:
    # 类名在**值位置**出现 = stage0 typecheck 的 value_used（need_class_obj）。
    # 跳过注解组（类型注解里的类名不是值）与 class 的基类表（cls_used_as_base 口径）。
    if n.kind == "LEAF" and n.head == "Name(" + cname + ")":
        return 1
    if n.kind == "CLASSDEF":
        return cls_val_used_list(grp(n, "body:"), cname)
    i: int = 0
    while i < len(n.groups):
        lab: str = n.groups[i].label
        if lab[0:11] == "annotation:" or lab[0:8] == "returns:":
            i += 1
            continue
        if cls_val_used_list(n.groups[i].kids, cname) == 1:
            return 1
        i += 1
    return cls_val_used_list(n.kids, cname)


def gen_class_decos(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # 类装饰器：stage0 class_lower 的 need_class_obj 分支——类对象构造后按
    # 从下到上顺序调用装饰器，结果经隐藏全局 __pyadamas$classdeco$C 回写类值。
    cn: str = head_args(n.head)
    ci0: int = cls_find(cn)
    if ci0 < 0 or len(CLASSES[ci0].dec_nodes) == 0:
        return
    dgi: int = gfind(m, "__pyadamas$classdeco$" + cn)
    if dgi < 0:
        unsup("classdeco global missing: " + cn)
    decs: list[Node] = CLASSES[ci0].dec_nodes
    i: int = len(decs) - 1
    val: int = -1
    while i >= 0:
        dn: Node = decs[i]
        fi: int = -1
        if dn.kind == "LEAF" and dn.head[0:5] == "Name(":
            fi = fn_find(m, head_args(dn.head))
        if fi <= 0:
            unsup("class decorator must be a module-level function")
        # stage0 逐个求值装饰器表达式（加载函数值；call.direct 后该 vreg 不再用）。
        gen_expr(m, f, env, dn)
        arg0: int = e_load_global(m, f, dgi, "unknown")
        rty: str = "unknown"
        if fi - 1 < len(m.fn_rets) and m.fn_rets[fi - 1] != "":
            rty = m.fn_rets[fi - 1]
        res: int = e_call_direct(m, f, m.fn_expected[fi - 1], rty, [arg0])
        rc_temp_push_unknown(m, f, res)
        store_global_src(m, f, dgi, res, "unknown")
        val = res
        i -= 1
    # R74 P0：装饰器链结果存类全局（stage0 store_global 口径：unknown 源走
    # rc_inc_unknown/rc_dec_unknown；class 全局此时才登记，全局编号顺序同 stage0）。
    rc_inc_unknown(m, f, val)
    cgi: int = gadd(m, "__pyadamas$class$" + cn, "type[" + cn + "]")
    oldv: int = e_load_global(m, f, cgi, "type[" + cn + "]")
    e_store_global_raw(m, f, cgi, val)
    rc_dec_unknown(m, f, oldv)


def class_val_ty(m: IrMod, env: Env, n: Node) -> str:
    # R71 B06：表达式静态类型是类对象值（type[C]）时返回该文本；否则 ""。
    # 只对安全的接收者形态求类型（Name 的类名/局部槽/全局），不做未知名字求值。
    if n.kind == "LEAF" and n.head[0:5] == "Name(":
        nm: str = head_args(n.head)
        if cls_find(nm) >= 0 and gfind(m, "__pyadamas$class$" + nm) >= 0:
            return "type[" + nm + "]"
        t: str = ""
        vi: int = env.find(nm)
        if vi >= 0:
            t = env.tys[vi]
        else:
            gi: int = gfind(m, nm)
            if gi >= 0:
                t = m.globals_t[gi]
        if t != "":
            t = ty_opt_strip(t)
            if t[0:5] == "type[":
                return t
    return ""


def class_ref_name(m: IrMod, env: Env, n: Node) -> str:
    # R71 B06：issubclass 目标的用户类名（静态类名或类对象值）；"" = 非用户类。
    if n.kind == "LEAF" and n.head[0:5] == "Name(":
        nm: str = head_args(n.head)
        if cls_find(nm) >= 0:
            return nm
    cvt: str = class_val_ty(m, env, n)
    if cvt != "":
        return cvt[5:len(cvt) - 1]
    return ""


def gen_stmt(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # 语句级临时栈水位（stage0 lower/stmt.cpp）：先分配 mark vreg；语句结束若
    # 临时栈净 push 数变了才发 %m = call.rt pa_rc_mark() + cleanup(m)，否则删。
    m.cur_line = n.line
    m.expr_line = n.line
    if f.is_coro == 1:
        gen_stmt_coro_hook(m, f, env, n)
        return
    mark_v: int = fn_alloc(f)
    blk0: int = f.cur
    pos0: int = len(f.blocks[blk0].insts)
    pushes_before: int = f.rc_pushes
    gen_stmt_inner(m, f, env, n)
    if f.rc_pushes == pushes_before:
        return
    r: Rec = Rec()
    r.op = "call.rt"
    r.text = vs(mark_v) + " = call.rt pa_rc_mark()"
    r.dst = mark_v
    r.typ = IR_INT
    r.line = n.line
    f.blocks[blk0].insts.insert(pos0, r)
    if fn_term(f):
        # 终止语句（return/break）：cleanup 由 return 路径的 fn_mark 兜底，
        # 语句 mark 指令仍保留（stage0 stmt() 同口径）。
        return
    rc_cleanup(m, f, mark_v)

def is_empty_list_lit(n: Node) -> int:
    if n.kind == "SEQ" and n.head == "List" and len(n.kids) == 0:
        return 1
    return 0

def is_int_const_leaf(n: Node) -> int:
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return 0
    inner: str = const_inner(n.head)
    if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
        return 0
    if inner == "True" or inner == "False" or inner == "None":
        return 0
    if inner[0:4] == "big " or len(inner) > 3 and inner[len(inner) - 3:] == "u64":
        return 0
    if inner.find(".") >= 0 or inner.find("e") >= 0:
        return 0
    return 1

def is_neg_int_const_leaf(n: Node) -> int:
    # R63 B02：-整型字面量（stage0 的 UnaryOp(USub) 形态）：期望定宽时 un.neg
    # 取期望宽度发射（456 的 `d: i16 = -12345` 口径）。
    if n.kind == "BIN" and n.head[0:8] == "UnaryOp(" and len(n.kids) == 1:
        if head_args(n.head) == "-" and is_int_const_leaf(n.kids[0]) == 1:
            return 1
    return 0

def is_big_typed_lit(n: Node) -> int:
    # stage0 accept_literal_into 目标 Big 的形态：普通整型字面量，或一元 +/- 的
    # 整型字面量（一元节点被定型为 big、操作数仍是 int）。
    # R57 T-COV：u64 大字面量（如 2**63）在 big 标注下也是 typed literal
    # （stage0 按无符号值改写为 CK::Big → const.big）。
    if is_int_const_leaf(n) == 1:
        return 1
    if is_u64_const_leaf(n) == 1:
        return 1
    if n.kind == "BIN" and n.head[0:8] == "UnaryOp(":
        op: str = head_args(n.head)
        if op == "-" or op == "+":
            if len(n.kids) == 1 and is_int_const_leaf(n.kids[0]) == 1:
                return 1
    return 0

def gen_empty_list_want(m: IrMod, f: IrFn, want: str) -> int:
    # stage0 typed_literal：空 list 字面量按标注构造（list.new{} ; list[T]）。
    v: int = e_list_new(m, f, [], want)
    rc_temp_push(m, f, v)
    return v

def gen_list_typed_literal(m: IrMod, f: IrFn, env: Env, n: Node, want: str) -> int:
    # R50：stage0 AnnAssign 的 typed literal（stmt.cpp lower_list_like(want)）——
    # 非空 list 字面量在「目标存储类型与字面量同容器种类」时按 want 构造：
    # 元素按 want 的元素类型 coerce，容器类型用 want（不是字面量自身推出的类型）。
    # 典型：`h: list = [1, 2]` 的 want=list[unknown]（裸 list 注解的洞），
    # 元素 int→unknown 是直通；`x: list[float] = [1, 2]` 元素 int→float 发 convert。
    et: str = want[5:len(want) - 1]
    vals: list[int] = []
    fresh_vals: list[int] = []
    i: int = 0
    while i < len(n.kids):
        ety: str = expr_type(m, env, n.kids[i])
        ev: int = gen_expr(m, f, env, n.kids[i])
        rty: str = et
        if et == "unknown":
            # stage0 coerce(x, unknown)：float→unknown 要 CPYFLOAT 装盒（push_temp
            # any_heap = 保守 temp + fresh，容器构造 take 走这份引用）；其余是
            # 机器字直通，vreg 的静态类型保持元素原类型。
            if ety == IR_FLOAT:
                ev = e_call_rt(m, f, "pa_any_from_f64", "unknown", [ev])
                rc_temp_push_unknown(m, f, ev)
                fresh_add(f, ev)
                # 装盒后 vreg 的静态类型是 unknown（不是 float）：所有权分类必须
                # 走 unknown 域才能命中 fresh_take → 容器构造后的 rc_temp_take。
                # R74 P0 263：此前停在 ety=float，fresh 盒既没 take 也没 retain，
                # 临时栈与容器各释放一次 -> 运行期 rc double-free。
                rty = "unknown"
            else:
                rty = ety
        else:
            ev = coerce(m, f, ev, ety, et)
            if ety == "unknown":
                # stage0 retain_elem 的判据是 coerce 后 vreg 的静态类型：unknown →
                # 带标注元素类型（如 list[Reading] 里塞 Any 值）时 coerce 无指令，
                # vreg 仍按 unknown 记账，retain 走注册表（pa_rc_inc_unknown）。
                rty = "unknown"
        # 所有权类别与 stage0 retain_elem(v, list_kind(want)) 同口径：按 coerce
        # 后 vreg 的静态类型（heap / unknown / 标量）决定 retain。
        if is_heap(rty):
            if fresh_take(f, ev) == 1:
                fresh_vals.append(ev)
            else:
                rc_inc(m, f, ev)
        elif rty == "unknown":
            if fresh_take(f, ev) == 1:
                fresh_vals.append(ev)
            else:
                rc_inc_unknown(m, f, ev)
        vals.append(ev)
        i += 1
    v: int = e_list_new(m, f, vals, want)
    rc_temp_push(m, f, v)
    i = 0
    while i < len(fresh_vals):
        rc_temp_take(m, f, fresh_vals[i])
        i += 1
    return v

def target_want_ty(m: IrMod, env: Env, f: IrFn, tg: Node) -> str:
    # 赋值/标注目标的静态类型（空 list 字面量的期望类型来源）。
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        nm: str = head_args(tg.head)
        # R56：cell 名的存储槽类型是 list[T]，赋值目标类型仍是原类型 T。
        ci_cap: int = idx_in_list(nm, f.cell_names)
        if ci_cap >= 0:
            return f.cell_tys[ci_cap]
        s: int = fn_slot_find(f, nm)
        if s >= 0:
            return f.slot_ty[s]
        gi: int = gfind(m, nm)
        if gi >= 0:
            return m.globals_t[gi]
        vi: int = env.find(nm)
        if vi >= 0:
            return env.tys[vi]
        return ""
    if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
        attr: str = tg.head[11:len(tg.head) - 1]
        bt: str = expr_type(m, env, tg.kids[0])
        ci: int = cls_find(bt)
        if ci < 0:
            return ""
        fi: int = cls_field_find(CLASSES[ci], attr)
        if fi < 0:
            return ""
        return CLASSES[ci].field_tys[fi]
    if tg.kind == "BIN" and tg.head == "Subscript":
        bt2: str = expr_type(m, env, tg.kids[0])
        return container_elem_ty(bt2)
    return ""

def gen_stmt_inner(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    k: str = n.kind
    if k == "LABELED":
        h: str = n.head
        if h == "AnnAssign":
            ty: str = ann_ty(grp(n, "annotation:")[0])
            vals: list[Node] = maybe_grp(n, "value:")
            if len(vals) == 0:
                return
            # R48 P0：裸 `x: list = []` 的注解没有元素类型，但 stage0 typecheck
            # 会按使用点把洞细化（x.append(1) → list[int]），lowering 按**细化后**
            # 的目标类型建表。目标当前类型已是具体 list[T] 时优先用它。
            if is_empty_list_lit(vals[0]) == 1 and ty[0:5] == "list[" and ty[5:len(ty) - 1] == "unknown":
                tgw: Node = grp(n, "target:")[0]
                want1: str = target_want_ty(m, env, f, tgw)
                if want1[0:5] == "list[" and want1[5:len(want1) - 1] != "unknown":
                    ty = want1
            v: int = -1
            vty0: str = ""
            exp0: str = m.expect
            m.expect = ty
            tgw0: Node = grp(n, "target:")[0]
            want_lit: str = ""
            typed_lit: int = 0
            if tgw0.kind == "LEAF" and tgw0.head[0:5] == "Name(":
                want_lit = target_want_ty(m, env, f, tgw0)
            # R50：非空 list 字面量的 typed literal（stage0 stmt.cpp：want = 目标
            # 存储类型，与字面量同容器种类时按 want 构造）。注解本身也是候选。
            if vals[0].kind == "SEQ" and vals[0].head == "List" and len(vals[0].kids) > 0:
                if want_lit[0:5] != "list[":
                    want_lit = ty
                if want_lit[0:5] == "list[":
                    typed_lit = 1
            if is_empty_list_lit(vals[0]) == 1 and ty[0:5] == "list[":
                v = gen_empty_list_want(m, f, ty)
                vty0 = ty
            elif (vals[0].kind == "SEQ" and vals[0].head == "Tuple" and
                    len(vals[0].kids) == 0 and ty_is_tuple_ty(ty) == 1):
                # R60 cov-set：空 tuple 字面量的 typed literal（目标存储类型 want）。
                v = e_tuple_new(m, f, [], ty)
                rc_temp_push(m, f, v)
                vty0 = ty
            elif typed_lit == 1:
                v = gen_list_typed_literal(m, f, env, vals[0], want_lit)
                vty0 = want_lit
            elif is_fixed_wide_ty(ty) == 1 and is_int_const_leaf(vals[0]) == 1:
                # stage0 typed literal：定宽标注下的整型常量直接以该宽度发射
                # （accept_literal_into；u64 大字面量走 gen_expr 的 u64 后缀路径）。
                v = e_const_int_ty(m, f, int(const_inner(vals[0].head)), ty)
                vty0 = ty
            elif ty == "big" and is_big_typed_lit(vals[0]) == 1:
                # R39 G10：big 标注下的整型字面量 → const.big（stage0 desugar
                # fold_big_ann 的折叠形态；负字面量是 const.big + pa_big_neg）。
                v = gen_big_ann_value(m, f, env, vals[0])
                vty0 = "big"
            else:
                v = gen_expr(m, f, env, vals[0])
                vty0 = expr_type(m, env, vals[0])
                # R63 B02：期望定宽的「-整型字面量」由 UnaryOp 发射成定宽 un.neg，
                # 这里把静态类型同步成目标宽度（否则会多发一条恒等 convert）。
                if vty0 == IR_INT and is_fixed_wide_ty(ty) == 1 and is_neg_int_const_leaf(vals[0]) == 1:
                    vty0 = ty
            m.expect = exp0
            gen_assign_to(m, f, env, grp(n, "target:")[0], v, vty0)
            return
        if h == "Assign":
            vals2: list[Node] = grp(n, "value:")
            v2: int = -1
            vty2: str = ""
            want0: str = ""
            tg_first: Node = Node()
            ntgt: int = 0
            jw: int = 0
            while jw < len(n.groups):
                if n.groups[jw].label == "target:":
                    ntgt += 1
                    tg_first = n.groups[jw].kids[0]
                jw += 1
            if ntgt == 1:
                want0 = target_want_ty(m, env, f, tg_first)
            exp2: str = m.expect
            expt: str = ""
            if ntgt == 1:
                expt = assign_target_ty(m, env, tg_first)
                if expt != "":
                    m.expect = expt
                if want0 == "":
                    want0 = expt
            is_attr_tg: int = 0
            if ntgt == 1 and tg_first.kind == "BIN" and tg_first.head[0:11] == "Attribute(.":
                is_attr_tg = 1
            if is_empty_list_lit(vals2[0]) == 1 and want0[0:5] == "list[":
                v2 = gen_empty_list_want(m, f, want0)
                vty2 = want0
            elif is_fixed_wide_ty(want0) == 1 and is_int_const_leaf(vals2[0]) == 1:
                # R63 B02：已有定宽目标的赋值 = typed literal（stage0 accept_literal_into）。
                v2 = e_const_int_ty(m, f, int(const_inner(vals2[0].head)), want0)
                vty2 = want0
            elif typed_container_want(m, f, env, vals2[0], ntgt, want0) == 1:
                v2 = TW_V[len(TW_V) - 1]
                vty2 = TW_T[len(TW_T) - 1]
            elif expt == "big" and is_attr_tg == 1 and is_big_typed_lit(vals2[0]) == 1:
                # R39 G10：stage0 对定宽/big 字段目标的字面量做 accept_literal_into；
                # 属主字段目标的整型字面量直接以 const.big 发射。
                v2 = gen_big_value(m, f, env, vals2[0])
                vty2 = "big"
            else:
                v2 = gen_expr(m, f, env, vals2[0])
                vty2 = expr_type(m, env, vals2[0])
            m.expect = exp2
            j: int = 0
            while j < len(n.groups):
                if n.groups[j].label == "target:":
                    gen_assign_to(m, f, env, n.groups[j].kids[0], v2, vty2)
                j += 1
            return
        if h[0:10] == "AugAssign(":
            gen_augassign(m, f, env, n)
            return
        unsup("statement " + h)
    if k == "IF":
        gen_if(m, f, env, n)
        return
    if k == "WHILE":
        gen_while(m, f, env, n)
        return
    if k == "FOR":
        gen_for(m, f, env, n)
        return
    if k == "TRY":
        gen_try(m, f, env, n)
        return
    if k == "WITH":
        gen_with(m, f, env, n)
        return
    if k == "BIN":
        if n.head == "ExprStmt":
            gen_expr(m, f, env, n.kids[0])
            return
        if n.head == "Raise":
            gen_raise(m, f, env, n)
            return
        if n.head == "Assert":
            gen_assert(m, f, env, n)
            return
        if n.head == "Delete":
            gen_delete(m, f, env, n)
            return
        if n.head == "Return":
            if f.is_coro == 1:
                gen_return_coro_hook(m, f, env, n)
                return
            rv2: int = -1
            rty2: str = IR_NONE
            if len(n.kids) > 0:
                if is_empty_list_lit(n.kids[0]) == 1 and f.ret[0:5] == "list[":
                    rv2 = gen_empty_list_want(m, f, f.ret)
                    rty2 = f.ret
                elif is_fixed_wide_ty(f.ret) == 1 and is_int_const_leaf(n.kids[0]) == 1:
                    # R63 B02：定宽返回类型的整型字面量直接以该宽度发射。
                    rv2 = e_const_int_ty(m, f, int(const_inner(n.kids[0].head)), f.ret)
                    rty2 = f.ret
                elif f.ret == "big" and is_big_typed_lit(n.kids[0]) == 1:
                    # R39 G10：返回类型 big 的字面量 → const.big（accept_literal_into）。
                    rv2 = gen_big_value(m, f, env, n.kids[0])
                    rty2 = "big"
                else:
                    rv2 = gen_expr(m, f, env, n.kids[0])
                    rty2 = expr_type(m, env, n.kids[0])
                if f.ret != IR_NONE:
                    rv2 = coerce(m, f, rv2, rty2, f.ret)
                # R62 T-COV B18：判据 = coerce 后 vreg 静态类型（stage0 vreg_ty）。
                rtv2: str = own_ret_ty(f, rv2, rty2)
                # R59 T-COV：unknown 源按 stage0 own_return_value 发 RcIncUnknown。
                if rtv2 == "unknown":
                    rc_inc_unknown(m, f, rv2)
                elif is_heap(rtv2):
                    # own_return_value：fresh 值 take 转移（净 push 不减，与
                    # stage0 的直接 rc_temp_take 同口径），其余 retain 一份。
                    if fresh_take(f, rv2) == 1:
                        rc_temp_take(m, f, rv2)
                    else:
                        rc_inc(m, f, rv2)
            emit_cleanup_exits(m, f, env, 0)
            if f.rc_pushes > 0 and f.fn_mark >= 0:
                rc_cleanup(m, f, f.fn_mark)
                f.fn_mark_used = 1
            record_early_site(m, f)
            release_heap_slots(m, f)
            e_return(m, f, rv2)
            return
        unsup("statement " + n.head)
    if k == "LEAF":
        if n.head[0:7] == "Import ":
            # R45 网关：native 模块 import 只是名字声明，stage0 -O0 IR 不发指令
            #（语句级 mark vreg 空洞仍消耗一个，由 gen_stmt 统一分配）；别名/
            # 合法性已在 mod_scan_imports 校验。非 native 模块这里再兜底一次
            #（函数内 import 不走预扫描），保证不静默接受 import.module 形态。
            # R46：纯 Python stdlib 源模块（ModuleKind::Python）走模块编译管线
            #（pymod_gen_import：登记别名 + 发 import.module，stage0 同口径）。
            if pymod_gen_import(m, f, n) == 1:
                return
            nimp: int = mod_import_items(n.head)
            # R60 T-COV B04：函数体内 import 原生模块（不走模块级预扫描）也要
            # 登记别名，否则函数内的 collections.Counter(...) 解析不到模块。
            ia0: int = 0
            while ia0 < nimp:
                mod_alias_add(MOD_ITEM_N[ia0], MOD_ITEM_M[ia0])
                ia0 += 1
            return
        if n.head[0:11] == "ImportFrom(":
            # R45 网关：native from-import。函数名绑定无 IR（stage0 同口径）；
            # 常量在 import 语句处初始化模块级全局（const + store.global）。
            # R49：纯 Python 模块 from-import（成员绑定全局 + 初始化 IR）。
            if lg_emit_dc_import(m, f, n) == 1:
                return
            if pymod_fromimport(m, f, n, env) == 1:
                return
            mod0: str = n.head[11:len(n.head) - 1]
            if mod0 == "":
                unsup("from-import (relative)")
            if mod_is_native(mod0) == 0:
                unsup("from-import " + mod0)
            labs0: list[str] = n.labels
            if len(labs0) == 1:
                if labs0[0] == "*":
                    unsup("from-import " + mod0 + " *")
            j0: int = 0
            while j0 < len(labs0):
                nm0: str = labs0[j0]
                if natcls_ctor_row(mod0, nm0) != "" or natcls_modfn_row(mod0, nm0) != "":
                    # R57 T-COV B04：原生类构造器 / 原生模块函数：编译期别名，无 IR。
                    pass
                elif coll_is_member(mod0, nm0) == 1:
                    # R60 T-COV B04：collections 构造型成员（Counter/defaultdict/
                    # OrderedDict）：编译期别名，无 IR（stage0 from-import 同口径）。
                    # 函数体内 from-import 不走模块级预扫描，这里补登记绑定名。
                    bnm: str = nm0
                    if j0 < len(n.imp_names):
                        bnm = n.imp_names[j0]
                    coll_imp_add(bnm, nm0)
                    pass
                elif mod0 == "os.path" and nm0 == "join":
                    pass
                elif mod0 == "asyncio" and asyncio_imp_ty(nm0) != "":
                    # R59 B07：asyncio 成员（run/sleep/gather/Future/...）的函数名
                    # 绑定无 IR（stage0 编译期 native 别名同口径）。
                    pass
                elif mod_fn_row(mod0, nm0) == "":
                    if mod_const_row(mod0, nm0) == "":
                        unsup("from-import " + mod0 + " member " + nm0)
                    if mod_is_toplevel_label(f.label) == 0:
                        unsup("from-import " + mod0 + " member " + nm0 +
                              " (函数内常量导入未建模)")
                    gv: int = mod_const_emit(m, f, mod0, nm0)
                    gi0: int = gfind(m, nm0)
                    if gi0 < 0:
                        unsup("from-import " + mod0 + " member " + nm0)
                    store_global(m, f, gi0, gv)
                elif mod_is_toplevel_label(f.label) == 0:
                    # 函数内 from-import 函数名：stage0 无 IR（编译期别名），接受。
                    pass
                j0 += 1
            return
        if n.head[0:7] == "Global ":
            # global 声明只在类型检查阶段生效：stage0 的 -O0 IR 不发射指令，但语句级
            # mark vreg 空洞仍消耗一个 vreg（与 lower/stmt.cpp 的每语句 mark 同口径）。
            return
        if n.head == "Pass":
            return
        if n.head == "Break":
            if len(f.loops_end) == 0:
                unsup("break outside loop")
            # stage0 stmt.cpp Break：先跑到本循环进入点的 cleanup（含零开销
            # try 的 eh_leave + finalbody 早退块），再跳循环出口。
            if len(f.loops_ck) > 0:
                emit_cleanup_exits(m, f, env,
                                   f.loops_ck[len(f.loops_ck) - 1])
            e_jump(m, f, f.loops_end[len(f.loops_end) - 1])
            return
        if n.head == "Continue":
            if len(f.loops_cont) == 0:
                unsup("continue outside loop")
            if len(f.loops_ck) > 0:
                emit_cleanup_exits(m, f, env,
                                   f.loops_ck[len(f.loops_ck) - 1])
            e_jump(m, f, f.loops_cont[len(f.loops_cont) - 1])
            return
        unsup("statement leaf " + n.head)
    if k == "FUNCDEF":
        gen_funcdef(m, f, n)
        return
    if k == "CLASSDEF":
        gen_classdef(m, f, env, n)
        gen_class_decos(m, f, env, n)
        return
    unsup("statement kind " + k)

def gen_funcdef(m: IrMod, f: IrFn, n: Node) -> None:
    nm: str = head_args(n.head)
    fi: int = fn_find(m, nm)
    if f.idx != 0:
        # 嵌套 def 允许跨作用域重名：用「名字 + 当前编译下标」唯一确定表项。
        fi = fn_find_at(m, nm, len(m.funcs))
    if fi <= 0:
        unsup("function not precomputed: " + nm)
    fidx: int = m.fn_expected[fi - 1]
    if len(m.funcs) != fidx:
        unsup("function index order mismatch: " + nm)
    # R59 T-COV B08：生成器与协程都占两个函数槽，先用种类标记分流。
    if fi - 1 < len(m.fn_gen) and m.fn_gen[fi - 1] == 1:
        gen_funcdef_gen_hook(m, f, n, nm, fi, fidx)
        return
    if m.fn_async[fi - 1] == 1:
        gen_funcdef_async_hook(m, f, n, nm, fi, fidx)
        return
    fty: str = fn_fty(m, fi)
    if f.idx == 0:
        # 模块级 def：绑定到同名全局（stage0 lower_funcdef 的无捕获分支：
        # func.addr 静态闭包 + store_global 的 RC 口径）。
        compile_fn(m, n, fi, 0, [], [])
        fv: int = e_func_addr(m, f, fidx, fty)
        gi: int = gfind(m, nm)
        if gi < 0:
            unsup("function global not found: " + nm)
        store_global(m, f, gi, fv)
        return
    # 嵌套 def：函数编译 + 局部槽绑定（R56 段 lower_closure.py）。
    emit_nested_bind(m, f, n, fidx, fty)

def compile_fn(m: IrMod, n: Node, fi: int, nested: int, caps: list[str], captys: list[str]) -> None:
    nm: str = m.fn_names[fi - 1]
    fidx: int = m.fn_expected[fi - 1]
    f: IrFn = IrFn(fidx, nm + "_" + str(fidx), m.fn_rets[fi - 1])
    # R56 T-COV-2：自引用 / 捕获 env 登记 / 有捕获自递归 fail-closed。
    closure_setup(m, f, n, nested, fi, caps, captys)
    m.funcs.append(f)
    # R71 qdebt：stage0 合成 ctor 泄漏的 EarlyReleaseSite 由下一个
    # compile_function_body 消费（见 lower_borrow.leak_early_site）。
    consume_leaks(m, f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    pn: list[str] = abi_param_names(n)
    # R56 covunk：形参类型取预计算表（裸 list 洞已按调用点证据填充）；
    # 不能重解码注解，否则函数体仍按未填充的 list[unknown] 降级。
    pt: list[str] = m.fn_params[fi - 1]
    f.pnames = pn
    env: Env = Env()
    i: int = 0
    while i < len(pn):
        s: int = fn_slot_new(f, pt[i])
        f.slot_names[s] = pn[i]
        f.params.append(s)
        f.param_ty.append(pt[i])
        env.set(pn[i], pt[i])
        env_ann_add(env, pn[i])
        i += 1
    # R69 qdebt：*args 形参槽的 **load.slot 表达式类型**是 tuple[T, ...]（stage0
    # load_slot(slot, expr_type)：typecheck 的 vararg 类型；槽本身仍按 list[T]
    # 存储，slots 行不变）。记槽号供 Name 读取点换类型文本。
    i = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "vararg":
            sv: int = fn_slot_find(f, a.name)
            if sv >= 0:
                f.vararg_slots.append(sv)
        i += 1
    # 捕获名字按原类型进环境（读取点按 env 索引解码）。
    i = 0
    while i < len(f.caps):
        env.set(f.caps[i], f.cap_tys[i])
        i += 1
    body: list[Node] = grp(n, "body:")
    hn: list[str] = []
    hoist_collect(body, hn)
    gnames: list[str] = []
    collect_global_names(body, gnames)
    if len(gnames) > 0:
        hn2: list[str] = []
        ig: int = 0
        while ig < len(hn):
            isg: int = 0
            jg: int = 0
            while jg < len(gnames):
                if gnames[jg] == hn[ig]:
                    isg = 1
                jg += 1
            if isg == 0:
                hn2.append(hn[ig])
            ig += 1
        hn = hn2
    refine_empty_locals(m, env, body, gnames)
    infer_stmts(m, env, body)
    # R56 T-COV-2：捕获分析（子函数 env + 本函数 cell 集合，字典序；lower_closure）。
    compute_child_caps(m, env, names_all_of(pn, hn), body, f)
    prealloc_param_cells(f, pn)
    order: list[str] = um_order(all_names(pn, hn))
    i = 0
    while i < len(order):
        nm2: str = order[i]
        if idx_in_list(nm2, pn) < 0:
            alloc_local_slot(env, f, nm2)
        i += 1
    alloc_env_slot(f)
    # stage0 形参序言/入口 mark 的行注记 = 函数定义行（lambda 合成函数取其
    # 表达式行；普通 def 与父语句行一致，不改变既有形态）。
    m.cur_line = n.line
    f.fn_mark = fn_alloc(f)  # fn_mark（不产生临时值时只剩 vreg 空洞 %0）
    # 堆形参入口 retain/release 的最终形态由「函数体是否写过」决定。
    f.param_stored = param_stored_list(pn, pt, body)
    emit_param_prolog(m, f)
    # R56：cell 创建（stage0 create_cells，位置在形参序言之后、函数体之前）。
    emit_cells(m, f)
    gen_stmts(m, f, env, body)
    if not fn_term(f):
        if f.rc_pushes > 0 and f.fn_mark >= 0:
            rc_cleanup(m, f, f.fn_mark)
            f.fn_mark_used = 1
        record_early_site(m, f)
        release_heap_slots(m, f)
        e_return(m, f, -1)
    if f.fn_mark_used == 1 or (fn_term(f) == 1 and f.rc_pushes > 0):
        # 函数入口的水位 mark：rc_pushes>0 时保留（stage0 lower.cpp 同判据）。
        r0: Rec = Rec()
        r0.op = "call.rt"
        r0.text = vs(f.fn_mark) + " = call.rt pa_rc_mark()"
        r0.dst = f.fn_mark
        r0.typ = IR_INT
        r0.line = n.line
        f.blocks[0].insts.insert(0, r0)


def for_fix_after_refine(m: IrMod, stmts: list[Node], env: Env) -> None:
    # R73 P0：模块级空 dict 的键/值洞在 refine_empty_globals 之后才定型，
    # 而 for-target 全局的类型退化在 infer_module_globals 期间按**未细化**口径
    # 已算过（stage0 typecheck 是「先回填洞、后 hoist_globals」，顺序相反）。
    # 这里按细化后的可迭代类型重跑 for-target 登记：只把已具体化的冲突类型
    # 退化成 unknown（stage0 declare 同口径），其它全局不动。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "FOR":
            tgf: Node = grp(st, "target:")[0]
            itf: Node = grp(st, "iter:")[0]
            ftyf: str = ""
            try:
                ityf: str = expr_type(m, env, itf)
                if ty_is_dict_ty(ityf) == 1 or ty_is_set_ty(ityf) == 1:
                    ftyf = keyed_elem_ty(ityf)
                elif ty_is_list_ty(ityf) == 1:
                    ftyf = list_inner_ty(ityf)
                elif ty_is_tuple_ty(ityf) == 1:
                    ftyf = tuple_iter_elem_ty(ityf)
            except ValueError:
                ftyf = ""
            if ftyf != "":
                for_target_infer_globals(m, env, tgf, ftyf)
            j: int = 0
            while j < len(st.groups):
                for_fix_after_refine(m, st.groups[j].kids, env)
                j += 1
        elif k == "IF" or k == "WHILE" or k == "TRY" or k == "WITH":
            j2: int = 0
            while j2 < len(st.groups):
                for_fix_after_refine(m, st.groups[j2].kids, env)
                j2 += 1
        i += 1
