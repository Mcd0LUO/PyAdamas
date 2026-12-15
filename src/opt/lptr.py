# ── R59 T-OPT：list data 指针提升（C++ src/opt/loop_ptr.cpp 的 pa 移植；PASS-ORDER 槽 #32）──
#
# C++ 原件：src/opt/loop_ptr.cpp 的 list_data_ptr_function / list_data_ptr_loop
# （缓存槽模式；PYADAMAS_LIST_PTR 默认开）。R26 引入，语义见该文件头注释。
#
# 变换（缓存槽模式，逐条对应 C++）：
#   自然循环 L 内同一堆槽 s 的 unchecked 下标访问**全部**可改写、且元素确定是 int/bool
#   （无 tag/RC 歧义）时：
#    1) 前置块：%P = load.slot s; %D = field.get %P+16; store.slot t, %D
#       （t = 新建槽，内容是 data 指针；类型 int、无 RC/GC 语义）；
#    2) 每个访问点前插一条 %tv = load.slot t，访问点的 a 改成 %tv
#       （C++ 同时打 Inst::raw_data_base，后端跳过 +16 那一级装载；文本 IR 不打印该标志）；
#    3) 循环体内每条**非形状惰性**调用之后重跑 (1) 的三条（被调方可能 append 扩容）。
#   资格/预算：可改写访问数 >= 2 且 >= 循环内调用数 + 1；每循环 <= 3 槽、每函数 <= 4 槽；
#   同一槽只由最内层（体最小）循环缓存一次。缓存槽由后端寄存器分配优先放 callee-saved。
#
# 文本层口径（与 opt_ifconv / opt_ilv 等既有移植同约定）：
#  1) vreg_ty.size()（新 vreg 编号起点）由 ir_func_vreg_count 提供：pa canonical 路径
#     有 lower 交来的真实尺寸（含幽灵 vreg），plain 参考实现退回文本最大 vreg+1。
#  2) fn.has_handlers 用 ir_func_has_handlers（lower 交接优先，文本启发式兜底）；
#     is_generator 用 rot_is_generator（gen.* 文本；canonical 路径生成器 IR 本就不支持）。
#  3) slot_data_cache（后端优先 callee-saved 的分配提示）文本不可见，pa 侧不落文本；
#     asm_sort.anal_raw_bases 从 field.get+16 与缓存槽写入重建裸基址位，
#     asm_func.unchecked_address 据此省掉一次解引用；不改变 IR 文本。
#  4) IndexStoreUnchecked 的 imm==1（kind0 已证）文本不可见：canonical/优化管线的
#     index.set.unchecked 只由 ILV/BCE 克隆产生且恒 imm=1（C++ intloop_bce*.cpp 各处），
#     这里按 imm=1 处理；降级器不直接发射该 op。
#  5) 直接提升模式（PYADAMAS_LIST_PTR_DIRECT 显式 =1 才开）与 affine_ptr 收尾（C++ 在
#     同一 opt_stats 槽内随后调用 affine_ptr_function）本轮不移植：默认 -O2 产物只在
#     bench 面命中，canonical 命中 0（docs/arch/129 §2 批 D、§6）。
#
# 拼接顺序（tools/selfhost_manifest.py opt 组）：opt_rotate.py 之后、opt_pipe.py 之前
# （复用 opt_bce.py 的 bce_ty_heap/bce_vreg_tys/bce_shape_inert 与 opt_licm.py 的
#  CFG/支配集工具；调用发生在模块加载后）。

# 统计：[cached_slots, loops_hit, changed_funcs]（opt_pipe 只消费最后一元素）。

# C++ lp_is_call_op 的文本 op 面（IrOp::Call/CallRt/CallExtern/CallPtr/CallDirect/
# VCall/VCallStatic/SuperVCall/Setjmp；IR_ALL_OPS 里实际出现的只有这 5 个）。
LPTR_CALL_OPS: list[str] = ["call", "call.rt", "call.direct", "vcall", "vcall.static", "super.vcall", "setjmp"]

# loopcfg::is_terminator（**只按 op 判**，不含 noreturn call.rt —— 与 bce_terminator 不同）。
LPTR_TERM_OPS: list[str] = ["jump", "branch", "return", "gen.yield", "gen.await",
                            "gen.rethrow", "gen.done"]

# C++ kMaxPerLoop / cache_budget 初值（每函数最多 4 个缓存槽）。
LPTR_MAX_PER_LOOP: int = 3
LPTR_MAX_CACHES: int = 4


def lptr_is_call(op: str) -> int:
    return ir_op_in(LPTR_CALL_OPS, op)


# C++ loopcfg::is_terminator（只看 op；noreturn 运行时调用不算终止）。
def lptr_is_terminator(ins: IRInst) -> int:
    return ir_op_in(LPTR_TERM_OPS, ins.op)


# C++ lp_scalar_int_ty：确定是 int/bool（TyKind::Int / TyKind::Bool，**不含**定宽整数）。
def lptr_scalar_int(t: str) -> int:
    if t == "int" or t == "bool":
        return 1
    return 0


# C++ lp_call_shapes_inert：只有「形状惰性的直接调用」不产生 data 指针重载；
# 其余调用（含 call.rt / 间接调用）一律按会失效处理。
def lptr_call_inert(ins: IRInst, inert: list[int]) -> int:
    if ins.op != "call.direct":
        return 0
    idx: int = bce_direct_idx(ins)
    if idx < 0 or idx >= len(inert):
        return 0
    return inert[idx]


# 取 load.slot/store.slot/slot.addr 的槽号（args 形如 "sN" / "sN, %v"）。
def lptr_slot_of(ins: IRInst) -> int:
    return bce_slot_index(ins)


# 新指令构造（line=0 -> dump 不写 @N；C++ Inst 默认值同口径）。
def lptr_new_inst(op: str, dst: int, args: str, typ: str) -> IRInst:
    e: IRInst = IRInst()
    ir_inst_set(e, dst, 0, op, args)
    e.typ = typ
    e.line = 0
    return e


# 新 vreg 分配（C++ alloc_v：编号 = fn.vreg_ty.size()，逐次 +1；调用方负责把 def 落文本）。
def lptr_alloc(nv: list[int]) -> int:
    v: int = nv[0]
    nv[0] = v + 1
    return v


# 把 index.get.unchecked / index.set.unchecked 的基址操作数改成 %tv（其余文本原样保留）。
# C++ 同一处还设 op.raw_data_base=true（文本不可见，见文件头口径 3）。
def lptr_set_base(ins: IRInst, tv: int) -> None:
    s: str = ins.args
    lb: int = ir_find_sub(s, "[")
    if lb < 0:
        raise ValueError("list_data_ptr: bad index op: " + s)
    # Only the address changes: this read keeps the same list and index.
    guarded: int = ins.guarded_index
    ir_inst_set(ins, ins.dst, ins.dash, ins.op, "%" + str(tv) + s[lb:])
    ins.guarded_index = guarded


# 自然循环发现（C++ list_data_ptr_function_impl 的 LoopInfo 构造，逐条对应）：
# 对每条回边 n->h（h 支配 n）建 body = {h} ∪ 从 n 反向可达 h 的闭包；每个头块只取
# **第一条**回边（seen[h]，与 C++ 相同）。返回扁平 entries：每条 = [h, body0..bodyN-1]；
# 按体大小升序（同大小按头块升序）——等价于 C++ std::stable_sort 的比较器。
def lptr_find_loops(succ: list[list[int]], pred: list[list[int]], reach: list[int],
                    dom: list[list[int]], nb: int) -> list[list[int]]:
    loops: list[list[int]] = []
    seen: list[int] = ir_zero_list(nb)
    n: int = 0
    while n < nb:
        if reach[n] == 1:
            k: int = 0
            while k < len(succ[n]):
                h: int = succ[n][k]
                if h >= 0 and h < nb and licm_dom_has(dom, n, h) == 1:
                    if seen[h] == 0:
                        seen[h] = 1
                        body: list[int] = ir_zero_list(nb)
                        body[h] = 1
                        work: list[int] = [n]
                        while len(work) > 0:
                            x: int = work.pop()
                            if x == h or body[x] == 1:
                                continue
                            body[x] = 1
                            j: int = 0
                            while j < len(pred[x]):
                                work.append(pred[x][j])
                                j += 1
                        entry: list[int] = [h]
                        b: int = 0
                        while b < nb:
                            entry.append(body[b])
                            b += 1
                        loops.append(entry)
                k += 1
        n += 1
    # 插入排序：体大小升序、同大小头块升序（C++ stable_sort 比较器同序）。
    i: int = 1
    while i < len(loops):
        j: int = i
        while j > 0:
            ea: list[int] = loops[j - 1]
            eb: list[int] = loops[j]
            ca: int = 0
            cb: int = 0
            q: int = 1
            while q < len(ea):
                ca += ea[q]
                q += 1
            q = 1
            while q < len(eb):
                cb += eb[q]
                q += 1
            swap: int = 0
            if ca > cb:
                swap = 1
            elif ca == cb and ea[0] > eb[0]:
                swap = 1
            if swap == 0:
                break
            loops[j - 1] = eb
            loops[j] = ea
            j -= 1
        i += 1
    return loops


# ── 单循环（C++ list_data_ptr_loop 逐行对应；返回 [any, n_slots, n_access]，
#    handled/budget 原地更新）────────────────────────────────────────────
def lptr_loop(f: IRFunc, entry: list[int], addr_taken: list[int], def_cnt: list[int],
              nv0: int, inert: list[int], handled: list[int], budget: list[int]) -> list[int]:
    h: int = entry[0]
    nb: int = len(f.blocks)
    ns: int = len(f.slot_tys)
    # 唯一循环外前驱（前置块）；没有或有多个就放弃（插入点不唯一）。
    pre: int = -1
    n_out: int = 0
    b: int = 0
    while b < nb:
        if entry[1 + b] == 0 and len(f.blocks[b].insts) > 0:
            last: IRInst = f.blocks[b].insts[len(f.blocks[b].insts) - 1]
            to_h: int = 0
            if last.op == "jump":
                if ir_parse_bb(last.args) == h:
                    to_h = 1
            elif last.op == "branch":
                tg: list[int] = ir_inst_bb_targets(last)
                if tg[0] == h or tg[1] == h:
                    to_h = 1
            if to_h == 1:
                pre = b
                n_out += 1
        b += 1
    if pre < 0 or n_out != 1:
        return [0, 0, 0]
    # 循环内堆槽 load.slot -> vreg 的槽号（多定义 vreg 不放行，取地址槽不放行）。
    vreg_slot: list[int] = ir_minus_list(nv0)
    b = 0
    while b < nb:
        if entry[1 + b] == 1:
            insts: list[IRInst] = f.blocks[b].insts
            ii: int = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                if ins.op == "load.slot" and ins.dst >= 0:
                    dv: int = ins.dst
                    single_def: int = 1
                    if dv < nv0 and def_cnt[dv] != 1:
                        single_def = 0
                    if single_def == 1:
                        sidx: int = lptr_slot_of(ins)
                        if sidx >= 0 and sidx < ns:
                            if bce_ty_heap(f.slot_tys[sidx]) == 1:
                                if sidx >= len(addr_taken) or addr_taken[sidx] == 0:
                                    while len(vreg_slot) <= dv:
                                        vreg_slot.append(-1)
                                    vreg_slot[dv] = sidx
                ii += 1
        b += 1
    if len(vreg_slot) == 0:
        return [0, 0, 0]
    # 循环内的写槽 / 调用（只有非形状惰性调用才是缓存失效点）。
    slot_written: list[int] = ir_zero_list(ns)
    call_blocks: list[int] = []
    n_calls: int = 0
    b = 0
    while b < nb:
        if entry[1 + b] == 1:
            has_call: int = 0
            insts = f.blocks[b].insts
            ii = 0
            while ii < len(insts):
                ins = insts[ii]
                if ins.op == "store.slot":
                    sidx = lptr_slot_of(ins)
                    if sidx >= 0 and sidx < ns:
                        slot_written[sidx] = 1
                elif lptr_is_call(ins.op) == 1:
                    if lptr_call_inert(ins, inert) == 0:
                        has_call = 1
                        n_calls += 1
                ii += 1
            if has_call == 1:
                call_blocks.append(b)
        b += 1
    # 可改写访问点（块内指令下标 + 槽号，扁平编码 [pos0, s0, pos1, s1, ...]）。
    vreg_tys: list[str] = bce_vreg_tys(f)
    rewrites: list[list[int]] = []
    b = 0
    while b < nb:
        rewrites.append([])
        b += 1
    cand_cnt: list[int] = ir_zero_list(ns)
    b = 0
    while b < nb:
        if entry[1 + b] == 1:
            insts = f.blocks[b].insts
            ii = 0
            while ii < len(insts):
                ins = insts[ii]
                if ins.op == "index.get.unchecked" or ins.op == "index.set.unchecked":
                    base_ok: int = 0
                    s: int = -1
                    if len(ins.uses) > 0 and ins.uses[0] >= 0:
                        base: int = ins.uses[0]
                        if base < len(vreg_slot):
                            s = vreg_slot[base]
                            if s >= 0:
                                base_ok = 1
                    if base_ok == 1 and slot_written[s] == 0:
                        ok: int = 0
                        if ins.op == "index.get.unchecked":
                            if lptr_scalar_int(ins.typ) == 1:
                                ok = 1
                        else:
                            # 只改「kind0 已证（文本口径 = 恒 imm==1）+ 值确定标量」的存储。
                            if len(ins.uses) >= 3:
                                vv: int = ins.uses[2]
                                vty: str = ""
                                if vv >= 0 and vv < len(vreg_tys):
                                    vty = vreg_tys[vv]
                                if lptr_scalar_int(vty) == 1:
                                    ok = 1
                        if ok == 1:
                            rewrites[b].append(ii)
                            rewrites[b].append(s)
                            cand_cnt[s] += 1
                ii += 1
        b += 1
    # 资格：(a) 未被别的（更内层）循环缓存过；(b) 访问 >= 2；(c) 访问 >= 调用数 + 1。
    cands: list[int] = []
    s = 0
    while s < ns:
        if cand_cnt[s] >= 2 and cand_cnt[s] >= n_calls + 1:
            if s >= len(handled) or handled[s] == 0:
                cands.append(s)
        s += 1
    if len(cands) == 0:
        return [0, 0, 0]
    # 排序：可改写访问数降序、槽号升序（C++ unordered_map 收集后 sort 的确定结果）。
    i = 1
    while i < len(cands):
        j = i
        while j > 0:
            sa: int = cand_cnt[cands[j - 1]]
            sb: int = cand_cnt[cands[j]]
            sw: int = 0
            if sa < sb:
                sw = 1
            elif sa == sb and cands[j - 1] > cands[j]:
                sw = 1
            if sw == 0:
                break
            tmp: int = cands[j - 1]
            cands[j - 1] = cands[j]
            cands[j] = tmp
            j -= 1
        i += 1
    while len(cands) > LPTR_MAX_PER_LOOP:
        cands.pop()
    while len(cands) > budget[0]:
        cands.pop()
    if len(cands) == 0:
        return [0, 0, 0]
    budget[0] = budget[0] - len(cands)
    # 新缓存槽（原槽 -> data 指针槽 t）；类型 t_int。
    t_of: list[int] = ir_minus_list(ns)
    k: int = 0
    while k < len(cands):
        t: int = len(f.slot_tys)
        f.slot_tys.append("int")
        t_of[cands[k]] = t
        k += 1
    # 过滤掉没有缓存槽的访问点（C++ std::erase_if）。
    b = 0
    while b < nb:
        keep: list[int] = []
        rw: list[int] = rewrites[b]
        q: int = 0
        while q < len(rw):
            if t_of[rw[q + 1]] >= 0:
                keep.append(rw[q])
                keep.append(rw[q + 1])
            q += 2
        rewrites[b] = keep
        b += 1
    nv: list[int] = [ir_func_vreg_count(f)]
    # 1) 访问点改写（按原始下标；新 load 插在访问点前，访问点 a 换 %tv）。
    b = 0
    while b < nb:
        rw = rewrites[b]
        if len(rw) > 0:
            insts = f.blocks[b].insts
            nin: list[IRInst] = []
            ri: int = 0
            ii = 0
            while ii < len(insts):
                if ri < len(rw) and rw[ri] == ii:
                    t = t_of[rw[ri + 1]]
                    tv: int = lptr_alloc(nv)
                    nin.append(lptr_new_inst("load.slot", tv, "s" + str(t), "int"))
                    op: IRInst = insts[ii]
                    lptr_set_base(op, tv)
                    nin.append(op)
                    ri += 2
                else:
                    nin.append(insts[ii])
                ii += 1
            f.blocks[b].insts = nin
        b += 1
    # 2) 前置块初始化（终止符之前）：%P = load.slot s; %D = field.get %P+16; store.slot t, %D。
    add: list[IRInst] = []
    k = 0
    while k < len(cands):
        s = cands[k]
        p: int = lptr_alloc(nv)
        add.append(lptr_new_inst("load.slot", p, "s" + str(s), f.slot_tys[s]))
        d: int = lptr_alloc(nv)
        add.append(lptr_new_inst("field.get", d, "%" + str(p) + "+16", "int"))
        add.append(lptr_new_inst("store.slot", -1, "s" + str(t_of[s]) + ", %" + str(d), ""))
        k += 1
    if len(add) > 0:
        pre_insts: list[IRInst] = f.blocks[pre].insts
        last_inst: IRInst = pre_insts.pop()
        k = 0
        while k < len(add):
            pre_insts.append(add[k])
            k += 1
        pre_insts.append(last_inst)
    # 3) 循环内每条失效调用之后重载（skew：调用块内按指令顺序逐次追加）。
    cbi: int = 0
    while cbi < len(call_blocks):
        cb: int = call_blocks[cbi]
        src: list[IRInst] = f.blocks[cb].insts
        nin = []
        ii = 0
        while ii < len(src):
            ins = src[ii]
            nin.append(ins)
            if lptr_is_call(ins.op) == 1 and lptr_is_terminator(ins) == 0:
                if lptr_call_inert(ins, inert) == 0:
                    k = 0
                    while k < len(cands):
                        s = cands[k]
                        p = lptr_alloc(nv)
                        nin.append(lptr_new_inst("load.slot", p, "s" + str(s), f.slot_tys[s]))
                        d = lptr_alloc(nv)
                        nin.append(lptr_new_inst("field.get", d, "%" + str(p) + "+16", "int"))
                        nin.append(lptr_new_inst("store.slot", -1,
                                                 "s" + str(t_of[s]) + ", %" + str(d), ""))
                        k += 1
            ii += 1
        f.blocks[cb].insts = nin
        cbi += 1
    k = 0
    while k < len(cands):
        s = cands[k]
        if s < len(handled):
            handled[s] = 1
        k += 1
    n_access: int = 0
    k = 0
    while k < len(cands):
        n_access += cand_cnt[cands[k]]
        k += 1
    return [1, len(cands), n_access]


# 单函数（C++ list_data_ptr_function_impl）：返回 [any, cached_slots, loops_hit]。
def lptr_function(f: IRFunc, inert: list[int]) -> list[int]:
    if ir_func_has_handlers(f) == 1:
        return [0, 0, 0]
    if rot_is_generator(f) == 1:
        return [0, 0, 0]
    nb0: int = len(f.blocks)
    ns0: int = len(f.slot_tys)
    if nb0 < 3 or ns0 <= 0:
        return [0, 0, 0]
    # 槽地址被取过 -> 可能被间接写，不缓存。
    addr_taken: list[int] = ir_zero_list(ns0)
    b: int = 0
    while b < nb0:
        insts: list[IRInst] = f.blocks[b].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "slot.addr":
                sidx: int = lptr_slot_of(ins)
                if sidx >= 0 and sidx < ns0:
                    addr_taken[sidx] = 1
            ii += 1
        b += 1
    cfg: tuple[list[list[int]], list[list[int]], list[int]] = licm_cfg(f)
    succ: list[list[int]] = cfg[0]
    pred: list[list[int]] = cfg[1]
    reach: list[int] = cfg[2]
    dom: list[list[int]] = licm_dom(succ, pred, reach, nb0)
    loops: list[list[int]] = lptr_find_loops(succ, pred, reach, dom, nb0)
    if len(loops) == 0:
        return [0, 0, 0]
    handled: list[int] = ir_zero_list(ns0)
    nv0: int = ir_func_vreg_count(f)
    # 单定义才安全改写（多定义 vreg 在不同点可能是别的值）。
    def_cnt: list[int] = ir_zero_list(nv0)
    b = 0
    while b < nb0:
        insts = f.blocks[b].insts
        ii = 0
        while ii < len(insts):
            ins = insts[ii]
            if ins.dst >= 0 and ins.dst < nv0:
                def_cnt[ins.dst] += 1
            ii += 1
        b += 1
    budget: list[int] = [LPTR_MAX_CACHES]
    any: int = 0
    nslots: int = 0
    nloops: int = 0
    li: int = 0
    while li < len(loops):
        r: list[int] = lptr_loop(f, loops[li], addr_taken, def_cnt, nv0, inert,
                                 handled, budget)
        if r[0] == 1:
            any = 1
            nslots += r[1]
            nloops += 1
        li += 1
    return [any, nslots, nloops]


# 模块级 pass 入口（ir_run_pass 的 "list_data_ptr" dispatch；4 元组口径同框架）。
def opt_pass_list_data_ptr(m: IRModule) -> list[int]:
    inert: list[int] = bce_shape_inert(m)
    slots: int = 0
    loops: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = lptr_function(m.funcs[fi], inert)
        slots += r[1]
        loops += r[2]
        if r[0] == 1:
            changed_funcs += 1
        fi += 1
    m.stats.list_ptr[0] += slots
    m.stats.list_ptr[1] += loops
    m.stats.list_ptr[2] += changed_funcs
    return [slots, loops, 0, changed_funcs]


# 文本级入口（plain Python 参考实现 / 单 pass harness 复用；pa_compiler 走 opt_apply）。
def opt_lptr_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_list_data_ptr(m)
    return ir_emit_text(m)


def opt_lptr_report(stats: OptStats) -> str:
    return ("opt=list_data_ptr cached_slots=" + str(stats.list_ptr[0]) +
            " loops=" + str(stats.list_ptr[1]) +
            " changed_funcs=" + str(stats.list_ptr[2]))
