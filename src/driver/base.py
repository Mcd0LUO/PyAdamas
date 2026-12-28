# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Compiler driver entry (lexer -> parser -> lower -> asm).
#
# Concatenated into a single binary with parser, lower, and backend segments.
#
# Usage: pa_compiler <src.py> <out.s> [--stats] [--mode=native|canonical|auto]
# - canonical: AST -> lower -> IR text -> asm backend (also writes <out.s>.ir).
# - native: direct x86-64 slot backend for a narrower subset.
# - auto (default): try canonical, fall back to native if unsupported.
#
# Unsupported constructs raise ValueError (exit 2) rather than emitting wrong asm.
#
# Runtime ABI: strings, lists, and float printing call exported runtime symbols directly.
# (pa_str_from_cstr / pa_str_concat / pa_str_from_i64 / pa_str_from_f64 / pa_list_new /
#  pa_list_append / pa_list_get / pa_list_set / pa_print_str / pa_print_f64),
# The native fallback backend does not manage RC.
import sys
import time


def name_of(n: Node) -> str:
    if n.kind != "LEAF" or n.head[0:5] != "Name(":
        unsup("expected Name, got " + n.head)
    return leaf_name(n)


def is_num(t: str) -> bool:
    return t == "int" or t == "float"


def ann_type(n: Node) -> str:
    # Annotation subset: int / float / str / None / list[int].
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
    # Print formatting only: comparisons and boolean ops print True/False.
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


def int_const(n: Node) -> int:
    txt: str = leaf_name(n)
    if const_kind(txt) != "int":
        unsup("expected int constant, got " + txt)
    if txt == "True":
        return 1
    if txt == "False":
        return 0
    return int(txt)


def float_asm_text(txt: str) -> str:
    # Source literal text -> GNU as .double literal.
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
    # parser.py formats floats with %.6g (losing precision and trailing .0).
    # Align source float tokens with AST constant preorder and rewrite each node's
    # head to the raw source text for gas rounding; fail closed on mismatch.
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
class ParseBuffer:
    # Validate each transfer once. Passing the full list as a typed parameter
    # on every recursive call makes the dynamic entry check quadratic.
    def __init__(self, fields: list[str]) -> None:
        self.fields: list[str] = fields


def pc_tree_write(nodes: list[Node], buf: ParseBuffer) -> None:
    fields: list[str] = buf.fields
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
            pc_tree_write(n.kids, buf)
        if flags & 2:
            fields.append(str(len(n.groups)))
            for g in n.groups:
                fields.append(g.label)
                pc_tree_write(g.kids, buf)
        if flags & 4:
            fields.append(n.params)
            fields.append(n.ftext)
            pc_tree_strings(n.labels, buf)
            pc_tree_strings(n.imp_names, buf)
            pc_tree_strings(n.patterns, buf)
            fields.append(lower_pack_ints(n.pat_lines))
            fields.append(lower_pack_ints(n.branch_lines))
            fields.append(str(len(n.args_info)))
            for a in n.args_info:
                fields.append(a.name)
                fields.append(a.kind)
                pc_tree_write([a.ann], buf)
            # Function pannot aliases argument annotations. Class decorator
            # expressions are likewise shared by the two parser views.
            if len(n.pannot) != 0 and len(n.pannot) != len(n.args_info):
                raise ValueError("unusual parameter annotation layout")
            fields.append(str(len(n.pannot)))
            pc_tree_write(n.defaults, buf)
            pc_tree_write(n.kw_defaults, buf)
            pc_tree_write(n.elsebody, buf)
            pc_tree_write(n.exc_types, buf)
            pc_tree_write(n.decorators, buf)

def pc_tree_strings(items: list[str], buf: ParseBuffer) -> None:
    fields: list[str] = buf.fields
    fields.append(str(len(items)))
    for item in items:
        fields.append(item)

def pc_tree_text(buf: ParseBuffer, cursor: list[int]) -> list[str]:
    data: list[str] = buf.fields
    lo: int = cursor[0] + 1
    cursor[0] = lo + int(data[lo - 1])
    return data[lo:cursor[0]]

def pc_tree_read(buf: ParseBuffer, cursor: list[int]) -> list[Node]:
    data: list[str] = buf.fields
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
            n.kids = pc_tree_read(buf, cursor)
        if code & 2:
            groups: int = int(data[cursor[0]])
            cursor[0] += 1
            while len(n.groups) < groups:
                label: str = data[cursor[0]]
                cursor[0] += 1
                add_group(n, label, pc_tree_read(buf, cursor))
        if code & 4:
            n.params = data[cursor[0]]
            n.ftext = data[cursor[0]+1]
            cursor[0] += 2
            n.labels = pc_tree_text(buf, cursor)
            n.imp_names = pc_tree_text(buf, cursor)
            n.patterns = pc_tree_text(buf, cursor)
            n.pat_lines = lower_unpack_ints(data[cursor[0]])
            n.branch_lines = lower_unpack_ints(data[cursor[0]+1])
            argc: int = int(data[cursor[0]+2])
            cursor[0] += 3
            while len(n.args_info) < argc:
                a: ArgRec = make_arg(data[cursor[0]], data[cursor[0]+1])
                cursor[0] += 2
                a.ann = pc_tree_read(buf, cursor)[0]
                n.args_info.append(a)
            na: int = int(data[cursor[0]])
            cursor[0] += 1
            while len(n.pannot) < na:
                n.pannot.append(n.args_info[len(n.pannot)].ann)
            n.defaults = pc_tree_read(buf, cursor)
            n.kw_defaults = pc_tree_read(buf, cursor)
            n.elsebody = pc_tree_read(buf, cursor)
            n.exc_types = pc_tree_read(buf, cursor)
            n.decorators = pc_tree_read(buf, cursor)
            n.dec_exprs = n.decorators
        nodes.append(n)
    return nodes

def pc_parse_segment(rows: list[str], lo: int, hi: int, canonical: int = 0) -> Node:
    text: str = chr(10).join(rows[lo:hi])
    if hi < len(rows):
        text += chr(10)
    lex: Lexer = Lexer(text)
    lex.line = lo + 1
    lex.tok_line = lo + 1
    tokens: list[Tok] = lex.run()
    if lex.paren != 0 or (hi < len(rows) and not lex.line_start):
        raise ValueError("continuation across parser boundary")
    parser: Parser = Parser(tokens)
    parser.canonical_parse = canonical
    return parser.parse()

def pc_parse_child(rows: list[str], lo: int, hi: int, fd: int, canonical: int = 0) -> int:
    tree: Node = pc_parse_segment(rows, lo, hi, canonical)
    values: list[str] = []
    pc_tree_write(tree.kids, ParseBuffer(values))
    values.append(str(len(values)))
    pc_span_save(fd, chr(1).join(values))
    return 0

def pc_try_parse(src: str, jobs: int, canonical: int = 0) -> Node:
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
                rc = pc_parse_child(rows, cuts[i], cuts[i+1], fd, canonical)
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
            root = pc_parse_segment(rows, 0, cuts[1], canonical)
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
                for statement in pc_tree_read(ParseBuffer(fields), cursor):
                    root.kids.append(statement)
                if cursor[0] != len(fields)-1:
                    root = Node()
        i += 1
    for handle in files:
        pa_jobs.release(handle)
    return root

def pc_parse_source(src: str, ctx: ModuleContext) -> Node:
    if ctx.build.json_errors:
        return pc_parse_located(src, ctx.diagnostic)
    canonical: int = 0
    if ctx.policy.canonical_serialization:
        canonical = 1
    if cli_env("PYADAMAS_PARALLEL_PARSE") == "1" and len(src) >= 32768:
        jobs: int = pc_requested_workers(ctx, 0)
        if jobs > 1:
            tree: Node = pc_try_parse(src, jobs, canonical)
            if tree.head == "Module":
                if cli_env("PYADAMAS_CODEGEN_TRACE") == "1":
                    sys.stderr.write("parallel parse: " + str(jobs) + " processes, " + str(len(tree.kids)) + " statements" + chr(10))
                return tree
    return parse_source(src, canonical)


# Resolve only the tools a stage uses. The same request owns cache probes,
# assembly, linking and execution, including retries with type tags enabled.
class ToolchainPlan:
    def __init__(self, target: str) -> None:
        self.target: str = target
        self.as_cmd: str = ""
        self.cc_cmd: str = ""
        self.cc_default: bool = False
        self.cc_flags: str = ""
        self.flags_ready: bool = False
        self.ld: str = ""
        self.ld_plan: str = ""
        self.link_ready: bool = False
        self.rt_path: str = ""
        self.rt_status: int = -1
        self.rt_asan: bool = False
        self.run_cmd: str = ""
        self.run_ready: bool = False

    def compiler(self) -> str:
        if self.cc_cmd == "":
            spec: TargetSpec = target_spec(self.target)
            if spec.name == TARGET_SYSV.name:
                self.cc_cmd = cli_env(spec.cc_env)
                if self.cc_cmd == "":
                    self.cc_default = True
                    self.cc_cmd = spec.cc_default_unix
            else:
                self.cc_cmd = cli_target_cc(spec)
        return self.cc_cmd

    def default_cc(self) -> bool:
        self.compiler()
        return self.cc_default

    def flags(self) -> str:
        if not self.flags_ready:
            if self.target == TARGET_SYSV.name:
                self.cc_flags = cli_cc_flags()
            self.flags_ready = True
        return self.cc_flags

    def assembler(self) -> str:
        if self.as_cmd == "":
            spec: TargetSpec = target_spec(self.target)
            if self.flags() != "":
                self.as_cmd = self.compiler() + " -c"
            else:
                self.as_cmd = cli_env(spec.as_env)
                if self.as_cmd == "":
                    self.as_cmd = spec.as_default
                    if spec.name == TARGET_SYSV.name:
                        self.as_cmd = "exec " + self.as_cmd
                if spec.name == TARGET_SYSV.name:
                    self.as_cmd = self.as_cmd + " --64 -c"
                elif self.as_cmd == "":
                    self.as_cmd = self.compiler() + " -c"
        return self.as_cmd

    def object_key(self) -> str:
        # The command prefix and trailing flags bracket the input/output paths.
        return self.target + chr(31) + self.assembler() + chr(31) + self.flags()

    def linker(self) -> str:
        if not self.link_ready:
            if self.target == TARGET_SYSV.name:
                self.ld = cli_env("PYADAMAS_LINKER")
                if self.ld == "lld":
                    self.ld_plan = cli_env("PYADAMAS_LINK_PLAN")
            self.link_ready = True
        return self.ld

    def link_plan(self) -> str:
        self.linker()
        return self.ld_plan

    def runtime(self, asan: bool) -> tuple[str, int]:
        if self.rt_status < 0 or self.rt_asan != asan:
            self.rt_asan = asan
            if self.target == TARGET_SYSV.name:
                self.rt_path = cli_find_rt(asan)
                self.rt_status = 0
            else:
                result: tuple[str, int] = cli_target_find_rt(target_spec(self.target))
                self.rt_path = result[0]
                self.rt_status = result[1]
        return (self.rt_path, self.rt_status)

    def runner(self) -> str:
        if not self.run_ready:
            self.run_cmd = target_spec(self.target).runner
            if self.run_cmd == "wine" and os.name == "nt":
                self.run_cmd = ""
            self.run_ready = True
        return self.run_cmd


# The lifetime of a build is the entry and its transitive imports. Cache
# probes and cold compilation must contribute to the same ordered link set.
class BuildContext:
    def __init__(self, opt: OptOptions) -> None:
        self.tags: int = 0
        self.links: list[str] = []
        self.passes: str = opt.passes
        self.report: bool = opt.report
        self.strict: bool = opt.strict
        self.level: str = opt.level
        self.opt2: int = opt.opt2
        self.print_opt_summary: bool = True
        self.link_closure: int = 0
        self.handoff: int = 0 if os.getenv("PYADAMAS_IR_HANDOFF") == "0" else 1
        self.emit_ir: int = 1 if os.getenv("CANON_IR_TEXT") == "1" else 0
        self.lto_dir: str = ""
        self.lto_base: str = ""
        self.lto_active: int = 0
        self.lto_entry_src: str = ""
        self.lto_entry_path: str = ""
        self.target: str = pc_default_target()
        self.tools: ToolchainPlan = ToolchainPlan(self.target)
        self.lower: LowerOptions = LowerOptions()
        if self.level in ("1", "2", "3"):
            self.lower.level = int(self.level)
        self.default_exit: bool = not lower_read_overrides(self.lower)
        self.verify_ir: bool = cli_env("PYADAMAS_VERIFY_IR") in ("1", "2")
        self.json_errors: bool = False
        self.parallel_lower: bool = cli_env("PYADAMAS_PARALLEL_LOWER") == "1"
        # Content digest of the lock file (empty when no manifest is present, keeping cache keys unchanged).
        self.pkg_stamp: str = ""

    def set_target(self, target: str) -> None:
        self.target = target
        if self.tools.target != target:
            self.tools = ToolchainPlan(target)

    def set_level(self, level: str) -> None:
        self.level = level
        self.opt2 = 1 if level == "2" or level == "3" else 0
        self.lower.level = int(level)
        if level == "3":
            self.passes = "pipe3"
        elif level == "2":
            self.passes = "pipe"
        else:
            self.passes = ""


def cli_request() -> BuildContext:
    # CLI mode defaults to -O2; the library compiler entry keeps OptOptions O0.
    build: BuildContext = BuildContext(OptOptions())
    build.set_level("2")
    build.print_opt_summary = False
    sd: str = cli_mod_stdlib_dir()
    if sd != "":
        build.lower.stdlib = os.path.realpath(sd)
    return build


PC_TEXT: int = 0
PC_LOWERED: int = 1
PC_OPTIMIZED: int = 2


# Never reuse this object across files or an ABI restart. Language mode is
# only known after lower_prepare_module has inspected this module.
class ModuleContext:
    def __init__(self, build: BuildContext, name: str) -> None:
        self.build: BuildContext = build
        self.identity: ModuleIdentity = ModuleIdentity(name)
        # Cacheable modules compile the exact text used to form their key.
        self.cache_source: list[str] = []
        self.cache_inputs: list[list[str]] = []
        self.policy: EmissionPolicy = EmissionPolicy(False)
        self.language_gaps: int = 0
        self.transfer: int = PC_TEXT
        self.optimized: list[IRModule] = []
        self.origins: list[list[int]] = []
        self.inlined: list[InlineFacts] = []
        self.opt_summary: str = ""
        self.diagnostic: CompileDiagnostic = CompileDiagnostic()
        self.dump_dir: str = ""
        self.pass_trace: bool = False
        self.pass_limit: int = -1


def pc_select_transfer(ctx: ModuleContext, facts: LoweringFacts) -> None:
    """Choose the IR handoff mode for ``ctx`` from target ABI, build flags, and ``facts``.

    Mutates ``ctx.language_gaps``, ``ctx.build.tags`` (for the entry module),
    and ``ctx.transfer``. Does not emit IR or touch RC.
    """
    ctx.language_gaps = facts.language_gaps
    if ctx.identity.entry == 1:
        ctx.build.tags = facts.type_tags
    if target_spec(ctx.build.target).abi.arch == "aarch64":
        # Materialize the target-independent IR, including non-optimized bodies.
        ctx.transfer = PC_OPTIMIZED
        return
    if PC_IRFAST_ON == 1 and ctx.build.handoff == 1:
        if ctx.build.passes == "":
            ctx.transfer = PC_LOWERED
        else:
            ctx.transfer = PC_OPTIMIZED
