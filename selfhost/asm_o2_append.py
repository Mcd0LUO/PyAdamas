# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2_append.py —— R63 M4 append 子轨新增段（-O2 的 list.append 内联快路径：
# stage0 backend/call_inst.cpp 的 ListAppend 分支 → backend/inline_containers.cpp
# gen_append_inline 的 ListAppend 部分）。
# 顺序契约：asm_o2_idx.py → asm_o2_append.py → asm_emit_alu.py（只依赖 asm_sort/asm_analysis
# 的发射原语与 asm_emit_alu 的 imm_parse；被 asm_func.py 的 gen_inst 在 call.rt 处分派）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

# -O2 的 list.append 内联形态（stage0 opt_ >= 1；canonical -O0 契约里 opt_=0 走
# 「call pa_list_append」通用路径，本段只在 ASM_OPT2 时被分派调用，-O0 产物逐字节不变）。
# 判据与指令序列对照 backend/inline_containers.cpp gen_append_inline：
#   1) 无扩容（len < cap）、无增量标记期（heap==1 时）、elem_kind 与静态 heap 一致时，
#      append 就是 data[len++] = v 一条 store；任一守卫不满足落回 pa_list_append。
#   2) heap==0/4（非堆值/裸 double）不需要写屏障，只需 kind 比较；heap==1 需要先挡
#      增量标记期，再比较 kind（契约 env 下未启用 trusted kind 槽省略，故恒发 kind 比较）。
#   3) 常量值走立即数存储（APPEND_IMM 默认开）；慢路径再补装 %rsi。
#   4) 每条序列内部 fresh_label 个数与顺序必须与 C++ 一致（标签编号全局计数）：
#      appslow 先、appdone 后。

def gen_append_o2(st: EmitState, f: Func, ins: Inst) -> None:
    lr: str = "%rdi"
    vr: str = "%rsi"
    hs: str = src_mop(f, st, ins.uses[2])
    hp: list[int] = imm_parse(hs)
    heap: int = -1
    if hp[0] == 1:
        heap = hp[1]
    slow: str = fresh_label(st, "appslow")
    done: str = fresh_label(st, "appdone")
    vs: str = src_mop(f, st, ins.uses[1])
    vp: list[int] = imm_parse(vs)
    v_imm: int = 0
    vval: int = 0
    if vp[0] == 1:
        vval = vp[1]
        if vval >= -2147483648 and vval <= 2147483647:
            v_imm = 1
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), lr)
    if v_imm == 0:
        emit2(st, "movq", vs, vr)
    emit2(st, "movq", "(%rdi)", "%rax")
    emit2(st, "cmpq", "8(%rdi)", "%rax")
    emit1(st, "jge", slow)
    # R9 APPEND_GUARD（默认开）：heap 0/4 只需 kind 比较；heap 1 先挡增量标记期。
    if heap == 0 or heap == 4:
        emit2(st, "cmpq", "$" + str(heap), "24(%rdi)")
        emit1(st, "jne", slow)
    elif heap == 1:
        emit1(st, "cmpl", "$0, pa_gc_incr_mark_fast(%rip)")
        emit1(st, "jne", slow)
        emit2(st, "cmpq", "$1", "24(%rdi)")
        emit1(st, "jne", slow)
    else:
        # APPEND_GUARD=0 的旧守卫（heap 非 0/1/4 或非常量时；canonical 降级不产生）。
        emit2(st, "cmpq", "$0", "32(%rdi)")
        emit1(st, "jne", slow)
        emit1(st, "cmpl", "$0, pa_gc_incr_mark_fast(%rip)")
        emit1(st, "jne", slow)
        if heap == 0 or heap == 1 or heap == 4:
            emit2(st, "cmpq", "$" + str(heap), "24(%rdi)")
            emit1(st, "jne", slow)
        else:
            emit2(st, "cmpq", "$2", "24(%rdi)")
            emit1(st, "jae", slow)
            if heap != 2:
                emit2(st, "movq", hs, "%r10")
                emit2(st, "cmpq", "24(%rdi)", "%r10")
                emit1(st, "jne", slow)
    emit2(st, "movq", "16(%rdi)", "%r10")
    if v_imm == 1:
        emit2(st, "movq", "$" + str(vval), "(%r10,%rax,8)")
    else:
        emit2(st, "movq", "%rsi", "(%r10,%rax,8)")
    emit1(st, "incq", "(%rdi)")
    emit1(st, "jmp", done)
    emit(st, slow + ":")
    if v_imm == 1:
        emit2(st, "movq", "$" + str(vval), vr)
    emit2(st, "movq", hs, "%rdx")
    emit1(st, "call", "pa_list_append")
    emit(st, done + ":")

