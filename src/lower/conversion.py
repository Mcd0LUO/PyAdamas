# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

# Type-only conversion rules. IR emission, diagnostics and ownership stay at the use site.

def is_num_ty(t: str) -> int:
    if t == IR_INT or t == IR_BOOL or t == IR_FLOAT or t == "u64":
        return 1
    # Fixed-width integers (i8..u32/u64) are numeric scalars.
    if is_fixed_wide_ty(t):
        return 1
    return 0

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
    return inner != "" and inner != IR_INT and not boxed_optional(ty) and is_num_ty(inner) == 1

def dynamic_numeric_optional_container_guard_args(
        from_ty: str, to_ty: str) -> tuple[int, int, int] | None:
    # Only legacy fixed-width numeric slots still lack a distinct None tag.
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


def actual_alias_action(src: str, dst: str, kind: str, head: str) -> str:
    # A literal has no existing alias, but its nested list elements may have one.
    if src != dst and ty_is_dict_ty(src) and ty_is_dict_ty(dst):
        if not dict_alias_conflict(src, dst) or (kind == "LABELED" and head == "Dict"):
            return "allow"
        return "check_name"
    if not list_alias_conflict(src, dst):
        return "allow"
    if kind == "SEQ" and head == "List":
        if dst.startswith("list[list["):
            return "elements"
        return "allow"
    return "check_name"


def numeric_needs_convert(src: str, dst: str, explicit: bool) -> bool:
    # Explicit casts also convert bool to int. Implicit integer words are already
    # canonical except when landing in a fixed width (truncate and extend).
    if src == dst:
        return False
    if explicit or dst == "u64" or is_fixed_wide_ty(dst):
        return True
    return (src == IR_FLOAT) != (dst == IR_FLOAT)


def dynamic_conversion_action(src: str, dst: str, dynamic_values: bool) -> str:
    # One side is unknown. Boxed optionals and container holes have precedence.
    if dynamic_values and dst == "unknown":
        if src == IR_NONE:
            return "pa_dyn_none"
        if src == IR_BOOL:
            return "pa_dyn_bool"
        base: str = ty_opt_strip(src)
        if base != "unknown" and base != "big" and base != "complex" and is_num_ty(base) == 0:
            return "pa_dyn_from_optional"
    if dynamic_values and src == "unknown":
        inner: str = ty_opt_inner(dst)
        if inner != "":
            if inner != "unknown" and inner != "big" and inner != "complex":
                if is_num_ty(inner) == 1:
                    # Only integer optionals share the dynamic None singleton.
                    if inner == IR_INT:
                        return "optional_int"
                    return "optional_scalar"
                if inner == IR_STR:
                    return "pa_dyn_to_optional_str"
                return "pa_dyn_to_optional"
        elif is_num_ty(dst) == 0 and dst != "big" and dst != "complex":
            return "pa_dyn_to_optional"
    if src == IR_FLOAT and dst == "unknown":
        return "pa_any_from_f64"
    if src == "unknown" and dst == IR_FLOAT:
        return "pa_any_to_f64"
    if dst == "big":
        return "pa_any_to_big"
    return "identity"
