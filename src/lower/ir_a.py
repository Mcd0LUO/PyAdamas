# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_ir_a.py ——从 lower_ir.py 尾段切出（原 lower_ir.py 行 814-1205：
# 注解解码表/ann_* 助手 + container_elem_ty/sup_ty 类型面；<=1200 行硬限，纯文本切片）。
# 顺序契约：lower_base.py → lower_ir.py → lower_ir_a.py → lower_import.py（各 harness
# 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── b02ann：注解解析面扩展（stage0 `ir -O0` 类型文本口径，实测）──────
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
    "range|range[int]", "bytearray|bytes", "i64|int", "long|int", "buffer|buffer[float]",
    "char|i8", "short|i16", "uchar|u8", "ushort|u16", "uint|u32", "ulong|u64",
    "bytes|bytes", "u64|u64", "big|big",
    "ptr|ptr", "float32|float",
    "u8|u8", "i8|i8", "u16|u16", "i16|i16", "u32|u32", "i32|i32",
    "list|list[unknown]", "dict|dict[unknown, unknown]",
    "tuple|tuple[unknown, ...]", "set|set[unknown]",
    "List|list[unknown]", "Dict|dict[unknown, unknown]",
    "Tuple|tuple[unknown, ...]", "Set|set[unknown]",
    "Iterator|unknown", "Iterable|unknown", "Sequence|unknown",
    "memoryview|unknown", "type|unknown",
    # 模块链：file 是 stage0 的内建类型（stdlib/csv/configparser/tempfile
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
    "timedelta|timedelta", "struct_time|time.struct_time",
    "stat_result|os.stat_result", "uname_result|posix.uname_result",
    "sys_flags|sys.flags", "float_info|sys.float_info",
    "Random|random.Random", "Popen|subprocess.Popen",
    "CompletedProcess|subprocess.CompletedProcess",
    "StringIO|unknown", "BytesIO|BytesIO", "Pattern|re.Pattern",
    "Match|re.Match", "Lock|Lock", "Queue|Queue",
]
ANN_ATTR_TYS: list[str] = [
    "re.Pattern|re.Pattern", "re.Match|re.Match", "io.StringIO|unknown",
    "io.BytesIO|BytesIO", "threading.Lock|Lock", "queue.Queue|Queue",
    "asyncio.Lock|Lock", "collections.deque|collections.deque",
    "subprocess.CompletedProcess|subprocess.CompletedProcess",
    "subprocess.Popen|subprocess.Popen", "random.Random|random.Random",
    "time.struct_time|time.struct_time", "os.stat_result|os.stat_result",
    "posix.uname_result|posix.uname_result", "sys.flags|sys.flags",
    "sys.float_info|sys.float_info",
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
        if c in ("[", "(", "{"):
            depth += 1
        elif c in ("]", ")", "}"):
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
    if ty_is_cls(nm):
        return nm
    # 值类型 struct 名（含 .cpya 登记的标量 struct）。
    if struct_find(nm) >= 0:
        return nm
    t: str = ann_tbl_find(ANN_BARE_TYS, nm)
    if t != "":
        return t
    # from-import 的纯 Python 模块类（from io import StringIO 后的注解）。
    # 函数/常量绑定名不是合法类型，保持 ""（调用方 fail-closed）。
    rfr: int = pymod_from_row(nm)
    if rfr >= 0:
        if PY_FROM_KIND[rfr] == 3:
            if PY_FROM_MOD[rfr] == "collections.abc":
                return "unknown"
            return PY_FROM_MEM[rfr]
        return ""
    # 纯 Python 模块类的类名注解（from decimal import Decimal 后的
    # `d: Decimal`）。函数体内的 from-import 绑定不进 PY_FROM_KIND（那是
    # 模块级登记），但类名本身在已加载模块的类表里 —— 按类名解析（stage0
    # typecheck parse_annotation_impl 的 Name 分支同口径：按类名查）。
    if pymodcls_by_ty(nm) >= 0:
        return nm
    return ann_tbl_find(ANN_IMP_TYS, nm)


def ann_text_ty(txt: str) -> str:
    # 前向引用字符串注解内文本：名字 / 顶层 | 联合（stage0 实测 "Q | float"）。
    # B02：联合成员按 stage0 join 口径折叠（int|float→float 等数值塔）。
    return ann_text_join(txt)


def ann_attr_ty(n: Node) -> str:
    # 模块限定注解（re.Pattern 等）：模块别名经网关 alias 表解析。
    if not is_attribute_expr(n) or len(n.kids) != 1:
        unsup("annotation " + n.head)
    mod: str = mod_node_module(n.kids[0])
    # 纯 Python 模块类注解（io.StringIO / configparser.SectionProxy）优先于
    # 前的保守占位表（ANN_ATTR_TYS 里 io.StringIO 仍是 unknown）。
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
    if not is_name_expr(base):
        unsup("annotation " + base.head)
    bn: str = head_args(base.head)
    if bn == "ptr":
        if arg.kind == "LEAF" and arg.head == "Name(float32)":
            return "ptr[f32]"
        return "ptr[" + ann_ty(arg) + "]"
    if bn == "Chan":
        return "chan[" + ann_ty(arg) + "]"
    if bn == "Optional":
        return ann_ty(arg) + " | None"
    if bn == "Union":
        outer: list[Node] = []
        if arg.kind == "SEQ" and arg.head == "Tuple":
            outer = arg.kids
        else:
            outer.append(arg)
        # B02：成员按 stage0 join 口径折叠。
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
    # 缺注解 = 节点为空（parser 的 ArgRec.ann 默认 Node()）。这不是
    # 「未建模注解」，而是**没有注解**：按 stage0 口径返回 ""（调用方
    # fail-closed / 推断期回填）。此前空节点落到末尾的 unsup("annotation")，
    # 使任何带未注解形参的函数在 precompute 期就整体被拒。
    if n.kind == "":
        return ""
    if n.kind == "LEAF":
        h: str = n.head
        if h.startswith("Name("):
            t: str = ann_name_ty(head_args(h))
            if t == "":
                unsup("annotation " + h)
            return t
        if h == "Constant(None)":
            return IR_NONE
        if h.startswith("Constant("):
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
        if h2.startswith("Attribute(."):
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
    # B02：list[定宽整数]（i8..u64）的元素面（append/insert/sort/下标读）。
    if ty_is_list_ty(ty) == 1 and is_fixed_wide_ty(list_inner_ty(ty)):
        return list_inner_ty(ty)
    # list[类] / list[dict[...]] / list[list[...]]（前端节点表）。
    if ty_is_list_ty(ty) == 1 and len(ty) > 6:
        inner: str = list_inner_ty(ty)
        if inner in ("tstring.interpolation", "tstring.template"):
            return inner
        # T-COV cov-unk：函数值是堆对象，可以作为 list 元素类型。
        if generator_elem_ty(inner) != "" or inner.startswith("asyncgen[") or inner.startswith("coroutine["):
            return inner
        if inner.startswith("func(") or inner == "vthread" or inner.startswith("chan["):
            return inner
        if ty_is_cls(inner) or ty_is_list_ty(inner) == 1 or ty_is_dict_ty(inner) or ty_is_tuple_ty(inner) == 1 or inner == "bytes":
            return inner
        # cover1：list[模块类]（TarInfo 等）的元素面（类 __iter__ 返回
        # list[模块类] 的续接路径需要）。
        if pymodcls_is_ty(inner):
            return inner
    return ""


def sup_ty(t: str) -> int:
    # 类成员（字段/方法签名）允许的类型集合（与顶层函数口径一致）。
    if t == "vthread" or t.startswith("chan["):
        return 1
    if natcls_is_ty(t) or t == IR_STRUCT_TIME or t == IR_STAT_RESULT or t == "posix.uname_result" or t == "sys.flags" or t == "sys.float_info":
        return 1
    if t == IR_INT or t == IR_BOOL or t == IR_STR or t == IR_NONE or t == IR_FLOAT:
        return 1
    # B02：显式联合类型签名面（stage0 Unknown+成员表；值面走 unknown 域）。
    if sup_ty_union_ok(t):
        return 1
    if t.startswith("buffer[") or t == "bytes" or t == "u64" or t == "big":
        return 1
    # scalar/ptr：C 指针签名类型（ptr / ptr[T]；T 可为标量或 struct）。
    if t == "ptr":
        return 1
    if t.startswith("ptr[") and t[len(t) - 1:len(t)] == "]":
        return sup_ty(t[4:len(t) - 1])
    # 模块链：file 是 RC 堆对象（stage0 TyKind::File），签名/字段面可声明，
    # 值面（read/write/close/迭代）由 lower_call/lower_io 的 file 分支建模。
    if t == IR_FILE:
        return 1
    # B02：定宽整数（i8..u32/u64）是标量类型（stage0 is_int_kind）。
    if is_fixed_wide_ty(t):
        return 1
    # b02ann：complex 是 RC 堆类型（stage0 is_heap 口径），值面操作未建模，
    # 但「只声明/传递」的签名可逐字节；用到值面时由 expr_type 分支 fail-closed。
    if t == "complex":
        return 1
    # B02：函数值类型 func(P...) -> R（Callable 注解解码的结果；槽/全局/
    # 字段都是 8 字节堆指针，间接调用路径已建模）。
    if t.startswith("func("):
        return 1
    # 生成器/异步生成器/协程签名类型（RC 堆签名面，见 sig_heap_ok）。
    if sig_heap_ok(t):
        return 1
    if ty_is_list_ty(t) == 1:
        li: str = list_inner_ty(t)
        if sup_ty(li) == 1 or li == "unknown":
            return 1
        return 0
    if ty_is_tuple_ty(t) == 1:
        es: list[str] = tuple_elem_tys(t)
        # b02ann：tuple[T, ...] 变长形态（stage0 文本）解码可识别；值面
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
    if ty_is_dict_ty(t):
        ps: list[str] = ty_split_top(t[5:len(t) - 1])
        # b02ann：键放宽到 str/int/bool（stage0 实测 dict[int, int] 合法），
        # 值按递归 sup_ty（容器值、float/big/bytes 等）；unknown 仍 fail-closed。
        if len(ps) == 2 and sup_ty(ps[1]) == 1:
            # B02：定宽整数键合法（stage0 dict[i8, str] 口径）。
            # B02：float 键合法（stage0 dict[float, T]；运行期 key_kind=2）。
            if (ps[0] == IR_STR or ps[0] == IR_INT or ps[0] == IR_BOOL or
                    ps[0] == IR_FLOAT or is_fixed_wide_ty(ps[0])):
                return 1
        if len(ps) == 2 and (ps[0] == "unknown" or ps[0] == IR_STR or ps[0] == IR_INT or
                           ps[0] == IR_BOOL or ps[0] == IR_FLOAT or is_fixed_wide_ty(ps[0])):
            if ps[1] == "unknown" or sup_ty(ps[1]) == 1:
                return 1
        # 类实例作 dict 键（stage0：任意可哈希类的实例都能当键；
        # 运行期 key_kind=3 = 按指针哈希/比较）。键类型面放宽到用户类与
        # 纯 Python 模块类（decimal.Decimal 等）。
        if len(ps) == 2 and (ty_is_cls(ps[0]) or pymodcls_is_ty(ps[0])):
            if ps[1] == "unknown" or sup_ty(ps[1]) == 1:
                return 1
        return 0
    if ty_is_set_ty(t):
        si: str = set_elem_ty(t)
        if sup_ty(si) == 1 or si == "unknown":
            return 1
        return 0
    # B02：Optional[T]（stage0 TyKind::Optional，文本 "T | None"）——
    # 机器字表示与内层 T 相同（None 是同形哨兵）；只声明/传递的签名可逐字节，
    # 值面由 coerce/is_heap/expr_type 的 Optional 分支处理，未建模用法仍 fail-closed。
    oi: str = ty_opt_inner(t)
    if oi != "" and oi.find(" | ") < 0:
        if sup_ty(oi) == 1:
            return 1
        return 0
    # 值类型 struct（含 .cpya 标量 struct）是合法签名类型。
    if struct_find(t) >= 0:
        return 1
    # B02：签名类型面扩展（unknown/range，口径见 lower_base_a.sup_ty_extra）。
    if ty_is_cls(t) or sup_ty_extra(t):
        return 1
    # 纯 Python 模块类（io.StringIO / configparser.SectionProxy / 模块异常类）
    # 是合法注解类型文本（stage0 类型名 = 类名）。
    if pymodcls_is_ty(t):
        return 1
    # T-COV B04：原生模块类注解（datetime/pathlib.Path/re.Pattern/...）。
    if natcls_is_ty(t):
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



def lower_owned_facts(m: IrMod) -> None:
    # M4 RA：每函数基础槽的 slot_owned（stage0 backend 帧记录 owned 清单的
    # 直接输入；IR dump 不含）。口径 = IRFunction::new_slot 的「堆即 owned」默认，
    # 再按 finalize_param_borrows（只读堆形参）与 borrow.cpp（借用槽）置 0；
    # unknown 槽沿用 lowering 记账的 store 标记（stage0 同口径）。必须在 borrow 遍
    # 之后调用（owner=false 的覆盖来自那一遍）。asm 侧按 f.idx 取用，内联追加的
    # 槽超出池长时回退文本启发式（见 asm_o2.o2_frame_owned_overrides）。
    i: int = 0
    while i < len(m.funcs):
        owned: list[int] = m.facts.frames[i].owned
        of: IrFn = m.funcs[i]
        s: int = 0
        while s < len(of.slot_ty):
            own: int = 0
            if is_heap(of.slot_ty[s]) == 1:
                own = 1
            if s < len(of.slot_owned) and of.slot_owned[s] == 1:
                own = 1
            k: int = 0
            while k < len(of.borrow_slots):
                if of.borrow_slots[k] == s:
                    own = 0
                k += 1
            k = 0
            while k < len(of.params):
                if of.params[k] == s and not param_slot_stored(of, s):
                    own = 0
                k += 1
            k = 0
            while k < len(of.owned_false):
                if of.owned_false[k] == s:
                    own = 0
                k += 1
            owned.append(own)
            s += 1
        i += 1

def decode_bytes_inner(inner: str) -> str:
    # bytes 字面量的 AST 内容：ASCII 原样；字节值 128..255 被 parser 编码成
    # chr(57344+o)（quote_bytes）。IR string 表存原始字节，但 pa 的 str 是
    # UTF-8 —— 高位字节无法无损表示，先 fail-closed（前端 bytes 字面量全 ASCII）。
    out: str = ""
    i: int = 0
    while i < len(inner):
        c: str = inner[i]
        o: int = ord(c)
        if o >= 128:
            unsup("non-ascii bytes literal")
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
                unsup("unsupported escape in bytes literal")
            i += 2
        else:
            out += c
            i += 1
    return out


# ──值类型 struct 表（native struct：字段布局 + sizeof + 构造/字段访问）──
# records：C struct/union/定长数组按真实位宽/对齐/符号布局。字段种类
# （ST_F_KINDS）编码：标量 C 码 i/d/u/x/X/h/H/W/f/F/B/b（b=指针）；
# T<name> = 内联嵌套 struct（按值存放）；A<count>_<elemkind> = 定长数组
# （elemkind 可为标量码或 T<name>）。union/@packed 由 ST_UNION/ST_PACKED 记录。
STRUCTS: list[str] = []
ST_SIZE: list[int] = []
ST_ALIGN: list[int] = []
ST_FIRST: list[int] = []
ST_N: list[int] = []
ST_F_NAMES: list[str] = []
ST_F_TYS: list[str] = []
ST_F_OFFS: list[int] = []
ST_F_SIZES: list[int] = []
ST_F_KINDS: list[str] = []
ST_UNION: list[int] = []
ST_PACKED: list[int] = []

def struct_clear() -> None:
    STRUCTS.clear()
    ST_SIZE.clear()
    ST_ALIGN.clear()
    ST_FIRST.clear()
    ST_N.clear()
    ST_F_NAMES.clear()
    ST_F_TYS.clear()
    ST_F_OFFS.clear()
    ST_F_SIZES.clear()
    ST_F_KINDS.clear()
    ST_UNION.clear()
    ST_PACKED.clear()
