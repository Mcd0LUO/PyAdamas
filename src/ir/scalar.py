# Scalar promotion is a temporary SSA form. Phi inputs are indexed by the
# predecessor vector, not layout order. No phi opcode leaves this module.
class ScalarPhi:
    def __init__(self, slot: int, dst: int) -> None:
        self.slot: int = slot
        self.dst: int = dst
        self.inputs: list[int] = []


class ScalarPlan:
    def __init__(self, f: IRFunc, flow: FlowFacts, nv: int) -> None:
        self.flow: FlowFacts = flow
        self.base: int = nv
        self.next_reg: int = nv
        self.promoted: list[int] = ir_zero_list(len(f.slot_tys))
        self.alias: list[int] = ir_minus_list(nv)
        self.phis: list[list[ScalarPhi]] = []
        self.blocks: list[IRBlock] = []
        self.types: list[str] = []
        for i in range(nv):
            self.types.append("")
        self.count: int = 0
        self.splits: int = 0
        for block in f.blocks:
            self.phis.append([])


class ScalarAccess:
    def __init__(self) -> None:
        self.blocks: list[int] = []
        self.rows: list[IRInst] = []
        self.loads: int = 0
        self.safe: bool = True


def scalar_eligible(f: IRFunc) -> bool:
    # Reject non-local transfers and implicit dictionary result edges.
    if not f.blocks or f.closure_flag > 0 or f.handler_flag == 1:
        return False
    if len(f.blocks) > 512 or len(f.slot_tys) > 512:
        return False
    if "int" not in f.slot_tys and "bool" not in f.slot_tys:
        return False
    if not f.blocks[-1].insts or f.blocks[-1].insts[-1].op not in ("branch", "jump", "return"):
        return False
    for block in f.blocks:
        for offset, inst in enumerate(block.insts):
            op: str = inst.op
            if op == "setjmp" or op.startswith("eh.") or op.startswith("gen."):
                return False
            if inst.guarded_index or (op == "call.rt" and runtime_entry(inst.operands.symbol).protocol == "writeback"):
                return False
            if verify_terminator(inst) and (op == "call.rt" or offset + 1 != len(block.insts)):
                return False
    return True


def scalar_accesses(f: IRFunc, plan: ScalarPlan, effects: SlotEffects) -> list[ScalarAccess]:
    slots: list[ScalarAccess] = []
    for s, ty in enumerate(f.slot_tys):
        access: ScalarAccess = ScalarAccess()
        if ty not in ("int", "bool") or effects.addressed[s] or effects.unsafe(s):
            access.safe = False
        if s < len(f.frame.owned) and f.frame.owned[s]:
            access.safe = False
        if s < len(f.frame.unknown) and f.frame.unknown[s]:
            access.safe = False
        if s < len(f.inlined.owned) and f.inlined.owned[s]:
            access.safe = False
        if s < len(f.inlined.unknown) and f.inlined.unknown[s]:
            access.safe = False
        slots.append(access)
    for param in f.params:
        slots[param.slot].safe = False
    seen: set[int] = set()
    for bi, block in enumerate(f.blocks):
        for ins in block.insts:
            if ins.dst >= 0:
                # Arbitrary redefinitions break register substitution across blocks.
                if ins.dst in seen:
                    return []
                seen.add(ins.dst)
                plan.types[ins.dst] = ins.typ
            if ins.op == "load.slot" or ins.op == "store.slot":
                slot: int = ins.operands.slot
                item: ScalarAccess = slots[slot]
                if not item.safe:
                    continue
                if ins.op == "load.slot":
                    if ins.dst < 0 or ins.typ != f.slot_tys[slot]:
                        item.safe = False
                    item.loads += 1
                elif len(ins.uses) != 1:
                    item.safe = False
                item.blocks.append(bi)
                item.rows.append(ins)
    return slots


def scalar_protect_regions(f: IRFunc, plan: ScalarPlan, slots: list[ScalarAccess]) -> None:
    # Backend vector and indexed-memory patterns rely on the original slot
    # stream inside mixed loops. Preserve just the participating slots.
    mixed: bool = False
    for block in f.blocks:
        for ins in block.insts:
            if ins.dst >= 0 and ins.typ not in ("int", "bool"):
                mixed = True
            if ins.op not in ("jump", "branch", "return", "const.int", "load.slot",
                              "store.slot", "mov", "un.neg", "un.bitnot", "un.not",
                              "bin.mod", "bin.floordiv") and ins.op not in IR_BIN_INT_OPS:
                if not ins.op.startswith("cmp."):
                    mixed = True
    if not mixed:
        return
    blocked: list[int] = ir_zero_list(len(f.blocks))
    (bodies, found) = plan.flow.loops()
    if not found:
        return
    for body in bodies:
        for b, flag in enumerate(body):
            if flag:
                blocked[b] = 1
    for access in slots:
        for b in access.blocks:
            if blocked[b]:
                access.safe = False
                break


def scalar_reaching(block: int, versions: list[int], idom: list[int]) -> int:
    # A block without a local definition inherits the closest dominating one.
    cursor: int = block
    while cursor >= 0:
        if versions[cursor] >= 0:
            return versions[cursor]
        cursor = idom[cursor]
    return -1


def scalar_promote_slot(plan: ScalarPlan, access: ScalarAccess, slot: int, ty: str,
                        idom: list[int], frontiers: list[list[int]]) -> None:
    if not access.safe or not access.loads:
        return
    flow: FlowFacts = plan.flow
    nb: int = len(idom)
    final: list[int] = ir_minus_list(nb)
    live: list[int] = ir_zero_list(nb)
    definitions: list[int] = []
    work: list[int] = []
    for i, inst in enumerate(access.rows):
        b: int = access.blocks[i]
        if inst.op == "store.slot":
            value: int = inst.uses[0]
            if value < 0 or plan.types[value] != ty:
                return
            if final[b] < 0:
                definitions.append(b)
            final[b] = value
        elif final[b] < 0 and not live[b]:
            live[b] = 1
            work.append(b)
    # Upward exposed reads propagate only through blocks without a kill.
    while work:
        current: int = work.pop()
        for parent in flow.pred[current]:
            if final[parent] < 0 and not live[parent]:
                live[parent] = 1
                work.append(parent)
    if live[0] or not definitions:
        return
    sites: list[int] = ir_phi_sites(frontiers, definitions, live)
    entry: list[int] = ir_minus_list(nb)
    for target in sites:
        entry[target] = plan.next_reg
        plan.next_reg += 1
        plan.types.append(ty)
        if final[target] < 0:
            final[target] = entry[target]
    for target in sites:
        phi: ScalarPhi = ScalarPhi(slot, entry[target])
        for pred in flow.pred[target]:
            incoming: int = scalar_reaching(pred, final, idom)
            if incoming < 0:
                raise ValueError("ssa: missing incoming definition")
            phi.inputs.append(incoming)
        plan.phis[target].append(phi)
    for i, inst in enumerate(access.rows):
        b = access.blocks[i]
        if inst.op == "store.slot":
            entry[b] = inst.uses[0]
        else:
            if entry[b] < 0:
                entry[b] = scalar_reaching(idom[b], final, idom)
            if entry[b] < 0:
                raise ValueError("ssa: unbound promoted load")
            plan.alias[inst.dst] = entry[b]
    plan.promoted[slot] = 1
    plan.count += 1


def scalar_resolve(plan: ScalarPlan, value: int) -> int:
    reg: int = value
    remaining: int = plan.base
    while reg < plan.base and plan.alias[reg] >= 0:
        if remaining == 0:
            raise ValueError("ssa: cyclic value substitution")
        reg = plan.alias[reg]
        remaining -= 1
    if reg != value:
        plan.alias[value] = reg
    return reg


def scalar_rename(f: IRFunc, plan: ScalarPlan) -> None:
    # Resolve all slots together: the source of a store can itself be a load.
    for bi, block in enumerate(f.blocks):
        for phi in plan.phis[bi]:
            for i, incoming in enumerate(phi.inputs):
                phi.inputs[i] = scalar_resolve(plan, incoming)
        rows: list[IRInst] = []
        for inst in block.insts:
            if inst.op in ("load.slot", "store.slot") and plan.promoted[inst.operands.slot]:
                continue
            out: IRInst = inst
            for j, value in enumerate(inst.uses):
                resolved: int = scalar_resolve(plan, value)
                if resolved != value:
                    if out is inst:
                        out = ir_inst_clone(inst)
                        out.rw_slot = inst.rw_slot
                        out.guarded_index = inst.guarded_index
                    out.uses[j] = resolved
            if out is not inst:
                ir_inst_rebuild(out)
            rows.append(out)
        plan.blocks.append(IRBlock(bi, block.name, rows))


def ir_scalar_plan(f: IRFunc, analyses: FunctionAnalyses) -> ScalarPlan:
    flow: FlowFacts = analyses.normal()
    plan: ScalarPlan = ScalarPlan(f, flow, ir_func_vreg_count(f))
    if not scalar_eligible(f) or flow.pred[0] or 0 in flow.reach:
        return plan
    slots: list[ScalarAccess] = scalar_accesses(f, plan, analyses.slots())
    if not slots:
        return plan
    scalar_protect_regions(f, plan, slots)
    candidate: bool = False
    for item in slots:
        if item.safe and item.loads:
            candidate = True
    if not candidate:
        return plan
    idom: list[int] = ir_idoms(flow.dominators(), flow.reach)
    frontiers: list[list[int]] = ir_frontiers(flow.pred, flow.reach, idom)
    for slot, access in enumerate(slots):
        scalar_promote_slot(plan, access, slot, f.slot_tys[slot], idom, frontiers)
    if plan.count:
        scalar_rename(f, plan)
        for reg in range(plan.base):
            if plan.alias[reg] >= 0:
                scalar_resolve(plan, reg)
        ir_simplify_phis(plan)
    return plan


def scalar_check_use(value: int, block: int, pos: int, defs: list[int], positions: list[int],
                     dom: list[list[int]]) -> None:
    if value < 0 or value >= len(defs) or not ir_dominates(dom, defs[value], block):
        raise ValueError("ssa: non-dominating value %" + str(value))
    if defs[value] == block and positions[value] >= pos:
        raise ValueError("ssa: use before definition %" + str(value))


def ir_verify_scalar(f: IRFunc, plan: ScalarPlan) -> None:
    # Phi inputs are reads at the end of the predecessor, not in the join.
    if len(plan.blocks) != len(f.blocks) or len(plan.types) != plan.next_reg:
        raise ValueError("ssa: inconsistent plan size")
    defs: list[int] = ir_minus_list(plan.next_reg)
    positions: list[int] = ir_minus_list(plan.next_reg)
    dom: list[list[int]] = plan.flow.dominators()
    for bi, block in enumerate(plan.blocks):
        seen: set[int] = set()
        for phi in plan.phis[bi]:
            if phi.dst < plan.base or phi.dst >= plan.next_reg or defs[phi.dst] >= 0:
                raise ValueError("ssa: invalid phi definition")
            if phi.slot in seen or not plan.promoted[phi.slot] or plan.types[phi.dst] != f.slot_tys[phi.slot]:
                raise ValueError("ssa: invalid phi slot")
            seen.add(phi.slot)
            defs[phi.dst] = bi
        for pos, inst in enumerate(block.insts):
            if inst.op in ("load.slot", "store.slot") and plan.promoted[inst.operands.slot]:
                raise ValueError("ssa: residual promoted access")
            if inst.dst >= 0:
                if inst.dst >= plan.base or defs[inst.dst] >= 0:
                    raise ValueError("ssa: duplicate definition")
                defs[inst.dst] = bi
                positions[inst.dst] = pos
    for bi, block in enumerate(plan.blocks):
        parents: list[int] = plan.flow.pred[bi]
        for phi in plan.phis[bi]:
            if len(phi.inputs) != len(parents) or not parents:
                raise ValueError("ssa: missing phi input")
            for i, value in enumerate(phi.inputs):
                pred: int = parents[i]
                scalar_check_use(value, pred, len(plan.blocks[pred].insts), defs, positions, dom)
                if plan.types[phi.dst] != plan.types[value]:
                    raise ValueError("ssa: phi type mismatch")
        for pos, inst in enumerate(block.insts):
            for value in inst.uses:
                scalar_check_use(value, bi, pos, defs, positions, dom)
    scalar_verify_sources(f, plan)


def scalar_expected(plan: ScalarPlan, value: int) -> int:
    if value < 0 or value >= plan.base:
        raise ValueError("ssa: invalid original operand")
    replacement: int = plan.alias[value]
    return value if replacement < 0 else replacement


def scalar_verify_sources(f: IRFunc, plan: ScalarPlan) -> None:
    # Independently walk the original program. A read must agree with the
    # last store on EVERY path, not just some dominating register of its type.
    ends: list[dict[int, int]] = []
    requests: list[list[int]] = []
    for bi, block in enumerate(f.blocks):
        current: dict[int, int] = {}
        for phi in plan.phis[bi]:
            current[phi.slot] = phi.dst
            for edge, pred in enumerate(plan.flow.pred[bi]):
                requests.append([pred, phi.slot, phi.inputs[edge]])
        pos: int = 0
        for inst in block.insts:
            if inst.op in ("load.slot", "store.slot") and plan.promoted[inst.operands.slot]:
                slot: int = inst.operands.slot
                if inst.op == "store.slot":
                    current[slot] = scalar_expected(plan, inst.uses[0])
                else:
                    value: int = plan.alias[inst.dst]
                    if value < 0 or current.get(slot, value) != value:
                        raise ValueError("ssa: inconsistent local load")
                    if slot not in current:
                        if not plan.flow.pred[bi]:
                            raise ValueError("ssa: uninitialized entry read")
                        for pred in plan.flow.pred[bi]:
                            requests.append([pred, slot, value])
                        current[slot] = value
                continue
            out: IRInst = plan.blocks[bi].insts[pos]
            if out.op != inst.op or out.dst != inst.dst or len(out.uses) != len(inst.uses):
                raise ValueError("ssa: changed instruction shape")
            for i, reg in enumerate(inst.uses):
                if scalar_expected(plan, reg) != out.uses[i]:
                    raise ValueError("ssa: wrong renamed operand")
            pos += 1
        if pos != len(plan.blocks[bi].insts):
            raise ValueError("ssa: extra instruction")
        ends.append(current)
    # Memoize demands in transparent blocks; cycles terminate on revisits.
    while requests:
        req: list[int] = requests.pop()
        b: int = req[0]
        s: int = req[1]
        if s in ends[b]:
            if ends[b][s] != req[2]:
                raise ValueError("ssa: wrong incoming slot value")
        else:
            if not plan.flow.pred[b]:
                raise ValueError("ssa: undefined incoming slot")
            ends[b][s] = req[2]
            for parent in plan.flow.pred[b]:
                requests.append([parent, s, req[2]])


def scalar_edge_moves(plan: ScalarPlan, target: int, index: int) -> list[IRInst]:
    ds: list[int] = []
    ss: list[int] = []
    for phi in plan.phis[target]:
        ds.append(phi.dst)
        ss.append(phi.inputs[index])
    steps: list[list[int]] = ir_parallel_copies(ds, ss, plan.next_reg)
    ir_verify_copies(ds, ss, plan.next_reg, steps)
    moves: list[IRInst] = []
    for step in steps:
        dst: int = step[0]
        src: int = step[1]
        if dst == plan.next_reg:
            plan.types.append(plan.types[src])
            plan.next_reg += 1
        if plan.types[dst] != plan.types[src]:
            raise ValueError("ssa: copy type mismatch")
        moves.append(ir_make("mov", dst, plan.types[dst], [src], -1, 0))
    return moves


def scalar_split_edge(plan: ScalarPlan, pred: int, target: int, moves: list[IRInst]) -> None:
    # Appending a block preserves all old layout numbers and fallthroughs.
    rows: list[IRInst] = plan.blocks[pred].insts
    last: IRInst = rows[len(rows) - 1]
    if last.op != "branch":
        raise ValueError("ssa: expected conditional edge")
    split: int = len(plan.blocks)
    edge: IRInst = ir_inst_clone(last)
    if edge.operands.target == target:
        edge.operands.target = split
    elif edge.operands.target2 == target:
        edge.operands.target2 = split
    else:
        raise ValueError("ssa: missing critical edge")
    ir_inst_rebuild(edge)
    rows[len(rows) - 1] = edge
    moves.append(ir_make("jump", -1, "", [], target, 0))
    plan.blocks.append(IRBlock(split, "ssa.edge", moves))
    plan.splits += 1


def ir_lower_scalar(f: IRFunc, plan: ScalarPlan) -> None:
    # Build out of place until every predecessor copy set has been checked.
    ir_verify_scalar(f, plan)
    for target, phis in enumerate(plan.phis):
        if not phis:
            continue
        done: set[int] = set()
        for index, pred in enumerate(plan.flow.pred[target]):
            if pred in done:
                continue
            done.add(pred)
            moves: list[IRInst] = scalar_edge_moves(plan, target, index)
            if not moves:
                continue
            succ: list[int] = plan.flow.succ[pred]
            if len(succ) == 2 and succ[0] != succ[1]:
                scalar_split_edge(plan, pred, target, moves)
            else:
                rows: list[IRInst] = plan.blocks[pred].insts
                if rows and rows[-1].op in ("jump", "branch"):
                    terminator: IRInst = rows.pop()
                    rows.extend(moves)
                    rows.append(terminator)
                else:
                    rows.extend(moves)
    ir_replace_blocks(f, plan.blocks)
    f.vreg_size = plan.next_reg


def ir_promote_scalars(m: IRModule) -> list[int]:
    promoted: int = 0
    joins: int = 0
    splits: int = 0
    changed: int = 0
    if m.scalar_enabled:
        for fi, f in enumerate(m.funcs):
            if not scalar_eligible(f):
                continue
            analyses: FunctionAnalyses = ir_function_analyses(m, fi)
            plan: ScalarPlan = ir_scalar_plan(f, analyses)
            if not plan.count:
                continue
            for group in plan.phis:
                joins += len(group)
            ir_lower_scalar(f, plan)
            analyses.invalidate()
            promoted += plan.count
            splits += plan.splits
            changed += 1
    m.stats.scalar = [promoted, joins, splits, changed]
    return m.stats.scalar
