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


