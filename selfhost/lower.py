# selfhost/lower.py —— AST → stage0 `-O0` IR 文本（自举 canonical 路径）
#
# 目标（R30）：把 selfhost/parser.py 产出的 AST 子集，lower 成与 stage0
# `pyadamas ir -O0 <src>` **逐字节相同**的 IR 文本；再交给 selfhost/asm.py 的
# parse_ir/emit_module 发射 x86-64 汇编，与 stage0 `asm -O0` 逐字节对拍。
#
# 子集（int 标量；不支持的一律 fail-closed —— 抛 ValueError，绝不静默错值）：
#   * 模块级：int 全局、顶层语句、顶层 def（无装饰器）；
#   * 函数：int/bool 形参与局部、return（int/bool/None）、if/elif/else、while、
#     for-range(1~2 参，顶层循环变量按全局)、静态可解析的顶层函数直接调用、print(int)、
#     算术 + - * // % **、位运算 & | ^ << >>、比较、and/or 短路、not/~；
#     AugAssign（+= -= *= //= %= **= &= |= ^= <<= >>=）与 // % 的 IR 形态见 R31；
#   * 不支持：float/str 值、容器、类、异常、生成器、/（浮点真除）、链式比较、嵌套 def、
#     闭包、默认参数、*args/**kwargs、import、装饰器、3 参 range、for-in-list、
#     for/while-else（一律 exit 2）。
#
# 逐字节契约（由 stage0 lowering 决定，反推细节见 docs/arch/72-R30-lower.md）：
#   * 每条语句开头分配 1 个 rc_mark vreg（int 代码里该指令随后被删 → vreg 空洞）；
#   * while/for 另有 loop_mark 空洞；模块/函数入口有 fn_mark 空洞（%0）；
#   * 局部槽号顺序 = typecheck `Scope::vars`（std::unordered_map<string,Symbol>）的
#     迭代顺序 —— 本文件复刻 libstdc++ 的哈希/桶/单链表迭代语义；
#   * IR 行号 = 当前语句行；def 语句 func.addr 的行号 = 函数体最后一条语句行。

IR_INT: str = "int"
IR_BOOL: str = "bool"
IR_STR: str = "str"
IR_FLOAT: str = "float"
IR_NONE: str = "None"
IR_FILE: str = "file"
IR_EXC: str = "Exception"   # G15：扁平异常值（except 绑定槽的 IR 类型名）

# G15：内建异常族的 IR 类型名。pyadamas 的异常值在 IR 里是堆类型，类型名就是
# 异常类名（stage0 def_heap(mk_exception(name))）；except 绑定槽统一是
# "Exception"（扁平异常值）。这里只列本子集支持的、raise/except 会出现的名字。
EXC_TYPE_NAMES: list[str] = ["Exception", "ValueError", "TypeError", "KeyError",
                             "IndexError", "RuntimeError", "ZeroDivisionError",
                             "StopIteration", "AttributeError", "NameError",
                             "AssertionError", "OverflowError", "LookupError",
                             "ArithmeticError", "NotImplementedError", "OSError",
                             "FileNotFoundError", "UnicodeError", "SystemExit",
                             "KeyboardInterrupt"]

def is_exc_name(t: str) -> int:
    i: int = 0
    while i < len(EXC_TYPE_NAMES):
        if EXC_TYPE_NAMES[i] == t:
            return 1
        i += 1
    return 0

# slice 缺省端点在 stage0 lower_subscript 里是 INT64_MIN 哨兵（与 CPython 的
# None 语义由 runtime pa_str_slice 处理）。pa 的 i64 字面量不能直接写这个数
# 的相反数再取负（会溢出），所以用常量表达式。
INT64_MIN_V: int = -9223372036854775807 - 1

# murmur64A 常量（0xc6a4a7935bd1e995 的 i64 补码写法）
MUR_M: int = -4132994306676758123
MUR_SEED: int = 3339675911  # 0xc70f6907

# libstdc++ _Prime_rehash_policy 的素数表（本子集最多用到 13；超出即 fail-closed）。
PRIMES: list[int] = [2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59,
                    61, 67, 71, 73, 79, 83, 89, 97, 103, 109, 113, 127, 137, 139,
                    149, 157, 167, 179, 193, 199, 211, 227, 241, 257, 277, 293, 313]

# R34 classself：单层类（无继承/无默认字段值/无类属性/无装饰器）。
# 类注册表/方法槽表是模块级状态：一次 lower 只处理一个模块，入口处清空。
class Cls:
    def __init__(self, cid: int, name: str) -> None:
        self.cid: int = cid
        self.name: str = name
        self.qual: str = "__main__." + name
        self.fields: list[str] = []
        self.field_tys: list[str] = []
        self.methods: list[str] = []
        self.method_defs: list[Node] = []
        self.method_pnames: list[list[str]] = []
        self.method_ptys: list[list[str]] = []
        self.method_rets: list[str] = []
        self.method_slots: list[int] = []
        self.method_fidx: list[int] = []
        self.init_slot: int = -1
        self.init_fidx: int = -1
        self.ctor_fidx: int = -1
        self.init_pnames: list[str] = []
        self.init_ptys: list[str] = []
        self.vtable: list[int] = []
        # R39 G21：隐式字段的两阶段扫描中间态（写点证据 → 空 list 类型洞
        # 使用点回填 → 布局定稿）。imp_tys 里的 "" 表示「元素类型洞待回填」。
        self.imp_names: list[str] = []
        self.imp_tys: list[str] = []
        self.imp_hint: list[int] = []
        self.imp_seq: list[int] = []


CLASSES: list[Cls] = []
CLASS_TYS: list[str] = []
SLOT_NAMES: list[str] = []
SLOT_VALS: list[int] = []


def cls_find(name: str) -> int:
    i: int = 0
    while i < len(CLASSES):
        if CLASSES[i].name == name:
            return i
        i += 1
    return -1


def slot_for(name: str) -> int:
    i: int = 0
    while i < len(SLOT_NAMES):
        if SLOT_NAMES[i] == name:
            return SLOT_VALS[i]
        i += 1
    v: int = len(SLOT_NAMES)
    SLOT_NAMES.append(name)
    SLOT_VALS.append(v)
    return v


def cls_field_find(ci: Cls, name: str) -> int:
    i: int = 0
    while i < len(ci.fields):
        if ci.fields[i] == name:
            return i
        i += 1
    return -1


def cls_method_find(ci: Cls, name: str) -> int:
    i: int = 0
    while i < len(ci.methods):
        if ci.methods[i] == name:
            return i
        i += 1
    return -1


def cls_clear() -> None:
    while len(CLASSES) > 0:
        CLASSES.pop()
    while len(CLASS_TYS) > 0:
        CLASS_TYS.pop()
    while len(SLOT_NAMES) > 0:
        SLOT_NAMES.pop()
    while len(SLOT_VALS) > 0:
        SLOT_VALS.pop()


def unsup(msg: str) -> None:
    raise ValueError("lower unsupported: " + msg)


def head_args(h: str) -> str:
    i: int = h.find('(')
    if i < 0:
        return ""
    j: int = h.rfind(')')
    if j <= i:
        return ""
    return h[i + 1:j]


def grp(n: Node, label: str) -> list[Node]:
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == label:
            return n.groups[i].kids
        i += 1
    unsup("missing group " + label + " in " + n.head)
    return []


def maybe_grp(n: Node, label: str) -> list[Node]:
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == label:
            return n.groups[i].kids
        i += 1
    return []


def grp_all(n: Node, label: str) -> list[Node]:
    # 同一标签重复出现的组（dict 字面量的 key:/value: 对）：按出现序拼接。
    out: list[Node] = []
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == label:
            j: int = 0
            while j < len(n.groups[i].kids):
                out.append(n.groups[i].kids[j])
                j += 1
        i += 1
    return out


# ── 64 位无符号辅助（pa 的 int 是 i64；用 16 位分肢避免有符号溢出）──────────
def u_mul64(a: int, b: int) -> int:
    al: list[int] = [a & 0xFFFF, (a >> 16) & 0xFFFF, (a >> 32) & 0xFFFF, (a >> 48) & 0xFFFF]
    bl: list[int] = [b & 0xFFFF, (b >> 16) & 0xFFFF, (b >> 32) & 0xFFFF, (b >> 48) & 0xFFFF]
    r: list[int] = [0, 0, 0, 0]
    i: int = 0
    while i < 4:
        j: int = 0
        while j + i < 4:
            r[i + j] += al[i] * bl[j]
            j += 1
        i += 1
    carry: int = 0
    i = 0
    while i < 4:
        v: int = r[i] + carry
        r[i] = v & 0xFFFF
        carry = v >> 16
        i += 1
    return r[0] | (r[1] << 16) | (r[2] << 32) | (r[3] << 48)


def u_lshr(h: int, k: int) -> int:
    return (h >> k) & ((1 << (64 - k)) - 1)


def u_utf8(s: str) -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < len(s):
        c: int = ord(s[i])
        if c < 0x80:
            out.append(c)
        elif c < 0x800:
            out.append(0xC0 | (c >> 6))
            out.append(0x80 | (c & 0x3F))
        elif c < 0x10000:
            out.append(0xE0 | (c >> 12))
            out.append(0x80 | ((c >> 6) & 0x3F))
            out.append(0x80 | (c & 0x3F))
        else:
            out.append(0xF0 | (c >> 18))
            out.append(0x80 | ((c >> 12) & 0x3F))
            out.append(0x80 | ((c >> 6) & 0x3F))
            out.append(0x80 | (c & 0x3F))
        i += 1
    return out


def u_hash(s: str) -> int:
    # std::hash<std::string> = libstdc++ _Hash_bytes(data, len, 0xc70f6907)
    data: list[int] = u_utf8(s)
    n: int = len(data)
    h: int = MUR_SEED ^ u_mul64(n, MUR_M)
    i: int = 0
    while i + 8 <= n:
        k: int = 0
        j: int = 0
        while j < 8:
            k = k | (data[i + j] << (8 * j))
            j += 1
        k = u_mul64(k, MUR_M)
        k = k ^ u_lshr(k, 47)
        k = u_mul64(k, MUR_M)
        h = h ^ k
        h = u_mul64(h, MUR_M)
        i += 8
    tail: int = 0
    j = 0
    while i + j < n:
        tail = tail | (data[i + j] << (8 * j))
        j += 1
    if j > 0:
        h = h ^ tail
        h = u_mul64(h, MUR_M)
    h = h ^ u_lshr(h, 47)
    h = u_mul64(h, MUR_M)
    h = h ^ u_lshr(h, 47)
    return h


def u_pow2_mod(m: int) -> int:
    # 2^64 mod m：pa 的 int 是 i64，u_hash 可能为负（bit pattern 即无符号值），
    # 桶下标必须按无符号取模才能复刻 libstdc++ size_t 语义。
    r: int = 1 % m
    i: int = 0
    while i < 64:
        r = (r * 2) % m
        i += 1
    return r


def u_mod(h: int, m: int) -> int:
    # pa/Python 的 % 对负数给非负余数（floor 语义），但值是无符号 U = h + 2^64；
    # U % m = (h % m + 2^64 % m) % m。
    r: int = h % m
    if h < 0:
        r = (r + u_pow2_mod(m)) % m
    return r


def u_next_bkt(n: int) -> int:
    i: int = 0
    while i < len(PRIMES):
        if PRIMES[i] >= n:
            return PRIMES[i]
        i += 1
    unsup("unordered_map bucket count too large (>" + str(n) + ")")
    return 0


# ── libstdc++ unordered_map<string,Symbol> 迭代顺序模拟 ──────────────────────
# 节点用平行数组表示：um_names[i] / um_next[i]；桶存「桶首节点的前驱」：
# -2 = 空桶，-1 = _M_before_begin，>=0 = 节点下标（与 libstdc++ 的桶语义一致）。
class UMap:
    def __init__(self) -> None:
        self.names: list[str] = []
        self.nexts: list[int] = []
        self.buckets: list[int] = [-2]
        self.before: int = -1
        self.count: int = 1
        self.next_resize: int = 0
        self.size: int = 0

    def find(self, name: str) -> int:
        p: int = self.before
        while p >= 0:
            if self.names[p] == name:
                return p
            p = self.nexts[p]
        return -1

    def rehash(self, nbk: int) -> None:
        order: list[int] = []
        p: int = self.before
        while p >= 0:
            order.append(p)
            p = self.nexts[p]
        nb: list[int] = []
        i: int = 0
        while i < nbk:
            nb.append(-2)
            i += 1
        self.buckets = nb
        self.before = -1
        begin_bkt: int = 0
        i = 0
        while i < len(order):
            q: int = order[i]
            self.nexts[q] = -1
            b: int = u_mod(u_hash(self.names[q]), nbk)
            if self.buckets[b] == -2:
                self.nexts[q] = self.before
                self.before = q
                self.buckets[b] = -1
                if self.nexts[q] >= 0:
                    self.buckets[begin_bkt] = q
                begin_bkt = b
            else:
                pred: int = self.buckets[b]
                if pred == -1:
                    self.nexts[q] = self.before
                    self.before = q
                else:
                    self.nexts[q] = self.nexts[pred]
                    self.nexts[pred] = q
            i += 1
        self.count = nbk

    def insert(self, name: str) -> None:
        if self.find(name) >= 0:
            return
        if self.size + 1 > self.next_resize:
            raw: int = self.size + 1
            if self.next_resize == 0 and raw < 11:
                raw = 11
            if raw >= self.count:
                grow: int = raw + 1
                if self.count * 2 > grow:
                    grow = self.count * 2
                nb: int = u_next_bkt(grow)
                self.rehash(nb)
                self.next_resize = nb
            else:
                self.next_resize = self.count
        node: int = len(self.names)
        self.names.append(name)
        self.nexts.append(-1)
        b: int = u_mod(u_hash(name), self.count)
        if self.buckets[b] == -2:
            self.nexts[node] = self.before
            self.before = node
            self.buckets[b] = -1
            if self.nexts[node] >= 0:
                old: int = self.nexts[node]
                self.buckets[u_mod(u_hash(self.names[old]), self.count)] = node
        else:
            pred: int = self.buckets[b]
            if pred == -1:
                self.nexts[node] = self.before
                self.before = node
            else:
                self.nexts[node] = self.nexts[pred]
                self.nexts[pred] = node
        self.size += 1

    def order(self) -> list[str]:
        out: list[str] = []
        p: int = self.before
        while p >= 0:
            out.append(self.names[p])
            p = self.nexts[p]
        return out


def um_order(names: list[str]) -> list[str]:
    m: UMap = UMap()
    i: int = 0
    while i < len(names):
        m.insert(names[i])
        i += 1
    return m.order()

# ── IR 数据结构（与 stage0 dump 一一对应）──────────────────────────────
class Rec:
    def __init__(self) -> None:
        self.op: str = ""
        self.text: str = ""
        self.dst: int = -1
        self.typ: str = ""
        self.line: int = 0


class BBlk:
    def __init__(self, name: str) -> None:
        self.name: str = name
        self.insts: list[Rec] = []


class IrFn:
    def __init__(self, idx: int, label: str, ret: str) -> None:
        self.idx: int = idx
        self.label: str = label
        self.ret: str = ret
        self.params: list[int] = []      # 形参槽号（按位置顺序）
        self.param_ty: list[str] = []
        self.slot_ty: list[str] = []
        self.slot_names: list[str] = []  # 槽号 -> 名字（查表用）
        self.slot_ids: list[int] = []
        self.blocks: list[BBlk] = []
        self.cur: int = 0
        self.nv: int = 0
        self.vtypes: list[str] = []
        self.loops_end: list[int] = []
        self.loops_cont: list[int] = []
        # RC 记账（复刻 stage0 lower 的语句水位/fresh_vregs）：
        # rc_pushes 是临时栈净 push 数（只有 move_fresh/take 减），决定 mark/
        # cleanup 指令是否真发；fresh 记录「刚产生、带临时栈引用」的堆 vreg。
        self.rc_pushes: int = 0
        self.fresh: list[int] = []
        self.fn_mark: int = -1
        self.fn_mark_used: int = 0
        self.param_slots: list[int] = []
        # 被函数体写过的形参（按形参序号的子集）：stage0 inc_params 对全部堆
        # 形参入口 retain，finalize_param_borrows 只删「只读」那部分；写过的
        # 形参槽因此是 owned，出口照常 release。
        self.param_stored: list[int] = []
        # borrow 槽（stage0 new_borrow_slot：BoolOp 的判真/结果槽）：退栈时
        # release_slots 跳过，帧记录也不登记 owned。
        self.borrow_slots: list[int] = []
        # G15 异常处理（lower/exc.cpp 的 FuncCtx::Cleanup 编译期栈）：
        # 每项 = [kind, mark_slot, body]；kind：
        #   "zc"   零开销 try 的保护区清理（早退：EhLeave + RcCleanup + finalbody）
        #   "done" except 体的 ExcDone（早退/raise 前收尾异常上下文）
        #   "fin"  except 体里内联的 finally 体（早退/raise 时先跑它）
        self.ck_kind: list[str] = []
        self.ck_slot: list[int] = []
        self.ck_body: list[list[Node]] = []
        # 当前是否在零开销 try 保护区内：决定 raise 走 pa_eh_raise*（_Unwind 版）。
        self.zc_depth: int = 0


class IrMod:
    def __init__(self, srcpath: str) -> None:
        self.globals_n: list[str] = []
        self.globals_t: list[str] = []
        self.strings: list[str] = []
        self.funcs: list[IrFn] = []
        self.srcpath: str = srcpath
        self.cur_line: int = 0
        self.fn_names: list[str] = []     # 顶层函数名（按 fidx-1 索引）
        self.fn_params: list[list[str]] = []
        self.fn_rets: list[str] = []
        self.fn_expected: list[int] = []  # 顶层函数名 -> 预期函数下标（类插入方法后仍确定）
        # 表达式行号口径（stage0 lower_expr 的 cur_line_ = e.line）：单行语句里
        # 外层表达式节点行号恒为语句行；f-string 内嵌表达式在子解析器里从 1 起。
        self.expr_line: int = 0
        # R37 G17/G11：空容器字面量的「期望类型」（stage0 从 typecheck 的
        # expected 上下文拿）；AnnAssign 在求值 RHS 前置入 annotation 类型。
        self.expect: str = ""


def gfind(m: IrMod, name: str) -> int:
    i: int = 0
    while i < len(m.globals_n):
        if m.globals_n[i] == name:
            return i
        i += 1
    return -1


def gadd(m: IrMod, name: str, ty: str) -> int:
    gi: int = gfind(m, name)
    if gi >= 0:
        return gi
    m.globals_n.append(name)
    m.globals_t.append(ty)
    return len(m.globals_n) - 1


def intern_str(m: IrMod, s: str) -> int:
    i: int = 0
    while i < len(m.strings):
        if m.strings[i] == s:
            return i
        i += 1
    m.strings.append(s)
    return len(m.strings) - 1


def is_heap(ty: str) -> bool:
    if ty == IR_STR:
        return True
    # R38 G8：file 是 RC 堆对象（runtime PYADAMAS_RC_OBJ_FILE），槽类型/临时栈
    # 与 str/list 同口径；它不是容器元素值类型（typed literal 里不出现）。
    if ty == IR_FILE:
        return True
    if ty[0:5] == "func(":
        return True
    if ty[0:5] == "type[":
        return True
    if ty == "bytes" or ty == "big" or ty == "complex":
        return True
    if ty[0:5] == "list[" or ty == "list":
        return True
    if ty[0:6] == "tuple[" or ty == "tuple":
        return True
    if ty[0:5] == "dict[" or ty == "dict":
        return True
    if ty[0:4] == "set[" or ty == "set":
        return True
    if is_exc_name(ty) == 1:
        # G15：异常值（stage0 ir_is_heap：TyKind::Exception / 富异常实例）。
        return True
    i: int = 0
    while i < len(CLASS_TYS):
        if ty == CLASS_TYS[i]:
            return True
        i += 1
    return False


def ty_func(params: list[str], ret: str) -> str:
    s: str = "func("
    i: int = 0
    while i < len(params):
        if i > 0:
            s += ", "
        s += params[i]
        i += 1
    s += ") -> "
    s += ret
    return s


def float_ir_text(v: float) -> str:
    # const.float 文本 = stage0 IR dump 的 std::format("{}", double)：最短往返
    # 十进制，定长/科学按「谁短用谁、平手取定长」，指数至少两位带符号。
    # 这里用 pa 的 str(float)（= CPython repr，位数与 std::format 一致）拆分
    # 出 digits/decpt 后按 to_chars 的选型规则重排。
    if v != v:
        unsup("NaN float constant")
    if v > 1.7976931348623157e308 or v < -1.7976931348623157e308:
        unsup("infinite float constant")
    neg: int = 0
    x: float = v
    if v < 0.0:
        neg = 1
        x = 0.0 - v
    if x == 0.0:
        return "0"
    s: str = str(x)
    epos: int = s.find("e")
    ex: int = 0
    mant: str = s
    if epos >= 0:
        mant = s[0:epos]
        ex = int(s[epos + 1:len(s)])
    dot: int = mant.find(".")
    ip: str = mant
    fp: str = ""
    if dot >= 0:
        ip = mant[0:dot]
        fp = mant[dot + 1:len(mant)]
    digits: str = ip + fp
    decpt: int = len(ip) + ex
    zi: int = 0
    while zi + 1 < len(digits) and digits[zi] == "0":
        zi += 1
    digits = digits[zi:len(digits)]
    decpt = decpt - zi
    while len(digits) > 1 and digits[len(digits) - 1] == "0":
        digits = digits[0:len(digits) - 1]
    n: int = len(digits)
    fixed: str = ""
    kz: int = 0
    if decpt <= 0:
        fixed = "0."
        while kz < 0 - decpt:
            fixed += "0"
            kz += 1
        fixed += digits
    elif decpt >= n:
        fixed = digits
        while kz < decpt - n:
            fixed += "0"
            kz += 1
    else:
        fixed = digits[0:decpt] + "." + digits[decpt:n]
    sci: str = digits[0:1]
    if n > 1:
        sci += "." + digits[1:n]
    sci += "e"
    es: int = decpt - 1
    if es < 0:
        sci += "-"
        es = 0 - es
    else:
        sci += "+"
    if es < 10:
        sci += "0"
    sci += str(es)
    out: str = fixed
    if len(sci) < len(fixed):
        out = sci
    if neg == 1:
        return "-" + out
    return out


def is_num_ty(t: str) -> int:
    if t == IR_INT or t == IR_BOOL or t == IR_FLOAT or t == "u64":
        return 1
    return 0


def is_fp_ty_l(t: str) -> int:
    if t == IR_FLOAT:
        return 1
    return 0


def arith_ty(lt: str, rt: str, op: str) -> str:
    # stage0 的 usual arithmetic conversions：+ - * // % ** 在任一侧是 float 时
    # 结果是 float；真除 / 恒为 float。bool 与 float 混用 typecheck 已拒绝。
    if op == "/":
        return IR_FLOAT
    if is_fp_ty_l(lt) == 1 or is_fp_ty_l(rt) == 1:
        if lt == IR_BOOL or rt == IR_BOOL:
            unsup("bool/float arithmetic")
        return IR_FLOAT
    if lt == "u64" or rt == "u64":
        # G9：u64 算术结果保持 u64（回绕）；u64/int 混用在 typecheck 已拒。
        if lt != "u64" or rt != "u64":
            unsup("mixed u64/int arithmetic")
        return "u64"
    return IR_INT


def coerce(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # stage0 Lowerer::coerce 在 int/float 标量域的 -O0 可见子集：只有
    # int→float 发 convert；bool→int 是空操作（bool 是 int 子类型）。
    if from_ty == to_ty:
        return v
    if from_ty == IR_BOOL and to_ty == IR_INT:
        return v
    if from_ty == IR_INT and to_ty == IR_FLOAT:
        return fn_def(m, f, IR_FLOAT, "convert " + vs(v))
    unsup("coerce " + from_ty + " -> " + to_ty + " @line " + str(m.cur_line))
    return v


def explicit_convert(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # int(x)/float(x) 的显式转换：IR 类型不同就发 convert（bool→int 也发），
    # 相同的（int(int)、float(float)）不发指令（stage0 同）。
    if from_ty == to_ty:
        return v
    return fn_def(m, f, to_ty, "convert " + vs(v))


def vs(v: int) -> str:
    return "%" + str(v)


# ── IR 发射原语 ──────────────────────────────────────────────────────
def fn_alloc(f: IrFn) -> int:
    v: int = f.nv
    f.nv += 1
    f.vtypes.append("")
    return v


def fn_term(f: IrFn) -> bool:
    b: BBlk = f.blocks[f.cur]
    if len(b.insts) == 0:
        return False
    last: Rec = b.insts[len(b.insts) - 1]
    if last.op == "jump" or last.op == "branch" or last.op == "return":
        return True
    if last.op == "call.rt" and is_noreturn_rt(last.text) == 1:
        # stage0 is_terminator：raise/reraise 等 noreturn 运行时调用也算终止。
        return True
    return False


def is_noreturn_rt(text: str) -> int:
    # 从 "call.rt <name>(...)" 文本取 <name>，比对 stage0 的 noreturn 清单。
    p: int = text.find("call.rt ")
    if p < 0:
        return 0
    q: int = text.find("(")
    if q < 0:
        return 0
    nm: str = text[p + 8:q]
    if nm == "pa_raise" or nm == "pa_raise_value" or nm == "pa_raise_value_from":
        return 1
    if nm == "pa_raise_instance":
        return 1
    if nm == "pa_reraise" or nm == "pa_exc_reraise":
        return 1
    if nm == "pa_eh_raise" or nm == "pa_eh_raise_value_from":
        return 1
    if nm == "pa_eh_reraise" or nm == "pa_eh_rethrow":
        return 1
    return 0


def fn_def(m: IrMod, f: IrFn, ty: str, body: str) -> int:
    v: int = f.nv
    f.nv += 1
    f.vtypes.append(ty)
    r: Rec = Rec()
    r.op = body[0:body.find(' ') if body.find(' ') >= 0 else len(body)]
    r.text = vs(v) + " = " + body
    r.dst = v
    r.typ = ty
    r.line = m.cur_line
    if not fn_term(f):
        f.blocks[f.cur].insts.append(r)
    return v


def fn_emit(m: IrMod, f: IrFn, op: str, body: str) -> None:
    r: Rec = Rec()
    r.op = op
    r.text = body
    r.dst = -1
    r.typ = ""
    r.line = m.cur_line
    if not fn_term(f):
        f.blocks[f.cur].insts.append(r)


def fn_new_block(f: IrFn, name: str) -> int:
    b: BBlk = BBlk(name)
    f.blocks.append(b)
    return len(f.blocks) - 1


def fn_switch(f: IrFn, b: int) -> None:
    f.cur = b


def fn_slot_new(f: IrFn, ty: str) -> int:
    f.slot_ty.append(ty)
    f.slot_names.append("")
    f.slot_ids.append(len(f.slot_ty) - 1)
    return len(f.slot_ty) - 1


def fn_slot_find(f: IrFn, name: str) -> int:
    i: int = 0
    while i < len(f.slot_names):
        if f.slot_names[i] == name:
            return f.slot_ids[i]
        i += 1
    return -1

def e_const_int(m: IrMod, f: IrFn, v: int) -> int:
    return fn_def(m, f, IR_INT, "const.int " + str(v))


def e_const_int_ty(m: IrMod, f: IrFn, v: int, ty: str) -> int:
    # stage0：常量在标注/期望类型下直接以该类型发射（u64 字面量 2^64-1 → -1）。
    return fn_def(m, f, ty, "const.int " + str(v))


def parse_u64_text(s: str) -> int:
    # 无符号字面量文本（可带 0x/0o/0b 与前缀下划线）→ i64 补码位模式。
    t: str = ""
    i0: int = 0
    while i0 < len(s):
        if s[i0] != "_":
            t += s[i0]
        i0 += 1
    base: int = 10
    if len(t) > 2 and t[0] == "0" and (t[1] == "x" or t[1] == "X"):
        base = 16
        t = t[2:]
    elif len(t) > 2 and t[0] == "0" and (t[1] == "o" or t[1] == "O"):
        base = 8
        t = t[2:]
    elif len(t) > 2 and t[0] == "0" and (t[1] == "b" or t[1] == "B"):
        base = 2
        t = t[2:]
    mag: u64 = cast_u64(0)
    base64: u64 = cast_u64(base)
    i1: int = 0
    while i1 < len(t):
        c: str = t[i1]
        dv: int = 0
        if c >= "0" and c <= "9":
            dv = ord(c) - 48
        elif c >= "a" and c <= "f":
            dv = ord(c) - 87
        elif c >= "A" and c <= "F":
            dv = ord(c) - 55
        else:
            unsup("bad digit in integer literal")
        mag = mag * base64 + cast_u64(dv)
        i1 += 1
    return cast_i64(mag)


def e_const_bool(m: IrMod, f: IrFn, v: int) -> int:
    return fn_def(m, f, IR_BOOL, "const.int " + str(v))


def e_const_none(m: IrMod, f: IrFn) -> int:
    return fn_def(m, f, IR_NONE, "const.none")


def e_const_str(m: IrMod, f: IrFn, si: int) -> int:
    return fn_def(m, f, IR_STR, "const.str #" + str(si))


def e_const_str_ty(m: IrMod, f: IrFn, si: int, ty: str) -> int:
    # bytes 字面量：const.str #k ; bytes（stage0 的字符串常量池同表）。
    return fn_def(m, f, ty, "const.str #" + str(si))


def e_const_float(m: IrMod, f: IrFn, v: float) -> int:
    return fn_def(m, f, IR_FLOAT, "const.float " + float_ir_text(v))


def e_func_addr(m: IrMod, f: IrFn, fidx: int, ty: str) -> int:
    return fn_def(m, f, ty, "func.addr f" + str(fidx))


def e_load_slot(m: IrMod, f: IrFn, s: int, ty: str) -> int:
    return fn_def(m, f, ty, "load.slot s" + str(s))


def e_store_slot(m: IrMod, f: IrFn, s: int, v: int) -> None:
    fn_emit(m, f, "store.slot", "store.slot s" + str(s) + ", " + vs(v))


def e_slot_addr(m: IrMod, f: IrFn, slot: int) -> int:
    # stage0 slot_addr_of：%d = slot.addr sN（str 迭代游标槽的地址，unknown 类型）。
    v: int = fn_alloc(f)
    r: Rec = Rec()
    r.op = "slot.addr"
    r.text = vs(v) + " = slot.addr s" + str(slot)
    r.dst = v
    r.typ = "unknown"
    r.line = m.cur_line
    f.blocks[f.cur].insts.append(r)
    return v


def e_load_global(m: IrMod, f: IrFn, gi: int, ty: str) -> int:
    return fn_def(m, f, ty, "load.global g" + str(gi))


def e_bin(m: IrMod, f: IrFn, op: str, a: int, b: int) -> int:
    return fn_def(m, f, IR_INT, "bin." + op + " " + vs(a) + ", " + vs(b))


def e_un_neg(m: IrMod, f: IrFn, a: int, ty: str) -> int:
    return fn_def(m, f, ty, "un.neg " + vs(a))


def e_un_bitnot(m: IrMod, f: IrFn, a: int) -> int:
    return fn_def(m, f, IR_INT, "un.bitnot " + vs(a))


def e_un_not(m: IrMod, f: IrFn, a: int) -> int:
    return fn_def(m, f, IR_BOOL, "un.not " + vs(a))


def e_cmp(m: IrMod, f: IrFn, kind: str, a: int, b: int) -> int:
    return fn_def(m, f, IR_BOOL, "cmp." + kind + " " + vs(a) + ", " + vs(b))


def e_branch(m: IrMod, f: IrFn, v: int, b1: int, b2: int) -> None:
    fn_emit(m, f, "branch", "branch " + vs(v) + ", bb" + str(b1) + ", bb" + str(b2))


def e_jump(m: IrMod, f: IrFn, b: int) -> None:
    fn_emit(m, f, "jump", "jump bb" + str(b))


def e_return(m: IrMod, f: IrFn, v: int) -> None:
    if v < 0:
        fn_emit(m, f, "return", "return none")
    else:
        fn_emit(m, f, "return", "return " + vs(v))


def rt_args(args: list[int]) -> str:
    s: str = ""
    i: int = 0
    while i < len(args):
        if i > 0:
            s += ", "
        s += vs(args[i])
        i += 1
    return s


def e_call_rt_void(m: IrMod, f: IrFn, name: str, args: list[int]) -> None:
    fn_emit(m, f, "call.rt", "_ = call.rt " + name + "(" + rt_args(args) + ")")


def e_call_rt(m: IrMod, f: IrFn, name: str, ty: str, args: list[int]) -> int:
    return fn_def(m, f, ty, "call.rt " + name + "(" + rt_args(args) + ")")


def e_call_direct(m: IrMod, f: IrFn, fidx: int, ty: str, args: list[int]) -> int:
    return fn_def(m, f, ty, "call.direct f" + str(fidx) + "(" + rt_args(args) + ")")


def e_obj_new(m: IrMod, f: IrFn, ci: Cls) -> int:
    # stage0 def_heap(ObjNew)：新类实例进临时栈并登记 fresh（take 快路径）。
    v: int = fn_def(m, f, ci.name, "obj.new c" + str(ci.cid))
    rc_temp_push(m, f, v)
    return v


def e_vcall(m: IrMod, f: IrFn, slot: int, ty: str, args: list[int]) -> int:
    return fn_def(m, f, ty, "vcall " + vs(args[0]) + "[" + str(slot) + "](" +
                  rt_args(args) + ")")


def e_field_get(m: IrMod, f: IrFn, base: int, off: int, ty: str) -> int:
    return fn_def(m, f, ty, "field.get " + vs(base) + "+" + str(off))


def e_field_set(m: IrMod, f: IrFn, base: int, off: int, v: int) -> None:
    fn_emit(m, f, "field.set", "field.set " + vs(base) + "+" + str(off) + " = " + vs(v))


def retain_elem(m: IrMod, f: IrFn, v: int) -> None:
    # stage0 retain_elem / move_fresh：fresh 值 take 转移，其余补一份引用。
    if fresh_take(f, v) == 1:
        rc_temp_take(m, f, v)
        f.rc_pushes -= 1
    else:
        rc_inc(m, f, v)


def store_field(m: IrMod, f: IrFn, fty: str, obj: int, off: int, v: int) -> None:
    # stage0 lower/impl_slots.cpp store_field：move_fresh/retain → 读旧值 →
    # 写 → dec 旧值（堆字段）；非堆字段只写。
    if is_heap(fty):
        retain_elem(m, f, v)
        old: int = e_field_get(m, f, obj, off, fty)
        e_field_set(m, f, obj, off, v)
        rc_dec(m, f, old)
        return
    e_field_set(m, f, obj, off, v)


def rc_inc(m: IrMod, f: IrFn, v: int) -> None:
    e_call_rt_void(m, f, "pa_rc_inc", [v])


def rc_dec(m: IrMod, f: IrFn, v: int) -> None:
    e_call_rt_void(m, f, "pa_rc_dec", [v])


def store_global(m: IrMod, f: IrFn, gi: int, v: int) -> None:
    ty: str = m.globals_t[gi]
    if is_heap(ty):
        if fresh_take(f, v) == 1:
            # 刚产生的堆值：把临时栈那份引用转给全局（take，不 inc）。
            rc_temp_take(m, f, v)
            f.rc_pushes -= 1
        else:
            rc_inc(m, f, v)
        old: int = e_load_global(m, f, gi, ty)
        e_store_global_raw(m, f, gi, v)
        rc_dec(m, f, old)
    else:
        e_store_global_raw(m, f, gi, v)


def release_globals(m: IrMod, f: IrFn) -> None:
    gi: int = 0
    while gi < len(m.globals_n):
        ty: str = m.globals_t[gi]
        if is_heap(ty):
            rc_dec(m, f, e_load_global(m, f, gi, ty))
        gi += 1


# ── 堆值 RC 原语（复刻 stage0 lower/impl_rc.h 的临时栈水位模型）──────────
def fresh_add(f: IrFn, v: int) -> None:
    f.fresh.append(v)


def fresh_take(f: IrFn, v: int) -> int:
    i: int = 0
    while i < len(f.fresh):
        if f.fresh[i] == v:
            f.fresh.pop(i)
            return 1
        i += 1
    return 0


def rc_temp_push(m: IrMod, f: IrFn, v: int) -> None:
    # 新堆值产生：交给临时栈（语句边界 cleanup 兜底）。
    f.rc_pushes += 1
    e_call_rt_void(m, f, "pa_rc_temp", [v])
    fresh_add(f, v)


def rc_temp_push_borrowed(m: IrMod, f: IrFn, v: int) -> None:
    # call.rt 返回的新堆值（str 方法/pa_sorted_list/pa_repr_str 等）进临时栈，
    # 但 stage0 的 move_fresh 不把它们当 fresh —— 写槽时走 retain（rc_inc），
    # 不是 take（rc_temp_take）。
    f.rc_pushes += 1
    e_call_rt_void(m, f, "pa_rc_temp", [v])


def rc_temp_take(m: IrMod, f: IrFn, v: int) -> None:
    e_call_rt_void(m, f, "pa_rc_temp_take", [v])


def rc_cleanup(m: IrMod, f: IrFn, mark: int) -> None:
    e_call_rt_void(m, f, "pa_rc_cleanup", [mark])


def e_bin_ty(m: IrMod, f: IrFn, op: str, ty: str, a: int, b: int) -> int:
    return fn_def(m, f, ty, "bin." + op + " " + vs(a) + ", " + vs(b))


def e_index_get(m: IrMod, f: IrFn, base: int, idx: int, ty: str) -> int:
    return fn_def(m, f, ty, "index.get " + vs(base) + "[" + vs(idx) + "]")


def e_index_get_unchecked(m: IrMod, f: IrFn, base: int, idx: int, ty: str) -> int:
    # stage0 tuple 下标：越界不检查（index.get.unchecked）。
    return fn_def(m, f, ty, "index.get.unchecked " + vs(base) + "[" + vs(idx) + "]")


def e_tuple_new(m: IrMod, f: IrFn, args: list[int], ty: str) -> int:
    # stage0 MakeTuple：-O0 走 pa_list_new+append（asm.py 复刻三条路径）。
    body: str = "tuple.new{"
    i: int = 0
    while i < len(args):
        if i > 0:
            body += ", "
        body += vs(args[i])
        i += 1
    body += "}"
    return fn_def(m, f, ty, body)


def e_index_set(m: IrMod, f: IrFn, base: int, idx: int, v: int) -> None:
    fn_emit(m, f, "index.set", "index.set " + vs(base) + "[" + vs(idx) + "] = " + vs(v))


def e_list_new(m: IrMod, f: IrFn, args: list[int], ty: str) -> int:
    body: str = "list.new{"
    i: int = 0
    while i < len(args):
        if i > 0:
            body += ", "
        body += vs(args[i])
        i += 1
    body += "}"
    return fn_def(m, f, ty, body)


def e_len(m: IrMod, f: IrFn, a: int) -> int:
    return fn_def(m, f, IR_INT, "len " + vs(a))



def e_store_global_raw(m: IrMod, f: IrFn, gi: int, v: int) -> None:
    fn_emit(m, f, "store.global", "store.global g" + str(gi) + ", " + vs(v))


def param_slot_stored(f: IrFn, slot: int) -> int:
    # 槽 slot 是不是「被函数体写过的堆形参」：stage0 inc_params 入口 retain
    # 保留、出口 release 保留的那类。
    i: int = 0
    while i < len(f.params):
        if f.params[i] == slot:
            j: int = 0
            while j < len(f.param_stored):
                if f.param_stored[j] == i:
                    return 1
                j += 1
            return 0
        i += 1
    return 0


def release_heap_slots(m: IrMod, f: IrFn) -> None:
    # stage0 release_slots：出口按槽号升序释放 owned 堆槽（load/dec/清零）。
    # 借用的堆形参只留 vreg 空洞（stage0 的 load/dec/store 在 borrow 收尾时被
    # 删掉，但 const.int 0 指令留下）；owned 局部槽发完整的 load/dec/清零。
    # BoolOp 的 borrow 槽（f.borrow_slots）不是 owned：连 load/dec 都没有，
    # 也不消耗空洞。
    zero: int = -1
    s: int = 0
    while s < len(f.slot_ty):
        ty: str = f.slot_ty[s]
        if is_heap(ty):
            borrowed: int = 0
            k: int = 0
            while k < len(f.param_slots):
                if f.param_slots[k] == s:
                    borrowed = 1
                k += 1
            k2: int = 0
            while k2 < len(f.borrow_slots):
                if f.borrow_slots[k2] == s:
                    borrowed = 2
                k2 += 1
            if borrowed == 2:
                s += 1
                continue
            # 只读堆形参：入口 retain/出口 release 都被 finalize_param_borrows
            # 删掉，只剩 load vreg 空洞 + 共享的 const.int 0；被写过的形参槽
            # 与 owned 局部槽同形（load/dec/清零）。
            if borrowed == 1 and param_slot_stored(f, s) == 0:
                fn_alloc(f)
                if zero < 0:
                    zero = e_const_int(m, f, 0)
            else:
                v: int = e_load_slot(m, f, s, ty)
                rc_dec(m, f, v)
                if zero < 0:
                    zero = e_const_int(m, f, 0)
                e_store_slot(m, f, s, zero)
        s += 1


# ── 类型环境（函数局部/模块全局名 -> IR 类型字符串）────────────────────
class Env:
    def __init__(self) -> None:
        self.names: list[str] = []
        self.tys: list[str] = []

    def find(self, name: str) -> int:
        i: int = 0
        while i < len(self.names):
            if self.names[i] == name:
                return i
            i += 1
        return -1

    def get(self, name: str) -> str:
        i: int = self.find(name)
        if i < 0:
            unsup("unknown name " + name)
        return self.tys[i]

    def set(self, name: str, ty: str) -> None:
        i: int = self.find(name)
        if i < 0:
            self.names.append(name)
            self.tys.append(ty)
            return
        self.tys[i] = ty


def strip_sp_l(s: str) -> str:
    a: int = 0
    b: int = len(s)
    while a < b and (s[a] == " " or s[a] == "\t"):
        a += 1
    while b > a and (s[b - 1] == " " or s[b - 1] == "\t"):
        b -= 1
    return s[a:b]


def ty_split_top(inner: str) -> list[str]:
    # 在顶层逗号处分段（尊重 [] 嵌套）："dict[str, Node]" 的 inner 用。
    out: list[str] = []
    cur: str = ""
    depth: int = 0
    i: int = 0
    while i < len(inner):
        c: str = inner[i]
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
        if c == "," and depth == 0:
            out.append(strip_sp_l(cur))
            cur = ""
        else:
            cur += c
        i += 1
    out.append(strip_sp_l(cur))
    return out


def ty_is_list_ty(t: str) -> int:
    if t == "list":
        return 1
    if len(t) > 6 and t[0:5] == "list[" and t[len(t) - 1] == "]":
        return 1
    return 0


def ty_is_tuple_ty(t: str) -> int:
    if t == "tuple":
        return 1
    if len(t) > 7 and t[0:6] == "tuple[" and t[len(t) - 1] == "]":
        return 1
    return 0


def ty_is_dict_ty(t: str) -> int:
    if t == "dict":
        return 1
    if len(t) > 6 and t[0:5] == "dict[" and t[len(t) - 1] == "]":
        return 1
    return 0


def list_inner_ty(t: str) -> str:
    if t == "list":
        return ""
    return t[5:len(t) - 1]


def dict_inner_ty(t: str) -> str:
    if t == "dict":
        return ""
    return t[5:len(t) - 1]


def tuple_elem_tys(t: str) -> list[str]:
    if t == "tuple":
        return []
    return ty_split_top(t[6:len(t) - 1])


def ann_ty(n: Node) -> str:
    if n.kind == "LEAF" and n.head == "Name(int)":
        return IR_INT
    if n.kind == "LEAF" and n.head == "Name(bool)":
        return IR_BOOL
    if n.kind == "LEAF" and n.head == "Name(str)":
        return IR_STR
    if n.kind == "LEAF" and n.head == "Name(float)":
        return IR_FLOAT
    if n.kind == "LEAF" and n.head == "Name(bytes)":
        return "bytes"
    if n.kind == "LEAF" and n.head == "Name(u64)":
        return "u64"
    if n.kind == "LEAF" and n.head == "Name(big)":
        return "big"
    if n.kind == "LEAF" and n.head[0:5] == "Name(":
        nm: str = head_args(n.head)
        i: int = 0
        while i < len(CLASS_TYS):
            if CLASS_TYS[i] == nm:
                return nm
            i += 1
    if n.kind == "BIN" and n.head == "Subscript":
        if n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(list)":
            et: str = ann_ty(n.kids[1])
            if et == IR_INT or et == IR_BOOL or et == IR_STR or et == IR_FLOAT:
                return "list[" + et + "]"
            # R37 prescan：list[类] / list[容器]（前端 Group.kids: list[Node] 等）。
            if ty_is_cls(et) == 1 or ty_is_list_ty(et) == 1 or ty_is_dict_ty(et) == 1 or ty_is_tuple_ty(et) == 1:
                return "list[" + et + "]"
            unsup("list element type " + et)
        if n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(dict)":
            tk: Node = n.kids[1]
            if tk.kind != "SEQ" or tk.head != "Tuple" or len(tk.kids) != 2:
                unsup("dict annotation shape")
            kt: str = ann_ty(tk.kids[0])
            vt: str = ann_ty(tk.kids[1])
            if kt == IR_STR and (vt == IR_INT or vt == IR_BOOL or vt == IR_STR or ty_is_cls(vt) == 1):
                return "dict[" + kt + ", " + vt + "]"
            unsup("dict key/value type")
        if n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(tuple)":
            # R37 prescan：tuple[...]（前端 decode_escape 返回 tuple[str, int]）。
            tk2: Node = n.kids[1]
            parts: list[Node] = []
            if tk2.kind == "SEQ" and tk2.head == "Tuple":
                parts = tk2.kids
            else:
                parts.append(tk2)
            txt: str = "tuple["
            i2: int = 0
            while i2 < len(parts):
                et2: str = ann_ty(parts[i2])
                if et2 == IR_NONE:
                    unsup("tuple element type None")
                if i2 > 0:
                    txt += ", "
                txt += et2
                i2 += 1
            return txt + "]"
    if n.kind == "LEAF" and n.head == "Constant(None)":
        return IR_NONE
    unsup("annotation " + n.head)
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
    # R37：list[类] / list[dict[...]] / list[list[...]]（前端节点表）。
    if ty_is_list_ty(ty) == 1 and len(ty) > 6:
        inner: str = list_inner_ty(ty)
        if ty_is_cls(inner) == 1 or ty_is_list_ty(inner) == 1 or ty_is_dict_ty(inner) == 1 or ty_is_tuple_ty(inner) == 1:
            return inner
    return ""


def sup_ty(t: str) -> int:
    # R35：类成员（字段/方法签名）允许的类型集合（与顶层函数口径一致）。
    if t == IR_INT or t == IR_BOOL or t == IR_STR or t == IR_NONE or t == IR_FLOAT:
        return 1
    if t == "bytes" or t == "u64" or t == "big":
        return 1
    if ty_is_list_ty(t) == 1:
        if sup_ty(list_inner_ty(t)) == 1:
            return 1
        return 0
    if ty_is_tuple_ty(t) == 1:
        es: list[str] = tuple_elem_tys(t)
        i: int = 0
        while i < len(es):
            if sup_ty(es[i]) == 0:
                return 0
            i += 1
        return 1
    if ty_is_dict_ty(t) == 1:
        ps: list[str] = ty_split_top(t[5:len(t) - 1])
        if len(ps) == 2 and ps[0] == IR_STR and sup_ty(ps[1]) == 1:
            return 1
        return 0
    if ty_is_cls(t) == 1:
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


def ret_ty(n: Node) -> str:
    rg: list[Node] = maybe_grp(n, "returns:")
    if len(rg) == 0:
        return IR_NONE
    return ann_ty(rg[0])


def arg_pos_params(n: Node) -> list[str]:
    names: list[str] = []
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            names.append(a.name)
        elif a.kind == "kwonly":
            unsup("keyword-only parameter" + a.name)
        else:
            unsup("*args/**kwargs parameter" + a.name)
        i += 1
    return names


def arg_pos_types(n: Node) -> list[str]:
    tys: list[str] = []
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            tys.append(ann_ty(a.ann))
        i += 1
    return tys


# ── 顶层函数表 ──────────────────────────────────────────────────────
def fn_find(m: IrMod, name: str) -> int:
    i: int = 0
    while i < len(m.fn_names):
        if m.fn_names[i] == name:
            return i + 1
        i += 1
    return -1


def precompute_funcs(m: IrMod, body: list[Node]) -> None:
    fn_count: int = 1  # f0 = __pa_main
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "CLASSDEF":
            ci: int = cls_find(head_args(st.head))
            if ci < 0:
                unsup("class not prescanned: " + head_args(st.head))
            fn_count += len(CLASSES[ci].methods) + 1
        elif st.kind == "FUNCDEF":
            nm: str = head_args(st.head)
            names: list[str] = arg_pos_params(st)
            ptypes: list[str] = arg_pos_types(st)
            if len(names) != len(ptypes):
                unsup("parameter annotation count mismatch: " + nm)
            _check_func_body(st)
            m.fn_names.append(nm)
            m.fn_params.append(ptypes)
            m.fn_rets.append(ret_ty(st))
            m.fn_expected.append(fn_count)
            fn_count += 1
        i += 1


def _check_func_body(n: Node) -> None:
    # 只接受「形参全 int/bool、返回 int/None、无装饰器、非 async、无默认值」的函数。
    if len(n.defaults) > 0 or len(n.kw_defaults) > 0:
        unsup("default parameter value")
    if n.head.find(" async") >= 0:
        unsup("async function")
    if len(n.dec_exprs) > 0:
        unsup("decorator")
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            t: str = ann_ty(a.ann)
            if sup_ty(t) == 0:
                unsup("non-int parameter type " + t)
        i += 1
    r: str = ret_ty(n)
    if sup_ty(r) == 0:
        unsup("non-int return type " + r)


def ty_is_cls(t: str) -> int:
    i: int = 0
    while i < len(CLASS_TYS):
        if CLASS_TYS[i] == t:
            return 1
        i += 1
    return 0


def cls_node_used(n: Node, cname: str) -> int:
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head == "Name(" + cname + ")":
            return 1
    i: int = 0
    while i < len(n.groups):
        if cls_node_used_list(n.groups[i].kids, cname) == 1:
            return 1
        i += 1
    return cls_node_used_list(n.kids, cname)


def cls_node_used_list(ns: list[Node], cname: str) -> int:
    i: int = 0
    while i < len(ns):
        if cls_node_used(ns[i], cname) == 1:
            return 1
        i += 1
    return 0


def cls_ann_ty(n: Node, ctx: str) -> str:
    t: str = ann_ty(n)
    if sup_ty(t) == 0:
        unsup("class member type " + t + " (" + ctx + ")")
    return t


# ── R38 G21：隐式字段（__init__/方法体里 self.x = v，类体无标注）──────────
# stage0 typecheck 语义（src/typecheck/stmt.cpp add_implicit_field +
# fieldtype.cpp R31 定型）：
#   * 写点 = 声明类自己方法里的 self.x = v（任意方法，检查序 = 方法声明序）；
#   * 类体无标注的字段类型由写点值类型定；R31 hint 可定型时字段在方法体检查
#     前按名字字典序预建（apply_field_hints），不可定型时按首写序追加；
#   * 外部写（o.x = v）会让该字段整条放弃定型 → 首写序。
# 本实现只建模可证明的形态，其余 fail-closed：写点类型互不相同 / 值类型推不出 /
# 空 list 字面量（类型洞要等使用点回填，未建模）/ None 初值。


def attr_self_name(tg: Node) -> str:
    # 赋值目标 self.<name> → name；其余（局部/全局/下标/其他属性）→ ""。
    if tg.kind != "BIN" or tg.head[0:11] != "Attribute(.":
        return ""
    if len(tg.kids) != 1:
        return ""
    b: Node = tg.kids[0]
    if b.kind == "LEAF" and b.head == "Name(self)":
        return tg.head[11:len(tg.head) - 1]
    return ""


def imp_ty_ok(ty: str) -> int:
    # hint_type_supported 的本子集镜像：标量/容器/local class 可跨轮定型。
    if ty == IR_INT or ty == IR_BOOL or ty == IR_STR or ty == IR_FLOAT:
        return 1
    if ty == "bytes" or ty == "u64" or ty == "big" or ty == "complex":
        return 1
    if ty_is_cls(ty) == 1:
        return 1
    if ty_is_list_ty(ty) == 1:
        return imp_ty_ok(list_inner_ty(ty))
    if ty_is_dict_ty(ty) == 1:
        ps: list[str] = ty_split_top(ty[5:len(ty) - 1])
        if len(ps) == 2:
            if imp_ty_ok(ps[0]) == 1 and imp_ty_ok(ps[1]) == 1:
                return 1
        return 0
    if ty_is_tuple_ty(ty) == 1:
        es: list[str] = tuple_elem_tys(ty)
        i: int = 0
        while i < len(es):
            if imp_ty_ok(es[i]) == 0:
                return 0
            i += 1
        return 1
    return 0


def imp_rhs_ty(n: Node, pn: list[str], pt: list[str], ci: Cls,
               cn: list[str], cty: list[str], ctx: str) -> str:
    # 隐式字段初值的静态类型（最小推断：常量/形参/已见 self 字段/类构造/列表字面量）。
    k: str = n.kind
    if k == "LEAF":
        h: str = n.head
        if h[0:5] == "Name(":
            nm: str = head_args(h)
            if nm == "True" or nm == "False":
                return IR_BOOL
            i: int = 0
            while i < len(pn):
                if pn[i] == nm:
                    if pt[i] == IR_NONE:
                        unsup("implicit field " + ctx + " = None (未知类型 join)")
                    return pt[i]
                i += 1
            unsup("implicit field " + ctx + " initializer name " + nm +
                  " (非形参/局部推断未建模)")
        if h[0:9] == "Constant(":
            inner: str = const_inner(h)
            if inner == "True" or inner == "False":
                return IR_BOOL
            if inner == "None":
                unsup("implicit field " + ctx + " = None (未知类型 join)")
            if node_has_label(n, "float") == 1:
                return IR_FLOAT
            if len(inner) > 0:
                c0: str = inner[0]
                if c0 == chr(34) or c0 == chr(39):
                    return IR_STR
            if len(inner) > 1 and inner[0] == "b":
                c1: str = inner[1]
                if c1 == chr(34) or c1 == chr(39):
                    return "bytes"
            if inner[0:4] == "big ":
                return "big"
            if len(inner) > 3 and inner[len(inner) - 3:] == "u64":
                return "u64"
            if inner.find(".") >= 0 or inner.find("e") >= 0:
                return IR_FLOAT
            return IR_INT
        unsup("implicit field " + ctx + " initializer leaf " + h)
    if k == "SEQ" and n.head == "List":
        if len(n.kids) == 0:
            # R39 G21：空 list 初值 = 元素类型洞，返回 "" 记成待回填；
            # 使用点（append 实参）证据唯一时回填 list[T]，否则 fail-closed。
            return ""
        et: str = imp_rhs_ty(n.kids[0], pn, pt, ci, cn, cty, ctx)
        i2: int = 1
        while i2 < len(n.kids):
            if imp_rhs_ty(n.kids[i2], pn, pt, ci, cn, cty, ctx) != et:
                unsup("implicit field " + ctx + " list elements differ in type")
            i2 += 1
        return "list[" + et + "]"
    if k == "SEQ" and n.head == "JoinedStr":
        return IR_STR
    if k == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1:
            if fk[0].kind == "LEAF" and fk[0].head[0:5] == "Name(":
                cnm: str = head_args(fk[0].head)
                if ty_is_cls(cnm) == 1:
                    return cnm
        unsup("implicit field " + ctx + " initializer call (非类构造未建模)")
    if k == "BIN" and n.head[0:11] == "Attribute(.":
        at: str = attr_self_name(n)
        if at != "":
            fi: int = cls_field_find(ci, at)
            if fi >= 0:
                return ci.field_tys[fi]
            i3: int = 0
            while i3 < len(cn):
                if cn[i3] == at:
                    return cty[i3]
                i3 += 1
        unsup("implicit field " + ctx + " initializer attribute (非已知 self 字段)")
    if k == "BIN" and n.head[0:6] == "BinOp(":
        op: str = head_args(n.head)
        lt: str = imp_rhs_ty(n.kids[0], pn, pt, ci, cn, cty, ctx)
        rt: str = imp_rhs_ty(n.kids[1], pn, pt, ci, cn, cty, ctx)
        if op == "+" and lt == IR_STR and rt == IR_STR:
            return IR_STR
        if is_num_ty(lt) == 1 and is_num_ty(rt) == 1:
            return arith_ty(lt, rt, op)
        unsup("implicit field " + ctx + " initializer binop " + op)
    unsup("implicit field " + ctx + " initializer kind " + k + " " + n.head)
    return ""


def imp_add_write(ci: Cls, names: list[str], tys: list[str], hint: list[int],
                  seq: list[int], nm: str, ty: str, ctx: str) -> None:
    if cls_field_find(ci, nm) >= 0:
        return
    if cls_method_find(ci, nm) >= 0:
        unsup("assignment to method " + ci.name + "." + nm)
    if ty == IR_NONE:
        unsup("implicit field " + ctx + " 写点类型为 None (未知 join)")
    i: int = 0
    while i < len(names):
        if names[i] == nm:
            # R39：空 list 洞（""）与具体写点共存时取具体类型（stage0 join
            # 口径 list[hole] ∪ list[T] = list[T]）；两个洞仍待使用点回填。
            if tys[i] == "" and ty != "":
                tys[i] = ty
                return
            if ty != "" and tys[i] != ty:
                unsup("implicit field " + ctx + " 写点类型不一致: " + tys[i] +
                      " / " + ty)
            return
        i += 1
    names.append(nm)
    tys.append(ty)
    hint.append(1)
    seq.append(len(names) - 1)


def imp_scan_stmts(stmts: list[Node], ci: Cls, pn: list[str], pt: list[str],
                   names: list[str], tys: list[str], hint: list[int],
                   seq: list[int]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                vty: str = ""
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg: Node = st.groups[j].kids[0]
                        at: str = attr_self_name(tg)
                        if at != "" and cls_field_find(ci, at) < 0:
                            if vty == "":
                                if cls_method_find(ci, at) >= 0:
                                    unsup("assignment to method " + ci.name +
                                          "." + at)
                                vty = imp_rhs_ty(grp(st, "value:")[0], pn, pt,
                                                 ci, names, tys,
                                                 ci.name + "." + at)
                            imp_add_write(ci, names, tys, hint, seq, at, vty,
                                          ci.name + "." + at)
                    j += 1
            elif h == "AnnAssign":
                at2: str = attr_self_name(grp(st, "target:")[0])
                if at2 != "" and cls_field_find(ci, at2) < 0 and cls_method_find(ci, at2) < 0:
                    ty2: str = ann_ty(grp(st, "annotation:")[0])
                    if sup_ty(ty2) == 0:
                        unsup("implicit field " + ci.name + "." + at2 +
                              " annotation " + ty2)
                    imp_add_write(ci, names, tys, hint, seq, at2, ty2,
                                  ci.name + "." + at2)
            elif h == "AugAssign":
                at3: str = attr_self_name(grp(st, "target:")[0])
                if at3 != "" and cls_field_find(ci, at3) < 0:
                    found3: int = 0
                    j3: int = 0
                    while j3 < len(names):
                        if names[j3] == at3:
                            found3 = 1
                        j3 += 1
                    if found3 == 0:
                        unsup("implicit field " + ci.name + "." + at3 +
                              " 首写是 AugAssign (读点类型未建模)")
        if k == "FUNCDEF":
            i += 1
            continue
        j2: int = 0
        while j2 < len(st.groups):
            lab: str = st.groups[j2].label
            if lab == "body:" or lab == "orelse:":
                imp_scan_stmts(st.groups[j2].kids, ci, pn, pt, names, tys,
                               hint, seq)
            j2 += 1
        i += 1


def imp_mark_ext_target(kids: list[Node], out: list[str]) -> None:
    i: int = 0
    while i < len(kids):
        t: Node = kids[i]
        if t.kind == "BIN" and t.head[0:11] == "Attribute(.":
            b: Node = t.kids[0]
            if not (b.kind == "LEAF" and b.head == "Name(self)"):
                out.append(t.head[11:len(t.head) - 1])
        elif t.kind == "SEQ" or (t.kind == "BIN" and t.head == "Tuple"):
            imp_mark_ext_target(t.kids, out)
        i += 1


def imp_collect_ext(stmts: list[Node], out: list[str]) -> None:
    # 全模块外部字段写（接收者不是字面 self）→ stage0 记 bad，放弃定型。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        imp_mark_ext_target(st.groups[j].kids, out)
                    j += 1
            elif h == "AnnAssign":
                imp_mark_ext_target(grp(st, "target:"), out)
            elif h == "AugAssign":
                imp_mark_ext_target(grp(st, "target:"), out)
        if k == "FUNCDEF" or k == "CLASSDEF":
            j2: int = 0
            while j2 < len(st.groups):
                if st.groups[j2].label == "body:":
                    imp_collect_ext(st.groups[j2].kids, out)
                j2 += 1
        elif k == "IF" or k == "WHILE" or k == "FOR" or k == "TRY" or k == "WITH":
            j3: int = 0
            while j3 < len(st.groups):
                lab3: str = st.groups[j3].label
                if lab3 == "body:" or lab3 == "orelse:":
                    imp_collect_ext(st.groups[j3].kids, out)
                j3 += 1
        i += 1


def imp_name_in(ns: list[str], nm: str) -> int:
    i: int = 0
    while i < len(ns):
        if ns[i] == nm:
            return 1
        i += 1
    return 0


def imp_sort_names(ns: list[str]) -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(ns):
        j: int = 0
        while j < len(out) and out[j] < ns[i]:
            j += 1
        out.append("")
        k: int = len(out) - 1
        while k > j:
            out[k] = out[k - 1]
            k -= 1
        out[j] = ns[i]
        i += 1
    return out


def imp_scan_class(ci: Cls, ext: list[str]) -> None:
    # 第一遍（准备）：收集写点证据。空 list 初值记成「类型洞」（ty=""），
    # 等 imp_infer_holes 从使用点回填后，再由 imp_layout_class 定稿布局。
    names: list[str] = []
    tys: list[str] = []
    hint: list[int] = []
    seq: list[int] = []
    j: int = 0
    while j < len(ci.method_defs):
        imp_scan_stmts(grp(ci.method_defs[j], "body:"), ci, ci.method_pnames[j],
                       ci.method_ptys[j], names, tys, hint, seq)
        j += 1
    if len(names) == 0:
        return
    i: int = 0
    while i < len(names):
        if tys[i] == "":
            hint[i] = 0
        elif imp_ty_ok(tys[i]) == 0:
            hint[i] = 0
        if imp_name_in(ext, names[i]) == 1:
            hint[i] = 0
        i += 1
    ci.imp_names = names
    ci.imp_tys = tys
    ci.imp_hint = hint
    ci.imp_seq = seq


def imp_layout_class(ci: Cls) -> None:
    names: list[str] = ci.imp_names
    if len(names) == 0:
        return
    tys: list[str] = ci.imp_tys
    hint: list[int] = ci.imp_hint
    seq: list[int] = ci.imp_seq
    # 布局：显式字段（已有）→ 可定型隐式字段（字典序）→ 不可定型（首写序）。
    hn: list[str] = []
    i: int = 0
    while i < len(names):
        if hint[i] == 1:
            hn.append(names[i])
        i += 1
    hn = imp_sort_names(hn)
    i = 0
    while i < len(hn):
        k: int = 0
        while names[k] != hn[i]:
            k += 1
        ci.fields.append(names[k])
        ci.field_tys.append(tys[k])
        i += 1
    i = 0
    while i < len(seq):
        k2: int = seq[i]
        if hint[k2] == 0:
            ci.fields.append(names[k2])
            ci.field_tys.append(tys[k2])
        i += 1

# ── R39 G21：隐式字段空 list 类型洞的使用点回填 ─────────────────────────
# stage0 typecheck 口径：`self.x = []` 初值类型是 list[fresh_hole]，使用点
# （append 实参 / 元素写点）原地填洞；R31 hint 迭代收敛后字段按可定型布局。
# 本实现是单遍静态近似：扫所有类方法与模块函数的方法体（维护局部名类型表），
# 取「元素使用点」（append 实参）的类型证据；证据唯一 → 回填 list[T]；
# 无证据 / 证据不一致（多态）→ fail-closed，绝不猜。
IMP_FN_NAMES: list[str] = []
IMP_FN_RETS: list[str] = []


def imp_init_fn_table(body: list[Node]) -> None:
    while len(IMP_FN_NAMES) > 0:
        IMP_FN_NAMES.pop()
    while len(IMP_FN_RETS) > 0:
        IMP_FN_RETS.pop()
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "FUNCDEF":
            IMP_FN_NAMES.append(head_args(st.head))
            IMP_FN_RETS.append(ret_ty(st))
        i += 1


def imp_cls_index(name: str) -> int:
    i: int = 0
    while i < len(CLASSES):
        if CLASSES[i].name == name:
            return i
        i += 1
    return -1


def imp_env_find(ns: list[str], nm: str) -> int:
    i: int = 0
    while i < len(ns):
        if ns[i] == nm:
            return i
        i += 1
    return -1


def imp_env_set(ns: list[str], ts: list[str], nm: str, ty: str) -> None:
    # 使用点扫描的局部名类型表：重复绑定同类型保持；不同类型/未知 → 记未知
    # （保守：后续证据不采信，宁可 fail-closed）。
    i: int = imp_env_find(ns, nm)
    if i < 0:
        ns.append(nm)
        ts.append(ty)
        return
    if ts[i] != ty:
        ts[i] = ""


def imp_use_call_ty(n: Node, pn: list[str], pt: list[str], ns: list[str],
                    ts: list[str]) -> str:
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return ""
    fn0: Node = fk[0]
    attr: str = ""
    bty: str = ""
    ci: int = -1
    mi: int = -1
    cnm: str = ""
    if fn0.kind == "BIN" and fn0.head[0:11] == "Attribute(.":
        attr = fn0.head[11:len(fn0.head) - 1]
        if is_sys_mod(fn0.kids[0]) == 1:
            return ""
        bty = imp_use_expr_ty(fn0.kids[0], pn, pt, ns, ts)
        if bty == IR_STR:
            if attr == "encode":
                return "bytes"
            return ""
        if bty == "bytes":
            if attr == "decode":
                return IR_STR
            return ""
        ci = imp_cls_index(bty)
        if ci < 0:
            return ""
        mi = cls_method_find(CLASSES[ci], attr)
        if mi < 0:
            return ""
        return CLASSES[ci].method_rets[mi]
    if fn0.kind != "LEAF" or fn0.head[0:5] != "Name(":
        return ""
    cnm = head_args(fn0.head)
    if imp_cls_index(cnm) >= 0:
        return cnm
    if cnm == "len" or cnm == "ord" or cnm == "int":
        return IR_INT
    if cnm == "float":
        return IR_FLOAT
    if cnm == "str" or cnm == "chr" or cnm == "repr" or cnm == "format":
        return IR_STR
    if cnm == "open":
        return IR_FILE
    if cnm == "list":
        args0: list[Node] = maybe_grp(n, "args:")
        if len(args0) == 1:
            at0: str = imp_use_expr_ty(args0[0], pn, pt, ns, ts)
            if at0 == IR_STR:
                return "list[str]"
            if ty_is_list_ty(at0) == 1:
                return at0
        return ""
    i: int = 0
    while i < len(IMP_FN_NAMES):
        if IMP_FN_NAMES[i] == cnm:
            return IMP_FN_RETS[i]
        i += 1
    return ""


def imp_use_expr_ty(n: Node, pn: list[str], pt: list[str], ns: list[str],
                    ts: list[str]) -> str:
    # 使用点扫描的最小静态类型（只服务「append 实参类型」证据；推不出返回 ""）。
    k: str = n.kind
    h: str = ""
    nm: str = ""
    i: int = 0
    inner: str = ""
    c0: str = ""
    c1: str = ""
    et: str = ""
    ti: str = ""
    op: str = ""
    lt: str = ""
    rt: str = ""
    bt: str = ""
    attr: str = ""
    bt2: str = ""
    op2: str = ""
    ot: str = ""
    t0: str = ""
    t1: str = ""
    t2: str = ""
    fi2: int = -1
    if k == "LEAF":
        h = n.head
        if h[0:5] == "Name(":
            nm = head_args(h)
            if nm == "True" or nm == "False":
                return IR_BOOL
            i = 0
            while i < len(pn):
                if pn[i] == nm:
                    return pt[i]
                i += 1
            i = imp_env_find(ns, nm)
            if i >= 0:
                return ts[i]
            return ""
        if h[0:9] == "Constant(":
            inner = const_inner(h)
            if inner == "True" or inner == "False":
                return IR_BOOL
            if inner == "None":
                return IR_NONE
            if node_has_label(n, "float") == 1:
                return IR_FLOAT
            if len(inner) > 0:
                c0 = inner[0]
                if c0 == chr(34) or c0 == chr(39):
                    return IR_STR
            if len(inner) > 1 and inner[0] == "b":
                c1 = inner[1]
                if c1 == chr(34) or c1 == chr(39):
                    return "bytes"
            if inner[0:4] == "big ":
                return "big"
            if len(inner) > 3 and inner[len(inner) - 3:] == "u64":
                return "u64"
            if inner.find(".") >= 0:
                return IR_FLOAT
            return IR_INT
        return ""
    if k == "SEQ" and n.head == "List":
        if len(n.kids) == 0:
            return ""
        et = imp_use_expr_ty(n.kids[0], pn, pt, ns, ts)
        if et == "":
            return ""
        i = 1
        while i < len(n.kids):
            ti = imp_use_expr_ty(n.kids[i], pn, pt, ns, ts)
            if ti == et:
                i += 1
                continue
            if (et == IR_INT and ti == IR_BOOL) or (et == IR_BOOL and ti == IR_INT):
                et = IR_INT
            else:
                return ""
            i += 1
        return "list[" + et + "]"
    if k == "SEQ" and n.head == "JoinedStr":
        return IR_STR
    if k == "CMP":
        return IR_BOOL
    if k == "CALL":
        return imp_use_call_ty(n, pn, pt, ns, ts)
    if k == "BIN":
        h = n.head
        if h[0:6] == "BinOp(":
            op = head_args(h)
            lt = imp_use_expr_ty(n.kids[0], pn, pt, ns, ts)
            rt = imp_use_expr_ty(n.kids[1], pn, pt, ns, ts)
            if op == "+" and lt == IR_STR and rt == IR_STR:
                return IR_STR
            if is_num_ty(lt) == 1 and is_num_ty(rt) == 1:
                return arith_ty(lt, rt, op)
            return ""
        if h == "Subscript":
            bt = imp_use_expr_ty(n.kids[0], pn, pt, ns, ts)
            if bt == IR_STR:
                return IR_STR
            if ty_is_list_ty(bt) == 1:
                return list_inner_ty(bt)
            return dict_val_ty(bt)
        if h[0:11] == "Attribute(.":
            attr = h[11:len(h) - 1]
            if is_sys_mod(n.kids[0]) == 1:
                if attr == "argv":
                    return "list[str]"
                if attr == "stdout" or attr == "stderr" or attr == "stdin":
                    return IR_FILE
                return ""
            bt2 = imp_use_expr_ty(n.kids[0], pn, pt, ns, ts)
            i = imp_cls_index(bt2)
            if i < 0:
                return ""
            fi2 = cls_field_find(CLASSES[i], attr)
            if fi2 < 0:
                return ""
            return CLASSES[i].field_tys[fi2]
        if h[0:8] == "UnaryOp(":
            op2 = head_args(h)
            if op2 == "not":
                return IR_BOOL
            ot = imp_use_expr_ty(n.kids[0], pn, pt, ns, ts)
            if op2 == "-":
                if ot == IR_FLOAT:
                    return IR_FLOAT
                if is_num_ty(ot) == 1:
                    return IR_INT
                return ""
            if op2 == "~":
                if is_num_ty(ot) == 1:
                    return IR_INT
                return ""
            return ""
        if h[0:7] == "BoolOp(":
            t0 = imp_use_expr_ty(n.kids[0], pn, pt, ns, ts)
            if t0 != IR_INT and t0 != IR_BOOL and t0 != IR_STR and t0 != IR_FLOAT:
                return ""
            i = 1
            while i < len(n.kids):
                ti = imp_use_expr_ty(n.kids[i], pn, pt, ns, ts)
                if ti == t0:
                    i += 1
                    continue
                if (ti == IR_INT or ti == IR_BOOL) and (t0 == IR_INT or t0 == IR_BOOL):
                    t0 = IR_INT
                else:
                    return ""
                i += 1
            return t0
        return ""
    if k == "LABELED" and n.head == "IfExp":
        t1 = imp_use_expr_ty(grp(n, "body:")[0], pn, pt, ns, ts)
        t2 = imp_use_expr_ty(grp(n, "orelse:")[0], pn, pt, ns, ts)
        if t1 == t2:
            return t1
        if (t1 == IR_INT or t1 == IR_BOOL) and (t2 == IR_INT or t2 == IR_BOOL):
            return IR_INT
        return ""
    return ""


def imp_body_label(lab: str) -> int:
    if lab == "body:" or lab == "orelse:" or lab == "finally:":
        return 1
    if len(lab) > 7 and lab[0:7] == "except ":
        return 1
    return 0


def imp_hole_find(bty: str, fname: str, hci: list[int], hfi: list[int]) -> int:
    ci_i: int = imp_cls_index(bty)
    if ci_i < 0:
        return -1
    j: int = 0
    while j < len(CLASSES[ci_i].imp_names):
        if CLASSES[ci_i].imp_names[j] == fname and CLASSES[ci_i].imp_tys[j] == "":
            h: int = 0
            while h < len(hci):
                if hci[h] == ci_i and hfi[h] == j:
                    return h
                h += 1
            return -1
        j += 1
    return -1


def imp_hole_note(cand: list[str], multi: list[int], h: int, ty: str) -> None:
    if ty == "":
        return
    if ty == IR_NONE:
        multi[h] = 1
        return
    if cand[h] == "":
        cand[h] = ty
        return
    if cand[h] != ty:
        multi[h] = 1


def imp_hole_walk(n: Node, pn: list[str], pt: list[str], ns: list[str],
                  ts: list[str], hci: list[int], hfi: list[int],
                  cand: list[str], multi: list[int]) -> None:
    k: str = n.kind
    fk: list[Node] = []
    at: str = ""
    recv: Node = Node()
    fnm: str = ""
    bty: str = ""
    hi: int = -1
    args: list[Node] = []
    aty: str = ""
    i: int = 0
    j: int = 0
    if k == "CALL":
        fk = maybe_grp(n, "func:")
        if len(fk) == 1 and fk[0].kind == "BIN" and fk[0].head[0:11] == "Attribute(.":
            at = fk[0].head[11:len(fk[0].head) - 1]
            if at == "append":
                recv = fk[0].kids[0]
                if recv.kind == "BIN" and recv.head[0:11] == "Attribute(.":
                    fnm = recv.head[11:len(recv.head) - 1]
                    bty = imp_use_expr_ty(recv.kids[0], pn, pt, ns, ts)
                    hi = imp_hole_find(bty, fnm, hci, hfi)
                    if hi >= 0:
                        args = maybe_grp(n, "args:")
                        if len(args) == 1:
                            aty = imp_use_expr_ty(args[0], pn, pt, ns, ts)
                            imp_hole_note(cand, multi, hi, aty)
    i = 0
    while i < len(n.groups):
        if imp_body_label(n.groups[i].label) == 0:
            j = 0
            while j < len(n.groups[i].kids):
                imp_hole_walk(n.groups[i].kids[j], pn, pt, ns, ts, hci, hfi,
                              cand, multi)
                j += 1
        i += 1
    i = 0
    while i < len(n.kids):
        imp_hole_walk(n.kids[i], pn, pt, ns, ts, hci, hfi, cand, multi)
        i += 1


def imp_hole_scan_stmts(stmts: list[Node], pn: list[str], pt: list[str],
                        ns: list[str], ts: list[str], hci: list[int],
                        hfi: list[int], cand: list[str],
                        multi: list[int], top: int) -> None:
    # top=1：模块顶层语句（使用全局名类型表；函数/类体由调用方另行扫描）。
    i: int = 0
    j: int = 0
    j2: int = 0
    st: Node = Node()
    k: str = ""
    h: str = ""
    tg: Node = Node()
    ag: list[Node] = []
    ty0: str = ""
    vals: list[Node] = []
    vty: str = ""
    tg2: Node = Node()
    ig: list[Node] = []
    tty: str = ""
    ity: str = ""
    tgs: list[Node] = []
    while i < len(stmts):
        st = stmts[i]
        k = st.kind
        if top == 1 and (k == "FUNCDEF" or k == "CLASSDEF"):
            i += 1
            continue
        if k == "LABELED":
            h = st.head
            if h == "AnnAssign":
                tg = grp(st, "target:")[0]
                if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
                    ag = maybe_grp(st, "annotation:")
                    ty0 = ""
                    if len(ag) == 1:
                        ty0 = ann_ty(ag[0])
                    imp_env_set(ns, ts, head_args(tg.head), ty0)
            elif h == "Assign":
                vals = grp(st, "value:")
                vty = imp_use_expr_ty(vals[0], pn, pt, ns, ts)
                j = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg2 = st.groups[j].kids[0]
                        if tg2.kind == "LEAF" and tg2.head[0:5] == "Name(":
                            imp_env_set(ns, ts, head_args(tg2.head), vty)
                    j += 1
        elif k == "FOR":
            ig = maybe_grp(st, "iter:")
            tty = ""
            if len(ig) == 1:
                ity = imp_use_expr_ty(ig[0], pn, pt, ns, ts)
                if ity == IR_STR:
                    tty = IR_STR
                else:
                    tty = container_elem_ty(ity)
            tgs = maybe_grp(st, "target:")
            if len(tgs) == 1 and tgs[0].kind == "LEAF" and tgs[0].head[0:5] == "Name(":
                imp_env_set(ns, ts, head_args(tgs[0].head), tty)
        imp_hole_walk(st, pn, pt, ns, ts, hci, hfi, cand, multi)
        j2 = 0
        while j2 < len(st.groups):
            if imp_body_label(st.groups[j2].label) == 1:
                imp_hole_scan_stmts(st.groups[j2].kids, pn, pt, ns, ts, hci,
                                    hfi, cand, multi, 0)
            j2 += 1
        i += 1


def imp_infer_holes(body: list[Node], ext: list[str]) -> None:
    # 空 list 隐式字段的类型洞回填：扫全模块使用点，单态证据唯一才回填。
    hci: list[int] = []
    hfi: list[int] = []
    cand: list[str] = []
    multi: list[int] = []
    i: int = 0
    j: int = 0
    ci: Cls = Cls(-1, "")
    ns: list[str] = []
    ts: list[str] = []
    st: Node = Node()
    ns2: list[str] = []
    ts2: list[str] = []
    h: int = 0
    ci2: Cls = Cls(-1, "")
    j2: int = 0
    nm: str = ""
    ctx: str = ""
    while i < len(CLASSES):
        j = 0
        while j < len(CLASSES[i].imp_tys):
            if CLASSES[i].imp_tys[j] == "":
                hci.append(i)
                hfi.append(j)
                cand.append("")
                multi.append(0)
            j += 1
        i += 1
    if len(hci) == 0:
        return
    imp_init_fn_table(body)
    i = 0
    while i < len(CLASSES):
        ci = CLASSES[i]
        j = 0
        while j < len(ci.method_defs):
            ns = []
            ts = []
            imp_hole_scan_stmts(grp(ci.method_defs[j], "body:"),
                                ci.method_pnames[j], ci.method_ptys[j],
                                ns, ts, hci, hfi, cand, multi, 0)
            j += 1
        i += 1
    i = 0
    while i < len(body):
        st = body[i]
        if st.kind == "FUNCDEF":
            ns2 = []
            ts2 = []
            imp_hole_scan_stmts(grp(st, "body:"), arg_pos_params(st),
                                arg_pos_types(st), ns2, ts2, hci, hfi,
                                cand, multi, 0)
        i += 1
    ns3: list[str] = []
    ts3: list[str] = []
    imp_hole_scan_stmts(body, [], [], ns3, ts3, hci, hfi, cand, multi, 1)
    h = 0
    while h < len(hci):
        ci2 = CLASSES[hci[h]]
        j2 = hfi[h]
        nm = ci2.imp_names[j2]
        ctx = "implicit field " + ci2.name + "." + nm + " = []"
        if multi[h] == 1:
            unsup(ctx + " 类型洞多态（使用点元素类型不一致，fail-closed）")
        if cand[h] == "":
            unsup(ctx + " 类型洞无使用点证据（append/元素使用未建模，fail-closed）")
        if imp_ty_ok(cand[h]) == 0:
            unsup(ctx + " 类型洞元素类型不支持: " + cand[h])
        ci2.imp_tys[j2] = "list[" + cand[h] + "]"
        if imp_name_in(ext, nm) == 1:
            ci2.imp_hint[j2] = 0
        else:
            ci2.imp_hint[j2] = 1
        h += 1


def prescan_classes(body: list[Node]) -> None:
    # 第一遍：类名（字段/返回注解可能引用另一个类，先有全表）。
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "CLASSDEF":
            nm: str = head_args(st.head)
            j: int = 0
            while j < len(CLASS_TYS):
                if CLASS_TYS[j] == nm:
                    unsup("duplicate class " + nm)
                j += 1
            CLASS_TYS.append(nm)
        i += 1
    # 第二遍：类体（字段/方法签名/方法槽）。
    i = 0
    while i < len(body):
        st = body[i]
        if st.kind != "CLASSDEF":
            i += 1
            continue
        ci: Cls = Cls(len(CLASSES), head_args(st.head))
        if len(st.kids) > 0:
            unsup("class inheritance")
        if len(st.dec_exprs) > 0:
            unsup("class decorator")
        bs: list[Node] = grp(st, "body:")
        j = 0
        while j < len(bs):
            b: Node = bs[j]
            if b.kind == "LABELED" and b.head == "AnnAssign":
                if len(maybe_grp(b, "value:")) > 0:
                    unsup("field default value")
                tg: Node = grp(b, "target:")[0]
                if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
                    unsup("field target")
                fname: str = head_args(tg.head)
                fty: str = cls_ann_ty(grp(b, "annotation:")[0],
                                      "field " + ci.name + "." + fname)
                ci.fields.append(fname)
                ci.field_tys.append(fty)
            elif b.kind == "FUNCDEF":
                mn: str = head_args(b.head)
                if len(b.defaults) > 0 or len(b.kw_defaults) > 0:
                    unsup("method default parameter value")
                if b.head.find(" async") >= 0:
                    unsup("async method")
                if len(b.dec_exprs) > 0:
                    unsup("method decorator")
                pn: list[str] = arg_pos_params(b)
                if len(pn) < 1:
                    unsup("method without self")
                pt: list[str] = []
                k: int = 0
                while k < len(b.args_info):
                    a: ArgRec = b.args_info[k]
                    if k == 0:
                        pt.append(ci.name)
                    else:
                        pt.append(cls_ann_ty(a.ann, "param " + ci.name + "." +
                                             mn + "." + pn[k]))
                    k += 1
                rt: str = ret_ty(b)
                if rt != IR_NONE and sup_ty(rt) == 0:
                    unsup("method return type " + rt + " (" + ci.name + "." + mn + ")")
                ci.methods.append(mn)
                ci.method_defs.append(b)
                ci.method_pnames.append(pn)
                ci.method_ptys.append(pt)
                ci.method_rets.append(rt)
                ci.method_slots.append(slot_for(mn))
                ci.method_fidx.append(-1)
                if mn == "__init__":
                    ci.init_slot = ci.method_slots[len(ci.method_slots) - 1]
                    ci.init_pnames = []
                    ci.init_ptys = []
                    k = 1
                    while k < len(pn):
                        ci.init_pnames.append(pn[k])
                        ci.init_ptys.append(pt[k])
                        k += 1
            elif b.kind == "LEAF" and b.head == "Pass":
                pass
            else:
                unsup("class body statement")
            j += 1
        if cls_node_used_list(body, ci.name) == 0:
            unsup("class " + ci.name + " is never constructed (need_class_obj 未建模)")
        CLASSES.append(ci)
        i += 1
    # R38 G21：隐式字段补齐（显式字段/方法签名已就绪，按 stage0 定型序布局）。
    ext: list[str] = []
    imp_collect_ext(body, ext)
    i = 0
    while i < len(CLASSES):
        imp_scan_class(CLASSES[i], ext)
        i += 1
    # R39 G21：空 list 隐式字段的类型洞使用点回填（单态；多态/无证据 fail-closed），
    # 回填完成后再按 stage0 定型序定稿布局。
    imp_infer_holes(body, ext)
    i = 0
    while i < len(CLASSES):
        imp_layout_class(CLASSES[i])
        i += 1
    # 第三遍：vtable 尺寸 = 模块内方法名（首现）总数；空槽 -1。
    i = 0
    while i < len(CLASSES):
        nslots: int = len(SLOT_NAMES)
        j = 0
        while j < nslots:
            CLASSES[i].vtable.append(-1)
            j += 1
        i += 1

# ── 表达式类型推断（最小：int/bool/None/函数）──────────────────────────
def const_inner(h: str) -> str:
    return h[9:len(h) - 1]


def node_has_label(n: Node, lab: str) -> int:
    # parser.py 用 labels 给 float 字面量打标记（dump 不读 labels，ast 不变）。
    i: int = 0
    while i < len(n.labels):
        if n.labels[i] == lab:
            return 1
        i += 1
    return 0


def list_elem_ty(m: IrMod, env: Env, n: Node) -> str:
    # list 字面量的元素类型：int/bool 归一为 int，出现 float 则整体 float
    # （stage0 的 usual arithmetic conversions）；str 与数值混用 typecheck 已拒。
    et: str = IR_INT
    if len(n.kids) > 0:
        et = expr_type(m, env, n.kids[0])
        if et != IR_INT and et != IR_STR and et != IR_BOOL and et != IR_FLOAT:
            # R37：list[类] / list[dict[...]] 字面量（前端 [kid] / [d]）。
            if ty_is_cls(et) != 1 and ty_is_list_ty(et) != 1 and ty_is_dict_ty(et) != 1 and ty_is_tuple_ty(et) != 1:
                unsup("list literal element type " + et)
    i: int = 0
    while i < len(n.kids):
        ti: str = expr_type(m, env, n.kids[i])
        if ti != et:
            if et == IR_FLOAT or ti == IR_FLOAT:
                if et == IR_BOOL or ti == IR_BOOL:
                    unsup("list literal bool/float mix")
                et = IR_FLOAT
            elif (et == IR_INT and ti == IR_BOOL) or (et == IR_BOOL and ti == IR_INT):
                et = IR_INT
            else:
                unsup("list literal element type mismatch")
        i += 1
    return et


def dict_val_ty(ty: str) -> str:
    # "dict[str, int]" -> "int"（value 类型）；非 dict 返回空串。
    if ty[0:5] != "dict[":
        return ""
    cpos: int = ty.find(",")
    if cpos < 0:
        return ""
    return ty[cpos + 2:len(ty) - 1]


def key_kind_of(t: str) -> int:
    # 哈希/比较类别：0 int/bool，1 str，2 float，3 其他（按机器字）。
    if t == IR_INT or t == IR_BOOL:
        return 0
    if t == IR_STR:
        return 1
    if t == IR_FLOAT:
        return 2
    return 3


def own_kind_of(t: str) -> int:
    if is_heap(t) == 1:
        return 1
    return 0


def dict_literal_ty(m: IrMod, env: Env, n: Node) -> str:
    # dict 字面量的静态类型：空 dict 取期望类型（注解），非空按首元素推断。
    ks: list[Node] = grp_all(n, "key:")
    vs: list[Node] = grp_all(n, "value:")
    if len(ks) == 0:
        if m.expect[0:5] == "dict[":
            return m.expect
        unsup("empty dict without annotation")
    kt: str = expr_type(m, env, ks[0])
    vt: str = expr_type(m, env, vs[0])
    if kt == IR_BOOL:
        kt = IR_INT
    if vt == IR_BOOL:
        vt = IR_INT
    if kt != IR_STR and kt != IR_INT:
        unsup("dict key type " + kt)
    # R38 heapval：值面放宽到堆类型（dict[str, 类] / list[...] / dict[...]）。
    # 元素表达式本身仍由 gen_expr fail-closed。
    if vt != IR_INT and vt != IR_STR and vt != IR_FLOAT and is_heap(vt) == 0:
        unsup("dict value type " + vt)
    return "dict[" + kt + ", " + vt + "]"


def is_sys_mod(n: Node) -> int:
    # `import sys` 只是名字声明；`sys.xxx` 在 AST 里是 Attribute(.xxx) + Name(sys)。
    if n.kind == "LEAF" and n.head == "Name(sys)":
        return 1
    return 0


def is_slice_node(n: Node) -> int:
    # parser.parse_subscript_slice 产出的切片节点：LABELED/Slice + lower:/upper:/step: 组。
    if n.kind == "LABELED" and n.head == "Slice":
        return 1
    return 0


def slice_bound(m: IrMod, f: IrFn, env: Env, sl: Node, lab: str) -> int:
    # stage0 lower_subscript 的 bound()：缺省端点发 const.int INT64_MIN 哨兵，
    # 显式端点先求值再 coerce 到 int。
    ns: list[Node] = maybe_grp(sl, lab)
    if len(ns) == 0:
        return e_const_int(m, f, INT64_MIN_V)
    v: int = gen_expr(m, f, env, ns[0])
    return coerce(m, f, v, expr_type(m, env, ns[0]), IR_INT)


def expr_type(m: IrMod, env: Env, n: Node) -> str:
    k: str = n.kind
    if k == "LEAF":
        h: str = n.head
        if h[0:5] == "Name(":
            nm: str = head_args(h)
            if nm == "True" or nm == "False":
                return IR_BOOL
            vi: int = env.find(nm)
            if vi >= 0:
                return env.tys[vi]
            gi: int = gfind(m, nm)
            if gi >= 0:
                return m.globals_t[gi]
            unsup("unknown name " + nm)
        if h[0:9] == "Constant(":
            inner: str = const_inner(h)
            if inner == "True" or inner == "False":
                return IR_BOOL
            if inner == "None":
                return IR_NONE
            if node_has_label(n, "float") == 1:
                return IR_FLOAT
            if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
                return IR_STR
            if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
                return "bytes"
            if inner[0:4] == "big ":
                return "big"
            if len(inner) > 3 and inner[len(inner) - 3:] == "u64":
                return "u64"
            if inner.find(".") >= 0 or inner.find("e") >= 0:
                unsup("float constant")
            return IR_INT
        unsup("expr leaf " + h)
    if k == "BIN":
        h = n.head
        if h[0:6] == "BinOp(":
            op: str = head_args(h)
            lt: str = expr_type(m, env, n.kids[0])
            rt: str = expr_type(m, env, n.kids[1])
            if op == "+" and lt == IR_STR and rt == IR_STR:
                return IR_STR
            if is_num_ty(lt) == 0 or is_num_ty(rt) == 0:
                unsup("binary op " + op + " on non-int")
            if op == "&" or op == "|" or op == "^" or op == "<<" or op == ">>":
                if is_fp_ty_l(lt) == 1 or is_fp_ty_l(rt) == 1:
                    unsup("bitwise op on float")
                # G9：位运算的 u64 语义（stage0 int_fixed）：& | ^ 任一侧 u64 则
                # 结果 u64（int 侧隐式 convert）；<< >> 结果跟随左操作数类型。
                if op == "&" or op == "|" or op == "^":
                    if lt == "u64" or rt == "u64":
                        return "u64"
                elif lt == "u64":
                    return "u64"
                return IR_INT
            # bool 是 int 的子类型：stage0 的 bin.add 直接吃 bool vreg。
            return arith_ty(lt, rt, op)
        if h == "Subscript":
            bt: str = expr_type(m, env, n.kids[0])
            if is_slice_node(n.kids[1]) == 1:
                # str 切片返回 str；list 切片返回同类型 list（stage0 对
                # List 类型发 pa_list_slice，返回类型就是容器基因类型）。
                if bt == IR_STR:
                    return IR_STR
                if ty_is_list_ty(bt) == 1:
                    return bt
                unsup("slice of " + bt)
            if bt == IR_STR:
                # str 下标返回单字符 str（新的堆串）。
                it0: str = expr_type(m, env, n.kids[1])
                if it0 != IR_INT and it0 != IR_BOOL:
                    unsup("str index type " + it0)
                return IR_STR
            if ty_is_tuple_ty(bt) == 1:
                # tuple 下标：元素类型取注解序号（stage0 index.get.unchecked）。
                idxn: Node = n.kids[1]
                if idxn.kind != "LEAF" or idxn.head[0:9] != "Constant(":
                    unsup("tuple index must be constant")
                iv: int = int(const_inner(idxn.head))
                ets0: list[str] = tuple_elem_tys(bt)
                if iv < 0 or iv >= len(ets0):
                    unsup("tuple index out of range")
                return ets0[iv]
            # R37 G11：dict 下标读的值类型来自 dict[K, V] 注解。
            if dict_key_ty(bt) != "":
                return dict_val_ty(bt)
            it: str = expr_type(m, env, n.kids[1])
            if it != IR_INT:
                unsup("subscript index type " + it)
            et: str = container_elem_ty(bt)
            if et == "":
                unsup("subscript base type " + bt)
            return et
        if h[0:11] == "Attribute(.":
            attr: str = h[11:len(h) - 1]
            if is_sys_mod(n.kids[0]) == 1:
                if attr == "argv":
                    return "list[str]"
                if attr == "stdout" or attr == "stderr" or attr == "stdin":
                    return IR_FILE
                unsup("sys." + attr)
            bt2: str = expr_type(m, env, n.kids[0])
            ci2: int = cls_find(bt2)
            if ci2 < 0:
                unsup("attribute on " + bt2)
            fi2: int = cls_field_find(CLASSES[ci2], attr)
            if fi2 < 0:
                unsup("attribute ." + attr + " is not a field")
            return CLASSES[ci2].field_tys[fi2]
        if h[0:8] == "UnaryOp(":
            op = head_args(h)
            ot: str = expr_type(m, env, n.kids[0])
            if op == "-":
                if ot == IR_FLOAT:
                    return IR_FLOAT
                if ot != IR_INT and ot != IR_BOOL:
                    unsup("unary - on non-int")
                return IR_INT
            if op == "not":
                return IR_BOOL
            if op == "~":
                if ot != IR_INT and ot != IR_BOOL:
                    unsup("unary ~ on non-int")
                return IR_INT
            unsup("unary op " + op)
        if h[0:7] == "BoolOp(":
            t0: str = expr_type(m, env, n.kids[0])
            # 值语义 BoolOp：结果类型是各操作数的 join。int/bool 混用 → int；
            # 同类型 str/float 原样；其它混用（int|float 的 unknown 槽 + 浮点
            # 装箱、str|int 等）不在本子集 —— fail-closed。
            if t0 != IR_INT and t0 != IR_BOOL and t0 != IR_STR and t0 != IR_FLOAT:
                unsup("boolop on " + t0)
            joined: str = t0
            i: int = 1
            while i < len(n.kids):
                ti: str = expr_type(m, env, n.kids[i])
                if ti != IR_INT and ti != IR_BOOL and ti != IR_STR and ti != IR_FLOAT:
                    unsup("boolop on " + ti)
                if ti == t0:
                    i += 1
                    continue
                if (ti == IR_INT or ti == IR_BOOL) and (t0 == IR_INT or t0 == IR_BOOL):
                    joined = IR_INT
                else:
                    unsup("boolop operand types differ")
                i += 1
            return joined
        unsup("expr bin " + h)
    if k == "CMP":
        if len(n.labels) != 1 or len(n.kids) != 2:
            unsup("chained comparison")
        return IR_BOOL
    if k == "CALL":
        fk: list[Node] = grp(n, "func:")
        if len(fk) != 1:
            unsup("call func shape")
        fn0: Node = fk[0]
        if fn0.kind == "BIN" and fn0.head[0:11] == "Attribute(.":
            attr0: str = method_attr_name(fn0)
            if is_sys_mod(fn0.kids[0]) == 1:
                if attr0 == "exit":
                    return IR_NONE
                unsup("sys." + attr0 + "()")
            bty0: str = expr_type(m, env, fn0.kids[0])
            if bty0 == IR_FILE:
                if attr0 == "write":
                    return IR_INT
                # R38 G8：read/readline 返回新串；close/flush 返回 None。
                if attr0 == "read" or attr0 == "readline":
                    return IR_STR
                if attr0 == "close" or attr0 == "flush":
                    return IR_NONE
                unsup("file method ." + attr0)
            if bty0 == "bytes" and attr0 == "decode":
                return IR_STR
            if bty0 == "bytes":
                unsup("bytes method ." + attr0)
            if bty0 == IR_STR and attr0 == "encode":
                return "bytes"
            ci0: int = cls_find(bty0)
            if ci0 >= 0:
                mi0: int = cls_method_find(CLASSES[ci0], attr0)
                if mi0 < 0:
                    unsup("class method ." + attr0)
                return CLASSES[ci0].method_rets[mi0]
            return method_ret_ty(m, env, attr0, expr_type(m, env, fn0.kids[0]))
        if fn0.kind == "LEAF" and fn0.head[0:5] == "Name(":
            cnm: str = head_args(fn0.head)
            if cls_find(cnm) >= 0:
                return cnm
            if cnm == "print":
                return IR_NONE
            if cnm == "len" or cnm == "len_bytes":
                return IR_INT
            if cnm == "int":
                return IR_INT
            if cnm == "float":
                return IR_FLOAT
            if cnm == "cast_u64":
                return "u64"
            # R39 G1：cast_i64 是 cast_u64 的符号版（同宽重解释/截断），结果 IR 类型恒 int。
            if cnm == "cast_i64":
                return IR_INT
            if cnm == "bytes":
                return "bytes"
            if cnm == "abs":
                ab0: list[Node] = maybe_grp(n, "args:")
                if len(ab0) != 1:
                    unsup("abs argument count")
                if expr_type(m, env, ab0[0]) == IR_FLOAT:
                    return IR_FLOAT
                return IR_INT
            if cnm == "round":
                rb0: list[Node] = maybe_grp(n, "args:")
                if len(rb0) == 0 or len(rb0) > 2:
                    unsup("round argument count")
                if expr_type(m, env, rb0[0]) != IR_FLOAT:
                    unsup("round on non-float")
                if len(rb0) == 1:
                    return IR_INT
                return IR_FLOAT
            if cnm == "str":
                return IR_STR
            if cnm == "sum":
                return IR_INT
            if cnm == "sorted":
                return "list[int]"
            if cnm == "repr":
                return IR_STR
            if cnm == "format":
                return IR_STR
            if cnm == "ord":
                return IR_INT
            if cnm == "chr":
                return IR_STR
            # R38 G8：open() 返回 file 堆对象（stage0 t_file()）。
            if cnm == "open":
                return IR_FILE
            # R39：list(x)：stage0 builtin list 的静态结果类型。
            # 空实参 list() 的 stage0 类型是 list[unknown]（typecheck 不给它
            # pending 标注类型，kind=3），本子集没有 unknown 类型 → fail-closed。
            if cnm == "list":
                lb0: list[Node] = maybe_grp(n, "args:")
                if len(lb0) == 0:
                    unsup("list() 空表（stage0 结果类型 list[unknown]）未建模")
                if len(lb0) != 1:
                    unsup("list argument count")
                lt0: str = expr_type(m, env, lb0[0])
                if lt0 == IR_STR:
                    return "list[str]"
                if ty_is_list_ty(lt0) == 1:
                    return lt0
                unsup("list(" + lt0 + ")")
            fi: int = fn_find(m, cnm)
            if fi > 0:
                return m.fn_rets[fi - 1]
            unsup("call to unknown function " + cnm)
        unsup("indirect call")
    if k == "SEQ" and n.head == "List":
        # R37 G17：空 list 字面量的元素类型取注解（期望类型），否则默认 int。
        if len(n.kids) == 0 and m.expect[0:5] == "list[":
            return m.expect
        return "list[" + list_elem_ty(m, env, n) + "]"
    if k == "SEQ" and n.head == "Tuple":
        # R37：tuple 字面量的推导类型（前端 ("文本", 下标) 返回）。
        if len(n.kids) == 0:
            unsup("empty tuple literal")
        txt: str = "tuple["
        i5: int = 0
        while i5 < len(n.kids):
            if i5 > 0:
                txt += ", "
            txt += expr_type(m, env, n.kids[i5])
            i5 += 1
        return txt + "]"
    if k == "SEQ" and n.head == "JoinedStr":
        return IR_STR
    if k == "LABELED" and n.head == "IfExp":
        return ifexp_join(expr_type(m, env, grp(n, "body:")[0]),
                          expr_type(m, env, grp(n, "orelse:")[0]))
    if k == "LABELED" and n.head == "Dict":
        return dict_literal_ty(m, env, n)
    unsup("expression kind " + k)
    return ""


# ── 表达式降级（返回 vreg）────────────────────────────────────────────
def gen_expr(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower_expr 入口：表达式节点行号 > 0 时改写 cur_line（单行语句里
    # 等于语句行；f-string 内嵌表达式由 gen_joined 临时设成 1）。
    if m.expr_line > 0:
        m.cur_line = m.expr_line
    k: str = n.kind
    if k == "LEAF":
        h: str = n.head
        if h[0:5] == "Name(":
            nm: str = head_args(h)
            if nm == "True":
                return e_const_bool(m, f, 1)
            if nm == "False":
                return e_const_bool(m, f, 0)
            s: int = fn_slot_find(f, nm)
            if s >= 0:
                return e_load_slot(m, f, s, f.slot_ty[s])
            gi: int = gfind(m, nm)
            if gi >= 0:
                return e_load_global(m, f, gi, m.globals_t[gi])
            unsup("unknown name " + nm)
        if h[0:9] == "Constant(":
            inner: str = const_inner(h)
            if inner == "True":
                return e_const_bool(m, f, 1)
            if inner == "False":
                return e_const_bool(m, f, 0)
            if inner == "None":
                return e_const_none(m, f)
            if node_has_label(n, "float") == 1:
                return e_const_float(m, f, float(n.ftext))
            if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
                txt: str = decode_str_inner(inner[1:len(inner) - 1])
                return e_const_str(m, f, intern_str(m, txt))
            if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
                return e_const_str_ty(m, f, intern_str(m, decode_bytes_inner(inner[2:len(inner) - 1])), "bytes")
            if inner[0:4] == "big ":
                # G10 后续：const.big 需要 .Lbig 常量池与 asm 侧大数编码。
                unsup("big constant literal")
            if len(inner) > 3 and inner[len(inner) - 3:] == "u64":
                return e_const_int_ty(m, f, parse_u64_text(inner[0:len(inner) - 3]), "u64")
            if inner.find(".") >= 0 or inner.find("e") >= 0:
                unsup("float constant")
            return e_const_int(m, f, int(inner))
        unsup("expr leaf " + h)
    if k == "BIN":
        h = n.head
        if h[0:6] == "BinOp(":
            return gen_binop(m, f, env, n)
        if h == "Subscript":
            bt: str = expr_type(m, env, n.kids[0])
            if is_slice_node(n.kids[1]) == 1:
                base0: int = gen_expr(m, f, env, n.kids[0])
                sl0: Node = n.kids[1]
                start0: int = slice_bound(m, f, env, sl0, "lower:")
                stop0: int = slice_bound(m, f, env, sl0, "upper:")
                step0: int = slice_bound(m, f, env, sl0, "step:")
                if bt != IR_STR and ty_is_list_ty(bt) == 1:
                    # R38 G1 值面：list 切片 → pa_list_slice，返回同基因 list；
                    # 与 stage0 同口径只 push_temp（不登记 fresh）。
                    lv0: int = e_call_rt(m, f, "pa_list_slice", bt,
                                         [base0, start0, stop0, step0])
                    rc_temp_push_borrowed(m, f, lv0)
                    return lv0
                if bt != IR_STR:
                    unsup("slice of " + bt)
                v0: int = e_call_rt(m, f, "pa_str_slice", IR_STR,
                                    [base0, start0, stop0, step0])
                # stage0 对 StrSlice 只 push_temp（不登记 fresh）：写槽走 retain。
                rc_temp_push_borrowed(m, f, v0)
                return v0
            if dict_key_ty(bt) != "":
                # R37 G11：dict 下标读 → pa_dict_get(base, key)，返回值是容器
                # 内借用（stage0 call_runtime DictGet 不 push_temp）；写槽/返回
                # 时按所有权补 rc_inc。
                ktyd: str = dict_key_ty(bt)
                base_d: int = gen_expr(m, f, env, n.kids[0])
                itd: str = expr_type(m, env, n.kids[1])
                idx_d: int = gen_expr(m, f, env, n.kids[1])
                idx_d = coerce(m, f, idx_d, itd, ktyd)
                return e_call_rt(m, f, "pa_dict_get", dict_val_ty(bt), [base_d, idx_d])
            base: int = gen_expr(m, f, env, n.kids[0])
            it5: str = expr_type(m, env, n.kids[1])
            idx: int = gen_expr(m, f, env, n.kids[1])
            idx = coerce(m, f, idx, it5, IR_INT)
            if bt == IR_STR:
                # 字符串下标产生新串：stage0 def_heap → push_temp + fresh。
                v1: int = e_index_get(m, f, base, idx, IR_STR)
                rc_temp_push(m, f, v1)
                return v1
            if ty_is_tuple_ty(bt) == 1:
                # R37：tuple 下标（stage0 index.get.unchecked，元素借自元组）。
                idxn2: Node = n.kids[1]
                if idxn2.kind != "LEAF" or idxn2.head[0:9] != "Constant(":
                    unsup("tuple index must be constant")
                iv2: int = int(const_inner(idxn2.head))
                ets2: list[str] = tuple_elem_tys(bt)
                if iv2 < 0 or iv2 >= len(ets2):
                    unsup("tuple index out of range")
                return e_index_get_unchecked(m, f, base, idx, ets2[iv2])
            et: str = container_elem_ty(bt)
            if et == "":
                unsup("subscript base type " + bt)
            return e_index_get(m, f, base, idx, et)
        if h[0:11] == "Attribute(.":
            attr: str = h[11:len(h) - 1]
            if is_sys_mod(n.kids[0]) == 1:
                if attr == "argv":
                    # 借用全局 argv 列表（不进临时栈）。
                    return e_call_rt(m, f, "pa_sys_argv", "list[str]", [])
                if attr == "stdout" or attr == "stderr" or attr == "stdin":
                    which: int = 1
                    if attr == "stderr":
                        which = 2
                    if attr == "stdin":
                        which = 0
                    wv: int = e_const_int(m, f, which)
                    return e_call_rt(m, f, "pa_sys_stream", IR_FILE, [wv])
                unsup("sys." + attr)
            bt3: str = expr_type(m, env, n.kids[0])
            ci3: int = cls_find(bt3)
            if ci3 < 0:
                unsup("attribute on " + bt3)
            fi3: int = cls_field_find(CLASSES[ci3], attr)
            if fi3 < 0:
                unsup("attribute ." + attr + " is not a field")
            base3: int = gen_expr(m, f, env, n.kids[0])
            return e_field_get(m, f, base3, 8 * (1 + fi3), CLASSES[ci3].field_tys[fi3])
        if h[0:8] == "UnaryOp(":
            op: str = head_args(h)
            if op == "-":
                v: int = gen_expr(m, f, env, n.kids[0])
                ot0: str = expr_type(m, env, n.kids[0])
                if ot0 == IR_FLOAT:
                    return e_un_neg(m, f, v, IR_FLOAT)
                return e_un_neg(m, f, v, IR_INT)
            if op == "~":
                v2: int = gen_expr(m, f, env, n.kids[0])
                ot2: str = expr_type(m, env, n.kids[0])
                if ot2 != IR_INT and ot2 != IR_BOOL:
                    unsup("unary ~ on non-int")
                return e_un_bitnot(m, f, v2)
            if op == "not":
                v3: int = gen_expr(m, f, env, n.kids[0])
                ot3: str = expr_type(m, env, n.kids[0])
                if ot3 != IR_INT and ot3 != IR_BOOL:
                    unsup("unary not on " + ot3)
                return e_un_not(m, f, v3)
            unsup("unary op " + op)
        if h[0:7] == "BoolOp(":
            return gen_boolop(m, f, env, n)
        unsup("expr bin " + h)
    if k == "CMP":
        return gen_compare(m, f, env, n)
    if k == "CALL":
        return gen_call(m, f, env, n)
    if k == "SEQ" and n.head == "List":
        et: str = list_elem_ty(m, env, n)
        if len(n.kids) == 0 and m.expect[0:5] == "list[":
            et = m.expect[5:len(m.expect) - 1]
        vals: list[int] = []
        fresh_vals: list[int] = []
        i4: int = 0
        while i4 < len(n.kids):
            ety4: str = expr_type(m, env, n.kids[i4])
            ev: int = gen_expr(m, f, env, n.kids[i4])
            ev = coerce(m, f, ev, ety4, et)
            if is_heap(et):
                # stage0 lower_list_like：fresh 元素先记下，容器构造完再 take
                # （直接 rc_temp_take，不调整 rc_pushes —— 语句水位保留）。
                if fresh_take(f, ev) == 1:
                    fresh_vals.append(ev)
                else:
                    rc_inc(m, f, ev)
            vals.append(ev)
            i4 += 1
        v: int = e_list_new(m, f, vals, "list[" + et + "]")
        rc_temp_push(m, f, v)
        i4 = 0
        while i4 < len(fresh_vals):
            rc_temp_take(m, f, fresh_vals[i4])
            i4 += 1
        return v
    if k == "SEQ" and n.head == "Tuple":
        # R37：tuple 字面量（元素先逐个求值；堆元素 retain，整体进临时栈）。
        if len(n.kids) == 0:
            unsup("empty tuple literal")
        tt: str = expr_type(m, env, n)
        ets3: list[str] = tuple_elem_tys(tt)
        tvals: list[int] = []
        tfresh: list[int] = []
        i6: int = 0
        while i6 < len(n.kids):
            ety6: str = expr_type(m, env, n.kids[i6])
            ev6: int = gen_expr(m, f, env, n.kids[i6])
            ev6 = coerce(m, f, ev6, ety6, ets3[i6])
            if is_heap(ets3[i6]):
                if fresh_take(f, ev6) == 1:
                    tfresh.append(ev6)
                else:
                    rc_inc(m, f, ev6)
            tvals.append(ev6)
            i6 += 1
        tv: int = e_tuple_new(m, f, tvals, tt)
        rc_temp_push(m, f, tv)
        i6 = 0
        while i6 < len(tfresh):
            rc_temp_take(m, f, tfresh[i6])
            i6 += 1
        return tv
    if k == "SEQ" and n.head == "JoinedStr":
        return gen_joined(m, f, env, n)
    if k == "LABELED" and n.head == "IfExp":
        return gen_ifexp(m, f, env, n)
    if k == "LABELED" and n.head == "Dict":
        return gen_dict_literal(m, f, env, n)
    unsup("expression kind " + k)
    return 0


def gen_dict_literal(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower_dict：pa_dict_new(hash_kind, key_own, val_own, hslot, eslot)
    # 后逐个 pa_dict_set；堆键/堆值先 retain_elem 一份引用。
    ty: str = expr_type(m, env, n)
    kt: str = dict_key_ty(ty)
    vt: str = dict_val_ty(ty)
    if kt == "" or vt == "":
        unsup("dict literal type")
    kk: int = e_const_int(m, f, key_kind_of(kt))
    ko: int = e_const_int(m, f, own_kind_of(kt))
    vo: int = e_const_int(m, f, own_kind_of(vt))
    hs: int = e_const_int(m, f, -1)
    es: int = e_const_int(m, f, -1)
    d: int = e_call_rt(m, f, "pa_dict_new", ty, [kk, ko, vo, hs, es])
    # stage0 lower_dict 用 push_temp（不是 def_heap）：写槽走 retain 而非 take。
    rc_temp_push_borrowed(m, f, d)
    ks: list[Node] = grp_all(n, "key:")
    vs: list[Node] = grp_all(n, "value:")
    i: int = 0
    while i < len(ks):
        k: int = gen_expr(m, f, env, ks[i])
        k = coerce(m, f, k, expr_type(m, env, ks[i]), kt)
        if is_heap(kt) == 1:
            retain_elem(m, f, k)
        v: int = gen_expr(m, f, env, vs[i])
        v = coerce(m, f, v, expr_type(m, env, vs[i]), vt)
        if is_heap(vt) == 1:
            retain_elem(m, f, v)
        e_call_rt_void(m, f, "pa_dict_set", [d, k, v])
        i += 1
    return d


def gen_binop(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    op: str = head_args(n.head)
    kind: str = ""
    if op == "+":
        kind = "add"
    elif op == "-":
        kind = "sub"
    elif op == "*":
        kind = "mul"
    elif op == "/":
        kind = "div"
    elif op == "//":
        kind = "floordiv"
    elif op == "%":
        kind = "mod"
    elif op == "**":
        kind = "pow"
    elif op == "&":
        kind = "and"
    elif op == "|":
        kind = "or"
    elif op == "^":
        kind = "xor"
    elif op == "<<":
        kind = "shl"
    elif op == ">>":
        kind = "shr"
    else:
        unsup("binary op " + op + " (IR 形态超出 asm.py 子集)")
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    if op == "+" and lt == IR_STR and rt == IR_STR:
        a1: int = gen_expr(m, f, env, n.kids[0])
        b1: int = gen_expr(m, f, env, n.kids[1])
        v1: int = e_bin_ty(m, f, "add", IR_STR, a1, b1)
        rc_temp_push(m, f, v1)
        return v1
    if is_num_ty(lt) == 0 or is_num_ty(rt) == 0:
        unsup("binary op " + op + " on non-int")
    rty: str = arith_ty(lt, rt, op)
    # stage0：两侧先求值，再按 AST 类型逐个 coerce 到结果类型（-O0 口径）。
    a: int = gen_expr(m, f, env, n.kids[0])
    b: int = gen_expr(m, f, env, n.kids[1])
    a = coerce(m, f, a, lt, rty)
    b = coerce(m, f, b, rt, rty)
    return e_bin_ty(m, f, kind, rty, a, b)


def gen_compare(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    if len(n.labels) != 1 or len(n.kids) != 2:
        unsup("chained comparison")
    op: str = n.labels[0]
    kind: str = ""
    if op == "<":
        kind = "lt"
    elif op == "<=":
        kind = "le"
    elif op == ">":
        kind = "gt"
    elif op == ">=":
        kind = "ge"
    elif op == "==":
        kind = "eq"
    elif op == "!=":
        kind = "ne"
    elif op == "in" or op == "not in":
        return gen_contains(m, f, env, n, op)
    else:
        unsup("comparison op " + op)
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    # R37 G12：str 比较（==/!=/< /<=/>/>=）在 IR 里仍是 cmp.*（操作数是 str），
    # 内容比较由后端（pa_str_eq / pa_str_cmp）完成；这里只放行类型。
    if lt == IR_STR or rt == IR_STR:
        if lt != IR_STR or rt != IR_STR:
            unsup("comparison str with " + lt + "/" + rt)
        a0: int = gen_expr(m, f, env, n.kids[0])
        b0: int = gen_expr(m, f, env, n.kids[1])
        return e_cmp(m, f, kind, a0, b0)
    if is_num_ty(lt) == 0 or is_num_ty(rt) == 0:
        unsup("comparison on non-int")
    cty: str = IR_INT
    if is_fp_ty_l(lt) == 1 or is_fp_ty_l(rt) == 1:
        cty = IR_FLOAT
    if lt == "u64" or rt == "u64":
        if lt != "u64" or rt != "u64":
            unsup("mixed u64/int comparison")
        cty = "u64"
    a: int = gen_expr(m, f, env, n.kids[0])
    b: int = gen_expr(m, f, env, n.kids[1])
    a = coerce(m, f, a, lt, cty)
    b = coerce(m, f, b, rt, cty)
    return e_cmp(m, f, kind, a, b)


def dict_key_ty(ty: str) -> str:
    # "dict[str, int]" -> "str"（key 类型）；非 dict 返回空串。
    if ty[0:5] != "dict[":
        return ""
    cpos: int = ty.find(",")
    if cpos < 0:
        return ""
    return ty[5:cpos]


def list_elem_ty_of(ty: str) -> str:
    # "list[int]" -> "int"；非 list 返回空串。
    if ty[0:5] != "list[":
        return ""
    return ty[5:len(ty) - 1]


def gen_contains(m: IrMod, f: IrFn, env: Env, n: Node, op: str) -> int:
    # stage0 lower Compare(In/NotIn)：先求左值再求右值，容器是右操作数。
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    v: int = gen_expr(m, f, env, n.kids[0])
    r: int = gen_expr(m, f, env, n.kids[1])
    flag: int = -1
    kty: str = dict_key_ty(rt)
    ety: str = list_elem_ty_of(rt)
    if kty != "":
        v = coerce(m, f, v, lt, kty)
        flag = e_call_rt(m, f, "pa_dict_contains", IR_BOOL, [r, v])
    elif ety != "":
        v = coerce(m, f, v, lt, ety)
        if ety == IR_INT or ety == IR_BOOL:
            flag = e_call_rt(m, f, "pa_list_contains_i64", IR_BOOL, [r, v])
        elif ety == IR_FLOAT:
            flag = e_call_rt(m, f, "pa_list_contains_f64", IR_BOOL, [r, v])
        elif ety == IR_STR:
            flag = e_call_rt(m, f, "pa_list_contains_str", IR_BOOL, [r, v])
        else:
            unsup("in list[" + ety + "]")
    elif rt == IR_STR:
        flag = e_call_rt(m, f, "pa_str_contains", IR_BOOL, [r, v])
    else:
        unsup("in " + rt)
    if op == "not in":
        flag = e_un_not(m, f, flag)
    return flag


def truth_val(m: IrMod, f: IrFn, env: Env, v: int, ty: str) -> int:
    # int/bool 的真值就是值本身（stage0 truth_bool 对这两类不加 IR）。
    if ty == IR_INT or ty == IR_BOOL:
        return v
    # float 真值：stage0 直接把 float vreg 交给 branch（0.0 假 / NaN 真由后端判）。
    if ty == IR_FLOAT:
        return v
    # str 真值：stage0 truth_bool 对 str 不加 IR，branch 直接吃 str vreg；
    # 后端对堆类型发 `cmpq $0, (%rax)`（测 +0 的 len），空串为假。
    if ty == IR_STR:
        return v
    unsup("truth value of " + ty)
    return v


def gen_boolop(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    ty: str = expr_type(m, env, n)
    if ty != IR_INT and ty != IR_BOOL and ty != IR_STR and ty != IR_FLOAT:
        unsup("boolop on " + ty)
    op: str = head_args(n.head)
    is_and: int = 0
    if op == "and":
        is_and = 1
    elif op == "or":
        is_and = 0
    else:
        unsup("boolop " + op)
    # stage0 lower_boolop：结果 join 类型是 int/bool 时只需 1 个槽（判真与结果同槽）；
    # 其余（str/float）需要 2 个 borrow 槽——tmp 存操作数原值（判真用），tmp_out
    # 存结果值。两个槽都是 new_borrow_slot：退栈不释放、帧记录不登记 owned。
    two_slots: int = 1
    if ty == IR_INT or ty == IR_BOOL:
        two_slots = 0
    tmp: int = fn_slot_new(f, ty)
    if two_slots == 1:
        f.borrow_slots.append(tmp)
    tmp_out: int = tmp
    if two_slots == 1:
        tmp_out = fn_slot_new(f, ty)
        f.borrow_slots.append(tmp_out)
    tag: str = "and"
    if is_and == 0:
        tag = "or"
    end: int = fn_new_block(f, tag + ".end")
    acc_ty: str = expr_type(m, env, n.kids[0])
    acc: int = gen_expr(m, f, env, n.kids[0])
    e_store_slot(m, f, tmp, acc)
    if two_slots == 1:
        # float join 时结果槽存 coerce 到 join 类型的值；同类型 str/float 无 op。
        if ty == IR_FLOAT and acc_ty == IR_INT:
            unsup("boolop int|float join (unknown 槽/装箱未建模)")
        e_store_slot(m, f, tmp_out, acc)
    i: int = 1
    while i < len(n.kids):
        load_ty: str = acc_ty
        if ty == IR_FLOAT:
            load_ty = ty
        cur: int = e_load_slot(m, f, tmp, load_ty)
        rhs: int = fn_new_block(f, tag + ".rhs")
        nxt: int = end
        if i + 1 < len(n.kids):
            nxt = fn_new_block(f, tag + ".next")
        bv: int = truth_val(m, f, env, cur, load_ty)
        if is_and == 1:
            e_branch(m, f, bv, rhs, nxt)
        else:
            e_branch(m, f, bv, nxt, rhs)
        fn_switch(f, rhs)
        v: int = gen_expr(m, f, env, n.kids[i])
        acc_ty = expr_type(m, env, n.kids[i])
        e_store_slot(m, f, tmp, v)
        if two_slots == 1:
            if ty == IR_FLOAT and acc_ty == IR_INT:
                unsup("boolop int|float join (unknown 槽/装箱未建模)")
            e_store_slot(m, f, tmp_out, v)
        e_jump(m, f, nxt)
        if nxt == end:
            i += 1
            break
        fn_switch(f, nxt)
        i += 1
    fn_switch(f, end)
    return e_load_slot(m, f, tmp_out, ty)


def ifexp_join(tb: str, to: str) -> str:
    if tb == to:
        return tb
    if (tb == IR_INT or tb == IR_BOOL) and (to == IR_INT or to == IR_BOOL):
        return IR_INT
    if tb == IR_FLOAT or to == IR_FLOAT:
        if tb == IR_BOOL or to == IR_BOOL:
            unsup("ifexp bool/float mix")
        return IR_FLOAT
    unsup("ifexp branch types " + tb + " / " + to)
    return IR_INT


def ifexp_coerce(m: IrMod, f: IrFn, env: Env, n: Node, v: int, want: str) -> int:
    t: str = expr_type(m, env, n)
    if t == want:
        return v
    # bool 是 int 的子类型：stage0 的 coerce(bool→int) 在 -O0 IR 里是空操作。
    if t == IR_BOOL and want == IR_INT:
        return v
    if t == IR_INT and want == IR_FLOAT:
        return fn_def(m, f, IR_FLOAT, "convert " + vs(v))
    unsup("ifexp branch coerce " + t + " -> " + want)
    return v


def gen_ifexp(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower/expr_container.cpp lower_ifexp：先分配借槽（new_borrow_slot），
    # 再求 test、发 branch；两分支 coerce 到 join 类型后 store.slot，end 块
    # load.slot。块名与 stage0 完全一致（IR 逐字节契约的一部分）。
    test: Node = grp(n, "test:")[0]
    body: Node = grp(n, "body:")[0]
    orelse: Node = grp(n, "orelse:")[0]
    ty: str = ifexp_join(expr_type(m, env, body), expr_type(m, env, orelse))
    tmp: int = fn_slot_new(f, ty)
    c: int = gen_expr(m, f, env, test)
    c = truth_val(m, f, env, c, expr_type(m, env, test))
    then_b: int = fn_new_block(f, "ifexp.then")
    else_b: int = fn_new_block(f, "ifexp.else")
    end_b: int = fn_new_block(f, "ifexp.end")
    e_branch(m, f, c, then_b, else_b)
    fn_switch(f, then_b)
    bv: int = gen_expr(m, f, env, body)
    bv = ifexp_coerce(m, f, env, body, bv, ty)
    e_store_slot(m, f, tmp, bv)
    e_jump(m, f, end_b)
    fn_switch(f, else_b)
    ov: int = gen_expr(m, f, env, orelse)
    ov = ifexp_coerce(m, f, env, orelse, ov, ty)
    e_store_slot(m, f, tmp, ov)
    e_jump(m, f, end_b)
    fn_switch(f, end_b)
    return e_load_slot(m, f, tmp, ty)


def fmt_fn_for(ty: str) -> str:
    if ty == IR_INT:
        return "pa_fmt_i64"
    if ty == IR_BOOL:
        return "pa_fmt_bool"
    if ty == IR_STR:
        return "pa_fmt_str"
    if ty == IR_FLOAT:
        return "pa_fmt_f64"
    unsup("f-string format of " + ty)
    return ""


def gen_joined(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower/expr_convert.cpp lower_joined（f-string）：先发空串 seed →
    # 逐段 piece（常量 const.str；FormattedValue 走 pa_fmt_*）→ 段间
    # pa_str_concat。行号口径：内嵌表达式在 f-string 子解析器里从 1 起，
    # stage0 的 cur_line 被改写后**不恢复**（后续指令沿用，直到下个语句/目标
    # 复位）。
    return gen_joined_parts(m, f, env, n)


def gen_joined_parts(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    acc: int = e_const_str(m, f, intern_str(m, ""))
    first: int = 1
    i: int = 0
    while i < len(n.kids):
        part: Node = n.kids[i]
        piece: int = -1
        if part.kind == "LEAF" and part.head[0:9] == "Constant(":
            inner: str = const_inner(part.head)
            if len(inner) == 0 or (inner[0] != chr(34) and inner[0] != chr(39)):
                unsup("non-string literal in f-string")
            txt: str = decode_str_inner(inner[1:len(inner) - 1])
            if len(txt) > 0:
                piece = e_const_str(m, f, intern_str(m, txt))
        elif part.kind == "FMT":
            ch: str = head_args(part.head)
            eq: int = ch.find("=")
            if eq < 0:
                unsup("f-string conversion shape")
            conv: int = int(ch[eq + 1:])
            if conv != -1:
                unsup("f-string conversion")
            val: Node = grp(part, "value:")[0]
            vty: str = expr_type(m, env, val)
            fn: str = fmt_fn_for(vty)
            prev: int = m.expr_line
            m.expr_line = 1
            m.cur_line = 1
            rawv: int = gen_expr(m, f, env, val)
            # stage0：spec 先默认 const.str("")，有格式说明时再按 JoinedStr
            # 递归 lower（空串 seed 也要发；常量序号/指令序逐字节复刻）。
            spec: int = e_const_str(m, f, intern_str(m, ""))
            fsv: list[Node] = maybe_grp(part, "format_spec:")
            if len(fsv) > 0:
                spec = gen_joined_parts(m, f, env, fsv[0])
            piece = e_call_rt(m, f, fn, IR_STR, [rawv, spec])
            rc_temp_push(m, f, piece)
            m.expr_line = prev
        else:
            unsup("f-string part")
        if first == 1:
            acc = piece
            first = 0
        else:
            acc = e_call_rt(m, f, "pa_str_concat", IR_STR, [acc, piece])
            rc_temp_push_borrowed(m, f, acc)
        i += 1
    return acc


def gen_print(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    if len(n.groups) > 1:
        i2: int = 1
        while i2 < len(n.groups):
            if n.groups[i2].label[0:8] == "keyword " and n.groups[i2].label != "args:":
                unsup("print keyword argument")
            i2 += 1
    e_call_rt_void(m, f, "pa_print_lock", [])
    first: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, first, e_const_int(m, f, 1))
    args: list[Node] = maybe_grp(n, "args:")
    i: int = 0
    while i < len(args):
        need: int = fn_new_block(f, "print.sep")
        done: int = fn_new_block(f, "print.item")
        flag: int = e_load_slot(m, f, first, IR_INT)
        e_branch(m, f, flag, done, need)
        fn_switch(f, need)
        e_call_rt_void(m, f, "pa_print_sep", [])
        e_jump(m, f, done)
        fn_switch(f, done)
        v: int = gen_expr(m, f, env, args[i])
        aty: str = expr_type(m, env, args[i])
        if aty == IR_STR:
            e_call_rt_void(m, f, "pa_print_str", [v])
        elif aty == IR_INT:
            e_call_rt_void(m, f, "pa_print_i64", [v])
        elif aty == IR_BOOL:
            e_call_rt_void(m, f, "pa_print_bool", [v])
        elif aty == IR_FLOAT:
            e_call_rt_void(m, f, "pa_print_f64", [v])
        elif aty == "u64":
            e_call_rt_void(m, f, "pa_print_u64", [v])
        else:
            unsup("print(" + aty + ")")
        e_store_slot(m, f, first, e_const_int(m, f, 0))
        i += 1
    e_call_rt_void(m, f, "pa_print_end", [])
    e_call_rt_void(m, f, "pa_print_unlock", [])
    return e_const_none(m, f)


# ── str/int 方法调用（复刻 stage0 lower/method/method_str.cpp 的 -O0 IR）───
# pa_str_method(recv, op, a0, a1, a2)：操作码见 src/ir/ops.h 的 StrOp（序号必须
# 与 runtime/rt_obj.c 一致）。这里只覆盖「静态返回标量/str、无关键字实参」的方法。
def method_attr_name(fn0: Node) -> str:
    h: str = fn0.head
    return h[11:len(h) - 1]


def method_ret_ty(m: IrMod, env: Env, attr: str, rty: str) -> str:
    if rty == IR_STR:
        if attr == "isascii" or attr == "isdigit" or attr == "isalpha" or attr == "isspace":
            return IR_BOOL
        if attr == "isupper" or attr == "islower" or attr == "isalnum":
            return IR_BOOL
        if attr == "startswith" or attr == "endswith":
            return IR_BOOL
        if attr == "find" or attr == "rfind" or attr == "count":
            return IR_INT
        if attr == "upper" or attr == "lower" or attr == "casefold" or attr == "capitalize":
            return IR_STR
        if attr == "title" or attr == "swapcase":
            return IR_STR
        if attr == "strip" or attr == "lstrip" or attr == "rstrip":
            return IR_STR
        if attr == "expandtabs" or attr == "zfill":
            return IR_STR
        if attr == "replace" or attr == "removeprefix" or attr == "removesuffix":
            return IR_STR
        if attr == "ljust" or attr == "rjust" or attr == "center":
            return IR_STR
        if attr == "join":
            return IR_STR
    if rty == IR_INT or rty == IR_BOOL:
        if attr == "bit_count" or attr == "bit_length":
            return IR_INT
    # R37 G14：list.pop / list.insert。
    if container_elem_ty(rty) != "":
        if attr == "pop":
            return container_elem_ty(rty)
        if attr == "insert":
            return IR_NONE
    unsup("method call ." + attr)
    return IR_INT


def m_arg_str(m: IrMod, f: IrFn, env: Env, args: list[Node], i: int, attr: str) -> int:
    if i >= len(args):
        unsup("method ." + attr + " missing str argument")
    if expr_type(m, env, args[i]) != IR_STR:
        unsup("method ." + attr + " str argument type")
    return gen_expr(m, f, env, args[i])


def m_arg_int(m: IrMod, f: IrFn, env: Env, args: list[Node], i: int,
              dflt: int, attr: str) -> int:
    if i >= len(args):
        return e_const_int(m, f, dflt)
    t: str = expr_type(m, env, args[i])
    if t != IR_INT and t != IR_BOOL:
        unsup("method ." + attr + " int argument type")
    return gen_expr(m, f, env, args[i])


def m_arity(attr: str, args: list[Node], lo: int, hi: int) -> None:
    if len(args) < lo or len(args) > hi:
        unsup("method ." + attr + " arity")


def emit_str_method(m: IrMod, f: IrFn, recv: int, op: int, ret: str,
                    a0: int, a1: int, a2: int) -> int:
    opv: int = e_const_int(m, f, op)
    if a0 < 0:
        a0 = e_const_int(m, f, 0)
    if a1 < 0:
        a1 = e_const_int(m, f, 0)
    if a2 < 0:
        a2 = e_const_int(m, f, 0)
    v: int = e_call_rt(m, f, "pa_str_method", ret, [recv, opv, a0, a1, a2])
    if is_heap(ret):
        rc_temp_push_borrowed(m, f, v)
    return v


def gen_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword " and lab != "args:":
            unsup("method keyword argument")
        ig += 1
    args: list[Node] = maybe_grp(n, "args:")
    rty: str = expr_type(m, env, fn0.kids[0])
    if rty == IR_STR:
        ret: str = method_ret_ty(m, env, attr, rty)
        # 无参方法：stage0 在 emit_op 内先造 op 常量、再补 3 个 0 实参。
        op: int = -1
        if attr == "isascii":
            op = 34
        elif attr == "isdigit":
            op = 23
        elif attr == "isalpha":
            op = 24
        elif attr == "isspace":
            op = 25
        elif attr == "isupper":
            op = 26
        elif attr == "islower":
            op = 27
        elif attr == "isalnum":
            op = 28
        elif attr == "upper":
            op = 0
        elif attr == "lower" or attr == "casefold":
            op = 1
        elif attr == "capitalize":
            op = 21
        elif attr == "title":
            op = 22
        elif attr == "swapcase":
            op = 36
        if op >= 0:
            m_arity(attr, args, 0, 0)
            recv0: int = gen_expr(m, f, env, fn0.kids[0])
            return emit_str_method(m, f, recv0, op, ret, -1, -1, -1)
        if attr == "strip" or attr == "lstrip" or attr == "rstrip":
            m_arity(attr, args, 0, 1)
            base: int = 2
            if attr == "lstrip":
                base = 3
            elif attr == "rstrip":
                base = 4
            recv1: int = gen_expr(m, f, env, fn0.kids[0])
            if len(args) == 0:
                return emit_str_method(m, f, recv1, base, ret, -1, -1, -1)
            chars: int = m_arg_str(m, f, env, args, 0, attr)
            return emit_str_method(m, f, recv1, base + 3, ret, chars, -1, -1)
        if attr == "expandtabs":
            m_arity(attr, args, 0, 1)
            recv2: int = gen_expr(m, f, env, fn0.kids[0])
            tabsz: int = m_arg_int(m, f, env, args, 0, 8, attr)
            return emit_str_method(m, f, recv2, 37, ret, tabsz, -1, -1)
        if attr == "zfill":
            m_arity(attr, args, 1, 1)
            recv3: int = gen_expr(m, f, env, fn0.kids[0])
            width: int = m_arg_int(m, f, env, args, 0, 0, attr)
            return emit_str_method(m, f, recv3, 17, ret, width, -1, -1)
        if attr == "removeprefix" or attr == "removesuffix":
            m_arity(attr, args, 1, 1)
            op2: int = 29
            if attr == "removesuffix":
                op2 = 30
            recv4: int = gen_expr(m, f, env, fn0.kids[0])
            aff: int = m_arg_str(m, f, env, args, 0, attr)
            return emit_str_method(m, f, recv4, op2, ret, aff, -1, -1)
        if attr == "find" or attr == "rfind":
            m_arity(attr, args, 1, 3)
            op3: int = 12
            if attr == "rfind":
                op3 = 13
            recv5: int = gen_expr(m, f, env, fn0.kids[0])
            sub: int = m_arg_str(m, f, env, args, 0, attr)
            start: int = m_arg_int(m, f, env, args, 1, 0, attr)
            endv: int = m_arg_int(m, f, env, args, 2, 9223372036854775807, attr)
            return emit_str_method(m, f, recv5, op3, ret, sub, start, endv)
        if attr == "count":
            m_arity(attr, args, 1, 3)
            recv6: int = gen_expr(m, f, env, fn0.kids[0])
            sub2: int = m_arg_str(m, f, env, args, 0, attr)
            start2: int = m_arg_int(m, f, env, args, 1, 0, attr)
            endv2: int = m_arg_int(m, f, env, args, 2, 9223372036854775807, attr)
            return emit_str_method(m, f, recv6, 16, ret, sub2, start2, endv2)
        if attr == "startswith" or attr == "endswith":
            m_arity(attr, args, 1, 1)
            op4: int = 14
            if attr == "endswith":
                op4 = 15
            recv7: int = gen_expr(m, f, env, fn0.kids[0])
            pfx: int = m_arg_str(m, f, env, args, 0, attr)
            return emit_str_method(m, f, recv7, op4, ret, pfx, -1, -1)
        if attr == "ljust" or attr == "rjust" or attr == "center":
            m_arity(attr, args, 1, 2)
            op5: int = 18
            if attr == "rjust":
                op5 = 19
            elif attr == "center":
                op5 = 20
            recv8: int = gen_expr(m, f, env, fn0.kids[0])
            w2: int = m_arg_int(m, f, env, args, 0, 0, attr)
            fill: int = -1
            if len(args) == 2:
                fill = m_arg_str(m, f, env, args, 1, attr)
            return emit_str_method(m, f, recv8, op5, ret, w2, fill, -1)
        if attr == "replace":
            m_arity(attr, args, 2, 3)
            recv9: int = gen_expr(m, f, env, fn0.kids[0])
            old: int = m_arg_str(m, f, env, args, 0, attr)
            new: int = m_arg_str(m, f, env, args, 1, attr)
            cnt: int = m_arg_int(m, f, env, args, 2, -1, attr)
            return emit_str_method(m, f, recv9, 11, ret, old, new, cnt)
        if attr == "join":
            # R37 G13：sep.join(list[str]) → pa_str_method(sep, op=10, list)。
            m_arity(attr, args, 1, 1)
            aty_j: str = expr_type(m, env, args[0])
            if aty_j != "list[str]":
                unsup("join argument type " + aty_j)
            recvj: int = gen_expr(m, f, env, fn0.kids[0])
            listj: int = gen_expr(m, f, env, args[0])
            return emit_str_method(m, f, recvj, 10, ret, listj, -1, -1)
    if rty == IR_INT or rty == IR_BOOL:
        if attr == "bit_count" or attr == "bit_length":
            m_arity(attr, args, 0, 0)
            recv10: int = gen_expr(m, f, env, fn0.kids[0])
            nm: str = "pa_int_bit_count"
            if attr == "bit_length":
                nm = "pa_int_bit_length"
            return e_call_rt(m, f, nm, IR_INT, [recv10])
    # R37 G14：list.pop([idx]) / list.insert(idx, value)。pop 先取元素（借用），
    # 堆元素补 rc_inc + 登记临时栈（del 会释放容器那份引用），再删；insert 对
    # 堆值先 retain 再带元素种类调 pa_list_insert。
    ety14: str = container_elem_ty(rty)
    if ety14 != "":
        if attr == "pop":
            m_arity(attr, args, 0, 1)
            recv11: int = gen_expr(m, f, env, fn0.kids[0])
            idx11: int = -1
            if len(args) == 0:
                lv11: int = e_len(m, f, recv11)
                one11: int = e_const_int(m, f, 1)
                idx11 = e_bin(m, f, "sub", lv11, one11)
            else:
                it11: str = expr_type(m, env, args[0])
                idx11 = gen_expr(m, f, env, args[0])
                idx11 = coerce(m, f, idx11, it11, IR_INT)
            ev11: int = e_index_get(m, f, recv11, idx11, ety14)
            if is_heap(ety14) == 1:
                rc_inc(m, f, ev11)
                e_call_rt_void(m, f, "pa_rc_temp", [ev11])
                f.rc_pushes += 1
            e_call_rt_void(m, f, "pa_list_del_index", [recv11, idx11])
            return ev11
        if attr == "insert":
            m_arity(attr, args, 2, 2)
            recv12: int = gen_expr(m, f, env, fn0.kids[0])
            it12: str = expr_type(m, env, args[0])
            idx12: int = gen_expr(m, f, env, args[0])
            idx12 = coerce(m, f, idx12, it12, IR_INT)
            vt12: str = expr_type(m, env, args[1])
            exp12: str = m.expect
            m.expect = ety14
            vv12: int = gen_expr(m, f, env, args[1])
            m.expect = exp12
            vv12 = coerce(m, f, vv12, vt12, ety14)
            if is_heap(ety14) == 1:
                retain_elem(m, f, vv12)
            kd12: int = e_const_int(m, f, own_kind_of(ety14))
            e_call_rt_void(m, f, "pa_list_insert", [recv12, idx12, vv12, kd12])
            return e_const_none(m, f)
    unsup("method call ." + attr)
    return 0


def call_has_keywords(n: Node) -> int:
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl[0:8] == "keyword " and gl != "args:":
            return 1
        ig += 1
    return 0


def gen_construct(m: IrMod, f: IrFn, env: Env, ci: Cls, n: Node) -> int:
    if call_has_keywords(n) == 1:
        unsup("constructor keyword argument")
    obj: int = e_obj_new(m, f, ci)  # stage0：先 obj.new，再求实参
    if ci.init_slot >= 0:
        mi: int = cls_method_find(ci, "__init__")
        args: list[Node] = maybe_grp(n, "args:")
        if len(args) != len(ci.init_ptys):
            unsup("constructor argument count mismatch: " + ci.name)
        argv: list[int] = [obj]
        i: int = 0
        while i < len(args):
            # R39：构造实参里的空 list 字面量按 __init__ 形参类型定型。
            expw4: str = m.expect
            m.expect = ci.init_ptys[i]
            aty: str = expr_type(m, env, args[i])
            av4: int = gen_expr(m, f, env, args[i])
            m.expect = expw4
            if aty != ci.init_ptys[i]:
                if not (aty == IR_BOOL and ci.init_ptys[i] == IR_INT):
                    unsup("constructor argument type mismatch: " + ci.name)
            argv.append(av4)
            i += 1
        if ci.init_fidx >= 0:
            e_call_direct(m, f, ci.init_fidx, ci.method_rets[mi], argv)
        else:
            e_vcall(m, f, ci.init_slot, ci.method_rets[mi], argv)
    return obj


def gen_cls_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                        ci: Cls, attr: str) -> int:
    if call_has_keywords(n) == 1:
        unsup("class method keyword argument")
    mi: int = cls_method_find(ci, attr)
    if mi < 0:
        unsup("class " + ci.name + " has no method " + attr)
    want: list[str] = ci.method_ptys[mi]
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != len(want) - 1:
        unsup("method argument count mismatch: " + ci.name + "." + attr)
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    argv: list[int] = [recv]
    i: int = 0
    while i < len(args):
        # R39：空 list 字面量实参按形参类型定型（stage0 typed_literal 口径，
        # 与 append 的实参期望类型同款）。
        expw: str = m.expect
        m.expect = want[i + 1]
        aty: str = expr_type(m, env, args[i])
        av: int = gen_expr(m, f, env, args[i])
        m.expect = expw
        if aty != want[i + 1]:
            if not (aty == IR_BOOL and want[i + 1] == IR_INT):
                unsup("method argument type mismatch: " + attr)
        argv.append(av)
        i += 1
    rty: str = ci.method_rets[mi]
    if ci.method_fidx[mi] >= 0:
        res: int = e_call_direct(m, f, ci.method_fidx[mi], rty, argv)
    else:
        res = e_vcall(m, f, ci.method_slots[mi], rty, argv)
    if is_heap(rty):
        rc_temp_push(m, f, res)
    return res


def gen_sys_exit(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 import_native.cpp：sys.exit(int) 先把实参 coerce 到 int 再
    # call.rt pa_sys_exit；str 实参走 pa_sys_exit_str；None 实参按实参顺序
    # 求值后等价 exit(0)；无实参等价 exit(0)。返回 const.none。
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword " and lab != "args:":
            unsup("sys.exit keyword argument")
        ig += 1
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        unsup("sys.exit argument count")
    if len(args) == 0:
        e_call_rt_void(m, f, "pa_sys_exit", [e_const_int(m, f, 0)])
        return e_const_none(m, f)
    at: str = expr_type(m, env, args[0])
    if at == IR_STR:
        # R38：stage0 coerce(expr, str, str) 是空操作 → 直接 pa_sys_exit_str。
        avs: int = gen_expr(m, f, env, args[0])
        e_call_rt_void(m, f, "pa_sys_exit_str", [avs])
        return e_const_none(m, f)
    if at == IR_NONE:
        # stage0：None 字面量无副作用，但仍按实参顺序求值，再 exit(0)。
        gen_expr(m, f, env, args[0])
        e_call_rt_void(m, f, "pa_sys_exit", [e_const_int(m, f, 0)])
        return e_const_none(m, f)
    if at != IR_INT and at != IR_BOOL:
        unsup("sys.exit(" + at + ")")
    av: int = gen_expr(m, f, env, args[0])
    av = coerce(m, f, av, at, IR_INT)
    e_call_rt_void(m, f, "pa_sys_exit", [av])
    return e_const_none(m, f)


def gen_file_write(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    # stage0 method_misc.cpp：file.write(str) → recv 先求值，再求值实参，
    # call.rt pa_file_write(file, str) -> int（返回值可丢弃）。
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword " and lab != "args:":
            unsup("file.write keyword argument")
        ig += 1
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("file.write argument count")
    at: str = expr_type(m, env, args[0])
    if at != IR_STR:
        unsup("file.write(" + at + ")")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    av: int = gen_expr(m, f, env, args[0])
    return e_call_rt(m, f, "pa_file_write", IR_INT, [recv, av])


def gen_file_read(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # stage0 method_misc.cpp::lower_method_file：接收者先求值；read(size)/
    # readline(size) 的 size 缺省 -1（实参 coerce 到 int）；返回值是新串，
    # 由 call_runtime 进临时栈（push_temp，非 fresh）。
    if call_has_keywords(n) == 1:
        unsup("file method keyword argument")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        unsup("file." + attr + " argument count")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    nv: int = 0
    if len(args) == 0:
        nv = e_const_int(m, f, -1)
    else:
        at: str = expr_type(m, env, args[0])
        av: int = gen_expr(m, f, env, args[0])
        nv = coerce(m, f, av, at, IR_INT)
    fn: str = "pa_file_read"
    if attr == "readline":
        fn = "pa_file_readline"
    rv: int = e_call_rt(m, f, fn, IR_STR, [recv, nv])
    rc_temp_push_borrowed(m, f, rv)
    return rv


def gen_file_close(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # stage0：close/flush 无实参，接收者先求值；call.rt 返回 void，
    # 表达式语句再补一个 const.none（与 f.close() 的 IR 一致）。
    if call_has_keywords(n) == 1:
        unsup("file method keyword argument")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 0:
        unsup("file." + attr + " argument count")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    fn: str = "pa_file_close"
    if attr == "flush":
        fn = "pa_file_flush"
    e_call_rt_void(m, f, fn, [recv])
    return e_const_none(m, f)


OPEN_PARAMS: list[str] = ["file", "mode", "buffering", "encoding", "errors",
                          "newline", "closefd", "opener"]


def open_param_index(nm: str) -> int:
    i: int = 0
    while i < len(OPEN_PARAMS):
        if OPEN_PARAMS[i] == nm:
            return i
        i += 1
    return -1


def open_newline_const(n: Node) -> int:
    # stage0 builtin_misc.cpp：newline 必须是字面量（None/空串/LF/CR/CRLF）→ 0..4；
    # 其它形态由 typecheck/降级报错。
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        unsup("open newline must be a literal")
    inner: str = const_inner(n.head)
    if inner == "None":
        return 0
    if len(inner) < 2:
        unsup("open newline value")
    q: str = inner[0]
    if q != chr(34) and q != chr(39):
        unsup("open newline value")
    s: str = decode_str_inner(inner[1:len(inner) - 1])
    if len(s) == 0:
        return 1
    if s == chr(10):
        return 2
    if s == chr(13):
        return 3
    if s == chr(13) + chr(10):
        return 4
    unsup("open newline value")
    return 0


def gen_open(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 builtin_misc.cpp::lower_builtin_misc(open)：
    #   1) 位置实参按序求值，然后关键字按出现顺序求值（全部求值，含被丢弃的
    #      newline 值）；
    #   2) mode 缺省 const.int 0（运行期哨兵），buffering 缺省 -1，
    #      closefd 缺省 1（缺失的 const 在 args 之前发射）；
    #   3) in.args = {path, fd=-1, mode, buffering, nl, closefd}；
    #   4) def(t_file) + push_temp；encoding/errors 任一给出时再发
    #      pa_file_config(f, enc|0, err|0)。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 8:
        unsup("open argument count")
    bound: list[int] = []
    bty: list[str] = []
    bnode: list[Node] = []
    i: int = 0
    while i < 8:
        bound.append(-1)
        bty.append("")
        bnode.append(Node())
        i += 1
    i = 0
    while i < len(args):
        if args[i].kind == "BIN" and args[i].head == "Starred":
            unsup("open starred argument")
        bound[i] = gen_expr(m, f, env, args[i])
        bty[i] = expr_type(m, env, args[i])
        bnode[i] = args[i]
        i += 1
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword ":
            if lab == "keyword **:":
                unsup("open **kwargs")
            kname: str = lab[8:len(lab) - 1]
            kidx: int = open_param_index(kname)
            if kidx < 0:
                unsup("open unexpected keyword " + kname)
            if bound[kidx] >= 0:
                unsup("open multiple values for " + kname)
            kv: list[Node] = n.groups[ig].kids
            if len(kv) != 1:
                unsup("open keyword shape")
            bound[kidx] = gen_expr(m, f, env, kv[0])
            bty[kidx] = expr_type(m, env, kv[0])
            bnode[kidx] = kv[0]
        ig += 1
    if bound[0] < 0:
        unsup("open missing file argument")
    if bound[7] >= 0:
        unsup("open opener argument")
    if bty[0] != IR_STR:
        unsup("open path type " + bty[0])
    mode: int = 0
    if bound[1] < 0:
        mode = e_const_int(m, f, 0)
    else:
        if bty[1] != IR_STR:
            unsup("open mode type " + bty[1])
        mode = bound[1]
    buffering: int = 0
    if bound[2] < 0:
        buffering = e_const_int(m, f, -1)
    else:
        buffering = coerce(m, f, bound[2], bty[2], IR_INT)
    nl: int = 0
    if bound[5] >= 0:
        nl = open_newline_const(bnode[5])
    closefd: int = 0
    if bound[6] < 0:
        closefd = e_const_int(m, f, 1)
    else:
        closefd = coerce(m, f, bound[6], bty[6], IR_INT)
    fdv: int = e_const_int(m, f, -1)
    nlv: int = e_const_int(m, f, nl)
    v: int = e_call_rt(m, f, "pa_file_open", IR_FILE,
                       [bound[0], fdv, mode, buffering, nlv, closefd])
    rc_temp_push_borrowed(m, f, v)
    if bound[3] >= 0 or bound[4] >= 0:
        encv: int = 0
        if bound[3] < 0:
            encv = e_const_int(m, f, 0)
        else:
            if bty[3] != IR_STR and bty[3] != IR_NONE:
                unsup("open encoding type " + bty[3])
            encv = bound[3]
        errv: int = 0
        if bound[4] < 0:
            errv = e_const_int(m, f, 0)
        else:
            if bty[4] != IR_STR and bty[4] != IR_NONE:
                unsup("open errors type " + bty[4])
            errv = bound[4]
        e_call_rt_void(m, f, "pa_file_config", [v, encv, errv])
    return v


def gen_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    fk: list[Node] = grp(n, "func:")
    if len(fk) != 1:
        unsup("call func shape")
    fn0: Node = fk[0]
    if fn0.kind == "BIN" and fn0.head[0:11] == "Attribute(.":
        attr: str = fn0.head[11:len(fn0.head) - 1]
        if is_sys_mod(fn0.kids[0]) == 1:
            if attr == "exit":
                return gen_sys_exit(m, f, env, n)
            unsup("sys." + attr + "()")
        bty4: str = expr_type(m, env, fn0.kids[0])
        if bty4 == IR_FILE:
            if attr == "write":
                return gen_file_write(m, f, env, n, fn0)
            if attr == "read" or attr == "readline":
                return gen_file_read(m, f, env, n, fn0, attr)
            if attr == "close" or attr == "flush":
                return gen_file_close(m, f, env, n, fn0, attr)
            unsup("file method ." + attr)
        if bty4 == "bytes" and attr == "decode":
            # stage0：recv 先求值，encoding/errors 实参照常求值后丢弃，
            # pa_bytes_decode 只吃接收者。
            recv0: int = gen_expr(m, f, env, fn0.kids[0])
            bargs: list[Node] = maybe_grp(n, "args:")
            ib: int = 0
            while ib < len(bargs):
                gen_expr(m, f, env, bargs[ib])
                ib += 1
            rvb: int = e_call_rt(m, f, "pa_bytes_decode", IR_STR, [recv0])
            rc_temp_push_borrowed(m, f, rvb)
            return rvb
        if bty4 == "bytes":
            unsup("bytes method ." + attr)
        if bty4 == IR_STR and attr == "encode":
            # stage0：recv 先求值，encoding 实参求值后丢弃，pa_str_encode(recv)。
            recv1: int = gen_expr(m, f, env, fn0.kids[0])
            eargs: list[Node] = maybe_grp(n, "args:")
            ie: int = 0
            while ie < len(eargs):
                gen_expr(m, f, env, eargs[ie])
                ie += 1
            rve: int = e_call_rt(m, f, "pa_str_encode", "bytes", [recv1])
            rc_temp_push_borrowed(m, f, rve)
            return rve
        ci4: int = cls_find(bty4)
        if ci4 >= 0:
            return gen_cls_method_call(m, f, env, n, fn0, CLASSES[ci4], attr)
        if attr == "append":
            bty2: str = expr_type(m, env, fn0.kids[0])
            et2: str = container_elem_ty(bty2)
            if et2 == "":
                unsup("append on " + bty2)
            base2: int = gen_expr(m, f, env, fn0.kids[0])
            args3: list[Node] = maybe_grp(n, "args:")
            if len(args3) != 1:
                unsup("append argument count")
            # 空容器实参按目标元素类型定型（ds.append({})：期望类型来自
            # list[dict[...]] 的元素域，stage0 从调用点参数类型拿到）。
            exp2: str = m.expect
            m.expect = et2
            av2: int = gen_expr(m, f, env, args3[0])
            at2: str = expr_type(m, env, args3[0])
            m.expect = exp2
            if at2 != et2:
                if not (at2 == IR_BOOL and et2 == IR_INT):
                    unsup("append value type")
            flag2: int = 0
            if is_heap(et2):
                retain_elem(m, f, av2)
                flag2 = 1
            elif et2 == IR_FLOAT:
                # 堆标记 4 = 全 float 容器的 double 元素（与 list.new 同口径）。
                flag2 = 4
            zero2: int = e_const_int(m, f, flag2)
            e_call_rt_void(m, f, "pa_list_append", [base2, av2, zero2])
            return e_const_none(m, f)
        return gen_method_call(m, f, env, n, fn0, attr)
    if fn0.kind != "LEAF" or fn0.head[0:5] != "Name(":
        unsup("indirect call")
    cnm: str = head_args(fn0.head)
    if cls_find(cnm) >= 0:
        return gen_construct(m, f, env, CLASSES[cls_find(cnm)], n)
    # R38 G8：open(...) 返回 file 对象（stage0 builtin open 的 IR 形态）。
    if cnm == "open":
        return gen_open(m, f, env, n)
    if cnm == "print":
        return gen_print(m, f, env, n)
    if cnm == "len_bytes":
        # R39：len_bytes(str/bytes) → pa_len_bytes（UTF-8 字节数，O(1)）。
        args4b: list[Node] = maybe_grp(n, "args:")
        if len(args4b) != 1:
            unsup("len_bytes argument count")
        lty4: str = expr_type(m, env, args4b[0])
        if lty4 != IR_STR and lty4 != "bytes":
            unsup("len_bytes on " + lty4)
        lv4: int = gen_expr(m, f, env, args4b[0])
        return e_call_rt(m, f, "pa_len_bytes", IR_INT, [lv4])
    if cnm == "len":
        args4: list[Node] = maybe_grp(n, "args:")
        if len(args4) != 1:
            unsup("len argument count")
        lty: str = expr_type(m, env, args4[0])
        if (lty != IR_STR and container_elem_ty(lty) == "" and lty[0:5] != "dict[" and
                lty != "bytes" and ty_is_tuple_ty(lty) == 0):
            unsup("len on " + lty)
        lv: int = gen_expr(m, f, env, args4[0])
        return e_len(m, f, lv)
    if cnm == "int":
        args9: list[Node] = maybe_grp(n, "args:")
        if len(args9) != 1:
            unsup("int argument count")
        at9: str = expr_type(m, env, args9[0])
        if at9 == IR_STR:
            # R39：int(str) → pa_str_to_i64(s, 10)（stage0 builtin_text.cpp）。
            av9s: int = gen_expr(m, f, env, args9[0])
            base9: int = e_const_int(m, f, 10)
            return e_call_rt(m, f, "pa_str_to_i64", IR_INT, [av9s, base9])
        if at9 != IR_INT and at9 != IR_BOOL and at9 != IR_FLOAT:
            unsup("int() on " + at9)
        av9: int = gen_expr(m, f, env, args9[0])
        if at9 == IR_INT:
            return av9
        return explicit_convert(m, f, av9, at9, IR_INT)
    if cnm == "float":
        args10: list[Node] = maybe_grp(n, "args:")
        if len(args10) != 1:
            unsup("float argument count")
        at10: str = expr_type(m, env, args10[0])
        if at10 == IR_STR:
            # R39：float(str) → pa_str_to_f64(s)（返回值在 %xmm0）。
            av10s: int = gen_expr(m, f, env, args10[0])
            return e_call_rt(m, f, "pa_str_to_f64", IR_FLOAT, [av10s])
        if at10 != IR_INT and at10 != IR_BOOL and at10 != IR_FLOAT:
            # R39 G2：str→float 在 stage0 是 pa_str_to_f64 运行时调用。
            if at10 != IR_STR:
                unsup("float() on " + at10)
            avs10: int = gen_expr(m, f, env, args10[0])
            return e_call_rt(m, f, "pa_str_to_f64", IR_FLOAT, [avs10])
        av10: int = gen_expr(m, f, env, args10[0])
        if at10 == IR_FLOAT:
            return av10
        return explicit_convert(m, f, av10, at10, IR_FLOAT)
    if cnm == "cast_u64":
        argsc64: list[Node] = maybe_grp(n, "args:")
        if len(argsc64) != 1:
            unsup("cast_u64 argument count")
        atc64: str = expr_type(m, env, argsc64[0])
        if atc64 != IR_INT and atc64 != IR_BOOL and atc64 != "u64":
            unsup("cast_u64(" + atc64 + ")")
        avc64: int = gen_expr(m, f, env, argsc64[0])
        return explicit_convert(m, f, avc64, atc64, "u64")
    if cnm == "cast_i64":
        # R39 G1：stage0 lower_builtin_call 的 cast_* 一视同仁走 convert_to；
        # 这里补符号版：int/bool/u64/float → int 全部是显式 convert
        # （int→int 无指令，stage0 同）。
        argsi64: list[Node] = maybe_grp(n, "args:")
        if len(argsi64) != 1:
            unsup("cast_i64 argument count")
        ati64: str = expr_type(m, env, argsi64[0])
        if ati64 != IR_INT and ati64 != IR_BOOL and ati64 != "u64" and ati64 != IR_FLOAT:
            unsup("cast_i64(" + ati64 + ")")
        avi64: int = gen_expr(m, f, env, argsi64[0])
        return explicit_convert(m, f, avi64, ati64, IR_INT)
    if cnm == "bytes":
        # stage0 builtin_seq bytes()：list 实参先求值一次（丢弃），再求值一次
        # 交给 pa_bytes_from_list（-O0 IR 里是两条 list.new 序列）。
        argsb: list[Node] = maybe_grp(n, "args:")
        if len(argsb) == 0 or len(argsb) > 2:
            unsup("bytes argument count")
        atb: str = expr_type(m, env, argsb[0])
        if atb == "bytes":
            return gen_expr(m, f, env, argsb[0])
        if atb != "list[int]" and atb != "list[bool]":
            unsup("bytes(" + atb + ")")
        gen_expr(m, f, env, argsb[0])
        itemb: int = gen_expr(m, f, env, argsb[0])
        rvb2: int = e_call_rt(m, f, "pa_bytes_from_list", "bytes", [itemb])
        rc_temp_push_borrowed(m, f, rvb2)
        return rvb2
    # R39：stage0 builtin list(x)/list()（pa_str_to_list / pa_list_copy /
    # 空表 pa_list_new(0, kind)）；返回值是新堆值，push_temp 口径 = borrowed。
    if cnm == "list":
        argsl: list[Node] = maybe_grp(n, "args:")
        if len(argsl) == 0:
            unsup("list() 空表（stage0 结果类型 list[unknown]）未建模")
        if len(argsl) != 1:
            unsup("list argument count")
        atl: str = expr_type(m, env, argsl[0])
        if atl == IR_STR:
            avl: int = gen_expr(m, f, env, argsl[0])
            rvl: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [avl])
            rc_temp_push_borrowed(m, f, rvl)
            return rvl
        if ty_is_list_ty(atl) == 1:
            avl2: int = gen_expr(m, f, env, argsl[0])
            rvl2: int = e_call_rt(m, f, "pa_list_copy", atl, [avl2])
            rc_temp_push_borrowed(m, f, rvl2)
            return rvl2
        unsup("list(" + atl + ")")
    if cnm == "str":
        args11: list[Node] = maybe_grp(n, "args:")
        if len(args11) != 1:
            unsup("str argument count")
        at11: str = expr_type(m, env, args11[0])
        if at11 != IR_STR and at11 != IR_FLOAT and at11 != IR_INT and at11 != IR_BOOL:
            unsup("str() on " + at11)
        av11: int = gen_expr(m, f, env, args11[0])
        if at11 == IR_STR:
            return av11
        r11: int = explicit_convert(m, f, av11, at11, IR_STR)
        rc_temp_push(m, f, r11)
        return r11
    if cnm == "abs":
        args5: list[Node] = maybe_grp(n, "args:")
        if len(args5) != 1:
            unsup("abs argument count")
        at5: str = expr_type(m, env, args5[0])
        av5: int = gen_expr(m, f, env, args5[0])
        if at5 == IR_FLOAT:
            return e_call_rt(m, f, "pa_math_fabs", IR_FLOAT, [av5])
        if at5 != IR_INT and at5 != IR_BOOL:
            unsup("abs on " + at5)
        return e_call_rt(m, f, "pa_abs_i64", IR_INT, [av5])
    if cnm == "round":
        argsr: list[Node] = maybe_grp(n, "args:")
        if len(argsr) == 0 or len(argsr) > 2:
            unsup("round argument count")
        atr: str = expr_type(m, env, argsr[0])
        if atr != IR_FLOAT:
            unsup("round on " + atr)
        avr: int = gen_expr(m, f, env, argsr[0])
        nr: int = 0
        if len(argsr) == 2:
            nty: str = expr_type(m, env, argsr[1])
            nr = gen_expr(m, f, env, argsr[1])
            nr = coerce(m, f, nr, nty, IR_INT)
        else:
            nr = e_const_int(m, f, 0)
        rvr: int = e_call_rt(m, f, "pa_round_f64", IR_FLOAT, [avr, nr])
        if len(argsr) == 1:
            # round(float) 的结果是 int（stage0：round_f64 → convert int）。
            return explicit_convert(m, f, rvr, IR_FLOAT, IR_INT)
        return rvr
    if cnm == "sum":
        args6: list[Node] = maybe_grp(n, "args:")
        if len(args6) != 1:
            unsup("sum argument count")
        st6: str = expr_type(m, env, args6[0])
        if st6 != "list[int]":
            unsup("sum on " + st6)
        sv6: int = gen_expr(m, f, env, args6[0])
        zero6: int = e_const_int(m, f, 0)
        return e_call_rt(m, f, "pa_list_sum_i64", IR_INT, [sv6, zero6])
    if cnm == "repr":
        args7: list[Node] = maybe_grp(n, "args:")
        if len(args7) != 1:
            unsup("repr argument count")
        rt7: str = expr_type(m, env, args7[0])
        if rt7 != IR_STR:
            unsup("repr on " + rt7)
        rv7: int = gen_expr(m, f, env, args7[0])
        r7: int = e_call_rt(m, f, "pa_repr_str", IR_STR, [rv7])
        rc_temp_push_borrowed(m, f, r7)
        return r7
    if cnm == "format":
        # R37 G13：format(v, spec) → pa_fmt_*(v, spec)（def_heap：写槽 take）。
        argsf: list[Node] = maybe_grp(n, "args:")
        if len(argsf) != 2:
            unsup("format argument count")
        atf: str = expr_type(m, env, argsf[0])
        stf: str = expr_type(m, env, argsf[1])
        if stf != IR_STR:
            unsup("format spec type " + stf)
        fnf: str = fmt_fn_for(atf)
        vf: int = gen_expr(m, f, env, argsf[0])
        sf: int = gen_expr(m, f, env, argsf[1])
        rf: int = e_call_rt(m, f, fnf, IR_STR, [vf, sf])
        rc_temp_push(m, f, rf)
        return rf
    if cnm == "ord":
        argso: list[Node] = maybe_grp(n, "args:")
        if len(argso) != 1:
            unsup("ord argument count")
        ato: str = expr_type(m, env, argso[0])
        if ato != IR_STR:
            unsup("ord(" + ato + ")")
        avo: int = gen_expr(m, f, env, argso[0])
        # 返回值是 int：stage0 不 push_temp。
        return e_call_rt(m, f, "pa_ord", IR_INT, [avo])
    if cnm == "chr":
        argsc: list[Node] = maybe_grp(n, "args:")
        if len(argsc) != 1:
            unsup("chr argument count")
        atc: str = expr_type(m, env, argsc[0])
        if atc != IR_INT and atc != IR_BOOL:
            unsup("chr(" + atc + ")")
        avc: int = gen_expr(m, f, env, argsc[0])
        avc = coerce(m, f, avc, atc, IR_INT)
        # 返回值是新串：stage0 只 push_temp（不登记 fresh）。
        rvc: int = e_call_rt(m, f, "pa_chr", IR_STR, [avc])
        rc_temp_push_borrowed(m, f, rvc)
        return rvc
    if cnm == "sorted":
        args8: list[Node] = maybe_grp(n, "args:")
        if len(args8) != 1:
            unsup("sorted argument count")
        st8: str = expr_type(m, env, args8[0])
        if st8 != "list[int]":
            unsup("sorted on " + st8)
        rev8: int = 0
        ig8: int = 0
        while ig8 < len(n.groups):
            gl: str = n.groups[ig8].label
            if gl[0:8] == "keyword " and gl != "args:":
                if gl != "keyword reverse:":
                    unsup("sorted keyword")
                kv: list[Node] = n.groups[ig8].kids
                if len(kv) != 1:
                    unsup("sorted keyword reverse shape")
                ktxt: str = kv[0].head
                if ktxt == "Constant(True)":
                    rev8 = 1
                elif ktxt == "Constant(False)":
                    rev8 = 0
                else:
                    unsup("sorted reverse value")
            ig8 += 1
        sv8: int = gen_expr(m, f, env, args8[0])
        # stage0 的 pa_sorted_list 第 2 实参恒为 0；reverse=True 是排序后
        # 再发 pa_list_reverse（见 backend 的 sorted 调用序列）。
        zero8: int = e_const_int(m, f, 0)
        key8: int = e_const_str(m, f, intern_str(m, ""))
        r8: int = e_call_rt(m, f, "pa_sorted_list", "list[int]", [sv8, zero8, key8])
        rc_temp_push_borrowed(m, f, r8)
        if rev8 == 1:
            e_call_rt_void(m, f, "pa_list_reverse", [r8])
        return r8
    fi: int = fn_find(m, cnm)
    if fi <= 0:
        unsup("call to unknown function " + cnm)
    args: list[Node] = maybe_grp(n, "args:")
    want: list[str] = m.fn_params[fi - 1]
    if len(args) != len(want):
        unsup("call argument count mismatch: " + cnm)
    callee: int = gen_expr(m, f, env, fn0)
    argvs: list[int] = []
    atys: list[str] = []
    i: int = 0
    while i < len(args):
        # R39：空 list 字面量实参按形参类型定型（stage0 typed_literal 口径）。
        expw3: str = m.expect
        m.expect = want[i]
        atys.append(expr_type(m, env, args[i]))
        argvs.append(gen_expr(m, f, env, args[i]))
        m.expect = expw3
        i += 1
    # stage0：实参全部求值后再按位置 coerce 到形参类型（-O0 指令序）。
    i = 0
    while i < len(args):
        argvs[i] = coerce(m, f, argvs[i], atys[i], want[i])
        i += 1
    rtyv: str = m.fn_rets[fi - 1]
    res: int = e_call_direct(m, f, m.fn_expected[fi - 1], rtyv, argvs)
    if is_heap(rtyv):
        # 调用的堆返回值带一份临时栈引用（语句边界 cleanup 兜底）。
        rc_temp_push(m, f, res)
    return res

# ── 局部名收集（复刻 typecheck hoist_scope_bindings 的遍历顺序）────────────
def hoist_add_target(tg: Node, out: list[str]) -> None:
    if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
        return  # 属性赋值不是局部名绑定（R34 类字段）
    if tg.kind == "BIN" and tg.head == "Subscript":
        return  # 下标赋值不引入名字（R35 list[str]/list[int] 元素写）
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        unsup("destructuring / non-name assignment target")
    nm: str = head_args(tg.head)
    i: int = 0
    while i < len(out):
        if out[i] == nm:
            return
        i += 1
    out.append(nm)


def hoist_collect(stmts: list[Node], out: list[str]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        hoist_add_target(st.groups[j].kids[0], out)
                    j += 1
            elif h == "AnnAssign" or h[0:10] == "AugAssign(":
                hoist_add_target(grp(st, "target:")[0], out)
            else:
                unsup("statement " + h)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    hoist_collect(st.groups[j].kids, out)
                elif st.groups[j].label == "orelse:":
                    # stage0 typecheck 的 hoist 走 if/else 两个体：else 里
                    # 首次绑定的局部名也必须进槽集合（否则赋值落到全局表）。
                    hoist_collect(st.groups[j].kids, out)
                j += 1
        elif k == "WHILE":
            hoist_collect(grp(st, "body:"), out)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                hoist_collect(og, out)
        elif k == "FOR":
            hoist_add_target(grp(st, "target:")[0], out)
            hoist_collect(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                hoist_collect(og2, out)
        elif k == "FUNCDEF":
            unsup("nested function definition")
        elif k == "TRY":
            hoist_collect(grp(st, "body:"), out)
            j = 0
            while j < len(st.groups):
                if st.groups[j].label[0:7] == "except ":
                    hoist_collect(st.groups[j].kids, out)
                elif st.groups[j].label == "finally:":
                    hoist_collect(st.groups[j].kids, out)
                j += 1
            hoist_collect(st.elsebody, out)
        i += 1


def written_names_add(tg: Node, out: list[str]) -> None:
    # 函数体内的 StoreSlot 目标名（属性/下标目标不是槽写）。
    if tg.kind == "BIN":
        return
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        return
    nm: str = head_args(tg.head)
    i: int = 0
    while i < len(out):
        if out[i] == nm:
            return
        i += 1
    out.append(nm)


def written_names(stmts: list[Node], out: list[str]) -> None:
    # 本子集全部可能写槽的名字来源：Assign/AnnAssign/AugAssign 目标、for 目标，
    # 以及 if/while/for 的各分支体。用途：判定哪些堆形参要走「入口 retain +
    # 出口 release」（stage0 finalize_param_borrows 只删只读形参那对指令）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        written_names_add(st.groups[j].kids[0], out)
                    j += 1
            elif h == "AnnAssign" or h[0:10] == "AugAssign(":
                written_names_add(grp(st, "target:")[0], out)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                gl: str = st.groups[j].label
                if gl == "body:" or gl == "orelse:":
                    written_names(st.groups[j].kids, out)
                j += 1
        elif k == "WHILE":
            written_names(grp(st, "body:"), out)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                written_names(og, out)
        elif k == "FOR":
            written_names_add(grp(st, "target:")[0], out)
            written_names(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                written_names(og2, out)
        i += 1


def param_stored_list(pn: list[str], pt: list[str], body: list[Node]) -> list[int]:
    # 被函数体写过的堆形参（形参序号）→ f.param_stored。
    w: list[str] = []
    written_names(body, w)
    out: list[int] = []
    i: int = 0
    while i < len(pn):
        if is_heap(pt[i]) == 1:
            j: int = 0
            while j < len(w):
                if w[j] == pn[i]:
                    out.append(i)
                    j = len(w)
                else:
                    j += 1
        i += 1
    return out


def emit_param_prolog(m: IrMod, f: IrFn) -> None:
    # stage0 inc_params：入口按形参序对每个堆形参发 `load.slot + pa_rc_inc`；
    # 只读形参这一对随后被 finalize_param_borrows 删除（只剩 load 的 vreg
    # 空洞），被写过的形参保留。两种形态各消耗一个 vreg，编号必须一致。
    f.param_slots = f.params
    i: int = 0
    while i < len(f.param_ty):
        if is_heap(f.param_ty[i]) == 1:
            if param_slot_stored(f, f.params[i]) == 1:
                lv: int = e_load_slot(m, f, f.params[i], f.param_ty[i])
                rc_inc(m, f, lv)
            else:
                fn_alloc(f)
        i += 1


def collect_global_names(stmts: list[Node], out: list[str]) -> None:
    # 函数体内的 global 声明：这些名字不得在局部提升（stage0 typecheck 的
    # hoist_globals 同口径）。本子集只用于把 global 名字从局部槽集合里排除。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LEAF" and st.head[0:7] == "Global ":
            j: int = 0
            while j < len(st.imp_names):
                nmg: str = st.imp_names[j]
                v: int = 0
                foundg: int = 0
                while v < len(out):
                    if out[v] == nmg:
                        foundg = 1
                    v += 1
                if foundg == 0:
                    out.append(nmg)
                j += 1
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    collect_global_names(st.groups[j].kids, out)
                j += 1
        elif k == "WHILE":
            collect_global_names(grp(st, "body:"), out)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                collect_global_names(og, out)
        elif k == "FOR":
            collect_global_names(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                collect_global_names(og2, out)
        elif k == "TRY":
            collect_global_names(grp(st, "body:"), out)
            j = 0
            while j < len(st.groups):
                if st.groups[j].label[0:7] == "except ":
                    collect_global_names(st.groups[j].kids, out)
                elif st.groups[j].label == "finally:":
                    collect_global_names(st.groups[j].kids, out)
                j += 1
            collect_global_names(st.elsebody, out)
        i += 1


# ── 局部类型推断（顺序与 typecheck 的语句遍历一致）─────────────────────
def infer_targets(m: IrMod, env: Env, st: Node, ty: str) -> None:
    j: int = 0
    while j < len(st.groups):
        if st.groups[j].label == "target:":
            tg: Node = st.groups[j].kids[0]
            if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
                j += 1
                continue
            if tg.kind == "BIN" and tg.head == "Subscript":
                j += 1
                continue
            if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
                unsup("non-name assignment target")
            nm0: str = head_args(tg.head)
            if env.find(nm0) < 0:
                env.set(nm0, ty)
            else:
                env.set(nm0, infer_join(env.get(nm0), ty))
        j += 1


def infer_join(a: str, b: str) -> str:
    # typecheck 的变量类型在一次绑定后固定（int→float 重绑定被 typecheck 拒绝）；
    # bool→int 合法，槽类型归一为 int。
    if a == b:
        return a
    if (a == IR_INT and b == IR_BOOL) or (a == IR_BOOL and b == IR_INT):
        return IR_INT
    # 其余保持已绑定类型：float 变量赋 int 字面量需要 coerce（annotated 场景）；
    # int 变量赋 float 值在 stage0 typecheck 已拒绝，这里后续 coerce fail-closed。
    return a


def infer_stmt(m: IrMod, env: Env, st: Node) -> None:
    k: str = st.kind
    if k == "LABELED":
        h: str = st.head
        if h == "AnnAssign":
            ty: str = ann_ty(grp(st, "annotation:")[0])
            tg: Node = grp(st, "target:")[0]
            # R38 G21：self.x: T = v —— stage0 把它当字段标注（add_implicit_field
            # want=ann）。目标不绑定局部名，降级走 gen_assign_to 的属性路径。
            if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
                return
            if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
                unsup("non-name annotated target")
            env.set(head_args(tg.head), ty)
            return
        if h == "Assign":
            vals: list[Node] = grp(st, "value:")
            # R37 G11：目标类型作为空容器字面量的期望类型（infer 阶段同口径）。
            expi: str = m.expect
            tgx: Node = grp(st, "target:")[0]
            exptx: str = assign_target_ty(m, env, tgx)
            if exptx != "":
                m.expect = exptx
            ty2: str = expr_type(m, env, vals[0])
            m.expect = expi
            infer_targets(m, env, st, ty2)
            return
        if h[0:10] == "AugAssign(":
            # augassign 不引入新名字：目标必须已在 env（局部）或全局表里。
            # R37 G20：属性/下标目标不绑定名字（与 Assign 的 infer_targets 同口径）。
            tg3: Node = grp(st, "target:")[0]
            if tg3.kind == "BIN" and tg3.head[0:11] == "Attribute(.":
                return
            if tg3.kind == "BIN" and tg3.head == "Subscript":
                return
            if tg3.kind != "LEAF" or tg3.head[0:5] != "Name(":
                unsup("non-name augassign target")
            if env.find(head_args(tg3.head)) < 0 and gfind(m, head_args(tg3.head)) < 0:
                unsup("augassign to unknown name " + head_args(tg3.head))
            return
        unsup("statement " + h)
    elif k == "IF":
        j: int = 0
        while j < len(st.groups):
            if st.groups[j].label == "body:":
                infer_stmts(m, env, st.groups[j].kids)
            elif st.groups[j].label == "orelse:":
                # 与 hoist 同口径：else 体的绑定也要推断类型（stage0 同）。
                infer_stmts(m, env, st.groups[j].kids)
            j += 1
    elif k == "WHILE":
        infer_stmts(m, env, grp(st, "body:"))
        og: list[Node] = maybe_grp(st, "orelse:")
        if len(og) > 0:
            infer_stmts(m, env, og)
    elif k == "FOR":
        tg2: Node = grp(st, "target:")[0]
        if tg2.kind != "LEAF" or tg2.head[0:5] != "Name(":
            unsup("non-name for target")
        it2: Node = grp(st, "iter:")[0]
        fty2: str = IR_INT
        is_rng2: int = 0
        if it2.kind == "CALL":
            rfk2: list[Node] = grp(it2, "func:")
            if len(rfk2) == 1 and rfk2[0].kind == "LEAF" and rfk2[0].head == "Name(range)":
                is_rng2 = 1
        if is_rng2 == 0:
            ity2: str = expr_type(m, env, it2)
            # R38 heapval：循环变量类型 = 容器元素类型（list[类]/list[list]/…）；
            # str 迭代产出单码点 str。
            ety2: str = container_elem_ty(ity2)
            if ety2 != "":
                fty2 = ety2
            elif ity2 == IR_STR:
                fty2 = IR_STR
            elif ity2 == "bytes":
                fty2 = IR_INT
            elif ty_is_tuple_ty(ity2) == 1:
                ets2: list[str] = tuple_elem_tys(ity2)
                if len(ets2) == 0:
                    unsup("for iterable type " + ity2)
                fty2 = ets2[0]
                ei2: int = 1
                while ei2 < len(ets2):
                    if ets2[ei2] != fty2:
                        unsup("for iterable type " + ity2)
                    ei2 += 1
            elif ty_is_dict_ty(ity2) == 1:
                fty2 = dict_key_ty(ity2)
            else:
                unsup("for iterable type " + ity2)
        env.set(head_args(tg2.head), fty2)
        infer_stmts(m, env, grp(st, "body:"))
        og2: list[Node] = maybe_grp(st, "orelse:")
        if len(og2) > 0:
            infer_stmts(m, env, og2)
    elif k == "FUNCDEF":
        unsup("nested function definition")
    elif k == "TRY":
        infer_stmts(m, env, grp(st, "body:"))
        gi: int = 0
        while gi < len(st.groups):
            lab: str = st.groups[gi].label
            if lab[0:7] == "except ":
                infer_stmts(m, env, st.groups[gi].kids)
            elif lab == "finally:":
                infer_stmts(m, env, st.groups[gi].kids)
            gi += 1
        infer_stmts(m, env, st.elsebody)
    elif k == "BIN":
        pass


def infer_stmts(m: IrMod, env: Env, stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        infer_stmt(m, env, stmts[i])
        i += 1


def assign_target_ty(m: IrMod, env: Env, tg: Node) -> str:
    # 赋值目标的静态类型（空容器字面量的期望类型来源）。推不出返回空串。
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        nm: str = head_args(tg.head)
        vi: int = env.find(nm)
        if vi >= 0:
            return env.tys[vi]
        gi: int = gfind(m, nm)
        if gi >= 0:
            return m.globals_t[gi]
        return ""
    if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
        attr: str = tg.head[11:len(tg.head) - 1]
        bty: str = expr_type(m, env, tg.kids[0])
        ci: int = cls_find(bty)
        if ci < 0:
            return ""
        fi: int = cls_field_find(CLASSES[ci], attr)
        if fi < 0:
            return ""
        return CLASSES[ci].field_tys[fi]
    if tg.kind == "BIN" and tg.head == "Subscript":
        bt: str = expr_type(m, env, tg.kids[0])
        if dict_key_ty(bt) != "":
            return dict_val_ty(bt)
        return container_elem_ty(bt)
    return ""


# ── 语句降级 ────────────────────────────────────────────────────────
def gen_assign_to(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str) -> None:
    if tg.kind == "BIN" and tg.head == "Subscript":
        bt0: str = expr_type(m, env, tg.kids[0])
        if dict_key_ty(bt0) != "":
            # R37 G11：dict 下标写 → 先求基址、再求键；堆键/堆值 retain 后
            # pa_dict_set（stage0 expr_assign_target.cpp 同序）。
            kty0: str = dict_key_ty(bt0)
            vty0d: str = dict_val_ty(bt0)
            base_d0: int = gen_expr(m, f, env, tg.kids[0])
            kt0: str = expr_type(m, env, tg.kids[1])
            idx_d0: int = gen_expr(m, f, env, tg.kids[1])
            idx_d0 = coerce(m, f, idx_d0, kt0, kty0)
            v = coerce(m, f, v, vty, vty0d)
            if is_heap(kty0) == 1:
                retain_elem(m, f, idx_d0)
            if is_heap(vty0d) == 1:
                retain_elem(m, f, v)
            e_call_rt_void(m, f, "pa_dict_set", [base_d0, idx_d0, v])
            return
        et0: str = container_elem_ty(bt0)
        if et0 == "":
            unsup("index assignment base type")
        # stage0 的下标写入求值序：值（调用方已算）→ 基址 → 下标。
        base: int = gen_expr(m, f, env, tg.kids[0])
        idx: int = gen_expr(m, f, env, tg.kids[1])
        v = coerce(m, f, v, vty, et0)
        if is_heap(et0):
            retain_elem(m, f, v)
        e_index_set(m, f, base, idx, v)
        return
    if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
        attr: str = tg.head[11:len(tg.head) - 1]
        bt: str = expr_type(m, env, tg.kids[0])
        ci: int = cls_find(bt)
        if ci < 0:
            unsup("attribute assignment base " + bt)
        fi2: int = cls_field_find(CLASSES[ci], attr)
        if fi2 < 0:
            unsup("attribute ." + attr + " is not a field (class attribute assignment)")
        # stage0 的字段写入求值序：值（调用方已算）→ 基址。
        fty: str = CLASSES[ci].field_tys[fi2]
        base2: int = gen_expr(m, f, env, tg.kids[0])
        v = coerce(m, f, v, vty, fty)
        store_field(m, f, fty, base2, 8 * (1 + fi2), v)
        return
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        unsup("assignment target")
    nm: str = head_args(tg.head)
    s: int = fn_slot_find(f, nm)
    if s >= 0:
        ty2: str = f.slot_ty[s]
        v = coerce(m, f, v, vty, ty2)
        if is_heap(ty2):
            # 堆局部槽持有引用：fresh 值 take 转移，否则 retain；覆盖前 dec 旧值。
            if fresh_take(f, v) == 1:
                rc_temp_take(m, f, v)
                f.rc_pushes -= 1
            else:
                rc_inc(m, f, v)
            old2: int = e_load_slot(m, f, s, ty2)
            e_store_slot(m, f, s, v)
            rc_dec(m, f, old2)
            return
        e_store_slot(m, f, s, v)
        return
    gi: int = gfind(m, nm)
    if gi < 0:
        unsup("assignment to unknown global " + nm)
    v = coerce(m, f, v, vty, m.globals_t[gi])
    store_global(m, f, gi, v)


def aug_bin_kind(op: str) -> str:
    if op == "+=":
        return "add"
    if op == "-=":
        return "sub"
    if op == "*=":
        return "mul"
    if op == "/=":
        return "div"
    if op == "//=":
        return "floordiv"
    if op == "%=":
        return "mod"
    if op == "**=":
        return "pow"
    if op == "&=":
        return "and"
    if op == "|=":
        return "or"
    if op == "^=":
        return "xor"
    if op == "<<=":
        return "shl"
    if op == ">>=":
        return "shr"
    unsup("augassign op " + op)
    return ""


def gen_augassign(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # stage0 的 AugAssign 形态：先 load 目标，再求值 RHS，bin 运算，写回目标。
    h: str = n.head
    op: str = h[10:len(h) - 1]
    tg: Node = grp(n, "target:")[0]
    # R37 G20：属性目标（self.x += v）——先 field.get 读旧值，写回走
    # gen_assign_to 的属性分支（set 前重新求值基址，stage0 指令序）。
    if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
        pass
    elif tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        unsup("non-name augassign target")
    tty: str = expr_type(m, env, tg)
    val: Node = grp(n, "value:")[0]
    vty: str = expr_type(m, env, val)
    if tty == IR_STR:
        # str += str：stage0 走 pa_str_concat 运行时调用（str_iadd 专用路径），
        # 结果按「非 fresh」处理（rc_inc 后写回全局）。
        if op != "+=":
            unsup("augassign on str: " + op)
        if vty != IR_STR:
            unsup("augassign str rhs " + vty)
        nm: str = head_args(tg.head)
        sl: int = fn_slot_find(f, nm)
        if sl >= 0:
            a1: int = gen_expr(m, f, env, tg)
            b1: int = gen_expr(m, f, env, val)
            v1: int = e_call_rt(m, f, "pa_str_concat", IR_STR, [a1, b1])
            rc_inc(m, f, v1)
            old1: int = e_load_slot(m, f, sl, IR_STR)
            e_store_slot(m, f, sl, v1)
            rc_dec(m, f, old1)
            return
        gi: int = gfind(m, nm)
        if gi < 0:
            unsup("augassign to unknown global " + nm)
        a: int = gen_expr(m, f, env, tg)
        b: int = gen_expr(m, f, env, val)
        v0: int = e_call_rt(m, f, "pa_str_concat", IR_STR, [a, b])
        rc_inc(m, f, v0)
        old: int = e_load_global(m, f, gi, IR_STR)
        e_store_global_raw(m, f, gi, v0)
        rc_dec(m, f, old)
        return
    if tty == IR_FLOAT:
        # stage0 lower_aug_assign：先按目标类型 coerce RHS，再走 binop 的
        # 「按 AST 类型 coerce 两侧」——int 常量因此出现两次 convert（逐字节契约）。
        if vty != IR_INT and vty != IR_FLOAT:
            unsup("augassign rhs type " + vty)
        bop0: str = aug_bin_kind(op)
        if bop0 != "add" and bop0 != "sub" and bop0 != "mul" and bop0 != "div" and bop0 != "floordiv" and bop0 != "mod" and bop0 != "pow":
            unsup("float augassign op " + op)
        cur0: int = gen_expr(m, f, env, tg)
        rv0: int = gen_expr(m, f, env, val)
        rv0 = coerce(m, f, rv0, vty, tty)
        cur0 = coerce(m, f, cur0, tty, IR_FLOAT)
        rv0 = coerce(m, f, rv0, vty, IR_FLOAT)
        r1: int = e_bin_ty(m, f, bop0, IR_FLOAT, cur0, rv0)
        gen_assign_to(m, f, env, tg, r1, IR_FLOAT)
        return
    if tty != IR_INT:
        unsup("augassign on " + tty)
    if vty != IR_INT and vty != IR_BOOL:
        unsup("augassign rhs type " + vty)
    cur: int = gen_expr(m, f, env, tg)
    rv: int = gen_expr(m, f, env, val)
    r: int = e_bin(m, f, aug_bin_kind(op), cur, rv)
    gen_assign_to(m, f, env, tg, r, IR_INT)


def gen_stmts(m: IrMod, f: IrFn, env: Env, stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        gen_stmt(m, f, env, stmts[i])
        i += 1


def gen_if(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    end: int = fn_new_block(f, "if.end")
    i: int = 0
    while i < len(n.groups):
        g: Group = n.groups[i]
        if g.label == "branch(test):":
            if i + 1 >= len(n.groups):
                unsup("malformed if")
            # 分支条件按「分支自身」的行号发射：stage0 对 elif 展开成嵌套 If，
            # 其 lineno 是 elif 关键字行（不是外层 if 行，也不是上一条语句行）。
            # 自举 AST 把一个 If 的多个分支存在同一节点里，行号由 parser 记在
            # branch_lines（第 i//2 个分支）。
            bi_line: int = i // 2
            if bi_line < len(n.branch_lines):
                m.cur_line = n.branch_lines[bi_line]
                # gen_expr 入口会用 m.expr_line 覆盖 cur_line（模拟 stage0 表达式
                # 节点自带行号）；elif 分支必须把它一起改成 elif 行，否则会被
                # 上一个语句的 expr_line（then 体最后一句）覆盖。
                m.expr_line = n.branch_lines[bi_line]
            c: int = gen_expr(m, f, env, g.kids[0])
            cty: str = expr_type(m, env, g.kids[0])
            c = truth_val(m, f, env, c, cty)
            then_b: int = fn_new_block(f, "if.then")
            has_more: int = 0
            has_else: int = 0
            if i + 2 < len(n.groups):
                if n.groups[i + 2].label == "branch(test):":
                    has_more = 1
                elif n.groups[i + 2].label == "orelse:":
                    has_else = 1
            next_b: int = end
            if has_more == 1:
                next_b = fn_new_block(f, "if.next")
            elif has_else == 1:
                next_b = fn_new_block(f, "if.else")
            e_branch(m, f, c, then_b, next_b)
            fn_switch(f, then_b)
            gen_stmts(m, f, env, n.groups[i + 1].kids)
            if not fn_term(f):
                e_jump(m, f, end)
            fn_switch(f, next_b)
            i += 2
        elif g.label == "orelse:":
            gen_stmts(m, f, env, g.kids)
            if not fn_term(f):
                e_jump(m, f, end)
            i += 1
        else:
            unsup("if group " + g.label)
    fn_switch(f, end)


def rc_mark_emit(m: IrMod, f: IrFn) -> list[int]:
    # rc_mark_at：在当前块尾发 `%m = call.rt pa_rc_mark()`，记下 (vreg, block, pos)
    # 供循环水位「完全无临时堆值时整条删除」用（vreg 编号空洞保留）。
    v: int = fn_alloc(f)
    b: int = f.cur
    r: Rec = Rec()
    r.op = "call.rt"
    r.text = vs(v) + " = call.rt pa_rc_mark()"
    r.dst = v
    r.typ = IR_INT
    r.line = m.cur_line
    f.blocks[b].insts.append(r)
    return [v, b, len(f.blocks[b].insts) - 1]


def rc_mark_erase(f: IrFn, info: list[int]) -> None:
    v: int = info[0]
    b: int = info[1]
    p: int = info[2]
    insts: list[Rec] = f.blocks[b].insts
    if p >= 0 and p < len(insts):
        if insts[p].op == "call.rt" and insts[p].dst == v:
            insts.pop(p)
    target: str = "_ = call.rt pa_rc_cleanup(" + vs(v) + ")"
    bi: int = 0
    while bi < len(f.blocks):
        src: list[Rec] = f.blocks[bi].insts
        dst: list[Rec] = []
        ii: int = 0
        while ii < len(src):
            if src[ii].op == "call.rt" and src[ii].text == target:
                ii += 1
                continue
            dst.append(src[ii])
            ii += 1
        f.blocks[bi].insts = dst
        bi += 1


def gen_while(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    cond: int = fn_new_block(f, "while.cond")
    body: int = fn_new_block(f, "while.body")
    end: int = fn_new_block(f, "while.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if len(og) > 0:
        orelse = fn_new_block(f, "while.else")
    # 循环水位 mark（stage0 lower_while）：body 入口 + orelse/end 各一次 cleanup；
    # 条件与循环体都不产生临时堆值时整条脚手架删除（只留 vreg 空洞）。
    loop_mark: list[int] = rc_mark_emit(m, f)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    m.cur_line = n.line
    pushes_before_cond: int = f.rc_pushes
    c: int = gen_expr(m, f, env, grp(n, "cond:")[0])
    cty: str = expr_type(m, env, grp(n, "cond:")[0])
    c = truth_val(m, f, env, c, cty)
    e_branch(m, f, c, body, orelse)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
    f.loops_end.append(end)
    f.loops_cont.append(cond)
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    if not fn_term(f):
        e_jump(m, f, cond)
    fn_switch(f, orelse)
    rc_cleanup(m, f, loop_mark[0])
    if len(og) > 0:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    if f.rc_pushes == pushes_before_cond:
        rc_mark_erase(f, loop_mark)


def const_int_node(n: Node) -> int:
    if n.kind == "LEAF" and n.head[0:9] == "Constant(":
        inner: str = const_inner(n.head)
        if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
            unsup("expected int constant")
        if inner.find(".") >= 0 or inner.find("big") >= 0 or inner.find("u64") >= 0 or inner.find("e") >= 0:
            unsup("expected int constant")
        return int(inner)
    if n.kind == "BIN" and n.head == "UnaryOp(-)":
        return -const_int_node(n.kids[0])
    unsup("expected int constant")
    return 0


def range_call_args(n: Node) -> list[Node]:
    if n.kind != "CALL":
        unsup("for 迭代源（只支持 range）")
    fk: list[Node] = grp(n, "func:")
    if len(fk) != 1:
        unsup("range call shape")
    if fk[0].kind != "LEAF" or fk[0].head != "Name(range)":
        unsup("for 迭代源（只支持 range）")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 3:
        unsup("range() 参数个数（只支持 1~3）")
    if len(n.groups) > 2:
        unsup("range() keyword 参数")
    return args


def gen_for(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    tg: Node = grp(n, "target:")[0]
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        unsup("for target")
    iter_n: Node = grp(n, "iter:")[0]
    is_range: int = 0
    if iter_n.kind == "CALL":
        rfk: list[Node] = grp(iter_n, "func:")
        if len(rfk) == 1 and rfk[0].kind == "LEAF" and rfk[0].head == "Name(range)":
            is_range = 1
    if is_range == 0:
        ity: str = expr_type(m, env, iter_n)
        # R38 heapval：序列迭代（list[...] / str）统一走 index 循环
        # （stage0 lower_for_seq）。元素是堆值（str/类/list/dict/tuple）时
        # 循环变量按借用 rc_inc 一次再覆盖旧值 —— 与 list[str] 同口径。
        if ty_is_list_ty(ity) == 1:
            if container_elem_ty(ity) == "":
                unsup("for element type " + ity)
            gen_for_seq(m, f, env, n, tg, iter_n, 0)
            return
        if ity == IR_STR:
            gen_for_seq(m, f, env, n, tg, iter_n, 1)
            return
        if ty_is_dict_ty(ity) == 1:
            gen_for_dict(m, f, env, n, tg, iter_n)
            return
        if ity == "bytes":
            # stage0：bytes 迭代先物化成 list[int]（BytesToList）再走 list 路径。
            gen_for_seq(m, f, env, n, tg, iter_n, 2)
            return
        if ty_is_tuple_ty(ity) == 1:
            # stage0：定长 tuple 迭代按下标取；元素类型不同时 stage0 推 unknown
            # （本子集不建模 unknown 循环变量）→ 只支持同构 tuple，异构 fail-closed。
            gen_for_seq(m, f, env, n, tg, iter_n, 3)
            return
        unsup("for iterable type " + ity)
    args: list[Node] = range_call_args(iter_n)
    step: int = 1
    neg: int = 0
    if len(args) == 3:
        # 3 参 range：步长必须是整型常量（IR 的 cmp 方向/增量都按常量步长生成）。
        sn: Node = args[2]
        step = const_int_node(sn)
        if step == 0:
            unsup("range step zero")
        if step < 0:
            neg = 1
    start: int = 0
    if len(args) == 1:
        start = e_const_int(m, f, 0)
    else:
        start = gen_expr(m, f, env, args[0])
    stop_arg: Node = args[0]
    if len(args) > 1:
        stop_arg = args[1]
    stop: int = gen_expr(m, f, env, stop_arg)
    ctr: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ctr, start)
    cond: int = fn_new_block(f, "for.cond")
    body: int = fn_new_block(f, "for.body")
    incr: int = fn_new_block(f, "for.incr")
    end: int = fn_new_block(f, "for.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if len(og) > 0:
        orelse = fn_new_block(f, "for.else")
    fn_alloc(f)  # loop_mark（vreg 空洞）
    e_jump(m, f, cond)
    fn_switch(f, cond)
    cv: int = e_load_slot(m, f, ctr, IR_INT)
    cmp_kind: str = "lt"
    if neg == 1:
        cmp_kind = "gt"
    cc: int = e_cmp(m, f, cmp_kind, cv, stop)
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    iv: int = e_load_slot(m, f, ctr, IR_INT)
    gen_assign_to(m, f, env, tg, iv, IR_INT)
    f.loops_end.append(end)
    f.loops_cont.append(incr)
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    if not fn_term(f):
        e_jump(m, f, incr)
    fn_switch(f, incr)
    iv2: int = e_load_slot(m, f, ctr, IR_INT)
    step_v: int = e_const_int(m, f, step)
    iv3: int = e_bin(m, f, "add", iv2, step_v)
    e_store_slot(m, f, ctr, iv3)
    e_jump(m, f, cond)
    fn_switch(f, orelse)
    if len(og) > 0:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)


def gen_for_seq(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, iter_n: Node,
                kind: int) -> None:
    # R38 heapval：stage0 lower_for_seq 的逐字节复刻。
    #   kind=0 list[...]：index 循环 + 条件里每轮重读 len（patch_cond_reload_len）；
    #   kind=1 str      ：顺序游标 pa_str_char_at_cursor（每轮新码点串进临时栈）。
    # 循环水位 loop_mark：body/incr/orelse/end 各一次 cleanup；循环体净 push 为 0
    # 时整条脚手架删除（vreg 空洞保留）——与 stage0 erase_cleanup 同口径。
    ity: str = expr_type(m, env, iter_n)
    ety: str = container_elem_ty(ity)
    if kind == 1:
        ety = IR_STR
    if kind == 3:
        ets3: list[str] = tuple_elem_tys(ity)
        if len(ets3) == 0:
            unsup("for iterable type " + ity)
        ety = ets3[0]
        ei3: int = 1
        while ei3 < len(ets3):
            if ets3[ei3] != ety:
                unsup("for iterable type " + ity)
            ei3 += 1
    m.cur_line = n.line
    it: int = gen_expr(m, f, env, iter_n)
    if fresh_take(f, it) == 0:
        # 借用序列补一份引用交给临时栈（循环期间持有，语句边界 cleanup 释放）；
        # 新分配的值已经在临时栈上，无需再补。
        rc_inc(m, f, it)
        e_call_rt_void(m, f, "pa_rc_temp", [it])
        f.rc_pushes += 1
    if kind == 2:
        # stage0：bytes 物化成 list[int] 后按普通 list 迭代（元素类型 int）。
        xs: int = e_call_rt(m, f, "pa_bytes_to_list", "list[int]", [it])
        rc_temp_push_borrowed(m, f, xs)
        it = xs
        ety = IR_INT
        kind = 0
    nv: int = e_len(m, f, it)  # 死 vreg（list）；str 的 cond 拿它当上界
    ctr: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ctr, e_const_int(m, f, 0))
    cp: int = -1
    if kind == 1:
        # stage0 new_str_cursor：两个 int 临时槽（码点游标/字节偏移），先发两条
        # dead slot.addr 再存 -1/0；取过地址的槽不参与寄存器提升（SlotAddr）。
        cp = fn_slot_new(f, IR_INT)
        coff: int = fn_slot_new(f, IR_INT)
        e_slot_addr(m, f, cp)
        e_slot_addr(m, f, coff)
        e_store_slot(m, f, cp, e_const_int(m, f, -1))
        e_store_slot(m, f, coff, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "for.cond")
    body: int = fn_new_block(f, "for.body")
    incr: int = fn_new_block(f, "for.incr")
    end: int = fn_new_block(f, "for.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if len(og) > 0:
        orelse = fn_new_block(f, "for.else")
    pushes_before_loop: int = f.rc_pushes
    loop_mark: list[int] = rc_mark_emit(m, f)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    m.cur_line = n.line
    cv: int = e_load_slot(m, f, ctr, IR_INT)
    cc_rec: Rec = Rec()
    cc_rec.op = "cmp.lt"
    cc_rec.typ = IR_BOOL
    cc_rec.line = n.line
    cc: int = fn_alloc(f)
    cc_rec.dst = cc
    if kind == 0:
        # cond 的 len 是 patch_cond_reload_len 在**循环体生成之后**才分配的
        # vreg（行号 0，插在 cmp 之前、替换 cmp 右操作数）——编号必须照这个顺序。
        cc_rec.text = vs(cc) + " = cmp.lt " + vs(cv) + ", PENDING"
    else:
        # str/tuple/dict/set 不补 len：cond 直接用入口缓存的 len vreg。
        cc_rec.text = vs(cc) + " = cmp.lt " + vs(cv) + ", " + vs(nv)
    f.blocks[cond].insts.append(cc_rec)
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
    iv: int = e_load_slot(m, f, ctr, IR_INT)
    ev: int = -1
    if kind == 0 or kind == 3:
        ev = e_index_get(m, f, it, iv, ety)
    else:
        curp: int = e_slot_addr(m, f, cp)
        ev = e_call_rt(m, f, "pa_str_char_at_cursor", IR_STR, [it, iv, curp])
        # stage0 str_char_at：def + push_temp（**不进 fresh_vregs**）→ 写槽走 retain。
        rc_temp_push_borrowed(m, f, ev)
    gen_assign_to(m, f, env, tg, ev, ety)
    f.loops_end.append(end)
    f.loops_cont.append(incr)
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    if not fn_term(f):
        e_jump(m, f, incr)
    if kind == 0:
        # 循环体可能有副作用（改列表长度）→ 条件里的 len 每轮重读：
        # patch_cond_reload_len 在 body 之后分配 len_now vreg（行号 0），
        # 插到 cond 的 cmp 之前并替换 cmp 的右操作数。
        ln_now: int = fn_alloc(f)
        r_ln: Rec = Rec()
        r_ln.op = "len"
        r_ln.text = vs(ln_now) + " = len " + vs(it)
        r_ln.dst = ln_now
        r_ln.typ = IR_INT
        r_ln.line = 0
        f.blocks[cond].insts.insert(len(f.blocks[cond].insts) - 2, r_ln)
        cc_rec.text = vs(cc) + " = cmp.lt " + vs(cv) + ", " + vs(ln_now)
    fn_switch(f, incr)
    rc_cleanup(m, f, loop_mark[0])
    iv2: int = e_load_slot(m, f, ctr, IR_INT)
    one: int = e_const_int(m, f, 1)
    iv3: int = e_bin(m, f, "add", iv2, one)
    e_store_slot(m, f, ctr, iv3)
    e_jump(m, f, cond)
    fn_switch(f, orelse)
    rc_cleanup(m, f, loop_mark[0])
    if len(og) > 0:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    rc_cleanup(m, f, loop_mark[0])
    if f.rc_pushes == pushes_before_loop:
        rc_mark_erase(f, loop_mark)


def e_end_unreachable(m: IrMod, f: IrFn) -> None:
    # stage0 end_unreachable：raise 之后开一个无终结指令的死块（块名 unreachable）。
    fn_switch(f, fn_new_block(f, "unreachable"))


def e_raise_runtime(m: IrMod, f: IrFn, msg: str) -> None:
    # stage0 raise_rt(Raise)：pa_raise(const str "RuntimeError", const str msg)。
    t: int = e_const_str(m, f, intern_str(m, "RuntimeError"))
    mv: int = e_const_str(m, f, intern_str(m, msg))
    e_call_rt_void(m, f, "pa_raise", [t, mv])


def gen_for_dict(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, iter_n: Node) -> None:
    # R38 heapval：stage0 lower_for_seq 的 dict 形态（按键插入序迭代 key）。
    # 条件块里先查「大小变化 → RuntimeError」，再查「key 集合变化 → RuntimeError」
    # （pa_dict_version 版本槽），之后才是 i < len 的下标循环；key_at 返回借用。
    ity: str = expr_type(m, env, iter_n)
    kty: str = dict_key_ty(ity)
    if kty == "":
        unsup("dict key type " + ity)
    m.cur_line = n.line
    it: int = gen_expr(m, f, env, iter_n)
    if fresh_take(f, it) == 0:
        rc_inc(m, f, it)
        e_call_rt_void(m, f, "pa_rc_temp", [it])
        f.rc_pushes += 1
    nv: int = e_len(m, f, it)
    ctr: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ctr, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "for.cond")
    body: int = fn_new_block(f, "for.body")
    incr: int = fn_new_block(f, "for.incr")
    end: int = fn_new_block(f, "for.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if len(og) > 0:
        orelse = fn_new_block(f, "for.else")
    loop_mark: list[int] = rc_mark_emit(m, f)
    pushes_before_loop: int = f.rc_pushes
    # 版本槽：入口处记一次 pa_dict_version（循环内变 key 集合 → RuntimeError）。
    ver: int = fn_slot_new(f, IR_INT)
    ver0: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [it])
    e_store_slot(m, f, ver, ver0)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    m.cur_line = n.line
    cur_len: int = e_len(m, f, it)
    ne: int = e_cmp(m, f, "ne", cur_len, nv)
    changed: int = fn_new_block(f, "for.iter.changed")
    okb: int = fn_new_block(f, "for.iter.ok")
    e_branch(m, f, ne, changed, okb)
    fn_switch(f, changed)
    e_raise_runtime(m, f, "dictionary changed size during iteration")
    e_end_unreachable(m, f)
    fn_switch(f, okb)
    cur_v: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [it])
    old_v: int = e_load_slot(m, f, ver, IR_INT)
    ve: int = e_cmp(m, f, "ne", cur_v, old_v)
    kch: int = fn_new_block(f, "for.iter.keys")
    kok: int = fn_new_block(f, "for.iter.keys_ok")
    e_branch(m, f, ve, kch, kok)
    fn_switch(f, kch)
    e_raise_runtime(m, f, "dictionary keys changed during iteration")
    e_end_unreachable(m, f)
    fn_switch(f, kok)
    m.cur_line = n.line
    cv: int = e_load_slot(m, f, ctr, IR_INT)
    cc_rec: Rec = Rec()
    cc_rec.op = "cmp.lt"
    cc_rec.typ = IR_BOOL
    cc_rec.line = n.line
    cc: int = fn_alloc(f)
    cc_rec.dst = cc
    cc_rec.text = vs(cc) + " = cmp.lt " + vs(cv) + ", " + vs(nv)
    f.blocks[kok].insts.append(cc_rec)
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
    iv: int = e_load_slot(m, f, ctr, IR_INT)
    ev: int = e_call_rt(m, f, "pa_dict_key_at", kty, [it, iv])
    gen_assign_to(m, f, env, tg, ev, kty)
    f.loops_end.append(end)
    f.loops_cont.append(incr)
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    if not fn_term(f):
        e_jump(m, f, incr)
    fn_switch(f, incr)
    rc_cleanup(m, f, loop_mark[0])
    iv2: int = e_load_slot(m, f, ctr, IR_INT)
    one: int = e_const_int(m, f, 1)
    iv3: int = e_bin(m, f, "add", iv2, one)
    e_store_slot(m, f, ctr, iv3)
    e_jump(m, f, cond)
    fn_switch(f, orelse)
    rc_cleanup(m, f, loop_mark[0])
    if len(og) > 0:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    rc_cleanup(m, f, loop_mark[0])
    if f.rc_pushes == pushes_before_loop:
        rc_mark_erase(f, loop_mark)


# ── G15：异常处理（raise / try-except-finally，零开销表驱动路径）───────────
# 与 stage0 lower/exc.cpp 的 lower_try_zero_cost 逐句对齐：保护区标记
# eh.begin/eh.end/eh.landing.pad、临时水位清理、异常分发链与 landing pad 里
# 的 finally 内联，全部按同一顺序发 IR。


def has_group(n: Node, label: str) -> int:
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == label:
            return 1
        i += 1
    return 0


def end_unreachable(f: IrFn) -> None:
    # stage0 end_unreachable：noreturn 调用之后建一个死块占位（当前块已
    # 终止，Jump 会被丢弃），后续 switch_to 用它当落点。
    fn_new_block(f, "unreachable")


def clean_push(f: IrFn, kind: str, slot: int, body: list[Node]) -> None:
    f.ck_kind.append(kind)
    f.ck_slot.append(slot)
    f.ck_body.append(body)


def clean_pop(f: IrFn) -> None:
    f.ck_kind.pop()
    f.ck_slot.pop()
    f.ck_body.pop()


def find_cleanup(f: IrFn, kind: str) -> int:
    # 最内层指定 kind 的下标（stage0 的「从后往前找」）。
    i: int = len(f.ck_kind) - 1
    while i >= 0:
        if f.ck_kind[i] == kind:
            return i
        i -= 1
    return -1


def emit_cleanup_exits(m: IrMod, f: IrFn, env: Env, down_to: int) -> None:
    # stage0 stmt_with.cpp emit_cleanup_exits：内到外，只发射不改编译期栈。
    i: int = len(f.ck_kind) - 1
    while i >= down_to:
        k: str = f.ck_kind[i]
        if k == "done":
            e_call_rt_void(m, f, "pa_exc_done", [])
        elif k == "fin":
            body: list[Node] = f.ck_body[i]
            # stage0 跑内联 finally 体前把编译期栈截断到本项之前（避免重入）：
            # 体内 return/raise 的清理只看到更外层的项，之后恢复原栈。
            saved_k: list[str] = f.ck_kind
            saved_s: list[int] = f.ck_slot
            saved_b: list[list[Node]] = f.ck_body
            f.ck_kind = []
            f.ck_slot = []
            f.ck_body = []
            jj: int = 0
            while jj < i:
                f.ck_kind.append(saved_k[jj])
                f.ck_slot.append(saved_s[jj])
                f.ck_body.append(saved_b[jj])
                jj += 1
            j: int = 0
            while j < len(body):
                gen_stmt(m, f, env, body[j])
                j += 1
            f.ck_kind = saved_k
            f.ck_slot = saved_s
            f.ck_body = saved_b
        elif k == "zc":
            if len(f.ck_body[i]) > 0:
                # stage0 把 finalbody 挪到函数末尾的独立块（fin.early）再跑；
                # 块重排未建模 → fail-closed，绝不发错 IR。
                unsup("early exit through finally")
            e_call_rt_void(m, f, "pa_eh_leave", [])
            mv: int = e_load_slot(m, f, f.ck_slot[i], IR_INT)
            rc_cleanup(m, f, mv)
        i -= 1


def exc_match_one(m: IrMod, f: IrFn, e: Node) -> int:
    if e.kind != "LEAF" or e.head[0:5] != "Name(":
        unsup("except requires a built-in exception name")
    nm: str = head_args(e.head)
    if is_exc_name(nm) == 0:
        unsup("except of non-builtin exception " + nm)
    s: int = e_const_str(m, f, intern_str(m, nm))
    return e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [s])


def gen_exc_match(m: IrMod, f: IrFn, e: Node) -> int:
    # stage0 lower_exc_match：单类型一次 matches；tuple 逐项 matches 后 bin.or
    #（首项之前的 acc 是 const bool False）。
    if e.kind == "SEQ" and e.head == "Tuple":
        acc: int = e_const_bool(m, f, 0)
        i: int = 0
        while i < len(e.kids):
            m1: int = exc_match_one(m, f, e.kids[i])
            acc = e_bin(m, f, "or", acc, m1)
            i += 1
        return acc
    return exc_match_one(m, f, e)


def raise_rt_name(f: IrFn) -> str:
    # stage0 raise_rt：保护区里用 _Unwind 版（pa_eh_*），否则老 setjmp 版。
    if f.zc_depth > 0:
        return "pa_eh_raise_value_from"
    return "pa_raise_value_from"


def gen_raise_ctor(m: IrMod, f: IrFn, env: Env, call: Node, cname: str) -> None:
    # stage0 lower/call.cpp 的扁平异常构造：
    #   %t = const.str <type>; %z = const.int 0; %m = <msg expr>;
    #   %v = call.rt pa_exc_value_new(%t, %m) ; rc_temp(%v);
    #   %c = const.int 0; call.rt pa_[eh_]raise_value_from(%v, %c)
    tv: int = e_const_str(m, f, intern_str(m, cname))
    zero: int = e_const_int(m, f, 0)
    args: list[Node] = maybe_grp(call, "args:")
    if has_group(call, "keywords:") == 1:
        unsup("raise does not accept keyword arguments")
    if len(args) > 1:
        unsup("multiple exception constructor arguments")
    msg: int = zero
    if len(args) == 1:
        aty: str = expr_type(m, env, args[0])
        if aty != IR_STR:
            unsup("exception message type " + aty)
        msg = gen_expr(m, f, env, args[0])
    v: int = e_call_rt(m, f, "pa_exc_value_new", cname, [tv, msg])
    rc_temp_push(m, f, v)
    c0: int = e_const_int(m, f, 0)
    e_call_rt_void(m, f, raise_rt_name(f), [v, c0])


def gen_raise(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    kids: list[Node] = n.kids
    # handler 体里登记的内联 finally 体：显式/裸 raise 前都要先跑一遍
    #（CPython 语义；stage0 exc_raise.cpp）。
    fi: int = find_cleanup(f, "fin")
    if len(kids) == 0:
        if len(n.kids) > 1:
            unsup("raise from")
        if fi >= 0:
            emit_cleanup_exits(m, f, env, fi)
        nm: str = "pa_reraise"
        if f.zc_depth > 0:
            nm = "pa_eh_reraise"
        e_call_rt_void(m, f, nm, [])
        return
    if len(kids) > 1:
        unsup("raise from")
    if fi >= 0:
        emit_cleanup_exits(m, f, env, fi)
    exc: Node = kids[0]
    if exc.kind == "CALL":
        fk: list[Node] = maybe_grp(exc, "func:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head[0:5] == "Name(":
            cname: str = head_args(fk[0].head)
            if is_exc_name(cname) == 1:
                gen_raise_ctor(m, f, env, exc, cname)
                return
    ty: str = expr_type(m, env, exc)
    if ty != IR_EXC:
        unsup("raise requires an exception instance (got " + ty + ")")
    v: int = gen_expr(m, f, env, exc)
    c0: int = e_const_int(m, f, 0)
    e_call_rt_void(m, f, raise_rt_name(f), [v, c0])


def store_exc_slot(m: IrMod, f: IrFn, s: int, v: int) -> None:
    # stage0 store_slot（堆槽）：retain 一份 → 读旧值 → 写 → dec 旧值。
    retain_elem(m, f, v)
    old: int = e_load_slot(m, f, s, IR_EXC)
    e_store_slot(m, f, s, v)
    rc_dec(m, f, old)


def gen_try(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    body: list[Node] = grp(n, "body:")
    orelse: list[Node] = n.elsebody
    fin: list[Node] = maybe_grp(n, "finally:")
    has_fin: int = 0
    if has_group(n, "finally:") == 1:
        has_fin = 1
    # handler 名单：组标签 'except <name>:'，类型在 n.exc_types 里按顺序。
    hnames: list[str] = []
    hbodies: list[list[Node]] = []
    gi: int = 0
    while gi < len(n.groups):
        lab: str = n.groups[gi].label
        if lab[0:7] == "except ":
            hnames.append(strip_sp_l(lab[7:len(lab) - 1]))
            hbodies.append(n.groups[gi].kids)
        gi += 1
    htypes: list[Node] = []
    gi = 0
    while gi < len(hnames):
        if gi < len(n.exc_types):
            htypes.append(n.exc_types[gi])
        else:
            htypes.append(Node())
        gi += 1
    # 块创建顺序 = stage0 lower_try_zero_cost：else → finally → body。
    else_block: int = -1
    if len(orelse) > 0:
        else_block = fn_new_block(f, "try.else")
    fin_block: int = -1
    if has_fin == 1:
        fin_block = fn_new_block(f, "try.finally")
    body_b: int = fn_new_block(f, "try.body")
    mark: int = e_call_rt(m, f, "pa_rc_mark", IR_INT, [])
    mark_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, mark_slot, mark)
    e_jump(m, f, body_b)
    fn_switch(f, body_b)
    fn_emit(m, f, "eh.begin", "eh.begin")
    clean_push(f, "zc", mark_slot, fin)
    f.zc_depth += 1
    gen_stmts(m, f, env, body)
    f.zc_depth -= 1
    clean_pop(f)
    body_end: int = fn_new_block(f, "try.body.end")
    land: int = fn_new_block(f, "try.land")
    end: int = fn_new_block(f, "try.end")
    if not fn_term(f):
        e_jump(m, f, body_end)
    fn_switch(f, body_end)
    fn_emit(m, f, "eh.end", "eh.end")
    mv: int = e_load_slot(m, f, mark_slot, IR_INT)
    rc_cleanup(m, f, mv)
    tgt: int = end
    if len(orelse) > 0:
        tgt = else_block
    elif has_fin == 1:
        tgt = fin_block
    e_jump(m, f, tgt)
    # landing pad：personality 把展开包装指针放进 %rax；pa_eh_land 取回。
    fn_switch(f, land)
    fn_emit(m, f, "eh.landing.pad", "eh.landing.pad")
    e_call_rt_void(m, f, "pa_eh_land", [])
    e_call_rt_void(m, f, "pa_eh_leave", [])
    mv2: int = e_load_slot(m, f, mark_slot, IR_INT)
    rc_cleanup(m, f, mv2)
    # 异常分发链（与 lower_try_core 的 land 块逐句一致）。
    hb_blocks: list[int] = []
    bare: int = 0
    hi: int = 0
    while hi < len(hnames):
        hb: int = fn_new_block(f, "except.body")
        hb_blocks.append(hb)
        if bare == 1:
            hi += 1
            continue
        if htypes[hi].kind != "":
            mres: int = gen_exc_match(m, f, htypes[hi])
            nxt: int = fn_new_block(f, "except.next")
            e_branch(m, f, mres, hb, nxt)
            fn_switch(f, nxt)
        else:
            bare = 1
            e_jump(m, f, hb)
        hi += 1
    if bare == 0:
        if has_fin == 1:
            gen_stmts(m, f, env, fin)
        if not fn_term(f):
            e_call_rt_void(m, f, "pa_eh_rethrow", [])
            end_unreachable(f)
    # handler 体。
    hi = 0
    while hi < len(hb_blocks):
        fn_switch(f, hb_blocks[hi])
        ev: int = e_call_rt(m, f, "pa_exc_accept_value", IR_EXC, [])
        shadow: int = -1
        saved_t: str = ""
        has_saved: int = 0
        vi0: int = -1
        if hnames[hi] != "":
            shadow = fn_slot_new(f, IR_EXC)
            store_exc_slot(m, f, shadow, ev)
            vi0 = env.find(hnames[hi])
            if vi0 >= 0:
                saved_t = env.tys[vi0]
                has_saved = 1
            env.set(hnames[hi], IR_EXC)
            # 绑定名解析成 shadow 槽（stage0 comp_slots_ 同口径）。已被同名
            # 局部/形参占用时 fail-closed（作用域遮蔽未建模）。
            if fn_slot_find(f, hnames[hi]) >= 0:
                unsup("except binding shadows an existing local: " + hnames[hi])
            f.slot_names[shadow] = hnames[hi]
        rc_dec(m, f, ev)
        clean_push(f, "done", -1, [])
        if has_fin == 1:
            clean_push(f, "fin", -1, fin)
        gen_stmts(m, f, env, hbodies[hi])
        if has_fin == 1:
            clean_pop(f)
        clean_pop(f)
        if shadow >= 0:
            if has_saved == 1:
                env.set(hnames[hi], saved_t)
            else:
                vi2: int = env.find(hnames[hi])
                if vi2 >= 0:
                    env.names.pop(vi2)
                    env.tys.pop(vi2)
            f.slot_names[shadow] = ""
        if fn_term(f):
            hi += 1
            continue
        e_call_rt_void(m, f, "pa_exc_done", [])
        jt: int = end
        if has_fin == 1:
            jt = fin_block
        e_jump(m, f, jt)
        hi += 1
    # try-else 体（保护区外）。
    if else_block >= 0:
        fn_switch(f, else_block)
        if has_fin == 1:
            clean_push(f, "fin", -1, fin)
        gen_stmts(m, f, env, orelse)
        if has_fin == 1:
            clean_pop(f)
        if not fn_term(f):
            jt2: int = end
            if has_fin == 1:
                jt2 = fin_block
            e_jump(m, f, jt2)
    # finally 正常路径。
    if has_fin == 1:
        fn_switch(f, fin_block)
        gen_stmts(m, f, env, fin)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)




def gen_stmt(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # 语句级临时栈水位（stage0 lower/stmt.cpp）：先分配 mark vreg；语句结束
    # 若临时栈净 push 数变了，才真的发 %m = call.rt pa_rc_mark() + cleanup(m)，
    # 否则 mark 指令被删、只剩 vreg 空洞。
    m.cur_line = n.line
    m.expr_line = n.line
    mark_v: int = fn_alloc(f)
    blk0: int = f.cur
    pos0: int = len(f.blocks[blk0].insts)
    pushes_before: int = f.rc_pushes
    gen_stmt_inner(m, f, env, n)
    if f.rc_pushes == pushes_before:
        return
    r: Rec = Rec()
    r.op = "call.rt"
    r.text = vs(mark_v) + " = call.rt pa_rc_mark()"
    r.dst = mark_v
    r.typ = IR_INT
    r.line = n.line
    f.blocks[blk0].insts.insert(pos0, r)
    if fn_term(f):
        # 终止语句（return/break）：cleanup 由 return 路径的 fn_mark 兜底，
        # 语句 mark 指令仍保留（stage0 stmt() 同口径）。
        return
    rc_cleanup(m, f, mark_v)


def is_empty_list_lit(n: Node) -> int:
    if n.kind == "SEQ" and n.head == "List" and len(n.kids) == 0:
        return 1
    return 0


def is_int_const_leaf(n: Node) -> int:
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return 0
    inner: str = const_inner(n.head)
    if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
        return 0
    if inner == "True" or inner == "False" or inner == "None":
        return 0
    if inner[0:4] == "big " or len(inner) > 3 and inner[len(inner) - 3:] == "u64":
        return 0
    if inner.find(".") >= 0 or inner.find("e") >= 0:
        return 0
    return 1


def gen_empty_list_want(m: IrMod, f: IrFn, want: str) -> int:
    # stage0 typed_literal：空 list 字面量按标注构造（list.new{} ; list[T]）。
    v: int = e_list_new(m, f, [], want)
    rc_temp_push(m, f, v)
    return v


def target_want_ty(m: IrMod, env: Env, f: IrFn, tg: Node) -> str:
    # 赋值/标注目标的静态类型（空 list 字面量的期望类型来源）。
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        nm: str = head_args(tg.head)
        s: int = fn_slot_find(f, nm)
        if s >= 0:
            return f.slot_ty[s]
        gi: int = gfind(m, nm)
        if gi >= 0:
            return m.globals_t[gi]
        vi: int = env.find(nm)
        if vi >= 0:
            return env.tys[vi]
        return ""
    if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
        attr: str = tg.head[11:len(tg.head) - 1]
        bt: str = expr_type(m, env, tg.kids[0])
        ci: int = cls_find(bt)
        if ci < 0:
            return ""
        fi: int = cls_field_find(CLASSES[ci], attr)
        if fi < 0:
            return ""
        return CLASSES[ci].field_tys[fi]
    if tg.kind == "BIN" and tg.head == "Subscript":
        bt2: str = expr_type(m, env, tg.kids[0])
        return container_elem_ty(bt2)
    return ""


def gen_stmt_inner(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    k: str = n.kind
    if k == "LABELED":
        h: str = n.head
        if h == "AnnAssign":
            ty: str = ann_ty(grp(n, "annotation:")[0])
            vals: list[Node] = maybe_grp(n, "value:")
            if len(vals) == 0:
                return
            v: int = -1
            vty0: str = ""
            exp0: str = m.expect
            m.expect = ty
            if is_empty_list_lit(vals[0]) == 1 and ty[0:5] == "list[":
                v = gen_empty_list_want(m, f, ty)
                vty0 = ty
            elif ty == "u64" and is_int_const_leaf(vals[0]) == 1:
                # stage0 typed literal：u64 标注下的整型常量直接以 u64 发射。
                v = e_const_int_ty(m, f, int(const_inner(vals[0].head)), "u64")
                vty0 = "u64"
            else:
                v = gen_expr(m, f, env, vals[0])
                vty0 = expr_type(m, env, vals[0])
            m.expect = exp0
            gen_assign_to(m, f, env, grp(n, "target:")[0], v, vty0)
            return
        if h == "Assign":
            vals2: list[Node] = grp(n, "value:")
            v2: int = -1
            vty2: str = ""
            want0: str = ""
            tg_first: Node = Node()
            ntgt: int = 0
            jw: int = 0
            while jw < len(n.groups):
                if n.groups[jw].label == "target:":
                    ntgt += 1
                    tg_first = n.groups[jw].kids[0]
                jw += 1
            if ntgt == 1:
                want0 = target_want_ty(m, env, f, tg_first)
            exp2: str = m.expect
            expt: str = ""
            if ntgt == 1:
                expt = assign_target_ty(m, env, tg_first)
                if expt != "":
                    m.expect = expt
                if want0 == "":
                    want0 = expt
            if is_empty_list_lit(vals2[0]) == 1 and want0[0:5] == "list[":
                v2 = gen_empty_list_want(m, f, want0)
                vty2 = want0
            else:
                v2 = gen_expr(m, f, env, vals2[0])
                vty2 = expr_type(m, env, vals2[0])
            m.expect = exp2
            j: int = 0
            while j < len(n.groups):
                if n.groups[j].label == "target:":
                    gen_assign_to(m, f, env, n.groups[j].kids[0], v2, vty2)
                j += 1
            return
        if h[0:10] == "AugAssign(":
            gen_augassign(m, f, env, n)
            return
        unsup("statement " + h)
    if k == "IF":
        gen_if(m, f, env, n)
        return
    if k == "WHILE":
        gen_while(m, f, env, n)
        return
    if k == "FOR":
        gen_for(m, f, env, n)
        return
    if k == "TRY":
        gen_try(m, f, env, n)
        return
    if k == "BIN":
        if n.head == "ExprStmt":
            gen_expr(m, f, env, n.kids[0])
            return
        if n.head == "Raise":
            gen_raise(m, f, env, n)
            return
        if n.head == "Return":
            rv2: int = -1
            rty2: str = IR_NONE
            if len(n.kids) > 0:
                if is_empty_list_lit(n.kids[0]) == 1 and f.ret[0:5] == "list[":
                    rv2 = gen_empty_list_want(m, f, f.ret)
                    rty2 = f.ret
                elif f.ret == "u64" and is_int_const_leaf(n.kids[0]) == 1:
                    rv2 = e_const_int_ty(m, f, int(const_inner(n.kids[0].head)), "u64")
                    rty2 = "u64"
                else:
                    rv2 = gen_expr(m, f, env, n.kids[0])
                    rty2 = expr_type(m, env, n.kids[0])
                if f.ret != IR_NONE:
                    rv2 = coerce(m, f, rv2, rty2, f.ret)
                if is_heap(rty2):
                    # own_return_value：fresh 值 take 转移（净 push 不减，与
                    # stage0 的直接 rc_temp_take 同口径），其余 retain 一份。
                    if fresh_take(f, rv2) == 1:
                        rc_temp_take(m, f, rv2)
                    else:
                        rc_inc(m, f, rv2)
            emit_cleanup_exits(m, f, env, 0)
            if f.rc_pushes > 0 and f.fn_mark >= 0:
                rc_cleanup(m, f, f.fn_mark)
                f.fn_mark_used = 1
            release_heap_slots(m, f)
            e_return(m, f, rv2)
            return
        unsup("statement " + n.head)
    if k == "LEAF":
        if n.head[0:7] == "Import ":
            # `import sys` 只是名字声明：stage0 -O0 IR 不发指令（语句级 mark
            # vreg 空洞仍消耗一个）。其它模块未建模 → fail-closed。
            if n.head == "Import sys":
                return
            unsup("import " + n.head[7:])
        if n.head[0:11] == "ImportFrom(":
            unsup("from-import " + n.head[11:len(n.head) - 1])
        if n.head[0:7] == "Global ":
            # global 声明只在类型检查阶段生效：stage0 的 -O0 IR 不发射指令，但语句级
            # mark vreg 空洞仍消耗一个 vreg（与 lower/stmt.cpp 的每语句 mark 同口径）。
            return
        if n.head == "Pass":
            return
        if n.head == "Break":
            if len(f.loops_end) == 0:
                unsup("break outside loop")
            if len(f.ck_kind) > 0:
                unsup("break crossing exception region")
            e_jump(m, f, f.loops_end[len(f.loops_end) - 1])
            return
        if n.head == "Continue":
            if len(f.loops_cont) == 0:
                unsup("continue outside loop")
            if len(f.ck_kind) > 0:
                unsup("continue crossing exception region")
            e_jump(m, f, f.loops_cont[len(f.loops_cont) - 1])
            return
        unsup("statement leaf " + n.head)
    if k == "FUNCDEF":
        gen_funcdef(m, f, n)
        return
    if k == "CLASSDEF":
        gen_classdef(m, f, env, n)
        return
    unsup("statement kind " + k)


def gen_funcdef(m: IrMod, f: IrFn, n: Node) -> None:
    if f.idx != 0:
        unsup("nested function definition")
    nm: str = head_args(n.head)
    fi: int = fn_find(m, nm)
    if fi <= 0:
        unsup("function not precomputed: " + nm)
    fidx: int = m.fn_expected[fi - 1]
    if len(m.funcs) != fidx:
        unsup("function index order mismatch: " + nm)
    compile_fn(m, n, fi)
    fty: str = ty_func(m.fn_params[fi - 1], m.fn_rets[fi - 1])
    fv: int = e_func_addr(m, f, fidx, fty)
    gi: int = gfind(m, nm)
    if gi < 0:
        unsup("function global not found: " + nm)
    store_global(m, f, gi, fv)


def compile_fn(m: IrMod, n: Node, fi: int) -> None:
    nm: str = m.fn_names[fi - 1]
    fidx: int = m.fn_expected[fi - 1]
    f: IrFn = IrFn(fidx, nm + "_" + str(fidx), m.fn_rets[fi - 1])
    m.funcs.append(f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    pn: list[str] = arg_pos_params(n)
    pt: list[str] = arg_pos_types(n)
    env: Env = Env()
    i: int = 0
    while i < len(pn):
        s: int = fn_slot_new(f, pt[i])
        f.slot_names[s] = pn[i]
        f.params.append(s)
        f.param_ty.append(pt[i])
        env.set(pn[i], pt[i])
        i += 1
    body: list[Node] = grp(n, "body:")
    hn: list[str] = []
    hoist_collect(body, hn)
    gnames: list[str] = []
    collect_global_names(body, gnames)
    if len(gnames) > 0:
        hn2: list[str] = []
        ig: int = 0
        while ig < len(hn):
            isg: int = 0
            jg: int = 0
            while jg < len(gnames):
                if gnames[jg] == hn[ig]:
                    isg = 1
                jg += 1
            if isg == 0:
                hn2.append(hn[ig])
            ig += 1
        hn = hn2
    infer_stmts(m, env, body)
    allnames: list[str] = []
    i = 0
    while i < len(pn):
        allnames.append(pn[i])
        i += 1
    i = 0
    while i < len(hn):
        j: int = 0
        found: int = 0
        while j < len(allnames):
            if allnames[j] == hn[i]:
                found = 1
            j += 1
        if found == 0:
            allnames.append(hn[i])
        i += 1
    order: list[str] = um_order(allnames)
    i = 0
    while i < len(order):
        nm2: str = order[i]
        is_param: int = 0
        j = 0
        while j < len(pn):
            if pn[j] == nm2:
                is_param = 1
            j += 1
        if is_param == 0:
            ty: str = env.get(nm2)
            s2: int = fn_slot_new(f, ty)
            f.slot_names[s2] = nm2
        i += 1
    f.fn_mark = fn_alloc(f)  # fn_mark（不产生临时值时只剩 vreg 空洞 %0）
    # 堆形参入口 retain/release 的最终形态由「函数体是否写过」决定。
    f.param_stored = param_stored_list(pn, pt, body)
    emit_param_prolog(m, f)
    gen_stmts(m, f, env, body)
    if not fn_term(f):
        if f.rc_pushes > 0 and f.fn_mark >= 0:
            rc_cleanup(m, f, f.fn_mark)
            f.fn_mark_used = 1
        release_heap_slots(m, f)
        e_return(m, f, -1)
    if f.fn_mark_used == 1 or (fn_term(f) == 1 and f.rc_pushes > 0):
        # 函数入口的水位 mark：rc_pushes>0 时保留（stage0 lower.cpp 同判据）。
        r0: Rec = Rec()
        r0.op = "call.rt"
        r0.text = vs(f.fn_mark) + " = call.rt pa_rc_mark()"
        r0.dst = f.fn_mark
        r0.typ = IR_INT
        r0.line = n.line
        f.blocks[0].insts.insert(0, r0)

def insert_fn_mark(f: IrFn, line: int) -> None:
    r0: Rec = Rec()
    r0.op = "call.rt"
    r0.text = vs(f.fn_mark) + " = call.rt pa_rc_mark()"
    r0.dst = f.fn_mark
    r0.typ = IR_INT
    r0.line = line
    f.blocks[0].insts.insert(0, r0)


def compile_method(m: IrMod, ci: Cls, j: int, fi: int) -> None:
    # 方法体：self 是第一个形参（类型=类名，借用），其余与顶层函数同口径。
    n: Node = ci.method_defs[j]
    label: str = ci.name + "_" + ci.methods[j] + "_" + str(fi)
    f: IrFn = IrFn(fi, label, ci.method_rets[j])
    m.funcs.append(f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    entry_line: int = m.cur_line
    pn: list[str] = ci.method_pnames[j]
    pt: list[str] = ci.method_ptys[j]
    env: Env = Env()
    i: int = 0
    while i < len(pn):
        s: int = fn_slot_new(f, pt[i])
        f.slot_names[s] = pn[i]
        f.params.append(s)
        f.param_ty.append(pt[i])
        env.set(pn[i], pt[i])
        i += 1
    body: list[Node] = grp(n, "body:")
    hn: list[str] = []
    hoist_collect(body, hn)
    gnames: list[str] = []
    collect_global_names(body, gnames)
    if len(gnames) > 0:
        hn2: list[str] = []
        ig: int = 0
        while ig < len(hn):
            isg: int = 0
            jg: int = 0
            while jg < len(gnames):
                if gnames[jg] == hn[ig]:
                    isg = 1
                jg += 1
            if isg == 0:
                hn2.append(hn[ig])
            ig += 1
        hn = hn2
    infer_stmts(m, env, body)
    allnames: list[str] = []
    i = 0
    while i < len(pn):
        allnames.append(pn[i])
        i += 1
    i = 0
    while i < len(hn):
        j2: int = 0
        found: int = 0
        while j2 < len(allnames):
            if allnames[j2] == hn[i]:
                found = 1
            j2 += 1
        if found == 0:
            allnames.append(hn[i])
        i += 1
    order: list[str] = um_order(allnames)
    i = 0
    while i < len(order):
        nm2: str = order[i]
        is_param: int = 0
        j3: int = 0
        while j3 < len(pn):
            if pn[j3] == nm2:
                is_param = 1
            j3 += 1
        if is_param == 0:
            ty2: str = env.get(nm2)
            s2: int = fn_slot_new(f, ty2)
            f.slot_names[s2] = nm2
        i += 1
    f.fn_mark = fn_alloc(f)
    f.param_stored = param_stored_list(pn, pt, body)
    emit_param_prolog(m, f)
    gen_stmts(m, f, env, body)
    if not fn_term(f):
        if f.rc_pushes > 0 and f.fn_mark >= 0:
            rc_cleanup(m, f, f.fn_mark)
            f.fn_mark_used = 1
        release_heap_slots(m, f)
        e_return(m, f, -1)
    if f.fn_mark_used == 1:
        insert_fn_mark(f, entry_line)


def compile_ctor(m: IrMod, fmain: IrFn, ci: Cls) -> None:
    # __pa_new_<C>：obj.new → 字段默认值（子集无）→ vcall __init__ → 返回实例。
    fidx: int = len(m.funcs)
    fty: str = ty_func(ci.init_ptys, IR_NONE)
    f: IrFn = IrFn(fidx, "__pa_new_" + ci.name + "_" + str(fidx), ci.name)
    m.funcs.append(f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    entry_line: int = m.cur_line
    i: int = 0
    while i < len(ci.init_pnames):
        s: int = fn_slot_new(f, ci.init_ptys[i])
        f.slot_names[s] = ci.init_pnames[i]
        f.params.append(s)
        f.param_ty.append(ci.init_ptys[i])
        i += 1
    f.fn_mark = fn_alloc(f)
    # ctor 的形参只用于 obj.new/vcall，从不写槽 → 全按只读形参（空洞）。
    emit_param_prolog(m, f)
    obj: int = e_obj_new(m, f, ci)
    args: list[int] = [obj]
    i = 0
    while i < len(f.params):
        args.append(e_load_slot(m, f, f.params[i], f.param_ty[i]))
        i += 1
    mi: int = cls_method_find(ci, "__init__")
    if mi >= 0 and ci.init_slot >= 0:
        e_vcall(m, f, ci.init_slot, ci.method_rets[mi], args)
    rc_temp_take(m, f, obj)
    if f.rc_pushes > 0 and f.fn_mark >= 0:
        rc_cleanup(m, f, f.fn_mark)
        f.fn_mark_used = 1
    release_heap_slots(m, f)
    e_return(m, f, obj)
    if f.fn_mark_used == 1:
        insert_fn_mark(f, entry_line)
    ci.ctor_fidx = fidx
    # 隐藏全局：__new 包装函数值 + 类对象槽（顺序：先 __new 后 __class）。
    ngi: int = gadd(m, "__pyadamas$new$" + ci.name, fty)
    fv: int = e_func_addr(m, fmain, fidx, fty)
    store_global(m, fmain, ngi, fv)
    gadd(m, "__pyadamas$class$" + ci.name, "type[" + ci.name + "]")


def gen_classdef(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    nm: str = head_args(n.head)
    ci0: int = cls_find(nm)
    if ci0 < 0:
        unsup("class not prescanned: " + nm)
    ci: Cls = CLASSES[ci0]
    if ci.ctor_fidx >= 0:
        unsup("duplicate class definition: " + nm)
    # 1) 方法体（声明序编译；vtable 槽在编译时填充 → 决定后续 devirt 形态）。
    j: int = 0
    while j < len(ci.methods):
        fi: int = len(m.funcs)
        compile_method(m, ci, j, fi)
        ci.method_fidx[j] = fi
        ci.vtable[ci.method_slots[j]] = fi
        if ci.methods[j] == "__init__":
            ci.init_fidx = fi
            ci.init_slot = ci.method_slots[j]
        j += 1
    # 2) ctor 包装（同时把 __new 函数值写进主函数当前帧）。
    compile_ctor(m, f, ci)
    # 3) 类对象注册（stage0 lower_classdef 尾段）。
    fty: str = ty_func(ci.init_ptys, IR_NONE)
    ngi: int = gfind(m, "__pyadamas$new$" + ci.name)
    if ngi < 0:
        unsup("ctor global missing: " + ci.name)
    ctor: int = e_load_global(m, f, ngi, fty)
    vtable: int = fn_def(m, f, IR_INT, "class.addr c" + str(ci.cid))
    cidv: int = e_const_int(m, f, ci.cid)
    namev: int = e_const_str(m, f, intern_str(m, ci.qual))
    cty: str = "type[" + ci.name + "]"
    obj: int = e_call_rt(m, f, "pa_class_new", cty, [cidv, ctor, vtable, namev])
    rc_temp_push_borrowed(m, f, obj)
    gci: int = gfind(m, "__pyadamas$class$" + ci.name)
    if gci < 0:
        unsup("class global missing: " + ci.name)
    store_global(m, f, gci, obj)


# ── 模块级全局扫描（复刻 lower hoist_globals / scan_globals）──────────────
def scan_add_name(tg: Node, out: list[str]) -> None:
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        return
    nm: str = head_args(tg.head)
    i: int = 0
    while i < len(out):
        if out[i] == nm:
            return
        i += 1
    out.append(nm)


def scan_globals(stmts: list[Node], out: list[str]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        scan_add_name(st.groups[j].kids[0], out)
                    j += 1
            elif h == "AnnAssign" or h[0:10] == "AugAssign(":
                scan_add_name(grp(st, "target:")[0], out)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    scan_globals(st.groups[j].kids, out)
                j += 1
        elif k == "WHILE":
            scan_globals(grp(st, "body:"), out)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                scan_globals(og, out)
        elif k == "FOR":
            scan_add_name(grp(st, "target:")[0], out)
            scan_globals(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                scan_globals(og2, out)
        elif k == "FUNCDEF":
            nm: str = head_args(st.head)
            j2: int = 0
            while j2 < len(out):
                if out[j2] == nm:
                    break
                j2 += 1
            if j2 >= len(out):
                out.append(nm)
        elif k == "CLASSDEF":
            nmc: str = head_args(st.head)
            jc: int = 0
            foundc: int = 0
            while jc < len(out):
                if out[jc] == nmc:
                    foundc = 1
                jc += 1
            if foundc == 0:
                out.append(nmc)
        elif k == "LEAF" and st.head[0:7] == "Import ":
            # `import sys` 只是名字声明：不产生全局名（stage0 IR 的 globals
            # 表也只有 __name__/__file__/用户全局）。其它模块 fail-closed。
            if st.head != "Import sys":
                unsup("import " + st.head[7:])
        elif k == "LEAF" and st.head[0:11] == "ImportFrom(":
            unsup("from-import")
        i += 1


def find_module_ann(stmts: list[Node], name: str) -> Node:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "LABELED" and st.head == "AnnAssign":
            tg: Node = grp(st, "target:")[0]
            if tg.kind == "LEAF" and tg.head == "Name(" + name + ")":
                return grp(st, "annotation:")[0]
        i += 1
    return Node()


def infer_module_globals(m: IrMod, stmts: list[Node], env: Env) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "AnnAssign":
                tg: Node = grp(st, "target:")[0]
                if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
                    nm: str = head_args(tg.head)
                    ty: str = ann_ty(grp(st, "annotation:")[0])
                    gi: int = gfind(m, nm)
                    if gi >= 0 and m.globals_t[gi] == "":
                        m.globals_t[gi] = ty
                        env.set(nm, ty)
            elif h == "Assign":
                vals: list[Node] = grp(st, "value:")
                vty: str = expr_type(m, env, vals[0])
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg2: Node = st.groups[j].kids[0]
                        if tg2.kind == "LEAF" and tg2.head[0:5] == "Name(":
                            nm2: str = head_args(tg2.head)
                            gi2: int = gfind(m, nm2)
                            if gi2 >= 0 and m.globals_t[gi2] == "":
                                m.globals_t[gi2] = vty
                                env.set(nm2, vty)
                            elif gi2 >= 0:
                                jt2: str = infer_join(m.globals_t[gi2], vty)
                                m.globals_t[gi2] = jt2
                                env.set(nm2, jt2)
                    j += 1
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    infer_module_globals(m, st.groups[j].kids, env)
                j += 1
        elif k == "WHILE":
            infer_module_globals(m, grp(st, "body:"), env)
        elif k == "FOR":
            tgf: Node = grp(st, "target:")[0]
            if tgf.kind != "LEAF" or tgf.head[0:5] != "Name(":
                unsup("non-name for target")
            nmf: str = head_args(tgf.head)
            gif: int = gfind(m, nmf)
            ftyf: str = IR_INT
            itf: Node = grp(st, "iter:")[0]
            is_rngf: int = 0
            if itf.kind == "CALL":
                rfkg: list[Node] = grp(itf, "func:")
                if len(rfkg) == 1 and rfkg[0].kind == "LEAF" and rfkg[0].head == "Name(range)":
                    is_rngf = 1
            if is_rngf == 0:
                ityf: str = expr_type(m, env, itf)
                if ityf == "list[float]":
                    ftyf = IR_FLOAT
                elif ityf != "list[int]" and ityf != "list[bool]" and ityf != "list[str]":
                    unsup("for iterable type " + ityf)
            if gif >= 0 and m.globals_t[gif] == "":
                m.globals_t[gif] = ftyf
                env.set(nmf, ftyf)
            infer_module_globals(m, grp(st, "body:"), env)
        i += 1


def setup_globals(m: IrMod, body: list[Node]) -> Env:
    names: list[str] = []
    scan_globals(body, names)
    i: int = 0
    while i < len(names):
        nm: str = names[i]
        fi: int = fn_find(m, nm)
        if cls_find(nm) >= 0:
            m.globals_n.append(nm)
            m.globals_t.append(nm)
        elif fi > 0:
            m.globals_n.append(nm)
            m.globals_t.append(ty_func(m.fn_params[fi - 1], m.fn_rets[fi - 1]))
        else:
            m.globals_n.append(nm)
            m.globals_t.append("")
        i += 1
    env: Env = Env()
    i = 0
    while i < len(names):
        gi: int = gfind(m, names[i])
        if m.globals_t[gi] != "":
            env.set(names[i], m.globals_t[gi])
        i += 1
    infer_module_globals(m, body, env)
    i = 0
    while i < len(names):
        gi = gfind(m, names[i])
        if m.globals_t[gi] == "":
            unsup("cannot infer type of global " + names[i])
        i += 1
    return env


# ── dump ───────────────────────────────────────────────────────────
def quote_ir(s: str) -> str:
    out: str = chr(34)
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c == chr(34):
            out += "\\" + chr(34)
        elif c == "\\":
            out += "\\\\"
        elif c == chr(10):
            out += "\\n"
        elif c == chr(9):
            out += "\\t"
        else:
            out += c
        i += 1
    return out + chr(34)


def dump_ir(m: IrMod) -> str:
    lines: list[str] = []
    lines.append("; globals: " + str(len(m.globals_n)))
    i: int = 0
    while i < len(m.globals_n):
        lines.append("global g" + str(i) + " " + m.globals_n[i] + " : " + m.globals_t[i])
        i += 1
    i = 0
    while i < len(m.strings):
        lines.append("string #" + str(i) + " = " + quote_ir(m.strings[i]) + " (pub " +
                     str(len(m.strings[i])) + ")")
        i += 1
    i = 0
    while i < len(CLASSES):
        cl: Cls = CLASSES[i]
        vl: str = ""
        j: int = 0
        while j < len(cl.vtable):
            vl += " f" + str(cl.vtable[j])
            j += 1
        lines.append("class c" + str(i) + " " + cl.name + " (" + str(len(cl.fields)) +
                     " fields, vtable:" + vl + ")")
        i += 1
    lines.append("")
    fi: int = 0
    while fi < len(m.funcs):
        f: IrFn = m.funcs[fi]
        ptxt: str = ""
        i = 0
        while i < len(f.params):
            if i > 0:
                ptxt += ", "
            ptxt += "s" + str(f.params[i]) + ":" + f.param_ty[i]
            i += 1
        lines.append("func f" + str(fi) + " " + f.label + "(" + ptxt + ") -> " + f.ret + " {")
        stxt: str = "  slots:"
        i = 0
        while i < len(f.slot_ty):
            stxt += " s" + str(i) + "=" + f.slot_ty[i]
            i += 1
        lines.append(stxt)
        bi: int = 0
        while bi < len(f.blocks):
            b: BBlk = f.blocks[bi]
            lines.append("bb" + str(bi) + " (" + b.name + "):")
            ii: int = 0
            while ii < len(b.insts):
                r: Rec = b.insts[ii]
                line: str = "  " + r.text
                note: str = ""
                if r.dst >= 0 and r.typ != "":
                    note = r.typ
                if r.line > 0:
                    if note != "":
                        note += " @" + str(r.line)
                    else:
                        note = "@" + str(r.line)
                if note != "":
                    line += "  ; " + note
                lines.append(line)
                ii += 1
            bi += 1
        lines.append("}")
        lines.append("")
        fi += 1
    return chr(10).join(lines) + chr(10)


# ── 入口 ───────────────────────────────────────────────────────────
def lower_module_ir(mod: Node, srcpath: str) -> str:
    if mod.kind != "SEQ" or mod.head != "Module":
        unsup("module AST shape")
    m: IrMod = IrMod(srcpath)
    body: list[Node] = mod.kids
    cls_clear()
    prescan_classes(body)
    precompute_funcs(m, body)
    env: Env = setup_globals(m, body)
    f0: IrFn = IrFn(0, "__pa_main", IR_INT)
    m.funcs.append(f0)
    fn_new_block(f0, "entry")
    fn_switch(f0, 0)
    f0.fn_mark = fn_alloc(f0)  # fn_mark（入口水位 mark 的 vreg %0）
    gi_name: int = gadd(m, "__name__", IR_STR)
    store_global(m, f0, gi_name, e_const_str(m, f0, intern_str(m, "__main__")))
    gi_file: int = gadd(m, "__file__", IR_STR)
    store_global(m, f0, gi_file, e_const_str(m, f0, intern_str(m, srcpath)))
    gen_stmts(m, f0, env, body)
    if not fn_term(f0):
        retv: int = e_const_int(m, f0, 0)
        if f0.rc_pushes > 0 and f0.fn_mark >= 0:
            rc_cleanup(m, f0, f0.fn_mark)
            f0.fn_mark_used = 1
        e_call_rt_void(m, f0, "pa_vt_shutdown", [])
        release_globals(m, f0)
        e_call_rt_void(m, f0, "pa_gc_shutdown", [])
        e_call_rt_void(m, f0, "pa_rc_shutdown", [])
        e_return(m, f0, retv)
    if f0.fn_mark_used == 1:
        # __pa_main 的入口 mark 行号为 0（IR dump 里 `; int` 不带 @N）。
        r1: Rec = Rec()
        r1.op = "call.rt"
        r1.text = vs(f0.fn_mark) + " = call.rt pa_rc_mark()"
        r1.dst = f0.fn_mark
        r1.typ = IR_INT
        r1.line = 0
        f0.blocks[0].insts.insert(0, r1)
    return dump_ir(m)


def lower_source_text(src: str, srcpath: str) -> str:
    mod: Node = parse_source(src)
    return lower_module_ir(mod, srcpath)


def lower_file_ir(path: str) -> str:
    return lower_source_text(read_source(path), path)
