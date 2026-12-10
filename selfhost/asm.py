# selfhost/asm.py —— 后端自举原型：IR 文本 -> x86-64 asm（与 stage0 `pyadamas asm -O0` 逐字节对拍）
#
# 输入：stage0 `pyadamas ir -O0 <src>` 的文本 dump + 源文件路径。
# 输出：stdout 上的 GNU as 汇编，目标是与 stage0 后端对同一 IR 的发射结果逐字节相同。
# 支持子集（见 docs/arch/69-selfhost-asm.md）：单个基本块函数、无命名槽（无参数/无局部变量）、
# int/str/func 三类值、RC inc/dec 内联、全局读写、func.addr、返回、整数加减乘。
# 不支持的一律显式报错（exit 2），不允许静默产出错 asm。
from dataclasses import dataclass
from typing import Any
import sys

BIG: int = 1 << 60
ENTRY_SYM: str = "pyadamas$_1_1entry_1_1$v$0"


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
    rt: str
    typ: str


class Block:
    def __init__(self, blk: int, insts: list[Inst]) -> None:
        self.blk: int = blk
        self.insts: list[Inst] = insts


class Func:
    def __init__(self, idx: int, irname: str, ret: str, blocks: list[Block],
                 vtypes: list[str], consts: list[int], has_const: list[int],
                 nvreg: int, nslots: int, slots: list[int],
                 out_bytes: int, pad: int) -> None:
        self.idx: int = idx
        self.irname: str = irname
        self.ret: str = ret
        self.blocks: list[Block] = blocks
        self.vtypes: list[str] = vtypes
        self.consts: list[int] = consts
        self.has_const: list[int] = has_const
        self.nvreg: int = nvreg
        self.nslots: int = nslots
        self.slots: list[int] = slots
        self.out_bytes: int = out_bytes
        self.pad: int = pad


class Module:
    def __init__(self, globals_: list[str], strings: list[str], pubs: list[int],
                 funcs: list[Func], srcpath: str, defnames: list[str],
                 deflines: list[int]) -> None:
        self.globals: list[str] = globals_
        self.strings: list[str] = strings
        self.pubs: list[int] = pubs
        self.funcs: list[Func] = funcs
        self.srcpath: str = srcpath
        self.defnames: list[str] = defnames
        self.deflines: list[int] = deflines


@dataclass
class Src:
    names: list[str]
    lines: list[int]


class EmitState:
    def __init__(self) -> None:
        self.out: list[str] = []
        self.lc: list[int] = [0]
        self.dbgseq: list[int] = [0]
        self.rec_fn: list[int] = []
        self.rec_label: list[str] = []
        self.rec_line: list[int] = []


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


def parse_vreg(tok: str) -> int:
    if len(tok) < 2 or tok[0] != "%":
        fail("bad vreg token: " + tok)
    return int(tok[1:])


def parse_inst(raw: str) -> Inst:
    s: str = raw
    while s != "" and (s[0] == " " or s[0] == "\t"):
        s = s[1:]
    typ: str = ""
    tp: int = find_sub(s, "  ; ")
    if tp >= 0:
        typ = s[tp + 4:]
        s = s[:tp]
    dst: int = -1
    rest: str = s
    eq: int = find_sub(s, " = ")
    if eq >= 0:
        lhs: str = s[:eq]
        rest = s[eq + 3:]
        if lhs != "_" and lhs[0] == "%":
            dst = parse_vreg(lhs)
    toks: list[str] = split_ws(rest)
    if len(toks) == 0:
        fail("empty instruction: " + raw)
    op: str = toks[0]
    uses: list[int] = []
    gidx: int = -1
    sidx: int = -1
    ival: int = 0
    tgt: int = -1
    rt: str = ""
    if op == "const.str":
        sidx = int(toks[1][1:])
    elif op == "const.int":
        ival = int(toks[1])
    elif op == "load.global":
        gidx = int(toks[1][1:])
    elif op == "store.global":
        gidx = int(strip_comma(toks[1])[1:])
        uses.append(parse_vreg(toks[2]))
    elif op == "func.addr":
        tgt = int(toks[1][1:])
    elif op == "call.rt":
        p: int = 0
        # tokens: call.rt NAME(args...)  —— NAME 在 toks[1] 里，按 '(' 切
        t1: str = toks[1]
        q: int = find_sub(t1, "(")
        argtxt: str = ""
        if q >= 0:
            rt = t1[:q]
            argtxt = strip_end(t1[q + 1:], ")")
        else:
            rt = t1
        # 实参可能是 %a,%b（无空格分隔），逐个扫
        cur: str = ""
        j: int = 0
        while j < len(argtxt):
            ch: str = argtxt[j]
            if ch == ",":
                if cur != "":
                    uses.append(parse_vreg(cur))
                cur = ""
            elif ch == " ":
                pass
            else:
                cur += ch
            j += 1
        if cur != "":
            uses.append(parse_vreg(cur))
        _ = p
    elif op == "bin.add" or op == "bin.sub" or op == "bin.mul":
        uses.append(parse_vreg(strip_comma(toks[1])))
        uses.append(parse_vreg(toks[2]))
    elif op == "un.neg":
        uses.append(parse_vreg(toks[1]))
    elif op == "return":
        uses.append(parse_vreg(toks[1]))
    else:
        fail("unsupported IR op: " + rest)
    return Inst(s, op, dst, uses, gidx, sidx, ival, tgt, rt, typ)


def strip_comma(s: str) -> str:
    if len(s) > 0 and s[len(s) - 1] == ",":
        return s[:len(s) - 1]
    return s


def read_text(path: str) -> str:
    f = open(path, "r")
    t: str = f.read()
    f.close()
    return t


def parse_source(path: str) -> Src:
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
    # 'string #0 = "__main__" (pub 8)' -> [text, pub]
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
            toks: list[str] = split_ws(ln)
            fidx: int = int(toks[1][1:])
            irname: str = strip_end(toks[2], "()")
            ret: str = toks[4]
            blocks: list[Block] = []
            i += 1
            if i >= len(lines):
                fail("truncated func")
            sl: str = lines[i]
            # '  slots:' （本子集要求为空）
            st: str = sl
            while st != "" and st[0] == " ":
                st = st[1:]
            if st != "slots:":
                fail("unsupported named slots in " + irname + ": " + sl)
            i += 1
            while i < len(lines):
                cur: str = lines[i]
                if cur == "}":
                    i += 1
                    break
                if len(cur) > 2 and cur[0:2] == "bb":
                    colon: int = find_sub(cur, ":")
                    numtxt: str = cur[2:colon]
                    bnum: int = int(split_ws(numtxt)[0])
                    blocks.append(Block(bnum, []))
                    i += 1
                    continue
                if len(cur) > 2 and cur[0:2] == "  " and cur[2:3] != " ":
                    ins: Inst = parse_inst(cur)
                    if len(blocks) == 0:
                        fail("instruction outside block")
                    blocks[len(blocks) - 1].insts.append(ins)
                    i += 1
                    continue
                fail("unexpected IR line: " + cur)
            funcs.append(Func(fidx, irname, ret, blocks, [], [], [], 0, 0, [], 0, 0))
            continue
        i += 1
    return Module(globals_, strings, pubs, funcs, "", [], [])


def fill_types(f: Func) -> None:
    maxv: int = -1
    for b in f.blocks:
        for ins in b.insts:
            if ins.dst > maxv:
                maxv = ins.dst
            for u in ins.uses:
                if u > maxv:
                    maxv = u
    nv: int = maxv + 1
    vt: list[str] = []
    i: int = 0
    while i < nv:
        vt.append("")
        i += 1
    for b in f.blocks:
        for ins in b.insts:
            if ins.dst >= 0:
                vt[ins.dst] = ins.typ
    f.nvreg = nv
    f.vtypes = vt
    # const.int 的值表
    cst: list[int] = []
    hc: list[int] = []
    i = 0
    while i < nv:
        cst.append(0)
        hc.append(0)
        i += 1
    for b in f.blocks:
        for ins in b.insts:
            if ins.op == "const.int" and ins.dst >= 0:
                cst[ins.dst] = ins.ival
                hc[ins.dst] = 1
    f.consts = cst
    f.has_const = hc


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


def compute_slots(f: Func) -> None:
    nv: int = f.nvreg
    def_pos: list[int] = neg_list(nv)
    first_use: list[int] = big_list(nv)
    last_use: list[int] = neg_list(nv)
    pos: int = 0
    for b in f.blocks:
        for ins in b.insts:
            for u in ins.uses:
                if u < first_use[u]:
                    first_use[u] = pos
                last_use[u] = pos
            if ins.dst >= 0:
                def_pos[ins.dst] = pos
            pos += 1
    live_first: list[int] = big_list(nv)
    live_last: list[int] = neg_list(nv)
    b0: Block = f.blocks[0]
    cur: list[int] = zero_list(nv)
    k: int = len(b0.insts) - 1
    while k >= 0:
        ins: Inst = b0.insts[k]
        if ins.dst >= 0:
            cur[ins.dst] = 0
        for u in ins.uses:
            cur[u] = 1
            if k < live_first[u]:
                live_first[u] = k
            if k > live_last[u]:
                live_last[u] = k
        k -= 1
    v: int = 0
    while v < nv:
        if cur[v] == 1:
            live_first[v] = 0
        v += 1
    rs_v: list[int] = []
    rs_s: list[int] = []
    rs_e: list[int] = []
    dead: list[int] = []
    v = 0
    while v < nv:
        if def_pos[v] < 0 and first_use[v] == BIG:
            dead.append(v)
        else:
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
    # 插入排序（start,end,vreg 升序，稳定）
    i: int = 1
    while i < len(rs_v):
        j: int = i
        while j > 0:
            a: int = j - 1
            swap: int = 0
            if rs_s[j] < rs_s[a]:
                swap = 1
            elif rs_s[j] == rs_s[a] and rs_e[j] < rs_e[a]:
                swap = 1
            elif rs_s[j] == rs_s[a] and rs_e[j] == rs_e[a] and rs_v[j] < rs_v[a]:
                swap = 1
            if swap == 1:
                ts: int = rs_s[j]
                rs_s[j] = rs_s[a]
                rs_s[a] = ts
                te: int = rs_e[j]
                rs_e[j] = rs_e[a]
                rs_e[a] = te
                tv: int = rs_v[j]
                rs_v[j] = rs_v[a]
                rs_v[a] = tv
                j -= 1
            else:
                j = 0
        i += 1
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
    f.slots = slots
    f.nslots = nslots


def compute_out(f: Func) -> int:
    worst: int = 16
    for b in f.blocks:
        for ins in b.insts:
            need: int = 0
            if ins.op == "call.rt":
                need = 8 * (len(ins.uses) + 2)
            elif ins.op == "call" or ins.op == "call.direct" or ins.op == "vcall":
                fail("unsupported call op in " + f.irname)
            else:
                need = 0
            if need > worst:
                worst = need
    return (worst + 15) & (0 - 16)


def compute_frame(f: Func) -> None:
    f.out_bytes = compute_out(f)
    total: int = f.nslots
    fixed: int = f.out_bytes
    p: int = 8 * total
    while ((fixed + p) & 15) != 8:
        p += 8
    f.pad = f.out_bytes + p


def emit(st: EmitState, s: str) -> None:
    st.out.append(s)


def mem(f: Func, v: int) -> str:
    return str(f.out_bytes + 8 * f.slots[v]) + "(%rsp)"


def operand(f: Func, v: int) -> str:
    if f.has_const[v] == 1:
        return "$" + str(f.consts[v])
    return mem(f, v)


def is_str_ty(f: Func, v: int) -> int:
    t: str = f.vtypes[v]
    if t == "":
        fail("rc operand vreg " + str(v) + " has no static type")
    if t == "str" or t == "bytes":
        return 1
    return 0


def f_sym(f: Func) -> str:
    return "pyadamas_fn_" + str(f.idx) + f.irname


def global_sym(m: Module, idx: int) -> str:
    return ENTRY_SYM + "$g$" + m.globals[idx]


def emit_inc(st: EmitState, f: Func, ins: Inst) -> None:
    v: int = ins.uses[0]
    nonpos: int = st.lc[0]
    st.lc[0] += 1
    slow: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    check: int = is_str_ty(f, v)
    emit(st, "\tmovq " + mem(f, v) + ", %rdi")
    emit(st, "\ttestq %rdi, %rdi")
    emit(st, "\tje .Lincslow_" + str(slow))
    emit(st, "\tmovl -16(%rdi), %eax")
    emit(st, "\tcmpl $0x80000000, %eax")
    emit(st, "\tje .Lincdone_" + str(done))
    emit(st, "\ttestl %eax, %eax")
    if check == 1:
        emit(st, "\tjle .Lincslow_" + str(slow))
        emit(st, "\taddl $1, %eax")
        emit(st, "\tmovl %eax, -16(%rdi)")
        emit(st, "\tjmp .Lincdone_" + str(done))
    else:
        emit(st, "\tjle .Lincnonpos_" + str(nonpos))
        emit(st, "\taddl $1, %eax")
        emit(st, "\tmovl %eax, -16(%rdi)")
        emit(st, "\tjmp .Lincdone_" + str(done))
        emit(st, ".Lincnonpos_" + str(nonpos) + ":")
        emit(st, "\tjmp .Lincslow_" + str(slow))
    emit(st, ".Lincslow_" + str(slow) + ":")
    emit(st, "\tcall pa_rc_inc_slow")
    emit(st, ".Lincdone_" + str(done) + ":")


def emit_dec(st: EmitState, f: Func, ins: Inst) -> None:
    v: int = ins.uses[0]
    decle1: int = st.lc[0]
    st.lc[0] += 1
    slow: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    check: int = is_str_ty(f, v)
    emit(st, "\tmovq " + mem(f, v) + ", %rdi")
    emit(st, "\ttestq %rdi, %rdi")
    emit(st, "\tje .Ldecslow_" + str(slow))
    emit(st, "\tcmpl $0, pa_gc_phase_fast(%rip)")
    emit(st, "\tjne .Ldecslow_" + str(slow))
    emit(st, "\tmovl -16(%rdi), %eax")
    if check == 1:
        emit(st, "\tcmpl $0x80000000, %eax")
        emit(st, "\tje .Ldecdone_" + str(done))
        emit(st, "\tcmpl $1, %eax")
        emit(st, "\tjle .Ldecslow_" + str(slow))
        emit(st, "\tsubl $1, %eax")
        emit(st, "\tmovl %eax, -16(%rdi)")
        emit(st, "\tjmp .Ldecdone_" + str(done))
    else:
        emit(st, "\tsubl $1, %eax")
        emit(st, "\tjle .Ldecle1_" + str(decle1))
        emit(st, "\tmovl %eax, -16(%rdi)")
        emit(st, "\tjmp .Ldecdone_" + str(done))
        emit(st, ".Ldecle1_" + str(decle1) + ":")
        emit(st, "jo .Ldecdone_" + str(done))
    emit(st, ".Ldecslow_" + str(slow) + ":")
    emit(st, "\tcall pa_rc_dec_slow")
    emit(st, ".Ldecdone_" + str(done) + ":")


def emit_dbg(st: EmitState, fnidx: int, line: int) -> None:
    lab: str = ".Ldbg" + str(st.dbgseq[0])
    st.dbgseq[0] += 1
    emit(st, lab + ":")
    emit(st, "\t.loc 1 " + str(line))
    st.rec_fn.append(fnidx)
    st.rec_label.append(lab)
    st.rec_line.append(line)


def emit_inst(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    if ins.op == "const.int":
        return
    emit(st, "\t# " + ins.text)
    if ins.op == "const.str":
        emit(st, "\tleaq .Lstr" + str(ins.sidx) + "(%rip), %rax")
        emit(st, "\tmovq %rax, " + mem(f, ins.dst))
    elif ins.op == "load.global":
        emit(st, "\tmovq " + global_sym(m, ins.gidx) + "(%rip), %rax")
        emit(st, "\tmovq %rax, " + mem(f, ins.dst))
    elif ins.op == "store.global":
        emit(st, "\tmovq " + operand(f, ins.uses[0]) + ", %rax")
        emit(st, "\tmovq %rax, " + global_sym(m, ins.gidx) + "(%rip)")
    elif ins.op == "func.addr":
        emit(st, "\tleaq .Lclos" + str(ins.tgt) + "(%rip), %rax")
        emit(st, "\tmovq %rax, " + mem(f, ins.dst))
    elif ins.op == "call.rt":
        if ins.rt == "pa_rc_inc":
            emit_inc(st, f, ins)
        elif ins.rt == "pa_rc_dec":
            emit_dec(st, f, ins)
        elif ins.rt == "pa_vt_shutdown" or ins.rt == "pa_gc_shutdown" or ins.rt == "pa_rc_shutdown":
            emit(st, "\tcall " + ins.rt)
        else:
            fail("unsupported call.rt: " + ins.rt)
    elif ins.op == "bin.add" or ins.op == "bin.sub" or ins.op == "bin.mul":
        a: int = ins.uses[0]
        b: int = ins.uses[1]
        emit(st, "\tmovq " + operand(f, a) + ", %rax")
        mnem: str = "addq"
        if ins.op == "bin.sub":
            mnem = "subq"
        elif ins.op == "bin.mul":
            mnem = "imulq"
        emit(st, "\t" + mnem + " " + operand(f, b) + ", %rax")
        emit(st, "\tmovq %rax, " + mem(f, ins.dst))
    elif ins.op == "un.neg":
        emit(st, "\tmovq " + operand(f, ins.uses[0]) + ", %rax")
        emit(st, "\tnegq %rax")
        emit(st, "\tmovq %rax, " + mem(f, ins.dst))
    elif ins.op == "return":
        emit(st, "\tmovq " + operand(f, ins.uses[0]) + ", %rax")
        emit(st, "\t.cfi_remember_state")
        emit(st, "\taddq $" + str(f.pad) + ", %rsp")
        emit(st, "\t.cfi_def_cfa_offset 8")
        emit(st, "\tret")
        emit(st, "\t.cfi_restore_state")
        emit(st, ".LdbgEnd" + str(f.idx) + ":")
        emit(st, "\t.cfi_endproc")
        emit(st, "\t.size " + f_sym(f) + ", .-" + f_sym(f))
    else:
        fail("unsupported IR op: " + ins.text)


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
    emit(st, "\tsubq $" + str(f.pad) + ", %rsp")
    emit(st, "\t.cfi_def_cfa_offset " + str(8 + f.pad))
    emit(st, "\tcmpq pa_stack_floor(%rip), %rsp")
    emit(st, "\tjae 1f")
    emit(st, "\tcall pa_recursion_guard")
    emit(st, "\t1:")
    bi: int = 0
    for b in f.blocks:
        if bi != b.blk:
            fail("non-contiguous block labels")
        emit(st, ".Lf" + str(f.idx) + "_b" + str(bi) + ":")
        if f.idx != 0:
            emit_dbg(st, f.idx, def_line(m, f.idx))
        for ins in b.insts:
            if f.idx == 0 and ins.op == "func.addr":
                emit_dbg(st, 0, def_line(m, ins.tgt))
            emit_inst(st, m, f, ins)
        bi += 1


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
    return out[j:]


def q(s: str) -> str:
    return "\t.quad " + s


def emit_module(m: Module) -> list[str]:
    st: EmitState = EmitState()
    path: str = m.srcpath
    # ── 字符串对象表（.data.rel.ro）──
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
            emit(st, q("0x" + hex64(hv)))
        else:
            emit(st, "\t.quad 0")
        emit(st, q(".Lstr" + str(i) + "_c"))
        emit(st, q("0x" + hex64(hv)))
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
    # ── 全局槽（.bss）──
    emit(st, "\t.bss")
    emit(st, "\t.align 8")
    i = 0
    while i < len(m.globals):
        g: str = global_sym(m, i)
        emit(st, "\t.globl " + g)
        emit(st, g + ":")
        emit(st, "\t.zero 8")
        i += 1
    # ── GC 根表 ──
    emit(st, "\t.section .data.rel.ro,\"aw\",@progbits")
    emit(st, "\t.align 8")
    emit(st, ENTRY_SYM + "$roots:")
    i = 0
    while i < len(m.globals):
        emit(st, q(global_sym(m, i)))
        i += 1
    # ── 函数闭包对象 ──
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
    # ── 调试文件名 / 函数名 / .file ──
    emit(st, "\t.section .rodata")
    emit(st, "\t.Ldbfile: .asciz \"" + asm_escape(path) + "\"")
    i = 0
    while i < len(m.funcs):
        emit(st, "\t.Lfnname" + str(i) + ": .asciz \"" + asm_escape(fn_name(m, m.funcs[i])) + "\"")
        i += 1
    emit(st, "\t.text")
    emit(st, "\t.file 1 \"" + asm_escape(path) + "\"")
    # ── 函数体 ──
    for f in m.funcs:
        emit_func(st, m, f)
    # ── 闭包跳板（shims）──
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
    # ── 调试表 ──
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
    # ── main ──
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
    src: Src = parse_source(srcpath)
    m.srcpath = srcpath
    m.defnames = src.names
    m.deflines = src.lines
    if len(m.funcs) == 0:
        fail("no functions in IR")
    for f in m.funcs:
        if len(f.blocks) != 1:
            fail("multi-block function unsupported: " + f.irname)
        fill_types(f)
        compute_slots(f)
        compute_frame(f)
    lines: list[str] = emit_module(m)
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


sys.exit(main())
