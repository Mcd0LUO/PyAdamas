# Remove trivial SSA phis and rewrite their uses without touching shared inputs.


def phi_simplify_resolve(subst: list[int], value: int) -> int:
    reg: int = value
    limit: int = len(subst)
    steps: int = 0
    while reg >= 0 and reg < limit and subst[reg] >= 0 and steps < limit:
        reg = subst[reg]
        steps += 1
    return reg


def ir_simplify_phis(plan: ScalarPlan) -> None:
    # A phi is trivial when every non-self input resolves to one value.
    # Keep applying substitutions until no other phi becomes trivial.
    if plan.next_reg == plan.base:
        return
    subst: list[int] = ir_minus_list(plan.next_reg)
    changed: bool = True
    while changed:
        changed = False
        bi: int = 0
        while bi < len(plan.phis):
            group: list[ScalarPhi] = plan.phis[bi]
            pi: int = 0
            while pi < len(group):
                phi: ScalarPhi = group[pi]
                if phi.dst >= 0 and phi.dst < len(subst) and subst[phi.dst] < 0:
                    unique: int = -1
                    found: bool = False
                    conflict: bool = False
                    k: int = 0
                    while k < len(phi.inputs):
                        resolved: int = phi_simplify_resolve(subst, phi.inputs[k])
                        if resolved < 0 or resolved >= plan.next_reg:
                            raise ValueError("ssa: invalid phi input")
                        if resolved != phi.dst:
                            if not found:
                                unique = resolved
                                found = True
                            elif resolved != unique:
                                conflict = True
                                break
                        k += 1
                    if found and not conflict:
                        subst[phi.dst] = unique
                        changed = True
                pi += 1
            bi += 1
    i: int = 0
    while i < len(subst):
        if subst[i] >= 0:
            subst[i] = phi_simplify_resolve(subst, i)
        i += 1
    # Drop eliminated phis and rewrite the remaining phi inputs.
    bi = 0
    while bi < len(plan.phis):
        kept: list[ScalarPhi] = []
        group = plan.phis[bi]
        pi = 0
        while pi < len(group):
            phi = group[pi]
            if phi.dst >= 0 and phi.dst < len(subst) and subst[phi.dst] >= 0:
                pi += 1
                continue
            k = 0
            while k < len(phi.inputs):
                phi.inputs[k] = phi_simplify_resolve(subst, phi.inputs[k])
                k += 1
            kept.append(phi)
            pi += 1
        plan.phis[bi] = kept
        bi += 1
    # Keep alias entries in sync; the caller may already have path-compressed.
    i = 0
    while i < len(plan.alias):
        if plan.alias[i] >= 0:
            plan.alias[i] = phi_simplify_resolve(subst, plan.alias[i])
        i += 1
    # Rewrite instruction reads. Clone before changing so shared input
    # instructions stay untouched, and preserve writeback/guard metadata.
    bi = 0
    while bi < len(plan.blocks):
        block: IRBlock = plan.blocks[bi]
        old_rows: list[IRInst] = block.insts
        rows: list[IRInst] = []
        ii: int = 0
        while ii < len(old_rows):
            inst: IRInst = old_rows[ii]
            dirty: bool = False
            j: int = 0
            while j < len(inst.uses):
                if phi_simplify_resolve(subst, inst.uses[j]) != inst.uses[j]:
                    dirty = True
                j += 1
            if not dirty:
                rows.append(inst)
            else:
                out: IRInst = ir_inst_clone(inst)
                out.rw_slot = inst.rw_slot
                out.guarded_index = inst.guarded_index
                j = 0
                while j < len(out.uses):
                    out.uses[j] = phi_simplify_resolve(subst, out.uses[j])
                    j += 1
                ir_inst_rebuild(out)
                rows.append(out)
            ii += 1
        block.insts = rows
        bi += 1
