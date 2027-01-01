# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


# Introsort matching libstdc++ std::sort element ordering.
SORT_THRESHOLD: int = 16


def srt_cmp(s: list[int], e: list[int], a: int, b: int) -> bool:
    if s[a] != s[b]:
        return s[a] < s[b]
    return e[a] < e[b]


def srt_swap(idx: list[int], i: int, j: int) -> None:
    t: int = idx[i]
    idx[i] = idx[j]
    idx[j] = t


def srt_unguarded_linear_insert(idx: list[int], s: list[int], e: list[int], last: int) -> None:
    value: int = idx[last]
    nxt: int = last - 1
    while srt_cmp(s, e, value, idx[nxt]):
        idx[last] = idx[nxt]
        last = nxt
        nxt -= 1
    idx[last] = value


def srt_insertion_sort(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> None:
    if first == last:
        return
    i: int = first + 1
    while i != last:
        if srt_cmp(s, e, idx[i], idx[first]):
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


# Introsort depth fallback: __partial_sort via heap operations to match libstdc++ order.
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



# Shadow tags for unknown values:
#
# Unknown values are 8-byte words with parallel tag words for slots/vregs/globals;
# UNK(0) falls back to probing. Enabled when AnyArith/AnyCmp/AnyNeg/AnyBigBinary/AnyInvert appear
# or when type_tags is on.
#
def tags_on(m: Module) -> int:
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
    # True for missing/unknown type text ("") is reserved for empty holes.
    return t == "unknown"


def tag_off_str(f: Func, w: int) -> str:
    return f.machine.tags[w].text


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
    # ptag_param (non-type_tags): only unknown parameter slots occupy a tag word.
    s: int = p.slot
    if s < 0 or s >= len(f.slot_ty):
        return False
    return f.slot_ty[s] == "unknown"


def fn_ptag_words(m: Module, f: Func) -> int:
    # func_ptag_words: 0 when disabled or for generators; type_tags uses one word per param,
    # otherwise count of unknown parameter slots.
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
    # func_ret_tag: carry unknown return tag in %rdx (disabled for generators).
    if f.is_gen == 1 or tags_on(m) == 0:
        return False
    if ty_is_unknown(f.ret):
        return True
    return False


def call_ptag_words_direct(m: Module, ins: Inst) -> int:
    # call_ptag_words (CallDirect): 0 when disabled, generator, or arity mismatch.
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
    # emit_ptag_entry: plain entry clears %r11 and jumps; $pt entry enters directly.
    # Preserve unindented raw fallback jumps and standalone labels.
    emit1(st, "xorl", "%r11d, %r11d")
    emit(st, "jmp .Lf" + str(f.idx) + "$pb")
    emit(st, ".Lf" + str(f.idx) + "$pt:")
    emit(st, ".Lf" + str(f.idx) + "$pb:")


def emit_ptag_param_load(st: EmitState, f: Func) -> None:
    # emit_ptag_param_load: %r11==0 keeps UNK fallback; type_tags reads pa_ptag_in side channel.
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
    # emit_ptag_array: tag array follows stack args (base = 8 * stack_args).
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
    # type_tags side channel: %r10 pointer, length in pa_ptag_len (clear pair when untagged).
    abi_ptag_set_pre(st, ptw, base)


def emit_ptag_call_post(st: EmitState) -> None:
    # Clear side channel unconditionally after call.
    abi_ptag_clear_post(st)


def emit_ret_tag(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # emit_ret_tag: carry unknown return tag in %rdx (0/UNK for void or float returns).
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
    # tag_src: read tag word if present, else derive constant tag from static type.
    if vreg_tagged(f, v) == 1:
        return tag_mem(f, v)
    t: str = f.vtypes[v] if v >= 0 and v < len(f.vtypes) else ""
    return "$" + str(static_tag_of_ty(f.types, t))


def emit_tag_imm(st: EmitState, f: Func, v: int, t: int) -> None:
    if vreg_tagged(f, v) == 1:
        emit2(st, "movq", "$" + str(t), tag_mem(f, v))


def global_tag_eligible(m: Module, gi: int) -> bool:
    # Non-external unknown globals in the entry module carry a parallel tag word.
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



# Infer closure env_slot from func.code targets (env_slot is usually the last/only unstored unknown slot).
def mark_env_funcs(m: Module) -> None:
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
                    # Prefer explicit env_slot handoff channel; fall back to unique candidate inference for raw IR.
                    if t < len(m.env_slots) and m.env_slots[t] >= 0:
                        if m.env_slots[t] >= tf.n_named:
                            fail("func.code target env slot out of range: f" + str(t))
                        tf.has_env = 1
                        tf.env_slot = m.env_slots[t]
                        ii += 1
                        continue
                    # env_slot may not be last (temp slots added later); infer as unique never-stored unknown slot.
                    cand: int = -1
                    ncand: int = 0
                    cands: list[int] = []
                    si: int = 0
                    while si < tf.n_named:
                        if tf.slot_ty[si] == "unknown":
                            # Exclude parameter slots from env_slot candidates.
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
                        # Narrow generator wrapper env_slot to the unique non-param unknown slot referenced by gen.set.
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


# Infer DictTryGet value-output stack slot from try_get + branch + T-arm load.slot shape.
# Output slot has no store.slot, a single load.slot in the T arm, and matches dict value type;
# fail closed if ambiguous.
# fuse_dict_tryget):
#   B: %c = call.rt pa_dict_try_get(%d, %k)   ; idx = S (fn.new_slot(get.ty))
#   B: branch %c, T, F
#   T: ... %v = load.slot sS ...
#
# st.cur_block and st.cur_pos belong to the same emission stream.


def slot_home_mop(f: Func, s: int) -> str:
    # Stack home address ignoring register promotion (runtime writes the memory slot directly).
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
    # "dict[K, V]" -> V (split on top-level comma; "" if not dict).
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
    # Match try_get + branch + T-arm load.slot shape to recover output slot S.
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
    # lru_cache form: recover unique 0-store/1-load slot matching merged value type.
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
    # dict.setdefault DictTryGet form: recover output slot S from fixed shape.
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
    # Add arm: 3rd arg of pa_dict_set is the default value vreg.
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
    # Emit DictTryGet: found in %rax (bool), value written directly to frame slot via leaq 3rd arg.
    # (inline_strdict_ && strdict_fast_shape(ty_of(args[0]))).
    sidx: int = dict_tryget_slot(f, st.cur_block, st.cur_pos)
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), st.abi.arg_int[1])
    emit2(st, "leaq", slot_home_mop(f, sidx), st.abi.arg_int[2])
    callee: str = "pa_dict_try_get"
    aty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if strdict_fast_shape(aty):
        callee = "pa_dict_try_get_str"
    emit_machine_call(st, callee)
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        d: str = dst_mop(f, st, ins.dst)
        if d != "%rax":
            emit2(st, "movq", "%rax", d)
    # Derive slot tag on probe hit when tags are enabled (no-op otherwise).
    if slot_tagged(f, sidx):
        emit2(st, "movq", slot_home_mop(f, sidx), st.abi.arg_int[0])
        emit_machine_call(st, "pa_any_load_tag")
        emit2(st, "movq", "%rax", slot_tag_mem(f, sidx))


# Heap truthiness for un.not on container/str operands.
def gen_un_not_heap(st: EmitState, f: Func, ins: Inst) -> None:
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
    # Keep live heap index when any vreg is bare unknown or directly contains unknown element type.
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
    # Prologue ptag handling: clear side channel when no tagged params, else load param tags.
    if m.types.tagged == 1 and fn_ptag_words(m, f) == 0:
        abi_ptag_clear_r11_safe(st)
    if fn_ptag_words(m, f) > 0:
        emit_ptag_param_load(st, f)


def emit_ptag_array_direct(st: EmitState, m: Module, f: Func, ins: Inst,
                           locs: list[list[int]]) -> int:
    # Direct-call tag array length (-1 when untagged).
    ptw: int = call_ptag_words_direct(m, ins)
    if ptw == 0:
        return -1
    return emit_ptag_array(st, m, f, ins, locs)


def emit_call_direct_abi(st: EmitState, m: Module, f: Func, ins: Inst,
                         base: int) -> None:
    # Direct-call tag ABI: pa_ptag_in side channel (type_tags) or %r11 array + $pt entry.
    ptw: int = call_ptag_words_direct(m, ins)
    if m.types.tagged == 1:
        emit_ptag_call_pre(st, ptw, base)
        emit_machine_call(st, entry_ref(m.plan, ins.func))
        emit_ptag_call_post(st)
    elif ptw > 0:
        emit2(st, "leaq", str(base) + "(%rsp)", "%r11")
        emit_machine_call(st, ".Lf" + str(ins.func) + "$pt")
    elif ins.func == f.idx and f.self_chk_body != "":
        emit_machine_call(st, f.self_chk_body)
    elif ins.func == f.idx and f.self_body != "" and len(ins.uses) == 1:
        done: str = fresh_label(st, "self_leaf")
        emit2(st, "movq", st.abi.arg_int[0], "%rax")
        emit2(st, "cmpq", f.self_limit, "%rax")
        emit1(st, f.self_jcc, done)
        emit_machine_call(st, f.self_body)
        emit(st, done + ":")
    else:
        emit_machine_call(st, entry_ref(m.plan, ins.func))


def emit_call_dst_tag_direct(st: EmitState, m: Module, f: Func, ins: Inst,
                             dty: str) -> None:
    # Unknown return tag arrives in %rdx.
    if (vreg_tagged(f, ins.dst) == 1 and ty_is_unknown(dty) and
            ins.func >= 0 and ins.func < len(m.funcs) and
            func_ret_tag(m, m.funcs[ins.func])):
        emit2(st, "movq", "%rdx", tag_mem(f, ins.dst))


# Tagged variants of type-introspection runtime calls (type_tags); returns 1 if emitted.
# Static-to-unknown None normalization preserves source static tag (tuple/set/bytes/class).
def gen_dyn_from_optional_tagged(st: EmitState, m: Module, f: Func, ins: Inst) -> bool:
    if not (ins.rt == "pa_dyn_from_optional" and m.tags_on == 1 and ins.dst >= 0 and
            vreg_tagged(f, ins.dst) == 1 and len(ins.uses) == 1):
        return False
    first: int = st.abi.win64
    abi_emit_int_arg(st, first, src_mop(f, st, ins.uses[0]))
    s0: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    abi_emit_int_arg(st, first + 1, "$" + str(static_tag_of_ty(f.types, ty_strip_optional(s0))))
    abi_call_pair(st, "pa_dyn_from_optional_t")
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
        emit_machine_call(st, "pa_any_type_is")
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
        emit_machine_call(st, "pa_any_dict_items")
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
        emit_machine_call(st, "pa_repr_any_t")
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            d2: str = dst_mop(f, st, ins.dst)
            if d2 != "%rax":
                emit2(st, "movq", "%rax", d2)
        return True
    if rt == "pa_print_any_repr" and len(ins.uses) == 1:
        emit2(st, "movq", src_mop(f, st, u0), st.abi.arg_int[0])
        emit2(st, "movq", tag_src(f, u0), st.abi.arg_int[1])
        emit_machine_call(st, "pa_print_any_repr_t")
        return True
    if rt == "pa_any_iter_list" and len(ins.uses) == 1:
        emit2(st, "movq", src_mop(f, st, u0), st.abi.arg_int[0])
        emit2(st, "movq", tag_src(f, u0), st.abi.arg_int[1])
        emit_machine_call(st, "pa_any_iter_list_t")
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            d3: str = dst_mop(f, st, ins.dst)
            if d3 != "%rax":
                emit2(st, "movq", "%rax", d3)
        return True
    return False


def emit_indirect_ptag(st: EmitState, f: Func, ins: Inst) -> int:
    # type_tags indirect call tag array from static function signature (skip on float/vararg/arities).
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
    # gen_rc_unknown_tagged: tag==0 falls back to pa_rc_*_unknown; tags 3..5/>=8 call pa_rc_*;
    # tags 6/7 (NONE/BOOL) are non-heap and skip (avoids dec on 0/1).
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
    emit_machine_call(st, fast)
    emit1(st, "jmp", done)
    emit(st, fb + ":")
    emit2(st, "movq", src_mop(f, st, v), st.abi.arg_int[0])
    emit_machine_call(st, ins.rt)
    emit(st, done + ":")

# Attach debug_origin metadata from --opt pipeline to emitted asm instructions.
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
    # Reconstruct Inst::raw_data_base: skip +16 data dereference when base points directly to raw data.
    # Matches field.get off=16 (int <- list[...]) feeding a cache slot written only by such loads.
    #   %d = field.get %list+16; store.slot s, %d; %p = load.slot s
    #   ...  index.{get,set}.unchecked %p[...]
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
