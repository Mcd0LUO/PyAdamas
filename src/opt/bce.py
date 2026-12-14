# ── R47 tier C：BCE 边界检查消除（C++ src/opt/intloop_bce.cpp 的 R22 while-BCE 移植）──
#
# 移植来源：`src/opt/intloop_bce.cpp` 的 `loop_bound_bce_function`（PYADAMAS_WHILE_BCE，
# 默认开）——**while 形态「循环条件即下标上界」BCE**，外加它依赖的两个分析：
# `il_loop_op_safe`（循环体形状不变白名单）与 `shape_inert_functions`（opt/shape_inert.cpp）。
# 论据/判据逐条对应 C++；差异只允许出现在语言层（pa 无 unordered_set/引用，用定长 list；
# 无 global 语句，靠 list 原地改）。C++ 参考语义：
#
#   while head < n:               # 头块 h: %iv=load.slot S; %bd=<bound>; %c=cmp.lt; branch B,X
#       item = pending[head]      # 体入口块 B: index.get base[B][idx=S]
#
# 不变量：S 体外恰一次 store（常量 0、支配 h）；体内每次 store 都是 `load.slot S + 1`；
# bound 的唯一定义在体外、支配 h，且可经至多 4 层槽中转追溯到 `len(load.slot B)`；
# B 体内无 store、无取址；循环体指令全在 il_loop_op_safe 白名单里（形状不变：体内被调
# 函数必须 shape_inert ⇒ B 指向的容器 len 全程不变）；体入口块单前驱 = h 且块内没有对
# IV 槽的 store。⇒ 进体块时 IV ∈ [0, bound) 且非负 ⇒ `index.get base[B][idx=S]` 的下标
# 必在 [0, len) 内，改 unchecked（每轮省「载 len + 无符号比较 + 条件跳」= 3 条）。
#
# 安全优先：任何一条证明缺证据就整循环放弃（保守方向是「少改」，不会误删检查）。
# 检查型下标被改成 unchecked 只发生在能证明安全的循环体内；零次循环不受影响（检查型
# 下标本来就只在体块执行）。
#
# 门控：pa_compiler --opt=bce（或 --opt=all = fold → licm → bce，模拟 C++ 固定 pass 的
# 相对顺序：fold 最早、LICM 早于 BCE）；默认路径（不加 --opt）零调用、产物逐字节不变。
#
# 验证（tools/selfhost_bce_check.py）：
#   A) canonical 368 例：不加 --opt 时 pa IR/asm 与 stage0 -O0 逐字节零回归；
#   B) plain Python 参考实现 == pa 编译版 --opt=bce 的 IR（逐字节，双实现对拍）；
#   C) 与 C++ R22 单 pass 的差分 oracle（-O0 降级 + 仅 loop_bound_bce 的临时 C++ 门控）
#      逐字节相同（验证后还原、不提交 C++）；
#   D) --opt=bce 产物 asm+链接运行 stdout/rc 与未优化一致；
#   E) 二次应用不动点（idempotence）。
#
# 拼接顺序（tools/selfhost_manifest.py）：lower -> ir -> opt -> pc；opt 组内
# opt_fold.py -> opt_licm.py -> opt_bce.py（fold → licm → bce 与 C++ 固定 pass 顺序一致）。

# 统计：[removed, loops, changed_funcs]（pa 无 global 语句，靠 list 原地改；与 opt_fold/
# opt_licm 的 STATS 同约定）。opt_pass_bce 每调用一次累加一次。
BCE_STATS: list[int] = [0, 0, 0]

# 循环体指令白名单（C++ il_loop_op_safe 的 case 全集；不在表里 = 整个循环放弃）。
# 注意：index.set 在 C++ 白名单里（R22 原有判据，逐条照搬）；field.get/field.set、
# call.* / vcall 均不在。
BCE_LOOP_SAFE_OPS: list[str] = [
    "const.int", "const.float", "const.str", "const.none", "const.big",
    "func.addr", "mov", "load.slot", "store.slot", "load.global", "len",
    "index.get", "index.get.unchecked", "index.set", "index.set.unchecked",
    "jump", "branch",
]

# 可能算纯标量的运行时函数（C++ il_rtfn_pure_scalar 白名单；**不含 rc_dec/rc_cleanup**
# —— 它们可能跑析构/生成器 finally，C++ 同样不放行）。
BCE_RT_PURE: list[str] = [
    "pa_math_sqrt", "pa_math_sin", "pa_math_cos", "pa_math_tan",
    "pa_math_asin", "pa_math_acos", "pa_math_atan", "pa_math_atan2",
    "pa_math_exp", "pa_math_log", "pa_math_log2", "pa_math_log10",
    "pa_math_pow", "pa_math_fabs", "pa_math_floor", "pa_math_ceil",
    "pa_math_trunc", "pa_math_fmod", "pa_math_hypot", "pa_math_copysign",
    "pa_rc_inc", "pa_rc_temp", "pa_rc_temp_take", "pa_rc_mark",
]

# 会改容器形状（长度/元素种类）的运行时调用（C++ shape_inert 的 list_mutating_rt 表，
# 符号名取 src/ir/rtfn.def + call_inst.cpp 的 str 变体）。出现即函数非 shape_inert。
BCE_RT_MUTATING: list[str] = [
    "pa_list_append", "pa_list_set", "pa_list_set_str", "pa_list_set_len",
    "pa_list_prep", "pa_list_insert", "pa_list_del_index",
    "pa_list_slice_assign", "pa_list_slice_del", "pa_list_extend",
    "pa_list_inplace_repeat", "pa_list_fill", "pa_list_reverse",
    "pa_list_sort", "pa_dict_set", "pa_dict_set_str", "pa_dict_remove",
    "pa_dict_clear", "pa_dict_update", "pa_dict_bump", "pa_dict_bump_str",
    "pa_dict_set_default_factory", "pa_dict_pop", "pa_dict_popitem",
    "pa_dict_pop_last", "pa_set_intersect_update",
    "pa_set_difference_update", "pa_set_symdiff_update",
]

# 不返回的运行时调用（C++ is_terminator 的 CallRt 分支；与 selfhost/lower_base.py 的
# is_noreturn_rt 同一清单）。CFG 里这类块不能按布局补 fallthrough。
BCE_NORETURN_RT: list[str] = [
    "pa_raise", "pa_raise_value", "pa_raise_value_from", "pa_raise_instance",
    "pa_reraise", "pa_exc_reraise", "pa_eh_raise", "pa_eh_raise_value_from",
    "pa_eh_reraise", "pa_eh_rethrow",
]

# 非堆类型名（C++ ty_kind_traits.heap == false 的 display 名；Optional 递归判子类）。
# 其余类型名（list/dict/tuple/str/bytes/big/类实例/func/generator/... 以及未识别的别名）
# 一律按堆 —— 错判方向必须是「少认 inert 函数」（保守），不能把堆当非堆。
BCE_NONHEAP_NAMES: list[str] = [
    "unknown", "None", "bool", "int", "i8", "i16", "i32", "u8", "u16",
    "u32", "u64", "float", "method", "ptr", "dylib", "Template",
]


# 类型判定：C++ TyKind::Int（**只认 int**；bool/定宽整数是别的 kind）
def bce_ty_int(t: str) -> int:
    if t == "int":
        return 1
    return 0


# 类型判定：C++ TyKind::List | Tuple（Optional/Union 是别的 kind，不能按前缀误收）
def bce_ty_list_or_tuple(t: str) -> int:
    if ir_find_sub(t, " | ") >= 0:
        return 0
    if t == "list" or t == "tuple":
        return 1
    if len(t) >= 5 and t[0] == "l" and t[:5] == "list[":
        return 1
    if len(t) >= 6 and t[0] == "t" and t[:6] == "tuple[":
        return 1
    return 0


# 堆判定（C++ ir_is_heap 的 pa 面）：Optional 递归判 sub[0]（canonical 文本 = "X | None"）；
# 非堆白名单之外一律按堆。空串 = C++ 的 null TypePtr（非堆）。
def bce_ty_heap(t: str) -> int:
    if t == "":
        return 0
    p: int = ir_find_sub(t, " | ")
    if p >= 0:
        return bce_ty_heap(t[:p])
    if ir_op_in(BCE_NONHEAP_NAMES, t) == 1:
        return 0
    return 1


# 从 "call.rt <name>(...)" 的 args 取运行时符号名（args 形如 "pa_rc_inc(%6)"）。
def bce_rt_name(ins: IRInst) -> str:
    p: int = ir_find_char(ins.args, "(", 0)
    if p < 0:
        return ins.args
    return ir_strip(ins.args[:p])


# 从 "call.direct fN(...)" 的 args 取被调函数下标（C++ Inst::idx）。
def bce_direct_idx(ins: IRInst) -> int:
    a: str = ins.args
    if len(a) < 2 or a[0] != "f":
        return -1
    p: int = ir_find_char(a, "(", 1)
    if p < 0:
        return -1
    if p <= 1:
        return -1
    return ir_parse_int_text(a[1:p], "bce direct callee")


# 从 load.slot/store.slot/slot.addr 的 args 取槽下标（"sN" 或 "sN, %v"）。
def bce_slot_index(ins: IRInst) -> int:
    s: str = ins.args
    c: int = ir_find_char(s, ",", 0)
    if c >= 0:
        s = s[:c]
    s = ir_strip(s)
    if len(s) < 2 or s[0] != "s":
        raise ValueError("opt_bce: bad slot arg: " + ins.args)
    return ir_parse_int_text(s[1:], "bce slot index")


# 单条指令是否终止块（C++ is_terminator 的 pa 子集：jump/branch/return + noreturn call.rt）。
def bce_terminator(ins: IRInst) -> int:
    if ins.op == "jump" or ins.op == "branch" or ins.op == "return":
        return 1
    if ins.op == "call.rt":
        nm: str = bce_rt_name(ins)
        if ir_op_in(BCE_NORETURN_RT, nm) == 1:
            return 1
    return 0


# CFG（C++ il_build_cfg 逐条对应）：空块 = fallthrough；jump/branch 用目标；终止块无后继
# （return 与 noreturn call.rt 都算终止，**不能**再按布局补边）；其余非终止指令 fallthrough。
# 返回 (succ, pred, reach)。
def bce_cfg(f: IRFunc) -> tuple[list[list[int]], list[list[int]], list[int]]:
    nb: int = len(f.blocks)
    succ: list[list[int]] = []
    pred: list[list[int]] = []
    b: int = 0
    while b < nb:
        succ.append([])
        pred.append([])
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
                tg: list[int] = ir_inst_bb_targets(last)
                if tg[0] >= 0 and tg[0] < nb:
                    succ[b].append(tg[0])
            elif last.op == "branch":
                tg = ir_inst_bb_targets(last)
                k: int = 0
                while k < len(tg):
                    if tg[k] >= 0 and tg[k] < nb:
                        succ[b].append(tg[k])
                    k += 1
            elif bce_terminator(last) == 0:
                if b + 1 < nb:
                    succ[b].append(b + 1)
        b += 1
    b = 0
    while b < nb:
        k = 0
        while k < len(succ[b]):
            pred[succ[b][k]].append(b)
            k += 1
        b += 1
    reach: list[int] = ir_zero_list(nb)
    if nb > 0:
        reach[0] = 1
        work: list[int] = [0]
        while len(work) > 0:
            x: int = work.pop()
            k = 0
            while k < len(succ[x]):
                t: int = succ[x][k]
                if reach[t] == 0:
                    reach[t] = 1
                    work.append(t)
                k += 1
    return (succ, pred, reach)


# 支配集（C++ il_compute_dom 逐条对应，0/1 位矩阵）：dom[b][d]=1 ⇔ d 支配 b；
# 不可达块保持全 1（C++ 同：它们不参与任何候选判定）；块 0 = {0}；迭代求交到不动点。
def bce_dom(pred: list[list[int]], reach: list[int],
            nb: int) -> list[list[int]]:
    dom: list[list[int]] = []
    b: int = 0
    while b < nb:
        w: list[int] = []
        k: int = 0
        if reach[b] == 1:
            while k < nb:
                w.append(1)
                k += 1
        else:
            while k < nb:
                w.append(0)
                k += 1
        dom.append(w)
        b += 1
    if nb == 0:
        return dom
    w0: list[int] = ir_zero_list(nb)
    w0[0] = 1
    dom[0] = w0
    changed: int = 1
    while changed == 1:
        changed = 0
        b = 1
        while b < nb:
            if reach[b] == 1:
                nd: list[int] = []
                k = 0
                while k < nb:
                    nd.append(1)
                    k += 1
                first: int = 1
                pi: int = 0
                while pi < len(pred[b]):
                    p: int = pred[b][pi]
                    if reach[p] == 1:
                        if first == 1:
                            nd = bce_clone_ints(dom[p])
                            first = 0
                        else:
                            k = 0
                            while k < nb:
                                nd[k] = nd[k] & dom[p][k]
                                k += 1
                    pi += 1
                nd[b] = 1
                if bce_lists_eq(nd, dom[b]) == 0:
                    dom[b] = nd
                    changed = 1
            b += 1
    return dom


# vreg 类型表（C++ fn.vreg_ty 的 pa 重建；canonical IR 每条 def 都带 ; typ 注解）。
def bce_vreg_tys(f: IRFunc) -> list[str]:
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


# 取单定义 vreg 的定义指令（C++ dv_single_def 的 pa 面；非单定义返回空指令）。
def bce_def_ins(f: IRFunc, def_blk: list[int], def_pos: list[int],
                ndefs: list[int], nv: int, v: int) -> IRInst:
    e: IRInst = IRInst()
    if v < 0 or v >= nv or ndefs[v] != 1:
        return e
    b: int = def_blk[v]
    p: int = def_pos[v]
    if b < 0 or b >= len(f.blocks):
        return e
    if p < 0 or p >= len(f.blocks[b].insts):
        return e
    return f.blocks[b].insts[p]


# r 是否单定义且定义为 `load.slot <slot>`（C++ is_slot_load）。
def bce_is_slot_load(f: IRFunc, def_blk: list[int], def_pos: list[int],
                     ndefs: list[int], nv: int, r: int, slot: int) -> int:
    if r < 0 or r >= nv or ndefs[r] != 1:
        return 0
    d: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, r)
    if d.op != "load.slot":
        return 0
    if bce_slot_index(d) != slot:
        return 0
    return 1


# r 是否单定义且定义为 `const.int <val>`（C++ is_const）。
def bce_is_const(f: IRFunc, def_blk: list[int], def_pos: list[int],
                 ndefs: list[int], nv: int, r: int, val: int) -> int:
    if r < 0 or r >= nv or ndefs[r] != 1:
        return 0
    d: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, r)
    if d.op != "const.int":
        return 0
    if ir_parse_int_text(d.args, "bce const.int") != val:
        return 0
    return 1


# 单条指令是否在循环体形状不变白名单里（C++ il_loop_op_safe 逐 case 对应）。
# 被调函数必须 shape_inert：入口证明的 len/kind 才在整个循环中持续成立。
def bce_loop_op_safe(ins: IRInst, shape_inert: list[int], nf: int) -> int:
    op: str = ins.op
    if ir_op_in(BCE_LOOP_SAFE_OPS, op) == 1:
        return 1
    if op == "call.direct":
        idx: int = bce_direct_idx(ins)
        if idx < 0 or idx >= nf:
            return 0
        return shape_inert[idx]
    if op == "call.rt":
        if ir_op_in(BCE_RT_PURE, bce_rt_name(ins)) == 1:
            return 1
        return 0
    # C++ case Bin/Un/Cmp/Convert：结果类型必须是 int/float/bool
    is_arith: int = 0
    if len(op) >= 4 and op[:4] == "bin.":
        is_arith = 1
    if len(op) >= 3 and op[:3] == "un.":
        is_arith = 1
    if len(op) >= 4 and op[:4] == "cmp.":
        is_arith = 1
    if op == "convert":
        is_arith = 1
    if is_arith == 1:
        if ins.typ == "int" or ins.typ == "float" or ins.typ == "bool":
            return 1
        return 0
    return 0


# 单条指令是否破坏「容器形状不变」（C++ shape_inert.cpp 的 bad 判据逐条对应）。
# 只认 canonical IR 有的 op：call.rt / call.direct / vcall / store.global / index.set。
def bce_shape_inert_inst(ins: IRInst, vt: list[str], inert: list[int],
                         nf: int) -> int:
    op: str = ins.op
    if op == "call.rt":
        if ir_op_in(BCE_RT_MUTATING, bce_rt_name(ins)) == 1:
            return 1
        return 0
    if op == "call.direct":
        idx: int = bce_direct_idx(ins)
        if idx >= 0 and idx < nf and inert[idx] == 1:
            return 0
        return 1
    if op == "vcall" or op == "vcall.static" or op == "super.vcall":
        return 1
    if op == "store.global":
        return 1
    if op == "index.set" or op == "index.set.unchecked":
        # R49 修正：C++ shape_inert.cpp 读的是 `in.c`（**写入值**），canonical IR 里
        # `index.set %base[%idx] = %value` 的 uses 顺序是 [base, idx, value]，所以是
        # uses[2] 而非 uses[0]。R47 误用 uses[0]（基址恒为堆 list ⇒ 把带 index.set 的
        # 函数全判成非 inert），会让 ILV/BCE 的「形状不变直接调用」判据过度保守
        # （nqueens 的 place_1 因此不命中 ILV）。修正后与 C++ 逐条一致。
        if len(ins.uses) < 3:
            return 1
        c: int = ins.uses[2]
        ct: str = ""
        if c >= 0 and c < len(vt):
            ct = vt[c]
        if ct == "" or ct == "unknown":
            return 1
        return bce_ty_heap(ct)
    return 0


# 容器形状惰性函数标记（C++ shape_inert_functions 的 pa 版）：不含任何改列表长度/
# 元素种类的操作、也不调用非惰性直接函数的函数 = inert。递归按最小不动点（自递归边
# 不算违例：一开始标 1，若函数体内出现对非惰性 callee 的直接调用才降到 0，迭代收敛）。
def bce_shape_inert(m: IRModule) -> list[int]:
    nf: int = len(m.funcs)
    inert: list[int] = []
    i: int = 0
    while i < nf:
        inert.append(1)
        i += 1
    changed: int = 1
    while changed == 1:
        changed = 0
        fi: int = 0
        while fi < nf:
            if inert[fi] == 1:
                f: IRFunc = m.funcs[fi]
                vt: list[str] = bce_vreg_tys(f)
                bad: int = 0
                bi: int = 0
                while bi < len(f.blocks) and bad == 0:
                    insts: list[IRInst] = f.blocks[bi].insts
                    ii: int = 0
                    while ii < len(insts):
                        if bce_shape_inert_inst(insts[ii], vt, inert, nf) == 1:
                            bad = 1
                            break
                        ii += 1
                    bi += 1
                if bad == 1:
                    inert[fi] = 0
                    changed = 1
            fi += 1
    return inert


# 单函数 R22 while-BCE（C++ loop_bound_bce_function 逐条对应）。
# 返回 [changed, removed, loops]：removed = index.get → index.get.unchecked 的条数，
# loops = 命中的候选循环数。任何一条证明缺证据就放弃该循环（保守方向 = 少改）。
def bce_candidate(f: IRFunc) -> int:
    # Bounds elimination needs both a supported header and a checked load.
    # Keep the full proof below: these are necessary, not sufficient.
    if len(f.blocks) < 3:
        return 0
    header: int = 0
    load: int = 0
    for block in f.blocks:
        insts: list[IRInst] = block.insts
        n: int = len(insts)
        if n >= 3 and insts[n-1].op == "branch" and insts[n-2].op == "cmp.lt":
            header = 1
        for ins in insts:
            if ins.op == "eh.begin" or ins.op == "eh.end" or ins.op == "eh.landing.pad":
                return 0
            if ins.op == "index.get" and len(ins.uses) >= 2:
                load = 1
    return header * load


def bce_loop_bound_function(f: IRFunc, shape_inert: list[int]) -> list[int]:
    nb: int = len(f.blocks)
    cfg: tuple[list[list[int]], list[list[int]], list[int]] = bce_cfg(f)
    pred: list[list[int]] = cfg[1]
    reach: list[int] = cfg[2]
    dom: list[list[int]] = bce_dom(pred, reach, nb)
    nv: int = ir_func_vreg_count(f)
    ns: int = len(f.slot_tys)
    nf: int = len(shape_inert)
    vt: list[str] = bce_vreg_tys(f)
    def_blk: list[int] = ir_minus_list(nv)
    def_pos: list[int] = ir_minus_list(nv)
    ndefs: list[int] = ir_zero_list(nv)
    slot_addr: list[int] = ir_zero_list(ns)
    b: int = 0
    while b < nb:
        insts = f.blocks[b].insts
        k: int = 0
        while k < len(insts):
            ins: IRInst = insts[k]
            if ins.dst >= 0 and ins.dst < nv:
                ndefs[ins.dst] += 1
                def_blk[ins.dst] = b
                def_pos[ins.dst] = k
            if ins.op == "slot.addr":
                s: int = bce_slot_index(ins)
                if s >= 0 and s < ns:
                    slot_addr[s] = 1
            k += 1
        b += 1
    any_changed: int = 0
    removed: int = 0
    loops: int = 0
    h: int = 0
    while h < nb:
        hi: list[IRInst] = f.blocks[h].insts
        if len(hi) < 3:
            h += 1
            continue
        br: IRInst = hi[len(hi) - 1]
        if br.op != "branch" or len(br.uses) < 1:
            h += 1
            continue
        cmp: IRInst = hi[len(hi) - 2]
        if cmp.op != "cmp.lt" or cmp.dst != br.uses[0] or len(cmp.uses) < 2:
            h += 1
            continue
        # 头块形状：load.slot IV; cmp.lt IV, bound; branch（成立进体块）。
        iv_load_pos: int = -1
        bound_v: int = -1
        k = 0
        while k + 2 < len(hi):
            if hi[k].op == "load.slot" and hi[k].dst >= 0:
                if hi[k].dst == cmp.uses[0]:
                    iv_load_pos = k
                    bound_v = cmp.uses[1]
                    break
                if hi[k].dst == cmp.uses[1]:
                    iv_load_pos = k
                    bound_v = cmp.uses[0]
                    break
            k += 1
        if iv_load_pos < 0 or bound_v < 0:
            h += 1
            continue
        iv_slot: int = bce_slot_index(hi[iv_load_pos])
        if iv_slot < 0 or iv_slot >= ns:
            h += 1
            continue
        if bce_ty_int(f.slot_tys[iv_slot]) == 0:
            h += 1
            continue
        # 回边：pred n→h 且 h 支配 n（C++ dom[n][h]）。
        back: int = -1
        pi: int = 0
        while pi < len(pred[h]):
            n: int = pred[h][pi]
            if n >= 0 and n < nb and dom[n][h] == 1:
                back = n
                break
            pi += 1
        if back < 0:
            h += 1
            continue
        in_loop: list[int] = ir_zero_list(nb)
        in_loop[h] = 1
        in_loop[back] = 1
        work: list[int] = [back]
        while len(work) > 0:
            x: int = work.pop()
            pj: int = 0
            while pj < len(pred[x]):
                p: int = pred[x][pj]
                if p >= 0 and p < nb and in_loop[p] == 0:
                    in_loop[p] = 1
                    work.append(p)
                pj += 1
        tb: list[int] = ir_inst_bb_targets(br)
        entry: int = tb[0]
        if entry < 0 or entry >= nb or entry == h or in_loop[entry] == 0:
            h += 1
            continue
        if len(pred[entry]) != 1 or pred[entry][0] != h:
            h += 1
            continue
        # 槽写统计（体内 / 体外；体外多写时按布局取最后一次）。
        stores_loop: list[int] = ir_zero_list(ns)
        stores_out: list[int] = ir_zero_list(ns)
        store_out_block: list[int] = ir_minus_list(ns)
        store_out_val: list[int] = ir_minus_list(ns)
        b = 0
        while b < nb:
            insts = f.blocks[b].insts
            k = 0
            while k < len(insts):
                ins = insts[k]
                if ins.op == "store.slot":
                    si: int = bce_slot_index(ins)
                    if si >= 0 and si < ns:
                        if in_loop[b] == 1:
                            stores_loop[si] += 1
                        else:
                            stores_out[si] += 1
                            store_out_block[si] = b
                            if len(ins.uses) >= 1:
                                store_out_val[si] = ins.uses[0]
                k += 1
            b += 1
        if slot_addr[iv_slot] == 1 or stores_loop[iv_slot] < 1:
            h += 1
            continue
        if stores_out[iv_slot] != 1:
            h += 1
            continue
        if dom[h][store_out_block[iv_slot]] != 1:
            h += 1
            continue
        ov: int = store_out_val[iv_slot]
        if ov < 0 or ov >= nv or ndefs[ov] != 1:
            h += 1
            continue
        od: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, ov)
        if od.op != "const.int":
            h += 1
            continue
        if ir_parse_int_text(od.args, "bce iv init") != 0:
            h += 1
            continue
        # IV 槽：体外一次常量 0、体内每次 store 都是 `load.slot IV + 1`。
        iv_ok: int = 1
        b = 0
        while b < nb and iv_ok == 1:
            if in_loop[b] == 1:
                insts = f.blocks[b].insts
                k = 0
                while k < len(insts):
                    ins = insts[k]
                    if ins.op == "store.slot" and bce_slot_index(ins) == iv_slot:
                        if len(ins.uses) < 1:
                            iv_ok = 0
                            break
                        v: int = ins.uses[0]
                        if v < 0 or v >= nv or ndefs[v] != 1:
                            iv_ok = 0
                            break
                        d: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, v)
                        if d.op != "bin.add" or len(d.uses) < 2:
                            iv_ok = 0
                            break
                        ok2: int = 0
                        if bce_is_slot_load(f, def_blk, def_pos, ndefs, nv, d.uses[0], iv_slot) == 1:
                            if bce_is_const(f, def_blk, def_pos, ndefs, nv, d.uses[1], 1) == 1:
                                ok2 = 1
                        if bce_is_const(f, def_blk, def_pos, ndefs, nv, d.uses[0], 1) == 1:
                            if bce_is_slot_load(f, def_blk, def_pos, ndefs, nv, d.uses[1], iv_slot) == 1:
                                ok2 = 1
                        if ok2 == 0:
                            iv_ok = 0
                            break
                    k += 1
            b += 1
        if iv_ok == 0:
            h += 1
            continue
        # 上界：唯一定义在体外、支配头块。
        if bound_v < 0 or bound_v >= nv or ndefs[bound_v] != 1:
            h += 1
            continue
        bd_blk: int = def_blk[bound_v]
        if bd_blk < 0 or bd_blk >= nb or in_loop[bd_blk] == 1:
            h += 1
            continue
        if dom[h][bd_blk] != 1:
            h += 1
            continue
        # bound 可经至多 4 层槽中转追溯到 len(load.slot B)（C++ trace_len 迭代版）。
        base_slot: int = -1
        trace_ok: int = 0
        cur: int = bound_v
        depth: int = 0
        while depth <= 4:
            if cur < 0 or cur >= nv or ndefs[cur] != 1:
                break
            d2: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, cur)
            if d2.op == "len":
                if len(d2.uses) < 1:
                    break
                lbv: int = d2.uses[0]
                if lbv < 0 or lbv >= nv or ndefs[lbv] != 1:
                    break
                lb: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, lbv)
                if lb.op != "load.slot":
                    break
                bs: int = bce_slot_index(lb)
                if bs < 0 or bs >= ns:
                    break
                if slot_addr[bs] == 1 or stores_loop[bs] != 0:
                    break
                base_slot = bs
                trace_ok = 1
                break
            if d2.op == "load.slot":
                ts: int = bce_slot_index(d2)
                if ts < 0 or ts >= ns or ts == iv_slot:
                    break
                if slot_addr[ts] == 1 or stores_loop[ts] != 0:
                    break
                if stores_out[ts] != 1:
                    break
                if dom[h][store_out_block[ts]] != 1:
                    break
                cur = store_out_val[ts]
                depth += 1
                continue
            break
        if trace_ok == 0 or base_slot < 0:
            h += 1
            continue
        # 循环体指令白名单（形状不变）。
        safe: int = 1
        b = 0
        while b < nb and safe == 1:
            if in_loop[b] == 1:
                insts = f.blocks[b].insts
                k = 0
                while k < len(insts):
                    if bce_loop_op_safe(insts[k], shape_inert, nf) == 0:
                        safe = 0
                        break
                    k += 1
            b += 1
        if safe == 0:
            h += 1
            continue
        # 体入口块内不能有 IV 槽 store（进入体块时 IV 值必须还是头块比较用的那个）。
        ei: list[IRInst] = f.blocks[entry].insts
        k = 0
        while k < len(ei):
            ins = ei[k]
            if ins.op == "store.slot" and bce_slot_index(ins) == iv_slot:
                safe = 0
                break
            k += 1
        if safe == 0:
            h += 1
            continue
        # 体入口块里的 index.get base[B][idx=IV] → unchecked。
        changed_here: int = 0
        e2: list[IRInst] = f.blocks[entry].insts
        k = 0
        while k < len(e2):
            ins = e2[k]
            if ins.op == "index.get" and len(ins.uses) >= 2:
                base_v: int = ins.uses[0]
                idx_v: int = ins.uses[1]
                ok3: int = 0
                if base_v >= 0 and base_v < nv and idx_v >= 0 and idx_v < nv:
                    if bce_ty_list_or_tuple(vt[base_v]) == 1:
                        if ins.typ != "" and ins.typ != "unknown":
                            if bce_is_slot_load(f, def_blk, def_pos, ndefs, nv, base_v, base_slot) == 1:
                                if bce_is_slot_load(f, def_blk, def_pos, ndefs, nv, idx_v, iv_slot) == 1:
                                    ok3 = 1
                if ok3 == 1:
                    ir_inst_set(ins, ins.dst, ins.dash, "index.get.unchecked", ins.args)
                    changed_here += 1
                    removed += 1
            k += 1
        if changed_here > 0:
            any_changed = 1
            loops += 1
        h += 1
    res: list[int] = [any_changed, removed, loops]
    return res


# 模块级 pass 入口（ir_run_pass 的 "bce" dispatch；返回 4 元组口径与框架一致：
# [removed, loops, 0, changed_funcs]）。
def opt_pass_bce(m: IRModule) -> list[int]:
    eligible: list[int] = []
    for fn in m.funcs:
        eligible.append(bce_candidate(fn))
    if 1 not in eligible:
        return [0, 0, 0, 0]
    shape_inert: list[int] = bce_shape_inert(m)
    removed: int = 0
    loops: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        if eligible[fi] == 0:
            fi += 1
            continue
        r: list[int] = bce_loop_bound_function(m.funcs[fi], shape_inert)
        if r[0] == 1:
            changed_funcs += 1
        removed += r[1]
        loops += r[2]
        fi += 1
    BCE_STATS[0] += removed
    BCE_STATS[1] += loops
    BCE_STATS[2] += changed_funcs
    res: list[int] = [removed, loops, 0, changed_funcs]
    return res


# 模块级入口（文本 -> 文本）：解析 -> 跑 pass -> 发射。供 harness/plain Python 参考
# 实现复用；pa_compiler 走 opt_apply（同一路径）。
def opt_bce_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_bce(m)
    return ir_emit_text(m)


# 报告（--opt=bce 时由 opt_report 调用）。
def opt_bce_report() -> str:
    return ("opt=bce removed=" + str(BCE_STATS[0]) + " loops=" + str(BCE_STATS[1]) +
            " changed_funcs=" + str(BCE_STATS[2]))


# 内部小工具（ir_model 未导出；只本文件用）。
def bce_clone_ints(src: list[int]) -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < len(src):
        out.append(src[i])
        i += 1
    return out


def bce_lists_eq(a: list[int], b: list[int]) -> int:
    if len(a) != len(b):
        return 0
    i: int = 0
    while i < len(a):
        if a[i] != b[i]:
            return 0
        i += 1
    return 1
