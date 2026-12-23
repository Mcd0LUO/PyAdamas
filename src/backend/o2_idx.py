# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2_idx.py —— M4 下标子轨新增段（-O2 的 checked 下标 get/set 内联
# 快路径：stage0 cpp-final:src/backend/call.cpp gen_index_load 的 opt>=1 分支、cpp-final:src/backend/index.cpp
# gen_index_store 的 opt>=1 分支、cpp-final:src/backend/inline_containers.cpp gen_str_index_inline）。
# 顺序契约：asm_o2.py → asm_o2_idx.py → asm_emit_alu.py（只依赖 asm_parse_meta /
# asm_sort / asm_analysis 的发射原语；被 asm_func.py 的 gen_inst 分派调用）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

# A private string vector may lend one descriptor until its next access.
# Check every path from each load to its sole value consumer. Reject loops,
# identity tests, escaping values, overlapping reads and intervening writes.
def strvec_read_ok(f: Func, bases: list[int], value: int, block: int, start: int, succ: list[list[int]]) -> bool:
    if value < 0 or f.use_count[value] != 1 or f.def_count[value] != 1 or f.vtypes[value] != "str":
        return False
    pending: list[int] = [block]
    seen: list[int] = zero_list(len(f.blocks))
    pos: int = 0
    while pos < len(pending):
        b: int = pending[pos]
        pos += 1
        at: int = start if b == block else 0
        insts: list[Inst] = f.blocks[b].insts
        done: bool = False
        while at < len(insts):
            op: Inst = insts[at]
            for u in op.uses:
                if bases[u] != 0:
                    return False
                if u == value:
                    if op.op == "len" or (op.op == "call.rt" and op.rt == "pa_print_str"):
                        done = True
                    elif (op.op == "cmp.eq" or op.op == "cmp.ne") and len(op.uses) == 2 and f.vtypes[op.uses[0]] == "str" and f.vtypes[op.uses[1]] == "str":
                        done = True
                    else:
                        return False
            if done:
                break
            at += 1
        if not done:
            if len(succ[b]) == 0:
                return False
            for dest in succ[b]:
                if dest <= b:
                    return False
                if seen[dest] == 0:
                    seen[dest] = 1
                    pending.append(dest)
    return True

def strvec_has_list(f: Func) -> bool:
    for ty in f.slot_ty:
        if ty == "list[str]":
            return True
    return False

# Forward a loop element directly to its sole value consumer. Only remove
# reference traffic for a non-addressed local with no other reaching value.
def strvec_forward_slot(f: Func, block: int, k: int, refs: list[int], defs: list[int], zero: list[int]) -> int:
    code: list[Inst] = f.blocks[block].insts
    v: int = code[k].dst
    if v < 0 or defs[v] != 1 or k+1 >= len(code):
        return 0
    j: int = k+1
    if code[j].op == "call.rt" and code[j].rt == "pa_rc_inc" and len(code[j].uses) == 1 and code[j].uses[0] == v:
        j += 1
    if refs[v] != j-k or j >= len(code):
        return 0
    if code[j].op == "load.slot":
        j += 1
    if j >= len(code) or code[j].op != "store.slot" or len(code[j].uses) != 1 or code[j].uses[0] != v:
        return 0
    s: int = code[j].sidx
    if s < 0 or s >= f.n_named or f.slot_ty[s] != "str":
        return 0
    for p in f.params:
        if p.slot == s:
            return 0
    use: int = -1
    dropped: list[Inst] = []
    b: int = 0
    for bb in f.blocks:
        i: int = 0
        for op in bb.insts:
            if op.sidx == s:
                if op.op == "slot.addr":
                    return 0
                if op.op == "store.slot" and (b != block or i != j):
                    if len(op.uses) != 1 or defs[op.uses[0]] != 1 or zero[op.uses[0]] == 0:
                        return 0
                if op.op == "load.slot":
                    if i+1 >= len(bb.insts) or op.dst < 0 or defs[op.dst] != 1 or refs[op.dst] != 1:
                        return 0
                    follow: int = i+1
                    if b == block and follow == j:
                        follow += 1
                    if follow >= len(bb.insts):
                        return 0
                    nxt: Inst = bb.insts[follow]
                    if len(nxt.uses) != 1 or nxt.uses[0] != op.dst:
                        return 0
                    if nxt.op == "call.rt" and nxt.rt == "pa_rc_dec":
                        dropped.append(op)
                        dropped.append(nxt)
                    elif b == block and i > j and use < 0 and nxt.op == "len":
                        use = i
                    else:
                        return 0
            i += 1
        b += 1
    if use < 0:
        return 0
    i2: int = k+1
    while i2 < use:
        step: Inst = code[i2]
        if i2 != j and step.op == "store.slot":
            return 0
        if step.op != "store.slot" and step.op != "load.slot" and step.op != "const.int":
            if step.op != "call.rt" or (step.rt != "pa_rc_dec" and step.rt != "pa_rc_inc"):
                return 0
            if step.rt == "pa_rc_dec" and (i2 != j+1 or j <= k+1 or code[j-1].op != "load.slot" or code[j-1].sidx != s):
                return 0
        i2 += 1
    for d in dropped:
        d.op = "strvec.drop"
    if code[k+1].op == "call.rt":
        code[k+1].op = "strvec.drop"
    code[j].op = "strvec.drop"
    code[use].op = "strvec.drop"
    code[use+1].uses[0] = v
    return 1

def strvec_forward(f: Func, nv: int) -> None:
    if f.plan.opt2 == 0 or f.is_gen == 1 or f.is_gen_wrapper == 1 or not strvec_has_list(f):
        return
    refs: list[int] = zero_list(nv)
    defs: list[int] = zero_list(nv)
    zero: list[int] = zero_list(nv)
    for bb in f.blocks:
        for op in bb.insts:
            if op.op == "call.rt" and op.rt == "pa_handler_push":
                return
            for u in op.uses:
                refs[u] += 1
            if op.dst >= 0:
                defs[op.dst] += 1
                if op.op == "const.int" and op.ival == 0:
                    zero[op.dst] = 1
    changed: int = 0
    b: int = 0
    for body in f.blocks:
        i: int = 0
        for ins in body.insts:
            if ins.op == "index.get.unchecked" and ins.typ == "str":
                changed += strvec_forward_slot(f, b, i, refs, defs, zero)
            i += 1
        b += 1
    if changed > 0:
        for block in f.blocks:
            keep: list[Inst] = []
            for inst in block.insts:
                if inst.op != "strvec.drop":
                    keep.append(inst)
            block.insts = keep

# Fresh owner, with only a store and the normal temp/retain scaffolding.
def private_origin(f: Func, v: int) -> bool:
    stores: int = 0
    for bb in f.blocks:
        for op in bb.insts:
            for u in op.uses:
                if u == v and op.op == "store.slot":
                    stores += 1
                elif u == v:
                    if op.op != "call.rt" or (op.rt != "pa_rc_temp" and op.rt != "pa_rc_inc"):
                        return False
    return stores == 1

def strvec_private(m: Module, f: Func, slot: int, defs: list[int], succ: list[list[int]]) -> None:
    incoming: int = 0
    for param in f.params:
        if param.slot == slot:
            incoming = 1
    splits: list[Inst] = []
    base: list[int] = zero_list(f.nv)
    created: int = 0
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.sidx != slot:
                continue
            if ins.op == "slot.addr":
                return
            if ins.op == "load.slot":
                if ins.dst < 0 or f.def_count[ins.dst] != 1 or ins.typ != "list[str]":
                    return
                base[ins.dst] = 1
            elif ins.op == "store.slot":
                if len(ins.uses) != 1:
                    return
                v: int = ins.uses[0]
                if f.def_count[v] != 1:
                    return
                origin: Inst = f.blocks[f.def_block[v]].insts[defs[v]]
                if origin.op == "const.int" and origin.ival == 0:
                    continue
                if incoming == 1 or origin.typ != "list[str]" or not private_origin(f, v):
                    return
                if origin.op == "call.rt" and origin.rt == "pa_str_method" and len(origin.uses) == 5:
                    method: int = f.cdef_val[origin.uses[1]]
                    if method != 8 and method != 9:
                        return
                    splits.append(origin)
                elif origin.op != "list.new" and not (origin.op == "call.rt" and origin.rt == "pa_list_repeat"):
                    return
                created += 1
    if created + incoming != 1:
        return
    edits: list[Inst] = []
    writes: int = 0
    joined: bool = False
    useful: bool = False
    b: int = 0
    while b < len(f.blocks):
        i: int = 0
        for op in f.blocks[b].insts:
            i += 1
            for u in op.uses:
                if base[u] == 0:
                    continue
                if op.op == "call.rt" and op.rt == "pa_str_method" and len(op.uses) == 5 and op.uses[2] == u:
                    code: int = f.cdef_val[op.uses[1]]
                    if code == 10 or code == 44:
                        joined = True
                        continue
                if op.op == "call.direct" and strvec_read_call(m, op, u):
                    useful = True
                    continue
                if op.uses[0] != u:
                    return
                if op.op == "len" or (op.op == "call.rt" and (op.rt == "pa_rc_dec" or op.rt == "pa_rc_inc" or op.rt == "pa_rc_temp")):
                    continue
                if op.op == "index.get" or op.op == "index.get.unchecked":
                    useful = True
                    if len(op.uses) != 2 or f.vtypes[op.uses[1]] != "int":
                        return
                    if not strvec_read_ok(f, base, op.dst, b, i, succ) and not strvec_pinned(f, op.dst, b, i):
                        return
                elif op.op == "index.set" or op.op == "index.set.unchecked":
                    if len(op.uses) != 3 or f.vtypes[op.uses[1]] != "int" or f.vtypes[op.uses[2]] != "str":
                        return
                    useful = True
                    writes += 1
                elif op.op == "call.rt" and op.rt == "pa_list_append":
                    if len(op.uses) != 3 or f.vtypes[op.uses[1]] != "str" or f.cdef_val[op.uses[2]] != 1:
                        return
                    val: int = op.uses[1]
                    if f.def_count[val] == 1:
                        src: Inst = f.blocks[f.def_block[val]].insts[defs[val]]
                        if src.op == "bin.add" or (src.op == "call.rt" and src.rt == "pa_str_concat_i64"):
                            useful = True
                    writes += 1
                else:
                    return
                edits.append(op)
        b += 1
    if incoming == 1:
        if writes != 0:
            return
        f.strvec_reader = strvec_reader_arg(f, slot)
        if f.strvec_reader == 0:
            return
    elif writes == 0 and len(splits) == 0:
        return
    elif joined and not useful and len(splits) == 0:
        # A join-only sink with no proven string allocation can reuse the
        # existing inline append and flat-character join without a call.
        return
    for split in splits:
        split.rt = "pa_strvec_split_read" if writes == 0 else "pa_strvec_split"
    for edit in edits:
        if edit.op == "index.get" or edit.op == "index.get.unchecked":
            edit.rt = "pa_strvec_get" if f.use_count[edit.dst] == 1 else "pa_strvec_snapshot"
        elif edit.op == "call.rt":
            edit.rt = "pa_strvec_append"
        else:
            edit.rt = "pa_strvec_set"
        edit.op = "call.rt"

def strvec_plan(m: Module, f: Func) -> None:
    if f.plan.opt2 == 0 or f.is_gen == 1 or f.is_gen_wrapper == 1:
        return
    candidates: list[int] = []
    slot: int = 0
    while slot < f.n_named:
        if f.slot_ty[slot] == "list[str]" or f.slot_ty[slot] == "dict[str, int]":
            candidates.append(slot)
        slot += 1
    if not candidates:
        return
    defs: list[int] = neg_list(f.nv)
    for bb in f.blocks:
        pos: int = 0
        for op in bb.insts:
            if op.op == "call.rt" and op.rt == "pa_handler_push":
                return
            if op.dst >= 0:
                defs[op.dst] = pos
            pos += 1
    succ: list[list[int]] = m4_block_succ(f)
    for s in candidates:
        if f.slot_ty[s] == "list[str]":
            strvec_private(m, f, s, defs, succ)
        else:
            strmap_private(f, s, defs)

# -O2 发射档的 checked 下标形态（canonical -O0 契约里 stage0 opt_=0 走
# 「call pa_list_get / call pa_list_set」的通用路径，本段只在 ASM_OPT2 时被调用，
# -O0 路径零调用、产物逐字节不变）。全套形态对照 stage0（SysV）逐句复刻：
#   * 寄存器约定：r0=%rdi r1=%rsi / scratch_len=%rcx scratch_ptr=%rdx scratch_val=%r8；
#   * 每条序列内部的 fresh_label 个数与顺序必须与 C++ 一致（标签编号全局计数）；
#   * 少数历史文本兜底行（如 gen_index_store 的 `jz` 无条件跳转）列 0 无 tab。

def o2i_mem0(base: str) -> str:
    return "(" + base + ")"

def o2i_mem_off(base: str, off: int) -> str:
    return str(off) + "(" + base + ")"

def o2i_mem_idx(base: str, idx: str, scale: int) -> str:
    return "(" + base + "," + idx + "," + str(scale) + ")"

def unchecked_address(st: EmitState, f: Func, ins: Inst) -> str:
    # list_data_ptr 把 data 指针缓存在 int 槽，缓存命中时基址已经是 data，不能再解引用 +16。
    base: int = ins.uses[0]
    emit2(st, "movq", src_mop(f, st, base), st.abi.arg_int[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), st.abi.arg_int[1])
    if base >= 0 and base < len(f.raw_base) and f.raw_base[base] == 1:
        return "(" + st.abi.arg_int[0] + "," + st.abi.arg_int[1] + ",8)"
    emit1(st, "movq", "16(" + st.abi.arg_int[0] + "), " + st.abi.arg_int[2])
    return "(" + st.abi.arg_int[2] + "," + st.abi.arg_int[1] + ",8)"


# Unchecked scalar accesses have already passed the bounds proof. Preserve
# the original tagged path: its shadow-bit lookup needs RDI and RSI.
def direct_index_addr(st: EmitState, f: Func, ins: Inst, reduce: int = 0) -> str:
    if len(ins.uses) < 2 or ins.uses[0] < 0 or ins.uses[1] < 0:
        return ""
    base: int = ins.uses[0]
    index: int = ins.uses[1]
    if f.vtypes[index] != "int" or base >= len(f.raw_base) or f.raw_base[base] != 1:
        return ""
    src: str = src_mop(f, st, base)
    idx: str = src_mop(f, st, index)
    if not is_gpr_opnd(src) or vec_scratch_unsafe(src) != 0 or vec_scratch_unsafe(idx) != 0:
        return ""
    if reduce == 1 and just_stored_index(st, idx):
        return "(" + src + ",%rax,8)"
    if not is_gpr_opnd(idx):
        emit2(st, "movq", idx, abi_arg_i(st, 1))
        idx = abi_arg_i(st, 1)
    return "(" + src + "," + idx + ",8)"


# Share one payload address for two adjacent integer projections. The
# ordinary arithmetic/compare emitter consumes both memory operands on the
# next instruction; neither the payload nor the aliases survive a call.
def projection_base(f: Func, rows: list[Inst], i: int) -> int:
    if i + 2 >= len(rows) or rows[i].op != "index.get.unchecked" or rows[i+1].op != "index.get.unchecked":
        return -1
    consumer: Inst = rows[i+2]
    if len(consumer.uses) != 2:
        return -1
    if cmp_kind(consumer.op) < 0:
        if consumer.typ != "int" or consumer.op not in ["bin.add", "bin.sub", "bin.mul", "bin.and", "bin.or", "bin.xor"]:
            return -1
    if len(rows[i].uses) != 2:
        return -1
    base: int = rows[i].uses[0]
    if base < 0 or f.def_count[base] != 1 or vreg_tagged(f, base) != 0:
        return -1
    ty: str = f.vtypes[base]
    if not ty.startswith("tuple[") or not ty.endswith("]") or (base < len(f.raw_base) and f.raw_base[base] == 1):
        return -1
    fields: list[str] = ty_split_top_l(ty[6:len(ty)-1])
    for k in range(2):
        read: Inst = rows[i+k]
        if read.typ != "int" or len(read.uses) != 2 or read.uses[0] != base or read.dst != consumer.uses[k]:
            return -1
        if not single_use_in_block(f, read.dst) or f.def_count[read.dst] != 1 or vreg_tagged(f, read.dst) != 0:
            return -1
        idx: int = read.uses[1]
        if idx < 0 or f.def_count[idx] != 1 or f.vtypes[idx] != "int":
            return -1
        col: int = f.cdef_val[idx]
        if col < 0 or col >= len(fields) or fields[col] != "int":
            return -1
    return base


def share_projections(st: EmitState, f: Func, rows: list[Inst], i: int) -> int:
    base: int = projection_base(f, rows, i)
    if base < 0:
        return 0
    set_loc(st, f, rows[i].line, rows[i].origin)
    comment(st, "shared projection address")
    src: str = src_mop(f, st, base)
    if not is_gpr_opnd(src):
        move_to(st, "%rdx", src)
        src = "%rdx"
    emit2(st, "movq", o2i_mem_off(src, 16), "%rdx")
    for k in range(2):
        read: Inst = rows[i+k]
        st.alias[read.dst] = o2i_mem_off("%rdx", f.cdef_val[read.uses[1]] * 8)
        st.alias_gen[read.dst] = st.gen
        st.alias_set.append(read.dst)
    return 1


def direct_index_branch(st: EmitState, f: Func, rows: list[Inst], i: int) -> bool:
    if i + 2 >= len(rows):
        return False
    load: Inst = rows[i]
    test: Inst = rows[i+1]
    br: Inst = rows[i+2]
    if load.typ != "int" or not single_use_in_block(f, load.dst) or vreg_tagged(f, load.dst) != 0:
        return False
    if cmp_kind(test.op) < 0 or len(test.uses) != 2 or test.uses[0] != load.dst:
        return False
    if br.op != "branch" or len(br.uses) != 1 or br.uses[0] != test.dst or not single_use_in_block(f, test.dst):
        return False
    rhs: int = test.uses[1]
    if rhs < 0 or f.vtypes[rhs] != "int" or not can_fuse_branch_f(f, test):
        return False
    value: str = src_mop(f, st, rhs)
    if is_mem(value) or vec_scratch_unsafe(value) != 0:
        return False
    if value.startswith("$") and (int(value[1:]) < -2147483648 or int(value[1:]) > 2147483647):
        return False
    addr: str = direct_index_addr(st, f, load)
    if addr == "":
        return False
    set_loc(st, f, load.line, load.origin)
    emit2(st, "cmpq", value, addr)
    o2_emit_cmp_branch_int(st, f, br, 0, test.ival)
    return True


# Keep checked reads on a contiguous hot path. The miss must execute
# with the original frame, source location, argument and destination.
def emit_checked_get(st: EmitState, d: str, floating: int) -> None:
    emit1(st, "call", "pa_list_get")
    if floating == 1:
        emit2(st, "movq", "%rax", "%xmm0")
        move_fp(st, d, "%xmm0")
    else:
        move_to(st, d, "%rax")


def emit_index_misses(st: EmitState, f: Func) -> None:
    for miss in st.index_misses:
        emit(st, miss.label + ":")
        set_loc(st, f, miss.line, miss.origin)
        emit_checked_get(st, miss.dst, miss.floating)
        emit1(st, "jmp", miss.resume)
    st.index_misses = []


def gen_index_get_o2(st: EmitState, f: Func, ins: Inst) -> None:
    # cpp-final:src/backend/call.cpp gen_index_load（opt_>=1，IDX_FAST 与 checked 装载无关）：
    #   一次无符号比较挡「负下标 + 越界」，命中直接 data[idx]，否则整段交
    #   pa_list_get（负索引归一化/IndexError 语义不变）。
    base_ty: str = ""
    if ins.uses[0] >= 0 and ins.uses[0] < len(f.vtypes):
        base_ty = f.vtypes[ins.uses[0]]
    if base_ty == "bytes":
        fail("bytes subscript out of subset: " + ins.text)
    if base_ty == "str":
        gen_str_index_o2(st, f, ins)
        return
    separate: int = st.outline_reads == 1 and fpslot_patch_skip(f, st.cur_block, st.cur_pos)
    target: str = fresh_label(st, "idxmiss" if separate == 1 else "idxfast")
    done: str = fresh_label(st, "idxdone")
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), abi_arg_i(st, 0))
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), abi_arg_i(st, 1))
    d: str = dst_mop(f, st, ins.dst)
    # Do not duplicate slow paths for versioned loops. Only untagged reads
    # that need no call spills may leave the block; keep EH ranges intact.
    if separate == 1:
        emit2(st, "cmpq", "(" + abi_arg_i(st, 0) + ")", abi_arg_i(st, 1))
        emit1(st, "jae", target)
        st.index_misses.append(IndexMiss(target, done, d, is_fp_ty(ins.typ), st.cur_loc, st.cur_fi))
    else:
        emit2(st, "movq", o2i_mem_off(abi_arg_i(st, 0), 0), "%rcx" if st.abi.win64 == 0 else "%rax")
        emit2(st, "cmpq", "%rcx" if st.abi.win64 == 0 else "%rax", abi_arg_i(st, 1))
        emit1(st, "jb", target)
        emit_checked_get(st, d, is_fp_ty(ins.typ))
        o2i_index_load_tag(st, f, ins, 0)
        emit1(st, "jmp", done)
        emit(st, target + ":")
    emit2(st, "movq", o2i_mem_off(abi_arg_i(st, 0), 16), "%rdx" if st.abi.win64 == 0 else "%r10")
    if is_fp_ty(ins.typ) == 1:
        emit2(st, "movsd", o2i_mem_idx("%rdx" if st.abi.win64 == 0 else "%r10", abi_arg_i(st, 1), 8), "%xmm0")
        move_fp(st, d, "%xmm0")
    else:
        emit2(st, "movq", o2i_mem_idx("%rdx" if st.abi.win64 == 0 else "%r10", abi_arg_i(st, 1), 8), "%rax")
        move_to(st, d, "%rax")
    o2i_index_load_tag(st, f, ins, 1)
    emit(st, done + ":")

def o2i_index_load_tag(st: EmitState, f: Func, ins: Inst, have_regs: int) -> None:
    # P3 unknown 装载：热路径用容器种类和位图；冷路径 pa_list_get 已改写参数寄存器。
    if vreg_tagged(f, ins.dst) == 0:
        return
    tint: str = fresh_label(st, "ixlt_int")
    theap: str = fresh_label(st, "ixlt_heap")
    probe: str = fresh_label(st, "ixlt_probe")
    done: str = fresh_label(st, "ixlt_done")
    ty: str = f.vtypes[ins.uses[0]]
    if have_regs == 1 and (ty.startswith("list[") or ty.startswith("tuple[")):
        emit2(st, "movq", "24(" + abi_arg_i(st, 0) + ")", "%rax")
        emit2(st, "testq", "%rax", "%rax")
        emit1(st, "je", tint)
        emit2(st, "cmpq", "$1", "%rax")
        emit1(st, "je", theap)
        emit2(st, "cmpq", "$4", "%rax")
        emit1(st, "je", tint)
        emit2(st, "movq", "32(" + abi_arg_i(st, 0) + ")", "%rax")
        emit2(st, "testq", "%rax", "%rax")
        emit1(st, "je", probe)
        emit2(st, "btq", abi_arg_i(st, 1), "(%rax)")
        # stage0 index/tag 的 jc 走 emit_jmp 文本兜底（未知助记符 → 列 0 Raw，无 tab）。
        emit(st, "jc " + theap)
        emit1(st, "jmp", tint)
    else:
        emit1(st, "jmp", probe)
    emit(st, tint + ":")
    emit_tag_imm(st, f, ins.dst, 1)
    emit1(st, "jmp", done)
    emit(st, theap + ":")
    emit_tag_imm(st, f, ins.dst, 5)
    emit1(st, "jmp", done)
    emit(st, probe + ":")
    emit2(st, "movq", dst_mop(f, st, ins.dst), abi_arg_i(st, 0))
    emit1(st, "call", "pa_any_load_tag")
    emit2(st, "movq", "%rax", tag_mem(f, ins.dst))
    emit(st, done + ":")

def gen_str_index_o2(st: EmitState, f: Func, ins: Inst) -> None:
    # cpp-final:src/backend/inline_containers.cpp gen_str_index_inline（opt_>=1）：
    # 0 <= i < len 且 pub == len（全 ASCII 不变量）时查 pa_char_tab，
    # 负索引/越界/非 ASCII 落回 pa_str_char_at（语义不变）。
    # PYADAMAS_IDX_STR_MIN / PYADAMAS_STR_IDX_ASCII 默认开（契约 env 未覆盖它们）→
    # 一次无符号比较 + 不重复检查字节 < 0x80。
    slow: str = fresh_label(st, "idxstrslow")
    done: str = fresh_label(st, "idxstrdone")
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), abi_arg_i(st, 0))
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), abi_arg_i(st, 1))
    emit2(st, "movq", o2i_mem0(abi_arg_i(st, 0)), "%rax")
    emit2(st, "cmpq", "%rax", abi_arg_i(st, 1))
    emit1(st, "jae", slow)
    emit2(st, "cmpq", o2i_mem_off(abi_arg_i(st, 0), 8), "%rax")
    emit1(st, "jne", slow)
    emit2(st, "movq", o2i_mem_off(abi_arg_i(st, 0), 24), "%r10")
    emit2(st, "movzbq", "(%r10," + abi_arg_i(st, 1) + ")", "%rax")
    emit1(st, "leaq", "pa_char_tab(%rip), %r10")
    emit1(st, "movq", "(%r10,%rax,8), %rax")
    emit1(st, "jmp", done)
    emit(st, slow + ":")
    emit1(st, "call", "pa_str_char_at")
    emit(st, done + ":")
    emit2(st, "movq", "%rax", dst_mop(f, st, ins.dst))

def gen_index_set_o2(st: EmitState, f: Func, ins: Inst) -> None:
    # cpp-final:src/backend/index.cpp gen_index_store（opt_>=1；tag 域关闭）：
    #   边界/负下标归一化 → kind 快路径（kind0 只写值；kind1/2 维护位图并释放
    #   旧值；其余交 pa_list_set）。逐路径与 stage0 同序发射，标签顺序也必须同。
    hk: int = idx_store_val_kind(f.types, f.vtypes[ins.uses[2]])
    fast: str = fresh_label(st, "idxsf")
    neg: str = fresh_label(st, "idxsneg")
    done: str = fresh_label(st, "idxsdone")
    slow: str = fresh_label(st, "idxsslow")
    k23: str = fresh_label(st, "idxsk23")
    k0cold: str = fresh_label(st, "idxsk0c")
    decunk: str = fresh_label(st, "idxsdu")
    decheap: str = fresh_label(st, "idxsdh")
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rsi")
    emit2(st, "movq", o2i_mem_off("%rdi", 0), "%rcx")
    emit2(st, "cmpq", "%rcx", "%rsi")
    emit1(st, "jb", fast)
    emit2(st, "testq", "%rsi", "%rsi")
    emit1(st, "js", neg)
    emit2(st, "xorl", "%edx", "%edx")
    emit2(st, "movq", "$" + str(hk), "%rcx")
    emit1(st, "call", "pa_list_set")
    emit(st, "\tud2")
    emit(st, neg + ":")
    emit2(st, "addq", "%rcx", "%rsi")
    emit2(st, "cmpq", "%rcx", "%rsi")
    emit1(st, "jb", fast)
    emit2(st, "movq", "%rcx", "%rsi")
    emit2(st, "xorl", "%edx", "%edx")
    emit2(st, "movq", "$" + str(hk), "%rcx")
    emit1(st, "call", "pa_list_set")
    emit(st, "\tud2")
    emit(st, fast + ":")
    if is_fp_ty(f.vtypes[ins.uses[2]]) == 1:
        gen_index_set_o2_fp(st, f, ins, hk, done)
        return
    if hk == 0:
        emit2(st, "cmpq", "$0", o2i_mem_off("%rdi", 24))
        emit1(st, "jne", k0cold)
    else:
        emit2(st, "movq", o2i_mem_off("%rdi", 24), "%rax")
        if hk == 2:
            emit2(st, "cmpq", "$2", "%rax")
            emit1(st, "jne", slow)
            emit2(st, "cmpq", "$0", o2i_mem_off("%rdi", 32))
            emit1(st, "jne", slow)
        else:
            emit2(st, "cmpq", "$0", "%rax")
            emit1(st, "je", slow)
            emit2(st, "cmpq", "$2", "%rax")
            emit1(st, "jae", k23)
    emit2(st, "movq", o2i_mem_off("%rdi", 16), "%rdx")
    if hk != 0:
        emit2(st, "movq", o2i_mem_idx("%rdx", "%rsi", 8), "%r8")
    emit2(st, "movq", src_mop(f, st, ins.uses[2]), "%rax")
    emit2(st, "movq", "%rax", o2i_mem_idx("%rdx", "%rsi", 8))
    if hk == 2:
        emit1(st, "jmp", decunk)
    elif hk == 1:
        emit1(st, "jmp", decheap)
    else:
        emit1(st, "jmp", done)
    if hk == 0:
        emit(st, k0cold + ":")
        emit2(st, "movq", o2i_mem_off("%rdi", 24), "%rax")
        emit2(st, "cmpq", "$1", "%rax")
        emit1(st, "je", slow)
        emit1(st, "jmp", k23)
    if hk != 2:
        emit(st, k23 + ":")
        emit2(st, "cmpq", "$3", "%rax")
        emit1(st, "jae", slow)
        emit2(st, "movq", o2i_mem_off("%rdi", 16), "%rdx")
        emit2(st, "movq", o2i_mem_idx("%rdx", "%rsi", 8), "%r8")
        emit2(st, "movq", src_mop(f, st, ins.uses[2]), "%rax")
        emit2(st, "movq", "%rax", o2i_mem_idx("%rdx", "%rsi", 8))
        emit2(st, "movq", o2i_mem_off("%rdi", 32), "%rdx")
        emit2(st, "testq", "%rdx", "%rdx")
        emit(st, "jz " + decunk)
        emit2(st, "btsq" if hk == 1 else "btrq", "%rsi", "(%rdx)")
        emit1(st, "jmp", decunk)
    emit(st, slow + ":")
    emit2(st, "movq", src_mop(f, st, ins.uses[2]), "%rdx")
    emit2(st, "movq", "$" + str(hk), "%rcx")
    emit1(st, "call", "pa_list_set")
    emit1(st, "jmp", done)
    emit(st, decunk + ":")
    emit2(st, "movq", "%r8", "%rdi")
    emit1(st, "call", "pa_rc_dec_unknown")
    emit1(st, "jmp", done)
    if hk == 1:
        emit(st, decheap + ":")
        emit2(st, "movq", "%r8", "%rdi")
        emit1(st, "call", "pa_rc_dec")
    emit(st, done + ":")

def gen_index_set_o2_fp(st: EmitState, f: Func, ins: Inst, hk: int, done: str) -> None:
    # gen_index_store 的 is_fp(in.c) 分支（kind0/4 为全 float 快路径；kind1/2/3
    # 整段交运行时）。PYADAMAS_INLINE_LIST 默认关 → C++ 走 else 的两次 cmp。
    owned: str = fresh_label(st, "idxsowned")
    kfast: str = fresh_label(st, "idxskfast")
    emit2(st, "cmpq", "$0", o2i_mem_off("%rdi", 24))
    emit1(st, "je", kfast)
    emit2(st, "cmpq", "$4", o2i_mem_off("%rdi", 24))
    emit1(st, "jne", owned)
    emit(st, kfast + ":")
    emit2(st, "movq", o2i_mem_off("%rdi", 16), "%rdx")
    emit2(st, "movsd", src_mop(f, st, ins.uses[2]), "%xmm0")
    emit2(st, "movsd", "%xmm0", o2i_mem_idx("%rdx", "%rsi", 8))
    emit1(st, "jmp", done)
    emit(st, owned + ":")
    emit2(st, "movsd", src_mop(f, st, ins.uses[2]), "%xmm0")
    emit2(st, "movq", "%xmm0", "%rdx")
    emit2(st, "movq", "$" + str(hk), "%rcx")
    emit1(st, "call", "pa_list_set")
    emit1(st, "jmp", done)
    emit(st, done + ":")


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
