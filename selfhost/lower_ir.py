# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_ir.py —— selfhost/lower_base.py 第 2/3 段（原行 900-1762，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_base.py → lower_ir.py → lower_import.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def is_noreturn_rt(text: str) -> int:
    # 从 "call.rt <name>(...)" 文本取 <name>，比对 stage0 的 noreturn 清单。
    p: int = text.find("call.rt ")
    if p < 0:
        return 0
    q: int = text.find("(")
    if q < 0:
        return 0
    nm: str = text[p + 8:q]
    if nm == "pa_raise" or nm == "pa_raise_value" or nm == "pa_raise_value_from":
        return 1
    if nm == "pa_raise_instance":
        return 1
    if nm == "pa_reraise" or nm == "pa_exc_reraise":
        return 1
    if nm == "pa_eh_raise" or nm == "pa_eh_raise_value_from":
        return 1
    if nm == "pa_eh_reraise" or nm == "pa_eh_rethrow":
        return 1
    return 0

def fn_def(m: IrMod, f: IrFn, ty: str, body: str) -> int:
    v: int = f.nv
    f.nv += 1
    f.vtypes.append(ty)
    f.vnn.append(lower_nn_of_body(f, body))
    r: Rec = Rec()
    r.op = body[0:body.find(' ') if body.find(' ') >= 0 else len(body)]
    r.text = vs(v) + " = " + body
    r.dst = v
    r.typ = ty
    r.line = m.cur_line
    if not fn_term(f):
        f.blocks[f.cur].insts.append(r)
    return v

def fn_emit(m: IrMod, f: IrFn, op: str, body: str) -> None:
    r: Rec = Rec()
    r.op = op
    r.text = body
    r.dst = -1
    r.typ = ""
    r.line = m.cur_line
    if not fn_term(f):
        f.blocks[f.cur].insts.append(r)

def fn_new_block(f: IrFn, name: str) -> int:
    b: BBlk = BBlk(name)
    f.blocks.append(b)
    return len(f.blocks) - 1

def fn_switch(f: IrFn, b: int) -> None:
    f.cur = b


def fn_slot_new(f: IrFn, ty: str) -> int:
    f.slot_ty.append(ty)
    f.slot_owned.append(0)
    f.slot_unknown.append(0)
    f.slot_names.append("")
    f.slot_ids.append(len(f.slot_ty) - 1)
    return len(f.slot_ty) - 1


def fn_slot_find(f: IrFn, name: str) -> int:
    i: int = 0
    while i < len(f.slot_names):
        if f.slot_names[i] == name:
            return f.slot_ids[i]
        i += 1
    return -1

def e_const_int(m: IrMod, f: IrFn, v: int) -> int:
    return fn_def(m, f, IR_INT, "const.int " + str(v))


def e_const_int_ty(m: IrMod, f: IrFn, v: int, ty: str) -> int:
    # stage0：常量在标注/期望类型下直接以该类型发射（u64 字面量 2^64-1 → -1）。
    return fn_def(m, f, ty, "const.int " + str(v))
def parse_u64_text(s: str) -> int:
    # 无符号字面量文本（可带 0x/0o/0b 与前缀下划线）→ i64 补码位模式。
    t: str = ""
    i0: int = 0
    while i0 < len(s):
        if s[i0] != "_":
            t += s[i0]
        i0 += 1
    base: int = 10
    if len(t) > 2 and t[0] == "0" and (t[1] == "x" or t[1] == "X"):
        base = 16
        t = t[2:]
    elif len(t) > 2 and t[0] == "0" and (t[1] == "o" or t[1] == "O"):
        base = 8
        t = t[2:]
    elif len(t) > 2 and t[0] == "0" and (t[1] == "b" or t[1] == "B"):
        base = 2
        t = t[2:]
    mag: u64 = cast_u64(0)
    base64: u64 = cast_u64(base)
    i1: int = 0
    while i1 < len(t):
        c: str = t[i1]
        dv: int = 0
        if c >= "0" and c <= "9":
            dv = ord(c) - 48
        elif c >= "a" and c <= "f":
            dv = ord(c) - 87
        elif c >= "A" and c <= "F":
            dv = ord(c) - 55
        else:
            unsup("bad digit in integer literal")
        mag = mag * base64 + cast_u64(dv)
        i1 += 1
    return cast_i64(mag)


def dec_mul_add(s: str, mul: int, add: int) -> str:
    # 非负十进制串 s → s*mul+add（小整数 mul/add；大数只做字符串长乘）。
    digs: list[int] = []
    i: int = len(s) - 1
    carry: int = add
    while i >= 0:
        cur: int = (ord(s[i]) - 48) * mul + carry
        digs.append(cur % 10)
        carry = cur // 10
        i -= 1
    while carry > 0:
        digs.append(carry % 10)
        carry = carry // 10
    out: str = ""
    k: int = len(digs) - 1
    while k >= 0:
        out += chr(48 + digs[k])
        k -= 1
    if out == "":
        return "0"
    return out


def big_norm_dec(txt: str) -> str:
    # parser/desugar 产出的 big 字面量文本 → stage0 CK::Big 的十进制串：
    # 允许前导 '-'、下划线、0x/0o/0b 进制前缀、尾部 'u64' 标记；
    # 十进制去前导零（保留 "0" 与负号）。
    t: str = ""
    i: int = 0
    while i < len(txt):
        if txt[i] != "_":
            t += txt[i]
        i += 1
    neg: int = 0
    if len(t) > 0 and t[0] == "-":
        neg = 1
        t = t[1:]
    if len(t) > 3 and t[len(t) - 3:] == "u64":
        t = t[0:len(t) - 3]
    base: int = 10
    if len(t) > 2 and t[0] == "0" and (t[1] == "x" or t[1] == "X"):
        base = 16
        t = t[2:]
    elif len(t) > 2 and t[0] == "0" and (t[1] == "o" or t[1] == "O"):
        base = 8
        t = t[2:]
    elif len(t) > 2 and t[0] == "0" and (t[1] == "b" or t[1] == "B"):
        base = 2
        t = t[2:]
    if t == "":
        unsup("empty big literal")
    dec: str = "0"
    i = 0
    while i < len(t):
        c: str = t[i]
        dv: int = 0
        if c >= "0" and c <= "9":
            dv = ord(c) - 48
        elif c >= "a" and c <= "f":
            dv = ord(c) - 87
        elif c >= "A" and c <= "F":
            dv = ord(c) - 55
        else:
            unsup("bad digit in big literal")
        if dv >= base:
            unsup("bad digit in big literal")
        dec = dec_mul_add(dec, base, dv)
        i += 1
    if neg == 1 and dec != "0":
        return "-" + dec
    return dec


def e_const_bool(m: IrMod, f: IrFn, v: int) -> int:
    return fn_def(m, f, IR_BOOL, "const.int " + str(v))


def e_const_none(m: IrMod, f: IrFn) -> int:
    return fn_def(m, f, IR_NONE, "const.none")


def e_const_str(m: IrMod, f: IrFn, si: int) -> int:
    return fn_def(m, f, IR_STR, "const.str #" + str(si))


def e_const_str_ty(m: IrMod, f: IrFn, si: int, ty: str) -> int:
    # bytes 字面量：const.str #k ; bytes（stage0 的字符串常量池同表）。
    return fn_def(m, f, ty, "const.str #" + str(si))


def e_const_big(m: IrMod, f: IrFn, dec: str) -> int:
    # stage0 backend/big.cpp gen_const_big：const.big #k 指向 .Lbig<k> 静态对象；
    # 借用语义（与 const.str 同），不 push_temp。
    return fn_def(m, f, "big", "const.big #" + str(intern_big(m, dec)))


def e_const_float(m: IrMod, f: IrFn, v: float) -> int:
    return fn_def(m, f, IR_FLOAT, "const.float " + float_ir_text(v))


def e_func_addr(m: IrMod, f: IrFn, fidx: int, ty: str) -> int:
    return fn_def(m, f, ty, "func.addr f" + str(fidx))


def e_load_slot(m: IrMod, f: IrFn, s: int, ty: str) -> int:
    return fn_def(m, f, ty, "load.slot s" + str(s))


def e_store_slot(m: IrMod, f: IrFn, s: int, v: int) -> None:
    fn_emit(m, f, "store.slot", "store.slot s" + str(s) + ", " + vs(v))


def e_push_handler(m: IrMod, f: IrFn) -> int:
    # stage0 Lowerer::push_handler：HandlerPush → new_temp_slot(t_int) → store_slot。
    # has_handlers 置位（C++：st_->fn->has_handlers = true）——asm 的 regalloc
    # hazard 判据靠它。
    f.has_handlers = 1
    h: int = e_call_rt(m, f, "pa_handler_push", IR_INT, [])
    slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, slot, h)
    return slot


def e_setjmp_handler(m: IrMod, f: IrFn, slot: int) -> int:
    # stage0 Lowerer::setjmp_handler：%sj = setjmp %h（h = load.slot handler 槽）。
    hv: int = e_load_slot(m, f, slot, IR_INT)
    return fn_def(m, f, IR_INT, "setjmp " + vs(hv))


def store_tmp_slot(m: IrMod, f: IrFn, s: int, v: int, ty: str) -> None:
    # stage0 new_temp_slot + store_slot：堆槽按 retain → 读旧 → 写 → dec 旧
    # （print 的 sep 槽等；非堆槽只写）。
    if is_heap(ty):
        retain_elem(m, f, v)
        old: int = e_load_slot(m, f, s, ty)
        e_store_slot(m, f, s, v)
        rc_dec(m, f, old)
        return
    e_store_slot(m, f, s, v)


def e_slot_addr(m: IrMod, f: IrFn, slot: int) -> int:
    # stage0 slot_addr_of：%d = slot.addr sN（str 迭代游标槽的地址，unknown 类型）。
    v: int = fn_alloc(f)
    r: Rec = Rec()
    r.op = "slot.addr"
    r.text = vs(v) + " = slot.addr s" + str(slot)
    r.dst = v
    r.typ = "unknown"
    r.line = m.cur_line
    f.blocks[f.cur].insts.append(r)
    return v


def e_load_global(m: IrMod, f: IrFn, gi: int, ty: str) -> int:
    return fn_def(m, f, ty, "load.global g" + str(gi))


def e_bin(m: IrMod, f: IrFn, op: str, a: int, b: int) -> int:
    return fn_def(m, f, IR_INT, "bin." + op + " " + vs(a) + ", " + vs(b))


def e_un_neg(m: IrMod, f: IrFn, a: int, ty: str) -> int:
    return fn_def(m, f, ty, "un.neg " + vs(a))


def e_un_bitnot(m: IrMod, f: IrFn, a: int, ty: str) -> int:
    return fn_def(m, f, ty, "un.bitnot " + vs(a))


def e_un_not(m: IrMod, f: IrFn, a: int) -> int:
    return fn_def(m, f, IR_BOOL, "un.not " + vs(a))


def e_cmp(m: IrMod, f: IrFn, kind: str, a: int, b: int) -> int:
    return fn_def(m, f, IR_BOOL, "cmp." + kind + " " + vs(a) + ", " + vs(b))


def e_mov(m: IrMod, f: IrFn, a: int, ty: str) -> int:
    # stage0 backend IrOp::Mov：寄存器/栈槽之间的机器字拷贝（按位，不做类型
    # 转换）。lower 里只用于同一性比较前把堆/unknown/float 操作数 Mov 成 int。
    return fn_def(m, f, ty, "mov " + vs(a))


def cmp_as_bits(m: IrMod, f: IrFn, v: int, ty: str) -> int:
    # stage0 lower_cmp_single 的 as_bits：同一性比较按机器字比。堆类型 / unknown /
    # float 必须 Mov 成 int（否则后端按 vreg 静态类型走内容比较：str 会 pa_str_eq、
    # float 会发 ucomisd 立即数）；None/标量直接是机器字。
    if ty != "" and ty != "unknown" and ty != IR_FLOAT and is_heap(ty) == False:
        return v
    return e_mov(m, f, v, IR_INT)


def gen_identity_compare(m: IrMod, f: IrFn, env: Env, n: Node, op: str) -> int:
    # stage0 lower_cmp_single 的 `is` / `is not` 分支（R49 P0）：先求两侧（保留
    # 求值副作用），再按静态类型折叠或机器字比较。
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    a0: int = gen_expr(m, f, env, n.kids[0])
    b0: int = gen_expr(m, f, env, n.kids[1])
    is_not: int = 0
    if op == "is not":
        is_not = 1
    # 静态折叠：另一侧确定是 None 字面量、这侧确定不是 None（数值/布尔域，
    # None 与 0 同形的冲突只在这些类型上）。判据 = C++ ty_num_none_ambiguous。
    fold: int = 0
    if rt == IR_NONE and is_num_ty(lt) == 1:
        fold = 1
    if lt == IR_NONE and is_num_ty(rt) == 1:
        fold = 1
    if fold == 1:
        return e_const_bool(m, f, is_not)
    a: int = cmp_as_bits(m, f, a0, lt)
    b: int = cmp_as_bits(m, f, b0, rt)
    if is_not == 1:
        return e_cmp(m, f, "ne", a, b)
    return e_cmp(m, f, "eq", a, b)


def e_branch(m: IrMod, f: IrFn, v: int, b1: int, b2: int) -> None:
    fn_emit(m, f, "branch", "branch " + vs(v) + ", bb" + str(b1) + ", bb" + str(b2))


def e_jump(m: IrMod, f: IrFn, b: int) -> None:
    fn_emit(m, f, "jump", "jump bb" + str(b))


def e_return(m: IrMod, f: IrFn, v: int) -> None:
    if v < 0:
        fn_emit(m, f, "return", "return none")
    else:
        fn_emit(m, f, "return", "return " + vs(v))


def rt_args(args: list[int]) -> str:
    s: str = ""
    i: int = 0
    while i < len(args):
        if i > 0:
            s += ", "
        s += vs(args[i])
        i += 1
    return s


def e_call_rt_void(m: IrMod, f: IrFn, name: str, args: list[int]) -> None:
    fn_emit(m, f, "call.rt", "_ = call.rt " + name + "(" + rt_args(args) + ")")


def e_call_rt(m: IrMod, f: IrFn, name: str, ty: str, args: list[int]) -> int:
    return fn_def(m, f, ty, "call.rt " + name + "(" + rt_args(args) + ")")


def fn_vty(f: IrFn, v: int) -> str:
    # vreg 的静态类型（stage0 vreg_ty(v) 口径）：coerce 后可能已换域（unknown→float）。
    if v >= 0 and v < len(f.vtypes):
        return f.vtypes[v]
    return ""


def e_call_direct(m: IrMod, f: IrFn, fidx: int, ty: str, args: list[int]) -> int:
    return fn_def(m, f, ty, "call.direct f" + str(fidx) + "(" + rt_args(args) + ")")


def e_call_ind(m: IrMod, f: IrFn, callee: int, ty: str, args: list[int]) -> int:
    # stage0 的间接调用（devirt 没改成 CallDirect 时的保留形态）：
    # `%dst = call %callee(args)`。
    return fn_def(m, f, ty, "call %" + str(callee) + "(" + rt_args(args) + ")")


def e_obj_new(m: IrMod, f: IrFn, ci: Cls) -> int:
    # stage0 def_heap(ObjNew)：新类实例进临时栈并登记 fresh（take 快路径）。
    v: int = fn_def(m, f, ci.name, "obj.new c" + str(ci.cid))
    rc_temp_push(m, f, v)
    return v


def e_vcall(m: IrMod, f: IrFn, slot: int, ty: str, args: list[int]) -> int:
    return fn_def(m, f, ty, "vcall " + vs(args[0]) + "[" + str(slot) + "](" +
                  rt_args(args) + ")")


def e_field_get(m: IrMod, f: IrFn, base: int, off: int, ty: str) -> int:
    return fn_def(m, f, ty, "field.get " + vs(base) + "+" + str(off))


def e_field_set(m: IrMod, f: IrFn, base: int, off: int, v: int) -> None:
    fn_emit(m, f, "field.set", "field.set " + vs(base) + "+" + str(off) + " = " + vs(v))


def retain_elem(m: IrMod, f: IrFn, v: int) -> None:
    # stage0 retain_elem / move_fresh：fresh 值 take 转移，其余补一份引用。
    if fresh_take(f, v) == 1:
        rc_temp_take(m, f, v)
        f.rc_pushes -= 1
    else:
        rc_inc(m, f, v)


def store_field(m: IrMod, f: IrFn, fty: str, obj: int, off: int, v: int, vty: str) -> None:
    # stage0 store_field：retain/旧值释放；unknown 域字段按注册表（R61 B01）。
    if fty == "unknown":
        return store_field_unknown(m, f, obj, off, v, vty)
    if is_heap(fty):
        # R71 qdebt：stage0 store_field = move_fresh + retain_for_store（堆目
        # 标：堆源 rc_inc / unknown 源 rc_inc_unknown / 标量与 None 源不 retain），
        # 不是无条件 retain（del_method 的 Optional[类] 字段写 None 多发了一条
        # pa_rc_inc）。
        if fresh_take(f, v) == 1:
            rc_temp_take(m, f, v)
            f.rc_pushes -= 1
        elif is_heap(vty) == 1:
            rc_inc(m, f, v)
        elif vty == "unknown" or vty == "":
            rc_inc_unknown(m, f, v)
        old: int = e_field_get(m, f, obj, off, fty)
        e_field_set(m, f, obj, off, v)
        rc_dec(m, f, old)
        return
    e_field_set(m, f, obj, off, v)

def rc_inc(m: IrMod, f: IrFn, v: int) -> None:
    e_call_rt_void(m, f, "pa_rc_inc", [v])


def rc_dec(m: IrMod, f: IrFn, v: int) -> None:
    e_call_rt_void(m, f, "pa_rc_dec", [v])


def store_global(m: IrMod, f: IrFn, gi: int, v: int) -> None:
    ty: str = m.globals_t[gi]
    if ty == "unknown":
        # stage0 store_global（unknown 槽）：incoming 可能不是堆 → rc_inc_unknown，
        # 旧值用 dec_unknown（保守判堆，与 RcTempUnknown 同口径）。
        rc_inc_unknown(m, f, v)
        oldu: int = e_load_global(m, f, gi, ty)
        e_store_global_raw(m, f, gi, v)
        rc_dec_unknown(m, f, oldu)
        return
    store_global_known(m, f, gi, v)


def store_global_src(m: IrMod, f: IrFn, gi: int, v: int, src_ty: str) -> None:
    # R50：带源静态类型的 store_global（stage0 store_global 的 move_fresh +
    # retain_for_store 口径）。只有 unknown 目标槽需要按源类型分流：
    #   堆源 → rc_inc；unknown 源 → rc_inc_unknown；标量源 → 不 retain。
    ty: str = m.globals_t[gi]
    if ty != "unknown":
        store_global_known(m, f, gi, v)
        return
    moved: int = 0
    if fresh_take(f, v) == 1:
        # move_fresh：fresh 值（必为堆）把临时栈那份转给全局（take）。
        rc_temp_take(m, f, v)
        f.rc_pushes -= 1
        moved = 1
    if moved == 0:
        if src_ty == "unknown" or src_ty == "":
            rc_inc_unknown(m, f, v)
        elif is_heap(src_ty) == 1:
            rc_inc(m, f, v)
    oldu: int = e_load_global(m, f, gi, ty)
    e_store_global_raw(m, f, gi, v)
    rc_dec_unknown(m, f, oldu)


def store_global_known(m: IrMod, f: IrFn, gi: int, v: int) -> None:
    ty: str = m.globals_t[gi]
    if is_heap(ty):
        if fresh_take(f, v) == 1:
            # 刚产生的堆值：把临时栈那份引用转给全局（take，不 inc）。
            rc_temp_take(m, f, v)
            f.rc_pushes -= 1
        else:
            rc_inc(m, f, v)
        old: int = e_load_global(m, f, gi, ty)
        e_store_global_raw(m, f, gi, v)
        rc_dec(m, f, old)
    else:
        e_store_global_raw(m, f, gi, v)


def release_globals(m: IrMod, f: IrFn) -> None:
    gi: int = 0
    while gi < len(m.globals_n):
        ty: str = m.globals_t[gi]
        # R46：跨模块 extern 全局（debug 名含点号）的存储属于对方模块，
        # 出口不释放（stage0 release_globals 的 `if (g.external) continue`）。
        # R48：模块类 ctor extern 全局（debug 名 = pyadamas$... 符号）同样跳过。
        if extern_global_name(m.globals_n[gi]) == 1:
            gi += 1
            continue
        # stage0：unknown 全局可能装着非堆值，按注册表释放（R48 P0：模块级
        # except-as 绑定名就是 unknown 全局）。
        if ty == "unknown":
            rc_dec_unknown(m, f, e_load_global(m, f, gi, ty))
            gi += 1
            continue
        if is_heap(ty):
            rc_dec(m, f, e_load_global(m, f, gi, ty))
        gi += 1


# ── 堆值 RC 原语（复刻 stage0 lower/impl_rc.h 的临时栈水位模型）──────────
def fresh_add(f: IrFn, v: int) -> None:
    f.fresh.append(v)


def fresh_take(f: IrFn, v: int) -> int:
    i: int = 0
    while i < len(f.fresh):
        if f.fresh[i] == v:
            f.fresh.pop(i)
            return 1
        i += 1
    return 0


def rc_temp_push(m: IrMod, f: IrFn, v: int) -> None:
    # 新堆值产生：交给临时栈（语句边界 cleanup 兜底）。
    f.rc_pushes += 1
    e_call_rt_void(m, f, "pa_rc_temp", [v])
    fresh_add(f, v)


def rc_temp_push_borrowed(m: IrMod, f: IrFn, v: int) -> None:
    # call.rt 返回的新堆值（str 方法/pa_sorted_list/pa_repr_str 等）进临时栈，
    # 但 stage0 的 move_fresh 不把它们当 fresh —— 写槽时走 retain（rc_inc），
    # 不是 take（rc_temp_take）。
    f.rc_pushes += 1
    e_call_rt_void(m, f, "pa_rc_temp", [v])


def rc_temp_take(m: IrMod, f: IrFn, v: int) -> None:
    e_call_rt_void(m, f, "pa_rc_temp_take", [v])


def rc_temp_push_unknown(m: IrMod, f: IrFn, v: int) -> None:
    # stage0 push_temp_unknown：unknown 域的用户调用返回可能是 int 也可能是堆盒，
    # 只能走保守 RcTempUnknown；**不进 fresh**（容器 take 快路径假设堆）。
    f.rc_pushes += 1
    e_call_rt_void(m, f, "pa_rc_temp_unknown", [v])


def rc_inc_unknown(m: IrMod, f: IrFn, v: int) -> None:
    e_call_rt_void(m, f, "pa_rc_inc_unknown", [v])


def rc_dec_unknown(m: IrMod, f: IrFn, v: int) -> None:
    e_call_rt_void(m, f, "pa_rc_dec_unknown", [v])


def rc_cleanup(m: IrMod, f: IrFn, mark: int) -> None:
    e_call_rt_void(m, f, "pa_rc_cleanup", [mark])


def e_bin_ty(m: IrMod, f: IrFn, op: str, ty: str, a: int, b: int) -> int:
    return fn_def(m, f, ty, "bin." + op + " " + vs(a) + ", " + vs(b))


def e_index_get(m: IrMod, f: IrFn, base: int, idx: int, ty: str) -> int:
    return fn_def(m, f, ty, "index.get " + vs(base) + "[" + vs(idx) + "]")


def e_index_get_unchecked(m: IrMod, f: IrFn, base: int, idx: int, ty: str) -> int:
    # stage0 tuple 下标：越界不检查（index.get.unchecked）。
    return fn_def(m, f, ty, "index.get.unchecked " + vs(base) + "[" + vs(idx) + "]")


def e_tuple_new(m: IrMod, f: IrFn, args: list[int], ty: str) -> int:
    # stage0 MakeTuple：-O0 走 pa_list_new+append（asm.py 复刻三条路径）。
    body: str = "tuple.new{"
    i: int = 0
    while i < len(args):
        if i > 0:
            body += ", "
        body += vs(args[i])
        i += 1
    body += "}"
    return fn_def(m, f, ty, body)


def e_index_set(m: IrMod, f: IrFn, base: int, idx: int, v: int) -> None:
    fn_emit(m, f, "index.set", "index.set " + vs(base) + "[" + vs(idx) + "] = " + vs(v))


def e_list_new(m: IrMod, f: IrFn, args: list[int], ty: str) -> int:
    body: str = "list.new{"
    i: int = 0
    while i < len(args):
        if i > 0:
            body += ", "
        body += vs(args[i])
        i += 1
    body += "}"
    return fn_def(m, f, ty, body)


def e_len(m: IrMod, f: IrFn, a: int) -> int:
    return fn_def(m, f, IR_INT, "len " + vs(a))



def e_store_global_raw(m: IrMod, f: IrFn, gi: int, v: int) -> None:
    fn_emit(m, f, "store.global", "store.global g" + str(gi) + ", " + vs(v))


def param_slot_stored(f: IrFn, slot: int) -> int:
    # 槽 slot 是不是「被函数体写过的堆形参」：stage0 inc_params 入口 retain
    # 保留、出口 release 保留的那类。
    i: int = 0
    while i < len(f.params):
        if f.params[i] == slot:
            j: int = 0
            while j < len(f.param_stored):
                if f.param_stored[j] == i:
                    return 1
                j += 1
            return 0
        i += 1
    return 0


def release_heap_slots(m: IrMod, f: IrFn) -> None:
    # stage0 release_slots：出口按槽号升序释放 owned 堆槽（load/dec/清零）。
    # 借用的堆形参只留 vreg 空洞（stage0 的 load/dec/store 在 borrow 收尾时被
    # 删掉，但 const.int 0 指令留下）；owned 局部槽发完整的 load/dec/清零。
    # BoolOp 的 borrow 槽（f.borrow_slots）不是 owned：连 load/dec 都没有，
    # 也不消耗空洞。
    zero: int = -1
    s: int = 0
    while s < len(f.slot_ty):
        ty: str = f.slot_ty[s]
        # R71 qdebt：stage0 release_slots 的 unknown 域分支按 TyKind::Unknown 判定，
        # 显式联合（"A | B"，stage0 也是 Unknown + 成员表）同属该域：只释放写过
        # （slot_owned）的槽，按注册表 dec，再清零（共享 const.int 0）；load.slot
        # 的 IR 类型仍是槽自身文本（联合文本），与 stage0 逐字节一致。
        if ty_union_domain(ty) == 1:
            # R52 cover1：unknown 槽分支——只释放写过的槽。
            if s < len(f.slot_owned) and f.slot_owned[s] == 1:
                v0: int = e_load_slot(m, f, s, ty)
                rc_dec_unknown(m, f, v0)
                if zero < 0:
                    zero = e_const_int(m, f, 0)
                e_store_slot(m, f, s, zero)
            s += 1
            continue
        if is_heap(ty):
            borrowed: int = 0
            k: int = 0
            while k < len(f.param_slots):
                if f.param_slots[k] == s:
                    borrowed = 1
                k += 1
            k2: int = 0
            while k2 < len(f.borrow_slots):
                if f.borrow_slots[k2] == s:
                    borrowed = 2
                k2 += 1
            if borrowed == 2:
                s += 1
                continue
            # 只读堆形参：入口 retain/出口 release 都被 finalize_param_borrows
            # 删掉，只剩 load vreg 空洞 + 共享的 const.int 0；被写过的形参槽
            # 与 owned 局部槽同形（load/dec/清零）。
            if borrowed == 1 and param_slot_stored(f, s) == 0:
                fn_alloc(f)
                if zero < 0:
                    zero = e_const_int(m, f, 0)
            else:
                v: int = e_load_slot(m, f, s, ty)
                if ty == IR_EXC_OPT or (s < len(f.slot_unknown) and f.slot_unknown[s] == 1):
                    rc_dec_unknown(m, f, v)
                else:
                    rc_dec(m, f, v)
                if zero < 0:
                    zero = e_const_int(m, f, 0)
                e_store_slot(m, f, s, zero)
        s += 1


# ── 类型环境（函数局部/模块全局名 -> IR 类型字符串）────────────────────
class Env:
    def __init__(self) -> None:
        self.names: list[str] = []
        self.tys: list[str] = []
        self.idx: dict[str, int] = {}

    def find(self, name: str) -> int:
        j: int = self.idx.get(name, -1)
        if j >= 0 and j < len(self.names) and self.names[j] == name:
            return j
        i: int = 0
        while i < len(self.names):
            if self.names[i] == name:
                self.idx[name] = i
                return i
            i += 1
        return -1

    def get(self, name: str) -> str:
        i: int = self.find(name)
        if i < 0:
            unsup("unknown name " + name)
        return self.tys[i]

    def set(self, name: str, ty: str) -> None:
        i: int = self.find(name)
        if i < 0:
            self.idx[name] = len(self.names)
            self.names.append(name)
            self.tys.append(ty)
            return
        self.tys[i] = ty


def strip_sp_l(s: str) -> str:
    a: int = 0
    b: int = len(s)
    while a < b and (s[a] == " " or s[a] == "\t"):
        a += 1
    while b > a and (s[b - 1] == " " or s[b - 1] == "\t"):
        b -= 1
    return s[a:b]


def ty_split_top(inner: str) -> list[str]:
    # 在顶层逗号处分段（尊重 [] 嵌套）："dict[str, Node]" 的 inner 用。
    out: list[str] = []
    cur: str = ""
    depth: int = 0
    i: int = 0
    while i < len(inner):
        c: str = inner[i]
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
        if c == "," and depth == 0:
            out.append(strip_sp_l(cur))
            cur = ""
        else:
            cur += c
        i += 1
    out.append(strip_sp_l(cur))
    return out


def ty_is_list_ty(t: str) -> int:
    if t == "list":
        return 1
    if len(t) > 6 and t[0:5] == "list[" and t[len(t) - 1] == "]":
        return 1
    return 0


def ty_is_tuple_ty(t: str) -> int:
    if t == "tuple":
        return 1
    if len(t) > 6 and t[0:6] == "tuple[" and t[len(t) - 1] == "]":
        return 1
    return 0


def ty_is_dict_ty(t: str) -> int:
    if t == "dict":
        return 1
    if len(t) > 6 and t[0:5] == "dict[" and t[len(t) - 1] == "]":
        return 1
    return 0


def list_inner_ty(t: str) -> str:
    if t == "list":
        return ""
    return t[5:len(t) - 1]


def dict_inner_ty(t: str) -> str:
    if t == "dict":
        return ""
    return t[5:len(t) - 1]


def tuple_elem_tys(t: str) -> list[str]:
    if t == "tuple" or len(t) == 7:
        return []
    return ty_split_top(t[6:len(t) - 1])


# ── R46 b02ann：注解解析面扩展（stage0 `ir -O0` 类型文本口径，R46 实测）──────
# 只做「形状解码 + 名字解析」；类型是否被下游建模仍由 sup_ty/各类白名单决定：
# 解码结果进 sup_ty 后不支持的仍然 fail-closed（不静默、不猜类型）。
#   object / Any                          -> unknown
#   裸 list / dict / tuple / set          -> list[unknown] / dict[unknown, unknown]
#                                           / tuple[unknown, ...] / set[unknown]
#   typing 别名 List/Dict/Tuple/Set       -> 同裸内建名（下标形态同内建）
#   Optional[T] / Union[A, B] / X | Y     -> "T | None" / "A | B"（stage0 空格口径）
#   Callable[[..], R]                     -> func(..) -> R；Callable[..., R] -> unknown
#   Generator[Y, S, R] / Generator[Y]     -> generator[Y]（只取产出类型）
#   Iterator/Iterable/Sequence[..]        -> unknown（stage0 实测）
#   前向引用 "P" / "Q | float"             -> 解析字符串内文本（名字/联合）
#   定宽 u8/i8/u16/i16/u32/i32 -> 同名；i64 -> int；bytearray -> bytes
#   导入类型名（deque/Path/datetime/StringIO/Pattern/Match/Lock/Queue）与
#   模块限定（re.Pattern / io.BytesIO / threading.Lock ...）-> 类型文本。
ANN_BARE_TYS: list[str] = [
    "object|unknown", "Any|unknown", "unknown|unknown", "complex|complex",
    "range|range[int]", "bytearray|bytes", "i64|int",
    "bytes|bytes", "u64|u64", "big|big",
    "u8|u8", "i8|i8", "u16|u16", "i16|i16", "u32|u32", "i32|i32",
    "list|list[unknown]", "dict|dict[unknown, unknown]",
    "tuple|tuple[unknown, ...]", "set|set[unknown]",
    "List|list[unknown]", "Dict|dict[unknown, unknown]",
    "Tuple|tuple[unknown, ...]", "Set|set[unknown]",
    "Iterator|unknown", "Iterable|unknown", "Sequence|unknown",
    "memoryview|unknown", "type|unknown",
]
ANN_ALIAS_BASE: list[str] = [
    "List|list", "Dict|dict", "Tuple|tuple", "Set|set", "FrozenSet|set",
]
ANN_GEN_ELT: list[str] = ["Generator|generator", "AsyncGenerator|generator"]
ANN_IMP_TYS: list[str] = [
    "deque|collections.deque", "Path|pathlib.Path", "datetime|datetime",
    "StringIO|unknown", "BytesIO|BytesIO", "Pattern|re.Pattern",
    "Match|re.Match", "Lock|Lock", "Queue|Queue",
]
ANN_ATTR_TYS: list[str] = [
    "re.Pattern|re.Pattern", "re.Match|re.Match", "io.StringIO|unknown",
    "io.BytesIO|BytesIO", "threading.Lock|Lock", "queue.Queue|Queue",
    "asyncio.Lock|Lock", "collections.deque|collections.deque",
]


def ann_tbl_find(tbl: list[str], key: str) -> str:
    i: int = 0
    while i < len(tbl):
        row: str = tbl[i]
        p: int = row.find("|")
        if p >= 0 and row[:p] == key:
            return row[p + 1:]
        i += 1
    return ""


def ann_split_bar(text: str) -> list[str]:
    # 顶层 `|` 分段（尊重 [] () {} 嵌套）：联合/前向引用文本用。
    out: list[str] = []
    cur: str = ""
    depth: int = 0
    i: int = 0
    while i < len(text):
        c: str = text[i]
        if c == "[" or c == "(" or c == "{":
            depth += 1
        elif c == "]" or c == ")" or c == "}":
            depth -= 1
        if c == "|" and depth == 0:
            out.append(strip_sp_l(cur))
            cur = ""
        else:
            cur += c
        i += 1
    out.append(strip_sp_l(cur))
    return out


def ann_name_ty(nm: str) -> str:
    # 注解名字 -> stage0 类型文本；"" = 未建模（调用方 fail-closed）。
    if nm == "int":
        return IR_INT
    if nm == "bool":
        return IR_BOOL
    if nm == "str":
        return IR_STR
    if nm == "float":
        return IR_FLOAT
    if nm == "None":
        return IR_NONE
    if ty_is_cls(nm) == 1:
        return nm
    t: str = ann_tbl_find(ANN_BARE_TYS, nm)
    if t != "":
        return t
    # R49：from-import 的纯 Python 模块类（from io import StringIO 后的注解）。
    # 函数/常量绑定名不是合法类型，保持 ""（调用方 fail-closed）。
    rfr: int = pymod_from_row(nm)
    if rfr >= 0:
        if PY_FROM_KIND[rfr] == 3:
            return nm
        return ""
    return ann_tbl_find(ANN_IMP_TYS, nm)


def ann_text_ty(txt: str) -> str:
    # 前向引用字符串注解内文本：名字 / 顶层 | 联合（stage0 实测 "Q | float"）。
    # R69 B02：联合成员按 stage0 join 口径折叠（int|float→float 等数值塔）。
    return ann_text_join(txt)


def ann_attr_ty(n: Node) -> str:
    # 模块限定注解（re.Pattern 等）：模块别名经 R45 网关 alias 表解析。
    if n.kind != "BIN" or n.head[0:11] != "Attribute(." or len(n.kids) != 1:
        unsup("annotation " + n.head)
    mod: str = mod_node_module(n.kids[0])
    # R49：纯 Python 模块类注解（io.StringIO / configparser.SectionProxy）优先于
    # R48 前的保守占位表（ANN_ATTR_TYS 里 io.StringIO 仍是 unknown）。
    modp: str = pymod_node_module(n.kids[0])
    if modp != "":
        nmp: str = n.head[11:len(n.head) - 1]
        if pymodcls_of_attr(modp, nmp) >= 0:
            return nmp
    if mod != "":
        nm: str = n.head[11:len(n.head) - 1]
        at1: str = ann_async_attr_ty(mod, nm)
        if at1 != "":
            return at1
        t: str = ann_tbl_find(ANN_ATTR_TYS, mod + "." + nm)
        if t != "":
            return t
    unsup("annotation " + n.head)
    return ""


def ann_tuple_ty(arg: Node) -> str:
    parts: list[Node] = []
    if arg.kind == "SEQ" and arg.head == "Tuple":
        parts = arg.kids
    else:
        parts.append(arg)
    # tuple[int, ...]（变长 tuple）：stage0 文本 tuple[int, ...]。
    if len(parts) == 2 and parts[1].kind == "LEAF" and parts[1].head == "Constant(Ellipsis)":
        return "tuple[" + ann_ty(parts[0]) + ", ...]"
    txt: str = "tuple["
    i: int = 0
    while i < len(parts):
        if i > 0:
            txt += ", "
        txt += ann_ty(parts[i])
        i += 1
    return txt + "]"


def ann_sub_ty(n: Node) -> str:
    if len(n.kids) != 2:
        unsup("annotation Subscript")
    base: Node = n.kids[0]
    arg: Node = n.kids[1]
    asub: str = ann_async_sub_ty(base, arg)
    if asub != "":
        return asub
    if base.kind != "LEAF" or base.head[0:5] != "Name(":
        unsup("annotation " + base.head)
    bn: str = head_args(base.head)
    if bn == "Optional":
        return ann_ty(arg) + " | None"
    if bn == "Union":
        outer: list[Node] = []
        if arg.kind == "SEQ" and arg.head == "Tuple":
            outer = arg.kids
        else:
            outer.append(arg)
        # R69 B02：成员按 stage0 join 口径折叠。
        return ann_union_list_join(outer)
    if bn == "Callable":
        if arg.kind != "SEQ" or arg.head != "Tuple" or len(arg.kids) != 2:
            unsup("annotation Callable shape")
        pk: Node = arg.kids[0]
        if pk.kind != "SEQ" or pk.head != "List":
            return "unknown"  # Callable[..., R]（stage0 实测 unknown）
        ps: list[str] = []
        i3: int = 0
        while i3 < len(pk.kids):
            ps.append(ann_ty(pk.kids[i3]))
            i3 += 1
        return ty_func(ps, ann_ty(arg.kids[1]))
    gen: str = ann_tbl_find(ANN_GEN_ELT, bn)
    if gen != "":
        if arg.kind == "SEQ" and arg.head == "Tuple" and len(arg.kids) > 0:
            return gen + "[" + ann_ty(arg.kids[0]) + "]"
        return gen + "[" + ann_ty(arg) + "]"
    canon: str = bn
    al: str = ann_tbl_find(ANN_ALIAS_BASE, bn)
    if al != "":
        canon = al
    if canon == "list":
        return "list[" + ann_ty(arg) + "]"
    if canon == "set":
        return "set[" + ann_ty(arg) + "]"
    if canon == "dict":
        if arg.kind != "SEQ" or arg.head != "Tuple" or len(arg.kids) != 2:
            unsup("dict annotation shape")
        return "dict[" + ann_ty(arg.kids[0]) + ", " + ann_ty(arg.kids[1]) + "]"
    if canon == "tuple":
        return ann_tuple_ty(arg)
    if bn == "Future":
        return "unknown"
    if ann_sub_extra(bn) != "":
        return ann_sub_extra(bn)
    unsup("annotation " + bn + "[...]")
    return ""


def ann_ty(n: Node) -> str:
    if n.kind == "LEAF":
        h: str = n.head
        if h[0:5] == "Name(":
            t: str = ann_name_ty(head_args(h))
            if t == "":
                unsup("annotation " + h)
            return t
        if h == "Constant(None)":
            return IR_NONE
        if h[0:9] == "Constant(":
            # 前向引用字符串注解（PEP 563 风格）：解析字符串内文本。
            inner: str = h[9:len(h) - 1]
            t2: str = ann_text_ty(decode_str_inner(inner[1:len(inner) - 1]))
            if t2 == "":
                unsup("annotation " + h)
            return t2
        unsup("annotation " + h)
    if n.kind == "BIN":
        h2: str = n.head
        if h2 == "Subscript":
            return ann_sub_ty(n)
        if h2 == "BinOp(|)":
            return ann_union_join(ann_ty(n.kids[0]), ann_ty(n.kids[1]))
        if h2[0:11] == "Attribute(.":
            return ann_attr_ty(n)
        unsup("annotation " + h2)
    unsup("annotation")
    return ""


def container_elem_ty(ty: str) -> str:
    # list[T] 的元素类型；非列表容器返回空串（调用方 fail-closed）。
    if ty == "list[int]":
        return IR_INT
    if ty == "list[bool]":
        return IR_BOOL
    if ty == "list[str]":
        return IR_STR
    if ty == "list[float]":
        return IR_FLOAT
    # R63 B02：list[定宽整数]（i8..u64）的元素面（append/insert/sort/下标读）。
    if ty_is_list_ty(ty) == 1 and is_fixed_wide_ty(list_inner_ty(ty)) == 1:
        return list_inner_ty(ty)
    # R37：list[类] / list[dict[...]] / list[list[...]]（前端节点表）。
    if ty_is_list_ty(ty) == 1 and len(ty) > 6:
        inner: str = list_inner_ty(ty)
        # R59 T-COV cov-unk：函数值是堆对象，可以作为 list 元素类型。
        if inner[0:5] == "func(":
            return inner
        if ty_is_cls(inner) == 1 or ty_is_list_ty(inner) == 1 or ty_is_dict_ty(inner) == 1 or ty_is_tuple_ty(inner) == 1 or inner == "bytes":
            return inner
        # R52 cover1：list[模块类]（TarInfo 等）的元素面（类 __iter__ 返回
        # list[模块类] 的续接路径需要）。
        if pymodcls_is_ty(inner) == 1:
            return inner
    return ""


def sup_ty(t: str) -> int:
    # R35：类成员（字段/方法签名）允许的类型集合（与顶层函数口径一致）。
    if t == IR_INT or t == IR_BOOL or t == IR_STR or t == IR_NONE or t == IR_FLOAT:
        return 1
    # R69 B02：显式联合类型签名面（stage0 Unknown+成员表；值面走 unknown 域）。
    if sup_ty_union_ok(t) == 1:
        return 1
    if t == "bytes" or t == "u64" or t == "big":
        return 1
    # R63 B02：定宽整数（i8..u32/u64）是标量类型（stage0 is_int_kind）。
    if is_fixed_wide_ty(t) == 1:
        return 1
    # R46 b02ann：complex 是 RC 堆类型（stage0 is_heap 口径），值面操作未建模，
    # 但「只声明/传递」的签名可逐字节；用到值面时由 expr_type 分支 fail-closed。
    if t == "complex":
        return 1
    # R63 B02：函数值类型 func(P...) -> R（Callable 注解解码的结果；槽/全局/
    # 字段都是 8 字节堆指针，间接调用路径已建模）。
    if t[0:5] == "func(":
        return 1
    # R73 T-COV B08/B07：生成器/异步生成器/协程值类型是 RC 堆签名类型
    #（stage0 traits_of(Generator/Coroutine).heap = true）；形参/字段/返回
    # 只声明/传递时不涉及值面建模，允许进 lower（值面由 yield/await 路径管）。
    if t == "generator" or t[0:10] == "generator[":
        return 1
    if t == "asyncgen" or t[0:11] == "asyncgen[":
        return 1
    if t == "coroutine" or t[0:10] == "coroutine[":
        return 1
    if ty_is_list_ty(t) == 1:
        li: str = list_inner_ty(t)
        if sup_ty(li) == 1 or li == "unknown":
            return 1
        return 0
    if ty_is_tuple_ty(t) == 1:
        es: list[str] = tuple_elem_tys(t)
        # R46 b02ann：tuple[T, ...] 变长形态（stage0 文本）解码可识别；值面
        # 迭代/下标仍按固定元组处理，用到时由 expr_type fail-closed。
        if len(es) == 2 and es[1] == "...":
            if sup_ty(es[0]) == 1 or es[0] == "unknown":
                return 1
            return 0
        i: int = 0
        while i < len(es):
            if sup_ty(es[i]) == 0:
                return 0
            i += 1
        return 1
    if ty_is_dict_ty(t) == 1:
        ps: list[str] = ty_split_top(t[5:len(t) - 1])
        # R46 b02ann：键放宽到 str/int/bool（stage0 实测 dict[int, int] 合法），
        # 值按递归 sup_ty（容器值、float/big/bytes 等）；unknown 仍 fail-closed。
        if len(ps) == 2 and sup_ty(ps[1]) == 1:
            # R63 B02：定宽整数键合法（stage0 dict[i8, str] 口径）。
            # R69 B02：float 键合法（stage0 dict[float, T]；运行期 key_kind=2）。
            if (ps[0] == IR_STR or ps[0] == IR_INT or ps[0] == IR_BOOL or
                    ps[0] == IR_FLOAT or is_fixed_wide_ty(ps[0]) == 1):
                return 1
        if len(ps) == 2 and (ps[0] == "unknown" or ps[0] == IR_STR or ps[0] == IR_INT or
                           ps[0] == IR_BOOL or ps[0] == IR_FLOAT or is_fixed_wide_ty(ps[0]) == 1):
            if ps[1] == "unknown" or sup_ty(ps[1]) == 1:
                return 1
        return 0
    if ty_is_set_ty(t) == 1:
        si: str = set_elem_ty(t)
        if sup_ty(si) == 1 or si == "unknown":
            return 1
        return 0
    # R63 B02：Optional[T]（stage0 TyKind::Optional，文本 "T | None"）——
    # 机器字表示与内层 T 相同（None 是同形哨兵）；只声明/传递的签名可逐字节，
    # 值面由 coerce/is_heap/expr_type 的 Optional 分支处理，未建模用法仍 fail-closed。
    oi: str = ty_opt_inner(t)
    if oi != "" and oi.find(" | ") < 0:
        if sup_ty(oi) == 1:
            return 1
        return 0
    # R67 B02：签名类型面扩展（unknown/range，口径见 lower_base_a.sup_ty_extra）。
    if ty_is_cls(t) == 1 or sup_ty_extra(t) == 1:
        return 1
    # R49：纯 Python 模块类（io.StringIO / configparser.SectionProxy / 模块异常类）
    # 是合法注解类型文本（stage0 类型名 = 类名）。
    if pymodcls_is_ty(t) == 1:
        return 1
    # R57 T-COV B04：原生模块类注解（datetime/pathlib.Path/re.Pattern/...）。
    if natcls_is_ty(t) == 1:
        return 1
    return 0


def decode_str_inner(inner: str) -> str:
    # parser 的 quote_str 只转义 \" \\ \n \t，其余字符原样保留。
    out: str = ""
    i: int = 0
    while i < len(inner):
        c: str = inner[i]
        if c == chr(92) and i + 1 < len(inner):
            nx: str = inner[i + 1]
            if nx == chr(92):
                out += chr(92)
            elif nx == chr(34):
                out += chr(34)
            elif nx == "n":
                out += chr(10)
            elif nx == "t":
                out += chr(9)
            else:
                unsup("unsupported escape in string literal")
            i += 2
        else:
            out += c
            i += 1
    return out



def lower_owned_pool_fill(m: IrMod) -> None:
    # R63 M4 RA：每函数基础槽的 slot_owned（stage0 backend 帧记录 owned 清单的
    # 直接输入；IR dump 不含）。口径 = IRFunction::new_slot 的「堆即 owned」默认，
    # 再按 finalize_param_borrows（只读堆形参）与 borrow.cpp（借用槽）置 0；
    # unknown 槽沿用 lowering 记账的 store 标记（stage0 同口径）。必须在 borrow 遍
    # 之后调用（owner=false 的覆盖来自那一遍）。asm 侧按 f.idx 取用，内联追加的
    # 槽超出池长时回退文本启发式（见 asm_o2.o2_frame_owned_overrides）。
    while len(OWNED_FLAT) > 0:
        OWNED_FLAT.pop()
