# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2_idx_tail.py —— M4 下标子轨尾段（Win64 index.set 变体、
# 分派入口、ord 融合与浮点循环；从 asm_o2_idx.py 尾段切出保每段 <=1200 行）。
# 顺序契约：asm_o2_idx.py → asm_o2_idx_tail.py → asm_o2_fpwin.py。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译。
# ── R43-SPLIT-HEADER 结束 ──


def gen_index_set_o2_fp_win64(st: EmitState, f: Func, ins: Inst, hk: int, done: str) -> None:
    # Win64 ABI variant: list=%rcx, idx=%rdx, value arg=%r8, kind=%r9.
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
    emit1(st, "call", "pa_list_set")
    emit1(st, "jmp", done)
    emit(st, done + ":")


def gen_index_set_o2_win64(st: EmitState, f: Func, ins: Inst) -> None:
    # Win64 ABI port of gen_index_set_o2: list=%rcx, idx=%rdx, value=%r8,
    # kind=%r9, data=%r10, old value=%r11, temp=%rax. All are volatile on Win64.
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
    emit1(st, "call", "pa_list_set")
    emit(st, "\tud2")
    emit(st, neg + ":")
    emit2(st, "addq", "%rax", "%rdx")
    emit2(st, "cmpq", "%rax", "%rdx")
    emit1(st, "jb", fast)
    emit2(st, "movq", "%rax", "%rdx")
    emit1(st, "xorl", "%r8d, %r8d")
    emit2(st, "movq", "$" + str(hk), "%r9")
    emit1(st, "call", "pa_list_set")
    emit(st, "\tud2")
    emit(st, fast + ":")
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
    emit1(st, "call", "pa_list_set")
    emit1(st, "jmp", done)
    emit(st, decunk + ":")
    emit2(st, "movq", "%r11", "%rcx")
    emit1(st, "call", "pa_rc_dec_unknown")
    emit1(st, "jmp", done)
    if hk == 1:
        emit(st, decheap + ":")
        emit2(st, "movq", "%r11", "%rcx")
        emit1(st, "call", "pa_rc_dec")
    emit(st, done + ":")


# 分派入口：asm_func.py 的 gen_inst 无条件调用，由本段按 -O2 发射档选择形态。
# gen_index_get / gen_index_set 定义在后面的 asm_func.py 段（前向引用；拼接后
# 同一模块，canonical -O0 路径逐字节不变）。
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

# ── PYADAMAS_ORD_INDEX ──────────────────────────────────────────────
# cpp-final:src/backend/inline_containers.cpp try_fuse_ord_index（opt_>=2）的逐位复刻：
# `ord(s[i])` 的两条 IR 指令（index.get(str) + call.rt pa_ord）融合成
# 「ASCII 快路径直接取字节」，慢路径仍按原序 call pa_str_char_at + pa_ord。
# 判据全是 IR 结构（基址静态类型 str、结果单次使用且不跨块、唯一使用者是
# 紧邻的 pa_ord），另要求本函数无浮点提升槽（调用点 spill 掩码按指令位置
# 算，跨两条合并会错位）。标签个数/顺序与 stage0 一致（slow, done）。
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
    # 一次无符号比较同时挡负下标与越界（与 gen_str_index_o2 同口径）。
    emit2(st, "movq", o2i_mem0(abi_arg_i(st, 0)), "%rax")
    emit2(st, "cmpq", "%rax", abi_arg_i(st, 1))
    emit1(st, "jae", slow)
    emit2(st, "cmpq", o2i_mem_off(abi_arg_i(st, 0), 8), "%rax")
    emit1(st, "jne", slow)
    emit2(st, "movq", o2i_mem_off(abi_arg_i(st, 0), 24), "%r10")
    emit2(st, "movzbq", "(%r10," + abi_arg_i(st, 1) + ")", "%rax")
    emit1(st, "jmp", done)
    emit(st, slow + ":")
    # 语义等价的原序列：s[i]（含负下标/越界/非 ASCII）→ ord(...)。
    emit1(st, "call", "pa_str_char_at")
    emit2(st, "movq", "%rax", abi_arg_i(st, 0))
    emit1(st, "call", "pa_ord")
    emit(st, done + ":")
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
            if f.cdef_val[c] < 0 or f.cdef_val[c] > 1048576 or f.def_count[a] != 1 or f.vtypes[a] != "int":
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
    if projecting == 0:
        packed: tuple[list[str], int] = fp_pack_window(f, st, ins, start, end, obj, base, scaled)
        if len(packed[0]) > 0:
            code = packed[0]
            pack_req = packed[1]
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
