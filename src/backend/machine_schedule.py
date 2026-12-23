# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_machine_schedule.py —— x86_64 SysV / Win64 有界局部整数 ALU 调度。
# 顺序契约：asm_emit_fixed.py → asm_machine_schedule.py → asm_analysis.py。
# 仅在结构化机器行上重排纯整数 ALU/立即数；不解析已发射汇编，不跨屏障，
# 只在 O2/O3 SysV/Win64 linear_ra、非 EH/生成器、非循环块上生效。
# ── R43-SPLIT-HEADER 结束 ──

MSCHED_WINDOW: int = 24
MSCHED_ALU_OPS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and", "bin.or", "bin.xor"]
MSCHED_BLOCK_OPS: list[str] = ["load.slot", "const.int", "mov",
                                "branch", "jump", "return"]


def msched_node_ok(f: Func, mi: MachineInst) -> bool:
    if mi.dst < 0 or mi.dst >= f.nv or f.def_count[mi.dst] != 1:
        return False
    if mi.typ != "int" and mi.typ != "bool":
        return False
    if mi.opcode == "imm":
        return mi.source.op == "const.int" and len(mi.reads) == 0
    if mi.opcode == "load.slot":
        if mi.source.op != "load.slot" or mi.slot < 0 or mi.slot >= len(f.slot_ty):
            return False
        st: str = f.slot_ty[mi.slot]
        return len(mi.reads) == 0 and (st == "int" or st == "bool")
    if mi.opcode != "alu" or mi.source.op not in MSCHED_ALU_OPS or len(mi.reads) != 2:
        return False
    for u in mi.reads:
        if u < 0 or u >= f.nv:
            return False
        if f.vtypes[u] != "int" and f.vtypes[u] != "bool":
            return False
    return True


def msched_block_ok(f: Func, rows: list[MachineInst]) -> bool:
    for mi in rows:
        op: str = mi.source.op
        if op in ("eh.begin", "eh.end", "eh.landing.pad", "setjmp"):
            return False
        if op.startswith("gen."):
            return False
        if op == "const.int":
            if mi.typ != "int" and mi.typ != "bool":
                return False
            continue
        if op in ("load.slot", "store.slot"):
            if mi.typ != "int" and mi.typ != "bool":
                return False
            if op == "store.slot":
                return False
            if mi.slot < 0 or mi.slot >= len(f.slot_ty):
                return False
            st: str = f.slot_ty[mi.slot]
            if st != "int" and st != "bool":
                return False
            continue
        if op == "mov":
            if mi.typ != "int" and mi.typ != "bool":
                return False
            continue
        if op in ("branch", "jump", "return"):
            continue
        if op in MSCHED_ALU_OPS:
            if mi.typ != "int" and mi.typ != "bool":
                return False
            continue
        if op == "bin.mod":
            if mi.typ != "int" and mi.typ != "bool":
                return False
            continue
        if op.startswith("cmp."):
            for u in mi.reads:
                if u < 0 or u >= f.nv:
                    return False
                if f.vtypes[u] != "int" and f.vtypes[u] != "bool":
                    return False
            continue
        return False
    return True


def msched_has_run(f: Func) -> int:
    for rows in f.machine.blocks:
        run: int = 0
        last_line: int = -1
        last_origin: int = -2
        for mi in rows:
            same: int = 1
            if run > 0 and (mi.source.line != last_line or mi.source.origin != last_origin):
                same = 0
            if msched_node_ok(f, mi) and same == 1:
                run += 1
                if run >= 2:
                    return 1
            else:
                if msched_node_ok(f, mi):
                    run = 1
                else:
                    run = 0
            last_line = mi.source.line
            last_origin = mi.source.origin
    return 0


def msched_add_edge(succ: list[list[int]], pred: list[list[int]], i: int, j: int) -> None:
    for x in succ[i]:
        if x == j:
            return
    succ[i].append(j)
    pred[j].append(i)


def msched_cost(order: list[int], pred: list[list[int]], lat: list[int]) -> int:
    n: int = len(order)
    comp: list[int] = [0] * n
    total: int = 0
    cycle: int = 0
    for idx in order:
        start: int = cycle
        for p in pred[idx]:
            if comp[p] > start:
                start = comp[p]
        comp[idx] = start + lat[idx]
        total += comp[idx]
        cycle = start + 1
    return total


def msched_pressure(order: list[int], reads: list[list[int]], dsts: list[int]) -> list[int]:
    vals: list[int] = []
    for i in range(len(order)):
        idx: int = order[i]
        d: int = dsts[idx]
        found: int = 0
        for v in vals:
            if v == d:
                found = 1
        if found == 0:
            vals.append(d)
        for v in reads[idx]:
            found = 0
            for w in vals:
                if w == v:
                    found = 1
            if found == 0:
                vals.append(v)
    max_live: int = 0
    sum_live: int = 0
    p: int = 0
    while p < len(order):
        live: int = 0
        for v in vals:
            dpos: int = -1
            last: int = -1
            k: int = 0
            while k < len(order):
                idx = order[k]
                if dsts[idx] == v:
                    dpos = k
                for u in reads[idx]:
                    if u == v and k > last:
                        last = k
                k += 1
            if dpos >= 0:
                if dpos <= p and (last < 0 or last > p):
                    live += 1
            elif last >= p:
                live += 1
        if live > max_live:
            max_live = live
        sum_live += live
        p += 1
    return [max_live, sum_live]


def msched_schedule_window(f: Func, rows: list[MachineInst], srcs: list[Inst],
                          start: int, n: int) -> int:
    reads: list[list[int]] = []
    dsts: list[int] = []
    lat: list[int] = []
    k: int = 0
    while k < n:
        mi: MachineInst = rows[start + k]
        reads.append(mi.reads[:])
        dsts.append(mi.dst)
        if mi.source.op == "bin.mul":
            lat.append(3)
        elif mi.source.op == "load.slot":
            lat.append(4)
        else:
            lat.append(1)
        k += 1
    succ: list[list[int]] = []
    pred: list[list[int]] = []
    k = 0
    while k < n:
        succ.append([])
        pred.append([])
        k += 1
    def_idx: dict[int, int] = {}
    k = 0
    while k < n:
        d: int = dsts[k]
        if d in def_idx:
            return 0
        def_idx[d] = k
        k += 1
    k = 0
    while k < n:
        for v in reads[k]:
            if v in def_idx:
                j: int = def_idx[v]
                if j == k:
                    return 0
                if j < k:
                    msched_add_edge(succ, pred, j, k)
                else:
                    msched_add_edge(succ, pred, k, j)
        k += 1
    height: list[int] = [0] * n
    k = n - 1
    while k >= 0:
        best: int = 0
        for j in succ[k]:
            if height[j] > best:
                best = height[j]
        height[k] = best + lat[k]
        k -= 1
    indeg: list[int] = [0] * n
    k = 0
    while k < n:
        for j in succ[k]:
            indeg[j] += 1
        k += 1
    ready: list[int] = []
    k = 0
    while k < n:
        if indeg[k] == 0:
            ready.append(k)
        k += 1
    order: list[int] = []
    while len(order) < n:
        pick: int = 0
        best: int = -1
        k = 0
        while k < len(ready):
            node: int = ready[k]
            if height[node] > best:
                best = height[node]
                pick = k
            k += 1
        node = ready[pick]
        ready.pop(pick)
        order.append(node)
        for j in succ[node]:
            indeg[j] -= 1
            if indeg[j] == 0:
                ready.append(j)
    changed: int = 0
    k = 0
    while k < n:
        if order[k] != k:
            changed = 1
        k += 1
    if changed == 0:
        return 0
    orig: list[int] = []
    k = 0
    while k < n:
        orig.append(k)
        k += 1
    old_cost: int = msched_cost(orig, pred, lat)
    new_cost: int = msched_cost(order, pred, lat)
    if new_cost >= old_cost:
        return 0
    old_p: list[int] = msched_pressure(orig, reads, dsts)
    new_p: list[int] = msched_pressure(order, reads, dsts)
    if new_p[0] > old_p[0] or new_p[1] > old_p[1]:
        return 0
    new_rows: list[MachineInst] = []
    new_srcs: list[Inst] = []
    for idx in order:
        new_rows.append(rows[start + idx])
        new_srcs.append(srcs[start + idx])
    k = 0
    while k < n:
        rows[start + k] = new_rows[k]
        srcs[start + k] = new_srcs[k]
        k += 1
    return 1


def machine_schedule(m: Module, f: Func) -> int:
    if f.plan.opt2 != 1 or (f.plan.target != "x86_64-sysv" and f.plan.target != "x86_64-win64"):
        return 0
    if f.plan.linear_ra != 1 or f.is_gen != 0 or f.is_gen_wrapper != 0:
        return 0
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    if hf != 0:
        return 0
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op in ("eh.begin", "eh.end", "eh.landing.pad", "setjmp") or ins.op.startswith("gen."):
                return 0
    if msched_has_run(f) == 0:
        return 0
    depth: list[int] = block_loop_depth(f)
    changed: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        rows: list[MachineInst] = f.machine.blocks[bi]
        srcs: list[Inst] = f.blocks[bi].insts
        if depth[bi] == 0 and len(rows) == len(srcs) and msched_block_ok(f, rows):
            i: int = 0
            while i < len(rows):
                if not msched_node_ok(f, rows[i]):
                    i += 1
                    continue
                rs: int = i
                dbg_line: int = rows[rs].source.line
                dbg_origin: int = rows[rs].source.origin
                while (i < len(rows) and msched_node_ok(f, rows[i]) and
                       rows[i].source.line == dbg_line and rows[i].source.origin == dbg_origin):
                    i += 1
                re: int = i
                if re < len(rows) and rows[re].opcode == "store.slot":
                    re -= 1
                if re < len(rows) and rows[re].opcode == "branch":
                    continue
                if re - rs < 2:
                    continue
                ws: int = rs
                while ws < re:
                    wn: int = re - ws
                    if wn > MSCHED_WINDOW:
                        wn = MSCHED_WINDOW
                    if wn >= 2:
                        changed += msched_schedule_window(f, rows, srcs, ws, wn)
                    ws += wn
        bi += 1
    return changed
