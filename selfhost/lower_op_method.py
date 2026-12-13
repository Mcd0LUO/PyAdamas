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
        # R61 T-COV B14：str 方法面余项（stage0 lower/method/method_str.cpp）。
        if attr == "partition" or attr == "rpartition":
            return "tuple[" + IR_STR + ", " + IR_STR + ", " + IR_STR + "]"
        if attr == "rindex" or attr == "index":
            return IR_INT
        if attr == "rsplit":
            return "list[str]"
        if attr == "splitlines":
            return "list[str]"
        if attr == "translate":
            return IR_STR
    if rty == IR_INT or rty == IR_BOOL:
        if attr == "bit_count" or attr == "bit_length":
            return IR_INT
        # R61 T-COV B14：int 方法面（stage0 lower/method/method.cpp）。
        if attr == "as_integer_ratio":
            return "tuple[" + IR_INT + ", " + IR_INT + "]"
        if attr == "to_bytes":
            # stage0 typecheck 没给 to_bytes 结果定 str（tc 类型 unknown，
            # IR 调用另标 str）→ print 走 pa_print_any。
            return "unknown"
        if attr == "is_integer":
            return IR_BOOL
        if attr == "conjugate":
            return rty
    if rty == IR_FLOAT:
        # R61 T-COV B14：float 方法面（is_integer/hex/as_integer_ratio/conjugate）。
        if attr == "is_integer":
            return IR_BOOL
        if attr == "as_integer_ratio":
            return "tuple[" + IR_INT + ", " + IR_INT + "]"
        if attr == "hex":
            # stage0 tc 类型 unknown（lower 的 IR 调用另标 str）→ print 走
            # pa_print_any（tests/run/vect_tail_scalar.py 实测口径）。
            return "unknown"
        if attr == "conjugate":
            return IR_FLOAT
    # R37 G14：list.pop / list.insert。
    if container_elem_ty(rty) != "":
        if attr == "pop":
            return container_elem_ty(rty)
        if attr == "insert":
            return IR_NONE
    # R74 cov：list[unknown]（元素洞）的 insert 不分元素类型（返回值恒 None，
    # 元素所有权交运行期 pa_list_prep 定型）。
    if ty_is_list_ty(rty) == 1 and list_inner_ty(rty) == "unknown" and attr == "insert":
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
    # R61 T-COV B14：list/tuple 的 index/count → int；list 的
    # remove/extend/sort/reverse → None（tuple 没有这些方法）。
    if ty_is_list_ty(rty) == 1:
        if attr == "index" or attr == "count":
            return IR_INT
        if attr == "remove" or attr == "extend" or attr == "sort" or attr == "reverse":
            return IR_NONE
    if ty_is_tuple_ty(rty) == 1:
        if attr == "index" or attr == "count":
            return IR_INT
    unsup("method call ." + attr + " rty=" + rty)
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


def seq_cmp_kind(et: str) -> int:
    # R61 T-COV B14：stage0 Lowerer::key_kind —— in/index/count/remove 的元素
    # 比较种类（0 int/bool/None、1 str、2 float、4 big、3 其它按机器字）。
    if et == IR_INT or et == IR_BOOL or et == IR_NONE:
        return 0
    if et == IR_STR:
        return 1
    if et == IR_FLOAT:
        return 2
    if et == "big":
        return 4
    return 3


def seq_sort_kind(et: str) -> int:
    # R61 T-COV B14：stage0 Lowerer::sort_kind —— list.sort 的元素比较种类。
    if et == "u64":
        return 5
    if (et == IR_INT or et == IR_BOOL or et == "i8" or et == "i16" or
            et == "i32" or et == "i64" or et == "u8" or et == "u16" or
            et == "u32"):
        return 0
    if et == IR_FLOAT:
        return 1
    if et == IR_STR:
        return 2
    if et == "big" or ty_is_tuple_ty(et) == 1 or ty_is_list_ty(et) == 1:
        return 4
    # 0.951+：Optional[T]/None 走 kind 6（未知域的严格口径）。
    if et == IR_NONE or (len(et) > 7 and et[len(et) - 7:len(et)] == " | None"):
        return 6
    return 3


def seq_sort_desc_ty(t: str, depth: int) -> str:
    # R61 T-COV B14：stage0 Lowerer::append_sort_desc 的单类型编码
    # （i/f/s/u = int/float/str/u64，b = big，l+子 = list/变长 tuple，
    #  t+arity+逐位置 = 定长 tuple，x = 机器字/未建模）；"" = 预算超限。
    if depth > 12:
        return ""
    if t == IR_INT or t == IR_BOOL or t == IR_NONE:
        return "i"
    if t == "u64":
        return "u"
    if t == IR_FLOAT:
        return "f"
    if t == IR_STR:
        return "s"
    if t == "big":
        return "b"
    if ty_is_list_ty(t) == 1:
        inner: str = list_inner_ty(t)
        if inner == "":
            inner = "unknown"
        sub: str = seq_sort_desc_ty(inner, depth + 1)
        if sub == "":
            return ""
        return "l" + sub
    if ty_is_tuple_ty(t) == 1:
        ets: list[str] = tuple_elem_tys(t)
        if len(ets) == 2 and ets[1] == "...":
            sub2: str = seq_sort_desc_ty(ets[0], depth + 1)
            if sub2 == "":
                return ""
            return "l" + sub2
        if len(ets) == 0:
            # 裸/空 tuple：stage0 按变长形态（'l' + unknown 的 'x'）。
            return "lx"
        if len(ets) > 255:
            return ""
        s: str = "t" + chr(len(ets))
        i: int = 0
        while i < len(ets):
            d: str = seq_sort_desc_ty(ets[i], depth + 1)
            if d == "":
                return ""
            s += d
            i += 1
        return s
    return "x"


def seq_sort_desc(et: str) -> str:
    # stage0 Lowerer::sort_desc：只有 kind 4 有描述串；产不出退 "x"。
    if seq_sort_kind(et) != 4:
        return ""
    d: str = seq_sort_desc_ty(et, 0)
    if d == "":
        return "x"
    return d


def to_bytes_order(n: Node) -> str:
    # stage0 method.cpp 的 to_bytes byteorder：字符串字面量或裸名（big/little）。
    if n.kind != "LEAF":
        unsup("to_bytes() byteorder must be a literal 'big' or 'little'")
    h: str = n.head
    if h[0:9] == "Constant(":
        return str_const_value(n)
    if h[0:5] == "Name(":
        return head_args(h)
    unsup("to_bytes() byteorder must be a literal 'big' or 'little'")
    return ""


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
    args: list[Node] = maybe_grp(n, "args:")
    # R63 B02：Optional[T] 接收者的方法分派按内层 T（机器字表示同 T；stage0
    # 的表达式静态类型在窄化后是 T，IR 接收者 vreg 类型仍是 "T | None"）。
    rty: str = ty_opt_strip(expr_type(m, env, fn0.kids[0]))
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword " and lab != "args:":
            # R60 cov-set：dict.update(**kwargs) 是唯一接受关键字的 set/dict 方法；
            # R61 T-COV B14：list.sort(reverse=) 接受字面量 reverse 关键字；
            # R62 T-COV B17：list.sort(key=) 的键表机制（sk_build_keys）。
            if (attr == "sort" and ty_is_list_ty(rty) == 1 and
                    (lab == "keyword reverse:" or lab == "keyword key:")):
                pass
            elif attr != "update" or ty_is_dict_ty(rty) == 0:
                unsup("method keyword argument")
        ig += 1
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
            # R70：未启动的生成器只接受 send(None)；unknown 域里 None 与整数 0
            # 同为 0，所以按实参静态类型传 non_none 指示（对齐 stage0
            # method_native.cpp 的 pa_gen_send 第三实参）。
            saty: str = expr_type(m, env, args[0])
            snn: int = 1
            if (saty == "unknown" or saty == "None" or ty_opt_inner(saty) != ""
                    or ty_union_domain(saty) == 1):
                snn = 0
            rv2 = e_call_rt(m, f, "pa_gen_send", "unknown",
                            [recv2, sv2, e_const_int(m, f, snn)])
        elif attr == "throw":
            # R73 T-COV B08：stage0 lower_method_generator 的 throw() ——
            # throw(ExcClass) 等价于 throw(ExcClass())（ExcValueNew 0 参），
            # 其余实参按 unknown 域 coerce；call.rt pa_gen_throw(recv, exc)。
            m_arity(attr, args, 1, 1)
            cn2: str = ""
            a0: Node = args[0]
            if a0.kind == "LEAF" and a0.head[0:5] == "Name(":
                nm2: str = head_args(a0.head)
                if is_exc_name(nm2) == 1:
                    cn2 = nm2
                else:
                    cix2: int = cls_find(nm2)
                    if cix2 >= 0 and CLASSES[cix2].is_exc == 1:
                        cn2 = CLASSES[cix2].name
            ev2: int = -1
            if cn2 != "":
                ev2 = gen_exc_value(m, f, env, a0, cn2)
            else:
                ev2 = gen_expr(m, f, env, a0)
                ev2 = coerce(m, f, ev2, expr_type(m, env, a0), "unknown")
            rv2 = e_call_rt(m, f, "pa_gen_throw", "unknown", [recv2, ev2])
        elif attr == "close":
            # R61 T-COV B14：stage0 lower_method_generator 的 close() ——
            # call_void(GenClose, {recv}) + const.none 返回。
            m_arity(attr, args, 0, 0)
            e_call_rt_void(m, f, "pa_gen_close", [recv2])
            return e_const_none(m, f)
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
        if attr == "find" or attr == "rfind" or attr == "rindex" or attr == "index":
            m_arity(attr, args, 1, 3)
            op3: int = 12
            if attr == "rfind":
                op3 = 13
            elif attr == "rindex":
                op3 = 35
            recv5: int = gen_expr(m, f, env, fn0.kids[0])
            sub: int = m_arg_str(m, f, env, args, 0, attr)
            start: int = m_arg_int(m, f, env, args, 1, 0, attr)
            endv: int = m_arg_int(m, f, env, args, 2, 9223372036854775807, attr)
            pos: int = emit_str_method(m, f, recv5, op3, ret, sub, start, endv)
            if attr == "index":
                # stage0 method_str.cpp：pos < 0 → raise ValueError("substring not found")。
                okb: int = fn_new_block(f, "str.index.ok")
                badb: int = fn_new_block(f, "str.index.bad")
                zc0: int = e_const_int(m, f, 0)
                okv: int = e_cmp(m, f, "ge", pos, zc0)
                e_branch(m, f, okv, okb, badb)
                fn_switch(f, badb)
                tv: int = e_const_str(m, f, intern_str(m, "ValueError"))
                mv: int = e_const_str(m, f, intern_str(m, "substring not found"))
                if f.zc_depth > 0:
                    e_call_rt_void(m, f, "pa_eh_raise", [tv, mv])
                else:
                    e_call_rt_void(m, f, "pa_raise", [tv, mv])
                fn_switch(f, okb)
            return pos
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
                if is_empty_list_lit(args[0]) == 1:
                    # R61 T-COV B14：stage0 tc 给空 list 字面量 list[unknown]
                    # （0 元素 join 合法）；IR 侧 list.new{} 标 list[unknown]。
                    recvj0: int = gen_expr(m, f, env, fn0.kids[0])
                    listj0: int = gen_empty_list_want(m, f, "list[unknown]")
                    return emit_str_method(m, f, recvj0, 10, ret, listj0, -1, -1)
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
        if attr == "rsplit":
            # R61 T-COV B14：stage0 的 rsplit 分支（op 与 split 同形，语义从右往左）：
            #   rsplit()          → SplitWs=8
            #   rsplit(sep[, n])  → RSplit=39, a0=sep, a1=maxsplit（默认 -1）
            #   rsplit(None[, n]) → RSplitWsMax=41, a0=maxsplit（默认 -1）
            m_arity(attr, args, 0, 2)
            recvr: int = gen_expr(m, f, env, fn0.kids[0])
            if len(args) == 0:
                return emit_str_method(m, f, recvr, 8, ret, -1, -1, -1)
            t_rs: str = expr_type(m, env, args[0])
            if t_rs == IR_NONE:
                mxr: int = m_arg_int(m, f, env, args, 1, -1, attr)
                return emit_str_method(m, f, recvr, 41, ret, mxr, -1, -1)
            sepr: int = m_arg_str(m, f, env, args, 0, attr)
            mxr2: int = m_arg_int(m, f, env, args, 1, -1, attr)
            return emit_str_method(m, f, recvr, 39, ret, sepr, mxr2, -1)
        if attr == "splitlines":
            # R61 T-COV B14：str.splitlines()（op 31，无实参）→ list[str]。
            m_arity(attr, args, 0, 0)
            recvl: int = gen_expr(m, f, env, fn0.kids[0])
            return emit_str_method(m, f, recvl, 31, ret, -1, -1, -1)
        if attr == "partition" or attr == "rpartition":
            # R61 T-COV B14：stage0 method_str.cpp ——
            # %t = call.rt pa_str_partition(recv, sep, const_int(from_right))；
            # 返回值 (before, sep, after) 三元组（stage0 不 push_temp）。
            m_arity(attr, args, 1, 1)
            recvp: int = gen_expr(m, f, env, fn0.kids[0])
            sepp: int = m_arg_str(m, f, env, args, 0, attr)
            reflag: int = 0
            if attr == "rpartition":
                reflag = 1
            flg: int = e_const_int(m, f, reflag)
            return e_call_rt(m, f, "pa_str_partition", ret, [recvp, sepp, flg])
        if attr == "translate":
            # R61 T-COV B14：str.translate(dict[int, str|None|int])（op 38，a0=表）。
            m_arity(attr, args, 1, 1)
            recvt: int = gen_expr(m, f, env, fn0.kids[0])
            tbl: int = gen_expr(m, f, env, args[0])
            return emit_str_method(m, f, recvt, 38, ret, tbl, -1, -1)
    if rty == IR_INT or rty == IR_BOOL:
        if attr == "bit_count" or attr == "bit_length":
            m_arity(attr, args, 0, 0)
            recv10: int = gen_expr(m, f, env, fn0.kids[0])
            nm: str = "pa_int_bit_count"
            if attr == "bit_length":
                nm = "pa_int_bit_length"
            return e_call_rt(m, f, nm, IR_INT, [recv10])
        # R61 T-COV B14：int 方法面（stage0 lower/method/method.cpp 0.952 分支）。
        if attr == "as_integer_ratio":
            m_arity(attr, args, 0, 0)
            recv11: int = gen_expr(m, f, env, fn0.kids[0])
            return e_call_rt(m, f, "pa_int_as_integer_ratio",
                             "tuple[" + IR_INT + ", " + IR_INT + "]", [recv11])
        if attr == "conjugate":
            m_arity(attr, args, 0, 0)
            return gen_expr(m, f, env, fn0.kids[0])
        if attr == "is_integer":
            # stage0：整数/布尔的 is_integer() 恒 True（实参照常求值后丢弃）。
            recv12: int = gen_expr(m, f, env, fn0.kids[0])
            ia: int = 0
            while ia < len(args):
                gen_expr(m, f, env, args[ia])
                ia += 1
            return e_const_bool(m, f, 1)
        if attr == "to_bytes":
            # stage0：(v, n, little) → pa_int_to_bytes；byteorder 必须是字面量
            # 'big'/'little'（Name 形态同 stage0）。
            if len(args) < 1 or len(args) > 2:
                unsup("to_bytes() argument count")
            recv13: int = gen_expr(m, f, env, fn0.kids[0])
            nty: str = expr_type(m, env, args[0])
            nv: int = gen_expr(m, f, env, args[0])
            nv = coerce(m, f, nv, nty, IR_INT)
            # stage0 恒先发一个 const.int 0（little 缺省），2 实参时再覆盖。
            lv: int = e_const_int(m, f, 0)
            if len(args) == 2:
                od: str = to_bytes_order(args[1])
                if od != "big" and od != "little":
                    unsup("to_bytes() byteorder must be a literal 'big' or 'little'")
                lvs: int = 0
                if od == "little":
                    lvs = 1
                lv = e_const_int(m, f, lvs)
            return e_call_rt(m, f, "pa_int_to_bytes", IR_STR, [recv13, nv, lv])
    if rty == IR_FLOAT:
        # R61 T-COV B14：float 方法面（stage0 method.cpp 0.952 分支）。
        if attr == "is_integer":
            m_arity(attr, args, 0, 0)
            recv14: int = gen_expr(m, f, env, fn0.kids[0])
            return e_call_rt(m, f, "pa_float_is_integer", IR_BOOL, [recv14])
        if attr == "as_integer_ratio":
            m_arity(attr, args, 0, 0)
            recv15: int = gen_expr(m, f, env, fn0.kids[0])
            return e_call_rt(m, f, "pa_float_as_integer_ratio",
                             "tuple[" + IR_INT + ", " + IR_INT + "]", [recv15])
        if attr == "hex":
            m_arity(attr, args, 0, 0)
            recv16: int = gen_expr(m, f, env, fn0.kids[0])
            # stage0 只 call_runtime（不 push_temp；tc 类型 unknown）。
            return e_call_rt(m, f, "pa_float_hex", IR_STR, [recv16])
        if attr == "conjugate":
            m_arity(attr, args, 0, 0)
            return gen_expr(m, f, env, fn0.kids[0])
    # R37 G14：list.pop([idx]) / list.insert(idx, value)。pop 先取元素（借用），
    # 堆元素补 rc_inc + 登记临时栈（del 会释放容器那份引用），再删；insert 对
    # 堆值先 retain 再带元素种类调 pa_list_insert。
    ety14: str = container_elem_ty(rty)
    # R74 cov：list[unknown] 的 insert 走通用预协定型路径（ety=unknown）。
    if ety14 == "" and ty_is_list_ty(rty) == 1 and list_inner_ty(rty) == "unknown":
        ety14 = "unknown"
    if ety14 != "":
        if attr == "pop":
            if ety14 == "unknown":
                unsup("pop on list[unknown]")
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
            # stage0：move_fresh → store_list_elem（pa_list_prep/retain）→
            # ListInsert(..., heap_arg(et))。
            owned12: int = take_owned_fresh(m, f, vv12, ety14, vt12)
            store_list_elem_pa(m, f, recv12, rty, vv12, vt12, owned12)
            kd12: int = e_const_int(m, f, heap_arg_of(ety14))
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
    # R61 T-COV B14：list/tuple 的 index/count 与 list 的 remove/extend/sort/reverse
    # （stage0 lower/method/method_containers.cpp）。元素比较种类/排序描述符见
    # seq_cmp_kind / seq_sort_kind / seq_sort_desc。
    seq_et: str = container_elem_ty(rty)
    seq_is_list: int = 0
    if ty_is_list_ty(rty) == 1:
        seq_is_list = 1
        if seq_et == "" and list_inner_ty(rty) == "unknown":
            seq_et = "unknown"
        # R74 cov：list[big] 的 index/count/remove/sort（key_kind 4 = big 按值比较）。
        if seq_et == "" and list_inner_ty(rty) == "big":
            seq_et = "big"
    if seq_et == "" and ty_is_tuple_ty(rty) == 1:
        tes_l: list[str] = tuple_elem_tys(rty)
        if len(tes_l) > 0 and tes_l[0] != "...":
            seq_et = tes_l[0]
    if seq_et != "":
        if attr == "index":
            m_arity(attr, args, 1, 3)
            recvq: int = gen_expr(m, f, env, fn0.kids[0])
            vty_q: str = expr_type(m, env, args[0])
            vq: int = gen_expr(m, f, env, args[0])
            vq = coerce(m, f, vq, vty_q, seq_et)
            stq: int = 0
            spq: int = 0
            if len(args) >= 2:
                sty_q: str = expr_type(m, env, args[1])
                stq = coerce(m, f, gen_expr(m, f, env, args[1]), sty_q, IR_INT)
            else:
                stq = e_const_int(m, f, 0)
            if len(args) >= 3:
                spy_q: str = expr_type(m, env, args[2])
                spq = coerce(m, f, gen_expr(m, f, env, args[2]), spy_q, IR_INT)
            else:
                spq = e_const_int(m, f, 9223372036854775807)
            ekq: int = e_const_int(m, f, seq_cmp_kind(seq_et))
            return e_call_rt(m, f, "pa_list_index", IR_INT,
                             [recvq, vq, ekq, stq, spq])
        if attr == "count":
            m_arity(attr, args, 1, 1)
            recvc: int = gen_expr(m, f, env, fn0.kids[0])
            vty_c: str = expr_type(m, env, args[0])
            vc: int = gen_expr(m, f, env, args[0])
            vc = coerce(m, f, vc, vty_c, seq_et)
            ekc: int = e_const_int(m, f, seq_cmp_kind(seq_et))
            return e_call_rt(m, f, "pa_list_count", IR_INT, [recvc, vc, ekc])
        if attr == "remove" and seq_is_list == 1:
            m_arity(attr, args, 1, 1)
            recvrm: int = gen_expr(m, f, env, fn0.kids[0])
            vty_rm: str = expr_type(m, env, args[0])
            vrm: int = gen_expr(m, f, env, args[0])
            vrm = coerce(m, f, vrm, vty_rm, seq_et)
            ekrm: int = e_const_int(m, f, seq_cmp_kind(seq_et))
            zrm: int = e_const_int(m, f, 0)
            mxrm: int = e_const_int(m, f, 9223372036854775807)
            idxrm: int = e_call_rt(m, f, "pa_list_index", IR_INT,
                                   [recvrm, vrm, ekrm, zrm, mxrm])
            e_call_rt_void(m, f, "pa_list_del_index", [recvrm, idxrm])
            return e_const_none(m, f)
        if attr == "extend" and seq_is_list == 1:
            m_arity(attr, args, 1, 1)
            recve: int = gen_expr(m, f, env, fn0.kids[0])
            oty_e: str = expr_type(m, env, args[0])
            other_e: int = gen_expr(m, f, env, args[0])
            if ty_is_list_ty(oty_e) == 1 or ty_is_tuple_ty(oty_e) == 1:
                e_call_rt_void(m, f, "pa_list_extend", [recve, other_e])
                return e_const_none(m, f)
            unsup("list.extend() argument type " + oty_e)
        if attr == "reverse" and seq_is_list == 1:
            m_arity(attr, args, 0, 0)
            recvv: int = gen_expr(m, f, env, fn0.kids[0])
            e_call_rt_void(m, f, "pa_list_reverse", [recvv])
            return e_const_none(m, f)
        if attr == "sort" and seq_is_list == 1:
            # stage0：pa_list_sort(recv, kind, desc)；reverse= 只接受字面量
            # True/False（排完再 pa_list_reverse）；key= 走键表 + by_inplace。
            m_arity(attr, args, 0, 0)
            recvsort: int = gen_expr(m, f, env, fn0.kids[0])
            revs: int = 0
            keysort: Node = Node()
            hask: int = 0
            igs: int = 0
            while igs < len(n.groups):
                labs: str = n.groups[igs].label
                if labs[0:8] == "keyword " and labs != "args:":
                    kns: str = labs[8:len(labs) - 1]
                    if kns == "key":
                        kws: list[Node] = n.groups[igs].kids
                        if len(kws) != 1:
                            unsup("list.sort key shape")
                        keysort = kws[0]
                        hask = 1
                        igs += 1
                        continue
                    if kns != "reverse":
                        unsup("list.sort keyword " + kns)
                    kvs: list[Node] = n.groups[igs].kids
                    if len(kvs) != 1:
                        unsup("list.sort reverse shape")
                    if kvs[0].head == "Constant(True)":
                        revs = 1
                    elif kvs[0].head == "Constant(False)":
                        revs = 0
                    else:
                        unsup("list.sort(reverse=) requires a literal True/False")
                igs += 1
            if hask == 1:
                # R62 T-COV B17：list.sort(key=) —— 键表 + pa_list_sort_by_inplace。
                ets: str = list_inner_ty(rty)
                if ets == "":
                    unsup("list.sort on " + rty)
                kinf: list[str] = ["unknown", "unknown", "-1", "0"]
                sk_key_info(m, env, keysort, ets, kinf)
                sopk: int = -1
                if kinf[2] != "-1":
                    sopk = int(kinf[2])
                keysv: int = sk_build_keys(m, f, env, recvsort, ets, keysort, kinf[0],
                                           kinf[1], sopk, int(kinf[3]))
                # stage0 method_containers.cpp：key= 路径的 reverse 用 ~kind 编码
                # （负数 = 按键降序，相等键仍按原下标升序），不再排完再 reverse。
                kas: int = seq_sort_kind(kinf[0])
                if revs == 1:
                    kas = -kas - 1
                kdsk: int = e_const_int(m, f, kas)
                dcsk: int = e_const_str(m, f, intern_str(m, seq_sort_desc(kinf[0])))
                e_call_rt_void(m, f, "pa_list_sort_by_inplace",
                               [recvsort, keysv, kdsk, dcsk])
                return e_const_none(m, f)
            kds: int = e_const_int(m, f, seq_sort_kind(seq_et))
            dcs: int = e_const_str(m, f, intern_str(m, seq_sort_desc(seq_et)))
            e_call_rt_void(m, f, "pa_list_sort", [recvsort, kds, dcs])
            if revs == 1:
                e_call_rt_void(m, f, "pa_list_reverse", [recvsort])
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
    unsup("method call ." + attr + " rty=" + rty)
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
# R73 P0：空 list 全局收到冲突 append 证据 → 洞不可填（stage0 停止 list[unknown]）。
MIXED_GLOB_NAMES: list[str] = []


def empty_glob_reset() -> None:
    while len(EMPTY_GLOB_NAMES) > 0:
        EMPTY_GLOB_NAMES.pop()
    for_hole_reset()
    while len(MIXED_GLOB_NAMES) > 0:
        MIXED_GLOB_NAMES.pop()


def empty_glob_del(nm: str) -> None:
    i: int = 0
    while i < len(EMPTY_GLOB_NAMES):
        if EMPTY_GLOB_NAMES[i] == nm:
            EMPTY_GLOB_NAMES.pop(i)
            return
        i += 1


def mod_assign_join(m: IrMod, nm: str, cur: str, vty: str) -> str:
    # R73 P0：模块级重复赋值的全局槽类型（stage0 hoist_globals 取收尾符号类型）。
    # 兼容的小集合外一律退化成 unknown —— 语义等同 stage0 typecheck 把变量
    # 类型提升为 unknown（`_ = str` 后 `_ = int` 等）。
    if cur == "":
        return vty
    if cur == vty or vty == "":
        return cur
    if ann_name_has(m.mod_body, nm) == 1:
        # R73 P0：显式标注全局的声明类型固定（stage0 typecheck 对标注变量
        # 赋值走 coerce，槽类型不变；`g: float = 1.5; g = 2` 仍是 float）。
        return cur
    if cur == "unknown" or vty == "unknown":
        return "unknown"
    if (cur == IR_INT and vty == IR_BOOL) or (cur == IR_BOOL and vty == IR_INT):
        return IR_INT
    if ty_is_cls(cur) == 1 and ty_is_cls(vty) == 1:
        return cur
    if cur[0:5] == "func(" and vty[0:5] == "func(":
        return cur
    if idx_in_list(nm, EMPTY_GLOB_NAMES) >= 0:
        return cur
    if cur[0:5] == "list[" and vty[0:5] == "list[":
        if cur[5:len(cur) - 1] == vty[5:len(vty) - 1]:
            return cur
    if cur[0:5] == "dict[" and vty[0:5] == "dict[":
        if dict_key_ty(cur) == dict_key_ty(vty) and dict_val_ty(cur) == dict_val_ty(vty):
            return cur
    # R73 P0：只有标量域互斥（str/bytes vs int/float/bool，如 `_ = str` 后
    # `_ = int`）才退化成 unknown；容器/类/func 冲突保持旧类型（stage0 拒绝
    # 或走各自专路径，激进 unknown 会打断既有的 append/dict 降级）。
    sc: int = 0
    if (cur == IR_INT or cur == IR_BOOL or cur == IR_FLOAT or cur == IR_STR or
            cur == "bytes"):
        sc += 1
    if (vty == IR_INT or vty == IR_BOOL or vty == IR_FLOAT or vty == IR_STR or
            vty == "bytes"):
        sc += 1
    if sc == 2:
        ni: int = 0
        if cur == IR_INT or cur == IR_BOOL or cur == IR_FLOAT:
            ni += 1
        if vty == IR_INT or vty == IR_BOOL or vty == IR_FLOAT:
            ni += 1
        if ni != 2:
            return "unknown"
    return cur


def empty_glob_add(nm: str) -> None:
    i: int = 0
    while i < len(EMPTY_GLOB_NAMES):
        if EMPTY_GLOB_NAMES[i] == nm:
            return
        i += 1
    EMPTY_GLOB_NAMES.append(nm)


def mixed_glob_has(nm: str) -> int:
    i: int = 0
    while i < len(MIXED_GLOB_NAMES):
        if MIXED_GLOB_NAMES[i] == nm:
            return 1
        i += 1
    return 0


def mixed_glob_add(nm: str) -> None:
    if mixed_glob_has(nm) == 1:
        return
    MIXED_GLOB_NAMES.append(nm)


def refine_gelem(m: IrMod, env: Env, gi: int, et: str) -> None:
    # 把一个 `list[unknown]` 全局的元素类型按使用证据细化（stage0 typecheck 的
    # 洞回填在 -O0 canonical 子集里的可见形态）。证据未知/空串时不动。
    if et == "" or et == "unknown":
        return
    if idx_in_list(m.globals_n[gi], EMPTY_GLOB_NAMES) < 0:
        return
    if mixed_glob_has(m.globals_n[gi]) == 1:
        return
    cur: str = m.globals_t[gi]
    if cur[0:5] != "list[":
        return
    inner: str = cur[5:len(cur) - 1]
    if inner == "unknown":
        m.globals_t[gi] = "list[" + et + "]"
        env.set(m.globals_n[gi], m.globals_t[gi])
        return
    # R73 P0：冲突证据（int 与 str 等不可 join）→ 洞保持 list[unknown]
    # （stage0 fill_hole 遇多类型证据停止回填）；数值 int/float 仍按加宽归一。
    if (inner == IR_INT or inner == IR_BOOL) and (et == IR_FLOAT):
        m.globals_t[gi] = "list[" + IR_FLOAT + "]"
        env.set(m.globals_n[gi], m.globals_t[gi])
        return
    if (inner == IR_FLOAT) and (et == IR_INT or et == IR_BOOL):
        return
    if inner != et:
        m.globals_t[gi] = "list[unknown]"
        env.set(m.globals_n[gi], "list[unknown]")
        mixed_glob_add(m.globals_n[gi])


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
                    if (gi >= 0 and m.globals_t[gi][0:5] == "list[" and
                            idx_in_list(m.globals_n[gi], EMPTY_GLOB_NAMES) >= 0):
                        # R73 P0：空 list 洞的 append 证据链式收集（首条证据填完后
                        # 仍要看到后续冲突证据 → 退化成 list[unknown]）。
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
                    elif (gi >= 0 and m.globals_t[gi][0:5] == "dict[" and
                          method_attr_name(fn0) == "update" and len(args) >= 1):
                        # R61 T-COV B14：空 dict 全局经 g.update({...}) 细化键/值
                        # 类型（stage0 typecheck 按 update 字面量实参填洞）。
                        au: str = dict_literal_ty(m, env, args[0])
                        if au[0:5] == "dict[":
                            refine_gdict(m, env, gi, dict_key_ty(au), dict_val_ty(au))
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
                if (gif0 >= 0 and m.globals_t[gif0] == "unknown" and
                        for_hole_has(head_args(tgf0.head)) == 1):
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
