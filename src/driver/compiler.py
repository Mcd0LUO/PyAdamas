# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def legacy_gen_open(self: Native, ctx: Ctx, args: list[Node], kws: list[str], kwv: list[Node]) -> str:
    # open(path[, mode][, encoding=...][, newline=...][, errors=...]):
    # Only utf-8 encoding and strict errors are supported; newline maps to runtime enum 0..4.
    if len(args) < 1 or len(args) > 2:
        unsup("open() takes 1..2 positional arguments")
    pt: str = self.gen_expr(ctx, args[0])
    if pt != "str":
        unsup("open() path must be str, got " + pt)
    tp: int = self.temp_open(ctx)
    self.emit(ctx, "\tmovq %rax, " + self.slot_off(tp))
    tm: int = self.temp_open(ctx)
    if len(args) == 2:
        if not (args[1].kind == "LEAF" and args[1].head[0:9] == "Constant("):
            unsup("open() mode must be a string literal (text mode is checked statically)")
        mtxt: str = str_const_value(args[1])
        if mtxt.find("b") >= 0:
            unsup("open() binary mode ('b') is not modeled (bytes type unsupported)")
        mt: str = self.gen_expr(ctx, args[1])
        if mt != "str":
            unsup("open() mode must be str, got " + mt)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(tm))
    else:
        ci: int = self.add_cstr("r")
        self.emit(ctx, "\tleaq .LpaC" + str(ci) + "(%rip), %rdi")
        self.emit(ctx, "\tcall pa_str_from_cstr")
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(tm))
    nl: int = 0
    i: int = 0
    while i < len(kws):
        kn: str = kws[i]
        kv: Node = kwv[i]
        if kn == "encoding":
            if not (kv.kind == "LEAF" and kv.head[0:9] == "Constant("):
                unsup("open() encoding must be a literal")
            ev: str = str_const_value(kv)
            if ev != "utf-8" and ev != "UTF-8":
                unsup("open() encoding " + ev + " (only utf-8)")
        elif kn == "newline":
            if kv.kind == "LEAF" and kv.head == "Constant(None)":
                nl = 0
            elif kv.kind == "LEAF" and kv.head[0:9] == "Constant(":
                nv: str = str_const_value(kv)
                if nv == "":
                    nl = 1
                elif nv == "\n":
                    nl = 2
                elif nv == "\r":
                    nl = 3
                elif nv == "\r\n":
                    nl = 4
                else:
                    unsup("open() newline must be None/''/'\\n'/'\\r'/'\\r\\n'")
            else:
                unsup("open() newline must be a literal")
        elif kn == "errors":
            if not (kv.kind == "LEAF" and kv.head[0:9] == "Constant("):
                unsup("open() errors must be a literal")
            er: str = str_const_value(kv)
            if er != "strict":
                unsup("open() errors " + er + " (only strict)")
        else:
            unsup("open() keyword " + kn)
        i += 1
    self.emit(ctx, "\tmovq " + self.slot_off(tp) + ", %rdi")
    self.emit(ctx, "\tmovq $-1, %rsi")
    self.emit(ctx, "\tmovq " + self.slot_off(tm) + ", %rdx")
    self.emit(ctx, "\tmovq $-1, %rcx")
    self.emit(ctx, "\tmovq $" + str(nl) + ", %r8")
    self.emit(ctx, "\tmovq $1, %r9")
    self.emit(ctx, "\tcall pa_file_open")
    self.temp_close(ctx)
    self.temp_close(ctx)
    return "file"

def legacy_gen_user_call(self: Native, ctx: Ctx, fname: str, args: list[Node]) -> str:
    sig: FnSig = self.sigs[fname]
    if len(args) != len(sig.ptypes):
        unsup("wrong argument count for " + fname)
    base: int = ctx.nslots + ctx.cur
    i: int = 0
    while i < len(args):
        want: str = sig.ptypes[i]
        got: str = "none"
        if want == "bool":
            got = self.gen_bool_value(ctx, args[i])
        else:
            got = self.gen_expr(ctx, args[i])
        t: int = self.temp_open(ctx)
        if want == "float":
            if got == "int":
                self.emit(ctx, "\tcvtsi2sdq %rax, %xmm0")
            elif got != "float":
                unsup("argument " + str(i) + " of " + fname + ": " + got + " -> float")
            self.emit(ctx, "\tmovsd %xmm0, " + self.slot_off(t))
        else:
            if got != want and not (want == "bool" and got == "int") and not (want == "int" and got == "bool"):
                unsup("argument " + str(i) + " of " + fname + ": " + got + " -> " + want)
            self.emit(ctx, "\tmovq %rax, " + self.slot_off(t))
        i += 1
    ireg: int = 0
    freg: int = 0
    j: int = 0
    while j < len(args):
        want2: str = sig.ptypes[j]
        if want2 == "float":
            if freg >= 8:
                unsup("more than 8 float args")
            self.emit(ctx, "\tmovsd " + self.slot_off(base + j) + ", " + FREGS[freg])
            freg += 1
        else:
            if ireg >= 6:
                unsup("more than 6 integer args")
            self.emit(ctx, "\tmovq " + self.slot_off(base + j) + ", " + AREGS[ireg])
            ireg += 1
        j += 1
    self.emit(ctx, "\tcall " + self.fnsyms[fname])
    k: int = 0
    while k < len(args):
        self.temp_close(ctx)
        k += 1
    return sig.ret

def legacy_gen_print(self: Native, ctx: Ctx, args: list[Node]) -> None:
    if len(args) == 0:
        self.emit(ctx, "\tmovl $10, %edi")
        self.emit(ctx, "\tcall putchar@PLT")
        return
    # The first write must not precede evaluation of any argument.
    types: list[str] = []
    base: int = ctx.nslots + ctx.cur
    for arg in args:
        if is_bool_expr(arg):
            self.gen_bool_value(ctx, arg)
            types.append("bool")
        else:
            types.append(self.gen_expr(ctx, arg))
        slot: int = self.temp_open(ctx)
        if types[len(types)-1] == "float":
            self.emit(ctx, "\tmovsd %xmm0, " + self.slot_off(slot))
        else:
            self.emit(ctx, "\tmovq %rax, " + self.slot_off(slot))
    i: int = 0
    while i < len(args):
        if i > 0:
            self.emit(ctx, "\tmovl $32, %edi")
            self.emit(ctx, "\tcall putchar@PLT")
        a: Node = args[i]
        t: str = types[i]
        if t == "float":
            self.emit(ctx, "\tmovsd " + self.slot_off(base+i) + ", %xmm0")
        else:
            self.emit(ctx, "\tmovq " + self.slot_off(base+i) + ", %rax")
        if t == "int":
            self.emit(ctx, "\tmovq %rax, %rsi")
            self.emit(ctx, "\tleaq .Lpafmt_i(%rip), %rdi")
            self.emit(ctx, "\txorl %eax, %eax")
            self.emit(ctx, "\tcall printf@PLT")
        elif t == "float":
            self.emit(ctx, "\tcall pa_print_f64")
        elif t == "bool":
            # Format bool method results (e.g. s.isdigit()) as True/False.
            lb_f: str = self.new_label()
            lb_d: str = self.new_label()
            self.emit(ctx, "\ttestq %rax, %rax")
            self.emit(ctx, "\tje " + lb_f)
            self.emit(ctx, "\tleaq .LpaTrue(%rip), %rsi")
            self.emit(ctx, "\tleaq .Lpafmt_s(%rip), %rdi")
            self.emit(ctx, "\txorl %eax, %eax")
            self.emit(ctx, "\tcall printf@PLT")
            self.emit(ctx, "\tjmp " + lb_d)
            self.emit(ctx, lb_f + ":")
            self.emit(ctx, "\tleaq .LpaFalse(%rip), %rsi")
            self.emit(ctx, "\tleaq .Lpafmt_s(%rip), %rdi")
            self.emit(ctx, "\txorl %eax, %eax")
            self.emit(ctx, "\tcall printf@PLT")
            self.emit(ctx, lb_d + ":")
        elif t == "str":
            if a.kind == "LEAF" and a.head[0:9] == "Constant(":
                # Fast path for string literals via printf("%s").
                txt: str = str_const_value(a)
                ci: int = self.add_cstr(txt)
                self.emit(ctx, "\tleaq .LpaC" + str(ci) + "(%rip), %rsi")
                self.emit(ctx, "\tleaq .Lpafmt_s(%rip), %rdi")
                self.emit(ctx, "\txorl %eax, %eax")
                self.emit(ctx, "\tcall printf@PLT")
            else:
                self.emit(ctx, "\tmovq %rax, %rdi")
                self.emit(ctx, "\tcall pa_print_str")
        else:
            unsup("print(" + t + ")")
        i += 1
    for saved in args:
        self.temp_close(ctx)
    self.emit(ctx, "\tmovl $10, %edi")
    self.emit(ctx, "\tcall putchar@PLT")

def legacy_gen_cond(self: Native, ctx: Ctx, n: Node, tl: str, fl: str) -> None:
    if n.kind == "BIN":
        hd: str = n.head
        op: str = head_args(hd)
        if hd[0:7] == "BoolOp(":
            i: int = 0
            while i < len(n.kids) - 1:
                mid: str = self.new_label()
                if op == "and":
                    legacy_gen_cond(self, ctx, n.kids[i], mid, fl)
                elif op == "or":
                    legacy_gen_cond(self, ctx, n.kids[i], tl, mid)
                else:
                    unsup("boolop " + op)
                self.emit(ctx, mid + ":")
                i += 1
            legacy_gen_cond(self, ctx, n.kids[len(n.kids) - 1], tl, fl)
            return
        if hd[0:8] == "UnaryOp(" and op == "not":
            legacy_gen_cond(self, ctx, n.kids[0], fl, tl)
            return
    if n.kind == "CMP":
        self.gen_compare_branch(ctx, n, tl, fl)
        return
    t: str = self.gen_expr(ctx, n)
    if t == "float":
        self.emit(ctx, "\txorpd %xmm1, %xmm1")
        self.emit(ctx, "\tucomisd %xmm1, %xmm0")
        if tl != "":
            self.emit(ctx, "\tjp " + tl)
            self.emit(ctx, "\tjne " + tl)
            if fl != "":
                self.emit(ctx, "\tjmp " + fl)
        else:
            lskip: str = self.new_label()
            self.emit(ctx, "\tjp " + lskip)
            self.emit(ctx, "\tjne " + lskip)
            self.emit(ctx, "\tjmp " + fl)
            self.emit(ctx, lskip + ":")
        return
    if t == "str" or t == "list[int]":
        self.emit(ctx, "\tmovq (%rax), %rax")
    elif t != "int" and t != "bool":
        unsup("condition of type " + t)
    self.emit(ctx, "\ttestq %rax, %rax")
    if tl != "":
        self.emit(ctx, "\tjne " + tl)
        if fl != "":
            self.emit(ctx, "\tjmp " + fl)
    else:
        self.emit(ctx, "\tje " + fl)

def legacy_gen_stmts(self: Native, ctx: Ctx, stmts: list[Node]) -> None:
    for st in stmts:
        legacy_gen_stmt(self, ctx, st)

def legacy_store_target(self: Native, ctx: Ctx, tg: list[Node], node: Node) -> None:
    if len(tg) != 1:
        unsup("multiple assignment targets")
    if tg[0].kind == "BIN" and tg[0].head == "Subscript":
        legacy_store_subscript(self, ctx, tg[0], node)
        return
    if tg[0].kind != "LEAF" or tg[0].head[0:5] != "Name(":
        unsup("assignment target")
    nm: str = name_of(tg[0])
    idx: int = self.local_slot(ctx, nm)
    if nm in ctx.types and (ctx.types[nm] == "list[int]" or ctx.types[nm] == "list[str]") and self.is_empty_list_lit(node):
        # Rebuild `xs = []` with the variable's declared element type instead of defaulting to int.
        self.gen_empty_list_typed(ctx, ctx.types[nm])
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(idx))
        return
    t: str = "none"
    if node.kind == "BIN" and node.head[0:7] == "BoolOp(":
        t = self.gen_bool_value(ctx, node)
    else:
        t = self.gen_expr(ctx, node)
    if nm in ctx.types:
        legacy_coerce_store(self, ctx, ctx.types[nm], t, idx)
        return
    if t == "int" or t == "float" or t == "str" or t == "bool" or t == "list[int]" or t == "list[str]" or t == "file":
        ctx.types[nm] = t
        if t == "float":
            self.emit(ctx, "\tmovsd %xmm0, " + self.slot_off(idx))
        else:
            self.emit(ctx, "\tmovq %rax, " + self.slot_off(idx))
        return
    unsup("cannot infer type of " + nm + " from " + t)

def legacy_coerce_store(self: Native, ctx: Ctx, want: str, got: str, idx: int) -> None:
    if want == "float":
        if got == "int":
            self.emit(ctx, "\tcvtsi2sdq %rax, %xmm0")
        elif got != "float":
            unsup("assign " + got + " to float variable")
        self.emit(ctx, "\tmovsd %xmm0, " + self.slot_off(idx))
        return
    if want == "bool" and got == "int":
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(idx))
        return
    if got != want:
        unsup("assign " + got + " to " + want + " variable")
    self.emit(ctx, "\tmovq %rax, " + self.slot_off(idx))

def legacy_store_subscript(self: Native, ctx: Ctx, sub: Node, node: Node) -> None:
    if len(sub.kids) != 2:
        unsup("subscript assignment form")
    bt: str = self.gen_expr(ctx, sub.kids[0])
    if bt != "list[int]" and bt != "list[str]":
        unsup("subscript assignment on " + bt)
    tb: int = self.temp_open(ctx)
    self.emit(ctx, "\tmovq %rax, " + self.slot_off(tb))
    it: str = self.gen_expr(ctx, sub.kids[1])
    if it != "int":
        unsup("list index must be int")
    ti: int = self.temp_open(ctx)
    self.emit(ctx, "\tmovq %rax, " + self.slot_off(ti))
    vt: str = self.gen_expr(ctx, node)
    want: str = "int"
    hk: int = 0
    if bt == "list[str]":
        want = "str"
        hk = 1
    if vt != want:
        unsup("list element must be " + want + ", got " + vt)
    self.emit(ctx, "\tmovq " + self.slot_off(tb) + ", %rdi")
    self.emit(ctx, "\tmovq " + self.slot_off(ti) + ", %rsi")
    self.emit(ctx, "\tmovq %rax, %rdx")
    self.emit(ctx, "\tmovq $" + str(hk) + ", %rcx")
    self.emit(ctx, "\tcall pa_list_set")
    self.temp_close(ctx)
    self.temp_close(ctx)

def legacy_gen_augassign(self: Native, ctx: Ctx, n: Node) -> None:
    op_full: str = head_args(n.head)
    aop: str = op_full[0:len(op_full) - 1]
    tg: list[Node] = grp(n, "target:")
    val: Node = grp(n, "value:")[0]
    if len(tg) == 1 and tg[0].kind == "BIN" and tg[0].head == "Subscript":
        legacy_gen_aug_subscript(self, ctx, aop, tg[0], val)
        return
    if len(tg) != 1 or tg[0].kind != "LEAF" or tg[0].head[0:5] != "Name(":
        unsup("augassign target")
    nm: str = name_of(tg[0])
    idx: int = self.local_slot(ctx, nm)
    want: str = self.var_type(ctx, nm)
    if want == "int":
        if aop == "/":
            unsup("int /= (would produce float)")
        t: int = self.temp_open(ctx)
        self.emit(ctx, "\tmovq " + self.slot_off(idx) + ", %rax")
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(t))
        gt: str = self.gen_expr(ctx, val)
        if gt != "int":
            unsup("augassign int with " + gt)
        self.apply_binop(ctx, aop, t)
        self.temp_close(ctx)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(idx))
        return
    if want == "float":
        if aop != "+" and aop != "-" and aop != "*" and aop != "/":
            unsup("float augassign " + aop)
        gt2: str = self.gen_expr(ctx, val)
        if gt2 == "int":
            self.emit(ctx, "\tcvtsi2sdq %rax, %xmm0")
        elif gt2 != "float":
            unsup("float augassign with " + gt2)
        t2: int = self.temp_open(ctx)
        self.emit(ctx, "\tmovsd %xmm0, " + self.slot_off(t2))
        self.emit(ctx, "\tmovsd " + self.slot_off(idx) + ", %xmm1")
        if aop == "+":
            self.emit(ctx, "\taddsd " + self.slot_off(t2) + ", %xmm1")
        elif aop == "-":
            self.emit(ctx, "\tsubsd " + self.slot_off(t2) + ", %xmm1")
        elif aop == "*":
            self.emit(ctx, "\tmulsd " + self.slot_off(t2) + ", %xmm1")
        else:
            self.emit(ctx, "\tdivsd " + self.slot_off(t2) + ", %xmm1")
        self.emit(ctx, "\tmovsd %xmm1, " + self.slot_off(idx))
        self.temp_close(ctx)
        return
    if want == "str":
        if aop != "+":
            unsup("str augassign " + aop)
        self.emit(ctx, "\tmovq " + self.slot_off(idx) + ", %rax")
        t3: int = self.temp_open(ctx)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(t3))
        gt3: str = self.gen_expr(ctx, val)
        if gt3 != "str":
            unsup("str += " + gt3)
        self.emit(ctx, "\tmovq " + self.slot_off(t3) + ", %rdi")
        self.emit(ctx, "\tmovq %rax, %rsi")
        self.emit(ctx, "\tcall pa_str_concat")
        self.temp_close(ctx)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(idx))
        return
    if want == "list[int]":
        if aop != "+":
            unsup("list augassign " + aop)
        legacy_gen_list_iadd(self, ctx, idx, val)
        return
    unsup("augassign on " + want)

def legacy_gen_aug_subscript(self: Native, ctx: Ctx, aop: str, sub: Node, val: Node) -> None:
    if aop != "+" and aop != "-" and aop != "*" and aop != "//" and aop != "%":
        unsup("list element augassign " + aop)
    bt: str = self.gen_expr(ctx, sub.kids[0])
    if bt != "list[int]":
        unsup("subscript augassign on " + bt)
    tb: int = self.temp_open(ctx)
    self.emit(ctx, "\tmovq %rax, " + self.slot_off(tb))
    it: str = self.gen_expr(ctx, sub.kids[1])
    if it != "int":
        unsup("list index must be int")
    ti: int = self.temp_open(ctx)
    self.emit(ctx, "\tmovq %rax, " + self.slot_off(ti))
    self.emit(ctx, "\tmovq " + self.slot_off(tb) + ", %rdi")
    self.emit(ctx, "\tmovq " + self.slot_off(ti) + ", %rsi")
    self.emit(ctx, "\tcall pa_list_get")
    tv: int = self.temp_open(ctx)
    self.emit(ctx, "\tmovq %rax, " + self.slot_off(tv))
    gt: str = self.gen_expr(ctx, val)
    if gt != "int":
        unsup("list element augassign with " + gt)
    self.apply_binop(ctx, aop, tv)
    self.emit(ctx, "\tmovq " + self.slot_off(tb) + ", %rdi")
    self.emit(ctx, "\tmovq " + self.slot_off(ti) + ", %rsi")
    self.emit(ctx, "\tmovq %rax, %rdx")
    self.emit(ctx, "\txorl %ecx, %ecx")
    self.emit(ctx, "\tcall pa_list_set")
    self.temp_close(ctx)
    self.temp_close(ctx)
    self.temp_close(ctx)

def legacy_gen_list_iadd(self: Native, ctx: Ctx, idx: int, val: Node) -> None:
    # xs += rhs: append literal elements directly; otherwise snapshot length and index-loop.
    if val.kind == "SEQ" and val.head == "List":
        i: int = 0
        while i < len(val.kids):
            gt: str = self.gen_expr(ctx, val.kids[i])
            if gt != "int":
                unsup("list += element type " + gt)
            self.emit(ctx, "\tmovq " + self.slot_off(idx) + ", %rdi")
            self.emit(ctx, "\tmovq %rax, %rsi")
            self.emit(ctx, "\txorl %edx, %edx")
            self.emit(ctx, "\tcall pa_list_append")
            i += 1
        return
    rt: str = self.gen_expr(ctx, val)
    if rt != "list[int]":
        unsup("list += " + rt)
    tr: int = self.temp_open(ctx)
    self.emit(ctx, "\tmovq %rax, " + self.slot_off(tr))
    tn: int = self.temp_open(ctx)
    self.emit(ctx, "\tmovq (%rax), %rcx")
    self.emit(ctx, "\tmovq %rcx, " + self.slot_off(tn))
    ti: int = self.temp_open(ctx)
    self.emit(ctx, "\tmovq $0, %rcx")
    self.emit(ctx, "\tmovq %rcx, " + self.slot_off(ti))
    ltop: str = self.new_label()
    lend: str = self.new_label()
    self.emit(ctx, ltop + ":")
    self.emit(ctx, "\tmovq " + self.slot_off(ti) + ", %rcx")
    self.emit(ctx, "\tcmpq " + self.slot_off(tn) + ", %rcx")
    self.emit(ctx, "\tjge " + lend)
    self.emit(ctx, "\tmovq " + self.slot_off(tr) + ", %rdi")
    self.emit(ctx, "\tmovq %rcx, %rsi")
    self.emit(ctx, "\tcall pa_list_get")
    self.emit(ctx, "\tmovq " + self.slot_off(idx) + ", %rdi")
    self.emit(ctx, "\tmovq %rax, %rsi")
    self.emit(ctx, "\txorl %edx, %edx")
    self.emit(ctx, "\tcall pa_list_append")
    self.emit(ctx, "\tmovq " + self.slot_off(ti) + ", %rcx")
    self.emit(ctx, "\taddq $1, %rcx")
    self.emit(ctx, "\tmovq %rcx, " + self.slot_off(ti))
    self.emit(ctx, "\tjmp " + ltop)
    self.emit(ctx, lend + ":")
    self.temp_close(ctx)
    self.temp_close(ctx)
    self.temp_close(ctx)

def legacy_gen_stmt(self: Native, ctx: Ctx, n: Node) -> None:
    if n.kind == "LABELED":
        hd: str = n.head
        if hd == "AnnAssign":
            ann: list[Node] = grp(n, "annotation:")
            want: str = ann_type(ann[0])
            tg: list[Node] = grp(n, "target:")
            if len(tg) != 1 or tg[0].kind != "LEAF" or tg[0].head[0:5] != "Name(":
                unsup("annotated assignment target")
            nm: str = name_of(tg[0])
            idx: int = self.local_slot(ctx, nm)
            v0: Node = grp(n, "value:")[0]
            if (want == "list[int]" or want == "list[str]") and self.is_empty_list_lit(v0):
                if nm in ctx.types:
                    if ctx.types[nm] != want:
                        unsup("conflicting annotation for " + nm)
                else:
                    ctx.types[nm] = want
                self.gen_empty_list_typed(ctx, want)
                self.emit(ctx, "\tmovq %rax, " + self.slot_off(idx))
                return
            got: str = "none"
            if want == "bool" and v0.kind == "BIN" and v0.head[0:7] == "BoolOp(":
                got = self.gen_bool_value(ctx, v0)
            else:
                got = self.gen_expr(ctx, v0)
            if nm in ctx.types:
                if ctx.types[nm] != want:
                    unsup("conflicting annotation for " + nm)
            else:
                ctx.types[nm] = want
            legacy_coerce_store(self, ctx, want, got, idx)
            return
        if hd == "Assign":
            legacy_store_target(self, ctx, grp(n, "target:"), grp(n, "value:")[0])
            return
        if hd[0:10] == "AugAssign(":
            legacy_gen_augassign(self, ctx, n)
            return
        unsup("labeled stmt " + hd)
        return
    if n.kind == "IF":
        legacy_gen_if(self, ctx, n)
        return
    if n.kind == "WHILE":
        legacy_gen_while(self, ctx, n)
        return
    if n.kind == "FOR":
        legacy_gen_for(self, ctx, n)
        return
    if n.kind == "BIN":
        hd2: str = n.head
        if hd2 == "ExprStmt":
            self.gen_expr(ctx, n.kids[0])
            return
        if hd2 == "Return":
            legacy_gen_return(self, ctx, n)
            return
        unsup("statement " + hd2)
        return
    if n.kind == "LEAF":
        if n.head == "Pass":
            return
        if n.head == "Import sys":
            # `import sys` only exposes runtime globals (sys.argv/exit/stderr); other imports fail closed.
            return
        if n.head[0:7] == "Import ":
            unsup("import " + n.head[7:])
        if n.head[0:11] == "ImportFrom(":
            unsup("from-import")
        if n.head == "Break":
            if len(ctx.breaks) == 0:
                unsup("break outside loop")
            self.emit(ctx, "\tjmp " + ctx.breaks[len(ctx.breaks) - 1])
            return
        if n.head == "Continue":
            if len(ctx.conts) == 0:
                unsup("continue outside loop")
            self.emit(ctx, "\tjmp " + ctx.conts[len(ctx.conts) - 1])
            return
        unsup("statement leaf " + n.head)
        return
    unsup("statement kind " + n.kind + " (" + n.head + ")")

def legacy_gen_return(self: Native, ctx: Ctx, n: Node) -> None:
    rt: str = ctx.rettype
    if len(n.kids) == 0:
        if rt == "float":
            self.emit(ctx, "\txorpd %xmm0, %xmm0")
        else:
            self.emit(ctx, "\txorl %eax, %eax")
        self.emit(ctx, "\tjmp " + ctx.epl)
        return
    got: str = "none"
    if rt == "bool":
        got = self.gen_bool_value(ctx, n.kids[0])
    else:
        got = self.gen_expr(ctx, n.kids[0])
    if rt == "float":
        if got == "int":
            self.emit(ctx, "\tcvtsi2sdq %rax, %xmm0")
        elif got != "float":
            unsup("return " + got + " from float function")
    elif rt == "int":
        if got != "int":
            unsup("return " + got + " from int function (explicit cast required)")
    elif rt == "str" or rt == "list[int]" or rt == "list[str]":
        if got != rt:
            unsup("return " + got + " from " + rt + " function")
    elif rt == "bool":
        if got != "bool" and got != "int":
            unsup("return " + got + " from bool function")
    self.emit(ctx, "\tjmp " + ctx.epl)

def legacy_gen_if(self: Native, ctx: Ctx, n: Node) -> None:
    ldone: str = self.new_label()
    i: int = 0
    while i < len(n.groups):
        g: Group = n.groups[i]
        if g.label == "branch(test):":
            lnext: str = self.new_label()
            lbody: str = self.new_label()
            legacy_gen_cond(self, ctx, g.kids[0], lbody, lnext)
            if i + 1 >= len(n.groups):
                unsup("malformed if")
            self.emit(ctx, lbody + ":")
            legacy_gen_stmts(self, ctx, n.groups[i + 1].kids)
            self.emit(ctx, "\tjmp " + ldone)
            self.emit(ctx, lnext + ":")
            i += 2
            continue
        if g.label == "orelse:":
            legacy_gen_stmts(self, ctx, g.kids)
            i += 1
            continue
        unsup("if group " + g.label)
    self.emit(ctx, ldone + ":")

def legacy_gen_while(self: Native, ctx: Ctx, n: Node) -> None:
    if len(maybe_grp(n, "orelse:")) > 0:
        unsup("while-else")
    ltop: str = self.new_label()
    lend: str = self.new_label()
    lbody: str = self.new_label()
    cond: list[Node] = grp(n, "cond:")
    self.emit(ctx, ltop + ":")
    legacy_gen_cond(self, ctx, cond[0], lbody, lend)
    self.emit(ctx, lbody + ":")
    ctx.breaks.append(lend)
    ctx.conts.append(ltop)
    legacy_gen_stmts(self, ctx, grp(n, "body:"))
    ctx.breaks.pop()
    ctx.conts.pop()
    self.emit(ctx, "\tjmp " + ltop)
    self.emit(ctx, lend + ":")

def legacy_gen_for(self: Native, ctx: Ctx, n: Node) -> None:
    if n.head.find("async") >= 0:
        unsup("async for")
    if len(maybe_grp(n, "orelse:")) > 0:
        unsup("for-else")
    tg: list[Node] = grp(n, "target:")
    if len(tg) != 1 or tg[0].kind != "LEAF" or tg[0].head[0:5] != "Name(":
        unsup("for target")
    tname: str = name_of(tg[0])
    ts: int = self.local_slot(ctx, tname)
    it: list[Node] = grp(n, "iter:")
    if len(it) != 1:
        unsup("tuple iteration")
    inode: Node = it[0]
    if inode.kind == "CALL":
        fk: list[Node] = grp(inode, "func:")
        if fk[0].kind == "LEAF" and fk[0].head == "Name(range)":
            legacy_gen_for_range(self, ctx, inode, tname, ts, grp(n, "body:"))
            return
    rt: str = self.gen_expr(ctx, inode)
    want_el: str = "int"
    if rt == "list[str]":
        want_el = "str"
    elif rt != "list[int]":
        unsup("for over " + rt + " (only range(...) / list[int] / list[str])")
    if tname in ctx.types:
        if ctx.types[tname] != want_el:
            unsup("for target " + tname + " already has type " + ctx.types[tname])
    else:
        ctx.types[tname] = want_el
    tl: int = self.temp_open(ctx)
    self.emit(ctx, "\tmovq %rax, " + self.slot_off(tl))
    ti: int = self.temp_open(ctx)
    self.emit(ctx, "\tmovq $0, %rax")
    self.emit(ctx, "\tmovq %rax, " + self.slot_off(ti))
    ltop: str = self.new_label()
    lbody: str = self.new_label()
    linc: str = self.new_label()
    lend: str = self.new_label()
    self.emit(ctx, ltop + ":")
    self.emit(ctx, "\tmovq " + self.slot_off(tl) + ", %rax")
    self.emit(ctx, "\tmovq (%rax), %rax")
    self.emit(ctx, "\tmovq " + self.slot_off(ti) + ", %rcx")
    self.emit(ctx, "\tcmpq %rax, %rcx")
    self.emit(ctx, "\tjge " + lend)
    self.emit(ctx, lbody + ":")
    self.emit(ctx, "\tmovq " + self.slot_off(tl) + ", %rdi")
    self.emit(ctx, "\tmovq " + self.slot_off(ti) + ", %rsi")
    self.emit(ctx, "\tcall pa_list_get")
    self.emit(ctx, "\tmovq %rax, " + self.slot_off(ts))
    ctx.breaks.append(lend)
    ctx.conts.append(linc)
    legacy_gen_stmts(self, ctx, grp(n, "body:"))
    ctx.breaks.pop()
    ctx.conts.pop()
    self.emit(ctx, linc + ":")
    self.emit(ctx, "\tmovq " + self.slot_off(ti) + ", %rax")
    self.emit(ctx, "\taddq $1, %rax")
    self.emit(ctx, "\tmovq %rax, " + self.slot_off(ti))
    self.emit(ctx, "\tjmp " + ltop)
    self.emit(ctx, lend + ":")
    self.temp_close(ctx)
    self.temp_close(ctx)

def legacy_gen_for_range(self: Native, ctx: Ctx, call: Node, tname: str, ts: int, body: list[Node]) -> None:
    args: list[Node] = maybe_grp(call, "args:")
    if len(args) < 1 or len(args) > 3:
        unsup("range() takes 1..3 arguments")
    if tname in ctx.types:
        if ctx.types[tname] != "int":
            unsup("for target " + tname + " already has type " + ctx.types[tname])
    else:
        ctx.types[tname] = "int"
    t_start: int = self.temp_open(ctx)
    t_stop: int = self.temp_open(ctx)
    t_step: int = self.temp_open(ctx)
    t_cnt: int = self.temp_open(ctx)
    if len(args) == 1:
        self.emit(ctx, "\txorl %eax, %eax")
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(t_start))
        gt: str = self.gen_expr(ctx, args[0])
        if gt != "int":
            unsup("range argument type " + gt)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(t_stop))
        self.emit(ctx, "\tmovq $1, %rcx")
        self.emit(ctx, "\tmovq %rcx, " + self.slot_off(t_step))
    elif len(args) == 2:
        g0: str = self.gen_expr(ctx, args[0])
        if g0 != "int":
            unsup("range argument type " + g0)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(t_start))
        g1: str = self.gen_expr(ctx, args[1])
        if g1 != "int":
            unsup("range argument type " + g1)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(t_stop))
        self.emit(ctx, "\tmovq $1, %rcx")
        self.emit(ctx, "\tmovq %rcx, " + self.slot_off(t_step))
    else:
        g2: str = self.gen_expr(ctx, args[0])
        if g2 != "int":
            unsup("range argument type " + g2)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(t_start))
        g3: str = self.gen_expr(ctx, args[1])
        if g3 != "int":
            unsup("range argument type " + g3)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(t_stop))
        g4: str = self.gen_expr(ctx, args[2])
        if g4 != "int":
            unsup("range argument type " + g4)
        if args[2].kind == "LEAF" and args[2].head[0:9] == "Constant(" and int_const(args[2]) == 0:
            unsup("range step 0")
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(t_step))
    # Keep range iteration count in hidden slot t_cnt so mutating the loop variable
    # does not affect the remaining iterations.
    self.emit(ctx, "\tmovq " + self.slot_off(t_start) + ", %rax")
    self.emit(ctx, "\tmovq %rax, " + self.slot_off(t_cnt))
    self.emit(ctx, "\tmovq %rax, " + self.slot_off(ts))
    ltop: str = self.new_label()
    lneg: str = self.new_label()
    lbody: str = self.new_label()
    linc: str = self.new_label()
    lend: str = self.new_label()
    self.emit(ctx, ltop + ":")
    self.emit(ctx, "\tmovq " + self.slot_off(t_step) + ", %rcx")
    self.emit(ctx, "\ttestq %rcx, %rcx")
    self.emit(ctx, "\tjs " + lneg)
    self.emit(ctx, "\tmovq " + self.slot_off(t_cnt) + ", %rax")
    self.emit(ctx, "\tcmpq " + self.slot_off(t_stop) + ", %rax")
    self.emit(ctx, "\tjge " + lend)
    self.emit(ctx, "\tjmp " + lbody)
    self.emit(ctx, lneg + ":")
    self.emit(ctx, "\tmovq " + self.slot_off(t_cnt) + ", %rax")
    self.emit(ctx, "\tcmpq " + self.slot_off(t_stop) + ", %rax")
    self.emit(ctx, "\tjle " + lend)
    self.emit(ctx, lbody + ":")
    self.emit(ctx, "\tmovq " + self.slot_off(t_cnt) + ", %rax")
    self.emit(ctx, "\tmovq %rax, " + self.slot_off(ts))
    ctx.breaks.append(lend)
    ctx.conts.append(linc)
    legacy_gen_stmts(self, ctx, body)
    ctx.breaks.pop()
    ctx.conts.pop()
    self.emit(ctx, linc + ":")
    self.emit(ctx, "\tmovq " + self.slot_off(t_step) + ", %rcx")
    self.emit(ctx, "\tmovq " + self.slot_off(t_cnt) + ", %rax")
    self.emit(ctx, "\taddq %rcx, %rax")
    self.emit(ctx, "\tmovq %rax, " + self.slot_off(t_cnt))
    self.emit(ctx, "\tjmp " + ltop)
    self.emit(ctx, lend + ":")
    self.temp_close(ctx)
    self.temp_close(ctx)
    self.temp_close(ctx)
    self.temp_close(ctx)
def legacy_parse_params(self: Native, p: str) -> list[str]:
    names: list[str] = []
    toks: list[str] = p.split(" ")
    for t in toks:
        if t == "":
            continue
        if t.find("=") >= 0:
            unsup("default parameter")
        if t.find("*") >= 0:
            unsup("varargs")
        if t.find(":") >= 0:
            names.append(t.split(":")[0])
        else:
            names.append(t)
    return names

def legacy_parse_sig(self: Native, n: Node) -> FnSig:
    if n.head.find(" async") >= 0:
        unsup("async functions")
    if len(n.defaults) > 0 or len(n.kw_defaults) > 0:
        unsup("default parameter values")
    if len(n.decorators) > 0:
        unsup("decorators")
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == "decorator:":
            unsup("decorators")
        i += 1
    sig: FnSig = FnSig()
    if len(n.args_info) > 0:
        for a in n.args_info:
            if a.kind != "arg":
                unsup("only simple positional parameters are supported")
            if a.ann.kind == "":
                unsup("parameter without type annotation: " + a.name)
            sig.names.append(a.name)
            sig.ptypes.append(ann_type(a.ann))
    else:
        ps: list[str] = legacy_parse_params(self, n.params)
        for pn in ps:
            sig.names.append(pn)
            sig.ptypes.append("int")
    rg: list[Node] = maybe_grp(n, "returns:")
    if len(rg) > 0:
        sig.ret = ann_type(rg[0])
    else:
        sig.ret = "none"
    return sig

def legacy_terminates(self: Native, stmts: list[Node]) -> bool:
    if len(stmts) == 0:
        return False
    last: Node = stmts[len(stmts) - 1]
    if last.kind == "BIN" and last.head == "Return":
        return True
    if last.kind == "IF":
        branches: int = 0
        has_else: bool = False
        i: int = 0
        while i < len(last.groups):
            g: Group = last.groups[i]
            if g.label == "branch(test):":
                branches += 1
                if i + 1 >= len(last.groups):
                    return False
                if not legacy_terminates(self, last.groups[i + 1].kids):
                    return False
                i += 2
                continue
            if g.label == "orelse:":
                has_else = True
                if not legacy_terminates(self, g.kids):
                    return False
                i += 1
                continue
            return False
        return branches > 0 and has_else
    return False

def legacy_gen_function(self: Native, name: str, n: Node) -> None:
    sig: FnSig = self.sigs[name]
    sym: str = self.fnsyms[name]
    if len(sig.names) > 6:
        unsup("more than 6 parameters")
    if sig.ret != "none" and not legacy_terminates(self, grp(n, "body:")):
        unsup("function may fall through without return: " + name)
    ctx: Ctx = Ctx()
    ctx.rettype = sig.ret
    for pn in sig.names:
        self.alloc_local(ctx, pn)
    i: int = 0
    while i < len(sig.names):
        ctx.types[sig.names[i]] = sig.ptypes[i]
        i += 1
    body: list[Node] = grp(n, "body:")
    self.collect_locals(ctx, body)
    ctx.epl = self.new_label()
    ireg: int = 0
    freg: int = 0
    i = 0
    while i < len(sig.names):
        idx: int = ctx.locals[sig.names[i]]
        if sig.ptypes[i] == "float":
            if freg >= 8:
                unsup("more than 8 float parameters")
            self.emit(ctx, "\tmovsd " + FREGS[freg] + ", " + self.slot_off(idx))
            freg += 1
        else:
            if ireg >= 6:
                unsup("more than 6 integer parameters")
            self.emit(ctx, "\tmovq " + AREGS[ireg] + ", " + self.slot_off(idx))
            ireg += 1
        i += 1
    legacy_gen_stmts(self, ctx, body)
    if sig.ret == "float":
        self.emit(ctx, "\txorpd %xmm0, %xmm0")
    else:
        self.emit(ctx, "\txorl %eax, %eax")
    self.emit(ctx, ctx.epl + ":")
    self.emit(ctx, "\tleave")
    self.emit(ctx, "\tret")
    fs: int = legacy_frame_size(self, ctx)
    self.text.append("")
    self.text.append("# ---- pa function: " + name + " ----")
    self.text.append(sym + ":")
    self.text.append("\tpushq %rbp")
    self.text.append("\tmovq %rsp, %rbp")
    self.text.append("\tsubq $" + str(fs) + ", %rsp")
    for ln in ctx.body:
        self.text.append(ln)

def legacy_frame_size(self: Native, ctx: Ctx) -> int:
    n: int = ctx.nslots + ctx.maxtemp
    b: int = 8 * n
    if b % 16 != 0:
        b += 8
    if b == 0:
        b = 16
    return b

def legacy_gen_main(self: Native, stmts: list[Node]) -> None:
    ctx: Ctx = Ctx()
    ctx.rettype = "none"
    self.collect_locals(ctx, stmts)
    ctx.epl = self.new_label()
    legacy_gen_stmts(self, ctx, stmts)
    self.emit(ctx, "\txorl %eax, %eax")
    self.emit(ctx, ctx.epl + ":")
    self.emit(ctx, "\tleave")
    self.emit(ctx, "\tret")
    fs: int = legacy_frame_size(self, ctx)
    self.text.append("\t.text")
    self.text.append("\t.globl main")
    self.text.append("\t.type main, @function")
    self.text.append("main:")
    self.text.append("\tpushq %rbp")
    self.text.append("\tmovq %rsp, %rbp")
    self.text.append("\tsubq $" + str(fs) + ", %rsp")
    # Register argc/argv so sys.argv can materialize lazily on first access.
    self.text.append("\tmovslq %edi, %rdi")
    self.text.append("\tcall pa_sys_set_args")
    # Initialize runtime state used by the self-hosted runtime entry points.
    self.text.append("\tcall pa_rc_stats_init")
    self.text.append("\tcall pa_disable_unknown_index")
    self.text.append("\tcall pa_static_strs_init")
    for ln in ctx.body:
        self.text.append(ln)
    self.text.append("\t.size main, .-main")

def legacy_build(self: Native, mod: Node) -> None:
    main_stmts: list[Node] = []
    fdefs: list[Node] = []
    for st in mod.kids:
        if st.kind == "FUNCDEF":
            nm: str = head_args(st.head)
            if nm in self.sigs:
                unsup("duplicate function " + nm)
            self.fnsyms[nm] = "pa_fn_" + nm
            self.sigs[nm] = legacy_parse_sig(self, st)
            self.fnorder.append(nm)
            fdefs.append(st)
        else:
            main_stmts.append(st)
    # Emit main before user functions after all symbols are registered.
    legacy_gen_main(self, main_stmts)
    i: int = 0
    while i < len(fdefs):
        legacy_gen_function(self, self.fnorder[i], fdefs[i])
        i += 1
    self.text.append("")
    self.text.append("\t.section .rodata")
    self.text.append(".Lpafmt_i:")
    self.text.append("\t.string \"%ld\"")
    self.text.append(".Lpafmt_s:")
    self.text.append("\t.string \"%s\"")
    self.text.append(".LpaTrue:")
    self.text.append("\t.string \"True\"")
    self.text.append(".LpaFalse:")
    self.text.append("\t.string \"False\"")
    if self.need_signflag:
        self.text.append("\t.p2align 3")
        self.text.append(".LpaSign:")
        self.text.append("\t.quad 0x8000000000000000")
    i = 0
    while i < len(self.fconsts):
        self.text.append("\t.p2align 3")
        self.text.append(".LpaF" + str(i) + ":")
        self.text.append("\t.double " + self.fconsts[i])
        i += 1
    i = 0
    while i < len(self.cstrs):
        self.text.append(".LpaC" + str(i) + ":")
        self.text.append("\t.string \"" + asm_escape(self.cstrs[i]) + "\"")
        i += 1
    self.text.append("\t.section .note.GNU-stack,\"\",@progbits")

def stats_out(pu: int, lu: int, eu: int, tu: int) -> None:
    sys.stderr.write("stats parse_us=" + str(pu) + " lower_us=" + str(lu) +
                     " emit_us=" + str(eu) + " total_us=" + str(tu) + chr(10))

# Canonical path: AST -> lower (IR) -> asm (x86-64); optionally dump IR to <outpath>.ir.
# Defaults to empty OptOptions (no opt passes, lowering level 0, backend O2 off).
def compile_canonical(srcpath: str, outpath: str, stats: bool,
                      opt: OptOptions) -> int:
    # Preserve the original unoptimized canonical serialization ABI.
    # Executable builds, native/auto and optimized output evaluate eagerly.
    ctx: ModuleContext = ModuleContext(BuildContext(opt), "")
    if ctx.build.level == "0" and ctx.build.passes == "":
        ctx.policy = EmissionPolicy(True)
    ctx.policy.canonical_serialization = True
    return pc_compile_file(ctx, srcpath, outpath, stats)


def pc_emit_target(ctx: ModuleContext, lowered: IrMod, mod: Node, src: str, srcpath: str,
                   irtxt: str, irpath: str) -> str:
    # Resolve the machine only after shared lowering and optimization.
    spec: TargetSpec = target_spec(ctx.build.target)
    if spec.abi.arch == "aarch64":
        return arm_emit_module(ctx.optimized.pop(), spec.abi)
    if spec.abi.arch != "x86_64":
        raise ValueError("missing emitter for " + spec.name)
    return pc_emit_x86(ctx, lowered, mod, src, srcpath, irtxt, irpath)


def pc_emit_x86(ctx: ModuleContext, lowered: IrMod, mod: Node, src: str, srcpath: str,
                irtxt: str, irpath: str) -> str:
    # Fast IR/source loader in irfast.py (PC_IRFAST_ON=0 disables it).
    m: Module = ir_handoff_take(ctx, lowered, irtxt, irpath)
    pc_bind_backend(ctx, lowered, m)
    # Use the same normalized snapshot as the parser, even if the file changed.
    s: Src = irf_scan_src(src) if PC_IRFAST_ON == 1 else parse_ir_source(srcpath)
    # Class layout must come from lower's CLASSES (same source as IR field offsets).
    # Text rescanning in parse_ir_source can misclassify implicit fields and append them
    # to the tail instead of sorting them, desynchronizing dtor/gcrel/named-slot offsets
    # from IR field offsets and causing destructor crashes.
    # The line scanner cannot distinguish declarations in multiline literals.
    if len(s.cls_names) != len(m.layouts) and (src.find(chr(34) * 3) >= 0 or src.find(chr(39) * 3) >= 0):
        decl_names: list[str] = []
        for statement in mod.kids:
            if statement.kind == "CLASSDEF":
                decl_names.append(head_args(statement.head))
        if len(decl_names) < len(s.cls_names):
            s.cls_names = decl_names
    if len(m.layouts) != len(s.cls_names):
        raise ValueError("canonical: class count mismatch: src=" +
                         str(len(s.cls_names)) + " lower=" + str(len(m.layouts)))
    ci0: int = 0
    while ci0 < len(s.cls_names):
        if m.layouts[ci0].name != s.cls_names[ci0]:
            raise ValueError("canonical: class order mismatch: " +
                             s.cls_names[ci0] + " vs " + m.layouts[ci0].name)
        # Class metadata lists only own fields (inherited prefixes are walked via MRO at runtime);
        # layout offsets still include the inherited prefix.
        s.cls_fields[ci0] = m.layouts[ci0].own_fields
        s.cls_field_tys[ci0] = m.layouts[ci0].own_field_tys
        s.cls_methods[ci0] = m.layouts[ci0].methods
        ci0 += 1
    m.srcpath = srcpath
    m.defnames = s.names
    m.deflines = s.lines
    build_class_meta(m, s)
    if len(m.funcs) == 0:
        raise ValueError("canonical: no functions in IR")
    jobs: int = pc_worker_count(ctx, m, lowered.facts)
    if src.find(chr(1)) >= 0:
        jobs = 1
    if ctx.transfer == PC_LOWERED:
        irf_prepare_bodies(m, lowered, jobs)
    mark_env_funcs(m)
    apply_gen_meta(m)
    return pc_generate_module(m, jobs, lowered)


def pc_compile_file(ctx: ModuleContext, srcpath: str, outpath: str, stats: bool) -> int:
    t0: float = time.perf_counter()
    pc_debug_options(ctx)
    ctx.diagnostic.enter("input", "E4005", "Check the path and file permissions.")
    src: str = ctx.cache_source[0] if ctx.cache_source else read_source(srcpath)
    src = lto_source_override(ctx, srcpath, src)
    mod: Node = pc_parse_source(src, ctx)
    pc_snapshot_tree(ctx, "parse.ast", mod)
    ctx.diagnostic.enter("desugar", "E1101", "Check the syntax of this expression or declaration.")
    # Run syntax-level desugaring before lowering (lambda/genexp/comprehensions/decorators/
    # map-filter/slice/big folding).
    desugar_module(mod, 0, srcpath)  # Syntax-level only; dataclasses are lowered as class semantics.
    pc_snapshot_tree(ctx, "desugar.ast", mod)
    t1: float = time.perf_counter()
    pc_stage_timing(ctx, "frontend", t0, t1)
    ctx.diagnostic.enter("lower", "E2001", "Check the supported language subset, names and operand types.")
    lowered: IrMod = pc_lower_module(mod, srcpath, src, ctx)
    if ctx.cache_source:
        ctx.cache_inputs = lowered.imports.source_inputs
    if ctx.dump_dir:
        pc_snapshot(ctx, "lower.ir", dump_ir(lowered))
    t_lower: float = time.perf_counter() if ctx.pass_trace else t1
    pc_stage_timing(ctx, "lower", t1, t_lower)
    irtxt: str = ""
    if ctx.transfer == PC_TEXT or (ctx.transfer == PC_LOWERED and ctx.build.emit_ir == 1):
        irtxt = dump_ir(lowered)
    if ctx.build.passes != "":
        ctx.diagnostic.enter("opt", "E3002", "Replay with PYADAMAS_VERIFY_IR=1 and inspect the last pass dump.")
        irtxt = irf_optimize(ctx, lowered, irtxt)
    if ctx.transfer == PC_OPTIMIZED:
        if not ctx.optimized:
            ctx.optimized.append(irf_opt_input(lowered))
        irtxt = lto_compile_hook(ctx, src, irtxt)
        if ctx.build.emit_ir == 1: irtxt = ir_emit_text(ctx.optimized[0])
    else:
        irtxt = lto_compile_hook(ctx, src, irtxt)
    irpath: str = outpath + ".ir"
    if ctx.build.emit_ir == 1:
        tmp_ir: str = irpath + ".tmp." + str(os.getpid())
        fi = open(tmp_ir, "w")
        fi.write(irtxt)
        fi.close()
        os.replace(tmp_ir, irpath)
    t2: float = time.perf_counter()
    pc_stage_timing(ctx, "opt", t_lower, t2)
    ctx.diagnostic.enter("backend", "E3101", "Check the target ABI and the final IR operands.")
    txt: str = pc_emit_target(ctx, lowered, mod, src, srcpath, irtxt, irpath)
    pc_snapshot(ctx, "output.s", txt)
    tmp_out: str = outpath + ".tmp." + str(os.getpid())
    fo = open(tmp_out, "w")
    fo.write(txt)
    fo.close()
    os.replace(tmp_out, outpath)
    t3: float = time.perf_counter()
    pc_stage_timing(ctx, "backend", t2, t3)
    if ctx.build.passes != "" and ctx.build.print_opt_summary and not ctx.build.json_errors:
        sys.stderr.write(ctx.opt_summary + chr(10))
    if stats:
        pu: int = int((t1 - t0) * 1000000.0 + 0.5)
        lu: int = int((t2 - t1) * 1000000.0 + 0.5)
        eu: int = int((t3 - t2) * 1000000.0 + 0.5)
        tu: int = int((t3 - t0) * 1000000.0 + 0.5)
        stats_out(pu, lu, eu, tu)
    return 0

def parse_source_to_ast(srcpath: str) -> tuple[Node, list[Tok]]:
    f = open(srcpath, "r")
    src: str = f.read()
    f.close()
    if len(src) > 0 and ord(src[0]) == 65279:
        src = src[1:]
    toks: list[Tok] = Lexer(src).run()
    return (Parser(toks).parse(), toks)

def compile_file(srcpath: str, outpath: str, stats: bool) -> int:
    t0: float = time.perf_counter()
    pm: tuple[Node, list[Tok]] = parse_source_to_ast(srcpath)
    mod: Node = pm[0]
    align_float_literals(mod, pm[1])
    t1: float = time.perf_counter()
    em: Native = Native()
    legacy_build(em, mod)
    t2: float = time.perf_counter()
    txt: str = "\n".join(em.text) + "\n"
    fo = open(outpath, "w")
    fo.write(txt)
    fo.close()
    t3: float = time.perf_counter()
    if stats:
        pu: int = int((t1 - t0) * 1000000.0 + 0.5)
        lu: int = int((t2 - t1) * 1000000.0 + 0.5)
        eu: int = int((t3 - t2) * 1000000.0 + 0.5)
        tu: int = int((t3 - t0) * 1000000.0 + 0.5)
        stats_out(pu, lu, eu, tu)
    return 0

# --emit-level contract: o0 is identity, o2 fails closed (rc=3), unknown exits 2.
def emit_level_gate(args: list[str], start: int) -> int:
    i: int = start
    while i < len(args):
        if args[i] == "--emit-level=o2":
            sys.stderr.write("pa: --emit-level=o2 not ready (M2: pa -O2 pipeline absent; see historical design notes §4 B1)" + chr(10))
            return 3
        elif args[i] != "--emit-level=o0":
            sys.stderr.write("unknown option: " + args[i] + chr(10))
            return 2
        i += 1
    return 0

def compile_dispatch(srcpath: str, outpath: str, stats: bool, mode: str,
                     opt: OptOptions) -> int:
    if mode == "canonical":
        return compile_canonical(srcpath, outpath, stats, opt)
    if mode == "auto":
        try:
            return pc_compile_file(ModuleContext(BuildContext(opt), ""), srcpath, outpath, stats)
        except ValueError:
            pass  # Fall back to native backend when lower rejects a construct.
    return compile_file(srcpath, outpath, stats)
