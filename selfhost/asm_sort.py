# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_sort.py —— selfhost/asm_analysis.py 第 1/2 段（原行 1-233，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：asm_sort.py → asm_analysis.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── 分析 ─────────────────────────────────────────────────────
# libstdc++ std::sort 的精确复刻（ranges 的排序用；相等键的相对顺序由
# introsort 的划分决定，逐字节契约要求一致，不能用稳定插入排序）。
SORT_THRESHOLD: int = 16


def srt_cmp(s: list[int], e: list[int], a: int, b: int) -> int:
    if s[a] != s[b]:
        if s[a] < s[b]:
            return 1
        return 0
    if e[a] < e[b]:
        return 1
    return 0


def srt_swap(idx: list[int], i: int, j: int) -> None:
    t: int = idx[i]
    idx[i] = idx[j]
    idx[j] = t


def srt_unguarded_linear_insert(idx: list[int], s: list[int], e: list[int], last: int) -> None:
    value: int = idx[last]
    nxt: int = last - 1
    while srt_cmp(s, e, value, idx[nxt]) == 1:
        idx[last] = idx[nxt]
        last = nxt
        nxt -= 1
    idx[last] = value


def srt_insertion_sort(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> None:
    if first == last:
        return
    i: int = first + 1
    while i != last:
        if srt_cmp(s, e, idx[i], idx[first]) == 1:
            value: int = idx[i]
            j: int = i
            while j > first:
                idx[j] = idx[j - 1]
                j -= 1
            idx[first] = value
        else:
            srt_unguarded_linear_insert(idx, s, e, i)
        i += 1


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
    if srt_cmp(s, e, idx[a], idx[b]) == 1:
        if srt_cmp(s, e, idx[b], idx[c]) == 1:
            srt_swap(idx, result, b)
        elif srt_cmp(s, e, idx[a], idx[c]) == 1:
            srt_swap(idx, result, c)
        else:
            srt_swap(idx, result, a)
    elif srt_cmp(s, e, idx[a], idx[c]) == 1:
        srt_swap(idx, result, a)
    elif srt_cmp(s, e, idx[b], idx[c]) == 1:
        srt_swap(idx, result, c)
    else:
        srt_swap(idx, result, b)


def srt_unguarded_partition(idx: list[int], s: list[int], e: list[int], first: int, last: int, pivot: int) -> int:
    while 1 == 1:
        while srt_cmp(s, e, idx[first], idx[pivot]) == 1:
            first += 1
        last -= 1
        while srt_cmp(s, e, idx[pivot], idx[last]) == 1:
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
    while hole > top and srt_cmp(s, e, idx[first + parent], value) == 1:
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
        if srt_cmp(s, e, idx[first + second], idx[first + second - 1]) == 1:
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
        if srt_cmp(s, e, idx[i], idx[first]) == 1:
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
    r: list[int] = []
    i: int = 0
    while i < n:
        r.append(0)
        i += 1
    return r


def neg_list(n: int) -> list[int]:
    r: list[int] = []
    i: int = 0
    while i < n:
        r.append(-1)
        i += 1
    return r


def big_list(n: int) -> list[int]:
    r: list[int] = []
    i: int = 0
    while i < n:
        r.append(BIG)
        i += 1
    return r


def fresh_label(st: EmitState, tag: str) -> str:
    n: int = st.lc[0]
    st.lc[0] += 1
    return ".L" + tag + "_" + str(n)


def inst_uses(ins: Inst) -> list[int]:
    return ins.uses



# ── R51 P3 shadow tag（backend/tag.cpp / impl.cpp / block.cpp）───────────
#
# unknown 值仍是 8B i64，tag 是平行字：unknown vreg/命名槽各一个专属 tag 字
# （帧内 tag 区），unknown 全局一个平行 $t 全局。tag 只做 RC/分派快路径的
# 判据，UNK(0) 一律回退探针 —— 正确性不依赖传播完备，但产物逐字节要求
# 把 stage0 的 tag 搬运/清零/_t 变体逐条复刻。
#
# 门控 = 模块含 AnyArith/AnyCmp/AnyNeg（+ gnu_cfi 的 AnyBigBinary/AnyInvert）：
# stage0 backend/codegen.cpp gen() 扫全部函数指令后置 tag_.tags_enabled。
def tags_on(m: Module) -> int:
    # R59 m4-parity：type_tags 构建恒开（stage0 codegen.cpp：门控并上
    # tag_.type_tags；tag 通道必须跨调用边界全局生效）。
    if m.type_tags == 1:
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


def ty_is_unknown(t: str) -> int:
    # stage0 is_unk_ty：null TypePtr 或 TyKind::Unknown（自举 IR 文本里未知
    # 类型写 "unknown"；空串是 vreg 空洞 —— stage0 的空洞 vreg_ty 是分配时
    # 的类型，不会是 null，所以这里只认 "unknown"）。
    if t == "unknown":
        return 1
    return 0


def tag_off_str(f: Func, w: int) -> str:
    # backend/impl.cpp tag_off：tag 区在 vreg 栈槽区之上（rec 记录之下）。
    return str(f.out_bytes + 8 * (f.n_named + f.n_vreg_slots + w)) + "(%rsp)"


def vreg_tagged(f: Func, v: int) -> int:
    if v < 0 or v >= len(f.vreg_tag):
        return 0
    if f.vreg_tag[v] >= 0:
        return 1
    return 0


def slot_tagged(f: Func, s: int) -> int:
    if s < 0 or s >= len(f.slot_tag):
        return 0
    if f.slot_tag[s] >= 0:
        return 1
    return 0


def tag_mem(f: Func, v: int) -> str:
    return tag_off_str(f, f.vreg_tag[v])


def slot_tag_mem(f: Func, s: int) -> str:
    return tag_off_str(f, f.slot_tag[s])


def static_tag_of_ty(t: str) -> int:
    # stage0 common/tag_defs.h static_tag_of（type_tags=0 口径）。
    #   None/bool/int -> INT(1)；float -> FRAW(2)；str -> STR(4)；
    #   堆类别 -> HEAP(5)；unknown/Optional/BoundMethod/定宽整数 -> UNK(0)。
    if t == "None" or t == "bool" or t == "int":
        return 1
    if t == "float":
        return 2
    if t == "str":
        return 4
    if t == "i8" or t == "i16" or t == "i32" or t == "u8" or t == "u16" or t == "u32" or t == "u64":
        return 0
    if len(t) > 7 and t[0:7] == "method ":
        return 0
    if ty_strip_optional(t) != t:
        return 0
    if ty_is_heap(t) == 1:
        return 5
    return 0


# ── R59 m4-parity：P2（type_tags）发射支持 ─────────────────────────────
# canonical 路径由 lower 的 lang_gaps 判定置位（parse_ir 时同步）；纯 IR 模式
# 恒 0，既有 asm 逐字节不变。type_tags 构建下 stage0 在每个函数序言清/读一次
# ptag 侧信道，并在每个直调点写「每形参一字」的 tag 数组（tag.cpp）。
ASM_TYPE_TAGS: list[int] = [0]

def asm_type_tags() -> int:
    return ASM_TYPE_TAGS[0]

def static_tag_of_ty_tt(t: str) -> int:
    # stage0 common/tag_defs.h static_tag_of(t, type_tags=true)：
    #   None=6 bool=7 int=1 float=2 str=4 bytes=10 tuple=8 set=9 type/ClassObj=11
    #   big=12；其余堆 → HEAP(5)；unknown/Optional/定宽整数/BoundMethod → UNK(0)。
    if t == "None":
        return 6
    if t == "bool":
        return 7
    if t == "int":
        return 1
    if t == "float":
        return 2
    if t == "str":
        return 4
    if t == "bytes":
        return 10
    if t == "big":
        return 12
    if t == "i8" or t == "i16" or t == "i32" or t == "u8" or t == "u16" or t == "u32" or t == "u64":
        return 0
    if len(t) > 7 and t[0:7] == "method ":
        return 0
    if ty_strip_optional(t) != t:
        return 0
    if ty_is_tuple_ty(t) == 1:
        return 8
    if t == "set" or t[0:4] == "set[":
        return 9
    if t == "type" or t[0:5] == "type[":
        return 11
    if ty_is_heap(t) == 1:
        return 5
    return 0


def fn_ptag_words(f: Func) -> int:
    # stage0 tag.cpp func_ptag_words（type_tags 口径）：任一形参槽带 tag 字 →
    # tag 数组长度 = 形参个数（序言整组读，槽升级的形参读出来丢弃）。
    if ASM_TYPE_TAGS[0] == 0 or f.is_gen == 1:
        return 0
    i: int = 0
    while i < len(f.params):
        s: int = f.params[i].slot
        if s >= 0 and s < len(f.slot_ty) and f.slot_ty[s] == "unknown":
            return len(f.params)
        i += 1
    return 0


def call_ptag_words_direct(m: Module, ins: Inst) -> int:
    # stage0 tag.cpp call_ptag_words（CallDirect + type_tags 口径）：门控关 /
    # 生成器 / 实参与形参个数不一致 → 0；否则每形参一字。
    if ASM_TYPE_TAGS[0] == 0:
        return 0
    if ins.func < 0 or ins.func >= len(m.funcs):
        return 0
    c: Func = m.funcs[ins.func]
    if c.is_gen == 1:
        return 0
    if len(ins.uses) != len(c.params):
        return 0
    return len(c.params)


def emit_ptag_call_pre(st: EmitState, m: Module, f: Func, ins: Inst,
                       locs: list[list[int]]) -> None:
    # stage0 tag.cpp emit_ptag_array + call.cpp 的侧信道装填：tag 数组紧跟本
    # 调用点的栈实参之后（out_base=shadow_space=0），长度 = 形参个数。
    ptw: int = call_ptag_words_direct(m, ins)
    if ptw == 0:
        emit2(st, "movq", "$0", rt_tls("pa_ptag_in"))
        emit2(st, "movq", "$0", rt_tls("pa_ptag_len"))
        return
    nstack: int = 0
    i: int = 0
    while i < len(locs):
        if locs[i][2] >= 0:
            nstack += 1
        i += 1
    base: int = 8 * nstack
    i = 0
    while i < ptw:
        ts: str = tag_src(f, ins.uses[i])
        mo: str = str(base + 8 * i) + "(%rsp)"
        if ts[0:1] == "$":
            emit2(st, "movq", ts, mo)
        else:
            emit2(st, "movq", ts, "%rax")
            emit2(st, "movq", "%rax", mo)
        i += 1
    emit2(st, "leaq", str(base) + "(%rsp)", "%r10")
    emit2(st, "movq", "%r10", rt_tls("pa_ptag_in"))
    emit2(st, "movq", "$" + str(ptw), rt_tls("pa_ptag_len"))


def emit_ptag_call_post(st: EmitState) -> None:
    # 调用返回后清侧信道（stage0 call.cpp：call 之后无条件清一对）。
    emit2(st, "movq", "$0", rt_tls("pa_ptag_in"))
    emit2(st, "movq", "$0", rt_tls("pa_ptag_len"))


def tag_src(f: Func, v: int) -> str:
    # backend/impl.cpp tag_src：有 tag 字读字；否则按静态类型导常量。
    if vreg_tagged(f, v) == 1:
        return tag_mem(f, v)
    t: str = f.vtypes[v] if v >= 0 and v < len(f.vtypes) else ""
    if ASM_TYPE_TAGS[0] == 1:
        return "$" + str(static_tag_of_ty_tt(t))
    return "$" + str(static_tag_of_ty(t))


def emit_tag_imm(st: EmitState, f: Func, v: int, t: int) -> None:
    if vreg_tagged(f, v) == 1:
        emit2(st, "movq", "$" + str(t), tag_mem(f, v))


def global_tag_eligible(m: Module, gi: int) -> int:
    # backend/impl.cpp global_tag_eligible：非 external 的 unknown 全局（入口
    # 模块）配平行 tag 字。canonical 单文件编译恒为入口模块。
    if gi < 0 or gi >= len(m.globals):
        return 0
    if extern_global_name(m.globals[gi]) == 1:
        return 0
    if gi >= len(m.global_tys):
        return 0
    if ty_is_unknown(m.global_tys[gi]) == 0:
        return 0
    return 1


def global_tag_sym(m: Module, gi: int) -> str:
    return global_sym(m, gi) + "$t"



# R56 T-COV-2：func.code → 堆闭包函数的 env 槽推断（从 asm_analysis 移入，保持
# 每段 <=1200 行；调用点在 asm.py main / pa_compiler canonical 路径）。
def mark_env_funcs(m: Module) -> None:
    # R56 T-COV-2：func.code fK 的目标函数 = 堆闭包函数，入口必须把 %r10（闭包
    # 环境）写入最后一个槽（stage0 backend/block.cpp 464；IR dump 不带 env_slot）。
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
                    # env 槽不一定是最后一个槽：stage0 compile_function_body 先分配
                    # scope vars + env，函数体降级期间还可能 new_temp_slot 追加槽
                    # （如 453 的 g：s3=unknown env、s4=int 在体里才建）。IR dump
                    # 不带 env_slot，用「unknown 类型 + 从不 store.slot」唯一候选推断
                    # （env 槽是借用，函数体只 load.slot / 取字段）。
                    cand: int = -1
                    ncand: int = 0
                    si: int = 0
                    while si < tf.n_named:
                        if tf.slot_ty[si] == "unknown":
                            stored: int = 0
                            bj: int = 0
                            while bj < len(tf.blocks):
                                ij: int = 0
                                while ij < len(tf.blocks[bj].insts):
                                    if (tf.blocks[bj].insts[ij].op == "store.slot" and
                                            tf.blocks[bj].insts[ij].sidx == si):
                                        stored = 1
                                    ij += 1
                                bj += 1
                            if stored == 0:
                                cand = si
                                ncand += 1
                        si += 1
                    if ncand != 1:
                        fail("func.code target env slot ambiguous: f" + str(t) +
                             " ncand=" + str(ncand))
                    tf.has_env = 1
                    tf.env_slot = cand
                ii += 1
            bi += 1
        i += 1
