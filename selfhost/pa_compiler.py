    # ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
    # 本文件：pa_compiler.py —— selfhost/pa_compiler.py 第 3/3 段（原行 1445-2592，按原行序纯文本切片，无逻辑改动）。
    # 顺序契约：pc_base.py → pc_native.py → pa_compiler.py（编译器拼合层的驱动尾段）（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
    # 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
    # ── R43-SPLIT-HEADER 结束 ──
    def gen_open(self, ctx: Ctx, args: list[Node], kws: list[str], kwv: list[Node]) -> str:
        # open(path[, mode][, encoding=...][, newline=...][, errors=...])：
        # mode 走 pa_file_open 的 str 参数；encoding 只接受 utf-8（runtime 默认）、
        # newline 映射成 runtime 的 0/1/2/3/4 枚举、errors 只接受 strict。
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

    def gen_user_call(self, ctx: Ctx, fname: str, args: list[Node]) -> str:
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

    def gen_print(self, ctx: Ctx, args: list[Node]) -> None:
        if len(args) == 0:
            self.emit(ctx, "\tmovl $10, %edi")
            self.emit(ctx, "\tcall putchar@PLT")
            return
        i: int = 0
        while i < len(args):
            if i > 0:
                self.emit(ctx, "\tmovl $32, %edi")
                self.emit(ctx, "\tcall putchar@PLT")
            a: Node = args[i]
            if is_bool_expr(a):
                self.gen_print_bool(ctx, a)
            else:
                t: str = self.gen_expr(ctx, a)
                if t == "int":
                    self.emit(ctx, "\tmovq %rax, %rsi")
                    self.emit(ctx, "\tleaq .Lpafmt_i(%rip), %rdi")
                    self.emit(ctx, "\txorl %eax, %eax")
                    self.emit(ctx, "\tcall printf@PLT")
                elif t == "float":
                    self.emit(ctx, "\tcall pa_print_f64")
                elif t == "bool":
                    # 方法调用返回的 bool（如 s.isdigit()）：按 CPython 打 True/False。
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
                        # 字面量走 printf("%s") 快路径（与变量输出逐字节相同）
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
        self.emit(ctx, "\tmovl $10, %edi")
        self.emit(ctx, "\tcall putchar@PLT")

    def gen_print_bool(self, ctx: Ctx, a: Node) -> None:
        lt: str = self.new_label()
        lf: str = self.new_label()
        ld: str = self.new_label()
        self.gen_cond(ctx, a, lt, lf)
        self.emit(ctx, lt + ":")
        self.emit(ctx, "\tleaq .LpaTrue(%rip), %rsi")
        self.emit(ctx, "\tleaq .Lpafmt_s(%rip), %rdi")
        self.emit(ctx, "\txorl %eax, %eax")
        self.emit(ctx, "\tcall printf@PLT")
        self.emit(ctx, "\tjmp " + ld)
        self.emit(ctx, lf + ":")
        self.emit(ctx, "\tleaq .LpaFalse(%rip), %rsi")
        self.emit(ctx, "\tleaq .Lpafmt_s(%rip), %rdi")
        self.emit(ctx, "\txorl %eax, %eax")
        self.emit(ctx, "\tcall printf@PLT")
        self.emit(ctx, ld + ":")

    # ---- 条件跳转：truthy -> tl，falsy -> fl ----
    def gen_cond(self, ctx: Ctx, n: Node, tl: str, fl: str) -> None:
        if n.kind == "BIN":
            hd: str = n.head
            op: str = head_args(hd)
            if hd[0:7] == "BoolOp(":
                i: int = 0
                while i < len(n.kids) - 1:
                    mid: str = self.new_label()
                    if op == "and":
                        self.gen_cond(ctx, n.kids[i], mid, fl)
                    elif op == "or":
                        self.gen_cond(ctx, n.kids[i], tl, mid)
                    else:
                        unsup("boolop " + op)
                    self.emit(ctx, mid + ":")
                    i += 1
                self.gen_cond(ctx, n.kids[len(n.kids) - 1], tl, fl)
                return
            if hd[0:8] == "UnaryOp(" and op == "not":
                self.gen_cond(ctx, n.kids[0], fl, tl)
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

    # ---- 语句 ----
    def gen_stmts(self, ctx: Ctx, stmts: list[Node]) -> None:
        for st in stmts:
            self.gen_stmt(ctx, st)

    def store_target(self, ctx: Ctx, tg: list[Node], node: Node) -> None:
        if len(tg) != 1:
            unsup("multiple assignment targets")
        if tg[0].kind == "BIN" and tg[0].head == "Subscript":
            self.store_subscript(ctx, tg[0], node)
            return
        if tg[0].kind != "LEAF" or tg[0].head[0:5] != "Name(":
            unsup("assignment target")
        nm: str = name_of(tg[0])
        idx: int = self.local_slot(ctx, nm)
        if nm in ctx.types and (ctx.types[nm] == "list[int]" or ctx.types[nm] == "list[str]") and self.is_empty_list_lit(node):
            # 已定型列表变量的 xs = [] 按变量元素类型重建（否则空字面量默认 int 表）。
            self.gen_empty_list_typed(ctx, ctx.types[nm])
            self.emit(ctx, "\tmovq %rax, " + self.slot_off(idx))
            return
        t: str = "none"
        if node.kind == "BIN" and node.head[0:7] == "BoolOp(":
            t = self.gen_bool_value(ctx, node)
        else:
            t = self.gen_expr(ctx, node)
        if nm in ctx.types:
            self.coerce_store(ctx, ctx.types[nm], t, idx)
            return
        if t == "int" or t == "float" or t == "str" or t == "bool" or t == "list[int]" or t == "list[str]" or t == "file":
            ctx.types[nm] = t
            if t == "float":
                self.emit(ctx, "\tmovsd %xmm0, " + self.slot_off(idx))
            else:
                self.emit(ctx, "\tmovq %rax, " + self.slot_off(idx))
            return
        unsup("cannot infer type of " + nm + " from " + t)

    def coerce_store(self, ctx: Ctx, want: str, got: str, idx: int) -> None:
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

    def store_subscript(self, ctx: Ctx, sub: Node, node: Node) -> None:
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

    def gen_augassign(self, ctx: Ctx, n: Node) -> None:
        op_full: str = head_args(n.head)
        aop: str = op_full[0:len(op_full) - 1]
        tg: list[Node] = grp(n, "target:")
        val: Node = grp(n, "value:")[0]
        if len(tg) == 1 and tg[0].kind == "BIN" and tg[0].head == "Subscript":
            self.gen_aug_subscript(ctx, aop, tg[0], val)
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
            self.gen_list_iadd(ctx, idx, val)
            return
        unsup("augassign on " + want)

    def gen_aug_subscript(self, ctx: Ctx, aop: str, sub: Node, val: Node) -> None:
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

    def gen_list_iadd(self, ctx: Ctx, idx: int, val: Node) -> None:
        # xs += rhs：若 rhs 是列表字面量逐个 append；否则做 snapshot-len 下标循环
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

    def gen_stmt(self, ctx: Ctx, n: Node) -> None:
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
                self.coerce_store(ctx, want, got, idx)
                return
            if hd == "Assign":
                self.store_target(ctx, grp(n, "target:"), grp(n, "value:")[0])
                return
            if hd[0:10] == "AugAssign(":
                self.gen_augassign(ctx, n)
                return
            unsup("labeled stmt " + hd)
            return
        if n.kind == "IF":
            self.gen_if(ctx, n)
            return
        if n.kind == "WHILE":
            self.gen_while(ctx, n)
            return
        if n.kind == "FOR":
            self.gen_for(ctx, n)
            return
        if n.kind == "BIN":
            hd2: str = n.head
            if hd2 == "ExprStmt":
                self.gen_expr(ctx, n.kids[0])
                return
            if hd2 == "Return":
                self.gen_return(ctx, n)
                return
            unsup("statement " + hd2)
            return
        if n.kind == "LEAF":
            if n.head == "Pass":
                return
            if n.head == "Import sys":
                # R33：import sys 只是名字声明（sys.argv/sys.exit/sys.stderr 走
                # runtime 全局），无 import 机制；其它 import 仍 fail-closed。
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

    def gen_return(self, ctx: Ctx, n: Node) -> None:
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

    def gen_if(self, ctx: Ctx, n: Node) -> None:
        ldone: str = self.new_label()
        i: int = 0
        while i < len(n.groups):
            g: Group = n.groups[i]
            if g.label == "branch(test):":
                lnext: str = self.new_label()
                lbody: str = self.new_label()
                self.gen_cond(ctx, g.kids[0], lbody, lnext)
                if i + 1 >= len(n.groups):
                    unsup("malformed if")
                self.emit(ctx, lbody + ":")
                self.gen_stmts(ctx, n.groups[i + 1].kids)
                self.emit(ctx, "\tjmp " + ldone)
                self.emit(ctx, lnext + ":")
                i += 2
                continue
            if g.label == "orelse:":
                self.gen_stmts(ctx, g.kids)
                i += 1
                continue
            unsup("if group " + g.label)
        self.emit(ctx, ldone + ":")

    def gen_while(self, ctx: Ctx, n: Node) -> None:
        if len(maybe_grp(n, "orelse:")) > 0:
            unsup("while-else")
        ltop: str = self.new_label()
        lend: str = self.new_label()
        lbody: str = self.new_label()
        cond: list[Node] = grp(n, "cond:")
        self.emit(ctx, ltop + ":")
        self.gen_cond(ctx, cond[0], lbody, lend)
        self.emit(ctx, lbody + ":")
        ctx.breaks.append(lend)
        ctx.conts.append(ltop)
        self.gen_stmts(ctx, grp(n, "body:"))
        ctx.breaks.pop()
        ctx.conts.pop()
        self.emit(ctx, "\tjmp " + ltop)
        self.emit(ctx, lend + ":")

    def gen_for(self, ctx: Ctx, n: Node) -> None:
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
                self.gen_for_range(ctx, inode, tname, ts, grp(n, "body:"))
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
        self.gen_stmts(ctx, grp(n, "body:"))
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

    def gen_for_range(self, ctx: Ctx, call: Node, tname: str, ts: int, body: list[Node]) -> None:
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
        # 迭代计数放在隐藏槽 t_cnt：CPython 的 range 迭代器与循环变量解耦，
        # 循环体里改 target 不影响迭代次数；target 槽每轮从计数槽拷贝。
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
        self.gen_stmts(ctx, body)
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
    def parse_params(self, p: str) -> list[str]:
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

    def parse_sig(self, n: Node) -> FnSig:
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
            ps: list[str] = self.parse_params(n.params)
            for pn in ps:
                sig.names.append(pn)
                sig.ptypes.append("int")
        rg: list[Node] = maybe_grp(n, "returns:")
        if len(rg) > 0:
            sig.ret = ann_type(rg[0])
        else:
            sig.ret = "none"
        return sig

    def terminates(self, stmts: list[Node]) -> bool:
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
                    if not self.terminates(last.groups[i + 1].kids):
                        return False
                    i += 2
                    continue
                if g.label == "orelse:":
                    has_else = True
                    if not self.terminates(g.kids):
                        return False
                    i += 1
                    continue
                return False
            return branches > 0 and has_else
        return False

    def gen_function(self, name: str, n: Node) -> None:
        sig: FnSig = self.sigs[name]
        sym: str = self.fnsyms[name]
        if len(sig.names) > 6:
            unsup("more than 6 parameters")
        if sig.ret != "none" and not self.terminates(grp(n, "body:")):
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
        self.gen_stmts(ctx, body)
        if sig.ret == "float":
            self.emit(ctx, "\txorpd %xmm0, %xmm0")
        else:
            self.emit(ctx, "\txorl %eax, %eax")
        self.emit(ctx, ctx.epl + ":")
        self.emit(ctx, "\tleave")
        self.emit(ctx, "\tret")
        fs: int = self.frame_size(ctx)
        self.text.append("")
        self.text.append("# ---- pa function: " + name + " ----")
        self.text.append(sym + ":")
        self.text.append("\tpushq %rbp")
        self.text.append("\tmovq %rsp, %rbp")
        self.text.append("\tsubq $" + str(fs) + ", %rsp")
        for ln in ctx.body:
            self.text.append(ln)

    def frame_size(self, ctx: Ctx) -> int:
        n: int = ctx.nslots + ctx.maxtemp
        b: int = 8 * n
        if b % 16 != 0:
            b += 8
        if b == 0:
            b = 16
        return b

    def gen_main(self, stmts: list[Node]) -> None:
        ctx: Ctx = Ctx()
        ctx.rettype = "none"
        self.collect_locals(ctx, stmts)
        ctx.epl = self.new_label()
        self.gen_stmts(ctx, stmts)
        self.emit(ctx, "\txorl %eax, %eax")
        self.emit(ctx, ctx.epl + ":")
        self.emit(ctx, "\tleave")
        self.emit(ctx, "\tret")
        fs: int = self.frame_size(ctx)
        self.text.append("\t.text")
        self.text.append("\t.globl main")
        self.text.append("\t.type main, @function")
        self.text.append("main:")
        self.text.append("\tpushq %rbp")
        self.text.append("\tmovq %rsp, %rbp")
        self.text.append("\tsubq $" + str(fs) + ", %rsp")
        # R33：登记 argc/argv，sys.argv 首次访问时由 runtime 惰性构表。
        self.text.append("\tmovslq %edi, %rdi")
        self.text.append("\tcall pa_sys_set_args")
        for ln in ctx.body:
            self.text.append(ln)
        self.text.append("\t.size main, .-main")

    def build(self, mod: Node) -> None:
        main_stmts: list[Node] = []
        fdefs: list[Node] = []
        for st in mod.kids:
            if st.kind == "FUNCDEF":
                nm: str = head_args(st.head)
                if nm in self.sigs:
                    unsup("duplicate function " + nm)
                self.fnsyms[nm] = "pa_fn_" + nm
                self.sigs[nm] = self.parse_sig(st)
                self.fnorder.append(nm)
                fdefs.append(st)
            else:
                main_stmts.append(st)
        # 先发 main（含顶层语句），再发用户函数：符号已全部登记，前向调用没问题
        self.gen_main(main_stmts)
        i: int = 0
        while i < len(fdefs):
            self.gen_function(self.fnorder[i], fdefs[i])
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

# canonical 路径：AST -> lower 三段（忠实 stage0 IR 文本）-> asm 四段（IR -> x86-64）。
# 与 stage0 `asm -O0` 逐字节一致（int 子集）；IR 同时落盘到 <outpath>.ir 便于对拍诊断。
# R69 默认 A1：lower 的 IrMod 进程内交接 + .ir 仍落盘（CANON_IR_TEXT 默认 1，保契约）；=0 回退。
# R44 optspike：--opt=fold 时在 lower 之后、asm 解析之前插一个 IR 文本 -> IR 文本的
# fold+DCE pass（selfhost/opt_fold.py）。默认关：OPT_CFG[0] == "" 时零调用、产物逐字节不变。
def compile_canonical(srcpath: str, outpath: str, stats: bool) -> int:
    t0: float = time.perf_counter()
    src: str = read_source(srcpath)
    mod: Node = parse_source(src)
    # R64：与 stage0 同序做语法层脱糖（AST -> AST：lambda/genexp/推导式/装饰器/
    # map-filter/slice/big 折叠；desugar 组已并入 manifest 的 compiler 拼接）。
    desugar_module(mod, 0)  # R64：只做语法级脱糖；dataclass 归 lower 的类语义
    t1: float = time.perf_counter()
    lower_sync_opt_level()  # R61 M2：OPT_CFG[3] → lowering 档位（--opt=pipe 等，须在 lower 前）
    ir_handoff_begin()  # R68/R69：PYADAMAS_IR_HANDOFF/CANON_IR_TEXT → 交接与 .ir 落盘决策（每次重设；默认交接开）
    irtxt: str = lower_module_ir(mod, srcpath)
    if OPT_CFG[0] != "":
        # R57 T-OPT：把 lower 的每函数真实 vreg 尺寸（含幽灵 vreg）与 has_handlers
        # 交给 IR 框架（ir_optmeta.py）：新 vreg 编号从 C++ fn.vreg_ty.size() 起；
        # pass 的 handler 门禁与 C++ 逐函数一致（for 迭代老 setjmp 路径不置位）。
        # R61：env_slot/cells（闭包形态，can_inline/rewrite_direct_calls 判据）同机制交接。
        ir_set_opt_meta(lower_vreg_sizes(), lower_handler_flags(), lower_str_bytes(), lower_env_slots(), lower_cell_flags())
        irtxt = opt_apply(irtxt, OPT_CFG[0])
    irpath: str = outpath + ".ir"
    if canon_ir_text_on() == 1:  # R68：CANON_IR_TEXT=0 时生产路径不落 .ir（默认 1 保契约）
        fi = open(irpath, "w")
        fi.write(irtxt)
        fi.close()
    t2: float = time.perf_counter()
    # R59 T-SPEED：IR 文本快加载/源文本快扫在 pc_irfast.py（PC_IRFAST_ON=0 回退旧路径；.ir 仍照写）
    m: Module = ir_handoff_take(irtxt, irpath)  # R68：交接开时由 lower 池直构；否则等价旧路径
    # R39 G10：IR dump 不含 big 十进制池，由 lower 在进程内交出。
    m.bigs = lower_big_pool()
    # R46：IR dump 不含 imports 表，由 lower 的 pymod 管线在进程内交出
    #（import.module 的 imm 是池下标；asm 侧据此发 init/ready 符号地址）。
    m.imports = pymod_import_pool()
    # R50：IR dump 不含每函数 has_handlers（老 setjmp 函数），由 lower 在进程内
    # 交出——asm 的槽提升 hazard 判据靠它（与 stage0 regalloc 同口径）。
    m.handler_flags = lower_handler_flags()
    # R57 T-COV async：生成器/协程元数据（IR dump 不含）交给 asm：gen.new 的
    # n_slots/resume/frame_kind、gcrel 的槽种类、resume 函数的 gen 帧 ABI 标志。
    m.gen_meta = lower_gen_meta()
    m.gen_flags = lower_gen_func_flags()
    s: Src = irf_scan_src(read_text(srcpath)) if PC_IRFAST_ON == 1 else parse_ir_source(srcpath)
    # R42：类布局以 lower 的 CLASSES 为准（与 IR 的 field 偏移同一口径）。
    # parse_ir_source 的类字段/类型是对源码文本的重扫近似：R41 引入隐式字段
    # （__init__ 内 `self.x: T = v`）后，它的 external 启发式会把只在类里出现的
    # 名字误判成不可定型，追加到布局尾部；而 lower（AST 口径）按字典序定型。
    # 两边顺序漂移会让 asm 的 dtor/gcrel/named-slot 偏移与 IR field 偏移错位
    # （UMap.before、IrFn.* 等）：stage2 自举进程析构时 dec 到非堆值 -> SIGSEGV。
    if len(CLASSES) != len(s.cls_names):
        raise ValueError("canonical: class count mismatch: src=" +
                         str(len(s.cls_names)) + " lower=" + str(len(CLASSES)))
    ci0: int = 0
    while ci0 < len(s.cls_names):
        if CLASSES[ci0].name != s.cls_names[ci0]:
            raise ValueError("canonical: class order mismatch: " +
                             s.cls_names[ci0] + " vs " + CLASSES[ci0].name)
        # R55 cover2：asm 类元数据的字段名表只列**本类自有**字段（继承前缀的
        # 名字/偏移由运行期按 MRO 走基类元数据）；布局偏移仍按含前缀的下标算。
        s.cls_fields[ci0] = CLASSES[ci0].own_fields
        s.cls_field_tys[ci0] = CLASSES[ci0].own_field_tys
        s.cls_methods[ci0] = CLASSES[ci0].methods
        ci0 += 1
    m.srcpath = srcpath
    m.defnames = s.names
    m.deflines = s.lines
    build_class_meta(m, s)
    while len(CLASS_TYPE_NAMES) > 0:
        CLASS_TYPE_NAMES.pop()
    ci: int = 0
    while ci < len(m.cls_names):
        CLASS_TYPE_NAMES.append(m.cls_names[ci])
        ci += 1
    # R49：纯 Python 模块类（extern 类）在 IR 里只有类型名（无 class 行）：
    # 注册进 CLASS_TYPE_NAMES 让 asm 的槽类型分类按堆对象处理（stage0 口径）。
    cim: int = 0
    while cim < len(PM_C_NAME):
        CLASS_TYPE_NAMES.append(PM_C_NAME[cim])
        cim += 1
    if len(m.funcs) == 0:
        raise ValueError("canonical: no functions in IR")
    mark_env_funcs(m)
    apply_gen_meta(m)
    for f in m.funcs:
        analyze_func(m, f)
    txt: str = "\n".join(emit_module(m)) + "\n"
    fo = open(outpath, "w")
    fo.write(txt)
    fo.close()
    t3: float = time.perf_counter()
    if OPT_CFG[0] != "":
        sys.stderr.write(opt_report() + chr(10))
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
    em.build(mod)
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

# R57：--emit-level 档位契约（M3 前置）：o0 显式恒等；o2 fail-closed rc=3；未知取值 rc=2。
def emit_level_gate(args: list[str], start: int) -> int:
    i: int = start
    while i < len(args):
        if args[i] == "--emit-level=o2":
            sys.stderr.write("pa: --emit-level=o2 not ready (M2: pa -O2 pipeline absent; see docs/arch/122 §4 B1)" + chr(10))
            return 3
        elif args[i] != "--emit-level=o0":
            sys.stderr.write("unknown option: " + args[i] + chr(10))
            return 2
        i += 1
    return 0

def compile_dispatch(srcpath: str, outpath: str, stats: bool, mode: str) -> int:
    if mode == "canonical":
        return compile_canonical(srcpath, outpath, stats)
    if mode == "auto":
        try:
            return compile_canonical(srcpath, outpath, stats)
        except ValueError:
            pass  # lower 不支持该结构：回退 R29 native 后端（它可能也拒绝 -> exit 2）
    return compile_file(srcpath, outpath, stats)

def main() -> int:
    args: list[str] = sys.argv
    # R65 T-SPEED：单进程批量 canonical（<src> <out> 成对）；摊薄进程启动/运行期初始化，
    # 逐文件产物与单文件 CLI 逐字节一致（canonical harness 的预批处理用）。
    if len(args) >= 2 and args[1] == "batch":
        if len(args) < 4:
            sys.stderr.write("usage: pa_compiler batch <src.py> <out.s> [<src.py> <out.s> ...]\n")
            return 2
        bi: int = 2
        bfail: int = 0
        bn: int = 0
        while bi + 1 < len(args):
            brc: int = 0
            try:
                brc = compile_canonical(args[bi], args[bi + 1], False)
            except ValueError as eb:
                sys.stderr.write("batch: " + args[bi] + ": " + str(eb) + chr(10))
                brc = 2
            if brc != 0:
                bfail += 1
            bn += 1
            bi += 2
        if bfail != 0:
            sys.stderr.write("batch: failures=" + str(bfail) + " of " + str(bn) + chr(10))
            return 1
        return 0
    if len(args) < 3:
        sys.stderr.write("usage: pa_compiler <src.py> <out.s> [--stats] " +
                         "[--mode=native|canonical|auto] " +
                         "[--opt=fold|inline|licm|ifconv|ilv|bce|all|pipe|none] " +
                         "[--opt-level=1|2] [--opt-report] [--opt-strict] [--emit-level=o0|o2]\n" +
                         "       pa_compiler batch <src.py> <out.s> [<src.py> <out.s> ...]\n")
        return 2
    srcpath: str = args[1]
