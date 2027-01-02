# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

def emit_module_head(st: EmitState, m: Module) -> None:
    # Matches entry pa_disable_unknown_index gating.
    if len(m.cls_names) != 0 or module_has_unknown_vreg(m) != 0 or module_has_big(m) != 0:
        st.unknown_index_on = 1
    if m.plan.link_closure == 1 and (len(m.imports) > 0 or m.plan.identity.entry == 0):
        st.unknown_index_on = 1
    path: str = m.srcpath
    abi_section_relro(st)
    i: int = 0
    while i < len(m.strings):
        s: str = m.strings[i]
        emit(st, "\t.align 8")
        emit(st, "\t.quad 0")
        emit(st, "\t.quad 0")
        emit(st, "\t.long 0x80000000")
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        emit(st, ".Lstr" + str(i) + ":")
        emit(st, q(str(m.pubs[i])))
        nb: int = len(s.encode())
        emit(st, q(str(nb)))
        # Keep the established literal encoding by default. At O2, seed the
        # compact hash slot for short literals too; the trailing copy is
        # still required by older runtime objects and the Windows ABI.
        cached: str = q("0x" + hex64(str_hash(s))[2:])
        emit(st, cached if nb > 7 or m.plan.opt2 == 1 else "\t.quad 0")
        emit(st, q(".Lstr" + str(i) + "_c"))
        emit(st, cached)
        emit(st, ".Lstr" + str(i) + "_c:")
        emit(st, "\t.ascii \"" + asm_escape_bytes(s) + "\"")
        emit(st, "\t.byte 0")
        i += 1
    if len(m.bigs) > 0:
        # Immortal static BigInt literal object (RC header/limbs match rt_big.c).
        abi_section_relro(st)
        i = 0
        while i < len(m.bigs):
            bl: list[int] = big_limbs(m.bigs[i])
            emit(st, "\t.align 8")
            emit(st, "\t.quad 0")
            emit(st, "\t.quad 0")
            emit(st, "\t.long 0x80000000")
            emit(st, "\t.long " + str(32 + (len(bl) - 1) * 4))
            emit(st, "\t.long 9")
            emit(st, "\t.long 0")
            emit(st, ".Lbig" + str(i) + ":")
            emit(st, "\t.quad " + str(bl[0]))
            j: int = 1
            while j < len(bl):
                emit(st, "\t.long " + str(bl[j]))
                j += 1
            i += 1
    abi_section_relro(st)
    emit(st, "\t.align 8")
    emit(st, ".Lstrtab:")
    i = 0
    while i < len(m.strings):
        emit(st, q(".Lstr" + str(i)))
        i += 1
    # big literals share the literal registration table with str.
    i = 0
    while i < len(m.bigs):
        emit(st, q(".Lbig" + str(i)))
        i += 1
    if len(m.strings) == 0 and len(m.bigs) == 0:
        emit(st, "\t.quad 0")
    emit(st, "\t.bss")
    emit(st, "\t.align 8")
    i = 0
    while i < len(m.globals):
        # Storage for cross-module extern globals belongs to the defining module; emit symbol refs only.
        if extern_global_name(m.globals[i]) == 0:
            g: str = global_sym(m, i)
            emit(st, "\t.globl " + g)
            emit(st, g + ":")
            emit(st, "\t.zero 8")
            # Parallel tag word for non-external unknown globals (init 0 = UNK probe fallback).
            if m.tags_on == 1 and global_tag_eligible(m, i):
                gt: str = global_tag_sym(m, i)
                emit(st, "\t.globl " + gt)
                emit(st, gt + ":")
                emit(st, "\t.zero 8")
        i += 1
    abi_section_relro(st)
    emit(st, "\t.align 8")
    emit(st, m.plan.prefix + "$roots:")
    i = 0
    while i < len(m.globals):
        # Extern globals are excluded from this module's GC roots table.
        if extern_global_name(m.globals[i]) == 0:
            emit(st, q(global_sym(m, i)))
        i += 1
    # One-shot init flag (.bss $ready) for non-entry modules.
    asm_emit_module_ready(st, m)
    # Class metadata (vtable/MRO/own_slots/dunder/named tables) after roots, before closure pool.
    if len(m.cls_names) > 0:
        abi_section_relro(st)
        emit_class_meta(m, st)
    abi_section_relro(st)
    emit_dyn_arity(st, m)
    i = 0
    while i < len(m.funcs):
        emit(st, "\t.align 8")
        emit(st, "\t.quad 0")
        emit(st, "\t.quad 0")
        emit(st, "\t.long 0x80000000")
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        emit(st, ".Lclos" + str(i) + ":")
        # Resume functions are not callable values; closure descriptor points directly to entry.
        if m.funcs[i].is_gen == 1:
            emit(st, q(entry_ref(m.plan, i)))
        else:
            emit(st, q(".Lshim" + str(i)))
        emit(st, "\t.quad 0")
        i += 1
    # Emit pa_has_del_classes strong symbol (weak in imported modules) when any class defines __del__;
    # Win64 sets this flag during runtime init.
    if m.has_del_class == 1 and st.abi.win64 == 0:
        emit(st, "\t.data")
        emit(st, "\t.align 8")
        if m.plan.identity.entry == 1:
            emit(st, "\t.globl pa_has_del_classes")
        else:
            emit(st, "\t.weak pa_has_del_classes")
        emit(st, "pa_has_del_classes:")
        emit(st, "\t.quad 1")
    abi_section_rodata(st)
    emit(st, "\t.Ldbfile: .asciz \"" + asm_escape(path) + "\"")
    i = 0
    while i < len(m.funcs):
        emit(st, "\t.Lfnname" + str(i) + ": .asciz \"" + asm_escape(fn_name(m, m.funcs[i])) + "\"")
        i += 1
    emit(st, "\t.text")
    emit(st, "\t.file 1 \"" + asm_escape(path) + "\"")
    # Emit generator frame gcrel before functions. Size the frame to cover any slots
    # appended after lower-time gen_meta (and register late heap slots in gcrel).
    gi4: int = 0
    while gi4 < len(m.gen_n_slots):
        ridx: int = m.gen_resume[gi4]
        if ridx >= 0 and ridx < len(m.funcs):
            rf: Func = m.funcs[ridx]
            if rf.n_named > m.gen_n_slots[gi4]:
                sx: int = m.gen_n_slots[gi4]
                while sx < rf.n_named:
                    if generator_slot_heap(m.types, rf.slot_ty[sx]):
                        m.gen_kinds[gi4].append(sx)
                        m.gen_kinds[gi4].append(1)
                    sx += 1
                m.gen_n_slots[gi4] = rf.n_named
        gi4 += 1
    gi3: int = 0
    sh3: int = st.abi.shadow_space
    a0: str = st.abi.arg_int[0]
    a1: str = st.abi.arg_int[1]
    while gi3 < len(m.gen_n_slots):
        emit(st, "")
        emit(st, "# ---- gcrel gen g" + str(gi3) + " ----")
        emit(st, "\t.align 8")
        emit(st, ".Lgengcrel" + str(gi3) + ":")
        abi_cfi(st, "\t.cfi_startproc")
        emit(st, "\tpushq %rbx")
        abi_cfi(st, "\t.cfi_def_cfa_offset 16")
        abi_cfi(st, "\t.cfi_offset %rbx, -16")
        if sh3 > 0:
            emit(st, "\tsubq $" + str(sh3) + ", %rsp")
        emit(st, "\tmovq " + a0 + ", %rbx")
        # Two-phase release: exception context slots (kind 3/4) release unconditionally before
        # status check; other RC slots (1 heap / 2 unknown owned) release only when status != 1.
        kk3: int = 0
        while kk3 + 1 < len(m.gen_kinds[gi3]):
            slot3: int = m.gen_kinds[gi3][kk3]
            kind3: int = m.gen_kinds[gi3][kk3 + 1]
            if kind3 >= 3:
                emit(st, "\tleaq " + str(8 * (10 + slot3)) + "(%rbx), " + a0)
                emit(st, "\tmovq $" + str(kind3) + ", " + a1)
                emit_machine_call(st, "pa_gen_slot_release")
            kk3 += 2
        emit(st, "\tcmpq $1, 8(%rbx)")
        emit(st, "\tje .Lgengcreldone" + str(gi3))
        kk3 = 0
        while kk3 + 1 < len(m.gen_kinds[gi3]):
            slot3 = m.gen_kinds[gi3][kk3]
            kind3 = m.gen_kinds[gi3][kk3 + 1]
            if kind3 == 1 or kind3 == 2:
                emit(st, "\tleaq " + str(8 * (10 + slot3)) + "(%rbx), " + a0)
                emit(st, "\tmovq $" + str(kind3) + ", " + a1)
                emit_machine_call(st, "pa_gen_slot_release")
            kk3 += 2
        emit(st, ".Lgengcreldone" + str(gi3) + ":")
        if sh3 > 0:
            emit(st, "\taddq $" + str(sh3) + ", %rsp")
        emit(st, "\tpopq %rbx")
        abi_cfi(st, "\t.cfi_def_cfa_offset 8")
        abi_cfi(st, "\t.cfi_restore %rbx")
        emit(st, "\tret")
        abi_cfi(st, "\t.cfi_endproc")
        gi3 += 1
    if len(m.cls_names) > 0:
        emit_class_dynwrappers(m, st)
    if len(m.cls_names) > 0:
        emit_class_dtors(m, st)

def emit_body_span(st: EmitState, m: Module, lo: int, hi: int) -> list[str]:
    # Spill insertion only looks back into the current function. Compact
    # completed lines between functions; both consumers join with LF.
    chunks: list[str] = []
    ix: int = lo
    while ix < hi:
        emit_func(st, m, m.funcs[ix])
        ix += 1
        if len(st.out) >= 16384:
            chunks.append("\n".join(st.out))
            st.out.clear()
    return chunks

def emit_debug_span(st: EmitState, lo: int, hi: int) -> None:
    # emit_func appends debug records in function order. Consume each exactly once.
    ri: int = 0
    fi: int = lo
    while fi < hi:
        emit(st, q(".LdbgStart" + str(fi)))
        emit(st, q(".Lfnname" + str(fi)))
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        while ri < len(st.rec_fn) and st.rec_fn[ri] == fi:
            emit(st, q(st.rec_label[ri]))
            emit(st, q(".Lfnname" + str(st.rec_origin[ri])))
            emit(st, "\t.long " + str(st.rec_line[ri]))
            emit(st, "\t.long 0")
            ri += 1
        emit(st, q(".LdbgEnd" + str(fi)))
        emit(st, "\t.quad 0")
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        fi += 1
    if ri != len(st.rec_fn):
        raise ValueError("out-of-order debug locations")

def emit_module_tail(st: EmitState, m: Module, rows: list[str], count: int) -> None:
    i: int = 0
    while i < len(m.funcs):
        # Resume functions have no closure shim.
        if m.funcs[i].is_gen == 0:
            emit_closure_shim(st, m.funcs[i], i)
        i += 1
    # C callback trampolines registered during emit_func.
    emit_callback_trampolines(st)
    abi_section_relro(st)
    emit(st, "\t.align 8")
    emit(st, ".Ldbgtab:")
    emit(st, q(".Ldbfile"))
    emit(st, q(".Ldbg_entries"))
    emit(st, q(str(2 * len(m.funcs) + count)))
    emit(st, ".Ldbg_entries:")
    if not rows:
        emit_debug_span(st, 0, len(m.funcs))
    else:
        for part in rows:
            emit(st, part)
    # Dispatch entry main vs imported module init wrapper.
    if m.plan.identity.entry == 1:
        asm_emit_main(st, m)
    else:
        asm_emit_module_init(st, m)
    if st.vect_dbg != 0:
        emit(st, "\t# VECT_DBG vect_hits=" + str(st.vect_hits) +
             " vect_target_gated=" + str(st.vect_gated) +
             " vect_scalar_blocks=" + str(st.vect_scalar) +
             " fpwin_packed_windows=" + str(st.fpwin_hits) +
             " fpwin_pairs=" + str(st.fpwin_pairs) +
             " fpwin_scalar_windows=" + str(st.fpwin_scalar))

def emit_module(m: Module) -> list[str]:
    pgo_validate_profile(m)
    pgo_write_schema(m)
    st: EmitState = new_state_for_plan(0, m.plan)
    emit_module_head(st, m)
    chunks: list[str] = emit_body_span(st, m, 0, len(m.funcs))
    rows: list[str] = []
    emit_module_tail(st, m, rows, len(st.rec_line))
    pgo_write_confirm(m)
    if not chunks:
        return st.out
    if len(st.out) > 0:
        chunks.append("\n".join(st.out))
    return chunks


# pa_subprocess_run takes mixed int/float args (argv/flags/cwd/modes in %rdi/%rsi/%rdx/%rcx, timeout in %xmm0);
# getters and helpers use ordinary SysV ABI.
NATIVE_RT_PREFIXES += ["pa_subprocess_", "pa_popen_"]
# Imported modules emit pyadamas$<enc(mod)>$v$0$ globals, ready/init, roots, and class exports;
# entry uses main (process init), imported modules use init wrapper tail-jumping to __pa_init.


def has_dyn_adapter(m: Module) -> bool:
    i: int = 0
    while i < len(m.funcs):
        if m.funcs[i].irname[0:14] == "__pa$dynbound_":
            return True
        i += 1
    return False


def emit_dyn_arity(st: EmitState, m: Module) -> None:
    # Resolve closure param count from its own shim address (exclude async/gen resume entries).
    if not has_dyn_adapter(m):
        return
    count: int = 0
    i: int = 0
    while i < len(m.funcs):
        if m.funcs[i].is_gen == 0:
            count += 1
        i += 1
    emit(st, "\t.align 8")
    emit(st, ".Ldynarity:")
    emit(st, q(str(count)))
    i = 0
    while i < len(m.funcs):
        if m.funcs[i].is_gen == 0:
            emit(st, q(".Lshim" + str(i)))
            emit(st, q(str(len(m.funcs[i].params))))
        i += 1


def register_dyn_arity(st: EmitState, m: Module) -> None:
    if has_dyn_adapter(m):
        emit(st, "\tleaq .Ldynarity(%rip), " + st.abi.arg_int[0])
        emit_machine_call(st, "pa_dyn_register_arity")


def asm_emit_main(st: EmitState, m: Module) -> None:
    # Entry module main: process init + call __pa_main.
    a0: str = st.abi.arg_int[0]
    a1: str = st.abi.arg_int[1]
    a2: str = st.abi.arg_int[2]
    sh: int = st.abi.shadow_space
    off0: str = "" if sh == 0 else str(sh)
    emit(st, "\t.text")
    emit(st, "\t.globl main")
    abi_emit_type_func(st, "main")
    emit(st, "main:")
    abi_func_start(st, "main")
    emit(st, "\tpushq %rbp")
    abi_func_push(st, "%rbp", 16)
    emit(st, "\tmovq %rsp, %rbp")
    abi_cfi(st, "\t.cfi_def_cfa_register %rbp")
    emit(st, "\tsubq $" + str(16 + sh) + ", %rsp")
    if st.abi.win64 == 1:
        emit(st, "\t.seh_stackalloc " + str(16 + sh))
        emit(st, "\t.seh_endprologue")
    emit(st, "\tmovq " + a0 + ", " + off0 + "(%rsp)")
    emit(st, "\tmovq " + a1 + ", " + str(sh + 8) + "(%rsp)")
    if m.has_del_class == 1 and st.abi.win64 == 1:
        emit(st, "\tmovq $1, pa_has_del_classes(%rip)")
    emit(st, "\tleaq " + m.plan.prefix + "$roots(%rip), " + a0)
    # GC roots table counts only local (non-external) globals.
    local_n: int = 0
    gi2: int = 0
    while gi2 < len(m.globals):
        if extern_global_name(m.globals[gi2]) == 0:
            local_n += 1
        gi2 += 1
    emit(st, "\tmovq $" + str(local_n) + ", " + a1)
    emit(st, "\tmovq %rbp, " + a2)
    emit_machine_call(st, "pa_gc_init")
    emit_machine_call(st, "pa_rc_stats_init")
    # Index enablement is process-wide because imported modules may use dynamic probes.
    if st.span_needs_index == 0 and (m.plan.link_closure == 0 or len(m.imports) == 0) and module_has_unknown_vreg(m) == 0 and module_has_big(m) == 0:
        emit_machine_call(st, "pa_disable_unknown_index")
    emit(st, "\tleaq .Lstrtab(%rip), " + a0)
    emit(st, "\tmovq $" + str(len(m.strings) + len(m.bigs)) + ", " + a1)
    emit_machine_call(st, "pa_register_literals")
    emit_machine_call(st, "pa_static_strs_init")
    if m.has_named_classes == 1:
        emit(st, "\tleaq .Lvtnamesreg(%rip), " + a0)
        emit_machine_call(st, "pa_dyn_register_meta")
    register_dyn_arity(st, m)
    emit(st, "\tleaq .Ldbgtab(%rip), " + a0)
    emit_machine_call(st, "pa_debug_register")
    emit(st, "\tmovslq " + off0 + "(%rsp), " + a0)
    emit(st, "\tmovq " + str(sh + 8) + "(%rsp), " + a1)
    emit_machine_call(st, "pa_sys_set_args")
    if sh == 0:
        emit(st, "\taddq $16, %rsp")
    emit_machine_call(st, entry_ref(m.plan, 0))
    if sh > 0:
        emit(st, "\taddq $" + str(16 + sh) + ", %rsp")
    emit(st, "\tpopq %rbp")
    abi_cfi(st, "\t.cfi_def_cfa %rsp, 8")
    emit(st, "\tret")
    abi_func_end(st)
    abi_emit_size_func(st, "main")
    emit_eh_tables(st)
    abi_emit_gnu_stack(st)


def asm_emit_module_init(st: EmitState, m: Module) -> None:
    # Imported module init registers literals, class metadata, and debug tables, then tail-jumps to __pa_init.
    sym: str = m.plan.prefix + "$init"
    a0: str = st.abi.arg_int[0]
    a1: str = st.abi.arg_int[1]
    sh: int = st.abi.shadow_space
    emit(st, "\t.text")
    emit(st, "\t.globl " + sym)
    abi_emit_type_func(st, sym)
    emit(st, sym + ":")
    abi_func_start(st, sym)
    emit(st, "\tpushq %rbp")
    abi_func_push(st, "%rbp", 16)
    emit(st, "\tmovq %rsp, %rbp")
    abi_cfi(st, "\t.cfi_def_cfa_register %rbp")
    if sh > 0:
        emit(st, "\tsubq $" + str(sh) + ", %rsp")
        abi_func_alloc(st, sh, 0)
    abi_seh_endprolog(st)
    if m.has_del_class == 1 and st.abi.win64 == 1:
        emit(st, "\tmovq $1, pa_has_del_classes(%rip)")
    emit(st, "\tleaq .Lstrtab(%rip), " + a0)
    emit(st, "\tmovq $" + str(len(m.strings) + len(m.bigs)) + ", " + a1)
    emit_machine_call(st, "pa_register_literals")
    emit_machine_call(st, "pa_static_strs_init")
    if m.has_named_classes == 1:
        emit(st, "\tleaq .Lvtnamesreg(%rip), " + a0)
        emit_machine_call(st, "pa_dyn_register_meta")
    register_dyn_arity(st, m)
    emit(st, "\tleaq .Ldbgtab(%rip), " + a0)
    emit_machine_call(st, "pa_debug_register")
    if sh > 0:
        emit(st, "\taddq $" + str(sh) + ", %rsp")
    emit(st, "\tpopq %rbp")
    abi_cfi(st, "\t.cfi_def_cfa %rsp, 8")
    emit(st, "\tjmp " + entry_ref(m.plan, 0))
    abi_func_end(st)
    emit_eh_tables(st)
    abi_emit_gnu_stack(st)


def asm_emit_module_ready(st: EmitState, m: Module) -> None:
    # One-shot init flag (.bss $ready) placed between roots and class metadata.
    if m.plan.identity.entry == 1:
        return
    sym: str = m.plan.prefix + "$ready"
    emit(st, "\t.bss")
    emit(st, "\t.align 8")
    emit(st, "\t.globl " + sym)
    emit(st, sym + ":")
    emit(st, "\t.zero 8")


def asm_emit_gc_add_roots(st: EmitState, m: Module) -> None:
    # Imported module __pa_init prologue registers global roots with GC.
    local_n: int = 0
    gi: int = 0
    while gi < len(m.globals):
        if extern_global_name(m.globals[gi]) == 0:
            local_n += 1
        gi += 1
    emit(st, "\tleaq " + m.plan.prefix + "$roots(%rip), " + st.abi.arg_int[0])
    emit(st, "\tmovq $" + str(local_n) + ", " + st.abi.arg_int[1])
    emit_machine_call(st, "pa_gc_add_roots")


def asm_export_class_syms(m: Module, st: EmitState, i: int, export: bool) -> None:
    # Exported table symbols point to the table start; method symbols point to code.
    emit(st, ".Lvt" + str(i) + ":")
    cn: str = m.cls_names[i]
    if export:
        emit_export_label(st, m.plan.prefix + "$vt$" + cn)
    vt: list[int] = m.cls_vtables[i]
    exts: list[str] = []
    if i < len(m.layouts):
        exts = m.layouts[i].vtable_ext
    if not vt:
        emit(st, "\t.quad 0")
    k: int = 0
    while k < len(vt):
        if vt[k] >= 0:
            emit(st, q(entry_ref(m.plan, vt[k])))
        elif k < len(exts) and exts[k] != "":
            emit(st, q(exts[k]))
        else:
            emit(st, "\t.quad 0")
        k += 1
    if export:
        pre: str = m.plan.prefix + "$ms$" + cn + "$"
        k = 0
        while k < len(vt):
            impl: str = ""
            if vt[k] >= 0:
                impl = entry_ref(m.plan, vt[k])
            elif k < len(exts) and exts[k] != "":
                impl = exts[k]
            if impl != "":
                sym: str = pre + str(k)
                emit(st, "\t.globl " + sym)
                abi_emit_hidden(st, sym)
                emit(st, "\t.set " + sym + ", " + impl)
            k += 1

def asm_append_ext_mro(m: Module, mro: list[int], i: int) -> None:
    # Imported base classes use negative indices in runtime MRO (-1-j -> .Lvtmetaext<i>_j).
    if i >= len(m.layouts):
        return
    j: int = 0
    while j < len(m.layouts[i].ext_bases):
        mro.append(-1 - j)
        j += 1

def emit_class_ext_meta(m: Module, st: EmitState, i: int) -> None:
    # Mirror metadata pointing to defining module's exported vtable/own_slots.
    if i >= len(m.layouts):
        return
    exts: list[BaseSymbols] = m.layouts[i].ext_bases
    j: int = 0
    while j < len(exts):
        e: BaseSymbols = exts[j]
        emit(st, "\t.align 8")
        emit(st, ".Lvtmetaext" + str(i) + "_" + str(j) + ":")
        emit(st, "\t.quad 0")
        emit(st, "\t.quad -1")
        emit(st, q(e.vtable))
        emit(st, q(e.offsets))
        emit(st, q(".Lcnameext" + str(i) + "_" + str(j)))
        emit(st, "\t.quad 0")
        emit(st, "\t.quad 0")
        emit(st, "\t.quad " + str(fnv1a64_str(e.qual)))
        emit(st, "\t.quad 0")
        emit(st, "\t.quad 0")
        emit(st, ".Lcnameext" + str(i) + "_" + str(j) + ":")
        emit(st, "\t.asciz \"" + asm_escape(e.qual) + "\"")
        j += 1


def emit_export_label(st: EmitState, sym: str) -> None:
    emit(st, "\t.globl " + sym)
    abi_emit_hidden(st, sym)
    emit(st, sym + ":")
