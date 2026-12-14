# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_native_a.py —— R74 从 lower_native.py 尾段切出（原行 1191-1204：
# deque/range 长度与 rng-首参成员余项；纯文本切片，<=1200 行硬限）。
# 顺序契约：lower_native.py → lower_native_a.py → lower_native2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def dq_retain(m: IrMod, f: IrFn, v: int) -> None:
    # stage0 retain_elem(v, ko)：静态堆类型 rc_inc；unknown 走 rc_inc_unknown。
    # （不做 fresh_take——deque 写入点 stage0 直接 retain。）
    vt: str = f.vtypes[v]
    if is_heap(vt) == 1:
        rc_inc(m, f, v)
        return
    if vt == "unknown":
        rc_inc_unknown(m, f, v)
def dq_arg_int(m: IrMod, f: IrFn, env: Env, an: Node) -> int:
    v: int = gen_expr(m, f, env, an)
    return coerce(m, f, v, expr_type(m, env, an), IR_INT)
def dq_meth_ret(attr: str) -> str:
    if attr == "pop" or attr == "popleft":
        return "unknown"
    if attr == "count" or attr == "index" or attr == "maxlen":
        return IR_INT
    if attr == "copy":
        return "collections.deque"
    if attr == "append" or attr == "appendleft" or attr == "extend":
        return IR_NONE
    if attr == "extendleft" or attr == "insert" or attr == "remove":
        return IR_NONE
    if attr == "rotate" or attr == "clear" or attr == "reverse":
        return IR_NONE
    return ""
def dq_meth_gen(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    if call_has_keywords(n) == 1:
        unsup("deque." + attr + "() 关键字实参未建模")
    args: list[Node] = maybe_grp(n, "args:")
    et: str = dq_elem_ty("collections.deque")
    ko: int = own_kind_of(et)
    if attr == "append" or attr == "appendleft":
        if len(args) != 1:
            unsup("deque." + attr + " 实参数")
        recv: int = gen_expr(m, f, env, fn0.kids[0])
        v: int = gen_expr(m, f, env, args[0])
        dq_retain(m, f, v)
        sym: str = "pa_deque_append"
        if attr == "appendleft":
            sym = "pa_deque_appendleft"
        e_call_rt_void(m, f, sym, [recv, v])
        return e_const_none(m, f)
    if attr == "pop" or attr == "popleft":
        if len(args) != 0:
            unsup("deque." + attr + " 实参数")
        recv2: int = gen_expr(m, f, env, fn0.kids[0])
        sym2: str = "pa_deque_pop"
        if attr == "popleft":
            sym2 = "pa_deque_popleft"
        v2: int = e_call_rt(m, f, sym2, "unknown", [recv2])
        rc_temp_push_unknown(m, f, v2)
        return v2
    if attr == "rotate":
        if len(args) != 1:
            unsup("deque.rotate 实参数")
        recv3: int = gen_expr(m, f, env, fn0.kids[0])
        dv: int = dq_arg_int(m, f, env, args[0])
        e_call_rt_void(m, f, "pa_deque_rotate", [recv3, dv])
        return e_const_none(m, f)
    if attr == "clear" or attr == "reverse":
        if len(args) != 0:
            unsup("deque." + attr + " 实参数")
        recv4: int = gen_expr(m, f, env, fn0.kids[0])
        sym4: str = "pa_deque_clear"
        if attr == "reverse":
            sym4 = "pa_deque_reverse"
        e_call_rt_void(m, f, sym4, [recv4])
        return e_const_none(m, f)
    if attr == "extend" or attr == "extendleft":
        if len(args) != 1:
            unsup("deque." + attr + " 实参数")
        recv5: int = gen_expr(m, f, env, fn0.kids[0])
        xs: int = gen_expr(m, f, env, args[0])
        sym5: str = "pa_deque_extend"
        if attr == "extendleft":
            sym5 = "pa_deque_extendleft"
        e_call_rt_void(m, f, sym5, [recv5, xs])
        return e_const_none(m, f)
    if attr == "insert":
        if len(args) != 2:
            unsup("deque.insert 实参数")
        recv6: int = gen_expr(m, f, env, fn0.kids[0])
        iv: int = dq_arg_int(m, f, env, args[0])
        vv: int = gen_expr(m, f, env, args[1])
        dq_retain(m, f, vv)
        e_call_rt_void(m, f, "pa_deque_insert", [recv6, iv, vv])
        return e_const_none(m, f)
    if attr == "remove" or attr == "count" or attr == "index":
        if len(args) != 1:
            unsup("deque." + attr + " 实参数")
        recv7: int = gen_expr(m, f, env, fn0.kids[0])
        xv: int = gen_expr(m, f, env, args[0])
        kv: int = e_const_int(m, f, key_kind_of("unknown"))  # 第 3 实参=key_kind(et)
        sym7: str = "pa_deque_remove"
        if attr == "count":
            sym7 = "pa_deque_count"
        if attr == "index":
            sym7 = "pa_deque_index"
        if attr == "remove":
            # stage0：remove 的 call_runtime 带 dst（None），随后单独发 const.none。
            e_call_rt(m, f, sym7, IR_NONE, [recv7, xv, kv])
            return e_const_none(m, f)
        v7: int = e_call_rt(m, f, sym7, IR_INT, [recv7, xv, kv])
        return v7
    if attr == "copy":
        if len(args) != 0:
            unsup("deque.copy 实参数")
        recv8: int = gen_expr(m, f, env, fn0.kids[0])
        v8: int = e_call_rt(m, f, "pa_deque_copy", "collections.deque", [recv8])
        rc_temp_push_borrowed(m, f, v8)
        return v8
    unsup("原生模块类 collections.deque 没有方法 " + attr)
    return -1
def seq_len_gen(m: IrMod, f: IrFn, env: Env, an: Node, ty: str) -> int:
    # len(range)/len(deque) 的 rt 直调（stage0 builtin_seq）。
    v: int = gen_expr(m, f, env, an)
    if ty == "collections.deque":
        return e_call_rt(m, f, "pa_deque_len", IR_INT, [v])
    return e_call_rt(m, f, "pa_range_len", IR_INT, [v])


def mod_scan_extra(st: Node, i: int, mod: str, name: str) -> int:
    if mod == "operator":
        return op_scan_import(st, i, name)
    if mod != "sys" and mod != "json":
        return 0
    bind: str = name
    if i < len(st.imp_names):
        bind = st.imp_names[i]
    if mod == "sys" and name == "argv":
        mod_glob_add(bind, "list[str]")
        return 1
    if mod != "json" or (name != "parse" and name != "stringify"):
        return 0
    mod_glob_add(bind, "func(str) -> unknown" if name == "parse" else "func(unknown) -> str")
    MOD_IMP_FN_N.append(bind)
    MOD_IMP_FN_M.append(mod)
    MOD_IMP_FN_F.append(name)
    return 1

# ── R80：re.findall 的捕获组口径（stage0 common/re_groups.h + import_native.cpp）──
# stage0 对**字面量模式**数捕获组：>=2 组时类型是 list[tuple[str, ...]]（CPython
# 语义），运行期入口改发 pa_re_findall_groups_str；0/1 组保持 list[str] /
# pa_re_findall_str。不是字面量（变量/f-string，group_count<0）保持旧口径。
def re_pattern_groups(s: str) -> int:
    # re_groups.h re_pattern_groups 的逐字复刻：转义、字符类、非捕获/断言/命名组。
    groups: int = 0
    i: int = 0
    n: int = len(s)
    while i < n:
        c: str = s[i]
        if c == chr(92):
            i += 2
            continue
        if c == "[":
            i += 1
            if i < n and s[i] == "^":
                i += 1
            if i < n and s[i] == "]":
                i += 1
            while i < n and s[i] != "]":
                if s[i] == chr(92):
                    i += 1
                i += 1
            i += 1
            continue
        if c == "(":
            if i + 1 < n and s[i + 1] == "?":
                # (?P<name>...) 是捕获组；(?P=name) 反向引用不是。
                if i + 3 < n and s[i + 2] == "P" and s[i + 3] == "<":
                    groups += 1
            else:
                groups += 1
        i += 1
    return groups

def re_lit_group_count(n: Node) -> int:
    # 只有字符串字面量能静态数组（stage0 re_literal_group_count）。
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return -1
    inner: str = const_inner(n.head)
    if len(inner) < 2:
        return -1
    q: str = inner[0]
    if q != chr(34) and q != chr(39):
        return -1
    body: str = inner[1:len(inner) - 1]
    return re_pattern_groups(decode_str_inner(body))

def re_findall_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    # 与 stage0 typecheck/call_forms.cpp 同口径的返回类型文本。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) == 0:
        return "list[str]"
    ng: int = re_lit_group_count(args[0])
    if ng < 2:
        return "list[str]"
    rt: str = "list[tuple["
    k: int = 0
    while k < ng:
        if k > 0:
            rt += ", "
        rt += "str"
        k += 1
    return rt + "]]"


def re_mod_args(n: Node, mod: str, member: str) -> list[Node]:
    args: list[Node] = maybe_grp(n, "args:")
    if natcls_kw_count(n) == 0:
        return args
    # One trailing bound in its declaration position. Do not mutate the AST.
    key: str = ""
    if mod == "re" and natcls_kw_count(n) == 1:
        if (member == "sub" or member == "subn") and len(args) == 3:
            key = "keyword count:"
        elif member == "split" and len(args) == 2:
            key = "keyword maxsplit:"
    if key != "":
        for g in n.groups:
            if g.label == key and len(g.kids) == 1:
                bound: list[Node] = args[0:len(args)]
                bound.append(g.kids[0])
                return bound
    unsup(mod + "." + member + "() keyword arguments")
    return []


# sys.float_info and sys.flags are field-only descriptors. Index order is
# the runtime ABI in rt_math.c, not the display order of the Python values.
SYS_INFO_FP: list[str] = ["epsilon", "max", "min"]
FLOAT_INFO_INT_FIELDS: list[str] = ["dig", "mant_dig", "max_exp", "max_10_exp",
                                    "min_exp", "min_10_exp", "radix", "rounds"]
SYS_FLAGS_FIELDS: list[str] = ["debug", "inspect", "interactive", "optimize",
                               "dont_write_bytecode", "no_user_site", "no_site",
                               "ignore_environment", "verbose", "bytes_warning",
                               "quiet", "hash_randomization", "isolated", "dev_mode",
                               "utf8_mode"]


def sys_record_ty(base: str, attr: str) -> str:
    if base == "sys.float_info":
        if idx_in_list(attr, SYS_INFO_FP) >= 0:
            return IR_FLOAT
        if idx_in_list(attr, FLOAT_INFO_INT_FIELDS) >= 0:
            return IR_INT
    if base == "sys.flags" and idx_in_list(attr, SYS_FLAGS_FIELDS) >= 0:
        return IR_INT
    unsup("invalid " + base + " attribute " + attr)
    return ""


def sys_record_get(m: IrMod, f: IrFn, base: str, attr: str) -> int:
    ty: str = sys_record_ty(base, attr)
    if base == "sys.flags":
        field: int = idx_in_list(attr, SYS_FLAGS_FIELDS)
        return e_call_rt(m, f, "pa_sys_flag_field", IR_INT, [e_const_int(m, f, field)])
    if ty == IR_FLOAT:
        fp: int = idx_in_list(attr, SYS_INFO_FP)
        return e_call_rt(m, f, "pa_sys_float_info_f", IR_FLOAT, [e_const_int(m, f, fp)])
    which: int = idx_in_list(attr, FLOAT_INFO_INT_FIELDS)
    return e_call_rt(m, f, "pa_sys_float_info_i", IR_INT, [e_const_int(m, f, which)])
