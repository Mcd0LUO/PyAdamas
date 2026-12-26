def ir_stats_text(name: str, st: list[int]) -> str:
    return ("opt=" + name + " folded=" + str(st[0]) + " branch_folded=" + str(st[1]) +
            " deleted=" + str(st[2]) + " changed_funcs=" + str(st[3]))


# Backslash literal kept free of escapes for selfhost parsing.
BS: str = chr(92)
# Lowering -> optimizer metadata handoff for fields absent from text IR:
#   1) vreg_size: lowering may leave dead high vregs; new vregs must start above it.
#   2) handler_flag: tracks try/with handlers (distinct from setjmp in legacy for-iter).
#   3) str_bytes: distinguishes bytes literals from ASCII str literals in the pool.
#   4) closure_flag: encodes env_slot>=0 and non-empty cells (invisible in slot types).
# Without lowering metadata, helpers fall back to conservative text defaults.
def ir_str_is_bytes(m: IRModule, idx: int) -> int:
    if idx >= 0 and idx < len(m.str_bytes):
        return m.str_bytes[idx]
    return 0


# Prefer lowering metadata; text fallback treats eh.* or setjmp in try.*/with.* as handlers.
def ir_func_has_handlers(f: IRFunc) -> int:
    if ir_func_is_generator(f):
        return 1
    if f.handler_flag >= 0:
        return f.handler_flag
    has_eh: bool = False
    has_sj: bool = False
    named: bool = False
    bi: int = 0
    while bi < len(f.blocks):
        nm: str = f.blocks[bi].name
        if len(nm) >= 4 and nm.startswith("try."):
            named = True
        if len(nm) >= 5 and nm.startswith("with."):
            named = True
        insts: list[IRInst] = f.blocks[bi].insts
        for item in insts:
            op: str = item.op
            if op in ("eh.begin", "eh.end", "eh.landing.pad"):
                has_eh = True
            elif op == "setjmp":
                has_sj = True
        bi += 1
    if has_eh or (has_sj and named):
        return 1
    return 0


# Resume functions contain suspend ops; wrappers only use gen.new/gen.set.
def ir_func_is_generator(f: IRFunc) -> bool:
    for block in f.blocks:
        for inst in block.insts:
            op: str = inst.op
            if len(op) > 4 and op.startswith("gen.") and op not in ("gen.new", "gen.set"):
                return True
    return False


def ir_apply_opt_meta(m: IRModule, facts: LoweringFacts, str_bytes: list[int]) -> None:
    if len(m.funcs) != len(facts.frames):
        raise ValueError("IR function count does not match lowering result")
    m.str_bytes = str_bytes[:]
    m.class_field_tys = facts.plain_class_fields[:]
    for fi in range(len(m.funcs)):
        fn: IRFunc = m.funcs[fi]
        fn.frame = facts.frames[fi]
        fn.vreg_size = facts.vreg_sizes[fi]
        fn.handler_flag = facts.handlers[fi]
        flags: int = facts.cells[fi] * 2
        if facts.env_slots[fi] >= 0:
            flags += 1
        fn.closure_flag = flags


# Instruction positions are meaningful only in the final optimized layout.
def ir_collect_origins(m: IRModule) -> list[list[int]]:
    result: list[list[int]] = []
    for f in m.funcs:
        one: list[int] = []
        for b in f.blocks:
            for ins in b.insts:
                one.append(ins.origin)
        result.append(one)
    return result
