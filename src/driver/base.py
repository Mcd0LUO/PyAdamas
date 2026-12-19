# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：pc_base.py —— selfhost/pa_compiler.py 第 1/3 段（原行 1-372，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：pc_base.py → pc_native.py → pa_compiler.py（编译器拼合层的驱动尾段）（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# selfhost/pa_compiler.py —— pa 编译器统一入口（lexer -> parser -> lower -> asm）
#
# 本文件不是独立可编译单元：tools/selfhost_e2e.sh 做源码拼接（amalgamation）后由仓库种子/上一代编译器编译：
#   parser.py(去掉尾部 main) + asm_parse/asm_analysis/asm_emit.py + asm.py(去掉尾部 main)
# + lower_base/lower_expr/lower_stmt.py + 本文件 = 单二进制 pa_compiler（拆分，顺序契约见各段文件头）。
# 拼接复用已对拍的 pa 前端（selfhost/parser.py）与后端发射器（asm 四段），
# lower 三段负责 AST -> stage0 `-O0` IR 文本（canonical 路径），本文件负责驱动/子集判定。
#
# 用法：pa_compiler <src.py> <out.s> [--stats] [--mode=native|canonical|auto]
# * --mode=canonical（新增）：AST -> lower（三段）-> 忠实 stage0 IR 文本
#     -> asm 发射器（四段）的 parse_ir/emit_module；对 int 子集产出与 stage0 `asm -O0`
#     **逐字节一致**的 .s（IR 同时写 <out.s>.ir 便于诊断）。
# * --mode=native：本文件自己的 %rax/rbp 槽位后端（功能子集更宽：// % str print）。
#   * --mode=auto（默认）：先 canonical，lower 不支持时回退 native。
# 子集（native 后端，直接发射 x86-64；不依赖 stage0 的 IR）：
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
    if not txt:
        unsup("empty constant")
    c0: str = txt[0]
    if c0 == chr(34) or c0 == chr(39):
        return "str"
    if txt in ("True", "False"):
        return "int"
    if txt in ("None", "Ellipsis"):
        unsup("constant " + txt)
    if txt.startswith("big "):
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
    if not txt:
        return False
    if txt.startswith("big "):
        return True
    c0: str = txt[0]
    if c0 >= "0" and c0 <= "9":
        return True
    return c0 == "."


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
    # 关键：parser 的 dump 形状里 float 常量只保留 format(fval,'.6g')
    # （整数值 float 会退化成 int 文本，>6 位有效数字会丢精度）。这里按
    # 「源码 token 顺序 == AST 常量先序」做一次对齐，把每个 float 常量节点的
    # head 改写成**源码原文**（.double 交给 gas 做正确舍入），并对不齐的
    # 文件 fail-closed（不支持的结构不猜）。
    has_float: bool = False
    for item in toks:
        if item.kind == "FLOAT":
            has_float = True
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


# sparse syntax transfer. Line numbers are global; no desugaring,
# symbol binding or synthetic name allocation occurs in the workers.
def pc_tree_write(nodes: list[Node], fields: list[str]) -> None:
    fields.append(str(len(nodes)))
    for n in nodes:
        fields.append(n.kind)
        fields.append(n.head)
        # 1: children, 2: labeled groups, 4: uncommon fields.
        flags: int = 0
        if len(n.kids) != 0:
            flags = 1
        if len(n.groups) != 0:
            flags += 2
        if (len(n.labels) or n.params != "" or len(n.args_info) or len(n.defaults) or len(n.kw_defaults) or
                len(n.pannot) or len(n.imp_names) or len(n.elsebody) or len(n.exc_types) or len(n.decorators) or
                len(n.dec_exprs) or len(n.branch_lines) or len(n.pat_lines) or len(n.patterns) or n.ftext != ""):
            flags += 4
        fields.append(str(n.line * 8 + flags))
        if flags & 1:
            pc_tree_write(n.kids, fields)
        if flags & 2:
            fields.append(str(len(n.groups)))
            for g in n.groups:
                fields.append(g.label)
                pc_tree_write(g.kids, fields)
        if flags & 4:
            fields.append(n.params)
            fields.append(n.ftext)
            pc_tree_strings(n.labels, fields)
            pc_tree_strings(n.imp_names, fields)
            pc_tree_strings(n.patterns, fields)
            fields.append(lower_pack_ints(n.pat_lines))
            fields.append(lower_pack_ints(n.branch_lines))
            fields.append(str(len(n.args_info)))
            for a in n.args_info:
                fields.append(a.name)
                fields.append(a.kind)
                pc_tree_write([a.ann], fields)
            # Function pannot aliases argument annotations. Class decorator
            # expressions are likewise shared by the two parser views.
            if len(n.pannot) != 0 and len(n.pannot) != len(n.args_info):
                raise ValueError("unusual parameter annotation layout")
            fields.append(str(len(n.pannot)))
            pc_tree_write(n.defaults, fields)
            pc_tree_write(n.kw_defaults, fields)
            pc_tree_write(n.elsebody, fields)
            pc_tree_write(n.exc_types, fields)
            pc_tree_write(n.decorators, fields)

def pc_tree_strings(items: list[str], fields: list[str]) -> None:
    fields.append(str(len(items)))
    for item in items:
        fields.append(item)

def pc_tree_text(data: list[str], cursor: list[int]) -> list[str]:
    lo: int = cursor[0] + 1
    cursor[0] = lo + int(data[lo - 1])
    return data[lo:cursor[0]]

def pc_tree_read(data: list[str], cursor: list[int]) -> list[Node]:
    nodes: list[Node] = []
    count: int = int(data[cursor[0]])
    cursor[0] += 1
    while len(nodes) < count:
        pos: int = cursor[0]
        n: Node = new_node(data[pos], data[pos+1])
        code: int = int(data[pos+2])
        n.line = code // 8
        cursor[0] = pos + 3
        if code & 1:
            n.kids = pc_tree_read(data, cursor)
        if code & 2:
            groups: int = int(data[cursor[0]])
            cursor[0] += 1
            while len(n.groups) < groups:
                label: str = data[cursor[0]]
                cursor[0] += 1
                add_group(n, label, pc_tree_read(data, cursor))
        if code & 4:
            n.params = data[cursor[0]]
            n.ftext = data[cursor[0]+1]
            cursor[0] += 2
            n.labels = pc_tree_text(data, cursor)
            n.imp_names = pc_tree_text(data, cursor)
            n.patterns = pc_tree_text(data, cursor)
            n.pat_lines = lower_unpack_ints(data[cursor[0]])
            n.branch_lines = lower_unpack_ints(data[cursor[0]+1])
            argc: int = int(data[cursor[0]+2])
            cursor[0] += 3
            while len(n.args_info) < argc:
                a: ArgRec = make_arg(data[cursor[0]], data[cursor[0]+1])
                cursor[0] += 2
                a.ann = pc_tree_read(data, cursor)[0]
                n.args_info.append(a)
            na: int = int(data[cursor[0]])
            cursor[0] += 1
            while len(n.pannot) < na:
                n.pannot.append(n.args_info[len(n.pannot)].ann)
            n.defaults = pc_tree_read(data, cursor)
            n.kw_defaults = pc_tree_read(data, cursor)
            n.elsebody = pc_tree_read(data, cursor)
            n.exc_types = pc_tree_read(data, cursor)
            n.decorators = pc_tree_read(data, cursor)
            n.dec_exprs = n.decorators
        nodes.append(n)
    return nodes

def pc_parse_segment(rows: list[str], lo: int, hi: int) -> Node:
    text: str = chr(10).join(rows[lo:hi])
    if hi < len(rows):
        text += chr(10)
    lex: Lexer = Lexer(text)
    lex.line = lo + 1
    lex.tok_line = lo + 1
    tokens: list[Tok] = lex.run()
    if lex.paren != 0 or (hi < len(rows) and not lex.line_start):
        raise ValueError("continuation across parser boundary")
    return Parser(tokens).parse()

def pc_parse_child(rows: list[str], lo: int, hi: int, fd: int) -> int:
    tree: Node = pc_parse_segment(rows, lo, hi)
    values: list[str] = []
    pc_tree_write(tree.kids, values)
    values.append(str(len(values)))
    pc_span_save(fd, chr(1).join(values))
    return 0

def pc_try_parse(src: str, jobs: int) -> Node:
    # A cut is provisional: a continued expression, open string, decorator
    # or syntax error forces a full parse for the original diagnostic.
    rows: list[str] = src.split(chr(10))
    cuts: list[int] = [0]
    while len(cuts) < jobs:
        # Stagger completion so decoding overlaps later lexers. The first
        # segment stays in this process and needs no tree transfer.
        k: int = len(cuts)
        line: int = len(rows) * k // jobs
        if jobs >= 4:
            line = len(rows) * (2 * k * jobs + k * k) // (3 * jobs * jobs)
            if k == 1:
                line = len(rows) // jobs
        if line <= cuts[len(cuts)-1]:
            return Node()
        while line < len(rows) and rows[line][:4] != "def " and rows[line][:6] != "class ":
            line += 1
        if line >= len(rows):
            return Node()
        cuts.append(line)
    cuts.append(len(rows))
    files: list[int] = []
    children: list[int] = []
    i: int = 1
    while i < jobs:
        fd: int = pa_jobs.scratch("pyadamas-parse", 1)
        if fd < 0:
            break
        files.append(fd)
        pid: int = pa_jobs.spawn()
        if pid == 0:
            rc: int = 2
            try:
                rc = pc_parse_child(rows, cuts[i], cuts[i+1], fd)
            except ValueError:
                rc = 2
            pa_jobs.finish(rc)
            return Node()
        if pid < 0:
            break
        children.append(pid)
        i += 1
    root: Node = Node()
    if len(children) == jobs-1:
        try:
            root = pc_parse_segment(rows, 0, cuts[1])
        except ValueError:
            root = Node()
    i = 0
    for child in children:
        status: list[int] = [0]
        if pa_jobs.reap(child, status, 0) != child or status[0] != 0:
            root = Node()
        if root.head == "Module":
            fields: list[str] = read_ir_text(pc_span_path(files[i])).split(chr(1))
            # A literal containing the separator changes the field count.
            if len(fields) < 2 or fields[len(fields)-1] != str(len(fields)-1):
                root = Node()
            else:
                cursor: list[int] = [0]
                for statement in pc_tree_read(fields, cursor):
                    root.kids.append(statement)
                if cursor[0] != len(fields)-1:
                    root = Node()
        i += 1
    for handle in files:
        pa_jobs.release(handle)
    return root

def pc_parse_source(src: str, ctx: ModuleContext) -> Node:
    if cli_env("PYADAMAS_PARALLEL_PARSE") == "1" and len(src) >= 32768:
        jobs: int = pc_requested_workers(ctx, 0)
        if jobs > 1:
            tree: Node = pc_try_parse(src, jobs)
            if tree.head == "Module":
                if cli_env("PYADAMAS_CODEGEN_TRACE") == "1":
                    sys.stderr.write("parallel parse: " + str(jobs) + " processes, " + str(len(tree.kids)) + " statements" + chr(10))
                return tree
    return parse_source(src)


def pc_default_target() -> str:
    raw = os.getenv("PYADAMAS_TARGET")
    if raw != None:
        norm: str = normalize_target_name(raw)
        if norm != "":
            return norm
    if os.name == "nt":
        return TARGET_WIN64.name
    return TARGET_SYSV.name


# The lifetime of a build is the entry and its transitive imports. Cache
# probes and cold compilation must contribute to the same ordered link set.
class BuildContext:
    def __init__(self) -> None:
        self.tags: int = 0
        self.links: list[str] = []
        self.passes: str = OPT_CFG[0]
        self.report: bool = OPT_CFG[1] == "1"
        self.strict: bool = OPT_CFG[2] == "1"
        self.level: str = OPT_CFG[3]
        self.opt2: int = 1 if OPT_CFG[4] == "1" else 0
        self.link_closure: int = 0
        self.handoff: int = 0 if os.getenv("PYADAMAS_IR_HANDOFF") == "0" else 1
        self.emit_ir: int = 1 if os.getenv("CANON_IR_TEXT") == "1" else 0
        self.target: str = pc_default_target()


PC_TEXT: int = 0
PC_LOWERED: int = 1
PC_OPTIMIZED: int = 2


# Never reuse this object across files or an ABI restart. Language mode is
# only known after lower_prepare_module has inspected this module.
class ModuleContext:
    def __init__(self, build: BuildContext, name: str) -> None:
        self.build: BuildContext = build
        self.identity: ModuleIdentity = ModuleIdentity(name)
        self.legacy_canonical: int = 0
        self.language_gaps: int = 0
        self.transfer: int = PC_TEXT
        self.optimized: list[IRModule] = []
        self.origins: list[list[int]] = []
        self.inlined: list[InlineFacts] = []
        self.opt_summary: str = ""


def pc_select_transfer(ctx: ModuleContext, facts: LoweringFacts) -> None:
    ctx.language_gaps = facts.language_gaps
    if ctx.identity.entry == 1:
        ctx.build.tags = facts.type_tags
    if PC_IRFAST_ON == 1 and ctx.build.handoff == 1:
        if ctx.build.passes == "":
            ctx.transfer = PC_LOWERED
        elif ctx.build.passes == "pipe" and ctx.build.emit_ir == 0 and ctx.language_gaps == 0:
            ctx.transfer = PC_OPTIMIZED
