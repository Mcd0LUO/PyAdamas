# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_methodargs.py —— T-COV B12：类方法/构造 ABI 实参绑定
# （默认值 / 仅关键字形参 / *args / **kwargs；stage0 cpp-final:src/lower/call.cpp bind_args 口径）。
# 顺序契约：lower_itertools.py → lower_methodargs.py → lower_expr.py。方法 call_sig
# 不含 self/cls（stage0 method.cpp: bind_args(c, m->call_sig) 后再由 vcall/direct 补
# receiver），所以这里的 ABI 元信息一律跳过第 0 个形参。
# ── R43-SPLIT-HEADER 结束 ──
def meth_meta(b: Node, mkind: int = 0) -> list[int]:
    # [npos, nkw, has_vararg, has_kwarg, 每个 pos/kwonly 形参的默认值标记...]；
    # 口径 = lower_decl.abi_param_meta，但跳过第 0 参（self/cls）。
    npos: int = 0
    nkw: int = 0
    hv: int = 0
    hk: int = 0
    # @staticmethod 没有隐式 self → 不跳首参。
    skip0: int = 0 if mkind == 1 else 1
    i: int = skip0
    while i < len(b.args_info):
        a: ArgRec = b.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            npos += 1
        elif a.kind == "kwonly":
            nkw += 1
        elif a.kind == "vararg":
            hv = 1
        elif a.kind == "kwarg":
            hk = 1
        i += 1
    out: list[int] = [npos, nkw, hv, hk]
    # B12：**合成的 FUNCDEF**（@dataclass 注入的 __init__/__repr__/__eq__）
    # 由 desugar 直接构造，没有 parser 产出的 labels（'pos'/'posd'/... 标记）。
    # 不补标记时，带字段默认值的 dataclass 构造在调用点被误判为「无默认值」
    # 而报 constructor argument count mismatch。合成形态补：位置
    # 形参里**尾随 len(defaults)** 个带默认值；kwonly 里尾随 len(kw_defaults)
    # 个带默认值（与 parser 的 'posd'/'kwd' 同口径）。
    npos_def: int = len(b.defaults)
    if npos_def > npos:
        npos_def = npos
    nkw_def: int = len(b.kw_defaults)
    if nkw_def > nkw:
        nkw_def = nkw
    pos_seen: int = 0
    kw_seen: int = 0
    i = skip0
    while i < len(b.args_info):
        a = b.args_info[i]
        kind: str = ""
        if i < len(b.labels):
            kind = b.labels[i]
        elif a.kind == "posonly" or a.kind == "arg":
            if pos_seen >= npos - npos_def:
                kind = "posd"
            pos_seen += 1
        elif a.kind == "kwonly":
            if kw_seen >= nkw - nkw_def:
                kind = "kwd"
            kw_seen += 1
        if a.kind == "posonly" or a.kind == "arg":
            out.append(1 if kind == "posd" else 0)
        elif a.kind == "kwonly":
            out.append(1 if kind == "kwd" else 0)
        i += 1
    return out

def meth_simple(meta: list[int]) -> bool:
    # 无关键字/默认值/变长形参 → 调用点走旧的逐位实参路径（IR 逐字节不变）。
    if meta[1] != 0 or meta[2] != 0 or meta[3] != 0:
        return False
    i: int = 4
    while i < len(meta):
        if meta[i] == 1:
            return False
        i += 1
    return True


def meth_abi_order(vals: list[str], meta: list[int]) -> list[str]:
    # 源码序（pos, *args, kwonly, **kwargs）-> 内部绑定序（pos, kwonly,
    # *args, **kwargs）。形参表的默认值/元信息按内部绑定序编号。
    npos: int = meta[0]
    nkw: int = meta[1]
    hv: int = meta[2]
    hk: int = meta[3]
    out: list[str] = []
    i: int = 0
    while i < npos and i < len(vals):
        out.append(vals[i])
        i += 1
    j: int = npos + hv
    while j < npos + hv + nkw and j < len(vals):
        out.append(vals[j])
        j += 1
    if hv == 1 and npos < len(vals):
        out.append(vals[npos])
    if hk == 1 and npos + hv + nkw < len(vals):
        out.append(vals[npos + hv + nkw])
    return out


def meth_meta_self(meta: list[int]) -> list[int]:
    # 显式未绑定调用 C.m(obj, ...) 的 bind_args 口径：self 是第 0 个普通位置
    # 形参（用 m->sig 而非 m->call_sig），其余元信息原样后移。
    out: list[int] = [meta[0] + 1, meta[1], meta[2], meta[3], 0]
    i: int = 4
    while i < len(meta):
        out.append(meta[i])
        i += 1
    return out


def meth_fty(scope_ctx: PyImportContext, want: list[str], meta: list[int], ret: str) -> str:
    # 构造包装函数的全局类型文本（type_name 口径：call_sig 的
    # func(...) -> R，位置形参带 =? 默认标记、kwonly 前插 *、*args/**kwargs）。
    want = meth_abi_order(want, meta)
    npos: int = meta[0]
    nkw: int = meta[1]
    hv: int = meta[2]
    hk: int = meta[3]
    s: str = "func("
    first: bool = True
    i: int = 0
    while i < npos:
        if not first:
            s += ", "
        s += want[i]
        if meta[4 + i] == 1:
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
            s += want[npos + i]
            if meta[4 + npos + i] == 1:
                s += "=?"
            i += 1
    if hv == 1:
        if not first:
            s += ", "
        s += "*"
        s += scope_ctx.semantic.types.list_element(want[npos + nkw])
        first = False
    if hk == 1:
        if not first:
            s += ", "
        s += "**"
        s += dict_inner_ty(want[npos + nkw + hv])
    s += ") -> "
    s += ret
    return s

def meth_default_node(b: Node, meta: list[int], idx: int) -> Node:
    # idx = 跳过 self 后的 ABI 形参下标（pos 在前、kwonly 在后）。
    if meta[4 + idx] == 0:
        return Node()
    npos: int = meta[0]
    if idx < npos:
        nd: int = len(b.defaults)
        di: int = idx - (npos - nd)
        if di < 0 or di >= nd:
            return Node()
        return b.defaults[di]
    kj: int = idx - npos
    cnt: int = 0
    ki: int = 0
    while ki < kj:
        if meta[4 + npos + ki] == 1:
            cnt += 1
        ki += 1
    if cnt < len(b.kw_defaults):
        return b.kw_defaults[cnt]
    return Node()

def meth_nposonly(b: Node, skip: int) -> int:
    # 前 skip 个形参之后的 posonly 个数（bind_args 的关键字只绑到
    # n_posonly..npos 与 kwonly；posonly 形参不接受关键字）。
    n: int = 0
    i: int = skip
    while i < len(b.args_info):
        if b.args_info[i].kind == "posonly":
            n += 1
        i += 1
    return n


# A single variable-length star in a fixed positional signature. Reserve
# space for following positional and named arguments. Snapshot before later
# expressions mutate the source, but report arity errors only after them.
def fixed_star(m: IrMod, f: IrFn, env: Env, call: Node, args: list[Node],
               pos: int, first: int, npos: int, names: list[str], seq_ty: str,
               pending: list[int], kinds: list[str]) -> int:
    if pending:
        unsup("multiple dynamic positional expansions")
    end: int = npos
    for group in call.groups:
        if group.label[0:8] == "keyword ":
            key: str = group.label[8:len(group.label) - 1]
            idx: int = idx_in_list(key, names)
            if idx >= 0 and idx < end:
                end = idx
    j: int = pos + 1
    while j < len(args):
        if args[j].head == "Starred":
            unsup("multiple dynamic positional expansions")
        end -= 1
        j += 1
    if end < first:
        unsup("too many positional arguments around expansion")
    seq: int = gen_expr(m, f, env, args[pos].kids[0])
    # With only *seq, CPython expands the retained sequence after keywords.
    snapshot: int = seq
    if len(args) == 1:
        pin_borrow(m, f, seq)
    else:
        snapshot = e_call_rt(m, f, "pa_list_copy", seq_ty, [seq])
        rc_temp_push(m, f, snapshot)
    pending.append(snapshot)
    pending.append(first)
    pending.append(end)
    kind: str = sk_seq_elem_ty(m.imports, seq_ty)
    if kind == "":
        kind = "unknown"
    while first < end:
        kinds[first] = kind
        first += 1
    return end


def bind_fixed_star(m: IrMod, f: IrFn, env: Env, pending: list[int], bound: list[int],
                    kinds: list[str], meta: list[int], fn: Node, want: list[str], pins: list[int], fi: int, callee: int) -> None:
    if not pending:
        return
    seq: int = pending[0]
    first: int = pending[1]
    end: int = pending[2]
    size: int = e_len(m, f, seq)
    ok: int = fn_new_block(f, "star.bind")
    bad: int = fn_new_block(f, "star.arity")
    required: int = end
    while required > first and meta[4 + required - 1] == 1:
        required -= 1
    if required < end:
        upper: int = fn_new_block(f, "star.upper")
        e_branch(m, f, e_cmp(m, f, "ge", size, e_const_int(m, f, required - first)), upper, bad)
        fn_switch(f, upper)
    test: str = "le" if required < end else "eq"
    if meta[2] == 1 and end == meta[0]:
        test = "ge"
        end_check: int = required
    else:
        end_check = end
    e_branch(m, f, e_cmp(m, f, test, size, e_const_int(m, f, end_check - first)), ok, bad)
    fn_switch(f, bad)
    mod_raise_type_msg(m, f, "TypeError", "incorrect number of positional arguments")
    fn_switch(f, ok)
    i: int = first
    while i < end:
        index: int = e_const_int(m, f, i - first)
        if i < required:
            bound[i] = e_index_get(m, f, seq, index, kinds[i])
        else:
            # Both edges borrow from the sequence or statement temporaries.
            # Clear the merge slot before any later call can unwind.
            slot: int = fn_slot_new(f, want[i])
            present: int = fn_new_block(f, "star.present")
            missing: int = fn_new_block(f, "star.default")
            done: int = fn_new_block(f, "star.join")
            e_branch(m, f, e_cmp(m, f, "lt", index, size), present, missing)
            fn_switch(f, present)
            # 长度运行期才知道。错配只在实际提供该参数时抛出，不能污染缺省分支。
            if kinds[i] != IR_NONE and bad_decl_cross(kinds[i], want[i]) != "":
                mod_raise_type_msg(m, f, "TypeError", "incompatible expanded argument: " + kinds[i] + " -> " + want[i])
            else:
                value: int = e_index_get(m, f, seq, index, kinds[i])
                e_store_slot(m, f, slot, bind_coerce_ty(m, f, value, kinds[i], want[i]))
                e_jump(m, f, done)
            fn_switch(f, missing)
            dn: Node = meth_default_node(fn, meta, i)
            shift: int = meth_meta(fn, 1)[0] - meta[0] if fi < 0 else 0
            dv: list[str] = default_argument(m, f, env, fi, i + shift, dn, "", want[i], callee)
            e_store_slot(m, f, slot, bind_coerce_ty(m, f, int(dv[0]), dv[1], want[i]))
            e_jump(m, f, done)
            fn_switch(f, done)
            bound[i] = e_load_slot(m, f, slot, want[i])
            e_store_slot(m, f, slot, zero_value(m, f, want[i]))
            kinds[i] = want[i]
        # A callee can mutate the original sequence, and the optional
        # merge slot is borrowed even though it looks like a local load.
        print_pin(m, f, bound[i], kinds[i])
        if is_heap(m.imports, kinds[i]) == 1 and f.is_coro == 0:
            pins.append(bound[i])
        i += 1


def meth_bind_args(m: IrMod, f: IrFn, env: Env, n: Node, want: list[str],
                   pnames: list[str], meta: list[int], defn: Node,
                   np_sk: int, pins: list[int]) -> list[int]:
    # bind_args 的方法子集：位置实参按序、关键字按名绑到 pos/kwonly、
    # 缺失项补默认值、逐项 coerce 到形参类型，*args 打包 list、**kwargs 打包 dict。
    # 返回 ABI 实参表（不含 receiver；调用方把 receiver/obj 放在最前）。
    want = meth_abi_order(want, meta)
    pnames = meth_abi_order(pnames, meta)
    npos: int = meta[0]
    nkw: int = meta[1]
    hv: int = meta[2]
    hk: int = meta[3]
    nb: int = npos + nkw
    pending: list[int] = []
    bound: list[int] = []
    bty: list[str] = []
    i: int = 0
    while i < nb:
        bound.append(-1)
        bty.append("")
        i += 1
    vty: str = ""
    lty: str = ""
    vk: int = 0
    vlist: int = -1
    if hv == 1:
        lty = want[npos + nkw]
        vty = m.semantic.types.list_element(lty)
        if vty == "":
            vty = "unknown"
        vk = list_kind_filled_ty(m.imports, lty)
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
        kown = own_kind_of(m.imports, kwty)
    args: list[Node] = positional_segments(m, env, n)
    pos_i: int = 0
    i = 0
    while i < len(args):
        a: Node = args[i]
        if a.kind == "BIN" and a.head == "Starred":
            # bind_args 的 Starred 三路（与 lower_call2.gen_call_bind 同
            # 口径）：定长 tuple 静态展开；固定位置形参未填满时按列表逐项取；
            # 否则 ListExtend 进 *args 打包列表。
            inner: Node = a.kids[0]
            stt: str = expr_type(m, env, inner)
            if ty_is_tuple_ty(stt) == 1 and stt.find("...") < 0:
                ety_t: list[str] = m.semantic.types.tuple_elements(stt)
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
                        harg2: int = e_const_int(m, f, heap_arg_of(m.imports, vty))
                        e_call_rt_void(m, f, "pa_list_append", [vlist, evc, harg2])
                    else:
                        unsup("too many positional arguments")
                    jj += 1
                i += 1
                continue
            if (hv == 0 or (i + 1 == len(args) and pos_i < npos)) and m.policy.call_binding and (ty_is_list_ty(stt) == 1 or ty_is_tuple_ty(stt) == 1):
                pos_i = fixed_star(m, f, env, n, args, i, pos_i, npos, pnames, stt, pending, bty)
                i += 1
                continue
            if pos_i < npos:
                if hv == 0:
                    unsup("dynamic expansion without variadic receiver")
                s: int = gen_expr(m, f, env, inner)
                ety: str = ""
                if ty_is_list_ty(stt) == 1:
                    ety = m.semantic.types.list_element(stt)
                elif ty_is_tuple_ty(stt) == 1:
                    ety = sk_seq_elem_ty(m.imports, stt)
                else:
                    unsup("cannot expand " + stt + " before fixed positional parameters")
                if ety == "":
                    ety = "unknown"
                idx2: int = 0
                while pos_i < npos:
                    # 固定形参统一在末尾 bind_coerce_ty，避免重复转换。
                    bound[pos_i] = e_index_get(m, f, s, e_const_int(m, f, idx2), ety)
                    bty[pos_i] = ety
                    pos_i += 1
                    idx2 += 1
                # 未被固定位置参数消耗的尾部仍须传给 *args。
                rs: int = e_call_rt(m, f, "pa_list_slice", stt,
                                    [s, e_const_int(m, f, idx2),
                                     e_const_int(m, f, INT64_MIN_V),
                                     e_const_int(m, f, 1)])
                rc_temp_push_borrowed(m, f, rs)
                if vlist < 0:
                    z0: int = e_const_int(m, f, 0)
                    zk: int = e_const_int(m, f, vk)
                    vlist = e_call_rt(m, f, "pa_list_new", lty, [z0, zk])
                    rc_temp_push(m, f, vlist)
                meth_star_extend(m, f, vlist, rs, stt, ety, vty, lty)
                i += 1
                continue
            if hv == 0:
                gen_expr(m, f, env, inner)
                unsup("too many positional arguments")
            s = gen_expr(m, f, env, inner)
            et1: str = ""
            if stt == IR_STR:
                sl: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [s])
                rc_temp_push_borrowed(m, f, sl)
                s = sl
                et1 = IR_STR
                stt = "list[str]"
            elif ty_is_list_ty(stt) == 1:
                et1 = m.semantic.types.list_element(stt)
            elif ty_is_tuple_ty(stt) == 1:
                et1 = sk_seq_elem_ty(m.imports, stt)
            else:
                unsup("cannot expand " + stt + " into *args")
            if et1 == "":
                et1 = "unknown"
            if vlist < 0:
                z0 = e_const_int(m, f, 0)
                zk = e_const_int(m, f, vk)
                vlist = e_call_rt(m, f, "pa_list_new", lty, [z0, zk])
                rc_temp_push(m, f, vlist)
            meth_star_extend(m, f, vlist, s, stt, et1, vty, lty)
            i += 1
            continue
        if pos_i < npos:
            expw: str = m.expect
            m.expect = want[pos_i]
            aty: str = expr_type(m, env, a)
            check_dynamic_list_param(m, f, env, defn, pnames[pos_i], a, aty, want[pos_i])
            av: int = -1
            if want[pos_i] == "big":
                aty = "big"
                av = gen_big_value(m, f, env, a)
            elif dynamic_dict_literal(a, want[pos_i]):
                av = gen_dict_literal(m, f, env, a, want[pos_i])
                aty = want[pos_i]
            elif boxed_list_literal(a, aty, want[pos_i]):
                av = gen_list_typed_literal(m, f, env, a, want[pos_i], 1)
                aty = want[pos_i]
            else:
                av = gen_expr(m, f, env, a)
            m.expect = expw
            pin_argument(m, f, av, pins)
            bound[pos_i] = av
            bty[pos_i] = aty
            pos_i += 1
        elif hv == 1:
            aty = expr_type(m, env, a)
            expv: str = m.expect
            m.expect = vty
            av = gen_expr(m, f, env, a)
            m.expect = expv
            if vlist < 0:
                z0: int = e_const_int(m, f, 0)
                zk: int = e_const_int(m, f, vk)
                vlist = e_call_rt(m, f, "pa_list_new", lty, [z0, zk])
                rc_temp_push(m, f, vlist)
            av = coerce(m, f, av, aty, vty)
            atye: str = aty
            if aty == IR_FLOAT and vty == "unknown":
                atye = "unknown"
            elif aty == IR_INT and vty == IR_FLOAT:
                atye = IR_FLOAT
            retain_elem_kind(m, f, av, vk, atye)
            harg: int = e_const_int(m, f, heap_arg_of(m.imports, vty))
            e_call_rt_void(m, f, "pa_list_append", [vlist, av, harg])
            pos_i += 1
        else:
            unsup("too many positional arguments")
        i += 1
    kwd = keyword_pack(m, f, env, n, kdty)
    method_id: int = -defn.line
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
            if pnames[j] == knm:
                ki = j
                break
            j += 1
        if ki >= 0:
            if bound[ki] != -1:
                unsup("got multiple values for argument '" + knm + "'")
            if dynamic_dict_literal(kval, want[ki]):
                bound[ki] = gen_dict_literal(m, f, env, kval, want[ki])
                bty[ki] = want[ki]
            elif kval.head == "List" and boxed_list_literal(kval, expr_type(m, env, kval), want[ki]):
                bound[ki] = gen_list_typed_literal(m, f, env, kval, want[ki], 1)
                bty[ki] = want[ki]
                pin_argument(m, f, bound[ki], pins)
            else:
                bty[ki] = expr_type(m, env, kval)
                check_dynamic_list_param(m, f, env, defn, pnames[ki], kval, bty[ki], want[ki])
                bound[ki] = gen_expr(m, f, env, kval)
                pin_argument(m, f, bound[ki], pins)
        elif hk == 1:
            if kwd < 0:
                d1: int = e_const_int(m, f, 1)
                d2: int = e_const_int(m, f, 1)
                d3: int = e_const_int(m, f, kown)
                dm1: int = e_const_int(m, f, -1)
                dm2: int = e_const_int(m, f, -1)
                kwd = e_call_rt(m, f, "pa_dict_new", kdty, [d1, d2, d3, dm1, dm2])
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
    if packed >= 0:
        bind_keyword_pack(m, f, env, packed, np_sk, pnames, pending, bound, bty, meta, defn, want, method_id, -1)
    else:
        bind_fixed_star(m, f, env, pending, bound, bty, meta, defn, want, pins, method_id, -1)
    if hv == 1 and len(pending) > 0:
        vlist = star_tail(m, f, pending, lty)
    i = 0
    while i < nb:
        if bound[i] == -1:
            dn: Node = meth_default_node(defn, meta, i)
            if dn.kind == "":
                unsup("missing required argument '" + pnames[i] + "'")
            # bind_args 用调用点行号（c.line）发默认值常量；默认表达式
            # 节点自身的行号是 def 行，这里临时对齐到调用点（IR 文本逐字节）。
            shift: int = meth_meta(defn, 1)[0] - npos
            di: int = gfind(m, default_slot_name(m, method_id, i + shift))
            if di >= 0:
                bty[i] = want[i]
                bound[i] = e_load_global(m, f, di, want[i])
            else:
                dn.line = n.line
                bty[i] = expr_type(m, env, dn)
                bound[i] = gen_expr(m, f, env, dn)
        i += 1
    argvs: list[int] = []
    i = 0
    while i < nb:
        # 模块链：容器元素域不同的实参先 promote_container。
        bound[i] = bind_coerce_ty(m, f, bound[i], bty[i], want[i])
        i += 1
    # 出参回到源码序：pos -> *args -> kwonly -> **kwargs，与函数体槽位一致。
    i = 0
    while i < npos:
        argvs.append(bound[i])
        i += 1
    if hv == 1:
        if vlist < 0:
            z1: int = e_const_int(m, f, 0)
            zk2: int = e_const_int(m, f, vk)
            vlist = e_call_rt(m, f, "pa_list_new", lty, [z1, zk2])
            rc_temp_push(m, f, vlist)
        argvs.append(vlist)
    i = npos
    while i < nb:
        argvs.append(bound[i])
        i += 1
    if hk == 1:
        if kwd < 0:
            d1b: int = e_const_int(m, f, 1)
            d2b: int = e_const_int(m, f, 1)
            d3b: int = e_const_int(m, f, kown)
            dm1b: int = e_const_int(m, f, -1)
            dm2b: int = e_const_int(m, f, -1)
            kwd = e_call_rt(m, f, "pa_dict_new", kdty, [d1b, d2b, d3b, dm1b, dm2b])
            rc_temp_push(m, f, kwd)
        argvs.append(kwd)
    return argvs

def meth_star_extend(m: IrMod, f: IrFn, vlist: int, s: int, stt: str,
                     et: str, vty: str, lty: str) -> None:
    # 把展开源 s（静态类型 stt、元素类型 et）并入 *args 打包列表 vlist。
    # ListExtend 是内存拷贝、不做逐元素 coerce：元素域不一致时先
    # bind_args 用 promote_container 重建；重建不了就 fail-closed（在
    # 这里静默裸拷贝，会把 int 位模式塞进 list[float] 之类的静默错值）。
    src: int = s
    if et != vty:
        direct: bool = False
        if vty == "unknown" and et != IR_FLOAT and et != "big" and et != "complex":
            # unknown 域：机器字/堆指针原样存入是安全的（float/big/complex
            # 需要装箱/标签，不能裸拷贝）。
            direct = True
        elif cls_assignable_ty(m.imports, vty, et) == 1:
            # 类指针上转型：同为 8 字节堆指针，无指令。
            direct = True
        if not direct:
            conv: int = promote_container(m, f, src, stt, lty)
            if conv < 0:
                unsup("cannot expand " + stt + " into '*args' of " + lty)
            src = conv
    e_call_rt_void(m, f, "pa_list_extend", [vlist, src])

def meth_ptlist(imports_ctx: PyImportContext, cn: str, mn: str, b: Node, pn: list[str], dc_synth: int,
                mkind: int = 0) -> list[str]:
    # 方法完整 ABI 形参类型表（含 self/cls；*args → list[T]、**kwargs →
    # dict[str,T]；缺注解记 "" 待推断，合成 __eq__ 第二参按 unknown）。
    pt: list[str] = []
    # @staticmethod 没有隐式 self → 第 0 参是普通形参。
    skip0: int = 0 if mkind == 1 else 1
    k: int = 0
    while k < len(b.args_info):
        a: ArgRec = b.args_info[k]
        ctx2: str = "param " + cn + "." + mn + "." + pn[k]
        if k == 0 and skip0 == 1:
            # @classmethod 的首参是**类对象**（cls），不是实例。
            if mkind == 2:
                pt.append("type[" + cn + "]")
            else:
                pt.append(cn)
        elif dc_synth == 1:
            pt.append("unknown")
        elif a.kind == "vararg":
            t: str = "unknown"
            if a.ann.kind != "":
                t = cls_ann_ty(imports_ctx, a.ann, ctx2)
                if t == "":
                    t = "unknown"
            pt.append("list[" + t + "]")
        elif a.kind == "kwarg":
            t = "unknown"
            if a.ann.kind != "":
                t = cls_ann_ty(imports_ctx, a.ann, ctx2)
                if t == "":
                    t = "unknown"
            pt.append("dict[str, " + t + "]")
        else:
            pt.append(cls_ann_ty(imports_ctx, a.ann, ctx2))
        k += 1
    return pt


def is_class_factory_method(fn: Node) -> int:
    decs: list[Node] = grp_all(fn, "decorator:")
    if len(decs) == 1 and decs[0].head == "Name(classmethod)":
        return 1
    return 0


def bind_method_list_arg(m: IrMod, f: IrFn, env: Env, ci: Cls, mi: int, i: int,
                         arg: Node, v: int, src: str, dst: str) -> int:
    # 普通方法和构造器快速路径都省略 self。以实际定义者的参数名查注解。
    owner: Cls = m.imports.registry.items[ci.lk_owner[mi]]
    fn: Node = owner.method_defs[ci.lk_own[mi]]
    check_dynamic_list_param(m, f, env, fn, ci.lk_pnames[mi][i + 1], arg, src, dst)
    return bind_coerce_ty(m, f, v, src, dst)


def method_payload(m: IrMod, f: IrFn, env: Env, n: Node, ci: Cls, mi: int, pins: list[int]) -> list[int]:
    # 绑定调用者给出的参数，跳过接收者；保留默认值和仅关键字参数。
    owner: Cls = m.imports.registry.items[ci.lk_owner[mi]]
    j: int = ci.lk_own[mi]
    fn: Node = owner.method_defs[j]
    want: list[str] = []
    names: list[str] = []
    k: int = 1
    while k < len(ci.lk_pnames[mi]):
        names.append(ci.lk_pnames[mi][k])
        want.append(ci.lk_ptys[mi][k])
        k += 1
    return meth_bind_args(m, f, env, n, want, names, owner.method_meta[j], fn, meth_nposonly(fn, 1), pins)


def call_class_method(m: IrMod, f: IrFn, env: Env, n: Node, receiver: Node, ci: Cls, mi: int) -> int:
    # 类名调用传实际类对象。它不是普通未绑定 C.m(self, ...) 的第一个实参。
    if receiver.head != "Name(" + ci.name + ")" or fn_slot_find(f, ci.name) >= 0:
        unsup("classmethod requires a class receiver")
    owner: Cls = m.imports.registry.items[ci.lk_owner[mi]]
    fi: int = owner.method_fidx[ci.lk_own[mi]]
    if fi < 0:
        unsup("classmethod called before definition")
    receiver_v: int = gen_expr(m, f, env, receiver)
    if fn_vty(f, receiver_v) != "type[" + ci.name + "]":
        unsup("shadowed classmethod receiver")
    argv: list[int] = [receiver_v]
    pins: list[int] = []
    for av in method_payload(m, f, env, n, ci, mi, pins):
        argv.append(av)
    rt: str = ci.lk_rets[mi]
    result: int = e_call_direct(m, f, fi, rt, argv)
    rc_method_result(m, f, result, rt)
    release_arguments(m, f, pins)
    return result


def class_obj_value(m: IrMod, f: IrFn, cname: str) -> int:
    # 取运行期类对象（隐藏全局 __pyadamas$class$C；借用，不进临时栈）。
    gi: int = gfind(m, "__pyadamas$class$" + cname)
    if gi < 0:
        unsup("class object global missing: " + cname)
    return e_load_global(m, f, gi, "type[" + cname + "]")


def class_obj_ref(m: IrMod, f: IrFn, cname: str) -> int:
    # 类对象全局的**前向引用**（类体降级早于后续类定义时先声明全局）。
    # 使用点一定在类定义求值之后（@classmethod 调用；初始化前读到 0 只影响
    # 同一性比较的兜底分支，不会解引用）。
    gi: int = gfind(m, "__pyadamas$class$" + cname)
    if gi < 0:
        gi = gadd(m, "__pyadamas$class$" + cname, "type[" + cname + "]")
    return e_load_global(m, f, gi, "type[" + cname + "]")


def cm_receiver_cls(scope_ctx: PyImportContext, ci: Cls, raw: Node, env: Env) -> str:
    # @classmethod 调用点的 cls 取**接收者实际类**：
    #   C.m(...)   → C（类名接收者）
    #   obj.m(...) → obj 的静态类（运行期类由 vtable 特化副本给出）
    # 静态类名不可判定时 fail-closed（调用点报「classmethod requires a class receiver」）。
    if is_name_expr(raw):
        nm: str = head_args(raw.head)
        if cls_find(scope_ctx, nm) >= 0 and env.find(nm) < 0:
            return nm
    return ci.name


def call_static_method(m: IrMod, f: IrFn, env: Env, n: Node, ci: Cls,
                       mi: int, recv: int) -> int:
    # @staticmethod —— 没有隐式 self，实参按书写顺序绑定。
    # 实例接收者（recv >= 0）按运行期类解析槽（vcall.static，self 不传参）；
    # 类接收者（recv < 0）与终态实例直调编译期解析出的实现。
    own_c: int = ci.lk_owner[mi]
    own_j: int = ci.lk_own[mi]
    oci: Cls = m.imports.registry.items[own_c]
    pins: list[int] = []
    pin_argument(m, f, recv, pins)
    argv: list[int] = meth_bind_args(m, f, env, n, ci.lk_ptys[mi],
                                      ci.lk_pnames[mi], oci.method_meta[own_j],
                                      oci.method_defs[own_j],
                                      meth_nposonly(oci.method_defs[own_j], 0), pins)
    rty: str = ci.lk_rets[mi]
    slot: int = ci.lk_slots[mi]
    fidx: int = -1
    if slot >= 0 and slot < len(ci.vtable):
        fidx = ci.vtable[slot]
    res: int = -1
    if recv < 0 or (m.identity.entry == 1 and cls_sealed(m.imports, ci) and fidx >= 0):
        if fidx < 0:
            unsup("static method not compiled: " + ci.name)
        res = e_call_direct(m, f, fidx, rty, argv)
    else:
        res = e_vcall_static(m, f, slot, rty, recv, argv)
    rc_method_result(m, f, res, rty)
    release_arguments(m, f, pins)
    return res


def call_cmethod_on(m: IrMod, f: IrFn, env: Env, n: Node, ci: Cls, mi: int,
                    cls_name: str) -> int:
    # @classmethod —— 第一个实参是**类对象**（cls），不是实例。
    own_c: int = ci.lk_owner[mi]
    own_j: int = ci.lk_own[mi]
    oci: Cls = m.imports.registry.items[own_c]
    fi: int = oci.method_fidx[own_j]
    if fi < 0:
        unsup("classmethod called before definition")
    argv: list[int] = [class_obj_value(m, f, cls_name)]
    # 方法表里的形参表含 cls（占第 0 位）；绑定实参时跳过它。
    want: list[str] = []
    names: list[str] = []
    k: int = 1
    while k < len(ci.lk_pnames[mi]):
        names.append(ci.lk_pnames[mi][k])
        want.append(ci.lk_ptys[mi][k])
        k += 1
    pins: list[int] = []
    for av in meth_bind_args(m, f, env, n, want, names, oci.method_meta[own_j],
                             oci.method_defs[own_j],
                             meth_nposonly(oci.method_defs[own_j], 1), pins):
        argv.append(av)
    rt: str = ci.lk_rets[mi]
    res: int = e_call_direct(m, f, fi, rt, argv)
    rc_method_result(m, f, res, rt)
    release_arguments(m, f, pins)
    return res


def prop_getter_idx(cl: Cls, attr: str) -> int:
    # property getter 的方法下标（-1 = 没有）。
    return cl.prop_getters.get(attr, -1)


def prop_setter_idx(cl: Cls, attr: str) -> int:
    # property setter 的方法下标（-1 = 没有）。
    return cl.prop_setters.get(attr, -1)


def prop_deleter_idx(cl: Cls, attr: str) -> int:
    # property deleter 的方法下标（-1 = 没有；del obj.p 走 @del：槽）。
    return cl.prop_deleters.get(attr, -1)


def call_prop_getter(m: IrMod, f: IrFn, env: Env, base: Node, ci: Cls,
                     attr: str) -> int:
    # 读 property → 调 getter 槽（vcall；self = 接收者）。
    gj: int = prop_getter_idx(ci, attr)
    if gj < 0:
        unsup("property getter missing: " + ci.name + "." + attr)
    owner_cid: int = ci.prop_getter_owners.get(attr, ci.cid)
    owner: Cls = m.imports.registry.items[owner_cid]
    gslot: int = owner.method_slots[gj]
    grt: str = owner.method_rets[gj]
    recv: int = gen_expr(m, f, env, base)
    res: int = e_vcall(m, f, gslot, grt, [recv])
    rc_method_result(m, f, res, grt)
    return res


def call_prop_setter(m: IrMod, f: IrFn, env: Env, base: Node, value: int,
                     vty: str, ci: Cls, attr: str) -> None:
    recv: int = gen_expr(m, f, env, base)
    prop_store_value(m, f, recv, value, vty, ci, attr)


def prop_store_value(m: IrMod, f: IrFn, recv: int, value: int, vty: str,
                     ci: Cls, attr: str) -> None:
    sj: int = prop_setter_idx(ci, attr)
    if sj < 0:
        unsup("property setter missing: " + ci.name + "." + attr)
    owner_cid2: int = ci.prop_setter_owners.get(attr, ci.cid)
    owner2: Cls = m.imports.registry.items[owner_cid2]
    sslot: int = owner2.method_slots[sj]
    if len(owner2.method_ptys[sj]) != 2:
        unsup("property setter signature: " + attr)
    want: str = owner2.method_ptys[sj][1]
    av: int = coerce(m, f, value, vty, want)
    e_vcall(m, f, sslot, IR_NONE, [recv, av])


def meth_ctor_abi(m: IrMod, f: IrFn, env: Env, n: Node, ci: Cls, mi: int,
                  obj: int) -> None:
    # __init__ 带默认值/仅关键字/*args/**kwargs 的构造实参绑定（
    # lower_construct：obj.new/字段默认值之后 bind_args，再补 obj 调用）。
    argv: list[int] = [obj]
    pins: list[int] = []
    avs: list[int] = method_payload(m, f, env, n, ci, mi, pins)
    k = 0
    while k < len(avs):
        argv.append(avs[k])
        k += 1
    if ci.init_fidx >= 0:
        e_call_direct(m, f, ci.init_fidx, ci.lk_rets[mi], argv)
    else:
        e_vcall(m, f, ci.init_slot, ci.lk_rets[mi], argv)
    release_arguments(m, f, pins)


def meth_call_abi(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, ci: Cls,
                  mi: int) -> int:
    # 非简单方法调用：显式未绑定 C.m(obj, ...)（m->sig 含 self，直调槽实现）
    # 与普通实例调用的 bind_args 绑定（receiver 先求值，再位置/关键字/默认值）。
    own_c: int = ci.lk_owner[mi]
    own_j: int = ci.lk_own[mi]
    oci: Cls = m.imports.registry.items[own_c]
    rk0: list[Node] = fn0.kids
    explicit_cls: bool = False
    if len(rk0) >= 1 and is_name_expr(rk0[0]):
        if cls_find(m.imports, head_args(rk0[0].head)) >= 0:
            explicit_cls = True
    argv: list[int] = []
    pins: list[int] = []
    if explicit_cls:
        mfull: list[int] = meth_meta_self(oci.method_meta[own_j])
        argv = meth_bind_args(m, f, env, n, ci.lk_ptys[mi], ci.lk_pnames[mi],
                              mfull, oci.method_defs[own_j],
                              meth_nposonly(oci.method_defs[own_j], 0), pins)
    else:
        recv0: int = gen_expr(m, f, env, fn0.kids[0])
        pin_argument(m, f, recv0, pins)
        avs: list[int] = method_payload(m, f, env, n, ci, mi, pins)
        argv.append(recv0)
        k = 0
        while k < len(avs):
            argv.append(avs[k])
            k += 1
    rty: str = ci.lk_rets[mi]
    slot: int = ci.lk_slots[mi]
    fidx: int = -1
    if slot >= 0 and slot < len(ci.vtable):
        fidx = ci.vtable[slot]
    # 直调非布局基类实现时，self 要先挪到该基类的字段块起点。
    self_cid: int = ci.cid
    if explicit_cls:
        xa: list[Node] = maybe_grp(n, "args:")
        if xa:
            self_cid = cls_find(m.imports, ty_opt_strip(expr_type(m, env, xa[0])))
        else:
            self_cid = -1
    want_cid: int = own_c
    if fidx >= 0 and mi_is_thunk_fidx(m, fidx):
        want_cid = ci.cid
    if len(argv) > 0 and fidx >= 0:
        argv[0] = mi_call_self_adjust(m, f, argv[0], self_cid, want_cid)
    if explicit_cls:
        if fidx < 0:
            unsup("explicit method call on uncompiled method")
        res: int = e_call_direct(m, f, fidx, rty, argv)
    elif m.identity.entry == 1 and cls_sealed(m.imports, ci) and fidx >= 0:
        res = e_call_direct(m, f, fidx, rty, argv)
    else:
        res = e_vcall(m, f, slot, rty, argv)
    rc_method_result(m, f, res, rty)
    release_arguments(m, f, pins)
    return res


def call_cmethod_inst(m: IrMod, f: IrFn, env: Env, n: Node, ci: Cls, mi: int,
                      cls_name: str, recv_node: Node) -> int:
    # 实例接收者上的 @classmethod（Config("z").describe()）：接收者求值
    # （副作用），cls 用静态类对象（class_object_for(recv_ty->cls)）；
    # 接收者本身是类对象值（cls.m()）时直接用该运行期类对象。
    rv: int = gen_expr(m, f, env, recv_node)
    clsv: int = rv
    if class_val_ty(m, env, recv_node) == "":
        clsv = class_obj_value(m, f, cls_name)
    own_c: int = ci.lk_owner[mi]
    own_j: int = ci.lk_own[mi]
    oci: Cls = m.imports.registry.items[own_c]
    fi: int = oci.method_fidx[own_j]
    if fi < 0:
        unsup("classmethod called before definition")
    argv: list[int] = [clsv]
    want: list[str] = []
    names: list[str] = []
    k: int = 1
    while k < len(ci.lk_pnames[mi]):
        names.append(ci.lk_pnames[mi][k])
        want.append(ci.lk_ptys[mi][k])
        k += 1
    pins: list[int] = []
    for av in meth_bind_args(m, f, env, n, want, names, oci.method_meta[own_j],
                             oci.method_defs[own_j],
                             meth_nposonly(oci.method_defs[own_j], 1), pins):
        argv.append(av)
    rt: str = ci.lk_rets[mi]
    res: int = e_call_direct(m, f, fi, rt, argv)
    rc_method_result(m, f, res, rt)
    release_arguments(m, f, pins)
    return res
