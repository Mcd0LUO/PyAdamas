# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_sort.py —— selfhost/asm_analysis.py 第 1/2 段（原行 1-233，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：asm_sort.py → asm_analysis.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


def srt_unguarded_insertion_sort(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> None:
    i: int = first
    while i != last:
        srt_unguarded_linear_insert(idx, s, e, i)
        i += 1


def srt_final_insertion_sort(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> None:
    if last - first > SORT_THRESHOLD:
        srt_insertion_sort(idx, s, e, first, first + SORT_THRESHOLD)
        srt_unguarded_insertion_sort(idx, s, e, first + SORT_THRESHOLD, last)
    else:
        srt_insertion_sort(idx, s, e, first, last)


def srt_move_median_to_first(idx: list[int], s: list[int], e: list[int], result: int, a: int, b: int, c: int) -> None:
    if srt_cmp(s, e, idx[a], idx[b]):
        if srt_cmp(s, e, idx[b], idx[c]):
            srt_swap(idx, result, b)
        elif srt_cmp(s, e, idx[a], idx[c]):
            srt_swap(idx, result, c)
        else:
            srt_swap(idx, result, a)
    elif srt_cmp(s, e, idx[a], idx[c]):
        srt_swap(idx, result, a)
    elif srt_cmp(s, e, idx[b], idx[c]):
        srt_swap(idx, result, c)
    else:
        srt_swap(idx, result, b)


def srt_unguarded_partition(idx: list[int], s: list[int], e: list[int], first: int, last: int, pivot: int) -> int:
    while 1 == 1:
        while srt_cmp(s, e, idx[first], idx[pivot]):
            first += 1
        last -= 1
        while srt_cmp(s, e, idx[pivot], idx[last]):
            last -= 1
        if not (first < last):
            return first
        srt_swap(idx, first, last)
        first += 1
    return first


def srt_unguarded_partition_pivot(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> int:
    mid: int = first + (last - first) // 2
    srt_move_median_to_first(idx, s, e, first, first + 1, mid, last - 1)
    return srt_unguarded_partition(idx, s, e, first + 1, last, first)


# libstdc++ __introsort_loop 的深度预算耗尽时不是报错，而是回落
# __partial_sort（= __make_heap + __sort_heap）。L0 lexer 的 vreg 活区间
# （实测 n=349；大量 (0,total+1) 与近有序 start 混排）就会触发该回落，
# 所以必须逐条复刻 heap 序列，否则无法复现 stage0 的槽位号（逐字节契约）。
def srt_push_heap(idx: list[int], s: list[int], e: list[int], first: int, hole: int,
                  top: int, value: int) -> None:
    parent: int = (hole - 1) // 2
    while hole > top and srt_cmp(s, e, idx[first + parent], value):
        idx[first + hole] = idx[first + parent]
        hole = parent
        parent = (hole - 1) // 2
    idx[first + hole] = value


def srt_adjust_heap(idx: list[int], s: list[int], e: list[int], first: int, hole: int,
                    ln: int, value: int) -> None:
    top: int = hole
    second: int = hole
    while second < (ln - 1) // 2:
        second = 2 * (second + 1)
        if srt_cmp(s, e, idx[first + second], idx[first + second - 1]):
            second -= 1
        idx[first + hole] = idx[first + second]
        hole = second
    if ln % 2 == 0 and second == (ln - 2) // 2:
        second = 2 * (second + 1)
        idx[first + hole] = idx[first + second - 1]
        hole = second - 1
    srt_push_heap(idx, s, e, first, hole, top, value)


def srt_make_heap(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> None:
    ln: int = last - first
    if ln < 2:
        return
    parent: int = (ln - 2) // 2
    while 1 == 1:
        value: int = idx[first + parent]
        srt_adjust_heap(idx, s, e, first, parent, ln, value)
        if parent == 0:
            return
        parent -= 1


def srt_pop_heap(idx: list[int], s: list[int], e: list[int], first: int, last: int,
                 result: int) -> None:
    value: int = idx[result]
    idx[result] = idx[first]
    srt_adjust_heap(idx, s, e, first, 0, last - first, value)


def srt_sort_heap(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> None:
    while last - first > 1:
        last -= 1
        srt_pop_heap(idx, s, e, first, last, last)


def srt_partial_sort(idx: list[int], s: list[int], e: list[int], first: int, middle: int,
                     last: int) -> None:
    srt_make_heap(idx, s, e, first, middle)
    i: int = middle
    while i < last:
        if srt_cmp(s, e, idx[i], idx[first]):
            srt_pop_heap(idx, s, e, first, middle, i)
        i += 1
    srt_sort_heap(idx, s, e, first, middle)


def srt_introsort_loop(idx: list[int], s: list[int], e: list[int], first: int, last: int, depth: int) -> None:
    while last - first > SORT_THRESHOLD:
        if depth == 0:
            srt_partial_sort(idx, s, e, first, last, last)
            return
        depth -= 1
        cut: int = srt_unguarded_partition_pivot(idx, s, e, first, last)
        srt_introsort_loop(idx, s, e, cut, last, depth)
        last = cut


def std_sort_ranges(idx: list[int], s: list[int], e: list[int]) -> None:
    n: int = len(idx)
    if n < 2:
        return
    lg: int = 0
    x: int = n
    while x > 1:
        lg += 1
        x = x >> 1
    srt_introsort_loop(idx, s, e, 0, n, 2 * lg)
    srt_final_insertion_sort(idx, s, e, 0, n)
def zero_list(n: int) -> list[int]:
    return [0] * n


def neg_list(n: int) -> list[int]:
    return [-1] * n


def big_list(n: int) -> list[int]:
    return [BIG] * n


def fresh_label(st: EmitState, tag: str) -> str:
    n: int = st.lc[0]
    st.lc[0] += 1
    return ".L" + tag + "_" + asm_number(st, n, 0)


def inst_uses(ins: Inst) -> list[int]:
    return ins.uses



# ── P3 shadow tag（cpp-final:src/backend/tag.cpp / impl.cpp / block.cpp）───────────
#
# unknown 值仍是 8B i64，tag 是平行字：unknown vreg/命名槽各一个专属 tag 字
# （帧内 tag 区），unknown 全局一个平行 $t 全局。tag 只做 RC/分派快路径的
# 判据，UNK(0) 一律回退探针 —— 正确性不依赖传播完备，但产物逐字节要求
# 把 stage0 的 tag 搬运/清零/_t 变体逐条复刻。
#
# 门控 = 模块含 AnyArith/AnyCmp/AnyNeg（+ gnu_cfi 的 AnyBigBinary/AnyInvert）：
# stage0 cpp-final:src/backend/codegen.cpp gen() 扫全部函数指令后置 tag_.tags_enabled。
def tags_on(m: Module) -> int:
    # m4-parity：type_tags 构建恒开（stage0 codegen.cpp：门控并上
    # tag_.type_tags；tag 通道必须跨调用边界全局生效）。
    if m.types.tagged == 1:
        m.tags_on = 1
        return 1
    if m.tags_on < 0:
        on: int = 0
        for f2 in m.funcs:
            for bb2 in f2.blocks:
                for ins2 in bb2.insts:
                    if ins2.op != "call.rt":
                        continue
                    nm2: str = ins2.rt
                    if (nm2 == "pa_any_arith" or nm2 == "pa_any_cmp" or
                            nm2 == "pa_any_neg" or nm2 == "pa_any_big_binary" or
                            nm2 == "pa_any_invert"):
                        on = 1
        m.tags_on = on
    return m.tags_on


def ty_is_unknown(t: str) -> bool:
    # stage0 is_unk_ty：null TypePtr 或 TyKind::Unknown（自举 IR 文本里未知
    # 类型写 "unknown"；空串是 vreg 空洞 —— stage0 的空洞 vreg_ty 是分配时
    # 的类型，不会是 null，所以这里只认 "unknown"）。
    return t == "unknown"


def tag_off_str(f: Func, w: int) -> str:
    # cpp-final:src/backend/impl.cpp tag_off：tag 区在 vreg 栈槽区之上（rec 记录之下）。
    return str(f.out_bytes + 8 * (f.n_named + f.n_vreg_slots + w)) + "(%rsp)"


def vreg_tagged(f: Func, v: int) -> int:
    if v < 0 or v >= len(f.vreg_tag):
        return 0
    if f.vreg_tag[v] >= 0:
        return 1
    return 0


def slot_tagged(f: Func, s: int) -> bool:
    if s < 0 or s >= len(f.slot_tag):
        return False
    return f.slot_tag[s] >= 0


def tag_mem(f: Func, v: int) -> str:
    return tag_off_str(f, f.vreg_tag[v])


def slot_tag_mem(f: Func, s: int) -> str:
    return tag_off_str(f, f.slot_tag[s])


# The extended ABI adds literal and container tags. Generic tag inference
# (m.tags_on) is a separate per-module decision, not an ABI selector.
def static_tag_of_ty(types: TargetTypes, t: str) -> int:
    if t == "None":
        return 6 if types.tagged == 1 else 1
    if t == "bool":
        return 7 if types.tagged == 1 else 1
    if t == "int":
        return 1
    if t == "float":
        return 2
    if t == "str":
        return 4
    if is_fixed_ty_a(t) == 1 or (len(t) > 7 and t.startswith("method ")):
        return 0
    if ty_strip_optional(t) != t:
        return 0
    if types.tagged == 1:
        if t == "bytes":
            return 10
        if t == "big":
            return 12
        if tuple_shape(t) == 1:
            return 8
        if t == "set" or t.startswith("set["):
            return 9
        if t == "type" or t.startswith("type["):
            return 11
    if ty_is_heap(types, t):
        return 5
    return 0


def ptag_param(f: Func, p: Param) -> bool:
    # stage0 tag.cpp ptag_param（非 type_tags 分支）：按**槽类型**算（0.328
    # 口径）—— 形参槽是 unknown 才在 tag 数组里占一个字。
    s: int = p.slot
    if s < 0 or s >= len(f.slot_ty):
        return False
    return f.slot_ty[s] == "unknown"


def fn_ptag_words(m: Module, f: Func) -> int:
    # stage0 tag.cpp func_ptag_words：门控关/生成器恒 0。type_tags 口径：任一
    # 形参槽带 tag 字 → 数组长度 = 形参个数（序言整组读，槽升级的形参丢弃）；
    # 非 type_tags 口径：unknown 槽形参个数（0.328 %r11/$pt 双入口 ABI）。
    if f.is_gen == 1 or tags_on(m) == 0:
        return 0
    i: int = 0
    if m.types.tagged == 1:
        while i < len(f.params):
            s: int = f.params[i].slot
            if s >= 0 and s < len(f.slot_ty) and f.slot_ty[s] == "unknown":
                return len(f.params)
            i += 1
        return 0
    n: int = 0
    while i < len(f.params):
        if ptag_param(f, f.params[i]):
            n += 1
        i += 1
    return n


def func_ret_tag(m: Module, f: Func) -> bool:
    # stage0 tag.cpp func_ret_tag：unknown 返回经 %rdx 带 tag（门控关/生成器不进）。
    if f.is_gen == 1 or tags_on(m) == 0:
        return False
    if ty_is_unknown(f.ret):
        return True
    return False


def call_ptag_words_direct(m: Module, ins: Inst) -> int:
    # stage0 tag.cpp call_ptag_words（CallDirect）：门控关 / 生成器 / 实参与
    # 形参个数不一致 → 0。type_tags：每形参一字；非 type_tags：callee 的
    # unknown 槽形参个数（0.328 %r11 tag 数组长度）。
    if tags_on(m) == 0:
        return 0
    if ins.func < 0 or ins.func >= len(m.funcs):
        return 0
    c: Func = m.funcs[ins.func]
    if c.is_gen == 1:
        return 0
    if len(ins.uses) != len(c.params):
        return 0
    if m.types.tagged == 1:
        return len(c.params)
    n: int = 0
    i: int = 0
    while i < len(c.params):
        if ptag_param(c, c.params[i]):
            n += 1
        i += 1
    return n


def emit_ptag_entry(st: EmitState, f: Func) -> None:
    # stage0 tag.cpp emit_ptag_entry：旧入口清 %r11 跳函数体，$pt 入口直通。
    # 逐字节口径：xorl/call 带 tab，jmp 目标含 '$' 走 Raw 列 0（stage0 的
    # emit_jmp 文本 fallback），三个标签单独成行列 0。
    emit1(st, "xorl", "%r11d, %r11d")
    emit(st, "jmp .Lf" + str(f.idx) + "$pb")
    emit(st, ".Lf" + str(f.idx) + "$pt:")
    emit(st, ".Lf" + str(f.idx) + "$pb:")


def emit_ptag_param_load(st: EmitState, f: Func) -> None:
    # stage0 tag.cpp emit_ptag_param_load：%r11==0（旧入口）保持 UNK 回退；
    # type_tags 口径从 pa_ptag_in 侧信道读整组（长度 ≠ 形参个数整体忽略），
    # 非 type_tags 口径直接从 %r11 数组按 unknown 形参序装载。
    skip: str = fresh_label(st, "ptp_skip")
    if f.types.tagged == 1:
        abi_ptag_load_entry(st)
        emit1(st, "cmpq", "$" + str(len(f.params)) + ", %rax")
        emit1(st, "jne", skip)
    emit1(st, "testq", "%r11, %r11")
    emit1(st, "je", skip)
    k: int = 0
    i: int = 0
    while i < len(f.params):
        p: Param = f.params[i]
        if f.types.tagged == 1:
            if slot_tagged(f, p.slot):
                emit2(st, "movq", str(8 * k) + "(%r11)", "%rax")
                emit2(st, "movq", "%rax", slot_tag_mem(f, p.slot))
            k += 1
        else:
            if ptag_param(f, p):
                emit2(st, "movq", str(8 * k) + "(%r11)", "%rax")
                emit2(st, "movq", "%rax", slot_tag_mem(f, p.slot))
                k += 1
        i += 1
    emit(st, skip + ":")


def emit_ptag_array(st: EmitState, m: Module, f: Func, ins: Inst,
                    locs: list[list[int]]) -> int:
    # stage0 tag.cpp emit_ptag_array：tag 数组紧跟本调用点的栈实参之后
    # （out_base = shadow_space = 0；base = 8*栈实参个数）。type_tags：每形参
    # 一字（占位对齐）；非 type_tags：仅 unknown 槽形参各一字（%r11 ABI）。
    nstack: int = 0
    i: int = 0
    while i < len(locs):
        if locs[i][2] >= 0:
            nstack += 1
        i += 1
    base: int = st.abi.shadow_space + 8 * nstack
    c: Func = m.funcs[ins.func]
    k: int = 0
    i = 0
    while i < len(c.params):
        write: bool = False
        if m.types.tagged == 1:
            write = True
        elif ptag_param(c, c.params[i]):
            write = True
        if write:
            ts: str = tag_src(f, ins.uses[i])
            mo: str = str(base + 8 * k) + "(%rsp)"
            if ts.startswith("$"):
                emit2(st, "movq", ts, mo)
            else:
                emit2(st, "movq", ts, "%rax")
                emit2(st, "movq", "%rax", mo)
            k += 1
        i += 1
    return base


def emit_ptag_call_pre(st: EmitState, ptw: int, base: int) -> None:
    # 仅 type_tags：tag 数组走 pa_ptag_in 侧信道（stage0 call.cpp：数组指针
    # 放 %r10、长度放 pa_ptag_len；无 tag 时清一对）。
    abi_ptag_set_pre(st, ptw, base)


def emit_ptag_call_post(st: EmitState) -> None:
    # 调用返回后清侧信道（stage0 call.cpp：call 之后无条件清一对）。
    abi_ptag_clear_post(st)


def emit_ret_tag(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # stage0 tag.cpp emit_ret_tag：unknown 返回的 tag 经 %rdx 带出（调用方
    # 直调点读走；旧调用方忽略）。无值/浮点返回保守全 0（UNK）。
    if not func_ret_tag(m, f):
        return
    if len(ins.uses) == 0 or ins.uses[0] < 0:
        emit1(st, "xorl", "%edx, %edx")
        return
    v: int = ins.uses[0]
    if v < len(f.vtypes) and is_fp_ty(f.vtypes[v]) == 1:
        emit1(st, "xorl", "%edx, %edx")
        return
    emit2(st, "movq", tag_src(f, v), "%rdx")


def tag_src(f: Func, v: int) -> str:
    # cpp-final:src/backend/impl.cpp tag_src：有 tag 字读字；否则按静态类型导常量。
    if vreg_tagged(f, v) == 1:
        return tag_mem(f, v)
    t: str = f.vtypes[v] if v >= 0 and v < len(f.vtypes) else ""
    return "$" + str(static_tag_of_ty(f.types, t))


def emit_tag_imm(st: EmitState, f: Func, v: int, t: int) -> None:
    if vreg_tagged(f, v) == 1:
        emit2(st, "movq", "$" + str(t), tag_mem(f, v))


def global_tag_eligible(m: Module, gi: int) -> bool:
    # cpp-final:src/backend/impl.cpp global_tag_eligible：非 external 的 unknown 全局（入口
    # 模块）配平行 tag 字。canonical 单文件编译恒为入口模块。
    if gi < 0 or gi >= len(m.globals):
        return False
    if extern_global_name(m.globals[gi]) == 1:
        return False
    if gi >= len(m.global_tys):
        return False
    if not ty_is_unknown(m.global_tys[gi]):
        return False
    return True


def global_tag_sym(m: Module, gi: int) -> str:
    return global_sym(m, gi) + "$t"



# T-COV-2：func.code → 堆闭包函数的 env 槽推断（从 asm_analysis 移入，保持
# 每段 <=1200 行；调用点在 asm.py main / pa_compiler canonical 路径）。
def mark_env_funcs(m: Module) -> None:
    # T-COV-2：func.code fK 的目标函数 = 堆闭包函数，入口必须把 %r10（闭包
    # 环境）写入最后一个槽（stage0 cpp-final:src/backend/block.cpp 464；IR dump 不带 env_slot）。
    i: int = 0
    while i < len(m.funcs):
        f: Func = m.funcs[i]
        bi: int = 0
        while bi < len(f.blocks):
            ii: int = 0
            while ii < len(f.blocks[bi].insts):
                ins: Inst = f.blocks[bi].insts[ii]
                if ins.op == "func.code":
                    t: int = ins.tgt
                    if t < 0 or t >= len(m.funcs):
                        fail("func.code target out of range: f" + str(t))
                    tf: Func = m.funcs[t]
                    # lower 的 env_slot 显式通道优先（lower_env_slots() 按函数
                    # 下标交接；生成器包装/嵌套生成器的形参常是 unknown，文本推断
                    # 会与 unknown 形参槽歧义）。只有通道缺失（.ir 文本外部解析）
                    # 时才退回唯一候选推断。
                    if t < len(m.env_slots) and m.env_slots[t] >= 0:
                        if m.env_slots[t] >= tf.n_named:
                            fail("func.code target env slot out of range: f" + str(t))
                        tf.has_env = 1
                        tf.env_slot = m.env_slots[t]
                        ii += 1
                        continue
                    # env 槽不一定是最后一个槽：stage0 compile_function_body 先分配
                    # scope vars + env，函数体降级期间还可能 new_temp_slot 追加槽
                    # （如 453 的 g：s3=unknown env、s4=int 在体里才建）。IR dump
                    # 不带 env_slot，用「unknown 类型 + 从不 store.slot」唯一候选推断
                    # （env 槽是借用，函数体只 load.slot / 取字段）。
                    cand: int = -1
                    ncand: int = 0
                    cands: list[int] = []
                    si: int = 0
                    while si < tf.n_named:
                        if tf.slot_ty[si] == "unknown":
                            # 形参槽不可能是 env 槽（env 槽是函数体里新分配的
                            # 临时槽）。只读 unknown 形参现在按借用口径不出口 store，
                            # 若不排除会与真正的 env 槽形成 ncand=2。
                            is_param_slot: bool = False
                            ip0: int = 0
                            while ip0 < len(tf.params):
                                if tf.params[ip0].slot == si:
                                    is_param_slot = True
                                ip0 += 1
                            if is_param_slot:
                                si += 1
                                continue
                            stored: bool = False
                            bj: int = 0
                            while bj < len(tf.blocks):
                                ij: int = 0
                                while ij < len(tf.blocks[bj].insts):
                                    if (tf.blocks[bj].insts[ij].op == "store.slot" and
                                            tf.blocks[bj].insts[ij].sidx == si):
                                        stored = True
                                    ij += 1
                                bj += 1
                            if not stored:
                                cand = si
                                cands.append(si)
                                ncand += 1
                        si += 1
                    if ncand != 1:
                        # 生成器包装的 env 槽在 IR 文本里的判据——它是 wrapper
                        # 里唯一被 gen.set 引用、且不是形参的 unknown 槽（形参由入口
                        # 实参落位、局部槽不会被 gen.set）。lower 的显式通道缺失时
                        # （-O0 canonical 不交接 meta）按这条收窄；仍不唯一则 fail。
                        pick: int = -1
                        npick: int = 0
                        ci: int = 0
                        while ci < len(cands):
                            isparam: bool = False
                            ip: int = 0
                            while ip < len(tf.params):
                                if tf.params[ip].slot == cands[ci]:
                                    isparam = True
                                ip += 1
                            used: bool = False
                            if not isparam:
                                bj2: int = 0
                                while bj2 < len(tf.blocks):
                                    ij2: int = 0
                                    while ij2 < len(tf.blocks[bj2].insts):
                                        if (tf.blocks[bj2].insts[ij2].op == "gen.set" and
                                                tf.blocks[bj2].insts[ij2].sidx == cands[ci]):
                                            used = True
                                        ij2 += 1
                                    bj2 += 1
                            if used:
                                pick = cands[ci]
                                npick += 1
                            ci += 1
                        if npick == 1:
                            cand = pick
                            ncand = 1
                    if ncand != 1:
                        fail("func.code target env slot ambiguous: f" + str(t) +
                             " ncand=" + str(ncand))
                    tf.has_env = 1
                    tf.env_slot = cand
                ii += 1
            bi += 1
        i += 1


# ── P0：DictTryGet 值出口帧槽（stage0 CallRt 的 idx）反推 ─────────────
# stage0 cpp-final:src/backend/call_inst.cpp:311-329 的 DictTryGet 特判要发
# `leaq smem(idx), %rdx`（idx = 值出口帧槽），但 IR 文本不带 call.idx
# （stage0 Inst::text() 只打印 call.rt 名字 + 实参；selfhost/opt_dict.py
# §文本层口径 3 同源）。管线自产的形状唯一确定它（cpp-final:src/opt/dict_fuse.cpp
# fuse_dict_tryget）：
#   B: %c = call.rt pa_dict_try_get(%d, %k)   ; idx = S（fn.new_slot(get.ty)）
#   B: branch %c, T, F
#   T: ... %v = load.slot sS ...
# S 是**新追加**的值出口槽：全函数没有 store.slot S（运行时直写），且全函数
# 只有 T 臂这一条 load.slot S（C++ 守卫「值槽 S 不得在别处读写」）。反推再要求
# 「槽静态类型 == dict 值类型」，任何一步不唯一即 fail-closed（不猜）。
#
# 段行数硬限：asm_emit.py 已满 1200、asm_analysis.py 只剩 18 行，故新助手落在
# asm_sort.py 段（原有 tag 助手同处）；gen_call_rt 只加 3 行特判。
# st.cur_block and st.cur_pos belong to the same emission stream.


def slot_home_mop(f: Func, s: int) -> str:
    # stage0 cpp-final:src/backend/core.h smem()：槽的**内存家址**，忽略寄存器提升。
    # 运行时直写槽（DictTryGet 值出口）必须按家址取地址 —— 提升的寄存器副本
    # 不会随运行时写更新（stage0 默认线性扫描 RA 把它排除出候选；NO_RA=1 的
    # 频次路径不排除，但 leaq 仍按 smem 取家址：两边逐字节同口径）。
    if s < 0 or s >= f.n_named:
        fail("slot home index out of range: " + str(s))
    if f.is_gen == 1:
        return str(8 * (10 + s)) + "(%r15)"
    return str(f.out_bytes + 8 * s) + "(%rsp)"


# A dense scalar map has no key observers. All supported operations are
# rewritten together; aliases, deletion and key iteration keep the normal ABI.
def strmap_private(f: Func, slot: int, defs: list[int]) -> None:
    for param in f.params:
        if param.slot == slot:
            return
    roots: list[int] = zero_list(f.nv)
    created: int = 0
    for body in f.blocks:
        for op in body.insts:
            if op.sidx != slot:
                continue
            if op.op == "slot.addr":
                return
            if op.op == "load.slot":
                if op.dst < 0 or f.def_count[op.dst] != 1 or op.typ != "dict[str, int]":
                    return
                roots[op.dst] = 1
            elif op.op == "store.slot":
                v: int = op.uses[0]
                if f.def_count[v] != 1:
                    return
                origin: Inst = f.blocks[f.def_block[v]].insts[defs[v]]
                if origin.op == "const.int" and origin.ival == 0:
                    continue
                if origin.op != "call.rt" or origin.rt != "pa_dict_new" or not private_origin(f,v):
                    return
                created += 1
    if created != 1:
        return
    changes: list[Inst] = []
    for bb in f.blocks:
        for ins in bb.insts:
            for u in ins.uses:
                if roots[u] == 0:
                    continue
                if ins.uses[0] != u:
                    return
                if ins.op == "len" or (ins.op == "call.rt" and ins.rt == "pa_rc_dec"):
                    continue
                if ins.op != "call.rt" or len(ins.uses) < 2 or f.vtypes[ins.uses[1]] != "str":
                    return
                if ins.rt != "pa_dict_get" and ins.rt != "pa_dict_get_or" and ins.rt != "pa_dict_set" and ins.rt != "pa_dict_contains" and ins.rt != "pa_dict_bump":
                    return
                j: int = 2
                while j < len(ins.uses):
                    if f.vtypes[ins.uses[j]] != "int":
                        return
                    j += 1
                changes.append(ins)
    for change in changes:
        change.rt = "pa_strmap_" + change.rt[8:]

def dict_value_ty(ty: str) -> str:
    # "dict[K, V]" -> V（顶层逗号切分；不是 dict 或无法解析返回 ""）。
    if len(ty) < 8 or not ty.startswith("dict[") or ty[len(ty) - 1] != "]":
        return ""
    depth: int = 0
    i: int = 5
    while i < len(ty) - 1:
        c: str = ty[i]
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
        elif c == "," and depth == 0:
            return strip_ws(ty[i + 1:len(ty) - 1])
        i += 1
    return ""


def dict_tryget_slot(f: Func, bi: int, ii: int) -> int:
    # 见上方块注释：按 try_get + branch + T 臂 load.slot 形状反推值出口槽 S。
    if bi < 0 or bi >= len(f.blocks):
        fail("DictTryGet: block index out of range")
    insts: list[Inst] = f.blocks[bi].insts
    if ii < 0 or ii >= len(insts):
        fail("DictTryGet: inst index out of range")
    ins: Inst = insts[ii]
    if len(ins.uses) != 2:
        fail("DictTryGet expects 2 args: " + ins.text)
    if ii + 1 >= len(insts):
        fail("DictTryGet without trailing branch: " + ins.text)
    br: Inst = insts[ii + 1]
    if br.op != "branch" or len(br.uses) != 1 or br.uses[0] != ins.dst:
        fail("DictTryGet not followed by its branch: " + ins.text)
    ti: int = br.tgt
    if ti < 0 or ti >= len(f.blocks):
        fail("DictTryGet true target out of range: " + ins.text)
    aty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    vty: str = dict_value_ty(aty)
    if vty == "":
        fail("DictTryGet: dict arg type not modeled: '" + aty + "'")
    # Prove the miss-edge store first. Block labels may be stripped and
    # the join can also load a same-typed parameter having no stores.
    result: int = dict_tryget_slot_o0(f, bi, ii, vty)
    if result >= 0:
        return result
    nload: list[int] = zero_list(f.n_named)
    nstore: list[int] = zero_list(f.n_named)
    for bb in f.blocks:
        for jn in bb.insts:
            if jn.op == "load.slot" or jn.op == "store.slot":
                if jn.sidx >= 0 and jn.sidx < f.n_named:
                    if jn.op == "load.slot":
                        nload[jn.sidx] += 1
                    else:
                        nstore[jn.sidx] += 1
    cand: int = -1
    for jn in f.blocks[ti].insts:
        if jn.op != "load.slot":
            continue
        s: int = jn.sidx
        if s < 0 or s >= f.n_named:
            continue
        if nstore[s] != 0 or nload[s] != 1:
            continue
        if f.slot_ty[s] != vty:
            continue
        if cand >= 0:
            fail("DictTryGet: value slot ambiguous s" + str(cand) + "/s" + str(s))
        cand = s
    if cand < 0:
        cand = dict_tryget_hit_slot(f, ti)
    if cand < 0:
        fail("DictTryGet: value slot not derivable (IR text drops call.idx)")
    return cand


def dict_tryget_hit_slot(f: Func, ti: int) -> int:
    # lru_cache 形态：try_get 的值出口槽不出现在 IR 文本里，只表现为真分支
    # 第一条 load.slot（全函数 0 store / 1 load，类型 = 融合值域）。该槽唯一时
    # 可反推；多候选仍然 fail-closed。
    nload: list[int] = zero_list(f.n_named)
    nstore: list[int] = zero_list(f.n_named)
    for bb in f.blocks:
        for jn in bb.insts:
            if jn.op == "load.slot" or jn.op == "store.slot":
                if jn.sidx >= 0 and jn.sidx < f.n_named:
                    if jn.op == "load.slot":
                        nload[jn.sidx] += 1
                    else:
                        nstore[jn.sidx] += 1
    cand: int = -1
    for jn in f.blocks[ti].insts:
        if jn.op != "load.slot":
            continue
        s: int = jn.sidx
        if s < 0 or s >= f.n_named:
            continue
        if nstore[s] != 0 or nload[s] != 1:
            continue
        if cand >= 0:
            return -1
        cand = s
    return cand


def dict_tryget_slot_o0(f: Func, bi: int, ii: int, vty: str) -> int:
    # T-COV B14：-O0 下 dict.setdefault 的 DictTryGet 形态（lower 直接发射的
    # store_slot_raw 版本，非 opt dict_fuse 的融合形态）。IR 文本不带 call.idx，
    # 按固定形状反推值出口槽 S：
    #   %c = call.rt pa_dict_try_get(%d, %k)
    #   branch %c, D, A
    #   A: ... pa_dict_set(%d, %k, %def) ; store.slot S, %def ; jump D
    #   D: %v = load.slot S ; store.slot S, const 0
    # Require one default store on the miss edge and only zero stores otherwise.
    insts: list[Inst] = f.blocks[bi].insts
    if ii < 0 or ii + 1 >= len(insts):
        return -1
    ins: Inst = insts[ii]
    br: Inst = insts[ii + 1]
    if br.op != "branch" or len(br.uses) != 1 or br.uses[0] != ins.dst:
        return -1
    ti: int = br.tgt
    ai: int = br.tgt2
    if ti < 0 or ti >= len(f.blocks) or ai < 0 or ai >= len(f.blocks):
        return -1
    nstore: list[int] = zero_list(f.n_named)
    const0: list[int] = zero_list(f.nv)
    bb0: int = 0
    while bb0 < len(f.blocks):
        for jn in f.blocks[bb0].insts:
            if jn.op == "store.slot" and jn.sidx >= 0 and jn.sidx < f.n_named:
                nstore[jn.sidx] += 1
            elif jn.op == "const.int" and jn.ival == 0 and jn.dst >= 0 and jn.dst < f.nv:
                const0[jn.dst] = 1
        bb0 += 1
    # add 臂：pa_dict_set 的第三个实参 = 默认值 vreg。
    dflt: int = -1
    for jn in f.blocks[ai].insts:
        if (jn.op == "call.rt" and jn.rt == "pa_dict_set" and len(jn.uses) == 3 and
                jn.uses[0] == ins.uses[0] and jn.uses[1] == ins.uses[1]):
            dflt = jn.uses[2]
    if dflt < 0:
        return -1
    cand: int = -1
    for jn in f.blocks[ti].insts:
        if jn.op != "load.slot":
            continue
        s: int = jn.sidx
        if s < 0 or s >= f.n_named:
            continue
        # Each exit may add another clear; O2 can independently drop its load.
        if nstore[s] < 2:
            continue
        if f.slot_ty[s] != vty:
            continue
        st_add: int = 0
        st_zero: int = 0
        bb2: int = 0
        while bb2 < len(f.blocks):
            for j2 in f.blocks[bb2].insts:
                if j2.op != "store.slot" or j2.sidx != s:
                    continue
                if len(j2.uses) != 1:
                    continue
                src: int = j2.uses[0]
                if src == dflt and bb2 == ai:
                    st_add += 1
                elif src >= 0 and src < f.nv and const0[src] == 1:
                    st_zero += 1
            bb2 += 1
        if st_add == 1 and st_zero == nstore[s] - 1:
            if cand >= 0:
                return -1
            cand = s
    return cand


def gen_dict_tryget(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # P0：stage0 cpp-final:src/backend/call_inst.cpp:311-329 的 DictTryGet 发射。一次查找
    # 两个结果：found 在 %rax（bool，落 dst）；值由运行时写进 idx 指定的帧槽
    # （借用、无 RC），槽地址 leaq 作第三实参。strdict 快入口判据与 stage0 同
    # （inline_strdict_ && strdict_fast_shape(ty_of(args[0]))）。
    sidx: int = dict_tryget_slot(f, st.cur_block, st.cur_pos)
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), st.abi.arg_int[1])
    emit2(st, "leaq", slot_home_mop(f, sidx), st.abi.arg_int[2])
    callee: str = "pa_dict_try_get"
    aty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if strdict_fast_shape(aty):
        callee = "pa_dict_try_get_str"
    emit1(st, "call", callee)
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        d: str = dst_mop(f, st, ins.dst)
        if d != "%rax":
            emit2(st, "movq", "%rax", d)
    # P3-1b：一次探针导槽 tag（miss 槽留旧值，探针与旧 payload 一致）。tags 关闭
    # 时不发射（M2/canonical 口径）；C++ 的 spill/reload_fp 在 -O0/NO_RA=1 无 fp
    # 提升，同为 no-op。
    if slot_tagged(f, sidx):
        emit2(st, "movq", slot_home_mop(f, sidx), st.abi.arg_int[0])
        emit1(st, "call", "pa_any_load_tag")
        emit2(st, "movq", "%rax", slot_tag_mem(f, sidx))


# cov-set：un.not 堆真值发射（asm_emit_alu 的 gen_un 调用；段行限内移入本段）。
def gen_un_not_heap(st: EmitState, f: Func, ins: Inst) -> None:
    # cov-set：un.not 的容器/str 源（stage0 gen_un：emit_truth 后 xorb $1）。
    sa: str = src_mop(f, st, ins.uses[0])
    d: str = dst_mop(f, st, ins.dst)
    if sa != "%rax":
        emit2(st, "movq", sa, "%rax")
    emit2(st, "cmpq", "$0", "(%rax)")
    emit1(st, "setne", "%al")
    emit2(st, "xorb", "$1", "%al")
    emit2(st, "movzbq", "%al", "%rax")
    if d != "%rax":
        emit2(st, "movq", "%rax", d)


def vreg_unknown_index_need(t: str) -> bool:
    # stage0 ir_module_needs_unknown_index 的 vreg 判据：只有「容器元素域**直接**
    # 是 unknown」（list[unknown]/set[unknown]/dict[unknown,*]）才需要存活堆索引；
    # 嵌套更深（list[list[unknown]]）不算。裸 unknown vreg 保守保留。
    if t == "unknown":
        return True
    if t.startswith("list[") and t[len(t) - 1] == "]":
        return t[5:len(t) - 1] == "unknown"
    if t.startswith("set[") and t[len(t) - 1] == "]":
        return t[4:len(t) - 1] == "unknown"
    if t.startswith("dict[") and t[len(t) - 1] == "]":
        ks: list[str] = ty_split_top_l(t[5:len(t) - 1])
        for item in ks:
            if item == "unknown":
                return True
        return False
    return False


def emit_ptag_prologue(st: EmitState, m: Module, f: Func) -> None:
    # stage0 cpp-final:src/backend/block.cpp emit_body_prologue 的 ptag 段：type_tags 无 tag
    # 形参时清侧信道（防 stale 被运行时回调误读）；有 tag 形参时装载形参 tag。
    if m.types.tagged == 1 and fn_ptag_words(m, f) == 0:
        abi_ptag_clear_r11_safe(st)
    if fn_ptag_words(m, f) > 0:
        emit_ptag_param_load(st, f)


def emit_ptag_array_direct(st: EmitState, m: Module, f: Func, ins: Inst,
                           locs: list[list[int]]) -> int:
    # 直调 tag 数组（无 tag 字返回 -1）：调用方只在 >0 时发 %r11/侧信道装填。
    ptw: int = call_ptag_words_direct(m, ins)
    if ptw == 0:
        return -1
    return emit_ptag_array(st, m, f, ins, locs)


def emit_call_direct_abi(st: EmitState, m: Module, f: Func, ins: Inst,
                         base: int) -> None:
    # 直调点的 tag ABI 形态（stage0 call.cpp gen_call_direct 尾段）：type_tags
    # 走 pa_ptag_in 侧信道；非 type_tags 走 %r11 数组 + $pt 入口。
    ptw: int = call_ptag_words_direct(m, ins)
    if m.types.tagged == 1:
        emit_ptag_call_pre(st, ptw, base)
        emit1(st, "call", entry_ref(m.plan, ins.func))
        emit_ptag_call_post(st)
    elif ptw > 0:
        emit2(st, "leaq", str(base) + "(%rsp)", "%r11")
        emit1(st, "call", ".Lf" + str(ins.func) + "$pt")
    elif ins.func == f.idx and f.self_body != "" and len(ins.uses) == 1:
        done: str = fresh_label(st, "self_leaf")
        emit2(st, "movq", st.abi.arg_int[0], "%rax")
        emit2(st, "cmpq", f.self_limit, "%rax")
        emit1(st, f.self_jcc, done)
        emit1(st, "call", f.self_body)
        emit(st, done + ":")
    else:
        emit1(st, "call", entry_ref(m.plan, ins.func))


def emit_call_dst_tag_direct(st: EmitState, m: Module, f: Func, ins: Inst,
                             dty: str) -> None:
    # P3-1b：unknown 返回的 tag 在 %rdx（被调 gen_return 发射；旧入口调用也发，
    # 读到的是有效 tag 或 UNK）。
    if (vreg_tagged(f, ins.dst) == 1 and ty_is_unknown(dty) and
            ins.func >= 0 and ins.func < len(m.funcs) and
            func_ret_tag(m, m.funcs[ins.func])):
        emit2(st, "movq", "%rdx", tag_mem(f, ins.dst))


# ── P0：P2 类型内省 rt 入口的 tag 变体（stage0 cpp-final:src/backend/call_inst.cpp）──
# type_tags 构建下，带平行 tag 字的 unknown 操作数换带 tag 入口（否则
# repr/print_repr/迭代物化/isinstance 走 TYPE_TAGS=0 探针口径：None/bool/
# bytes/tuple/set 静默错值，见 docs/arch/165 §4.4）。返回 1 = 已发射。
def gen_dyn_from_optional_tagged(st: EmitState, m: Module, f: Func, ins: Inst) -> bool:
    # 0.953：静态→unknown 的 None 规范化保留来源静态类型 tag（tuple/set/bytes/class
    # 的堆头与 list/dict/str 共用 kind，不能退回 UNK）。
    if not (ins.rt == "pa_dyn_from_optional" and m.tags_on == 1 and ins.dst >= 0 and
            vreg_tagged(f, ins.dst) == 1 and len(ins.uses) == 1):
        return False
    abi_emit_int_arg(st, 0, src_mop(f, st, ins.uses[0]))
    s0: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    abi_emit_int_arg(st, 1, "$" + str(static_tag_of_ty(f.types, ty_strip_optional(s0))))
    callee: str = "pa_dyn_from_optional_t"
    if st.abi.win64 == 1:
        # MS x64 对 16 字节结构体走隐藏 sret 指针，必须经 *_win 桥写全局 pair。
        callee = callee + "_win"
    emit1(st, "call", callee)
    if f.use_count[ins.dst] > 0:
        abi_emit_ret_pair(st, dst_mop(f, st, ins.dst), tag_mem(f, ins.dst))
    return True

def tag_rt_call(st: EmitState, f: Func, ins: Inst) -> bool:
    if f.types.tagged == 0 or len(ins.uses) == 0:
        return False
    u0: int = ins.uses[0]
    tg: int = vreg_tagged(f, u0)
    rt: str = ins.rt
    if rt == "pa_any_type_is" and len(ins.uses) == 3:
        tv: str = src_mop(f, st, ins.uses[1])
        if tg == 1:
            tv = tag_src(f, u0)
        emit2(st, "movq", src_mop(f, st, u0), st.abi.arg_int[0])
        emit2(st, "movq", tv, st.abi.arg_int[1])
        emit2(st, "movq", src_mop(f, st, ins.uses[2]), st.abi.arg_int[2])
        emit1(st, "call", "pa_any_type_is")
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            d0: str = dst_mop(f, st, ins.dst)
            if d0 != "%rax":
                emit2(st, "movq", "%rax", d0)
        return True
    if rt == "pa_any_dict_items" and len(ins.uses) == 2:
        tv2: str = src_mop(f, st, ins.uses[1])
        if tg == 1:
            tv2 = tag_src(f, u0)
        emit2(st, "movq", src_mop(f, st, u0), st.abi.arg_int[0])
        emit2(st, "movq", tv2, st.abi.arg_int[1])
        emit1(st, "call", "pa_any_dict_items")
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            d1: str = dst_mop(f, st, ins.dst)
            if d1 != "%rax":
                emit2(st, "movq", "%rax", d1)
        return True
    if tg == 0:
        return False
    if rt == "pa_repr_any" and len(ins.uses) == 1:
        emit2(st, "movq", src_mop(f, st, u0), st.abi.arg_int[0])
        emit2(st, "movq", tag_src(f, u0), st.abi.arg_int[1])
        emit1(st, "call", "pa_repr_any_t")
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            d2: str = dst_mop(f, st, ins.dst)
            if d2 != "%rax":
                emit2(st, "movq", "%rax", d2)
        return True
    if rt == "pa_print_any_repr" and len(ins.uses) == 1:
        emit2(st, "movq", src_mop(f, st, u0), st.abi.arg_int[0])
        emit2(st, "movq", tag_src(f, u0), st.abi.arg_int[1])
        emit1(st, "call", "pa_print_any_repr_t")
        return True
    if rt == "pa_any_iter_list" and len(ins.uses) == 1:
        emit2(st, "movq", src_mop(f, st, u0), st.abi.arg_int[0])
        emit2(st, "movq", tag_src(f, u0), st.abi.arg_int[1])
        emit1(st, "call", "pa_any_iter_list_t")
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            d3: str = dst_mop(f, st, ins.dst)
            if d3 != "%rax":
                emit2(st, "movq", "%rax", d3)
        return True
    return False


def emit_indirect_ptag(st: EmitState, f: Func, ins: Inst) -> int:
    # P0：type_tags 间接调用（函数值/模块全局导出函数）的 tag 数组 ——
    # stage0 call_inst.cpp gen_call：按**静态函数签名**每形参一字写 pa_ptag_in
    # 侧信道；含浮点形参 / 变参 / 实参个数不符则不传（清一对）。返回 1 =
    # 返回值的 tag 可读（签名返回 unknown 且无浮点，shim 重排不碰 %rdx）。
    # 签名文本里的 `=?` 只是**默认值标记**（stage0 FuncInfo 的 pos 仍含该
    # 形参），不能据此整体丢弃 tag 数组 —— 否则导入函数的默认形参调用
    # （pprint.pprint(obj, indent=1, ...) 这类全员显式填充的间接调用）静默
    # 回退 UNK，pprint 的 isinstance 分派把 tuple/set/bytes/bool/None 认成
    # list/dict/str/int。布局判据对齐 stage0 call_ptag_words：变参/kwonly/
    # kwargs 或实参个数 ≠ 位置形参个数才不传；浮点形参按去标记后的真实类型判。
    cty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    fpt: list[str] = ty_func_parts(cty)
    ret_tag: int = 0
    if len(fpt) > 1 and len(fpt) == len(ins.uses):
        fsig: bool = True
        kk: int = 0
        while kk < len(fpt) - 1:
            pt: str = fpt[kk]
            if len(pt) >= 2 and pt[len(pt) - 2:] == "=?":
                pt = pt[:len(pt) - 2]
            if pt[0:1] == "*" or is_fp_ty(pt) == 1:
                fsig = False
            kk += 1
        if fsig:
            ptw: int = len(fpt) - 1
            nst: int = len(ins.uses) - 1 - st.abi.n_arg_int
            if nst < 0:
                nst = 0
            kb: int = st.abi.shadow_space + 8 * nst
            kk = 0
            while kk < ptw:
                ts: str = tag_src(f, ins.uses[kk + 1])
                mo: str = str(kb + 8 * kk) + "(%rsp)"
                if ts.startswith("$"):
                    emit2(st, "movq", ts, mo)
                else:
                    emit2(st, "movq", ts, "%rax")
                    emit2(st, "movq", "%rax", mo)
                kk += 1
            abi_ptag_store_indirect(st, ptw, kb)
            rt: str = fpt[len(fpt) - 1]
            if is_fp_ty(rt) == 0 and rt == "unknown":
                ret_tag = 1
            return ret_tag
    abi_ptag_clear_preserve_r11(st)
    return 0


def gen_rc_unknown_tagged(st: EmitState, f: Func, ins: Inst) -> None:
    # cpp-final:src/backend/tag.cpp gen_rc_unknown_tagged：
    #   tag==0(UNK) -> 旧 pa_rc_*_unknown（探针）；tag<3 -> 非堆标量跳过；
    #   tag>=3 -> 堆指针，直接 pa_rc_inc/dec/temp（免探针）。
    # type_tags 构建堆判定 = 3..5 或 >=8；6/7（NONE/BOOL）非堆跳过
    # （stage0 同口径；漏判会把 0/1 当指针 dec -> SIGSEGV）。
    v: int = ins.uses[0]
    fb: str = fresh_label(st, "rcut_fb")
    done: str = fresh_label(st, "rcut_done")
    heap: str = ""
    if f.types.tagged == 1:
        heap = fresh_label(st, "rcut_heap")
    emit2(st, "movq", tag_mem(f, v), "%rax")
    emit1(st, "testq", "%rax, %rax")
    emit1(st, "je", fb)
    emit2(st, "cmpq", "$3", "%rax")
    emit1(st, "jl", done)
    if f.types.tagged == 1:
        emit2(st, "cmpq", "$6", "%rax")
        emit1(st, "jl", heap)
        emit2(st, "cmpq", "$8", "%rax")
        emit1(st, "jl", done)
        emit1(st, "jmp", heap)
        emit(st, heap + ":")
    emit2(st, "movq", src_mop(f, st, v), st.abi.arg_int[0])
    fast: str = "pa_rc_inc"
    if ins.rt == "pa_rc_dec_unknown":
        fast = "pa_rc_dec"
    elif ins.rt == "pa_rc_temp_unknown":
        fast = "pa_rc_temp"
    emit1(st, "call", fast)
    emit1(st, "jmp", done)
    emit(st, fb + ":")
    emit2(st, "movq", src_mop(f, st, v), st.abi.arg_int[0])
    emit1(st, "call", ins.rt)
    emit(st, done + ":")

# M4：把 --opt 管线交接的指令 debug_origin 池按 (函数, 发射顺序) 贴到 asm 指令。
# 池由 ir_dbg_origin_record 在末次 emit 前登记（IR 文本不可见）；-O0/无 opt 时池为空。
def attach_dbg_origins(m: Module, f: Func) -> None:
    pool: list[list[int]] = m.debug_origins
    if not pool:
        return
    if f.idx < 0 or f.idx >= len(pool):
        fail("dbg origin pool: bad func index " + str(f.idx))
    one: list[int] = pool[f.idx]
    n: int = 0
    for b in f.blocks:
        for ins in b.insts:
            if n >= len(one):
                fail("dbg origin pool: func " + str(f.idx) + " too few entries")
            ins.origin = one[n]
            n += 1
    if n != len(one):
        fail("dbg origin pool: func " + str(f.idx) + " extra entries")

def anal_raw_bases(f: Func) -> list[int]:
    # rawdata：重建 C++ Inst::raw_data_base（cpp-final:src/opt/loop_ptr.cpp 的裸 data 指针基址）。
    # C++ -O2 的 list_data_ptr 把「list 对象的 data 指针」提到缓存槽，访问点基址改指
    # 该裸指针并打 raw_data_base —— 后端因此**跳过**「从基址 +16 取 data」那一级。
    # 文本 IR 不打印这个 flag（opt_lptr.py 文件头口径 3），asm 只能按可观测形状重建：
    #   %d = field.get %list+16; store.slot s, %d; %p = load.slot s
    #   ...  index.{get,set}.unchecked %p[...]
    # 判据（双向，任一不满足即不认）：
    #   1) field.get 偏移 = 16、结果与基址 vreg 类型分别是 int / "list[...]"；
    #   2) 缓存槽声明类型 int，且**所有** store 的来源都是 (1) 的 field.get
    #      （list_data_ptr 建的新槽只被自己的缓存序列写；其它写者说明不是裸指针）。
    # -O0（canonical 契约）不跑 list_data_ptr → 位图恒空 → 发射逐字节不变。
    nb: int = len(f.blocks)
    ns: int = len(f.slot_ty)
    nv: int = f.nv
    fd: list[int] = zero_list(nv)
    ok: list[int] = zero_list(ns)
    bad: list[int] = zero_list(ns)
    b: int = 0
    while b < nb:
        for ins in f.blocks[b].insts:
            if ins.op == "field.get" and ins.ival == 16:
                if ins.dst >= 0 and ins.dst < nv and ins.typ == "int":
                    base: int = ins.uses[0]
                    if base >= 0 and base < nv:
                        bt: str = f.vtypes[base]
                        if len(bt) > 5 and bt.startswith("list["):
                            fd[ins.dst] = 1
        b += 1
    b = 0
    while b < nb:
        for ins in f.blocks[b].insts:
            if ins.op == "store.slot" and ins.sidx >= 0 and ins.sidx < ns:
                s: int = ins.sidx
                src: int = ins.uses[0]
                good: bool = False
                if src >= 0 and src < nv and fd[src] == 1:
                    if f.vtypes[src] == "int" and f.slot_ty[s] == "int":
                        good = True
                if good:
                    ok[s] = 1
                else:
                    bad[s] = 1
        b += 1
    raw: list[int] = zero_list(nv)
    b = 0
    while b < nb:
        for ins in f.blocks[b].insts:
            if ins.op == "load.slot" and ins.dst >= 0 and ins.dst < nv:
                s2: int = ins.sidx
                if s2 >= 0 and s2 < ns and ok[s2] == 1 and bad[s2] == 0:
                    if f.vtypes[ins.dst] == "int":
                        raw[ins.dst] = 1
        b += 1
    return raw
