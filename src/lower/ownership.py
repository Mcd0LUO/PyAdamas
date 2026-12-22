# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_ownership.py —— 槽持有、出口释放与帧记录策略
# 顺序契约：由 tools/selfhost_manifest.py 的 lower 组登记。
# 独立定义，种子编译时与同组声明一起投影。
# ── R43-SPLIT-HEADER 结束 ──
# Exit actions distinguish a read-only parameter (preserve its vreg hole)
# from a borrowed scratch slot (no code and no vreg). The frame is computed
# after optimization and must also account for proven read-only aliases.
EXIT_SKIP: int = 0
EXIT_PARAM_HOLE: int = 1
EXIT_DEC_HEAP: int = 2
EXIT_DEC_DYNAMIC: int = 3


def param_slot_stored(f: IrFn, slot: int) -> bool:
    for index, target in enumerate(f.params):
        if target == slot:
            return index in f.ownership.written_params
    return False


def slot_frame_owned(imports_ctx: PyImportContext, f: IrFn, slot: int) -> bool:
    state: SlotOwnership = f.ownership
    if slot in state.borrowed or slot in state.refined:
        return False
    if slot in f.params and not param_slot_stored(f, slot):
        return False
    return state.acquired[slot] == 1 or is_heap(imports_ctx, f.slot_ty[slot]) == 1


def slot_exit_action(imports_ctx: PyImportContext, f: IrFn, slot: int) -> int:
    ty: str = f.slot_ty[slot]
    state: SlotOwnership = f.ownership
    if slot in state.borrowed:
        return EXIT_SKIP
    if ty_union_domain(ty) == 1:
        return EXIT_DEC_DYNAMIC if state.acquired[slot] == 1 else EXIT_SKIP
    if not is_heap(imports_ctx, ty):
        return EXIT_SKIP
    if slot in f.param_slots and not param_slot_stored(f, slot):
        return EXIT_PARAM_HOLE
    if ty == IR_EXC_OPT or state.dynamic[slot] == 1:
        return EXIT_DEC_DYNAMIC
    return EXIT_DEC_HEAP


def release_heap_slots(m: IrMod, f: IrFn) -> None:
    zero: int = -1
    for slot, ty in enumerate(f.slot_ty):
        action: int = slot_exit_action(m.imports, f, slot)
        if action == EXIT_SKIP:
            continue
        if action == EXIT_PARAM_HOLE:
            fn_alloc(f)
        else:
            value: int = e_load_slot(m, f, slot, ty)
            if action == EXIT_DEC_DYNAMIC:
                rc_dec_unknown(m, f, value)
            else:
                rc_dec(m, f, value)
        if zero < 0:
            zero = e_const_int(m, f, 0)
        if action != EXIT_PARAM_HOLE:
            e_store_slot(m, f, slot, zero)


def lower_owned_facts(m: IrMod) -> None:
    for i, fn in enumerate(m.funcs):
        fn.ownership.check(len(fn.slot_ty), len(fn.params))
        owned: list[int] = m.facts.frames[i].owned
        for slot in range(len(fn.slot_ty)):
            owned.append(1 if slot_frame_owned(m.imports, fn, slot) else 0)

