# selfhost/pa_compiler.py —— pa 编译器统一入口（R30：lexer -> parser -> lower -> asm）
#
# 本文件不是独立可编译单元：tools/selfhost_e2e.sh 做源码拼接（amalgamation）后由 stage0 编译：
#   parser.py(去掉尾部 main) + asm_parse/asm_analysis/asm_emit.py + asm.py(去掉尾部 main)
#   + lower_base/lower_expr/lower_stmt.py + 本文件 = 单二进制 pa_compiler（R39 拆分，顺序契约见各段文件头）。
# 拼接复用 R28/R29 已对拍的 pa 前端（selfhost/parser.py）与后端发射器（asm 四段），
# lower 三段负责 AST -> stage0 `-O0` IR 文本（canonical 路径），本文件负责驱动/子集判定。
#
# 用法：pa_compiler <src.py> <out.s> [--stats] [--mode=native|canonical|auto]
#   * --mode=canonical（R30 新增）：AST -> lower（三段）-> 忠实 stage0 IR 文本
#     -> asm 发射器（四段）的 parse_ir/emit_module；对 int 子集产出与 stage0 `asm -O0`
#     **逐字节一致**的 .s（IR 同时写 <out.s>.ir 便于诊断）。
#   * --mode=native（R29）：本文件自己的 %rax/rbp 槽位后端（功能子集更宽：// % str print）。
#   * --mode=auto（默认）：先 canonical，lower 不支持时回退 native。
# R30 子集（native 后端，直接发射 x86-64；不依赖 stage0 的 IR）：
#   int 标量：locals/参数/返回值、+ - * // %、比较、and/or/not、if/elif/else、
#             while、函数（含递归/互递归，SysV 前 6 个整数参数）、print(int)/print("str")/print()
#   float    ：字面量、+ - * /、一元 -、比较（NaN 语义按 CPython）、while/if 条件、
#             print(float)（复用 runtime 的 CPython repr）、int(f)/float(i)、str(f)
#   str      ：字面量、print(str)、+= / + 拼接、len(s)、str(int)
#   list[int]：字面量、下标读/写（含负下标）、append、len、for x in xs、+= list
#   for      ：for i in range(...)（1~3 参数、正/负步长）、for x in list[int]
#   print    ：多参数（空格分隔），bool 表达式按 CPython 打 True/False
#
# 错误策略：不支持的结构一律 raise ValueError -> exit 2，绝不静默产出错误 asm（正确性优先）。
#
# 与 runtime 的 ABI：字符串/列表/浮点打印直接调用 stage0 runtime（build/.../rt.o）的导出符号
# （pa_str_from_cstr / pa_str_concat / pa_str_from_i64 / pa_str_from_f64 / pa_list_new /
#  pa_list_append / pa_list_get / pa_list_set / pa_print_str / pa_print_f64），
# 与 stage0 后端同一套数据布局，避免在自举后端里复刻容器/浮点 repr。
# 本后端不做 RC 管理（不 dec 即不释放；e2e 用例进程级短命，语义不受影响）。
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
    return head_args(n.head)


def name_of(n: Node) -> str:
    if n.kind != "LEAF" or n.head[0:5] != "Name(":
        unsup("expected Name, got " + n.head)
    return leaf_name(n)


def is_num(t: str) -> bool:
    return t == "int" or t == "float"


def ann_type(n: Node) -> str:
    # 注解子集：int / float / str / None / list[int]
    if n.kind == "LEAF" and n.head[0:5] == "Name(":
        nm: str = leaf_name(n)
        if nm == "int":
            return "int"
        if nm == "float":
            return "float"
        if nm == "str":
            return "str"
        if nm == "bool":
            return "bool"
        if nm == "None":
            return "none"
        unsup("unsupported annotation: " + nm)
    if n.kind == "LEAF" and n.head == "Constant(None)":
        return "none"
    if n.kind == "BIN" and n.head == "Subscript":
        if len(n.kids) == 2 and n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(list)":
            el: str = ann_type(n.kids[1])
            if el == "int":
                return "list[int]"
            if el == "str":
                return "list[str]"
            unsup("only list[int]/list[str] are supported, got list[" + el + "]")
        unsup("unsupported annotation (only list[int]/list[str] are supported)")
    unsup("unsupported annotation " + n.head)
    return "int"


def is_bool_expr(n: Node) -> bool:
    # 只用于 print：CPython 的 print(比较/not/and-or) 打 True/False。
    if n.kind == "CMP":
        return True
    if n.kind == "BIN":
        if n.head[0:8] == "UnaryOp(" and head_args(n.head) == "not":
            return True
        if n.head[0:7] == "BoolOp(":
            i: int = 0
            while i < len(n.kids):
                if not is_bool_expr(n.kids[i]):
                    return False
                i += 1
            return True
    if n.kind == "LEAF" and (n.head == "Name(True)" or n.head == "Name(False)"):
        return True
    if n.kind == "LEAF" and (n.head == "Constant(True)" or n.head == "Constant(False)"):
        return True
    return False


def is_float_text(txt: str) -> bool:
    if txt.find(".") >= 0:
        return True
    if txt.find("e") >= 0 or txt.find("E") >= 0:
        return True
    return False


def const_kind(txt: str) -> str:
    # dump 里的常量文本（float 字面量已由 align_float_literals 改写成源码原文）
    if len(txt) == 0:
        unsup("empty constant")
    c0: str = txt[0]
    if c0 == chr(34) or c0 == chr(39):
        return "str"
    if txt == "True" or txt == "False":
        return "int"
    if txt == "None" or txt == "Ellipsis":
        unsup("constant " + txt)
    if txt[0:4] == "big ":
        unsup("big int literal")
    if len(txt) >= 3 and txt[len(txt) - 3:len(txt)] == "u64":
        unsup("u64 literal")
    if txt[len(txt) - 1:len(txt)] == "j":
        unsup("complex literal")
    if is_float_text(txt):
        return "float"
    return "int"


def int_const(n: Node) -> int:
    txt: str = leaf_name(n)
    if const_kind(txt) != "int":
        unsup("expected int constant, got " + txt)
    if txt == "True":
        return 1
    if txt == "False":
        return 0
    return int(txt)


def str_const_value(n: Node) -> str:
    # dump 里 str 常量的文本是 quote_str 的转义形态；解回原始 UTF-8 值。
    raw: str = leaf_name(n)
    if len(raw) < 2:
        unsup("bad string constant")
    q: str = raw[0]
    if q != chr(34) and q != chr(39):
        unsup("bad string constant")
    body: str = raw[1:len(raw) - 1]
    out: str = ""
    i: int = 0
    while i < len(body):
        c: str = body[i]
        if c == chr(92):
            if i + 1 >= len(body):
                unsup("bad string escape")
            d: str = body[i + 1]
            if d == chr(92):
                out += chr(92)
            elif d == chr(34):
                out += chr(34)
            elif d == chr(39):
                out += chr(39)
            elif d == "n":
                out += chr(10)
            elif d == "t":
                out += chr(9)
            else:
                unsup("unsupported string escape " + d)
            i += 2
            continue
        out += c
        i += 1
    i = 0
    while i < len(out):
        o: int = ord(out[i])
        if o < 32 and o != 9 and o != 10:
            unsup("control character in string literal")
        i += 1
    return out


def float_asm_text(txt: str) -> str:
    # 源码原文 -> GNU as 的 .double 字面量
    s: str = ""
    i: int = 0
    while i < len(txt):
        if txt[i] != "_":
            s += txt[i]
        i += 1
    if len(s) == 0:
        unsup("empty float literal")
    if s[0] == ".":
        s = "0" + s
    if s[len(s) - 1] == ".":
        s += "0"
    return s


def is_numeric_const_text(txt: str) -> bool:
    if len(txt) == 0:
        return False
    if txt[0:4] == "big ":
        return True
    c0: str = txt[0]
    if c0 >= "0" and c0 <= "9":
        return True
    if c0 == ".":
        return True
    return False


def collect_consts(n: Node, out: list[Node]) -> None:
    if n.kind == "LEAF":
        if n.head[0:9] == "Constant(":
            txt: str = leaf_name(n)
            if is_numeric_const_text(txt):
                out.append(n)
        return
    i: int = 0
    while i < len(n.kids):
        collect_consts(n.kids[i], out)
        i += 1
    i = 0
    while i < len(n.groups):
        g: Group = n.groups[i]
        j: int = 0
        while j < len(g.kids):
            collect_consts(g.kids[j], out)
            j += 1
        i += 1


def align_float_literals(mod: Node, toks: list[Tok]) -> None:
    # 关键：R28 parser 的 dump 形状里 float 常量只保留 format(fval,'.6g')
    # （整数值 float 会退化成 int 文本，>6 位有效数字会丢精度）。这里按
    # 「源码 token 顺序 == AST 常量先序」做一次对齐，把每个 float 常量节点的
    # head 改写成**源码原文**（.double 交给 gas 做正确舍入），并对不齐的
    # 文件 fail-closed（不支持的结构不猜）。
    has_float: bool = False
    i: int = 0
    while i < len(toks):
        if toks[i].kind == "FLOAT":
            has_float = True
        i += 1
    if not has_float:
        return
    exp: list[str] = []
    raws: list[str] = []
    isf: list[bool] = []
    for t in toks:
        k: str = t.kind
        if k == "INT":
            exp.append(str(t.ival))
            raws.append("")
            isf.append(False)
        elif k == "INTU64":
            exp.append(t.text + "u64")
            raws.append("")
            isf.append(False)
        elif k == "INTBIG":
            exp.append("big " + t.text)
            raws.append("")
            isf.append(False)
        elif k == "FLOAT":
            exp.append(format(t.fval, '.6g'))
            raws.append(t.text)
            isf.append(True)
        elif k == "COMPLEX":
            exp.append(format(t.fval, '.6g') + "j")
            raws.append("")
            isf.append(False)
    nodes: list[Node] = []
    collect_consts(mod, nodes)
    if len(nodes) != len(exp):
        unsup("numeric literal alignment failed (AST " + str(len(nodes)) +
              " consts vs " + str(len(exp)) + " numeric tokens); file uses constructs outside the subset")
    j: int = 0
    while j < len(nodes):
        cur: str = leaf_name(nodes[j])
        if cur != exp[j]:
            unsup("numeric literal ordering mismatch at #" + str(j) + ": " + cur + " vs " + exp[j])
        j += 1
    j = 0
    while j < len(nodes):
        if isf[j]:
            nodes[j].head = "Constant(" + raws[j] + ")"
        j += 1


class FnSig:
    names: list[str]
    ptypes: list[str]
    ret: str
    def __init__(self) -> None:
        self.names = []
        self.ptypes = []
        self.ret = "none"


class CmpRes:
    slot: int
    lt: str
    rt: str
    def __init__(self) -> None:
        self.slot = 0
        self.lt = "int"
        self.rt = "int"


class Ctx:
    locals: dict[str, int]
    types: dict[str, str]
    nslots: int
    cur: int
    maxtemp: int
    body: list[str]
    epl: str
    rettype: str
    breaks: list[str]
    conts: list[str]
    def __init__(self) -> None:
        self.locals = {}
        self.types = {}
        self.nslots = 0
        self.cur = 0
        self.maxtemp = 0
        self.body = []
        self.epl = ""
        self.rettype = "none"
        self.breaks = []
        self.conts = []


AREGS: list[str] = ["%rdi", "%rsi", "%rdx", "%rcx", "%r8", "%r9"]
FREGS: list[str] = ["%xmm0", "%xmm1", "%xmm2", "%xmm3", "%xmm4", "%xmm5", "%xmm6", "%xmm7"]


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
    # R39 G10：IR dump 不含 big 十进制池，由 lower 在进程内交出。
    m.bigs = lower_big_pool()
    s: Src = parse_ir_source(srcpath)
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
        s.cls_fields[ci0] = CLASSES[ci0].fields
        s.cls_field_tys[ci0] = CLASSES[ci0].field_tys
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
    if len(m.funcs) == 0:
        raise ValueError("canonical: no functions in IR")
    for f in m.funcs:
        analyze_func(m, f)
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
