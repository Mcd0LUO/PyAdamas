# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 字符串追加优化与序列元素存储。
# 顺序契约：lower_expr2.py → lower_sequence_ops.py（由 tools/selfhost_manifest.py 拼接）。
# ── R43-SPLIT-HEADER 结束 ──


# 优化档位下的字符串原地追加。
# `s = s + t`（s = 唯一所有者的 str 局部槽）整形成
#   slot.addr s ; <t 的 load 留在原位> ; call.rt pa_str_iadd_slot(%slotaddr, %t)
# 仅在以下指令窗口证明唯一所有权后才可复用字符串：
#   load.slot s | load.slot t(≠s,str) 或 const.str | bin.add(str) | rc_temp |
#   rc_temp_take | load.slot s | store.slot s | rc_dec(旧值)，
# 且两处 load.slot s 的 vreg 各只用一次。改写：i 行改 slot.addr（复用其 dst；
# 未设 ty → 类型注释留空）、i+2 改 call.rt（dst 清 -1）、删 i+3..i+7；
# i+1（t 的 load）必须留原位（连删会让实参未定义）。vreg 编号
# 不变（bin 结果成幽灵 vreg，vreg_ty 同样不缩）。全局版本（load/store.
# global 窗口）尚未移植：当前语料 42 例 -O2 lowering 差中 0 例命中，属负结论。

def rec_count_use(f: IrFn, v: int) -> int:
    count: int = 0
    for block in f.blocks:
        for rec in block.insts:
            for reg in borrow_operands(rec):
                if reg == v:
                    count += 1
    return count

# ── M2：-O2 lowering 的「序列元素装载免边界检查」小助手 ──
# 通用判据：
# opt_level>=1 且（物化后的）序列是 list/tuple 时元素装载发 index.get.unchecked。
# 这里按 pa 的「原始类型 + 物化后类型文本」两个入参判定：str/bytes 物化成 list 后
# 同样命中（在转换后改写 seq_ty）；dict/set/range 物化成 list 但不
# 走下标装载，按原始类型排除。
def opt_seq_unchk(m: IrMod, orig_ty: str, conv_ty: str) -> int:
    if m.options.level < 1 or not conv_ty.startswith("list["):
        return 0
    if ty_is_list_ty(orig_ty) == 1 or orig_ty == IR_STR or orig_ty == "bytes":
        return 1
    return 0

def e_index_get_opt(m: IrMod, f: IrFn, base: int, idx: int, ty: str, unchk: int) -> int:
    if unchk == 1:
        return e_index_get_unchecked(m, f, base, idx, ty)
    return e_index_get(m, f, base, idx, ty)

def str_iadd_refine_fn(f: IrFn) -> None:
    bi: int = 0
    while bi < len(f.blocks):
        ins: list[Rec] = f.blocks[bi].insts
        i: int = 0
        while i + 7 < len(ins):
            l1: Rec = ins[i]
            l2: Rec = ins[i + 1]
            bn: Rec = ins[i + 2]
            t1: Rec = ins[i + 3]
            t2: Rec = ins[i + 4]
            l3: Rec = ins[i + 5]
            st: Rec = ins[i + 6]
            dc: Rec = ins[i + 7]
            ok: bool = False
            s: int = -1
            if bn.op == "bin.add" and bn.typ == IR_STR and l1.op == "load.slot" and l1.dst >= 0:
                s = rec_slot(l1)
                if s >= 0 and s < len(f.slot_ty) and f.slot_ty[s] == IR_STR:
                    b_ok: bool = False
                    if l2.op == "const.str" and l2.dst >= 0:
                        b_ok = True
                    elif l2.op == "load.slot" and l2.dst >= 0:
                        s2: int = rec_slot(l2)
                        if s2 >= 0 and s2 != s and s2 < len(f.slot_ty) and f.slot_ty[s2] == IR_STR:
                            b_ok = True
                    if b_ok:
                        ab: list[int] = borrow_operands(bn)
                        ok = len(ab) == 2 and ab[0] == l1.dst and ab[1] == l2.dst
            if ok:
                if ls_unary_rt(t1, "pa_rc_temp", bn.dst):
                    if ls_unary_rt(t2, "pa_rc_temp_take", bn.dst):
                        if l3.op == "load.slot" and rec_slot(l3) == s and st.op == "store.slot":
                            if (rec_slot(st) == s and rec_value(st) == bn.dst
                                    and ls_unary_rt(dc, "pa_rc_dec", l3.dst)
                                    and rec_count_use(f, l1.dst) == 1
                                    and rec_count_use(f, l3.dst) == 1):
                                addr: Rec = rec_storage("slot.addr", s, -1)
                                addr.dst = l1.dst
                                addr.line = l1.line
                                rec_seal(addr)
                                ins[i] = addr
                                append: Rec = rec_call("call.rt", "pa_str_iadd_slot", [l1.dst, l2.dst])
                                append.dash = 1
                                append.line = bn.line
                                rec_seal(append)
                                ins[i + 2] = append
                                kd: int = 0
                                while kd < 5:
                                    ins.pop(i + 3)
                                    kd += 1
            i += 1
        bi += 1

# ── T-COV B15：容器元素种类 / 切片类型 / 动态元素写入 ────────────────
# lower 的 list_kind/store_list_elem/heap_arg 同口径的辅助表。pa 此前
# 的 append/下标写只认「容器元素类型已知且与值同型」；B15 容器族里大量
# list[unknown]（裸 list 注解/混合字面量）写入需要按容器种类分派 pa_list_prep。
def tuple_slice_ty(scope_ctx: PyImportContext, ty: str) -> str:
    # 静态 tuple 切片的结果类型：变长 tuple[E, ...]。
    ets: list[str] = scope_ctx.semantic.types.tuple_elements(ty)
    e0: str = ""
    i: int = 0
    while i < len(ets):
        t: str = ets[i]
        if t == "...":
            i += 1
            continue
        if e0 == "":
            e0 = t
        elif e0 != t:
            unsup("slice of " + ty)
        i += 1
    if e0 == "":
        unsup("slice of " + ty)
    return "tuple[" + e0 + ", ...]"


def nonlist_slice_ty(scope_ctx: PyImportContext, bt: str) -> str:
    # 非 str/list 的切片结果类型：bytes → bytes；同构 tuple → tuple[E, ...]。
    if bt == "bytes":
        return "bytes"
    if ty_is_tuple_ty(bt) == 1:
        return tuple_slice_ty(scope_ctx, bt)
    unsup("slice of " + bt)
    return ""


def write_kind_of(imports_ctx: PyImportContext, ty: str) -> int:
    # 写入点的值种类：0 非堆标量 / 1 堆 / 2 unknown / 4 float。
    if ty == IR_FLOAT:
        return 4
    return own_kind_of(imports_ctx, ty)


def heap_arg_of(imports_ctx: PyImportContext, ty: str) -> int:
    # ListAppend/ListPrep 的 heap 实参：0 / 1 / 2 / 4。
    if ty in ("", "unknown"):
        return 2
    if ty == IR_FLOAT:
        return 4
    if is_heap(imports_ctx, ty) == 1:
        return 1
    return 0


def seq_list_kind(imports_ctx: PyImportContext, ty: str) -> int:
    # list_kind：0 非堆 / 1 堆 / 2 unknown 或混合 / 3 未定（洞）/ 4 全 float。
    if not ty.startswith("list["):
        return -1
    inner: str = ty[5:len(ty) - 1]
    if inner in ("", "unknown"):
        return 3
    if inner == IR_FLOAT:
        return 4
    return own_kind_of(imports_ctx, inner)


def take_owned_fresh(m: IrMod, f: IrFn, v: int, dst_ty: str, src_ty: str) -> int:
    # move_fresh：fresh 且任一侧是堆 → rc_temp_take 转移所有权（净 push -1）。
    if is_heap(m.imports, dst_ty) == 0 and is_heap(m.imports, src_ty) == 0:
        return 0
    if fresh_take(f, v) == 0:
        return 0
    rc_temp_take(m, f, v)
    f.rc_pushes -= 1
    return 1


def store_list_elem_pa(m: IrMod, f: IrFn, recv: int, recv_ty: str, v: int,
                       vty: str, owned: int) -> None:
    # store_list_elem：容器未定型（3）/种类冲突/值 unknown 时
    # 交给运行时 pa_list_prep 定型并 retain；混合容器（2）只按堆性 retain。
    lk: int = seq_list_kind(m.imports, recv_ty)
    if lk <= 0:
        # 非堆元素容器（lk 0）：写入不涉及 retain/prep（retain_elem(0) 直返）。
        return
    vk: int = write_kind_of(m.imports, vty)
    if lk == 2:
        if owned == 0:
            retain_elem_kind(m, f, v, 2, vty)
        return
    if lk == 3 or lk != vk:
        e_call_rt_void(m, f, "pa_list_prep",
                       [recv, v, e_const_int(m, f, vk), e_const_int(m, f, owned)])
        return
    if owned == 0:
        retain_elem_kind(m, f, v, lk, vty)


def retain_elem_kind(m: IrMod, f: IrFn, v: int, kind: int, vty: str) -> None:
    # retain_elem(v, kind)：kind 0 直返；堆源 rc_inc；unknown 源按注册表
    # retain（float 的 kind 4 非堆 → 不 retain）。
    if kind == 0:
        return
    # 先看 coerce 后真正写入的值；float → unknown 已装箱，原浮点类型
    # 不能再决定所有权。临时栈清理后容器必须仍持有这份引用。
    if kind == 2 and vty == IR_FLOAT and fn_vty(f, v) == "unknown":
        rc_inc_unknown(m, f, v)
        return
    if is_heap(m.imports, vty) == 1:
        rc_inc(m, f, v)
        return
    if vty in ("unknown", ""):
        rc_inc_unknown(m, f, v)
