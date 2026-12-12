# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_call2.py —— R56：lower_call.py 尾段按原行序切出（covunk 数值/devirt 面接入后超 1200 行硬限；纯文本切片）。
# 顺序契约：lower_call.py → lower_call2.py → lower_fill.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
                unsup("statement " + h)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    hoist_collect(st.groups[j].kids, out)
                elif st.groups[j].label == "orelse:":
                    # stage0 typecheck 的 hoist 走 if/else 两个体：else 里
                    # 首次绑定的局部名也必须进槽集合（否则赋值落到全局表）。
                    hoist_collect(st.groups[j].kids, out)
                j += 1
        elif k == "WHILE":
            hoist_collect(grp(st, "body:"), out)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                hoist_collect(og, out)
        elif k == "FOR":
            hoist_add_target(grp(st, "target:")[0], out)
            hoist_collect(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                hoist_collect(og2, out)
        elif k == "FUNCDEF":
            # R56 T-COV-2：嵌套 def 在**外层**函数里是一个局部名绑定（func 类型
            # 槽）；它的函数体属于被嵌套函数自己，不在外层 hoist。
            hoist_add_name(head_args(st.head), out)
        elif k == "TRY":
            hoist_collect(grp(st, "body:"), out)
            j = 0
            while j < len(st.groups):
                if st.groups[j].label[0:7] == "except ":
                    hoist_collect(st.groups[j].kids, out)
                elif st.groups[j].label == "finally:":
                    hoist_collect(st.groups[j].kids, out)
                j += 1
            hoist_collect(st.elsebody, out)
        elif k == "LEAF" and st.head[0:11] == "ImportFrom(":
            # R60 T-COV B04：函数体内 from-import collections 构造型成员在 stage0
            # 是局部 func 绑定槽（无 IR）；名字参与 um_order 槽序。
            md1: str = st.head[11:len(st.head) - 1]
            j1: int = 0
            while j1 < len(st.labels):
                if coll_is_member(md1, st.labels[j1]) == 1:
                    nm1: str = st.labels[j1]
                    if j1 < len(st.imp_names):
                        nm1 = st.imp_names[j1]
                    hoist_add_name(nm1, out)
                j1 += 1
        elif k == "WITH":
            # R50：stage0 typecheck hoist_for_locals 的 With：先 as 目标名，
            # 再 with.body。
            j = 0
            while j < len(st.labels):
                hoist_add_target(with_name_node(st.labels[j]), out)
                j += 1
            j = 0
            while j < len(st.groups):
                hoist_collect(st.groups[j].kids, out)
                j += 1
        i += 1


def written_names_add(tg: Node, out: list[str]) -> None:
    # 函数体内的 StoreSlot 目标名（属性/下标目标不是槽写）。
    if tg.kind == "BIN":
        return
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        return
    nm: str = head_args(tg.head)
    i: int = 0
    while i < len(out):
        if out[i] == nm:
            return
        i += 1
    out.append(nm)


def written_names(stmts: list[Node], out: list[str], mode: int) -> None:
    # 本子集可能写槽的名字来源：Assign/AnnAssign/AugAssign 目标、for 目标，
    # 以及 if/while/for 的各分支体。mode：0=全部、1=只算重绑定写（排除
    # AugAssign）、2=只算 AugAssign 写。R56 covmod：list 的 +=/*= 是原地
    # 操作（stage0 不把它当堆形参重绑定），str/bytes 的增量赋值仍是重绑定。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                if mode != 2:
                    j: int = 0
                    while j < len(st.groups):
                        if st.groups[j].label == "target:":
                            written_names_add(st.groups[j].kids[0], out)
                        j += 1
            elif h == "AnnAssign":
                if mode != 2:
                    written_names_add(grp(st, "target:")[0], out)
            elif h[0:10] == "AugAssign(":
                if mode != 1:
                    written_names_add(grp(st, "target:")[0], out)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                gl: str = st.groups[j].label
                if gl == "body:" or gl == "orelse:":
                    written_names(st.groups[j].kids, out, mode)
                j += 1
        elif k == "WHILE":
            written_names(grp(st, "body:"), out, mode)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                written_names(og, out, mode)
        elif k == "FOR":
            if mode != 2:
                written_names_add(grp(st, "target:")[0], out)
            written_names(grp(st, "body:"), out, mode)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                written_names(og2, out, mode)
        elif k == "WITH":
            # R50：with ... as x 写 x（同 hoist 顺序：as 名 → body）。
            if mode != 2:
                j = 0
                while j < len(st.labels):
                    written_names_add(with_name_node(st.labels[j]), out)
                    j += 1
            j = 0
            while j < len(st.groups):
                written_names(st.groups[j].kids, out, mode)
                j += 1
        i += 1


def name_in_list(xs: list[str], nm: str) -> int:
    i: int = 0
    while i < len(xs):
        if xs[i] == nm:
            return 1
        i += 1
    return 0


def param_stored_list(pn: list[str], pt: list[str], body: list[Node]) -> list[int]:
    # 被函数体写过的堆形参（形参序号）→ f.param_stored。
    w: list[str] = []
    written_names(body, w, 0)
    wn: list[str] = []
    written_names(body, wn, 1)
    wa: list[str] = []
    written_names(body, wa, 2)
    out: list[int] = []
    i: int = 0
    while i < len(pn):
        if is_heap(pt[i]) == 1:
            stored: int = name_in_list(w, pn[i])
            # list 形参只有「原地 +=/*=」时不算重绑定（stage0 不 retain）。
            if (ty_is_list_ty(pt[i]) == 1 and name_in_list(wn, pn[i]) == 0 and
                    name_in_list(wa, pn[i]) == 1):
                stored = 0
            if stored == 1:
                out.append(i)
        i += 1
    return out


def emit_param_prolog(m: IrMod, f: IrFn) -> None:
    # stage0 inc_params：入口按形参序对每个堆形参发 `load.slot + pa_rc_inc`；
    # 只读形参这一对随后被 finalize_param_borrows 删除（只剩 load 的 vreg
    # 空洞），被写过的形参保留。两种形态各消耗一个 vreg，编号必须一致。
    f.param_slots = f.params
    i: int = 0
    while i < len(f.param_ty):
        if is_heap(f.param_ty[i]) == 1:
            if param_slot_stored(f, f.params[i]) == 1:
                lv: int = e_load_slot(m, f, f.params[i], f.param_ty[i])
                rc_inc(m, f, lv)
            else:
                fn_alloc(f)
        elif f.param_ty[i] == "unknown":
            # R57 T-COV covinf：unknown 形参归形参槽所有（stage0 inc_params 的
            # unknown 分支）：入口永远 retain（finalize_param_borrows 只删堆形态），
            # 出口 release_slots 按 owned 发 dec_unknown + 清零。
            lvu: int = e_load_slot(m, f, f.params[i], "unknown")
            rc_inc_unknown(m, f, lvu)
            f.slot_owned[f.params[i]] = 1
        i += 1


def collect_global_names(stmts: list[Node], out: list[str]) -> None:
    # 函数体内的 global 声明：这些名字不得在局部提升（stage0 typecheck 的
    # hoist_globals 同口径）。本子集只用于把 global 名字从局部槽集合里排除。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LEAF" and st.head[0:7] == "Global ":
            j: int = 0
            while j < len(st.imp_names):
                nmg: str = st.imp_names[j]
                v: int = 0
                foundg: int = 0
                while v < len(out):
                    if out[v] == nmg:
                        foundg = 1
                    v += 1
                if foundg == 0:
                    out.append(nmg)
                j += 1
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    collect_global_names(st.groups[j].kids, out)
                j += 1
        elif k == "WHILE":
            collect_global_names(grp(st, "body:"), out)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                collect_global_names(og, out)
        elif k == "FOR":
            collect_global_names(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                collect_global_names(og2, out)
        elif k == "TRY":
            collect_global_names(grp(st, "body:"), out)
            j = 0
            while j < len(st.groups):
                if st.groups[j].label[0:7] == "except ":
                    collect_global_names(st.groups[j].kids, out)
                elif st.groups[j].label == "finally:":
                    collect_global_names(st.groups[j].kids, out)
                j += 1
            collect_global_names(st.elsebody, out)
        i += 1


def gen_range_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower/builtin/builtin_seq.cpp range() 的 -O0 指令序：
    #   start=const0 → 求值 arg0 → step=const1 → (2+ 参时 start/stop 轮换) →
    #   3 参时再求值 step；最后 pa_range_new(start, stop, step)（push_temp）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 3:
        unsup("range() 参数个数")
    start: int = e_const_int(m, f, 0)
    stop: int = gen_expr(m, f, env, args[0])
    at0: str = expr_type(m, env, args[0])
    stop = coerce(m, f, stop, at0, IR_INT)
    step: int = e_const_int(m, f, 1)
    if len(args) >= 2:
        start = stop
        stop = gen_expr(m, f, env, args[1])
        at1: str = expr_type(m, env, args[1])
        stop = coerce(m, f, stop, at1, IR_INT)
    if len(args) == 3:
        step = gen_expr(m, f, env, args[2])
        at2: str = expr_type(m, env, args[2])
        step = coerce(m, f, step, at2, IR_INT)
    v: int = e_call_rt(m, f, "pa_range_new", "range[int]", [start, stop, step])
    rc_temp_push_borrowed(m, f, v)
    return v


def dict_get_ty(m: IrMod, env: Env, n: Node, bty: str) -> str:
    # stage0 method_containers.cpp dict.get：两参形态直接返回 dict 值类型
    # （DictGetOr）；单参返回可选值类型（DictGetOpt，stage0 的 mk_optional(vt)）。
    ad: list[Node] = maybe_grp(n, "args:")
    if len(ad) == 1:
        return dict_val_ty(bty) + " | None"
    if len(ad) != 2:
        unsup("dict.get 参数个数")
    return dict_val_ty(bty)


def gen_dict_get(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, bty: str) -> int:
    # stage0 method_containers.cpp：recv 先求值，key/default 依次 coerce 到
    # dict 的键/值类型；单参 → pa_dict_get_opt(recv, key)，两参 →
    # pa_dict_get_or(recv, key, default)。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1 and len(args) != 2:
        unsup("dict.get 参数个数")
    kt: str = dict_key_ty(bty)
    vt: str = dict_val_ty(bty)
    base: int = gen_expr(m, f, env, fn0.kids[0])
    kty: str = expr_type(m, env, args[0])
    kv: int = gen_expr(m, f, env, args[0])
    kv = coerce(m, f, kv, kty, kt)
    if len(args) == 1:
        return e_call_rt(m, f, "pa_dict_get_opt", vt + " | None", [base, kv])
    dty: str = expr_type(m, env, args[1])
    dv: int = gen_expr(m, f, env, args[1])
    dv = coerce(m, f, dv, dty, vt)
    return e_call_rt(m, f, "pa_dict_get_or", vt, [base, kv, dv])


def bytes_method_ret_ty(attr: str) -> str:
    # R61 T-COV B14：stage0 lower/method/method_str.cpp lower_method_bytes 的
    # 返回类型（bytes 方法在字节层面复用 str 的 StrOp 操作码，只有结果标 bytes）。
    if attr == "hex" or attr == "decode":
        return IR_STR
    if (attr == "upper" or attr == "lower" or attr == "capitalize" or
            attr == "title" or attr == "swapcase" or attr == "strip" or
            attr == "lstrip" or attr == "rstrip" or attr == "replace" or
            attr == "join"):
        return "bytes"
    if attr == "split":
        return "list[bytes]"
    if attr == "find" or attr == "rfind" or attr == "rindex" or attr == "count":
        return IR_INT
    if attr == "isascii" or attr == "startswith" or attr == "endswith":
        return IR_BOOL
    unsup("bytes method ." + attr)
    return ""


def bm_arity(attr: str, args: list[Node], lo: int, hi: int) -> None:
    if len(args) < lo or len(args) > hi:
        unsup("bytes." + attr + " arity")


def bm_arg_bytes(m: IrMod, f: IrFn, env: Env, args: list[Node], i: int,
                 attr: str) -> int:
    if i >= len(args):
        unsup("bytes." + attr + " missing bytes argument")
    t: str = expr_type(m, env, args[i])
    if t != IR_STR and t != "bytes":
        unsup("bytes." + attr + " bytes argument type")
    return gen_expr(m, f, env, args[i])


def bm_arg_int(m: IrMod, f: IrFn, env: Env, args: list[Node], i: int,
               dflt: int, attr: str) -> int:
    if i >= len(args):
        return e_const_int(m, f, dflt)
    t: str = expr_type(m, env, args[i])
    if t != IR_INT and t != IR_BOOL:
        unsup("bytes." + attr + " int argument type")
    return coerce(m, f, gen_expr(m, f, env, args[i]), t, IR_INT)


def emit_bytes_method(m: IrMod, f: IrFn, recv: int, op: int, ret: str,
                      a0: int, a1: int, a2: int) -> int:
    # stage0 lower_method_bytes 的 emit lambda：与 emit_str_method 同形，
    # 只是符号是 pa_bytes_method（实参里缺省位补 const 0）。
    opv: int = e_const_int(m, f, op)
    if a0 < 0:
        a0 = e_const_int(m, f, 0)
    if a1 < 0:
        a1 = e_const_int(m, f, 0)
    if a2 < 0:
        a2 = e_const_int(m, f, 0)
    v: int = e_call_rt(m, f, "pa_bytes_method", ret, [recv, opv, a0, a1, a2])
    if is_heap(ret) == 1:
        rc_temp_push_borrowed(m, f, v)
    return v


def gen_bytes_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                          attr: str) -> int:
    # R61 T-COV B14：bytes 方法面（stage0 lower_method_bytes；op 码与 str 的
    # StrOp 同值）。decode 由 lower_call.py 的既有分支先处理。
    args: list[Node] = maybe_grp(n, "args:")
    ret: str = bytes_method_ret_ty(attr)
    if attr == "hex":
        bm_arity(attr, args, 0, 0)
        recvh: int = gen_expr(m, f, env, fn0.kids[0])
        vh: int = e_call_rt(m, f, "pa_bytes_hex", IR_STR, [recvh])
        rc_temp_push_borrowed(m, f, vh)
        return vh
    if (attr == "upper" or attr == "lower" or attr == "capitalize" or
            attr == "title" or attr == "swapcase"):
        bm_arity(attr, args, 0, 0)
        op0: int = 0
        if attr == "lower":
            op0 = 1
        elif attr == "capitalize":
            op0 = 21
        elif attr == "title":
            op0 = 22
        elif attr == "swapcase":
            op0 = 36
        recv0: int = gen_expr(m, f, env, fn0.kids[0])
        return emit_bytes_method(m, f, recv0, op0, ret, -1, -1, -1)
    if attr == "strip" or attr == "lstrip" or attr == "rstrip":
        bm_arity(attr, args, 0, 1)
        base: int = 2
        if attr == "lstrip":
            base = 3
        elif attr == "rstrip":
            base = 4
        recv1: int = gen_expr(m, f, env, fn0.kids[0])
        if len(args) == 0:
            return emit_bytes_method(m, f, recv1, base, ret, -1, -1, -1)
        chars: int = bm_arg_bytes(m, f, env, args, 0, attr)
        return emit_bytes_method(m, f, recv1, base + 3, ret, chars, -1, -1)
    if attr == "replace":
        bm_arity(attr, args, 2, 3)
        recv2: int = gen_expr(m, f, env, fn0.kids[0])
        old: int = bm_arg_bytes(m, f, env, args, 0, attr)
        nw: int = bm_arg_bytes(m, f, env, args, 1, attr)
        cnt: int = bm_arg_int(m, f, env, args, 2, -1, attr)
        return emit_bytes_method(m, f, recv2, 11, ret, old, nw, cnt)
    if attr == "split":
        bm_arity(attr, args, 0, 2)
        recv3: int = gen_expr(m, f, env, fn0.kids[0])
        if len(args) == 0:
            return emit_bytes_method(m, f, recv3, 8, ret, -1, -1, -1)
        sep: int = bm_arg_bytes(m, f, env, args, 0, attr)
        mx: int = bm_arg_int(m, f, env, args, 1, -1, attr)
        return emit_bytes_method(m, f, recv3, 9, ret, sep, mx, -1)
    if attr == "find" or attr == "rfind" or attr == "rindex":
        bm_arity(attr, args, 1, 3)
        opf: int = 12
        if attr == "rfind":
            opf = 13
        elif attr == "rindex":
            opf = 35
        recv4: int = gen_expr(m, f, env, fn0.kids[0])
        sub: int = bm_arg_bytes(m, f, env, args, 0, attr)
        st4: int = bm_arg_int(m, f, env, args, 1, 0, attr)
        en4: int = bm_arg_int(m, f, env, args, 2, 9223372036854775807, attr)
        return emit_bytes_method(m, f, recv4, opf, ret, sub, st4, en4)
    if attr == "isascii":
        bm_arity(attr, args, 0, 0)
        recv5: int = gen_expr(m, f, env, fn0.kids[0])
        return emit_bytes_method(m, f, recv5, 34, ret, -1, -1, -1)
    if attr == "count":
        bm_arity(attr, args, 1, 1)
        recv6: int = gen_expr(m, f, env, fn0.kids[0])
        sub6: int = bm_arg_bytes(m, f, env, args, 0, attr)
        return emit_bytes_method(m, f, recv6, 16, ret, sub6, -1, -1)
    if attr == "startswith" or attr == "endswith":
        bm_arity(attr, args, 1, 1)
        op7: int = 14
        if attr == "endswith":
            op7 = 15
        recv7: int = gen_expr(m, f, env, fn0.kids[0])
        pfx: int = bm_arg_bytes(m, f, env, args, 0, attr)
        return emit_bytes_method(m, f, recv7, op7, ret, pfx, -1, -1)
    if attr == "join":
        bm_arity(attr, args, 1, 1)
        oty_j: str = expr_type(m, env, args[0])
        if ty_is_list_ty(oty_j) == 0 and ty_is_tuple_ty(oty_j) == 0:
            unsup("bytes.join() argument type " + oty_j)
        recv8: int = gen_expr(m, f, env, fn0.kids[0])
        parts: int = gen_expr(m, f, env, args[0])
        return emit_bytes_method(m, f, recv8, 10, ret, parts, -1, -1)
    unsup("bytes method ." + attr)
    return 0


def pymod_box_unknown_float_args(m: IrMod, f: IrFn, params: list[str],
                                 hasv: list[int], atys: list[str],
                                 argv: list[int]) -> None:
    # stage0 bind_args 的最后一转（默认值补全之后）：unknown 形参的 float 实参
    # 按 unknown 域装箱（CPYFLOAT 盒 + RcTempUnknown，语句水位负责 cleanup）。
    i: int = 0
    j: int = 0
    while i < len(params):
        if params[i] != "*":
            if hasv[i] == 1 and params[i] == "unknown" and atys[i] == IR_FLOAT:
                v: int = e_call_rt(m, f, "pa_any_from_f64", "unknown", [argv[j]])
                rc_temp_push_unknown(m, f, v)
                fresh_add(f, v)
                argv[j] = v
            j += 1
        i += 1
