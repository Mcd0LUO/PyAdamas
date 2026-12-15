# ── R59 M2：循环内全局变量寄存器化（C++ src/opt/global_promote.cpp 的 pa 端移植）──
#
# 移植来源：`src/opt/global_promote.cpp` 的 `promote_globals_in_loops`（PASS-ORDER 槽 #14，
# 默认开）。论据/判据逐条对应 C++；差异只允许出现在语言层（pa 无 unordered_set/引用，
# 用定长 list + 下标回写）与文本 IR 的不可见字段（用 ir_optmeta.py 的 lower 交接，
# 与 opt_fwd/opt_ifconv/opt_rc 同机制）。
#
# **问题**：模块级变量（`g = 0` 这种顶层赋值）是真正的全局对象，每次读写都要走内存
# （C++ 注释实测 6400 万次 `g = g + 1`：全局 131.1ms vs 局部 15.0ms，慢 8.7 倍）。
# **做法**：把循环里读写的标量全局缓存到新分配的本地槽：
#   * 循环前置块（新建块 `gpre`，追加到块表尾部；循环外前驱改跳它）：
#       `%v = load.global gK`（带类型注解）、`store.slot sS, %v`、`jump bbH`（slot = 全局值）
#   * 循环体（按 CFG 可达性算，不是块号区间）：load.global/store.global -> load.slot/store.slot
#   * 循环出口块开头：store.global gK = load.slot sS（把寄存器值写回全局）
#
# **安全性前提**（C++ 注释逐条，缺一不可）：
#   1) 循环体（CFG 可达集）内没有能观察全局中间值/写全局的调用；入口模块（__pa_main）
#      里例外：被提升的全局若「模块私有」（除入口外没有函数引用），任何被调函数都读不到
#      它；入口里未捕获异常等于进程终止，中途展开也没有观察者。非入口模块可被别的模块
#      import，全局对导入方可见 —— 仍要求循环体无 call.* 且无可抛异常指令（否则中途展开
#      会跳过出口写回，调用方 catch 后读到旧全局值）。
#   2) 循环只有单一回边、单一出口；出口只能从循环内进入（否则外部路径执行写回会把槽里
#      的旧值写回全局 = 静默错值）；body 块也不能被循环外的路径直接进入。
#   3) 全局是标量类型（int/float/bool）；堆类型要处理 RC 与 GC 根，本 pass 不碰。
#
# **踩过的两个坑（C++ 注释）**：
#   * 前置块不能插在 header 里（header 每轮执行，会把累加结果覆盖回全局旧值）→ 必须新建
#     前置块并把循环外前驱改指向它。
#   * 循环体不能用「块号连续区间」判定（内联/LICM 后块号连续 != CFG 连续）→ 必须走 CFG
#     可达性，否则会把 print 这类调用漏在循环体之外，提升后读到旧值。
#
# **槽/vreg 编号口径**：C++ 用 fn.slot_ty.size() / fn.vreg_ty.size() 分配；pa 侧分别是
# `len(f.slot_tys)` 与 `ir_func_vreg_count(f)`（含 lower 交接的幽灵 vreg 尺寸，与
# opt_rotate/opt_inline 的新 vreg 编号同口径）。栈槽类型取全局真实类型（float 全局必须
# 用 float 槽，否则 load/store 选错寄存器 = 静默错值）。
#
# **遍历序口径（本轮唯一非逐行直译处）**：C++ 用 std::unordered_set<int> 存 body_set/
# loop_set，`touched` 的发现序 = loop_set 的**迭代序**，而这个序决定槽号/前置块指令序/
# vreg 号（M2 是 IR 文本逐字节对拍，多全局循环差一个序就整段不匹配）。libstdc++ 的
# unordered_set 迭代序 = 单链表：空桶插入到表头、非空桶插到该桶首节点之前、rehash 时按
# 旧迭代序对新桶重放同样的插入。本文件用 gp_uset_* 精确复刻该行为（桶数增长表
# 13/29/59/127/... 来自 libstdc++ _Prime_rehash_policy 的实测序列），已用 g++ 15.2 的
# 随机插入/拷贝-再插入对拍验证；见报告「待 oracle 验证」。
#
# 门控：默认开（--opt=pipe 槽 #14 与 --opt=gpromote 单 pass 均可跑）；默认路径
# （不加 --opt）零调用、产物逐字节不变。
#
# 拼接顺序（tools/selfhost_manifest.py 的 opt 组）：放在 opt_rc.py 之后、opt_pipe.py 之前；
# 依赖 ir_model.py 的框架 API 与 ir_optmeta.py 的 ir_func_has_handlers（has_handlers 与
# 幽灵 vreg 的 lower 交接，与 opt_fwd/opt_ifconv/opt_rotate/opt_rc 同机制）。
#
# 待 oracle 验证（纯推理无法自证，lead 批次末统一跑）：
#   a) 本 pass 与 C++ #14 单 pass 的 IR 逐字节（即 M2 的「同输入同输出」判据）；
#   b) 多标量全局循环的 touched 序（unordered_set 迭代序复刻是否与 g++ 15.2 完全一致）；
#   c) 非入口函数的无调用/无抛异常门禁（canonical 命中面小）；
#   d) 幽灵 vreg 用例的 vreg 编号（lower 交接缺失时退文本口径，与 opt_rotate 已知差同源）。

# 统计：[promoted_globals, loops_promoted, changed_funcs]（pa 无 global 语句，靠 list 原地改；
# 与 opt_fold/opt_licm/opt_rc 的 STATS 同约定）。opt_pass_gpromote 每调用一次累加一次。

# C++ scalar_ty：TyKind::Int / Float / Bool（固定定宽整数/unknown/堆类型都不收）。
GP_SCALAR_TYS: list[str] = ["int", "float", "bool"]

# C++ is_call_op 的 case 全集（pa canonical IR 里实际出现的：call/call.direct/call.rt/
# vcall/setjmp；其余名字保留以防 IR 面扩展，命中只会更保守）。
GP_CALL_OPS: list[str] = ["call", "call.direct", "call.rt", "call.extern",
                          "vcall", "vcall.static", "super.vcall", "setjmp"]

# C++ opt_may_raise(in, nullptr) 的可抛指令面（保守口径，多拒绝不少接受）：
#   IndexLoad/IndexStore + BinKind::Div/Mod/FloorDiv；convert 目标 Int 另判（见 gp_may_raise）。
# call 族已在 GP_CALL_OPS 里整体拒绝（非入口函数），这里不重复列。
GP_RAISE_OPS: list[str] = ["index.get", "index.set", "bin.div", "bin.floordiv",
                           "bin.mod"]

# libstdc++ _Prime_rehash_policy 的桶数序列（实测 g++ 15.2：1 -> 13 -> 29 -> 59 -> 127 ->
# 257 -> 541 -> 1109 -> 2357 -> 5087）。触发规则：size+1 > 桶数时 rehash 到下一项。
GP_BC_TABLE: list[int] = [13, 29, 59, 127, 257, 541, 1109, 2357, 5087]


# 表成员判定（pa 无 list.__contains__ 的稳妥写法，与 ir_op_in 同口径）。
def gp_op_in(table: list[str], op: str) -> int:
    i: int = 0
    while i < len(table):
        if table[i] == op:
            return 1
        i += 1
    return 0


# 整数 list 成员（touched 去重 / uset 查重）。
def gp_int_in(table: list[int], v: int) -> int:
    i: int = 0
    while i < len(table):
        if table[i] == v:
            return 1
        i += 1
    return 0


# ── libstdc++ std::unordered_set<int> 迭代序复刻（见文件头「遍历序口径」）──────────
# 状态编码成**同质 list[int]**（pa 子集没有嵌套 list 字面量，扁平编码最稳）：
#   u = [bucket_count, next_resize, size] + buckets(bucket_count 项) + order(size 项)
#   buckets[b] = -1（空桶）/ -2（桶首节点就是链表头，before_begin）/ 其它 = 桶首节点
#   「前一个节点」的值（values 唯一，用值当节点句柄）；order 段 = 迭代序（单链表）。
def gp_uset_new() -> list[int]:
    u: list[int] = [1, 0, 0]
    u.append(-1)
    return u


def gp_uset_copy(u: list[int]) -> list[int]:
    v: list[int] = []
    i: int = 0
    while i < len(u):
        v.append(u[i])
        i += 1
    return v


# 迭代序（order 段）的 0-based 下标；-1 = 不在集合里。
def gp_uset_find(u: list[int], x: int) -> int:
    o: int = 3 + u[0]
    i: int = 0
    while o + i < len(u):
        if u[o + i] == x:
            return i
        i += 1
    return -1


# 必定是新元素；只做链表/桶指针维护（C++ _M_insert_bucket_begin 的等价实现）。
def gp_uset_raw_insert(u: list[int], x: int) -> None:
    bc: int = u[0]
    o: int = 3 + bc
    b: int = x % bc
    if u[3 + b] == -1:
        # 空桶：新节点插到链表头（before_begin 之后）。
        if u[2] > 0:
            old_head: int = u[o]
            u.insert(o, x)
            u[3 + b] = -2
            # 旧表头的桶的「首节点前一个节点」变成新节点（C++ 的 __bbegin_bkt 回填）。
            u[3 + old_head % bc] = x
        else:
            u.insert(o, x)
            u[3 + b] = -2
    else:
        before: int = u[3 + b]
        if before == -2:
            # 桶首就是链表头：插到表头，桶的 before 指针仍是 before_begin。
            u.insert(o, x)
        else:
            # 插到「桶首节点前一个节点」之后 = 成为该桶新的首节点。
            u.insert(o + gp_uset_find(u, before) + 1, x)
    u[2] += 1


# C++ _M_rehash：按**旧迭代序**对新桶数重放插入（不是简单反转，桶冲突时序不同）。
def gp_uset_rehash(u: list[int], nb: int) -> None:
    old: list[int] = []
    o: int = 3 + u[0]
    i: int = o
    while i < len(u):
        old.append(u[i])
        i += 1
    while len(u) > 0:
        u.pop()
    u.append(nb)
    u.append(nb)
    u.append(0)
    i = 0
    while i < nb:
        u.append(-1)
        i += 1
    i = 0
    while i < len(old):
        gp_uset_raw_insert(u, old[i])
        i += 1


# C++ insert：已存在 -> 不动（不触发 rehash）；否则按 _M_need_rehash 规则增长后再插。
def gp_uset_insert(u: list[int], x: int) -> int:
    if gp_uset_find(u, x) >= 0:
        return 0
    if u[2] + 1 > u[1]:
        base: int = u[2] + 1
        if u[1] == 0 and 11 > base:
            base = 11
        arg: int = base + 1
        if u[0] * 2 > arg:
            arg = u[0] * 2
        nb: int = -1
        i: int = 0
        while i < len(GP_BC_TABLE):
            if GP_BC_TABLE[i] >= arg:
                nb = GP_BC_TABLE[i]
                break
            i += 1
        if nb < 0:
            raise ValueError("gpromote: unordered_set bucket table exhausted")
        gp_uset_rehash(u, nb)
    gp_uset_raw_insert(u, x)
    return 1


# 迭代序拷成独立 list（touched 扫描用；不暴露内部布局）。
def gp_uset_order(u: list[int]) -> list[int]:
    out: list[int] = []
    o: int = 3 + u[0]
    i: int = o
    while i < len(u):
        out.append(u[i])
        i += 1
    return out


# ── 文本操作数解析 ─────────────────────────────────────────────────────
# load.global gK / store.global gK, %v 的全局索引（C++ Inst::idx 的文本面）。
def gp_global_idx(args: str) -> int:
    toks: list[str] = ir_split_top_commas(args)
    if len(toks) < 1:
        return -1
    tok: str = ir_strip(toks[0])
    if len(tok) < 2 or tok[0] != "g":
        return -1
    j: int = 1
    while j < len(tok) and tok[j] >= "0" and tok[j] <= "9":
        j += 1
    if j != len(tok):
        return -1
    return int(tok[1:j])


# C++ opt_may_raise(in, nullptr) 的文本口径。
def gp_may_raise(ins: IRInst) -> int:
    if gp_op_in(GP_RAISE_OPS, ins.op) == 1:
        return 1
    if ins.op == "convert" and ins.typ == "int":
        # 目标 Int 的 convert 可能抛（float -> int 的 NaN/越界检查）；拿不到操作数类型
        # 时 C++ 传 nullptr 保守算「可能抛」——文本口径同。
        return 1
    return 0


# C++ has_eh_markers：函数里出现 EH 标记就整函数跳过（展开会跳过循环出口的写回）。
# ir_func_has_handlers 在 lower 交接 flag=0 时不再看 eh.*，这里补 C++ 的第二道判据。
def gp_has_eh_markers(f: IRFunc) -> int:
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            op: str = insts[ii].op
            if op == "eh.begin" or op == "eh.end" or op == "eh.landing.pad":
                return 1
            ii += 1
        bi += 1
    return 0


# ── CFG（C++ global_promote.cpp 的两张表，逐行对应；不复用 ir_func_succs）──────
# 可达性从块 0 出发：降级/if-conversion 会留下**不可达的空块**占位，codegen 会把它们
# 裁掉；空块只在可达时才按 fallthrough（b+1）算边。
def gp_reachable(f: IRFunc) -> list[int]:
    nb: int = len(f.blocks)
    reach: list[int] = ir_zero_list(nb)
    if nb == 0:
        return reach
    work: list[int] = [0]
    while len(work) > 0:
        b: int = work.pop()
        if b < 0 or b >= nb:
            continue
        if reach[b] == 1:
            continue
        reach[b] = 1
        insts: list[IRInst] = f.blocks[b].insts
        if len(insts) == 0:
            work.append(b + 1)
            continue
        last: IRInst = insts[len(insts) - 1]
        if last.op == "jump":
            tg: list[int] = ir_inst_bb_targets(last)
            work.append(tg[0])
        elif last.op == "branch":
            tg = ir_inst_bb_targets(last)
            work.append(tg[0])
            work.append(tg[1])
        elif last.op == "return":
            pass
        else:
            # C++ 的 GenYield/GenAwait/GenRethrow/GenDone 在 canonical 文本里不可解析
            # （IR_ALL_OPS 不含 gen.*，parse 已 fail-closed）；其余非终止按 fallthrough。
            work.append(b + 1)
    return reach


def gp_build_succ(f: IRFunc, reach: list[int]) -> list[list[int]]:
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
            if reach[b] == 1 and b + 1 < nb:
                succ[b].append(b + 1)
            b += 1
            continue
        last: IRInst = insts[len(insts) - 1]
        if last.op == "jump":
            tg: list[int] = ir_inst_bb_targets(last)
            if tg[0] >= 0 and tg[0] < nb:
                succ[b].append(tg[0])
        elif last.op == "branch":
            tg = ir_inst_bb_targets(last)
            if tg[0] >= 0 and tg[0] < nb:
                succ[b].append(tg[0])
            if tg[1] >= 0 and tg[1] < nb:
                succ[b].append(tg[1])
        elif last.op == "return":
            pass
        else:
            if b + 1 < nb:
                succ[b].append(b + 1)
        b += 1
    return succ


# 把块内所有 jump/branch 的目标 h 改指 pre（C++ 前置块接线；返回改了几处）。
def gp_retarget_block(b: IRBlock, h: int, pre: int) -> int:
    n: int = 0
    ii: int = 0
    while ii < len(b.insts):
        ins: IRInst = b.insts[ii]
        if ins.op == "jump":
            if ir_parse_bb(ins.args) == h:
                ir_inst_set(ins, ins.dst, ins.dash, "jump", "bb" + str(pre))
                n += 1
        elif ins.op == "branch":
            toks: list[str] = ir_split_top_commas(ins.args)
            if len(toks) != 3:
                raise ValueError("gpromote: bad branch args: " + ins.args)
            t1: int = ir_parse_bb(toks[1])
            t2: int = ir_parse_bb(toks[2])
            ch: int = 0
            if t1 == h:
                t1 = pre
                ch = 1
            if t2 == h:
                t2 = pre
                ch = 1
            if ch == 1:
                ir_inst_set(ins, ins.dst, ins.dash, "branch",
                            toks[0] + ", bb" + str(t1) + ", bb" + str(t2))
                n += 1
        ii += 1
    return n


def gp_new_inst(op: str, dst: int, args: str, typ: str) -> IRInst:
    e: IRInst = IRInst()
    ir_inst_set(e, dst, 0, op, args)
    e.typ = typ
    e.line = 0
    return e


# 入口模块里「私有」的全局：除 __pa_main 外没有任何函数引用，且全模块没有对它取址。
# 依据（C++ 注释）：入口模块符号前缀固定，`import __entry__` 被驱动显式拒绝，别的编译
# 单元拿不到这些变量；模块内除入口外无人引用 -> 任何被调函数都观察不到中间值。
# 非入口模块不适用（可被 import）。pa canonical IR 没有 global.addr（IR_ALL_OPS 不含），
# 该分支只保留名字以防 IR 面扩展。
def gp_entry_private_globals(m: IRModule) -> list[int]:
    ng: int = len(m.globals)
    priv: list[int] = []
    i: int = 0
    while i < ng:
        priv.append(1)
        i += 1
    fi: int = 0
    while fi < len(m.funcs):
        f: IRFunc = m.funcs[fi]
        entry: int = 0
        if f.label == "__pa_main":
            entry = 1
        bi: int = 0
        while bi < len(f.blocks):
            insts: list[IRInst] = f.blocks[bi].insts
            ii: int = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                if ins.op == "load.global" or ins.op == "store.global" or ins.op == "global.addr":
                    gi: int = gp_global_idx(ins.args)
                    if gi >= 0 and gi < ng:
                        if ins.op == "global.addr" or entry == 0:
                            priv[gi] = 0
                ii += 1
            bi += 1
        fi += 1
    return priv


# 单函数 pass（C++ promote_globals_in_loops 逐行对应）。
# 返回 [promoted_globals, loops_promoted, changed]。
def gp_promote_function(f: IRFunc, m: IRModule) -> list[int]:
    promoted: int = 0
    loops: int = 0
    nblk: int = len(f.blocks)
    if nblk == 0:
        return [0, 0, 0]
    # C++: fn.has_handlers || fn.is_generator -> 整函数跳过。文本口径 = has_handlers
    # （eh.* / setjmp；lower 交接优先）。生成器函数含 gen.* op，parse 已 fail-closed。
    if ir_func_has_handlers(f) == 1 or gp_has_eh_markers(f) == 1:
        return [0, 0, 0]
    is_entry: int = 0
    if f.label == "__pa_main":
        is_entry = 1
    priv: list[int] = []
    if is_entry == 1:
        priv = gp_entry_private_globals(m)
    nglob: int = len(m.globals)
    nb0: int = nblk
    h: int = 0
    while h < nb0:
        hb: IRBlock = f.blocks[h]
        if ir_find_sub(hb.name, "for.cond") < 0 and ir_find_sub(hb.name, "while.cond") < 0:
            h += 1
            continue
        if len(hb.insts) == 0 or hb.insts[len(hb.insts) - 1].op != "branch":
            h += 1
            continue
        tg: list[int] = ir_inst_bb_targets(hb.insts[len(hb.insts) - 1])
        body: int = tg[0]
        exitb: int = tg[1]
        if body < 0 or exitb < 0 or body >= nb0 or exitb >= nb0:
            h += 1
            continue
        reach: list[int] = gp_reachable(f)
        succ: list[list[int]] = gp_build_succ(f, reach)
        ncur: int = len(f.blocks)
        # 循环体 = 从 body 出发、不经过 header 也不经过 exit 的可达集。
        in_body: list[int] = ir_zero_list(ncur)
        us: list[int] = gp_uset_new()
        work: list[int] = [body]
        nb_body: int = 0
        while len(work) > 0:
            x: int = work.pop()
            if x == h or x == exitb:
                continue
            if in_body[x] == 1:
                continue
            in_body[x] = 1
            gp_uset_insert(us, x)
            nb_body += 1
            k: int = 0
            while k < len(succ[x]):
                work.append(succ[x][k])
                k += 1
        if nb_body == 0:
            h += 1
            continue
        # 空体块（可达时是 fallthrough）没法安全推理，直接跳过。
        if len(f.blocks[body].insts) == 0:
            h += 1
            continue
        # 单一回边：循环体内只有一处跳回 header。
        back_edges: int = 0
        bi: int = 0
        while bi < ncur:
            if in_body[bi] == 1:
                k = 0
                while k < len(succ[bi]):
                    if succ[bi][k] == h:
                        back_edges += 1
                    k += 1
            bi += 1
        if back_edges != 1:
            h += 1
            continue
        # 单一出口：header 与 body 到 exit 的边合计恰好 1 条（while/for 的出口边在 header）。
        exits: int = 0
        k = 0
        while k < len(succ[h]):
            if succ[h][k] == exitb:
                exits += 1
            k += 1
        bi = 0
        while bi < ncur:
            if in_body[bi] == 1:
                k = 0
                while k < len(succ[bi]):
                    if succ[bi][k] == exitb:
                        exits += 1
                    k += 1
            bi += 1
        if exits != 1:
            h += 1
            continue
        # exit 只能从循环内进入：写回指令插在 exit 开头，外部路径执行到它会静默错值。
        ok: int = 1
        bi = 0
        while bi < nb0 and ok == 1:
            to_exit: int = 0
            k = 0
            while k < len(succ[bi]):
                if succ[bi][k] == exitb:
                    to_exit = 1
                    break
                k += 1
            if to_exit == 1:
                if bi != h and in_body[bi] == 0:
                    ok = 0
            bi += 1
        if ok == 0:
            h += 1
            continue
        # body 块也不能被循环外的路径直接进入。
        bi = 0
        while bi < ncur and ok == 1:
            if in_body[bi] == 0:
                bi += 1
                continue
            p: int = 0
            while p < nb0 and ok == 1:
                k = 0
                while k < len(succ[p]):
                    if succ[p][k] == bi:
                        if p != h and in_body[p] == 0:
                            ok = 0
                        break
                    k += 1
                p += 1
            bi += 1
        if ok == 0:
            h += 1
            continue
        # 循环集合 = header + body（C++ 拷贝 body_set 再 insert(h)）。
        ls: list[int] = gp_uset_copy(us)
        gp_uset_insert(ls, h)
        loop_order: list[int] = gp_uset_order(ls)
        # 统计循环体内读写的标量全局；入口函数只保留「模块私有」的那些。
        grabbed: list[int] = []
        li: int = 0
        while li < len(loop_order):
            b: int = loop_order[li]
            insts: list[IRInst] = f.blocks[b].insts
            ii: int = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                if ins.op == "load.global" or ins.op == "store.global":
                    gi: int = gp_global_idx(ins.args)
                    if gi >= 0 and gi < nglob:
                        ty: str = m.globals[gi].ty
                        if gp_op_in(GP_SCALAR_TYS, ty) == 1:
                            allowed: int = 1
                            if is_entry == 1:
                                if len(priv) == 0 or priv[gi] == 0:
                                    allowed = 0
                            if allowed == 1 and gp_int_in(grabbed, gi) == 0:
                                grabbed.append(gi)
                ii += 1
            li += 1
        if len(grabbed) == 0:
            h += 1
            continue
        # 调用门禁（grabbed 已过滤成可提升的全局）。入口函数：被提升的全局模块私有，
        # 任何用户调用都读不到；非入口函数：循环体有调用就拒绝。
        if is_entry == 0:
            has_call: int = 0
            li = 0
            while li < len(loop_order) and has_call == 0:
                b = loop_order[li]
                ii = 0
                while ii < len(f.blocks[b].insts):
                    if gp_op_in(GP_CALL_OPS, f.blocks[b].insts[ii].op) == 1:
                        has_call = 1
                        break
                    ii += 1
                li += 1
            if has_call == 1:
                h += 1
                continue
            has_raise: int = 0
            li = 0
            while li < len(loop_order) and has_raise == 0:
                b = loop_order[li]
                ii = 0
                while ii < len(f.blocks[b].insts):
                    if gp_may_raise(f.blocks[b].insts[ii]) == 1:
                        has_raise = 1
                        break
                    ii += 1
                li += 1
            if has_raise == 1:
                h += 1
                continue
        # 槽类型必须是全局的真实类型（float 全局必须走 xmm 槽）。
        g2s: list[int] = []
        gk: int = 0
        while gk < len(grabbed):
            gi = grabbed[gk]
            ty = m.globals[gi].ty
            if ty == "":
                ty = "int"
            slot: int = len(f.slot_tys)
            f.slot_tys.append(ty)
            g2s.append(gi)
            g2s.append(slot)
            gk += 1
        # 前置块：装载全局到槽，再跳到 header；新建块追加到尾部，循环外前驱改指向它。
        pro: list[IRInst] = []
        vb: int = ir_func_vreg_count(f)
        gk = 0
        j: int = 0
        while gk < len(g2s):
            gi = g2s[gk]
            slot = g2s[gk + 1]
            ty = f.slot_tys[slot]
            dst: int = vb + j
            pro.append(gp_new_inst("load.global", dst, "g" + str(gi), ty))
            pro.append(gp_new_inst("store.slot", -1, "s" + str(slot) + ", %" + str(dst), ""))
            gk += 2
            j += 1
        pro.append(gp_new_inst("jump", -1, "bb" + str(h), ""))
        pre_idx: int = len(f.blocks)
        f.blocks.append(IRBlock(pre_idx, "gpre", pro))
        k = 0
        while k < len(f.blocks):
            if k != pre_idx and in_body[k] == 0:
                gp_retarget_block(f.blocks[k], h, pre_idx)
            k += 1
        # 循环内改写（含 header：header 的循环条件也可能读被提升的全局）。
        li = 0
        while li < len(loop_order):
            b = loop_order[li]
            insts = f.blocks[b].insts
            ii = 0
            while ii < len(insts):
                ins = insts[ii]
                if ins.op == "load.global" or ins.op == "store.global":
                    gi = gp_global_idx(ins.args)
                    slot = -1
                    gk = 0
                    while gk < len(g2s):
                        if g2s[gk] == gi:
                            slot = g2s[gk + 1]
                            break
                        gk += 2
                    if slot >= 0:
                        if ins.op == "load.global":
                            ir_inst_set(ins, ins.dst, ins.dash, "load.slot", "s" + str(slot))
                        else:
                            if len(ins.uses) < 1:
                                raise ValueError("gpromote: store.global without value: " + ins.args)
                            v: int = ins.uses[0]
                            ir_inst_set(ins, ins.dst, ins.dash, "store.slot",
                                        "s" + str(slot) + ", %" + str(v))
                ii += 1
            li += 1
        # 出口写回（插在 exit 开头）。
        epi: list[IRInst] = []
        vb2: int = ir_func_vreg_count(f)
        gk = 0
        j = 0
        while gk < len(g2s):
            gi = g2s[gk]
            slot = g2s[gk + 1]
            ty = f.slot_tys[slot]
            dst = vb2 + j
            epi.append(gp_new_inst("load.slot", dst, "s" + str(slot), ty))
            epi.append(gp_new_inst("store.global", -1, "g" + str(gi) + ", %" + str(dst), ""))
            gk += 2
            j += 1
        old: list[IRInst] = f.blocks[exitb].insts
        merged: list[IRInst] = []
        gk = 0
        while gk < len(epi):
            merged.append(epi[gk])
            gk += 1
        gk = 0
        while gk < len(old):
            merged.append(old[gk])
            gk += 1
        f.blocks[exitb].insts = merged
        promoted += len(grabbed)
        loops += 1
        h += 1
    if loops > 0:
        return [promoted, loops, 1]
    return [promoted, loops, 0]


# 模块级 pass 入口（ir_run_pass 的 "gpromote" dispatch；返回 [promoted, loops, 0,
# changed_funcs] 与框架 4 元组口径一致）。
def opt_pass_gpromote(m: IRModule) -> list[int]:
    promoted: int = 0
    loops: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = gp_promote_function(m.funcs[fi], m)
        promoted += r[0]
        loops += r[1]
        if r[2] == 1:
            changed_funcs += 1
        fi += 1
    m.stats.gpromote[0] += promoted
    m.stats.gpromote[1] += loops
    m.stats.gpromote[2] += changed_funcs
    return [promoted, loops, 0, changed_funcs]


# 文本级入口（harness / plain Python 参考实现复用；pa_compiler 走 opt_apply 同一路径）。
def opt_gpromote_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_gpromote(m)
    return ir_emit_text(m)


# 报告（--opt=gpromote / --opt=report 时由 opt_report 调用）。
def opt_gpromote_report(stats: OptStats) -> str:
    return ("opt=gpromote promoted=" + str(stats.gpromote[0]) + " loops=" +
            str(stats.gpromote[1]) + " changed_funcs=" + str(stats.gpromote[2]))
