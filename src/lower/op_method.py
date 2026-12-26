# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_op_method.py —— str/int/big 方法调用降级（从原 lower_op.py 切出）。
# 顺序契约：lower_expr.py → lower_op.py → lower_print.py → lower_op_method.py → lower_call.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译。
# ── R43-SPLIT-HEADER 结束 ──
def method_attr_name(fn0: Node) -> str:
    h: str = fn0.head
    return h[11:len(h) - 1]


def join_check_strings(m: IrMod, f: IrFn, parts: int) -> None:
    # join 在运行期直接读字符串布局。动态生成器先物化，再逐项验证。
    index: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, index, e_const_int(m, f, 0))
    count: int = e_len(m, f, parts)
    cond: int = fn_new_block(f, "join.cond")
    body: int = fn_new_block(f, "join.body")
    bad: int = fn_new_block(f, "join.bad")
    end: int = fn_new_block(f, "join.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    i: int = e_load_slot(m, f, index, IR_INT)
    e_branch(m, f, e_cmp(m, f, "lt", i, count), body, end)
    fn_switch(f, body)
    item: int = e_index_get(m, f, parts, i, "unknown")
    e_store_slot(m, f, index, e_bin(m, f, "add", i, e_const_int(m, f, 1)))
    e_branch(m, f, e_call_rt(m, f, "pa_is_str", IR_BOOL, [item]), cond, bad)
    fn_switch(f, bad)
    mod_raise_type_msg(m, f, "TypeError", "join expects strings")
    e_jump(m, f, end)
    fn_switch(f, end)


def method_ret_ty(m: IrMod, env: Env, attr: str, rty: str) -> str:
    if rty == IR_STR:
        if attr in ("isascii", "isdigit", "isalpha", "isspace"):
            return IR_BOOL
        if attr in ("isupper", "islower", "isalnum"):
            return IR_BOOL
        if attr in ("startswith", "endswith"):
            return IR_BOOL
        if attr in ("find", "rfind", "count"):
            return IR_INT
        if attr in ("upper", "lower", "casefold", "capitalize"):
            return IR_STR
        if attr in ("title", "swapcase"):
            return IR_STR
        if attr in ("strip", "lstrip", "rstrip"):
            return IR_STR
        if attr in ("expandtabs", "zfill"):
            return IR_STR
        if attr in ("replace", "removeprefix", "removesuffix"):
            return IR_STR
        if attr in ("ljust", "rjust", "center"):
            return IR_STR
        if attr == "join":
            return IR_STR
        # L4：str.split 返回 list[str]（RC 堆对象，元素 str）。
        if attr == "split":
            return "list[str]"
        # cov-eq：str.format() 的静态结果类型 = str。
        if attr == "format":
            return IR_STR
        # str 方法面余项。
        if attr in ("partition", "rpartition"):
            return "tuple[" + IR_STR + ", " + IR_STR + ", " + IR_STR + "]"
        if attr in ("rindex", "index"):
            return IR_INT
        if attr == "rsplit":
            return "list[str]"
        if attr == "splitlines":
            return "list[str]"
        if attr == "translate":
            return IR_STR
    if rty == IR_INT or rty == IR_BOOL:
        if attr in ("bit_count", "bit_length"):
            return IR_INT
        # int 方法面。
        if attr == "as_integer_ratio":
            return "tuple[" + IR_INT + ", " + IR_INT + "]"
        if attr == "to_bytes":
            # typecheck 没给 to_bytes 结果定 str（tc 类型 unknown，
            # IR 调用另标 str）→ print 走 pa_print_any。
            return "unknown"
        if attr == "is_integer":
            return IR_BOOL
        if attr == "conjugate":
            return rty
    if rty == IR_FLOAT:
        # T-COV B14：float 方法面（is_integer/hex/as_integer_ratio/conjugate）。
        if attr == "is_integer":
            return IR_BOOL
        if attr == "as_integer_ratio":
            return "tuple[" + IR_INT + ", " + IR_INT + "]"
        if attr == "hex":
            # tc 类型 unknown（lower 的 IR 调用另标 str）→ print 走
            # pa_print_any（tests/run/vect_tail_scalar.py 实测口径）。
            return "unknown"
        if attr == "conjugate":
            return IR_FLOAT
    # G14：list.pop / list.insert。
    if container_elem_ty(m.imports, rty) != "":
        if attr == "pop":
            return container_elem_ty(m.imports, rty)
        if attr == "insert":
            return IR_NONE
    # cov：list[unknown]（元素洞）的 insert 不分元素类型（返回值恒 None，
    # 元素所有权交运行期 pa_list_prep 定型）。
    if ty_is_list_ty(rty) == 1 and m.semantic.types.list_element(rty) == "unknown" and attr == "insert":
        return IR_NONE
    # 模块链：list[unknown].pop() 的结果静态类型 = unknown（元素域
    # 未知时 index.get 的 IR 类型就是 unknown；queue.py 的 deque 后台列表）。
    if ty_is_list_ty(rty) == 1 and attr == "pop":
        return "unknown"
    # list.append/clear 返回 None（绑定值包装的 Return 定型也要走这里）。
    if ty_is_list_ty(rty) == 1 and (attr in ("append", "clear")):
        return IR_NONE
    # dict.items()/keys()/values()（method_containers 物化为
    # 新 list：items = list[tuple[K, V]]，keys/values = 同序 list[K]/list[V]）。
    if ty_is_dict_ty(rty):
        if attr == "items":
            return "list[tuple[" + m.semantic.types.dict_key(rty) + ", " + m.semantic.types.dict_value(rty) + "]]"
        if attr == "keys":
            return "list[" + m.semantic.types.dict_key(rty) + "]"
        if attr == "values":
            return "list[" + m.semantic.types.dict_value(rty) + "]"
        # Counter 计数排序（
        # pyadamas 扩展，Counter 返回普通 dict，most_common 是 dict 方法）。
        if attr == "most_common":
            return "list[tuple[" + m.semantic.types.dict_key(rty) + ", " + IR_INT + "]]"
    # cov-set：set / dict / list.copy 方法返回类型（实现在 lower_set.py）。
    if ty_is_set_ty(rty):
        setet: str = m.semantic.types.set_element(rty)
        if attr == "pop":
            return setet
        if (attr == "copy" or attr == "union" or attr == "intersection" or
                attr == "difference" or attr == "symmetric_difference"):
            return rty
        if attr in ("issubset", "issuperset", "isdisjoint"):
            return IR_BOOL
        if (attr == "add" or attr == "remove" or attr == "discard" or
                attr == "clear" or attr == "update" or attr == "difference_update" or
                attr == "intersection_update" or attr == "symmetric_difference_update"):
            return IR_NONE
    if ty_is_dict_ty(rty):
        drt: str = dict_method_ret_ty(m.imports, attr, rty)
        if drt != "":
            return drt
    if ty_is_list_ty(rty) == 1 and attr == "copy":
        return rty
    # T-COV B14：list/tuple 的 index/count → int；list 的
    # remove/extend/sort/reverse → None（tuple 没有这些方法）。
    if ty_is_list_ty(rty) == 1:
        if attr in ("index", "count"):
            return IR_INT
        if attr in ("remove", "extend", "sort", "reverse"):
            return IR_NONE
    if ty_is_tuple_ty(rty) == 1:
        if attr in ("index", "count"):
            return IR_INT
    if asyncgen_inner(rty) != "":
        return aiter_meth_ty(rty, attr)
    if ty_union_domain(rty) == 1:
        return "unknown"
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
    # Lowerer::key_kind —— in/index/count/remove 的元素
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
    # Lowerer::sort_kind —— list.sort 的元素比较种类。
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


def seq_sort_desc_ty(scope_ctx: PyImportContext, t: str, depth: int) -> str:
    # Lowerer::append_sort_desc 的单类型编码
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
        inner: str = scope_ctx.semantic.types.list_element(t)
        if inner == "":
            inner = "unknown"
        sub: str = seq_sort_desc_ty(scope_ctx, inner, depth + 1)
        if sub == "":
            return ""
        return "l" + sub
    if ty_is_tuple_ty(t) == 1:
        ets: list[str] = scope_ctx.semantic.types.tuple_elements(t)
        if len(ets) == 2 and ets[1] == "...":
            sub2: str = seq_sort_desc_ty(scope_ctx, ets[0], depth + 1)
            if sub2 == "":
                return ""
            return "l" + sub2
        if not ets:
            # 裸/空 tuple：按变长形态（'l' + unknown 的 'x'）。
            return "lx"
        if len(ets) > 255:
            return ""
        s: str = "t" + chr(len(ets))
        i: int = 0
        while i < len(ets):
            d: str = seq_sort_desc_ty(scope_ctx, ets[i], depth + 1)
            if d == "":
                return ""
            s += d
            i += 1
        return s
    return "x"


def seq_sort_desc(scope_ctx: PyImportContext, et: str) -> str:
    # Lowerer::sort_desc：只有 kind 4 有描述串；产不出退 "x"。
    if seq_sort_kind(et) != 4:
        return ""
    d: str = seq_sort_desc_ty(scope_ctx, et, 0)
    if d == "":
        return "x"
    return d


def to_bytes_order(n: Node) -> str:
    # to_bytes byteorder：字符串字面量或裸名（big/little）。
    if n.kind != "LEAF":
        unsup("to_bytes() byteorder must be a literal 'big' or 'little'")
    h: str = n.head
    if h.startswith("Constant("):
        return str_const_value(n)
    if h.startswith("Name("):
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
    if is_heap(m.imports, ret):
        rc_temp_push_borrowed(m, f, v)
    return v


def gen_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    if attr == "format":
        if expr_type(m, env, fn0.kids[0]) == IR_STR:
            return gen_str_format(m, f, env, n, fn0)
    args: list[Node] = maybe_grp(n, "args:")
    # Optional[T] 接收者的方法分派按内层 T（机器字表示同 T；
    # 的表达式静态类型在窄化后是 T，IR 接收者 vreg 类型仍是 "T | None"）。
    rty: str = ty_opt_strip(expr_type(m, env, fn0.kids[0]))
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab.startswith("keyword ") and lab != "args:":
            # cov-set：dict.update(**kwargs) 是唯一接受关键字的 set/dict 方法；
            # T-COV B14：list.sort(reverse=) 接受字面量 reverse 关键字；
            # T-COV B17：list.sort(key=) 的键表机制（sk_build_keys）。
            if (attr == "sort" and ty_is_list_ty(rty) == 1 and
                    (lab in ("keyword reverse:", "keyword key:"))):
                pass
            elif ty_union_domain(rty) == 1:
                # unknown 接收者的动态方法调用：关键字由运行期
                # pa_dyn_call_kw 按原生方法形参名表绑定（见 dyn_method_call）。
                pass
            elif attr != "update" or not ty_is_dict_ty(rty):
                unsup("method keyword argument")
        ig += 1
    # covasync3：asyncio 原语实例方法（Event/Lock/Queue/Semaphore）的
    # rt 直调表。接收者/实参求值序由 gen 函数保证。
    if asyncgen_inner(rty) != "":
        return aiter_meth(m, f, env, n, fn0.kids[0], rty, attr)
    if ty_union_domain(rty) == 1:
        return dyn_method_call(m, f, env, n, fn0, attr)
    if asyncio_prim_base(rty) != "":
        return gen_asyncio_prim_method(m, f, env, n, fn0, attr)
    r_generator: int = _gen_method_generator(m, f, env, n, fn0, attr, args, rty)
    if r_generator != -2:
        return r_generator
    r_str: int = _gen_method_str(m, f, env, n, fn0, attr, args, rty)
    if r_str != -2:
        return r_str
    r_int_bool: int = _gen_method_int_bool(m, f, env, n, fn0, attr, args, rty)
    if r_int_bool != -2:
        return r_int_bool
    r_float: int = _gen_method_float(m, f, env, n, fn0, attr, args, rty)
    if r_float != -2:
        return r_float
    r_container_elem: int = _gen_method_container_elem(m, f, env, n, fn0, attr, args, rty)
    if r_container_elem != -2:
        return r_container_elem
    r_environ: int = _gen_method_environ(m, f, env, n, fn0, attr, args, rty)
    if r_environ != -2:
        return r_environ
    r_clear: int = _gen_method_clear(m, f, env, n, fn0, attr, args, rty)
    if r_clear != -2:
        return r_clear
    r_sequence: int = _gen_method_sequence(m, f, env, n, fn0, attr, args, rty)
    if r_sequence != -2:
        return r_sequence
    r_dict_view: int = _gen_method_dict_view(m, f, env, n, fn0, attr, args, rty)
    if r_dict_view != -2:
        return r_dict_view
    r_most_common: int = _gen_method_most_common(m, f, env, n, fn0, attr, args, rty)
    if r_most_common != -2:
        return r_most_common
    r_set: int = _gen_method_set(m, f, env, n, fn0, attr, args, rty)
    if r_set != -2:
        return r_set
    r_dict: int = _gen_method_dict(m, f, env, n, fn0, attr, args, rty)
    if r_dict != -2:
        return r_dict
    r_list_copy: int = _gen_method_list_copy(m, f, env, n, fn0, attr, args, rty)
    if r_list_copy != -2:
        return r_list_copy
    unsup("method call ." + attr + " rty=" + rty)
    return 0


def gen_environ_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                            attr: str, args: list[Node], rty: str) -> int:
    # os.environ 快照上的写方法：pop/update 真写回进程环境；其余变异方法显式拒编。
    if attr == "pop":
        m_arity(attr, args, 1, 2)
        kty: str = expr_type(m, env, args[0])
        if kty != IR_STR:
            unsup("os.environ.pop() key must be str")
        kv: int = eval_before_args(m, f, env, args[0], args, 1)
        has: int = e_const_int(m, f, 0)
        dv: int = e_const_int(m, f, 0)
        if len(args) == 2:
            dty: str = expr_type(m, env, args[1])
            if dty != IR_STR:
                unsup("os.environ.pop() default must be str")
            has = e_const_int(m, f, 1)
            dv = gen_expr(m, f, env, args[1])
            dv = coerce_receiver(m, f, dv, dty, IR_STR)
            dict_retain_own(m, f, dv, IR_STR, own_kind_ty(m.imports, IR_STR))
        v4: int = e_call_rt(m, f, "pa_os_environ_pop", IR_STR, [kv, has, dv])
        rc_temp_push_borrowed(m, f, v4)
        return v4
    if attr == "update":
        if len(args) > 1:
            unsup("os.environ.update() argument count")
        if len(args) == 1:
            aty: str = expr_type(m, env, args[0])
            an0: Node = args[0]
            empty_dict: int = 0
            if an0.head == "Dict" and len(an0.kids) == 0 and len(an0.groups) == 0:
                empty_dict = 1
            if ty_is_dict_ty(aty) == 0 or m.semantic.types.dict_key(aty) != IR_STR or m.semantic.types.dict_value(aty) != IR_STR:
                if empty_dict == 0:
                    unsup("os.environ.update() requires dict[str, str]")
            elif empty_dict == 0:
                ov: int = gen_expr(m, f, env, args[0])
                e_call_rt_void(m, f, "pa_os_environ_update_dict", [ov])
        ig: int = 0
        while ig < len(n.groups):
            lab: str = n.groups[ig].label
            if lab.startswith("keyword ") and lab != "args:":
                kn: str = lab[8:len(lab) - 1]
                if kn == "" or kn[0] == "*":
                    unsup("os.environ.update() does not support ** unpacking")
                kval: Node = n.groups[ig].kids[0]
                kty2: str = expr_type(m, env, kval)
                if kty2 != IR_STR:
                    unsup("os.environ.update() value for '" + kn + "' must be str")
                vv: int = gen_expr(m, f, env, kval)
                kc: int = e_const_str(m, f, intern_str(m, kn))
                e_call_rt_void(m, f, "pa_os_environ_set", [kc, vv])
            ig += 1
        return e_const_none(m, f)
    unsup("os.environ." + attr + "() is not supported; use subscript assignment or update()")
    return e_const_none(m, f)


def call_has_keywords(n: Node) -> int:
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl.startswith("keyword ") and gl != "args:":
            return 1
        ig += 1
    return 0


def refine_gelem(m: IrMod, env: Env, gi: int, et: str) -> None:
    # 把一个 `list[unknown]` 全局的元素类型按使用证据细化（typecheck 的
    # 洞回填在 -O0 canonical 子集里的可见形态）。证据未知/空串时不动。
    # gi < 0 表示未绑定/未登记全局名，不能下标 globals_* 或环绕改其它全局类型。
    if gi < 0:
        return
    if et in ("", "unknown"):
        return
    if m.globals_n[gi] not in m.empty_literals:
        return
    if m.globals_n[gi] in m.conflicting_lists:
        return
    cur: str = m.globals_t[gi]
    if not cur.startswith("list["):
        return
    inner: str = cur[5:len(cur) - 1]
    if inner == "unknown":
        m.globals_t[gi] = "list[" + et + "]"
        env.set(m.globals_n[gi], m.globals_t[gi])
        return
    # P0：冲突证据（int 与 str 等不可 join）→ 洞保持 list[unknown]
    # （fill_hole 遇多类型证据停止回填）；数值 int/float 仍按加宽归一。
    if (inner == IR_INT or inner == IR_BOOL) and (et == IR_FLOAT):
        m.globals_t[gi] = "list[" + IR_FLOAT + "]"
        env.set(m.globals_n[gi], m.globals_t[gi])
        return
    if (inner == IR_FLOAT) and (et == IR_INT or et == IR_BOOL):
        return
    if inner != et:
        m.globals_t[gi] = "list[unknown]"
        env.set(m.globals_n[gi], "list[unknown]")
        m.conflicting_lists.add(m.globals_n[gi])


def refine_gdict(m: IrMod, env: Env, gi: int, kt: str, vt: str) -> None:
    # 空 dict 全局的键/值类型洞回填（typecheck 按 d[k]=v 写回证据）。
    # 无证据时保持 dict[unknown, unknown]（canonical dict_unknown_param 同口径）。
    if gi < 0:
        return
    if m.globals_n[gi] not in m.empty_literals:
        return
    cur: str = m.globals_t[gi]
    if not cur.startswith("dict["):
        return
    ck: str = m.semantic.types.dict_key(cur)
    cv: str = m.semantic.types.dict_value(cur)
    nk: str = ck
    nv: str = cv
    if ck == "unknown" and kt != "" and kt != "unknown":
        nk = kt
    if cv == "unknown" and vt != "" and vt != "unknown":
        nv = vt
    if nk != ck or nv != cv:
        m.globals_t[gi] = "dict[" + nk + ", " + nv + "]"
        env.set(m.globals_n[gi], m.globals_t[gi])
def _gen_method_generator(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str, args: list[Node], rty: str) -> int:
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
            # 未启动的生成器只接受 send(None)；unknown 域里 None 与整数 0
            # 同为 0，所以按实参静态类型传 non_none 指示（
            # pa_gen_send 第三实参）。
            saty: str = expr_type(m, env, args[0])
            snn: int = 1
            if (saty == "unknown" or saty == "None" or ty_opt_inner(saty) != ""
                    or ty_union_domain(saty) == 1):
                snn = 0
            rv2 = e_call_rt(m, f, "pa_gen_send", "unknown",
                            [recv2, sv2, e_const_int(m, f, snn)])
        elif attr == "throw":
            # lower_method_generator 的 throw() ——
            # throw(ExcClass) 等价于 throw(ExcClass())（ExcValueNew 0 参），
            # 其余实参按 unknown 域 coerce；call.rt pa_gen_throw(recv, exc)。
            m_arity(attr, args, 1, 1)
            cn2: str = ""
            a0: Node = args[0]
            if is_name_expr(a0):
                nm2: str = head_args(a0.head)
                if is_exc_name(nm2):
                    cn2 = nm2
                else:
                    cix2: int = cls_find(m.imports, nm2)
                    if cix2 >= 0 and m.imports.registry.items[cix2].is_exc == 1:
                        cn2 = m.imports.registry.items[cix2].name
            ev2: int = -1
            if cn2 != "":
                ev2 = gen_exc_value(m, f, env, a0, cn2)
            else:
                ev2 = gen_expr(m, f, env, a0)
                ev2 = coerce(m, f, ev2, expr_type(m, env, a0), "unknown")
            rv2 = e_call_rt(m, f, "pa_gen_throw", "unknown", [recv2, ev2])
        elif attr == "close":
            # lower_method_generator 的 close() ——
            # call_void(GenClose, {recv}) + const.none 返回。
            m_arity(attr, args, 0, 0)
            if m.policy.generator_protocol:
                closed: int = e_call_rt(m, f, "pa_gen_close_value", "unknown", [recv2])
                rc_temp_push_unknown(m, f, closed)
                return closed
            e_call_rt_void(m, f, "pa_gen_close", [recv2])
            return e_const_none(m, f)
        else:
            unsup("method ." + attr + " on generator")
            return -1
        if et2 != "unknown":
            rv2 = e_mov(m, f, rv2, et2)
        if is_heap(m.imports, et2) == 1:
            rc_temp_push_borrowed(m, f, rv2)
        elif et2 == "unknown":
            rc_temp_push_unknown(m, f, rv2)
        return rv2
    return -2

def _gen_method_str(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str, args: list[Node], rty: str) -> int:
    if rty == IR_STR:
        ret: str = method_ret_ty(m, env, attr, rty)
        # 无参方法：在 emit_op 内先造 op 常量、再补 3 个 0 实参。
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
        elif attr in ("lower", "casefold"):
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
        if attr in ("strip", "lstrip", "rstrip"):
            m_arity(attr, args, 0, 1)
            base: int = 2
            if attr == "lstrip":
                base = 3
            elif attr == "rstrip":
                base = 4
            recv1: int = gen_expr(m, f, env, fn0.kids[0])
            if not args:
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
        if attr in ("removeprefix", "removesuffix"):
            m_arity(attr, args, 1, 1)
            op2: int = 29
            if attr == "removesuffix":
                op2 = 30
            recv4: int = gen_expr(m, f, env, fn0.kids[0])
            aff: int = m_arg_str(m, f, env, args, 0, attr)
            return emit_str_method(m, f, recv4, op2, ret, aff, -1, -1)
        if attr in ("find", "rfind", "rindex", "index"):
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
                # pos < 0 → raise ValueError("substring not found")。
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
        if attr in ("startswith", "endswith"):
            m_arity(attr, args, 1, 1)
            op4: int = 14
            if attr == "endswith":
                op4 = 15
            # 定长 tuple 实参按逐项 str 方法 + 布尔或展开（空 tuple → False）。
            if ty_is_tuple_ty(ty_opt_strip(expr_type(m, env, args[0]))) == 1:
                return str_affix_tuple(m, f, env, fn0, args, ret, op4, attr)
            recv7: int = gen_expr(m, f, env, fn0.kids[0])
            pfx: int = m_arg_str(m, f, env, args, 0, attr)
            return emit_str_method(m, f, recv7, op4, ret, pfx, -1, -1)
        if attr in ("ljust", "rjust", "center"):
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
            # G13：sep.join(list[str]) → pa_str_method(sep, op=10, list)。
            m_arity(attr, args, 1, 1)
            aty_j: str = expr_type(m, env, args[0])
            gy: str = generator_elem_ty(aty_j)
            if gy == IR_STR or gy == "unknown":
                sep: int = gen_expr(m, f, env, fn0.kids[0])
                parts: int = gen_to_list_v(m, f, env, args[0])
                if gy == "unknown":
                    join_check_strings(m, f, parts)
                return emit_str_method(m, f, sep, 10, ret, parts, -1, -1)
            if aty_j != "list[str]":
                if is_empty_list_lit(args[0]):
                    # tc 给空 list 字面量 list[unknown]
                    # （0 元素 join 合法）；IR 侧 list.new{} 标 list[unknown]。
                    recvj0: int = gen_expr(m, f, env, fn0.kids[0])
                    listj0: int = gen_empty_list_want(m, f, "list[unknown]")
                    return emit_str_method(m, f, recvj0, 10, ret, listj0, -1, -1)
                unsup("join argument type " + aty_j)
            recvj: int = gen_expr(m, f, env, fn0.kids[0])
            listj: int = gen_expr(m, f, env, args[0])
            return emit_str_method(m, f, recvj, 10, ret, listj, -1, -1)
        if attr == "split":
            # L4：str.split —— 返回 list[str]（RC 堆对象）。
            # -O0 IR 口径（常量创建顺序 = 参数求值顺序，op 常量在 emit_op
            # 内、晚于 a0/a1）：
            #   split()          → SplitWs=8,   a0/a1/a2 = 0
            #   split(sep[, n])  → SplitSep=9,  a0=sep, a1=maxsplit（默认 -1）
            #   split(None[, n]) → SplitWsMax=40, a0=maxsplit（默认 -1）
            m_arity(attr, args, 0, 2)
            recvs: int = gen_expr(m, f, env, fn0.kids[0])
            if not args:
                return emit_str_method(m, f, recvs, 8, ret, -1, -1, -1)
            t_sp: str = expr_type(m, env, args[0])
            if t_sp == IR_NONE:
                mxs: int = m_arg_int(m, f, env, args, 1, -1, attr)
                return emit_str_method(m, f, recvs, 40, ret, mxs, -1, -1)
            seps: int = m_arg_str(m, f, env, args, 0, attr)
            mxs2: int = m_arg_int(m, f, env, args, 1, -1, attr)
            return emit_str_method(m, f, recvs, 9, ret, seps, mxs2, -1)
        if attr == "rsplit":
            # rsplit 分支（op 与 split 同形，语义从右往左）：
            #   rsplit()          → SplitWs=8
            #   rsplit(sep[, n])  → RSplit=39, a0=sep, a1=maxsplit（默认 -1）
            #   rsplit(None[, n]) → RSplitWsMax=41, a0=maxsplit（默认 -1）
            m_arity(attr, args, 0, 2)
            recvr: int = gen_expr(m, f, env, fn0.kids[0])
            if not args:
                return emit_str_method(m, f, recvr, 8, ret, -1, -1, -1)
            t_rs: str = expr_type(m, env, args[0])
            if t_rs == IR_NONE:
                mxr: int = m_arg_int(m, f, env, args, 1, -1, attr)
                return emit_str_method(m, f, recvr, 41, ret, mxr, -1, -1)
            sepr: int = m_arg_str(m, f, env, args, 0, attr)
            mxr2: int = m_arg_int(m, f, env, args, 1, -1, attr)
            return emit_str_method(m, f, recvr, 39, ret, sepr, mxr2, -1)
        if attr == "splitlines":
            # T-COV B14：str.splitlines()（op 31，无实参）→ list[str]。
            m_arity(attr, args, 0, 0)
            recvl: int = gen_expr(m, f, env, fn0.kids[0])
            return emit_str_method(m, f, recvl, 31, ret, -1, -1, -1)
        if attr in ("partition", "rpartition"):
            # ——
            # %t = call.rt pa_str_partition(recv, sep, const_int(from_right))；
            # 返回值 (before, sep, after) 三元组（不 push_temp）。
            m_arity(attr, args, 1, 1)
            recvp: int = gen_expr(m, f, env, fn0.kids[0])
            sepp: int = m_arg_str(m, f, env, args, 0, attr)
            reflag: int = 0
            if attr == "rpartition":
                reflag = 1
            flg: int = e_const_int(m, f, reflag)
            return e_call_rt(m, f, "pa_str_partition", ret, [recvp, sepp, flg])
        if attr == "translate":
            # T-COV B14：str.translate(dict[int, str|None|int])（op 38，a0=表）。
            m_arity(attr, args, 1, 1)
            recvt: int = gen_expr(m, f, env, fn0.kids[0])
            tbl: int = gen_expr(m, f, env, args[0])
            return emit_str_method(m, f, recvt, 38, ret, tbl, -1, -1)
    return -2

def _gen_method_int_bool(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str, args: list[Node], rty: str) -> int:
    if rty == IR_INT or rty == IR_BOOL:
        if attr in ("bit_count", "bit_length"):
            m_arity(attr, args, 0, 0)
            recv10: int = gen_expr(m, f, env, fn0.kids[0])
            nm: str = "pa_int_bit_count"
            if attr == "bit_length":
                nm = "pa_int_bit_length"
            return e_call_rt(m, f, nm, IR_INT, [recv10])
        # int 方法面。
        if attr == "as_integer_ratio":
            m_arity(attr, args, 0, 0)
            recv11: int = gen_expr(m, f, env, fn0.kids[0])
            ratio11: int = e_call_rt(m, f, "pa_int_as_integer_ratio", "tuple[int, int]", [recv11])
            if m.policy.owned_temporaries:
                rc_temp_push(m, f, ratio11)
            return ratio11
        if attr == "conjugate":
            m_arity(attr, args, 0, 0)
            return gen_expr(m, f, env, fn0.kids[0])
        if attr == "is_integer":
            # 整数/布尔的 is_integer() 恒 True（实参照常求值后丢弃）。
            recv12: int = gen_expr(m, f, env, fn0.kids[0])
            ia: int = 0
            while ia < len(args):
                gen_expr(m, f, env, args[ia])
                ia += 1
            return e_const_bool(m, f, 1)
        if attr == "to_bytes":
            # (v, n, little) → pa_int_to_bytes；byteorder 必须是字面量
            # 'big'/'little'（Name 形态同）。
            if len(args) < 1 or len(args) > 2:
                unsup("to_bytes() argument count")
            recv13: int = gen_expr(m, f, env, fn0.kids[0])
            nty: str = expr_type(m, env, args[0])
            nv: int = gen_expr(m, f, env, args[0])
            nv = coerce(m, f, nv, nty, IR_INT)
            # 恒先发一个 const.int 0（little 缺省），2 实参时再覆盖。
            lv: int = e_const_int(m, f, 0)
            if len(args) == 2:
                od: str = to_bytes_order(args[1])
                if od not in ("big", "little"):
                    unsup("to_bytes() byteorder must be a literal 'big' or 'little'")
                lvs: int = 0
                if od == "little":
                    lvs = 1
                lv = e_const_int(m, f, lvs)
            return e_call_rt(m, f, "pa_int_to_bytes", IR_STR, [recv13, nv, lv])
    return -2

def _gen_method_float(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str, args: list[Node], rty: str) -> int:
    if rty == IR_FLOAT:
        # float 方法面。
        if attr == "is_integer":
            m_arity(attr, args, 0, 0)
            recv14: int = gen_expr(m, f, env, fn0.kids[0])
            return e_call_rt(m, f, "pa_float_is_integer", IR_BOOL, [recv14])
        if attr == "as_integer_ratio":
            m_arity(attr, args, 0, 0)
            recv15: int = gen_expr(m, f, env, fn0.kids[0])
            ratio15: int = e_call_rt(m, f, "pa_float_as_integer_ratio", "tuple[int, int]", [recv15])
            if m.policy.owned_temporaries:
                rc_temp_push(m, f, ratio15)
            return ratio15
        if attr == "hex":
            m_arity(attr, args, 0, 0)
            recv16: int = gen_expr(m, f, env, fn0.kids[0])
            # 只 call_runtime（不 push_temp；tc 类型 unknown）。
            return e_call_rt(m, f, "pa_float_hex", IR_STR, [recv16])
        if attr == "conjugate":
            m_arity(attr, args, 0, 0)
            return gen_expr(m, f, env, fn0.kids[0])
    return -2

def _gen_method_container_elem(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str, args: list[Node], rty: str) -> int:
    ety14: str = container_elem_ty(m.imports, rty)
    # list[unknown].pop 先保留结果并登记临时引用，之后才能删除容器中的原引用。
    if ety14 == "" and ty_is_list_ty(rty) == 1:
        ety14 = "unknown"
    if ety14 != "":
        if attr == "pop":
            m_arity(attr, args, 0, 1)
            recv11: int = eval_before_args(m, f, env, fn0.kids[0], args, 0)
            idx11: int = -1
            if not args:
                lv11: int = e_len(m, f, recv11)
                one11: int = e_const_int(m, f, 1)
                idx11 = e_bin(m, f, "sub", lv11, one11)
            else:
                it11: str = expr_type(m, env, args[0])
                idx11 = gen_expr(m, f, env, args[0])
                idx11 = coerce(m, f, idx11, it11, IR_INT)
            ev11: int = e_index_get(m, f, recv11, idx11, ety14)
            if is_heap(m.imports, ety14) == 1:
                rc_inc(m, f, ev11)
                e_call_rt_void(m, f, "pa_rc_temp", [ev11])
                f.rc_pushes += 1
            elif ety14 == "unknown" and not m.policy.owned_temporaries:
                # canonical 的 index.get 借用元素，须在删除前持有它。
                rc_inc_unknown(m, f, ev11)
                rc_temp_push_unknown(m, f, ev11)
            e_call_rt_void(m, f, "pa_list_del_index", [recv11, idx11])
            return ev11
        if attr == "insert":
            m_arity(attr, args, 2, 2)
            recv12: int = eval_before_args(m, f, env, fn0.kids[0], args, 0)
            it12: str = expr_type(m, env, args[0])
            idx12: int = gen_expr(m, f, env, args[0])
            idx12 = coerce(m, f, idx12, it12, IR_INT)
            vt12: str = expr_type(m, env, args[1])
            exp12: str = m.expect
            m.expect = ety14
            vv12: int = gen_expr(m, f, env, args[1])
            m.expect = exp12
            check_list_actual(m, f, env, args[1], vt12, ety14)
            vv12 = coerce(m, f, vv12, vt12, ety14)
            # move_fresh → store_list_elem（pa_list_prep/retain）→
            # ListInsert(..., heap_arg(et))。
            owned12: int = take_owned_fresh(m, f, vv12, ety14, vt12)
            store_list_elem_pa(m, f, recv12, rty, vv12, vt12, owned12)
            kd12: int = e_const_int(m, f, heap_arg_of(m.imports, ety14))
            e_call_rt_void(m, f, "pa_list_insert", [recv12, idx12, vv12, kd12])
            return e_const_none(m, f)
    return -2

def _gen_method_environ(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str, args: list[Node], rty: str) -> int:
    if (attr in ("pop", "update", "clear", "popitem", "setdefault") and
            mod_is_environ_ref(m.imports, fn0.kids[0])):
        return gen_environ_method_call(m, f, env, n, fn0, attr, args, rty)
    return -2

def _gen_method_clear(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str, args: list[Node], rty: str) -> int:
    if attr == "clear":
        bt0: str = expr_type(m, env, fn0.kids[0])
        if ty_is_list_ty(bt0) == 1:
            m_arity(attr, args, 0, 0)
            recv13: int = gen_expr(m, f, env, fn0.kids[0])
            z13: int = e_const_int(m, f, 0)
            e_call_rt_void(m, f, "pa_list_set_len", [recv13, z13])
            return e_const_none(m, f)
        if ty_is_dict_ty(bt0):
            m_arity(attr, args, 0, 0)
            recv14: int = gen_expr(m, f, env, fn0.kids[0])
            e_call_rt_void(m, f, "pa_dict_clear", [recv14])
            return e_const_none(m, f)
    return -2

def _gen_method_sequence(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str, args: list[Node], rty: str) -> int:
    seq_et: str = container_elem_ty(m.imports, rty)
    seq_is_list: bool = False
    if ty_is_list_ty(rty) == 1:
        seq_is_list = True
        if seq_et == "" and m.semantic.types.list_element(rty) == "unknown":
            seq_et = "unknown"
        # cov：list[big] 的 index/count/remove/sort（key_kind 4 = big 按值比较）。
        if seq_et == "" and m.semantic.types.list_element(rty) == "big":
            seq_et = "big"
    if seq_et == "" and ty_is_tuple_ty(rty) == 1:
        tes_l: list[str] = m.semantic.types.tuple_elements(rty)
        if len(tes_l) > 0 and tes_l[0] != "...":
            seq_et = tes_l[0]
    if seq_et != "":
        if attr == "index":
            m_arity(attr, args, 1, 3)
            recvq: int = gen_expr(m, f, env, fn0.kids[0])
            vty_q: str = expr_type(m, env, args[0])
            vq: int = gen_expr(m, f, env, args[0])
            vq = coerce_receiver(m, f, vq, vty_q, seq_et)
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
            vc = coerce_receiver(m, f, vc, vty_c, seq_et)
            ekc: int = e_const_int(m, f, seq_cmp_kind(seq_et))
            return e_call_rt(m, f, "pa_list_count", IR_INT, [recvc, vc, ekc])
        if attr == "remove" and seq_is_list:
            m_arity(attr, args, 1, 1)
            recvrm: int = eval_before_args(m, f, env, fn0.kids[0], args, 0)
            vty_rm: str = expr_type(m, env, args[0])
            vrm: int = gen_expr(m, f, env, args[0])
            vrm = coerce_receiver(m, f, vrm, vty_rm, seq_et)
            ekrm: int = e_const_int(m, f, seq_cmp_kind(seq_et))
            zrm: int = e_const_int(m, f, 0)
            mxrm: int = e_const_int(m, f, 9223372036854775807)
            idxrm: int = e_call_rt(m, f, "pa_list_index", IR_INT,
                                   [recvrm, vrm, ekrm, zrm, mxrm])
            e_call_rt_void(m, f, "pa_list_del_index", [recvrm, idxrm])
            return e_const_none(m, f)
        if attr == "extend" and seq_is_list:
            m_arity(attr, args, 1, 1)
            recve: int = eval_before_args(m, f, env, fn0.kids[0], args, 0)
            oty_e: str = expr_type(m, env, args[0])
            other_e: int = gen_expr(m, f, env, args[0])
            if ty_is_list_ty(oty_e) == 1 or ty_is_tuple_ty(oty_e) == 1:
                check_list_bulk_write(m, f, env, fn0.kids[0], rty, oty_e, other_e)
                src_elem: str = sk_seq_elem_ty(m.imports, oty_e)
                if seq_et == "unknown" and src_elem in (IR_FLOAT, IR_BOOL, IR_NONE):
                    append_boxed_scalars(m, f, recve, other_e, src_elem)
                else:
                    e_call_rt_void(m, f, "pa_list_extend", [recve, other_e])
                return e_const_none(m, f)
            # list.extend：任意 iterable 都接受；
            # str/bytes/dict/set/range/生成器先按 value_as_list 物化成 list，
            # 用户类可迭代对象走 user_iter_to_list_v（0.952）。
            if oty_e == IR_STR:
                lse: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [other_e])
                rc_temp_push_borrowed(m, f, lse)
                e_call_rt_void(m, f, "pa_list_extend", [recve, lse])
                return e_const_none(m, f)
            if oty_e == "bytes":
                lsb: int = e_call_rt(m, f, "pa_bytes_to_list", "list[int]", [other_e])
                rc_temp_push_borrowed(m, f, lsb)
                e_call_rt_void(m, f, "pa_list_extend", [recve, lsb])
                return e_const_none(m, f)
            if ty_is_dict_ty(oty_e):
                lsd: int = e_call_rt(m, f, "pa_dict_keys", "list[" + m.semantic.types.dict_key(oty_e) + "]", [other_e])
                rc_temp_push_borrowed(m, f, lsd)
                e_call_rt_void(m, f, "pa_list_extend", [recve, lsd])
                return e_const_none(m, f)
            if ty_is_set_ty(oty_e):
                lss: int = e_call_rt(m, f, "pa_dict_keys", "list[" + m.semantic.types.set_element(oty_e) + "]", [other_e])
                rc_temp_push_borrowed(m, f, lss)
                e_call_rt_void(m, f, "pa_list_extend", [recve, lss])
                return e_const_none(m, f)
            if ty_is_range_ty(oty_e):
                lsr: int = e_call_rt(m, f, "pa_range_to_list", "list[int]", [other_e])
                rc_temp_push_borrowed(m, f, lsr)
                e_call_rt_void(m, f, "pa_list_extend", [recve, lsr])
                return e_const_none(m, f)
            if generator_elem_ty(oty_e) != "":
                lsg: int = gen_to_list_v(m, f, env, args[0])
                e_call_rt_void(m, f, "pa_list_extend", [recve, lsg])
                return e_const_none(m, f)
            if user_iter_list_ty(m.imports, oty_e) != "":
                lsu: int = user_iter_to_list(m, f, env, args[0], oty_e)
                e_call_rt_void(m, f, "pa_list_extend", [recve, lsu])
                return e_const_none(m, f)
            if oty_e == "unknown":
                # unknown 实参走 value_as_list 的
                # AnyIterList 分支，运行期按种类物化成 list[unknown] 再 extend。
                lsu0: int = e_call_rt(m, f, "pa_any_iter_list", "list[unknown]",
                                      [other_e])
                rc_temp_push_borrowed(m, f, lsu0)
                e_call_rt_void(m, f, "pa_list_extend", [recve, lsu0])
                return e_const_none(m, f)
            unsup("list.extend() argument type " + oty_e)
        if attr == "reverse" and seq_is_list:
            m_arity(attr, args, 0, 0)
            recvv: int = gen_expr(m, f, env, fn0.kids[0])
            e_call_rt_void(m, f, "pa_list_reverse", [recvv])
            return e_const_none(m, f)
        if attr == "sort" and seq_is_list:
            # pa_list_sort(recv, kind, desc)；reverse= 只接受字面量
            # True/False（排完再 pa_list_reverse）；key= 走键表 + by_inplace。
            m_arity(attr, args, 0, 0)
            recvsort: int = gen_expr(m, f, env, fn0.kids[0])
            revs: bool = False
            keysort: Node = Node()
            hask: bool = False
            igs: int = 0
            while igs < len(n.groups):
                labs: str = n.groups[igs].label
                if labs.startswith("keyword ") and labs != "args:":
                    kns: str = labs[8:len(labs) - 1]
                    if kns == "key":
                        kws: list[Node] = n.groups[igs].kids
                        if len(kws) != 1:
                            unsup("list.sort key shape")
                        keysort = kws[0]
                        hask = True
                        igs += 1
                        continue
                    if kns != "reverse":
                        unsup("list.sort keyword " + kns)
                    kvs: list[Node] = n.groups[igs].kids
                    if len(kvs) != 1:
                        unsup("list.sort reverse shape")
                    if kvs[0].head == "Constant(True)":
                        revs = True
                    elif kvs[0].head == "Constant(False)":
                        revs = False
                    else:
                        unsup("list.sort(reverse=) requires a literal True/False")
                igs += 1
            if hask:
                # T-COV B17：list.sort(key=) —— 键表 + pa_list_sort_by_inplace。
                ets: str = m.semantic.types.list_element(rty)
                if ets == "":
                    unsup("list.sort on " + rty)
                kinf: list[str] = ["unknown", "unknown", "-1", "0"]
                sk_key_info(m, env, keysort, ets, kinf)
                sopk: int = -1
                if kinf[2] != "-1":
                    sopk = int(kinf[2])
                keysv: int = sk_build_keys(m, f, env, recvsort, ets, keysort, kinf[0],
                                           kinf[1], sopk, int(kinf[3]))
                # key= 路径的 reverse 用 ~kind 编码
                # （负数 = 按键降序，相等键仍按原下标升序），不再排完再 reverse。
                kas: int = seq_sort_kind(kinf[0])
                if revs:
                    kas = -kas - 1
                kdsk: int = e_const_int(m, f, kas)
                dcsk: int = e_const_str(m, f, intern_str(m, seq_sort_desc(m.imports, kinf[0])))
                e_call_rt_void(m, f, "pa_list_sort_by_inplace",
                               [recvsort, keysv, kdsk, dcsk])
                return e_const_none(m, f)
            kds: int = e_const_int(m, f, seq_sort_kind(seq_et))
            dcs: int = e_const_str(m, f, intern_str(m, seq_sort_desc(m.imports, seq_et)))
            e_call_rt_void(m, f, "pa_list_sort", [recvsort, kds, dcs])
            if revs:
                e_call_rt_void(m, f, "pa_list_reverse", [recvsort])
            return e_const_none(m, f)
    return -2

def _gen_method_dict_view(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str, args: list[Node], rty: str) -> int:
    if ty_is_dict_ty(rty) and (attr in ("items", "keys", "values")):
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
    return -2

def _gen_method_most_common(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str, args: list[Node], rty: str) -> int:
    if ty_is_dict_ty(rty) and attr == "most_common":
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
    return -2

def _gen_method_set(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str, args: list[Node], rty: str) -> int:
    if ty_is_set_ty(rty):
        return gen_set_method_call(m, f, env, n, fn0, attr, args, rty)
    return -2

def _gen_method_dict(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str, args: list[Node], rty: str) -> int:
    if ty_is_dict_ty(rty):
        return gen_dict_method_call(m, f, env, n, fn0, attr, args, rty)
    return -2

def _gen_method_list_copy(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str, args: list[Node], rty: str) -> int:
    if ty_is_list_ty(rty) == 1 and attr == "copy":
        m_arity(attr, args, 0, 0)
        recvcp: int = gen_expr(m, f, env, fn0.kids[0])
        vcp: int = e_call_rt(m, f, "pa_list_copy", rty, [recvcp])
        rc_temp_push_borrowed(m, f, vcp)
        return vcp
    return -2

