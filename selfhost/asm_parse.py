# ── R39-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_parse.py —— R39 从 selfhost/asm.py 拆出的第 1/4 段（按原文件行序切分，无逻辑改动）。
# 顺序契约：asm_parse.py → asm_analysis.py → asm_emit.py → asm.py（各 harness 用显式文件列表 cat，禁止 glob 排序）。
# 职责：IR 文本 dump 解析 + 源文件扫描（parse_ir / parse_ir_source / 类字段扫描）。
# 注意：本文件不是独立程序；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R39-SPLIT-HEADER 结束 ──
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
        # R39 G10：big 字面量十进制池（IR dump 不含该表，canonical 路径由
        # lower_big_pool() 在进程内传入；ir 模式为空 → const.big fail-closed）。
        self.bigs: list[str] = []
        # IR dump 的 global 行带类型（big 判定需要；stage0 mentions_big 口径）。
        self.global_tys: list[str] = []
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
                   mpn: list[str], mpa: list[str],
                   lpn: list[str], lpa: list[str]) -> str:
    i: int = 0
    while i < len(mpn):
        if mpn[i] == t:
            return "@" + mpa[i]
        i += 1
    # R41 G21：方法局部名（顺序文本扫描；未知类型记 ""）。
    i = 0
    while i < len(lpn):
        if lpn[i] == t:
            if lpa[i] == "":
                return ""
            return lpa[i]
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
                 mpn: list[str], mpa: list[str],
                 lpn: list[str], lpa: list[str], ctx: str) -> str:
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
                                     mpa, lpn, lpa)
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
        ty1: str = imp_src_lookup(t, flds, ftys, imp_names, imp_tys, mpn, mpa,
                                  lpn, lpa)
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
                               imp_tys, mpn, mpa, lpn, lpa, ctx)
        rt: str = imp_src_type(t[opi + 1:], cls_all, flds, ftys, imp_names,
                               imp_tys, mpn, mpa, lpn, lpa, ctx)
        op: str = t[opi:opi + 1]
        if op == "+" and lt == "str" and rt == "str":
            return "str"
        if (lt == "int" or lt == "bool") and (rt == "int" or rt == "bool"):
            return "int"
        fail("implicit field " + ctx + " binop types not modeled: " + t)
    fail("implicit field " + ctx + " initializer type not modeled: " + t)
    return ""


def imp_src_ann_type_safe(ann: str, cls_all: list[str]) -> str:
    # 局部变量注解的安全解码：不支持的形态返回 ""（只有该局部名参与隐式
    # 字段定型时才在 imp_src_type 里 fail-closed），不在这里报错。
    t: str = strip_ws(ann)
    if imp_src_ann_ok(t, cls_all) == 1:
        return t
    return ""


def imp_src_rhs_ty_safe(rhs: str, cls_all: list[str], flds: list[str],
                        ftys: list[str], imp_names: list[str],
                        imp_tys: list[str], mpn: list[str], mpa: list[str],
                        lpn: list[str], lpa: list[str]) -> str:
    # 局部名赋值的静态类型（最小文本推断；推不出返回 ""，不报错）。
    t: str = strip_ws(rhs)
    if len(t) == 0:
        return ""
    if t == "True" or t == "False":
        return "bool"
    if t == "None":
        return ""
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
            ty0: str = imp_src_lookup(at, flds, ftys, imp_names, imp_tys,
                                     mpn, mpa, lpn, lpa)
            if len(ty0) > 0 and ty0[0] == "@":
                return imp_src_ann_type_safe(ty0[1:], cls_all)
            return ty0
        return ""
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
        ty1: str = imp_src_lookup(t, flds, ftys, imp_names, imp_tys, mpn,
                                  mpa, lpn, lpa)
        if len(ty1) > 0 and ty1[0] == "@":
            return imp_src_ann_type_safe(ty1[1:], cls_all)
        return ty1
    # 顶层二元运算：数值 → int，str + str → str（推不出返回 ""）。
    opi: int = imp_src_find_op(t)
    if opi > 0:
        lt: str = imp_src_rhs_ty_safe(t[:opi], cls_all, flds, ftys, imp_names,
                                      imp_tys, mpn, mpa, lpn, lpa)
        rt: str = imp_src_rhs_ty_safe(t[opi + 1:], cls_all, flds, ftys,
                                      imp_names, imp_tys, mpn, mpa, lpn, lpa)
        op: str = t[opi:opi + 1]
        if op == "+" and lt == "str" and rt == "str":
            return "str"
        if (lt == "int" or lt == "bool") and (rt == "int" or rt == "bool"):
            return "int"
        return ""
    return ""


def imp_src_local_add(lpn: list[str], lpa: list[str], nm: str, ty: str) -> None:
    i: int = 0
    while i < len(lpn):
        if lpn[i] == nm:
            if lpa[i] != ty:
                lpa[i] = ""
            return
        i += 1
    lpn.append(nm)
    lpa.append(ty)


def imp_src_local_line(rest2: str, cls_all: list[str], flds: list[str],
                       ftys: list[str], imp_names: list[str],
                       imp_tys: list[str], mpn: list[str], mpa: list[str],
                       lpn: list[str], lpa: list[str]) -> None:
    # R41 G21：方法体局部名类型（供 self.x = 局部名 的文本扫描定型）。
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
    if imp_src_ident_ok(lhs) == 0:
        return
    ty: str = ""
    if len(annt) > 0:
        ty = imp_src_ann_type_safe(annt, cls_all)
    else:
        ty = imp_src_rhs_ty_safe(strip_ws(rest2[e + 1:]), cls_all, flds,
                                 ftys, imp_names, imp_tys, mpn, mpa, lpn,
                                 lpa)
    imp_src_local_add(lpn, lpa, lhs, ty)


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
                      mpn: list[str], mpa: list[str],
                      lpn: list[str], lpa: list[str]) -> None:
    if rest2[0:5] != "self.":
        imp_src_local_line(rest2, cls_all, flds, ftys, imp_names, imp_tys,
                           mpn, mpa, lpn, lpa)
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
                          mpn, mpa, lpn, lpa, ctx)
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
            lpn: list[str] = []
            lpa: list[str] = []
            body_ind: int = -1
            # R41 G21：@dataclass 类在 stage0 typecheck 里被合成 __init__（本
            # lowering 同样只合成 __init__），源码文本里看不到——补进方法表。
            is_dc: int = 0
            qdc: int = i - 1
            while qdc >= 0:
                prev: str = strip_ws(lines[qdc])
                if len(prev) == 0 or prev[0] == "#":
                    qdc -= 1
                    continue
                if prev == "@dataclass" or prev == "@dataclasses.dataclass":
                    is_dc = 1
                break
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
                                      mpn, mpa, lpn, lpa)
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
                    lpn = []
                    lpa = []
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
            if is_dc == 1:
                hdc: int = 0
                mq: int = 0
                while mq < len(mths):
                    if mths[mq] == "__init__":
                        hdc = 1
                    mq += 1
                if hdc == 0:
                    mths.append("__init__")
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
    elif op == "const.big":
        # '%N = const.big #K'（R39 G10）：K 指向 lower 的 big 十进制池。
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
    globals_tys: list[str] = []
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
            gty: list[str] = []
            globals_tys.append(toks[4] if len(toks) > 4 else "")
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
    m.global_tys = globals_tys
    m.cls_names = cls_names
    m.cls_nfields = cls_nfields
    m.cls_vtables = cls_vtables
    return m


