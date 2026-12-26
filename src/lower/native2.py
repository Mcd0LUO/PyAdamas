# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Remaining native member table entries (operator/os special paths + generic arg binding).
# Key conventions (-O0 IR):
#   * bind_args two-pass order: evaluate all given args in written order (positional,
#     then keyword written order), then fill default constants in param order, then
#     coerce in param order; IR args are always in param order.
#   * operator.index(x): returns x unchanged in the integer domain (no instruction);
#     other types emit const.str(TypeError) + const.str(msg) + raise (pa_eh_raise in
#     protected zones), then allocate a ghost const.int 0 after the noreturn raise
#     (block already terminated, not emitted).
#   * operator.length_hint(x[, default]): evaluate default first (default const.int 0),
#     emit a len instruction for containers with len, else return default.
#   * os.makedirs(name[, exist_ok]): void call form of pa_os_makedirs; the default
#     exist_ok=False const is emitted after positional args and before keywords.

# Keyword parameter names of table members (from stdlib/sigs/*.pysig declarations).
# Row format: mod.member|name1,name2,... . Members not in the table accept no keyword args.
MOD_PARAM_N: list[str] = [
    "math.isclose|a,b,rel_tol,abs_tol",
    # Python-level param names for os / os.path (count matches MOD_FUNCS one-to-one;
    # read/write/umask/commonprefix etc. are positional-only in CPython, so not listed).
    "os.listdir|path",
    "os.getenv|key,default",
    "os.mkdir|path",
    "os.rmdir|path",
    "os.remove|path",
    "os.unlink|path",
    "os.chdir|path",
    "os.stat|path",
    "os.lstat|path",
    "os.chmod|path,mode",
    "os.access|path,mode",
    "os.rename|src,dst",
    "os.replace|src,dst",
    "os.open|path,flags,mode",
    "os.walk|top",
    "os.path.exists|path",
    "os.path.isdir|s",
    "os.path.isfile|path",
    "os.path.islink|path",
    "os.path.isabs|s",
]


def mod_param_names(mod: str, member: str) -> list[str]:
    key: str = mod + "." + member
    i: int = 0
    while i < len(MOD_PARAM_N):
        row: str = MOD_PARAM_N[i]
        p: int = row.find("|")
        if p >= 0 and row[0:p] == key:
            return mod_csv(row[p + 1:len(row)])
        i += 1
    return []


def mod_def_ty(enc: str) -> str:
    # First char of default encoding -> constant static type (mod_default_emit convention).
    if enc == "":
        return ""
    c: str = enc[0:1]
    if c == "i":
        return IR_INT
    if c == "f":
        return IR_FLOAT
    if c == "b":
        return IR_BOOL
    if c == "s":
        return IR_STR
    if c == "y":
        return "bytes"
    if c == "n":
        return IR_NONE
    return ""


def mod_bind_args(m: IrMod, f: IrFn, env: Env, n: Node, mod: str, member: str) -> list[int]:
    # -O0 IR convention for bind_args (two-pass order + defaults + coerce in param order).
    row: str = mod_fn_row(mod, member)
    ps: list[str] = mod_row_parts(row)
    params: list[str] = mod_csv(ps[3])
    defs: list[str] = mod_csv(ps[5])
    names: list[str] = mod_param_names(mod, member)
    args: list[Node] = maybe_grp(n, "args:")
    vals: list[int] = []
    hasv: list[int] = []
    atys: list[str] = []
    i: int = 0
    while i < len(params):
        vals.append(-1)
        hasv.append(0)
        atys.append("")
        i += 1
    if len(args) > len(params):
        unsup("import " + mod + " member " + member + " (实参过多)")
    # Pass A1: positional args evaluated in written order (coerce deferred until all args are evaluated).
    i = 0
    while i < len(args):
        atys[i] = expr_type(m, env, args[i])
        vals[i] = gen_expr(m, f, env, args[i])
        hasv[i] = 1
        i += 1
    # Pass A2: keyword args evaluated in written order, placed by param name.
    j: int = 0
    while j < len(n.groups):
        lab: str = n.groups[j].label
        if lab.startswith("keyword "):
            kname: str = lab[8:len(lab) - 1]
            pi: int = -1
            for k, item in enumerate(names):
                if item == kname:
                    pi = k
            if pi < 0:
                unsup("import " + mod + " member " + member + " (未知关键字实参 " + kname + ")")
            if hasv[pi] == 1:
                unsup("import " + mod + " member " + member + " (重复实参 " + kname + ")")
            kn: Node = n.groups[j].kids[0]
            atys[pi] = expr_type(m, env, kn)
            vals[pi] = gen_expr(m, f, env, kn)
            hasv[pi] = 1
        j += 1
    # Pass B: emit defaults in param order.
    i = 0
    while i < len(params):
        if hasv[i] == 0:
            denc: str = ""
            if i < len(defs):
                denc = defs[i]
            if denc == "":
                unsup("import " + mod + " member " + member + " (实参不足)")
            want0: str = mod_ty_of(params[i])
            vals[i] = mod_default_emit(m, f, want0, denc)
            atys[i] = mod_def_ty(denc)
        i += 1
    # Pass C: coerce in param order (final conversion pass).
    i = 0
    while i < len(params):
        want: str = mod_ty_of(params[i])
        if atys[i] != want and want != "unknown" and want != "":
            vals[i] = mod_coerce_raw(m, f, vals[i], atys[i], want)
        i += 1
    return vals


def mod_op_int_domain(t: str) -> bool:
    # int_domain: int/bool/fixed-width int/big/unknown.
    if t in ("", "unknown"):
        return True
    if t == IR_INT or t == IR_BOOL or t == "big":
        return True
    if fixed_int_ty(t):
        return True
    return False


def mod_raise_type_msg(m: IrMod, f: IrFn, tn: str, msg: str) -> None:
    # raise_rt(Raise) static split: pa_eh_raise inside protected zones, else pa_raise.
    tv: int = e_const_str(m, f, intern_str(m, tn))
    mv: int = e_const_str(m, f, intern_str(m, msg))
    if f.zc_depth > 0:
        e_call_rt_void(m, f, "pa_eh_raise", [tv, mv])
        return
    e_call_rt_void(m, f, "pa_raise", [tv, mv])


def op_index_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # operator.index(x): integer domain returns unchanged; other types raise TypeError at runtime (CPython message).
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("operator.index() expects 1 argument")
    aty: str = expr_type(m, env, args[0])
    v: int = gen_expr(m, f, env, args[0])
    t: str = natcls_strip_opt(aty)
    if mod_op_int_domain(t):
        return v
    what: str = "object"
    if t == IR_FLOAT:
        what = "float"
    elif t == IR_STR:
        what = "str"
    elif t == "bytes":
        what = "bytes"
    elif ty_is_list_ty(t) == 1:
        what = "list"
    elif ty_is_dict_ty(t):
        what = "dict"
    elif ty_is_set_ty(t):
        what = "set"
    elif ty_is_tuple_ty(t) == 1:
        what = "tuple"
    mod_raise_type_msg(m, f, "TypeError",
                       "'" + what + "' object cannot be interpreted as an integer")
    # Return const_int(0): the block was terminated by a noreturn raise, so this only allocates a ghost vreg.
    return e_const_int(m, f, 0)


def mod_has_len_ty(t: str) -> bool:
    if t == IR_STR or t == "bytes":
        return True
    if ty_is_list_ty(t) == 1 or ty_is_tuple_ty(t) == 1:
        return True
    if ty_is_dict_ty(t) or ty_is_set_ty(t):
        return True
    if ty_is_range_ty(t):
        return True
    return False


def op_length_hint_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # operator.length_hint(x[, default]): evaluate default first (default const.int 0),
    # emit a len instruction for containers with len, else return default (no throw).
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 2:
        unsup("operator.length_hint() expects 1 or 2 arguments")
    aty: str = expr_type(m, env, args[0])
    v: int = gen_expr(m, f, env, args[0])
    dv: int = -1
    if len(args) == 2:
        dv = gen_expr(m, f, env, args[1])
    else:
        dv = e_const_int(m, f, 0)
    if mod_has_len_ty(natcls_strip_opt(aty)):
        return e_len(m, f, v)
    return dv


def os_makedirs_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # os.makedirs(name[, exist_ok=False]): void call form of pa_os_makedirs.
    # Evaluation order: positional args (coerced first) -> default exist_ok=False const -> keywords.
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 2:
        unsup("os.makedirs() takes 1 or 2 arguments")
    aty: str = expr_type(m, env, args[0])
    p: int = gen_expr(m, f, env, args[0])
    p = mod_coerce_raw(m, f, p, aty, IR_STR)
    ok: int = e_const_bool(m, f, 0)
    if len(args) == 2:
        aty1: str = expr_type(m, env, args[1])
        ok = gen_expr(m, f, env, args[1])
        ok = mod_coerce_raw(m, f, ok, aty1, IR_BOOL)
    j: int = 0
    while j < len(n.groups):
        lab: str = n.groups[j].label
        if lab.startswith("keyword "):
            kname: str = lab[8:len(lab) - 1]
            if kname != "exist_ok":
                unsup("os.makedirs() got an unexpected keyword argument '" + kname + "'")
            kn: Node = n.groups[j].kids[0]
            kty: str = expr_type(m, env, kn)
            ok = gen_expr(m, f, env, kn)
            ok = mod_coerce_raw(m, f, ok, kty, IR_BOOL)
        j += 1
    e_call_rt_void(m, f, "pa_os_makedirs", [p, ok])
    return e_const_none(m, f)


def op_setitem_call(m: IrMod, f: IrFn, env: Env, n: Node, is_set: int) -> int:
    # operator.setitem(obj, key, value) / delitem(obj, key): receivers with a known
    # static type raise TypeError (message matches CPython verbatim), others go through
    # runtime pa_any_setindex/pa_any_delindex; unknown receiver with a float value is
    # boxed first (same as subscript write convention).
    args: list[Node] = maybe_grp(n, "args:")
    want: int = 3
    if is_set == 0:
        want = 2
    if len(args) != want:
        if is_set == 1:
            unsup("operator.setitem() expects 3 arguments")
        unsup("operator.delitem() expects 2 arguments")
    oty: str = expr_type(m, env, args[0])
    o: int = gen_expr(m, f, env, args[0])
    k: int = gen_expr(m, f, env, args[1])
    v: int = -1
    if is_set == 1:
        v = gen_expr(m, f, env, args[2])
    t: str = natcls_strip_opt(oty)
    name: str = ""
    str_like: bool = False
    if ty_is_tuple_ty(t) == 1:
        name = "tuple"
        str_like = True
    elif t == IR_STR or t == "bytes":
        name = "str"
        str_like = True
    elif t == IR_INT or fixed_int_ty(t):
        name = "int"
    elif t == IR_FLOAT:
        name = "float"
    elif t == IR_BOOL:
        name = "bool"
    elif t == IR_NONE:
        name = "NoneType"
    if name != "":
        if is_set == 1:
            mod_raise_type_msg(m, f, "TypeError",
                               "'" + name + "' object does not support item assignment")
        elif str_like:
            mod_raise_type_msg(m, f, "TypeError",
                               "'" + name + "' object doesn't support item deletion")
        else:
            mod_raise_type_msg(m, f, "TypeError",
                               "'" + name + "' object does not support item deletion")
        return e_const_none(m, f)
    if is_set == 1:
        if (t in ("", "unknown")) and expr_type(m, env, args[2]) == IR_FLOAT:
            v = coerce(m, f, v, IR_FLOAT, "unknown")
        e_call_rt_void(m, f, "pa_any_setindex", [o, k, v])
    else:
        e_call_rt_void(m, f, "pa_any_delindex", [o, k])
    return e_const_none(m, f)


def pymod_fn_value(m: IrMod, f: IrFn, receiver: Node, mod: str, member: str) -> int:
    # Pure Python module functions as values (`typing.overload is not None`, function
    # value passing): extern global load.global gN whose type is func(...) text
    # (initialized in module init from the cross-module function address; load does no RC).
    fi: int = pymod_fn_row(m.imports, mod, member)
    if fi < 0:
        unsup("import " + mod + " member " + member + " (模块成员表未建模)")
    fty: str = pymod_ftype(m.imports.functions[fi].params, m.imports.functions[fi].defaults, m.imports.functions[fi].ret)
    return pymod_access(m, f, receiver, mod, member, fty, -1)


# sys.exc_info native call site: no args/keywords; -O0 IR:
#   %v = call.rt pa_exc_info() ; tuple[type[Exception], unknown, unknown]
#   _ = call.rt pa_rc_temp(%v)
# i.e. heap return +1 pushed to the temp stack, slot store uses retain (rc_temp_push_borrowed).
EXC_INFO_TY: str = "tuple[type[Exception], Exception, unknown]"


def exc_info_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    if call_has_keywords(n) == 1 or len(maybe_grp(n, "args:")) != 0:
        unsup("sys.exc_info() takes no arguments")
    v: int = e_call_rt(m, f, "pa_exc_info", EXC_INFO_TY, [])
    rc_temp_push_borrowed(m, f, v)
    return v


# random members with a leading rng param / specialized return type.
# These six members have rt signatures with leading rng param 0 (assembled manually
# in lower_random_extra) or arg-specialized result types (FuncInfo cannot express),
# so they cannot enter MOD_FUNCS: emit them manually in mod_call_special.
RND_EXTRA: list[str] = ["choice", "gauss", "expovariate", "triangular", "sample", "choices"]


# from-import binding table for random members with a leading rng param.
# These members are not in MOD_FUNCS (rt signature has leading rng param 0, assembled
# in mod_call_special), but from-import must still get the global type text and
# register an alias, or `from random import getrandbits` is rejected by the
# from-import gate.
# Row format: member|global type text
RND_IMP: list[str] = [
    "getrandbits|func(int) -> int",
    "randrange|func(*int) -> int",
]


def rnd_imp_row(member: str) -> str:
    i: int = 0
    while i < len(RND_IMP):
        p: list[str] = mod_row_parts(RND_IMP[i])
        if p[0] == member:
            return RND_IMP[i]
        i += 1
    return ""


def rnd_extra_member(member: str) -> bool:
    i: int = 0
    while i < len(RND_EXTRA):
        if RND_EXTRA[i] == member:
            return True
        i += 1
    return False


def rnd_elem_ty(m: IrMod, env: Env, n: Node) -> str:
    # Sequence element type (choice return type / sample/choices list element): str is
    # str, containers use seq_elem_ty_l; unmodeled shapes like heterogeneous tuples
    # return "" (call site fails closed).
    args: list[Node] = maybe_grp(n, "args:")
    if not args:
        return ""
    return seq_elem_ty_l(m.imports, expr_type(m, env, args[0]))


def rnd_seq(m: IrMod, f: IrFn, env: Env, an: Node) -> int:
    # Sequence arg: str first converts via pa_str_to_list to list[str] (result pushed
    # to temp stack); list is passed as-is (borrowed).
    aty: str = expr_type(m, env, an)
    sv: int = gen_expr(m, f, env, an)
    if aty == IR_STR:
        lv: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [sv])
        rc_temp_push(m, f, lv)
        return lv
    return sv


def rnd_choice_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    ar: list[Node] = maybe_grp(n, "args:")
    if len(ar) != 1 or call_has_keywords(n) == 1:
        unsup("random.choice() expects 1 positional argument")
    et: str = rnd_elem_ty(m, env, n)
    if et == "":
        unsup("random.choice() 序列元素类型未建模")
    seq: int = rnd_seq(m, f, env, ar[0])
    v: int = e_call_rt(m, f, "pa_random_gchoice", et, [seq])
    # Runtime returns a borrowed element; heap elements get an extra ref pushed to the temp stack.
    if is_heap(m.imports, et) == 1:
        rc_inc(m, f, v)
        rc_temp_push_borrowed(m, f, v)
    return v


def rnd_sample_call(m: IrMod, f: IrFn, env: Env, n: Node, member: str) -> int:
    # sample(seq, k) / choices(seq, k=1): evaluate k first, then the sequence, then emit
    # leading rng param 0.
    ar: list[Node] = maybe_grp(n, "args:")
    want: int = 2
    if member == "choices":
        want = 1
    if len(ar) != want:
        unsup("random." + member + "() 位置实参数")
    kv: int = e_const_int(m, f, 1)
    if member == "sample":
        kty: str = expr_type(m, env, ar[1])
        kv = coerce(m, f, gen_expr(m, f, env, ar[1]), kty, IR_INT)
    else:
        j: int = 0
        while j < len(n.groups):
            lab: str = n.groups[j].label
            if lab.startswith("keyword "):
                kname: str = lab[8:len(lab) - 1]
                if kname != "k":
                    unsup("random.choices() only takes the k= keyword")
                kn: Node = n.groups[j].kids[0]
                kwty: str = expr_type(m, env, kn)
                kv = coerce(m, f, gen_expr(m, f, env, kn), kwty, IR_INT)
            j += 1
    et: str = rnd_elem_ty(m, env, n)
    if et == "":
        et = "unknown"
    seq: int = rnd_seq(m, f, env, ar[0])
    sym: str = "pa_random_sample"
    if member == "choices":
        sym = "pa_random_choices"
    rv: int = e_call_rt(m, f, sym, "list[" + et + "]",
                        [e_const_int(m, f, 0), seq, kv])
    rc_temp_push(m, f, rv)
    return rv


def rnd_float_call(m: IrMod, f: IrFn, env: Env, n: Node, member: str) -> int:
    # gauss(mu, sigma) / expovariate(lambd) / triangular(low, high[, mode]):
    # args coerced to float; triangular without mode uses (low + high) / 2.
    if call_has_keywords(n) == 1:
        unsup("random." + member + "() does not take keyword arguments")
    ar: list[Node] = maybe_grp(n, "args:")
    lo: int = 1
    hi: int = 1
    if member == "gauss":
        lo = 2
        hi = 2
    elif member == "triangular":
        lo = 2
        hi = 3
    if len(ar) < lo or len(ar) > hi:
        unsup("random." + member + "() 实参数")
    vals: list[int] = []
    i: int = 0
    while i < len(ar):
        vals.append(coerce(m, f, gen_expr(m, f, env, ar[i]),
                           expr_type(m, env, ar[i]), IR_FLOAT))
        i += 1
    if member == "triangular" and len(vals) == 2:
        sm: int = e_bin_ty(m, f, "add", IR_FLOAT, vals[0], vals[1])
        md: int = e_bin_ty(m, f, "div", IR_FLOAT, sm,
                           e_const_float(m, f, 2.0))
        vals.append(md)
    sym: str = "pa_random_gauss"
    if member == "expovariate":
        sym = "pa_random_expovariate"
    elif member == "triangular":
        sym = "pa_random_triangular"
    va: list[int] = [e_const_int(m, f, 0)]
    i = 0
    while i < len(vals):
        va.append(vals[i])
        i += 1
    return e_call_rt(m, f, sym, IR_FLOAT, va)


# Manual arg assembly for time.strftime / time.mktime:
#   time.strftime(fmt[, t]): fmt must be str; t is optional (omitted = 0, runtime uses
#   current local time); when given it must be a 9-tuple/9-list/struct_time (runtime
#   form is a list).
#   time.mktime(t): t is a 9-tuple/9-list (runtime form is a list).
# Both pass the list pointer straight to runtime (pa_time_strftime / pa_time_mktime)
# without copying elements.
def time_tm_arg(m: IrMod, f: IrFn, env: Env, an: Node, who: str) -> int:
    # 9-tuple/9-list arg -> runtime list pointer (borrowed, not pushed to temp stack).
    aty: str = expr_type(m, env, an)
    av: int = gen_expr(m, f, env, an)
    if aty == IR_STRUCT_TIME:
        return av
    if ty_is_tuple_ty(aty) == 1 or ty_is_list_ty(aty) == 1:
        return av
    unsup(who + " second argument must be a struct_time tuple")
    return -1


def time_strftime_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # time.strftime(fmt[, t]) -> call.rt pa_time_strftime(fmt, t) (t defaults to 0).
    if call_has_keywords(n) == 1:
        unsup("time.strftime() does not take keyword arguments")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 2:
        unsup("time.strftime() takes 1 or 2 arguments")
    fty: str = expr_type(m, env, args[0])
    fv: int = gen_expr(m, f, env, args[0])
    fv = mod_coerce_raw(m, f, fv, fty, IR_STR)
    tm: int = e_const_int(m, f, 0)
    if len(args) == 2:
        tm = time_tm_arg(m, f, env, args[1], "time.strftime()")
    sv: int = e_call_rt(m, f, "pa_time_strftime", IR_STR, [fv, tm])
    rc_temp_push_borrowed(m, f, sv)
    return sv


def time_mktime_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # time.mktime(t) -> call.rt pa_time_mktime(t) (t is a 9-tuple/9-list).
    if call_has_keywords(n) == 1:
        unsup("time.mktime() does not take keyword arguments")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("time.mktime() takes exactly 1 argument")
    tm: int = time_tm_arg(m, f, env, args[0], "time.mktime()")
    return e_call_rt(m, f, "pa_time_mktime", IR_FLOAT, [tm])


def mod_special_ret_ty(m: IrMod, env: Env, n: Node, mod: str, member: str) -> str:
    # Static result type of non-table member calls (used by expr_type's
    # mod_resolve_attr==1 branch). sys.exc_info()'s return type contains ClassObj, so
    # it can only be given here.
    if mod == "sys" and member == "exc_info":
        return EXC_INFO_TY
    # random leading-rng-param members (getrandbits/randrange) return int.
    if mod == "random" and rnd_imp_row(member) != "":
        return IR_INT
    if mod == "operator":
        if member == "abs":
            args1: list[Node] = maybe_grp(n, "args:")
            if len(args1) != 1:
                unsup("operator.abs() expects 1 argument")
            aty1: str = expr_type(m, env, args1[0])
            if aty1 == "complex":
                return IR_FLOAT
            dr1: str = dunder_unary_ret(m.imports, "__abs__", aty1)
            if dr1 != "":
                return dr1
            return aty1
        if member in ("truth", "not_"):
            return IR_BOOL
        if operator_unary(member) != "":
            return expr_type(m, env, operator_unary_node(n, operator_unary(member)))
        if member in ("index", "length_hint"):
            return IR_INT
        if member in ("setitem", "delitem"):
            return IR_NONE
        if op_bin_tok_of(member) != "":
            return expr_type(m, env, op_bin_node(n, member, op_bin_tok_of(member)))
        if op_cmp_label_of(member) != "":
            return IR_BOOL
        if member in ("is_", "is_not"):
            return IR_BOOL
        if member == "contains":
            return IR_BOOL
        if member == "getitem":
            return expr_type(m, env, op_getitem_node(n))
        if member == "itemgetter":
            args0: list[Node] = maybe_grp(n, "args:")
            if len(args0) < 1:
                unsup("operator.itemgetter() expects at least 1 argument")
            if len(args0) > 1:
                return "func(unknown) -> tuple[unknown, ...]"
            return "func(unknown) -> unknown"
    # Module chain: random leading-rng-param members (type info emitted in mod_call_special).
    if mod == "random" and (member in ("getrandbits", "randrange")):
        return IR_INT
    # random leading-rng-param / specialized-return members.
    if mod == "random" and rnd_extra_member(member):
        if member in ("gauss", "expovariate", "triangular"):
            return IR_FLOAT
        et: str = rnd_elem_ty(m, env, n)
        if member == "choice":
            if et == "":
                unsup("random.choice() 序列元素类型未建模")
            return et
        if et == "":
            et = "unknown"
        return "list[" + et + "]"
    return ""


# random.Random instance methods (receiver is the instance, not the global rng):
#   * receiver is an instance (PyAdamasRandom* on the rc heap), not the global rng;
#     only module-level random.* uses pa_random_g* (global rng).
#   * method table comes from `class Random` in stdlib/sigs/random.pysig; emit rt
#     direct calls manually following that table.
#   * seed() default is the INT64_MIN sentinel (reset from time/system entropy); when
#     an arg is given the sentinel const is still emitted first (the const before the
#     arg is a dead instruction -- must stay in the IR for byte-for-byte parity).
#   * choice(seq) return type is arg-specialized (list element type / str / tuple join);
#     str args convert via pa_str_to_list to list[str] first.
RND_SENTINEL: int = INT64_MIN_V


def rnd_recv(m: IrMod, f: IrFn, env: Env, fn0: Node) -> int:
    # Receiver value (random.Random instance pointer).
    return gen_expr(m, f, env, fn0.kids[0])


def rnd_meth_ret_ty(m: IrMod, env: Env, n: Node, attr: str) -> str:
    # Static return type of random.Random instance methods (typecheck's
    # method_call_native_ Random branch: @ret_specialized choice specializes by arg,
    # others take the .pysig declared return type).
    if attr == "random":
        return IR_FLOAT
    if attr == "randint":
        return IR_INT
    if attr == "uniform":
        return IR_FLOAT
    if attr == "seed":
        return IR_NONE
    if attr == "shuffle":
        return IR_NONE
    if attr == "choice":
        args: list[Node] = maybe_grp(n, "args:")
        if not args:
            return "unknown"
        return seq_elem_ty_l(m.imports, expr_type(m, env, args[0]))
    return ""


def rnd_meth_gen(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # random.Random instance method lowering (rt direct call; receiver = instance).
    if call_has_keywords(n) == 1:
        unsup("random.Random." + attr + "() does not take keyword arguments")
    args: list[Node] = maybe_grp(n, "args:")
    if attr == "random":
        if args:
            unsup("random() takes no arguments")
        recv: int = rnd_recv(m, f, env, fn0)
        return e_call_rt(m, f, "pa_random_next", IR_FLOAT, [recv])
    if attr == "seed":
        if len(args) > 1:
            unsup("seed() takes at most one argument")
        recv2: int = rnd_recv(m, f, env, fn0)
        # Emit the sentinel const first; a given arg value overwrites it (the sentinel becomes a dead instruction).
        sv: int = e_const_int(m, f, RND_SENTINEL)
        if len(args) == 1:
            saty: str = expr_type(m, env, args[0])
            sv = coerce(m, f, gen_expr(m, f, env, args[0]), saty, IR_INT)
        e_call_rt_void(m, f, "pa_random_seed", [recv2, sv])
        return e_const_none(m, f)
    if attr == "randint":
        if len(args) != 2:
            unsup("randint() takes exactly two arguments")
        recv3: int = rnd_recv(m, f, env, fn0)
        a3: int = coerce(m, f, gen_expr(m, f, env, args[0]),
                         expr_type(m, env, args[0]), IR_INT)
        b3: int = coerce(m, f, gen_expr(m, f, env, args[1]),
                         expr_type(m, env, args[1]), IR_INT)
        return e_call_rt(m, f, "pa_random_randint", IR_INT, [recv3, a3, b3])
    if attr == "uniform":
        if len(args) != 2:
            unsup("uniform() takes exactly two arguments")
        recv4: int = rnd_recv(m, f, env, fn0)
        a4: int = coerce(m, f, gen_expr(m, f, env, args[0]),
                         expr_type(m, env, args[0]), IR_FLOAT)
        b4: int = coerce(m, f, gen_expr(m, f, env, args[1]),
                         expr_type(m, env, args[1]), IR_FLOAT)
        return e_call_rt(m, f, "pa_random_uniform", IR_FLOAT, [recv4, a4, b4])
    if attr == "choice":
        if len(args) != 1:
            unsup("choice() takes exactly one argument")
        recv5: int = rnd_recv(m, f, env, fn0)
        ety: str = expr_type(m, env, args[0])
        elem: str = seq_elem_ty_l(m.imports, ety)
        if elem == "":
            elem = "unknown"
        seqv: int = gen_expr(m, f, env, args[0])
        if ety == IR_STR:
            lv: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [seqv])
            rc_temp_push_borrowed(m, f, lv)
            seqv = lv
            elem = IR_STR
        v5: int = e_call_rt(m, f, "pa_random_choice", elem, [recv5, seqv])
        # Runtime returns a borrowed element; heap elements get an extra ref pushed to the temp stack.
        if is_heap(m.imports, elem) == 1:
            rc_inc(m, f, v5)
            rc_temp_push_borrowed(m, f, v5)
        return v5
    if attr == "shuffle":
        if len(args) != 1:
            unsup("shuffle() takes exactly one argument")
        recv6: int = rnd_recv(m, f, env, fn0)
        sty: str = expr_type(m, env, args[0])
        sv6: int = gen_expr(m, f, env, args[0])
        e_call_rt_void(m, f, "pa_random_shuffle", [recv6, sv6])
        return e_const_none(m, f)
    unsup("random.Random method '" + attr + "' is not supported")
    return -1


def mod_call_special(m: IrMod, f: IrFn, env: Env, n: Node, mod: str, member: str) -> int:
    # Special-path dispatch: return -1 = no match (falls back to the generic table
    # path); otherwise return the result vreg. sys.exc_info() is handled here.
    if mod == "sys" and member == "exc_info":
        return exc_info_call(m, f, env, n)
    # The second arg of time.strftime / time.mktime is a 9-tuple/9-list, assembled
    # manually here (the declaration only allows it through type checking).
    if mod == "time" and member == "strftime":
        return time_strftime_call(m, f, env, n)
    if mod == "time" and member == "mktime":
        return time_mktime_call(m, f, env, n)
    if mod == "operator":
        if member == "abs":
            return op_abs_call(m, f, env, n)
        if operator_unary(member) != "":
            return gen_expr(m, f, env, operator_unary_node(n, operator_unary(member)))
        if member == "index":
            return op_index_call(m, f, env, n)
        if member == "length_hint":
            return op_length_hint_call(m, f, env, n)
        if member == "setitem":
            return op_setitem_call(m, f, env, n, 1)
        if member == "delitem":
            return op_setitem_call(m, f, env, n, 0)
        if op_bin_tok_of(member) != "":
            return gen_expr(m, f, env, op_bin_node(n, member, op_bin_tok_of(member)))
        if op_cmp_label_of(member) != "":
            return gen_expr(m, f, env, op_cmp_node(n, member, op_cmp_label_of(member)))
        if member in ("is_", "is_not"):
            lab0: str = "is"
            if member == "is_not":
                lab0 = "is not"
            return gen_expr(m, f, env, op_cmp_node(n, member, lab0))
        if member == "contains":
            return op_contains_call(m, f, env, n)
        if member == "getitem":
            return op_getitem_call(m, f, env, n)
        if member == "itemgetter":
            return op_itemgetter_call(m, f, env, n)
    if mod == "os" and member == "makedirs":
        return os_makedirs_call(m, f, env, n)
    if mod == "random" and member == "getrandbits":
        # Module chain: manual assembly for randrange/getrandbits (rt signature has
        # leading rng sentinel param 0; stdlib/secrets.py uses it as its random source).
        ar: list[Node] = maybe_grp(n, "args:")
        if len(ar) != 1:
            unsup("random.getrandbits() takes exactly one argument")
        atr: str = expr_type(m, env, ar[0])
        kv: int = gen_expr(m, f, env, ar[0])
        kv = coerce(m, f, kv, atr, IR_INT)
        return e_call_rt(m, f, "pa_random_getrandbits", IR_INT,
                         [e_const_int(m, f, 0), kv])
    if mod == "random" and member == "randrange":
        # 1/2/3 args -> RandRange(0, a, b, step) (leading rng param 0).
        ar2: list[Node] = maybe_grp(n, "args:")
        if len(ar2) < 1 or len(ar2) > 3:
            unsup("random.randrange() takes 1 to 3 arguments")
        a0: int = e_const_int(m, f, 0)
        b0: int = e_const_int(m, f, 0)
        st0: int = e_const_int(m, f, 1)
        if len(ar2) == 1:
            b0 = coerce(m, f, gen_expr(m, f, env, ar2[0]),
                        expr_type(m, env, ar2[0]), IR_INT)
        else:
            a0 = coerce(m, f, gen_expr(m, f, env, ar2[0]),
                        expr_type(m, env, ar2[0]), IR_INT)
            b0 = coerce(m, f, gen_expr(m, f, env, ar2[1]),
                        expr_type(m, env, ar2[1]), IR_INT)
            if len(ar2) == 3:
                st0 = coerce(m, f, gen_expr(m, f, env, ar2[2]),
                             expr_type(m, env, ar2[2]), IR_INT)
        return e_call_rt(m, f, "pa_random_randrange", IR_INT,
                         [e_const_int(m, f, 0), a0, b0, st0])
    # choice/sample/choices/gauss/expovariate/triangular (see the comment at the top of this section).
    if mod == "random" and rnd_extra_member(member):
        if member == "choice":
            return rnd_choice_call(m, f, env, n)
        if member in ("sample", "choices"):
            return rnd_sample_call(m, f, env, n, member)
        return rnd_float_call(m, f, env, n, member)
    # shuffle(x: list[object]) -- no conversion for list[T] -> list[object] (runtime
    # only takes the list pointer); the generic table coerce would misjudge, so emit as-is.
    if mod == "random" and member == "shuffle":
        ar: list[Node] = maybe_grp(n, "args:")
        if len(ar) != 1 or call_has_keywords(n) == 1:
            unsup("random.shuffle() takes exactly one argument")
        sty: str = expr_type(m, env, ar[0])
        if sty != "unknown" and not sty.startswith("list["):
            unsup("native 调用实参类型 " + sty + " -> list[object]")
        sv: int = gen_expr(m, f, env, ar[0])
        e_call_rt_void(m, f, "pa_random_gshuffle", [sv])
        return e_const_none(m, f)
    return -1


# Reuse the ordinary unary lowering so registered dunders and primitive numeric
# conversions have the same calling convention for both spellings.
def operator_unary(member: str) -> str:
    if member == "neg":
        return "-"
    if member == "pos":
        return "+"
    if member in ("inv", "invert"):
        return "~"
    if member == "not_":
        return "not"
    if member in ("abs", "truth"):
        return member
    return ""


def operator_unary_node(n: Node, op: str) -> Node:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1 or call_has_keywords(n) == 1:
        unsup("operator unary arguments")
    if op in ("abs", "truth"):
        out: Node = new_node("CALL", "Call")
        out.line = n.line
        nm: str = "abs" if op == "abs" else "bool"
        one_group(out, "func:", new_node("LEAF", "Name(" + nm + ")"))
        one_group(out, "args:", args[0])
        return out
    un: Node = new_node("BIN", "UnaryOp(" + op + ")")
    un.line = n.line
    un.kids.append(args[0])
    return un


# operator module generic members: binary/comparison members are transformed into
# ordinary AST nodes per the kBin/kCmp tables and reuse existing lowering (arg
# evaluation order matches a function call: left arg first); contains takes the
# container first and getitem the base first, each via its own special path;
# itemgetter synthesizes a closure (env cell holds int keys, getter body does
# index.get(obj, key)).
def op_bin_tok_of(member: str) -> str:
    if member == "add":
        return "+"
    if member == "sub":
        return "-"
    if member == "mul":
        return "*"
    if member == "truediv":
        return "/"
    if member == "floordiv":
        return "//"
    if member == "mod":
        return "%"
    if member == "pow":
        return "**"
    if member == "and_":
        return "&"
    if member == "or_":
        return "|"
    if member == "xor":
        return "^"
    if member == "lshift":
        return "<<"
    if member == "rshift":
        return ">>"
    if member == "concat":
        return "+"
    return ""


def op_cmp_label_of(member: str) -> str:
    i: int = relation_kind(member)
    return RELATIONS[i].token if i >= 0 else ""


def operator_special_member(nm: str) -> bool:
    if operator_unary(nm) != "":
        return True
    if op_bin_tok_of(nm) != "":
        return True
    if op_cmp_label_of(nm) != "":
        return True
    if nm in ("is_", "is_not"):
        return True
    if nm in ("index", "length_hint"):
        return True
    if nm in ("setitem", "delitem"):
        return True
    if nm in ("contains", "getitem"):
        return True
    return nm == "itemgetter"


def op_import_ty(member: str) -> str:
    # Global type text for from-import binding names.
    if op_bin_tok_of(member) != "":
        return "func(unknown, unknown) -> unknown"
    if op_cmp_label_of(member) != "":
        return "func(unknown, unknown) -> bool"
    if member in ("is_", "is_not"):
        return "func(unknown, unknown) -> bool"
    if member in ("truth", "not_"):
        return "func(unknown) -> bool"
    if operator_unary(member) != "":
        return "func(unknown) -> unknown"
    if member == "index":
        return "func(unknown) -> int"
    if member == "length_hint":
        return "func(unknown, int=?) -> int"
    if member == "setitem":
        return "func(unknown, unknown, unknown) -> None"
    if member == "delitem":
        return "func(unknown, unknown) -> None"
    if member in ("contains", "getitem"):
        return "func(unknown, unknown) -> unknown"
    if member == "itemgetter":
        return "func(*unknown) -> unknown"
    return ""


def op_scan_import(imports_ctx: PyImportContext, st: Node, i: int, name: str) -> int:
    # from operator import <member>: register the global type + call-site alias (no IR).
    ty: str = op_import_ty(name)
    if ty == "":
        return 0
    bind: str = name
    if i < len(st.imp_names):
        bind = st.imp_names[i]
    mod_glob_add(imports_ctx, bind, "operator", name, NATIVE_FUNCTION, ty)
    return 1


def op_args(n: Node, member: str, cnt: int) -> list[Node]:
    if call_has_keywords(n) == 1:
        unsup("operator." + member + "() does not take keyword arguments")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != cnt:
        unsup("operator." + member + "() expects " + str(cnt) + " arguments")
    return args


def op_bin_node(n: Node, member: str, tok: str) -> Node:
    args: list[Node] = op_args(n, member, 2)
    out: Node = new_node("BIN", "BinOp(" + tok + ")")
    out.line = n.line
    out.kids.append(args[0])
    out.kids.append(args[1])
    return out


def op_cmp_node(n: Node, member: str, label: str) -> Node:
    args: list[Node] = op_args(n, member, 2)
    out: Node = new_node("CMP", "Compare")
    out.line = n.line
    out.kids.append(args[0])
    out.kids.append(args[1])
    out.labels.append(label)
    return out


def op_getitem_node(n: Node) -> Node:
    args: list[Node] = op_args(n, "getitem", 2)
    out: Node = new_node("BIN", "Subscript")
    out.line = n.line
    out.kids.append(args[0])
    out.kids.append(args[1])
    return out


def op_getitem_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    return gen_expr(m, f, env, op_getitem_node(n))


def op_contains_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # operator.contains(cont, item): arg evaluation order = container before element (function call convention).
    args: list[Node] = op_args(n, "contains", 2)
    ct: str = expr_type(m, env, args[0])
    cv: int = gen_expr(m, f, env, args[0])
    it: str = expr_type(m, env, args[1])
    iv: int = gen_expr(m, f, env, args[1])
    return contains_emit(m, f, it, ct, iv, cv, "in")


def op_abs_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # abs branch (cannot rewrite as a call to the name abs: a from-import-bound abs
    # is this very function, which would recurse).
    args: list[Node] = op_args(n, "abs", 1)
    aty: str = expr_type(m, env, args[0])
    if aty == "complex":
        return e_call_rt(m, f, "pa_complex_abs", IR_FLOAT, [gen_expr(m, f, env, args[0])])
    dv: int = gen_dunder_unary_named(m, f, env, args[0], aty, "__abs__")
    if dv >= 0:
        return dv
    av: int = gen_expr(m, f, env, args[0])
    if aty == IR_FLOAT:
        return e_call_rt(m, f, "pa_math_fabs", IR_FLOAT, [av])
    if aty == "big":
        rv: int = e_call_rt(m, f, "pa_big_abs", "big", [av])
        rc_temp_push(m, f, rv)
        return rv
    if aty != IR_INT and aty != IR_BOOL:
        unsup("operator.abs() on " + aty)
    return e_call_rt(m, f, "pa_abs_i64", IR_INT, [av])


def op_itemgetter_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Synthesize a getter function + pa_closure_new; keys stored in env cells.
    if call_has_keywords(n) == 1:
        unsup("operator.itemgetter() does not take keyword arguments")
    args: list[Node] = maybe_grp(n, "args:")
    if not args:
        unsup("operator.itemgetter() expects at least 1 argument")
    kvals: list[int] = []
    ktys: list[str] = []
    i: int = 0
    while i < len(args):
        aty: str = expr_type(m, env, args[i])
        if aty != IR_INT:
            unsup("operator.itemgetter() only supports int keys")
        kvals.append(gen_expr(m, f, env, args[i]))
        ktys.append(aty)
        i += 1
    fidx: int = len(m.funcs)
    gty: str = "func(unknown) -> unknown"
    if len(kvals) > 1:
        gty = "func(unknown) -> tuple[unknown, ...]"
    g: IrFn = IrFn(fidx, "__pa_itemgetter_" + str(fidx), "unknown")
    m.funcs.append(g)
    fn_new_block(g, "entry")
    fn_switch(g, 0)
    s_obj: int = fn_slot_new(g, "unknown")
    g.params.append(s_obj)
    g.param_ty.append("unknown")
    g.pnames.append("s0")
    s_env: int = fn_slot_new(g, "unknown")
    g.env_slot = s_env
    g.ownership.borrow(s_env)
    saved: int = m.cur_line
    m.cur_line = n.line
    mark: int = e_call_rt(m, g, "pa_rc_mark", IR_INT, [])
    p0: int = e_load_slot(m, g, s_obj, "unknown")
    rc_inc_unknown(m, g, p0)
    envv: int = e_load_slot(m, g, s_env, "unknown")
    obj: int = e_load_slot(m, g, s_obj, "unknown")
    vals: list[int] = []
    i = 0
    while i < len(kvals):
        cell: int = e_field_get(m, g, envv, 16 + 8 * i, "list[unknown]")
        z0: int = e_const_int(m, g, 0)
        key: int = e_index_get(m, g, cell, z0, "unknown")
        val: int = e_index_get(m, g, obj, key, "unknown")
        rc_inc_unknown(m, g, val)
        vals.append(val)
        i += 1
    retv: int = vals[0]
    if len(vals) > 1:
        # Emit the tuple vreg type text as tuple[unknown, ...] (asm rebuilds the owner
        # kind from the element domain; a bare unknown text is rejected by tuple_owner_kind).
        tup: int = e_tuple_new(m, g, vals, "tuple[unknown, ...]")
        rc_temp_push(m, g, tup)
        rc_inc(m, g, tup)
        rc_cleanup(m, g, mark)
        retv = tup
    old: int = e_load_slot(m, g, s_obj, "unknown")
    rc_dec_unknown(m, g, old)
    z9: int = e_const_int(m, g, 0)
    e_store_slot(m, g, s_obj, z9)
    e_return(m, g, retv)
    m.cur_line = saved
    code: int = builder_def(m, f, IR_INT, rec_reference("func.code", fidx))
    ncap: int = e_const_int(m, f, len(kvals))
    cl: int = e_call_rt(m, f, "pa_closure_new", gty, [code, ncap])
    rc_temp_push(m, f, cl)
    i = 0
    while i < len(kvals):
        cty: str = "list[" + ktys[i] + "]"
        cellv: int = e_list_new(m, f, [kvals[i]], cty)
        rc_temp_push(m, f, cellv)
        rc_inc(m, f, cellv)
        e_field_set(m, f, cl, 16 + 8 * i, cellv)
        i += 1
    return cl
