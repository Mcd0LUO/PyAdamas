# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_base.py —— selfhost/lower_base.py 第 1/3 段（原行 1-899，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_base.py → lower_ir.py → lower_import.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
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
# R87：time.struct_time（stage0 TyKind::StructTime 的 type_name 同文本）。
# 运行期是「9 个 int 的 list」（runtime/rt_time.c 的 tm_to_tuple）。
IR_STRUCT_TIME: str = "time.struct_time"
# R87：os.stat_result（stage0 TyKind::StatResult 的 type_name 同文本）。
# 运行期是「10 个 int 的 list」（runtime/rt_os.c 的 stat_fill）。
IR_STAT_RESULT: str = "os.stat_result"

# ── R61 M2：lowering 的 -O 档位（stage0 LowerOptions.opt_level）──
# stage0 lowering 按 opt_level 分档：>=1 有独立分支（for 元素/range(len(a)) 的
# unchecked 下标标记、min/max/any/all/print 序列元素免边界检查出口），>=2 另有
# 默认开启的 lower 期精化（borrow_opt 借用细化、str_iadd 原地追加、list 后缀…）。
# pa canonical 路径默认 0（与 stage0 `ir -O0` 逐字节，零回归口径）；pa_compiler
# 在 --opt=pipe / --opt-level=N / --lower-opt=N 时把档位写进 OPT_CFG[3]，
# compile_canonical 在 lower 之前调用 lower_set_opt_level 生效。
LOWER_CFG: list[int] = [0]   # [opt_level]
# 全程序 lowering 模式位（stage0 Program::needs_dynamic_big 口径）：
# [0] = 1 表示本模块语法上提到 big（big 字面量 / big 注解 / cast_big）。
# 它决定 dict/set 的 unknown 键 hash kind 走 9（raw-or-big 值哈希分派）
# 与 unknown 域动态算术探针；由 lower_module_ir 前的 dynbig_scan 置位
#（canonical 单模块进程内编译，与 stage0「任一模块提到 big 即整程序置位」
# 的单模块形态等价）。
PROG_FLAGS: list[int] = [0]  # [needs_dynamic_big]

def lower_set_opt_level(n: int) -> None:
    LOWER_CFG[0] = n

def lower_opt_level() -> int:
    return LOWER_CFG[0]

# G15：内建异常族的 IR 类型名。pyadamas 的异常值在 IR 里是堆类型，类型名就是
# 异常类名（stage0 def_heap(mk_exception(name))）；except 绑定槽统一是
# "Exception"（扁平异常值）。这里只列本子集支持的、raise/except 会出现的名字。
EXC_TYPE_NAMES: list[str] = ["Exception", "ValueError", "TypeError", "KeyError", "IndexError", "RuntimeError",
                             "ZeroDivisionError", "StopIteration", "AttributeError", "NameError", "AssertionError",
                             "OverflowError", "LookupError", "ArithmeticError", "NotImplementedError", "OSError",
                             "FileNotFoundError", "UnicodeError", "SystemExit", "KeyboardInterrupt",
                             "BaseException", "MemoryError", "RecursionError", "SyntaxError", "ImportError",
                             "ModuleNotFoundError", "EnvironmentError", "ConnectionError", "EOFError",
                             "UnicodeDecodeError", "UnicodeEncodeError", "TimeoutError", "FileExistsError",
                             "PermissionError", "IsADirectoryError", "NotADirectoryError", "StopAsyncIteration",
                             "GeneratorExit", "CancelledError", "UnboundLocalError", "IOError", "QueueEmpty",
                             "QueueFull", "Warning", "DeprecationWarning", "UserWarning", "RuntimeWarning",
                             "FutureWarning", "PendingDeprecationWarning", "ResourceWarning", "SyntaxWarning",
                             "BytesWarning", "ImportWarning", "UnicodeWarning", "EncodingWarning", "ExceptionGroup",
                             "BaseExceptionGroup", "BrokenPipeError", "ReferenceError", "BufferError",
                             "IndentationError", "TabError", "SystemError", "FloatingPointError", "BlockingIOError",
                             "ChildProcessError", "ConnectionAbortedError", "ConnectionRefusedError",
                             "ConnectionResetError", "InterruptedError", "ProcessLookupError",
                             "UnicodeTranslateError", "WindowsError", "SubprocessError", "TimeoutExpired",
                             "CalledProcessError"]

EXC_NAME_MAP: dict[str, int] = {}
for _exn in EXC_TYPE_NAMES:
    EXC_NAME_MAP[_exn] = 1

def is_exc_name(t: str) -> int:
    if t in EXC_NAME_MAP:
        return 1
    return 0

# R57 R-COV 富异常：e.__cause__ 的静态类型（stage0 mk_optional(mk_exception)）。
IR_EXC_OPT: str = "Exception | None"

def is_exc_ty_text(t: str) -> int:
    # 异常值的静态类型：扁平 Exception / 内建异常名 / 自定义异常类名。
    if t == IR_EXC or is_exc_name(t) == 1:
        return 1
    cix: int = cls_find(t)
    if cix >= 0 and CLASSES[cix].is_exc == 1:
        return 1
    return 0

def is_exc_value_ty(t: str) -> int:
    # 扁平异常值（Exception / 内建异常名 / 平自定义异常类名）；富异常类是真实例，
    # 走普通类字段/方法访问，不算扁平值。
    if t == IR_EXC or is_exc_name(t) == 1:
        return 1
    cix: int = cls_find(t)
    if cix >= 0 and CLASSES[cix].is_exc == 1 and CLASSES[cix].rich == 0:
        return 1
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
                    149, 157, 167, 179, 193, 199, 211, 227, 241, 257, 277, 293, 313,
                    337, 359, 383, 409, 439, 467, 503, 541, 577, 613, 647, 691,
                    733, 797, 863, 929, 997, 1051, 1123, 1201, 1289, 1381, 1499,
                    1607, 1709, 1831, 1973, 2131, 2297, 2473, 2663, 2861, 3079,
                    3319, 3571, 3847, 4139, 4457, 4793, 5153, 5531, 5953, 6397,
                    6871, 7381, 7927, 8513, 9151, 9833, 10567, 11353, 12203,
                    13121, 14107, 15161, 16297, 17519, 18839, 20261, 21787, 23431]

# R89：导入基类的运行期镜像（stage0 IRClassExtBase 同口径）。
class ExtBase:
    def __init__(self, mod: str, cls: str) -> None:
        self.mod: str = mod
        self.cls: str = cls
        self.qual: str = mod + "." + cls

# R34 classself：单层类（无继承/无默认字段值/无类属性/无装饰器）。
# 类注册表/方法槽表是模块级状态：一次 lower 只处理一个模块，入口处清空。
class Cls:
    def __init__(self, cid: int, name: str) -> None:
        self.cid: int = cid
        self.name: str = name
        self.qual: str = mod_runtime_name() + "." + name
        self.dyn_meta: int = 0
        self.needs_dict: int = 0
        self.fields: list[str] = []
        self.field_tys: list[str] = []
        self.methods: list[str] = []
        self.method_defs: list[Node] = []
        self.method_pnames: list[list[str]] = []
        self.method_ptys: list[list[str]] = []
        self.method_rets: list[str] = []
        # R60：每方法一标志（生成器方法 = 1；占两个函数槽 resume+包装）。
        self.method_gen: list[int] = []
        self.method_slots: list[int] = []
        self.method_fidx: list[int] = []
        # R63 T-COV B12：每自有方法一跳过 self 的 ABI 形参元信息
        # [npos,nkw,hv,hk,默认值标记...]（meth_meta；方法 call_sig 不含 self）。
        self.method_meta: list[list[int]] = []
        # R87：方法种类（0 普通 / 1 static / 2 classmethod / 3 property getter /
        # 4 property setter / 5 property deleter / 9 自定义装饰器链）。
        # 口径 = src/typecheck/classdef.cpp 的 MethodKind。
        self.method_kinds: list[int] = []
        # R89：自定义方法装饰器应用后的类属性函数值类型（与 methods 同序；
        # "" = 无自定义装饰器）。trampoline 与类体求值都从这里取类型。
        self.method_deco_tys: list[str] = []
        # R89：类体方法别名（`__str__ = short`；1 = 该槽来自类体别名，类体
        # 求值点不发射 IR —— 别名在编译期是共享实现的第二个方法槽）。
        self.method_alias: list[int] = []
        self.init_slot: int = -1
        self.init_fidx: int = -1
        self.ctor_fidx: int = -1
        self.init_pnames: list[str] = []
        self.init_ptys: list[str] = []
        self.init_meta: list[int] = []
        self.vtable: list[int] = []
        # R39 G21：隐式字段的两阶段扫描中间态（写点证据 → 空 list 类型洞
        # 使用点回填 → 布局定稿）。imp_tys 里的 "" 表示「元素类型洞待回填」。
        self.imp_names: list[str] = []
        self.imp_tys: list[str] = []
        self.imp_hint: list[int] = []
        self.imp_seq: list[int] = []
        # R55 cover2：单继承与自定义异常类。
        # base_cid = 单继承基类在 CLASSES 里的下标（-1 = 无基类）；
        # is_exc = 自定义异常类（基类是内建异常名或另一个平异常类）；
        # rich = 带自有字段/方法的异常类（stage0 is_rich_exception，本轮 fail-closed）；
        # own_n = 本类自有方法数（methods[0:own_n] 都是自有方法）。
        self.base_cid: int = -1
        self.base_name: str = ""
        # R89：基类是**属性形式**的模块类（class X(configparser.ConfigParser)）：
        # 按空基类处理，但该类可能有子类 → 不参与 sealed（虚分派）判定。
        self.modcls_base: int = 0
        # R89：导入基类的完整建模 —— PM_C 下标、导入基类链（叶→根）、
        # 与 vtable 平行的外部实现符号表。
        self.modcls_base_ci: int = -1
        self.ext_bases: list[ExtBase] = []
        self.vtable_ext: list[str] = []
        self.init_pm_row: int = -1
        # R68 T-COV B05：多继承 —— 直接基类 cid（声明序）、完整 MRO（[self,...]）、
        # 布局基类 cid（MRO 里第一个有字段的基类；-1 = 无前缀），以及非布局基类
        # 的字段块起点（blk_cids[k] 的 own_fields 从字段下标 blk_starts[k] 起）。
        self.bases: list[int] = []
        self.mro: list[int] = []
        self.layout_base_cid: int = -1
        self.blk_cids: list[int] = []
        self.blk_starts: list[int] = []
        # R89：非布局基类 vtable 槽里的 adjustor thunk（self 先挪到该基类的
        # 字段块起点再直调真实实现）。与 vtable 槽同序记录，供单继承子类
        # 复用（它的布局前缀就是本类布局，delta 不变）。
        self.thunk_slots: list[int] = []
        self.thunk_fidxs: list[int] = []
        self.thunk_targets: list[int] = []
        self.is_exc: int = 0
        self.rich: int = 0
        self.exc_parent: str = ""
        self.own_n: int = 0
        # 自有显式字段数：隐式字段扫描前记录，布局定稿时用来剥掉已拼好的
        # 基类显式前缀、换成定稿后的完整基类布局。
        self.own_field_n: int = 0
        # 隐式字段扫描前拼进来的基类显式字段数（布局定稿时一并剥掉）。
        self.pre_field_n: int = 0
        # 布局定稿后的自有字段（不含继承前缀；asm 类元数据的字段名表口径）。
        self.own_fields: list[str] = []
        self.own_field_tys: list[str] = []
        # R60 cov-class：类体求值（类属性 + 字段默认值）。
        # own_defaults/own_default_nodes 与**扫描期**自有显式字段同序
        # （i ↔ ci.fields[ci.pre_field_n + i]，布局定稿后仍成立）。
        self.own_defaults: list[int] = []
        self.own_default_nodes: list[Node] = []
        # 类属性（类体里无标注的赋值）：名字 / 值类型 / 隐藏全局下标（-1 未建）。
        self.class_attrs: list[str] = []
        self.class_attr_tys: list[str] = []
        self.class_attr_gis: list[int] = []
        # R89：继承类属性的 COW 写标记（子类在类外 `Cls.attr = v` 首次写时
        # 建自己那份 + 标志全局；口径 = stage0 ClassInfo::cowed_attrs）。
        self.cowed: dict[str, int] = {}
        # R86：__match_args__ 字面量字段名表（空 = 未声明/非字面量 → 位置模式 fail-closed）。
        self.match_args: list[str] = []
        # R88：枚举类语义。is_enum = 1 表示基类是 `from enum import Enum`；
        # enum_members = 成员名（声明序），enum_member_vals = 对应的 int 字面量值
        # （同序）。枚举成员是编译器生成的实例对象（带 name/value 字段），
        # 不是普通类属性（stage0 typecheck/enum.cpp + lower/class_lower.cpp）。
        self.is_enum: int = 0
        self.enum_members: list[str] = []
        self.enum_member_vals: list[int] = []
        # R71 B06：类对象值模型。dec_nodes = 类装饰器表达式（stage0
        # need_class_obj 的装饰器分支；类定义点从下到上应用）。
        self.dec_nodes: list[Node] = []
        self.need_class_obj: bool = True
        # 继承后的方法查找表：base 的已解析项 + 本类覆盖项。lk_own 指向声明类
        # methods 里的下标，lk_owner 是声明类在 CLASSES 里的下标（直接调用用）。
        self.lk_names: list[str] = []
        self.lk_slots: list[int] = []
        self.lk_rets: list[str] = []
        self.lk_ptys: list[list[str]] = []
        self.lk_pnames: list[list[str]] = []
        self.lk_own: list[int] = []
        self.lk_owner: list[int] = []
        # R87：继承展开后的方法种类（与 lk_names 同序）。
        self.lk_kinds: list[int] = []
        # R87：property 表（名字 → getter/setter/deleter 的方法下标；
        # -1 = 无）。下标是**声明类** methods 里的下标；继承展开时连同
        # 声明类 cid 一起带过来（派生类的 method_slots 下标不同）。
        self.prop_getters: dict[str, int] = {}
        self.prop_setters: dict[str, int] = {}
        self.prop_deleters: dict[str, int] = {}
        self.prop_getter_owners: dict[str, int] = {}
        self.prop_setter_owners: dict[str, int] = {}
        # R89：property deleter 的声明类（`del obj.p` 按声明类槽号发 vcall）。
        self.prop_deleter_owners: dict[str, int] = {}

CLASSES: list[Cls] = []
CLASS_TYS: list[str] = []
SLOT_NAMES: list[str] = []
SLOT_VALS: list[int] = []
# R89：当前正在降级的函数的首参静态类型（super() 结果类型推断用；
# expr_type 没有 f 参数，gen_expr 入口同步这份只读上下文）。
CUR_PARAM0: list[str] = [""]
# 本模块里「没有任何子类」的类（stage0 sealed_classes_）：接收者静态类是它时
# 方法调用在编译期解析成 vtable 槽里的具体实现（call.direct）。
SEALED_CIDS: list[int] = []
CLASS_MAP: dict[str, int] = {}

def cls_find(name: str) -> int:
    return CLASS_MAP.get(name, -1)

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

def slot_reserve(name: str, val: int) -> None:
    # R89：导入类的方法槽按**定义模块**的槽号预留（stage0 reserve_imported_
    # method_slots）。空槽用占位名补齐；同槽不同 key = 跨模块槽冲突，fail-closed。
    while len(SLOT_NAMES) <= val:
        SLOT_NAMES.append(chr(1) + "resv" + str(len(SLOT_NAMES)))
        SLOT_VALS.append(len(SLOT_VALS))
    if SLOT_NAMES[val] == name:
        return
    if len(SLOT_NAMES[val]) > 0 and SLOT_NAMES[val][0] == chr(1):
        SLOT_NAMES[val] = name
        return
    unsup("method slot " + str(val) + " conflict: " + SLOT_NAMES[val] +
          " vs " + name)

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

def cls_lk_find(ci: Cls, name: str) -> int:
    # 继承展开后的方法查找（自有 + 祖先；本类覆盖项已就位）。
    i: int = 0
    while i < len(ci.lk_names):
        if ci.lk_names[i] == name:
            return i
        i += 1
    return -1

def meth_kind_of_dec(decs: list[Node]) -> int:
    # R87：方法装饰器种类（口径 = src/typecheck/classdef.cpp decor_kind）。
    # 0 普通 / 1 static / 2 classmethod / 3 property getter / 4 setter /
    # 5 deleter / 9 自定义装饰器链（结果未知）。
    if len(decs) == 0:
        return 0
    if len(decs) > 1:
        return 9
    d: Node = decs[0]
    if d.kind == "LEAF" and d.head[0:5] == "Name(":
        dn: str = head_args(d.head)
        if dn == "staticmethod":
            return 1
        if dn == "classmethod":
            return 2
        if dn == "property":
            return 3
        return 9
    if d.kind == "BIN" and d.head[0:11] == "Attribute(.":
        dn = d.head[11:len(d.head) - 1]
        if dn == "setter":
            return 4
        if dn == "deleter":
            return 5
        if dn == "getter":
            return 3
        return 9
    return 9

def cls_lk_kind(ci: Cls, name: str) -> int:
    # R87：继承展开后的方法种类（-1 = 没有这个方法）。
    i: int = cls_lk_find(ci, name)
    if i < 0:
        return -1
    return ci.lk_kinds[i]

def cls_lk_ret(ci: Cls, name: str) -> str:
    i: int = cls_lk_find(ci, name)
    if i < 0:
        return ""
    return ci.lk_rets[i]

def cls_lk_ptys(ci: Cls, name: str) -> list[str]:
    i: int = cls_lk_find(ci, name)
    if i < 0:
        return []
    return ci.lk_ptys[i]

def cls_lk_pnames(ci: Cls, name: str) -> list[str]:
    i: int = cls_lk_find(ci, name)
    if i < 0:
        return []
    return ci.lk_pnames[i]

def cls_lk_slot(ci: Cls, name: str) -> int:
    i: int = cls_lk_find(ci, name)
    if i < 0:
        return -1
    return ci.lk_slots[i]

def cls_sealed(ci: Cls) -> int:
    if ci.base_name != "" and (builtin_scalar_base(ci.base_name) == 1 or
                               enum_modcls_base(ci.base_name) >= 0 or
                               ci.modcls_base == 1):
        return 0
    i: int = 0
    while i < len(SEALED_CIDS):
        if SEALED_CIDS[i] == ci.cid:
            return 1
        i += 1
    return 0

def cls_build_lk(ci: Cls) -> None:
    # 继承展开的方法查找表（基类在 CLASSES 序里已展开完）。
    # R68 T-COV B05：多继承按 MRO 序合并（MRO 前者胜；基类已含其祖先项）。
    # R87：property getter/setter/deleter **不进**普通方法查找表（它们不是
    # 可调用方法；`obj.p` 读属性走 getter 槽，`obj.p = v` 走 setter 槽）。
    if ci.modcls_base_ci >= 0:
        pymodcls_lk_merge(ci)
    km: int = 1
    while km < len(ci.mro):
        b: Cls = CLASSES[ci.mro[km]]
        # property 表随继承展开（基类已含其祖先项；MRO 前者胜）。
        for pk in b.prop_getters:
            if ci.prop_getters.get(pk, -1) < 0:
                ci.prop_getters[pk] = b.prop_getters[pk]
                ci.prop_getter_owners[pk] = b.prop_getter_owners.get(pk, b.cid)
        for pk2 in b.prop_setters:
            if ci.prop_setters.get(pk2, -1) < 0:
                ci.prop_setters[pk2] = b.prop_setters[pk2]
                ci.prop_setter_owners[pk2] = b.prop_setter_owners.get(pk2, b.cid)
        for pk3 in b.prop_deleters:
            if ci.prop_deleters.get(pk3, -1) < 0:
                ci.prop_deleters[pk3] = b.prop_deleters[pk3]
                ci.prop_deleter_owners[pk3] = b.prop_deleter_owners.get(pk3, b.cid)
        i: int = 0
        while i < len(b.lk_names):
            if cls_lk_find(ci, b.lk_names[i]) < 0:
                ci.lk_names.append(b.lk_names[i])
                ci.lk_slots.append(b.lk_slots[i])
                ci.lk_rets.append(b.lk_rets[i])
                ps: list[str] = []
                k: int = 0
                while k < len(b.lk_ptys[i]):
                    ps.append(b.lk_ptys[i][k])
                    k += 1
                ci.lk_ptys.append(ps)
                ns: list[str] = []
                k = 0
                while k < len(b.lk_pnames[i]):
                    ns.append(b.lk_pnames[i][k])
                    k += 1
                ci.lk_pnames.append(ns)
                ci.lk_own.append(b.lk_own[i])
                ci.lk_owner.append(b.lk_owner[i])
                ci.lk_kinds.append(b.lk_kinds[i])
            i += 1
        km += 1
    j: int = 0
    while j < ci.own_n:
        nm: str = ci.methods[j]
        if j < len(ci.method_kinds) and ci.method_kinds[j] == 3:
            ci.prop_getters[nm] = j
            ci.prop_getter_owners[nm] = ci.cid
            j += 1
            continue
        if j < len(ci.method_kinds) and ci.method_kinds[j] == 4:
            ci.prop_setters[nm] = j
            ci.prop_setter_owners[nm] = ci.cid
            j += 1
            continue
        if j < len(ci.method_kinds) and ci.method_kinds[j] == 5:
            ci.prop_deleters[nm] = j
            ci.prop_deleter_owners[nm] = ci.cid
            j += 1
            continue
        pos: int = cls_lk_find(ci, nm)
        if pos >= 0:
            ci.lk_slots[pos] = ci.method_slots[j]
            ci.lk_rets[pos] = ci.method_rets[j]
            ci.lk_ptys[pos] = ci.method_ptys[j]
            ci.lk_pnames[pos] = ci.method_pnames[j]
            ci.lk_own[pos] = j
            ci.lk_owner[pos] = ci.cid
            ci.lk_kinds[pos] = ci.method_kinds[j]
        else:
            ci.lk_names.append(nm)
            ci.lk_slots.append(ci.method_slots[j])
            ci.lk_rets.append(ci.method_rets[j])
            ci.lk_ptys.append(ci.method_ptys[j])
            ci.lk_pnames.append(ci.method_pnames[j])
            ci.lk_own.append(j)
            ci.lk_owner.append(ci.cid)
            ci.lk_kinds.append(ci.method_kinds[j])
        j += 1

def cls_clear() -> None:
    CLASS_MAP.clear()
    while len(CLASSES) > 0:
        CLASSES.pop()
    while len(CLASS_TYS) > 0:
        CLASS_TYS.pop()
    while len(SEALED_CIDS) > 0:
        SEALED_CIDS.pop()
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
    # The low four base-2^16 digits suffice. Each partial sum fits signed i64.
    a0: int = a & 65535
    a1: int = (a >> 16) & 65535
    a2: int = (a >> 32) & 65535
    a3: int = (a >> 48) & 65535
    b0: int = b & 65535
    b1: int = (b >> 16) & 65535
    b2: int = (b >> 32) & 65535
    b3: int = (b >> 48) & 65535
    p0: int = a0 * b0
    p1: int = (p0 >> 16) + a1 * b0 + a0 * b1
    p2: int = (p1 >> 16) + a2 * b0 + a1 * b1 + a0 * b2
    p3: int = (p2 >> 16) + a3 * b0 + a2 * b1 + a1 * b2 + a0 * b3
    return (p0 & 65535) | ((p1 & 65535) << 16) | ((p2 & 65535) << 32) | ((p3 & 65535) << 48)

def u_lshr(h: int, k: int) -> int:
    return (h >> k) & ((1 << (64 - k)) - 1)

def u_utf8(s: str) -> list[int]:
    # R62 T-COV B05：按**字节**取串（s.encode()）—— 与 asm_func.u_utf8 同口径
    # （正常 UTF-8 串/名字结果不变；bytes 字面量的非 UTF-8 原始字节也精确）。
    out: list[int] = []
    bv: bytes = s.encode()
    i: int = 0
    while i < len(bv):
        out.append(bv[i])
        i += 1
    return out

def u_hash(s: str) -> int:
    # std::hash<std::string> = libstdc++ _Hash_bytes(data, len, 0xc70f6907)
    data: bytes = s.encode()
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
        # R52 cover1：unknown 槽的「持有引用」静态标记（stage0 slot_owned）。
        # 出口 release_slots 只释放写过的 unknown 槽（未写过的槽是 0，不能 dec）。
        self.slot_owned: list[int] = []
        # R59 m4-parity：堆槽「曾收到非堆/unknown 源」标记（stage0 slot_unknown）：
        # 覆盖释放与出口释放改用注册表 dec（rc_dec_unknown）。
        self.slot_unknown: list[int] = []
        self.ann_unknown: list[int] = []  # 显式 object/Any 槽，不能按某一次标量写入定型
        self.slot_names: list[str] = []  # 槽号 -> 名字（查表用）
        self.slot_ids: list[int] = []
        self.blocks: list[BBlk] = []
        self.cur: int = 0
        self.nv: int = 0
        self.vtypes: list[str] = []
        self.wire: str = ""
        self.literal_ids: list[int] = []
        self.big_ids: list[int] = []
        self.wire_weight: int = 0
        # R70 M4：每 vreg 非负打标（stage0 IRFunction::vreg_nonneg 的 lower 期口径；
        # fn_def 按 nonneg_of 规则逐条填，fn_alloc 补 0）。div-const 判据经进程内
        # 池交给 asm（lower_base_a 的 NN 池；IR 文本不变）。
        self.vnn: list[int] = []
        self.loops_end: list[int] = []
        self.loops_cont: list[int] = []
        # R55 cover2：每个循环进入点的 cleanup 栈深度（break/continue 穿出
        # 异常保护区时要 emit_cleanup_exits 到这一层）。
        self.loops_ck: list[int] = []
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
        # R63 M4 RA：borrow.cpp 只读借用遍置 slot_owned=false 的槽（PARAM 根）。
        # 与 borrow_slots 分开记：后者是 BoolOp 借用槽（-O0 就存在，release_heap_slots
        # 按它跳发 load/dec 空洞）；本表只服务 -O2 帧记录的 owned 重建。
        self.owned_false: list[int] = []
        # G15 异常处理（lower/exc.cpp 的 FuncCtx::Cleanup 编译期栈）：
        # 每项 = [kind, mark_slot, body]；kind：
        #   "zc"   零开销 try 的保护区清理（早退：EhLeave + RcCleanup）
        #   "done" except 体的 ExcDone（早退/raise 前收尾异常上下文）
        #   "finally" setjmp finally 的清理（HandlerDiscard + 内联 finalbody）
        #   "handler" 老 setjmp try / except 绑定守卫的 HandlerDiscard
        self.ck_kind: list[str] = []
        self.ck_slot: list[int] = []
        self.ck_body: list[list[Node]] = []
        # R50 With："with" 项的 __exit__ 清理信息（早退 return/break/continue 时
        # emit_cleanup_exits 要发 handler_discard + __exit__(None×n)）。其他 kind
        # 的占位值是 -1/""/0（clean_push/clean_pop 保持一致的长度）。
        self.ck_mgr: list[int] = []
        self.ck_exit: list[int] = []
        self.ck_ret: list[str] = []
        self.ck_nargs: list[int] = []
        # R89：finally 清理项词法上所属的循环（stage0 FuncCtx::Cleanup 的
        # loop_brk/loop_cont/loop_depth）：close 重放 finally 体时，循环栈
        # 已经空了，finally 体里的 break/continue 要按这份记录找回目标块。
        self.ck_loop_brk: list[int] = []
        self.ck_loop_cont: list[int] = []
        self.ck_loop_depth: list[int] = []
        # 当前是否在零开销 try 保护区内：决定 raise 走 pa_eh_raise*（_Unwind 版）。
        self.zc_depth: int = 0
        # R75：词法上包住当前 try 的 finally 层数（stage0 collect_zero_cost_tries
        # 的 under_finally 集合口径：pf = 自带 finally 或本计数 > 0）。
        self.under_fin: int = 0
        # R50 legacy setjmp：函数里出现过 HandlerPush（老 try 路径/with）。
        # stage0 backend 在 -O0 只把它用于 regalloc 的 handler-hazard 判据
        # （保护区内写过的槽不提升到 callee-saved 寄存器）；IR dump 不含该
        # 标志，canonical 路径由 lower 在进程内交给 asm。
        self.has_handlers: int = 0
        # R56 T-COV-2：嵌套函数（闭包子集）。
        #   self_name/self_idx/self_fty：本函数若是嵌套 def，其源码名/全局函数下标/
        #     func(...) 类型文本；函数体内对自身的引用发 func.addr（stage0
        #     st_->self_def 口径，不走槽/全局）。
        #   is_method：由 compile_method 建的方法体（嵌套 def 在方法里本实现
        #     fail-closed，错误信息用）。
        self.self_name: str = ""
        self.self_idx: int = -1
        self.self_fty: str = ""
        self.is_method: int = 0
        # R89：多继承 adjustor thunk（本函数 = 把 self 挪 8*delta 后直调目标）。
        self.mi_thunk: int = 0
        self.mi_thunk_target: int = -1
        # R56 T-COV-2 闭包：
        #   pnames：形参名（cell 初值 / 形参判定用）。
        #   cell_names/cell_tys/cell_slots：本函数被子孙捕获的局部名（字典序）、
        #     原类型、cell 槽号（槽类型 = list[原类型]）。
        #   caps/cap_tys：本函数从外层捕获的名字（env 顺序，字典序）、原类型。
        #   env_slot：嵌套函数隐藏的闭包环境槽（unknown，最后分配；入口 %r10 写入）。
        self.pnames: list[str] = []
        # R69 qdebt：*args 形参槽号（load.slot 的 vreg 类型文本用 tuple[T, ...]）。
        self.vararg_slots: list[int] = []
        self.cell_names: list[str] = []
        self.cell_tys: list[str] = []
        self.cell_slots: list[int] = []
        self.caps: list[str] = []
        self.cap_tys: list[str] = []
        self.env_slot: int = -1
        # 嵌套 def 的捕获分析结果：按语句遍历顺序与 emit_nested_bind 一一对应
        # （Node 对象比较在 pa 子集里是类实例比较，不可用 → 用顺序游标）。
        self.child_names: list[str] = []
        self.child_cap_names: list[list[str]] = []
        self.child_cap_tys: list[list[str]] = []
        self.child_cap_cur: int = 0
        # R57 T-COV async：协程 resume 状态机字段。
        self.is_coro: int = 0
        # R60 cov-gen2：可挂起帧种类（0=普通函数；1=生成器 resume；2=协程/
        # 异步生成器 resume）。is_coro 对两者都为 1（stage0 is_generator 口径），
        # 需要区分的子集判定（如「协程 for over sequence 未建模」）用本字段。
        self.gen_kind: int = 0
        self.gen_mark_slot: int = -1
        self.gen_exc_cur: int = -1
        self.gen_exc_top: int = -1
        self.gen_exc_tok: int = -1
        self.gen_async_result: str = ""
        self.gen_states: list[int] = []
        self.gen_cont: list[int] = []
        self.gen_state_next: int = 0
        # R89：yield from 委托状态（stage0 FuncCtx::GenState 的 delegate_* 字段）。
        # 委托挂起点被 throw() 命中时要把帧里的异常取走交给子生成器（见
        # gen_dispatch_throw 的 delegate 分支），close 时要先关掉子生成器
        # （清理由内到外）。按下标与 gen_states 对齐（-1 = 非委托挂起点）。
        self.gen_del_cond: list[int] = []
        self.gen_del_exc: list[int] = []
        self.gen_del_gen: list[int] = []

class IrMod:
    def __init__(self, srcpath: str) -> None:
        self.mixed_globals: list[str] = []
        self.globals_n: list[str] = []
        self.globals_t: list[str] = []
        self.strings: list[str] = []
        # R47：字符串常量池按 str/bytes 分域去重（stage0 intern_lit 的 is_bytes
        # 标志）：同内容的 b"hello" 与 "hello" 是**两个**池项，IR 逐字节要求。
        # 0 = str，1 = bytes。
        self.str_bytes: list[int] = []
        # R39 G10：big 字面量池（十进制串，含符号；按首次使用去重）。
        # IR dump 不打印这个大数池（stage0 dump_ir 只打 string #N），asm 侧
        # 需要十进制串来算 limb 表，所以由 lower 通过 lower_big_pool() 传给
        # asm（canonical 路径进程内传递）。
        self.bigs: list[str] = []
        self.funcs: list[IrFn] = []
        self.srcpath: str = srcpath
        self.cur_line: int = 0
        self.fn_names: list[str] = []     # 顶层函数名（按 fidx-1 索引）
        # Grow the per-module index lazily: imports may append hidden functions.
        self.fn_indexed: int = 0
        self.fn_first: dict[str, int] = {}
        self.fn_counts: dict[str, int] = {}
        self.fn_params: list[list[str]] = []
        self.fn_rets: list[str] = []
        # R60：调用点静态返回类型快照（stage0 typecheck 第一阶段口径；生成器
        # 元素类型在其后按回填形参 refine，但调用点仍看到旧类型）。
        self.fn_call_rets: list[str] = []
        # R70 qdebt 262：stage0 typecheck 的 FuncInfo.ret 为 null（未注解且函数
        # 体无 return 语句）时，IRFunction.ret（ABI）= unknown、类型文本/调用点
        # 类型 = None —— 「拆 ABI-ret / call-ret 两表」的标记（1 = 该函数）。
        self.fn_ret_null: list[int] = []
        self.fn_expected: list[int] = []  # 顶层函数名 -> 预期函数下标（类插入方法后仍确定）
        # R57 T-COV covinf：缺注解推断用的函数 AST 节点表（与 fn_names 同序）。
        self.fn_nodes: list[Node] = []
        # 推断阶段需要模块语句列表（调用点证据扫描的根作用域）。
        self.mod_body: list[Node] = []
        # 每个函数 def 的行号（与 fn_names 同序）：嵌套 def 的定位键（(名字, 行)
        # 唯一，避免同作用域重名/推断顺序早于编译顺序时的下标错配）。
        self.fn_lines: list[int] = []
        # 表达式行号口径（stage0 lower_expr 的 cur_line_ = e.line）：单行语句里
        # 外层表达式节点行号恒为语句行；f-string 内嵌表达式在子解析器里从 1 起。
        self.expr_line: int = 0
        # R37 G17/G11：空容器字面量的「期望类型」（stage0 从 typecheck 的
        # expected 上下文拿）；AnnAssign 在求值 RHS 前置入 annotation 类型。
        self.expect: str = ""
        # R56 T-COV-2：precompute 的函数下标游标（precompute_stmts 递归用）。
        self.fn_scan_count: int = 1
        self.vt_wrappers: list[IrFn] = []
        # R57 T-COV async：与 fn_names 同下标的 async 标记（1=协程；双函数槽）。
        self.fn_async: list[int] = []
        self.fn_gen: list[int] = []  # R59 T-COV B08：生成器标记（1=生成器；双函数槽）
        # R60：生成器元素类型待补标记（形参缺注解 → infer 之后补算 Y）。
        self.fn_gen_pending: list[int] = []
        self.gen_count: int = 0  # 生成器表下标（gen.new gN 的 N）
        self.gen_meta: list[str] = []  # 生成器元数据行（asm 侧通道）
        # R60 cov-class：类体求值命名空间（stage0 st_->class_body_vals /
        # class_body_attrs）。一次只求值一个类体（类内定义类未建模）。
        self.cb_names: list[str] = []
        self.cb_vals: list[int] = []
        self.cb_tys: list[str] = []
        self.cb_attr_names: list[str] = []
        self.cb_attr_gis: list[int] = []
        self.cb_attr_tys: list[str] = []
        self.gmap: dict[str, int] = {}
        self.global_cursor: int = 0
        self.smap: dict[str, int] = {}
        self.packets: list[str] = []
        self.lowered: int = 0
        self.lazy_bodies: int = 0  # allow deferred decode only for in-memory O0
        self.lower_lanes: list[int] = []
        self.lower_rank: int = -1
        self.lower_count: int = 0

def reset_globals(m: IrMod) -> None:
    m.globals_n = []
    m.globals_t = []
    m.gmap = {}
    m.global_cursor = 0

def gfind(m: IrMod, name: str) -> int:
    # Inference appends globals directly. Index each new suffix once,
    # retaining the first binding when temporary names are repeated.
    i: int = m.global_cursor
    while i < len(m.globals_n):
        key: str = m.globals_n[i]
        if m.gmap.get(key, -1) < 0:
            m.gmap[key] = i
        i += 1
    m.global_cursor = i
    return m.gmap.get(name, -1)

def gadd(m: IrMod, name: str, ty: str) -> int:
    gi: int = gfind(m, name)
    if gi >= 0:
        return gi
    m.globals_n.append(name)
    m.globals_t.append(ty)
    m.gmap[name] = len(m.globals_n) - 1
    m.global_cursor = len(m.globals_n)
    return len(m.globals_n) - 1

def intern_str(m: IrMod, s: str) -> int:
    si: int = m.smap.get(s, -1)
    if si >= 0:
        return si
    m.strings.append(s)
    m.str_bytes.append(0)
    m.smap[s] = len(m.strings) - 1
    return len(m.strings) - 1

def intern_bytes(m: IrMod, s: str) -> int:
    # stage0 const_bytes / intern_lit(s, is_bytes=true)：与 str 池项互不去重。
    i: int = 0
    while i < len(m.strings):
        if m.str_bytes[i] == 1 and m.strings[i] == s:
            return i
        i += 1
    m.strings.append(s)
    m.str_bytes.append(1)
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

# R50：每函数的 has_handlers 标志（IR dump 不含；canonical 路径进程内交给 asm）。
HANDLER_POOL: list[int] = []

# R57 T-OPT：每函数真实 vreg 尺寸（C++ IRFunction::vreg_ty.size() 口径）。IR dump
# 只发「被引用的 vreg 号」；lower 期 alloc 过又被 fixup 删掉指令的尾部 vreg 是
# 「幽灵 vreg」——文本看不见，但 C++ 优化 pass 用 vreg_ty.size() 分配新 vreg，
# 编号会跳过它们。canonical --opt=* 路径在进程内交给 IR 框架（ir_set_vreg_sizes）。
VREG_POOL: list[int] = []

# R57c T-OPT：字符串池 is_bytes 标志（IR dump 不打印；C++ IRStringLit::is_bytes）。
# rc_immortal_elide 的 char_tab_const 要求 !is_bytes（单字节 ASCII *str* 字面量），
# 文本里单字节 ASCII bytes 字面量与 str 字面量不可区分 -> canonical --opt=* 路径
# 在进程内交给 IR 框架（ir_set_opt_meta 第三参）。
STRBYTES_POOL: list[int] = []

def lower_vreg_sizes() -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < len(VREG_POOL):
        out.append(VREG_POOL[i])
        i += 1
    return out

def lower_handler_flags() -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < len(HANDLER_POOL):
        out.append(HANDLER_POOL[i])
        i += 1
    return out

# R63 M4 RA：每函数**基础槽**的 slot_owned 静态标记（stage0 IRFunction::new_slot
# 默认「堆类型 = owned」，finalize_param_borrows / borrow.cpp 再置 0；IR dump
# 不含该 flag）。canonical -O2 的帧记录 owned 清单必须按它重建：-O2 优化会把
# 槽的 RC 记账（load.slot + rc_dec）删掉，文本启发式无法再分辨 owned 与借用槽。
# 与 HANDLER_POOL 同机制：lower 结束（含 borrow 遍）后按函数序填充，asm 侧按
# f.idx 取用；内联追加的槽不在池里（asm 侧回退文本启发式）。
OWNED_FLAT: list[int] = []
OWNED_OFF: list[int] = []

def lower_owned_flags(fi: int) -> list[int]:
    out: list[int] = []
    if fi < 0 or fi + 1 >= len(OWNED_OFF):
        return out
    i: int = OWNED_OFF[fi]
    while i < OWNED_OFF[fi + 1]:
        out.append(OWNED_FLAT[i])
        i += 1
    return out

def lower_str_bytes() -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < len(STRBYTES_POOL):
        out.append(STRBYTES_POOL[i])
        i += 1
    return out

# R61 M2：每函数闭包形态（IR dump 不含；C++ IRFunction::env_slot / ClosureMeta.cells 口径）。
# inline 的 can_inline = simple_closure（env/cells 均空）&& !has_handlers && ...
# （src/lower/lower.cpp:711-716）；rewrite_direct_calls 另需 callee.env_slot < 0
# （src/opt/inline.cpp:755）。env 槽只表现为一个 unknown 槽、cell 槽与普通 list 槽同形 ——
# 文本层不可见，与 VREG_POOL 同机制进程内交接（ir_set_opt_meta 第四/五参）。
ENV_SLOT_POOL: list[int] = []
CELL_FLAG_POOL: list[int] = []
# R89：间接调用点是否把 float 实参按 unknown 域装箱（stage0 Inst::dyn_boxed_args；
# IR dump 不含）。元素 = "<函数下标>:<结果 vreg>"；asm 侧按 (f.idx, ins.dst) 查。
# 只由 lower_call.gen_dyn_unknown_call 登记（实参里至少一个 float 被 pa_any_from_f64
# 装箱时），目标 shim 读 pa_dyn_argbox 解盒。
DYN_BOX_SITES: list[str] = []
DYN_BOX_POOL: list[str] = []

def lower_env_slots() -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < len(ENV_SLOT_POOL):
        out.append(ENV_SLOT_POOL[i])
        i += 1
    return out

def lower_cell_flags() -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < len(CELL_FLAG_POOL):
        out.append(CELL_FLAG_POOL[i])
        i += 1
    return out

def dyn_box_reset() -> None:
    while len(DYN_BOX_SITES) > 0:
        DYN_BOX_SITES.pop()

def dyn_box_note(fidx: int, dst: int) -> None:
    DYN_BOX_SITES.append(str(fidx) + ":" + str(dst))

def lower_dyn_box_sites() -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(DYN_BOX_POOL):
        out.append(DYN_BOX_POOL[i])
        i += 1
    return out
