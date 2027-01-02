# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


def gen_index_set_o2_fp_win64(st: EmitState, f: Func, ins: Inst, hk: int, done: str) -> None:
    # Win64 ABI variant: list=%rcx, idx=%rdx, value=%r8, kind=%r9.
    owned: str = fresh_label(st, "idxsowned")
    kfast: str = fresh_label(st, "idxskfast")
    emit2(st, "cmpq", "$0", o2i_mem_off("%rcx", 24))
    emit1(st, "je", kfast)
    emit2(st, "cmpq", "$4", o2i_mem_off("%rcx", 24))
    emit1(st, "jne", owned)
    emit(st, kfast + ":")
    emit2(st, "movq", o2i_mem_off("%rcx", 16), "%r10")
    emit2(st, "movsd", src_mop(f, st, ins.uses[2]), "%xmm0")
    emit2(st, "movsd", "%xmm0", o2i_mem_idx("%r10", "%rdx", 8))
    emit1(st, "jmp", done)
    emit(st, owned + ":")
    emit2(st, "movsd", src_mop(f, st, ins.uses[2]), "%xmm0")
    emit2(st, "movq", "%xmm0", "%r8")
    emit2(st, "movq", "$" + str(hk), "%r9")
    emit_machine_call(st, "pa_list_set")
    emit1(st, "jmp", done)
    emit(st, done + ":")


def gen_index_set_o2_win64(st: EmitState, f: Func, ins: Inst) -> None:
    # Win64 ABI variant: list=%rcx, idx=%rdx, value=%r8, kind=%r9,
    # data=%r10, old value=%r11, temp=%rax (all volatile on Win64).
    hk: int = idx_store_val_kind(f.types, f.vtypes[ins.uses[2]])
    fast: str = fresh_label(st, "idxsf")
    neg: str = fresh_label(st, "idxsneg")
    done: str = fresh_label(st, "idxsdone")
    slow: str = fresh_label(st, "idxsslow")
    k23: str = fresh_label(st, "idxsk23")
    k0cold: str = fresh_label(st, "idxsk0c")
    decunk: str = fresh_label(st, "idxsdu")
    decheap: str = fresh_label(st, "idxsdh")
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rcx")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rdx")
    emit2(st, "movq", o2i_mem_off("%rcx", 0), "%rax")
    emit2(st, "cmpq", "%rax", "%rdx")
    emit1(st, "jb", fast)
    emit2(st, "testq", "%rdx", "%rdx")
    emit1(st, "js", neg)
    emit1(st, "xorl", "%r8d, %r8d")
    emit2(st, "movq", "$" + str(hk), "%r9")
    emit_machine_call(st, "pa_list_set")
    emit(st, "\tud2")
    emit(st, neg + ":")
    emit2(st, "addq", "%rax", "%rdx")
    emit2(st, "cmpq", "%rax", "%rdx")
    emit1(st, "jb", fast)
    emit2(st, "movq", "%rax", "%rdx")
    emit1(st, "xorl", "%r8d, %r8d")
    emit2(st, "movq", "$" + str(hk), "%r9")
    emit_machine_call(st, "pa_list_set")
    emit(st, "\tud2")
    emit(st, fast + ":")
    if hk == 1 or hk == 2:
        emit1(st, "cmpl", "$0, pa_gc_incr_mark_fast(%rip)")
        emit1(st, "jne", slow)
    if is_fp_ty(f.vtypes[ins.uses[2]]) == 1:
        gen_index_set_o2_fp_win64(st, f, ins, hk, done)
        return
    if hk == 0:
        emit2(st, "cmpq", "$0", o2i_mem_off("%rcx", 24))
        emit1(st, "jne", k0cold)
    else:
        emit2(st, "movq", o2i_mem_off("%rcx", 24), "%rax")
        if hk == 2:
            emit2(st, "cmpq", "$2", "%rax")
            emit1(st, "jne", slow)
            emit2(st, "cmpq", "$0", o2i_mem_off("%rcx", 32))
            emit1(st, "jne", slow)
        else:
            emit2(st, "cmpq", "$0", "%rax")
            emit1(st, "je", slow)
            emit2(st, "cmpq", "$2", "%rax")
            emit1(st, "jae", k23)
    emit2(st, "movq", o2i_mem_off("%rcx", 16), "%r10")
    if hk != 0:
        emit2(st, "movq", o2i_mem_idx("%r10", "%rdx", 8), "%r11")
    emit2(st, "movq", src_mop(f, st, ins.uses[2]), "%rax")
    emit2(st, "movq", "%rax", o2i_mem_idx("%r10", "%rdx", 8))
    if hk == 2:
        emit1(st, "jmp", decunk)
    elif hk == 1:
        emit1(st, "jmp", decheap)
    else:
        emit1(st, "jmp", done)
    if hk == 0:
        emit(st, k0cold + ":")
        emit2(st, "movq", o2i_mem_off("%rcx", 24), "%rax")
        emit2(st, "cmpq", "$1", "%rax")
        emit1(st, "je", slow)
        emit1(st, "jmp", k23)
    if hk != 2:
        emit(st, k23 + ":")
        emit2(st, "cmpq", "$3", "%rax")
        emit1(st, "jae", slow)
        emit2(st, "movq", o2i_mem_off("%rcx", 16), "%r10")
        emit2(st, "movq", o2i_mem_idx("%r10", "%rdx", 8), "%r11")
        emit2(st, "movq", src_mop(f, st, ins.uses[2]), "%rax")
        emit2(st, "movq", "%rax", o2i_mem_idx("%r10", "%rdx", 8))
        emit2(st, "movq", o2i_mem_off("%rcx", 32), "%rax")
        emit2(st, "testq", "%rax", "%rax")
        emit(st, "jz " + decunk)
        emit2(st, "btsq" if hk == 1 else "btrq", "%rdx", "(%rax)")
        emit1(st, "jmp", decunk)
    emit(st, slow + ":")
    emit2(st, "movq", src_mop(f, st, ins.uses[2]), "%r8")
    emit2(st, "movq", "$" + str(hk), "%r9")
    emit_machine_call(st, "pa_list_set")
    emit1(st, "jmp", done)
    emit(st, decunk + ":")
    emit2(st, "movq", "%r11", "%rcx")
    emit_machine_call(st, "pa_rc_dec_unknown")
    emit1(st, "jmp", done)
    if hk == 1:
        emit(st, decheap + ":")
        emit2(st, "movq", "%r11", "%rcx")
        emit_machine_call(st, "pa_rc_dec")
    emit(st, done + ":")


# Dispatch entry selecting -O2 vs -O0 subscript lowering.
def gen_index_get_dispatch(st: EmitState, f: Func, ins: Inst) -> None:
    if f.plan.opt2 == 1:
        gen_index_get_o2(st, f, ins)
    else:
        gen_index_get(st, f, ins)

def gen_index_set_dispatch(st: EmitState, f: Func, ins: Inst) -> None:
    if f.plan.opt2 == 1:
        if st.abi.win64 == 1:
            gen_index_set_o2_win64(st, f, ins)
        else:
            gen_index_set_o2(st, f, ins)
    else:
        gen_index_set(st, f, ins)

# Fuse `ord(s[i])` when s is str and index result is single-use inside the same block
# immediately before pa_ord (and no promoted float slots exist, to keep spill masks aligned).
# Preserve label order (slow, done).
def o2_fuse_reads(st: EmitState, f: Func, b: Block, i: int) -> int:
    if f.plan.opt2 == 0:
        return 0
    if b.insts[i].op == "index.get.unchecked":
        if fold_index_or(st, f, b.insts, i):
            return 1
        return share_projections(st, f, b.insts, i)
    if len(f.fp_slots) > 0:
        return 0
    if i + 1 >= len(b.insts):
        return 0
    ins: Inst = b.insts[i]
    if ins.op != "index.get" or ins.dst < 0:
        return 0
    if len(ins.uses) < 2 or ins.uses[0] < 0 or ins.uses[0] >= len(f.vtypes):
        return 0
    if f.vtypes[ins.uses[0]] != "str":
        return 0
    if ins.dst >= len(f.use_count) or f.use_count[ins.dst] != 1:
        return 0
    if ins.dst < len(f.cross_block) and f.cross_block[ins.dst] != 0:
        return 0
    call: Inst = b.insts[i + 1]
    if call.op != "call.rt" or call.rt != "pa_ord" or call.dst < 0:
        return 0
    if len(call.uses) != 1 or call.uses[0] != ins.dst:
        return 0
    slow: str = fresh_label(st, "idxordslow")
    done: str = fresh_label(st, "idxorddone")
    set_loc(st, f, ins.line, ins.origin)
    comment(st, ins.text)
    comment(st, "ord(str[i]) -> fused char load")
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), abi_arg_i(st, 0))
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), abi_arg_i(st, 1))
    # Single unsigned compare guards both negative and out-of-bounds indices.
    emit2(st, "movq", o2i_mem0(abi_arg_i(st, 0)), "%rax")
    emit2(st, "cmpq", "%rax", abi_arg_i(st, 1))
    emit1(st, "jae", slow)
    emit2(st, "cmpq", o2i_mem_off(abi_arg_i(st, 0), 8), "%rax")
    emit1(st, "jne", slow)
    emit2(st, "movq", o2i_mem_off(abi_arg_i(st, 0), 24), "%r10")
    emit2(st, "movzbq", "(%r10," + abi_arg_i(st, 1) + ")", "%rax")
    so: list[str] = cold_begin(st, done)
    emit(st, slow + ":")
    # Slow path equivalent: s[i] -> ord(...).
    emit_machine_call(st, "pa_str_char_at")
    emit2(st, "movq", "%rax", abi_arg_i(st, 0))
    emit_machine_call(st, "pa_ord")
    cold_end(st, so, done)
    move_to(st, dst_mop(f, st, call.dst), "%rax")
    return 1


def fp_try_window(st: EmitState, m: Module, f: Func, b: Block, start: int, done: str) -> int:
    ins: list[Inst] = b.insts
    end: int = fp_window_end(ins, start)
    # fp_try_window only uses XMM0..2 and volatile GPR scratch, so it is safe
    # for Win64 too (unlike the vector templates that use nonvolatile XMM6..15).
    if end == start or not vec_c_func_gate_ok_core(m, f):
        return start
    obj: int = ins[start].sidx
    if obj < 0 or obj >= f.n_named or f.slot_ty[obj] != "list[float]" or ins[start].dst < 0:
        return start
    first: int = f.def_pos[ins[start].dst]
    last: int = first + end - start
    # Exactly one relative coordinate system: base + offset or index * stride + offset.
    # Float values have one local consumer. Reserve only XMM0..2, never the
    # XMM3..7 temporary pool or the registers used for promoted locals.
    offset: list[int] = neg_list(f.nv)
    location: list[str] = [""] * f.nv
    stride: int = 0
    scaled: int = -1
    plain_offsets: bool = False
    projecting: int = 1 if ins[end-1].op == "store.slot" else 0
    regs: list[int] = [-1, -1, -1]
    code: list[str] = []
    base: int = -1
    index_slot: int = -1
    fixed_max: int = -1
    rel_max: int = -1
    for i in range(start, end):
        x: Inst = ins[i]
        v: int = x.dst
        if v >= 0:
            if f.def_count[v] != 1 or f.first_use[v] < first:
                return start
            if f.last_use[v] >= last and (projecting == 0 or x.op != "bin.mul" or x.typ != "int"):
                return start
            if x.typ == "float" and f.use_count[v] != 1:
                return start
        elif x.op == "store.slot":
            s_out: int = x.sidx
            if s_out < 0 or s_out >= f.n_named or f.slot_ty[s_out] != "float" or len(x.uses) != 1:
                return start
            arg: int = x.uses[0]
            if arg < 0 or arg not in regs or f.vtypes[arg] != "float" or f.pin_entry[s_out] != "":
                return start
            dst_op: str = slot_mop(f, s_out)
            if vec_scratch_unsafe(dst_op) == 1 or is_gpr_opnd(dst_op):
                return start
            if location[arg] != dst_op:
                copy_op: str = "movapd" if fpslot_is_xmm(dst_op) else "movsd"
                code.append("\t" + copy_op + " " + location[arg] + ", " + dst_op)
            for used in range(3):
                if regs[used] == arg:
                    regs[used] = -1
            continue
        elif x.op != "index.set":
            return start
        if x.op == "const.int":
            # Its uses must stay inside the window; consumers read cdef_val.
            continue
        if x.op == "load.slot":
            s: int = x.sidx
            if s < 0 or s >= f.n_named or f.pin_entry[s] != "" or f.slot_ty[s] != x.typ:
                return start
            if s == obj:
                location[v] = "list"
            elif x.typ == "float":
                if projecting == 1:
                    return start
                location[v] = slot_mop(f, s)
                if is_gpr_opnd(location[v]) or vec_scratch_unsafe(location[v]) == 1:
                    return start
            elif x.typ == "int":
                # With no calls or slot writes repeated reads are equivalent.
                if base >= 0 or (index_slot >= 0 and index_slot != s):
                    return start
                index_slot = s
                location[v] = "index"
            else:
                return start
            continue
        if len(x.uses) < 2:
            return start
        a: int = x.uses[0]
        c: int = x.uses[1]
        if a < 0 or c < 0:
            return start
        if x.op == "bin.mul" and x.typ == "int":
            if scaled >= 0 or plain_offsets or location[a] != "index" or f.use_count[a] != 1:
                return start
            stride = f.cdef_val[c]
            if stride <= 0 or stride > 2147483647 or f.def_count[c] != 1:
                return start
            scaled = v
            offset[v] = 0
            continue
        if x.op == "bin.add" and x.typ == "int":
            if f.cdef_val[c] < 0 or f.cdef_val[c] > 1048576 or f.def_count[a] != 1 or f.def_count[c] != 1 or f.vtypes[a] != "int":
                return start
            if scaled >= 0:
                if a != scaled:
                    return start
            elif location[a] != "index":
                if index_slot >= 0 or f.def_pos[a] >= first or (base >= 0 and base != a):
                    return start
                base = a
            if scaled < 0:
                plain_offsets = True
            offset[v] = f.cdef_val[c]
            continue
        if x.op == "index.get" or x.op == "index.set":
            if location[a] != "list" or f.vtypes[c] != "int" or f.def_count[c] != 1:
                return start
            addr: str = ""
            if f.cdef_val[c] >= 0 and f.cdef_val[c] <= 1048576:
                if f.cdef_val[c] > fixed_max:
                    fixed_max = f.cdef_val[c]
                addr = str(8 * f.cdef_val[c]) + "(%rdx)"
            elif offset[c] >= 0:
                if offset[c] > rel_max:
                    rel_max = offset[c]
                addr = str(8 * offset[c]) + "(%rcx)"
            else:
                return start
            if x.op == "index.set":
                if len(x.uses) != 3 or x.uses[2] < 0:
                    return start
                value: int = x.uses[2]
                if f.vtypes[value] != "float" or not fpslot_is_xmm(location[value]):
                    return start
                code.append("\tmovsd " + location[value] + ", " + addr)
                for r in range(3):
                    if regs[r] == value:
                        regs[r] = -1
                continue
            if x.typ != "float":
                return start
            location[v] = addr
            if fp_delay_read(f, ins, i, end, projecting):
                continue
        else:
            if x.typ != "float" or f.vtypes[a] != "float" or f.vtypes[c] != "float":
                return start
            # A loop-invariant scalar may have been hoisted out of this
            # block. Only read its unaliased stack home, never scratch XMM.
            if projecting == 0:
                for u in x.uses:
                    if (location[u] == "" and f.def_count[u] == 1 and f.def_pos[u] < first and
                            f.cross_block[u] == 1 and is_mem(vreg_mop(f, u)) and
                            src_mop(f, st, u) == vreg_mop(f, u)):
                        location[u] = vreg_mop(f, u)
            if location[a] == "" or location[c] == "":
                return start
        free: int = -1
        for candidate in range(3):
            if x.op != "index.get" and regs[candidate] == a:
                free = candidate
                break
            if regs[candidate] < 0 and free < 0:
                free = candidate
        if free < 0:
            return start
        dst: str = "%xmm" + str(free)
        if projecting == 1 and i+1 < end:
            dst = fp_window_dst(f, ins[i+1], v, dst)
        if x.op == "index.get":
            code.append("\tmovsd " + location[v] + ", " + dst)
        else:
            if location[a] != dst:
                # A register MOVSD merges the stale high lane, creating a
                # false dependency. Memory operands must still read 8 bytes.
                copy: str = "movapd" if fpslot_is_xmm(location[a]) else "movsd"
                code.append("\t" + copy + " " + location[a] + ", " + dst)
            op: str = "addsd"
            if x.op == "bin.sub":
                op = "subsd"
            elif x.op == "bin.mul":
                op = "mulsd"
            code.append("\t" + op + " " + location[c] + ", " + dst)
            for right in range(3):
                if regs[right] == c:
                    regs[right] = -1
        regs[free] = v
        location[v] = dst
    if scaled >= 0 and (rel_max < 0 or vec_scratch_unsafe(vreg_mop(f, scaled)) == 1):
        return start
    if projecting == 1 and rel_max < 0 and fixed_max < 0:
        return start
    obj_op: str = slot_mop(f, obj)
    if vec_scratch_unsafe(obj_op) == 1:
        return start
    index_op: str = ""
    if rel_max >= 0:
        if index_slot >= 0:
            index_op = slot_mop(f, index_slot)
        else:
            index_op = src_mop(f, st, base)
        if vec_scratch_unsafe(index_op) == 1:
            return start
    pack_req: int = 0
    packed_hit: int = 0
    if projecting == 0:
        packed: tuple[list[str], int] = fp_pack_window(f, st, ins, start, end, obj, base, scaled)
        if len(packed[0]) > 0:
            code = packed[0]
            pack_req = packed[1]
            packed_hit = 1
    if st.vect_dbg != 0:
        if packed_hit != 0:
            code.insert(0, "\t# FPWIN packed window")
        else:
            st.fpwin_scalar += 1
            code.insert(0, "\t# FPWIN scalar window")
    slow: str = fresh_label(st, "fp_check")
    emit2(st, "movq", obj_op, "%rdx")
    emit2(st, "testq", "%rdx", "%rdx")
    emit1(st, "jz", slow)
    emit2(st, "cmpq", "$4", "24(%rdx)")
    emit1(st, "jne", slow)
    emit2(st, "movq", "(%rdx)", "%rax")
    if fixed_max >= 0:
        emit2(st, "cmpq", "$" + str(fixed_max), "%rax")
        emit1(st, "jle", slow)
    if rel_max >= 0:
        emit2(st, "movq", index_op, "%rcx")
        if scaled >= 0:
            emit2(st, "imulq", "$" + str(stride), "%rcx")
            emit1(st, "jo", slow)
        emit2(st, "testq", "%rcx", "%rcx")
        emit1(st, "js", slow)
        if pack_req > 0:
            emit2(st, "cmpq", "$" + str(pack_req), "%rcx")
            emit1(st, "jl", slow)
        emit2(st, "subq", "%rcx", "%rax")
        emit2(st, "cmpq", "$" + str(rel_max), "%rax")
        emit1(st, "jle", slow)
    emit2(st, "movq", "16(%rdx)", "%rdx")
    if rel_max >= 0:
        if scaled >= 0 and f.last_use[scaled] >= last:
            move_to(st, vreg_mop(f, scaled), "%rcx")
        emit2(st, "leaq", "(%rdx,%rcx,8)", "%rcx")
    # No reorder across a store, even for overlapping fixed/relative addresses.
    for line in code:
        emit(st, line)
    emit1(st, "jmp", done)
    emit(st, slow + ":")
    return end

# Keep a dying left operand in place. The scalar tail never reassociates.
def fold_temp(f: Func, live: list[int], lhs: int, pos: int) -> int:
    free: int = -1
    for k, item in enumerate(live):
        v: int = item
        if v < 0 or f.last_use[v] < pos:
            if free < 0:
                free = k
        elif v == lhs and f.last_use[v] == pos:
            return k
    return free


def try_ordered_reduction(st: EmitState, f: Func, b: Block, bi: int, p: FoldPlan) -> int:
    rows: list[Inst] = b.insts
    combine: Inst = rows[p.combine]
    if combine.op not in ["bin.add", "bin.sub"] or len(combine.uses) != 2:
        return 0
    if not fold_external(f, bi, p, p.bound, "int"):
        return 0
    cursor: str = slot_mop(f, p.cursor)
    sum_op: str = slot_mop(f, p.acc)
    limit: str = src_mop(f, st, p.bound)
    if limit == cursor or vec_scratch_unsafe(limit) == 1:
        return 0
    acc_value: int = -1
    array: int = -1
    for ix in range(p.combine):
        ins: Inst = rows[ix]
        if ins.dst < 0:
            return 0
        if ins.op == "load.slot" and ins.sidx == p.acc and ins.typ == "float":
            if acc_value >= 0 or not single_use_in_block(f, ins.dst):
                return 0
            acc_value = ins.dst
        if ins.op == "index.get":
            if len(ins.uses) != 2 or ins.typ != "float" or ins.uses[0] < 0:
                return 0
            if array >= 0 and ins.uses[0] != array:
                return 0
            array = ins.uses[0]
    if acc_value < 0 or combine.uses[0] != acc_value or not fold_external(f, bi, p, array, "list[float]"):
        return 0
    src: str = src_mop(f, st, array)
    if src == cursor or vec_scratch_unsafe(src) == 1:
        return 0
    # The complete effect whitelist and register budget must succeed before
    # emitting anything. On failure leave the ordinary body untouched.
    code: list[str] = []
    loc: list[str] = [""] * f.nv
    words: list[str] = ["%rax", "%rdx"]
    floats: list[str] = ["%xmm1", "%xmm2"]
    integers: list[int] = [-1, -1]
    doubles: list[int] = [-1, -1]
    for i in range(p.combine):
        x: Inst = rows[i]
        v: int = x.dst
        if v == acc_value:
            continue
        if x.op == "load.slot" and x.sidx == p.cursor and x.typ == "int":
            loc[v] = "%rsi"
            continue
        if x.op == "index.get":
            if x.uses[1] < 0 or loc[x.uses[1]] != "%rsi":
                return 0
            loc[v] = "(%rdi,%rsi,8)"
            continue
        pos: int = f.def_pos[v]
        if x.op == "mov" and x.typ == "float" and len(x.uses) == 1:
            parent: int = x.uses[0]
            if parent < 0 or loc[parent] == "" or f.vtypes[parent] != "float" or f.last_use[parent] != pos:
                return 0
            for t in range(2):
                if doubles[t] == parent:
                    doubles[t] = v
            loc[v] = loc[parent]
            continue
        if x.op == "convert" and x.typ == "float" and len(x.uses) == 1:
            source: int = x.uses[0]
            if source < 0 or loc[source] == "" or f.vtypes[source] != "int":
                return 0
            free: int = fold_temp(f, doubles, -1, pos)
            if free < 0:
                return 0
            doubles[free] = v
            loc[v] = floats[free]
            code.append("\txorpd " + loc[v] + ", " + loc[v])
            code.append("\tcvtsi2sdq " + loc[source] + ", " + loc[v])
            continue
        if len(x.uses) != 2 or x.typ not in ["int", "float"]:
            return 0
        for arg in x.uses:
            if arg < 0 or f.vtypes[arg] != x.typ:
                return 0
            if loc[arg] == "":
                if not fold_external(f, bi, p, arg, x.typ):
                    return 0
                loc[arg] = src_mop(f, st, arg)
                if loc[arg] == cursor or loc[arg] == sum_op or vec_scratch_unsafe(loc[arg]) != 0:
                    return 0
        left: int = x.uses[0]
        right: int = x.uses[1]
        rhs: str = loc[right]
        if x.typ == "int":
            reg: int = fold_temp(f, integers, left, pos)
            if reg < 0:
                return 0
            integers[reg] = v
            dest: str = words[reg]
            if x.op in ["bin.add", "bin.sub", "bin.mul"]:
                op: str = bin_mnem(x.ival)
            elif x.op == "bin.floordiv":
                shift: int = vec_c_pow2_shift(f, right)
                if shift < 0:
                    return 0
                op = "sarq"
                rhs = "$" + str(shift)
            else:
                return 0
            if loc[left] != dest:
                code.append("\tmovq " + loc[left] + ", " + dest)
        else:
            reg = fold_temp(f, doubles, left, pos)
            if reg < 0:
                return 0
            doubles[reg] = v
            dest = floats[reg]
            if x.op == "bin.add":
                op = "addsd"
            elif x.op == "bin.sub":
                op = "subsd"
            elif x.op == "bin.mul":
                op = "mulsd"
            elif x.op == "bin.div":
                op = "divsd"
            else:
                return 0
            if loc[left] != dest:
                code.append("\tmovsd " + loc[left] + ", " + dest)
        loc[v] = dest
        code.append("\t" + op + " " + rhs + ", " + dest)
    term: int = combine.uses[1]
    if term < 0 or f.vtypes[term] != "float" or loc[term] == "" or len(code) == 0:
        return 0
    code.append(("\taddsd " if combine.op == "bin.add" else "\tsubsd ") + loc[term] + ", %xmm0")
    slow: str = fresh_label(st, "fp_fallback")
    loop: str = fresh_label(st, "fp_reduce")
    emit2(st, "movq", cursor, "%rsi")
    emit2(st, "movq", limit, "%rcx")
    emit2(st, "testq", "%rsi", "%rsi")
    emit1(st, "js", slow)
    emit2(st, "cmpq", "%rcx", "%rsi")
    emit1(st, "jge", slow)
    emit2(st, "movq", src, "%rdi")
    emit2(st, "testq", "%rdi", "%rdi")
    emit1(st, "jz", slow)
    emit2(st, "cmpq", "%rcx", "(%rdi)")
    emit1(st, "jl", slow)
    emit2(st, "movq", "16(%rdi)", "%rdi")
    move_fp(st, "%xmm0", sum_op)
    done: str = fresh_label(st, "fp_done")
    pack_weighted_sum(st, f, b, bi, p, loc, loop, done)
    emit(st, loop + ":")
    for line in code:
        emit(st, line)
    emit1(st, "incq", "%rsi")
    emit2(st, "cmpq", "%rcx", "%rsi")
    emit1(st, "jl", loop)
    emit(st, done + ":")
    move_fp(st, sum_op, "%xmm0")
    emit2(st, "movq", "%rsi", cursor)
    emit1(st, "jmp", block_label(f.idx, p.cond))
    emit(st, slow + ":")
    return 1


def buf_axpy_scratch_unsafe(op: str) -> int:
    if len(op) == 0 or op[0] != "%":
        return 0
    if op in ("%rax", "%rcx", "%rdx", "%r8", "%r9", "%r10", "%r11"):
        return 1
    if op in ("%xmm0", "%xmm1", "%xmm2"):
        return 1
    return 0


def buf_axpy_inv_op(f: Func, st: EmitState, v: int, bi: int, cond_bi: int,
                    j_slot: int, is_fp: int) -> str:
    # Return operand string for a loop-invariant vreg (or "" if unsafe/variant).
    if v < 0 or v >= f.nv:
        return ""
    if f.def_count[v] == 1:
        db: int = f.def_block[v]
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
                    iv: int = di.ival
                    if iv >= -2147483648 and iv <= 2147483647:
                        return "$" + str(iv)
                    return ""
                if di.op == "load.slot" and di.sidx >= 0 and di.sidx < f.n_named:
                    if di.sidx != j_slot and not vec_func_slot_addressed(f, di.sidx):
                        sm: str = slot_mop(f, di.sidx)
                        if sm != "" and buf_axpy_scratch_unsafe(sm) == 0:
                            return sm
                    return ""
        if db == bi or db == cond_bi:
            return ""
    if f.def_block[v] == bi or f.def_block[v] == cond_bi:
        return ""
    op: str = vreg_mop(f, v)
    if op == "" or buf_axpy_scratch_unsafe(op) != 0:
        return ""
    return op


def buf_axpy_slot_of_def(f: Func, b: Block, v: int) -> int:
    # If v is defined inside b as a load.slot, return its slot index; else -1.
    for ins in b.insts:
        if ins.dst == v:
            if ins.op == "load.slot" and ins.sidx >= 0 and ins.sidx < f.n_named:
                return ins.sidx
            return -1
    return -1


def buf_axpy_def_in_block(b: Block, v: int) -> int:
    i: int = 0
    while i < len(b.insts):
        if b.insts[i].dst == v:
            return i
        i += 1
    return -1


def buf_axpy_parse_idx(f: Func, st: EmitState, b: Block, bi: int, cond_bi: int,
                       j_slot: int, idx_v: int) -> tuple[int, str]:
    # Accept j or (inv_off + j) or (j + inv_off). Returns (ok, off_op).
    js: int = buf_axpy_slot_of_def(f, b, idx_v)
    if js == j_slot:
        return (1, "$0")
    di: int = buf_axpy_def_in_block(b, idx_v)
    if di < 0:
        return (0, "")
    ins: Inst = b.insts[di]
    if ins.op != "bin.add" or len(ins.uses) != 2:
        return (0, "")
    u0: int = ins.uses[0]
    u1: int = ins.uses[1]
    if buf_axpy_slot_of_def(f, b, u1) == j_slot:
        op0: str = buf_axpy_inv_op(f, st, u0, bi, cond_bi, j_slot, 0)
        if op0 != "":
            return (1, op0)
    if buf_axpy_slot_of_def(f, b, u0) == j_slot:
        op1: str = buf_axpy_inv_op(f, st, u1, bi, cond_bi, j_slot, 0)
        if op1 != "":
            return (1, op1)
    return (0, "")


def o2_buf_axpy_try(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> int:
    # Version a buffer[float] AXPY inner loop (dst[d+j] = dst[d+j] +/- alpha * src[s+j])
    # with hoisted magic/elem_kind/bounds/overlap guards and strict-IEEE SSE2/AVX2 paths.
    if m.plan.opt2 != 1 or f.is_gen != 0 or f.is_gen_wrapper != 0:
        return 0
    if m.tags_on == 1 or m.types.tagged == 1:
        return 0
    if f.idx >= 0 and f.idx < len(m.handler_flags) and m.handler_flags[f.idx] != 0:
        return 0
    ins: list[Inst] = b.insts
    nins: int = len(ins)
    if nins < 10 or nins > 32:
        return 0
    last: Inst = ins[nins - 1]
    if last.op != "jump":
        return 0
    cond_bi: int = last.tgt
    if cond_bi < 0 or cond_bi >= len(f.blocks) or cond_bi == bi:
        return 0
    cins: list[Inst] = f.blocks[cond_bi].insts
    if len(cins) != 3:
        return 0
    if cins[0].op != "load.slot" or cins[1].op != "cmp.lt" or cins[2].op != "branch":
        return 0
    j_slot: int = cins[0].sidx
    if j_slot < 0 or j_slot >= f.n_named or f.slot_ty[j_slot] != "int":
        return 0
    if vec_func_slot_addressed(f, j_slot):
        return 0
    if len(cins[1].uses) != 2 or cins[1].uses[0] != cins[0].dst:
        return 0
    if len(cins[2].uses) != 1 or cins[2].uses[0] != cins[1].dst or cins[2].tgt != bi:
        return 0
    j_mop: str = slot_mop(f, j_slot)
    if j_mop == "" or buf_axpy_scratch_unsafe(j_mop) != 0:
        return 0
    limit_op: str = buf_axpy_inv_op(f, st, cins[1].uses[1], bi, cond_bi, j_slot, 0)
    if limit_op == "":
        return 0
    # Inspect body: only pure loads/const/bin.add/bin.sub/bin.mul, 1 store.slot(j),
    # 2 pa_buffer_get_f64, 1 pa_buffer_set_f64, ending with jump.
    store_j_i: int = -1
    set_i: int = -1
    gets: list[int] = []
    i: int = 0
    while i < nins - 1:
        x: Inst = ins[i]
        op: str = x.op
        if op == "store.slot":
            if store_j_i >= 0 or x.sidx != j_slot or len(x.uses) != 1:
                return 0
            store_j_i = i
        elif op == "call.rt":
            if x.rt in ("pa_buffer_get_f64", "pa_buffer_get_f64_h", "pa_buffer_get_f64_u") and len(x.uses) in (2, 4) and x.dst >= 0:
                gets.append(i)
            elif x.rt in ("pa_buffer_set_f64", "pa_buffer_set_f64_h", "pa_buffer_set_f64_u") and len(x.uses) in (3, 5):
                if set_i >= 0:
                    return 0
                set_i = i
            else:
                return 0
        elif op not in ("load.slot", "const.int", "bin.add", "bin.sub", "bin.mul"):
            return 0
        i += 1
    if store_j_i < 0 or set_i < 0 or len(gets) != 2:
        return 0
    if store_j_i <= set_i or store_j_i <= gets[0] or store_j_i <= gets[1]:
        return 0
    # Verify j_slot increment is j + 1.
    inc_v: int = ins[store_j_i].uses[0]
    inc_i: int = buf_axpy_def_in_block(b, inc_v)
    if inc_i < 0:
        return 0
    inc_ins: Inst = ins[inc_i]
    if inc_ins.op != "bin.add" or len(inc_ins.uses) != 2:
        return 0
    u_jl: int = inc_ins.uses[0]
    u_one: int = inc_ins.uses[1]
    if buf_axpy_slot_of_def(f, b, u_jl) != j_slot:
        return 0
    if u_one < 0 or u_one >= len(f.cdef_val) or f.cdef_val[u_one] != 1:
        return 0
    # Verify set = dst[d_idx] <- sum_v, and match dst_get / src_get.
    set_ins: Inst = ins[set_i]
    dst_slot: int = buf_axpy_slot_of_def(f, b, set_ins.uses[0])
    if dst_slot < 0 or dst_slot == j_slot or vec_func_slot_addressed(f, dst_slot):
        return 0
    if f.slot_ty[dst_slot] != "buffer[float]":
        return 0
    d_idx_v: int = set_ins.uses[1]
    sum_v: int = set_ins.uses[2]
    d_get: Inst = ins[gets[0]]
    s_get: Inst = ins[gets[1]]
    if buf_axpy_slot_of_def(f, b, d_get.uses[0]) != dst_slot or d_get.uses[1] != d_idx_v:
        d_get = ins[gets[1]]
        s_get = ins[gets[0]]
        if buf_axpy_slot_of_def(f, b, d_get.uses[0]) != dst_slot or d_get.uses[1] != d_idx_v:
            return 0
    src_slot: int = buf_axpy_slot_of_def(f, b, s_get.uses[0])
    if src_slot < 0 or src_slot == j_slot or vec_func_slot_addressed(f, src_slot):
        return 0
    if f.slot_ty[src_slot] != "buffer[float]":
        return 0
    d_parsed: tuple[int, str] = buf_axpy_parse_idx(f, st, b, bi, cond_bi, j_slot, d_idx_v)
    if d_parsed[0] == 0:
        return 0
    s_parsed: tuple[int, str] = buf_axpy_parse_idx(f, st, b, bi, cond_bi, j_slot, s_get.uses[1])
    if s_parsed[0] == 0:
        return 0
    dst_mop_s: str = slot_mop(f, dst_slot)
    src_mop_s: str = slot_mop(f, src_slot)
    if dst_mop_s == "" or src_mop_s == "":
        return 0
    if buf_axpy_scratch_unsafe(dst_mop_s) != 0 or buf_axpy_scratch_unsafe(src_mop_s) != 0:
        return 0
    # Verify sum_v = d_get +/- (alpha * s_get).
    sum_i: int = buf_axpy_def_in_block(b, sum_v)
    if sum_i < 0:
        return 0
    sum_ins: Inst = ins[sum_i]
    if sum_ins.op not in ("bin.add", "bin.sub") or sum_ins.typ != "float" or len(sum_ins.uses) != 2:
        return 0
    is_sub: int = 1 if sum_ins.op == "bin.sub" else 0
    mul_v: int = -1
    if sum_ins.uses[0] == d_get.dst:
        mul_v = sum_ins.uses[1]
    elif is_sub == 0 and sum_ins.uses[1] == d_get.dst:
        mul_v = sum_ins.uses[0]
    else:
        return 0
    mul_i: int = buf_axpy_def_in_block(b, mul_v)
    if mul_i < 0:
        return 0
    mul_ins: Inst = ins[mul_i]
    if mul_ins.op != "bin.mul" or mul_ins.typ != "float" or len(mul_ins.uses) != 2:
        return 0
    alpha_v: int = -1
    if mul_ins.uses[0] == s_get.dst:
        alpha_v = mul_ins.uses[1]
    elif mul_ins.uses[1] == s_get.dst:
        alpha_v = mul_ins.uses[0]
    else:
        return 0
    alpha_op: str = buf_axpy_inv_op(f, st, alpha_v, bi, cond_bi, j_slot, 1)
    if alpha_op == "":
        return 0
    # Reject if any instruction after set_i writes or calls, or if d_get/s_get/sum_v escape.
    if f.use_count[d_get.dst] != 1 or f.use_count[s_get.dst] != 1:
        return 0
    if f.use_count[mul_v] != 1 or f.use_count[sum_v] != 1:
        return 0
    # Emit hoisted guards + AVX2/SSE2 strict-IEEE AXPY + scalar tail.
    slow: str = fresh_label(st, "axpyslow")
    alias_ok: str = fresh_label(st, "axpyok")
    avx_loop: str = fresh_label(st, "axpyavx")
    avx_check: str = fresh_label(st, "axpyavxchk")
    avx_4: str = fresh_label(st, "axpyavx4")
    avx_end: str = fresh_label(st, "axpyavxend")
    sse_check: str = fresh_label(st, "axpyssechk")
    sse_loop: str = fresh_label(st, "axpysse")
    sse_2: str = fresh_label(st, "axpysse2")
    tail_chk: str = fresh_label(st, "axpytailchk")
    tail_loop: str = fresh_label(st, "axpytail")
    done: str = fresh_label(st, "axpydone")
    vec_add: str = "subpd" if is_sub == 1 else "addpd"
    sc_add: str = "subsd" if is_sub == 1 else "addsd"
    v_add: str = "vsubpd" if is_sub == 1 else "vaddpd"
    emit(st, "\t# VECT buf_axpy: hoisted PaBuffer guards + strict-IEEE SSE2/AVX2")
    # Check count = limit - j0 > 0 (overflow-safe).
    emit2(st, "movq", j_mop, "%r11")
    emit2(st, "movq", limit_op, "%rcx")
    emit2(st, "subq", "%r11", "%rcx")
    emit1(st, "jo", slow)
    emit1(st, "jle", slow)
    # Check dst buffer header (magic +0, data +8, len +16, elem_kind +24).
    emit2(st, "movq", dst_mop_s, "%r8")
    emit2(st, "testq", "%r8", "%r8")
    emit1(st, "je", slow)
    emit1(st, "movabsq", "$0x4255464600000001, %rax")
    emit2(st, "cmpq", "%rax", "(%r8)")
    emit1(st, "jne", slow)
    emit2(st, "cmpq", "$0", "24(%r8)")
    emit1(st, "jne", slow)
    emit2(st, "movq", d_parsed[1], "%rdx")
    emit2(st, "addq", "%r11", "%rdx")
    emit1(st, "jo", slow)
    emit2(st, "movq", "16(%r8)", "%r10")
    emit2(st, "cmpq", "%r10", "%rdx")
    emit1(st, "jae", slow)
    emit2(st, "subq", "%rdx", "%r10")
    emit2(st, "cmpq", "%r10", "%rcx")
    emit1(st, "ja", slow)
    emit2(st, "movq", "8(%r8)", "%r8")
    emit2(st, "leaq", "(%r8,%rdx,8)", "%r8")
    # Check src buffer header.
    emit2(st, "movq", src_mop_s, "%r9")
    emit2(st, "testq", "%r9", "%r9")
    emit1(st, "je", slow)
    emit2(st, "cmpq", "%rax", "(%r9)")
    emit1(st, "jne", slow)
    emit2(st, "cmpq", "$0", "24(%r9)")
    emit1(st, "jne", slow)
    emit2(st, "movq", s_parsed[1], "%rdx")
    emit2(st, "addq", "%r11", "%rdx")
    emit1(st, "jo", slow)
    emit2(st, "movq", "16(%r9)", "%r10")
    emit2(st, "cmpq", "%r10", "%rdx")
    emit1(st, "jae", slow)
    emit2(st, "subq", "%rdx", "%r10")
    emit2(st, "cmpq", "%r10", "%rcx")
    emit1(st, "ja", slow)
    emit2(st, "movq", "8(%r9)", "%r9")
    emit2(st, "leaq", "(%r9,%rdx,8)", "%r9")
    # Allow exact same start address or strictly disjoint ranges.
    emit2(st, "cmpq", "%r9", "%r8")
    emit1(st, "je", alias_ok)
    emit2(st, "leaq", "(%r8,%rcx,8)", "%rax")
    emit2(st, "cmpq", "%r9", "%rax")
    emit1(st, "jbe", alias_ok)
    emit2(st, "leaq", "(%r9,%rcx,8)", "%rax")
    emit2(st, "cmpq", "%r8", "%rax")
    emit1(st, "ja", slow)
    emit(st, alias_ok + ":")
    # Load alpha into xmm2 (volatile on both Win64 and SysV).
    if len(alpha_op) > 4 and alpha_op[0:4] == "%xmm":
        emit2(st, "movapd", alpha_op, "%xmm2")
    else:
        emit2(st, "movsd", alpha_op, "%xmm2")
    # Runtime AVX2 dispatch (ymm0-2 are volatile on Win64 and SysV).
    emit2(st, "cmpl", "$0", "pa_cpu_avx2(%rip)")
    emit1(st, "je", sse_check)
    emit2(st, "cmpq", "$4", "%rcx")
    emit1(st, "jl", sse_check)
    emit2(st, "vbroadcastsd", "%xmm2", "%ymm2")
    emit2(st, "cmpq", "$8", "%rcx")
    emit1(st, "jl", avx_check)
    emit(st, "\t.p2align 4")
    emit(st, avx_loop + ":")
    emit2(st, "vmovupd", "(%r9)", "%ymm0")
    emit(st, "\tvmulpd %ymm2, %ymm0, %ymm0")
    emit2(st, "vmovupd", "(%r8)", "%ymm1")
    emit(st, "\t" + v_add + " %ymm0, %ymm1, %ymm1")
    emit(st, "\tvmovupd %ymm1, (%r8)")
    emit2(st, "vmovupd", "32(%r9)", "%ymm0")
    emit(st, "\tvmulpd %ymm2, %ymm0, %ymm0")
    emit2(st, "vmovupd", "32(%r8)", "%ymm1")
    emit(st, "\t" + v_add + " %ymm0, %ymm1, %ymm1")
    emit(st, "\tvmovupd %ymm1, 32(%r8)")
    emit2(st, "addq", "$64", "%r9")
    emit2(st, "addq", "$64", "%r8")
    emit2(st, "subq", "$8", "%rcx")
    emit2(st, "cmpq", "$8", "%rcx")
    emit1(st, "jge", avx_loop)
    emit(st, avx_check + ":")
    emit2(st, "cmpq", "$4", "%rcx")
    emit1(st, "jl", avx_end)
    emit(st, avx_4 + ":")
    emit2(st, "vmovupd", "(%r9)", "%ymm0")
    emit(st, "\tvmulpd %ymm2, %ymm0, %ymm0")
    emit2(st, "vmovupd", "(%r8)", "%ymm1")
    emit(st, "\t" + v_add + " %ymm0, %ymm1, %ymm1")
    emit(st, "\tvmovupd %ymm1, (%r8)")
    emit2(st, "addq", "$32", "%r9")
    emit2(st, "addq", "$32", "%r8")
    emit2(st, "subq", "$4", "%rcx")
    emit(st, avx_end + ":")
    emit(st, "\tvzeroupper")
    emit(st, sse_check + ":")
    emit2(st, "cmpq", "$2", "%rcx")
    emit1(st, "jl", tail_chk)
    emit2(st, "unpcklpd", "%xmm2", "%xmm2")
    emit2(st, "cmpq", "$4", "%rcx")
    emit1(st, "jl", sse_2)
    emit(st, "\t.p2align 4")
    emit(st, sse_loop + ":")
    emit2(st, "movupd", "(%r9)", "%xmm0")
    emit2(st, "mulpd", "%xmm2", "%xmm0")
    emit2(st, "movupd", "(%r8)", "%xmm1")
    emit2(st, vec_add, "%xmm0", "%xmm1")
    emit2(st, "movupd", "%xmm1", "(%r8)")
    emit2(st, "movupd", "16(%r9)", "%xmm0")
    emit2(st, "mulpd", "%xmm2", "%xmm0")
    emit2(st, "movupd", "16(%r8)", "%xmm1")
    emit2(st, vec_add, "%xmm0", "%xmm1")
    emit2(st, "movupd", "%xmm1", "16(%r8)")
    emit2(st, "addq", "$32", "%r9")
    emit2(st, "addq", "$32", "%r8")
    emit2(st, "subq", "$4", "%rcx")
    emit2(st, "cmpq", "$4", "%rcx")
    emit1(st, "jge", sse_loop)
    emit(st, sse_2 + ":")
    emit2(st, "cmpq", "$2", "%rcx")
    emit1(st, "jl", tail_chk)
    emit2(st, "movupd", "(%r9)", "%xmm0")
    emit2(st, "mulpd", "%xmm2", "%xmm0")
    emit2(st, "movupd", "(%r8)", "%xmm1")
    emit2(st, vec_add, "%xmm0", "%xmm1")
    emit2(st, "movupd", "%xmm1", "(%r8)")
    emit2(st, "addq", "$16", "%r9")
    emit2(st, "addq", "$16", "%r8")
    emit2(st, "subq", "$2", "%rcx")
    emit(st, tail_chk + ":")
    emit2(st, "testq", "%rcx", "%rcx")
    emit1(st, "jle", done)
    emit(st, tail_loop + ":")
    emit2(st, "movsd", "(%r9)", "%xmm0")
    emit2(st, "mulsd", "%xmm2", "%xmm0")
    emit2(st, "movsd", "(%r8)", "%xmm1")
    emit2(st, sc_add, "%xmm0", "%xmm1")
    emit2(st, "movsd", "%xmm1", "(%r8)")
    emit2(st, "addq", "$8", "%r9")
    emit2(st, "addq", "$8", "%r8")
    emit1(st, "decq", "%rcx")
    emit1(st, "jne", tail_loop)
    emit(st, done + ":")
    if is_mem(limit_op) and is_mem(j_mop):
        emit2(st, "movq", limit_op, "%rax")
        emit2(st, "movq", "%rax", j_mop)
    else:
        emit2(st, "movq", limit_op, j_mop)
    emit1(st, "jmp", block_label(f.idx, cond_bi))
    emit(st, slow + ":")
    return 1


def o2_buf_i32_fill_try(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> int:
    # Hoist PaBuffer header/bounds checks out of a strided buffer[int] fill loop:
    #   while j <= limit (or < limit): buf[j] = val; j += step
    if m.plan.opt2 != 1 or f.is_gen != 0 or f.is_gen_wrapper != 0:
        return 0
    if m.tags_on == 1 or m.types.tagged == 1:
        return 0
    if f.idx >= 0 and f.idx < len(m.handler_flags) and m.handler_flags[f.idx] != 0:
        return 0
    ins: list[Inst] = b.insts
    nins: int = len(ins)
    if nins < 5 or nins > 12:
        return 0
    if ins[nins - 1].op != "jump":
        return 0
    cond_bi: int = ins[nins - 1].tgt
    if cond_bi < 0 or cond_bi >= len(f.blocks) or cond_bi == bi:
        return 0
    cins: list[Inst] = f.blocks[cond_bi].insts
    if len(cins) != 3:
        return 0
    if cins[0].op != "load.slot" or cins[1].op not in ("cmp.le", "cmp.lt") or cins[2].op != "branch":
        return 0
    is_lt: int = 1 if cins[1].op == "cmp.lt" else 0
    j_slot: int = cins[0].sidx
    if j_slot < 0 or j_slot >= f.n_named or f.slot_ty[j_slot] != "int":
        return 0
    if vec_func_slot_addressed(f, j_slot):
        return 0
    if len(cins[1].uses) != 2 or cins[1].uses[0] != cins[0].dst:
        return 0
    if len(cins[2].uses) != 1 or cins[2].uses[0] != cins[1].dst or cins[2].tgt != bi:
        return 0
    j_mop: str = slot_mop(f, j_slot)
    if j_mop == "" or buf_axpy_scratch_unsafe(j_mop) != 0:
        return 0
    limit_op: str = buf_axpy_inv_op(f, st, cins[1].uses[1], bi, cond_bi, j_slot, 0)
    if limit_op == "":
        return 0
    set_i: int = -1
    store_j_i: int = -1
    i: int = 0
    while i < nins - 1:
        x: Inst = ins[i]
        if x.op == "call.rt":
            if x.rt not in ("pa_buffer_set_i64", "pa_buffer_set_i64_h", "pa_buffer_set_i64_u") or len(x.uses) not in (3, 5) or set_i >= 0:
                return 0
            set_i = i
        elif x.op == "store.slot":
            if x.sidx != j_slot or len(x.uses) != 1 or store_j_i >= 0:
                return 0
            store_j_i = i
        elif x.op not in ("load.slot", "const.int", "bin.add"):
            return 0
        i += 1
    if set_i < 0 or store_j_i < 0 or store_j_i <= set_i:
        return 0
    set_ins: Inst = ins[set_i]
    buf_slot: int = buf_axpy_slot_of_def(f, b, set_ins.uses[0])
    if buf_slot < 0 or buf_slot == j_slot or f.slot_ty[buf_slot] != "buffer[int]":
        return 0
    if vec_func_slot_addressed(f, buf_slot):
        return 0
    if buf_axpy_slot_of_def(f, b, set_ins.uses[1]) != j_slot:
        return 0
    buf_mop_s: str = slot_mop(f, buf_slot)
    if buf_mop_s == "" or buf_axpy_scratch_unsafe(buf_mop_s) != 0:
        return 0
    val_op: str = buf_axpy_inv_op(f, st, set_ins.uses[2], bi, cond_bi, j_slot, 0)
    if val_op == "":
        return 0
    inc_i: int = buf_axpy_def_in_block(b, ins[store_j_i].uses[0])
    if inc_i < 0 or ins[inc_i].op != "bin.add" or len(ins[inc_i].uses) != 2:
        return 0
    step_v: int = -1
    if buf_axpy_slot_of_def(f, b, ins[inc_i].uses[0]) == j_slot:
        step_v = ins[inc_i].uses[1]
    elif buf_axpy_slot_of_def(f, b, ins[inc_i].uses[1]) == j_slot:
        step_v = ins[inc_i].uses[0]
    else:
        return 0
    step_op: str = buf_axpy_inv_op(f, st, step_v, bi, cond_bi, j_slot, 0)
    if step_op == "":
        return 0
    slow: str = fresh_label(st, "bfillslow")
    loop: str = fresh_label(st, "bfillloop")
    emit(st, "\t# VECT buf_i32_fill: hoisted PaBuffer header/bounds/step guards")
    emit2(st, "movq", buf_mop_s, "%r8")
    emit2(st, "testq", "%r8", "%r8")
    emit1(st, "je", slow)
    emit1(st, "movabsq", "$0x4255464600000001, %rax")
    emit2(st, "cmpq", "%rax", "(%r8)")
    emit1(st, "jne", slow)
    emit2(st, "cmpq", "$1", "24(%r8)")
    emit1(st, "jne", slow)
    emit2(st, "movq", j_mop, "%rdx")
    emit2(st, "testq", "%rdx", "%rdx")
    emit1(st, "js", slow)
    emit2(st, "movq", step_op, "%r9")
    emit2(st, "testq", "%r9", "%r9")
    emit1(st, "jle", slow)
    emit2(st, "movq", limit_op, "%rcx")
    if is_lt == 1:
        emit1(st, "subq", "$1, %rcx")
        emit1(st, "jo", slow)
    emit2(st, "cmpq", "%rdx", "%rcx")
    emit1(st, "jl", slow)
    emit2(st, "cmpq", "16(%r8)", "%rcx")
    emit1(st, "jae", slow)
    # Guard against j + step signed overflow after the final store.
    emit2(st, "movq", "%rcx", "%r10")
    emit2(st, "addq", "%r9", "%r10")
    emit1(st, "jo", slow)
    emit2(st, "movq", val_op, "%rax")
    emit2(st, "movq", "8(%r8)", "%r8")
    emit(st, "\t.p2align 4")
    emit(st, loop + ":")
    emit2(st, "movl", "%eax", "(%r8,%rdx,4)")
    emit2(st, "addq", "%r9", "%rdx")
    emit2(st, "cmpq", "%rcx", "%rdx")
    emit1(st, "jle", loop)
    emit2(st, "movq", "%rdx", j_mop)
    emit1(st, "jmp", block_label(f.idx, cond_bi))
    emit(st, slow + ":")
    return 1
