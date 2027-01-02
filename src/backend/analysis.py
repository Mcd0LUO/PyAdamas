# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
class MachineOrder:
    # Scratch bitsets belong to one instruction order; solving consumes use.
    def __init__(self, nb: int) -> None:
        self.block_start: list[int] = zero_list(nb)
        self.blk_use: list[list[int]] = []
        self.blk_def: list[list[int]] = []
        self.active_words: list[list[int]] = []
        self.total_pos: int = 0


def machine_unique_def(f: Func, v: int) -> bool:
    return v >= 0 and v < len(f.def_count) and f.def_count[v] == 1


def scan_machine_order(f: Func) -> MachineOrder:
    nv: int = f.nv
    nb: int = len(f.blocks)
    nw: int = (nv + 31) >> 5
    use_count: list[int] = zero_list(nv)
    def_pos: list[int] = neg_list(nv)
    def_count: list[int] = zero_list(nv)
    def_block: list[int] = neg_list(nv)
    first_use: list[int] = big_list(nv)
    last_use: list[int] = neg_list(nv)
    order: MachineOrder = MachineOrder(nb)
    block_start: list[int] = order.block_start
    blk_use: list[list[int]] = order.blk_use
    blk_def: list[list[int]] = order.blk_def
    active_words: list[list[int]] = order.active_words
    b: int = 0
    while b < nb:
        blk_use.append(zero_list(nw))
        blk_def.append(zero_list(nw))
        active_words.append([])
        b += 1
    pos: int = 0
    b = 0
    while b < nb:
        block_start[b] = pos
        db: list[int] = blk_def[b]
        ub: list[int] = blk_use[b]
        for ins in f.blocks[b].insts:
            for u in ins.uses:
                if u < 0:
                    continue
                use_count[u] += 1
                if pos < first_use[u]:
                    first_use[u] = pos
                last_use[u] = pos
                uw: int = u >> 5
                um: int = 1 << (u & 31)
                if (db[uw] & um) == 0:
                    if ub[uw] == 0:
                        active_words[b].append(uw)
                    ub[uw] = ub[uw] | um
            if ins.dst >= 0:
                def_pos[ins.dst] = pos
                def_block[ins.dst] = b
                def_count[ins.dst] += 1
                dw: int = ins.dst >> 5
                db[dw] = db[dw] | (1 << (ins.dst & 31))
            pos += 1
        b += 1
    f.use_count = use_count
    f.def_count = def_count
    f.def_pos = def_pos
    f.def_block = def_block
    f.first_use = first_use
    f.last_use = last_use
    order.total_pos = pos
    return order


def analyze_func(m: Module, f: Func) -> None:
    nv: int = analyze_liveness(m, f)
    analyze_slot_regs(m, f, nv)
    analyze_frame(m, f)



def layout_stack_frame(f: Func) -> None:
    # At SysV entry the return address already occupies one word. O2 may
    # change n_saved; both paths must round the same complete frame.
    total: int = f.n_named + f.n_vreg_slots + f.n_tag_words + f.rec_words
    layout_stack_words(f, total)


def layout_stack_words(f: Func, total: int) -> None:
    machine_layout(f, total)


def slot_mop(f: Func, s: int) -> str:
    if s < 0 or s >= f.n_named:
        fail("slot index out of range: " + str(s))
    return f.machine.slots[s].text

def vreg_mop(f: Func, v: int) -> str:
    if v < 0 or v >= f.nv:
        fail("vreg index out of range: " + str(v))
    return f.machine.vregs[v].text

def src_mop(f: Func, st: EmitState, v: int) -> str:
    if v < 0:
        return "$0"
    if v >= f.nv:
        fail("vreg index out of range: " + str(v))
    if st.cv_gen[v] == st.gen:
        return st.cv_str[v]
    if st.alias_gen[v] == st.gen:
        return st.alias[v]
    if v < len(f.gimm_val) and f.gimm_val[v] != BIG and machine_unique_def(f, v):
        return "$" + str(f.gimm_val[v])
    return f.machine.vregs[v].text

def dst_mop(f: Func, st: EmitState, v: int) -> str:
    if st.dst_loc != "":
        return st.dst_loc
    if v < 0:
        return "%rax"
    return vreg_mop(f, v)

def is_mem(opnd: str) -> bool:
    if opnd == "":
        return False
    c: str = opnd[0]
    if c in ("%", "$"):
        return False
    return True

def emit(st: EmitState, s: str) -> None:
    st.out.append(s)

def emit2(st: EmitState, mn: str, a: str, b: str) -> None:
    if mn == "movq":
        st.out.append("\tmovq " + a + ", " + b)
        if a == "%rax":
            st.rax_store_end = len(st.out)
            st.rax_store_dst = b
    else:
        st.out.append("\t" + mn + " " + a + ", " + b)

def emit1(st: EmitState, mn: str, a: str) -> None:
    if st.in_step and mn.startswith("j"):
        st.steps[len(st.steps) - 1].jumps.append(mn + " " + a)
    st.out.append("\t" + mn + " " + a)

def move_to(st: EmitState, dst: str, src: str) -> None:
    if dst == src:
        return
    # Materialization and StoreSlot can write promoted float slots; x86 has no imm-to-xmm movq.
    if (is_mem(dst) and is_mem(src)) or (len(src) > 0 and src[0] == "$" and fpslot_is_xmm(dst)):
        emit2(st, "movq", src, "%rax")
        emit2(st, "movq", "%rax", dst)
        return
    emit2(st, "movq", src, dst)

def comment(st: EmitState, s: str) -> None:
    emit(st, "\t# " + s)
    st.comment_end = len(st.out)

def set_loc(st: EmitState, f: Func, line: int, origin: int) -> None:
    # set_loc uses origin as source fi (<0 = current function), deduped by (line, fi)
    # so inlined code is attributed to the callee.
    if line <= 0:
        return
    fi: int = f.idx
    if origin >= 0:
        fi = origin
    if line == st.cur_loc and fi == st.cur_fi:
        return
    st.cur_loc = line
    st.cur_fi = fi
    lab: str = ".Ldbg" + asm_number(st, st.dbgseq[0], 1)
    st.dbgseq[0] += 1
    emit(st, lab + ":")
    emit(st, "\t.loc 1 " + str(line))
    st.rec_fn.append(f.idx)
    st.rec_origin.append(fi)
    st.rec_label.append(lab)
    st.rec_line.append(line)

def emit_dbg_line(st: EmitState, fnidx: int, line: int) -> None:
    lab: str = ".Ldbg" + asm_number(st, st.dbgseq[0], 1)
    st.dbgseq[0] += 1
    emit(st, lab + ":")
    emit(st, "\t.loc 1 " + str(line))
    st.rec_fn.append(fnidx)
    st.rec_label.append(lab)
    st.rec_line.append(line)

def single_use_in_block(f: Func, v: int) -> bool:
    if v < 0 or v >= f.nv:
        return False
    if f.use_count[v] == 1 and f.cross_block[v] == 0:
        return True
    return False

def f_sym(f: Func) -> str:
    # Resume IR names contain '$'; sanitize to '_' to form valid assembler symbols.
    nm: str = ""
    i: int = 0
    while i < len(f.irname):
        c: str = f.irname[i]
        if c == "$":
            nm += "_"
        else:
            nm += c
        i += 1
    return "pyadamas_fn_" + str(f.idx) + nm

def block_label(fi: int, bi: int) -> str:
    return ".Lf" + str(fi) + "_b" + str(bi)

def global_sym(m: Module, idx: int) -> str:
    nm: str = m.globals[idx]
    # Hidden global for class ctor wrapper uses the $n$<class> naming scheme.
    if len(nm) > 15 and nm.startswith("__pyadamas$new$"):
        return m.plan.prefix + "$n$" + nm[15:]
    # Module class ctor extern globals already store the full symbol as their debug name.
    if len(nm) >= 9 and nm.startswith("pyadamas$"):
        return nm
    # Cross-module extern globals (mod.member) mangle to pyadamas$<mangle(mod)>$v$0$g$<member>.
    dot: int = nm.rfind(".")
    if dot >= 0:
        return "pyadamas$" + mangle_component(nm[0:dot]) + "$v$0$g$" + nm[dot + 1:]
    return m.plan.prefix + "$g$" + nm

def mangle_component(s: str) -> str:
    # Injective symbol component encoder (mangle_component).
    if s == "":
        return "_0"
    out: str = ""
    i: int = 0
    while i < len(s):
        c: str = s[i]
        o: int = ord(c)
        alnum: bool = False
        if o >= 48 and o <= 57:
            alnum = True
        if o >= 65 and o <= 90:
            alnum = True
        if o >= 97 and o <= 122:
            alnum = True
        if alnum:
            out += c
        elif c == "_":
            out += "_1"
        elif c == ".":
            out += "_2"
        elif c == "-":
            out += "_3"
        elif c == "@":
            out += "_5"
        else:
            out += "_4"
            out += "0123456789abcdef"[o >> 4]
            out += "0123456789abcdef"[o & 15]
        i += 1
    return out

def module_prefix(mod: str) -> str:
    # Module prefix pyadamas$<enc(module)>$v$<enc(version)>; default version is "0".
    return "pyadamas$" + mangle_component(mod) + "$v$0"

def is_fp_ty(t: str) -> int:
    if t == "float":
        return 1
    return 0

def f64_bits(txt: str) -> int:
    # Parse shortest round-trip decimal const.float text into IEEE-754 bits
    # (loaded via movabsq into xmm at -O0); handles inf/-inf/nan and subnormals.
    if txt == "nan":
        return 0x7ff8000000000000
    if txt == "inf":
        return 0x7ff0000000000000
    if txt == "-inf":
        return -0x10000000000000
    v: float = float(txt)
    sign: int = 0
    x: float = v
    if x < 0.0:
        sign = 1
        x = 0.0 - x
    if x != x or x > 1.7976931348623157e308:
        fail("float inf/nan constant unsupported: " + txt)
    if x == 0.0:
        if v < 0.0 or 1.0 / v < 0.0:
            sign = 1
        hi0: int = sign << 31
        return hi0 * 4294967296
    e: int = 0
    while x >= 2.0:
        x = x / 2.0
        e += 1
    while x < 1.0:
        x = x * 2.0
        e -= 1
    expf: int = e + 1023
    if expf <= 0:
        # Subnormal mantissa = value * 2^1074 (<= 52 bits), exponent = 0.
        # Normalization yields x in [1, 2) with value = x * 2^e, so x * 2^(e+1074) is the mantissa.
        km: int = e + 1074
        r: float = x
        while km > 0:
            r = r * 2.0
            km -= 1
        mant_s: int = int(r)
        hi_s: int = (sign << 31) | (mant_s >> 32)
        lo_s: int = mant_s & 4294967295
        return hi_s * 4294967296 + lo_s
    if expf >= 2047:
        fail("float inf/nan constant unsupported: " + txt)
    mant: int = int((x - 1.0) * 4503599627370496.0)
    hi: int = (sign << 31) | (expf << 20) | (mant >> 32)
    lo: int = mant & 4294967295
    return hi * 4294967296 + lo

def is_gpr_opnd(opnd: str) -> bool:
    # True for general-purpose register operands (%rbx/%r12/...), false for %xmmN.
    if len(opnd) < 2 or opnd[0] != "%":
        return False
    if len(opnd) > 4 and opnd.startswith("%xmm"):
        return False
    return True


def move_fp(st: EmitState, dst: str, src: str) -> None:
    # move_fp: mem->mem routes through %xmm0; xmm<->xmm uses movapd.
    # When a promoted unknown slot lives in a GPR, move bit patterns with movq
    # instead of invalid movsd.
    if dst == src:
        return
    dre: int = len(dst) > 4 and dst[0:4] == "%xmm"
    sre: int = len(src) > 4 and src[0:4] == "%xmm"
    if is_gpr_opnd(dst) or is_gpr_opnd(src):
        emit2(st, "movq", src, dst)
        return
    if dre == 0 and sre == 0:
        emit2(st, "movsd", src, "%xmm0")
        emit2(st, "movsd", "%xmm0", dst)
        return
    if dre == 1 and sre == 1:
        emit2(st, "movapd", src, dst)
    else:
        emit2(st, "movsd", src, dst)

def emit_fp_arg(st: EmitState, src: str, dst: str) -> None:
    # Float arg move: Optional[float] slots in GPRs or immediates cannot use movsd;
    # move raw bit patterns with movq.
    if dst == src:
        return
    if is_gpr_opnd(src) or (len(src) > 0 and src[0] == "$"):
        if len(dst) > 4 and dst[0:4] == "%xmm" and not (len(src) > 0 and src[0] == "$"):
            emit2(st, "movq", src, dst)
        else:
            emit2(st, "movq", src, "%rax")
            emit2(st, "movq", "%rax", dst)
        return
    if is_mem(dst) and is_mem(src):
        emit2(st, "movsd", src, "%xmm0")
        emit2(st, "movsd", "%xmm0", dst)
        return
    emit2(st, "movsd", src, dst)

def classify_args_abi(abi: TargetABI, types: list[str]) -> list[list[int]]:
    call: MachineCall = MachineCall(abi, types)
    return call.legacy()


def classify_args(types: list[str]) -> list[list[int]]:
    return classify_args_abi(ABI_SYSV, types)

def is_str_ty(f: Func, v: int) -> int:
    t: str = f.vtypes[v]
    if t in ("str", "bytes"):
        return 1
    return 0

def is_exc_ty(t: str) -> bool:
    i: int = 0
    while i < len(EXC_TYPE_NAMES):
        if EXC_TYPE_NAMES[i] == t:
            return True
        i += 1
    return False

def ty_strip_optional(t: str) -> str:
    bar: int = find_sub(t, " | None")
    if bar >= 0:
        return t[:bar]
    return t

def ty_split_top_l(inner: str) -> list[str]:
    return type_split_args(inner)

def tuple_owner_kind(types: TargetTypes, ty: str) -> int:
    # Tuple/list kind: 0 non-heap / 1 heap / 2 mixed(unknown) / 3 empty / 4 all-float.
    if ty == "tuple":
        return 3
    if len(ty) < 7 or not ty.startswith("tuple[") or ty[len(ty) - 1] != "]":
        fail("bad tuple type: " + ty)
    es: list[str] = ty_split_top_l(ty[6:len(ty) - 1])
    if len(es) == 1 and es[0] == "":
        return 3
    # Variable-length tuple[T, ...] uses element type [T] for list_kind.
    if len(es) == 2 and es[1] == "...":
        es = [es[0]]
    nh: int = 0
    nn: int = 0
    n3: int = 0
    i: int = 0
    while i < len(es):
        e: str = ty_strip_optional(es[i])
        if e in ("", "unknown"):
            n3 += 1
        elif ty_is_heap(types, es[i]):
            nh += 1
        else:
            nn += 1
        i += 1
    if n3 == len(es):
        return 3
    # Only list gets kind 4 (all-float); tuple stays 0/1 because float elements are non-heap.
    if nh == len(es):
        return 1
    if nn == len(es):
        return 0
    return 2

def generator_slot_heap(types: TargetTypes, ty: str) -> bool:
    # Optimizers may add resume slots. Follow the original source policy,
    # including local aliases, not the broader target representation rule.
    if typing_alias_heap(ty) == 1 or (types.boxed_optionals and boxed_optional(ty)):
        return True
    t: str = ty_strip_optional(ty)
    if source_heap_shape(t) == 1 or is_exc_ty(t):
        return True
    if t in types.structs or t in types.local or t in types.aliases or t in CLASS_TYPE_NAMES:
        return True
    return False


def ty_is_heap(types: TargetTypes, t: str) -> bool:
    if types.boxed_optionals and boxed_optional(t):
        return True
    t2: str = ty_strip_optional(t)
    if common_heap_shape(t2) == 1 or t2 == "func" or t2.startswith("asyncio."):
        return True
    if t2 in types.structs or is_exc_ty(t2):
        return True
    if target_has_class(types, t2) or t2 in CLASS_TYPE_NAMES:
        return True
    return False

def ty_class(types: TargetTypes, t: str) -> int:
    # 0 = non-heap scalar; 1 = heap; 2 = unknown; -1 = unclassifiable (fail closed).
    # Boxed nullable values own a reference even when the payload is zero.
    if types.boxed_optionals and boxed_optional(t):
        return 1
    t = ty_strip_optional(t)
    if t == "" or t == "int" or t == "bool" or t == "float" or t == "None":
        return 0
    if is_fixed_ty_a(t) == 1:
        return 0
    # C pointers (ptr[struct]) are 8-byte machine words, not RC heap objects.
    if t == "ptr" or t[0:4] == "ptr[":
        return 0
    if t == "unknown":
        return 2
    # Explicit union types share the unknown frame classification (8-byte value word).
    if ty_union_domain(t) == 1:
        return 2
    if ty_is_heap(types, t):
        return 1
    return -1

def ty_maybe_pointer(t: str) -> bool:
    # maybe_pointer: unknown machine words may hold borrowed heap pointers and need conservative scanning.
    if t == "":
        return False
    t2: str = ty_strip_optional(t)
    if t2 == "unknown":
        return True
    # Explicit union types follow unknown maybe-pointer rules.
    if ty_union_domain(t2) == 1:
        return True
    if t2.startswith("ptr[") or t2 == "ptr":
        return True
    if t2.startswith("method "):
        return True
    return False


def rewrite_machine_inputs(m: Module, f: Func) -> None:
    if m.plan.pgo_train == 1 or m.plan.pgo_valid == 1:
        pgo_capture_cfg(m)
        pgo_validate_profile(m)
    attach_dbg_origins(m, f)
    # Resume functions already have gen metadata from apply_gen_meta; analyze vregs/layout normally.
    # Shadow tag gating (computed once on first call).
    # Generator/async shadow tag rules:
    # - resume named slots live on the %r15 heap frame and get no slot tags (only vregs do).
    # - tag area is cleared on every resume entry.
    # - gen.sent writes UNK (no tag source across send boundary).
    # - ptag direct-call ABI and unknown %rdx return tags stay disabled for generators.
    tags_on(m)
    nv: int = 0
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.dst > nv - 1:
                nv = ins.dst + 1
            for u in ins.uses:
                if u > nv - 1:
                    nv = u + 1
    f.nv = nv
    text_decimal_pairs(f, nv)
    strvec_forward(f, nv)


def collect_machine_values(m: Module, f: Func) -> list[int]:
    # Definition counts are complete. Share this walk with the text NN fallback.
    nv: int = f.nv
    vt: list[str] = [""] * nv
    nn: list[int] = zero_list(nv)
    rc_marks: list[int] = zero_list(nv)
    has_data: bool = False
    pub_txt: list[str] = [""] * nv
    pub_len: list[int] = neg_list(nv)
    pub_cdef: list[int] = [CDEF_UNKNOWN] * nv
    pub_known: list[int] = zero_list(nv)
    for bb in f.blocks:
        for ins in bb.insts:
            v: int = ins.dst
            if v < 0:
                continue
            vt[v] = ins.typ
            if ins.op == "field.get" and ins.ival == RT_LIST_DATA_OFFSET and ins.typ == "int":
                has_data = True
            if ins.op == "call.rt" and ins.rt == "pa_rc_mark":
                rc_marks[v] = 1
            # One positive arm of a join proves neither a value nor a sign.
            if not machine_unique_def(f, v):
                continue
            if ins.op == "const.int":
                if ins.ival >= 0:
                    nn[v] = 1
                pub_cdef[v] = ins.ival
                pub_known[v] = 1
            elif ins.op == "const.str" and ins.typ != "bytes":
                lit: str = m.strings[ins.sidx]
                pub_txt[v] = lit
                pub_len[v] = len(lit.encode())
            else:
                asm_nn_propagate(ins, nn)
    f.cstr_txt = pub_txt
    f.cstr_len = pub_len
    f.cdef_val = pub_cdef
    f.cdef_known = pub_known
    f.vtypes = vt
    # --opt=pipe can also emit raw pointers; do not infer list_data_ptr from emission level.
    if has_data:
        f.raw_base = anal_raw_bases(f)
    f.nn = nn
    return rc_marks


def analyze_liveness(m: Module, f: Func) -> int:
    rewrite_machine_inputs(m, f)
    order: MachineOrder = scan_machine_order(f)
    rc_marks: list[int] = collect_machine_values(m, f)
    # Container specialization changes opcodes and callees, not def/use edges.
    strvec_plan(m, f)
    machine_select(f)
    machine_bind_calls(f)
    if machine_schedule(m, f) > 0:
        # Scheduling only permutes rows: value facts remain valid.
        order = scan_machine_order(f)
    asm_nn_window(f, f.nn)
    mark_machine_cross_block(f, order.block_start)
    solve_machine_liveness(f, order, rc_marks)
    return f.nv


def mark_machine_cross_block(f: Func, block_start: list[int]) -> None:
    nv: int = f.nv
    def_block: list[int] = f.def_block
    def_count: list[int] = f.def_count
    first_use: list[int] = f.first_use
    last_use: list[int] = f.last_use
    cross_block: list[int] = zero_list(nv)
    # Instructions have consecutive positions within a block. A use outside
    # the defining block exists iff either endpoint lies outside its range.
    vcb: int = 0
    while vcb < nv:
        owner: int = def_block[vcb]
        # Phi copies have no single owning block. Never fold a use into
        # the last definition just because both share a layout interval.
        if def_count[vcb] > 1:
            cross_block[vcb] = 1
        elif owner >= 0 and last_use[vcb] >= 0:
            first_pos: int = block_start[owner]
            if first_use[vcb] < first_pos or last_use[vcb] >= first_pos + len(f.blocks[owner].insts):
                cross_block[vcb] = 1
        vcb += 1
    f.cross_block = cross_block


def solve_machine_liveness(f: Func, order: MachineOrder, rc_marks: list[int]) -> None:
    nb: int = len(f.blocks)
    nw: int = (f.nv + 31) >> 5
    block_start: list[int] = order.block_start
    blk_def: list[list[int]] = order.blk_def
    active_words: list[list[int]] = order.active_words
    succ: list[list[int]] = f.machine.succ
    # Backward monotone data flow. A word enters the per-block work list
    # only on its first nonzero live-in bit. The def mask never changes.
    live_in: list[list[int]] = order.blk_use
    live_out: list[list[int]] = []
    b: int = 0
    while b < nb:
        live_out.append(zero_list(nw))
        b += 1
    pred: list[list[int]] = []
    b = 0
    while b < nb:
        pred.append([])
        b += 1
    b = 0
    while b < nb:
        for sc in succ[b]:
            pred[sc].append(b)
        b += 1
    work: list[int] = []
    inq: list[int] = zero_list(nb)
    b = 0
    while b < nb:
        work.append(b)
        inq[b] = 1
        b += 1
    while len(work) > 0:
        b = work.pop()
        inq[b] = 0
        lin: list[int] = live_in[b]
        lout: list[int] = live_out[b]
        db2: list[int] = blk_def[b]
        changed: bool = False
        for sc in succ[b]:
            sl: list[int] = live_in[sc]
            for w in active_words[sc]:
                ow: int = lout[w] | sl[w]
                if ow != lout[w]:
                    lout[w] = ow
                    iw: int = lin[w] | (ow & (FULL32 ^ db2[w]))
                    if iw != lin[w]:
                        if lin[w] == 0:
                            active_words[b].append(w)
                        lin[w] = iw
                        changed = True
        if changed:
            for pb in pred[b]:
                if inq[pb] == 0:
                    inq[pb] = 1
                    work.append(pb)
    # The reverse instruction sweep only contributed explicit uses and the
    # two block boundaries. live_in = use | (live_out & ~def) already holds
    # after every union above, including the last iteration of a loop.
    live_first: list[int] = f.first_use[:]
    live_last: list[int] = f.last_use[:]
    b = 0
    while b < nb:
        bstart: int = block_start[b]
        mark_live_bits(live_out[b], live_first, live_last, bstart + len(f.blocks[b].insts) - 1)
        mark_live_bits(live_in[b], live_first, live_last, bstart)
        b += 1
    # Keep the converged envelopes for cross-block register sharing only.
    if f.plan.opt2 == 1 and f.plan.linear_ra == 1:
        f.live_lo = live_first
        f.live_hi = live_last
        f.live_in_bits = live_in
        f.live_out_bits = live_out
    assign_machine_intervals(f, order.total_pos, rc_marks, live_first, live_last)


def assign_machine_intervals(f: Func, total_pos: int, rc_marks: list[int],
                             live_first: list[int], live_last: list[int]) -> None:
    nv: int = f.nv
    def_pos: list[int] = f.def_pos
    def_count: list[int] = f.def_count
    first_use: list[int] = f.first_use
    last_use: list[int] = f.last_use
    cross_block: list[int] = f.cross_block
    rs_v: list[int] = []
    rs_s: list[int] = []
    rs_e: list[int] = []
    dead: list[int] = []
    v: int = 0
    while v < nv:
        if def_pos[v] < 0 and first_use[v] == BIG:
            dead.append(v)
            v += 1
            continue
        # Multiple definitions and cross-block floats require stable homes.
        if (rc_marks[v] == 1 or def_count[v] > 1 or
                (cross_block[v] == 1 and v < len(f.vtypes) and f.vtypes[v] == "float")):
            rs_v.append(v)
            rs_s.append(0)
            rs_e.append(total_pos + 1)
            v += 1
            continue
        start: int = 0
        if live_first[v] == BIG:
            if def_pos[v] >= 0:
                start = def_pos[v]
        else:
            start = live_first[v]
        end: int = start
        if live_last[v] >= 0:
            end = live_last[v]
        if def_pos[v] >= 0 and def_pos[v] < start:
            start = def_pos[v]
        if last_use[v] > end:
            end = last_use[v]
        if def_pos[v] >= 0 and def_pos[v] > end:
            end = def_pos[v]
        live_first[v] = start
        live_last[v] = end
        rs_v.append(v)
        rs_s.append(start)
        rs_e.append(end)
        v += 1
    machine_assign_spills(f, rs_v, rs_s, rs_e, dead, total_pos)


def analyze_slot_regs(m: Module, f: Func, nv: int) -> None:
    nb: int = len(f.blocks)
    # Parallel tag word allocation: non-generator unknown named slots first, then unknown vregs.
    f.slot_tag = neg_list(f.n_named)
    f.vreg_tag = neg_list(nv)
    f.n_tag_words = 0
    # Generators do not allocate named-slot tags.
    if m.tags_on == 1:
        s = 0
        while s < f.n_named and f.is_gen == 0:
            if ty_is_unknown(f.slot_ty[s]):
                f.slot_tag[s] = f.n_tag_words
                f.n_tag_words += 1
            s += 1
        v = 0
        while v < nv:
            if ty_is_unknown(f.vtypes[v]):
                f.vreg_tag[v] = f.n_tag_words
                f.n_tag_words += 1
            v += 1
    # Loop headers (backedge targets) and PYADAMAS_ALIGN_COND filtering.
    loop_header: list[int] = zero_list(nb)
    b = 0
    while b < nb:
        insts3: list[Inst] = f.blocks[b].insts
        if insts3:
            term: Inst = insts3[len(insts3) - 1]
            if term.op == "jump":
                if term.tgt >= 0 and term.tgt <= b and term.tgt < nb:
                    loop_header[term.tgt] = 1
            elif term.op == "branch":
                if term.tgt >= 0 and term.tgt <= b and term.tgt < nb:
                    loop_header[term.tgt] = 1
                if term.tgt2 >= 0 and term.tgt2 <= b and term.tgt2 < nb:
                    loop_header[term.tgt2] = 1
        b += 1
    b = 1
    while b < nb:
        if loop_header[b] == 1:
            blk: Block = f.blocks[b]
            keep: bool = False
            if len(blk.insts) > 0 and blk.insts[len(blk.insts) - 1].op == "branch":
                keep = True
            if not keep:
                prev: Block = f.blocks[b - 1]
                if len(prev.insts) == 0:
                    loop_header[b] = 0
                else:
                    pt: Inst = prev.insts[len(prev.insts) - 1]
                    if pt.op == "branch" and (pt.tgt == b or pt.tgt2 == b):
                        loop_header[b] = 0
        b += 1
    f.loop_header = loop_header
    # Self-recursion detection (prologue stack guard).
    self_rec: int = 0
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "call.direct" and ins.func == f.idx:
                self_rec = 1
    f.self_rec = self_rec
    # -O2 parameter entry ABI register pinning (must run before named-slot promotion
    # because pinned slots stay in argument registers; no-op at -O0).
    o2_pin_analyze(m, f)
    # Named-slot promotion (-O0 / PYADAMAS_NO_RA=1 frequency-based path).
    slot_reg: list[str] = []
    i = 0
    while i < f.n_named:
        slot_reg.append("")
        i += 1
    # Address-taken slots cannot be promoted (register copy would not see indirect writes).
    addr_taken: list[int] = zero_list(f.n_named)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "slot.addr" and ins.sidx >= 0 and ins.sidx < f.n_named:
                addr_taken[ins.sidx] = 1
    score: list[int] = zero_list(f.n_named)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "load.slot" or ins.op == "store.slot":
                if ins.sidx >= 0 and ins.sidx < f.n_named:
                    if addr_taken[ins.sidx] == 0:
                        score[ins.sidx] += 1
    # setjmp handler-hazard slots cannot be promoted: a store inside a HandlerPush..HandlerLeave
    # block plus any load in the function would revert on longjmp.
    # Only applies when has_handlers is true.
    hz: list[int] = zero_list(f.n_named)
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    if not m.plan.policy.modern_frames:
        # The unoptimized seed counted handlers in block order, not CFG order.
        hz = ra2_hazard(f, m)
    elif hf == 1:
        nb: int = len(f.blocks)
        in_handler: list[int] = zero_list(nb)
        seen_depth: list[int] = [-1] * nb
        work_b: list[int] = [0]
        work_d: list[int] = [0]
        while len(work_b) > 0:
            cb: int = work_b.pop()
            cd: int = work_d.pop()
            if cb < 0 or cb >= nb or cd <= seen_depth[cb]:
                continue
            seen_depth[cb] = cd
            d_cur: int = cd
            if d_cur > 0:
                in_handler[cb] = 1
            for ins in f.blocks[cb].insts:
                if ins.op == "call.rt" and ins.rt == "pa_handler_push":
                    d_cur += 1
                    in_handler[cb] = 1
                elif ins.op == "call.rt" and (ins.rt == "pa_handler_leave" or
                                               ins.rt == "pa_handler_discard"):
                    if d_cur > 0:
                        d_cur -= 1
            if d_cur > 16:
                d_cur = 16
            if len(f.blocks[cb].insts) > 0:
                last_ins: Inst = f.blocks[cb].insts[len(f.blocks[cb].insts) - 1]
                if last_ins.op == "jump":
                    if last_ins.tgt >= 0 and last_ins.tgt < nb and d_cur > seen_depth[last_ins.tgt]:
                        work_b.append(last_ins.tgt)
                        work_d.append(d_cur)
                elif last_ins.op == "branch":
                    if last_ins.tgt >= 0 and last_ins.tgt < nb and d_cur > seen_depth[last_ins.tgt]:
                        work_b.append(last_ins.tgt)
                        work_d.append(d_cur)
                    if last_ins.tgt2 >= 0 and last_ins.tgt2 < nb and d_cur > seen_depth[last_ins.tgt2]:
                        work_b.append(last_ins.tgt2)
                        work_d.append(d_cur)
        s = 0
        while s < f.n_named:
            wrote: bool = False
            readv: bool = False
            b = 0
            while b < len(f.blocks):
                for ins in f.blocks[b].insts:
                    if ins.op == "store.slot":
                        if ins.sidx == s and in_handler[b] == 1:
                            wrote = True
                    elif ins.op == "load.slot":
                        if ins.sidx == s:
                            readv = True
                b += 1
            if wrote and readv:
                hz[s] = 1
            s += 1
    k: int = 0
    # Default RA uses linear scan; PYADAMAS_NO_RA=1 keeps the frequency-based path.
    if m.plan.opt2 == 1 and f.is_gen == 0 and m.plan.linear_ra == 1:
        slot_reg = ra2_int_slots(m, f, addr_taken, hz)
        k = ra2_n_saved(slot_reg, m.plan.abi)
    else:
        hot_s: list[int] = []
        hot_n: list[int] = []
        ra2_freq_skip_runtime_write(f, hz)
        i = 0
        while i < f.n_named:
            if score[i] > 0:
                if hz[i] == 1:
                    i += 1
                    continue
                # Pinned parameter slots stay in entry arg registers and are excluded from promotion.
                if f.pin_entry[i] != "":
                    i += 1
                    continue
                t: str = f.slot_ty[i]
                # Frequency-based path promotes non-heap, non-float scalar slots and unknown slots
                # (unknown slots in GPRs are covered by gc_scan_registers).
                if not ty_is_heap(f.types, t) and is_fp_ty(t) == 0 and t != "":
                    hot_s.append(i)
                    hot_n.append(score[i])
            i += 1
        # Insertion-sort by (score desc, slot asc).
        i = 1
        while i < len(hot_s):
            j = i
            while j > 0:
                a3: int = j - 1
                swap2: bool = False
                if hot_n[j] > hot_n[a3]:
                    swap2 = True
                elif hot_n[j] == hot_n[a3] and hot_s[j] < hot_s[a3]:
                    swap2 = True
                if swap2:
                    tn: int = hot_n[j]
                    hot_n[j] = hot_n[a3]
                    hot_n[a3] = tn
                    tsv: int = hot_s[j]
                    hot_s[j] = hot_s[a3]
                    hot_s[a3] = tsv
                    j -= 1
                else:
                    j = 0
            i += 1
        k = len(hot_s)
        if k > m.plan.abi.max_slot_regs:
            k = m.plan.abi.max_slot_regs
        i = 0
        while i < k:
            slot_reg[hot_s[i]] = m.plan.abi.slot_regs[i]
            i += 1
    f.slot_reg = slot_reg
    f.n_saved = k
    if f.is_gen == 1:
        abel_gen_slots(f)
    else:
        i = 0
        while i < f.n_saved:
            f.saved_regs.append(m.plan.abi.slot_regs[i])
            i += 1
    # Assign float homes before materializing the frame.
    o2_fpslot_analyze(m, f)

def analyze_frame(m: Module, f: Func) -> None:
    # Outgoing argument area and frame layout.
    abi: TargetABI = m.plan.abi
    worst: int = 16 + abi.shadow_space
    for bb in f.blocks:
        for ins in bb.insts:
            need: int = 0
            if ins.op == "call.rt":
                need = abi.shadow_space + 8 * (len(ins.uses) + 2)
                if abi.win64 == 1 and abi_pair_result(ins.rt):
                    need = WIN_PAIR_OFFSET + RT_DYNAMIC_BYTES
            if ins.op == "call.extern":
                # Direct C calls reserve space for by-value struct stack slots and return landing slots.
                need = abi.shadow_space + 8 * (len(ins.uses) + 2)
                eb: int = ext_out_bytes_abi(abi, ins.rt)
                if eb > need:
                    need = eb
            if ins.op == "call.direct":
                # Direct-call ptag array immediately follows stack arguments.
                need = abi.shadow_space + 8 * (len(ins.uses) + 2) + 8 * call_ptag_words_direct(m, ins)
            if ins.op == "call":
                # Indirect call (uses[0]=callee): outgoing_bytes = 8 * (args + 2).
                need = abi.shadow_space + 8 * (len(ins.uses) - 1 + 2)
                # Indirect call tag array immediately follows overflow stack arguments.
                if m.types.tagged == 1 and len(ins.uses) > abi.n_arg_int + 3:
                    need = abi.shadow_space + 8 * (2 * (len(ins.uses) - 1) - abi.n_arg_int)
            if ins.op == "vcall" or ins.op == "vcall.static" or ins.op == "super.vcall":
                # vcall (uses[0]=self, not counted in args): outgoing_bytes = 8 * (args + 2).
                need = abi.shadow_space + 8 * (len(ins.uses) - 1 + 2)
            if need > worst:
                worst = need
    out_bytes: int = (worst + 15) & (0 - 16)
    f.out_bytes = out_bytes
    # Frame record derivation (owned/owned_unknown/scan) from IR slot types and stores:
    # - Non-param heap slot or stored heap slot -> owned; unstored param heap slot -> borrowed.
    # - Stored unknown slot -> owned + owned_unknown; otherwise -> scan.
    # - Vregs that may hold heap pointers are conservatively scanned (bitmap emitted if < half).
    param_slot: list[int] = zero_list(f.n_named)
    for pp in f.params:
        if pp.slot >= 0 and pp.slot < f.n_named:
            param_slot[pp.slot] = 1
    has_store: list[int] = zero_list(f.n_named)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "store.slot" and ins.sidx >= 0 and ins.sidx < f.n_named:
                has_store[ins.sidx] = 1
    # Borrowed heap slots (e.g. BoolOp) are stored to but never owned;
    # distinguish them by checking for the exit load.slot + pa_rc_dec release sequence.
    released: list[int] = zero_list(f.n_named)
    # pa_rc_dec_unknown on exit indicates slot_unknown was set (owned_unknown -> orq $1).
    released_unknown: list[int] = zero_list(f.n_named)
    for bb in f.blocks:
        insl: list[Inst] = bb.insts
        jr: int = 0
        while jr + 1 < len(insl):
            a0: Inst = insl[jr]
            a1: Inst = insl[jr + 1]
            # Recognize both pa_rc_dec and pa_rc_dec_unknown so owned unknown slots are not misclassified as scan.
            if (a0.op == "load.slot" and a1.op == "call.rt" and
                    (a1.rt == "pa_rc_dec" or a1.rt == "pa_rc_dec_unknown")):
                if a0.sidx >= 0 and a0.sidx < f.n_named and len(a1.uses) > 0:
                    if a1.uses[0] == a0.dst:
                        released[a0.sidx] = 1
                        if a1.rt == "pa_rc_dec_unknown":
                            released_unknown[a0.sidx] = 1
            jr += 1
    owned: list[int] = []
    owned_unknown: list[int] = []
    scan: list[int] = []
    # At -O2, rebuild base-slot owned flags from lowering's exact slot_owned pool.
    base_owned: list[int] = o2_frame_owned_overrides(f)
    # Rebuild base-slot scan/owned_unknown lists from the slot_unknown pool.
    base_unk: list[int] = o2_frame_unknown_overrides(f)
    n_base: int = len(base_owned)
    bfe: list[list[int]] = o2_base_frame_entries(f, base_owned, base_unk)
    s: int = 0
    while s < f.n_named:
        t: str = f.slot_ty[s]
        cls: int = ty_class(f.types, t)
        if cls < 0:
            fail("unknown slot type in frame-record derivation: " + t)
        if f.slot_reg[s] != "":
            pass
        elif s < n_base:
            if bfe[0][s] == 1:
                owned.append(s)
                owned_unknown.append(bfe[1][s])
            elif bfe[2][s] == 1:
                scan.append(s)
        elif cls == 1:
            if ((param_slot[s] == 0 or has_store[s] == 1) and released[s] == 1):
                owned.append(s)
                owned_unknown.append(released_unknown[s])
        elif cls == 2:
            if has_store[s] == 1 and released[s] == 1:
                owned.append(s)
                owned_unknown.append(1)
            else:
                # Borrowed unknown slots go only into frame.scan (orq $2), never released on unwind.
                scan.append(s)
        s += 1
    nwords: int = f.n_vreg_slots
    scan_words: int = 0
    scan_mask: list[int] = []
    if nwords > 0:
        mask: list[int] = zero_list((nwords + RT_MASK_BITS - 1) // RT_MASK_BITS)
        nbits: int = 0
        v: int = 0
        while v < f.nv:
            if ty_maybe_pointer(f.vtypes[v]):
                nbits = o2_mask_set(f, mask, v, nbits)
            v += 1
        # At -O2, add maybe-pointer bits for lowered/inlined vregs invisible in IR text.
        nbits = o2_scan_mask_mp(f, mask, nbits)
        if nbits > 0:
            scan_words = nwords
            if nbits * 2 <= nwords:
                scan_mask = mask
    f.owned = owned
    f.owned_unknown = owned_unknown
    f.scan = scan
    f.scan_words = scan_words
    f.scan_mask = scan_mask
    rec_entries: int = len(owned) + len(scan)
    rec_words: int = 0
    if rec_entries != 0 or scan_words != 0:
        rec_words = RT_FRAME_SLOTS + rec_entries
    f.rec_entries = rec_entries
    f.rec_words = rec_words
    gsl_carry(m, f, owned, scan)
    if f.is_gen == 1:
        abel_gen_frame_reset(f)
    if f.is_gen_wrapper == 1:
        # Creation wrappers have no owned slots; skip GC frame record/scanning.
        abel_gen_frame_reset(f)
    layout_stack_frame(f)
    build_mop_cache(f)
