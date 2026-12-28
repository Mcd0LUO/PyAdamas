# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Only load allowlisted stdlib bindings; resolve project decls from the source directory.
# Types/symbols belong to the module; link flags belong to the dependency closure.
CABI_MODULES: list[str] = ["_curlc", "_tempfilec", "_shutilc", "zlib", "cblas"]
CABI_LIBS: list[str] = ["curl", "z", "openblas"]
CABI_GLUE: list[str] = ["curl_glue.c", "tempfile_glue.c", "shutil_glue.c", "gzip_glue.c"]

def cabi_load_extern(m: IrMod, f: IrFn, enc: str) -> int:
    # Encoding "<kind>:<c_symbol>"; backend selects load width by kind.
    p: int = enc.find(":")
    if p <= 0 or p + 1 >= len(enc):
        unsup("cimport extern var encoding " + enc)
    kind: str = enc[0:p]
    sym: str = enc[p + 1:]
    if sym == "":
        unsup("cimport extern var symbol")
    gi: int = lower_symbol_index(m.facts.extern_vars, sym + "|" + kind)
    if kind.startswith("A"):
        # T[N] extern arrays use symbol address ("A" emits leaq instead of load).
        ety: str = cabi_elem_view_ir(cabi_array_elem_kind(kind))
        if ety == "":
            unsup("cimport extern array " + enc)
        return builder_def(m, f, "ptr[" + ety + "]", rec_reference("load.extern", gi))
    ty: str = cabi_type(kind)
    return builder_def(m, f, ty, rec_reference("load.extern", gi))


def cabi_store_extern(m: IrMod, f: IrFn, enc: str, v: int) -> None:
    p: int = enc.find(":")
    if p <= 0 or p + 1 >= len(enc):
        unsup("cimport extern var encoding " + enc)
    kind: str = enc[0:p]
    sym: str = enc[p + 1:]
    gi: int = lower_symbol_index(m.facts.extern_vars, sym + "|" + kind)
    if kind.startswith("A"):
        unsup("assignment to C array variable " + sym)
    store: Rec = rec_reference("store.extern", gi)
    store.uses.append(v)
    builder_emit(m, f, store)


def cabi_kind(table: CDeclarations, n: Node) -> str:
    if n.head == "Name(bool)":
        return "B"
    if n.head == "Name(int)":
        return "i"
    if n.head == "Name(int32)":
        return "d"
    if n.head == "Name(uint32)":
        return "u"
    if n.head == "Name(float32)":
        return "F"
    if n.head == "Name(char)" or n.head == "Name(int8)":
        return "x"
    if n.head == "Name(i8)":
        return "x"
    if n.head == "Name(uchar)" or n.head == "Name(uint8)":
        return "X"
    if n.head == "Name(u8)":
        return "X"
    if n.head == "Name(short)" or n.head == "Name(int16)":
        return "h"
    if n.head == "Name(i16)":
        return "h"
    if n.head == "Name(ushort)" or n.head == "Name(uint16)":
        return "H"
    if n.head == "Name(u16)":
        return "H"
    if n.head == "Name(uint64)":
        return "W"
    if n.head == "Name(ulong)":
        return "u" if table.long_bits == 32 else "W"
    if n.head == "Name(u64)":
        return "W"
    if n.head == "Name(int64)":
        return "i"
    if n.head == "Name(long)":
        return "d" if table.long_bits == 32 else "i"
    if n.head == "Name(float)":
        return "f"
    if n.head == "Name(str)":
        return "s"
    if n.head == "Constant(None)":
        return "v"
    if n.head == "Name(ptr)":
        return "b"
    if n.head[0:5] == "Name(" and head_args(n.head) in table.structs:
        # Laid-out structs use "@" expanded to "A<size>.<mask>;" in cabi_function.
        if struct_find(table, head_args(n.head)) >= 0:
            return "@"
        return "?"
    # Optional[str] maps to nullable char* (NULL <-> None).
    if n.kind == "BIN" and n.head == "Subscript" and len(n.kids) == 2:
        if n.kids[0].head == "Name(Callable)":
            return cabi_cb_kind(table, n)
        if n.kids[0].head == "Name(Optional)" and n.kids[1].head == "Name(str)":
            return "S"
        if n.kids[0].head == "Name(ptr)":
            # ptr[T] maps to C address (Optional[int]); list/bytes pass buffers at call sites.
            return "b"
        # Unmodeled declarations may coexist, but calling an unknown ABI must fail closed.
        return "?"
    return "?"


def cabi_cb_scalar_ok(k: str) -> bool:
    # Callbacks support only scalar and pointer params/results.
    if k in ("i", "d", "u", "x", "X"):
        return True
    if k in ("h", "H", "W", "f", "B", "b"):
        return True
    return False


def cabi_cb_kind(table: CDeclarations, n: Node) -> str:
    # Callable encodes as "C<2-digit argc><ret><args...>" for C-to-PyAdamas trampolines.
    if len(n.kids) != 2:
        unsup("cimport Callable shape")
    arg: Node = n.kids[1]
    if arg.kind != "SEQ" or arg.head != "Tuple" or len(arg.kids) != 2:
        unsup("cimport Callable needs the form Callable[[param, ...], ret]")
    plist: Node = arg.kids[0]
    if plist.kind != "SEQ" or plist.head != "List":
        unsup("cimport Callable parameter list must be a list")
    params: list[str] = []
    ni: int = 0
    nf: int = 0
    i: int = 0
    while i < len(plist.kids):
        k: str = cabi_kind(table, plist.kids[i])
        if not cabi_cb_scalar_ok(k) or k == "v":
            unsup("cimport callback parameter type not supported")
        if k == "f":
            nf += 1
        else:
            ni += 1
        params.append(k)
        i += 1
    ret: str = cabi_kind(table, arg.kids[1])
    if ret != "v" and not cabi_cb_scalar_ok(ret):
        unsup("cimport callback return type not supported")
    if ni > 6 or nf > 8:
        unsup("cimport callback has too many parameters (no stack-passed callback args)")
    if len(params) > 99:
        unsup("cimport callback has too many parameters")
    ntxt: str = str(len(params))
    if len(params) < 10:
        ntxt = "0" + ntxt
    out: str = "C" + ntxt + ret
    i = 0
    while i < len(params):
        out += params[i]
        i += 1
    return out


def cabi_sig_chunks(sig: str) -> list[str]:
    # Split ABI string: 1 char per scalar/ptr arg, 4+n chars per callback arg.
    body: str = sig[1:]
    if len(body) > 0 and body[len(body) - 1] == "V":
        body = body[0:len(body) - 1]
    out: list[str] = []
    i: int = 0
    while i < len(body):
        c: str = body[i]
        if c == "C":
            if i + 4 > len(body):
                unsup("cimport callback signature")
            d1: int = ord(body[i + 1]) - 48
            d2: int = ord(body[i + 2]) - 48
            if d1 < 0 or d1 > 9 or d2 < 0 or d2 > 9:
                unsup("cimport callback signature")
            n: int = d1 * 10 + d2
            if n > 99 or i + 4 + n > len(body):
                unsup("cimport callback signature")
            out.append(body[i:i + 4 + n])
            i += 4 + n
        else:
            out.append(c)
            i += 1
    return out


def cabi_cb_arg_ty(k: str) -> str:
    # Int32/UInt32/pointers validate as int; other fixed-width, float, bool keep exact type.
    if k == "f":
        return IR_FLOAT
    if k == "B":
        return IR_BOOL
    if k == "x":
        return "i8"
    if k == "X":
        return "u8"
    if k == "h":
        return "i16"
    if k == "H":
        return "u16"
    if k == "W":
        return "u64"
    return IR_INT


def cabi_cb_assignable(want: str, got: str) -> int:
    # Unknown stays unconstrained; ints allow lossless widening; Optional ptr accepts int.
    if got in ("unknown", ""):
        return 1
    if want == got:
        return 1
    if want == IR_FLOAT and (got == IR_INT or got == IR_BOOL):
        return 1
    if want == IR_INT:
        if got == IR_BOOL or got == "i8" or got == "i16" or got == "i32":
            return 1
        if got in ("u8", "u16"):
            return 1
        # Pointer callback params accept typed element addresses.
        if got == "ptr" or got.startswith("ptr["):
            return 1
    if want == "i32" and (got in ("i8", "i16")):
        return 1
    if want == "i16" and got == "i8":
        return 1
    if want == "u64" and (got in ("u8", "u16", "u32")):
        return 1
    if want == "u32" and (got in ("u8", "u16")):
        return 1
    if want == "u16" and got == "u8":
        return 1
    if len(got) > 7 and got.endswith(" | None"):
        return cabi_cb_assignable(want, got[0:len(got) - 7])
    return 0


def cabi_cb_check(m: IrMod, ch: str, got: str, key: str, argn: int) -> None:
    if not got.startswith("func("):
        unsup("cimport " + key + " argument " + str(argn) +
              ": callback expects a function, got " + got)
    parts: list[str] = m.semantic.types.signature(got)
    n: int = (ord(ch[1]) - 48) * 10 + (ord(ch[2]) - 48)
    if len(parts) != n + 1:
        unsup("cimport " + key + " argument " + str(argn) +
              ": callback expects " + str(n) + " parameter(s)")
    j: int = 0
    while j < n:
        want: str = cabi_cb_arg_ty(ch[4 + j])
        if cabi_cb_assignable(want, parts[j]) == 0:
            unsup("cimport " + key + " argument " + str(argn) +
                  " callback parameter " + str(j + 1) + ": expected " + want +
                  ", got " + parts[j])
        j += 1
    if ch[3] != "v":
        want2: str = cabi_cb_arg_ty(ch[3])
        if cabi_cb_assignable(want2, parts[n]) == 0:
            unsup("cimport " + key + " argument " + str(argn) +
                  " callback returns " + parts[n] + ", expected " + want2)


def cabi_const_emit(m: IrMod, f: IrFn, enc: str) -> int:
    # Constant encoding "<type_char>:<family_tag><value>".
    p: int = enc.find(":")
    if p < 0:
        unsup("cimport constant encoding " + enc)
    ty: str = enc[0:p]
    val: str = enc[p + 1:]
    if ty == "f":
        return e_const_float(m, f, float(val[1:]))
    if ty == "s":
        return e_const_str(m, f, intern_str(m, val[1:]))
    if ty == "B":
        return e_const_bool(m, f, 1 if val == "b1" else 0)
    if val.startswith("i"):
        digits: str = val[1:]
        if digits.startswith("-"):
            return e_const_int(m, f, int(digits))
        if len(digits) > 3 and digits.endswith("u64"):
            # Parser suffix "...u64" encodes large unsigned literals as u64 constants.
            return e_const_int_ty(m, f, parse_u64_text(digits[0:len(digits) - 3]), "u64")
        if ty == "W":
            return e_const_int_ty(m, f, parse_u64_text(digits), "u64")
        if ty in ("x", "X", "h", "H"):
            return e_const_int_ty(m, f, int(digits), cabi_type(ty))
        return e_const_int(m, f, parse_u64_text(digits))
    unsup("cimport constant encoding " + enc)
    return 0


def cabi_is_alias(m: IrMod, nm: str) -> bool:
    return nm in m.semantic.c_imports.aliases


def cabi_member_ty(entry: CDeclaration) -> str:
    # cimport member type: declared type for constants/extern vars, none for functions.
    sig: str = entry.signature
    if sig in ("#", "#V"):
        enc: str = entry.value
        p: int = enc.find(":")
        if p <= 0:
            return IR_INT
        k: str = enc[0:p]
        if k.startswith("A"):
            ety2: str = cabi_elem_view_ir(cabi_array_elem_kind(k))
            if ety2 != "":
                return "ptr[" + ety2 + "]"
            return IR_INT
        if k in ("f", "F"):
            return IR_FLOAT
        if k in ("W", "x", "X", "h", "H"):
            return cabi_type(k)
        if k == "B":
            return IR_BOOL
        if k == "s":
            return IR_STR
        return IR_INT
    return IR_INT
