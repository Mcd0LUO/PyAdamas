# ── R39-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_base.py —— R39 从 selfhost/lower.py 拆出的第 1/3 段（按原文件行序切分，无逻辑改动）。
# 顺序契约：lower_base.py → lower_expr.py → lower_stmt.py（各 harness 用显式文件列表 cat，禁止 glob 排序）。
# 职责：lower 基础设施：vreg/slot/IR 数据结构、libstdc++ unordered_map 迭代序复刻、类型工具、import 与隐式字段洞回填预扫描（drain1）。
# 注意：本文件不是独立程序；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R39-SPLIT-HEADER 结束 ──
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
        # R39 G10：big 字面量池（十进制串，含符号；按首次使用去重）。
        # IR dump 不打印这个大数池（stage0 dump_ir 只打 string #N），asm 侧
        # 需要十进制串来算 limb 表，所以由 lower 通过 lower_big_pool() 传给
        # asm（canonical 路径进程内传递）。
        self.bigs: list[str] = []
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


# R39 G10：big 字面量池。stage0 IR dump 不打印 bigs 表（只有 const.big #k），
# asm 侧要按十进制串算 limb 表，所以 lower 在进程内通过 BIG_POOL/
# lower_big_pool() 把池交给 asm（canonical 路径）。
BIG_POOL: list[str] = []


def intern_big(m: IrMod, dec: str) -> int:
    i: int = 0
    while i < len(m.bigs):
        if m.bigs[i] == dec:
            return i
        i += 1
    m.bigs.append(dec)
    return len(m.bigs) - 1


def lower_big_pool() -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(BIG_POOL):
        out.append(BIG_POOL[i])
        i += 1
    return out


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
    # R39 G10（P3 big）：任一侧 big 的整数算术/位运算结果保持 big
    # （stage0 typecheck promote：big 与任何数值合并 → big；SLASH 恒 float）。
    if lt == "big" or rt == "big":
        return "big"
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


def big_from_i64(m: IrMod, f: IrFn, v: int) -> int:
    # stage0 convert_to：int/bool → big 走 pa_big_from_i64；新堆值进临时栈。
    r: int = e_call_rt(m, f, "pa_big_from_i64", "big", [v])
    rc_temp_push(m, f, r)
    return r


def big_from_u64(m: IrMod, f: IrFn, v: int) -> int:
    r: int = e_call_rt(m, f, "pa_big_from_u64", "big", [v])
    rc_temp_push(m, f, r)
    return r


def big_from_f64(m: IrMod, f: IrFn, v: int) -> int:
    # stage0：float → big 按 int(float) 向零截断（pa_big_from_f64）。
    r: int = e_call_rt(m, f, "pa_big_from_f64", "big", [v])
    rc_temp_push(m, f, r)
    return r


def big_to(m: IrMod, f: IrFn, v: int, to_ty: str) -> int:
    # stage0 convert_to 的 big 来源分支：出 big 不是机器字直通。
    if to_ty == IR_INT or to_ty == IR_BOOL:
        return e_call_rt(m, f, "pa_big_to_i64", IR_INT, [v])
    if to_ty == "u64":
        w: int = e_call_rt(m, f, "pa_big_to_i64", IR_INT, [v])
        return fn_def(m, f, "u64", "convert " + vs(w))
    if to_ty == IR_FLOAT:
        return e_call_rt(m, f, "pa_big_to_f64", IR_FLOAT, [v])
    if to_ty == IR_STR:
        r: int = e_call_rt(m, f, "pa_big_str", IR_STR, [v])
        rc_temp_push(m, f, r)
        return r
    if to_ty == "big":
        return v
    unsup("big -> " + to_ty + " conversion")
    return v


def coerce(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # stage0 Lowerer::coerce 在 int/float 标量域的 -O0 可见子集：只有
    # int→float 发 convert；bool→int 是空操作（bool 是 int 子类型）。
    if from_ty == to_ty:
        return v
    if from_ty == IR_BOOL and to_ty == IR_INT:
        return v
    if from_ty == IR_INT and to_ty == IR_FLOAT:
        return fn_def(m, f, IR_FLOAT, "convert " + vs(v))
    # R39 G10：类指针之间的赋值/传参是**无指令**的（ABI 都是 8 字节堆指针；
    # stage0 typecheck 对未知联合槽按首个静态类型定型，lower 直接 store）。
    # 典型来源：同一局部变量在两个分支里迭代 list[A] / list[B]。
    if ty_is_cls(from_ty) == 1 and ty_is_cls(to_ty) == 1:
        return v
    # R39 G10（P3 big）：stage0 convert_to 的 big 目标/来源分支。
    if to_ty == "big":
        if from_ty == "u64":
            return big_from_u64(m, f, v)
        if from_ty == IR_FLOAT:
            return big_from_f64(m, f, v)
        if from_ty == IR_INT or from_ty == IR_BOOL:
            return big_from_i64(m, f, v)
        unsup("coerce " + from_ty + " -> big @line " + str(m.cur_line))
    if from_ty == "big":
        return big_to(m, f, v, to_ty)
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


def dec_mul_add(s: str, mul: int, add: int) -> str:
    # 非负十进制串 s → s*mul+add（小整数 mul/add；大数只做字符串长乘）。
    digs: list[int] = []
    i: int = len(s) - 1
    carry: int = add
    while i >= 0:
        cur: int = (ord(s[i]) - 48) * mul + carry
        digs.append(cur % 10)
        carry = cur // 10
        i -= 1
    while carry > 0:
        digs.append(carry % 10)
        carry = carry // 10
    out: str = ""
    k: int = len(digs) - 1
    while k >= 0:
        out += chr(48 + digs[k])
        k -= 1
    if out == "":
        return "0"
    return out


def big_norm_dec(txt: str) -> str:
    # parser/desugar 产出的 big 字面量文本 → stage0 CK::Big 的十进制串：
    # 允许前导 '-'、下划线、0x/0o/0b 进制前缀、尾部 'u64' 标记；
    # 十进制去前导零（保留 "0" 与负号）。
    t: str = ""
    i: int = 0
    while i < len(txt):
        if txt[i] != "_":
            t += txt[i]
        i += 1
    neg: int = 0
    if len(t) > 0 and t[0] == "-":
        neg = 1
        t = t[1:]
    if len(t) > 3 and t[len(t) - 3:] == "u64":
        t = t[0:len(t) - 3]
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
    if t == "":
        unsup("empty big literal")
    dec: str = "0"
    i = 0
    while i < len(t):
        c: str = t[i]
        dv: int = 0
        if c >= "0" and c <= "9":
            dv = ord(c) - 48
        elif c >= "a" and c <= "f":
            dv = ord(c) - 87
        elif c >= "A" and c <= "F":
            dv = ord(c) - 55
        else:
            unsup("bad digit in big literal")
        if dv >= base:
            unsup("bad digit in big literal")
        dec = dec_mul_add(dec, base, dv)
        i += 1
    if neg == 1 and dec != "0":
        return "-" + dec
    return dec


def e_const_bool(m: IrMod, f: IrFn, v: int) -> int:
    return fn_def(m, f, IR_BOOL, "const.int " + str(v))


def e_const_none(m: IrMod, f: IrFn) -> int:
    return fn_def(m, f, IR_NONE, "const.none")


def e_const_str(m: IrMod, f: IrFn, si: int) -> int:
    return fn_def(m, f, IR_STR, "const.str #" + str(si))


def e_const_str_ty(m: IrMod, f: IrFn, si: int, ty: str) -> int:
    # bytes 字面量：const.str #k ; bytes（stage0 的字符串常量池同表）。
    return fn_def(m, f, ty, "const.str #" + str(si))


def e_const_big(m: IrMod, f: IrFn, dec: str) -> int:
    # stage0 backend/big.cpp gen_const_big：const.big #k 指向 .Lbig<k> 静态对象；
    # 借用语义（与 const.str 同），不 push_temp。
    return fn_def(m, f, "big", "const.big #" + str(intern_big(m, dec)))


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


def imp_rhs_ty(n: Node, pn: list[str], pt: list[str], ns: list[str],
               ts: list[str], ci: Cls, cn: list[str], cty: list[str],
               ctx: str) -> str:
    # 隐式字段初值的静态类型（最小推断：常量/形参/局部名/一元表达式/已见 self
    # 字段/类构造/列表字面量）。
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
            # R41 G21：局部名按顺序静态类型表定型（未知/多态 → fail-closed）。
            i = imp_env_find(ns, nm)
            if i >= 0:
                if ts[i] == "" or ts[i] == IR_NONE:
                    unsup("implicit field " + ctx + " initializer local " +
                          nm + " (局部类型未知/多态)")
                return ts[i]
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
        et: str = imp_rhs_ty(n.kids[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        i2: int = 1
        while i2 < len(n.kids):
            if imp_rhs_ty(n.kids[i2], pn, pt, ns, ts, ci, cn, cty, ctx) != et:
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
    if k == "BIN" and n.head[0:8] == "UnaryOp(":
        # R41 G21：一元表达式（UMap.before = -1 等）；按操作数静态类型定型
        # （stage0 typecheck/expr.cpp UnaryOp 规则：not→bool；~ 定宽保宽、
        # bool→int；+/- 上 bool→int、float/u64/big 保持）。
        uop: str = head_args(n.head)
        ut: str = imp_rhs_ty(n.kids[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        if uop == "not":
            return IR_BOOL
        if uop == "-" or uop == "+":
            if ut == IR_BOOL:
                return IR_INT
            if ut == IR_INT or ut == IR_FLOAT or ut == "u64" or ut == "big":
                return ut
            unsup("implicit field " + ctx + " initializer unary " + uop +
                  " on " + ut)
        if uop == "~":
            if ut == IR_BOOL:
                return IR_INT
            if ut == IR_INT or ut == "u64" or ut == "big":
                return ut
            unsup("implicit field " + ctx + " initializer unary ~ on " + ut)
        unsup("implicit field " + ctx + " initializer unary op " + uop)
    if k == "BIN" and n.head[0:6] == "BinOp(":
        op: str = head_args(n.head)
        lt: str = imp_rhs_ty(n.kids[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        rt: str = imp_rhs_ty(n.kids[1], pn, pt, ns, ts, ci, cn, cty, ctx)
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


def imp_ann_ty(n: Node) -> str:
    # 局部变量注解的安全解码（只覆盖 ann_ty 的形态；其它返回 "" = 未知，
    # 不 fail-closed —— 该局部名只有参与隐式字段定型时才要求已知）。
    h: str = n.head
    if n.kind == "LEAF":
        if h == "Constant(None)":
            return IR_NONE
        if h[0:5] == "Name(":
            nm: str = head_args(h)
            if nm == "int":
                return IR_INT
            if nm == "bool":
                return IR_BOOL
            if nm == "str":
                return IR_STR
            if nm == "float":
                return IR_FLOAT
            if nm == "bytes":
                return "bytes"
            if nm == "u64":
                return "u64"
            if nm == "big":
                return "big"
            if ty_is_cls(nm) == 1:
                return nm
        return ""
    if n.kind != "BIN" or n.head != "Subscript":
        return ""
    if n.kids[0].kind != "LEAF" or n.kids[0].head[0:5] != "Name(":
        return ""
    cn: str = head_args(n.kids[0].head)
    if cn == "list":
        et: str = imp_ann_ty(n.kids[1])
        if et == "" or et == IR_NONE:
            return ""
        return "list[" + et + "]"
    if cn == "dict":
        tk: Node = n.kids[1]
        if tk.kind != "SEQ" or tk.head != "Tuple" or len(tk.kids) != 2:
            return ""
        kt: str = imp_ann_ty(tk.kids[0])
        vt: str = imp_ann_ty(tk.kids[1])
        if kt != IR_STR or vt == "" or vt == IR_NONE:
            return ""
        if vt != IR_INT and vt != IR_BOOL and vt != IR_STR and ty_is_cls(vt) != 1:
            return ""
        return "dict[" + kt + ", " + vt + "]"
    if cn == "tuple":
        tk2: Node = n.kids[1]
        parts: list[Node] = []
        if tk2.kind == "SEQ" and tk2.head == "Tuple":
            parts = tk2.kids
        else:
            parts.append(tk2)
        txt: str = "tuple["
        i: int = 0
        while i < len(parts):
            et2: str = imp_ann_ty(parts[i])
            if et2 == "" or et2 == IR_NONE:
                return ""
            if i > 0:
                txt += ", "
            txt += et2
            i += 1
        return txt + "]"
    return ""


def imp_scan_stmts(stmts: list[Node], ci: Cls, pn: list[str], pt: list[str],
                   ns: list[str], ts: list[str], names: list[str],
                   tys: list[str], hint: list[int], seq: list[int]) -> None:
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
                                                 ns, ts, ci, names, tys,
                                                 ci.name + "." + at)
                            imp_add_write(ci, names, tys, hint, seq, at, vty,
                                          ci.name + "." + at)
                    j += 1
                # R41 G21：局部名类型（供后续 self.x = 局部名 定型）；保守：
                # 未知类型记 ""（后续使用 fail-closed），不同类型合并记 ""。
                vt: str = imp_use_expr_ty(grp(st, "value:")[0], pn, pt, ns, ts)
                j = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg2: Node = st.groups[j].kids[0]
                        if tg2.kind == "LEAF" and tg2.head[0:5] == "Name(":
                            imp_env_set(ns, ts, head_args(tg2.head), vt)
                    j += 1
            elif h == "AnnAssign":
                # R41 G21：局部注解绑定（UMap.rehash 的 nb: list[int] 等）。
                tg0: Node = grp(st, "target:")[0]
                if tg0.kind == "LEAF" and tg0.head[0:5] == "Name(":
                    ag0: list[Node] = maybe_grp(st, "annotation:")
                    ty0: str = ""
                    if len(ag0) == 1:
                        ty0 = imp_ann_ty(ag0[0])
                    imp_env_set(ns, ts, head_args(tg0.head), ty0)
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
                imp_scan_stmts(st.groups[j2].kids, ci, pn, pt, ns, ts,
                               names, tys, hint, seq)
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
        # R41 G21：每个方法独立的局部名类型表（形参表之外）。
        ns: list[str] = []
        ts: list[str] = []
        imp_scan_stmts(grp(ci.method_defs[j], "body:"), ci, ci.method_pnames[j],
                       ci.method_ptys[j], ns, ts, names, tys, hint, seq)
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

