# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_ir_a.py —— R74 从 lower_ir.py 尾段切出（原 lower_ir.py 行 814-1205：
# 注解解码表/ann_* 助手 + container_elem_ty/sup_ty 类型面；<=1200 行硬限，纯文本切片）。
# 顺序契约：lower_base.py → lower_ir.py → lower_ir_a.py → lower_import.py（各 harness
# 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── R46 b02ann：注解解析面扩展（stage0 `ir -O0` 类型文本口径，R46 实测）──────
# 只做「形状解码 + 名字解析」；类型是否被下游建模仍由 sup_ty/各类白名单决定：
# 解码结果进 sup_ty 后不支持的仍然 fail-closed（不静默、不猜类型）。
#   object / Any                          -> unknown
#   裸 list / dict / tuple / set          -> list[unknown] / dict[unknown, unknown]
#                                           / tuple[unknown, ...] / set[unknown]
#   typing 别名 List/Dict/Tuple/Set       -> 同裸内建名（下标形态同内建）
#   Optional[T] / Union[A, B] / X | Y     -> "T | None" / "A | B"（stage0 空格口径）
#   Callable[[..], R]                     -> func(..) -> R；Callable[..., R] -> unknown
#   Generator[Y, S, R] / Generator[Y]     -> generator[Y]（只取产出类型）
#   Iterator/Iterable/Sequence[..]        -> unknown（stage0 实测）
#   前向引用 "P" / "Q | float"             -> 解析字符串内文本（名字/联合）
#   定宽 u8/i8/u16/i16/u32/i32 -> 同名；i64 -> int；bytearray -> bytes
#   导入类型名（deque/Path/datetime/StringIO/Pattern/Match/Lock/Queue）与
#   模块限定（re.Pattern / io.BytesIO / threading.Lock ...）-> 类型文本。
ANN_BARE_TYS: list[str] = [
    "object|unknown", "Any|unknown", "unknown|unknown", "complex|complex",
    "range|range[int]", "bytearray|bytes", "i64|int",
    "bytes|bytes", "u64|u64", "big|big",
    "u8|u8", "i8|i8", "u16|u16", "i16|i16", "u32|u32", "i32|i32",
    "list|list[unknown]", "dict|dict[unknown, unknown]",
    "tuple|tuple[unknown, ...]", "set|set[unknown]",
    "List|list[unknown]", "Dict|dict[unknown, unknown]",
    "Tuple|tuple[unknown, ...]", "Set|set[unknown]",
    "Iterator|unknown", "Iterable|unknown", "Sequence|unknown",
    "memoryview|unknown", "type|unknown",
    # R74 模块链：file 是 stage0 的内建类型（stdlib/csv/configparser/tempfile
    # 的 `f: file` 参数/字段注解）；IR 类型文本 = "file"，值面/堆口径见
    # is_heap/lower_io。此前注解未建模 → 模块源码第一行就 fail-closed。
    "file|file",
]
ANN_ALIAS_BASE: list[str] = [
    "List|list", "Dict|dict", "Tuple|tuple", "Set|set", "FrozenSet|set",
]
ANN_GEN_ELT: list[str] = ["Generator|generator", "AsyncGenerator|generator"]
ANN_IMP_TYS: list[str] = [
    "deque|collections.deque", "Path|pathlib.Path", "datetime|datetime",
    "StringIO|unknown", "BytesIO|BytesIO", "Pattern|re.Pattern",
    "Match|re.Match", "Lock|Lock", "Queue|Queue",
]
ANN_ATTR_TYS: list[str] = [
    "re.Pattern|re.Pattern", "re.Match|re.Match", "io.StringIO|unknown",
    "io.BytesIO|BytesIO", "threading.Lock|Lock", "queue.Queue|Queue",
    "asyncio.Lock|Lock", "collections.deque|collections.deque",
]


def ann_tbl_find(tbl: list[str], key: str) -> str:
    i: int = 0
    while i < len(tbl):
        row: str = tbl[i]
        p: int = row.find("|")
        if p >= 0 and row[:p] == key:
            return row[p + 1:]
        i += 1
    return ""


def ann_split_bar(text: str) -> list[str]:
    # 顶层 `|` 分段（尊重 [] () {} 嵌套）：联合/前向引用文本用。
    out: list[str] = []
    cur: str = ""
    depth: int = 0
    i: int = 0
    while i < len(text):
        c: str = text[i]
        if c == "[" or c == "(" or c == "{":
            depth += 1
        elif c == "]" or c == ")" or c == "}":
            depth -= 1
        if c == "|" and depth == 0:
            out.append(strip_sp_l(cur))
            cur = ""
        else:
            cur += c
        i += 1
    out.append(strip_sp_l(cur))
    return out


def ann_name_ty(nm: str) -> str:
    # 注解名字 -> stage0 类型文本；"" = 未建模（调用方 fail-closed）。
    if nm == "int":
        return IR_INT
    if nm == "bool":
        return IR_BOOL
    if nm == "str":
        return IR_STR
    if nm == "float":
        return IR_FLOAT
    if nm == "None":
        return IR_NONE
    if ty_is_cls(nm) == 1:
        return nm
    t: str = ann_tbl_find(ANN_BARE_TYS, nm)
    if t != "":
        return t
    # R49：from-import 的纯 Python 模块类（from io import StringIO 后的注解）。
    # 函数/常量绑定名不是合法类型，保持 ""（调用方 fail-closed）。
    rfr: int = pymod_from_row(nm)
    if rfr >= 0:
        if PY_FROM_KIND[rfr] == 3:
            return nm
        return ""
    return ann_tbl_find(ANN_IMP_TYS, nm)


def ann_text_ty(txt: str) -> str:
    # 前向引用字符串注解内文本：名字 / 顶层 | 联合（stage0 实测 "Q | float"）。
    # R69 B02：联合成员按 stage0 join 口径折叠（int|float→float 等数值塔）。
    return ann_text_join(txt)


def ann_attr_ty(n: Node) -> str:
    # 模块限定注解（re.Pattern 等）：模块别名经 R45 网关 alias 表解析。
    if n.kind != "BIN" or n.head[0:11] != "Attribute(." or len(n.kids) != 1:
        unsup("annotation " + n.head)
    mod: str = mod_node_module(n.kids[0])
    # R49：纯 Python 模块类注解（io.StringIO / configparser.SectionProxy）优先于
    # R48 前的保守占位表（ANN_ATTR_TYS 里 io.StringIO 仍是 unknown）。
    modp: str = pymod_node_module(n.kids[0])
    if modp != "":
        nmp: str = n.head[11:len(n.head) - 1]
        if pymodcls_of_attr(modp, nmp) >= 0:
            return nmp
    if mod != "":
        nm: str = n.head[11:len(n.head) - 1]
        at1: str = ann_async_attr_ty(mod, nm)
        if at1 != "":
            return at1
        t: str = ann_tbl_find(ANN_ATTR_TYS, mod + "." + nm)
        if t != "":
            return t
    unsup("annotation " + n.head)
    return ""


def ann_tuple_ty(arg: Node) -> str:
    parts: list[Node] = []
    if arg.kind == "SEQ" and arg.head == "Tuple":
        parts = arg.kids
    else:
        parts.append(arg)
    # tuple[int, ...]（变长 tuple）：stage0 文本 tuple[int, ...]。
    if len(parts) == 2 and parts[1].kind == "LEAF" and parts[1].head == "Constant(Ellipsis)":
        return "tuple[" + ann_ty(parts[0]) + ", ...]"
    txt: str = "tuple["
    i: int = 0
    while i < len(parts):
        if i > 0:
            txt += ", "
        txt += ann_ty(parts[i])
        i += 1
    return txt + "]"


def ann_sub_ty(n: Node) -> str:
    if len(n.kids) != 2:
        unsup("annotation Subscript")
    base: Node = n.kids[0]
    arg: Node = n.kids[1]
    asub: str = ann_async_sub_ty(base, arg)
    if asub != "":
        return asub
    if base.kind != "LEAF" or base.head[0:5] != "Name(":
        unsup("annotation " + base.head)
    bn: str = head_args(base.head)
    if bn == "Optional":
        return ann_ty(arg) + " | None"
    if bn == "Union":
        outer: list[Node] = []
        if arg.kind == "SEQ" and arg.head == "Tuple":
            outer = arg.kids
        else:
            outer.append(arg)
        # R69 B02：成员按 stage0 join 口径折叠。
        return ann_union_list_join(outer)
    if bn == "Callable":
        if arg.kind != "SEQ" or arg.head != "Tuple" or len(arg.kids) != 2:
            unsup("annotation Callable shape")
        pk: Node = arg.kids[0]
        if pk.kind != "SEQ" or pk.head != "List":
            return "unknown"  # Callable[..., R]（stage0 实测 unknown）
        ps: list[str] = []
        i3: int = 0
        while i3 < len(pk.kids):
            ps.append(ann_ty(pk.kids[i3]))
            i3 += 1
        return ty_func(ps, ann_ty(arg.kids[1]))
    gen: str = ann_tbl_find(ANN_GEN_ELT, bn)
    if gen != "":
        if arg.kind == "SEQ" and arg.head == "Tuple" and len(arg.kids) > 0:
            return gen + "[" + ann_ty(arg.kids[0]) + "]"
        return gen + "[" + ann_ty(arg) + "]"
    canon: str = bn
    al: str = ann_tbl_find(ANN_ALIAS_BASE, bn)
    if al != "":
        canon = al
    if canon == "list":
        return "list[" + ann_ty(arg) + "]"
    if canon == "set":
        return "set[" + ann_ty(arg) + "]"
    if canon == "dict":
        if arg.kind != "SEQ" or arg.head != "Tuple" or len(arg.kids) != 2:
            unsup("dict annotation shape")
        return "dict[" + ann_ty(arg.kids[0]) + ", " + ann_ty(arg.kids[1]) + "]"
    if canon == "tuple":
        return ann_tuple_ty(arg)
    if bn == "Future":
        return "unknown"
    if ann_sub_extra(bn) != "":
        return ann_sub_extra(bn)
    unsup("annotation " + bn + "[...]")
    return ""


def ann_ty(n: Node) -> str:
    if n.kind == "LEAF":
        h: str = n.head
        if h[0:5] == "Name(":
            t: str = ann_name_ty(head_args(h))
            if t == "":
                unsup("annotation " + h)
            return t
        if h == "Constant(None)":
            return IR_NONE
        if h[0:9] == "Constant(":
            # 前向引用字符串注解（PEP 563 风格）：解析字符串内文本。
            inner: str = h[9:len(h) - 1]
            t2: str = ann_text_ty(decode_str_inner(inner[1:len(inner) - 1]))
            if t2 == "":
                unsup("annotation " + h)
            return t2
        unsup("annotation " + h)
    if n.kind == "BIN":
        h2: str = n.head
        if h2 == "Subscript":
            return ann_sub_ty(n)
        if h2 == "BinOp(|)":
            return ann_union_join(ann_ty(n.kids[0]), ann_ty(n.kids[1]))
        if h2[0:11] == "Attribute(.":
            return ann_attr_ty(n)
        unsup("annotation " + h2)
    unsup("annotation")
    return ""


def container_elem_ty(ty: str) -> str:
    # list[T] 的元素类型；非列表容器返回空串（调用方 fail-closed）。
    if ty == "list[int]":
        return IR_INT
    if ty == "list[bool]":
        return IR_BOOL
    if ty == "list[str]":
        return IR_STR
    if ty == "list[float]":
        return IR_FLOAT
    # R63 B02：list[定宽整数]（i8..u64）的元素面（append/insert/sort/下标读）。
    if ty_is_list_ty(ty) == 1 and is_fixed_wide_ty(list_inner_ty(ty)) == 1:
        return list_inner_ty(ty)
    # R37：list[类] / list[dict[...]] / list[list[...]]（前端节点表）。
    if ty_is_list_ty(ty) == 1 and len(ty) > 6:
        inner: str = list_inner_ty(ty)
        # R59 T-COV cov-unk：函数值是堆对象，可以作为 list 元素类型。
        if inner[0:5] == "func(" or inner == "vthread" or inner[0:5] == "chan[":
            return inner
        if ty_is_cls(inner) == 1 or ty_is_list_ty(inner) == 1 or ty_is_dict_ty(inner) == 1 or ty_is_tuple_ty(inner) == 1 or inner == "bytes":
            return inner
        # R52 cover1：list[模块类]（TarInfo 等）的元素面（类 __iter__ 返回
        # list[模块类] 的续接路径需要）。
        if pymodcls_is_ty(inner) == 1:
            return inner
    return ""


def sup_ty(t: str) -> int:
    # R35：类成员（字段/方法签名）允许的类型集合（与顶层函数口径一致）。
    if t == "vthread" or t[0:5] == "chan[":
        return 1
    if t == IR_INT or t == IR_BOOL or t == IR_STR or t == IR_NONE or t == IR_FLOAT:
        return 1
    # R69 B02：显式联合类型签名面（stage0 Unknown+成员表；值面走 unknown 域）。
    if sup_ty_union_ok(t) == 1:
        return 1
    if t == "bytes" or t == "u64" or t == "big":
        return 1
    # R74 模块链：file 是 RC 堆对象（stage0 TyKind::File），签名/字段面可声明，
    # 值面（read/write/close/迭代）由 lower_call/lower_io 的 file 分支建模。
    if t == IR_FILE:
        return 1
    # R63 B02：定宽整数（i8..u32/u64）是标量类型（stage0 is_int_kind）。
    if is_fixed_wide_ty(t) == 1:
        return 1
    # R46 b02ann：complex 是 RC 堆类型（stage0 is_heap 口径），值面操作未建模，
    # 但「只声明/传递」的签名可逐字节；用到值面时由 expr_type 分支 fail-closed。
    if t == "complex":
        return 1
    # R63 B02：函数值类型 func(P...) -> R（Callable 注解解码的结果；槽/全局/
    # 字段都是 8 字节堆指针，间接调用路径已建模）。
    if t[0:5] == "func(":
        return 1
    # R73：生成器/异步生成器/协程签名类型（RC 堆签名面，见 sig_heap_ok）。
    if sig_heap_ok(t) == 1:
        return 1
    if ty_is_list_ty(t) == 1:
        li: str = list_inner_ty(t)
        if sup_ty(li) == 1 or li == "unknown":
            return 1
        return 0
    if ty_is_tuple_ty(t) == 1:
        es: list[str] = tuple_elem_tys(t)
        # R46 b02ann：tuple[T, ...] 变长形态（stage0 文本）解码可识别；值面
        # 迭代/下标仍按固定元组处理，用到时由 expr_type fail-closed。
        if len(es) == 2 and es[1] == "...":
            if sup_ty(es[0]) == 1 or es[0] == "unknown":
                return 1
            return 0
        i: int = 0
        while i < len(es):
            if sup_ty(es[i]) == 0:
                return 0
            i += 1
        return 1
    if ty_is_dict_ty(t) == 1:
        ps: list[str] = ty_split_top(t[5:len(t) - 1])
        # R46 b02ann：键放宽到 str/int/bool（stage0 实测 dict[int, int] 合法），
        # 值按递归 sup_ty（容器值、float/big/bytes 等）；unknown 仍 fail-closed。
        if len(ps) == 2 and sup_ty(ps[1]) == 1:
            # R63 B02：定宽整数键合法（stage0 dict[i8, str] 口径）。
            # R69 B02：float 键合法（stage0 dict[float, T]；运行期 key_kind=2）。
            if (ps[0] == IR_STR or ps[0] == IR_INT or ps[0] == IR_BOOL or
                    ps[0] == IR_FLOAT or is_fixed_wide_ty(ps[0]) == 1):
                return 1
        if len(ps) == 2 and (ps[0] == "unknown" or ps[0] == IR_STR or ps[0] == IR_INT or
                           ps[0] == IR_BOOL or ps[0] == IR_FLOAT or is_fixed_wide_ty(ps[0]) == 1):
            if ps[1] == "unknown" or sup_ty(ps[1]) == 1:
                return 1
        return 0
    if ty_is_set_ty(t) == 1:
        si: str = set_elem_ty(t)
        if sup_ty(si) == 1 or si == "unknown":
            return 1
        return 0
    # R63 B02：Optional[T]（stage0 TyKind::Optional，文本 "T | None"）——
    # 机器字表示与内层 T 相同（None 是同形哨兵）；只声明/传递的签名可逐字节，
    # 值面由 coerce/is_heap/expr_type 的 Optional 分支处理，未建模用法仍 fail-closed。
    oi: str = ty_opt_inner(t)
    if oi != "" and oi.find(" | ") < 0:
        if sup_ty(oi) == 1:
            return 1
        return 0
    # R67 B02：签名类型面扩展（unknown/range，口径见 lower_base_a.sup_ty_extra）。
    if ty_is_cls(t) == 1 or sup_ty_extra(t) == 1:
        return 1
    # R49：纯 Python 模块类（io.StringIO / configparser.SectionProxy / 模块异常类）
    # 是合法注解类型文本（stage0 类型名 = 类名）。
    if pymodcls_is_ty(t) == 1:
        return 1
    # R57 T-COV B04：原生模块类注解（datetime/pathlib.Path/re.Pattern/...）。
    if natcls_is_ty(t) == 1:
        return 1
    return 0


def decode_str_inner(inner: str) -> str:
    # parser 的 quote_str 只转义 \" \\ \n \t，其余字符原样保留。
    out: str = ""
    i: int = 0
    while i < len(inner):
        c: str = inner[i]
        if c == chr(92) and i + 1 < len(inner):
            nx: str = inner[i + 1]
            if nx == chr(92):
                out += chr(92)
            elif nx == chr(34):
                out += chr(34)
            elif nx == "n":
                out += chr(10)
            elif nx == "t":
                out += chr(9)
            else:
                unsup("unsupported escape in string literal")
            i += 2
        else:
            out += c
            i += 1
    return out



def lower_owned_pool_fill(m: IrMod) -> None:
    # R63 M4 RA：每函数基础槽的 slot_owned（stage0 backend 帧记录 owned 清单的
    # 直接输入；IR dump 不含）。口径 = IRFunction::new_slot 的「堆即 owned」默认，
    # 再按 finalize_param_borrows（只读堆形参）与 borrow.cpp（借用槽）置 0；
