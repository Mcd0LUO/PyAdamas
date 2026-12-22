# Structural and resource invariants shared by the driver and all optimization passes.
def resource_step(inst: IRInst, state: dict[str, str], effects: dict[str, str]) -> str:
    # Interpret structured instructions. In particular, do not reparse rendered
    # whitespace or conflate the operand list with destination definitions.
    dst: str = "%" + str(inst.dst)
    mov_source: str = ""
    if inst.op == "mov" and len(inst.uses) > 0:
        mov_source = state.get("%" + str(inst.uses[0]), "")
    if inst.op == "call.direct":
        target: str = "f" + str(inst.operands.function)
        for index, value in enumerate(inst.uses):
            effect: str = effects.get("effect:" + target + ":" + str(index), "")
            if effect:
                key_arg: str = "%" + str(value)
                origin_arg: str = state.get(key_arg, "")
                if effect == "cleanup" and origin_arg.startswith("pa_handler_push"):
                    return "handler passed as RC mark to " + target
                if effect == "release":
                    if origin_arg.startswith("pa_rc_mark"):
                        return "RC mark passed as handler to " + target
                    if origin_arg.startswith("pa_handler_push"):
                        if state.get(origin_arg, "") == "released":
                            return "handler released twice by " + target
                        state[origin_arg] = "released"
    if inst.op == "store.slot":
        slot: str = "s" + str(inst.operands.slot)
        source: str = state.get("%" + str(inst.uses[0]), "")
        if source or slot in state:
            state[slot] = source
    if inst.rw_slot >= 0:
        state["s" + str(inst.rw_slot)] = ""
    if inst.op == "slot.addr":
        state["s" + str(inst.operands.slot)] = ""
    if inst.dst >= 0:
        if dst in state:
            state[dst] = ""
        if inst.op == "load.slot":
            key_slot: str = "s" + str(inst.operands.slot)
            if key_slot in state:
                state[dst] = state[key_slot]
        elif inst.op == "mov" and len(inst.uses) > 0:
            if mov_source:
                state[dst] = mov_source
        elif inst.op == "call.rt" and not inst.uses and runtime_entry(inst.operands.symbol).protocol in ("mark", "handler"):
            token: str = inst.operands.symbol + "()" + dst
            state[dst] = token
            state[token] = "live"
    if inst.op != "call.rt" or len(inst.uses) != 1:
        return ""
    op: str = inst.operands.symbol
    key: str = "%" + str(inst.uses[0])
    origin: str = state.get(key, "")
    if runtime_entry(op).protocol == "cleanup" and origin.startswith("pa_handler_push"):
        return "handler used as RC mark: " + key
    if runtime_entry(op).protocol == "release":
        if origin.startswith("pa_rc_mark"):
            return "RC mark used as handler: " + key
        if origin.startswith("pa_handler_push"):
            if state.get(origin, "") == "released":
                return "handler released twice: " + key
            state[origin] = "released"
    return ""


def verify_exception_edges(blocks: list[list[IRInst]]) -> list[list[list[int]]]:
    # Return [target, eh.begin offset] pairs using the same reverse-layout
    # landing-pad pairing as verify_definitions. Exception edges must carry the
    # state at eh.begin, not the state after the protected block has released.
    out: list[list[list[int]]] = []
    for _ in blocks:
        out.append([])
    landings: list[int] = []
    bi: int = len(blocks) - 1
    while bi >= 0:
        insts: list[IRInst] = blocks[bi]
        pos: int = len(insts) - 1
        while pos >= 0:
            op: str = insts[pos].op
            if op == "eh.landing.pad":
                landings.append(bi)
            elif op == "eh.begin" and landings:
                out[bi].append([landings.pop(), pos])
            pos -= 1
        bi -= 1
    return out


def verify_flow_push(target: int, state: dict[str, str],
                     incoming: list[dict[str, str]], seen: set[int],
                     pending: list[int]) -> None:
    if target < 0 or target >= len(incoming):
        return
    if target not in seen:
        seen.add(target)
        incoming[target] = state.copy()
        pending.append(target)
        return
    changed: bool = False
    previous: dict[str, str] = incoming[target]
    for key in previous:
        if previous[key] and previous[key] != state.get(key, ""):
            previous[key] = ""
            changed = True
    if changed:
        pending.append(target)


def resource_flow(blocks: list[list[IRInst]], edges: list[list[int]], effects: dict[str, str]) -> list[str]:
    # Intersect facts at joins. Diagnose only after convergence, never on first arrival.
    incoming: list[dict[str, str]] = []
    for block in blocks:
        initial: dict[str, str] = {}
        incoming.append(initial)
    errors: list[str] = []
    if not blocks:
        return errors
    exception_edges: list[list[list[int]]] = verify_exception_edges(blocks)
    pending: list[int] = [0]
    seen: set[int] = set()
    seen.add(0)
    while pending:
        index: int = pending.pop()
        state: dict[str, str] = incoming[index].copy()
        at_eh: dict[int, dict[str, str]] = {}
        offset: int = 0
        while offset < len(blocks[index]):
            line: IRInst = blocks[index][offset]
            if line.op == "eh.begin":
                at_eh[offset] = state.copy()
            resource_step(line, state, effects)
            offset += 1
        normal_edges: list[int] = []
        target_i: int = 0
        while target_i < len(edges[index]):
            normal_edges.append(edges[index][target_i])
            target_i += 1
        exception_targets: list[list[int]] = []
        edge_i: int = 0
        while edge_i < len(exception_edges[index]):
            edge: list[int] = exception_edges[index][edge_i]
            target: int = edge[0]
            found: bool = False
            k: int = 0
            while k < len(normal_edges):
                if normal_edges[k] == target:
                    normal_edges.pop(k)
                    found = True
                    break
                k += 1
            if found:
                exception_targets.append(edge)
            edge_i += 1
        target_i = 0
        while target_i < len(normal_edges):
            verify_flow_push(normal_edges[target_i], state, incoming, seen, pending)
            target_i += 1
        edge_i = 0
        while edge_i < len(exception_targets):
            edge = exception_targets[edge_i]
            exception_state: dict[str, str] = at_eh.get(edge[1], {})
            verify_flow_push(edge[0], exception_state, incoming, seen, pending)
            edge_i += 1
    for bi, instructions in enumerate(blocks):
        if bi in seen:
            final: dict[str, str] = incoming[bi]
            for offset, text in enumerate(instructions):
                reason: str = resource_step(text, final, effects)
                if reason:
                    errors.append("bb" + str(bi) + " instruction " + str(offset) + ": " + reason + ": " + ir_inst_line(text))
    return errors


def verify_terminator(inst: IRInst) -> bool:
    if inst.op in IR_TERMINATORS:
        return True
    return inst.op == "call.rt" and runtime_entry(inst.operands.symbol).noreturn


def verify_resources(func: IRFunc, phase: str, effects: dict[str, str], edges: list[list[int]]) -> None:
    blocks: list[list[IRInst]] = []
    acquired: bool = False
    for block in func.blocks:
        body: list[IRInst] = []
        for inst in block.insts:
            if inst.op == "call.rt" and not inst.uses and runtime_entry(inst.operands.symbol).protocol in ("mark", "handler"):
                acquired = True
            body.append(inst)
            if verify_terminator(inst):
                break
        blocks.append(body)
    if not acquired:
        return
    for error in resource_flow(blocks, edges, effects):
        raise ValueError("IR check " + phase + ": " + func.label + " " + error)


def verify_record_effect(out: dict[str, str], key: str, kind: str) -> None:
    if key not in out:
        out[key] = kind
    elif out[key] != kind:
        out[key] = "conflict"


def verify_same_effects(left: dict[str, str], right: dict[str, str]) -> bool:
    if len(left) != len(right):
        return False
    for key in left:
        if key not in right or left[key] != right[key]:
            return False
    return True


def verify_may_raise(inst: IRInst) -> bool:
    op: str = inst.op
    if op in ("call.direct", "call.rt", "call.extern", "vcall", "vcall.static",
              "call", "super.vcall", "import.module", "setjmp"):
        if op == "call.rt":
            return runtime_entry(inst.operands.symbol).may_raise
        return True
    if op in ("index.get", "index.set", "bin.div", "bin.floordiv", "bin.mod",
              "bin.pow", "convert", "gen.yield", "gen.await", "gen.rethrow",
              "gen.take.exc"):
        return True
    return False


def resource_summaries(m: IRModule) -> dict[str, str]:
    # Only unconditional parameter consumption before the first control split.
    # Direct-call summaries are propagated to a fixed point; a prefix stops at a
    # may-raise instruction, and any redefinition clears the register alias.
    effects: dict[str, str] = {}
    guard: int = 0
    limit: int = len(m.funcs) + 16
    while guard < limit:
        guard += 1
        next_effects: dict[str, str] = {}
        for func in m.funcs:
            if not func.params or not func.blocks:
                continue
            aliases: dict[str, int] = {}
            for index, param in enumerate(func.params):
                aliases["s" + str(param.slot)] = index
            local: dict[str, str] = {}
            for inst in func.blocks[0].insts:
                if inst.op in IR_TERMINATORS or inst.op in ("eh.begin", "eh.end", "eh.landing.pad"):
                    break
                if verify_terminator(inst):
                    break
                mov_alias: int = -1
                if inst.op == "mov" and len(inst.uses) > 0:
                    mov_alias = aliases.get("%" + str(inst.uses[0]), -1)
                if inst.rw_slot >= 0:
                    aliases["s" + str(inst.rw_slot)] = -1
                if inst.op == "store.slot" or inst.op == "slot.addr":
                    aliases["s" + str(inst.operands.slot)] = -1
                if inst.dst >= 0:
                    aliases["%" + str(inst.dst)] = -1
                    if inst.op == "load.slot":
                        aliases["%" + str(inst.dst)] = aliases.get("s" + str(inst.operands.slot), -1)
                    elif inst.op == "mov" and len(inst.uses) > 0:
                        aliases["%" + str(inst.dst)] = mov_alias
                if inst.op == "call.rt" and len(inst.uses) == 1:
                    position: int = aliases.get("%" + str(inst.uses[0]), -1)
                    if position >= 0:
                        op: str = inst.operands.symbol
                        key: str = "effect:f" + str(func.index) + ":" + str(position)
                        role: str = runtime_entry(op).protocol
                        if role == "release" or role == "cleanup":
                            verify_record_effect(local, key, role)
                elif inst.op == "call.direct":
                    target: int = inst.operands.function
                    arg_i: int = 0
                    while arg_i < len(inst.uses):
                        position = aliases.get("%" + str(inst.uses[arg_i]), -1)
                        if position >= 0:
                            kind: str = effects.get("effect:f" + str(target) + ":" + str(arg_i), "")
                            if kind == "release" or kind == "cleanup":
                                key = "effect:f" + str(func.index) + ":" + str(position)
                                verify_record_effect(local, key, kind)
                        arg_i += 1
                if verify_may_raise(inst):
                    break
            for key in local:
                kind = local[key]
                if kind == "release" or kind == "cleanup":
                    next_effects[key] = kind
        if verify_same_effects(effects, next_effects):
            effects = next_effects
            break
        effects = next_effects
    return effects


def verify_definitions(func: IRFunc, phase: str) -> list[list[int]]:
    # A definition must reach each use on every path. Reloads may redefine a vreg.
    preds: list[list[int]] = []
    successors: list[list[int]] = []
    defs: list[dict[int, int]] = []
    for block in func.blocks:
        parents: list[int] = []
        preds.append(parents)
        targets: list[int] = []
        successors.append(targets)
        local: dict[int, int] = {}
        defs.append(local)
    landings: list[int] = []
    for reverse_index in range(len(func.blocks)):
        bi: int = len(func.blocks) - reverse_index - 1
        block_insts: list[IRInst] = func.blocks[bi].insts
        terminal: bool = False
        for ins in block_insts:
            if ins.dst >= 0:
                block_defs: dict[int, int] = defs[bi]
                block_defs[ins.dst] = 1
            if verify_terminator(ins):
                for target in ir_inst_bb_targets(ins):
                    successors[bi].append(target)
                terminal = True
                break
        if not terminal and bi + 1 < len(func.blocks):
            successors[bi].append(bi + 1)
        for reverse_pos in range(len(block_insts)):
            pos: int = len(block_insts) - reverse_pos - 1
            if block_insts[pos].op == "eh.landing.pad":
                landings.append(bi)
            elif block_insts[pos].op == "eh.begin" and landings:
                successors[bi].append(landings.pop())
        for edge in successors[bi]:
            preds[edge].append(bi)
    live: set[int] = set()
    pending: list[int] = [0]
    while pending:
        index: int = pending.pop()
        if index in live:
            continue
        live.add(index)
        for dest in successors[index]:
            pending.append(dest)
    for number, current in enumerate(func.blocks):
        if number not in live:
            continue
        available: set[int] = set()
        for offset, inst in enumerate(current.insts):
            for value in inst.uses:
                if value < 0 or value in available:
                    continue
                # Walk backward until a definition cuts each path to entry.
                seen: set[int] = set()
                work: list[int] = []
                for pred in preds[number]:
                    work.append(pred)
                if number == 0:
                    ir_pass_failure(phase, func, number, offset, inst, "use before definition %" + str(value))
                while work:
                    source: int = work.pop()
                    if source in seen or source not in live:
                        continue
                    prior_defs: dict[int, int] = defs[source]
                    if prior_defs.get(value, 0) == 1:
                        continue
                    if source == 0:
                        ir_pass_failure(phase, func, number, offset, inst, "non-dominating definition %" + str(value))
                    seen.add(source)
                    for prior in preds[source]:
                        work.append(prior)
                available.add(value)
            if inst.dst >= 0:
                available.add(inst.dst)
            if verify_terminator(inst):
                break
    return successors


def verify_ir_shape(m: IRModule, phase: str) -> None:
    # These checks must precede analyses that index slots or follow CFG edges.
    for fi, func in enumerate(m.funcs):
        context: str = "IR check " + phase + ": " + func.label
        if func.index != fi:
            raise ValueError(context + " invalid function index")
        nslots: int = len(func.slot_tys)
        bound: set[int] = set()
        for param in func.params:
            if param.slot < 0 or param.slot >= nslots or param.slot in bound:
                raise ValueError(context + " invalid parameter slot s" + str(param.slot))
            bound.add(param.slot)
        if len(func.frame.owned) > nslots or len(func.frame.unknown) > nslots:
            raise ValueError(context + " frame exceeds slot count")
        for flags in (func.frame.owned, func.frame.unknown, func.inlined.owned, func.inlined.unknown):
            for bit in flags:
                if bit != 0 and bit != 1:
                    raise ValueError(context + " invalid frame ownership bit")
        for bi, block in enumerate(func.blocks):
            if block.number != bi:
                raise ValueError(context + " invalid block index bb" + str(block.number))
            for pos, inst in enumerate(block.insts):
                if inst.op not in IR_ALL_OPS:
                    ir_pass_failure(phase, func, bi, pos, inst, "unknown operation")
                if inst.dst < -1 or inst.dash not in (0, 1) or (inst.dash == 1 and inst.dst >= 0):
                    ir_pass_failure(phase, func, bi, pos, inst, "invalid destination")
                if inst.rw_slot < -1 or inst.rw_slot >= nslots:
                    ir_pass_failure(phase, func, bi, pos, inst, "invalid writeback slot")
                if ir_vregs_in(inst.args) != inst.uses:
                    ir_pass_failure(phase, func, bi, pos, inst, "stale register uses")
                if not inst.operands.same(decode_operands(inst.op, inst.args)):
                    ir_pass_failure(phase, func, bi, pos, inst, "stale structured operands")
                if inst.op == "call.rt":
                    runtime_check_call(inst.operands.symbol, len(inst.uses))
                if inst.op in ("load.global", "store.global"):
                    if inst.operands.global_id < 0 or inst.operands.global_id >= len(m.globals):
                        ir_pass_failure(phase, func, bi, pos, inst, "invalid global")
                if inst.op == "const.str":
                    if inst.operands.literal < 0 or inst.operands.literal >= len(m.strings):
                        ir_pass_failure(phase, func, bi, pos, inst, "invalid string literal")
                if inst.op in ("call.direct", "func.addr", "func.code"):
                    if inst.operands.function < 0 or inst.operands.function >= len(m.funcs):
                        ir_pass_failure(phase, func, bi, pos, inst, "invalid function")
                if inst.op in ("load.slot", "store.slot", "slot.addr"):
                    items: list[str] = ir_split_top_commas(inst.args)
                    store: bool = inst.op == "store.slot"
                    if len(items) != (2 if store else 1) or store != (inst.dst < 0):
                        ir_pass_failure(phase, func, bi, pos, inst, "invalid slot operands")
                    token: str = items[0]
                    if len(token) < 2 or token[0] != "s" or ir_digits_end(token, 1) != len(token) or int(token[1:]) >= nslots:
                        ir_pass_failure(phase, func, bi, pos, inst, "invalid slot " + token)
                    if store and (len(inst.uses) != 1 or items[1] != "%" + str(inst.uses[0])):
                        ir_pass_failure(phase, func, bi, pos, inst, "invalid store source")
                if inst.op == "branch":
                    if len(inst.uses) != 1 or ir_strip(inst.args.split(",")[0]) != "%" + str(inst.uses[0]):
                        ir_pass_failure(phase, func, bi, pos, inst, "invalid branch condition")
                if inst.op == "jump" or inst.op == "branch":
                    targets: list[int] = []
                    try:
                        targets = ir_inst_bb_targets(inst)
                    except ValueError:
                        ir_pass_failure(phase, func, bi, pos, inst, "malformed branch")
                    for target in targets:
                        if target < 0 or target >= len(func.blocks):
                            ir_pass_failure(phase, func, bi, pos, inst, "invalid target bb" + str(target))


def verify_stage_ir(m: IRModule, phase: str, roundtrip: bool) -> None:
    m.pass_phase = phase
    verify_pass_ir(m, phase)
    if roundtrip and not ir_roundtrip_ok(ir_emit_text(m)):
        raise ValueError("IR check " + phase + ": non-canonical IR round trip")
    m.pass_phase = ""


def verify_pass_ir(m: IRModule, phase: str) -> None:
    verify_ir_shape(m, phase)
    effects: dict[str, str] = resource_summaries(m)
    for func in m.funcs:
        if func.blocks:
            edges: list[list[int]] = verify_definitions(func, phase)
            verify_resources(func, phase, effects, edges)
            ir_verify_reference_transfers(func, edges, phase)


def ir_pass_failure(phase: str, func: IRFunc, block: int, pos: int, inst: IRInst, reason: str) -> None:
    raise ValueError("IR check " + phase + ": " + func.label + " bb" + str(block) +
                     " instruction " + str(pos) + ": " + reason + ": " + ir_inst_line(inst))


def ir_append_block(f: IRFunc, block: IRBlock) -> None:
    block.number = len(f.blocks)
    f.blocks.append(block)


def ir_replace_blocks(f: IRFunc, blocks: list[IRBlock]) -> None:
    # The pass remaps operands; this commit point keeps layout IDs canonical.
    for index, block in enumerate(blocks):
        block.number = index
    f.blocks = blocks
