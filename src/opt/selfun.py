# Bounded self-recursion unrolling for pure scalar (int/bool) functions.
# Inlines each recursive call site against a pre-edit snapshot in reverse order,
# stopping if any layer exceeds its size or instruction allowlist.

SU_LAYERS: int = 2

SU_SCALAR_NAMES: list[str] = ["int", "bool"]
SU_FIXED_NAMES: list[str] = ["i8", "i16", "i32", "u8", "u16", "u32", "u64"]
SU_SAFE_FLOAT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul"]
SU_SAFE_INT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and", "bin.or",
                               "bin.xor"]
SU_PURE_LITERAL: list[str] = [
    "const.int", "const.float", "const.str", "const.big", "const.none",
    "func.addr", "func.code", "mov", "load.slot", "load.global",
    "un.neg", "un.pos", "un.bitnot", "un.not",
    "cmp.lt", "cmp.le", "cmp.gt", "cmp.ge", "cmp.eq", "cmp.ne",
    "len", "index.get.unchecked", "field.get",
]

SU_BODY_WL: list[str] = ["load.slot", "store.slot", "const.int", "convert",
                        "branch", "jump", "return"]


# Integer convert targets are conservatively treated as raising without function context.
def su_inst_pure(ins: IRInst) -> int:
    op: str = ins.op
    if ir_op_in(SU_PURE_LITERAL, op) == 1:
        return 1
    if len(op) >= 4 and op.startswith("bin."):
        t: str = ins.typ
        if t == "str" or t == "complex":
            return 0
        if t == "float":
            return ir_op_in(SU_SAFE_FLOAT_BINS, op)
        return ir_op_in(SU_SAFE_INT_BINS, op)
    if op == "convert":
        t = ins.typ
        if t == "" or t == "int" or t == "str":
            return 0
        if ir_op_in(SU_FIXED_NAMES, t) == 1 or t == "float" or t == "bool":
            return 1
        return 0
    return 0


def su_body_ok(op: str) -> bool:
    if ir_op_in(SU_BODY_WL, op) == 1:
        return True
    if len(op) >= 4 and op.startswith("bin."):
        return True
    if len(op) >= 3 and op.startswith("un."):
        return True
    if len(op) >= 4 and op.startswith("cmp."):
        return True
    return False


def su_dce(f: IRFunc, analyses: FunctionAnalyses) -> int:
    nv: int = ir_func_vreg_count(f)
    ud: IRUseDef = analyses.use_def()
    uses: list[int] = ud.uses[:]
    deleted: int = 0
    changed: bool = True
    while changed:
        changed = False
        bi: int = 0
        while bi < len(f.blocks):
            keep: list[IRInst] = []
            insts: list[IRInst] = f.blocks[bi].insts
            ii: int = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                dead: bool = False
                if ins.dst >= 0:
                    if ins.dst >= nv or uses[ins.dst] == 0:
                        if su_inst_pure(ins) == 1:
                            dead = True
                if dead:
                    q: int = 0
                    while q < len(ins.uses):
                        u: int = ins.uses[q]
                        if u >= 0 and u < nv:
                            uses[u] -= 1
                        q += 1
                    deleted += 1
                    changed = True
                else:
                    keep.append(ins)
                ii += 1
            f.blocks[bi].insts = keep
            bi += 1
    return deleted


# Deep-copy before self-inlining so snapshot reads do not alias edits.
def su_clone_func(f: IRFunc) -> IRFunc:
    blocks: list[IRBlock] = []
    bi: int = 0
    while bi < len(f.blocks):
        b: IRBlock = f.blocks[bi]
        insts: list[IRInst] = []
        ii: int = 0
        while ii < len(b.insts):
            insts.append(ir_inst_clone(b.insts[ii]))
            ii += 1
        blocks.append(IRBlock(b.number, b.name, insts))
        bi += 1
    params: list[IRParam] = []
    pi: int = 0
    while pi < len(f.params):
        params.append(IRParam(f.params[pi].slot, f.params[pi].ty))
        pi += 1
    slots: list[str] = []
    si: int = 0
    while si < len(f.slot_tys):
        slots.append(f.slot_tys[si])
        si += 1
    g: IRFunc = IRFunc(f.index, f.label, f.ret, params, slots, blocks)
    g.vreg_size = f.vreg_size
    g.handler_flag = f.handler_flag
    return g


def su_function(work: InlineWork, m: IRModule, fi: int, layer: int) -> bool:
    f: IRFunc = m.funcs[fi]
    if ir_func_has_handlers(f) == 1:
        return False
    if inl_has_eh(f) == 1:
        return False
    max_blocks: int = 12
    max_sites: int = 4
    max_inst: int = 96
    max_growth: int = 384
    if layer < 2:
        max_blocks = 3
        max_sites = 2
        max_inst = 24
        max_growth = 64
    if len(f.blocks) == 0 or len(f.blocks) > max_blocks:
        return False
    # Preparatory DCE may change this function even when no recursive call qualifies.
    analyses: FunctionAnalyses = ir_function_analyses(m, fi)
    if su_dce(f, analyses) > 0:
        analyses.invalidate_values()
        m.analysis_version += 1
    n: int = inl_func_inst_count(f)
    if n > max_inst:
        return False
    if ir_op_in(SU_SCALAR_NAMES, f.ret) == 0:
        return False
    s: int = 0
    while s < len(f.slot_tys):
        if ir_op_in(SU_SCALAR_NAMES, f.slot_tys[s]) == 0:
            return False
        s += 1
    p: int = 0
    while p < len(f.params):
        pr: IRParam = f.params[p]
        if ir_op_in(SU_SCALAR_NAMES, pr.ty) == 0 or pr.slot < 0:
            return False
        p += 1
    site_bi: list[int] = []
    site_ii: list[int] = []
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "call.direct" and bce_direct_idx(ins) == fi:
                if len(inl_call_args(ins)) != len(f.params):
                    return False
                site_bi.append(bi)
                site_ii.append(ii)
                ii += 1
                continue
            if not su_body_ok(ins.op):
                return False
            ii += 1
        bi += 1
    sites: int = len(site_bi)
    if sites == 0 or sites > max_sites:
        return False
    if n * sites > max_growth:
        return False
    snap_nv: int = work.nv[fi]
    snap: IRFunc = su_clone_func(f)
    facts: tuple[list[int], list[int], list[int], int] = inl_callee_facts(snap, snap_nv)
    k: int = sites - 1
    while k >= 0:
        bi = site_bi[k]
        ii = site_ii[k]
        call: IRInst = ir_inst_clone(f.blocks[bi].insts[ii])
        inl_at_nv(work, f, fi, bi, ii, snap, fi, call, facts, snap_nv)
        k -= 1
    analyses.invalidate()
    m.stats.self_unroll[1] += sites
    return True


def opt_pass_self_unroll(m: IRModule) -> list[int]:
    """Unroll eligible direct self-recursive functions up to ``SU_LAYERS`` levels.

    Mutates ``m`` in place, stopping further layers for a function if a layer
    fails, and preserves RC ownership at unrolled call boundaries.
    """
    work: InlineWork = inl_prepare(m, 0)
    nf: int = len(m.funcs)
    sites0: int = m.stats.self_unroll[1]
    unrolled: int = 0
    changed: int = 0
    fi = 0
    while fi < nf:
        if su_function(work, m, fi, 1):
            unrolled += 1
            layer: int = 2
            while layer <= SU_LAYERS:
                if not su_function(work, m, fi, layer):
                    break
                unrolled += 1
                layer += 1
            changed += 1
        fi += 1
    m.stats.self_unroll[0] += unrolled
    m.stats.self_unroll[2] += changed
    res: list[int] = [unrolled, m.stats.self_unroll[1] - sites0, changed]
    return res


def opt_selfun_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_self_unroll(m)
    return ir_emit_text(m)


def opt_selfun_report(stats: OptStats) -> str:
    return ("opt=self_unroll unrolled=" + str(stats.self_unroll[0]) +
            " sites=" + str(stats.self_unroll[1]) +
            " changed_funcs=" + str(stats.self_unroll[2]))
