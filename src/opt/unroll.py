# Full unrolling for nested outer loops with small constant trip counts (1..8).
# Requires: single-latch natural loop with a unique single-pred chain writing LO,
# single-entry body, exit dominated solely by the header (no breaks), one IV
# store (IV = IV +/- STEP) in the latch, pure header instructions only used in
# the header, no slot.addr(IV), int scalar IV, no handlers/generators, and a
# cyclic body (inner loops stay intact for vectorization).
# Copy 0 is rewritten in place; copies 1..n-1 are appended with fresh vregs.
# Constants wrap explicitly to i64 to match native runtime arithmetic.

UNR_MAX_TRIP: int = 8
UNR_MAX_BODY_INSTS: int = 260
UNR_MAX_EXPANSION: int = 1100
UNR_MAX_FUNC_INSTS: int = 9000
UNR_MAX_ABS_VAL: int = 1099511627776  # +/-2^40
UNR_MAX_BOUND: int = 70368744177664   # +/-2^46
UNR_MAX_ROUNDS: int = 24

# Pure ops excluding bin/convert (checked separately by result type).
UNR_PURE_LITERAL: list[str] = [
    "const.int", "const.float", "const.str", "const.none", "const.big",
    "func.addr", "func.code", "mov", "load.slot", "load.global",
    "un.neg", "un.pos", "un.bitnot", "un.not",
    "cmp.lt", "cmp.le", "cmp.gt", "cmp.ge", "cmp.eq", "cmp.ne",
    "len", "index.get.unchecked", "field.get",
]
UNR_SAFE_FLOAT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul"]
UNR_SAFE_INT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and",
                               "bin.or", "bin.xor"]
# Conversions to int may raise; conversions to str allocate.
UNR_CONVERT_PURE: list[str] = ["bool", "float", "i8", "i16", "i32", "u8",
                              "u16", "u32", "u64"]
# Float targets are excluded from integer constant evaluation.
UNR_CONVERT_EVAL: list[str] = ["int", "bool", "i8", "i16", "i32", "u8",
                              "u16", "u32", "u64"]


class UnrPlan:
    h: int
    iv: int
    body_entry: int
    exit_block: int
    latch: int
    kind: str
    bound: int
    final_val: int    # LO + n * STEP
    trip: int
    vals: list[int]
    body: list[int]

    def __init__(self) -> None:
        self.h = -1
        self.iv = -1
        self.body_entry = -1
        self.exit_block = -1
        self.latch = -1
        self.kind = ""
        self.bound = 0
        self.final_val = 0
        self.trip = 0
        self.vals = []
        self.body = []


# Wrap to signed 64-bit so plain Python matches native i64 arithmetic.
def unr_wrap64(x: int) -> int:
    lo: int = x & 9223372036854775807
    hi: int = (x >> 63) & 1
    if hi == 1:
        return lo - 9223372036854775807 - 1
    return lo


def unr_flip_cmp(k: str) -> str:
    if k == "cmp.lt":
        return "cmp.gt"
    if k == "cmp.gt":
        return "cmp.lt"
    if k == "cmp.le":
        return "cmp.ge"
    if k == "cmp.ge":
        return "cmp.le"
    return k


def unr_cond(kind: str, cur: int, bound: int) -> bool:
    if kind == "cmp.lt":
        return cur < bound
    if kind == "cmp.le":
        return cur <= bound
    if kind == "cmp.gt":
        return cur > bound
    if kind == "cmp.ge":
        return cur >= bound
    if kind == "cmp.eq":
        return cur == bound
    if kind == "cmp.ne":
        return cur != bound
    return False


def unr_zero_inplace(a: list[int]) -> None:
    i: int = 0
    while i < len(a):
        a[i] = 0
        i += 1


def unr_slot_index(ins: IRInst) -> int:
    if ins.operands.slot < 0:
        raise ValueError("opt_unroll: bad slot arg: " + ins.args)
    return ins.operands.slot


def unr_rt_name(ins: IRInst) -> str:
    return ins.operands.symbol


def unr_terminator(ins: IRInst) -> bool:
    if ins.op == "jump" or ins.op == "branch" or ins.op == "return":
        return True
    return ins.op == "call.rt" and runtime_entry(unr_rt_name(ins)).noreturn


def unr_inst_pure(ins: IRInst) -> int:
    op: str = ins.op
    if ir_op_in(UNR_PURE_LITERAL, op) == 1:
        return 1
    if len(op) >= 4 and op.startswith("bin."):
        t: str = ins.typ
        if t in ("str", "complex"):
            return 0
        if t == "float":
            return ir_op_in(UNR_SAFE_FLOAT_BINS, op)
        return ir_op_in(UNR_SAFE_INT_BINS, op)
    if op == "convert":
        return ir_op_in(UNR_CONVERT_PURE, ins.typ)
    return 0


def unr_is_generator(f: IRFunc) -> bool:
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        for item in insts:
            op: str = item.op
            if op in ("gen.yield", "gen.await"):
                return True
        bi += 1
    return False


# Returns [def_blk, def_pos]: -1 = undefined, -2 = multiple definitions.
def unr_defs_build(f: IRFunc) -> list[list[int]]:
    nv: int = ir_func_vreg_count(f)
    dblk: list[int] = ir_minus_list(nv)
    dpos: list[int] = ir_minus_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            d: int = insts[ii].dst
            if d >= 0 and d < nv:
                if dblk[d] == -1:
                    dblk[d] = bi
                    dpos[d] = ii
                else:
                    dblk[d] = -2
                    dpos[d] = -2
            ii += 1
        bi += 1
    return [dblk, dpos]


def unr_def_inst(f: IRFunc, dblk: list[int], dpos: list[int], r: int) -> IRInst:
    if r < 0 or r >= len(dblk):
        return IRInst()
    b: int = dblk[r]
    p: int = dpos[r]
    if b < 0 or b >= len(f.blocks):
        return IRInst()
    insts: list[IRInst] = f.blocks[b].insts
    if p < 0 or p >= len(insts):
        return IRInst()
    return insts[p]


# Preserves parallel edges because analysis inspects multiplicity.
def unr_build_preds(f: IRFunc) -> list[list[int]]:
    nb: int = len(f.blocks)
    preds: list[list[int]] = []
    b: int = 0
    while b < nb:
        preds.append([])
        b += 1
    b = 0
    while b < nb:
        insts: list[IRInst] = f.blocks[b].insts
        if not insts:
            if b + 1 < nb:
                preds[b + 1].append(b)
            b += 1
            continue
        last: IRInst = insts[len(insts) - 1]
        if last.op == "jump":
            tg: list[int] = ir_inst_bb_targets(last)
            t: int = tg[0]
            if t >= 0 and t < nb:
                preds[t].append(b)
        elif last.op == "branch":
            tg = ir_inst_bb_targets(last)
            k: int = 0
            while k < len(tg):
                t = tg[k]
                if t >= 0 and t < nb:
                    preds[t].append(b)
                k += 1
        elif not unr_terminator(last):
            if b + 1 < nb:
                preds[b + 1].append(b)
        b += 1
    return preds


# Recursive i64 constant evaluation; returns [ok, val].
def unr_eval_const(f: IRFunc, dblk: list[int], dpos: list[int], r: int, depth: int) -> list[int]:
    if r < 0 or depth > 8:
        return [0, 0]
    in_: IRInst = unr_def_inst(f, dblk, dpos, r)
    op: str = in_.op
    if op == "":
        return [0, 0]
    if op == "const.int":
        return [1, ir_parse_int_text(in_.operands.immediate, "unr const.int")]
    if op == "mov":
        if len(in_.uses) < 1:
            return [0, 0]
        return unr_eval_const(f, dblk, dpos, in_.uses[0], depth + 1)
    if len(op) >= 4 and op.startswith("bin."):
        if in_.typ == "float":
            return [0, 0]
        if len(in_.uses) < 2:
            return [0, 0]
        ra: list[int] = unr_eval_const(f, dblk, dpos, in_.uses[0], depth + 1)
        if ra[0] == 0:
            return [0, 0]
        rb: list[int] = unr_eval_const(f, dblk, dpos, in_.uses[1], depth + 1)
        if rb[0] == 0:
            return [0, 0]
        x: int = ra[1]
        y: int = rb[1]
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
        elif op == "bin.xor":
            v = x ^ y
        else:
            return [0, 0]
        return [1, unr_wrap64(v)]
    if len(op) >= 3 and op.startswith("un."):
        if len(in_.uses) < 1:
            return [0, 0]
        rx: list[int] = unr_eval_const(f, dblk, dpos, in_.uses[0], depth + 1)
        if rx[0] == 0:
            return [0, 0]
        x = rx[1]
        if op == "un.neg":
            return [1, unr_wrap64(0 - x)]
        if op == "un.pos":
            return [1, x]
        if op == "un.bitnot":
            return [1, unr_wrap64(~x)]
        if op == "un.not":
            if x == 0:
                return [1, 1]
            return [1, 0]
        return [0, 0]
    if op == "convert":
        if len(in_.uses) < 1:
            return [0, 0]
        if in_.typ == "":
            return [0, 0]
        if ir_op_in(UNR_CONVERT_EVAL, in_.typ) == 0:
            return [0, 0]
        return unr_eval_const(f, dblk, dpos, in_.uses[0], depth + 1)
    if len(op) >= 4 and op.startswith("cmp."):
        if len(in_.uses) < 2:
            return [0, 0]
        ra = unr_eval_const(f, dblk, dpos, in_.uses[0], depth + 1)
        if ra[0] == 0:
            return [0, 0]
        rb = unr_eval_const(f, dblk, dpos, in_.uses[1], depth + 1)
        if rb[0] == 0:
            return [0, 0]
        x = ra[1]
        y = rb[1]
        if op == "cmp.lt":
            if x < y:
                return [1, 1]
            return [1, 0]
        if op == "cmp.le":
            if x <= y:
                return [1, 1]
            return [1, 0]
        if op == "cmp.gt":
            if x > y:
                return [1, 1]
            return [1, 0]
        if op == "cmp.ge":
            if x >= y:
                return [1, 1]
            return [1, 0]
        if op == "cmp.eq":
            if x == y:
                return [1, 1]
            return [1, 0]
        if op == "cmp.ne":
            if x != y:
                return [1, 1]
            return [1, 0]
        return [0, 0]
    return [0, 0]


# True iff every vreg in dsts is read only inside blocks with allowed[b] == 1.
def unr_dsts_only_used_in(f: IRFunc, dsts: list[int], allowed: list[int]) -> bool:
    if not dsts:
        return True
    nv: int = ir_func_vreg_count(f)
    want: list[int] = ir_zero_list(nv)
    i: int = 0
    while i < len(dsts):
        d: int = dsts[i]
        if d >= 0 and d < nv:
            want[d] = 1
        i += 1
    bi: int = 0
    while bi < len(f.blocks):
        if allowed[bi] == 0:
            insts: list[IRInst] = f.blocks[bi].insts
            for ii in range(len(insts)):
                us: list[int] = insts[ii].uses
                for item in us:
                    v: int = item
                    if v >= 0 and v < nv:
                        if want[v] == 1:
                            return False
        bi += 1
    return True


# Three-color DFS within body blocks; returns 1 if the body contains an inner cycle.
def unr_dfs_cycle(f: IRFunc, b: int, color: list[int], inbody: list[int]) -> int:
    color[b] = 1
    bi: list[IRInst] = f.blocks[b].insts
    ts: list[int] = [-1, -1]
    nt: int = 0
    if bi:
        last: IRInst = bi[len(bi) - 1]
        if last.op == "jump":
            tg: list[int] = ir_inst_bb_targets(last)
            ts[0] = tg[0]
            nt = 1
        elif last.op == "branch":
            tg = ir_inst_bb_targets(last)
            ts[0] = tg[0]
            ts[1] = tg[1]
            nt = 2
    i: int = 0
    while i < nt:
        t: int = ts[i]
        if t >= 0 and t < len(inbody):
            if inbody[t] == 1:
                if color[t] == 1:
                    return 1
                if color[t] == 0:
                    if unr_dfs_cycle(f, t, color, inbody) == 1:
                        return 1
        i += 1
    color[b] = 2
    return 0


# Match operand pair for IV = load.slot(IV) +/- const; returns [ok, const_val].
def unr_load_ok(f: IRFunc, dblk: list[int], dpos: list[int], inbody: list[int],
                iv: int, ld_reg: int, const_reg: int) -> list[int]:
    if ld_reg < 0:
        return [0, 0]
    ld: IRInst = unr_def_inst(f, dblk, dpos, ld_reg)
    if ld.op != "load.slot":
        return [0, 0]
    if unr_slot_index(ld) != iv:
        return [0, 0]
    if ld.dst < 0 or ld.dst >= len(dblk):
        return [0, 0]
    ldb: int = dblk[ld.dst]
    if ldb < 0 or ldb >= len(inbody) or inbody[ldb] == 0:
        return [0, 0]
    return unr_eval_const(f, dblk, dpos, const_reg, 0)


# Returns preheader index and fills pl/inbody on match, or -1 otherwise.
def unr_analyze(f: IRFunc, h: int, dblk: list[int], dpos: list[int],
                preds: list[list[int]], pl: UnrPlan, inbody: list[int]) -> int:
    nb: int = len(f.blocks)
    hinsts: list[IRInst] = f.blocks[h].insts
    nh: int = len(hinsts)
    if h < 1 or nh < 3:
        return -1
    br: IRInst = hinsts[nh - 1]
    if br.op != "branch" or len(br.uses) < 1:
        return -1
    tg: list[int] = ir_inst_bb_targets(br)
    if len(tg) != 2:
        return -1
    if tg[0] < 0 or tg[1] < 0 or tg[0] == tg[1]:
        return -1
    cond: int = br.uses[0]
    if cond < 0:
        return -1
    cmp_ins: IRInst = hinsts[nh - 2]
    cmpkind: str = cmp_ins.op
    if len(cmpkind) < 4 or not cmpkind.startswith("cmp."):
        return -1
    if cmp_ins.dst != cond:
        return -1
    if len(cmp_ins.uses) < 2:
        return -1
    # Two separate scans (lhs then rhs) keep IV selection deterministic when both sides load slots.
    iv: int = -1
    bound_reg: int = -1
    kind: str = cmpkind
    i: int = 0
    while i + 2 < nh:
        in_ = hinsts[i]
        if in_.op == "load.slot" and in_.dst == cmp_ins.uses[0]:
            iv = unr_slot_index(in_)
            bound_reg = cmp_ins.uses[1]
            break
        i += 1
    if iv < 0:
        i = 0
        while i + 2 < nh:
            in_ = hinsts[i]
            if in_.op == "load.slot" and in_.dst == cmp_ins.uses[1]:
                iv = unr_slot_index(in_)
                bound_reg = cmp_ins.uses[0]
                kind = unr_flip_cmp(cmpkind)
                break
            i += 1
    if iv < 0:
        return -1
    if iv >= len(f.slot_tys):
        return -1
    if f.slot_tys[iv] != "int":
        return -1
    rb: list[int] = unr_eval_const(f, dblk, dpos, bound_reg, 0)
    if rb[0] == 0:
        return -1
    bound: int = rb[1]
    if bound > UNR_MAX_ABS_VAL or bound < -UNR_MAX_ABS_VAL:
        return -1
    # True latch: natural loop back to h contains body_entry and excludes exit_block.
    latch_cands: list[int] = []
    b: int = 0
    while b < nb:
        if b != h:
            bi: list[IRInst] = f.blocks[b].insts
            if len(bi) > 0:
                last: IRInst = bi[len(bi) - 1]
                if last.op == "jump":
                    jt: list[int] = ir_inst_bb_targets(last)
                    if len(jt) == 1 and jt[0] == h:
                        latch_cands.append(b)
        b += 1
    if not latch_cands:
        return -1
    body_entry: int = tg[0]
    exit_block: int = tg[1]
    if body_entry >= nb or exit_block >= nb:
        return -1
    latch: int = -1
    ci: int = 0
    while ci < len(latch_cands):
        cand: int = latch_cands[ci]
        unr_zero_inplace(inbody)
        stack: list[int] = [cand]
        inbody[cand] = 1
        while stack:
            x: int = stack[len(stack) - 1]
            stack.pop()
            qs: list[int] = preds[x]
            qi: int = 0
            while qi < len(qs):
                q: int = qs[qi]
                if q != h and inbody[q] == 0:
                    inbody[q] = 1
                    stack.append(q)
                qi += 1
        if inbody[body_entry] == 1 and inbody[exit_block] == 0:
            latch = cand
            break
        ci += 1
    if latch < 0:
        return -1
    # Require single-entry body and a unique outside predecessor for h.
    b = 0
    while b < nb:
        if inbody[b] == 1:
            qs = preds[b]
            qi = 0
            while qi < len(qs):
                q = qs[qi]
                if q != h and inbody[q] == 0:
                    return -1
                qi += 1
        b += 1
    pre: int = -1
    qs = preds[h]
    qi = 0
    while qi < len(qs):
        q = qs[qi]
        if inbody[q] == 0:
            if q == h:
                return -1
            if pre >= 0:
                return -1
            pre = q
        qi += 1
    if pre < 0:
        return -1
    # Reject loops with break/else paths reaching exit_block.
    ex_preds: list[int] = preds[exit_block]
    if len(ex_preds) != 1 or ex_preds[0] != h:
        return -1
    # Body blocks must terminate explicitly and stay inside the loop (only latch returns to h).
    iv_store_count: int = 0
    iv_store_block: int = -1
    b = 0
    while b < nb:
        if inbody[b] == 1:
            bi = f.blocks[b].insts
            if len(bi) == 0:
                return -1
            last = bi[len(bi) - 1]
            if not unr_terminator(last):
                return -1
            if last.op == "jump":
                jt = ir_inst_bb_targets(last)
                t: int = jt[0]
                if t == h:
                    if b != latch:
                        return -1
                else:
                    if t < 0 or t >= nb or inbody[t] == 0:
                        return -1
            elif last.op == "branch":
                bt: list[int] = ir_inst_bb_targets(last)
                k: int = 0
                while k < len(bt):
                    t = bt[k]
                    if t < 0 or t >= nb or inbody[t] == 0:
                        return -1
                    k += 1
            ii: int = 0
            while ii < len(bi):
                in_ = bi[ii]
                if in_.op == "store.slot" and unr_slot_index(in_) == iv:
                    iv_store_count += 1
                    iv_store_block = b
                ii += 1
        b += 1
    if iv_store_count != 1 or iv_store_block != latch:
        return -1
    # Header is removed after unrolling, so its instructions must be pure and header-local.
    h_dsts: list[int] = []
    i = 0
    while i + 2 < nh:
        in_ = hinsts[i]
        if unr_inst_pure(in_) == 0:
            return -1
        if in_.dst >= 0:
            h_dsts.append(in_.dst)
        i += 1
    if cmp_ins.dst >= 0:
        h_dsts.append(cmp_ins.dst)
    only_h: list[int] = ir_zero_list(nb)
    only_h[h] = 1
    if not unr_dsts_only_used_in(f, h_dsts, only_h):
        return -1
    # Latch must update IV as load.slot(IV) +/- non-zero foldable constant.
    iv_store: IRInst = IRInst()
    bi = f.blocks[latch].insts
    iv_store_pos: int = -1
    ii = 0
    while ii < len(bi):
        if bi[ii].op == "store.slot" and unr_slot_index(bi[ii]) == iv:
            iv_store = bi[ii]
            iv_store_pos = ii
        ii += 1
    if iv_store.op == "" or iv_store_pos < 0:
        return -1
    # Cloned IV loads are folded to the current iteration constant; a latch
    # load after the induction store would observe the next iteration value.
    ii = iv_store_pos + 1
    while ii < len(bi):
        if bi[ii].op == "load.slot" and unr_slot_index(bi[ii]) == iv:
            return -1
        ii += 1
    if len(iv_store.uses) < 1:
        return -1
    inc_reg: int = iv_store.uses[0]
    inc_block: int = -1
    if inc_reg >= 0 and inc_reg < len(dblk):
        inc_block = dblk[inc_reg]
    if inc_block < 0 or inc_block >= nb or inbody[inc_block] == 0:
        return -1
    inc: IRInst = unr_def_inst(f, dblk, dpos, inc_reg)
    if inc.op != "bin.add" and inc.op != "bin.sub":
        return -1
    if len(inc.uses) < 2:
        return -1
    step_const: int = 0
    got: bool = False
    r1: list[int] = unr_load_ok(f, dblk, dpos, inbody, iv, inc.uses[0], inc.uses[1])
    if r1[0] == 1:
        step_const = r1[1]
        got = True
    elif inc.op == "bin.add":
        r2: list[int] = unr_load_ok(f, dblk, dpos, inbody, iv, inc.uses[1], inc.uses[0])
        if r2[0] == 1:
            step_const = r2[1]
            got = True
    if not got:
        return -1
    step: int = step_const
    if inc.op == "bin.sub":
        # Negating INT64_MIN overflows signed 64-bit.
        step = 0 - step_const
        if step_const == (-9223372036854775807 - 1):
            return -1
    if step == 0:
        return -1
    if step > UNR_MAX_ABS_VAL or step < -UNR_MAX_ABS_VAL:
        return -1
    # Only unroll outer loops whose body contains another loop.
    color: list[int] = ir_zero_list(nb)
    has_inner: int = 0
    b = 0
    while b < nb:
        if has_inner == 1:
            break
        if inbody[b] == 1 and color[b] == 0:
            has_inner = unr_dfs_cycle(f, b, color, inbody)
        b += 1
    if has_inner == 0:
        return -1
    # Walk the unique-predecessor chain above pre to find the last store to IV.
    edge: bool = False
    pinsts0: list[IRInst] = f.blocks[pre].insts
    if pinsts0:
        plast: IRInst = pinsts0[len(pinsts0) - 1]
        if plast.op == "jump":
            pt: list[int] = ir_inst_bb_targets(plast)
            if pt[0] == h:
                edge = True
        elif plast.op == "branch":
            pt = ir_inst_bb_targets(plast)
            k = 0
            while k < len(pt):
                if pt[k] == h:
                    edge = True
                k += 1
    if not edge:
        return -1
    lo: int = 0
    have_lo: bool = False
    cur: int = pre
    guard: int = 0
    while guard < nb:
        pinsts: list[IRInst] = f.blocks[cur].insts
        it: int = len(pinsts) - 1
        while it >= 0:
            in_ = pinsts[it]
            if in_.op == "store.slot" and unr_slot_index(in_) == iv:
                if len(in_.uses) < 1:
                    return -1
                rl: list[int] = unr_eval_const(f, dblk, dpos, in_.uses[0], 0)
                if rl[0] == 0:
                    return -1
                lo = rl[1]
                have_lo = True
                break
            it -= 1
        if have_lo:
            break
        qs = preds[cur]
        if len(qs) != 1:
            break
        q = qs[0]
        if q == h or q == cur:
            break
        if inbody[q] == 1:
            break
        cur = q
        guard += 1
    if not have_lo:
        return -1
    if lo > UNR_MAX_ABS_VAL or lo < -UNR_MAX_ABS_VAL:
        return -1
    # Body vregs must not escape the loop, and IV must not have its address taken.
    body_dsts: list[int] = []
    b = 0
    while b < nb:
        bi = f.blocks[b].insts
        ii = 0
        while ii < len(bi):
            in_ = bi[ii]
            if in_.op == "slot.addr" and unr_slot_index(in_) == iv:
                return -1
            if inbody[b] == 1 and in_.dst >= 0:
                body_dsts.append(in_.dst)
            ii += 1
        b += 1
    if not unr_dsts_only_used_in(f, body_dsts, inbody):
        return -1
    vals: list[int] = []
    cur = lo
    while unr_cond(kind, cur, bound):
        if len(vals) >= UNR_MAX_TRIP:
            return -1
        vals.append(cur)
        nxt: int = cur + step
        if nxt > UNR_MAX_BOUND or nxt < -UNR_MAX_BOUND:
            return -1
        cur = nxt
    if not vals:
        return -1
    body_insts: int = 0
    b = 0
    while b < nb:
        if inbody[b] == 1:
            body_insts += len(f.blocks[b].insts)
        b += 1
    n: int = len(vals)
    if body_insts > UNR_MAX_BODY_INSTS:
        return -1
    if n * body_insts > UNR_MAX_EXPANSION:
        return -1
    fn_insts: int = 0
    b = 0
    while b < len(f.blocks):
        fn_insts += len(f.blocks[b].insts)
        b += 1
    if fn_insts + n * body_insts > UNR_MAX_FUNC_INSTS:
        return -1
    pl.h = h
    pl.iv = iv
    pl.body_entry = body_entry
    pl.exit_block = exit_block
    pl.latch = latch
    pl.kind = kind
    pl.bound = bound
    pl.final_val = cur
    pl.trip = n
    pl.vals = vals
    b = 0
    while b < nb:
        if inbody[b] == 1:
            pl.body.append(b)
        b += 1
    return pre


def unr_next_iter(k: int, n: int, B0: int, exit_block: int, start: list[int], pos: list[int]) -> int:
    if k + 1 < n:
        return start[k + 1] + pos[B0]
    return exit_block


def unr_remap_t(k: int, t: int, n: int, B0: int, h: int, exit_block: int, start: list[int], pos: list[int]) -> int:
    if t < 0:
        return t
    if t == h:
        return unr_next_iter(k, n, B0, exit_block, start, pos)
    if t < len(pos):
        if pos[t] >= 0:
            return start[k] + pos[t]
    return t


def unr_set_jump_target(ins: IRInst, t: int) -> None:
    ir_set_jump(ins, t)


def unr_set_branch_targets(ins: IRInst, t0: int, t1: int) -> None:
    ir_set_branch(ins, ins.uses[0], t0, t1)


def unr_apply(f: IRFunc, pl: UnrPlan, pre: int) -> int:
    n: int = pl.trip
    nb: int = len(f.blocks)
    B0: int = pl.body_entry
    body: list[int] = pl.body
    nbody: int = len(body)
    pos: list[int] = ir_minus_list(nb)
    i: int = 0
    while i < nbody:
        pos[body[i]] = i
        i += 1
    # Copy 0 stays in place; copies 1..n-1 are appended starting at start[k].
    start: list[int] = ir_zero_list(n)
    base: int = nb
    k: int = 1
    while k < n:
        start[k] = base
        base += nbody
        k += 1
    nv_orig: int = ir_func_vreg_count(f)
    nv_cur: int = nv_orig
    clones: list[IRBlock] = []
    k = 1
    while k < n:
        # One vreg map per copy; consume a fresh ID per dst even on duplicate defs.
        vm: list[int] = ir_minus_list(nv_orig)
        i = 0
        while i < nbody:
            insts: list[IRInst] = f.blocks[body[i]].insts
            ii: int = 0
            while ii < len(insts):
                d: int = insts[ii].dst
                if d >= 0:
                    if d < nv_orig:
                        if vm[d] < 0:
                            vm[d] = nv_cur
                    nv_cur += 1
                ii += 1
            i += 1
        i = 0
        while i < nbody:
            b: int = body[i]
            src: list[IRInst] = f.blocks[b].insts
            out_insts: list[IRInst] = []
            ii = 0
            while ii < len(src):
                s: IRInst = src[ii]
                ii += 1
                if s.op == "store.slot" and unr_slot_index(s) == pl.iv:
                    continue
                if s.op == "load.slot" and unr_slot_index(s) == pl.iv:
                    d2: int = s.dst
                    if d2 >= 0 and d2 < nv_orig:
                        if vm[d2] >= 0:
                            d2 = vm[d2]
                    value_inst: IRInst = ir_make("const.int", d2, s.typ, [], pl.vals[k], s.line)
                    value_inst.origin = s.origin
                    out_insts.append(value_inst)
                    continue
                ins: IRInst = ir_inst_clone(s)
                if ins.dst >= 0 and ins.dst < nv_orig:
                    if vm[ins.dst] >= 0:
                        ins.dst = vm[ins.dst]
                if ins.op == "jump":
                    nt: int = unr_remap_t(k, ins.operands.target, n, B0, pl.h, pl.exit_block,
                                          start, pos)
                    ir_set_jump(ins, nt)
                elif ins.op == "branch":
                    cond: int = ins.uses[0]
                    if cond >= 0 and cond < len(vm) and vm[cond] >= 0:
                        cond = vm[cond]
                    nt0: int = unr_remap_t(k, ins.operands.target, n, B0, pl.h, pl.exit_block,
                                           start, pos)
                    nt1: int = unr_remap_t(k, ins.operands.target2, n, B0, pl.h, pl.exit_block,
                                           start, pos)
                    ir_set_branch(ins, cond, nt0, nt1)
                else:
                    mapped: list[int] = []
                    uq: int = 0
                    while uq < len(ins.uses):
                        u: int = ins.uses[uq]
                        if u >= 0 and u < len(vm) and vm[u] >= 0:
                            u = vm[u]
                        mapped.append(u)
                        uq += 1
                    ins.uses = mapped
                    ir_inst_rebuild(ins)
                out_insts.append(ins)
            clones.append(IRBlock(0, f.blocks[b].name + ".u" + str(k), out_insts))
            i += 1
        k += 1
    # Rewrite copy 0 in place: fold IV loads, drop IV stores, retarget h.
    i = 0
    while i < nbody:
        b = body[i]
        insts2: list[IRInst] = f.blocks[b].insts
        ii = 0
        while ii < len(insts2):
            if insts2[ii].op == "load.slot" and unr_slot_index(insts2[ii]) == pl.iv:
                ir_set_number(insts2[ii], insts2[ii].dst, "const.int",
                              str(pl.vals[0]))
            ii += 1
        keep: list[IRInst] = []
        ii = 0
        while ii < len(insts2):
            if not (insts2[ii].op == "store.slot" and
                    unr_slot_index(insts2[ii]) == pl.iv):
                keep.append(insts2[ii])
            ii += 1
        f.blocks[b].insts = keep
        insts2 = f.blocks[b].insts
        if len(insts2) > 0:
            last: IRInst = insts2[len(insts2) - 1]
            ni0: int = unr_next_iter(0, n, B0, pl.exit_block, start, pos)
            if last.op == "jump":
                jt = ir_inst_bb_targets(last)
                if jt[0] == pl.h:
                    unr_set_jump_target(last, ni0)
            elif last.op == "branch":
                bt = ir_inst_bb_targets(last)
                nt0 = bt[0]
                nt1 = bt[1]
                chg: bool = False
                if nt0 == pl.h:
                    nt0 = ni0
                    chg = True
                if nt1 == pl.h:
                    nt1 = ni0
                    chg = True
                if chg:
                    unr_set_branch_targets(last, nt0, nt1)
        i += 1
    for clone in clones:
        ir_append_block(f, clone)
    pinsts: list[IRInst] = f.blocks[pre].insts
    if pinsts:
        plast = pinsts[len(pinsts) - 1]
        if plast.op == "jump":
            jt = ir_inst_bb_targets(plast)
            if jt[0] == pl.h:
                unr_set_jump_target(plast, B0)
        elif plast.op == "branch":
            bt = ir_inst_bb_targets(plast)
            nt0 = bt[0]
            nt1 = bt[1]
            chg = False
            if nt0 == pl.h:
                nt0 = B0
                chg = True
            if nt1 == pl.h:
                nt1 = B0
                chg = True
            if chg:
                unr_set_branch_targets(plast, nt0, nt1)
    # Restore IV at exit if read outside the loop (later DCE removes dead stores).
    outside_read: bool = False
    b = 0
    while b < nb:
        if outside_read:
            break
        if b != pl.h and pos[b] < 0:
            insts3: list[IRInst] = f.blocks[b].insts
            ii = 0
            while ii < len(insts3):
                if insts3[ii].op == "load.slot" and unr_slot_index(insts3[ii]) == pl.iv:
                    outside_read = True
                    break
                ii += 1
        b += 1
    if outside_read:
        if pl.exit_block >= 0 and pl.exit_block < nb:
            e_insts: list[IRInst] = f.blocks[pl.exit_block].insts
            fd: int = nv_cur
            nv_cur += 1
            c_ins: IRInst = ir_make("const.int", fd, f.slot_tys[pl.iv], [], pl.final_val, 0)
            st_ins: IRInst = ir_make("store.slot", -1, "", [fd], pl.iv, 0)
            e_insts.insert(0, c_ins)
            e_insts.insert(1, st_ins)
    return 1


def unr_has_header_candidate(f: IRFunc) -> bool:
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        n: int = len(insts)
        if n >= 3:
            if insts[n - 1].op == "branch":
                op: str = insts[n - 2].op
                if len(op) >= 4 and op.startswith("cmp."):
                    return True
        bi += 1
    return False


def unr_unroll_function(f: IRFunc) -> int:
    if ir_func_has_handlers(f) == 1:
        return 0
    if unr_is_generator(f):
        return 0
    count: int = 0
    rnd: int = 0
    while rnd < UNR_MAX_ROUNDS:
        nb: int = len(f.blocks)
        if nb < 3:
            break
        if not unr_has_header_candidate(f):
            break
        defs: list[list[int]] = unr_defs_build(f)
        dblk: list[int] = defs[0]
        dpos: list[int] = defs[1]
        preds: list[list[int]] = unr_build_preds(f)
        did: int = 0
        h: int = 1
        while h < nb:
            if did == 1:
                break
            insts: list[IRInst] = f.blocks[h].insts
            nh: int = len(insts)
            if nh < 3 or insts[nh - 1].op != "branch":
                h += 1
                continue
            pl: UnrPlan = UnrPlan()
            inbody: list[int] = ir_zero_list(nb)
            pre: int = unr_analyze(f, h, dblk, dpos, preds, pl, inbody)
            if pre < 0:
                h += 1
                continue
            did = unr_apply(f, pl, pre)
            count += 1
            h += 1
        if did == 0:
            break
        rnd += 1
    return count


def opt_pass_unroll_const_loops(m: IRModule) -> list[int]:
    """Unroll loops with constant trip counts across all functions in ``m``.

    Mutates ``m`` in place and updates ``m.stats.unroll``. Returns
    ``[0, 0, 0, changed_funcs]``. Does not introduce RC operations.
    """
    changed: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: int = unr_unroll_function(m.funcs[fi])
        if r > 0:
            changed += 1
            m.stats.unroll[0] += r
        fi += 1
    m.stats.unroll[1] += changed
    return [0, 0, 0, changed]
