# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def dq_retain(m: IrMod, f: IrFn, v: int) -> None:
    # deque writes retain directly (no fresh_take): rc_inc for heap, rc_inc_unknown otherwise.
    vt: str = f.vtypes[v]
    if is_heap(m.imports, vt) == 1:
        rc_inc(m, f, v)
        return
    if vt == "unknown":
        rc_inc_unknown(m, f, v)
def dq_arg_int(m: IrMod, f: IrFn, env: Env, an: Node) -> int:
    v: int = gen_expr(m, f, env, an)
    return coerce(m, f, v, expr_type(m, env, an), IR_INT)
def dq_meth_ret(attr: str) -> str:
    if attr in ("pop", "popleft"):
        return "unknown"
    if attr in ("count", "index", "maxlen"):
        return IR_INT
    if attr == "copy":
        return "collections.deque"
    if attr in ("append", "appendleft", "extend"):
        return IR_NONE
    if attr in ("extendleft", "insert", "remove"):
        return IR_NONE
    if attr in ("rotate", "clear", "reverse"):
        return IR_NONE
    return ""
def dq_meth_gen(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    if call_has_keywords(n) == 1:
        unsup("deque." + attr + "() keyword arguments not modeled")
    args: list[Node] = maybe_grp(n, "args:")
    et: str = dq_elem_ty("collections.deque")
    ko: int = own_kind_of(m.imports, et)
    if attr in ("append", "appendleft"):
        if len(args) != 1:
            unsup("deque." + attr + " argument count")
        recv: int = gen_expr(m, f, env, fn0.kids[0])
        v: int = gen_expr(m, f, env, args[0])
        dq_retain(m, f, v)
        sym: str = "pa_deque_append"
        if attr == "appendleft":
            sym = "pa_deque_appendleft"
        e_call_rt_void(m, f, sym, [recv, v])
        return e_const_none(m, f)
    if attr in ("pop", "popleft"):
        if args:
            unsup("deque." + attr + " argument count")
        recv2: int = gen_expr(m, f, env, fn0.kids[0])
        sym2: str = "pa_deque_pop"
        if attr == "popleft":
            sym2 = "pa_deque_popleft"
        v2: int = e_call_rt(m, f, sym2, "unknown", [recv2])
        rc_temp_push_unknown(m, f, v2)
        return v2
    if attr == "rotate":
        if len(args) != 1:
            unsup("deque.rotate argument count")
        recv3: int = gen_expr(m, f, env, fn0.kids[0])
        dv: int = dq_arg_int(m, f, env, args[0])
        e_call_rt_void(m, f, "pa_deque_rotate", [recv3, dv])
        return e_const_none(m, f)
    if attr in ("clear", "reverse"):
        if args:
            unsup("deque." + attr + " argument count")
        recv4: int = gen_expr(m, f, env, fn0.kids[0])
        sym4: str = "pa_deque_clear"
        if attr == "reverse":
            sym4 = "pa_deque_reverse"
        e_call_rt_void(m, f, sym4, [recv4])
        return e_const_none(m, f)
    if attr in ("extend", "extendleft"):
        if len(args) != 1:
            unsup("deque." + attr + " argument count")
        recv5: int = gen_expr(m, f, env, fn0.kids[0])
        xs: int = gen_expr(m, f, env, args[0])
        sym5: str = "pa_deque_extend"
        if attr == "extendleft":
            sym5 = "pa_deque_extendleft"
        e_call_rt_void(m, f, sym5, [recv5, xs])
        return e_const_none(m, f)
    if attr == "insert":
        if len(args) != 2:
            unsup("deque.insert argument count")
        recv6: int = gen_expr(m, f, env, fn0.kids[0])
        iv: int = dq_arg_int(m, f, env, args[0])
        vv: int = gen_expr(m, f, env, args[1])
        dq_retain(m, f, vv)
        e_call_rt_void(m, f, "pa_deque_insert", [recv6, iv, vv])
        return e_const_none(m, f)
    if attr in ("remove", "count", "index"):
        if len(args) != 1:
            unsup("deque." + attr + " argument count")
        recv7: int = gen_expr(m, f, env, fn0.kids[0])
        xv: int = gen_expr(m, f, env, args[0])
        kv: int = e_const_int(m, f, key_kind_of("unknown"))  # arg 3 = key_kind(et)
        sym7: str = "pa_deque_remove"
        if attr == "count":
            sym7 = "pa_deque_count"
        if attr == "index":
            sym7 = "pa_deque_index"
        if attr == "remove":
            # remove call_runtime returns None dst; emit const.none separately.
            e_call_rt(m, f, sym7, IR_NONE, [recv7, xv, kv])
            return e_const_none(m, f)
        v7: int = e_call_rt(m, f, sym7, IR_INT, [recv7, xv, kv])
        return v7
    if attr == "copy":
        if args:
            unsup("deque.copy argument count")
        recv8: int = gen_expr(m, f, env, fn0.kids[0])
        v8: int = e_call_rt(m, f, "pa_deque_copy", "collections.deque", [recv8])
        rc_temp_push_borrowed(m, f, v8)
        return v8
    unsup("native module class collections.deque has no method " + attr)
    return -1
def seq_len_gen(m: IrMod, f: IrFn, env: Env, an: Node, ty: str) -> int:
    v: int = gen_expr(m, f, env, an)
    if ty == "collections.deque":
        return e_call_rt(m, f, "pa_deque_len", IR_INT, [v])
    return e_call_rt(m, f, "pa_range_len", IR_INT, [v])


def mod_scan_extra(imports_ctx: PyImportContext, st: Node, i: int, mod: str, name: str) -> int:
    if mod == "operator":
        return op_scan_import(imports_ctx, st, i, name)
    if mod not in ("sys", "json"):
        return 0
    bind: str = name
    if i < len(st.imp_names):
        bind = st.imp_names[i]
    if mod == "sys" and name == "argv":
        mod_glob_add(imports_ctx, bind, mod, name, NATIVE_CONSTANT, "list[str]")
        return 1
    if mod != "json" or (name not in ("parse", "stringify")):
        return 0
    ty: str = "func(str) -> unknown" if name == "parse" else "func(unknown) -> str"
    mod_glob_add(imports_ctx, bind, mod, name, NATIVE_FUNCTION, ty)
    return 1

# re.findall literal patterns count capture groups; >=2 returns list[tuple[str, ...]]
# via pa_re_findall_groups_str, 0/1 returns list[str]. Non-literals keep default path.
def re_pattern_groups(s: str) -> int:
    # Count capturing groups handling escapes, char classes, assertions, and named groups.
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
                # (?P<name>...) and (?<name>...) capture; (?P=name) and (?<=...) do not.
                if i + 3 < n and s[i + 2] == "P" and s[i + 3] == "<":
                    groups += 1
                elif i + 3 < n and s[i + 2] == "<" and s[i + 3] != "=" and s[i + 3] != "!":
                    groups += 1
            else:
                groups += 1
        i += 1
    return groups

def re_str_const_node(n: Node) -> int:
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return 0
    inner: str = const_inner(n.head)
    if len(inner) < 2:
        return 0
    q: str = inner[0]
    if q != chr(34) and q != chr(39):
        return 0
    return 1

def re_str_const_text(n: Node) -> str:
    inner: str = const_inner(n.head)
    body: str = inner[1:len(inner) - 1]
    return decode_str_inner(body)

def re_compile_literal(n: Node) -> str:
    # Pattern text for re.compile(literal[, flags]) / compile(literal[, flags]).
    if n.kind != "CALL" and not (n.kind == "LABELED" and n.head == "Call"):
        return ""
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return ""
    ok: int = 0
    if fk[0].kind == "LEAF" and fk[0].head == "Name(compile)":
        ok = 1
    elif fk[0].kind == "BIN" and fk[0].head == "Attribute(.compile)" and len(fk[0].kids) == 1:
        if fk[0].kids[0].kind == "LEAF" and fk[0].kids[0].head == "Name(re)":
            ok = 1
    if ok == 0:
        return ""
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 2:
        return ""
    if re_str_const_node(args[0]) == 0:
        return ""
    return re_str_const_text(args[0])

def re_target_names(t: Node, out: list[str]) -> None:
    if t.kind == "LEAF" and t.head.startswith("Name("):
        out.append(head_args(t.head))
        return
    if t.kind == "SEQ" or (t.kind == "BIN" and t.head == "Starred"):
        for k in t.kids:
            re_target_names(k, out)

def re_pat_lit_add(m: IrMod, nm: str, lit: str) -> None:
    if nm in m.re_pat_bad:
        return
    if nm in m.re_pat_lits:
        if m.re_pat_lits[nm] != lit:
            m.re_pat_bad.add(nm)
        return
    m.re_pat_lits[nm] = lit

def re_pat_scan_node(m: IrMod, n: Node) -> None:
    if n.kind == "MATCH":
        # Match case captures are raw pattern text, not AST names.
        m.re_pat_bad.add("*")
    if n.kind == "FUNCDEF":
        m.re_pat_bad.add(head_args(n.head))
        for a in n.args_info:
            m.re_pat_bad.add(a.name)
    if n.kind == "CLASSDEF":
        m.re_pat_bad.add(head_args(n.head))
    if n.kind == "LEAF" and (n.head.startswith("Import ") or n.head.startswith("ImportFrom(")):
        for nm in n.imp_names:
            if nm == "*":
                m.re_pat_bad.add("*")
            else:
                m.re_pat_bad.add(nm)
        for nm in n.labels:
            if nm == "*":
                m.re_pat_bad.add("*")
            else:
                m.re_pat_bad.add(nm)
    if n.kind == "LABELED" and (n.head == "Assign" or n.head == "AnnAssign"):
        tg: list[Node] = maybe_grp(n, "target:")
        vg: list[Node] = maybe_grp(n, "value:")
        if len(tg) > 0 and len(vg) > 0:
            tnames: list[str] = []
            for t in tg:
                re_target_names(t, tnames)
            lit: str = ""
            if len(tg) == 1 and len(vg) == 1 and tg[0].kind == "LEAF" and tg[0].head.startswith("Name("):
                lit = re_compile_literal(vg[0])
            if lit != "" and len(tnames) == 1:
                re_pat_lit_add(m, tnames[0], lit)
            else:
                for nm in tnames:
                    m.re_pat_bad.add(nm)
    if n.kind == "LABELED" and n.head.startswith("AugAssign("):
        tnames2: list[str] = []
        for t in maybe_grp(n, "target:"):
            re_target_names(t, tnames2)
        for nm in tnames2:
            m.re_pat_bad.add(nm)
    if n.kind == "FOR":
        tnames3: list[str] = []
        for t in maybe_grp(n, "target:"):
            re_target_names(t, tnames3)
        for nm in tnames3:
            m.re_pat_bad.add(nm)
    if n.kind == "WITH":
        for nm in n.labels:
            if nm != "" and nm != "__pa_invalid_with_target__":
                m.re_pat_bad.add(nm)
    if n.kind == "TRY":
        for g in n.groups:
            if g.label.startswith("except ") and g.label.endswith(":"):
                enm: str = g.label[7:len(g.label) - 1]
                if enm != "":
                    m.re_pat_bad.add(enm)
    if n.kind == "BIN" and n.head == "NamedExpr" and len(n.kids) > 0:
        tnames4: list[str] = []
        re_target_names(n.kids[0], tnames4)
        for nm in tnames4:
            m.re_pat_bad.add(nm)
    for k in n.kids:
        re_pat_scan_node(m, k)
    for g in n.groups:
        for k in g.kids:
            re_pat_scan_node(m, k)
    for d in n.dec_exprs:
        re_pat_scan_node(m, d)

def re_pat_scan_module(m: IrMod, stmts: list[Node]) -> None:
    m.re_pat_lits = {}
    m.re_pat_bad = set()
    for st in stmts:
        re_pat_scan_node(m, st)
    if "*" in m.re_pat_bad:
        m.re_pat_lits = {}
        m.re_pat_bad = set(["*"])

def re_pat_lit_lookup(m: IrMod, n: Node) -> str:
    if n.kind == "CALL" or (n.kind == "LABELED" and n.head == "Call"):
        return re_compile_literal(n)
    if n.kind == "LEAF" and n.head.startswith("Name("):
        nm: str = head_args(n.head)
        if nm in m.re_pat_bad:
            return ""
        return m.re_pat_lits.get(nm, "")
    return ""

def re_pat_groups_of_receiver(m: IrMod, recv: Node) -> int:
    lit: str = re_pat_lit_lookup(m, recv)
    if lit == "":
        return -1
    return re_pattern_groups(lit)

def re_tuple_list_ty(ng: int) -> str:
    rt: str = "list[tuple["
    k: int = 0
    while k < ng:
        if k > 0:
            rt += ", "
        rt += "str"
        k += 1
    return rt + "]]"

def re_lit_group_count(n: Node) -> int:
    # Only string literals can be counted statically.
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
    args: list[Node] = maybe_grp(n, "args:")
    if not args:
        return "list[str]"
    ng: int = re_lit_group_count(args[0])
    if ng < 2:
        return "list[str]"
    return re_tuple_list_ty(ng)


def re_mod_args(n: Node, mod: str, member: str) -> list[Node]:
    args: list[Node] = maybe_grp(n, "args:")
    if natcls_kw_count(n) == 0:
        return args
    # One trailing bound in its declaration position. Do not mutate the AST.
    key: str = ""
    if mod in ("re", "re.Pattern") and natcls_kw_count(n) == 1:
        base: int = 3 if mod == "re" else 2
        if member in ("sub", "subn") and len(args) == base:
            key = "keyword count:"
        elif member == "split" and len(args) == base - 1:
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
