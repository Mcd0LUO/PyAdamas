# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
#
# Pair adjacent list[float] updates within a verified fp_try_window into SSE2
# 2-lane packed ops without FMA or reassociation (preserving NaN, signed zero, and rounding).
# Requires same list, coordinate system, non-negative index range, and disjoint accesses;
# adds lower-bound checks to the guard when needed, falling back to scalar code on failure.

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
    if st.vect_dbg != 0:
        st.fpwin_hits += 1
        st.fpwin_pairs += pairs
    return (code, req)


def esc4_shift_rsp(op: str, delta: int) -> str:
    if len(op) > 6 and op.endswith("(%rsp)"):
        pre: str = op[0:len(op) - 6]
        if pre == "":
            return str(delta) + "(%rsp)"
        return str(int(pre) + delta) + "(%rsp)"
    return op


def esc4_saved_op(op: str, delta: int) -> str:
    # xmm4..xmm9 are saved at 0..80(%rsp) during the row batch.
    if op == "%xmm4":
        return "0(%rsp)"
    if op == "%xmm5":
        return "16(%rsp)"
    if op == "%xmm6":
        return "32(%rsp)"
    if op == "%xmm7":
        return "48(%rsp)"
    if op == "%xmm8":
        return "64(%rsp)"
    if op == "%xmm9":
        return "80(%rsp)"
    return esc4_shift_rsp(op, delta)


def esc4_def_in(b: Block, v: int) -> int:
    i: int = 0
    while i < len(b.insts):
        if b.insts[i].dst == v:
            return i
        i += 1
    return -1


def esc4_inv_op(f: Func, v: int, region: list[int], is_fp: int) -> str:
    if v < 0 or v >= f.nv:
        return ""
    if f.def_count[v] == 1:
        db: int = f.def_block[v]
        if db in region:
            return ""
        dp: int = f.def_pos[v]
        if db >= 0 and db < len(f.blocks):
            pos: int = dp
            k: int = 0
            while k < db:
                pos -= len(f.blocks[k].insts)
                k += 1
            if pos >= 0 and pos < len(f.blocks[db].insts):
                di: Inst = f.blocks[db].insts[pos]
                if is_fp == 0 and di.op == "const.int":
                    if di.ival >= -2147483648 and di.ival <= 2147483647:
                        return "$" + str(di.ival)
                    return ""
                if di.op == "load.slot" and di.sidx >= 0 and di.sidx < f.n_named:
                    sm: str = slot_mop(f, di.sidx)
                    if sm != "" and sm not in ("%rax", "%rcx", "%rdx", "%r8", "%r9", "%r10", "%r11", "%xmm0", "%xmm1", "%xmm2", "%xmm3"):
                        return sm
                    return ""
    if f.def_block[v] in region:
        return ""
    op: str = vreg_mop(f, v)
    if op == "" or op in ("%rax", "%rcx", "%rdx", "%r8", "%r9", "%r10", "%r11", "%xmm0", "%xmm1", "%xmm2", "%xmm3"):
        return ""
    return op


def esc4_gpr_ok(op: str) -> bool:
    return op != "" and op not in ("%rax", "%rcx", "%rdx", "%r8", "%r9", "%r10", "%r11")


def o2_escape4_try(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> int:
    # 4-lane AVX2 complex escape-time row batch (Win64 & SysV):
    #   while x < w:
    #     cr = scale * float(x) / w_f - bias; zr = 0; zi = 0; it = 0
    #     while it < max_iter and zr*zr + zi*zi <= bound:
    #       nzr = zr*zr - zi*zi + cr; nzi = 2*zr*zi + ci; zr = nzr; zi = nzi; it += 1
    #     count += (it == max_iter); hsh = hsh * mul_c + it; x += 1
    if m.plan.opt2 != 1 or f.is_gen != 0 or f.is_gen_wrapper != 0:
        return 0
    if m.tags_on == 1 or m.types.tagged == 1:
        return 0
    if f.idx >= 0 and f.idx < len(m.handler_flags) and m.handler_flags[f.idx] != 0:
        return 0
    # Match init block b: ends with jump inner_hdr.
    b_ins: list[Inst] = b.insts
    if len(b_ins) < 8 or len(b_ins) > 16 or b_ins[len(b_ins) - 1].op != "jump":
        return 0
    inner_hdr: int = b_ins[len(b_ins) - 1].tgt
    if inner_hdr < 0 or inner_hdr >= len(f.blocks) or inner_hdr == bi:
        return 0
    ih_ins: list[Inst] = f.blocks[inner_hdr].insts
    if len(ih_ins) != 3 or ih_ins[0].op != "load.slot" or ih_ins[1].op != "cmp.lt" or ih_ins[2].op != "branch":
        return 0
    it_slot: int = ih_ins[0].sidx
    if it_slot < 0 or it_slot >= f.n_named or f.slot_ty[it_slot] != "int":
        return 0
    if len(ih_ins[1].uses) != 2 or ih_ins[1].uses[0] != ih_ins[0].dst:
        return 0
    if len(ih_ins[2].uses) != 1 or ih_ins[2].uses[0] != ih_ins[1].dst:
        return 0
    check_bi: int = ih_ins[2].tgt
    fin_bi: int = ih_ins[2].tgt2
    if check_bi < 0 or fin_bi < 0 or check_bi >= len(f.blocks) or fin_bi >= len(f.blocks):
        return 0
    chk_ins: list[Inst] = f.blocks[check_bi].insts
    if len(chk_ins) != 9 or chk_ins[8].op != "branch" or chk_ins[8].tgt2 != fin_bi:
        return 0
    step_bi: int = chk_ins[8].tgt
    if step_bi < 0 or step_bi >= len(f.blocks):
        return 0
    fin_ins: list[Inst] = f.blocks[fin_bi].insts
    if len(fin_ins) < 10 or len(fin_ins) > 16 or fin_ins[len(fin_ins) - 1].op != "jump":
        return 0
    outer_hdr: int = fin_ins[len(fin_ins) - 1].tgt
    if outer_hdr < 0 or outer_hdr >= len(f.blocks):
        return 0
    oh_ins: list[Inst] = f.blocks[outer_hdr].insts
    if len(oh_ins) != 3 or oh_ins[0].op != "load.slot" or oh_ins[1].op != "cmp.lt" or oh_ins[2].op != "branch":
        return 0
    if oh_ins[2].tgt != bi:
        return 0
    x_slot: int = oh_ins[0].sidx
    if x_slot < 0 or x_slot >= f.n_named or f.slot_ty[x_slot] != "int" or x_slot == it_slot:
        return 0
    region: list[int] = [bi, inner_hdr, check_bi, step_bi, fin_bi, outer_hdr]
    # Check unique block indices.
    rk: int = 0
    while rk < len(region):
        if region[rk] in region[0:rk]:
            return 0
        rk += 1
    # Verify check_bi: zr*zr + zi*zi <= bound.
    if (chk_ins[0].op != "load.slot" or chk_ins[1].op != "load.slot" or
            chk_ins[0].sidx != chk_ins[1].sidx or chk_ins[2].op != "bin.mul" or
            chk_ins[3].op != "load.slot" or chk_ins[4].op != "load.slot" or
            chk_ins[3].sidx != chk_ins[4].sidx or chk_ins[5].op != "bin.mul" or
            chk_ins[6].op != "bin.add" or chk_ins[7].op != "cmp.le"):
        return 0
    zr_slot: int = chk_ins[0].sidx
    zi_slot: int = chk_ins[3].sidx
    if zr_slot == zi_slot or f.slot_ty[zr_slot] != "float" or f.slot_ty[zi_slot] != "float":
        return 0
    if (chk_ins[2].uses[0] != chk_ins[0].dst or chk_ins[2].uses[1] != chk_ins[1].dst or
            chk_ins[5].uses[0] != chk_ins[3].dst or chk_ins[5].uses[1] != chk_ins[4].dst or
            chk_ins[6].uses[0] != chk_ins[2].dst or chk_ins[6].uses[1] != chk_ins[5].dst or
            chk_ins[7].uses[0] != chk_ins[6].dst or chk_ins[8].uses[0] != chk_ins[7].dst):
        return 0
    zr2_v: int = chk_ins[2].dst
    zi2_v: int = chk_ins[5].dst
    bound_op: str = esc4_inv_op(f, chk_ins[7].uses[1], region, 1)
    if bound_op == "":
        return 0
    # Verify step_bi: nzr = (zr2 - zi2) + cr; nzi = (2.0 * zr) * zi + ci; zr = nzr; zi = nzi; it += 1.
    # Also allows temp slots: t1 = nzr; t2 = nzi; zr = t1; zi = t2.
    st_ins: list[Inst] = f.blocks[step_bi].insts
    if len(st_ins) < 12 or len(st_ins) > 22 or st_ins[len(st_ins) - 1].op != "jump" or st_ins[len(st_ins) - 1].tgt != inner_hdr:
        return 0
    st_zr: int = -1
    st_zi: int = -1
    st_it: int = -1
    t_stores: list[int] = []
    si: int = 0
    while si < len(st_ins) - 1:
        sx: Inst = st_ins[si]
        if sx.op == "store.slot":
            if sx.sidx == zr_slot and st_zr < 0:
                st_zr = si
            elif sx.sidx == zi_slot and st_zi < 0:
                st_zi = si
            elif sx.sidx == it_slot and st_it < 0:
                st_it = si
            elif f.slot_ty[sx.sidx] == "float" and len(t_stores) < 2:
                t_stores.append(si)
            else:
                return 0
        elif sx.op not in ("load.slot", "bin.sub", "bin.add", "bin.mul", "const.int"):
            return 0
        si += 1
    if st_zr < 0 or st_zi < 0 or st_it < 0 or st_it <= st_zr or st_it <= st_zi:
        return 0
    nzr_src: int = st_ins[st_zr].uses[0]
    nzi_src: int = st_ins[st_zi].uses[0]
    tmp_slots: list[int] = []
    if len(t_stores) > 0:
        if len(t_stores) != 2:
            return 0
        ts0: int = st_ins[t_stores[0]].sidx
        ts1: int = st_ins[t_stores[1]].sidx
        tmp_slots = [ts0, ts1]
        zrl_i: int = esc4_def_in(f.blocks[step_bi], nzr_src)
        zil_i: int = esc4_def_in(f.blocks[step_bi], nzi_src)
        if zrl_i < 0 or st_ins[zrl_i].op != "load.slot" or zil_i < 0 or st_ins[zil_i].op != "load.slot":
            return 0
        if st_ins[zrl_i].sidx == ts0 and st_ins[zil_i].sidx == ts1:
            nzr_src = st_ins[t_stores[0]].uses[0]
            nzi_src = st_ins[t_stores[1]].uses[0]
        elif st_ins[zrl_i].sidx == ts1 and st_ins[zil_i].sidx == ts0:
            nzr_src = st_ins[t_stores[1]].uses[0]
            nzi_src = st_ins[t_stores[0]].uses[0]
        else:
            return 0
    # Verify nzr = (zr2 - zi2) + cr (cr may be loaded in step_bi or hoisted into init block b).
    nzr_i: int = esc4_def_in(f.blocks[step_bi], nzr_src)
    if nzr_i < 0 or st_ins[nzr_i].op != "bin.add" or st_ins[nzr_i].typ != "float":
        return 0
    sub_i: int = esc4_def_in(f.blocks[step_bi], st_ins[nzr_i].uses[0])
    if sub_i < 0 or st_ins[sub_i].op != "bin.sub" or st_ins[sub_i].uses[0] != zr2_v or st_ins[sub_i].uses[1] != zi2_v:
        return 0
    cr_v: int = st_ins[nzr_i].uses[1]
    cr_ld_i: int = esc4_def_in(f.blocks[step_bi], cr_v)
    cr_slot: int = -1
    if cr_ld_i >= 0 and st_ins[cr_ld_i].op == "load.slot":
        cr_slot = st_ins[cr_ld_i].sidx
    elif cr_v >= 0 and f.def_count[cr_v] == 1 and f.def_block[cr_v] == bi:
        cb_i: int = esc4_def_in(b, cr_v)
        if cb_i >= 0 and b_ins[cb_i].op == "load.slot":
            cr_slot = b_ins[cb_i].sidx
    if cr_slot < 0:
        return 0
    # Verify nzi = (2.0 * zr) * zi + ci.
    nzi_i: int = esc4_def_in(f.blocks[step_bi], nzi_src)
    if nzi_i < 0 or st_ins[nzi_i].op != "bin.add" or st_ins[nzi_i].typ != "float":
        return 0
    m2_i: int = esc4_def_in(f.blocks[step_bi], st_ins[nzi_i].uses[0])
    if m2_i < 0 or st_ins[m2_i].op != "bin.mul" or st_ins[m2_i].typ != "float":
        return 0
    m1_i: int = esc4_def_in(f.blocks[step_bi], st_ins[m2_i].uses[0])
    if m1_i < 0 or st_ins[m1_i].op != "bin.mul" or st_ins[m1_i].typ != "float":
        return 0
    two_op: str = esc4_inv_op(f, st_ins[m1_i].uses[0], region, 1)
    if two_op == "":
        return 0
    zr_l1: int = esc4_def_in(f.blocks[step_bi], st_ins[m1_i].uses[1])
    zi_l1: int = esc4_def_in(f.blocks[step_bi], st_ins[m2_i].uses[1])
    if zr_l1 < 0 or st_ins[zr_l1].op != "load.slot" or st_ins[zr_l1].sidx != zr_slot:
        return 0
    if zi_l1 < 0 or st_ins[zi_l1].op != "load.slot" or st_ins[zi_l1].sidx != zi_slot:
        return 0
    # Accept only exact 2.0 constant (0x4000000000000000).
    two_v: int = st_ins[m1_i].uses[0]
    if f.def_count[two_v] != 1:
        return 0
    tdb: int = f.def_block[two_v]
    tpos: int = f.def_pos[two_v]
    tk: int = 0
    while tk < tdb:
        tpos -= len(f.blocks[tk].insts)
        tk += 1
    if tpos < 0 or tpos >= len(f.blocks[tdb].insts):
        return 0
    if f.blocks[tdb].insts[tpos].op != "const.float" or f.blocks[tdb].insts[tpos].ival != 0x4000000000000000:
        return 0
    ci_op: str = esc4_inv_op(f, st_ins[nzi_i].uses[1], region, 1)
    if ci_op == "":
        return 0
    # Verify it += 1.
    inc_it_i: int = esc4_def_in(f.blocks[step_bi], st_ins[st_it].uses[0])
    if inc_it_i < 0 or st_ins[inc_it_i].op != "bin.add" or len(st_ins[inc_it_i].uses) != 2:
        return 0
    it_l1: int = esc4_def_in(f.blocks[step_bi], st_ins[inc_it_i].uses[0])
    if it_l1 < 0 or st_ins[it_l1].op != "load.slot" or st_ins[it_l1].sidx != it_slot:
        return 0
    one_v: int = st_ins[inc_it_i].uses[1]
    if one_v < 0 or one_v >= len(f.cdef_val) or f.cdef_val[one_v] != 1:
        return 0
    # Verify init block b: cr = (scale * float(x)) / w_f - bias; zr = 0.0; zi = 0.0; it = 0.
    st_cr: int = -1
    b_zr: int = -1
    b_zi: int = -1
    b_it: int = -1
    bi_i: int = 0
    while bi_i < len(b_ins) - 1:
        bx: Inst = b_ins[bi_i]
        if bx.op == "store.slot":
            if bx.sidx == cr_slot and b_cr_ok(st_cr):
                st_cr = bi_i
            elif bx.sidx == zr_slot and b_zr < 0:
                b_zr = bi_i
            elif bx.sidx == zi_slot and b_zi < 0:
                b_zi = bi_i
            elif bx.sidx == it_slot and b_it < 0:
                b_it = bi_i
            else:
                return 0
        elif bx.op not in ("load.slot", "convert", "bin.mul", "bin.div", "bin.sub", "const.int", "const.float"):
            return 0
        bi_i += 1
    if st_cr < 0 or b_zr < 0 or b_zi < 0 or b_it < 0:
        return 0
    # Verify initial zr = 0.0, zi = 0.0, it = 0.
    zrv: int = b_ins[b_zr].uses[0]
    ziv: int = b_ins[b_zi].uses[0]
    itv0: int = b_ins[b_it].uses[0]
    if itv0 < 0 or itv0 >= len(f.cdef_val) or f.cdef_val[itv0] != 0:
        return 0
    for zv in (zrv, ziv):
        if zv < 0 or f.def_count[zv] != 1:
            return 0
        zdb: int = f.def_block[zv]
        zpos: int = f.def_pos[zv]
        zk: int = 0
        while zk < zdb:
            zpos -= len(f.blocks[zk].insts)
            zk += 1
        if zpos < 0 or zpos >= len(f.blocks[zdb].insts):
            return 0
        if f.blocks[zdb].insts[zpos].op != "const.float" or f.blocks[zdb].insts[zpos].ival != 0:
            return 0
    # Verify cr = (scale * float(x)) / w_f - bias.
    sub_cr: int = esc4_def_in(b, b_ins[st_cr].uses[0])
    if sub_cr < 0 or b_ins[sub_cr].op != "bin.sub" or b_ins[sub_cr].typ != "float":
        return 0
    div_cr: int = esc4_def_in(b, b_ins[sub_cr].uses[0])
    if div_cr < 0 or b_ins[div_cr].op != "bin.div" or b_ins[div_cr].typ != "float":
        return 0
    mul_cr: int = esc4_def_in(b, b_ins[div_cr].uses[0])
    if mul_cr < 0 or b_ins[mul_cr].op != "bin.mul" or b_ins[mul_cr].typ != "float":
        return 0
    cv_cr: int = esc4_def_in(b, b_ins[mul_cr].uses[1])
    if cv_cr < 0 or b_ins[cv_cr].op != "convert" or b_ins[cv_cr].typ != "float":
        return 0
    xl_cr: int = esc4_def_in(b, b_ins[cv_cr].uses[0])
    if xl_cr < 0 or b_ins[xl_cr].op != "load.slot" or b_ins[xl_cr].sidx != x_slot:
        return 0
    scale_op: str = esc4_inv_op(f, b_ins[mul_cr].uses[0], region, 1)
    wf_op: str = esc4_inv_op(f, b_ins[div_cr].uses[1], region, 1)
    bias_op: str = esc4_inv_op(f, b_ins[sub_cr].uses[1], region, 1)
    if scale_op == "" or wf_op == "" or bias_op == "":
        return 0
    # Verify fin_bi: count += (it == max_iter); hsh = hsh * mul_c + u64(it); x += 1.
    f_cnt: int = -1
    f_hsh: int = -1
    f_x: int = -1
    fi_i: int = 0
    while fi_i < len(fin_ins) - 1:
        fx: Inst = fin_ins[fi_i]
        if fx.op == "store.slot":
            if fx.sidx == x_slot and f_x < 0:
                f_x = fi_i
            elif f_cnt < 0:
                f_cnt = fi_i
            elif f_hsh < 0:
                f_hsh = fi_i
            else:
                return 0
        elif fx.op not in ("load.slot", "cmp.eq", "bin.add", "bin.mul", "convert", "const.int"):
            return 0
        fi_i += 1
    if f_cnt < 0 or f_hsh < 0 or f_x < 0:
        return 0
    cnt_slot: int = fin_ins[f_cnt].sidx
    hsh_slot: int = fin_ins[f_hsh].sidx
    if cnt_slot == hsh_slot or cnt_slot == x_slot or hsh_slot == x_slot:
        return 0
    # Verify count += (it == max_iter).
    ca_i: int = esc4_def_in(f.blocks[fin_bi], fin_ins[f_cnt].uses[0])
    if ca_i < 0 or fin_ins[ca_i].op != "bin.add" or len(fin_ins[ca_i].uses) != 2:
        return 0
    cl_i: int = esc4_def_in(f.blocks[fin_bi], fin_ins[ca_i].uses[0])
    eq_i: int = esc4_def_in(f.blocks[fin_bi], fin_ins[ca_i].uses[1])
    if cl_i < 0 or fin_ins[cl_i].op != "load.slot" or fin_ins[cl_i].sidx != cnt_slot:
        return 0
    if eq_i < 0 or fin_ins[eq_i].op != "cmp.eq" or fin_ins[eq_i].uses[1] != ih_ins[1].uses[1]:
        return 0
    eq_it: int = esc4_def_in(f.blocks[fin_bi], fin_ins[eq_i].uses[0])
    if eq_it < 0 or fin_ins[eq_it].op != "load.slot" or fin_ins[eq_it].sidx != it_slot:
        return 0
    # Verify hsh = hsh * mul_c + u64(it).
    ha_i: int = esc4_def_in(f.blocks[fin_bi], fin_ins[f_hsh].uses[0])
    if ha_i < 0 or fin_ins[ha_i].op != "bin.add" or len(fin_ins[ha_i].uses) != 2:
        return 0
    hm_i: int = esc4_def_in(f.blocks[fin_bi], fin_ins[ha_i].uses[0])
    if hm_i < 0 or fin_ins[hm_i].op != "bin.mul" or len(fin_ins[hm_i].uses) != 2:
        return 0
    hl_i: int = esc4_def_in(f.blocks[fin_bi], fin_ins[hm_i].uses[0])
    if hl_i < 0 or fin_ins[hl_i].op != "load.slot" or fin_ins[hl_i].sidx != hsh_slot:
        return 0
    mul_v: int = fin_ins[hm_i].uses[1]
    if mul_v < 0 or mul_v >= len(f.cdef_val):
        return 0
    mul_c: int = f.cdef_val[mul_v]
    if mul_c <= 0 or mul_c > 2147483647:
        return 0
    hc_v: int = fin_ins[ha_i].uses[1]
    hc_i: int = esc4_def_in(f.blocks[fin_bi], hc_v)
    if hc_i < 0:
        return 0
    if fin_ins[hc_i].op == "convert":
        hc_i = esc4_def_in(f.blocks[fin_bi], fin_ins[hc_i].uses[0])
        if hc_i < 0:
            return 0
    if fin_ins[hc_i].op != "load.slot" or fin_ins[hc_i].sidx != it_slot:
        return 0
    # Verify x += 1.
    xa_i: int = esc4_def_in(f.blocks[fin_bi], fin_ins[f_x].uses[0])
    if xa_i < 0 or fin_ins[xa_i].op != "bin.add" or len(fin_ins[xa_i].uses) != 2:
        return 0
    xl_f: int = esc4_def_in(f.blocks[fin_bi], fin_ins[xa_i].uses[0])
    if xl_f < 0 or fin_ins[xl_f].op != "load.slot" or fin_ins[xl_f].sidx != x_slot:
        return 0
    x_one: int = fin_ins[xa_i].uses[1]
    if x_one < 0 or x_one >= len(f.cdef_val) or f.cdef_val[x_one] != 1:
        return 0
    x_mop: str = slot_mop(f, x_slot)
    cnt_mop: str = slot_mop(f, cnt_slot)
    hsh_mop: str = slot_mop(f, hsh_slot)
    w_op: str = esc4_inv_op(f, oh_ins[1].uses[1], region, 0)
    max_op: str = esc4_inv_op(f, ih_ins[1].uses[1], region, 0)
    if not (esc4_gpr_ok(x_mop) and esc4_gpr_ok(cnt_mop) and esc4_gpr_ok(hsh_mop) and
            esc4_gpr_ok(w_op) and esc4_gpr_ok(max_op)):
        return 0
    # Reject if cr/zr/zi/it or temp slots are read outside region.
    for bb in f.blocks:
        if bb.blk in region:
            continue
        for ui in bb.insts:
            if ui.op == "load.slot" and (ui.sidx in (cr_slot, zr_slot, zi_slot, it_slot) or ui.sidx in tmp_slots):
                return 0
    # Emit AVX2 4-lane escape-time row loop (saves xmm4..xmm9; uses only volatile GPRs).
    slow: str = fresh_label(st, "esc4slow")
    c0123: str = fresh_label(st, "esc4off")
    row_loop: str = fresh_label(st, "esc4row")
    it_loop: str = fresh_label(st, "esc4it")
    done4: str = fresh_label(st, "esc4done4")
    exit_row: str = fresh_label(st, "esc4exit")
    abi_ro_section_begin(st)
    emit(st, "\t.p2align 4")
    emit(st, c0123 + ":")
    emit(st, "\t.long 0, 1, 2, 3")
    abi_ro_section_end(st)
    emit(st, "\t# VECT escape4: 4-lane AVX2 complex escape-time batch (Win64 & SysV)")
    emit2(st, "cmpl", "$0", "pa_cpu_avx2(%rip)")
    emit1(st, "je", slow)
    emit2(st, "movq", x_mop, "%rcx")
    emit2(st, "movq", w_op, "%r8")
    emit2(st, "testq", "%rcx", "%rcx")
    emit1(st, "js", slow)
    emit2(st, "cmpq", "$2147483640", "%r8")
    emit1(st, "ja", slow)
    emit2(st, "leaq", "4(%rcx)", "%rax")
    emit2(st, "cmpq", "%r8", "%rax")
    emit1(st, "jg", slow)
    emit2(st, "movq", max_op, "%r9")
    emit2(st, "testq", "%r9", "%r9")
    emit1(st, "jle", slow)
    emit2(st, "movq", cnt_mop, "%r10")
    emit2(st, "movq", hsh_mop, "%r11")
    emit2(st, "subq", "$144", "%rsp")
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.cfi_adjust_cfa_offset 144")
    emit2(st, "movdqu", "%xmm4", "0(%rsp)")
    emit2(st, "movdqu", "%xmm5", "16(%rsp)")
    emit2(st, "movdqu", "%xmm6", "32(%rsp)")
    emit2(st, "movdqu", "%xmm7", "48(%rsp)")
    emit2(st, "movdqu", "%xmm8", "64(%rsp)")
    emit2(st, "movdqu", "%xmm9", "80(%rsp)")
    emit2(st, "vbroadcastsd", esc4_saved_op(ci_op, 144), "%ymm7")
    emit2(st, "vbroadcastsd", esc4_saved_op(bound_op, 144), "%ymm8")
    emit(st, "\t.p2align 4")
    emit(st, row_loop + ":")
    emit(st, "\tvmovd %ecx, %xmm0")
    emit(st, "\tvpbroadcastd %xmm0, %xmm0")
    emit(st, "\tvpaddd " + c0123 + "(%rip), %xmm0, %xmm0")
    emit(st, "\tvcvtdq2pd %xmm0, %ymm6")
    emit2(st, "vbroadcastsd", esc4_saved_op(scale_op, 144), "%ymm0")
    emit(st, "\tvmulpd %ymm0, %ymm6, %ymm6")
    emit2(st, "vbroadcastsd", esc4_saved_op(wf_op, 144), "%ymm0")
    emit(st, "\tvdivpd %ymm0, %ymm6, %ymm6")
    emit2(st, "vbroadcastsd", esc4_saved_op(bias_op, 144), "%ymm0")
    emit(st, "\tvsubpd %ymm0, %ymm6, %ymm6")
    emit(st, "\tvxorpd %ymm4, %ymm4, %ymm4")
    emit(st, "\tvxorpd %ymm5, %ymm5, %ymm5")
    emit(st, "\tvpcmpeqd %ymm2, %ymm2, %ymm2")
    emit(st, "\tvpxor %ymm3, %ymm3, %ymm3")
    emit2(st, "movq", "%r9", "%rax")
    emit(st, "\t.p2align 4")
    emit(st, it_loop + ":")
    emit(st, "\tvmulpd %ymm4, %ymm4, %ymm0")
    emit(st, "\tvmulpd %ymm5, %ymm5, %ymm1")
    emit(st, "\tvaddpd %ymm1, %ymm0, %ymm9")
    emit(st, "\tvcmppd $2, %ymm8, %ymm9, %ymm9")
    emit(st, "\tvandpd %ymm9, %ymm2, %ymm2")
    emit(st, "\tvtestpd %ymm2, %ymm2")
    emit1(st, "jz", done4)
    emit(st, "\tvpsubq %ymm2, %ymm3, %ymm3")
    emit(st, "\tvsubpd %ymm1, %ymm0, %ymm0")
    emit(st, "\tvaddpd %ymm6, %ymm0, %ymm0")
    emit(st, "\tvaddpd %ymm4, %ymm4, %ymm1")
    emit(st, "\tvmulpd %ymm5, %ymm1, %ymm1")
    emit(st, "\tvaddpd %ymm7, %ymm1, %ymm5")
    emit(st, "\tvmovapd %ymm0, %ymm4")
    emit1(st, "decq", "%rax")
    emit1(st, "jne", it_loop)
    emit(st, done4 + ":")
    emit(st, "\tvmovdqu %ymm3, 96(%rsp)")
    lane: int = 0
    while lane < 4:
        emit2(st, "movq", str(96 + lane * 8) + "(%rsp)", "%rax")
        emit2(st, "cmpq", "%r9", "%rax")
        emit1(st, "sete", "%dl")
        emit2(st, "movzbq", "%dl", "%rdx")
        emit2(st, "addq", "%rdx", "%r10")
        emit(st, "\timulq $" + str(mul_c) + ", %r11, %r11")
        emit2(st, "addq", "%rax", "%r11")
        lane += 1
    emit2(st, "addq", "$4", "%rcx")
    emit2(st, "leaq", "4(%rcx)", "%rax")
    emit2(st, "cmpq", "%r8", "%rax")
    emit1(st, "jle", row_loop)
    emit(st, exit_row + ":")
    emit(st, "\tvzeroupper")
    emit2(st, "movdqu", "0(%rsp)", "%xmm4")
    emit2(st, "movdqu", "16(%rsp)", "%xmm5")
    emit2(st, "movdqu", "32(%rsp)", "%xmm6")
    emit2(st, "movdqu", "48(%rsp)", "%xmm7")
    emit2(st, "movdqu", "64(%rsp)", "%xmm8")
    emit2(st, "movdqu", "80(%rsp)", "%xmm9")
    emit2(st, "addq", "$144", "%rsp")
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.cfi_adjust_cfa_offset -144")
    emit2(st, "movq", "%rcx", x_mop)
    emit2(st, "movq", "%r10", cnt_mop)
    emit2(st, "movq", "%r11", hsh_mop)
    emit1(st, "jmp", block_label(f.idx, outer_hdr))
    emit(st, slow + ":")
    return 1


def b_cr_ok(st_cr: int) -> bool:
    return st_cr < 0
