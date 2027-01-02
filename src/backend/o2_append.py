# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

# Publish one proven borrowed formal plus scalar context. A second heap
# parameter could alias the owner, so no summary is published in that case.
def strvec_reader_arg(f: Func, slot: int) -> int:
    pos: int = 0
    result: int = 0
    for p in f.params:
        pos += 1
        if p.slot == slot and p.ty == "list[str]":
            result = pos
        elif p.ty != "int" and p.ty != "bool" and p.ty != "float":
            return 0
    return result

def strvec_read_call(m: Module, op: Inst, value: int) -> bool:
    if op.func < 0 or op.func >= len(m.funcs):
        return False
    callee: Func = m.funcs[op.func]
    pos: int = callee.strvec_reader - 1
    if pos < 0 or callee.idx != op.func or len(op.uses) != len(callee.params):
        return False
    if op.uses[pos] != value:
        return False
    i: int = 0
    for u in op.uses:
        if i != pos and u == value:
            return False
        i += 1
    return True

# A later argument may read the same collection. A pinned load must be a
# real object; the list scratch descriptor may only serve an immediate read.
def strvec_pinned(f: Func, value: int, b: int, i: int) -> bool:
    if value < 0 or f.def_count[value] != 1 or f.use_count[value] != 3 or f.vtypes[value] != "str":
        return False
    code: list[Inst] = f.blocks[b].insts
    if i+1 >= len(code):
        return False
    a: Inst = code[i]
    t: Inst = code[i+1]
    if a.op != "call.rt" or a.rt != "pa_rc_inc" or t.op != "call.rt" or t.rt != "pa_rc_temp":
        return False
    if a.uses[0] != value or t.uses[0] != value:
        return False
    for bb in f.blocks:
        for op in bb.insts:
            if op.op == "call.rt" and op.rt == "pa_print_str" and op.uses[0] == value:
                return True
    return False

# Fold an owned decimal temporary into its immediate concatenation. This
# runs before register allocation: the integer must stay live to the call.
def text_decimal_pairs(f: Func, nv: int) -> None:
    if f.plan.opt2 == 0 or f.is_gen == 1 or f.is_gen_wrapper == 1:
        return
    pairs: int = 0
    for bb in f.blocks:
        for op in bb.insts:
            if op.op == "convert" and op.typ == "str":
                pairs += 1
    if pairs == 0:
        return
    count: list[int] = zero_list(nv)
    defs: list[int] = zero_list(nv)
    types: list[str] = [""] * nv
    for b in f.blocks:
        for ins in b.insts:
            if ins.dst >= 0:
                defs[ins.dst] += 1
                types[ins.dst] = ins.typ
            for v in ins.uses:
                count[v] += 1
    for body in f.blocks:
        ops: list[Inst] = body.insts
        i: int = 0
        out: list[Inst] = []
        while i < len(ops):
            conv: Inst = ops[i]
            if i+2 < len(ops) and conv.op == "convert" and conv.typ == "str" and len(conv.uses) == 1 and conv.dst >= 0:
                u: int = conv.uses[0]
                t: int = conv.dst
                hold: Inst = ops[i+1]
                add: Inst = ops[i+2]
                if (defs[u] == 1 and types[u] == "int" and defs[t] == 1 and count[t] == 2 and
                        hold.op == "call.rt" and hold.rt == "pa_rc_temp" and len(hold.uses) == 1 and hold.uses[0] == t and
                        add.op == "bin.add" and add.typ == "str" and len(add.uses) == 2 and
                        add.uses[1] == t and defs[add.uses[0]] == 1 and types[add.uses[0]] == "str"):
                    add.op = "call.rt"
                    add.rt = "pa_str_concat_i64"
                    add.uses[1] = u
                    out.append(add)
                    i += 3
                    continue
                if (defs[u] == 1 and types[u] == "int" and defs[t] == 1 and count[t] == 2 and
                        hold.op == "call.rt" and hold.rt == "pa_rc_temp" and len(hold.uses) == 1 and hold.uses[0] == t and
                        add.op == "bin.add" and add.typ == "str" and len(add.uses) == 2 and
                        add.uses[0] == t and defs[add.uses[1]] == 1 and types[add.uses[1]] == "str"):
                    add.op = "call.rt"
                    add.rt = "pa_i64_concat_str"
                    add.uses[0] = u
                    out.append(add)
                    i += 3
                    continue
                if (i+3 < len(ops) and defs[u] == 1 and types[u] == "int" and defs[t] == 1 and count[t] == 2 and
                        hold.op == "call.rt" and hold.rt == "pa_rc_temp" and len(hold.uses) == 1 and hold.uses[0] == t and
                        add.op == "const.str" and add.dst >= 0 and defs[add.dst] == 1 and types[add.dst] == "str"):
                    add2: Inst = ops[i+3]
                    if (add2.op == "bin.add" and add2.typ == "str" and len(add2.uses) == 2 and
                            add2.uses[0] == t and add2.uses[1] == add.dst):
                        add2.op = "call.rt"
                        add2.rt = "pa_i64_concat_str"
                        add2.uses[0] = u
                        out.append(add)
                        out.append(add2)
                        i += 4
                        continue
            out.append(conv)
            i += 1
        if len(out) != len(ops):
            body.insts = out

# -O2 inline list.append fast path: append directly when len < cap, elem_kind matches,
# and (for heap==1) incremental marking is inactive; otherwise fall back to pa_list_append.
# Preserve fresh_label order (appslow, appdone).

def o2_heap_from_tag(st: EmitState, f: Func, v: int, dst: str) -> None:
    # Derive heap flag (0 non-heap / 1 heap / 2 unknown) from tag (label order: h1, h2, go).
    h1: str = fresh_label(st, "hft_h1")
    h2: str = fresh_label(st, "hft_h2")
    go: str = fresh_label(st, "hft_go")
    emit2(st, "movq", tag_src(f, v), "%rax")
    emit2(st, "cmpq", "$3", "%rax")
    emit1(st, "jae", h1)
    emit1(st, "testq", "%rax, %rax")
    emit1(st, "je", h2)
    emit2(st, "movq", "$0", dst)
    emit1(st, "jmp", go)
    emit(st, h1 + ":")
    emit2(st, "movq", "$1", dst)
    emit1(st, "jmp", go)
    emit(st, h2 + ":")
    emit2(st, "movq", "$2", dst)
    emit(st, go + ":")

def gen_append_tagged_o2(st: EmitState, f: Func, ins: Inst) -> None:
    # Tagged append delegates to runtime to preserve kind2 bitmap tracking.
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), st.abi.arg_int[1])
    o2_heap_from_tag(st, f, ins.uses[1], st.abi.arg_int[2])
    emit_machine_call(st, "pa_list_append")

def gen_append_o2(st: EmitState, f: Func, ins: Inst) -> None:
    if vreg_tagged(f, ins.uses[1]) == 1:
        gen_append_tagged_o2(st, f, ins)
        return
    lr: str = st.abi.arg_int[0]
    vr: str = st.abi.arg_int[1]
    hs: str = src_mop(f, st, ins.uses[2])
    hp: list[int] = imm_parse(hs)
    heap: int = -1
    if hp[0] == 1:
        heap = hp[1]
    slow: str = fresh_label(st, "appslow")
    done: str = fresh_label(st, "appdone")
    vs: str = src_mop(f, st, ins.uses[1])
    vp: list[int] = imm_parse(vs)
    v_imm: bool = False
    vval: int = 0
    if vp[0] == 1:
        vval = vp[1]
        if vval >= -2147483648 and vval <= 2147483647:
            v_imm = True
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), lr)
    if not v_imm:
        emit2(st, "movq", vs, vr)
    emit2(st, "movq", "(" + lr + ")", "%rax")
    emit2(st, "cmpq", "8(" + lr + ")", "%rax")
    emit1(st, "jge", slow)
    # heap 0/4 check only kind; heap 1 also guards against incremental marking.
    if heap == 0 or heap == 4:
        emit2(st, "cmpq", "$" + str(heap), "24(" + lr + ")")
        emit1(st, "jne", slow)
    elif heap == 1:
        emit1(st, "cmpl", "$0, pa_gc_incr_mark_fast(%rip)")
        emit1(st, "jne", slow)
        emit2(st, "cmpq", "$1", "24(" + lr + ")")
        emit1(st, "jne", slow)
    else:
        # Fallback guard for non-0/1/4 or non-constant heap values.
        emit2(st, "cmpq", "$0", "32(" + lr + ")")
        emit1(st, "jne", slow)
        emit1(st, "cmpl", "$0, pa_gc_incr_mark_fast(%rip)")
        emit1(st, "jne", slow)
        if heap == 0 or heap == 1 or heap == 4:
            emit2(st, "cmpq", "$" + str(heap), "24(" + lr + ")")
            emit1(st, "jne", slow)
        else:
            emit2(st, "cmpq", "$2", "24(" + lr + ")")
            emit1(st, "jae", slow)
            if heap != 2:
                emit2(st, "movq", hs, "%r10")
                emit2(st, "cmpq", "24(" + lr + ")", "%r10")
                emit1(st, "jne", slow)
    emit2(st, "movq", "16(" + lr + ")", "%r10")
    if v_imm:
        emit2(st, "movq", "$" + str(vval), "(%r10,%rax,8)")
    else:
        emit2(st, "movq", vr, "(%r10,%rax,8)")
    emit1(st, "incq", "(" + lr + ")")
    so: list[str] = cold_begin(st, done)
    emit(st, slow + ":")
    if v_imm:
        emit2(st, "movq", "$" + str(vval), vr)
    emit2(st, "movq", hs, st.abi.arg_int[2])
    emit_machine_call(st, "pa_list_append")
    cold_end(st, so, done)


# A key borrowed from an indexed sequence often recurs by identity. A
# freshly concatenated string usually needs content comparison instead.
def indexed_str_key(st: EmitState, f: Func, ins: Inst) -> bool:
    if (st.cur_pos < 4 or len(ins.uses) != 4 or ins.dst >= 0 or f.types.tagged == 1 or
            f.vtypes[ins.uses[0]] != "dict[str, int]" or f.vtypes[ins.uses[1]] != "str" or
            f.vtypes[ins.uses[2]] != "int" or f.vtypes[ins.uses[3]] != "int"):
        return False
    k: int = st.cur_pos
    rows: list[Inst] = st.cur_insts
    key: Inst = rows[k-1]
    data: Inst = rows[k-2]
    save: Inst = rows[k-3]
    read: Inst = rows[k-4]
    if key.op != "load.slot" or key.dst != ins.uses[1] or data.op != "load.slot" or data.dst != ins.uses[0]:
        return False
    if read.op != "index.get.unchecked" or len(read.uses) != 2 or read.uses[0] < 0 or read.typ != "str":
        return False
    if f.vtypes[read.uses[0]] != "list[str]" or not word_store(save, key.sidx, read.dst):
        return False
    return True


# First probe of an ordinary dict[str, int] update. Keep all ABI arguments
# live for the existing helper. Only a resident pointer-identical key can
# bypass hashing and equality; a hit mutates no ownership or version data.
def emit_str_bump(st: EmitState) -> None:
    miss: str = fresh_label(st, "bump_probe")
    done: str = fresh_label(st, "bump_hit")
    a0: str = st.abi.arg_int[0]
    a1: str = st.abi.arg_int[1]
    a3: str = st.abi.arg_int[3]
    # rt_internal.h: normal entry stride 32, index stores (entry+1) in
    # the low 24 bits. nent rejects both empty and tombstone encodings.
    emit2(st, "testl", "$2", "96(" + a0 + ")")
    emit1(st, "jz", miss)
    emit2(st, "cmpl", "$0", "100(" + a0 + ")")
    emit1(st, "jne", miss)
    emit2(st, "movl", "36(" + a0 + ")", "%eax")
    emit1(st, "decl", "%eax")
    emit1(st, "js", miss)
    emit2(st, "andl", "16(" + a1 + ")", "%eax")
    emit2(st, "movq", "16(" + a0 + ")", "%r10")
    emit2(st, "movl", "(%r10,%rax,4)", "%eax")
    emit2(st, "andl", "$16777215", "%eax")
    emit1(st, "decl", "%eax")
    emit2(st, "cmpl", "40(" + a0 + ")", "%eax")
    emit1(st, "jae", miss)
    emit2(st, "shlq", "$5", "%rax")
    emit2(st, "addq", "8(" + a0 + ")", "%rax")
    emit2(st, "cmpq", a1, "8(%rax)")
    emit1(st, "jne", miss)
    emit2(st, "addq", a3, "16(%rax)")
    emit1(st, "jmp", done)
    emit(st, miss + ":")
    emit_machine_call(st, "pa_dict_bump_str")
    emit(st, done + ":")


# A single decimal digit has an immortal canonical representation. Keep
# the ordinary list, but append complete periods using consecutive entries
# in the character table. Never pass the current allocated capacity.
def try_digit_period(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> bool:
    if st.abi.win64 == 1 and ("%rsi" in f.saved_regs or "%rdi" in f.saved_regs):
        return False
    a: list[Inst] = b.insts
    if len(a) != 9 or a[2].op != "bin.mod" or a[3].op != "convert" or a[8].op != "jump":
        return False
    obj: int = a[0].sidx
    j: int = a[1].sidx
    cond: int = a[8].tgt
    h: list[int] = count_header(f, cond)
    if len(h) == 0 or h[0] != j or h[2] != bi or h[3] == bi or cond == bi:
        return False
    if fold_slot_ok(f, j, "int") == 0 or fold_slot_ok(f, obj, "list[str]") == 0:
        return False
    if not word_load(a[0], obj, "list[str]") or not word_load(a[1], j, "int"):
        return False
    if a[2].typ != "int" or len(a[2].uses) != 2 or a[2].uses[0] != a[1].dst:
        return False
    if a[3].typ != "str" or len(a[3].uses) != 1 or a[3].uses[0] != a[2].dst:
        return False
    app: Inst = a[4]
    if app.op != "call.rt" or app.rt != "pa_list_append" or len(app.uses) != 3 or app.dst >= 0:
        return False
    if (app.uses[0] != a[0].dst or app.uses[1] != a[3].dst or app.uses[2] < 0 or
            f.def_count[app.uses[2]] != 1 or f.cdef_val[app.uses[2]] != 1):
        return False
    if a[2].uses[1] < 0 or not count_increment(f, a, j, cond) or not vec_c_func_gate_ok(m, f):
        return False
    width: int = f.cdef_val[a[2].uses[1]]
    if (f.def_count[a[2].uses[1]] != 1 or width < 2 or width > 10 or
            not word_loop_local(f, a) or not word_loop_local(f, f.blocks[cond].insts)):
        return False
    limit: int = h[1]
    if limit < 0 or f.def_count[limit] != 1 or f.vtypes[limit] != "int" or f.def_block[limit] in [bi, cond]:
        return False
    bound: str = src_mop(f, st, limit)
    cursor: str = slot_mop(f, j)
    if bound == "" or vec_scratch_unsafe(bound) == 1 or bound == cursor or slot_mop(f, obj) == cursor:
        return False
    slow: str = fresh_label(st, "digit_slow")
    loop: str = fresh_label(st, "digit_period")
    emit2(st, "movq", cursor, "%rsi")
    emit2(st, "testq", "%rsi", "%rsi")
    emit1(st, "jne", slow)
    emit2(st, "movq", bound, "%rcx")
    emit2(st, "cmpq", "$" + str(width), "%rcx")
    emit1(st, "jl", slow)
    emit2(st, "movq", slot_mop(f, obj), "%rdi")
    emit2(st, "cmpq", "$1", "24(%rdi)")
    emit1(st, "jne", slow)
    emit2(st, "cmpl", "$0", "pa_gc_incr_mark_fast(%rip)")
    emit1(st, "jne", slow)
    emit2(st, "movq", "8(%rdi)", "%rax")
    emit2(st, "subq", "(%rdi)", "%rax")
    emit2(st, "cmpq", "%rcx", "%rax")
    emit1(st, "jl", slow)
    emit2(st, "movq", "16(%rdi)", "%rdx")
    emit2(st, "movq", "(%rdi)", "%rax")
    emit2(st, "leaq", "(%rdx,%rax,8)", "%rdx")
    emit(st, loop + ":")
    for k in range(width):
        emit2(st, "movq", "pa_char_tab+" + str((48+k)*8) + "(%rip)", "%rax")
        emit2(st, "movq", "%rax", str(k*8) + "(%rdx,%rsi,8)")
    emit2(st, "addq", "$" + str(width), "%rsi")
    emit2(st, "subq", "$" + str(width), "%rcx")
    emit2(st, "cmpq", "$" + str(width), "%rcx")
    emit1(st, "jge", loop)
    emit2(st, "addq", "%rsi", "(%rdi)")
    emit2(st, "movq", "%rsi", cursor)
    emit1(st, "jmp", block_label(f.idx, cond))
    emit(st, slow + ":")
    return True


def reserve_word_load(x: Inst, slot: int, gidx: int, ty: str) -> bool:
    if slot >= 0:
        return word_load(x, slot, ty)
    return gidx >= 0 and x.op == "load.global" and x.gidx == gidx and x.typ == ty and x.dst >= 0


# A bounded capacity hint only. The list starts empty; it can still grow.
def text_reserve_hint(f: Func, st: EmitState, ins: Inst) -> int:
    if f.plan.opt2 == 0 or len(ins.typ) < 6 or ins.typ[0:5] != "list[" or len(ins.uses) != 0 or ins.dst < 0:
        return len(ins.uses)
    list_ty: str = ins.typ
    i: int = st.cur_pos + 1
    body: list[Inst] = st.cur_insts
    if i >= len(body):
        return 0
    obj_slot: int = -1
    obj_g: int = -1
    if body[i].op == "store.slot" and word_store(body[i], body[i].sidx, ins.dst):
        obj_slot = body[i].sidx
        i += 1
    elif (body[i].op == "load.slot" and body[i].sidx >= 0 and body[i].typ == list_ty and
            i + 1 < len(body) and body[i+1].op == "store.slot" and
            body[i+1].sidx == body[i].sidx and len(body[i+1].uses) == 1 and
            body[i+1].uses[0] == ins.dst):
        obj_slot = body[i].sidx
        i += 2
    elif (body[i].op == "load.global" and body[i].gidx >= 0 and body[i].typ == list_ty and
            i + 1 < len(body) and body[i+1].op == "store.global" and
            body[i+1].gidx == body[i].gidx and len(body[i+1].uses) == 1 and
            body[i+1].uses[0] == ins.dst):
        obj_g = body[i].gidx
        i += 2
    elif (body[i].op == "store.global" and body[i].gidx >= 0 and
            len(body[i].uses) == 1 and body[i].uses[0] == ins.dst):
        obj_g = body[i].gidx
        i += 1
    else:
        return 0
    last: Inst = body[len(body)-1]
    if last.op != "jump":
        return 0
    head: list[int] = count_header(f, last.tgt)
    if len(head) == 0 or head[2] < 0 or head[2] >= len(f.blocks):
        return 0
    items: list[Inst] = f.blocks[head[2]].insts
    if head[1] < 0 or len(items) > 32:
        return 0
    for at in range(1, len(items)):
        call: Inst = items[at]
        if call.op == "call.rt" and call.rt == "pa_list_append" and len(call.uses) == 3:
            for q in range(at):
                if reserve_word_load(items[q], obj_slot, obj_g, list_ty) and items[q].dst == call.uses[0]:
                    size: int = f.cdef_val[head[1]]
                    if f.def_count[head[1]] == 1 and 8 < size and size <= 1024:
                        return size
    if list_ty == "list[str]" and len(items) == 7 and items[2].op == "index.get" and items[2].typ == "str" and items[6].op == "branch":
        arm: int = items[6].tgt
        if arm >= 0 and arm < len(f.blocks):
            hit: list[Inst] = f.blocks[arm].insts
            if len(hit) >= 3 and hit[1].rt == "pa_list_append":
                if obj_slot >= 0:
                    if hit[0].sidx == obj_slot:
                        return 64
                elif reserve_word_load(hit[0], obj_slot, obj_g, list_ty):
                    return 64
    return 0


# Batch the proven ASCII diamond up to a unit-stride backedge. The source
# character slot receives the last original character, not the replacement.
def char_run(st: EmitState, f: Func, b: Block, hit: list[Inst], key: int, literal: str) -> None:
    a: list[Inst] = b.insts
    inc: int = hit[2].tgt
    if inc < 0 or inc >= len(f.blocks):
        return
    bump: list[Inst] = f.blocks[inc].insts
    if len(bump) != 4 or not word_loop_local(f, bump):
        return
    cond: int = bump[3].tgt
    h: list[int] = count_header(f, cond)
    j: int = a[1].sidx
    if len(h) == 0 or h[0] != j or h[2] != b.blk or h[3] == b.blk or not count_increment(f, bump, j, cond):
        return
    if not word_loop_local(f, f.blocks[cond].insts) or a[0].sidx == a[3].sidx:
        return
    v: int = h[1]
    if v < 0 or f.def_count[v] != 1 or f.vtypes[v] != "int" or f.def_block[v] in [inc, cond, b.blk, a[6].tgt, a[6].tgt2]:
        return
    limit: str = src_mop(f, st, v)
    if vec_scratch_unsafe(limit) == 1 or limit in ["%r10", "%r11"]:
        return
    homes: list[str] = [limit, literal]
    for s in [a[0].sidx, j, a[3].sidx, hit[0].sidx]:
        loc: str = slot_mop(f, s)
        if loc in homes or loc in ["%r10", "%r11"] or vec_func_slot_addressed(f, s):
            return
        homes.append(loc)
    one: str = fresh_label(st, "char_single")
    loop: str = fresh_label(st, "char_run")
    # At this point the ordinary path has checked the index, encoding,
    # target kind, marking phase and capacity for at least one append.
    emit2(st, "movq", limit, "%rax")
    emit2(st, "cmpq", "%rax", "(%rdi)")
    emit1(st, "jl", one)
    emit2(st, "subq", "%rsi", "%rax")
    emit1(st, "jo", one)
    emit2(st, "cmpq", "$2", "%rax")
    emit1(st, "jl", one)
    emit2(st, "movq", "8(%rdx)", "%r10")
    emit2(st, "subq", "%rcx", "%r10")
    emit2(st, "cmpq", "%rax", "%r10")
    # Stop at the next growth point. The real header and the original
    # checked append handle capacity changes, including GC transitions.
    emit2(st, "cmovlq", "%r10", "%rax")
    emit2(st, "addq", "%rax", "(%rdx)")
    emit2(st, "movq", "24(%rdi)", "%rdi")
    emit2(st, "movq", "16(%rdx)", "%rdx")
    emit2(st, "subq", "%rsi", "%rcx")
    emit2(st, "leaq", "(%rdx,%rcx,8)", "%rdx")
    emit2(st, "leaq", "(%rax,%rsi)", "%rcx")
    emit2(st, "leaq", "pa_char_tab(%rip)", "%r10")
    emit(st, loop + ":")
    emit2(st, "movzbq", "(%rdi,%rsi)", "%rax")
    emit2(st, "cmpq", "$" + str(ord(f.cstr_txt[key])), "%rax")
    emit2(st, "movq", "(%r10,%rax,8)", "%rax")
    emit2(st, "cmoveq", literal, "%rax")
    emit2(st, "movq", "%rax", "(%rdx,%rsi,8)")
    emit1(st, "incq", "%rsi")
    emit2(st, "cmpq", "%rcx", "%rsi")
    emit1(st, "jl", loop)
    emit2(st, "movzbq", "-1(%rdi,%rsi)", "%rax")
    emit2(st, "movq", "(%r10,%rax,8)", "%rax")
    emit2(st, "movq", "%rax", homes[4])
    emit2(st, "movq", "%rsi", homes[3])
    emit1(st, "jmp", block_label(f.idx, cond))
    emit(st, one + ":")


# A one-character replacement diamond: c = text[i]; append either c or
# a constant. Keep the ordinary get/compare/append blocks as the only miss
# path, including UTF-8 decoding, negative indices, GC barriers and growth.
def try_ascii_append(st: EmitState, m: Module, f: Func, b: Block) -> bool:
    if st.abi.win64 == 1 and ("%rsi" in f.saved_regs or "%rdi" in f.saved_regs):
        return False
    a: list[Inst] = b.insts
    if len(a) != 7 or a[2].op != "index.get" or a[2].typ != "str" or a[5].op not in ["cmp.eq", "cmp.ne"]:
        return False
    if not vec_c_func_gate_ok(m, f) or a[0].op != "load.slot" or a[0].typ != "str":
        return False
    if a[1].op != "load.slot" or a[1].typ != "int" or len(a[2].uses) != 2:
        return False
    if a[2].uses[0] != a[0].dst or a[2].uses[1] != a[1].dst or a[3].op != "store.slot":
        return False
    if len(a[3].uses) != 1 or a[3].uses[0] != a[2].dst or a[4].op != "load.slot" or a[4].sidx != a[3].sidx:
        return False
    key: int = other_operand(a[5], a[4].dst)
    if key < 0 or a[6].op != "branch":
        return False
    if len(a[6].uses) != 1 or a[6].uses[0] != a[5].dst:
        return False
    yes: int = a[6].tgt if a[5].op == "cmp.eq" else a[6].tgt2
    no: int = a[6].tgt2 if a[5].op == "cmp.eq" else a[6].tgt
    if yes < 0 or yes >= len(f.blocks) or no < 0 or no >= len(f.blocks):
        return False
    hit: list[Inst] = f.blocks[yes].insts
    other: list[Inst] = f.blocks[no].insts
    if len(hit) != 3 or len(other) != 4 or hit[2].op != "jump" or other[3].op != "jump" or hit[2].tgt != other[3].tgt:
        return False
    if hit[0].op != "load.slot" or other[0].op != "load.slot" or hit[0].sidx != other[0].sidx:
        return False
    if other[1].op != "load.slot" or other[1].sidx != a[3].sidx:
        return False
    for call in [hit[1], other[2]]:
        if call.op != "call.rt" or call.rt != "pa_list_append" or len(call.uses) != 3:
            return False
        if call.uses[2] < 0 or f.def_count[call.uses[2]] != 1 or f.cdef_val[call.uses[2]] != 1 or call.dst >= 0:
            return False
    if hit[1].uses[0] != hit[0].dst or other[2].uses[0] != other[0].dst or other[2].uses[1] != other[1].dst:
        return False
    for block in [a, hit, other]:
        for item in block:
            if item.dst >= 0 and not single_use_in_block(f, item.dst):
                return False
    repl: int = hit[1].uses[1]
    for v in [key, repl]:
        if not machine_unique_def(f, v) or f.vtypes[v] != "str" or f.cstr_len[v] != 1:
            return False
    for s in [a[0].sidx, a[1].sidx, a[3].sidx, hit[0].sidx]:
        if s < 0 or s >= f.n_named or f.pin_entry[s] != "" or vec_scratch_unsafe(slot_mop(f, s)) != 0:
            return False
    if f.slot_ty[hit[0].sidx] != "list[str]" or f.slot_ty[a[3].sidx] != "str":
        return False
    literal: str = src_mop(f, st, repl)
    if vec_scratch_unsafe(literal) == 1 or literal == "%r10" or literal == "%r11":
        return False
    slow: str = fresh_label(st, "char_map_slow")
    emit2(st, "movq", slot_mop(f, a[0].sidx), "%rdi")
    emit2(st, "movq", slot_mop(f, a[1].sidx), "%rsi")
    emit2(st, "movq", "(%rdi)", "%rax")
    emit2(st, "cmpq", "%rax", "%rsi")
    emit1(st, "jae", slow)
    emit2(st, "cmpq", "8(%rdi)", "%rax")
    emit1(st, "jne", slow)
    emit2(st, "movq", slot_mop(f, hit[0].sidx), "%rdx")
    emit2(st, "movq", "(%rdx)", "%rcx")
    emit2(st, "cmpq", "8(%rdx)", "%rcx")
    emit1(st, "jge", slow)
    emit2(st, "cmpq", "$1", "24(%rdx)")
    emit1(st, "jne", slow)
    emit2(st, "cmpl", "$0", "pa_gc_incr_mark_fast(%rip)")
    emit1(st, "jne", slow)
    char_run(st, f, b, hit, key, literal)
    emit2(st, "movq", "24(%rdi)", "%rdi")
    emit2(st, "movzbq", "(%rdi,%rsi)", "%rax")
    emit2(st, "leaq", "pa_char_tab(%rip)", "%r10")
    emit2(st, "movq", "(%r10,%rax,8)", "%rdi")
    emit2(st, "movq", "%rdi", slot_mop(f, a[3].sidx))
    emit2(st, "cmpq", "$" + str(ord(f.cstr_txt[key])), "%rax")
    emit2(st, "cmoveq", literal, "%rdi")
    emit2(st, "movq", "16(%rdx)", "%rsi")
    emit2(st, "movq", "%rdi", "(%rsi,%rcx,8)")
    emit1(st, "incq", "(%rdx)")
    emit1(st, "jmp", block_label(f.idx, hit[2].tgt))
    emit(st, slow + ":")
    return True
