# Minimal conservative sparse conditional constant propagation for structured IR.
#
# The abstract domain is Bottom (unreachable or not yet defined), typed constants
# (bool/int/float/None), and Overdefined (unknown). Boolean, integer, float and
# None constants never merge across domains; dynamic or unsupported values
# become Overdefined immediately. Functions with exception or generator control
# flow are not rewritten at all. Analysis only reports reachability and branch
# fold suggestions; applying suggestions rewrites definite boolean branches
# only and leaves unreachable blocks and side-effecting calls in place.

SCCP_BOTTOM: int = 0
SCCP_BOOL: int = 1
SCCP_INT: int = 2
SCCP_FLOAT: int = 3
SCCP_NONE: int = 4
SCCP_OVER: int = 5

SCCP_BIN_BOOL: list[str] = ["bin.and", "bin.or", "bin.xor"]
SCCP_BIN_FLOAT: list[str] = ["bin.add", "bin.sub", "bin.mul"]
SCCP_CMP: list[str] = ["cmp.lt", "cmp.le", "cmp.gt", "cmp.ge", "cmp.eq", "cmp.ne"]
SCCP_EH_OPS: list[str] = ["eh.begin", "eh.end", "eh.landing.pad", "setjmp"]
SCCP_EH_RT_PREFIX: list[str] = ["pa_eh_", "pa_handler_", "pa_exc_", "pa_raise", "pa_reraise"]
SCCP_MASK32: int = 4294967295
SCCP_HALF32: int = 2147483648
SCCP_W32: int = 4294967296


class SCCPResult:
    def __init__(self, nv: int, nb: int) -> None:
        self.bailed: int = 0
        self.kind: list[int] = []
        self.ints: list[int] = []
        self.floats: list[float] = []
        self.reachable: list[int] = []
        self.unreachable: list[int] = []
        # Each suggestion is [block index, instruction index, target block].
        self.folds: list[list[int]] = []
        i: int = 0
        while i < nv:
            self.kind.append(SCCP_BOTTOM)
            self.ints.append(0)
            self.floats.append(0.0)
            i += 1
        i = 0
        while i < nb:
            self.reachable.append(0)
            i += 1


# Integer scalar types whose constants stay in the int domain.
def sccp_int_ty(t: str) -> bool:
    if t == "int":
        return True
    if len(opt_fixed_spec(t)) > 0:
        return True
    return False


# Wrap an unbounded CPython integer to the signed 64-bit pattern used by the
# self-hosted compiler. Every intermediate stays in signed 64-bit range so the
# same source also works when compiled by that compiler.
def sccp_wrap64(v: int) -> int:
    lo: int = v & SCCP_MASK32
    hi: int = (v >> 32) & SCCP_MASK32
    if hi >= SCCP_HALF32:
        return (hi - SCCP_W32) * SCCP_W32 + lo
    return hi * SCCP_W32 + lo


def sccp_narrow(t: str, v: int) -> int:
    if t == "int" or t == "u64":
        return sccp_wrap64(v)
    return opt_narrow(t, v)


# A float constant is equal only when its canonical text agrees. This keeps
# -0.0 and 0.0 distinct and makes NaN meet itself instead of degrading.
def sccp_float_equal(a: float, b: float) -> int:
    if opt_float_text(a) == opt_float_text(b):
        return 1
    return 0


def sccp_truth(k: int, vi: int, vf: float) -> int:
    # Return 1/0 for a constant truth value, or -1 when unknown.
    if k == SCCP_BOOL or k == SCCP_INT:
        if vi != 0:
            return 1
        return 0
    if k == SCCP_FLOAT:
        if vf != 0.0 or vf != vf:
            return 1
        return 0
    if k == SCCP_NONE:
        return 0
    return -1


def sccp_eh_symbol(name: str) -> int:
    i: int = 0
    while i < len(SCCP_EH_RT_PREFIX):
        if name.startswith(SCCP_EH_RT_PREFIX[i]):
            return 1
        i += 1
    return 0


# Exception handlers, setjmp landing paths and generators keep their own CFG
# edges; the analysis conservatively gives up on such functions.
def sccp_bailout(f: IRFunc) -> int:
    if f.handler_flag == 1:
        return 1
    bi: int = 0
    while bi < len(f.blocks):
        block: IRBlock = f.blocks[bi]
        if block.name.startswith("try.") or block.name.startswith("with."):
            return 1
        insts: list[IRInst] = block.insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            op: str = ins.op
            if ir_op_in(SCCP_EH_OPS, op) == 1:
                return 1
            if op.startswith("gen."):
                return 1
            if op == "call.rt" and sccp_eh_symbol(ins.operands.symbol) == 1:
                return 1
            ii += 1
        bi += 1
    return 0


# A terminator before the end of a block leaves implicit dead instructions;
# bail rather than inventing a control-flow interpretation.
def sccp_bad_layout(f: IRFunc) -> int:
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            term: int = 0
            if ir_op_in(IR_TERMINATORS, ins.op) == 1:
                term = 1
            elif ins.op == "call.rt" and runtime_entry(ins.operands.symbol).noreturn:
                term = 1
            if term == 1 and ii + 1 != len(insts):
                return 1
            ii += 1
        bi += 1
    return 0


def sccp_count_defs(f: IRFunc, nv: int) -> list[int]:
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


# A branch folds only for a definite boolean constant.
def sccp_branch_select(ins: IRInst, result: SCCPResult) -> int:
    if ins.op != "branch" or len(ins.uses) != 1:
        return -1
    c: int = ins.uses[0]
    if c < 0 or c >= len(result.kind):
        return -1
    if result.kind[c] != SCCP_BOOL:
        return -1
    if result.ints[c] == 1:
        return 1
    if result.ints[c] == 0:
        return 0
    return -1


def sccp_succs(f: IRFunc, bi: int, result: SCCPResult) -> list[int]:
    nb: int = len(f.blocks)
    out: list[int] = []
    tg: list[int] = []
    if bi < 0 or bi >= nb:
        return out
    insts: list[IRInst] = f.blocks[bi].insts
    if len(insts) == 0:
        if bi + 1 < nb:
            out.append(bi + 1)
        return out
    last: IRInst = insts[len(insts) - 1]
    op: str = last.op
    if op == "jump":
        tg = ir_inst_bb_targets(last)
        if len(tg) == 1 and tg[0] >= 0 and tg[0] < nb:
            out.append(tg[0])
        return out
    if op == "branch":
        tg = ir_inst_bb_targets(last)
        if len(tg) != 2:
            return out
        sel: int = sccp_branch_select(last, result)
        if sel == 1:
            if tg[0] >= 0 and tg[0] < nb:
                out.append(tg[0])
            return out
        if sel == 0:
            if tg[1] >= 0 and tg[1] < nb:
                out.append(tg[1])
            return out
        if tg[0] >= 0 and tg[0] < nb:
            out.append(tg[0])
        if tg[1] >= 0 and tg[1] < nb:
            out.append(tg[1])
        return out
    if ir_op_in(IR_TERMINATORS, op) == 1:
        return out
    if op == "call.rt" and runtime_entry(last.operands.symbol).noreturn:
        return out
    if bi + 1 < nb:
        out.append(bi + 1)
    return out


def sccp_join(result: SCCPResult, v: int, nk: int, ni: int, nf: float) -> int:
    if v < 0 or v >= len(result.kind):
        return 0
    if nk == SCCP_BOTTOM:
        return 0
    ok: int = result.kind[v]
    if ok == SCCP_BOTTOM:
        result.kind[v] = nk
        result.ints[v] = ni
        result.floats[v] = nf
        return 1
    if ok == SCCP_OVER:
        return 0
    if nk == SCCP_OVER:
        result.kind[v] = SCCP_OVER
        result.ints[v] = 0
        result.floats[v] = 0.0
        return 1
    if ok != nk:
        result.kind[v] = SCCP_OVER
        result.ints[v] = 0
        result.floats[v] = 0.0
        return 1
    if ok == SCCP_FLOAT:
        if sccp_float_equal(result.floats[v], nf) == 1:
            return 0
        result.kind[v] = SCCP_OVER
        result.ints[v] = 0
        result.floats[v] = 0.0
        return 1
    if ok == SCCP_NONE:
        return 0
    if result.ints[v] == ni:
        return 0
    result.kind[v] = SCCP_OVER
    result.ints[v] = 0
    result.floats[v] = 0.0
    return 1


def sccp_cmp_int(op: str, x: int, y: int, uns: bool) -> int:
    if uns and ((x < 0) != (y < 0)):
        xn: bool = x < 0
        if op == "cmp.lt" or op == "cmp.le":
            if not xn:
                return 1
            return 0
        if op == "cmp.gt" or op == "cmp.ge":
            if xn:
                return 1
            return 0
        if op == "cmp.eq":
            return 0
        return 1
    if op == "cmp.lt":
        if x < y:
            return 1
        return 0
    if op == "cmp.le":
        if x <= y:
            return 1
        return 0
    if op == "cmp.gt":
        if x > y:
            return 1
        return 0
    if op == "cmp.ge":
        if x >= y:
            return 1
        return 0
    if op == "cmp.eq":
        if x == y:
            return 1
        return 0
    if x != y:
        return 1
    return 0


def sccp_cmp_float(op: str, x: float, y: float) -> int:
    if op == "cmp.lt":
        if x < y:
            return 1
        return 0
    if op == "cmp.le":
        if x <= y:
            return 1
        return 0
    if op == "cmp.gt":
        if x > y:
            return 1
        return 0
    if op == "cmp.ge":
        if x >= y:
            return 1
        return 0
    if op == "cmp.eq":
        if x == y:
            return 1
        return 0
    if x != y:
        return 1
    return 0


def sccp_eval_inst(ins: IRInst, result: SCCPResult, dtype: list[str], nv: int) -> tuple[int, int, float]:
    op: str = ins.op
    uses: list[int] = ins.uses
    over: tuple[int, int, float] = (SCCP_OVER, 0, 0.0)
    v: int = 0
    a: int = 0
    b: int = 0
    ka: int = 0
    kb: int = 0
    k: int = 0
    tr: int = 0
    x: int = 0
    y: int = 0
    d: float = 0.0
    xf: float = 0.0
    yf: float = 0.0
    vf: float = 0.0
    xb: int = 0
    yb: int = 0
    vb: int = 0
    raw: int = 0
    res: int = 0
    t: str = ""
    uns: bool = False
    if op == "const.int":
        if ins.typ == "bool":
            v = ir_parse_int_text(ins.operands.immediate, "sccp const.int")
            if v == 0 or v == 1:
                return (SCCP_BOOL, v, 0.0)
            return over
        if sccp_int_ty(ins.typ):
            v = ir_parse_int_text(ins.operands.immediate, "sccp const.int")
            return (SCCP_INT, sccp_narrow(ins.typ, v), 0.0)
        return over
    if op == "const.float":
        if ins.typ != "float":
            return over
        return (SCCP_FLOAT, 0, opt_parse_float_text(ins.operands.immediate))
    if op == "const.none":
        if ins.typ == "None":
            return (SCCP_NONE, 0, 0.0)
        return over
    if op == "mov":
        if len(uses) != 1:
            return over
        a = uses[0]
        if a < 0 or a >= nv:
            return over
        if a >= len(dtype) or ins.typ == "" or dtype[a] == "":
            return over
        if dtype[a] != ins.typ:
            return over
        k = result.kind[a]
        if k == SCCP_BOTTOM:
            return (SCCP_BOTTOM, 0, 0.0)
        if k == SCCP_OVER:
            return over
        return (k, result.ints[a], result.floats[a])
    if len(op) >= 4 and op.startswith("bin."):
        if len(uses) != 2:
            return over
        a = uses[0]
        b = uses[1]
        if a < 0 or a >= nv or b < 0 or b >= nv:
            return over
        ka = result.kind[a]
        kb = result.kind[b]
        if ka == SCCP_BOTTOM or kb == SCCP_BOTTOM:
            return (SCCP_BOTTOM, 0, 0.0)
        if ka == SCCP_OVER or kb == SCCP_OVER:
            return over
        if ins.typ == "float":
            if ir_op_in(SCCP_BIN_FLOAT, op) == 0:
                return over
            if ka != SCCP_FLOAT or kb != SCCP_FLOAT:
                return over
            xf = result.floats[a]
            yf = result.floats[b]
            vf = 0.0
            if op == "bin.add":
                vf = xf + yf
            elif op == "bin.sub":
                vf = xf - yf
            else:
                vf = xf * yf
            return (SCCP_FLOAT, 0, vf)
        if ins.typ == "bool":
            if ir_op_in(SCCP_BIN_BOOL, op) == 0:
                return over
            if ka != SCCP_BOOL or kb != SCCP_BOOL:
                return over
            xb = result.ints[a]
            yb = result.ints[b]
            vb = 0
            if op == "bin.and":
                vb = xb & yb
            elif op == "bin.or":
                vb = xb | yb
            else:
                vb = xb ^ yb
            if vb == 0 or vb == 1:
                return (SCCP_BOOL, vb, 0.0)
            return over
        if sccp_int_ty(ins.typ):
            if ir_op_in(IR_BIN_INT_OPS, op) == 0:
                return over
            if ka != SCCP_INT or kb != SCCP_INT:
                return over
            x = result.ints[a]
            y = result.ints[b]
            v = 0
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
            v = sccp_narrow(ins.typ, v)
            return (SCCP_INT, v, 0.0)
        return over
    if len(op) >= 3 and op.startswith("un."):
        if len(uses) != 1:
            return over
        a = uses[0]
        if a < 0 or a >= nv:
            return over
        ka = result.kind[a]
        if ka == SCCP_BOTTOM:
            return (SCCP_BOTTOM, 0, 0.0)
        if ka == SCCP_OVER:
            return over
        if op == "un.not":
            if ins.typ != "bool":
                return over
            tr = sccp_truth(ka, result.ints[a], result.floats[a])
            if tr < 0:
                return over
            if tr == 0:
                return (SCCP_BOOL, 1, 0.0)
            return (SCCP_BOOL, 0, 0.0)
        if op == "un.neg":
            if ins.typ == "float":
                if ka != SCCP_FLOAT:
                    return over
                return (SCCP_FLOAT, 0, -result.floats[a])
            if sccp_int_ty(ins.typ):
                if ka != SCCP_INT:
                    return over
                v = sccp_narrow(ins.typ, 0 - result.ints[a])
                return (SCCP_INT, v, 0.0)
            return over
        if op == "un.bitnot":
            if sccp_int_ty(ins.typ):
                if ka != SCCP_INT:
                    return over
                v = sccp_narrow(ins.typ, ~result.ints[a])
                return (SCCP_INT, v, 0.0)
            return over
        return over
    if op == "convert":
        if len(uses) != 1:
            return over
        a = uses[0]
        if a < 0 or a >= nv:
            return over
        ka = result.kind[a]
        if ka == SCCP_BOTTOM:
            return (SCCP_BOTTOM, 0, 0.0)
        if ka == SCCP_OVER:
            return over
        t = ins.typ
        if t == "bool":
            tr = sccp_truth(ka, result.ints[a], result.floats[a])
            if tr < 0:
                return over
            return (SCCP_BOOL, tr, 0.0)
        if t == "int":
            if ka == SCCP_INT or ka == SCCP_BOOL:
                return (SCCP_INT, result.ints[a], 0.0)
            if ka == SCCP_FLOAT:
                d = result.floats[a]
                if not (d >= -9.2e18 and d <= 9.2e18):
                    return over
                return (SCCP_INT, sccp_wrap64(int(d)), 0.0)
            return over
        if len(opt_fixed_spec(t)) > 0:
            raw = 0
            if ka == SCCP_INT or ka == SCCP_BOOL:
                raw = result.ints[a]
            elif ka == SCCP_FLOAT:
                d = result.floats[a]
                if not (d >= -9.2e18 and d <= 9.2e18):
                    return over
                raw = int(d)
            else:
                return over
            v = sccp_narrow(t, raw)
            return (SCCP_INT, v, 0.0)
        if t == "float":
            if ka == SCCP_FLOAT:
                return (SCCP_FLOAT, 0, result.floats[a])
            if ka == SCCP_INT or ka == SCCP_BOOL:
                x = result.ints[a]
                # Unsigned 64-bit conversion cannot be proven free of double
                # rounding through a signed intermediate, so keep it unknown.
                if ka == SCCP_INT and a < len(dtype) and dtype[a] == "u64":
                    return over
                return (SCCP_FLOAT, 0, float(x))
            return over
        return over
    if len(op) >= 4 and op.startswith("cmp."):
        if ins.typ != "bool":
            return over
        if len(uses) != 2:
            return over
        a = uses[0]
        b = uses[1]
        if a < 0 or a >= nv or b < 0 or b >= nv:
            return over
        ka = result.kind[a]
        kb = result.kind[b]
        if ka == SCCP_BOTTOM or kb == SCCP_BOTTOM:
            return (SCCP_BOTTOM, 0, 0.0)
        if ka == SCCP_OVER or kb == SCCP_OVER:
            return over
        if ir_op_in(SCCP_CMP, op) == 0:
            return over
        res = 0
        if ka == SCCP_FLOAT and kb == SCCP_FLOAT:
            res = sccp_cmp_float(op, result.floats[a], result.floats[b])
            return (SCCP_BOOL, res, 0.0)
        if ka == SCCP_INT and kb == SCCP_INT:
            uns = False
            if a < len(dtype) and dtype[a] == "u64":
                uns = True
            res = sccp_cmp_int(op, result.ints[a], result.ints[b], uns)
            return (SCCP_BOOL, res, 0.0)
        if ka == SCCP_BOOL and kb == SCCP_BOOL:
            res = sccp_cmp_int(op, result.ints[a], result.ints[b], False)
            return (SCCP_BOOL, res, 0.0)
        return over
    return over


def sccp_analyze(f: IRFunc) -> SCCPResult:
    nv: int = ir_func_vreg_count(f)
    nb: int = len(f.blocks)
    result: SCCPResult = SCCPResult(nv, nb)
    i: int = 0
    bi: int = 0
    ii: int = 0
    k: int = 0
    t: int = 0
    d: int = 0
    insts: list[IRInst] = []
    ins: IRInst = IRInst()
    ev: tuple[int, int, float] = (0, 0, 0.0)
    succ: list[int] = []
    work: list[int] = []
    last: IRInst = IRInst()
    sel: int = 0
    tg: list[int] = []
    target: int = 0
    ndefs: list[int] = []
    dtype: list[str] = []
    exe: list[int] = []
    reach: list[int] = []
    changed: bool = False
    if sccp_bailout(f) == 1 or sccp_bad_layout(f) == 1:
        result.bailed = 1
        i = 0
        while i < nv:
            result.kind[i] = SCCP_OVER
            i += 1
        i = 0
        while i < nb:
            result.reachable[i] = 1
            i += 1
        return result
    ndefs = sccp_count_defs(f, nv)
    i = 0
    while i < nv:
        if ndefs[i] != 1:
            result.kind[i] = SCCP_OVER
        i += 1
    dtype = opt_def_types(f, nv)
    exe = ir_zero_list(nb)
    if nb > 0:
        exe[0] = 1
    changed = True
    while changed:
        changed = False
        bi = 0
        while bi < nb:
            if exe[bi] == 1:
                insts = f.blocks[bi].insts
                ii = 0
                while ii < len(insts):
                    ins = insts[ii]
                    d = ins.dst
                    if d >= 0 and d < nv and ndefs[d] == 1:
                        ev = sccp_eval_inst(ins, result, dtype, nv)
                        if sccp_join(result, d, ev[0], ev[1], ev[2]) == 1:
                            changed = True
                    ii += 1
                succ = sccp_succs(f, bi, result)
                k = 0
                while k < len(succ):
                    t = succ[k]
                    if t >= 0 and t < nb and exe[t] == 0:
                        exe[t] = 1
                        changed = True
                    k += 1
            bi += 1
    reach = ir_zero_list(nb)
    if nb > 0:
        reach[0] = 1
        work = [0]
        while len(work) > 0:
            bi = work.pop()
            succ = sccp_succs(f, bi, result)
            k = 0
            while k < len(succ):
                t = succ[k]
                if t >= 0 and t < nb and reach[t] == 0:
                    reach[t] = 1
                    work.append(t)
                k += 1
    i = 0
    while i < nb:
        result.reachable[i] = reach[i]
        if reach[i] == 0:
            result.unreachable.append(i)
        i += 1
    bi = 0
    while bi < nb:
        if reach[bi] == 1:
            insts = f.blocks[bi].insts
            if len(insts) > 0:
                last = insts[len(insts) - 1]
                sel = sccp_branch_select(last, result)
                if sel >= 0:
                    tg = ir_inst_bb_targets(last)
                    if len(tg) == 2:
                        target = tg[1]
                        if sel == 1:
                            target = tg[0]
                        result.folds.append([bi, len(insts) - 1, target])
        bi += 1
    return result


def sccp_apply_folds(f: IRFunc, result: SCCPResult) -> int:
    if result.bailed == 1:
        return 0
    folded: int = 0
    k: int = 0
    while k < len(result.folds):
        row: list[int] = result.folds[k]
        bi: int = row[0]
        ii: int = row[1]
        if bi >= 0 and bi < len(f.blocks):
            insts: list[IRInst] = f.blocks[bi].insts
            if ii >= 0 and ii < len(insts):
                ins: IRInst = insts[ii]
                sel: int = sccp_branch_select(ins, result)
                if sel >= 0:
                    tg: list[int] = ir_inst_bb_targets(ins)
                    if len(tg) == 2:
                        target: int = tg[1]
                        if sel == 1:
                            target = tg[0]
                        if target >= 0 and target < len(f.blocks):
                            ir_set_jump(ins, target)
                            folded += 1
        k += 1
    return folded


# Apply only safe branch folds. Unreachable blocks and side-effecting calls are
# reported in the analysis result but are not deleted here.
def sccp_function(f: IRFunc) -> list[int]:
    result: SCCPResult = sccp_analyze(f)
    folded: int = 0
    if result.bailed == 0:
        folded = sccp_apply_folds(f, result)
    changed: int = 0
    if folded > 0:
        changed = 1
    return [folded, len(result.unreachable), changed]


def opt_pass_sccp(m: IRModule) -> list[int]:
    """Run sparse conditional constant propagation across all functions in ``m``.

    Mutates ``m`` in place and updates ``m.stats.sccp``. Returns
    ``[folded, unreachable, changed_funcs]``. Does not introduce RC operations.
    """
    folded: int = 0
    unreachable: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = sccp_function(m.funcs[fi])
        folded += r[0]
        unreachable += r[1]
        if r[2] == 1:
            changed_funcs += 1
        fi += 1
    m.stats.sccp[0] += folded
    m.stats.sccp[1] += unreachable
    m.stats.sccp[2] += changed_funcs
    if folded > 0:
        ai: int = 0
        while ai < len(m.active_analyses):
            active: AnalysisManager = m.active_analyses[ai]
            active.invalidate(False)
            ai += 1
    return [folded, unreachable, changed_funcs]


def opt_sccp_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_sccp(m)
    return ir_emit_text(m)


def opt_sccp_report(total: list[int]) -> str:
    return ("opt=sccp folded_branches=" + str(total[0]) +
            " unreachable_blocks=" + str(total[1]) +
            " changed_funcs=" + str(total[2]))
