# ── R59 M2：跨块公共子表达式消除（C++ src/opt/cse.cpp 的 pa 端移植）──
#
# 移植来源：`src/opt/cse.cpp` 的 `cse_function`（PASS-ORDER 槽 #20 cse#1，**默认开**；
# #22 cse#2 同函数、由 LOOP_OPT&4 门控，pa 侧只需本函数 + 槽门控）。
#
# **问题**：Python 的条件循环会被降成「条件块 + 体块」：
#
#     while i < n and zr * zr + zi * zi <= 4.0:
#         ...
#
# 条件块算出 zr*zr / zi*zi，体块里又原样算一遍。本遍用前向「可用表达式」数据流把
# 这类冗余合并掉：体块直接复用条件块算出的 vreg。
#
# **表达式键**（C++ make_key 逐项对应）：
#   * 局部槽的当前值编码成 Slot(s) —— 同一槽的两次装载因此能对上号；
#   * 常量按值编码（const.int 的 i64 / const.float 的位模式），不同常量 vreg 也能对上；
#   * 其余操作数用 vreg 编号；交换律算子按操作数排序规范化。
#
# **杀状**：store.slot s 会杀掉所有依赖 s 的表达式；依赖集合来自操作数 vreg 的传递
# 闭包。块入口状态 = 所有前驱出口状态的交集（同名键必须指向同一个 vreg），这同时
# 保证了替换值在每条路径上都定义过。
#
# **保守约定**（C++ 注释）：
#   * 只删除「所有使用都在本块内」的重复指令，避免把跨块使用者的定义搬走；
#   * vreg 有多个定义（生成器续跑等）不参与；
#   * 函数里取过槽地址时整函数跳过 —— 间接写可能改槽，分析会失效；
#   * 含异常处理 / 生成器的函数整函数跳过（0.951 Bug A：landing pad 没有前驱边，
#     合并会破坏支配性；pa 文本口径 = has_handlers / eh.* 标记）。
#
# **C++ 与文本 IR 的字段对应**（本文件采用的口径，均不改变判据）：
#   * `Inst::a/b/c` + `args` = 文本里 args 的全部 `%N`（按出现序）；rename 直接重写
#     文本里的全部 `%N`（等价于 C++ 写回 a/b/c/args 四个字段，jump/branch 目标 bbN
#     不受影响）；
#   * `in.ty`（结果类型）= def 指令的 `; <typ>` 注解；`fn.vreg_ty.size()` =
#     `ir_func_vreg_count(f)`（含 lower 交接的幽灵 vreg 尺寸）。CSE 只用 vreg 的**定义
#     形态**（load.slot/const）与结果类型注解，不读 vreg_ty，故幽灵 vreg 对编号无影响；
#   * `ConstFloat` 的位模式只用于「同一个常量」的判等/排序：canonical IR 文本是
#     std::format 的最短往返十进制，同一个 double 只有一种文本、不同 double 文本必不同，
#     所以用「const.float 文本池 id」编码与 C++ 的 memcpy 位模式判等逐条等价
#     （排序只要求是全序，位模式序与文本 id 序都满足交换律规范化）。
#
# **C++ 数据流的不动点细节逐行保留**：
#   * 后继只认块终止指令的 Jump/Branch（Return/空块/其它终止不补 fallthrough 边），
#     与 cse.cpp 的 succ/pred 构建完全一致；
#   * 入口块恒用空状态；worklist 为 FIFO；block 0 再被 push 时直接跳过；
#   * 入口状态 = 已 ready 前驱出口的交集（未 ready 前驱先不算）；`same_state` 只比
#     键+vreg（**不比 deps**），状态按 Key 全序存放（std::map 迭代序的等价物）；
#   * 块处理时 rename 链在数据流阶段也建立（transform=0 时不删指令但后续指令的操作数
#     已按 rename 链改写后再做 key），因此数据流与最终变换对同一块的决策完全相同。
#
# 统计：[deleted_insts, changed_funcs]（pa 无全局语句，list 原地累加；与 opt_fold/
# opt_gpromote 的 STATS 同约定）。opt_pass_cse 每调用一次累加一次。
#
# 门控：cse#1 默认开（--opt=pipe 槽 #20 与 --opt=cse 单 pass 均可跑）；默认路径
# （不加 --opt）零调用、产物逐字节不变。cse#2 只在 LOOP_OPT&4 时由 C++ 再跑一次，
# pa 侧不放进默认 pipe（PIPE_PA #22 留空），与 C++ 默认 loop_opt=0 的产物对齐。
#
# 拼接顺序（tools/selfhost_manifest.py 的 opt 组）：放在 opt_gpromote.py 之后、
# opt_pipe.py 之前；依赖 ir_model.py 的框架 API 与 ir_optmeta.py 的 ir_func_has_handlers。
#
# 待 oracle 验证（纯推理无法自证，lead 批次末统一跑）：
#   a) 本 pass 与 C++ cse#1 单 pass 的 IR 逐字节（同输入同输出 = M2 判据）；
#   b) canonical 语料上的 changed 函数数/删除指令数（收益面）；
#   c) 有 EH/生成器/取槽地址函数的整函数跳过口径（has_handlers 文本启发式 vs lower 交接）；
#   d) store.slot 杀状后的交集行为（循环体内写局部槽的形态）。

CSE_STATS: list[int] = [0, 0]

# C++ cse_candidate 的候选 op 全集（键 op 枚举的文本等价物；只有候选指令才会进 make_key，
# 漏一个会 fail-closed 而不是静默错值）。
CSE_OPS: list[str] = [
    "bin.add", "bin.sub", "bin.mul", "bin.div", "bin.and", "bin.or", "bin.xor",
    "bin.shl", "bin.shr", "un.neg", "un.pos", "un.bitnot", "un.not", "convert",
]

# C++ bin_commutative：Add/Mul/BitAnd/BitOr/BitXor 按键前按操作数排序规范化。
CSE_BIN_COMMUTATIVE: list[str] = ["bin.add", "bin.mul", "bin.and", "bin.or", "bin.xor"]

# C++ cse_candidate 的 Bin 分支白名单（Div 另判 float；FloorDiv/Mod/Pow 不安全合并）。
CSE_BIN_SAFE: list[str] = [
    "bin.add", "bin.sub", "bin.mul", "bin.and", "bin.or", "bin.xor",
    "bin.shl", "bin.shr",
]

# C++ heap_like 的非堆类型文本面（TyKind 里 heap=false 的标量/未知类；不在表里的一律
# 按堆处理 = 与 C++ heap_like 的「null/堆 kind 都拒绝」同向保守）。bin/un/convert 的
# 结果类型只可能是这些 + str/big，故白名单足够且与 C++ 等价。
CSE_NONHEAP_TYS: list[str] = [
    "int", "float", "bool", "u64", "i8", "i16", "i32", "i64",
    "u8", "u16", "u32", "unknown", "none", "None", "ptr",
]

# 函数级分析表（每函数 reset；pa 无 global 关键字，module 级 list 原地清空/追加）。
CSE_NDEFS: list[int] = []      # vreg -> 定义条数（C++ cx.ndefs）
CSE_DEFOP: list[str] = []      # vreg 最后一条定义指令的 op（C++ DefInfo.op）
CSE_DEFIDX: list[int] = []     # load.slot 的槽号（C++ DefInfo.idx；其它 -1）
CSE_DEFIMM: list[int] = []     # const.int 的 i64 值（C++ DefInfo.imm）
CSE_DEFTX: list[str] = []      # const.float 的 canonical 文本（位模式判等的文本等价物）
CSE_DEFA: list[int] = []       # 定义指令的操作数 a/b/c（C++ DefInfo.a/b/c；-1 = 无）
CSE_DEFB: list[int] = []
CSE_DEFC: list[int] = []
CSE_FUB: list[int] = []        # vreg 首次被读的块号（C++ first_use_block）
CSE_MU: list[int] = []         # vreg 在多个块被读（C++ multi_use）
CSE_DEPALL: list[int] = []     # vreg 的槽依赖「算不清」（C++ Deps.all）
CSE_DEPSL: list[list[int]] = []  # vreg 的槽依赖集合（sorted+uniq）
CSE_DEPDONE: list[int] = []    # 记忆化完成（C++ dep_done）
CSE_DEPBUSY: list[int] = []    # 递归进行中（C++ dep_busy；环保护）

# const.float 文本池（编码 -> 池 id；0 号恒为空串，非 float 操作数 tx 位填 0）。
CSE_FTXT: list[str] = [""]


# 表成员判定（与 ir_op_in 同口径的自包含拷贝，避免 opt 组内跨文件依赖顺序）。
def cse_op_in(table: list[str], x: str) -> int:
    i: int = 0
    while i < len(table):
        if table[i] == x:
            return 1
        i += 1
    return 0


# 候选 op -> 键内 op 编号（CSE_OPS 下标；不在表里说明 cse_candidate 与键表漂移 -> fail-closed）。
def cse_op_id(op: str) -> int:
    i: int = 0
    while i < len(CSE_OPS):
        if CSE_OPS[i] == op:
            return i
        i += 1
    raise ValueError("cse: candidate op missing from key table: " + op)


# C++ ty_class：Int/Float/Bool 各一类，其余 4，null 0。
def cse_ty_class(t: str) -> int:
    if t == "":
        return 0
    if t == "int":
        return 1
    if t == "float":
        return 2
    if t == "bool":
        return 3
    return 4


# C++ heap_like：null 恒 true；Str/Bytes/Complex 与 ir_is_heap 类为 true；其余标量 false。
def cse_heap_like(t: str) -> int:
    if t == "":
        return 1
    if t == "str" or t == "bytes" or t == "complex":
        return 1
    if cse_op_in(CSE_NONHEAP_TYS, t) == 1:
        return 0
    return 1


# C++ cse_candidate 的文本等价（Bin 白名单 + Div 仅 float；Un 非堆；Convert 目标标量）。
def cse_candidate(ins: IRInst) -> int:
    op: str = ins.op
    if len(op) >= 4 and op[:4] == "bin.":
        if cse_heap_like(ins.typ) == 1:
            return 0
        if cse_op_in(CSE_BIN_SAFE, op) == 1:
            return 1
        if op == "bin.div":
            if ins.typ == "float":
                return 1
            return 0
        return 0
    if len(op) >= 3 and op[:3] == "un.":
        if cse_heap_like(ins.typ) == 1:
            return 0
        return 1
    if op == "convert":
        if ins.typ == "bool" or ins.typ == "int" or ins.typ == "float":
            return 1
        return 0
    return 0


# 含 EH 标记的函数整函数跳过（C++ !fn.eh_regions.empty() 的文本面；has_handlers 由
# ir_optmeta 的 lower 交接给真实值，这里补第二道判据）。
def cse_has_eh_markers(f: IRFunc) -> int:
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


# 指令第一个操作数里 "sN" 的槽号（load.slot 的槽 / store.slot 的目标槽；C++ in.idx）。
# 非 s 前缀或非纯数字 -> -1（与 C++ idx<0 同向）。
def cse_slot_of(ins: IRInst) -> int:
    toks: list[str] = ir_split_top_commas(ins.args)
    if len(toks) < 1:
        return -1
    tok: str = ir_strip(toks[0])
    if len(tok) < 2 or tok[0] != "s":
        return -1
    j: int = ir_digits_end(tok, 1)
    if j != len(tok):
        return -1
    return int(tok[1:j])


# 定义指令的槽号（C++ DefInfo.idx：只有 LoadSlot 填真实值）。
def cse_defidx(ins: IRInst) -> int:
    if ins.op == "load.slot":
        return cse_slot_of(ins)
    return -1


# 定义指令的常量（C++ DefInfo.imm / fimm 的文本面）。
def cse_defimm(ins: IRInst) -> int:
    if ins.op == "const.int":
        return ir_parse_int_text(ir_strip(ins.args), "cse const.int")
    return 0


def cse_deftx(ins: IRInst) -> str:
    if ins.op == "const.float":
        return ir_strip(ins.args)
    return ""


# C++ deps_of 的 switch 操作数集合：LoadSlot 另判；Bin/Un/Cmp/Convert/Mov 传递闭包。
def cse_dep_op(op: str) -> int:
    if len(op) >= 4 and op[:4] == "bin.":
        return 1
    if len(op) >= 4 and op[:4] == "cmp.":
        return 1
    if len(op) >= 3 and op[:3] == "un.":
        return 1
    if op == "convert" or op == "mov":
        return 1
    return 0


# 升序插入排序 + 原地去重（C++ ranges::sort + unique；依赖槽号数量小）。
def cse_sort_uniq(xs: list[int]) -> None:
    i: int = 1
    while i < len(xs):
        j: int = i
        while j > 0:
            if xs[j - 1] > xs[j]:
                tmp: int = xs[j]
                xs[j] = xs[j - 1]
                xs[j - 1] = tmp
                j -= 1
            else:
                break
        i += 1
    i = 0
    while i + 1 < len(xs):
        if xs[i] == xs[i + 1]:
            xs.pop(i + 1)
        else:
            i += 1


# 依赖列表编码成扁平 [all, s0, s1, ...]（all=1 时 s* 无意义；C++ Deps 的等价物）。
def cse_deps_empty() -> list[int]:
    r: list[int] = [0]
    return r


def cse_deps_all() -> list[int]:
    r: list[int] = [1]
    return r


# C++ deps_of：vreg 依赖的槽集合；多定义/递归中/算不清 -> all。
def cse_deps_of(v: int, nv: int) -> list[int]:
    if v < 0:
        return cse_deps_empty()
    if v >= nv or CSE_NDEFS[v] != 1 or CSE_DEPBUSY[v] == 1:
        return cse_deps_all()
    if CSE_DEPDONE[v] == 1:
        rr: list[int] = [CSE_DEPALL[v]]
        k: int = 0
        while k < len(CSE_DEPSL[v]):
            rr.append(CSE_DEPSL[v][k])
            k += 1
        return rr
    CSE_DEPBUSY[v] = 1
    op: str = CSE_DEFOP[v]
    allf: int = 0
    slots: list[int] = []
    if op == "load.slot":
        if CSE_DEFIDX[v] >= 0:
            slots.append(CSE_DEFIDX[v])
    elif cse_dep_op(op) == 1:
        ops: list[int] = [CSE_DEFA[v], CSE_DEFB[v], CSE_DEFC[v]]
        k = 0
        while k < len(ops):
            d: list[int] = cse_deps_of(ops[k], nv)
            if d[0] == 1:
                allf = 1
            else:
                m: int = 1
                while m < len(d):
                    slots.append(d[m])
                    m += 1
            k += 1
    CSE_DEPBUSY[v] = 0
    if allf == 0:
        cse_sort_uniq(slots)
    CSE_DEPALL[v] = allf
    while len(CSE_DEPSL[v]) > 0:
        CSE_DEPSL[v].pop()
    k = 0
    while k < len(slots):
        CSE_DEPSL[v].append(slots[k])
        k += 1
    CSE_DEPDONE[v] = 1
    res: list[int] = [allf]
    k = 0
    while k < len(slots):
        res.append(slots[k])
        k += 1
    return res


# C++ merge_deps(a, b, c)：三操作数依赖并集（a 的 all 一旦成立后续 add 被跳过）。
def cse_merge_deps(a: int, b: int, c: int, nv: int) -> list[int]:
    r: list[int] = cse_deps_of(a, nv)
    allf: int = r[0]
    slots: list[int] = []
    k: int = 1
    while k < len(r):
        slots.append(r[k])
        k += 1
    ops: list[int] = [b, c]
    k = 0
    while k < len(ops):
        if allf == 1:
            k += 1
            continue
        d: list[int] = cse_deps_of(ops[k], nv)
        if d[0] == 1:
            allf = 1
        else:
            m: int = 1
            while m < len(d):
                slots.append(d[m])
                m += 1
        k += 1
    if allf == 0:
        cse_sort_uniq(slots)
    out: list[int] = [allf]
    k = 0
    while k < len(slots):
        out.append(slots[k])
        k += 1
    return out


# 依赖槽集合里是否有槽 s（C++ std::binary_search(sorted slots)）。
def cse_slot_has(slots: list[int], s: int) -> int:
    lo: int = 0
    hi: int = len(slots)
    while lo < hi:
        mid: int = (lo + hi) // 2
        if slots[mid] < s:
            lo = mid + 1
        else:
            hi = mid
    if lo < len(slots) and slots[lo] == s:
        return 1
    return 0


# ── 状态：C++ std::map<Key, Entry> 的等价物（按 Key 全序存放 + 二分查找）──────────
# keys[i] 布局 = [op_id, tyk, ak, av, atx, bk, bv, btx]（8 项全 int）：
#   a/b 是 encode 后的操作数 [kind, val, tx]（tx = const.float 文本池 id，其它 0）。
# 一个 Key 只会有一条 Entry（插入前必先 find 未命中），与 std::map 同语义。
class CseState:
    def __init__(self) -> None:
        self.keys: list[list[int]] = []
        self.vals: list[int] = []
        self.depall: list[int] = []
        self.depsl: list[list[int]] = []


def cse_state_new() -> CseState:
    return CseState()


# 浅拷贝（key/depsl 元素此后不再改写，可共享引用；外层 list 独立）。
def cse_state_copy(a: CseState) -> CseState:
    r: CseState = CseState()
    i: int = 0
    while i < len(a.keys):
        r.keys.append(a.keys[i])
        r.vals.append(a.vals[i])
        r.depall.append(a.depall[i])
        r.depsl.append(a.depsl[i])
        i += 1
    return r


def cse_key_eq(x: list[int], y: list[int]) -> int:
    i: int = 0
    while i < 8:
        if x[i] != y[i]:
            return 0
        i += 1
    return 1


# Key 全序（std::map 排序的等价物；只要求是全序，用于存放/比较一致）。
def cse_key_lt(x: list[int], y: list[int]) -> int:
    i: int = 0
    while i < 8:
        if x[i] < y[i]:
            return 1
        if x[i] > y[i]:
            return 0
        i += 1
    return 0


# C++ st.find(k)：未命中 -1。
def cse_state_find(st: CseState, key: list[int]) -> int:
    lo: int = 0
    hi: int = len(st.keys)
    while lo < hi:
        mid: int = (lo + hi) // 2
        if cse_key_lt(st.keys[mid], key) == 1:
            lo = mid + 1
        else:
            hi = mid
    if lo < len(st.keys) and cse_key_eq(st.keys[lo], key) == 1:
        return lo
    return -1


# C++ st.emplace(k, e)（调用方保证 key 未命中）。
def cse_state_add(st: CseState, key: list[int], v: int, depall: int,
                  depsl: list[int]) -> None:
    pos: int = 0
    while pos < len(st.keys) and cse_key_lt(st.keys[pos], key) == 1:
        pos += 1
    st.keys.insert(pos, key)
    st.vals.insert(pos, v)
    st.depall.insert(pos, depall)
    st.depsl.insert(pos, depsl)


# C++ store.slot 杀状：删掉依赖 s 或 all 的全部表达式。
def cse_state_kill(st: CseState, s: int) -> None:
    i: int = 0
    while i < len(st.keys):
        hit: int = 0
        if st.depall[i] == 1:
            hit = 1
        elif cse_slot_has(st.depsl[i], s) == 1:
            hit = 1
        if hit == 1:
            st.keys.pop(i)
            st.vals.pop(i)
            st.depall.pop(i)
            st.depsl.pop(i)
        else:
            i += 1


# C++ same_state：只比键与 vreg（不比 deps）；两边都按 Key 全序存放，故可逐项对齐。
def cse_state_same(x: CseState, y: CseState) -> int:
    if len(x.keys) != len(y.keys):
        return 0
    i: int = 0
    while i < len(x.keys):
        if cse_key_eq(x.keys[i], y.keys[i]) == 0:
            return 0
        if x.vals[i] != y.vals[i]:
            return 0
        i += 1
    return 1


# 前驱出口状态交集：同名键且同一个 vreg 才保留（C++ merged.emplace(k, e)）。
def cse_state_meet(st: CseState, other: CseState) -> CseState:
    r: CseState = CseState()
    i: int = 0
    while i < len(st.keys):
        pos: int = cse_state_find(other, st.keys[i])
        if pos >= 0 and other.vals[pos] == st.vals[i]:
            r.keys.append(st.keys[i])
            r.vals.append(st.vals[i])
            r.depall.append(st.depall[i])
            r.depsl.append(st.depsl[i])
        i += 1
    return r


# ── 操作数编码 / 键 ────────────────────────────────────────────────
# encode(v)：C++ CsePass::encode。kind: 0=Reg 1=Slot 2=ConstInt 3=ConstFloat。
def cse_ftxt_id(txt: str) -> int:
    i: int = 1
    while i < len(CSE_FTXT):
        if CSE_FTXT[i] == txt:
            return i
        i += 1
    CSE_FTXT.append(txt)
    return len(CSE_FTXT) - 1


def cse_encode(v: int, nv: int) -> list[int]:
    if v < 0:
        zero: list[int] = [2, 0, 0]
        return zero
    if v < nv and CSE_NDEFS[v] == 1:
        op: str = CSE_DEFOP[v]
        if op == "load.slot" and CSE_DEFIDX[v] >= 0:
            sl: list[int] = [1, CSE_DEFIDX[v], 0]
            return sl
        if op == "const.int":
            ci: list[int] = [2, CSE_DEFIMM[v], 0]
            return ci
        if op == "const.float":
            cf: list[int] = [3, 0, cse_ftxt_id(CSE_DEFTX[v])]
            return cf
    reg: list[int] = [0, v, 0]
    return reg


# C++ Operand::operator<（kind 优先、再按值；float 用文本池 id 充当位模式的全序）。
def cse_opnd_lt(x: list[int], y: list[int]) -> int:
    i: int = 0
    while i < 3:
        if x[i] < y[i]:
            return 1
        if x[i] > y[i]:
            return 0
        i += 1
    return 0


# C++ make_key：只对候选指令调用（Cmp 不是候选，故 cmp_commutative 分支不需要）。
def cse_make_key(ins: IRInst, a: int, b: int, nv: int) -> list[int]:
    key: list[int] = [cse_op_id(ins.op), cse_ty_class(ins.typ)]
    oa: list[int] = cse_encode(a, nv)
    ob: list[int] = cse_encode(b, nv)
    if cse_op_in(CSE_BIN_COMMUTATIVE, ins.op) == 1:
        if cse_opnd_lt(ob, oa) == 1:
            tmp: list[int] = oa
            oa = ob
            ob = tmp
    k: int = 0
    while k < 3:
        key.append(oa[k])
        k += 1
    k = 0
    while k < 3:
        key.append(ob[k])
        k += 1
    return key


# ── rename 链（C++ std::unordered_map<VReg, VReg> rename + rn 的 32 步链保护）────
def cse_rn_idx(rf: list[int], v: int) -> int:
    i: int = 0
    while i < len(rf):
        if rf[i] == v:
            return i
        i += 1
    return -1


def cse_rn(rf: list[int], rt: list[int], v: int) -> int:
    if v < 0:
        return v
    guard: int = 0
    while guard < 32:
        p: int = cse_rn_idx(rf, v)
        if p < 0:
            break
        v = rt[p]
        guard += 1
    return v


# 按 rename 链重写指令 args 里全部 %N（C++ 写回 a/b/c/args 的等价物；bbN 不含 %）。
def cse_rn_text(s: str, rf: list[int], rt: list[int]) -> str:
    out: str = ""
    i: int = 0
    while i < len(s):
        if s[i] == "%":
            j: int = ir_digits_end(s, i + 1)
            if j == i + 1:
                raise ValueError("cse: '%' without vreg digits: " + s)
            v: int = int(s[i + 1:j])
            out += "%" + str(cse_rn(rf, rt, v))
            i = j
        else:
            out += s[i]
            i += 1
    return out


# ── 函数级索引 / CFG（C++ build_index、run 的 succ/pred 构建）───────────────
def cse_zero_fill(xs: list[int], n: int) -> None:
    while len(xs) > 0:
        xs.pop()
    i: int = 0
    while i < n:
        xs.append(0)
        i += 1


def cse_minus_fill(xs: list[int], n: int) -> None:
    while len(xs) > 0:
        xs.pop()
    i: int = 0
    while i < n:
        xs.append(-1)
        i += 1


def cse_str_fill(xs: list[str], n: int) -> None:
    while len(xs) > 0:
        xs.pop()
    i: int = 0
    while i < n:
        xs.append("")
        i += 1


def cse_slots_fill(xs: list[list[int]], n: int) -> None:
    while len(xs) > 0:
        xs.pop()
    i: int = 0
    while i < n:
        xs.append([])
        i += 1


def cse_build_index(f: IRFunc, nv: int) -> None:
    cse_zero_fill(CSE_NDEFS, nv)
    cse_str_fill(CSE_DEFOP, nv)
    cse_minus_fill(CSE_DEFIDX, nv)
    cse_zero_fill(CSE_DEFIMM, nv)
    cse_str_fill(CSE_DEFTX, nv)
    cse_minus_fill(CSE_DEFA, nv)
    cse_minus_fill(CSE_DEFB, nv)
    cse_minus_fill(CSE_DEFC, nv)
    cse_minus_fill(CSE_FUB, nv)
    cse_zero_fill(CSE_MU, nv)
    cse_zero_fill(CSE_DEPALL, nv)
    cse_slots_fill(CSE_DEPSL, nv)
    cse_zero_fill(CSE_DEPDONE, nv)
    cse_zero_fill(CSE_DEPBUSY, nv)
    while len(CSE_FTXT) > 0:
        CSE_FTXT.pop()
    CSE_FTXT.append("")
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            k: int = 0
            while k < len(ins.uses):
                v: int = ins.uses[k]
                if v >= 0 and v < nv:
                    if CSE_FUB[v] < 0:
                        CSE_FUB[v] = bi
                    elif CSE_FUB[v] != bi:
                        CSE_MU[v] = 1
                k += 1
            dst: int = ins.dst
            if dst >= 0 and dst < nv:
                CSE_NDEFS[dst] += 1
                CSE_DEFOP[dst] = ins.op
                CSE_DEFIDX[dst] = cse_defidx(ins)
                CSE_DEFIMM[dst] = cse_defimm(ins)
                CSE_DEFTX[dst] = cse_deftx(ins)
                CSE_DEFA[dst] = -1
                CSE_DEFB[dst] = -1
                CSE_DEFC[dst] = -1
                if len(ins.uses) > 0:
                    CSE_DEFA[dst] = ins.uses[0]
                if len(ins.uses) > 1:
                    CSE_DEFB[dst] = ins.uses[1]
                if len(ins.uses) > 2:
                    CSE_DEFC[dst] = ins.uses[2]
            ii += 1
        bi += 1


# C++ run 的 succ 构建：只看块终止指令的 Jump/Branch（Return/空块/其它终止无后继；
# 不补布局 fallthrough —— 与 cse.cpp 逐行一致）。
def cse_succ(f: IRFunc) -> list[list[int]]:
    nb: int = len(f.blocks)
    succ: list[list[int]] = []
    i: int = 0
    while i < nb:
        succ.append([])
        i += 1
    i = 0
    while i < nb:
        insts: list[IRInst] = f.blocks[i].insts
        tg: list[int] = []
        if len(insts) > 0:
            t: IRInst = insts[len(insts) - 1]
            if t.op == "jump":
                tg = ir_inst_bb_targets(t)
                if tg[0] >= 0 and tg[0] < nb:
                    succ[i].append(tg[0])
            elif t.op == "branch":
                tg = ir_inst_bb_targets(t)
                if tg[0] >= 0 and tg[0] < nb:
                    succ[i].append(tg[0])
                if tg[1] >= 0 and tg[1] < nb:
                    succ[i].append(tg[1])
        i += 1
    return succ


# ── 单块处理（C++ CsePass::process 逐行对应）──────────────────────────
# transform=0：只算可用表达式状态（rename 仍建立，供块内后续指令做 key）；
# transform=1：按同一决策改写操作数 + 删冗余指令。返回 1 = 本块删了指令。
def cse_process(f: IRFunc, b: IRBlock, st: CseState, transform: int, bi: int,
                nv: int) -> int:
    rf: list[int] = []
    rt: list[int] = []
    dead: list[int] = []
    insts: list[IRInst] = b.insts
    i: int = 0
    while i < len(insts):
        ins: IRInst = insts[i]
        a: int = -1
        bb: int = -1
        c: int = -1
        if len(ins.uses) > 0:
            a = ins.uses[0]
        if len(ins.uses) > 1:
            bb = ins.uses[1]
        if len(ins.uses) > 2:
            c = ins.uses[2]
        a = cse_rn(rf, rt, a)
        bb = cse_rn(rf, rt, bb)
        c = cse_rn(rf, rt, c)
        if transform == 1:
            na: str = cse_rn_text(ins.args, rf, rt)
            if na != ins.args:
                ir_inst_set(ins, ins.dst, ins.dash, ins.op, na)
        if ins.op == "store.slot":
            s: int = cse_slot_of(ins)
            if s >= 0:
                cse_state_kill(st, s)
                i += 1
                continue
        dst: int = ins.dst
        if dst < 0 or dst >= nv or CSE_NDEFS[dst] != 1:
            i += 1
            continue
        if cse_candidate(ins) == 0:
            i += 1
            continue
        # 所有使用都在本块才可搬走定义（否则别的块还引用着旧 vreg）。
        local_use: int = 0
        if CSE_FUB[dst] < 0:
            local_use = 1
        elif CSE_FUB[dst] == bi and CSE_MU[dst] == 0:
            local_use = 1
        key: list[int] = cse_make_key(ins, a, bb, nv)
        pos: int = cse_state_find(st, key)
        if pos >= 0 and st.vals[pos] != dst and local_use == 1:
            rf.append(dst)
            rt.append(st.vals[pos])
            if transform == 1:
                dead.append(i)
            i += 1
            continue
        if pos < 0:
            dep: list[int] = cse_merge_deps(a, bb, c, nv)
            dsl: list[int] = []
            k: int = 1
            while k < len(dep):
                dsl.append(dep[k])
                k += 1
            cse_state_add(st, key, dst, dep[0], dsl)
        i += 1
    if transform == 1 and len(dead) > 0:
        kept: list[IRInst] = []
        di: int = 0
        k = 0
        while k < len(b.insts):
            if di < len(dead) and dead[di] == k:
                di += 1
            else:
                kept.append(b.insts[k])
            k += 1
        b.insts = kept
        CSE_STATS[0] += len(dead)
        return 1
    return 0


# ── 单函数 pass 主体（C++ CsePass::run 逐行对应）─────────────────────────
def cse_run_function(f: IRFunc) -> int:
    nb: int = len(f.blocks)
    nv: int = ir_func_vreg_count(f)
    if nb == 0 or nv == 0:
        return 0
    # C++：fn.has_handlers || fn.is_generator || !fn.eh_regions.empty() -> 跳过。
    # 生成器函数的 IR 含 gen.* op，parse 已 fail-closed；这里覆盖 has_handlers 与
    # eh 标记两种文本可见信号。
    if ir_func_has_handlers(f) == 1:
        return 0
    if cse_has_eh_markers(f) == 1:
        return 0
    # 取过槽地址的函数不做：间接写可能改槽，槽依赖分析覆盖不到。
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            if insts[ii].op == "slot.addr":
                return 0
            ii += 1
        bi += 1
    cse_build_index(f, nv)
    succ: list[list[int]] = cse_succ(f)
    pred: list[list[int]] = []
    bi = 0
    while bi < nb:
        pred.append([])
        bi += 1
    bi = 0
    while bi < nb:
        k: int = 0
        while k < len(succ[bi]):
            pred[succ[bi][k]].append(bi)
            k += 1
        bi += 1
    in_states: list[CseState] = []
    out_states: list[CseState] = []
    ready: list[int] = []
    bi = 0
    while bi < nb:
        in_states.append(cse_state_new())
        out_states.append(cse_state_new())
        ready.append(0)
        bi += 1
    # 入口块恒用空状态（C++ 不对 block 0 求入口交集）。
    ready[0] = 1
    st0: CseState = cse_state_new()
    cse_process(f, f.blocks[0], st0, 0, 0, nv)
    out_states[0] = st0
    # FIFO worklist（C++ std::deque 的等价物；b==0 的 push 直接跳过）。
    work: list[int] = []
    k = 0
    while k < len(succ[0]):
        work.append(succ[0][k])
        k += 1
    wpos: int = 0
    while wpos < len(work):
        b: int = work[wpos]
        wpos += 1
        if b == 0:
            continue
        st: CseState = cse_state_new()
        first: int = 1
        pi: int = 0
        while pi < len(pred[b]):
            p: int = pred[b][pi]
            if ready[p] == 0:
                pi += 1
                continue
            if first == 1:
                st = cse_state_copy(out_states[p])
                first = 0
            else:
                st = cse_state_meet(st, out_states[p])
            pi += 1
        if first == 1:
            continue
        if ready[b] == 1 and cse_state_same(st, in_states[b]) == 1:
            continue
        in_states[b] = st
        o: CseState = cse_state_copy(st)
        cse_process(f, f.blocks[b], o, 0, b, nv)
        changed: int = 0
        if ready[b] == 0:
            changed = 1
        elif cse_state_same(o, out_states[b]) == 0:
            changed = 1
        ready[b] = 1
        out_states[b] = o
        if changed == 1:
            k = 0
            while k < len(succ[b]):
                work.append(succ[b][k])
                k += 1
    any_changed: int = 0
    bi = 0
    while bi < nb:
        if ready[bi] == 1:
            st = cse_state_copy(in_states[bi])
            if cse_process(f, f.blocks[bi], st, 1, bi, nv) == 1:
                any_changed = 1
        bi += 1
    return any_changed


# 模块级 pass 入口（ir_run_pass 的 "cse" dispatch；返回 [folded, branch_folded,
# deleted, changed_funcs] 与框架 4 元组口径一致）。
def opt_pass_cse(m: IRModule) -> list[int]:
    deleted0: int = CSE_STATS[0]
    changed0: int = CSE_STATS[1]
    fi: int = 0
    while fi < len(m.funcs):
        if cse_run_function(m.funcs[fi]) == 1:
            CSE_STATS[1] += 1
        fi += 1
    deleted: int = CSE_STATS[0] - deleted0
    changed: int = CSE_STATS[1] - changed0
    r: list[int] = [0, 0, deleted, changed]
    return r


# 文本级入口（harness / plain Python 参考实现复用；pa_compiler 走 opt_apply 同一路径）。
def opt_cse_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_cse(m)
    return ir_emit_text(m)


# 报告（--opt=cse / --opt=cse 链 / opt_report 调用）。
def opt_cse_report() -> str:
    return ("opt=cse deleted=" + str(CSE_STATS[0]) + " changed_funcs=" +
            str(CSE_STATS[1]))
