# Conservative dominator-scoped global value numbering for optional IR passes.
# Reuses pure scalar expressions across dominated blocks and unaddressed local
# scalar slot loads only when the MemorySSA reaching token is a proven DEF.
# Functions with multiple definitions, exception/generator control flow or
# malformed block layout are left untouched. Float literal values are never
# compared in Python; constants are not GVN candidates.

GVN_PURE_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and",
                            "bin.or", "bin.xor"]
GVN_UNS: list[str] = ["un.neg", "un.bitnot", "un.not"]
GVN_CMPS: list[str] = ["cmp.lt", "cmp.le", "cmp.gt", "cmp.ge",
                       "cmp.eq", "cmp.ne"]
GVN_COMMUTATIVE: list[str] = ["bin.add", "bin.mul", "bin.and", "bin.or", "bin.xor"]
GVN_EH_OPS: list[str] = ["eh.begin", "eh.end", "eh.landing.pad", "setjmp"]
GVN_EH_RT_PREFIX: list[str] = ["pa_eh_", "pa_handler_", "pa_exc_", "pa_raise", "pa_reraise"]
GVN_FIELD_MAX_DIST: int = 32
GVN_FIELD_MAX_LIVE: int = 64
GVN_FIELD_MAX_BLOCK: int = 192


def gvn_eh_symbol(name: str) -> int:
    i: int = 0
    while i < len(GVN_EH_RT_PREFIX):
        if name.startswith(GVN_EH_RT_PREFIX[i]):
            return 1
        i += 1
    return 0


def gvn_scalar_ty(t: str) -> bool:
    if t == "int" or t == "bool" or t == "float":
        return True
    return False


def gvn_has_eh_gen(f: IRFunc) -> int:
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
            if ir_op_in(GVN_EH_OPS, op) == 1:
                return 1
            if op.startswith("gen."):
                return 1
            if op == "call.rt" and gvn_eh_symbol(ins.operands.symbol) == 1:
                return 1
            ii += 1
        bi += 1
    return 0


def gvn_bad_layout(f: IRFunc) -> int:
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


def gvn_def_tables(f: IRFunc, nv: int) -> tuple[list[int], list[str]]:
    ndefs: list[int] = ir_zero_list(nv)
    dtype: list[str] = []
    i: int = 0
    while i < nv:
        dtype.append("")
        i += 1
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            d: int = ins.dst
            if d >= 0 and d < nv:
                ndefs[d] += 1
                dtype[d] = ins.typ
            ii += 1
        bi += 1
    return (ndefs, dtype)


def gvn_bailout(f: IRFunc, nv: int, ndefs: list[int]) -> int:
    if gvn_has_eh_gen(f) == 1:
        return 1
    if gvn_bad_layout(f) == 1:
        return 1
    i: int = 0
    while i < nv:
        if ndefs[i] > 1:
            return 1
        i += 1
    return 0


def gvn_resolve(canon: list[int], v: int, nv: int) -> int:
    cur: int = v
    steps: int = 0
    while cur >= 0 and cur < nv and steps < nv:
        nxt: int = canon[cur]
        if nxt < 0 or nxt == cur:
            return cur
        cur = nxt
        steps += 1
    return v


def gvn_expr_key(ins: IRInst, canon: list[int], dtype: list[str], nv: int) -> str:
    op: str = ins.op
    typ: str = ins.typ
    uses: list[int] = ins.uses
    a: int = 0
    b: int = 0
    da: str = ""
    db: str = ""
    ca: int = 0
    cb: int = 0
    tmp: int = 0
    if ir_op_in(GVN_PURE_BINS, op) == 1:
        if len(uses) != 2:
            return ""
        a = uses[0]
        b = uses[1]
        if a < 0 or a >= nv or b < 0 or b >= nv:
            return ""
        da = dtype[a]
        db = dtype[b]
        if not gvn_scalar_ty(da) or not gvn_scalar_ty(db):
            return ""
        if typ == "float":
            if da != "float" or db != "float":
                return ""
        elif typ == "int" or typ == "bool":
            if (da != "int" and da != "bool") or (db != "int" and db != "bool"):
                return ""
        else:
            return ""
        ca = gvn_resolve(canon, a, nv)
        cb = gvn_resolve(canon, b, nv)
        if typ != "float" and ir_op_in(GVN_COMMUTATIVE, op) == 1 and cb < ca:
            tmp = ca
            ca = cb
            cb = tmp
        return "E|" + op + "|" + typ + "|" + str(ca) + "|" + str(cb)
    if ir_op_in(GVN_UNS, op) == 1:
        if len(uses) != 1:
            return ""
        a = uses[0]
        if a < 0 or a >= nv:
            return ""
        da = dtype[a]
        if not gvn_scalar_ty(da):
            return ""
        if op == "un.not":
            if typ != "bool":
                return ""
        elif typ == "float":
            if da != "float":
                return ""
        elif typ == "int":
            if da != "int" and da != "bool":
                return ""
        else:
            return ""
        ca = gvn_resolve(canon, a, nv)
        return "U|" + op + "|" + typ + "|" + str(ca)
    if ir_op_in(GVN_CMPS, op) == 1:
        if typ != "bool" or len(uses) != 2:
            return ""
        a = uses[0]
        b = uses[1]
        if a < 0 or a >= nv or b < 0 or b >= nv:
            return ""
        da = dtype[a]
        db = dtype[b]
        if not gvn_scalar_ty(da) or not gvn_scalar_ty(db):
            return ""
        ca = gvn_resolve(canon, a, nv)
        cb = gvn_resolve(canon, b, nv)
        if (op == "cmp.eq" or op == "cmp.ne") and cb < ca:
            tmp = ca
            ca = cb
            cb = tmp
        return "C|" + op + "|" + typ + "|" + str(ca) + "|" + str(cb)
    return ""


def gvn_load_key(ins: IRInst, ssa: MemorySSA, access_index: int,
                 slot_tys: list[str]) -> str:
    if ins.dst < 0 or len(ins.uses) != 0:
        return ""
    slot: int = ssa.scalar_local_slot_load(access_index)
    if slot < 0 or slot >= len(slot_tys):
        return ""
    typ: str = ins.typ
    if typ != slot_tys[slot] or not gvn_scalar_ty(typ):
        return ""
    loc: MemoryLocation = mem_slot_location(slot)
    tok: int = ssa.reaching_token(access_index, loc)
    if tok < 0 or ssa.token_is_def(tok) == False:
        return ""
    return "L|" + str(slot) + "|" + typ + "|" + str(tok)


def gvn_field_key(ins: IRInst, ssa: MemorySSA, access_index: int) -> str:
    if ins.dst < 0 or ins.op != "field.get" or len(ins.uses) != 1:
        return ""
    if ins.rw_slot >= 0 or ins.guarded_index != 0 or not gvn_scalar_ty(ins.typ):
        return ""
    if access_index < 0 or access_index >= len(ssa.accesses):
        return ""
    acc: MemoryAccess = ssa.accesses[access_index]
    if (acc.inst is not ins or acc.effect != MEM_EFFECT_READ or
            len(acc.reads) != 1 or len(acc.writes) != 0):
        return ""
    loc: MemoryLocation = acc.reads[0]
    if loc.kind != "heap.field" or ssa.fresh_field_ok(loc) == False:
        return ""
    tok: int = ssa.reaching_token(access_index, loc)
    if ssa.token_is_def(tok) == False:
        return ""
    def_access: int = ssa.reaching_def_access(access_index, loc)
    if def_access < 0:
        return ""
    dacc: MemoryAccess = ssa.accesses[def_access]
    if dacc.inst.op != "field.set" or dacc.inst.rw_slot >= 0 or dacc.inst.guarded_index != 0:
        return ""
    return ("F|" + str(loc.root) + "|" + str(loc.ident) + "|" + ins.typ +
            "|" + str(tok) + "|" + str(def_access))


def gvn_field_reuse_ok(existing: int, bi: int, ii: int, idom: list[int],
                       ud: IRUseDef, live_in: list[list[int]],
                       block_lens: list[int]) -> bool:
    if existing < 0 or existing >= ud.nv:
        return False
    sb: int = ud.def_blk[existing]
    sp: int = ud.def_pos[existing]
    if sb < 0 or sp < 0:
        return False
    if bi < 0 or bi >= len(block_lens) or block_lens[bi] > GVN_FIELD_MAX_BLOCK:
        return False
    if sb >= len(block_lens) or block_lens[sb] > GVN_FIELD_MAX_BLOCK:
        return False
    if sb == bi:
        if ii - sp > GVN_FIELD_MAX_DIST:
            return False
    else:
        if bi < 0 or bi >= len(idom) or idom[bi] != sb:
            return False
        if ii > GVN_FIELD_MAX_DIST:
            return False
    if bi < 0 or bi >= len(live_in):
        return False
    if len(live_in[bi]) > GVN_FIELD_MAX_LIVE:
        return False
    return True


def gvn_function_effects(m: IRModule, fi: int,
                         effects: list[IRCallEffects]) -> list[int]:
    f: IRFunc = m.funcs[fi]
    nv: int = ir_func_vreg_count(f)
    nb: int = len(f.blocks)
    if nb == 0:
        return [0, 0, 0]
    tables: tuple[list[int], list[str]] = gvn_def_tables(f, nv)
    ndefs: list[int] = tables[0]
    dtype: list[str] = tables[1]
    if gvn_bailout(f, nv, ndefs) == 1:
        return [0, 0, 0]
    analyses: FunctionAnalyses = ir_function_analyses(m, fi)
    flow: FlowFacts = analyses.flow([])
    dom: list[list[int]] = flow.dominators()
    reach: list[int] = flow.reach
    idom: list[int] = ir_idoms(dom, reach)
    children: list[list[int]] = []
    b: int = 0
    while b < nb:
        children.append([])
        b += 1
    b = 1
    while b < nb:
        if reach[b] == 1 and idom[b] >= 0:
            children[idom[b]].append(b)
        b += 1
    ssa: MemorySSA = ir_memory_ssa_with_effects(m, fi, effects)
    access_at: list[list[int]] = []
    b = 0
    while b < nb:
        row: list[int] = ir_minus_list(len(f.blocks[b].insts))
        access_at.append(row)
        b += 1
    ai: int = 0
    while ai < len(ssa.accesses):
        acc: MemoryAccess = ssa.accesses[ai]
        if acc.block >= 0 and acc.block < nb and acc.position >= 0 and acc.position < len(access_at[acc.block]):
            access_at[acc.block][acc.position] = acc.index
        ai += 1
    maps: list[dict[str, int]] = []
    b = 0
    while b < nb:
        maps.append({})
        b += 1
    canon: list[int] = ir_minus_list(nv)
    block_lens: list[int] = []
    b = 0
    while b < nb:
        block_lens.append(len(f.blocks[b].insts))
        b += 1
    field_ud: IRUseDef = IRUseDef(nv)
    field_live: list[list[int]] = []
    field_ready: int = 0
    reused_exprs: int = 0
    reused_loads: int = 0
    changed: int = 0
    stack: list[int] = []
    if reach[0] == 1:
        stack.append(0)
    while len(stack) > 0:
        bi: int = stack.pop()
        cur: dict[str, int] = {}
        if idom[bi] >= 0:
            cur = maps[idom[bi]].copy()
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            d: int = ins.dst
            if d >= 0 and d < nv and ndefs[d] == 1:
                key: str = ""
                is_load: int = 0
                is_field: int = 0
                if ins.op == "load.slot":
                    aidx: int = access_at[bi][ii]
                    if aidx >= 0:
                        key = gvn_load_key(ins, ssa, aidx, f.slot_tys)
                        if key != "":
                            is_load = 1
                elif ins.op == "field.get":
                    aidx = access_at[bi][ii]
                    if aidx >= 0:
                        key = gvn_field_key(ins, ssa, aidx)
                        if key != "":
                            is_load = 1
                            is_field = 1
                elif ins.guarded_index == 0 and ins.rw_slot < 0:
                    if ir_memory_inst_effect(ins, len(m.funcs)) == 0:
                        key = gvn_expr_key(ins, canon, dtype, nv)
                if key != "":
                    if key in cur:
                        existing: int = cur[key]
                        if existing >= 0 and existing < nv and existing != d:
                            ok: int = 1
                            if is_field == 1:
                                if field_ready == 0:
                                    field_ud = analyses.use_def()
                                    field_live = analyses.liveness().live_in
                                    field_ready = 1
                                if gvn_field_reuse_ok(existing, bi, ii, idom, field_ud, field_live, block_lens) == False:
                                    ok = 0
                            if ok == 1:
                                ir_inst_set(ins, d, 0, "mov", "%" + str(existing))
                                canon[d] = existing
                                if is_load == 1:
                                    reused_loads += 1
                                else:
                                    reused_exprs += 1
                                changed = 1
                                if is_field == 1:
                                    cur[key] = d
                            else:
                                cur[key] = d
                    else:
                        cur[key] = d
            ii += 1
        maps[bi] = cur
        ch: list[int] = children[bi]
        ci: int = 0
        while ci < len(ch):
            stack.append(ch[ci])
            ci += 1
    if changed == 1:
        analyses.invalidate_values()
    return [reused_exprs, reused_loads, changed]


def gvn_function(m: IRModule, fi: int) -> list[int]:
    effects: list[IRCallEffects] = ir_analysis_manager(m).call_effects(m)
    return gvn_function_effects(m, fi, effects)


def opt_pass_gvn(m: IRModule) -> list[int]:
    """Run global value numbering over pure expressions and safe loads in ``m``.

    Uses module call-effect summaries; mutates ``m`` in place and updates
    ``m.stats.gvn``. Returns ``[reused_exprs, reused_loads, changed_funcs]``.
    """
    reused_exprs: int = 0
    reused_loads: int = 0
    changed_funcs: int = 0
    effects: list[IRCallEffects] = ir_analysis_manager(m).call_effects(m)
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = gvn_function_effects(m, fi, effects)
        reused_exprs += r[0]
        reused_loads += r[1]
        if r[2] == 1:
            changed_funcs += 1
        fi += 1
    m.stats.gvn[0] += reused_exprs
    m.stats.gvn[1] += reused_loads
    m.stats.gvn[2] += changed_funcs
    if changed_funcs > 0:
        ai: int = 0
        while ai < len(m.active_analyses):
            active: AnalysisManager = m.active_analyses[ai]
            active.invalidate(True)
            ai += 1
    return [reused_exprs, reused_loads, changed_funcs]


def opt_gvn_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_gvn(m)
    return ir_emit_text(m)


def opt_gvn_report(total: list[int]) -> str:
    return ("opt=gvn reused_exprs=" + str(total[0]) +
            " reused_loads=" + str(total[1]) +
            " changed_funcs=" + str(total[2]))
