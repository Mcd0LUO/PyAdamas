# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_json.py —— json 原生模块的类型描述符、编解码和动态访问。
# 顺序契约：lower_native2.py → lower_json.py → lower_pymod.py。
# 注意：本文件不是独立可编译单元；必须按顺序拼接。
# ── R43-SPLIT-HEADER 结束 ──

# 下标即 rt_json.c 中 pa_json_op 的操作码；0 留作非访问器。
JSON_ACCESS: list[str] = ["", "get", "get_or", "has", "len", "keys", "type", "is_null",
                          "as_str", "as_int", "as_float", "as_bool", "null", "bool",
                          "as_dict", "as_list", "path"]
JSON_NARGS: list[int] = [0, 2, 3, 2, 1, 1, 1, 1, 1, 1, 1, 1, 0, 1, 1, 1, 2]
JSON_RET: list[str] = ["", "unknown", "unknown", "bool", "int", "list[str]", "str", "bool",
                       "str", "int", "float", "bool", "unknown", "unknown",
                       "dict[str, unknown]", "list[unknown]", "unknown"]


def json_access_op(name: str) -> int:
    i: int = 1
    while i < len(JSON_ACCESS):
        if JSON_ACCESS[i] == name:
            return i
        i += 1
    return 0


def json_ret(m: IrMod, env: Env, n: Node, name: str) -> str:
    if name in ("dumps", "stringify"):
        return IR_STR
    if name == "dump":
        return IR_NONE
    if name == "loads":
        args: list[Node] = maybe_grp(n, "args:")
        if len(args) == 2:
            return expr_type(m, env, args[1])
        return "unknown"
    if name in ("parse", "load"):
        return "unknown"
    op: int = json_access_op(name)
    if op == 0:
        unsup("json member " + name)
    return JSON_RET[op]


def json_atom(t: str) -> str:
    if t == IR_NONE:
        return "n"
    if t == IR_BOOL:
        return "b"
    if t == IR_INT:
        return "i"
    if t == IR_FLOAT:
        return "f"
    if t == IR_STR:
        return "s"
    return ""


# /json_desc_dyn。未知叶子编码为 u；loads(sample) 必须全静态，
# dumps/dump 遇到 u 走运行期动态路径，stringify 保留静态层次（含 bool/None）。
def json_desc(scope_ctx: PyImportContext, t: str, loading: int) -> str:
    atom: str = json_atom(t)
    if atom != "":
        return atom
    if t == "unknown" or t == "list" or t == "dict" or t == "tuple" or ty_union_domain(t) == 1:
        if loading == 1:
            unsup("json.loads needs a statically known sample")
        return "u"
    if ty_is_list_ty(t) == 1:
        return "(l" + json_desc(scope_ctx, scope_ctx.semantic.types.list_element(t), loading) + ")"
    if ty_is_dict_ty(t):
        key: str = json_atom(scope_ctx.semantic.types.dict_key(t))
        if loading == 1 and key != "s":
            unsup("json.loads sample dict keys must be str")
        if key == "":
            if scope_ctx.semantic.types.dict_key(t) == "unknown":
                return "u"
            unsup("json key type " + scope_ctx.semantic.types.dict_key(t))
        return "(d" + key + json_desc(scope_ctx, scope_ctx.semantic.types.dict_value(t), loading) + ")"
    if ty_is_tuple_ty(t) == 1 and t.find("...") < 0:
        result: str = "(t"
        for elem in scope_ctx.semantic.types.tuple_elements(t):
            result += json_desc(scope_ctx, elem, loading)
        return result + ")"
    unsup("json type " + t)
    return ""


def json_result(m: IrMod, f: IrFn, rt: str, ty: str, argv: list[int]) -> int:
    v: int = e_call_rt(m, f, rt, ty, argv)
    if ty == "unknown":
        rc_temp_push_unknown(m, f, v)
    elif is_heap(m.imports, ty) == 1:
        rc_temp_push_borrowed(m, f, v)
    return v


def json_write(m: IrMod, f: IrFn, env: Env, n: Node, name: str, args: list[Node]) -> int:
    stream: int = 1 if name == "dump" else 0
    if len(args) != 1 + stream:
        unsup("json." + name + " argument count")
    vt: str = expr_type(m, env, args[0])
    desc: str = json_desc(m.imports, vt, 0)
    if name == "stringify":
        sv: int = gen_expr(m, f, env, args[0])
        return json_result(m, f, "pa_json_dumps", IR_STR,
                           [sv, e_const_str(m, f, intern_str(m, desc)), e_const_int(m, f, INT64_MIN_V),
                            e_const_int(m, f, 6), e_const_int(m, f, 0)])
    indent: int = e_const_int(m, f, INT64_MIN_V)
    sort: int = -1
    ascii_v: int = -1
    nan: int = -1
    seps: int = -1
    if stream == 0:
        sort = e_const_int(m, f, 0)
        ascii_v = e_const_int(m, f, 1)
        nan = e_const_int(m, f, 1)
        seps = e_const_int(m, f, 0)
    seen: list[str] = []
    for group in n.groups:
        if group.label == "func:" or group.label == "args:":
            continue
        if group.label[0:8] != "keyword " or len(group.kids) != 1:
            unsup("json keyword shape")
        key: str = group.label[8:len(group.label) - 1]
        if key in seen or (stream == 1 and key != "indent" and key != "ensure_ascii"):
            unsup("json." + name + " invalid keyword " + key)
        seen.append(key)
        arg: Node = group.kids[0]
        kt: str = expr_type(m, env, arg)
        if key == "indent" and kt == IR_NONE:
            indent = e_const_int(m, f, INT64_MIN_V)
            continue
        kv: int = gen_expr(m, f, env, arg)
        if key == "indent" and (kt == IR_INT or kt == IR_BOOL):
            indent = coerce(m, f, kv, kt, IR_INT)
        elif key == "separators" and kt == "tuple[str, str]":
            seps = kv
        elif key in ("ensure_ascii", "sort_keys", "allow_nan"):
            if kt != IR_BOOL and kt != IR_INT:
                unsup("json flag " + kt)
            kv = coerce(m, f, kv, kt, IR_BOOL)
            if key == "sort_keys":
                sort = kv
            elif key == "ensure_ascii":
                ascii_v = kv
            else:
                nan = kv
        else:
            unsup("json." + name + " keyword " + key)
    flags: int = -1
    if stream == 1:
        flags = e_const_int(m, f, 6)
        if ascii_v >= 0:
            flags = e_bin(m, f, "or", e_const_int(m, f, 4),
                          e_bin(m, f, "shl", ascii_v, e_const_int(m, f, 1)))
    else:
        flags = e_bin(m, f, "or", sort, e_bin(m, f, "shl", ascii_v, e_const_int(m, f, 1)))
        flags = e_bin(m, f, "or", flags, e_bin(m, f, "shl", nan, e_const_int(m, f, 2)))
    if stream == 0 and vt == IR_NONE:
        return e_const_str(m, f, intern_str(m, "null"))
    v: int = gen_expr(m, f, env, args[0])
    if stream == 1:
        if expr_type(m, env, args[1]) != IR_FILE:
            unsup("json.dump file")
        fp: int = gen_expr(m, f, env, args[1])
        if desc.find("u") >= 0:
            e_call_rt_void(m, f, "pa_json_dump_any", [v, fp, indent, flags])
        else:
            ds: int = e_const_str(m, f, intern_str(m, desc))
            e_call_rt_void(m, f, "pa_json_dump", [v, ds, fp, indent, flags])
        return e_const_none(m, f)
    if desc.find("u") >= 0:
        return json_result(m, f, "pa_json_dumps_any_flags", IR_STR, [v, indent, flags])
    return json_result(m, f, "pa_json_dumps", IR_STR,
                       [v, e_const_str(m, f, intern_str(m, desc)), indent, flags, seps])


def json_call(m: IrMod, f: IrFn, env: Env, n: Node, name: str) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if name != "dump" and name != "dumps" and call_has_keywords(n) == 1:
        unsup("json." + name + " keywords")
    if name in ("dump", "dumps", "stringify"):
        return json_write(m, f, env, n, name, args)
    if name == "load":
        if len(args) != 1 or expr_type(m, env, args[0]) != IR_FILE:
            unsup("json.load file")
        # pa_json_load 自行登记临时引用。
        return e_call_rt(m, f, "pa_json_load", "unknown", [gen_expr(m, f, env, args[0])])
    if name in ("parse", "loads"):
        if len(args) != 1 and not (len(args) == 2 and name == "loads"):
            unsup("json." + name + " argument count")
        if expr_type(m, env, args[0]) != IR_STR:
            unsup("json needs str input")
        text: int = gen_expr(m, f, env, args[0])
        if len(args) == 1:
            return json_result(m, f, "pa_json_parse", "unknown", [text])
        # sample 是类型样本，不执行第二个表达式。
        ty: str = expr_type(m, env, args[1])
        ds: int = e_const_str(m, f, intern_str(m, json_desc(m.imports, ty, 1)))
        return json_result(m, f, "pa_json_loads", ty, [text, ds])
    op: int = json_access_op(name)
    if op == 0 or len(args) != JSON_NARGS[op]:
        unsup("json." + name + " unknown member or wrong argument count")
    vals: list[int] = []
    for arg in args:
        vals.append(gen_expr(m, f, env, arg))
    if name == "bool":
        vals[0] = coerce(m, f, vals[0], expr_type(m, env, args[0]), IR_BOOL)
    while len(vals) < 3:
        vals.append(e_const_int(m, f, 0))
    return json_result(m, f, "pa_json_op", JSON_RET[op],
                       [e_const_int(m, f, op), vals[0], vals[1], vals[2]])
