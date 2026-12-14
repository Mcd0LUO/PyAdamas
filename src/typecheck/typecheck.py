# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：typecheck.py —— selfhost/typecheck.py 第 1/5 段（原行 1-1070，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：typecheck.py → tc_decl.py → tc_stmt.py → tc_expr.py → tc_main.py（L4/L5 拼合层模块）（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# selfhost/typecheck.py —— 自举类型检查第一步（R29，pa）
#
# 输入：parser.py 的裸 AST（不做 desugar / 不做 dataclass 展开）；
# 输出：与 stage0 `build/lead/pyadamas check` 对齐的 pass/fail 口径：
#   通过  → stdout 打印 ok，退出码 0
#   错误  → stderr 打印 "<path>:<line>:1: error: <msg>" + "1 error"，退出码 1
#   解析失败（我们的 parser 不支持/语法错）→ 退出码 1（stage0 check 同样非 0）。
#
# 子集范围（显式标注 + 局部单态推断）：int/bool/str/float/bytes/none/list/dict/tuple/set/range/file；
# 标注函数调用（位置/关键字/仅位置/kwonly/默认值/参数类型）、二元/一元/比较、if/while/for、
# 赋值/annassign/augassign/del/return、list/dict 字面量与下标、内建 print/len/range/int 等、
# 内建标量/容器方法表、缺失 return 分析、undefined name。
# 遇到无法建模的语义（class 方法体、with-as、lambda、推导式、装饰器、cimport/struct、
# 泛型/定宽类型、cimport 等）一律「保守放行」（返回 unknown、不检查），保证正例不误报。
#
# 用法: typecheck.py <file.py>

import sys
from parser import Lexer, Parser, Node, Group, Tok, ArgRec


class Ty:
    k: str
    elems: list[Ty]
    locked: int
    lit: int
    lit_ok: int
    is_lit: int
    lit_s: str
    clsname: str
    bwidth: int
    def __init__(self, k: str) -> None:
        self.k = k
        self.elems = []
        self.locked = 0
        self.lit = 0
        self.lit_ok = 0
        self.is_lit = 0
        self.lit_s = ''
        self.clsname = ''
        self.bwidth = 0


def t_unknown() -> Ty:
    return Ty('unknown')


def t_inst(name: str) -> Ty:
    t: Ty = Ty('class')
    t.clsname = name
    return t


def t_classobj(name: str) -> Ty:
    t: Ty = Ty('classobj')
    t.clsname = name
    return t


def t_struct(name: str) -> Ty:
    t: Ty = Ty('struct')
    t.clsname = name
    return t

def t_scalar(k: str) -> Ty:
    return Ty(k)

def t_list(e: Ty) -> Ty:
    t: Ty = Ty('list')
    t.elems.append(e)
    return t

def t_dict(kk: Ty, vv: Ty) -> Ty:
    t: Ty = Ty('dict')
    t.elems.append(kk)
    t.elems.append(vv)
    return t

def t_tuple(items: list[Ty]) -> Ty:
    t: Ty = Ty('tuple')
    t.elems = items
    return t

def t_set(e: Ty) -> Ty:
    t: Ty = Ty('set')
    t.elems.append(e)
    return t

def t_union(items: list[Ty]) -> Ty:
    t: Ty = Ty('union')
    t.elems = items
    return t


def t_ann(t: Ty) -> Ty:
    t.locked = 1
    return t


def ty_name(t: Ty) -> str:
    if t.k == 'none':
        return 'None'
    if t.k == 'unknown':
        return 'unknown'
    if t.k == 'list':
        return 'list[' + ty_name(t.elems[0]) + ']'
    if t.k == 'set':
        return 'set[' + ty_name(t.elems[0]) + ']'
    if t.k == 'dict':
        return 'dict[' + ty_name(t.elems[0]) + ', ' + ty_name(t.elems[1]) + ']'
    if t.k == 'tuple':
        parts: list[str] = []
        for e in t.elems:
            parts.append(ty_name(e))
        return 'tuple[' + ', '.join(parts) + ']'
    if t.k == 'union':
        parts2: list[str] = []
        for e2 in t.elems:
            parts2.append(ty_name(e2))
        return ' | '.join(parts2)
    if t.k == 'class' or t.k == 'classobj' or t.k == 'struct':
        if t.clsname != '':
            return t.clsname
        return t.k
    return t.k


def fixed_low(k: str) -> int:
    if k == 'i8':
        return -128
    if k == 'u8':
        return 0
    if k == 'i16':
        return -32768
    if k == 'u16':
        return 0
    if k == 'i32':
        return -2147483648
    if k == 'u32':
        return 0
    if k == 'i64':
        return -9223372036854775807
    return 0


def fixed_high(k: str) -> int:
    if k == 'i8':
        return 127
    if k == 'u8':
        return 255
    if k == 'i16':
        return 32767
    if k == 'u16':
        return 65535
    if k == 'i32':
        return 2147483647
    if k == 'u32':
        return 4294967295
    if k == 'i64':
        return 9223372036854775807
    return 999999999999999


def assignable(dst: Ty, src: Ty) -> int:
    if dst.k == 'unknown' or src.k == 'unknown':
        return 1
    if dst.k == 'union':
        for m in dst.elems:
            if assignable(m, src) == 1:
                return 1
        return 0
    if src.k == 'union':
        for m2 in src.elems:
            if assignable(dst, m2) == 1:
                return 1
        return 0
    if src.k == 'int' and src.lit_s != '':
        # 超出 int64 的字面量（但仍 <= u64）：只有 big/u64 上下文能消费它；
        # 定宽整数做区间判定；其余上下文（int/float/容器/...）都报 too large。
        if dst.k == 'unknown' or dst.k == 'big' or dst.k == 'u64':
            return 1
        if dst.k == 'f32' or dst.k == 'f64':
            return 1
        if is_ext_kind(dst.k) == 1:
            if lit_in_range(src.lit_s, dst.k) == 0:
                return 1
            return 0
        return 0
    if dst.k == 'float':
        if src.k == 'int' or src.k == 'bool':
            return 1
    if dst.k == 'int':
        if src.k == 'bool':
            return 1
    if dst.k == 'class' and src.k == 'class':
        return 1
    if dst.k == 'struct' and src.k == 'struct':
        if dst.clsname == src.clsname or dst.clsname == '' or src.clsname == '':
            return 1
        return 0
    if dst.k == 'exc' and src.k == 'exc':
        return 1
    if dst.k == 'list':
        if src.k != 'list':
            return 0
        return assignable(dst.elems[0], src.elems[0])
    if dst.k == 'set':
        if src.k != 'set':
            return 0
        return assignable(dst.elems[0], src.elems[0])
    if dst.k == 'dict':
        if src.k != 'dict':
            return 0
        if assignable(dst.elems[0], src.elems[0]) == 0:
            return 0
        return assignable(dst.elems[1], src.elems[1])
    if dst.k == 'big':
        if src.k == 'big' or src.k == 'int' or src.k == 'bool' or is_ext_kind(src.k) == 1:
            return 1
        return 0
    if is_ext_kind(dst.k) == 1:
        if dst.k == 'u64' and src.k == 'int' and src.is_lit == 1 and src.lit_ok == 1:
            return 1
        if dst.k == src.k:
            return 1
        if dst.k == 'f32' or dst.k == 'f64':
            if src.k == 'int' or src.k == 'float' or src.k == 'bool':
                return 1
            return 0
        if src.k == 'int':
            if src.is_lit == 1:
                if src.lit_ok == 1:
                    if src.lit >= fixed_low(dst.k) and src.lit <= fixed_high(dst.k):
                        return 1
                    return 0
                # 大整数字面量（>18 位）不解析数值，交给 stage0；保守放行。
                return 1
            return 0
        return 0
    if is_ext_kind(src.k) == 1:
        # 定宽/大整数 → 普通 int/float：保守放行（std 转换由 stage0 检查）。
        if dst.k == 'int' or dst.k == 'float' or dst.k == 'big':
            return 1
        return 0
    if dst.k == 'tuple':
        if src.k != 'tuple':
            return 0
        if len(dst.elems) == 0 or len(src.elems) == 0:
            return 1
        for te in dst.elems:
            if te.k == 'unknown':
                return 1
        for te2 in src.elems:
            if te2.k == 'unknown':
                return 1
        if len(dst.elems) != len(src.elems):
            return 0
        i: int = 0
        while i < len(dst.elems):
            if assignable(dst.elems[i], src.elems[i]) == 0:
                return 0
            i += 1
        return 1
    if dst.k == src.k:
        return 1
    return 0


def join_ty(a: Ty, b: Ty) -> Ty:
    if a.k == 'unknown' or b.k == 'unknown':
        return t_unknown()
    if a.k == 'union' or b.k == 'union':
        return t_unknown()
    if a.k == b.k:
        if a.k == 'list':
            return t_list(join_ty(a.elems[0], b.elems[0]))
        if a.k == 'set':
            return t_set(join_ty(a.elems[0], b.elems[0]))
        if a.k == 'dict':
            return t_dict(join_ty(a.elems[0], b.elems[0]), join_ty(a.elems[1], b.elems[1]))
        if a.k == 'tuple':
            if len(a.elems) != len(b.elems):
                return t_unknown()
            items: list[Ty] = []
            i: int = 0
            while i < len(a.elems):
                items.append(join_ty(a.elems[i], b.elems[i]))
                i += 1
            return t_tuple(items)
        return a
    if a.k == 'float' or b.k == 'float':
        if is_num_kind(a.k) == 1 and is_num_kind(b.k) == 1:
            return Ty('float')
        return t_unknown()
    if a.k == 'int' or b.k == 'int':
        if is_num_kind(a.k) == 1 and is_num_kind(b.k) == 1:
            return Ty('int')
        return t_unknown()
    if a.k == 'bool' and b.k == 'bool':
        return t_scalar('bool')
    return t_unknown()


def is_num_kind(k: str) -> int:
    if k == 'int' or k == 'bool' or k == 'float':
        return 1
    return 0


def ty_has_hole(t: Ty) -> int:
    # 标注里的「裸容器洞」近似：容器元素为 unknown（stage0 的 fresh_hole 在自举
    # 侧不可区分，这里按 unknown 元素过近似；仅用于 return 的 float 存储检查）。
    if t.k == 'list' or t.k == 'set':
        if len(t.elems) == 0:
            return 0
        if t.elems[0].k == 'unknown':
            return 1
        return ty_has_hole(t.elems[0])
    if t.k == 'dict':
        if len(t.elems) < 2:
            return 0
        if t.elems[0].k == 'unknown' or t.elems[1].k == 'unknown':
            return 1
        if ty_has_hole(t.elems[0]) == 1 or ty_has_hole(t.elems[1]) == 1:
            return 1
        return 0
    if t.k == 'tuple':
        if len(t.elems) == 0:
            return 0
        for e in t.elems:
            if e.k == 'unknown' or ty_has_hole(e) == 1:
                return 1
        return 0
    if t.k == 'union':
        for e2 in t.elems:
            if ty_has_hole(e2) == 1:
                return 1
        return 0
    return 0

def ret_slot_mismatch(want: Ty, got: Ty, depth: int) -> int:
    # stage0 return_slot_mismatch 的对应：嵌套槽位（depth>0）里 float 与非 float
    # 不能互转（int 字面量进 float 存储槽会把整型位模式当 double 读）。
    if depth > 6 or want.k == 'unknown' or got.k == 'unknown':
        return 0
    if depth > 0:
        wf: int = 0
        gf: int = 0
        if want.k == 'float':
            wf = 1
        if got.k == 'float':
            gf = 1
        if wf != gf:
            return 1
    if want.k != got.k:
        return 0
    if want.k == 'list' or want.k == 'set':
        if len(want.elems) == 0 or len(got.elems) == 0:
            return 0
        return ret_slot_mismatch(want.elems[0], got.elems[0], depth + 1)
    if want.k == 'dict':
        if len(want.elems) < 2 or len(got.elems) < 2:
            return 0
        if ret_slot_mismatch(want.elems[0], got.elems[0], depth + 1) == 1:
            return 1
        return ret_slot_mismatch(want.elems[1], got.elems[1], depth + 1)
    if want.k == 'tuple':
        if len(want.elems) != len(got.elems):
            return 0
        i: int = 0
        while i < len(want.elems):
            if ret_slot_mismatch(want.elems[i], got.elems[i], depth + 1) == 1:
                return 1
            i += 1
        return 0
    return 0

def is_int_kind(k: str) -> int:
    if k == 'int' or k == 'bool':
        return 1
    return 0


def is_ext_kind(k: str) -> int:
    # 定宽/大整数：本子集不建模其算术，遇到就保守放行。
    if k == 'big' or k == 'i8' or k == 'i16' or k == 'i32' or k == 'i64':
        return 1
    if k == 'u8' or k == 'u16' or k == 'u32' or k == 'u64':
        return 1
    if k == 'f32' or k == 'f64':
        return 1
    return 0


def is_duck(k: str) -> int:
    # 类实例/类对象/结构体/异常值：本子集不建模其 dunder，遇到一律保守放行。
    if k == 'class' or k == 'classobj' or k == 'struct' or k == 'exc':
        return 1
    if k == 'cfunc' or k == 'cmod' or k == 'gen':
        return 1
    return 0


def harg(head: str) -> str:
    p: int = head.find('(')
    e: int = head.rfind(')')
    if p < 0 or e <= p:
        return ''
    return head[p + 1:e]


def strip_zeros(s: str) -> str:
    i: int = 0
    while i < len(s) - 1 and s[i] == '0':
        i += 1
    return s[i:]


def cmp_dec(a: str, b: str) -> int:
    # 非负十进制数字串比较：返回 -1/0/1。
    aa: str = strip_zeros(a)
    bb: str = strip_zeros(b)
    if len(aa) < len(bb):
        return -1
    if len(aa) > len(bb):
        return 1
    i: int = 0
    while i < len(aa):
        ca: int = ord(aa[i])
        cb: int = ord(bb[i])
        if ca < cb:
            return -1
        if ca > cb:
            return 1
        i += 1
    return 0


def lit_in_range(digits: str, k: str) -> int:
    # 字面量（十进制数字串）是否落在定宽整数类型的取值范围内。
    if k == 'u8':
        return cmp_dec(digits, '255')
    if k == 'u16':
        return cmp_dec(digits, '65535')
    if k == 'u32':
        return cmp_dec(digits, '4294967295')
    if k == 'u64':
        return cmp_dec(digits, '18446744073709551615')
    if k == 'i8':
        return cmp_dec(digits, '127')
    if k == 'i16':
        return cmp_dec(digits, '32767')
    if k == 'i32':
        return cmp_dec(digits, '2147483647')
    if k == 'i64':
        return cmp_dec(digits, '9223372036854775807')
    return -1


def strip_async_name(s: str) -> str:
    if s.endswith(' async'):
        return s[:len(s) - 6]
    return s


class Var:
    name: str
    ty: Ty
    decl_ty: Ty
    declared: int
    decl_line: int
    deleted: int
    dynamic: int
    def __init__(self, name: str) -> None:
        self.name = name
        self.ty = t_unknown()
        self.decl_ty = t_unknown()
        self.declared = 0
        self.decl_line = 0
        self.deleted = 0
        self.dynamic = 0


class FieldInfo:
    name: str
    ty: Ty
    def __init__(self) -> None:
        self.name = ''
        self.ty = t_unknown()


class MethodInfo:
    name: str
    sig: FuncSig
    kind: str
    owner: str
    def __init__(self) -> None:
        self.name = ''
        self.sig = FuncSig()
        self.kind = 'inst'
        self.owner = ''


class ClassInfo:
    name: str
    fields: list[FieldInfo]
    methods: list[MethodInfo]
    bases: list[str]
    unknown_base: int
    has_init: int
    init_sig: FuncSig
    is_enum: int
    is_dc: int
    has_getattr: int
    dynamic: list[str]
    class_attrs: list[str]
    uncertain: int
    def __init__(self) -> None:
        self.name = ''
        self.fields = []
        self.methods = []
        self.bases = []
        self.unknown_base = 0
        self.has_init = 0
        self.init_sig = FuncSig()
        self.is_enum = 0
        self.is_dc = 0
        self.has_getattr = 0
        self.dynamic = []
        self.class_attrs = []
        self.uncertain = 0


class StructInfo:
    name: str
    fields: list[FieldInfo]
    def __init__(self) -> None:
        self.name = ''
        self.fields = []


class CFuncInfo:
    name: str
    sig: FuncSig
    def __init__(self) -> None:
        self.name = ''
        self.sig = FuncSig()


class NarrowSave:
    var: Var
    old: Ty
    def __init__(self) -> None:
        self.var = Var('')
        self.old = t_unknown()


class FuncSig:
    name: str
    pos_names: list[str]
    pos_tys: list[Ty]
    pos_defs: list[int]
    pos_deff: list[int]
    posonly: int
    kw_names: list[str]
    kw_tys: list[Ty]
    kw_defs: list[int]
    kw_deff: list[int]
    has_vararg: int
    vararg_ty: Ty
    has_kwarg: int
    kwarg_ty: Ty
    has_ret: int
    ret: Ty
    line: int
    def __init__(self) -> None:
        self.name = ''
        self.pos_names = []
        self.pos_tys = []
        self.pos_defs = []
        # R31：默认值字面量是否为 float（stage0 的 default_lit float 证据；
        # 用于未标注形参推断与 override float 槽检查）。
        self.pos_deff = []
        self.posonly = 0
        self.kw_names = []
        self.kw_tys = []
        self.kw_defs = []
        self.kw_deff = []
        self.has_vararg = 0
        self.vararg_ty = t_unknown()
        self.has_kwarg = 0
        self.kwarg_ty = t_unknown()
        self.has_ret = 0
        self.ret = t_unknown()
        self.line = 0


def ann_ty(n: Node) -> Ty:
    if n.kind == 'LEAF':
        if n.head.startswith('Name('):
            nm: str = harg(n.head)
            if nm == 'int':
                return Ty('int')
            if nm == 'bool':
                return Ty('bool')
            if nm == 'str':
                return Ty('str')
            if nm == 'float':
                return Ty('float')
            if nm == 'bytes':
                return Ty('bytes')
            if nm == 'file':
                # 内建文件类型（stage0 的 file）：open() 返回、file 形参标注。
                return Ty('file')
            if nm == 'list':
                return t_ann(t_list(t_unknown()))
            if nm == 'dict':
                return t_ann(t_dict(t_unknown(), t_unknown()))
            if nm == 'tuple':
                return t_ann(t_tuple([]))
            if nm == 'set':
                return t_ann(t_set(t_unknown()))
            if is_ext_kind(nm) == 1 or nm == 'big':
                return Ty(nm)
            return t_unknown()
        if n.head == 'Constant(None)':
            return Ty('none')
        return t_unknown()
    if n.kind == 'BIN':
        op: str = harg(n.head)
        if op == '|':
            items: list[Ty] = []
            li: Ty = ann_ty(n.kids[0])
            if li.k == 'union':
                for e in li.elems:
                    items.append(e)
            else:
                items.append(li)
            ri: Ty = ann_ty(n.kids[1])
            if ri.k == 'union':
                for e2 in ri.elems:
                    items.append(e2)
            else:
                items.append(ri)
            return t_union(items)
        if n.head == 'Subscript':
            base: Node = n.kids[0]
            idx: Node = n.kids[1]
            bn: str = ''
            if base.kind == 'LEAF' and base.head.startswith('Name('):
                bn = harg(base.head)
            if bn == 'list':
                return t_ann(t_list(ann_ty(idx)))
            if bn == 'set':
                return t_ann(t_set(ann_ty(idx)))
            if bn == 'frozenset':
                return t_ann(t_set(ann_ty(idx)))
            if bn == 'dict':
                if idx.kind == 'SEQ' and idx.head == 'Tuple' and len(idx.kids) == 2:
                    return t_ann(t_dict(ann_ty(idx.kids[0]), ann_ty(idx.kids[1])))
                return t_ann(t_dict(t_unknown(), t_unknown()))
            if bn == 'tuple':
                if idx.kind == 'SEQ' and idx.head == 'Tuple':
                    items2: list[Ty] = []
                    for kk in idx.kids:
                        items2.append(ann_ty(kk))
                    return t_ann(t_tuple(items2))
                return t_ann(t_tuple([]))
            if bn == 'Optional':
                inner: Ty = ann_ty(idx)
                return t_union([inner, Ty('none')])
            if bn == 'Generator' or bn == 'AsyncGenerator':
                gt: Ty = Ty('gen')
                if idx.kind == 'SEQ' and idx.head == 'Tuple':
                    for gk in idx.kids:
                        gt.elems.append(ann_ty(gk))
                else:
                    gt.elems.append(ann_ty(idx))
                    gt.elems.append(t_unknown())
                    gt.elems.append(t_unknown())
                return gt
            return t_unknown()
        return t_unknown()
    if n.kind == 'SEQ' and n.head == 'Tuple':
        its: list[Ty] = []
        for c in n.kids:
            its.append(ann_ty(c))
        return t_tuple(its)
    return t_unknown()


# ────────── R31: match 模式解析（parser 记录的 case 模式 token 文本 → 轻量模式树） ──────────
# parser.parse_match 把每个 case 的模式 token 文本用空格连接存进 Node.patterns；
# 这里重新 lex 后做模式语义检查（__match_args__/OR 绑定名/映射重复键）。dump 不读这些字段。

class Pat:
    kind: str
    name: str
    kids: list[Pat]
    keys: list[str]
    npos: int
    def __init__(self) -> None:
        self.kind = ''
        self.name = ''
        self.kids = []
        self.keys = []
        self.npos = 0

def pat_lit_kind(k: str) -> int:
    if k == 'INT' or k == 'INTU64' or k == 'INTBIG' or k == 'FLOAT' or k == 'COMPLEX':
        return 1
    if k == 'STRING' or k == 'FSTRING' or k == 'TSTRING' or k == 'BYTES':
        return 1
    if k == 'True' or k == 'False' or k == 'None':
        return 1
    return 0

def pat_tokens(src: str) -> list[Tok]:
    toks: list[Tok] = Lexer(src + chr(10)).run()
    out: list[Tok] = []
    for t in toks:
        k: str = t.kind
        if k == 'NEWLINE' or k == 'INDENT' or k == 'DEDENT' or k == 'END' or k == ';':
            continue
        out.append(t)
    return out

def pat_uniq(items: list[str]) -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(items):
        if str_list_has(out, items[i]) == 0:
            out.append(items[i])
        i += 1
    return out

def pat_set_eq(a: list[str], b: list[str]) -> int:
    if len(a) != len(b):
        return 0
    i: int = 0
    while i < len(a):
        if str_list_has(b, a[i]) == 0:
            return 0
        i += 1
    return 1

class PatParser:
    toks: list[Tok]
    pos: int
    def __init__(self, toks: list[Tok]) -> None:
        self.toks = toks
        self.pos = 0
    def cur(self) -> Tok:
        if self.pos < len(self.toks):
            return self.toks[self.pos]
        t: Tok = Tok()
        t.kind = 'END'
        return t
    def pk(self, off: int) -> Tok:
        idx: int = self.pos + off
        if idx < len(self.toks):
            return self.toks[idx]
        t2: Tok = Tok()
        t2.kind = 'END'
        return t2
    def at(self, kind: str) -> int:
        if self.cur().kind == kind:
            return 1
        return 0
    def adv(self) -> Tok:
        t: Tok = self.cur()
        self.pos += 1
        return t
    def eat(self, kind: str) -> int:
        if self.at(kind) == 1:
            self.adv()
            return 1
        return 0
    def parse_pat(self) -> Pat:
        p: Pat = self.parse_or()
        if self.at('as') == 1:
            self.adv()
            nm: str = self.adv().text
            a: Pat = Pat()
            a.kind = 'as'
            a.name = nm
            a.kids.append(p)
            return a
        return p
    def parse_or(self) -> Pat:
        p: Pat = self.parse_closed()
        if self.at('|') == 0:
            return p
        alts: list[Pat] = [p]
        while self.eat('|') == 1:
            alts.append(self.parse_closed())
        o: Pat = Pat()
        o.kind = 'or'
        o.kids = alts
        return o
    def skip_lit_tail(self) -> None:
        while self.at('+') == 1 or self.at('-') == 1:
            nk: str = self.pk(1).kind
            if nk == 'INT' or nk == 'INTU64' or nk == 'INTBIG' or nk == 'FLOAT' or nk == 'COMPLEX':
                self.adv()
                self.adv()
            else:
                break
    def parse_closed(self) -> Pat:
        t: Tok = self.cur()
        k: str = t.kind
        if k == '[':
            return self.parse_seq(']')
        if k == '(':
            return self.parse_seq(')')
        if k == '{':
            return self.parse_map()
        if k == '*':
            self.adv()
            p: Pat = Pat()
            p.kind = 'star'
            p.name = self.adv().text
            return p
        if k == '**':
            self.adv()
            p2: Pat = Pat()
            p2.kind = 'dstar'
            p2.name = self.adv().text
            return p2
        if k == '-':
            self.adv()
            inner: Pat = self.parse_closed()
            pl: Pat = Pat()
            pl.kind = 'lit'
            return pl
        if pat_lit_kind(k) == 1:
            self.adv()
            self.skip_lit_tail()
            p3: Pat = Pat()
            p3.kind = 'lit'
            return p3
        if k == 'NAME':
            nm: str = self.adv().text
            if self.at('.') == 1:
                while self.eat('.') == 1:
                    nm = nm + '.' + self.adv().text
                if self.at('(') == 1:
                    return self.parse_class(nm)
                pv: Pat = Pat()
                pv.kind = 'value'
                pv.name = nm
                return pv
            if self.at('(') == 1:
                return self.parse_class(nm)
            pc: Pat = Pat()
            if nm == '_':
                pc.kind = 'wild'
            else:
                pc.kind = 'capture'
                pc.name = nm
            return pc
        self.adv()
        pu: Pat = Pat()
        pu.kind = 'unknown'
        return pu
    def parse_seq(self, close: str) -> Pat:
        self.adv()
        p: Pat = Pat()
        p.kind = 'seq'
        trailing: int = 0
        count: int = 0
        while self.at(close) == 0:
            if self.at('END') == 1:
                raise ValueError('unterminated sequence pattern')
            p.kids.append(self.parse_pat())
            count += 1
            if self.eat(',') == 1:
                trailing = 1
                continue
            trailing = 0
            break
        if self.at(close) == 0:
            raise ValueError('unterminated sequence pattern')
        self.adv()
        if close == ')' and count == 1 and trailing == 0:
            return p.kids[0]
        return p
    def parse_map(self) -> Pat:
        self.adv()
        p: Pat = Pat()
        p.kind = 'map'
        while self.at('}') == 0:
            if self.at('END') == 1:
                raise ValueError('unterminated mapping pattern')
            if self.at('**') == 1:
                self.adv()
                p.name = self.adv().text
            else:
                key: str = ''
                depth: int = 0
                while True:
                    kk: str = self.cur().kind
                    if depth == 0 and kk == ':':
                        break
                    if kk == 'END':
                        raise ValueError('bad mapping key')
                    if kk == '(' or kk == '[' or kk == '{':
                        depth += 1
                    elif kk == ')' or kk == ']' or kk == '}':
                        depth -= 1
                    key += self.adv().text
                self.adv()
                p.keys.append(key)
                p.kids.append(self.parse_pat())
            if self.eat(',') == 0:
                break
        if self.at('}') == 0:
            raise ValueError('unterminated mapping pattern')
        self.adv()
        return p
    def parse_class(self, name: str) -> Pat:
        self.adv()
        p: Pat = Pat()
        p.kind = 'class'
        p.name = name
        while self.at(')') == 0:
            if self.at('END') == 1:
                raise ValueError('unterminated class pattern')
            if self.cur().kind == 'NAME' and self.pk(1).kind == '=':
                self.adv()
                self.adv()
                p.kids.append(self.parse_pat())
            else:
                p.kids.append(self.parse_pat())
                p.npos += 1
            if self.eat(',') == 0:
                break
        if self.at(')') == 0:
            raise ValueError('unterminated class pattern')
        self.adv()
        return p

def pat_names(p: Pat, out: list[str]) -> None:
    k: str = p.kind
    if k == 'capture':
        if len(p.name) > 0 and p.name != '_':
            out.append(p.name)
        return
    if k == 'as':
        if len(p.name) > 0 and p.name != '_':
            out.append(p.name)
        for kid in p.kids:
            pat_names(kid, out)
        return
    if k == 'seq' or k == 'or':
        for kid2 in p.kids:
            pat_names(kid2, out)
        return
    if k == 'map':
        for kid3 in p.kids:
            pat_names(kid3, out)
        if len(p.name) > 0 and p.name != '_':
            out.append(p.name)
        return
    if k == 'class':
        for kid4 in p.kids:
            pat_names(kid4, out)
        return
    if k == 'star' or k == 'dstar':
        if len(p.name) > 0 and p.name != '_':
            out.append(p.name)
        return

def str_list_idx(items: list[str], s: str) -> int:
    i: int = 0
    while i < len(items):
        if items[i] == s:
            return i
        i += 1
    return -1

# ────────── R31: 未标注形参/返回的单态推断（stage0 infer 的最小子集） ──────────
# 规则与 stage0 对齐：未标注形参按调用点实参字面量回填（单态）；同一形参同时出现
# float 与非 float 证据时报错（float 槽与整型槽 ABI 不同，不能混用）。省略实参时
# 默认字面量也是证据；None 默认值记 omitted_none，之后出现 float 实参报同一错误。
# 未标注返回类型只在「所有调用点实参都是字面量 + 函数体返回表达式可静态定型 +
# 最后一条语句必然终止」时回填，保证不引入新的误报。

class InferredParam:
    name: str
    annotated: int
    has_default: int
    default_ty: Ty
    state: str
    other_ty: Ty
    other_multi: int
    def __init__(self) -> None:
        self.name = ''
        self.annotated = 0
        self.has_default = 0
        self.default_ty = t_unknown()
        self.state = ''
        self.other_ty = t_unknown()
        self.other_multi = 0

class UntypedFn:
    name: str
    node: Node
    params: list[InferredParam]
    ncalls: int
    all_calls_typed: int
    filled: int
    ret_ty: Ty
    def __init__(self) -> None:
        self.name = ''
        self.node = Node()
        self.params = []
        self.ncalls = 0
        self.all_calls_typed = 1
        self.filled = 0
        self.ret_ty = t_unknown()

def infer_find(fns: list[UntypedFn], name: str) -> UntypedFn:
    for f in fns:
        if f.name == name:
            return f
    return UntypedFn()

def infer_param_idx(fn: UntypedFn, name: str) -> int:
    i: int = 0
    while i < len(fn.params):
        if fn.params[i].name == name:
            return i
        i += 1
    return -1

def infer_lit_ty(n: Node) -> Ty:
    k: str = n.kind
    if k == 'LEAF':
        h: str = n.head
        if h.startswith('Constant('):
            if len(n.labels) > 0 and n.labels[0] == 'float':
                return Ty('float')
            inner: str = harg(h)
            if inner == 'True' or inner == 'False':
                return Ty('bool')
            if inner == 'None':
                return Ty('none')
            if inner.startswith('b' + chr(34)) or inner.startswith('b' + chr(39)):
                return Ty('bytes')
            if inner.startswith(chr(34)) or inner.startswith(chr(39)):
                return Ty('str')
            if inner.startswith('big ') or inner.endswith('u64'):
                return Ty('int')
            if inner.endswith('j'):
                return t_unknown()
            if inner.find('.') >= 0 or inner.find('e') >= 0 or inner.find('E') >= 0:
                return Ty('float')
            return Ty('int')
        return t_unknown()
    if k == 'BIN':
        if n.head == 'UnaryOp(-)' or n.head == 'UnaryOp(+)':
            if len(n.kids) > 0:
                it: Ty = infer_lit_ty(n.kids[0])
                if it.k == 'int' or it.k == 'float' or it.k == 'bool':
                    return it
            return t_unknown()
        return t_unknown()
    return t_unknown()

