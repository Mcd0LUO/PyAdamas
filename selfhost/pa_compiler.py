# selfhost/pa_compiler.py —— pa 编译器统一入口（R30：lexer -> parser -> lower -> asm）
#
# 本文件不是独立可编译单元：tools/selfhost_e2e.sh 做源码拼接（amalgamation）后由 stage0 编译：
#   parser.py(去掉尾部 main) + asm.py(去掉尾部 main) + lower.py + 本文件 = 单二进制 pa_compiler。
# 拼接复用 R28/R29 已对拍的 pa 前端（selfhost/parser.py）与后端发射器（selfhost/asm.py），
# lower.py 负责 AST -> stage0 `-O0` IR 文本（canonical 路径），本文件负责驱动/子集判定。
#
# 用法：pa_compiler <src.py> <out.s> [--stats] [--mode=native|canonical|auto]
#   * --mode=canonical（R30 新增）：AST -> selfhost/lower.py -> 忠实 stage0 IR 文本
#     -> selfhost/asm.py 的 parse_ir/emit_module；对 int 子集产出与 stage0 `asm -O0`
#     **逐字节一致**的 .s（IR 同时写 <out.s>.ir 便于诊断）。
#   * --mode=native（R29）：本文件自己的 %rax/rbp 槽位后端（功能子集更宽：// % str print）。
#   * --mode=auto（默认）：先 canonical，lower 不支持时回退 native。
#
# 错误策略：不支持的结构一律 raise ValueError -> exit 2，绝不静默产出错误 asm（正确性优先）。
import sys
import time


def unsup(msg: str) -> None:
    raise ValueError("unsupported: " + msg)


def head_args(h: str) -> str:
    i: int = h.find("(")
    if i < 0:
        return ""
    j: int = h.rfind(")")
    if j <= i:
        return ""
    return h[i + 1:j]


def grp(n: Node, label: str) -> list[Node]:
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == label:
            return n.groups[i].kids
        i += 1
    unsup("missing group " + label + " in " + n.head)
    return []


def maybe_grp(n: Node, label: str) -> list[Node]:
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == label:
            return n.groups[i].kids
        i += 1
    return []


def leaf_name(n: Node) -> str:
    # LEAF head: Name(x) / Constant(3) / Pass / Break ...
    return head_args(n.head)


def name_of(n: Node) -> str:
    if n.kind != "LEAF" or n.head[0:5] != "Name(":
        unsup("expected Name, got " + n.head)
    return leaf_name(n)


def int_const(n: Node) -> int:
    txt: str = leaf_name(n)
    if txt == "True":
        return 1
    if txt == "False":
        return 0
    if len(txt) > 0 and (txt[0] == chr(34) or txt[0] == chr(39)):
        unsup("string constant in int position")
    if txt.find(".") >= 0 or txt.find("e") >= 0:
        unsup("float/intbig constant: " + txt)
    return int(txt)


def check_int_annot(n: Node) -> None:
    if n.kind == "LEAF" and n.head == "Name(int)":
        return
    unsup("only int annotations supported, got " + n.head)


def is_bool_expr(n: Node) -> bool:
    if n.kind == "CMP":
        return True
    if n.kind == "BIN":
        a: str = head_args(n.head)
        if n.head[0:7] == "BoolOp(" or a == "not":
            return True
    return False


class Ctx:
    def __init__(self) -> None:
        self.locals: dict[str, int] = {}
        self.nslots: int = 0
        self.cur: int = 0
        self.maxtemp: int = 0
        self.body: list[str] = []
        self.epl: str = ""
        self.breaks: list[str] = []
        self.conts: list[str] = []


class Native:
    def __init__(self) -> None:
        self.text: list[str] = []
        self.fnorder: list[str] = []
        self.fnsyms: dict[str, str] = {}
        self.labeln: int = 0
        self.strs: list[str] = []

    def new_label(self) -> str:
        self.labeln += 1
        return ".Lpa" + str(self.labeln)

    def slot_off(self, idx: int) -> str:
        return "-" + str(8 * (idx + 1)) + "(%rbp)"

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

    # ---- 表达式：结果在 %rax ----
    def gen_expr(self, ctx: Ctx, n: Node) -> None:
        if n.kind == "LEAF":
            if n.head[0:5] == "Name(":
                nm: str = leaf_name(n)
                if nm == "True":
                    self.emit(ctx, "\tmovl $1, %eax")
                elif nm == "False":
                    self.emit(ctx, "\txorl %eax, %eax")
                else:
                    idx: int = self.local_slot(ctx, nm)
                    self.emit(ctx, "\tmovq " + self.slot_off(idx) + ", %rax")
            elif n.head[0:9] == "Constant(":
                v: int = int_const(n)
                if v >= -2147483648 and v <= 2147483647:
                    self.emit(ctx, "\tmovq $" + str(v) + ", %rax")
                else:
                    self.emit(ctx, "\tmovabsq $" + str(v) + ", %rax")
            else:
                unsup("expr leaf " + n.head)
            return
        if n.kind == "BIN":
            op: str = head_args(n.head)
            if n.head[0:6] == "BinOp(":
                self.gen_binop(ctx, op, n.kids[0], n.kids[1])
                return
            if n.head[0:8] == "UnaryOp(":
                if op == "-":
                    self.gen_expr(ctx, n.kids[0])
                    self.emit(ctx, "\tnegq %rax")
                    return
                if op == "not":
                    self.gen_expr(ctx, n.kids[0])
                    self.emit(ctx, "\ttestq %rax, %rax")
                    self.emit(ctx, "\tsete %al")
                    self.emit(ctx, "\tmovzbq %al, %rax")
                    return
                unsup("unary op " + op)
            unsup("expr bin " + n.head)
            return
        if n.kind == "CMP":
            self.gen_compare_val(ctx, n)
            return
        if n.kind == "CALL":
            self.gen_call(ctx, n)
            return
        unsup("expression kind " + n.kind + " (" + n.head + ")")

    def gen_binop(self, ctx: Ctx, op: str, left: Node, right: Node) -> None:
        t: int = self.temp_open(ctx)
        self.gen_expr(ctx, left)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(t))
        self.gen_expr(ctx, right)
        self.apply_binop(ctx, op, t)
        self.temp_close(ctx)

    # 左值在槽 t，右值在 %rax；结果回 %rax
    def apply_binop(self, ctx: Ctx, op: str, t: int) -> None:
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

    def gen_compare_operands(self, ctx: Ctx, n: Node) -> int:
        if len(n.labels) != 1 or len(n.kids) != 2:
            unsup("chained comparison")
        t: int = self.temp_open(ctx)
        self.gen_expr(ctx, n.kids[0])
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(t))
        self.gen_expr(ctx, n.kids[1])
        self.emit(ctx, "\tmovq " + self.slot_off(t) + ", %rcx")
        self.emit(ctx, "\tcmpq %rax, %rcx")
        return t

    def gen_compare_val(self, ctx: Ctx, n: Node) -> None:
        t: int = self.gen_compare_operands(ctx, n)
        jcc: str = self.cmp_jcc(n.labels[0])
        ltrue: str = self.new_label()
        ldone: str = self.new_label()
        self.emit(ctx, "\t" + jcc + " " + ltrue)
        self.emit(ctx, "\txorl %eax, %eax")
        self.emit(ctx, "\tjmp " + ldone)
        self.emit(ctx, ltrue + ":")
        self.emit(ctx, "\tmovl $1, %eax")
        self.emit(ctx, ldone + ":")
        self.temp_close(ctx)

    def gen_call(self, ctx: Ctx, n: Node) -> None:
        fk: list[Node] = grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        if fk[0].kind != "LEAF" or fk[0].head[0:5] != "Name(":
            unsup("indirect call")
        fname: str = leaf_name(fk[0])
        if fname == "print":
            self.gen_print(ctx, args)
            return
        if not (fname in self.fnsyms):
            unsup("call to unknown/builtin function: " + fname)
        if len(args) > 6:
            unsup("more than 6 args")
        base: int = ctx.nslots + ctx.cur
        i: int = 0
        while i < len(args):
            t: int = self.temp_open(ctx)
            self.gen_expr(ctx, args[i])
            self.emit(ctx, "\tmovq %rax, " + self.slot_off(t))
            i += 1
        regs: list[str] = ["%rdi", "%rsi", "%rdx", "%rcx", "%r8", "%r9"]
        j: int = 0
        while j < len(args):
            self.emit(ctx, "\tmovq " + self.slot_off(base + j) + ", " + regs[j])
            j += 1
        self.emit(ctx, "\tcall " + self.fnsyms[fname])
        k: int = 0
        while k < len(args):
            self.temp_close(ctx)
            k += 1

    def gen_print(self, ctx: Ctx, args: list[Node]) -> None:
        if len(args) == 0:
            self.emit(ctx, "\tmovl $10, %edi")
            self.emit(ctx, "\tcall putchar@PLT")
            return
        if len(args) > 1:
            unsup("print with >1 args")
        a: Node = args[0]
        if is_bool_expr(a):
            unsup("print(bool) unsupported (CPython 打印 True/False)")
        if a.kind == "LEAF" and a.head[0:9] == "Constant(" and (a.head[9:10] == chr(34) or a.head[9:10] == chr(39)):
            raw: str = leaf_name(a)
            txt: str = raw[1:len(raw) - 1]
            ctx_str: int = 0
            self.strs.append(txt)
            si: int = len(self.strs) - 1
            self.emit(ctx, "\tleaq .Lpas" + str(si) + "(%rip), %rsi")
            self.emit(ctx, "\tleaq .Lpafmt_s(%rip), %rdi")
            self.emit(ctx, "\txorl %eax, %eax")
            self.emit(ctx, "\tcall printf@PLT")
            return
        self.gen_expr(ctx, a)
        self.emit(ctx, "\tmovq %rax, %rsi")
        self.emit(ctx, "\tleaq .Lpafmt_i(%rip), %rdi")
        self.emit(ctx, "\txorl %eax, %eax")
        self.emit(ctx, "\tcall printf@PLT")

    # ---- 条件跳转：truthy -> tl，falsy -> fl（空串=落空） ----
    def gen_cond(self, ctx: Ctx, n: Node, tl: str, fl: str) -> None:
        if n.kind == "BIN":
            hd: str = n.head
            op: str = head_args(hd)
            if hd[0:7] == "BoolOp(":
                # Python 会把 a and b and c 展平成 BoolOp 的 n 个 kids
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
            t: int = self.gen_compare_operands(ctx, n)
            jcc: str = self.cmp_jcc(n.labels[0])
            if tl != "":
                self.emit(ctx, "\t" + jcc + " " + tl)
                if fl != "":
                    self.emit(ctx, "\tjmp " + fl)
            else:
                inv: str = self.invert_jcc(jcc)
                self.emit(ctx, "\t" + inv + " " + fl)
            self.temp_close(ctx)
            return
        # 一般表达式：求值后测真值
        self.gen_expr(ctx, n)
        self.emit(ctx, "\ttestq %rax, %rax")
        if tl != "":
            self.emit(ctx, "\tjne " + tl)
            if fl != "":
                self.emit(ctx, "\tjmp " + fl)
        else:
            self.emit(ctx, "\tje " + fl)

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

    # ---- 语句 ----
    def gen_stmts(self, ctx: Ctx, stmts: list[Node]) -> None:
        for st in stmts:
            self.gen_stmt(ctx, st)

    def store_target(self, ctx: Ctx, tg: list[Node], node: Node) -> None:
        if tg[0].kind != "LEAF" or tg[0].head[0:5] != "Name(":
            unsup("assignment target")
        nm: str = name_of(tg[0])
        idx: int = self.local_slot(ctx, nm)
        self.gen_expr(ctx, node)
        self.emit(ctx, "\tmovq %rax, " + self.slot_off(idx))

    def gen_stmt(self, ctx: Ctx, n: Node) -> None:
        if n.kind == "LABELED":
            hd: str = n.head
            if hd == "AnnAssign":
                ann: list[Node] = grp(n, "annotation:")
                check_int_annot(ann[0])
                self.store_target(ctx, grp(n, "target:"), grp(n, "value:")[0])
                return
            if hd == "Assign":
                self.store_target(ctx, grp(n, "target:"), grp(n, "value:")[0])
                return
            if hd[0:10] == "AugAssign(":
                op: str = n.head[10:len(n.head) - 1]
                aop: str = op[0:len(op) - 1]
                tg: list[Node] = grp(n, "target:")
                if tg[0].kind != "LEAF" or tg[0].head[0:5] != "Name(":
                    unsup("augassign target")
                idx: int = self.local_slot(ctx, name_of(tg[0]))
                t: int = self.temp_open(ctx)
                self.emit(ctx, "\tmovq " + self.slot_off(idx) + ", %rax")
                self.emit(ctx, "\tmovq %rax, " + self.slot_off(t))
                self.gen_expr(ctx, grp(n, "value:")[0])
                self.apply_binop(ctx, aop, t)
                self.temp_close(ctx)
                self.emit(ctx, "\tmovq %rax, " + self.slot_off(idx))
                return
            unsup("labeled stmt " + hd)
            return
        if n.kind == "IF":
            self.gen_if(ctx, n)
            return
        if n.kind == "WHILE":
            self.gen_while(ctx, n)
            return
        if n.kind == "BIN":
            hd2: str = n.head
            if hd2 == "ExprStmt":
                self.gen_expr(ctx, n.kids[0])
                return
            if hd2 == "Return":
                if len(n.kids) > 0:
                    self.gen_expr(ctx, n.kids[0])
                else:
                    self.emit(ctx, "\txorl %eax, %eax")
                self.emit(ctx, "\tjmp " + ctx.epl)
                return
            unsup("statement " + hd2)
            return
        if n.kind == "LEAF":
            if n.head == "Pass":
                return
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

    def frame_size(self, ctx: Ctx) -> int:
        n: int = ctx.nslots + ctx.maxtemp
        b: int = 8 * n
        if b % 16 != 0:
            b += 8
        if b == 0:
            b = 16
        return b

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

    def check_returns(self, n: Node) -> None:
        rg: list[Node] = maybe_grp(n, "returns:")
        if len(rg) == 0:
            return
        ann: Node = rg[0]
        if ann.kind == "LEAF" and ann.head == "Name(int)":
            return
        unsup("only int return type supported, got " + ann.head)

    def terminates(self, stmts: list[Node]) -> bool:
        # 保守判定：最后一条语句必然 return（if 各分支 + else 都必然 return）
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
        sym: str = self.fnsyms[name]
        params: list[str] = self.parse_params(n.params)
        if len(params) > 6:
            unsup("more than 6 parameters")
        self.check_returns(n)
        if len(maybe_grp(n, "returns:")) > 0 and not self.terminates(grp(n, "body:")):
            unsup("function may fall through without return: " + name)
        ctx: Ctx = Ctx()
        for pn in params:
            self.alloc_local(ctx, pn)
        body: list[Node] = grp(n, "body:")
        self.collect_locals(ctx, body)
        ctx.epl = self.new_label()
        regs: list[str] = ["%rdi", "%rsi", "%rdx", "%rcx", "%r8", "%r9"]
        i: int = 0
        while i < len(params):
            self.emit(ctx, "\tmovq " + regs[i] + ", " + self.slot_off(ctx.locals[params[i]]))
            i += 1
        self.gen_stmts(ctx, body)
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

    def gen_main(self, stmts: list[Node]) -> None:
        ctx: Ctx = Ctx()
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
        for ln in ctx.body:
            self.text.append(ln)
        self.text.append("\t.size main, .-main")

    def build(self, mod: Node) -> None:
        main_stmts: list[Node] = []
        fdefs: list[Node] = []
        for st in mod.kids:
            if st.kind == "FUNCDEF":
                nm: str = head_args(st.head)
                if nm in self.fnsyms:
                    unsup("duplicate function " + nm)
                self.fnsyms[nm] = "pa_fn_" + nm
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
        self.text.append("\t.string \"%ld\\n\"")
        self.text.append(".Lpafmt_s:")
        self.text.append("\t.string \"%s\\n\"")
        i = 0
        while i < len(self.strs):
            self.text.append(".Lpas" + str(i) + ":")
            self.text.append("\t.string \"" + asm_escape(self.strs[i]) + "\"")
            i += 1
        self.text.append("\t.section .note.GNU-stack,\"\",@progbits")


def parse_source_to_ast(path: str) -> Node:
    f = open(path, "r")
    src: str = f.read()
    f.close()
    if len(src) > 0 and ord(src[0]) == 65279:
        src = src[1:]
    toks: list[Tok] = Lexer(src).run()
    return Parser(toks).parse()


def stats_out(pu: int, lu: int, eu: int, tu: int) -> None:
    sys.stderr.write("stats parse_us=" + str(pu) + " lower_us=" + str(lu) +
                     " emit_us=" + str(eu) + " total_us=" + str(tu) + chr(10))


# canonical 路径：AST -> lower.py（忠实 stage0 IR 文本）-> asm.py（IR -> x86-64）。
# 与 stage0 `asm -O0` 逐字节一致（int 子集）；IR 同时落盘到 <outpath>.ir 便于对拍诊断。
def compile_canonical(srcpath: str, outpath: str, stats: bool) -> int:
    t0: float = time.perf_counter()
    src: str = read_source(srcpath)
    mod: Node = parse_source(src)
    t1: float = time.perf_counter()
    irtxt: str = lower_module_ir(mod, srcpath)
    irpath: str = outpath + ".ir"
    fi = open(irpath, "w")
    fi.write(irtxt)
    fi.close()
    t2: float = time.perf_counter()
    m: Module = parse_ir(irpath)
    s: Src = parse_ir_source(srcpath)
    m.srcpath = srcpath
    m.defnames = s.names
    m.deflines = s.lines
    if len(m.funcs) == 0:
        raise ValueError("canonical: no functions in IR")
    for f in m.funcs:
        analyze_func(f)
    txt: str = "\n".join(emit_module(m)) + "\n"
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


def compile_file(srcpath: str, outpath: str, stats: bool) -> int:
    t0: float = time.perf_counter()
    mod: Node = parse_source_to_ast(srcpath)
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
    if len(args) < 3:
        sys.stderr.write("usage: pa_compiler <src.py> <out.s> [--stats] " +
                         "[--mode=native|canonical|auto]\n")
        return 2
    srcpath: str = args[1]
    outpath: str = args[2]
    stats: bool = False
    mode: str = "native"
    i: int = 3
    while i < len(args):
        if args[i] == "--stats":
            stats = True
        elif args[i] == "--mode=native":
            mode = "native"
        elif args[i] == "--mode=canonical":
            mode = "canonical"
        elif args[i] == "--mode=auto":
            mode = "auto"
        else:
            sys.stderr.write("unknown option: " + args[i] + chr(10))
            return 2
        i += 1
    try:
        return compile_dispatch(srcpath, outpath, stats, mode)
    except ValueError as e:
        sys.stderr.write("pa_compiler: " + str(e) + chr(10))
        return 2


sys.exit(main())
