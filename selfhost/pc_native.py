# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：pc_native.py —— selfhost/pa_compiler.py 第 2/3 段（原行 373-1444，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：pc_base.py → pc_native.py → pa_compiler.py（编译器拼合层的驱动尾段）（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
class Native:
    text: list[str]
    fnorder: list[str]
    fnsyms: dict[str, str]
    sigs: dict[str, FnSig]
    labeln: int
    cstrs: list[str]
    fconsts: list[str]
    need_signflag: bool
    def __init__(self) -> None:
        self.text = []
        self.fnorder = []
        self.fnsyms = {}
        self.sigs = {}
        self.labeln = 0
        self.cstrs = []
        self.fconsts = []
        self.need_signflag = False

    def new_label(self) -> str:
        self.labeln += 1
        return ".Lpa" + str(self.labeln)

    def slot_off(self, idx: int) -> str:
        return "-" + str(8 * (idx + 1)) + "(%rbp)"

    def add_cstr(self, s: str) -> int:
        self.cstrs.append(s)
        return len(self.cstrs) - 1

    def add_fconst(self, s: str) -> int:
        self.fconsts.append(float_asm_text(s))
        return len(self.fconsts) - 1

    def alloc_local(self, ctx: Ctx, name: str) -> int:
        if name in ctx.locals:
            return ctx.locals[name]
        idx: int = ctx.nslots
        ctx.locals[name] = idx
        ctx.nslots += 1
        return idx

    def local_slot(self, ctx: Ctx, name: str) -> int:
        if name in ctx.locals:
            return ctx.locals[name]
        unsup("unknown local: " + name)
        return 0

    def var_type(self, ctx: Ctx, name: str) -> str:
        if not (name in ctx.types):
            unsup("variable used before it is typed: " + name)
        return ctx.types[name]

    def temp_open(self, ctx: Ctx) -> int:
        idx: int = ctx.nslots + ctx.cur
        ctx.cur += 1
        if ctx.cur > ctx.maxtemp:
            ctx.maxtemp = ctx.cur
        return idx

    def temp_close(self, ctx: Ctx) -> None:
        ctx.cur -= 1

    def emit(self, ctx: Ctx, line: str) -> None:
        ctx.body.append(line)

    def store_reg(self, ctx: Ctx, t: str, slot: int) -> None:
        if t == "float":
            self.emit(ctx, "\tmovsd %xmm0, " + self.slot_off(slot))
        else:
            self.emit(ctx, "\tmovq %rax, " + self.slot_off(slot))

    # ---- 局部变量预扫描：先定槽位，tempidx 才稳定 ----
    def collect_locals(self, ctx: Ctx, stmts: list[Node]) -> None:
        for st in stmts:
            if st.kind == "LABELED":
                tg: list[Node] = grp(st, "target:")
                if tg[0].kind == "LEAF" and tg[0].head[0:5] == "Name(":
                    self.alloc_local(ctx, name_of(tg[0]))
            elif st.kind == "IF":
                for g in st.groups:
                    if g.label != "branch(test):":
                        self.collect_locals(ctx, g.kids)
            elif st.kind == "WHILE":
                self.collect_locals(ctx, grp(st, "body:"))
            elif st.kind == "FOR":
                tg2: list[Node] = grp(st, "target:")
                if tg2[0].kind == "LEAF" and tg2[0].head[0:5] == "Name(":
                    self.alloc_local(ctx, name_of(tg2[0]))
                self.collect_locals(ctx, grp(st, "body:"))

    # ---- 表达式：结果在 %rax（int/str/list/bool）或 %xmm0（float）；返回静态类型 ----
    def gen_expr(self, ctx: Ctx, n: Node) -> str:
        if n.kind == "LEAF":
            if n.head[0:5] == "Name(":
                nm: str = leaf_name(n)
                if nm == "True":
                    self.emit(ctx, "\tmovl $1, %eax")
                    return "int"
                if nm == "False":
                    self.emit(ctx, "\txorl %eax, %eax")
                    return "int"
                if nm == "None":
                    self.emit(ctx, "\txorl %eax, %eax")
                    return "none"
                t: str = self.var_type(ctx, nm)
                idx: int = self.local_slot(ctx, nm)
                if t == "float":
                    self.emit(ctx, "\tmovsd " + self.slot_off(idx) + ", %xmm0")
                else:
                    self.emit(ctx, "\tmovq " + self.slot_off(idx) + ", %rax")
                return t
            if n.head[0:9] == "Constant(":
                k: str = const_kind(leaf_name(n))
                if k == "str":
                    txt: str = str_const_value(n)
                    ci: int = self.add_cstr(txt)
                    self.emit(ctx, "\tleaq .LpaC" + str(ci) + "(%rip), %rdi")
                    self.emit(ctx, "\tcall pa_str_from_cstr")
                    return "str"
                if k == "float":
                    fi: int = self.add_fconst(leaf_name(n))
                    self.emit(ctx, "\tmovsd .LpaF" + str(fi) + "(%rip), %xmm0")
                    return "float"
                v: int = int_const(n)
                if v >= -2147483648 and v <= 2147483647:
                    self.emit(ctx, "\tmovq $" + str(v) + ", %rax")
                else:
                    self.emit(ctx, "\tmovabsq $" + str(v) + ", %rax")
                return "int"
            unsup("expr leaf " + n.head)
            return "int"
        if n.kind == "BIN":
            op: str = head_args(n.head)
            if n.head[0:6] == "BinOp(":
                return self.gen_binop(ctx, op, n.kids[0], n.kids[1])
            if n.head[0:8] == "UnaryOp(":
                return self.gen_unary(ctx, op, n.kids[0])
            if n.head == "Subscript":
                return self.gen_subscript(ctx, n)
            if n.head[0:7] == "BoolOp(":
                # CPython 的 and/or 返回操作数本身的「值语义」本后端不建模：
                # 只有 bool 上下文（bool 返回、bool 形参、bool 变量赋值）经
                # gen_bool_value 物化成 0/1；这里作为普通值使用一律 fail-closed。
                unsup("and/or used as a value (only in bool context)")
            if n.head[0:11] == "Attribute(.":
                aname2: str = n.head[11:len(n.head) - 1]
                if len(n.kids) == 1 and n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(sys)":
                    return self.gen_sys_attr(ctx, aname2)
                unsup("attribute ." + aname2 + " used as a value (only statement form)")
            unsup("expr bin " + n.head)
            return "int"
        if n.kind == "CMP":
            return self.gen_compare_val(ctx, n)
        if n.kind == "CALL":
            return self.gen_call(ctx, n)
        if n.kind == "SEQ" and n.head == "List":
            return self.gen_list(ctx, n)
        unsup("expression kind " + n.kind + " (" + n.head + ")")
        return "int"

    def gen_unary(self, ctx: Ctx, op: str, kid: Node) -> str:
        if op == "+":
            return self.gen_expr(ctx, kid)
        if op == "-":
            t: str = self.gen_expr(ctx, kid)
            if t == "int":
                self.emit(ctx, "\tnegq %rax")
                return "int"
            if t == "float":
                self.need_signflag = True
                self.emit(ctx, "\tmovq .LpaSign(%rip), %xmm1")
                self.emit(ctx, "\txorpd %xmm1, %xmm0")
                return "float"
            unsup("unary - on " + t)
        if op == "not":
            t = self.gen_expr(ctx, kid)
            if t == "float":
                self.emit(ctx, "\txorpd %xmm1, %xmm1")
                self.emit(ctx, "\tucomisd %xmm1, %xmm0")
                self.emit(ctx, "\tsete %al")
                self.emit(ctx, "\tsetnp %cl")
                self.emit(ctx, "\tandb %cl, %al")
                self.emit(ctx, "\tmovzbq %al, %rax")
                return "bool"
            if t == "int" or t == "bool":
                self.emit(ctx, "\ttestq %rax, %rax")
                self.emit(ctx, "\tsete %al")
                self.emit(ctx, "\tmovzbq %al, %rax")
                return "bool"
            if t == "str" or t == "list[int]":
                self.emit(ctx, "\tmovq (%rax), %rax")
                self.emit(ctx, "\ttestq %rax, %rax")
                self.emit(ctx, "\tsete %al")
                self.emit(ctx, "\tmovzbq %al, %rax")
                return "bool"
            unsup("unary not on " + t)
        unsup("unary op " + op)
        return "int"

    def gen_bool_value(self, ctx: Ctx, n: Node) -> str:
        # bool 上下文里把 and/or 物化成 0/1（CPython 的值语义不建模，见 gen_expr）。
        if n.kind == "BIN" and n.head[0:7] == "BoolOp(":
            lt2: str = self.new_label()
            lf2: str = self.new_label()
            ld2: str = self.new_label()
            self.gen_cond(ctx, n, lt2, lf2)
            self.emit(ctx, lt2 + ":")
            self.emit(ctx, "\tmovl $1, %eax")
            self.emit(ctx, "\tjmp " + ld2)
            self.emit(ctx, lf2 + ":")
            self.emit(ctx, "\txorl %eax, %eax")
            self.emit(ctx, ld2 + ":")
            return "bool"
        return self.gen_expr(ctx, n)

    def gen_binop(self, ctx: Ctx, op: str, left: Node, right: Node) -> str:
        t: int = self.temp_open(ctx)
        lt: str = self.gen_expr(ctx, left)
        self.store_reg(ctx, lt, t)
        rt: str = self.gen_expr(ctx, right)
        res: str = "int"
        if op == "+" and lt == "str" and rt == "str":
            self.emit(ctx, "\tmovq " + self.slot_off(t) + ", %rdi")
            self.emit(ctx, "\tmovq %rax, %rsi")
            self.emit(ctx, "\tcall pa_str_concat")
            res = "str"
        elif lt == "int" and rt == "int" and op != "/":
            self.apply_binop(ctx, op, t)
            res = "int"
        elif is_num(lt) and is_num(rt):
            # 浮点路径：先把右值（%rax）转进 %xmm0，再取左值 -> %xmm1（顺序不能反：
            # 左值 int 需要借 %rax，会覆盖右值）
            if rt == "int":
                self.emit(ctx, "\tcvtsi2sdq %rax, %xmm0")
            if lt == "float":
                self.emit(ctx, "\tmovsd " + self.slot_off(t) + ", %xmm1")
            else:
                self.emit(ctx, "\tmovq " + self.slot_off(t) + ", %rax")
                self.emit(ctx, "\tcvtsi2sdq %rax, %xmm1")
            if op == "+":
                self.emit(ctx, "\taddsd %xmm0, %xmm1")
            elif op == "-":
                self.emit(ctx, "\tsubsd %xmm0, %xmm1")
            elif op == "*":
                self.emit(ctx, "\tmulsd %xmm0, %xmm1")
            elif op == "/":
                self.emit(ctx, "\tdivsd %xmm0, %xmm1")
            else:
                unsup("float binary op " + op)
            self.emit(ctx, "\tmovsd %xmm1, %xmm0")
            res = "float"
        else:
            unsup("binary op " + op + " on " + lt + " / " + rt)
        self.temp_close(ctx)
        return res

    def apply_binop(self, ctx: Ctx, op: str, t: int) -> None:
        # 左值在槽 t，右值在 %rax；结果回 %rax（int 语义）
        if op == "+":
            self.emit(ctx, "\tmovq " + self.slot_off(t) + ", %rcx")
            self.emit(ctx, "\taddq %rcx, %rax")
            return
        if op == "*":
            self.emit(ctx, "\tmovq " + self.slot_off(t) + ", %rcx")
            self.emit(ctx, "\timulq %rcx, %rax")
            return
        if op == "-":
            self.emit(ctx, "\tmovq " + self.slot_off(t) + ", %rcx")
            self.emit(ctx, "\tsubq %rax, %rcx")
            self.emit(ctx, "\tmovq %rcx, %rax")
            return
        if op == "//":
            self.emit(ctx, "\tmovq %rax, %r8")
            self.emit(ctx, "\tmovq " + self.slot_off(t) + ", %rax")
            self.emit(ctx, "\ttestq %r8, %r8")
            z1: str = self.new_label()
            self.emit(ctx, "\tjne " + z1)
            self.emit(ctx, "\tcall pa_panic_div0")
            self.emit(ctx, z1 + ":")
            self.emit(ctx, "\tcmpq $-1, %r8")
            m1: str = self.new_label()
            self.emit(ctx, "\tjne " + m1)
            self.emit(ctx, "\tmovabsq $0x8000000000000000, %rcx")
            self.emit(ctx, "\tcmpq %rcx, %rax")
            self.emit(ctx, "\tjne " + m1)
            self.emit(ctx, "\tcall pa_panic_overflow")
            self.emit(ctx, m1 + ":")
            self.emit(ctx, "\tcqto")
            self.emit(ctx, "\tidivq %r8")
            self.emit(ctx, "\ttestq %rdx, %rdx")
            d1: str = self.new_label()
            self.emit(ctx, "\tje " + d1)
            self.emit(ctx, "\txorq %r8, %rdx")
            self.emit(ctx, "\tjns " + d1)
            self.emit(ctx, "\tsubq $1, %rax")
            self.emit(ctx, d1 + ":")
            return
        if op == "%":
            self.emit(ctx, "\tmovq %rax, %r8")
            self.emit(ctx, "\tmovq " + self.slot_off(t) + ", %rax")
            self.emit(ctx, "\ttestq %r8, %r8")
            z2: str = self.new_label()
            self.emit(ctx, "\tjne " + z2)
            self.emit(ctx, "\tcall pa_panic_div0")
            self.emit(ctx, z2 + ":")
            self.emit(ctx, "\tcmpq $-1, %r8")
            m2: str = self.new_label()
            self.emit(ctx, "\tjne " + m2)
            self.emit(ctx, "\tmovabsq $0x8000000000000000, %rcx")
            self.emit(ctx, "\tcmpq %rcx, %rax")
            self.emit(ctx, "\tjne " + m2)
            self.emit(ctx, "\tcall pa_panic_overflow")
            self.emit(ctx, m2 + ":")
            self.emit(ctx, "\tcqto")
            self.emit(ctx, "\tidivq %r8")
            self.emit(ctx, "\tmovq %rdx, %rax")
            self.emit(ctx, "\ttestq %rax, %rax")
            d2: str = self.new_label()
            self.emit(ctx, "\tje " + d2)
            self.emit(ctx, "\tmovq %rax, %rdx")
            self.emit(ctx, "\txorq %r8, %rdx")
            self.emit(ctx, "\tjns " + d2)
            self.emit(ctx, "\taddq %r8, %rax")
            self.emit(ctx, d2 + ":")
            return
        unsup("binary op " + op)

    # 左值（槽 t）→ %xmm1；右值类型 rt 已在 %rax/%xmm0
    def float_operands(self, ctx: Ctx, t: int, lt: str, rt: str) -> None:
        # 右值在 %rax/%xmm0；先转右值（int 需要 %rax），再取左值，避免覆盖。
        if rt == "int":
            self.emit(ctx, "\tcvtsi2sdq %rax, %xmm0")
        if lt == "float":
            self.emit(ctx, "\tmovsd " + self.slot_off(t) + ", %xmm1")
        else:
            self.emit(ctx, "\tmovq " + self.slot_off(t) + ", %rax")
            self.emit(ctx, "\tcvtsi2sdq %rax, %xmm1")

    def cmp_jcc(self, op: str) -> str:
        if op == "==":
            return "je"
        if op == "!=":
            return "jne"
        if op == "<":
            return "jl"
        if op == "<=":
            return "jle"
        if op == ">":
            return "jg"
        if op == ">=":
            return "jge"
        unsup("comparison op " + op)
        return "je"

    def invert_jcc(self, jcc: str) -> str:
        if jcc == "je":
            return "jne"
        if jcc == "jne":
            return "je"
        if jcc == "jl":
            return "jge"
        if jcc == "jle":
            return "jg"
        if jcc == "jg":
            return "jle"
        if jcc == "jge":
            return "jl"
        unsup("cannot invert " + jcc)
        return "je"

    def cmp_prepare(self, ctx: Ctx, n: Node) -> CmpRes:
        if len(n.labels) != 1 or len(n.kids) != 2:
            unsup("chained comparison")
        r: CmpRes = CmpRes()
        r.slot = self.temp_open(ctx)
        r.lt = self.gen_expr(ctx, n.kids[0])
        self.store_reg(ctx, r.lt, r.slot)
        r.rt = self.gen_expr(ctx, n.kids[1])
        if r.lt == "bool":
            r.lt = "int"
        if r.rt == "bool":
            r.rt = "int"
        if is_num(r.lt) and is_num(r.rt):
            return r
        if r.lt == "str" and r.rt == "str":
            return r
        unsup("comparison on " + r.lt + " / " + r.rt)
        return r

    # 生成比较结果值（%rax = 0/1）
    def gen_compare_val(self, ctx: Ctx, n: Node) -> str:
        r: CmpRes = self.cmp_prepare(ctx, n)
        op: str = n.labels[0]
        if r.lt == "int" and r.rt == "int":
            self.emit(ctx, "\tmovq " + self.slot_off(r.slot) + ", %rcx")
            self.emit(ctx, "\tcmpq %rax, %rcx")
            jcc: str = self.cmp_jcc(op)
            ltrue: str = self.new_label()
            ldone: str = self.new_label()
            self.emit(ctx, "\t" + jcc + " " + ltrue)
            self.emit(ctx, "\txorl %eax, %eax")
            self.emit(ctx, "\tjmp " + ldone)
            self.emit(ctx, ltrue + ":")
            self.emit(ctx, "\tmovl $1, %eax")
            self.emit(ctx, ldone + ":")
        elif r.lt == "str" and r.rt == "str":
            self.gen_str_cmp_value(ctx, r, op)
        else:
            self.float_operands(ctx, r.slot, r.lt, r.rt)
            if op == "==":
                self.emit(ctx, "\tucomisd %xmm0, %xmm1")
                self.emit(ctx, "\tsetnp %al")
                self.emit(ctx, "\tsete %cl")
                self.emit(ctx, "\tandb %cl, %al")
            elif op == "!=":
                self.emit(ctx, "\tucomisd %xmm0, %xmm1")
                self.emit(ctx, "\tsetp %al")
                self.emit(ctx, "\tsetne %cl")
                self.emit(ctx, "\torb %cl, %al")
            elif op == "<":
                self.emit(ctx, "\tucomisd %xmm0, %xmm1")
                self.emit(ctx, "\tsetb %al")
                self.emit(ctx, "\tsetnp %cl")
                self.emit(ctx, "\tandb %cl, %al")
            elif op == "<=":
                self.emit(ctx, "\tucomisd %xmm0, %xmm1")
                self.emit(ctx, "\tsetbe %al")
                self.emit(ctx, "\tsetnp %cl")
                self.emit(ctx, "\tandb %cl, %al")
            elif op == ">":
                self.emit(ctx, "\tucomisd %xmm1, %xmm0")
                self.emit(ctx, "\tsetb %al")
                self.emit(ctx, "\tsetnp %cl")
                self.emit(ctx, "\tandb %cl, %al")
            elif op == ">=":
                self.emit(ctx, "\tucomisd %xmm1, %xmm0")
                self.emit(ctx, "\tsetbe %al")
                self.emit(ctx, "\tsetnp %cl")
                self.emit(ctx, "\tandb %cl, %al")
            else:
                unsup("comparison op " + op)
            self.emit(ctx, "\tmovzbq %al, %rax")
        self.temp_close(ctx)
        return "bool"

    # str 比较：相等走 pa_str_eq，字典序走 pa_str_cmp。
    def gen_str_cmp_value(self, ctx: Ctx, r: CmpRes, op: str) -> None:
        self.emit(ctx, "\tmovq " + self.slot_off(r.slot) + ", %rdi")
        self.emit(ctx, "\tmovq %rax, %rsi")
        if op == "==" or op == "!=":
            self.emit(ctx, "\tcall pa_str_eq")
            self.emit(ctx, "\ttestq %rax, %rax")
            if op == "==":
                self.emit(ctx, "\tsetne %al")
            else:
                self.emit(ctx, "\tsete %al")
        else:
            self.emit(ctx, "\tcall pa_str_cmp")
            self.emit(ctx, "\tcmpq $0, %rax")
            if op == "<":
                self.emit(ctx, "\tsetl %al")
            elif op == "<=":
                self.emit(ctx, "\tsetle %al")
            elif op == ">":
                self.emit(ctx, "\tsetg %al")
            elif op == ">=":
                self.emit(ctx, "\tsetge %al")
            else:
                unsup("str comparison op " + op)
        self.emit(ctx, "\tmovzbq %al, %rax")

    def gen_str_cmp_branch(self, ctx: Ctx, r: CmpRes, op: str, tl: str, fl: str) -> None:
        self.emit(ctx, "\tmovq " + self.slot_off(r.slot) + ", %rdi")
        self.emit(ctx, "\tmovq %rax, %rsi")
        if op == "==" or op == "!=":
            self.emit(ctx, "\tcall pa_str_eq")
            self.emit(ctx, "\ttestq %rax, %rax")
            if op == "==":
                if tl != "":
                    self.emit(ctx, "\tjne " + tl)
                    if fl != "":
                        self.emit(ctx, "\tjmp " + fl)
                else:
                    self.emit(ctx, "\tje " + fl)
            else:
                if tl != "":
                    self.emit(ctx, "\tje " + tl)
                    if fl != "":
                        self.emit(ctx, "\tjmp " + fl)
                else:
                    self.emit(ctx, "\tjne " + fl)
            return
        self.emit(ctx, "\tcall pa_str_cmp")
        self.emit(ctx, "\tcmpq $0, %rax")
        jcc2: str = self.cmp_jcc(op)
        if tl != "":
            self.emit(ctx, "\t" + jcc2 + " " + tl)
            if fl != "":
                self.emit(ctx, "\tjmp " + fl)
        else:
            inv2: str = self.invert_jcc(jcc2)
            self.emit(ctx, "\t" + inv2 + " " + fl)

    def float_cmp_setup(self, ctx: Ctx, r: CmpRes) -> None:
        self.float_operands(ctx, r.slot, r.lt, r.rt)

    # 比较分支：tl/fl 两个目标都非空
    def gen_compare_branch(self, ctx: Ctx, n: Node, tl: str, fl: str) -> None:
        r: CmpRes = self.cmp_prepare(ctx, n)
        op: str = n.labels[0]
        if r.lt == "int" and r.rt == "int":
            self.emit(ctx, "\tmovq " + self.slot_off(r.slot) + ", %rcx")
            self.emit(ctx, "\tcmpq %rax, %rcx")
            jcc: str = self.cmp_jcc(op)
            if tl != "":
                self.emit(ctx, "\t" + jcc + " " + tl)
                if fl != "":
                    self.emit(ctx, "\tjmp " + fl)
            else:
                inv: str = self.invert_jcc(jcc)
                self.emit(ctx, "\t" + inv + " " + fl)
        elif r.lt == "str" and r.rt == "str":
            self.gen_str_cmp_branch(ctx, r, op, tl, fl)
        else:
            self.float_cmp_setup(ctx, r)
            if op == "==":
                self.emit(ctx, "\tucomisd %xmm0, %xmm1")
                self.emit(ctx, "\tjp " + fl)
                self.emit(ctx, "\tje " + tl)
                self.emit(ctx, "\tjmp " + fl)
            elif op == "!=":
                self.emit(ctx, "\tucomisd %xmm0, %xmm1")
                self.emit(ctx, "\tjp " + tl)
                self.emit(ctx, "\tjne " + tl)
                self.emit(ctx, "\tjmp " + fl)
            elif op == "<":
                self.emit(ctx, "\tucomisd %xmm0, %xmm1")
                self.emit(ctx, "\tjp " + fl)
                self.emit(ctx, "\tjb " + tl)
                self.emit(ctx, "\tjmp " + fl)
            elif op == "<=":
                self.emit(ctx, "\tucomisd %xmm0, %xmm1")
                self.emit(ctx, "\tjp " + fl)
                self.emit(ctx, "\tjbe " + tl)
                self.emit(ctx, "\tjmp " + fl)
            elif op == ">":
                self.emit(ctx, "\tucomisd %xmm1, %xmm0")
                self.emit(ctx, "\tjp " + fl)
                self.emit(ctx, "\tjb " + tl)
                self.emit(ctx, "\tjmp " + fl)
            elif op == ">=":
                self.emit(ctx, "\tucomisd %xmm1, %xmm0")
                self.emit(ctx, "\tjp " + fl)
                self.emit(ctx, "\tjbe " + tl)
                self.emit(ctx, "\tjmp " + fl)
            else:
                unsup("comparison op " + op)
        self.temp_close(ctx)

    # ---- R33：运行期 I/O / str 数据面（直调 runtime 导出符号，本后端不做 RC） ----
    def gen_sys_attr(self, ctx: Ctx, aname: str) -> str:
        if aname == "argv":
            self.emit(ctx, "\tcall pa_sys_argv")
            return "list[str]"
        if aname == "stdout":
            self.emit(ctx, "\tmovq $1, %rdi")
            self.emit(ctx, "\tcall pa_sys_stream")
            return "file"
        if aname == "stderr":
            self.emit(ctx, "\tmovq $2, %rdi")
            self.emit(ctx, "\tcall pa_sys_stream")
            return "file"
        unsup("sys." + aname)
        return "none"

    def is_empty_list_lit(self, n: Node) -> bool:
        if n.kind == "SEQ" and n.head == "List" and len(n.kids) == 0:
            return True
        return False

    def gen_empty_list_typed(self, ctx: Ctx, ty: str) -> None:
        # 空列表字面量在 AnnAssign/已定型赋值下按目标元素类型建表：
        # list[int] -> elem_kind 0（全非堆）；list[str] -> elem_kind 1（全堆）。
        self.emit(ctx, "\tmovq $0, %rdi")
        if ty == "list[str]":
            self.emit(ctx, "\tmovq $1, %rsi")
        else:
            self.emit(ctx, "\txorl %esi, %esi")
        self.emit(ctx, "\tcall pa_list_new")

    def gen_subscript(self, ctx: Ctx, n: Node) -> str:
        if len(n.kids) != 2:
            unsup("subscript form")
        sub: Node = n.kids[1]
        if sub.kind == "LABELED" and sub.head == "Slice":
            return self.gen_slice(ctx, n.kids[0], sub)
        bt: str = self.gen_expr(ctx, n.kids[0])
        if bt != "list[int]" and bt != "list[str]" and bt != "str":
            unsup("subscript on " + bt + " (only list[int]/list[str]/str)")
        t: int = self.temp_open(ctx)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(t))
        it: str = self.gen_expr(ctx, sub)
        if it != "int":
            unsup("index must be int, got " + it)
        self.emit(ctx, "\tmovq " + self.slot_off(t) + ", %rdi")
        self.emit(ctx, "\tmovq %rax, %rsi")
        if bt == "str":
            self.emit(ctx, "\tcall pa_str_char_at")
            self.temp_close(ctx)
            return "str"
        self.emit(ctx, "\tcall pa_list_get")
        self.temp_close(ctx)
        if bt == "list[str]":
            return "str"
        return "int"

    def gen_slice(self, ctx: Ctx, base: Node, sl: Node) -> str:
        # s[a:b:c]：缺省边界用 INT64_MIN 哨兵（runtime slice_bounds 的口径）。
        bt: str = self.gen_expr(ctx, base)
        if bt != "str" and bt != "list[int]" and bt != "list[str]":
            unsup("slice on " + bt)
        tb: int = self.temp_open(ctx)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(tb))
        slots: list[int] = []
        labs: list[str] = ["lower:", "upper:", "step:"]
        i: int = 0
        while i < 3:
            ks: list[Node] = maybe_grp(sl, labs[i])
            if len(ks) == 0:
                slots.append(-1)
            else:
                vt: str = self.gen_expr(ctx, ks[0])
                if vt != "int":
                    unsup("slice bound must be int, got " + vt)
                ts: int = self.temp_open(ctx)
                self.emit(ctx, "\tmovq %rax, " + self.slot_off(ts))
                slots.append(ts)
            i += 1
        self.emit(ctx, "\tmovq " + self.slot_off(tb) + ", %rdi")
        regs: list[str] = ["%rsi", "%rdx", "%rcx"]
        i = 0
        while i < 3:
            if slots[i] >= 0:
                self.emit(ctx, "\tmovq " + self.slot_off(slots[i]) + ", " + regs[i])
            elif i == 2:
                self.emit(ctx, "\tmovq $1, %rcx")
            else:
                self.emit(ctx, "\tmovabsq $0x8000000000000000, " + regs[i])
            i += 1
        if bt == "str":
            self.emit(ctx, "\tcall pa_str_slice")
        else:
            self.emit(ctx, "\tcall pa_list_slice")
        i = 0
        while i < len(slots):
            if slots[i] >= 0:
                self.temp_close(ctx)
            i += 1
        self.temp_close(ctx)
        return bt

    def gen_list(self, ctx: Ctx, n: Node) -> str:
        # 列表字面量：元素类型由首个元素决定（int -> list[int]、str -> list[str]）。
        # 空字面量默认 list[int]；AnnAssign/已定型赋值下的空 list[str] 走
        # gen_empty_list_typed（见 store_target/gen_stmt）。
        cnt: int = len(n.kids)
        if cnt == 0:
            self.emit(ctx, "\tmovq $0, %rdi")
            self.emit(ctx, "\txorl %esi, %esi")
            self.emit(ctx, "\tcall pa_list_new")
            return "list[int]"
        e0: str = self.gen_expr(ctx, n.kids[0])
        kind: str = "list[int]"
        ekind: int = 0
        hkind: int = 0
        want_el: str = "int"
        if e0 == "str":
            kind = "list[str]"
            ekind = 1
            hkind = 1
            want_el = "str"
        elif e0 != "int":
            unsup("list literal element type " + e0)
        te: int = self.temp_open(ctx)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(te))
        self.emit(ctx, "\tmovq $" + str(cnt) + ", %rdi")
        self.emit(ctx, "\tmovq $" + str(ekind) + ", %rsi")
        self.emit(ctx, "\tcall pa_list_new")
        tl: int = self.temp_open(ctx)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(tl))
        i: int = 0
        while i < cnt:
            if i == 0:
                self.emit(ctx, "\tmovq " + self.slot_off(te) + ", %rsi")
            else:
                et: str = self.gen_expr(ctx, n.kids[i])
                if et != want_el:
                    unsup("list literal element type " + et + " (want " + want_el + ")")
                self.emit(ctx, "\tmovq %rax, %rsi")
            self.emit(ctx, "\tmovq " + self.slot_off(tl) + ", %rdi")
            self.emit(ctx, "\tmovq $" + str(hkind) + ", %rdx")
            self.emit(ctx, "\tcall pa_list_append")
            i += 1
        self.emit(ctx, "\tmovq " + self.slot_off(tl) + ", %rax")
        self.temp_close(ctx)
        self.temp_close(ctx)
        return kind

    def gen_call(self, ctx: Ctx, n: Node) -> str:
        fk: list[Node] = grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        kws: list[str] = []
        kwv: list[Node] = []
        i: int = 0
        while i < len(n.groups):
            lab: str = n.groups[i].label
            if lab[0:10] == "keyword **":
                unsup("keyword ** arguments")
            if lab[0:8] == "keyword ":
                kws.append(lab[8:len(lab) - 1])
                kwv.append(n.groups[i].kids[0])
            i += 1
        fnode: Node = fk[0]
        if fnode.kind == "BIN" and fnode.head[0:11] == "Attribute(.":
            aname: str = fnode.head[11:len(fnode.head) - 1]
            recv: Node = fnode.kids[0]
            if len(kws) > 0:
                unsup("keyword arguments to method ." + aname)
            if aname == "exit" and recv.kind == "LEAF" and recv.head == "Name(sys)":
                if len(args) != 1:
                    unsup("sys.exit takes exactly 1 argument")
                xt: str = self.gen_expr(ctx, args[0])
                if xt != "int":
                    unsup("sys.exit(" + xt + ")")
                self.emit(ctx, "\tmovq %rax, %rdi")
                self.emit(ctx, "\tcall pa_sys_exit")
                return "none"
            return self.gen_method_call(ctx, aname, recv, args)
        if fnode.kind != "LEAF" or fnode.head[0:5] != "Name(":
            unsup("indirect call")
        fname: str = leaf_name(fnode)
        if fname == "open":
            return self.gen_open(ctx, args, kws, kwv)
        if len(kws) > 0:
            unsup("keyword arguments to " + fname)
        if fname == "ord":
            if len(args) != 1:
                unsup("ord takes exactly 1 argument")
            ot: str = self.gen_expr(ctx, args[0])
            if ot != "str":
                unsup("ord(" + ot + ")")
            self.emit(ctx, "\tmovq %rax, %rdi")
            self.emit(ctx, "\tcall pa_ord")
            return "int"
        if fname == "chr":
            if len(args) != 1:
                unsup("chr takes exactly 1 argument")
            ct: str = self.gen_expr(ctx, args[0])
            if ct != "int":
                unsup("chr(" + ct + ")")
            self.emit(ctx, "\tmovq %rax, %rdi")
            self.emit(ctx, "\tcall pa_chr")
            return "str"
        if fname == "print":
            self.gen_print(ctx, args)
            return "none"
        if fname == "len":
            if len(args) != 1:
                unsup("len takes exactly 1 argument")
            t2: str = self.gen_expr(ctx, args[0])
            if t2 != "list[int]" and t2 != "list[str]" and t2 != "str":
                unsup("len of " + t2)
            self.emit(ctx, "\tmovq (%rax), %rax")
            return "int"
        if fname == "str":
            if len(args) != 1:
                unsup("str takes exactly 1 argument")
            t3: str = self.gen_expr(ctx, args[0])
            if t3 == "str":
                return "str"
            if t3 == "int":
                self.emit(ctx, "\tmovq %rax, %rdi")
                self.emit(ctx, "\tcall pa_str_from_i64")
                return "str"
            if t3 == "float":
                self.emit(ctx, "\tcall pa_str_from_f64")
                return "str"
            unsup("str(" + t3 + ")")
        if fname == "int":
            if len(args) != 1:
                unsup("int takes exactly 1 argument")
            t4: str = self.gen_expr(ctx, args[0])
            if t4 == "int":
                return "int"
            if t4 == "float":
                # int(float)：cvttsd2si 对 NaN/越界给 INT64_MIN 哨兵；排除恰好 -2^63 后
                # 调 runtime 的域检查（异常类型/退出码与 stage0、CPython 一致）。
                self.emit(ctx, "\tcvttsd2siq %xmm0, %rax")
                self.emit(ctx, "\tmovabsq $0x8000000000000000, %rcx")
                self.emit(ctx, "\tcmpq %rcx, %rax")
                fok: str = self.new_label()
                self.emit(ctx, "\tjne " + fok)
                self.emit(ctx, "\tmovabsq $0xc3e0000000000000, %rcx")
                self.emit(ctx, "\tmovq %rcx, %xmm1")
                self.emit(ctx, "\tucomisd %xmm1, %xmm0")
                self.emit(ctx, "\tje " + fok)
                self.emit(ctx, "\tcall pa_int_from_f64_check")
                self.emit(ctx, fok + ":")
                return "int"
            unsup("int(" + t4 + ")")
        if fname == "float":
            if len(args) != 1:
                unsup("float takes exactly 1 argument")
            t5: str = self.gen_expr(ctx, args[0])
            if t5 == "float":
                return "float"
            if t5 == "int":
                self.emit(ctx, "\tcvtsi2sdq %rax, %xmm0")
                return "float"
            unsup("float(" + t5 + ")")
        if fname == "range":
            unsup("range() outside a for-loop")
        if not (fname in self.sigs):
            unsup("call to unknown/builtin function: " + fname)
        return self.gen_user_call(ctx, fname, args)

    def gen_method_call(self, ctx: Ctx, aname: str, recv: Node, args: list[Node]) -> str:
        # 接收者已按 Python 求值顺序先算（结果在 %rax），再分派到 list/file/str。
        rt: str = self.gen_expr(ctx, recv)
        if rt == "list[int]" or rt == "list[str]":
            if aname != "append":
                unsup("list method ." + aname)
            if len(args) != 1:
                unsup("list.append takes exactly 1 argument")
            want: str = "int"
            hk: int = 0
            if rt == "list[str]":
                want = "str"
                hk = 1
            t: int = self.temp_open(ctx)
            self.emit(ctx, "\tmovq %rax, " + self.slot_off(t))
            vt: str = self.gen_expr(ctx, args[0])
            if vt != want:
                unsup("append value must be " + want + ", got " + vt)
            self.emit(ctx, "\tmovq " + self.slot_off(t) + ", %rdi")
            self.emit(ctx, "\tmovq %rax, %rsi")
            self.emit(ctx, "\tmovq $" + str(hk) + ", %rdx")
            self.emit(ctx, "\tcall pa_list_append")
            self.temp_close(ctx)
            return "none"
        if rt == "file":
            return self.gen_file_method(ctx, aname, args)
        if rt == "str":
            return self.gen_str_method(ctx, aname, args)
        unsup("method ." + aname + " on " + rt)
        return "none"

    def gen_file_method(self, ctx: Ctx, aname: str, args: list[Node]) -> str:
        # 进入时接收者（PyAdamasFile*）在 %rax；先落临时槽，再按序求值实参。
        t: int = self.temp_open(ctx)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(t))
        if aname == "read" or aname == "readline":
            if len(args) != 0:
                # 不带 size 的 read()/readline() 与 CPython 逐字节一致；带 size 时
                # CPython 按**码点**计数而 runtime 按字节，语义未建模 -> fail-closed。
                unsup("file." + aname + "(size) is not modeled (codepoint vs byte count)")
            self.emit(ctx, "\tmovq $-1, %rsi")
            self.emit(ctx, "\tmovq " + self.slot_off(t) + ", %rdi")
            if aname == "read":
                self.emit(ctx, "\tcall pa_file_read")
            else:
                self.emit(ctx, "\tcall pa_file_readline")
            self.temp_close(ctx)
            return "str"
        if aname == "write":
            if len(args) != 1:
                unsup("file.write takes exactly 1 argument")
            vt2: str = self.gen_expr(ctx, args[0])
            if vt2 != "str":
                unsup("file.write(" + vt2 + ")")
            self.emit(ctx, "\tmovq " + self.slot_off(t) + ", %rdi")
            self.emit(ctx, "\tmovq %rax, %rsi")
            self.emit(ctx, "\tcall pa_file_write")
            self.temp_close(ctx)
            # 注意：pa_file_write 返回**字节数**，CPython 返回**字符数**（非 ASCII
            # 不同）。子集只允许语句形式（返回值丢弃），值语义 fail-closed。
            return "none"
        if aname == "close" or aname == "flush":
            if len(args) != 0:
                unsup("file." + aname + " takes no arguments")
            self.emit(ctx, "\tmovq " + self.slot_off(t) + ", %rdi")
            if aname == "close":
                self.emit(ctx, "\tcall pa_file_close")
            else:
                self.emit(ctx, "\tcall pa_file_flush")
            self.temp_close(ctx)
            return "none"
        unsup("file method ." + aname)
        return "none"

    def str_arg(self, ctx: Ctx, node: Node, want: str, slots: list[int]) -> int:
        t: str = self.gen_expr(ctx, node)
        if t != want:
            unsup("str method argument type " + t + " (want " + want + ")")
        s: int = self.temp_open(ctx)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(s))
        slots.append(s)
        return s

    def gen_str_method(self, ctx: Ctx, aname: str, args: list[Node]) -> str:
        # runtime pa_str_method(self, op, a0, a1, a2) 的 op 号与 src/ir/ops.h
        # 的 StrOp 枚举一一对应；缺省参数按 stage0 降级器的口径补。
        rs: int = self.temp_open(ctx)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(rs))
        slots: list[int] = []
        op: int = -1
        ret: str = "str"
        a0: int = -1
        a1: int = -1
        a2: int = -1
        if aname == "join":
            if len(args) != 1:
                unsup("str.join takes exactly 1 argument")
            a0 = self.str_arg(ctx, args[0], "list[str]", slots)
            op = 10
        elif aname == "find" or aname == "rfind":
            if len(args) < 1 or len(args) > 3:
                unsup("str." + aname + " takes 1..3 arguments")
            a0 = self.str_arg(ctx, args[0], "str", slots)
            if len(args) > 1:
                a1 = self.str_arg(ctx, args[1], "int", slots)
            if len(args) > 2:
                a2 = self.str_arg(ctx, args[2], "int", slots)
            if aname == "find":
                op = 12
            else:
                op = 13
            ret = "int"
        elif aname == "startswith" or aname == "endswith":
            if len(args) != 1:
                unsup("str." + aname + " takes exactly 1 argument")
            a0 = self.str_arg(ctx, args[0], "str", slots)
            if aname == "startswith":
                op = 14
            else:
                op = 15
            ret = "bool"
        elif aname == "isdigit" or aname == "isalpha" or aname == "isspace" or aname == "isalnum" or aname == "isupper" or aname == "islower" or aname == "isascii":
            if len(args) != 0:
                unsup("str." + aname + " takes no arguments")
            if aname == "isdigit":
                op = 23
            elif aname == "isalpha":
                op = 24
            elif aname == "isspace":
                op = 25
            elif aname == "isalnum":
                op = 28
            elif aname == "isupper":
                op = 26
            elif aname == "islower":
                op = 27
            else:
                op = 34
            ret = "bool"
        elif aname == "upper" or aname == "lower" or aname == "capitalize" or aname == "title":
            if len(args) != 0:
                unsup("str." + aname + " takes no arguments")
            if aname == "upper":
                op = 0
            elif aname == "lower":
                op = 1
            elif aname == "capitalize":
                op = 21
            else:
                op = 22
        elif aname == "strip" or aname == "lstrip" or aname == "rstrip":
            if len(args) > 1:
                unsup("str." + aname + " takes at most 1 argument")
            has_chars: bool = len(args) == 1
            if has_chars:
                a0 = self.str_arg(ctx, args[0], "str", slots)
            if aname == "strip":
                if has_chars:
                    op = 5
                else:
                    op = 2
            elif aname == "lstrip":
                if has_chars:
                    op = 6
                else:
                    op = 3
            else:
                if has_chars:
                    op = 7
                else:
                    op = 4
        elif aname == "split":
            if len(args) > 2:
                unsup("str.split takes at most 2 arguments")
            if len(args) == 0:
                op = 8
            else:
                a0 = self.str_arg(ctx, args[0], "str", slots)
                if len(args) > 1:
                    a1 = self.str_arg(ctx, args[1], "int", slots)
                op = 9
            ret = "list[str]"
        elif aname == "splitlines":
            if len(args) != 0:
                unsup("str.splitlines takes no arguments")
            op = 31
            ret = "list[str]"
        elif aname == "replace":
            if len(args) < 2 or len(args) > 3:
                unsup("str.replace takes 2..3 arguments")
            a0 = self.str_arg(ctx, args[0], "str", slots)
            a1 = self.str_arg(ctx, args[1], "str", slots)
            if len(args) > 2:
                a2 = self.str_arg(ctx, args[2], "int", slots)
            op = 11
        elif aname == "removeprefix" or aname == "removesuffix":
            if len(args) != 1:
                unsup("str." + aname + " takes exactly 1 argument")
            a0 = self.str_arg(ctx, args[0], "str", slots)
            if aname == "removeprefix":
                op = 29
            else:
                op = 30
        elif aname == "count":
            if len(args) < 1 or len(args) > 3:
                unsup("str.count takes 1..3 arguments")
            a0 = self.str_arg(ctx, args[0], "str", slots)
            if len(args) > 1:
                a1 = self.str_arg(ctx, args[1], "int", slots)
            if len(args) > 2:
                a2 = self.str_arg(ctx, args[2], "int", slots)
            op = 16
            ret = "int"
        else:
            unsup("str method ." + aname)
        self.emit(ctx, "\tmovq " + self.slot_off(rs) + ", %rdi")
        self.emit(ctx, "\tmovq $" + str(op) + ", %rsi")
        if a0 >= 0:
            self.emit(ctx, "\tmovq " + self.slot_off(a0) + ", %rdx")
        else:
            self.emit(ctx, "\txorl %edx, %edx")
        if a1 >= 0:
            self.emit(ctx, "\tmovq " + self.slot_off(a1) + ", %rcx")
        elif aname == "find" or aname == "rfind" or aname == "count":
            self.emit(ctx, "\txorl %ecx, %ecx")
        elif aname == "split" or aname == "replace":
            self.emit(ctx, "\tmovq $-1, %rcx")
        else:
            self.emit(ctx, "\txorl %ecx, %ecx")
        if a2 >= 0:
            self.emit(ctx, "\tmovq " + self.slot_off(a2) + ", %r8")
        elif aname == "find" or aname == "rfind" or aname == "count":
            self.emit(ctx, "\tmovabsq $0x7fffffffffffffff, %r8")
        elif aname == "replace":
            self.emit(ctx, "\tmovq $-1, %r8")
        else:
            self.emit(ctx, "\txorl %r8d, %r8d")
        self.emit(ctx, "\tcall pa_str_method")
        i: int = 0
        while i < len(slots):
            self.temp_close(ctx)
            i += 1
        self.temp_close(ctx)
        return ret

    # ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
    # 本文件：pa_compiler.py —— selfhost/pa_compiler.py 第 3/3 段（原行 1445-2592，按原行序纯文本切片，无逻辑改动）。
    # 顺序契约：pc_base.py → pc_native.py → pa_compiler.py（编译器拼合层的驱动尾段）（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
    # 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
    # ── R43-SPLIT-HEADER 结束 ──
    def gen_open(self, ctx: Ctx, args: list[Node], kws: list[str], kwv: list[Node]) -> str:
        # open(path[, mode][, encoding=...][, newline=...][, errors=...])：
        # mode 走 pa_file_open 的 str 参数；encoding 只接受 utf-8（runtime 默认）、
