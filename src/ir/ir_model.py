# ── R45 irframe：结构化 IR 框架（canonical IR 文本 <-> 对象模型 + pass 驱动）──
#
# 目标（docs/arch/97-r43-r44-results.md §3）：tier C/D 优化 pass（inline/LICM/BCE/
# 去虚拟化）必须改 CFG/块编号/vreg 定义，文本层 pass 只够 tier A/B。本文件把
# selfhost/lower_mod.py dump_ir 产出的 canonical IR 文本解析成 Module/Func/Block/
# Inst 对象模型，提供 pass 注册/遍历/CFG/use-def/常量池维护接口，并保证
#「parse -> emit 逐字节相同」（tools/selfhost_irframe_check.py 对全部 335 个
# canonical 用例做校验，编译后二进制与 plain Python 双口径）。
#
# 拼接顺序（tools/selfhost_manifest.py 的 "ir" 组）：lower -> ir -> opt -> pc。
# 默认路径（pa_compiler 不加 --opt）零调用：lower 文本直接落盘，逐字节不变。
# 本文件不 import 任何模块，只依赖内置名：与 spliced compiler 的单模块语义一致
# （opt_fold.py 用裸名调用本文件，见 selfhost/opt_fold.py 的 R45 迁移说明）。
#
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
# 之后，不是 def（R44 optspike 的 use-count 陷阱；本文件只在操作数侧扫 vreg）。
#
# pass 编写约定（tier C 起）：
#   1) 只通过本文件 API 读写（ir_inst_set/ir_block_insts/ir_func_succs 等），
#      不手写 IR 文本；未改动的指令 render 必须与原文逐字节相同（框架保证）。
#   2) 新 pass = selfhost/opt_<name>.py 里 def opt_pass_<name>(m: IRModule) ->
#      list[int]（返回 [folded, branch_folded, deleted, changed_funcs] 增量），
#      再在 IR_PASS_ORDER 追加名字、在 ir_run_pass 里加一行 dispatch。
#   3) 遇未知形态 raise ValueError（fail-closed，不许静默跳过）。
NL: str = chr(10)

# IR dump 头部注释前缀（模块级 globals 计数）。
IR_HDR: str = "; globals: "

# 终止指令（块后继由它们决定；其余指令按 fallthrough 取下一块）。R60：gen.* 的
# yield/await/rethrow/done 也是终止指令（C++ loopcfg::is_terminator 的 Gen* 分支）。
IR_TERMINATORS: list[str] = ["jump", "branch", "return", "gen.yield", "gen.await", "gen.rethrow", "gen.done"]

# canonical IR 指令全集（lower_mod.dump_ir 的发射面；parse 对未知 op fail-closed）。
IR_ALL_OPS: list[str] = [
    "const.int", "const.float", "const.str", "const.big", "const.none",
    "load.global", "store.global", "func.addr", "load.slot", "store.slot",
    # R88：C 全局变量（.cpya 的 extern var）：load.extern vN / store.extern vN, %a。
    "load.extern", "store.extern",
    "slot.addr", "convert", "len", "class.addr", "class.extaddr", "obj.new",
    "bin.add", "bin.sub", "bin.mul", "bin.div", "bin.floordiv", "bin.mod",
    "bin.pow", "bin.and", "bin.or", "bin.xor", "bin.shl", "bin.shr",
    "un.neg", "un.pos", "un.bitnot", "un.not",
    "cmp.lt", "cmp.le", "cmp.gt", "cmp.ge", "cmp.eq", "cmp.ne",
    "branch", "jump", "return",
    # R47：`call` = 函数值间接调用（R46 pymod 后 canonical 路径新增；C++ IrOp::CallPtr）。
    # 补全集后 --opt=* 才能解析这些用例（默认路径本来就不经过 IR 模型，一直正常）。
    "call.direct", "call.rt", "call.extern", "vcall", "vcall.static", "call", "super.vcall",
    # R46 pymod：canonical 路径的 `import.module mK` 模块接入指令（无 def/无 vreg
    # 操作数；R47 前 IR 框架不认识它，导致 --opt=* 在 5 个 stdlib_pymod 用例上
    # fail-closed。补进全集后这些用例能正常走 opt 链路（parse->emit 逐字节不变）。
    "import.module",
    "list.new", "tuple.new", "index.get", "index.get.unchecked", "index.set",
    # R49 ILV：守卫已证的 unchecked 存储（C++ IrOp::IndexStoreUnchecked；文本
    # "index.set.unchecked %base[%idx] = %value"，无 dst）。
    "index.set.unchecked",
    "field.get", "field.set",
    "struct.new", "struct.copy", "field.get1", "field.get1s", "field.get2",
    "field.get2s", "field.get4", "field.get4u", "field.get4f", "field.addr",
    "field.set1", "field.set2", "field.set4", "field.set4f",
    # R89 scalar/ptr：C 指针解引用（stage0 IrOp::PtrLoad/PtrStore；store 的 ``=``
    # 在操作数后，ir_parse_inst 与 index.set 同口径不当作 def）。
    "ptr.load", "ptr.load4f", "ptr.store", "ptr.store1", "ptr.store2",
    "ptr.store4", "ptr.store4f",
    # R49 P0：`mov` = 同一性比较前的机器字拷贝（C++ IrOp::Mov，lower_cmp_single
    # 的 as_bits 发；canonical 路径此前没有该指令）。
    "mov",
    "eh.begin", "eh.end", "eh.landing.pad",
    # R57：setjmp/func.code（17 例 --opt=* fail-closed）；R60：gen.* 状态机 op 同因缺模型
    # 使 24 例 async/生成器 fail-closed（C++ IrOp::Gen* 的 dump 面，src/ir/ir.cpp）。
    "setjmp", "func.code",
    # gen.new/set = 包装构造；gen.state/closing/exc/sent/take.exc = resume 读帧状态；gen.yield/await/done/rethrow = 终止面。
    "gen.new", "gen.set", "gen.state", "gen.closing", "gen.sent", "gen.yield",
    "gen.await", "gen.exc", "gen.take.exc", "gen.rethrow", "gen.done",
]

# DCE 纯指令白名单（R44 opt_fold.OPT_PURE 迁入：C++ optdetail::inst_is_pure 的
# int 标量子集；不收 const.str/field.get/index.get.unchecked/ptr.load/load.extern/
# const.big/convert —— 进白名单前需逐个证明 RC/异常口径）。
IR_PURE_OPS: list[str] = [
    "const.int", "const.float", "const.none", "mov", "load.slot",
    "load.global", "func.addr", "un.neg", "un.bitnot", "un.not",
    "cmp.eq", "cmp.ne", "cmp.lt", "cmp.le", "cmp.gt", "cmp.ge",
    "bin.add", "bin.sub", "bin.mul", "bin.and", "bin.or", "bin.xor",
    "len",
]

# int 常量折叠安全集（C++ bin_is_safe_int 同集；除零/取模在 may_raise 判据前保守不做）。
IR_BIN_INT_OPS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and",
                            "bin.or", "bin.xor"]
# int 一元折叠（un.pos 由 lower 理平、不在 IR；保留判据表供扩展）。
IR_UN_INT_OPS: list[str] = ["un.neg", "un.bitnot"]

# R57：优化元信息交接池在 ir_optmeta.py（ir 组第二段，拼接在 ir_model 之后并置
# IR_OPT_META_READY=1）。本文件单独 exec 的工具里 ready=0 -> parse 跳过 apply。
IR_OPT_META_READY: int = 0

# pass 注册表（顺序 = 执行顺序；新 pass 在此追加 + ir_run_pass 加 dispatch 分支）。
# R46：新增 stdout 侧 LICM（selfhost/opt_licm.py）。
# R47：新增 BCE（selfhost/opt_bce.py，C++ intloop_bce.cpp 的 R22 while-BCE 移植）。
# R49：新增 ILV（selfhost/opt_ilv.py，C++ version_bounds_affine 移植）。
# R50：新增 inline（selfhost/opt_inline.py，C++ inline#1/rewrite_direct_calls/inline#2 链）。
# R56：新增 ifconv（selfhost/opt_ifconv.py，C++ if_convert_accumulators 移植）。
# R57c：新增 rotate_old/rotate_relaxed + rc_redundant_pairs/rc_immortal_elide
# （selfhost/opt_rotate.py / opt_rc.py，C++ loop_rotate.cpp #18/#26 与 rc.cpp #27/#30）。
# R58：新增 self_unroll（C++ #5，纯标量自递归单层展开；selfhost/opt_selfun.py）。
# R59：新增 unroll(#9)/gpromote(#14)/dict(#11,#12,#15)/vbounds(#17)/cse(#20)/lptr(#32)/and(#33)/arghoist(#34)。
# R60 P0：新增 thread_jump_blocks（C++ intloop.cpp #23，loop_opt&1 默认开；opt_jump.py）。
IR_PASS_ORDER: list[str] = ["fold", "inline", "self_unroll", "exc_direct", "licm", "forward_slot_loads", "unroll_const_loops", "forward_global_loads", "cse", "dict_bump", "dict_tryget", "ifconv", "gpromote", "vbounds", "rotate_old", "ilv", "bce", "rotate_relaxed", "rc_redundant_pairs", "parity_fuse", "rc_unknown_specialize", "rc_immortal_elide", "list_data_ptr", "and_chain", "arg_hoist", "thread_jump_blocks"]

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
    # 一条指令的**结构化**字段：dst/dash 决定前缀，op + args 决定指令体，typ/line
    # 是 dump 的 "  ; <typ> @<line>" 注解（line=0 不写 @N；typ="" 不写类型）；args 是
    # 操作数原文（canonical render 唯一依据）；uses 是派生 vreg 读表（改 args 须 refresh）。
    def __init__(self) -> None:
        self.dst: int = -1      # def 的 vreg 号；-1 = 无 def（"_ =" 或纯指令）
        self.dash: int = 0      # 1 = 文本有 "_ = " 前缀（有副作用的 void 调用/存储）
        self.op: str = ""
        self.args: str = ""
        self.typ: str = ""      # 注解类型（仅 def 指令非空）
        self.line: int = 0      # 源行号（0 = dump 无 @N）
        # R72 M4：内联后指令**原函数下标**（-1 = 本函数）。只用于 traceback 的 .Ldbg
        # 表归因（stage0 Inst.debug_origin 同构）；IR dump 不打印 → 进程内池交接。
        self.origin: int = -1
        self.rw_slot: int = -1  # DictTryGet 写槽号，文本 IR 不含此元数据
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
        # R57/R61：lower 进程内交接（-1/0 = 未知，退文本口径）；见 ir_optmeta.py。
        self.vreg_size: int = 0
        self.handler_flag: int = -1
        self.closure_flag: int = -1  # R61 闭包形态：-1 未交接；0 无；1 env_slot>=0；2 cells；3 两者


class IRModule:
    def __init__(self) -> None:
        self.globals: list[IRGlobal] = []
        self.strings: list[IRString] = []
        self.classes: list[IRClass] = []
        self.funcs: list[IRFunc] = []
        # 头部 "; globals: N" 的原值（parse 校验 N == len(globals)，emit 用 len）。
        self.hdr_globals: int = 0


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
    cur: str = ""
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c == " " or c == "\t":
            if cur != "":
                out.append(cur)
                cur = ""
        else:
            cur += c
        i += 1
    if cur != "":
        out.append(cur)
    return out


def ir_zero_list(n: int) -> list[int]:
    res: list[int] = []
    i: int = 0
    while i < n:
        res.append(0)
        i += 1
    return res


def ir_minus_list(n: int) -> list[int]:
    res: list[int] = []
    i: int = 0
    while i < n:
        res.append(-1)
        i += 1
    return res


def ir_op_in(table: list[str], op: str) -> int:
    i: int = 0
    while i < len(table):
        if table[i] == op:
            return 1
        i += 1
    return 0


# 从文本里扫出全部 %<digits>（操作数 vreg 读取序；"%" 在 canonical IR 只用于 vreg）。
def ir_vregs_in(s: str) -> list[int]:
    res: list[int] = []
    i: int = 0
    while i < len(s):
        if s[i] == "%":
            j: int = ir_digits_end(s, i + 1)
            if j == i + 1:
                raise ValueError("ir_model: '%' without vreg digits: " + s)
            res.append(int(s[i + 1:j]))
            i = j
        else:
            i += 1
    return res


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
def ir_escape(s: str) -> str:
    # 带 surrogateescape：plain Python harness 用该处理器读 IR（原始字节→U+DC80..U+DCFF）；pa 侧 encode 忽略实参。
    bv: bytes = s.encode("utf-8", "surrogateescape")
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
    return bytes(out).decode("utf-8", "surrogateescape")


def ir_unescape(raw: str) -> str:
    bv: bytes = raw.encode("utf-8", "surrogateescape")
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
    return bytes(out).decode("utf-8", "surrogateescape")


# ── 指令解析 / 发射（dump_ir 的逐字节逆变换）────────────────────────────
# 行格式：[%dst = | _ = ]<op>[ <args>]  [  ; <typ>][ @<line>]
#   * 前缀只认 lhs=="_" 或 %<digits>：index.set/field.set 的 " = " 在操作数后，
#     不是 def（R44 optspike use-count 陷阱）。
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
    if ins.op == "super" and tail[0:1] == "[":
        ins.op = "super.vcall"
    ins.args = tail[1:] if tail[0:1] == " " else tail
    if ir_op_in(IR_ALL_OPS, ins.op) == 0:
        raise ValueError("ir_model: unknown IR op '" + ins.op + "': " + raw)
    ins.uses = ir_vregs_in(ins.args)
    return ins


def ir_inst_refresh(ins: IRInst) -> None:
    ins.uses = ir_vregs_in(ins.args)


# pass 改写的唯一入口：同时更新结构化字段与 uses（args 一律用 canonical render 文本）。
def ir_inst_set(ins: IRInst, dst: int, dash: int, op: str, args: str) -> None:
    if ir_op_in(IR_ALL_OPS, op) == 0:
        raise ValueError("ir_model: unknown IR op in ir_inst_set: " + op)
    ins.dst = dst
    ins.dash = dash
    ins.op = op
    ins.args = args
    ins.rw_slot = -1
    ins.uses = ir_vregs_in(args)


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
    return r


# 指令读过的 vreg（结构化 uses 的别名；def 不算 use）。
def ir_inst_arg_vregs(ins: IRInst) -> list[int]:
    return ins.uses


def ir_inst_is(ins: IRInst, op: str) -> int:
    if ins.op == op:
        return 1
    return 0


# 顶层逗号切分（尊重 [] 与 () 嵌套）：slot 类型/参数/操作数列表共用。
def ir_split_top_commas(s: str) -> list[str]:
    out: list[str] = []
    cur: str = ""
    depth: int = 0
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c == "[" or c == "(":
            depth += 1
        elif c == "]" or c == ")":
            depth -= 1
        if c == "," and depth == 0:
            out.append(ir_strip(cur))
            cur = ""
        else:
            cur += c
        i += 1
    if ir_strip(cur) != "":
        out.append(ir_strip(cur))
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
            if c == "[" or c == "(":
                depth += 1
            elif c == "]" or c == ")":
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
    if ln[0:8] != "string #":
        raise ValueError("ir_model: bad string line: " + ln)
    p: int = ir_find_sub(ln, " = \"")
    if p < 0 or p < 8:
        raise ValueError("ir_model: bad string line: " + ln)
    sidx: int = ir_parse_int_text(ln[8:p], "string index")
    if sidx != idx:
        raise ValueError("ir_model: non-contiguous string index: " + ln)
    # IR 字符串行可含任意 bytes，包括非法 UTF-8、NUL 和首字节转义。
    # 标题和起始引号均为 ASCII；从 " = " 和开引号之后的首字节开始。
    bv: bytes = ln.encode("utf-8", "surrogateescape")
    start: int = p + 4
    j: int = start
    while j < len(bv) and bv[j] != 34:
        if bv[j] == 92:
            j += 1
        j += 1
    if j >= len(bv):
        raise ValueError("ir_model: unterminated IR string: " + ln)
    tail: str = bv[j + 1:].decode("utf-8", "surrogateescape")
    marker: str = " (pub "
    if tail[0:len(marker)] != marker or tail[len(tail) - 1:] != ")":
        raise ValueError("ir_model: bad (pub N): " + ln)
    pub: int = ir_parse_int_text(tail[len(marker):len(tail) - 1], "string pub")
    raw: str = bv[start:j].decode("utf-8", "surrogateescape")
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
    if len(rettxt) < 2 or rettxt[len(rettxt) - 2:] != " {":
        raise ValueError("ir_model: func header missing ' {': " + ln)
    return (fidx, label, params, rettxt[:len(rettxt) - 2])


def ir_parse_block_start(ln: str) -> tuple[int, str]:
    if ln[0:2] != "bb":
        raise ValueError("ir_model: bad block line: " + ln)
    colon: int = ir_find_sub(ln, ":")
    if colon < 0:
        raise ValueError("ir_model: bad block line: " + ln)
    numtxt: list[str] = ir_split_ws(ln[2:colon])
    if len(numtxt) == 0:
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
    if len(sl) < 8 or sl[0:8] != "  slots:":
        raise ValueError("ir_model: expected slots line: " + sl)
    slot_tys: list[str] = ir_split_slot_decls(sl[8:])
    i += 1
    blocks: list[IRBlock] = []
    while i < len(lines):
        ln: str = lines[i]
        if ln == "}":
            f: IRFunc = IRFunc(hdr[0], hdr[1], hdr[3], hdr[2], slot_tys, blocks)
            return (f, i + 1)
        if ln[0:2] == "bb":
            bs: tuple[int, str] = ir_parse_block_start(ln)
            if bs[0] != len(blocks):
                raise ValueError("ir_model: non-contiguous block number: " + ln)
            blocks.append(IRBlock(bs[0], bs[1], []))
            i += 1
            continue
        if len(ln) > 3 and ln[0:2] == "  " and ln[2] != " ":
            if len(blocks) == 0:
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
        if ln[0:7] == "global ":
            m.globals.append(ir_parse_global(ln, len(m.globals)))
            i += 1
            continue
        if ln[0:7] == "string ":
            m.strings.append(ir_parse_string(ln, len(m.strings)))
            i += 1
            continue
        if ln[0:6] == "class ":
            m.classes.append(ir_parse_class(ln, len(m.classes)))
            i += 1
            continue
        if ln[0:5] == "func ":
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
    # R57：装 lower 交来的每函数优化元信息（ir_optmeta.py；未拼接时跳过）。
    if IR_OPT_META_READY == 1:
        ir_apply_opt_meta(m)
    return m


def ir_roundtrip_text(text: str) -> str:
    return ir_emit_text(ir_parse_text(text))


def ir_roundtrip_ok(text: str) -> int:
    out: str = ir_roundtrip_text(text)
    if out == text:
        return 1
    return 0


# ── 发射（dump_ir 的正变换；parse->emit 对 canonical IR 逐字节相同）──────────
# 结构行顺序与 dump_ir 一致：头注释 -> globals -> strings -> classes -> 空行 ->
# 每个 func（header/slots/bb*/"}"/空行）；函数/块号一律用**列表下标**重编号
# （pass 增删块后发射即得到连续编号；canonical 输入的编号本来连续）。
def ir_emit_text(m: IRModule) -> str:
    lines: list[str] = []
    lines.append(IR_HDR + str(len(m.globals)))
    i: int = 0
    while i < len(m.globals):
        g: IRGlobal = m.globals[i]
        lines.append("global g" + str(i) + " " + g.name + " : " + g.ty)
        i += 1
    i = 0
    while i < len(m.strings):
        s: IRString = m.strings[i]
        lines.append("string #" + str(i) + " = \"" + ir_escape(s.text) +
                     "\" (pub " + str(s.pub) + ")")
        i += 1
    i = 0
    while i < len(m.classes):
        c: IRClass = m.classes[i]
        vt: str = ""
        j: int = 0
        while j < len(c.vtable):
            vt += " f" + str(c.vtable[j])
            j += 1
        lines.append("class c" + str(i) + " " + c.name + " (" + str(c.nfields) +
                     " fields, vtable:" + vt + ")")
        i += 1
    lines.append("")
    i = 0
    while i < len(m.funcs):
        f: IRFunc = m.funcs[i]
        ptxt: str = ""
        j = 0
        while j < len(f.params):
            if j > 0:
                ptxt += ", "
            ptxt += "s" + str(f.params[j].slot) + ":" + f.params[j].ty
            j += 1
        lines.append("func f" + str(i) + " " + f.label + "(" + ptxt + ") -> " +
                     f.ret + " {")
        stxt: str = "  slots:"
        j = 0
        while j < len(f.slot_tys):
            stxt += " s" + str(j) + "=" + f.slot_tys[j]
            j += 1
        lines.append(stxt)
        bi: int = 0
        while bi < len(f.blocks):
            b: IRBlock = f.blocks[bi]
            lines.append("bb" + str(bi) + " (" + b.name + "):")
            ii: int = 0
            while ii < len(b.insts):
                lines.append(ir_inst_line(b.insts[ii]))
                ii += 1
            bi += 1
        lines.append("}")
        lines.append("")
        i += 1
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
    if ins.op == "jump":
        res.append(ir_parse_bb(ins.args))
    elif ins.op == "branch":
        toks: list[str] = ir_split_top_commas(ins.args)
        if len(toks) != 3:
            raise ValueError("ir_model: bad branch args: " + ins.args)
        res.append(ir_parse_bb(toks[1]))
        res.append(ir_parse_bb(toks[2]))
    return res


def ir_block_succs(f: IRFunc, bi: int) -> list[int]:
    b: IRBlock = f.blocks[bi]
    if len(b.insts) > 0:
        last: IRInst = b.insts[len(b.insts) - 1]
        tg: list[int] = ir_inst_bb_targets(last)
        if len(tg) > 0:
            return tg
        # R46 修正：终止指令（return）没有后继，不能按布局 fallthrough 补边。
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
# R57：max(文本最大 vreg+1, f.vreg_size)——有 lower 交接时 = C++ vreg_ty.size()。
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


# ── pass 注册 / 驱动（R45 起；tier C/D pass 按此接入）────────────────────
# 注册 = 在 IR_PASS_ORDER 追加名字 + 在 ir_run_pass 加 dispatch；pass 函数返回
# [folded, branch_folded, deleted, changed_funcs] 增量（无对应概念填 0）。


def ir_pass_registered(name: str) -> int:
    return ir_op_in(IR_PASS_ORDER, name)


def ir_run_pass(m: IRModule, name: str) -> list[int]:
    if name == "fold":
        return opt_pass_fold(m)
    if name == "inline":
        return opt_pass_inline(m)
    if name == "self_unroll":
        return opt_pass_self_unroll(m)
    if name == "exc_direct":
        return opt_pass_exc_direct(m)
    if name == "licm":
        return opt_pass_licm(m)
    if name == "forward_slot_loads":
        return opt_pass_forward_slot_loads(m)
    if name == "unroll_const_loops":
        return opt_pass_unroll_const_loops(m)
    if name == "forward_global_loads":
        return opt_pass_forward_global_loads(m)
    if name == "dict_bump":
        return opt_pass_dict_bump(m)
    if name == "dict_tryget":
        return opt_pass_dict_tryget(m)
    if name == "cse":  # R59：C++ 槽 #20 cse#1（#22 cse#2 是 LOOP_OPT 门控）
        return opt_pass_cse(m)
    if name == "thread_jump_blocks":  # R60 P0：C++ 槽 #23（loop_opt&1 默认开）
        return opt_pass_thread_jump_blocks(m)
    if name == "rotate_old":
        return opt_pass_rotate_old(m)
    if name == "rotate_relaxed":
        return opt_pass_rotate_relaxed(m)
    if name == "ifconv":
        return opt_pass_ifconv(m)
    if name == "gpromote":
        return opt_pass_gpromote(m)
    if name == "vbounds":
        return opt_pass_vbounds(m)
    if name == "ilv":
        return opt_pass_ilv(m)
    if name == "bce":
        return opt_pass_bce(m)
    if name == "rc_redundant_pairs":
        return opt_pass_rc_redundant_pairs(m)
    if name == "parity_fuse":
        return opt_pass_parity_fuse(m)
    if name == "rc_unknown_specialize":
        return opt_pass_rc_unknown_specialize(m)
    if name == "rc_immortal_elide":
        return opt_pass_rc_immortal_elide(m)
    if name == "list_data_ptr":
        return opt_pass_list_data_ptr(m)
    if name == "and_chain":
        return opt_pass_and_chain(m)
    if name == "arg_hoist":
        return opt_pass_arg_hoist(m)
    raise ValueError("ir_model: unknown IR pass: " + name)
