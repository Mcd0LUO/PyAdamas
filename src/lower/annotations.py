# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Annotation shape decoding and name resolution only; downstream sup_ty whitelists
# still decide whether a decoded type is supported (unsupported types fail closed).
ANN_BARE_TYS: list[str] = [
    "object|unknown", "Any|unknown", "unknown|unknown", "complex|complex",
    "range|range[int]", "bytearray|bytes", "i64|int", "long|int", "buffer|buffer[float]",
    "char|i8", "short|i16", "uchar|u8", "ushort|u16", "uint|u32", "ulong|u64",
    "bytes|bytes", "u64|u64", "big|big",
    "ptr|ptr", "float32|float",
    "u8|u8", "i8|i8", "u16|u16", "i16|i16", "u32|u32", "i32|i32",
    "list|list[unknown]", "dict|dict[unknown, unknown]",
    "tuple|tuple[unknown, ...]", "set|set[unknown]",
    "List|list[unknown]", "Dict|dict[unknown, unknown]",
    "Tuple|tuple[unknown, ...]", "Set|set[unknown]",
    "Iterator|unknown", "Iterable|unknown", "Sequence|unknown",
    "memoryview|unknown", "type|unknown",
    # Builtin file annotation maps to IR heap type 'file'.
    "file|file",
    "slice|slice",
]
ANN_ALIAS_BASE: list[str] = [
    "List|list", "Dict|dict", "Tuple|tuple", "Set|set", "FrozenSet|set",
]
ANN_GEN_ELT: list[str] = ["Generator|generator", "AsyncGenerator|generator"]
ANN_IMP_TYS: list[str] = [
    "deque|collections.deque", "Path|pathlib.Path", "datetime|datetime",
    "timedelta|timedelta", "struct_time|time.struct_time",
    "stat_result|os.stat_result", "uname_result|posix.uname_result",
    "sys_flags|sys.flags", "float_info|sys.float_info",
    "Random|random.Random", "Popen|subprocess.Popen",
    "CompletedProcess|subprocess.CompletedProcess",
    "StringIO|unknown", "BytesIO|BytesIO", "Pattern|re.Pattern",
    "Match|re.Match", "Lock|Lock", "Queue|Queue",
]
ANN_ATTR_TYS: list[str] = [
    "re.Pattern|re.Pattern", "re.Match|re.Match", "io.StringIO|unknown",
    "io.BytesIO|BytesIO", "threading.Lock|Lock", "queue.Queue|Queue",
    "asyncio.Lock|Lock", "collections.deque|collections.deque",
    "subprocess.CompletedProcess|subprocess.CompletedProcess",
    "subprocess.Popen|subprocess.Popen", "random.Random|random.Random",
    "time.struct_time|time.struct_time", "os.stat_result|os.stat_result",
    "posix.uname_result|posix.uname_result", "sys.flags|sys.flags",
    "sys.float_info|sys.float_info",
]


def ann_tbl_find(tbl: list[str], key: str) -> str:
    i: int = 0
    while i < len(tbl):
        row: str = tbl[i]
        p: int = row.find("|")
        if p >= 0 and row[:p] == key:
            return row[p + 1:]
        i += 1
    return ""


def ann_split_bar(text: str) -> list[str]:
    # Split top-level '|' respecting [] () {} nesting.
    out: list[str] = []
    cur: str = ""
    depth: int = 0
    i: int = 0
    while i < len(text):
        c: str = text[i]
        if c in ("[", "(", "{"):
            depth += 1
        elif c in ("]", ")", "}"):
            depth -= 1
        if c == "|" and depth == 0:
            out.append(strip_sp_l(cur))
            cur = ""
        else:
            cur += c
        i += 1
    out.append(strip_sp_l(cur))
    return out


def ann_name_ty(imports_ctx: PyImportContext, nm: str) -> str:
    # Returns '' for unmodeled annotation names (caller fails closed).
    if nm == "int":
        return IR_INT
    if nm == "bool":
        return IR_BOOL
    if nm == "str":
        return IR_STR
    if nm == "float":
        return IR_FLOAT
    if nm == "None":
        return IR_NONE
    if ty_is_cls(imports_ctx, nm):
        return nm
    if struct_find(imports_ctx.semantic.c_imports, nm) >= 0:
        return nm
    t: str = ann_tbl_find(ANN_BARE_TYS, nm)
    if t != "":
        return t
    # Imported module classes are valid annotations; functions/constants return ''.
    rfr: PySymbolBinding = pymod_from_row(imports_ctx, nm)
    if rfr.kind > 0:
        if rfr.kind == 3:
            if rfr.mod == "collections.abc":
                return "unknown"
            cci_r: int = pymodcls_of_attr(imports_ctx, rfr.mod, rfr.member)
            if cci_r >= 0:
                return imports_ctx.layouts[cci_r].ty
            return pymodcls_type(rfr.mod, rfr.member)
        return ""
    ci: int = pymodcls_by_ty(imports_ctx, nm)
    if ci >= 0:
        return imports_ctx.layouts[ci].ty
    return ann_tbl_find(ANN_IMP_TYS, nm)


def ann_text_ty(imports_ctx: PyImportContext, txt: str) -> str:
    # Forward-reference string annotations support names and top-level '|' unions.
    return ann_text_join(imports_ctx, txt)


def ann_attr_ty(imports_ctx: PyImportContext, n: Node) -> str:
    if not is_attribute_expr(n) or len(n.kids) != 1:
        unsup("annotation " + n.head)
    mod: str = mod_node_module(imports_ctx, n.kids[0])
    # Pure-Python module classes take priority over conservative ANN_ATTR_TYS placeholders.
    modp: str = pymod_node_module(imports_ctx, n.kids[0])
    if modp != "":
        nmp: str = n.head[11:len(n.head) - 1]
        pci_p: int = pymodcls_of_attr(imports_ctx, modp, nmp)
        if pci_p >= 0:
            return imports_ctx.layouts[pci_p].ty
    if mod != "":
        nm: str = n.head[11:len(n.head) - 1]
        at1: str = ann_async_attr_ty(mod, nm)
        if at1 != "":
            return at1
        t: str = ann_tbl_find(ANN_ATTR_TYS, mod + "." + nm)
        if t != "":
            return t
    unsup("annotation " + n.head)
    return ""


def ann_tuple_ty(imports_ctx: PyImportContext, arg: Node) -> str:
    parts: list[Node] = []
    if arg.kind == "SEQ" and arg.head == "Tuple":
        parts = arg.kids
    else:
        parts.append(arg)
    if len(parts) == 2 and parts[1].kind == "LEAF" and parts[1].head == "Constant(Ellipsis)":
        return "tuple[" + ann_ty(imports_ctx, parts[0]) + ", ...]"
    txt: str = "tuple["
    i: int = 0
    while i < len(parts):
        if i > 0:
            txt += ", "
        txt += ann_ty(imports_ctx, parts[i])
        i += 1
    return txt + "]"


def ann_sub_ty(imports_ctx: PyImportContext, n: Node) -> str:
    if len(n.kids) != 2:
        unsup("annotation Subscript")
    base: Node = n.kids[0]
    arg: Node = n.kids[1]
    asub: str = ann_async_sub_ty(imports_ctx, base, arg)
    if asub != "":
        return asub
    if not is_name_expr(base):
        unsup("annotation " + base.head)
    bn: str = head_args(base.head)
    if bn == "ptr":
        if is_name_expr(arg):
            pn: str = ptr_elem_norm(head_args(arg.head))
            if pn != "":
                return "ptr[" + pn + "]"
        return "ptr[" + ann_ty(imports_ctx, arg) + "]"
    if bn == "Chan":
        return "chan[" + ann_ty(imports_ctx, arg) + "]"
    if bn == "Optional":
        return ann_ty(imports_ctx, arg) + " | None"
    if bn == "Union":
        outer: list[Node] = []
        if arg.kind == "SEQ" and arg.head == "Tuple":
            outer = arg.kids
        else:
            outer.append(arg)
        return ann_union_list_join(imports_ctx, outer)
    if bn == "Callable":
        if arg.kind != "SEQ" or arg.head != "Tuple" or len(arg.kids) != 2:
            unsup("annotation Callable shape")
        pk: Node = arg.kids[0]
        if pk.kind != "SEQ" or pk.head != "List":
            return "unknown"
        ps: list[str] = []
        i3: int = 0
        while i3 < len(pk.kids):
            ps.append(ann_ty(imports_ctx, pk.kids[i3]))
            i3 += 1
        return ty_func(ps, ann_ty(imports_ctx, arg.kids[1]))
    gen: str = ann_tbl_find(ANN_GEN_ELT, bn)
    if gen != "":
        if arg.kind == "SEQ" and arg.head == "Tuple" and len(arg.kids) > 0:
            return gen + "[" + ann_ty(imports_ctx, arg.kids[0]) + "]"
        return gen + "[" + ann_ty(imports_ctx, arg) + "]"
    canon: str = bn
    al: str = ann_tbl_find(ANN_ALIAS_BASE, bn)
    if al != "":
        canon = al
    if canon == "list":
        return "list[" + ann_ty(imports_ctx, arg) + "]"
    if canon == "set":
        return "set[" + ann_ty(imports_ctx, arg) + "]"
    if canon == "dict":
        if arg.kind != "SEQ" or arg.head != "Tuple" or len(arg.kids) != 2:
            unsup("dict annotation shape")
        return "dict[" + ann_ty(imports_ctx, arg.kids[0]) + ", " + ann_ty(imports_ctx, arg.kids[1]) + "]"
    if canon == "tuple":
        return ann_tuple_ty(imports_ctx, arg)
    if bn == "Future":
        return "unknown"
    if ann_sub_extra(bn) != "":
        return ann_sub_extra(bn)
    unsup("annotation " + bn + "[...]")
    return ""


def ann_ty(imports_ctx: PyImportContext, n: Node) -> str:
    # Empty annotation node means absent annotation (''), not an unmodeled annotation.
    if n.kind == "":
        return ""
    if n.kind == "LEAF":
        h: str = n.head
        if h.startswith("Name("):
            t: str = ann_name_ty(imports_ctx, head_args(h))
            if t == "":
                unsup("annotation " + h)
            return t
        if h == "Constant(None)":
            return IR_NONE
        if h.startswith("Constant("):
            inner: str = h[9:len(h) - 1]
            t2: str = ann_text_ty(imports_ctx, decode_str_inner(inner[1:len(inner) - 1]))
            if t2 == "":
                unsup("annotation " + h)
            return t2
        unsup("annotation " + h)
    if n.kind == "BIN":
        h2: str = n.head
        if h2 == "Subscript":
            return ann_sub_ty(imports_ctx, n)
        if h2 == "BinOp(|)":
            return ann_union_join(ann_ty(imports_ctx, n.kids[0]), ann_ty(imports_ctx, n.kids[1]))
        if h2.startswith("Attribute(."):
            return ann_attr_ty(imports_ctx, n)
        unsup("annotation " + h2)
    unsup("annotation")
    return ""


def container_elem_ty(imports_ctx: PyImportContext, ty: str) -> str:
    if ty_is_list_ty(ty) == 1 and len(ty) > 6:
        inner: str = imports_ctx.semantic.types.list_element(ty)
        if inner in ("int", "bool", "str", "float") or is_fixed_wide_ty(inner):
            return inner
        if inner in ("tstring.interpolation", "tstring.template"):
            return inner
        if generator_elem_ty(inner) != "" or inner.startswith("asyncgen[") or inner.startswith("coroutine["):
            return inner
        if inner.startswith("func(") or inner == "vthread" or inner.startswith("chan["):
            return inner
        if ty_is_cls(imports_ctx, inner) or ty_is_list_ty(inner) == 1 or ty_is_dict_ty(inner) or ty_is_tuple_ty(inner) == 1 or inner == "bytes":
            return inner
        if pymodcls_is_ty(imports_ctx, inner):
            return inner
    return ""


def sup_ty(imports_ctx: PyImportContext, t: str) -> int:
    if t == "vthread" or t.startswith("chan["):
        return 1
    if natcls_is_ty(t) or t == IR_STRUCT_TIME or t == IR_STAT_RESULT or t == "posix.uname_result" or t == "sys.flags" or t == "sys.float_info":
        return 1
    if t == IR_INT or t == IR_BOOL or t == IR_STR or t == IR_NONE or t == IR_FLOAT:
        return 1
    if sup_ty_union_ok(imports_ctx, t):
        return 1
    if t.startswith("buffer[") or t == "bytes" or t == "u64" or t == "big":
        return 1
    if t == "ptr":
        return 1
    if t.startswith("ptr[") and t[len(t) - 1:len(t)] == "]":
        pi: str = t[4:len(t) - 1]
        if pi == "f32" or pi == "float32":
            return 1
        return sup_ty(imports_ctx, pi)
    if t == IR_FILE or t == "slice":
        return 1
    if is_fixed_wide_ty(t):
        return 1
    # complex is accepted in signatures only; value operations fail closed in expr_type.
    if t == "complex":
        return 1
    if t.startswith("func("):
        return 1
    if sig_heap_ok(t):
        return 1
    if ty_is_list_ty(t) == 1:
        li: str = imports_ctx.semantic.types.list_element(t)
        if sup_ty(imports_ctx, li) == 1 or li == "unknown":
            return 1
        return 0
    if ty_is_tuple_ty(t) == 1:
        es: list[str] = imports_ctx.semantic.types.tuple_elements(t)
        # tuple[T, ...] is recognized in signatures; indexing/iteration fail closed in expr_type.
        if len(es) == 2 and es[1] == "...":
            if sup_ty(imports_ctx, es[0]) == 1 or es[0] == "unknown":
                return 1
            return 0
        i: int = 0
        while i < len(es):
            if sup_ty(imports_ctx, es[i]) == 0:
                return 0
            i += 1
        return 1
    if ty_is_dict_ty(t):
        ps: list[str] = ty_split_top(t[5:len(t) - 1])
        # Allowed dict keys: str, int, bool, fixed ints, float (key_kind=2), and class instances (key_kind=3).
        if len(ps) == 2 and sup_ty(imports_ctx, ps[1]) == 1:
            if (ps[0] == IR_STR or ps[0] == IR_INT or ps[0] == IR_BOOL or
                    ps[0] == IR_FLOAT or is_fixed_wide_ty(ps[0])):
                return 1
        if len(ps) == 2 and (ps[0] == "unknown" or ps[0] == IR_STR or ps[0] == IR_INT or
                           ps[0] == IR_BOOL or ps[0] == IR_FLOAT or is_fixed_wide_ty(ps[0])):
            if ps[1] == "unknown" or sup_ty(imports_ctx, ps[1]) == 1:
                return 1
        if len(ps) == 2 and (ty_is_cls(imports_ctx, ps[0]) or pymodcls_is_ty(imports_ctx, ps[0])):
            if ps[1] == "unknown" or sup_ty(imports_ctx, ps[1]) == 1:
                return 1
        return 0
    if ty_is_set_ty(t):
        si: str = imports_ctx.semantic.types.set_element(t)
        if sup_ty(imports_ctx, si) == 1 or si == "unknown":
            return 1
        return 0
    # Optional[T] ('T | None') shares machine-word representation with T (None sentinel).
    oi: str = ty_opt_inner(t)
    if oi != "" and oi.find(" | ") < 0:
        if sup_ty(imports_ctx, oi) == 1:
            return 1
        return 0
    if struct_find(imports_ctx.semantic.c_imports, t) >= 0:
        return 1
    if ty_is_cls(imports_ctx, t) or sup_ty_extra(imports_ctx, t):
        return 1
    if pymodcls_is_ty(imports_ctx, t):
        return 1
    if natcls_is_ty(t):
        return 1
    return 0


def decode_str_inner(inner: str) -> str:
    # parser quote_str escapes only \", \\, \n, and \t.
    out: str = ""
    i: int = 0
    while i < len(inner):
        c: str = inner[i]
        if c == chr(92) and i + 1 < len(inner):
            nx: str = inner[i + 1]
            if nx == chr(92):
                out += chr(92)
            elif nx == chr(34):
                out += chr(34)
            elif nx == "n":
                out += chr(10)
            elif nx == "t":
                out += chr(9)
            else:
                unsup("unsupported escape in string literal")
            i += 2
        else:
            out += c
            i += 1
    return out



def decode_bytes_inner(inner: str) -> str:
    # Parser encodes bytes 128..255 as chr(57344+o); fail closed since IR strings are UTF-8.
    out: str = ""
    i: int = 0
    while i < len(inner):
        c: str = inner[i]
        o: int = ord(c)
        if o >= 128:
            unsup("non-ascii bytes literal")
        if c == chr(92) and i + 1 < len(inner):
            nx: str = inner[i + 1]
            if nx == chr(92):
                out += chr(92)
            elif nx == chr(34):
                out += chr(34)
            elif nx == "n":
                out += chr(10)
            elif nx == "t":
                out += chr(9)
            else:
                unsup("unsupported escape in bytes literal")
            i += 2
        else:
            out += c
            i += 1
    return out
