# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_pymod.py ——新增段（纯 Python stdlib 源模块编译管线；无语料基线整文件）。
# 顺序契约：lower_base.py → lower_ir.py → lower_import.py → lower_native.py → lower_pymod.py
# （各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# 提取模块声明、默认值和类名；模块本体独立编译。
# 每个模块只发一次 import.module。常量通过外部全局读取，函数通过模块绑定间接调用。
# 未建模的接口必须明确拒绝，不能按模块名猜测类型。
#
# 口径要点（stage0 -O0 实测）：
#   * 模块名和源码路径统一登记在 PY_MODULE_PATHS；原生成员优先于扩展接口。
#   * 类型文本：object/Any/未知名 -> unknown；裸 list -> list[unknown]；
#     模块内类名原样；函数类型文本带 `=?` 默认值标记、kwonly 前有 `*`；
#   * import.module 的 m 下标 = 模块名在 imports 表中的首次出现序（去重）；
#   * 间接调用的堆返回进临时栈（plain pa_rc_temp，与 lower 的 def_heap 同口径）。
from os.path import abspath, exists

def pymod_is_module(imports_ctx: PyImportContext, nm: str) -> bool:
    if imports_ctx.options.module_map.get(nm, "") != "":
        return True
    if nm in PY_MODULE_PATHS:
        return True
    if imports_ctx.source.path != "":
        if pymod_local_source(imports_ctx.source.path, nm) != "":
            return True
    return False


def pymod_basename(p: str) -> str:
    i: int = len(p) - 1
    while i >= 0:
        if p[i] == "/" or p[i] == "\\":
            return p[i + 1:len(p)]
        i -= 1
    return p


def pymod_package_name(mod: str, srcpath: str) -> str:
    # A package's own __init__.py has package name == module name; a submodule
    # belongs to its parent package.  A top-level module has an empty package.
    if pymod_basename(srcpath) == "__init__.py":
        return mod
    dot: int = mod.rfind(".")
    if dot < 0:
        return ""
    return mod[:dot]


def pymod_canon_name(imports_ctx: PyImportContext, srcpath: str, nm: str) -> str:
    # 相对导入（".mod" / "..pkg.mod"）按当前模块包名展开为规范模块名。
    lv: int = 0
    while lv < len(nm) and nm[lv] == ".":
        lv += 1
    if lv == 0:
        return nm
    cur: str = imports_ctx.source.name
    if cur == "" or cur == "__main__":
        return nm
    rest: str = nm[lv:len(nm)]
    parts: list[str] = mod_split(cur, ".")
    base: list[str] = []
    lim: int = len(parts)
    if pymod_basename(srcpath) != "__init__.py":
        lim = lim - 1
    i: int = 0
    while i < lim:
        base.append(parts[i])
        i += 1
    up: int = lv - 1
    while up > 0:
        if len(base) > 0:
            base.pop()
        up -= 1
    if rest != "":
        rp: list[str] = mod_split(rest, ".")
        i = 0
        while i < len(rp):
            if rp[i] != "":
                base.append(rp[i])
            i += 1
    out: str = ""
    i = 0
    while i < len(base):
        if i > 0:
            out += "."
        out += base[i]
        i += 1
    return out


def pymod_local_source(srcpath: str, nm: str) -> str:
    # 本地模块：从源文件目录起逐级向上找 <root>/a/b.py 或 <root>/a/b/__init__.py。
    if nm == "" or nm.find(".") == 0:
        return ""
    parts: list[str] = mod_split(nm, ".")
    rel: str = ""
    i: int = 0
    while i < len(parts):
        if parts[i] == "":
            return ""
        if i > 0:
            rel += "/"
        rel += parts[i]
        i += 1
    d: str = ""
    if srcpath != "":
        d = pymod_dirname(abspath(srcpath))
    hop: int = 0
    while hop < 10:
        pref: str = ""
        if d != "":
            pref = d + "/"
        c1: str = pref + rel + ".py"
        if pymod_is_file(c1):
            return c1
        c2: str = pref + rel + "/__init__.py"
        if pymod_is_file(c2):
            return c2
        if d == "":
            break
        nd: str = pymod_dirname(d)
        if nd == d:
            break
        d = nd
        hop += 1
    return ""


def pymod_source_rel(nm: str) -> str:
    return PY_MODULE_PATHS.get(nm, "")


# 模块别名和 from-import 共享词法命名空间；0 表示局部遮蔽，正数为成员类别。
PY_MODULE: int = -1


class PySymbolBinding:
    def __init__(self, name: str, mod: str, member: str, kind: int, ty: str) -> None:
        self.name: str = name
        self.mod: str = mod
        self.member: str = member
        self.kind: int = kind
        self.ty: str = ty
        self.native_qualifier: str = ""
        self.modules: list[str] = []
        self.slot: int = -1


class PyImportScope:
    def __init__(self) -> None:
        self.symbols: dict[str, PySymbolBinding] = {}
        self.wrappers: dict[str, int] = {}


class PyImportItem:
    def __init__(self, mod: str, bind: str) -> None:
        self.mod: str = mod
        self.bind: str = bind


class PyMemberRef:
    def __init__(self, mod: str, member: str, kind: int) -> None:
        self.mod: str = mod
        self.member: str = member
        self.kind: int = kind


class PyFunctionSignature:
    def __init__(self, key: str, params: list[str], defs: list[str], names: list[str], ret: str) -> None:
        self.key: str = key
        self.params: list[str] = params
        self.defaults: list[str] = defs
        self.names: list[str] = names
        self.ret: str = ret
        # ABI 文本不区分裸 list 与 list[object]，按名字保留显式动态形参。
        self.dynamic_lists: list[str] = []

    def record_list_params(self, fn: Node) -> None:
        for arg in fn.args_info:
            if lh_ann_explicit_unknown(arg.ann) == 1:
                self.dynamic_lists.append(arg.name)


class PyModuleConstant:
    def __init__(self, key: str, ty: str) -> None:
        self.key: str = key
        self.ty: str = ty


class PyAnnotationScope:
    def __init__(self, path: str) -> None:
        self.path: str = path
        self.imports: dict[str, PyMemberRef] = {}


def py_scope_enter(imports_ctx: PyImportContext, params: list[str], body: list[Node]) -> None:
    scope: PyImportScope = PyImportScope()
    for name in params:
        scope.symbols[name] = PY_UNBOUND
    # 按函数整体确定局部遮蔽，不因语句所在分支改变。
    if imports_ctx.scopes[0].symbols or len(imports_ctx.scopes) > 1:
        locals0: list[str] = []
        hoist_collect(body, locals0)
        globals0: list[str] = []
        collect_global_names(body, globals0)
        for local in locals0:
            if local not in globals0:
                scope.symbols[local] = PY_UNBOUND
    imports_ctx.scopes.append(scope)
    # 原生调用在推断期也要能解析；随词法作用域出栈，无需全表快照。
    mod_scan_imports(imports_ctx, body)


def py_scope_leave(imports_ctx: PyImportContext) -> None:
    imports_ctx.scopes.pop()


def py_scope_current(imports_ctx: PyImportContext) -> PyImportScope:
    return imports_ctx.scopes[len(imports_ctx.scopes) - 1]


def py_lookup(imports_ctx: PyImportContext, name: str) -> PySymbolBinding:
    i: int = len(imports_ctx.scopes) - 1
    while i >= 0:
        scope: PyImportScope = imports_ctx.scopes[i]
        if name in scope.symbols:
            return scope.symbols[name]
        i -= 1
    return PY_UNBOUND


def pymod_alias_add(imports_ctx: PyImportContext, bind: str, mod: str) -> None:
    register_callback_module(imports_ctx, mod)
    scope: PyImportScope = py_scope_current(imports_ctx)
    binding: PySymbolBinding = scope.symbols.get(bind, PY_UNBOUND)
    if binding.kind != PY_MODULE:
        binding = PySymbolBinding(bind, mod, "", PY_MODULE, "")
        scope.symbols[bind] = binding
    binding.mod = mod
    if mod not in binding.modules:
        binding.modules.append(mod)


def pymod_alias_find(imports_ctx: PyImportContext, bind: str) -> str:
    binding: PySymbolBinding = py_lookup(imports_ctx, bind)
    if binding.kind == PY_MODULE:
        return binding.mod
    return ""


def pymod_root_candidates(imports_ctx: PyImportContext, srcpath: str) -> int:
    imports_ctx.roots.clear()
    if imports_ctx.options.stdlib != "":
        imports_ctx.roots.append(imports_ctx.options.stdlib)
        return 1
    imports_ctx.roots.append("stdlib")
    d: str = ""
    if srcpath != "":
        d = pymod_dirname(abspath(srcpath))
    i: int = 0
    while i < 8:
        if d == "":
            break
        imports_ctx.roots.append(d + "/stdlib")
        nd: str = pymod_dirname(d)
        if nd == d:
            break
        d = nd
        i += 1
    return len(imports_ctx.roots)


def pymod_dirname(p: str) -> str:
    i: int = len(p) - 1
    while i >= 0:
        if p[i] == "/" or p[i] == "\\":
            return p[0:i]
        i -= 1
    return ""


def pymod_find_source(imports_ctx: PyImportContext, srcpath: str, nm: str) -> str:
    mapped: str = imports_ctx.options.module_map.get(nm, "")
    if mapped != "":
        return mapped
    sp0: str = pymod_local_source(srcpath, nm)
    if sp0 != "":
        return sp0
    rel: str = pymod_source_rel(nm)
    if rel == "":
        return ""
    pymod_root_candidates(imports_ctx, srcpath)
    i: int = 0
    while i < len(imports_ctx.roots):
        cand: str = imports_ctx.roots[i] + "/" + rel
        if pymod_is_file(cand):
            return cand
        i += 1
    return ""


def pymod_is_file(p: str) -> bool:
    # from os.path import exists（native 网关）：不抛异常地判存在。
    if exists(p):
        return True
    return False


# ── 接口提取（模块源码 AST -> 类型文本表）──────────────────────────
def pymod_ann_other_cls(imports_ctx: PyImportContext, nm: str) -> str:
    # cover1：已加载模块类表里按类名（后缀匹配）找跨模块类注解名；
    # 找不到返回空串（调用方回退 unknown）。
    ci: int = imports_ctx.short_names.get(nm, -1)
    if ci >= 0:
        return imports_ctx.layouts[ci].ty
    return ""


def pymod_ann_ty(imports_ctx: PyImportContext, n: Node, mod: str) -> str:
    if n.kind == "LEAF":
        h: str = n.head
        if h == "Name(int)":
            return IR_INT
        if h == "Name(bool)":
            return IR_BOOL
        if h == "Name(str)":
            return IR_STR
        if h == "Name(float)":
            return IR_FLOAT
        if h == "Name(bytes)":
            return "bytes"
        if h == "Name(u64)":
            return "u64"
        if h == "Name(big)":
            return "big"
        if h == "Constant(None)":
            return IR_NONE
        if h.startswith("Name("):
            nm: str = head_args(h)
            # P0：裸容器注解 → 元素域 unknown（stage0 typecheck 的 fresh_hole
            # 在模块接口里的打印口径：list[unknown] / dict[unknown, unknown] / ...）。
            # 此前一律当 unknown 会让 extern 全局类型文本与 stage0 不逐字节。
            if nm == "list":
                return "list[unknown]"
            if nm == "dict":
                return "dict[unknown, unknown]"
            if nm == "tuple":
                return "tuple[unknown]"
            if nm == "set":
                return "set[unknown]"
            key: str = mod + "." + nm
            i: int = 0
            while i < len(imports_ctx.classes):
                if imports_ctx.classes[i] == key:
                    cci_a: int = pymodcls_of_attr(imports_ctx, mod, nm)
                    if cci_a >= 0:
                        return imports_ctx.layouts[cci_a].ty
                    return pymodcls_type(mod, nm)
                i += 1
            lt: str = pymod_ann_local_ty(imports_ctx, nm)
            if lt != "":
                return lt
            other: str = pymod_ann_other_cls(imports_ctx, nm)
            if other != "":
                return other
            if struct_find(imports_ctx.semantic.c_imports, nm) >= 0:
                return nm
            at: str = ann_name_ty(imports_ctx, nm)
            if at != "":
                return at
            return "unknown"
        if h.startswith("Constant("):
            # cover1：前向引用字符串注解（class 名在函数之后定义时 stage0
            # typecheck 按名字解析）→ 与 Name 注解同口径解析。
            return pymod_ann_const(imports_ctx, h, mod)
        return "unknown"
    if n.kind == "BIN" and n.head == "Subscript":
        if n.kids[0].kind != "LEAF":
            return "unknown"
        bh: str = n.kids[0].head
        if bh == "Name(Callable)":
            # typing.Callable[[A, B], R] -> func(A, B) -> R（stage0 typecheck
            # 的模块接口文本；functools.cmp_to_key 的返回函数值）。
            call_args: Node = n.kids[1]
            if call_args.kind != "SEQ" or call_args.head != "Tuple" or len(call_args.kids) != 2:
                return "unknown"
            plist: Node = call_args.kids[0]
            call_fields: list[str] = []
            if plist.kind == "SEQ" and plist.head == "List":
                i0: int = 0
                while i0 < len(plist.kids):
                    call_fields.append(pymod_ann_ty(imports_ctx, plist.kids[i0], mod))
                    i0 += 1
            elif plist.kind == "LEAF" and plist.head == "Constant(Ellipsis)":
                call_fields.append("*unknown")
            return ty_func(call_fields, pymod_ann_ty(imports_ctx, call_args.kids[1], mod))
        if bh == "Name(Optional)":
            et: str = pymod_ann_ty(imports_ctx, n.kids[1], mod)
            if et == "":
                et = "unknown"
            return et + " | None"
        if bh == "Name(list)":
            et: str = pymod_ann_ty(imports_ctx, n.kids[1], mod)
            return "list[" + et + "]"
        if bh == "Name(dict)":
            tk: Node = n.kids[1]
            if tk.kind != "SEQ" or tk.head != "Tuple" or len(tk.kids) != 2:
                return "unknown"
            kt: str = pymod_ann_ty(imports_ctx, tk.kids[0], mod)
            vt: str = pymod_ann_ty(imports_ctx, tk.kids[1], mod)
            return "dict[" + kt + ", " + vt + "]"
        if bh == "Name(deque)" or bh == "Name(Deque)":
            return "collections.deque"
        if bh == "Name(ptr)":
            return "ptr[" + pymod_ann_ty(imports_ctx, n.kids[1], mod) + "]"
        if bh == "Name(Chan)":
            return "chan[" + pymod_ann_ty(imports_ctx, n.kids[1], mod) + "]"
        if bh == "Name(tuple)":
            tk2: Node = n.kids[1]
            parts: list[Node] = []
            if tk2.kind == "SEQ" and tk2.head == "Tuple":
                parts = tk2.kids
            else:
                parts.append(tk2)
            # tuple[T, ...] 是变长元组，不能退化为固定二元组（单元素 repr 需要尾逗号）。
            if len(parts) == 2 and parts[1].kind == "LEAF" and parts[1].head == "Constant(Ellipsis)":
                return "tuple[" + pymod_ann_ty(imports_ctx, parts[0], mod) + ", ...]"
            txt: str = "tuple["
            i2: int = 0
            while i2 < len(parts):
                if i2 > 0:
                    txt += ", "
                txt += pymod_ann_ty(imports_ctx, parts[i2], mod)
                i2 += 1
            return txt + "]"
        return "unknown"
    if n.kind == "BIN" and n.head == "BinOp(|)":
        lt: str = pymod_ann_ty(imports_ctx, n.kids[0], mod)
        rt: str = pymod_ann_ty(imports_ctx, n.kids[1], mod)
        if lt == "" or rt == "":
            return "unknown"
        if rt == IR_NONE:
            return lt + " | None"
        if lt == IR_NONE:
            return rt + " | None"
        return lt + " | " + rt
    if n.kind == "BIN" and n.head[0:11] == "Attribute(.":
        attr: str = n.head[11:len(n.head) - 1]
        if is_name_expr(n.kids[0]):
            bnm: str = head_args(n.kids[0].head)
            at: str = ann_tbl_find(ANN_ATTR_TYS, bnm + "." + attr)
            if at != "":
                return at
        return "unknown"
    return "unknown"


# 默认值编码：i<十进制> / f<十进制文本> / b0|b1 / s<原始串> / n(None) /
# x=有默认值但不可字面化（调用点用默认时 fail-closed）。"" = 无默认值。
# cover1：模块常量名的默认值（tarfile.open(format=PAX_FORMAT)）按模块
# 常量表里登记的字面量编码还原（stage0 在调用点直接内联 const.int 2）。
class PyModuleSource:
    # 递归提取接口时切换整个源上下文，默认值不能借用依赖模块的同名常量。
    def __init__(self, name: str, path: str) -> None:
        self.name: str = name
        self.path: str = path
        self.defaults: dict[str, str] = {}


def pymod_defval_add(imports_ctx: PyImportContext, mod: str, name: str, enc: str) -> None:
    imports_ctx.source.defaults[mod + "." + name] = enc


def pymod_defval_find(imports_ctx: PyImportContext, mod: str, name: str) -> str:
    return imports_ctx.source.defaults.get(mod + "." + name, "")


def pymod_scan_defvals(imports_ctx: PyImportContext, mod: str, st: Node) -> None:
    # 模块级「标注/赋值 + 字面量初值」常量：登记默认值可还原的字面量编码。
    tg: Node = st
    vn: list[Node] = []
    if st.kind == "LABELED" and st.head == "AnnAssign":
        tg = grp(st, "target:")[0]
        vals0: list[Node] = maybe_grp(st, "value:")
        if len(vals0) == 1:
            vn.append(vals0[0])
    elif st.kind == "LABELED" and st.head == "Assign":
        vals1: list[Node] = grp(st, "value:")
        if len(vals1) == 1:
            vn.append(vals1[0])
        tg = grp(st, "target:")[0]
    if not vn:
        return
    if not is_name_expr(tg):
        return
    enc: str = pymod_default_enc(imports_ctx, vn[0])
    if enc not in ("", "x"):
        pymod_defval_add(imports_ctx, mod, head_args(tg.head), enc)


def pymod_default_enc(imports_ctx: PyImportContext, n: Node) -> str:
    if is_name_expr(n):
        # cover1：默认值是模块常量名（tarfile.open(format=PAX_FORMAT)）：
        # 模块常量表里登记过字面量初值时按同值编码（stage0 在调用点内联常量）。
        found: str = pymod_defval_find(imports_ctx, imports_ctx.source.name, head_args(n.head))
        if found != "":
            return found
        # 非字面量默认值：编码 x = 调用点用默认时 fail-closed（保持「有默认」形状）。
        return "x"
    return literal_default_enc(n)


def literal_default_enc(n: Node) -> str:
    if n.kind == "BIN" and n.head[0:8] == "UnaryOp(":
        op: str = head_args(n.head)
        if op == "-" and len(n.kids) == 1:
            e: str = literal_default_enc(n.kids[0])
            if e.startswith("i"):
                return "i-" + e[1:]
            if e.startswith("B"):
                return "B-" + e[1:]
            if e.startswith("f"):
                return "f-" + e[1:]
        return "x"
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return "x"
    if node_has_label(n, "float"):
        # parser dump 的 float 文本是 .6g（1.0 会退化成 Constant(1)）：默认值按
        # 源码原文编码，交给 float() 还原（stage0 LiteralValue::Float 同口径）。
        return "f" + n.ftext
    inner: str = const_inner(n.head)
    if inner == "None":
        return "n"
    if inner == "True":
        return "b1"
    if inner == "False":
        return "b0"
    if inner.startswith("big "):
        return "B" + inner[4:len(inner)]
    if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
        # bytes 默认值：stage0 LiteralValue::Kind::Bytes（IR const.bytes）。
        return "y" + decode_bytes_inner(inner[2:len(inner) - 1])
    if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
        if len(inner) < 2:
            return "x"
        return "s" + decode_str_inner(inner[1:len(inner) - 1])
    if inner.find(".") >= 0 or inner.find("e") >= 0 or inner.find("E") >= 0:
        return "f" + inner
    if len(inner) > 3 and inner.endswith("u64"):
        return "u" + inner
    return "i" + inner


def pymod_default_ty(enc: str) -> str:
    if enc == "":
        return ""
    c: str = enc[0:1]
    if c == "i":
        return IR_INT
    if c == "f":
        return IR_FLOAT
    if c == "b":
        return IR_BOOL
    if c == "s":
        return IR_STR
    if c == "n":
        return IR_NONE
    if c == "y":
        return "bytes"
    if c == "u":
        return "u64"
    if c == "B":
        return "big"
    return ""


def pymod_ftype(params: list[str], defs: list[str], ret: str) -> str:
    s: str = "func("
    i: int = 0
    while i < len(params):
        if i > 0:
            s += ", "
        if params[i] == "*":
            s += "*"
        elif params[i][0:1] == "*":
            # B03：*args 形参（接口表项编码 "*<元素类型>"）→ "*<ty>"。
            s += params[i]
        else:
            s += params[i]
            if i < len(defs):
                if defs[i] != "":
                    s += "=?"
        i += 1
    s += ") -> " + ret
    return s


def pymod_add_fn(imports_ctx: PyImportContext, mod: str, name: str, params: list[str], defs: list[str], pnames: list[str], ret: str) -> PyFunctionSignature:
    key: str = mod + "." + name
    if key not in imports_ctx.fn_index:
        imports_ctx.fn_index[key] = len(imports_ctx.functions)
    signature: PyFunctionSignature = PyFunctionSignature(key, params, defs, pnames, ret)
    imports_ctx.functions.append(signature)
    return signature


def pymod_add_const(imports_ctx: PyImportContext, mod: str, name: str, ty: str) -> None:
    key: str = mod + "." + name
    if key not in imports_ctx.const_index:
        imports_ctx.const_index[key] = len(imports_ctx.constants)
    imports_ctx.constants.append(PyModuleConstant(key, ty))


def pymod_add_cls(imports_ctx: PyImportContext, mod: str, name: str) -> None:
    imports_ctx.classes.append(mod + "." + name)


def pymod_scan_fn(imports_ctx: PyImportContext, mod: str, n: Node, ret: str) -> None:
    # 顶层函数接口：posonly/arg + kwonly（kwonly 前插 "*"）；vararg/kwarg/
    # 无返回注解的形态不建模（成员查询时 fail-closed）。
    params: list[str] = []
    defs: list[str] = []
    pnames: list[str] = []
    tail_defaults: list[Node] = n.defaults
    ndef: int = len(tail_defaults)
    npos: int = 0
    i: int = 0
    while i < len(n.args_info):
        a0: ArgRec = n.args_info[i]
        if a0.kind == "arg" or a0.kind == "posonly":
            npos += 1
        i += 1
    kidx: int = 0
    started_kw: bool = False
    has_va: bool = False
    i = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        k: str = a.kind
        if k == "kwarg":
            return
        pty: str = "unknown"
        if a.ann.kind != "":
            pty = pymod_ann_ty(imports_ctx, a.ann, mod)
        if k == "vararg":
            # B03（heapq.merge）：*args 建模为形参表项 "*<元素类型>"；
            # 调用点把它打包成 list[<元素类型>]（stage0 bind_args 口径）。
            params.append("*" + pty)
            defs.append("")
            pnames.append(a.name)
            has_va = True
            i += 1
            continue
        if k == "kwonly":
            if not started_kw and not has_va:
                params.append("*")
                defs.append("")
                pnames.append("")
                started_kw = True
            params.append(pty)
            pnames.append(a.name)
            denc: str = ""
            if kidx < len(n.kw_defaults):
                denc = pymod_default_enc(imports_ctx, n.kw_defaults[kidx])
            defs.append(denc)
            kidx += 1
        else:
            params.append(pty)
            pnames.append(a.name)
            # 尾部默认值按位置对齐：npos 个位置参数的最后 ndef 个有默认。
            denc2: str = ""
            if i >= npos - ndef:
                di: int = i - (npos - ndef)
                if di >= 0 and di < ndef:
                    denc2 = pymod_default_enc(imports_ctx, tail_defaults[di])
            defs.append(denc2)
        i += 1
    # contextmanager 的包装结果接收 *args，按合成签名登记，避免装饰器重绑定丢失调用约定。
    fnm: str = head_args(n.head)
    if ret == "" and mod == "contextlib" and fnm == "contextmanager":
        ret = "func(*unknown) -> _GeneratorContextManager"
    if ret == "":
        # 未注解返回：导出接口先按 unknown 建模（跨模块调用仍可走统一 ABI），
        # 具体类型由后续推断收敛；缺失登记会让 from-import 直接拒编。
        ret = "unknown"
    signature: PyFunctionSignature = pymod_add_fn(imports_ctx, mod, fnm, params, defs, pnames, ret)
    signature.record_list_params(n)


def pymod_scan_const(imports_ctx: PyImportContext, mod: str, n: Node, stmts: list[Node]) -> None:
    # 顶层常量：AnnAssign 形态按注解；Assign 形态按表达式类型（字面量/
    # 构造调用/模块常量/数值运算；见 pymod_const_ty）。
    if n.kind == "LABELED" and n.head == "AnnAssign":
        tg: Node = grp(n, "target:")[0]
        if not is_name_expr(tg):
            return
        ty: str = pymod_ann_ty(imports_ctx, grp(n, "annotation:")[0], mod)
        pymod_add_const(imports_ctx, mod, head_args(tg.head), ty)
        return
    if n.kind != "LABELED" or n.head != "Assign":
        return
    vals: list[Node] = grp(n, "value:")
    if len(vals) != 1:
        return
    ty2: str = pymod_const_ty(imports_ctx, mod, vals[0], stmts)
    if ty2 == "":
        return
    j: int = 0
    while j < len(n.groups):
        if n.groups[j].label == "target:":
            tg2: Node = n.groups[j].kids[0]
            if is_name_expr(tg2):
                pymod_add_const(imports_ctx, mod, head_args(tg2.head), ty2)
        j += 1


def pymod_const_ty(imports_ctx: PyImportContext, mod: str, n: Node, stmts: list[Node]) -> str:
    e: str = pymod_default_enc(imports_ctx, n)
    if e not in ("", "x"):
        return pymod_default_ty(e)
    # dict 字面量常量（errno.errorcode = {...}）：模块级 dict 的键/值域
    # 由字面量逐项 join 得出（stage0 typecheck 的 dict 字面量定型同口径）。
    # 只有「键域与值域都确定」的 dict 才登记为模块常量 —— 键域含 unknown
    # 时 dict 是待填的洞（stage0 refine_empty_globals），不能当常量导出。
    if n.kind == "LABELED" and n.head == "Dict":
        return pymod_dict_const_ty(imports_ctx, n)
    if n.kind == "SEQ" and n.head == "Tuple":
        # 元组常量（functools.WRAPPER_ASSIGNMENTS/UPDATES）。
        txt: str = "tuple["
        i: int = 0
        while i < len(n.kids):
            t: str = pymod_literal_elem_ty(imports_ctx, n.kids[i])
            if t == "":
                return ""
            if i > 0:
                txt += ", "
            txt += t
            i += 1
        if len(n.kids) == 0:
            return "tuple[]"
        return txt + "]"
    if is_name_expr(n):
        ci: int = pymod_const_idx(imports_ctx, mod, head_args(n.head))
        if ci >= 0:
            return imports_ctx.constants[ci].ty
        return ""
    if n.kind == "CALL":
        ct: str = pymod_call_cls_ty(imports_ctx, mod, stmts, n)
        if ct != "":
            return ct
        return ""
    if is_attribute_expr(n):
        return pymod_attr_const_ty(imports_ctx, mod, stmts, n)
    if n.kind == "BIN" and n.head[0:6] == "BinOp(":
        op: str = head_args(n.head)
        if op not in ("+", "-", "*", "/", "//", "%"):
            return ""
        lt: str = pymod_const_ty(imports_ctx, mod, n.kids[0], stmts)
        rt: str = pymod_const_ty(imports_ctx, mod, n.kids[1], stmts)
        if lt == "" or rt == "":
            return ""
        if op == "+":
            if lt == rt:
                return lt
            if is_num_ty(lt) == 1 and is_num_ty(rt) == 1 and (lt == IR_FLOAT or rt == IR_FLOAT):
                return IR_FLOAT
            return ""
        if is_num_ty(lt) == 1 and is_num_ty(rt) == 1:
            if op == "/":
                return IR_FLOAT
            if lt == IR_FLOAT or rt == IR_FLOAT:
                return IR_FLOAT
            return IR_INT
        return ""
    return ""


def pymod_reexport_scan(imports_ctx: PyImportContext, mod: str, stmts: list[Node], srcpath: str) -> None:
    # 本地模块/包：顶层 from-import 的名字也属于本模块接口（package __init__
    # 的再导出；导出名为绑定名，源成员名单独解析）。
    if pymod_source_rel(mod) != "":
        return
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "LEAF" and st.head[0:11] == "ImportFrom(":
            raw: str = st.head[11:len(st.head) - 1]
            tgt: str = pymod_canon_name(imports_ctx, srcpath, raw)
            if tgt != mod and pymod_ensure(imports_ctx, srcpath, tgt):
                j: int = 0
                while j < len(st.labels):
                    mem: str = st.labels[j]
                    bd: str = mem
                    if j < len(st.imp_names):
                        bd = st.imp_names[j]
                    if mem == "*":
                        j += 1
                        continue
                    fi: int = pymod_fn_row(imports_ctx, tgt, mem)
                    if fi >= 0:
                        if pymod_fn_row(imports_ctx, mod, bd) < 0:
                            origin: PyFunctionSignature = imports_ctx.functions[fi]
                            exported: PyFunctionSignature = pymod_add_fn(imports_ctx, mod, bd, origin.params[:],
                                                                         origin.defaults[:], origin.names[:], origin.ret)
                            exported.dynamic_lists = origin.dynamic_lists[:]
                    else:
                        ci: int = pymod_const_idx(imports_ctx, tgt, mem)
                        if ci >= 0:
                            if pymod_const_idx(imports_ctx, mod, bd) < 0:
                                pymod_add_const(imports_ctx, mod, bd, imports_ctx.constants[ci].ty)
                        else:
                            cci: int = pymodcls_of_attr(imports_ctx, tgt, mem)
                            if cci >= 0:
                                ckey: str = pymodcls_key(mod, bd)
                                if pymod_not_in(imports_ctx.classes, ckey):
                                    pymod_add_cls(imports_ctx, mod, bd)
                                if pymodcls_find(imports_ctx, ckey) < 0:
                                    imports_ctx.layout_index[ckey] = cci
                    j += 1
        i += 1


def pymod_public_members(imports_ctx: PyImportContext, mod: str) -> list[str]:
    out: list[str] = []
    pref: str = mod + "."
    i: int = 0
    while i < len(imports_ctx.constants):
        k: str = imports_ctx.constants[i].key
        if k[0:len(pref)] == pref:
            nm: str = k[len(pref):len(k)]
            if nm[0:1] != "_":
                if pymod_not_in(out, nm):
                    out.append(nm)
        i += 1
    i = 0
    while i < len(imports_ctx.functions):
        k = imports_ctx.functions[i].key
        if k[0:len(pref)] == pref:
            nm = k[len(pref):len(k)]
            if nm[0:1] != "_":
                if pymod_not_in(out, nm):
                    out.append(nm)
        i += 1
    i = 0
    while i < len(imports_ctx.classes):
        k = imports_ctx.classes[i]
        if k[0:len(pref)] == pref:
            nm = k[len(pref):len(k)]
            if nm[0:1] != "_":
                if pymod_not_in(out, nm):
                    out.append(nm)
        i += 1
    return out


def pymod_not_in(xs: list[str], nm: str) -> bool:
    i: int = 0
    while i < len(xs):
        if xs[i] == nm:
            return False
        i += 1
    return True


def pymod_yenv_set(ns: list[str], ts: list[str], nm: str, ty: str) -> None:
    i: int = 0
    while i < len(ns):
        if ns[i] == nm:
            ts[i] = ty
            return
        i += 1
    ns.append(nm)
    ts.append(ty)


def pymod_yenv_get(ns: list[str], ts: list[str], nm: str) -> str:
    i: int = 0
    while i < len(ns):
        if ns[i] == nm:
            return ts[i]
        i += 1
    return "unknown"


def pymod_yield_expr_ty(imports_ctx: PyImportContext, n: Node, ns: list[str], ts: list[str]) -> str:
    if n.kind == "LEAF":
        e: str = pymod_default_enc(imports_ctx, n)
        if e not in ("", "x"):
            return pymod_default_ty(e)
        if n.head[0:9] == "Constant(":
            inner: str = const_inner(n.head)
            if inner.startswith("big "):
                return "big"
        return "unknown"
    if is_name_expr(n):
        return pymod_yenv_get(ns, ts, head_args(n.head))
    if n.kind == "BIN":
        if is_attribute_expr(n):
            return "unknown"
        if n.head[0:6] == "BinOp(":
            op: str = head_args(n.head)
            lt: str = pymod_yield_expr_ty(imports_ctx, n.kids[0], ns, ts)
            rt: str = pymod_yield_expr_ty(imports_ctx, n.kids[1], ns, ts)
            if op == "+":
                if lt == IR_STR and rt == IR_STR:
                    return IR_STR
                if lt == IR_STR or rt == IR_STR:
                    if (lt == IR_STR and (rt == IR_INT or rt == IR_BOOL)) or (rt == IR_STR and (lt == IR_INT or lt == IR_BOOL)):
                        return IR_STR
                    return "unknown"
                if lt == IR_FLOAT or rt == IR_FLOAT:
                    return IR_FLOAT
                if lt == IR_INT or lt == IR_BOOL:
                    if rt == IR_INT or rt == IR_BOOL:
                        return IR_INT
                return "unknown"
            if op == "*":
                if lt == IR_STR and (rt == IR_INT or rt == IR_BOOL):
                    return IR_STR
                if rt == IR_STR and (lt == IR_INT or lt == IR_BOOL):
                    return IR_STR
                if lt == IR_FLOAT or rt == IR_FLOAT:
                    return IR_FLOAT
                if (lt == IR_INT or lt == IR_BOOL) and (rt == IR_INT or rt == IR_BOOL):
                    return IR_INT
                return "unknown"
            if op in ("-", "//", "%", "**", "&", "|", "^", "<<", ">>"):
                if lt == IR_FLOAT or rt == IR_FLOAT:
                    return IR_FLOAT
                if (lt == IR_INT or lt == IR_BOOL) and (rt == IR_INT or rt == IR_BOOL):
                    return IR_INT
                return "unknown"
            return "unknown"
        if n.head[0:7] == "UnaryOp":
            op = head_args(n.head)
            if op == "not":
                return IR_BOOL
            ut: str = pymod_yield_expr_ty(imports_ctx, n.kids[0], ns, ts)
            if ut == IR_BOOL:
                return IR_INT
            if ut == IR_INT or ut == IR_FLOAT or ut == "big":
                return ut
            return "unknown"
        if n.head[0:5] == "Compare" or n.head[0:6] == "BoolOp":
            return IR_BOOL
        if n.head[0:8] == "Subscript":
            bt: str = pymod_yield_expr_ty(imports_ctx, n.kids[0], ns, ts)
            if bt == IR_STR:
                return IR_STR
            return "unknown"
    if n.kind == "SEQ" and n.head == "Tuple":
        return "tuple[unknown]"
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1:
            fe: Node = fk[0]
            if is_name_expr(fe):
                cnm: str = head_args(fe.head)
                if cnm == "str" or cnm == "repr" or cnm == "chr":
                    return IR_STR
                if cnm == "int" or cnm == "ord" or cnm == "len" or cnm == "hash":
                    return IR_INT
                if cnm == "float":
                    return IR_FLOAT
                if cnm == "bool":
                    return IR_BOOL
                if cnm == "list" or cnm == "sorted":
                    return "list[unknown]"
                return "unknown"
            if is_attribute_expr(fe):
                mem: str = fe.head[11:len(fe.head) - 1]
                rt0: str = pymod_yield_expr_ty(imports_ctx, fe.kids[0], ns, ts)
                if rt0 == IR_STR and mem in ("upper", "lower", "strip", "lstrip", "rstrip", "replace", "join", "title", "capitalize"):
                    return IR_STR
                if mem in ("append", "extend"):
                    return IR_NONE
            return "unknown"
    return "unknown"


def pymod_guess_iter_ty(imports_ctx: PyImportContext, n: Node, ns: list[str], ts: list[str]) -> str:
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1 and is_name_expr(fk[0]) and head_args(fk[0].head) == "range":
            return IR_INT
    t: str = pymod_yield_expr_ty(imports_ctx, n, ns, ts)
    if t.startswith("list[") and t[len(t) - 1:len(t)] == "]":
        return t[5:len(t) - 1]
    if t.startswith("generator[") and t[len(t) - 1:len(t)] == "]":
        return t[10:len(t) - 1]
    if t == IR_STR:
        return IR_STR
    return "unknown"


def pymod_scan_yields(imports_ctx: PyImportContext, n: Node, ns: list[str], ts: list[str], out: list[str]) -> None:
    if n.kind == "BIN" and n.head == "Yield":
        if len(n.kids) > 0:
            out.append(pymod_yield_expr_ty(imports_ctx, n.kids[0], ns, ts))
        else:
            out.append(IR_NONE)
        if len(n.kids) > 0:
            pymod_scan_yields(imports_ctx, n.kids[0], ns, ts, out)
        return
    if n.kind == "BIN" and n.head == "YieldFrom":
        if len(n.kids) > 0:
            out.append(pymod_guess_iter_ty(imports_ctx, n.kids[0], ns, ts))
            pymod_scan_yields(imports_ctx, n.kids[0], ns, ts, out)
        return
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF" or n.kind == "LAMBDA":
        return
    if n.kind == "FOR":
        tg: list[Node] = grp(n, "target:")
        it: list[Node] = grp(n, "iter:")
        if len(it) > 0:
            pymod_scan_yields(imports_ctx, it[0], ns, ts, out)
        added: bool = False
        if len(tg) > 0 and is_name_expr(tg[0]) and len(it) > 0:
            nm: str = head_args(tg[0].head)
            pymod_yenv_set(ns, ts, nm, pymod_guess_iter_ty(imports_ctx, it[0], ns, ts))
            added = True
        bs: list[Node] = grp(n, "body:")
        j: int = 0
        while j < len(bs):
            pymod_scan_yields(imports_ctx, bs[j], ns, ts, out)
            j += 1
        os: list[Node] = maybe_grp(n, "orelse:")
        j = 0
        while j < len(os):
            pymod_scan_yields(imports_ctx, os[j], ns, ts, out)
            j += 1
        return
    if n.kind == "LABELED" and n.head == "AnnAssign":
        tg2: list[Node] = grp(n, "target:")
        an: list[Node] = grp(n, "annotation:")
        if len(tg2) > 0 and len(an) > 0 and is_name_expr(tg2[0]):
            pymod_yenv_set(ns, ts, head_args(tg2[0].head), pymod_ann_ty(imports_ctx, an[0], imports_ctx.source.name))
    i: int = 0
    while i < len(n.kids):
        pymod_scan_yields(imports_ctx, n.kids[i], ns, ts, out)
        i += 1
    j: int = 0
    while j < len(n.groups):
        k: int = 0
        while k < len(n.groups[j].kids):
            pymod_scan_yields(imports_ctx, n.groups[j].kids[k], ns, ts, out)
            k += 1
        j += 1


def pymod_gen_elem_ty(imports_ctx: PyImportContext, st: Node, mod: str) -> str:
    ns: list[str] = []
    ts: list[str] = []
    i: int = 0
    while i < len(st.args_info):
        a: ArgRec = st.args_info[i]
        pty: str = "unknown"
        if a.ann.kind != "":
            pty = pymod_ann_ty(imports_ctx, a.ann, mod)
        if a.kind == "arg" or a.kind == "posonly" or a.kind == "kwonly":
            pymod_yenv_set(ns, ts, a.name, pty)
        i += 1
    ys: list[str] = []
    body: list[Node] = grp(st, "body:")
    i = 0
    while i < len(body):
        pymod_scan_yields(imports_ctx, body[i], ns, ts, ys)
        i += 1
    acc: str = ""
    i = 0
    while i < len(ys):
        t: str = ys[i]
        if acc == "":
            acc = t
        elif acc != t:
            return "unknown"
        i += 1
    if acc == "":
        return "unknown"
    return acc


def pymod_is_cm_decorated(imports_ctx: PyImportContext, stmts: list[Node], fn: Node) -> int:
    # @contextmanager（来自本模块 from contextlib import contextmanager /
    # import contextlib）：导出的名字是 (*args: unknown) -> _GeneratorContextManager。
    ds: list[Node] = grp_all(fn, "decorator:")
    if len(ds) != 1:
        return 0
    d: Node = ds[0]
    if is_name_expr(d):
        dn: str = head_args(d.head)
        i: int = 0
        while i < len(stmts):
            st: Node = stmts[i]
            if st.kind == "LEAF" and st.head[0:11] == "ImportFrom(":
                raw: str = st.head[11:len(st.head) - 1]
                tgt: str = pymod_canon_name(imports_ctx, imports_ctx.source.path, raw)
                if tgt == "contextlib":
                    j: int = 0
                    while j < len(st.labels):
                        mem: str = st.labels[j]
                        bd: str = mem
                        if j < len(st.imp_names):
                            bd = st.imp_names[j]
                        if bd == dn and mem == "contextmanager":
                            return 1
                        j += 1
            i += 1
        return 0
    if is_attribute_expr(d):
        if d.head[11:len(d.head) - 1] == "contextmanager" and is_name_expr(d.kids[0]):
            if pymodcls_import_mod_of(imports_ctx, stmts, head_args(d.kids[0].head)) == "contextlib":
                return 1
    return 0
