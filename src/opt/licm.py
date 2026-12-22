# ── tier C：LICM 循环不变量外提（C++ cpp-final:src/opt/loop.cpp licm_function 的 pa 端移植）──
#
# 移植来源：`cpp-final:src/opt/loop.cpp` 的 `hoist_loop` + `licm_function`（含批量化语义），
# 论据/判据逐条对应 C++，差异只允许出现在语言层（pa 无 unordered_set，用定长 list；
# 无引用，用下标回写）。参考 C++ 注释里的历史 bug：堆槽不搬、可能抛异常的指令不搬、
# 检查型下标不搬、多定义 vreg 的操作数不放行。
#
# 算法（与 C++ 同）：
#   1) CFG（succ/pred/reach）→ 支配集（迭代数据流，位集按 64 位字打包）→ 自然循环
#      （回边 n->h 且 h 支配 n；循环体 = 从 n 反向可达 h 的闭包）；
#   2) 一轮（最多 64 轮）里按头块升序对所有候选循环做 hoist_loop：
#      - 收集循环内事实：被写槽/被写全局/有调用（LoadSlot/LoadGlobal 的判据）；
#      - 可能的槽地址（全函数扫描，被取地址的槽不搬，可能被间接写）；
#      - vreg 定义块 / 多定义表 / hoisted_dst；
#      - 反复扫描循环内块，把 hoistable 指令按发现序移入 hoisted，直到不再命中；
#      - 计算循环外前驱（jump/branch 目标 == h，或布局 fallthrough b+1==h）；
#      - 外面前驱改跳新前置块 p；p 里放 hoisted 指令 + jump h；p 追加到块表尾部；
#      - 更新支配集（C++ extend_dom_for_preheader 的等价实现：直接重算）与循环体
#        （p ∈ loop i ⇔ i != h 且 h ∈ loop i）；
#   3) has_handlers / is_generator 函数跳过（has_handlers 以 eh.* 指令判；is_generator
#此后用 gen.* op 文本口径 —— ir-ops 把 gen.* 纳入 IR_ALL_OPS 后可解析）。
#
# 外提点语义：p 只在真正进入循环时执行一次，所以即使循环零次执行也不会提前执行
# hoisted 指令（异常/副作用面不变）；hoistable 判据本身也排除所有可能抛异常的指令。
#
# 门控：pa_compiler --opt=licm（或 --opt=all = fold+licm，模拟 C++ 的 fold→licm 顺序）；
# 默认路径（不加 --opt）零调用、产物逐字节不变。
#
# 验证（tools/selfhost_licm_check.py，docs/arch/99-r46-licm.md）：
#   A) canonical 348 例：不加 --opt 时 pa IR/asm 与 stage0 -O0 逐字节零回归；
#   B) plain Python 参考实现 == pa 编译版 --opt=licm 的 IR（逐字节，双实现对拍）；
#   C) 与 C++ LICM 的差分 oracle（-O0 降级 + 仅 licm 的临时 C++ 门控）逐字节相同；
#   D) --opt=licm 产物 asm+链接运行 stdout/rc 与未优化一致；
#   E) 二次应用不动点（idempotence）。
#
# 拼接顺序（tools/selfhost_manifest.py）：lower -> ir -> opt -> pc；opt 组内
# opt_fold.py 在前、本文件在后（fold → licm 与 C++ 固定 pass 顺序一致）。

# 统计：[hoisted_insts, preheaders, loops_hoisted, changed_funcs]（pa 无 global 语句，
# 靠 list 原地改；与 opt_fold.OPT_STATS 同约定）。opt_pass_licm 每调用一次累加一次。

# 非堆类型白名单：C++ ir_is_heap 取反的**保守子集**。只有这些类型名的槽按「非堆」
# 处理，其余（list/dict/tuple/str/bytes/big/类/函数/Optional/未知识别名）一律按堆
# 处理 —— 错判方向必须是「少搬」（堆槽外提 = 0.419 段错误的直接来源）。
# 语料实测的槽类型里非堆的只有 int/float/bool/u64/unknown 五类；定宽整数与 ptr/method
# 按 C++ traits 一并列入。新增非堆 kind 时要同步这里（否则只是少搬，不会算错）。
LICM_NONHEAP: list[str] = ["int", "bool", "float", "None", "unknown",
                           "i8", "i16", "i32", "u8", "u16", "u32", "u64",
                           "ptr", "method"]

# 可能抛异常的调用类 op（C++ opt_may_raise 的 Call/CallRt/CallDirect/VCall 族；
# pa canonical IR：direct/rt/vcall + pymod 后新增的函数值间接调用 `call`
# （补：不把它算进 has_call 会让循环内 load.global 被错误外提））。
LICM_CALL_OPS: list[str] = ["call.direct", "call.rt", "vcall", "vcall.static", "call", "super.vcall"]
# 其余可能抛异常的 op：检查型下标 + 除法/取模（C++ opt_may_raise 的 IndexLoad/
# IndexStore + BinKind::Div/Mod/FloorDiv）。index.get.unchecked 不抛，不在表里。
LICM_RAISE_OPS: list[str] = ["index.get", "index.set", "bin.div", "bin.floordiv",
                             "bin.mod"]
# hoistable 的常量/函数地址族（C++ switch 的 ConstInt/ConstFloat/ConstStr/ConstNone/
# ConstBig/FuncAddr；ConstStr 是堆值但常量字符串不可变，C++ 同样外提）。
LICM_CONST_OPS: list[str] = ["const.int", "const.float", "const.str", "const.none",
                             "const.big", "func.addr"]
LICM_UN_OPS: list[str] = ["un.neg", "un.pos", "un.bitnot", "un.not"]
LICM_SAFE_INT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and",
                                 "bin.or", "bin.xor"]
LICM_SAFE_FLOAT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul"]
LICM_BIN_OPS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.div", "bin.floordiv",
                           "bin.mod", "bin.pow", "bin.and", "bin.or", "bin.xor",
                           "bin.shl", "bin.shr"]


# 类型判定（C++ numeric_ty / ir_is_float / ir_is_heap 的 pa 面；类型名来自 IR 注解）：
#   numeric_ty(t) = Bool | Int | Float（**不含定宽整数**；u64 不是 numeric_ty）
def licm_numeric_ty(t: str) -> int:
    if t in ("bool", "int", "float"):
        return 1
    return 0


def licm_float_ty(t: str) -> bool:
    return t == "float"


# 堆判定：白名单里的类型名非堆，其余按堆（保守）。空串 = C++ 的 null TypePtr（非堆）。
def licm_heap_ty(t: str) -> int:
    if t == "":
        return 0
    return 1 - ir_op_in(LICM_NONHEAP, t)


# 终止指令（C++ loopcfg::is_terminator 的 pa IR 子集：canonical IR 只有这三种）；
# 非终止指令（如 call.rt 收尾的块）按布局 fallthrough 取下一块。
def licm_terminator(op: str) -> int:
    if op in ("jump", "branch", "return"):
        return 1
    return 0


# C++ fn.is_generator（resume 函数）的文本口径 = 含 gen.* op；gen.new/gen.set 是
# 创建包装（C++ gen_suspend.cpp 不置 is_generator），不算。与 ir_optmeta.ir_func_is_generator
# 同口径；plain Python harness 只 exec ir/opt 组，故本段保留自包含拷贝。
def licm_is_generator(f: IRFunc) -> bool:
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        for item in insts:
            op: str = item.op
            if len(op) > 4 and op.startswith("gen.") and op != "gen.new" and op != "gen.set":
                return True
        bi += 1
    return False


# Reconstruct the register type table from definitions.
def licm_vreg_tys(f: IRFunc) -> list[str]:
    nv: int = ir_func_vreg_count(f)
    vt: list[str] = []
    i: int = 0
    while i < nv:
        vt.append("")
        i += 1
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.dst >= 0 and ins.dst < nv:
                vt[ins.dst] = ins.typ
            ii += 1
        bi += 1
    return vt


# 可能抛异常（C++ opt_may_raise 的 pa 面）：调用/检查型下标/除法族恒 true；
# Convert 只在「目标 int 且源类型 float/unknown/缺失」时抛（cvttsd2si 哨兵）。
def licm_may_raise(ins: IRInst, vt: list[str]) -> bool:
    op: str = ins.op
    if ir_op_in(LICM_CALL_OPS, op) == 1:
        return True
    if ir_op_in(LICM_RAISE_OPS, op) == 1:
        return True
    if op == "convert":
        if ins.typ != "int":
            return False
        vs: list[int] = ins.uses
        if len(vs) < 1:
            return True
        a: int = vs[0]
        if a < 0 or a >= len(vt):
            return True
        at: str = vt[a]
        if at == "":
            return True
        if at in ("float", "unknown"):
            return True
        return False
    return False


# 操作数可用（C++ operand_ok）：hoisted / 多定义 / 定义块在循环外且被头块支配。
def licm_operand_ok(r: int, hoisted_dst: list[int], multi_def: list[int],
                    def_block: list[int], body: list[int],
                    dom: list[list[int]], h: int) -> int:
    if r < 0:
        return 1
    if r < len(hoisted_dst) and hoisted_dst[r] == 1:
        return 1
    if r < len(multi_def) and multi_def[r] == 1:
        return 0
    if r >= len(def_block):
        return 1
    db: int = def_block[r]
    if db < 0:
        return 1
    if body[db] == 1:
        return 0
    return 1 if ir_dominates(dom, db, h) else 0


def licm_operand_numeric(r: int, vt: list[str]) -> int:
    if r < 0 or r >= len(vt):
        return 0
    return licm_numeric_ty(vt[r])


# 单条指令可外提（C++ hoistable switch 逐 case 对应；判据注释见文件头与 C++ 源）。
# 参数：ins / 循环头 h / 循环体 0-1 向量 / 支配集 / 外提/定义表 / vreg 类型表 /
# 槽写、槽取址、全局写、循环内调用标记 / 槽表 / 全局数。
def licm_hoistable(ins: IRInst, h: int, body: list[int], dom: list[list[int]],
                   hoisted_dst: list[int], multi_def: list[int],
                   def_block: list[int], vt: list[str],
                   slot_written: list[int], slot_addr: list[int],
                   global_written: list[int], has_call: int,
                   slot_tys: list[str], n_globals: int) -> int:
    if licm_may_raise(ins, vt):
        return 0
    if ins.dst < 0:
        return 0
    op: str = ins.op
    if ir_op_in(LICM_CONST_OPS, op) == 1:
        return 1
    vs: list[int] = ins.uses
    if relation_ir(op) >= 0:
        if len(vs) != 2:
            return 0
        if licm_operand_ok(vs[0], hoisted_dst, multi_def, def_block, body, dom, h) == 0:
            return 0
        if licm_operand_ok(vs[1], hoisted_dst, multi_def, def_block, body, dom, h) == 0:
            return 0
        if licm_operand_numeric(vs[0], vt) == 0:
            return 0
        if licm_operand_numeric(vs[1], vt) == 0:
            return 0
        return 1
    if ir_op_in(LICM_UN_OPS, op) == 1:
        if len(vs) != 1:
            return 0
        if licm_operand_numeric(vs[0], vt) == 0:
            return 0
        return licm_operand_ok(vs[0], hoisted_dst, multi_def, def_block, body, dom, h)
    if ir_op_in(LICM_BIN_OPS, op) == 1:
        if licm_numeric_ty(ins.typ) == 0:
            return 0
        ok: int = 0
        if licm_float_ty(ins.typ):
            ok = ir_op_in(LICM_SAFE_FLOAT_BINS, op)
        else:
            ok = ir_op_in(LICM_SAFE_INT_BINS, op)
        if ok == 0:
            return 0
        if len(vs) != 2:
            return 0
        if licm_operand_ok(vs[0], hoisted_dst, multi_def, def_block, body, dom, h) == 0:
            return 0
        if licm_operand_ok(vs[1], hoisted_dst, multi_def, def_block, body, dom, h) == 0:
            return 0
        if licm_operand_numeric(vs[0], vt) == 0:
            return 0
        if licm_operand_numeric(vs[1], vt) == 0:
            return 0
        return 1
    if op == "convert":
        if len(vs) != 1:
            return 0
        a: int = vs[0]
        if licm_numeric_ty(ins.typ) == 0:
            return 0
        if a < 0 or a >= len(vt):
            return 0
        if licm_numeric_ty(vt[a]) == 0:
            return 0
        return licm_operand_ok(a, hoisted_dst, multi_def, def_block, body, dom, h)
    if op == "load.slot":
        idx: int = ins.operands.slot
        if idx < 0 or idx >= len(slot_written):
            return 0
        # 堆槽不搬：帧记录登记栈槽地址（异常展开按地址读值），且循环里的
        # IndexStore/RC 可能间接改写；nbody energy 栈槽复用的历史段错误即此。
        if idx < len(slot_tys) and licm_heap_ty(slot_tys[idx]) == 1:
            return 0
        if slot_written[idx] == 1:
            return 0
        if slot_addr[idx] == 1:
            return 0
        return 1
    if op == "load.global":
        idx = ins.operands.global_id
        if idx < 0 or idx >= n_globals:
            return 0
        if has_call == 1:
            return 0
        if global_written[idx] == 1:
            return 0
        return 1
    return 0


# 改边：把终止指令里指向 from_bb 的目标改成 to_bb。
# jump 单目标；branch 双目标（两个都等于 from_bb 时都改）。返回 1 = 改过。
def licm_retarget(ins: IRInst, from_bb: int, to_bb: int) -> int:
    if ins.op == "jump":
        if ir_inst_bb_targets(ins)[0] == from_bb:
            ir_set_jump(ins, to_bb)
            return 1
        return 0
    if ins.op == "branch":
        tg: list[int] = ir_inst_bb_targets(ins)
        n1: int = tg[0]
        n2: int = tg[1]
        hit: bool = False
        if n1 == from_bb:
            hit = True
        if n2 == from_bb:
            hit = True
        if not hit:
            return 0
        if n1 == from_bb:
            n1 = to_bb
        if n2 == from_bb:
            n2 = to_bb
        ir_set_branch(ins, ins.uses[0], n1, n2)
        return 1
    return 0


# 单个循环的 hoist（C++ hoist_loop 逐条对应）。返回 [changed, hoisted_insts]。
def licm_facts(f: IRFunc) -> tuple[list[int], list[int], list[int], list[str]]:
    # Preheaders only move existing definitions and add jumps. Slot escapes
    # and definition multiplicity are therefore invariant across loop visits.
    vt: list[str] = licm_vreg_tys(f)
    defs: list[int] = ir_minus_list(len(vt))
    multi: list[int] = ir_zero_list(len(vt))
    addr: list[int] = ir_zero_list(len(f.slot_tys))
    b: int = 0
    for block in f.blocks:
        for inst in block.insts:
            if inst.op == "slot.addr":
                slot: int = inst.operands.slot
                if slot >= 0 and slot < len(addr):
                    addr[slot] = 1
            if inst.dst >= 0 and inst.dst < len(vt):
                if defs[inst.dst] < 0:
                    defs[inst.dst] = b
                else:
                    multi[inst.dst] = 1
        b += 1
    return (addr, defs, multi, vt)


def licm_has_retreat(succ: list[list[int]], reach: list[int]) -> bool:
    # Every reachable cycle has a non-increasing edge, including self loops.
    for n in range(len(succ)):
        if reach[n] == 1:
            for target in succ[n]:
                if target <= n:
                    return True
    return False


def licm_hoist_loop(f: IRFunc, h: int, body: list[int], dom: list[list[int]],
                    n_globals: int, incoming: list[int], slot_addr: list[int],
                    def_block: list[int], multi_def: list[int], vt: list[str]) -> list[int]:
    nb: int = len(f.blocks)
    slot_tys: list[str] = f.slot_tys
    nslots: int = len(slot_tys)
    # ── 1) 循环外前驱：没有就没法插前置块（C++ 同判据）──
    outside: list[int] = []
    # Predecessors are ordered by block, with adjacent duplicate edges.
    b: int = 0
    insts: list[IRInst] = []
    for src in incoming:
        if body[src] == 0 and (len(outside) == 0 or outside[len(outside)-1] != src):
            outside.append(src)
    if not outside:
        return [0, 0]
    # ── 2) 循环内事实：被写槽 / 被写全局 / 有调用 ──
    slot_written: list[int] = ir_zero_list(nslots)
    global_written: list[int] = ir_zero_list(n_globals)
    has_call: int = 0
    b = 0
    while b < nb:
        if body[b] == 1:
            insts = f.blocks[b].insts
            ii: int = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                op: str = ins.op
                if op == "store.slot":
                    idx: int = ins.operands.slot
                    if idx >= 0 and idx < nslots:
                        slot_written[idx] = 1
                elif op == "store.global":
                    idx = ins.operands.global_id
                    if idx >= 0 and idx < n_globals:
                        global_written[idx] = 1
                elif ir_op_in(LICM_CALL_OPS, op) == 1:
                    has_call = 1
                ii += 1
        b += 1
    # ── 3) 被取过地址的槽不搬（全函数扫描，可能被间接写）──
    nv: int = len(vt)

    hoisted: list[IRInst] = []
    hoisted_dst: list[int] = ir_zero_list(nv)
    again: bool = True
    while again:
        again = False
        b = 0
        while b < nb:
            if body[b] == 1:
                insts = f.blocks[b].insts
                i: int = 0
                while i < len(insts):
                    ins = insts[i]
                    hit: int = licm_hoistable(ins, h, body, dom, hoisted_dst,
                                              multi_def, def_block, vt, slot_written,
                                              slot_addr, global_written, has_call,
                                              slot_tys, n_globals)
                    if hit == 0:
                        i += 1
                        continue
                    hoisted.append(ins)
                    hoisted_dst[ins.dst] = 1
                    insts.pop(i)
                    again = True
            b += 1
    if not hoisted:
        return [0, 0]
    # ── 6) 循环外前驱改跳新前置块 p（尾部追加，C++ 同）──
    pidx: int = nb
    k: int = 0
    while k < len(outside):
        b = outside[k]
        insts = f.blocks[b].insts
        terminated: int = 0
        redirected: int = 0
        if len(insts) > 0:
            terminated = licm_terminator(insts[len(insts) - 1].op)
            redirected = licm_retarget(insts[len(insts) - 1], h, pidx)
        if terminated == 0 and redirected == 0 and b + 1 == h:
            j: IRInst = IRInst()
            ir_set_jump(j, pidx)
            insts.append(j)
        k += 1
    pre: IRBlock = IRBlock(pidx, "licm.pre", hoisted)
    j2: IRInst = IRInst()
    ir_set_jump(j2, h)
    pre.insts.append(j2)
    f.blocks.append(pre)
    for moved in hoisted:
        # Multi-def operands are rejected by licm_operand_ok. The type map
        # uses the last definition in block order, now the appended one.
        def_block[moved.dst] = pidx
        vt[moved.dst] = moved.typ
    return [1, len(hoisted)]


# 单函数 LICM（C++ licm_function 逐条对应）。返回 [changed, hoisted, preheaders, loops]。
# Splitting every external edge to a non-entry loop header preserves
# dominance between old blocks. The new preheader has exactly the strict
# dominators of h plus itself. It dominates h and every block h dominated.
def licm_split_entry(f: IRFunc, h: int, body: list[int], pred: list[list[int]],
                     dom: list[list[int]]) -> bool:
    p: int = len(dom)
    if h == 0 or p != len(f.blocks) - 1 or not ir_dominates(dom, h, h):
        return False
    # Appending after a non-terminator also creates a fallthrough edge.
    tail: list[IRInst] = f.blocks[p - 1].insts
    if len(tail) == 0 or licm_terminator(tail[len(tail)-1].op) == 0:
        return False
    inner: list[int] = []
    outer: list[int] = []
    for src in pred[h]:
        if body[src] == 0:
            outer.append(src)
        else:
            # An unredirected side entry invalidates the split-edge proof.
            if ir_dominates(dom, src, src) and not ir_dominates(dom, h, src):
                return False
            inner.append(src)
    if not outer:
        return False
    inner.append(p)
    pred[h] = inner
    pred.append(outer)
    word: int = p >> 6
    bit: int = 1 << (p & 63)
    for row in dom:
        if len(row) == word:
            row.append(0)
        if ((row[h >> 6] >> (h & 63)) & 1) != 0:
            row[word] = row[word] | bit
    fresh: list[int] = ir_clone_ints(dom[h])
    fresh[h >> 6] = fresh[h >> 6] ^ (1 << (h & 63))
    dom.append(fresh)
    return True


def licm_function(f: IRFunc, analyses: FunctionAnalyses, n_globals: int) -> list[int]:
    # C++ licm_function 对生成器函数整函数跳过（fn.is_generator）。
    if licm_is_generator(f):
        return [0, 0, 0, 0]
    # C++ 同一判据还包含 fn.has_handlers（老 setjmp try/finally 等没有 eh.*
    # 标记、但 has_handlers=1 的函数整函数跳过 LICM）。真实标志优先（-O2 由
    # lower_handler_flags 进程内交接），退化到文本口径（eh.* / setjmp+try.* 块名）。
    if ir_func_has_handlers(f) == 1:
        return [0, 0, 0, 0]
    # has_handlers：canonical IR 里出现 eh.* 即含保护区（C++ 直接跳过整函数）。
    b: int = 0
    while b < len(f.blocks):
        insts: list[IRInst] = f.blocks[b].insts
        for item in insts:
            op: str = item.op
            if op in ("eh.begin", "eh.end", "eh.landing.pad"):
                return [0, 0, 0, 0]
        b += 1
    nb0: int = len(f.blocks)
    if nb0 < 2:
        return [0, 0, 0, 0]
    flow: FlowFacts = analyses.normal()
    succ: list[list[int]] = flow.succ
    pred: list[list[int]] = flow.pred
    reach: list[int] = flow.reach
    if not licm_has_retreat(succ, reach):
        return [0, 0, 0, 0]
    dom: list[list[int]] = flow.dominators()
    lf: tuple[list[list[int]], int] = flow.loops()
    bodies: list[list[int]] = lf[0]
    if lf[1] == 0:
        return [0, 0, 0, 0]
    (addr, defs, multi, types) = licm_facts(f)
    any_changed: int = 0
    hoisted_total: int = 0
    pre_total: int = 0
    loops_total: int = 0
    # 轮数上限 64（与原实现同口径）：层叠循环需要下一轮再扫（内层前置块的值被
    # 外层用到时，外层候选状态下一轮才变）。有变化就一定继续，不会漏提。
    guard: int = 0
    while guard < 64:
        changed: bool = False
        h: int = 0
        while h < nb0:
            body: list[int] = bodies[h]
            if not body:
                h += 1
                continue
            r: list[int] = licm_hoist_loop(f, h, body, dom, n_globals, pred[h], addr, defs, multi, types)
            if r[0] == 1:
                changed = True
                any_changed = 1
                hoisted_total += r[1]
                pre_total += 1
                loops_total += 1
                # Detach the initial snapshot before incremental preheader edits.
                analyses.invalidate()
                if not licm_split_entry(f, h, body, pred, dom):
                    flow = analyses.normal()
                    pred = flow.pred
                    dom = flow.dominators()
                # 循环体扩展：p 在 loop i 体内 ⇔ i != h 且 loop i 体含 h（C++ 同）。
                i: int = 0
                while i < nb0:
                    bi2: list[int] = bodies[i]
                    if bi2:
                        inside: int = 0
                        if i != h and bi2[h] == 1:
                            inside = 1
                        bi2.append(inside)
                    i += 1
            h += 1
        if not changed:
            break
        guard += 1
    res: list[int] = [any_changed, hoisted_total, pre_total, loops_total]
    return res


# 模块级 pass 入口（ir_run_pass 的 "licm" dispatch；返回本次增量，累加进 LICM_STATS）。
# 4 元组口径沿用框架约定，但对 LICM 语义为 [hoisted, preheaders, loops, changed_funcs]。
def opt_pass_licm(m: IRModule) -> list[int]:
    hoisted: int = 0
    preheaders: int = 0
    loops: int = 0
    changed_funcs: int = 0
    n_globals: int = len(m.globals)
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = licm_function(m.funcs[fi], ir_function_analyses(m, fi), n_globals)
        if r[0] == 1:
            changed_funcs += 1
        hoisted += r[1]
        preheaders += r[2]
        loops += r[3]
        fi += 1
    m.stats.licm[0] += hoisted
    m.stats.licm[1] += preheaders
    m.stats.licm[2] += loops
    m.stats.licm[3] += changed_funcs
    res: list[int] = [hoisted, preheaders, loops, changed_funcs]
    return res


# 模块级入口（文本 -> 文本）：解析 -> 跑 pass -> 发射。供 harness/plain Python 参考
# 实现复用；pa_compiler 走 opt_apply（同一路径）。
def opt_licm_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_licm(m)
    return ir_emit_text(m)


# 报告（--opt=licm 时由 opt_report 调用；统计项与 fold 的 4 元组同名接口区分）。
def opt_licm_report(stats: OptStats) -> str:
    return ("opt=licm hoisted=" + str(stats.licm[0]) + " preheaders=" +
            str(stats.licm[1]) + " loops=" + str(stats.licm[2]) +
            " changed_funcs=" + str(stats.licm[3]))


# 内部小工具（ir_model 未导出；只本文件用）。
def ir_clone_ints(src: list[int]) -> list[int]:
    return src[:]
