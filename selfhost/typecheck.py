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
from parser import Lexer, Parser, Node, Group, Tok


class Ty:
    k: str
    elems: list[Ty]
    locked: int
    lit: int
    lit_ok: int
    is_lit: int
    def __init__(self, k: str) -> None:
        self.k = k
        self.elems = []
        self.locked = 0
        self.lit = 0
        self.lit_ok = 0
        self.is_lit = 0


def t_unknown() -> Ty:
    return Ty('unknown')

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
    if dst.k == 'float':
        if src.k == 'int' or src.k == 'bool':
            return 1
    if dst.k == 'int':
        if src.k == 'bool':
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


def harg(head: str) -> str:
    p: int = head.find('(')
    e: int = head.rfind(')')
    if p < 0 or e <= p:
        return ''
    return head[p + 1:e]


def strip_async_name(s: str) -> str:
    if s.endswith(' async'):
        return s[:len(s) - 6]
    return s


class Var:
    name: str
    ty: Ty
    declared: int
    decl_line: int
    deleted: int
    dynamic: int
    def __init__(self, name: str) -> None:
        self.name = name
        self.ty = t_unknown()
        self.declared = 0
        self.decl_line = 0
        self.deleted = 0
        self.dynamic = 0


class FuncSig:
    name: str
    pos_names: list[str]
    pos_tys: list[Ty]
    pos_defs: list[int]
    posonly: int
    kw_names: list[str]
    kw_tys: list[Ty]
    kw_defs: list[int]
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
        self.posonly = 0
        self.kw_names = []
        self.kw_tys = []
        self.kw_defs = []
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
            return t_unknown()
        return t_unknown()
    if n.kind == 'SEQ' and n.head == 'Tuple':
        its: list[Ty] = []
        for c in n.kids:
            its.append(ann_ty(c))
        return t_tuple(its)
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
        self.check_stmts(stmts)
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
        self.check_stmts(mod.kids)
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
        if h.startswith('ImportFrom('):
            for nm in st.labels:
                if nm == '*':
                    self.star_import = 1
                else:
                    pos: int = nm.find(' as ')
                    if pos >= 0:
                        self.bind_scope(nm[pos + 4:], t_unknown())
                    else:
                        self.bind_scope(nm, t_unknown())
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
                self.bind_scope(item[ap + 4:], t_unknown())
            else:
                dp: int = item.find('.')
                if dp >= 0:
                    self.bind_scope(item[:dp], t_unknown())
                else:
                    self.bind_scope(item, t_unknown())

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
        i: int = 0
        while i < len(entries):
            e: str = entries[i]
            kind: str = ''
            if i < len(kinds):
                kind = kinds[i]
            an: Node = Node()
            if i < len(anns):
                an = anns[i]
            ty: Ty = ann_ty(an)
            if e.endswith('/'):
                pn: str = e[:len(e) - 1]
                sig.pos_names.append(pn)
                sig.pos_tys.append(ty)
                if kind == 'posd':
                    sig.pos_defs.append(1)
                else:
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
                marker: int = e.find(':<annot>')
                pe: str = e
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
            if g.label == 'returns:':
                sig.has_ret = 1
                sig.ret = ann_ty(g.kids[0])
            if g.label == 'body:':
                for bst in g.kids:
                    if self.has_yield(bst) == 1:
                        sig.has_ret = 0
                        sig.ret = t_unknown()
        return sig


    # ────────── 语句 ──────────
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
        if k == 'STRUCTDEF' or k == 'MATCH':
            return
        if k == 'IF':
            gi: int = 0
            while gi < len(st.groups):
                g: Group = st.groups[gi]
                if g.label.startswith('branch(test):'):
                    self.cur_line = st.line
                    if len(g.kids) > 0:
                        self.expr_ty(g.kids[0])
                    gi += 1
                    if gi < len(st.groups) and st.groups[gi].label == 'body:':
                        self.check_block(st.groups[gi].kids)
                        gi += 1
                else:
                    if g.label == 'orelse:':
                        self.check_block(g.kids)
                    gi += 1
            return
        if k == 'WHILE':
            for g2 in st.groups:
                if g2.label == 'cond:':
                    self.cur_line = st.line
                    if len(g2.kids) > 0:
                        self.expr_ty(g2.kids[0])
                elif g2.label == 'body:':
                    self.loop_depth += 1
                    self.check_block(g2.kids)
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
                        self.bind_scope(en, t_unknown())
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
            if h == 'Raise' or h == 'Assert':
                for kidr in st.kids:
                    self.expr_ty(kidr)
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
        annty: Ty = ann_ty(ann)
        vty: Ty = t_unknown()
        if has_val == 1:
            vty = self.expr_ty(val)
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
                v.declared = 1
                v.decl_line = st.line
                v.deleted = 0
            else:
                nv: Var = Var(name)
                nv.ty = annty
                nv.declared = 1
                nv.decl_line = st.line
                sc.append(nv)
            return
        self.check_assign_target(tgt, vty)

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
            if len(t.kids) > 0:
                self.expr_ty(t.kids[0])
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
                if v.ty.k != 'unknown' and assignable(v.ty, vty) == 0:
                    self.fail(self.cur_line, "cannot assign '" + ty_name(vty) + "' to '" + ty_name(v.ty) + "' variable '" + name + "' (annotated at line " + str(v.decl_line) + ")")
            else:
                if v.ty.k != 'unknown' and assignable(v.ty, vty) == 0:
                    if (v.ty.k == 'float' or vty.k == 'float') and v.dynamic == 0:
                        self.fail(self.cur_line, "variable '" + name + "' holds '" + ty_name(v.ty) + "', cannot rebind to '" + ty_name(vty) + "' (an unannotated variable cannot switch between int and float: the earlier reads keep the old representation; annotate it, e.g. '" + name + ": " + ty_name(vty) + " = ...')")
                v.ty = vty
            v.deleted = 0
            return
        nv: Var = Var(name)
        nv.ty = vty
        sc.append(nv)

    def subscript_assign(self, t: Node, vty: Ty) -> None:
        bty: Ty = t_unknown()
        if len(t.kids) > 0:
            bty = self.expr_ty(t.kids[0])
        if is_ext_kind(bty.k) == 1:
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
            return t_unknown()
        if inner.endswith('u64'):
            return t_unknown()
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
        if ok == 1 and len(inner) <= 18:
            it.lit = val
            it.lit_ok = 1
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

    def name_ty(self, name: str, line: int) -> Ty:
        v: Var = self.find_var(name)
        if v.name != '':
            if v.deleted == 1:
                self.fail(line, "name " + q(name) + " is not defined (deleted above)")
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
        for an in arg_nodes:
            arg_tys.append(self.expr_ty(an))
        kw_tys: list[Ty] = []
        for kn in kw_nodes:
            kw_tys.append(self.expr_ty(kn))
        starred: int = 0
        for argn in arg_nodes:
            if argn.kind == 'BIN' and argn.head == 'Starred':
                starred = 1
        if fnode.kind == 'LEAF' and fnode.head.startswith('Name('):
            fname: str = harg(fnode.head)
            sig: FuncSig = self.find_func(fname)
            if sig.name != '':
                if starred == 0:
                    self.check_call_sig(sig, fname, arg_tys, arg_nodes, kw_names, kw_tys, self.cur_line)
                return sig.ret
            if str_list_has(self.builtins, fname) == 1:
                return self.builtin_ty(fname, arg_tys, arg_nodes, kw_names, kw_tys, self.cur_line)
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
                return t_unknown()
            self.name_ty(fname, self.cur_line)
            return t_unknown()
        if fnode.kind == 'BIN' and fnode.head.startswith('Attribute('):
            mname: str = harg(fnode.head)
            if len(mname) > 0 and mname[0] == '.':
                mname = mname[1:]
            bty: Ty = t_unknown()
            if len(fnode.kids) > 0:
                bty = self.expr_ty(fnode.kids[0])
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
        if bty.k == 'unknown' or bty.k == 'union' or bty.k == 'class' or is_ext_kind(bty.k) == 1:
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
                if is_num_kind(t2.k) == 0 and t2.k != 'str' and t2.k != 'bytes' and t2.k != 'unknown' and t2.k != 'union' and t2.k != 'bool' and is_ext_kind(t2.k) == 0:
                    self.fail(line, "int() argument must be a number or a string, not " + q(ty_name(t2)))
            return Ty('int')
        if fname == 'float':
            if len(arg_tys) == 1:
                t3: Ty = arg_tys[0]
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
        self.check_stmts(body)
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
    try:
        toks: list[Tok] = Lexer(src).run()
        mod: Node = Parser(toks).parse()
    except ValueError as e2:
        sys.stderr.write(path + ":1:1: error: " + str(e2) + chr(10))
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
