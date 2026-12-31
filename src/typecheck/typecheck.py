# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Subset typechecker operating on bare AST from parser.py.
#
# Exit status: 0 with "ok" on stdout, or 1 on type/parse error
# (stderr: "<path>:<line>:1: error: <msg>" + "1 error").
#
# Covers explicit annotations and local monomorphic inference for
# int/bool/str/float/bytes/none/list/dict/tuple/set/range/file, calls, ops,
# control flow, assignments, builtins, container methods, missing-return, and undefined names.
# Unmodeled constructs (class bodies, with-as, lambda, comprehensions, decorators,
# cimport/struct, generics, fixed-width types) degrade conservatively to unknown.
#
# Usage: typecheck.py <file.py>

import sys
from parser import Lexer, Parser, Node, Group, Tok, ArgRec


class Ty:
    """Type-checker type representation covering primitives, literals, classes, and containers."""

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
    for e in t.elems:
        t_ann(e)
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
        return -9223372036854775807 - 1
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
    return tc_assignable([], dst, src)


def tc_subclass(classes: list[ClassInfo], child: str, parent: str) -> int:
    if child == '' or parent == '':
        return 0
    pending: list[str] = [child]
    i: int = 0
    while i < len(pending):
        name: str = pending[i]
        i += 1
        if name == parent:
            return 1
        for ci in classes:
            if ci.name == name:
                for base in ci.bases:
                    if not str_list_has(pending, base):
                        pending.append(base)
    return 0


def tc_assignable(classes: list[ClassInfo], dst: Ty, src: Ty) -> int:
    if dst.k == 'unknown' or src.k == 'unknown':
        return 1
    # Each source alternative may choose a different destination member.
    if src.k == 'union':
        for m in src.elems:
            if tc_assignable(classes, dst, m) == 0:
                return 0
        return 1
    if dst.k == 'union':
        for m2 in dst.elems:
            if tc_assignable(classes, m2, src) == 1:
                return 1
        return 0
    if src.k == 'int' and src.lit_s != '':
        # Literals in (int64, u64] are valid only in big/u64 contexts or in-range fixed-width
        # annotations; all other contexts report too large.
        if dst.k == 'unknown' or dst.k == 'big' or dst.k == 'u64':
            return 1
        if dst.k == 'f32' or dst.k == 'f64':
            return 1
        if is_ext_kind(dst.k):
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
        return tc_subclass(classes, src.clsname, dst.clsname)
    if dst.k == 'struct' and src.k == 'struct':
        if dst.clsname == src.clsname or dst.clsname == '' or src.clsname == '':
            return 1
        return 0
    if dst.k == 'exc' and src.k == 'exc':
        return 1
    if dst.k == 'list':
        if src.k != 'list':
            return 0
        return tc_assignable(classes, dst.elems[0], src.elems[0])
    if dst.k == 'set':
        if src.k != 'set':
            return 0
        return tc_assignable(classes, dst.elems[0], src.elems[0])
    if dst.k == 'dict':
        if src.k != 'dict':
            return 0
        if tc_assignable(classes, dst.elems[0], src.elems[0]) == 0:
            return 0
        return tc_assignable(classes, dst.elems[1], src.elems[1])
    if dst.k == 'big':
        if src.k == 'big' or src.k == 'int' or src.k == 'bool' or is_ext_kind(src.k):
            return 1
        return 0
    if is_ext_kind(dst.k):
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
                # Do not parse huge integer literals (>18 digits); treat conservatively.
                return 1
            return 0
        return 0
    if is_ext_kind(src.k):
        # Allow fixed-width/big to int/float conversions conservatively.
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
            if tc_assignable(classes, dst.elems[i], src.elems[i]) == 0:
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
        if is_num_kind(a.k) and is_num_kind(b.k):
            return Ty('float')
        return t_unknown()
    if a.k == 'int' or b.k == 'int':
        if is_num_kind(a.k) and is_num_kind(b.k):
            return Ty('int')
        return t_unknown()
    if a.k == 'bool' and b.k == 'bool':
        return t_scalar('bool')
    return t_unknown()


def is_num_kind(k: str) -> bool:
    return k in ('int', 'bool', 'float')


def ty_has_hole(t: Ty) -> int:
    # Approximate bare container holes as unknown elements for return float-storage checks.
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
    # Reject float/non-float mismatches in nested return slots (depth > 0),
    # where an int literal would be reinterpreted as a double bit pattern.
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

def is_int_kind(k: str) -> bool:
    return k in ('int', 'bool')


def is_ext_kind(k: str) -> bool:
    # Fixed-width and big-integer arithmetic is checked downstream.
    return k in ('big', 'i8', 'i16', 'i32', 'i64', 'u8', 'u16', 'u32', 'u64', 'f32', 'f64')


def is_duck(k: str) -> bool:
    # These types may define custom operator protocols; do not reject as builtins.
    return k in ('class', 'classobj', 'struct', 'exc', 'cfunc', 'cmod', 'gen')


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
    # Compare non-negative decimal digit strings; return -1, 0, or 1.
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
    # Return whether a decimal digit string falls within a fixed-width integer range.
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
        # True when a default literal is float (used for param inference and override slot checks).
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
                # Builtin file type returned by open() and accepted in file annotations.
                return Ty('file')
            if nm == 'list':
                return t_ann(t_list(t_unknown()))
            if nm == 'dict':
                return t_ann(t_dict(t_unknown(), t_unknown()))
            if nm == 'tuple':
                return t_ann(t_tuple([]))
            if nm == 'set':
                return t_ann(t_set(t_unknown()))
            if is_ext_kind(nm) or nm == 'big':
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


# Match pattern parser: re-lexes raw case pattern tokens from Node.patterns
# to check __match_args__, OR bindings, and duplicate mapping keys (not dumped).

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

def pat_lit_kind(k: str) -> bool:
    match k:
        case 'INT' | 'INTU64' | 'INTBIG' | 'FLOAT' | 'COMPLEX':
            return True
        case 'STRING' | 'FSTRING' | 'TSTRING' | 'BYTES':
            return True
        case 'True' | 'False' | 'None':
            return True
        case _:
            return False

def pat_tokens(src: str) -> list[Tok]:
    toks: list[Tok] = Lexer(src + chr(10)).run()
    out: list[Tok] = []
    for t in toks:
        k: str = t.kind
        if k in ('NEWLINE', 'INDENT', 'DEDENT', 'END', ';'):
            continue
        out.append(t)
    return out

def pat_uniq(items: list[str]) -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(items):
        if not str_list_has(out, items[i]):
            out.append(items[i])
        i += 1
    return out

def pat_set_eq(a: list[str], b: list[str]) -> bool:
    if len(a) != len(b):
        return False
    i: int = 0
    while i < len(a):
        if not str_list_has(b, a[i]):
            return False
        i += 1
    return True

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
    def at(self, kind: str) -> bool:
        return self.cur().kind == kind
    def adv(self) -> Tok:
        t: Tok = self.cur()
        self.pos += 1
        return t
    def eat(self, kind: str) -> bool:
        if not self.at(kind):
            return False
        self.adv()
        return True
    def parse_pat(self) -> Pat:
        p: Pat = self.parse_or()
        if self.at('as'):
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
        if not self.at('|'):
            return p
        alts: list[Pat] = [p]
        while self.eat('|'):
            alts.append(self.parse_closed())
        o: Pat = Pat()
        o.kind = 'or'
        o.kids = alts
        return o
    def skip_lit_tail(self) -> None:
        while self.at('+') or self.at('-'):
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
        if pat_lit_kind(k):
            self.adv()
            self.skip_lit_tail()
            p3: Pat = Pat()
            p3.kind = 'lit'
            p3.name = k
            return p3
        if k == 'NAME':
            nm: str = self.adv().text
            if self.at('.'):
                while self.eat('.'):
                    nm = nm + '.' + self.adv().text
                if self.at('('):
                    return self.parse_class(nm)
                pv: Pat = Pat()
                pv.kind = 'value'
                pv.name = nm
                return pv
            if self.at('('):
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
        while not self.at(close):
            if self.at('END'):
                raise ValueError('unterminated sequence pattern')
            p.kids.append(self.parse_pat())
            count += 1
            if self.eat(','):
                trailing = 1
                continue
            trailing = 0
            break
        if not self.at(close):
            raise ValueError('unterminated sequence pattern')
        self.adv()
        if close == ')' and count == 1 and trailing == 0:
            return p.kids[0]
        return p
    def parse_map(self) -> Pat:
        self.adv()
        p: Pat = Pat()
        p.kind = 'map'
        while not self.at('}'):
            if self.at('END'):
                raise ValueError('unterminated mapping pattern')
            if self.at('**'):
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
            if not self.eat(','):
                break
        if not self.at('}'):
            raise ValueError('unterminated mapping pattern')
        self.adv()
        return p
    def parse_class(self, name: str) -> Pat:
        self.adv()
        p: Pat = Pat()
        p.kind = 'class'
        p.name = name
        while not self.at(')'):
            if self.at('END'):
                raise ValueError('unterminated class pattern')
            if self.cur().kind == 'NAME' and self.pk(1).kind == '=':
                self.adv()
                self.adv()
                p.kids.append(self.parse_pat())
            else:
                p.kids.append(self.parse_pat())
                p.npos += 1
            if not self.eat(','):
                break
        if not self.at(')'):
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
    if k in ('seq', 'or'):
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
    if k in ('star', 'dstar'):
        if len(p.name) > 0 and p.name != '_':
            out.append(p.name)
        return

def tc_scan_pat_names(src: str, out: list[str]) -> None:
    try:
        p: Pat = PatParser(pat_tokens(src)).parse_pat()
        pat_names(p, out)
    except ValueError:
        return


def str_list_idx(items: list[str], s: str) -> int:
    for i, item in enumerate(items):
        if item == s:
            return i
    return -1

# Monomorphic inference for unannotated params and returns:
# backfills unannotated params from literal call-site args and rejects mixing float
# and non-float evidence (float and integer slots have different ABIs); None defaults
# record omitted_none, conflicting with later float args. Backfills unannotated return
# types only when all call-site args are literals, body returns are statically typed,
# and the final statement definitely terminates.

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
    for index, param in enumerate(fn.params):
        if param.name == name:
            return index
    return -1

def infer_lit_ty(n: Node) -> Ty:
    k: str = n.kind
    if k == 'LEAF':
        h: str = n.head
        if h.startswith('Constant('):
            if len(n.labels) > 0 and n.labels[0] == 'float':
                return Ty('float')
            inner: str = harg(h)
            if inner in ('True', 'False'):
                return Ty('bool')
            if inner == 'None':
                return Ty('none')
            if inner.startswith('b' + chr(34)) or inner.startswith('b' + chr(39)):
                return Ty('bytes')
            if inner.startswith(chr(34)) or inner.startswith(chr(39)):
                return Ty('str')
            if inner.startswith('big ') or inner.endswith('u64'):
                return Ty('int')
            if len(n.labels) > 0 and n.labels[0] == 'complex':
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
