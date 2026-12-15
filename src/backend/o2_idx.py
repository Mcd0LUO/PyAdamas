# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2_idx.py —— R62 M4 下标子轨新增段（-O2 的 checked 下标 get/set 内联
# 快路径：stage0 backend/call.cpp gen_index_load 的 opt>=1 分支、backend/index.cpp
# gen_index_store 的 opt>=1 分支、backend/inline_containers.cpp gen_str_index_inline）。
# 顺序契约：asm_o2.py → asm_o2_idx.py → asm_emit_alu.py（只依赖 asm_parse_meta /
# asm_sort / asm_analysis 的发射原语；被 asm_func.py 的 gen_inst 分派调用）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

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
    emit2(st, "movq", src_mop(f, st, base), ARG_REGS[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), ARG_REGS[1])
    if base >= 0 and base < len(f.raw_base) and f.raw_base[base] == 1:
        return "(%rdi,%rsi,8)"
    emit1(st, "movq", "16(%rdi), %rdx")
    return "(%rdx,%rsi,8)"


# Unchecked scalar accesses have already passed the bounds proof. Preserve
# the original tagged path: its shadow-bit lookup needs RDI and RSI.
def direct_index_addr(st: EmitState, f: Func, ins: Inst) -> str:
    if len(ins.uses) < 2 or ins.uses[0] < 0 or ins.uses[1] < 0:
        return ""
    base: int = ins.uses[0]
    index: int = ins.uses[1]
    if f.vtypes[index] != "int" or base >= len(f.raw_base) or f.raw_base[base] != 1:
        return ""
    src: str = src_mop(f, st, base)
    idx: str = src_mop(f, st, index)
    if is_gpr_opnd(src) == 0 or vec_scratch_unsafe(src) != 0 or vec_scratch_unsafe(idx) != 0:
        return ""
    if is_gpr_opnd(idx) == 0:
        emit2(st, "movq", idx, "%rsi")
        idx = "%rsi"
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
    if ty[:6] != "tuple[" or ty[-1:] != "]" or (base < len(f.raw_base) and f.raw_base[base] == 1):
        return -1
    fields: list[str] = ty_split_top_l(ty[6:len(ty)-1])
    for k in range(2):
        read: Inst = rows[i+k]
        if read.typ != "int" or len(read.uses) != 2 or read.uses[0] != base or read.dst != consumer.uses[k]:
            return -1
        if single_use_in_block(f, read.dst) == 0 or f.def_count[read.dst] != 1 or vreg_tagged(f, read.dst) != 0:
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
    if is_gpr_opnd(src) == 0:
        move_to(st, "%rdx", src)
        src = "%rdx"
    emit2(st, "movq", o2i_mem_off(src, 16), "%rdx")
    for k in range(2):
        read: Inst = rows[i+k]
        st.alias[read.dst] = o2i_mem_off("%rdx", f.cdef_val[read.uses[1]] * 8)
        st.alias_gen[read.dst] = st.gen
        st.alias_set.append(read.dst)
    return 1


def direct_index_branch(st: EmitState, f: Func, rows: list[Inst], i: int) -> int:
    if i + 2 >= len(rows):
        return 0
    load: Inst = rows[i]
    test: Inst = rows[i+1]
    br: Inst = rows[i+2]
    if load.typ != "int" or single_use_in_block(f, load.dst) == 0 or vreg_tagged(f, load.dst) != 0:
        return 0
    if cmp_kind(test.op) < 0 or len(test.uses) != 2 or test.uses[0] != load.dst:
        return 0
    if br.op != "branch" or len(br.uses) != 1 or br.uses[0] != test.dst or single_use_in_block(f, test.dst) == 0:
        return 0
    rhs: int = test.uses[1]
    if rhs < 0 or f.vtypes[rhs] != "int" or can_fuse_branch_f(f, test) == 0:
        return 0
    value: str = src_mop(f, st, rhs)
    if is_mem(value) != 0 or vec_scratch_unsafe(value) != 0:
        return 0
    if value[0:1] == "$" and (int(value[1:]) < -2147483648 or int(value[1:]) > 2147483647):
        return 0
    addr: str = direct_index_addr(st, f, load)
    if addr == "":
        return 0
    set_loc(st, f, load.line, load.origin)
    emit2(st, "cmpq", value, addr)
    o2_emit_cmp_branch_int(st, f, br, 0, test.ival)
    return 1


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
    # backend/call.cpp gen_index_load（opt_>=1，IDX_FAST 与 checked 装载无关）：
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
    separate: int = st.outline_reads == 1 and fpslot_patch_skip(f, st.cur_block, st.cur_pos) == 1
    target: str = fresh_label(st, "idxmiss" if separate == 1 else "idxfast")
    done: str = fresh_label(st, "idxdone")
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rsi")
    d: str = dst_mop(f, st, ins.dst)
    # Do not duplicate slow paths for versioned loops. Only untagged reads
    # that need no call spills may leave the block; keep EH ranges intact.
    if separate == 1:
        emit2(st, "cmpq", "(%rdi)", "%rsi")
        emit1(st, "jae", target)
        st.index_misses.append(IndexMiss(target, done, d, is_fp_ty(ins.typ), st.cur_loc, st.cur_fi))
    else:
        emit2(st, "movq", o2i_mem_off("%rdi", 0), "%rcx")
        emit2(st, "cmpq", "%rcx", "%rsi")
        emit1(st, "jb", target)
        emit_checked_get(st, d, is_fp_ty(ins.typ))
        o2i_index_load_tag(st, f, ins, 0)
        emit1(st, "jmp", done)
        emit(st, target + ":")
    emit2(st, "movq", o2i_mem_off("%rdi", 16), "%rdx")
    if is_fp_ty(ins.typ) == 1:
        emit2(st, "movsd", o2i_mem_idx("%rdx", "%rsi", 8), "%xmm0")
        move_fp(st, d, "%xmm0")
    else:
        emit2(st, "movq", o2i_mem_idx("%rdx", "%rsi", 8), "%rax")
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
    if have_regs == 1 and (ty[0:5] == "list[" or ty[0:6] == "tuple["):
        emit2(st, "movq", "24(%rdi)", "%rax")
        emit2(st, "testq", "%rax", "%rax")
        emit1(st, "je", tint)
        emit2(st, "cmpq", "$1", "%rax")
        emit1(st, "je", theap)
        emit2(st, "cmpq", "$4", "%rax")
        emit1(st, "je", tint)
        emit2(st, "movq", "32(%rdi)", "%rax")
        emit2(st, "testq", "%rax", "%rax")
        emit1(st, "je", probe)
        emit2(st, "btq", "%rsi", "(%rax)")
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
    emit2(st, "movq", dst_mop(f, st, ins.dst), "%rdi")
    emit1(st, "call", "pa_any_load_tag")
    emit2(st, "movq", "%rax", tag_mem(f, ins.dst))
    emit(st, done + ":")

def gen_str_index_o2(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/inline_containers.cpp gen_str_index_inline（opt_>=1）：
    # 0 <= i < len 且 pub == len（全 ASCII 不变量）时查 pa_char_tab，
    # 负索引/越界/非 ASCII 落回 pa_str_char_at（语义不变）。
    # PYADAMAS_IDX_STR_MIN / PYADAMAS_STR_IDX_ASCII 默认开（契约 env 未覆盖它们）→
    # 一次无符号比较 + 不重复检查字节 < 0x80。
    slow: str = fresh_label(st, "idxstrslow")
    done: str = fresh_label(st, "idxstrdone")
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rsi")
    emit2(st, "movq", o2i_mem0("%rdi"), "%rax")
    emit2(st, "cmpq", "%rax", "%rsi")
    emit1(st, "jae", slow)
    emit2(st, "cmpq", o2i_mem_off("%rdi", 8), "%rax")
    emit1(st, "jne", slow)
    emit2(st, "movq", o2i_mem_off("%rdi", 24), "%r10")
    emit2(st, "movzbq", "(%r10,%rsi)", "%rax")
    emit1(st, "leaq", "pa_char_tab(%rip), %r10")
    emit1(st, "movq", "(%r10,%rax,8), %rax")
    emit1(st, "jmp", done)
    emit(st, slow + ":")
    emit1(st, "call", "pa_str_char_at")
    emit(st, done + ":")
    emit2(st, "movq", "%rax", dst_mop(f, st, ins.dst))

def gen_index_set_o2(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/index.cpp gen_index_store（opt_>=1；tag 域关闭）：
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
        gen_index_set_o2(st, f, ins)
    else:
        gen_index_set(st, f, ins)

# ── PYADAMAS_ORD_INDEX ──────────────────────────────────────────────
# backend/inline_containers.cpp try_fuse_ord_index（opt_>=2）的逐位复刻：
# `ord(s[i])` 的两条 IR 指令（index.get(str) + call.rt pa_ord）融合成
# 「ASCII 快路径直接取字节」，慢路径仍按原序 call pa_str_char_at + pa_ord。
# 判据全是 IR 结构（基址静态类型 str、结果单次使用且不跨块、唯一使用者是
# 紧邻的 pa_ord），另要求本函数无浮点提升槽（调用点 spill 掩码按指令位置
# 算，跨两条合并会错位）。标签个数/顺序与 stage0 一致（slow, done）。
def o2_fuse_reads(st: EmitState, f: Func, b: Block, i: int) -> int:
    if f.plan.opt2 == 0:
        return 0
    if b.insts[i].op == "index.get.unchecked":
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
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rsi")
    # 一次无符号比较同时挡负下标与越界（与 gen_str_index_o2 同口径）。
    emit2(st, "movq", o2i_mem0("%rdi"), "%rax")
    emit2(st, "cmpq", "%rax", "%rsi")
    emit1(st, "jae", slow)
    emit2(st, "cmpq", o2i_mem_off("%rdi", 8), "%rax")
    emit1(st, "jne", slow)
    emit2(st, "movq", o2i_mem_off("%rdi", 24), "%r10")
    emit2(st, "movzbq", "(%r10,%rsi)", "%rax")
    emit1(st, "jmp", done)
    emit(st, slow + ":")
    # 语义等价的原序列：s[i]（含负下标/越界/非 ASCII）→ ord(...)。
    emit1(st, "call", "pa_str_char_at")
    emit2(st, "movq", "%rax", "%rdi")
    emit1(st, "call", "pa_ord")
    emit(st, done + ":")
    move_to(st, dst_mop(f, st, call.dst), "%rax")
    return 1


# Version consecutive list updates or projections into float locals. The
# original instructions follow the guards. No calls, mixed writes or escaping
# temporaries except a single explicitly materialized scaled index.
def fp_window_end(ins: list[Inst], start: int) -> int:
    local: int = 0
    end: int = start
    stores: int = 0
    i: int = start
    while i < len(ins) and i < start + 128:
        op: str = ins[i].op
        if op == "index.set":
            if local != 0:
                break
            end = i + 1
            stores += 1
        elif op == "store.slot":
            if stores > 0 and local == 0:
                break
            local = 1
            end = i + 1
            stores += 1
        elif local == 1 and op == "load.slot" and ins[i].typ == "float":
            break
        elif op not in ["const.int", "load.slot", "index.get", "bin.add", "bin.sub", "bin.mul"]:
            break
        i += 1
    if stores < 2:
        return start
    return end


def fp_try_window(st: EmitState, m: Module, f: Func, b: Block, start: int, done: str) -> int:
    ins: list[Inst] = b.insts
    end: int = fp_window_end(ins, start)
    if end == start or vec_c_func_gate_ok(m, f) == 0:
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
    plain_offsets: int = 0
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
            if vec_scratch_unsafe(dst_op) == 1 or is_gpr_opnd(dst_op) == 1:
                return start
            copy_op: str = "movapd" if fpslot_is_xmm(dst_op) == 1 else "movsd"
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
                if is_gpr_opnd(location[v]) == 1 or vec_scratch_unsafe(location[v]) == 1:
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
            if projecting == 0 or scaled >= 0 or plain_offsets == 1 or location[a] != "index" or f.use_count[a] != 1:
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
                plain_offsets = 1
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
                if f.vtypes[value] != "float" or fpslot_is_xmm(location[value]) == 0:
                    return start
                code.append("\tmovsd " + location[value] + ", " + addr)
                for r in range(3):
                    if regs[r] == value:
                        regs[r] = -1
                continue
            if x.typ != "float":
                return start
            location[v] = addr
        else:
            if x.typ != "float" or f.vtypes[a] != "float" or f.vtypes[c] != "float":
                return start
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
        if x.op == "index.get":
            code.append("\tmovsd " + location[v] + ", " + dst)
        else:
            if location[a] != dst:
                # A register MOVSD merges the stale high lane, creating a
                # false dependency. Memory operands must still read 8 bytes.
                copy: str = "movapd" if fpslot_is_xmm(location[a]) == 1 else "movsd"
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


# Ordered scalar reductions. The denominator is a pure expression of the
# induction variable and loop invariants. A failed match emits nothing.
def fp_invariant(st: EmitState, f: Func, bi: int, cond: int, v: int, ty: str) -> str:
    if v < 0 or v >= f.nv or f.vtypes[v] != ty or f.def_count[v] != 1:
        return ""
    if f.def_block[v] == bi or f.def_block[v] == cond:
        return ""
    loc: str = src_mop(f, st, v)
    if vec_scratch_unsafe(loc) != 0:
        return ""
    return loc


def fp_weight(st: EmitState, f: Func, bi: int, cond: int, stop: int) -> list[str]:
    # Build only the integer part; use the same signed machine-word
    # operations and rounding as the generic emitter. No speculative loads.
    rows: list[Inst] = f.blocks[bi].insts
    operands: list[str] = [""] * f.nv
    operands[rows[1].dst] = "%rsi"
    busy: list[int] = [-1, -1]
    names: list[str] = ["%rax", "%rdx"]
    code: list[str] = []
    for i in range(2, stop):
        ins: Inst = rows[i]
        if ins.dst < 0 or ins.typ != "int" or len(ins.uses) != 2:
            return []
        for v in ins.uses:
            if v < 0:
                return []
            if operands[v] == "":
                operands[v] = fp_invariant(st, f, bi, cond, v, "int")
                if operands[v] == "":
                    return []
        a: int = ins.uses[0]
        b: int = ins.uses[1]
        op: str = ""
        rhs: str = operands[b]
        if ins.op == "bin.add":
            op = "addq"
        elif ins.op == "bin.sub":
            op = "subq"
        elif ins.op == "bin.mul":
            op = "imulq"
        elif ins.op == "bin.floordiv":
            shift: int = vec_c_pow2_shift(f, b)
            if shift < 0:
                return []
            op = "sarq"
            rhs = "$" + str(shift)
        else:
            return []
        pos: int = f.def_pos[ins.dst]
        reg: int = -1
        for k in range(2):
            if busy[k] == a and f.last_use[a] == pos:
                reg = k
            elif busy[k] < 0 and reg < 0:
                reg = k
        if reg < 0:
            return []
        dst: str = names[reg]
        if operands[a] != dst:
            code.append("\tmovq " + operands[a] + ", " + dst)
        code.append("\t" + op + " " + rhs + ", " + dst)
        for r in range(2):
            if busy[r] >= 0 and f.last_use[busy[r]] <= pos:
                busy[r] = -1
        busy[reg] = ins.dst
        operands[ins.dst] = dst
    cv: Inst = rows[stop]
    if len(cv.uses) != 1 or cv.uses[0] < 0 or operands[cv.uses[0]] == "":
        return []
    code.append("\txorpd %xmm1, %xmm1")
    code.append("\tcvtsi2sdq " + operands[cv.uses[0]] + ", %xmm1")
    return code


def fp_pair(x: Inst, op: str, a: int, b: int) -> int:
    if x.op == op and x.typ == "float" and len(x.uses) == 2 and x.uses[0] == a and x.uses[1] == b:
        return 1
    return 0


def try_ordered_reduction(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> int:
    rows: list[Inst] = b.insts
    n: int = len(rows)
    if n < 14 or n > 40 or rows[n-8].op != "index.get" or rows[n-1].op != "jump":
        return 0
    if rows[0].op != "load.slot" or rows[0].typ != "float" or rows[1].op != "load.slot":
        return 0
    acc: int = rows[0].sidx
    j: int = rows[1].sidx
    if j < 0 or j >= f.n_named or acc < 0 or acc >= f.n_named or f.slot_ty[acc] != "float" or f.slot_ty[j] != "int":
        return 0
    if rows[1].typ != "int" or vec_c_func_gate_ok(m, f) == 0:
        return 0
    cond: int = rows[n-1].tgt
    if cond < 0 or cond >= len(f.blocks) or cond == bi:
        return 0
    head: list[Inst] = f.blocks[cond].insts
    if len(head) != 3 or head[0].op != "load.slot" or head[0].sidx != j or head[0].typ != "int":
        return 0
    if head[1].op != "cmp.lt" or len(head[1].uses) != 2 or head[1].uses[0] != head[0].dst:
        return 0
    if head[2].op != "branch" or len(head[2].uses) != 1 or head[2].uses[0] != head[1].dst or head[2].tgt != bi:
        return 0
    if head[2].tgt2 == bi or rows[1].dst < 0:
        return 0
    if vec_func_slot_addressed(f, acc) != 0 or vec_func_slot_addressed(f, j) != 0:
        return 0
    limit: str = fp_invariant(st, f, bi, cond, head[1].uses[1], "int")
    cursor: str = slot_mop(f, j)
    sum_op: str = slot_mop(f, acc)
    if limit == "" or cursor == limit or vec_scratch_unsafe(cursor) == 1 or vec_scratch_unsafe(sum_op) == 1:
        return 0
    if f.pin_entry[j] != "" or f.pin_entry[acc] != "":
        return 0
    for tmp in rows:
        if tmp.dst >= 0 and (f.def_count[tmp.dst] != 1 or f.cross_block[tmp.dst] != 0):
            return 0
    # The only stores must be the accumulator and the unit increment.
    for k in [n-9, n-4]:
        if rows[k].op != "load.slot" or rows[k].sidx != j:
            return 0
    step: Inst = rows[n-3]
    if step.op != "bin.add" or step.typ != "int" or len(step.uses) != 2 or step.uses[0] != rows[n-4].dst:
        return 0
    if step.uses[1] < 0 or f.cdef_val[step.uses[1]] != 1:
        return 0
    for store in [n-5, n-2]:
        if rows[store].op != "store.slot" or len(rows[store].uses) != 1 or rows[store].uses[0] != rows[store-1].dst:
            return 0
    if rows[n-5].sidx != acc or rows[n-2].sidx != j:
        return 0
    load: Inst = rows[n-8]
    if load.typ != "float" or len(load.uses) != 2 or load.uses[1] != rows[n-9].dst:
        return 0
    src: str = fp_invariant(st, f, bi, cond, load.uses[0], "list[float]")
    if src == "" or fp_pair(rows[n-6], "bin.add", rows[0].dst, rows[n-7].dst) == 0:
        return 0
    w: int = n - 10
    if fp_pair(rows[n-7], "bin.mul", rows[w].dst, load.dst) == 0:
        return 0
    if rows[w].op == "mov" and rows[w].typ == "float" and len(rows[w].uses) == 1 and rows[w].uses[0] == rows[w-1].dst:
        w -= 1
    div: Inst = rows[w]
    if len(div.uses) != 2 or fp_pair(div, "bin.div", div.uses[0], rows[w-1].dst) == 0:
        return 0
    numerator: str = fp_invariant(st, f, bi, cond, div.uses[0], "float")
    if numerator == "" or numerator == sum_op or rows[w-1].op != "convert" or rows[w-1].typ != "float":
        return 0
    code: list[str] = fp_weight(st, f, bi, cond, w-1)
    if len(code) == 0:
        return 0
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
    emit(st, loop + ":")
    for line in code:
        emit(st, line)
    move_fp(st, "%xmm2", numerator)
    emit2(st, "divsd", "%xmm1", "%xmm2")
    emit2(st, "mulsd", "(%rdi,%rsi,8)", "%xmm2")
    emit2(st, "addsd", "%xmm2", "%xmm0")
    emit1(st, "incq", "%rsi")
    emit2(st, "cmpq", "%rcx", "%rsi")
    emit1(st, "jl", loop)
    move_fp(st, sum_op, "%xmm0")
    emit2(st, "movq", "%rsi", cursor)
    emit1(st, "jmp", block_label(f.idx, cond))
    emit(st, slow + ":")
    return 1
