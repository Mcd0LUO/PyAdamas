# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2_fpwin.py —— P34 浮点窗口的安全双 lane packed 更新。
# 顺序契约：asm_o2_idx.py → asm_o2_fpwin.py → asm_o2_append.py（被 o2_idx.fp_try_window 运行时调用）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译。
# ── R43-SPLIT-HEADER 结束 ──
#
# P34：仅在已有 fp_try_window 已经验证过的 list[float] 窗口内，把连续的
# `target = target ± component * shared_scalar...` 相邻元素更新配对成 SSE2
# 双 lane packed 运算。每个 lane 的乘/加顺序与原标量 IR 完全相同，不做 FMA、
# 不重结合、不改 NaN/正负零/舍入语义；只配对同一窗口内已经由 fp_try_window
# 证明为同一 list、同一坐标系统、同一非负索引范围且写读地址不相交的更新。
# 若任一地址可能相交或需要额外 base 下界，则在既有 guard 上加下界检查；
# guard 失败仍走原标量 fallback。

class FpUpd:
    def __init__(self) -> None:
        self.ok: int = 0
        self.op: str = ""
        self.tkind: int = -1
        self.toff: int = 0
        self.nfac: int = 0
        self.fkind: list[int] = []
        self.fslot: list[int] = []
        self.fak: list[int] = []
        self.fao: list[int] = []
        self.fvreg: list[int] = []


# Version consecutive list updates or projections into float locals. The
# original instructions follow the guards. No calls, mixed writes or escaping
# temporaries except a single explicitly materialized scaled index.
def fp_window_end(ins: list[Inst], start: int) -> int:
    local: bool = False
    end: int = start
    stores: int = 0
    i: int = start
    while i < len(ins) and i < start + 128:
        op: str = ins[i].op
        if op == "index.set":
            if local:
                break
            end = i + 1
            stores += 1
        elif op == "store.slot":
            if stores > 0 and not local:
                break
            local = True
            end = i + 1
            stores += 1
        elif local and op == "load.slot" and ins[i].typ == "float":
            break
        elif op not in ["const.int", "load.slot", "index.get", "bin.add", "bin.sub", "bin.mul"]:
            break
        i += 1
    if stores < 2:
        return start
    return end


def fpwin_defs(ins: list[Inst], start: int, end: int) -> dict[int, int]:
    d: dict[int, int] = {}
    i: int = start
    while i < end:
        v: int = ins[i].dst
        if v >= 0:
            d[v] = i
        i += 1
    return d


def fpwin_index_desc(f: Func, ins: list[Inst], defs: dict[int, int], rel_base: int,
                     v: int) -> tuple[int, int]:
    if v < 0:
        return (-1, 0)
    if rel_base >= 0 and v == rel_base:
        return (1, 0)
    di: int = defs.get(v, -1)
    if di >= 0:
        x: Inst = ins[di]
        if x.op == "const.int":
            if v < len(f.vtypes) and f.vtypes[v] == "int" and f.cdef_val[v] >= 0:
                return (0, f.cdef_val[v])
            return (-1, 0)
        if x.op == "bin.add" and x.typ == "int" and len(x.uses) >= 2:
            if rel_base >= 0 and x.uses[0] == rel_base:
                c: int = x.uses[1]
                if c >= 0 and c < len(f.vtypes) and f.vtypes[c] == "int" and f.cdef_val[c] >= 0:
                    return (1, f.cdef_val[c])
            return (-1, 0)
        return (-1, 0)
    if v < len(f.vtypes) and f.vtypes[v] == "int" and f.cdef_val[v] >= 0:
        return (0, f.cdef_val[v])
    return (-1, 0)


def fpwin_list_vreg(f: Func, ins: list[Inst], defs: dict[int, int], obj: int,
                    lv: int) -> int:
    ld: int = defs.get(lv, -1)
    if ld < 0:
        return 0
    x: Inst = ins[ld]
    if x.op != "load.slot" or x.sidx != obj or x.typ != "list[float]":
        return 0
    return 1


def fpwin_factors(f: Func, st: EmitState, ins: list[Inst], defs: dict[int, int],
                  rel_base: int, obj: int, v: int, kinds: list[int], slots: list[int],
                  ak: list[int], ao: list[int], fv: list[int]) -> int:
    di: int = defs.get(v, -1)
    if di < 0:
        if v < 0 or v >= len(f.vtypes) or f.vtypes[v] != "float":
            return 0
        loc: str = src_mop(f, st, v)
        if not is_mem(loc):
            if not fpslot_is_xmm(loc) or loc == "%xmm0" or loc == "%xmm1" or loc == "%xmm2":
                return 0
        if not is_mem(loc) and loc != vreg_mop(f, v):
            return 0
        kinds.append(3)
        slots.append(-1)
        ak.append(-1)
        ao.append(0)
        fv.append(v)
        return 1
    x: Inst = ins[di]
    if x.op == "bin.mul" and x.typ == "float" and len(x.uses) == 2:
        if fpwin_factors(f, st, ins, defs, rel_base, obj, x.uses[0], kinds, slots, ak, ao, fv) == 0:
            return 0
        # Only a left-associated chain may be flattened: emission evaluates
        # factors left-to-right, so a*(b*c) must not become (a*b)*c.
        rd: int = defs.get(x.uses[1], -1)
        if rd >= 0 and ins[rd].op == "bin.mul" and ins[rd].typ == "float":
            return 0
        if fpwin_factors(f, st, ins, defs, rel_base, obj, x.uses[1], kinds, slots, ak, ao, fv) == 0:
            return 0
        return 1
    if x.op == "load.slot" and x.typ == "float":
        if x.sidx < 0 or x.sidx >= f.n_named:
            return 0
        loc0: str = slot_mop(f, x.sidx)
        if not is_mem(loc0):
            if not fpslot_is_xmm(loc0) or loc0 == "%xmm0" or loc0 == "%xmm1" or loc0 == "%xmm2":
                return 0
        kinds.append(0)
        slots.append(x.sidx)
        ak.append(-1)
        ao.append(0)
        fv.append(-1)
        return 1
    if x.op == "index.get" and x.typ == "float" and len(x.uses) >= 2:
        if fpwin_list_vreg(f, ins, defs, obj, x.uses[0]) == 0:
            return 0
        d: tuple[int, int] = fpwin_index_desc(f, ins, defs, rel_base, x.uses[1])
        if d[0] < 0:
            return 0
        kinds.append(1)
        slots.append(-1)
        ak.append(d[0])
        ao.append(d[1])
        fv.append(-1)
        return 1
    return 0


def fpwin_parse_update(f: Func, st: EmitState, ins: list[Inst], defs: dict[int, int],
                       rel_base: int, obj: int, seg_s: int, seg_e: int) -> FpUpd:
    u: FpUpd = FpUpd()
    if seg_e <= seg_s:
        return u
    i: int = seg_s
    while i < seg_e:
        op: str = ins[i].op
        if (op != "load.slot" and op != "const.int" and op != "index.get" and
                op != "index.set" and op != "bin.mul" and op != "bin.add" and
                op != "bin.sub"):
            return u
        i += 1
    last: Inst = ins[seg_e - 1]
    if last.op != "index.set" or len(last.uses) < 3:
        return u
    lv: int = last.uses[0]
    if fpwin_list_vreg(f, ins, defs, obj, lv) == 0:
        return u
    td: tuple[int, int] = fpwin_index_desc(f, ins, defs, rel_base, last.uses[1])
    if td[0] < 0:
        return u
    val: int = last.uses[2]
    vd: int = defs.get(val, -1)
    if vd < seg_s or vd >= seg_e:
        return u
    vx: Inst = ins[vd]
    if (vx.op != "bin.add" and vx.op != "bin.sub") or vx.typ != "float" or len(vx.uses) < 2:
        return u
    tl: int = vx.uses[0]
    prod: int = vx.uses[1]
    tld: int = defs.get(tl, -1)
    if tld < seg_s or tld >= seg_e:
        return u
    tx: Inst = ins[tld]
    if tx.op != "index.get" or tx.typ != "float" or len(tx.uses) < 2:
        return u
    if fpwin_list_vreg(f, ins, defs, obj, tx.uses[0]) == 0:
        return u
    tdl: tuple[int, int] = fpwin_index_desc(f, ins, defs, rel_base, tx.uses[1])
    if tdl[0] != td[0] or tdl[1] != td[1]:
        return u
    kinds: list[int] = []
    slots: list[int] = []
    ak: list[int] = []
    ao: list[int] = []
    fv: list[int] = []
    if fpwin_factors(f, st, ins, defs, rel_base, obj, prod, kinds, slots, ak, ao, fv) == 0:
        return u
    if len(kinds) == 0:
        return u
    u.ok = 1
    u.op = vx.op
    u.tkind = td[0]
    u.toff = td[1]
    u.nfac = len(kinds)
    u.fkind = kinds
    u.fslot = slots
    u.fak = ak
    u.fao = ao
    u.fvreg = fv
    return u


def fpwin_alias_pair(k1: int, o1: int, k2: int, o2: int) -> int:
    if k1 < 0 or k2 < 0:
        return -1
    if k1 == k2:
        if o1 == o2:
            return -1
        return 0
    if k1 == 0:
        if o1 >= o2:
            return o1 - o2 + 1
        return 0
    if o2 >= o1:
        return o2 - o1 + 1
    return 0


def fpwin_alias_req(updates: list[FpUpd]) -> int:
    req: int = 0
    ui: int = 0
    while ui < len(updates):
        j: int = ui + 1
        while j < len(updates):
            r: int = fpwin_alias_pair(updates[ui].tkind, updates[ui].toff,
                                      updates[j].tkind, updates[j].toff)
            if r < 0:
                return -1
            if r > req:
                req = r
            j += 1
        j = 0
        while j < len(updates):
            fi: int = 0
            while fi < updates[j].nfac:
                if updates[j].fkind[fi] == 1:
                    r = fpwin_alias_pair(updates[ui].tkind, updates[ui].toff,
                                         updates[j].fak[fi], updates[j].fao[fi])
                    if r < 0:
                        return -1
                    if r > req:
                        req = r
                fi += 1
            j += 1
        ui += 1
    return req


def fpwin_addr(kind: int, off: int) -> str:
    if kind == 0:
        return str(8 * off) + "(%rdx)"
    return str(8 * off) + "(%rcx)"


def fpwin_factor_loc(f: Func, st: EmitState, u: FpUpd, fi: int) -> str:
    k: int = u.fkind[fi]
    if k == 0:
        return slot_mop(f, u.fslot[fi])
    if k == 1:
        return fpwin_addr(u.fak[fi], u.fao[fi])
    return src_mop(f, st, u.fvreg[fi])


def fpwin_shared(u0: FpUpd, u1: FpUpd, fi: int) -> int:
    k: int = u0.fkind[fi]
    if k != u1.fkind[fi]:
        return 0
    if k == 0:
        return 1 if u0.fslot[fi] == u1.fslot[fi] else 0
    if k == 1:
        if u0.fak[fi] == u1.fak[fi] and u0.fao[fi] == u1.fao[fi]:
            return 1
        return 0
    if u0.fvreg[fi] == u1.fvreg[fi]:
        return 1
    return 0


def fpwin_pair_ok(f: Func, st: EmitState, u0: FpUpd, u1: FpUpd) -> int:
    if u0.op != u1.op or u0.tkind != u1.tkind or u1.toff != u0.toff + 1:
        return 0
    if u0.nfac != u1.nfac or u0.nfac == 0:
        return 0
    fi: int = 0
    while fi < u0.nfac:
        if fpwin_shared(u0, u1, fi) == 0:
            k0: int = u0.fkind[fi]
            k1: int = u1.fkind[fi]
            if k0 != k1:
                return 0
            if k0 == 3:
                l0: str = src_mop(f, st, u0.fvreg[fi])
                l1: str = src_mop(f, st, u1.fvreg[fi])
                if l0 == l1:
                    return 0
                if fpslot_is_xmm(l0) and fpslot_is_xmm(l1):
                    pass
                elif is_mem(l0) and is_mem(l1):
                    pass
                else:
                    return 0
            elif k0 == 0:
                l0: str = slot_mop(f, u0.fslot[fi])
                l1: str = slot_mop(f, u1.fslot[fi])
                if l0 == l1:
                    return 0
                if fpslot_is_xmm(l0) and fpslot_is_xmm(l1):
                    pass
                elif is_mem(l0) and is_mem(l1):
                    pass
                else:
                    return 0
            elif k0 == 1:
                if u0.fak[fi] != u1.fak[fi] or u1.fao[fi] != u0.fao[fi] + 1:
                    return 0
            else:
                return 0
        fi += 1
    return 1


def fpwin_factor_pair(f: Func, st: EmitState, u0: FpUpd, u1: FpUpd, fi: int,
                      reg: str, code: list[str]) -> int:
    k: int = u0.fkind[fi]
    if fpwin_shared(u0, u1, fi) != 0:
        loc: str = fpwin_factor_loc(f, st, u0, fi)
        if fpslot_is_xmm(loc):
            code.append("\tmovapd " + loc + ", " + reg)
        else:
            code.append("\tmovsd " + loc + ", " + reg)
        code.append("\tunpcklpd " + reg + ", " + reg)
        return 1
    if k == 0:
        l0: str = slot_mop(f, u0.fslot[fi])
        l1: str = slot_mop(f, u1.fslot[fi])
        if fpslot_is_xmm(l0) and fpslot_is_xmm(l1):
            code.append("\tmovapd " + l0 + ", " + reg)
            code.append("\tunpcklpd " + l1 + ", " + reg)
            return 1
        if is_mem(l0) and is_mem(l1):
            code.append("\tmovsd " + l0 + ", " + reg)
            code.append("\tmovhpd " + l1 + ", " + reg)
            return 1
        return 0
    if k == 1:
        addr: str = fpwin_addr(u0.fak[fi], u0.fao[fi])
        code.append("\tmovupd " + addr + ", " + reg)
        return 1
    if k == 3:
        l0: str = src_mop(f, st, u0.fvreg[fi])
        l1: str = src_mop(f, st, u1.fvreg[fi])
        if fpslot_is_xmm(l0) and fpslot_is_xmm(l1):
            code.append("\tmovapd " + l0 + ", " + reg)
            code.append("\tunpcklpd " + l1 + ", " + reg)
            return 1
        if is_mem(l0) and is_mem(l1):
            code.append("\tmovsd " + l0 + ", " + reg)
            code.append("\tmovhpd " + l1 + ", " + reg)
            return 1
        return 0
    return 0


def fpwin_emit_scalar(f: Func, st: EmitState, u: FpUpd, code: list[str]) -> int:
    if u.nfac == 0:
        return 0
    target: str = fpwin_addr(u.tkind, u.toff)
    code.append("\tmovsd " + target + ", %xmm0")
    loc: str = fpwin_factor_loc(f, st, u, 0)
    if fpslot_is_xmm(loc):
        code.append("\tmovapd " + loc + ", %xmm1")
    else:
        code.append("\tmovsd " + loc + ", %xmm1")
    fi: int = 1
    while fi < u.nfac:
        loc = fpwin_factor_loc(f, st, u, fi)
        code.append("\tmulsd " + loc + ", %xmm1")
        fi += 1
    op: str = "subsd" if u.op == "bin.sub" else "addsd"
    code.append("\t" + op + " %xmm1, %xmm0")
    code.append("\tmovsd %xmm0, " + target)
    return 1


def fpwin_emit_pair(f: Func, st: EmitState, u0: FpUpd, u1: FpUpd,
                    code: list[str]) -> int:
    target: str = fpwin_addr(u0.tkind, u0.toff)
    code.append("\tmovupd " + target + ", %xmm0")
    fi: int = 0
    while fi < u0.nfac:
        reg: str = "%xmm1" if fi == 0 else "%xmm2"
        if fpwin_factor_pair(f, st, u0, u1, fi, reg, code) == 0:
            return 0
        if fi > 0:
            code.append("\tmulpd %xmm2, %xmm1")
        fi += 1
    op: str = "subpd" if u0.op == "bin.sub" else "addpd"
    code.append("\t" + op + " %xmm1, %xmm0")
    code.append("\tmovupd %xmm0, " + target)
    return 1


def fp_pack_window(f: Func, st: EmitState, ins: list[Inst], start: int, end: int,
                   obj: int, base: int, scaled: int) -> tuple[list[str], int]:
    if end <= start or ins[end - 1].op != "index.set":
        return ([], 0)
    rel_base: int = scaled if scaled >= 0 else base
    defs: dict[int, int] = fpwin_defs(ins, start, end)
    updates: list[FpUpd] = []
    prev: int = start
    i: int = start
    while i < end:
        if ins[i].op == "store.slot":
            return ([], 0)
        if ins[i].op == "index.set":
            u: FpUpd = fpwin_parse_update(f, st, ins, defs, rel_base, obj, prev, i + 1)
            if u.ok == 0:
                return ([], 0)
            updates.append(u)
            prev = i + 1
        i += 1
    if prev != end or len(updates) < 2:
        return ([], 0)
    req: int = fpwin_alias_req(updates)
    if req < 0:
        return ([], 0)
    code: list[str] = []
    pairs: int = 0
    ui: int = 0
    while ui < len(updates):
        if ui + 1 < len(updates) and fpwin_pair_ok(f, st, updates[ui], updates[ui + 1]) != 0:
            trial: list[str] = []
            if fpwin_emit_pair(f, st, updates[ui], updates[ui + 1], trial) != 0:
                j: int = 0
                while j < len(trial):
                    code.append(trial[j])
                    j += 1
                pairs += 1
                ui += 2
                continue
        if fpwin_emit_scalar(f, st, updates[ui], code) == 0:
            return ([], 0)
        ui += 1
    if pairs == 0:
        return ([], 0)
    return (code, req)
