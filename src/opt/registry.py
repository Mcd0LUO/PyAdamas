# Optimizer entry points. The IR model owns data and validation, never
# concrete passes. Registry traversal is not the O2 scheduling policy;
# that is defined by PIPE_SLOTS in pipe.py.

IR_PASS_ORDER: list[str] = [
    "fold", "inline", "self_unroll", "exc_direct",
    "licm", "forward_slot_loads", "unroll_const_loops", "forward_global_loads",
    "cse", "dict_bump", "dict_tryget", "ifconv",
    "gpromote", "vbounds", "rotate_old", "ilv",
    "bce", "rotate_relaxed", "rc_redundant_pairs", "parity_fuse",
    "rc_unknown_specialize", "rc_immortal_elide", "list_data_ptr", "and_chain",
    "arg_hoist", "thread_jump_blocks",
]


def ir_pass_registered(name: str) -> bool:
    return name in IR_PASS_ORDER


def resource_step(code: str, state: dict[str, str]) -> str:
    # Locations (%register / sSlot) map to the same acquisition token.
    parts: list[str] = code.split(" ")
    if code.startswith("_ = call.direct f") or " = call.direct f" in code:
        target: str = code.split("call.direct ")[1].split("(")[0]
        args: list[str] = code.split("(")[1].split(")")[0].split(",")
        for index, argument in enumerate(args):
            effect: str = state.get("effect:" + target + ":" + str(index), "")
            if effect:
                key_arg: str = argument.strip()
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
        if parts[0].startswith("%"):
            state[parts[0]] = ""
        return ""
    if len(parts) == 3 and parts[0] == "store.slot":
        state[parts[1][:-1]] = state.get(parts[2], "")
        return ""
    if len(parts) < 4 or parts[1] != "=":
        return ""
    dst: str = parts[0]
    if dst.startswith("%"):
        state[dst] = ""
        if parts[2] == "load.slot":
            state[dst] = state.get(parts[3], "")
        elif parts[2] == "slot.addr":
            state[parts[3]] = ""
        elif parts[2] == "call.rt" and parts[3] in ("pa_handler_push()", "pa_rc_mark()"):
            token: str = parts[3] + dst
            state[dst] = token
            state[token] = "live"
        return ""
    if parts[2] != "call.rt":
        return ""
    call: str = parts[3]
    pos: int = call.find("(")
    if pos < 0 or not call.endswith(")"):
        return ""
    op: str = call[:pos]
    key: str = call[pos + 1:-1]
    origin: str = state.get(key, "")
    if op == "pa_rc_cleanup" and origin.startswith("pa_handler_push"):
        return "handler used as RC mark: " + key
    if op in ("pa_handler_leave", "pa_handler_discard", "pa_handler_free"):
        if origin.startswith("pa_rc_mark"):
            return "RC mark used as handler: " + key
        if origin.startswith("pa_handler_push"):
            if state.get(origin, "") == "released":
                return "handler released twice: " + key
            state[origin] = "released"
    return ""


def resource_flow(blocks: list[list[str]], edges: list[list[int]], effects: dict[str, str]) -> list[str]:
    # Intersect facts at joins. Diagnose only after convergence, never on first arrival.
    incoming: list[dict[str, str]] = []
    for block in blocks:
        initial: dict[str, str] = {}
        incoming.append(initial)
    errors: list[str] = []
    if not blocks:
        return errors
    incoming[0] = effects.copy()
    pending: list[int] = [0]
    seen: set[int] = set()
    seen.add(0)
    while pending:
        index: int = pending.pop()
        state: dict[str, str] = incoming[index].copy()
        for line in blocks[index]:
            resource_step(line, state)
        for target in edges[index]:
            if target < 0 or target >= len(blocks):
                continue
            if target not in seen:
                seen.add(target)
                incoming[target] = state.copy()
                pending.append(target)
            else:
                changed: bool = False
                previous: dict[str, str] = incoming[target]
                for key in previous:
                    if previous[key] and previous[key] != state.get(key, ""):
                        previous[key] = ""
                        changed = True
                if changed:
                    pending.append(target)
    for bi, instructions in enumerate(blocks):
        if bi in seen:
            final: dict[str, str] = incoming[bi]
            for offset, text in enumerate(instructions):
                reason: str = resource_step(text, final)
                if reason:
                    errors.append("bb" + str(bi) + " instruction " + str(offset) + ": " + reason + ": " + text)
    return errors


def verify_terminator(inst: IRInst) -> bool:
    if inst.op in IR_TERMINATORS:
        return True
    return inst.op == "call.rt" and inst.args.split("(")[0] in (
        "pa_exc_reraise", "pa_reraise", "pa_raise",
        "pa_raise_value_from", "pa_raise_args", "pa_raise_instance",
        "pa_raise_value", "pa_raise_own", "pa_eh_raise",
        "pa_eh_raise_value_from", "pa_eh_reraise")


def verify_resources(func: IRFunc, phase: str, effects: dict[str, str], edges: list[list[int]]) -> None:
    blocks: list[list[str]] = []
    for block in func.blocks:
        body: list[str] = []
        for inst in block.insts:
            if inst.op in ("call.rt", "call.direct", "load.slot", "store.slot", "slot.addr"):
                body.append(ir_inst_render(inst).strip())
            elif inst.dst >= 0:
                body.append("%" + str(inst.dst) + " = other value")
            else:
                body.append("")
            if verify_terminator(inst):
                break
        blocks.append(body)
    for error in resource_flow(blocks, edges, effects):
        raise ValueError("IR check " + phase + ": " + func.label + " " + error)


def resource_summaries(m: IRModule) -> dict[str, str]:
    # Only unconditional parameter consumption before the first control split.
    effects: dict[str, str] = {}
    for func in m.funcs:
        if not func.params or not func.blocks:
            continue
        aliases: dict[str, int] = {}
        for index, param in enumerate(func.params):
            aliases["s" + str(param.slot)] = index
        for inst in func.blocks[0].insts:
            if inst.op in IR_TERMINATORS or inst.op == "eh.begin":
                break
            if inst.op == "load.slot":
                aliases["%" + str(inst.dst)] = aliases.get(inst.args, -1)
            elif inst.op == "store.slot" or inst.op == "slot.addr":
                aliases[inst.args.split(",")[0]] = -1
            elif inst.op == "call.rt" and len(inst.uses) == 1:
                position: int = aliases.get("%" + str(inst.uses[0]), -1)
                if position >= 0:
                    op: str = inst.args.split("(")[0]
                    key: str = "effect:f" + str(func.index) + ":" + str(position)
                    if op in ("pa_handler_leave", "pa_handler_free", "pa_handler_discard"):
                        effects[key] = "release"
                    elif op == "pa_rc_cleanup":
                        effects[key] = "cleanup"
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


def verify_pass_ir(m: IRModule, phase: str) -> None:
    effects: dict[str, str] = resource_summaries(m)
    for func in m.funcs:
        for bi, block in enumerate(func.blocks):
            for pos, inst in enumerate(block.insts):
                if inst.op == "jump" or inst.op == "branch":
                    targets: list[int] = []
                    try:
                        targets = ir_inst_bb_targets(inst)
                    except ValueError:
                        ir_pass_failure(phase, func, bi, pos, inst, "malformed branch")
                    for target in targets:
                        if target < 0 or target >= len(func.blocks):
                            ir_pass_failure(phase, func, bi, pos, inst, "invalid target bb" + str(target))
        if func.blocks:
            edges: list[list[int]] = verify_definitions(func, phase)
            verify_resources(func, phase, effects, edges)


def ir_pass_failure(phase: str, func: IRFunc, block: int, pos: int, inst: IRInst, reason: str) -> None:
    raise ValueError("IR check " + phase + ": " + func.label + " bb" + str(block) +
                     " instruction " + str(pos) + ": " + reason + ": " + ir_inst_line(inst))


def ir_run_pass(m: IRModule, name: str) -> list[int]:
    if os.getenv("PYADAMAS_VERIFY_IR") != "1":
        return dispatch_ir_pass(m, name)
    verify_pass_ir(m, "before " + name)
    result: list[int] = dispatch_ir_pass(m, name)
    verify_pass_ir(m, "after " + name)
    return result


def dispatch_ir_pass(m: IRModule, name: str) -> list[int]:
    match name:
        case "fold":
            return opt_pass_fold(m)
        case "inline":
            return opt_pass_inline(m)
        case "self_unroll":
            return opt_pass_self_unroll(m)
        case "exc_direct":
            return opt_pass_exc_direct(m)
        case "licm":
            return opt_pass_licm(m)
        case "forward_slot_loads":
            return opt_pass_forward_slot_loads(m)
        case "unroll_const_loops":
            return opt_pass_unroll_const_loops(m)
        case "forward_global_loads":
            return opt_pass_forward_global_loads(m)
        case "dict_bump":
            return opt_pass_dict_bump(m)
        case "dict_tryget":
            return opt_pass_dict_tryget(m)
        case "cse":
            return opt_pass_cse(m)
        case "thread_jump_blocks":
            return opt_pass_thread_jump_blocks(m)
        case "rotate_old":
            return opt_pass_rotate_old(m)
        case "rotate_relaxed":
            return opt_pass_rotate_relaxed(m)
        case "ifconv":
            return opt_pass_ifconv(m)
        case "gpromote":
            return opt_pass_gpromote(m)
        case "vbounds":
            return opt_pass_vbounds(m)
        case "ilv":
            return opt_pass_ilv(m)
        case "bce":
            return opt_pass_bce(m)
        case "rc_redundant_pairs":
            return opt_pass_rc_redundant_pairs(m)
        case "parity_fuse":
            return opt_pass_parity_fuse(m)
        case "rc_unknown_specialize":
            return opt_pass_rc_unknown_specialize(m)
        case "rc_immortal_elide":
            return opt_pass_rc_immortal_elide(m)
        case "list_data_ptr":
            return opt_pass_list_data_ptr(m)
        case "and_chain":
            return opt_pass_and_chain(m)
        case "arg_hoist":
            return opt_pass_arg_hoist(m)
        case _:
            raise ValueError("ir_model: unknown IR pass: " + name)


def ir_run_pipeline(m: IRModule) -> list[int]:
    totals: list[int] = ir_zero_list(4)
    for name in IR_PASS_ORDER:
        result: list[int] = ir_run_pass(m, name)
        for index in range(4):
            totals[index] += result[index]
    return totals


# Run a request on an already constructed IR module. A true return means
# the selection has the historical cross-function debug-origin contract.
def opt_run_module(m: IRModule, name: str, strict: bool, report: bool) -> bool:
    if name == "pipe":
        opt_pipe_run(m, opt_pipe_plan(strict), report)
        return True
    if ir_find_char(name, ",", 0) >= 0:
        opt_run_chain(m, name)
        return True
    if name == "all":
        for pass_name in ("fold", "inline", "licm", "ilv", "bce"):
            ir_run_pass(m, pass_name)
        return True
    # Pipeline-only passes are not standalone options. Standalone ILV
    # includes LICM, unlike an explicit comma-separated chain.
    if name in ["unroll_const_loops", "vbounds"] or not ir_pass_registered(name):
        raise ValueError("unknown pa opt pass: " + name)
    if name == "ilv":
        ir_run_pass(m, "licm")
    ir_run_pass(m, name)
    return False


def opt_apply(text: str, name: str) -> str:
    m: IRModule = ir_parse_text(text)
    strict: bool = OPT_CFG[2] == "1"
    report: bool = OPT_CFG[1] == "1"
    opt_run_module(m, name, strict, report)
    return ir_emit_text(m)


def opt_run_chain(m: IRModule, spec: str) -> None:
    for part in ir_split_top_commas(spec):
        p: str = ir_strip(part)
        if p != "":
            if not ir_pass_registered(p):
                raise ValueError("unknown pa opt pass in chain: " + p)
            ir_run_pass(m, p)


def opt_chain_text(text: str, spec: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_run_chain(m, spec)
    return ir_emit_text(m)


def opt_pipeline_text(text: str) -> str:
    return opt_apply(text, "all")


def opt_report(name: str, stats: OptStats) -> str:
    if ir_find_char(name, ",", 0) >= 0:
        return "opt=chain " + name
    if name == "licm":
        return opt_licm_report(stats)
    if name == "ilv":
        return opt_ilv_report(stats)
    if name == "bce":
        return opt_bce_report(stats)
    if name == "inline":
        return opt_inline_report(stats)
    if name == "self_unroll":
        return opt_selfun_report(stats)
    if name == "exc_direct":
        return opt_exc_report(stats)
    if name == "all":
        return (ir_stats_text("fold", stats.fold) + chr(10) + opt_inline_report(stats) +
                chr(10) + opt_licm_report(stats) + chr(10) + opt_ilv_report(stats) +
                chr(10) + opt_bce_report(stats))
    if name == "ifconv":
        return opt_ifconv_report(stats)
    if name == "gpromote":
        return opt_gpromote_report(stats)
    if name == "forward_slot_loads":
        return opt_fwd_report(stats)
    if name == "forward_global_loads":
        return opt_fwg_report(stats)
    if name == "dict_bump":
        return opt_dict_bump_report(stats)
    if name == "dict_tryget":
        return opt_dict_tryget_report(stats)
    if name in ("rotate_old", "rotate_relaxed"):
        return opt_rotate_report(stats)
    if name == "rc_redundant_pairs":
        return opt_rc_pair_report(stats)
    if name == "parity_fuse":
        return opt_parity_report(stats)
    if name == "rc_unknown_specialize":
        return opt_rc_unknown_report(stats)
    if name == "rc_immortal_elide":
        return opt_rc_immortal_report(stats)
    if name == "list_data_ptr":
        return opt_lptr_report(stats)
    if name == "and_chain":
        return opt_and_report(stats)
    if name == "arg_hoist":
        return opt_arg_report(stats)
    if name == "cse":
        return opt_cse_report(stats)
    if name == "thread_jump_blocks":
        return opt_jump_report(stats)
    if name == "pipe":
        return opt_pipe_report(stats)
    return ir_stats_text(name, stats.fold)
