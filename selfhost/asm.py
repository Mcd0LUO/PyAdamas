# selfhost/asm.py —— 后端自举第二步：IR 文本 -> x86-64 asm（-O0，与 stage0 `pyadamas asm -O0` 逐字节对拍）
#
# 输入：stage0 `pyadamas ir -O0 <src>` 的文本 dump + 源文件路径。
# 输出：stdout 上的 GNU as 汇编，目标是与 stage0 后端对同一 IR 的发射结果逐字节相同。
#
# 支持子集（边界见 docs/arch/69-selfhost-asm.md）：
#   * 命名槽：int/bool 参数与局部变量，按 -O0 的「热度」规则提升到 callee-saved 寄存器
#     （PYADAMAS_NO_RA=1 口径），含帧布局/序言/尾声/CFI；
#   * 多基本块：if/while 的 jump/branch/label 编号、循环头 .p2align 5 对齐、逐行调试表；
#   * 直接调用 call.direct（int 实参/返回值）、runtime 调用（print(int) 系与 RC/shutdown）；
#   * 整数 + - * & | ^ << >> **、// %（变量除数 idivq + Python 符号修正；常数除数
#     复刻 div_const 强度削减：2 的幂 sarq/andq、mulhi 魔数、65 位魔数）、单目
#     - ~ not、比较+分支融合、load/store slot、load/store global。
# 不支持的一律显式报错（exit 2），不允许静默产出错 asm。
from dataclasses import dataclass
import sys

ENTRY_SYM: str = "pyadamas$_1_1entry_1_1$v$0"
# x86-64 SysV 的 callee-saved 提升池（common/target_abi.h 的 kCalleePool）。
SLOT_REGS: list[str] = ["%rbx", "%r12", "%r13", "%r14", "%r15", "%rbp"]
MAX_SLOT_REGS: int = 6
# SysV 整型实参寄存器（common/target_abi.h 的 kSysVArgInt）。
ARG_REGS: list[str] = ["%rdi", "%rsi", "%rdx", "%rcx", "%r8", "%r9"]
BIG: int = 1 << 60

# bin 算子编号（与 src/ir/ops.h 的 BinKind 顺序一致；parse_inst 把算子名映射成这个）。
BIN_ADD: int = 0
BIN_SUB: int = 1
BIN_MUL: int = 2
BIN_DIV: int = 3
BIN_FLOORDIV: int = 4
BIN_MOD: int = 5
BIN_POW: int = 6
BIN_BITAND: int = 7
BIN_BITOR: int = 8
BIN_BITXOR: int = 9
BIN_SHL: int = 10
BIN_SHR: int = 11

# un 算子编号（UnKind：Neg/Pos/BitNot/Not）。
UN_NEG: int = 0
UN_POS: int = 1
UN_BITNOT: int = 2
UN_NOT: int = 3

# gen_div_const 的模式码（backend/div.h）。
DIV_MODE_TRUNC: int = 0
DIV_MODE_FLOOR: int = 1
DIV_MODE_MOD: int = 2


@dataclass
class Inst:
    text: str
    op: str
    dst: int
    uses: list[int]
    gidx: int
    sidx: int
    ival: int
    tgt: int
    tgt2: int
    rt: str
    func: int
    typ: str
    line: int


class Block:
    def __init__(self, blk: int, name: str, insts: list[Inst]) -> None:
        self.blk: int = blk
        self.name: str = name
        self.insts: list[Inst] = insts


class Param:
    def __init__(self, slot: int, ty: str) -> None:
        self.slot: int = slot
        self.ty: str = ty


class Func:
    def __init__(self, idx: int, irname: str, ret: str, params: list[Param],
                 slot_ty: list[str], blocks: list[Block]) -> None:
        self.idx: int = idx
        self.irname: str = irname
        self.ret: str = ret
        self.params: list[Param] = params
        self.slot_ty: list[str] = slot_ty
        self.n_named: int = len(slot_ty)
        self.blocks: list[Block] = blocks
        # ── 分析结果 ──
        self.nv: int = 0
        self.vtypes: list[str] = []
        self.use_count: list[int] = []
        self.cross_block: list[int] = []
        self.def_count: list[int] = []
        self.def_pos: list[int] = []
        self.def_block: list[int] = []
        self.first_use: list[int] = []
        self.last_use: list[int] = []
        self.vreg_slot: list[int] = []
        self.n_vreg_slots: int = 0
        self.slot_reg: list[str] = []
        self.n_saved: int = 0
        self.loop_header: list[int] = []
        self.self_rec: int = 0
        self.out_bytes: int = 0
        self.pad: int = 0
        self.bytes: int = 0
        # 非负打标（stage0 lower 的 vreg_nonneg 在 -O0 的可见子集）：常数除数
        # 的 mulhi 快路径只在被除数可证非负时启用，asm 必须逐位复刻这个判据。
        self.nn: list[int] = []


class Module:
    def __init__(self, globals_: list[str], strings: list[str], pubs: list[int],
                 funcs: list[Func]) -> None:
        self.globals: list[str] = globals_
        self.strings: list[str] = strings
        self.pubs: list[int] = pubs
        self.funcs: list[Func] = funcs
        self.srcpath: str = ""
        self.defnames: list[str] = []
        self.deflines: list[int] = []


@dataclass
class Src:
    names: list[str]
    lines: list[int]


class EmitState:
    def __init__(self, nv: int) -> None:
        self.out: list[str] = []
        self.lc: list[int] = [0]
        self.dbgseq: list[int] = [0]
        self.rec_fn: list[int] = []
        self.rec_label: list[str] = []
        self.rec_line: list[int] = []
        self.cur_loc: int = 0
        self.dst_loc: str = ""
        self.first_use_block: list[int] = []
        self.stores_block: list[list[int]] = []
        self.cur_pos: int = 0
        self.alias: list[str] = []
        self.cv_has: list[int] = []
        self.cv_val: list[int] = []
        i: int = 0
        while i < nv:
            self.alias.append("")
            self.cv_has.append(0)
            self.cv_val.append(0)
            i += 1


def new_state(nv: int) -> EmitState:
    return EmitState(nv)


def fail(msg: str) -> None:
    sys.stderr.write("asm.py: error: " + msg + "\n")
    sys.exit(2)


def split_ws(s: str) -> list[str]:
    res: list[str] = []
    cur: str = ""
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c == " " or c == "\t":
            if cur != "":
                res.append(cur)
                cur = ""
        else:
            cur += c
        i += 1
    if cur != "":
        res.append(cur)
    return res


def find_sub(s: str, sub: str) -> int:
    n: int = len(sub)
    i: int = 0
    while i + n <= len(s):
        if s[i:i + n] == sub:
            return i
        i += 1
    return -1


def strip_end(s: str, suffix: str) -> str:
    if len(s) >= len(suffix) and s[len(s) - len(suffix):] == suffix:
        return s[:len(s) - len(suffix)]
    return s


def strip_comma(s: str) -> str:
    if len(s) > 0 and s[len(s) - 1] == ",":
        return s[:len(s) - 1]
    return s


def parse_vreg(tok: str) -> int:
    if len(tok) < 2 or tok[0] != "%":
        fail("bad vreg token: " + tok)
    return int(tok[1:])


def parse_int_tok(tok: str) -> int:
    t: str = strip_comma(tok)
    if len(t) < 2 or t[0] != "%":
        fail("bad vreg token: " + tok)
    return int(t[1:])


def parse_block_ref(tok: str) -> int:
    t: str = strip_comma(tok)
    if len(t) < 2 or t[0:2] != "bb":
        fail("bad block ref: " + tok)
    return int(t[2:])


def parse_call_args(txt: str) -> list[int]:
    res: list[int] = []
    cur: str = ""
    i: int = 0
    while i < len(txt):
        c: str = txt[i]
        if c == "," or c == " ":
            if cur != "":
                res.append(parse_vreg(cur))
                cur = ""
        else:
            cur += c
        i += 1
    if cur != "":
        res.append(parse_vreg(cur))
    return res


def read_text(path: str) -> str:
    f = open(path, "r")
    t: str = f.read()
    f.close()
    return t


def parse_ir_source(path: str) -> Src:
    text: str = read_text(path)
    lines: list[str] = text.split("\n")
    names: list[str] = []
    nums: list[int] = []
    i: int = 0
    while i < len(lines):
        ln: str = lines[i]
        if len(ln) > 4 and ln[0:4] == "def " and ln[3:4] == " ":
            p: int = find_sub(ln, "(")
            if p < 0:
                p = len(ln)
            names.append(ln[4:p])
            nums.append(i + 1)
        i += 1
    return Src(names, nums)


def parse_string_line(s: str) -> list[str]:
    h: int = find_sub(s, "#")
    if h < 0:
        fail("bad string line: " + s)
    q1: int = find_sub(s, "\"")
    j: int = len(s) - 1
    q2: int = -1
    while j > q1:
        if s[j] == "\"":
            q2 = j
            break
        j -= 1
    if q1 < 0 or q2 < 0:
        fail("bad string line: " + s)
    text: str = s[q1 + 1:q2]
    pp: int = find_sub(s, "(pub ")
    if pp < 0:
        fail("bad pub: " + s)
    pe: int = find_sub(s, ")")
    pub: int = int(s[pp + 5:pe])
    return [text, str(pub)]


def parse_params(txt: str) -> list[Param]:
    res: list[Param] = []
    cur: str = ""
    parts: list[str] = []
    i: int = 0
    while i < len(txt):
        c: str = txt[i]
        if c == ",":
            parts.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    if cur != "":
        parts.append(cur)
    for p in parts:
        t: str = p
        while t != "" and (t[0] == " " or t[0] == "\t"):
            t = t[1:]
        q: int = find_sub(t, ":")
        if q <= 1 or t[0] != "s":
            fail("bad param: " + p)
        slot: int = int(t[1:q])
        res.append(Param(slot, t[q + 1:]))
    return res


# CMP 种类：lt le gt ge eq ne
CMP_NAMES: list[str] = ["lt", "le", "gt", "ge", "eq", "ne"]
CMP_JCC: list[str] = ["jl", "jle", "jg", "jge", "je", "jne"]
CMP_INV: list[str] = ["jge", "jg", "jle", "jl", "jne", "je"]
CMP_SETCC: list[str] = ["setl", "setle", "setg", "setge", "sete", "setne"]


def cmp_kind(op: str) -> int:
    i: int = 0
    while i < len(CMP_NAMES):
        if op == "cmp." + CMP_NAMES[i]:
            return i
        i += 1
    return -1


def bin_kind(op: str) -> int:
    if op == "bin.add":
        return BIN_ADD
    if op == "bin.sub":
        return BIN_SUB
    if op == "bin.mul":
        return BIN_MUL
    if op == "bin.div":
        return BIN_DIV
    if op == "bin.floordiv":
        return BIN_FLOORDIV
    if op == "bin.mod":
        return BIN_MOD
    if op == "bin.pow":
        return BIN_POW
    if op == "bin.and":
        return BIN_BITAND
    if op == "bin.or":
        return BIN_BITOR
    if op == "bin.xor":
        return BIN_BITXOR
    if op == "bin.shl":
        return BIN_SHL
    if op == "bin.shr":
        return BIN_SHR
    return -1


def un_kind(op: str) -> int:
    if op == "un.neg":
        return UN_NEG
    if op == "un.pos":
        return UN_POS
    if op == "un.bitnot":
        return UN_BITNOT
    if op == "un.not":
        return UN_NOT
    return -1


def parse_inst(raw: str, typ: str, line: int) -> Inst:
    s: str = raw
    while s != "" and (s[0] == " " or s[0] == "\t"):
        s = s[1:]
    dst: int = -1
    rest: str = s
    eq: int = find_sub(s, " = ")
    if eq >= 0:
        lhs: str = s[:eq]
        rest = s[eq + 3:]
        if lhs != "_" and len(lhs) > 1 and lhs[0] == "%":
            dst = int(lhs[1:])
    toks: list[str] = split_ws(rest)
    if len(toks) == 0:
        fail("empty instruction: " + raw)
    op: str = toks[0]
    uses: list[int] = []
    gidx: int = -1
    sidx: int = -1
    ival: int = 0
    tgt: int = -1
    tgt2: int = -1
    rt: str = ""
    func: int = -1
    if op == "const.str":
        sidx = int(toks[1][1:])
    elif op == "const.int":
        ival = int(toks[1])
    elif op == "const.none":
        ival = 0
    elif op == "load.global":
        gidx = int(toks[1][1:])
    elif op == "store.global":
        gidx = int(strip_comma(toks[1])[1:])
        uses.append(parse_vreg(toks[2]))
    elif op == "func.addr":
        tgt = int(toks[1][1:])
    elif op == "load.slot":
        sidx = int(toks[1][1:])
    elif op == "store.slot":
        sidx = int(strip_comma(toks[1])[1:])
        uses.append(parse_vreg(toks[2]))
    elif op == "bin.add" or op == "bin.sub" or op == "bin.mul":
        if op == "bin.sub":
            ival = 1
        elif op == "bin.mul":
            ival = 2
        else:
            ival = 0
        uses.append(parse_vreg(strip_comma(toks[1])))
        uses.append(parse_vreg(toks[2]))
    elif op == "un.neg":
        uses.append(parse_vreg(toks[1]))
    elif cmp_kind(op) >= 0:
        ival = cmp_kind(op)
        uses.append(parse_vreg(strip_comma(toks[1])))
        uses.append(parse_vreg(toks[2]))
    elif op == "branch":
        uses.append(parse_vreg(strip_comma(toks[1])))
        tgt = parse_block_ref(toks[2])
        tgt2 = parse_block_ref(toks[3])
    elif op == "jump":
        tgt = parse_block_ref(toks[1])
    elif op == "return":
        if toks[1] == "none":
            pass
        else:
            uses.append(parse_vreg(toks[1]))
    elif op == "call.direct":
        t: str = rest[len(op):]
        while t != "" and (t[0] == " " or t[0] == "\t"):
            t = t[1:]
        q: int = find_sub(t, "(")
        if q < 0:
            fail("bad call.direct: " + rest)
        func = int(t[1:q])
        argtxt: str = t[q + 1:]
        i2: int = find_sub(argtxt, ")")
        if i2 >= 0:
            argtxt = argtxt[:i2]
        uses = parse_call_args(argtxt)
    elif op == "call.rt":
        t2: str = rest[len(op):]
        while t2 != "" and (t2[0] == " " or t2[0] == "\t"):
            t2 = t2[1:]
        q2: int = find_sub(t2, "(")
        if q2 < 0:
            fail("bad call.rt: " + rest)
        rt = t2[:q2]
        argtxt2: str = t2[q2 + 1:]
        i3: int = find_sub(argtxt2, ")")
        if i3 >= 0:
            argtxt2 = argtxt2[:i3]
        uses = parse_call_args(argtxt2)
    elif bin_kind(op) >= 0:
        ival = bin_kind(op)
        uses.append(parse_vreg(strip_comma(toks[1])))
        uses.append(parse_vreg(toks[2]))
    elif un_kind(op) >= 0:
        ival = un_kind(op)
        uses.append(parse_vreg(toks[1]))
    else:
        fail("unsupported IR op: " + rest)
    return Inst(s, op, dst, uses, gidx, sidx, ival, tgt, tgt2, rt, func, typ, line)


def split_note(raw: str) -> list[str]:
    # 返回 [instruction_text, type, line]；type 可为空，line=0 表示无行号。
    s: str = raw
    typ: str = ""
    line: int = 0
    tp: int = find_sub(s, "  ; ")
    if tp >= 0:
        note: str = s[tp + 4:]
        s = s[:tp]
        at: int = -1
        if len(note) > 1 and note[0] == "@":
            at = 0
        else:
            j: int = len(note) - 1
            while j > 0:
                if note[j] == "@" and note[j - 1] == " ":
                    at = j
                    break
                j -= 1
        if at == 0:
            line = int(note[1:])
            typ = ""
        elif at > 0:
            line = int(note[at + 1:])
            typ = note[:at - 1]
        else:
            typ = note
    return [s, typ, str(line)]


def parse_ir(path: str) -> Module:
    text: str = read_text(path)
    lines: list[str] = text.split("\n")
    globals_: list[str] = []
    strings: list[str] = []
    pubs: list[int] = []
    funcs: list[Func] = []
    i: int = 0
    while i < len(lines):
        ln: str = lines[i]
        if ln == "" or ln[0] == ";":
            i += 1
            continue
        if len(ln) > 7 and ln[0:7] == "global ":
            toks: list[str] = split_ws(ln)
            globals_.append(toks[2])
            i += 1
            continue
        if len(ln) > 7 and ln[0:7] == "string ":
            r: list[str] = parse_string_line(ln)
            strings.append(r[0])
            pubs.append(int(r[1]))
            i += 1
            continue
        if len(ln) > 5 and ln[0:5] == "func ":
            # 'func f1 add_1(s0:int, s1:int) -> int {'
            rest: str = ln[5:]
            sp: int = find_sub(rest, " ")
            if sp < 0:
                fail("bad func line: " + ln)
            fidx: int = int(rest[1:sp])
            rest2: str = rest[sp + 1:]
            q1: int = find_sub(rest2, "(")
            if q1 < 0:
                fail("bad func line: " + ln)
            irname: str = rest2[:q1]
            q2: int = find_sub(rest2, ")")
            if q2 < 0:
                fail("bad func line: " + ln)
            params: list[Param] = parse_params(rest2[q1 + 1:q2])
            tail: str = rest2[q2 + 1:]
            ar: int = find_sub(tail, "-> ")
            if ar < 0:
                fail("bad func line: " + ln)
            rettxt: str = strip_end(tail[ar + 3:], " {")
            ret: str = rettxt
            slot_ty: list[str] = []
            blocks: list[Block] = []
            i += 1
            if i >= len(lines):
                fail("truncated func")
            sl: str = lines[i]
            st: str = sl
            while st != "" and st[0] == " ":
                st = st[1:]
            if st == "slots:" or len(st) > 6 and st[0:6] == "slots:":
                rest3: str = st[6:]
                spt: list[str] = split_ws(rest3)
                for item in spt:
                    c: int = find_sub(item, "=")
                    if c < 0:
                        fail("bad slot decl: " + item)
                    ss: int = int(item[1:c])
                    if len(slot_ty) != ss:
                        fail("non-contiguous slot decl: " + item)
                    slot_ty.append(item[c + 1:])
            else:
                fail("expected slots line: " + sl)
            i += 1
            cur: Block = Block(-1, "", [])
            while i < len(lines):
                cl: str = lines[i]
                if cl == "}":
                    i += 1
                    break
                if len(cl) > 2 and cl[0:2] == "bb":
                    colon: int = find_sub(cl, ":")
                    if colon < 0:
                        fail("bad block line: " + cl)
                    bnumtxt: str = cl[2:colon]
                    btoks: list[str] = split_ws(bnumtxt)
                    bnum: int = int(btoks[0])
                    bname: str = ""
                    p1: int = find_sub(cl, "(")
                    p2: int = find_sub(cl, ")")
                    if p1 >= 0 and p2 > p1:
                        bname = cl[p1 + 1:p2]
                    cur = Block(bnum, bname, [])
                    blocks.append(cur)
                    i += 1
                    continue
                if len(cl) > 3 and cl[0:2] == "  " and cl[2:3] != " ":
                    r: list[str] = split_note(cl)
                    ins: Inst = parse_inst(r[0], r[1], int(r[2]))
                    if len(blocks) == 0:
                        fail("instruction outside block")
                    blocks[len(blocks) - 1].insts.append(ins)
                    i += 1
                    continue
                fail("unexpected IR line: " + cl)
            funcs.append(Func(fidx, irname, ret, params, slot_ty, blocks))
            continue
        i += 1
    return Module(globals_, strings, pubs, funcs)


# ── 分析 ─────────────────────────────────────────────────────
def zero_list(n: int) -> list[int]:
    r: list[int] = []
    i: int = 0
    while i < n:
        r.append(0)
        i += 1
    return r


def neg_list(n: int) -> list[int]:
    r: list[int] = []
    i: int = 0
    while i < n:
        r.append(-1)
        i += 1
    return r


def big_list(n: int) -> list[int]:
    r: list[int] = []
    i: int = 0
    while i < n:
        r.append(BIG)
        i += 1
    return r


def fresh_label(st: EmitState, tag: str) -> str:
    n: int = st.lc[0]
    st.lc[0] += 1
    return ".L" + tag + "_" + str(n)


def inst_uses(ins: Inst) -> list[int]:
    return ins.uses


def analyze_func(f: Func) -> None:
    nv: int = 0
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.dst > nv - 1:
                nv = ins.dst + 1
            for u in ins.uses:
                if u > nv - 1:
                    nv = u + 1
    f.nv = nv
    vt: list[str] = []
    use_count: list[int] = zero_list(nv)
    def_pos: list[int] = neg_list(nv)
    def_count: list[int] = zero_list(nv)
    def_block: list[int] = neg_list(nv)
    first_use: list[int] = big_list(nv)
    last_use: list[int] = neg_list(nv)
    vtypes: list[str] = []
    i: int = 0
    while i < nv:
        vt.append("")
        i += 1
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.dst >= 0:
                vt[ins.dst] = ins.typ
    f.vtypes = vt
    # 非负打标（复刻 stage0 lower 在 -O0 的 nonneg_of 子集，见 src/lower/idiom.cpp）：
    # 常数除数走 mulhi 快路径的判据就是它。add/mul/sub 不在内（i64 加法会回绕）；
    # load.slot 在 -O0 恒 0（nonneg_slots 只在 opt>=1 的 for-range 上打标）。
    nn: list[int] = zero_list(nv)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.dst < 0 or ins.dst >= nv:
                continue
            if ins.op == "const.int":
                if ins.ival >= 0:
                    nn[ins.dst] = 1
            elif ins.op == "bin.mod":
                if len(ins.uses) > 1 and nn[ins.uses[1]] == 1:
                    nn[ins.dst] = 1
            elif ins.op == "bin.and":
                if len(ins.uses) > 1 and (nn[ins.uses[0]] == 1 or nn[ins.uses[1]] == 1):
                    nn[ins.dst] = 1
            elif ins.op == "bin.shr":
                if len(ins.uses) > 0 and nn[ins.uses[0]] == 1:
                    nn[ins.dst] = 1
    f.nn = nn
    nb: int = len(f.blocks)
    block_start: list[int] = zero_list(nb)
    blk_use: list[list[int]] = []
    blk_def: list[list[int]] = []
    b: int = 0
    while b < nb:
        blk_use.append(zero_list(nv))
        blk_def.append(zero_list(nv))
        b += 1
    pos: int = 0
    b = 0
    while b < nb:
        block_start[b] = pos
        for ins in f.blocks[b].insts:
            for u in ins.uses:
                use_count[u] += 1
                if pos < first_use[u]:
                    first_use[u] = pos
                last_use[u] = pos
                if blk_def[b][u] == 0:
                    blk_use[b][u] = 1
            if ins.dst >= 0:
                def_pos[ins.dst] = pos
                def_block[ins.dst] = b
                def_count[ins.dst] += 1
                blk_def[b][ins.dst] = 1
            pos += 1
        b += 1
    total_pos: int = pos
    f.use_count = use_count
    f.def_count = def_count
    f.def_pos = def_pos
    f.def_block = def_block
    f.first_use = first_use
    f.last_use = last_use
    cross_block: list[int] = zero_list(nv)
    b = 0
    while b < nb:
        for ins in f.blocks[b].insts:
            for u in ins.uses:
                if def_pos[u] >= 0 and def_block[u] != b:
                    cross_block[u] = 1
        b += 1
    f.cross_block = cross_block
    # 后继边
    succ: list[list[int]] = []
    b = 0
    while b < nb:
        lst: list[int] = []
        insts: list[Inst] = f.blocks[b].insts
        if len(insts) == 0:
            if b + 1 < nb:
                lst.append(b + 1)
        else:
            last: Inst = insts[len(insts) - 1]
            if last.op == "jump":
                if last.tgt >= 0 and last.tgt < nb:
                    lst.append(last.tgt)
            elif last.op == "branch":
                if last.tgt >= 0 and last.tgt < nb:
                    lst.append(last.tgt)
                if last.tgt2 >= 0 and last.tgt2 < nb:
                    lst.append(last.tgt2)
            elif last.op == "return":
                pass
            else:
                if b + 1 < nb:
                    lst.append(b + 1)
        succ.append(lst)
        b += 1
    # 块级活跃性不动点
    live_in: list[list[int]] = []
    live_out: list[list[int]] = []
    b = 0
    while b < nb:
        live_in.append(zero_list(nv))
        live_out.append(zero_list(nv))
        b += 1
    chg: int = 1
    guard: int = 0
    while chg == 1 and guard < 4000:
        guard += 1
        chg = 0
        b = nb - 1
        while b >= 0:
            out: list[int] = zero_list(nv)
            for sc in succ[b]:
                w: int = 0
                while w < nv:
                    out[w] = out[w] | live_in[sc][w]
                    w += 1
            inn: list[int] = zero_list(nv)
            w = 0
            while w < nv:
                inn[w] = blk_use[b][w] | (out[w] & (1 - blk_def[b][w]) & 1)
                w += 1
            same: int = 1
            w = 0
            while w < nv:
                if out[w] != live_out[b][w] or inn[w] != live_in[b][w]:
                    same = 0
                w += 1
            if same == 0:
                live_out[b] = out
                live_in[b] = inn
                chg = 1
            b -= 1
    # 精确 live interval
    live_first: list[int] = big_list(nv)
    live_last: list[int] = neg_list(nv)
    b = 0
    while b < nb:
        cur: list[int] = []
        w = 0
        while w < nv:
            cur.append(live_out[b][w])
            w += 1
        insts2: list[Inst] = f.blocks[b].insts
        bstart: int = block_start[b]
        blen: int = len(insts2)
        w = 0
        while w < nv:
            if cur[w] == 1:
                p2: int = bstart + blen - 1
                if p2 < live_first[w]:
                    live_first[w] = p2
                if p2 > live_last[w]:
                    live_last[w] = p2
            w += 1
        k: int = blen - 1
        while k >= 0:
            ins: Inst = insts2[k]
            p: int = bstart + k
            if ins.dst >= 0:
                cur[ins.dst] = 0
            for u in ins.uses:
                cur[u] = 1
                if p < live_first[u]:
                    live_first[u] = p
                if p > live_last[u]:
                    live_last[u] = p
            k -= 1
        w = 0
        while w < nv:
            if cur[w] == 1:
                if bstart < live_first[w]:
                    live_first[w] = bstart
                if bstart > live_last[w]:
                    live_last[w] = bstart
            w += 1
        b += 1
    # 线性扫描分配 vreg 栈槽
    rs_v: list[int] = []
    rs_s: list[int] = []
    rs_e: list[int] = []
    dead: list[int] = []
    v: int = 0
    while v < nv:
        if def_pos[v] < 0 and first_use[v] == BIG:
            dead.append(v)
            v += 1
            continue
        if def_count[v] > 1:
            rs_v.append(v)
            rs_s.append(0)
            rs_e.append(total_pos + 1)
            v += 1
            continue
        start: int = 0
        if live_first[v] == BIG:
            if def_pos[v] >= 0:
                start = def_pos[v]
        else:
            start = live_first[v]
        end: int = start
        if live_last[v] >= 0:
            end = live_last[v]
        if def_pos[v] >= 0 and def_pos[v] < start:
            start = def_pos[v]
        if last_use[v] > end:
            end = last_use[v]
        rs_v.append(v)
        rs_s.append(start)
        rs_e.append(end)
        v += 1
    # 插入排序（start,end 升序）
    i2: int = 1
    while i2 < len(rs_v):
        j: int = i2
        while j > 0:
            a2: int = j - 1
            swap: int = 0
            if rs_s[j] < rs_s[a2]:
                swap = 1
            elif rs_s[j] == rs_s[a2] and rs_e[j] < rs_e[a2]:
                swap = 1
            if swap == 1:
                ts: int = rs_s[j]
                rs_s[j] = rs_s[a2]
                rs_s[a2] = ts
                te: int = rs_e[j]
                rs_e[j] = rs_e[a2]
                rs_e[a2] = te
                tv: int = rs_v[j]
                rs_v[j] = rs_v[a2]
                rs_v[a2] = tv
                j -= 1
            else:
                j = 0
        i2 += 1
    slots: list[int] = zero_list(nv)
    nslots: int = 0
    act_end: list[int] = []
    act_slot: list[int] = []
    free: list[int] = []
    r: int = 0
    while r < len(rs_v):
        start2: int = rs_s[r]
        while 1 == 1:
            mi: int = -1
            me: int = BIG
            ms: int = 0
            j2: int = 0
            while j2 < len(act_end):
                better: int = 0
                if act_end[j2] < me:
                    better = 1
                elif act_end[j2] == me and act_slot[j2] < ms:
                    better = 1
                if better == 1:
                    me = act_end[j2]
                    ms = act_slot[j2]
                    mi = j2
                j2 += 1
            if mi < 0 or me >= start2:
                break
            free.append(ms)
            act_end.pop(mi)
            act_slot.pop(mi)
        s: int = 0
        if len(free) > 0:
            s = free[len(free) - 1]
            free.pop()
        else:
            s = nslots
            nslots += 1
        slots[rs_v[r]] = s
        act_end.append(rs_e[r])
        act_slot.append(s)
        r += 1
    if len(dead) > 0:
        sent: int = nslots
        nslots += 1
        for dv in dead:
            slots[dv] = sent
    f.vreg_slot = slots
    f.n_vreg_slots = nslots
    # 循环头（回边目标）与 PYADAMAS_ALIGN_COND 过滤
    loop_header: list[int] = zero_list(nb)
    b = 0
    while b < nb:
        insts3: list[Inst] = f.blocks[b].insts
        if len(insts3) > 0:
            term: Inst = insts3[len(insts3) - 1]
            if term.op == "jump":
                if term.tgt >= 0 and term.tgt <= b and term.tgt < nb:
                    loop_header[term.tgt] = 1
            elif term.op == "branch":
                if term.tgt >= 0 and term.tgt <= b and term.tgt < nb:
                    loop_header[term.tgt] = 1
                if term.tgt2 >= 0 and term.tgt2 <= b and term.tgt2 < nb:
                    loop_header[term.tgt2] = 1
        b += 1
    b = 1
    while b < nb:
        if loop_header[b] == 1:
            blk: Block = f.blocks[b]
            keep: int = 0
            if len(blk.insts) > 0 and blk.insts[len(blk.insts) - 1].op == "branch":
                keep = 1
            if keep == 0:
                prev: Block = f.blocks[b - 1]
                if len(prev.insts) == 0:
                    loop_header[b] = 0
                else:
                    pt: Inst = prev.insts[len(prev.insts) - 1]
                    if pt.op == "branch" and (pt.tgt == b or pt.tgt2 == b):
                        loop_header[b] = 0
        b += 1
    f.loop_header = loop_header
    # 自递归（序言冷守卫）
    self_rec: int = 0
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "call.direct" and ins.func == f.idx:
                self_rec = 1
    f.self_rec = self_rec
    # 命名槽提升（-O0 / PYADAMAS_NO_RA=1 口径：按读写次数取最热的 N 个）
    slot_reg: list[str] = []
    i = 0
    while i < f.n_named:
        slot_reg.append("")
        i += 1
    score: list[int] = zero_list(f.n_named)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "load.slot" or ins.op == "store.slot":
                if ins.sidx >= 0 and ins.sidx < f.n_named:
                    score[ins.sidx] += 1
    hot_s: list[int] = []
    hot_n: list[int] = []
    i = 0
    while i < f.n_named:
        if score[i] > 0:
            t: str = f.slot_ty[i]
            if t == "int" or t == "bool":
                hot_s.append(i)
                hot_n.append(score[i])
        i += 1
    # 按 (score 降序, slot 升序) 插入排序
    i = 1
    while i < len(hot_s):
        j = i
        while j > 0:
            a3: int = j - 1
            swap2: int = 0
            if hot_n[j] > hot_n[a3]:
                swap2 = 1
            elif hot_n[j] == hot_n[a3] and hot_s[j] < hot_s[a3]:
                swap2 = 1
            if swap2 == 1:
                tn: int = hot_n[j]
                hot_n[j] = hot_n[a3]
                hot_n[a3] = tn
                tsv: int = hot_s[j]
                hot_s[j] = hot_s[a3]
                hot_s[a3] = tsv
                j -= 1
            else:
                j = 0
        i += 1
    k: int = len(hot_s)
    if k > MAX_SLOT_REGS:
        k = MAX_SLOT_REGS
    i = 0
    while i < k:
        slot_reg[hot_s[i]] = SLOT_REGS[i]
        i += 1
    f.slot_reg = slot_reg
    f.n_saved = k
    # 出参区 + 帧布局（frame.h 的 Frame::layout）
    worst: int = 16
    for bb in f.blocks:
        for ins in bb.insts:
            need: int = 0
            if ins.op == "call.rt" or ins.op == "call.direct":
                need = 8 * (len(ins.uses) + 2)
            if need > worst:
                worst = need
    out_bytes: int = (worst + 15) & (0 - 16)
    f.out_bytes = out_bytes
    total: int = f.n_named + f.n_vreg_slots
    fixed: int = 8 * f.n_saved + out_bytes
    p: int = 8 * total
    while ((fixed + p) & 15) != 8:
        p += 8
    f.pad = out_bytes + p
    f.bytes = 8 * f.n_saved + f.pad


def slot_mop(f: Func, s: int) -> str:
    if s < 0 or s >= f.n_named:
        fail("slot index out of range: " + str(s))
    r: str = f.slot_reg[s]
    if r != "":
        return r
    return str(f.out_bytes + 8 * s) + "(%rsp)"


def vreg_mop(f: Func, v: int) -> str:
    if v < 0 or v >= f.nv:
        fail("vreg index out of range: " + str(v))
    return str(f.out_bytes + 8 * (f.n_named + f.vreg_slot[v])) + "(%rsp)"


def src_mop(f: Func, st: EmitState, v: int) -> str:
    if v < 0:
        return "$0"
    if st.cv_has[v] == 1:
        return "$" + str(st.cv_val[v])
    a: str = st.alias[v]
    if a != "":
        return a
    return vreg_mop(f, v)


def dst_mop(f: Func, st: EmitState, v: int) -> str:
    if st.dst_loc != "":
        return st.dst_loc
    if v < 0:
        return "%rax"
    return vreg_mop(f, v)


def is_mem(opnd: str) -> int:
    if opnd == "":
        return 0
    c: str = opnd[0]
    if c == "%" or c == "$":
        return 0
    return 1


def emit(st: EmitState, s: str) -> None:
    st.out.append(s)


def emit2(st: EmitState, mn: str, a: str, b: str) -> None:
    st.out.append("\t" + mn + " " + a + ", " + b)


def emit1(st: EmitState, mn: str, a: str) -> None:
    st.out.append("\t" + mn + " " + a)


def move_to(st: EmitState, dst: str, src: str) -> None:
    if dst == src:
        return
    if is_mem(dst) == 1 and is_mem(src) == 1:
        emit2(st, "movq", src, "%rax")
        emit2(st, "movq", "%rax", dst)
        return
    emit2(st, "movq", src, dst)


def comment(st: EmitState, s: str) -> None:
    emit(st, "\t# " + s)


def set_loc(st: EmitState, f: Func, line: int) -> None:
    if line <= 0 or line == st.cur_loc:
        return
    st.cur_loc = line
    lab: str = ".Ldbg" + str(st.dbgseq[0])
    st.dbgseq[0] += 1
    emit(st, lab + ":")
    emit(st, "\t.loc 1 " + str(line))
    st.rec_fn.append(f.idx)
    st.rec_label.append(lab)
    st.rec_line.append(line)


def emit_dbg_line(st: EmitState, fnidx: int, line: int) -> None:
    lab: str = ".Ldbg" + str(st.dbgseq[0])
    st.dbgseq[0] += 1
    emit(st, lab + ":")
    emit(st, "\t.loc 1 " + str(line))
    st.rec_fn.append(fnidx)
    st.rec_label.append(lab)
    st.rec_line.append(line)


def single_use_in_block(f: Func, v: int) -> int:
    if v < 0 or v >= f.nv:
        return 0
    if f.use_count[v] == 1 and f.cross_block[v] == 0:
        return 1
    return 0


def f_sym(f: Func) -> str:
    return "pyadamas_fn_" + str(f.idx) + f.irname


def block_label(fi: int, bi: int) -> str:
    return ".Lf" + str(fi) + "_b" + str(bi)


def global_sym(m: Module, idx: int) -> str:
    return ENTRY_SYM + "$g$" + m.globals[idx]


def is_str_ty(f: Func, v: int) -> int:
    t: str = f.vtypes[v]
    if t == "str" or t == "bytes":
        return 1
    return 0


def emit_inc(st: EmitState, f: Func, v: int) -> None:
    nonpos: int = st.lc[0]
    st.lc[0] += 1
    slow: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    check: int = is_str_ty(f, v)
    emit2(st, "movq", src_mop(f, st, v), "%rdi")
    emit1(st, "testq", "%rdi, %rdi")
    emit1(st, "je", ".Lincslow_" + str(slow))
    emit2(st, "movl", "-16(%rdi)", "%eax")
    emit2(st, "cmpl", "$0x80000000", "%eax")
    emit1(st, "je", ".Lincdone_" + str(done))
    emit1(st, "testl", "%eax, %eax")
    if check == 1:
        emit1(st, "jle", ".Lincslow_" + str(slow))
        emit2(st, "addl", "$1", "%eax")
        emit2(st, "movl", "%eax", "-16(%rdi)")
        emit1(st, "jmp", ".Lincdone_" + str(done))
    else:
        emit1(st, "jle", ".Lincnonpos_" + str(nonpos))
        emit2(st, "addl", "$1", "%eax")
        emit2(st, "movl", "%eax", "-16(%rdi)")
        emit1(st, "jmp", ".Lincdone_" + str(done))
        emit(st, ".Lincnonpos_" + str(nonpos) + ":")
        emit1(st, "jmp", ".Lincslow_" + str(slow))
    emit(st, ".Lincslow_" + str(slow) + ":")
    emit1(st, "call", "pa_rc_inc_slow")
    emit(st, ".Lincdone_" + str(done) + ":")


def emit_dec(st: EmitState, f: Func, v: int) -> None:
    decle1: int = st.lc[0]
    st.lc[0] += 1
    slow: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    check: int = is_str_ty(f, v)
    emit2(st, "movq", src_mop(f, st, v), "%rdi")
    emit1(st, "testq", "%rdi, %rdi")
    emit1(st, "je", ".Ldecslow_" + str(slow))
    emit2(st, "cmpl", "$0", "pa_gc_phase_fast(%rip)")
    emit1(st, "jne", ".Ldecslow_" + str(slow))
    emit2(st, "movl", "-16(%rdi)", "%eax")
    if check == 1:
        emit2(st, "cmpl", "$0x80000000", "%eax")
        emit1(st, "je", ".Ldecdone_" + str(done))
        emit2(st, "cmpl", "$1", "%eax")
        emit1(st, "jle", ".Ldecslow_" + str(slow))
        emit2(st, "subl", "$1", "%eax")
        emit2(st, "movl", "%eax", "-16(%rdi)")
        emit1(st, "jmp", ".Ldecdone_" + str(done))
    else:
        emit2(st, "subl", "$1", "%eax")
        emit1(st, "jle", ".Ldecle1_" + str(decle1))
        emit2(st, "movl", "%eax", "-16(%rdi)")
        emit1(st, "jmp", ".Ldecdone_" + str(done))
        emit(st, ".Ldecle1_" + str(decle1) + ":")
        emit(st, "jo .Ldecdone_" + str(done))
    emit(st, ".Ldecslow_" + str(slow) + ":")
    emit1(st, "call", "pa_rc_dec_slow")
    emit(st, ".Ldecdone_" + str(done) + ":")

# ── 指令发射 ─────────────────────────────────────────────────
def gen_const(st: EmitState, f: Func, ins: Inst) -> None:
    d: str = dst_mop(f, st, ins.dst)
    if ins.op == "const.none":
        move_to(st, d, "$0")
        return
    v: int = ins.ival
    if v >= -2147483648 and v <= 2147483647:
        emit2(st, "movq", "$" + str(v), d)
    else:
        # backend/ops.cpp gen_const_int：大整数常量走 movabsq（emit_imm_hex 带 $）。
        emit1(st, "movabsq", "$" + hex64(v) + ", %rax")
        move_to(st, d, "%rax")


def gen_load_slot(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    sop: str = slot_mop(f, ins.sidx)
    if st.dst_loc == "" and ins.dst >= 0 and f.use_count[ins.dst] == 1 and f.cross_block[ins.dst] == 0:
        # -O0：只有提升到寄存器的槽才走「单次使用别名」；内存槽照常搬一次。
        if f.slot_reg[ins.sidx] != "":
            clob: int = 0
            us: int = st.first_use_block[ins.dst]
            sts: list[int] = st.stores_block[ins.sidx]
            j: int = 0
            while j < len(sts):
                if sts[j] > st.cur_pos and sts[j] < us:
                    clob = 1
                j += 1
            if clob == 0:
                st.alias[ins.dst] = sop
                return
    move_to(st, dst_mop(f, st, ins.dst), sop)


def gen_store_slot(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    move_to(st, slot_mop(f, ins.sidx), src_mop(f, st, ins.uses[0]))


# ── 常数除数强度削减（复刻 backend/div_const.cpp；-O0 也生效）────────────
#
# idivq 在 Cascade Lake 上约 24 周期，stage0 对「除数是源级整型常量」的 // 与 %
# 走魔数乘法：正 2 的幂是一条 sarq/andq，其它常数是 mulhu 魔数或 65 位魔数。
# 魔数在编译期算，asm.py 必须逐位复刻（`udiv_magic`/`udiv_magic_mulhi` 是
# C++ 里 unsigned __int128 的等价实现，这里用 16 位分肢 + 128 位长除法）。
def hex64_16(v: int) -> str:
    s: str = hex64(v)[2:]
    while len(s) < 16:
        s = "0" + s
    return "0x" + s


def imm_parse(s: str) -> list[int]:
    # 返回 [ok, value]：asm.py 只把 int32 常量做成立即数（与 stage0 cv 口径一致）。
    if len(s) < 2 or s[0] != "$":
        return [0, 0]
    neg: int = 0
    i: int = 1
    if s[i] == "-":
        neg = 1
        i += 1
    v: int = 0
    while i < len(s):
        c: str = s[i]
        if c < "0" or c > "9":
            return [0, 0]
        v = v * 10 + (ord(c) - 48)
        i += 1
    if neg == 1:
        v = 0 - v
    return [1, v]


def pow2_log2_i(k: int) -> int:
    if k < 2:
        return -1
    p: int = 1
    n: int = 0
    while p < k and n < 62:
        p = p * 2
        n += 1
    if p == k:
        return n
    return -1


def emit_imm_i(st: EmitState, mn: str, v: int, reg: str) -> None:
    emit2(st, mn, "$" + str(v), reg)


def u64_lt(a: int, b: int) -> int:
    # 无符号比较（i64 的补码位模式）。
    if a < 0:
        if b < 0:
            if a < b:
                return 1
            return 0
        return 0
    if b < 0:
        return 1
    if a < b:
        return 1
    return 0


def u64_ge(a: int, b: int) -> int:
    return 1 - u64_lt(a, b)


def mulh64(a: int, b: int) -> int:
    # 64x64 -> 高 64 位（无符号）。16 位分肢，逐肢进位。
    al: list[int] = [a & 0xFFFF, (a >> 16) & 0xFFFF, (a >> 32) & 0xFFFF, (a >> 48) & 0xFFFF]
    bl: list[int] = [b & 0xFFFF, (b >> 16) & 0xFFFF, (b >> 32) & 0xFFFF, (b >> 48) & 0xFFFF]
    r: list[int] = [0, 0, 0, 0, 0, 0, 0, 0]
    i: int = 0
    while i < 4:
        j: int = 0
        while j < 4:
            r[i + j] += al[i] * bl[j]
            j += 1
        i += 1
    carry: int = 0
    i = 0
    while i < 8:
        v: int = r[i] + carry
        r[i] = v & 0xFFFF
        carry = v >> 16
        i += 1
    return r[4] | (r[5] << 16) | (r[6] << 32) | (r[7] << 48)


def udiv128_small(hi: int, lo: int, d: int) -> list[int]:
    # 128 位无符号 / 小除数（d < 2^31）：逐位长除法。返回 [q_hi, q_lo, rem]。
    q_hi: int = 0
    q_lo: int = 0
    rem: int = 0
    bit: int = 127
    while bit >= 0:
        rem = rem * 2
        if bit >= 64:
            rem += (hi >> (bit - 64)) & 1
        else:
            rem += (lo >> bit) & 1
        if rem >= d:
            rem -= d
            if bit >= 64:
                q_hi = q_hi | (1 << (bit - 64))
            else:
                q_lo = q_lo | (1 << bit)
        bit -= 1
    return [q_hi, q_lo, rem]


def udiv_magic(d: int) -> list[int]:
    # 65 位魔数（div.h udiv_magic）：返回 [ok, m', L]，使 (mulhu(x,m')+x)>>L == x/d。
    L: int = 0
    while L < 62 and (1 << L) < d:
        L += 1
    qr: list[int] = udiv128_small(1 << L, 0, d)
    m_hi: int = qr[0]
    m_lo: int = qr[1] + 1
    if m_lo == 0:
        m_hi += 1
    # 要求 m > 2^64 且 m - 2^64 < 2^64（即 m 落在 (2^64, 2^65)）。
    if m_hi != 1 or m_lo == 0:
        return [0, 0, 0]
    return [1, m_lo, L]


def udiv_magic_mulhi(d: int) -> list[int]:
    # 单次 mulhi 魔数（div.h udiv_magic_mulhi）：返回 [ok, m, s]，
    # 使 mulhi(x,m)>>s == x/d 对 x ∈ [0, 2^63) 成立。
    L: int = 0
    while L < 64:
        p_hi: int = 1 << L
        qr: list[int] = udiv128_small(p_hi, 0, d)
        m_hi: int = qr[0]
        m_lo: int = qr[1]
        if qr[2] != 0:
            m_lo += 1
            if m_lo == 0:
                m_hi += 1
        if m_hi != 0:
            L += 64
            break
        # e = m*d - p（m < 2^64；乘积 128 位；e < d 落在低 64 位）
        prod_hi: int = mulh64(m_lo, d)
        e: int = mul64(m_lo, d)
        if prod_hi != p_hi:
            L += 1
            continue
        # qmax = floor((2^63-1-(d-1))/d)；qmax*e < 2^63（e<d），可安全用有符号乘法。
        qmax: int = (9223372036854775807 - (d - 1)) // d
        t1: int = qmax * e
        h2: int = mulh64(d - 1, m_lo)
        l2: int = mul64(d - 1, m_lo)
        s_lo: int = l2 + t1
        s_hi: int = h2
        if l2 < 0 and t1 < 0:
            s_hi += 1
        elif (l2 < 0) != (t1 < 0):
            if s_lo >= 0:
                s_hi += 1
        if u64_ge(s_hi, p_hi) == 1:
            L += 1
            continue
        return [1, m_lo, L]
    return [0, 0, 0]


def emit_ro_const64(st: EmitState, v: int) -> str:
    # backend/impl.cpp emit_ro_const64：标签号与 fresh_label 共用一个计数器。
    lab: str = ".Ldivm_" + str(st.lc[0])
    st.lc[0] += 1
    emit(st, "\t.pushsection .rodata")
    emit(st, "\t.align 8")
    emit(st, lab + ":")
    emit(st, "\t.quad " + hex64_16(v))
    emit(st, "\t.popsection")
    return lab


def gen_div_const_emit(st: EmitState, d: int, mode: int, a_nn: int) -> None:
    ad: int = d
    if ad < 0:
        ad = 0 - ad
    pl: int = pow2_log2_i(ad)
    mp: int = 0
    L: int = 0
    ok: int = 0
    if pl >= 0:
        L = pl
        ok = 1
    else:
        mg: list[int] = udiv_magic(ad)
        ok = mg[0]
        mp = mg[1]
        L = mg[2]
    if ok == 0:
        fail("div_const: no magic for constant divisor " + str(d))
    if a_nn == 1 and d > 0:
        if pl >= 0:
            emit2(st, "movq", "%r9", "%rax")
            if mode == DIV_MODE_MOD:
                if pl > 0:
                    emit_imm_i(st, "andq", ad - 1, "%rax")
            elif pl > 0:
                emit_imm_i(st, "shrq", pl, "%rax")
            return
        emit2(st, "movq", "%r9", "%r11")
        lab: str = emit_ro_const64(st, mp)
        emit1(st, "mulq", lab + "(%rip)")
        emit2(st, "addq", "%r11", "%rdx")
        emit_imm_i(st, "shrq", L, "%rdx")
        if mode != DIV_MODE_MOD:
            emit2(st, "movq", "%rdx", "%rax")
            return
        emit2(st, "movq", "%rdx", "%rcx")
        emit_imm_i(st, "imulq", d, "%rcx")
        emit2(st, "movq", "%r9", "%rax")
        emit2(st, "subq", "%rcx", "%rax")
        return
    if pl >= 0:
        emit2(st, "movq", "%r9", "%rax")
        if pl > 0:
            emit2(st, "movq", "%rax", "%rcx")
            emit_imm_i(st, "sarq", 63, "%rcx")
            emit_imm_i(st, "andq", ad - 1, "%rcx")
            emit2(st, "addq", "%rcx", "%rax")
            emit_imm_i(st, "sarq", pl, "%rax")
    else:
        emit2(st, "movq", "%r9", "%r8")
        emit_imm_i(st, "sarq", 63, "%r8")
        emit2(st, "movq", "%r9", "%rax")
        emit2(st, "xorq", "%r8", "%rax")
        emit2(st, "subq", "%r8", "%rax")
        emit2(st, "movq", "%rax", "%r11")
        lab2: str = emit_ro_const64(st, mp)
        emit1(st, "mulq", lab2 + "(%rip)")
        emit2(st, "addq", "%r11", "%rdx")
        emit_imm_i(st, "shrq", L, "%rdx")
        emit2(st, "movq", "%rdx", "%rax")
        emit2(st, "xorq", "%r8", "%rax")
        emit2(st, "subq", "%r8", "%rax")
    if d < 0:
        emit1(st, "negq", "%rax")
    if mode == DIV_MODE_TRUNC:
        return
    emit2(st, "movq", "%rax", "%rcx")
    emit_imm_i(st, "imulq", d, "%rcx")
    emit2(st, "movq", "%r9", "%rdx")
    emit2(st, "subq", "%rcx", "%rdx")
    done: str = fresh_label(st, "dcdiv")
    emit2(st, "testq", "%rdx", "%rdx")
    if d > 0:
        emit1(st, "jns", done)
    else:
        emit1(st, "jle", done)
    if mode == DIV_MODE_FLOOR:
        emit1(st, "decq", "%rax")
        emit(st, done + ":")
        return
    emit_imm_i(st, "addq", d, "%rdx")
    emit(st, done + ":")
    emit2(st, "movq", "%rdx", "%rax")


def gen_div_const(st: EmitState, f: Func, ins: Inst, mode: int, sa: str, sb: str) -> int:
    # 返回 1 = 已发射（结果在 %rax）；0 = 走通用 idivq 路径。
    sv: list[int] = imm_parse(sb)
    if sv[0] == 0:
        return 0
    d: int = sv[1]
    if d == 0 or d == -1:
        return 0
    if mode == DIV_MODE_MOD and d == 1:
        emit2(st, "xorq", "%rax", "%rax")
        return 1
    if d == 1:
        return 1
    if d > 0 and (d & (d - 1)) == 0:
        pl: int = pow2_log2_i(d)
        if mode == DIV_MODE_MOD:
            emit_imm_i(st, "andq", d - 1, "%rax")
        else:
            emit_imm_i(st, "sarq", pl, "%rax")
        return 1
    a_nn: int = 0
    if ins.uses[0] < len(f.nn):
        a_nn = f.nn[ins.uses[0]]
    if a_nn == 1 and d > 0:
        mg: list[int] = udiv_magic_mulhi(d)
        if mg[0] == 1:
            hm: int = mg[1]
            hs: int = mg[2]
            lab: str = emit_ro_const64(st, hm)
            emit1(st, "mulq", lab + "(%rip)")
            if hs > 0:
                emit_imm_i(st, "shrq", hs, "%rdx")
            if mode != DIV_MODE_MOD:
                emit2(st, "movq", "%rdx", "%rax")
                return 1
            emit_imm_i(st, "imulq", d, "%rdx")
            emit2(st, "movq", sa, "%rax")
            emit2(st, "subq", "%rdx", "%rax")
            return 1
    emit2(st, "movq", sa, "%r9")
    gen_div_const_emit(st, d, mode, a_nn)
    return 1


def gen_div(st: EmitState, f: Func, ins: Inst, mode: int) -> None:
    # backend/ops.cpp gen_bin_int -> gen_floordiv/gen_mod 的完整序列。
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    d: str = dst_mop(f, st, ins.dst)
    if sa != "%rax":
        emit2(st, "movq", sa, "%rax")
    if gen_div_const(st, f, ins, mode, sa, sb) == 1:
        move_to(st, d, "%rax")
        return
    tag: str = "fdiv"
    if mode == DIV_MODE_MOD:
        tag = "mod"
    done: str = fresh_label(st, tag)
    emit2(st, "movq", sb, "%rcx")
    # gen_div_guard：除零 + INT64_MIN/-1 溢出都提前挡成可读 panic。
    ok: str = fresh_label(st, "divok")
    ok2: str = fresh_label(st, "divok2")
    emit2(st, "testq", "%rcx", "%rcx")
    emit1(st, "jne", ok)
    emit1(st, "call", "pa_panic_div0")
    emit(st, ok + ":")
    emit2(st, "cmpq", "$-1", "%rcx")
    emit1(st, "jne", ok2)
    emit1(st, "movabsq", "$0x8000000000000000, %r8")
    emit2(st, "cmpq", "%r8", "%rax")
    emit1(st, "jne", ok2)
    emit1(st, "call", "pa_panic_overflow")
    emit(st, ok2 + ":")
    emit(st, "\tcqto")
    emit1(st, "idivq", "%rcx")
    emit2(st, "testq", "%rdx", "%rdx")
    emit1(st, "je", done)
    emit2(st, "movq", "%rdx", "%r8")
    emit2(st, "xorq", "%rcx", "%r8")
    emit1(st, "jns", done)
    if mode == DIV_MODE_FLOOR:
        emit1(st, "decq", "%rax")
    else:
        emit2(st, "addq", "%rcx", "%rdx")
    emit(st, done + ":")
    if mode == DIV_MODE_MOD:
        emit2(st, "movq", "%rdx", "%rax")
    move_to(st, d, "%rax")


def bin_mnem(bop: int) -> str:
    if bop == 1:
        return "subq"
    if bop == 2:
        return "imulq"
    if bop == BIN_BITAND:
        return "andq"
    if bop == BIN_BITOR:
        return "orq"
    if bop == BIN_BITXOR:
        return "xorq"
    return "addq"


def gen_bin(st: EmitState, f: Func, ins: Inst) -> None:
    bop: int = ins.ival
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    d: str = dst_mop(f, st, ins.dst)
    if bop == BIN_FLOORDIV or bop == BIN_MOD:
        mode: int = DIV_MODE_FLOOR
        if bop == BIN_MOD:
            mode = DIV_MODE_MOD
        gen_div(st, f, ins, mode)
        return
    if bop == BIN_SHL or bop == BIN_SHR:
        mn2: str = "shlq"
        if bop == BIN_SHR:
            mn2 = "sarq"
        if len(d) > 0 and d[0] == "%" and sa == d:
            emit2(st, "movq", sb, "%rcx")
            emit2(st, mn2, "%cl", d)
            return
        if sa != "%rax":
            emit2(st, "movq", sa, "%rax")
        emit2(st, "movq", sb, "%rcx")
        emit2(st, mn2, "%cl", "%rax")
        move_to(st, d, "%rax")
        return
    if bop == BIN_POW:
        if sa != "%rax":
            emit2(st, "movq", sa, "%rax")
        emit2(st, "movq", sa, ARG_REGS[0])
        emit2(st, "movq", sb, ARG_REGS[1])
        emit1(st, "call", "pa_pow_i64")
        move_to(st, d, "%rax")
        return
    mn: str = bin_mnem(bop)
    if len(d) > 0 and d[0] == "%" and sa == d:
        emit2(st, mn, sb, d)
        return
    if sa != "%rax":
        emit2(st, "movq", sa, "%rax")
    emit2(st, mn, sb, "%rax")
    move_to(st, d, "%rax")


def gen_un(st: EmitState, f: Func, ins: Inst) -> None:
    uop: int = ins.ival
    sa: str = src_mop(f, st, ins.uses[0])
    d: str = dst_mop(f, st, ins.dst)
    if uop == UN_NOT:
        # backend/ops_cmp.cpp gen_un：emit_truth 后 setne/xorb/movzbq。int/bool 的
        # 真值 = 值本身：cmpq $0, src; setne %al（立即数先落 %rax）。
        src: str = sa
        if len(sa) > 0 and sa[0] == "$":
            emit2(st, "movq", sa, "%rax")
            src = "%rax"
        emit2(st, "cmpq", "$0", src)
        emit1(st, "setne", "%al")
        emit2(st, "xorb", "$1", "%al")
        emit2(st, "movzbq", "%al", "%rax")
        emit2(st, "movq", "%rax", d)
        return
    if sa != "%rax":
        emit2(st, "movq", sa, "%rax")
    if uop == UN_NEG:
        emit1(st, "negq", "%rax")
    elif uop == UN_BITNOT:
        emit1(st, "notq", "%rax")
    move_to(st, d, "%rax")


def cmp_compare(st: EmitState, f: Func, ins: Inst) -> None:
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    if is_mem(sa) == 1 and is_mem(sb) == 1:
        emit2(st, "movq", sa, "%rax")
        emit2(st, "cmpq", sb, "%rax")
    elif is_mem(sa) == 1 or sa[0] == "%":
        emit2(st, "cmpq", sb, sa)
    else:
        emit2(st, "movq", sa, "%rax")
        emit2(st, "cmpq", sb, "%rax")


def gen_cmp(st: EmitState, f: Func, ins: Inst) -> None:
    cmp_compare(st, f, ins)
    d: str = dst_mop(f, st, ins.dst)
    emit1(st, CMP_SETCC[ins.ival], "%al")
    emit2(st, "movzbq", "%al", "%rax")
    move_to(st, d, "%rax")


def gen_cmp_branch(st: EmitState, f: Func, ins: Inst, br: Inst) -> None:
    comment(st, ins.text + " -> " + br.text)
    cmp_compare(st, f, ins)
    emit1(st, CMP_JCC[ins.ival], block_label(f.idx, br.tgt))
    emit1(st, "jmp", block_label(f.idx, br.tgt2))


def gen_branch(st: EmitState, f: Func, ins: Inst) -> None:
    sa: str = src_mop(f, st, ins.uses[0])
    if len(sa) > 0 and sa[0] == "$":
        v: int = int(sa[1:])
        if v != 0:
            emit1(st, "jmp", block_label(f.idx, ins.tgt))
        else:
            emit1(st, "jmp", block_label(f.idx, ins.tgt2))
        return
    emit2(st, "cmpq", "$0", sa)
    emit1(st, "jne", block_label(f.idx, ins.tgt))
    emit1(st, "jmp", block_label(f.idx, ins.tgt2))


def gen_jump(st: EmitState, f: Func, ins: Inst) -> None:
    emit1(st, "jmp", block_label(f.idx, ins.tgt))


def emit_epilogue(st: EmitState, f: Func) -> None:
    emit(st, "\t.cfi_remember_state")
    cfa: int = f.pad + 8 * f.n_saved + 8
    if f.pad > 0:
        emit2(st, "addq", "$" + str(f.pad), "%rsp")
        cfa -= f.pad
        emit(st, "\t.cfi_def_cfa_offset " + str(cfa))
    i: int = f.n_saved - 1
    while i >= 0:
        emit1(st, "popq", SLOT_REGS[i])
        emit(st, "\t.cfi_restore " + SLOT_REGS[i])
        cfa -= 8
        emit(st, "\t.cfi_def_cfa_offset " + str(cfa))
        i -= 1
    emit(st, "\tret")
    emit(st, "\t.cfi_restore_state")


def gen_return(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    if len(ins.uses) > 0 and ins.uses[0] >= 0:
        s: str = src_mop(f, st, ins.uses[0])
        if s != "%rax":
            emit2(st, "movq", s, "%rax")
    else:
        emit1(st, "xorl", "%eax, %eax")
    emit_epilogue(st, f)


def gen_call_direct(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    i: int = 0
    while i < len(ins.uses):
        if i >= 6:
            fail("call.direct with >6 args unsupported")
        s: str = src_mop(f, st, ins.uses[i])
        if s != ARG_REGS[i]:
            emit2(st, "movq", s, ARG_REGS[i])
        i += 1
    emit1(st, "xorl", "%eax, %eax")
    emit1(st, "call", ".Lf" + str(ins.func))
    if ins.dst >= 0:
        # backend/impl.cpp dst_unused：结果无人使用时 stage0 不发写回（顶层
        # `main()` 这类丢弃返回值的调用就是这种形态）。
        if f.use_count[ins.dst] > 0:
            d: str = dst_mop(f, st, ins.dst)
            if d != "%rax":
                emit2(st, "movq", "%rax", d)


def is_print_rt(name: str) -> int:
    if name == "pa_print_lock" or name == "pa_print_sep" or name == "pa_print_end":
        return 1
    if name == "pa_print_unlock":
        return 1
    if name == "pa_print_i64" or name == "pa_print_f64":
        return 1
    return 0


def gen_call_rt(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    if ins.rt == "pa_rc_inc":
        emit_inc(st, f, ins.uses[0])
        return
    if ins.rt == "pa_rc_dec":
        emit_dec(st, f, ins.uses[0])
        return
    if ins.rt == "pa_vt_shutdown" or ins.rt == "pa_gc_shutdown" or ins.rt == "pa_rc_shutdown":
        emit1(st, "call", ins.rt)
        return
    if is_print_rt(ins.rt) == 1:
        i: int = 0
        while i < len(ins.uses):
            emit2(st, "movq", src_mop(f, st, ins.uses[i]), ARG_REGS[i])
            i += 1
        emit1(st, "call", ins.rt)
        if ins.dst >= 0:
            if f.use_count[ins.dst] > 0:
                d: str = dst_mop(f, st, ins.dst)
                if d != "%rax":
                    emit2(st, "movq", "%rax", d)
        return
    fail("unsupported call.rt: " + ins.rt)


def gen_inst(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    if ins.op == "const.int" or ins.op == "const.none":
        gen_const(st, f, ins)
    elif ins.op == "const.str":
        emit2(st, "leaq", ".Lstr" + str(ins.sidx) + "(%rip)", "%rax")
        move_to(st, dst_mop(f, st, ins.dst), "%rax")
    elif ins.op == "load.global":
        emit2(st, "movq", global_sym(m, ins.gidx) + "(%rip)", "%rax")
        move_to(st, dst_mop(f, st, ins.dst), "%rax")
    elif ins.op == "store.global":
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
        emit2(st, "movq", "%rax", global_sym(m, ins.gidx) + "(%rip)")
    elif ins.op == "func.addr":
        emit2(st, "leaq", ".Lclos" + str(ins.tgt) + "(%rip)", "%rax")
        move_to(st, dst_mop(f, st, ins.dst), "%rax")
    elif ins.op == "load.slot":
        gen_load_slot(st, m, f, ins)
    elif ins.op == "store.slot":
        gen_store_slot(st, m, f, ins)
    elif bin_kind(ins.op) >= 0:
        gen_bin(st, f, ins)
    elif un_kind(ins.op) >= 0:
        gen_un(st, f, ins)
    elif cmp_kind(ins.op) >= 0:
        gen_cmp(st, f, ins)
    elif ins.op == "branch":
        gen_branch(st, f, ins)
    elif ins.op == "jump":
        gen_jump(st, f, ins)
    elif ins.op == "return":
        gen_return(st, m, f, ins)
    elif ins.op == "call.direct":
        gen_call_direct(st, m, f, ins)
    elif ins.op == "call.rt":
        gen_call_rt(st, m, f, ins)
    else:
        fail("unsupported IR op: " + ins.text)


def can_fuse_store(f: Func, ins: Inst, nx: Inst) -> int:
    if ins.dst < 0:
        return 0
    if ins.op == "store.slot" or ins.op == "store.global":
        return 0
    if nx.op != "store.slot":
        return 0
    if len(nx.uses) < 1 or nx.uses[0] != ins.dst:
        return 0
    s: int = nx.sidx
    if s < 0 or s >= f.n_named:
        return 0
    # -O0 只融合到已提升到寄存器的槽（can_fuse 的 opt_<1 判据）。
    if f.slot_reg[s] == "":
        return 0
    if f.use_count[ins.dst] != 1:
        return 0
    if f.cross_block[ins.dst] != 0:
        return 0
    return 1


def invalidate_slot(st: EmitState, f: Func, slot: int) -> None:
    r: str = f.slot_reg[slot]
    if r == "":
        return
    v: int = 0
    while v < f.nv:
        if st.alias[v] == r:
            st.alias[v] = ""
        v += 1


def emit_block(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> None:
    nv: int = f.nv
    st.alias = []
    st.cv_has = []
    st.cv_val = []
    v: int = 0
    while v < nv:
        st.alias.append("")
        st.cv_has.append(0)
        st.cv_val.append(0)
        v += 1
    st.first_use_block = big_list(nv)
    st.stores_block = []
    s: int = 0
    while s < f.n_named:
        st.stores_block.append([])
        s += 1
    k: int = 0
    for ins in b.insts:
        for u in ins.uses:
            if k < st.first_use_block[u]:
                st.first_use_block[u] = k
        if ins.op == "store.slot":
            st.stores_block[ins.sidx].append(k)
        k += 1
    i: int = 0
    while i < len(b.insts):
        ins: Inst = b.insts[i]
        st.dst_loc = ""
        st.cur_pos = i
        # 1) cmp + branch 融合（条件只用于分支）
        if i + 1 < len(b.insts):
            nx: Inst = b.insts[i + 1]
            if cmp_kind(ins.op) >= 0 and nx.op == "branch":
                if len(nx.uses) > 0 and nx.uses[0] == ins.dst and single_use_in_block(f, ins.dst) == 1:
                    gen_cmp_branch(st, f, ins, nx)
                    i += 2
                    continue
        # 2) 生产者 -> store.slot 融合（-O0：目标槽必须在寄存器）
        fused_slot: int = -1
        if i + 1 < len(b.insts):
            nx2: Inst = b.insts[i + 1]
            if can_fuse_store(f, ins, nx2) == 1:
                fused_slot = nx2.sidx
                st.dst_loc = slot_mop(f, fused_slot)
        # 3) 可延迟常量：不生成指令，使用者直接当立即数
        if fused_slot < 0 and (ins.op == "const.int" or ins.op == "const.none") and ins.dst >= 0:
            if single_use_in_block(f, ins.dst) == 1:
                v2: int = ins.ival
                if v2 >= -2147483648 and v2 <= 2147483647:
                    st.cv_has[ins.dst] = 1
                    st.cv_val[ins.dst] = v2
                    i += 1
                    continue
        set_loc(st, f, ins.line)
        comment(st, ins.text)
        gen_inst(st, m, f, ins)
        if fused_slot >= 0:
            invalidate_slot(st, f, fused_slot)
            i += 2
        else:
            i += 1


def def_line(m: Module, fidx: int) -> int:
    if fidx <= 0 or fidx - 1 >= len(m.deflines):
        fail("no source line for function " + str(fidx))
    return m.deflines[fidx - 1]


def fn_name(m: Module, f: Func) -> str:
    if f.idx == 0:
        return "__pa_main"
    if f.idx - 1 < len(m.defnames):
        return m.defnames[f.idx - 1]
    return f.irname


def emit_func(st: EmitState, m: Module, f: Func) -> None:
    emit(st, "")
    emit(st, "# ---- " + f.irname + " (" + f.ret + ") ----")
    emit(st, "\t.p2align 5")
    emit(st, ".Lf" + str(f.idx) + ":")
    emit(st, ".LdbgStart" + str(f.idx) + ":")
    sym: str = f_sym(f)
    emit(st, "\t.type " + sym + ", @function")
    emit(st, sym + ":")
    emit(st, "\t.cfi_startproc")
    st.cur_loc = 0
    cfa: int = 8
    i: int = 0
    while i < f.n_saved:
        emit1(st, "pushq", SLOT_REGS[i])
        cfa += 8
        emit(st, "\t.cfi_def_cfa_offset " + str(cfa))
        emit(st, "\t.cfi_offset " + SLOT_REGS[i] + ", -" + str(cfa))
        i += 1
    if f.pad > 0:
        emit2(st, "subq", "$" + str(f.pad), "%rsp")
        cfa = 8 + 8 * f.n_saved + f.pad
        emit(st, "\t.cfi_def_cfa_offset " + str(cfa))
    is_param: list[int] = zero_list(f.n_named)
    for pp in f.params:
        if pp.slot >= 0 and pp.slot < f.n_named:
            is_param[pp.slot] = 1
    s: int = 0
    while s < f.n_named:
        if is_param[s] == 0:
            emit2(st, "movq", "$0", slot_mop(f, s))
        s += 1
    i = 0
    while i < len(f.params):
        move_to(st, slot_mop(f, f.params[i].slot), ARG_REGS[i])
        i += 1
    cold: str = ""
    ok: str = ""
    if f.self_rec == 1:
        cold = fresh_label(st, "gdc")
        ok = fresh_label(st, "gdo")
        emit2(st, "cmpq", "pa_stack_floor(%rip)", "%rsp")
        emit1(st, "jb", cold)
        emit(st, ok + ":")
    else:
        emit2(st, "cmpq", "pa_stack_floor(%rip)", "%rsp")
        emit1(st, "jae", "1f")
        emit1(st, "call", "pa_recursion_guard")
        emit(st, "\t1:")
    bi: int = 0
    for b in f.blocks:
        if bi != b.blk:
            fail("non-contiguous block labels in " + f.irname)
        if f.loop_header[bi] == 1:
            emit(st, "\t.p2align 5")
        emit(st, block_label(f.idx, bi) + ":")
        emit_block(st, m, f, b, bi)
        bi += 1
    if f.self_rec == 1:
        emit(st, cold + ":")
        emit1(st, "call", "pa_recursion_guard")
        emit1(st, "jmp", ok)
    emit(st, ".LdbgEnd" + str(f.idx) + ":")
    emit(st, "\t.cfi_endproc")
    emit(st, "\t.size " + sym + ", .-" + sym)


def asm_escape(s: str) -> str:
    r: str = ""
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c == "\\":
            r += "\\\\"
        elif c == "\"":
            r += "\\\""
        elif c == "\n":
            r += "\\n"
        elif c == "\t":
            r += "\\t"
        else:
            r += c
        i += 1
    return r


def mul64(a: int, b: int) -> int:
    al: list[int] = [a & 0xFFFF, (a >> 16) & 0xFFFF, (a >> 32) & 0xFFFF, (a >> 48) & 0xFFFF]
    bl: list[int] = [b & 0xFFFF, (b >> 16) & 0xFFFF, (b >> 32) & 0xFFFF, (b >> 48) & 0xFFFF]
    r: list[int] = [0, 0, 0, 0]
    i: int = 0
    while i < 4:
        j: int = 0
        while j + i < 4:
            r[i + j] += al[i] * bl[j]
            j += 1
        i += 1
    carry: int = 0
    i = 0
    while i < 4:
        v: int = r[i] + carry
        r[i] = v & 0xFFFF
        carry = v >> 16
        i += 1
    return r[0] | (r[1] << 16) | (r[2] << 32) | (r[3] << 48)


def lshr(h: int, k: int) -> int:
    return (h >> k) & ((1 << (64 - k)) - 1)


def str_hash(s: str) -> int:
    h: int = 1469598103934665603
    i: int = 0
    while i < len(s):
        c: int = 0
        ch: str = s[i]
        c = ord(ch) & 0xFF
        h = h ^ c
        h = mul64(h, 1099511628211)
        i += 1
    h = h ^ lshr(h, 30)
    h = mul64(h, -4658895280553007687)
    h = h ^ lshr(h, 27)
    h = mul64(h, -7723592293110705685)
    h = h ^ lshr(h, 31)
    if h == 0:
        h = 1
    return h


def hex64(v: int) -> str:
    digits: str = "0123456789abcdef"
    out: str = ""
    x: int = v
    i: int = 0
    while i < 16:
        d: int = x & 15
        out = digits[d] + out
        x = lshr(x, 4)
        i += 1
    j: int = 0
    while j < 15 and out[j] == "0":
        j += 1
    return "0x" + out[j:]


def q(s: str) -> str:
    return "\t.quad " + s


def emit_module(m: Module) -> list[str]:
    st: EmitState = EmitState(0)
    path: str = m.srcpath
    emit(st, "\t.section .data.rel.ro,\"aw\",@progbits")
    i: int = 0
    while i < len(m.strings):
        s: str = m.strings[i]
        emit(st, "\t.align 8")
        emit(st, "\t.quad 0")
        emit(st, "\t.quad 0")
        emit(st, "\t.long 0x80000000")
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        emit(st, ".Lstr" + str(i) + ":")
        emit(st, q(str(m.pubs[i])))
        emit(st, q(str(len(s))))
        hv: int = str_hash(s)
        if len(s) > 7:
            emit(st, q("0x" + hex64(hv)[2:]))
        else:
            emit(st, "\t.quad 0")
        emit(st, q(".Lstr" + str(i) + "_c"))
        emit(st, q("0x" + hex64(hv)[2:]))
        emit(st, ".Lstr" + str(i) + "_c:")
        emit(st, "\t.ascii \"" + asm_escape(s) + "\"")
        emit(st, "\t.byte 0")
        i += 1
    emit(st, "\t.section .data.rel.ro,\"aw\",@progbits")
    emit(st, "\t.align 8")
    emit(st, ".Lstrtab:")
    i = 0
    while i < len(m.strings):
        emit(st, q(".Lstr" + str(i)))
        i += 1
    if len(m.strings) == 0:
        emit(st, "\t.quad 0")
    emit(st, "\t.bss")
    emit(st, "\t.align 8")
    i = 0
    while i < len(m.globals):
        g: str = global_sym(m, i)
        emit(st, "\t.globl " + g)
        emit(st, g + ":")
        emit(st, "\t.zero 8")
        i += 1
    emit(st, "\t.section .data.rel.ro,\"aw\",@progbits")
    emit(st, "\t.align 8")
    emit(st, ENTRY_SYM + "$roots:")
    i = 0
    while i < len(m.globals):
        emit(st, q(global_sym(m, i)))
        i += 1
    emit(st, "\t.section .data.rel.ro,\"aw\",@progbits")
    i = 0
    while i < len(m.funcs):
        emit(st, "\t.align 8")
        emit(st, "\t.quad 0")
        emit(st, "\t.quad 0")
        emit(st, "\t.long 0x80000000")
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        emit(st, ".Lclos" + str(i) + ":")
        emit(st, q(".Lshim" + str(i)))
        emit(st, "\t.quad 0")
        i += 1
    emit(st, "\t.section .rodata")
    emit(st, "\t.Ldbfile: .asciz \"" + asm_escape(path) + "\"")
    i = 0
    while i < len(m.funcs):
        emit(st, "\t.Lfnname" + str(i) + ": .asciz \"" + asm_escape(fn_name(m, m.funcs[i])) + "\"")
        i += 1
    emit(st, "\t.text")
    emit(st, "\t.file 1 \"" + asm_escape(path) + "\"")
    for f in m.funcs:
        emit_func(st, m, f)
    i = 0
    while i < len(m.funcs):
        emit(st, "\t.Lshim" + str(i) + ":")
        emit(st, "\t.cfi_startproc")
        emit(st, "\tmovq %fs:pa_dyn_ret_f64@tpoff, %rax")
        emit(st, "\tmovq $0, %fs:pa_dyn_ret_f64@tpoff")
        emit(st, "\ttestq %rax, %rax")
        emit(st, "\tjne .Lshimfastf64" + str(i))
        emit(st, "\tjmp .Lf" + str(i))
        emit(st, "\t.Lshimfastf64" + str(i) + ":")
        emit(st, "\tsubq $8, %rsp")
        emit(st, "\t.cfi_def_cfa_offset 16")
        emit(st, "\tcall .Lf" + str(i))
        emit(st, "\tmovq %rax, %rdi")
        emit(st, "\tcall pa_any_to_f64")
        emit(st, "\tmovq %xmm0, %rax")
        emit(st, "\taddq $8, %rsp")
        emit(st, "\t.cfi_def_cfa_offset 8")
        emit(st, "\t.cfi_endproc")
        emit(st, "\tret")
        i += 1
    emit(st, "\t.section .data.rel.ro,\"aw\",@progbits")
    emit(st, "\t.align 8")
    emit(st, ".Ldbgtab:")
    emit(st, q(".Ldbfile"))
    emit(st, q(".Ldbg_entries"))
    emit(st, q(str(2 * len(m.funcs) + len(st.rec_line))))
    emit(st, ".Ldbg_entries:")
    fi: int = 0
    while fi < len(m.funcs):
        emit(st, q(".LdbgStart" + str(fi)))
        emit(st, q(".Lfnname" + str(fi)))
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        ri: int = 0
        while ri < len(st.rec_fn):
            if st.rec_fn[ri] == fi:
                emit(st, q(st.rec_label[ri]))
                emit(st, q(".Lfnname" + str(fi)))
                emit(st, "\t.long " + str(st.rec_line[ri]))
                emit(st, "\t.long 0")
            ri += 1
        emit(st, q(".LdbgEnd" + str(fi)))
        emit(st, "\t.quad 0")
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        fi += 1
    emit(st, "\t.text")
    emit(st, "\t.globl main")
    emit(st, "\t.type main, @function")
    emit(st, "main:")
    emit(st, "\t.cfi_startproc")
    emit(st, "\tpushq %rbp")
    emit(st, "\t.cfi_def_cfa_offset 16")
    emit(st, "\t.cfi_offset %rbp, -16")
    emit(st, "\tmovq %rsp, %rbp")
    emit(st, "\t.cfi_def_cfa_register %rbp")
    emit(st, "\tsubq $16, %rsp")
    emit(st, "\tmovq %rdi, (%rsp)")
    emit(st, "\tmovq %rsi, 8(%rsp)")
    emit(st, "\tleaq " + ENTRY_SYM + "$roots(%rip), %rdi")
    emit(st, "\tmovq $" + str(len(m.globals)) + ", %rsi")
    emit(st, "\tmovq %rbp, %rdx")
    emit(st, "\tcall pa_gc_init")
    emit(st, "\tcall pa_rc_stats_init")
    emit(st, "\tcall pa_disable_unknown_index")
    emit(st, "\tleaq .Lstrtab(%rip), %rdi")
    emit(st, "\tmovq $" + str(len(m.strings)) + ", %rsi")
    emit(st, "\tcall pa_register_literals")
    emit(st, "\tcall pa_static_strs_init")
    emit(st, "\tleaq .Ldbgtab(%rip), %rdi")
    emit(st, "\tcall pa_debug_register")
    emit(st, "\tmovslq (%rsp), %rdi")
    emit(st, "\tmovq 8(%rsp), %rsi")
    emit(st, "\tcall pa_sys_set_args")
    emit(st, "\taddq $16, %rsp")
    emit(st, "\tcall .Lf0")
    emit(st, "\tpopq %rbp")
    emit(st, "\t.cfi_def_cfa %rsp, 8")
    emit(st, "\tret")
    emit(st, "\t.cfi_endproc")
    emit(st, "\t.size main, .-main")
    emit(st, "\t.section .note.GNU-stack,\"\",@progbits")
    return st.out


def main() -> int:
    args: list[str] = sys.argv
    if len(args) < 3:
        sys.stderr.write("usage: asm <ir.txt> <source.py>\n")
        return 2
    irpath: str = args[1]
    srcpath: str = args[2]
    m: Module = parse_ir(irpath)
    src: Src = parse_ir_source(srcpath)
    m.srcpath = srcpath
    m.defnames = src.names
    m.deflines = src.lines
    if len(m.funcs) == 0:
        fail("no functions in IR")
    for f in m.funcs:
        analyze_func(f)
    lines: list[str] = emit_module(m)
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


sys.exit(main())
