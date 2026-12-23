# Structured optimizer IR. The driver normally transfers instructions directly;
# the reader and writer also accept canonical dumps for comparison and tools.
# canonical IR 文本语法（与 lower_mod.dump_ir 一一对应；行尾 NL）：
#   ; globals: N
#   global g<i> <name> : <type>
#   string #<i> = "<escaped>" (pub <len>)
#   class c<i> <name> (<n> fields, vtable: f<fid> ...)   # 空表为 "... vtable:)"
#   <空行>
#   func f<i> <label>(s<slot>:<type>, ...) -> <ret> {
#     slots: s0=<type> s1=<type> ...
#   bb<j> (<name>):
#     <[%dst = | _ = ]op[ args]>  [  ; <typ>][ @<line>]
#   }
#   <空行>
# 指令前缀只认 lhs == "_" 或 %<digits>：index.set/field.set 的 " = " 在操作数
# 之后，不是 def（optspike 的 use-count 陷阱；本文件只在操作数侧扫 vreg）。
#
# Replacements must update operands and uses together. Unknown opcodes fail closed.
NL: str = chr(10)

# IR dump 头部注释前缀（模块级 globals 计数）。
IR_HDR: str = "; globals: "

# Terminators have no implicit layout successor.
IR_TERMINATORS: list[str] = ["jump", "branch", "return", "gen.yield", "gen.await", "gen.rethrow", "gen.done"]

# canonical IR 指令全集（lower_mod.dump_ir 的发射面；parse 对未知 op fail-closed）。
IR_ALL_OPS: list[str] = [
    "const.int", "const.float", "const.str", "const.big", "const.none",
    "load.global", "store.global", "func.addr", "load.slot", "store.slot",
    # C 全局变量（.cpya 的 extern var）：load.extern vN / store.extern vN, %a。
    "load.extern", "store.extern",
    "slot.addr", "convert", "len", "class.addr", "class.extaddr", "obj.new",
    "bin.add", "bin.sub", "bin.mul", "bin.div", "bin.floordiv", "bin.mod",
    "bin.pow", "bin.and", "bin.or", "bin.xor", "bin.shl", "bin.shr",
    "un.neg", "un.pos", "un.bitnot", "un.not",
    "branch", "jump", "return",
    "call.direct", "call.rt", "call.extern", "vcall", "vcall.static", "call", "super.vcall",
    "import.module",
    "list.new", "tuple.new", "index.get", "index.get.unchecked", "index.set",
    "index.set.unchecked",
    "field.get", "field.set",
    "struct.new", "struct.copy", "field.get1", "field.get1s", "field.get2",
    "field.get2s", "field.get4", "field.get4u", "field.get4f", "field.addr",
    "field.set1", "field.set2", "field.set4", "field.set4f",
    "ptr.load", "ptr.load4f", "ptr.store", "ptr.store1", "ptr.store2",
    "ptr.store4", "ptr.store4f",
    "mov",
    "eh.begin", "eh.end", "eh.landing.pad",
    "setjmp", "func.code",
    # gen.new/set = 包装构造；gen.state/closing/exc/sent/take.exc = resume 读帧状态；gen.yield/await/done/rethrow = 终止面。
    "gen.new", "gen.set", "gen.state", "gen.closing", "gen.sent", "gen.yield",
    "gen.await", "gen.exc", "gen.take.exc", "gen.rethrow", "gen.done",
]
for relation in RELATIONS:
    IR_ALL_OPS.append(relation.ir)

# DCE 纯指令白名单（opt_fold.OPT_PURE 迁入：C++ optdetail::inst_is_pure 的
# int 标量子集；不收 const.str/field.get/index.get.unchecked/ptr.load/load.extern/
# const.big/convert —— 进白名单前需逐个证明 RC/异常口径）。
IR_PURE_OPS: list[str] = [
    "const.int", "const.float", "const.none", "mov", "load.slot",
    "load.global", "func.addr", "un.neg", "un.bitnot", "un.not",
    "bin.add", "bin.sub", "bin.mul", "bin.and", "bin.or", "bin.xor",
    "len",
]
for pure_relation in RELATIONS:
    IR_PURE_OPS.append(pure_relation.ir)

# int 常量折叠安全集（C++ bin_is_safe_int 同集；除零/取模在 may_raise 判据前保守不做）。
IR_BIN_INT_OPS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and",
                            "bin.or", "bin.xor"]
# int 一元折叠（un.pos 由 lower 理平、不在 IR；保留判据表供扩展）。
IR_UN_INT_OPS: list[str] = ["un.neg", "un.bitnot"]

class IRGlobal:
    def __init__(self, name: str, ty: str) -> None:
        self.name: str = name
        self.ty: str = ty

class IRString:
    def __init__(self, text: str, pub: int) -> None:
        self.text: str = text
        # dump 的 (pub N)：stage0 Constant 的字节长度口径由 lower 交来；parse 保存原值，
        # intern 新串时用 len(text)（与 lower intern_str 同口径）。
        self.pub: int = pub

class IRClass:
    def __init__(self, cid: int, name: str, nfields: int, vtable: list[int]) -> None:
        self.cid: int = cid
        self.name: str = name
        self.nfields: int = nfields
        self.vtable: list[int] = vtable

class IRParam:
    def __init__(self, slot: int, ty: str) -> None:
        self.slot: int = slot
        self.ty: str = ty


class IRInst:
    # args preserves the compatibility spelling. Use operands and uses for
    # analysis; replace both together through ir_inst_set or ir_inst_refresh.
    def __init__(self) -> None:
        self.dst: int = -1      # def 的 vreg 号；-1 = 无 def（"_ =" 或纯指令）
        self.dash: int = 0      # 1 = 文本有 "_ = " 前缀（有副作用的 void 调用/存储）
        self.op: str = ""
        self.args: str = ""
        self.operands: IROperands = IROperands()
        self.typ: str = ""      # 注解类型（仅 def 指令非空）
        self.line: int = 0      # 源行号（0 = dump 无 @N）
        # Source function of an inlined instruction (-1 for the current function).
        self.origin: int = -1
        self.rw_slot: int = -1  # DictTryGet 写槽号，文本 IR 不含此元数据
        self.guarded_index: int = 0  # ILV guard group; cleared on replacement, not serialized or cloned
        self.uses: list[int] = []


class IRBlock:
    def __init__(self, number: int, name: str, insts: list[IRInst]) -> None:
        self.number: int = number
        self.name: str = name
        self.insts: list[IRInst] = insts


class IRFunc:
    def __init__(self, index: int, label: str, ret: str, params: list[IRParam],
                 slot_tys: list[str], blocks: list[IRBlock]) -> None:
        self.index: int = index
        self.label: str = label
        self.ret: str = ret
        self.params: list[IRParam] = params
        self.slot_tys: list[str] = slot_tys
        self.blocks: list[IRBlock] = blocks
        self.frame: FrameFacts = FrameFacts()
        self.inlined: InlineFacts = InlineFacts()
        # lower 进程内交接（-1/0 = 未知，退文本口径）；见 ir_optmeta.py。
        self.vreg_size: int = 0
        self.handler_flag: int = -1
        self.closure_flag: int = -1  # 闭包形态：-1 未交接；0 无；1 env_slot>=0；2 cells；3 两者


class OptStats:
    # One module, including all passes and both rounds of the pipeline.
    # Counters preserve each pass's historical order in the CLI report.
    def __init__(self) -> None:
        self.and_chain: list[int] = [0, 0, 0, 0]
        self.arg_hoist: list[int] = [0, 0, 0]
        self.bce: list[int] = [0, 0, 0]
        self.cse: list[int] = [0, 0]
        self.dict_bump: list[int] = [0, 0, 0, 0]
        self.dict_tryget: list[int] = [0, 0, 0, 0]
        self.dse: list[int] = [0, 0]
        self.escape: list[int] = [0, 0, 0]
        self.escape_objects: int = 0
        self.exception: list[int] = [0, 0, 0, 0]
        self.fold: list[int] = [0, 0, 0, 0]
        self.forward: list[int] = [0, 0, 0, 0]
        self.gpromote: list[int] = [0, 0, 0]
        self.gvn: list[int] = [0, 0, 0]
        self.ifconv: list[int] = [0, 0, 0, 0]
        self.ilv: list[int] = [0, 0, 0, 0]
        self.inline: list[int] = [0, 0, 0]
        self.jump: list[int] = [0, 0, 0]
        self.licm: list[int] = [0, 0, 0, 0]
        self.list_ptr: list[int] = [0, 0, 0]
        self.parity: list[int] = [0, 0, 0, 0]
        self.passes_run: int = 0
        self.passes_skipped: int = 0
        self.changed_functions: int = 0
        self.pipe_log: list[str] = []
        self.analysis_log: list[str] = []
        self.replaced_tuples: int = 0
        self.scalar: list[int] = [0, 0, 0, 0]
        self.rc_imm: list[int] = [0, 0, 0, 0]
        self.rc_pair: list[int] = [0, 0, 0, 0]
        self.rc_unk: list[int] = [0, 0, 0, 0]
        self.rotate: list[int] = [0, 0]
        self.sccp: list[int] = [0, 0, 0]
        self.self_unroll: list[int] = [0, 0, 0]
        self.unroll: list[int] = [0, 0]
        self.vbounds: list[int] = [0, 0, 0]


class IRModule:
    def __init__(self) -> None:
        self.stats: OptStats = OptStats()
        self.dump_dir: str = ""
        self.pass_trace: bool = False
        self.pass_limit: int = -1
        self.pass_phase: str = ""
        self.globals: list[IRGlobal] = []
        self.strings: list[IRString] = []
        self.classes: list[IRClass] = []
        # Per-class scalar field proof from lowering; empty = no proof.
        self.class_field_tys: list[list[str]] = []
        self.scalar_enabled: bool = True
        self.analysis_version: int = 0
        self.funcs: list[IRFunc] = []
        self.active_analyses: list[AnalysisManager] = []
        # 头部 "; globals: N" 的原值（parse 校验 N == len(globals)，emit 用 len）。
        self.hdr_globals: int = 0
        self.str_bytes: list[int] = []
        self.observable_frames: int = 0


class IRUseDef:
    # 函数级 use-def 摘要（按 vreg 号索引；nv = ir_func_vreg_count(f)）。
    #   uses[v]      = v 作为操作数被读的次数
    #   def_blk[v]   = v 的定义块号（-1 = 无定义/形参空洞）
    #   def_pos[v]   = 定义指令在块内的下标（-1 = 无定义）
    def __init__(self, nv: int) -> None:
        self.nv: int = nv
        self.uses: list[int] = ir_zero_list(nv)
        self.def_blk: list[int] = ir_minus_list(nv)
        self.def_pos: list[int] = ir_minus_list(nv)


# ── 文本扫描小工具（与 asm_parse.py 的 find_sub/strip_ws 同语义，ir_ 前缀避重名）──
def ir_find_sub(s: str, sub: str) -> int:
    n: int = len(sub)
    i: int = 0
    while i + n <= len(s):
        if s[i:i + n] == sub:
            return i
        i += 1
    return -1


def ir_find_sub_from(s: str, sub: str, start: int) -> int:
    n: int = len(sub)
    i: int = start
    while i + n <= len(s):
        if s[i:i + n] == sub:
            return i
        i += 1
    return -1


def ir_find_char(s: str, ch: str, start: int) -> int:
    i: int = start
    while i < len(s):
        if s[i] == ch:
            return i
        i += 1
    return -1


def ir_strip(s: str) -> str:
    a: int = 0
    b: int = len(s)
    while a < b and (s[a] == " " or s[a] == "\t"):
        a += 1
    while b > a and (s[b - 1] == " " or s[b - 1] == "\t"):
        b -= 1
    return s[a:b]


def ir_digits_end(s: str, i: int) -> int:
    j: int = i
    while j < len(s) and s[j] >= "0" and s[j] <= "9":
        j += 1
    return j


def ir_split_ws(s: str) -> list[str]:
    out: list[str] = []
    start: int = 0
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c in (" ", "\t"):
            if start < i:
                out.append(s[start:i])
            start = i + 1
        i += 1
    if start < i:
        out.append(s[start:i])
    return out


def ir_zero_list(n: int) -> list[int]:
    return [0] * n


def ir_minus_list(n: int) -> list[int]:
    res: list[int] = []
    i: int = 0
    while i < n:
        res.append(-1)
        i += 1
    return res


def ir_op_in(table: list[str], op: str) -> int:
    return 1 if op in table else 0


# 从文本里扫出全部 %<digits>（操作数 vreg 读取序；"%" 在 canonical IR 只用于 vreg）。
def ir_vregs_in(s: str) -> list[int]:
    return operand_registers(s)


def ir_parse_vreg(tok: str) -> int:
    t: str = ir_strip(tok)
    if len(t) < 2 or t[0] != "%":
        raise ValueError("ir_model: bad vreg token: " + tok)
    j: int = ir_digits_end(t, 1)
    if j != len(t):
        raise ValueError("ir_model: bad vreg token: " + tok)
    return int(t[1:j])


def ir_parse_bb(tok: str) -> int:
    t: str = ir_strip(tok)
    if len(t) < 3 or t[0] != "b" or t[1] != "b":
        raise ValueError("ir_model: bad block ref: " + tok)
    j: int = ir_digits_end(t, 2)
    if j != len(t):
        raise ValueError("ir_model: bad block ref: " + tok)
    return int(t[2:j])


# IR 字面量转义（lower_mod.quote_ir 的逆/正变换）：只转义 " \\ NL TAB 四类；
# 其余**字节**原样（stage0 的 \r 转义在 canonical 335 语料里不出现）。按字节处理：
# bytes 字面量的非 UTF-8 原始字节不能走码点索引（rt 的 0x80-0xFF 单字节不是合法 str 码点，
# s[i] 会得到空串），否则 O2 的 IR 文本 roundtrip 会静默丢掉这些字节。
def _ir_from_bytes(b: bytes) -> str:
    # 原生运行期 str 与 bytes 同为 PyAdamasStr 字节容器，经 object 槽机器字直通保留任意原始字节；
    # CPython 宿主 exec 无 cast_big 内建（抛 NameError），才按 surrogateescape 还原字节。
    try:
        cast_big(0)
    except NameError:
        return b.decode("utf-8", "surrogateescape")
    u: object = b
    return u


def _ir_to_bytes(s: str) -> bytes:
    # 原生 pa_str_encode 原样拷贝原始字节（不做码点重编码）；CPython 宿主才需把 surrogateescape 还原为字节。
    try:
        cast_big(0)
    except NameError:
        return s.encode("utf-8", "surrogateescape")
    return s.encode()


def ir_escape(s: str) -> str:
    # 原生运行期按原始字节转义；CPython 宿主经 surrogateescape 无损映射原始字节。
    bv: bytes = _ir_to_bytes(s)
    out: list[int] = []
    i: int = 0
    while i < len(bv):
        c: int = bv[i]
        if c == 34 or c == 92 or c == 10 or c == 9:
            out.append(92)
            out.append(110 if c == 10 else (116 if c == 9 else c))
        else:
            out.append(c)
        i += 1
    return _ir_from_bytes(bytes(out))


def ir_unescape(raw: str) -> str:
    bv: bytes = _ir_to_bytes(raw)
    out: list[int] = []
    i: int = 0
    while i < len(bv):
        c: int = bv[i]
        if c == 92 and i + 1 < len(bv):
            nx: int = bv[i + 1]
            if nx == 92 or nx == 34:
                out.append(nx)
            elif nx == 110:
                out.append(10)
            elif nx == 116:
                out.append(9)
            elif nx == 114:
                out.append(13)
            else:
                raise ValueError("ir_model: unsupported IR string escape: \\" + chr(nx))
            i += 2
        else:
            out.append(c)
            i += 1
    return _ir_from_bytes(bytes(out))


# ── 指令解析 / 发射（dump_ir 的逐字节逆变换）────────────────────────────
# 行格式：[%dst = | _ = ]<op>[ <args>]  [  ; <typ>][ @<line>]
#   * 前缀只认 lhs=="_" 或 %<digits>：index.set/field.set 的 " = " 在操作数后，
# 不是 def（optspike use-count 陷阱）。
#   * list.new/tuple.new 的 args 以 "{" 起（list.new{%1, %2} / list.new{}）：
#     op 只取字母/数字/点，"{" 起整段是 args，render 时不额外补空格。
#   * 注解：typ 只在 def 指令上出现；line>0 才写 " @N"；note 重建规则同 dump_ir。
def ir_split_note(raw: str) -> tuple[str, str, int]:
    s: str = raw
    typ: str = ""
    line: int = 0
    tp: int = ir_find_sub(s, "  ; ")
    if tp >= 0:
        note: str = s[tp + 4:]
        s = s[:tp]
        if len(note) > 0 and note[0] == "@":
            line = ir_parse_int_text(note[1:], "IR line note")
        else:
            at: int = -1
            j: int = len(note) - 1
            while j > 1:
                if note[j] == "@" and note[j - 1] == " ":
                    at = j
                    break
                j -= 1
            if at > 0:
                line = ir_parse_int_text(note[at + 1:], "IR line note")
                typ = note[:at - 1]
            else:
                typ = note
    return (s, typ, line)


def ir_parse_int_text(txt: str, what: str) -> int:
    if txt == "":
        raise ValueError("ir_model: empty integer text for " + what)
    a: int = 0
    if txt[0] == "-":
        a = 1
    if a >= len(txt):
        raise ValueError("ir_model: bad integer text for " + what + ": " + txt)
    i: int = a
    while i < len(txt):
        if txt[i] < "0" or txt[i] > "9":
            raise ValueError("ir_model: bad integer text for " + what + ": " + txt)
        i += 1
    return int(txt)


def ir_parse_inst(raw: str) -> IRInst:
    note: tuple[str, str, int] = ir_split_note(raw)
    s: str = note[0]
    ins: IRInst = IRInst()
    ins.typ = note[1]
    ins.line = note[2]
    rest: str = s
    p: int = ir_find_sub(s, " = ")
    if p >= 0:
        lhs: str = ir_strip(s[:p])
        if lhs == "_":
            ins.dash = 1
            rest = s[p + 3:]
        elif len(lhs) > 1 and lhs[0] == "%":
            j: int = ir_digits_end(lhs, 1)
            if j == len(lhs):
                ins.dst = int(lhs[1:j])
                rest = s[p + 3:]
    # op = 字母/数字/点的最长前缀；其余（空格或 "{"）是 args 起点
    k: int = 0
    while k < len(rest):
        c: str = rest[k]
        if (c >= "a" and c <= "z") or (c >= "0" and c <= "9") or c == ".":
            k += 1
        else:
            break
    if k == 0:
        raise ValueError("ir_model: empty IR op: " + raw)
    ins.op = rest[:k]
    tail: str = rest[k:]
    # 文本 super[cid] %a[slot](...) 省略了 .vcall，括号仍属于 args。
    if ins.op == "super" and tail.startswith("["):
        ins.op = "super.vcall"
    ins.args = tail[1:] if tail.startswith(" ") else tail
    if ir_op_in(IR_ALL_OPS, ins.op) == 0:
        raise ValueError("ir_model: unknown IR op '" + ins.op + "': " + raw)
    ir_inst_refresh(ins)
    return ins


def ir_inst_rebuild(ins: IRInst) -> None:
    # Unlike replacement, renumbering preserves origin, guards and writeback.
    ins.args = operand_args(ins.op, ins.operands, ins.uses)


def ir_inst_refresh(ins: IRInst) -> None:
    ins.operands = decode_operands(ins.op, ins.args)
    ins.uses = operand_registers(ins.args)
    ins.guarded_index = 0


def ir_reset_inst(ins: IRInst, op: str, dst: int) -> None:
    ins.op = op
    ins.dst = dst
    ins.dash = 0
    ins.rw_slot = -1
    ins.guarded_index = 0
    ins.operands = IROperands()
    ins.uses = []


def ir_set_jump(ins: IRInst, target: int) -> None:
    ir_reset_inst(ins, "jump", -1)
    ins.operands.target = target
    ir_inst_rebuild(ins)


def ir_set_branch(ins: IRInst, condition: int, yes: int, no: int) -> None:
    ir_reset_inst(ins, "branch", -1)
    ins.uses.append(condition)
    ins.operands.target = yes
    ins.operands.target2 = no
    ir_inst_rebuild(ins)


def ir_set_number(ins: IRInst, dst: int, op: str, value: str) -> None:
    if op not in ("const.int", "const.float"):
        raise ValueError("invalid numeric opcode: " + op)
    ir_reset_inst(ins, op, dst)
    ins.operands.immediate = value
    ir_inst_rebuild(ins)


def ir_make(op: str, dst: int, typ: str, regs: list[int], index: int, line: int) -> IRInst:
    # The indexed field is selected by opcode; register-only operations use -1.
    if op not in IR_ALL_OPS:
        raise ValueError("invalid instruction: " + op)
    ins: IRInst = IRInst()
    ins.op = op
    ins.dst = dst
    ins.typ = typ
    ins.line = line
    ins.uses = regs[:]
    if op in ("load.slot", "store.slot", "slot.addr"):
        ins.operands.slot = index
    elif op in ("load.global", "store.global"):
        ins.operands.global_id = index
    elif op == "field.get":
        ins.operands.offset = index
    elif op == "const.int":
        ins.operands.immediate = str(index)
    elif op == "jump":
        ins.operands.target = index
    elif index != -1:
        raise ValueError("unexpected index for " + op)
    ir_inst_rebuild(ins)
    return ins


def ir_void_runtime(symbol: str, regs: list[int]) -> IRInst:
    ins: IRInst = IRInst()
    ins.op = "call.rt"
    ins.dash = 1
    ins.operands.symbol = symbol
    ins.uses = regs[:]
    ir_inst_rebuild(ins)
    return ins


# Compatibility entry for external callers supplying canonical argument strings.
def ir_inst_set(ins: IRInst, dst: int, dash: int, op: str, args: str) -> None:
    if ir_op_in(IR_ALL_OPS, op) == 0:
        raise ValueError("ir_model: unknown IR op in ir_inst_set: " + op)
    ins.dst = dst
    ins.dash = dash
    ins.op = op
    ins.args = args
    ins.rw_slot = -1
    ir_inst_refresh(ins)


def ir_inst_render(ins: IRInst) -> str:
    head: str = ""
    if ins.dst >= 0:
        head = "%" + str(ins.dst) + " = "
    elif ins.dash == 1:
        head = "_ = "
    if ins.args == "":
        return head + ins.op
    if ins.op == "super.vcall":
        return head + "super" + ins.args
    if ins.args[0] == "{":
        return head + ins.op + ins.args
    return head + ins.op + " " + ins.args


def ir_inst_note(ins: IRInst) -> str:
    note: str = ""
    if ins.dst >= 0 and ins.typ != "":
        note = ins.typ
    if ins.line > 0:
        if note != "":
            note += " @" + str(ins.line)
        else:
            note = "@" + str(ins.line)
    return note


def ir_inst_line(ins: IRInst) -> str:
    body: str = "  " + ir_inst_render(ins)
    note: str = ir_inst_note(ins)
    if note != "":
        body += "  ; " + note
    return body


def ir_inst_clone(ins: IRInst) -> IRInst:
    r: IRInst = IRInst()
    r.dst = ins.dst
    r.dash = ins.dash
    r.op = ins.op
    r.args = ins.args
    r.typ = ins.typ
    r.line = ins.line
    r.origin = ins.origin
    r.uses = ins.uses[:]
    r.operands = ins.operands.copy()
    return r


# 指令读过的 vreg（结构化 uses 的别名；def 不算 use）。
def ir_inst_arg_vregs(ins: IRInst) -> list[int]:
    return ins.uses


def ir_inst_is(ins: IRInst, op: str) -> bool:
    return ins.op == op


# 顶层逗号切分（尊重 [] 与 () 嵌套）：slot 类型/参数/操作数列表共用。
def ir_split_top_commas(s: str) -> list[str]:
    out: list[str] = []
    start: int = 0
    depth: int = 0
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c in ("[", "("):
            depth += 1
        elif c in ("]", ")"):
            depth -= 1
        if c == "," and depth == 0:
            out.append(ir_strip(s[start:i]))
            start = i + 1
        i += 1
    tail: str = ir_strip(s[start:i])
    if tail != "":
        out.append(tail)
    return out


# "s0=<type> s1=<type> ..." -> [type0, type1, ...]（类型可含空格：tuple[int, int]/
# func(int, int) -> int；按 " s<digits>=" 声明边界切，不按空白切）。
def ir_split_slot_decls(rest: str) -> list[str]:
    out: list[str] = []
    i: int = 0
    n: int = len(rest)
    while i < n:
        while i < n and rest[i] == " ":
            i += 1
        if i >= n:
            break
        if rest[i] != "s":
            raise ValueError("ir_model: bad slots line at: " + rest[i:])
        j: int = ir_digits_end(rest, i + 1)
        if j == i + 1 or j >= n or rest[j] != "=":
            raise ValueError("ir_model: bad slot decl at: " + rest[i:])
        slot: int = int(rest[i + 1:j])
        if slot != len(out):
            raise ValueError("ir_model: non-contiguous slot decl: " + rest[i:j])
        j += 1
        depth: int = 0
        k: int = j
        while k < n:
            c: str = rest[k]
            if c in ("[", "("):
                depth += 1
            elif c in ("]", ")"):
                depth -= 1
            if depth == 0 and c == " ":
                k2: int = k + 1
                if k2 < n and rest[k2] == "s":
                    e: int = ir_digits_end(rest, k2 + 1)
                    if e > k2 + 1 and e < n and rest[e] == "=":
                        break
            k += 1
        out.append(rest[j:k])
        i = k
    return out


def ir_parse_params(txt: str) -> list[IRParam]:
    res: list[IRParam] = []
    parts: list[str] = ir_split_top_commas(txt)
    i: int = 0
    while i < len(parts):
        p: str = parts[i]
        if len(p) < 2 or p[0] != "s":
            raise ValueError("ir_model: bad func param: " + p)
        cp: int = ir_find_sub(p, ":")
        if cp <= 0:
            raise ValueError("ir_model: bad func param: " + p)
        slot: int = ir_parse_int_text(p[1:cp], "param slot")
        res.append(IRParam(slot, p[cp + 1:]))
        i += 1
    return res


def ir_parse_global(ln: str, idx: int) -> IRGlobal:
    rest: str = ln[7:]
    sp: int = ir_find_sub(rest, " ")
    if sp < 0 or rest[0] != "g":
        raise ValueError("ir_model: bad global line: " + ln)
    gidx: int = ir_parse_int_text(rest[1:sp], "global index")
    if gidx != idx:
        raise ValueError("ir_model: non-contiguous global index: " + ln)
    rest2: str = rest[sp + 1:]
    cp: int = ir_find_sub(rest2, " : ")
    if cp < 0:
        raise ValueError("ir_model: bad global line: " + ln)
    return IRGlobal(rest2[:cp], rest2[cp + 3:])


def ir_parse_string(ln: str, idx: int) -> IRString:
    if not ln.startswith("string #"):
        raise ValueError("ir_model: bad string line: " + ln)
    p: int = ir_find_sub(ln, " = \"")
    if p < 0 or p < 8:
        raise ValueError("ir_model: bad string line: " + ln)
    sidx: int = ir_parse_int_text(ln[8:p], "string index")
    if sidx != idx:
        raise ValueError("ir_model: non-contiguous string index: " + ln)
    # IR 字符串行可含任意 bytes，包括非法 UTF-8、NUL 和首字节转义。
    # 标题和起始引号均为 ASCII；从 " = " 和开引号之后的首字节开始。
    bv: bytes = _ir_to_bytes(ln)
    start: int = p + 4
    j: int = start
    while j < len(bv) and bv[j] != 34:
        if bv[j] == 92:
            j += 1
        j += 1
    if j >= len(bv):
        raise ValueError("ir_model: unterminated IR string: " + ln)
    tail: str = _ir_from_bytes(bv[j + 1:])
    marker: str = " (pub "
    if tail[0:len(marker)] != marker or not tail.endswith(")"):
        raise ValueError("ir_model: bad (pub N): " + ln)
    pub: int = ir_parse_int_text(tail[len(marker):len(tail) - 1], "string pub")
    raw: str = _ir_from_bytes(bv[start:j])
    return IRString(ir_unescape(raw), pub)


def ir_parse_class(ln: str, idx: int) -> IRClass:
    rest: str = ln[6:]
    sp: int = ir_find_sub(rest, " ")
    if sp < 0 or rest[0] != "c":
        raise ValueError("ir_model: bad class line: " + ln)
    cid: int = ir_parse_int_text(rest[1:sp], "class index")
    if cid != idx:
        raise ValueError("ir_model: non-contiguous class index: " + ln)
    rest2: str = rest[sp + 1:]
    p: int = ir_find_sub(rest2, " (")
    if p < 0:
        raise ValueError("ir_model: bad class line: " + ln)
    name: str = rest2[:p]
    tail: str = rest2[p + 2:]
    fsp: int = ir_find_sub(tail, " fields, vtable:")
    if fsp < 0:
        raise ValueError("ir_model: bad class line: " + ln)
    nfields: int = ir_parse_int_text(tail[:fsp], "class nfields")
    vt: str = tail[fsp + 16:]
    if len(vt) == 0 or vt[len(vt) - 1] != ")":
        raise ValueError("ir_model: bad class vtable: " + ln)
    vt = vt[:len(vt) - 1]
    vtable: list[int] = []
    toks: list[str] = ir_split_ws(vt)
    k: int = 0
    while k < len(toks):
        t: str = toks[k]
        if len(t) < 2 or t[0] != "f":
            raise ValueError("ir_model: bad vtable token: " + t)
        vtable.append(ir_parse_int_text(t[1:], "vtable func"))
        k += 1
    return IRClass(cid, name, nfields, vtable)


def ir_parse_func_start(ln: str) -> tuple[int, str, list[IRParam], str]:
    rest: str = ln[5:]
    sp: int = ir_find_sub(rest, " ")
    if sp < 0 or rest[0] != "f":
        raise ValueError("ir_model: bad func line: " + ln)
    fidx: int = ir_parse_int_text(rest[1:sp], "func index")
    rest2: str = rest[sp + 1:]
    q1: int = ir_find_sub(rest2, "(")
    if q1 < 0:
        raise ValueError("ir_model: bad func line: " + ln)
    label: str = rest2[:q1]
    depth: int = 0
    q2: int = -1
    i: int = q1
    while i < len(rest2):
        c: str = rest2[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                q2 = i
                break
        i += 1
    if q2 < 0:
        raise ValueError("ir_model: unterminated func params: " + ln)
    params: list[IRParam] = ir_parse_params(rest2[q1 + 1:q2])
    tail: str = rest2[q2 + 1:]
    ar: int = ir_find_sub(tail, " -> ")
    if ar < 0:
        raise ValueError("ir_model: bad func return: " + ln)
    rettxt: str = ir_strip(tail[ar + 4:])
    if len(rettxt) < 2 or not rettxt.endswith(" {"):
        raise ValueError("ir_model: func header missing ' {': " + ln)
    return (fidx, label, params, rettxt[:len(rettxt) - 2])


def ir_parse_block_start(ln: str) -> tuple[int, str]:
    if not ln.startswith("bb"):
        raise ValueError("ir_model: bad block line: " + ln)
    colon: int = ir_find_sub(ln, ":")
    if colon < 0:
        raise ValueError("ir_model: bad block line: " + ln)
    numtxt: list[str] = ir_split_ws(ln[2:colon])
    if not numtxt:
        raise ValueError("ir_model: bad block line: " + ln)
    bnum: int = ir_parse_int_text(numtxt[0], "block number")
    p1: int = ir_find_sub(ln, "(")
    p2: int = ir_find_sub(ln, ")")
    name: str = ""
    if p1 >= 0 and p2 > p1:
        name = ln[p1 + 1:p2]
    return (bnum, name)


def ir_parse_func(lines: list[str], start: int) -> tuple[IRFunc, int]:
    hdr: tuple[int, str, list[IRParam], str] = ir_parse_func_start(lines[start])
    i: int = start + 1
    if i >= len(lines):
        raise ValueError("ir_model: truncated func")
    sl: str = lines[i]
    if len(sl) < 8 or not sl.startswith("  slots:"):
        raise ValueError("ir_model: expected slots line: " + sl)
    slot_tys: list[str] = ir_split_slot_decls(sl[8:])
    i += 1
    blocks: list[IRBlock] = []
    while i < len(lines):
        ln: str = lines[i]
        if ln == "}":
            f: IRFunc = IRFunc(hdr[0], hdr[1], hdr[3], hdr[2], slot_tys, blocks)
            return (f, i + 1)
        if ln.startswith("bb"):
            bs: tuple[int, str] = ir_parse_block_start(ln)
            if bs[0] != len(blocks):
                raise ValueError("ir_model: non-contiguous block number: " + ln)
            blocks.append(IRBlock(bs[0], bs[1], []))
            i += 1
            continue
        if len(ln) > 3 and ln.startswith("  ") and ln[2] != " ":
            if not blocks:
                raise ValueError("ir_model: instruction outside block: " + ln)
            blocks[len(blocks) - 1].insts.append(ir_parse_inst(ln[2:]))
            i += 1
            continue
        raise ValueError("ir_model: unexpected line in func body: " + ln)
    raise ValueError("ir_model: truncated func (missing '}')")


def ir_parse_text(text: str) -> IRModule:
    m: IRModule = IRModule()
    lines: list[str] = text.split(NL)
    i: int = 0
    while i < len(lines):
        ln: str = lines[i]
        if ln == "":
            i += 1
            continue
        if ln[0:len(IR_HDR)] == IR_HDR:
            m.hdr_globals = ir_parse_int_text(ir_strip(ln[len(IR_HDR):]), "globals count")
            i += 1
            continue
        if ln.startswith("global "):
            m.globals.append(ir_parse_global(ln, len(m.globals)))
            i += 1
            continue
        if ln.startswith("string "):
            m.strings.append(ir_parse_string(ln, len(m.strings)))
            i += 1
            continue
        if ln.startswith("class "):
            m.classes.append(ir_parse_class(ln, len(m.classes)))
            i += 1
            continue
        if ln.startswith("func "):
            r: tuple[IRFunc, int] = ir_parse_func(lines, i)
            if r[0].index != len(m.funcs):
                raise ValueError("ir_model: non-contiguous func index: f" + str(r[0].index))
            m.funcs.append(r[0])
            i = r[1]
            continue
        raise ValueError("ir_model: unexpected IR line: " + ln)
    if len(m.funcs) == 0:
        raise ValueError("ir_model: IR text has no functions")
    if m.hdr_globals != len(m.globals):
        raise ValueError("ir_model: header globals count mismatch: " + str(m.hdr_globals)
                         + " vs " + str(len(m.globals)))
    return m


def ir_roundtrip_text(text: str) -> str:
    return ir_emit_text(ir_parse_text(text))


def ir_roundtrip_ok(text: str) -> bool:
    return ir_roundtrip_text(text) == text


# ── 发射（dump_ir 的正变换；parse->emit 对 canonical IR 逐字节相同）──────────
# 结构行顺序与 dump_ir 一致：头注释 -> globals -> strings -> classes -> 空行 ->
# 每个 func（header/slots/bb*/"}"/空行）；函数/块号一律用**列表下标**重编号
# （pass 增删块后发射即得到连续编号；canonical 输入的编号本来连续）。
def ir_emit_text(m: IRModule) -> str:
    lines: list[str] = [IR_HDR + str(len(m.globals))]
    for index, item in enumerate(m.globals):
        lines.append("global g" + str(index) + " " + item.name + " : " + item.ty)
    for index, literal in enumerate(m.strings):
        lines.append("string #" + str(index) + " = \"" + ir_escape(literal.text) +
                     "\" (pub " + str(literal.pub) + ")")
    for index, cls in enumerate(m.classes):
        vtable: str = ""
        for entry in cls.vtable:
            vtable += " f" + str(entry)
        lines.append("class c" + str(index) + " " + cls.name + " (" + str(cls.nfields) +
                     " fields, vtable:" + vtable + ")")
    lines.append("")
    for index, func in enumerate(m.funcs):
        params: str = ""
        for position, param in enumerate(func.params):
            if position > 0:
                params += ", "
            params += "s" + str(param.slot) + ":" + param.ty
        lines.append("func f" + str(index) + " " + func.label + "(" + params + ") -> " + func.ret + " {")
        slots: str = "  slots:"
        for slot, ty in enumerate(func.slot_tys):
            slots += " s" + str(slot) + "=" + ty
        lines.append(slots)
        for block_id, block in enumerate(func.blocks):
            lines.append("bb" + str(block_id) + " (" + block.name + "):")
            for inst in block.insts:
                lines.append(ir_inst_line(inst))
        lines.append("}")
        lines.append("")
    return NL.join(lines) + NL


def ir_parse_file(path: str) -> IRModule:
    f = open(path, "r")
    text: str = f.read()
    f.close()
    return ir_parse_text(text)


def ir_emit_file(m: IRModule, path: str) -> None:
    f = open(path, "w")
    f.write(ir_emit_text(m))
    f.close()


# ── 遍历 / 别名（pass 统一入口）──────────────────────────────────────────
def ir_func_blocks(f: IRFunc) -> list[IRBlock]:
    return f.blocks


def ir_block_insts(b: IRBlock) -> list[IRInst]:
    return b.insts


def ir_inst_op(ins: IRInst) -> str:
    return ins.op


def ir_func_find_block(f: IRFunc, number: int) -> IRBlock:
    if number < 0 or number >= len(f.blocks):
        raise ValueError("ir_model: block out of range: " + str(number))
    return f.blocks[number]


def ir_find_func(m: IRModule, label: str) -> int:
    i: int = 0
    while i < len(m.funcs):
        if m.funcs[i].label == label:
            return i
        i += 1
    return -1


# ── CFG（块后继/前驱；后继由终止指令的操作数决定，非终止视为 fallthrough）──
def ir_inst_bb_targets(ins: IRInst) -> list[int]:
    res: list[int] = []
    if ins.op == "jump" or ins.op == "branch":
        if ins.operands.target < 0:
            raise ValueError("ir_model: bad block ref: " + ins.args)
        res.append(ins.operands.target)
        if ins.op == "branch":
            if ins.operands.target2 < 0:
                raise ValueError("ir_model: bad branch args: " + ins.args)
            res.append(ins.operands.target2)
    return res


def ir_block_succs(f: IRFunc, bi: int) -> list[int]:
    b: IRBlock = f.blocks[bi]
    if len(b.insts) > 0:
        last: IRInst = b.insts[len(b.insts) - 1]
        tg: list[int] = ir_inst_bb_targets(last)
        if tg:
            return tg
        # 修正：终止指令（return）没有后继，不能按布局 fallthrough 补边。
        # 原实现只对 jump/branch 取目标，return 收尾的块（语料 1,046 个 return、
        # 其中非函数尾块 29 个）会被错误地补上「下一块」边，LICM 的自然循环/
        # 前台块判定会因此看到不存在的入口边。C++ loopcfg::build_cfg 对
        # is_terminator 的块不补 fallthrough（jump/branch/return 全算终止）。
        if ir_op_in(IR_TERMINATORS, last.op) == 1:
            return []
    if bi + 1 < len(f.blocks):
        fall: list[int] = [bi + 1]
        return fall
    return []


def ir_func_succs(f: IRFunc) -> list[list[int]]:
    res: list[list[int]] = []
    bi: int = 0
    while bi < len(f.blocks):
        res.append(ir_block_succs(f, bi))
        bi += 1
    return res


def ir_func_preds(f: IRFunc) -> list[list[int]]:
    succ: list[list[int]] = ir_func_succs(f)
    res: list[list[int]] = []
    bi: int = 0
    while bi < len(f.blocks):
        res.append([])
        bi += 1
    bi = 0
    while bi < len(succ):
        k: int = 0
        while k < len(succ[bi]):
            t: int = succ[bi][k]
            if t < 0 or t >= len(f.blocks):
                raise ValueError("ir_model: block target out of range: bb" + str(t))
            res[t].append(bi)
            k += 1
        bi += 1
    return res


# ── use-def（vreg 单赋值 + 使用计数；DCE/常量传播/LICM 的前置数据）──────
# max(文本最大 vreg+1, f.vreg_size)——有 lower 交接时 = C++ vreg_ty.size()。
def ir_func_vreg_count(f: IRFunc) -> int:
    nv: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.dst >= 0 and ins.dst + 1 > nv:
                nv = ins.dst + 1
            k: int = 0
            while k < len(ins.uses):
                if ins.uses[k] + 1 > nv:
                    nv = ins.uses[k] + 1
                k += 1
            ii += 1
        bi += 1
    if f.vreg_size > nv:
        return f.vreg_size
    return nv


def ir_func_use_def(f: IRFunc) -> IRUseDef:
    nv: int = ir_func_vreg_count(f)
    ud: IRUseDef = IRUseDef(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.dst >= 0:
                if ins.dst < nv:
                    ud.def_blk[ins.dst] = bi
                    ud.def_pos[ins.dst] = ii
            k: int = 0
            while k < len(ins.uses):
                v: int = ins.uses[k]
                if v < nv:
                    ud.uses[v] += 1
                k += 1
            ii += 1
        bi += 1
    return ud


def ir_func_use_counts(f: IRFunc) -> list[int]:
    ud: IRUseDef = ir_func_use_def(f)
    return ud.uses


def ir_func_def_of(f: IRFunc, v: int) -> tuple[int, int]:
    ud: IRUseDef = ir_func_use_def(f)
    if v < 0 or v >= ud.nv:
        return (-1, -1)
    return (ud.def_blk[v], ud.def_pos[v])


# 函数级结构自检（0 = 全过）：重复定义 / 使用未定义 vreg / 块目标越界。
# check 工具把它作为「use-def 构建正确」的附加证据；pass 自身不做修复。
def ir_func_check(f: IRFunc) -> list[int]:
    nv: int = ir_func_vreg_count(f)
    ud: IRUseDef = ir_func_use_def(f)
    dup: int = 0
    undef: int = 0
    badtgt: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.dst >= 0 and ins.dst < nv:
                if ud.def_blk[ins.dst] != bi or ud.def_pos[ins.dst] != ii:
                    dup += 1
            k: int = 0
            while k < len(ins.uses):
                if ins.uses[k] >= nv:
                    undef += 1
                k += 1
            ii += 1
        bi += 1
    bi = 0
    while bi < len(f.blocks):
        b: IRBlock = f.blocks[bi]
        if len(b.insts) > 0:
            tg: list[int] = ir_inst_bb_targets(b.insts[len(b.insts) - 1])
            k: int = 0
            while k < len(tg):
                if tg[k] < 0 or tg[k] >= len(f.blocks):
                    badtgt += 1
                k += 1
        bi += 1
    res: list[int] = [dup, undef, badtgt]
    return res


# ── 常量池 / 字符串池维护 ───────────────────────────────────────────────
def ir_find_string(m: IRModule, text: str) -> int:
    i: int = 0
    while i < len(m.strings):
        if m.strings[i].text == text:
            return i
        i += 1
    return -1


def ir_string_intern(m: IRModule, text: str) -> int:
    i: int = ir_find_string(m, text)
    if i >= 0:
        return i
    m.strings.append(IRString(text, len(text)))
    return len(m.strings) - 1


def ir_string_text(m: IRModule, idx: int) -> str:
    if idx < 0 or idx >= len(m.strings):
        raise ValueError("ir_model: string index out of range: #" + str(idx))
    return m.strings[idx].text
