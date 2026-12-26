# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
#
# Cross-module LTO (enabled only with PYADAMAS_LTO=1, -O2/-O3, Linux x86_64 SysV).
# Closed-world subset: entry has one direct `from <mod> import`, dependencies do not
# re-import and contain only pure static integer functions with single-block arithmetic.
# Module init may only write __name__/__file__/__package__ and func.addr bindings once,
# and module functions must not write globals. Entry calls must have a single import binding.
# Optimization rewrites entry __pa_main calls into const.int/mov/bin.* while preserving
# import.module, init, bindings, and evaluation order.
#
# Summaries come from the same compilation's optimized IR (bypassing modcache).
# Entry is compiled once more after modules to consume summaries; modules do not inline across modules.

LTO_SEP: str = chr(31)
LTO_RECORDS: list[str] = []
LTO_TMP_FILES: list[str] = []
LTO_TMP_DIRS: list[str] = []
LTO_SEQ: list[int] = [0]


def lto_env_on() -> int:
    return 1 if cli_env("PYADAMAS_LTO") == "1" else 0


def lto_source_override(ctx: ModuleContext, srcpath: str, src: str) -> str:
    if (ctx.identity.entry == 1 and ctx.build.lto_entry_src != "" and
            os.path.abspath(ctx.build.lto_entry_path) == os.path.abspath(srcpath)):
        return ctx.build.lto_entry_src
    return src


def lto_build_ok(build: BuildContext) -> int:
    if build.lto_active != 1:
        return 0
    if lto_env_on() == 0:
        return 0
    if build.opt2 != 1:
        return 0
    if build.level != "2" and build.level != "3":
        return 0
    if build.target != "x86_64-sysv":
        return 0
    return 1


def lto_reset() -> None:
    LTO_RECORDS.clear()


def lto_has_records() -> int:
    return 1 if len(LTO_RECORDS) > 0 else 0


def lto_name_dynamic(nm: str) -> int:
    if (nm == "globals" or nm == "locals" or nm == "vars" or nm == "dir" or
            nm == "getattr" or nm == "setattr" or nm == "delattr" or nm == "hasattr" or
            nm == "eval" or nm == "exec" or nm == "compile" or nm == "__import__" or
            nm == "importlib" or nm == "builtins" or nm == "__builtins__" or
            nm == "__dict__" or nm == "__getattribute__" or nm == "__setattr__" or
            nm == "__delattr__" or nm == "__class__" or nm == "__mro__" or
            nm == "__subclasses__" or nm == "__globals__" or nm == "__code__" or
            nm == "__closure__" or nm == "__loader__" or nm == "__spec__"):
        return 1
    return 0


def lto_ast_dynamic(node: Node) -> int:
    h: str = node.head
    if h.startswith("Name("):
        if lto_name_dynamic(h[5:len(h) - 1]) != 0:
            return 1
    elif h.startswith("Attribute("):
        p: int = h.rfind(".")
        if p >= 0:
            if lto_name_dynamic(h[p + 1:len(h) - 1]) != 0:
                return 1
    gi: int = 0
    while gi < len(node.groups):
        gk: list[Node] = node.groups[gi].kids
        j: int = 0
        while j < len(gk):
            if lto_ast_dynamic(gk[j]) != 0:
                return 1
            j += 1
        gi += 1
    i: int = 0
    while i < len(node.kids):
        if lto_ast_dynamic(node.kids[i]) != 0:
            return 1
        i += 1
    return 0


def lto_imports_walk(node: Node, out: list[Node]) -> None:
    h: str = node.head
    if h.startswith("Import(") or h.startswith("ImportFrom("):
        out.append(node)
    i: int = 0
    while i < len(node.kids):
        lto_imports_walk(node.kids[i], out)
        i += 1


def lto_import_from_name(node: Node) -> str:
    h: str = node.head
    p0: int = h.find("(")
    p1: int = h.rfind(")")
    if p0 < 0 or p1 <= p0:
        return ""
    return h[p0 + 1:p1]


def lto_module_source_ok(src: str) -> int:
    try:
        mod: Node = parse_source(src)
    except ValueError:
        return 0
    if lto_ast_dynamic(mod) != 0:
        return 0
    i: int = 0
    while i < len(mod.kids):
        n: Node = mod.kids[i]
        if n.kind != "FUNCDEF":
            return 0
        if len(n.defaults) != 0 or len(n.kw_defaults) != 0 or len(n.decorators) != 0:
            return 0
        if n.dc_synth != 0:
            return 0
        j: int = 0
        while j < len(n.labels):
            if n.labels[j] != "pos":
                return 0
            j += 1
        i += 1
    return 1


def lto_entry_source_module(src: str) -> str:
    try:
        mod: Node = parse_source(src)
    except ValueError:
        return ""
    if lto_ast_dynamic(mod) != 0:
        return ""
    all_imps: list[Node] = []
    lto_imports_walk(mod, all_imps)
    top_imps: list[Node] = []
    i: int = 0
    while i < len(mod.kids):
        h: str = mod.kids[i].head
        if h.startswith("Import(") or h.startswith("ImportFrom("):
            top_imps.append(mod.kids[i])
        i += 1
    if len(all_imps) != 1 or len(top_imps) != 1:
        return ""
    n: Node = top_imps[0]
    if not n.head.startswith("ImportFrom("):
        return ""
    if len(n.labels) == 0 or len(n.labels) != len(n.imp_names):
        return ""
    j: int = 0
    while j < len(n.labels):
        if n.labels[j] == "*" or n.labels[j] != n.imp_names[j]:
            return ""
        j += 1
    return lto_import_from_name(n)


def lto_global_name(ir: IRModule, gid: int) -> str:
    if gid >= 0 and gid < len(ir.globals):
        return ir.globals[gid].name
    return ""


def lto_global_id(ir: IRModule, name: str) -> int:
    i: int = 0
    while i < len(ir.globals):
        if ir.globals[i].name == name:
            return i
        i += 1
    return -1


def lto_drop_module(name: str) -> None:
    i: int = 0
    while i < len(LTO_RECORDS):
        rec: str = LTO_RECORDS[i]
        p: int = rec.find(LTO_SEP)
        if p > 0 and rec[0:p] == name:
            LTO_RECORDS.pop(i)
        else:
            i += 1


def lto_int_text_ok(s: str) -> int:
    if len(s) == 0:
        return 0
    i: int = 0
    if s[0] == "-":
        if len(s) == 1:
            return 0
        i = 1
    while i < len(s):
        c: str = s[i]
        if c < "0" or c > "9":
            return 0
        i += 1
    return 1


def lto_capture_module(name: str, src: str, ir: IRModule) -> None:
    lto_drop_module(name)
    if lto_module_source_ok(src) == 0:
        return
    init_i: int = -1
    init_n: int = 0
    fi: int = 0
    while fi < len(ir.funcs):
        if ir.funcs[fi].label == "__pa_init":
            init_i = fi
            init_n += 1
        fi += 1
    if init_n != 1 or init_i < 0:
        return
    init: IRFunc = ir.funcs[init_i]
    if len(init.blocks) != 1:
        return
    ib: IRBlock = init.blocks[0]
    defs: dict[int, str] = {}
    fg_gid: list[int] = []
    fg_name: list[str] = []
    fg_func: list[int] = []
    saw_ret: int = 0
    ii: int = 0
    while ii < len(ib.insts):
        ins: IRInst = ib.insts[ii]
        op: str = ins.op
        if op == "return":
            if ii != len(ib.insts) - 1 or len(ins.uses) != 1:
                return
            saw_ret = 1
        elif op == "call.rt":
            sym: str = ins.operands.symbol
            if sym == "pa_os_path_abspath":
                # Fixed __file__ init: runtime abspath normalization of a single const.str (no user code).
                if ins.dst < 0 or len(ins.uses) != 1 or defs.get(ins.uses[0], "") != "str":
                    return
                defs[ins.dst] = "filestr"
            elif sym == "pa_rc_mark":
                if ins.dst < 0 or len(ins.uses) != 0:
                    return
                defs[ins.dst] = "mark"
            elif sym == "pa_rc_temp":
                # Allow only temporary stack protection paired with __file__ string init.
                if ins.dst >= 0 or len(ins.uses) != 1:
                    return
                td: str = defs.get(ins.uses[0], "")
                if td != "str" and td != "filestr":
                    return
            elif sym == "pa_rc_cleanup":
                if ins.dst >= 0 or len(ins.uses) != 1 or defs.get(ins.uses[0], "") != "mark":
                    return
                defs[ins.uses[0]] = "cleaned_mark"
            else:
                if sym != "pa_rc_inc" and sym != "pa_rc_dec":
                    return
                if ins.dst >= 0:
                    defs[ins.dst] = "rt"
        elif op == "func.addr":
            if ins.dst < 0:
                return
            defs[ins.dst] = "f" + str(ins.operands.function)
        elif op == "const.str":
            if ins.dst < 0:
                return
            defs[ins.dst] = "str"
        elif op == "load.global":
            if ins.dst < 0:
                return
            defs[ins.dst] = "load" + str(ins.operands.global_id)
        elif op == "const.none":
            if ins.dst < 0:
                return
            defs[ins.dst] = "none"
        elif op == "store.global":
            if len(ins.uses) != 1:
                return
            gid: int = ins.operands.global_id
            gn: str = lto_global_name(ir, gid)
            if gn == "":
                return
            desc: str = defs.get(ins.uses[0], "")
            if gn == "__name__" or gn == "__package__":
                if desc != "str":
                    return
            elif gn == "__file__":
                # Normal builds initialize __file__ via pa_os_path_abspath(const.str); canonical stores const.str directly.
                if desc != "str" and desc != "filestr":
                    return
            else:
                if not desc.startswith("f"):
                    return
                tfi: int = int(desc[1:])
                if tfi < 0 or tfi >= len(ir.funcs) or tfi == init_i:
                    return
                j: int = 0
                while j < len(fg_gid):
                    if fg_gid[j] == gid or fg_func[j] == tfi:
                        return
                    j += 1
                fg_gid.append(gid)
                fg_name.append(gn)
                fg_func.append(tfi)
        else:
            return
        ii += 1
    if saw_ret == 0:
        return
    if len(fg_func) != len(ir.funcs) - 1:
        return
    fi = 0
    while fi < len(ir.funcs):
        if fi != init_i:
            found: int = 0
            j: int = 0
            while j < len(fg_func):
                if fg_func[j] == fi:
                    found = 1
                j += 1
            if found == 0:
                return
        fi += 1
    gi: int = 0
    while gi < len(ir.globals):
        gn2: str = ir.globals[gi].name
        okg: int = 1 if (gn2 == "__name__" or gn2 == "__file__" or gn2 == "__package__") else 0
        j = 0
        while j < len(fg_name):
            if fg_name[j] == gn2:
                okg = 1
            j += 1
        if okg == 0:
            return
        gi += 1
    # Every function global must be written exactly once (the init func.addr store).
    store_n: list[int] = []
    j = 0
    while j < len(fg_gid):
        store_n.append(0)
        j += 1
    fi = 0
    while fi < len(ir.funcs):
        bi: int = 0
        while bi < len(ir.funcs[fi].blocks):
            ii = 0
            while ii < len(ir.funcs[fi].blocks[bi].insts):
                ins2: IRInst = ir.funcs[fi].blocks[bi].insts[ii]
                if ins2.op == "store.global":
                    sg: int = ins2.operands.global_id
                    j = 0
                    while j < len(fg_gid):
                        if fg_gid[j] == sg:
                            store_n[j] += 1
                        j += 1
                ii += 1
            bi += 1
        fi += 1
    j = 0
    while j < len(store_n):
        if store_n[j] != 1:
            return
        j += 1
    recs: list[str] = []
    fi = 0
    while fi < len(ir.funcs):
        if fi != init_i:
            f: IRFunc = ir.funcs[fi]
            if f.ret != "int" or len(f.blocks) != 1:
                return
            seen_slots: list[int] = []
            j = 0
            while j < len(f.params):
                if f.params[j].ty != "int":
                    return
                psl: int = f.params[j].slot
                if psl < 0 or psl >= len(f.slot_tys):
                    return
                if f.slot_tys[psl] != "int":
                    return
                k: int = 0
                while k < len(seen_slots):
                    if seen_slots[k] == psl:
                        return
                    k += 1
                seen_slots.append(psl)
                j += 1
            fg_i: int = -1
            j = 0
            while j < len(fg_func):
                if fg_func[j] == fi:
                    fg_i = j
                j += 1
            if fg_i < 0:
                return
            sig: str = "func("
            j = 0
            while j < len(f.params):
                if j > 0:
                    sig += ", "
                sig += f.params[j].ty
                j += 1
            sig += ") -> " + f.ret
            if ir.globals[fg_gid[fg_i]].ty != sig:
                return
            pslot: dict[int, int] = {}
            j = 0
            while j < len(f.params):
                pslot[f.params[j].slot] = j
                j += 1
            fdefs: dict[int, str] = {}
            ret_desc: str = ""
            fb: IRBlock = f.blocks[0]
            ii = 0
            while ii < len(fb.insts):
                ins3: IRInst = fb.insts[ii]
                op3: str = ins3.op
                if op3 == "return":
                    if ii != len(fb.insts) - 1 or len(ins3.uses) != 1:
                        return
                    ret_desc = fdefs.get(ins3.uses[0], "")
                    if ret_desc == "":
                        return
                elif op3 == "load.slot":
                    if ins3.dst < 0 or ins3.typ != "int" or len(ins3.uses) != 0:
                        return
                    if pslot.get(ins3.operands.slot, -1) < 0:
                        return
                    fdefs[ins3.dst] = "p" + str(pslot[ins3.operands.slot])
                elif op3 == "const.int":
                    if ins3.dst < 0 or ins3.typ != "int" or len(ins3.uses) != 0:
                        return
                    iv: str = ins3.operands.immediate
                    if lto_int_text_ok(iv) == 0:
                        return
                    fdefs[ins3.dst] = "c" + iv
                elif op3 == "mov":
                    if ins3.dst < 0 or ins3.typ != "int" or len(ins3.uses) != 1:
                        return
                    md: str = fdefs.get(ins3.uses[0], "")
                    if md == "":
                        return
                    fdefs[ins3.dst] = md
                elif (op3 == "bin.add" or op3 == "bin.sub" or op3 == "bin.mul" or
                        op3 == "bin.and" or op3 == "bin.or" or op3 == "bin.xor"):
                    if ins3.dst < 0 or ins3.typ != "int" or len(ins3.uses) != 2:
                        return
                    da: str = fdefs.get(ins3.uses[0], "")
                    db: str = fdefs.get(ins3.uses[1], "")
                    if len(da) == 0 or len(db) == 0:
                        return
                    if da[0] != "p" or db[0] != "p":
                        return
                    fdefs[ins3.dst] = "b" + op3 + ":" + da + ":" + db
                else:
                    return
                ii += 1
            if ret_desc == "":
                return
            kind: str = ""
            op4: str = ""
            aa: str = ""
            bb: str = ""
            if ret_desc[0] == "c":
                kind = "const"
                aa = ret_desc[1:]
            elif ret_desc[0] == "p":
                kind = "param"
                aa = ret_desc[1:]
            elif ret_desc[0] == "b":
                c1: int = ret_desc.find(":")
                if c1 < 0:
                    return
                c2: int = ret_desc.find(":", c1 + 1)
                if c2 < 0:
                    return
                kind = "bin"
                op4 = ret_desc[1:c1]
                aa = ret_desc[c1 + 1:c2]
                bb = ret_desc[c2 + 1:]
                if len(aa) == 0 or len(bb) == 0 or aa[0] != "p" or bb[0] != "p":
                    return
                if int(aa[1:]) < 0 or int(aa[1:]) >= len(f.params):
                    return
                if int(bb[1:]) < 0 or int(bb[1:]) >= len(f.params):
                    return
            else:
                return
            rec: str = (name + LTO_SEP + fg_name[fg_i] + LTO_SEP + sig + LTO_SEP +
                        str(len(f.params)) + LTO_SEP + kind + LTO_SEP + op4 + LTO_SEP +
                        aa + LTO_SEP + bb)
            recs.append(rec)
        fi += 1
    j = 0
    while j < len(recs):
        LTO_RECORDS.append(recs[j])
        j += 1


def lto_entry_ir_ok(ir: IRModule) -> int:
    if ir.observable_frames != 0:
        return 0
    fi: int = 0
    while fi < len(ir.funcs):
        f: IRFunc = ir.funcs[fi]
        if f.handler_flag == 1 or f.closure_flag > 0:
            return 0
        bi: int = 0
        while bi < len(f.blocks):
            ii: int = 0
            while ii < len(f.blocks[bi].insts):
                ins: IRInst = f.blocks[bi].insts[ii]
                op: str = ins.op
                if (op == "eh.begin" or op == "eh.end" or op == "eh.landing.pad" or
                        op == "setjmp" or op.startswith("gen.")):
                    return 0
                if op == "load.extern" or op == "store.extern" or op == "call.extern":
                    return 0
                if ins.rw_slot >= 0 or ins.guarded_index != 0:
                    return 0
                if op == "store.global":
                    gn: str = lto_global_name(ir, ins.operands.global_id)
                    if gn.find(".") >= 0:
                        return 0
                ii += 1
            bi += 1
        fi += 1
    return 1


def lto_reach_blocks(f: IRFunc) -> list[int]:
    reach: list[int] = []
    bi: int = 0
    while bi < len(f.blocks):
        reach.append(0)
        bi += 1
    if len(reach) == 0:
        return reach
    succ: list[list[int]] = ir_func_succs(f)
    reach[0] = 1
    work: list[int] = [0]
    while len(work) > 0:
        b: int = work.pop()
        k: int = 0
        while k < len(succ[b]):
            t: int = succ[b][k]
            if t >= 0 and t < len(reach) and reach[t] == 0:
                reach[t] = 1
                work.append(t)
            k += 1
    return reach


def lto_dominators(f: IRFunc, reach: list[int]) -> list[list[int]]:
    pred: list[list[int]] = ir_func_preds(f)
    return ir_dominators(pred, reach)


def lto_before(dom: list[list[int]], reach: list[int], ba: int, ia: int,
               bb: int, ib: int) -> int:
    if ba < 0 or bb < 0 or ba >= len(reach) or bb >= len(reach):
        return 0
    if reach[ba] != 1 or reach[bb] != 1:
        return 0
    if ir_dominates(dom, ba, bb) == 0:
        return 0
    if ba == bb and ia >= ib:
        return 0
    return 1


def lto_apply_entry(ir: IRModule, src: str) -> int:
    if len(LTO_RECORDS) == 0:
        return 0
    mod_name: str = lto_entry_source_module(src)
    if mod_name == "":
        return 0
    main_i: int = -1
    main_n: int = 0
    fi: int = 0
    while fi < len(ir.funcs):
        if ir.funcs[fi].label == "__pa_main":
            main_i = fi
            main_n += 1
        fi += 1
    if main_n != 1 or main_i < 0:
        return 0
    main: IRFunc = ir.funcs[main_i]
    if lto_entry_ir_ok(ir) == 0:
        return 0
    reach: list[int] = lto_reach_blocks(main)
    if len(reach) == 0 or reach[0] != 1:
        return 0
    dom: list[list[int]] = lto_dominators(main, reach)
    imp_n: int = 0
    imp_b: int = -1
    imp_p: int = -1
    fi = 0
    while fi < len(ir.funcs):
        bi: int = 0
        while bi < len(ir.funcs[fi].blocks):
            ii: int = 0
            while ii < len(ir.funcs[fi].blocks[bi].insts):
                if ir.funcs[fi].blocks[bi].insts[ii].op == "import.module":
                    imp_n += 1
                    if fi == main_i:
                        imp_b = bi
                        imp_p = ii
                ii += 1
            bi += 1
        fi += 1
    if imp_n != 1 or imp_b < 0 or imp_p < 0 or reach[imp_b] != 1:
        return 0
    m_local: list[int] = []
    m_sig: list[str] = []
    m_nparam: list[int] = []
    m_kind: list[str] = []
    m_op: list[str] = []
    m_a: list[str] = []
    m_b: list[str] = []
    m_store_b: list[int] = []
    m_store_p: list[int] = []
    ri: int = 0
    while ri < len(LTO_RECORDS):
        rec: str = LTO_RECORDS[ri]
        fs: list[str] = rec.split(LTO_SEP)
        ri += 1
        if len(fs) != 8 or fs[0] != mod_name:
            continue
        fname: str = fs[1]
        sig: str = fs[2]
        nparam: int = int(fs[3])
        local_gid: int = lto_global_id(ir, fname)
        ext_gid: int = lto_global_id(ir, mod_name + "." + fname)
        if local_gid < 0 or ext_gid < 0:
            continue
        if ir.globals[local_gid].ty != sig or ir.globals[ext_gid].ty != sig:
            continue
        lcount: int = 0
        ecount: int = 0
        store_b: int = -1
        store_p: int = -1
        store_v: int = -1
        fi = 0
        while fi < len(ir.funcs):
            bi = 0
            while bi < len(ir.funcs[fi].blocks):
                ii = 0
                while ii < len(ir.funcs[fi].blocks[bi].insts):
                    ins: IRInst = ir.funcs[fi].blocks[bi].insts[ii]
                    if ins.op == "store.global":
                        gid: int = ins.operands.global_id
                        if gid == local_gid:
                            lcount += 1
                            if fi == main_i and len(ins.uses) == 1:
                                store_b = bi
                                store_p = ii
                                store_v = ins.uses[0]
                        if gid == ext_gid:
                            ecount += 1
                    ii += 1
                bi += 1
            fi += 1
        if lcount != 1 or ecount != 0 or store_b < 0 or store_p < 0 or store_v < 0:
            continue
        if reach[store_b] != 1:
            continue
        dcount: int = 0
        dok: int = 0
        def_b: int = -1
        def_p: int = -1
        bi = 0
        while bi < len(main.blocks):
            ii = 0
            while ii < len(main.blocks[bi].insts):
                ins2: IRInst = main.blocks[bi].insts[ii]
                if ins2.dst == store_v:
                    dcount += 1
                    if ins2.op == "load.global" and ins2.operands.global_id == ext_gid:
                        dok = 1
                        def_b = bi
                        def_p = ii
                ii += 1
            bi += 1
        if dcount != 1 or dok != 1:
            continue
        if lto_before(dom, reach, imp_b, imp_p, def_b, def_p) == 0:
            continue
        if lto_before(dom, reach, def_b, def_p, store_b, store_p) == 0:
            continue
        m_local.append(local_gid)
        m_sig.append(sig)
        m_nparam.append(nparam)
        m_kind.append(fs[4])
        m_op.append(fs[5])
        m_a.append(fs[6])
        m_b.append(fs[7])
        m_store_b.append(store_b)
        m_store_p.append(store_p)
    if len(m_local) == 0:
        return 0
    replaced: int = 0
    bi = 0
    while bi < len(main.blocks):
        ii = 0
        while ii < len(main.blocks[bi].insts):
            ins3: IRInst = main.blocks[bi].insts[ii]
            call_pos: int = ii
            ii += 1
            if ins3.op != "call" or ins3.dst < 0 or ins3.typ != "int" or len(ins3.uses) < 1:
                continue
            if reach[bi] != 1:
                continue
            callee: int = ins3.uses[0]
            defn: int = 0
            callee_gid: int = -1
            load_b: int = -1
            load_p: int = -1
            bj = 0
            while bj < len(main.blocks):
                ij = 0
                while ij < len(main.blocks[bj].insts):
                    d: IRInst = main.blocks[bj].insts[ij]
                    if d.dst == callee:
                        defn += 1
                        if d.op == "load.global":
                            callee_gid = d.operands.global_id
                            load_b = bj
                            load_p = ij
                    ij += 1
                bj += 1
            if defn != 1 or callee_gid < 0:
                continue
            mi: int = -1
            j: int = 0
            while j < len(m_local):
                if m_local[j] == callee_gid:
                    mi = j
                j += 1
            if mi < 0:
                continue
            if len(ins3.uses) != m_nparam[mi] + 1:
                continue
            if load_b < 0 or load_p < 0:
                continue
            if lto_before(dom, reach, m_store_b[mi], m_store_p[mi], load_b, load_p) == 0:
                continue
            if lto_before(dom, reach, load_b, load_p, bi, call_pos) == 0:
                continue
            arg_ok: int = 1
            ai: int = 1
            while ai < len(ins3.uses):
                av: int = ins3.uses[ai]
                adef: int = 0
                aty: str = ""
                ab: int = -1
                ap: int = -1
                bj2: int = 0
                while bj2 < len(main.blocks):
                    ij2: int = 0
                    while ij2 < len(main.blocks[bj2].insts):
                        d2: IRInst = main.blocks[bj2].insts[ij2]
                        if d2.dst == av:
                            adef += 1
                            aty = d2.typ
                            ab = bj2
                            ap = ij2
                        ij2 += 1
                    bj2 += 1
                if adef != 1 or aty != "int":
                    arg_ok = 0
                elif lto_before(dom, reach, ab, ap, bi, call_pos) == 0:
                    arg_ok = 0
                ai += 1
            if arg_ok == 0:
                continue
            kind2: str = m_kind[mi]
            dst0: int = ins3.dst
            if kind2 == "const":
                ir_set_number(ins3, dst0, "const.int", m_a[mi])
                replaced += 1
            elif kind2 == "param":
                pi: int = int(m_a[mi])
                if pi < 0 or pi >= m_nparam[mi]:
                    continue
                arg: int = ins3.uses[1 + pi]
                ir_reset_inst(ins3, "mov", dst0)
                ins3.uses.append(arg)
                ir_inst_rebuild(ins3)
                replaced += 1
            elif kind2 == "bin":
                da: str = m_a[mi]
                db: str = m_b[mi]
                if len(da) == 0 or len(db) == 0 or da[0] != "p" or db[0] != "p":
                    continue
                pi = int(da[1:])
                pj: int = int(db[1:])
                if pi < 0 or pj < 0 or pi >= m_nparam[mi] or pj >= m_nparam[mi]:
                    continue
                op5: str = m_op[mi]
                if (op5 != "bin.add" and op5 != "bin.sub" and op5 != "bin.mul" and
                        op5 != "bin.and" and op5 != "bin.or" and op5 != "bin.xor"):
                    continue
                a0: int = ins3.uses[1 + pi]
                a1: int = ins3.uses[1 + pj]
                ir_reset_inst(ins3, op5, dst0)
                ins3.uses.append(a0)
                ins3.uses.append(a1)
                ir_inst_rebuild(ins3)
                replaced += 1
        bi += 1
    return replaced


def lto_compile_hook(ctx: ModuleContext, src: str, irtxt: str) -> str:
    if lto_build_ok(ctx.build) == 0:
        return irtxt
    if ctx.identity.entry == 0:
        if ctx.transfer == PC_OPTIMIZED and len(ctx.optimized) > 0:
            lto_capture_module(ctx.identity.runtime_name, src, ctx.optimized[0])
        elif irtxt != "":
            try:
                m: IRModule = ir_parse_text(irtxt)
            except ValueError:
                return irtxt
            lto_capture_module(ctx.identity.runtime_name, src, m)
        return irtxt
    if lto_has_records() == 0:
        return irtxt
    if ctx.transfer == PC_OPTIMIZED and len(ctx.optimized) > 0:
        lto_apply_entry(ctx.optimized[0], src)
        if ctx.build.verify_ir != 0 and lto_has_records() != 0:
            verify_pass_ir(ctx.optimized[0], "lto")
        return irtxt
    if irtxt != "":
        try:
            me: IRModule = ir_parse_text(irtxt)
        except ValueError:
            return irtxt
        lto_apply_entry(me, src)
        if ctx.build.verify_ir != 0 and lto_has_records() != 0:
            verify_pass_ir(me, "lto")
        return ir_emit_text(me)
    return irtxt


def lto_register_file(path: str) -> None:
    i: int = 0
    while i < len(LTO_TMP_FILES):
        if LTO_TMP_FILES[i] == path:
            return
        i += 1
    LTO_TMP_FILES.append(path)


def lto_work_dir(build: BuildContext) -> str:
    if build.lto_dir != "":
        return build.lto_dir
    if build.lto_base == "":
        return ""
    n: int = 0
    while n < 1000:
        d: str = build.lto_base + "/lto-" + str(os.getpid()) + "-" + str(LTO_SEQ[0])
        LTO_SEQ[0] += 1
        try:
            # exist_ok=False ensures exclusive creation (EEXIST even for symlinks); retry with next index on collision.
            os.makedirs(d, False)
        except OSError:
            n += 1
            continue
        LTO_TMP_DIRS.append(d)
        build.lto_dir = d
        return d
    return ""


def lto_cleanup_tmp() -> None:
    i: int = 0
    while i < len(LTO_TMP_FILES):
        cli_rm(LTO_TMP_FILES[i])
        i += 1
    LTO_TMP_FILES.clear()
    i = 0
    while i < len(LTO_TMP_DIRS):
        cli_rmdir(LTO_TMP_DIRS[i])
        i += 1
    LTO_TMP_DIRS.clear()


def lto_activate(build: BuildContext, target: str, asan: bool, compile_only: bool) -> None:
    build.lto_active = 0
    build.lto_base = ""
    build.lto_dir = ""
    build.lto_entry_src = ""
    build.lto_entry_path = ""
    if (compile_only == False and asan == False and target == "x86_64-sysv" and
            build.opt2 == 1 and (build.level == "2" or build.level == "3") and
            lto_env_on() != 0):
        build.lto_active = 1


def lto_chain_entry(src: str, sp: str, build: BuildContext,
                    mo: tuple[list[str], int]) -> int:
    if mo[1] == 0 and lto_build_ok(build) != 0 and lto_has_records() != 0:
        return cli_compile_one(src, sp, build)
    return 0


def lto_chain_run(src: str, sp: str, build: BuildContext) -> tuple[list[str], int]:
    build.link_closure = 1
    if lto_build_ok(build) != 0:
        lto_reset()
        lto_cleanup_tmp()
        build.lto_entry_src = read_source(src)
        build.lto_entry_path = os.path.abspath(src)
    idir: str = os.path.dirname(os.path.realpath(src))
    rc: int = cli_compile_one(src, sp, build)
    if rc != 0:
        return ([], rc)
    mo: tuple[list[str], int] = cli_module_objects(sp, idir, build)
    if mo[1] != 4:
        rc = lto_chain_entry(src, sp, build, mo)
        if rc != 0:
            return ([], rc)
        return mo
    build.links.clear()
    build.tags = 1
    if lto_build_ok(build) != 0:
        lto_reset()
    rc = cli_compile_one(src, sp, build)
    if rc != 0:
        return ([], rc)
    mo = cli_module_objects(sp, idir, build)
    rc = lto_chain_entry(src, sp, build, mo)
    if rc != 0:
        return ([], rc)
    return mo
