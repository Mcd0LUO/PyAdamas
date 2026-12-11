# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：pc_base.py —— selfhost/pa_compiler.py 第 1/3 段（原行 1-372，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：pc_base.py → pc_native.py → pa_compiler.py（编译器拼合层的驱动尾段）（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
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


