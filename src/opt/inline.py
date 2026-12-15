# R50：静态小函数内联和函数值直调，移植自 src/opt/inline.cpp。
# 先收集全局函数、引用环境和递归关系，再克隆小函数并重排槽、虚拟寄存器及控制流。
# §文本层口径（pa 是 IR 文本 -> IR 文本，C++ 是 IR 对象 -> 对象）：
#  1) vreg 编号：C++ vreg_ty 可能含 lower 期已删指令的尾部幽灵；本 pass 用「当前文本
#     最大 vreg + 1」并**显式维护每函数 nv**（内联追加的 vreg 也计入），与受控链 oracle
#     的 't' 模式（vreg_ty 截到文本口径）逐字节可比。
#  2) slot_owned / slot_unknown（C++ 内部 flag）文本不可见：由降级器发射的 IR 形状机械
#     反推 —— owned = 「该槽存在 load.slot 且其 dst 被 pa_rc_dec/pa_rc_dec_unknown/
#     pa_rc_dec_exit 消费」（lower 的 exit release/覆盖释放同形）；unknown = 槽静态类型
#     为 `unknown`。canonical 404 语料上与 oracle 内部 flag 逐槽一致（见 check 工具）。
#  3) can_inline（C++ 内部 flag）：C++ = simple_closure（env/cells 均空）&& !has_handlers
#     && 无装饰器/varargs；R61 起 env_slot/cells 由 lower 进程内交接（IRFunc.closure_flag，
#     见 ir_optmeta.py），文本层兜底判据 = 无 eh.* op（has_handlers）、非 `__pa_new_*`
#     合成构造包装、非含 gen.* op 的 suspendable 包装/resume（R60：C++ gen_suspend.cpp
#     的包装不置 can_inline，resume 置 is_generator）。
#  4) vreg_nonneg（R15 非负标记）文本不可见：内联克隆体的 asm 侧常数取模可能回退有符号
#     路径；与 oracle 的 IR 逐字节不受影响，asm 性能可能略低于 C++（记录，不静默）。
# 门控：pa_compiler --opt=inline（仅内联链，与 oracle 'n' 同口径）/ --opt=all（fold → inline → licm → ilv → bce，与 C++ 固定 pass 相对顺序一致）；默认路径零调用。
# 拼接顺序（tools/selfhost_manifest.py）：lower -> ir -> opt -> pc；opt 组内
# opt_fold -> opt_licm -> opt_bce -> opt_ilv -> opt_inline（运行时函数均在全模块加载后
# 才被调用；opt_inline 复用 opt_bce 的 bce_ty_heap/bce_rt_name 等分析）。
# 统计：[sites, rewrites, changed_funcs]（pa 无 global 语句，靠 list 原地改；与其它 opt 段同约定）。

INL_MAX_INST: int = 48
INL_MAX_BLOCKS: int = 12
INL_MAX_SITES: int = 24
INL_MAX_GROWTH: int = 256

# [sites, rewrites, changed_funcs]


# 构造一条新 IR 指令（line=0 = dump 不写 @N；内联新建专用）。
def inl_inst(op: str, dst: int, dash: int, args: str, typ: str, line: int) -> IRInst:
    ins: IRInst = IRInst()
    ins.dst = dst
    ins.dash = dash
    ins.op = op
    ins.args = args
    ins.typ = typ
    ins.line = line
    ins.uses = ir_vregs_in(args)
    return ins

def inl_minus_list(n: int) -> list[int]:
    res: list[int] = []
    i: int = 0
    while i < n:
        res.append(-1)
        i += 1
    return res

# 静态类型 = C++ TypePtr 是否为 unknown（nullptr 或 TyKind::Unknown 的文本面）。
def inl_ty_unk(t: str) -> int:
    if t == "" or t == "unknown":
        return 1
    return 0

def inl_ty_heap(t: str) -> int:
    return bce_ty_heap(t)

# 文本里 %<digits> 的 vreg 重映射：rsub 优先（只读形参 LoadSlot 的 dst -> 调用点实参），
# 其余走 vmap（vmap 恒为稠密映射，长度 = callee nv）。
def inl_remap_vreg_text(s: str, vmap: list[int], nv: int, rsub: list[int]) -> str:
    out: str = ""
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c == "%":
            j: int = ir_digits_end(s, i + 1)
            if j == i + 1:
                raise ValueError("opt_inline: '%' without vreg digits: " + s)
            r: int = int(s[i + 1:j])
            if r >= 0 and r < nv:
                if rsub[r] >= 0:
                    r = rsub[r]
                else:
                    r = vmap[r]
            out += "%" + str(r)
            i = j
        else:
            out += c
            i += 1
    return out

# 槽号重映射（load.slot/store.slot/slot.addr 的 args；C++ clone_into 的 idx 重映射）。
def inl_remap_slot_text(a: str, ns: int, slot_map: list[int]) -> str:
    if len(a) < 2 or a[0] != "s":
        raise ValueError("opt_inline: bad slot arg: " + a)
    j: int = ir_digits_end(a, 1)
    if j == 1:
        raise ValueError("opt_inline: bad slot arg: " + a)
    s: int = int(a[1:j])
    if s >= 0 and s < ns:
        s = slot_map[s]
    return "s" + str(s) + a[j:]

def inl_parse_vreg_tok(t: str) -> int:
    s: str = ir_strip(t)
    if len(s) < 2 or s[0] != "%":
        raise ValueError("opt_inline: bad vreg token: " + t)
    j: int = ir_digits_end(s, 1)
    if j != len(s):
        raise ValueError("opt_inline: bad vreg token: " + t)
    return int(s[1:j])

def inl_remap_bb_values(a: str, base: int) -> str:
    # "bb<T>" -> "bb<base+T>"：branch 的 cond 先按 vreg 重映射过，替换全部 bb 记号。
    out: str = ""
    i: int = 0
    while i < len(a):
        if a[i] == "b" and i + 1 < len(a) and a[i + 1] == "b":
            j: int = ir_digits_end(a, i + 2)
            if j == i + 2:
                raise ValueError("opt_inline: bad bb token: " + a)
            out += "bb" + str(base + int(a[i + 2:j]))
            i = j
        else:
            out += a[i]
            i += 1
    return out

# 克隆 callee 单条指令（C++ clone_into 的文本等价物）：vreg 全重映射、槽号重放、
# base>=0 时块目标 +base。dst 在 reg_subst 里的只读形参 LoadSlot 由调用方跳过。
def inl_clone_inst(src: IRInst, base: int, vmap: list[int], nv: int, rsub: list[int],
                   slot_map: list[int], ns: int, cidx: int) -> IRInst:
    dst: int = -1
    if src.dst >= 0:
        dst = vmap[src.dst]
    a: str = inl_remap_vreg_text(src.args, vmap, nv, rsub)
    if src.op == "load.slot" or src.op == "store.slot" or src.op == "slot.addr":
        a = inl_remap_slot_text(a, ns, slot_map)
    if base >= 0 and (src.op == "jump" or src.op == "branch"):
        a = inl_remap_bb_values(a, base)
    ins: IRInst = inl_inst(src.op, dst, src.dash, a, src.typ, src.line)
    # R72 M4：C++ clone_into 的 debug_origin（嵌套内联保留最内层已有标记）。
    if src.origin < 0:
        ins.origin = cidx
    else:
        ins.origin = src.origin
    return ins

# 旧块（内联点之后搬走的块 / suffix）的块引用重编号：>= insert_at 的目标 += shift。
def inl_remap_old_targets(ins: IRInst, insert_at: int, shift: int) -> None:
    if ins.op == "jump" or ins.op == "branch":
        out: str = ""
        i: int = 0
        a: str = ins.args
        while i < len(a):
            if a[i] == "b" and i + 1 < len(a) and a[i + 1] == "b":
                j: int = ir_digits_end(a, i + 2)
                if j == i + 2:
                    raise ValueError("opt_inline: bad bb token: " + a)
                t: int = int(a[i + 2:j])
                if t >= insert_at:
                    t += shift
                out += "bb" + str(t)
                i = j
            else:
                out += a[i]
                i += 1
        ir_inst_set(ins, ins.dst, ins.dash, ins.op, out)

# call 类指令的实参 vreg 表（括号内），以及实参个数。
def inl_call_args(ins: IRInst) -> list[int]:
    a: str = ins.args
    p: int = ir_find_char(a, "(", 0)
    if p < 0:
        return []
    e: int = len(a)
    while e > p + 1 and a[e - 1] != ")":
        e -= 1
    inner: str = a[p + 1:e - 1]
    res: list[int] = []
    toks: list[str] = ir_split_top_commas(inner)
    k: int = 0
    while k < len(toks):
        res.append(inl_parse_vreg_tok(toks[k]))
        k += 1
    return res

# call 指令的「被调值」vreg（`%f(args)` 的 %f；call.direct 没有）。
def inl_call_value(ins: IRInst) -> int:
    a: str = ins.args
    if len(a) < 2 or a[0] != "%":
        return -1
    return inl_parse_vreg_tok(a[:ir_find_char(a, "(", 1)])

# 函数内当前文本 vreg 数（最大 vreg + 1；与 ir_func_vreg_count 同口径）。
def inl_text_nv(f: IRFunc) -> int:
    return ir_func_vreg_count(f)

def inl_func_inst_count(f: IRFunc) -> int:
    n: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        n += len(f.blocks[bi].insts)
        bi += 1
    return n

def inl_has_eh(f: IRFunc) -> int:
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        k: int = 0
        while k < len(insts):
            op: str = insts[k].op
            if op == "eh.begin" or op == "eh.end" or op == "eh.landing.pad":
                return 1
            k += 1
        bi += 1
    return 0

# 合成类构造包装（lower/class_lower.cpp 的 __pa_new_*）：C++ can_inline 默认 false。
def inl_label_synthetic(label: str) -> int:
    if len(label) >= 9 and label[0:9] == "__pa_new_":
        return 1
    return 0

# can_inline 的文本层判据（见头注释 §文本层口径 3）。
# A raw direct call does not perform dynamic result boxing. Inlining a
# tagged word also loses the incoming slot tag when it is copied to a local.
def inl_call_abi_safe(f: IRFunc, ins: IRInst) -> int:
    if ins.op == "call" and ins.typ != f.ret and (ins.typ == "unknown" or f.ret == "float"):
        return 0
    for p in f.params:
        if p.slot >= 0 and p.slot < len(f.slot_tys) and f.slot_tys[p.slot] == "unknown":
            return 0
    return 1

def inl_can_inline(f: IRFunc) -> int:
    # R61：C++ simple_closure = closure_meta_.env.empty() && cells.empty()；closure_flag
    # 由 lower 交接（-1 = 未交接，退文本启发式）。capture_* 5 例的父函数有 cells（无 env），
    # 修前被多内联进 __pa_main。
    if f.closure_flag >= 1 or ir_func_has_handlers(f) == 1 or inl_has_eh(f) == 1:
        return 0
    if inl_label_synthetic(f.label) == 1 or inl_has_gen(f) == 1:
        return 0
    return 1

# R60：suspendable 包装（C++ can_inline=false）与 resume 函数（is_generator）含 gen.*。
def inl_has_gen(f: IRFunc) -> int:
    bi: int = 0
    while bi < len(f.blocks):
        ii: int = 0
        while ii < len(f.blocks[bi].insts):
            if f.blocks[bi].insts[ii].op[0:4] == "gen.":
                return 1
            ii += 1
        bi += 1
    return 0

# 函数 vreg -> (op, imm, idx) 定义表（C++ inline.cpp 的 defs unordered_map 文本等价物）：
# 返回 (def_op, def_imm, def_idx)；未定义的 vreg 是 "" / 0 / -1（C++ 查不到 = 跳过）。
def inl_def_tables(f: IRFunc, nv: int) -> tuple[list[str], list[int], list[int]]:
    def_op: list[str] = []
    i: int = 0
    while i < nv:
        def_op.append("")
        i += 1
    def_imm: list[int] = ir_zero_list(nv)
    def_idx: list[int] = inl_minus_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        k: int = 0
        while k < len(insts):
            ins: IRInst = insts[k]
            if ins.dst >= 0 and ins.dst < nv:
                def_op[ins.dst] = ins.op
                if ins.op == "func.addr":
                    def_imm[ins.dst] = ir_parse_int_text(ins.args[1:], "inline func.addr")
                elif ins.op == "load.global":
                    def_idx[ins.dst] = ir_parse_int_text(ins.args[1:], "inline load.global")
                elif ins.op == "call.direct":
                    def_imm[ins.dst] = bce_direct_idx(ins)
            k += 1
        bi += 1
    return (def_op, def_imm, def_idx)

# 静态函数值全局表（C++ collect_static_func_globals 逐条对应）：入口模块里
# 「全局只被 store 一次，且写入值来自 func.addr（同一函数下标）」的 global -> func 下标。
def inl_collect_gfunc(work: InlineWork, m: IRModule) -> list[int]:
    ng: int = len(m.globals)
    out: list[int] = inl_minus_list(ng)
    count: list[int] = ir_zero_list(ng)
    fidx: list[int] = inl_minus_list(ng)
    ok: list[int] = inl_zero_list2(ng)
    fi: int = 0
    while fi < len(m.funcs):
        f: IRFunc = m.funcs[fi]
        nv: int = work.nv[fi]
        tabs: tuple[list[str], list[int], list[int]] = inl_def_tables(f, nv)
        def_op: list[str] = tabs[0]
        def_imm: list[int] = tabs[1]
        bi: int = 0
        while bi < len(f.blocks):
            insts: list[IRInst] = f.blocks[bi].insts
            k: int = 0
            while k < len(insts):
                ins: IRInst = insts[k]
                if ins.op == "store.global":
                    g: int = inl_global_index(ins.args)
                    if g >= 0 and g < ng:
                        count[g] += 1
                        v: int = inl_store_value(ins.args)
                        if v < 0 or v >= nv or def_op[v] != "func.addr" or def_imm[v] < 0:
                            ok[g] = 0
                        elif fidx[g] < 0:
                            fidx[g] = def_imm[v]
                        elif fidx[g] != def_imm[v]:
                            ok[g] = 0
                k += 1
            bi += 1
        fi += 1
    i: int = 0
    while i < ng:
        if count[i] == 1 and ok[i] == 1 and fidx[i] >= 0 and fidx[i] < len(m.funcs):
            out[i] = fidx[i]
        i += 1
    return out

def inl_zero_list2(n: int) -> list[int]:
    res: list[int] = []
    i: int = 0
    while i < n:
        res.append(1)
        i += 1
    return res

# "gN, %v" 的 global 下标 / 值 vreg。
def inl_global_index(args: str) -> int:
    a: str = args
    c: int = ir_find_char(a, ",", 0)
    if c >= 0:
        a = a[:c]
    a = ir_strip(a)
    if len(a) < 2 or a[0] != "g":
        return -1
    return ir_parse_int_text(a[1:], "inline global index")

def inl_store_value(args: str) -> int:
    c: int = ir_find_char(args, ",", 0)
    if c < 0:
        return -1
    return inl_parse_vreg_tok(args[c + 1:])

# 能静态解析回自身的函数（C++ recursive_functions 逐条对应）：call.direct 边 +
# func.addr / 静态函数值 global 的间接 call 边；对每个起点做一次 DFS 看能否回到自身。
def inl_recursive(work: InlineWork, m: IRModule, gfunc: list[int]) -> list[int]:
    nf: int = len(m.funcs)
    edges: list[list[int]] = []
    i: int = 0
    while i < nf:
        edges.append([])
        i += 1
    fi: int = 0
    while fi < nf:
        f: IRFunc = m.funcs[fi]
        nv: int = work.nv[fi]
        tabs: tuple[list[str], list[int], list[int]] = inl_def_tables(f, nv)
        def_op: list[str] = tabs[0]
        def_imm: list[int] = tabs[1]
        def_idx: list[int] = tabs[2]
        bi: int = 0
        while bi < len(f.blocks):
            insts: list[IRInst] = f.blocks[bi].insts
            k: int = 0
            while k < len(insts):
                ins: IRInst = insts[k]
                c: int = -1
                if ins.op == "call.direct":
                    c = bce_direct_idx(ins)
                elif ins.op == "call":
                    av: int = inl_call_value(ins)
                    if av >= 0 and av < nv:
                        if def_op[av] == "func.addr":
                            c = def_imm[av]
                        elif def_op[av] == "load.global":
                            gi: int = def_idx[av]
                            if gi >= 0 and gi < len(gfunc):
                                c = gfunc[gi]
                if c >= 0 and c < nf:
                    edges[fi].append(c)
                k += 1
            bi += 1
        fi += 1
    rec: list[int] = ir_zero_list(nf)
    start: int = 0
    while start < nf:
        if rec[start] == 0:
            seen: list[int] = ir_zero_list(nf)
            stack: list[int] = []
            k: int = 0
            while k < len(edges[start]):
                stack.append(edges[start][k])
                k += 1
            si: int = 0
            while si < len(stack):
                v: int = stack[si]
                si += 1
                if v == start:
                    rec[start] = 1
                    break
                if seen[v] == 1:
                    continue
                seen[v] = 1
                k = 0
                while k < len(edges[v]):
                    stack.append(edges[v][k])
                    k += 1
        start += 1
    return rec

# 每函数每槽的 owned/unknown 文本反推（头注释 §文本层口径 2）。
# owned：存在 load.slot sN 且其 dst 被 rc_dec/rc_dec_unknown/rc_dec_exit 消费；unknown：槽静态类型为 unknown。
def inl_predict_state(f: IRFunc, nv: int) -> list[list[int]]:
    ns: int = len(f.slot_tys)
    owned: list[int] = ir_zero_list(ns)
    unk: list[int] = ir_zero_list(ns)
    dec_v: list[int] = ir_zero_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        k: int = 0
        while k < len(insts):
            ins: IRInst = insts[k]
            if ins.op == "call.rt":
                nm: str = bce_rt_name(ins)
                if (nm == "pa_rc_dec" or nm == "pa_rc_dec_unknown" or
                        nm == "pa_rc_dec_exit"):
                    args: list[int] = inl_call_args(ins)
                    q: int = 0
                    while q < len(args):
                        if args[q] >= 0 and args[q] < nv:
                            dec_v[args[q]] = 1
                        q += 1
            k += 1
        bi += 1
    bi = 0
    while bi < len(f.blocks):
        insts = f.blocks[bi].insts
        k = 0
        while k < len(insts):
            ins = insts[k]
            if ins.op == "load.slot" and ins.dst >= 0 and ins.dst < nv:
                if dec_v[ins.dst] == 1:
                    s: int = bce_slot_index(ins)
                    if s >= 0 and s < ns:
                        owned[s] = 1
            k += 1
        bi += 1
    s = 0
    while s < ns:
        if inl_ty_unk(f.slot_tys[s]) == 1:
            unk[s] = 1
        s += 1
    res: list[list[int]] = []
    res.append(owned)
    res.append(unk)
    return res

# 前驱/后继（C++ inline.cpp analyze_callee 的 succ 规则逐条对应：空块/非终止
# fallthrough；jump/branch 取目标；return 终止；生成器 op 在 canonical 不可解析）。
def inl_succs(f: IRFunc) -> list[list[int]]:
    nb: int = len(f.blocks)
    succ: list[list[int]] = []
    b: int = 0
    while b < nb:
        succ.append([])
        b += 1
    b = 0
    while b < nb:
        insts: list[IRInst] = f.blocks[b].insts
        if len(insts) == 0:
            if b + 1 < nb:
                succ[b].append(b + 1)
        else:
            last: IRInst = insts[len(insts) - 1]
            if last.op == "jump":
                succ[b].append(ir_parse_bb(last.args))
            elif last.op == "branch":
                tg: list[int] = ir_inst_bb_targets(last)
                succ[b].append(tg[0])
                succ[b].append(tg[1])
            elif last.op != "return":
                if b + 1 < nb:
                    succ[b].append(b + 1)
        b += 1
    return succ

# analyze_callee 的文本等价物：返回 (subst, need_zero, uses, n_returns)；subst[s]=p：
# 只读形参槽 s（callee 内从不写）直接用第 p 个实参（-1 = 拷贝槽）；need_zero[s]：存在
# 某路径在赋值前读槽（入口要补清零；借用堆槽要先释放再清零）。
def inl_callee_facts(f: IRFunc, nv: int) -> tuple[list[int], list[int], list[int], int]:
    ns: int = len(f.slot_tys)
    subst: list[int] = inl_minus_list(ns)
    need_zero: list[int] = ir_zero_list(ns)
    uses: list[int] = ir_zero_list(nv)
    written: list[int] = ir_zero_list(ns)
    nret: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        k: int = 0
        while k < len(insts):
            ins: IRInst = insts[k]
            if ins.op == "store.slot" or ins.op == "slot.addr":
                s: int = bce_slot_index(ins)
                if s >= 0 and s < ns:
                    written[s] = 1
            if ins.op == "return":
                nret += 1
            q: int = 0
            while q < len(ins.uses):
                u: int = ins.uses[q]
                if u >= 0 and u < nv:
                    uses[u] += 1
                q += 1
            k += 1
        bi += 1
    p: int = 0
    while p < len(f.params):
        s = f.params[p].slot
        if s >= 0 and s < ns and written[s] == 0:
            subst[s] = p
        p += 1
    nb: int = len(f.blocks)
    if nb == 0 or ns == 0:
        return (subst, need_zero, uses, nret)
    succ: list[list[int]] = inl_succs(f)
    entry_assigned: list[int] = ir_zero_list(ns)
    p = 0
    while p < len(f.params):
        s = f.params[p].slot
        if s >= 0 and s < ns:
            entry_assigned[s] = 1
        p += 1
    ins_: list[list[int]] = []
    outs: list[list[int]] = []
    b = 0
    while b < nb:
        row: list[int] = inl_zero_list2(ns)
        ins_.append(row)
        outs.append(inl_zero_list2(ns))
        b += 1
    ins_[0] = inl_copy_ints(entry_assigned)
    outs[0] = inl_copy_ints(entry_assigned)
    changed: int = 1
    while changed == 1:
        changed = 0
        b = 0
        while b < nb:
            o: list[int] = inl_copy_ints(ins_[b])
            insts = f.blocks[b].insts
            k = 0
            while k < len(insts):
                ins = insts[k]
                if ins.op == "store.slot":
                    s = bce_slot_index(ins)
                    if s >= 0 and s < ns:
                        o[s] = 1
                k += 1
            outs[b] = o
            q = 0
            while q < len(succ[b]):
                s2: int = succ[b][q]
                if s2 > 0 and s2 < nb:
                    i2: int = 0
                    while i2 < ns:
                        v: int = 0
                        if ins_[s2][i2] == 1 and outs[b][i2] == 1:
                            v = 1
                        if v != ins_[s2][i2]:
                            ins_[s2][i2] = v
                            changed = 1
                        i2 += 1
                q += 1
            b += 1
    b = 0
    while b < nb:
        assigned: list[int] = inl_copy_ints(ins_[b])
        insts = f.blocks[b].insts
        k = 0
        while k < len(insts):
            ins = insts[k]
            if ins.op == "slot.addr":
                s = bce_slot_index(ins)
                if s >= 0 and s < ns:
                    need_zero[s] = 1
            elif ins.op == "load.slot":
                s = bce_slot_index(ins)
                if s >= 0 and s < ns and assigned[s] == 0:
                    need_zero[s] = 1
            elif ins.op == "store.slot":
                s = bce_slot_index(ins)
                if s >= 0 and s < ns:
                    assigned[s] = 1
            k += 1
        b += 1
    return (subst, need_zero, uses, nret)

def inl_copy_ints(tab: list[int]) -> list[int]:
    res: list[int] = []
    i: int = 0
    while i < len(tab):
        res.append(tab[i])
        i += 1
    return res

# A fresh workspace for one traversal. Recursive expansion reuses the
# mapping algorithm but starts from the current IR, not the inline pass.
class InlineWork:
    def __init__(self) -> None:
        self.owned: list[list[int]] = []
        self.unknown: list[list[int]] = []
        self.nv: list[int] = []
        self.entry: int = -1


def inl_prepare(m: IRModule, seed_frames: int) -> InlineWork:
    work: InlineWork = InlineWork()
    for fi in range(len(m.funcs)):
        f: IRFunc = m.funcs[fi]
        nv: int = inl_text_nv(f)
        work.nv.append(nv)
        predicted: list[list[int]] = inl_predict_state(f, nv)
        if seed_frames == 1:
            f.inlined = InlineFacts()
            inl_unk_fix(f.frame, predicted[1])
        work.owned.append(predicted[0])
        work.unknown.append(predicted[1])
        if work.entry < 0 and f.label == "__pa_main":
            work.entry = fi
    return work


# ── InlCtx：单个调用点内联的上下文 + 分配结果（C++ inline_at 的局部变量面）──
class InlCtx:
    ns: int
    nb: int
    nvcallee: int
    args: list[int]
    dst: int
    cty: str
    subst: list[int]
    need_zero: list[int]
    uses: list[int]
    nret: int
    insert_at: int
    clone_start: int
    cont: int
    direct_ret: int
    slot_map: list[int]
    new_owned: list[int]
    ret_slot: int
    vmap: list[int]
    rsub: list[int]
    zero: int
    entry_insts: list[IRInst]

    def __init__(self, work: InlineWork, f: IRFunc, fi: int, bi: int, ii: int, callee: IRFunc, cidx: int,
                 call: IRInst, facts: tuple[list[int], list[int], list[int], int],
                 nv_callee: int) -> None:
        self.ns = len(callee.slot_tys)
        self.nb = len(callee.blocks)
        # R58 self_unroll：callee=函数快照（vreg 数固定）而调用方 INL_NV[fi] 会随调用点
        # 增长 —— nvcallee 由调用方显式给（C++ inline_at 的 callee vs fn vreg_ty.size()）。
        self.nvcallee = nv_callee
        self.cidx = cidx
        self.args = inl_call_args(call)
        self.dst = call.dst
        self.cty = call.typ
        self.subst = facts[0]
        self.need_zero = facts[1]
        self.uses = facts[2]
        self.nret = facts[3]
        self.insert_at = bi + 1
        self.clone_start = bi + 1
        self.cont = bi + 1 + self.nb
        self.direct_ret = 0
        if self.nret == 1 and self.dst >= 0:
            self.direct_ret = 1
        slot_map: list[int] = inl_minus_list(self.ns)
        new_owned: list[int] = []
        s: int = 0
        while s < self.ns:
            if self.subst[s] >= 0:
                s += 1
                continue
            dst_slot: int = len(f.slot_tys)
            slot_map[s] = dst_slot
            sty: str = callee.slot_tys[s]
            f.slot_tys.append(sty)
            ow: int = work.owned[cidx][s]
            uk: int = work.unknown[cidx][s]
            work.owned[fi].append(ow)
            work.unknown[fi].append(uk)
            f.inlined.owned.append(ow)
            f.inlined.unknown.append(uk)
            if ow == 1 and (inl_ty_heap(sty) == 1 or inl_ty_unk(sty) == 1):
                new_owned.append(dst_slot)
            s += 1
        self.slot_map = slot_map
        self.new_owned = new_owned
        self.ret_slot = -1
        if self.direct_ret == 0 and self.dst >= 0:
            self.ret_slot = len(f.slot_tys)
            f.slot_tys.append(self.cty)
            work.owned[fi].append(0)
            work.unknown[fi].append(0)
            f.inlined.owned.append(0)
            f.inlined.unknown.append(0)
        base: int = work.nv[fi]
        vmap: list[int] = []
        v: int = 0
        while v < self.nvcallee:
            vmap.append(base + v)
            v += 1
        work.nv[fi] = base + self.nvcallee
        for reg in range(self.nvcallee):
            inline_copy_vreg(f.inlined, base + reg, callee.inlined, callee.frame, reg)
        self.vmap = vmap
        rsub: list[int] = inl_minus_list(self.nvcallee)
        bi2: int = 0
        while bi2 < self.nb:
            insts: list[IRInst] = callee.blocks[bi2].insts
            k: int = 0
            while k < len(insts):
                src: IRInst = insts[k]
                if src.op == "load.slot" and src.dst >= 0 and src.dst < self.nvcallee:
                    si: int = bce_slot_index(src)
                    if si >= 0 and si < self.ns:
                        p: int = self.subst[si]
                        if p >= 0 and p < len(self.args):
                            rsub[src.dst] = self.args[p]
                k += 1
            bi2 += 1
        self.rsub = rsub
        want_zero: int = 0
        if self.ret_slot >= 0:
            want_zero = 1
        s = 0
        while s < self.ns and want_zero == 0:
            if self.subst[s] < 0 and self.need_zero[s] == 1:
                want_zero = 1
            s += 1
        zero: int = -1
        if want_zero == 1:
            zero = work.nv[fi]
            work.nv[fi] = zero + 1
        self.zero = zero
        entry: list[IRInst] = []
        if zero >= 0:
            entry.append(inl_inst("const.int", zero, 0, "0", "int", 0))
        s = 0
        while s < self.ns:
            if self.subst[s] >= 0 or self.need_zero[s] == 0:
                s += 1
                continue
            dst_slot = slot_map[s]
            sty = f.slot_tys[dst_slot]
            ow = work.owned[fi][dst_slot]
            uk = work.unknown[fi][dst_slot]
            unk_ty: int = inl_ty_unk(sty)
            if ow == 1 and (inl_ty_heap(sty) == 1 or unk_ty == 1):
                old: int = work.nv[fi]
                work.nv[fi] = old + 1
                entry.append(inl_inst("load.slot", old, 0, "s" + str(dst_slot), sty, 0))
                nm: str = "pa_rc_dec"
                if uk == 1 or unk_ty == 1:
                    nm = "pa_rc_dec_unknown"
                entry.append(inl_inst("call.rt", -1, 1, nm + "(%" + str(old) + ")", "", 0))
            entry.append(inl_inst("store.slot", -1, 0, "s" + str(dst_slot) + ", %" + str(zero), "", 0))
            s += 1
        p = 0
        while p < len(callee.params):
            ps: int = callee.params[p].slot
            if ps < 0 or ps >= self.ns or self.subst[ps] >= 0:
                p += 1
                continue
            dst_slot = slot_map[ps]
            if dst_slot < 0:
                p += 1
                continue
            pty: str = f.slot_tys[dst_slot]
            ow = work.owned[fi][dst_slot]
            uk = work.unknown[fi][dst_slot]
            p_unk_ty: int = inl_ty_unk(pty)
            if ow == 1 and (inl_ty_heap(pty) == 1 or p_unk_ty == 1):
                old = work.nv[fi]
                work.nv[fi] = old + 1
                entry.append(inl_inst("load.slot", old, 0, "s" + str(dst_slot), pty, 0))
                nm = "pa_rc_dec"
                if uk == 1 or p_unk_ty == 1:
                    nm = "pa_rc_dec_unknown"
                entry.append(inl_inst("call.rt", -1, 1, nm + "(%" + str(old) + ")", "", 0))
            ent: str = "s" + str(dst_slot) + ", %" + str(self.args[p])
            entry.append(inl_inst("store.slot", -1, 0, ent, "", 0))
            p += 1
        self.entry_insts = entry

# emit_return：C++ emit_return 的文本等价物。direct_ret：单返回且有 dst —— Mov/
# ConstNone 直接落 call.dst，唯一使用且上一条纯指令 dst 相同则融合；多返回写 ret_slot。
# void 调用：堆返回值需要 dec（C++ 的丢弃路径）。
def inl_emit_return(ctx: InlCtx, out: list[IRInst], src: IRInst) -> None:
    rv: int = -1
    if src.args != "" and src.args != "none":
        rr: int = src.uses[0]
        if rr >= 0 and rr < len(ctx.rsub) and ctx.rsub[rr] >= 0:
            rv = ctx.rsub[rr]
        else:
            rv = ctx.vmap[rr]
    if ctx.direct_ret == 1:
        fused: int = 0
        if rv >= 0 and len(out) > 0:
            u: int = src.uses[0]
            if u >= 0 and u < len(ctx.uses) and ctx.uses[u] == 1:
                last: IRInst = out[len(out) - 1]
                if last.dst == rv and last.typ == ctx.cty and ctx.cty != "":
                    # R58：C++ 用完整 inst_is_pure（含 index.get.unchecked/field.get/const.str）；
                    # R44 窄 IR_PURE_OPS 会漏融合 -> 多一条 mov。复用 opt_fold 的 opt_inst_pure。
                    if opt_inst_pure(last) == 1:
                        last.dst = ctx.dst
                        fused = 1
                        ir_inst_refresh(last)
        if fused == 0:
            if rv < 0:
                out.append(inl_inst("const.none", ctx.dst, 0, "", ctx.cty, 0))
            else:
                out.append(inl_inst("mov", ctx.dst, 0, "%" + str(rv), ctx.cty, 0))
    elif ctx.ret_slot >= 0:
        val: int = rv
        if val < 0:
            val = ctx.zero
        st: str = "s" + str(ctx.ret_slot) + ", %" + str(val)
        out.append(inl_inst("store.slot", -1, 0, st, "", 0))
    elif rv >= 0 and inl_ty_heap(ctx.cty) == 1:
        dc: str = "pa_rc_dec(%" + str(rv) + ")"
        out.append(inl_inst("call.rt", -1, 1, dc, "", 0))

# release_inlined_slots_at_returns（C++ 同名函数逐条对应）：内联体带进调用方帧的 owned
# 堆槽在调用方**每个** Return 前补「按槽释放再清零」；插入点 = 尾部 shutdown 序列的
# 第一个 VtShutdown/GcShutdown/RcShutdown 之前（不能插在 Return 前：shutdown 先清扫堆）。
def inl_release_at_returns(work: InlineWork, f: IRFunc, fi: int, slots: list[int]) -> None:
    if len(slots) == 0:
        return
    bi: int = 0
    while bi < len(f.blocks):
        b: IRBlock = f.blocks[bi]
        if len(b.insts) == 0 or b.insts[len(b.insts) - 1].op != "return":
            bi += 1
            continue
        extra: list[IRInst] = []
        q: int = 0
        while q < len(slots):
            s: int = slots[q]
            if s >= 0 and s < len(f.slot_tys):
                sty: str = f.slot_tys[s]
                unk_ty: int = inl_ty_unk(sty)
                owned: int = work.owned[fi][s]
                unk: int = work.unknown[fi][s]
                if owned == 1 and (inl_ty_heap(sty) == 1 or unk_ty == 1):
                    ld: int = work.nv[fi]
                    work.nv[fi] = ld + 1
                    ins0: IRInst = inl_inst("load.slot", ld, 0, "s" + str(s), sty, 0)
                    extra.append(ins0)
                    nm: str = "pa_rc_dec"
                    if unk == 1 or unk_ty == 1:
                        nm = "pa_rc_dec_unknown"
                    extra.append(inl_inst("call.rt", -1, 1, nm + "(%" + str(ld) + ")", "", 0))
                    z: int = work.nv[fi]
                    work.nv[fi] = z + 1
                    extra.append(inl_inst("const.int", z, 0, "0", "int", 0))
                    extra.append(inl_inst("store.slot", -1, 0, "s" + str(s) + ", %" + str(z), "", 0))
            q += 1
        if len(extra) == 0:
            bi += 1
            continue
        insts: list[IRInst] = b.insts
        at: int = len(insts) - 1
        i: int = len(insts) - 1
        while i > 0:
            ins: IRInst = insts[i]
            if ins.op == "call.rt":
                nm2: str = bce_rt_name(ins)
                if (nm2 == "pa_vt_shutdown" or nm2 == "pa_gc_shutdown" or
                        nm2 == "pa_rc_shutdown"):
                    at = i
                elif nm2 != "pa_rc_dec" and nm2 != "pa_rc_dec_unknown":
                    break
            i -= 1
        nxt: list[IRInst] = []
        i = 0
        while i < at:
            nxt.append(insts[i])
            i += 1
        i = 0
        while i < len(extra):
            nxt.append(extra[i])
            i += 1
        i = at
        while i < len(insts):
            nxt.append(insts[i])
            i += 1
        b.insts = nxt
        bi += 1

# 旧块块引用重编号（C++ remap_old_block）。
def inl_remap_old_block(b: IRBlock, insert_at: int, shift: int) -> None:
    k: int = 0
    while k < len(b.insts):
        inl_remap_old_targets(b.insts[k], insert_at, shift)
        k += 1

# C++ inline_at 逐条移植：slot_map/vreg 重映射 -> entry 指令 -> 克隆（单块就地 /
# 多块 CFG 手术：克隆块紧挨调用块 + cont 块）-> 调用方 Return 补槽释放。
def inl_at(work: InlineWork, f: IRFunc, fi: int, bi: int, ii: int, callee: IRFunc, cidx: int,
           call: IRInst,
           facts: tuple[list[int], list[int], list[int], int]) -> None:
    inl_at_nv(work, f, fi, bi, ii, callee, cidx, call, facts, work.nv[cidx])

# R58：显式 nvcallee 版本（self_unroll 自内联；对应 C++ inline_at 的 callee.vreg_ty.size() 面）。
def inl_at_nv(work: InlineWork, f: IRFunc, fi: int, bi: int, ii: int, callee: IRFunc, cidx: int,
              call: IRInst,
              facts: tuple[list[int], list[int], list[int], int],
              nv_callee: int) -> None:
    ctx: InlCtx = InlCtx(work, f, fi, bi, ii, callee, cidx, call, facts, nv_callee)
    one_block: int = 0
    if ctx.nb == 1:
        b0: list[IRInst] = callee.blocks[0].insts
        if len(b0) > 0 and b0[len(b0) - 1].op == "return":
            one_block = 1
    if one_block == 1:
        out: list[IRInst] = f.blocks[bi].insts
        suffix: list[IRInst] = []
        j: int = ii + 1
        while j < len(out):
            suffix.append(out[j])
            j += 1
        rem: int = len(out) - ii
        while rem > 0:
            out.pop()
            rem -= 1
        q: int = 0
        while q < len(ctx.entry_insts):
            out.append(ctx.entry_insts[q])
            q += 1
        insts0: list[IRInst] = callee.blocks[0].insts
        q = 0
        while q < len(insts0):
            src: IRInst = insts0[q]
            if src.op == "return":
                inl_emit_return(ctx, out, src)
                break
            if src.op == "load.slot" and src.dst >= 0 and ctx.rsub[src.dst] >= 0:
                q += 1
                continue
            out.append(inl_clone_inst(src, -1, ctx.vmap, ctx.nvcallee,
                                      ctx.rsub, ctx.slot_map, ctx.ns, ctx.cidx))
            q += 1
        q = 0
        while q < len(suffix):
            out.append(suffix[q])
            q += 1
        inl_release_at_returns(work, f, fi, ctx.new_owned)
        return
    nb: int = ctx.nb
    insert_at: int = ctx.insert_at
    shift: int = nb + 1
    out = f.blocks[bi].insts
    suffix: list[IRInst] = []
    j = ii + 1
    while j < len(out):
        suffix.append(out[j])
        j += 1
    rem = len(out) - ii
    while rem > 0:
        out.pop()
        rem -= 1
    fresh: list[IRBlock] = []
    k: int = 0
    while k < insert_at:
        b: IRBlock = f.blocks[k]
        if k != bi:
            inl_remap_old_block(b, insert_at, shift)
        fresh.append(b)
        k += 1
    head: IRBlock = fresh[len(fresh) - 1]
    q = 0
    while q < len(ctx.entry_insts):
        head.insts.append(ctx.entry_insts[q])
        q += 1
    head.insts.append(inl_inst("jump", -1, 0, "bb" + str(ctx.clone_start), "", 0))
    cb: int = 0
    while cb < nb:
        srcb: IRBlock = callee.blocks[cb]
        db: IRBlock = IRBlock(0, "inline." + srcb.name, [])
        q = 0
        while q < len(srcb.insts):
            src = srcb.insts[q]
            if src.op == "return":
                inl_emit_return(ctx, db.insts, src)
                db.insts.append(inl_inst("jump", -1, 0, "bb" + str(ctx.cont), "", 0))
                break
            if src.op == "load.slot" and src.dst >= 0 and ctx.rsub[src.dst] >= 0:
                q += 1
                continue
            db.insts.append(inl_clone_inst(src, ctx.clone_start, ctx.vmap, ctx.nvcallee,
                                           ctx.rsub, ctx.slot_map, ctx.ns, ctx.cidx))
            q += 1
        fresh.append(db)
        cb += 1
    contb: IRBlock = IRBlock(0, "inline.cont", [])
    if ctx.ret_slot >= 0:
        contb.insts.append(inl_inst("load.slot", ctx.dst, 0, "s" + str(ctx.ret_slot), ctx.cty, 0))
    q = 0
    while q < len(suffix):
        inl_remap_old_targets(suffix[q], insert_at, shift)
        contb.insts.append(suffix[q])
        q += 1
    fresh.append(contb)
    k = insert_at
    while k < len(f.blocks):
        b = f.blocks[k]
        inl_remap_old_block(b, insert_at, shift)
        fresh.append(b)
        k += 1
    f.blocks = fresh
    inl_release_at_returns(work, f, fi, ctx.new_owned)

# C++ fn.env_slot >= 0（闭包要 %r10 传环境）：closure_flag bit0；-1（未交接）按无 env 退回。
def inl_has_env(f: IRFunc) -> int:
    if f.closure_flag == 1 or f.closure_flag == 3:
        return 1
    return 0

# 静态函数值调用 -> call.direct（C++ rewrite_direct_calls 逐条对应）：函数值静态可解析
# （func.addr / 静态函数值 global）、callee 非入口、实参个数一致时改写；
# env_slot>=0（R61 closure_flag bit0 交接；-1 未交接退文本口径 = 允许改写）。
def inl_rewrite_direct_calls(work: InlineWork, m: IRModule, fi: int, gfunc: list[int]) -> int:
    f: IRFunc = m.funcs[fi]
    nv: int = work.nv[fi]
    tabs: tuple[list[str], list[int], list[int]] = inl_def_tables(f, nv)
    def_op: list[str] = tabs[0]
    def_imm: list[int] = tabs[1]
    def_idx: list[int] = tabs[2]
    changed: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        k: int = 0
        while k < len(insts):
            ins: IRInst = insts[k]
            if ins.op == "call":
                av: int = inl_call_value(ins)
                c: int = -1
                if av >= 0 and av < nv:
                    if def_op[av] == "func.addr":
                        c = def_imm[av]
                    elif def_op[av] == "load.global":
                        gi: int = def_idx[av]
                        if gi >= 0 and gi < len(gfunc):
                            c = gfunc[gi]
                if c >= 0 and c != work.entry and c < len(m.funcs):
                    callee: IRFunc = m.funcs[c]
                    if inl_call_abi_safe(callee, ins) == 1 and inl_has_env(callee) == 0 and len(callee.params) == len(inl_call_args(ins)):
                        p: int = ir_find_char(ins.args, "(", 1)
                        newargs: str = "f" + str(c) + ins.args[p:]
                        ir_inst_set(ins, ins.dst, ins.dash, "call.direct", newargs)
                        changed += 1
            k += 1
        bi += 1
    return changed
# 恢复帧已在 gen.new 固定大小，不允许内联追加槽（inline.cpp）。
def inl_calls_in_function(work: InlineWork, m: IRModule, fi: int, gfunc: list[int],
                          recursive: list[int]) -> int:
    f: IRFunc = m.funcs[fi]
    if ir_func_is_generator(f) == 1:
        return 0
    any_: int = 0
    sites: int = 0
    growth: int = 0
    while sites < INL_MAX_SITES and growth < INL_MAX_GROWTH:
        nv: int = work.nv[fi]
        tabs: tuple[list[str], list[int], list[int]] = inl_def_tables(f, nv)
        def_op: list[str] = tabs[0]
        def_imm: list[int] = tabs[1]
        def_idx: list[int] = tabs[2]
        did: int = 0
        bi: int = 0
        while bi < len(f.blocks) and did == 0:
            insts: list[IRInst] = f.blocks[bi].insts
            ii: int = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                cidx: int = -1
                if ins.op == "call.direct":
                    cidx = bce_direct_idx(ins)
                elif ins.op == "call":
                    av: int = inl_call_value(ins)
                    if av >= 0 and av < nv:
                        if def_op[av] == "func.addr":
                            cidx = def_imm[av]
                        elif def_op[av] == "load.global":
                            gi: int = def_idx[av]
                            if gi >= 0 and gi < len(gfunc):
                                cidx = gfunc[gi]
                if cidx < 0 or cidx == fi or cidx == work.entry or cidx >= len(m.funcs):
                    ii += 1
                    continue
                if recursive[cidx] == 1:
                    ii += 1
                    continue
                callee: IRFunc = m.funcs[cidx]
                if inl_call_abi_safe(callee, ins) == 0 or inl_can_inline(callee) == 0 or len(callee.blocks) == 0:
                    ii += 1
                    continue
                if len(callee.params) != len(inl_call_args(ins)):
                    ii += 1
                    continue
                n: int = inl_func_inst_count(callee)
                if n > INL_MAX_INST or len(callee.blocks) > INL_MAX_BLOCKS:
                    ii += 1
                    continue
                facts: tuple[list[int], list[int], list[int], int] = \
                    inl_callee_facts(callee, work.nv[cidx])
                inl_at(work, f, fi, bi, ii, callee, cidx, ins, facts)
                growth += n + 2
                sites += 1
                any_ = 1
                did = 1
                m.stats.inline[0] += 1
                break
            bi += 1
        if did == 0:
            break
    return any_

# 模块级 pass 入口（ir_pass_pipeline 的 "inline" dispatch）：固定链 = inline#1 ->
# rewrite_direct_calls -> inline#2（与 C++ 固定顺序一致；self_unroll 是独立 pass）。
# 返回增量 [sites, rewrites, changed_funcs]。
def opt_pass_inline(m: IRModule) -> list[int]:
    # Physical call frames can be observable in a traceback.
    if m.observable_frames == 1:
        return [0, 0, 0]
    work: InlineWork = inl_prepare(m, 1)
    sites0: int = m.stats.inline[0]
    rew0: int = m.stats.inline[1]
    nf: int = len(m.funcs)
    gfunc: list[int] = inl_collect_gfunc(work, m) if work.entry >= 0 else inl_minus_list(len(m.globals))
    rec: list[int] = inl_recursive(work, m, gfunc)
    chg: list[int] = ir_zero_list(nf)
    # Rewrite indirect calls between the two inline sweeps. Both sweeps
    # must retain the same slot map and high-water marks.
    for sweep in range(2):
        if sweep == 1:
            for ri in range(nf):
                if inl_rewrite_direct_calls(work, m, ri, gfunc) > 0:
                    chg[ri] = 1
        for fi in range(nf):
            if inl_calls_in_function(work, m, fi, gfunc, rec) == 1:
                chg[fi] = 1
            if work.nv[fi] > m.funcs[fi].vreg_size:
                m.funcs[fi].vreg_size = work.nv[fi]
    changed: int = 0
    for flag in chg:
        changed += flag
    m.stats.inline[2] += changed
    return [m.stats.inline[0] - sites0, m.stats.inline[1] - rew0, changed]

# 门控入口（文本 -> 文本）：--opt=inline = 仅内联链（与 C++ 受控链 oracle 'n' 同口径）。
def opt_inline_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_inline(m)
    return ir_emit_text(m)

# 报告（--opt=inline 时由 opt_report 调用）。
def opt_inline_report(stats: OptStats) -> str:
    return ("opt=inline sites=" + str(stats.inline[0]) +
            " rewrites=" + str(stats.inline[1]) +
            " changed_funcs=" + str(stats.inline[2]))
