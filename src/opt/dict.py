# ── R59 T-OPT：字典融合（C++ src/opt/dict_bump.cpp + src/opt/dict_fuse.cpp 的 pa 移植）──
#
# 移植来源与槽位（src/opt/opt.cpp 的 PASS-ORDER 契约）：
#   #11 fuse_dict_bump    `d[k] = d.get(k, def) + delta` 计数器融合（dict_bump.cpp）
#   #12 fuse_dict_tryget  contains+get 双查找融合（dict_fuse.cpp 的 fuse_dict_tryget）
#   #15 fuse_dict_tryget#2 第二次调度：promote_globals(#14) 把 global 变槽后才可能命中
#                         （融合器 same_slot 只认 load.slot）。pa 侧按 opt_pipe 槽位顺序
#                         第 12/15 两槽都调度同一个 "dict_tryget" pass。
#
# 逐行对应关系（本文件三个变换 = C++ 两个 pass）：
#   dh_bump_function   = fuse_dict_bump（#11，同块紧邻 7 条 -> pa_dict_bump）
#   dh_tryget_function = fuse_dict_tryget 第一段（contains+get -> try_get + 借用值槽，
#                        #12/#15）
#   dh_count_function  = dict_fuse.cpp 的 fuse_dict_count（R13：try_get 菱形 -> bump；
#                        C++ fuse_dict_tryget 尾部调用它，pa 同口径：一个 pass 含两段）
#
# 判据全部是结构性的（C++ 注释逐条照搬，不认源码/名字）：
#   * bump：dict/key 比**槽号**不比 vreg（中间重新 load 了槽）；get.dst/add.dst 只被这
#     几条读写；add 值类型 int/unknown；值 retain（RcInc/RcIncUnknown）可选 -> 6/7 条。
#   * tryget：contains 之后到分支、分支入口到 get 之间全是纯指令（不得有调用/存储改变
#     dict）；真块唯一前驱是分支块且 F!=T；dict/key 同槽（或同 load.global 下标）。
#   * count：菱形两支各一次 dict_set（then 值 = load.slot S + delta，else 值 = 常量）；
#     值静态类型 int（i64 回绕）、键类型 str/int/bool（内建哈希，无用户 dunder 副作用）；
#     菱形内除唯一 dict_set 外只允许纯指令 + 对键的 RcInc；两支 vreg 块外无使用者；
#     值槽 S 全函数只有 T 内那一条 load（不写、无第二处读）。
#
# §文本层口径（与 R50 inline / R56 ifconv 同约定）：
#  1) 新 vreg 从 ir_func_vreg_count(f) 起（= C++ fn.vreg_ty.size()；单 pass oracle 的
#     ’t’ 模式把 vreg_ty 截到文本口径后逐字节一致，真正 -O2 的幽灵 vreg 差是 M2 已知
#     缺口，同 inline）。
#  2) 新槽（tryget 的借用值槽）：C++ fn.new_slot(get.ty) 追加 slot_ty；文本 slots 行
#     对 null 类型显示 type_name(nullptr)="unknown"，这里同口径（get.typ=="" -> "unknown"）。
#  3) **DictTryGet 的 idx（值槽）文本不可表示**：C++ Inst::text() 只打印 call.rt 名字+
#     实参，不打印 idx。canonical -O0 输入不含 DictTryGet（只由 #12 产生），所以 count
#     不能读 call.idx，改为从 then 臂形状反推 S =「值 = load.slot S + delta」里 load 的
#     槽号，再做 C++ 同款守卫（S 全函数只有这一条 load、无 store；臂内 load.slot S 唯一）。
#     对 pa/C++ 管线自产的 IR，反推值 == call.idx（tryget 就是把该 get 改成 load.slot S），
#     逐字节等价；只有「外部手写 try_get 且值槽对不上」的输入会与 C++ 判据不同（管线不产生）。
#  4) 类型文本判据：int 判 "; int" 注解（无类型注解 = C++ null TypePtr -> 拒绝）；dict 值
#     类型 = "dict[K, int]" 的第二个顶层参数；键 = "str"/"int"/"bool"。
#  5) has_handlers（count 门禁）文本不可见，用 ir_optmeta.ir_func_has_handlers（启发式，
#     与 R56/R57 各 pass 同口径）。
#
# 依赖与拼接顺序（tools/selfhost_manifest.py 的 opt 组）：ir_model + ir_optmeta 之后、
# opt_pipe.py 之前；只被 pa_compiler 的 --opt= 调用（默认路径零调用、产物逐字节不变）。
# R78：DictBump 走普通 ABI（asm_emit.py 选择 str 键快入口），DictTryGet
# 独立编组见 asm_sort.py；后者还需把 idx 对应的栈槽地址传给运行时。

# 统计：[transformed, 0, 0, changed_funcs]（opt_pipe 只消费最后一元素）。
DICT_BUMP_STATS: list[int] = [0, 0, 0, 0]
DICT_TRYGET_STATS: list[int] = [0, 0, 0, 0]

# canonical IR 文本里的运行时符号名（src/ir/rtfn_names.h）。
DH_RT_GET_OR: str = "pa_dict_get_or"
DH_RT_DICT_SET: str = "pa_dict_set"
DH_RT_RC_INC: str = "pa_rc_inc"
DH_RT_RC_INC_UNKNOWN: str = "pa_rc_inc_unknown"
DH_RT_CONTAINS: str = "pa_dict_contains"
DH_RT_DICT_GET: str = "pa_dict_get"
DH_RT_TRY_GET: str = "pa_dict_try_get"
DH_RT_BUMP: str = "pa_dict_bump"

# parse_count_arm 前缀允许的指令（C++ switch 的 LoadSlot/LoadGlobal/ConstInt/ConstFloat/
# ConstStr/ConstNone/Mov 六类；Bin 族单独判形状）。
DH_ARM_STRAIGHT_OPS: list[str] = ["load.slot", "load.global", "const.int",
                                  "const.float", "const.str", "const.none", "mov"]

# dict_fuse.cpp pure_op 的文本面（LoadSlot/LoadGlobal/Const*/Mov + Bin/Un/Cmp/Convert/Len）。
DH_PURE_OPS: list[str] = ["load.slot", "load.global", "const.int", "const.float",
                          "const.str", "const.none", "mov", "convert", "len"]

DH_INT64_MAX: int = 9223372036854775807


# ── 文本分析小工具 ────────────────────────────────────────────────
# call.rt 的运行时符号名（args 形如 "pa_dict_set(%1, %2, %3)"）。
def dh_rt_name(ins: IRInst) -> str:
    p: int = ir_find_char(ins.args, "(", 0)
    if p < 0:
        return ins.args
    return ir_strip(ins.args[:p])


def dh_vs(v: int) -> str:
    return "%" + str(v)


# load.slot / store.slot / slot.addr 的槽号（args 第一段 "sN"）；非槽指令返回 -1。
def dh_mem_slot(ins: IRInst) -> int:
    a: str = ins.args
    c: int = ir_find_char(a, ",", 0)
    if c >= 0:
        a = a[:c]
    a = ir_strip(a)
    if len(a) < 2 or a[0] != "s":
        return -1
    return ir_parse_int_text(a[1:], "opt_dict slot index")


# load.global 的全局号（args "gN"）；非 load.global 返回 -1。
def dh_global_idx(ins: IRInst) -> int:
    a: str = ir_strip(ins.args)
    if len(a) < 2 or a[0] != "g":
        return -1
    return ir_parse_int_text(a[1:], "opt_dict global index")


# 新指令构造（line=0 -> dump 无 @N；C++ Inst 默认值同口径）。
def dh_new_inst(op: str, dst: int, dash: int, args: str, typ: str) -> IRInst:
    e: IRInst = IRInst()
    ir_inst_set(e, dst, dash, op, args)
    e.typ = typ
    e.line = 0
    return e


# int64 双补回绕（C++ static_cast<int64_t>(uint64_t - uint64_t)）。
# 宿主 Python 是任意精度：差可能落在 [-2^64+1, 2^64-1]，越界时补/减 2^64
# （2^64 = MAX+MAX+2，避免 18446744073709551616 这种超 i64 字面量）。
def dh_wrap_i64(v: int) -> int:
    if v > DH_INT64_MAX:
        return v - DH_INT64_MAX - DH_INT64_MAX - 2
    if v < -DH_INT64_MAX - 1:
        return v + DH_INT64_MAX + DH_INT64_MAX + 2
    return v


# vreg 是否由 load.slot 定义：返回槽号，否则 -1（C++ dict_bump/dict_fuse 的 slot_of）。
# 逐条照 C++ 的扫法：扫全函数，遇到 "dst==v 且 op==load.slot" 才返回；其余 dst 命中忽略。
def dh_slot_of(f: IRFunc, v: int) -> int:
    if v < 0:
        return -1
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            if insts[ii].dst == v and insts[ii].op == "load.slot":
                return dh_mem_slot(insts[ii])
            ii += 1
        bi += 1
    return -1


# vreg 是否由 load.global 定义：返回全局号，否则 -1（C++ dict_fuse 的 global_of）。
def dh_global_of(f: IRFunc, v: int) -> int:
    if v < 0:
        return -1
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            if insts[ii].dst == v and insts[ii].op == "load.global":
                return dh_global_idx(insts[ii])
            ii += 1
        bi += 1
    return -1


# dict_bump 的 same_slot：只看槽（x==y 直接真）。
def dh_same_slot_only(f: IRFunc, x: int, y: int) -> int:
    if x == y:
        return 1
    a: int = dh_slot_of(f, x)
    c: int = dh_slot_of(f, y)
    if a >= 0 and a == c:
        return 1
    return 0


# dict_fuse 的 same_slot：先比槽，再比「同下标 load.global」；x==y 直接真。
def dh_same_slot(f: IRFunc, x: int, y: int) -> int:
    if x == y:
        return 1
    a: int = dh_slot_of(f, x)
    c: int = dh_slot_of(f, y)
    if a >= 0 and a == c:
        return 1
    ga: int = dh_global_of(f, x)
    gc: int = dh_global_of(f, y)
    if ga >= 0 and ga == gc:
        return 1
    return 0


# C++ is_int_or_unknown：null(无注解) / int / bool / Unknown 家族（union 显示含 " | "）。
def dh_int_or_unknown(t: str) -> int:
    if t == "":
        return 1
    if t == "int" or t == "bool" or t == "unknown":
        return 1
    if ir_find_sub(t, " | ") >= 0:
        return 1
    return 0


# C++ dict_fuse pure_op：纯指令（不改 dict、不抛、不分配）。
def dh_pure_op(ins: IRInst) -> int:
    op: str = ins.op
    if ir_op_in(DH_PURE_OPS, op) == 1:
        return 1
    if len(op) >= 4 and op[:4] == "bin.":
        return 1
    if len(op) >= 3 and op[:3] == "un.":
        return 1
    if len(op) >= 4 and op[:4] == "cmp.":
        return 1
    return 0


# C++ build_pred_counts：只数**显式** jump/branch 出边（fallthrough 不计；Branch 两目标
# 相同计两次，与 dict_bump/dict_fuse 里那两段内联循环逐位一致）。
def dh_pred_counts(f: IRFunc) -> list[int]:
    nb: int = len(f.blocks)
    preds: list[int] = ir_zero_list(nb)
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        if len(insts) > 0:
            t: IRInst = insts[len(insts) - 1]
            if t.op == "jump":
                tg: int = ir_parse_bb(t.args)
                if tg >= 0 and tg < nb:
                    preds[tg] += 1
            elif t.op == "branch":
                tg2: list[int] = ir_inst_bb_targets(t)
                k: int = 0
                while k < len(tg2):
                    if tg2[k] >= 0 and tg2[k] < nb:
                        preds[tg2[k]] += 1
                    k += 1
        bi += 1
    return preds


# C++ vreg_used_outside_block：v 是否在块 bi 之外被读（a/b/c/args；不含 dst）。
def dh_used_outside_block(f: IRFunc, v: int, bi: int) -> int:
    if v < 0:
        return 0
    bj: int = 0
    while bj < len(f.blocks):
        if bj != bi:
            insts: list[IRInst] = f.blocks[bj].insts
            ii: int = 0
            while ii < len(insts):
                k: int = 0
                while k < len(insts[ii].uses):
                    if insts[ii].uses[k] == v:
                        return 1
                    k += 1
                ii += 1
        bj += 1
    return 0


# 每 vreg 的静态类型文本（C++ fn.vreg_ty 的文本面；无注解 = ""）。
def dh_vreg_tys(f: IRFunc, nv: int) -> list[str]:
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


# C++ only_used_by 的 (块号, 块内下标) 版本：allowed 里的指令是唯一允许读写 v 的位置
# （身份比较在 pa 子集里不可用，改用位置集合表达「allowed[] 指针表」）。
def dh_pos_in(pos: list[int], p: int) -> int:
    k: int = 0
    while k < len(pos):
        if pos[k] == p:
            return 1
        k += 1
    return 0


def dh_only_used_by(f: IRFunc, v: int, bi: int, pos: list[int]) -> int:
    if v < 0:
        return 1
    bj: int = 0
    while bj < len(f.blocks):
        insts: list[IRInst] = f.blocks[bj].insts
        ii: int = 0
        while ii < len(insts):
            ok: int = 0
            if bj == bi:
                ok = dh_pos_in(pos, ii)
            if ok == 0:
                if insts[ii].dst == v:
                    return 0
                k: int = 0
                while k < len(insts[ii].uses):
                    if insts[ii].uses[k] == v:
                        return 0
                    k += 1
            ii += 1
        bj += 1
    return 1


# dict[K, V] 的 V 是否 int（C++ TyKind::Dict + sub[1] kind Int）。
def dh_dict_val_is_int(t: str) -> int:
    if len(t) < 7 or t[:5] != "dict[":
        return 0
    if t[len(t) - 1] != "]":
        return 0
    parts: list[str] = ir_split_top_commas(t[5:len(t) - 1])
    if len(parts) != 2:
        return 0
    if parts[1] != "int":
        return 0
    return 1


# ── #11 fuse_dict_bump（C++ dict_bump.cpp 逐行）──────────────────────
def dh_bump_function(f: IRFunc) -> int:
    changed: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        ins: list[IRInst] = f.blocks[bi].insts
        i: int = 0
        while i + 5 < len(ins):
            get: IRInst = ins[i]
            add: IRInst = ins[i + 1]
            ld1: IRInst = ins[i + 2]
            ld2: IRInst = ins[i + 3]
            inck: IRInst = ins[i + 4]
            # 「值的 retain」可选：值类型 unknown 时 RcIncUnknown，int 时没有
            # （int 不持有引用；dict.get 缺省值推断后计数器值类型就是 int）。
            incv_i: int = -1
            set_i: int = i + 5
            if i + 6 < len(ins):
                cand: IRInst = ins[i + 5]
                ok_incv: int = 0
                if (cand.op == "call.rt" and len(cand.uses) == 1 and
                        (dh_rt_name(cand) == DH_RT_RC_INC_UNKNOWN or
                         dh_rt_name(cand) == DH_RT_RC_INC)):
                    if cand.uses[0] == add.dst:
                        ok_incv = 1
                if ok_incv == 1:
                    incv_i = i + 5
                    set_i = i + 6
            if set_i >= len(ins):
                i += 1
                continue
            set_ins: IRInst = ins[set_i]
            match: int = 1
            if not (get.op == "call.rt" and dh_rt_name(get) == DH_RT_GET_OR and
                    len(get.uses) == 3):
                match = 0
            if match == 1:
                if not (add.op == "bin.add" and len(add.uses) == 2 and
                        add.uses[0] == get.dst and dh_int_or_unknown(add.typ) == 1):
                    match = 0
            if match == 1:
                if ld1.op != "load.slot" or ld2.op != "load.slot":
                    match = 0
            if match == 1:
                if not (inck.op == "call.rt" and dh_rt_name(inck) == DH_RT_RC_INC and
                        len(inck.uses) == 1):
                    match = 0
            if match == 1:
                if not (set_ins.op == "call.rt" and dh_rt_name(set_ins) == DH_RT_DICT_SET and
                        len(set_ins.uses) == 3 and set_ins.uses[2] == add.dst):
                    match = 0
            if match == 1:
                if dh_same_slot_only(f, get.uses[0], set_ins.uses[0]) == 0:
                    match = 0
            if match == 1:
                if dh_same_slot_only(f, get.uses[1], set_ins.uses[1]) == 0:
                    match = 0
            if match == 1:
                if dh_same_slot_only(f, inck.uses[0], set_ins.uses[1]) == 0:
                    match = 0
            if match == 0:
                i += 1
                continue
            # get.dst / add.dst 只被允许集合里的指令读写（C++ only_used_by）。
            allowed: list[int] = [i, i + 1, i + 2, i + 3, i + 4, set_i]
            if incv_i >= 0:
                allowed.append(incv_i)
            if dh_only_used_by(f, get.dst, bi, allowed) == 0:
                i += 1
                continue
            if dh_only_used_by(f, add.dst, bi, allowed) == 0:
                i += 1
                continue
            # 保留 ld1/ld2：它们定义了 bump 要用的 dict/key vreg。
            bump: IRInst = dh_new_inst("call.rt", -1, 1,
                                       DH_RT_BUMP + "(" + dh_vs(ld1.dst) + ", " +
                                       dh_vs(ld2.dst) + ", " + dh_vs(get.uses[2]) +
                                       ", " + dh_vs(add.uses[1]) + ")", "")
            ins[i] = ld1
            ins[i + 1] = ld2
            ins[i + 2] = bump
            erase_end: int = i + 6
            if incv_i >= 0:
                erase_end = i + 7
            popn: int = erase_end - (i + 3)
            k: int = 0
            while k < popn:
                ins.pop(i + 3)
                k += 1
            changed += 1
            i += 3
        bi += 1
    return changed


# ── #12/#15 fuse_dict_tryget 第一段（C++ dict_fuse.cpp 的 fuse_dict_tryget 前半）──
def dh_tryget_function(f: IRFunc) -> int:
    nb: int = len(f.blocks)
    if nb == 0:
        return 0
    types: list[str] = []
    preds: list[int] = dh_pred_counts(f)
    changed: int = 0
    bi: int = 0
    while bi < nb:
        ins: list[IRInst] = f.blocks[bi].insts
        if len(ins) < 2:
            bi += 1
            continue
        br: IRInst = ins[len(ins) - 1]
        if br.op != "branch":
            bi += 1
            continue
        tg: list[int] = ir_inst_bb_targets(br)
        T: int = tg[0]
        if T < 0 or T >= nb or T == bi or T == tg[1]:
            bi += 1
            continue
        if preds[T] != 1:
            bi += 1
            continue
        if len(br.uses) < 1:
            bi += 1
            continue
        cond: int = br.uses[0]
        # 从 branch 前一条向前找「dst==cond 的 contains 调用」（C++ 同向扫法）。
        ci: int = -1
        i: int = len(ins) - 2
        while i >= 0:
            x: IRInst = ins[i]
            if (x.dst == cond and x.op == "call.rt" and
                    dh_rt_name(x) == DH_RT_CONTAINS and len(x.uses) == 2):
                ci = i
                break
            i -= 1
        if ci < 0:
            bi += 1
            continue
        # contains 到分支之间必须全是纯指令（不得有调用/存储改变 dict）。
        tail_pure: int = 1
        k: int = ci + 1
        while k + 1 < len(ins):
            if dh_pure_op(ins[k]) == 0:
                tail_pure = 0
                break
            k += 1
        if tail_pure == 0:
            bi += 1
            continue
        tins: list[IRInst] = f.blocks[T].insts
        gi: int = -1
        k = 0
        while k < len(tins):
            if (tins[k].op == "call.rt" and dh_rt_name(tins[k]) == DH_RT_DICT_GET and
                    len(tins[k].uses) == 2):
                gi = k
                break
            if dh_pure_op(tins[k]) == 0:
                break
            k += 1
        if gi < 0:
            bi += 1
            continue
        # Only build the type index for functions with a fusion candidate.
        if len(types) == 0:
            types = dh_vreg_tys(f, ir_func_vreg_count(f))
        base: int = tins[gi].uses[0]
        if base < 0 or base >= len(types) or types[base] == "unknown" or types[base] == "":
            bi += 1
            continue
        cont: IRInst = ins[ci]
        getx: IRInst = tins[gi]
        if dh_same_slot(f, cont.uses[0], getx.uses[0]) == 0:
            bi += 1
            continue
        if dh_same_slot(f, cont.uses[1], getx.uses[1]) == 0:
            bi += 1
            continue
        # 新借用值槽：C++ fn.new_slot(get.ty) + slot_owned=false；文本只保留类型
        # （null -> "unknown"，与 type_name(nullptr) 一致）。
        slot_ty: str = getx.typ
        if slot_ty == "":
            slot_ty = "unknown"
        s: int = len(f.slot_tys)
        f.slot_tys.append(slot_ty)
        ir_inst_set(cont, cont.dst, cont.dash, "call.rt",
                    DH_RT_TRY_GET + "(" + dh_vs(cont.uses[0]) + ", " +
                    dh_vs(cont.uses[1]) + ")")
        # R76：运行时把命中值写进槽指针（C++ Inst.idx）——canonical 文本看不见，
        # 进程内交接给 rc_immortal_elide 的槽惰性数据流（否则该槽被当成恒惰性，
        # 命中支里对载入值的 RcInc 会被误删 -> 借用值当拥有值 dec，double free）。
        cont.rw_slot = s
        ir_inst_set(getx, getx.dst, 0, "load.slot", "s" + str(s))
        changed += 1
        bi += 1
    return changed


# ── dict_fuse.cpp 的 fuse_dict_count（R13：try_get 菱形 -> bump）────────
# 返回 [ok, set_i, cval, S]：ok=0 拒绝；S 只有 then 臂给出（else 臂回 -1）。
# 与 C++ parse_count_arm 的唯一差别：S 不来自 call.idx（文本不可见），而在 then 臂
# 形状里反推（值 = load.slot S + delta），随后按 C++ 同款守卫复核（见文件头 3）。
def dh_parse_arm(f: IRFunc, arm: list[IRInst], vt: list[str], has: list[int],
                 vals: list[int], is_then: int) -> list[int]:
    n: int = len(arm)
    if n < 2:
        return [0, 0, 0, -1]
    set_ins: IRInst = arm[n - 2]
    if not (set_ins.op == "call.rt" and dh_rt_name(set_ins) == DH_RT_DICT_SET and
            len(set_ins.uses) == 3):
        return [0, 0, 0, -1]
    v: int = set_ins.uses[2]
    # 值静态类型必须是 i64 int（bump 命中用 i64 加法；null 类型 C++ 也拒绝）。
    if v < 0 or v >= len(vt):
        return [0, 0, 0, -1]
    if vt[v] != "int":
        return [0, 0, 0, -1]
    # 前缀：只允许纯加载/常量/Mov 与对键的 RcInc；then 臂唯一允许的 Bin 是值 add。
    old_pos: int = -1
    add_v: int = -1
    i: int = 0
    while i < n - 2:
        inx: IRInst = arm[i]
        if inx.op == "call.rt" and dh_rt_name(inx) == DH_RT_RC_INC and len(inx.uses) == 1:
            # 只允许对键的 RcInc（键 load 可能在臂内，也可能在 C）。
            a: int = inx.uses[0]
            key_ok: int = 0
            j: int = 0
            while j < i:
                if arm[j].dst == a:
                    key_ok = 1
                    break
                j += 1
            if key_ok == 0:
                return [0, 0, 0, -1]
            i += 1
            continue
        op: str = inx.op
        is_bin: int = 0
        if len(op) >= 4 and op[:4] == "bin.":
            is_bin = 1
        if is_bin == 1:
            # then 臂唯一的 Bin：值 = 旧值 + 常量（后面再校验形状）。
            if is_then == 0 or inx.dst != v:
                return [0, 0, 0, -1]
        elif ir_op_in(DH_ARM_STRAIGHT_OPS, op) == 0:
            return [0, 0, 0, -1]
        if is_then == 1 and is_bin == 1 and inx.dst == v:
            if add_v != -1:
                return [0, 0, 0, -1]
            add_v = inx.dst
        i += 1
    if is_then == 0:
        if has[v] == 0:
            return [0, 0, 0, -1]
        return [1, n - 2, vals[v], -1]
    if add_v == -1:
        return [0, 0, 0, -1]
    # 找 add（C++: for i; i+2<n; 首个 dst==add_v 的指令）。
    ai: int = -1
    i = 0
    while i + 2 < n:
        if arm[i].dst == add_v:
            ai = i
            break
        i += 1
    if ai < 0:
        return [0, 0, 0, -1]
    add: IRInst = arm[ai]
    if add.op != "bin.add":
        return [0, 0, 0, -1]
    if add.typ != "int":
        return [0, 0, 0, -1]
    if len(add.uses) != 2:
        return [0, 0, 0, -1]
    # 一个操作数是臂内 load.slot（旧值），另一个是常量（const.int 定义）。
    old_v: int = -1
    cst_v: int = -1
    old_pos = -1
    side: int = 0
    while side < 2:
        opv: int = add.uses[side]
        di: int = -1
        j: int = 0
        while j < n - 2:
            if arm[j].dst == opv:
                di = j
                break
            j += 1
        if di >= 0 and arm[di].op == "load.slot":
            if old_v != -1:
                return [0, 0, 0, -1]
            old_v = opv
            old_pos = di
        else:
            if cst_v != -1:
                return [0, 0, 0, -1]
            cst_v = opv
        side += 1
    if old_v < 0 or cst_v < 0:
        return [0, 0, 0, -1]
    if cst_v >= len(has):
        return [0, 0, 0, -1]
    if has[cst_v] == 0:
        return [0, 0, 0, -1]
    # S = 旧值 load 的槽号；C++ 的「臂内 load.slot S 唯一」= 这里扫前缀计数必须为 1。
    s: int = dh_mem_slot(arm[old_pos])
    if s < 0:
        return [0, 0, 0, -1]
    cnt: int = 0
    j = 0
    while j < n - 2:
        if arm[j].op == "load.slot" and dh_mem_slot(arm[j]) == s:
            cnt += 1
        j += 1
    if cnt != 1:
        return [0, 0, 0, -1]
    return [1, n - 2, vals[cst_v], s]


def dh_count_function(f: IRFunc) -> int:
    if ir_func_has_handlers(f) == 1:
        return 0
    nb: int = len(f.blocks)
    if nb < 4:
        return 0
    preds: list[int] = dh_pred_counts(f)
    nv: int = ir_func_vreg_count(f)
    vt: list[str] = dh_vreg_tys(f, nv)
    # 函数内所有 ConstInt：dst -> imm（C++ count_int_consts，last-wins）。
    has: list[int] = ir_zero_list(nv)
    vals: list[int] = ir_zero_list(nv)
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "const.int" and ins.dst >= 0 and ins.dst < nv:
                has[ins.dst] = 1
                vals[ins.dst] = ir_parse_int_text(ins.args, "opt_dict const.int")
            ii += 1
        bi += 1
    changed: int = 0
    ci: int = 0
    while ci < nb:
        C: IRBlock = f.blocks[ci]
        cn: int = len(C.insts)
        if cn < 3:
            ci += 1
            continue
        br: IRInst = C.insts[cn - 1]
        if br.op != "branch":
            ci += 1
            continue
        tg: list[int] = ir_inst_bb_targets(br)
        T: int = tg[0]
        F: int = tg[1]
        if T < 0 or F < 0 or T >= nb or F >= nb:
            ci += 1
            continue
        if T == F or T == ci or F == ci:
            ci += 1
            continue
        if preds[T] != 1 or preds[F] != 1:
            ci += 1
            continue
        # try_get 必须是 branch 前一条，且结果只给 branch 用。
        call: IRInst = C.insts[cn - 2]
        if not (call.op == "call.rt" and dh_rt_name(call) == DH_RT_TRY_GET and
                len(call.uses) == 2 and len(br.uses) >= 1 and call.dst == br.uses[0]):
            ci += 1
            continue
        a0: int = call.uses[0]
        a1: int = call.uses[1]
        if a0 < 0 or a0 >= len(vt):
            ci += 1
            continue
        if dh_dict_val_is_int(vt[a0]) == 0:
            ci += 1
            continue
        # 键类型：内建原语（str/int/bool），无用户 dunder 副作用。
        if a1 < 0 or a1 >= len(vt):
            ci += 1
            continue
        kty: str = vt[a1]
        if kty != "str" and kty != "int" and kty != "bool":
            ci += 1
            continue
        # cond 只被 branch 使用（C++ 只查块外；块内不查）。
        cond: int = call.dst
        if dh_used_outside_block(f, cond, ci) == 1:
            ci += 1
            continue
        TB: IRBlock = f.blocks[T]
        FB: IRBlock = f.blocks[F]
        if len(TB.insts) < 2 or len(FB.insts) < 2:
            ci += 1
            continue
        tterm: IRInst = TB.insts[len(TB.insts) - 1]
        fterm: IRInst = FB.insts[len(FB.insts) - 1]
        if tterm.op != "jump" or fterm.op != "jump":
            ci += 1
            continue
        tM: int = ir_parse_bb(tterm.args)
        fM: int = ir_parse_bb(fterm.args)
        if tM != fM:
            ci += 1
            continue
        M: int = tM
        if M < 0 or M >= nb or M == ci or M == T or M == F:
            ci += 1
            continue
        ta: list[int] = dh_parse_arm(f, TB.insts, vt, has, vals, 1)
        fa: list[int] = dh_parse_arm(f, FB.insts, vt, has, vals, 0)
        if ta[0] == 0 or fa[0] == 0:
            ci += 1
            continue
        s: int = ta[3]
        # 值槽 S 不得在别处读写（删掉 try_get 后不能再有人读那个借用槽）。
        slot_ok: int = 1
        bj: int = 0
        while bj < nb and slot_ok == 1:
            insts2: list[IRInst] = f.blocks[bj].insts
            ii = 0
            while ii < len(insts2):
                op2: str = insts2[ii].op
                if op2 == "load.slot" or op2 == "store.slot":
                    if dh_mem_slot(insts2[ii]) == s:
                        in_t: int = 0
                        if bj == T:
                            in_t = 1
                        if in_t == 0 or op2 != "load.slot":
                            slot_ok = 0
                            break
                ii += 1
            bj += 1
        if slot_ok == 0:
            ci += 1
            continue
        # 两支里的 RcInc 只允许对键（bump 借键、不消费引用）。
        rc_ok: int = 1
        pas: int = 0
        while pas < 2 and rc_ok == 1:
            arm: list[IRInst] = TB.insts
            if pas == 1:
                arm = FB.insts
            ii = 0
            while ii + 1 < len(arm):
                x2: IRInst = arm[ii]
                if x2.op == "call.rt" and dh_rt_name(x2) == DH_RT_RC_INC and len(x2.uses) == 1:
                    if dh_same_slot(f, x2.uses[0], a1) == 0:
                        rc_ok = 0
                        break
                ii += 1
            pas += 1
        if rc_ok == 0:
            ci += 1
            continue
        tset: IRInst = TB.insts[ta[1]]
        fset: IRInst = FB.insts[fa[1]]
        # 两支的 dict/key 必须是 try_get 的同一位置（槽或全局）。
        if dh_same_slot(f, tset.uses[0], a0) == 0:
            ci += 1
            continue
        if dh_same_slot(f, tset.uses[1], a1) == 0:
            ci += 1
            continue
        if dh_same_slot(f, fset.uses[0], a0) == 0:
            ci += 1
            continue
        if dh_same_slot(f, fset.uses[1], a1) == 0:
            ci += 1
            continue
        # 两支里定义的 vreg 不得在块外使用（块会被清空）。
        defs_ok: int = 1
        pas = 0
        while pas < 2 and defs_ok == 1:
            arm = TB.insts
            arm_bi: int = T
            if pas == 1:
                arm = FB.insts
                arm_bi = F
            ii = 0
            while ii + 1 < len(arm):
                dv: int = arm[ii].dst
                if dv != -1 and dh_used_outside_block(f, dv, arm_bi) == 1:
                    defs_ok = 0
                    break
                ii += 1
            pas += 1
        if defs_ok == 0:
            ci += 1
            continue
        # 变换：pre = def - delta（按 2^64 回绕：bump 未命中插入 pre+delta = def）。
        pre: int = dh_wrap_i64(fa[2] - ta[2])
        vpre: int = nv
        cpre: IRInst = dh_new_inst("const.int", vpre, 0, str(pre), "int")
        vdel: int = nv + 1
        cdel: IRInst = dh_new_inst("const.int", vdel, 0, str(ta[2]), "int")
        bump: IRInst = dh_new_inst("call.rt", -1, 1,
                                   DH_RT_BUMP + "(" + dh_vs(a0) + ", " + dh_vs(a1) +
                                   ", " + dh_vs(vpre) + ", " + dh_vs(vdel) + ")", "")
        jmp: IRInst = dh_new_inst("jump", -1, 0, "bb" + str(M), "")
        C.insts.pop()
        C.insts.pop()
        C.insts.append(cpre)
        C.insts.append(cdel)
        C.insts.append(bump)
        C.insts.append(jmp)
        while len(TB.insts) > 0:
            TB.insts.pop()
        while len(FB.insts) > 0:
            FB.insts.pop()
        preds[T] -= 1
        preds[F] -= 1
        preds[M] -= 1
        changed += 1
        nv += 2
        vt.append("int")
        vt.append("int")
        ci += 1
    return changed


# fuse_dict_tryget 整体（C++ 同函数：第一段改写 -> 尾部 fuse_dict_count）。
# 返回 [tryget_n, count_n]。
def dh_tryget_and_count(f: IRFunc) -> list[int]:
    n1: int = dh_tryget_function(f)
    n2: int = dh_count_function(f)
    return [n1, n2]


# ── pass 入口（ir_run_pass dispatch）────────────────────────────────
def opt_pass_dict_bump(m: IRModule) -> list[int]:
    transformed: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        n: int = dh_bump_function(m.funcs[fi])
        if n > 0:
            changed_funcs += 1
        transformed += n
        fi += 1
    DICT_BUMP_STATS[0] += transformed
    DICT_BUMP_STATS[3] += changed_funcs
    return [transformed, 0, 0, changed_funcs]


def opt_pass_dict_tryget(m: IRModule) -> list[int]:
    tryget_n: int = 0
    count_n: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = dh_tryget_and_count(m.funcs[fi])
        tryget_n += r[0]
        count_n += r[1]
        if r[0] + r[1] > 0:
            changed_funcs += 1
        fi += 1
    DICT_TRYGET_STATS[0] += tryget_n
    DICT_TRYGET_STATS[1] += count_n
    DICT_TRYGET_STATS[3] += changed_funcs
    return [tryget_n, count_n, 0, changed_funcs]


# 文本级入口（harness / plain Python 参考实现复用；pa_compiler 走 opt_apply 同一路径）。
def opt_dict_bump_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_dict_bump(m)
    return ir_emit_text(m)


def opt_dict_tryget_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_dict_tryget(m)
    return ir_emit_text(m)


# 报告（--opt=dict_bump / --opt=dict_tryget / --opt-report 时由 opt_report 调用）。
def opt_dict_bump_report() -> str:
    return ("opt=dict_bump fused=" + str(DICT_BUMP_STATS[0]) + " changed_funcs=" +
            str(DICT_BUMP_STATS[3]))


def opt_dict_tryget_report() -> str:
    return ("opt=dict_tryget tryget=" + str(DICT_TRYGET_STATS[0]) + " count=" +
            str(DICT_TRYGET_STATS[1]) + " changed_funcs=" + str(DICT_TRYGET_STATS[3]))
