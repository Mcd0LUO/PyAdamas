# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_builtin2_a.py ——从 lower_builtin2.py 尾段切出（原行 1191-1229：
# 内置枚举/迭代助手 gen_enumerate_call 等；纯文本切片，<=1200 行硬限）。
# 顺序契约：lower_builtin2.py → lower_builtin2_a.py → lower_builtin3.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def zip_strict_args(m: IrMod, f: IrFn, env: Env, sn: Node) -> list[int]:
    # strict 关键字值在所有位置实参求值后求值；缺省/字面量 False 返回空尾参。
    if sn.kind == "":
        return []
    sv: int = gen_expr(m, f, env, sn)
    return [truth_val(m, f, env, sv, expr_type(m, env, sn))]

def zip_rows_ty(elems: list[str]) -> str:
    # zip() 为空列表；zip(x) 为一元组；2+ 参数为定长元组。
    if len(elems) == 0:
        return "list[unknown]"
    if len(elems) == 1:
        return "list[tuple[" + elems[0] + "]]"
    s: str = "list[tuple[" + elems[0]
    i: int = 1
    while i < len(elems):
        s += ", " + elems[i]
        i += 1
    return s + "]]"

def gen_dynattr_reflect_unknown(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    dyn_meta_enable(m.imports, -1, 1 if m.policy.dynamic_values else 0)
    args: list[Node] = grp(n, "args:")
    obj: int = gen_expr(m, f, env, args[0])
    nm: int = gen_expr(m, f, env, args[1])
    if cnm == "hasattr":
        return e_call_rt(m, f, "pa_dyn_has_attr", IR_BOOL, [obj, nm])
    if cnm == "setattr":
        vsrc: str = expr_type(m, env, args[2])
        vv: int = gen_expr(m, f, env, args[2])
        bv: int = coerce(m, f, vv, vsrc, "unknown")
        e_call_rt_void(m, f, "pa_dyn_set_attr", [obj, nm, bv])
        return e_const_none(m, f)
    if len(args) == 2:
        gv: int = e_call_rt(m, f, "pa_dyn_get_attr_need", "unknown", [obj, nm])
    else:
        dv: int = gen_expr(m, f, env, args[2])
        gv = e_call_rt(m, f, "pa_dyn_get_attr_or", "unknown", [obj, nm, dv])
    rc_temp_push_unknown(m, f, gv)
    return gv

def enum_expr_elem_ty(scope_ctx: PyImportContext, sty: str) -> str:
    # typecheck 的 enumerate 结果元素类型（list[tuple[int, E]] 的 E）：
    # str→str、list[T]→T、dict[K,V]→K、bytes/range→int、set[T]→T；
    # 定长 tuple 只在**同构**时取元素类型，异构退化成 unknown（join 失败）；
    # 其余（含未知）→ unknown。实测 IR 逐条对齐（c_enum3/4/6）。
    if sty == IR_STR:
        return IR_STR
    if sty == "bytes":
        return IR_INT
    if ty_is_list_ty(sty) == 1:
        return scope_ctx.semantic.types.list_element(sty)
    if ty_is_dict_ty(sty):
        return scope_ctx.semantic.types.dict_key(sty)
    if ty_is_range_ty(sty):
        return IR_INT
    if sty.startswith("set[") and sty[len(sty) - 1] == "]":
        return sty[4:len(sty) - 1]
    if ty_is_tuple_ty(sty) == 1:
        ets: list[str] = scope_ctx.semantic.types.tuple_elements(sty)
        if not ets:
            return "unknown"
        i: int = 1
        while i < len(ets):
            if ets[i] != ets[0]:
                return "unknown"
            i += 1
        return ets[0]
    return "unknown"


def enum_for_elem_ty(scope_ctx: PyImportContext, sty: str) -> str:
    # lower_for_enumerate 的 ety（快路径 index.get 的静态类型）：
    # 异构 tuple 不能拿首个位置的类型解释整行。
    if sty == IR_STR:
        return IR_STR
    if ty_is_list_ty(sty) == 1:
        return scope_ctx.semantic.types.list_element(sty)
    if ty_is_dict_ty(sty):
        return scope_ctx.semantic.types.dict_key(sty)
    if sty.startswith("set[") and sty[len(sty) - 1] == "]":
        return sty[4:len(sty) - 1]
    if ty_is_tuple_ty(sty) == 1:
        return tuple_iter_elem_ty(scope_ctx, sty)
    return "unknown"


def countable_ty(sty: str) -> bool:
    # is_countable：按下标直取的元素容器（list/tuple/str/dict/set）。
    if ty_is_list_ty(sty) == 1:
        return True
    if ty_is_tuple_ty(sty) == 1:
        return True
    if sty == IR_STR:
        return True
    if ty_is_dict_ty(sty):
        return True
    if sty.startswith("set[") and sty[len(sty) - 1] == "]":
        return True
    return False


def builtin_name_free(m: IrMod, f: IrFn, nm: str) -> bool:
    # is_builtin：名字没有被用户函数/局部槽/全局绑定遮蔽。
    if fn_find(m, nm) > 0:
        return False
    if fn_slot_find(f, nm) >= 0:
        return False
    return not (gfind(m, nm) >= 0)

# 只在 classmethod 首参上调用真实的类对象构造器，不把普通实例当类。
def cm_ctor_gen(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, ci: Cls) -> int:
    if env.class_receiver == "" or fn0.head != "Name(" + env.class_receiver + ")":
        return -1
    if ci.is_exc == 1 or len(f.params) == 0 or param_slot_stored(f, f.params[0]):
        unsup("invalid or reassigned classmethod receiver")
    # 真实类可能是继承工厂的子类。构造签名必须可由声明类确定。
    for child in m.imports.registry.items:
        if child.cid != ci.cid and mi_mro_has(child.mro, ci.cid) == 1:
            if "__init__" in child.methods:
                unsup("inherited classmethod with overridden constructor")
    cls_v: int = gen_expr(m, f, env, fn0)
    cls_t: int = e_mov(m, f, cls_v, "type[" + ci.name + "]")
    ctor: int = e_call_rt(m, f, "pa_class_ctor", IR_INT, [cls_t])
    mi: int = cls_lk_find(ci, "__init__")
    avs: list[int] = []
    pins: list[int] = []
    if mi >= 0:
        if is_class_factory_method(m.imports.registry.items[ci.lk_owner[mi]].method_defs[ci.lk_own[mi]]) == 1:
            unsup("classmethod constructor")
        avs = method_payload(m, f, env, n, ci, mi, pins)
    elif len(maybe_grp(n, "args:")) != 0 or call_has_keywords(n) == 1:
        unsup("factory constructor takes no arguments")
    res: int = e_call_ind(m, f, ctor, ci.name, avs)
    rc_temp_push(m, f, res)
    release_arguments(m, f, pins)
    return res


def gen_enumerate_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # enumerate：start 先求值，再物化源为 list，最后
    # pa_enumerate_list[_start]（结果 list[tuple[int, elem]]）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 2:
        unsup("enumerate() takes 1 or 2 arguments")
    estart: int = e_const_int(m, f, 0)
    if len(args) == 2:
        st: str = expr_type(m, env, args[1])
        if st != IR_INT and st != IR_BOOL:
            unsup("enumerate() start must be an int")
        sv: int = gen_expr(m, f, env, args[1])
        estart = coerce(m, f, sv, st, IR_INT)
    se: list[str] = [""]
    # 空 list 字面量作 enumerate 实参时保持元素洞 list[unknown]（typed
    # literal；与 zip 的 zip_seq_lower 同口径），否则会按外层 expect 定型成
    # list[int]，导致 enumerate/list() 结果元素类型与 print 路径全段 IR 漂移。
    x: int = 0
    if args[0].kind == "SEQ" and args[0].head == "List" and len(args[0].kids) == 0:
        ex0: str = m.expect
        m.expect = "list[unknown]"
        x = seq_as_list_lower(m, f, env, args[0], se)
        m.expect = ex0
    else:
        x = seq_as_list_lower(m, f, env, args[0], se)
    ty: str = "list[tuple[int, " + se[0] + "]]"
    v: int = -1
    if len(args) == 2:
        v = e_call_rt(m, f, "pa_enumerate_list_start", ty, [x, estart])
    else:
        v = e_call_rt(m, f, "pa_enumerate_list", ty, [x])
    rc_temp_push_borrowed(m, f, v)
    return v

def gen_reversed_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # reversed：源物化成 list 后 pa_list_reversed
    # （类 __reversed__ / deque 分支未建模 → fail-closed）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("reversed() takes exactly one argument")
    base: str = expr_type(m, env, args[0])
    if iter_m_total(m.imports, base, "__reversed__", 0):
        rt: str = iter_m_ret(m.imports, base, "__reversed__")
        recv: int = gen_expr(m, f, env, args[0])
        rv: int = e_vcall(m, f, iter_m_slot(m.imports, base, "__reversed__"), rt, [recv])
        rc_method_result(m, f, rv, rt)
        return rv
    if classic_iter_elem_ty(m.imports, base) != "":
        # CPython 对只有 __iter__/__next__（无 __reversed__ 或序列协议）的对象抛
        # TypeError；不能沿用通用 seq_as_list 物化把纯迭代器静默反转。
        unsup("reversed() over iterator without __reversed__: " + base)
    se: list[str] = [""]
    # 空 list 字面量实参保持元素洞 list[unknown]（与 enumerate/zip 同口径）。
    x: int = zip_seq_lower(m, f, env, args[0], se)
    ty: str = "list[" + se[0] + "]"
    v: int = e_call_rt(m, f, "pa_list_reversed", ty, [x])
    rc_temp_push_borrowed(m, f, v)
    return v

def for_pair_target_tys(m: IrMod, env: Env, iter_n: Node, ity: str) -> list[str]:
    # for <2 名元组目标> in enumerate/zip(...) 的逐元素静态类型（探测用；
    # 推断/槽定型阶段 f 还不存在，只用模块级 fn/global 判「内建未被遮蔽」）。
    out: list[str] = []
    if iter_n.kind == "CALL":
        fk: list[Node] = maybe_grp(iter_n, "func:")
        if len(fk) == 1 and is_name_expr(fk[0]):
            bnm: str = head_args(fk[0].head)
            args: list[Node] = maybe_grp(iter_n, "args:")
            free: bool = True
            if fn_find(m, bnm) > 0 or gfind(m, bnm) >= 0:
                free = False
            if free and bnm == "enumerate":
                if len(args) == 1:
                    sty: str = expr_type(m, env, args[0])
                    if countable_ty(sty):
                        out.append(IR_INT)
                        out.append(enum_for_elem_ty(m.imports, sty))
                        return out
                if len(args) >= 1:
                    out.append(IR_INT)
                    if args[0].kind == "SEQ" and args[0].head == "List" and len(args[0].kids) == 0:
                        out.append("unknown")
                    else:
                        out.append(enum_expr_elem_ty(m.imports, expr_type(m, env, args[0])))
                    return out
            if free and bnm == "zip" and len(args) == 2:
                aty: str = expr_type(m, env, args[0])
                bty: str = expr_type(m, env, args[1])
                if countable_ty(aty) and countable_ty(bty):
                    out.append(enum_for_elem_ty(m.imports, aty))
                    out.append(enum_for_elem_ty(m.imports, bty))
                    return out
    if ty_is_tuple_ty(ity) == 1:
        ets: list[str] = m.semantic.types.tuple_elements(ity)
        if len(ets) == 2:
            out.append(ets[0])
            out.append(ets[1])
    return out


def gen_dict_pairs_call(m: IrMod, f: IrFn, env: Env, n: Node,
                        argsd: list[Node], tyd: str) -> int:
    # dict(可迭代的 (k, v) 对)：builtin dict 的 DictFromPairs 形态
    # (seq, hash_key_kind, own_key, own_val, hslot, eslot)；类键的
    # __hash__/__eq__ vcall 槽未建模 → fail-closed。
    ktd2: str = m.semantic.types.dict_key(tyd)
    vtd2: str = m.semantic.types.dict_value(tyd)
    if ktd2 == "" or vtd2 == "":
        unsup("dict() pair element type")
    if ty_is_cls(m.imports, ktd2) or pymodcls_is_ty(m.imports, ktd2):
        unsup("dict() from pairs with class key (__hash__ 槽未建模)")
    sed: list[str] = [""]
    xsd: int = seq_as_list_lower(m, f, env, argsd[0], sed)
    kkd2: int = 9 if ktd2 == "big" else key_kind_of(ktd2)
    ad1: int = e_const_int(m, f, kkd2)
    ad2: int = e_const_int(m, f, own_kind_of(m.imports, ktd2))
    ad3: int = e_const_int(m, f, own_kind_of(m.imports, vtd2))
    ad4: int = e_const_int(m, f, -1)
    ad5: int = e_const_int(m, f, -1)
    dpd: int = e_call_rt(m, f, "pa_dict_from_pairs", tyd,
                         [xsd, ad1, ad2, ad3, ad4, ad5])
    mark_dict_typed(m, f, dpd, tyd)
    rc_temp_push_borrowed(m, f, dpd)
    return dpd


def classic_iter_val_list(m: IrMod, f: IrFn, v: int, ty: str) -> int:
    # 实参已求值为 v 的消费方共用：只调一次 __iter__ 并按经典协议物化成
    # list[元素]（结果已在临时栈），不重复执行实参表达式的副作用。
    it_ty: str = iter_m_ret(m.imports, ty, "__iter__")
    return user_class_iter_to_list_v(m, f, v, ty, it_ty)


# ── B13：sum(iterable[, start]) 的静态结果类型与降级──
def agg_seq_ty(m: IrMod, env: Env, arg: Node) -> str:
    # typecheck：空 list 字面量的元素域是洞（list[unknown]），聚合降级
    # 按 tc_.type_of(args[0]) 取。
    # 不能走 expr_type 的「空 list 无 expect → 默认 list[int]」近似：sum([], 0.5)
    # 会让分派/槽类型漂移成 list[int]，通用标量回路形态不同。
    if arg.kind == "SEQ" and arg.head == "List" and len(arg.kids) == 0:
        return "list[unknown]"
    # 0.952：用户类可迭代对象（__iter__ 返回生成器）按物化后的 list 元素域
    # （lower_sum 的 user_iter_to_list 分支）。
    st: str = expr_type(m, env, arg)
    uct: str = user_iter_list_ty(m.imports, st)
    if uct != "":
        return uct
    cct: str = classic_iter_elem_ty(m.imports, st)
    if cct != "":
        return cct
    return expr_type(m, env, arg)

def gen_agg_seq(m: IrMod, f: IrFn, env: Env, arg: Node) -> int:
    # 空 list 字面量实参按 typed literal list[unknown] 生成（与 enumerate/zip 的
    # m.expect 口径一致），避免外层 expect 把它定型成具体元素域。
    if arg.kind == "SEQ" and arg.head == "List" and len(arg.kids) == 0:
        ex: str = m.expect
        m.expect = "list[unknown]"
        v: int = gen_expr(m, f, env, arg)
        m.expect = ex
        return v
    # 0.952：用户类可迭代对象物化成 list。
    st: str = expr_type(m, env, arg)
    if user_iter_list_ty(m.imports, st) != "":
        return user_iter_to_list(m, f, env, arg, st)
    if classic_iter_elem_ty(m.imports, st) != "":
        return user_class_iter_to_list(m, f, env, arg, st)
    return gen_expr(m, f, env, arg)


def sum_num_domain(et: str) -> str:
    # typecheck sum：浮点域保持 float、big 保持 big；其余数值域
    # （int/bool/定宽）与非数值元素统一按 int 累加（C 整数提升口径）。
    if et == IR_FLOAT:
        return IR_FLOAT
    if et == "big":
        return "big"
    return IR_INT


def sum_promote_ty(res: str, st: str) -> str:
    # promote：big 吸收一切；float 优先于 int。
    if res == "big" or st == "big":
        return "big"
    if res == IR_FLOAT or st == IR_FLOAT:
        return IR_FLOAT
    return IR_INT


def sum_builtin_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    # typecheck sum 结果类型 = 元素域提升（默认起始 0 是 int，
    # bool/定宽元素先提升成 int），再与第二实参 promote。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 2:
        unsup("sum argument count")
    st: str = expr_type(m, env, args[0])
    et: str = seq_elem_ty_l(m.imports, st)
    res: str = sum_num_domain(et)
    if len(args) == 2:
        at: str = expr_type(m, env, args[1])
        res = sum_promote_ty(res, at)
    return res


def sum_generator(m: IrMod, f: IrFn, env: Env, args: list[Node], gt: str, acc: str) -> int:
    # 先创建生成器并求值 start，再逐项消费；生成器没有可用的长度和下标。
    et: str = generator_elem_ty(gt)
    if (et != IR_INT and et != IR_BOOL and et != IR_FLOAT) or acc == "big":
        unsup("sum generator element type " + et)
    it: int = gen_expr(m, f, env, args[0])
    src: int = fn_slot_new(f, gt)
    store_gen_slot(m, f, src, it, gt)
    init: int = -1
    if len(args) == 2:
        sty: str = expr_type(m, env, args[1])
        if sty != IR_INT and sty != IR_BOOL and sty != IR_FLOAT:
            unsup("sum generator start " + sty)
        init = coerce(m, f, gen_expr(m, f, env, args[1]), sty, acc)
    elif acc == IR_FLOAT:
        init = e_const_float(m, f, 0.0)
    else:
        init = e_const_int(m, f, 0)
    total: int = fn_slot_new(f, acc)
    e_store_slot(m, f, total, init)
    ok: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ok, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "sum.gen.next")
    body: int = fn_new_block(f, "sum.gen.body")
    done: int = fn_new_block(f, "sum.gen.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    v: int = e_call_rt(m, f, "pa_gen_next_opt", "unknown",
                       [e_load_slot(m, f, src, gt), e_slot_addr(m, f, ok)])
    e_branch(m, f, e_load_slot(m, f, ok, IR_INT), body, done)
    fn_switch(f, body)
    add: int = coerce(m, f, e_mov(m, f, v, et), et, acc)
    e_store_slot(m, f, total, e_bin_ty(m, f, "add", acc, e_load_slot(m, f, total, acc), add))
    e_jump(m, f, cond)
    fn_switch(f, done)
    return e_load_slot(m, f, total, acc)
