# Fold numeric operations and branches using typed operands, then eliminate
# dead pure results. Statistics are local to the current optimization run.

# Floating operations safe for both folding and dead code removal.
IR_BIN_FLOAT_SAFE: list[str] = ["bin.add", "bin.sub", "bin.mul"]

# This pass handles conversions and binary operations separately by type.
OPT_FOLD_PURE_LITERAL: list[str] = [
    "const.int", "const.float", "const.str", "const.big", "const.none",
    "func.addr", "func.code", "mov", "load.slot", "load.global",
    "un.neg", "un.pos", "un.bitnot", "un.not",
    "cmp.lt", "cmp.le", "cmp.gt", "cmp.ge", "cmp.eq", "cmp.ne",
    "len", "index.get.unchecked", "field.get",
]


# Legacy use-only vreg bound (excludes def-only trailing vregs).
def opt_use_nv(f: IRFunc) -> int:
    nv: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            k: int = 0
            while k < len(ins.uses):
                if ins.uses[k] + 1 > nv:
                    nv = ins.uses[k] + 1
                k += 1
            ii += 1
        bi += 1
    return nv


# Return [width, is_signed] for fixed-width integer types, else [].
def opt_fixed_spec(t: str) -> list[int]:
    if t == "i8":
        return [8, 1]
    if t == "i16":
        return [16, 1]
    if t == "i32":
        return [32, 1]
    if t == "u8":
        return [8, 0]
    if t == "u16":
        return [16, 0]
    if t == "u32":
        return [32, 0]
    if t == "u64":
        return [64, 0]
    return []


# Truncate/sign-extend to fixed-width integer range; 64-bit passes through.
def opt_narrow(t: str, v: int) -> int:
    spec: list[int] = opt_fixed_spec(t)
    if len(spec) == 0 or spec[0] == 64:
        return v
    bits: int = spec[0]
    mask: int = (1 << bits) - 1
    w: int = v & mask
    if spec[1] == 1 and w >= (1 << (bits - 1)):
        w -= 1 << bits
    return w


# Format double as shortest round-trip decimal; self-contained for standalone opt harnesses.
def opt_float_text(v: float) -> str:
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
        # Preserve negative zero ("-0"), since -0.0 < 0.0 is False.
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


def opt_val_i(cv: list[int], cf: list[float], isf: list[int], v: int) -> int:
    if isf[v] == 1:
        return int(cf[v])
    return cv[v]


def opt_val_f(cv: list[int], cf: list[float], isf: list[int], v: int) -> float:
    if isf[v] == 1:
        return cf[v]
    return float(cv[v])


def opt_parse_float_text(txt: str) -> float:
    if txt == "nan":
        return float("nan")
    if txt == "inf":
        return float("inf")
    if txt == "-inf":
        return float("-inf")
    return float(txt)


def opt_count_defs(f: IRFunc, nv: int) -> list[int]:
    ndefs: list[int] = ir_zero_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            d: int = insts[ii].dst
            if d >= 0 and d < nv:
                ndefs[d] += 1
            ii += 1
        bi += 1
    return ndefs


# A verified use has a reaching definition, but the IR is not necessarily SSA.
def opt_const_table(f: IRFunc, nv: int, ndefs: list[int]) -> tuple[list[int], list[int], list[int], list[float]]:
    isc: list[int] = ir_zero_list(nv)
    cv: list[int] = ir_zero_list(nv)
    isf: list[int] = ir_zero_list(nv)
    # Build list[float] directly to avoid list[int] -> list[float] coercion.
    cf: list[float] = []
    zi0: int = 0
    while zi0 < nv:
        cf.append(0.0)
        zi0 += 1
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.dst >= 0 and ins.dst < nv and ndefs[ins.dst] == 1:
                if ins.op == "const.int":
                    isc[ins.dst] = 1
                    cv[ins.dst] = ir_parse_int_text(ins.operands.immediate, "const.int")
                elif ins.op == "const.float":
                    isf[ins.dst] = 1
                    cf[ins.dst] = opt_parse_float_text(ins.operands.immediate)
            ii += 1
        bi += 1
    return (isc, cv, isf, cf)


def opt_def_types(f: IRFunc, nv: int, ndefs: list[int]) -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < nv:
        out.append("")
        i += 1
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.dst >= 0 and ins.dst < nv and ndefs[ins.dst] == 1:
                out[ins.dst] = ins.typ
            ii += 1
        bi += 1
    return out


# High-half u64 words need the backend sticky-bit conversion. Adding 2**64
# after a signed conversion can round twice, including in mixed operations.
def opt_high_u64(dtype: list[str], cv: list[int], v: int) -> bool:
    return dtype[v] == "u64" and cv[v] < 0


# Returns 1 if folded (updating constant tables in place), else 0.
def opt_fold_inst(ins: IRInst, isc: list[int], cv: list[int], isf: list[int],
                  cf: list[float], nv: int, dtype: list[str], ndefs: list[int]) -> int:
    op: str = ins.op
    vs2: list[int] = ins.uses
    if op == "branch" and ins.dst < 0:
        # Fold constant branches to jumps; float NaN is truthy.
        if len(vs2) != 1 or vs2[0] >= nv:
            return 0
        a: int = vs2[0]
        if isc[a] != 1 and isf[a] != 1:
            return 0
        truth: bool = False
        if isf[a] == 1:
            if cf[a] != 0.0 or cf[a] != cf[a]:
                truth = True
        elif cv[a] != 0:
            truth = True
        tg: list[int] = ir_inst_bb_targets(ins)
        if len(tg) != 2:
            return 0
        tgt: int = tg[1]
        if truth:
            tgt = tg[0]
        ir_set_jump(ins, tgt)
        return 1
    if ins.dst < 0 or ins.dst >= nv or ndefs[ins.dst] != 1:
        return 0
    dst: int = ins.dst
    t: str = ins.typ
    if len(op) >= 4 and op.startswith("bin."):
        if len(vs2) != 2 or vs2[0] >= nv or vs2[1] >= nv:
            return 0
        a = vs2[0]
        b: int = vs2[1]
        if (isc[a] != 1 and isf[a] != 1) or (isc[b] != 1 and isf[b] != 1):
            return 0
        if t != "float" and (isf[a] == 1 or isf[b] == 1):
            return 0
        if t == "float":
            if ir_op_in(IR_BIN_FLOAT_SAFE, op) == 0:
                return 0
            if opt_high_u64(dtype, cv, a) or opt_high_u64(dtype, cv, b):
                return 0
            xf: float = opt_val_f(cv, cf, isf, a)
            yf: float = opt_val_f(cv, cf, isf, b)
            vf: float = 0.0
            if op == "bin.add":
                vf = xf + yf
            elif op == "bin.sub":
                vf = xf - yf
            else:
                vf = xf * yf
            ir_set_number(ins, dst, "const.float", opt_float_text(vf))
            isc[dst] = 0
            isf[dst] = 1
            cf[dst] = vf
            return 1
        if ir_op_in(IR_BIN_INT_OPS, op) == 0:
            return 0
        x: int = opt_val_i(cv, cf, isf, a)
        y: int = opt_val_i(cv, cf, isf, b)
        v: int = 0
        if op == "bin.add":
            v = x + y
        elif op == "bin.sub":
            v = x - y
        elif op == "bin.mul":
            v = x * y
        elif op == "bin.and":
            v = x & y
        elif op == "bin.or":
            v = x | y
        else:
            v = x ^ y
        v = opt_narrow(t, v)
        ir_set_number(ins, dst, "const.int", str(v))
        isc[dst] = 1
        isf[dst] = 0
        cv[dst] = v
        return 1
    if len(op) >= 3 and op.startswith("un."):
        if len(vs2) != 1 or vs2[0] >= nv:
            return 0
        a = vs2[0]
        if isc[a] != 1 and isf[a] != 1:
            return 0
        if t == "float":
            if op != "un.neg" or opt_high_u64(dtype, cv, a):
                return 0
            # Use unary minus to preserve -0.0; (0.0 - x) drops the sign bit.
            vf = -opt_val_f(cv, cf, isf, a)
            ir_set_number(ins, dst, "const.float", opt_float_text(vf))
            isc[dst] = 0
            isf[dst] = 1
            cf[dst] = vf
            return 1
        x = opt_val_i(cv, cf, isf, a)
        v = 0
        if op == "un.neg":
            v = opt_narrow(t, 0 - x)
        elif op == "un.bitnot":
            v = opt_narrow(t, ~x)
        elif op == "un.not":
            if isf[a] == 1:
                if cf[a] != 0.0:
                    v = 0
                else:
                    v = 1
            elif x != 0:
                v = 0
            else:
                v = 1
        else:
            return 0
        ir_set_number(ins, dst, "const.int", str(v))
        isc[dst] = 1
        isf[dst] = 0
        cv[dst] = v
        return 1
    if op == "convert":
        if len(vs2) != 1 or vs2[0] >= nv:
            return 0
        a = vs2[0]
        if isc[a] != 1 and isf[a] != 1:
            return 0
        if t in ("", "str"):
            return 0
        if t == "bool":
            v = 0
            if isf[a] == 1:
                if cf[a] != 0.0:
                    v = 1
            elif cv[a] != 0:
                v = 1
            ir_set_number(ins, dst, "const.int", str(v))
            isc[dst] = 1
            isf[dst] = 0
            cv[dst] = v
            return 1
        if t == "int":
            v = 0
            if isf[a] == 1:
                d: float = cf[a]
                if not (d >= -9.2e18 and d <= 9.2e18):
                    return 0
                v = int(d)
            else:
                v = cv[a]
            ir_set_number(ins, dst, "const.int", str(v))
            isc[dst] = 1
            isf[dst] = 0
            cv[dst] = v
            return 1
        if len(opt_fixed_spec(t)) > 0:
            raw: int = 0
            if isf[a] == 1:
                d = cf[a]
                if not (d >= -9.2e18 and d <= 9.2e18):
                    return 0
                raw = int(d)
            else:
                raw = cv[a]
            v = opt_narrow(t, raw)
            ir_set_number(ins, dst, "const.int", str(v))
            isc[dst] = 1
            isf[dst] = 0
            cv[dst] = v
            return 1
        if t == "float":
            vf = 0.0
            if isf[a] == 1:
                vf = cf[a]
            elif opt_high_u64(dtype, cv, a):
                return 0
            else:
                vf = float(cv[a])
            ir_set_number(ins, dst, "const.float", opt_float_text(vf))
            isc[dst] = 0
            isf[dst] = 1
            cf[dst] = vf
            return 1
        return 0
    if len(op) >= 4 and op.startswith("cmp."):
        if len(vs2) != 2 or vs2[0] >= nv or vs2[1] >= nv:
            return 0
        a = vs2[0]
        b = vs2[1]
        if (isc[a] != 1 and isf[a] != 1) or (isc[b] != 1 and isf[b] != 1):
            return 0
        res: int = 0
        if isf[a] == 1 or isf[b] == 1:
            if opt_high_u64(dtype, cv, a) or opt_high_u64(dtype, cv, b):
                return 0
            xf = opt_val_f(cv, cf, isf, a)
            yf = opt_val_f(cv, cf, isf, b)
            if op == "cmp.lt":
                if xf < yf:
                    res = 1
            elif op == "cmp.le":
                if xf <= yf:
                    res = 1
            elif op == "cmp.gt":
                if xf > yf:
                    res = 1
            elif op == "cmp.ge":
                if xf >= yf:
                    res = 1
            elif op == "cmp.eq":
                if xf == yf:
                    res = 1
            elif xf != yf:
                res = 1
        else:
            x = cv[a]
            y = cv[b]
            uns: bool = False
            if a < len(dtype) and dtype[a] == "u64":
                uns = True
            if uns and ((x < 0) != (y < 0)):
                # For unsigned compares with differing signs, the negative i64 pattern is >= 2^63.
                xn: bool = False
                if x < 0:
                    xn = True
                if op in ("cmp.lt", "cmp.le"):
                    if not xn:
                        res = 1
                elif op in ("cmp.gt", "cmp.ge"):
                    if xn:
                        res = 1
                elif op == "cmp.eq":
                    res = 0
                else:
                    res = 1
            elif op == "cmp.lt":
                if x < y:
                    res = 1
            elif op == "cmp.le":
                if x <= y:
                    res = 1
            elif op == "cmp.gt":
                if x > y:
                    res = 1
            elif op == "cmp.ge":
                if x >= y:
                    res = 1
            elif op == "cmp.eq":
                if x == y:
                    res = 1
            elif x != y:
                res = 1
        ir_set_number(ins, dst, "const.int", str(res))
        isc[dst] = 1
        isf[dst] = 0
        cv[dst] = res
        return 1
    return 0


# Integer convert targets are conservatively treated as raising without function context.
def opt_inst_pure(ins: IRInst) -> int:
    op: str = ins.op
    if ir_op_in(OPT_FOLD_PURE_LITERAL, op) == 1:
        return 1
    if len(op) >= 4 and op.startswith("bin."):
        t: str = ins.typ
        if t == "str" or t == "complex":
            return 0
        if t == "float":
            return ir_op_in(IR_BIN_FLOAT_SAFE, op)
        return ir_op_in(IR_BIN_INT_OPS, op)
    if op == "convert":
        t = ins.typ
        if t == "" or t == "int" or t == "str":
            return 0
        if t == "bool" or t == "float" or len(opt_fixed_spec(t)) > 0:
            return 1
        return 0
    return 0


def opt_fold_func(f: IRFunc, analyses: FunctionAnalyses) -> list[int]:
    nv: int = ir_func_vreg_count(f)
    ndefs: list[int] = opt_count_defs(f, nv)
    ct: tuple[list[int], list[int], list[int], list[float]] = opt_const_table(f, nv, ndefs)
    isc: list[int] = ct[0]
    cv: list[int] = ct[1]
    isf: list[int] = ct[2]
    cf: list[float] = ct[3]
    dtype: list[str] = opt_def_types(f, nv, ndefs)
    folded: int = 0
    branches: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            hit: int = opt_fold_inst(ins, isc, cv, isf, cf, nv, dtype, ndefs)
            if hit == 1:
                if ins.op == "jump" and ins.dst < 0:
                    branches += 1
                else:
                    folded += 1
            ii += 1
        bi += 1
    # DCE decrements private counters; never mutate a cached use-def table.
    if branches > 0:
        analyses.invalidate()
    elif folded > 0:
        analyses.invalidate_values()
    ud: IRUseDef = analyses.use_def()
    uses: list[int] = ud.uses[:]
    deleted: int = 0
    changed: bool = True
    while changed:
        changed = False
        bi = 0
        while bi < len(f.blocks):
            insts = f.blocks[bi].insts
            keep: list[IRInst] = []
            ii = 0
            while ii < len(insts):
                ins = insts[ii]
                dead: bool = False
                if ins.dst >= 0 and (ins.dst >= nv or uses[ins.dst] == 0):
                    if opt_inst_pure(ins) == 1:
                        dead = True
                if dead:
                    k: int = 0
                    while k < len(ins.uses):
                        if ins.uses[k] < nv:
                            uses[ins.uses[k]] -= 1
                        k += 1
                    deleted += 1
                    changed = True
                else:
                    keep.append(ins)
                ii += 1
            f.blocks[bi].insts = keep
            bi += 1
    changed_funcs: int = 0
    if folded + branches + deleted > 0:
        changed_funcs = 1
    res: list[int] = [folded, branches, deleted, changed_funcs]
    return res


def opt_pass_fold(m: IRModule) -> list[int]:
    """Run constant folding, branch simplification, and pure DCE on ``m``.

    Mutates ``m`` in place and accumulates deltas into ``m.stats.fold``.
    Returns ``[folded, branches, deleted, changed_funcs]``; no RC changes.
    """
    folded: int = 0
    branches: int = 0
    deleted: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = opt_fold_func(m.funcs[fi], ir_function_analyses(m, fi))
        folded += r[0]
        branches += r[1]
        deleted += r[2]
        changed_funcs += r[3]
        fi += 1
    m.stats.fold[0] += folded
    m.stats.fold[1] += branches
    m.stats.fold[2] += deleted
    m.stats.fold[3] += changed_funcs
    res: list[int] = [folded, branches, deleted, changed_funcs]
    return res


def opt_fold_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_fold(m)
    return ir_emit_text(m)
