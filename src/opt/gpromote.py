# Promote scalar global accesses inside loops into local slots.
# Inserts a dedicated preheader ("gpre") instead of initializing in the header
# (which runs every iteration), finds the body via CFG reachability rather than
# block index ranges, and writes back at the single exit.
# Entry (__pa_main) may promote module-private globals across calls; other
# functions require call-free, non-raising bodies so unwinding cannot skip the
# exit writeback.
# gp_uset_* replicates libstdc++ unordered_set iteration order so slot and vreg
# numbering stays deterministic.

# Heap types require RC/GC tracking and are excluded.
GP_SCALAR_TYS: list[str] = ["int", "float", "bool"]

GP_CALL_OPS: list[str] = ["call", "call.direct", "call.rt", "call.extern",
                          "vcall", "vcall.static", "super.vcall", "setjmp"]

# Conservative raising ops; calls are rejected separately via GP_CALL_OPS.
GP_RAISE_OPS: list[str] = ["index.get", "index.set", "bin.div", "bin.floordiv",
                           "bin.mod"]

# libstdc++ _Prime_rehash_policy bucket sequence (rehash when size + 1 > buckets).
GP_BC_TABLE: list[int] = [13, 29, 59, 127, 257, 541, 1109, 2357, 5087]


def gp_op_in(table: list[str], op: str) -> bool:
    return op in table


def gp_int_in(table: list[int], v: int) -> bool:
    return v in table


# Flat layout: [bucket_count, next_resize, size] + buckets + order.
# bucket[b]: -1 = empty, -2 = head of list (before_begin), else previous node value.
def gp_uset_new() -> list[int]:
    u: list[int] = [1, 0, 0]
    u.append(-1)
    return u


def gp_uset_copy(u: list[int]) -> list[int]:
    v: list[int] = []
    i: int = 0
    while i < len(u):
        v.append(u[i])
        i += 1
    return v


def gp_uset_find(u: list[int], x: int) -> int:
    o: int = 3 + u[0]
    i: int = 0
    while o + i < len(u):
        if u[o + i] == x:
            return i
        i += 1
    return -1


def gp_uset_raw_insert(u: list[int], x: int) -> None:
    bc: int = u[0]
    o: int = 3 + bc
    b: int = x % bc
    if u[3 + b] == -1:
        # Empty bucket: prepend at list head and update the previous head's bucket.
        if u[2] > 0:
            old_head: int = u[o]
            u.insert(o, x)
            u[3 + b] = -2
            u[3 + old_head % bc] = x
        else:
            u.insert(o, x)
            u[3 + b] = -2
    else:
        before: int = u[3 + b]
        if before == -2:
            u.insert(o, x)
        else:
            u.insert(o + gp_uset_find(u, before) + 1, x)
    u[2] += 1


# Replay in old iteration order (order differs from simple reversal on collisions).
def gp_uset_rehash(u: list[int], nb: int) -> None:
    old: list[int] = []
    o: int = 3 + u[0]
    i: int = o
    while i < len(u):
        old.append(u[i])
        i += 1
    while u:
        u.pop()
    u.append(nb)
    u.append(nb)
    u.append(0)
    i = 0
    while i < nb:
        u.append(-1)
        i += 1
    i = 0
    while i < len(old):
        gp_uset_raw_insert(u, old[i])
        i += 1


def gp_uset_insert(u: list[int], x: int) -> int:
    if gp_uset_find(u, x) >= 0:
        return 0
    if u[2] + 1 > u[1]:
        base: int = u[2] + 1
        if u[1] == 0 and 11 > base:
            base = 11
        arg: int = base + 1
        if u[0] * 2 > arg:
            arg = u[0] * 2
        nb: int = -1
        i: int = 0
        while i < len(GP_BC_TABLE):
            if GP_BC_TABLE[i] >= arg:
                nb = GP_BC_TABLE[i]
                break
            i += 1
        if nb < 0:
            raise ValueError("gpromote: unordered_set bucket table exhausted")
        gp_uset_rehash(u, nb)
    gp_uset_raw_insert(u, x)
    return 1


def gp_uset_order(u: list[int]) -> list[int]:
    out: list[int] = []
    o: int = 3 + u[0]
    i: int = o
    while i < len(u):
        out.append(u[i])
        i += 1
    return out


def gp_may_raise(ins: IRInst) -> bool:
    if gp_op_in(GP_RAISE_OPS, ins.op):
        return True
    if ins.op == "convert" and ins.typ == "int":
        # Float -> int conversion may raise on NaN or overflow.
        return True
    return False


# Secondary guard when lowering handler_flag is absent or 0.
def gp_has_eh_markers(f: IRFunc) -> bool:
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        for item in insts:
            op: str = item.op
            if op in ("eh.begin", "eh.end", "eh.landing.pad"):
                return True
        bi += 1
    return False


# Empty blocks fall through only when reachable from entry.
def gp_reachable(f: IRFunc) -> list[int]:
    nb: int = len(f.blocks)
    reach: list[int] = ir_zero_list(nb)
    if nb == 0:
        return reach
    work: list[int] = [0]
    while work:
        b: int = work.pop()
        if b < 0 or b >= nb:
            continue
        if reach[b] == 1:
            continue
        reach[b] = 1
        insts: list[IRInst] = f.blocks[b].insts
        if not insts:
            work.append(b + 1)
            continue
        last: IRInst = insts[len(insts) - 1]
        if last.op == "jump":
            tg: list[int] = ir_inst_bb_targets(last)
            work.append(tg[0])
        elif last.op == "branch":
            tg = ir_inst_bb_targets(last)
            work.append(tg[0])
            work.append(tg[1])
        elif last.op == "return":
            pass
        else:
            work.append(b + 1)
    return reach


def gp_build_succ(f: IRFunc, reach: list[int]) -> list[list[int]]:
    nb: int = len(f.blocks)
    succ: list[list[int]] = []
    b: int = 0
    while b < nb:
        succ.append([])
        b += 1
    b = 0
    while b < nb:
        insts: list[IRInst] = f.blocks[b].insts
        if not insts:
            if reach[b] == 1 and b + 1 < nb:
                succ[b].append(b + 1)
            b += 1
            continue
        last: IRInst = insts[len(insts) - 1]
        if last.op == "jump":
            tg: list[int] = ir_inst_bb_targets(last)
            if tg[0] >= 0 and tg[0] < nb:
                succ[b].append(tg[0])
        elif last.op == "branch":
            tg = ir_inst_bb_targets(last)
            if tg[0] >= 0 and tg[0] < nb:
                succ[b].append(tg[0])
            if tg[1] >= 0 and tg[1] < nb:
                succ[b].append(tg[1])
        elif last.op == "return":
            pass
        else:
            if b + 1 < nb:
                succ[b].append(b + 1)
        b += 1
    return succ


def gp_loop_escaping_terminator(f: IRFunc, in_body: list[int], ncur: int) -> bool:
    # Return/generator terminators inside the loop leave without reaching exitb,
    # so they would skip the sole writeback sequence.
    bi: int = 0
    while bi < ncur:
        if in_body[bi] == 1:
            insts: list[IRInst] = f.blocks[bi].insts
            if len(insts) > 0:
                op: str = insts[len(insts) - 1].op
                if ir_op_in(IR_TERMINATORS, op) == 1 and op != "jump" and op != "branch":
                    return True
        bi += 1
    return False


def gp_retarget_block(b: IRBlock, h: int, pre: int) -> int:
    n: int = 0
    ii: int = 0
    while ii < len(b.insts):
        ins: IRInst = b.insts[ii]
        if ins.op == "jump":
            if ir_inst_bb_targets(ins)[0] == h:
                ir_set_jump(ins, pre)
                n += 1
        elif ins.op == "branch":
            tg: list[int] = ir_inst_bb_targets(ins)
            t1: int = tg[0]
            t2: int = tg[1]
            ch: bool = False
            if t1 == h:
                t1 = pre
                ch = True
            if t2 == h:
                t2 = pre
                ch = True
            if ch:
                ir_set_branch(ins, ins.uses[0], t1, t2)
                n += 1
        ii += 1
    return n




# Globals referenced only inside __pa_main with no global.addr taken.
def gp_entry_private_globals(m: IRModule) -> list[int]:
    ng: int = len(m.globals)
    priv: list[int] = []
    i: int = 0
    while i < ng:
        priv.append(1)
        i += 1
    fi: int = 0
    while fi < len(m.funcs):
        f: IRFunc = m.funcs[fi]
        entry: bool = False
        if f.label == "__pa_main":
            entry = True
        bi: int = 0
        while bi < len(f.blocks):
            insts: list[IRInst] = f.blocks[bi].insts
            ii: int = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                if ins.op == "load.global" or ins.op == "store.global" or ins.op == "global.addr":
                    gi: int = ins.operands.global_id
                    if gi >= 0 and gi < ng:
                        if ins.op == "global.addr" or not entry:
                            priv[gi] = 0
                ii += 1
            bi += 1
        fi += 1
    return priv


# Globals whose address is taken anywhere in the module can be aliased by pointer stores.
def gp_addr_taken_globals(m: IRModule) -> list[int]:
    ng: int = len(m.globals)
    addr: list[int] = []
    i: int = 0
    while i < ng:
        addr.append(0)
        i += 1
    fi: int = 0
    while fi < len(m.funcs):
        f: IRFunc = m.funcs[fi]
        bi: int = 0
        while bi < len(f.blocks):
            insts: list[IRInst] = f.blocks[bi].insts
            ii: int = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                if ins.op == "global.addr":
                    gi: int = ins.operands.global_id
                    if gi >= 0 and gi < ng:
                        addr[gi] = 1
                ii += 1
            bi += 1
        fi += 1
    return addr

# Returns [promoted_globals, loops_promoted, changed].
def gp_promote_function(f: IRFunc, m: IRModule) -> list[int]:
    return gp_promote_function_ctx(f, m, gp_addr_taken_globals(m))


def gp_promote_function_ctx(f: IRFunc, m: IRModule, addr_taken: list[int]) -> list[int]:
    promoted: int = 0
    loops: int = 0
    nblk: int = len(f.blocks)
    if nblk == 0:
        return [0, 0, 0]
    if ir_func_has_handlers(f) == 1 or gp_has_eh_markers(f):
        return [0, 0, 0]
    is_entry: bool = False
    if f.label == "__pa_main":
        is_entry = True
    priv: list[int] = []
    if is_entry:
        priv = gp_entry_private_globals(m)
    nglob: int = len(m.globals)
    nb0: int = nblk
    h: int = 0
    while h < nb0:
        hb: IRBlock = f.blocks[h]
        if ir_find_sub(hb.name, "for.cond") < 0 and ir_find_sub(hb.name, "while.cond") < 0:
            h += 1
            continue
        if len(hb.insts) == 0 or hb.insts[len(hb.insts) - 1].op != "branch":
            h += 1
            continue
        tg: list[int] = ir_inst_bb_targets(hb.insts[len(hb.insts) - 1])
        body: int = tg[0]
        exitb: int = tg[1]
        if body < 0 or exitb < 0 or body >= nb0 or exitb >= nb0:
            h += 1
            continue
        reach: list[int] = gp_reachable(f)
        succ: list[list[int]] = gp_build_succ(f, reach)
        ncur: int = len(f.blocks)
        # Loop body is blocks reachable from body without passing header or exit.
        in_body: list[int] = ir_zero_list(ncur)
        us: list[int] = gp_uset_new()
        work: list[int] = [body]
        nb_body: int = 0
        while work:
            x: int = work.pop()
            if x == h or x == exitb:
                continue
            if in_body[x] == 1:
                continue
            in_body[x] = 1
            gp_uset_insert(us, x)
            nb_body += 1
            k: int = 0
            while k < len(succ[x]):
                work.append(succ[x][k])
                k += 1
        if nb_body == 0:
            h += 1
            continue
        # Empty fallthrough body block cannot be safely analyzed.
        if len(f.blocks[body].insts) == 0:
            h += 1
            continue
        back_edges: int = 0
        bi: int = 0
        while bi < ncur:
            if in_body[bi] == 1:
                k = 0
                while k < len(succ[bi]):
                    if succ[bi][k] == h:
                        back_edges += 1
                    k += 1
            bi += 1
        if back_edges != 1:
            h += 1
            continue
        exits: int = 0
        k = 0
        while k < len(succ[h]):
            if succ[h][k] == exitb:
                exits += 1
            k += 1
        bi = 0
        while bi < ncur:
            if in_body[bi] == 1:
                k = 0
                while k < len(succ[bi]):
                    if succ[bi][k] == exitb:
                        exits += 1
                    k += 1
            bi += 1
        if exits != 1:
            h += 1
            continue
        # Early returns and generator exits do not target exitb and would skip the writeback.
        if gp_loop_escaping_terminator(f, in_body, ncur):
            h += 1
            continue
        # Exit writeback runs at entry of exitb; reject any external entry into exitb.
        ok: bool = True
        bi = 0
        while bi < nb0 and ok:
            to_exit: bool = False
            k = 0
            while k < len(succ[bi]):
                if succ[bi][k] == exitb:
                    to_exit = True
                    break
                k += 1
            if to_exit:
                if bi != h and in_body[bi] == 0:
                    ok = False
            bi += 1
        if not ok:
            h += 1
            continue
        # Reject external entries directly into body blocks.
        bi = 0
        while bi < ncur and ok:
            if in_body[bi] == 0:
                bi += 1
                continue
            p: int = 0
            while p < nb0 and ok:
                k = 0
                while k < len(succ[p]):
                    if succ[p][k] == bi:
                        if p != h and in_body[p] == 0:
                            ok = False
                        break
                    k += 1
                p += 1
            bi += 1
        if not ok:
            h += 1
            continue
        ls: list[int] = gp_uset_copy(us)
        gp_uset_insert(ls, h)
        loop_order: list[int] = gp_uset_order(ls)
        grabbed: list[int] = []
        li: int = 0
        while li < len(loop_order):
            b: int = loop_order[li]
            insts: list[IRInst] = f.blocks[b].insts
            ii: int = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                if ins.op == "load.global" or ins.op == "store.global":
                    gi: int = ins.operands.global_id
                    if gi >= 0 and gi < nglob:
                        ty: str = m.globals[gi].ty
                        if gp_op_in(GP_SCALAR_TYS, ty):
                            allowed: bool = True
                            if len(addr_taken) > gi and addr_taken[gi] != 0:
                                allowed = False
                            if is_entry:
                                if len(priv) == 0 or priv[gi] == 0:
                                    allowed = False
                            if allowed and not gp_int_in(grabbed, gi):
                                grabbed.append(gi)
                ii += 1
            li += 1
        if not grabbed:
            h += 1
            continue
        # Non-entry functions must have call- and raise-free loop bodies so unwinding
        # cannot skip the exit writeback.
        if not is_entry:
            has_call: bool = False
            li = 0
            while li < len(loop_order) and not has_call:
                b = loop_order[li]
                ii = 0
                while ii < len(f.blocks[b].insts):
                    if gp_op_in(GP_CALL_OPS, f.blocks[b].insts[ii].op):
                        has_call = True
                        break
                    ii += 1
                li += 1
            if has_call:
                h += 1
                continue
            has_raise: bool = False
            li = 0
            while li < len(loop_order) and not has_raise:
                b = loop_order[li]
                ii = 0
                while ii < len(f.blocks[b].insts):
                    if gp_may_raise(f.blocks[b].insts[ii]):
                        has_raise = True
                        break
                    ii += 1
                li += 1
            if has_raise:
                h += 1
                continue
        # Slot type must match the global type (e.g. float stays in float registers).
        g2s: list[int] = []
        gk: int = 0
        while gk < len(grabbed):
            gi = grabbed[gk]
            ty = m.globals[gi].ty
            if ty == "":
                ty = "int"
            slot: int = len(f.slot_tys)
            f.slot_tys.append(ty)
            g2s.append(gi)
            g2s.append(slot)
            gk += 1
        # Dedicated preheader avoids overwriting promoted slots on every loop iteration.
        pro: list[IRInst] = []
        vb: int = ir_func_vreg_count(f)
        gk = 0
        j: int = 0
        while gk < len(g2s):
            gi = g2s[gk]
            slot = g2s[gk + 1]
            ty = f.slot_tys[slot]
            dst: int = vb + j
            pro.append(ir_make("load.global", dst, ty, [], gi, 0))
            pro.append(ir_make("store.slot", -1, "", [dst], slot, 0))
            gk += 2
            j += 1
        pro.append(ir_make("jump", -1, "", [], h, 0))
        pre_idx: int = len(f.blocks)
        f.blocks.append(IRBlock(pre_idx, "gpre", pro))
        k = 0
        while k < len(f.blocks):
            if k != pre_idx and in_body[k] == 0:
                gp_retarget_block(f.blocks[k], h, pre_idx)
            k += 1
        li = 0
        while li < len(loop_order):
            b = loop_order[li]
            insts = f.blocks[b].insts
            ii = 0
            while ii < len(insts):
                ins = insts[ii]
                if ins.op == "load.global" or ins.op == "store.global":
                    gi = ins.operands.global_id
                    slot = -1
                    gk = 0
                    while gk < len(g2s):
                        if g2s[gk] == gi:
                            slot = g2s[gk + 1]
                            break
                        gk += 2
                    if slot >= 0:
                        if ins.op == "store.global" and not ins.uses:
                            raise ValueError("gpromote: store.global without value")
                        ins.op = "load.slot" if ins.op == "load.global" else "store.slot"
                        ins.operands.global_id = -1
                        ins.operands.slot = slot
                        ir_inst_rebuild(ins)
                ii += 1
            li += 1
        epi: list[IRInst] = []
        vb2: int = ir_func_vreg_count(f)
        gk = 0
        j = 0
        while gk < len(g2s):
            gi = g2s[gk]
            slot = g2s[gk + 1]
            ty = f.slot_tys[slot]
            dst = vb2 + j
            epi.append(ir_make("load.slot", dst, ty, [], slot, 0))
            epi.append(ir_make("store.global", -1, "", [dst], gi, 0))
            gk += 2
            j += 1
        old: list[IRInst] = f.blocks[exitb].insts
        merged: list[IRInst] = []
        gk = 0
        while gk < len(epi):
            merged.append(epi[gk])
            gk += 1
        gk = 0
        while gk < len(old):
            merged.append(old[gk])
            gk += 1
        f.blocks[exitb].insts = merged
        promoted += len(grabbed)
        loops += 1
        h += 1
    if loops > 0:
        return [promoted, loops, 1]
    return [promoted, loops, 0]


def opt_pass_gpromote(m: IRModule) -> list[int]:
    """Promote loop-invariant global accesses into local slots across ``m``.

    Mutates ``m`` in place and updates ``m.stats.gpromote``. Returns
    ``[promoted, loops, 0, changed_funcs]``. Does not introduce RC operations.
    """
    promoted: int = 0
    loops: int = 0
    changed_funcs: int = 0
    addr_taken: list[int] = gp_addr_taken_globals(m)
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = gp_promote_function_ctx(m.funcs[fi], m, addr_taken)
        promoted += r[0]
        loops += r[1]
        if r[2] == 1:
            changed_funcs += 1
        fi += 1
    m.stats.gpromote[0] += promoted
    m.stats.gpromote[1] += loops
    m.stats.gpromote[2] += changed_funcs
    return [promoted, loops, 0, changed_funcs]


def opt_gpromote_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_gpromote(m)
    return ir_emit_text(m)


def opt_gpromote_report(stats: OptStats) -> str:
    return ("opt=gpromote promoted=" + str(stats.gpromote[0]) + " loops=" +
            str(stats.gpromote[1]) + " changed_funcs=" + str(stats.gpromote[2]))
