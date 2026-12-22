# Facts belong to one function and one mutation scope, never a global table.
class SlotEffects:
    def __init__(self, count: int) -> None:
        self.addressed: list[int] = ir_zero_list(count)
        self.escaped: list[int] = ir_zero_list(count)
        self.written: list[int] = ir_zero_list(count)
        self.origins: dict[int, list[int]] = {}

    def unsafe(self, slot: int) -> bool:
        return self.escaped[slot] != 0 or self.written[slot] != 0

    def may_alias(self, left: int, right: int) -> bool:
        if left not in self.origins or right not in self.origins:
            return True
        for slot in self.origins[left]:
            if slot in self.origins[right]:
                return True
        return False


def ir_slot_effects(f: IRFunc) -> SlotEffects:
    # Follow address copies, including loop-carried and multiply defined vregs.
    # A non-copy use other than a direct read or write may publish the address.
    effects: SlotEffects = SlotEffects(len(f.slot_tys))
    copies: dict[int, list[int]] = {}
    pending: list[int] = []
    opaque: set[int] = set()
    for block in f.blocks:
        for inst in block.insts:
            if inst.rw_slot >= 0:
                effects.written[inst.rw_slot] = 1
            if inst.op == "slot.addr":
                slot: int = inst.operands.slot
                effects.addressed[slot] = 1
                if inst.dst not in effects.origins:
                    effects.origins[inst.dst] = []
                effects.origins[inst.dst].append(slot)
                pending.append(inst.dst)
            elif inst.op == "mov" and len(inst.uses) == 1 and inst.dst >= 0:
                src: int = inst.uses[0]
                if src not in copies:
                    copies[src] = []
                copies[src].append(inst.dst)
            elif inst.dst >= 0:
                opaque.add(inst.dst)
    if not pending:
        return effects
    while pending:
        value: int = pending.pop()
        if value not in copies:
            continue
        for dest in copies[value]:
            if dest not in effects.origins:
                effects.origins[dest] = []
            for origin in effects.origins[value]:
                if origin not in effects.origins[dest]:
                    effects.origins[dest].append(origin)
                    pending.append(dest)
    for block in f.blocks:
        for inst in block.insts:
            if inst.op == "mov" and len(inst.uses) == 1 and inst.dst >= 0:
                continue
            for position, v in enumerate(inst.uses):
                if v not in effects.origins:
                    continue
                for root in effects.origins[v]:
                    if position == 0 and inst.op.startswith("ptr.load"):
                        continue
                    if position == 0 and inst.op.startswith("ptr.store"):
                        effects.written[root] = 1
                    else:
                        effects.escaped[root] = 1
    # Unknown alternative definitions must never establish no-alias.
    unknown: list[int] = []
    for reg in copies:
        if reg not in effects.origins:
            unknown.append(reg)
    for reg in opaque:
        unknown.append(reg)
    while unknown:
        reg = unknown.pop()
        if reg in effects.origins:
            del effects.origins[reg]
        if reg in copies:
            for dst in copies[reg]:
                if dst in effects.origins:
                    unknown.append(dst)
    return effects


class AnalysisMeter:
    def __init__(self) -> None:
        self.hits: int = 0
        self.builds: int = 0
        self.force: bool = False

    def reuse(self, exists: bool) -> bool:
        if exists and not self.force:
            self.hits += 1
            return True
        self.builds += 1
        return False


class FlowFacts:
    policy: list[str]
    meter: AnalysisMeter
    succ: list[list[int]]
    pred: list[list[int]]
    reach: list[int]
    dom: list[list[int]]
    bodies: list[list[int]]
    live: list[IRLiveness]
    has_dom: bool
    has_loops: bool
    found: int

    # Snapshots are read-only. The no-return policy is part of the cache key.
    def __init__(self, func: IRFunc, noreturn: list[str], meter: AnalysisMeter) -> None:
        self.policy: list[str] = noreturn[:]
        self.meter: AnalysisMeter = meter
        (succ, pred, reach) = ir_normal_cfg(func, noreturn)
        self.succ: list[list[int]] = succ
        self.pred: list[list[int]] = pred
        self.reach: list[int] = reach
        self.dom: list[list[int]] = []
        self.bodies: list[list[int]] = []
        self.live: list[IRLiveness] = []
        self.has_dom: bool = False
        self.has_loops: bool = False
        self.found: int = 0

    def dominators(self) -> list[list[int]]:
        if not self.meter.reuse(self.has_dom):
            self.dom = ir_dominators(self.pred, self.reach)
            self.has_dom = True
        return self.dom

    def loops(self) -> tuple[list[list[int]], int]:
        if not self.meter.reuse(self.has_loops):
            (rows, count) = ir_natural_loops(self.succ, self.pred, self.reach, self.dominators())
            self.bodies = rows
            self.found = count
            self.has_loops = True
        return (self.bodies, self.found)


class FunctionAnalyses:
    func: IRFunc
    meter: AnalysisMeter
    memory: list[SlotEffects]
    definitions: list[IRUseDef]
    flows: list[FlowFacts]

    def __init__(self, func: IRFunc) -> None:
        self.func: IRFunc = func
        self.meter: AnalysisMeter = AnalysisMeter()
        self.memory: list[SlotEffects] = []
        self.definitions: list[IRUseDef] = []
        self.flows: list[FlowFacts] = []

    def slots(self) -> SlotEffects:
        if not self.meter.reuse(len(self.memory) > 0):
            self.memory = [ir_slot_effects(self.func)]
        return self.memory[0]

    def use_def(self) -> IRUseDef:
        if not self.meter.reuse(len(self.definitions) > 0):
            self.definitions = [ir_func_use_def(self.func)]
        return self.definitions[0]

    def flow(self, noreturn: list[str]) -> FlowFacts:
        for item in self.flows:
            if item.policy == noreturn and self.meter.reuse(True):
                return item
        self.meter.builds += 1
        result: FlowFacts = FlowFacts(self.func, noreturn, self.meter)
        if not self.meter.force:
            self.flows.append(result)
        return result

    def normal(self) -> FlowFacts:
        none: list[str] = []
        return self.flow(none)

    def liveness(self) -> IRLiveness:
        graph: FlowFacts = self.normal()
        if not self.meter.reuse(len(graph.live) > 0):
            graph.live = [ir_liveness(self.func, graph.succ)]
        return graph.live[0]

    def invalidate_values(self) -> None:
        self.memory.clear()
        self.definitions.clear()
        for graph in self.flows:
            graph.live.clear()

    def invalidate(self) -> None:
        self.invalidate_values()
        self.flows.clear()


class AnalysisManager:
    meter: AnalysisMeter
    functions: dict[int, FunctionAnalyses]
    module_ref: list[IRFunc]
    module_bound: int
    calls: list[IRCallGraph]
    call_summaries: list[list[IRCallEffects]]
    references: list[IROwnership]
    shapes: list[int]

    # Owned by one pipeline. Never retain a module through a back-reference.
    def __init__(self) -> None:
        self.meter: AnalysisMeter = AnalysisMeter()
        self.functions: dict[int, FunctionAnalyses] = {}
        self.module_ref: list[IRFunc] = []
        self.module_bound: int = 0
        self.calls: list[IRCallGraph] = []
        self.call_summaries: list[list[IRCallEffects]] = []
        self.references: list[IROwnership] = []
        self.shapes: list[int] = []

    def function(self, f: IRFunc) -> FunctionAnalyses:
        idx: int = f.index
        if idx not in self.functions or self.functions[idx].func is not f:
            entry: FunctionAnalyses = FunctionAnalyses(f)
            entry.meter = self.meter
            self.functions[idx] = entry
        return self.functions[idx]

    def bind_module(self, m: IRModule) -> None:
        if self.module_bound == 1 and self.module_ref is m.funcs:
            return
        if self.module_bound == 1:
            self.functions.clear()
            self.references.clear()
            self.calls.clear()
            self.call_summaries.clear()
            self.shapes.clear()
        else:
            stale: int = 0
            for idx in self.functions:
                if idx >= len(m.funcs) or self.functions[idx].func is not m.funcs[idx]:
                    stale = 1
            if stale == 1:
                self.functions.clear()
        self.module_ref = m.funcs
        self.module_bound = 1

    def ownership(self, m: IRModule, fi: int) -> IROwnership:
        self.bind_module(m)
        if not self.meter.reuse(len(self.references) > 0):
            self.references = ir_reference_graph(m)
        return self.references[fi]

    def resolved_calls(self, m: IRModule, edges: list[list[int]]) -> IRCallGraph:
        # Inline resolution depends on the current substitution map, unlike direct edges.
        self.meter.builds += 1
        return ir_call_graph(m, edges)

    def direct_calls(self, m: IRModule) -> IRCallGraph:
        self.bind_module(m)
        if not self.meter.reuse(len(self.calls) > 0):
            self.calls = [ir_direct_calls(m)]
        return self.calls[0]

    def call_effects(self, m: IRModule) -> list[IRCallEffects]:
        self.bind_module(m)
        if not self.meter.reuse(len(self.call_summaries) > 0):
            arg_effects: list[list[int]] = []
            slot_effects: list[list[int]] = []
            value_types: list[list[str]] = []
            fi: int = 0
            while fi < len(m.funcs):
                own: IROwnership = self.ownership(m, fi)
                arg_effects.append(own.params[:])
                slot_effects.append(own.slots[:])
                value_types.append(own.types[:])
                fi += 1
            graph: IRCallGraph = self.direct_calls(m)
            self.call_summaries = [ir_call_effects_build(m, arg_effects, slot_effects, value_types, graph)]
        return self.call_summaries[0]

    def invalidate(self, keep_cfg: bool) -> None:
        self.references.clear()
        self.calls.clear()
        self.call_summaries.clear()
        self.shapes.clear()
        if keep_cfg:
            for idx in self.functions:
                self.functions[idx].invalidate_values()
        else:
            self.functions.clear()


def ir_analysis_manager(m: IRModule) -> AnalysisManager:
    if m.active_analyses:
        return m.active_analyses[0]
    # Standalone pass entry points never borrow another run’s results.
    return AnalysisManager()


def ir_function_analyses(m: IRModule, index: int) -> FunctionAnalyses:
    manager: AnalysisManager = ir_analysis_manager(m)
    return manager.function(m.funcs[index])


# Only eliminate a tuple when every observer is a local constant projection.
# Reloaded generator registers are not SSA, so reject multiple definitions.
def ir_scalarize_local_tuples(fn: IRFunc) -> None:
    counts: list[int] = ir_zero_list(ir_func_vreg_count(fn))
    constants: dict[int, int] = {}
    for block in fn.blocks:
        for inst in block.insts:
            if inst.dst >= 0:
                counts[inst.dst] += 1
                if inst.op == "const.int":
                    constants[inst.dst] = int(inst.args)
    for block in fn.blocks:
        for pos, inst in enumerate(block.insts):
            if inst.op != "tuple.new":
                continue
            if counts[inst.dst] != 1:
                raise ValueError("arm64: multiple tuple definitions")
            for part in inst.uses:
                if counts[part] != 1:
                    raise ValueError("arm64: mutable tuple operand")
            for other in fn.blocks:
                for i, use in enumerate(other.insts):
                    if inst.dst not in use.uses:
                        continue
                    if other.number != block.number or i <= pos:
                        raise ValueError("arm64: tuple escapes block")
                    if use.op == "call.rt" and use.args.startswith("pa_rc_temp(") and len(use.uses) == 1:
                        continue
                    if use.op not in ("index.get", "index.get.unchecked") or len(use.uses) != 2 or use.uses[0] != inst.dst:
                        raise ValueError("arm64: escaping tuple")
                    idx: int = use.uses[1]
                    if counts[idx] != 1:
                        raise ValueError("arm64: non-constant tuple index")
                    # LICM may put the sole definition in a dominating preheader.
                    index: int = constants.get(idx, -1)
                    if index < 0 or index >= len(inst.uses):
                        raise ValueError("arm64: unsupported tuple index")
                    ir_inst_set(use, use.dst, 0, "mov", "%" + str(inst.uses[index]))
            ir_inst_set(inst, inst.dst, 0, "const.none", "")
            inst.typ = "None"



def ir_normal_cfg(f: IRFunc, noreturn: list[str]) -> tuple[list[list[int]], list[list[int]], list[int]]:
    # Normal edges only. EH landing roots are a separate verifier concern.
    succ: list[list[int]] = []
    pred: list[list[int]] = []
    for block in f.blocks:
        pred.append([])
    for bi, block in enumerate(f.blocks):
        edges: list[int] = []
        falls: bool = True
        if block.insts:
            last: IRInst = block.insts[-1]
            edges = ir_inst_bb_targets(last)
            falls = last.op not in IR_TERMINATORS
            if last.op == "call.rt" and last.operands.symbol in noreturn:
                falls = False
        if falls and bi + 1 < len(f.blocks):
            edges.append(bi + 1)
        for target in edges:
            if target < 0 or target >= len(f.blocks):
                raise ValueError("invalid CFG target in " + f.label)
            pred[target].append(bi)
        succ.append(edges)
    reach: list[int] = ir_zero_list(len(f.blocks))
    work: list[int] = []
    if f.blocks:
        work.append(0)
    while work:
        index: int = work.pop()
        if reach[index] == 0:
            reach[index] = 1
            for edge in succ[index]:
                work.append(edge)
    return (succ, pred, reach)
