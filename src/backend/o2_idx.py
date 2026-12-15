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
    fast: str = fresh_label(st, "idxfast")
    done: str = fresh_label(st, "idxdone")
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rsi")
    emit2(st, "movq", o2i_mem_off("%rdi", 0), "%rcx")
    emit2(st, "cmpq", "%rcx", "%rsi")
    emit1(st, "jb", fast)
    emit1(st, "call", "pa_list_get")
    d: str = dst_mop(f, st, ins.dst)
    if is_fp_ty(ins.typ) == 1:
        emit2(st, "movq", "%rax", "%xmm0")
        move_fp(st, d, "%xmm0")
    else:
        move_to(st, d, "%rax")
    o2i_index_load_tag(st, f, ins, 0)
    emit1(st, "jmp", done)
    emit(st, fast + ":")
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
def o2_ord_fuse(st: EmitState, f: Func, b: Block, i: int) -> int:
    if f.plan.opt2 == 0:
        return 0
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
