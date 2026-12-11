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

def builtin_names() -> list[str]:
    names: list[str] = []
    names.append('sizeof')
    names.append('alignof')
    names.append('offsetof')
    names.append('addr')
    names.append('len_bytes')
    names.append('cast_big')
    names.append('cast_int')
    names.append('cast_i8')
    names.append('cast_i16')
    names.append('cast_i32')
    names.append('cast_i64')
    names.append('cast_u8')
    names.append('cast_u16')
    names.append('cast_u32')
    names.append('cast_u64')
    names.append('cast_f32')
    names.append('cast_f64')
    names.append('exit')
    names.append('join')
    names.append('sleep')
    names.append('yield_now')
    names.append('make_chan')
    names.append('buffer')
    names.append('buffer_i8')
    names.append('buffer_i16')
    names.append('buffer_i32')
    names.append('buffer_i64')
    names.append('buffer_u8')
    names.append('buffer_u16')
    names.append('buffer_u32')
    names.append('buffer_u64')
    names.append('buffer_f32')
    names.append('buffer_f64')
    names.append('unknown')
    names.append('ptr')
    names.append('cptr')
    names.append('i8')
    names.append('i16')
    names.append('i32')
    names.append('i64')
    names.append('u8')
    names.append('u16')
    names.append('u32')
    names.append('u64')
    names.append('f32')
    names.append('f64')
    names.append('big')
    names.append('print')
    names.append('len')
    names.append('range')
    names.append('int')
    names.append('float')
    names.append('str')
    names.append('bool')
    names.append('bytes')
    names.append('abs')
    names.append('min')
    names.append('max')
    names.append('sum')
    names.append('sorted')
    names.append('reversed')
    names.append('enumerate')
    names.append('zip')
    names.append('map')
    names.append('filter')
    names.append('open')
    names.append('input')
    names.append('ord')
    names.append('chr')
    names.append('round')
    names.append('repr')
    names.append('ascii')
    names.append('hex')
    names.append('bin')
    names.append('oct')
    names.append('divmod')
    names.append('pow')
    names.append('isinstance')
    names.append('issubclass')
    names.append('type')
    names.append('id')
    names.append('hash')
    names.append('callable')
    names.append('iter')
    names.append('next')
    names.append('any')
    names.append('all')
    names.append('getattr')
    names.append('setattr')
    names.append('hasattr')
    names.append('delattr')
    names.append('super')
    names.append('staticmethod')
    names.append('classmethod')
    names.append('property')
    names.append('format')
    names.append('slice')
    names.append('vars')
    names.append('dir')
    names.append('globals')
    names.append('locals')
    names.append('memoryview')
    names.append('bytearray')
    names.append('complex')
    names.append('object')
    names.append('frozenset')
    names.append('dict')
    names.append('list')
    names.append('tuple')
    names.append('set')
    names.append('NotImplemented')
    names.append('Ellipsis')
    names.append('Exception')
    names.append('BaseException')
    names.append('ValueError')
    names.append('TypeError')
    names.append('KeyError')
    names.append('IndexError')
    names.append('ZeroDivisionError')
    names.append('RuntimeError')
    names.append('StopIteration')
    names.append('NotImplementedError')
    names.append('OSError')
    names.append('IOError')
    names.append('AssertionError')
    names.append('ArithmeticError')
    names.append('OverflowError')
    names.append('AttributeError')
    names.append('NameError')
    names.append('UnboundLocalError')
    names.append('FileNotFoundError')
    names.append('PermissionError')
    names.append('IsADirectoryError')
    names.append('TimeoutError')
    names.append('ConnectionError')
    names.append('ImportError')
    names.append('ModuleNotFoundError')
    names.append('MemoryError')
    names.append('RecursionError')
    names.append('UnicodeDecodeError')
    names.append('UnicodeEncodeError')
    names.append('KeyboardInterrupt')
    names.append('SystemExit')
    names.append('GeneratorExit')
    names.append('BufferError')
    names.append('BlockingIOError')
    names.append('ChildProcessError')
    names.append('BrokenPipeError')
    names.append('EOFError')
    names.append('LookupError')
    names.append('SyntaxError')
    names.append('IndentationError')
    names.append('TabError')
    names.append('UnicodeError')
    names.append('Warning')
    names.append('DeprecationWarning')
    names.append('UserWarning')
    return names


def special_names() -> list[str]:
    out: list[str] = []
    out.append('__name__')
    out.append('__file__')
    out.append('__doc__')
    out.append('__builtins__')
    out.append('__package__')
    out.append('__spec__')
    out.append('__loader__')
    out.append('__annotations__')
    out.append('__all__')
    out.append('__qualname__')
    out.append('__module__')
    out.append('__class__')
    out.append('__dict__')
    return out


def list_has(items: list[str], s: str) -> int:
    for x in items:
        if x == s:
            return 1
    return 0


def str_list_has(items: list[str], s: str) -> int:
    i: int = 0
    while i < len(items):
        if items[i] == s:
            return 1
        i += 1
    return 0


def first_kid_of(n: Node, label: str) -> Node:
    for g in n.groups:
        if g.label == label and len(g.kids) > 0:
            return g.kids[0]
    return Node()


class Checker:
    path: str
    err_seen: int
    err_line: int
    err_msg: str
    scopes: list[list[Var]]
    funcs: list[FuncSig]
    class_names: list[str]
    star_import: int
    loop_depth: int
    in_function: int
    lenient_undef: int
    cur_line: int
    cur_sig: FuncSig
    has_cur_sig: int
    builtins: list[str]
    specials: list[str]
    block_dels: list[list[Var]]
    cur_async: int
    classes: list[ClassInfo]
    structs: list[StructInfo]
    struct_names: list[str]
    lenient_attr: int
    lenient_none: int
    narrow_stack: list[NarrowSave]
    cmod_mods: list[str]
    cmod_funcs: list[list[CFuncInfo]]
    def __init__(self, path: str) -> None:
        self.path = path
        self.err_seen = 0
        self.err_line = 0
        self.err_msg = ''
        self.scopes = []
        self.funcs = []
        self.class_names = []
        self.star_import = 0
        self.loop_depth = 0
        self.in_function = 0
        self.lenient_undef = 0
        self.cur_line = 0
        self.cur_sig = FuncSig()
        self.has_cur_sig = 0
        self.builtins = builtin_names()
        self.specials = special_names()
        self.block_dels = []
        self.cur_async = 0
        self.classes = []
        self.structs = []
        self.struct_names = []
        self.lenient_attr = 0
        self.lenient_none = 0
        self.narrow_stack = []
        self.cmod_mods = []
        self.cmod_funcs = []

    def fail(self, line: int, msg: str) -> None:
        if self.err_seen == 0:
            self.err_seen = 1
            self.err_line = line
            self.err_msg = msg
        raise ValueError('__tc__')

    def cur_scope(self) -> list[Var]:
        return self.scopes[len(self.scopes) - 1]

    def find_in(self, sc: list[Var], name: str) -> Var:
        i: int = len(sc) - 1
        while i >= 0:
            if sc[i].name == name:
                return sc[i]
            i -= 1
        return Var('')

    def find_var(self, name: str) -> Var:
        si: int = len(self.scopes) - 1
        while si >= 0:
            v: Var = self.find_in(self.scopes[si], name)
            if v.name != '':
                return v
            si -= 1
        return Var('')

    def bind_scope(self, name: str, ty: Ty) -> None:
        sc: list[Var] = self.cur_scope()
        v: Var = self.find_in(sc, name)
        if v.name != '':
            v.ty = ty
            v.deleted = 0
            return
        nv: Var = Var(name)
        nv.ty = ty
        sc.append(nv)

    def bind_param(self, name: str, ty: Ty) -> None:
        self.bind_scope(name, ty)
        sc: list[Var] = self.cur_scope()
        v: Var = self.find_in(sc, name)
        if v.name != '' and ty.k == 'unknown':
            v.dynamic = 1

    def check_block(self, stmts: list[Node]) -> None:
        self.block_dels.append([])
        mark: int = len(self.narrow_stack)
        i: int = 0
        while i < len(stmts):
            st: Node = stmts[i]
            self.check_stmt(st)
            if st.kind == 'BIN' and st.head == 'Assert' and len(st.kids) > 0:
                self.narrow_cond(st.kids[0], 1)
            i += 1
        self.restore_narrow(mark)
        dl: list[Var] = self.block_dels.pop()
        for v in dl:
            v.deleted = 0

    def find_func(self, name: str) -> FuncSig:
        for f in self.funcs:
            if f.name == name:
                return f
        return FuncSig()

    # ────────── 模块收集 ──────────
    def check_module(self, mod: Node) -> None:
        sc0: list[Var] = []
        self.scopes.append(sc0)
        self.collect_module(mod.kids)
        self.collect_targets(mod.kids)
        for cn in self.class_names:
            vc: Var = self.find_var(cn)
            if vc.name != '':
                vc.ty = t_classobj(cn)
        for sn in self.struct_names:
            vs: Var = self.find_var(sn)
            if vs.name != '':
                vs.ty = t_classobj(sn)
        self.build_types(mod.kids)
        self.infer_untyped(mod.kids)
        self.check_block(mod.kids)
        self.scopes.pop()

    def collect_module(self, stmts: list[Node]) -> None:
        for st in stmts:
            k: str = st.kind
            if k == 'FUNCDEF':
                nm: str = strip_async_name(harg(st.head))
                self.bind_scope(nm, t_unknown())
                decorated: int = 0
                if len(st.groups) > 0 and st.groups[0].label == 'decorator:':
                    decorated = 1
                if decorated == 0:
                    sig: FuncSig = self.parse_sig(st)
                    self.funcs.append(sig)
                for gb in st.groups:
                    if gb.label == 'body:':
                        self.scan_globals(gb.kids)
            elif k == 'CLASSDEF':
                nm2: str = harg(st.head)
                self.class_names.append(nm2)
                self.bind_scope(nm2, t_unknown())
            elif k == 'STRUCTDEF':
                nm3: str = harg(st.head)
                self.struct_names.append(nm3)
                self.bind_scope(nm3, t_unknown())
            elif k == 'LEAF':
                if st.head.startswith('Import ') or st.head.startswith('ImportFrom(') or st.head.startswith('CImport '):
                    self.register_import(st)
            elif k == 'IF' or k == 'WHILE' or k == 'FOR' or k == 'TRY' or k == 'WITH' or k == 'MATCH':
                if k == 'MATCH':
                    # match 的 case 模式名被 parser 丢弃（dump 只保留 guard/body），
                    # 静态上无法知道绑定了哪些名字；抑制 undefined name 误报。
                    self.star_import = 1
                for g in st.groups:
                    if g.label == 'body:' or g.label == 'orelse:' or g.label.startswith('except ') or g.label == 'finally:' or g.label == '':
                        self.collect_module(g.kids)

    def register_import(self, st: Node) -> None:
        h: str = st.head
        if h.startswith('CImport '):
            # cimport 模块导出名（结构体类型名、C 函数/变量）不在本文件里声明，
            # 静态上不可枚举；按「通配导入」处理：抑制 undefined name 误报。
            self.star_import = 1
            rest0: str = h[8:]
            for p0 in rest0.split(','):
                item0: str = p0
                if len(item0) > 0 and item0[0] == ' ':
                    item0 = item0[1:]
                if len(item0) == 0:
                    continue
                ap0: int = item0.find(' as ')
                alias: str = item0
                modname: str = item0
                if ap0 >= 0:
                    alias = item0[ap0 + 4:]
                    modname = item0[:ap0]
                else:
                    dp0: int = item0.find('.')
                    if dp0 >= 0:
                        alias = item0[:dp0]
                        modname = item0
                ct: Ty = Ty('cmod')
                ct.clsname = modname
                self.bind_scope(alias, ct)
                self.load_cmod(modname, st.line)
            return
        if h.startswith('ImportFrom('):
            mod: str = harg(h)
            for nm in st.labels:
                if nm == '*':
                    self.star_import = 1
                else:
                    pos: int = nm.find(' as ')
                    bindnm: str = nm
                    if pos >= 0:
                        bindnm = nm[pos + 4:]
                    if mod == 'c':
                        # from c import X：C 库免写直调（无声明可查，只做保守检查）。
                        self.bind_scope(bindnm, Ty('cfunc'))
                    else:
                        # io.StringIO/BytesIO 是 stage0 内建类（构造函数产出实例，
                        # 不能进 file 形参）；这里按类对象建模，其余导入名保守放行。
                        if mod == 'io' and (bindnm == 'StringIO' or bindnm == 'BytesIO'):
                            self.bind_scope(bindnm, t_classobj(bindnm))
                        else:
                            self.bind_scope(bindnm, t_unknown())
            return
        rest: str = h[h.find(' ') + 1:]
        parts: list[str] = rest.split(',')
        for p in parts:
            item: str = p
            if len(item) > 0 and item[0] == ' ':
                item = item[1:]
            if len(item) == 0:
                continue
            ap: int = item.find(' as ')
            if ap >= 0:
                mt1: Ty = Ty('module')
                mt1.clsname = item[:ap]
                self.bind_scope(item[ap + 4:], mt1)
            else:
                dp: int = item.find('.')
                if dp >= 0:
                    mt2: Ty = Ty('module')
                    mt2.clsname = item
                    self.bind_scope(item[:dp], mt2)
                else:
                    mt3: Ty = Ty('module')
                    mt3.clsname = item
                    self.bind_scope(item, mt3)

    # ────────── 类 / 结构体模型（R30） ──────────
    def src_dir(self) -> str:
        i: int = len(self.path) - 1
        while i >= 0 and self.path[i] != '/':
            i -= 1
        if i < 0:
            return '.'
        return self.path[:i]

    def find_cfunc(self, modname: str, name: str) -> CFuncInfo:
        i: int = 0
        while i < len(self.cmod_mods):
            if self.cmod_mods[i] == modname:
                for fi in self.cmod_funcs[i]:
                    if fi.name == name:
                        return fi
                return CFuncInfo()
            i += 1
        return CFuncInfo()

    def cmod_has_func(self, modname: str, name: str) -> int:
        if self.find_cfunc(modname, name).name != '':
            return 1
        return 0

    def c_type_name(self, nm: str, cnames: list[str], copaque: list[int]) -> Ty:
        if nm == 'int' or nm == 'long' or nm == 'int64' or nm == 'ssize_t':
            return Ty('int')
        if nm == 'float' or nm == 'double' or nm == 'float64':
            return Ty('float')
        if nm == 'bool':
            return Ty('bool')
        if nm == 'str':
            return Ty('str')
        if nm == 'bytes':
            return Ty('bytes')
        if nm == 'char' or nm == 'int8' or nm == 'ichar':
            return Ty('i8')
        if nm == 'uchar' or nm == 'uint8' or nm == 'unsigned char':
            return Ty('u8')
        if nm == 'short' or nm == 'int16':
            return Ty('i16')
        if nm == 'ushort' or nm == 'uint16':
            return Ty('u16')
        if nm == 'int32':
            return Ty('i32')
        if nm == 'uint32' or nm == 'uint':
            return Ty('u32')
        if nm == 'uint64' or nm == 'ulong' or nm == 'size_t' or nm == 'usize':
            return Ty('u64')
        if nm == 'float32':
            return Ty('f32')
        if nm == 'ptr':
            return Ty('cptr')
        if nm == 'Callable':
            return Ty('ccb')
        if nm == 'None' or nm == 'void':
            return Ty('none')
        if nm == 'unknown' or nm == 'object':
            return t_unknown()
        i2: int = 0
        while i2 < len(cnames):
            if cnames[i2] == nm:
                if copaque[i2] == 1:
                    return Ty('copaque')
                return Ty('cstruct')
            i2 += 1
        return t_unknown()

    def c_ann_ty(self, n: Node, cnames: list[str], copaque: list[int]) -> Ty:
        if n.kind == 'LEAF':
            if n.head.startswith('Name('):
                return self.c_type_name(harg(n.head), cnames, copaque)
            if n.head == 'Constant(None)':
                return Ty('none')
            return t_unknown()
        if n.kind == 'BIN' and n.head == 'Subscript' and len(n.kids) >= 2:
            base: Node = n.kids[0]
            idx: Node = n.kids[1]
            bn: str = ''
            if base.kind == 'LEAF' and base.head.startswith('Name('):
                bn = harg(base.head)
            if bn == 'ptr':
                cp: Ty = Ty('cptr')
                cp.elems.append(self.c_ann_ty(idx, cnames, copaque))
                return cp
            if bn == 'Optional':
                return t_union([self.c_ann_ty(idx, cnames, copaque), Ty('none')])
            if bn == 'Callable':
                return Ty('ccb')
            return Ty('carray')
        return t_unknown()

    def c_parse_sig(self, st: Node, cnames: list[str], copaque: list[int]) -> FuncSig:
        sig: FuncSig = FuncSig()
        sig.name = strip_async_name(harg(st.head))
        sig.line = st.line
        entries: list[str] = []
        for p in st.params.split(' '):
            if len(p) > 0:
                entries.append(p)
        anns: list[Node] = st.pannot
        kinds: list[str] = st.labels
        di: int = 0
        ki: int = 0
        i: int = 0
        while i < len(entries):
            e: str = entries[i]
            kind: str = ''
            if i < len(kinds):
                kind = kinds[i]
            an: Node = Node()
            if i < len(anns):
                an = anns[i]
            ty: Ty = self.c_ann_ty(an, cnames, copaque)
            if e.endswith('/'):
                sig.pos_names.append(e[:len(e) - 1])
                sig.pos_tys.append(ty)
                sig.pos_defs.append(0)
                sig.posonly += 1
            elif e.startswith('**'):
                sig.has_kwarg = 1
                sig.kwarg_ty = ty
            elif e.startswith('*'):
                sig.has_vararg = 1
                sig.vararg_ty = ty
            elif kind == 'kw' or kind == 'kwd':
                sig.kw_names.append(e)
                sig.kw_tys.append(ty)
                if kind == 'kwd':
                    sig.kw_defs.append(1)
                else:
                    sig.kw_defs.append(0)
            else:
                pe: str = e
                marker: int = e.find(':<annot>')
                if marker >= 0:
                    pe = e[:marker]
                sig.pos_names.append(pe)
                sig.pos_tys.append(ty)
                if kind == 'posd':
                    sig.pos_defs.append(1)
                else:
                    sig.pos_defs.append(0)
            i += 1
        for g in st.groups:
            if g.label == 'returns:' and len(g.kids) > 0:
                sig.has_ret = 1
                sig.ret = self.c_ann_ty(g.kids[0], cnames, copaque)
        return sig

    def load_cmod(self, modname: str, line: int) -> None:
        if modname == '':
            return
        i: int = 0
        while i < len(self.cmod_mods):
            if self.cmod_mods[i] == modname:
                return
            i += 1
        funcs: list[CFuncInfo] = []
        p: str = self.src_dir() + '/' + modname + '.cpya'
        src: str = ''
        try:
            f = open(p, 'r')
            src = f.read()
            f.close()
        except OSError as e:
            self.cmod_mods.append(modname)
            self.cmod_funcs.append(funcs)
            return
        mod: Node = Node()
        try:
            mod = Parser(Lexer(src).run()).parse()
        except ValueError as e2:
            self.cmod_mods.append(modname)
            self.cmod_funcs.append(funcs)
            return
        cnames: list[str] = []
        copaque: list[int] = []
        for st in mod.kids:
            if st.kind != 'CLASSDEF':
                continue
            cn: str = harg(st.head)
            body: list[Node] = []
            for g in st.groups:
                if g.label == 'body:':
                    body = g.kids
            opq: int = 1
            for bst in body:
                if bst.kind == 'LABELED' and bst.head == 'AnnAssign':
                    opq = 0
            cnames.append(cn)
            copaque.append(opq)
        for st2 in mod.kids:
            if st2.kind != 'CLASSDEF':
                continue
            body2: list[Node] = []
            for g2 in st2.groups:
                if g2.label == 'body:':
                    body2 = g2.kids
            for bst2 in body2:
                if bst2.kind != 'LABELED' or bst2.head != 'AnnAssign':
                    continue
                ann: Node = first_kid_of(bst2, 'annotation:')
                ft: Ty = self.c_ann_ty(ann, cnames, copaque)
                if ft.k == 'str' or ft.k == 'bytes' or ft.k == 'copaque':
                    self.fail(line, "unsupported struct field type")
        for st3 in mod.kids:
            if st3.kind != 'FUNCDEF':
                continue
            sig: FuncSig = self.c_parse_sig(st3, cnames, copaque)
            fi: CFuncInfo = CFuncInfo()
            fi.name = sig.name
            fi.sig = sig
            for pty in sig.pos_tys:
                if pty.k == 'copaque':
                    self.fail(line, "opaque and cannot be passed by value")
            for pty2 in sig.kw_tys:
                if pty2.k == 'copaque':
                    self.fail(line, "opaque and cannot be passed by value")
            if sig.ret.k == 'copaque':
                self.fail(line, "opaque and cannot be passed by value")
            funcs.append(fi)
        self.cmod_mods.append(modname)
        self.cmod_funcs.append(funcs)

    def c_scalar_kind(self, k: str) -> str:
        if k == 'int' or k == 'bool':
            return 'i64'
        if k == 'float':
            return 'f64'
        if is_ext_kind(k) == 1:
            return k
        if k == 'str' or k == 'bytes':
            return k
        return ''

    def c_kind_width(self, k: str) -> int:
        if k == 'int' or k == 'u64' or k == 'i64' or k == 'float' or k == 'f64':
            return 8
        if k == 'i32' or k == 'u32' or k == 'f32':
            return 4
        if k == 'i16' or k == 'u16':
            return 2
        if k == 'i8' or k == 'u8' or k == 'bool':
            return 1
        return 8

    def check_c_arg(self, pname: str, pt: Ty, at: Ty, line: int) -> None:
        if pt.k == 'unknown' or at.k == 'unknown':
            return
        if pt.k == 'cptr':
            if len(pt.elems) > 0:
                el: Ty = pt.elems[0]
                if at.k == 'list':
                    if el.k == 'copaque' or el.k == 'cstruct':
                        self.fail(line, "expects an opaque C pointer")
                    if len(at.elems) > 0:
                        ae: Ty = at.elems[0]
                        if ae.k != 'unknown' and el.k != 'unknown':
                            if self.c_scalar_kind(ae.k) != self.c_scalar_kind(el.k):
                                self.fail(line, "argument " + q(pname) + " expects list[" + ty_name(el) + "] for 'ptr[" + ty_name(el) + "]'")
                if at.k == 'buffer':
                    if at.bwidth != 0 and at.bwidth != self.c_kind_width(el.k):
                        self.fail(line, "cannot take this buffer")
            return
        if pt.k == 'ccb':
            if at.k == 'none' or at.k == 'int' or at.k == 'float' or at.k == 'bool' or at.k == 'str' or at.k == 'bytes':
                self.fail(line, "callback " + q(pname) + " expects a function")
            if at.k == 'list' or at.k == 'dict' or at.k == 'set' or at.k == 'tuple':
                self.fail(line, "callback " + q(pname) + " expects a function")
            return
        if pt.k == 'copaque' or pt.k == 'cstruct' or pt.k == 'carray':
            return
        if pt.k == 'union':
            return
        if at.k == 'union':
            self.union_maybe_none(at, line)
            return
        if at.k == 'class' or at.k == 'classobj':
            return
        if assignable(pt, at) == 0:
            self.fail(line, "argument " + q(pname) + " expects " + q(ty_name(pt)) + ", got " + q(ty_name(at)))

    def check_module_call(self, modname: str, name: str, arg_tys: list[Ty], line: int) -> Ty:
        if modname == 'collections' and name == 'deque':
            if len(arg_tys) > 0 and arg_tys[0].k == 'list' and len(arg_tys[0].elems) > 0:
                if arg_tys[0].elems[0].k == 'float':
                    self.fail(line, "collections.deque does not support float elements")
            return Ty('deque')
        if modname == 'time':
            if name == 'localtime' or name == 'gmtime' or name == 'strptime':
                return Ty('structtime')
        return t_unknown()

    def check_cmod_call(self, modname: str, name: str, arg_tys: list[Ty], nkw: int, line: int) -> Ty:
        fi: CFuncInfo = self.find_cfunc(modname, name)
        if fi.name == '':
            return t_unknown()
        if nkw > 0:
            return t_unknown()
        sig: FuncSig = fi.sig
        i: int = 0
        while i < len(arg_tys) and i < len(sig.pos_tys):
            self.check_c_arg(sig.pos_names[i], sig.pos_tys[i], arg_tys[i], line)
            i += 1
        return sig.ret

    def find_class(self, name: str) -> ClassInfo:
        for c in self.classes:
            if c.name == name:
                return c
        return ClassInfo()

    def find_struct(self, name: str) -> StructInfo:
        for s in self.structs:
            if s.name == name:
                return s
        return StructInfo()

    def class_has_field(self, ci: ClassInfo, name: str) -> int:
        for f in ci.fields:
            if f.name == name:
                return 1
        return 0

    def class_field(self, ci: ClassInfo, name: str) -> FieldInfo:
        for f in ci.fields:
            if f.name == name:
                return f
        return FieldInfo()

    def class_has_method(self, ci: ClassInfo, name: str) -> int:
        for m in ci.methods:
            if m.name == name:
                return 1
        return 0

    def class_method(self, ci: ClassInfo, name: str) -> MethodInfo:
        for m in ci.methods:
            if m.name == name:
                return m
        return MethodInfo()

    def class_has_attr(self, ci: ClassInfo, name: str) -> int:
        if self.class_has_field(ci, name) == 1:
            return 1
        if self.class_has_method(ci, name) == 1:
            return 1
        for a in ci.class_attrs:
            if a == name:
                return 1
        for d in ci.dynamic:
            if d == name:
                return 1
        return 0

    def struct_has_field(self, si: StructInfo, name: str) -> int:
        for f in si.fields:
            if f.name == name:
                return 1
        return 0

    def build_types(self, stmts: list[Node]) -> None:
        for st in stmts:
            k: str = st.kind
            if k == 'CLASSDEF':
                self.collect_class(st)
            elif k == 'STRUCTDEF':
                self.collect_struct(st)
            elif k == 'IF' or k == 'WHILE' or k == 'FOR' or k == 'TRY' or k == 'WITH' or k == 'MATCH':
                for g in st.groups:
                    if g.label == 'body:' or g.label == 'orelse:' or g.label.startswith('except ') or g.label == 'finally:' or g.label == '':
                        self.build_types(g.kids)
        for ci in self.classes:
            self.merge_class(ci, 0)

    def merge_class(self, ci: ClassInfo, depth: int) -> None:
        if depth > 8:
            ci.uncertain = 1
            return
        for bn in ci.bases:
            bi: ClassInfo = self.find_class(bn)
            if bi.name == '':
                ci.unknown_base = 1
                continue
            self.merge_class(bi, depth + 1)
            for f in bi.fields:
                if self.class_has_field(ci, f.name) == 0:
                    nf: FieldInfo = FieldInfo()
                    nf.name = f.name
                    nf.ty = f.ty
                    ci.fields.append(nf)
            for m in bi.methods:
                if self.class_has_method(ci, m.name) == 0:
                    ci.methods.append(m)
            if ci.has_init == 0 and bi.has_init == 1:
                ci.has_init = 1
                ci.init_sig = bi.init_sig
            for dnm in bi.dynamic:
                if str_list_has(ci.dynamic, dnm) == 0:
                    ci.dynamic.append(dnm)
            for anm in bi.class_attrs:
                if str_list_has(ci.class_attrs, anm) == 0:
                    ci.class_attrs.append(anm)
            if bi.has_getattr == 1:
                ci.has_getattr = 1
            if bi.unknown_base == 1 or bi.uncertain == 1:
                ci.uncertain = 1

    def collect_class(self, st: Node) -> None:
        ci: ClassInfo = ClassInfo()
        ci.name = harg(st.head)
        for dec in st.decorators:
            dn: str = ''
            if dec.kind == 'LEAF' and dec.head.startswith('Name('):
                dn = harg(dec.head)
            elif dec.kind == 'CALL':
                for gd in dec.groups:
                    if gd.label == 'func:' and len(gd.kids) > 0:
                        fn: Node = gd.kids[0]
                        if fn.kind == 'LEAF' and fn.head.startswith('Name('):
                            dn = harg(fn.head)
            if dn == 'dataclass':
                ci.is_dc = 1
        for base in st.kids:
            if base.kind == 'LEAF' and base.head.startswith('Name('):
                bn: str = harg(base.head)
                if bn == 'object' or bn == 'Generic':
                    continue
                if bn == 'Enum' or bn == 'IntEnum' or bn == 'StrEnum' or bn == 'Flag' or bn == 'IntFlag':
                    ci.is_enum = 1
                else:
                    ci.bases.append(bn)
            else:
                ci.unknown_base = 1
        body: list[Node] = []
        for gb in st.groups:
            if gb.label == 'body:':
                body = gb.kids
        for bst in body:
            bk: str = bst.kind
            if bk == 'LEAF' and bst.head == 'Pass':
                continue
            if bk == 'FUNCDEF':
                mi: MethodInfo = MethodInfo()
                mi.name = strip_async_name(harg(bst.head))
                mi.sig = self.parse_sig(bst)
                mi.owner = ci.name
                if len(bst.groups) > 0 and bst.groups[0].label == 'decorator:':
                    for dnode in bst.groups[0].kids:
                        dn2: str = ''
                        if dnode.kind == 'LEAF' and dnode.head.startswith('Name('):
                            dn2 = harg(dnode.head)
                        if dn2 == 'staticmethod':
                            mi.kind = 'static'
                        elif dn2 == 'classmethod':
                            mi.kind = 'class'
                        elif dn2 == 'property':
                            mi.kind = 'prop'
                        else:
                            mi.kind = 'dyn'
                            ci.uncertain = 1
                ci.methods.append(mi)
                if mi.name == '__init__':
                    ci.has_init = 1
                    ci.init_sig = mi.sig
                if mi.name == '__getattr__' or mi.name == '__getattribute__':
                    ci.has_getattr = 1
                for gm in bst.groups:
                    if gm.label == 'body:':
                        for mst in gm.kids:
                            self.scan_self_writes(ci, mst)
            elif bk == 'LABELED':
                if bst.head == 'AnnAssign':
                    fld: FieldInfo = FieldInfo()
                    ft: Node = Node()
                    fname3: str = ''
                    for g3 in bst.groups:
                        if g3.label == 'target:' and len(g3.kids) > 0:
                            tn: Node = g3.kids[0]
                            if tn.kind == 'LEAF' and tn.head.startswith('Name('):
                                fname3 = harg(tn.head)
                            else:
                                ci.uncertain = 1
                        elif g3.label == 'annotation:' and len(g3.kids) > 0:
                            ft = g3.kids[0]
                    if fname3 != '' and self.class_has_field(ci, fname3) == 0:
                        fld.name = fname3
                        fld.ty = self.conv_ann(ft)
                        ci.fields.append(fld)
                elif bst.head == 'Assign':
                    for g4 in bst.groups:
                        if g4.label == 'target:':
                            for tk in g4.kids:
                                if tk.kind == 'LEAF' and tk.head.startswith('Name('):
                                    ci.class_attrs.append(harg(tk.head))
                                else:
                                    ci.uncertain = 1
                else:
                    ci.uncertain = 1
            else:
                ci.uncertain = 1
        self.classes.append(ci)

    def scan_self_writes(self, ci: ClassInfo, n: Node) -> None:
        if n.kind == 'FUNCDEF' or n.kind == 'CLASSDEF' or n.kind == 'LAMBDA':
            return
        if n.kind == 'LABELED' and (n.head == 'Assign' or n.head == 'AnnAssign'):
            for g in n.groups:
                if g.label == 'target:':
                    for t in g.kids:
                        self.collect_self_attrs(ci, t)
        if n.kind == 'CALL':
            for g2 in n.groups:
                if g2.label == 'func:' and len(g2.kids) > 0:
                    fn: Node = g2.kids[0]
                    if fn.kind == 'LEAF' and fn.head.startswith('Name('):
                        fnm: str = harg(fn.head)
                        if fnm == 'setattr' or fnm == 'delattr':
                            ci.uncertain = 1
        if n.kind == 'BIN' and n.head.startswith('Attribute('):
            an: str = harg(n.head)
            if an == '.__dict__':
                ci.uncertain = 1
        for g3 in n.groups:
            for kid in g3.kids:
                self.scan_self_writes(ci, kid)
        for kid2 in n.kids:
            self.scan_self_writes(ci, kid2)

    def collect_self_attrs(self, ci: ClassInfo, t: Node) -> None:
        if t.kind == 'BIN' and t.head.startswith('Attribute('):
            an: str = harg(t.head)
            if len(an) > 0 and an[0] == '.':
                an = an[1:]
            if len(t.kids) > 0:
                base: Node = t.kids[0]
                if base.kind == 'LEAF' and base.head.startswith('Name(') and harg(base.head) == 'self':
                    for d in ci.dynamic:
                        if d == an:
                            return
                    ci.dynamic.append(an)
                    return
            if an == '__dict__':
                ci.uncertain = 1
            return
        if t.kind == 'SEQ':
            for kid in t.kids:
                self.collect_self_attrs(ci, kid)

    def collect_struct(self, st: Node) -> None:
        si: StructInfo = StructInfo()
        si.name = harg(st.head)
        idx: int = 0
        for g in st.groups:
            if not g.label.startswith('field '):
                continue
            fnm: str = g.label[6:len(g.label) - 1]
            fnode: Node = Node()
            if len(g.kids) > 0:
                fnode = g.kids[0]
            fline: int = st.line + idx + 1
            idx += 1
            ft: Ty = t_unknown()
            if fnode.kind == 'LEAF' and fnode.head.startswith('Name('):
                nm: str = harg(fnode.head)
                if nm == 'int':
                    ft = Ty('int')
                elif nm == 'float':
                    ft = Ty('float')
                elif nm == 'bool':
                    ft = Ty('bool')
            if ft.k == 'unknown':
                self.fail(fline, "struct field type must be 'int', 'float' or 'bool'")
            if self.struct_has_field(si, fnm) == 1:
                self.fail(fline, "duplicate field '" + fnm + "' in struct '" + si.name + "'")
            fi: FieldInfo = FieldInfo()
            fi.name = fnm
            fi.ty = ft
            si.fields.append(fi)
        self.structs.append(si)

    # ────────── 注解里的本地类名 ──────────
    def conv_ann(self, n: Node) -> Ty:
        t: Ty = ann_ty(n)
        if t.k == 'union':
            out: list[Ty] = []
            self.fix_union_ann(n, out)
            return t_union(out)
        return self.fix_ann(t, n)

    def fix_union_ann(self, n: Node, out: list[Ty]) -> None:
        if n.kind == 'BIN' and harg(n.head) == '|' and len(n.kids) == 2:
            self.fix_union_ann(n.kids[0], out)
            self.fix_union_ann(n.kids[1], out)
            return
        if n.kind == 'BIN' and n.head == 'Subscript' and len(n.kids) > 1:
            base: Node = n.kids[0]
            if base.kind == 'LEAF' and base.head.startswith('Name(') and harg(base.head) == 'Optional':
                self.fix_union_ann(n.kids[1], out)
                out.append(Ty('none'))
                return
        out.append(self.fix_ann(ann_ty(n), n))

    def fix_ann(self, t: Ty, n: Node) -> Ty:
        if t.k == 'unknown':
            if n.kind == 'LEAF' and n.head.startswith('Name('):
                nm: str = harg(n.head)
                if self.find_class(nm).name != '':
                    return t_inst(nm)
                if str_list_has(self.class_names, nm) == 1:
                    return t_inst(nm)
                if self.find_struct(nm).name != '':
                    return t_struct(nm)
                if str_list_has(self.struct_names, nm) == 1:
                    return t_struct(nm)
            return t
        if t.k == 'list' or t.k == 'set':
            if len(t.elems) > 0 and n.kind == 'BIN' and n.head == 'Subscript' and len(n.kids) > 1:
                t.elems[0] = self.fix_ann(t.elems[0], n.kids[1])
            return t
        if t.k == 'dict':
            if len(t.elems) > 1 and n.kind == 'BIN' and n.head == 'Subscript' and len(n.kids) > 1:
                idx: Node = n.kids[1]
                if idx.kind == 'SEQ' and idx.head == 'Tuple' and len(idx.kids) == 2:
                    t.elems[0] = self.fix_ann(t.elems[0], idx.kids[0])
                    t.elems[1] = self.fix_ann(t.elems[1], idx.kids[1])
            return t
        if t.k == 'tuple':
            if n.kind == 'BIN' and n.head == 'Subscript' and len(n.kids) > 1:
                idx2: Node = n.kids[1]
                if idx2.kind == 'SEQ' and idx2.head == 'Tuple' and len(idx2.kids) == len(t.elems):
                    i: int = 0
                    while i < len(t.elems):
                        t.elems[i] = self.fix_ann(t.elems[i], idx2.kids[i])
                        i += 1
            return t
        return t



    def scan_globals(self, stmts: list[Node]) -> None:
        for st in stmts:
            if st.kind == 'LEAF' and st.head.startswith('Global '):
                rest: str = st.head[7:]
                for nm in rest.split(' '):
                    if len(nm) > 0:
                        self.bind_scope(nm, t_unknown())
            for g in st.groups:
                self.scan_globals(g.kids)
            if st.kind != 'FUNCDEF':
                self.scan_globals(st.kids)

    def collect_targets(self, stmts: list[Node]) -> None:
        for st in stmts:
            k: str = st.kind
            if k == 'LABELED':
                h: str = st.head
                if h == 'Assign' or h == 'AnnAssign':
                    for g in st.groups:
                        if g.label == 'target:':
                            for kid in g.kids:
                                nms: list[str] = []
                                self.target_names(kid, nms)
                                for nm in nms:
                                    self.bind_scope(nm, t_unknown())
                elif h.startswith('AugAssign('):
                    for g2 in st.groups:
                        if g2.label == 'target:':
                            for kid2 in g2.kids:
                                nms2: list[str] = []
                                self.target_names(kid2, nms2)
                                for nm2 in nms2:
                                    self.bind_scope(nm2, t_unknown())
            elif k == 'FOR':
                for g3 in st.groups:
                    if g3.label == 'target:':
                        for kid3 in g3.kids:
                            nms3: list[str] = []
                            self.target_names(kid3, nms3)
                            for nm3 in nms3:
                                self.bind_scope(nm3, t_unknown())
                    elif g3.label == 'body:' or g3.label == 'orelse:':
                        self.collect_targets(g3.kids)
            elif k == 'IF' or k == 'WHILE':
                for g4 in st.groups:
                    if g4.label == 'body:' or g4.label == 'orelse:':
                        self.collect_targets(g4.kids)
            elif k == 'TRY':
                for g5 in st.groups:
                    lab5: str = g5.label
                    if lab5.startswith('except ') and len(lab5) > 8 and lab5 != 'except :':
                        en: str = lab5[7:len(lab5) - 1]
                        if len(en) > 0:
                            self.bind_scope(en, t_unknown())
                    self.collect_targets(g5.kids)
                for ste2 in st.elsebody:
                    self.collect_targets([ste2])
            elif k == 'WITH' or k == 'MATCH':
                for g6 in st.groups:
                    self.collect_targets(g6.kids)
                for wnm in st.labels:
                    self.bind_scope(wnm, t_unknown())
            elif k == 'TRY':
                for ste in st.elsebody:
                    self.collect_targets([ste])
            elif k == 'FUNCDEF':
                nm4: str = strip_async_name(harg(st.head))
                self.bind_scope(nm4, t_unknown())
            elif k == 'CLASSDEF':
                self.bind_scope(harg(st.head), t_unknown())
            elif k == 'STRUCTDEF':
                self.bind_scope(harg(st.head), t_unknown())
            elif k == 'LEAF':
                if st.head.startswith('Import ') or st.head.startswith('ImportFrom(') or st.head.startswith('CImport '):
                    self.register_import(st)
            self.scan_walrus(st)

    def scan_walrus(self, n: Node) -> None:
        if n.kind == 'BIN' and n.head == 'NamedExpr':
            nms: list[str] = []
            if len(n.kids) > 0:
                self.target_names(n.kids[0], nms)
            for nmw in nms:
                self.bind_scope(nmw, t_unknown())
        if n.kind == 'LAMBDA':
            return
        for g in n.groups:
            for kid in g.kids:
                self.scan_walrus(kid)
        for kid2 in n.kids:
            self.scan_walrus(kid2)

    def target_names(self, n: Node, out: list[str]) -> None:
        if n.kind == 'LEAF' and n.head.startswith('Name('):
            out.append(harg(n.head))
            return
        if n.kind == 'SEQ' and (n.head == 'Tuple' or n.head == 'List'):
            for kid in n.kids:
                self.target_names(kid, out)
            return
        if n.kind == 'BIN' and n.head == 'Starred':
            if len(n.kids) > 0:
                self.target_names(n.kids[0], out)
            return
        if n.kind == 'BIN' and n.head == 'NamedExpr':
            if len(n.kids) > 0:
                self.target_names(n.kids[0], out)
            return

    def parse_sig(self, st: Node) -> FuncSig:
        sig: FuncSig = FuncSig()
        sig.name = strip_async_name(harg(st.head))
        sig.line = st.line
        entries: list[str] = []
        parts: list[str] = st.params.split(' ')
        for p in parts:
            if len(p) > 0:
                entries.append(p)
        anns: list[Node] = st.pannot
        kinds: list[str] = st.labels
        di: int = 0
        ki: int = 0
        i: int = 0
        while i < len(entries):
            e: str = entries[i]
            kind: str = ''
            if i < len(kinds):
                kind = kinds[i]
            an: Node = Node()
            if i < len(anns):
                an = anns[i]
            ty: Ty = self.conv_ann(an)
            if e.endswith('/'):
                pn: str = e[:len(e) - 1]
                sig.pos_names.append(pn)
                sig.pos_tys.append(ty)
                flag: int = 0
                if kind == 'posd':
                    sig.pos_defs.append(1)
                    if di < len(st.defaults):
                        if infer_lit_ty(st.defaults[di]).k == 'float':
                            flag = 1
                    di += 1
                else:
                    sig.pos_defs.append(0)
                sig.pos_deff.append(flag)
                sig.posonly += 1
            elif e.startswith('**'):
                sig.has_kwarg = 1
                sig.kwarg_ty = ty
            elif e.startswith('*'):
                sig.has_vararg = 1
                sig.vararg_ty = ty
            elif kind == 'kw' or kind == 'kwd':
                sig.kw_names.append(e)
                sig.kw_tys.append(ty)
                flag2: int = 0
                if kind == 'kwd':
                    sig.kw_defs.append(1)
                    if ki < len(st.kw_defaults):
                        if infer_lit_ty(st.kw_defaults[ki]).k == 'float':
                            flag2 = 1
                    ki += 1
                else:
                    sig.kw_defs.append(0)
                sig.kw_deff.append(flag2)
            else:
                marker: int = e.find(':<annot>')
                pe: str = e
                if marker >= 0:
                    pe = e[:marker]
                sig.pos_names.append(pe)
                sig.pos_tys.append(ty)
                flag3: int = 0
                if kind == 'posd':
                    sig.pos_defs.append(1)
                    if di < len(st.defaults):
                        if infer_lit_ty(st.defaults[di]).k == 'float':
                            flag3 = 1
                    di += 1
                else:
                    sig.pos_defs.append(0)
                sig.pos_deff.append(flag3)
            i += 1
        for g in st.groups:
            if g.label == 'returns:':
                sig.has_ret = 1
                sig.ret = self.conv_ann(g.kids[0])
            if g.label == 'body:':
                for bst in g.kids:
                    if self.has_yield(bst) == 1:
                        if sig.ret.k != 'gen':
                            sig.has_ret = 0
                            sig.ret = t_unknown()
        return sig


    # ────────── 语句 ──────────
    # ────────── R31: match 模式检查 ──────────
    def check_match(self, st: Node) -> None:
        i: int = 0
        while i < len(st.patterns):
            line: int = st.line
            if i < len(st.pat_lines):
                line = st.pat_lines[i]
            pp: Pat = Pat()
            parsed: int = 0
            try:
                ptoks: list[Tok] = pat_tokens(st.patterns[i])
                pp = PatParser(ptoks).parse_pat()
                parsed = 1
            except ValueError:
                if self.err_seen == 1:
                    raise
            if parsed == 1:
                self.check_pat(pp, line)
            i += 1

    def check_pat(self, p: Pat, line: int) -> None:
        k: str = p.kind
        if k == 'or':
            base: list[str] = []
            pat_names(p.kids[0], base)
            base = pat_uniq(base)
            bad: int = 0
            m: int = 1
            while m < len(p.kids):
                cur: list[str] = []
                pat_names(p.kids[m], cur)
                cur = pat_uniq(cur)
                if pat_set_eq(base, cur) == 0:
                    bad = 1
                m += 1
            if bad == 1:
                self.fail(line, 'alternative patterns bind different names')
                return
            for kid in p.kids:
                self.check_pat(kid, line)
            return
        if k == 'map':
            j: int = 0
            while j < len(p.keys):
                c: int = 0
                t: int = 0
                while t < len(p.keys):
                    if p.keys[t] == p.keys[j]:
                        c += 1
                    t += 1
                if c > 1:
                    self.fail(line, 'mapping pattern checks duplicate key')
                    return
                j += 1
            for kid2 in p.kids:
                self.check_pat(kid2, line)
            return
        if k == 'class':
            if p.npos > 0:
                self.check_class_pat(p, line)
            for kid3 in p.kids:
                self.check_pat(kid3, line)
            return
        for kid4 in p.kids:
            self.check_pat(kid4, line)

    def check_class_pat(self, p: Pat, line: int) -> None:
        nm: str = p.name
        if nm.find('.') >= 0:
            return
        ci: ClassInfo = self.find_class(nm)
        if ci.name == '':
            return
        if ci.uncertain == 1 or ci.unknown_base == 1:
            return
        if ci.is_dc == 1:
            return
        if self.class_has_attr(ci, '__match_args__') == 1:
            return
        self.fail(line, q(nm) + ' has no __match_args__ for positional patterns')

    # ────────── R31: 未标注函数单态推断 ──────────

    # ────────── R31: 方法默认值 float 槽与 override 的兼容性 ──────────
    def check_method_default_use(self, m: MethodInfo, msig: FuncSig, arg_tys: list[Ty], nkw: int, line: int) -> None:
        if nkw > 0:
            return
        ssig: FuncSig = msig
        if m.kind == 'inst' or m.kind == 'class':
            ssig = self.strip_self_sig(msig)
        elif m.kind != 'static':
            return
        hit: int = 0
        i: int = len(arg_tys)
        while i < len(ssig.pos_names):
            if i < len(ssig.pos_defs) and i < len(ssig.pos_deff):
                if ssig.pos_defs[i] == 1 and ssig.pos_deff[i] == 1:
                    hit = 1
            i += 1
        k: int = 0
        while k < len(ssig.kw_names):
            if k < len(ssig.kw_defs) and k < len(ssig.kw_deff):
                if ssig.kw_defs[k] == 1 and ssig.kw_deff[k] == 1:
                    hit = 1
            k += 1
        if hit == 0:
            return
        self.check_method_float_defaults(m, line)

    def check_method_float_defaults(self, m: MethodInfo, line: int) -> None:
        owner: str = m.owner
        if owner == '':
            return
        if self.find_class(owner).name == '':
            return
        for c in self.classes:
            if c.name == owner:
                continue
            rel: int = 0
            if self.class_is_sub(c.name, owner) == 1:
                rel = 1
            elif self.class_is_sub(owner, c.name) == 1:
                rel = 1
            if rel == 0:
                continue
            m3: MethodInfo = self.class_method(c, m.name)
            if m3.name == '':
                continue
            if m3.owner == owner:
                continue
            if m3.kind != 'inst' and m3.kind != 'class':
                continue
            if self.sig_slots_diff(m.sig, m3.sig) == 1:
                self.fail(m.sig.line, "default of " + q(owner + '.' + m.name) + " infers float slots incompatible with override " + q(c.name + '.' + m.name) + "; use compatible parameter annotations")

    def class_is_sub(self, child: str, base: str) -> int:
        ci: ClassInfo = self.find_class(child)
        if ci.name == '':
            return 0
        for b in ci.bases:
            if b == base:
                return 1
            if self.class_is_sub(b, base) == 1:
                return 1
        return 0

    def sig_slots_diff(self, a: FuncSig, b: FuncSig) -> int:
        if len(a.pos_tys) != len(b.pos_tys):
            return 1
        if len(a.kw_tys) != len(b.kw_tys):
            return 1
        i: int = 0
        while i < len(a.pos_tys):
            af: int = 0
            if a.pos_tys[i].k == 'float':
                af = 1
            if i < len(a.pos_defs) and i < len(a.pos_deff):
                if a.pos_defs[i] == 1 and a.pos_deff[i] == 1:
                    af = 1
            bf: int = 0
            if b.pos_tys[i].k == 'float':
                bf = 1
            if af != bf:
                return 1
            i += 1
        k: int = 0
        while k < len(a.kw_tys):
            af2: int = 0
            if a.kw_tys[k].k == 'float':
                af2 = 1
            if k < len(a.kw_defs) and k < len(a.kw_deff):
                if a.kw_defs[k] == 1 and a.kw_deff[k] == 1:
                    af2 = 1
            bf2: int = 0
            if b.kw_tys[k].k == 'float':
                bf2 = 1
            if af2 != bf2:
                return 1
            k += 1
        return 0

    def infer_untyped(self, stmts: list[Node]) -> None:
        fns: list[UntypedFn] = []
        for st in stmts:
            if st.kind == 'FUNCDEF':
                uf: UntypedFn = self.infer_collect_fn(st)
                if uf.name != '':
                    fns.append(uf)
        if len(fns) == 0:
            return
        for st2 in stmts:
            self.infer_walk_node(st2, 0, fns)
        self.infer_ret_types(fns)

    def infer_collect_fn(self, st: Node) -> UntypedFn:
        uf: UntypedFn = UntypedFn()
        if st.head.endswith(' async'):
            return uf
        decorated: int = 0
        if len(st.groups) > 0 and st.groups[0].label == 'decorator:':
            decorated = 1
        if decorated == 1:
            return uf
        uf.name = strip_async_name(harg(st.head))
        uf.node = st
        ai: list[ArgRec] = st.args_info
        labels: list[str] = st.labels
        di: int = 0
        ki: int = 0
        i: int = 0
        nfree: int = 0
        while i < len(ai):
            a: ArgRec = ai[i]
            kind: str = ''
            if i < len(labels):
                kind = labels[i]
            ispos: int = 0
            if a.kind == 'posonly' or a.kind == 'arg':
                ispos = 1
            elif a.kind != 'kwonly':
                i += 1
                continue
            p: InferredParam = InferredParam()
            p.name = a.name
            if a.ann.kind != '':
                p.annotated = 1
            else:
                nfree += 1
            if kind == 'posd':
                p.has_default = 1
                if di < len(st.defaults):
                    p.default_ty = infer_lit_ty(st.defaults[di])
                di += 1
            elif kind == 'kwd':
                p.has_default = 1
                if ki < len(st.kw_defaults):
                    p.default_ty = infer_lit_ty(st.kw_defaults[ki])
                ki += 1
            uf.params.append(p)
            i += 1
        if nfree == 0:
            return UntypedFn()
        return uf

    def infer_walk_node(self, n: Node, line: int, fns: list[UntypedFn]) -> None:
        if n.line > 0:
            line = n.line
        if n.kind == 'CALL':
            self.infer_process_call(n, line, fns)
        for kid in n.kids:
            self.infer_walk_node(kid, line, fns)
        for g in n.groups:
            for kid2 in g.kids:
                self.infer_walk_node(kid2, line, fns)

    def infer_process_call(self, n: Node, line: int, fns: list[UntypedFn]) -> None:
        fnode: Node = Node()
        arg_nodes: list[Node] = []
        kw_names: list[str] = []
        kw_nodes: list[Node] = []
        star: int = 0
        for g in n.groups:
            if g.label == 'func:' and len(g.kids) > 0:
                fnode = g.kids[0]
            elif g.label == 'args:':
                for kid in g.kids:
                    arg_nodes.append(kid)
            elif g.label == 'keyword **:':
                star = 1
            elif g.label.startswith('keyword '):
                kw_names.append(g.label[8:len(g.label) - 1])
                if len(g.kids) > 0:
                    kw_nodes.append(g.kids[0])
                else:
                    star = 1
        if fnode.kind != 'LEAF' or not fnode.head.startswith('Name('):
            return
        fn: UntypedFn = infer_find(fns, harg(fnode.head))
        if fn.name == '':
            return
        fname: str = fn.name
        fn.ncalls += 1
        if star == 1:
            # *args / **kwargs 调用点证据不完整：禁止用别的调用点回填返回类型。
            fn.all_calls_typed = 0
            return
        i: int = 0
        while i < len(arg_nodes):
            an: Node = arg_nodes[i]
            if an.kind == 'BIN' and an.head == 'Starred':
                fn.all_calls_typed = 0
                return
            aty: Ty = infer_lit_ty(an)
            if aty.k == 'unknown':
                fn.all_calls_typed = 0
            if i < len(fn.params):
                self.infer_apply(fn.params[i], aty, 0, fname, line)
            i += 1
        j: int = 0
        while j < len(kw_names):
            kty: Ty = infer_lit_ty(kw_nodes[j])
            if kty.k == 'unknown':
                fn.all_calls_typed = 0
            pi: int = infer_param_idx(fn, kw_names[j])
            if pi >= 0:
                self.infer_apply(fn.params[pi], kty, 0, fname, line)
            j += 1
        k: int = len(arg_nodes)
        while k < len(fn.params):
            p: InferredParam = fn.params[k]
            if p.has_default == 1 and str_list_has(kw_names, p.name) == 0:
                self.infer_apply(p, p.default_ty, 1, fname, line)
            k += 1

    def infer_apply(self, p: InferredParam, ev: Ty, is_def: int, fname: str, line: int) -> None:
        if p.annotated == 1:
            return
        kind: str = ''
        if ev.k == 'float':
            kind = 'float'
        elif ev.k == 'int' or ev.k == 'bool' or ev.k == 'str' or ev.k == 'bytes':
            kind = 'other'
        elif ev.k == 'none':
            if is_def == 1:
                kind = 'none_def'
            else:
                kind = 'none_arg'
        else:
            return
        msg: str = 'argument ' + q(p.name) + ' of ' + q(fname) + ' is used with both float and non-float values; annotate the parameter type'
        if kind == 'float':
            if p.state == 'other' or p.state == 'none':
                self.fail(line, msg)
            p.state = 'float'
            return
        if kind == 'other':
            if p.state == 'float':
                self.fail(line, msg)
            if p.state == '' or p.state == 'other':
                if p.state == 'other' and p.other_multi == 0:
                    if p.other_ty.k != ev.k:
                        p.other_multi = 1
                else:
                    p.other_ty = ev
                p.state = 'other'
            return
        if kind == 'none_def':
            if p.state == 'float':
                self.fail(line, msg)
            if p.state == '':
                p.state = 'none'
            return
        # 显式 None 实参：stage0 同样记 omitted_none；已单态成 float 的形参与
        # None 的表示不同（None == +0.0 位模式），按混用报错。
        if p.state == 'float':
            self.fail(line, msg)
        if p.state == '':
            p.state = 'none'

    def infer_param_ty(self, p: InferredParam) -> Ty:
        if p.state == 'float':
            return Ty('float')
        if p.state == 'other' and p.other_multi == 0:
            return p.other_ty
        return t_unknown()

    def infer_ret_types(self, fns: list[UntypedFn]) -> None:
        rounds: int = 0
        while rounds < 3:
            changed: int = 0
            for fn in fns:
                if fn.filled == 1 or fn.ncalls == 0 or fn.all_calls_typed == 0:
                    continue
                sig: FuncSig = self.find_func(fn.name)
                if sig.name == '' or sig.has_ret == 1:
                    continue
                body: list[Node] = []
                for g in fn.node.groups:
                    if g.label == 'body:':
                        body = g.kids
                if len(body) == 0:
                    continue
                if self.has_yield_in(body) == 1:
                    continue
                if self.terminates(body[len(body) - 1]) == 0:
                    continue
                names: list[str] = []
                tys: list[Ty] = []
                for p in fn.params:
                    names.append(p.name)
                    tys.append(self.infer_param_ty(p))
                rt: Ty = self.infer_body_ret(body, names, tys, fns)
                if rt.k != 'unknown' and rt.k != 'none':
                    fn.ret_ty = rt
                    fn.filled = 1
                    sig.has_ret = 1
                    sig.ret = rt
                    changed = 1
            if changed == 0:
                break
            rounds += 1

    def infer_body_ret(self, body: list[Node], names: list[str], tys: list[Ty], fns: list[UntypedFn]) -> Ty:
        rets: list[Node] = []
        for st in body:
            self.infer_collect_rets(st, rets)
        if len(rets) == 0:
            return t_unknown()
        out: Ty = t_unknown()
        first: int = 1
        for r in rets:
            rt: Ty = Ty('none')
            if len(r.kids) > 0:
                k0: Node = r.kids[0]
                if k0.kind == 'SEQ' and k0.head == 'Tuple':
                    items: list[Ty] = []
                    for ik in k0.kids:
                        it2: Ty = self.infer_expr(ik, names, tys, fns)
                        if it2.k == 'unknown':
                            items = []
                            break
                        items.append(it2)
                    if len(items) == 0:
                        return t_unknown()
                    rt = t_tuple(items)
                else:
                    rt = self.infer_expr(k0, names, tys, fns)
            if rt.k == 'unknown':
                return t_unknown()
            if first == 1:
                out = rt
                first = 0
            else:
                out = join_ty(out, rt)
                if out.k == 'unknown':
                    return t_unknown()
        return out

    def infer_collect_rets(self, n: Node, out: list[Node]) -> None:
        k: str = n.kind
        if k == 'FUNCDEF' or k == 'LAMBDA' or k == 'CLASSDEF':
            return
        if k == 'BIN' and n.head == 'Return':
            out.append(n)
            return
        for kid in n.kids:
            self.infer_collect_rets(kid, out)
        for g in n.groups:
            for kid2 in g.kids:
                self.infer_collect_rets(kid2, out)

    def infer_expr(self, n: Node, names: list[str], tys: list[Ty], fns: list[UntypedFn]) -> Ty:
        k: str = n.kind
        if k == 'LEAF':
            h: str = n.head
            if h.startswith('Name('):
                idx: int = str_list_idx(names, harg(h))
                if idx >= 0:
                    return tys[idx]
                return t_unknown()
            if h.startswith('Constant('):
                return infer_lit_ty(n)
            return t_unknown()
        if k == 'SEQ':
            if n.head == 'Tuple':
                items: list[Ty] = []
                for kid in n.kids:
                    it: Ty = self.infer_expr(kid, names, tys, fns)
                    if it.k == 'unknown':
                        return t_unknown()
                    items.append(it)
                return t_tuple(items)
            if n.head == 'List' or n.head == 'Set':
                if len(n.kids) == 0:
                    return t_unknown()
                et: Ty = self.infer_expr(n.kids[0], names, tys, fns)
                if et.k == 'unknown':
                    return t_unknown()
                i: int = 1
                while i < len(n.kids):
                    it2: Ty = self.infer_expr(n.kids[i], names, tys, fns)
                    if it2.k == 'unknown':
                        return t_unknown()
                    et = join_ty(et, it2)
                    if et.k == 'unknown':
                        return t_unknown()
                    i += 1
                if n.head == 'List':
                    return t_list(et)
                return t_set(et)
            return t_unknown()
        if k == 'BIN':
            if n.head.startswith('BinOp('):
                op: str = harg(n.head)
                if len(n.kids) != 2:
                    return t_unknown()
                lt: Ty = self.infer_expr(n.kids[0], names, tys, fns)
                rt2: Ty = self.infer_expr(n.kids[1], names, tys, fns)
                if lt.k == 'unknown' or rt2.k == 'unknown':
                    return t_unknown()
                if is_num_kind(lt.k) == 1 and is_num_kind(rt2.k) == 1:
                    return join_ty(lt, rt2)
                if op == '+' and lt.k == 'str' and rt2.k == 'str':
                    return Ty('str')
                return t_unknown()
            if n.head == 'UnaryOp(-)' or n.head == 'UnaryOp(+)' or n.head == 'UnaryOp(~)':
                if len(n.kids) == 0:
                    return t_unknown()
                ut: Ty = self.infer_expr(n.kids[0], names, tys, fns)
                if is_num_kind(ut.k) == 1:
                    return ut
                return t_unknown()
            return t_unknown()
        if k == 'CALL':
            for g in n.groups:
                if g.label == 'func:' and len(g.kids) > 0:
                    fe: Node = g.kids[0]
                    if fe.kind == 'LEAF' and fe.head.startswith('Name('):
                        cf: UntypedFn = infer_find(fns, harg(fe.head))
                        if cf.name != '' and cf.filled == 1:
                            return cf.ret_ty
            return t_unknown()
        return t_unknown()

    def check_stmts(self, stmts: list[Node]) -> None:
        for st in stmts:
            self.check_stmt(st)

    def check_stmt(self, st: Node) -> None:
        self.cur_line = st.line
        k: str = st.kind
        if k == 'FUNCDEF':
            if self.in_function == 0:
                self.check_funcdef(st)
            return
        if k == 'CLASSDEF':
            self.check_classdef(st)
            return
        if k == 'STRUCTDEF':
            if self.in_function == 1:
                self.fail(st.line, "'struct' is only allowed at module top level")
            return
        if k == 'MATCH':
            self.check_match(st)
            return
        if k == 'IF':
            conds: list[Node] = []
            bodies: list[list[Node]] = []
            orelse: list[Node] = []
            gi: int = 0
            while gi < len(st.groups):
                g: Group = st.groups[gi]
                if g.label.startswith('branch(test):'):
                    cond: Node = Node()
                    if len(g.kids) > 0:
                        cond = g.kids[0]
                        self.lenient_none += 1
                        self.cur_line = st.line
                        self.expr_ty(g.kids[0])
                        self.lenient_none -= 1
                    gi += 1
                    if gi < len(st.groups) and st.groups[gi].label == 'body:':
                        conds.append(cond)
                        bodies.append(st.groups[gi].kids)
                        gi += 1
                else:
                    if g.label == 'orelse:':
                        orelse = g.kids
                    gi += 1
            self.exec_if(st, conds, bodies, orelse)
            return
        if k == 'WHILE':
            cond_w: Node = Node()
            for g2 in st.groups:
                if g2.label == 'cond:':
                    self.cur_line = st.line
                    if len(g2.kids) > 0:
                        cond_w = g2.kids[0]
                        self.lenient_none += 1
                        self.expr_ty(g2.kids[0])
                        self.lenient_none -= 1
                elif g2.label == 'body:':
                    self.loop_depth += 1
                    mark_w: int = len(self.narrow_stack)
                    self.narrow_cond(cond_w, 1)
                    self.check_block(g2.kids)
                    self.restore_narrow(mark_w)
                    self.loop_depth -= 1
                elif g2.label == 'orelse:':
                    self.check_block(g2.kids)
            return
        if k == 'FOR':
            iter_ty: Ty = t_unknown()
            for g3a in st.groups:
                if g3a.label == 'iter:':
                    self.cur_line = st.line
                    if len(g3a.kids) > 0:
                        iter_ty = self.expr_ty(g3a.kids[0])
            et: Ty = self.iter_elem(iter_ty, st.line)
            for g3b in st.groups:
                if g3b.label == 'target:':
                    for kid in g3b.kids:
                        self.bind_target(kid, et)
            for g4 in st.groups:
                if g4.label == 'body:':
                    self.loop_depth += 1
                    self.check_block(g4.kids)
                    self.loop_depth -= 1
                elif g4.label == 'orelse:':
                    self.check_block(g4.kids)
            return
        if k == 'TRY':
            for g5 in st.groups:
                lab: str = g5.label
                if lab.startswith('except ') and lab != 'except :':
                    en: str = lab[7:len(lab) - 1]
                    if len(en) > 0:
                        self.bind_scope(en, Ty('exc'))
                self.check_block(g5.kids)
            for stde in st.elsebody:
                self.check_stmt(stde)
            return
        if k == 'WITH':
            for kidw in st.kids:
                self.expr_ty(kidw)
            for wname in st.labels:
                self.bind_scope(wname, t_unknown())
            self.lenient_undef += 1
            for g6 in st.groups:
                self.check_block(g6.kids)
            self.lenient_undef -= 1
            return
        if k == 'LABELED':
            self.check_labeled_stmt(st)
            return
        if k == 'BIN':
            h: str = st.head
            if h == 'Return':
                self.check_return(st)
                return
            if h == 'Raise':
                for kidr in st.kids:
                    self.expr_ty(kidr)
                return
            if h == 'Assert':
                self.lenient_none += 1
                for kidr2 in st.kids:
                    self.expr_ty(kidr2)
                self.lenient_none -= 1
                return
            if h == 'Delete':
                for kd in st.kids:
                    self.check_delete_target(kd)
                return
            if h == 'ExprStmt':
                if len(st.kids) > 0:
                    self.expr_ty(st.kids[0])
                return
            return
        if k == 'LEAF':
            h2: str = st.head
            if h2.startswith('Nonlocal '):
                rest_nl: str = h2[9:]
                for nn in rest_nl.split(' '):
                    if len(nn) == 0:
                        continue
                    found_nl: int = 0
                    si_nl: int = 1
                    while si_nl < len(self.scopes) - 1:
                        v_nl: Var = self.find_in(self.scopes[si_nl], nn)
                        if v_nl.name != '':
                            found_nl = 1
                            break
                        si_nl += 1
                    if found_nl == 0:
                        self.fail(st.line, "no binding for nonlocal '" + nn + "' found")
                return
            if h2 == 'Break' or h2 == 'Continue':
                if self.loop_depth == 0:
                    self.fail(st.line, "'" + h2.lower() + "' outside loop")
                return
            if h2.startswith('Import ') or h2.startswith('ImportFrom(') or h2.startswith('CImport '):
                if h2.startswith('CImport ') and self.in_function == 1:
                    self.fail(st.line, "cimport is only allowed at module top level")
                self.register_import(st)
                return
            return

    def bind_target(self, n: Node, ty: Ty) -> None:
        if n.kind == 'LEAF' and n.head.startswith('Name('):
            self.bind_scope(harg(n.head), ty)
            return
        if n.kind == 'SEQ' and (n.head == 'Tuple' or n.head == 'List'):
            if ty.k == 'tuple' and len(ty.elems) == len(n.kids):
                i: int = 0
                while i < len(n.kids):
                    self.bind_target(n.kids[i], ty.elems[i])
                    i += 1
                return
            if ty.k == 'list':
                for kid2 in n.kids:
                    self.bind_target(kid2, ty.elems[0])
                return
            for kid3 in n.kids:
                self.bind_target(kid3, t_unknown())
            return
        if n.kind == 'BIN' and n.head == 'Starred':
            if len(n.kids) > 0:
                self.bind_target(n.kids[0], t_unknown())
            return

    def check_labeled_stmt(self, st: Node) -> None:
        h: str = st.head
        if h == 'Assign':
            vty: Ty = t_unknown()
            for g in st.groups:
                if g.label == 'value:':
                    if len(g.kids) > 0:
                        vty = self.expr_ty(g.kids[0])
            for g2 in st.groups:
                if g2.label == 'target:':
                    for kid in g2.kids:
                        self.cur_line = st.line
                        self.check_assign_target(kid, vty)
            return
        if h == 'AnnAssign':
            self.check_annassign(st)
            return
        if h.startswith('AugAssign('):
            self.check_augassign(st)
            return

    def check_annassign(self, st: Node) -> None:
        tgt: Node = Node()
        ann: Node = Node()
        val: Node = Node()
        has_val: int = 0
        for g in st.groups:
            if g.label == 'target:' and len(g.kids) > 0:
                tgt = g.kids[0]
            elif g.label == 'annotation:' and len(g.kids) > 0:
                ann = g.kids[0]
            elif g.label == 'value:' and len(g.kids) > 0:
                val = g.kids[0]
                has_val = 1
        self.cur_line = st.line
        annty: Ty = self.conv_ann(ann)
        vty: Ty = t_unknown()
        if has_val == 1:
            vty = self.expr_ty(val)
            self.check_container_lit(annty, val, st.line)
        if tgt.kind == 'LEAF' and tgt.head.startswith('Name('):
            name: str = harg(tgt.head)
            sc: list[Var] = self.cur_scope()
            v: Var = self.find_in(sc, name)
            if v.name != '' and v.declared == 1:
                if assignable(v.ty, annty) == 0:
                    self.fail(st.line, "cannot assign '" + ty_name(annty) + "' to '" + ty_name(v.ty) + "' variable '" + name + "' (annotated at line " + str(v.decl_line) + ")")
            if has_val == 1:
                if assignable(annty, vty) == 0:
                    self.fail(st.line, "annotated as '" + ty_name(annty) + "' but assigned '" + ty_name(vty) + "'")
            if v.name != '':
                v.ty = annty
                v.decl_ty = annty
                v.declared = 1
                v.decl_line = st.line
                v.deleted = 0
            else:
                nv: Var = Var(name)
                nv.ty = annty
                nv.decl_ty = annty
                nv.declared = 1
                nv.decl_line = st.line
                sc.append(nv)
            return
        self.check_assign_target(tgt, vty)

    def check_container_lit(self, annty: Ty, val: Node, line: int) -> None:
        # 注解为定宽整数元素的容器 + 字面量容器：逐元素做区间检查。
        et: Ty = t_unknown()
        if annty.k == 'list' or annty.k == 'set':
            if len(annty.elems) > 0:
                et = annty.elems[0]
        elif annty.k == 'tuple':
            if len(annty.elems) > 0:
                et = annty.elems[0]
        if et.k == 'unknown' or is_ext_kind(et.k) == 0:
            return
        if val.kind != 'SEQ':
            return
        if val.head != 'List' and val.head != 'Tuple' and val.head != 'Set':
            return
        for kid in val.kids:
            if kid.kind == 'BIN' and kid.head == 'Starred':
                return
            kty: Ty = self.expr_ty(kid)
            if kty.k != 'unknown' and assignable(et, kty) == 0:
                self.fail(line, "literal is out of range for '" + et.k + "'")

    def check_assign_target(self, t: Node, vty: Ty) -> None:
        if t.kind == 'LEAF' and t.head.startswith('Name('):
            self.assign_name(harg(t.head), vty)
            return
        if t.kind == 'SEQ' and (t.head == 'Tuple' or t.head == 'List'):
            if vty.k == 'tuple' and len(vty.elems) == len(t.kids):
                i: int = 0
                while i < len(t.kids):
                    self.check_assign_target(t.kids[i], vty.elems[i])
                    i += 1
                return
            if vty.k == 'list':
                for kid in t.kids:
                    self.check_assign_target(kid, vty.elems[0])
                return
            for kid2 in t.kids:
                self.check_assign_target(kid2, t_unknown())
            return
        if t.kind == 'BIN' and t.head == 'Starred':
            if len(t.kids) > 0:
                self.check_assign_target(t.kids[0], t_unknown())
            return
        if t.kind == 'BIN' and t.head.startswith('Attribute('):
            an: str = harg(t.head)
            if len(an) > 0 and an[0] == '.':
                an = an[1:]
            if len(t.kids) > 0:
                bty: Ty = self.base_ty_quiet(t.kids[0])
                if bty.k == 'cfunc':
                    self.fail(self.cur_line, "cannot assign to cimport attribute '" + an + "'")
                if bty.k == 'cmod':
                    if self.cmod_has_func(bty.clsname, an) == 1:
                        self.fail(self.cur_line, "cannot assign to cimport attribute '" + an + "'")
                if bty.k == 'structtime':
                    self.fail(self.cur_line, "'time.struct_time' object is immutable")
                if bty.k == 'class':
                    ci: ClassInfo = self.find_class(bty.clsname)
                    if ci.name != '':
                        m: MethodInfo = self.class_method(ci, an)
                        if m.name != '' and m.kind != 'prop':
                            self.fail(self.cur_line, "cannot assign to method '" + an + "'")
                        f: FieldInfo = self.class_field(ci, an)
                        if f.name != '':
                            if f.ty.k != 'unknown' and vty.k != 'unknown' and assignable(f.ty, vty) == 0:
                                self.fail(self.cur_line, "field '" + an + "' has type '" + ty_name(f.ty) + "', cannot assign '" + ty_name(vty) + "'")
                        elif ci.uncertain == 0 and ci.unknown_base == 0 and ci.has_getattr == 0 and self.class_has_attr(ci, an) == 0:
                            self.fail(self.cur_line, "'" + ci.name + "' object has no attribute '" + an + "'")
            return
        if t.kind == 'BIN' and t.head == 'Subscript':
            self.subscript_assign(t, vty)
            return
        self.expr_ty(t)

    def assign_name(self, name: str, vty: Ty) -> None:
        sc: list[Var] = self.cur_scope()
        v: Var = self.find_in(sc, name)
        if v.name != '':
            if v.declared == 1:
                chk: Ty = v.ty
                if v.decl_ty.k != 'unknown':
                    chk = v.decl_ty
                if chk.k != 'unknown' and assignable(chk, vty) == 0:
                    self.fail(self.cur_line, "cannot assign '" + ty_name(vty) + "' to '" + ty_name(v.ty) + "' variable '" + name + "' (annotated at line " + str(v.decl_line) + ")")
            else:
                if v.ty.k == 'unknown' and vty.k == 'int' and vty.lit_s != '':
                    self.fail(self.cur_line, "integer literal too large for int64")
                if v.ty.k != 'unknown' and assignable(v.ty, vty) == 0:
                    if (v.ty.k == 'float' or vty.k == 'float') and v.dynamic == 0:
                        self.fail(self.cur_line, "variable '" + name + "' holds '" + ty_name(v.ty) + "', cannot rebind to '" + ty_name(vty) + "' (an unannotated variable cannot switch between int and float: the earlier reads keep the old representation; annotate it, e.g. '" + name + ": " + ty_name(vty) + " = ...')")
                v.ty = vty
            v.deleted = 0
            return
        if vty.k == 'int' and vty.lit_s != '':
            self.fail(self.cur_line, "integer literal too large for int64")
        nv: Var = Var(name)
        nv.ty = vty
        sc.append(nv)

    def subscript_assign(self, t: Node, vty: Ty) -> None:
        bty: Ty = t_unknown()
        if len(t.kids) > 0:
            bty = self.expr_ty(t.kids[0])
        if is_ext_kind(bty.k) == 1:
            return
        if is_duck(bty.k) == 1:
            return
        if bty.k == 'cptr':
            return
        if bty.k == 'buffer':
            return
        if bty.k == 'structtime':
            self.fail(self.cur_line, "'time.struct_time' object is immutable")
            return
        if bty.k == 'list':
            if len(t.kids) > 1:
                if self.is_slice_node(t.kids[1]) == 1:
                    return
            e: Ty = bty.elems[0]
            if e.k == 'none':
                return
            if e.k == 'int' and vty.k == 'float' and e.locked == 0:
                return
            if e.k != 'unknown' and vty.k != 'unknown' and assignable(e, vty) == 0:
                self.fail(self.cur_line, "list element type is '" + ty_name(e) + "', got '" + ty_name(vty) + "'")
            return
        if bty.k == 'dict':
            kty: Ty = t_unknown()
            if len(t.kids) > 1:
                kty = self.expr_ty(t.kids[1])
            if kty.k != 'unknown' and kty.k != 'union':
                if assignable(bty.elems[0], kty) == 0:
                    self.fail(self.cur_line, "dict key type is '" + ty_name(bty.elems[0]) + "', got '" + ty_name(kty) + "'")
            vv: Ty = bty.elems[1]
            if vv.k != 'unknown' and vty.k != 'unknown' and assignable(vv, vty) == 0:
                self.fail(self.cur_line, "dict value type is '" + ty_name(vv) + "', got '" + ty_name(vty) + "'")
            return
        if bty.k == 'str' or bty.k == 'bytes':
            self.fail(self.cur_line, "'" + bty.k + "' object does not support item assignment")
            return
        if bty.k == 'range':
            self.fail(self.cur_line, "'range' object does not support item assignment")
            return
        if bty.k == 'unknown' or bty.k == 'union':
            return
        self.fail(self.cur_line, "'" + ty_name(bty) + "' object does not support item assignment")

    def check_augassign(self, st: Node) -> None:
        op: str = harg(st.head)
        if op.endswith('='):
            op = op[:len(op) - 1]
        tgt: Node = Node()
        vty: Ty = t_unknown()
        for g in st.groups:
            if g.label == 'target:' and len(g.kids) > 0:
                tgt = g.kids[0]
            elif g.label == 'value:' and len(g.kids) > 0:
                vty = self.expr_ty(g.kids[0])
        self.cur_line = st.line
        tty: Ty = self.expr_ty(tgt)
        if tty.k == 'tuple':
            self.fail(st.line, "'" + ty_name(tty) + "' does not support in-place operator here; write it out explicitly (e.g. res = a + b)")
        rty: Ty = self.binop_ty(op, tty, vty, st.line)
        if op == '+' and tty.k == 'list':
            rty = tty
        if tgt.kind == 'BIN' and tgt.head == 'Subscript':
            return
        if tgt.kind == 'LEAF' and tgt.head.startswith('Name('):
            sc: list[Var] = self.cur_scope()
            av: Var = self.find_in(sc, harg(tgt.head))
            if av.name != '' and av.declared == 0:
                av.ty = rty
                av.deleted = 0
                return
        self.check_assign_target(tgt, rty)

    def check_delete_target(self, t: Node) -> None:
        if t.kind == 'LEAF' and t.head.startswith('Name('):
            name: str = harg(t.head)
            si: int = len(self.scopes) - 1
            while si >= 0:
                v: Var = self.find_in(self.scopes[si], name)
                if v.name != '':
                    v.deleted = 1
                    if len(self.block_dels) > 0:
                        self.block_dels[len(self.block_dels) - 1].append(v)
                    return
                si -= 1
            return
        self.expr_ty(t)

    def check_return(self, st: Node) -> None:
        vty: Ty = t_unknown()
        if len(st.kids) > 0:
            if st.kids[0].kind == 'SEQ' and st.kids[0].head == 'Tuple':
                self.expr_ty(st.kids[0])
                vty = self.expr_ty(st.kids[0])
            else:
                vty = self.expr_ty(st.kids[0])
        else:
            vty = Ty('none')
        if self.has_cur_sig == 0:
            return
        sig: FuncSig = self.cur_sig
        if sig.has_ret == 1 and sig.ret.k != 'unknown' and sig.ret.k != 'none':
            if assignable(sig.ret, vty) == 0:
                self.fail(st.line, "function '" + sig.name + "' is declared to return '" + ty_name(sig.ret) + "', got '" + ty_name(vty) + "' (fixed-width needs an explicit cast)")
            # R31：对齐 stage0 的 float 存储检查——返回标注里有裸容器洞时，
            # return 值的嵌套槽位（depth>0）里 float 与非 float 不能互转。
            if ty_has_hole(sig.ret) == 1 and vty.k != 'unknown' and vty.k != 'none':
                if ret_slot_mismatch(sig.ret, vty, 0) == 1:
                    self.fail(st.line, "return of " + q(sig.name) + " has incompatible float storage: declared " + q(ty_name(sig.ret)) + ", got " + q(ty_name(vty)))


    # ────────── 表达式 ──────────
    def literal_ty(self, inner: str, marks: list[str]) -> Ty:
        if len(marks) > 0 and marks[0] == 'float':
            return Ty('float')
        if inner == 'True' or inner == 'False':
            return Ty('bool')
        if inner == 'None':
            return Ty('none')
        if inner == 'Ellipsis':
            return t_unknown()
        if inner.startswith('b' + chr(34)) or inner.startswith('b' + chr(39)):
            return Ty('bytes')
        if inner.startswith(chr(34)) or inner.startswith(chr(39)):
            return Ty('str')
        if inner.startswith('big '):
            # 超出 u64 的十进制字面量：任意精度 big 常量（stage0 is_big）。
            return Ty('big')
        if inner.endswith('u64'):
            # parser 把超出 int64 的字面量 dump 成 ...u64；按十进制数字串保留，
            # 由消费点（big/u64/定宽标注/未消费报错）判定。
            if inner == 'u64':
                return t_unknown()
            digs: str = strip_zeros(inner[:len(inner) - 3])
            if cmp_dec(digs, '18446744073709551615') > 0:
                self.fail(self.cur_line, "integer literal too large for int64")
            it0: Ty = Ty('int')
            it0.is_lit = 1
            it0.lit_s = digs
            return it0
        if inner.endswith('j'):
            return t_unknown()
        if inner.find('.') >= 0 or inner.find('e') >= 0 or inner.find('E') >= 0:
            return Ty('float')
        it: Ty = Ty('int')
        it.is_lit = 1
        ok: int = 0
        val: int = 0
        for cc in inner:
            if cc < '0' or cc > '9':
                ok = 0
                val = 0
                break
            val = val * 10 + ord(cc) - 48
            ok = 1
        if ok == 1 and (len(inner) <= 18 or cmp_dec(inner, '9223372036854775807') <= 0):
            it.lit = val
            it.lit_ok = 1
            return it
        if ok == 1:
            # 大整数字面量：以数字串形式保留，消费者做上下文/区间判定。
            if cmp_dec(inner, '18446744073709551615') > 0:
                self.fail(self.cur_line, "integer literal too large for int64")
            it.lit_s = strip_zeros(inner)
        return it

    def expr_ty(self, n: Node) -> Ty:
        k: str = n.kind
        if k == 'LEAF':
            h: str = n.head
            if h.startswith('Name('):
                return self.name_ty(harg(h), self.cur_line)
            if h.startswith('Constant('):
                return self.literal_ty(harg(h), n.labels)
            return t_unknown()
        if k == 'BIN':
            h2: str = n.head
            if h2.startswith('BinOp('):
                op: str = harg(h2)
                lt: Ty = t_unknown()
                rt: Ty = t_unknown()
                if len(n.kids) > 0:
                    lt = self.expr_ty(n.kids[0])
                if len(n.kids) > 1:
                    rt = self.expr_ty(n.kids[1])
                return self.binop_ty(op, lt, rt, self.cur_line)
            if h2.startswith('UnaryOp('):
                op2: str = harg(h2)
                ot: Ty = t_unknown()
                if len(n.kids) > 0:
                    ot = self.expr_ty(n.kids[0])
                return self.unary_ty(op2, ot, self.cur_line)
            if h2 == 'Subscript':
                return self.subscript_ty(n)
            if h2 == 'NamedExpr':
                vty0: Ty = t_unknown()
                if len(n.kids) > 1:
                    vty0 = self.expr_ty(n.kids[1])
                if len(n.kids) > 0:
                    tnames: list[str] = []
                    self.target_names(n.kids[0], tnames)
                    for wn in tnames:
                        self.bind_scope(wn, vty0)
                return vty0
            if h2 == 'Await':
                if self.cur_async == 0:
                    self.fail(self.cur_line, "'await' outside async function")
                if len(n.kids) > 0:
                    self.expr_ty(n.kids[0])
                return t_unknown()
            if h2 == 'Starred' or h2 == 'Yield' or h2 == 'YieldFrom':
                for kid in n.kids:
                    self.expr_ty(kid)
                return t_unknown()
            if h2.startswith('Attribute('):
                return self.attr_expr_ty(n)
            for kid2 in n.kids:
                self.expr_ty(kid2)
            return t_unknown()
        if k == 'CMP':
            return self.compare_ty(n)
        if k == 'SEQ':
            h3: str = n.head
            if h3 == 'Tuple':
                items: list[Ty] = []
                for kid3 in n.kids:
                    items.append(self.expr_ty(kid3))
                return t_tuple(items)
            if h3 == 'List':
                ets: list[Ty] = []
                for kid4 in n.kids:
                    ets.append(self.expr_ty(kid4))
                je: Ty = self.join_list(ets)
                if je.k == 'none':
                    je = t_unknown()
                return t_list(je)
            if h3 == 'Set':
                ets2: list[Ty] = []
                for kid5 in n.kids:
                    ets2.append(self.expr_ty(kid5))
                return t_set(self.join_list(ets2))
            if h3 == 'JoinedStr':
                for kid6 in n.kids:
                    self.expr_ty(kid6)
                return Ty('str')
            if h3 == 'ListComp' or h3 == 'GeneratorExp' or h3 == 'SetComp':
                return t_unknown()
            for kid7 in n.kids:
                self.expr_ty(kid7)
            return t_unknown()
        if k == 'LABELED':
            h4: str = n.head
            if h4 == 'IfExp':
                bty: Ty = t_unknown()
                oty: Ty = t_unknown()
                for g in n.groups:
                    if g.label == 'test:' and len(g.kids) > 0:
                        self.expr_ty(g.kids[0])
                    elif g.label == 'body:' and len(g.kids) > 0:
                        bty = self.expr_ty(g.kids[0])
                    elif g.label == 'orelse:' and len(g.kids) > 0:
                        oty = self.expr_ty(g.kids[0])
                return join_ty(bty, oty)
            if h4 == 'Dict':
                kt: Ty = t_unknown()
                vt: Ty = t_unknown()
                hask: int = 0
                hasv: int = 0
                for g2 in n.groups:
                    if g2.label == 'key:' and len(g2.kids) > 0:
                        kk: Ty = self.expr_ty(g2.kids[0])
                        if hask == 0:
                            kt = kk
                            hask = 1
                        else:
                            kt = join_ty(kt, kk)
                    elif g2.label == 'value:' and len(g2.kids) > 0:
                        vv: Ty = self.expr_ty(g2.kids[0])
                        if hasv == 0:
                            vt = vv
                            hasv = 1
                        else:
                            vt = join_ty(vt, vv)
                    elif g2.label == 'unpack:':
                        kt = t_unknown()
                        vt = t_unknown()
                return t_dict(kt, vt)
            if h4 == 'Slice':
                for g3 in n.groups:
                    for kid8 in g3.kids:
                        self.expr_ty(kid8)
                return t_unknown()
            if h4.startswith('FormattedValue('):
                for g4 in n.groups:
                    for kid9 in g4.kids:
                        self.expr_ty(kid9)
                return Ty('str')
            for g5 in n.groups:
                for kid10 in g5.kids:
                    self.expr_ty(kid10)
            return t_unknown()
        if k == 'CALL':
            return self.call_ty(n)
        if k == 'FMT':
            for g6 in n.groups:
                for kid11 in g6.kids:
                    self.expr_ty(kid11)
            return Ty('str')
        if k == 'LAMBDA':
            return t_unknown()
        if k == 'LC' or k == 'SCGE' or k == 'DCMP' or k == 'COMPREH':
            return t_unknown()
        return t_unknown()

    def union_maybe_none(self, t: Ty, line: int) -> None:
        if self.lenient_none > 0 or self.lenient_attr > 0:
            return
        has_none: int = 0
        has_other: int = 0
        for m in t.elems:
            if m.k == 'none':
                has_none = 1
            elif m.k != 'unknown':
                has_other = 1
        if has_none == 1 and has_other == 1:
            self.fail(line, "this value may be None here; check it first")

    def base_ty_quiet(self, n: Node) -> Ty:
        if n.kind == 'LEAF' and n.head.startswith('Name('):
            v: Var = self.find_var(harg(n.head))
            if v.name != '' and (v.ty.k == 'cmod' or v.ty.k == 'cfunc' or v.ty.k == 'classobj' or v.ty.k == 'structreg'):
                return v.ty
        return self.expr_ty(n)

    def attr_expr_ty(self, n: Node) -> Ty:
        an: str = harg(n.head)
        if len(an) > 0 and an[0] == '.':
            an = an[1:]
        bty: Ty = t_unknown()
        if len(n.kids) > 0:
            bty = self.base_ty_quiet(n.kids[0])
        return self.attr_ty(bty, an, self.cur_line)

    def attr_ty(self, bty: Ty, name: str, line: int) -> Ty:
        if bty.k == 'unknown' or bty.k == 'cfunc' or bty.k == 'exc':
            return t_unknown()
        if bty.k == 'module' or bty.k == 'structtime' or bty.k == 'deque':
            return t_unknown()
        if bty.k == 'union':
            self.union_maybe_none(bty, line)
            return t_unknown()
        if bty.k == 'cmod':
            return t_unknown()
        if bty.k == 'list' or bty.k == 'dict' or bty.k == 'set' or bty.k == 'tuple' or bty.k == 'str' or bty.k == 'bytes':
            return t_unknown()
        if bty.k == 'struct':
            si: StructInfo = self.find_struct(bty.clsname)
            if si.name == '':
                return t_unknown()
            fi: FieldInfo = FieldInfo()
            for f in si.fields:
                if f.name == name:
                    fi = f
                    break
            if fi.name != '':
                return fi.ty
            return t_unknown()
        if bty.k == 'classobj':
            ci: ClassInfo = self.find_class(bty.clsname)
            if ci.name == '':
                return t_unknown()
            if len(name) > 4 and name[0] == '_' and name[1] == '_' and name[len(name) - 1] == '_' and name[len(name) - 2] == '_':
                return t_unknown()
            m: MethodInfo = self.class_method(ci, name)
            if m.name != '':
                if m.kind == 'inst' and ci.uncertain == 0:
                    self.fail(line, "'" + ci.name + "." + name + "' is an instance method; take the value on an instance")
                return t_unknown()
            if self.class_has_attr(ci, name) == 1:
                return t_unknown()
            return t_unknown()
        if bty.k == 'class':
            ci2: ClassInfo = self.find_class(bty.clsname)
            if ci2.name == '':
                return t_unknown()
            if len(name) > 4 and name[0] == '_' and name[1] == '_' and name[len(name) - 1] == '_' and name[len(name) - 2] == '_':
                return t_unknown()
            if ci2.is_enum == 1 and (name == 'name' or name == 'value'):
                return t_unknown()
            m2: MethodInfo = self.class_method(ci2, name)
            if m2.name != '':
                return t_unknown()
            f2: FieldInfo = self.class_field(ci2, name)
            if f2.name != '':
                return f2.ty
            if self.class_has_attr(ci2, name) == 1:
                return t_unknown()
            if ci2.uncertain == 1 or ci2.unknown_base == 1 or ci2.has_getattr == 1 or self.lenient_attr > 0:
                return t_unknown()
            self.fail(line, "'" + ci2.name + "' object has no attribute '" + name + "'")
            return t_unknown()
        return t_unknown()

    def strip_self_sig(self, sig: FuncSig) -> FuncSig:
        out: FuncSig = FuncSig()
        out.name = sig.name
        out.line = sig.line
        i: int = 0
        while i < len(sig.pos_names):
            out.pos_names.append(sig.pos_names[i])
            out.pos_tys.append(sig.pos_tys[i])
            out.pos_defs.append(sig.pos_defs[i])
            out.pos_deff.append(sig.pos_deff[i])
            i += 1
        out.kw_names = sig.kw_names
        out.kw_tys = sig.kw_tys
        out.kw_defs = sig.kw_defs
        out.kw_deff = sig.kw_deff
        out.has_vararg = sig.has_vararg
        out.vararg_ty = sig.vararg_ty
        out.has_kwarg = sig.has_kwarg
        out.kwarg_ty = sig.kwarg_ty
        out.has_ret = sig.has_ret
        out.ret = sig.ret
        out.posonly = sig.posonly
        if len(out.pos_names) > 0:
            out.pos_names = out.pos_names[1:]
            out.pos_tys = out.pos_tys[1:]
            out.pos_defs = out.pos_defs[1:]
            out.pos_deff = out.pos_deff[1:]
            if out.posonly > 0:
                out.posonly -= 1
        return out

    def class_ctor_ty(self, cname: str, arg_tys: list[Ty], kw_names: list[str], kw_tys: list[Ty], line: int) -> Ty:
        ci: ClassInfo = self.find_class(cname)
        npos: int = len(arg_tys)
        if ci.name == '':
            if self.find_struct(cname).name != '':
                return self.struct_ctor_ty(cname, arg_tys, line)
            return t_inst(cname)
        if ci.is_enum == 1:
            if npos == 1:
                a0: Ty = arg_tys[0]
                if a0.k != 'unknown' and a0.k != 'int' and a0.k != 'bool' and a0.k != 'union':
                    self.fail(line, "enum '" + cname + "' expects an int value, got '" + ty_name(a0) + "'")
            return t_inst(cname)
        if ci.is_dc == 1:
            return t_inst(cname)
        if ci.unknown_base == 1 or ci.uncertain == 1:
            return t_inst(cname)
        if ci.has_init == 1:
            self.check_call_sig(self.strip_self_sig(ci.init_sig), cname, arg_tys, [], kw_names, kw_tys, line)
            return t_inst(cname)
        if npos > 0 or len(kw_names) > 0:
            self.fail(line, "'" + cname + "' takes no arguments (no __init__)")
        return t_inst(cname)

    def struct_ctor_ty(self, sname: str, arg_tys: list[Ty], line: int) -> Ty:
        si: StructInfo = self.find_struct(sname)
        want: int = len(si.fields)
        got: int = len(arg_tys)
        if want != got:
            self.fail(line, "'" + sname + "' takes " + str(want) + " positional arguments but " + str(got) + " were given")
        i: int = 0
        while i < got:
            ft: Ty = si.fields[i].ty
            if assignable(ft, arg_tys[i]) == 0:
                self.fail(line, "argument " + str(i + 1) + " of '" + sname + "' expects '" + ty_name(ft) + "', got '" + ty_name(arg_tys[i]) + "'")
            i += 1
        return t_struct(sname)

    # ────────── None 窄化（R30） ──────────
    def save_narrow(self, v: Var) -> None:
        ns: NarrowSave = NarrowSave()
        ns.var = v
        ns.old = v.ty
        self.narrow_stack.append(ns)

    def restore_narrow(self, mark: int) -> None:
        while len(self.narrow_stack) > mark:
            ns: NarrowSave = self.narrow_stack.pop()
            ns.var.ty = ns.old

    def narrow_apply(self, name: str, pos: int) -> None:
        v: Var = self.find_var(name)
        if v.name == '':
            return
        if v.ty.k != 'union':
            return
        inner: Ty = t_unknown()
        has_none: int = 0
        for m in v.ty.elems:
            if m.k == 'none':
                has_none = 1
            elif inner.k == 'unknown':
                inner = m
        if has_none == 0:
            return
        if pos == 1:
            self.save_narrow(v)
            if inner.k == 'unknown':
                v.ty = t_unknown()
            else:
                v.ty = inner
        else:
            self.save_narrow(v)
            v.ty = Ty('none')

    def narrow_target(self, cond: Node) -> str:
        if cond.kind == 'CMP' and len(cond.kids) >= 2:
            left: Node = cond.kids[0]
            right: Node = cond.kids[1]
            is_none: int = 0
            if right.kind == 'LEAF' and right.head == 'Constant(None)' and left.kind == 'LEAF' and left.head.startswith('Name('):
                is_none = 1
            if left.kind == 'LEAF' and left.head == 'Constant(None)' and right.kind == 'LEAF' and right.head.startswith('Name('):
                is_none = 1
            if is_none == 1:
                if left.kind == 'LEAF' and left.head.startswith('Name('):
                    return harg(left.head)
                return harg(right.head)
        return ''

    def narrow_cond(self, cond: Node, truth: int) -> None:
        if cond.kind == '':
            return
        if cond.kind == 'BIN' and cond.head.startswith('UnaryOp('):
            if harg(cond.head) == 'not' and len(cond.kids) > 0:
                self.narrow_cond(cond.kids[0], 1 - truth)
            return
        if cond.kind == 'BIN' and cond.head.startswith('BoolOp('):
            op: str = harg(cond.head)
            if op == 'and' and truth == 1:
                for ck in cond.kids:
                    self.narrow_cond(ck, 1)
            elif op == 'or' and truth == 0:
                for ck2 in cond.kids:
                    self.narrow_cond(ck2, 0)
            return
        if cond.kind == 'CMP' and len(cond.kids) >= 2:
            op2: str = ''
            if len(cond.labels) > 0:
                op2 = cond.labels[0]
            left: Node = cond.kids[0]
            right: Node = cond.kids[1]
            if op2 != 'is' and op2 != 'is not':
                return
            left_none: int = 0
            right_none: int = 0
            if left.kind == 'LEAF' and left.head == 'Constant(None)':
                left_none = 1
            if right.kind == 'LEAF' and right.head == 'Constant(None)':
                right_none = 1
            if left_none + right_none != 1:
                return
            other: Node = left
            if left_none == 1:
                other = right
            nonnone: int = truth
            if op2 == 'is':
                nonnone = 1 - truth
            nm: str = ''
            if other.kind == 'LEAF' and other.head.startswith('Name('):
                nm = harg(other.head)
            elif other.kind == 'BIN' and other.head == 'NamedExpr' and len(other.kids) > 0:
                tnames: list[str] = []
                self.target_names(other.kids[0], tnames)
                if len(tnames) > 0:
                    nm = tnames[0]
            if nm != '':
                self.narrow_apply(nm, nonnone)
            return
        if cond.kind == 'LEAF' and cond.head.startswith('Name('):
            self.narrow_apply(harg(cond.head), truth)
            return
        if cond.kind == 'BIN' and cond.head == 'NamedExpr' and len(cond.kids) > 0:
            tnames2: list[str] = []
            self.target_names(cond.kids[0], tnames2)
            if len(tnames2) > 0:
                self.narrow_apply(tnames2[0], truth)

    def record_merge(self, names: list[str], tys: list[Ty], name: str, ty: Ty) -> None:
        i: int = 0
        while i < len(names):
            if names[i] == name:
                tys[i] = ty
                return
            i += 1
        names.append(name)
        tys.append(ty)

    def exec_if(self, st: Node, conds: list[Node], bodies: list[list[Node]], orelse: list[Node]) -> None:
        merge_names: list[str] = []
        merge_tys: list[Ty] = []
        i: int = 0
        while i < len(conds):
            mark: int = len(self.narrow_stack)
            j: int = 0
            while j < i:
                self.narrow_cond(conds[j], 0)
                j += 1
            self.narrow_cond(conds[i], 1)
            nm: str = self.narrow_target(conds[i])
            self.cur_line = st.line
            self.check_block(bodies[i])
            if nm != '':
                vv: Var = self.find_var(nm)
                if vv.name != '' and vv.ty.k != 'union' and vv.ty.k != 'none':
                    self.record_merge(merge_names, merge_tys, nm, vv.ty)
            self.restore_narrow(mark)
            i += 1
        if len(orelse) > 0:
            mark2: int = len(self.narrow_stack)
            j2: int = 0
            while j2 < len(conds):
                self.narrow_cond(conds[j2], 0)
                j2 += 1
            self.check_block(orelse)
            self.restore_narrow(mark2)
        mi: int = 0
        while mi < len(merge_names):
            vm: Var = self.find_var(merge_names[mi])
            if vm.name != '' and vm.ty.k == 'union':
                vm.ty = merge_tys[mi]
            mi += 1
        if len(orelse) == 0 and len(bodies) == len(conds) and len(bodies) > 0:
            allterm: int = 1
            for b in bodies:
                if len(b) == 0 or self.terminates(b[len(b) - 1]) == 0:
                    allterm = 0
            if allterm == 1:
                j3: int = 0
                while j3 < len(conds):
                    self.narrow_cond(conds[j3], 0)
                    j3 += 1

    def name_ty(self, name: str, line: int) -> Ty:
        v: Var = self.find_var(name)
        if v.name != '':
            if v.deleted == 1:
                self.fail(line, "name " + q(name) + " is not defined (deleted above)")
            if v.ty.k == 'cmod':
                self.fail(line, "cimport module cannot be used as a value")
            return v.ty
        f: FuncSig = self.find_func(name)
        if f.name != '':
            return t_unknown()
        if str_list_has(self.builtins, name) == 1:
            return t_unknown()
        if str_list_has(self.specials, name) == 1:
            return t_unknown()
        if self.lenient_undef > 0 or self.star_import == 1:
            return t_unknown()
        self.fail(line, "undefined name " + q(name))
        return t_unknown()

    def join_list(self, ts: list[Ty]) -> Ty:
        if len(ts) == 0:
            return t_unknown()
        acc: Ty = ts[0]
        i: int = 1
        while i < len(ts):
            acc = join_ty(acc, ts[i])
            i += 1
        return acc

    def unary_ty(self, op: str, t: Ty, line: int) -> Ty:
        if op == 'not':
            return Ty('bool')
        if is_duck(t.k) == 1:
            return t_unknown()
        if t.k == 'unknown' or t.k == 'union' or is_ext_kind(t.k) == 1:
            return t_unknown()
        if op == '-' or op == '+':
            if t.k == 'int':
                if t.is_lit == 1 and t.lit_ok == 1:
                    lit2: Ty = Ty('int')
                    lit2.is_lit = 1
                    lit2.lit_ok = 1
                    if op == '-':
                        lit2.lit = -t.lit
                    else:
                        lit2.lit = t.lit
                    return lit2
                return t
            if t.k == 'float':
                return t
            if t.k == 'bool':
                return Ty('int')
            self.fail(line, "bad operand type for unary " + op + ": " + q(ty_name(t)))
            return t_unknown()
        if op == '~':
            if is_int_kind(t.k) == 1:
                return Ty('int')
            self.fail(line, "bad operand type for unary ~: " + q(ty_name(t)))
            return t_unknown()
        return t_unknown()

    def binop_ty(self, op: str, l: Ty, r: Ty, line: int) -> Ty:
        if op == '<<' or op == '>>':
            if l.k == 'big' and (r.k == 'unknown' or r.k == 'union'):
                self.fail(line, "big shift requires a statically typed integer count; use cast_big(count)")
            if r.k == 'big' and l.k != 'big':
                self.fail(line, "a big shift count requires a big left operand")
        if l.k == 'union':
            self.union_maybe_none(l, line)
        if r.k == 'union':
            self.union_maybe_none(r, line)
        if is_duck(l.k) == 1 or is_duck(r.k) == 1:
            return t_unknown()
        if l.k == 'unknown' or r.k == 'unknown' or l.k == 'union' or r.k == 'union':
            return t_unknown()
        if is_ext_kind(l.k) == 1 or is_ext_kind(r.k) == 1:
            return t_unknown()
        if op == '%' and l.k == 'str':
            return Ty('str')
        if op == '%' and l.k == 'bytes':
            return Ty('bytes')
        if op == '|' and l.k == 'dict' and r.k == 'dict':
            return t_dict(join_ty(l.elems[0], r.elems[0]), join_ty(l.elems[1], r.elems[1]))
        if op == '%' and l.k == 'str':
            return Ty('str')
        if l.k == 'set' and r.k == 'set' and (op == '|' or op == '&' or op == '^' or op == '-'):
            return l
        if op == '+':
            if l.k == 'str' and r.k == 'str':
                return Ty('str')
            if l.k == 'bytes' and r.k == 'bytes':
                return Ty('bytes')
            if l.k == 'list' and r.k == 'list':
                return t_list(join_ty(l.elems[0], r.elems[0]))
            if l.k == 'tuple' and r.k == 'tuple':
                items: list[Ty] = []
                for e in l.elems:
                    items.append(e)
                for e2 in r.elems:
                    items.append(e2)
                return t_tuple(items)
            if l.k == 'list' and r.k == 'tuple':
                acc0: Ty = l.elems[0]
                for e3 in r.elems:
                    acc0 = join_ty(acc0, e3)
                return t_list(acc0)
            if l.k == 'tuple' and r.k == 'list':
                items3: list[Ty] = []
                for e4 in l.elems:
                    items3.append(e4)
                items3.append(r.elems[0])
                return t_tuple(items3)
            if is_num_kind(l.k) == 1 and is_num_kind(r.k) == 1:
                if l.k == 'float' or r.k == 'float':
                    return Ty('float')
                return Ty('int')
            self.fail(line, "unsupported operand type(s) for +: " + q(ty_name(l)) + " and " + q(ty_name(r)))
            return t_unknown()
        if op == '-':
            if is_num_kind(l.k) == 1 and is_num_kind(r.k) == 1:
                if l.k == 'float' or r.k == 'float':
                    return Ty('float')
                return Ty('int')
            self.fail(line, "unsupported operand type(s) for -: " + q(ty_name(l)) + " and " + q(ty_name(r)))
            return t_unknown()
        if op == '*':
            if is_num_kind(l.k) == 1 and is_num_kind(r.k) == 1:
                if l.k == 'float' or r.k == 'float':
                    return Ty('float')
                return Ty('int')
            if l.k == 'str' and is_int_kind(r.k) == 1:
                return Ty('str')
            if is_int_kind(l.k) == 1 and r.k == 'str':
                return Ty('str')
            if l.k == 'list' and is_int_kind(r.k) == 1:
                return l
            if is_int_kind(l.k) == 1 and r.k == 'list':
                return r
            if l.k == 'tuple' and is_int_kind(r.k) == 1:
                return l
            if is_int_kind(l.k) == 1 and r.k == 'tuple':
                return r
            if l.k == 'bytes' and is_int_kind(r.k) == 1:
                return Ty('bytes')
            self.fail(line, "unsupported operand type(s) for *: " + q(ty_name(l)) + " and " + q(ty_name(r)))
            return t_unknown()
        if op == '/':
            if is_num_kind(l.k) == 1 and is_num_kind(r.k) == 1:
                return Ty('float')
            self.fail(line, "unsupported operand type(s) for /: " + q(ty_name(l)) + " and " + q(ty_name(r)))
            return t_unknown()
        if op == '//' or op == '%':
            if is_num_kind(l.k) == 1 and is_num_kind(r.k) == 1:
                if l.k == 'float' or r.k == 'float':
                    return Ty('float')
                return Ty('int')
            self.fail(line, "unsupported operand type(s) for " + op + ": " + q(ty_name(l)) + " and " + q(ty_name(r)))
            return t_unknown()
        if op == '**':
            if is_num_kind(l.k) == 1 and is_num_kind(r.k) == 1:
                if l.k == 'float' or r.k == 'float':
                    return Ty('float')
                return Ty('int')
            self.fail(line, "unsupported operand type(s) for **: " + q(ty_name(l)) + " and " + q(ty_name(r)))
            return t_unknown()
        if op == '<<' or op == '>>' or op == '&' or op == '|' or op == '^':
            if is_int_kind(l.k) == 1 and is_int_kind(r.k) == 1:
                return Ty('int')
            self.fail(line, "unsupported operand type(s) for " + op + ": " + q(ty_name(l)) + " and " + q(ty_name(r)))
            return t_unknown()
        return t_unknown()

    def orderable(self, a: Ty, b: Ty) -> int:
        if a.k == 'unknown' or b.k == 'unknown' or a.k == 'union' or b.k == 'union':
            return 1
        if is_duck(a.k) == 1 or is_duck(b.k) == 1:
            return 1
        if is_num_kind(a.k) == 1 and is_num_kind(b.k) == 1:
            return 1
        if is_ext_kind(a.k) == 1 or is_ext_kind(b.k) == 1:
            return 1
        if a.k == 'set' and b.k == 'set':
            return 1
        if a.k == b.k:
            if a.k == 'str' or a.k == 'bytes':
                return 1
        return 0

    def compare_ty(self, n: Node) -> Ty:
        first: Ty = t_unknown()
        if len(n.kids) > 0:
            first = self.expr_ty(n.kids[0])
        i: int = 1
        while i < len(n.kids):
            right: Ty = self.expr_ty(n.kids[i])
            op: str = ''
            if i - 1 < len(n.labels):
                op = n.labels[i - 1]
            if op == '<' or op == '<=' or op == '>' or op == '>=':
                if self.orderable(first, right) == 0:
                    self.fail(self.cur_line, q(ty_name(first)) + " and " + q(ty_name(right)) + " are not orderable")
            first = right
            i += 1
        return Ty('bool')

    def subscript_ty(self, n: Node) -> Ty:
        bty: Ty = t_unknown()
        if len(n.kids) > 0:
            bty = self.expr_ty(n.kids[0])
        if bty.k == 'union':
            self.union_maybe_none(bty, self.cur_line)
            if len(n.kids) > 1:
                self.expr_ty(n.kids[1])
            return t_unknown()
        if is_duck(bty.k) == 1:
            if len(n.kids) > 1:
                self.expr_ty(n.kids[1])
            return t_unknown()
        if bty.k == 'cptr':
            if len(n.kids) > 1:
                self.expr_ty(n.kids[1])
            if len(bty.elems) > 0:
                return bty.elems[0]
            return t_unknown()
        if bty.k == 'buffer':
            if len(n.kids) > 1:
                self.expr_ty(n.kids[1])
            return t_unknown()
        if bty.k == 'structtime':
            if len(n.kids) > 1:
                self.expr_ty(n.kids[1])
            return t_unknown()
        if bty.k == 'deque':
            if len(n.kids) > 1:
                self.expr_ty(n.kids[1])
            return t_unknown()
        if bty.k == 'unknown' or bty.k == 'union':
            if len(n.kids) > 1:
                self.expr_ty(n.kids[1])
            return t_unknown()
        if is_ext_kind(bty.k) == 1:
            if len(n.kids) > 1:
                self.expr_ty(n.kids[1])
            return t_unknown()
        if len(n.kids) > 1:
            if self.is_slice_node(n.kids[1]) == 1:
                self.expr_ty(n.kids[1])
                if bty.k == 'str':
                    return Ty('str')
                if bty.k == 'bytes':
                    return Ty('bytes')
                if bty.k == 'range':
                    return Ty('range')
                return bty
            ity: Ty = self.expr_ty(n.kids[1])
            if bty.k == 'dict':
                if ity.k != 'unknown' and ity.k != 'union':
                    if assignable(bty.elems[0], ity) == 0:
                        self.fail(self.cur_line, "dict key type is " + q(ty_name(bty.elems[0])) + ", got " + q(ty_name(ity)))
                return bty.elems[1]
            if bty.k == 'list':
                return bty.elems[0]
            if bty.k == 'tuple':
                if n.kids[1].kind == 'LEAF' and n.kids[1].head.startswith('Constant('):
                    inner: str = harg(n.kids[1].head)
                    idx: int = 0
                    ok: int = 1
                    for cc in inner:
                        if cc < '0' or cc > '9':
                            ok = 0
                            break
                        idx = idx * 10 + ord(cc) - 48
                    if ok == 1 and idx < len(bty.elems):
                        return bty.elems[idx]
                return t_unknown()
            if bty.k == 'str':
                return Ty('str')
            if bty.k == 'bytes':
                return Ty('int')
            if bty.k == 'range':
                return Ty('int')
            self.fail(self.cur_line, q(ty_name(bty)) + " object is not subscriptable")
            return t_unknown()
        return t_unknown()

    def is_slice_node(self, n: Node) -> int:
        if n.kind == 'LABELED' and n.head == 'Slice':
            return 1
        if n.kind == 'CALL':
            for g in n.groups:
                if g.label == 'func:' and len(g.kids) > 0:
                    fn: Node = g.kids[0]
                    if fn.kind == 'LEAF' and fn.head.startswith('Name('):
                        if harg(fn.head) == 'slice':
                            return 1
        return 0

    def iter_elem(self, t: Ty, line: int) -> Ty:
        if t.k == 'list' or t.k == 'set':
            return t.elems[0]
        if t.k == 'str':
            return Ty('str')
        if t.k == 'bytes':
            return Ty('int')
        if t.k == 'dict':
            return t.elems[0]
        if t.k == 'range':
            return Ty('int')
        if t.k == 'tuple':
            return t_unknown()
        if t.k == 'gen':
            if len(t.elems) > 0:
                return t.elems[0]
            return t_unknown()
        if is_duck(t.k) == 1:
            return t_unknown()
        if t.k == 'deque' or t.k == 'structtime':
            return t_unknown()
        if t.k == 'unknown' or t.k == 'union' or t.k == 'class':
            return t_unknown()
        if is_ext_kind(t.k) == 1:
            return t_unknown()
        if t.k == 'range':
            return Ty('int')
        if t.k == 'file':
            return Ty('str')
        self.fail(line, q(ty_name(t)) + " object is not iterable")
        return t_unknown()

    def call_ty(self, n: Node) -> Ty:
        fnode: Node = Node()
        arg_nodes: list[Node] = []
        kw_names: list[str] = []
        kw_nodes: list[Node] = []
        for g in n.groups:
            if g.label == 'func:' and len(g.kids) > 0:
                fnode = g.kids[0]
            elif g.label == 'args:':
                for kid in g.kids:
                    arg_nodes.append(kid)
            elif g.label.startswith('keyword '):
                kw_names.append(g.label[8:len(g.label) - 1])
                if len(g.kids) > 0:
                    kw_nodes.append(g.kids[0])
        arg_tys: list[Ty] = []
        star_unknown: int = 0
        for an in arg_nodes:
            if an.kind == 'BIN' and an.head == 'Starred':
                in0: Node = Node()
                if len(an.kids) > 0:
                    in0 = an.kids[0]
                    ity: Ty = self.expr_ty(in0)
                    if in0.kind == 'SEQ' and (in0.head == 'Tuple' or in0.head == 'List'):
                        j0: int = 0
                        while j0 < len(in0.kids):
                            arg_tys.append(t_unknown())
                            j0 += 1
                    elif ity.k == 'tuple' and len(ity.elems) > 0:
                        j1: int = 0
                        while j1 < len(ity.elems):
                            arg_tys.append(t_unknown())
                            j1 += 1
                    else:
                        star_unknown = 1
                else:
                    star_unknown = 1
            else:
                arg_tys.append(self.expr_ty(an))
        kw_tys: list[Ty] = []
        for kn in kw_nodes:
            kw_tys.append(self.expr_ty(kn))
        if fnode.kind == 'LEAF' and fnode.head.startswith('Name('):
            fname: str = harg(fnode.head)
            sig: FuncSig = self.find_func(fname)
            if sig.name != '':
                if star_unknown == 0:
                    self.check_call_sig(sig, fname, arg_tys, arg_nodes, kw_names, kw_tys, self.cur_line)
                return sig.ret
            if fname == 'setattr' or fname == 'delattr':
                if len(arg_nodes) > 0:
                    n0: Node = arg_nodes[0]
                    if n0.kind == 'LEAF' and n0.head.startswith('Name('):
                        vv0: Var = self.find_var(harg(n0.head))
                        if vv0.name != '' and vv0.ty.k == 'class':
                            cd0: ClassInfo = self.find_class(vv0.ty.clsname)
                            if cd0.name != '':
                                cd0.has_getattr = 1
            if str_list_has(self.builtins, fname) == 1:
                return self.builtin_ty(fname, arg_tys, arg_nodes, kw_names, kw_tys, self.cur_line)
            if self.find_class(fname).name != '' or self.find_struct(fname).name != '':
                return self.class_ctor_ty(fname, arg_tys, kw_names, kw_tys, self.cur_line)
            v: Var = self.find_var(fname)
            if v.name != '':
                if v.deleted == 1:
                    self.fail(self.cur_line, "name " + q(fname) + " is not defined (deleted above)")
                if v.ty.k == 'int' or v.ty.k == 'float' or v.ty.k == 'str' or v.ty.k == 'bool':
                    self.fail(self.cur_line, q(ty_name(v.ty)) + " object is not callable")
                if v.ty.k == 'none':
                    self.fail(self.cur_line, "None object is not callable")
                if v.ty.k == 'list' or v.ty.k == 'dict' or v.ty.k == 'tuple' or v.ty.k == 'set':
                    self.fail(self.cur_line, q(ty_name(v.ty)) + " object is not callable")
                if v.ty.k == 'classobj':
                    return self.class_ctor_ty(v.ty.clsname, arg_tys, kw_names, kw_tys, self.cur_line)
                if v.ty.k == 'cfunc':
                    if len(kw_names) > 0:
                        self.fail(self.cur_line, "C function does not take keyword arguments")
                    return t_unknown()
                return t_unknown()
            self.name_ty(fname, self.cur_line)
            return t_unknown()
        if fnode.kind == 'BIN' and fnode.head.startswith('Attribute('):
            mname: str = harg(fnode.head)
            if len(mname) > 0 and mname[0] == '.':
                mname = mname[1:]
            bty: Ty = t_unknown()
            if len(fnode.kids) > 0:
                bty = self.base_ty_quiet(fnode.kids[0])
            if bty.k == 'cmod':
                for an2 in arg_nodes:
                    if an2.kind == 'LAMBDA':
                        self.fail(self.cur_line, "lambda cannot be used as a C callback")
            return self.method_ty(bty, mname, arg_tys, len(kw_names), self.cur_line)
        self.expr_ty(fnode)
        return t_unknown()

    def check_call_sig(self, sig: FuncSig, fname: str, arg_tys: list[Ty], arg_nodes: list[Node], kw_names: list[str], kw_tys: list[Ty], line: int) -> None:
        npos: int = len(arg_tys)
        np: int = len(sig.pos_names)
        ndef: int = 0
        for d in sig.pos_defs:
            if d == 1:
                ndef += 1
        maxpos: int = np
        minpos: int = np - ndef
        if npos > maxpos and sig.has_vararg == 0:
            nargss: str = " positional arguments"
            were: str = " were given"
            if maxpos == 1:
                nargss = " positional argument"
            if npos == 1:
                were = " was given"
            self.fail(line, "function " + q(fname) + " takes " + str(maxpos) + nargss + " but " + str(npos) + were)
        i: int = 0
        while i < npos and i < np:
            want: Ty = sig.pos_tys[i]
            got: Ty = arg_tys[i]
            if want.k != 'unknown' and got.k != 'unknown' and assignable(want, got) == 0:
                self.fail(line, "argument " + q(sig.pos_names[i]) + " of " + q(fname) + " expects " + q(ty_name(want)) + ", got " + q(ty_name(got)))
            i += 1
        provided: list[str] = []
        j: int = 0
        while j < len(kw_names):
            kn: str = kw_names[j]
            kty: Ty = kw_tys[j]
            po: int = 0
            pi: int = 0
            while pi < np:
                if sig.pos_names[pi] == kn:
                    if pi < sig.posonly:
                        po = 1
                    break
                pi += 1
            if po == 1:
                if sig.pos_defs[pi] == 0:
                    self.fail(line, q(kn) + " is a positional-only argument of " + q(fname))
            if pi < np:
                if pi < npos:
                    self.fail(line, q(fname) + " got multiple values for argument " + q(kn))
                if sig.pos_tys[pi].k != 'unknown' and kty.k != 'unknown' and assignable(sig.pos_tys[pi], kty) == 0:
                    self.fail(line, "argument " + q(kn) + " of " + q(fname) + " expects " + q(ty_name(sig.pos_tys[pi])) + ", got " + q(ty_name(kty)))
                provided.append(kn)
            else:
                ki: int = 0
                found: int = 0
                while ki < len(sig.kw_names):
                    if sig.kw_names[ki] == kn:
                        found = 1
                        if sig.kw_tys[ki].k != 'unknown' and kty.k != 'unknown' and assignable(sig.kw_tys[ki], kty) == 0:
                            self.fail(line, "argument " + q(kn) + " of " + q(fname) + " expects " + q(ty_name(sig.kw_tys[ki])) + ", got " + q(ty_name(kty)))
                        break
                    ki += 1
                if found == 0:
                    if sig.has_kwarg == 1:
                        provided.append(kn)
                    else:
                        self.fail(line, q(fname) + " got an unexpected keyword argument " + q(kn))
            j += 1
        mi: int = npos
        while mi < minpos:
            if str_list_has(kw_names, sig.pos_names[mi]) == 0:
                self.fail(line, "function " + q(fname) + " missing required argument: " + q(sig.pos_names[mi]))
            mi += 1
        ki2: int = 0
        while ki2 < len(sig.kw_names):
            if sig.kw_defs[ki2] == 0 and str_list_has(provided, sig.kw_names[ki2]) == 0 and str_list_has(kw_names, sig.kw_names[ki2]) == 0:
                self.fail(line, "function " + q(fname) + " missing required argument: " + q(sig.kw_names[ki2]))
            ki2 += 1

    def method_ty(self, bty: Ty, name: str, arg_tys: list[Ty], nkw: int, line: int) -> Ty:
        if bty.k == 'unknown' or bty.k == 'union' or is_ext_kind(bty.k) == 1:
            return t_unknown()
        if bty.k == 'module':
            return self.check_module_call(bty.clsname, name, arg_tys, line)
        if bty.k == 'structtime' or bty.k == 'deque':
            return t_unknown()
        if bty.k == 'gen':
            if name == 'send' and len(arg_tys) > 0 and len(bty.elems) > 1:
                want: Ty = bty.elems[1]
                if want.k != 'unknown' and arg_tys[0].k != 'unknown' and assignable(want, arg_tys[0]) == 0:
                    self.fail(line, "send() expects " + q(ty_name(want)) + ", got " + q(ty_name(arg_tys[0])))
            return t_unknown()
        if bty.k == 'cmod':
            return self.check_cmod_call(bty.clsname, name, arg_tys, nkw, line)
        if bty.k == 'cfunc':
            if nkw > 0:
                self.fail(line, "C function does not take keyword arguments")
            return t_unknown()
        if bty.k == 'classobj':
            ci: ClassInfo = self.find_class(bty.clsname)
            if ci.name == '':
                return t_unknown()
            m: MethodInfo = self.class_method(ci, name)
            if m.name == '':
                return t_unknown()
            if m.kind == 'inst' and nkw == 0:
                self.check_call_sig(m.sig, name, arg_tys, [], [], [], line)
            return m.sig.ret
        if bty.k == 'class':
            ci2: ClassInfo = self.find_class(bty.clsname)
            if ci2.name == '':
                return t_unknown()
            m2: MethodInfo = self.class_method(ci2, name)
            if m2.name == '':
                if self.class_has_attr(ci2, name) == 1:
                    return t_unknown()
                if len(name) > 4 and name[0] == '_' and name[1] == '_' and name[len(name) - 1] == '_' and name[len(name) - 2] == '_':
                    return t_unknown()
                if ci2.uncertain == 1 or ci2.unknown_base == 1 or ci2.has_getattr == 1 or self.lenient_attr > 0:
                    return t_unknown()
                self.fail(line, "'" + ci2.name + "' object has no method '" + name + "'")
                return t_unknown()
            if m2.kind == 'dyn':
                return t_unknown()
            msig: FuncSig = m2.sig
            self.check_method_default_use(m2, msig, arg_tys, nkw, line)
            if nkw == 0:
                if m2.kind == 'inst' or m2.kind == 'class':
                    self.check_call_sig(self.strip_self_sig(msig), m2.name, arg_tys, [], [], [], line)
                elif m2.kind == 'static':
                    self.check_call_sig(msig, m2.name, arg_tys, [], [], [], line)
            return msig.ret
        if bty.k == 'struct':
            return t_unknown()
        if nkw > 0:
            return t_unknown()
        if bty.k == 'int' or bty.k == 'float' or bty.k == 'bool':
            if name == 'bit_length' or name == 'bit_count':
                return Ty('int')
            if name == 'as_integer_ratio':
                return t_tuple([t_scalar('int'), t_scalar('int')])
            if name == 'is_integer':
                return Ty('bool')
            if name == 'to_bytes' or name == 'hex' or name == 'fromhex' or name == 'from_bytes':
                return t_unknown()
            if name == 'conjugate' or name == 'real' or name == 'imag' or name == 'numerator' or name == 'denominator':
                return bty
            self.fail(line, q(ty_name(bty)) + " object has no method " + q(name))
            return t_unknown()
        if bty.k == 'str':
            if name == 'upper' or name == 'lower' or name == 'strip' or name == 'lstrip' or name == 'rstrip':
                return Ty('str')
            if name == 'title' or name == 'capitalize' or name == 'casefold' or name == 'swapcase':
                return Ty('str')
            if name == 'removeprefix' or name == 'removesuffix':
                return Ty('str')
            if name == 'split' or name == 'rsplit' or name == 'splitlines':
                return t_list(t_scalar('str'))
            if name == 'join':
                return Ty('str')
            if name == 'replace':
                return Ty('str')
            if name == 'find' or name == 'rfind' or name == 'count' or name == 'index' or name == 'rindex':
                return Ty('int')
            if name == 'startswith' or name == 'endswith':
                return Ty('bool')
            if name == 'isdigit' or name == 'isalpha' or name == 'isspace' or name == 'isupper' or name == 'islower':
                return Ty('bool')
            if name == 'isnumeric' or name == 'isalnum' or name == 'isdecimal' or name == 'isidentifier':
                return Ty('bool')
            if name == 'isprintable' or name == 'istitle' or name == 'isascii':
                return Ty('bool')
            if name == 'format' or name == 'format_map':
                return Ty('str')
            if name == 'zfill' or name == 'ljust' or name == 'rjust' or name == 'center':
                return Ty('str')
            if name == 'expandtabs' or name == 'translate':
                return Ty('str')
            if name == 'partition' or name == 'rpartition':
                return t_tuple([t_scalar('str'), t_scalar('str'), t_scalar('str')])
            if name == 'encode':
                return Ty('bytes')
            if name == 'decode':
                return Ty('str')
            if name == 'maketrans':
                return t_unknown()
            self.fail(line, q(ty_name(bty)) + " object has no method " + q(name))
            return t_unknown()
        if bty.k == 'list':
            e: Ty = bty.elems[0]
            if name == 'append':
                if len(arg_tys) == 1:
                    if e.k == 'none' or e.k == 'unknown':
                        return t_unknown()
                    if e.k == 'int' and arg_tys[0].k == 'float' and e.locked == 0:
                        return t_unknown()
                    if e.k != 'unknown' and arg_tys[0].k != 'unknown' and assignable(e, arg_tys[0]) == 0:
                        self.fail(line, "list element type is " + q(ty_name(e)) + ", got " + q(ty_name(arg_tys[0])))
                return t_unknown()
            if name == 'extend':
                if len(arg_tys) == 1:
                    ie: Ty = self.iter_elem(arg_tys[0], line)
                    if e.k != 'unknown' and ie.k != 'unknown' and assignable(e, ie) == 0:
                        self.fail(line, "list element type is " + q(ty_name(e)) + ", got " + q(ty_name(ie)))
                return t_unknown()
            if name == 'insert':
                if len(arg_tys) == 2:
                    if e.k != 'unknown' and arg_tys[1].k != 'unknown' and assignable(e, arg_tys[1]) == 0:
                        self.fail(line, "list element type is " + q(ty_name(e)) + ", got " + q(ty_name(arg_tys[1])))
                return t_unknown()
            if name == 'remove':
                return t_unknown()
            if name == 'pop':
                return e
            if name == 'index' or name == 'count':
                return Ty('int')
            if name == 'sort' or name == 'reverse' or name == 'clear':
                return t_unknown()
            if name == 'copy':
                return bty
            self.fail(line, q(ty_name(bty)) + " object has no method " + q(name))
            return t_unknown()
        if bty.k == 'dict':
            kt: Ty = bty.elems[0]
            vt: Ty = bty.elems[1]
            if name == 'get':
                if len(arg_tys) > 0:
                    if kt.k != 'unknown' and arg_tys[0].k != 'unknown' and assignable(kt, arg_tys[0]) == 0:
                        self.fail(line, "dict key type is " + q(ty_name(kt)) + ", got " + q(ty_name(arg_tys[0])))
                return vt
            if name == 'keys':
                return t_list(kt)
            if name == 'values':
                return t_list(vt)
            if name == 'items':
                return t_list(t_tuple([kt, vt]))
            if name == 'pop':
                return vt
            if name == 'setdefault':
                return vt
            if name == 'update' or name == 'clear':
                return t_unknown()
            if name == 'copy':
                return bty
            if name == 'popitem':
                return t_tuple([kt, vt])
            if name == 'most_common':
                return t_list(t_tuple([kt, t_scalar('int')]))
            self.fail(line, q(ty_name(bty)) + " object has no method " + q(name))
            return t_unknown()
        if bty.k == 'tuple':
            if name == 'count' or name == 'index':
                return Ty('int')
            self.fail(line, q(ty_name(bty)) + " object has no method " + q(name))
            return t_unknown()
        if bty.k == 'bytes':
            if name == 'decode':
                return Ty('str')
            if name == 'upper' or name == 'lower' or name == 'strip' or name == 'lstrip' or name == 'rstrip':
                return Ty('bytes')
            if name == 'capitalize' or name == 'title' or name == 'swapcase':
                return Ty('bytes')
            if name == 'startswith' or name == 'endswith':
                return Ty('bool')
            if name == 'find' or name == 'rfind' or name == 'rindex' or name == 'count':
                return Ty('int')
            if name == 'join' or name == 'replace' or name == 'translate':
                return Ty('bytes')
            if name == 'isascii':
                return Ty('bool')
            if name == 'split':
                return t_list(Ty('bytes'))
            if name == 'partition' or name == 'rpartition':
                return t_tuple([Ty('bytes'), Ty('bytes'), Ty('bytes')])
            if name == 'hex':
                return Ty('str')
            self.fail(line, "bytes has no method " + q(name))
            return t_unknown()
        if bty.k == 'set':
            if name == 'add' or name == 'remove' or name == 'discard':
                return t_unknown()
            if name == 'pop':
                return bty.elems[0]
            if name == 'clear' or name == 'update':
                return t_unknown()
            if name == 'copy' or name == 'union' or name == 'intersection' or name == 'difference' or name == 'symmetric_difference':
                return bty
            if name == 'difference_update' or name == 'intersection_update' or name == 'symmetric_difference_update':
                return t_unknown()
            if name == 'issubset' or name == 'issuperset' or name == 'isdisjoint':
                return Ty('bool')
            self.fail(line, q(ty_name(bty)) + " object has no method " + q(name))
            return t_unknown()
        if bty.k == 'file':
            if name == 'read' or name == 'readline':
                return Ty('str')
            if name == 'readlines':
                return t_list(Ty('str'))
            if name == 'write' or name == 'seek' or name == 'tell' or name == 'fileno' or name == 'truncate':
                return Ty('int')
            if name == 'writelines':
                return t_unknown()
            if name == 'isatty' or name == 'readable' or name == 'writable' or name == 'seekable':
                return Ty('bool')
            if name == 'close' or name == 'flush' or name == '__exit__':
                return t_unknown()
            if name == '__enter__':
                return bty
            self.fail(line, "file object has no method " + q(name))
            return t_unknown()
        return t_unknown()

    def builtin_ty(self, fname: str, arg_tys: list[Ty], arg_nodes: list[Node], kw_names: list[str], kw_tys: list[Ty], line: int) -> Ty:
        if fname == 'print':
            jj: int = 0
            while jj < len(arg_tys):
                if arg_tys[jj].k == 'struct':
                    self.fail(line, "cannot print a struct value; print its fields instead")
                jj += 1
            j: int = 0
            while j < len(kw_names):
                kw: str = kw_names[j]
                if kw == 'sep':
                    if kw_tys[j].k != 'unknown' and kw_tys[j].k != 'str':
                        self.fail(line, "print() " + q('sep') + " must be a string, got " + q(ty_name(kw_tys[j])))
                elif kw == 'end' or kw == 'file' or kw == 'flush':
                    pass
                else:
                    self.fail(line, "print() got an unexpected keyword argument " + q(kw))
                j += 1
            return t_unknown()
        if fname == 'len':
            if len(arg_tys) == 1:
                t: Ty = arg_tys[0]
                if is_duck(t.k) == 1:
                    return Ty('int')
                if t.k == 'int' or t.k == 'float' or t.k == 'bool':
                    self.fail(line, "object of type " + q(ty_name(t)) + " has no len()")
                if t.k == 'none':
                    self.fail(line, "object of type " + q('None') + " has no len()")
            return Ty('int')
        if fname == 'range':
            return Ty('range')
        if fname == 'int':
            if len(arg_tys) == 1:
                t2: Ty = arg_tys[0]
                if is_duck(t2.k) == 1:
                    return Ty('int')
                if is_num_kind(t2.k) == 0 and t2.k != 'str' and t2.k != 'bytes' and t2.k != 'unknown' and t2.k != 'union' and t2.k != 'bool' and is_ext_kind(t2.k) == 0:
                    self.fail(line, "int() argument must be a number or a string, not " + q(ty_name(t2)))
            return Ty('int')
        if fname == 'float':
            if len(arg_tys) == 1:
                t3: Ty = arg_tys[0]
                if is_duck(t3.k) == 1:
                    return Ty('float')
                if is_num_kind(t3.k) == 0 and t3.k != 'str' and t3.k != 'bytes' and t3.k != 'unknown' and t3.k != 'union' and is_ext_kind(t3.k) == 0:
                    self.fail(line, "float() argument must be a number or a string, not " + q(ty_name(t3)))
            return Ty('float')
        if fname == 'str':
            return Ty('str')
        if fname == 'bool':
            return Ty('bool')
        if fname == 'open':
            return Ty('file')
        if fname == 'abs':
            if len(arg_tys) == 1:
                if arg_tys[0].k == 'int' or arg_tys[0].k == 'float':
                    return arg_tys[0]
            return t_unknown()
        if fname == 'min' or fname == 'max':
            if len(arg_tys) == 1:
                if arg_tys[0].k == 'list' or arg_tys[0].k == 'set':
                    return arg_tys[0].elems[0]
                return t_unknown()
            if len(arg_tys) > 1:
                acc: Ty = arg_tys[0]
                i2: int = 1
                while i2 < len(arg_tys):
                    acc = join_ty(acc, arg_tys[i2])
                    i2 += 1
                return acc
            return t_unknown()
        if fname == 'sorted':
            if len(arg_tys) > 0:
                if arg_tys[0].k == 'list' or arg_tys[0].k == 'tuple' or arg_tys[0].k == 'set':
                    return t_list(arg_tys[0].elems[0])
                if arg_tys[0].k == 'str':
                    return t_list(Ty('str'))
            return t_unknown()
        if fname == 'sum':
            return Ty('int')
        if fname == 'isinstance' or fname == 'issubclass' or fname == 'hasattr' or fname == 'callable':
            return Ty('bool')
        if fname == 'input':
            return Ty('str')
        if fname == 'ord':
            return Ty('int')
        if fname == 'chr':
            return Ty('str')
        if fname == 'repr' or fname == 'ascii' or fname == 'hex' or fname == 'bin' or fname == 'oct' or fname == 'format':
            return Ty('str')
        if fname == 'divmod':
            return t_tuple([Ty('int'), Ty('int')])
        if fname == 'round' or fname == 'pow':
            if len(arg_tys) > 0 and arg_tys[0].k == 'float':
                return Ty('float')
            return Ty('int')
        if fname == 'list':
            if len(arg_tys) == 1:
                if arg_tys[0].k == 'list' or arg_tys[0].k == 'set':
                    return t_list(arg_tys[0].elems[0])
                if arg_tys[0].k == 'str':
                    return t_list(Ty('str'))
                if arg_tys[0].k == 'range':
                    return t_list(t_scalar('int'))
                if arg_tys[0].k == 'dict':
                    return t_list(arg_tys[0].elems[0])
            return t_list(t_unknown())
        if fname == 'dict':
            return t_dict(t_unknown(), t_unknown())
        if fname == 'set' or fname == 'frozenset':
            if len(arg_tys) == 1:
                if arg_tys[0].k == 'list' or arg_tys[0].k == 'set' or arg_tys[0].k == 'tuple':
                    return t_set(arg_tys[0].elems[0])
            return t_set(t_unknown())
        if fname == 'tuple':
            return t_tuple([])
        if fname == 'cast_big':
            return Ty('big')
        if fname == 'cast_int':
            return Ty('int')
        if fname == 'cast_i8':
            return Ty('i8')
        if fname == 'cast_i16':
            return Ty('i16')
        if fname == 'cast_i32':
            return Ty('i32')
        if fname == 'cast_i64':
            return Ty('i64')
        if fname == 'cast_u8':
            return Ty('u8')
        if fname == 'cast_u16':
            return Ty('u16')
        if fname == 'cast_u32':
            return Ty('u32')
        if fname == 'cast_u64':
            return Ty('u64')
        if fname == 'cast_f32':
            return Ty('f32')
        if fname == 'cast_f64':
            return Ty('f64')
        if fname == 'buffer' or fname.startswith('buffer_'):
            bt: Ty = Ty('buffer')
            if fname == 'buffer_i8' or fname == 'buffer_u8':
                bt.bwidth = 1
            elif fname == 'buffer_i16' or fname == 'buffer_u16':
                bt.bwidth = 2
            elif fname == 'buffer_i32' or fname == 'buffer_u32' or fname == 'buffer_f32':
                bt.bwidth = 4
            elif fname == 'buffer_i64' or fname == 'buffer_u64' or fname == 'buffer_f64':
                bt.bwidth = 8
            return bt
        return t_unknown()

    def has_break(self, st: Node) -> int:
        if st.kind == 'LEAF' and st.head == 'Break':
            return 1
        if st.kind == 'WHILE' or st.kind == 'FOR':
            return 0
        for g in st.groups:
            for kid in g.kids:
                if self.has_break(kid) == 1:
                    return 1
        for kid2 in st.kids:
            if self.has_break(kid2) == 1:
                return 1
        return 0

    def has_yield(self, st: Node) -> int:
        if st.kind == 'FUNCDEF' or st.kind == 'LAMBDA':
            return 0
        if st.kind == 'BIN' and (st.head == 'Yield' or st.head == 'YieldFrom'):
            return 1
        for g in st.groups:
            for kid in g.kids:
                if self.has_yield(kid) == 1:
                    return 1
        for kid2 in st.kids:
            if self.has_yield(kid2) == 1:
                return 1
        return 0

    def terminates(self, st: Node) -> int:
        if st.kind == 'BIN':
            if st.head == 'Return' or st.head == 'Raise':
                return 1
            return 0
        if st.kind == 'IF':
            bodies: list[list[Node]] = []
            has_else: int = 0
            for g in st.groups:
                if g.label == 'body:' or g.label == 'orelse:':
                    bodies.append(g.kids)
                    if g.label == 'orelse:':
                        has_else = 1
            if has_else == 0 or len(bodies) < 2:
                return 0
            any_unknown: int = 0
            for b in bodies:
                if len(b) == 0:
                    return 0
                tlast: int = self.terminates(b[len(b) - 1])
                if tlast == 0:
                    return 0
                if tlast == 2:
                    any_unknown = 1
            if any_unknown == 1:
                return 2
            return 1
        if st.kind == 'WHILE':
            cond_true: int = 0
            for g2 in st.groups:
                if g2.label == 'cond:' and len(g2.kids) > 0:
                    if g2.kids[0].kind == 'LEAF' and g2.kids[0].head == 'Constant(True)':
                        cond_true = 1
                    if g2.kids[0].kind == 'LEAF' and g2.kids[0].head == 'Constant(1)':
                        cond_true = 1
                elif g2.label == 'body:':
                    for kid in g2.kids:
                        if self.has_break(kid) == 1:
                            return 0
            if cond_true == 1:
                return 1
            return 2
        if st.kind == 'FOR' or st.kind == 'TRY' or st.kind == 'WITH' or st.kind == 'MATCH' or st.kind == 'LABELED':
            return 2
        return 0

    def check_funcdef(self, st: Node) -> None:
        nm: str = strip_async_name(harg(st.head))
        sig: FuncSig = self.find_func(nm)
        if sig.name == '':
            sig = self.parse_sig(st)
        body: list[Node] = []
        for g in st.groups:
            if g.label == 'body:':
                body = g.kids
        saved_del: list[Var] = []
        si0: int = 0
        while si0 < len(self.scopes):
            for v0 in self.scopes[si0]:
                if v0.deleted == 1:
                    v0.deleted = 0
                    saved_del.append(v0)
            si0 += 1
        self.scopes.append([])
        self.in_function += 1
        old_sig: FuncSig = self.cur_sig
        old_has: int = self.has_cur_sig
        old_async: int = self.cur_async
        if st.head.endswith(' async'):
            self.cur_async = 1
        else:
            self.cur_async = 0
        self.cur_sig = sig
        self.has_cur_sig = 1
        i: int = 0
        while i < len(sig.pos_names):
            self.bind_param(sig.pos_names[i], sig.pos_tys[i])
            i += 1
        j: int = 0
        while j < len(sig.kw_names):
            self.bind_param(sig.kw_names[j], sig.kw_tys[j])
            j += 1
        for e in st.params.split(' '):
            if e.startswith('*') and len(e) > 1:
                if e.startswith('**'):
                    self.bind_scope(e[2:], t_dict(t_unknown(), t_unknown()))
                else:
                    self.bind_scope(e[1:], t_list(t_unknown()))
        self.collect_targets(body)
        self.check_block(body)
        if sig.has_ret == 1 and sig.ret.k != 'unknown' and sig.ret.k != 'none':
            if self.has_yield_in(body) == 0 and len(body) > 0:
                if self.terminates(body[len(body) - 1]) == 0:
                    self.fail(sig.line, q(sig.name) + " may not return a value on all paths")
        self.scopes.pop()
        self.in_function -= 1
        for vr in saved_del:
            vr.deleted = 1
        self.cur_sig = old_sig
        self.has_cur_sig = old_has
        self.cur_async = old_async

    def check_classdef(self, st: Node) -> None:
        cname: str = harg(st.head)
        is_dc: int = 0
        for dec in st.decorators:
            if dec.kind == 'CALL':
                fn: Node = Node()
                for g in dec.groups:
                    if g.label == 'func:' and len(g.kids) > 0:
                        fn = g.kids[0]
                if fn.kind == 'LEAF' and fn.head.startswith('Name('):
                    if harg(fn.head) == 'dataclass':
                        is_dc = 1
                        for g2 in dec.groups:
                            if not g2.label.startswith('keyword '):
                                continue
                            opt: str = g2.label[8:len(g2.label) - 1]
                            vnode: Node = Node()
                            if len(g2.kids) > 0:
                                vnode = g2.kids[0]
                            if opt == 'order' or opt == 'kw_only' or opt == 'slots' or opt == 'unsafe_hash':
                                self.fail(st.line, "dataclass " + q(cname) + ": decorator option " + q(opt) + " is not supported (order/kw_only/slots/unsafe_hash/init=False/repr=False/eq=False) (lang-gaps v1)")
                            if opt == 'init' or opt == 'repr' or opt == 'eq':
                                if vnode.kind == 'LEAF' and vnode.head == 'Constant(False)':
                                    self.fail(st.line, "dataclass " + q(cname) + ": decorator option " + q(opt + '=False') + " is not supported (order/kw_only/slots/unsafe_hash/init=False/repr=False/eq=False) (lang-gaps v1)")
                            if opt == 'frozen':
                                if vnode.kind != 'LEAF' or (vnode.head != 'Constant(True)' and vnode.head != 'Constant(False)'):
                                    self.fail(st.line, "dataclass " + q(cname) + ": decorator option 'frozen' must be a bool literal (lang-gaps v1)")
            elif dec.kind == 'LEAF' and dec.head.startswith('Name('):
                if harg(dec.head) == 'dataclass':
                    is_dc = 1
        body: list[Node] = []
        for gb in st.groups:
            if gb.label == 'body:':
                body = gb.kids
        if is_dc == 0:
            for bst in body:
                if bst.kind != 'FUNCDEF':
                    continue
                decorated: int = 0
                if len(bst.groups) > 0 and bst.groups[0].label == 'decorator:':
                    decorated = 1
                if decorated == 1:
                    continue
                msig: FuncSig = self.parse_sig(bst)
                if len(msig.pos_names) == 0 or msig.pos_names[0] != 'self':
                    self.fail(bst.line, q(msig.name) + " must take 'self' as first parameter")
            self.check_class_body_order(body)
            self.check_dunder_returns(body)
            return
        if len(st.kids) > 0:
            self.fail(st.line, "dataclass " + q(cname) + ": dataclass inheritance is not supported (lang-gaps v1)")
        seen_default: int = 0
        for bst2 in body:
            if bst2.kind != 'LABELED' or bst2.head != 'AnnAssign':
                continue
            fname: str = ''
            fval: Node = Node()
            has_val: int = 0
            for g3 in bst2.groups:
                if g3.label == 'target:' and len(g3.kids) > 0:
                    tn: Node = g3.kids[0]
                    if tn.kind == 'LEAF' and tn.head.startswith('Name('):
                        fname = harg(tn.head)
                elif g3.label == 'value:' and len(g3.kids) > 0:
                    fval = g3.kids[0]
                    has_val = 1
            if has_val == 0:
                if seen_default == 1:
                    self.fail(st.line, "dataclass " + q(cname) + ": non-default argument " + q(fname) + " follows default argument (lang-gaps v1)")
                continue
            seen_default = 1
            is_mut: int = 0
            if fval.kind == 'SEQ' and (fval.head == 'List' or fval.head == 'Set'):
                is_mut = 1
            if fval.kind == 'LABELED' and fval.head == 'Dict':
                is_mut = 1
            if fval.kind == 'BIN' and fval.head == 'BinOp(**)':
                if len(fval.kids) > 1:
                    expn: Node = fval.kids[1]
                    if expn.kind == 'LEAF' and expn.head.startswith('Constant('):
                        expv: int = 0
                        eok: int = 1
                        for ec in harg(expn.head):
                            if ec < '0' or ec > '9':
                                eok = 0
                                break
                            expv = expv * 10 + ord(ec) - 48
                        if eok == 1 and expv >= 64:
                            self.fail(st.line, "dataclass " + q(cname) + ": non-literal default for field " + q(fname) + " (lang-gaps v1)")
            if fval.kind == 'CALL':
                ffn: Node = Node()
                for g4 in fval.groups:
                    if g4.label == 'func:' and len(g4.kids) > 0:
                        ffn = g4.kids[0]
                ffc: str = ''
                if ffn.kind == 'LEAF' and ffn.head.startswith('Name('):
                    ffc = harg(ffn.head)
                if ffc == 'list' or ffc == 'dict' or ffc == 'set' or ffc == 'bytearray':
                    is_mut = 1
                elif ffc == 'field':
                    for g5 in fval.groups:
                        if g5.label.startswith('keyword ') and g5.label[8:len(g5.label) - 1] == 'kw_only':
                            self.fail(st.line, "dataclass " + q(cname) + ": dataclasses.field() option 'kw_only' is not supported in v1 (lang-gaps v1)")
                else:
                    self.fail(st.line, "dataclass " + q(cname) + ": non-literal default for field " + q(fname) + " (lang-gaps v1)")
            if is_mut == 1:
                self.fail(st.line, "dataclass " + q(cname) + ": mutable default for field " + q(fname) + " (use dataclasses.field(default_factory=...)) (lang-gaps v1)")
    def check_class_body_order(self, body: list[Node]) -> None:
        local: list[str] = []
        for bst in body:
            if bst.kind == 'FUNCDEF':
                local.append(strip_async_name(harg(bst.head)))
                continue
            if bst.kind == 'CLASSDEF' or bst.kind == 'STRUCTDEF':
                local.append(harg(bst.head))
                continue
            if bst.kind == 'LABELED':
                h: str = bst.head
                if h == 'Assign' or h == 'AnnAssign' or h.startswith('AugAssign('):
                    for g in bst.groups:
                        if g.label == 'value:':
                            for kid in g.kids:
                                self.check_order_names(kid, local, bst.line)
                        elif g.label == 'target:':
                            for tk in g.kids:
                                nms: list[str] = []
                                self.target_names(tk, nms)
                                for nm in nms:
                                    if str_list_has(local, nm) == 0:
                                        local.append(nm)
                continue

    def check_order_names(self, n: Node, local: list[str], line: int) -> None:
        if n.kind == 'LAMBDA' or n.kind == 'FUNCDEF' or n.kind == 'CLASSDEF':
            return
        if n.kind == 'LEAF' and n.head.startswith('Name('):
            nm: str = harg(n.head)
            if str_list_has(local, nm) == 1:
                return
            if str_list_has(self.builtins, nm) == 1:
                return
            if str_list_has(self.specials, nm) == 1:
                return
            if self.star_import == 1:
                return
            v: Var = self.find_var(nm)
            if v.name != '':
                return
            self.fail(line, "undefined name " + q(nm))
            return
        for g in n.groups:
            for kid in g.kids:
                self.check_order_names(kid, local, line)
        for kid2 in n.kids:
            self.check_order_names(kid2, local, line)

    def check_dunder_returns(self, body: list[Node]) -> None:
        for bst in body:
            if bst.kind != 'FUNCDEF':
                continue
            nm: str = strip_async_name(harg(bst.head))
            want: str = ''
            if nm == '__len__' or nm == '__hash__' or nm == '__index__':
                want = 'int'
            elif nm == '__str__' or nm == '__repr__':
                want = 'str'
            elif nm == '__bool__' or nm == '__eq__':
                want = 'bool'
            if want == '':
                continue
            sig: FuncSig = self.parse_sig(bst)
            self.scopes.append([])
            self.lenient_undef += 1
            i: int = 0
            while i < len(sig.pos_names):
                self.bind_param(sig.pos_names[i], t_unknown())
                i += 1
            j: int = 0
            while j < len(sig.kw_names):
                self.bind_param(sig.kw_names[j], t_unknown())
                j += 1
            for g in bst.groups:
                if g.label == 'body:':
                    for stb in g.kids:
                        self.scan_return_node(stb, want, bst.line)
            self.lenient_undef -= 1
            self.scopes.pop()

    def scan_return_node(self, n: Node, want: str, dline: int) -> None:
        if n.kind == 'FUNCDEF' or n.kind == 'CLASSDEF' or n.kind == 'LAMBDA':
            return
        if n.kind == 'BIN' and n.head == 'Return':
            if len(n.kids) > 0:
                vty: Ty = self.expr_ty(n.kids[0])
                if vty.k != 'unknown' and vty.k != 'none' and assignable(Ty(want), vty) == 0:
                    # stage0 报在 def 行（f.line），不是 return 行。
                    self.fail(dline, "dunder return value must be '" + want + "'")
            return
        for g in n.groups:
            for kid in g.kids:
                self.scan_return_node(kid, want, dline)
        for kid2 in n.kids:
            self.scan_return_node(kid2, want, dline)

    def has_yield_in(self, stmts: list[Node]) -> int:
        for st in stmts:
            if self.has_yield(st) == 1:
                return 1
        return 0


def q(s: str) -> str:
    return chr(39) + s + chr(39)


def normalize_src(src: str) -> str:
    s: str = src
    if len(s) > 0 and ord(s[0]) == 65279:
        s = s[1:]
    if s.find(chr(13)) < 0:
        return s
    pieces: list[str] = []
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if ord(c) == 13:
            pieces.append(chr(10))
            if i + 1 < len(s) and ord(s[i + 1]) == 10:
                i += 1
        else:
            pieces.append(c)
        i += 1
    return ''.join(pieces)


def run_main() -> int:
    args: list[str] = sys.argv
    if len(args) < 2:
        return 2
    path: str = args[1]
    try:
        f = open(path, 'r')
        src: str = f.read()
        f.close()
    except OSError as e:
        sys.stderr.write(path + ": cannot read file" + chr(10))
        return 2
    src = normalize_src(src)
    toks: list[Tok] = []
    parser: Parser = Parser(toks)
    mod: Node = Node()
    try:
        toks = Lexer(src).run()
        parser = Parser(toks)
        mod = parser.parse()
    except ValueError as e2:
        eline: int = 1
        if parser.err_line > 0:
            eline = parser.err_line
        sys.stderr.write(path + ":" + str(eline) + ":1: error: " + str(e2) + chr(10))
        sys.stderr.write("1 error" + chr(10))
        return 1
    ck: Checker = Checker(path)
    try:
        ck.check_module(mod)
    except ValueError as e3:
        if ck.err_seen == 0:
            sys.stderr.write(path + ":1:1: error: internal: " + str(e3) + chr(10))
            sys.stderr.write("1 error" + chr(10))
            return 1
    if ck.err_seen == 1:
        sys.stderr.write(path + ":" + str(ck.err_line) + ":1: error: " + ck.err_msg + chr(10))
        sys.stderr.write("1 error" + chr(10))
        return 1
    sys.stdout.write("ok: " + path + chr(10))
    return 0


def main() -> int:
    try:
        return run_main()
    except ValueError as e:
        sys.stderr.write(str(e) + chr(10))
        return 1
    except OSError as e2:
        sys.stderr.write(str(e2) + chr(10))
        return 1


if __name__ == '__main__':
    sys.exit(main())
