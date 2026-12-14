# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：tc_decl.py —— selfhost/typecheck.py 第 2/5 段（原行 1071-2241，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：typecheck.py → tc_decl.py → tc_stmt.py → tc_expr.py → tc_main.py（L4/L5 拼合层模块）（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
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
    # R75：weakref 底层原语（stage0 typecheck/builtin.cpp 与 is_builtin_callable
    # 的 _weakref_new/_weakref_get/_weakref_count 登记）。
    names.append('_weakref_new')
    names.append('_weakref_get')
    names.append('_weakref_count')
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

