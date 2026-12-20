# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_call2.py —— lower_call.py 尾段按原行序切出（covunk 数值/devirt 面接入后超 1200 行硬限；纯文本切片）。
# 顺序契约：lower_call.py → lower_call2.py → lower_fill.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


def emit_param_prolog(m: IrMod, f: IrFn) -> None:
    # stage0 inc_params：入口按形参序对每个堆形参发 `load.slot + pa_rc_inc`；
    # 只读形参这一对随后被 finalize_param_borrows 删除（只剩 load 的 vreg
    # 空洞），被写过的形参保留。两种形态各消耗一个 vreg，编号必须一致。
    f.param_slots = f.params
    i: int = 0
    while i < len(f.param_ty):
        if is_heap(f.param_ty[i]) == 1:
            if param_slot_stored(f, f.params[i]):
                lv: int = e_load_slot(m, f, f.params[i], f.param_ty[i])
                rc_inc(m, f, lv)
            else:
                fn_alloc(f)
        elif ty_union_domain(f.param_ty[i]) == 1:
            # T-COV covinf：unknown 形参归形参槽所有（stage0 inc_params 的
            # unknown 分支）：入口永远 retain（finalize_param_borrows 只删堆形态），
            # 出口 release_slots 按 owned 发 dec_unknown + 清零。
            # qdebt：显式联合类型（stage0 TyKind::Unknown + 成员表）同属
            # unknown 域，走同一分支（narrow_walrus_isinstance 等）。
            # qdebt：load.slot 的 IR 类型取形参自身文本（联合形参 stage0
            # 发射 "A | B"，普通 unknown 形参仍是 "unknown"）。
            lvu: int = e_load_slot(m, f, f.params[i], f.param_ty[i])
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
                foundg: bool = False
                while v < len(out):
                    if out[v] == nmg:
                        foundg = True
                    v += 1
                if not foundg:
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
            if og:
                collect_global_names(og, out)
        elif k == "FOR":
            collect_global_names(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if og2:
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
    # stage0 cpp-final:src/lower/builtin/builtin_seq.cpp range() 的 -O0 指令序：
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
    base: int = eval_before_args(m, f, env, fn0.kids[0], args, 0)
    kty: str = expr_type(m, env, args[0])
    kv: int = eval_before_args(m, f, env, args[0], args, 1)
    kv = coerce_receiver(m, f, kv, kty, kt)
    if len(args) == 1:
        return e_call_rt(m, f, "pa_dict_get_opt", vt + " | None", [base, kv])
    dty: str = expr_type(m, env, args[1])
    dv: int = gen_expr(m, f, env, args[1])
    dv = coerce_receiver(m, f, dv, dty, vt)
    return e_call_rt(m, f, "pa_dict_get_or", vt, [base, kv, dv])


def bytes_method_ret_ty(attr: str) -> str:
    # T-COV B14：stage0 cpp-final:src/lower/method/method_str.cpp lower_method_bytes 的
    # 返回类型（bytes 方法在字节层面复用 str 的 StrOp 操作码，只有结果标 bytes）。
    if attr in ("hex", "decode"):
        return IR_STR
    if (attr == "upper" or attr == "lower" or attr == "capitalize" or
            attr == "title" or attr == "swapcase" or attr == "strip" or
            attr == "lstrip" or attr == "rstrip" or attr == "replace" or
            attr == "join"):
        return "bytes"
    if attr == "split":
        return "list[bytes]"
    if attr in ("find", "rfind", "rindex", "count"):
        return IR_INT
    if attr in ("isascii", "startswith", "endswith"):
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
    # T-COV B14：bytes 方法面（stage0 lower_method_bytes；op 码与 str 的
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
    if attr in ("strip", "lstrip", "rstrip"):
        bm_arity(attr, args, 0, 1)
        base: int = 2
        if attr == "lstrip":
            base = 3
        elif attr == "rstrip":
            base = 4
        recv1: int = gen_expr(m, f, env, fn0.kids[0])
        if not args:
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
        if not args:
            return emit_bytes_method(m, f, recv3, 8, ret, -1, -1, -1)
        sep: int = bm_arg_bytes(m, f, env, args, 0, attr)
        mx: int = bm_arg_int(m, f, env, args, 1, -1, attr)
        return emit_bytes_method(m, f, recv3, 9, ret, sep, mx, -1)
    if attr in ("find", "rfind", "rindex"):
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
    if attr in ("startswith", "endswith"):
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

# ── T-COV B17：sorted(key=) / list.sort(key=) 的键表机制 ─────────────
# 与 stage0 cpp-final:src/lower/builtin/builtin_seq.cpp 的 build_sort_keys 同口径：先按键
# 函数逐元素建键表（list[键类型]），再交给 pa_list_sorted_by /
# pa_list_sort_by_inplace 运行期排序（键表本身按临时栈管理）。
def sk_str_op_of(key_node: Node, et: str) -> int:
    # key=str.lower 这类「类型名上的绑定方法」：stage0 按元素类型生成 StrMethod
    # 调用（StrOp 编码见 cpp-final:src/ir/ops.h；只建模 str 元素，与 stage0 同）。
    if et != IR_STR:
        return -1
    if not is_attribute_expr(key_node):
        return -1
    if len(key_node.kids) != 1 or key_node.kids[0].kind != "LEAF":
        return -1
    if key_node.kids[0].head[0:5] != "Name(":
        return -1
    if head_args(key_node.kids[0].head) != "str":
        return -1
    op: str = key_node.head[11:len(key_node.head) - 1]
    if op == "upper":
        return 0
    if op == "lower":
        return 1
    if op == "strip":
        return 2
    if op == "lstrip":
        return 3
    if op == "rstrip":
        return 4
    if op == "capitalize":
        return 21
    if op == "title":
        return 22
    if op == "swapcase":
        return 36
    return -1


def sk_builtin_of(m: IrMod, env: Env, key_node: Node) -> int:
    # key=len / key=abs：内建函数没有闭包对象，按特判路径生成（不走调用）。
    if not is_name_expr(key_node):
        return 0
    nm: str = head_args(key_node.head)
    if nm not in ("len", "abs"):
        return 0
    if fn_find(m, nm) > 0:
        return 0
    if env.find(nm) >= 0:
        return 0
    if nm == "len":
        return 1
    return 2


def sk_key_info(m: IrMod, env: Env, key_node: Node, et: str, out: list[str]) -> None:
    # out = [键类型, 键函数形参类型, str 方法 op（-1 无）, 内建标记 0/1/2]。
    sop: int = sk_str_op_of(key_node, et)
    if sop >= 0:
        out[0] = IR_STR
        out[1] = IR_STR
        out[2] = str(sop)
        out[3] = "0"
        return
    b: int = sk_builtin_of(m, env, key_node)
    out[3] = str(b)
    if b == 1:
        out[0] = IR_INT
        out[1] = "unknown"
        return
    if b == 2:
        if et == IR_FLOAT:
            out[0] = IR_FLOAT
        else:
            out[0] = IR_INT
        out[1] = et
        return
    fty: str = expr_type(m, env, key_node)
    parts: list[str] = ty_func_parts(fty)
    if len(parts) != 2:
        unsup("sorted 'key' must be a function taking one argument")
    out[0] = parts[1]
    out[1] = parts[0]
    # 恒等 lambda（key=lambda x：x）的键域 = 序列元素域。pa 的 lambda 形参
    # 没有从调用点反推，expr_type 退化成 unknown（键比较走机器字，u64 会按有符号
    # 排错）；恒等体的键类型与元素类型**必然同域**，直接用 et 定型（= stage0
    # bidi 推断在恒等 lambda 上的等价结论）。非恒等/非字面量体一律不猜。
    if out[0] == "unknown":
        ident: bool = False
        if is_name_expr(key_node):
            knm: str = head_args(key_node.head)
            if knm.find("__pyadamas$lambda_") == 0:
                kfi: int = fn_find(m, knm)
                if kfi > 0 and kfi - 1 < len(m.fn_nodes):
                    kps: list[str] = m.fn_info[kfi - 1].params
                    kbd: list[Node] = maybe_grp(m.fn_nodes[kfi - 1], "body:")
                    kpn: list[str] = abi_param_names(m.fn_nodes[kfi - 1])
                    if len(kpn) == 1 and len(kbd) == 1:
                        kb: Node = kbd[0]
                        if kb.head == "Return" and len(kb.kids) == 1:
                            ke: Node = kb.kids[0]
                            if (is_name_expr(ke) and
                                    head_args(ke.head) == kpn[0]):
                                ident = True
        if ident:
            out[0] = et
            out[1] = et


def sk_seq_elem_ty(ty: str) -> str:
    # sorted 输入的元素类型：list 直接取元素；同质定长 tuple 取首元素域
    # （stage0 seq_as_list 的 elem_out；运行期 tuple 与 list 同表示，排序直收）。
    if ty_is_list_ty(ty) == 1:
        return list_inner_ty(ty)
    if ty_is_tuple_ty(ty) == 1:
        ets: list[str] = tuple_elem_tys(ty)
        e0: str = ""
        i: int = 0
        while i < len(ets):
            t: str = ets[i]
            if t == "...":
                i += 1
                continue
            if e0 == "":
                e0 = t
            elif e0 != t:
                return "unknown"
            i += 1
        return e0
    return ""


def fn_fty(m: IrMod, fi: int) -> str:
    # T-COV B12：函数类型文本（stage0 typecheck 的 type_name 口径）：
    # 位置形参带 =? 默认标记；kwonly 前插 "*,"；*args → "*T"；**kwargs → "**T"。
    # @contextmanager：被装饰后的名字类型是包装签名（stage0
    # contextmanager_func_type：*args unknown -> _GeneratorContextManager）。
    if cm_func_has(fi) == 1:
        return cm_wrap_ty()
    meta: list[int] = fn_meta(m, fi)
    ps: list[str] = meth_abi_order(m.fn_info[fi - 1].params, meta)
    npos: int = meta[0]
    nkw: int = meta[1]
    hv: int = meta[2]
    hk: int = meta[3]
    pdefs: list[int] = meta[4:len(meta)]
    s: str = "func("
    first: bool = True
    i: int = 0
    while i < npos:
        if not first:
            s += ", "
        s += ps[i]
        if pdefs[i] == 1:
            s += "=?"
        first = False
        i += 1
    if nkw > 0:
        if not first:
            s += ", "
        s += "*"
        first = False
        i = 0
        while i < nkw:
            s += ", "
            s += ps[npos + i]
            if pdefs[npos + i] == 1:
                s += "=?"
            i += 1
    if hv == 1:
        if not first:
            s += ", "
        s += "*"
        s += list_inner_ty(ps[npos + nkw])
        first = False
    if hk == 1:
        if not first:
            s += ", "
        s += "**"
        din: str = dict_inner_ty(ps[npos + nkw + hv])
        p: int = din.find(", ")
        if p >= 0:
            s += din[p + 2:len(din)]
        else:
            s += "unknown"
        first = False
    s += ") -> "
    # qdebt 262：typecheck 的 FuncInfo.ret 为 null（未注解且无 return）时
    # 类型文本按 None（ABI 侧 ABI 返回类型 是 unknown）。
    if fi - 1 < len(m.fn_info) and m.fn_info[fi - 1].implicit_none:
        s += IR_NONE
    else:
        s += m.fn_info[fi - 1].abi_return
    return s


def sk_build_keys(m: IrMod, f: IrFn, env: Env, seq: int, et: str, key_node: Node,
                  kret: str, pty: str, sop: int, bkind: int) -> int:
    # stage0 build_sort_keys：键表 list[kret]（填充 kind 按 list_kind_filled）。
    # 先求值键函数值：内建 len/abs 也发这条死指令（-O0 指令序逐字节要求）。
    fnv: int = -1
    if sop < 0:
        if bkind == 1:
            gil: int = gadd(m, "len", "unknown")
            e_load_global(m, f, gil, "unknown")
        elif bkind == 2:
            gia: int = gadd(m, "abs", "unknown")
            e_load_global(m, f, gia, "unknown")
        else:
            fnv = gen_expr(m, f, env, key_node)
    keys_ty: str = "list[" + kret + "]"
    kfill: int = list_kind_filled_ty(keys_ty)
    z0: int = e_const_int(m, f, 0)
    kf: int = e_const_int(m, f, kfill)
    keys: int = e_call_rt(m, f, "pa_list_new", keys_ty, [z0, kf])
    rc_temp_push(m, f, keys)
    idx: int = fn_slot_new(f, IR_INT)
    z1: int = e_const_int(m, f, 0)
    e_store_slot(m, f, idx, z1)
    nv: int = e_len(m, f, seq)
    cond: int = fn_new_block(f, "sortkey.cond")
    body: int = fn_new_block(f, "sortkey.body")
    end: int = fn_new_block(f, "sortkey.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    iv: int = e_load_slot(m, f, idx, IR_INT)
    more: int = e_cmp(m, f, "lt", iv, nv)
    e_branch(m, f, more, body, end)
    fn_switch(f, body)
    iv2: int = e_load_slot(m, f, idx, IR_INT)
    ev: int = e_index_get(m, f, seq, iv2, et)
    ev = coerce(m, f, ev, et, pty)
    kv: int = 0
    if sop >= 0:
        opv: int = e_const_int(m, f, sop)
        z2: int = e_const_int(m, f, 0)
        z3: int = e_const_int(m, f, 0)
        z4: int = e_const_int(m, f, 0)
        kv = e_call_rt(m, f, "pa_str_method", IR_STR, [ev, opv, z2, z3, z4])
    elif bkind == 1:
        kv = e_len(m, f, ev)
    elif bkind == 2:
        if kret == IR_FLOAT:
            kv = e_call_rt(m, f, "pa_math_fabs", IR_FLOAT, [ev])
        else:
            kv = e_call_rt(m, f, "pa_abs_i64", IR_INT, [ev])
    else:
        # stage0 的 devirt_module 会把「全局唯一函数值 + 实参/返回 ABI 逐项
        # 相同」的间接调用改写成 call.direct（键函数先求值的 load.global
        # 指令保留为死指令）。这里按同一判据选直调。
        kfidx: int = -1
        if is_name_expr(key_node):
            knm: str = head_args(key_node.head)
            kfi: int = fn_find(m, knm)
            if (m.identity.entry == 1 and kfi > 0 and gfind(m, knm) >= 0 and et == pty and
                    kret == m.fn_info[kfi - 1].abi_return and m.fn_async[kfi - 1] == 0 and
                    m.fn_gen[kfi - 1] == 0):
                kfidx = m.fn_expected[kfi - 1] + m.fn_async[kfi - 1]
        if kfidx >= 0:
            kv = e_call_direct(m, f, kfidx, kret, [ev])
        else:
            kv = e_call_ind(m, f, fnv, kret, [ev])
        if kret == "unknown":
            rc_temp_push_unknown(m, f, kv)
        elif is_heap(kret) == 1:
            rc_temp_push(m, f, kv)
    owned: int = take_owned_fresh(m, f, kv, kret, kret)
    store_list_elem_pa(m, f, keys, keys_ty, kv, kret, owned)
    hv: int = e_const_int(m, f, heap_arg_of(kret))
    e_call_rt_void(m, f, "pa_list_append", [keys, kv, hv])
    iv3: int = e_load_slot(m, f, idx, IR_INT)
    one: int = e_const_int(m, f, 1)
    nv2: int = e_bin(m, f, "add", iv3, one)
    e_store_slot(m, f, idx, nv2)
    e_jump(m, f, cond)
    fn_switch(f, end)
    return keys


# ── T-COV B12/B13：用户函数调用点的完整实参绑定（stage0 bind_args 口径）──
# 位置实参按序求值（多出来的进 *args 打包列表）；关键字实参按形参名绑定
# （未知名字进 **kwargs 字典）；缺失位置/仅关键字形参按默认值补 const/全局；
# 最后逐项 coerce 到 ABI 形参类型。顺序与 stage0 cpp-final:src/lower/call.cpp 一致。
def call_default_node(m: IrMod, fi: int, idx: int) -> Node:
    # idx 是 ABI 形参下标（pos 或 kwonly）；无默认值返回空 Node。
    n: Node = m.fn_nodes[fi - 1]
    meta: list[int] = fn_meta(m, fi)
    npos: int = meta[0]
    nkw: int = meta[1]
    hv: int = meta[2]
    hk: int = meta[3]
    pdefs: list[int] = meta[4:len(meta)]
    if idx < npos:
        if pdefs[idx] == 0:
            return Node()
        nd: int = len(n.defaults)
        di: int = idx - (npos - nd)
        if di < 0 or di >= nd:
            return Node()
        return n.defaults[di]
    kj: int = idx - npos
    if pdefs[idx] == 0:
        return Node()
    cnt: int = 0
    ki: int = 0
    while ki < kj:
        if pdefs[npos + ki] == 1:
            cnt += 1
        ki += 1
    if cnt < len(n.kw_defaults):
        return n.kw_defaults[cnt]
    return Node()


def call_emit_default(m: IrMod, f: IrFn, env: Env, n: Node, pname: str, want: str) -> list[str]:
    # 发射实参默认值（stage0 default_of 的可用子集：字面量常量 / 模块级全局名）。
    # 返回 [vreg, 静态类型]；不可发射形态 fail-closed。
    out: list[str] = ["", ""]
    if n.kind == "":
        unsup("missing required argument '" + pname + "'")
    aty: str = expr_type(m, env, n)
    av: int = gen_expr(m, f, env, n)
    out[0] = str(av)
    out[1] = aty
    return out


def gen_call_bind(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, fi: int,
                  cnm: str, spawn: int, force_ind: int = 0) -> int:
    # stage0 bind_args：callee 先求值，再位置实参、关键字实参、默认值、coerce。
    meta: list[int] = fn_meta(m, fi)
    want: list[str] = meth_abi_order(m.fn_info[fi - 1].params, meta)
    pn: list[str] = meth_abi_order(fn_pnames_of(m, fi), meta)
    npos: int = meta[0]
    nkw: int = meta[1]
    hv: int = meta[2]
    hk: int = meta[3]
    callee: int = gen_expr(m, f, env, fn0)
    pins: list[int] = []
    if force_ind == 1:
        pin_argument(m, f, callee, pins)
        remember_choices(m, f, cnm, fi, callee)
    nb: int = npos + nkw
    pending: list[int] = []
    bound: list[int] = []
    bty: list[str] = []
    i: int = 0
    while i < nb:
        bound.append(-1)
        bty.append("")
        i += 1
    lty: str = ""
    vty: str = ""
    vk: int = 0
    vlist: int = -1
    if hv == 1:
        lty = want[npos + nkw]
        vty = list_inner_ty(lty)
        if vty == "":
            vty = "unknown"
        vk = list_kind_filled_ty(lty)
    kdty: str = ""
    kwty: str = ""
    kown: int = 0
    kwd: int = -1
    if hk == 1:
        kdty = want[npos + nkw + hv]
        din: str = dict_inner_ty(kdty)
        p: int = din.find(", ")
        if p >= 0:
            kwty = din[p + 2:len(din)]
        else:
            kwty = "unknown"
        kown = own_kind_of(kwty)
    args: list[Node] = positional_segments(m, env, n)
    np_sk: int = meth_nposonly(m.fn_nodes[fi - 1], 0)
    if invalid_static_call(m, f, env, n, pn, meta, np_sk):
        return zero_value(m, f, m.fn_info[fi - 1].call_return)
    pos_i: int = 0
    i = 0
    while i < len(args):
        a: Node = args[i]
        if a.kind == "BIN" and a.head == "Starred":
            # stage0 bind_args 的 Starred 三路：定长 tuple 静态展开；固定位置
            # 形参未填满时按列表逐项取；否则 ListExtend 进 *args 打包列表。
            inner: Node = a.kids[0]
            stt: str = expr_type(m, env, inner)
            if ty_is_tuple_ty(stt) == 1 and stt.find("...") < 0:
                ety_t: list[str] = tuple_elem_tys(stt)
                tv: int = gen_expr(m, f, env, inner)
                jj: int = 0
                while jj < len(ety_t):
                    evt: int = e_index_get(m, f, tv, e_const_int(m, f, jj), ety_t[jj])
                    if pos_i < npos:
                        pin_argument(m, f, evt, pins)
                        bound[pos_i] = evt
                        bty[pos_i] = ety_t[jj]
                        pos_i += 1
                    elif hv == 1:
                        if vlist < 0:
                            z0: int = e_const_int(m, f, 0)
                            zk: int = e_const_int(m, f, vk)
                            vlist = e_call_rt(m, f, "pa_list_new", lty, [z0, zk])
                            rc_temp_push(m, f, vlist)
                        evc: int = coerce(m, f, evt, ety_t[jj], vty)
                        retain_elem_kind(m, f, evc, vk, ety_t[jj])
                        harg2: int = e_const_int(m, f, heap_arg_of(vty))
                        e_call_rt_void(m, f, "pa_list_append", [vlist, evc, harg2])
                    else:
                        unsup("too many positional arguments for " + cnm)
                    jj += 1
                i += 1
                continue
            if (hv == 0 or (i + 1 == len(args) and pos_i < npos)) and m.legacy_canonical == 0 and (ty_is_list_ty(stt) == 1 or ty_is_tuple_ty(stt) == 1 or stt == "unknown"):
                pos_i = fixed_star(m, f, env, n, args, i, pos_i, npos, pn, stt, pending, bty)
                i += 1
                continue
            if pos_i < npos:
                s: int = gen_expr(m, f, env, inner)
                ety: str = ""
                if ty_is_list_ty(stt) == 1:
                    ety = list_inner_ty(stt)
                elif ty_is_tuple_ty(stt) == 1:
                    ety = sk_seq_elem_ty(stt)
                elif stt == "unknown":
                    ety = "unknown"
                else:
                    unsup("cannot expand " + stt + " before fixed positional parameters")
                if ety == "":
                    ety = "unknown"
                idx2: int = 0
                while pos_i < npos:
                    pt2: str = want[pos_i]
                    raw2: int = e_index_get(m, f, s, e_const_int(m, f, idx2), ety)
                    bound[pos_i] = coerce(m, f, raw2, ety, pt2)
                    bty[pos_i] = ety
                    pos_i += 1
                    idx2 += 1
                i += 1
                continue
            if hv == 0:
                gen_expr(m, f, env, inner)
                unsup("function " + cnm + " does not accept a variable number of arguments")
            s = gen_expr(m, f, env, inner)
            if stt == IR_STR:
                sl: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [s])
                rc_temp_push_borrowed(m, f, sl)
                s = sl
                stt = "list[str]"
            elif not (ty_is_list_ty(stt) == 1 or ty_is_tuple_ty(stt) == 1 or
                      stt == "unknown"):
                unsup("cannot expand " + stt + " into *args")
            if vlist < 0:
                z0 = e_const_int(m, f, 0)
                zk = e_const_int(m, f, vk)
                vlist = e_call_rt(m, f, "pa_list_new", lty, [z0, zk])
                rc_temp_push(m, f, vlist)
            e_call_rt_void(m, f, "pa_list_extend", [vlist, s])
            i += 1
            continue
        if pos_i < npos:
            expw: str = m.expect
            m.expect = want[pos_i]
            aty: str = expr_type(m, env, a)
            av: int = -1
            if want[pos_i] == "big":
                aty = "big"
                av = gen_big_value(m, f, env, a)
            elif dynamic_dict_literal(a, want[pos_i]):
                av = gen_dict_literal(m, f, env, a, want[pos_i])
                aty = want[pos_i]
            else:
                av = gen_expr(m, f, env, a)
            m.expect = expw
            pin_argument(m, f, av, pins)
            bound[pos_i] = av
            bty[pos_i] = aty
            pos_i += 1
            i += 1
            continue
        if hv == 0:
            unsup("too many positional arguments for " + cnm)
        aty = expr_type(m, env, a)
        expv: str = m.expect
        m.expect = vty
        av = gen_expr(m, f, env, a)
        m.expect = expv
        if vlist < 0:
            z0 = e_const_int(m, f, 0)
            zk = e_const_int(m, f, vk)
            vlist = e_call_rt(m, f, "pa_list_new", lty, [z0, zk])
            rc_temp_push(m, f, vlist)
        av = coerce(m, f, av, aty, vty)
        atye: str = aty
        if aty == IR_FLOAT and vty == "unknown":
            atye = "unknown"
        elif aty == IR_INT and vty == IR_FLOAT:
            atye = IR_FLOAT
        retain_elem_kind(m, f, av, vk, atye)
        harg: int = e_const_int(m, f, heap_arg_of(vty))
        e_call_rt_void(m, f, "pa_list_append", [vlist, av, harg])
        pos_i += 1
        i += 1
    kwd = keyword_pack(m, f, env, n, kdty)
    packed: int = kwd
    i = 0
    while packed < 0 and i < len(n.groups):
        g: Group = n.groups[i]
        lab: str = g.label
        if not lab.startswith("keyword ") or lab == "args:":
            i += 1
            continue
        if lab == "keyword **:":
            unsup("dynamic call **kwargs")
        knm: str = lab[8:len(lab) - 1]
        kval: Node = g.kids[0]
        ki: int = -1
        j: int = np_sk
        while j < nb:
            if pn[j] == knm:
                ki = j
                break
            j += 1
        if ki >= 0:
            if bound[ki] != -1:
                unsup("got multiple values for argument '" + knm + "'")
            if dynamic_dict_literal(kval, want[ki]):
                bound[ki] = gen_dict_literal(m, f, env, kval, want[ki])
                bty[ki] = want[ki]
            else:
                bty[ki] = expr_type(m, env, kval)
                bound[ki] = gen_expr(m, f, env, kval)
            pin_argument(m, f, bound[ki], pins)
        elif hk == 1:
            if kwd < 0:
                d1: int = e_const_int(m, f, 1)
                d2: int = e_const_int(m, f, 1)
                d3: int = e_const_int(m, f, kown)
                dm1: int = e_const_int(m, f, -1)
                dm2: int = e_const_int(m, f, -1)
                kwd = e_call_rt(m, f, "pa_dict_new", kdty,
                                [d1, d2, d3, dm1, dm2])
                rc_temp_push(m, f, kwd)
            kty: str = expr_type(m, env, kval)
            kv: int = gen_expr(m, f, env, kval)
            kv = coerce(m, f, kv, kty, kwty)
            retain_elem_kind(m, f, kv, kown, kwty)
            kstr: int = e_const_str(m, f, intern_str(m, knm))
            e_call_rt_void(m, f, "pa_dict_set", [kwd, kstr, kv])
        else:
            unsup("unexpected keyword argument '" + knm + "'")
        i += 1
    # 默认值：先位置形参（升序），再仅关键字形参（升序）。
    if packed >= 0:
        bind_keyword_pack(m, f, env, packed, np_sk, pn, pending, bound, bty, meta, m.fn_nodes[fi - 1], want, fi, callee)
    else:
        bind_fixed_star(m, f, env, pending, bound, bty, meta, m.fn_nodes[fi - 1], want, pins, fi, callee)
    if hv == 1 and len(pending) > 0:
        vlist = star_tail(m, f, pending, lty)
    i = 0
    while i < nb:
        if bound[i] == -1:
            dn: Node = call_default_node(m, fi, i)
            dv: list[str] = default_argument(m, f, env, fi, i, dn, pn[i], want[i], callee)
            bound[i] = int(dv[0])
            bty[i] = dv[1]
        i += 1
    i = 0
    while i < nb:
        # 模块链：容器元素域不同的实参先 promote_container（stage0 同序）。
        bound[i] = bind_coerce_ty(m, f, bound[i], bty[i], want[i])
        i += 1
    argvs: list[int] = []
    abi_same: bool = True
    i = 0
    while i < nb:
        ft: str = bty[i]
        tt: str = want[i]
        if ft != tt:
            if not (ft == IR_INT and tt == IR_FLOAT):
                abi_same = False
        argvs.append(bound[i])
        i += 1
    if hv == 1:
        if vlist < 0:
            z0: int = e_const_int(m, f, 0)
            zk: int = e_const_int(m, f, vk)
            vlist = e_call_rt(m, f, "pa_list_new", lty, [z0, zk])
            rc_temp_push(m, f, vlist)
        argvs.insert(npos, vlist)
    if hk == 1:
        if kwd < 0:
            d1: int = e_const_int(m, f, 1)
            d2: int = e_const_int(m, f, 1)
            d3: int = e_const_int(m, f, kown)
            dm1: int = e_const_int(m, f, -1)
            dm2: int = e_const_int(m, f, -1)
            kwd = e_call_rt(m, f, "pa_dict_new", kdty, [d1, d2, d3, dm1, dm2])
            rc_temp_push(m, f, kwd)
        argvs.append(kwd)
    if spawn == 1:
        return vt_spawn(m, f, fi, callee, argvs)
    rtyv: str = m.fn_info[fi - 1].call_return
    res: int = 0
    # 导入模块的全局函数可从外部改写，不能按首次绑定的地址直调。
    if force_ind == 0 and m.identity.entry == 1 and abi_same and f.is_coro == 0 and rtyv == m.fn_info[fi - 1].abi_return:
        res = e_call_direct(m, f, m.fn_expected[fi - 1] + m.fn_async[fi - 1],
                            rtyv, argvs)
    else:
        res = e_call_ind(m, f, callee, rtyv, argvs)
    if is_heap(rtyv) == 1:
        rc_temp_push(m, f, res)
    elif rtyv == "unknown":
        rc_temp_push_unknown(m, f, res)
    release_arguments(m, f, pins)
    return res


def gen_value_varargs_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                           et: str, ret: str) -> int:
    # func(*T) -> R 函数值的调用点：位置实参（含 `*seq` 展开）打包成
    # list[T]，按一个实参调用；返回类型照 R。口径 = stage0 bind_args 的
    # vararg_list + 变参包装函数签名（装饰器 `def w(*args)` 的静态类型）。
    if len(maybe_grp(n, "keywords:")) > 0:
        unsup("call of varargs function value with keyword arguments")
    args: list[Node] = maybe_grp(n, "args:")
    calee: int = gen_expr(m, f, env, fn0)
    lty: str = "list[" + et + "]"
    kind: int = heap_arg_of(et)
    lst: int = -1
    i: int = 0
    while i < len(args):
        a: Node = args[i]
        if a.kind == "BIN" and a.head == "Starred":
            inner: Node = a.kids[0]
            stt: str = expr_type(m, env, inner)
            sv: int = gen_expr(m, f, env, inner)
            if lst < 0:
                z0: int = e_const_int(m, f, 0)
                zk: int = e_const_int(m, f, kind)
                lst = e_call_rt(m, f, "pa_list_new", lty, [z0, zk])
                rc_temp_push(m, f, lst)
            if stt == IR_STR:
                sl: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [sv])
                rc_temp_push_borrowed(m, f, sl)
                sv = sl
                stt = "list[str]"
            elif not (ty_is_list_ty(stt) == 1 or ty_is_tuple_ty(stt) == 1 or stt == "unknown"):
                unsup("cannot expand " + stt + " into *args")
            e_call_rt_void(m, f, "pa_list_extend", [lst, sv])
            i += 1
            continue
        at: str = expr_type(m, env, a)
        av: int = gen_expr(m, f, env, a)
        av = coerce(m, f, av, at, et)
        if lst < 0:
            z0b: int = e_const_int(m, f, 0)
            zkb: int = e_const_int(m, f, kind)
            lst = e_call_rt(m, f, "pa_list_new", lty, [z0b, zkb])
            rc_temp_push(m, f, lst)
        if is_heap(et) == 1:
            rc_inc(m, f, av)
        elif et == "unknown":
            if is_heap(at) == 1:
                rc_inc(m, f, av)
            elif at == "unknown":
                rc_inc_unknown(m, f, av)
        e_call_rt_void(m, f, "pa_list_append", [lst, av, e_const_int(m, f, kind)])
        i += 1
    if lst < 0:
        z0c: int = e_const_int(m, f, 0)
        zkc: int = e_const_int(m, f, kind)
        lst = e_call_rt(m, f, "pa_list_new", lty, [z0c, zkc])
        rc_temp_push(m, f, lst)
    res: int = pymod_call_value(m, f, calee, [lst], ret)
    if is_heap(ret) == 1:
        rc_temp_push(m, f, res)
    elif ret == "unknown":
        rc_temp_push_unknown(m, f, res)
    return res


def gen_indirect_value_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                            cnm: str, wantf: list[str], retf: str) -> int:
    # T-COV B12：函数值间接调用（stage0 bind_args 的 !info/函数值路径）：
    # callee 先求值，位置实参按序求值并 coerce；`*x` 在固定形参槽未填满时
    # 按列表元素逐项展开（stage0 的泛型转发 `f(*args)`）。定义体可追且
    # 带 *args 时，固定位置形参之后的实参打包成 list[T] 传入（stage0 bind_args
    # 的 vararg 口径）；关键字实参仍 fail-closed。
    # 函数值绑定名能追到定义体（lower_comp.fnval_def_find 登记）时，按定义体
    # 的 ABI 形参表取签名，省略的尾部形参/仅关键字形参按默认实参补（stage0
    # bind_args 同口径，默认值只发射字面量/全局名）。追不到定义体时沿用原口径。
    # 函数值类型是纯变参 func(*T) -> R（装饰器包装 def w(*args)）时，实参按
    # stage0 bind_args 的 vararg_list 打包成一个 list[T] 传一个实参；这是包装函数
    # 体 `f(*args)` 转发、以及调用被变参装饰器重绑定的函数名的统一形态。
    bfi: int = ft_bind_fi(cnm)
    if bfi > 0:
        return gen_call_bind(m, f, env, n, fn0, bfi, cnm, 0, 1)
    if len(wantf) == 1 and wantf[0] != "*" and wantf[0][0:1] == "*":
        return gen_value_varargs_call(m, f, env, n, fn0, wantf[0][1:len(wantf[0])], retf)
    dfi: int = fnval_def_find(cnm)
    aw0: list[Node] = maybe_grp(n, "args:")
    kw0: list[Node] = maybe_grp(n, "keywords:")
    npos: int = 0
    nkw: int = 0
    hv: int = 0
    hk: int = 0
    if dfi > 0:
        dm0: list[int] = fn_meta(m, dfi)
        npos = dm0[0]
        nkw = dm0[1]
        hv = dm0[2]
        hk = dm0[3]
        okd: bool = True
        if hk == 1 or len(kw0) > 0:
            okd = False
        if hv == 0 and len(aw0) > npos + nkw:
            okd = False
        dn0: Node = m.fn_nodes[dfi - 1]
        ndp: int = len(dn0.defaults)
        ndk: int = len(dn0.kw_defaults)
        jz: int = len(aw0)
        while jz < npos + nkw:
            if jz < npos:
                if jz < npos - ndp:
                    okd = False
            else:
                if jz - npos < nkw - ndk:
                    okd = False
            jz += 1
        if not okd:
            dfi = -1
            hv = 0
    wf: list[str] = []
    wd: list[str] = []
    vfi: int = -1
    if dfi <= 0:
        vfi = pymod_var_fn_row(cnm)
    if dfi > 0:
        wf = m.fn_info[dfi - 1].params
    else:
        i: int = 0
        while i < len(wantf):
            t: str = wantf[i]
            if t == "*" or t.startswith("*") or t.startswith("**"):
                unsup("call of function value with defaults/varargs: " + cnm)
            # 字面量默认值编码在形参类型文本里（=i/=b/=n/=s）；"=?" 仍拒。
            pd: list[str] = ty_param_default(t)
            if pd[1] == "?":
                if vfi >= 0 and i < len(PY_FN_DEFS[vfi]) and PY_FN_DEFS[vfi][i] != "":
                    wf.append(pd[0])
                    wd.append(PY_FN_DEFS[vfi][i])
                    i += 1
                    continue
                unsup("call of function value with defaults/varargs: " + cnm)
            wf.append(pd[0])
            wd.append(pd[1])
            i += 1
    nfix: int = len(wf)
    if dfi > 0:
        nfix = npos + nkw
    calee: int = gen_expr(m, f, env, fn0)
    pins: list[int] = []
    pin_argument(m, f, calee, pins)
    argsf: list[Node] = maybe_grp(n, "args:")
    avf: list[int] = []
    pos_i: int = 0
    lty: str = ""
    vty: str = ""
    vk: int = 0
    vlist: int = -1
    if dfi > 0 and hv == 1:
        lty = wf[npos + nkw]
        vty = list_inner_ty(lty)
        if vty == "":
            vty = "unknown"
        vk = list_kind_filled_ty(lty)
    i = 0
    while i < len(argsf):
        a: Node = argsf[i]
        if a.kind == "BIN" and a.head == "Starred":
            inner: Node = a.kids[0]
            stt: str = expr_type(m, env, inner)
            if dfi > 0 and hv == 1 and pos_i >= npos:
                s2: int = gen_expr(m, f, env, inner)
                if stt == IR_STR:
                    sl2: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [s2])
                    rc_temp_push_borrowed(m, f, sl2)
                    s2 = sl2
                    stt = "list[str]"
                elif not (ty_is_list_ty(stt) == 1 or ty_is_tuple_ty(stt) == 1 or
                          stt == "unknown"):
                    unsup("cannot expand " + stt + " into *args")
                if vlist < 0:
                    z0a: int = e_const_int(m, f, 0)
                    zka: int = e_const_int(m, f, vk)
                    vlist = e_call_rt(m, f, "pa_list_new", lty, [z0a, zka])
                    rc_temp_push(m, f, vlist)
                e_call_rt_void(m, f, "pa_list_extend", [vlist, s2])
                i += 1
                continue
            if pos_i >= nfix:
                unsup("call argument count mismatch: " + cnm)
            if ty_is_tuple_ty(stt) == 1 and stt.find("...") < 0:
                ets: list[str] = tuple_elem_tys(stt)
                tv: int = gen_expr(m, f, env, inner)
                j: int = 0
                while j < len(ets) and pos_i < nfix:
                    ev: int = e_index_get(m, f, tv, e_const_int(m, f, j), ets[j])
                    avf.append(coerce(m, f, ev, ets[j], wf[pos_i]))
                    pos_i += 1
                    j += 1
                i += 1
                continue
            s: int = gen_expr(m, f, env, inner)
            ety: str = ""
            if ty_is_list_ty(stt) == 1:
                ety = list_inner_ty(stt)
            elif ty_is_tuple_ty(stt) == 1:
                ety = sk_seq_elem_ty(stt)
            elif stt == "unknown":
                ety = "unknown"
            else:
                unsup("cannot expand " + stt + " before fixed positional parameters")
            if ety == "":
                ety = "unknown"
            idx2: int = 0
            while pos_i < nfix:
                raw2: int = e_index_get(m, f, s, e_const_int(m, f, idx2), ety)
                avf.append(coerce(m, f, raw2, ety, wf[pos_i]))
                pos_i += 1
                idx2 += 1
            i += 1
            continue
        if dfi > 0 and hv == 1 and pos_i >= npos:
            aty2: str = expr_type(m, env, a)
            avv: int = gen_expr(m, f, env, a)
            avv = coerce(m, f, avv, aty2, vty)
            atye: str = aty2
            if aty2 == IR_FLOAT and vty == "unknown":
                atye = "unknown"
            elif aty2 == IR_INT and vty == IR_FLOAT:
                atye = IR_FLOAT
            retain_elem_kind(m, f, avv, vk, atye)
            if vlist < 0:
                z0b: int = e_const_int(m, f, 0)
                zkb: int = e_const_int(m, f, vk)
                vlist = e_call_rt(m, f, "pa_list_new", lty, [z0b, zkb])
                rc_temp_push(m, f, vlist)
            harg: int = e_const_int(m, f, heap_arg_of(vty))
            e_call_rt_void(m, f, "pa_list_append", [vlist, avv, harg])
            pos_i += 1
            i += 1
            continue
        if pos_i >= nfix:
            unsup("call argument count mismatch: " + cnm)
        atf: str = expr_type(m, env, a)
        avv: int = gen_expr(m, f, env, a)
        pin_argument(m, f, avv, pins)
        avv = coerce(m, f, avv, atf, wf[pos_i])
        avf.append(avv)
        pos_i += 1
        i += 1
    if pos_i < nfix and dfi > 0:
        while pos_i < nfix:
            dn: Node = fnval_default_node(m, dfi, pos_i)
            evd: list[str] = call_emit_default(m, f, env, dn, "", wf[pos_i])
            avf.append(coerce(m, f, int(evd[0]), evd[1], wf[pos_i]))
            pos_i += 1
    if pos_i < len(wf) and dfi <= 0:
        while pos_i < len(wf):
            if pos_i >= len(wd) or wd[pos_i] == "":
                unsup("call argument count mismatch: " + cnm)
            avf.append(emit_default_token(m, f, wd[pos_i], wf[pos_i]))
            pos_i += 1
    if pos_i != nfix and not (dfi > 0 and hv == 1):
        unsup("call argument count mismatch: " + cnm)
    if dfi > 0 and hv == 1:
        if vlist < 0:
            z0c: int = e_const_int(m, f, 0)
            zkc: int = e_const_int(m, f, vk)
            vlist = e_call_rt(m, f, "pa_list_new", lty, [z0c, zkc])
            rc_temp_push(m, f, vlist)
        avf.append(vlist)
    result: int = e_call_ind(m, f, calee, retf, avf)
    release_arguments(m, f, pins)
    return result


def sk_sort_seq_ret(ty: str) -> str:
    # T-COV B17：sorted(tuple) 的结果类型 = list[元素]（stage0 seq_as_list
    # 的 elem_out 口径；list 入参由调用方直接沿用原类型）。
    et: str = sk_seq_elem_ty(ty)
    if et == "":
        unsup("sorted on " + ty)
    return "list[" + et + "]"
