# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_call_b.py ——新增段：lower_call 头部（repr(tuple)/str(tuple) 助手 + 构造降级）。
# 顺序契约：lower_op_method.py → lower_call_b.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


# Default values are evaluated in the defining frame. A closure owns a
# typed one-element cell for each default after its lexical captures;
# this keeps the existing RC/GC capture format even for unboxed scalars.
def nested_default_cells(m: IrMod, f: IrFn, env: Env, fi: int, offset: int) -> list[int]:
    cells: list[int] = []
    if not m.policy.call_binding:
        return cells
    meta: list[int] = fn_meta(m, fi)
    want: list[str] = meth_abi_order(m.fn_info[fi - 1].params, meta)
    for i in range(meta[0] + meta[1]):
        if meta[4 + i] == 0:
            continue
        dn: Node = call_default_node(m, fi, i)
        ty: str = want[i]
        saved: str = m.expect
        m.expect = ty
        value: int = gen_expr(m, f, env, dn)
        m.expect = saved
        value = bind_coerce_ty(m, f, value, fn_vty(f, value), ty)
        dict_retain_own(m, f, value, ty, own_kind_ty(m.imports, ty))
        cell: int = e_list_new(m, f, [value], "list[" + ty + "]")
        rc_temp_push_borrowed(m, f, cell)
        cells.append(cell)
    if cells:
        m.default_offsets[fi] = offset
    return cells


def closure_default(m: IrMod, f: IrFn, fi: int, i: int, callee: int, ty: str) -> int:
    offset: int = m.default_offsets.get(fi, -1)
    if offset < 0:
        return -1
    if callee < 0:
        unsup("missing closure for nested default")
    meta: list[int] = fn_meta(m, fi)
    for j in range(i):
        offset += meta[4 + j]
    code: int = builder_def(m, f, IR_INT, rec_reference("func.code", m.fn_expected[fi - 1] + m.fn_async[fi - 1]))
    actual: int = e_field_get(m, f, callee, 0, IR_INT)
    argument_guard(m, f, e_cmp(m, f, "eq", code, actual), "function default binding changed")
    cell: int = e_field_get(m, f, callee, 16 + 8 * offset, "list[" + ty + "]")
    return e_index_get(m, f, cell, e_const_int(m, f, 0), ty)


# Recover candidates by ABI, then dispatch omitted defaults by actual code
# identity. Never address a closure cell using a different definition.
def compatible_values(m: IrMod, ty: str) -> list[int]:
    picks: list[int] = []
    if not m.policy.call_binding or ty.find("=?") < 0:
        return picks
    for j in range(len(m.fn_info)):
        if m.fn_info[j].wrapper:
            continue
        if m.fn_info[j].parent != 0 and j + 1 not in m.default_offsets:
            continue
        if fn_fty(m, j + 1) == ty:
            picks.append(j + 1)
    return picks


def bind_dynamic_value(m: IrMod, f: IrFn, env: Env, n: Node, fn: Node, ty: str) -> int:
    if m.policy.call_binding:
        dynamic: int = bind_callback_defaults(m, f, env, n, fn, ty)
        if dynamic != -2:
            return dynamic
    picks: list[int] = compatible_values(m, ty)
    if not picks:
        return -2
    if call_has_keywords(n) == 1:
        names: list[str] = fn_pnames_of(m, picks[0])
        for other in picks:
            if not same_str_list(names, fn_pnames_of(m, other)):
                return -2
    key: str = "$indirect$" + str(len(f.vtypes))
    f.value_choices[key] = picks
    return gen_call_bind(m, f, env, n, fn, picks[0], key, 0, 1)


def suspend_defaults(m: IrMod, f: IrFn, env: Env, fi: int, name: str, idx: int, caps: list[ClosureEntry]) -> None:
    defaults: list[int] = nested_default_cells(m, f, env, fi, len(caps))
    if defaults:
        wrapper: IrFn = m.funcs[idx]
        if wrapper.env_slot < 0:
            wrapper.env_slot = fn_slot_new(wrapper, "unknown")
            wrapper.ownership.borrow(wrapper.env_slot)
        f.value_defs[name] = fi
    bind_nested_func(m, f, name, idx, fn_fty(m, fi), caps, defaults)


def remember_choices(m: IrMod, f: IrFn, name: str, fi: int, callee: int) -> None:
    if name not in f.value_choices:
        return
    picks: list[int] = f.value_choices[name]
    if fi in m.default_offsets:
        picks = compatible_values(m, fn_fty(m, fi))
    if len(picks) < 2:
        return
    for other in picks:
        if fn_fty(m, other) != fn_fty(m, fi):
            return
    f.call_choices[callee] = picks


def factory_result(m: IrMod, fi: int) -> int:
    if fi <= 0 or fi > len(m.fn_nodes):
        return -1
    body: list[Node] = grp(m.fn_nodes[fi - 1], "body:")
    if not body:
        return -1
    last: Node = body[len(body) - 1]
    if last.head != "Return" or len(last.kids) != 1 or last.kids[0].head[0:5] != "Name(":
        return -1
    name: str = head_args(last.kids[0].head)
    for st in body:
        if st.kind == "FUNCDEF" and head_args(st.head) == name:
            return inf_fn_find_node(m, st)
    return -1


def note_function_value(m: IrMod, f: IrFn, target: Node, value: Node) -> None:
    if not m.policy.call_binding or target.head[0:5] != "Name(":
        return
    name: str = head_args(target.head)
    fi: int = -1
    if value.head[0:5] == "Name(":
        source: str = head_args(value.head)
        fi = f.value_defs.get(source, fn_find(m, source))
    elif value.head == "Call":
        funcs: list[Node] = maybe_grp(value, "func:")
        if len(funcs) == 1 and funcs[0].head[0:5] == "Name(":
            source = head_args(funcs[0].head)
            fi = factory_result(m, f.value_defs.get(source, fn_find(m, source)))
    if fi > 0:
        picks: list[int] = f.value_choices.get(name, [])
        if fi not in picks:
            picks.append(fi)
        f.value_choices[name] = picks
    if fi > 0 or name in f.value_defs:
        f.value_defs[name] = fi


def default_slot_name(m: IrMod, fi: int, i: int) -> str:
    # Unit-local ordinals and source lines change when other bodies become
    # interface stubs. Only the qualified owner may appear in a link symbol.
    owner: str = m.default_owners.get(fi, "")
    if owner == "":
        return ""
    return "__pyadamas$default$" + owner + "$" + str(i)


def reserve_defaults(m: IrMod, body: list[Node]) -> None:
    if not m.policy.call_binding:
        return
    for ci in m.imports.registry.items:
        for j in range(ci.own_n):
            fn: Node = ci.method_defs[j]
            if fn.line <= 0 or len(fn.defaults) + len(fn.kw_defaults) == 0:
                continue
            full: list[int] = meth_meta(fn, 1)
            types: list[str] = meth_abi_order(ci.method_ptys[j], full)
            for k in range(full[0] + full[1]):
                if full[4 + k] == 0 or k >= len(types):
                    continue
                initial: Node = meth_default_node(fn, full, k)
                if initial.kind != "" and initial.head[0:9] != "Constant(":
                    m.default_owners[-fn.line] = ci.name + "$" + ci.methods[j]
                    gadd(m, default_slot_name(m, -fn.line, k), types[k])
    for st in body:
        if st.kind != "FUNCDEF":
            continue
        fi: int = inf_fn_find_node(m, st)
        if fi <= 0:
            continue
        meta: list[int] = fn_meta(m, fi)
        for i in range(meta[0] + meta[1]):
            if meta[4 + i] == 0:
                continue
            dn: Node = call_default_node(m, fi, i)
            if dn.kind == "" or (dn.kind == "LEAF" and dn.head[0:9] == "Constant("):
                continue
            m.default_owners[fi] = m.fn_names[fi - 1]
            gadd(m, default_slot_name(m, fi, i), meth_abi_order(m.fn_info[fi - 1].params, meta)[i])


def init_defaults(m: IrMod, f: IrFn, env: Env, fi: int, fn: Node) -> None:
    if not m.policy.call_binding or len(fn.defaults) + len(fn.kw_defaults) == 0:
        return
    meta: list[int] = meth_meta(fn, 1)
    for i in range(meta[0] + meta[1]):
        if meta[4 + i] == 0:
            continue
        gi: int = gfind(m, default_slot_name(m, fi, i))
        if gi < 0:
            continue
        dn: Node = meth_default_node(fn, meta, i)
        ty: str = m.globals_t[gi]
        saved: str = m.expect
        m.expect = ty
        value: int = gen_expr(m, f, env, dn)
        m.expect = saved
        value = bind_coerce_ty(m, f, value, fn_vty(f, value), ty)
        store_global(m, f, gi, value)


def default_argument(m: IrMod, f: IrFn, env: Env, fi: int, i: int, dn: Node,
                     name: str, ty: str, callee: int) -> list[str]:
    if fi > 0 and callee in f.call_choices:
        return [str(alias_default(m, f, env, f.call_choices[callee], i, ty, callee, [])), ty]
    return declared_default(m, f, env, fi, i, dn, name, ty, callee)


# When control flow assigns multiple compatible functions, select defaults
# from the actual callee rather than the last assignment visited by lower.
def alias_default(m: IrMod, f: IrFn, env: Env, choices: list[int], i: int,
                  ty: str, callee: int, imported: list[int]) -> int:
    slot: int = fn_slot_new(f, ty)
    done: int = fn_new_block(f, "default.join")
    for row in imported:
        sig: PyFunctionSignature = m.imports.functions[row]
        if i >= len(sig.defaults) or sig.defaults[i] in ("", "x"):
            continue
        fty: str = pymod_ftype(sig.params, sig.defaults, sig.ret)
        external: int = e_load_global(m, f, gadd(m, sig.key, fty), fty)
        matched: int = fn_new_block(f, "default.imported")
        next_row: int = fn_new_block(f, "default.next")
        e_branch(m, f, e_cmp(m, f, "eq", callee, external), matched, next_row)
        fn_switch(f, matched)
        e_store_slot(m, f, slot, pymod_default_emit(m, f, ty, sig.defaults[i]))
        e_jump(m, f, done)
        fn_switch(f, next_row)
    for fi in choices:
        here: int = fn_new_block(f, "default.hit")
        other: int = fn_new_block(f, "default.next")
        idx: int = m.fn_expected[fi - 1] + m.fn_async[fi - 1]
        if fi in m.default_offsets or m.fn_info[fi - 1].wrapper:
            actual: int = e_field_get(m, f, callee, 0, IR_INT)
            expected: int = builder_def(m, f, IR_INT, rec_reference("func.code", idx))
        else:
            actual = callee
            expected = e_func_addr(m, f, idx, fn_fty(m, fi))
        e_branch(m, f, e_cmp(m, f, "eq", actual, expected), here, other)
        fn_switch(f, here)
        dn: Node = call_default_node(m, fi, i)
        pair: list[str] = declared_default(m, f, env, fi, i, dn, "", ty, callee)
        value: int = bind_coerce_ty(m, f, int(pair[0]), pair[1], ty)
        e_store_slot(m, f, slot, value)
        e_jump(m, f, done)
        fn_switch(f, other)
    mod_raise_type_msg(m, f, "TypeError", "unresolved function default")
    fn_switch(f, done)
    result: int = e_load_slot(m, f, slot, ty)
    e_store_slot(m, f, slot, zero_value(m, f, ty))
    return result


def append_boxed_floats(m: IrMod, f: IrFn, dst: int, src: int) -> None:
    append_boxed_scalars(m, f, dst, src, IR_FLOAT)


def append_boxed_scalars(m: IrMod, f: IrFn, dst: int, src: int, elem: str) -> None:
    # Transfer each new float box or immortal singleton to the mixed list.
    index: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, index, e_const_int(m, f, 0))
    size: int = e_len(m, f, src)
    cond: int = fn_new_block(f, "expand.cond")
    body: int = fn_new_block(f, "expand.item")
    done: int = fn_new_block(f, "expand.done")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    i: int = e_load_slot(m, f, index, IR_INT)
    e_branch(m, f, e_cmp(m, f, "lt", i, size), body, done)
    fn_switch(f, body)
    raw: int = e_index_get(m, f, src, i, elem)
    if elem == IR_FLOAT:
        boxed: int = e_call_rt(m, f, "pa_any_from_f64", "unknown", [raw])
    else:
        boxed = coerce(m, f, raw, elem, "unknown")
    e_call_rt_void(m, f, "pa_list_append", [dst, boxed, e_const_int(m, f, 2)])
    e_store_slot(m, f, index, e_bin(m, f, "add", i, e_const_int(m, f, 1)))
    e_jump(m, f, cond)
    fn_switch(f, done)


def declared_default(m: IrMod, f: IrFn, env: Env, fi: int, i: int, dn: Node,
                     name: str, ty: str, callee: int) -> list[str]:
    if fi > 0 and fi in m.default_offsets:
        return [str(closure_default(m, f, fi, i, callee, ty)), ty]
    if fi != 0:
        gi: int = gfind(m, default_slot_name(m, fi, i))
        if gi >= 0:
            return [str(e_load_global(m, f, gi, ty)), ty]
    return call_emit_default(m, f, env, dn, name, ty)


def refine_empty_globals(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # 按模块级语句顺序收集 list[unknown] 全局的细化证据（typecheck 的
    # 洞回填口径：append/insert/extend 的元素类型、已知 list[T] 形参的实参、
    # 下标写/重绑定的值类型）。无证据时保持 list[unknown]（542_bisect_accept
    # 里 `b = []` 只被未知签名函数消费，就停在 list[unknown]）。
    refine_stmts(m, env, stmts)


# Materialize segments left to right. Mixed calls need tagged elements,
# not the numeric promotion performed by an ordinary list literal.
def positional_segments(m: IrMod, env: Env, call: Node) -> list[Node]:
    args: list[Node] = maybe_grp(call, "args:")
    if len(args) < 2 or not m.policy.call_binding:
        return args
    first: int = 0
    while first < len(args) and args[first].head != "Starred":
        first += 1
    if first + 1 >= len(args):
        return args
    ty: str = expr_type(m, env, args[first].kids[0])
    if ty_is_list_ty(ty) == 0 and (ty_is_tuple_ty(ty) == 0 or ty.find("...") < 0):
        return args
    et: str = sk_seq_elem_ty(m.imports, ty)
    if et in ("", "unknown"):
        return args
    seq: Node = Node()
    seq.kind = "SEQ"
    seq.head = "List"
    for j in range(first, len(args)):
        arg: Node = args[j]
        if arg.head == "Starred":
            part: str = expr_type(m, env, arg.kids[0])
            if ty_is_list_ty(part) == 0 and ty_is_tuple_ty(part) == 0:
                return args
            if sk_seq_elem_ty(m.imports, part) != et:
                seq.params = "mixed_args"
        elif expr_type(m, env, arg) != et:
            seq.params = "mixed_args"
        seq.kids.append(arg)
    star: Node = Node()
    star.kind = "BIN"
    star.head = "Starred"
    star.kids.append(seq)
    result: list[Node] = args[:first]
    result.append(star)
    return result


def star_tail(m: IrMod, f: IrFn, pending: list[int], lty: str) -> int:
    start: int = e_const_int(m, f, pending[2] - pending[1])
    stop: int = e_const_int(m, f, INT64_MIN_V)
    step: int = e_const_int(m, f, 1)
    src: str = fn_vty(f, pending[0])
    tail: int = e_call_rt(m, f, "pa_list_slice", src, [pending[0], start, stop, step])
    rc_temp_push_borrowed(m, f, tail)
    if sk_seq_elem_ty(m.imports, src) == m.semantic.types.list_element(lty):
        return tail
    out: int = e_call_rt(m, f, "pa_list_new", lty, [e_const_int(m, f, 0), e_const_int(m, f, list_kind_filled_ty(m.imports, lty))])
    rc_temp_push(m, f, out)
    meth_star_extend(m, f, out, tail, src, sk_seq_elem_ty(m.imports, src), m.semantic.types.list_element(lty), lty)
    return out


# Statically invalid shapes still evaluate the arguments before a caught
# TypeError. Do not try to execute a call with a malformed ABI vector.
def invalid_static_call(m: IrMod, f: IrFn, env: Env, n: Node, names: list[str],
                        meta: list[int], skip: int) -> bool:
    # Win64 走 legacy setjmp try（zc_depth==0），mod_raise_type_msg 会发 pa_raise，
    # 仍能被捕获；这里不能因 zc_depth 跳过，否则非法调用会落进 malformed ABI 路径。
    if not m.policy.call_binding:
        return False
    args: list[Node] = maybe_grp(n, "args:")
    for arg in args:
        if arg.head == "Starred":
            return False
    npos: int = meta[0]
    nb: int = npos + meta[1]
    seen: list[int] = []
    for i in range(nb):
        seen.append(1 if i < npos and i < len(args) else 0)
    bad: str = ""
    if len(args) > npos and meta[2] == 0:
        bad = "too many positional arguments"
    for group in n.groups:
        if group.label == "keyword **:":
            return False
        if group.label[0:8] == "keyword ":
            key: str = group.label[8:len(group.label) - 1]
            pos: int = idx_in_list(key, names)
            if pos < skip or pos >= nb:
                if meta[3] == 0:
                    bad = "unexpected keyword argument: " + key
            elif seen[pos] == 1:
                bad = "multiple values for argument: " + key
            else:
                seen[pos] = 1
    for j in range(nb):
        if seen[j] == 0 and meta[4 + j] == 0 and bad == "":
            bad = "missing required argument: " + names[j]
    if bad == "":
        return False
    for a in args:
        pin_borrow(m, f, gen_expr(m, f, env, a))
    for g in n.groups:
        if g.label[0:8] == "keyword ":
            pin_borrow(m, f, gen_expr(m, f, env, g.kids[0]))
    mod_raise_type_msg(m, f, "TypeError", bad)
    e_end_unreachable(m, f)
    return True


def argument_guard(m: IrMod, f: IrFn, valid: int, message: str) -> None:
    ok: int = fn_new_block(f, "args.ok")
    bad: int = fn_new_block(f, "args.error")
    e_branch(m, f, valid, ok, bad)
    fn_switch(f, bad)
    mod_raise_type_msg(m, f, "TypeError", message)
    fn_switch(f, ok)


# Each **mapping is a merge boundary. Consecutive explicit keywords form
# one segment: evaluate all values before reporting overlap with earlier keys.
def merge_keywords(m: IrMod, f: IrFn, dst: int, src: int) -> None:
    expected: int = e_bin(m, f, "add", e_len(m, f, dst), e_len(m, f, src))
    op: str = dict_update_op(m.imports, fn_vty(f, dst), fn_vty(f, src))
    e_call_rt_void(m, f, op, [dst, src])
    actual: int = e_len(m, f, dst)
    argument_guard(m, f, e_cmp(m, f, "eq", actual, expected), "multiple values for keyword argument")


def needs_binding(m: IrMod, n: Node) -> int:
    if not m.policy.call_binding:
        return 0
    for arg in maybe_grp(n, "args:"):
        if arg.head == "Starred":
            return 1
    return call_has_keywords(n)


def expanded_value(m: IrMod, f: IrFn, v: int, src: str, dst: str) -> int:
    if src != dst and dst != "unknown" and src != "unknown":
        if (is_heap(m.imports, src) or is_heap(m.imports, dst)) and cls_assignable_ty(m.imports, dst, src) == 0:
            unsup("incompatible expanded argument " + src + " -> " + dst)
    return bind_coerce_ty(m, f, v, src, dst)


def keyword_pack(m: IrMod, f: IrFn, env: Env, n: Node, expected: str, updating: bool = False) -> int:
    if not m.policy.call_binding:
        return -1
    ty: str = ""
    for g in n.groups:
        if g.label == "keyword **:":
            if updating and g.kids[0].head == "Dict" and not g.kids[0].groups:
                continue
            src_ty: str = expr_type(m, env, g.kids[0])
            if not ty_is_dict_ty(src_ty) or m.semantic.types.dict_key(src_ty) != IR_STR:
                unsup("keyword expansion requires a string-keyed dictionary")
            if ty == "":
                ty = src_ty
            elif ty != src_ty:
                ty = "dict[str, unknown]"
    if updating:
        ty = expected
    if ty == "":
        return -1
    if expected != "" and ty != expected:
        unsup("incompatible keyword dictionary")
    vt: str = m.semantic.types.dict_value(ty)
    dst: int = coll_dict_new(m, f, ty)
    part: int = -1
    for group in n.groups:
        if group.label[0:8] != "keyword ":
            continue
        expr: Node = group.kids[0]
        if group.label == "keyword **:":
            if updating and expr.head == "Dict" and not expr.groups:
                continue
            if part >= 0:
                merge_keywords(m, f, dst, part)
                part = -1
            src: int = gen_expr(m, f, env, expr)
            merge_keywords(m, f, dst, src)
        else:
            if part < 0:
                part = coll_dict_new(m, f, ty)
            name: str = group.label[8:len(group.label) - 1]
            key: int = e_const_str(m, f, intern_str(m, name))
            val: int = gen_expr(m, f, env, expr)
            actual: str = expr_type(m, env, expr)
            if updating:
                if actual == IR_NONE:
                    decl_cross_guard(actual, vt, "dict.update keyword")
                check_list_actual(m, f, env, expr, actual, vt)
                val = bind_coerce_ty(m, f, val, actual, vt)
            else:
                val = expanded_value(m, f, val, actual, vt)
            dict_retain_own(m, f, val, vt, own_kind_ty(m.imports, vt))
            e_call_rt_void(m, f, "pa_dict_set", [part, key, val])
    if part >= 0:
        merge_keywords(m, f, dst, part)
    return dst


def bind_keyword_pack(m: IrMod, f: IrFn, env: Env, kw: int, skip: int, names: list[str],
                      pending: list[int], bound: list[int], kinds: list[str], meta: list[int],
                      fn: Node, want: list[str], fi: int, callee: int) -> None:
    vt: str = m.semantic.types.dict_value(fn_vty(f, kw))
    first: int = meta[0]
    size: int = -1
    if pending:
        first = pending[1]
        size = e_len(m, f, pending[0])
        if meta[2] == 0:
            limit: int = e_const_int(m, f, meta[0] - first)
            argument_guard(m, f, e_cmp(m, f, "le", size, limit), "too many positional arguments")
    for i in range(len(bound)):
        if bound[i] >= 0:
            continue
        slot: int = fn_slot_new(f, want[i])
        done: int = fn_new_block(f, "args.join")
        if i >= first and i < meta[0]:
            index: int = e_const_int(m, f, i - first)
            pos: int = fn_new_block(f, "args.positional")
            named: int = fn_new_block(f, "args.named")
            e_branch(m, f, e_cmp(m, f, "lt", index, size), pos, named)
            fn_switch(f, pos)
            val: int = e_index_get(m, f, pending[0], index, kinds[i])
            print_pin(m, f, val, kinds[i])
            e_store_slot(m, f, slot, expanded_value(m, f, val, kinds[i], want[i]))
            e_jump(m, f, done)
            fn_switch(f, named)
        if i >= skip:
            key: int = e_const_str(m, f, intern_str(m, names[i]))
            found: int = e_call_rt(m, f, "pa_dict_contains", IR_BOOL, [kw, key])
            hit: int = fn_new_block(f, "args.keyword")
            miss: int = fn_new_block(f, "args.missing")
            e_branch(m, f, found, hit, miss)
            fn_switch(f, hit)
            zero: int = e_const_int(m, f, 0)
            raw: int = e_call_rt(m, f, "pa_dict_pop", vt, [kw, key, zero, zero])
            push_call_ret(m, f, raw, vt)
            e_store_slot(m, f, slot, expanded_value(m, f, raw, vt, want[i]))
            e_jump(m, f, done)
            fn_switch(f, miss)
        if meta[4 + i] == 1:
            dn: Node = meth_default_node(fn, meta, i)
            shift: int = meth_meta(fn, 1)[0] - meta[0] if fi < 0 else 0
            dv: list[str] = default_argument(m, f, env, fi, i + shift, dn, names[i], want[i], callee)
            e_store_slot(m, f, slot, bind_coerce_ty(m, f, int(dv[0]), dv[1], want[i]))
            e_jump(m, f, done)
        else:
            mod_raise_type_msg(m, f, "TypeError", "missing required argument: " + names[i])
        fn_switch(f, done)
        bound[i] = e_load_slot(m, f, slot, want[i])
        e_store_slot(m, f, slot, zero_value(m, f, want[i]))
        kinds[i] = want[i]
    if meta[3] == 0:
        empty: int = e_cmp(m, f, "eq", e_len(m, f, kw), e_const_int(m, f, 0))
        argument_guard(m, f, empty, "unexpected or duplicate keyword argument")
    else:
        for j in range(skip, len(bound)):
            k: int = e_const_str(m, f, intern_str(m, names[j]))
            dup: int = e_call_rt(m, f, "pa_dict_contains", IR_BOOL, [kw, k])
            argument_guard(m, f, e_un_not(m, f, dup), "multiple values for argument: " + names[j])


def tuple_repr_scalar_kind(et: str) -> int:
    # tuple_text 的 scalar_kind：
    # int→0 / float→1 / str→2 / bool→3 / None→4，其它 -1。
    if et == IR_INT:
        return 0
    if et == IR_FLOAT:
        return 1
    if et == IR_STR:
        return 2
    if et == IR_BOOL:
        return 3
    if et == IR_NONE:
        return 4
    return -1


def tuple_repr_piece(m: IrMod, f: IrFn, ev: int, et: str) -> int:
    # 固定长度元组元素的 repr 片段。
    if et == IR_STR:
        p: int = e_call_rt(m, f, "pa_repr_str", IR_STR, [ev])
        rc_temp_push(m, f, p)
        return p
    sk: int = tuple_repr_scalar_kind(et)
    if sk >= 0:
        p2: int = explicit_convert(m, f, ev, et, IR_STR)
        rc_temp_push(m, f, p2)
        return p2
    if ty_is_tuple_ty(et) == 1:
        return tuple_repr_v(m, f, ev, et)
    if ty_is_range_ty(et):
        p3: int = e_call_rt(m, f, "pa_range_repr", IR_STR, [ev])
        rc_temp_push(m, f, p3)
        return p3
    if et == "complex":
        p4: int = e_call_rt(m, f, "pa_complex_str", IR_STR, [ev])
        rc_temp_push(m, f, p4)
        return p4
    if et == "big":
        p5: int = e_call_rt(m, f, "pa_big_str", IR_STR, [ev])
        rc_temp_push(m, f, p5)
        return p5
    if print_cls_ok(m.imports, et):
        return print_cls_str_v(m, f, ev, et, 1)
    unsup("repr of tuple element type " + et)
    return 0


def tuple_repr_v(m: IrMod, f: IrFn, v: int, ty: str) -> int:
    # tuple_text 的 -O0 降级（repr(tuple)/str(tuple)）：
    # 同构标量元组走 pa_repr_tuple(v, kind) 快路径；其余定长元组逐元素取下标、
    # 按各自静态类型转 repr 片段再 pa_str_concat（借用：concat 结果进临时栈）。
    ets: list[str] = m.semantic.types.tuple_elements(ty)
    variadic: bool = False
    if len(ets) > 0 and ets[len(ets) - 1] == "...":
        variadic = True
        ets = ets[0:len(ets) - 1]
    same: bool = True
    k: int = 1
    while k < len(ets):
        if ets[k] != ets[0]:
            same = False
        k += 1
    if same and len(ets) > 0 and tuple_repr_scalar_kind(ets[0]) >= 0:
        s: int = e_call_rt(m, f, "pa_repr_tuple", IR_STR,
                          [v, e_const_int(m, f, tuple_repr_scalar_kind(ets[0]))])
        rc_temp_push(m, f, s)
        return s
    if variadic:
        unsup("repr of variadic tuple " + ty)
    acc: int = e_const_str(m, f, intern_str(m, "("))
    i: int = 0
    while i < len(ets):
        if i > 0:
            c0: int = e_call_rt(m, f, "pa_str_concat", IR_STR,
                                [acc, e_const_str(m, f, intern_str(m, ", "))])
            rc_temp_push_borrowed(m, f, c0)
            acc = c0
        ev: int = e_index_get(m, f, v, e_const_int(m, f, i), ets[i])
        pc: int = tuple_repr_piece(m, f, ev, ets[i])
        c1: int = e_call_rt(m, f, "pa_str_concat", IR_STR, [acc, pc])
        rc_temp_push_borrowed(m, f, c1)
        acc = c1
        i += 1
    if len(ets) == 1:
        c2: int = e_call_rt(m, f, "pa_str_concat", IR_STR,
                            [acc, e_const_str(m, f, intern_str(m, ","))])
        rc_temp_push_borrowed(m, f, c2)
        acc = c2
    c3: int = e_call_rt(m, f, "pa_str_concat", IR_STR,
                        [acc, e_const_str(m, f, intern_str(m, ")"))])
    rc_temp_push_borrowed(m, f, c3)
    return c3


def gen_construct(m: IrMod, f: IrFn, env: Env, ci: Cls, n: Node) -> int:
    # strict：没有 __init__ 的类带实参实例化 —— typecheck
    # 报 "'C' takes no arguments (no __init__)"；canonical 路径以前静默丢参。
    # CPython 是 TypeError，静默丢参会算出错值（tests/strict/s04_no_init_args.py）。
    if ci.is_exc == 1 and ci.rich == 0:
        return gen_exc_value(m, f, env, n, ci.name)
    if ci.modcls_base_ci >= 0:
        return gen_construct_modbase(m, f, env, ci, n)
    if ci.init_slot < 0 and len(maybe_grp(n, "args:")) > 0:
        raise ValueError("'" + ci.name + "' takes no arguments (no __init__)")
    obj: int = e_obj_new(m, f, ci)  # 先创建实例，再求值实参。
    # cov-class：字段默认值 + 隐式字段遮蔽类属性（lower_construct
    # 在 obj.new 之后、__init__ 之前求值；默认值顺序 = 基类链 root→derived）。
    gen_field_defaults(m, f, ci, obj, env)
    gen_shadow_fields(m, f, ci, obj)
    if ci.init_slot >= 0:
        mi: int = cls_lk_find(ci, "__init__")
        if not meth_simple(ci.init_meta) or needs_binding(m, n) == 1:
            meth_ctor_abi(m, f, env, n, ci, mi, obj)
            return obj
        if call_has_keywords(n) == 1:
            unsup("constructor keyword argument")
        args: list[Node] = maybe_grp(n, "args:")
        if len(args) != len(ci.init_ptys):
            unsup("constructor argument count mismatch: " + ci.name)
        argv: list[int] = [obj]
        pins: list[int] = []
        i: int = 0
        while i < len(args):
            # 构造实参里的空 list 字面量按 __init__ 形参类型定型。
            expw4: str = m.expect
            m.expect = ci.init_ptys[i]
            aty: str = ""
            av4: int = -1
            if ci.init_ptys[i] == "big":
                aty = "big"
                av4 = gen_big_value(m, f, env, args[i])
            elif dynamic_dict_literal(args[i], ci.init_ptys[i]):
                av4 = gen_dict_literal(m, f, env, args[i], ci.init_ptys[i])
                aty = ci.init_ptys[i]
            else:
                aty = expr_type(m, env, args[i])
                av4 = gen_expr(m, f, env, args[i])
            m.expect = expw4
            pin_argument(m, f, av4, pins)
            want: str = ci.init_ptys[i]
            if aty != want and (ty_is_list_ty(want) == 1 or ty_is_dict_ty(want) or ty_is_set_ty(want)):
                av4 = bind_method_list_arg(m, f, env, ci, mi, i, args[i], av4, aty, want)
            elif aty != want:
                # 和方法实参一致：object/Any 形参接收动态机器字，float 必须先装箱。
                # contextlib：unknown 实参（动态调用结果） coerce 口径
                # 落到目标类型（堆指针直通 / float 拆盒 / big 转换）；未知值本来
                # 就只能动态解释，静态拒绝会把 stdlib 的 _make_cm 一类合法动态
                # 构造误杀。
                if aty == "unknown" or want == "unknown" or (want == IR_FLOAT and (aty == IR_INT or aty == IR_BOOL)):
                    av4 = coerce(m, f, av4, aty, want)
                elif not (aty == IR_BOOL and want == IR_INT):
                    unsup("constructor argument type mismatch: " + ci.name)
            argv.append(av4)
            i += 1
        # 自定义装饰器方法（mkind=9）的 vtable 槽是转发 trampoline（类定义点
        # 把装饰器链结果写进类属性）。构造点必须走该槽，不能直调原 __init__ 函数
        # 体（lower_construct 对 decorated __init__ 走 dunder_call/类属性）。
        if ci.init_fidx >= 0 and ci.lk_kinds[mi] != METHOD_DECORATED:
            e_call_direct(m, f, ci.init_fidx, ci.lk_rets[mi], argv)
        else:
            e_vcall(m, f, ci.init_slot, ci.lk_rets[mi], argv)
        release_arguments(m, f, pins)
    return obj


def gen_numeric_constructor(m: IrMod, f: IrFn, env: Env, n: Node, name: str) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if call_has_keywords(n) == 1:
        unsup(name + " keyword arguments")
    if name == "complex":
        if len(args) > 2:
            unsup("complex argument count")
        vals: list[int] = []
        for a in args:
            t: str = expr_type(m, env, a)
            if t != IR_INT and t != IR_BOOL and t != IR_FLOAT:
                unsup("complex component " + t)
            vals.append(coerce(m, f, gen_expr(m, f, env, a), t, IR_FLOAT))
        while len(vals) < 2:
            vals.append(e_const_float(m, f, 0.0))
        z: int = e_call_rt(m, f, "pa_complex_new", "complex", vals)
        rc_temp_push(m, f, z)
        return z
    if len(args) != 1 or expr_type(m, env, args[0]) != IR_INT:
        unsup(name + " expects one integer length")
    count: int = gen_expr(m, f, env, args[0])
    kind: int = 1 if name == "buffer_i32" else (2 if name == "buffer_f32" else 0)
    ty: str = "buffer[int]" if kind == 1 else "buffer[float]"
    buf: int = e_call_rt(m, f, "pa_buffer_new", ty, [count, e_const_int(m, f, kind)])
    rc_temp_push(m, f, buf)
    return buf


def gen_buffer_store(m: IrMod, f: IrFn, env: Env, tg: Node, bt: str, v: int, vt: str) -> None:
    if expr_type(m, env, tg.kids[1]) != IR_INT:
        unsup("buffer index must be int")
    base: int = gen_expr(m, f, env, tg.kids[0])
    idx: int = gen_expr(m, f, env, tg.kids[1])
    ty: str = IR_INT if bt == "buffer[int]" else IR_FLOAT
    val: int = coerce(m, f, v, vt, ty)
    callee: str = "pa_buffer_set_i64" if ty == IR_INT else "pa_buffer_set_f64"
    e_call_rt_void(m, f, callee, [base, idx, val])
