# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_op_method.py —— R49：str/int/big 方法调用降级（从原 lower_op.py 切出）。
# 顺序契约：lower_expr.py → lower_op.py → lower_print.py → lower_op_method.py → lower_call.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def method_attr_name(fn0: Node) -> str:
    h: str = fn0.head
    return h[11:len(h) - 1]


def method_ret_ty(m: IrMod, env: Env, attr: str, rty: str) -> str:
    if rty == IR_STR:
        if attr == "isascii" or attr == "isdigit" or attr == "isalpha" or attr == "isspace":
            return IR_BOOL
        if attr == "isupper" or attr == "islower" or attr == "isalnum":
            return IR_BOOL
        if attr == "startswith" or attr == "endswith":
            return IR_BOOL
        if attr == "find" or attr == "rfind" or attr == "count":
            return IR_INT
        if attr == "upper" or attr == "lower" or attr == "casefold" or attr == "capitalize":
            return IR_STR
        if attr == "title" or attr == "swapcase":
            return IR_STR
        if attr == "strip" or attr == "lstrip" or attr == "rstrip":
            return IR_STR
        if attr == "expandtabs" or attr == "zfill":
            return IR_STR
        if attr == "replace" or attr == "removeprefix" or attr == "removesuffix":
            return IR_STR
        if attr == "ljust" or attr == "rjust" or attr == "center":
            return IR_STR
        if attr == "join":
            return IR_STR
        # R40 L4：str.split 返回 list[str]（RC 堆对象，元素 str）。
        if attr == "split":
            return "list[str]"
        # R60 cov-eq：str.format() 的静态结果类型 = str（stage0 method.cpp）。
        if attr == "format":
            return IR_STR
    if rty == IR_INT or rty == IR_BOOL:
        if attr == "bit_count" or attr == "bit_length":
            return IR_INT
    # R37 G14：list.pop / list.insert。
    if container_elem_ty(rty) != "":
        if attr == "pop":
            return container_elem_ty(rty)
        if attr == "insert":
            return IR_NONE
    # R57 T-COV：dict.items()/keys()/values()（stage0 method_containers 物化为
    # 新 list：items = list[tuple[K, V]]，keys/values = 同序 list[K]/list[V]）。
    if ty_is_dict_ty(rty) == 1:
        if attr == "items":
            return "list[tuple[" + dict_key_ty(rty) + ", " + dict_val_ty(rty) + "]]"
        if attr == "keys":
            return "list[" + dict_key_ty(rty) + "]"
        if attr == "values":
            return "list[" + dict_val_ty(rty) + "]"
        # R60 T-COV B04：Counter 计数排序（stage0 method_containers.cpp：
        # pyadamas 扩展，Counter 返回普通 dict，most_common 是 dict 方法）。
        if attr == "most_common":
            return "list[tuple[" + dict_key_ty(rty) + ", " + IR_INT + "]]"
    # R60 cov-set：set / dict / list.copy 方法返回类型（实现在 lower_set.py）。
    if ty_is_set_ty(rty) == 1:
        setet: str = set_elem_ty(rty)
        if attr == "pop":
            return setet
        if (attr == "copy" or attr == "union" or attr == "intersection" or
                attr == "difference" or attr == "symmetric_difference"):
            return rty
        if attr == "issubset" or attr == "issuperset" or attr == "isdisjoint":
            return IR_BOOL
        if (attr == "add" or attr == "remove" or attr == "discard" or
                attr == "clear" or attr == "update" or attr == "difference_update" or
                attr == "intersection_update" or attr == "symmetric_difference_update"):
            return IR_NONE
    if ty_is_dict_ty(rty) == 1:
        drt: str = dict_method_ret_ty(attr, rty)
        if drt != "":
            return drt
    if ty_is_list_ty(rty) == 1 and attr == "copy":
        return rty
    unsup("method call ." + attr)
    return IR_INT


def m_arg_str(m: IrMod, f: IrFn, env: Env, args: list[Node], i: int, attr: str) -> int:
    if i >= len(args):
        unsup("method ." + attr + " missing str argument")
    if expr_type(m, env, args[i]) != IR_STR:
        unsup("method ." + attr + " str argument type")
    return gen_expr(m, f, env, args[i])


def m_arg_int(m: IrMod, f: IrFn, env: Env, args: list[Node], i: int,
              dflt: int, attr: str) -> int:
    if i >= len(args):
        return e_const_int(m, f, dflt)
    t: str = expr_type(m, env, args[i])
    if t != IR_INT and t != IR_BOOL:
        unsup("method ." + attr + " int argument type")
    return gen_expr(m, f, env, args[i])


def m_arity(attr: str, args: list[Node], lo: int, hi: int) -> None:
    if len(args) < lo or len(args) > hi:
        unsup("method ." + attr + " arity")


def emit_str_method(m: IrMod, f: IrFn, recv: int, op: int, ret: str,
                    a0: int, a1: int, a2: int) -> int:
    opv: int = e_const_int(m, f, op)
    if a0 < 0:
        a0 = e_const_int(m, f, 0)
    if a1 < 0:
        a1 = e_const_int(m, f, 0)
    if a2 < 0:
        a2 = e_const_int(m, f, 0)
    v: int = e_call_rt(m, f, "pa_str_method", ret, [recv, opv, a0, a1, a2])
    if is_heap(ret):
        rc_temp_push_borrowed(m, f, v)
    return v


def gen_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # R60 cov-eq：str.format() 最小建模（在下面的关键字通用拒绝之前分派；
    # 实现见 lower_op_eq.py 的 gen_str_format）。
    if attr == "format":
        if expr_type(m, env, fn0.kids[0]) == IR_STR:
            return gen_str_format(m, f, env, n, fn0)
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword " and lab != "args:":
            # R60 cov-set：dict.update(**kwargs) 是唯一接受关键字的 set/dict 方法。
            if attr != "update" or ty_is_dict_ty(expr_type(m, env, fn0.kids[0])) == 0:
                unsup("method keyword argument")
        ig += 1
    args: list[Node] = maybe_grp(n, "args:")
    rty: str = expr_type(m, env, fn0.kids[0])
    # R60 covasync3：asyncio 原语实例方法（Event/Lock/Queue/Semaphore）的
    # rt 直调表（stage0 lower_method_native）。接收者/实参求值序由 gen 函数保证。
    if asyncio_prim_base(rty) != "":
        return gen_asyncio_prim_method(m, f, env, n, fn0, attr)
    # R60：生成器对象方法（stage0 lower/method/method_native.cpp 的
    # lower_method_generator）：__next__ → pa_gen_next；send → pa_gen_send。
    # 接收者先求值，再求实参；结果机器字按生成器元素类型 retype 并进临时栈。
    if generator_elem_ty(rty) != "":
        et2: str = generator_elem_ty(rty)
        recv2: int = gen_expr(m, f, env, fn0.kids[0])
        if attr == "__next__":
            m_arity(attr, args, 0, 0)
            rv2: int = e_call_rt(m, f, "pa_gen_next", "unknown", [recv2])
        elif attr == "send":
            m_arity(attr, args, 1, 1)
            sv2: int = gen_expr(m, f, env, args[0])
            sv2 = coerce(m, f, sv2, expr_type(m, env, args[0]), "unknown")
            rv2 = e_call_rt(m, f, "pa_gen_send", "unknown", [recv2, sv2])
        else:
            unsup("method ." + attr + " on generator")
            return -1
        if et2 != "unknown":
            rv2 = e_mov(m, f, rv2, et2)
        if is_heap(et2) == 1:
            rc_temp_push_borrowed(m, f, rv2)
        elif et2 == "unknown":
            rc_temp_push_unknown(m, f, rv2)
        return rv2
    if rty == IR_STR:
        ret: str = method_ret_ty(m, env, attr, rty)
        # 无参方法：stage0 在 emit_op 内先造 op 常量、再补 3 个 0 实参。
        op: int = -1
        if attr == "isascii":
            op = 34
        elif attr == "isdigit":
            op = 23
        elif attr == "isalpha":
            op = 24
        elif attr == "isspace":
            op = 25
        elif attr == "isupper":
            op = 26
        elif attr == "islower":
            op = 27
        elif attr == "isalnum":
            op = 28
        elif attr == "upper":
            op = 0
        elif attr == "lower" or attr == "casefold":
            op = 1
        elif attr == "capitalize":
            op = 21
        elif attr == "title":
            op = 22
        elif attr == "swapcase":
            op = 36
        if op >= 0:
            m_arity(attr, args, 0, 0)
            recv0: int = gen_expr(m, f, env, fn0.kids[0])
            return emit_str_method(m, f, recv0, op, ret, -1, -1, -1)
        if attr == "strip" or attr == "lstrip" or attr == "rstrip":
            m_arity(attr, args, 0, 1)
            base: int = 2
            if attr == "lstrip":
                base = 3
            elif attr == "rstrip":
                base = 4
            recv1: int = gen_expr(m, f, env, fn0.kids[0])
            if len(args) == 0:
                return emit_str_method(m, f, recv1, base, ret, -1, -1, -1)
            chars: int = m_arg_str(m, f, env, args, 0, attr)
            return emit_str_method(m, f, recv1, base + 3, ret, chars, -1, -1)
        if attr == "expandtabs":
            m_arity(attr, args, 0, 1)
            recv2: int = gen_expr(m, f, env, fn0.kids[0])
            tabsz: int = m_arg_int(m, f, env, args, 0, 8, attr)
            return emit_str_method(m, f, recv2, 37, ret, tabsz, -1, -1)
        if attr == "zfill":
            m_arity(attr, args, 1, 1)
            recv3: int = gen_expr(m, f, env, fn0.kids[0])
            width: int = m_arg_int(m, f, env, args, 0, 0, attr)
            return emit_str_method(m, f, recv3, 17, ret, width, -1, -1)
        if attr == "removeprefix" or attr == "removesuffix":
            m_arity(attr, args, 1, 1)
            op2: int = 29
            if attr == "removesuffix":
                op2 = 30
            recv4: int = gen_expr(m, f, env, fn0.kids[0])
            aff: int = m_arg_str(m, f, env, args, 0, attr)
            return emit_str_method(m, f, recv4, op2, ret, aff, -1, -1)
        if attr == "find" or attr == "rfind":
            m_arity(attr, args, 1, 3)
            op3: int = 12
            if attr == "rfind":
                op3 = 13
            recv5: int = gen_expr(m, f, env, fn0.kids[0])
            sub: int = m_arg_str(m, f, env, args, 0, attr)
            start: int = m_arg_int(m, f, env, args, 1, 0, attr)
            endv: int = m_arg_int(m, f, env, args, 2, 9223372036854775807, attr)
            return emit_str_method(m, f, recv5, op3, ret, sub, start, endv)
        if attr == "count":
            m_arity(attr, args, 1, 3)
            recv6: int = gen_expr(m, f, env, fn0.kids[0])
            sub2: int = m_arg_str(m, f, env, args, 0, attr)
            start2: int = m_arg_int(m, f, env, args, 1, 0, attr)
            endv2: int = m_arg_int(m, f, env, args, 2, 9223372036854775807, attr)
            return emit_str_method(m, f, recv6, 16, ret, sub2, start2, endv2)
        if attr == "startswith" or attr == "endswith":
            m_arity(attr, args, 1, 1)
            op4: int = 14
            if attr == "endswith":
                op4 = 15
            recv7: int = gen_expr(m, f, env, fn0.kids[0])
            pfx: int = m_arg_str(m, f, env, args, 0, attr)
            return emit_str_method(m, f, recv7, op4, ret, pfx, -1, -1)
        if attr == "ljust" or attr == "rjust" or attr == "center":
            m_arity(attr, args, 1, 2)
            op5: int = 18
            if attr == "rjust":
                op5 = 19
            elif attr == "center":
                op5 = 20
            recv8: int = gen_expr(m, f, env, fn0.kids[0])
            w2: int = m_arg_int(m, f, env, args, 0, 0, attr)
            fill: int = -1
            if len(args) == 2:
                fill = m_arg_str(m, f, env, args, 1, attr)
            return emit_str_method(m, f, recv8, op5, ret, w2, fill, -1)
        if attr == "replace":
            m_arity(attr, args, 2, 3)
            recv9: int = gen_expr(m, f, env, fn0.kids[0])
            old: int = m_arg_str(m, f, env, args, 0, attr)
            new: int = m_arg_str(m, f, env, args, 1, attr)
            cnt: int = m_arg_int(m, f, env, args, 2, -1, attr)
            return emit_str_method(m, f, recv9, 11, ret, old, new, cnt)
        if attr == "join":
            # R37 G13：sep.join(list[str]) → pa_str_method(sep, op=10, list)。
            m_arity(attr, args, 1, 1)
            aty_j: str = expr_type(m, env, args[0])
            if aty_j != "list[str]":
                unsup("join argument type " + aty_j)
            recvj: int = gen_expr(m, f, env, fn0.kids[0])
            listj: int = gen_expr(m, f, env, args[0])
            return emit_str_method(m, f, recvj, 10, ret, listj, -1, -1)
        if attr == "split":
            # R40 L4：str.split —— 返回 list[str]（RC 堆对象）。
            # stage0 -O0 IR 口径（常量创建顺序 = 参数求值顺序，op 常量在 emit_op
            # 内、晚于 a0/a1）：
            #   split()          → SplitWs=8,   a0/a1/a2 = 0
            #   split(sep[, n])  → SplitSep=9,  a0=sep, a1=maxsplit（默认 -1）
            #   split(None[, n]) → SplitWsMax=40, a0=maxsplit（默认 -1）
            m_arity(attr, args, 0, 2)
            recvs: int = gen_expr(m, f, env, fn0.kids[0])
            if len(args) == 0:
                return emit_str_method(m, f, recvs, 8, ret, -1, -1, -1)
            t_sp: str = expr_type(m, env, args[0])
            if t_sp == IR_NONE:
                mxs: int = m_arg_int(m, f, env, args, 1, -1, attr)
                return emit_str_method(m, f, recvs, 40, ret, mxs, -1, -1)
            seps: int = m_arg_str(m, f, env, args, 0, attr)
            mxs2: int = m_arg_int(m, f, env, args, 1, -1, attr)
            return emit_str_method(m, f, recvs, 9, ret, seps, mxs2, -1)
    if rty == IR_INT or rty == IR_BOOL:
        if attr == "bit_count" or attr == "bit_length":
            m_arity(attr, args, 0, 0)
            recv10: int = gen_expr(m, f, env, fn0.kids[0])
            nm: str = "pa_int_bit_count"
            if attr == "bit_length":
                nm = "pa_int_bit_length"
            return e_call_rt(m, f, nm, IR_INT, [recv10])
    # R37 G14：list.pop([idx]) / list.insert(idx, value)。pop 先取元素（借用），
    # 堆元素补 rc_inc + 登记临时栈（del 会释放容器那份引用），再删；insert 对
    # 堆值先 retain 再带元素种类调 pa_list_insert。
    ety14: str = container_elem_ty(rty)
    if ety14 != "":
        if attr == "pop":
            m_arity(attr, args, 0, 1)
            recv11: int = gen_expr(m, f, env, fn0.kids[0])
            idx11: int = -1
            if len(args) == 0:
                lv11: int = e_len(m, f, recv11)
                one11: int = e_const_int(m, f, 1)
                idx11 = e_bin(m, f, "sub", lv11, one11)
            else:
                it11: str = expr_type(m, env, args[0])
                idx11 = gen_expr(m, f, env, args[0])
                idx11 = coerce(m, f, idx11, it11, IR_INT)
            ev11: int = e_index_get(m, f, recv11, idx11, ety14)
            if is_heap(ety14) == 1:
                rc_inc(m, f, ev11)
                e_call_rt_void(m, f, "pa_rc_temp", [ev11])
                f.rc_pushes += 1
            e_call_rt_void(m, f, "pa_list_del_index", [recv11, idx11])
            return ev11
        if attr == "insert":
            m_arity(attr, args, 2, 2)
            recv12: int = gen_expr(m, f, env, fn0.kids[0])
            it12: str = expr_type(m, env, args[0])
            idx12: int = gen_expr(m, f, env, args[0])
            idx12 = coerce(m, f, idx12, it12, IR_INT)
            vt12: str = expr_type(m, env, args[1])
            exp12: str = m.expect
            m.expect = ety14
            vv12: int = gen_expr(m, f, env, args[1])
            m.expect = exp12
            vv12 = coerce(m, f, vv12, vt12, ety14)
            if is_heap(ety14) == 1:
                retain_elem(m, f, vv12)
            kd12: int = e_const_int(m, f, own_kind_of(ety14))
            e_call_rt_void(m, f, "pa_list_insert", [recv12, idx12, vv12, kd12])
            return e_const_none(m, f)
    # R55 cover2：list.clear() / dict.clear()（stage0 method_containers.cpp）：
    # list → pa_list_set_len(recv, 0)；dict → pa_dict_clear(recv)。
    if attr == "clear":
        bt0: str = expr_type(m, env, fn0.kids[0])
        if ty_is_list_ty(bt0) == 1:
            m_arity(attr, args, 0, 0)
            recv13: int = gen_expr(m, f, env, fn0.kids[0])
            z13: int = e_const_int(m, f, 0)
            e_call_rt_void(m, f, "pa_list_set_len", [recv13, z13])
            return e_const_none(m, f)
        if ty_is_dict_ty(bt0) == 1:
            m_arity(attr, args, 0, 0)
            recv14: int = gen_expr(m, f, env, fn0.kids[0])
            e_call_rt_void(m, f, "pa_dict_clear", [recv14])
            return e_const_none(m, f)
    # R57 T-COV：dict.items()/keys()/values() → pa_dict_items/keys/values 物化
    # 新 list（堆值进临时栈；借用口径与 stage0 -O0 同）。
    if ty_is_dict_ty(rty) == 1 and (attr == "items" or attr == "keys" or attr == "values"):
        m_arity(attr, args, 0, 0)
        rtd: str = method_ret_ty(m, env, attr, rty)
        symd: str = "pa_dict_keys"
        if attr == "items":
            symd = "pa_dict_items"
        elif attr == "values":
            symd = "pa_dict_values"
        recvd: int = gen_expr(m, f, env, fn0.kids[0])
        vd: int = e_call_rt(m, f, symd, rtd, [recvd])
        rc_temp_push_borrowed(m, f, vd)
        return vd
    # R60 T-COV B04：dict.most_common([n])（stage0 method_containers.cpp）：
    # recv 先求值，再发缺省 n=-1 的 const（实参给定时是死指令，保持逐字节），
    # 实参给定时覆盖 n；结果 list[tuple[K,int]] 进临时栈。
    if ty_is_dict_ty(rty) == 1 and attr == "most_common":
        m_arity(attr, args, 0, 1)
        recvm: int = gen_expr(m, f, env, fn0.kids[0])
        nmc: int = e_const_int(m, f, -1)
        if len(args) == 1:
            nmc = coerce(m, f, gen_expr(m, f, env, args[0]),
                         expr_type(m, env, args[0]), IR_INT)
        rtm: str = method_ret_ty(m, env, attr, rty)
        vm: int = e_call_rt(m, f, "pa_collections_most_common", rtm, [recvm, nmc])
        rc_temp_push_borrowed(m, f, vm)
        return vm
    # R60 cov-set：set / dict / list.copy 的方法面（实现见 lower_set.py）。
    if ty_is_set_ty(rty) == 1:
        return gen_set_method_call(m, f, env, n, fn0, attr, args, rty)
    if ty_is_dict_ty(rty) == 1:
        return gen_dict_method_call(m, f, env, n, fn0, attr, args, rty)
    if ty_is_list_ty(rty) == 1 and attr == "copy":
        m_arity(attr, args, 0, 0)
        recvcp: int = gen_expr(m, f, env, fn0.kids[0])
        vcp: int = e_call_rt(m, f, "pa_list_copy", rty, [recvcp])
        rc_temp_push_borrowed(m, f, vcp)
        return vcp
    unsup("method call ." + attr)
    return 0


def call_has_keywords(n: Node) -> int:
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl[0:8] == "keyword " and gl != "args:":
            return 1
        ig += 1
    return 0


# R61 T-COV B15：只有「空容器字面量洞」（b = [] / d = {}）的全局可按使用点
# 证据细化；[None] * n / 调用结果等停在 list[unknown] 的**非洞**类型不能被
# 细化（stage0 的 fill_hole 只填 fresh hole，narrow_none_placeholder 实测）。
EMPTY_GLOB_NAMES: list[str] = []


def empty_glob_reset() -> None:
    while len(EMPTY_GLOB_NAMES) > 0:
        EMPTY_GLOB_NAMES.pop()


def empty_glob_add(nm: str) -> None:
    i: int = 0
    while i < len(EMPTY_GLOB_NAMES):
        if EMPTY_GLOB_NAMES[i] == nm:
            return
        i += 1
    EMPTY_GLOB_NAMES.append(nm)


def refine_gelem(m: IrMod, env: Env, gi: int, et: str) -> None:
    # 把一个 `list[unknown]` 全局的元素类型按使用证据细化（stage0 typecheck 的
    # 洞回填在 -O0 canonical 子集里的可见形态）。证据未知/空串时不动。
    if et == "" or et == "unknown":
        return
    if idx_in_list(m.globals_n[gi], EMPTY_GLOB_NAMES) < 0:
        return
    cur: str = m.globals_t[gi]
    if cur[0:5] != "list[":
        return
    inner: str = cur[5:len(cur) - 1]
    if inner == "unknown":
        m.globals_t[gi] = "list[" + et + "]"
        env.set(m.globals_n[gi], m.globals_t[gi])
        return
    jt: str = infer_join(inner, et)
    if jt != inner:
        m.globals_t[gi] = "list[" + jt + "]"
        env.set(m.globals_n[gi], m.globals_t[gi])


def refine_gdict(m: IrMod, env: Env, gi: int, kt: str, vt: str) -> None:
    # 空 dict 全局的键/值类型洞回填（stage0 typecheck 按 d[k]=v 写回证据）。
    # 无证据时保持 dict[unknown, unknown]（canonical dict_unknown_param 同口径）。
    if gi < 0:
        return
    if idx_in_list(m.globals_n[gi], EMPTY_GLOB_NAMES) < 0:
        return
    cur: str = m.globals_t[gi]
    if cur[0:5] != "dict[":
        return
    ck: str = dict_key_ty(cur)
    cv: str = dict_val_ty(cur)
    nk: str = ck
    nv: str = cv
    if ck == "unknown" and kt != "" and kt != "unknown":
        nk = kt
    if cv == "unknown" and vt != "" and vt != "unknown":
        nv = vt
    if nk != ck or nv != cv:
        m.globals_t[gi] = "dict[" + nk + ", " + nv + "]"
        env.set(m.globals_n[gi], m.globals_t[gi])


def refine_expr(m: IrMod, env: Env, n: Node) -> None:
    # 表达式侧的空 list 全局细化证据：
    #   * g.append(x) / g.insert(i, x) / g.extend(list[T])
    #   * 把 g 作为实参传给形参类型已知为 list[T] 的用户函数。
    k: str = n.kind
    if k == "CALL":
        fk: list[Node] = grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        if len(fk) == 1:
            fn0: Node = fk[0]
            if fn0.kind == "BIN" and fn0.head[0:11] == "Attribute(.":
                recv: Node = fn0.kids[0]
                if recv.kind == "LEAF" and recv.head[0:5] == "Name(":
                    gn: str = head_args(recv.head)
                    gi: int = gfind(m, gn)
                    if gi >= 0 and m.globals_t[gi] == "list[unknown]":
                        attr: str = method_attr_name(fn0)
                        et: str = ""
                        if attr == "append" and len(args) >= 1:
                            et = expr_type(m, env, args[0])
                        elif attr == "insert" and len(args) >= 2:
                            et = expr_type(m, env, args[1])
                        elif attr == "extend" and len(args) >= 1:
                            at: str = expr_type(m, env, args[0])
                            if at[0:5] == "list[":
                                et = at[5:len(at) - 1]
                        refine_gelem(m, env, gi, et)
            elif fn0.kind == "LEAF" and fn0.head[0:5] == "Name(":
                cnf: str = head_args(fn0.head)
                fi: int = fn_find(m, cnf)
                if fi > 0:
                    pt: list[str] = m.fn_params[fi - 1]
                    ai: int = 0
                    while ai < len(pt) and ai < len(args):
                        ag: Node = args[ai]
                        if ag.kind == "LEAF" and ag.head[0:5] == "Name(" and pt[ai][0:5] == "list[":
                            gia: int = gfind(m, head_args(ag.head))
                            if gia >= 0:
                                refine_gelem(m, env, gia, pt[ai][5:len(pt[ai]) - 1])
                        ai += 1
    i: int = 0
    while i < len(n.kids):
        refine_expr(m, env, n.kids[i])
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            refine_expr(m, env, gk[ii])
            ii += 1
        j += 1


def refine_stmts(m: IrMod, env: Env, stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign" or h[0:10] == "AugAssign(":
                vals: list[Node] = maybe_grp(st, "value:")
                vt: str = ""
                if len(vals) == 1:
                    vt = expr_type(m, env, vals[0])
                    # `b = []` 自身不是细化证据（expr_type 的默认 int 只表示
                    # 「洞未被填」）；重绑定成具体列表字面量才是证据。
                    if is_empty_list_lit(vals[0]) == 1:
                        vt = ""
                j: int = 0
                while j < len(st.groups):
                    lab: str = st.groups[j].label
                    if lab == "target:" and len(vt) > 0:
                        tg: Node = st.groups[j].kids[0]
                        if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
                            gi2: int = gfind(m, head_args(tg.head))
                            if gi2 >= 0 and vt[0:5] == "list[":
                                refine_gelem(m, env, gi2, vt[5:len(vt) - 1])
                        elif tg.kind == "BIN" and tg.head == "Subscript" and len(tg.kids) == 2:
                            base: Node = tg.kids[0]
                            if base.kind == "LEAF" and base.head[0:5] == "Name(":
                                gid: int = gfind(m, head_args(base.head))
                                refine_gelem(m, env, gid, vt)
                                if gid >= 0 and len(vt) > 0 and m.globals_t[gid][0:5] == "dict[":
                                    ktd: str = expr_type(m, env, tg.kids[1])
                                    refine_gdict(m, env, gid, ktd, vt)
                    refine_expr(m, env, st.groups[j].kids[0])
                    j += 1
            else:
                j = 0
                while j < len(st.groups):
                    refine_expr(m, env, st.groups[j].kids[0])
                    j += 1
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                lab2: str = st.groups[j].label
                if lab2 == "body:" or lab2 == "orelse:":
                    refine_stmts(m, env, st.groups[j].kids)
                else:
                    refine_expr(m, env, st.groups[j].kids[0])
                j += 1
        elif k == "WHILE":
            refine_expr(m, env, grp(st, "cond:")[0])
            refine_stmts(m, env, grp(st, "body:"))
            og3: list[Node] = maybe_grp(st, "orelse:")
            if len(og3) > 0:
                refine_stmts(m, env, og3)
        elif k == "FOR":
            refine_expr(m, env, grp(st, "target:")[0])
            refine_expr(m, env, grp(st, "iter:")[0])
            # R56 covunk：模块级 for 的循环变量全局在 infer 期按**未细化**的
            # list[unknown] 记成 unknown；此处洞证据细化后再按迭代源元素类型回填
            # （stage0 typecheck 的模块循环变量类型口径）。
            tgf0: Node = grp(st, "target:")[0]
            if tgf0.kind == "LEAF" and tgf0.head[0:5] == "Name(":
                gif0: int = gfind(m, head_args(tgf0.head))
                if gif0 >= 0 and m.globals_t[gif0] == "unknown":
                    ityf0: str = expr_type(m, env, grp(st, "iter:")[0])
                    etyf0: str = ""
                    if ty_is_list_ty(ityf0) == 1:
                        if list_inner_ty(ityf0) != "unknown":
                            etyf0 = list_inner_ty(ityf0)
                    elif ityf0 == IR_STR:
                        etyf0 = IR_STR
                    elif ityf0 == "bytes":
                        etyf0 = IR_INT
                    if etyf0 != "":
                        m.globals_t[gif0] = etyf0
                        env.set(head_args(tgf0.head), etyf0)
            refine_stmts(m, env, grp(st, "body:"))
            og4: list[Node] = maybe_grp(st, "orelse:")
            if len(og4) > 0:
                refine_stmts(m, env, og4)
        elif k == "TRY":
            refine_stmts(m, env, grp(st, "body:"))
            j = 0
            while j < len(st.groups):
                lab3: str = st.groups[j].label
                if lab3[0:7] == "except " or lab3 == "finally:":
                    refine_stmts(m, env, st.groups[j].kids)
                j += 1
            refine_stmts(m, env, st.elsebody)
        elif k == "WITH":
            j = 0
            while j < len(st.kids):
                refine_expr(m, env, st.kids[j])
                j += 1
            j = 0
            while j < len(st.groups):
                refine_stmts(m, env, st.groups[j].kids)
                j += 1
        elif k == "FUNCDEF" or k == "CLASSDEF":
            pass
        else:
            j = 0
            while j < len(st.groups):
                refine_expr(m, env, st.groups[j].kids[0])
                j += 1
            # ExprStmt / Return / Raise 这类语句的表达式在 kids 里（parser
            # 的 BIN 语句节点），也要走一遍细化证据扫描。
            j = 0
            while j < len(st.kids):
                refine_expr(m, env, st.kids[j])
                j += 1
        i += 1


def refine_empty_globals(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # 按模块级语句顺序收集 list[unknown] 全局的细化证据（stage0 typecheck 的
    # 洞回填口径：append/insert/extend 的元素类型、已知 list[T] 形参的实参、
    # 下标写/重绑定的值类型）。无证据时保持 list[unknown]（542_bisect_accept
    # 里 `b = []` 只被未知签名函数消费，stage0 就停在 list[unknown]）。
    refine_stmts(m, env, stmts)
