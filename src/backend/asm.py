# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm.py —— selfhost/asm.py 第 2/2 段（原行 711-1456，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：asm_func.py → asm_data.py → asm.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


def gen_load_extern(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # C 全局变量：按声明宽度从符号地址加载（cffi gen_load_extern 同口径）。
    if ins.gidx < 0 or ins.gidx >= len(m.extern_vars):
        fail("bad load.extern: " + ins.text)
    r: list[str] = ext_var_split(m.extern_vars[ins.gidx])
    sym: str = r[0]
    kind: str = r[1]
    if sym == "" or EXT_IDENT_CHARS.find(sym[0]) < 0:
        fail("bad load.extern symbol: " + ins.text)
    d: str = dst_mop(f, st, ins.dst)
    if kind.startswith("A"):
        # records：T[N] 外部数组变量 = 符号地址（数组名退化为指针）。
        emit2(st, "leaq", sym + "(%rip)", "%rax")
        move_to(st, d, "%rax")
        return
    if kind == "f":
        emit2(st, "movsd", sym + "(%rip)", "%xmm0")
        move_fp(st, d, "%xmm0")
        return
    if kind == "F":
        emit2(st, "movss", sym + "(%rip)", "%xmm0")
        emit1(st, "cvtss2sd", "%xmm0, %xmm0")
        move_fp(st, d, "%xmm0")
        return
    if kind == "d":
        emit1(st, "movslq", sym + "(%rip), %rax")
    elif kind == "u":
        emit1(st, "movl", sym + "(%rip), %eax")
    elif kind == "x":
        emit1(st, "movsbq", sym + "(%rip), %rax")
    elif kind == "X":
        emit1(st, "movzbq", sym + "(%rip), %rax")
    elif kind == "h":
        emit1(st, "movswq", sym + "(%rip), %rax")
    elif kind == "H":
        emit1(st, "movzwq", sym + "(%rip), %rax")
    elif kind == "B":
        emit1(st, "movzbl", sym + "(%rip), %eax")
    elif kind in ("s", "S"):
        emit2(st, "movq", sym + "(%rip)", st.abi.arg_int[0])
        emit1(st, "call", "pa_str_from_cstr" if kind == "s" else "pa_str_from_cstr_opt")
        move_to(st, d, "%rax")
        return
    else:
        emit1(st, "movq", sym + "(%rip), %rax")
    move_to(st, d, "%rax")


def gen_store_extern(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # C 全局变量写回：按声明宽度（C++ cpp-final:src/backend/cffi.cpp gen_store_extern 同口径）。
    if ins.gidx < 0 or ins.gidx >= len(m.extern_vars):
        fail("bad store.extern: " + ins.text)
    r: list[str] = ext_var_split(m.extern_vars[ins.gidx])
    sym: str = r[0]
    kind: str = r[1]
    if sym == "" or EXT_IDENT_CHARS.find(sym[0]) < 0:
        fail("bad store.extern symbol: " + ins.text)
    src: str = src_mop(f, st, ins.uses[0])
    if kind == "f":
        move_fp(st, "%xmm0", src)
        emit2(st, "movsd", "%xmm0", sym + "(%rip)")
        return
    if kind == "F":
        move_fp(st, "%xmm0", src)
        emit1(st, "cvtsd2ss", "%xmm0, %xmm0")
        emit2(st, "movss", "%xmm0", sym + "(%rip)")
        return
    emit2(st, "movq", src, "%rax")
    if kind in ("d", "u"):
        emit2(st, "movl", "%eax", sym + "(%rip)")
    elif kind in ("x", "X", "B"):
        emit2(st, "movb", "%al", sym + "(%rip)")
    elif kind in ("h", "H"):
        emit2(st, "movw", "%ax", sym + "(%rip)")
    else:
        emit2(st, "movq", "%rax", sym + "(%rip)")


# ── scalar/ptr：C 指针解引用（stage0 cpp-final:src/backend/cffi.cpp gen_ptr_load/store）──
def gen_ptr_load(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%r11")
    lw: int = 4 if ins.op == "ptr.load4f" else ty_elem_size(ins.typ)
    emit(st, "\tleaq (%rax,%r11," + str(lw) + "), %rax")
    if ins.op == "ptr.load4f":
        emit1(st, "movss", "(%rax), %xmm0")
        emit1(st, "cvtss2sd", "%xmm0, %xmm0")
        move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        return
    t: str = ins.typ
    if t == "i8":
        emit1(st, "movsbq", "(%rax), %rax")
    elif t in ("u8", "bool"):
        emit1(st, "movzbl", "(%rax), %eax")
    elif t == "i16":
        emit1(st, "movswq", "(%rax), %rax")
    elif t == "u16":
        emit1(st, "movzwl", "(%rax), %eax")
    elif t == "i32":
        emit1(st, "movslq", "(%rax), %rax")
    elif t == "u32":
        emit1(st, "movl", "(%rax), %eax")
    else:
        emit1(st, "movq", "(%rax), %rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_ptr_store(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%r11")
    w: int = 8
    if ins.op == "ptr.store1":
        w = 1
    elif ins.op == "ptr.store2":
        w = 2
    elif ins.op == "ptr.store4":
        w = 4
    elif ins.op == "ptr.store4f":
        w = 4
    emit(st, "\tleaq (%rax,%r11," + str(w) + "), %rax")
    if ins.op == "ptr.store4f":
        move_fp(st, "%xmm0", src_mop(f, st, ins.uses[2]))
        emit1(st, "cvtsd2ss", "%xmm0, %xmm0")
        emit1(st, "movss", "%xmm0, (%rax)")
        return
    emit2(st, "movq", src_mop(f, st, ins.uses[2]), "%rcx")
    if w == 1:
        emit1(st, "movb", "%cl, (%rax)")
    elif w == 2:
        emit1(st, "movw", "%cx, (%rax)")
    elif w == 4:
        emit1(st, "movl", "%ecx, (%rax)")
    else:
        emit1(st, "movq", "%rcx, (%rax)")

# ── B07：asyncio 模块成员表 / Task·Future 方法集的 asm 侧（段尾，避开
# canonical splice 的 asm.py 裁尾）──────────────────────────────────────
# stage0 ir/rtfn.def 的分组：i1/i2/none 走普通 ABI（GENERIC_RTS）。pa_queue_new 在
# stage0 声明成 i1（IR 的第二实参 result_kind 按 gen_rt_args_n 截断丢弃）；f1 的
# pa_timeout_new 与 i1f1 的 pa_asyncio_wait_for 走浮点编组，单独发射。
GENERIC_RTS += [
    "pa_asyncio_future_new", "pa_event_new", "pa_lock_new", "pa_sem_new",
    "pa_taskgroup_new", "pa_asyncio_gather", "pa_asyncio_create_task",
    "pa_asyncio_wait_fd", "pa_asyncio_task_done", "pa_asyncio_task_cancel",
    "pa_asyncio_task_cancelled", "pa_future_done", "pa_future_cancel",
    "pa_future_cancelled", "pa_queue_new",
]
# covasync3：asyncio 原语实例方法（Event/Lock/Semaphore/Queue）的 rt 入口
# （stage0 ir/rtfn.def：i1/i2/none 全走普通 ABI；float 编组只用于 timeout 类）。
GENERIC_RTS += [
    "pa_event_set", "pa_event_is_set", "pa_event_wait",
    "pa_lock_acquire", "pa_lock_release", "pa_lock_locked",
    "pa_sem_acquire", "pa_sem_release", "pa_sem_locked",
    "pa_queue_put", "pa_queue_get", "pa_queue_qsize", "pa_queue_empty",
    "pa_queue_full", "pa_queue_join", "pa_queue_task_done",
    "pa_queue_put_nowait", "pa_queue_get_nowait", "pa_gen_next", "pa_gen_send",
    "pa_builtin_iter", "pa_next_default", "pa_check_seq_send", "pa_gen_close_value",
    "pa_any_is_none", "pa_dyn_none", "pa_dyn_bool", "pa_dyn_is_bool",
    "pa_dyn_from_optional", "pa_dyn_to_optional",
    "pa_gen_throw", "pa_handler_rearm", "pa_handler_free", "pa_handler_suspend",
]

# ── T-COV async：resume 的 gen 帧分析（段尾挪入 asm.py 保持 asm_func <=1200 行）──
def abel_gen_slots(f: Func) -> None:
    # resume：命名槽在堆帧里（%r15 基址），不参与命名槽提升；
    # 唯一 push 的 callee-saved 是 %r15（帧基址）。
    i: int = 0
    while i < f.n_named:
        f.slot_reg[i] = ""
        i += 1
    f.n_saved = 1
    f.saved_regs = ["%r15"]

def abel_gen_frame_reset(f: Func) -> None:
    # resume 帧不压 PyAdamasFrame（槽所有权走 gcrel，不入帧记录）。
    f.owned = []
    f.owned_unknown = []
    f.scan = []
    f.scan_words = 0
    f.scan_mask = []
    f.rec_entries = 0
    f.rec_words = 0


def rt_use_count(ins: Inst) -> int:
    # stage0 gen_rt_args_n 的截断口径：rtfn.def 声明实参数 < IR 实参数时取声明值。
    n: int = len(ins.uses)
    if ins.rt == "pa_re_subn_str" and n > 4:
        n = 4
    if ins.rt == "pa_queue_new" and n > 1:
        n = 1
    return n

def make_list_kind(f: Func, ins: Inst) -> int:
    # stage0 gen_make_list 的 MakeList.imm：IR dump 不打印，未定型 3（list[unknown]）
    # 时从元素静态类别还原——字面量由 lower 的 list_kind_filled 退化到 2，但合成
    # MakeList（asyncio.gather 的实参列表，lower_asyncio.cpp 置 imm=1）不是。
    # 判据保守：仅「全部元素 vreg 类型相同且为堆」才认 1，其余 2（不猜混合）。
    if len(ins.uses) == 0:
        return 3
    vt0: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if ty_class(f.types, vt0) != 1:
        return 2
    i: int = 1
    while i < len(ins.uses):
        vt1: str = f.vtypes[ins.uses[i]] if ins.uses[i] < len(f.vtypes) else ""
        if vt1 != vt0:
            return 2
        i += 1
    return 1

def gen_async_special_rt(st: EmitState, f: Func, ins: Inst) -> bool:
    # 返回 1 = 已发射；0 = 不属于本分支。
    if ins.rt == "pa_timeout_new":
        # stage0 GenRtF1：double 秒数进 %xmm0；Timeout 指针在 %rax。
        emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
        emit1(st, "call", "pa_timeout_new")
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            dto: str = dst_mop(f, st, ins.dst)
            if dto != "%rax":
                emit2(st, "movq", "%rax", dto)
        return True
    if ins.rt == "pa_asyncio_wait_for":
        # stage0 GenRtI1F1：awaitable 指针 arg0、double 秒数 xmm0/xmm1；协程指针 %rax。
        abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
        abi_emit_arg(st, 1, 1, 0, src_mop(f, st, ins.uses[1]))
        emit1(st, "call", "pa_asyncio_wait_for")
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            dwf: str = dst_mop(f, st, ins.dst)
            if dwf != "%rax":
                emit2(st, "movq", "%rax", dwf)
        return True
    return False

def rt_raw_ret(rt: str) -> bool:
    # cpp-final:src/backend/call_inst.cpp 的 raw_ret 集合：这些运行期入口**总是返回机器字**
    # （%rax），哪怕静态类型是 float —— 它们把 double 的位模式塞进 int64 返回
    # （多态返回值、按位取元素等）。float dst 时要先把位模式从 %rax 搬到
    # %xmm0（movq 的 GPR->XMM 形式），再按浮点落位；不能读调用后的 %xmm0。
    #   * DictKeyAt：dict 的 key 一律机器字，float key 的位模式也从 rax 取；
    #   * dict 取值全家（DictGet/GetOr/GetOpt/Pop/PopLast）：运行时签名统一
    #     int64_t，float 值按位模式原样从 rax 返回；
    #   * JsonLoads/JsonOp：运行时统一返回 int64 位模式；
    #   * DynAttrGetF：float 域 __getattr__ 入口把 double 位模式塞进 %rax。
    if rt == "pa_dict_key_at":
        return True
    if rt in ("pa_dict_get", "pa_dict_get_or", "pa_dict_get_opt"):
        return True
    if rt in ("pa_dict_pop", "pa_dict_pop_last"):
        return True
    if rt in ("pa_json_loads", "pa_json_op"):
        return True
    return rt == "pa_dyn_attr_get_f"

# cov-eq：容器/字符串相等与 % 格式化的 rt 注册（GENERIC_RTS 在此追加，
# 与 asm_emit.py 的常规注册同效；asm_emit.py 已达 1200 行硬限）。
# cov-eq：集合/range 相等（pa_set_eq/pa_range_eq 都是 2 实参普通 ABI）与
# Optional[str] 的 NULL 安全相等探针（pa_str_eq_unknown(obj, str)）。
GENERIC_RTS.append("pa_set_eq")
GENERIC_RTS += ["pa_range_eq", "pa_range_sum_i64", "pa_range_sum_f64", "pa_range_any", "pa_range_all"]
GENERIC_RTS.append("pa_str_eq_unknown")
# cov-eq：str/bytes 的 % 格式化（stage0 RtFn::StrPercentFormat，4 实参：
# pat、实参 list/tuple、元素描述串、bytes 标志；返回新堆 str/bytes）。
GENERIC_RTS.append("pa_percent_format")
# B06：类对象值面 —— 类名/类 repr 的普通 ABI 直调（stage0 RtFn::
# ClassNameAny / ClassRepr；%rdi 实参、%rax 返回 str*）。
GENERIC_RTS.append("pa_class_name_any")
GENERIC_RTS.append("pa_class_repr")
# B13：itertools.chain.from_iterable 的运行期入口（stage0 RtFn::ChainFromIterable，
# 普通 ABI：list* -> list*）。lower_itertools 早已发射该调用，asm 侧漏注册导致
# canonical 前端 IR 通过、发射期 fail-closed（unsupported call.rt）。
GENERIC_RTS.append("pa_iter_chain_from_iterable")
# B17：元组 repr/str（stage0 RtFn::ReprTuple，普通 ABI：(list*, kind) -> str*）。
GENERIC_RTS.append("pa_repr_tuple")
# B17：complex 值面（stage0 RtFn::ComplexNew/ComplexStr；普通 ABI：
# (f64, f64) -> complex* / (complex*) -> str*）。
GENERIC_RTS += ["pa_complex_new", "pa_complex_str", "pa_complex_eq_unknown", "pa_complex_abs",
                "pa_complex_add", "pa_complex_sub", "pa_complex_mul", "pa_complex_div",
                "pa_complex_eq", "pa_complex_truth", "pa_range_repr"]
GENERIC_RTS += ["pa_complex_real", "pa_complex_imag", "pa_complex_conj", "pa_buffer_len", "pa_buffer_new",
                "pa_buffer_get_i64", "pa_buffer_get_f64", "pa_buffer_set_i64", "pa_buffer_set_f64"]
def build_class_meta(m: Module, src: Src) -> None:
    if len(m.cls_names) != len(src.cls_names):
        fail("class count mismatch: IR=" + str(len(m.cls_names)) + " src=" +
             str(len(src.cls_names)))
    i: int = 0
    while i < len(m.cls_names):
        cname: str = m.cls_names[i]
        if src.cls_names[i] != cname:
            fail("class order mismatch: " + cname + " vs " + src.cls_names[i])
        fields: list[str] = src.cls_fields[i]
        methods: list[str] = src.cls_methods[i]
        pre_n: int = 0
        if i < len(m.layouts):
            pre_n = m.layouts[i].pre_field_n
        dynamic: int = 0
        dict_off: int = 0
        if i < len(m.layouts):
            dynamic = m.layouts[i].dyn_meta
            if m.layouts[i].needs_dict == 1:
                dict_off = 8 * (1 + m.cls_nfields[i])
        m.cls_dict_off.append(dict_off)
        if len(fields) + pre_n != m.cls_nfields[i]:
            fail("class field count mismatch: " + cname)
        vt: list[int] = m.cls_vtables[i]
        meth_of_slot: list[str] = []
        k: int = 0
        while k < len(vt):
            meth_of_slot.append("")
            k += 1
        nfilled: int = 0
        k = 0
        while k < len(vt):
            if vt[k] >= 0:
                if vt[k] >= len(m.funcs):
                    fail("vtable entry out of range: " + cname)
                nfilled += 1
                mn0: str = ir_method_name_opt(m.funcs[vt[k]].irname, cname)
                if mn0 != "":
                    meth_of_slot[k] = mn0
            k += 1
        own_filled: int = 0
        k = 0
        while k < len(vt):
            if meth_of_slot[k] != "":
                own_filled += 1
            k += 1
        # 继承槽：vtable 里指向祖先类实现的槽（named 表只列本类方法）。
        k = 0
        while k < len(vt):
            if vt[k] >= 0 and meth_of_slot[k] == "":
                if not ir_name_owned_by_ancestor(m, m.funcs[vt[k]].irname, i):
                    fail("vtable inherited slot not owned by an ancestor: " + cname)
            k += 1
        if own_filled != len(methods) or nfilled < own_filled:
            fail("class " + cname + " vtable/method count mismatch (继承未建模)")
        # T-COV B05：多继承 MRO（lower 已按布局口径算好；单继承链同旧值）。
        mro: list[int] = [i]
        if i < len(m.layouts) and len(m.layouts[i].mro) > 1:
            kb2: int = 1
            while kb2 < len(m.layouts[i].mro):
                mro.append(m.layouts[i].mro[kb2])
                kb2 += 1
        else:
            kb: int = -1
            if i < len(m.layouts):
                kb = m.layouts[i].base_cid
            while kb >= 0:
                mro.append(kb)
                kb = m.layouts[kb].base_cid
        asm_append_ext_mro(m, mro, i)
        m.cls_mro.append(mro)
        own: list[int] = []
        ns_names: list[str] = []
        ns_slots: list[int] = []
        ns_min: list[int] = []
        ns_max: list[int] = []
        ns_flags: list[int] = []
        mi: int = 0
        while mi < len(methods):
            mn: str = methods[mi]
            slot: int = -1
            k = 0
            while k < len(vt):
                if meth_of_slot[k] == mn:
                    slot = k
                k += 1
            if slot < 0:
                fail("method not in vtable: " + cname + "." + mn)
            f: Func = m.funcs[vt[slot]]
            # @staticmethod 的 ABI 形参表不含隐式 self；method_meta 的
            # 形参总数与 fn.params 相等即可区分（普通/classmethod 含 self/cls）。
            sig_s: list[int] = []
            if i < len(m.layouts) and mi < len(m.layouts[i].method_meta):
                sig_s = m.layouts[i].method_meta[mi]
            is_static_m: int = 0
            if len(sig_s) >= 4 and len(f.params) == sig_s[0] + sig_s[1] + sig_s[2] + sig_s[3]:
                is_static_m = 1
            if len(f.params) < 1 and is_static_m == 0:
                fail("method without self param: " + cname + "." + mn)
            own.append(slot)
            ns_names.append(mn)
            ns_slots.append(slot)
            ns_min.append(len(f.params) - (1 - is_static_m))
            ns_max.append(len(f.params) - (1 - is_static_m))
            # cover2：动态调用元信息（stage0 lower.cpp 的 IRNamedMethod）：
            # bit0 有 float 形参；bit1 float 返回；bit5 形参超过 5 个（不可动态
            # 调用）。float 形参/返回需要 dyn 入口包装器（解盒/装箱）。
            fl: int = 0
            ai: int = 0 if is_static_m == 1 else 1
            while ai < len(f.params):
                if is_fp_ty(f.params[ai].ty) == 1:
                    fl = fl | 1
                ai += 1
            if is_fp_ty(f.ret) == 1:
                fl = fl | 2
            if len(f.params) - (1 - is_static_m) > 5:
                fl = fl | 32
            # 导入类的方法表也记录默认参数、可变参数等反射约束。
            if dynamic == 1 or (m.plan.identity.entry == 0 and i < len(m.layouts)):
                sig: list[int] = dyn_named_method(m, i, mn, f, fl)
                ns_min[mi] = sig[0]
                ns_max[mi] = sig[1]
                fl = sig[2] if dynamic == 1 else sig[2] & 255
            ns_flags.append(fl)
            mi += 1
        # own_slots 的顺序来自 class_lower.cpp 的 std::map<string, SlotPlan>
        # （按方法名字典序），不是声明序；named_slots 才是声明序。
        srt: list[int] = []
        mi = 0
        while mi < len(methods):
            srt.append(mi)
            mi += 1
        a: int = 1
        while a < len(srt):
            b: int = a
            while b > 0 and methods[srt[b]] < methods[srt[b - 1]]:
                t: int = srt[b]
                srt[b] = srt[b - 1]
                srt[b - 1] = t
                b -= 1
            a += 1
        own_sorted: list[int] = []
        mi = 0
        while mi < len(srt):
            own_sorted.append(own[srt[mi]])
            mi += 1
        m.cls_own.append(own_sorted)
        # dunder 槽表：按方法名找 vtable 槽号（stage0 codegen 的 c.*_slot）。
        dun: list[int] = [-1, -1, -1, -1, -1, -1]
        dn_names: list[str] = ["__eq__", "__lt__", "__hash__", "__del__", "__str__", "__repr__"]
        di: int = 0
        while di < 6:
            k = 0
            while k < len(meth_of_slot):
                if meth_of_slot[k] == dn_names[di]:
                    dun[di] = k
                k += 1
            di += 1
        m.cls_dun.append(dun)
        if dun[3] >= 0:
            m.has_del_class = 1
        m.ns_names.append(ns_names)
        m.ns_slots.append(ns_slots)
        m.ns_min.append(ns_min)
        m.ns_max.append(ns_max)
        m.ns_flags.append(ns_flags)
        nf_names: list[str] = []
        nf_offs: list[int] = []
        fi3: int = 0
        while fi3 < len(fields):
            nf_names.append(fields[fi3])
            off: int = 8 * (1 + pre_n + fi3)
            if dynamic == 1:
                off = dyn_field_entry(off, src.cls_field_tys[i][fi3])
            nf_offs.append(off)
            fi3 += 1
        m.nf_names.append(nf_names)
        m.nf_offs.append(nf_offs)
        qual: str = m.plan.identity.runtime_name + "." + cname
        m.cls_quals.append(qual)
        m.cls_ids.append(fnv1a64_str(qual))
        tys: list[str] = src.cls_field_tys[i]
        if len(tys) != len(fields):
            fail("class field annotation count mismatch: " + cname)
        # 反射只登记自有字段；析构与 GC 要遍历完整对象（包括继承前缀）。
        if pre_n > 0:
            tys = m.layouts[i].field_tys
            if len(tys) != m.cls_nfields[i]:
                fail("inherited field count mismatch: " + cname)
        heapv: list[int] = []
        fi4: int = 0
        while fi4 < len(tys):
            heapv.append(field_heap_of(m, tys[fi4]))
            fi4 += 1
        m.cls_field_heap.append(heapv)
        hd: int = 1 if dict_off != 0 else 0
        for item in heapv:
            if item != 0:
                hd = 1
        m.cls_has_dtor.append(hd)
        if len(ns_names) > 0 or len(nf_names) > 0:
            m.cls_named.append(1)
            m.has_named_classes = 1
        else:
            m.cls_named.append(0)
        i += 1
def emit_class_meta(m: Module, st: EmitState) -> None:
    # 同名重定义只导出末项；反射表和虚表的局部标签对入口保持不变。
    last: dict[str, int] = {}
    i: int = 0
    while i < len(m.cls_names):
        last[m.cls_names[i]] = i
        i += 1
    i = 0
    while i < len(m.cls_names):
        emit_class_ext_meta(m, st, i)
        emit(st, "\t.align 8")
        emit(st, ".Lvtmeta" + str(i) + ":")
        emit(st, q(".Lvtmro" + str(i)))
        emit(st, q(str(i)))
        emit(st, q(".Lvt" + str(i)))
        emit(st, q(".Lvtown" + str(i)))
        emit(st, q(".Lcname" + str(i)))
        emit(st, q(str(m.cls_dict_off[i])))
        emit(st, q(".Lvtdun" + str(i)))
        emit(st, q(str(m.cls_ids[i])))
        # 0.694：元数据第 9/10 字是该类的 dtor/gcrel；无堆字段时为 0。
        if m.cls_has_dtor[i] == 1:
            emit(st, q(".Ldtor" + str(i)))
            emit(st, q(".Lgcrel" + str(i)))
        else:
            emit(st, "\t.quad 0")
            emit(st, "\t.quad 0")
        export: bool = m.plan.identity.entry == 0 and last[m.cls_names[i]] == i
        asm_export_class_syms(m, st, i, export)
        emit(st, ".Lvtmro" + str(i) + ":")
        mro: list[int] = m.cls_mro[i]
        emit(st, q(str(len(mro))))
        k: int = 0
        while k < len(mro):
            if mro[k] >= 0:
                emit(st, q(".Lvtmeta" + str(mro[k])))
            else:
                emit(st, q(".Lvtmetaext" + str(i) + "_" + str(-mro[k] - 1)))
            k += 1
        emit(st, ".Lvtown" + str(i) + ":")
        if export:
            emit_export_label(st, m.plan.prefix + "$os$" + m.cls_names[i])
        own: list[int] = m.cls_own[i]
        emit(st, q(str(len(own))))
        k = 0
        while k < len(own):
            emit(st, q(str(own[k])))
            k += 1
        emit(st, ".Lvtdun" + str(i) + ":")
        duns: list[int] = m.cls_dun[i]
        k = 0
        while k < 6:
            emit(st, q(str(duns[k])))
            k += 1
        emit(st, ".Lcname" + str(i) + ":")
        emit(st, "\t.asciz \"" + asm_escape(m.cls_quals[i]) + "\"")
        ns: list[str] = m.ns_names[i]
        if ns:
            k = 0
            while k < len(ns):
                emit(st, "\t.Lvtnm" + str(i) + "_" + str(k) + ": .asciz \"" +
                     asm_escape(ns[k]) + "\"")
                k += 1
            emit(st, "\t.align 8")
            emit(st, ".Lvtnames" + str(i) + ":")
            emit(st, q(str(len(ns))))
            k = 0
            while k < len(ns):
                emit(st, q(".Lvtnm" + str(i) + "_" + str(k)))
                emit(st, q(str(m.ns_slots[i][k])))
                nmf: int = m.ns_flags[i][k]
                emit(st, q(str(nmf)))
                emit(st, q(str(m.ns_min[i][k])))
                emit(st, q(str(m.ns_max[i][k])))
                if (nmf & 3) != 0 and (nmf & 32) == 0:
                    emit(st, q(".Ldynw" + str(i) + "_" + str(k)))
                else:
                    emit(st, "\t.quad 0")
                k += 1
        nf: list[str] = m.nf_names[i]
        if nf:
            k = 0
            while k < len(nf):
                emit(st, "\t.Lvtfnm" + str(i) + "_" + str(k) + ": .asciz \"" +
                     asm_escape(nf[k]) + "\"")
                k += 1
            emit(st, "\t.align 8")
            emit(st, ".Lvtfields" + str(i) + ":")
            emit(st, q(str(len(nf))))
            k = 0
            while k < len(nf):
                emit(st, q(".Lvtfnm" + str(i) + "_" + str(k)))
                emit(st, q(str(m.nf_offs[i][k])))
                k += 1
        i += 1
    if m.has_named_classes == 1:
        emit(st, "\t.align 8")
        emit(st, ".Lvtnamesreg:")
        nn: int = 0
        i = 0
        while i < len(m.cls_named):
            nn += m.cls_named[i]
            i += 1
        emit(st, q(str(nn)))
        i = 0
        while i < len(m.cls_named):
            if m.cls_named[i] == 1:
                emit(st, q(str(m.cls_ids[i])))
                if len(m.ns_names[i]) == 0:
                    emit(st, "\t.quad 0")
                else:
                    emit(st, q(".Lvtnames" + str(i)))
                if len(m.nf_names[i]) == 0:
                    emit(st, "\t.quad 0")
                else:
                    emit(st, q(".Lvtfields" + str(i)))
            i += 1
def emit_class_dynwrappers(m: Module, st: EmitState) -> None:
    # cover2：动态入口包装器（stage0 cpp-final:src/backend/codegen.cpp 0.878/M3）。
    # 真实方法体按静态签名排 ABI（float 走 %xmm）；动态调用点按统一约定传字，
    # 包装器负责解盒（pa_any_to_f64）→ 以真实 ABI 调 vtable 槽 → 装箱返回值。
    i: int = 0
    while i < len(m.cls_names):
        k: int = 0
        while k < len(m.ns_names[i]):
            fl: int = m.ns_flags[i][k]
            if (fl & 3) != 0 and (fl & 32) == 0:
                if st.abi.win64 == 1:
                    abi_emit_dynw_win64(m, st, i, k, fl)
                    k += 1
                    continue
                emit(st, ".Ldynw" + str(i) + "_" + str(k) + ":")
                emit(st, "\t.cfi_startproc")
                emit(st, "\tpushq %rbp")
                emit(st, "\t.cfi_def_cfa_offset 16")
                emit(st, "\t.cfi_offset %rbp, -16")
                emit(st, "\tmovq %rsp, %rbp")
                emit(st, "\t.cfi_def_cfa_register %rbp")
                emit(st, "\tsubq $96, %rsp")
                emit(st, "\tmovq %rdi, -8(%rbp)")
                vt2: list[int] = m.cls_vtables[i]
                slot2: int = m.ns_slots[i][k]
                f2: Func = m.funcs[vt2[slot2]]
                aks: list[int] = []
                ai2: int = 1
                while ai2 < len(f2.params):
                    if is_fp_ty(f2.params[ai2].ty) == 1:
                        aks.append(1)
                    else:
                        aks.append(0)
                    ai2 += 1
                j: int = 0
                while j < len(aks) and j < 5:
                    emit(st, "\tmovq " + ARG_REGS[j + 1] + ", -" +
                         str(16 + 8 * j) + "(%rbp)")
                    j += 1
                fi: int = 0
                j = 0
                while j < len(aks) and j < 5:
                    if aks[j] == 1:
                        emit(st, "\tmovq -" + str(16 + 8 * j) + "(%rbp), %rdi")
                        emit(st, "\tcall pa_any_to_f64")
                        emit(st, "\tmovsd %xmm0, -" + str(56 + 8 * fi) + "(%rbp)")
                        fi += 1
                    j += 1
                ii: int = 1
                j = 0
                while j < len(aks) and j < 5:
                    if aks[j] != 1:
                        emit(st, "\tmovq -" + str(16 + 8 * j) + "(%rbp), " +
                             ARG_REGS[ii])
                        ii += 1
                    j += 1
                emit(st, "\tmovq -8(%rbp), %rdi")
                fi = 0
                j = 0
                while j < len(aks) and j < 5:
                    if aks[j] == 1:
                        emit(st, "\tmovsd -" + str(56 + 8 * fi) + "(%rbp), %xmm" +
                             str(fi))
                        fi += 1
                    j += 1
                emit(st, "\tmovq (%rdi), %rax")
                emit(st, "\tcall *" + str(8 * m.ns_slots[i][k]) + "(%rax)")
                if (fl & 2) != 0:
                    emit(st, "\tcall pa_any_from_f64")
                emit(st, "\tleave")
                emit(st, "\t.cfi_def_cfa %rsp, 8")
                emit(st, "\tret")
                emit(st, "\t.cfi_endproc")
            k += 1
        i += 1

def emit_class_dtors(m: Module, st: EmitState) -> None:
    # 每个有堆字段的类生成析构器/GC 释放函数（cpp-final:src/backend/codegen.cpp 同文本）。
    a0: str = st.abi.arg_int[0]
    sh: int = st.abi.shadow_space
    i: int = 0
    while i < len(m.cls_names):
        if m.cls_has_dtor[i] == 0:
            i += 1
            continue
        fh: list[int] = m.cls_field_heap[i]
        emit(st, "")
        emit(st, "# ---- dtor class " + m.cls_names[i] + " ----")
        emit(st, "\t.align 8")
        emit(st, ".Ldtor" + str(i) + ":")
        abi_cfi(st, "\t.cfi_startproc")
        emit(st, "\tpushq %rbx")
        abi_cfi(st, "\t.cfi_def_cfa_offset 16")
        abi_cfi(st, "\t.cfi_offset %rbx, -16")
        emit(st, "\tmovq " + a0 + ", %rbx")
        if sh > 0:
            emit(st, "\tsubq $" + str(sh) + ", %rsp")
        f: int = 0
        while f < len(fh):
            if fh[f] != 0:
                emit(st, "\tmovq " + str(8 * (f + 1)) + "(%rbx), " + a0)
                if fh[f] == 2:
                    emit(st, "\tcall pa_rc_dec_unknown")
                else:
                    emit(st, "\tcall pa_rc_dec")
            f += 1
        emit_dict_release(m, st, i, "pa_rc_dec")
        if sh > 0:
            emit(st, "\taddq $" + str(sh) + ", %rsp")
        emit(st, "\tpopq %rbx")
        abi_cfi(st, "\t.cfi_def_cfa_offset 8")
        abi_cfi(st, "\t.cfi_restore %rbx")
        emit(st, "\tret")
        abi_cfi(st, "\t.cfi_endproc")
        emit(st, "")
        emit(st, "# ---- gc release class " + m.cls_names[i] + " ----")
        emit(st, "\t.align 8")
        emit(st, ".Lgcrel" + str(i) + ":")
        abi_cfi(st, "\t.cfi_startproc")
        emit(st, "\tpushq %rbx")
        abi_cfi(st, "\t.cfi_def_cfa_offset 16")
        abi_cfi(st, "\t.cfi_offset %rbx, -16")
        emit(st, "\tmovq " + a0 + ", %rbx")
        if sh > 0:
            emit(st, "\tsubq $" + str(sh) + ", %rsp")
        f = 0
        while f < len(fh):
            if fh[f] != 0:
                emit(st, "\tmovq " + str(8 * (f + 1)) + "(%rbx), " + a0)
                if fh[f] == 2:
                    emit(st, "\tcall pa_rc_dec_unknown")
                else:
                    emit(st, "\tcall pa_gc_unref_child")
            f += 1
        emit_dict_release(m, st, i, "pa_gc_unref_child")
        if sh > 0:
            emit(st, "\taddq $" + str(sh) + ", %rsp")
        emit(st, "\tpopq %rbx")
        abi_cfi(st, "\t.cfi_def_cfa_offset 8")
        abi_cfi(st, "\t.cfi_restore %rbx")
        emit(st, "\tret")
        abi_cfi(st, "\t.cfi_endproc")
        i += 1


def shim_any_fp(f: Func) -> bool:
    # cpp-final:src/backend/block_shim.cpp emit_closure_shim 的 any_fp：返回或任一形参是 float。
    if is_fp_ty(f.ret) == 1:
        return True
    i: int = 0
    while i < len(f.params):
        if is_fp_ty(f.params[i].ty) == 1:
            return True
        i += 1
    return False


def emit_closure_shim(st: EmitState, f: Func, fi: int) -> None:
    # cpp-final:src/backend/block_shim.cpp emit_closure_shim：签名无浮点时尾跳快路径；
    # 含浮点（形参或返回）走慢路径，按真实 ABI 重排实参/返回值。
    a0: str = st.abi.arg_int[0]
    sh: int = st.abi.shadow_space
    t_retf64: str = abi_tls(st, "pa_dyn_ret_f64")
    t_argbox: str = abi_tls(st, "pa_dyn_argbox")
    t_boxret: str = abi_tls(st, "pa_dyn_boxret")
    emit(st, "\t.Lshim" + str(fi) + ":")
    abi_func_start(st, ".Lshim" + str(fi))
    if not shim_any_fp(f):
        abi_seh_endprolog(st)
        if st.abi.win64 == 1:
            abi_tls_win_base(st, "%r11", "%rax")
            t_retf64 = "pa_dyn_ret_f64@secrel32(%r11)"
        emit(st, "\tmovq " + t_retf64 + ", %rax")
        emit(st, "\tmovq $0, " + t_retf64)
        emit(st, "\ttestq %rax, %rax")
        emit(st, "\tjne .Lshimfastf64" + str(fi))
        emit(st, "\tjmp " + entry_ref(f.plan, fi))
        if st.abi.win64 == 1:
            emit(st, "\t.seh_endproc")
        emit(st, "\t.Lshimfastf64" + str(fi) + ":")
        if st.abi.win64 == 1:
            emit(st, "\t.seh_proc .Lshimfastf64" + str(fi))
        fast_pad: int = 8 + sh
        emit(st, "\tsubq $" + str(fast_pad) + ", %rsp")
        abi_func_alloc(st, fast_pad, 8 + fast_pad)
        abi_seh_endprolog(st)
        emit(st, "\tcall " + entry_ref(f.plan, fi))
        emit(st, "\tmovq %rax, " + a0)
        emit(st, "\tcall pa_any_to_f64")
        emit(st, "\tmovq %xmm0, %rax")
        emit(st, "\taddq $" + str(fast_pad) + ", %rsp")
        abi_cfi(st, "\t.cfi_def_cfa_offset 8")
        emit(st, "\tret")
        abi_func_end(st)
        return
    n: int = len(f.params)
    ptypes: list[str] = []
    ip: int = 0
    while ip < n:
        ptypes.append(f.params[ip].ty)
        ip += 1
    locs: list[list[int]] = classify_args_abi(st.abi, ptypes)
    nstack: int = 0
    i1: int = 0
    while i1 < n:
        if locs[i1][2] >= 0:
            nstack += 1
        i1 += 1
    spill: int = 8 * n
    stack_bytes: int = sh + 8 * nstack
    tmp: int = ((spill + stack_bytes + 15) // 16) * 16
    while ((8 - tmp + spill) % 16) != 0:
        tmp += 8
    tmp += 32
    fpad: int = (16 - ((8 - tmp) % 16)) % 16
    spad: int = sh + fpad
    emit(st, "\tsubq $" + str(tmp) + ", %rsp")
    abi_func_alloc(st, tmp, 8 + tmp)
    abi_seh_endprolog(st)
    emit2(st, "movq", "%r10", str(tmp - 24) + "(%rsp)")
    if st.abi.win64 == 1:
        abi_tls_win_base(st, "%r11", "%rax")
        t_argbox = "pa_dyn_argbox@secrel32(%r11)"
        t_boxret = "pa_dyn_boxret@secrel32(%r11)"
        t_retf64 = "pa_dyn_ret_f64@secrel32(%r11)"
    emit2(st, "movq", t_argbox, "%rax")
    emit2(st, "movq", "%rax", str(tmp - 16) + "(%rsp)")
    emit(st, "\tmovq $0, " + t_argbox)
    emit2(st, "movq", t_boxret, "%rax")
    emit2(st, "movq", "%rax", str(tmp - 8) + "(%rsp)")
    emit(st, "\tmovq $0, " + t_boxret)
    emit2(st, "movq", t_retf64, "%rax")
    emit2(st, "movq", "%rax", str(tmp - 32) + "(%rsp)")
    emit(st, "\tmovq $0, " + t_retf64)
    i2: int = 0
    while i2 < n:
        if i2 < st.abi.n_arg_int:
            emit2(st, "movq", st.abi.arg_int[i2], str(8 * i2) + "(%rsp)")
        else:
            emit2(st, "movq", str(tmp + 8 + sh + 8 * (i2 - st.abi.n_arg_int)) + "(%rsp)", "%rax")
            emit2(st, "movq", "%rax", str(8 * i2) + "(%rsp)")
        i2 += 1
    any_fp_arg: bool = False
    i3: int = 0
    while i3 < n:
        if locs[i3][0] == 1:
            any_fp_arg = True
        i3 += 1
    if any_fp_arg:
        emit(st, "\tmovq " + str(tmp - 16) + "(%rsp), %rax")
        emit(st, "\ttestq %rax, %rax")
        emit(st, "\tje .Lshimskip" + str(fi))
        if spad > 0:
            emit(st, "\tsubq $" + str(spad) + ", %rsp")
        i4: int = 0
        while i4 < n:
            if locs[i4][0] == 1:
                emit(st, "\tmovq " + str(spad + 8 * i4) + "(%rsp), " + a0)
                emit(st, "\tcall pa_dyn_unbox_f64")
                emit(st, "\tmovsd %xmm0, " + str(spad + 8 * i4) + "(%rsp)")
            i4 += 1
        if spad > 0:
            emit(st, "\taddq $" + str(spad) + ", %rsp")
        emit(st, "\t.Lshimskip" + str(fi) + ":")
    emit(st, "\tmovq " + str(tmp - 24) + "(%rsp), %r10")
    i5: int = 0
    while i5 < n:
        fp: int = locs[i5][0]
        reg: int = locs[i5][1]
        off: int = locs[i5][2]
        if off >= 0:
            emit(st, "\tmovq " + str(8 * i5) + "(%rsp), %rax")
            emit(st, "\tmovq %rax, " + str(spill + off) + "(%rsp)")
        elif fp == 1:
            emit(st, "\tmovsd " + str(8 * i5) + "(%rsp), %xmm" + str(reg))
        else:
            emit(st, "\tmovq " + str(8 * i5) + "(%rsp), " + st.abi.arg_int[reg])
        i5 += 1
    if spill > 0:
        emit(st, "\taddq $" + str(spill) + ", %rsp")
        abi_cfi(st, "\t.cfi_def_cfa_offset " + str(8 + tmp - spill))
    emit(st, "\tcall " + entry_ref(f.plan, fi))
    if spill > 0:
        emit(st, "\tsubq $" + str(spill) + ", %rsp")
        abi_cfi(st, "\t.cfi_def_cfa_offset " + str(8 + tmp))
    if is_fp_ty(f.ret) == 1:
        emit(st, "\tmovq " + str(tmp - 8) + "(%rsp), %r10")
        emit(st, "\ttestq %r10, %r10")
        emit(st, "\tje .Lshimraw" + str(fi))
        if spad > 0:
            emit(st, "\tsubq $" + str(spad) + ", %rsp")
        emit(st, "\tcall pa_any_from_f64")
        if spad > 0:
            emit(st, "\taddq $" + str(spad) + ", %rsp")
        emit(st, "\tjmp .Lshimdone" + str(fi))
        emit(st, "\t.Lshimraw" + str(fi) + ":")
        emit(st, "\tmovq %xmm0, %rax")
        emit(st, "\t.Lshimdone" + str(fi) + ":")
    else:
        emit(st, "\tmovq " + str(tmp - 32) + "(%rsp), %r10")
        emit(st, "\ttestq %r10, %r10")
        emit(st, "\tje .Lshimrawret" + str(fi))
        emit(st, "\tmovq %rax, " + a0)
        if spad > 0:
            emit(st, "\tsubq $" + str(spad) + ", %rsp")
        emit(st, "\tcall pa_any_to_f64")
        if spad > 0:
            emit(st, "\taddq $" + str(spad) + ", %rsp")
        emit(st, "\tmovq %xmm0, %rax")
        emit(st, "\t.Lshimrawret" + str(fi) + ":")
    emit(st, "\taddq $" + str(tmp) + ", %rsp")
    abi_cfi(st, "\t.cfi_def_cfa_offset 8")
    emit(st, "\tret")
    abi_func_end(st)


def eh_scan_plan(st: EmitState, f: Func) -> int:
    # stage0 codegen_eh.cpp prepare_eh_plan：预扫本函数的 EH 标记、按块/指令
    # 发射顺序分配标签；eh_marks 记物理顺序，交给 eh_plan_split 切成不相交
    # 半开区间（每段只归属最内层区域）。无 EH 标记返回 -1。
    st.ehb = []
    st.ehe = []
    st.ehlp = []
    eh_marks: list[str] = []
    st.ehb_seq[0] = 0
    st.ehe_seq[0] = 0
    st.ehlp_seq[0] = 0
    for b in f.blocks:
        for ins in b.insts:
            if ins.op == "eh.begin":
                st.ehb.append(fresh_label(st, "ehB"))
                eh_marks.append("0" + st.ehb[len(st.ehb) - 1])
            elif ins.op == "eh.end":
                st.ehe.append(fresh_label(st, "ehE"))
                eh_marks.append("1" + st.ehe[len(st.ehe) - 1])
            elif ins.op == "eh.landing.pad":
                st.ehlp.append(fresh_label(st, "ehLP"))
                eh_marks.append("2" + st.ehlp[len(st.ehlp) - 1])
    if len(st.ehb) == 0:
        return -1
    if len(st.ehe) != len(st.ehb) or len(st.ehlp) != len(st.ehb):
        fail("zero-cost EH: begin/end/landing-pad marker count mismatch")
    eh_idx: int = len(st.eh_plan_func)
    st.eh_plan_func.append(f_sym(f))
    eh_plan_split(st, eh_marks)
    return eh_idx


def eh_plan_split(st: EmitState, marks: list[str]) -> None:
    # stage0 codegen_eh.cpp prepare_eh_plan：marks 按物理顺序记 EH 标记，栈配
    # begin/end、LP 按 end 顺序归属，再切成每段只含最内层区域的不相交半开区间。
    reg_lp: list[str] = []
    open: list[int] = []
    ended: list[int] = []
    ended_head: int = 0
    i: int = 0
    while i < len(marks):
        tok: str = marks[i]
        lb: str = tok[1:]
        if tok[0:1] == "0":
            reg_lp.append("")
            open.append(len(reg_lp) - 1)
        elif tok[0:1] == "1":
            if len(open) == 0:
                fail("zero-cost EH: eh.end without eh.begin")
            ended.append(open[len(open) - 1])
            open.pop()
        else:
            if ended_head >= len(ended):
                fail("zero-cost EH: landing pad before eh.end")
            reg_lp[ended[ended_head]] = lb
            ended_head += 1
        i += 1
    if len(open) != 0:
        fail("zero-cost EH: eh.begin without eh.end")
    if ended_head != len(ended):
        fail("zero-cost EH: eh.end without landing pad")
    # 第二遍：按位置切段（第一遍已验证配对平衡）。
    out_b: list[str] = []
    out_e: list[str] = []
    out_l: list[str] = []
    open = []
    seg: str = ""
    nreg: int = 0
    i = 0
    while i < len(marks):
        tok = marks[i]
        lb = tok[1:]
        if tok[0:1] == "0":
            if len(open) > 0:
                out_b.append(seg)
                out_e.append(lb)
                out_l.append(reg_lp[open[len(open) - 1]])
            open.append(nreg)
            nreg += 1
            seg = lb
        elif tok[0:1] == "1":
            out_b.append(seg)
            out_e.append(lb)
            out_l.append(reg_lp[open[len(open) - 1]])
            open.pop()
            seg = lb
        i += 1
    st.eh_plan_beg.append(out_b)
    st.eh_plan_end.append(out_e)
    st.eh_plan_lp.append(out_l)


def emit_eh_rows(st: EmitState) -> None:
    # stage0 cpp-final:src/backend/eh_emit.cpp emit_eh_lsda / emit_eh_dwref：所有函数的
    # .gcc_except_table + 每个 TU 一份 DW.ref 间接指针槽（text 发完之后）。
    # 本子集只走「catch-all 形态」：ttype=0x9b + TType null 项 + filter=1。
    n: int = 0
    while n < len(st.eh_plan_func):
        fsym: str = st.eh_plan_func[n]
        nstr: str = asm_number(st, n, 2)
        emit(st, "")
        emit(st, "# ---- LSDA " + nstr + "：catch-all 形态（ttype=0x9b + TType null 项 + filter=1） ----")
        emit(st, "\t.section .gcc_except_table,\"a\",@progbits")
        emit(st, "\t.align 4")
        emit(st, ".LLSDA" + nstr + ":")
        emit(st, "\t.byte 0xff")
        emit(st, "\t.byte 0x9b")
        emit(st, "\t.uleb128 .LLSDATT" + nstr + "-.LLSDATTD" + nstr)
        emit(st, ".LLSDATTD" + nstr + ":")
        emit(st, "\t.byte 0x1")
        emit(st, "\t.uleb128 .LLSDACSE" + nstr + "-.LLSDACSB" + nstr)
        emit(st, ".LLSDACSB" + nstr + ":")
        k: int = 0
        beg: list[str] = st.eh_plan_beg[n]
        end: list[str] = st.eh_plan_end[n]
        lp: list[str] = st.eh_plan_lp[n]
        while k < len(beg):
            emit(st, "\t.uleb128 " + beg[k] + "-" + fsym)
            emit(st, "\t.uleb128 " + end[k] + "-" + beg[k])
            emit(st, "\t.uleb128 " + lp[k] + "-" + fsym)
            # ABI：action 字段是 action 表内 1 起的字节偏移，不是记录序号；
            # 每条记录 (filter=1,next=0) 固定 2 字节 ⇒ 第 k 条偏移 = 2k+1。
            emit(st, "\t.uleb128 " + str(2 * k + 1))
            k += 1
        emit(st, ".LLSDACSE" + nstr + ":")
        k = 0
        while k < len(beg):
            emit(st, "\t.byte 0x01")
            emit(st, "\t.byte 0x00")
            k += 1
        emit(st, "\t.align 4")
        emit(st, "\t.long 0")
        emit(st, ".LLSDATT" + nstr + ":")
        n += 1

def emit_eh_tables(st: EmitState) -> None:
    if st.abi.gnu_cfi == 0:
        return
    emit_eh_rows(st)
    for rows in st.parallel_eh:
        emit(st, rows)
    if len(st.eh_plan_func) > 0 or len(st.parallel_eh) > 0:
        emit(st, "")
        emit(st, "# ---- personality 间接指针槽（0x9b 要求；每个 TU 只发一次）----")
        emit(st, "\t.section .data.rel.local,\"aw\",@progbits")
        emit(st, "\t.align 8")
        emit(st, "DW.ref.pa_personality:")
        emit(st, "\t.quad pa_personality")

def big_limbs(dec: str) -> list[int]:
    # cpp-final:src/backend/big.cpp big_literal_limbs：十进制串（可带负号）→ 基 2^32 小端
    # limb。返回 [nd, limb0, limb1, ...]：nd 为带符号 limb 数（与 rt_big.c
    # 的 PyAdamasBig.nd 同口径），limbs 是 uint32 值。pa int 是 i64：
    # limb*10+carry < 2^36，安全。
    t: str = dec
    neg: bool = False
    if len(t) > 0 and t[0] == "-":
        neg = True
        t = t[1:]
    elif len(t) > 0 and t[0] == "+":
        t = t[1:]
    limbs: list[int] = []
    i: int = 0
    while i < len(t):
        c: str = t[i]
        if c == "_":
            i += 1
            continue
        digit: int = ord(c) - 48
        if digit < 0 or digit > 9:
            fail("bad big literal decimal: " + dec)
        carry: int = digit
        k: int = 0
        while k < len(limbs):
            cur: int = limbs[k] * 10 + carry
            limbs[k] = cur & 0xFFFFFFFF
            carry = cur >> 32
            k += 1
        while carry > 0:
            limbs.append(carry & 0xFFFFFFFF)
            carry = carry >> 32
        i += 1
    while len(limbs) > 0 and limbs[len(limbs) - 1] == 0:
        limbs.pop()
    out: list[int] = []
    if neg:
        out.append(0 - len(limbs))
    else:
        out.append(len(limbs))
    k = 0
    while k < len(limbs):
        out.append(limbs[k])
        k += 1
    return out
