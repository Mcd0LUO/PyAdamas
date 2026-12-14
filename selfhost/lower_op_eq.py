# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_op_eq.py —— R60 cov-eq：容器/dunder 相等（list/dict/tuple/set/range 的 ==/!=、
#   __eq__/__ne__/__lt__ 等 dunder、元素链描述符）与 str/bytes % 格式化、str.format 最小建模
#   （R60 从 lower_op.py 切出，保持每段 <=1200 行）。
# 顺序契约：lower_expr.py → lower_op.py → lower_op_eq.py → lower_print.py → lower_op_method.py → lower_call.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
    # stage0 lower/expr_container.cpp lower_ifexp：先分配借槽（new_borrow_slot），
    # 再求 test、发 branch；两分支 coerce 到 join 类型后 store.slot，end 块
    # load.slot。块名与 stage0 完全一致（IR 逐字节契约的一部分）。
    test: Node = grp(n, "test:")[0]
    body: Node = grp(n, "body:")[0]
    orelse: Node = grp(n, "orelse:")[0]
    ty: str = ifexp_join(expr_type(m, env, body), expr_type(m, env, orelse))
    tmp: int = fn_slot_new(f, ty)
    # R42：ifexp 的 join 槽是 new_borrow_slot（借用槽），不是 owned 局部槽。
    # 必须登记到 f.borrow_slots，否则 release_heap_slots 会在函数出口对**借用值**
    # 再发一次 load/dec -> 双重释放（stage2 自举时 SIGSEGV/refcount panic：
    # 源码里 `x if cond else y` 的堆结果就是这个形态）。stage0 出口对借用槽
    # 一条指令都不发（连 load/dec/清零都没有），这里与 stage0 对齐。
    f.borrow_slots.append(tmp)
    c: int = gen_expr(m, f, env, test)
    c = truth_val(m, f, env, c, expr_type(m, env, test))
    then_b: int = fn_new_block(f, "ifexp.then")
    else_b: int = fn_new_block(f, "ifexp.else")
    end_b: int = fn_new_block(f, "ifexp.end")
    e_branch(m, f, c, then_b, else_b)
    fn_switch(f, then_b)
    bv: int = gen_expr(m, f, env, body)
    bv = ifexp_coerce(m, f, env, body, bv, ty)
    e_store_slot(m, f, tmp, bv)
    e_jump(m, f, end_b)
    fn_switch(f, else_b)
    ov: int = gen_expr(m, f, env, orelse)
    ov = ifexp_coerce(m, f, env, orelse, ov, ty)
    e_store_slot(m, f, tmp, ov)
    e_jump(m, f, end_b)
    fn_switch(f, end_b)
    return e_load_slot(m, f, tmp, ty)
def class_format_slot(ty: str) -> int:
    ci: int = cls_find(ty)
    if ci >= 0:
        cl: Cls = CLASSES[ci]
        mi: int = cls_lk_find(cl, "__format__")
        if mi < 0 or len(cl.lk_ptys[mi]) != 2 or cl.lk_ptys[mi][1] != IR_STR or cl.lk_rets[mi] != IR_STR:
            unsup("__format__ signature for " + ty)
        return cl.lk_slots[mi]
    # R88：纯 Python 模块类（decimal.Decimal 等）的 __format__ —— stage0 把
    # 模块类实例当 TyKind::Class，f-string/format() 走同一个 __format__ 槽。
    pci: int = pymodcls_by_ty(ty)
    if pci >= 0:
        row: int = pymodcls_method_row(pci, "__format__")
        if row < 0:
            return -1
        if PM_M_KIND[row] != 0 or len(PM_M_PTYS[row]) != 1 or PM_M_PTYS[row][0] != IR_STR:
            unsup("__format__ signature for " + ty)
        if PM_M_RET[row] != IR_STR:
            unsup("__format__ return type for " + ty)
        return PM_M_SLOT[row]
    return -1


def fmt_fn_for(ty: str) -> str:
    if ty == IR_INT:
        return "pa_fmt_i64"
    if ty == IR_BOOL:
        return "pa_fmt_bool"
    if ty == IR_STR:
        return "pa_fmt_str"
    if ty == IR_FLOAT:
        return "pa_fmt_f64"
    if ty == "u64":
        # R62 T-COV B18：定宽 u64 的 f-string 格式化（stage0 FmtU64，无符号）。
        return "pa_fmt_u64"
    # R80：stage0 lower_joined 的定宽整数分派 —— 8/16/32 位（有无符号）在槽内
    # 恒是规范值，格式化走 i64 版；big 走 pa_big_fmt（BigFmt）。
    if ty == "i8" or ty == "i16" or ty == "i32":
        return "pa_fmt_i64"
    if ty == "u8" or ty == "u16" or ty == "u32":
        return "pa_fmt_i64"
    if ty == "big":
        return "pa_big_fmt"
    unsup("f-string format of " + ty)
    return ""


def template_member(ty: str, attr: str) -> list[str]:
    if ty == "tstring.template":
        if attr == "strings":
            return ["pa_template_strings", "list[str]"]
        if attr == "interpolations":
            return ["pa_template_interps", "list[tstring.interpolation]"]
        if attr == "values":
            return ["pa_template_values", "list[unknown]"]
    if ty == "tstring.interpolation":
        if attr == "expression":
            return ["pa_interp_expr", IR_STR]
        if attr == "value":
            return ["pa_interp_value", "unknown"]
        if attr == "conversion":
            return ["pa_interp_conv", IR_STR]
        if attr == "format_spec":
            return ["pa_interp_fmt", IR_STR]
    unsup("unsupported template attribute " + attr)
    return []


def template_list(m: IrMod, f: IrFn, items: list[int], ty: str) -> int:
    seq: int = e_call_rt(m, f, "pa_list_new", ty,
                         [e_const_int(m, f, len(items)), e_const_int(m, f, 1)])
    rc_temp_push(m, f, seq)
    for item in items:
        rc_inc(m, f, item)
        e_call_rt_void(m, f, "pa_list_append", [seq, item, e_const_int(m, f, 1)])
    return seq


def gen_template(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    texts: list[int] = []
    holes: list[int] = []
    literal: str = ""
    for part in n.kids:
        if part.kind == "LEAF":
            inner: str = const_inner(part.head)
            literal += decode_str_inner(inner[1:len(inner) - 1])
        elif part.kind == "FMT":
            texts.append(e_const_str(m, f, intern_str(m, literal)))
            literal = ""
            arg: Node = grp(part, "value:")[0]
            aty: str = expr_type(m, env, arg)
            # The interpolation ABI borrows its value. Do not pass temporary
            # heap results or use it to transport a raw floating point register.
            if aty != IR_INT and aty != IR_BOOL and not (aty == IR_STR and arg.kind == "LEAF"):
                unsup("template expression of type " + aty)
            value: int = gen_expr(m, f, env, arg)
            code: str = head_args(part.head)
            number: int = int(code[code.find("=") + 1:])
            conv: str = "" if number < 0 else chr(number)
            fmt: int = e_const_str(m, f, intern_str(m, ""))
            spec: list[Node] = maybe_grp(part, "format_spec:")
            if len(spec) == 1:
                fmt = gen_joined(m, f, env, spec[0])
            cv: int = e_const_str(m, f, intern_str(m, conv))
            text: int = e_const_str(m, f, intern_str(m, part.params))
            hole: int = e_call_rt(m, f, "pa_interp_new", "tstring.interpolation", [value, text, cv, fmt])
            rc_temp_push(m, f, hole)
            holes.append(hole)
        else:
            unsup("template component")
    texts.append(e_const_str(m, f, intern_str(m, literal)))
    raw: int = template_list(m, f, texts, "list[str]")
    args: int = template_list(m, f, holes, "list[tstring.interpolation]")
    result: int = e_call_rt(m, f, "pa_template_new", "tstring.template", [raw, args])
    rc_temp_push(m, f, result)
    return result


def gen_joined(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower/expr_convert.cpp lower_joined（f-string）：先发空串 seed →
    # 逐段 piece（常量 const.str；FormattedValue 走 pa_fmt_*）→ 段间
    # pa_str_concat。行号口径：内嵌表达式在 f-string 子解析器里从 1 起，
    # stage0 的 cur_line 被改写后**不恢复**（后续指令沿用，直到下个语句/目标
    # 复位）。
    return gen_joined_parts(m, f, env, n)


def gen_joined_parts(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    acc: int = e_const_str(m, f, intern_str(m, ""))
    first: int = 1
    i: int = 0
    while i < len(n.kids):
        part: Node = n.kids[i]
        piece: int = -1
        if part.kind == "LEAF" and part.head[0:9] == "Constant(":
            inner: str = const_inner(part.head)
            if len(inner) == 0 or (inner[0] != chr(34) and inner[0] != chr(39)):
                unsup("non-string literal in f-string")
            txt: str = decode_str_inner(inner[1:len(inner) - 1])
            if len(txt) > 0:
                piece = e_const_str(m, f, intern_str(m, txt))
        elif part.kind == "FMT":
            ch: str = head_args(part.head)
            eq: int = ch.find("=")
            if eq < 0:
                unsup("f-string conversion shape")
            conv: int = int(ch[eq + 1:])
            if conv != -1 and conv != 115 and conv != 114 and conv != 97:
                unsup("f-string conversion shape")
            val: Node = grp(part, "value:")[0]
            vty: str = expr_type(m, env, val)
            # R62 T-COV B05 的 Path/容器 Convert 分派（R62 B18 切分时丢失，本轨恢复）：
            # conv == -1 时 stage0 在 spec 之后再做 convert，故只预取函数名。
            cvt: str = ""
            if conv == -1:
                cvt = fmt_conv_fn(vty)
                # R80：unknown / 显式联合（unknown 值域）的 f-string —— stage0 先
                # convert_to(..., str)（StrAny：CPYFLOAT 按 double、容器按 repr、
                # 其余按整数），再拿字符串按说明符走 pa_fmt_str。
                if cvt == "" and ty_union_domain(vty) == 1:
                    cvt = "pa_str_any"
            fn: str = "pa_fmt_str"
            slot: int = -1
            if cvt == "" and conv == -1:
                slot = class_format_slot(vty)
                if slot < 0:
                    fn = fmt_fn_for(vty)
            prev: int = m.expr_line
            m.expr_line = 1
            m.cur_line = 1
            rawv: int = gen_expr(m, f, env, val)
            # stage0 lower_joined 的 Convert 分支（!s/!r/!a）：先转 str 再走
            # pa_fmt_str；转换在 spec 之前（IR 相对序逐字节复刻）。
            if conv == 115:
                if vty != IR_STR:
                    rawv = convert_to_str(m, f, rawv, vty)
                fn = "pa_fmt_str"
            elif conv == 114 or conv == 97:
                if vty == IR_STR:
                    rawv = e_call_rt(m, f, "pa_repr_str", IR_STR, [rawv])
                    rc_temp_push(m, f, rawv)
                elif cls_find(vty) >= 0:
                    unsup("f-string conversion on class " + vty)
                else:
                    rawv = convert_to_str(m, f, rawv, vty)
                fn = "pa_fmt_str"
            # stage0：spec 先默认 const.str("")，有格式说明时再按 JoinedStr
            # 递归 lower（空串 seed 也要发；常量序号/指令序逐字节复刻）。
            spec: int = e_const_str(m, f, intern_str(m, ""))
            fsv: list[Node] = maybe_grp(part, "format_spec:")
            if len(fsv) > 0:
                spec = gen_joined_parts(m, f, env, fsv[0])
            if cvt != "":
                rawv = e_call_rt(m, f, cvt, IR_STR, [rawv])
                rc_temp_push(m, f, rawv)
            if slot >= 0:
                piece = e_vcall(m, f, slot, IR_STR, [rawv, spec])
            else:
                piece = e_call_rt(m, f, fn, IR_STR, [rawv, spec])
            rc_temp_push(m, f, piece)
            m.expr_line = prev
        else:
            unsup("f-string part")
        if first == 1:
            acc = piece
            first = 0
        else:
            acc = e_call_rt(m, f, "pa_str_concat", IR_STR, [acc, piece])
            rc_temp_push_borrowed(m, f, acc)
        i += 1
    return acc
def ty_is_set_ty(t: str) -> int:
    if t == "set":
        return 1
    if len(t) > 4 and t[0:4] == "set[" and t[len(t) - 1] == "]":
        return 1
    return 0


def ty_is_seq_ty(t: str) -> int:
    if ty_is_list_ty(t) == 1 or ty_is_tuple_ty(t) == 1:
        return 1
    return 0


def fixed_int_ty(t: str) -> int:
    # stage0 is_int_kind：定宽整数（i8..u32）与 int 同链（'i'）。
    if t == "i8" or t == "i16" or t == "i32" or t == "u8":
        return 1
    if t == "u16" or t == "u32" or t == "u64":
        return 1
    return 0


def chain_key_kind(t: str) -> int:
    # stage0 Lowerer::key_kind：0 int/bool/None/定宽整数；1 str；2 float；
    # 4 big；3 其它（按机器字比较）。
    if t == IR_INT or t == IR_BOOL or t == IR_NONE:
        return 0
    if fixed_int_ty(t) == 1:
        return 0
    if t == IR_STR:
        return 1
    if t == IR_FLOAT:
        return 2
    if t == "big":
        return 4
    return 3


def tuple_is_variadic(t: str) -> int:
    es: list[str] = tuple_elem_tys(t)
    if len(es) > 0 and es[len(es) - 1] == "...":
        return 1
    return 0


def elem_chain(t: str) -> str:
    # stage0 expr_ops_eq 的 append_elem_chain：容器元素链（每层一个字符）。
    #   i=int/bool/None/定宽整数；s=str；f=float；b=big；l=子 list/tuple；
    #   d=子 dict；t=子 set；x=unknown/其它。
    et: str = "unknown"
    if ty_is_list_ty(t) == 1:
        et = list_inner_ty(t)
    elif ty_is_tuple_ty(t) == 1:
        es: list[str] = tuple_elem_tys(t)
        if len(es) > 0:
            et = es[0]
        # stage0：定长异构元组（!variadic 且 >1 元素）各元素 key_kind 不一致
        # 时没法用一种方式比，元素类型退 unknown（'x'）。
        if len(es) > 1 and tuple_is_variadic(t) == 0:
            k0: int = chain_key_kind(es[0])
            j: int = 1
            while j < len(es):
                if chain_key_kind(es[j]) != k0:
                    et = "unknown"
                    break
                j += 1
    elif ty_is_dict_ty(t) == 1:
        et = dict_val_ty(t)
    if ty_is_list_ty(et) == 1 or ty_is_tuple_ty(et) == 1:
        return "l" + elem_chain(et)
    if ty_is_dict_ty(et) == 1:
        return "d" + elem_chain(et)
    if ty_is_set_ty(et) == 1:
        return "t" + elem_chain(et)
    kk: int = chain_key_kind(et)
    if kk == 0:
        return "i"
    if kk == 1:
        return "s"
    if kk == 2:
        return "f"
    if kk == 4:
        return "b"
    return "x"

def chain_all_x(c: str) -> int:
    if len(c) == 0:
        return 0
    i: int = 0
    while i < len(c):
        if c[i] != "x":
            return 0
        i += 1
    return 1


def chain_has_x(c: str) -> int:
    i: int = 0
    while i < len(c):
        if c[i] == "x":
            return 1
        i += 1
    return 0


def container_eq_chain(lt: str, rt: str) -> str:
    # stage0 lower_container_eq 的元素链合并：链相同直接用；不同时一侧全 x
    # （信息缺失）→ 两边都降级成 x；真冲突 → 返回空串（调用方退回通用 Cmp）。
    lc: str = elem_chain(lt)
    rc: str = elem_chain(rt)
    if lc == rc:
        return lc
    if chain_all_x(lc) == 1 and chain_all_x(rc) == 1:
        return ""
    if chain_all_x(lc) == 1 or chain_all_x(rc) == 1:
        return "x"
    # R73 P0：一侧链里带 unknown（信息缺失的嵌套容器，如 list[list[unknown]]
    # 对 list[str]）→ 退化成逐元素 unknown 运行期分派，而不是浅比较兜底。
    if chain_has_x(lc) == 1 or chain_has_x(rc) == 1:
        return "x"
    return ""



def cls_assignable_ty(pt: str, at: str) -> int:
    # stage0 assignable(pt, at)：同类或子类（at 的基类链上能找到 pt）。
    if pt == at:
        return 1
    ci: int = cls_find(at)
    if ci < 0:
        return 0
    # R89：多继承的父类在 MRO 里（base_cid 只覆盖主基类链）。
    ms: list[int] = CLASSES[ci].mro
    if len(ms) > 0:
        k0: int = 1
        while k0 < len(ms):
            if CLASSES[ms[k0]].name == pt:
                return 1
            k0 += 1
        return 0
    k: int = CLASSES[ci].base_cid
    while k >= 0:
        if CLASSES[k].name == pt:
            return 1
        k = CLASSES[k].base_cid
    return 0


def dunder_ok(ci: Cls, mi: int, aty: str) -> int:
    # stage0 dunder_call 的可用性判据：实参恰好 1 个（+self）、返回类型精确
    # bool、形参是具体类时实参必须可赋值（unknown 放行，由用户保证）。
    if len(ci.lk_ptys[mi]) != 2:
        return 0
    if ci.lk_rets[mi] != IR_BOOL:
        return 0
    pt: str = ci.lk_ptys[mi][1]
    # R80：显式联合形参（unknown 值域）不比类，stage0 dunder_call 直接放行；
    # 实参装箱由 emit_dunder_vcall 的 coerce(union → unknown) 负责。
    if pt != "unknown" and ty_union_domain(pt) == 1:
        return 1
    if cls_find(pt) < 0:
        return 1
    if aty == "unknown" or aty == "":
        return 1
    return cls_assignable_ty(pt, aty)


def emit_dunder_vcall(m: IrMod, f: IrFn, ci: Cls, mi: int, recv: int,
                      other: int, aty: str) -> int:
    # stage0 dunder_call 的 -O0 形态：实参按形参类型 coerce 后发 vcall
    # （dunder 不做静态去虚化）。
    av: int = coerce(m, f, other, aty, ci.lk_ptys[mi][1])
    return e_vcall(m, f, ci.lk_slots[mi], ci.lk_rets[mi], [recv, av])


def dunder_eq_step(m: IrMod, f: IrFn, ci: Cls, recv: int, other: int,
                   aty: str, ne: int) -> int:
    # stage0 lower_dunder_eq 的 one()：!= 先试 __ne__，退 __eq__ + un.not。
    # 返回 -1 = 该类没有可用的 dunder。
    if ne == 1:
        mn: int = cls_lk_find(ci, "__ne__")
        if mn >= 0 and dunder_ok(ci, mn, aty) == 1:
            return emit_dunder_vcall(m, f, ci, mn, recv, other, aty)
    me: int = cls_lk_find(ci, "__eq__")
    if me < 0 or dunder_ok(ci, me, aty) == 0:
        return -1
    r: int = emit_dunder_vcall(m, f, ci, me, recv, other, aty)
    if ne == 1:
        return e_un_not(m, f, r)
    return r


def pm_dunder_ok(row: int, ot: str) -> int:
    # 模块类 dunder 的可用性判据（stage0 dunder_call + want_ret=bool）：
    # 普通方法、除 self 外 1 个位置形参、返回类型恰为 bool、实参可赋值。
    if PM_M_KIND[row] != 0:
        return 0
    if len(PM_M_PTYS[row]) != 1:
        return 0
    if PM_M_PTYS[row][0][0:1] == "*":
        return 0
    if PM_M_RET[row] != IR_BOOL:
        return 0
    return dunder_arg_ok(PM_M_PTYS[row][0], ot)


def emit_pm_dunder1(m: IrMod, f: IrFn, ci: int, row: int, recv: int,
                    other: int, aty: str) -> int:
    # 模块类一元实参 dunder 的 vcall（返回 bool，无 RC 登记）。
    pt: str = PM_M_PTYS[row][0]
    if pt != "" and pt != "unknown" and pt != aty:
        other = coerce(m, f, other, aty, pt)
    return e_vcall(m, f, PM_M_SLOT[row], PM_M_RET[row], [recv, other])


def pm_dunder_eq_step(m: IrMod, f: IrFn, ci: int, recv: int, other: int,
                      aty: str, ne: int) -> int:
    # stage0 lower_dunder_eq 的 one()（模块类版）：!= 先试 __ne__，退 __eq__ + not。
    if ne == 1:
        rn: int = pymodcls_method_row(ci, "__ne__")
        if rn >= 0 and pm_dunder_ok(rn, aty) == 1:
            return emit_pm_dunder1(m, f, ci, rn, recv, other, aty)
    re: int = pymodcls_method_row(ci, "__eq__")
    if re < 0 or pm_dunder_ok(re, aty) == 0:
        return -1
    rv: int = emit_pm_dunder1(m, f, ci, re, recv, other, aty)
    if ne == 1:
        return e_un_not(m, f, rv)
    return rv


def dunder_eq_side(m: IrMod, f: IrFn, st: str, ot: str, recv: int,
                   other: int, ne: int) -> int:
    # 一侧的 ==/!= dunder（普通类或模块类）；-1 = 该侧没有可用实现。
    ci: int = cls_find(st)
    if ci >= 0:
        if CLASSES[ci].is_exc == 1:
            return -1
        return dunder_eq_step(m, f, CLASSES[ci], recv, other, ot, ne)
    pci: int = pymodcls_by_ty(st)
    if pci >= 0:
        return pm_dunder_eq_step(m, f, pci, recv, other, ot, ne)
    return -1


def gen_dunder_eq_v(m: IrMod, f: IrFn, lt: str, rt: str, va: int, vb: int,
                    ne: int) -> int:
    # stage0：先左后右（左边类没有可用 __eq__ 时右边的实现仍可接收它）。
    r1: int = dunder_eq_side(m, f, lt, rt, va, vb, ne)
    if r1 >= 0:
        return r1
    return dunder_eq_side(m, f, rt, lt, vb, va, ne)


def gen_dunder_cmp_side(m: IrMod, f: IrFn, env: Env, n: Node, st: str,
                        ot: str, name: str, mirror: int) -> int:
    # 一侧（mirror=0 左正向 / =1 右镜像）的大小比较 dunder。
    ci: int = cls_find(st)
    if ci >= 0 and CLASSES[ci].is_exc == 0:
        mi: int = cls_lk_find(CLASSES[ci], name)
        if mi >= 0 and dunder_ok(CLASSES[ci], mi, ot) == 1:
            va: int = gen_expr(m, f, env, n.kids[0])
            vb: int = gen_expr(m, f, env, n.kids[1])
            if mirror == 1:
                return emit_dunder_vcall(m, f, CLASSES[ci], mi, vb, va, ot)
            return emit_dunder_vcall(m, f, CLASSES[ci], mi, va, vb, ot)
        return -1
    pci: int = pymodcls_by_ty(st)
    if pci >= 0:
        row: int = pymodcls_method_row(pci, name)
        if row >= 0 and pm_dunder_ok(row, ot) == 1:
            va2: int = gen_expr(m, f, env, n.kids[0])
            vb2: int = gen_expr(m, f, env, n.kids[1])
            if mirror == 1:
                return emit_pm_dunder1(m, f, pci, row, vb2, va2, ot)
            return emit_pm_dunder1(m, f, pci, row, va2, vb2, ot)
    return -1


def gen_dunder_cmp(m: IrMod, f: IrFn, env: Env, n: Node, kind: str) -> int:
    # stage0 lower_dunder_cmp：__lt__/__le__/__gt__/__ge__（含右操作数镜像）。
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    lci: int = cls_find(lt)
    rci: int = cls_find(rt)
    if lci < 0 and rci < 0 and pymodcls_by_ty(lt) < 0 and pymodcls_by_ty(rt) < 0:
        return -1
    fwd: str = ""
    rev: str = ""
    if kind == "lt":
        fwd = "__lt__"
        rev = "__gt__"
    elif kind == "le":
        fwd = "__le__"
        rev = "__ge__"
    elif kind == "gt":
        fwd = "__gt__"
        rev = "__lt__"
    else:
        fwd = "__ge__"
        rev = "__le__"
    d1: int = gen_dunder_cmp_side(m, f, env, n, lt, rt, fwd, 0)
    if d1 >= 0:
        return d1
    return gen_dunder_cmp_side(m, f, env, n, rt, lt, rev, 1)


def gen_container_eq_v(m: IrMod, f: IrFn, lt: str, rt: str, va: int, vb: int,
                      ne: int) -> int:
    # stage0 lower_container_eq：两 list/tuple（跨类恒不等）、两 dict、两 set、
    # 两 range。返回 -1 = 该分支不适用（调用方继续按 stage0 顺序往下走）。
    ls: int = ty_is_seq_ty(lt)
    rs: int = ty_is_seq_ty(rt)
    if ls == 1 and rs == 1:
        l_list: int = ty_is_list_ty(lt)
        r_list: int = ty_is_list_ty(rt)
        if l_list != r_list:
            # CPython：list 与 tuple 永不相等；静态类型已确定，给常量。
            c0: int = e_const_bool(m, f, 0)
            if ne == 1:
                return e_un_not(m, f, c0)
            return c0
        ch: str = container_eq_chain(lt, rt)
        if ch == "":
            return -1
        cs: int = e_const_str(m, f, intern_str(m, ch))
        rv: int = e_call_rt(m, f, "pa_list_eq", IR_BOOL, [va, vb, cs])
        if ne == 1:
            return e_un_not(m, f, rv)
        return rv
    if ty_is_dict_ty(lt) == 1 and ty_is_dict_ty(rt) == 1:
        ch2: str = container_eq_chain(lt, rt)
        if ch2 == "":
            return -1
        cs2: int = e_const_str(m, f, intern_str(m, ch2))
        rv2: int = e_call_rt(m, f, "pa_dict_eq", IR_BOOL, [va, vb, cs2])
        if ne == 1:
            return e_un_not(m, f, rv2)
        return rv2
    if ty_is_set_ty(lt) == 1 and ty_is_set_ty(rt) == 1:
        rv3: int = e_call_rt(m, f, "pa_set_eq", IR_BOOL, [va, vb])
        if ne == 1:
            return e_un_not(m, f, rv3)
        return rv3
    if ty_is_range_ty(lt) == 1 and ty_is_range_ty(rt) == 1:
        rv4: int = e_call_rt(m, f, "pa_range_eq", IR_BOOL, [va, vb])
        if ne == 1:
            return e_un_not(m, f, rv4)
        return rv4
    return -1


def opt_str_ty(t: str) -> int:
    # Optional[str]/Optional[bytes]（selfhost 的类型文本 "T | None"）。
    if len(t) > 7 and t[len(t) - 7:len(t)] == " | None":
        b: str = t[0:len(t) - 7]
        if b == IR_STR or b == "bytes":
            return 1
    return 0


def gen_str_cross_eq_v(m: IrMod, f: IrFn, lt: str, rt: str, va: int, vb: int,
                       kind: str, ne: int) -> int:
    # stage0 的 str/bytes 与其它类型 ==/!= 规则（CPython 口径）：
    #   str vs bytes 恒不等；str/bytes vs 非字符串域恒不等；
    #   Optional[str] 与 str 走 pa_str_eq_unknown（NULL/非串安全）。
    l_str: int = 0
    l_bytes: int = 0
    r_str: int = 0
    r_bytes: int = 0
    if lt == IR_STR:
        l_str = 1
    if lt == "bytes":
        l_bytes = 1
    if rt == IR_STR:
        r_str = 1
    if rt == "bytes":
        r_bytes = 1
    if (l_str == 1 and r_bytes == 1) or (l_bytes == 1 and r_str == 1):
        return e_const_bool(m, f, ne)
    l_like: int = 0
    r_like: int = 0
    if l_str == 1 or l_bytes == 1:
        l_like = 1
    if r_str == 1 or r_bytes == 1:
        r_like = 1
    l_opt: int = opt_str_ty(lt)
    r_opt: int = opt_str_ty(rt)
    if l_like == 1 and r_opt == 1:
        rv: int = e_call_rt(m, f, "pa_str_eq_unknown", IR_BOOL, [vb, va])
        if ne == 1:
            return e_un_not(m, f, rv)
        return rv
    if l_opt == 1 and r_like == 1:
        rv2: int = e_call_rt(m, f, "pa_str_eq_unknown", IR_BOOL, [va, vb])
        if ne == 1:
            return e_un_not(m, f, rv2)
        return rv2
    maybe_l: int = 0
    maybe_r: int = 0
    if lt == "" or lt == "unknown" or l_like == 1 or l_opt == 1:
        maybe_l = 1
    if rt == "" or rt == "unknown" or r_like == 1 or r_opt == 1:
        maybe_r = 1
    if (l_like == 1 and maybe_r == 0) or (r_like == 1 and maybe_l == 0):
        return e_const_bool(m, f, ne)
    if l_like == 1 and r_like == 1:
        # 两侧都是同类字符串：落到 stage0 最后的通用 Cmp（后端按 str/bytes
        # 静态类型发 pa_str_eq/pa_bytes_eq）。
        return e_cmp(m, f, kind, va, vb)
    return -1


def gen_eq_ne(m: IrMod, f: IrFn, env: Env, n: Node, kind: str) -> int:
    # stage0 compare_ops lower_cmp_single 的 ==/!= 分派序：
    #   big →（先左后右求值）→ dunder __eq__/__ne__ → 容器逐元素 →
    #   str/bytes 跨类型规则 → unknown 域 → 数值域 → 通用 Cmp。
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    ne: int = 0
    if kind == "ne":
        ne = 1
    if lt == "big" or rt == "big":
        return gen_big_compare(m, f, env, n, kind, lt, rt)
    # R88：datetime / timedelta 的 ==/!=（stage0 compare_ops.cpp 的
    # datetime/timedelta 分支在分派序最前）：三路比较入口 + 与 0 比较。
    # 必须放在两侧求值之前 —— natcls_dt_cmp_gen 自己求值操作数。
    if natcls_dt_ty(lt) == 1 or natcls_dt_ty(rt) == 1 or \
            natcls_td_ty(lt) == 1 or natcls_td_ty(rt) == 1:
        dcv3: int = natcls_dt_cmp_gen(m, f, env, n, kind, lt, rt)
        if dcv3 >= 0:
            return dcv3
    va: int = gen_expr(m, f, env, n.kids[0])
    vb: int = gen_expr(m, f, env, n.kids[1])
    if complex_pair(lt, rt) == 1:
        ca: int = coerce(m, f, va, lt, "complex")
        cb: int = coerce(m, f, vb, rt, "complex")
        same_z: int = e_call_rt(m, f, "pa_complex_eq", IR_BOOL, [ca, cb])
        if kind == "ne":
            return e_un_not(m, f, same_z)
        return same_z
    dv: int = gen_dunder_eq_v(m, f, lt, rt, va, vb, ne)
    if dv >= 0:
        return dv
    cv: int = gen_container_eq_v(m, f, lt, rt, va, vb, ne)
    if cv >= 0:
        return cv
    sv: int = gen_str_cross_eq_v(m, f, lt, rt, va, vb, kind, ne)
    if sv >= 0:
        return sv
    if lt == "unknown" or rt == "unknown":
        cop: int = any_cmp_code(kind)
        c1: int = e_const_int(m, f, cop)
        cdl: int = e_const_int(m, f, any_desc_of(lt))
        cdr: int = e_const_int(m, f, any_desc_of(rt))
        return e_call_rt(m, f, "pa_any_cmp", IR_BOOL, [c1, va, vb, cdl, cdr])
    if is_num_ty(lt) == 1 and is_num_ty(rt) == 1:
        cty: str = IR_INT
        if is_fp_ty_l(lt) == 1 or is_fp_ty_l(rt) == 1:
            cty = IR_FLOAT
        elif is_fixed_wide_ty(lt) == 1 or is_fixed_wide_ty(rt) == 1:
            cty = int_promote_ty(lt, rt)
        a: int = coerce(m, f, va, lt, cty)
        b: int = coerce(m, f, vb, rt, cty)
        return e_cmp(m, f, kind, a, b)
    # stage0 兜底：非数值域（类实例/None/容器链冲突/函数值…）走通用 Cmp，
    # 由后端按操作数静态类型选指令。
    return e_cmp(m, f, kind, va, vb)


def percent_desc_char(t: str) -> str:
    # stage0 lower_percent_format 的元素描述符：u64→'u'；定宽/int→'i'；
    # bool→'b'；float→'f'；str/bytes→'s'；None→'n'；big→'B'；其它→'x'。
    if t == "u64":
        return "u"
    if t == IR_INT or fixed_int_ty(t) == 1:
        return "i"
    if t == IR_BOOL:
        return "b"
    if t == IR_FLOAT:
        return "f"
    if t == IR_STR or t == "bytes":
        return "s"
    if t == IR_NONE:
        return "n"
    if t == "big":
        return "B"
    return "x"


def percent_list_kind(vt: str) -> int:
    # stage0 list_kind_filled(mk_list(vt))：0 非堆 / 1 堆 / 2 mixed·unknown /
    # 4 全 float。
    if vt == "unknown" or vt == "":
        return 2
    if vt == IR_FLOAT:
        return 4
    if is_heap(vt) == 1:
        return 1
    return 0


def percent_retain(m: IrMod, f: IrFn, v: int, vt: str, kind: int) -> None:
    # stage0 retain_elem(v, kind)：0 机器字不 retain；堆值 rc_inc；unknown 域
    # rc_inc_unknown（容器未定型时保守补一份引用）。
    if kind == 0:
        return
    if is_heap(vt) == 1:
        rc_inc(m, f, v)
        return
    if vt == "unknown" or vt == "":
        rc_inc_unknown(m, f, v)


def gen_percent_format(m: IrMod, f: IrFn, env: Env, n: Node, lt: str) -> int:
    # stage0 expr_ops.cpp lower_percent_format：str/bytes 的 % 格式化。
    # 右侧是 tuple → 直接当实参列表（CPython 口径）；否则单值装箱成
    # list[vt]（元素按静态类型 retain）。描述串逐字节复刻 stage0 口径。
    rt: str = expr_type(m, env, n.kids[1])
    # Variadic parameters use a list-backed tuple in the method ABI.
    var_pack: int = 0
    if ty_is_list_ty(rt) == 1 and n.kids[1].head[0:5] == "Name(":
        var_s: int = fn_slot_find(f, head_args(n.kids[1].head))
        for si in f.vararg_slots:
            if si == var_s:
                var_pack = 1
    tuple_args: int = ty_is_tuple_ty(rt)
    argtys: list[str] = []
    if var_pack == 1:
        tuple_args = 1
        argtys.append(list_inner_ty(rt))
    elif tuple_args == 1:
        argtys = tuple_elem_tys(rt)
        # 变长 tuple（tuple[T, ...]）：stage0 的 sub 只保存元素类型一次。
        if tuple_is_variadic(rt) == 1 and len(argtys) > 0:
            argtys = [argtys[0]]
    else:
        argtys.append(rt)
    desc: str = ""
    i: int = 0
    while i < len(argtys):
        desc += percent_desc_char(argtys[i])
        i += 1
    pat: int = gen_expr(m, f, env, n.kids[0])
    args: int = -1
    if tuple_args == 1:
        args = gen_expr(m, f, env, n.kids[1])
    else:
        vt: str = rt
        if vt == "":
            vt = "unknown"
        v: int = gen_expr(m, f, env, n.kids[1])
        kind: int = percent_list_kind(vt)
        percent_retain(m, f, v, vt, kind)
        lty: str = "list[" + vt + "]"
        args = e_list_new(m, f, [v], lty)
        rc_temp_push(m, f, args)
    out_ty: str = IR_STR
    ty: str = expr_type(m, env, n)
    if ty == IR_STR or ty == "bytes":
        out_ty = ty
    dvs: int = e_const_str(m, f, intern_str(m, desc))
    bflag: int = 0
    if lt == "bytes":
        bflag = 1
    bv: int = e_const_int(m, f, bflag)
    r: int = e_call_rt(m, f, "pa_percent_format", out_ty, [pat, args, dvs, bv])
    rc_temp_push_borrowed(m, f, r)
    return r


def fmt_fn_for_ty(t: str) -> str:
    # stage0 str.format 的按类型 Fmt* 分派（最小建模：数值/str/bool）。
    if t == IR_BOOL:
        return "pa_fmt_bool"
    if t == IR_INT or fixed_int_ty(t) == 1:
        return "pa_fmt_i64"
    if t == IR_FLOAT:
        return "pa_fmt_f64"
    if t == IR_STR:
        return "pa_fmt_str"
    return ""


def gen_str_format(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    # stage0 method_str.cpp lower_str_format 的最小建模：格式串必须是编译期
    # 字面量；字段支持 {} 自动编号 / {0} 显式下标 / {name} 关键字 / {{ }} 转义 /
    # 静态说明符 {:spec} / 转换 {!s}/{!r}。逐段 Fmt* → StrConcat，acc 从空串起
    # （与 stage0 的零运行期新代码口径一致）。属性/下标字段与非字面量格式串
    # fail-closed。
    base: Node = fn0.kids[0]
    if base.kind != "LEAF" or base.head[0:9] != "Constant(":
        unsup("str.format() non-literal format string")
    inner: str = const_inner(base.head)
    if len(inner) == 0 or (inner[0] != chr(34) and inner[0] != chr(39)):
        unsup("str.format() non-str literal")
    pat: str = decode_str_inner(inner[1:len(inner) - 1])
    # stage0 的方法调用先求值接收者（str 字面量 → const_str → 字符串池），
    # .format 的接收者虽在编译期消耗掉，池序号仍按「接收者先于实参」登记。
    e_const_str(m, f, intern_str(m, pat))
    # 编译期解析：piece = (字段种类 0 字面量/1 位置/2 关键字, 文本/名字, 下标,
    # 说明符, 转换)。
    p_field: list[int] = []
    p_text: list[str] = []
    p_idx: list[int] = []
    p_spec: list[str] = []
    p_conv: list[str] = []
    buf: str = ""
    auto_idx: int = 0
    used_auto: int = 0
    used_manual: int = 0
    i: int = 0
    while i < len(pat):
        ch: str = pat[i]
        if ch == "{":
            if i + 1 < len(pat) and pat[i + 1] == "{":
                buf += "{"
                i += 2
                continue
            if len(buf) > 0:
                p_field.append(0)
                p_text.append(buf)
                p_idx.append(-1)
                p_spec.append("")
                p_conv.append("")
                buf = ""
            j: int = i + 1
            num: str = ""
            while j < len(pat) and pat[j] >= "0" and pat[j] <= "9":
                num += pat[j]
                j += 1
            kw_nm: str = ""
            if num == "" and j < len(pat):
                # 关键字字段 {name}（stage0 文法：标识符起始的字段名）。
                if ((pat[j] >= "a" and pat[j] <= "z") or
                        (pat[j] >= "A" and pat[j] <= "Z") or pat[j] == "_"):
                    while j < len(pat) and ((pat[j] >= "a" and pat[j] <= "z") or
                            (pat[j] >= "A" and pat[j] <= "Z") or
                            (pat[j] >= "0" and pat[j] <= "9") or pat[j] == "_"):
                        kw_nm += pat[j]
                        j += 1
            conv: str = ""
            if j < len(pat) and pat[j] == "!":
                if j + 1 >= len(pat):
                    unsup("str.format() truncated conversion")
                conv = pat[j + 1]
                if conv != "s" and conv != "r":
                    unsup("str.format() conversion")
                j += 2
            spec: str = ""
            if j < len(pat) and pat[j] == ":":
                j += 1
                while j < len(pat) and pat[j] != "}":
                    if pat[j] == "{":
                        unsup("str.format() nested format spec")
                    spec += pat[j]
                    j += 1
            if j < len(pat) and (pat[j] == "." or pat[j] == "["):
                unsup("str.format() attribute/index field")
            if j >= len(pat) or pat[j] != "}":
                unsup("str.format() unmatched brace")
            if kw_nm != "":
                p_field.append(2)
                p_text.append(kw_nm)
                p_idx.append(-1)
            elif num == "":
                if used_manual == 1:
                    unsup("str.format() auto/manual field mix")
                used_auto = 1
                p_field.append(1)
                p_text.append("")
                p_idx.append(auto_idx)
                auto_idx += 1
            else:
                if used_auto == 1:
                    unsup("str.format() auto/manual field mix")
                used_manual = 1
                idx: int = 0
                k: int = 0
                while k < len(num):
                    idx = idx * 10 + (ord(num[k]) - 48)
                    k += 1
                p_field.append(1)
                p_text.append("")
                p_idx.append(idx)
            p_spec.append(spec)
            p_conv.append(conv)
            i = j + 1
            continue
        if ch == "}":
            if i + 1 < len(pat) and pat[i + 1] == "}":
                buf += "}"
                i += 2
                continue
            unsup("str.format() single closing brace")
        buf += ch
        i += 1
    if len(buf) > 0:
        p_field.append(0)
        p_text.append(buf)
        p_idx.append(-1)
        p_spec.append("")
        p_conv.append("")
    # 位置实参先行求值，再按源码顺序求值关键字实参（stage0 口径）。
    args: list[Node] = maybe_grp(n, "args:")
    argt: list[str] = []
    argv: list[int] = []
    ia: int = 0
    while ia < len(args):
        argt.append(expr_type(m, env, args[ia]))
        argv.append(gen_expr(m, f, env, args[ia]))
        ia += 1
    kw_names: list[str] = []
    kw_tys: list[str] = []
    kw_vals: list[int] = []
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl[0:8] == "keyword " and gl != "args:":
            if len(n.groups[ig].kids) != 1:
                unsup("str.format() keyword shape")
            kw_names.append(gl[8:len(gl) - 1])
            kw_tys.append(expr_type(m, env, n.groups[ig].kids[0]))
            kw_vals.append(gen_expr(m, f, env, n.groups[ig].kids[0]))
        ig += 1
    acc: int = e_const_str(m, f, intern_str(m, ""))
    ip: int = 0
    while ip < len(p_field):
        s: int = -1
        if p_field[ip] == 0:
            s = e_const_str(m, f, intern_str(m, p_text[ip]))
        else:
            t: str = ""
            v: int = -1
            if p_field[ip] == 2:
                kwi: int = -1
                j2: int = 0
                while j2 < len(kw_names):
                    if kw_names[j2] == p_text[ip]:
                        kwi = j2
                    j2 += 1
                if kwi < 0:
                    unsup("str.format() keyword field not found: " + p_text[ip])
                t = kw_tys[kwi]
                v = kw_vals[kwi]
            else:
                idx2: int = p_idx[ip]
                if idx2 < 0 or idx2 >= len(argv):
                    unsup("str.format() field index out of range")
                t = argt[idx2]
                v = argv[idx2]
            conv2: str = p_conv[ip]
            eci_f: int = enum_cls_inst_of_ty(t)
            if eci_f >= 0:
                # R88：枚举成员的格式化（stage0 str.format 的 convert_to 类分支）：
                # 无转换 -> str（`ClassName.member`）；!r -> repr（`<ClassName.member: value>`）。
                if conv2 == "r":
                    rs0: int = enum_repr_of(m, f, CLASSES[eci_f], v)
                else:
                    rs0 = enum_str_of(m, f, CLASSES[eci_f], v)
                spec_e: int = e_const_str(m, f, intern_str(m, p_spec[ip]))
                s = e_call_rt(m, f, "pa_fmt_str", IR_STR, [rs0, spec_e])
                rc_temp_push_borrowed(m, f, s)
                nv: int = e_call_rt(m, f, "pa_str_concat", IR_STR, [acc, s])
                rc_temp_push_borrowed(m, f, nv)
                acc = nv
                ip += 1
                continue
            if conv2 == "r":
                # 数值的 repr 与 str 输出相同：stage0 对数值把 conv 清掉、
                # 落回常规 Fmt* 路径；其余（容器/类/None）不建模。
                fnr: str = fmt_fn_for_ty(t)
                if t == IR_STR:
                    rv: int = e_call_rt(m, f, "pa_repr_str", IR_STR, [v])
                    rc_temp_push_borrowed(m, f, rv)
                    spec0: int = e_const_str(m, f, intern_str(m, p_spec[ip]))
                    s = e_call_rt(m, f, "pa_fmt_str", IR_STR, [rv, spec0])
                    rc_temp_push_borrowed(m, f, s)
                elif fnr != "":
                    spec3: int = e_const_str(m, f, intern_str(m, p_spec[ip]))
                    s = e_call_rt(m, f, fnr, IR_STR, [v, spec3])
                    rc_temp_push_borrowed(m, f, s)
                else:
                    unsup("str.format() !r conversion of " + t)
            else:
                fn: str = fmt_fn_for_ty(t)
                if fn != "":
                    spec1: int = e_const_str(m, f, intern_str(m, p_spec[ip]))
                    s = e_call_rt(m, f, fn, IR_STR, [v, spec1])
                    rc_temp_push_borrowed(m, f, s)
                else:
                    # stage0 默认分支：convert_to(v, t, str) 先按源类型产新串
                    # （def_heap：push_temp + fresh），再 push_temp 一次（分支内），
                    # 最后按 FmtStr 处理 spec。None→"None"，unknown→pa_str_any。
                    cs: int = -1
                    if t == IR_NONE:
                        cs = fn_def(m, f, IR_STR, "convert " + vs(v))
                        rc_temp_push(m, f, cs)
                    elif t == "unknown" or t == "":
                        cs = e_call_rt(m, f, "pa_str_any", IR_STR, [v])
                        rc_temp_push(m, f, cs)
                    else:
                        unsup("str.format() field of " + t)
                    rc_temp_push_borrowed(m, f, cs)
                    spec2: int = e_const_str(m, f, intern_str(m, p_spec[ip]))
                    s = e_call_rt(m, f, "pa_fmt_str", IR_STR, [cs, spec2])
                    rc_temp_push_borrowed(m, f, s)
        nv: int = e_call_rt(m, f, "pa_str_concat", IR_STR, [acc, s])
        rc_temp_push_borrowed(m, f, nv)
        acc = nv
        ip += 1
    return acc
