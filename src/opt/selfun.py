# ── T-OPT：self_unroll 移植（C++ cpp-final:src/opt/inline.cpp 的 self_unroll_function）──
#
# C++ PASS-ORDER #5（inline#1/rewrite_direct_calls/inline#2 之后、exc_direct 之前）：
# 纯标量自递归单层展开（fib 形态）。判据（全结构性）：
#   * 函数 ≤3 块（layer=1）/ ≤12 块（layer=2）、≤24 条（layer=2: ≤96）、自调用点 ≤2（≤4），
#     n*sites ≤64（≤384）；
#   * 返回类型/全部槽/全部形参都是 int|bool（C++ TyKind::Int/Bool；定宽整数是别的 kind），
#     形参槽号 >= 0；
#   * 除自调用点外，函数体只允许 LoadSlot/StoreSlot/ConstInt/Bin/Un/Cmp/Convert/Branch/
#     Jump/Return（白名单外的任何指令 = 可能抛异常/有副作用/闭包/生成器形态，整函数跳过）；
#   * 自调用点必须先 dce_function 清掉死指令（rewrite_direct_calls 留下的死 load.global
#     在末尾 fold 才删；不清会让白名单扫描看到已死指令）。
# 变换：对每个自调用点用「展开前快照」内联一层（复用 opt_inline.py 的 inl_at_nv）；
# 快照里的递归调用保留为 call（常规内联对递归 callee 本就跳过）。倒序处理调用点，
# 前面位点的下标不受块插入/尾部搬移影响。layer=2（此后默认 2 层）对已单层展开的
# 函数再展开一层（界放宽）。
#
# 文本层差异（与 opt_inline.py 头注释 §文本层口径同约定）：C++ 的 is_generator /
# env_slot>=0 / eh_regions 非空三个内部 flag 文本不可见 —— 用白名单（gen.*/closure 指令
# 不在白名单）+ ir_func_has_handlers/inl_has_eh 覆盖；canonical 可解析 IR 上判据等价。
# 门控：PYADAMAS_SELF_UNROLL_LAYERS 显式 =1 的逃生门 pa 未接线（无 env），固定默认 2 层。
# 拼接顺序：opt_inline.py 之后（复用 inl_at_nv/inl_callee_facts/INL_* 状态）。

# [unrolled_funcs, sites, changed_funcs]

# C++ self_unroll_layers() 默认 2（PYADAMAS_SELF_UNROLL_LAYERS 未设）；pa 无 env 读数接口。
SU_LAYERS: int = 2

SU_SCALAR_NAMES: list[str] = ["int", "bool"]
SU_FIXED_NAMES: list[str] = ["i8", "i16", "i32", "u8", "u16", "u32", "u64"]
SU_SAFE_FLOAT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul"]
SU_SAFE_INT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and", "bin.or",
                               "bin.xor"]
# C++ inst_is_pure 的无副作用白名单（文本 op 面）；bin/convert 另按类型判。
SU_PURE_LITERAL: list[str] = [
    "const.int", "const.float", "const.str", "const.big", "const.none",
    "func.addr", "func.code", "mov", "load.slot", "load.global",
    "un.neg", "un.pos", "un.bitnot", "un.not",
    "cmp.lt", "cmp.le", "cmp.gt", "cmp.ge", "cmp.eq", "cmp.ne",
    "len", "index.get.unchecked", "field.get",
]

# C++ self_unroll 体内白名单（IrOp 级 switch；bin./un./cmp. 全种类都算）。
SU_BODY_WL: list[str] = ["load.slot", "store.slot", "const.int", "convert",
                        "branch", "jump", "return"]


# C++ inst_is_pure（cpp-final:src/opt/fold.cpp）：DCE 删死指令的纯性判定。fn=nullptr 口径：
# convert 目标 Int 保守算可能抛 -> 不纯；Bool/定宽/float 目标纯；str/complex 不纯。
def su_inst_pure(ins: IRInst) -> int:
    op: str = ins.op
    if ir_op_in(SU_PURE_LITERAL, op) == 1:
        return 1
    if len(op) >= 4 and op.startswith("bin."):
        t: str = ins.typ
        if t == "str" or t == "complex":
            return 0
        if t == "float":
            return ir_op_in(SU_SAFE_FLOAT_BINS, op)
        return ir_op_in(SU_SAFE_INT_BINS, op)
    if op == "convert":
        t = ins.typ
        if t == "" or t == "int" or t == "str":
            return 0
        if ir_op_in(SU_FIXED_NAMES, t) == 1 or t == "float" or t == "bool":
            return 1
        return 0
    return 0


# C++ self_unroll 白名单：只允许上表 + bin.*/un.*/cmp.*。
def su_body_ok(op: str) -> bool:
    if ir_op_in(SU_BODY_WL, op) == 1:
        return True
    if len(op) >= 4 and op.startswith("bin."):
        return True
    if len(op) >= 3 and op.startswith("un."):
        return True
    if len(op) >= 4 and op.startswith("cmp."):
        return True
    return False


def su_copy_ints(src: list[int]) -> list[int]:
    res: list[int] = []
    i: int = 0
    while i < len(src):
        res.append(src[i])
        i += 1
    return res


# C++ dce_function 逐条移植（nv = fn.vreg_ty.size() 口径 -> ir_func_vreg_count，
# meta 就绪时含幽灵 vreg，与 C++ 一致；计数精确递减，一趟删到不动点）。
def su_dce(f: IRFunc) -> int:
    nv: int = ir_func_vreg_count(f)
    ud: IRUseDef = ir_func_use_def(f)
    uses: list[int] = su_copy_ints(ud.uses)
    deleted: int = 0
    changed: bool = True
    while changed:
        changed = False
        bi: int = 0
        while bi < len(f.blocks):
            keep: list[IRInst] = []
            insts: list[IRInst] = f.blocks[bi].insts
            ii: int = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                dead: bool = False
                if ins.dst >= 0:
                    if ins.dst >= nv or uses[ins.dst] == 0:
                        if su_inst_pure(ins) == 1:
                            dead = True
                if dead:
                    q: int = 0
                    while q < len(ins.uses):
                        u: int = ins.uses[q]
                        if u >= 0 and u < nv:
                            uses[u] -= 1
                        q += 1
                    deleted += 1
                    changed = True
                else:
                    keep.append(ins)
                ii += 1
            f.blocks[bi].insts = keep
            bi += 1
    return deleted


# IRFunction 深拷贝（C++ `IRFunction snap = fn;`；inline_at 读 callee 的同时改 fn）。
def su_clone_func(f: IRFunc) -> IRFunc:
    blocks: list[IRBlock] = []
    bi: int = 0
    while bi < len(f.blocks):
        b: IRBlock = f.blocks[bi]
        insts: list[IRInst] = []
        ii: int = 0
        while ii < len(b.insts):
            insts.append(ir_inst_clone(b.insts[ii]))
            ii += 1
        blocks.append(IRBlock(b.number, b.name, insts))
        bi += 1
    params: list[IRParam] = []
    pi: int = 0
    while pi < len(f.params):
        params.append(IRParam(f.params[pi].slot, f.params[pi].ty))
        pi += 1
    slots: list[str] = []
    si: int = 0
    while si < len(f.slot_tys):
        slots.append(f.slot_tys[si])
        si += 1
    g: IRFunc = IRFunc(f.index, f.label, f.ret, params, slots, blocks)
    g.vreg_size = f.vreg_size
    g.handler_flag = f.handler_flag
    return g


# 单函数单层：C++ self_unroll_function(fi, layer) 逐条移植；返回 1 = 展开了。
def su_function(work: InlineWork, m: IRModule, fi: int, layer: int) -> bool:
    f: IRFunc = m.funcs[fi]
    # C++ 前置 flag（文本不可见的 is_generator/env_slot 由白名单覆盖；eh 面兜底）。
    if ir_func_has_handlers(f) == 1:
        return False
    if inl_has_eh(f) == 1:
        return False
    max_blocks: int = 12
    max_sites: int = 4
    max_inst: int = 96
    max_growth: int = 384
    if layer < 2:
        max_blocks = 3
        max_sites = 2
        max_inst = 24
        max_growth = 64
    if len(f.blocks) == 0 or len(f.blocks) > max_blocks:
        return False
    # rewrite_direct_calls 留下的死 load.global 在末尾 fold 才 DCE；先清一遍再扫白名单。
    su_dce(f)
    n: int = inl_func_inst_count(f)
    if n > max_inst:
        return False
    if ir_op_in(SU_SCALAR_NAMES, f.ret) == 0:
        return False
    s: int = 0
    while s < len(f.slot_tys):
        if ir_op_in(SU_SCALAR_NAMES, f.slot_tys[s]) == 0:
            return False
        s += 1
    p: int = 0
    while p < len(f.params):
        pr: IRParam = f.params[p]
        if ir_op_in(SU_SCALAR_NAMES, pr.ty) == 0 or pr.slot < 0:
            return False
        p += 1
    # 收集自调用点；白名单外的任何指令 -> 整函数跳过（同 C++ switch default）。
    site_bi: list[int] = []
    site_ii: list[int] = []
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "call.direct" and bce_direct_idx(ins) == fi:
                if len(inl_call_args(ins)) != len(f.params):
                    return False
                site_bi.append(bi)
                site_ii.append(ii)
                ii += 1
                continue
            if not su_body_ok(ins.op):
                return False
            ii += 1
        bi += 1
    sites: int = len(site_bi)
    if sites == 0 or sites > max_sites:
        return False
    if n * sites > max_growth:
        return False
    # 快照先于一切改写；自内联必须解耦（C++ IRFunction snap = fn）。
    snap_nv: int = work.nv[fi]
    snap: IRFunc = su_clone_func(f)
    facts: tuple[list[int], list[int], list[int], int] = inl_callee_facts(snap, snap_nv)
    k: int = sites - 1
    while k >= 0:
        bi = site_bi[k]
        ii = site_ii[k]
        call: IRInst = ir_inst_clone(f.blocks[bi].insts[ii])
        inl_at_nv(work, f, fi, bi, ii, snap, fi, call, facts, snap_nv)
        k -= 1
    m.stats.self_unroll[1] += sites
    return True


# 模块级 pass 入口（ir_run_pass 的 "self_unroll" dispatch）：
# layer=1 命中后再跑 layer 2..SU_LAYERS（C++默认 2 层；层失败即停）。
def opt_pass_self_unroll(m: IRModule) -> list[int]:
    work: InlineWork = inl_prepare(m, 0)
    nf: int = len(m.funcs)
    sites0: int = m.stats.self_unroll[1]
    unrolled: int = 0
    changed: int = 0
    fi = 0
    while fi < nf:
        if su_function(work, m, fi, 1):
            unrolled += 1
            layer: int = 2
            while layer <= SU_LAYERS:
                if not su_function(work, m, fi, layer):
                    break
                unrolled += 1
                layer += 1
            changed += 1
        fi += 1
    m.stats.self_unroll[0] += unrolled
    m.stats.self_unroll[2] += changed
    res: list[int] = [unrolled, m.stats.self_unroll[1] - sites0, changed]
    return res


# 门控入口（文本 -> 文本）：--opt=self_unroll / --opt=inline,self_unroll。
def opt_selfun_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_self_unroll(m)
    return ir_emit_text(m)


def opt_selfun_report(stats: OptStats) -> str:
    return ("opt=self_unroll unrolled=" + str(stats.self_unroll[0]) +
            " sites=" + str(stats.self_unroll[1]) +
            " changed_funcs=" + str(stats.self_unroll[2]))
