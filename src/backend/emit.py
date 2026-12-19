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
    # stage0 cpp-final:src/ir/types.h is_terminator 的 noreturn 运行时调用清单。
    if nm in ("pa_raise", "pa_raise_value", "pa_raise_value_from"):
        return True
    if nm == "pa_raise_instance":
        return True
    if nm in ("pa_reraise", "pa_exc_reraise"):
        return True
    if nm in ("pa_eh_raise", "pa_eh_raise_value_from"):
        return True
    if nm in ("pa_eh_reraise", "pa_eh_rethrow"):
        return True
    # close 收尾重抛（stage0 RtFn::ExcReraiseValueIf）：条件重抛。
    return nm == "pa_exc_reraise_value_if"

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


def gen_call_direct(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # cpp-final:src/backend/call.cpp gen_call_direct：按 SysV 分类（整型/浮点各自计数）。
    # 栈实参：先逐个 movq 实参→%r10、再写 stack_off(%rsp)；寄存器实参按
    # 整型 %rdi.. / 浮点 %xmm0.. 装填。
    types: list[str] = []
    i0: int = 0
    while i0 < len(ins.uses):
        types.append(f.vtypes[ins.uses[i0]] if ins.uses[i0] < len(f.vtypes) else "")
        i0 += 1
    locs: list[list[int]] = classify_args_abi(st.abi, types)
    i = 0
    while i < len(ins.uses):
        off: int = locs[i][2]
        if off >= 0:
            s2: str = src_mop(f, st, ins.uses[i])
            if s2 != "%r10":
                emit2(st, "movq", s2, "%r10")
            emit2(st, "movq", "%r10", str(off) + "(%rsp)")
        i += 1
    # P3-1b：tag 数组在寄存器实参装填之前写（stage0 emit_ptag_array 位置）。
    base: int = emit_ptag_array_direct(st, m, f, ins, locs)
    i = 0
    while i < len(ins.uses):
        fp: int = locs[i][0]
        reg: int = locs[i][1]
        if reg >= 0:
            s: str = src_mop(f, st, ins.uses[i])
            if fp == 1:
                move_fp(st, "%xmm" + str(reg), s)
            elif s != st.abi.arg_int[reg]:
                emit2(st, "movq", s, st.abi.arg_int[reg])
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
    if name in ("pa_print_lock", "pa_print_sep", "pa_print_end"):
        return True
    if name == "pa_print_flush":
        return True
    if name == "pa_print_unlock":
        return True
    if name in ("pa_print_i64", "pa_print_f64", "pa_print_str"):
        return True
    if name == "pa_print_bool":
        return True
    # bytes/None/异常值/unknown 域的打印入口（普通 ABI，%rdi 一个实参；
    # pa_print_none 无实参）。
    if name in ("pa_print_bytes", "pa_print_none"):
        return True
    if name == "pa_print_any":
        return True
    return name == "pa_print_any_repr"

# call.rt 里「普通运行时调用」白名单（实参按 ABI 寄存器装填、%rax 写回）。
GENERIC_RTS: list[str] = ["pa_str_concat", "pa_list_append", "pa_str_method",
    "pa_dylib_load", "pa_dylib_close",
    "pa_template_new", "pa_interp_new", "pa_template_interps", "pa_template_strings",
    "pa_template_values", "pa_interp_value", "pa_interp_expr", "pa_interp_conv", "pa_interp_fmt",
                        "pa_int_bit_count", "pa_int_bit_length", "pa_abs_i64",
                        "pa_list_sum_i64", "pa_sorted_list", "pa_list_sorted_by", "pa_list_sort_by_inplace", "pa_repr_str",
                        "pa_list_reverse", "pa_class_new",
                        # f-string：pa_fmt_*(value, spec)。
                        "pa_big_fmt", "pa_fmt_i64", "pa_fmt_u64", "pa_fmt_bool", "pa_fmt_str",
                        # L1 批次 2：ord/chr、str 切片、sys 数据面（-O0 都是
                        # 普通 ABI 调用：实参 %rdi..，返回值 %rax）。
                        "pa_ord", "pa_chr", "pa_str_slice", "pa_sys_argv",
                        # G1 值面：list 切片（普通 ABI 调用，返回 list*）。
                        "pa_list_slice",
                        # P0：append 填充惯用法批量版（4 个整型实参，void）。
                        "pa_list_fill",
                        # heapval：str 迭代游标取码点（普通 ABI 调用）。
                         "pa_str_char_at_cursor",
                        # heapval：dict 迭代（版本/按插入序取 key）与 RuntimeError 抛。
                        "pa_dict_version", "pa_dict_key_at", "pa_raise",
                        # heapval：bytes 迭代先物化成 list[int]。
                        "pa_bytes_to_list",
                        "pa_sys_stream", "pa_file_write", "pa_sys_exit",
                        # G8：open/配置/读/行读/关/刷 + sys.exit(str)。
                        "pa_file_open", "pa_file_config", "pa_file_read",
                        "pa_file_readline", "pa_file_readlines", "pa_file_close", "pa_file_flush",
                        # cov：file 方法余项（seek/tell/truncate/fileno/
                        # isatty/readable/writable/seekable/writelines；普通 ABI：
                        # 文件指针/整型实参进 %rdi..，int/bool/void 返回 %rax）。
                        "pa_file_seek", "pa_file_tell", "pa_file_truncate", "pa_file_fileno",
                        "pa_file_isatty", "pa_file_readable", "pa_file_writable",
                        "pa_file_seekable", "pa_file_writelines",
                        "pa_sys_exit_str",
                        # G2：str->float 是普通 ABI 调用（double 返回在 %xmm0）。
                        "pa_str_to_f64",
                        # G7/G9：bytes 构造/解码、str 编码、u64 打印。
                        "pa_bytes_from_list", "pa_bytes_decode", "pa_str_encode",
                        # bytes(int) → 零填充缓冲（stage0 RtFn::BytesZeros；
                        # 普通 ABI：i64 进 %rdi，bytes* 返回在 %rax）。
                        "pa_bytes_zeros",
                        "pa_print_u64",
                        # G14：list.pop / list.insert（普通 ABI 调用）。
                        "pa_list_del_index", "pa_list_insert",
                        # cover2：list.clear / dict.clear（普通 ABI 调用）。
                        "pa_list_set_len", "pa_dict_clear",
                        "pa_str_concat_i64",
                        "pa_list_set", "pa_strvec_get", "pa_strvec_set", "pa_strvec_append",
                        "pa_strvec_split", "pa_strvec_split_read", "pa_strvec_snapshot",
                        "pa_strmap_set", "pa_strmap_get", "pa_strmap_get_or",
                        "pa_strmap_contains", "pa_strmap_bump",
                        # G11：dict 数据面（普通 ABI 调用）。
                        "pa_dict_new", "pa_dict_set", "pa_dict_get",
                        "pa_dict_contains", "pa_list_contains_i64",
                        "pa_list_contains_f64", "pa_list_contains_str",
                        "pa_str_contains",
                        # list(x)/list() 的容器转换（普通 ABI：pa_str_to_list /
                        # pa_list_copy / 空表 pa_list_new(0, kind)）。
                        "pa_str_to_list", "pa_list_copy", "pa_list_new",
                        # len_bytes（str/bytes 的 UTF-8 字节长度）与
                        # int(str) 的字符串解析 pa_str_to_i64(s, base)。
                        "pa_len_bytes", "pa_str_to_i64", "pa_str_to_f64",
                        # 枚举成员 repr 的 int -> str（普通 ABI：i64 进 %rdi，
                        # str* 返回在 %rax）。
                        "pa_str_from_i64",
                        # B13 余项：hex/oct/bin 的整数基转换（普通 ABI：
                        # (value, base) -> str*；u64/big 各自入口）；dict((k, v)
                        # 对可迭代) 构造（6 个整型/指针实参）。
                        "pa_int_to_base", "pa_uint_to_base", "pa_big_to_base",
                        "pa_dict_from_pairs",
                        # G10（P3 big）：指针/整数实参走整型寄存器，返回值
                        # 按 dst 静态类型落 %rax/%xmm0（与 stage0 call_rt.cpp
                        # 的 gen_rt_iN / gen_rt_i1f1 分组一致）。f64 实参的特例
                        # （pa_big_from_f64 / pa_big_cmp_f64）在下面单独发。
                        "pa_big_from_i64", "pa_big_from_u64", "pa_big_to_i64",
                        "pa_big_to_f64", "pa_big_from_str", "pa_big_truth",
                        "pa_complex_neg", "pa_big_neg", "pa_big_not", "pa_big_abs", "pa_big_str",
                        "pa_big_add", "pa_big_sub", "pa_big_mul",
                        "pa_big_floordiv", "pa_big_mod", "pa_big_pow",
                        "pa_big_truediv", "pa_big_cmp", "pa_big_and",
                        "pa_big_or", "pa_big_xor", "pa_big_lshift",
                        "pa_big_rshift",
                        # G15（部分）：raise 的异常值构造/抛出是普通 rt 调用。
                        "pa_exc_value_new", "pa_raise_value_from",
                        # cover2：自定义异常类的父子名登记（普通 ABI）。
                        "pa_exc_register",
                        # G15：零开销异常（表驱动）的运行时调用全是普通 ABI；
                        # landing pad 的 pa_eh_land 特例在 gen_call_rt 里单独处理。
                        "pa_eh_raise_value_from", "pa_eh_raise", "pa_reraise",
                        "pa_eh_reraise", "pa_eh_rethrow", "pa_eh_leave",
                        "pa_exc_accept", "pa_exc_done", "pa_exc_matches",
                        "pa_exc_accept_value",
                        # L4：str(异常值) → pa_exc_value_str(v) 返回新堆串。
                        "pa_exc_value_str",
                        # R-COV：异常值属性/类型名（普通 ABI：单指针实参 %rdi，
                        # 返回 %rax；args 借用一个 tuple/list，cause 借用指针）。
                        "pa_exc_value_args", "pa_exc_value_cause",
                        "pa_exc_value_context", "pa_exc_value_suppressed", "pa_exc_explicit_cause",
                        "pa_exc_value_type_name", "pa_is_exc",
                        # R-COV：富异常抛实例/接受实例（普通 ABI：两指针实参
                        # 进 %rdi/%rsi；accept 无实参、返回实例指针 %rax）。
                        "pa_raise_instance", "pa_exc_accept_instance",
                        # R-COV：多位置实参异常构造（stage0 ExcValueNewArgs，
                        # (str* type, list* args) -> exc_value*）。
                        "pa_exc_value_new_args",
                        # L5：time.perf_counter() → 无参 double 返回（%xmm0），
                        # 普通 ABI 调用（stage0 import_native.cpp）。
                        "pa_time_perf_counter",
                        # 模块类 unknown 域返回的 RC 保守路径（普通 ABI 调用；
                        # stage0 cpp-final:src/backend/call_rc.cpp GenRtI1）。
                       "pa_rc_temp_unknown", "pa_rc_inc_unknown", "pa_rc_dec_unknown"]

# unknown 域的 str()/repr()（普通 ABI：一个指针实参，返回新堆串）。
GENERIC_RTS += ["pa_str_any", "pa_repr_any", "pa_repr_set", "pa_repr_tuple", "pa_hash_value"]
# m4-parity：lang_gaps 运行期入口（stage0 RtFn -O0 普通 ABI 直调）：入口
# 门控置位、类方法名→槽登记、运行期 isinstance 探针、bytes 的 lang_gaps repr。
GENERIC_RTS += ["pa_lang_gaps_enable", "pa_method_register"]
# 类属性动态派发的运行期类号查询（stage0 RtFn::ObjClassId 同 ABI）。
GENERIC_RTS.append("pa_obj_class_id")
GENERIC_RTS += ["pa_is_instance_of", "pa_repr_bytes"]
# 模块链：stdlib 内部 intrinsic 的 rt 入口（普通 ABI：整型寄存器实参、%rax
# 返回；堆返回进临时栈 = 调用方压栈口径）——base64/hashlib/pprint/string/
# traceback/contextlib 的 __pa_* 专用名。
GENERIC_RTS += ["pa_b64encode", "pa_b64decode", "pa_sha256_digest",
                "pa_sha256_hex", "pa_str_capwords", "pa_any_dict_items",
                "pa_tb_frames", "pa_exc_class_is_a", "pa_method_call0"]
# 模块链：file 对象属性入口（stage0 RtFn::File*，普通 ABI：文件指针进 %rdi）。
GENERIC_RTS += ["pa_file_name", "pa_file_mode", "pa_file_encoding",
                "pa_file_errors", "pa_file_closed"]
# 模块链：内建异常类当值 → 运行期类对象单例（stage0 RtFn::ExcClassObj）。
GENERIC_RTS += ["pa_exc_class_obj"]
# 异常类对象间 issubclass 的运行期父子判定（stage0 RtFn::ExcSubclass）。
GENERIC_RTS += ["pa_exc_subclass"]
# 异常类值当构造器（stage0 RtFn::ExcClassValueNew/Args，普通 ABI i2）。
GENERIC_RTS += ["pa_exc_class_value_new", "pa_exc_class_value_new_args"]
# 模块链：weakref 底层原语（stage0 RtFn::WeakNew/WeakGet/WeakCount，普通 ABI）。
GENERIC_RTS += ["pa_weakref_new", "pa_weakref_get", "pa_weakref_count"]
# m4-parity：容器相等（dataclass __eq__ 的字段比较）普通 ABI 直调。
GENERIC_RTS += ["pa_list_eq", "pa_dict_eq", "pa_any_index"]  # qdebt：unknown 基座下标（stage0 RtFn::AnyIndex，普通 ABI）
# dict 打印（键/值列表物化 + 异构 dict 的运行期 repr）。
GENERIC_RTS += ["pa_dict_keys", "pa_dict_values"]
GENERIC_RTS += ["pa_dict_items", "pa_repr_dict_any"]
# 多位置实参 raise（stage0 RtFn::RaiseArgs，(str* type, list* args) -> void，
# noreturn；普通 ABI 两实参 %rdi/%rsi）。
GENERIC_RTS.append("pa_raise_args")
# 老 setjmp 异常路径（for 类迭代协议 / legacy try）：HandlerPush/Leave/Discard、
# ExcClear/ExcReraise 都是普通 ABI 运行时调用（-O0 无内联）。
# T-COV-2：堆闭包分配（stage0 RtFn::ClosureNew，(code*, ncap) -> func*；
# 普通 ABI 两整型实参，返回堆指针在 %rax）。
GENERIC_RTS += ["pa_closure_new", "pa_handler_push"]
GENERIC_RTS += ["pa_handler_leave", "pa_handler_discard"]
GENERIC_RTS += ["pa_exc_clear", "pa_exc_reraise"]
# With：landing pad 里 __exit__ 的异常上下文实参（() -> str*，普通 ABI）。
GENERIC_RTS += ["pa_exc_type_name", "pa_exc_message"]
# unknown 域动态算术/比较（i5：op/desc 常量 + 两个操作数；结果 %rax）。
GENERIC_RTS += ["pa_any_arith", "pa_any_cmp",
                "pa_dyn_none", "pa_dyn_bool", "pa_dyn_is_bool",
                "pa_dyn_from_optional", "pa_dyn_to_optional"]
# T-COV B04：operator.setitem/delitem 的 unknown 兜底（普通 ABI：3/2 个
# 机器字实参；stage0 gen_rt_i3 按 args.size() 截断）。
GENERIC_RTS += ["pa_any_setindex", "pa_any_delindex"]
# cover1/ B18/ B02：生成器流式迭代、unknown 可迭代物化、数值解盒
# （AnyToF64/AnyToI64）、AnyIsFloat 与 isinstance 运行期探针（gen_rt_i1）。
GENERIC_RTS += ["pa_gen_next_opt", "pa_any_iter_list", "pa_any_to_f64", "pa_any_to_i64", "pa_any_index_i64", "pa_any_is_float", "pa_is_str", "pa_is_seq", "pa_is_dict", "pa_is_complex", "pa_dyn_get_attr", "pa_is_named_class"]
# yield from 委托协议（stage0 RtFn::GenSendOpt / GenThrowOpt）：
# (gen*, sent, ok*) -> 值 / (gen*, exc, ok*) -> 值。ok 出参是槽地址
# （slot.addr），第三个机器字实参按普通 ABI 进 %rdx。
GENERIC_RTS += ["pa_gen_send_opt", "pa_gen_throw_opt"]
# close 重放期间取出待重抛异常 / 收尾重抛（stage0 RtFn::ExcTakeValue /
# ExcReraiseValueIf）。前者无实参返回异常值（堆指针），后者按异常值重抛。
GENERIC_RTS += ["pa_exc_take_value", "pa_exc_reraise_value_if"]
# covmod：序列重复/拼接、dict 合并、range 值域（stage0 RtFn 普通 ABI：
# 整型/指针实参按序进 %rdi..，返回值 %rax；均为无内联的 -O0 直调）。
GENERIC_RTS += ["pa_str_repeat", "pa_bytes_repeat"]
GENERIC_RTS += ["pa_bytes_concat", "pa_list_repeat"]
GENERIC_RTS += ["pa_list_extend", "pa_dict_copy"]
GENERIC_RTS += ["pa_dict_update", "pa_dict_update_f64", "pa_range_new"]
GENERIC_RTS += ["pa_range_len", "pa_range_get"]
GENERIC_RTS += ["pa_range_first", "pa_range_stop"]
GENERIC_RTS += ["pa_range_step", "pa_range_to_list"]
GENERIC_RTS += ["pa_dict_get_or", "pa_list_inplace_repeat"]
GENERIC_RTS.append("pa_list_copy_range")
# M2：list 后缀原地收缩（stage0 RtFn::ListSelfSuffix，i3：list* 实参 +
# lo/hi 两 int 进 %rdi/%rsi/%rdx；void 返回，dst 仅 IR 记账不落寄存器）。
GENERIC_RTS.append("pa_list_self_suffix")
# T-COV B15：动态元素写入（pa_list_prep 定型）/ bytes 下标与切片（普通 ABI）。
GENERIC_RTS += ["pa_list_prep", "pa_bytes_at", "pa_bytes_slice"]
GENERIC_RTS.append("pa_any_setindex")
# covunk：B17 数值内建面（sum(float 列表)/round(int 与 big)；普通 ABI，
# pa_list_sum_f64 返回 double 在 %xmm0）。
GENERIC_RTS += ["pa_list_sum_f64", "pa_round_i64"]
GENERIC_RTS.append("pa_big_round")
# M2：min/max(int/bool 列表) 的 -O2 SIMD 归约（stage0 RtFn::ListMinI64/
# ListMaxI64，普通 ABI：list* 实参进 %rdi，int 返回在 %rax）。
GENERIC_RTS += ["pa_list_min_i64", "pa_list_max_i64"]
# M2：str_iadd 原地追加（stage0 RtFn::StrAddSlot，普通 ABI：slot 地址 + str*
# 两指针实参进 %rdi/%rsi，void）。
GENERIC_RTS.append("pa_str_iadd_slot")
# covunk：三参 pow 的 big 模幂（3 个 big* 实参进 %rdi/%rsi/%rdx，%rax 返回）。
GENERIC_RTS.append("pa_big_pow_mod")
# T-COV async：协程异常上下文挂载/摘下与 asyncio.run 驱动（stage0
# RtFn::ExcEnter/ExcLeave/AsyncioRun，普通 ABI：整型/指针实参按序进 %rdi..，
# int/void 返回在 %rax）。pa_asyncio_sleep 走浮点编组，单独分支。
GENERIC_RTS += ["pa_exc_enter", "pa_exc_leave"]
GENERIC_RTS.append("pa_truth_unknown")
# weakref 旁表入口（stage0 RtFn::WeakNew 2 实参 / WeakGet / WeakCount 1 实参，
# 普通 ABI：实参 %rdi.. 按序、返回值 %rax；模块模式编译 stdlib/weakref.py 时直调）。
GENERIC_RTS += ["pa_weakref_new", "pa_weakref_get", "pa_weakref_count"]
GENERIC_RTS.append("pa_asyncio_run")

# T-COV B04：原生模块类（datetime/pathlib/re/collections.deque）的 rt 入口 ——
# 普通 ABI 调用（实参 %rdi..，返回值按 dst 静态类型落 %rax/%xmm0；tuple/堆返回在 %rax）。
GENERIC_RTS += [
    "pa_date_new", "pa_datetime_new", "pa_datetime_now", "pa_timedelta_new", "pa_datetime_isoformat",
    "pa_datetime_strftime", "pa_datetime_field", "pa_datetime_str", "pa_datetime_replace", "pa_timedelta_field",
    "pa_timedelta_total_seconds", "pa_timedelta_str", "pa_path_new", "pa_path_str", "pa_path_name",
    # datetime/timedelta 的算术与比较入口（stage0 expr_ops.cpp /
    # compare_ops.cpp 直调这些 rt 符号；普通 ABI：实参 %rdi..，返回值 %rax）。
    "pa_datetime_diff", "pa_datetime_add_delta", "pa_datetime_cmp",
    "pa_timedelta_add", "pa_timedelta_sub", "pa_timedelta_mul", "pa_timedelta_neg",
    "pa_timedelta_cmp", "pa_timedelta_floordiv_int", "pa_timedelta_truediv_int",
    "pa_timedelta_floordiv_td", "pa_timedelta_truediv_td",
    "pa_path_stem", "pa_path_suffix", "pa_path_parent", "pa_path_parts", "pa_path_exists",
    "pa_path_is_file", "pa_path_is_dir", "pa_path_is_absolute", "pa_path_read_text", "pa_path_write_text",
    "pa_path_read_bytes", "pa_path_write_bytes", "pa_path_iterdir", "pa_path_glob", "pa_path_rglob",
    "pa_path_join", "pa_path_relative_to", "pa_path_resolve", "pa_path_absolute", "pa_path_with_suffix",
    "pa_path_with_name", "pa_path_touch", "pa_path_mkdir", "pa_os_remove", "pa_os_rmdir",
    "pa_any_path_str", "pa_re_compile", "pa_re_search_str", "pa_re_findall_str", "pa_re_finditer_str",
    "pa_re_sub_str", "pa_re_subn_str", "pa_re_split_str", "pa_re_escape", "pa_re_purge",
    # sub() 的 repl 是函数时的入口（pa_re_sub_fn(recv, closure, text, count)）
    # ——普通 ABI：实参 %rdi..，返回 str* 落 %rax（i4 编组，与 pa_re_sub 同款）。
    "pa_re_sub_fn",
    "pa_re_search", "pa_re_findall", "pa_re_finditer", "pa_re_sub", "pa_re_subn",
    "pa_re_split", "pa_re_group", "pa_re_group_str", "pa_re_groups", "pa_re_groupdict",
    "pa_re_start", "pa_re_end", "pa_re_span", "pa_re_expand", "pa_re_pattern_str",
    "pa_re_pattern_flags", "pa_re_pattern_groups", "pa_re_lastindex", "pa_re_lastgroup",
]

GENERIC_RTS += ["pa_zip2_list", "pa_zip_star", "pa_minmax_by_keys",
                "pa_int_from_bytes", "pa_float_fromhex", "pa_bytes_fromhex",
                # B13：enumerate 物化（list[tuple[int,E]]，普通 ABI）。
                "pa_enumerate_list", "pa_enumerate_list_start",
                # cov-loop：3+ 参 zip / reversed / dict 下标 del 入口。
                "pa_zipn_list", "pa_list_reversed", "pa_dict_remove", "pa_list_slice_del", "pa_list_slice_assign"]  # B22：list 切片删/赋

# T-COV cov-unk：unknown 域的运行时入口（stage0 RtFn::AnyLen/ListIndex/
# ListContains 普通 ABI：整型/指针实参按序进 %rdi..，返回值 %rax）。
GENERIC_RTS += ["pa_any_len", "pa_list_index"]
GENERIC_RTS += ["pa_any_contains", "pa_list_contains"]
# cov-set：set/frozenset 数据面 + dict 方法余项（stage0 RtFn 普通 ABI：
# 整型/指针实参按序进 %rdi..，返回值 %rax；pa_dict_pop/pop_last 的 float 值
# 按位模式返回，已在 asm_func.rt_raw_ret 登记）。
GENERIC_RTS += ["pa_set_from_list", "pa_set_union"]
GENERIC_RTS += ["pa_set_intersection", "pa_set_difference"]
GENERIC_RTS.append("pa_set_symdiff")
GENERIC_RTS.append("pa_set_intersect_update")
GENERIC_RTS.append("pa_set_difference_update")
GENERIC_RTS.append("pa_set_symdiff_update")
GENERIC_RTS.append("pa_set_eq")
GENERIC_RTS.append("pa_set_cmp")
GENERIC_RTS.append("pa_dict_remove")
GENERIC_RTS.append("pa_dict_pop")
GENERIC_RTS.append("pa_dict_popitem")
GENERIC_RTS.append("pa_dict_pop_last")
# T-COV B14：方法面扩批的普通 ABI 运行时入口（实参 %rdi.. 按序、返回值 %rax；gen_rt_iN 分组）。
GENERIC_RTS += ["pa_list_sort", "pa_list_count", "pa_str_partition"]
GENERIC_RTS += ["pa_bytes_method", "pa_bytes_hex"]
# cov：`x in range(...)`（RangeContains i2）、unknown→big（AnyToBig i1，
# 指针返回在 %rax）——普通 ABI 直调。
GENERIC_RTS += ["pa_range_contains", "pa_any_to_big"]
GENERIC_RTS += ["pa_int_as_integer_ratio", "pa_int_to_bytes"]
GENERIC_RTS += ["pa_dict_get_opt"]
GENERIC_RTS.append("pa_gen_close")
GENERIC_RTS.append("pa_dyn_check")  # qdebt P0：DynCheck (v,kind,cid) i3 普通 ABI、void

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
                       "pa_is_dict", "pa_is_str", "pa_is_complex",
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
    emit(st, "\tmovl -16(" + abi_arg_i(st, 0) + "), %eax")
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
    emit(st, "\tmovl -16(" + abi_arg_i(st, 0) + "), %eax")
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
    if rt in ("pa_any_arith", "pa_any_cmp", "pa_any_big_binary"):
        abi_emit_int_arg(st, 0, src_mop(f, st, ins.uses[0]))
        abi_emit_int_arg(st, 1, src_mop(f, st, ins.uses[1]))
        abi_emit_int_arg(st, 2, any_tag_arg(f, rt, ins.uses[1]))
        abi_emit_int_arg(st, 3, src_mop(f, st, ins.uses[2]))
        abi_emit_int_arg(st, 4, any_tag_arg(f, rt, ins.uses[2]))
        if rt == "pa_any_arith":
            abi_emit_int_arg(st, 5, "$" + str(any_reuse_arg(st, f, ins)))
        callee: str = "pa_any_arith_t"
        if rt == "pa_any_cmp":
            callee = "pa_any_cmp_t"
        elif rt == "pa_any_big_binary":
            callee = "pa_any_big_binary_t"
        if st.abi.win64 == 1 and rt != "pa_any_cmp":
            callee = callee + "_win"
        emit1(st, "call", callee)
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            d: str = dst_mop(f, st, ins.dst)
            if rt == "pa_any_cmp":
                emit2(st, "movq", "%rax", d)
            else:
                abi_emit_ret_pair(st, d, tag_mem(f, ins.dst) if vreg_tagged(f, ins.dst) == 1 else "")
        return
    if rt in ("pa_any_neg", "pa_any_invert"):
        abi_emit_int_arg(st, 0, src_mop(f, st, ins.uses[0]))
        abi_emit_int_arg(st, 1, tag_src(f, ins.uses[0]))
        if rt == "pa_any_neg":
            abi_emit_int_arg(st, 2, "$" + str(any_reuse_arg(st, f, ins)))
        callee_un: str = "pa_any_neg_t" if rt == "pa_any_neg" else "pa_any_invert_t"
        if st.abi.win64 == 1:
            callee_un = callee_un + "_win"
        emit1(st, "call", callee_un)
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
    # T-COV B04：rtfn 声明实参个数 < IR call.rt 实参个数时按 stage0
    # gen_rt_args_n 口径截断（min(uses, N)）；截断表在 asm_func.py 的
    # rt_use_count（pa_re_subn_str i4 / pa_queue_new i1 同口径）。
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
    for nm in GENERIC_RTS:
        if nm == name:
            return True
    return False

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
