# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_ir.py —— selfhost/lower_base.py 第 2/3 段（原行 900-1762，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_base.py → lower_ir.py → lower_import.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def is_noreturn_rt(text: str) -> bool:
    # 从 "call.rt <name>(...)" 文本取 <name>，比对 stage0 的 noreturn 清单。
    p: int = text.find("call.rt ")
    if p < 0:
        return False
    q: int = text.find("(")
    if q < 0:
        return False
    nm: str = text[p + 8:q]
    if nm in ("pa_raise", "pa_raise_value", "pa_raise_value_from"):
        return True
    if nm == "pa_raise_instance":
        return True
    if nm in ("pa_reraise", "pa_exc_reraise"):
        return True
    if nm in ("pa_eh_raise", "pa_eh_raise_value_from"):
        return True
    if nm in ("pa_eh_reraise", "pa_eh_rethrow"):
        return True
    return False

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
    f.ann_unknown.append(0)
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
    neg: bool = False
    if len(t) > 0 and t[0] == "-":
        neg = True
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
    if neg and dec != "0":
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
    # stage0 cpp-final:src/backend/big.cpp gen_const_big：const.big #k 指向 .Lbig<k> 静态对象；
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


# Loads from mutable owners are borrowed. A later operand or the callee
# can overwrite that owner before the current value is consumed. Ordinary
# local slots and fresh temporaries already own their values.
def pin_borrow(m: IrMod, f: IrFn, v: int) -> int:
    # Preserve the frozen unoptimized canonical serialization ABI.
    if m.legacy_canonical == 1 or v < 0 or fresh_has(f, v):
        return 0
    ty: str = fn_vty(f, v)
    if own_kind_of(ty) == 0:
        return 0
    ins: list[Rec] = f.blocks[f.cur].insts
    i: int = len(ins) - 1
    while i >= 0:
        r: Rec = ins[i]
        if r.dst == v:
            if r.op == "load.slot" or r.op[0:6] == "const." or r.op == "func.addr":
                return 0
            break
        i -= 1
    print_pin(m, f, v, ty)
    return 1


# Attribute/index reads and operators can execute user code without an
# explicit call (property, __getitem__, comparison and truth protocols).
def may_reenter(n: Node) -> bool:
    if n.kind == "BIN" or n.kind == "CALL" or n.kind == "LABELED":
        return True
    for kid in n.kids:
        if may_reenter(kid):
            return True
    for group in n.groups:
        for child in group.kids:
            if may_reenter(child):
                return True
    return False


def eval_before_effect(m: IrMod, f: IrFn, env: Env, left: Node, right: Node) -> int:
    v: int = gen_expr(m, f, env, left)
    if may_reenter(right):
        pin_borrow(m, f, v)
    return v


def eval_before_args(m: IrMod, f: IrFn, env: Env, node: Node, args: list[Node], start: int) -> int:
    v: int = gen_expr(m, f, env, node)
    i: int = start
    while i < len(args):
        if may_reenter(args[i]):
            pin_borrow(m, f, v)
            break
        i += 1
    return v


def pin_argument(m: IrMod, f: IrFn, v: int, pins: list[int]) -> None:
    # Suspended arguments are spilled to frame slots, whose cleanup owns
    # the restored value. Never take their pre-suspend temporary again.
    if pin_borrow(m, f, v) == 1 and f.is_coro == 0 and is_heap(fn_vty(f, v)) == 1:
        pins.append(v)


def release_arguments(m: IrMod, f: IrFn, pins: list[int]) -> None:
    # On exception the normal temporary unwind consumes these references.
    # On success release before evaluating the next enclosing expression.
    while pins:
        v: int = pins.pop()
        rc_temp_take(m, f, v)
        rc_dec(m, f, v)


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
    # stage0 lower_cmp_single 的 `is` / `is not` 分支（P0）：先求两侧（保留
    # 求值副作用），再按静态类型折叠或机器字比较。
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    a0: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
    b0: int = gen_expr(m, f, env, n.kids[1])
    is_not: int = 0
    if op == "is not":
        is_not = 1
    if m.legacy_canonical == 0 and ((is_dyn_ty(lt) and rt == IR_NONE) or (is_dyn_ty(rt) and lt == IR_NONE)):
        val: int = a0 if is_dyn_ty(lt) else b0
        none: int = e_call_rt(m, f, "pa_any_is_none", IR_BOOL, [val])
        # A next(..., None) fallback is boxed. A raw zero from a typed
        # integer iterator is a successful yield, never that sentinel.
        item: Node = n.kids[0] if is_dyn_ty(lt) else n.kids[1]
        if iterator_has_boxed_none(m, env, item) == 1:
            nonzero: int = e_cmp(m, f, "ne", e_mov(m, f, val, IR_INT), e_const_int(m, f, 0))
            none = e_bin_ty(m, f, "and", IR_BOOL, none, nonzero)
        return e_cmp(m, f, "eq", none, e_const_bool(m, f, 1 - is_not))
    if m.legacy_canonical == 0 and ((is_dyn_ty(lt) and rt == IR_BOOL) or (is_dyn_ty(rt) and lt == IR_BOOL)):
        # 0.953：unknown 域里的 bool 是规范 JSONBOOL 盒；与静态 bool 的
        # `is` 按值判（JSON 解析与动态路径得到的是同一个语义单例）。
        val_b: int = a0 if is_dyn_ty(lt) else b0
        want_b: int = b0 if is_dyn_ty(lt) else a0
        same_b: int = e_call_rt(m, f, "pa_dyn_is_bool", IR_BOOL, [val_b, want_b])
        return e_cmp(m, f, "eq", same_b, e_const_bool(m, f, 1 - is_not))
    # 静态折叠：另一侧确定是 None 字面量、这侧确定不是 None（数值/布尔域，
    # None 与 0 同形的冲突只在这些类型上）。判据 = C++ ty_num_none_ambiguous。
    # Optional[int]（C 指针的 PyAdamas 形态）：None 就是 0（C++
    # ty_num_none_ambiguous 口径——可选整数的 None 与 0 同形，可比较）。
    if rt == IR_NONE and ty_opt_inner(lt) == IR_INT:
        a0 = cmp_as_bits(m, f, a0, lt)
        return e_cmp(m, f, "ne" if is_not else "eq", a0,
                     e_const_int(m, f, 0))
    if lt == IR_NONE and ty_opt_inner(rt) == IR_INT:
        b0 = cmp_as_bits(m, f, b0, rt)
        return e_cmp(m, f, "ne" if is_not else "eq", b0,
                     e_const_int(m, f, 0))
    fold: bool = False
    if rt == IR_NONE and is_num_ty(lt) == 1:
        fold = True
    if lt == IR_NONE and is_num_ty(rt) == 1:
        fold = True
    if fold:
        return e_const_bool(m, f, is_not)
    if (lt == IR_BOOL and rt == IR_INT) or (lt == IR_INT and rt == IR_BOOL):
        # 0.953：bool 与 int 在静态域都占一个机器字，但对象身份不同。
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


def e_vcall_static(m: IrMod, f: IrFn, slot: int, ty: str, recv: int,
                   args: list[int]) -> int:
    # stage0 IrOp::VCallStatic：self 只用于 vtable 解析，不进实参（静态方法在
    # 实例上调用时按运行期类解析实现；stage0 backend 的 vcall.static）。
    return fn_def(m, f, ty, "vcall.static " + vs(recv) + "[" + str(slot) + "](" +
                  rt_args(args) + ")")


def e_super_vcall(m: IrMod, f: IrFn, cid: int, slot: int, ty: str,
                  args: list[int]) -> int:
    # stage0 ir.cpp SuperVCall：'%d = super[cid] %a[slot](%a, args...)'。
    # a = args[0]（self）；运行期按对象动态 MRO 从 cid 之后找 slot 的实现。
    return fn_def(m, f, ty, "super[" + str(cid) + "] " + vs(args[0]) + "[" +
                  str(slot) + "](" + rt_args(args) + ")")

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
    # stage0 store_field：retain/旧值释放；unknown 域字段按注册表（B01）。
    if fty == "unknown":
        return store_field_unknown(m, f, obj, off, v, vty)
    if is_heap(fty):
        # qdebt：stage0 store_field = move_fresh + retain_for_store（堆目
        # 标：堆源 rc_inc / unknown 源 rc_inc_unknown / 标量与 None 源不 retain），
        # 不是无条件 retain（del_method 的 Optional[类] 字段写 None 多发了一条
        # pa_rc_inc）。
        if fresh_take(f, v) == 1:
            rc_temp_take(m, f, v)
            f.rc_pushes -= 1
        elif is_heap(vty) == 1:
            rc_inc(m, f, v)
        elif vty in ("unknown", ""):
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


# 程序退出时的全局根释放口径（stage0 cpp-final:src/lower/impl_slots.cpp
# release_globals）：默认发 pa_rc_dec_exit —— 实例对象交给紧随其后的
# pa_gc_shutdown「整堆皆垃圾」清扫，不逐个 RC 级联（有 __del__ 的类由运行期
# 回退逐对象路径）。PYADAMAS_EXIT_DEC_ELIDE=0 时退回 pa_rc_dec（canonical/
# 自举对拍脚本统一设 0，保证两边确定性形态一致）。
EXIT_DEC_ELIDE_CACHE: list[int] = [-1]
EXIT_DEC_DEFAULT: list[int] = [0]  # Low-level canonical IR keeps explicit release calls.


def exit_dec_elide_on() -> int:
    if EXIT_DEC_ELIDE_CACHE[0] < 0:
        # 不写 `v: str` 注解：os.getenv 返回 str | None，注解成 str 会把 None
        # 的指针当字符串传入比较（实测段错误）。让推断给出 Optional，再收窄。
        v = os.getenv("PYADAMAS_EXIT_DEC_ELIDE")
        if v == None:
            EXIT_DEC_ELIDE_CACHE[0] = EXIT_DEC_DEFAULT[0]
        else:
            # Optional[str] 先显式收窄成 str 再比字面量（与 lower_import.tt_env /
            # lower_listsuffix 同口径；optstr 直接 == 字面量会走指针比较）。
            v2: str = v
            if v2 == "0":
                EXIT_DEC_ELIDE_CACHE[0] = 0
            else:
                EXIT_DEC_ELIDE_CACHE[0] = 1
    return EXIT_DEC_ELIDE_CACHE[0]


def rc_dec_exit(m: IrMod, f: IrFn, v: int) -> None:
    e_call_rt_void(m, f, "pa_rc_dec_exit", [v])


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
    # 带源静态类型的 store_global（stage0 store_global 的 move_fresh +
    # retain_for_store 口径）。只有 unknown 目标槽需要按源类型分流：
    #   堆源 → rc_inc；unknown 源 → rc_inc_unknown；标量源 → 不 retain。
    ty: str = m.globals_t[gi]
    if ty != "unknown":
        store_global_known(m, f, gi, v)
        return
    moved: bool = False
    if fresh_take(f, v) == 1:
        # move_fresh：fresh 值（必为堆）把临时栈那份转给全局（take）。
        rc_temp_take(m, f, v)
        f.rc_pushes -= 1
        moved = True
    if not moved:
        if src_ty in ("unknown", ""):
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
        # 跨模块 extern 全局（debug 名含点号）的存储属于对方模块，
        # 出口不释放（stage0 release_globals 的 `if (g.external) continue`）。
        # 模块类 ctor extern 全局（debug 名 = pyadamas$... 符号）同样跳过。
        if extern_global_name(m.globals_n[gi]) == 1:
            gi += 1
            continue
        # stage0：unknown 全局可能装着非堆值，按注册表释放（P0：模块级
        # except-as 绑定名就是 unknown 全局）。
        if ty == "unknown":
            rc_dec_unknown(m, f, e_load_global(m, f, gi, ty))
            gi += 1
            continue
        if is_heap(ty):
            if exit_dec_elide_on() == 1:
                rc_dec_exit(m, f, e_load_global(m, f, gi, ty))
            else:
                rc_dec(m, f, e_load_global(m, f, gi, ty))
        gi += 1


# ── 堆值 RC 原语（复刻 stage0 cpp-final:src/lower/impl_rc.h 的临时栈水位模型）──────────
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
    if fn_vty(f, base) == "bytes" and ty == IR_INT:
        return e_call_rt(m, f, "pa_bytes_at", IR_INT, [base, idx])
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


def param_slot_stored(f: IrFn, slot: int) -> bool:
    # 槽 slot 是不是「被函数体写过的堆形参」：stage0 inc_params 入口 retain
    # 保留、出口 release 保留的那类。
    i: int = 0
    while i < len(f.params):
        if f.params[i] == slot:
            j: int = 0
            while j < len(f.param_stored):
                if f.param_stored[j] == i:
                    return True
                j += 1
            return False
        i += 1
    return False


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
        # qdebt：stage0 release_slots 的 unknown 域分支按 TyKind::Unknown 判定，
        # 显式联合（"A | B"，stage0 也是 Unknown + 成员表）同属该域：只释放写过
        # （slot_owned）的槽，按注册表 dec，再清零（共享 const.int 0）；load.slot
        # 的 IR 类型仍是槽自身文本（联合文本），与 stage0 逐字节一致。
        if ty_union_domain(ty) == 1:
            # cover1：unknown 槽分支——只释放写过的槽。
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
            if borrowed == 1 and not param_slot_stored(f, s):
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
        self.prefix: dict[str, int] = {}
        # P0：显式标注名集合（for 目标重绑定下保持声明类型；stage0 口径）。
        self.ann: list[str] = []
        self.class_receiver: str = ""  # 仅裸 @classmethod 的首个形参
        self.declared_globals: list[str] = []  # 匹配成功后判定写回目的地

    def find(self, name: str) -> int:
        # -1 is a removal tombstone; -2 means consult the shared prefix.
        local: int = self.idx.get(name, -2)
        if local != -2:
            return local
        return self.prefix.get(name, -1)

    def drop_at(self, i: int) -> None:
        # Keep the lookup index complete, including after except-as cleanup.
        self.idx[self.names[i]] = -1
        self.names.pop(i)
        self.tys.pop(i)
        while i < len(self.names):
            self.idx[self.names[i]] = i
            i += 1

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
    return type_trim(s)


def ty_split_top(inner: str) -> list[str]:
    return type_split_args(inner)


def container_shape(t: str, bare: str, prefix: str, allow_empty: bool) -> bool:
    # list[]、dict[] 不是有效的元素类型；set[] 是已有的空集合占位。
    if t == bare:
        return True
    if not t.startswith(prefix) or not t.endswith("]"):
        return False
    return allow_empty or len(t) > len(prefix) + 1


def ty_is_list_ty(t: str) -> int:
    return 1 if container_shape(t, "list", "list[", False) else 0


def ty_is_tuple_ty(t: str) -> int:
    return tuple_shape(t)


def ty_is_dict_ty(t: str) -> bool:
    return container_shape(t, "dict", "dict[", False)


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
    return parse_container_type(t).args


# Binding is independent of the slot payload (zero, False and None are values).
# Mark only source reads; retains, overwrites and exit cleanup use e_load_slot.
def local_read(m: IrMod, f: IrFn, s: int, ty: str) -> int:
    v: int = e_load_slot(m, f, s, ty)
    if not fn_term(f):
        rs: list[Rec] = f.blocks[f.cur].insts
        r: Rec = rs[len(rs) - 1]
        r.local_read = s
        r.local_zc = f.zc_depth
    return v


def local_clear(m: IrMod, f: IrFn, s: int, zero: int) -> None:
    e_store_slot(m, f, s, zero)
    if not fn_term(f):
        rs: list[Rec] = f.blocks[f.cur].insts
        rs[len(rs) - 1].local_clear = 1


# Resume dispatch itself does not carry a fresh activation. Propagate facts
# from the suspended frame to its continuation, injected exception handlers,
# delegate and state-specific close cleanup. These are analysis-only edges.
def local_suspend_edges(f: IrFn, last: Rec, close_states: list[int],
                        close_blocks: list[int]) -> list[int]:
    state: int = spill_state_of(last.text)
    i: int = 0
    while i < len(f.gen_states):
        if f.gen_states[i] == state:
            out: list[int] = [f.gen_cont[i]]
            for land in gen_snap_hl(f, i):
                if land >= 0:
                    out.append(land)
            delegate: int = delegate_at(f, i).resume_block
            if delegate >= 0:
                out.append(delegate)
            j: int = 0
            while j < len(close_states):
                if close_states[j] == state:
                    out.append(close_blocks[j])
                j += 1
            return out
        i += 1
    unsup("missing continuation for suspended local analysis")
    return []


# Forward may-unbound analysis. A successful store kills the fact; del generates
# it. Union at joins, including loop backedges. Handlers inherit the state
# at try entry, not assignments that might be bypassed. Any deleted slot may
# additionally be absent at a landing pad (including legacy setjmp exits).
def local_checks(f: IrFn, entry: list[int], flags: list[int], start: int,
                 close_states: list[int], close_blocks: list[int]) -> int:
    incoming: list[list[int]] = []
    edges: list[list[int]] = []
    deleted: list[int] = borrow_zero_list(len(entry))
    landings: list[int] = []
    for b in f.blocks:
        state: list[int] = borrow_zero_list(len(entry))
        succ: list[int] = []
        if len(b.insts) > 0:
            last: Rec = b.insts[len(b.insts) - 1]
            if last.op == "branch" or last.op == "jump":
                succ = borrow_bb_targets(last)
            elif last.op == "gen.yield" or last.op == "gen.await":
                succ = local_suspend_edges(f, last, close_states, close_blocks)
            if b.local_land >= 0:
                succ.append(b.local_land)
                landings.append(b.local_land)
            if last.op == "branch" and len(b.insts) >= 2 and b.insts[len(b.insts) - 2].op == "setjmp":
                landings.append(succ[0])
        incoming.append(state)
        edges.append(succ)
        for r in b.insts:
            if r.op == "store.slot":
                r.local_store = lower_store_slot_idx(r)
                if r.local_clear == 1:
                    deleted[r.local_store] = 1
    incoming[start] = entry[:]
    for land in landings:
        incoming[land] = deleted[:]
    changed: bool = True
    count: int = 0
    while changed:
        changed = False
        bi: int = 0
        while bi < len(f.blocks):
            live: list[int] = incoming[bi][:]
            for rec in f.blocks[bi].insts:
                s: int = rec.local_read
                if s >= 0 and live[s] == 1:
                    if rec.local_guard == 0:
                        rec.local_guard = 1
                        flags[s] = 1
                        count += 1
                if rec.local_store >= 0:
                    live[rec.local_store] = rec.local_clear
            for target in edges[bi]:
                dest: list[int] = incoming[target]
                j: int = 0
                while j < len(live):
                    if live[j] == 1 and dest[j] == 0:
                        dest[j] = 1
                        changed = True
                    j += 1
            bi += 1
    return count


def guard_locals(m: IrMod, f: IrFn) -> None:
    guard_frame_locals(m, f, 0, [], [])


def guard_frame_locals(m: IrMod, f: IrFn, start: int, close_states: list[int],
                       close_blocks: list[int]) -> None:
    if len(f.blocks) == 0:
        return
    entry: list[int] = borrow_zero_list(len(f.slot_ty))
    for b in f.blocks:
        for r in b.insts:
            if r.local_read >= 0:
                entry[r.local_read] = 1
    for p in f.params:
        entry[p] = 0
    flags: list[int] = borrow_zero_list(len(entry))
    if local_checks(f, entry, flags, start, close_states, close_blocks) == 0:
        return
    # Keep split blocks adjacent, inside their original eh.begin/eh.end range.
    # Branch targets refer to the first piece; pending releases to the last.
    first: list[int] = []
    tail: list[int] = []
    pos: int = 0
    for block in f.blocks:
        first.append(pos)
        for inst in block.insts:
            pos += 2 * inst.local_guard
        tail.append(pos)
        pos += 1
    i: int = 0
    while i < len(EARLY_FNS):
        if EARLY_FNS[i] == f.idx and EARLY_BLOCKS[i] < len(tail):
            EARLY_BLOCKS[i] = tail[EARLY_BLOCKS[i]]
        i += 1
    # Resolve every flag before rewriting g.entry: its stores must never
    # interpret a pending 0/1 marker as the index of a parameter slot.
    i = 0
    while i < len(flags):
        if flags[i] == 1:
            flags[i] = fn_slot_new(f, IR_BOOL)
        else:
            flags[i] = -1
        i += 1
    old: list[BBlk] = f.blocks
    saved: int = f.cur
    line: int = m.cur_line
    f.blocks = []
    for src in old:
        fn_switch(f, fn_new_block(f, src.name))
        # g.entry runs on every resume. Initialize only at g.start, so the
        # ordinary scalar frame slots retain their bits across suspensions.
        if f.cur == first[start]:
            i = 0
            while i < len(flags):
                if flags[i] >= 0:
                    e_store_slot(m, f, flags[i], e_const_bool(m, f, 1 - entry[i]))
                i += 1
        for rec in src.insts:
            m.cur_line = rec.line
            if rec.local_guard == 1:
                s: int = rec.local_read
                ok: int = e_load_slot(m, f, flags[s], IR_BOOL)
                fail: int = fn_new_block(f, "local.unbound")
                cont: int = fn_new_block(f, "local.bound")
                e_branch(m, f, ok, cont, fail)
                fn_switch(f, fail)
                f.zc_depth = rec.local_zc
                msg: str = "cannot access local variable '" + f.slot_names[s] + "' where it is not associated with a value"
                mod_raise_type_msg(m, f, "UnboundLocalError", msg)
                f.zc_depth = 0
                fn_switch(f, cont)
            if rec.op == "branch" or rec.op == "jump":
                rec.text = ir_remap_bb_text(rec.text, first)
            f.blocks[f.cur].insts.append(rec)
            slot: int = rec.local_store
            if slot >= 0 and flags[slot] >= 0:
                e_store_slot(m, f, flags[slot], e_const_bool(m, f, 1 - rec.local_clear))
    f.cur = tail[saved]
    m.cur_line = line
