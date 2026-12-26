# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_pymod_a.py ——从 lower_pymod.py 尾段切出（原行 1191-1202：
# from-import 绑定表；纯文本切片，<=1200 行硬限）。
# 顺序契约：lower_pymod.py → lower_pymod_a.py → lower_pymodimp.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

def pymod_call_bound(m: IrMod, f: IrFn, env: Env, n: Node, fr: PySymbolBinding) -> int:
    # from-import 函数绑定调用：callee = 模块级绑定槽（import 语句处已初始化为
    # 模块函数的 extern 全局值），其余实参绑定/默认值补全与 pymod_call 同口径。
    nm: str = fr.name
    gi: int = gfind(m, nm)
    si: int = fn_slot_find(f, nm)
    if si >= 0 or gi < 0:
        if si < 0:
            unsup("from-import " + nm + " (绑定全局缺失)")
        return pymod_call(m, f, env, n, fr.mod, fr.member, -si - 2)
    return pymod_call(m, f, env, n, fr.mod, fr.member, gi)


def pymod_import_mod_bind(imports_ctx: PyImportContext, stmts: list[Node], bind: str) -> str:
    # 模块级 import/from-import 绑定名 -> 目标模块（只认模块别名，不看成员类）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "LEAF" and st.head[0:7] == "Import ":
            toks: list[str] = mod_split(st.head[7:].replace(",", " "), " ")
            items: list[str] = []
            j0: int = 0
            while j0 < len(toks):
                if toks[j0] != "":
                    items.append(toks[j0])
                j0 += 1
            j0 = 0
            while j0 < len(items):
                mname: str = items[j0]
                bname: str = mname
                if j0 + 2 < len(items):
                    if items[j0 + 1] == "as":
                        bname = items[j0 + 2]
                        j0 += 2
                if bname == bind:
                    return pymod_canon_name(imports_ctx, imports_ctx.source.path, mname)
                j0 += 1
        i += 1
    return ""


def pymod_call_cls_ty(imports_ctx: PyImportContext, mod: str, stmts: list[Node], n: Node) -> str:
    # 模块级赋值右侧是类构造调用：Name(cls)(...) 或 模块别名.Cls(...)。
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return ""
    fn: Node = fk[0]
    if is_name_expr(fn):
        nm: str = head_args(fn.head)
        ci0: int = pymodcls_of_attr(imports_ctx, mod, nm)
        if ci0 >= 0:
            return imports_ctx.layouts[ci0].ty
        i: int = 0
        while i < len(stmts):
            st: Node = stmts[i]
            if st.kind == "LEAF" and st.head[0:11] == "ImportFrom(":
                raw: str = st.head[11:len(st.head) - 1]
                tgt: str = pymod_canon_name(imports_ctx, imports_ctx.source.path, raw)
                if tgt != mod and pymod_is_module(imports_ctx, tgt):
                    j: int = 0
                    while j < len(st.labels):
                        mem: str = st.labels[j]
                        bd: str = mem
                        if j < len(st.imp_names):
                            bd = st.imp_names[j]
                        if bd == nm and mem != "*" and pymod_ensure(imports_ctx, imports_ctx.source.path, tgt):
                            ci1: int = pymodcls_of_attr(imports_ctx, tgt, mem)
                            if ci1 >= 0:
                                return imports_ctx.layouts[ci1].ty
                        j += 1
            i += 1
        return ""
    if is_attribute_expr(fn) and is_name_expr(fn.kids[0]):
        base: str = head_args(fn.kids[0].head)
        tgt2: str = pymodcls_import_mod_of(imports_ctx, stmts, base)
        if tgt2 == "":
            tgt2 = pymod_import_mod_bind(imports_ctx, stmts, base)
        if tgt2 == "":
            return ""
        mem2: str = fn.head[11:len(fn.head) - 1]
        if pymod_is_module(imports_ctx, tgt2):
            if pymod_ensure(imports_ctx, imports_ctx.source.path, tgt2):
                ci2: int = pymodcls_of_attr(imports_ctx, tgt2, mem2)
                if ci2 >= 0:
                    return imports_ctx.layouts[ci2].ty
        return ""
    return ""


def pymod_attr_const_ty(imports_ctx: PyImportContext, mod: str, stmts: list[Node], n: Node) -> str:
    # 模块级赋值右侧是 模块别名.成员：原生模块常量（math.pi）或跨模块类/常量。
    if not is_attribute_expr(n) or not is_name_expr(n.kids[0]):
        return ""
    base: str = head_args(n.kids[0].head)
    tgt: str = pymodcls_import_mod_of(imports_ctx, stmts, base)
    if tgt == "":
        tgt = pymod_import_mod_bind(imports_ctx, stmts, base)
    if tgt == "":
        return ""
    mem: str = n.head[11:len(n.head) - 1]
    if pymod_is_module(imports_ctx, tgt):
        if pymod_ensure(imports_ctx, imports_ctx.source.path, tgt):
            ci: int = pymod_const_idx(imports_ctx, tgt, mem)
            if ci >= 0:
                return imports_ctx.constants[ci].ty
            cj: int = pymodcls_of_attr(imports_ctx, tgt, mem)
            if cj >= 0:
                return imports_ctx.layouts[cj].ty
        return ""
    if mod_const_row(imports_ctx.options, tgt, mem) != "":
        return mod_const_ty(imports_ctx.options, tgt, mem)
    return ""


# 固定的模块路径与每次编译的可变接口分开保存。
PY_MODULE_PATHS: dict[str, str] = {
    "__future__": "__future__.py",
    "abc": "abc.py",
    "argparse": "argparse.py",
    "base64": "base64.py",
    "binascii": "binascii.py",
    "bisect": "bisect.py",
    "codecs": "codecs.py",
    "calendar": "calendar.py",
    "configparser": "configparser.py",
    "difflib": "difflib.py",
    "contextlib": "contextlib.py",
    "csv": "csv.py",
    "copy": "copy.py",
    "dataclasses": "dataclasses.py",
    "decimal": "decimal.py",
    "fnmatch": "fnmatch.py",
    "enum": "enum.py",
    "errno": "errno.py",
    "fractions": "fractions.py",
    "glob": "glob.py",
    "gzip": "gzip.py",
    "_gzipio": "_gzipio.py",
    "getpass": "getpass.py",
    "hashlib": "hashlib.py",
    "heapq": "heapq.py",
    "hmac": "hmac.py",
    "linalg": "linalg.py",
    "logging": "logging.py",
    "queue": "queue.py",
    "shutil": "shutil.py",
    "platform": "platform.py",
    "pprint": "pprint.py",
    "secrets": "secrets.py",
    "shlex": "shlex.py",
    "stat": "stat.py",
    "statistics": "statistics.py",
    "struct": "struct.py",
    "string": "string.py",
    "tarfile": "tarfile.py",
    "tempfile": "tempfile.py",
    "textwrap": "textwrap.py",
    "traceback": "traceback.py",
    "typing": "typing.py",
    "weakref": "weakref.py",
    "threading": "threading.py",
    "uuid": "uuid.py",
    "zipfile": "zipfile.py",
    "zlib": "zlib.py",
    "urllib": "urllib/__init__.py",
    "urllib.error": "urllib/error.py",
    "urllib.parse": "urllib/parse.py",
    "urllib.request": "urllib/request.py",
    "collections.abc": "collections/abc.py",
    "io": "io.py",
    "itertools": "itertools.py",
    "functools": "functools.py",
}


class PyClassField:
    def __init__(self, name: str, ty: str) -> None:
        self.name: str = name
        self.ty: str = ty


class PyEnumEntry:
    def __init__(self, name: str, value: int) -> None:
        self.name: str = name
        self.value: int = value


class PyClassLayout:
    # parent 是已完成登记的类编号，不通过可能歧义的短名回查。
    def __init__(self, mod: str, name: str, node: Node, parent: int) -> None:
        self.mod: str = mod
        self.name: str = name
        self.key: str = pymodcls_key(mod, name)
        self.node: Node = node
        self.ty: str = pymodcls_type(mod, name)
        self.parent: int = parent
        self.unsupported: int = 0
        self.is_exc: int = 0
        self.rich: int = 0
        self.dynamic: int = 0
        self.is_enum: int = 0
        self.match_args: list[str] = []
        self.members: list[PyEnumEntry] = []
        self.field_base: int = 0
        self.fields: list[PyClassField] = []
        self.implicit: list[PyClassField] = []
        self.attributes: list[PyClassField] = []
        # 连续区间只在第二遍扫描类体时分配，下游保存的是稳定的方法行号。
        self.method_start: int = 0
        self.method_count: int = 0


class PyModuleMethod:
    def __init__(self, owner: int, name: str, key: str, kind: int, slot: int,
                 signature: PyFunctionSignature, annotation: str) -> None:
        self.owner: int = owner
        self.slot_key: str = key
        self.name: str = name
        self.kind: int = kind  # 普通、静态、类方法、属性读写删除分别为 0..5，9 表示不支持。
        self.slot: int = slot
        self.signature: PyFunctionSignature = signature
        self.annotation: str = annotation  # 推断前的原始返回注解


class PyMethodSlots:
    def __init__(self) -> None:
        self.by_name: dict[str, int] = {}
        self.by_slot: dict[int, str] = {}
        self.next_slot: int = 0

    def reserve(self, key: str, slot: int) -> None:
        if slot in self.by_slot:
            old: str = self.by_slot[slot]
            if old != key:
                unsup("method slot " + str(slot) + " conflict: " + old + " vs " + key)
            return
        self.by_slot[slot] = key
        # 不同导入基类可为同一方法名保留多个位置，按名查询用首个槽。
        if key not in self.by_name:
            self.by_name[key] = slot
        if slot >= self.next_slot:
            self.next_slot = slot + 1


class PyImportContext:
    # 接口共享到编译单元结束；名字绑定和注解环境按词法作用域入栈。
    def __init__(self, srcpath: str, module: str) -> None:
        self.options: LowerOptions = LowerOptions()
        self.registry: ClassRegistry = ClassRegistry()
        self.semantic: SemanticModel = SemanticModel()
        self.source: PyModuleSource = PyModuleSource(module, srcpath)
        self.typing_seeded: bool = False
        self.scopes: list[PyImportScope] = [PyImportScope()]
        self.annotations: list[PyAnnotationScope] = []
        self.annotation_classes: set[str] = set()
        self.loaded: set[str] = set()
        self.roots: list[str] = []
        self.star_names: list[str] = []
        self.classes: list[str] = []
        self.layouts: list[PyClassLayout] = []
        self.methods: list[PyModuleMethod] = []
        self.layout_index: dict[str, int] = {}
        self.short_names: dict[str, int] = {}
        self.slot_spaces: dict[str, PyMethodSlots] = {}
        # 保留声明序用于星号导入，索引始终指向同名成员的首个声明。
        self.functions: list[PyFunctionSignature] = []
        self.fn_index: dict[str, int] = {}
        self.callback_rows: dict[str, list[int]] = {}
        self.callback_modules: set[str] = set()
        self.constants: list[PyModuleConstant] = []
        self.const_index: dict[str, int] = {}
        self.declared_returns: dict[str, int] = {}


PY_UNBOUND: PySymbolBinding = PySymbolBinding("", "", "", 0, "")
PY_NO_MEMBER: PyMemberRef = PyMemberRef("", "", 0)


def pymod_ann_local_add(imports_ctx: PyImportContext, nm: str, mod: str, member: str) -> None:
    scope: PyAnnotationScope = imports_ctx.annotations[len(imports_ctx.annotations) - 1]
    scope.imports[nm] = PyMemberRef(mod, member, 3)


def pymod_ann_local_ty(imports_ctx: PyImportContext, nm: str) -> str:
    # 保留只读回退，不因注解查询递归装载模块。
    if not imports_ctx.annotations:
        return ""
    scope: PyAnnotationScope = imports_ctx.annotations[len(imports_ctx.annotations) - 1]
    if nm not in scope.imports:
        return ""
    ref: PyMemberRef = scope.imports[nm]
    mod: str = ref.mod
    nm = ref.member
    cci_l: int = pymodcls_of_attr(imports_ctx, mod, nm)
    if cci_l >= 0:
        return imports_ctx.layouts[cci_l].ty
    sp: str = pymod_find_source(imports_ctx, scope.path, mod)
    if sp == "":
        return ""
    key: str = sp + ":" + nm
    if key in imports_ctx.annotation_classes:
        return pymodcls_type(mod, nm)
    tree: Node = parse_source(read_source(sp))
    if tree.kind != "SEQ" or tree.head != "Module":
        return ""
    for st in tree.kids:
        if st.kind == "CLASSDEF" and head_args(st.head) == nm:
            imports_ctx.annotation_classes.add(key)
            return pymodcls_type(mod, nm)
    return ""


def pymod_ann_scope_push(imports_ctx: PyImportContext, srcpath: str, stmts: list[Node]) -> None:
    imports_ctx.annotations.append(PyAnnotationScope(srcpath))
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "LEAF" and st.head[0:11] == "ImportFrom(":
            modf: str = st.head[11:len(st.head) - 1]
            modf = pymod_canon_name(imports_ctx, srcpath, modf)
            if pymod_is_module(imports_ctx, modf):
                j: int = 0
                while j < len(st.labels):
                    bind: str = st.imp_names[j] if j < len(st.imp_names) else st.labels[j]
                    pymod_ann_local_add(imports_ctx, bind, modf, st.labels[j])
                    j += 1
        i += 1

def pymod_ann_scope_pop(imports_ctx: PyImportContext) -> None:
    imports_ctx.annotations.pop()

# 模块级 dict 字面量常量的键/值域（errno.errorcode = {1："EPERM", ...}）。
# 口径：dict 字面量的键/值域由逐项 join 得出（typecheck dict 字面量定型）。
# 「键域含 unknown」= 待填的洞（refine_empty_globals），不能当常量导出；
# 「**解包」来源的 dict 键域不可静态定，同样不登记。
def pymod_dict_const_ty(imports_ctx: PyImportContext, n: Node) -> str:
    kt: str = ""
    vt: str = ""
    seen: bool = False
    gi: int = 0
    while gi < len(n.groups):
        lab: str = n.groups[gi].label
        if lab == "unpack:":
            # ** 解包：键域来自解包源，静态不可定 -> 不是常量。
            return ""
        if lab != "key:":
            gi += 1
            continue
        kn: Node = n.groups[gi].kids[0]
        gi += 1
        if gi >= len(n.groups):
            return ""
        vn: Node = n.groups[gi].kids[0]
        gi += 1
        kty: str = pymod_literal_elem_ty(imports_ctx, kn)
        vty2: str = pymod_literal_elem_ty(imports_ctx, vn)
        if kty == "" or vty2 == "":
            return ""
        if not seen:
            kt = kty
            vt = vty2
        else:
            kt = join_elem_ty(kt, kty)
            vt = join_elem_ty(vt, vty2)
        seen = True
    if not seen:
        return ""
    if kt == "unknown" or vt == "unknown":
        return ""
    return "dict[" + kt + ", " + vt + "]"

def pymod_literal_elem_ty(imports_ctx: PyImportContext, n: Node) -> str:
    # dict 字面量项的标量域：只认 int/str/float/bool/None 常量；
    # 其它表达式（非字面量）不可静态定 -> 空串（不是常量）。
    e: str = pymod_default_enc(imports_ctx, n)
    if e in ("", "x"):
        return ""
    t: str = pymod_default_ty(e)
    if t == "" or t == IR_NONE:
        return ""
    return t

# ── functools 原生 Python 模块成员──
# functools 是原生 Python 模块：原生名字（reduce/wraps/
# partial/lru_cache 等）优先；扩展层 stdlib/functools.py 的
# 名字（cache/update_wrapper/cmp_to_key/WRAPPER_*）走 pymod 模块接口。
FT_GLOB: dict[str, str] = {
    "reduce": "func(unknown, unknown, unknown=?) -> unknown",
    "wraps": "func(unknown) -> unknown",
    "partial": "func(*unknown) -> unknown",
    "lru_cache": "func(*unknown) -> unknown",
}


def ft_native_member(member: str) -> bool:
    return member in FT_GLOB


def ft_glob_ty(member: str) -> str:
    return FT_GLOB.get(member, "")


def ft_imp_add(imports_ctx: PyImportContext, bind: str, member: str) -> None:
    pymod_from_add(imports_ctx, bind, "functools", member, 4, ft_glob_ty(member))


def ft_imp_find(imports_ctx: PyImportContext, bind: str) -> bool:
    return ft_imp_member(imports_ctx, bind) != ""


def ft_imp_member(imports_ctx: PyImportContext, bind: str) -> str:
    return pymod_intrinsic_member(imports_ctx, bind, "functools")


class FtParameter:
    def __init__(self, name: str, ty: str, kind: int, default: Node) -> None:
        self.name: str = name
        self.ty: str = ty
        self.kind: int = kind
        self.default: Node = default


class FtSig:
    def __init__(self) -> None:
        self.params: list[FtParameter] = []
        self.ret: str = ""

    def types(self) -> list[str]:
        out: list[str] = []
        for param in self.params:
            out.append(param.ty)
        return out



class FtPlan:
    def __init__(self) -> None:
        self.bound: list[int] = []
        self.orig_ty: list[str] = []
        self.sig: FtSig = FtSig()


# 包装计划由 IrMod 持有，按登记顺序在真实函数之后发射。
class FtWrapper:
    def __init__(self, kind: int, idx: int, label: str, meta: int, sig: FtSig,
                 original: list[str], bound: list[int], fty: str, node: Node) -> None:
        self.kind: int = kind
        self.idx: int = idx
        self.label: str = label
        self.meta: int = meta
        self.sig: FtSig = sig
        self.original: list[str] = original
        self.bound: list[int] = bound
        self.fty: str = fty
        self.node: Node = node


def ft_node_plan(m: IrMod, n: Node) -> int:
    i: int = len(m.wrappers) - 1
    while i >= 0:
        if m.wrappers[i].kind == 1 and m.wrappers[i].node is n:
            return i
        i -= 1
    return -1


def ft_bind_add(imports_ctx: PyImportContext, nm: str, fi: int) -> None:
    scope: PyImportScope = py_scope_current(imports_ctx)
    scope.wrappers[nm] = fi


def ft_bind_fi(imports_ctx: PyImportContext, nm: str) -> int:
    i: int = len(imports_ctx.scopes) - 1
    while i >= 0:
        scope: PyImportScope = imports_ctx.scopes[i]
        if nm in scope.wrappers:
            return scope.wrappers[nm]
        if nm in scope.symbols:
            return -1
        i -= 1
    return -1


def ft_wrap_fidx(m: IrMod) -> int:
    # 所有合成包装函数排在真实函数之后（m.fn_scan_count = precompute 定稿的
    # 真实函数槽总数）；收尾时按计划序 append，下标稳定。
    return m.fn_scan_count + len(m.wrappers) + len(m.vt_wrappers)


def ft_default_node(m: IrMod, fi: int, idx: int) -> Node:
    return call_default_node(m, fi, idx)


def ft_sig_text(sig: FtSig) -> str:
    parts: list[str] = []
    kw_started: bool = False
    i: int = 0
    while i < len(sig.params):
        if sig.params[i].kind == 1 and not kw_started:
            parts.append("*")
            kw_started = True
        t: str = sig.params[i].ty
        if sig.params[i].default.kind != "":
            t += "=?"
        parts.append(t)
        i += 1
    return ty_func(parts, sig.ret)


def ft_sig_from_fi(m: IrMod, fi: int) -> FtSig:
    sig: FtSig = FtSig()
    meta: list[int] = fn_meta(m, fi)
    if meta[2] == 1 or meta[3] == 1:
        unsup("functools 包装需要固定签名（不支持 *args/**kwargs）")
    params: list[str] = m.fn_info[fi - 1].params
    names: list[str] = fn_pnames_of(m, fi)
    for i in range(meta[0] + meta[1]):
        sig.params.append(FtParameter(names[i], params[i], 0 if i < meta[0] else 1, ft_default_node(m, fi, i)))
    sig.ret = m.fn_info[fi - 1].abi_return
    if sig.ret == "":
        sig.ret = "unknown"
    return sig


def ft_meta_node(sig: FtSig, line: int) -> Node:
    n: Node = new_node("FUNCDEF", "FunctionDef(__pa_synth)")
    n.line = line
    # kw_defaults 默认是共享空表哨兵（全 selfhost 禁止 .append）；合成节点要
    # 自己的表，先换新 list。
    n.kw_defaults = []
    i: int = 0
    while i < len(sig.params):
        a: ArgRec = ArgRec()
        a.name = sig.params[i].name
        if sig.params[i].kind == 1:
            a.kind = "kwonly"
        else:
            a.kind = "arg"
        a.ann = empty_node()
        n.args_info.append(a)
        i += 1
    i = 0
    while i < len(sig.params):
        lab: str = ""
        if sig.params[i].default.kind != "":
            if sig.params[i].kind == 1:
                lab = "kwd"
            else:
                lab = "posd"
        n.labels.append(lab)
        i += 1
    # 位置默认值只取尾部（Python 语法保证默认值在尾）；kw_defaults 按
    # fnval_default_node 的尾对齐规则只放有默认值的 kwonly。
    last_def: int = -1
    i = 0
    while i < len(sig.params):
        if sig.params[i].kind == 0 and sig.params[i].default.kind != "":
            last_def = i
        i += 1
    i = 0
    while i <= last_def:
        if sig.params[i].kind == 0:
            n.defaults.append(sig.params[i].default)
        i += 1
    i = 0
    while i < len(sig.params):
        if sig.params[i].kind == 1 and sig.params[i].default.kind != "":
            n.kw_defaults.append(sig.params[i].default)
        i += 1
    return n


def ft_meta_add(m: IrMod, hidden: str, sig: FtSig, line: int, fidx: int) -> int:
    if sig.ret == "":
        sig.ret = "unknown"
    n: Node = ft_meta_node(sig, line)
    m.semantic.declare(hidden, line, 0, False, sig.types(), sig.ret, True)
    m.fn_expected.append(fidx)
    m.fn_async.append(0)
    m.fn_gen.append(0)
    m.fn_nodes.append(n)
    return len(m.fn_names)

# ── partial 计划与闭包合成 ───────────────────────────────────────────
def ft_call_member(imports_ctx: PyImportContext, n: Node) -> str:
    # CALL 节点是 functools.<原生成员> / from functools import 绑定名时返回
    # 成员名；否则 ""。
    if n.kind != "CALL":
        return ""
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return ""
    h: Node = fk[0]
    if is_attribute_expr(h):
        if len(h.kids) == 1 and pymod_node_module(imports_ctx, h.kids[0]) == "functools":
            mem: str = h.head[11:len(h.head) - 1]
            if ft_native_member(mem):
                return mem
    if is_name_expr(h):
        return ft_imp_member(imports_ctx, head_args(h.head))
    return ""


def ft_callee_sig(m: IrMod, env: Env, node: Node) -> FtSig:
    p: int = ft_node_plan(m, node)
    if p >= 0:
        return m.wrappers[p].sig
    if node.kind == "CALL":
        mem: str = ft_call_member(m.imports, node)
        if mem == "partial":
            return ft_partial_plan(m, env, node).sig
        return FtSig()
    if is_name_expr(node):
        nm: str = head_args(node.head)
        bfi: int = ft_bind_fi(m.imports, nm)
        if bfi > 0:
            return ft_sig_from_fi(m, bfi)
        fni: int = fn_find(m, nm)
        if fni > 0:
            return ft_sig_from_fi(m, fni)
    return FtSig()


def ft_partial_plan(m: IrMod, env: Env, n: Node) -> FtPlan:
    plan: FtPlan = FtPlan()
    args: list[Node] = maybe_grp(n, "args:")
    if not args:
        unsup("functools.partial() expects at least 1 argument")
    orig: FtSig = ft_callee_sig(m, env, args[0])
    if len(orig.params) == 0 and orig.ret == "":
        unsup("functools.partial() requires a function with a known signature")
    plan.orig_ty = orig.types()
    npos: int = 0
    i: int = 0
    while i < len(orig.params):
        if orig.params[i].kind == 0:
            npos += 1
        i += 1
    nb: int = len(orig.params)
    bound: list[int] = []
    i = 0
    while i < nb:
        bound.append(0)
        i += 1
    extra: int = len(args) - 1
    if extra > npos:
        unsup("functools.partial() takes at most " + str(npos) + " positional arguments")
    i = 0
    while i < extra:
        bound[i] = 1
        plan.bound.append(i)
        i += 1
    i = 0
    while i < len(n.groups):
        g: Group = n.groups[i]
        lab: str = g.label
        if not lab.startswith("keyword ") or lab == "args:":
            i += 1
            continue
        if lab == "keyword **:":
            unsup("functools.partial() does not support ** expansion")
        kn: str = lab[8:len(lab) - 1]
        ki: int = -1
        j: int = 0
        while j < nb:
            if orig.params[j].name == kn:
                ki = j
                break
            j += 1
        if ki < 0:
            unsup("functools.partial() got an unexpected keyword argument '" + kn + "'")
        if bound[ki] == 1:
            unsup("functools.partial() got multiple values for argument '" + kn + "'")
        bound[ki] = 1
        plan.bound.append(ki)
        i += 1
    i = 0
    while i < nb:
        if bound[i] == 0:
            plan.sig.params.append(orig.params[i])
        i += 1
    plan.sig.ret = orig.ret
    return plan


def ft_partial_ret(m: IrMod, env: Env, n: Node) -> str:
    try:
        plan: FtPlan = ft_partial_plan(m, env, n)
        return ft_sig_text(plan.sig)
    except ValueError:
        return "unknown"


def ft_make_cell(m: IrMod, f: IrFn, v: int, ty: str) -> int:
    # cell 值构造：retain_elem(v) → MakeList；返回新 cell（进临时栈）。
    ok: int = own_kind_of(m.imports, ty)
    if ok == 1:
        rc_inc(m, f, v)
    elif ok == 2:
        rc_inc_unknown(m, f, v)
    cty: str = "list[" + ty + "]"
    cell: int = e_list_new(m, f, [v], cty)
    rc_temp_push(m, f, cell)
    return cell


def ft_partial_gen(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if not args:
        unsup("functools.partial() expects at least 1 argument")
    # 求值序：f，然后位置绑定实参，最后关键字绑定实参（同序）。
    fv: int = gen_expr(m, f, env, args[0])
    plan: FtPlan = ft_partial_plan(m, env, n)
    nb: int = len(plan.bound)
    bvals: list[int] = []
    i: int = 0
    while i < len(args) - 1 and i < nb:
        aty: str = expr_type(m, env, args[i + 1])
        av: int = gen_expr(m, f, env, args[i + 1])
        want: str = plan.orig_ty[plan.bound[i]]
        bvals.append(coerce(m, f, av, aty, want))
        i += 1
    j: int = 0
    while j < len(n.groups):
        g: Group = n.groups[j]
        lab: str = g.label
        if lab.startswith("keyword ") and lab != "args:" and lab != "keyword **:":
            if i < nb:
                vn: Node = g.kids[0]
                aty2: str = expr_type(m, env, vn)
                av2: int = gen_expr(m, f, env, vn)
                want2: str = plan.orig_ty[plan.bound[i]]
                bvals.append(coerce(m, f, av2, aty2, want2))
                i += 1
        j += 1
    if not bvals:
        return fv
    p: int = len(m.wrappers)
    fidx: int = ft_wrap_fidx(m)
    sig: FtSig = plan.sig
    hidden: str = "__pa_partial_" + str(p)
    meta: int = ft_meta_add(m, hidden, sig, n.line, fidx)
    fty: str = expr_type(m, env, args[0])
    if not fty.startswith("func("):
        unsup("functools.partial() requires a function with a known signature")
    m.wrappers.append(FtWrapper(1, fidx, hidden, meta, sig, plan.orig_ty, plan.bound, fty, n))
    fnty: str = ft_sig_text(sig)
    code: int = builder_def(m, f, IR_INT, rec_reference("func.code", fidx))
    ncap: int = e_const_int(m, f, 1 + len(bvals))
    cl: int = e_call_rt(m, f, "pa_closure_new", fnty, [code, ncap])
    rc_temp_push_borrowed(m, f, cl)
    fcell: int = ft_make_cell(m, f, fv, fty)
    rc_inc(m, f, fcell)
    e_field_set(m, f, cl, 16, fcell)
    i = 0
    while i < len(bvals):
        bty: str = plan.orig_ty[plan.bound[i]]
        cell: int = ft_make_cell(m, f, bvals[i], bty)
        rc_inc(m, f, cell)
        e_field_set(m, f, cl, 16 + 8 * (i + 1), cell)
        i += 1
    return cl


def ft_assign_hook(m: IrMod, n: Node, valnode: Node) -> None:
    # p = partial(f, ...) / p = <已绑定 partial 值>：登记变量名 → 包装签名
    # 元数据，供后续调用点的关键字/默认值绑定使用（静态类型文本不带形参名）。
    p: int = ft_node_plan(m, valnode)
    if p < 0 and is_name_expr(valnode):
        bfi: int = ft_bind_fi(m.imports, head_args(valnode.head))
        if bfi > 0:
            i: int = 0
            while i < len(n.groups):
                if n.groups[i].label == "target:":
                    tg: Node = n.groups[i].kids[0]
                    if is_name_expr(tg):
                        ft_bind_add(m.imports, head_args(tg.head), bfi)
                i += 1
            return
    if p < 0:
        return
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == "target:":
            tg: Node = n.groups[i].kids[0]
            if is_name_expr(tg):
                ft_bind_add(m.imports, head_args(tg.head), m.wrappers[p].meta)
        i += 1


# ── 函数装饰器：@wraps 恒等摘除 / @lru_cache 合成缓存包装 ──────────────
def ft_dec_head(d: Node) -> Node:
    if d.kind == "CALL":
        fk: list[Node] = maybe_grp(d, "func:")
        if len(fk) == 1:
            return fk[0]
    return d


def ft_dec_member(imports_ctx: PyImportContext, d: Node) -> str:
    h: Node = ft_dec_head(d)
    if is_attribute_expr(h):
        if len(h.kids) == 1 and pymod_node_module(imports_ctx, h.kids[0]) == "functools":
            return h.head[11:len(h.head) - 1]
        return ""
    if is_name_expr(h):
        nm: str = head_args(h.head)
        r: PySymbolBinding = pymod_from_row(imports_ctx, nm)
        if r.kind > 0 and r.mod == "functools":
            return r.member
    return ""


def ft_decorators_ok(imports_ctx: PyImportContext, n: Node) -> int:
    seen: int = 0
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label[0:10] == "decorator:":
            j: int = 0
            while j < len(n.groups[i].kids):
                mem: str = ft_dec_member(imports_ctx, n.groups[i].kids[j])
                if mem not in ("wraps", "lru_cache"):
                    return 0
                seen = 1
                j += 1
        i += 1
    return seen


def ft_has_lru_decorator(imports_ctx: PyImportContext, n: Node) -> int:
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label[0:10] == "decorator:":
            j: int = 0
            while j < len(n.groups[i].kids):
                if ft_dec_member(imports_ctx, n.groups[i].kids[j]) == "lru_cache":
                    return 1
                j += 1
        i += 1
    return 0


def ft_lru_gen(m: IrMod, f: IrFn, env: Env, n: Node, nm: str, fi: int,
               fty: str, fv: int) -> int:
    # @lru_cache：按形参逐级 dict 缓存；maxsize/typed 只求值不参与淘汰
    # （lru 包装同口径：缓存无上限）。
    if m.fn_async[fi - 1] == 1 or m.fn_gen[fi - 1] == 1:
        unsup("@lru_cache 不支持生成器/协程")
    meta: list[int] = fn_meta(m, fi)
    if meta[2] == 1 or meta[3] == 1:
        unsup("@lru_cache does not support functions with *args/**kwargs")
    pt: list[str] = m.fn_info[fi - 1].params
    ntotal: int = meta[0] + meta[1]
    if ntotal == 0:
        unsup("@lru_cache requires at least one parameter")
    i: int = 0
    while i < ntotal:
        t: str = pt[i]
        ok: bool = False
        if t == "" or t == "unknown" or t == IR_INT or t == IR_BOOL or t == IR_FLOAT or t == IR_STR:
            ok = True
        if not ok:
            unsup("@lru_cache parameter has unsupported key type '" + t + "'")
        i += 1
    sig: FtSig = ft_sig_from_fi(m, fi)
    p: int = len(m.wrappers)
    fidx: int = ft_wrap_fidx(m)
    hidden: str = "__pa_lru_" + nm + "_" + str(p)
    meta_fi: int = ft_meta_add(m, hidden, sig, n.line, fidx)
    m.wrappers.append(FtWrapper(2, fidx, hidden, meta_fi, sig, pt, [], fty, n))
    root_ty: str = "dict[" + pt[0] + ", unknown]"
    root: int = e_call_rt(m, f, "pa_dict_new", root_ty,
                          [e_const_int(m, f, hash_key_kind_of(m, pt[0])),
                           e_const_int(m, f, own_kind_of(m.imports, pt[0])),
                           e_const_int(m, f, 2),
                           e_const_int(m, f, -1), e_const_int(m, f, -1)])
    rc_temp_push_borrowed(m, f, root)
    code: int = builder_def(m, f, IR_INT, rec_reference("func.code", fidx))
    ncap: int = e_const_int(m, f, 2)
    cl: int = e_call_rt(m, f, "pa_closure_new", fty, [code, ncap])
    rc_temp_push_borrowed(m, f, cl)
    fcell: int = ft_make_cell(m, f, fv, fty)
    rc_inc(m, f, fcell)
    e_field_set(m, f, cl, 16, fcell)
    ccell: int = ft_make_cell(m, f, root, root_ty)
    rc_inc(m, f, ccell)
    e_field_set(m, f, cl, 24, ccell)
    ft_bind_add(m.imports, nm, meta_fi)
    return cl


def ft_apply_decorators(m: IrMod, f: IrFn, env: Env, n: Node, nm: str,
                        fi: int, fty: str) -> None:
    decs: list[Node] = []
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label[0:10] == "decorator:":
            j: int = 0
            while j < len(n.groups[i].kids):
                decs.append(n.groups[i].kids[j])
                j += 1
        i += 1
    if not decs:
        return
    gi: int = gfind(m, nm)
    if gi < 0:
        unsup("decorated function global missing: " + nm)
    fv: int = e_load_global(m, f, gi, fty)
    i = len(decs) - 1
    while i >= 0:
        d: Node = decs[i]
        mem: str = ft_dec_member(m.imports, d)
        if mem == "wraps":
            i -= 1
            continue
        if mem == "lru_cache":
            if d.kind == "CALL":
                args: list[Node] = maybe_grp(d, "args:")
                j = 0
                while j < len(args):
                    gen_expr(m, f, env, args[j])
                    j += 1
                j = 0
                while j < len(d.groups):
                    if d.groups[j].label[0:8] == "keyword ":
                        gen_expr(m, f, env, d.groups[j].kids[0])
                    j += 1
            cl: int = ft_lru_gen(m, f, env, n, nm, fi, fty, fv)
            store_global(m, f, gi, cl)
            fv = cl
            i -= 1
            continue
        unsup("decorator")
        i -= 1


def ft_read_cap(m: IrMod, f: IrFn, cap: int, ty: str) -> int:
    env: int = e_load_slot(m, f, f.env_slot, "unknown")
    cell: int = e_field_get(m, f, env, 16 + 8 * cap, "list[" + ty + "]")
    return e_index_get(m, f, cell, e_const_int(m, f, 0), ty)


def ft_int_in_list(x: int, xs: list[int]) -> int:
    for i, item in enumerate(xs):
        if item == x:
            return i
    return -1


def ft_emit_partial(m: IrMod, p: int) -> None:
    sig: FtSig = m.wrappers[p].sig
    orig_pt: list[str] = m.wrappers[p].original
    bound: list[int] = m.wrappers[p].bound
    fty: str = m.wrappers[p].fty
    rty: str = m.wrappers[p].sig.ret
    f: IrFn = IrFn(m.wrappers[p].idx, m.wrappers[p].label, rty)
    i: int = 0
    while i < len(sig.params):
        s: int = fn_slot_new(f, sig.params[i].ty)
        f.pnames.append(sig.params[i].name)
        f.slot_names[s] = sig.params[i].name
        f.params.append(s)
        f.param_ty.append(sig.params[i].ty)
        i += 1
    f.param_slots = f.params
    es: int = fn_slot_new(f, "unknown")
    f.slot_names[es] = "__env"
    f.env_slot = es
    f.ownership.borrow(es)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    m.cur_line = m.wrappers[p].node.line
    # 堆形参入口 retain、出口 release（参数 retain 与槽释放同口径）。
    i = 0
    while i < len(f.params):
        if is_heap(m.imports, f.param_ty[i]):
            lv: int = e_load_slot(m, f, f.params[i], f.param_ty[i])
            rc_inc(m, f, lv)
        i += 1
    callee: int = ft_read_cap(m, f, 0, fty)
    slot_of: list[int] = []
    i = 0
    while i < len(orig_pt):
        slot_of.append(-1)
        i += 1
    rem: int = 0
    i = 0
    while i < len(orig_pt):
        bi: int = ft_int_in_list(i, bound)
        if bi < 0:
            if rem < len(f.params):
                slot_of[i] = f.params[rem]
            rem += 1
        i += 1
    call_args: list[int] = []
    i = 0
    while i < len(orig_pt):
        bi = ft_int_in_list(i, bound)
        if bi >= 0:
            call_args.append(ft_read_cap(m, f, bi + 1, orig_pt[i]))
        else:
            call_args.append(e_load_slot(m, f, slot_of[i], orig_pt[i]))
        i += 1
    res: int = e_call_ind(m, f, callee, rty, call_args)
    if is_heap(m.imports, rty):
        # 返回值持有的是调用结果那一份引用；直接交给调用方。
        pass
    i = 0
    while i < len(f.params):
        if is_heap(m.imports, f.param_ty[i]):
            lv2: int = e_load_slot(m, f, f.params[i], f.param_ty[i])
            rc_dec(m, f, lv2)
            e_store_slot(m, f, f.params[i], e_const_int(m, f, 0))
        i += 1
    e_return(m, f, res)
    m.funcs.append(f)


def ft_retain_key(m: IrMod, f: IrFn, key: int, kt: str) -> None:
    ok: int = own_kind_of(m.imports, kt)
    if ok == 1:
        rc_inc(m, f, key)
    elif ok == 2:
        rc_inc_unknown(m, f, key)


def ft_emit_lru(m: IrMod, p: int) -> None:
    sig: FtSig = m.wrappers[p].sig
    pt: list[str] = m.wrappers[p].original
    rty: str = m.wrappers[p].sig.ret
    fty: str = m.wrappers[p].fty
    f: IrFn = IrFn(m.wrappers[p].idx, m.wrappers[p].label, rty)
    pslots: list[int] = []
    i: int = 0
    while i < len(pt):
        s: int = fn_slot_new(f, pt[i])
        f.pnames.append(sig.params[i].name)
        f.slot_names[s] = sig.params[i].name
        f.params.append(s)
        f.param_ty.append(pt[i])
        pslots.append(s)
        i += 1
    f.param_slots = f.params
    es: int = fn_slot_new(f, "unknown")
    f.slot_names[es] = "__env"
    f.env_slot = es
    f.ownership.borrow(es)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    m.cur_line = m.wrappers[p].node.line
    mark: int = e_call_rt(m, f, "pa_rc_mark", IR_INT, [])
    i = 0
    while i < len(f.params):
        if is_heap(m.imports, f.param_ty[i]):
            lv: int = e_load_slot(m, f, f.params[i], f.param_ty[i])
            rc_inc(m, f, lv)
        i += 1
    callee: int = ft_read_cap(m, f, 0, fty)
    root_ty: str = "dict[" + pt[0] + ", unknown]"
    cur: int = ft_read_cap(m, f, 1, root_ty)
    retslot: int = fn_slot_new(f, rty)
    ntotal: int = len(pt)
    i = 0
    while i < ntotal:
        kt: str = pt[i]
        key: int = e_load_slot(m, f, pslots[i], kt)
        cond: int = e_call_rt(m, f, "pa_dict_contains", IR_BOOL, [cur, key])
        hit: int = fn_new_block(f, "lru.hit")
        miss: int = fn_new_block(f, "lru.miss")
        join: int = fn_new_block(f, "lru.join")
        e_branch(m, f, cond, hit, miss)
        if i + 1 < ntotal:
            next_kt: str = pt[i + 1]
            next_ty: str = "dict[" + next_kt + ", unknown]"
            if i + 2 >= ntotal:
                next_ty = "dict[" + next_kt + ", " + rty + "]"
            cs: int = fn_slot_new(f, next_ty)
            fn_switch(f, miss)
            nd: int = e_call_rt(m, f, "pa_dict_new", next_ty,
                                [e_const_int(m, f, hash_key_kind_of(m, next_kt)),
                                 e_const_int(m, f, own_kind_of(m.imports, next_kt)),
                                 e_const_int(m, f, 2),
                                 e_const_int(m, f, -1), e_const_int(m, f, -1)])
            rc_temp_push_borrowed(m, f, nd)
            ft_retain_key(m, f, key, kt)
            rc_inc(m, f, nd)
            e_call_rt_void(m, f, "pa_dict_set", [cur, key, nd])
            e_store_slot(m, f, cs, nd)
            e_jump(m, f, join)
            fn_switch(f, hit)
            got: int = e_call_rt(m, f, "pa_dict_get", next_ty, [cur, key])
            e_store_slot(m, f, cs, got)
            e_jump(m, f, join)
            fn_switch(f, join)
            cur = e_load_slot(m, f, cs, next_ty)
        else:
            fn_switch(f, miss)
            call_args: list[int] = []
            j: int = 0
            while j < ntotal:
                call_args.append(e_load_slot(m, f, pslots[j], pt[j]))
                j += 1
            rv: int = e_call_ind(m, f, callee, rty, call_args)
            if is_heap(m.imports, rty):
                rc_temp_push_borrowed(m, f, rv)
            ft_retain_key(m, f, key, kt)
            if is_heap(m.imports, rty):
                rc_inc(m, f, rv)
            e_call_rt_void(m, f, "pa_dict_set", [cur, key, rv])
            e_store_slot(m, f, retslot, rv)
            e_jump(m, f, join)
            fn_switch(f, hit)
            got2: int = e_call_rt(m, f, "pa_dict_get", rty, [cur, key])
            e_store_slot(m, f, retslot, got2)
            e_jump(m, f, join)
            fn_switch(f, join)
        i += 1
    outv: int = e_load_slot(m, f, retslot, rty)
    if is_heap(m.imports, rty):
        rc_inc(m, f, outv)
    rc_cleanup(m, f, mark)
    i = 0
    while i < len(f.params):
        if is_heap(m.imports, f.param_ty[i]):
            lv2: int = e_load_slot(m, f, f.params[i], f.param_ty[i])
            rc_dec(m, f, lv2)
            e_store_slot(m, f, f.params[i], e_const_int(m, f, 0))
        i += 1
    e_return(m, f, outv)
    m.funcs.append(f)


def ft_emit_wrappers(m: IrMod) -> None:
    # partial、lru_cache、绑定方法和线程包装器共享同一函数编号空间。
    if not m.wrappers and not m.vt_wrappers:
        return
    if len(m.funcs) != m.fn_scan_count:
        unsup("synthesized wrapper base mismatch")
    p: int = 0
    v: int = 0
    while p < len(m.wrappers) or v < len(m.vt_wrappers):
        if v < len(m.vt_wrappers) and m.vt_wrappers[v].idx == len(m.funcs):
            m.funcs.append(m.vt_wrappers[v])
            v += 1
            continue
        if p >= len(m.wrappers) or m.wrappers[p].idx != len(m.funcs):
            unsup("synthesized wrapper index mismatch")
        if m.wrappers[p].kind == 1:
            ft_emit_partial(m, p)
        elif m.wrappers[p].kind == 2:
            ft_emit_lru(m, p)
        else:
            unsup("synthesized wrapper kind")
        p += 1

# ── reduce（functools 调用 + functools 降级）──
def ft_cb_params(ft: str) -> list[str]:
    # 回调签名形参表（不含返回）；非函数值返回空表。
    ps: list[str] = ty_func_parts(ft)
    if not ps:
        return ps
    return ps[0:len(ps) - 1]


def ft_cb_fp(ft: str) -> int:
    # 两个形参都必须恰好是 float：回调入口才是 xmm0/xmm1，double 版跳板
    # 才对得上（同判据；混合 ABI 两套跳板都不对）。
    ps: list[str] = ft_cb_params(ft)
    if len(ps) < 2:
        return 0
    if ps[0] == IR_FLOAT and ps[1] == IR_FLOAT:
        return 1
    return 0
