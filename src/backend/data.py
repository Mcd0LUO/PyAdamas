# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

# Dynamic operator in-place reuse hint: safe when dst stores back to S in the same block
# and a single-use arg loads S with no intervening write to S (runtime rechecks tag==FBOX && rc==1).
# Always 0 at -O0; applies to generators too.
def any_reuse_arg(st: EmitState, f: Func, ins: Inst) -> int:
    if f.plan.opt2 != 1:
        return 0
    bi: int = st.cur_block
    if bi < 0 or bi >= len(f.blocks):
        return 0
    bl: list[Inst] = f.blocks[bi].insts
    store_pos: int = -1
    store_idx: int = -1
    store_global: int = 0
    j: int = st.cur_pos + 1
    while j < len(bl):
        nx: Inst = bl[j]
        if (nx.op == "store.slot" or nx.op == "store.global") and len(nx.uses) > 0:
            if nx.uses[0] == ins.dst:
                store_pos = j
                if nx.op == "store.slot":
                    store_idx = nx.sidx
                else:
                    store_idx = nx.gidx
                    store_global = 1
                j = len(bl)
                break
        if (nx.op == "jump" or nx.op == "branch" or nx.op == "return" or
                nx.op == "gen.yield" or nx.op == "gen.await" or nx.op == "gen.done"):
            j = len(bl)
            break
        j += 1
    if store_pos < 0:
        return 0
    v1: int = -1
    v2: int = -1
    if ins.rt == "pa_any_arith":
        if len(ins.uses) > 2:
            v1 = ins.uses[1]
            v2 = ins.uses[2]
    elif len(ins.uses) > 0:
        v1 = ins.uses[0]
    if v1 >= 0 and v1 < f.nv and f.use_count[v1] == 1 and reuse_match(st, f, bl, v1, store_pos, store_idx, store_global):
        return 1
    if v2 >= 0 and v2 < f.nv and f.use_count[v2] == 1 and reuse_match(st, f, bl, v2, store_pos, store_idx, store_global):
        return 1
    return 0

def reuse_match(st: EmitState, f: Func, bl: list[Inst], v: int, store_pos: int, store_idx: int, store_global: int) -> bool:
    dp: int = st.cur_pos - 1
    while dp >= 0:
        if bl[dp].dst == v:
            break
        dp -= 1
    if dp < 0:
        return False
    defi: Inst = bl[dp]
    ok: bool = False
    if store_global == 1:
        if defi.op == "load.global" and defi.gidx == store_idx:
            ok = True
    elif defi.op == "load.slot" and defi.sidx == store_idx:
        ok = True
    if not ok:
        return False
    k: int = dp + 1
    while k < store_pos:
        mx: Inst = bl[k]
        if mx.op == "store.slot" or mx.op == "store.global":
            mi: int = mx.sidx
            if mx.op == "store.global":
                mi = mx.gidx
            if mi == store_idx:
                return False
        k += 1
    return True

def asm_escape(s: str) -> str:
    r: str = ""
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c == "\\":
            r += "\\\\"
        elif c == "\"":
            r += "\\\""
        elif c == "\n":
            r += "\\n"
        elif c == "\t":
            r += "\\t"
        else:
            r += c
        i += 1
    return r

def mul64(a: int, b: int) -> int:
    # The low four base-2^16 digits suffice. Each partial sum fits signed i64.
    a0: int = a & 65535
    a1: int = (a >> 16) & 65535
    a2: int = (a >> 32) & 65535
    a3: int = (a >> 48) & 65535
    b0: int = b & 65535
    b1: int = (b >> 16) & 65535
    b2: int = (b >> 32) & 65535
    b3: int = (b >> 48) & 65535
    p0: int = a0 * b0
    p1: int = (p0 >> 16) + a1 * b0 + a0 * b1
    p2: int = (p1 >> 16) + a2 * b0 + a1 * b1 + a0 * b2
    p3: int = (p2 >> 16) + a3 * b0 + a2 * b1 + a1 * b2 + a0 * b3
    return (p0 & 65535) | ((p1 & 65535) << 16) | ((p2 & 65535) << 32) | ((p3 & 65535) << 48)


def lshr(h: int, k: int) -> int:
    return (h >> k) & ((1 << (64 - k)) - 1)

def str_hash(s: str) -> int:
    h: int = 1469598103934665603
    data: bytes = s.encode()
    i: int = 0
    while i < len(data):
        c: int = data[i]
        h = h ^ c
        h = mul64(h, 1099511628211)
        i += 1
    h = h ^ lshr(h, 30)
    h = mul64(h, -4658895280553007687)
    h = h ^ lshr(h, 27)
    h = mul64(h, -7723592293110705685)
    h = h ^ lshr(h, 31)
    if h == 0:
        h = 1
    return h

def asm_escape_bytes(s: str) -> str:
    data: bytes = s.encode()
    out: str = ""
    i: int = 0
    while i < len(data):
        c: int = data[i]
        if c == 34:
            out += chr(92) + chr(34)
        elif c == 92:
            out += chr(92) + chr(92)
        elif c == 10:
            out += chr(92) + "n"
        elif c == 9:
            out += chr(92) + "t"
        elif c == 13:
            out += chr(92) + "r"
        elif c < 32 or c >= 127:
            out += chr(92) + octal3(c)
        else:
            out += chr(c)
        i += 1
    return out

def octal3(c: int) -> str:
    out: str = ""
    x: int = c
    i: int = 0
    while i < 3:
        out = chr(48 + (x & 7)) + out
        x = x >> 3
        i += 1
    return out

def hex64(v: int) -> str:
    digits: str = "0123456789abcdef"
    out: str = ""
    x: int = v
    i: int = 0
    while i < 16:
        d: int = x & 15
        out = digits[d] + out
        x = lshr(x, 4)
        i += 1
    j: int = 0
    while j < 15 and out[j] == "0":
        j += 1
    return "0x" + out[j:]

def hexpad16(v: int) -> str:
    digits: str = "0123456789abcdef"
    x: int = v
    out: str = ""
    i: int = 0
    while i < 16:
        out = digits[x & 15] + out
        x = lshr(x, 4)
        i += 1
    return out

def q(s: str) -> str:
    return "\t.quad " + s

def u_mul64_asm(a: int, b: int) -> int:
    # Simulate unsigned 64-bit multiply with 16-bit limbs to avoid signed i64 overflow.
    al: list[int] = [a & 0xFFFF, (a >> 16) & 0xFFFF, (a >> 32) & 0xFFFF, (a >> 48) & 0xFFFF]
    bl: list[int] = [b & 0xFFFF, (b >> 16) & 0xFFFF, (b >> 32) & 0xFFFF, (b >> 48) & 0xFFFF]
    r: list[int] = [0, 0, 0, 0]
    i: int = 0
    while i < 4:
        j: int = 0
        while j + i < 4:
            r[i + j] += al[i] * bl[j]
            j += 1
        i += 1
    carry: int = 0
    i = 0
    while i < 4:
        v: int = r[i] + carry
        r[i] = v & 0xFFFF
        carry = v >> 16
        i += 1
    return r[0] | (r[1] << 16) | (r[2] << 32) | (r[3] << 48)

def fnv1a64_str(s: str) -> int:
    # FNV-1a 64-bit hash (offset basis 1469598103934665603).
    data: list[int] = u_utf8(s)
    h: int = 1469598103934665603
    i: int = 0
    while i < len(data):
        h = u_mul64_asm(h ^ data[i], 1099511628211)
        i += 1
    return h

def emit_u64_to_f64(st: EmitState, src: str) -> None:
    # cvtsi2sdq interprets input as signed; preserve sticky rounding bit when halving high-half values.
    small: str = fresh_label(st, "u2dsm")
    done: str = fresh_label(st, "u2dend")
    emit2(st, "movq", src, "%rax")
    emit2(st, "testq", "%rax", "%rax")
    emit1(st, "js", small)
    emit2(st, "cvtsi2sdq", "%rax", "%xmm0")
    emit1(st, "jmp", done)
    emit(st, small + ":")
    emit2(st, "movq", "%rax", "%rcx")
    emit_imm_i(st, "shrq", 1, "%rax")
    emit_imm_i(st, "andq", 1, "%rcx")
    emit2(st, "orq", "%rcx", "%rax")
    emit2(st, "cvtsi2sdq", "%rax", "%xmm0")
    emit2(st, "addsd", "%xmm0", "%xmm0")
    emit(st, done + ":")



def dyn_field_entry(off: int, ty: str) -> int:
    if ty == "int":
        return off | (1 << 56)
    if ty == "float":
        return off | (2 << 56)
    if ty == "bool":
        return off | (3 << 56)
    return off


def dyn_named_method(m: Module, ci: int, name: str, fn: Func, fl: int, mi: int = -1) -> list[int]:
    # class_info call_sig excludes receiver; do not substitute total ABI param count.
    cl: ClassLayout = m.layouts[ci]
    j: int = idx_in_list(name, cl.methods)
    if mi >= 0 and mi < len(cl.methods) and cl.methods[mi] == name:
        j = mi
    if j < 0:
        fail("missing dynamic method declaration: " + name)
    sig: list[int] = cl.method_meta[j]
    n: int = sig[0]
    minimum: int = n
    if sig[1] != 0:
        fl = fl | 8
    if sig[2] != 0:
        fl = fl | 4
    if sig[3] != 0:
        fl = fl | 16
    if cl.factory[j] == 1:
        fl = fl | (2 << 6)
    i: int = 0
    offp: int = 1
    if len(fn.params) == sig[0] + sig[1] + sig[2] + sig[3]:
        offp = 0
    while i < n:
        if sig[4 + i] != 0:
            minimum -= 1
        if i < 5 and i + offp < len(fn.params) and is_fp_ty(fn.params[i + offp].ty) == 1:
            fl = fl | (1 << (8 + i))
        i += 1
    return [minimum, n, fl]


def emit_dict_release(m: Module, st: EmitState, ci: int, symbol: str) -> None:
    if m.cls_dict_off[ci] == 0:
        return
    a0: str = st.abi.arg_int[0]
    emit2(st, "movq", str(m.cls_dict_off[ci]) + "(%rbx)", a0)
    emit2(st, "testq", a0, a0)
    emit1(st, "je", "1f")
    emit_machine_call(st, symbol)
    emit(st, "1:")


def ir_method_name(irname: str, cname: str) -> str:
    pre: str = cname + "_"
    if len(irname) <= len(pre) or irname[0:len(pre)] != pre:
        fail("method func not owned by class " + cname + ": " + irname)
    rest: str = irname[len(pre):]
    r: int = rest.rfind("_")
    if r <= 0 or r + 1 >= len(rest):
        fail("bad method func name: " + irname)
    i: int = r + 1
    while i < len(rest):
        c: str = rest[i]
        if c < "0" or c > "9":
            fail("bad method func suffix: " + irname)
        i += 1
    return rest[:r]

def ir_method_name_opt(irname: str, cname: str) -> str:
    # Non-fatal ir_method_name: return "" if function does not belong to cname (inherited slot).
    pre: str = cname + "_"
    if len(irname) <= len(pre) or irname[0:len(pre)] != pre:
        return ""
    rest: str = irname[len(pre):]
    r: int = rest.rfind("_")
    if r <= 0 or r + 1 >= len(rest):
        return ""
    i: int = r + 1
    while i < len(rest):
        c: str = rest[i]
        if c < "0" or c > "9":
            return ""
        i += 1
    return rest[:r]

def ir_name_owned_by_ancestor(m: Module, irname: str, cid: int) -> bool:
    # Inherited vtable slot targets must belong to an ancestor class in the MRO.
    if cid < 0 or cid >= len(m.layouts):
        return False
    ms: list[int] = m.layouts[cid].mro
    if len(ms) > 1:
        k: int = 1
        while k < len(ms):
            if ir_method_name_opt(irname, m.layouts[ms[k]].name) != "":
                return True
            k += 1
        return False
    k = m.layouts[cid].base_cid
    while k >= 0:
        if ir_method_name_opt(irname, m.layouts[k].name) != "":
            return True
        k = m.layouts[k].base_cid
    return False

def ty_norm_asm(t: str) -> str:
    # Strip whitespace from annotation text so dict[str, str] == dict[str,str].
    out: str = ""
    i: int = 0
    while i < len(t):
        c: str = t[i]
        if c not in (" ", "\t"):
            out += c
        i += 1
    return out

def field_heap_of(m: Module, t: str) -> int:
    # Field type -> dtor/GC ownership kind (emitted only for known layouts).
    if m.types.boxed_optionals and boxed_optional(t):
        return 1
    tt: str = ty_norm_asm(ty_strip_optional(t))
    if tt == "int" or tt == "bool" or tt == "float" or is_fixed_ty_a(tt) == 1 or tt == "ptr" or tt.startswith("ptr["):
        # Float fields are raw 8-byte words at -O0 (movq), treated as non-heap in dtor/gcrel.
        return 0
    if tt == "str":
        return 1
    # bytes/file fields are RC heap pointers (same dtor/gcrel handling as str).
    if tt.startswith("func(") or tt.startswith("buffer[") or tt == "bytes" or tt == "file" or generator_elem_ty(tt) != "":
        return 1
    if tt == "big":
        # big fields are 8-byte RC heap pointers (same dtor/gcrel handling as str).
        return 1
    if tt.startswith("set[") or tt.startswith("list[") or tt.startswith("dict[") or tt.startswith("type[") or tt.startswith("tuple["):
        return 1
    # Unknown-domain fields (field_heap=2) release via pa_rc_dec_unknown.
    if tt == "unknown":
        return 2
    # Imported aliases are accepted in declarations, not in slot names.
    if target_has_class(m.types, tt) or tt in m.types.aliases:
        return 1
    fail("class field type not modeled: " + t)
    return 0

def gen_gen_new(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # gen.new: n_slots / resume / gcrel / frame_kind.
    gi: int = ins.ival
    if gi < 0 or gi >= len(m.gen_n_slots):
        fail("gen.new: generator metadata missing (canonical lower side channel required)")
    emit2(st, "movq", "$" + str(m.gen_n_slots[gi]), st.abi.arg_int[0])
    emit2(st, "leaq", entry_ref(m.plan, m.gen_resume[gi]) + "(%rip)", st.abi.arg_int[1])
    emit2(st, "leaq", ".Lgengcrel" + str(gi) + "(%rip)", st.abi.arg_int[2])
    emit2(st, "movq", "$" + str(m.gen_fk[gi]), st.abi.arg_int[3])
    emit_machine_call(st, "pa_gen_new")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_gen_set(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # gen.set: base in %rax, value staged in %rcx -> 8*(10+slot).
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rcx")
    emit2(st, "movq", "%rcx", str(8 * (10 + ins.sidx)) + "(%rax)")

def gen_gen_frame_field(st: EmitState, m: Module, f: Func, ins: Inst, off: int) -> None:
    emit2(st, "movq", str(off) + "(%r15)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_gen_take_exc(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    emit2(st, "movq", "64(%r15)", "%rax")
    emit2(st, "movq", "$0", "64(%r15)")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_gen_sent(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    emit2(st, "movq", "16(%r15)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_gen_suspend(st: EmitState, m: Module, f: Func, ins: Inst, is_await: int) -> None:
    # gen.yield / gen.await: store value at 24(%r15), state at 0(%r15), return 0;
    # await also sets status=3.
    if len(ins.uses) > 0 and ins.uses[0] >= 0:
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    else:
        emit2(st, "xorl", "%eax", "%eax")
    emit2(st, "movq", "%rax", "24(%r15)")
    emit2(st, "movq", "$" + str(ins.ival), "0(%r15)")
    if is_await == 1:
        emit2(st, "movq", "$3", "8(%r15)")
    emit2(st, "xorl", "%eax", "%eax")
    emit_epilogue(st, f)

def gen_gen_rethrow(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    emit2(st, "movq", "%r15", st.abi.arg_int[0])
    emit_machine_call(st, "pa_coro_rethrow")
    emit(st, "\tud2")

def gen_gen_done(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    if len(ins.uses) > 0 and ins.uses[0] >= 0:
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
        emit2(st, "movq", "%rax", "24(%r15)")
        if f.plan.policy.generator_protocol and f.vtypes[ins.uses[0]] != "None":
            # Terminal frames no longer dispatch. Mark an explicit result,
            # including integer zero, independently of the output word.
            emit2(st, "movq", "$-1", "0(%r15)")
    emit2(st, "movq", "$1", "8(%r15)")
    emit2(st, "xorl", "%eax", "%eax")
    emit_epilogue(st, f)

def apply_gen_meta(m: Module) -> None:
    # gen_flags: 1 marks resume functions (gen frame ABI).
    i: int = 0
    while i < len(m.gen_flags):
        if i < len(m.funcs) and m.gen_flags[i] == 1:
            m.funcs[i].is_gen = 1
        elif i < len(m.funcs) and m.gen_flags[i] == 2:
            m.funcs[i].is_gen_wrapper = 1
        i += 1
    # gen_meta: "<n_slots>|<resume_fidx>|<frame_kind>|<slot>:<kind>,...".
    i = 0
    while i < len(m.gen_meta):
        parts: list[str] = m.gen_meta[i].split("|")
        if len(parts) != 4:
            fail("bad gen meta row: " + m.gen_meta[i])
        m.gen_n_slots.append(int(parts[0]))
        m.gen_resume.append(int(parts[1]))
        m.gen_fk.append(int(parts[2]))
        ks: list[int] = []
        if parts[3] != "":
            pairs: list[str] = parts[3].split(",")
            k: int = 0
            while k < len(pairs):
                pb: list[str] = pairs[k].split(":")
                ks.append(int(pb[0]))
                ks.append(int(pb[1]))
                k += 1
        m.gen_kinds.append(ks)
        i += 1

# SysV x86-64 scalar marshaling for call.extern (`%d = call.extern <sig>_<sym>(...)`).
# First char of <sig> is return (i/d/f/s/v); remaining chars are args (i/d/f/s/b/l).
# s/b pass PyAdamasStr.data (+24); l passes PyAdamasList.data (+16).
CB_ARG64: list[str] = ARG_REGS
CB_ARG32: list[str] = ["%edi", "%esi", "%edx", "%ecx", "%r8d", "%r9d"]
CB_ARG16: list[str] = ["%di", "%si", "%dx", "%cx", "%r8w", "%r9w"]
CB_ARG8: list[str] = ["%dil", "%sil", "%dl", "%cl", "%r8b", "%r9b"]


def ext_arg_chunks(body: str) -> list[str]:
    # Split ABI signature into arg descriptors; return empty list if invalid.
    out: list[str] = []
    i: int = 0
    while i < len(body):
        c: str = body[i]
        if c == "C":
            if i + 4 > len(body):
                return []
            d1: int = ord(body[i + 1]) - 48
            d2: int = ord(body[i + 2]) - 48
            if d1 < 0 or d1 > 9 or d2 < 0 or d2 > 9:
                return []
            n: int = d1 * 10 + d2
            end: int = i + 4 + n
            if end > len(body):
                return []
            ch: str = body[i:end]
            if not ext_cb_ok(ch):
                return []
            out.append(ch)
            i = end
        else:
            out.append(c)
            i += 1
    return out

def ext_sig_bad(sig: str, sym: str, nargs: int) -> bool:
    # Reject invalid signatures or symbol names rather than emitting wrong calls.
    if sig == "" or sym == "" or (sym[0] >= "0" and sym[0] <= "9"):
        return True
    k: int = 0
    while k < len(sym):
        if EXT_IDENT_CHARS.find(sym[k]) < 0:
            return True
        k += 1
    toks: list[str] = ext_sig_tokens(sig)
    if not toks:
        return True
    if len(toks) - 1 != nargs:
        return True
    if toks[0][0:1] == "A":
        if len(ext_struct_tok(toks[0])) != 2:
            return True
    elif toks[0][0:1] == "C":
        if not ext_cb_ok(toks[0]):
            return True
    elif EXT_RET_CHARS.find(toks[0]) < 0:
        return True
    k = 1
    while k < len(toks):
        if toks[k][0:1] == "A":
            if len(ext_struct_tok(toks[k])) != 2:
                return True
        elif toks[k][0:1] == "C":
            if not ext_cb_ok(toks[k]):
                return True
        elif len(toks[k]) != 1 or EXT_ARG_CHARS.find(toks[k]) < 0:
            return True
        k += 1
    return False


def ext_place(sig: str) -> list[list[int]]:
    toks: list[str] = ext_sig_tokens(sig)
    if not toks:
        return []
    ret_struct: int = 0
    ret_size: int = 0
    ret_mask: int = 0
    if toks[0][0:1] == "A":
        rv: list[int] = ext_struct_tok(toks[0])
        if len(rv) != 2:
            return []
        ret_struct = 1
        ret_size = rv[0]
        ret_mask = rv[1]
    hidden: int = 0
    if ret_struct == 1 and (ret_size > 16 or ret_mask == C_SYSV_MEMORY):
        hidden = 1
    gi: int = 0
    if hidden == 1:
        gi = 1
    fi: int = 0
    sp: int = 0
    plan: list[list[int]] = []
    head: list[int] = [ret_struct, ret_size, ret_mask, hidden, 0, 0, 0]
    plan.append(head)
    ai: int = 1
    while ai < len(toks):
        tok: str = toks[ai]
        if tok.startswith("A"):
            sv: list[int] = ext_struct_tok(tok)
            if len(sv) != 2:
                return []
            size: int = sv[0]
            mask: int = sv[1]
            chunks: int = (size + 7) // 8
            ni: int = 0
            nf: int = 0
            c: int = 0
            while c < chunks:
                if ((mask >> c) & 1) == 1:
                    nf += 1
                else:
                    ni += 1
                c += 1
            rec: list[int] = [1, size, mask, -1, chunks]
            if size > 16 or mask == C_SYSV_MEMORY or gi + ni > len(ARG_REGS) or fi + nf > SYSV_FP_ARGS:
                rec[3] = sp * 8
                sp += chunks
                c = 0
                while c < chunks:
                    rec.append(0)
                    rec.append(-1)
                    c += 1
            else:
                c = 0
                while c < chunks:
                    if ((mask >> c) & 1) == 1:
                        rec.append(1)
                        rec.append(fi)
                        fi += 1
                    else:
                        rec.append(0)
                        rec.append(gi)
                        gi += 1
                    c += 1
        else:
            fp: int = 0
            if tok in ("f", "F"):
                fp = 1
            rec = [0, fp, -1, -1]
            if fp == 1 and fi < SYSV_FP_ARGS:
                rec[2] = fi
                fi += 1
            elif fp == 0 and gi < len(ARG_REGS):
                rec[2] = gi
                gi += 1
            else:
                rec[3] = sp * 8
                sp += 1
        plan.append(rec)
        ai += 1
    head[4] = sp
    head[6] = fi
    if hidden == 1:
        head[5] = 8
    elif ret_struct == 1 and ret_size <= 16:
        head[5] = 32
    return plan


def ext_place_abi(abi: TargetABI, sig: str) -> list[list[int]]:
    if abi.win64 == 1:
        return abi_ext_place_win64(abi, sig)
    return ext_place(sig)


def ext_out_bytes_abi(abi: TargetABI, rt: str) -> int:
    r: list[str] = ext_split(rt)
    sig: str = r[0]
    if sig[0:1] == "Z":
        sig = sig[1:]
    plan: list[list[int]] = ext_place_abi(abi, sig)
    if not plan:
        return 0
    return plan[0][4] * 8 + plan[0][5]


def ext_out_bytes(rt: str) -> int:
    return ext_out_bytes_abi(ABI_SYSV, rt)


def ext_load_chunk(st: EmitState, base: str, off: int, bytes: int) -> None:
    # Build odd tails from the high end. A 16-bit write preserves the upper
    # bits of r10, so no scratch register can clobber a staged argument.
    if bytes == 8:
        emit2(st, "movq", str(off) + "(" + base + ")", "%r10")
    elif bytes == 4:
        emit2(st, "movl", str(off) + "(" + base + ")", "%r10d")
    elif bytes == 2:
        emit2(st, "movzwl", str(off) + "(" + base + ")", "%r10d")
    elif bytes == 1:
        emit2(st, "movzbl", str(off) + "(" + base + ")", "%r10d")
    else:
        ext_load_chunk(st, base, off + 2, bytes - 2)
        emit2(st, "shlq", "$16", "%r10")
        emit2(st, "movw", str(off) + "(" + base + ")", "%r10w")


def ext_store_chunk(st: EmitState, base: str, off: int, bytes: int) -> None:
    if bytes == 8:
        emit2(st, "movq", "%r10", str(off) + "(" + base + ")")
    elif bytes == 4:
        emit2(st, "movl", "%r10d", str(off) + "(" + base + ")")
    elif bytes == 1:
        emit2(st, "movb", "%r10b", str(off) + "(" + base + ")")
    else:
        emit2(st, "movw", "%r10w", str(off) + "(" + base + ")")
        if bytes > 2:
            emit2(st, "shrq", "$16", "%r10")
            ext_store_chunk(st, base, off + 2, bytes - 2)


def ext_arg_into(st: EmitState, f: Func, v: int, c: str, reg: str) -> None:
    # Load scalar arg into GPR; for s/b/l extract payload without dereferencing NULL.
    s: str = src_mop(f, st, v)
    off: int = -1
    if c in ("s", "S", "y"):
        off = 24
    elif c == "l":
        off = 16
    elif c == "g":
        off = 8
    if off >= 0:
        if s != "%r10":
            emit2(st, "movq", s, "%r10")
        lab: str = fresh_label(st, "cext")
        emit2(st, "testq", "%r10", "%r10")
        emit1(st, "je", lab)
        emit2(st, "movq", str(off) + "(%r10)", "%r10")
        emit(st, lab + ":")
        s = "%r10"
    if s != reg:
        emit2(st, "movq", s, reg)

def gen_call_extern(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # Direct SysV scalar C call (no dlsym/lazy/struct/varargs).
    r: list[str] = ext_split(ins.rt)
    sig: str = r[0]
    sym: str = r[1]
    nargs: int = len(ins.uses)
    indirect: bool = False
    if sig[0:1] == "Z" and nargs > 0:
        indirect = True
        sig = sig[1:]
        nargs -= 1
    if ext_sig_bad(sig, sym, nargs):
        fail("bad call.extern: " + ins.text)
    toks: list[str] = ext_sig_tokens(sig)
    if not toks:
        fail("bad call.extern: " + ins.text)
    sigchars: list[str] = toks[1:]
    plan: list[list[int]] = ext_place_abi(st.abi, sig)
    if not plan:
        fail("bad call.extern: " + ins.text)
    head: list[int] = plan[0]
    ret_struct: int = head[0]
    ret_size: int = head[1]
    ret_mask: int = head[2]
    hidden: int = head[3]
    tmp_off: int = head[4] * 8
    xscr: str = "%xmm5" if st.abi.win64 == 1 else "%xmm15"
    if hidden == 1:
        # Allocate MEMORY results before staging arguments; pass the destination as arg0.
        emit2(st, "movq", "$" + str(ret_size), st.abi.arg_int[0])
        emit_machine_call(st, "pa_struct_new")
        emit2(st, "movq", "%rax", str(tmp_off) + "(%rsp)")
    # Win64 non-byval struct args pass a pointer to a caller stack copy.
    i = 0
    while i < nargs:
        rec = plan[i + 1]
        if rec[0] == 2:
            emit2(st, "movq", src_mop(f, st, ins.uses[i]), "%r11")
            c = 0
            while c < rec[5]:
                off = c * 8
                nb = rec[1] - off
                if nb > 8:
                    nb = 8
                ext_load_chunk(st, "%r11", off, nb)
                emit2(st, "movq", "%r10", str(rec[4] + off) + "(%rsp)")
                c += 1
        i += 1
    # Load stack args first (using %r10/%xmm15 as scratch), then register args.
    i = 0
    while i < nargs:
        rec: list[int] = plan[i + 1]
        if rec[3] >= 0:
            if rec[0] == 2:
                emit2(st, "leaq", str(rec[4]) + "(%rsp)", "%r10")
                emit2(st, "movq", "%r10", str(rec[3]) + "(%rsp)")
            elif rec[0] == 1:
                emit2(st, "movq", src_mop(f, st, ins.uses[i]), "%r11")
                c: int = 0
                while c < rec[4]:
                    off: int = c * 8
                    nb: int = rec[1] - off
                    if nb > 8:
                        nb = 8
                    # Stack slots are padded; read only the bytes present in the object.
                    ext_load_chunk(st, "%r11", off, nb)
                    emit2(st, "movq", "%r10", str(rec[3] + off) + "(%rsp)")
                    c += 1
            elif rec[1] == 1:
                move_fp(st, xscr, src_mop(f, st, ins.uses[i]))
                emit2(st, "movq", xscr, str(rec[3]) + "(%rsp)")
            elif sigchars[i][0:1] == "C":
                ext_cb_into(st, f, ins.uses[i], sigchars[i], i, sym, "%r10")
                emit2(st, "movq", "%r10", str(rec[3]) + "(%rsp)")
            else:
                ext_arg_into(st, f, ins.uses[i], sigchars[i], "%r10")
                emit2(st, "movq", "%r10", str(rec[3]) + "(%rsp)")
        i += 1
    i = 0
    while i < nargs:
        rec = plan[i + 1]
        if rec[3] < 0:
            if rec[0] == 2:
                emit2(st, "leaq", str(rec[4]) + "(%rsp)", st.abi.arg_int[rec[2]])
            elif rec[0] == 1:
                emit2(st, "movq", src_mop(f, st, ins.uses[i]), "%r11")
                c = 0
                while c < rec[4]:
                    off = c * 8
                    nb = rec[1] - off
                    if nb > 8:
                        nb = 8
                    if rec[5 + 2 * c] == 1:
                        emit2(st, "movss" if nb == 4 else "movsd", str(off) + "(%r11)", "%xmm" + str(rec[6 + 2 * c]))
                    else:
                        ext_load_chunk(st, "%r11", off, nb)
                        emit2(st, "movq", "%r10", st.abi.arg_int[rec[6 + 2 * c]])
                    c += 1
            elif rec[1] == 1:
                if sigchars[i] == "F":
                    # C float arg: narrow double to float into xmm via %xmm15 scratch
                    # so earlier xmm0 args are not clobbered.
                    move_fp(st, xscr, src_mop(f, st, ins.uses[i]))
                    emit1(st, "cvtsd2ss", xscr + ", " + xscr)
                    move_fp(st, "%xmm" + str(rec[2]), xscr)
                else:
                    move_fp(st, "%xmm" + str(rec[2]), src_mop(f, st, ins.uses[i]))
            elif sigchars[i][0:1] == "C":
                ext_cb_into(st, f, ins.uses[i], sigchars[i], i, sym, st.abi.arg_int[rec[2]])
            else:
                ext_arg_into(st, f, ins.uses[i], sigchars[i], st.abi.arg_int[rec[2]])
        i += 1
    if hidden == 1:
        emit2(st, "movq", str(tmp_off) + "(%rsp)", st.abi.arg_int[0])
    if sig[len(sig) - 1] == "V":
        # Varargs: %al = count of vector regs used; Win64 also mirrors float args into integer regs.
        if st.abi.win64 == 1:
            vi2: int = 0
            while vi2 < nargs:
                vr: list[int] = plan[vi2 + 1]
                if vr[0] == 0 and vr[1] == 1 and vr[2] >= 0 and vr[2] < st.abi.n_arg_int:
                    emit2(st, "movq", "%xmm" + str(vr[2]), st.abi.arg_int[vr[2]])
                vi2 += 1
        nvec: int = head[6]
        if nvec > SYSV_FP_ARGS:
            nvec = SYSV_FP_ARGS
        emit1(st, "movl", "$" + str(nvec) + ", %eax")
    elif m.plan.opt2 == 0:
        emit1(st, "xorl", "%eax, %eax")
    if indirect:
        emit2(st, "movq", src_mop(f, st, ins.uses[nargs]), "%r11")
        emit_machine_call(st, "*%r11")
    else:
        emit_machine_call(st, sym)
    if ins.dst < 0 or f.use_count[ins.dst] == 0:
        return
    ret: str = sig[0]
    d: str = dst_mop(f, st, ins.dst)
    if ret_struct == 1:
        if hidden == 1:
            # MEMORY return: destination was allocated before staging args; callee writes directly.
            emit2(st, "movq", str(tmp_off) + "(%rsp)", "%rax")
            move_to(st, d, "%rax")
            return
        if st.abi.win64 == 1:
            emit2(st, "movq", "%rax", str(tmp_off) + "(%rsp)")
            emit2(st, "movq", "$" + str(ret_size), st.abi.arg_int[0])
            emit_machine_call(st, "pa_struct_new")
            emit2(st, "movq", "%rax", "%r11")
            emit2(st, "movq", str(tmp_off) + "(%rsp)", "%r10")
            ext_store_chunk(st, "%r11", 0, ret_size)
            move_to(st, d, "%r11")
            return
        # <=16B struct return: INTEGER chunks in rax/rdx, SSE chunks in xmm0/xmm1;
        # spill return values before pa_struct_new allocates and copies payload.
        chunks: int = (ret_size + 7) // 8
        c: int = 0
        ic: int = 0
        fc: int = 0
        while c < chunks:
            if ((ret_mask >> c) & 1) == 1:
                if fc == 0:
                    emit2(st, "movsd", "%xmm0", str(tmp_off + 16) + "(%rsp)")
                else:
                    emit2(st, "movsd", "%xmm1", str(tmp_off + 24) + "(%rsp)")
                fc += 1
            else:
                if ic == 0:
                    emit2(st, "movq", "%rax", str(tmp_off) + "(%rsp)")
                else:
                    emit2(st, "movq", "%rdx", str(tmp_off + 8) + "(%rsp)")
                ic += 1
            c += 1
        emit2(st, "movq", "$" + str(ret_size), st.abi.arg_int[0])
        emit_machine_call(st, "pa_struct_new")
        emit2(st, "movq", "%rax", "%r11")
        c = 0
        ic = 0
        fc = 0
        while c < chunks:
            off: int = c * 8
            nb: int = ret_size - off
            if nb > 8:
                nb = 8
            if ((ret_mask >> c) & 1) == 1:
                emit2(st, "movsd", str(tmp_off + 16 + fc * 8) + "(%rsp)", "%xmm0")
                emit2(st, "movss" if nb == 4 else "movsd", "%xmm0", str(off) + "(%r11)")
                fc += 1
            else:
                emit2(st, "movq", str(tmp_off + ic * 8) + "(%rsp)", "%r10")
                ext_store_chunk(st, "%r11", off, nb)
                ic += 1
            c += 1
        move_to(st, d, "%r11")
        return
    if ret == "v":
        fail("call.extern: v return with used dst: " + ins.text)
    if ret == "s":
        # Copy returned char* into PyAdamasStr (NULL -> "").
        emit2(st, "movq", "%rax", st.abi.arg_int[0])
        emit_machine_call(st, "pa_str_from_cstr")
        if d != "%rax":
            emit2(st, "movq", "%rax", d)
        return
    if ret == "S":
        # Optional[str]: NULL -> None via pa_str_from_cstr_opt.
        emit2(st, "movq", "%rax", st.abi.arg_int[0])
        emit_machine_call(st, "pa_str_from_cstr_opt")
        if d != "%rax":
            emit2(st, "movq", "%rax", d)
        return
    if ret == "f":
        move_fp(st, d, "%xmm0")
        return
    if ret == "d":
        # Sign-extend 32-bit C int (%eax) to 64-bit.
        emit1(st, "movslq", "%eax, %rax")
    if ret == "u":
        # Zero-extend 32-bit C unsigned int (%eax) to 64-bit.
        emit1(st, "movl", "%eax, %eax")
    if ret == "B":
        # Normalize C _Bool: non-zero -> 1.
        emit1(st, "testq", "%rax, %rax")
        emit1(st, "setne", "%al")
        emit1(st, "movzbl", "%al, %eax")
    if ret == "x":
        # Sign-extend 32-bit C char to 64-bit.
        emit1(st, "movsbq", "%al, %rax")
    if ret == "X":
        # Zero-extend C unsigned char to 64-bit.
        emit1(st, "movzbq", "%al, %rax")
    if ret == "h":
        # Sign-extend C short to 64-bit.
        emit1(st, "movswq", "%ax, %rax")
    if ret == "H":
        # Zero-extend C unsigned short to 64-bit.
        emit1(st, "movzwq", "%ax, %rax")
    if ret == "W":
        # Keep 64-bit C unsigned long as-is.
        emit1(st, "movq", "%rax, %rax")
    if ret == "F":
        # Promote C single-precision float to double.
        emit1(st, "cvtss2sd", "%xmm0, %xmm0")
        move_fp(st, d, "%xmm0")
        return
    if d != "%rax":
        emit2(st, "movq", "%rax", d)


def ext_cb_into(st: EmitState, f: Func, v: int, ch: str, p: int,
                sym: str, reg: str) -> None:
    # Callback arg: register closure in signature slot and pass trampoline address.
    # Dedupe slot/trampoline by (chunk, arg position, C symbol).
    key: str = ch + "|" + str(p) + "|" + sym
    idx: int = -1
    i: int = 0
    while i < len(st.cb_keys):
        if st.cb_keys[i] == key:
            idx = i
            break
        i += 1
    if idx < 0:
        st.cb_keys.append(key)
        st.cb_sigs.append(ch)
        idx = len(st.cb_sigs) - 1
    s: str = src_mop(f, st, v)
    if s != "%r10":
        emit2(st, "movq", s, "%r10")
    emit(st, "\tmovq %r10, .Lcbslot" + str(idx) + "(%rip)")
    emit(st, "\tleaq .Lcbtramp" + str(idx) + "(%rip), %r10")
    if reg != "%r10":
        emit2(st, "movq", "%r10", reg)


def emit_callback_trampolines(st: EmitState) -> None:
    # C callback trampoline: C counts int/float args separately; copy arg p into
    # unified integer arg slot p (spill area for p >= 6) in reverse order so
    # writes do not clobber unread integer sources (e.g. (float, int)).
    if len(st.cb_sigs) == 0:
        return
    emit(st, "")
    emit(st, "# ---- callback trampolines ----")
    i: int = 0
    while i < len(st.cb_sigs):
        if st.abi.win64 == 1:
            abi_emit_callback_win64(st, i, st.cb_sigs[i])
            i += 1
            continue
        ch: str = st.cb_sigs[i]
        n: int = ext_cb_count(ch)
        ret: str = ch[3]
        nstack: int = 0
        if n > len(ARG_REGS):
            nstack = n - len(ARG_REGS)
        stack_area: int = 8 * nstack
        call_sub: int = stack_area + ((8 - (stack_area % 16)) & 15)
        emit(st, "\t.align 8")
        emit(st, ".Lcbtramp" + str(i) + ":")
        emit(st, "\t.cfi_startproc")
        emit(st, "\tmovq .Lcbslot" + str(i) + "(%rip), %r10")
        emit(st, "\tsubq $" + str(call_sub) + ", %rsp")
        emit(st, "\t.cfi_def_cfa_offset " + str(8 + call_sub))
        # Marshal C-class args into PyAdamas registered/stack slots in reverse order.
        p: int = n - 1
        while p >= 0:
            c2: str = ch[4 + p]
            ci: int = 0
            cf: int = 0
            spilled: int = 0
            q: int = 0
            while q < p:
                cq: str = ch[4 + q]
                if cq == "f":
                    if cf < SYSV_FP_ARGS:
                        cf += 1
                    else:
                        spilled += 1
                else:
                    if ci < len(ARG_REGS):
                        ci += 1
                    else:
                        spilled += 1
                q += 1
            if p < len(ARG_REGS):
                dst: str = ARG_REGS[p]
            else:
                dst = str(8 * (p - len(ARG_REGS))) + "(%rsp)"
            if c2 == "f":
                if cf < SYSV_FP_ARGS:
                    emit(st, "\tmovq %xmm" + str(cf) + ", " + dst)
                else:
                    in_off: int = call_sub + 8 + 8 * spilled
                    emit(st, "\tmovq " + str(in_off) + "(%rsp), %rax")
                    emit(st, "\tmovq %rax, " + dst)
            else:
                if ci < len(ARG_REGS):
                    emit(st, "\tmovq " + CB_ARG64[ci] + ", %rax")
                else:
                    in_off2: int = call_sub + 8 + 8 * spilled
                    emit(st, "\tmovq " + str(in_off2) + "(%rsp), %rax")
                if c2 == "d":
                    emit(st, "\tmovslq %eax, %rax")
                elif c2 == "u":
                    emit(st, "\tmovl %eax, %eax")
                elif c2 in ("B", "X"):
                    emit(st, "\tmovzbl %al, %eax")
                elif c2 == "x":
                    emit(st, "\tmovsbq %al, %rax")
                elif c2 == "h":
                    emit(st, "\tmovswq %ax, %rax")
                elif c2 == "H":
                    emit(st, "\tmovzwq %ax, %rax")
                emit(st, "\tmovq %rax, " + dst)
            p -= 1
        emit(st, "\txorl %eax, %eax")
        emit_machine_call(st, "*(%r10)")
        emit(st, "\taddq $" + str(call_sub) + ", %rsp")
        emit(st, "\t.cfi_def_cfa_offset 8")
        if ret == "f":
            emit(st, "\tmovq %rax, %xmm0")
        emit(st, "\tret")
        emit(st, "\t.cfi_endproc")
        i += 1
    emit(st, "\t.bss")
    emit(st, "\t.align 8")
    i = 0
    while i < len(st.cb_sigs):
        emit(st, ".Lcbslot" + str(i) + ":")
        emit(st, "\t.zero 8")
        i += 1
    emit(st, "\t.text")


def ext_var_split(spec: str) -> list[str]:
    # extern var entry format: "<symbol>|<kind_letter>".
    p: int = spec.find("|")
    if p <= 0 or p + 1 >= len(spec):
        return ["", ""]
    return [spec[0:p], spec[p + 1]]
