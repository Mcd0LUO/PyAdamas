# int.from_bytes / int.to_bytes lowering (signed, byteorder, length defaults and keywords).


def from_bytes_order_text(on: Node) -> str:
    order: str = ""
    if on.kind == "LEAF" and on.head[0:9] == "Constant(":
        inner: str = const_inner(on.head)
        if len(inner) > 1 and (inner[0] == chr(34) or inner[0] == chr(39)):
            order = decode_str_inner(inner[1:len(inner) - 1])
    elif is_name_expr(on):
        order = head_args(on.head)
    return order


def gen_int_from_bytes(m: IrMod, f: IrFn, env: Env, n: Node, args: list[Node]) -> int:
    if len(args) < 1 or len(args) > 2:
        unsup("int.from_bytes argument count")
    has_order: int = 1 if len(args) == 2 else 0
    order_n: Node = args[1] if len(args) == 2 else args[0]
    has_signed: int = 0
    signed_n: Node = args[0]
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab.startswith("keyword "):
            if lab == "keyword **:" or len(n.groups[ig].kids) != 1:
                unsup("int.from_bytes keyword shape")
            kn: Node = n.groups[ig].kids[0]
            if lab == "keyword byteorder:":
                if has_order != 0:
                    unsup("int.from_bytes multiple values for keyword argument 'byteorder'")
                has_order = 1
                order_n = kn
            elif lab == "keyword signed:":
                if has_signed != 0:
                    unsup("int.from_bytes multiple values for keyword argument 'signed'")
                has_signed = 1
                signed_n = kn
            else:
                unsup("int.from_bytes unexpected keyword argument '" + lab[8:len(lab) - 1] + "'")
        ig += 1
    bv: int = gen_expr(m, f, env, args[0])
    little: int = e_const_int(m, f, 0)
    if has_order != 0:
        order: str = from_bytes_order_text(order_n)
        if order != "big" and order != "little":
            unsup("int.from_bytes byteorder")
        if order == "little":
            little = e_const_int(m, f, 1)
        elif has_signed == 0:
            little = e_const_int(m, f, 0)
    if has_signed == 0:
        return e_call_rt(m, f, "pa_int_from_bytes", IR_INT, [bv, little])
    sty: str = expr_type(m, env, signed_n)
    sv: int = gen_expr(m, f, env, signed_n)
    sv = coerce(m, f, sv, sty, IR_INT)
    return e_call_rt(m, f, "pa_int_from_bytes_signed", IR_INT, [bv, little, sv])


def to_bytes_order(n: Node) -> str:
    if n.kind != "LEAF":
        unsup("to_bytes() byteorder must be a literal 'big' or 'little'")
    h: str = n.head
    if h.startswith("Constant("):
        return str_const_value(n)
    if h.startswith("Name("):
        return head_args(h)
    unsup("to_bytes() byteorder must be a literal 'big' or 'little'")
    return ""


def gen_int_to_bytes(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, args: list[Node]) -> int:
    if len(args) > 2:
        unsup("to_bytes() argument count")
    has_len: int = 1 if len(args) >= 1 else 0
    len_n: Node = args[0] if len(args) >= 1 else n
    has_order: int = 1 if len(args) == 2 else 0
    order_n: Node = args[1] if len(args) == 2 else n
    has_signed: int = 0
    signed_n: Node = n
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab.startswith("keyword "):
            if lab == "keyword **:" or len(n.groups[ig].kids) != 1:
                unsup("to_bytes() keyword shape")
            kn: Node = n.groups[ig].kids[0]
            if lab == "keyword length:":
                if has_len != 0:
                    unsup("to_bytes() multiple values for argument 'length'")
                has_len = 1
                len_n = kn
            elif lab == "keyword byteorder:":
                if has_order != 0:
                    unsup("to_bytes() multiple values for argument 'byteorder'")
                has_order = 1
                order_n = kn
            elif lab == "keyword signed:":
                if has_signed != 0:
                    unsup("to_bytes() multiple values for argument 'signed'")
                has_signed = 1
                signed_n = kn
            else:
                unsup("to_bytes() unexpected keyword argument '" + lab[8:len(lab) - 1] + "'")
        ig += 1
    lv: int = e_const_int(m, f, 0)
    if has_order != 0:
        od: str = to_bytes_order(order_n)
        if od not in ("big", "little"):
            unsup("to_bytes() byteorder must be a literal 'big' or 'little'")
        lvs: int = 0
        if od == "little":
            lvs = 1
        lv = e_const_int(m, f, lvs)
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    # CPython evaluates receiver, then positional arguments, then keywords in
    # source order; byteorder is literal-only and has no side effects.
    nv: int = e_const_int(m, f, 1)
    if len(args) >= 1:
        nty: str = expr_type(m, env, args[0])
        nv = gen_expr(m, f, env, args[0])
        nv = coerce(m, f, nv, nty, IR_INT)
    sv: int = e_const_int(m, f, 0)
    ig = 0
    while ig < len(n.groups):
        glab: str = n.groups[ig].label
        if glab == "keyword length:":
            lkw: Node = n.groups[ig].kids[0]
            lty: str = expr_type(m, env, lkw)
            nv = gen_expr(m, f, env, lkw)
            nv = coerce(m, f, nv, lty, IR_INT)
        elif glab == "keyword signed:":
            skw: Node = n.groups[ig].kids[0]
            sty2: str = expr_type(m, env, skw)
            sv = gen_expr(m, f, env, skw)
            sv = coerce(m, f, sv, sty2, IR_INT)
        ig += 1
    return e_call_rt(m, f, "pa_int_to_bytes", "bytes", [recv, nv, lv, sv])
