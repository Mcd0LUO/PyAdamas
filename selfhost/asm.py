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
# R34 classself：本模块的类名（class 行解析后填入；项类型=类实例，堆类型）。
CLASS_TYPE_NAMES: list[str] = []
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
        # R37 G12：const.str vreg 的字面量文本与 UTF-8 字节长度（-1 = 非 const.str）。
        # 用于 backend/ops_cmp.cpp cmp_strconst_operand 的字面量特化判据。
        self.cstr_txt: list[str] = []
        self.cstr_len: list[int] = []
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
        # 帧记录（backend/block.cpp build_frame_scan_info + frame_.owned/scan）：
        # IR dump 不带 owned/unknown/scan_mask，asm.py 从槽类型 + store 点推导。
        # 记录头 6 字：prev/n/临时区起点/临时区字数/临时区位图/CFA。
        self.locals: int = 0
        self.rec_words: int = 0
        self.owned: list[int] = []
        self.owned_unknown: list[int] = []
        self.scan: list[int] = []
        self.scan_words: int = 0
        self.scan_mask: list[int] = []
        self.rec_entries: int = 0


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
        # R34 classself：类表（IR dump 的 class 行）+ 由源代码补齐的字段/方法名
        # 以及派生元数据（named slots/fields/own_slots/稳定类 id）。
        self.cls_names: list[str] = []
        self.cls_nfields: list[int] = []
        self.cls_vtables: list[list[int]] = []
        self.cls_quals: list[str] = []
        self.cls_ids: list[int] = []
        self.cls_own: list[list[int]] = []
        self.cls_named: list[int] = []
        self.ns_names: list[list[str]] = []
        self.ns_slots: list[list[int]] = []
        self.ns_min: list[list[int]] = []
        self.ns_max: list[list[int]] = []
        self.nf_names: list[list[str]] = []
        self.nf_offs: list[list[int]] = []
        # R35：类字段堆类型位图（1 = 已知堆指针）。IR dump 的 class 行只有
        # 字段数，堆字段要从源代码注解补（与 dtor/gcrel 发射同口径）。
        self.cls_field_heap: list[list[int]] = []
        self.cls_has_dtor: list[int] = []
        self.has_named_classes: int = 0


@dataclass
class Src:
    names: list[str]
    lines: list[int]
    cls_names: list[str]
    cls_fields: list[list[str]]
    cls_methods: list[list[str]]
    cls_field_tys: list[list[str]]


class EmitState:
    def __init__(self, nv: int) -> None:
        self.out: list[str] = []
        self.lc: list[int] = [0]
        self.dbgseq: list[int] = [0]
        # G15 零开销异常：当前函数的保护区标签（stage0 prepare_eh_plan 在
        # 函数开头按块/指令顺序预分配 .LehB_/.LehE_/.LehLP_），以及模块级
        # 每个函数一份 LSDA 计划（.cfi_lsda 的位置与表体都要按同一序号）。
        self.ehb: list[str] = []
        self.ehe: list[str] = []
        self.ehlp: list[str] = []
        self.ehb_seq: list[int] = [0]
        self.ehe_seq: list[int] = [0]
        self.ehlp_seq: list[int] = [0]
        self.eh_plan_func: list[str] = []
        self.eh_plan_beg: list[list[str]] = []
        self.eh_plan_end: list[list[str]] = []
        self.eh_plan_lp: list[list[str]] = []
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


def strip_ws(s: str) -> str:
    a: int = 0
    b: int = len(s)
    while a < b and (s[a] == " " or s[a] == "\t"):
        a += 1
    while b > a and (s[b - 1] == " " or s[b - 1] == "\t"):
        b -= 1
    return s[a:b]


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


def read_ir_text(path: str) -> str:
    # R39 G3：IR dump 的字符串常量把 CR 原样写进 "..."（stage0 Constant::quote
    # 只转义 " \\ \n \t），通用换行读取会把常量里的 CR 折成 LF，行结构被破坏
    # （首个受影响形态：string #N = "<CR>" (pub 1)）。IR 必须 newline="" 原样读。
    f = open(path, "r", newline="")
    t: str = f.read()
    f.close()
    return t


# ── R38 G21：隐式字段（源码扫描）────────────────────────────────────────
# IR dump 的 class 行只有字段数，字段名/堆位图要从源码补。stage0 允许
# __init__/方法体里的 self.x = v 自动长字段（typecheck add_implicit_field +
# R31 定型）：可定型字段按名字字典序预建，其余按首写序追加。这里用文本扫描
# 复刻同一顺序；类型只需分类到 heap/标量（field_heap_of 口径）。


def imp_src_ident_ok(t: str) -> int:
    if len(t) == 0:
        return 0
    i: int = 0
    while i < len(t):
        c: str = t[i]
        if not ((c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or
                (c >= "0" and c <= "9") or c == "_"):
            return 0
        i += 1
    return 1


def imp_src_ann_ok(t: str, cls_all: list[str]) -> int:
    if t == "int" or t == "bool" or t == "str" or t == "float":
        return 1
    if t[0:5] == "list[" or t[0:5] == "dict[" or t[0:6] == "tuple[":
        return 1
    i: int = 0
    while i < len(cls_all):
        if cls_all[i] == t:
            return 1
        i += 1
    return 0


def imp_src_lookup(t: str, flds: list[str], ftys: list[str],
                   imp_names: list[str], imp_tys: list[str],
                   mpn: list[str], mpa: list[str]) -> str:
    i: int = 0
    while i < len(mpn):
        if mpn[i] == t:
            return "@" + mpa[i]
        i += 1
    i = 0
    while i < len(imp_names):
        if imp_names[i] == t:
            return imp_tys[i]
        i += 1
    i = 0
    while i < len(flds):
        if flds[i] == t:
            return ftys[i]
        i += 1
    return ""


def imp_src_find_op(t: str) -> int:
    depth: int = 0
    i: int = 0
    while i < len(t):
        c: str = t[i]
        if c == chr(34) or c == chr(39):
            q: str = c
            i += 1
            while i < len(t) and t[i] != q:
                i += 1
            i += 1
            continue
        if c == "(" or c == "[" or c == "{":
            depth += 1
        elif c == ")" or c == "]" or c == "}":
            depth -= 1
        elif depth == 0 and i > 0:
            if c == "+" or c == "*" or c == "/" or c == "%" or c == "&":
                return i
            if c == "|" or c == "^":
                return i
            if c == "-" and i + 1 < len(t) and t[i + 1] == " ":
                return i
        i += 1
    return -1


def imp_src_type(rhs: str, cls_all: list[str], flds: list[str],
                 ftys: list[str], imp_names: list[str], imp_tys: list[str],
                 mpn: list[str], mpa: list[str], ctx: str) -> str:
    t: str = strip_ws(rhs)
    if len(t) == 0:
        fail("implicit field " + ctx + " empty initializer")
    if t == "True" or t == "False":
        return "bool"
    if t == "None":
        fail("implicit field " + ctx + " = None")
    c0: str = t[0]
    if c0 == chr(34) or c0 == chr(39):
        return "str"
    if len(t) > 1 and c0 == "f":
        c1: str = t[1]
        if c1 == chr(34) or c1 == chr(39):
            return "str"
    if c0 == "[":
        return "list[int]"
    if c0 == "{":
        return "dict[str, int]"
    if len(t) > 5 and t[0:5] == "self.":
        at: str = t[5:]
        if imp_src_ident_ok(at) == 1:
            ty0: str = imp_src_lookup(at, flds, ftys, imp_names, imp_tys, mpn,
                                     mpa)
            if len(ty0) > 0 and ty0[0] == "@":
                return imp_src_ann_type(ty0[1:], cls_all, ctx)
            if ty0 != "":
                return ty0
    ok: int = 1
    j: int = 0
    while j < len(t):
        c: str = t[j]
        if c < "0" or c > "9":
            if not (j == 0 and c == "-"):
                ok = 0
        j += 1
    if ok == 1:
        return "int"
    if imp_src_ident_ok(t) == 1:
        ty1: str = imp_src_lookup(t, flds, ftys, imp_names, imp_tys, mpn, mpa)
        if len(ty1) > 0 and ty1[0] == "@":
            return imp_src_ann_type(ty1[1:], cls_all, ctx)
        if ty1 != "":
            return ty1
        fail("implicit field " + ctx + " initializer unknown name: " + t)
    p: int = find_sub(t, "(")
    if p > 0 and len(t) > 0 and t[len(t) - 1] == ")":
        nm: str = strip_ws(t[:p])
        i: int = 0
        while i < len(cls_all):
            if cls_all[i] == nm:
                return nm
            i += 1
        fail("implicit field " + ctx + " initializer call not a class: " + t)
    opi: int = imp_src_find_op(t)
    if opi > 0:
        lt: str = imp_src_type(t[:opi], cls_all, flds, ftys, imp_names,
                               imp_tys, mpn, mpa, ctx)
        rt: str = imp_src_type(t[opi + 1:], cls_all, flds, ftys, imp_names,
                               imp_tys, mpn, mpa, ctx)
        op: str = t[opi:opi + 1]
        if op == "+" and lt == "str" and rt == "str":
            return "str"
        if (lt == "int" or lt == "bool") and (rt == "int" or rt == "bool"):
            return "int"
        fail("implicit field " + ctx + " binop types not modeled: " + t)
    fail("implicit field " + ctx + " initializer type not modeled: " + t)
    return ""


def imp_src_params(sigline: str, mpn: list[str], mpa: list[str]) -> None:
    p: int = find_sub(sigline, "(")
    if p < 0:
        return
    depth: int = 0
    e: int = len(sigline)
    q: int = p
    while q < len(sigline):
        c: str = sigline[q]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                e = q
                break
        q += 1
    inner: str = sigline[p + 1:e]
    parts: list[str] = []
    cur: str = ""
    depth2: int = 0
    k: int = 0
    while k < len(inner):
        c2: str = inner[k]
        if c2 == "(" or c2 == "[" or c2 == "{":
            depth2 += 1
        elif c2 == ")" or c2 == "]" or c2 == "}":
            depth2 -= 1
        if c2 == "," and depth2 == 0:
            parts.append(strip_ws(cur))
            cur = ""
        else:
            cur += c2
        k += 1
    if strip_ws(cur) != "":
        parts.append(strip_ws(cur))
    i: int = 0
    while i < len(parts):
        pt: str = parts[i]
        cp: int = find_sub(pt, ":")
        if cp > 0:
            mpn.append(strip_ws(pt[:cp]))
            mpa.append(strip_ws(pt[cp + 1:]))
        i += 1




def imp_src_ann_type(ann: str, cls_all: list[str], ctx: str) -> str:
    t: str = strip_ws(ann)
    if t == "int" or t == "bool" or t == "str" or t == "float":
        return t
    if t[0:5] == "list[" or t[0:5] == "dict[" or t[0:6] == "tuple[":
        return t
    i: int = 0
    while i < len(cls_all):
        if cls_all[i] == t:
            return t
        i += 1
    fail("implicit field " + ctx + " annotation not modeled: " + t)
    return ""


def imp_src_add(imp_names: list[str], imp_tys: list[str], imp_hint: list[int],
                imp_seq: list[int], nm: str, ty: str) -> None:
    i: int = 0
    while i < len(imp_names):
        if imp_names[i] == nm:
            if imp_tys[i] != ty:
                imp_hint[i] = 0
            return
        i += 1
    imp_names.append(nm)
    imp_tys.append(ty)
    imp_hint.append(1)
    imp_seq.append(len(imp_names) - 1)


def imp_src_scan_line(rest2: str, flds: list[str], ftys: list[str],
                      mths: list[str], cls_all: list[str],
                      imp_names: list[str], imp_tys: list[str],
                      imp_hint: list[int], imp_seq: list[int],
                      mpn: list[str], mpa: list[str]) -> None:
    if rest2[0:5] != "self.":
        return
    e: int = find_sub(rest2, "=")
    if e <= 0:
        return
    if e + 1 < len(rest2) and rest2[e + 1] == "=":
        return
    raw: str = strip_ws(rest2[0:e])
    cp: int = find_sub(raw, ":")
    lhs: str = raw
    annt: str = ""
    if cp >= 0:
        lhs = strip_ws(raw[:cp])
        annt = strip_ws(raw[cp + 1:])
    if len(lhs) < 6:
        return
    last: str = lhs[len(lhs) - 1]
    if last == "+" or last == "-" or last == "*" or last == "/" or last == "%":
        return
    if last == "&" or last == "|" or last == "^" or last == "<":
        return
    if lhs[0:5] != "self.":
        return
    nm: str = strip_ws(lhs[5:])
    if len(nm) == 0:
        return
    i: int = 0
    while i < len(nm):
        c: str = nm[i]
        if not ((c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or
                (c >= "0" and c <= "9") or c == "_"):
            return
        i += 1
    i = 0
    while i < len(flds):
        if flds[i] == nm:
            return
        i += 1
    i = 0
    while i < len(mths):
        if mths[i] == nm:
            return
        i += 1
    rhs: str = strip_ws(rest2[e + 1:])
    ctx: str = "implicit field ." + nm
    ty: str = ""
    if len(annt) > 0:
        ty = imp_src_ann_type(annt, cls_all, ctx)
    else:
        ty = imp_src_type(rhs, cls_all, flds, ftys, imp_names, imp_tys,
                          mpn, mpa, ctx)
    imp_src_add(imp_names, imp_tys, imp_hint, imp_seq, nm, ty)


def imp_src_external(lines: list[str], nm: str) -> int:
    pat: str = "." + nm
    i: int = 0
    while i < len(lines):
        ln: str = lines[i]
        p: int = find_sub(ln, pat)
        while p >= 0:
            q: int = p + len(pat)
            while q < len(ln) and (ln[q] == " " or ln[q] == "\t"):
                q += 1
            if q < len(ln) and ln[q] == "=":
                eq2: int = 0
                if q + 1 < len(ln) and ln[q + 1] == "=":
                    eq2 = 1
                if eq2 == 0:
                    is_self: int = 0
                    if p >= 4 and ln[p - 4:p] == "self":
                        is_self = 1
                    if is_self == 0:
                        return 1
            p = find_sub_from(ln, pat, p + 1)
        i += 1
    return 0


def imp_src_sort(ns: list[str]) -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(ns):
        j: int = 0
        while j < len(out) and out[j] < ns[i]:
            j += 1
        out.append("")
        k: int = len(out) - 1
        while k > j:
            out[k] = out[k - 1]
            k -= 1
        out[j] = ns[i]
        i += 1
    return out


def imp_src_finish(lines: list[str], flds: list[str], ftys: list[str],
                   mths: list[str], imp_names: list[str], imp_tys: list[str],
                   imp_hint: list[int], imp_seq: list[int]) -> None:
    if len(imp_names) == 0:
        return
    # 显式字段/后置方法优先（stage0 方法表在方法体检查前登记完）。
    keep: list[int] = []
    i: int = 0
    while i < len(imp_names):
        ok: int = 1
        j: int = 0
        while j < len(flds):
            if flds[j] == imp_names[i]:
                ok = 0
            j += 1
        j = 0
        while j < len(mths):
            if mths[j] == imp_names[i]:
                ok = 0
            j += 1
        if imp_src_external(lines, imp_names[i]) == 1:
            imp_hint[i] = 0
        if imp_tys[i] == "float":
            imp_hint[i] = 0
        if ok == 1:
            keep.append(i)
        i += 1
    hn: list[str] = []
    i = 0
    while i < len(keep):
        k: int = keep[i]
        if imp_hint[k] == 1:
            hn.append(imp_names[k])
        i += 1
    hn = imp_src_sort(hn)
    i = 0
    while i < len(hn):
        k2: int = 0
        while k2 < len(imp_names):
            if imp_names[k2] == hn[i]:
                flds.append(imp_names[k2])
                ftys.append(imp_tys[k2])
            k2 += 1
        i += 1
    i = 0
    while i < len(keep):
        k3: int = keep[i]
        if imp_hint[k3] == 0:
            flds.append(imp_names[k3])
            ftys.append(imp_tys[k3])
        i += 1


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
    # 类体：字段名（声明序）与方法名（声明序）。IR dump 只有类名/字段数/

    # vtable，named 表需要源代码里的名字，所以这里补一份。

    cnames: list[str] = []
    cfields: list[list[str]] = []
    cmethods: list[list[str]] = []
    cfieldtys: list[list[str]] = []
    cls_all: list[str] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        if len(ln) > 6 and ln[0:6] == "class " and (len(ln) == 6 or ln[6:7] != " "):
            hdr0: str = ln[6:]
            p0: int = find_sub(hdr0, "(")
            if p0 < 0:
                p0 = len(hdr0)
            nm0: str = strip_ws(hdr0[:p0])
            cn0: int = find_sub(nm0, ":")
            if cn0 >= 0:
                nm0 = strip_ws(nm0[:cn0])
            cls_all.append(nm0)
        i += 1
    i = 0
    i = 0
    while i < len(lines):
        ln = lines[i]
        if len(ln) > 6 and ln[0:6] == "class " and (len(ln) == 6 or ln[6:7] != " "):
            hdr: str = ln[6:]
            p2: int = find_sub(hdr, "(")
            if p2 < 0:
                p2 = len(hdr)
            cname: str = strip_ws(hdr[:p2])
            cn: int = find_sub(cname, ":")
            if cn >= 0:
                cname = strip_ws(cname[:cn])
            flds: list[str] = []
            ftys: list[str] = []
            mths: list[str] = []
            imp_names: list[str] = []
            imp_tys: list[str] = []
            imp_hint: list[int] = []
            imp_seq: list[int] = []
            mpn: list[str] = []
            mpa: list[str] = []
            body_ind: int = -1
            j: int = i + 1
            while j < len(lines):
                l2: str = lines[j]
                ind: int = 0
                while ind < len(l2) and (l2[ind] == " " or l2[ind] == "\t"):
                    ind += 1
                if ind >= len(l2):
                    j += 1
                    continue
                if l2[ind] == "#":
                    j += 1
                    continue
                if ind == 0:
                    break
                if body_ind < 0:
                    body_ind = ind
                if ind < body_ind:
                    break
                if ind > body_ind:
                    imp_src_scan_line(l2[ind:], flds, ftys, mths, cls_all,
                                      imp_names, imp_tys, imp_hint, imp_seq,
                                      mpn, mpa)
                    j += 1
                    continue
                rest2: str = l2[ind:]
                if rest2[0:4] == "def ":
                    p3: int = find_sub(rest2, "(")
                    if p3 < 0:
                        fail("bad method line: " + l2)
                    if find_sub(rest2, "=") >= 0 or find_sub(rest2, "*") >= 0:
                        fail("class method signature not modeled (defaults/*args): " + l2)
                    mths.append(strip_ws(rest2[4:p3]))
                    mpn = []
                    mpa = []
                    imp_src_params(rest2, mpn, mpa)
                elif rest2[0:4] == "pass":
                    pass
                else:
                    if find_sub(rest2, "=") >= 0:
                        fail("class field default not supported: " + l2)
                    cp: int = find_sub(rest2, ":")
                    if cp <= 0:
                        fail("unsupported class body line: " + l2)
                    flds.append(strip_ws(rest2[:cp]))
                    ftys.append(strip_ws(rest2[cp + 1:]))
                j += 1
            imp_src_finish(lines, flds, ftys, mths, imp_names, imp_tys,
                           imp_hint, imp_seq)
            cnames.append(cname)
            cfields.append(flds)
            cmethods.append(mths)
            cfieldtys.append(ftys)
            i = j
            continue
        i += 1
    return Src(names, nums, cnames, cfields, cmethods, cfieldtys)
def find_sub_from(s: str, sub: str, start: int) -> int:
    n: int = len(sub)
    i: int = start
    while i + n <= len(s):
        if s[i:i + n] == sub:
            return i
        i += 1
    return -1


def parse_string_line(s: str) -> list[str]:
    h: int = find_sub(s, "#")
    if h < 0:
        fail("bad string line: " + s)
    q1: int = find_sub(s, "\"")
    if q1 < 0:
        fail("bad string line: " + s)
    # 字面量内容的转义引号 \" 不算结束；从 q1 向后再扫，跳过转义对。
    j: int = q1 + 1
    q2: int = -1
    while j < len(s):
        if s[j] == chr(92):
            j += 2
            continue
        if s[j] == "\"":
            q2 = j
            break
        j += 1
    if q2 < 0:
        fail("bad string line: " + s)
    text: str = decode_ir_escapes(s[q1 + 1:q2])
    # (pub N) 必须在字符串字面量之后找，否则内容里的 ')' 会截错（例如 "x (y)"）。
    pp: int = find_sub_from(s, "(pub ", q2 + 1)
    if pp < 0:
        fail("bad pub: " + s)
    pe: int = find_sub_from(s, ")", pp + 5)
    if pe < 0:
        fail("bad pub: " + s)
    pub: int = int(s[pp + 5:pe])
    return [text, str(pub)]


def decode_ir_escapes(raw: str) -> str:
    # IR dump 的 Constant::quote 只转义 \" \\ \n \t \r，其余字节（含 UTF-8）
    # 原样写出。
    out: str = ""
    i: int = 0
    while i < len(raw):
        c: str = raw[i]
        if c == chr(92) and i + 1 < len(raw):
            nx: str = raw[i + 1]
            if nx == chr(92):
                out += chr(92)
            elif nx == chr(34):
                out += chr(34)
            elif nx == "n":
                out += chr(10)
            elif nx == "t":
                out += chr(9)
            elif nx == "r":
                out += chr(13)
            else:
                fail("unsupported escape in IR string literal")
            i += 2
        else:
            out += c
            i += 1
    return out


def parse_params(txt: str) -> list[Param]:
    res: list[Param] = []
    cur: str = ""
    parts: list[str] = []
    i: int = 0
    depth: int = 0
    while i < len(txt):
        c: str = txt[i]
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
        if c == "," and depth == 0:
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
# G9：u64 比较走无符号条件码（stage0 TyKind::U64 的 gen_cmp）。
CMP_SETCC_U: list[str] = ["setb", "setbe", "seta", "setae", "sete", "setne"]
CMP_JCC_U: list[str] = ["jb", "jbe", "ja", "jae", "je", "jne"]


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
    # index.set 的文本是 "index.set %a[%b] = %c"：没有 "%dst ="，不能走通用
    # 赋值解析（"=" 在末尾）。
    if s[0:10] == "index.set ":
        r2: str = s[10:]
        lb: int = find_sub(r2, "[")
        rb: int = find_sub(r2, "]")
        if lb < 0 or rb < 0:
            fail("bad index.set: " + raw)
        val: int = -1
        eq2: int = find_sub(r2, " = ")
        if eq2 >= 0:
            val = parse_vreg(r2[eq2 + 3:])
        uses2: list[int] = []
        uses2.append(parse_vreg(r2[:lb]))
        uses2.append(parse_vreg(r2[lb + 1:rb]))
        uses2.append(val)
        return Inst(s, "index.set", -1, uses2, -1, -1, 0, -1, -1, "", -1, typ, line)
    if s[0:10] == "field.set ":
        # 'field.set %base+off = %v'：'=' 在中间，不能走通用 dst 解析。
        f2: str = s[10:]
        eqf: int = find_sub(f2, " = ")
        if eqf < 0:
            fail("bad field.set: " + raw)
        lhs: str = f2[:eqf]
        plf: int = find_sub(lhs, "+")
        if plf < 0:
            fail("bad field.set: " + raw)
        usesf: list[int] = []
        usesf.append(parse_vreg(lhs[:plf]))
        usesf.append(parse_vreg(f2[eqf + 3:]))
        return Inst(s, "field.set", -1, usesf, -1, -1, int(lhs[plf + 1:]), -1, -1,
                    "", -1, typ, line)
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
    elif op == "const.float":
        ival = f64_bits(toks[1])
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
    elif op == "slot.addr":
        # '%N = slot.addr sK'（str 迭代游标槽取地址，R38 heapval）
        sidx = int(toks[1][1:])
    elif op == "convert":
        uses.append(parse_vreg(toks[1]))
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
    elif op[0:8] == "list.new" or op[0:9] == "tuple.new":
        # "%N = list.new{%a, %b, ...}" / "tuple.new{...}"（空表 "{}"）。
        if op[0:9] == "tuple.new":
            op = "tuple.new"
        else:
            op = "list.new"
        r3: str = rest
        lb2: int = find_sub(r3, "{")
        rb2: int = find_sub(r3, "}")
        if lb2 < 0 or rb2 < 0:
            fail("bad list.new: " + raw)
        inner: str = r3[lb2 + 1:rb2]
        inner = strip_ws(inner)
        if inner != "":
            parts: list[str] = inner.split(",")
            for p in parts:
                uses.append(parse_vreg(strip_ws(p)))
    elif op == "index.get" or op == "index.get.unchecked":
        # "%N = index.get[.unchecked] %base[%idx]"
        t3: str = toks[1]
        lb3: int = find_sub(t3, "[")
        rb3: int = find_sub(t3, "]")
        if lb3 < 0 or rb3 < 0:
            fail("bad index.get: " + raw)
        uses.append(parse_vreg(t3[:lb3]))
        uses.append(parse_vreg(t3[lb3 + 1:rb3]))
    elif op == "len":
        uses.append(parse_vreg(toks[1]))
    elif bin_kind(op) >= 0:
        ival = bin_kind(op)
        uses.append(parse_vreg(strip_comma(toks[1])))
        uses.append(parse_vreg(toks[2]))
    elif un_kind(op) >= 0:
        ival = un_kind(op)
        uses.append(parse_vreg(toks[1]))
    elif op == "class.addr" or op == "obj.new":
        ival = int(toks[1][1:])
    elif op == "field.get":
        # '%N = field.get %base+off'
        t4: str = toks[1]
        pl: int = find_sub(t4, "+")
        if pl < 0:
            fail("bad field.get: " + raw)
        uses.append(parse_vreg(t4[:pl]))
        ival = int(t4[pl + 1:])
    elif op == "field.set":
        # 'field.set %base+off = %v'
        t5: str = toks[1]
        pl2: int = find_sub(t5, "+")
        if pl2 < 0:
            fail("bad field.set: " + raw)
        uses.append(parse_vreg(t5[:pl2]))
        ival = int(t5[pl2 + 1:])
        uses.append(parse_vreg(toks[3]))
    elif op == "vcall":
        # '%d = vcall %self[slot](%self, %a...)'
        t6: str = rest[len(op):]
        t6 = strip_ws(t6)
        lb6: int = find_sub(t6, "[")
        rb6: int = find_sub(t6, "]")
        if lb6 < 0 or rb6 < 0:
            fail("bad vcall: " + raw)
        ival = int(t6[lb6 + 1:rb6])
        q6: int = find_sub(t6, "(")
        if q6 < 0:
            fail("bad vcall: " + raw)
        argtxt6: str = t6[q6 + 1:]
        i6: int = find_sub(argtxt6, ")")
        if i6 >= 0:
            argtxt6 = argtxt6[:i6]
        uses = parse_call_args(argtxt6)
    elif op == "eh.begin" or op == "eh.end" or op == "eh.landing.pad":
        # G15 零开销异常三个标记指令：无操作数；标签/调用在 gen_inst 发。
        pass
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
    text: str = read_ir_text(path)
    lines: list[str] = text.split("\n")
    globals_: list[str] = []
    strings: list[str] = []
    pubs: list[int] = []
    funcs: list[Func] = []
    cls_names: list[str] = []
    cls_nfields: list[int] = []
    cls_vtables: list[list[int]] = []
    i: int = 0
    while i < len(lines):
        ln: str = lines[i]
        if ln == "" or ln[0] == ";":
            i += 1
            continue
        if len(ln) > 6 and ln[0:6] == "class ":
            # 'class c0 A (1 fields, vtable: f1 f2)'（空 vtable 时 'vtable:)'）
            rest: str = ln[6:]
            sp: int = find_sub(rest, " ")
            if sp < 0:
                fail("bad class line: " + ln)
            r2: str = rest[sp + 1:]
            p: int = find_sub(r2, " (")
            if p < 0:
                fail("bad class line: " + ln)
            cname: str = r2[:p]
            tail: str = r2[p + 2:]
            fsp: int = find_sub(tail, " fields, vtable:")
            if fsp < 0:
                fail("bad class line: " + ln)
            nfields: int = int(tail[:fsp])
            vtt: str = tail[fsp + 16:]
            if len(vtt) > 0 and vtt[len(vtt) - 1] == ")":
                vtt = vtt[:len(vtt) - 1]
            vtabs: list[int] = []
            toks: list[str] = split_ws(vtt)
            k: int = 0
            while k < len(toks):
                if toks[k] == "":
                    k += 1
                    continue
                vtabs.append(int(toks[k][1:]))
                k += 1
            cls_names.append(cname)
            cls_nfields.append(nfields)
            cls_vtables.append(vtabs)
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
                # 类型里可能含空格（tuple[int, int] / func(...) -> int）：
                # 按 "s<digits>=" 的声明边界切，不按空白切。
                si: int = 0
                sn: int = len(rest3)
                while si < sn:
                    while si < sn and rest3[si] == " ":
                        si += 1
                    if si >= sn:
                        break
                    if rest3[si] != "s":
                        fail("bad slot decl at: " + rest3[si:])
                    sj: int = si + 1
                    while sj < sn and rest3[sj] >= "0" and rest3[sj] <= "9":
                        sj += 1
                    if sj >= sn or rest3[sj] != "=":
                        fail("bad slot decl: " + rest3[si:])
                    ss: int = int(rest3[si + 1:sj])
                    if len(slot_ty) != ss:
                        fail("non-contiguous slot decl: " + rest3[si:sj])
                    sj += 1
                    depth: int = 0
                    sk: int = sj
                    while sk < sn:
                        ch: int = ord(rest3[sk])
                        if rest3[sk] == "[":
                            depth += 1
                        elif rest3[sk] == "]":
                            depth -= 1
                        if depth == 0 and rest3[sk] == " ":
                            # 下一个 "s<digits>=" 是下一条声明
                            sm: int = sk + 1
                            if sm < sn and rest3[sm] == "s":
                                se: int = sm + 1
                                while se < sn and rest3[se] >= "0" and rest3[se] <= "9":
                                    se += 1
                                if se < sn and rest3[se] == "=":
                                    break
                        sk += 1
                    slot_ty.append(rest3[sj:sk])
                    si = sk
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
    m: Module = Module(globals_, strings, pubs, funcs)
    m.cls_names = cls_names
    m.cls_nfields = cls_nfields
    m.cls_vtables = cls_vtables
    return m


# ── 分析 ─────────────────────────────────────────────────────
# libstdc++ std::sort 的精确复刻（ranges 的排序用；相等键的相对顺序由
# introsort 的划分决定，逐字节契约要求一致，不能用稳定插入排序）。
SORT_THRESHOLD: int = 16


def srt_cmp(s: list[int], e: list[int], a: int, b: int) -> int:
    if s[a] != s[b]:
        if s[a] < s[b]:
            return 1
        return 0
    if e[a] < e[b]:
        return 1
    return 0


def srt_swap(idx: list[int], i: int, j: int) -> None:
    t: int = idx[i]
    idx[i] = idx[j]
    idx[j] = t


def srt_unguarded_linear_insert(idx: list[int], s: list[int], e: list[int], last: int) -> None:
    value: int = idx[last]
    nxt: int = last - 1
    while srt_cmp(s, e, value, idx[nxt]) == 1:
        idx[last] = idx[nxt]
        last = nxt
        nxt -= 1
    idx[last] = value


def srt_insertion_sort(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> None:
    if first == last:
        return
    i: int = first + 1
    while i != last:
        if srt_cmp(s, e, idx[i], idx[first]) == 1:
            value: int = idx[i]
            j: int = i
            while j > first:
                idx[j] = idx[j - 1]
                j -= 1
            idx[first] = value
        else:
            srt_unguarded_linear_insert(idx, s, e, i)
        i += 1


def srt_unguarded_insertion_sort(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> None:
    i: int = first
    while i != last:
        srt_unguarded_linear_insert(idx, s, e, i)
        i += 1


def srt_final_insertion_sort(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> None:
    if last - first > SORT_THRESHOLD:
        srt_insertion_sort(idx, s, e, first, first + SORT_THRESHOLD)
        srt_unguarded_insertion_sort(idx, s, e, first + SORT_THRESHOLD, last)
    else:
        srt_insertion_sort(idx, s, e, first, last)


def srt_move_median_to_first(idx: list[int], s: list[int], e: list[int], result: int, a: int, b: int, c: int) -> None:
    if srt_cmp(s, e, idx[a], idx[b]) == 1:
        if srt_cmp(s, e, idx[b], idx[c]) == 1:
            srt_swap(idx, result, b)
        elif srt_cmp(s, e, idx[a], idx[c]) == 1:
            srt_swap(idx, result, c)
        else:
            srt_swap(idx, result, a)
    elif srt_cmp(s, e, idx[a], idx[c]) == 1:
        srt_swap(idx, result, a)
    elif srt_cmp(s, e, idx[b], idx[c]) == 1:
        srt_swap(idx, result, c)
    else:
        srt_swap(idx, result, b)


def srt_unguarded_partition(idx: list[int], s: list[int], e: list[int], first: int, last: int, pivot: int) -> int:
    while 1 == 1:
        while srt_cmp(s, e, idx[first], idx[pivot]) == 1:
            first += 1
        last -= 1
        while srt_cmp(s, e, idx[pivot], idx[last]) == 1:
            last -= 1
        if not (first < last):
            return first
        srt_swap(idx, first, last)
        first += 1
    return first


def srt_unguarded_partition_pivot(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> int:
    mid: int = first + (last - first) // 2
    srt_move_median_to_first(idx, s, e, first, first + 1, mid, last - 1)
    return srt_unguarded_partition(idx, s, e, first + 1, last, first)


# libstdc++ __introsort_loop 的深度预算耗尽时不是报错，而是回落
# __partial_sort（= __make_heap + __sort_heap）。L0 lexer 的 vreg 活区间
# （实测 n=349；大量 (0,total+1) 与近有序 start 混排）就会触发该回落，
# 所以必须逐条复刻 heap 序列，否则无法复现 stage0 的槽位号（逐字节契约）。
def srt_push_heap(idx: list[int], s: list[int], e: list[int], first: int, hole: int,
                  top: int, value: int) -> None:
    parent: int = (hole - 1) // 2
    while hole > top and srt_cmp(s, e, idx[first + parent], value) == 1:
        idx[first + hole] = idx[first + parent]
        hole = parent
        parent = (hole - 1) // 2
    idx[first + hole] = value


def srt_adjust_heap(idx: list[int], s: list[int], e: list[int], first: int, hole: int,
                    ln: int, value: int) -> None:
    top: int = hole
    second: int = hole
    while second < (ln - 1) // 2:
        second = 2 * (second + 1)
        if srt_cmp(s, e, idx[first + second], idx[first + second - 1]) == 1:
            second -= 1
        idx[first + hole] = idx[first + second]
        hole = second
    if ln % 2 == 0 and second == (ln - 2) // 2:
        second = 2 * (second + 1)
        idx[first + hole] = idx[first + second - 1]
        hole = second - 1
    srt_push_heap(idx, s, e, first, hole, top, value)


def srt_make_heap(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> None:
    ln: int = last - first
    if ln < 2:
        return
    parent: int = (ln - 2) // 2
    while 1 == 1:
        value: int = idx[first + parent]
        srt_adjust_heap(idx, s, e, first, parent, ln, value)
        if parent == 0:
            return
        parent -= 1


def srt_pop_heap(idx: list[int], s: list[int], e: list[int], first: int, last: int,
                 result: int) -> None:
    value: int = idx[result]
    idx[result] = idx[first]
    srt_adjust_heap(idx, s, e, first, 0, last - first, value)


def srt_sort_heap(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> None:
    while last - first > 1:
        last -= 1
        srt_pop_heap(idx, s, e, first, last, last)


def srt_partial_sort(idx: list[int], s: list[int], e: list[int], first: int, middle: int,
                     last: int) -> None:
    srt_make_heap(idx, s, e, first, middle)
    i: int = middle
    while i < last:
        if srt_cmp(s, e, idx[i], idx[first]) == 1:
            srt_pop_heap(idx, s, e, first, middle, i)
        i += 1
    srt_sort_heap(idx, s, e, first, middle)


def srt_introsort_loop(idx: list[int], s: list[int], e: list[int], first: int, last: int, depth: int) -> None:
    while last - first > SORT_THRESHOLD:
        if depth == 0:
            srt_partial_sort(idx, s, e, first, last, last)
            return
        depth -= 1
        cut: int = srt_unguarded_partition_pivot(idx, s, e, first, last)
        srt_introsort_loop(idx, s, e, cut, last, depth)
        last = cut


def std_sort_ranges(idx: list[int], s: list[int], e: list[int]) -> None:
    n: int = len(idx)
    if n < 2:
        return
    lg: int = 0
    x: int = n
    while x > 1:
        lg += 1
        x = x >> 1
    srt_introsort_loop(idx, s, e, 0, n, 2 * lg)
    srt_final_insertion_sort(idx, s, e, 0, n)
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


def analyze_func(m: Module, f: Func) -> None:
    nv: int = 0
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.dst > nv - 1:
                nv = ins.dst + 1
            for u in ins.uses:
                if u > nv - 1:
                    nv = u + 1
    f.nv = nv
    # R37 G12：const.str vreg 表（backend/regalloc.cpp vreg_const_str_ 的 -O0 子集）
    ctxt: list[str] = []
    clen: list[int] = []
    i0: int = 0
    while i0 < nv:
        ctxt.append("")
        clen.append(-1)
        i0 += 1
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "const.str" and ins.dst >= 0 and ins.dst < nv:
                lit: str = m.strings[ins.sidx]
                ctxt[ins.dst] = lit
                clen[ins.dst] = len(u_utf8(lit))
    f.cstr_txt = ctxt
    f.cstr_len = clen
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
    # RcMark 水位 vreg（dst 是 call.rt pa_rc_mark）独占全函数区间：backend
    # regalloc.cpp 的 collect_rc_marks + assign_vreg_slots 同口径。
    rc_marks: list[int] = zero_list(nv)
    for bb in f.blocks:
        for ins0 in bb.insts:
            if ins0.op == "call.rt" and ins0.rt == "pa_rc_mark" and ins0.dst >= 0 and ins0.dst < nv:
                rc_marks[ins0.dst] = 1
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
        if rc_marks[v] == 1:
            rs_v.append(v)
            rs_s.append(0)
            rs_e.append(total_pos + 1)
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
    # 按 (start, end) 排序 —— 必须复刻 libstdc++ std::sort（相等键顺序影响
    # 槽位号，逐字节契约绑定）。
    order: list[int] = []
    i2: int = 0
    while i2 < len(rs_v):
        order.append(i2)
        i2 += 1
    std_sort_ranges(order, rs_s, rs_e)
    rs_v2: list[int] = []
    rs_s2: list[int] = []
    rs_e2: list[int] = []
    i2 = 0
    while i2 < len(order):
        k2: int = order[i2]
        rs_v2.append(rs_v[k2])
        rs_s2.append(rs_s[k2])
        rs_e2.append(rs_e[k2])
        i2 += 1
    rs_v = rs_v2
    rs_s = rs_s2
    rs_e = rs_e2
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
    # 取过地址的槽不参与命名槽提升（stage0 assign_slot_regs：SlotAddr 的槽
    # score 不计 —— 寄存器副本不会跟着地址写更新）。str 迭代游标槽即此类。
    addr_taken: list[int] = zero_list(f.n_named)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "slot.addr" and ins.sidx >= 0 and ins.sidx < f.n_named:
                addr_taken[ins.sidx] = 1
    score: list[int] = zero_list(f.n_named)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "load.slot" or ins.op == "store.slot":
                if ins.sidx >= 0 and ins.sidx < f.n_named:
                    if addr_taken[ins.sidx] == 0:
                        score[ins.sidx] += 1
    hot_s: list[int] = []
    hot_n: list[int] = []
    i = 0
    while i < f.n_named:
        if score[i] > 0:
            t: str = f.slot_ty[i]
            # stage0（PYADAMAS_NO_RA=1 的按频次分配）：非堆、非浮点的标量槽
            # 全部进候选（int/bool/u64/i64/...）。
            if ty_is_heap(t) == 0 and is_fp_ty(t) == 0 and t != "":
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
    # ── 帧记录推导（backend/block.cpp build_frame_scan_info + owned/scan）──
    # IR dump 只有槽/vreg 的静态类型，没有 slot_owned/slot_unknown/scan_mask。
    # 推导口径（与 stage0 -O0 lowering 的可见子集一致）：
    #   * 堆槽（str/list/...）：非形参且在函数内被 store → owned（异常展开按
    #     地址 dec）；形参默认借用（除非被 store，此时 owned）。
    #   * unknown 槽：被 store → owned+owned_unknown；否则进 scan 清单。
    #   * vreg 临时区：类型可能是堆指针的 vreg（unknown/BoundMethod/StructPtr）
    #     所在槽需要保守扫描；收窄不到一半才发位图。
    param_slot: list[int] = zero_list(f.n_named)
    for pp in f.params:
        if pp.slot >= 0 and pp.slot < f.n_named:
            param_slot[pp.slot] = 1
    has_store: list[int] = zero_list(f.n_named)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "store.slot" and ins.sidx >= 0 and ins.sidx < f.n_named:
                has_store[ins.sidx] = 1
    # borrow 槽（stage0 lower new_borrow_slot：BoolOp 的判真/结果槽）也是「堆类型 +
    # 有 store」，但**不是 owned**：IR 里唯一可观测差别是 owned 堆槽在每个出口都有
    # 释放序列 `%v = load.slot sN` 紧跟 `_ = call.rt pa_rc_dec(%v)`，borrow 槽没有。
    released: list[int] = zero_list(f.n_named)
    for bb in f.blocks:
        insl: list[Inst] = bb.insts
        jr: int = 0
        while jr + 1 < len(insl):
            a0: Inst = insl[jr]
            a1: Inst = insl[jr + 1]
            if a0.op == "load.slot" and a1.op == "call.rt" and a1.rt == "pa_rc_dec":
                if a0.sidx >= 0 and a0.sidx < f.n_named and len(a1.uses) > 0:
                    if a1.uses[0] == a0.dst:
                        released[a0.sidx] = 1
            jr += 1
    owned: list[int] = []
    owned_unknown: list[int] = []
    scan: list[int] = []
    s: int = 0
    while s < f.n_named:
        t: str = f.slot_ty[s]
        cls: int = ty_class(t)
        if cls < 0:
            fail("unknown slot type in frame-record derivation: " + t)
        if cls == 1:
            if (f.slot_reg[s] == "" and (param_slot[s] == 0 or has_store[s] == 1)
                    and released[s] == 1):
                owned.append(s)
                owned_unknown.append(0)
        elif cls == 2:
            if f.slot_reg[s] != "":
                pass
            elif has_store[s] == 1:
                owned.append(s)
                owned_unknown.append(1)
            else:
                scan.append(s)
        s += 1
    nwords: int = f.n_vreg_slots
    scan_words: int = 0
    scan_mask: list[int] = []
    if nwords > 0:
        mask: list[int] = zero_list((nwords + 63) // 64)
        nbits: int = 0
        v: int = 0
        while v < f.nv:
            if ty_maybe_pointer(f.vtypes[v]) == 1:
                slot: int = f.vreg_slot[v]
                if slot >= 0 and slot < nwords:
                    idx: int = slot >> 6
                    bit: int = 1 << (slot & 63)
                    if (mask[idx] & bit) == 0:
                        mask[idx] = mask[idx] | bit
                        nbits += 1
            v += 1
        if nbits > 0:
            scan_words = nwords
            if nbits * 2 <= nwords:
                scan_mask = mask
    f.owned = owned
    f.owned_unknown = owned_unknown
    f.scan = scan
    f.scan_words = scan_words
    f.scan_mask = scan_mask
    rec_entries: int = len(owned) + len(scan)
    rec_words: int = 0
    if rec_entries != 0 or scan_words != 0:
        rec_words = 6 + rec_entries
    f.rec_entries = rec_entries
    f.rec_words = rec_words
    total: int = f.n_named + f.n_vreg_slots + rec_words
    fixed: int = 8 * f.n_saved + out_bytes
    p: int = 8 * total
    while ((fixed + p) & 15) != 8:
        p += 8
    f.locals = p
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
    nm: str = m.globals[idx]
    # 类 ctor 包装的隐藏全局按 module_class_new_symbol 命名为 $n$<class>。
    if len(nm) > 15 and nm[0:15] == "__pyadamas$new$":
        return ENTRY_SYM + "$n$" + nm[15:]
    return ENTRY_SYM + "$g$" + nm


def is_fp_ty(t: str) -> int:
    if t == "float":
        return 1
    return 0


def f64_bits(txt: str) -> int:
    # IR 的 const.float 文本是 stage0 to_chars 的最短往返十进制；这里还原
    # IEEE-754 位模式（-O0 用 movabsq 立即数装 xmm）。子正规/Inf/NaN 常量
    # 本子集 fail-closed。
    v: float = float(txt)
    sign: int = 0
    x: float = v
    if x < 0.0:
        sign = 1
        x = 0.0 - x
    if x == 0.0:
        if v < 0.0 or 1.0 / v < 0.0:
            sign = 1
        hi0: int = sign << 31
        return hi0 * 4294967296
    e: int = 0
    while x >= 2.0:
        x = x / 2.0
        e += 1
    while x < 1.0:
        x = x * 2.0
        e -= 1
    expf: int = e + 1023
    if expf <= 0:
        # 子正规数：尾数 = value * 2^1074（52 位以内整数），指数位为 0。
        # 归一化循环已把 x 推到 [1,2)，value = x * 2^e，故 x*2^(e+1074) 即尾数。
        km: int = e + 1074
        r: float = x
        while km > 0:
            r = r * 2.0
            km -= 1
        mant_s: int = int(r)
        hi_s: int = (sign << 31) | (mant_s >> 32)
        lo_s: int = mant_s & 4294967295
        return hi_s * 4294967296 + lo_s
    if expf >= 2047:
        fail("float inf/nan constant unsupported: " + txt)
    mant: int = int((x - 1.0) * 4503599627370496.0)
    hi: int = (sign << 31) | (expf << 20) | (mant >> 32)
    lo: int = mant & 4294967295
    return hi * 4294967296 + lo


def move_fp(st: EmitState, dst: str, src: str) -> None:
    # backend/impl.cpp move_fp：mem→mem 必须经 %xmm0；xmm↔xmm 用 movapd。
    if dst == src:
        return
    dre: int = len(dst) > 4 and dst[0:4] == "%xmm"
    sre: int = len(src) > 4 and src[0:4] == "%xmm"
    if dre == 0 and sre == 0:
        emit2(st, "movsd", src, "%xmm0")
        emit2(st, "movsd", "%xmm0", dst)
        return
    if dre == 1 and sre == 1:
        emit2(st, "movapd", src, dst)
    else:
        emit2(st, "movsd", src, dst)


def classify_args(types: list[str]) -> list[list[int]]:
    # SysV：整型/浮点各自计数（kMaxIntArgs=6 / kMaxFpArgs=8），其余走栈。
    # 返回 [is_fp, reg, stack_off]（stack_off=-1 表示走寄存器）。
    res: list[list[int]] = []
    gi: int = 0
    fi: int = 0
    sp: int = 0
    i: int = 0
    while i < len(types):
        fp: int = is_fp_ty(types[i])
        if fp == 1 and fi < 8:
            res.append([1, fi, -1])
            fi += 1
        elif fp == 0 and gi < 6:
            res.append([0, gi, -1])
            gi += 1
        else:
            res.append([fp, -1, sp * 8])
            sp += 1
        i += 1
    return res


def is_str_ty(f: Func, v: int) -> int:
    t: str = f.vtypes[v]
    if t == "str" or t == "bytes":
        return 1
    return 0


# G15：异常值在 IR 里是堆类型（类型名 = 异常类名；except 绑定槽是 Exception）。
EXC_TYPE_NAMES: list[str] = ["Exception", "ValueError", "TypeError", "KeyError",
                             "IndexError", "RuntimeError", "ZeroDivisionError",
                             "StopIteration", "AttributeError", "NameError",
                             "AssertionError", "OverflowError", "LookupError",
                             "ArithmeticError", "NotImplementedError", "OSError",
                             "FileNotFoundError", "UnicodeError", "SystemExit",
                             "KeyboardInterrupt"]


def is_exc_ty(t: str) -> int:
    i: int = 0
    while i < len(EXC_TYPE_NAMES):
        if EXC_TYPE_NAMES[i] == t:
            return 1
        i += 1
    return 0


# ── 静态类型分类（帧记录/容器元素种类用；与 common/type.h 的 traits 对齐）──
def ty_strip_optional(t: str) -> str:
    bar: int = find_sub(t, " | None")
    if bar >= 0:
        return t[:bar]
    return t


def ty_split_top_l(inner: str) -> list[str]:
    out: list[str] = []
    cur: str = ""
    depth: int = 0
    i: int = 0
    while i < len(inner):
        c: str = inner[i]
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
        if c == "," and depth == 0:
            out.append(strip_ws(cur))
            cur = ""
        else:
            cur += c
        i += 1
    out.append(strip_ws(cur))
    return out


def tuple_owner_kind(ty: str) -> int:
    # lower 的 list_kind(tuple[...])：0 全非堆 / 1 全堆 / 2 混合(含 unknown) /
    # 3 空(未定) / 4 全 float。IR dump 不带 imm，asm 侧按类型重建。
    if ty == "tuple":
        return 3
    if len(ty) <= 7 or ty[0:6] != "tuple[" or ty[len(ty) - 1] != "]":
        fail("bad tuple type: " + ty)
    es: list[str] = ty_split_top_l(ty[6:len(ty) - 1])
    if len(es) == 1 and es[0] == "":
        return 3
    nh: int = 0
    nn: int = 0
    nf: int = 0
    i: int = 0
    while i < len(es):
        e: str = ty_strip_optional(es[i])
        if e == "" or e == "unknown":
            return 2
        if e == "float":
            nf += 1
        elif ty_is_heap(e) == 1:
            nh += 1
        else:
            nn += 1
        i += 1
    if nf == len(es):
        return 4
    if nh == len(es):
        return 1
    if nn == len(es):
        return 0
    return 2


def ty_is_heap(t: str) -> int:
    t2: str = ty_strip_optional(t)
    if t2 == "str" or t2 == "bytes" or t2 == "func" or t2 == "big" or t2 == "complex":
        return 1
    # R38 G8：file 是 RC 堆对象（runtime PYADAMAS_RC_OBJ_FILE）；槽释放/帧记录
    # 的 owned 推导与 str 同口径。R38 G15：异常对象（exc）同为 RC 堆对象。
    if t2 == "file" or is_exc_ty(t2) == 1:
        return 1
    if t2[0:5] == "type[":
        return 1
    if t2[0:5] == "func(":
        return 1
    if t2 == "list" or t2[0:5] == "list[":
        return 1
    if t2 == "tuple" or t2[0:6] == "tuple[":
        return 1
    if t2 == "dict" or t2[0:5] == "dict[":
        return 1
    if t2 == "set" or t2[0:4] == "set[":
        return 1
    if t2 == "range" or t2[0:6] == "range[":
        return 1
    if t2 == "generator" or t2[0:10] == "generator[":
        return 1
    if t2 == "coroutine" or t2[0:10] == "coroutine[":
        return 1
    if t2 == "future" or t2 == "task" or t2[0:5] == "chan[":
        return 1
    i: int = 0
    while i < len(CLASS_TYPE_NAMES):
        if t2 == CLASS_TYPE_NAMES[i]:
            return 1
        i += 1
    return 0


def ty_class(t: str) -> int:
    # 0 = 非堆标量；1 = 堆；2 = unknown；-1 = 无法分类（fail-closed）。
    if t == "" or t == "int" or t == "bool" or t == "float" or t == "None":
        return 0
    if t == "i8" or t == "i16" or t == "i32" or t == "u8" or t == "u16" or t == "u32" or t == "u64":
        return 0
    if t == "unknown":
        return 2
    if ty_is_heap(t) == 1:
        return 1
    return -1


def ty_maybe_pointer(t: str) -> int:
    # backend/block.cpp build_frame_scan_info 的 maybe_pointer：未知类型的机器
    # 表示可能是借来的堆指针，只有保守扫描能兜住。
    if t == "":
        return 0
    t2: str = ty_strip_optional(t)
    if t2 == "unknown":
        return 1
    if t2[0:4] == "ptr[" or t2 == "ptr":
        return 1
    if t2[0:7] == "method ":
        return 1
    return 0


def is_heap_truth_ty(t: str) -> int:
    # backend/call.cpp gen_branch 的堆真值分支（TyKind::Str/List/Tuple/Dict/Set
    # 按 +0 的 len 判真）。bytes/float 不在内：仍走指针/浮点路径。
    t2: str = ty_strip_optional(t)
    if t2 == "str":
        return 1
    if t2 == "list" or t2[0:5] == "list[":
        return 1
    if t2 == "tuple" or t2[0:6] == "tuple[":
        return 1
    if t2 == "dict" or t2[0:5] == "dict[":
        return 1
    if t2 == "set" or t2[0:4] == "set[":
        return 1
    return 0


def container_elem_kind(ty: str) -> int:
    # lower 的 list_kind：0 非堆 / 1 堆 / 2 mixed/unknown / 4 全 float。
    t: str = ty
    if t[0:5] == "list[":
        inner: str = t[5:len(t) - 1]
        if inner == "float":
            return 4
        if inner == "unknown":
            return 2
        if ty_is_heap(inner) == 1:
            return 1
        if ty_class(inner) == 0:
            return 0
        return 2
    if t == "list":
        return 2
    if t[0:5] == "dict[":
        return 2
    return 2


def rec_off(f: Func, i: int) -> str:
    words: int = f.rec_words
    return str(f.pad - 8 * (words - i)) + "(%rsp)"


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
def gen_const_float(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/ops.cpp gen_const_float：movabsq 位模式 → %rax → %xmm0 → 槽。
    emit1(st, "movabsq", "$" + hex64(ins.ival) + ", %rax")
    emit2(st, "movq", "%rax", "%xmm0")
    move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")


def gen_convert_f(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/ops_cmp.cpp gen_convert：按目标类型分派（-O0 口径）。
    from_ty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    d: str = dst_mop(f, st, ins.dst)
    if ins.typ == "float":
        if is_fp_ty(from_ty) == 1:
            move_fp(st, d, src_mop(f, st, ins.uses[0]))
            return
        sa: str = src_mop(f, st, ins.uses[0])
        if len(sa) > 0 and sa[0] == "$":
            emit2(st, "movq", sa, "%rax")
            sa = "%rax"
        emit2(st, "cvtsi2sdq", sa, "%xmm0")
        move_fp(st, d, "%xmm0")
        return
    if ins.typ == "u64" or ins.typ == "i64" or ins.typ == "i32" or ins.typ == "i8" or ins.typ == "i16":
        # G9：整型域 convert（u64 与 i64 同机器字直通）。
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
        emit2(st, "movq", "%rax", d)
        return
    if ins.typ == "int" or ins.typ == "bool":
        if is_fp_ty(from_ty) == 1:
            # float→int：cvttsd2siq 撞 INT64_MIN 哨兵才进慢路径（NaN/越界 raise）。
            sa2: str = src_mop(f, st, ins.uses[0])
            emit2(st, "cvttsd2siq", sa2, "%rax")
            ok: int = st.lc[0]
            st.lc[0] += 1
            nanp: int = st.lc[0]
            st.lc[0] += 1
            emit1(st, "movabsq", "$0x8000000000000000, %rcx")
            emit2(st, "cmpq", "%rcx", "%rax")
            emit1(st, "jne", ".Lf2iok_" + str(ok))
            move_fp(st, "%xmm0", sa2)
            emit1(st, "cvtsi2sdq", "%rcx, %xmm1")
            emit2(st, "ucomisd", "%xmm1", "%xmm0")
            emit1(st, "jp", ".Lf2inan_" + str(nanp))
            emit1(st, "je", ".Lf2iok_" + str(ok))
            emit(st, ".Lf2inan_" + str(nanp) + ":")
            emit1(st, "call", "pa_int_from_f64_check")
            emit(st, ".Lf2iok_" + str(ok) + ":")
            emit2(st, "movq", "%rax", d)
            return
        # 非浮点源（bool→int）：机器字直通。
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
        emit2(st, "movq", "%rax", d)
        return
    if ins.typ == "str":
        if is_fp_ty(from_ty) == 1:
            move_fp(st, "%xmm0", src_mop(f, st, ins.uses[0]))
            emit1(st, "call", "pa_str_from_f64")
            if d != "%rax":
                emit2(st, "movq", "%rax", d)
            return
        # R39：str(int/bool) 的朴素路径（语义正确）。stage0 -O0 还有 <10
        # 驻留表内联快路径（PYADAMAS_I2S_RANGE），本轮未复刻 → asm 非逐字节。
        # TODO(R40)：复刻 pa_char_tab 快路径做到 asm 逐字节。
        if from_ty == "bool":
            emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
            emit1(st, "call", "pa_str_from_bool")
            if d != "%rax":
                emit2(st, "movq", "%rax", d)
            return
        if from_ty == "int" or from_ty == "i32" or from_ty == "u64":
            emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
            emit1(st, "call", "pa_str_from_i64")
            if d != "%rax":
                emit2(st, "movq", "%rax", d)
            return
        fail("unsupported convert to str: " + ins.text)
    fail("unsupported convert target: " + ins.text)


def gen_un_fp(st: EmitState, f: Func, ins: Inst, sa: str, d: str) -> None:
    # backend/ops_cmp.cpp gen_un 的 float 路径。
    uop: int = ins.ival
    if uop == UN_NEG:
        move_fp(st, "%xmm0", sa)
        emit1(st, "movabsq", "$0x8000000000000000, %rax")
        emit2(st, "movq", "%rax", "%xmm1")
        emit2(st, "xorpd", "%xmm1", "%xmm0")
        move_fp(st, d, "%xmm0")
        return
    if uop == UN_NOT:
        # emit_truth(float)：NaN 视为真 → setne + setp。
        move_fp(st, "%xmm0", sa)
        emit1(st, "xorpd", "%xmm1, %xmm1")
        emit2(st, "ucomisd", "%xmm1", "%xmm0")
        emit1(st, "setne", "%al")
        emit1(st, "setp", "%cl")
        emit2(st, "orb", "%cl", "%al")
        emit2(st, "xorb", "$1", "%al")
        emit2(st, "movzbq", "%al", "%rax")
        emit2(st, "movq", "%rax", d)
        return
    fail("unsupported float unop: " + ins.text)


def gen_cmp_fp(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/ops_cmp.cpp gen_cmp_fp：ucomisd + setcc(+setnp 排除 NaN)。
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    d: str = dst_mop(f, st, ins.dst)
    move_fp(st, "%xmm0", sa)
    emit2(st, "ucomisd", sb, "%xmm0")
    kind: int = ins.ival
    if kind == 0:
        emit1(st, "setb", "%al")
        emit1(st, "setnp", "%cl")
        emit2(st, "andb", "%cl", "%al")
    elif kind == 1:
        emit1(st, "setbe", "%al")
        emit1(st, "setnp", "%cl")
        emit2(st, "andb", "%cl", "%al")
    elif kind == 2:
        emit1(st, "seta", "%al")
    elif kind == 3:
        emit1(st, "setae", "%al")
    elif kind == 4:
        emit1(st, "sete", "%al")
        emit1(st, "setnp", "%cl")
        emit2(st, "andb", "%cl", "%al")
    else:
        emit1(st, "setne", "%al")
        emit1(st, "setp", "%cl")
        emit2(st, "orb", "%cl", "%al")
    emit2(st, "movzbq", "%al", "%rax")
    emit2(st, "movq", "%rax", d)


def gen_cmp_branch_fp(st: EmitState, f: Func, ins: Inst, br: Inst) -> None:
    # backend/fuse.cpp gen_cmp_branch_fp（-O0：不做落点优化）。
    comment(st, ins.text + " -> " + br.text)
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    kind: int = ins.ival
    jcc: str = "je"
    inv: str = "jne"
    ordered: int = 1
    swap: int = 0
    if kind == 0:
        swap = 1
        jcc = "ja"
        inv = "jbe"
        ordered = 0
    elif kind == 1:
        swap = 1
        jcc = "jae"
        inv = "jb"
        ordered = 0
    elif kind == 2:
        jcc = "ja"
        inv = "jbe"
        ordered = 0
    elif kind == 3:
        jcc = "jae"
        inv = "jb"
        ordered = 0
    elif kind == 4:
        jcc = "je"
        inv = "jne"
        ordered = 1
    else:
        jcc = "jne"
        inv = "je"
        ordered = 0
    if swap == 1:
        t: str = sa
        sa = sb
        sb = t
    if len(sa) > 4 and sa[0:4] == "%xmm":
        emit2(st, "ucomisd", sb, sa)
    else:
        move_fp(st, "%xmm0", sa)
        emit2(st, "ucomisd", sb, "%xmm0")
    if kind == 5:
        emit1(st, "jp", block_label(f.idx, br.tgt))
        emit1(st, "jne", block_label(f.idx, br.tgt))
        emit1(st, "jmp", block_label(f.idx, br.tgt2))
        return
    if ordered == 1:
        emit1(st, "jp", block_label(f.idx, br.tgt2))
    emit1(st, jcc, block_label(f.idx, br.tgt))
    emit1(st, "jmp", block_label(f.idx, br.tgt2))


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


def gen_slot_addr(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/ops.cpp IrOp::SlotAddr（-O0）：leaq 栈槽地址 -> dst。
    # 取过地址的槽不参与寄存器提升（见 analyze_func 的 addr_taken 口径）。
    emit2(st, "leaq", slot_mop(f, ins.sidx), "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")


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


def gen_udiv64(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/int_fixed.cpp gen_udiv64：divq 的语义正好是 C 的截断除法，
    # 只需除零守卫（u64 域没有 INT64_MIN/-1 溢出）。注意 divok2 的 label 号
    # 照样消耗掉（stage0 gen_div_guard 先取两个 fresh label 再判 check_overflow）。
    sb: str = src_mop(f, st, ins.uses[1])
    emit2(st, "movq", sb, "%rcx")
    ok: str = fresh_label(st, "divok")
    fresh_label(st, "divok2")
    emit2(st, "testq", "%rcx", "%rcx")
    emit1(st, "jne", ok)
    emit1(st, "call", "pa_panic_div0")
    emit(st, ok + ":")
    emit1(st, "xorq", "%rdx, %rdx")
    emit1(st, "divq", "%rcx")


def gen_bin_u64(st: EmitState, f: Func, ins: Inst, bop: int) -> None:
    # backend/int_fixed.cpp gen_bin_int_fixed 的 u64 路径（宽度 64 不归一化）：
    #   先 movq 左操作数到 %rax（没有 int 路径的 in-place 优化）；
    #   2 的幂常数除数走 shrq/andq 快路径；
    #   Div/FloorDiv 用 divq（u64 下 // 与截断除法同语义），Mod 取 %rdx。
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    d: str = dst_mop(f, st, ins.dst)
    if sa != "%rax":
        emit2(st, "movq", sa, "%rax")
    sv: list[int] = imm_parse(sb)
    cdiv: int = 0
    pow2_const: int = 0
    if sv[0] == 1:
        cdiv = sv[1]
        if cdiv > 1 and (cdiv & (cdiv - 1)) == 0:
            pow2_const = 1
    if bop == BIN_ADD:
        emit2(st, "addq", sb, "%rax")
    elif bop == BIN_SUB:
        emit2(st, "subq", sb, "%rax")
    elif bop == BIN_MUL:
        emit2(st, "imulq", sb, "%rax")
    elif bop == BIN_BITAND:
        emit2(st, "andq", sb, "%rax")
    elif bop == BIN_BITOR:
        emit2(st, "orq", sb, "%rax")
    elif bop == BIN_BITXOR:
        emit2(st, "xorq", sb, "%rax")
    elif bop == BIN_SHL:
        emit2(st, "movq", sb, "%rcx")
        emit2(st, "shlq", "%cl", "%rax")
    elif bop == BIN_SHR:
        emit2(st, "movq", sb, "%rcx")
        emit2(st, "shrq", "%cl", "%rax")
    elif bop == BIN_DIV:
        if pow2_const == 1:
            emit_imm_i(st, "shrq", pow2_log2_i(cdiv), "%rax")
        else:
            gen_udiv64(st, f, ins)
    elif bop == BIN_FLOORDIV:
        if pow2_const == 1:
            emit_imm_i(st, "shrq", pow2_log2_i(cdiv), "%rax")
        else:
            gen_udiv64(st, f, ins)
    elif bop == BIN_MOD:
        if pow2_const == 1:
            emit_imm_i(st, "andq", cdiv - 1, "%rax")
        else:
            gen_udiv64(st, f, ins)
            emit2(st, "movq", "%rdx", "%rax")
    elif bop == BIN_POW:
        emit2(st, "movq", sa, ARG_REGS[0])
        emit2(st, "movq", sb, ARG_REGS[1])
        emit1(st, "call", "pa_pow_i64")
    else:
        fail("unsupported u64 binop: " + ins.text)
    move_to(st, d, "%rax")


def gen_bin(st: EmitState, f: Func, ins: Inst) -> None:
    bop: int = ins.ival
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    d: str = dst_mop(f, st, ins.dst)
    if ins.typ == "float":
        # backend/ops.cpp gen_bin_fp（-O0 通用路径）：xmm0 装左操作数，
        # 右操作数是内存操作数；结果 move_fp 落到目标槽。
        if sa[0:1] == "$":
            fail("float binop with immediate operand: " + ins.text)
        if bop == BIN_ADD or bop == BIN_SUB or bop == BIN_MUL or bop == BIN_DIV:
            mn: str = "addsd"
            if bop == BIN_SUB:
                mn = "subsd"
            elif bop == BIN_MUL:
                mn = "mulsd"
            elif bop == BIN_DIV:
                mn = "divsd"
            move_fp(st, "%xmm0", sa)
            emit2(st, mn, sb, "%xmm0")
            move_fp(st, d, "%xmm0")
            return
        if bop == BIN_FLOORDIV:
            move_fp(st, "%xmm0", sa)
            emit2(st, "divsd", sb, "%xmm0")
            emit1(st, "call", "floor")
            move_fp(st, d, "%xmm0")
            return
        if bop == BIN_MOD:
            move_fp(st, "%xmm0", sa)
            emit2(st, "movsd", sb, "%xmm1")
            emit1(st, "call", "fmod")
            emit2(st, "movsd", sb, "%xmm1")
            emit1(st, "xorpd", "%xmm2, %xmm2")
            emit2(st, "ucomisd", "%xmm2", "%xmm0")
            done: int = st.lc[0]
            st.lc[0] += 1
            nz: int = st.lc[0]
            st.lc[0] += 1
            emit1(st, "jp", ".Lfmod_" + str(done))
            emit1(st, "jne", ".Lfmodnz_" + str(nz))
            emit2(st, "movq", "%xmm1", "%rdx")
            emit1(st, "movabsq", "$0x8000000000000000, %rax")
            emit2(st, "andq", "%rdx", "%rax")
            emit2(st, "movq", "%rax", "%xmm0")
            emit1(st, "jmp", ".Lfmod_" + str(done))
            emit(st, ".Lfmodnz_" + str(nz) + ":")
            emit2(st, "movq", "%xmm0", "%rax")
            emit2(st, "movq", "%xmm1", "%rdx")
            emit2(st, "xorq", "%rdx", "%rax")
            emit1(st, "jns", ".Lfmod_" + str(done))
            emit2(st, "addsd", "%xmm1", "%xmm0")
            emit(st, ".Lfmod_" + str(done) + ":")
            move_fp(st, d, "%xmm0")
            return
        if bop == BIN_POW:
            move_fp(st, "%xmm0", sa)
            emit2(st, "movsd", sb, "%xmm1")
            emit1(st, "call", "pow")
            move_fp(st, d, "%xmm0")
            return
        fail("unsupported float binop: " + ins.text)
        return
    if ins.typ == "str" or ins.typ == "bytes":
        # backend/ops.cpp gen_bin：字符串只有 +（拼接），走 pa_str_concat。
        if bop != 0:
            fail("unsupported string operator: " + ins.text)
        emit2(st, "movq", sa, ARG_REGS[0])
        emit2(st, "movq", sb, ARG_REGS[1])
        emit1(st, "call", "pa_str_concat")
        move_to(st, d, "%rax")
        return
    if ins.typ == "u64":
        gen_bin_u64(st, f, ins, bop)
        return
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
    oty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if is_fp_ty(oty) == 1:
        gen_un_fp(st, f, ins, sa, d)
        return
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


# ── R37 G12：str 比较（backend/ops_cmp.cpp gen_cmp 的 str/bytes 路径）──
def cmp_strconst_operand(f: Func, ins: Inst) -> list[int]:
    # 一侧是编译期 str 字面量且 UTF-8 字节数 <= 8（PYADAMAS_CMP_STRCONST 默认开）：
    # 返回 [x_vreg, c_vreg, byte_len]；不特化返回空表。只认 Eq/Ne（顺序比较不做
    # 内容立即数展开）。
    if ins.ival != 4 and ins.ival != 5:
        return []
    ib: int = -1
    ia: int = -1
    if ins.uses[1] < len(f.cstr_len):
        ib = f.cstr_len[ins.uses[1]]
    if ins.uses[0] < len(f.cstr_len):
        ia = f.cstr_len[ins.uses[0]]
    x: int = -1
    c: int = -1
    n: int = -1
    if ib >= 0:
        x = ins.uses[0]
        c = ins.uses[1]
        n = ib
    elif ia >= 0:
        x = ins.uses[1]
        c = ins.uses[0]
        n = ia
    else:
        return []
    if n > 8:
        return []
    r: list[int] = []
    r.append(x)
    r.append(c)
    r.append(n)
    return r


def gen_cmp_str(st: EmitState, f: Func, ins: Inst) -> None:
    # str/bytes 的 Eq/Ne：同对象指针快路径 + 单字节内容快路径 + pa_str_eq 慢路；
    # 一侧是 <=8 字节字面量时走 CMP_STRCONST 立即数特化。顺序比较走 pa_str_cmp。
    eq: int = 0
    if ins.ival == 4:
        eq = 1
    d: str = dst_mop(f, st, ins.dst)
    if ins.ival == 4 or ins.ival == 5:
        same: str = fresh_label(st, "streq")
        done: str = fresh_label(st, "streqd")
        sc: list[int] = cmp_strconst_operand(f, ins)
        if len(sc) == 3:
            n: int = sc[2]
            data: list[int] = u_utf8(f.cstr_txt[sc[1]])
            sc_done: str = fresh_label(st, "scdone")
            sc_slow: str = fresh_label(st, "scslow")
            sc_ne: str = fresh_label(st, "scne")
            emit2(st, "movq", src_mop(f, st, sc[0]), "%rdi")
            emit2(st, "cmpq", "$" + str(n), "8(%rdi)")
            emit1(st, "jne", sc_slow)
            if n > 0:
                emit2(st, "movq", "24(%rdi)", "%r10")
                k: int = 0
                while k + 1 < n:
                    emit2(st, "cmpb", "$" + str(data[k]), str(k) + "(%r10)")
                    emit1(st, "jne", sc_ne)
                    k += 1
                emit2(st, "cmpb", "$" + str(data[n - 1]), str(n - 1) + "(%r10)")
                if eq == 1:
                    emit1(st, "sete", "%al")
                else:
                    emit1(st, "setne", "%al")
                emit2(st, "movzbq", "%al", "%rax")
                emit1(st, "jmp", sc_done)
                emit(st, sc_ne + ":")
                if eq == 1:
                    emit2(st, "movq", "$0", "%rax")
                else:
                    emit2(st, "movq", "$1", "%rax")
                emit1(st, "jmp", sc_done)
            else:
                if eq == 1:
                    emit2(st, "movq", "$1", "%rax")
                else:
                    emit2(st, "movq", "$0", "%rax")
                emit1(st, "jmp", sc_done)
            emit(st, sc_slow + ":")
            emit2(st, "movq", src_mop(f, st, sc[1]), "%rsi")
            emit1(st, "call", "pa_str_eq")
            if eq == 0:
                emit2(st, "xorq", "$1", "%rax")
            emit(st, sc_done + ":")
            emit2(st, "movq", "%rax", d)
            return
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
        emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rsi")
        emit2(st, "cmpq", "%rsi", "%rdi")
        emit1(st, "je", same)
        slow: str = fresh_label(st, "strslow")
        emit2(st, "cmpq", "$1", "8(%rdi)")
        emit1(st, "jne", slow)
        emit2(st, "cmpq", "$1", "8(%rsi)")
        emit1(st, "jne", slow)
        emit2(st, "movq", "24(%rdi)", "%r10")
        emit2(st, "movq", "24(%rsi)", "%r11")
        emit1(st, "movzbq", "(%r10), %rax")
        emit1(st, "cmpb", "(%r11), %al")
        emit1(st, "je", same)
        if eq == 1:
            emit2(st, "movq", "$0", "%rax")
        else:
            emit2(st, "movq", "$1", "%rax")
        emit1(st, "jmp", done)
        emit(st, slow + ":")
        emit1(st, "call", "pa_str_eq")
        if eq == 0:
            emit2(st, "xorq", "$1", "%rax")
        emit1(st, "jmp", done)
        emit(st, same + ":")
        if eq == 1:
            emit2(st, "movq", "$1", "%rax")
        else:
            emit2(st, "movq", "$0", "%rax")
        emit(st, done + ":")
        emit2(st, "movq", "%rax", d)
        return
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rsi")
    emit1(st, "call", "pa_str_cmp")
    emit2(st, "cmpq", "$0", "%rax")
    if ins.ival == 0:
        emit1(st, "setl", "%al")
    elif ins.ival == 1:
        emit1(st, "setle", "%al")
    elif ins.ival == 2:
        emit1(st, "setg", "%al")
    else:
        emit1(st, "setge", "%al")
    emit2(st, "movzbq", "%al", "%rax")
    emit2(st, "movq", "%rax", d)


def can_fuse_branch_f(f: Func, ins: Inst) -> int:
    # backend/fuse.cpp can_fuse_branch 的 str 判据：只有「一侧 <=8 字节字面量的
    # Eq/Ne」才允许融合；顺序比较绝不能融合（内容顺序 != 指针顺序）。
    aty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if aty == "str" or aty == "bytes":
        if ins.ival != 4 and ins.ival != 5:
            return 0
        if len(cmp_strconst_operand(f, ins)) == 3:
            return 1
        return 0
    return 1


def gen_cmp_branch_str(st: EmitState, f: Func, ins: Inst, br: Inst) -> None:
    # backend/ops_cmp.cpp gen_cmp_strconst_branch：长度立即数 + 逐字节立即数直接
    # 跳目标块；长度不符走 pa_str_eq 慢路。
    eq: int = 0
    if ins.ival == 4:
        eq = 1
    tgt_t: str = block_label(f.idx, br.tgt)
    tgt_f: str = block_label(f.idx, br.tgt2)
    sc: list[int] = cmp_strconst_operand(f, ins)
    if len(sc) != 3:
        # 判据与 can_fuse_branch 同源，正常到不了；兜底走完整 pa_str_eq。
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
        emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rsi")
        emit1(st, "call", "pa_str_eq")
        emit2(st, "testq", "%rax", "%rax")
        emit1(st, "jne" if eq == 1 else "je", tgt_t)
        emit1(st, "jmp", tgt_f)
        return
    n: int = sc[2]
    data: list[int] = u_utf8(f.cstr_txt[sc[1]])
    slow: str = fresh_label(st, "scbslow")
    ne_tgt: str = tgt_f
    if eq == 0:
        ne_tgt = tgt_t
    eq_tgt: str = tgt_t
    if eq == 0:
        eq_tgt = tgt_f
    emit2(st, "movq", src_mop(f, st, sc[0]), "%rdi")
    emit2(st, "cmpq", "$" + str(n), "8(%rdi)")
    emit1(st, "jne", slow)
    if n > 0:
        emit2(st, "movq", "24(%rdi)", "%r10")
        k: int = 0
        while k < n:
            emit2(st, "cmpb", "$" + str(data[k]), str(k) + "(%r10)")
            emit1(st, "jne", ne_tgt)
            k += 1
    emit1(st, "jmp", eq_tgt)
    emit(st, slow + ":")
    emit2(st, "movq", src_mop(f, st, sc[1]), "%rsi")
    emit1(st, "call", "pa_str_eq")
    emit2(st, "testq", "%rax", "%rax")
    emit1(st, "jne" if eq == 1 else "je", tgt_t)
    emit1(st, "jmp", tgt_f)


def gen_cmp_branch_strorder(st: EmitState, f: Func, ins: Inst, br: Inst) -> None:
    # 顺序比较兜底（can_fuse_branch 不放行，正常到不了）：pa_str_cmp + setcc。
    comment(st, ins.text + " -> " + br.text + " (str order)")
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rsi")
    emit1(st, "call", "pa_str_cmp")
    emit2(st, "cmpq", "$0", "%rax")
    if ins.ival == 0:
        emit1(st, "setl", "%al")
    elif ins.ival == 1:
        emit1(st, "setle", "%al")
    elif ins.ival == 2:
        emit1(st, "setg", "%al")
    else:
        emit1(st, "setge", "%al")
    emit2(st, "movzbq", "%al", "%rax")
    emit2(st, "testq", "%rax", "%rax")
    emit1(st, "jne", block_label(f.idx, br.tgt))
    emit1(st, "jmp", block_label(f.idx, br.tgt2))


def gen_cmp(st: EmitState, f: Func, ins: Inst) -> None:
    aty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if aty == "str" or aty == "bytes":
        gen_cmp_str(st, f, ins)
        return
    if is_fp_ty(aty) == 1:
        gen_cmp_fp(st, f, ins)
        return
    cmp_compare(st, f, ins)
    d: str = dst_mop(f, st, ins.dst)
    if aty == "u64":
        emit1(st, CMP_SETCC_U[ins.ival], "%al")
    else:
        emit1(st, CMP_SETCC[ins.ival], "%al")
    emit2(st, "movzbq", "%al", "%rax")
    move_to(st, d, "%rax")


def gen_cmp_branch(st: EmitState, f: Func, ins: Inst, br: Inst) -> None:
    aty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if aty == "str" or aty == "bytes":
        if ins.ival == 4 or ins.ival == 5:
            gen_cmp_branch_str(st, f, ins, br)
        else:
            gen_cmp_branch_strorder(st, f, ins, br)
        return
    if is_fp_ty(aty) == 1:
        gen_cmp_branch_fp(st, f, ins, br)
        return
    comment(st, ins.text + " -> " + br.text)
    cmp_compare(st, f, ins)
    if aty == "u64":
        emit1(st, CMP_JCC_U[ins.ival], block_label(f.idx, br.tgt))
    else:
        emit1(st, CMP_JCC[ins.ival], block_label(f.idx, br.tgt))
    emit1(st, "jmp", block_label(f.idx, br.tgt2))


def gen_branch(st: EmitState, f: Func, ins: Inst) -> None:
    sa: str = src_mop(f, st, ins.uses[0])
    aty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if is_fp_ty(aty) == 1:
        # backend/block.cpp gen_branch 的 float 路径：0.0 为假，NaN 为真。
        emit2(st, "movsd", sa, "%xmm0")
        emit1(st, "xorpd", "%xmm1, %xmm1")
        emit2(st, "ucomisd", "%xmm1", "%xmm0")
        emit1(st, "jne", block_label(f.idx, ins.tgt))
        emit1(st, "jp", block_label(f.idx, ins.tgt))
        emit1(st, "jmp", block_label(f.idx, ins.tgt2))
        return
    if is_heap_truth_ty(aty) == 1:
        # backend/call.cpp gen_branch：str/list/tuple/dict/set 的真值按 +0 的
        # len 判（空串/空容器为假）：movq src,%rax; cmpq $0,(%rax)。
        emit2(st, "movq", sa, "%rax")
        emit2(st, "cmpq", "$0", "(%rax)")
        emit1(st, "jne", block_label(f.idx, ins.tgt))
        emit1(st, "jmp", block_label(f.idx, ins.tgt2))
        return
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


def is_noreturn_rtname(nm: str) -> int:
    # stage0 ir/types.h is_terminator 的 noreturn 运行时调用清单。
    if nm == "pa_raise" or nm == "pa_raise_value" or nm == "pa_raise_value_from":
        return 1
    if nm == "pa_raise_instance":
        return 1
    if nm == "pa_reraise" or nm == "pa_exc_reraise":
        return 1
    if nm == "pa_eh_raise" or nm == "pa_eh_raise_value_from":
        return 1
    if nm == "pa_eh_reraise" or nm == "pa_eh_rethrow":
        return 1
    return 0


def block_terminated(b: Block) -> int:
    if len(b.insts) == 0:
        return 0
    last: Inst = b.insts[len(b.insts) - 1]
    if last.op == "jump" or last.op == "branch" or last.op == "return":
        return 1
    if last.op == "call.rt" and is_noreturn_rtname(last.rt) == 1:
        return 1
    return 0

def emit_epilogue(st: EmitState, f: Func) -> None:
    emit(st, "\t.cfi_remember_state")
    if f.rec_words > 0:
        # 弹帧记录（先弹记录再退栈；%rcx 此时自由）——backend emit_epilogue。
        emit2(st, "movq", rec_off(f, 0), "%rcx")
        emit1(st, "movq", "%rcx, %fs:pa_frame_top@tpoff")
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
        rty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
        s: str = src_mop(f, st, ins.uses[0])
        if is_fp_ty(rty) == 1:
            emit2(st, "movsd", s, "%xmm0")
        elif s != "%rax":
            emit2(st, "movq", s, "%rax")
    else:
        emit1(st, "xorl", "%eax, %eax")
    emit_epilogue(st, f)


def gen_call_direct(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # backend/call.cpp gen_call_direct：按 SysV 分类（整型/浮点各自计数）。
    # 栈实参：先逐个 movq 实参→%r10、再写 stack_off(%rsp)；寄存器实参按
    # 整型 %rdi.. / 浮点 %xmm0.. 装填。
    types: list[str] = []
    i0: int = 0
    while i0 < len(ins.uses):
        types.append(f.vtypes[ins.uses[i0]] if ins.uses[i0] < len(f.vtypes) else "")
        i0 += 1
    locs: list[list[int]] = classify_args(types)
    i = 0
    while i < len(ins.uses):
        off: int = locs[i][2]
        if off >= 0:
            s2: str = src_mop(f, st, ins.uses[i])
            if s2 != "%r10":
                emit2(st, "movq", s2, "%r10")
            emit2(st, "movq", "%r10", str(off) + "(%rsp)")
        i += 1
    i = 0
    while i < len(ins.uses):
        fp: int = locs[i][0]
        reg: int = locs[i][1]
        if reg >= 0:
            s: str = src_mop(f, st, ins.uses[i])
            if fp == 1:
                move_fp(st, "%xmm" + str(reg), s)
            elif s != ARG_REGS[reg]:
                emit2(st, "movq", s, ARG_REGS[reg])
        i += 1
    emit1(st, "xorl", "%eax, %eax")
    emit1(st, "call", ".Lf" + str(ins.func))
    if ins.dst >= 0:
        # backend/impl.cpp dst_unused：结果无人使用时 stage0 不发写回（顶层
        # `main()` 这类丢弃返回值的调用就是这种形态）。
        if f.use_count[ins.dst] > 0:
            dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
            d: str = dst_mop(f, st, ins.dst)
            if is_fp_ty(dty) == 1:
                move_fp(st, d, "%xmm0")
            elif d != "%rax":
                emit2(st, "movq", "%rax", d)


def is_print_rt(name: str) -> int:
    if name == "pa_print_lock" or name == "pa_print_sep" or name == "pa_print_end":
        return 1
    if name == "pa_print_unlock":
        return 1
    if name == "pa_print_i64" or name == "pa_print_f64" or name == "pa_print_str":
        return 1
    if name == "pa_print_bool":
        return 1
    return 0


# call.rt 里「普通运行时调用」白名单（实参按 ABI 寄存器装填、%rax 写回）。
GENERIC_RTS: list[str] = ["pa_str_concat", "pa_list_append", "pa_str_method",
                        "pa_int_bit_count", "pa_int_bit_length", "pa_abs_i64",
                        "pa_list_sum_i64", "pa_sorted_list", "pa_repr_str",
                        "pa_list_reverse", "pa_class_new",
                        # R35 f-string：pa_fmt_*(value, spec)。
                        "pa_fmt_i64", "pa_fmt_bool", "pa_fmt_str",
                        # R37 L1 批次 2：ord/chr、str 切片、sys 数据面（-O0 都是
                        # 普通 ABI 调用：实参 %rdi..，返回值 %rax）。
                        "pa_ord", "pa_chr", "pa_str_slice", "pa_sys_argv",
                        # R38 G1 值面：list 切片（普通 ABI 调用，返回 list*）。
                        "pa_list_slice",
                        # R38 heapval：str 迭代游标取码点（普通 ABI 调用）。
                        "pa_str_char_at_cursor",
                        # R38 heapval：dict 迭代（版本/按插入序取 key）与 RuntimeError 抛。
                        "pa_dict_version", "pa_dict_key_at", "pa_raise",
                        # R38 heapval：bytes 迭代先物化成 list[int]。
                        "pa_bytes_to_list",
                        "pa_sys_stream", "pa_file_write", "pa_sys_exit",
                        # R38 G8：open/配置/读/行读/关/刷 + sys.exit(str)。
                        "pa_file_open", "pa_file_config", "pa_file_read",
                        "pa_file_readline", "pa_file_close", "pa_file_flush",
                        "pa_sys_exit_str",
                        # R39 G2：str->float 是普通 ABI 调用（double 返回在 %xmm0）。
                        "pa_str_to_f64",
                        # R37 G7/G9：bytes 构造/解码、str 编码、u64 打印。
                        "pa_bytes_from_list", "pa_bytes_decode", "pa_str_encode",
                        "pa_print_u64",
                        # R37 G14：list.pop / list.insert（普通 ABI 调用）。
                        "pa_list_del_index", "pa_list_insert",
                        # R37 G11：dict 数据面（普通 ABI 调用）。
                        "pa_dict_new", "pa_dict_set", "pa_dict_get",
                        "pa_dict_contains", "pa_list_contains_i64",
                        "pa_list_contains_f64", "pa_list_contains_str",
                        "pa_str_contains",
                        # R39：list(x)/list() 的容器转换（普通 ABI：pa_str_to_list /
                        # pa_list_copy / 空表 pa_list_new(0, kind)）。
                        "pa_str_to_list", "pa_list_copy", "pa_list_new",
                        # R39：len_bytes（str/bytes 的 UTF-8 字节长度）与
                        # int(str) 的字符串解析 pa_str_to_i64(s, base)。
                        "pa_len_bytes", "pa_str_to_i64", "pa_str_to_f64",
                        # R37 G15（部分）：raise 的异常值构造/抛出是普通 rt 调用。
                        "pa_exc_value_new", "pa_raise_value_from",
                        # R38 G15：零开销异常（表驱动）的运行时调用全是普通 ABI；
                        # landing pad 的 pa_eh_land 特例在 gen_call_rt 里单独处理。
                        "pa_eh_raise_value_from", "pa_eh_raise", "pa_reraise",
                        "pa_eh_reraise", "pa_eh_rethrow", "pa_eh_leave",
                        "pa_exc_done", "pa_exc_matches", "pa_exc_accept_value"]


def module_has_unknown_vreg(m: Module) -> int:
    # stage0 ir_module_needs_unknown_index：静态类型 unknown 的 vreg 只要不是
    # 只喂给 rc_*_unknown / 容器接收者，就必须保留存活堆索引（关索引后运行期
    # 探针退化成堆链回扫）。本子集的 unknown vreg 来自 slot.addr（str 迭代
    # 游标指针），出现即保留索引；canonical 语料无「无类 + unknown」用例。
    for f in m.funcs:
        for t in f.vtypes:
            if t == "unknown":
                return 1
    return 0


def rt_tls(sym: str) -> str:
    return "%fs:" + sym + "@tpoff"


def emit_rc_temp(st: EmitState, f: Func, v: int) -> None:
    # backend/call_rc.cpp gen_rc_inline：RcTemp 内联快路径。
    slow: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    emit2(st, "movq", src_mop(f, st, v), "%rdi")
    emit1(st, "testq", "%rdi, %rdi")
    emit1(st, "je", ".Ltmpdone_" + str(done))
    emit2(st, "movl", "-16(%rdi)", "%eax")
    emit2(st, "cmpl", "$0x80000000", "%eax")
    emit1(st, "je", ".Ltmpdone_" + str(done))
    emit2(st, "cmpl", "$0", "pa_rc_stats_on_fast(%rip)")
    emit1(st, "jne", ".Ltmpslow_" + str(slow))
    emit2(st, "cmpl", "$0", "pa_diag_rc_on(%rip)")
    emit1(st, "jg", ".Ltmpslow_" + str(slow))
    emit2(st, "movq", rt_tls("temp_len"), "%rax")
    emit2(st, "cmpq", rt_tls("temp_cap"), "%rax")
    emit1(st, "jge", ".Ltmpslow_" + str(slow))
    emit2(st, "movq", rt_tls("temp_stack"), "%r11")
    emit2(st, "movq", "%rdi", "(%r11,%rax,8)")
    emit1(st, "incq", rt_tls("temp_len"))
    emit1(st, "jmp", ".Ltmpdone_" + str(done))
    emit(st, ".Ltmpslow_" + str(slow) + ":")
    emit1(st, "call", "pa_rc_temp")
    emit(st, ".Ltmpdone_" + str(done) + ":")


def emit_rc_temp_take(st: EmitState, f: Func, v: int) -> None:
    # backend/call_rc.cpp：RcTempTake 内联（栈顶命中/回扫/挤出）。
    slow: int = st.lc[0]
    st.lc[0] += 1
    scan_l: int = st.lc[0]
    st.lc[0] += 1
    loop_l: int = st.lc[0]
    st.lc[0] += 1
    found: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    emit2(st, "movq", src_mop(f, st, v), "%rdi")
    emit1(st, "testq", "%rdi, %rdi")
    emit1(st, "je", ".Ltkdone_" + str(done))
    emit2(st, "movl", "-16(%rdi)", "%eax")
    emit2(st, "cmpl", "$0x80000000", "%eax")
    emit1(st, "je", ".Ltkdone_" + str(done))
    emit2(st, "cmpl", "$0", "pa_rc_stats_on_fast(%rip)")
    emit1(st, "jne", ".Ltkslow_" + str(slow))
    emit2(st, "movq", rt_tls("temp_len"), "%rax")
    emit1(st, "testq", "%rax, %rax")
    emit1(st, "jle", ".Ltkdone_" + str(done))
    emit2(st, "movq", rt_tls("temp_stack"), "%r11")
    emit2(st, "cmpq", "%rdi", "-8(%r11,%rax,8)")
    emit1(st, "jne", ".Ltkscan_" + str(scan_l))
    emit1(st, "decq", rt_tls("temp_len"))
    emit1(st, "jmp", ".Ltkdone_" + str(done))
    emit(st, ".Ltkscan_" + str(scan_l) + ":")
    emit2(st, "subq", "$2", "%rax")
    emit(st, ".Ltkloop_" + str(loop_l) + ":")
    emit1(st, "testq", "%rax, %rax")
    emit1(st, "jl", ".Ltkdone_" + str(done))
    emit2(st, "cmpq", "%rdi", "(%r11,%rax,8)")
    emit1(st, "je", ".Ltkfound_" + str(found))
    emit1(st, "decq", "%rax")
    emit1(st, "jmp", ".Ltkloop_" + str(loop_l))
    emit(st, ".Ltkfound_" + str(found) + ":")
    emit2(st, "movq", rt_tls("temp_len"), "%rdx")
    emit1(st, "decq", "%rdx")
    emit1(st, "movq", "%rdx, " + rt_tls("temp_len"))
    emit2(st, "movq", "(%r11,%rdx,8)", "%rdx")
    emit2(st, "movq", "%rdx", "(%r11,%rax,8)")
    emit1(st, "jmp", ".Ltkdone_" + str(done))
    emit(st, ".Ltkslow_" + str(slow) + ":")
    emit1(st, "call", "pa_rc_temp_take")
    emit(st, ".Ltkdone_" + str(done) + ":")


def emit_rc_mark(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/call_rc.cpp：RcMark = return temp_len（一条 load）。
    emit2(st, "movq", rt_tls("temp_len"), "%rax")
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        d: str = dst_mop(f, st, ins.dst)
        if d != "%rax":
            emit2(st, "movq", "%rax", d)


def emit_rc_cleanup(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/call_rc.cpp：只内联「水位没变直接返回」这一条出口。
    skip: int = st.lc[0]
    st.lc[0] += 1
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
    emit2(st, "cmpq", rt_tls("temp_len"), "%rdi")
    emit1(st, "je", ".Lcln_" + str(skip))
    emit1(st, "call", "pa_rc_cleanup")
    emit(st, ".Lcln_" + str(skip) + ":")


def gen_call_rt(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    if ins.rt == "pa_rc_inc":
        emit_inc(st, f, ins.uses[0])
        return
    if ins.rt == "pa_rc_dec":
        emit_dec(st, f, ins.uses[0])
        return
    if ins.rt == "pa_rc_temp":
        emit_rc_temp(st, f, ins.uses[0])
        return
    if ins.rt == "pa_rc_temp_take":
        emit_rc_temp_take(st, f, ins.uses[0])
        return
    if ins.rt == "pa_rc_mark":
        emit_rc_mark(st, f, ins)
        return
    if ins.rt == "pa_rc_cleanup":
        emit_rc_cleanup(st, f, ins)
        return
    if ins.rt == "pa_vt_shutdown" or ins.rt == "pa_gc_shutdown" or ins.rt == "pa_rc_shutdown":
        emit1(st, "call", ins.rt)
        return
    if ins.rt == "pa_print_f64":
        # backend/call_rt.cpp PrintF64：单个浮点实参走 %xmm0。
        emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
        emit1(st, "call", ins.rt)
        return
    if ins.rt == "pa_fmt_f64":
        # backend GenRtF1I1：实参 0 是 double（xmm0），实参 1 是 spec 串（%rdi）。
        emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
        emit2(st, "movq", src_mop(f, st, ins.uses[1]), ARG_REGS[0])
        emit1(st, "call", ins.rt)
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            df: str = dst_mop(f, st, ins.dst)
            if df != "%rax":
                emit2(st, "movq", "%rax", df)
        return
    if ins.rt == "pa_math_fabs":
        # backend GenRtF1：单 double 实参，返回值在 %xmm0。
        emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
        emit1(st, "call", ins.rt)
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        return
    if ins.rt == "pa_round_f64":
        # backend GenRtF1I1：实参 0 是 double（xmm0），实参 1 是 ndigits（%rdi）。
        emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
        emit2(st, "movq", src_mop(f, st, ins.uses[1]), ARG_REGS[0])
        emit1(st, "call", ins.rt)
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        return
    if ins.rt == "pa_eh_land":
        # stage0 backend/call_rt.cpp：landing pad 入口的展开包装指针由 personality
        # 放进 %rax（GR0），不占普通实参位，直接搬到第一个整型实参寄存器。
        emit2(st, "movq", "%rax", "%rdi")
        emit1(st, "call", ins.rt)
        return
    if is_print_rt(ins.rt) == 1 or rt_is_generic(ins.rt) == 1:
        callee: str = ins.rt
        # R37 G11：dict[str, 标量] 的取/写/存在性走 _str 快入口。
        if (ins.rt == "pa_dict_get" or ins.rt == "pa_dict_set" or ins.rt == "pa_dict_contains") and len(ins.uses) > 0:
            aty0: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
            if strdict_fast_shape(aty0) == 1:
                if ins.rt == "pa_dict_get":
                    callee = "pa_dict_get_str"
                elif ins.rt == "pa_dict_set":
                    callee = "pa_dict_set_str"
                else:
                    callee = "pa_dict_contains_str"
        i: int = 0
        while i < len(ins.uses):
            emit2(st, "movq", src_mop(f, st, ins.uses[i]), ARG_REGS[i])
            i += 1
        emit1(st, "call", callee)
        if ins.dst >= 0:
            if f.use_count[ins.dst] > 0:
                d: str = dst_mop(f, st, ins.dst)
                dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
                # dict 取值全家（含 _str 快入口）运行时统一返回 int64：float 值
                # 是按位模式从 %rax 拿，不能读 %xmm0。
                if ins.rt == "pa_dict_get" or ins.rt == "pa_dict_get_or":
                    if d != "%rax":
                        emit2(st, "movq", "%rax", d)
                elif is_fp_ty(dty) == 1:
                    move_fp(st, d, "%xmm0")
                elif d != "%rax":
                    emit2(st, "movq", "%rax", d)
        return
    fail("unsupported call.rt: " + ins.rt)


# R37 G11：backend/call_inst.cpp strdict_fast_shape —— dict[str, 标量] / set[str]
# 的取/写/存在性调用换运行期快入口（符号替换，实参编组不变）。
def strdict_fast_shape(ty: str) -> int:
    if ty[0:5] != "dict[":
        return 0
    cpos: int = ty.find(",")
    if cpos < 0:
        return 0
    kt: str = ty[5:cpos]
    vt: str = ty[cpos + 2:len(ty) - 1]
    if kt != "str":
        return 0
    if vt == "int" or vt == "float" or vt == "bool":
        return 1
    return 0


def rt_is_generic(name: str) -> int:
    for nm in GENERIC_RTS:
        if nm == name:
            return 1
    return 0


def gen_list_new(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/call.cpp gen_make_list（-O0 路径）：pa_list_new(n, kind) + 逐元素
    # pa_list_append(list, elem, heap_kind)。
    kind: int = container_elem_kind(ins.typ)
    d: str = dst_mop(f, st, ins.dst)
    emit2(st, "movq", "$" + str(len(ins.uses)), ARG_REGS[0])
    emit2(st, "movq", "$" + str(kind), ARG_REGS[1])
    emit1(st, "call", "pa_list_new")
    emit2(st, "movq", "%rax", d)
    i: int = 0
    while i < len(ins.uses):
        hk: int = kind
        if kind != 0 and kind != 1:
            hk = 2
            vt: str = f.vtypes[ins.uses[i]] if ins.uses[i] < len(f.vtypes) else ""
            if vt == "float":
                hk = 4
            elif vt != "":
                et: int = ty_class(vt)
                if et == 1:
                    hk = 1
                elif et == 0:
                    hk = 0
        emit2(st, "movq", d, ARG_REGS[0])
        emit2(st, "movq", src_mop(f, st, ins.uses[i]), ARG_REGS[1])
        emit2(st, "movq", "$" + str(hk), ARG_REGS[2])
        emit1(st, "call", "pa_list_append")
        i += 1


def gen_tuple_new(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/call.cpp gen_make_list（IrOp::MakeTuple，-O0 口径）三条路径：
    #   imm==0 且元素数 1..4 且全整型字 → 内联池快路径（gen_tuple_inline）；
    #   imm==1 且元素数 1..4 且全整型字 → pa_list_new_filled；
    #   其余 → pa_list_new + 逐元素 pa_list_append。
    n: int = len(ins.uses)
    d: str = dst_mop(f, st, ins.dst)
    kind: int = tuple_owner_kind(ins.typ)
    if kind == 3:
        kind = 2
    all_word: int = 1
    i: int = 0
    while i < n:
        vt: str = f.vtypes[ins.uses[i]] if ins.uses[i] < len(f.vtypes) else ""
        if is_fp_ty(vt) == 1 or vt == "":
            all_word = 0
        i += 1
    if kind == 0 and n >= 1 and n <= 4 and all_word == 1:
        gen_tuple_new_inline(st, f, ins, d, n)
        return
    if kind == 1 and n >= 1 and n <= 4 and all_word == 1:
        emit2(st, "movq", "$" + str(n), ARG_REGS[0])
        emit2(st, "movq", "$1", ARG_REGS[1])
        ai: int = 0
        while ai < 4:
            if ai < n:
                emit2(st, "movq", src_mop(f, st, ins.uses[ai]), ARG_REGS[2 + ai])
            else:
                emit2(st, "movq", "$0", ARG_REGS[2 + ai])
            ai += 1
        emit1(st, "call", "pa_list_new_filled")
        emit2(st, "movq", "%rax", d)
        return
    emit2(st, "movq", "$" + str(n), ARG_REGS[0])
    emit2(st, "movq", "$" + str(kind), ARG_REGS[1])
    emit1(st, "call", "pa_list_new")
    emit2(st, "movq", "%rax", d)
    i = 0
    while i < n:
        hk: int = kind
        if kind != 0 and kind != 1:
            hk = 2
            vt2: str = f.vtypes[ins.uses[i]] if ins.uses[i] < len(f.vtypes) else ""
            if vt2 == "float":
                hk = 4
            elif vt2 != "":
                et2: int = ty_class(vt2)
                if et2 == 1:
                    hk = 1
                elif et2 == 0:
                    hk = 0
        emit2(st, "movq", d, ARG_REGS[0])
        emit2(st, "movq", src_mop(f, st, ins.uses[i]), ARG_REGS[1])
        emit2(st, "movq", "$" + str(hk), ARG_REGS[2])
        emit1(st, "call", "pa_list_append")
        i += 1


def gen_tuple_new_inline(st: EmitState, f: Func, ins: Inst, d: str, n: int) -> None:
    # backend/inline_containers.cpp gen_tuple_inline：ITUPLE 默认开时 imm==0 的
    # 内联池快路径。标签分配顺序必须与 stage0 一致（slow/full/finish/done）。
    slow: str = ".Ltupslow_" + str(st.lc[0])
    st.lc[0] += 1
    full: str = ".Ltupfull_" + str(st.lc[0])
    st.lc[0] += 1
    finish: str = ".Ltupfinish_" + str(st.lc[0])
    st.lc[0] += 1
    done: str = ".Ltupdone_" + str(st.lc[0])
    st.lc[0] += 1
    ai: int = 0
    while ai < n:
        emit2(st, "movq", src_mop(f, st, ins.uses[ai]), ARG_REGS[2 + ai])
        ai += 1
    emit1(st, "cmpl", "$0, gc_need_check(%rip)")
    emit1(st, "jne", slow)
    emit1(st, "cmpl", "$0, pa_diag_rc_on(%rip)")
    emit1(st, "jne", slow)
    emit1(st, "movq", "%fs:pa_tuple_itup_pool@tpoff, %rax")
    emit1(st, "testq", "%rax, %rax")
    emit(st, "jz " + full)  # stage0 这两条 jz 不带缩进（逐字节契约）
    emit1(st, "movq", "(%rax), %r10")
    emit1(st, "movq", "%r10, %fs:pa_tuple_itup_pool@tpoff")
    emit1(st, "decl", "%fs:pa_tuple_itup_pool_count@tpoff")
    emit1(st, "movl", "$1, 16(%rax)")
    emit2(st, "movq", "$" + str(n), "32(%rax)")
    ai = 0
    while ai < n:
        emit2(st, "movq", ARG_REGS[2 + ai], str(80 + 8 * ai) + "(%rax)")
        ai += 1
    emit1(st, "jmp", finish)
    emit(st, full + ":")
    emit1(st, "movq", "%fs:pa_list_inline_pool@tpoff, %rax")
    emit1(st, "testq", "%rax, %rax")
    emit(st, "jz " + slow)
    emit1(st, "movq", "(%rax), %r10")
    emit1(st, "movq", "%r10, %fs:pa_list_inline_pool@tpoff")
    emit1(st, "decl", "%fs:pa_list_inline_pool_count@tpoff")
    emit1(st, "movq", "$0, (%rax)")
    emit1(st, "movq", "$0, 8(%rax)")
    emit1(st, "movl", "$1, 16(%rax)")
    emit1(st, "movl", "$112, 20(%rax)")
    emit1(st, "movb", "$1, 24(%rax)")
    emit1(st, "movb", "$66, 25(%rax)")
    emit2(st, "movq", "$" + str(n), "32(%rax)")
    emit1(st, "movq", "$8, 40(%rax)")
    emit1(st, "leaq", "80(%rax), %r10")
    emit1(st, "movq", "%r10, 48(%rax)")
    emit1(st, "movq", "$0, 56(%rax)")
    emit1(st, "movq", "$0, 64(%rax)")
    emit1(st, "movq", "$0, 72(%rax)")
    ai = 0
    while ai < n:
        emit2(st, "movq", ARG_REGS[2 + ai], str(80 + 8 * ai) + "(%rax)")
        ai += 1
    emit(st, finish + ":")
    emit1(st, "leaq", "32(%rax), %rax")
    emit1(st, "jmp", done)
    emit(st, slow + ":")
    emit2(st, "movq", "$" + str(n), ARG_REGS[0])
    emit2(st, "movq", "$0", ARG_REGS[1])
    ai = n
    while ai < 4:
        emit2(st, "movq", "$0", ARG_REGS[2 + ai])
        ai += 1
    emit1(st, "call", "pa_tuple_new_filled")
    emit(st, done + ":")
    emit2(st, "movq", "%rax", d)


def gen_index_unchecked(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/call.cpp gen_index_unchecked_load（IDX_FAST=0 的通用路径）：
    # pa_list 布局 +0 len / +16 data，直接 data[idx]（调用方已证 bounds）。
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), ARG_REGS[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), ARG_REGS[1])
    emit1(st, "movq", "16(%rdi), %rdx")
    d: str = dst_mop(f, st, ins.dst)
    if is_fp_ty(ins.typ) == 1:
        emit1(st, "movsd", "(%rdx,%rsi,8), %xmm0")
        move_fp(st, d, "%xmm0")
        return
    emit1(st, "movq", "(%rdx,%rsi,8), %rax")
    move_to(st, d, "%rax")


def gen_index_get(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/call.cpp gen_index_load（opt<1）：pa_list_get(base, idx)。
    # str 下标走 pa_str_char_at(base, idx)（返回单字符 str；负索引/越界语义
    # 由 runtime 处理）。
    base_ty: str = f.vtypes[ins.uses[0]]
    if base_ty == "bytes":
        fail("bytes subscript out of subset: " + ins.text)
    if base_ty == "str":
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), ARG_REGS[0])
        emit2(st, "movq", src_mop(f, st, ins.uses[1]), ARG_REGS[1])
        emit1(st, "call", "pa_str_char_at")
        d0: str = dst_mop(f, st, ins.dst)
        if d0 != "%rax":
            emit2(st, "movq", "%rax", d0)
        return
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), ARG_REGS[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), ARG_REGS[1])
    emit1(st, "call", "pa_list_get")
    d: str = dst_mop(f, st, ins.dst)
    if d != "%rax":
        emit2(st, "movq", "%rax", d)


def gen_index_set(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/index.cpp gen_index_store（opt<1）：4 实参 pa_list_set。
    base_ty: str = f.vtypes[ins.uses[0]]
    hk: int = container_elem_kind(base_ty)
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), ARG_REGS[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), ARG_REGS[1])
    emit2(st, "movq", src_mop(f, st, ins.uses[2]), ARG_REGS[2])
    emit2(st, "movq", "$" + str(hk), ARG_REGS[3])
    emit1(st, "call", "pa_list_set")


def gen_len(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/ops.cpp IrOp::Len（静态已知容器）：movq a,%rax; movq (%rax),%rax
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "movq", "(%rax)", "%rax")
    d: str = dst_mop(f, st, ins.dst)
    if d != "%rax":
        emit2(st, "movq", "%rax", d)


# ── R34 classself：类指令发射（backend/ops.cpp + call.cpp + vcall_inline.cpp）──
def gen_obj_new(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    nf: int = m.cls_nfields[ins.ival]
    emit2(st, "movq", "$" + str(8 * (nf + 1)), ARG_REGS[0])
    emit1(st, "xorl", "%esi, %esi")
    emit1(st, "xorl", "%edx, %edx")
    emit1(st, "call", "pa_obj_new")
    emit2(st, "leaq", ".Lvt" + str(ins.ival) + "(%rip)", "%rcx")
    emit2(st, "movq", "%rcx", "(%rax)")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")


def gen_field_get(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "movq", str(ins.ival) + "(%rax)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")


def gen_field_set(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rcx")
    emit2(st, "movq", "%rcx", str(ins.ival) + "(%rax)")


def gen_class_addr(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "leaq", ".Lvt" + str(ins.ival) + "(%rip)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")


def gen_vcall(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/vcall_inline.cpp gen_vcall：self 只装一次 arg0，vtable 经 %r11。
    types: list[str] = []
    types.append("unknown")
    k: int = 1
    while k < len(ins.uses):
        u: int = ins.uses[k]
        if u >= 0 and u < len(f.vtypes):
            types.append(f.vtypes[u])
        else:
            types.append("")
        k += 1
    locs: list[list[int]] = classify_args(types)
    k = 1
    while k < len(ins.uses):
        off: int = locs[k][2]
        if off >= 0:
            s2: str = src_mop(f, st, ins.uses[k])
            if s2 != "%r10":
                emit2(st, "movq", s2, "%r10")
            emit2(st, "movq", "%r10", str(off) + "(%rsp)")
        k += 1
    move_to(st, ARG_REGS[0], src_mop(f, st, ins.uses[0]))
    emit2(st, "movq", "(%rdi)", "%r11")
    k = 1
    while k < len(ins.uses):
        fp: int = locs[k][0]
        reg: int = locs[k][1]
        if reg >= 0:
            s3: str = src_mop(f, st, ins.uses[k])
            if fp == 1:
                move_fp(st, "%xmm" + str(reg), s3)
            else:
                emit2(st, "movq", s3, ARG_REGS[reg])
        k += 1
    emit1(st, "xorl", "%r10d, %r10d")
    emit1(st, "xorl", "%eax, %eax")
    emit1(st, "call", "*" + str(ins.ival * 8) + "(%r11)")
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
        d: str = dst_mop(f, st, ins.dst)
        if is_fp_ty(dty) == 1:
            move_fp(st, d, "%xmm0")
        elif d != "%rax":
            emit2(st, "movq", "%rax", d)


def gen_inst(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    if ins.op == "const.int" or ins.op == "const.none":
        gen_const(st, f, ins)
    elif ins.op == "const.float":
        gen_const_float(st, f, ins)
    elif ins.op == "convert":
        gen_convert_f(st, f, ins)
    elif ins.op == "const.str":
        # backend/ops.cpp ConstStr：单字节 ASCII 的 str 字面量直接用运行时驻留
        # 表（pa_char_tab，main 序言 pa_static_strs_init 建好）；bytes 不参与。
        lit: str = m.strings[ins.sidx]
        dst_ty: str = f.vtypes[ins.dst] if ins.dst >= 0 and ins.dst < f.nv else ""
        # stage0 判据是「UTF-8 字节数 == 1 且 <0x80」（impl.cpp char_tab_literal：
        # lit.text.size()==1），不是码点数 —— "あ" 的 pub 是 1 但字节数 3。
        u8: list[int] = u_utf8(lit)
        if len(u8) == 1 and (u8[0] & 0x80) == 0 and dst_ty != "bytes":
            emit2(st, "movq", "pa_char_tab+" + str((u8[0] & 0xFF) * 8) + "(%rip)", "%rax")
        else:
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
    elif ins.op == "slot.addr":
        gen_slot_addr(st, f, ins)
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
    elif ins.op == "obj.new":
        gen_obj_new(st, m, f, ins)
    elif ins.op == "field.get":
        gen_field_get(st, f, ins)
    elif ins.op == "field.set":
        gen_field_set(st, f, ins)
    elif ins.op == "class.addr":
        gen_class_addr(st, f, ins)
    elif ins.op == "vcall":
        gen_vcall(st, f, ins)
    elif ins.op == "call.rt":
        gen_call_rt(st, m, f, ins)
    elif ins.op == "list.new":
        gen_list_new(st, f, ins)
    elif ins.op == "tuple.new":
        gen_tuple_new(st, f, ins)
    elif ins.op == "index.get":
        gen_index_get(st, f, ins)
    elif ins.op == "index.get.unchecked":
        gen_index_unchecked(st, f, ins)
    elif ins.op == "index.set":
        gen_index_set(st, f, ins)
    elif ins.op == "len":
        gen_len(st, f, ins)
    elif ins.op == "eh.begin":
        # stage0 gen_eh_begin：落保护区起点标签（紧随其后的第一条指令地址）
        # 后进表驱动展开区。
        if st.ehb_seq[0] < len(st.ehb):
            emit(st, st.ehb[st.ehb_seq[0]] + ":")
            st.ehb_seq[0] += 1
        emit1(st, "call", "pa_eh_enter")
    elif ins.op == "eh.end":
        # stage0 gen_eh_end：先退标记再落终点标签（标签之后不在保护区里）。
        emit1(st, "call", "pa_eh_leave")
        if st.ehe_seq[0] < len(st.ehe):
            emit(st, st.ehe[st.ehe_seq[0]] + ":")
            st.ehe_seq[0] += 1
    elif ins.op == "eh.landing.pad":
        # stage0 gen_eh_landing_pad：%rax 是展开包装指针，紧随的 EhLand 用它。
        if st.ehlp_seq[0] < len(st.ehlp):
            emit(st, st.ehlp[st.ehlp_seq[0]] + ":")
            st.ehlp_seq[0] += 1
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
                    if can_fuse_branch_f(f, ins) == 1:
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
    # backend/codegen.cpp debug_display_name：IR 函数名在 '$' 处截断，再去掉
    # 末尾的 "_<数字>" 实例后缀（方法名因此是 <Class>_<method> 形式）。
    nm: str = f.irname
    d: int = find_sub(nm, "$")
    if d >= 0:
        nm = nm[:d]
    pos: int = nm.rfind("_")
    if pos > 0 and pos + 1 < len(nm):
        digs: int = 1
        i: int = pos + 1
        while i < len(nm):
            c: str = nm[i]
            if c < "0" or c > "9":
                digs = 0
            i += 1
        if digs == 1:
            return nm[:pos]
    return nm



def emit_func(st: EmitState, m: Module, f: Func) -> None:
    # 零开销异常（Z2-b2）：预扫本函数的 EH 标记、按块/指令发射顺序分配标签
    #（stage0 codegen_eh.cpp prepare_eh_plan），一个函数合成一份 LSDA 计划。
    st.ehb = []
    st.ehe = []
    st.ehlp = []
    st.ehb_seq[0] = 0
    st.ehe_seq[0] = 0
    st.ehlp_seq[0] = 0
    for b in f.blocks:
        for ins in b.insts:
            if ins.op == "eh.begin":
                st.ehb.append(fresh_label(st, "ehB"))
            elif ins.op == "eh.end":
                st.ehe.append(fresh_label(st, "ehE"))
            elif ins.op == "eh.landing.pad":
                st.ehlp.append(fresh_label(st, "ehLP"))
    eh_idx: int = -1
    if len(st.ehb) > 0:
        if len(st.ehe) != len(st.ehb) or len(st.ehlp) != len(st.ehb):
            fail("zero-cost EH: begin/end/landing-pad marker count mismatch")
        eh_idx = len(st.eh_plan_func)
        st.eh_plan_func.append(f_sym(f))
        st.eh_plan_beg.append(st.ehb)
        st.eh_plan_end.append(st.ehe)
        st.eh_plan_lp.append(st.ehlp)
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
    if eh_idx >= 0:
        # personality / LSDA 必须落在 .cfi_startproc 与 .cfi_endproc 之间；
        # 空计划（老 setjmp 路径函数）一个字节不发。
        emit(st, "\t.cfi_personality 0x9b, DW.ref.pa_personality")
        emit(st, "\t.cfi_lsda 0x1b, .LLSDA" + str(eh_idx))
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
    # 形参落位（backend/block.cpp emit_function）：SysV 整型/浮点各自计数；
    # 栈实参在返回地址上面：rsp + 帧长 + 8 + stack_off（movq 原样搬）。
    ptypes: list[str] = []
    ip: int = 0
    while ip < len(f.params):
        ptypes.append(f.params[ip].ty)
        ip += 1
    plocs: list[list[int]] = classify_args(ptypes)
    i = 0
    while i < len(f.params):
        p: Param = f.params[i]
        fp: int = plocs[i][0]
        reg: int = plocs[i][1]
        off2: int = plocs[i][2]
        if off2 >= 0:
            emit2(st, "movq", str(f.bytes + 8 + off2) + "(%rsp)", "%rax")
            move_to(st, slot_mop(f, p.slot), "%rax")
        elif fp == 1:
            emit2(st, "movsd", "%xmm" + str(reg), slot_mop(f, p.slot))
        else:
            move_to(st, slot_mop(f, p.slot), ARG_REGS[reg])
        i += 1
    if f.rec_words > 0:
        # 压帧记录（PyAdamasFrame）：prev/n/临时区起点/字数/位图/CFA/槽地址×n
        emit2(st, "movq", "%fs:pa_frame_top@tpoff", "%rax")
        emit2(st, "movq", "%rax", rec_off(f, 0))
        emit2(st, "movq", "$" + str(f.rec_entries), rec_off(f, 1))
        if f.scan_words > 0:
            emit2(st, "leaq", str(f.out_bytes + 8 * f.n_named) + "(%rsp)", "%rax")
            emit2(st, "movq", "%rax", rec_off(f, 2))
        else:
            emit2(st, "movq", "$0", rec_off(f, 2))
        emit2(st, "movq", "$" + str(f.scan_words), rec_off(f, 3))
        if len(f.scan_mask) > 0:
            emit2(st, "leaq", ".Lscanmask" + str(f.idx) + "(%rip)", "%rax")
            emit2(st, "movq", "%rax", rec_off(f, 4))
        else:
            emit2(st, "movq", "$0", rec_off(f, 4))
        ri: int = 6
        k2: int = 0
        while k2 < len(f.owned):
            emit2(st, "leaq", slot_mop(f, f.owned[k2]), "%rax")
            if f.owned_unknown[k2] == 1:
                emit1(st, "orq", "$1, %rax")
            emit2(st, "movq", "%rax", rec_off(f, ri))
            ri += 1
            k2 += 1
        for sc in f.scan:
            emit2(st, "leaq", slot_mop(f, sc), "%rax")
            emit1(st, "orq", "$2, %rax")
            emit2(st, "movq", "%rax", rec_off(f, ri))
            ri += 1
        emit2(st, "leaq", str(f.bytes + 8) + "(%rsp)", "%rax")
        emit2(st, "movq", "%rax", rec_off(f, 5))
        emit2(st, "leaq", rec_off(f, 0), "%rax")
        emit1(st, "movq", "%rax, %fs:pa_frame_top@tpoff")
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
    # backend/block.cpp 同口径：最后发射的块为空或无终结指令（lower 漏终止
    # 指令；dict 迭代的 end_unreachable 死块就是这种）→ 兜底尾声。
    last_b: Block = f.blocks[len(f.blocks) - 1]
    if len(last_b.insts) == 0 or block_terminated(last_b) == 0:
        emit(st, "\txorl %eax, %eax")
        emit_epilogue(st, f)
    if f.self_rec == 1:
        emit(st, cold + ":")
        emit1(st, "call", "pa_recursion_guard")
        emit1(st, "jmp", ok)
    emit(st, ".LdbgEnd" + str(f.idx) + ":")
    emit(st, "\t.cfi_endproc")
    emit(st, "\t.size " + sym + ", .-" + sym)
    if len(f.scan_mask) > 0:
        # 临时区保守扫描位图：静态只读数据，地址编译期可定。
        emit(st, "\t.pushsection .rodata")
        emit(st, "\t.align 8")
        emit(st, ".Lscanmask" + str(f.idx) + ":")
        for w in f.scan_mask:
            emit(st, "\t.quad 0x" + hexpad16(w))
        emit(st, "\t.popsection")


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
    data: list[int] = u_utf8(s)
    i: int = 0
    while i < len(data):
        c: int = data[i]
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


def u_utf8(s: str) -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < len(s):
        cp: int = ord(s[i])
        if cp < 0x80:
            out.append(cp)
        elif cp < 0x800:
            out.append(0xC0 | (cp >> 6))
            out.append(0x80 | (cp & 0x3F))
        elif cp < 0x10000:
            out.append(0xE0 | (cp >> 12))
            out.append(0x80 | ((cp >> 6) & 0x3F))
            out.append(0x80 | (cp & 0x3F))
        else:
            out.append(0xF0 | (cp >> 18))
            out.append(0x80 | ((cp >> 12) & 0x3F))
            out.append(0x80 | ((cp >> 6) & 0x3F))
            out.append(0x80 | (cp & 0x3F))
        i += 1
    return out


def asm_escape_bytes(s: str) -> str:
    data: list[int] = u_utf8(s)
    out: str = ""
    i: int = 0
    while i < len(data):
        c: int = data[i]
        if c == 34:
            out += chr(92) + chr(34)
        elif c == 92:
            out += chr(92) + chr(92)
        elif c == 10:
            out += chr(92) + "n"
        elif c == 9:
            out += chr(92) + "t"
        elif c == 13:
            out += chr(92) + "r"
        elif c < 32 or c >= 127:
            out += chr(92) + octal3(c)
        else:
            out += chr(c)
        i += 1
    return out


def octal3(c: int) -> str:
    out: str = ""
    x: int = c
    i: int = 0
    while i < 3:
        out = chr(48 + (x & 7)) + out
        x = x >> 3
        i += 1
    return out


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


def hexpad16(v: int) -> str:
    digits: str = "0123456789abcdef"
    x: int = v
    out: str = ""
    i: int = 0
    while i < 16:
        out = digits[x & 15] + out
        x = lshr(x, 4)
        i += 1
    return out


def q(s: str) -> str:
    return "\t.quad " + s


# ── R34 classself：类元数据（vtable / named slots / named fields / 稳定类 id）──
def u_mul64_asm(a: int, b: int) -> int:
    # pa 的 int 是 i64：64 位无符号乘用 16 位分肢做，避免有符号溢出。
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


def fnv1a64_str(s: str) -> int:
    # src/ir/module_symbols.cpp 的 fnv1a64：offset basis 1469598103934665603。
    data: list[int] = u_utf8(s)
    h: int = 1469598103934665603
    i: int = 0
    while i < len(data):
        h = u_mul64_asm(h ^ data[i], 1099511628211)
        i += 1
    return h


def ir_method_name(irname: str, cname: str) -> str:
    pre: str = cname + "_"
    if len(irname) <= len(pre) or irname[0:len(pre)] != pre:
        fail("method func not owned by class " + cname + ": " + irname)
    rest: str = irname[len(pre):]
    r: int = rest.rfind("_")
    if r <= 0 or r + 1 >= len(rest):
        fail("bad method func name: " + irname)
    i: int = r + 1
    while i < len(rest):
        c: str = rest[i]
        if c < "0" or c > "9":
            fail("bad method func suffix: " + irname)
        i += 1
    return rest[:r]


def ty_norm_asm(t: str) -> str:
    # 去掉注解文本里的空白（dict[str, str] 与 dict[str,str] 同口径）。
    out: str = ""
    i: int = 0
    while i < len(t):
        c: str = t[i]
        if c != " " and c != "\t":
            out += c
        i += 1
    return out


def field_heap_of(m: Module, t: str) -> int:
    # 字段类型 -> ir_is_heap 位（1 = 已知堆指针）。canonical 子集外的类型
    # 一律 fail-closed（float/bytes/unknown 字段的 dtor 口径未建模）。
    tt: str = ty_norm_asm(t)
    if tt == "int" or tt == "bool" or tt == "float":
        # R39：float 字段在 -O0 里就是 8 字节原始字（field.get/set 都 movq，
        # double 位模式直接搬），dtor/gcrel 口径与 int 相同（非堆）。
        return 0
    if tt == "str":
        return 1
    if tt[0:5] == "list[" or tt[0:5] == "dict[" or tt[0:5] == "type[":
        return 1
    i: int = 0
    while i < len(m.cls_names):
        if m.cls_names[i] == tt:
            return 1
        i += 1
    fail("class field type not modeled: " + t)
    return 0


def build_class_meta(m: Module, src: Src) -> None:
    if len(m.cls_names) != len(src.cls_names):
        fail("class count mismatch: IR=" + str(len(m.cls_names)) + " src=" +
             str(len(src.cls_names)))
    i: int = 0
    while i < len(m.cls_names):
        cname: str = m.cls_names[i]
        if src.cls_names[i] != cname:
            fail("class order mismatch: " + cname + " vs " + src.cls_names[i])
        fields: list[str] = src.cls_fields[i]
        methods: list[str] = src.cls_methods[i]
        if len(fields) != m.cls_nfields[i]:
            fail("class field count mismatch: " + cname)
        vt: list[int] = m.cls_vtables[i]
        meth_of_slot: list[str] = []
        k: int = 0
        while k < len(vt):
            meth_of_slot.append("")
            k += 1
        nfilled: int = 0
        k = 0
        while k < len(vt):
            if vt[k] >= 0:
                if vt[k] >= len(m.funcs):
                    fail("vtable entry out of range: " + cname)
                meth_of_slot[k] = ir_method_name(m.funcs[vt[k]].irname, cname)
                nfilled += 1
            k += 1
        if nfilled != len(methods):
            fail("class " + cname + " vtable/method count mismatch (继承未建模)")
        own: list[int] = []
        ns_names: list[str] = []
        ns_slots: list[int] = []
        ns_min: list[int] = []
        ns_max: list[int] = []
        mi: int = 0
        while mi < len(methods):
            mn: str = methods[mi]
            slot: int = -1
            k = 0
            while k < len(vt):
                if meth_of_slot[k] == mn:
                    slot = k
                k += 1
            if slot < 0:
                fail("method not in vtable: " + cname + "." + mn)
            f: Func = m.funcs[vt[slot]]
            fi2: int = 0
            while fi2 < len(f.params):
                pt: str = f.params[fi2].ty
                if find_sub(pt, "float") >= 0 or find_sub(pt, "f32") >= 0 or find_sub(pt, "f64") >= 0:
                    fail("float method param metadata not modeled: " + cname + "." + mn)
                fi2 += 1
            if find_sub(f.ret, "float") >= 0:
                fail("float method return metadata not modeled: " + cname + "." + mn)
            if len(f.params) < 1:
                fail("method without self param: " + cname + "." + mn)
            own.append(slot)
            ns_names.append(mn)
            ns_slots.append(slot)
            ns_min.append(len(f.params) - 1)
            ns_max.append(len(f.params) - 1)
            mi += 1
        # own_slots 的顺序来自 class_lower.cpp 的 std::map<string, SlotPlan>
        # （按方法名字典序），不是声明序；named_slots 才是声明序。
        srt: list[int] = []
        mi = 0
        while mi < len(methods):
            srt.append(mi)
            mi += 1
        a: int = 1
        while a < len(srt):
            b: int = a
            while b > 0 and methods[srt[b]] < methods[srt[b - 1]]:
                t: int = srt[b]
                srt[b] = srt[b - 1]
                srt[b - 1] = t
                b -= 1
            a += 1
        own_sorted: list[int] = []
        mi = 0
        while mi < len(srt):
            own_sorted.append(own[srt[mi]])
            mi += 1
        m.cls_own.append(own_sorted)
        m.ns_names.append(ns_names)
        m.ns_slots.append(ns_slots)
        m.ns_min.append(ns_min)
        m.ns_max.append(ns_max)
        nf_names: list[str] = []
        nf_offs: list[int] = []
        fi3: int = 0
        while fi3 < len(fields):
            nf_names.append(fields[fi3])
            nf_offs.append(8 * (1 + fi3))
            fi3 += 1
        m.nf_names.append(nf_names)
        m.nf_offs.append(nf_offs)
        qual: str = "__main__." + cname
        m.cls_quals.append(qual)
        m.cls_ids.append(fnv1a64_str(qual))
        tys: list[str] = src.cls_field_tys[i]
        if len(tys) != len(fields):
            fail("class field annotation count mismatch: " + cname)
        heapv: list[int] = []
        fi4: int = 0
        while fi4 < len(tys):
            heapv.append(field_heap_of(m, tys[fi4]))
            fi4 += 1
        m.cls_field_heap.append(heapv)
        hd: int = 0
        fi5: int = 0
        while fi5 < len(heapv):
            if heapv[fi5] != 0:
                hd = 1
            fi5 += 1
        m.cls_has_dtor.append(hd)
        if len(ns_names) > 0 or len(nf_names) > 0:
            m.cls_named.append(1)
            m.has_named_classes = 1
        else:
            m.cls_named.append(0)
        i += 1


def emit_class_meta(m: Module, st: EmitState) -> None:
    i: int = 0
    while i < len(m.cls_names):
        emit(st, "\t.align 8")
        emit(st, ".Lvtmeta" + str(i) + ":")
        emit(st, q(".Lvtmro" + str(i)))
        emit(st, q(str(i)))
        emit(st, q(".Lvt" + str(i)))
        emit(st, q(".Lvtown" + str(i)))
        emit(st, q(".Lcname" + str(i)))
        emit(st, "\t.quad 0")
        emit(st, q(".Lvtdun" + str(i)))
        emit(st, q(str(m.cls_ids[i])))
        # 0.694：元数据第 9/10 字是该类的 dtor/gcrel；无堆字段时为 0。
        if m.cls_has_dtor[i] == 1:
            emit(st, q(".Ldtor" + str(i)))
            emit(st, q(".Lgcrel" + str(i)))
        else:
            emit(st, "\t.quad 0")
            emit(st, "\t.quad 0")
        emit(st, ".Lvt" + str(i) + ":")
        vt: list[int] = m.cls_vtables[i]
        if len(vt) == 0:
            emit(st, "\t.quad 0")
        k: int = 0
        while k < len(vt):
            if vt[k] >= 0:
                emit(st, q(".Lf" + str(vt[k])))
            else:
                emit(st, "\t.quad 0")
            k += 1
        emit(st, ".Lvtmro" + str(i) + ":")
        emit(st, "\t.quad 1")
        emit(st, q(".Lvtmeta" + str(i)))
        emit(st, ".Lvtown" + str(i) + ":")
        own: list[int] = m.cls_own[i]
        emit(st, q(str(len(own))))
        k = 0
        while k < len(own):
            emit(st, q(str(own[k])))
            k += 1
        emit(st, ".Lvtdun" + str(i) + ":")
        k = 0
        while k < 6:
            emit(st, "\t.quad -1")
            k += 1
        emit(st, ".Lcname" + str(i) + ":")
        emit(st, "\t.asciz \"" + asm_escape(m.cls_quals[i]) + "\"")
        ns: list[str] = m.ns_names[i]
        if len(ns) > 0:
            k = 0
            while k < len(ns):
                emit(st, "\t.Lvtnm" + str(i) + "_" + str(k) + ": .asciz \"" +
                     asm_escape(ns[k]) + "\"")
                k += 1
            emit(st, "\t.align 8")
            emit(st, ".Lvtnames" + str(i) + ":")
            emit(st, q(str(len(ns))))
            k = 0
            while k < len(ns):
                emit(st, q(".Lvtnm" + str(i) + "_" + str(k)))
                emit(st, q(str(m.ns_slots[i][k])))
                emit(st, "\t.quad 0")
                emit(st, q(str(m.ns_min[i][k])))
                emit(st, q(str(m.ns_max[i][k])))
                emit(st, "\t.quad 0")
                k += 1
        nf: list[str] = m.nf_names[i]
        if len(nf) > 0:
            k = 0
            while k < len(nf):
                emit(st, "\t.Lvtfnm" + str(i) + "_" + str(k) + ": .asciz \"" +
                     asm_escape(nf[k]) + "\"")
                k += 1
            emit(st, "\t.align 8")
            emit(st, ".Lvtfields" + str(i) + ":")
            emit(st, q(str(len(nf))))
            k = 0
            while k < len(nf):
                emit(st, q(".Lvtfnm" + str(i) + "_" + str(k)))
                emit(st, q(str(m.nf_offs[i][k])))
                k += 1
        i += 1
    if m.has_named_classes == 1:
        emit(st, "\t.align 8")
        emit(st, ".Lvtnamesreg:")
        nn: int = 0
        i = 0
        while i < len(m.cls_named):
            nn += m.cls_named[i]
            i += 1
        emit(st, q(str(nn)))
        i = 0
        while i < len(m.cls_named):
            if m.cls_named[i] == 1:
                emit(st, q(str(m.cls_ids[i])))
                if len(m.ns_names[i]) == 0:
                    emit(st, "\t.quad 0")
                else:
                    emit(st, q(".Lvtnames" + str(i)))
                if len(m.nf_names[i]) == 0:
                    emit(st, "\t.quad 0")
                else:
                    emit(st, q(".Lvtfields" + str(i)))
            i += 1


def emit_class_dtors(m: Module, st: EmitState) -> None:
    # 每个有堆字段的类生成析构器/GC 释放函数（backend/codegen.cpp 同文本）。
    i: int = 0
    while i < len(m.cls_names):
        if m.cls_has_dtor[i] == 0:
            i += 1
            continue
        fh: list[int] = m.cls_field_heap[i]
        emit(st, "")
        emit(st, "# ---- dtor class " + m.cls_names[i] + " ----")
        emit(st, "\t.align 8")
        emit(st, ".Ldtor" + str(i) + ":")
        emit(st, "\t.cfi_startproc")
        emit(st, "\tpushq %rbx")
        emit(st, "\t.cfi_def_cfa_offset 16")
        emit(st, "\t.cfi_offset %rbx, -16")
        emit(st, "\tmovq %rdi, %rbx")
        f: int = 0
        while f < len(fh):
            if fh[f] != 0:
                emit(st, "\tmovq " + str(8 * (f + 1)) + "(%rbx), %rdi")
                emit(st, "\tcall pa_rc_dec")
            f += 1
        emit(st, "\tpopq %rbx")
        emit(st, "\t.cfi_def_cfa_offset 8")
        emit(st, "\t.cfi_restore %rbx")
        emit(st, "\tret")
        emit(st, "\t.cfi_endproc")
        emit(st, "")
        emit(st, "# ---- gc release class " + m.cls_names[i] + " ----")
        emit(st, "\t.align 8")
        emit(st, ".Lgcrel" + str(i) + ":")
        emit(st, "\t.cfi_startproc")
        emit(st, "\tpushq %rbx")
        emit(st, "\t.cfi_def_cfa_offset 16")
        emit(st, "\t.cfi_offset %rbx, -16")
        emit(st, "\tmovq %rdi, %rbx")
        f = 0
        while f < len(fh):
            if fh[f] != 0:
                emit(st, "\tmovq " + str(8 * (f + 1)) + "(%rbx), %rdi")
                emit(st, "\tcall pa_gc_unref_child")
            f += 1
        emit(st, "\tpopq %rbx")
        emit(st, "\t.cfi_def_cfa_offset 8")
        emit(st, "\t.cfi_restore %rbx")
        emit(st, "\tret")
        emit(st, "\t.cfi_endproc")
        i += 1


def shim_any_fp(f: Func) -> int:
    # backend/block_shim.cpp emit_closure_shim 的 any_fp：返回或任一形参是 float。
    if is_fp_ty(f.ret) == 1:
        return 1
    i: int = 0
    while i < len(f.params):
        if is_fp_ty(f.params[i].ty) == 1:
            return 1
        i += 1
    return 0


def emit_closure_shim(st: EmitState, f: Func, fi: int) -> None:
    # backend/block_shim.cpp emit_closure_shim：签名无浮点时尾跳快路径；
    # 含浮点（形参或返回）走慢路径，按真实 ABI 重排实参/返回值。
    emit(st, "\t.Lshim" + str(fi) + ":")
    emit(st, "\t.cfi_startproc")
    if shim_any_fp(f) == 0:
        emit(st, "\tmovq %fs:pa_dyn_ret_f64@tpoff, %rax")
        emit(st, "\tmovq $0, %fs:pa_dyn_ret_f64@tpoff")
        emit(st, "\ttestq %rax, %rax")
        emit(st, "\tjne .Lshimfastf64" + str(fi))
        emit(st, "\tjmp .Lf" + str(fi))
        emit(st, "\t.Lshimfastf64" + str(fi) + ":")
        emit(st, "\tsubq $8, %rsp")
        emit(st, "\t.cfi_def_cfa_offset 16")
        emit(st, "\tcall .Lf" + str(fi))
        emit(st, "\tmovq %rax, %rdi")
        emit(st, "\tcall pa_any_to_f64")
        emit(st, "\tmovq %xmm0, %rax")
        emit(st, "\taddq $8, %rsp")
        emit(st, "\t.cfi_def_cfa_offset 8")
        emit(st, "\t.cfi_endproc")
        emit(st, "\tret")
        return
    n: int = len(f.params)
    ptypes: list[str] = []
    ip: int = 0
    while ip < n:
        ptypes.append(f.params[ip].ty)
        ip += 1
    locs: list[list[int]] = classify_args(ptypes)
    nstack: int = 0
    i1: int = 0
    while i1 < n:
        if locs[i1][2] >= 0:
            nstack += 1
        i1 += 1
    spill: int = 8 * n
    stack_bytes: int = 8 * nstack
    tmp: int = ((spill + stack_bytes + 15) // 16) * 16
    while ((8 - tmp + spill) % 16) != 0:
        tmp += 8
    tmp += 32
    fpad: int = (16 - ((8 - tmp) % 16)) % 16
    emit(st, "\tsubq $" + str(tmp) + ", %rsp")
    emit(st, "\t.cfi_def_cfa_offset " + str(8 + tmp))
    emit2(st, "movq", "%r10", str(tmp - 24) + "(%rsp)")
    emit2(st, "movq", "%fs:pa_dyn_argbox@tpoff", "%rax")
    emit2(st, "movq", "%rax", str(tmp - 16) + "(%rsp)")
    emit(st, "\tmovq $0, %fs:pa_dyn_argbox@tpoff")
    emit2(st, "movq", "%fs:pa_dyn_boxret@tpoff", "%rax")
    emit2(st, "movq", "%rax", str(tmp - 8) + "(%rsp)")
    emit(st, "\tmovq $0, %fs:pa_dyn_boxret@tpoff")
    emit2(st, "movq", "%fs:pa_dyn_ret_f64@tpoff", "%rax")
    emit2(st, "movq", "%rax", str(tmp - 32) + "(%rsp)")
    emit(st, "\tmovq $0, %fs:pa_dyn_ret_f64@tpoff")
    i2: int = 0
    while i2 < n:
        if i2 < len(ARG_REGS):
            emit2(st, "movq", ARG_REGS[i2], str(8 * i2) + "(%rsp)")
        else:
            emit2(st, "movq", str(tmp + 8 + 8 * (i2 - len(ARG_REGS))) + "(%rsp)", "%rax")
            emit2(st, "movq", "%rax", str(8 * i2) + "(%rsp)")
        i2 += 1
    any_fp_arg: int = 0
    i3: int = 0
    while i3 < n:
        if locs[i3][0] == 1:
            any_fp_arg = 1
        i3 += 1
    if any_fp_arg == 1:
        emit(st, "\tmovq " + str(tmp - 16) + "(%rsp), %rax")
        emit(st, "\ttestq %rax, %rax")
        emit(st, "\tje .Lshimskip" + str(fi))
        if fpad > 0:
            emit(st, "\tsubq $" + str(fpad) + ", %rsp")
        i4: int = 0
        while i4 < n:
            if locs[i4][0] == 1:
                emit(st, "\tmovq " + str(fpad + 8 * i4) + "(%rsp), %rdi")
                emit(st, "\tcall pa_dyn_unbox_f64")
                emit(st, "\tmovsd %xmm0, " + str(fpad + 8 * i4) + "(%rsp)")
            i4 += 1
        if fpad > 0:
            emit(st, "\taddq $" + str(fpad) + ", %rsp")
        emit(st, "\t.Lshimskip" + str(fi) + ":")
    emit(st, "\tmovq " + str(tmp - 24) + "(%rsp), %r10")
    sslot: int = 0
    i5: int = 0
    while i5 < n:
        fp: int = locs[i5][0]
        reg: int = locs[i5][1]
        off: int = locs[i5][2]
        if off >= 0:
            emit(st, "\tmovq " + str(8 * i5) + "(%rsp), %rax")
            emit(st, "\tmovq %rax, " + str(spill + 8 * sslot) + "(%rsp)")
            sslot += 1
        elif fp == 1:
            emit(st, "\tmovsd " + str(8 * i5) + "(%rsp), %xmm" + str(reg))
        else:
            emit(st, "\tmovq " + str(8 * i5) + "(%rsp), " + ARG_REGS[reg])
        i5 += 1
    if spill > 0:
        emit(st, "\taddq $" + str(spill) + ", %rsp")
        emit(st, "\t.cfi_def_cfa_offset " + str(8 + tmp - spill))
    emit(st, "\tcall .Lf" + str(fi))
    if spill > 0:
        emit(st, "\tsubq $" + str(spill) + ", %rsp")
        emit(st, "\t.cfi_def_cfa_offset " + str(8 + tmp))
    if is_fp_ty(f.ret) == 1:
        emit(st, "\tmovq " + str(tmp - 8) + "(%rsp), %r10")
        emit(st, "\ttestq %r10, %r10")
        emit(st, "\tje .Lshimraw" + str(fi))
        if fpad > 0:
            emit(st, "\tsubq $" + str(fpad) + ", %rsp")
        emit(st, "\tcall pa_any_from_f64")
        if fpad > 0:
            emit(st, "\taddq $" + str(fpad) + ", %rsp")
        emit(st, "\tjmp .Lshimdone" + str(fi))
        emit(st, "\t.Lshimraw" + str(fi) + ":")
        emit(st, "\tmovq %xmm0, %rax")
        emit(st, "\t.Lshimdone" + str(fi) + ":")
    else:
        emit(st, "\tmovq " + str(tmp - 32) + "(%rsp), %r10")
        emit(st, "\ttestq %r10, %r10")
        emit(st, "\tje .Lshimrawret" + str(fi))
        emit(st, "\tmovq %rax, %rdi")
        if fpad > 0:
            emit(st, "\tsubq $" + str(fpad) + ", %rsp")
        emit(st, "\tcall pa_any_to_f64")
        if fpad > 0:
            emit(st, "\taddq $" + str(fpad) + ", %rsp")
        emit(st, "\tmovq %xmm0, %rax")
        emit(st, "\t.Lshimrawret" + str(fi) + ":")
    emit(st, "\taddq $" + str(tmp) + ", %rsp")
    emit(st, "\t.cfi_def_cfa_offset 8")
    emit(st, "\tret")
    emit(st, "\t.cfi_endproc")


def emit_eh_tables(st: EmitState) -> None:
    # stage0 backend/eh_emit.cpp emit_eh_lsda / emit_eh_dwref：所有函数的
    # .gcc_except_table + 每个 TU 一份 DW.ref 间接指针槽（text 发完之后）。
    # 本子集只走「catch-all 形态」：ttype=0x9b + TType null 项 + filter=1。
    n: int = 0
    while n < len(st.eh_plan_func):
        fsym: str = st.eh_plan_func[n]
        nstr: str = str(n)
        emit(st, "")
        emit(st, "# ---- LSDA " + nstr + "：catch-all 形态（ttype=0x9b + TType null 项 + filter=1） ----")
        emit(st, "\t.section .gcc_except_table,\"a\",@progbits")
        emit(st, "\t.align 4")
        emit(st, ".LLSDA" + nstr + ":")
        emit(st, "\t.byte 0xff")
        emit(st, "\t.byte 0x9b")
        emit(st, "\t.uleb128 .LLSDATT" + nstr + "-.LLSDATTD" + nstr)
        emit(st, ".LLSDATTD" + nstr + ":")
        emit(st, "\t.byte 0x1")
        emit(st, "\t.uleb128 .LLSDACSE" + nstr + "-.LLSDACSB" + nstr)
        emit(st, ".LLSDACSB" + nstr + ":")
        k: int = 0
        beg: list[str] = st.eh_plan_beg[n]
        end: list[str] = st.eh_plan_end[n]
        lp: list[str] = st.eh_plan_lp[n]
        while k < len(beg):
            emit(st, "\t.uleb128 " + beg[k] + "-" + fsym)
            emit(st, "\t.uleb128 " + end[k] + "-" + beg[k])
            emit(st, "\t.uleb128 " + lp[k] + "-" + fsym)
            # ABI：action 字段是 action 表内 1 起的字节偏移，不是记录序号；
            # 每条记录 (filter=1,next=0) 固定 2 字节 ⇒ 第 k 条偏移 = 2k+1。
            emit(st, "\t.uleb128 " + str(2 * k + 1))
            k += 1
        emit(st, ".LLSDACSE" + nstr + ":")
        k = 0
        while k < len(beg):
            emit(st, "\t.byte 0x01")
            emit(st, "\t.byte 0x00")
            k += 1
        emit(st, "\t.align 4")
        emit(st, "\t.long 0")
        emit(st, ".LLSDATT" + nstr + ":")
        n += 1
    if len(st.eh_plan_func) > 0:
        emit(st, "")
        emit(st, "# ---- personality 间接指针槽（0x9b 要求；每个 TU 只发一次）----")
        emit(st, "\t.section .data.rel.local,\"aw\",@progbits")
        emit(st, "\t.align 8")
        emit(st, "DW.ref.pa_personality:")
        emit(st, "\t.quad pa_personality")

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
        nb: int = len(u_utf8(s))
        emit(st, q(str(nb)))
        hv: int = str_hash(s)
        if nb > 7:
            emit(st, q("0x" + hex64(hv)[2:]))
        else:
            emit(st, "\t.quad 0")
        emit(st, q(".Lstr" + str(i) + "_c"))
        emit(st, q("0x" + hex64(hv)[2:]))
        emit(st, ".Lstr" + str(i) + "_c:")
        emit(st, "\t.ascii \"" + asm_escape_bytes(s) + "\"")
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
    # R34：类元数据（vtable/MRO/own_slots/dunder 槽/named 表）在 roots 之后、
    # 闭包池之前（backend/codegen.cpp 同一位置）。
    if len(m.cls_names) > 0:
        emit(st, "\t.section .data.rel.ro,\"aw\",@progbits")
        emit_class_meta(m, st)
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
    if len(m.cls_names) > 0:
        emit_class_dtors(m, st)
    for f in m.funcs:
        emit_func(st, m, f)
    i = 0
    while i < len(m.funcs):
        emit_closure_shim(st, m.funcs[i], i)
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
    if len(m.cls_names) == 0 and module_has_unknown_vreg(m) == 0:
        emit(st, "\tcall pa_disable_unknown_index")
    emit(st, "\tleaq .Lstrtab(%rip), %rdi")
    emit(st, "\tmovq $" + str(len(m.strings)) + ", %rsi")
    emit(st, "\tcall pa_register_literals")
    emit(st, "\tcall pa_static_strs_init")
    if m.has_named_classes == 1:
        emit(st, "\tleaq .Lvtnamesreg(%rip), %rdi")
        emit(st, "\tcall pa_dyn_register_meta")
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
    emit_eh_tables(st)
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
    build_class_meta(m, src)
    while len(CLASS_TYPE_NAMES) > 0:
        CLASS_TYPE_NAMES.pop()
    i: int = 0
    while i < len(m.cls_names):
        CLASS_TYPE_NAMES.append(m.cls_names[i])
        i += 1
    if len(m.funcs) == 0:
        fail("no functions in IR")
    for f in m.funcs:
        analyze_func(m, f)
    lines: list[str] = emit_module(m)
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


sys.exit(main())
