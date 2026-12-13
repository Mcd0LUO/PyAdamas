# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_cimport.py —— R77：标准库 .cpya 的标量与借用缓冲区子集。
# 顺序契约：lower_pymodcls.py → lower_cimport.py → lower_natcls.py。
# 注意：本文件不是独立可编译单元；必须按顺序拼接。
# ── R43-SPLIT-HEADER 结束 ──
# 只读取安装中受支持的绑定；不把用户输入当库名、路径或汇编操作数。
# 类型和符号取自声明 AST，CABI_LINKS 则贯穿本次 build 的整个模块闭包。
CABI_MODULES: list[str] = ["_tempfilec", "_shutilc", "zlib", "cblas"]
CABI_LIBS: list[str] = ["z", "openblas"]
CABI_GLUE: list[str] = ["tempfile_glue.c", "shutil_glue.c", "gzip_glue.c"]
CABI_LINKS: list[str] = []
CABI_ALIASES: list[str] = []
CABI_NAMES: list[str] = []
CABI_SIGS: list[str] = []
CABI_VALUES: list[str] = []


def cabi_kind(n: Node) -> str:
    if n.head == "Name(int)":
        return "i"
    if n.head == "Name(int32)":
        return "d"
    if n.head == "Name(float)":
        return "f"
    if n.head == "Name(str)":
        return "s"
    if n.head == "Constant(None)":
        return "v"
    if n.head == "Name(ptr)":
        return "b"
    if n.head == "Subscript" and len(n.kids) == 2 and n.kids[0].head == "Name(ptr)":
        if n.kids[1].head == "Name(int)":
            return "I"
        if n.kids[1].head == "Name(float)":
            return "F"
    unsup("cimport type " + n.head)
    return ""


def cabi_type(k: str) -> str:
    if k == "i" or k == "d":
        return IR_INT
    if k == "f":
        return IR_FLOAT
    if k == "s":
        return IR_STR
    if k == "v":
        return IR_NONE
    if k == "I":
        return "list[int]"
    if k == "F":
        return "list[float]"
    if k == "b":
        return "bytes"
    unsup("cimport kind " + k)
    return ""


def cabi_literal(n: Node, name: str) -> str:
    if n.kind == "CALL" and len(n.groups) == 2:
        fn: list[Node] = maybe_grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        if len(fn) == 1 and fn[0].head == "Name(" + name + ")" and len(args) == 1:
            value: str = pymod_default_enc(args[0])
            if value[0:1] == "s":
                return value[1:]
    unsup("cimport declaration: expected " + name + "(string)")
    return ""


def cabi_add(key: str, sig: str, value: str) -> None:
    if key in CABI_NAMES:
        unsup("duplicate cimport declaration " + key)
    CABI_NAMES.append(key)
    CABI_SIGS.append(sig)
    CABI_VALUES.append(value)


def cabi_function(alias: str, st: Node) -> None:
    name: str = head_args(st.head)
    sym: str = name
    ret: list[Node] = maybe_grp(st, "returns:")
    body: list[Node] = maybe_grp(st, "body:")
    if len(ret) != 1 or len(body) != 1 or body[0].head != "Pass" or len(st.defaults) != 0:
        unsup("cimport function " + name)
    sig: str = cabi_kind(ret[0])
    if sig == "b" or sig == "I" or sig == "F":
        unsup("cimport pointer return " + name)
    for arg in st.args_info:
        if arg.kind != "arg":
            unsup("cimport parameter " + arg.name)
        k: str = cabi_kind(arg.ann)
        if k == "v":
            unsup("cimport void parameter")
        sig += k
    decorated: int = 0
    for group in st.groups:
        if group.label == "decorator:":
            if decorated == 1 or len(group.kids) != 1:
                unsup("cimport decorators")
            sym = cabi_literal(group.kids[0], "extern")
            decorated = 1
    cabi_add(alias + "." + name, sig, sym)


def cabi_decls(name: str, alias: str, txt: str) -> str:
    links: str = ""
    tree: Node = parse_source(txt)
    if len(tree.kids) == 0:
        unsup("empty cimport declaration " + name)
    i: int = 0
    while i < len(tree.kids):
        st: Node = tree.kids[i]
        if i == 0:
            if st.head != "ExprStmt" or cabi_literal(st.kids[0], "cmodule") != name:
                unsup("cimport module mismatch " + name)
        elif st.head == "ExprStmt":
            link: str = cabi_literal(st.kids[0], "link")
            if link not in CABI_LIBS and link not in CABI_GLUE:
                unsup("cimport link " + link)
            links += "|" + link
            if link not in CABI_LINKS:
                CABI_LINKS.append(link)
        elif st.kind == "FUNCDEF":
            cabi_function(alias, st)
        elif st.head == "AnnAssign":
            tg: Node = grp(st, "target:")[0]
            ty: str = cabi_kind(grp(st, "annotation:")[0])
            vs0: list[Node] = maybe_grp(st, "value:")
            if (ty != "i" and ty != "d") or tg.head[0:5] != "Name(" or len(vs0) != 1:
                unsup("cimport constant " + tg.head)
            enc: str = pymod_default_enc(vs0[0])
            if enc[0:1] != "i":
                unsup("cimport integer constant " + tg.head)
            cabi_add(alias + "." + head_args(tg.head), "#", enc[1:])
        else:
            unsup("cimport declaration " + st.head)
        i += 1
    return links


def cabi_load(name: str, alias: str, srcpath: str) -> str:
    sd: str = PY_CLI_STDLIB[0]
    if sd == "" or name not in CABI_MODULES or alias in CABI_ALIASES:
        unsup("cimport " + name)
    path: str = sd + "/" + name + ".cpya"
    local: str = pymod_dirname(srcpath)
    if local == "":
        local = "."
    if pymod_is_file(path) == 0:
        unsup("missing cimport declaration " + path)
    txt: str = read_source(path)
    CABI_ALIASES.append(alias)
    override: str = local + "/" + name + ".cpya"
    if local == sd or pymod_is_file(override) == 0 or read_source(override) == txt:
        cabi_decls(name, alias, txt)
        return txt
    # 允许项目自带标准接口的子集。只暴露本地声明的成员；符号、ABI 和链接项必须吻合。
    if name != "cblas":
        unsup("cimport local glue override " + name)
    start: int = len(CABI_NAMES)
    links: str = cabi_decls(name, "@" + alias, txt)
    mid: int = len(CABI_NAMES)
    local_txt: str = read_source(override)
    if cabi_decls(name, alias, local_txt) != links:
        unsup("cimport local link mismatch " + name)
    i: int = mid
    while i < len(CABI_NAMES):
        j: int = start
        while j < mid and CABI_NAMES[j] != "@" + CABI_NAMES[i]:
            j += 1
        if j == mid or CABI_SIGS[j] != CABI_SIGS[i] or CABI_VALUES[j] != CABI_VALUES[i]:
            unsup("cimport local ABI mismatch " + CABI_NAMES[i])
        i += 1
    return txt + chr(31) + local_txt


def cabi_scan(body: list[Node], srcpath: str) -> str:
    # 别名和签名仅属当前编译单元。返回声明内容，用于模块对象的缓存键。
    while len(CABI_NAMES) > 0:
        CABI_NAMES.pop()
        CABI_SIGS.pop()
        CABI_VALUES.pop()
    while len(CABI_ALIASES) > 0:
        CABI_ALIASES.pop()
    inputs: str = ""
    for st in body:
        if st.kind == "LEAF" and st.head[0:8] == "CImport ":
            parts: list[str] = st.head.split(" ")
            i: int = 1
            while i < len(parts):
                name: str = parts[i]
                alias: str = name
                i += 1
                if i + 1 < len(parts) and parts[i] == "as":
                    alias = parts[i + 1]
                    i += 2
                inputs += chr(31) + cabi_load(name, alias, srcpath)
    return inputs


def cabi_member(n: Node, env: Env, call: int) -> int:
    if len(CABI_ALIASES) == 0 or len(n.kids) != 1 or n.kids[0].head[0:5] != "Name(":
        return -1
    alias: str = head_args(n.kids[0].head)
    if alias not in CABI_ALIASES:
        return -1
    if env.find(alias) >= 0:
        unsup("shadowed cimport alias " + alias)
    key: str = alias + "." + n.head[11:len(n.head) - 1]
    i: int = 0
    while i < len(CABI_NAMES):
        if CABI_NAMES[i] == key:
            is_const: int = 1 if CABI_SIGS[i] == "#" else 0
            if is_const == call:
                unsup("cimport member kind " + key)
            return i
        i += 1
    unsup("cimport member " + key)
    return -1


def cabi_call(m: IrMod, f: IrFn, env: Env, n: Node, row: int) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    sig: str = CABI_SIGS[row]
    for group in n.groups:
        if group.label != "args:" and group.label != "func:":
            unsup("cimport keyword " + CABI_NAMES[row])
    if len(args) + 1 != len(sig):
        unsup("cimport arity " + CABI_NAMES[row])
    vals: list[int] = []
    abi: str = sig[0]
    i: int = 0
    while i < len(args):
        k: str = sig[i + 1]
        want: str = cabi_type(k)
        v: int = gen_expr(m, f, env, args[i])
        got: str = fn_vty(f, v)
        if want == IR_FLOAT and got == IR_INT:
            v = coerce(m, f, v, got, want)
        elif got != want:
            unsup("cimport " + CABI_NAMES[row] + " argument " + str(i + 1) + ": expected " + want + ", got " + got)
        vals.append(v)
        abi += "l" if k == "I" or k == "F" else k
        i += 1
    # ABI 编入操作数，优化/重解析后仍能识别指针编组；不依赖当前模块的全局表。
    text: str = "call.extern " + abi + "_" + CABI_VALUES[row] + "(" + rt_args(vals) + ")"
    if sig[0] == "v":
        fn_emit(m, f, "call.extern", "_ = " + text)
        return e_const_none(m, f)
    result: int = fn_def(m, f, cabi_type(sig[0]), text)
    if sig[0] == "s":
        rc_temp_push_borrowed(m, f, result)
    return result
