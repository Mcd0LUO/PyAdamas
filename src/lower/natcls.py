# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Native module classes (datetime/pathlib/re/collections.deque/random.Random).
# Constructors, methods, and getters emit direct runtime calls (push_temp on heap returns).
# Unmatched shapes fail closed.

# Row: mod|Cls|ir_type. date and datetime share IR type "datetime".
NAT_CLS: list[str] = [
    "datetime|date|datetime",
    "datetime|datetime|datetime",
    "datetime|timedelta|timedelta",
    "pathlib|Path|pathlib.Path",
    "re|Pattern|re.Pattern",
    "re|Match|re.Match",
    "collections|deque|collections.deque",
    # random.Random is an RC heap instance with direct pa_random_* calls (not global RNG).
    "random|Random|random.Random",
]

# Row: mod|Cls|rt_sym|kind|param_types|defaults|import_global_type
# kind 0: fixed args; kind 1: timedelta unit normalization;
# kind 2: deque([iterable[, maxlen]]) via pa_deque_from_list or pa_deque_new.
NAT_CTOR: list[str] = [
    "datetime|date|pa_date_new|0|int,int,int||func(int, int, int) -> datetime",
    "datetime|datetime|pa_datetime_new|3|int,int,int,int,int,int,int|,,,i0,i0,i0,i0|func(int, int, int, int=?, int=?, int=?, int=?) -> datetime",
    "datetime|timedelta|pa_timedelta_new|1|||func(int=?, int=?, int=?, int=?, int=?, int=?, int=?) -> timedelta",
    "pathlib|Path|pa_path_new|0|str||func(str) -> pathlib.Path",
    "collections|deque||2|||func() -> collections.deque",
    # Default seed uses INT64_MIN sentinel (time-based seeding).
    "random|Random|pa_random_new_i64|0|int||func(int=?) -> random.Random",
]

# Row: mod|Cls|method|rt_sym|param_types(i/s/o/b; ?=opt int 0)|ret_ty|push_temp|tail_const
NAT_METH: list[str] = [
    "datetime|date|isoformat|pa_datetime_isoformat||str|1|",
    "datetime|date|strftime|pa_datetime_strftime|s|str|1|",
    "datetime|date|weekday|pa_datetime_field||int|0|#6",
    "datetime|date|isoweekday|pa_datetime_field||int|0|#7",
    "datetime|timedelta|total_seconds|pa_timedelta_total_seconds||float|0|",
    "pathlib|Path|exists|pa_path_exists||bool|0|",
    "pathlib|Path|is_file|pa_path_is_file||bool|0|",
    "pathlib|Path|is_dir|pa_path_is_dir||bool|0|",
    "pathlib|Path|is_absolute|pa_path_is_absolute||bool|0|",
    "pathlib|Path|read_bytes|pa_path_read_bytes||bytes|1|",
    "pathlib|Path|write_bytes|pa_path_write_bytes|b|int|0|",
    "pathlib|Path|iterdir|pa_path_iterdir||list[pathlib.Path]|1|",
    "pathlib|Path|glob|pa_path_glob|s|list[pathlib.Path]|1|",
    "pathlib|Path|rglob|pa_path_rglob|s|list[pathlib.Path]|1|",
    "pathlib|Path|resolve|pa_path_resolve||pathlib.Path|1|",
    "pathlib|Path|absolute|pa_path_absolute||pathlib.Path|1|",
    "pathlib|Path|touch|pa_path_touch||int|0|",
    "pathlib|Path|with_suffix|pa_path_with_suffix|s|pathlib.Path|1|",
    "pathlib|Path|with_name|pa_path_with_name|s|pathlib.Path|1|",
    "pathlib|Path|relative_to|pa_path_relative_to|p|pathlib.Path|1|",
    "re|Pattern|findall|pa_re_findall|s|list[str]|1|",
    "re|Pattern|finditer|pa_re_finditer|s|list[re.Match]|1|",
    "re|Match|groups|pa_re_groups||list[str]|1|",
    "re|Match|groupdict|pa_re_groupdict||dict[str, str]|1|",
    "re|Match|start|pa_re_start|i?|int|0|",
    "re|Match|end|pa_re_end|i?|int|0|",
    "re|Match|span|pa_re_span|i?|tuple[int, int]|1|",
    "re|Match|expand|pa_re_expand|s|str|1|",
    # seed() (INT64_MIN default) and choice() (arg-specialized return) use rnd_meth_gen.
    "random|Random|random|pa_random_next||float|0|",
    "random|Random|randint|pa_random_randint|i,i|int|0|",
    "random|Random|uniform|pa_random_uniform|f,f|float|0|",
]

# Row: mod|Cls|attr|rt_sym|ret_ty|push_temp|tail_const
NAT_ATTR: list[str] = [
    "datetime|date|year|pa_datetime_field|int|0|#0",
    "datetime|date|month|pa_datetime_field|int|0|#1",
    "datetime|date|day|pa_datetime_field|int|0|#2",
    "datetime|date|hour|pa_datetime_field|int|0|#3",
    "datetime|date|minute|pa_datetime_field|int|0|#4",
    "datetime|date|second|pa_datetime_field|int|0|#5",
    "datetime|datetime|microsecond|pa_datetime_field|int|0|#8",
    "datetime|timedelta|days|pa_timedelta_field|int|0|#0",
    "datetime|timedelta|seconds|pa_timedelta_field|int|0|#1",
    "datetime|timedelta|microseconds|pa_timedelta_field|int|0|#2",
    "pathlib|Path|name|pa_path_name|str|1|",
    "pathlib|Path|stem|pa_path_stem|str|1|",
    "pathlib|Path|suffix|pa_path_suffix|str|1|",
    "pathlib|Path|parent|pa_path_parent|pathlib.Path|1|",
    "pathlib|Path|parts|pa_path_parts|tuple[str, ...]|1|",
    "pathlib|Path|parents|pa_path_parents|list[pathlib.Path]|1|",
    "re|Pattern|pattern|pa_re_pattern_str|str|1|",
    "re|Pattern|flags|pa_re_pattern_flags|int|0|",
    "re|Pattern|groups|pa_re_pattern_groups|int|0|",
    "re|Match|lastindex|pa_re_lastindex|opt_int|0|",
    "re|Match|lastgroup|pa_re_lastgroup|opt_str|1|",
    "collections|deque|maxlen|pa_deque_maxlen|int|0|",
]

# Row: mod|member|rt_sym|param_types(i0=opt int 0)|ret_ty|tail_const
NAT_MODFN: list[str] = [
    "datetime|now|pa_datetime_now||datetime|#0",
    "datetime|today|pa_datetime_now||datetime|#1",
    "re|compile|pa_re_compile|s,i0|re.Pattern|",
    "re|search|pa_re_search_str|s,s,i0|opt_match|#0",
    "re|match|pa_re_search_str|s,s,i0|opt_match|#1",
    "re|fullmatch|pa_re_search_str|s,s,i0|opt_match|#2",
    "re|findall|pa_re_findall_str|s,s,i0|list[str]|",
    "re|finditer|pa_re_finditer_str|s,s,i0|list[re.Match]|",
    "re|sub|pa_re_sub_str|s,s,s,i0,i0|str|",
    "re|subn|pa_re_subn_str|s,s,s,i0,i0|tuple[str, int]|",
    "re|split|pa_re_split_str|s,s,i0,i0|list[str]|",
    "re|escape|pa_re_escape|s|str|",
    "re|purge|pa_re_purge||None|",
    # Register subprocess.run/Popen aliases for from-import; calls dispatch to sp_*.
    "subprocess|run|pa_subprocess_run||subprocess.CompletedProcess|",
    "subprocess|Popen|pa_popen_new||subprocess.Popen|",
]

# "re.Match | None" is the Optional text; method dispatch unwraps the inner class.

def natcls_row_parts(row: str) -> list[str]:
    return mod_row_parts(row)


def natcls_cls_row(mod: str, cls: str) -> str:
    i: int = 0
    while i < len(NAT_CLS):
        p: list[str] = natcls_row_parts(NAT_CLS[i])
        if p[0] == mod and p[1] == cls:
            return NAT_CLS[i]
        i += 1
    return ""


def natcls_ctor_row(mod: str, cls: str) -> str:
    i: int = 0
    while i < len(NAT_CTOR):
        p: list[str] = natcls_row_parts(NAT_CTOR[i])
        if p[0] == mod and p[1] == cls:
            return NAT_CTOR[i]
        i += 1
    return ""


def natcls_meth_row(ci: int, name: str) -> str:
    # datetime falls back to date rows since both share IR type "datetime".
    p: list[str] = natcls_row_parts(NAT_CLS[ci])
    mod: str = p[0]
    cls: str = p[1]
    i: int = 0
    while i < len(NAT_METH):
        r: list[str] = natcls_row_parts(NAT_METH[i])
        if r[0] == mod and r[1] == cls and r[2] == name:
            return NAT_METH[i]
        i += 1
    if mod == "datetime" and cls == "datetime" or mod == "datetime" and cls == "date":
        i = 0
        while i < len(NAT_METH):
            r2: list[str] = natcls_row_parts(NAT_METH[i])
            if r2[0] == mod and r2[2] == name:
                return NAT_METH[i]
            i += 1
    return ""


def natcls_attr_row(ci: int, attr: str) -> str:
    p: list[str] = natcls_row_parts(NAT_CLS[ci])
    mod: str = p[0]
    cls: str = p[1]
    i: int = 0
    while i < len(NAT_ATTR):
        r: list[str] = natcls_row_parts(NAT_ATTR[i])
        if r[0] == mod and r[1] == cls and r[2] == attr:
            return NAT_ATTR[i]
        i += 1
    if mod == "datetime" and (cls in ("datetime", "date")):
        i = 0
        while i < len(NAT_ATTR):
            r2: list[str] = natcls_row_parts(NAT_ATTR[i])
            if r2[0] == mod and r2[2] == attr:
                return NAT_ATTR[i]
            i += 1
    return ""


def natcls_modfn_row(mod: str, member: str) -> str:
    i: int = 0
    while i < len(NAT_MODFN):
        p: list[str] = natcls_row_parts(NAT_MODFN[i])
        if p[0] == mod and p[1] == member:
            return NAT_MODFN[i]
        i += 1
    return ""


def natcls_by_ty(ty: str) -> int:
    i: int = 0
    while i < len(NAT_CLS):
        p: list[str] = natcls_row_parts(NAT_CLS[i])
        if p[2] == ty:
            return i
        i += 1
    return -1


def natcls_strip_opt(ty: str) -> str:
    if len(ty) > 7 and ty.endswith(" | None"):
        return ty[0:len(ty) - 7]
    return ty


def natcls_is_ty(t: str) -> bool:
    i: int = 0
    while i < len(NAT_IR_TYS):
        if NAT_IR_TYS[i] == t:
            return True
        i += 1
    return False


def natcls_is_heap_ty(t: str) -> bool:
    # All native module class instances are RC heap objects.
    if natcls_is_ty(t):
        return True
    return False


def natcls_ir_ty(mod: str, cls: str) -> str:
    row: str = natcls_cls_row(mod, cls)
    if row == "":
        return ""
    return natcls_row_parts(row)[2]


def natcls_ty_class(ty: str) -> list[str]:
    base: str = natcls_strip_opt(ty)
    i: int = 0
    while i < len(NAT_CLS):
        p: list[str] = natcls_row_parts(NAT_CLS[i])
        if p[2] == base:
            return [p[0], p[1]]
        i += 1
    return []


def natcls_imp_cls_add(imports_ctx: PyImportContext, bind: str, mod: str, cls: str, ty: str) -> None:
    mod_glob_add(imports_ctx, bind, mod, cls, NATIVE_CLASS, ty)


def natcls_imp_cls_find(imports_ctx: PyImportContext, bind: str) -> PySymbolBinding:
    binding: PySymbolBinding = py_lookup(imports_ctx, bind)
    if binding.kind == NATIVE_CLASS:
        return binding
    return PY_UNBOUND


def natcls_imp_fn_add(imports_ctx: PyImportContext, bind: str, mod: str, member: str, ty: str) -> None:
    mod_glob_add(imports_ctx, bind, mod, member, NATIVE_FACTORY, ty)


def natcls_imp_fn_find(imports_ctx: PyImportContext, bind: str) -> PySymbolBinding:
    binding: PySymbolBinding = py_lookup(imports_ctx, bind)
    if binding.kind == NATIVE_FACTORY:
        return binding
    return PY_UNBOUND


def natcls_scan_from(imports_ctx: PyImportContext, mod: str, member: str, bind: str) -> bool:
    # Register from-import native class constructors, functions, and collections factories.
    if coll_is_member(mod, member):
        coll_imp_add(imports_ctx, bind, member)
        return True
    row: str = natcls_ctor_row(mod, member)
    if row != "":
        p: list[str] = natcls_row_parts(row)
        natcls_imp_cls_add(imports_ctx, bind, mod, member, p[6])
        return True
    frow: str = natcls_modfn_row(mod, member)
    if frow != "":
        fp: list[str] = natcls_row_parts(frow)
        natcls_imp_fn_add(imports_ctx, bind, mod, member, natcls_modfn_ty_text(fp))
        return True
    return False


def natcls_pathval_fn(m: IrMod) -> int:
    # Synthesize zero-capture wrapper when pathlib.Path is used as a value;
    # coerces arg via pa_any_path_str and returns unknown.
    nm: str = "__pa_natval_pathlib_Path"
    i: int = 0
    while i < len(m.vt_wrappers):
        if m.vt_wrappers[i].label == nm:
            return m.vt_wrappers[i].idx
        i += 1
    idx: int = ft_wrap_fidx(m)
    wf: IrFn = IrFn(idx, nm, "unknown")
    m.vt_wrappers.append(wf)
    fn_new_block(wf, "entry")
    fn_switch(wf, 0)
    wf.fn_mark = fn_alloc(wf)
    s: int = fn_slot_new(wf, "unknown")
    wf.slot_names[s] = "arg"
    wf.params.append(s)
    wf.param_ty.append("unknown")
    emit_param_prolog(m, wf)
    a: int = e_load_slot(m, wf, s, "unknown")
    sv: int = e_call_rt(m, wf, "pa_any_path_str", IR_STR, [a])
    pv: int = e_call_rt(m, wf, "pa_path_new", "pathlib.Path", [sv])
    res: int = e_mov(m, wf, pv, "unknown")
    rc_temp_push_unknown(m, wf, res)
    rc_inc_unknown(m, wf, res)
    if wf.rc_pushes > 0 and wf.fn_mark >= 0:
        rc_cleanup(m, wf, wf.fn_mark)
        wf.fn_mark_used = 1
    release_heap_slots(m, wf)
    e_return(m, wf, res)
    if wf.fn_mark_used == 1:
        insert_fn_mark(wf, m.cur_line)
    return idx


def natcls_value_gen(m: IrMod, f: IrFn, nm: str) -> int:
    # Only pathlib.Path supports value-position constructor wrappers; others return -1.
    binding: PySymbolBinding = natcls_imp_cls_find(m.imports, nm)
    if binding.kind != NATIVE_CLASS:
        return -1
    mod: str = binding.mod
    cls: str = binding.member
    if mod != "pathlib" or cls != "Path":
        return -1
    row: str = natcls_ctor_row(mod, cls)
    if row == "":
        return -1
    fty: str = natcls_row_parts(row)[6]
    wi: int = natcls_pathval_fn(m)
    return e_func_addr(m, f, wi, fty)


def natcls_ty_text_of(kind: str) -> str:
    # Param codes use single letters (i/s/o/b/p) for methods/funcs and full names for ctors.
    k: str = kind
    if len(k) > 0 and (k[len(k) - 1] == "?" or k[len(k) - 1] == "0"):
        k = k[0:len(k) - 1]
    if k == "i" or k == "int":
        return IR_INT
    if k == "s" or k == "str":
        return IR_STR
    if k == "b" or k == "bytes":
        return "bytes"
    if k == "f" or k == "float":
        return IR_FLOAT
    if k == "p":
        return "pathlib.Path"
    if k == "o":
        return "unknown"
    return ""


def natcls_modfn_ty_text(p: list[str]) -> str:
    # Format from-import native function type string ("=?" marks defaulted params).
    kinds: list[str] = mod_csv(p[3])
    s: str = "func("
    i: int = 0
    while i < len(kinds):
        if i > 0:
            s += ", "
        s += natcls_ty_text_of(kinds[i])
        if len(kinds[i]) > 0 and (kinds[i][len(kinds[i]) - 1] == "?" or kinds[i][len(kinds[i]) - 1] == "0"):
            s += "=?"
        i += 1
    s += ") -> "
    s += natcls_ret_text(p[4])
    return s


def natcls_pos_of_kw(n: Node, name: str) -> int:
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl == "keyword " + name + ":":
            return ig
        ig += 1
    return -1


def natcls_kw_count(n: Node) -> int:
    c: int = 0
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl.startswith("keyword ") and gl != "args:":
            c += 1
        ig += 1
    return c


def natcls_push_ret(m: IrMod, f: IrFn, v: int, ret: str) -> None:
    # New heap results use push_temp (slot writes retain separately).
    if is_heap(m.imports, ret) == 1:
        rc_temp_push_borrowed(m, f, v)


def natcls_gen_arg(m: IrMod, f: IrFn, env: Env, an: Node, kind: str) -> int:
    # Evaluate and coerce one arg; kindspec "o" passes unknown domain through.
    k: str = kind
    while len(k) > 0 and (k[len(k) - 1] == "?" or k[len(k) - 1] == "0"):
        k = k[0:len(k) - 1]
    aty: str = expr_type(m, env, an)
    av: int = gen_expr(m, f, env, an)
    if k == "o":
        return av
    if k == "p":
        return natcls_path_arg_v(m, f, av, aty)
    if k == "b":
        return coerce(m, f, av, aty, "bytes")
    return coerce(m, f, av, aty, natcls_ty_text_of(kind))


def natcls_path_arg_v(m: IrMod, f: IrFn, av: int, aty: str) -> int:
    # Path args: str as-is, Path via pa_path_str, unknown/other via pa_any_path_str.
    if aty == IR_STR:
        return av
    if aty == "pathlib.Path":
        s: int = e_call_rt(m, f, "pa_path_str", IR_STR, [av])
        rc_temp_push_borrowed(m, f, s)
        return s
    # Non-str/Path static types still probe via pa_any_path_str to raise runtime TypeError.
    s2: int = e_call_rt(m, f, "pa_any_path_str", IR_STR, [av])
    rc_temp_push_borrowed(m, f, s2)
    return s2


def natcls_gen_path_arg(m: IrMod, f: IrFn, env: Env, an: Node) -> int:
    av: int = gen_expr(m, f, env, an)
    return natcls_path_arg_v(m, f, av, expr_type(m, env, an))


def natcls_mul_add(m: IrMod, f: IrFn, a: int, k: int, b: int) -> int:
    mv: int = e_bin_ty(m, f, "mul", IR_INT, a, e_const_int(m, f, k))
    return e_bin_ty(m, f, "add", IR_INT, mv, b)


def natcls_ctor_gen(m: IrMod, f: IrFn, env: Env, n: Node, mod: str, cls: str) -> int:
    row: str = natcls_ctor_row(mod, cls)
    if row == "":
        unsup("native module class construction " + mod + "." + cls + " not modeled")
        return -1
    p: list[str] = natcls_row_parts(row)
    sym: str = p[2]
    kind: int = int(p[3])
    ret: str = natcls_ir_ty(mod, cls)
    args: list[Node] = maybe_grp(n, "args:")
    if m.policy.call_binding and mod == "datetime" and cls in ("date", "datetime"):
        return datetime_construct(m, f, env, n, cls)
    if kind == 2:
        return natcls_ctor_deque(m, f, env, n, sym, ret)
    if kind == 1:
        return natcls_ctor_timedelta(m, f, env, n, sym, ret)
    if kind == 3:
        return natcls_ctor_datetime(m, f, env, n, sym, ret)
    if natcls_kw_count(n) != 0:
        unsup(mod + "." + cls + "() takes no keyword arguments")
    ptys: list[str] = mod_csv(p[4])
    defs: list[str] = mod_csv(p[5])
    if len(args) > len(ptys):
        unsup(mod + "." + cls + "() too many arguments")
    argv: list[int] = []
    if mod == "random" and cls == "Random":
        if not args:
            sym = "pa_random_new_auto"
        else:
            argv.append(natcls_gen_arg(m, f, env, args[0], ptys[0]))
        rng: int = e_call_rt(m, f, sym, ret, argv)
        natcls_push_ret(m, f, rng, ret)
        return rng
    i: int = 0
    while i < len(args):
        argv.append(natcls_gen_arg(m, f, env, args[i], ptys[i]))
        i += 1
    while i < len(ptys):
        denc: str = ""
        if i < len(defs):
            denc = defs[i]
        if denc == "" or denc[0:1] != "i":
            unsup(mod + "." + cls + "() too few arguments")
        argv.append(e_const_int(m, f, int(denc[1:len(denc)])))
        i += 1
    v: int = e_call_rt(m, f, sym, ret, argv)
    natcls_push_ret(m, f, v, ret)
    return v


def datetime_values(m: IrMod, f: IrFn, env: Env, n: Node, limit: int, replace: bool) -> list[int]:
    # -1 is an unused compiler value id, never a user field value.
    names: list[str] = ["year", "month", "day", "hour", "minute", "second", "microsecond"]
    values: list[int] = [-1, -1, -1, -1, -1, -1, -1]
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > limit:
        unsup("datetime constructor: too many arguments")
    if replace and args:
        unsup("datetime.replace() takes keyword arguments only")
    for i in range(len(args)):
        values[i] = natcls_gen_arg(m, f, env, args[i], "i")
    for g in n.groups:
        if g.label.startswith("keyword "):
            name: str = g.label[8:len(g.label) - 1]
            index: int = idx_in_list(name, names)
            if index < 0 or index >= limit or len(g.kids) != 1:
                unsup("invalid datetime keyword " + name)
            if values[index] >= 0:
                unsup("multiple values for datetime field " + name)
            values[index] = natcls_gen_arg(m, f, env, g.kids[0], "i")
    if not replace and (values[0] < 0 or values[1] < 0 or values[2] < 0):
        unsup("datetime constructor requires year, month, day")
    return values


def datetime_vector(m: IrMod, f: IrFn, values: list[int], replace: bool) -> int:
    # The mask preserves omitted fields without reserving a numeric sentinel.
    size: int = e_const_int(m, f, 8 if replace else 7)
    zero: int = e_const_int(m, f, 0)
    fields: int = e_call_rt(m, f, "pa_list_new", "list[int]", [size, zero])
    rc_temp_push_borrowed(m, f, fields)
    mask: int = 0
    for i in range(7):
        value: int = values[i]
        if value < 0:
            value = zero
        else:
            mask = mask | (1 << i)
        e_call_rt_void(m, f, "pa_list_append", [fields, value, zero])
    if replace:
        e_call_rt_void(m, f, "pa_list_append", [fields, e_const_int(m, f, mask), zero])
    return fields


def datetime_construct(m: IrMod, f: IrFn, env: Env, n: Node, cls: str) -> int:
    vals: list[int] = datetime_values(m, f, env, n, 3 if cls == "date" else 7, False)
    result: int = -1
    if cls == "date":
        result = e_call_rt(m, f, "pa_date_new", "datetime", vals[0:3])
    elif vals[6] >= 0:
        fields: int = datetime_vector(m, f, vals, False)
        result = e_call_rt(m, f, "pa_datetime_new_fields", "datetime", [fields])
    else:
        for i in range(3, 6):
            if vals[i] < 0:
                vals[i] = e_const_int(m, f, 0)
        result = e_call_rt(m, f, "pa_datetime_new", "datetime", vals[0:6])
    natcls_push_ret(m, f, result, "datetime")
    return result


def natcls_ctor_datetime(m: IrMod, f: IrFn, env: Env, n: Node, sym: str, ret: str) -> int:
    # Preserve the locked seed constructor order for canonical serialization.
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 3 and len(args) != 6:
        unsup("datetime.datetime() needs 3 or 6 arguments")
    if natcls_kw_count(n) != 0:
        unsup("datetime.datetime() takes no keyword arguments")
    argv: list[int] = []
    i: int = 0
    while i < 3:
        aty: str = expr_type(m, env, args[i])
        av: int = gen_expr(m, f, env, args[i])
        argv.append(coerce(m, f, av, aty, IR_INT))
        i += 1
    argv.append(e_const_int(m, f, 0))
    argv.append(e_const_int(m, f, 0))
    argv.append(e_const_int(m, f, 0))
    if len(args) == 6:
        while i < 6:
            aty2: str = expr_type(m, env, args[i])
            av2: int = gen_expr(m, f, env, args[i])
            argv[i] = coerce(m, f, av2, aty2, IR_INT)
            i += 1
    v: int = e_call_rt(m, f, sym, ret, argv)
    natcls_push_ret(m, f, v, ret)
    return v


def natcls_ctor_timedelta(m: IrMod, f: IrFn, env: Env, n: Node, sym: str, ret: str) -> int:
    # Emit 7 unit defaults (0), apply positional/keyword overrides, then normalize days/micros/secs.
    vals: list[int] = []
    i: int = 0
    while i < 7:
        vals.append(e_const_int(m, f, 0))
        i += 1
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 7:
        unsup("datetime.timedelta() too many arguments")
    i = 0
    while i < len(args):
        aty: str = expr_type(m, env, args[i])
        av: int = gen_expr(m, f, env, args[i])
        vals[i] = coerce(m, f, av, aty, IR_INT)
        i += 1
    names: list[str] = ["days", "seconds", "microseconds", "milliseconds",
                       "minutes", "hours", "weeks"]
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl.startswith("keyword ") and gl != "args:":
            kn: str = gl[8:len(gl) - 1]
            kx: int = -1
            for j, item in enumerate(names):
                if item == kn:
                    kx = j
            if kx < 0:
                unsup("datetime.timedelta() keyword " + kn)
            kvn: list[Node] = n.groups[ig].kids
            if len(kvn) != 1:
                unsup("datetime.timedelta() keyword form")
            kat: str = expr_type(m, env, kvn[0])
            kav: int = gen_expr(m, f, env, kvn[0])
            vals[kx] = coerce(m, f, kav, kat, IR_INT)
        ig += 1
    days: int = natcls_mul_add(m, f, vals[6], 7, vals[0])
    micros: int = natcls_mul_add(m, f, vals[3], 1000, vals[2])
    secs_inner: int = natcls_mul_add(m, f, vals[4], 60, vals[1])
    secs: int = natcls_mul_add(m, f, vals[5], 3600, secs_inner)
    v: int = e_call_rt(m, f, sym, ret, [days, secs, micros])
    natcls_push_ret(m, f, v, ret)
    return v


def natcls_ctor_deque(m: IrMod, f: IrFn, env: Env, n: Node, sym: str, ret: str) -> int:
    # Emit maxlen default, apply keyword/2nd-arg override, then eval iterable (str->list).
    # Omitted maxlen uses INT64_MIN sentinel to distinguish from explicit maxlen=0.
    maxlen: int = e_const_int(m, f, 0 - 9223372036854775807 - 1)
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl.startswith("keyword ") and gl != "args:":
            kn2: str = gl[8:len(gl) - 1]
            if kn2 != "maxlen":
                unsup("collections.deque() keyword " + kn2)
            kvn2: list[Node] = n.groups[ig].kids
            if len(kvn2) != 1:
                unsup("collections.deque() keyword form")
            kat2: str = expr_type(m, env, kvn2[0])
            kav2: int = gen_expr(m, f, env, kvn2[0])
            # Explicit maxlen: non-negative const directly, else normalized to -1 via it_maxlen_check.
            maxlen = it_maxlen_check(m, f, coerce(m, f, kav2, kat2, IR_INT), kvn2[0])
        ig += 1
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 2:
        unsup("collections.deque() too many arguments")
    if len(args) == 2:
        a1ty: str = expr_type(m, env, args[1])
        a1v: int = gen_expr(m, f, env, args[1])
        maxlen = it_maxlen_check(m, f, coerce(m, f, a1v, a1ty, IR_INT), args[1])
    if not args:
        v0: int = e_call_rt(m, f, "pa_deque_new", ret, [maxlen])
        natcls_push_ret(m, f, v0, ret)
        return v0
    ity: str = expr_type(m, env, args[0])
    items: int = gen_expr(m, f, env, args[0])
    if ty_is_list_ty(ity) == 0:
        conv: str = "pa_any_iter_list"
        cty: str = "list[unknown]"
        if ity == IR_STR:
            conv = "pa_str_to_list"
            cty = "list[str]"
        elif ity == "bytes":
            conv = "pa_bytes_to_list"
            cty = "list[int]"
        elif ty_is_range_ty(ity):
            conv = "pa_range_to_list"
            cty = "list[int]"
        elif ty_is_dict_ty(ity) or ty_is_set_ty(ity):
            conv = "pa_dict_keys"
            et0: str = seq_elem_ty_l(m.imports, ity)
            cty = "list[" + (et0 if et0 != "" else "unknown") + "]"
        elif ity != "unknown" and ty_is_tuple_ty(ity) == 0 and generator_elem_ty(ity) == "":
            unsup("collections.deque() iterable type " + ity)
        items = e_call_rt(m, f, conv, cty, [items])
        rc_temp_push(m, f, items)
    v1: int = e_call_rt(m, f, "pa_deque_from_list", ret, [items, maxlen])
    natcls_push_ret(m, f, v1, ret)
    return v1


def natcls_modfn_gen(m: IrMod, f: IrFn, env: Env, n: Node, mod: str, member: str) -> int:
    row: str = natcls_modfn_row(mod, member)
    if row == "":
        unsup("native module function " + mod + "." + member + " not modeled")
    p: list[str] = natcls_row_parts(row)
    sym: str = p[2]
    kinds: list[str] = mod_csv(p[3])
    ret: str = natcls_ret_text(p[4])
    args: list[Node] = re_mod_args(n, mod, member)
    if len(args) > len(kinds):
        unsup(mod + "." + member + "() too many arguments")
    argv: list[int] = []
    i: int = 0
    while i < len(args):
        argv.append(natcls_gen_arg(m, f, env, args[i], kinds[i]))
        i += 1
    while i < len(kinds):
        k: str = kinds[i]
        if len(k) > 1 and k[len(k) - 1] == "0":
            argv.append(e_const_int(m, f, 0))
        else:
            unsup(mod + "." + member + "() too few arguments")
        i += 1
    if len(p[5]) > 1 and p[5][0:1] == "#":
        argv.append(e_const_int(m, f, int(p[5][1:len(p[5])])))
    if mod == "re" and member == "findall" and re_lit_group_count(args[0]) >= 2:
        sym = "pa_re_findall_groups_str"
        ret = re_findall_ret_ty(m, env, n)
    v: int = e_call_rt(m, f, sym, ret, argv)
    natcls_push_ret(m, f, v, ret)
    return v


def natcls_modfn_ret_ty(m: IrMod, env: Env, n: Node, mod: str, member: str) -> str:
    if mod == "re" and member == "findall":
        return re_findall_ret_ty(m, env, n)
    row: str = natcls_modfn_row(mod, member)
    if row == "":
        return ""
    return natcls_ret_text(natcls_row_parts(row)[4])


def natcls_modfn_from_attr(imports_ctx: PyImportContext, fn0: Node) -> int:
    # Return 0 none, 1 native class ctor, 2 native module function.
    if not is_attribute_expr(fn0):
        return 0
    mod: str = mod_node_module(imports_ctx, fn0.kids[0])
    if mod == "":
        return 0
    nm: str = fn0.head[11:len(fn0.head) - 1]
    if sp_is_member(mod, nm):
        return 4
    if natcls_ctor_row(mod, nm) != "":
        return 1
    if natcls_modfn_row(mod, nm) != "":
        return 2
    # collections factory returning dict (not a native class).
    if coll_is_member(mod, nm):
        return 3
    return 0


def natcls_meth_gen(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, recv_ty: str, attr: str) -> int:
    base: str = natcls_strip_opt(recv_ty)
    ci: int = natcls_by_ty(base)
    if ci < 0:
        unsup("native module class method " + attr + " not modeled")
        return -1
    if base == SP_POPEN_TY:
        return sp_popen_meth(m, f, env, n, fn0, attr)
    cls: str = natcls_row_parts(NAT_CLS[ci])[1]
    if base == "collections.deque":
        return dq_meth_gen(m, f, env, n, fn0, attr)
    if base == "random.Random":
        return rnd_meth_gen(m, f, env, n, fn0, attr)
    if base == "datetime" and attr == "replace":
        return natcls_meth_dt_replace(m, f, env, n, fn0)
    if cls == "Path":
        if attr == "read_text":
            return natcls_path_read_text(m, f, env, n, fn0)
        if attr == "write_text":
            return natcls_path_write_text(m, f, env, n, fn0)
        if attr == "mkdir":
            return natcls_path_mkdir(m, f, env, n, fn0)
        if attr in ("unlink", "rmdir"):
            return natcls_path_remove(m, f, env, n, fn0, attr)
        if attr == "joinpath":
            return natcls_path_joinpath(m, f, env, n, fn0)
    if cls == "Pattern":
        if attr in ("search", "match", "fullmatch"):
            mode: int = 0
            if attr == "match":
                mode = 1
            if attr == "fullmatch":
                mode = 2
            return natcls_pat_search(m, f, env, n, fn0, attr, mode)
        if attr in ("sub", "subn"):
            return natcls_pat_sub(m, f, env, n, fn0, attr)
        if attr == "split":
            return natcls_pat_split(m, f, env, n, fn0)
        if attr == "findall" and m.policy.call_binding:
            return natcls_pat_findall(m, f, env, n, fn0)
    if cls == "Match":
        if attr == "group":
            return natcls_match_group(m, f, env, n, fn0)
    if cls == "Path" and attr == "touch":
        # Path.touch discards pa_path_touch int result and returns const_none().
        if len(maybe_grp(n, "args:")) != 0 or natcls_kw_count(n) != 0:
            unsup("Path.touch() takes no arguments")
        recv_t: int = gen_expr(m, f, env, fn0.kids[0])
        e_call_rt(m, f, "pa_path_touch", IR_INT, [recv_t])
        return e_const_none(m, f)
    row: str = natcls_meth_row(ci, attr)
    if row == "":
        unsup("native module class " + base + " has no method " + attr)
        return -1
    p: list[str] = natcls_row_parts(row)
    sym: str = p[3]
    kinds: list[str] = mod_csv(p[4])
    ret: str = p[5]
    push: int = int(p[6])
    if natcls_kw_count(n) != 0:
        unsup(base + "." + attr + "() keyword arguments not modeled")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > len(kinds):
        unsup(base + "." + attr + "() too many arguments")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    argv: list[int] = [recv]
    i: int = 0
    while i < len(args):
        argv.append(natcls_gen_arg(m, f, env, args[i], kinds[i]))
        i += 1
    while i < len(kinds):
        k: str = kinds[i]
        if len(k) > 1 and k[len(k) - 1] == "?":
            argv.append(e_const_int(m, f, 0))
        else:
            unsup(base + "." + attr + "() too few arguments")
        i += 1
    if len(p[7]) > 1 and p[7][0:1] == "#":
        argv.append(e_const_int(m, f, int(p[7][1:len(p[7])])))
    v: int = e_call_rt(m, f, sym, ret, argv)
    if push == 1 and is_heap(m.imports, ret) == 1:
        rc_temp_push_borrowed(m, f, v)
    return v


def natcls_meth_ret_ty(m: IrMod, env: Env, n: Node, recv_ty: str, attr: str) -> str:
    base: str = natcls_strip_opt(recv_ty)
    ci: int = natcls_by_ty(base)
    if ci < 0:
        return ""
    if base == SP_POPEN_TY:
        return sp_popen_meth_ret(attr)
    cls: str = natcls_row_parts(NAT_CLS[ci])[1]
    if base == "collections.deque":
        return dq_meth_ret(attr)
    if base == "random.Random":
        return rnd_meth_ret_ty(m, env, n, attr)
    if base == "datetime" and attr == "replace":
        return "datetime"
    if cls == "Path":
        if attr == "read_text":
            return IR_STR
        if attr == "write_text":
            return IR_INT
        if attr in ("mkdir", "unlink", "rmdir"):
            return IR_NONE
        if attr == "joinpath":
            return "pathlib.Path"
    if cls == "Pattern":
        if attr in ("search", "match", "fullmatch"):
            return "re.Match | None"
        if attr == "sub":
            return IR_STR
        if attr == "subn":
            return "tuple[str, int]"
        if attr == "split":
            return "list[str]"
    if cls == "Match" and attr == "group":
        return IR_STR
    row: str = natcls_meth_row(ci, attr)
    if row == "":
        return ""
    return natcls_row_parts(row)[5]


def re_pat_findall_ret_ty(m: IrMod, recv: Node) -> str:
    ng: int = re_pat_groups_of_receiver(m, recv)
    if ng >= 2:
        return re_tuple_list_ty(ng)
    if ng == 0 or ng == 1:
        return "list[str]"
    return "list[unknown]"


def natcls_pat_findall(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    if natcls_kw_count(n) != 0:
        unsup("re.Pattern.findall() keyword arguments not modeled")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("re.Pattern.findall() needs 1 argument")
    recv_node: Node = fn0.kids[0]
    recv: int = gen_expr(m, f, env, recv_node)
    aty: str = expr_type(m, env, args[0])
    av: int = gen_expr(m, f, env, args[0])
    av = coerce(m, f, av, aty, IR_STR)
    ng: int = re_pat_groups_of_receiver(m, recv_node)
    if ng >= 2:
        # Reuse the string-pattern groups path with the compiled pattern's text/flags.
        pstr: int = e_call_rt(m, f, "pa_re_pattern_str", IR_STR, [recv])
        rc_temp_push_borrowed(m, f, pstr)
        flags: int = e_call_rt(m, f, "pa_re_pattern_flags", IR_INT, [recv])
        retg: str = re_tuple_list_ty(ng)
        vg: int = e_call_rt(m, f, "pa_re_findall_groups_str", retg, [pstr, av, flags])
        if is_heap(m.imports, retg) == 1:
            rc_temp_push_borrowed(m, f, vg)
        return vg
    rt0: str = "list[str]"
    if ng != 0 and ng != 1:
        rt0 = "list[unknown]"
    v0: int = e_call_rt(m, f, "pa_re_findall", rt0, [recv, av])
    if is_heap(m.imports, rt0) == 1:
        rc_temp_push_borrowed(m, f, v0)
    return v0


def natcls_meth_ret_ty_call(m: IrMod, env: Env, n: Node, recv_ty: str, attr: str) -> str:
    # Arity-sensitive return type: re.Match.group(1, 2, ...) returns tuple[str, ...].
    base: str = natcls_strip_opt(recv_ty)
    if base == "re.Match" and attr == "group":
        ga: list[Node] = maybe_grp(n, "args:")
        if len(ga) > 1:
            return "tuple[" + IR_STR + ", ...]"
    if base == "re.Pattern" and attr == "findall" and m.policy.call_binding:
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1 and is_attribute_expr(fk[0]) and len(fk[0].kids) == 1:
            return re_pat_findall_ret_ty(m, fk[0].kids[0])
    return natcls_meth_ret_ty(m, env, n, recv_ty, attr)


def natcls_sub_cb_param_scan(m: IrMod, stmts: list[Node]) -> None:
    # Only propagate to callbacks when the receiver is a module-level name
    # bound directly to a compiled regex. A foreign .sub method is not evidence.
    patterns: list[str] = []
    for stmt in stmts:
        if stmt.kind == "FUNCDEF" or stmt.kind == "CLASSDEF":
            continue
        if stmt.kind == "LABELED" and stmt.head == "Assign":
            lhs: list[Node] = maybe_grp(stmt, "target:")
            rhs: list[Node] = maybe_grp(stmt, "value:")
            if len(lhs) == 1 and lhs[0].head[0:5] == "Name(" and len(rhs) == 1:
                nm: str = head_args(lhs[0].head)
                prev: int = idx_in_list(nm, patterns)
                if prev >= 0:
                    patterns.pop(prev)
                if rhs[0].kind == "CALL":
                    fn: list[Node] = maybe_grp(rhs[0], "func:")
                    if len(fn) == 1 and fn[0].head == "Attribute(.compile)" and len(fn[0].kids) == 1:
                        if fn[0].kids[0].head == "Name(re)":
                            patterns.append(nm)
        natcls_sub_cb_param_node(m, stmt, patterns)

def natcls_sub_cb_param_node(m: IrMod, n: Node, patterns: list[str]) -> None:
    if n.kind == "CALL" or (n.kind == "LABELED" and n.head == "Call" and desugar_call_ok(n)):
        natcls_sub_cb_param_call(m, n, patterns)
    i: int = 0
    while i < len(n.kids):
        natcls_sub_cb_param_node(m, n.kids[i], patterns)
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            natcls_sub_cb_param_node(m, gk[ii], patterns)
            ii += 1
        j += 1


def natcls_sub_cb_param_call(m: IrMod, n: Node, patterns: list[str]) -> None:
    # Match pattern.sub(cb, ...) where cb is a defined function name.
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return
    fn0: Node = fk[0]
    if not is_attribute_expr(fn0):
        return
    if fn0.head[11:len(fn0.head) - 1] != "sub":
        return
    if len(fn0.kids) != 1 or fn0.kids[0].head[0:5] != "Name(":
        return
    if idx_in_list(head_args(fn0.kids[0].head), patterns) < 0:
        return
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1:
        return
    cb: Node = args[0]
    if not is_name_expr(cb):
        return
    fi: int = fn_find(m, head_args(cb.head))
    if fi <= 0 or fi > len(m.fn_info):
        return
    pt: list[str] = m.fn_info[fi - 1].params
    if len(pt) != 1:
        return
    if pt[0] != "" and pt[0] != "unknown":
        return
    pt[0] = "re.Match"


def natcls_attr_gen(m: IrMod, f: IrFn, env: Env, n: Node, ci: int, attr: str) -> int:
    row: str = natcls_attr_row(ci, attr)
    if row == "":
        unsup("native module class attribute " + attr + " not modeled")
        return -1
    p: list[str] = natcls_row_parts(row)
    recv: int = gen_expr(m, f, env, n.kids[0])
    argv: list[int] = [recv]
    if len(p[6]) > 1 and p[6][0:1] == "#":
        argv.append(e_const_int(m, f, int(p[6][1:len(p[6])])))
    ret: str = natcls_ret_text(p[4])
    v: int = e_call_rt(m, f, p[3], ret, argv)
    if int(p[5]) == 1 and is_heap(m.imports, ret) == 1:
        rc_temp_push_borrowed(m, f, v)
    return v


def natcls_attr_ty(recv_ty: str, attr: str) -> str:
    base: str = natcls_strip_opt(recv_ty)
    ci: int = natcls_by_ty(base)
    if ci < 0:
        return ""
    row: str = natcls_attr_row(ci, attr)
    if row == "":
        return ""
    return natcls_ret_text(natcls_row_parts(row)[4])


def natcls_meth_dt_replace(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    if m.policy.call_binding:
        base: int = eval_before_effect(m, f, env, fn0.kids[0], n)
        vals: list[int] = datetime_values(m, f, env, n, 7, True)
        vector: int = datetime_vector(m, f, vals, True)
        result: int = e_call_rt(m, f, "pa_datetime_replace", "datetime", [base, vector])
        rc_temp_push_borrowed(m, f, result)
        return result
    # Legacy canonical IR uses six slots with -1 sentinels.
    args: list[Node] = maybe_grp(n, "args:")
    if args:
        unsup("datetime.replace() takes keyword arguments only")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    six: int = e_const_int(m, f, 6)
    zero: int = e_const_int(m, f, 0)
    fields: int = e_call_rt(m, f, "pa_list_new", "list[unknown]", [six, zero])
    rc_temp_push_borrowed(m, f, fields)
    neg1: int = e_const_int(m, f, -1)
    i: int = 0
    while i < 6:
        z2: int = e_const_int(m, f, 0)
        e_call_rt_void(m, f, "pa_list_append", [fields, neg1, z2])
        i += 1
    names: list[str] = ["year", "month", "day", "hour", "minute", "second"]
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl.startswith("keyword ") and gl != "args:":
            kn: str = gl[8:len(gl) - 1]
            idx: int = -1
            for j, item in enumerate(names):
                if item == kn:
                    idx = j
            if idx < 0:
                unsup("datetime.replace() keyword " + kn)
            kvn: list[Node] = n.groups[ig].kids
            if len(kvn) != 1:
                unsup("datetime.replace() keyword form")
            kat: str = expr_type(m, env, kvn[0])
            kav: int = gen_expr(m, f, env, kvn[0])
            kav = coerce(m, f, kav, kat, IR_INT)
            iv: int = e_const_int(m, f, idx)
            zv: int = e_const_int(m, f, 0)
            e_call_rt_void(m, f, "pa_list_set", [fields, iv, kav, zv])
        ig += 1
    v: int = e_call_rt(m, f, "pa_datetime_replace", "datetime", [recv, fields])
    rc_temp_push_borrowed(m, f, v)
    return v

def natcls_path_read_text(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if args:
        unsup("Path.read_text() takes keyword arguments only")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    enc: int = e_const_int(m, f, 0)
    errs: int = e_const_int(m, f, 0)
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl.startswith("keyword ") and gl != "args:":
            kn: str = gl[8:len(gl) - 1]
            if kn not in ("encoding", "errors"):
                unsup("Path.read_text() keyword " + kn)
            kvn: list[Node] = n.groups[ig].kids
            if len(kvn) != 1:
                unsup("Path.read_text() keyword form")
            kvt: str = expr_type(m, env, kvn[0])
            if kvt == IR_NONE:
                gen_expr(m, f, env, kvn[0])
            else:
                kvv: int = gen_expr(m, f, env, kvn[0])
                kvv = coerce(m, f, kvv, kvt, IR_STR)
                if kn == "encoding":
                    enc = kvv
                else:
                    errs = kvv
        ig += 1
    v: int = e_call_rt(m, f, "pa_path_read_text", IR_STR, [recv, enc, errs])
    rc_temp_push_borrowed(m, f, v)
    return v


def natcls_path_write_text(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("Path.write_text() needs 1 positional argument")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    aty: str = expr_type(m, env, args[0])
    av: int = gen_expr(m, f, env, args[0])
    av = coerce(m, f, av, aty, IR_STR)
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl.startswith("keyword ") and gl != "args:":
            kvn: list[Node] = n.groups[ig].kids
            if len(kvn) != 1:
                unsup("Path.write_text() keyword form")
            gen_expr(m, f, env, kvn[0])
        ig += 1
    return e_call_rt(m, f, "pa_path_write_text", IR_INT, [recv, av])


def natcls_path_mkdir(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    # Emit mode/parents/exist_ok defaults (0777, 0, 0) in param order before kwargs.
    args: list[Node] = maybe_grp(n, "args:")
    if args:
        unsup("Path.mkdir() takes keyword arguments only")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    mode: int = e_const_int(m, f, 511)
    parents: int = e_const_int(m, f, 0)
    exist_ok: int = e_const_int(m, f, 0)
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl.startswith("keyword ") and gl != "args:":
            kn: str = gl[8:len(gl) - 1]
            kvn: list[Node] = n.groups[ig].kids
            if len(kvn) != 1:
                unsup("Path.mkdir() keyword form")
            kat: str = expr_type(m, env, kvn[0])
            kav: int = gen_expr(m, f, env, kvn[0])
            if kn == "mode":
                mode = coerce(m, f, kav, kat, IR_INT)
            elif kn == "parents":
                parents = coerce(m, f, kav, kat, IR_BOOL)
            elif kn == "exist_ok":
                exist_ok = coerce(m, f, kav, kat, IR_BOOL)
            else:
                unsup("Path.mkdir() keyword " + kn)
        ig += 1
    e_call_rt_void(m, f, "pa_path_mkdir", [recv, mode, parents, exist_ok])
    return e_const_none(m, f)


def natcls_path_remove(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # unlink/rmdir convert Path via pa_path_str and reuse os.remove/os.rmdir.
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 0 or natcls_kw_count(n) != 0:
        unsup("Path." + attr + "() takes no arguments")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    s: int = e_call_rt(m, f, "pa_path_str", IR_STR, [recv])
    rc_temp_push_borrowed(m, f, s)
    if attr == "unlink":
        e_call_rt_void(m, f, "pa_os_remove", [s])
    else:
        e_call_rt_void(m, f, "pa_os_rmdir", [s])
    return e_const_none(m, f)


def natcls_path_joinpath(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    # Chain pa_path_join per arg; 0 args returns receiver without copying.
    if natcls_kw_count(n) != 0:
        unsup("Path.joinpath() takes no keyword arguments")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    args: list[Node] = maybe_grp(n, "args:")
    cur: int = recv
    copy: int = -1
    i: int = 0
    while i < len(args):
        s: int = natcls_gen_path_arg(m, f, env, args[i])
        cur = e_call_rt(m, f, "pa_path_join", "pathlib.Path", [cur, s])
        rc_temp_push_borrowed(m, f, cur)
        copy = cur
        i += 1
    if copy < 0:
        return recv
    return copy


def natcls_pat_search(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str, mode: int) -> int:
    if natcls_kw_count(n) != 0:
        unsup("re.Pattern." + attr + "() takes no keyword arguments")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("re.Pattern." + attr + "() needs 1 argument")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    aty: str = expr_type(m, env, args[0])
    av: int = gen_expr(m, f, env, args[0])
    av = coerce(m, f, av, aty, IR_STR)
    mv: int = e_const_int(m, f, mode)
    v: int = e_call_rt(m, f, "pa_re_search", "re.Match | None", [recv, av, mv])
    rc_temp_push_borrowed(m, f, v)
    return v
