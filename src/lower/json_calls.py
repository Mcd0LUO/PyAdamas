# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_json.py —— R78：json 原生模块的类型描述符、编解码和动态访问。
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
    if name == "dumps" or name == "stringify":
        return IR_STR
    if name == "dump":
        return IR_NONE
    if name == "loads":
        args: list[Node] = maybe_grp(n, "args:")
        if len(args) == 2:
            return expr_type(m, env, args[1])
        return "unknown"
    if name == "parse" or name == "load":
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


# import_misc.cpp::json_desc/json_desc_dyn。未知叶子编码为 u；loads(sample) 必须全静态，
# dumps/dump 遇到 u 走运行期动态路径，stringify 保留静态层次（含 bool/None）。
def json_desc(t: str, loading: int) -> str:
    atom: str = json_atom(t)
    if atom != "":
        return atom
    if t == "unknown" or t == "list" or t == "dict" or t == "tuple" or ty_union_domain(t) == 1:
        if loading == 1:
            unsup("json.loads needs a statically known sample")
        return "u"
    if ty_is_list_ty(t) == 1:
        return "(l" + json_desc(list_inner_ty(t), loading) + ")"
    if ty_is_dict_ty(t) == 1:
        key: str = json_atom(dict_key_ty(t))
        if loading == 1 and key != "s":
            unsup("json.loads sample dict keys must be str")
        if key == "":
            if dict_key_ty(t) == "unknown":
                return "u"
            unsup("json key type " + dict_key_ty(t))
        return "(d" + key + json_desc(dict_val_ty(t), loading) + ")"
    if ty_is_tuple_ty(t) == 1 and t.find("...") < 0:
        result: str = "(t"
        for elem in tuple_elem_tys(t):
            result += json_desc(elem, loading)
        return result + ")"
    unsup("json type " + t)
    return ""


def json_result(m: IrMod, f: IrFn, rt: str, ty: str, argv: list[int]) -> int:
    v: int = e_call_rt(m, f, rt, ty, argv)
    if ty == "unknown":
        rc_temp_push_unknown(m, f, v)
    elif is_heap(ty) == 1:
        rc_temp_push_borrowed(m, f, v)
    return v


def json_write(m: IrMod, f: IrFn, env: Env, n: Node, name: str, args: list[Node]) -> int:
    stream: int = 1 if name == "dump" else 0
    if len(args) != 1 + stream:
        unsup("json." + name + " argument count")
    vt: str = expr_type(m, env, args[0])
    desc: str = json_desc(vt, 0)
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
        elif key == "ensure_ascii" or key == "sort_keys" or key == "allow_nan":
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
    if name == "dump" or name == "dumps" or name == "stringify":
        return json_write(m, f, env, n, name, args)
    if name == "load":
        if len(args) != 1 or expr_type(m, env, args[0]) != IR_FILE:
            unsup("json.load file")
        # pa_json_load 自行登记临时引用。
        return e_call_rt(m, f, "pa_json_load", "unknown", [gen_expr(m, f, env, args[0])])
    if name == "parse" or name == "loads":
        if len(args) != 1 and not (len(args) == 2 and name == "loads"):
            unsup("json." + name + " argument count")
        if expr_type(m, env, args[0]) != IR_STR:
            unsup("json needs str input")
        text: int = gen_expr(m, f, env, args[0])
        if len(args) == 1:
            return json_result(m, f, "pa_json_parse", "unknown", [text])
        # sample 是类型样本，不执行第二个表达式。
        ty: str = expr_type(m, env, args[1])
        ds: int = e_const_str(m, f, intern_str(m, json_desc(ty, 1)))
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


# Only explicit imports use the Python bridge. Keep bindings separate from native modules.
CPY_MODULES: dict[str, str] = {}


def cpy_scan(body: list[Node]) -> None:
    CPY_MODULES.clear()
    for st in body:
        if st.kind == "LEAF" and st.head == "ImportFrom(python)":
            if len(st.labels) != len(st.imp_names):
                unsup("python import shape")
            for i in range(len(st.labels)):
                name: str = st.imp_names[i]
                if name in CPY_MODULES and CPY_MODULES[name] != st.labels[i]:
                    unsup("rebound python module " + name)
                CPY_MODULES[name] = st.labels[i]


def cpy_path(fn: Node, env: Env) -> list[str]:
    if len(CPY_MODULES) == 0:
        return []
    target: Node = fn
    path: str = ""
    while target.kind == "BIN" and target.head[0:11] == "Attribute(.":
        part: str = target.head[11:len(target.head) - 1]
        path = part if path == "" else part + "." + path
        target = target.kids[0]
    if path != "" and target.kind == "LEAF" and target.head[0:5] == "Name(":
        name: str = head_args(target.head)
        if name in CPY_MODULES:
            if env.find(name) >= 0 or comp_slot_ty_find(name) != "":
                unsup("shadowed python module " + name)
            i: int = len(path) - 1
            while i >= 0 and path[i] != ".":
                i -= 1
            if i >= 0:
                return [CPY_MODULES[name] + "." + path[0:i], path[i + 1:len(path)]]
            return [CPY_MODULES[name], path]
    return []


def cpy_desc(ty: str) -> str:
    tag: str = json_atom(ty)
    if tag != "":
        return tag
    if ty == "unknown":
        return "?"
    if ty == "bytes":
        return "y"
    if ty_is_list_ty(ty) == 1:
        return "(l" + cpy_desc(list_inner_ty(ty)) + ")"
    if ty_is_dict_ty(ty) == 1:
        return "(d" + cpy_desc(dict_key_ty(ty)) + cpy_desc(dict_val_ty(ty)) + ")"
    if ty_is_tuple_ty(ty) == 1:
        out: str = "(t"
        for et in tuple_elem_tys(ty):
            out = out + cpy_desc(et)
        return out + ")"
    unsup("python argument " + ty)
    return ""


def cpy_gen(m: IrMod, f: IrFn, env: Env, n: Node, path: list[str]) -> int:
    if call_has_keywords(n) == 1:
        unsup("python keyword arguments")
    args: list[Node] = maybe_grp(n, "args:")
    cap: int = e_const_int(m, f, len(args))
    plain: int = e_const_int(m, f, 0)
    values: int = e_call_rt(m, f, "pa_list_new", "list[int]", [cap, plain])
    rc_temp_push(m, f, values)
    # Argument bit patterns are borrowed until the call. The list owns no elements.
    desc: str = ""
    for arg in args:
        desc = desc + cpy_desc(expr_type(m, env, arg))
        v: int = gen_expr(m, f, env, arg)
        e_call_rt_void(m, f, "pa_list_append", [values, v, plain])
    mod: int = e_const_str(m, f, intern_str(m, path[0]))
    attr: int = e_const_str(m, f, intern_str(m, path[1]))
    spec: int = e_const_str(m, f, intern_str(m, desc))
    return json_result(m, f, "pa_cpy_call", "unknown", [mod, attr, values, spec])
