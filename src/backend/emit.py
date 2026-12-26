# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_emit.py —— selfhost/asm_emit.py 第 2/2 段（原行 1128-1855，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：asm_emit_alu.py → asm_emit.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
    emit1(st, CMP_SETCC_U[ins.ival] if aty == "u64" else CMP_SETCC[ins.ival], "%al")
    emit2(st, "movzbq", "%al", "%rax")
    move_to(st, d, "%rax")

def gen_cmp_branch(st: EmitState, f: Func, ins: Inst, br: Inst) -> None:
    aty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if aty in ("str", "bytes"):
        if ins.ival == 4 or ins.ival == 5:
            gen_cmp_branch_str(st, f, ins, br)
        else:
            gen_cmp_branch_strorder(st, f, ins, br)
        return
    if is_fp_ty(aty) == 1:
        gen_cmp_branch_fp(st, f, ins, br)
        return
    comment(st, ins.text + " -> " + br.text)
    cmp_compare(st, f, ins)
    # M4：stage0 -O2 的落点省跳（cpp-final:src/backend/fuse.cpp gen_cmp_branch）。
    is_u64: int = 0
    if aty == "u64":
        is_u64 = 1
    o2_emit_cmp_branch_int(st, f, br, is_u64, ins.ival)
def gen_branch(st: EmitState, f: Func, ins: Inst) -> None:
    sa: str = src_mop(f, st, ins.uses[0])
    aty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if is_fp_ty(aty) == 1:
        # cpp-final:src/backend/block.cpp gen_branch 的 float 路径：0.0 为假，NaN 为真。
        emit2(st, "movsd", sa, "%xmm0")
        emit1(st, "xorpd", "%xmm1, %xmm1")
        emit2(st, "ucomisd", "%xmm1", "%xmm0")
        if next_block_is(st, f, ins.tgt2):
            # M4：真块/假块之一是发射顺序下一块 → 省掉无条件跳（stage0 -O2）。
            emit1(st, "jne", block_label(f.idx, ins.tgt))
        elif next_block_is(st, f, ins.tgt):
            emit1(st, "je", block_label(f.idx, ins.tgt2))
        else:
            emit1(st, "jne", block_label(f.idx, ins.tgt))
            emit1(st, "jp", block_label(f.idx, ins.tgt))
            emit1(st, "jmp", block_label(f.idx, ins.tgt2))
        return
    if is_heap_truth_ty(aty):
        # cpp-final:src/backend/call.cpp gen_branch：str/list/tuple/dict/set 的真值按 +0 的
        # len 判（空串/空容器为假）：movq src,%rax; cmpq $0,(%rax)。
        emit2(st, "movq", sa, "%rax")
        emit2(st, "cmpq", "$0", "(%rax)")
        if next_block_is(st, f, ins.tgt2):
            emit1(st, "jne", block_label(f.idx, ins.tgt))
        elif next_block_is(st, f, ins.tgt):
            emit1(st, "je", block_label(f.idx, ins.tgt2))
        else:
            emit1(st, "jne", block_label(f.idx, ins.tgt))
            emit1(st, "jmp", block_label(f.idx, ins.tgt2))
        return
    if len(sa) > 0 and sa[0] == "$":
        v: int = int(sa[1:])
        tgt: int = ins.tgt
        if v == 0:
            tgt = ins.tgt2
        if not next_block_is(st, f, tgt):
            emit1(st, "jmp", block_label(f.idx, tgt))
        return
    emit2(st, "cmpq", "$0", sa)
    if next_block_is(st, f, ins.tgt2):
        emit1(st, "jne", block_label(f.idx, ins.tgt))
    elif next_block_is(st, f, ins.tgt):
        emit1(st, "je", block_label(f.idx, ins.tgt2))
    else:
        emit1(st, "jne", block_label(f.idx, ins.tgt))
        emit1(st, "jmp", block_label(f.idx, ins.tgt2))

def gen_jump(st: EmitState, f: Func, ins: Inst) -> None:
    if next_block_is(st, f, ins.tgt):
        # M4：目标块就是发射顺序下一块 → 整条 jmp 不发（stage0 -O2 布局省跳）。
        return
    emit1(st, "jmp", block_label(f.idx, ins.tgt))

def gen_setjmp(st: EmitState, f: Func, ins: Inst) -> None:
    # stage0 cpp-final:src/backend/call_inst.cpp gen_setjmp（-O0，TYPE_TAGS=0）：
    #   movq <h>, %rdi ; call _setjmp ; movslq %eax, %rax ; movq %rax, <dst>
    # handler 记录首字段就是 jmp_buf，记录指针直接当参数；longjmp 回来 %rax 非 0。
    # 用 _setjmp 而不是 setjmp（glibc 的 setjmp 每次存信号掩码）。
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
    emit1(st, "call", st.abi.setjmp_sym)
    emit1(st, "movslq", "%eax, %rax")
    emit2(st, "movq", "%rax", dst_mop(f, st, ins.dst))

def is_noreturn_rtname(nm: str) -> bool:
    return runtime_entry(nm).noreturn

def block_terminated(b: Block) -> bool:
    if len(b.insts) == 0:
        return False
    last: Inst = b.insts[len(b.insts) - 1]
    if last.op == "jump" or last.op == "branch" or last.op == "return":
        return True
    # T-COV async：gen.await/gen.rethrow/gen.done 是 resume 函数的终止指令
    # （stage0 impl.cpp 的 is_terminator 同口径）； T-COV B08：gen.yield 同。
    if last.op == "gen.await" or last.op == "gen.rethrow" or last.op == "gen.done":
        return True
    if last.op == "gen.yield":
        return True
    if last.op == "call.rt" and is_noreturn_rtname(last.rt):
        return True
    return False

def emit_epilogue(st: EmitState, f: Func) -> None:
    abi_cfi(st, "\t.cfi_remember_state")
    if f.rec_words > 0:
        # 弹帧记录（先弹记录再退栈；%rcx 此时自由）——backend emit_epilogue。
        emit2(st, "movq", rec_off(f, 0), "%rcx")
        if st.abi.win64 == 1:
            abi_tls_win_base(st, "%r10", "%r11")
            emit2(st, "movq", "%rcx", "pa_frame_top@secrel32(%r10)")
        else:
            emit1(st, "movq", "%rcx, " + abi_tls(st, "pa_frame_top"))
    cfa: int = f.pad + 8 * f.n_saved + 8
    if f.pad > 0:
        emit2(st, "addq", "$" + str(f.pad), "%rsp")
        cfa -= f.pad
        abi_cfi(st, "\t.cfi_def_cfa_offset " + str(cfa))
    i: int = f.n_saved - 1
    while i >= 0:
        rg: str = SLOT_REGS[i]
        if i < len(f.saved_regs):
            rg = f.saved_regs[i]
        emit1(st, "popq", rg)
        abi_cfi(st, "\t.cfi_restore " + rg)
        cfa -= 8
        abi_cfi(st, "\t.cfi_def_cfa_offset " + str(cfa))
        i -= 1
    emit(st, "\tret")
    abi_cfi(st, "\t.cfi_restore_state")


def gen_return(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    if len(ins.uses) > 0 and ins.uses[0] >= 0:
        rty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
        s: str = src_mop(f, st, ins.uses[0])
        if is_fp_ty(rty) == 1:
            emit2(st, "movsd", s, "%xmm0")
        elif is_fp_ty(f.ret) == 1:
            # 修：float 返回 + unknown vreg（slot 被放宽）按位搬进 %xmm0。
            emit2(st, "movq", s, "%xmm0")
        elif s != "%rax":
            emit2(st, "movq", s, "%rax")
    else:
        emit1(st, "xorl", "%eax, %eax")
    # stage0 call.cpp gen_return：unknown 返回的 tag 经 %rdx 带出（P3-1b；
    # 门控关/非 unknown 返回空操作）。
    emit_ret_tag(st, m, f, ins)
    emit_epilogue(st, f)


def gen_call_direct(st: EmitState, m: Module, f: Func, ins: Inst, call: MachineCall) -> None:
    # Stack arguments precede the tag channel and register moves.
    i: int = 0
    while i < len(call.args):
        off: int = call.args[i].offset
        if off >= 0:
            s2: str = src_mop(f, st, ins.uses[i])
            if s2 != "%r10":
                emit2(st, "movq", s2, "%r10")
            emit2(st, "movq", "%r10", str(off) + "(%rsp)")
        i += 1
    # P3-1b：tag 数组在寄存器实参装填之前写（stage0 emit_ptag_array 位置）。
    base: int = emit_ptag_array_direct(st, m, f, ins, call.legacy())
    i = 0
    while i < len(ins.uses):
        place: MachineArg = call.args[i]
        if place.reg >= 0:
            s: str = src_mop(f, st, ins.uses[i])
            if place.kind == "fp":
                move_fp(st, place.phys, s)
            elif s != place.phys:
                emit2(st, "movq", s, place.phys)
        i += 1
    if m.plan.opt2 == 0:
        # M4：stage0 -O2 省掉直调前的 xorl %eax（cpp-final:src/backend/call.cpp opt_ < 2 门控）。
        emit1(st, "xorl", "%eax, %eax")
    emit_call_direct_abi(st, m, f, ins, base)
    if ins.dst >= 0:
        # cpp-final:src/backend/impl.cpp dst_unused：结果无人使用时 stage0 不发写回（顶层
        # `main()` 这类丢弃返回值的调用就是这种形态）。
        if f.use_count[ins.dst] > 0:
            dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
            d: str = dst_mop(f, st, ins.dst)
            if is_fp_ty(dty) == 1:
                move_fp(st, d, "%xmm0")
            elif d != "%rax":
                emit2(st, "movq", "%rax", d)
            emit_call_dst_tag_direct(st, m, f, ins, dty)

def is_print_rt(name: str) -> bool:
    return runtime_entry(name).protocol == "print"

# Keep the assembler-facing name, but derive membership from the ABI.
GENERIC_RTS: dict[str, int] = RUNTIME_ABI.generic

def module_has_unknown_vreg(m: Module) -> int:
    # stage0 ir_module_needs_unknown_index：静态类型 unknown 的 vreg/全局都必须
    # 保留存活堆索引（见下方两处判据）。纯 Python 模块函数值 extern 全局
    # 的类型文本带 unknown 时（pprint.pformat 等）也强制保留索引。
    # （行限：原 8 行注释压成 3 行，语义不变）
    gi: int = 0
    while gi < len(m.global_tys):
        if m.global_tys[gi].find("unknown") >= 0:
            return 1
        gi += 1
    for f in m.funcs:
        # stage0 ir_module_needs_unknown_index：函数返回/形参/槽静态类型经
        # unknown_only_in_containers 判定 —— 任何位置出现 unknown（含容器元素域）
        # 都要保留索引（此前只查裸 unknown vreg，局部 dict[unknown,unknown] 误关索引）。
        if f.ret.find("unknown") >= 0:
            return 1
        pi0: int = 0
        while pi0 < len(f.params):
            if f.params[pi0].ty.find("unknown") >= 0:
                return 1
            pi0 += 1
        si0: int = 0
        while si0 < len(f.slot_ty):
            if f.slot_ty[si0].find("unknown") >= 0:
                return 1
            si0 += 1
        for t in f.vtypes:
            if vreg_unknown_index_need(t):
                return 1
    # 依赖存活堆索引的 runtime 入口（stage0 ir_module_needs_unknown_index
    # 的 registry_rtfn 白名单子集）：dict keys/values 的混合种类探针、unknown
    # 域打印/repr/RC 都要查索引 —— 出现即保留索引（否则 asm 多发
    # pa_disable_unknown_index，asm 不逐字节）。
    regs: list[str] = ["pa_dict_keys", "pa_dict_values", "pa_dict_items",
                       "pa_print_any", "pa_print_any_repr", "pa_repr_any",
                       "pa_rc_temp_unknown",
                       # T-COV B04：与 stage0 ir_module_needs_unknown_index
                       # 的 registry_rtfn 全表对齐（此前只收了子集：Optional 的
                       # pa_str_eq_unknown / unknown 域算术、比较、反射族漏收，
                       # 导致 530_os_pysig 等「IR 逐字节、asm 多发 disable」）。
                       "pa_str_eq_unknown", "pa_complex_eq_unknown",
                       "pa_isinstance", "pa_isinstance_class", "pa_is_seq",
                       "pa_is_dict", "pa_is_slice", "pa_any_type_name", "pa_is_str", "pa_is_complex",
                       "pa_any_from_f64", "pa_any_to_f64",
                       "pa_any_to_i64", "pa_any_index_i64", "pa_any_arith", "pa_any_cmp",
                       "pa_any_neg", "pa_any_big_binary", "pa_any_invert",
                       "pa_any_is_float", "pa_any_iter_list",
                       "pa_any_arith_t", "pa_any_cmp_t", "pa_any_neg_t",
                       "pa_any_is_float_t", "pa_any_to_f64_t", "pa_any_to_i64_t",
                       "pa_any_load_tag", "pa_any_type_is", "pa_any_dict_items",
                       "pa_json_parse", "pa_json_op",
                       # R-COV：类对象/运行期类型检查族（stage0
                       # ir_module_needs_unknown_index 的 registry_rtfn 子集）：
                       # 出现即需要存活堆索引。普通类构造会发 pa_class_new；
                       # 平异常/富异常类不发 → 可以关索引（stage0 同口径）。
                       "pa_class_new", "pa_class_name", "pa_class_name_any",
                       "pa_class_repr", "pa_is_named_class",
                       "pa_exc_type_name", "pa_is_exc",
                       # T-COV B04：Optional/unknown 真值探针也要活索引。
                       "pa_truth_unknown"]
    for f in m.funcs:
        for bb in f.blocks:
            for ins in bb.insts:
                if ins.op == "call.rt":
                    for item in regs:
                        if ins.rt == item:
                            return 1
    return 0

def module_has_big(m: Module) -> int:
    # stage0 load_program：mentions_big = 源码里出现 big（任一模块命中 →
    # 整程序 needs_dynamic_big → needs_unknown_index，入口不再发
    # pa_disable_unknown_index）。canonical 单文件编译按 IR 特征判定：big
    # 类型出现在全局/槽/形参/返回/vreg，或存在 const.big。
    i: int = 0
    while i < len(m.global_tys):
        if m.global_tys[i] == "big":
            return 1
        i += 1
    f: Func = Func(0, "", "", [], [], [], m.plan)
    fi: int = 0
    while fi < len(m.funcs):
        f = m.funcs[fi]
        if f.ret == "big":
            return 1
        pi: int = 0
        while pi < len(f.params):
            if f.params[pi].ty == "big":
                return 1
            pi += 1
        si: int = 0
        while si < len(f.slot_ty):
            if f.slot_ty[si] == "big":
                return 1
            si += 1
        vi: int = 0
        while vi < len(f.vtypes):
            if f.vtypes[vi] == "big":
                return 1
            vi += 1
        bi: int = 0
        while bi < len(f.blocks):
            ii: int = 0
            while ii < len(f.blocks[bi].insts):
                if f.blocks[bi].insts[ii].op == "const.big":
                    return 1
                ii += 1
            bi += 1
        fi += 1
    return 0

def rt_tls(sym: str) -> str:
    return "%fs:" + sym + "@tpoff"

def emit_rc_temp(st: EmitState, f: Func, v: int) -> None:
    # cpp-final:src/backend/call_rc.cpp gen_rc_inline：RcTemp 内联快路径。
    slow: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    emit2(st, "movq", src_mop(f, st, v), abi_arg_i(st, 0))
    emit(st, "\ttestq " + abi_arg_i(st, 0) + ", " + abi_arg_i(st, 0))
    emit(st, "\tje .Ltmpdone_" + asm_number(st, done, 0))
    emit2(st, "movl", rc_count_operand(abi_arg_i(st, 0)), "%eax")
    emit(st, "\tcmpl $0x80000000, %eax")
    emit(st, "\tje .Ltmpdone_" + asm_number(st, done, 0))
    emit(st, "\tcmpl $0, pa_rc_stats_on_fast(%rip)")
    emit(st, "\tjne .Ltmpslow_" + asm_number(st, slow, 0))
    emit(st, "\tcmpl $0, pa_diag_rc_on(%rip)")
    emit(st, "\tjg .Ltmpslow_" + asm_number(st, slow, 0))
    t_len: str = abi_tls(st, "temp_len")
    t_cap: str = abi_tls(st, "temp_cap")
    t_stk: str = abi_tls(st, "temp_stack")
    if st.abi.win64 == 1:
        abi_tls_win_base(st, "%r10", "%r11")
        t_len = "temp_len@secrel32(%r10)"
        t_cap = "temp_cap@secrel32(%r10)"
        t_stk = "temp_stack@secrel32(%r10)"
    emit2(st, "movq", t_len, "%rax")
    emit2(st, "cmpq", t_cap, "%rax")
    emit(st, "\tjge .Ltmpslow_" + asm_number(st, slow, 0))
    emit2(st, "movq", t_stk, "%r11")
    emit(st, "\tmovq " + abi_arg_i(st, 0) + ", (%r11,%rax,8)")
    emit1(st, "incq", t_len)
    emit(st, "\tjmp .Ltmpdone_" + asm_number(st, done, 0))
    emit(st, ".Ltmpslow_" + asm_number(st, slow, 0) + ":")
    emit(st, "\tcall pa_rc_temp")
    emit(st, ".Ltmpdone_" + asm_number(st, done, 0) + ":")

def emit_rc_temp_take(st: EmitState, f: Func, v: int) -> None:
    # cpp-final:src/backend/call_rc.cpp：RcTempTake 内联（栈顶命中/回扫/挤出）。
    slow: int = st.lc[0]
    st.lc[0] += 1
    scan_l: int = st.lc[0]
    st.lc[0] += 1
    loop_l: int = st.lc[0]
    st.lc[0] += 1
    found: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    emit2(st, "movq", src_mop(f, st, v), abi_arg_i(st, 0))
    emit(st, "\ttestq " + abi_arg_i(st, 0) + ", " + abi_arg_i(st, 0))
    emit(st, "\tje .Ltkdone_" + asm_number(st, done, 0))
    emit2(st, "movl", rc_count_operand(abi_arg_i(st, 0)), "%eax")
    emit(st, "\tcmpl $0x80000000, %eax")
    emit(st, "\tje .Ltkdone_" + asm_number(st, done, 0))
    emit(st, "\tcmpl $0, pa_rc_stats_on_fast(%rip)")
    emit(st, "\tjne .Ltkslow_" + asm_number(st, slow, 0))
    t_len: str = abi_tls(st, "temp_len")
    t_stk: str = abi_tls(st, "temp_stack")
    if st.abi.win64 == 1:
        abi_tls_win_base(st, "%r10", "%r11")
        t_len = "temp_len@secrel32(%r10)"
        t_stk = "temp_stack@secrel32(%r10)"
    emit2(st, "movq", t_len, "%rax")
    emit(st, "\ttestq %rax, %rax")
    emit(st, "\tjle .Ltkdone_" + asm_number(st, done, 0))
    emit2(st, "movq", t_stk, "%r11")
    emit(st, "\tcmpq " + abi_arg_i(st, 0) + ", -8(%r11,%rax,8)")
    emit(st, "\tjne .Ltkscan_" + asm_number(st, scan_l, 0))
    emit1(st, "decq", t_len)
    emit(st, "\tjmp .Ltkdone_" + asm_number(st, done, 0))
    emit(st, ".Ltkscan_" + asm_number(st, scan_l, 0) + ":")
    emit(st, "\tsubq $2, %rax")
    emit(st, ".Ltkloop_" + asm_number(st, loop_l, 0) + ":")
    emit(st, "\ttestq %rax, %rax")
    emit(st, "\tjl .Ltkdone_" + asm_number(st, done, 0))
    emit(st, "\tcmpq " + abi_arg_i(st, 0) + ", (%r11,%rax,8)")
    emit(st, "\tje .Ltkfound_" + asm_number(st, found, 0))
    emit(st, "\tdecq %rax")
    emit(st, "\tjmp .Ltkloop_" + asm_number(st, loop_l, 0))
    emit(st, ".Ltkfound_" + asm_number(st, found, 0) + ":")
    emit2(st, "movq", t_len, "%rdx")
    emit(st, "\tdecq %rdx")
    emit1(st, "movq", "%rdx, " + t_len)
    emit(st, "\tmovq (%r11,%rdx,8), %rdx")
    emit(st, "\tmovq %rdx, (%r11,%rax,8)")
    emit(st, "\tjmp .Ltkdone_" + asm_number(st, done, 0))
    emit(st, ".Ltkslow_" + asm_number(st, slow, 0) + ":")
    emit(st, "\tcall pa_rc_temp_take")
    emit(st, ".Ltkdone_" + asm_number(st, done, 0) + ":")

def emit_rc_mark(st: EmitState, f: Func, ins: Inst) -> None:
    # cpp-final:src/backend/call_rc.cpp：RcMark = return temp_len（一条 load）。
    if st.abi.win64 == 1:
        abi_tls_win_base(st, "%r10", "%r11")
        emit2(st, "movq", "temp_len@secrel32(%r10)", "%rax")
    else:
        emit2(st, "movq", abi_tls(st, "temp_len"), "%rax")
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        d: str = dst_mop(f, st, ins.dst)
        if d != "%rax":
            emit2(st, "movq", "%rax", d)

def emit_rc_cleanup(st: EmitState, f: Func, ins: Inst) -> None:
    # cpp-final:src/backend/call_rc.cpp：只内联「水位没变直接返回」这一条出口。
    skip: int = st.lc[0]
    st.lc[0] += 1
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), abi_arg_i(st, 0))
    if st.abi.win64 == 1:
        abi_tls_win_base(st, "%r10", "%r11")
        emit2(st, "cmpq", "temp_len@secrel32(%r10)", abi_arg_i(st, 0))
    else:
        emit2(st, "cmpq", abi_tls(st, "temp_len"), abi_arg_i(st, 0))
    emit(st, "\tje .Lcln_" + asm_number(st, skip, 0))
    emit(st, "\tcall pa_rc_cleanup")
    emit(st, ".Lcln_" + asm_number(st, skip, 0) + ":")

def any_tag_arg(f: Func, rt: str, v: int) -> str:
    # cpp-final:src/backend/tag.cpp gen_any_tagged 的 arg_tag：AnyBigBinary 的 u64 操作数用
    # -1、其余定宽整数用 1（大数运算法用定宽 tag 区分），其余按 tag_src。
    if rt == "pa_any_big_binary":
        t: str = f.vtypes[v] if v >= 0 and v < len(f.vtypes) else ""
        if t == "u64":
            return "$-1"
        if is_fixed_ty_a(t) == 1:
            return "$1"
    return tag_src(f, v)

def gen_any_tagged(st: EmitState, f: Func, ins: Inst) -> None:
    # cpp-final:src/backend/tag.cpp gen_any_tagged（type_tags=0 口径，SysV）：
    #   AnyArith/AnyCmp/AnyBigBinary: (op, a, tag_a, b, tag_b[, reuse])
    #   AnyNeg/AnyInvert:             (a, tag_a[, reuse])
    #   单操作数 AnyIsFloat/AnyToF64/AnyToI64: (a, tag_a)
    # 返回 PaAnyPair {i64,i64} = %rax payload / %rdx tag（AnyCmp 返回 bool）。
    rt: str = ins.rt
    first: int = st.abi.win64 if abi_pair_result(rt) else 0
    if rt in ("pa_any_arith", "pa_any_cmp", "pa_any_big_binary"):
        abi_emit_int_arg(st, first, src_mop(f, st, ins.uses[0]))
        abi_emit_int_arg(st, first + 1, src_mop(f, st, ins.uses[1]))
        abi_emit_int_arg(st, first + 2, any_tag_arg(f, rt, ins.uses[1]))
        abi_emit_int_arg(st, first + 3, src_mop(f, st, ins.uses[2]))
        abi_emit_int_arg(st, first + 4, any_tag_arg(f, rt, ins.uses[2]))
        if rt == "pa_any_arith":
            abi_emit_int_arg(st, first + 5, "$" + str(any_reuse_arg(st, f, ins)))
        if rt == "pa_any_cmp":
            emit1(st, "call", "pa_any_cmp_t")
        else:
            abi_call_pair(st, rt + "_t")
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            d: str = dst_mop(f, st, ins.dst)
            if rt == "pa_any_cmp":
                emit2(st, "movq", "%rax", d)
            else:
                abi_emit_ret_pair(st, d, tag_mem(f, ins.dst) if vreg_tagged(f, ins.dst) == 1 else "")
        return
    if rt in ("pa_any_neg", "pa_any_invert"):
        abi_emit_int_arg(st, first, src_mop(f, st, ins.uses[0]))
        abi_emit_int_arg(st, first + 1, tag_src(f, ins.uses[0]))
        if rt == "pa_any_neg":
            abi_emit_int_arg(st, first + 2, "$" + str(any_reuse_arg(st, f, ins)))
        abi_call_pair(st, rt + "_t")
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            abi_emit_ret_pair(st, dst_mop(f, st, ins.dst), tag_mem(f, ins.dst) if vreg_tagged(f, ins.dst) == 1 else "")
        return
    abi_emit_int_arg(st, 0, src_mop(f, st, ins.uses[0]))
    abi_emit_int_arg(st, 1, tag_src(f, ins.uses[0]))
    callee2: str = "pa_any_is_float_t"
    if rt == "pa_any_to_f64":
        callee2 = "pa_any_to_f64_t"
    elif rt == "pa_any_to_i64":
        callee2 = "pa_any_to_i64_t"
    emit1(st, "call", callee2)
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        d3: str = dst_mop(f, st, ins.dst)
        if rt == "pa_any_to_f64":
            move_fp(st, d3, "%xmm0")
        else:
            emit2(st, "movq", "%rax", d3)

def emit_call_dst_tag(st: EmitState, f: Func, ins: Inst) -> None:
    # cpp-final:src/backend/tag.cpp emit_call_dst_tag：调用返回的 unknown dst 落 tag
    # （AnyFromF64 -> FBOX(3)、StrAny -> STR(4)，其余 UNK 探针回退）。
    if ins.dst < 0 or ins.dst >= f.nv:
        return
    if f.use_count[ins.dst] == 0:
        return
    if vreg_tagged(f, ins.dst) == 0:
        return
    t: int = 0
    if ins.rt == "pa_any_from_f64":
        t = 3
    elif ins.rt == "pa_str_any":
        t = 4
    emit_tag_imm(st, f, ins.dst, t)

def gen_rc_rt(st: EmitState, f: Func, ins: Inst) -> bool:
    if ins.rt == "pa_rc_inc":
        emit_inc(st, f, ins.uses[0])
        return True
    if ins.rt == "pa_rc_dec":
        emit_dec(st, f, ins.uses[0])
        return True
    if ins.rt == "pa_rc_dec_exit":
        # 程序退出期的全局根释放（stage0 RtFn::RcDecExit）。运行期入口
        # 只看是否实例（交给 pa_gc_shutdown 整链释放）再回落 pa_rc_dec，
        # 不是热路径：按普通 ABI（1 个指针实参）直调即可。
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
        emit1(st, "call", "pa_rc_dec_exit")
        return True
    if ins.rt == "pa_rc_temp":
        emit_rc_temp(st, f, ins.uses[0])
        return True
    if ins.rt == "pa_rc_temp_take":
        emit_rc_temp_take(st, f, ins.uses[0])
        return True
    if ins.rt == "pa_rc_mark":
        emit_rc_mark(st, f, ins)
        return True
    if (ins.rt == "pa_rc_inc_unknown" or ins.rt == "pa_rc_dec_unknown" or
            ins.rt == "pa_rc_temp_unknown"):
        # P3：tag 判别内联（call_rc.cpp gen_rc_inline → gen_rc_unknown_tagged）：
        # tag==0 回退探针；tag 3..5/>=8 直接调 pa_rc_inc/dec/temp；非堆跳过。
        if vreg_tagged(f, ins.uses[0]) == 1:
            gen_rc_unknown_tagged(st, f, ins)
            return True
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
        emit1(st, "call", ins.rt)
        return True
    if ins.rt == "pa_rc_cleanup":
        emit_rc_cleanup(st, f, ins)
        return True
    if ins.rt == "pa_vt_shutdown" or ins.rt == "pa_gc_shutdown" or ins.rt == "pa_rc_shutdown":
        emit1(st, "call", ins.rt)
        return True
    return False

def emit_rt_rax_result(st: EmitState, f: Func, ins: Inst) -> None:
    dst: str = dst_mop(f, st, ins.dst)
    if dst != "%rax":
        emit2(st, "movq", "%rax", dst)


def gen_fp_rt(st: EmitState, f: Func, ins: Inst) -> bool:
    match ins.rt:
        case "pa_any_from_f64":
            # stage0 backend GenRtF1：double 实参进 %xmm0，返回 int64 机器字在 %rax
            # （unknown dst：装箱后的 CPYFLOAT 盒指针）。
            emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
            emit1(st, "call", ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                emit_rt_rax_result(st, f, ins)
                emit_call_dst_tag(st, f, ins)
        case "pa_print_f64":
            # cpp-final:src/backend/call_rt.cpp PrintF64：单个浮点实参走 %xmm0。
            emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
            emit1(st, "call", ins.rt)
        case "pa_fmt_f64":
            abi_emit_arg(st, 0, 1, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 0, 0, src_mop(f, st, ins.uses[1]))
            emit1(st, "call", ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                emit_rt_rax_result(st, f, ins)
        case "pa_sys_float_info_f":
            emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
            emit1(st, "call", ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        case "pa_math_fabs":
            # backend GenRtF1：单 double 实参，返回值在 %xmm0。
            emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
            emit1(st, "call", ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        case _:
            return False
    return True

def gen_special_abi_rt(st: EmitState, f: Func, ins: Inst) -> bool:
    if (ins.rt == "pa_float_is_integer" or ins.rt == "pa_float_hex" or
            ins.rt == "pa_float_as_integer_ratio" or ins.rt == "pa_hash_f64"):
        # T-COV B14：stage0 GenRtF1 —— 单 double 实参进 %xmm0；返回值
        # （bool/str*/tuple*/int64）在 %rax（dst 类型不是浮点）。
        emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
        emit1(st, "call", ins.rt)
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            df1: str = dst_mop(f, st, ins.dst)
            if df1 != "%rax":
                emit2(st, "movq", "%rax", df1)
        return True
    match ins.rt:
        case "pa_round_f64":
            abi_emit_arg(st, 0, 1, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 0, 0, src_mop(f, st, ins.uses[1]))
            emit1(st, "call", ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        case "pa_eh_land":
            emit2(st, "movq", "%rax", st.abi.arg_int[0])
            emit1(st, "call", ins.rt)
        case "pa_list_sum_f64" | "pa_range_sum_f64":
            abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 1, 0, src_mop(f, st, ins.uses[1]))
            emit1(st, "call", ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        case "pa_list_contains_f64":
            abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 1, 0, src_mop(f, st, ins.uses[1]))
            emit1(st, "call", ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                emit_rt_rax_result(st, f, ins)
        case "pa_chan_send_f":
            abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 1, 0, src_mop(f, st, ins.uses[1]))
            emit1(st, "call", ins.rt)
        case "pa_big_from_f64":
            emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
            emit1(st, "call", ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                emit_rt_rax_result(st, f, ins)
        case "pa_buffer_set_f64":
            abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 0, 1, src_mop(f, st, ins.uses[1]))
            abi_emit_arg(st, 2, 1, 0, src_mop(f, st, ins.uses[2]))
            emit1(st, "call", ins.rt)
        case "pa_complex_new":
            emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
            emit2(st, "movsd", src_mop(f, st, ins.uses[1]), "%xmm1")
            emit1(st, "call", ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                emit_rt_rax_result(st, f, ins)
        case "pa_big_cmp_f64":
            abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 1, 0, src_mop(f, st, ins.uses[1]))
            emit1(st, "call", ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                emit_rt_rax_result(st, f, ins)
        case "pa_asyncio_sleep":
            # T-COV async：stage0 GenRtF1（double 实参进 %xmm0；协程指针在 %rax）。
            emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
            emit1(st, "call", "pa_asyncio_sleep")
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                emit_rt_rax_result(st, f, ins)
                emit_call_dst_tag(st, f, ins)
        case _:
            return False
    return True

def gen_sqrt_rt(st: EmitState, f: Func, ins: Inst) -> bool:
    # 网关：math.sqrt 的 stage0 内联 fast path（cpp-final:src/backend/call_inst.cpp）：
    # 判负 → sqrtsd；负数落到真调用。标签分配顺序与 stage0 fresh_label 一致。
    if ins.rt == "pa_math_sqrt" and len(ins.uses) > 0:
        dty0: str = ""
        if ins.dst >= 0 and ins.dst < len(f.vtypes):
            dty0 = f.vtypes[ins.dst]
        if is_fp_ty(dty0) == 1:
            x0: str = src_mop(f, st, ins.uses[0])
            if x0.startswith("$"):
                fail("sqrt immediate arg")
            if sqrt_nonnegative(f, st, ins.uses[0]):
                move_fp(st, "%xmm0", x0)
                emit2(st, "sqrtsd", "%xmm0", "%xmm0")
                move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
                return True
            if is_mem(x0):
                emit2(st, "movsd", x0, "%xmm0")
            else:
                emit2(st, "movapd", x0, "%xmm0")
            emit2(st, "xorpd", "%xmm1", "%xmm1")
            emit2(st, "comisd", "%xmm0", "%xmm1")
            cold0: int = st.lc[0]
            st.lc[0] += 1
            done0: int = st.lc[0]
            st.lc[0] += 1
            emit1(st, "ja", ".Lsqrtneg_" + asm_number(st, cold0, 0))
            emit2(st, "sqrtsd", "%xmm0", "%xmm0")
            emit1(st, "jmp", ".Lsqrtdone_" + asm_number(st, done0, 0))
            emit(st, ".Lsqrtneg_" + asm_number(st, cold0, 0) + ":")
            emit1(st, "call", "pa_math_sqrt")
            emit(st, ".Lsqrtdone_" + asm_number(st, done0, 0) + ":")
            dd0: str = dst_mop(f, st, ins.dst)
            move_fp(st, dd0, "%xmm0")
            return True
    return False

def gen_generic_rt(st: EmitState, f: Func, ins: Inst) -> None:
    callee: str = ins.rt
    # G11：dict[str, 标量] 的取/写/存在性/bump 走 _str 快入口。
    if (ins.rt == "pa_dict_get" or ins.rt == "pa_dict_set" or
            ins.rt == "pa_dict_contains" or ins.rt == "pa_dict_get_or" or
            ins.rt == "pa_dict_get_opt" or ins.rt == "pa_dict_bump") and len(ins.uses) > 0:
        aty0: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
        if strdict_fast_shape(aty0):
            if ins.rt == "pa_dict_get":
                callee = "pa_dict_get_str"
            elif ins.rt == "pa_dict_set":
                callee = "pa_dict_set_str"
            elif ins.rt == "pa_dict_get_or" or ins.rt == "pa_dict_bump":
                callee = "pa_dict_bump_str" if ins.rt == "pa_dict_bump" else "pa_dict_get_or_str"
            elif ins.rt == "pa_dict_get_opt":
                callee = "pa_dict_get_opt_str"
            else:
                callee = "pa_dict_contains_str"
    # Never drop queue element kind or regex flags from the native call.
    nuse: int = rt_use_count(ins)
    abi_emit_generic_rt_args(st, f, ins, nuse)
    if f.plan.opt2 == 1 and callee == "pa_dict_bump_str" and indexed_str_key(st, f, ins):
        emit_str_bump(st)
    else:
        emit1(st, "call", callee)
    if ins.dst >= 0:
        if f.use_count[ins.dst] > 0:
            d: str = dst_mop(f, st, ins.dst)
            dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
            # P0：raw_ret 入口（dict 取值全家等）返回 %rax 机器字，
            # float dst 要先按位模式搬到 %xmm0 再浮点落位（与 stage0
            # call_inst.cpp 的 raw_ret 分支逐字节一致）。
            if rt_raw_ret(ins.rt):
                if is_fp_ty(dty) == 1:
                    emit2(st, "movq", "%rax", "%xmm0")
                    move_fp(st, d, "%xmm0")
                elif d != "%rax":
                    emit2(st, "movq", "%rax", d)
            elif is_fp_ty(dty) == 1:
                move_fp(st, d, "%xmm0")
            elif d != "%rax":
                emit2(st, "movq", "%rax", d)
            emit_call_dst_tag(st, f, ins)

def gen_native_rt(st: EmitState, f: Func, ins: Inst) -> None:
    # 网关：native 模块成员调用（pa_math_*/pa_os_*/pa_os_path_*/pa_time_*/
    # pa_random_*/pa_net_*/pa_sys_*）—— SysV：double 实参按序进 %xmm0..，其余
    # 按序进 %rdi..；返回按 dst 静态类型取 %xmm0/%rax（stage0 call_rt 编组）。
    ntypes: list[str] = []
    ni: int = 0
    while ni < len(ins.uses):
        ntypes.append(f.vtypes[ins.uses[ni]] if ins.uses[ni] < len(f.vtypes) else "")
        ni += 1
    nlocs: list[list[int]] = classify_args_abi(st.abi, ntypes)
    abi_emit_native_args(st, f, ins, nlocs)
    emit1(st, "call", ins.rt)
    if ins.dst >= 0:
        if f.use_count[ins.dst] > 0:
            nd: str = dst_mop(f, st, ins.dst)
            ndty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
            if is_fp_ty(ndty) == 1:
                move_fp(st, nd, "%xmm0")
            elif nd != "%rax":
                emit2(st, "movq", "%rax", nd)
            emit_call_dst_tag(st, f, ins)

def gen_call_rt(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    if tag_rt_call(st, f, ins):
        return
    if ins.rt == "pa_dict_try_get":
        gen_dict_tryget(st, m, f, ins)
        return
    if gen_rc_rt(st, f, ins):
        return
    if gen_fp_rt(st, f, ins):
        return
    if gen_special_abi_rt(st, f, ins):
        return
    # B07：asyncio 浮点编组的 rt 在 asm_func.py 尾 gen_async_special_rt 发射（保持本段 <=1200 行）。
    if gen_async_special_rt(st, f, ins):
        return
    if gen_sqrt_rt(st, f, ins):
        return
    # P3：unknown 域动态算子改发 tag 版（stage0 cpp-final:src/backend/call_inst.cpp 的
    # P3 拦截；tag 从平行 tag 区/静态类型装填，双字返回 %rax/%rdx）。
    if m.tags_on == 1:
        if (ins.rt == "pa_any_arith" or ins.rt == "pa_any_cmp" or
                ins.rt == "pa_any_neg" or ins.rt == "pa_any_big_binary" or
                ins.rt == "pa_any_invert"):
            gen_any_tagged(st, f, ins)
            return
        if (len(ins.uses) == 1 and vreg_tagged(f, ins.uses[0]) == 1 and
                (ins.rt == "pa_any_is_float" or ins.rt == "pa_any_to_f64" or
                 ins.rt == "pa_any_to_i64")):
            gen_any_tagged(st, f, ins)
            return
    if gen_dyn_from_optional_tagged(st, m, f, ins):
        return
    if is_print_rt(ins.rt) or rt_is_generic(ins.rt):
        gen_generic_rt(st, f, ins)
        return
    if is_native_mod_rt(ins.rt):
        gen_native_rt(st, f, ins)
        return
    fail("unsupported call.rt: " + ins.rt)

# G11：cpp-final:src/backend/call_inst.cpp strdict_fast_shape —— dict[str, 标量] / set[str]
# 的取/写/存在性调用换运行期快入口（符号替换，实参编组不变）。
def strdict_fast_shape(ty: str) -> bool:
    # cov-set：set[str] 走 _str 快入口（stage0 call_inst.cpp 同判据）。
    if ty == "set[str]":
        return True
    if not ty.startswith("dict["):
        return False
    cpos: int = ty.find(",")
    if cpos < 0:
        return False
    kt: str = ty[5:cpos]
    vt: str = ty[cpos + 2:len(ty) - 1]
    if kt != "str":
        return False
    if vt in ("int", "float", "bool"):
        return True
    return False

def rt_is_generic(name: str) -> bool:
    return name in GENERIC_RTS

# 网关：native 模块成员调用的运行期符号前缀（stdlib/sigs/*.pysig 约定
# pa_<module>_<member>；模块名里的 '.' 换成 '_'）。这些符号在 -O0 下都是普通
# SysV 调用，编组由实参静态类型决定（见 gen_call_rt 的 native 分支）。
NATIVE_RT_PREFIXES: list[str] = ["pa_math_", "pa_os_", "pa_time_", "pa_random_",
                                 "pa_net_", "pa_sys_", "pa_re_", "pa_deque_", "pa_collections_",
                                 "pa_dict_from_", "pa_dict_set_default_", "pa_itertools_",
                                 "pa_functools_"]

def is_native_mod_rt(name: str) -> bool:
    i: int = 0
    while i < len(NATIVE_RT_PREFIXES):
        p: str = NATIVE_RT_PREFIXES[i]
        if len(name) >= len(p) and name[0:len(p)] == p:
            # 已有专用发射路径的符号由上面的 case 先拦（sqrt/fabs 等）。
            if name == "pa_math_sqrt":
                return False
            return name != "pa_math_fabs"
        i += 1
    return False

def gen_list_new(st: EmitState, f: Func, ins: Inst) -> None:
    # cpp-final:src/backend/call.cpp gen_make_list（-O0 路径）：pa_list_new(n, kind) + 逐元素
    # pa_list_append(list, elem, heap_kind)。
    kind: int = container_elem_kind(f.types, ins.typ)
    # IR 文本不携带 MakeList 的 imm；未定型 3 且有元素时按元素类别还原
    # （全堆同型 → 1，其余 → 2；gather 的实参列表 stage0 显式置 imm=1）。
    if kind == 3 and len(ins.uses) > 0:
        kind = make_list_kind(f, ins)
    d: str = dst_mop(f, st, ins.dst)
    emit2(st, "movq", "$" + str(text_reserve_hint(f, st, ins)), st.abi.arg_int[0])
    emit2(st, "movq", "$" + str(kind), st.abi.arg_int[1])
    emit1(st, "call", "pa_list_new")
    emit2(st, "movq", "%rax", d)
    i: int = 0
    while i < len(ins.uses):
        hk: int = kind
        if kind != 0 and kind != 1:
            hk = 2
            vt: str = f.vtypes[ins.uses[i]] if ins.uses[i] < len(f.vtypes) else ""
            if vt == "float":
                hk = 4
            elif vt != "":
                et: int = ty_class(f.types, vt)
                if et == 1:
                    hk = 1
                elif et == 0:
                    hk = 0
        emit2(st, "movq", d, st.abi.arg_int[0])
        emit2(st, "movq", src_mop(f, st, ins.uses[i]), st.abi.arg_int[1])
        emit2(st, "movq", "$" + str(hk), st.abi.arg_int[2])
        emit1(st, "call", "pa_list_append")
        i += 1
