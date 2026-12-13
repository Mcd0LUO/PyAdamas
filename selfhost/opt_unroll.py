# ── R59 T-OPT：常量 trip count 循环全展开（C++ src/opt/unroll.cpp 移植；PASS-ORDER #9）──
#
# C++ 槽 #9（forward_slot_loads#1 之后、forward_global_loads 之前，
# PYADAMAS_UNROLL_CONST **默认开**）：range 的 LO/HI/STEP 全是编译期常量、trip 小（≤8）
# 的计数循环整段展开成直线代码；每轮 IV 以常量代入，IV 派生的下标/边界运算随后续 fold
# 折掉；体内内层循环的边界/起始值变成常量，内层循环本身仍交给 BCE/旋转/向量化。
# 判据（全结构性，不认识基准名/形状，逐条对应 unroll.cpp analyze_loop）：
#   * 头块 H（h>=1）以 branch 结尾、前一条是 cmp；cmp 一侧是本块内定义的 load.slot(IV)，
#     另一侧是函数内可静态求值的 int 常量 HI（±2^40 内）；
#   * H 的唯一循环外前驱 pre 在跳 H 前把 IV 写成常量 LO（LICM 的 preheader 不写 IV，沿
#     「每级唯一前驱」链上溯找，链上有分叉就放弃）；
#   * 回边唯一：所有 jump H 的块里只有一个「自然循环含体入口、不含出口」的 latch；体块
#     单入口；出口块只有 H 一个前驱（break 一律不动）；体块必须显式终止且出边只落体内；
#     对 IV 的 store.slot 全函数只有一条且在 latch，形如 `IV = load IV ± STEP`
#     （STEP 可折叠常量、非 0、±2^40 内）；
#   * 头块里除 IV load/cmp/branch 外的指令必须纯（C++ inst_is_pure）且结果只在头块用
#     （头块会被删）；体内定义的 vreg 不能在体外使用；全函数不得 slot.addr(IV)；
#   * IV 槽是 TypeKind::Int、非 owned、非 unknown（文本 IR 看不到后两个 flag：int 标量槽
#     不持有引用、声明类型即排除 unknown —— 与 opt_fwd.py 头注释同类文本层论证）；
#   * 函数无 handler（ir_func_has_handlers）、非 generator；alt_entry_block 文本不可见
#     （PYADAMAS_GUARD_SPEC_ENTRY 默认关 = 0）；
#   * **只展开体里还套着循环的外层循环**（体内子图有环）：最内层循环是后端向量化的对象，
#     IR 层拆成直线代码会退化成逐元素检查的标量体（C++ 实测 nbody Ir +190%）；
#   * 预算：1<=trip<=8、体 <=260 条、一次展开新增 <=1100 条、函数总量 <=9000 条、
#     每函数最多 24 轮。
#
# 变换（apply_unroll 逐条对应）：第 1 份**就地**改写（体内 load.slot(IV) 全改
# const.int(vals[0])、删 IV 写、jump/branch 的 H 目标改下一份入口）；第 2..n 份整块复制
# 追加到块表末尾（块名 "<原名>.u<k>"，vreg 按份换新号，编号从 fn.vreg_ty.size() 起 ——
# 文本面 = ir_func_vreg_count 含 lower 幽灵 vreg 交接；load.slot(IV) 改 const.int(vals[k])，
# 删 IV 写，目标重映射到本份）；pre 的边 H→第一份入口 B0；H 之后不可达，由
# forward_slot_loads#2 的 prune_unreachable 清掉；循环外仍 load.slot(IV) 时在出口块开头
# 补 `const.int(final) ; store.slot IV` 保留循环后值（无读者时后续 DCE 删掉）。
#
# 文本层口径：vreg 号 = 文本 %N；块号 = f.blocks 下标（发射按列表下标重编号，追加 clone
# 后连续；C++ 的 start[k] = nb + (k-1)*|body| 与 append 顺序一致）；fn.vreg_ty.size() ->
# ir_func_vreg_count（含幽灵 vreg）；fn.slot_owned/slot_unknown/eh_regions/alt_entry_block
# 文本不可见（IV 限定 int 标量槽 + ir_func_has_handlers/gen.* 覆盖，canonical 可解析 IR 上
# 判据等价）；int 语义 = i64 回绕（C++ int64_t）：常量求值用 unr_wrap64 显式回绕，同时匹配
# pa 编译版 i64 原生回绕与 plain Python 参考实现。
#
# 依赖/顺序：纯结构性 pass，不依赖其他 pass 内部状态；拼接在 opt_fwd.py 之后、opt_pipe.py
# 之前（opt 组）。注册：ir_model.IR_PASS_ORDER + ir_run_pass dispatch + opt_pipe.PIPE_PA
# 槽 #9（PIPE_CPP 下标 8）。门控：C++ 默认开；pa 无 env 读接口 -> 固定默认开（=0 未接线）。
# 统计：[unrolled_loops, changed_funcs]（opt_pipe 只看返回列表最后一元素 changed_funcs）。

# 展开预算（C++ unroll.cpp 的 constexpr 逐条对应）。
UNR_MAX_TRIP: int = 8          # trip 上限
UNR_MAX_BODY_INSTS: int = 260  # 循环体指令数上限
UNR_MAX_EXPANSION: int = 1100  # 一次展开新增指令上限（n*体）
UNR_MAX_FUNC_INSTS: int = 9000  # 展开后函数指令数上限
UNR_MAX_ABS_VAL: int = 1099511627776  # 常量绝对值上限 ±2^40（防 i64 溢出）
UNR_MAX_BOUND: int = 70368744177664   # trip 模拟的 cur+step 上界 ±2^46
UNR_MAX_ROUNDS: int = 24       # 每函数最多展开的循环个数

# 统计：[unrolled_loops, changed_funcs]。
UNR_STATS: list[int] = [0, 0]

# C++ inst_is_pure 的文本 op 面（bin/convert 另按类型判）。
UNR_PURE_LITERAL: list[str] = [
    "const.int", "const.float", "const.str", "const.none", "const.big",
    "func.addr", "func.code", "mov", "load.slot", "load.global",
    "un.neg", "un.pos", "un.bitnot", "un.not",
    "cmp.lt", "cmp.le", "cmp.gt", "cmp.ge", "cmp.eq", "cmp.ne",
    "len", "index.get.unchecked", "field.get",
]
UNR_SAFE_FLOAT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul"]
UNR_SAFE_INT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and",
                               "bin.or", "bin.xor"]
# C++ inst_is_pure 的 convert 分支（fn==nullptr 保守口径）：目标 Int 的转换可能抛 -> 不纯；
# str 目标走运行期分配 -> 不纯；Bool / 定宽整数 / Float 目标才是纯。
UNR_CONVERT_PURE: list[str] = ["bool", "float", "i8", "i16", "i32", "u8",
                              "u16", "u32", "u64"]
# C++ eval_const 的 convert 分支：只有 Int/Bool/定宽整数是同一性（**float 目标不求值**）。
UNR_CONVERT_EVAL: list[str] = ["int", "bool", "i8", "i16", "i32", "u8",
                              "u16", "u32", "u64"]
# C++ is_terminator 的文本子集：jump/branch/return + noreturn call.rt（同 opt_bce.py 清单）。
UNR_NORETURN_RT: list[str] = [
    "pa_raise", "pa_raise_value", "pa_raise_value_from", "pa_raise_instance",
    "pa_reraise", "pa_exc_reraise", "pa_eh_raise", "pa_eh_raise_value_from",
    "pa_eh_reraise", "pa_eh_rethrow",
]


# analyze_loop 的产物（C++ struct UnrollPlan 逐字段对应）。
class UnrPlan:
    h: int            # 头块
    iv: int           # 归纳变量槽
    body_entry: int   # 头块 true 后继（循环体唯一入口）
    exit_block: int   # 头块 false 后继（正常出口）
    latch: int        # 唯一回边块（以 jump H 结尾）
    kind: str         # cmp 种类（"cmp.lt" 等）
    bound: int        # 条件里的编译期上界
    final_val: int    # 循环正常结束后 IV 的值（LO + n*STEP）
    trip: int
    vals: list[int]   # 每轮 IV 值
    body: list[int]   # 循环体块下标（升序）

    def __init__(self) -> None:
        self.h = -1
        self.iv = -1
        self.body_entry = -1
        self.exit_block = -1
        self.latch = -1
        self.kind = ""
        self.bound = 0
        self.final_val = 0
        self.trip = 0
        self.vals = []
        self.body = []


# i64 回绕（C++ int64_t）：用「低 63 位 + 第 63 位」构造，两种运行时一致 ——
# 编译版 pa 的 int 本就是 i64（加减乘原生回绕），plain Python 是任意精度；显式回绕让同一份源码在两边得到逐位相同的常量值。
def unr_wrap64(x: int) -> int:
    lo: int = x & 9223372036854775807
    hi: int = (x >> 63) & 1
    if hi == 1:
        return lo - 9223372036854775807 - 1
    return lo


# cmp 两侧对调（C++ flip_cmp）。
def unr_flip_cmp(k: str) -> str:
    if k == "cmp.lt":
        return "cmp.gt"
    if k == "cmp.gt":
        return "cmp.lt"
    if k == "cmp.le":
        return "cmp.ge"
    if k == "cmp.ge":
        return "cmp.le"
    return k


# 条件求值（C++ cond lambda；i64 有符号比较）。
def unr_cond(kind: str, cur: int, bound: int) -> int:
    if kind == "cmp.lt":
        if cur < bound:
            return 1
        return 0
    if kind == "cmp.le":
        if cur <= bound:
            return 1
        return 0
    if kind == "cmp.gt":
        if cur > bound:
            return 1
        return 0
    if kind == "cmp.ge":
        if cur >= bound:
            return 1
        return 0
    if kind == "cmp.eq":
        if cur == bound:
            return 1
        return 0
    if kind == "cmp.ne":
        if cur != bound:
            return 1
        return 0
    return 0


def unr_inst(op: str, dst: int, dash: int, args: str, typ: str, line: int, origin: int = -1) -> IRInst:
    ins: IRInst = IRInst()
    ins.dst = dst
    ins.dash = dash
    ins.op = op
    ins.args = args
    ins.typ = typ
    ins.line = line
    # R72 M4：C++ unroll 的 `Inst in = s` 拷贝保留 debug_origin（IV 装载改 const 也保留）。
    ins.origin = origin
    ins.uses = ir_vregs_in(args)
    return ins


def unr_zero_inplace(a: list[int]) -> None:
    i: int = 0
    while i < len(a):
        a[i] = 0
        i += 1


# load.slot/store.slot/slot.addr 的槽下标（args "sN" 或 "sN, %v"；与 opt_bce.py 同口径，
# 本文件自带一份以保持 plain Python 参考实现的最小依赖）。
def unr_slot_index(ins: IRInst) -> int:
    s: str = ins.args
    c: int = ir_find_char(s, ",", 0)
    if c >= 0:
        s = s[:c]
    s = ir_strip(s)
    if len(s) < 2 or s[0] != "s":
        raise ValueError("opt_unroll: bad slot arg: " + ins.args)
    return ir_parse_int_text(s[1:], "unr slot index")


# call.rt 的运行时符号名（args 形如 "pa_rc_inc(%6)"）。
def unr_rt_name(ins: IRInst) -> str:
    p: int = ir_find_char(ins.args, "(", 0)
    if p < 0:
        return ins.args
    return ir_strip(ins.args[:p])


# C++ is_terminator 的文本子集。
def unr_terminator(ins: IRInst) -> int:
    if ins.op == "jump" or ins.op == "branch" or ins.op == "return":
        return 1
    if ins.op == "call.rt":
        if ir_op_in(UNR_NORETURN_RT, unr_rt_name(ins)) == 1:
            return 1
    return 0


# C++ inst_is_pure（opt/fold.cpp）的逐条移植。
def unr_inst_pure(ins: IRInst) -> int:
    op: str = ins.op
    if ir_op_in(UNR_PURE_LITERAL, op) == 1:
        return 1
    if len(op) >= 4 and op[0:4] == "bin.":
        t: str = ins.typ
        if t == "str" or t == "complex":
            return 0
        if t == "float":
            return ir_op_in(UNR_SAFE_FLOAT_BINS, op)
        return ir_op_in(UNR_SAFE_INT_BINS, op)
    if op == "convert":
        return ir_op_in(UNR_CONVERT_PURE, ins.typ)
    return 0


# fn.is_generator 的文本判据（C++ lower/gen_suspend.cpp 在 yield/await 处置位；
# canonical 可解析 IR 上 gen.* 不是合法 op，所以这里恒 0 —— 保留判据与 C++ 对齐）。
def unr_is_generator(f: IRFunc) -> int:
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            op: str = insts[ii].op
            if op == "gen.yield" or op == "gen.await":
                return 1
            ii += 1
        bi += 1
    return 0


# 函数内 vreg -> 唯一定义点（C++ struct Defs）：返回 [def_blk, def_pos]，-1 = 无定义，
# -2 = 多定义（不可信，不参与常量求值）。用稠密 list（vreg 号就是下标）。
def unr_defs_build(f: IRFunc) -> list[list[int]]:
    nv: int = ir_func_vreg_count(f)
    dblk: list[int] = ir_minus_list(nv)
    dpos: list[int] = ir_minus_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            d: int = insts[ii].dst
            if d >= 0 and d < nv:
                if dblk[d] == -1:
                    dblk[d] = bi
                    dpos[d] = ii
                else:
                    dblk[d] = -2
                    dpos[d] = -2
            ii += 1
        bi += 1
    return [dblk, dpos]


# 单定义 vreg 的定义指令（C++ Defs::inst；无定义/多定义返回空指令 op=""）。
def unr_def_inst(f: IRFunc, dblk: list[int], dpos: list[int], r: int) -> IRInst:
    if r < 0 or r >= len(dblk):
        return IRInst()
    b: int = dblk[r]
    p: int = dpos[r]
    if b < 0 or b >= len(f.blocks):
        return IRInst()
    insts: list[IRInst] = f.blocks[b].insts
    if p < 0 or p >= len(insts):
        return IRInst()
    return insts[p]


# 前驱表（C++ build_preds 逐条对应）：空块=fallthrough；jump/branch 用目标；
# 终止指令（return / noreturn call.rt）无 fallthrough；多重边保留重复（判据要看出现次数）。
def unr_build_preds(f: IRFunc) -> list[list[int]]:
    nb: int = len(f.blocks)
    preds: list[list[int]] = []
    b: int = 0
    while b < nb:
        preds.append([])
        b += 1
    b = 0
    while b < nb:
        insts: list[IRInst] = f.blocks[b].insts
        if len(insts) == 0:
            if b + 1 < nb:
                preds[b + 1].append(b)
            b += 1
            continue
        last: IRInst = insts[len(insts) - 1]
        if last.op == "jump":
            tg: list[int] = ir_inst_bb_targets(last)
            t: int = tg[0]
            if t >= 0 and t < nb:
                preds[t].append(b)
        elif last.op == "branch":
            tg = ir_inst_bb_targets(last)
            k: int = 0
            while k < len(tg):
                t = tg[k]
                if t >= 0 and t < nb:
                    preds[t].append(b)
                k += 1
        elif unr_terminator(last) == 0:
            if b + 1 < nb:
                preds[b + 1].append(b)
        b += 1
    return preds


# 函数内 int 常量的递归求值（C++ eval_const 逐条对应；只认无副作用的算术）：
# 整数运算按 i64 回绕（unr_wrap64），float 结果不参与。返回 [ok, val]。
def unr_eval_const(f: IRFunc, dblk: list[int], dpos: list[int], r: int, depth: int) -> list[int]:
    if r < 0 or depth > 8:
        return [0, 0]
    in_: IRInst = unr_def_inst(f, dblk, dpos, r)
    op: str = in_.op
    if op == "":
        return [0, 0]
    if op == "const.int":
        return [1, ir_parse_int_text(in_.args, "unr const.int")]
    if op == "mov":
        if len(in_.uses) < 1:
            return [0, 0]
        return unr_eval_const(f, dblk, dpos, in_.uses[0], depth + 1)
    if len(op) >= 4 and op[0:4] == "bin.":
        if in_.typ == "float":
            return [0, 0]
        if len(in_.uses) < 2:
            return [0, 0]
        ra: list[int] = unr_eval_const(f, dblk, dpos, in_.uses[0], depth + 1)
        if ra[0] == 0:
            return [0, 0]
        rb: list[int] = unr_eval_const(f, dblk, dpos, in_.uses[1], depth + 1)
        if rb[0] == 0:
            return [0, 0]
        x: int = ra[1]
        y: int = rb[1]
        v: int = 0
        if op == "bin.add":
            v = x + y
        elif op == "bin.sub":
            v = x - y
        elif op == "bin.mul":
            v = x * y
        elif op == "bin.and":
            v = x & y
        elif op == "bin.or":
            v = x | y
        elif op == "bin.xor":
            v = x ^ y
        else:
            return [0, 0]
        return [1, unr_wrap64(v)]
    if len(op) >= 3 and op[0:3] == "un.":
        if len(in_.uses) < 1:
            return [0, 0]
        rx: list[int] = unr_eval_const(f, dblk, dpos, in_.uses[0], depth + 1)
        if rx[0] == 0:
            return [0, 0]
        x = rx[1]
        if op == "un.neg":
            return [1, unr_wrap64(0 - x)]
        if op == "un.pos":
            return [1, x]
        if op == "un.bitnot":
            return [1, unr_wrap64(~x)]
        if op == "un.not":
            if x == 0:
                return [1, 1]
            return [1, 0]
        return [0, 0]
    if op == "convert":
        if len(in_.uses) < 1:
            return [0, 0]
        if in_.typ == "":
            return [0, 0]
        if ir_op_in(UNR_CONVERT_EVAL, in_.typ) == 0:
            return [0, 0]
        return unr_eval_const(f, dblk, dpos, in_.uses[0], depth + 1)
    if len(op) >= 4 and op[0:4] == "cmp.":
        if len(in_.uses) < 2:
            return [0, 0]
        ra = unr_eval_const(f, dblk, dpos, in_.uses[0], depth + 1)
        if ra[0] == 0:
            return [0, 0]
        rb = unr_eval_const(f, dblk, dpos, in_.uses[1], depth + 1)
        if rb[0] == 0:
            return [0, 0]
        x = ra[1]
        y = rb[1]
        if op == "cmp.lt":
            if x < y:
                return [1, 1]
            return [1, 0]
        if op == "cmp.le":
            if x <= y:
                return [1, 1]
            return [1, 0]
        if op == "cmp.gt":
            if x > y:
                return [1, 1]
            return [1, 0]
        if op == "cmp.ge":
            if x >= y:
                return [1, 1]
            return [1, 0]
        if op == "cmp.eq":
            if x == y:
                return [1, 1]
            return [1, 0]
        if op == "cmp.ne":
            if x != y:
                return [1, 1]
            return [1, 0]
        return [0, 0]
    return [0, 0]


# dsts 集合是否只在 allowed[块]=1 的块里被读到（C++ dsts_only_used_in；保证「要复制/
# 删除的块里定义的 vreg 不会在别处被使用」）。按候选做一次函数扫描（候选=循环数，很小）。
def unr_dsts_only_used_in(f: IRFunc, dsts: list[int], allowed: list[int]) -> int:
    if len(dsts) == 0:
        return 1
    nv: int = ir_func_vreg_count(f)
    want: list[int] = ir_zero_list(nv)
    i: int = 0
    while i < len(dsts):
        d: int = dsts[i]
        if d >= 0 and d < nv:
            want[d] = 1
        i += 1
    bi: int = 0
    while bi < len(f.blocks):
        if allowed[bi] == 0:
            insts: list[IRInst] = f.blocks[bi].insts
            ii: int = 0
            while ii < len(insts):
                us: list[int] = insts[ii].uses
                k: int = 0
                while k < len(us):
                    v: int = us[k]
                    if v >= 0 and v < nv:
                        if want[v] == 1:
                            return 0
                    k += 1
                ii += 1
        bi += 1
    return 1


# 循环体内部子图是否有环（= 体内还套着循环）。C++ std::function dfs 的三色 DFS 逐条
# 对应：只沿体块终止指令的出边；回到灰色节点（含自环）= 有环。
def unr_dfs_cycle(f: IRFunc, b: int, color: list[int], inbody: list[int]) -> int:
    color[b] = 1
    bi: list[IRInst] = f.blocks[b].insts
    ts: list[int] = [-1, -1]
    nt: int = 0
    if len(bi) > 0:
        last: IRInst = bi[len(bi) - 1]
        if last.op == "jump":
            tg: list[int] = ir_inst_bb_targets(last)
            ts[0] = tg[0]
            nt = 1
        elif last.op == "branch":
            tg = ir_inst_bb_targets(last)
            ts[0] = tg[0]
            ts[1] = tg[1]
            nt = 2
    i: int = 0
    while i < nt:
        t: int = ts[i]
        if t >= 0 and t < len(inbody):
            if inbody[t] == 1:
                if color[t] == 1:
                    return 1
                if color[t] == 0:
                    if unr_dfs_cycle(f, t, color, inbody) == 1:
                        return 1
        i += 1
    color[b] = 2
    return 0


# 回边块里 `IV = load IV ± STEP` 的操作数检查（C++ analyze_loop 的 load_ok lambda）：
# ld_reg 单定义且 = load.slot(IV)、其定义块在循环体内；const_reg 可折叠成常量 -> [ok, cval]。
def unr_load_ok(f: IRFunc, dblk: list[int], dpos: list[int], inbody: list[int],
                iv: int, ld_reg: int, const_reg: int) -> list[int]:
    if ld_reg < 0:
        return [0, 0]
    ld: IRInst = unr_def_inst(f, dblk, dpos, ld_reg)
    if ld.op != "load.slot":
        return [0, 0]
    if unr_slot_index(ld) != iv:
        return [0, 0]
    if ld.dst < 0 or ld.dst >= len(dblk):
        return [0, 0]
    ldb: int = dblk[ld.dst]
    if ldb < 0 or ldb >= len(inbody) or inbody[ldb] == 0:
        return [0, 0]
    return unr_eval_const(f, dblk, dpos, const_reg, 0)


# 头块形态识别 + trip 计数（C++ analyze_loop）。成功返回 preheader 下标并填好 plan/inbody；失败 -1。
def unr_analyze(f: IRFunc, h: int, dblk: list[int], dpos: list[int],
                preds: list[list[int]], pl: UnrPlan, inbody: list[int]) -> int:
    nb: int = len(f.blocks)
    hinsts: list[IRInst] = f.blocks[h].insts
    nh: int = len(hinsts)
    if h < 1 or nh < 3:
        return -1
    br: IRInst = hinsts[nh - 1]
    if br.op != "branch" or len(br.uses) < 1:
        return -1
    tg: list[int] = ir_inst_bb_targets(br)
    if len(tg) != 2:
        return -1
    if tg[0] < 0 or tg[1] < 0 or tg[0] == tg[1]:
        return -1
    cond: int = br.uses[0]
    if cond < 0:
        return -1
    cmp_ins: IRInst = hinsts[nh - 2]
    cmpkind: str = cmp_ins.op
    if len(cmpkind) < 4 or cmpkind[0:4] != "cmp.":
        return -1
    if cmp_ins.dst != cond:
        return -1
    if len(cmp_ins.uses) < 2:
        return -1
    # cmp 的一侧必须是头块内定义的 load.slot（C++ 先搜 cmp.a 再搜 cmp.b，各自全表扫描；
    # 两趟顺序不能合并，否则两侧都有 load 时结果可能与 C++ 不同）。
    iv: int = -1
    bound_reg: int = -1
    kind: str = cmpkind
    i: int = 0
    while i + 2 < nh:
        in_ = hinsts[i]
        if in_.op == "load.slot" and in_.dst == cmp_ins.uses[0]:
            iv = unr_slot_index(in_)
            bound_reg = cmp_ins.uses[1]
            break
        i += 1
    if iv < 0:
        i = 0
        while i + 2 < nh:
            in_ = hinsts[i]
            if in_.op == "load.slot" and in_.dst == cmp_ins.uses[1]:
                iv = unr_slot_index(in_)
                bound_reg = cmp_ins.uses[0]
                kind = unr_flip_cmp(cmpkind)
                break
            i += 1
    if iv < 0:
        return -1
    if iv >= len(f.slot_tys):
        return -1
    if f.slot_tys[iv] != "int":
        return -1
    # C++ slot_owned/slot_unknown 文本不可见：int 标量槽不持有引用（slot_owned 只对
    # 「搬走/堆源/unknown 源」置位）、声明为 int 即排除 unknown —— 判据等价，见头注释。
    rb: list[int] = unr_eval_const(f, dblk, dpos, bound_reg, 0)
    if rb[0] == 0:
        return -1
    bound: int = rb[1]
    if bound > UNR_MAX_ABS_VAL or bound < -UNR_MAX_ABS_VAL:
        return -1
    # 回边候选：所有以 jump H 结尾的块。真回边的判据是「自然循环包含体入口、不含出口」
    # （自然循环 = 从回边反向可达且不穿过 H）；LICM 的头块前 preheader 也 jump H，被排除。
    latch_cands: list[int] = []
    b: int = 0
    while b < nb:
        if b != h:
            bi: list[IRInst] = f.blocks[b].insts
            if len(bi) > 0:
                last: IRInst = bi[len(bi) - 1]
                if last.op == "jump":
                    jt: list[int] = ir_inst_bb_targets(last)
                    if len(jt) == 1 and jt[0] == h:
                        latch_cands.append(b)
        b += 1
    if len(latch_cands) == 0:
        return -1
    body_entry: int = tg[0]
    exit_block: int = tg[1]
    if body_entry >= nb or exit_block >= nb:
        return -1
    latch: int = -1
    ci: int = 0
    while ci < len(latch_cands):
        cand: int = latch_cands[ci]
        unr_zero_inplace(inbody)
        stack: list[int] = [cand]
        inbody[cand] = 1
        while len(stack) > 0:
            x: int = stack[len(stack) - 1]
            stack.pop()
            qs: list[int] = preds[x]
            qi: int = 0
            while qi < len(qs):
                q: int = qs[qi]
                if q != h and inbody[q] == 0:
                    inbody[q] = 1
                    stack.append(q)
                qi += 1
        if inbody[body_entry] == 1 and inbody[exit_block] == 0:
            latch = cand
            break
        ci += 1
    if latch < 0:
        return -1
    # 循环体单入口：每个体块的前驱只能在循环体内或头块；H 的循环外前驱唯一。
    b = 0
    while b < nb:
        if inbody[b] == 1:
            qs = preds[b]
            qi = 0
            while qi < len(qs):
                q = qs[qi]
                if q != h and inbody[q] == 0:
                    return -1
                qi += 1
        b += 1
    pre: int = -1
    qs = preds[h]
    qi = 0
    while qi < len(qs):
        q = qs[qi]
        if inbody[q] == 0:
            if q == h:
                return -1
            if pre >= 0:
                return -1
            pre = q
        qi += 1
    if pre < 0:
        return -1
    # 出口块只有头块一个前驱（含 break/else 的循环一律不动）。
    ex_preds: list[int] = preds[exit_block]
    if len(ex_preds) != 1 or ex_preds[0] != h:
        return -1
    # 体块都必须显式终止；出边只能落在循环体内（回到 H 的边只能来自回边块，跳出口 =
    # break 一律拒绝）；顺带统计对 IV 的 store.slot。
    iv_store_count: int = 0
    iv_store_block: int = -1
    b = 0
    while b < nb:
        if inbody[b] == 1:
            bi = f.blocks[b].insts
            if len(bi) == 0:
                return -1
            last = bi[len(bi) - 1]
            if unr_terminator(last) == 0:
                return -1
            if last.op == "jump":
                jt = ir_inst_bb_targets(last)
                t: int = jt[0]
                if t == h:
                    if b != latch:
                        return -1
                else:
                    if t < 0 or t >= nb or inbody[t] == 0:
                        return -1
            elif last.op == "branch":
                bt: list[int] = ir_inst_bb_targets(last)
                k: int = 0
                while k < len(bt):
                    t = bt[k]
                    if t < 0 or t >= nb or inbody[t] == 0:
                        return -1
                    k += 1
            ii: int = 0
            while ii < len(bi):
                in_ = bi[ii]
                if in_.op == "store.slot" and unr_slot_index(in_) == iv:
                    iv_store_count += 1
                    iv_store_block = b
                ii += 1
        b += 1
    if iv_store_count != 1 or iv_store_block != latch:
        return -1
    # 头块里除「IV load / cmp / branch」外的指令：必须纯、结果只在头块用（头块整体会被
    # 删除）。cmp 结果与 IV load 结果同样只能在头块用。
    h_dsts: list[int] = []
    i = 0
    while i + 2 < nh:
        in_ = hinsts[i]
        if unr_inst_pure(in_) == 0:
            return -1
        if in_.dst >= 0:
            h_dsts.append(in_.dst)
        i += 1
    if cmp_ins.dst >= 0:
        h_dsts.append(cmp_ins.dst)
    only_h: list[int] = ir_zero_list(nb)
    only_h[h] = 1
    if unr_dsts_only_used_in(f, h_dsts, only_h) == 0:
        return -1
    # IV 的递推：回边块里 `IV = load IV ± STEP`（STEP 可折叠常量、非 0）。
    iv_store: IRInst = IRInst()
    bi = f.blocks[latch].insts
    ii = 0
    while ii < len(bi):
        if bi[ii].op == "store.slot" and unr_slot_index(bi[ii]) == iv:
            iv_store = bi[ii]
        ii += 1
    if iv_store.op == "":
        return -1
    if len(iv_store.uses) < 1:
        return -1
    inc_reg: int = iv_store.uses[0]
    inc_block: int = -1
    if inc_reg >= 0 and inc_reg < len(dblk):
        inc_block = dblk[inc_reg]
    if inc_block < 0 or inc_block >= nb or inbody[inc_block] == 0:
        return -1
    inc: IRInst = unr_def_inst(f, dblk, dpos, inc_reg)
    if inc.op != "bin.add" and inc.op != "bin.sub":
        return -1
    if len(inc.uses) < 2:
        return -1
    step_const: int = 0
    got: int = 0
    r1: list[int] = unr_load_ok(f, dblk, dpos, inbody, iv, inc.uses[0], inc.uses[1])
    if r1[0] == 1:
        step_const = r1[1]
        got = 1
    elif inc.op == "bin.add":
        r2: list[int] = unr_load_ok(f, dblk, dpos, inbody, iv, inc.uses[1], inc.uses[0])
        if r2[0] == 1:
            step_const = r2[1]
            got = 1
    if got == 0:
        return -1
    step: int = step_const
    if inc.op == "bin.sub":
        # INT64_MIN 取负会溢出：用 0-INT64_MAX-1 形式（同 lower_base.INT64_MIN_V），
        # 命中即放弃（C++ 同判据）。
        step = 0 - step_const
        if step_const == (-9223372036854775807 - 1):
            return -1
    if step == 0:
        return -1
    if step > UNR_MAX_ABS_VAL or step < -UNR_MAX_ABS_VAL:
        return -1
    # 只展开「体里还套着循环」的外层循环（循环体内部子图有环）。
    color: list[int] = ir_zero_list(nb)
    has_inner: int = 0
    b = 0
    while b < nb:
        if has_inner == 1:
            break
        if inbody[b] == 1 and color[b] == 0:
            has_inner = unr_dfs_cycle(f, b, color, inbody)
        b += 1
    if has_inner == 0:
        return -1
    # IV 的起始常量 LO：从 H 的唯一外部前驱往上找「最后一次写 IV」的块。直接前驱必须
    # 真的跳到 H；否则沿「每级唯一前驱」上溯（链上有分叉/遇到头块或体内块就放弃）。
    edge: int = 0
    pinsts0: list[IRInst] = f.blocks[pre].insts
    if len(pinsts0) > 0:
        plast: IRInst = pinsts0[len(pinsts0) - 1]
        if plast.op == "jump":
            pt: list[int] = ir_inst_bb_targets(plast)
            if pt[0] == h:
                edge = 1
        elif plast.op == "branch":
            pt = ir_inst_bb_targets(plast)
            k = 0
            while k < len(pt):
                if pt[k] == h:
                    edge = 1
                k += 1
    if edge == 0:
        return -1
    lo: int = 0
    have_lo: int = 0
    cur: int = pre
    guard: int = 0
    while guard < nb:
        pinsts: list[IRInst] = f.blocks[cur].insts
        it: int = len(pinsts) - 1
        while it >= 0:
            in_ = pinsts[it]
            if in_.op == "store.slot" and unr_slot_index(in_) == iv:
                if len(in_.uses) < 1:
                    return -1
                rl: list[int] = unr_eval_const(f, dblk, dpos, in_.uses[0], 0)
                if rl[0] == 0:
                    return -1
                lo = rl[1]
                have_lo = 1
                break
            it -= 1
        if have_lo == 1:
            break
        qs = preds[cur]
        if len(qs) != 1:
            break
        q = qs[0]
        if q == h or q == cur:
            break
        if inbody[q] == 1:
            break
        cur = q
        guard += 1
    if have_lo == 0:
        return -1
    if lo > UNR_MAX_ABS_VAL or lo < -UNR_MAX_ABS_VAL:
        return -1
    # 循环体内定义的 vreg 不能在循环外使用；全函数不得对 IV 取地址。
    body_dsts: list[int] = []
    b = 0
    while b < nb:
        bi = f.blocks[b].insts
        ii = 0
        while ii < len(bi):
            in_ = bi[ii]
            if in_.op == "slot.addr" and unr_slot_index(in_) == iv:
                return -1
            if inbody[b] == 1 and in_.dst >= 0:
                body_dsts.append(in_.dst)
            ii += 1
        b += 1
    if unr_dsts_only_used_in(f, body_dsts, inbody) == 0:
        return -1
    # 用 i64 精确模拟条件：得到每轮 IV 值与 trip 次数。
    vals: list[int] = []
    cur = lo
    while unr_cond(kind, cur, bound) == 1:
        if len(vals) >= UNR_MAX_TRIP:
            return -1
        vals.append(cur)
        nxt: int = cur + step
        if nxt > UNR_MAX_BOUND or nxt < -UNR_MAX_BOUND:
            return -1
        cur = nxt
    if len(vals) == 0:
        return -1
    # 体积预算。
    body_insts: int = 0
    b = 0
    while b < nb:
        if inbody[b] == 1:
            body_insts += len(f.blocks[b].insts)
        b += 1
    n: int = len(vals)
    if body_insts > UNR_MAX_BODY_INSTS:
        return -1
    if n * body_insts > UNR_MAX_EXPANSION:
        return -1
    fn_insts: int = 0
    b = 0
    while b < len(f.blocks):
        fn_insts += len(f.blocks[b].insts)
        b += 1
    if fn_insts + n * body_insts > UNR_MAX_FUNC_INSTS:
        return -1
    pl.h = h
    pl.iv = iv
    pl.body_entry = body_entry
    pl.exit_block = exit_block
    pl.latch = latch
    pl.kind = kind
    pl.bound = bound
    pl.final_val = cur
    pl.trip = n
    pl.vals = vals
    b = 0
    while b < nb:
        if inbody[b] == 1:
            pl.body.append(b)
        b += 1
    return pre


# 指令 args 里的 %N 全部按 vm 换号（vm[v] < 0 = 不在本份复制范围，保持原号）。
def unr_map_args(args: str, vm: list[int]) -> str:
    out: str = ""
    i: int = 0
    n: int = len(args)
    while i < n:
        c: str = args[i]
        if c == "%":
            j: int = ir_digits_end(args, i + 1)
            v: int = int(args[i + 1:j])
            nv: int = v
            if v >= 0 and v < len(vm):
                if vm[v] >= 0:
                    nv = vm[v]
            out += "%" + str(nv)
            i = j
        else:
            out += c
            i += 1
    return out



# 迭代末尾：下一份入口，最后一份 -> 出口（C++ next_iter）。
def unr_next_iter(k: int, n: int, B0: int, exit_block: int, start: list[int], pos: list[int]) -> int:
    if k + 1 < n:
        return start[k + 1] + pos[B0]
    return exit_block


# 第 k 份里的目标重映射（C++ remap_t）：H -> 下一份入口；体内块 -> 本份对应块；其余保持。
def unr_remap_t(k: int, t: int, n: int, B0: int, h: int, exit_block: int, start: list[int], pos: list[int]) -> int:
    if t < 0:
        return t
    if t == h:
        return unr_next_iter(k, n, B0, exit_block, start, pos)
    if t < len(pos):
        if pos[t] >= 0:
            return start[k] + pos[t]
    return t


# 就地改一条 jump/branch 的目标（arguments 里的条件/其它文本保持原样）。
def unr_set_jump_target(ins: IRInst, t: int) -> None:
    ir_inst_set(ins, -1, 0, "jump", "bb" + str(t))


def unr_set_branch_targets(ins: IRInst, t0: int, t1: int) -> None:
    toks: list[str] = ir_split_top_commas(ins.args)
    ir_inst_set(ins, -1, 0, "branch",
                toks[0] + ", bb" + str(t0) + ", bb" + str(t1))


# 就地改写第 1 份 + 追加第 2..n 份（C++ apply_unroll 逐条对应）。
def unr_apply(f: IRFunc, pl: UnrPlan, pre: int) -> int:
    n: int = pl.trip
    nb: int = len(f.blocks)
    B0: int = pl.body_entry
    body: list[int] = pl.body
    nbody: int = len(body)
    pos: list[int] = ir_minus_list(nb)
    i: int = 0
    while i < nbody:
        pos[body[i]] = i
        i += 1
    # 第 1 份就地改写，第 2..n 份追加到块表末尾；start[k]（k>=1）是第 k 份首块下标。
    start: list[int] = ir_zero_list(n)
    base: int = nb
    k: int = 1
    while k < n:
        start[k] = base
        base += nbody
        k += 1
    nv_orig: int = ir_func_vreg_count(f)
    nv_cur: int = nv_orig
    clones: list[IRBlock] = []
    k = 1
    while k < n:
        # vreg 映射按「份」建：循环体里跨块使用的 vreg 必须映射到同一份的新号。
        # C++ `vm.emplace(dst, size); vreg_ty.push_back(ty)`：重复定义时 emplace 不插入
        # 但 push_back 仍执行 —— 每出现一个 dst 就消耗一个 vreg 号，这里照搬。
        vm: list[int] = ir_minus_list(nv_orig)
        i = 0
        while i < nbody:
            insts: list[IRInst] = f.blocks[body[i]].insts
            ii: int = 0
            while ii < len(insts):
                d: int = insts[ii].dst
                if d >= 0:
                    if d < nv_orig:
                        if vm[d] < 0:
                            vm[d] = nv_cur
                    nv_cur += 1
                ii += 1
            i += 1
        i = 0
        while i < nbody:
            b: int = body[i]
            src: list[IRInst] = f.blocks[b].insts
            out_insts: list[IRInst] = []
            ii = 0
            while ii < len(src):
                s: IRInst = src[ii]
                ii += 1
                if s.op == "store.slot" and unr_slot_index(s) == pl.iv:
                    continue
                if s.op == "load.slot" and unr_slot_index(s) == pl.iv:
                    d2: int = s.dst
                    if d2 >= 0 and d2 < nv_orig:
                        if vm[d2] >= 0:
                            d2 = vm[d2]
                    out_insts.append(unr_inst("const.int", d2, 0, str(pl.vals[k]), s.typ, s.line, s.origin))
                    continue
                ins: IRInst = ir_inst_clone(s)
                if ins.dst >= 0 and ins.dst < nv_orig:
                    if vm[ins.dst] >= 0:
                        ins.dst = vm[ins.dst]
                if ins.op == "jump":
                    jt: list[int] = ir_inst_bb_targets(s)
                    nt: int = unr_remap_t(k, jt[0], n, B0, pl.h, pl.exit_block,
                                          start, pos)
                    unr_set_jump_target(ins, nt)
                elif ins.op == "branch":
                    bt: list[int] = ir_inst_bb_targets(s)
                    nt0: int = unr_remap_t(k, bt[0], n, B0, pl.h, pl.exit_block,
                                           start, pos)
                    nt1: int = unr_remap_t(k, bt[1], n, B0, pl.h, pl.exit_block,
                                           start, pos)
                    toks: list[str] = ir_split_top_commas(unr_map_args(s.args, vm))
                    ir_inst_set(ins, -1, 0, "branch",
                                toks[0] + ", bb" + str(nt0) + ", bb" + str(nt1))
                else:
                    ins.args = unr_map_args(s.args, vm)
                    ir_inst_refresh(ins)
                out_insts.append(ins)
            clones.append(IRBlock(0, f.blocks[b].name + ".u" + str(k), out_insts))
            i += 1
        k += 1
    # 第 1 份就地改写：load IV -> const(vals[0])、删 IV 写、jump/branch H -> 下一份入口。
    i = 0
    while i < nbody:
        b = body[i]
        insts2: list[IRInst] = f.blocks[b].insts
        ii = 0
        while ii < len(insts2):
            if insts2[ii].op == "load.slot" and unr_slot_index(insts2[ii]) == pl.iv:
                ir_inst_set(insts2[ii], insts2[ii].dst, 0, "const.int",
                            str(pl.vals[0]))
            ii += 1
        keep: list[IRInst] = []
        ii = 0
        while ii < len(insts2):
            if not (insts2[ii].op == "store.slot" and
                    unr_slot_index(insts2[ii]) == pl.iv):
                keep.append(insts2[ii])
            ii += 1
        f.blocks[b].insts = keep
        insts2 = f.blocks[b].insts
        if len(insts2) > 0:
            last: IRInst = insts2[len(insts2) - 1]
            ni0: int = unr_next_iter(0, n, B0, pl.exit_block, start, pos)
            if last.op == "jump":
                jt = ir_inst_bb_targets(last)
                if jt[0] == pl.h:
                    unr_set_jump_target(last, ni0)
            elif last.op == "branch":
                bt = ir_inst_bb_targets(last)
                nt0 = bt[0]
                nt1 = bt[1]
                chg: int = 0
                if nt0 == pl.h:
                    nt0 = ni0
                    chg = 1
                if nt1 == pl.h:
                    nt1 = ni0
                    chg = 1
                if chg == 1:
                    unr_set_branch_targets(last, nt0, nt1)
        i += 1
    # 追加快照。
    i = 0
    while i < len(clones):
        f.blocks.append(clones[i])
        i += 1
    # 前驱 pre 的边指向第一份入口（第一份就地，入口下标仍是 B0）。
    pinsts: list[IRInst] = f.blocks[pre].insts
    if len(pinsts) > 0:
        plast = pinsts[len(pinsts) - 1]
        if plast.op == "jump":
            jt = ir_inst_bb_targets(plast)
            if jt[0] == pl.h:
                unr_set_jump_target(plast, B0)
        elif plast.op == "branch":
            bt = ir_inst_bb_targets(plast)
            nt0 = bt[0]
            nt1 = bt[1]
            chg = 0
            if nt0 == pl.h:
                nt0 = B0
                chg = 1
            if nt1 == pl.h:
                nt1 = B0
                chg = 1
            if chg == 1:
                unr_set_branch_targets(plast, nt0, nt1)
    # 循环外仍读 IV 时，正常出口补 `IV = final`（保留循环后变量值；无读者时后续
    # drop_dead_slot_stores 删掉）。
    outside_read: int = 0
    b = 0
    while b < nb:
        if outside_read == 1:
            break
        if b != pl.h and pos[b] < 0:
            insts3: list[IRInst] = f.blocks[b].insts
            ii = 0
            while ii < len(insts3):
                if insts3[ii].op == "load.slot" and unr_slot_index(insts3[ii]) == pl.iv:
                    outside_read = 1
                    break
                ii += 1
        b += 1
    if outside_read == 1:
        if pl.exit_block >= 0 and pl.exit_block < nb:
            e_insts: list[IRInst] = f.blocks[pl.exit_block].insts
            fd: int = nv_cur
            nv_cur += 1
            c_ins: IRInst = unr_inst("const.int", fd, 0, str(pl.final_val),
                                     f.slot_tys[pl.iv], 0)
            st_ins: IRInst = unr_inst("store.slot", -1, 0,
                                      "s" + str(pl.iv) + ", %" + str(fd), "", 0)
            e_insts.insert(0, c_ins)
            e_insts.insert(1, st_ins)
    return 1


# 便宜的候选扫描（以 branch 结尾且前一条是 cmp 的块）：一个都没有就直接返回，不建全局表。
def unr_has_header_candidate(f: IRFunc) -> int:
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        n: int = len(insts)
        if n >= 3:
            if insts[n - 1].op == "branch":
                op: str = insts[n - 2].op
                if len(op) >= 4 and op[0:4] == "cmp.":
                    return 1
        bi += 1
    return 0


# 单函数展开驱动（C++ unroll_const_loops）：每轮重建 defs/preds，找到一个可展开循环就
# apply 并进入下一轮（新展开的体内循环也是候选）。返回展开的循环个数。
def unr_unroll_function(f: IRFunc) -> int:
    if ir_func_has_handlers(f) == 1:
        return 0
    if unr_is_generator(f) == 1:
        return 0
    count: int = 0
    rnd: int = 0
    while rnd < UNR_MAX_ROUNDS:
        nb: int = len(f.blocks)
        if nb < 3:
            break
        if unr_has_header_candidate(f) == 0:
            break
        defs: list[list[int]] = unr_defs_build(f)
        dblk: list[int] = defs[0]
        dpos: list[int] = defs[1]
        preds: list[list[int]] = unr_build_preds(f)
        did: int = 0
        h: int = 1
        while h < nb:
            if did == 1:
                break
            insts: list[IRInst] = f.blocks[h].insts
            nh: int = len(insts)
            if nh < 3 or insts[nh - 1].op != "branch":
                h += 1
                continue
            pl: UnrPlan = UnrPlan()
            inbody: list[int] = ir_zero_list(nb)
            pre: int = unr_analyze(f, h, dblk, dpos, preds, pl, inbody)
            if pre < 0:
                h += 1
                continue
            did = unr_apply(f, pl, pre)
            count += 1
            h += 1
        if did == 0:
            break
        rnd += 1
    return count


# pass 入口（名字与 C++ PASS-ORDER #9 一致；注册见 ir_model.IR_PASS_ORDER / ir_run_pass）。
# 返回 [folded, branch_folded, deleted, changed_funcs]（opt_pipe 只消费最后一元素）。
def opt_pass_unroll_const_loops(m: IRModule) -> list[int]:
    changed: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: int = unr_unroll_function(m.funcs[fi])
        if r > 0:
            changed += 1
            UNR_STATS[0] += r
        fi += 1
    UNR_STATS[1] += changed
    return [0, 0, 0, changed]
