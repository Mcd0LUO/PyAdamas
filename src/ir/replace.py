
def ir_scalar_tuple_candidate(f: IRFunc) -> bool:
    if f.closure_flag > 0 or f.handler_flag == 1:
        return False
    found: bool = False
    for block in f.blocks:
        for inst in block.insts:
            if inst.op == "setjmp" or inst.op.startswith("eh.") or inst.op.startswith("gen."):
                return False
            if inst.op == "tuple.new" and inst.typ.startswith("tuple[") and inst.uses:
                found = True
    return found


def ir_projection_index(m: IRModule, call: IRInst, item: IRInst) -> int:
    # A read-only argument summary alone does not prove a call removable.
    # Require a complete, non-observable leaf body with one in-range read.
    fi: int = call.operands.function
    if m.observable_frames or fi < 0 or fi >= len(m.funcs) or len(call.uses) != 1 or call.typ != "int":
        return -1
    f: IRFunc = m.funcs[fi]
    if f.handler_flag == 1 or f.closure_flag > 0 or f.ret != "int" or len(f.params) != 1 or len(f.blocks) != 1:
        return -1
    if f.params[0].ty != item.typ or len(f.blocks[0].insts) != 4:
        return -1
    rows: list[IRInst] = f.blocks[0].insts
    obj: IRInst = rows[0]
    key: IRInst = rows[1]
    get: IRInst = rows[2]
    ret: IRInst = rows[3]
    if obj.op != "load.slot" or obj.operands.slot != f.params[0].slot or obj.typ != item.typ:
        return -1
    if key.op != "const.int" or key.dst == obj.dst or key.typ != "int":
        return -1
    if get.op not in ("index.get", "index.get.unchecked") or get.typ != "int" or len(get.uses) != 2:
        return -1
    if get.uses[0] != obj.dst or get.uses[1] != key.dst or ret.op != "return" or len(ret.uses) != 1 or ret.uses[0] != get.dst:
        return -1
    index: int = int(key.operands.immediate)
    return index if index >= 0 and index < len(item.uses) else -1


def ir_replace_tuple_reads(m: IRModule, f: IRFunc, facts: IROwnership) -> int:
    # Validate every observer before committing any deletion. Constant, in-range
    # projections of unboxed integers require neither allocation nor ownership.
    candidates: dict[int, IRInst] = {}
    constants: dict[int, int] = {}
    for block in f.blocks:
        for ins in block.insts:
            v: int = ins.dst
            if v < 0 or facts.defs[v] != 1:
                continue
            if ins.op == "const.int":
                constants[v] = int(ins.operands.immediate)
            if ins.op != "tuple.new" or facts.kind[v] != REF_OWNED or not facts.local_read_only(v):
                continue
            exact: bool = len(ins.uses) > 0
            spelling: str = "tuple["
            for i, part in enumerate(ins.uses):
                if facts.defs[part] != 1 or facts.types[part] != "int":
                    exact = False
                if i > 0:
                    spelling += ", "
                spelling += "int"
            if exact and ins.typ == spelling + "]":
                candidates[v] = ins
    if not candidates:
        return 0
    observed: set[int] = set()
    for block in f.blocks:
        for ins in block.insts:
            for pos, value in enumerate(ins.uses):
                if value not in candidates:
                    continue
                if ins.op == "call.rt" and ins.operands.symbol == "pa_rc_temp" and len(ins.uses) == 1 and ins.dst < 0:
                    continue
                if ins.op == "call.direct" and ir_projection_index(m, ins, candidates[value]) >= 0:
                    observed.add(value)
                    continue
                if pos == 0 and ins.op in ("index.get", "index.get.unchecked") and ins.typ == "int" and len(ins.uses) == 2:
                    index: int = constants.get(ins.uses[1], -1)
                    if index >= 0 and index < len(candidates[value].uses):
                        observed.add(value)
                        continue
                del candidates[value]
    removed: int = 0
    for block in f.blocks:
        keep: list[IRInst] = []
        for ins in block.insts:
            if ins.dst in candidates and ins.dst in observed:
                removed += 1
                continue
            if ins.uses and ins.uses[0] in candidates and ins.uses[0] in observed:
                if ins.op == "call.rt":
                    continue
                item: IRInst = candidates[ins.uses[0]]
                projection: int = ir_projection_index(m, ins, item) if ins.op == "call.direct" else constants[ins.uses[1]]
                move: IRInst = ir_make("mov", ins.dst, "int", [item.uses[projection]], -1, ins.line)
                move.origin = ins.origin
                keep.append(move)
            else:
                keep.append(ins)
        block.insts = keep
    return removed


def ir_replace_local_tuples(m: IRModule) -> list[int]:
    if not m.scalar_enabled:
        m.stats.replaced_tuples = 0
        return [0, 0, 0, 0]
    manager: AnalysisManager = ir_analysis_manager(m)
    count: int = 0
    changed: int = 0
    for fi, f in enumerate(m.funcs):
        if ir_scalar_tuple_candidate(f):
            facts: IROwnership = manager.ownership(m, fi)
            n: int = ir_replace_tuple_reads(m, f, facts)
            if n > 0:
                count += n
                changed += 1
    m.stats.replaced_tuples = count
    return [count, 0, 0, changed]
