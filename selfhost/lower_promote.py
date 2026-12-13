# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_promote.py —— R74 新增段（lower 组尾）：容器元素域转换（stage0
# Lowerer::bad_elem / promote_container 的 list[int]->list[float] 拷贝循环）与
# 实参绑定统一入口 bind_coerce_ty（bind_args 两遍序：promote 后 coerce）。
# 顺序契约：lower_modmode.py → lower_promote.py（lower 组尾；各 harness 用显式
# 文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── R74 模块链：容器元素域转换（stage0 Lowerer::bad_elem / promote_container）──
# 背景：`list[int]` 传给 `list[float]` 形参（statistics.quantiles(list(range(..)))）
# 时 stage0 在 bind_args 里逐元素重建新列表；直接机器字直通会把 int 位模式当
# double 读（5e-324 一类的静默错值）。此处按同一判据发射拷贝循环。
def bad_elem1(from_ty: str, to_ty: str) -> int:
    # 单元素域比较（stage0 bad_elem 的 diff lambda）：float/big 域不同 = 要转换。
    if from_ty == "" or to_ty == "" or from_ty == "unknown" or to_ty == "unknown":
        return 0
    if (from_ty == IR_FLOAT) != (to_ty == IR_FLOAT):
        return 1
    if (from_ty == "big") != (to_ty == "big"):
        return 1
    return 0

def bad_elem_container(from_ty: str, to_ty: str) -> int:
    # stage0 Lowerer::bad_elem：同 kind 容器且元素域不同 → 1（需 promote）。
    if ty_is_list_ty(from_ty) == 1 and ty_is_list_ty(to_ty) == 1:
        fe: str = list_inner_ty(from_ty)
        te: str = list_inner_ty(to_ty)
        if bad_elem1(fe, te) == 1:
            return 1
        if ty_is_list_ty(fe) == 1 and ty_is_list_ty(te) == 1:
            return bad_elem_container(fe, te)
        return 0
    if ty_is_dict_ty(from_ty) == 1 and ty_is_dict_ty(to_ty) == 1:
        if (bad_elem1(dict_key_ty(from_ty), dict_key_ty(to_ty)) == 1 or
                bad_elem1(dict_val_ty(from_ty), dict_val_ty(to_ty)) == 1):
            return 1
        return 0
    if ty_is_set_ty(from_ty) == 1 and ty_is_set_ty(to_ty) == 1:
        return bad_elem1(set_elem_ty(from_ty), set_elem_ty(to_ty))
    return 0

def promote_container(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # 返回 -1 = 该形态未建模（调用方 fail-closed）。子集：list[int|bool] ->
    # list[float]（隐式数值加宽；stage0 promote_container 的 promote.cond 循环）。
    if ty_is_list_ty(from_ty) == 1 and ty_is_list_ty(to_ty) == 1:
        fe: str = list_inner_ty(from_ty)
        te: str = list_inner_ty(to_ty)
        if (fe == IR_INT or fe == IR_BOOL) and te == IR_FLOAT:
            return promote_list_i2f(m, f, v, from_ty, to_ty, fe, te)
    return -1

def promote_list_i2f(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str,
                     fe: str, te: str) -> int:
    # 拷贝循环：out = pa_list_new(0, list_kind(list[float])) → for i in 0..len(src):
    #   append(out, convert(src[i]))。所有权：out 是新堆值进临时栈（stage0
    # push_temp 同口径），append 的 float 元素非堆（heap_arg(4)）。
    lk: int = seq_list_kind(to_ty)
    z0: int = e_const_int(m, f, 0)
    out: int = e_call_rt(m, f, "pa_list_new", to_ty, [z0, e_const_int(m, f, lk)])
    rc_temp_push(m, f, out)
    out_s: int = fn_slot_new(f, to_ty)
    # out 槽在函数出口按 owned 堆槽释放（release_heap_slots），槽要自己持有一份
    # 引用：创建值 +1 归临时栈，这里再 retain 一份给槽。
    rc_inc(m, f, out)
    e_store_slot(m, f, out_s, out)
    src_s: int = fn_slot_new(f, from_ty)
    # 源列表槽同口径（槽在出口释放）：retain 一份给槽，借用/临时那份照旧由
    # 表达式侧清理。
    rc_inc(m, f, v)
    e_store_slot(m, f, src_s, v)
    n_s: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, n_s, e_len(m, f, e_load_slot(m, f, src_s, from_ty)))
    i_s: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, i_s, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "promote.list.cond")
    body: int = fn_new_block(f, "promote.list.body")
    end: int = fn_new_block(f, "promote.list.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    c1: int = e_cmp(m, f, "lt", e_load_slot(m, f, i_s, IR_INT),
                    e_load_slot(m, f, n_s, IR_INT))
    e_branch(m, f, c1, body, end)
    fn_switch(f, body)
    ev: int = e_index_get(m, f, e_load_slot(m, f, src_s, from_ty),
                         e_load_slot(m, f, i_s, IR_INT), fe)
    cv: int = coerce(m, f, ev, fe, te)
    e_call_rt_void(m, f, "pa_list_append",
                   [e_load_slot(m, f, out_s, to_ty), cv,
                    e_const_int(m, f, heap_arg_of(te))])
    inc: int = e_bin(m, f, "add", e_load_slot(m, f, i_s, IR_INT),
                     e_const_int(m, f, 1))
    e_store_slot(m, f, i_s, inc)
    e_jump(m, f, cond)
    fn_switch(f, end)
    return e_load_slot(m, f, out_s, to_ty)

def bind_coerce_ty(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # stage0 bind_args 的实参转换两步：容器元素域不同先 promote_container，
    # 再做标量/洞 coerce（coerce 对同 kind 容器是空操作）。
    if bad_elem_container(from_ty, to_ty) == 1:
        pc: int = promote_container(m, f, v, from_ty, to_ty)
        if pc < 0:
            unsup("argument element conversion not supported: " + from_ty +
                  " -> " + to_ty)
        v = pc
    return coerce(m, f, v, from_ty, to_ty)
