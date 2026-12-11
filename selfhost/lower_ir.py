# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_ir.py —— selfhost/lower_base.py 第 2/3 段（原行 900-1762，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_base.py → lower_ir.py → lower_import.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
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


def e_un_bitnot(m: IrMod, f: IrFn, a: int) -> int:
    return fn_def(m, f, IR_INT, "un.bitnot " + vs(a))


def e_un_not(m: IrMod, f: IrFn, a: int) -> int:
    return fn_def(m, f, IR_BOOL, "un.not " + vs(a))


def e_cmp(m: IrMod, f: IrFn, kind: str, a: int, b: int) -> int:
    return fn_def(m, f, IR_BOOL, "cmp." + kind + " " + vs(a) + ", " + vs(b))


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


def e_call_direct(m: IrMod, f: IrFn, fidx: int, ty: str, args: list[int]) -> int:
    return fn_def(m, f, ty, "call.direct f" + str(fidx) + "(" + rt_args(args) + ")")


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


def store_field(m: IrMod, f: IrFn, fty: str, obj: int, off: int, v: int) -> None:
    # stage0 lower/impl_slots.cpp store_field：move_fresh/retain → 读旧值 →
    # 写 → dec 旧值（堆字段）；非堆字段只写。
    if is_heap(fty):
        retain_elem(m, f, v)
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
        if is_heap(ty) and m.globals_n[gi].find(".") < 0:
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

    def find(self, name: str) -> int:
        i: int = 0
        while i < len(self.names):
            if self.names[i] == name:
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
    if len(t) > 7 and t[0:6] == "tuple[" and t[len(t) - 1] == "]":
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
    if t == "tuple":
        return []
    return ty_split_top(t[6:len(t) - 1])


def ann_ty(n: Node) -> str:
    if n.kind == "LEAF" and n.head == "Name(int)":
        return IR_INT
    if n.kind == "LEAF" and n.head == "Name(bool)":
        return IR_BOOL
    if n.kind == "LEAF" and n.head == "Name(str)":
        return IR_STR
    if n.kind == "LEAF" and n.head == "Name(float)":
        return IR_FLOAT
    if n.kind == "LEAF" and n.head == "Name(bytes)":
        return "bytes"
    if n.kind == "LEAF" and n.head == "Name(u64)":
        return "u64"
    if n.kind == "LEAF" and n.head == "Name(big)":
        return "big"
    if n.kind == "LEAF" and n.head[0:5] == "Name(":
        nm: str = head_args(n.head)
        i: int = 0
        while i < len(CLASS_TYS):
            if CLASS_TYS[i] == nm:
                return nm
            i += 1
    if n.kind == "BIN" and n.head == "Subscript":
        if n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(list)":
            et: str = ann_ty(n.kids[1])
            if et == IR_INT or et == IR_BOOL or et == IR_STR or et == IR_FLOAT:
                return "list[" + et + "]"
            # R37 prescan：list[类] / list[容器]（前端 Group.kids: list[Node] 等）。
            if ty_is_cls(et) == 1 or ty_is_list_ty(et) == 1 or ty_is_dict_ty(et) == 1 or ty_is_tuple_ty(et) == 1:
                return "list[" + et + "]"
            unsup("list element type " + et)
        if n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(dict)":
            tk: Node = n.kids[1]
            if tk.kind != "SEQ" or tk.head != "Tuple" or len(tk.kids) != 2:
                unsup("dict annotation shape")
            kt: str = ann_ty(tk.kids[0])
            vt: str = ann_ty(tk.kids[1])
            if kt == IR_STR and (vt == IR_INT or vt == IR_BOOL or vt == IR_STR or ty_is_cls(vt) == 1):
                return "dict[" + kt + ", " + vt + "]"
            unsup("dict key/value type")
        if n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(tuple)":
            # R37 prescan：tuple[...]（前端 decode_escape 返回 tuple[str, int]）。
            tk2: Node = n.kids[1]
            parts: list[Node] = []
            if tk2.kind == "SEQ" and tk2.head == "Tuple":
                parts = tk2.kids
            else:
                parts.append(tk2)
            txt: str = "tuple["
            i2: int = 0
            while i2 < len(parts):
                et2: str = ann_ty(parts[i2])
                if et2 == IR_NONE:
                    unsup("tuple element type None")
                if i2 > 0:
                    txt += ", "
                txt += et2
                i2 += 1
            return txt + "]"
    if n.kind == "LEAF" and n.head == "Constant(None)":
        return IR_NONE
    unsup("annotation " + n.head)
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
    # R37：list[类] / list[dict[...]] / list[list[...]]（前端节点表）。
    if ty_is_list_ty(ty) == 1 and len(ty) > 6:
        inner: str = list_inner_ty(ty)
        if ty_is_cls(inner) == 1 or ty_is_list_ty(inner) == 1 or ty_is_dict_ty(inner) == 1 or ty_is_tuple_ty(inner) == 1:
            return inner
    return ""


def sup_ty(t: str) -> int:
    # R35：类成员（字段/方法签名）允许的类型集合（与顶层函数口径一致）。
    if t == IR_INT or t == IR_BOOL or t == IR_STR or t == IR_NONE or t == IR_FLOAT:
        return 1
    if t == "bytes" or t == "u64" or t == "big":
        return 1
    if ty_is_list_ty(t) == 1:
        if sup_ty(list_inner_ty(t)) == 1:
            return 1
        return 0
    if ty_is_tuple_ty(t) == 1:
        es: list[str] = tuple_elem_tys(t)
        i: int = 0
        while i < len(es):
            if sup_ty(es[i]) == 0:
                return 0
            i += 1
        return 1
    if ty_is_dict_ty(t) == 1:
        ps: list[str] = ty_split_top(t[5:len(t) - 1])
        if len(ps) == 2 and ps[0] == IR_STR and sup_ty(ps[1]) == 1:
            return 1
        return 0
    if ty_is_cls(t) == 1:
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


def decode_bytes_inner(inner: str) -> str:
    # bytes 字面量的 AST 内容：ASCII 原样；字节值 128..255 被 parser 编码成
    # chr(57344+o)（quote_bytes）。IR string 表存原始字节，但 pa 的 str 是
    # UTF-8 —— 高位字节无法无损表示，先 fail-closed（前端 bytes 字面量全 ASCII）。
    out: str = ""
    i: int = 0
    while i < len(inner):
        c: str = inner[i]
        o: int = ord(c)
        if o >= 128:
            unsup("non-ascii bytes literal")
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
                unsup("unsupported escape in bytes literal")
            i += 2
        else:
            out += c
            i += 1
    return out


def ret_ty(n: Node) -> str:
    rg: list[Node] = maybe_grp(n, "returns:")
    if len(rg) == 0:
        return IR_NONE
    return ann_ty(rg[0])


def arg_pos_params(n: Node) -> list[str]:
    names: list[str] = []
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            names.append(a.name)
        elif a.kind == "kwonly":
            unsup("keyword-only parameter" + a.name)
        else:
            unsup("*args/**kwargs parameter" + a.name)
        i += 1
    return names


def arg_pos_types(n: Node) -> list[str]:
    tys: list[str] = []
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            tys.append(ann_ty(a.ann))
        i += 1
    return tys


# ── 顶层函数表 ──────────────────────────────────────────────────────
def fn_find(m: IrMod, name: str) -> int:
    i: int = 0
    while i < len(m.fn_names):
        if m.fn_names[i] == name:
            return i + 1
        i += 1
    return -1


def precompute_funcs(m: IrMod, body: list[Node]) -> None:
    fn_count: int = 1  # f0 = __pa_main
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "CLASSDEF":
            ci: int = cls_find(head_args(st.head))
            if ci < 0:
                unsup("class not prescanned: " + head_args(st.head))
            fn_count += len(CLASSES[ci].methods) + 1
        elif st.kind == "FUNCDEF":
            nm: str = head_args(st.head)
            names: list[str] = arg_pos_params(st)
            ptypes: list[str] = arg_pos_types(st)
            if len(names) != len(ptypes):
                unsup("parameter annotation count mismatch: " + nm)
            _check_func_body(st)
            m.fn_names.append(nm)
            m.fn_params.append(ptypes)
            m.fn_rets.append(ret_ty(st))
            m.fn_expected.append(fn_count)
            fn_count += 1
        i += 1


def _check_func_body(n: Node) -> None:
    # 只接受「形参全 int/bool、返回 int/None、无装饰器、非 async、无默认值」的函数。
    if len(n.defaults) > 0 or len(n.kw_defaults) > 0:
        unsup("default parameter value")
    if n.head.find(" async") >= 0:
        unsup("async function")
    if len(n.dec_exprs) > 0:
        unsup("decorator")
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            t: str = ann_ty(a.ann)
            if sup_ty(t) == 0:
                unsup("non-int parameter type " + t)
        i += 1
    r: str = ret_ty(n)
    if sup_ty(r) == 0:
        unsup("non-int return type " + r)


def ty_is_cls(t: str) -> int:
    i: int = 0
    while i < len(CLASS_TYS):
        if CLASS_TYS[i] == t:
            return 1
        i += 1
    return 0


def cls_node_used(n: Node, cname: str) -> int:
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head == "Name(" + cname + ")":
            return 1
    i: int = 0
    while i < len(n.groups):
        if cls_node_used_list(n.groups[i].kids, cname) == 1:
            return 1
        i += 1
    return cls_node_used_list(n.kids, cname)


def cls_node_used_list(ns: list[Node], cname: str) -> int:
    i: int = 0
    while i < len(ns):
        if cls_node_used(ns[i], cname) == 1:
            return 1
        i += 1
    return 0


def cls_ann_ty(n: Node, ctx: str) -> str:
    t: str = ann_ty(n)
    if sup_ty(t) == 0:
        unsup("class member type " + t + " (" + ctx + ")")
    return t


# ── R38 G21：隐式字段（__init__/方法体里 self.x = v，类体无标注）──────────
# stage0 typecheck 语义（src/typecheck/stmt.cpp add_implicit_field +
# fieldtype.cpp R31 定型）：
#   * 写点 = 声明类自己方法里的 self.x = v（任意方法，检查序 = 方法声明序）；
#   * 类体无标注的字段类型由写点值类型定；R31 hint 可定型时字段在方法体检查
#     前按名字字典序预建（apply_field_hints），不可定型时按首写序追加；
#   * 外部写（o.x = v）会让该字段整条放弃定型 → 首写序。
# 本实现只建模可证明的形态，其余 fail-closed：写点类型互不相同 / 值类型推不出 /
# 空 list 字面量（类型洞要等使用点回填，未建模）/ None 初值。


def attr_self_name(tg: Node) -> str:
    # 赋值目标 self.<name> → name；其余（局部/全局/下标/其他属性）→ ""。
    if tg.kind != "BIN" or tg.head[0:11] != "Attribute(.":
        return ""
    if len(tg.kids) != 1:
        return ""
    b: Node = tg.kids[0]
    if b.kind == "LEAF" and b.head == "Name(self)":
        return tg.head[11:len(tg.head) - 1]
    return ""

