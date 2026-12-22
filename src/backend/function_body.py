# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 函数符号和函数体发射。
# 顺序契约：asm_func.py → asm_function_body.py（由 tools/selfhost_manifest.py 拼接）。
# ── R43-SPLIT-HEADER 结束 ──

def def_line(m: Module, fidx: int) -> int:
    if fidx <= 0 or fidx - 1 >= len(m.deflines):
        fail("no source line for function " + str(fidx))
    return m.deflines[fidx - 1]

def fn_name(m: Module, f: Func) -> str:
    # m4-parity：lang_gaps 下 stage0 lower 给 IRFunction 填 debug_name（入口
    # "<module>"、类方法 = 方法名）；IR dump 不带 debug_name，asm 侧按同一判据
    # 重建（lower.cpp：is_entry → "<module>"；owner 存在 → f.name）。
    if m.types.tagged == 1:
        if f.idx == 0:
            return "<module>"
        i0: int = 0
        while i0 < len(m.cls_names):
            pre: str = m.cls_names[i0] + "_"
            if len(f.irname) > len(pre) and f.irname[0:len(pre)] == pre:
                rest: str = f.irname[len(pre):]
                pos9: int = rest.rfind("_")
                if pos9 > 0:
                    return rest[:pos9]
                return rest
            i0 += 1
    if f.idx == 0:
        return m.plan.identity.label
    # cpp-final:src/backend/codegen.cpp debug_display_name：lambda 合成名在 '$' 截断前
    # 精确识别，显示 CPython 的 <lambda>；其它合成名保持旧口径。
    if find_sub(f.irname, "$lambda_") >= 0:
        return "<lambda>"
    # cpp-final:src/backend/codegen.cpp debug_display_name：IR 函数名在 '$' 处截断，再去掉
    # 末尾的 "_<数字>" 实例后缀（方法名因此是 <Class>_<method> 形式）。
    nm: str = f.irname
    d: int = find_sub(nm, "$")
    if d >= 0:
        nm = nm[:d]
    pos: int = nm.rfind("_")
    if pos > 0 and pos + 1 < len(nm):
        digs: bool = True
        i: int = pos + 1
        while i < len(nm):
            c: str = nm[i]
            if c < "0" or c > "9":
                digs = False
            i += 1
        if digs:
            return nm[:pos]
    return nm

def emit_func(st: EmitState, m: Module, f: Func) -> None:
    # Finish target allocation, including compact frames, before emitting labels.
    o2_analyze(m, f)
    machine_verify(m, f)
    # M4：入口剥离计划（stage0 cpp-final:src/backend/block.cpp PYADAMAS_ENTRY_PEEL）。
    peel: list[object] = o2_peel_plan(st, m, f)
    # M4：-O2 块发射顺序计划（stage0 cpp-final:src/backend/layout.cpp）；-O0 零成本（直返）。
    # 剥离 bb0 时保持 IR 原序（stage0 同口径：peel.ok 不计算布局计划）。
    if peel[0] == 0:
        o2_layout_plan(m, f)
    st.cur_block = -1
    # 零开销异常（Z2-b2）：预扫 EH 标记并生成 LSDA 计划（stage0
    # codegen_eh.cpp prepare_eh_plan；切段见 asm.py 的 eh_scan_plan）。
    eh_idx: int = eh_scan_plan(st, f)
    if eh_idx >= 0 or f.is_gen == 1 or f.is_gen_wrapper == 1:
        f.loop_depth = []
    emit(st, "")
    emit(st, "# ---- " + f.irname + " (" + f.ret + ") ----")
    emit(st, "\t.p2align 5")
    emit(st, ".Lf" + str(f.idx) + ":")
    emit(st, ".LdbgStart" + str(f.idx) + ":")
    if m.plan.opt2 == 1:
        # M4：stage0 -O2 的入口别名标签（cpp-final:src/backend/block.cpp，INLINE_OPT 默认开）。
        emit(st, ".Lf" + str(f.idx) + "e:")
    sym: str = f_sym(f)
    abi_emit_type_func(st, sym)
    emit(st, sym + ":")
    abi_func_start(st, sym)
    st.cur_loc = 0
    st.cur_fi = -1
    if eh_idx >= 0:
        # personality / LSDA 必须落在 .cfi_startproc 与 .cfi_endproc 之间；
        # 空计划（老 setjmp 路径函数）一个字节不发。
        abi_cfi(st, "\t.cfi_personality 0x9b, DW.ref.pa_personality")
        abi_cfi(st, "\t.cfi_lsda 0x1b, .LLSDA" + asm_number(st, eh_idx, 2))
    if fn_ptag_words(m, f) > 0:
        # P3-1b：直调 tag ABI 双入口 gadget（stage0 cpp-final:src/backend/block.cpp：
        # emit_ptag_entry 在 cfi/EH 之后、帧序言之前）。
        emit_ptag_entry(st, f)
    if peel[0] == 1:
        # 序言之前用原始实参寄存器复刻入口比较；命中直接返回形参值。
        o2_peel_entry(st, f, peel)
    cfa: int = 8
    if f.is_gen == 1:
        # T-COV async：resume 序言 —— arg0 = pa_gen_new 分配的堆帧，先保住
        # %r15（callee-saved）再接管为帧基址；槽/参数/帧记录都不在 C 栈上。
        emit1(st, "pushq", "%r15")
        abi_func_push(st, "%r15", 16)
        emit2(st, "movq", st.abi.arg_int[0], "%r15")
        if f.pad > 0:
            emit2(st, "subq", "$" + str(f.pad), "%rsp")
            abi_func_alloc(st, f.pad, 16 + f.pad)
        abi_seh_endprolog(st)
        # P3：tag 区清零（stage0 block.cpp emit_body_prologue：生成器在
        # g.entry 块头清，每次 resume 都走）。生成器命名槽在 %r15 堆帧、无
        # slot tag；这里只有 vreg tag 字，与 stage0 的 n_tag_words 同口径。
        w0: int = 0
        while w0 < f.n_tag_words:
            emit2(st, "movq", "$0", tag_off_str(f, w0))
            w0 += 1
    else:
        i = 0
        while i < f.n_saved:
            emit1(st, "pushq", f.saved_regs[i])
            cfa += 8
            abi_func_push(st, f.saved_regs[i], cfa)
            i += 1
        if f.pad > 0:
            emit2(st, "subq", "$" + str(f.pad), "%rsp")
            cfa = 8 + 8 * f.n_saved + f.pad
            abi_func_alloc(st, f.pad, cfa)
        abi_seh_endprolog(st)
        # P3：tag 区清零（UNK=0 探针回退），在帧分配之后、槽清零之前
        # （stage0 cpp-final:src/backend/block.cpp emit_body_prologue 的同一位置）。
        w: int = 0
        while w < f.n_tag_words:
            emit2(st, "movq", "$0", tag_off_str(f, w))
            w += 1
        is_param: list[int] = zero_list(f.n_named)
        for pp in f.params:
            if pp.slot >= 0 and pp.slot < f.n_named:
                is_param[pp.slot] = 1
        s: int = 0
        need_zero: list[int] = o2_need_zero(m, f)
        while s < f.n_named:
            if is_param[s] == 0:
                if len(need_zero) == 0 or need_zero[s] == 1:
                    loc0: str = slot_mop(f, s)
                    # M4 fpslot：提升到 xmm 的浮点槽用 xorpd 清零
                    # （stage0 cpp-final:src/backend/block.cpp：Reg 且 xmm → kXorpd；movq $0 非法）。
                    if fpslot_is_xmm(loc0):
                        emit2(st, "xorpd", loc0, loc0)
                    else:
                        emit2(st, "movq", "$0", loc0)
            s += 1
        # m4-parity + P3-1b：ptag 侧信道清零 / 形参 tag 装载（block.cpp）。
        emit_ptag_prologue(st, m, f)
        entry: MachineCall = f.machine.entry[0]
        i = 0
        while i < len(f.params):
            p: Param = f.params[i]
            place: MachineArg = entry.args[i]
            if pin_skip_param(f, p):
                i += 1
                continue
            if place.kind == "stack":
                emit2(st, "movq", str(f.bytes + place.incoming_offset) + "(%rsp)", "%rax")
                move_to(st, slot_mop(f, p.slot), "%rax")
            elif place.kind == "fp":
                emit2(st, "movsd", place.phys, slot_mop(f, p.slot))
            else:
                move_to(st, slot_mop(f, p.slot), place.phys)
            i += 1
        if f.has_env == 1:
            # T-COV-2：有捕获的嵌套函数入口从 %r10 拿闭包环境（stage0
            # cpp-final:src/backend/block.cpp：f.env_slot >= 0 → movq %r10, slot；位置在形参落位
            # 之后、帧记录之前）。
            emit2(st, "movq", "%r10", slot_mop(f, f.env_slot))
        if f.rec_words > 0:
            # 压帧记录（PyAdamasFrame）：prev/n/临时区起点/字数/位图/CFA/槽地址×n
            ft_op: str = abi_tls(st, "pa_frame_top")
            if st.abi.win64 == 1:
                abi_tls_win_base(st, "%r10", "%r11")
                ft_op = "pa_frame_top@secrel32(%r10)"
            emit2(st, "movq", ft_op, "%rax")
            emit2(st, "movq", "%rax", rec_off(f, RT_FRAME_PREV))
            emit2(st, "movq", "$" + str(f.rec_entries), rec_off(f, RT_FRAME_N))
            if f.scan_words > 0:
                emit2(st, "leaq", str(f.out_bytes + RT_WORD_BYTES * f.n_named) + "(%rsp)", "%rax")
                emit2(st, "movq", "%rax", rec_off(f, RT_FRAME_SCAN_BASE))
            else:
                emit2(st, "movq", "$0", rec_off(f, RT_FRAME_SCAN_BASE))
            emit2(st, "movq", "$" + str(f.scan_words), rec_off(f, RT_FRAME_SCAN_WORDS))
            if len(f.scan_mask) > 0:
                emit2(st, "leaq", ".Lscanmask" + str(f.idx) + "(%rip)", "%rax")
                emit2(st, "movq", "%rax", rec_off(f, RT_FRAME_SCAN_MASK))
            else:
                emit2(st, "movq", "$0", rec_off(f, RT_FRAME_SCAN_MASK))
            ri: int = RT_FRAME_SLOTS
            k2: int = 0
            while k2 < len(f.owned):
                emit2(st, "leaq", slot_mop(f, f.owned[k2]), "%rax")
                if f.owned_unknown[k2] == 1:
                    emit1(st, "orq", "$" + str(RT_FRAME_UNKNOWN) + ", %rax")
                emit2(st, "movq", "%rax", rec_off(f, ri))
                ri += 1
                k2 += 1
            for sc in f.scan:
                emit2(st, "leaq", slot_mop(f, sc), "%rax")
                emit1(st, "orq", "$" + str(RT_FRAME_SCAN_ONLY) + ", %rax")
                emit2(st, "movq", "%rax", rec_off(f, ri))
                ri += 1
            emit2(st, "leaq", str(f.bytes + RT_WORD_BYTES) + "(%rsp)", "%rax")
            emit2(st, "movq", "%rax", rec_off(f, RT_FRAME_CFA))
            emit2(st, "leaq", rec_off(f, RT_FRAME_PREV), "%rax")
            emit2(st, "movq", "%rax", ft_op)
    if m.plan.identity.entry == 0 and f.idx == 0:
        # 被导入模块 init 的序言先把本模块全局根表交给 GC（stage0
        # cpp-final:src/backend/block.cpp emit_body_prologue 之后、递归栈检查之前）。
        asm_emit_gc_add_roots(st, m)
    cold: str = ""
    ok: str = ""
    if f.self_rec == 1:
        cold = fresh_label(st, "gdc")
        ok = fresh_label(st, "gdo")
        emit2(st, "cmpq", "pa_stack_floor(%rip)", "%rsp")
        emit1(st, "jb", cold)
        emit(st, ok + ":")
    else:
        emit2(st, "cmpq", "pa_stack_floor(%rip)", "%rsp")
        emit1(st, "jae", "1f")
        emit1(st, "call", "pa_recursion_guard")
        emit(st, "\t1:")
    if peel[0] == 1:
        o2_peel_body_entry(st, f, peel)
    # M4：按布局计划的顺序发射块（未重排 = IR 序；对齐链与顺序落入判据
    # 同口径，见 asm_o2_layout.lay_emit_func_blocks）。
    last_bi = lay_emit_func_blocks(st, m, f, peel[0])
    # cpp-final:src/backend/block.cpp 同口径：最后发射的块为空或无终结指令（lower 漏终止
    # 指令；dict 迭代的 end_unreachable 死块就是这种）→ 兜底尾声。
    last_b: Block = f.blocks[last_bi]
    if len(last_b.insts) == 0 or not block_terminated(last_b):
        emit(st, "\txorl %eax, %eax")
        emit_epilogue(st, f)
    if f.self_rec == 1:
        emit(st, cold + ":")
        emit1(st, "call", "pa_recursion_guard")
        emit1(st, "jmp", ok)
    if len(st.index_misses) > 0:
        emit_index_misses(st, f)
    if peel[0] == 1:
        o2_peel_tail(st, f, peel)
    emit(st, ".LdbgEnd" + str(f.idx) + ":")
    abi_func_end(st)
    abi_emit_size_func(st, sym)
    if len(f.scan_mask) > 0:
        # 临时区保守扫描位图：静态只读数据，地址编译期可定。
        abi_ro_section_begin(st)
        emit(st, "\t.align " + str(RT_WORD_BYTES))
        emit(st, ".Lscanmask" + str(f.idx) + ":")
        for w in f.scan_mask:
            emit(st, "\t.quad 0x" + hexpad16(w))
        abi_ro_section_end(st)
