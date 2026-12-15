# ── R49 ILV：仿射 IV 版本化（C++ src/opt/intloop_bce_ilv.cpp 的 pa 移植）──
#
# 移植来源：`src/opt/intloop_bce_ilv.cpp` 的 `version_bounds_affine_loop`（bit1 ILV，
# C++ PYADAMAS_LOOP_OPT&2 门控）**默认旧守卫路径**（ext 关闭形态）+
# `src/opt/intloop_bce.cpp` 的入口驱动 `version_bounds_affine_function`。依赖的分析
# 直接复用 opt_bce.py 的同源移植（C++ 里是同一组函数，逐字节对拍已验）：
#   bce_cfg = il_build_cfg、bce_dom = il_compute_dom、
#   bce_loop_op_safe = il_loop_op_safe、bce_shape_inert = shape_inert_functions。
#
# 语义（单最内层循环）：`for v in range(bound)`（单 IV、初值 0、步长 +1、bound 循环
# 不变），体内下标 `idx = coefficient*IV + off`（旧路径 coefficient 只能是 -1/0/1，
# off/off2 是循环外定义且支配头块的不变量），且循环体含「形状不变直接调用」、
# 全部检查型 store 都是候选。入口守卫（off>=0 / 回绕 / max<len / kind==0）通过 →
# 走 unchecked 克隆循环体；不通过 → 原检查循环（守卫失败边 = 回退冷路径）。克隆是
# 纯复制 + 候选 op 翻 index.get/index.set.unchecked，不外提、不重定向。
#
# 门控：pa_compiler --opt=ilv = **LICM→ILV**（契约写死前置：ILV 单独在 canonical -O0
# IR 上 0 命中，必须 LICM 先把不变偏移/基址提出；与 C++ 受控链 oracle `li` 逐字节
# 对拍）；--opt=all = fold → licm → ilv → bce（与 C++ 固定 pass 相对顺序一致：
# ILV 早于 loop_bound_bce）。默认路径（不加 --opt）零调用、产物逐字节不变。
#
# 未移植（显式记录）：C++ 的 R2b 扩展路径（PYADAMAS_BCE=1，ext）与 GUARD_SPEC 克隆
# （PYADAMAS_GUARD_SPEC/_ENTRY）——两者都在 C++ 侧是 opt-in/非默认形态；本文件只
# 覆盖默认旧守卫路径，因此与默认环境 oracle 逐字节可比。ext 如需启用，在 ilv_loop
# 内按 C++ 的 ext 分支补（本轮不做）。
#
# 拼接顺序（tools/selfhost_manifest.py）：lower -> ir -> opt -> pc；opt 组内
# opt_fold.py -> opt_licm.py -> opt_bce.py -> opt_ilv.py（ILV 依赖 bce_* 分析）。

# 统计：[loops, checks, clones, changed_funcs]（pa 无 global 语句，靠 list 原地改；与
# opt_fold/opt_licm/opt_bce 的 STATS 同约定）。opt_pass_ilv 每调用一次累加一次。


# 构造一条新 IR 指令（line=0 = dump 不写 @N；守卫/克隆专用）。
def ilv_inst(op: str, dst: int, args: str, typ: str) -> IRInst:
    ins: IRInst = IRInst()
    ins.op = op
    ins.dst = dst
    ins.args = args
    ins.typ = typ
    ins.line = 0
    ins.uses = ir_vregs_in(args)
    return ins


def ilv_str_in(tab: list[str], s: str) -> int:
    i: int = 0
    while i < len(tab):
        if tab[i] == s:
            return 1
        i += 1
    return 0


def ilv_int_in(tab: list[int], v: int) -> int:
    i: int = 0
    while i < len(tab):
        if tab[i] == v:
            return 1
        i += 1
    return 0


# 升序去重插入（C++ std::set<int> 的 pa 面：kind 守卫按槽号升序发射）。
def ilv_sorted_insert(tab: list[int], v: int) -> None:
    i: int = 0
    while i < len(tab):
        if tab[i] == v:
            return
        if tab[i] > v:
            tab.insert(i, v)
            return
        i += 1
    tab.append(v)


# args 文本里的 vreg 重映射（clone 的 a/b/c/args 重映射的 pa 文本等价物：
# canonical IR 的 args 里 "%N" 只可能是操作数；bb/g/s/# 等前缀不会被误改）。
def ilv_remap_text(s: str, vmap: list[int], nv: int) -> str:
    out: str = ""
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c == "%":
            j: int = ir_digits_end(s, i + 1)
            if j == i + 1:
                raise ValueError("opt_ilv: % without vreg digits: " + s)
            r: int = int(s[i + 1:j])
            if r >= 0 and r < nv and vmap[r] >= 0:
                r = vmap[r]
            out += "%" + str(r)
            i = j
        else:
            out += c
            i += 1
    return out


# 存储值静态写入种类（C++ ILV store_hk 与 codegen idx_store_heap_kind 同口径）：
# 0 非堆标量 / 1 堆 / 2 unknown / 4 float（非堆 double）。
def ilv_store_hk(vt: list[str], nv: int, v: int) -> int:
    ct: str = ""
    if v >= 0 and v < nv:
        ct = vt[v]
    if ct == "float":
        return 4
    if bce_ty_heap(ct) == 1:
        return 1
    if ct == "" or ct == "unknown":
        return 2
    return 0


# 含 eh.* = 受保护区（C++ ILV 入口对 has_handlers/is_generator/eh_regions 整函数跳过；
# canonical IR 的 pa 面判据与 opt_bce 相同）。
def ilv_has_eh(f: IRFunc) -> int:
    b: int = 0
    while b < len(f.blocks):
        insts: list[IRInst] = f.blocks[b].insts
        k: int = 0
        while k < len(insts):
            op: str = insts[k].op
            if op == "eh.begin" or op == "eh.end" or op == "eh.landing.pad":
                return 1
            k += 1
        b += 1
    return 0


# 单循环分析的只读上下文（C++ version_bounds_affine_loop 里的 defs/槽表 + 递归判据）。
# 构造时一次性扫全函数：定义表、槽写/取地址事实；之后只读。
class IlvCtx:
    # 显式字段声明（pa 的类 lowering 只对「显式字段」建模任意初始化调用；隐式
    # 字段的初值只支持常量/形参/局部名/类构造，见 lower_import.py 的 imp_rhs_ty）。
    f: IRFunc
    h: int
    in_loop: list[int]
    dom: list[list[int]]
    iv_slot: int
    nv: int
    ns: int
    def_blk: list[int]
    def_pos: list[int]
    ndefs: list[int]
    slot_addr: list[int]
    slot_stores_loop: list[int]
    slot_stores_out: list[int]
    slot_store_out_block: list[int]
    slot_store_out_val: list[int]
    slot_store_loop_block: list[int]
    slot_store_loop_pos: list[int]
    slot_store_loop_val: list[int]
    is_iv_copy: list[int]

    def __init__(self, f: IRFunc, h: int, in_loop: list[int],
                 dom: list[list[int]]) -> None:
        self.f: IRFunc = f
        self.h: int = h
        self.in_loop: list[int] = in_loop
        self.dom: list[list[int]] = dom
        self.iv_slot: int = -1
        nv: int = ir_func_vreg_count(f)
        ns: int = len(f.slot_tys)
        self.nv: int = nv
        self.ns: int = ns
        self.def_blk: list[int] = ir_minus_list(nv)
        self.def_pos: list[int] = ir_minus_list(nv)
        self.ndefs: list[int] = ir_zero_list(nv)
        self.slot_addr: list[int] = ir_zero_list(ns)
        self.slot_stores_loop: list[int] = ir_zero_list(ns)
        self.slot_stores_out: list[int] = ir_zero_list(ns)
        self.slot_store_out_block: list[int] = ir_minus_list(ns)
        self.slot_store_out_val: list[int] = ir_minus_list(ns)
        self.slot_store_loop_block: list[int] = ir_minus_list(ns)
        self.slot_store_loop_pos: list[int] = ir_minus_list(ns)
        self.slot_store_loop_val: list[int] = ir_minus_list(ns)
        self.is_iv_copy: list[int] = ir_zero_list(ns)
        b: int = 0
        while b < len(f.blocks):
            insts: list[IRInst] = f.blocks[b].insts
            k: int = 0
            while k < len(insts):
                ins: IRInst = insts[k]
                if ins.dst >= 0 and ins.dst < nv:
                    self.ndefs[ins.dst] += 1
                    self.def_blk[ins.dst] = b
                    self.def_pos[ins.dst] = k
                if ins.op == "slot.addr":
                    sa: int = bce_slot_index(ins)
                    if sa >= 0 and sa < ns:
                        self.slot_addr[sa] = 1
                if ins.op == "store.slot":
                    ss: int = bce_slot_index(ins)
                    if ss >= 0 and ss < ns:
                        if in_loop[b] == 1:
                            self.slot_stores_loop[ss] += 1
                            self.slot_store_loop_block[ss] = b
                            self.slot_store_loop_pos[ss] = k
                            if len(ins.uses) >= 1:
                                self.slot_store_loop_val[ss] = ins.uses[0]
                        else:
                            self.slot_stores_out[ss] += 1
                            self.slot_store_out_block[ss] = b
                            if len(ins.uses) >= 1:
                                self.slot_store_out_val[ss] = ins.uses[0]
                k += 1
            b += 1

    # 单定义 vreg 的定义指令（无效 = 空指令）。
    def def_ins(self, v: int) -> IRInst:
        return bce_def_ins(self.f, self.def_blk, self.def_pos, self.ndefs,
                           self.nv, v)

    # v 是否单定义且为 loop 外定义、支配头块的循环不变量（C++ invariant_v）。
    def invariant_v(self, v: int) -> int:
        if v < 0 or v >= self.nv or self.ndefs[v] != 1:
            return 0
        db: int = self.def_blk[v]
        if self.in_loop[db] == 1:
            return 0
        return self.dom[self.h][db]

    # v 是否单定义且为 const.int want（C++ const_val）。
    def const_val(self, v: int, want: int) -> int:
        if v < 0 or v >= self.nv or self.ndefs[v] != 1:
            return 0
        d: IRInst = self.def_ins(v)
        if d.op != "const.int":
            return 0
        if ir_parse_int_text(d.args, "opt_ilv const.int") != want:
            return 0
        return 1

    # v 是否单定义且为 const.int；返回 [ok, value]。
    def const_any(self, v: int) -> list[int]:
        if v < 0 or v >= self.nv or self.ndefs[v] != 1:
            return [0, 0]
        d: IRInst = self.def_ins(v)
        if d.op != "const.int":
            return [0, 0]
        return [1, ir_parse_int_text(d.args, "opt_ilv const.int")]

    # v 是否单定义且定义为「所在块 lb 的 load.slot iv_slot」（C++ is_iv_load）。
    def is_iv_load(self, v: int, lb: int, iv_slot: int) -> int:
        if v < 0 or v >= self.nv or self.ndefs[v] != 1:
            return 0
        if self.def_blk[v] != lb:
            return 0
        d: IRInst = self.def_ins(v)
        if d.op != "load.slot":
            return 0
        if bce_slot_index(d) != iv_slot:
            return 0
        return 1

    # off 必须守卫时已有定义：循环外单定义且支配头块（C++ off_ok）。
    def off_ok(self, v: int) -> int:
        if v < 0:
            return 1
        return self.invariant_v(v)

    # 仿射式分析（C++ affine）：返回 [ok, coeff, off, off2]；
    # 只认 IV+off / off 两种形状（coeff ∈ {-1,0,1}，off/off2 = -1 表示无）。
    def affine(self, v: int, depth: int) -> list[int]:
        if v < 0:
            return [1, 0, -1, -1]
        if v >= self.nv or self.ndefs[v] != 1 or depth > 8:
            return [0, 0, -1, -1]
        d: IRInst = self.def_ins(v)
        db: int = self.def_blk[v]
        if d.op == "const.int":
            return [1, 0, v, -1]
        if self.in_loop[db] == 0:
            if self.dom[self.h][db] == 1:
                return [1, 0, v, -1]
            return [0, 0, -1, -1]
        if d.op == "load.slot":
            si: int = bce_slot_index(d)
            if si >= 0 and si < self.ns and self.is_iv_copy[si] == 1:
                return [1, 1, -1, -1]
        if d.op == "mov":
            return self.affine(d.uses[0], depth + 1)
        if d.op == "bin.add" or d.op == "bin.sub":
            if len(d.uses) < 2:
                return [0, 0, -1, -1]
            x: list[int] = self.affine(d.uses[0], depth + 1)
            y: list[int] = self.affine(d.uses[1], depth + 1)
            if x[0] == 0 or y[0] == 0:
                return [0, 0, -1, -1]
            sub: int = 0
            if d.op == "bin.sub":
                sub = 1
            # Offsets are summed, never subtracted. Only subtract a bare +IV.
            if sub == 1:
                if x[1] != 0 or y[1] != 1 or y[2] >= 0 or y[3] >= 0:
                    return [0, 0, -1, -1]
                return [1, -1, x[2], x[3]]
            nc: int = x[1] + y[1]
            if nc < -1 or nc > 1:
                return [0, 0, -1, -1]
            o1: int = x[2]
            o2: int = x[3]
            if y[2] >= 0:
                if o1 < 0:
                    o1 = y[2]
                elif o2 < 0:
                    o2 = y[2]
            if y[3] >= 0:
                if o1 < 0:
                    o1 = y[3]
                elif o2 < 0:
                    o2 = y[3]
            # Do not silently discard the third offset.
            if (x[3] >= 0 and y[2] >= 0) or (x[2] >= 0 and y[3] >= 0):
                return [0, 0, -1, -1]
            if o1 >= 0 and o1 == o2:
                return [0, 0, -1, -1]
            if self.off_ok(o1) == 0 or self.off_ok(o2) == 0:
                return [0, 0, -1, -1]
            return [1, nc, o1, o2]
        return [0, 0, -1, -1]

    # 副本槽的写必须支配读到它的 load（C++ iv_dom_ok）。注意 IV 槽本身要求同块
    # 且读在写前；跨块保守拒绝。
    def iv_dom_ok(self, v: int, depth: int) -> int:
        if v < 0 or depth > 12:
            return 1
        if v >= self.nv or self.ndefs[v] != 1:
            return 0
        d: IRInst = self.def_ins(v)
        db: int = self.def_blk[v]
        if self.in_loop[db] == 0:
            return 1
        if d.op == "load.slot":
            si: int = bce_slot_index(d)
            if si >= 0 and si < self.ns and self.is_iv_copy[si] == 1:
                sb: int = self.slot_store_loop_block[si]
                sp: int = self.slot_store_loop_pos[si]
                if sb < 0 or sp < 0:
                    return 0
                if si == self.iv_slot:
                    if sb == db and self.def_pos[v] < sp:
                        return 1
                    return 0
                if sb != db:
                    return self.dom[db][sb]
                if sp < self.def_pos[v]:
                    return 1
                return 0
        if d.op == "mov":
            return self.iv_dom_ok(d.uses[0], depth + 1)
        if d.op == "bin.add" or d.op == "bin.sub":
            if len(d.uses) < 2:
                return 0
            if self.iv_dom_ok(d.uses[0], depth + 1) == 0:
                return 0
            return self.iv_dom_ok(d.uses[1], depth + 1)
        return 1

    # 候选（coeff==1）的 IV 副本支配检查（C++ 候选收集里的 dom_check）：
    # 同块读必须早于写、跨块写块必须支配 load 块。
    def dom_check(self, v: int, depth: int) -> int:
        if v < 0 or depth > 8:
            return 1
        if v >= self.nv or self.ndefs[v] != 1:
            return 0
        d: IRInst = self.def_ins(v)
        db: int = self.def_blk[v]
        if self.in_loop[db] == 0:
            return 1
        if d.op == "load.slot":
            si: int = bce_slot_index(d)
            if si >= 0 and si < self.ns:
                if self.is_iv_copy[si] == 1 and si != self.iv_slot:
                    sb: int = self.slot_store_loop_block[si]
                    sp: int = self.slot_store_loop_pos[si]
                    if sb < 0 or sp < 0:
                        return 0
                    if sb != db:
                        if self.dom[db][sb] == 0:
                            return 0
                    elif sp >= self.def_pos[v]:
                        return 0
                return 1
        if d.op == "mov":
            return self.dom_check(d.uses[0], depth + 1)
        if d.op == "bin.add" or d.op == "bin.sub":
            if len(d.uses) < 2:
                return 0
            if self.dom_check(d.uses[0], depth + 1) == 0:
                return 0
            return self.dom_check(d.uses[1], depth + 1)
        return 1

    # 副本槽链（C++ 的 is_iv_copy 不动点）：T 体内唯一写 ← load.slot(IV 或已知副本)。
    def build_iv_copy(self, iv_slot: int) -> None:
        self.iv_slot = iv_slot
        self.is_iv_copy = ir_zero_list(self.ns)
        self.is_iv_copy[iv_slot] = 1
        chg: int = 1
        while chg == 1:
            chg = 0
            s: int = 0
            while s < self.ns:
                if self.is_iv_copy[s] == 0 and self.slot_addr[s] == 0 and self.slot_stores_loop[s] == 1:
                    if bce_ty_int(self.f.slot_tys[s]) == 1:
                        sv: int = self.slot_store_loop_val[s]
                        if sv >= 0 and sv < self.nv and self.ndefs[sv] == 1:
                            d: IRInst = self.def_ins(sv)
                            if d.op == "load.slot":
                                si: int = bce_slot_index(d)
                                if si >= 0 and si < self.ns:
                                    if self.slot_store_loop_block[s] == self.def_blk[sv]:
                                        if self.is_iv_copy[si] == 1:
                                            self.is_iv_copy[s] = 1
                                            chg = 1
                s += 1


# 守卫发射器（C++ gcompute/alloc_v 的 pa 面）：vreg 分配序必须与 C++ 完全一致
# （先 clone vmap、再 zero/one/bound_m1、再逐候选 len/base/max/min、最后 cmp）。
class IlvEmit:
    f: IRFunc
    nv_cur: int
    gcompute: list[IRInst]

    def __init__(self, f: IRFunc, nv: int) -> None:
        self.f: IRFunc = f
        self.nv_cur: int = nv
        self.gcompute: list[IRInst] = []

    def alloc(self, typ: str) -> int:
        v: int = self.nv_cur
        self.nv_cur = v + 1
        return v

    def emit(self, ins: IRInst) -> None:
        self.gcompute.append(ins)

    def new_const(self, v: int) -> int:
        d: int = self.alloc("int")
        self.emit(ilv_inst("const.int", d, str(v), "int"))
        return d

    # 基址（槽 load）：op load.slot，类型 = 槽声明类型（C++ base_of）。
    def base_of(self, slot: int) -> int:
        d: int = self.alloc(self.f.slot_tys[slot])
        self.emit(ilv_inst("load.slot", d, "s" + str(slot),
                           self.f.slot_tys[slot]))
        return d

    # 长度：先分配 len vreg、再取基址（C++ len_of 的分配顺序：len 先、base 后；
    # dump 里因此 load.slot 在 len 之前、vreg 号相反）。
    def len_of(self, slot: int) -> int:
        ln: int = self.alloc("int")
        base: int = self.base_of(slot)
        self.emit(ilv_inst("len", ln, "%" + str(base), "int"))
        return ln


# 组装新块序列：blocks[0:insert_pos] + 守卫块 + 克隆块 + blocks[insert_pos:]。
def ilv_rebuild_blocks(f: IRFunc, insert_pos: int, gblocks: list[IRBlock],
                       clones: list[IRBlock]) -> None:
    nxt: list[IRBlock] = []
    i: int = 0
    while i < insert_pos:
        nxt.append(f.blocks[i])
        i += 1
    i = 0
    while i < len(gblocks):
        nxt.append(gblocks[i])
        i += 1
    i = 0
    while i < len(clones):
        nxt.append(clones[i])
        i += 1
    i = insert_pos
    while i < len(f.blocks):
        nxt.append(f.blocks[i])
        i += 1
    f.blocks = nxt


# 单循环 ILV 变换（C++ version_bounds_affine_loop 的旧守卫路径逐条移植）。
# 返回 [ok, n_checks, n_clones]；ok=0 时整循环放弃（保守方向 = 少改）。
def ilv_loop(f: IRFunc, h: int, in_loop: list[int], dom: list[list[int]],
             is_header: list[int], shape_inert: list[int]) -> list[int]:
    fail: list[int] = [0, 0, 0]
    nb: int = len(f.blocks)
    nf: int = len(shape_inert)
    # ── 只版本化含「形状不变直接调用」的循环 ──
    # 纯算术循环版本化会因克隆拉长活跃区间而丢寄存器（C++ 历史实测 +400%）；
    # 含调用的循环本来就有调用边界 forcing spill。
    has_si_call: int = 0
    b: int = 0
    while b < nb and has_si_call == 0:
        if in_loop[b] == 1:
            insts: list[IRInst] = f.blocks[b].insts
            k: int = 0
            while k < len(insts):
                ins: IRInst = insts[k]
                if ins.op == "call.direct":
                    ci: int = bce_direct_idx(ins)
                    if ci >= 0 and ci < nf and shape_inert[ci] == 1:
                        has_si_call = 1
                        break
                k += 1
        b += 1
    if has_si_call == 0:
        return fail
    # ── 只版本化最内层循环（体内含别的循环头就跳过，防嵌套克隆爆炸）──
    b = 0
    while b < nb:
        if b != h and in_loop[b] == 1 and is_header[b] == 1:
            return fail
        b += 1
    # ── 头块形状：load.slot S; cmp.lt iv, bound; branch ──
    hi: list[IRInst] = f.blocks[h].insts
    if len(hi) < 3:
        return fail
    br: IRInst = hi[len(hi) - 1]
    if br.op != "branch" or len(br.uses) < 1:
        return fail
    cmp: IRInst = hi[len(hi) - 2]
    if cmp.op != "cmp.lt" or cmp.dst != br.uses[0] or len(cmp.uses) < 2:
        return fail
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
        return fail
    iv_slot: int = bce_slot_index(hi[iv_load_pos])
    ns0: int = len(f.slot_tys)
    if iv_slot < 0 or iv_slot >= ns0:
        return fail
    if bce_ty_int(f.slot_tys[iv_slot]) == 0:
        return fail
    tb: list[int] = ir_inst_bb_targets(br)
    if len(tb) < 2:
        return fail
    t_in: int = 0
    t2_in: int = 0
    if tb[0] >= 0 and tb[0] < nb:
        t_in = in_loop[tb[0]]
    if tb[1] >= 0 and tb[1] < nb:
        t2_in = in_loop[tb[1]]
    if t_in != 1 or t2_in != 0 or cmp.uses[0] != hi[iv_load_pos].dst:
        return fail
    # ── 全函数定义表 + 槽写/取地址事实（IlvCtx 构造时扫描）──
    ctx: IlvCtx = IlvCtx(f, h, in_loop, dom)
    nv: int = ctx.nv
    ns: int = ctx.ns
    # ── IV 认定：体内恰一处 S += 1，体外恰一处 S = 0 且支配头 ──
    if ctx.slot_addr[iv_slot] == 1:
        return fail
    if ctx.slot_stores_loop[iv_slot] != 1:
        return fail
    if ctx.slot_stores_out[iv_slot] != 1:
        return fail
    ov: int = ctx.slot_store_out_val[iv_slot]
    if ctx.const_val(ov, 0) == 0:
        return fail
    if dom[h][ctx.slot_store_out_block[iv_slot]] == 0:
        return fail
    lb: int = ctx.slot_store_loop_block[iv_slot]
    av: int = ctx.slot_store_loop_val[iv_slot]
    if av < 0 or av >= nv or ctx.ndefs[av] != 1:
        return fail
    ad: IRInst = ctx.def_ins(av)
    if ctx.def_blk[av] != lb or ad.op != "bin.add" or len(ad.uses) < 2:
        return fail
    la: int = ad.uses[0]
    lb2: int = ad.uses[1]
    iv_ok: int = 0
    if ctx.is_iv_load(la, lb, iv_slot) == 1 and ctx.const_val(lb2, 1) == 1:
        iv_ok = 1
    if ctx.is_iv_load(lb2, lb, iv_slot) == 1 and ctx.const_val(la, 1) == 1:
        iv_ok = 1
    # Only the latch advances IV, immediately before returning to the header.
    latch: list[IRInst] = f.blocks[lb].insts
    if iv_ok == 0 or ctx.slot_store_loop_pos[iv_slot] != len(latch) - 2:
        return fail
    if latch[len(latch)-1].op != "jump" or ir_parse_bb(latch[len(latch)-1].args) != h:
        return fail
    # ── bound 分类：不变 vreg（含常量，体外单定义支配头）/ 头块槽读 ──
    bound_reload_slot: int = -1
    if ctx.invariant_v(bound_v) == 0:
        if bound_v >= 0 and bound_v < nv and ctx.ndefs[bound_v] == 1 and \
                ctx.def_blk[bound_v] == h:
            bd: IRInst = ctx.def_ins(bound_v)
            if bd.op == "load.slot":
                bs: int = bce_slot_index(bd)
                if bs >= 0 and bs < ns and ctx.slot_addr[bs] == 0 and \
                        ctx.slot_stores_loop[bs] == 0:
                    bound_reload_slot = bs
        if bound_reload_slot < 0:
            return fail
    # ── 循环体 op 白名单 + 多定义 vreg ⇒ 拒绝 ──
    b = 0
    while b < nb:
        if in_loop[b] == 1:
            insts = f.blocks[b].insts
            k = 0
            while k < len(insts):
                ins = insts[k]
                if bce_loop_op_safe(ins, shape_inert, nf) == 0:
                    return fail
                # 克隆按 dst 重映射 vreg：多定义会让映射互相覆盖，拒绝。
                if ins.dst >= 0 and ins.dst < nv and ctx.ndefs[ins.dst] != 1:
                    return fail
                k += 1
        b += 1
    # ── 体内定义被体外使用 ⇒ 拒绝（克隆把体内 def 重映射成新 vreg，体外读不到）──
    b = 0
    while b < nb:
        if in_loop[b] == 0:
            insts = f.blocks[b].insts
            k = 0
            while k < len(insts):
                ins = insts[k]
                ui: int = 0
                while ui < len(ins.uses):
                    r: int = ins.uses[ui]
                    if r >= 0 and r < nv and ctx.ndefs[r] == 1 and \
                            in_loop[ctx.def_blk[r]] == 1:
                        return fail
                    ui += 1
                k += 1
        b += 1
    # ── 副本槽链：T 体内唯一写 ← load.slot(IV 或已知副本) ──
    ctx.build_iv_copy(iv_slot)
    return ilv_loop_cands(f, h, ctx, bound_v, iv_slot, bound_reload_slot, t_in,
                          is_header, shape_inert)


# 单循环 ILV 的候选/守卫/克隆阶段（C++ 同一函数后半段；拆开只为单函数规模）。
def ilv_loop_cands(f: IRFunc, h: int, ctx: IlvCtx, bound_v: int, iv_slot: int,
                   bound_reload_slot: int, t_in: int, is_header: list[int],
                   shape_inert: list[int]) -> list[int]:
    fail: list[int] = [0, 0, 0]
    nb: int = len(f.blocks)
    nv: int = ctx.nv
    ns: int = ctx.ns
    in_loop: list[int] = ctx.in_loop
    # ── 存储值静态种类 + kind0 守卫前提 ──
    # 循环里**每个**存储都必须是 hk0/hk4 标量（克隆体的内联 mov/movsd 不改
    # elem_kind，入口 kind==0 守卫保得住全程）；存储基址槽必须稳定。
    vt: list[str] = bce_vreg_tys(f)
    kind_slots: list[int] = []
    n_checked_stores: int = 0
    b: int = 0
    while b < nb:
        if in_loop[b] == 1:
            insts: list[IRInst] = f.blocks[b].insts
            k: int = 0
            while k < len(insts):
                ins: IRInst = insts[k]
                if ins.op == "index.set" or ins.op == "index.set.unchecked":
                    if len(ins.uses) < 3:
                        return fail
                    hk: int = ilv_store_hk(vt, nv, ins.uses[2])
                    if hk != 0 and hk != 4:
                        return fail
                    if ins.op == "index.set":
                        n_checked_stores += 1
                    base: int = ins.uses[0]
                    if base < 0 or base >= nv or ctx.ndefs[base] != 1:
                        return fail
                    bd: IRInst = ctx.def_ins(base)
                    if bd.op != "load.slot":
                        return fail
                    bs: int = bce_slot_index(bd)
                    if bs < 0 or bs >= ns:
                        return fail
                    if bce_ty_list_or_tuple(f.slot_tys[bs]) == 0:
                        return fail
                    if ctx.slot_addr[bs] == 1 or ctx.slot_stores_loop[bs] != 0:
                        return fail
                    ilv_sorted_insert(kind_slots, bs)
                k += 1
        b += 1
    # ── 候选：体内检查型下标 + 仿射分析 ──
    c_blk: list[int] = []
    c_pos: list[int] = []
    c_base: list[int] = []
    c_coeff: list[int] = []
    c_off: list[int] = []
    c_off2: list[int] = []
    c_store: list[int] = []
    b = 0
    while b < nb:
        if in_loop[b] == 1:
            insts = f.blocks[b].insts
            k = 0
            while k < len(insts):
                ins = insts[k]
                if ins.op == "index.get" or ins.op == "index.set":
                    if len(ins.uses) >= 2:
                        base = ins.uses[0]
                        idx: int = ins.uses[1]
                        okc: int = 0
                        if base >= 0 and base < nv and ctx.ndefs[base] == 1:
                            bd = ctx.def_ins(base)
                            if bd.op == "load.slot":
                                bs = bce_slot_index(bd)
                                if bs >= 0 and bs < ns and \
                                        bce_ty_list_or_tuple(f.slot_tys[bs]) == 1:
                                    if ctx.slot_addr[bs] == 0 and \
                                            ctx.slot_stores_loop[bs] == 0:
                                        okc = 1
                        if okc == 1:
                            af: list[int] = ctx.affine(idx, 0)
                            if af[0] == 1:
                                okd: int = 1
                                if af[1] != 0:
                                    okd = ctx.dom_check(idx, 0)
                                if okd == 1:
                                    c_blk.append(b)
                                    c_pos.append(k)
                                    c_base.append(bs)
                                    c_coeff.append(af[1])
                                    c_off.append(af[2])
                                    c_off2.append(af[3])
                                    if ins.op == "index.set":
                                        c_store.append(1)
                                    else:
                                        c_store.append(0)
                k += 1
        b += 1
    if len(c_blk) == 0:
        return fail
    # 每个检查型存储都必须是候选：否则它的冷路径 call 还在，块内临时值依旧
    # 溢出，克隆白做（C++：BCE 收益的关键——不是去 cmp，是去 call）。
    n_store_cands: int = 0
    i: int = 0
    while i < len(c_store):
        if c_store[i] == 1:
            n_store_cands += 1
        i += 1
    if n_store_cands != n_checked_stores:
        return fail
    # 摊销门槛（守卫成本 ≈ 8+6×去重守卫数 条/每次进入，每轮收益 ≈ 3×候选数）：
    # 常量 bound>=8 保证摊销；运行时 bound 未知，保守要求候选数 >= 3。
    const_bound: int = 0
    bval: int = 0
    if bound_v >= 0 and bound_v < nv and ctx.ndefs[bound_v] == 1:
        bd2: IRInst = ctx.def_ins(bound_v)
        if bd2.op == "const.int":
            const_bound = 1
            bval = ir_parse_int_text(bd2.args, "opt_ilv iv bound")
    if const_bound == 1:
        if bval < 8:
            return fail
    elif len(c_blk) < 3:
        return fail
    # ── 循环外前驱（守卫块插在这些边上）──
    outside: list[int] = []
    b = 0
    while b < nb:
        if in_loop[b] == 0:
            insts = f.blocks[b].insts
            to_h: int = 0
            if len(insts) > 0:
                last: IRInst = insts[len(insts) - 1]
                if last.op == "jump":
                    tg: list[int] = ir_inst_bb_targets(last)
                    if len(tg) >= 1 and tg[0] == h:
                        to_h = 1
                elif last.op == "branch":
                    tg = ir_inst_bb_targets(last)
                    if len(tg) >= 1 and tg[0] == h:
                        to_h = 1
                    if len(tg) >= 2 and tg[1] == h:
                        to_h = 1
                elif bce_terminator(last) == 0 and b + 1 == h:
                    to_h = 1
            elif b + 1 == h:
                to_h = 1
            if to_h == 1:
                outside.append(b)
        b += 1
    if len(outside) == 0:
        return fail
    # ── 克隆映射：紧跟循环体之后插入（保住槽区间紧凑）──
    body_sorted: list[int] = []
    b = 0
    while b < nb:
        if in_loop[b] == 1:
            body_sorted.append(b)
        b += 1
    insert_pos: int = body_sorted[len(body_sorted) - 1] + 1
    n_clones: int = len(body_sorted)
    # vmap 分配必须先于守卫常量（C++ 同序：clone vreg 号在前、守卫在后）。
    emit: IlvEmit = IlvEmit(f, nv)
    vmap: list[int] = ir_minus_list(nv)
    i = 0
    while i < n_clones:
        bb0: int = body_sorted[i]
        insts = f.blocks[bb0].insts
        k = 0
        while k < len(insts):
            ins = insts[k]
            if ins.dst >= 0 and ins.dst < nv:
                vmap[ins.dst] = emit.alloc(ins.typ)
            k += 1
        i += 1
    cand_keys: list[str] = []
    i = 0
    while i < len(c_blk):
        cand_keys.append(str(c_blk[i]) + ":" + str(c_pos[i]))
        i += 1
    # ── 守卫：计算块 + 短路检查块链 ──
    # 每个检查独占一块（cmp+branch，codegen 融合成 cmp+jcc，不物化 bool）；
    # 任一失败跳回原检查循环 h，异常时机不变。
    zero: int = emit.new_const(0)
    one: int = emit.new_const(1)
    gbound: int = bound_v
    if bound_reload_slot >= 0:
        gbound = emit.alloc("int")
        emit.emit(ilv_inst("load.slot", gbound, "s" + str(bound_reload_slot), "int"))
    gbound_m1: int = emit.alloc("int")
    emit.emit(ilv_inst("bin.sub", gbound_m1,
                       "%" + str(gbound) + ", %" + str(one), "int"))
    done_keys: list[str] = []
    ca: list[int] = []
    cb: list[int] = []
    ccop: list[str] = []
    i = 0
    while i < len(c_blk):
        cbs: int = c_base[i]
        cco: int = c_coeff[i]
        cof: int = c_off[i]
        cof2: int = c_off2[i]
        i += 1
        gk: str = str(cbs) + "," + str(cco) + "," + str(cof) + "," + str(cof2)
        if ilv_str_in(done_keys, gk) == 1:
            continue
        done_keys.append(gk)
        ln: int = emit.len_of(cbs)
        off: int = cof
        if off < 0:
            off = zero
        if cof2 >= 0:
            sm: int = emit.alloc("int")
            emit.emit(ilv_inst("bin.add", sm,
                               "%" + str(off) + ", %" + str(cof2), "int"))
            off = sm
        # off == 0 的便宜化：max = bound-1 本身、off>=0 恒真整条省掉。
        off_zero: int = 0
        if off == zero or ctx.const_val(off, 0) == 1:
            off_zero = 1
        maxv: int = off
        if cco == 1 and off_zero == 0:
            maxv = emit.alloc("int")
            emit.emit(ilv_inst("bin.add", maxv,
                               "%" + str(gbound_m1) + ", %" + str(off), "int"))
        elif cco == 1:
            maxv = gbound_m1
        if cco == -1:
            # A negative off could wrap the lower bound back to positive.
            ca.append(off)
            cb.append(zero)
            ccop.append("ge")
            # idx = off - IV, IV in [0, bound-1]: max=off, min=off-(bound-1)。
            minv: int = emit.alloc("int")
            emit.emit(ilv_inst("bin.sub", minv,
                               "%" + str(off) + ", %" + str(gbound_m1), "int"))
            ca.append(minv)
            cb.append(zero)
            ccop.append("ge")
            ca.append(off)
            cb.append(ln)
            ccop.append("lt")
        else:
            if off_zero == 0:
                ca.append(off)
                cb.append(zero)
                ccop.append("ge")
            # 回绕检测：off_zero 且「条件成立进循环体」时可省（bound-1<0 时
            # 版本化循环一次都不执行，克隆体里的 unchecked 访问不会发生）。
            if off_zero == 0 or t_in == 0:
                ca.append(maxv)
                cb.append(off)
                ccop.append("ge")
            ca.append(maxv)
            cb.append(ln)
            ccop.append("lt")
    # kind==0 守卫：存储基址的 elem_kind（偏移 24）。入口 kind0 + 循环内全是
    # hk0 标量存储 ⇒ kind 恒 0 ⇒ 克隆存储免 kind 检查。
    i = 0
    while i < len(kind_slots):
        ks: int = kind_slots[i]
        kbase: int = emit.base_of(ks)
        kv: int = emit.alloc("int")
        emit.emit(ilv_inst("field.get", kv, "%" + str(kbase) + "+24", "int"))
        ca.append(kv)
        cb.append(zero)
        ccop.append("eq")
        i += 1
    n_checks: int = len(ca)
    shift: int = 1 + n_checks + n_clones
    guard_idx: int = insert_pos
    check_base: int = insert_pos + 1
    clone_base: int = insert_pos + 1 + n_checks
    block_map: list[int] = ir_minus_list(nb)
    i = 0
    while i < n_clones:
        block_map[body_sorted[i]] = clone_base + i
        i += 1
    # 计算块尾跳第一个检查块。
    emit.emit(ilv_inst("jump", -1, "bb" + str(check_base), ""))
    gblocks: list[IRBlock] = []
    gblocks.append(IRBlock(0, "ilv.guard", emit.gcompute))
    i = 0
    while i < n_checks:
        cv: int = emit.alloc("bool")
        cm: IRInst = ilv_inst("cmp." + ccop[i], cv,
                              "%" + str(ca[i]) + ", %" + str(cb[i]), "bool")
        nxt: int = block_map[h]
        if i + 1 < n_checks:
            nxt = check_base + i + 1
        brn: IRInst = ilv_inst("branch", -1,
                               "%" + str(cv) + ", bb" + str(nxt) + ", bb" + str(h),
                               "")
        cbl: list[IRInst] = []
        cbl.append(cm)
        cbl.append(brn)
        gblocks.append(IRBlock(0, "ilv.chk", cbl))
        i += 1
    # ── 克隆循环体（纯复制 + 候选翻 unchecked，无外提/重定向）──
    clones: list[IRBlock] = []
    i = 0
    while i < n_clones:
        bb: int = body_sorted[i]
        insts = f.blocks[bb].insts
        cb_insts: list[IRInst] = []
        k = 0
        while k < len(insts):
            src: IRInst = insts[k]
            op: str = src.op
            args: str = ""
            if src.op == "jump":
                tg = ir_inst_bb_targets(src)
                t: int = -1
                if len(tg) >= 1:
                    t = tg[0]
                    if t >= 0 and t < nb and block_map[t] >= 0:
                        t = block_map[t]
                    else:
                        t = ilv_bump(t, insert_pos, shift)
                args = "bb" + str(t)
            elif src.op == "branch":
                tg = ir_inst_bb_targets(src)
                cond: int = 0
                if len(src.uses) >= 1:
                    cond = ilv_remap_v(vmap, nv, src.uses[0])
                t1: int = -1
                t2: int = -1
                if len(tg) >= 2:
                    t1 = tg[0]
                    t2 = tg[1]
                    if t1 >= 0 and t1 < nb and block_map[t1] >= 0:
                        t1 = block_map[t1]
                    else:
                        t1 = ilv_bump(t1, insert_pos, shift)
                    if t2 >= 0 and t2 < nb and block_map[t2] >= 0:
                        t2 = block_map[t2]
                    else:
                        t2 = ilv_bump(t2, insert_pos, shift)
                args = "%" + str(cond) + ", bb" + str(t1) + ", bb" + str(t2)
            else:
                args = ilv_remap_text(src.args, vmap, nv)
            ndst: int = src.dst
            if ndst >= 0 and ndst < nv:
                ndst = vmap[ndst]
            key: str = str(bb) + ":" + str(k)
            if ilv_str_in(cand_keys, key) == 1:
                if op == "index.get":
                    op = "index.get.unchecked"
                elif op == "index.set":
                    op = "index.set.unchecked"
            outs: IRInst = ilv_inst(op, ndst, args, src.typ)
            if op == "index.get.unchecked" and src.op == "index.get" and src.typ == "int":
                # Restrict speculation to int lists with an explicit kind guard.
                # The fresh guard constant identifies this clone only.
                owner: int = bce_slot_index(ctx.def_ins(src.uses[0]))
                if owner in kind_slots and f.slot_tys[owner] == "list[int]":
                    outs.guarded_index = zero + 1
            outs.dash = src.dash
            outs.line = src.line
            cb_insts.append(outs)
            k += 1
        clones.append(IRBlock(0, "ilv." + f.blocks[bb].name, cb_insts))
        i += 1
    # ── 原块目标平移（>= insert_pos 的块整体后移 shift 格）──
    bi: int = 0
    while bi < len(f.blocks):
        insts = f.blocks[bi].insts
        if len(insts) > 0:
            last: IRInst = insts[len(insts) - 1]
            if last.op == "jump":
                tg = ir_inst_bb_targets(last)
                if len(tg) >= 1:
                    last.args = "bb" + str(ilv_bump(tg[0], insert_pos, shift))
                    ir_inst_refresh(last)
            elif last.op == "branch":
                tg = ir_inst_bb_targets(last)
                if len(tg) >= 2 and len(last.uses) >= 1:
                    last.args = ("%" + str(last.uses[0]) + ", bb" +
                                 str(ilv_bump(tg[0], insert_pos, shift)) + ", bb" +
                                 str(ilv_bump(tg[1], insert_pos, shift)))
                    ir_inst_refresh(last)
        bi += 1
    # ── 循环外前驱改指守卫（此时块还没插入，前驱仍在原下标）──
    i = 0
    while i < len(outside):
        b = outside[i]
        insts = f.blocks[b].insts
        redirected: int = 0
        if len(insts) > 0:
            last = insts[len(insts) - 1]
            if last.op == "jump":
                tg = ir_inst_bb_targets(last)
                if len(tg) >= 1 and tg[0] == h:
                    last.args = "bb" + str(guard_idx)
                    ir_inst_refresh(last)
                    redirected = 1
            elif last.op == "branch":
                tg = ir_inst_bb_targets(last)
                if len(tg) >= 2 and len(last.uses) >= 1:
                    t1: int = tg[0]
                    t2: int = tg[1]
                    if t1 == h:
                        t1 = guard_idx
                        redirected = 1
                    if t2 == h:
                        t2 = guard_idx
                        redirected = 1
                    if redirected == 1:
                        last.args = ("%" + str(last.uses[0]) + ", bb" + str(t1) +
                                     ", bb" + str(t2))
                        ir_inst_refresh(last)
        if redirected == 0:
            term: int = 0
            if len(insts) > 0:
                term = bce_terminator(insts[len(insts) - 1])
            if term == 0 and b + 1 == h:
                insts.append(ilv_inst("jump", -1, "bb" + str(guard_idx), ""))
        i += 1
    ilv_rebuild_blocks(f, insert_pos, gblocks, clones)
    res: list[int] = [1, n_checks, n_clones]
    return res


# C++ bump：目标 >= insert_pos 的块引用整体后移 shift 格。
def ilv_bump(t: int, insert_pos: int, shift: int) -> int:
    if t >= insert_pos:
        return t + shift
    return t


# remap_v（C++ 同语义：只重映射原函数体内定义的 vreg；>= nv 的守卫 vreg 原样）。
def ilv_remap_v(vmap: list[int], nv: int, r: int) -> int:
    if r < 0 or r >= nv:
        return r
    if vmap[r] >= 0:
        return vmap[r]
    return r


# 单函数 ILV 驱动（C++ version_bounds_affine_function 逐条对应）：每轮重建 CFG/
# 支配/循环体，找到一个可版本化的最内层循环做一次变换，再做下一轮（最多 8 轮）。
def ilv_function(f: IRFunc, shape_inert: list[int]) -> list[int]:
    none: list[int] = [0, 0, 0, 0]
    if ilv_has_eh(f) == 1:
        return none
    any_changed: int = 0
    loops: int = 0
    checks: int = 0
    clones: int = 0
    done: list[int] = []
    rnd: int = 0
    while rnd < 8:
        nb: int = len(f.blocks)
        if nb < 2:
            break
        cfg: tuple[list[list[int]], list[list[int]], list[int]] = bce_cfg(f)
        succ: list[list[int]] = cfg[0]
        pred: list[list[int]] = cfg[1]
        reach: list[int] = cfg[2]
        dom: list[list[int]] = bce_dom(pred, reach, nb)
        bodies: list[list[int]] = []
        b: int = 0
        while b < nb:
            bodies.append([])
            b += 1
        is_header: list[int] = ir_zero_list(nb)
        found: int = 0
        n: int = 0
        while n < nb:
            if reach[n] == 1:
                k: int = 0
                while k < len(succ[n]):
                    hh: int = succ[n][k]
                    if hh >= 0 and hh < nb and dom[n][hh] == 1:
                        is_header[hh] = 1
                        body: list[int] = bodies[hh]
                        if len(body) == 0:
                            body = ir_zero_list(nb)
                            body[hh] = 1
                            bodies[hh] = body
                        work: list[int] = [n]
                        while len(work) > 0:
                            x: int = work.pop()
                            if x != hh and body[x] == 0:
                                body[x] = 1
                                pi: int = 0
                                while pi < len(pred[x]):
                                    work.append(pred[x][pi])
                                    pi += 1
                        found = 1
                    k += 1
            n += 1
        if found == 0:
            break
        changed: int = 0
        h: int = 0
        while h < nb:
            if len(bodies[h]) > 0 and ilv_int_in(done, h) == 0:
                done.append(h)
                r: list[int] = ilv_loop(f, h, bodies[h], dom, is_header,
                                         shape_inert)
                if r[0] == 1:
                    changed = 1
                    any_changed = 1
                    loops += 1
                    checks += r[1]
                    clones += r[2]
                    break
            h += 1
        if changed == 0:
            break
        rnd += 1
    res: list[int] = [any_changed, loops, checks, clones]
    return res


# 模块级 pass 入口（ir_run_pass 的 "ilv" dispatch；返回增量，累加进 ILV_STATS）。
# 返回 [loops, checks, clones, changed_funcs]。
def opt_pass_ilv(m: IRModule) -> list[int]:
    shape_inert: list[int] = bce_shape_inert(m)
    loops: int = 0
    checks: int = 0
    clones: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = ilv_function(m.funcs[fi], shape_inert)
        if r[0] == 1:
            changed_funcs += 1
        loops += r[1]
        checks += r[2]
        clones += r[3]
        fi += 1
    m.stats.ilv[0] += loops
    m.stats.ilv[1] += checks
    m.stats.ilv[2] += clones
    m.stats.ilv[3] += changed_funcs
    res: list[int] = [loops, checks, clones, changed_funcs]
    return res


# 门控入口（文本 -> 文本）：契约 = LICM → ILV（ILV 无 LICM 前置时 0 命中；
# C++ 受控链 oracle `li` 即此链，逐字节对拍）。
def opt_ilv_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_licm(m)
    opt_pass_ilv(m)
    return ir_emit_text(m)


# 报告（--opt=ilv 时由 opt_report 调用）。
def opt_ilv_report(stats: OptStats) -> str:
    return ("opt=ilv loops=" + str(stats.ilv[0]) + " checks=" +
            str(stats.ilv[1]) + " clones=" + str(stats.ilv[2]) +
            " changed_funcs=" + str(stats.ilv[3]))
