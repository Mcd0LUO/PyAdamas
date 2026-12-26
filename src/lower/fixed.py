# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def is_fixed_wide_ty(t: str) -> bool:
    # Fixed-width int type names (i64 is named "int").
    if t in ("i8", "i16", "i32", "u8"):
        return True
    if t in ("u16", "u32", "u64"):
        return True
    return False

def fixed_width_of(t: str) -> int:
    # Return bit width (int/bool = 64, non-integer = 0).
    if t in ("i8", "u8"):
        return 8
    if t in ("i16", "u16"):
        return 16
    if t in ("i32", "u32"):
        return 32
    if t == IR_INT or t == "i64" or t == "u64":
        return 64
    return 0

def fixed_signed_of(t: str) -> bool:
    if t in ("u8", "u16", "u32", "u64"):
        return False
    return True

def int_promote_ty(lt: str, rt: str) -> str:
    # Integer promotion: wider width; same width signed+unsigned -> unsigned; bool -> other int.
    if lt == IR_BOOL and rt == IR_BOOL:
        return IR_INT
    if lt == IR_BOOL:
        if fixed_width_of(rt) > 0:
            return rt
        return IR_INT
    if rt == IR_BOOL:
        if fixed_width_of(lt) > 0:
            return lt
        return IR_INT
    wl: int = fixed_width_of(lt)
    wr: int = fixed_width_of(rt)
    if wl == 0 or wr == 0:
        return IR_INT
    if wl > wr:
        return lt
    if wr > wl:
        return rt
    if not fixed_signed_of(lt) or not fixed_signed_of(rt):
        if not fixed_signed_of(lt):
            return lt
        return rt
    return lt

def cast_ir_ty(cnm: str) -> str:
    # Target types for cast_* builtins (cast_i64 -> int).
    if cnm in ("cast_int", "cast_i64"):
        return IR_INT
    if cnm in ("cast_i8", "cast_i16", "cast_i32"):
        return cnm[5:len(cnm)]
    if cnm in ("cast_u8", "cast_u16", "cast_u32", "cast_u64"):
        return cnm[5:len(cnm)]
    if cnm == "cast_big":
        return "big"
    if cnm == "cast_f64":
        return IR_FLOAT
    return ""

def gen_cast_call(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    to: str = cast_ir_ty(cnm)
    if to == "":
        unsup("cast function " + cnm)
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("cast argument count")
    ft: str = expr_type(m, env, args[0])
    v: int = gen_expr(m, f, env, args[0])
    # Convert unknown/union sources to fixed-width ints (truncate/extend) or int (AnyToI64)
    # instead of passing raw word through.
    fu: str = ft
    if ty_union_domain(fu) == 1:
        fu = "unknown"
    if fu == "unknown":
        if is_fixed_wide_ty(to):
            return builder_def(m, f, to, rec_unary("convert", v))
        if to == IR_INT:
            return e_call_rt(m, f, "pa_any_to_i64", IR_INT, [v])
    return coerce(m, f, v, ft, to)
