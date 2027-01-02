# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

def is_heap_truth_ty(f: Func, t: str) -> bool:
    # Strings, bytes and containers expose length at offset zero.
    # Optional[T] tests pointer non-zero directly.
    t2: str = t
    if t2 == "str" or (t2 == "bytes" and f.plan.policy.dynamic_values):
        return True
    if t2 == "list" or t2.startswith("list["):
        return True
    if t2 == "tuple" or t2.startswith("tuple["):
        return True
    if t2 == "dict" or t2.startswith("dict["):
        return True
    if t2 == "set" or t2.startswith("set["):
        return True
    return False

def idx_store_val_kind(types: TargetTypes, ty: str) -> int:
    # pa_list_set 4th arg is the static write kind of the new value (0/1/2/4).
    if ty == "float":
        return 4
    if ty in ("", "unknown"):
        return 2
    if ty_is_heap(types, ty):
        return 1
    return 0
def container_elem_kind(types: TargetTypes, ty: str) -> int:
    # list_kind: 0 non-heap / 1 heap / 2 mixed/unknown / 4 all-float.
    t: str = ty
    if t.startswith("list["):
        inner: str = t[5:len(t) - 1]
        if inner == "float":
            return 4
        if inner == "unknown":
            # Unknown element type uses list_kind 3.
            return 3
        if ty_is_heap(types, inner):
            return 1
        if ty_class(types, inner) == 0:
            return 0
        return 2
    if t == "list":
        # Bare list without element type uses list_kind 3.
        return 3
    if t.startswith("dict["):
        return 2
    return 2

def rec_off(f: Func, i: int) -> str:
    return f.machine.records[i].text

def rc_count_operand(base: str) -> str:
    return str(RT_RC_RC_OFFSET - RT_RC_BYTES) + "(" + base + ")"

def emit_inc(st: EmitState, f: Func, v: int) -> None:
    nonpos: int = st.lc[0]
    st.lc[0] += 1
    slow: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    check: int = is_str_ty(f, v)
    a0: str = st.abi.arg_int[0]
    emit2(st, "movq", src_mop(f, st, v), a0)
    emit(st, "\ttestq " + a0 + ", " + a0)
    emit(st, "\tje .Lincslow_" + asm_number(st, slow, 0))
    rc_mem: str = rc_count_operand(a0)
    emit(st, "\tmovl " + rc_mem + ", %eax")
    emit(st, "\tcmpl $0x80000000, %eax")
    emit(st, "\tje .Lincdone_" + asm_number(st, done, 0))
    emit(st, "\ttestl %eax, %eax")
    if check == 1:
        emit(st, "\tjle .Lincslow_" + asm_number(st, slow, 0))
        emit(st, "\taddl $1, %eax")
        emit(st, "\tmovl %eax, " + rc_mem)
        emit(st, "\tjmp .Lincdone_" + asm_number(st, done, 0))
    else:
        emit(st, "\tjle .Lincnonpos_" + asm_number(st, nonpos, 0))
        emit(st, "\taddl $1, %eax")
        emit(st, "\tmovl %eax, " + rc_mem)
        emit(st, "\tjmp .Lincdone_" + asm_number(st, done, 0))
        emit(st, ".Lincnonpos_" + asm_number(st, nonpos, 0) + ":")
        emit(st, "\tjmp .Lincslow_" + asm_number(st, slow, 0))
    emit(st, ".Lincslow_" + asm_number(st, slow, 0) + ":")
    emit_machine_call(st, "pa_rc_inc_slow")
    emit(st, ".Lincdone_" + asm_number(st, done, 0) + ":")

def o2_frame_unknown_overrides(f: Func) -> list[int]:
    # Exact slot_unknown pool for -O2 frame scan list (empty at -O0).
    out: list[int] = []
    if f is None or f.plan.opt2 != 1:
        return out
    ov: list[int] = f.frame.unknown
    n: int = len(ov)
    if n > f.n_named:
        n = f.n_named
    i: int = 0
    while i < n:
        out.append(ov[i])
        i += 1
    eo: list[int] = f.inlined.unknown
    i = 0
    while i < len(eo):
        out.append(eo[i])
        i += 1
    return out


def o2_base_frame_entries(f: Func, base_owned: list[int],
                          base_unk: list[int]) -> list[list[int]]:
    # Base-slot frame scan flags: owned / owned_unknown / scan (indexed by slot).
    nb: int = len(base_owned)
    own: list[int] = zero_list(nb)
    ou: list[int] = zero_list(nb)
    sc: list[int] = zero_list(nb)
    nk: int = len(base_unk)
    s: int = 0
    while s < nb:
        cls: int = -1
        if s < len(f.slot_ty):
            cls = ty_class(f.types, f.slot_ty[s])
        uf: bool = False
        if s < nk and base_unk[s] == 1:
            uf = True
        if base_owned[s] == 1 and (cls == 1 or cls == 2):
            own[s] = 1
            if cls == 2 or uf:
                ou[s] = 1
        elif uf or cls == 2:
            sc[s] = 1
        s += 1
    res: list[list[int]] = []
    res.append(own)
    res.append(ou)
    res.append(sc)
    return res


def o2_mask_set(f: Func, mask: list[int], v: int, nbits: int) -> int:
    if v < 0 or v >= len(f.vreg_slot):
        return nbits
    slot: int = f.vreg_slot[v]
    if slot < 0 or slot >= f.n_vreg_slots:
        return nbits
    idx: int = slot // RT_MASK_BITS
    bit: int = 1 << (slot & (RT_MASK_BITS - 1))
    if (mask[idx] & bit) == 0:
        mask[idx] = mask[idx] | bit
        return nbits + 1
    return nbits


def o2_scan_mask_mp(f: Func, mask: list[int], nbits: int) -> int:
    # Augment -O2 temp scan bitmap with lowered/inlined maybe-pointer vregs invisible in IR text.
    if f.plan.opt2 != 1:
        return nbits
    flags: list[int] = f.frame.maybe_ptr
    if len(f.inlined.vregs) != len(f.inlined.maybe_ptr):
        raise ValueError("MachineFrame: inline root table mismatch")
    n: int = len(flags)
    if n > f.nv:
        n = f.nv
    v: int = 0
    while v < n:
        if flags[v] == 1:
            nbits = o2_mask_set(f, mask, v, nbits)
        v += 1
    for i in range(len(f.inlined.vregs)):
        vv: int = f.inlined.vregs[i]
        if f.inlined.maybe_ptr[i] == 1 and vv >= n and vv < f.nv:
            nbits = o2_mask_set(f, mask, vv, nbits)
    return nbits

def entry_ref(plan: OutputPlan, fi: int) -> str:
    # Use .LfNe aligned entry alias label when INLINE_OPT is enabled (-O2).
    if plan.opt2 == 1:
        return ".Lf" + str(fi) + "e"
    return ".Lf" + str(fi)


def next_block_is(st: EmitState, f: Func, tgt: int) -> bool:
    # True if tgt is the next block in emission order (layout_next).
    if f.plan.opt2 == 0:
        return False
    if tgt < 0 or tgt >= len(f.blocks):
        return False
    nxt: list[int] = f.layout_next
    cur: int = st.cur_block
    if len(nxt) == len(f.blocks):
        falls: bool = cur >= 0 and cur < len(nxt) and nxt[cur] == tgt
    else:
        falls = cur + 1 == tgt
    if falls and st.in_step:
        st.steps[len(st.steps) - 1].fallthrough = tgt
    return falls



def o2_emit_cmp_branch_int(st: EmitState, f: Func, br: Inst, is_u64: int, ival: int) -> None:
    # -O2 fallthrough branch elision (gen_cmp_branch).
    if next_block_is(st, f, br.tgt):
        emit1(st, CMP_INV_U[ival] if is_u64 == 1 else CMP_INV[ival], block_label(f.idx, br.tgt2))
        return
    emit1(st, CMP_JCC_U[ival] if is_u64 == 1 else CMP_JCC[ival], block_label(f.idx, br.tgt))
    if not next_block_is(st, f, br.tgt2):
        emit1(st, "jmp", block_label(f.idx, br.tgt2))


def o2_emit_fp_truth_branch(st: EmitState, f: Func, tgt_true: int, tgt_false: int) -> None:
    # Float truth is unordered or not equal to zero; layout may elide only unconditional jumps.
    if next_block_is(st, f, tgt_true):
        # True falls through; skip the ordered-equal test when unordered.
        skip: str = fresh_label(st, "fptruth")
        emit1(st, "jp", skip)
        emit1(st, "je", block_label(f.idx, tgt_false))
        emit(st, skip + ":")
        return
    emit1(st, "jne", block_label(f.idx, tgt_true))
    emit1(st, "jp", block_label(f.idx, tgt_true))
    if not next_block_is(st, f, tgt_false):
        emit1(st, "jmp", block_label(f.idx, tgt_false))

def o2_emit_cmp_branch_fp_tail(st: EmitState, f: Func, br: Inst, kind: int,
                               jcc: str, inv: str, ordered: int) -> None:
    # -O2 float fallthrough branch elision (gen_cmp_branch_fp).
    if kind == 5:
        if next_block_is(st, f, br.tgt):
            emit1(st, "jp", block_label(f.idx, br.tgt))
            emit1(st, "je", block_label(f.idx, br.tgt2))
        elif next_block_is(st, f, br.tgt2):
            emit1(st, "jp", block_label(f.idx, br.tgt))
            emit1(st, "jne", block_label(f.idx, br.tgt))
        else:
            emit1(st, "jp", block_label(f.idx, br.tgt))
            emit1(st, "jne", block_label(f.idx, br.tgt))
            emit1(st, "jmp", block_label(f.idx, br.tgt2))
        return
    if next_block_is(st, f, br.tgt):
        if ordered == 1:
            emit1(st, "jp", block_label(f.idx, br.tgt2))
        emit1(st, inv, block_label(f.idx, br.tgt2))
        return
    if next_block_is(st, f, br.tgt2):
        if ordered == 1:
            emit1(st, "jp", block_label(f.idx, br.tgt2))
        emit1(st, jcc, block_label(f.idx, br.tgt))
        return
    if ordered == 1:
        emit1(st, "jp", block_label(f.idx, br.tgt2))
    emit1(st, jcc, block_label(f.idx, br.tgt))
    emit1(st, "jmp", block_label(f.idx, br.tgt2))


def o2_emit_str_slow_branch(st: EmitState, f: Func, br: Inst, eq: int) -> None:
    # -O2 slow-path fallthrough elision (gen_cmp_strconst_branch).
    tgt_t: str = block_label(f.idx, br.tgt)
    tgt_f: str = block_label(f.idx, br.tgt2)
    if next_block_is(st, f, br.tgt):
        if eq == 1:
            emit1(st, "je", tgt_f)
        else:
            emit1(st, "jne", tgt_f)
        return
    if next_block_is(st, f, br.tgt2):
        if eq == 1:
            emit1(st, "jne", tgt_t)
        else:
            emit1(st, "je", tgt_t)
        return
    if eq == 1:
        emit1(st, "jne", tgt_t)
    else:
        emit1(st, "je", tgt_t)
    emit1(st, "jmp", tgt_f)


# Only a comment may intervene. A label, instruction or debug directive
# ends the local proof that the stored index is still in the accumulator.
def just_stored_index(st: EmitState, index: str) -> bool:
    if not is_mem(index):
        return False
    end: int = len(st.out)
    if st.comment_end == end:
        end -= 1
    return st.rax_store_end == end and st.rax_store_dst == index


# The range proof belongs to the producer. Consume its single-use word
# directly in the accumulator; no address or alias survives this pair.
def fold_index_or(st: EmitState, f: Func, rows: list[Inst], i: int) -> bool:
    if i + 1 >= len(rows) or rows[i+1].op != "bin.or":
        return False
    read: Inst = rows[i]
    op: Inst = rows[i+1]
    if read.typ != "int" or op.typ != "int" or op.dst < 0 or read.dst < 0:
        return False
    if len(op.uses) != 2 or op.uses[1] != read.dst or not single_use_in_block(f, read.dst):
        return False
    acc: str = src_mop(f, st, op.uses[0])
    if not is_gpr_opnd(acc) or acc != vreg_mop(f, op.dst) or vec_scratch_unsafe(acc) == 1:
        return False
    addr: str = direct_index_addr(st, f, read, 1)
    if addr == "":
        return False
    set_loc(st, f, read.line, read.origin)
    emit2(st, "orq", addr, acc)
    return True

# In read-only projections guarded loads can be consumed directly by the
# arithmetic. In a mutating window only delay an immediately adjacent RHS.
def fp_delay_read(f: Func, rows: list[Inst], i: int, end: int, projecting: int) -> bool:
    if projecting == 1:
        v: int = rows[i].dst
        use: int = i + f.last_use[v] - f.def_pos[v]
        return i < use and use < end and m4_simple_fp_binop(rows[use].op) == 1
    if i + 1 < end:
        nx: Inst = rows[i+1]
        if (nx.typ == "float" and m4_simple_fp_binop(nx.op) == 1 and
                len(nx.uses) == 2 and nx.uses[1] == rows[i].dst):
            return True
    return False


def fp_window_dst(f: Func, store: Inst, v: int, fallback: str) -> str:
    # The result has a single consumer. The next iteration checks the full
    # store contract before any code is published.
    s: int = store.sidx
    if (store.op == "store.slot" and 0 <= s and s < f.n_named and
            len(store.uses) == 1 and store.uses[0] == v):
        target: str = slot_mop(f, s)
        if fpslot_is_xmm(target) and vec_scratch_unsafe(target) == 0:
            return target
    return fallback


# Reuse the final promoted slot for the first half of (a op b) op c.
# Only the left operand dies here. If c aliases the old slot, writing
# early would destroy its value. Do not reorder or contract the operations.
def fp_chain_dst(st: EmitState, f: Func, rows: list[Inst], i: int) -> str:
    cur: Inst = rows[i]
    nx: Inst = rows[i+1]
    store: Inst = rows[i+2]
    if len(nx.uses) != 2 or nx.uses[0] != cur.dst or nx.uses[1] < 0:
        return ""
    if store.op != "store.slot" or not can_fuse_store(f, nx, store):
        return ""
    dst: str = slot_mop(f, store.sidx)
    if not fpslot_is_xmm(dst) or src_mop(f, st, nx.uses[1]) == dst:
        return ""
    if f.def_count[cur.dst] != 1 or f.def_count[nx.dst] != 1:
        return ""
    return dst


def o2_fp_bin_inplace(st: EmitState, f: Func, d: str, sa: str, sb: str, mn: str) -> bool:
    # -O2 in-place float arithmetic (gen_bin_fp).
    if f.plan.opt2 == 0:
        return False
    if len(d) <= 4 or not d.startswith("%xmm"):
        return False
    if sb == d and sa != d:
        return False
    if sa != d:
        move_fp(st, d, sa)
    emit2(st, mn, sb, d)
    return True

# Entry peeling: match bb0 = load.slot(param) -> const.int K -> cmp.lt -> branch
# where one arm returns the same int param immediately; compare raw arg regs before
# prologue and omit bb0. Return [ok, body_bi, fast_label, arg_reg, K, jcc].
def o2_peel_plan(st: EmitState, m: Module, f: Func) -> list[object]:
    no: list[object] = [0]
    if m.plan.opt2 != 1 or f.is_gen == 1 or f.rec_words != 0:
        return no
    if m.tags_on == 1 or m.types.tagged == 1:
        return no
    if f.idx >= 0 and f.idx < len(m.handler_flags) and m.handler_flags[f.idx] != 0:
        return no
    if len(f.blocks) < 2 or len(f.params) == 0:
        return no
    for bb0 in f.blocks:
        for ins0 in bb0.insts:
            if ins0.op[0:3] == "eh.":
                return no
    ps: int = f.params[0].slot
    if ps < 0 or f.params[0].ty != "int" or f.ret != "int":
        return no
    b0: Block = f.blocks[0]
    if len(b0.insts) != 4:
        return no
    i0: Inst = b0.insts[0]
    i1: Inst = b0.insts[1]
    i2: Inst = b0.insts[2]
    i3: Inst = b0.insts[3]
    if i0.op != "load.slot" or i0.sidx != ps or i0.dst < 0:
        return no
    if i1.op != "const.int" or i1.ival < -2147483648 or i1.ival > 2147483647:
        return no
    if i2.op != "cmp.lt" or len(i2.uses) < 2:
        return no
    if i2.uses[0] != i0.dst or i2.uses[1] != i1.dst:
        return no
    if i3.op != "branch" or len(i3.uses) < 1 or i3.uses[0] != i2.dst:
        return no

    def ret_block_ok(bi: int) -> bool:
        if bi <= 0 or bi >= len(f.blocks):
            return False
        rb: Block = f.blocks[bi]
        if len(rb.insts) != 2:
            return False
        l: Inst = rb.insts[0]
        r: Inst = rb.insts[1]
        if l.op != "load.slot" or l.sidx != ps or l.dst < 0:
            return False
        if r.op != "return" or len(r.uses) != 1 or r.uses[0] != l.dst:
            return False
        return True

    tgt: int = i3.tgt
    tgt2: int = i3.tgt2
    rb2: int = tgt if ret_block_ok(tgt) else (tgt2 if ret_block_ok(tgt2) else -1)
    if rb2 < 0:
        return no
    body: int = tgt2 if rb2 == tgt else tgt
    if body < 1:
        return no
    # After peeling, no jump may target bb0.
    for ob in f.blocks:
        if len(ob.insts) == 0:
            continue
        t: Inst = ob.insts[len(ob.insts) - 1]
        if t.op == "jump" and t.tgt == 0:
            return no
        if t.op == "branch" and (t.tgt == 0 or t.tgt2 == 0):
            return no
    ptypes: list[str] = []
    for p in f.params:
        ptypes.append(p.ty)
    locs: list[list[int]] = classify_args_abi(f.plan.abi, ptypes)
    if len(locs) == 0:
        return no
    if locs[0][0] == 1 or locs[0][2] >= 0 or locs[0][1] < 0:
        return no
    # jl when fast-return is the true branch, jge when it is the false branch.
    jcc: str = "jl"
    if rb2 != tgt:
        jcc = "jge"
    return [1, body, fresh_label(st, "fr"), f.plan.abi.arg_int[locs[0][1]], i1.ival, jcc]


def o2_peel_entry(st: EmitState, f: Func, peel: list[object]) -> None:
    # Pre-prologue compare using raw target ABI arg register.
    emit2(st, "cmpq", "$" + str(peel[4]), str(peel[3]))
    emit1(st, str(peel[5]), str(peel[2]))
    # A self-call can test the already proven leaf at the call site. Its
    # arguments are in ABI registers; the non-leaf enters just before the
    # prologue, including the full stack guard and unwind information.
    if (f.self_rec == 1 and len(f.params) == 1 and f.has_env == 0 and f.is_gen_wrapper == 0
            and f.plan.linear_ra == 1 and str(peel[3]) == f.plan.abi.arg_int[0]):
        f.self_body = fresh_label(st, "self_body")
        f.self_limit = "$" + str(peel[4])
        f.self_jcc = str(peel[5])
        emit(st, f.self_body + ":")


def o2_peel_tail(st: EmitState, f: Func, peel: list[object]) -> None:
    # Place fast-return block out of line; reset CFI state to function entry (no frame pushed).
    emit(st, str(peel[2]) + ":")
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.cfi_remember_state")
        emit(st, "\t.cfi_def_cfa_offset 8")
        i: int = 0
        while i < f.n_saved:
            emit(st, "\t.cfi_restore " + f.saved_regs[i])
            i += 1
    emit2(st, "movq", str(peel[3]), "%rax")
    emit(st, "\tret")
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.cfi_restore_state")


def o2_peel_body_entry(st: EmitState, f: Func, peel: list[object]) -> None:
    # Jump to body_bi if first emitted block differs or body is a loop header.
    # Narrow peel elements to int because unknown subscript indices fail closed.
    bodyi: int = peel[1]
    hdr_align: int = 0
    if bodyi >= 0 and bodyi < len(f.loop_header):
        hdr_align = f.loop_header[bodyi]
    if 1 != bodyi or hdr_align == 1:
        emit1(st, "jmp", block_label(f.idx, bodyi))


# A sum of squares is nonnegative or unordered. Both cases already use
# SQRTSD in the checked lowering. Prove this in one short local slice.
def sqrt_nonnegative(f: Func, st: EmitState, source: int) -> bool:
    if f.plan.opt2 == 0 or source < 0 or f.def_count[source] != 1:
        return False
    rows: list[Inst] = st.cur_insts
    k: int = st.cur_pos - 1
    low: int = k - 32
    if k < 0 or rows[k].dst != source:
        return False
    if rows[k].op == "load.slot":
        slot: int = rows[k].sidx
        if slot < 0 or f.slot_ty[slot] != "float" or vec_func_slot_addressed(f, slot):
            return False
        while k >= 0 and k > low and rows[k].op == "load.slot":
            k -= 1
        if k < 0 or rows[k].op != "store.slot" or rows[k].sidx != slot or len(rows[k].uses) != 1:
            return False
        source = rows[k].uses[0]
        k -= 1
    pending: list[int] = [source]
    while k >= 2 and k > low and len(pending) > 0:
        x: Inst = rows[k]
        if x.dst != pending.pop() or x.dst < 0 or f.def_count[x.dst] != 1 or x.typ != "float" or len(x.uses) != 2:
            return False
        if x.op == "bin.add":
            pending.append(x.uses[0])
            pending.append(x.uses[1])
        elif x.op == "bin.mul":
            a: Inst = rows[k-2]
            b: Inst = rows[k-1]
            if (a.op != "load.slot" or b.op != "load.slot" or a.sidx != b.sidx or
                    a.dst < 0 or b.dst < 0 or f.def_count[a.dst] != 1 or f.def_count[b.dst] != 1 or
                    a.typ != "float" or b.typ != "float" or a.dst != x.uses[0] or b.dst != x.uses[1]):
                return False
            k -= 2
        else:
            return False
        k -= 1
    return len(pending) == 0


# Batch independent bounded iterations. Keep one scalar iteration to restore
# final per-item state. Body-only temporaries must not escape: the very
# last item might perform no updates. Only the sum carries between items.
def count_header(f: Func, bi: int) -> list[int]:
    if bi < 0 or bi >= len(f.blocks):
        return []
    q: list[Inst] = f.blocks[bi].insts
    if len(q) != 3 or q[0].op != "load.slot" or q[0].typ != "int" or q[0].dst < 0:
        return []
    if q[1].op != "cmp.lt" or len(q[1].uses) != 2 or q[1].uses[0] != q[0].dst:
        return []
    if q[2].op != "branch" or len(q[2].uses) != 1 or q[2].uses[0] != q[1].dst:
        return []
    return [q[0].sidx, q[1].uses[1], q[2].tgt, q[2].tgt2]


def count_increment(f: Func, rows: list[Inst], slot: int, head: int) -> bool:
    n: int = len(rows)
    if n < 4 or rows[n-1].op != "jump" or rows[n-1].tgt != head:
        return False
    a: Inst = rows[n-4]
    x: Inst = rows[n-3]
    s: Inst = rows[n-2]
    if a.op != "load.slot" or a.sidx != slot or a.dst < 0 or x.op != "bin.add" or x.typ != "int":
        return False
    one: int = other_operand(x, a.dst)
    if one < 0 or f.cdef_val[one] != 1 or f.def_count[one] != 1:
        return False
    return s.op == "store.slot" and s.sidx == slot and len(s.uses) == 1 and s.uses[0] == x.dst


def count_batches(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> int:
    init: list[Inst] = b.insts
    n: int = len(init)
    if n < 4 or init[n-1].op != "jump" or init[0].op != "load.slot" or init[1].op != "convert":
        return 0
    inner: int = init[n-1].tgt
    test: list[int] = count_header(f, inner)
    if len(test) == 0 or test[2] < 0 or test[3] < 0 or max(test[2], test[3]) >= len(f.blocks):
        return 0
    pred: list[Inst] = f.blocks[test[2]].insts
    finish: list[Inst] = f.blocks[test[3]].insts
    if len(pred) < 3 or len(finish) != 5 or finish[4].op != "jump":
        return 0
    check: Inst = pred[len(pred)-2]
    branch: Inst = pred[len(pred)-1]
    if check.op not in ["cmp.lt", "cmp.le"] or len(check.uses) != 2 or branch.op != "branch":
        return 0
    if len(branch.uses) != 1 or branch.uses[0] != check.dst or branch.tgt2 != test[3]:
        return 0
    step: int = branch.tgt
    inc: int = finish[4].tgt
    if step < 0 or inc < 0 or max(step, inc) >= len(f.blocks):
        return 0
    body: list[Inst] = f.blocks[step].insts
    latch: list[Inst] = f.blocks[inc].insts
    if len(latch) != 4 or not count_increment(f, body, test[0], inner):
        return 0
    outer: int = latch[3].tgt
    top: list[int] = count_header(f, outer)
    if len(top) == 0 or top[2] != bi or not count_increment(f, latch, top[0], outer):
        return 0
    if init[0].sidx != top[0] or init[0].typ != "int" or not vec_c_func_gate_ok_core(m, f):
        return 0
    for pin in f.pin_entry:
        if vec_scratch_unsafe(pin) == 1:
            return 0
    # The exit adds the number of completed updates to a distinct counter.
    acc: int = finish[0].sidx
    if finish[0].op != "load.slot" or finish[1].op != "load.slot" or finish[1].sidx != test[0]:
        return 0
    if finish[2].op != "bin.add" or finish[2].typ != "int" or other_operand(finish[2], finish[0].dst) != finish[1].dst:
        return 0
    if finish[3].op != "store.slot" or finish[3].sidx != acc or len(finish[3].uses) != 1 or finish[3].uses[0] != finish[2].dst:
        return 0
    region: list[int] = [bi, inner, test[2], step, test[3], inc, outer]
    for k, item in enumerate(region):
        if item in region[:k] or top[3] == item:
            return 0
    if acc == test[0] or acc == top[0] or test[0] == top[0]:
        return 0
    if fold_slot_ok(f, acc, "int") == 0 or fold_slot_ok(f, top[0], "int") == 0:
        return 0
    if test[0] < 0 or test[0] >= f.n_named or f.slot_ty[test[0]] != "int" or vec_func_slot_addressed(f, test[0]):
        return 0
    cursor: str = slot_mop(f, top[0])
    total: str = slot_mop(f, acc)
    if total == cursor:
        return 0
    # Reject any live-out temporary. Values crossing between phases must
    # either be produced in this batch or be genuine loop invariants.
    for bb in f.blocks:
        for op in bb.insts:
            for u in op.uses:
                if u < 0 or f.def_count[u] != 1:
                    return 0
                if f.def_block[u] in region and bb.blk not in region:
                    return 0
    limits: list[str] = []
    for v in [top[1], test[1]]:
        if v < 0 or f.def_block[v] in region or f.vtypes[v] != "int":
            return 0
        operand: str = src_mop(f, st, v)
        if vec_scratch_unsafe(operand) == 1 or operand == total or operand == cursor:
            return 0
        limits.append(operand)
    return count_plan_fp(st, f, region, test[0], cursor, total, limits)


# Logical lanes 16..30 are private ZMMs in the wide version. The narrow
# allocator reuses dying temporaries, but pins values carried around the
# inner loop. Lanes 0 and 1 are transient scalar broadcasts.
@dataclass
class BatchOp:
    op: str
    dst: int
    lhs: int
    rhs: int
    source: str


def count_regs(phases: list[list[BatchOp]]) -> list[int]:
    last: list[int] = zero_list(31)
    regs: list[int] = neg_list(31)
    regs[0] = 0
    # Upper bound on all instructions in these three small phases.
    through: int = 1 + len(phases[0]) + len(phases[1]) + len(phases[2])
    regs[1] = 1
    regs[16] = 4
    pos: int = 0
    initial: int = 16
    for phase in range(3):
        for x in phases[phase]:
            pos += 1
            if phase == 0 and x.dst > initial:
                initial = x.dst
            if phase != 0 and x.op == "vmovapd" and x.dst >= 16:
                last[x.dst] = through
            if phase != 0 and x.op == "vdivpd":
                return []
            for src in [x.lhs, x.rhs]:
                if src >= 16:
                    if phase != 0 and src <= initial:
                        last[src] = through
                    elif pos > last[src]:
                        last[src] = pos
    # A closed live range may share with a destination at its final use.
    busy: list[int] = zero_list(16)
    busy[4] = last[16]
    pos = 0
    for phase_ops in phases:
        for ins in phase_ops:
            pos += 1
            v: int = ins.dst
            if v < 16 or regs[v] >= 0:
                continue
            for k in range(4, 16):
                if busy[k] <= pos:
                    regs[v] = k
                    busy[k] = last[v]
                    break
            if regs[v] < 0:
                return []
    return regs


def emit_count_ops(st: EmitState, ops: list[BatchOp], regs: list[int], masked: int) -> None:
    wide: int = 1 if len(regs) == 0 else 0
    for x in ops:
        src: str = x.source
        lhs: str = "%zmm" + str(x.lhs)
        rhs: str = "%zmm" + str(x.rhs)
        dest: str = "%zmm" + str(x.dst)
        if wide == 0:
            lhs = "%ymm" + str(regs[x.lhs])
            rhs = "%ymm" + str(regs[x.rhs])
            dest = "%ymm" + str(regs[x.dst])
        if x.op == "vbroadcastsd":
            if wide == 0:
                if fpslot_is_xmm(src):
                    stride_x: int = 16 if st.abi.win64 == 1 else 8
                    src = str((int(src[4:]) - 3) * stride_x) + "(%rsp)"
                elif strip_end(src, "(%rsp)") != src:
                    src = strip_end(src, "(%rsp)") + "(%rdi)"
            emit2(st, x.op, src, dest)
        elif x.op == "vmovapd":
            emit2(st, x.op, lhs, dest)
        elif x.op == "vcmppd":
            out: str = "%k1{%k1}" if wide == 1 else "%ymm0"
            emit(st, "\tvcmppd $" + src + ", " + rhs + ", " + lhs + ", " + out)
        else:
            if wide == 1 and masked == 1:
                dest += "{%k1}{z}"
            emit(st, "\t" + x.op + " " + rhs + ", " + lhs + ", " + dest)


def count_plan_fp(st: EmitState, f: Func, region: list[int], counter: int,
                  cursor: str, total: str, limits: list[str]) -> int:
    loc: list[int] = neg_list(f.nv)
    slots: list[int] = neg_list(f.n_named)
    start: list[int] = []
    phases: list[list[BatchOp]] = []
    nxt: int = 16
    reset: int = 0
    cmp_op: int = 0
    for phase in range(3):
        rows: list[Inst] = f.blocks[region[0] if phase == 0 else region[phase+1]].insts
        code: list[BatchOp] = []
        phases.append(code)
        end: int = len(rows) - (4 if phase == 2 else 1)
        for i in range(end):
            x: Inst = rows[i]
            v: int = x.dst
            if v >= 0 and f.def_count[v] != 1:
                return 0
            if phase == 0 and i == 0:
                continue
            if phase == 0 and i == 1:
                if v < 0 or x.typ != "float" or len(x.uses) != 1 or x.uses[0] != rows[0].dst:
                    return 0
                loc[v] = 16
                nxt += 1
                continue
            if x.op == "store.slot" and x.sidx == counter:
                if phase != 0 or len(x.uses) != 1 or x.uses[0] < 0 or f.cdef_val[x.uses[0]] != 0:
                    return 0
                reset += 1
                continue
            if x.op == "load.slot" or x.op == "store.slot":
                s: int = x.sidx
                if s < 0 or s >= f.n_named or f.slot_ty[s] != "float" or f.pin_entry[s] != "":
                    return 0
                if x.op == "load.slot":
                    if slots[s] < 0 or x.typ != "float" or v < 0:
                        return 0
                    loc[v] = slots[s]
                    continue
                if phase == 1 or len(x.uses) != 1 or vec_func_slot_addressed(f, s):
                    return 0
            elif x.op in ["bin.add", "bin.sub", "bin.mul", "bin.div"]:
                if len(x.uses) != 2 or x.typ != "float" or v < 0:
                    return 0
            elif phase != 1 or i != end-1 or x.op not in ["cmp.lt", "cmp.le"]:
                return 0
            args: list[int] = []
            for u in x.uses:
                if u < 0 or f.vtypes[u] != "float":
                    return 0
                if f.def_block[u] in region:
                    if loc[u] < 0:
                        return 0
                    args.append(loc[u])
                else:
                    source: str = src_mop(f, st, u)
                    if not is_mem(source) and (not fpslot_is_xmm(source) or source in ["%xmm0", "%xmm1", "%xmm2"]):
                        return 0
                    tmp: int = len(args)
                    code.append(BatchOp("vbroadcastsd", tmp, 0, 0, source))
                    args.append(tmp)
            if x.op == "store.slot":
                value: int = args[0]
                if phase == 0:
                    if nxt >= 31 or slots[x.sidx] >= 0:
                        return 0
                    value = nxt
                    nxt += 1
                    code.append(BatchOp("vmovapd", value, args[0], 0, ""))
                elif value == 0:
                    return 0
                slots[x.sidx] = value
            elif phase == 1 and i == end-1:
                cmp_op = 2 if x.op == "cmp.le" else 1
                code.append(BatchOp("vcmppd", 0, args[0], args[1], str(cmp_op)))
            else:
                if nxt >= 31:
                    return 0
                dest: int = nxt
                nxt += 1
                code.append(BatchOp("v" + x.op[4:] + "pd", dest, args[0], args[1], ""))
                loc[v] = dest
        if phase == 0:
            start = slots[:]
    if reset != 1 or cmp_op == 0:
        return 0
    for bb in f.blocks:
        if bb.blk == region[3]:
            continue
        for use in bb.insts:
            if use.op == "load.slot" and use.sidx >= 0:
                if use.sidx >= f.n_named or (slots[use.sidx] >= 0 and start[use.sidx] < 0):
                    return 0
    # Commit changed state in parallel. A source in the initialization
    # set could be overwritten by another assignment; do not guess an order.
    for t in range(f.n_named):
        if start[t] >= 0 and start[t] != slots[t]:
            for init_op in f.blocks[region[0]].insts:
                if init_op.op == "load.slot" and init_op.sidx == t:
                    return 0
            if slots[t] in start:
                return 0
            phases[2].append(BatchOp("vmovapd", start[t], slots[t], 0, ""))
    if st.abi.win64 == 1 and len(count_regs(phases)) == 0:
        return 0
    emit_count_batch(st, cursor, total, limits, phases)
    return 1


# AVX2 has no predicate registers. A retired lane stays retired; subtract
# its all-ones active mask to count updates. Speculate only pure add/sub/
# multiply in the divergent portion. No scalar FP home is clobbered.
def emit_count_four(st: EmitState, phases: list[list[BatchOp]], regs: list[int], offsets: str) -> None:
    batch: str = fresh_label(st, "count_four")
    loop: str = fresh_label(st, "count_live4")
    advance: str = fresh_label(st, "count_next4")
    # Keep original frame references stable while saving XMM3..15.
    # Win64 ABI requires full 128-bit preservation for callee-saved XMM6..15.
    # No call or other exit between stack adjustments.
    win64_f: int = st.abi.win64
    save_sz: int = 208 if win64_f == 1 else 112
    emit2(st, "movq", "%rsp", "%rdi")
    emit2(st, "subq", "$" + str(save_sz), "%rsp")
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.cfi_adjust_cfa_offset " + str(save_sz))
    for k in range(3, 16):
        if win64_f == 1:
            emit2(st, "vmovdqu", "%xmm" + str(k), str(16*(k-3)) + "(%rsp)")
        else:
            emit2(st, "vmovsd", "%xmm" + str(k), str(8*(k-3)) + "(%rsp)")
    emit(st, "\tvpxor %ymm3, %ymm3, %ymm3")
    emit(st, batch + ":")
    emit(st, "\tvmovd %esi, %xmm0")
    emit(st, "\tvpbroadcastd %xmm0, %xmm0")
    emit(st, "\tvpaddd " + offsets + "(%rip), %xmm0, %xmm0")
    emit(st, "\tvcvtdq2pd %xmm0, %ymm4")
    emit_count_ops(st, phases[0], regs, 0)
    emit(st, "\tvpcmpeqd %ymm2, %ymm2, %ymm2")
    emit2(st, "movq", "%rdx", "%rax")
    emit(st, loop + ":")
    emit_count_ops(st, phases[1], regs, 1)
    emit(st, "\tvandpd %ymm0, %ymm2, %ymm2")
    emit(st, "\tvtestpd %ymm2, %ymm2")
    emit1(st, "jz", advance)
    emit(st, "\tvpsubq %ymm2, %ymm3, %ymm3")
    emit_count_ops(st, phases[2], regs, 1)
    emit1(st, "decq", "%rax")
    emit1(st, "jne", loop)
    emit(st, advance + ":")
    emit2(st, "addq", "$4", "%rsi")
    emit2(st, "subq", "$4", "%rcx")
    emit2(st, "cmpq", "$4", "%rcx")
    emit1(st, "jg", batch)
    emit(st, "\tvmovdqa %ymm3, %ymm0")
    for j in range(3, 16):
        if win64_f == 1:
            emit2(st, "vmovdqu", str(16*(j-3)) + "(%rsp)", "%xmm" + str(j))
        else:
            emit2(st, "vmovsd", str(8*(j-3)) + "(%rsp)", "%xmm" + str(j))
    emit2(st, "addq", "$" + str(save_sz), "%rsp")
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.cfi_adjust_cfa_offset -" + str(save_sz))


def emit_count_batch(st: EmitState, cursor: str, total: str, limits: list[str], phases: list[list[BatchOp]]) -> None:
    scalar: str = fresh_label(st, "count_scalar")
    batch: str = fresh_label(st, "count_batch")
    loop: str = fresh_label(st, "count_active")
    next_batch: str = fresh_label(st, "count_next")
    offsets: str = fresh_label(st, "count_offsets")
    narrow: str = fresh_label(st, "count_narrow")
    reduce: str = fresh_label(st, "count_sum")
    regs: list[int] = count_regs(phases)
    win64: int = st.abi.win64
    if win64 == 1:
        if len(regs) == 0:
            return
        # Preserve Win64 callee-saved rsi/rdi in volatile r10/r11 (no rsp shift).
        emit2(st, "movq", "%rsi", "%r10")
        emit2(st, "movq", "%rdi", "%r11")
    emit2(st, "cmpl", "$0", "pa_cpu_avx2(%rip)")
    emit1(st, "je", scalar)
    emit2(st, "movq", cursor, "%rsi")
    emit2(st, "movq", limits[0], "%rcx")
    emit2(st, "movq", limits[1], "%rdx")
    emit2(st, "testq", "%rsi", "%rsi")
    emit1(st, "js", scalar)
    emit2(st, "cmpq", "$2147483647", "%rcx")
    emit1(st, "ja", scalar)
    emit2(st, "cmpq", "$8", "%rdx")
    emit1(st, "jl", scalar)
    emit2(st, "subq", "%rsi", "%rcx")
    emit2(st, "cmpq", "$16", "%rcx")
    emit1(st, "jl", scalar)
    abi_ro_section_begin(st)
    emit(st, "\t.p2align 5")
    emit(st, offsets + ":")
    emit(st, "\t.long 0, 1, 2, 3, 4, 5, 6, 7")
    abi_ro_section_end(st)
    if win64 == 1:
        emit1(st, "jmp", narrow)
    else:
        emit2(st, "cmpl", "$0", "pa_cpu_avx512(%rip)")
        emit1(st, "je", narrow if len(regs) > 0 else scalar)
        emit(st, "\tvpxorq %zmm31, %zmm31, %zmm31")
        emit(st, "\tmovq $1, %rax")
        emit(st, "\tvpbroadcastq %rax, %zmm2")
        emit(st, batch + ":")
        emit(st, "\tvmovd %esi, %xmm0")
        emit(st, "\tvpbroadcastd %xmm0, %ymm0")
        emit(st, "\tvpaddd " + offsets + "(%rip), %ymm0, %ymm0")
        emit(st, "\tvcvtdq2pd %ymm0, %zmm16")
        emit_count_ops(st, phases[0], [], 0)
        emit(st, "\tkxnorw %k1, %k1, %k1")
        emit2(st, "movq", "%rdx", "%rax")
        emit(st, loop + ":")
        emit_count_ops(st, phases[1], [], 1)
        emit(st, "\tkortestw %k1, %k1")
        emit1(st, "jz", next_batch)
        emit(st, "\tvpaddq %zmm2, %zmm31, %zmm31{%k1}")
        emit_count_ops(st, phases[2], [], 1)
        emit1(st, "decq", "%rax")
        emit1(st, "jne", loop)
        emit(st, next_batch + ":")
        emit2(st, "addq", "$8", "%rsi")
        emit2(st, "subq", "$8", "%rcx")
        emit2(st, "cmpq", "$8", "%rcx")
        emit1(st, "jg", batch)
        emit(st, "\tvextracti64x4 $1, %zmm31, %ymm1")
        emit(st, "\tvextracti64x4 $0, %zmm31, %ymm0")
        emit(st, "\tvpaddq %ymm1, %ymm0, %ymm0")
    if regs:
        emit1(st, "jmp", reduce)
        emit(st, narrow + ":")
        emit_count_four(st, phases, regs, offsets)
        emit(st, reduce + ":")
    emit(st, "\tvextracti128 $1, %ymm0, %xmm1")
    emit(st, "\tvpaddq %xmm0, %xmm1, %xmm0")
    emit(st, "\tvpsrldq $8, %xmm0, %xmm1")
    emit(st, "\tvpaddq %xmm1, %xmm0, %xmm0")
    emit(st, "\tvmovq %xmm0, %rax")
    emit(st, "\tvzeroupper")
    emit2(st, "addq", "%rax", total)
    emit2(st, "movq", "%rsi", cursor)
    emit(st, scalar + ":")
    if win64 == 1:
        emit2(st, "movq", "%r10", "%rsi")
        emit2(st, "movq", "%r11", "%rdi")
