# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

def is_heap(imports_ctx: PyImportContext, ty: str) -> bool:
    # typing annotation aliases (Any/Dict/List/... global slot type text is the alias
    # itself) are heap values (release_globals emits pa_rc_dec).
    if typing_alias_heap(ty) == 1:
        return True
    # Optional exception ("Exception | None") is heap-checked by its inner type.
    p0: int = ty.find(" | None")
    t0: str = ty
    if p0 >= 0:
        t0 = ty[:p0]
    if source_heap_shape(t0) == 1:
        return True
    if is_exc_name(t0):
        # Exception values (flat or rich exception instances) are heap.
        return True
    # Value-type structs are RC heap objects (hidden RC header before payload; ptr[struct] is not).
    if struct_find(imports_ctx.semantic.c_imports, t0) >= 0:
        return True
    if t0 in imports_ctx.registry.declared:
        return True
    # Pure Python stdlib module classes (queue.Queue/io.StringIO/...) and module exception
    # classes are RC heap objects (slots/temp stack/globals treat them as heap).
    # Ambiguous short names (-2) do not identify a layout, but still denote heap objects.
    if pymodcls_by_ty(imports_ctx, t0) != -1:
        return True
    # Native module classes (datetime/timedelta/pathlib.Path/re.Pattern/re.Match/
    # collections.deque) are heap, including Optional forms like re.Match | None.
    if natcls_is_heap_ty(t0):
        return True
    return False

def ty_func(params: list[str], ret: str) -> str:
    s: str = "func("
    i: int = 0
    while i < len(params):
        if i > 0:
            s += ", "
        s += params[i]
        i += 1
    s += ") -> "
    s += ret
    return s

def value_func_ty(m: IrMod, env: Env, nm: str) -> str:
    # Static type of local/global function-value variables (func(...) -> R text); else "".
    t: str = comp_slot_ty_find(m, nm)
    vi: int = env.find(nm)
    if t == "" and vi >= 0:
        t = env.tys[vi]
    elif t == "":
        gi: int = gfind(m, nm)
        if gi >= 0:
            t = m.globals_t[gi]
    if t[0:5] == "func(":
        return t
    return ""
def float_ir_text(v: float) -> str:
    # const.float text matches the IR dump format("{}", double): shortest round-trip
    # decimal, fixed or scientific whichever is shorter (fixed on ties), exponent at
    # least two digits with sign. Split pa str(float) (CPython repr, same digits) into
    # digits/decpt and re-layout by the to_chars rules.
    # math.inf / math.nan constants use "inf"/"-inf"/"nan" (bit patterns in
    # asm_analysis.f64_bits).
    if v != v:
        return "nan"
    if v > 1.7976931348623157e308:
        return "inf"
    if v < -1.7976931348623157e308:
        return "-inf"
    neg: bool = False
    x: float = v
    if v < 0.0:
        neg = True
        x = 0.0 - v
    if x == 0.0:
        # Negative zero (-0.0 < 0.0 is False) formats as "-0".
        s0: str = str(v)
        if len(s0) > 0 and s0[0] == "-":
            return "-0"
        return "0"
    s: str = str(x)
    epos: int = s.find("e")
    ex: int = 0
    mant: str = s
    if epos >= 0:
        mant = s[0:epos]
        ex = int(s[epos + 1:len(s)])
    dot: int = mant.find(".")
    ip: str = mant
    fp: str = ""
    if dot >= 0:
        ip = mant[0:dot]
        fp = mant[dot + 1:len(mant)]
    digits: str = ip + fp
    decpt: int = len(ip) + ex
    zi: int = 0
    while zi + 1 < len(digits) and digits[zi] == "0":
        zi += 1
    digits = digits[zi:len(digits)]
    decpt = decpt - zi
    while len(digits) > 1 and digits[len(digits) - 1] == "0":
        digits = digits[0:len(digits) - 1]
    n: int = len(digits)
    fixed: str = ""
    kz: int = 0
    if decpt <= 0:
        fixed = "0."
        while kz < 0 - decpt:
            fixed += "0"
            kz += 1
        fixed += digits
    elif decpt >= n:
        fixed = digits
        while kz < decpt - n:
            fixed += "0"
            kz += 1
    else:
        fixed = digits[0:decpt] + "." + digits[decpt:n]
    sci: str = digits[0:1]
    if n > 1:
        sci += "." + digits[1:n]
    sci += "e"
    es: int = decpt - 1
    if es < 0:
        sci += "-"
        es = 0 - es
    else:
        sci += "+"
    if es < 10:
        sci += "0"
    sci += str(es)
    out: str = fixed
    if len(sci) < len(fixed):
        out = sci
    if neg:
        return "-" + out
    return out

def is_num_ty(t: str) -> int:
    if t == IR_INT or t == IR_BOOL or t == IR_FLOAT or t == "u64":
        return 1
    # Fixed-width integers (i8..u32/u64) are numeric scalars.
    if is_fixed_wide_ty(t):
        return 1
    return 0

def is_fp_ty_l(t: str) -> bool:
    return t == IR_FLOAT

def arith_ty(lt: str, rt: str, op: str) -> str:
    # usual arithmetic conversions: + - * // % ** yield float when either side is
    # float; true division / is always float. bool/float mixing is rejected by typecheck.
    if op == "/":
        return IR_FLOAT
    # Integer arithmetic/bitwise ops with either side big keep result big
    # (promote: big with any numeric -> big; / is always float).
    if lt == "big" or rt == "big":
        return "big"
    if is_fp_ty_l(lt) or is_fp_ty_l(rt):
        if lt == IR_BOOL or rt == IR_BOOL:
            unsup("bool/float arithmetic")
        return IR_FLOAT
    # Bitwise/shift integer promotion: & | ^ take the promoted width type;
    # << >> follow the left operand type (C rule).
    if op in ("&", "|", "^"):
        return int_promote_ty(lt, rt)
    if op in ("<<", ">>"):
        if fixed_width_of(lt) > 0:
            return lt
        return IR_INT
    return int_promote_ty(lt, rt)

def big_from_i64(m: IrMod, f: IrFn, v: int) -> int:
    # int/bool -> big via pa_big_from_i64; the new heap value enters the temp stack.
    r: int = e_call_rt(m, f, "pa_big_from_i64", "big", [v])
    rc_temp_push(m, f, r)
    return r

def big_from_u64(m: IrMod, f: IrFn, v: int) -> int:
    r: int = e_call_rt(m, f, "pa_big_from_u64", "big", [v])
    rc_temp_push(m, f, r)
    return r

def big_from_f64(m: IrMod, f: IrFn, v: int) -> int:
    # float -> big truncates toward zero like int(float) (pa_big_from_f64).
    r: int = e_call_rt(m, f, "pa_big_from_f64", "big", [v])
    rc_temp_push(m, f, r)
    return r

def big_to(m: IrMod, f: IrFn, v: int, to_ty: str) -> int:
    # big source branch: converting out of big is not a machine-word pass-through.
    if to_ty == IR_INT or to_ty == IR_BOOL:
        return e_call_rt(m, f, "pa_big_to_i64", IR_INT, [v])
    # Fixed-width target: BigToI64 then convert to the target width.
    if is_fixed_wide_ty(to_ty):
        w0: int = e_call_rt(m, f, "pa_big_to_i64", IR_INT, [v])
        return builder_def(m, f, to_ty, rec_unary("convert", w0))
    if to_ty == "u64":
        w: int = e_call_rt(m, f, "pa_big_to_i64", IR_INT, [v])
        return builder_def(m, f, "u64", rec_unary("convert", w))
    if to_ty == IR_FLOAT:
        return e_call_rt(m, f, "pa_big_to_f64", IR_FLOAT, [v])
    if to_ty == IR_STR:
        r: int = e_call_rt(m, f, "pa_big_str", IR_STR, [v])
        rc_temp_push(m, f, r)
        return r
    if to_ty == "big":
        return v
    unsup("big -> " + to_ty + " conversion")
    return v

def dyn_meta_enable(scope_ctx: PyImportContext, ci: int, need_dict: int) -> None:
    # The class table resets per module; field encoding is a module-level switch,
    # dict inheritance follows instance layout.
    for cl in scope_ctx.registry.items:
        cl.dyn_meta = 1
        if need_dict == 1:
            if ci < 0 or cl.cid == ci:
                cl.needs_dict = 1
            for base in cl.mro:
                if base == ci:
                    cl.needs_dict = 1


def ty_opt_inner(ty: str) -> str:
    # Optional text form "X | None" -> X; non-Optional returns "".
    if len(ty) > 7 and ty.endswith(" | None"):
        return ty[0:len(ty) - 7]
    return ""

def ty_opt_strip(ty: str) -> str:
    # Optional inner type for value dispatch (narrowed expr static type is T, but IR
    # vreg/slot type stays "T | None"); affects dispatch only, not IR type text.
    oi: str = ty_opt_inner(ty)
    if oi != "":
        return oi
    return ty

def split_container_args(ty: str) -> tuple[str, list[str]] | None:
    prefixes: tuple[str, ...] = ("list[", "set[", "dict[", "tuple[")
    p: str = ""
    i: int = 0
    while i < len(prefixes):
        if ty.startswith(prefixes[i]) and ty.endswith("]"):
            p = prefixes[i]
            break
        i += 1
    if p == "":
        return None
    inner: str = ty[len(p):len(ty) - 1]
    args: list[str] = []
    start: int = 0
    depth: int = 0
    j: int = 0
    while j < len(inner):
        c: str = inner[j]
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
        elif c == "," and depth == 0:
            args.append(inner[start:j].strip())
            start = j + 1
        j += 1
    args.append(inner[start:].strip())
    return p, args

def is_dynamic_container_element_ty(ty: str) -> bool:
    if ty == "unknown" or ty == "object":
        return True
    inner: str = ty_opt_inner(ty)
    return inner == "unknown" or inner == "object"

def is_numeric_optional_element_ty(ty: str) -> bool:
    inner: str = ty_opt_inner(ty)
    return inner != "" and inner != IR_INT and is_num_ty(inner) == 1

def dynamic_numeric_optional_container_guard_args(
        from_ty: str, to_ty: str) -> tuple[int, int, int] | None:
    # Runtime checks only elements with real None tags/mixed ownership; Optional[int]
    # shares the pa_dyn_none() singleton with the dynamic domain (excludes IR_INT), only
    # Optional[bool]/Optional[float] sentinel slots need guarding. Nested containers need
    # element-wise/recursive rebuild (container ABI/RC scope).
    src: str = ty_opt_inner(from_ty) or from_ty
    dst: str = ty_opt_inner(to_ty) or to_ty
    sa = split_container_args(src)
    da = split_container_args(dst)
    if sa is None or da is None or sa[0] != da[0]:
        return None
    kind: str = sa[0]
    if kind == "list[":
        if len(sa[1]) != 1 or len(da[1]) != 1:
            return None
        if (is_dynamic_container_element_ty(sa[1][0]) and
                is_numeric_optional_element_ty(da[1][0])):
            return (0, 0, 1)
        return None
    if kind == "set[":
        if len(sa[1]) != 1 or len(da[1]) != 1:
            return None
        if (is_dynamic_container_element_ty(sa[1][0]) and
                is_numeric_optional_element_ty(da[1][0])):
            return (1, 1, 0)
        return None
    if kind == "tuple[":
        if len(sa[1]) < 1 or len(da[1]) < 1:
            return None
        if (is_dynamic_container_element_ty(sa[1][0]) and
                is_numeric_optional_element_ty(da[1][0])):
            return (0, 0, 1)
        return None
    if kind == "dict[":
        if len(sa[1]) != 2 or len(da[1]) != 2:
            return None
        check_keys: int = 0
        check_values: int = 0
        if (is_dynamic_container_element_ty(sa[1][0]) and
                is_numeric_optional_element_ty(da[1][0])):
            check_keys = 1
        if (is_dynamic_container_element_ty(sa[1][1]) and
                is_numeric_optional_element_ty(da[1][1])):
            check_values = 1
        if check_keys != 0 or check_values != 0:
            return (1, check_keys, check_values)
    return None

def tuple_elem_kind(imports_ctx: PyImportContext, ts: list[str]) -> int:
    # list_kind (Tuple branch): elements unknown -> 3 / heap -> 1 / scalar -> 0; mixed -> 2.
    k: int = 3
    i: int = 0
    while i < len(ts):
        t: str = ts[i]
        o: int = 3
        if t not in ("", "unknown"):
            if is_heap(imports_ctx, t) == 1:
                o = 1
            else:
                o = 0
        if i == 0:
            k = o
        elif o != k:
            return 2
        i += 1
    return k

def tuple_convert(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # Element-wise tuple rebuild: same-arity fixed tuples with differing element types
    # do index.get.unchecked -> coerce -> tuple.new per element; the new tuple owns
    # element refs (fresh values defer take, heap values retain).
    fe: list[str] = m.semantic.types.tuple_elements(from_ty)
    te: list[str] = m.semantic.types.tuple_elements(to_ty)
    te, out_ty = tuple_box_targets(m, fe, te, to_ty)
    if out_ty == "":
        return v
    if len(fe) != len(te) or len(fe) == 0:
        return v
    if fe[len(fe) - 1] == "..." or te[len(te) - 1] == "...":
        # Variadic tuples (tuple[T, ...]) skip element-wise rebuild.
        return v
    differs: bool = False
    i: int = 0
    while i < len(fe):
        if fe[i] != te[i]:
            differs = True
        i += 1
    if not differs:
        return v
    kind: int = tuple_elem_kind(m.imports, te)
    # Two passes: first read each element (vreg type = source element type), then
    # coerce to the target element type with ownership accounting.
    raw: list[int] = []
    i: int = 0
    while i < len(fe):
        iv: int = e_const_int(m, f, i)
        raw.append(e_index_get_unchecked(m, f, v, iv, fe[i]))
        i += 1
    vals: list[int] = []
    fresh_vals: list[int] = []
    i = 0
    while i < len(fe):
        if fe[i] != te[i] and decl_container_kind(fe[i]) != 0 and decl_container_kind(te[i]) != 0:
            check_dynamic_list_alias(fe[i], te[i])
            ev: int = bind_coerce_ty(m, f, raw[i], fe[i], te[i])
        else:
            ev = coerce_receiver(m, f, raw[i], fe[i], te[i])
        if kind != 0:
            if fresh_take(f, ev) == 1:
                fresh_vals.append(ev)
            else:
                evt: str = fn_vty(f, ev)
                if is_heap(m.imports, evt) == 1:
                    rc_inc(m, f, ev)
                elif evt in ("unknown", ""):
                    rc_inc_unknown(m, f, ev)
        vals.append(ev)
        i += 1
    tv: int = e_tuple_new(m, f, vals, out_ty)
    rc_temp_push(m, f, tv)
    i = 0
    while i < len(fresh_vals):
        rc_temp_take(m, f, fresh_vals[i])
        i += 1
    return tv

def coerce_receiver(m: IrMod, f: IrFn, v: int, src: str, dst: str) -> int:
    check_int_list_words(m, f, v, src, dst)
    # Inferred loop slots may carry arbitrary words; decode only at a typed boundary.
    if m.policy.dynamic_values and src == "unknown":
        if dst == IR_INT:
            return e_call_rt(m, f, "pa_any_to_i64", IR_INT, [v])
        if dst == IR_BOOL:
            return e_call_rt(m, f, "pa_truth_unknown", IR_BOOL, [v])
    return coerce(m, f, v, src, dst)


def coerce_index_i64(m: IrMod, f: IrFn, v: int, src: str) -> int:
    # Container indices are integer-only; unknown sources reject float/str at runtime by tag.
    if m.policy.dynamic_values and src == "unknown":
        return e_call_rt(m, f, "pa_any_index_i64", IR_INT, [v])
    return coerce(m, f, v, src, IR_INT)


def decl_container_kind(t: str) -> int:
    if ty_is_list_ty(t) == 1:
        return 1
    if ty_is_dict_ty(t):
        return 2
    if ty_is_set_ty(t):
        return 3
    if ty_is_tuple_ty(t) == 1:
        return 4
    return 0


def decl_scalar_primitive(t: str) -> int:
    # Basic scalars (numeric/text/big/fixed-width) mismatched with containers must be
    # rejected; class instances and other user values keep the lenient path.
    if t == IR_INT or t == IR_BOOL or t == IR_FLOAT or t == IR_STR or t == "bytes":
        return 1
    if t == "big" or t == "complex" or t == IR_NONE:
        return 1
    if is_fixed_wide_ty(t):
        return 1
    return 0


def decl_container_open(t: str) -> int:
    # Bare containers / unknown-element inference holes: container family differences
    # belong to inference, do not reject.
    k: int = decl_container_kind(t)
    if k == 1:
        e: str = t[5:len(t) - 1]
        return 1 if e == "" or e == "unknown" else 0
    if k == 2:
        parts: list[str] = ty_split_top(dict_inner_ty(t))
        if len(parts) < 2:
            return 1
        if parts[0] == "" or parts[1] == "" or parts[0] == "unknown" or parts[1] == "unknown":
            return 1
        return 0
    if k == 3:
        e2: str = t[4:len(t) - 1]
        return 1 if e2 == "" or e2 == "unknown" else 0
    if k == 4:
        if t.find("unknown") >= 0:
            return 1
        parts2: list[str] = ty_split_top(t[6:len(t) - 1])
        if len(parts2) == 0:
            return 1
        i: int = 0
        while i < len(parts2):
            if parts2[i] == "" or parts2[i] == "unknown":
                return 1
            i += 1
        return 0
    return 0


def decl_dyn_dict_reason(t: str) -> str:
    parts: list[str] = ty_split_top(dict_inner_ty(t))
    if len(parts) < 2:
        return ""
    rk: str = decl_dyn_elem_reason(parts[0], "dict_key")
    if rk != "":
        return rk
    return decl_dyn_elem_reason(parts[1], "dict_value")


def decl_dyn_tuple_reason(t: str) -> str:
    if t.find("...") >= 0:
        return ""
    parts: list[str] = ty_split_top(t[6:len(t) - 1])
    i: int = 0
    while i < len(parts):
        r: str = decl_dyn_elem_reason(parts[i], "tuple")
        if r != "":
            return r
        i += 1
    return ""


def decl_dyn_elem_reason(src_elem: str, family: str) -> str:
    # Whether an element keeps its representation/identity losslessly when entering the
    # dynamic domain (unknown). list[float] has the elem_kind=4 tag plus dynamic view
    # boxing; dict/set/tuple and list[bool] lack per-element domain tags and must be rejected.
    if src_elem == "" or src_elem == "unknown":
        return ""
    if family == "list":
        if src_elem == IR_FLOAT:
            return ""
        if src_elem == IR_BOOL:
            return "bool list element cannot be widened to a dynamic list without boxing"
        if ty_is_list_ty(src_elem) == 1:
            return decl_dyn_elem_reason(src_elem[5:len(src_elem) - 1], "list")
        if ty_is_dict_ty(src_elem):
            return decl_dyn_dict_reason(src_elem)
        if ty_is_set_ty(src_elem):
            return decl_dyn_elem_reason(src_elem[4:len(src_elem) - 1], "set")
        if ty_is_tuple_ty(src_elem) == 1:
            return decl_dyn_tuple_reason(src_elem)
        return ""
    if family == "dict_key":
        if src_elem == IR_FLOAT or src_elem == IR_BOOL:
            return "float/bool dict key cannot be widened to a dynamic key domain"
        if (ty_is_list_ty(src_elem) == 1 or ty_is_dict_ty(src_elem) or
                ty_is_set_ty(src_elem) or ty_is_tuple_ty(src_elem) == 1):
            return "container dict key cannot be widened to a dynamic key domain"
        return ""
    if family == "dict_value" or family == "set":
        if src_elem == IR_FLOAT:
            return "float " + family + " element cannot be widened to dynamic without a representation tag"
        if src_elem == IR_BOOL:
            return "bool " + family + " element cannot be widened to dynamic without boxing"
        if ty_is_list_ty(src_elem) == 1:
            return decl_dyn_elem_reason(src_elem[5:len(src_elem) - 1], "list")
        if ty_is_dict_ty(src_elem):
            return decl_dyn_dict_reason(src_elem)
        if ty_is_set_ty(src_elem):
            return decl_dyn_elem_reason(src_elem[4:len(src_elem) - 1], "set")
        if ty_is_tuple_ty(src_elem) == 1:
            return decl_dyn_tuple_reason(src_elem)
        return ""
    if family == "tuple":
        # Fixed tuples rebuild/box per element via tuple_convert; scalar widening is lossless.
        if src_elem == IR_FLOAT or src_elem == IR_BOOL:
            return ""
        if ty_is_list_ty(src_elem) == 1:
            return decl_dyn_elem_reason(src_elem[5:len(src_elem) - 1], "list")
        if ty_is_dict_ty(src_elem):
            return decl_dyn_dict_reason(src_elem)
        if ty_is_set_ty(src_elem):
            return decl_dyn_elem_reason(src_elem[4:len(src_elem) - 1], "set")
        if ty_is_tuple_ty(src_elem) == 1:
            return decl_dyn_tuple_reason(src_elem)
        return ""
    return ""


def bad_decl_elem_cross(src_elem: str, dst_elem: str, family: str) -> str:
    if src_elem == dst_elem or src_elem == "" or dst_elem == "":
        return ""
    if src_elem == "unknown":
        if family == "list" and dst_elem in (IR_FLOAT, IR_BOOL, "big"):
            return "dynamic list elements require explicit conversion"
        return ""
    if dst_elem == "unknown":
        return decl_dyn_elem_reason(src_elem, family)
    return bad_decl_cross(src_elem, dst_elem)


def bad_decl_cross(src: str, dst: str) -> str:
    # Cross-domain mismatch predicate at explicit annotation boundaries: non-empty
    # string = rejection reason, empty = allow existing conversion. Exempts unknown/
    # union/Optional/container holes and numeric widening (int->float, int->big).
    if src == dst or src == "" or dst == "":
        return ""
    if src == "unknown" or dst == "unknown":
        return ""
    if ty_union_domain(src) == 1 or ty_union_domain(dst) == 1:
        return ""
    if ty_opt_inner(src) != "" or ty_opt_inner(dst) != "":
        return ""
    sk: int = decl_container_kind(src)
    dk: int = decl_container_kind(dst)
    if sk != 0 or dk != 0:
        if src == IR_NONE:
            # Assigning None to an annotated container is the documented clear semantics.
            return ""
        if sk == 0:
            if decl_scalar_primitive(src) == 1:
                return "scalar assigned to container type"
            return ""
        if dk == 0:
            return "container assigned to scalar type"
        if sk != dk:
            if decl_container_open(dst) == 1:
                return ""
            return "container kind mismatch"
        if sk == 1:
            return bad_decl_elem_cross(src[5:len(src) - 1], dst[5:len(dst) - 1], "list")
        if sk == 2:
            sp: list[str] = ty_split_top(dict_inner_ty(src))
            dp: list[str] = ty_split_top(dict_inner_ty(dst))
            if len(sp) < 2 or len(dp) < 2:
                return ""
            rk: str = bad_decl_elem_cross(sp[0], dp[0], "dict_key")
            if rk != "":
                return rk
            return bad_decl_elem_cross(sp[1], dp[1], "dict_value")
        if sk == 3:
            return bad_decl_elem_cross(src[4:len(src) - 1], dst[4:len(dst) - 1], "set")
        if sk == 4:
            if src.find("...") >= 0 or dst.find("...") >= 0:
                return ""
            sp2: list[str] = ty_split_top(src[6:len(src) - 1])
            dp2: list[str] = ty_split_top(dst[6:len(dst) - 1])
            if len(sp2) != len(dp2):
                return ""
            i: int = 0
            while i < len(sp2):
                # Nested containers in tuples stay lenient: context inference of empty-list
                # holes may produce a nested container type different from the declaration.
                if decl_container_kind(sp2[i]) == 0 and decl_container_kind(dp2[i]) == 0:
                    rt: str = bad_decl_elem_cross(sp2[i], dp2[i], "tuple")
                    if rt != "":
                        return rt
                i += 1
            return ""
    if src == IR_NONE and dst != IR_NONE:
        return "None assigned to non-optional type"
    s_txt: bool = src == IR_STR or src == "bytes"
    d_txt: bool = dst == IR_STR or dst == "bytes"
    if s_txt and is_num_ty(dst) == 1:
        return "str/bytes assigned to numeric type"
    if d_txt and is_num_ty(src) == 1:
        return "numeric type assigned to str/bytes (use str())"
    if src == IR_FLOAT and (dst == IR_INT or dst == IR_BOOL or is_fixed_wide_ty(dst)):
        return "implicit float to int narrowing (use int())"
    return ""


def decl_cross_guard(src: str, dst: str, where: str) -> None:
    why: str = bad_decl_cross(src, dst)
    if why != "":
        unsup("declared type mismatch at " + where + ": " + src + " -> " + dst + " (" + why + ")")


def fn_ast_node(m: IrMod, f: IrFn) -> Node:
    # FUNCDEF node of the current source function/method; empty Node for synthetic
    # forwarders or when not found.
    if f.idx <= 0:
        return Node()
    if f.is_method == 1:
        i: int = 0
        while i < len(m.imports.registry.items):
            ci: Cls = m.imports.registry.items[i]
            j: int = 0
            while j < len(ci.methods) and j < len(ci.method_defs):
                if f.label == ci.name + "_" + ci.methods[j] + "_" + str(f.idx):
                    return ci.method_defs[j]
                j += 1
            i += 1
        return Node()
    n: int = len(m.fn_nodes)
    if len(m.fn_expected) < n:
        n = len(m.fn_expected)
    if len(m.fn_names) < n:
        n = len(m.fn_names)
    i = 0
    while i < n:
        if m.fn_expected[i] == f.idx and f.label == m.fn_names[i] + "_" + str(f.idx):
            return m.fn_nodes[i]
        i += 1
    return Node()


def check_list_actual(m: IrMod, f: IrFn, env: Env, value: Node, src: str, dst: str) -> None:
    if src != dst and ty_is_dict_ty(src) and ty_is_dict_ty(dst):
        if not dict_alias_conflict(src, dst):
            return
        if value.kind == "LABELED" and value.head == "Dict":
            return
        if is_name_expr(value) and (not name_declared_ann(m, f, env, head_args(value.head))
                                    or name_bare_container_ann(m, f, head_args(value.head))):
            return
        unsup("int list cannot share storage with a mutable dynamic list")
        return
    # Only check existing constrained aliases. Literals have no old alias; open lists may widen on write.
    if not list_alias_conflict(src, dst):
        return
    if value.kind == "SEQ" and value.head == "List":
        if dst.startswith("list[list["):
            for item in value.kids:
                check_list_actual(m, f, env, item, expr_type(m, env, item), dst[5:len(dst) - 1])
        return
    if is_name_expr(value) and (not name_declared_ann(m, f, env, head_args(value.head))
                                or name_bare_container_ann(m, f, head_args(value.head))):
        return
    check_dynamic_list_alias(src, dst)


def check_dynamic_list_param(m: IrMod, f: IrFn, env: Env, fn: Node, name: str,
                             value: Node, src: str, dst: str) -> None:
    if list_alias_conflict(src, dst) or (src != dst and ty_is_dict_ty(src) and ty_is_dict_ty(dst)):
        for arg in fn.args_info:
            if arg.name == name and lh_ann_explicit_unknown(arg.ann) == 1:
                check_list_actual(m, f, env, value, src, dst)
                return


def param_explicit_ann(n: Node, name: str) -> int:
    # Explicit annotation on a param: -1 not a param of this function, 0 unannotated, 1 annotated.
    if n.kind == "":
        return -1
    i: int = 0
    while i < len(n.args_info):
        if n.args_info[i].name == name:
            if n.args_info[i].ann.kind != "":
                return 1
            if i < len(n.pannot) and n.pannot[i].kind != "":
                return 1
            return 0
        i += 1
    return -1


def name_declared_ann(m: IrMod, f: IrFn, env: Env, nm: str) -> bool:
    # Whether a variable is constrained by an explicit annotation (distinguishes
    # unannotated params/locals rebound).
    pe: int = param_explicit_ann(fn_ast_node(m, f), nm)
    if pe >= 0:
        return pe == 1
    if fn_slot_find(f, nm) < 0 and (nm in m.annotated_globals or nm in env.declared_globals):
        return nm in m.annotated_globals
    return env_ann_has(env, nm)


def coerce_declared(m: IrMod, f: IrFn, v: int, src: str, dst: str, declared: int,
                    check: int = 1, where: str = "declaration") -> int:
    # Only explicit annotation/declaration boundaries unbox to the target type; inferred
    # slots keep dynamic values. check controls only the cross-domain precheck.
    if declared == 1:
        if check == 1:
            if list_int_alias_conflict(src, dst):
                unsup("int list cannot share storage with a mutable dynamic list")
            decl_cross_guard(src, dst, where)
        return coerce_receiver(m, f, v, src, dst)
    return coerce(m, f, v, src, dst)

def self_ann_in_stmts(stmts: list[Node], attr: str) -> bool:
    # Whether the method body (including nested branch/loop/exception blocks) has
    # self.<attr>: T explicit annotation.
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and attr_self_name(tg[0]) == attr:
                return True
        if st.kind in ("IF", "WHILE", "FOR", "TRY", "WITH", "MATCH"):
            g: int = 0
            while g < len(st.groups):
                lab: str = st.groups[g].label
                if lab in ("", "body:", "orelse:", "finally:") or lab.startswith("except "):
                    if self_ann_in_stmts(st.groups[g].kids, attr):
                        return True
                g += 1
            if st.kind == "TRY" and self_ann_in_stmts(st.elsebody, attr):
                return True
        i += 1
    return False


def cls_self_field_ann(bc: Cls, attr: str) -> bool:
    i: int = 0
    while i < len(bc.method_defs):
        if self_ann_in_stmts(grp(bc.method_defs[i], "body:"), attr):
            return True
        i += 1
    return False


def cls_field_annotated(scope_ctx: PyImportContext, ci: int, attr: str) -> int:
    # Object field writes unbox by declared type only when the field has an explicit
    # annotation; implicit fields like self.x = 0 may be rebound to unknown.
    mro: list[int] = scope_ctx.registry.items[ci].mro
    j: int = 0
    while j < len(mro):
        bc: Cls = scope_ctx.registry.items[mro[j]]
        k: int = bc.pre_field_n
        while k < len(bc.fields):
            if bc.fields[k] == attr:
                if k < bc.pre_field_n + bc.own_field_n:
                    return 1
                return 1 if cls_self_field_ann(bc, attr) else 0
            k += 1
        j += 1
    return 1

def coerce(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # Conversion order: numerics and class pointers, container type holes, dynamic
    # boxing/unboxing, big ints, optionals, paths. Union types share the unknown domain
    # (machine word pass-through / float boxing). Value-type struct assign/pass/return
    # always copies the payload (even for identical structs); the copy is a new heap
    # value entering the temp stack and taken by the slot store.
    if struct_find(m.semantic.c_imports, from_ty) >= 0 and struct_find(m.semantic.c_imports, to_ty) >= 0:
        copy_op: Rec = rec_unary("struct.copy", v)
        copy_op.operands.immediate = str(struct_size(m.semantic.c_imports, to_ty))
        cp: int = builder_def(m, f, to_ty, copy_op)
        rc_temp_push(m, f, cp)
        return cp
    if ty_union_domain(from_ty) == 1 and from_ty != "unknown":
        from_ty = "unknown"
    if ty_union_domain(to_ty) == 1 and to_ty != "unknown":
        to_ty = "unknown"
    container_guard = dynamic_numeric_optional_container_guard_args(from_ty, to_ty)
    if container_guard is not None:
        e_call_rt(
            m, f, "pa_dyn_optional_container_guard", IR_INT,
            [v,
             e_const_int(m, f, container_guard[0]),
             e_const_int(m, f, container_guard[1]),
             e_const_int(m, f, container_guard[2])])
    if from_ty == to_ty:
        return v
    if (from_ty == "slice" and to_ty == "unknown") or (from_ty == "unknown" and to_ty == "slice"):
        return v
    # Numeric scalars (fixed-width targets always Convert; float from fixed-width
    # Convert; otherwise same-domain pass-through, else convert).
    if is_num_ty(from_ty) == 1 and is_num_ty(to_ty) == 1:
        if to_ty == "u64":
            return builder_def(m, f, "u64", rec_unary("convert", v))
        # Fixed-width integer targets (incl. u64) always emit Convert (truncate + extend
        # to width); the only narrow-width landing point.
        if is_fixed_wide_ty(to_ty):
            return builder_def(m, f, to_ty, rec_unary("convert", v))
        if to_ty == IR_FLOAT and is_fixed_wide_ty(from_ty):
            return builder_def(m, f, to_ty, rec_unary("convert", v))
        fi: int = 1
        if from_ty == IR_FLOAT:
            fi = 0
        ti: int = 1
        if to_ty == IR_FLOAT:
            ti = 0
        if fi == ti:
            # int/bool (incl. fixed-width -> int, int -> bool) bit patterns are canonical: no op.
            return v
        return builder_def(m, f, to_ty, rec_unary("convert", v))
    # Class pointer assign/pass emits no instruction (ABI is an 8-byte heap pointer;
    # typecheck fixes unknown union slots by first static type, lower stores directly).
    if ty_is_cls(m.imports, from_ty) and ty_is_cls(m.imports, to_ty):
        return v
    # Containers with unknown element domain are typecheck holes; assigning to a
    # concrete-element container emits no instruction (same 8-byte heap pointer;
    # assignable allows unknown -> any).
    if from_ty[0:5] == "list[" and to_ty[0:5] == "list[":
        if from_ty[5:len(from_ty) - 1] == "unknown":
            return v
    # dict unknown holes (dict[unknown,int] from defaultdict(int)) assigning to concrete
    # key/value types emit no instruction (same heap pointer).
    if from_ty[0:5] == "dict[" and to_ty[0:5] == "dict[":
        if m.semantic.types.dict_key(from_ty) == "unknown" or m.semantic.types.dict_value(from_ty) == "unknown":
            return v
    # Reverse direction: concrete-element containers passed to bare-list params
    # (list[unknown] in module interfaces) also emit no instruction.
    if to_ty[5:len(to_ty) - 1] == "unknown":
        return v
    fi_r: str = from_ty[5:len(from_ty) - 1]
    ti_r: str = to_ty[5:len(to_ty) - 1]
    if fi_r.startswith("list[") and ti_r.startswith("list["):
        if fi_r[5:len(fi_r) - 1] == "unknown" or ti_r[5:len(ti_r) - 1] == "unknown":
            return v
    # Same-family set/dict/tuple container pointer assign/pass emits no instruction.
    if ty_is_set_ty(from_ty) and ty_is_set_ty(to_ty):
        return v
    if ty_is_dict_ty(from_ty) and ty_is_dict_ty(to_ty):
        return v
    if ty_is_tuple_ty(from_ty) == 1 and ty_is_tuple_ty(to_ty) == 1:
        # Fixed tuples with same arity but differing element types must rebuild per element.
        return tuple_convert(m, f, v, from_ty, to_ty)
    # unknown domain (in/out): float boxes into unknown, other machine words pass through.
    if from_ty == "unknown" or to_ty == "unknown":
        if to_ty == "unknown" and m.policy.dynamic_values:
            # Dynamic scalar normalization: None/bool entering unknown use singleton boxes,
            # integers (including 0) stay raw machine words; non-numeric sources (Optional
            # non-numerics, 0 null pointers leaking into static classes) turn 0 into a None box.
            if from_ty == IR_NONE:
                return e_call_rt(m, f, "pa_dyn_none", "unknown", [])
            if from_ty == IR_BOOL:
                return e_call_rt(m, f, "pa_dyn_bool", "unknown", [v])
            fb_d: str = ty_opt_inner(from_ty)
            if fb_d == "":
                fb_d = from_ty
            if fb_d != "unknown" and fb_d != "big" and fb_d != "complex" and is_num_ty(fb_d) == 0:
                nv_d: int = e_call_rt(m, f, "pa_dyn_from_optional", "unknown", [v])
                if fresh_take(f, v) == 1:
                    fresh_add(f, nv_d)
                return nv_d
        if from_ty == "unknown" and m.policy.dynamic_values:
            to_o: str = ty_opt_inner(to_ty)
            if to_o != "":
                # Only true Optional targets decode nullable slots (Optional[int] uses the
                # pa_dyn_none() singleton; Optional[bool]/Optional[float] have no None tag
                # and raise TypeError on None). Non-Optional targets keep the old path:
                # dynamic container indices and widening-inferred slots cannot be forced here.
                tb_d: str = to_o
                if tb_d != "unknown" and tb_d != "big" and tb_d != "complex" and is_num_ty(tb_d) == 1:
                    if tb_d == IR_FLOAT:
                        nv_num: int = e_call_rt(m, f, "pa_dyn_to_optional_f64", IR_FLOAT, [v])
                        return coerce(m, f, nv_num, IR_FLOAT, to_ty)
                    want_bool: int = 1 if tb_d == IR_BOOL else (2 if tb_d == IR_INT else 0)
                    nv_i: int = e_call_rt(
                        m, f, "pa_dyn_to_optional_scalar", IR_INT,
                        [v, e_const_int(m, f, want_bool)])
                    return coerce(m, f, nv_i, IR_INT, to_ty)
                if tb_d != "unknown" and tb_d != "big" and tb_d != "complex" and is_num_ty(tb_d) == 0:
                    if tb_d == IR_STR:
                        nv_o: int = e_call_rt(m, f, "pa_dyn_to_optional_str", to_ty, [v])
                    else:
                        nv_o = e_call_rt(m, f, "pa_dyn_to_optional", to_ty, [v])
                    if fresh_take(f, v) == 1:
                        fresh_add(f, nv_o)
                    return nv_o
            elif is_num_ty(to_ty) == 0 and to_ty != "big" and to_ty != "complex":
                nv_n: int = e_call_rt(m, f, "pa_dyn_to_optional", to_ty, [v])
                if fresh_take(f, v) == 1:
                    fresh_add(f, nv_n)
                return nv_n
        if from_ty == IR_FLOAT and to_ty == "unknown":
            bx: int = e_call_rt(m, f, "pa_any_from_f64", "unknown", [v])
            rc_temp_push_unknown(m, f, bx)
            return bx
        if from_ty == "unknown" and to_ty == IR_FLOAT:
            return e_call_rt(m, f, "pa_any_to_f64", IR_FLOAT, [v])
        if to_ty == "big":
            # unknown -> big via AnyToBig (runtime dispatch by i64/f64/str tag)
            # -> push_temp + fresh (def_heap + push_temp).
            ab: int = e_call_rt(m, f, "pa_any_to_big", "big", [v])
            rc_temp_push(m, f, ab)
            return ab
        return v
    # big target/source branches of convert_to.
    if to_ty == "big":
        if from_ty == "u64":
            return big_from_u64(m, f, v)
        if from_ty == IR_FLOAT:
            return big_from_f64(m, f, v)
        if from_ty == IR_INT or from_ty == IR_BOOL:
            return big_from_i64(m, f, v)
        if from_ty == IR_STR:
            # str -> big parses as decimal (BigFromStr(v, 10); def_heap result enters
            # temp stack + fresh_vregs).
            bs: int = e_call_rt(m, f, "pa_big_from_str", "big", [v, e_const_int(m, f, 10)])
            rc_temp_push(m, f, bs)
            return bs
        unsup("coerce " + from_ty + " -> big @line " + str(m.cur_line))
    if from_ty == "big":
        return big_to(m, f, v, to_ty)
    # complex is not a machine-word pass-through (16-byte heap object). For complex
    # targets int/bool/float -> pa_complex_new(float(v), 0.0) (def_heap = fresh, temp stack).
    if to_ty == "complex":
        if from_ty == "complex":
            return v
        cf: int = coerce(m, f, v, from_ty, IR_FLOAT)
        cr: int = e_call_rt(m, f, "pa_complex_new", "complex",
                            [cf, e_const_float(m, f, 0.0)])
        rc_temp_push(m, f, cr)
        return cr
    if from_ty == "complex" and to_ty == IR_BOOL:
        # complex -> bool via pa_complex_truth.
        return e_call_rt(m, f, "pa_complex_truth", IR_BOOL, [v])
    # Optional unwrapping (from side first, then to side; None literals are not unwrapped).
    fo: str = ty_opt_inner(from_ty)
    if fo != "":
        to2: str = ty_opt_inner(to_ty)
        if to2 == "":
            to2 = to_ty
        if fo == "unknown":
            return coerce_receiver(m, f, v, fo, to2)
        return coerce(m, f, v, fo, to2)
    to3: str = ty_opt_inner(to_ty)
    if to3 != "":
        if from_ty == IR_NONE:
            if to3 == IR_INT and m.policy.dynamic_values:
                return e_call_rt(m, f, "pa_dyn_none", to_ty, [])
            return v
        return coerce(m, f, v, from_ty, to3)
    # Path -> str (path-like protocol branch).
    if to_ty == IR_STR and from_ty == "pathlib.Path":
        ps: int = e_call_rt(m, f, "pa_path_str", IR_STR, [v])
        rc_temp_push(m, f, ps)
        return ps
    # Either side non-numeric -> pass through unchanged (pointer/integer machine words).
    if is_num_ty(from_ty) == 0 or is_num_ty(to_ty) == 0:
        return v
    unsup("coerce " + from_ty + " -> " + to_ty + " @line " + str(m.cur_line))
    return v

def explicit_convert(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # Explicit int(x)/float(x) conversion: emit convert when IR types differ
    # (bool -> int too); same types (int(int), float(float)) emit nothing.
    if from_ty == to_ty:
        return v
    return builder_def(m, f, to_ty, rec_unary("convert", v))

def vs(v: int) -> str:
    return "%" + str(v)


def sup_ty_extra(scope_ctx: PyImportContext, t: str) -> bool:
    # Two legal signature-surface forms (params/returns/class members/module globals):
    # * unknown: decoded explicit object/Any annotation (8-byte machine word, heap probed
    #   as unknown; unmodeled value ops still fail closed in expr_type/coerce).
    # * range[T]: RC heap value from pa_range_new (len/index/iteration modeled, is_heap same).
    if t == "unknown":
        return True
    if t == "range" or t.startswith("range["):
        return True
    # Class object value type type[C] (runtime class object pointer, 8-byte heap value).
    if t.startswith("type[") and len(t) > 6 and t[len(t) - 1] == "]":
        if cls_find(scope_ctx, t[5:len(t) - 1]) >= 0:
            return True
    return False


def ann_sub_extra(bn: str) -> str:
    # collections.deque element type is erased in IR type text (type_name =
    # "collections.deque"); deque[int]/Deque[str] decode to the same text.
    if bn in ("deque", "Deque"):
        return "collections.deque"
    return ""


# In-process metadata handoff (state invisible to the IR dump):
# (1) SLUNK: per-function base-slot slot_unknown. Frame scan uses
#     !owned && (slot_unknown || type is unknown); heap slots that received a
#     non-heap/unknown source also set it. Needed for exact -O2 reconstruction.
# (2) VMP: per-function base-vreg maybe-pointer bit. Ghost vregs whose defining
#     instruction was removed by -O2 still narrow the temp-area scan bitmap.
# The original function owns its base facts. Inlining adds overrides without
# modifying these lists, including register holes left by dead code.


def lower_ty_maybe_pointer(t: str) -> int:
    # maybe_pointer type surface (unknown/BoundMethod/StructPtr; Optional recurses to inner).
    t2: str = t
    k: int = 0
    while k + 7 <= len(t2):
        if t2[k:k + 7] == " | None":
            t2 = t2[0:k]
            k = -1
            break
        k += 1
    if t2 == "unknown":
        return 1
    if t2[0:4] == "ptr[" or t2 == "ptr":
        return 1
    if t2[0:7] == "method ":
        return 1
    return 0


def lower_store_slot_idx(rec: Rec) -> int:
    if rec.op == "store.slot":
        return rec.operands.slot
    return -1


def lower_frame_facts(m: IrMod) -> None:
    i: int = 0
    while i < len(m.funcs):
        of: IrFn = m.funcs[i]
        frame: FrameFacts = m.facts.frames[i]
        # store_slot unknown -> known-type upgrade history bit (typecheck declares loop
        # targets unknown; lower sets slot_unknown on first known write; invisible in IR
        # text). Observable sources: (1) in-function for-gen loop targets with slot type
        # None; (2) in-function user-class iteration targets (for.iter legacy setjmp path,
        # __next__ dynamic dispatch). Module-level loop targets live in globals (no slot),
        # so entry __pa_main is excluded.
        su: list[int] = []
        s = 0
        while s < len(of.slot_ty):
            u: int = 0
            if s < len(of.ownership.dynamic) and of.ownership.dynamic[s] == 1:
                u = 1
            su.append(u)
            s += 1
        b: int = 0
        while b < len(of.blocks):
            nm: str = of.blocks[b].name
            gen_loop: int = nm.find("for.gen.body")
            it_loop: int = nm.find("for.iter.fetch")
            if gen_loop >= 0 or it_loop >= 0:
                first_s: int = -1
                last_s: int = -1
                for in2 in of.blocks[b].insts:
                    if in2.op == "store.slot":
                        sidx: int = lower_store_slot_idx(in2)
                    else:
                        sidx = -1
                    if sidx >= 0:
                        if first_s < 0:
                            first_s = sidx
                        last_s = sidx
                tgt: int = -1
                if gen_loop >= 0:
                    tgt = first_s
                    if tgt >= 0 and tgt < len(of.slot_ty):
                        if of.slot_ty[tgt] != "None" and of.slot_ty[tgt] != "unknown":
                            tgt = -1
                else:
                    tgt = last_s
                    if of.idx == 0:
                        tgt = -1
                if tgt >= 0 and tgt < len(su):
                    su[tgt] = 1
            b += 1
        frame.unknown = su
        v: int = 0
        while v < len(of.vtypes):
            frame.maybe_ptr.append(lower_ty_maybe_pointer(of.vtypes[v]))
            v += 1
        v = 0
        while v < of.nv:
            nn2: int = 0
            if v < len(of.vnn):
                nn2 = of.vnn[v]
            frame.nonnegative.append(nn2)
            v += 1
        i += 1


def lower_nn_int_text(t: str) -> int:
    # Decimal text of const.int (optional minus) -> int64 value (only used for >= 0 checks).
    neg: bool = False
    i: int = 0
    if len(t) > 0 and t[0] == "-":
        neg = True
        i = 1
    val: int = 0
    while i < len(t):
        c: str = t[i]
        if c < "0" or c > "9":
            break
        val = val * 10 + (ord(c) - 48)
        i += 1
    if neg:
        val = 0 - val
    return val


def lower_nn_of_body(f: IrFn, rec: Rec) -> int:
    # Only earlier definitions can prove non-negativity at this point.
    op: str = rec.op
    if op == "const.int":
        if lower_nn_int_text(rec.operands.immediate) >= 0:
            return 1
        return 0
    if op == "len":
        return 1
    if op == "bin.and" or op == "bin.shr" or op == "bin.mod":
        if len(rec.uses) != 2:
            return 0
        a: int = rec.uses[0]
        b: int = rec.uses[1]
        n: int = len(f.vnn)
        if op == "bin.mod":
            if b >= 0 and b < n and f.vnn[b] == 1:
                return 1
            return 0
        if a >= 0 and a < n and f.vnn[a] == 1:
            return 1
        if op == "bin.shr":
            return 0
        if b >= 0 and b < n and f.vnn[b] == 1:
            return 1
        return 0
    return 0
