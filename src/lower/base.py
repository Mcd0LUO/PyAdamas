# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_base.py —— selfhost/lower_base.py 第 1/3 段（原行 1-899，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_base.py → lower_ir.py → lower_import.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# selfhost/lower.py —— AST → stage0 `-O0` IR 文本（自举 canonical 路径）
#
# 目标：把 selfhost/parser.py 产出的 AST 子集，lower 成与 stage0
# `pyadamas ir -O0 <src>` **逐字节相同**的 IR 文本；再交给 selfhost/asm.py 的
# parse_ir/emit_module 发射 x86-64 汇编，与 stage0 `asm -O0` 逐字节对拍。
#
# 子集（int 标量；不支持的一律 fail-closed —— 抛 ValueError，绝不静默错值）：
#   * 模块级：int 全局、顶层语句、顶层 def（无装饰器）；
#   * 函数：int/bool 形参与局部、return（int/bool/None）、if/elif/else、while、
#     for-range(1~2 参，顶层循环变量按全局)、静态可解析的顶层函数直接调用、print(int)、
#     算术 + - * // % **、位运算 & | ^ << >>、比较、and/or 短路、not/~；
# AugAssign（+= -= *= //= %= **= &= |= ^= <<= >>=）与 // % 的 IR 形态见历史记录；
#   * 不支持：float/str 值、容器、类、异常、生成器、/（浮点真除）、链式比较、嵌套 def、
#     闭包、默认参数、*args/**kwargs、import、装饰器、3 参 range、for-in-list、
#     for/while-else（一律 exit 2）。
#
# 逐字节契约（由 stage0 lowering 决定，反推细节见 docs/arch/73-r30-lower.md）：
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
# time.struct_time（stage0 TyKind::StructTime 的 type_name 同文本）。
# 运行期是「9 个 int 的 list」（runtime/rt_time.c 的 tm_to_tuple）。
IR_STRUCT_TIME: str = "time.struct_time"
# os.stat_result（stage0 TyKind::StatResult 的 type_name 同文本）。
# 运行期是「10 个 int 的 list」（runtime/rt_os.c 的 stat_fill）。
IR_STAT_RESULT: str = "os.stat_result"

def lower_read_overrides(options: LowerOptions) -> bool:
    suffix = os.getenv("PYADAMAS_LIST_SUFFIX")
    if suffix != None:
        setting: str = suffix
        options.list_suffix = setting != "" and setting != "0"
    elide = os.getenv("PYADAMAS_EXIT_DEC_ELIDE")
    if elide == None:
        return False
    value: str = elide
    options.exit_elide = value != "0"
    return True


EXC_NAME_MAP: dict[str, int] = {}
for _exn in EXC_TYPE_NAMES:
    EXC_NAME_MAP[_exn] = 1

def is_exc_name(t: str) -> bool:
    return t in EXC_NAME_MAP

# R-COV 富异常：e.__cause__ 的静态类型（stage0 mk_optional(mk_exception)）。
IR_EXC_OPT: str = "Exception | None"

def is_exc_ty_text(scope_ctx: PyImportContext, t: str) -> bool:
    # 异常值的静态类型：扁平 Exception / 内建异常名 / 自定义异常类名。
    if t == IR_EXC or is_exc_name(t):
        return True
    cix: int = cls_find(scope_ctx, t)
    if cix >= 0 and scope_ctx.registry.items[cix].is_exc == 1:
        return True
    return False

def is_exc_value_ty(scope_ctx: PyImportContext, t: str) -> bool:
    # 扁平异常值（Exception / 内建异常名 / 平自定义异常类名）；富异常类是真实例，
    # 走普通类字段/方法访问，不算扁平值。
    if t == IR_EXC or is_exc_name(t):
        return True
    cix: int = cls_find(scope_ctx, t)
    if cix >= 0 and scope_ctx.registry.items[cix].is_exc == 1 and scope_ctx.registry.items[cix].rich == 0:
        return True
    return False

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

# 导入基类的运行期镜像（stage0 IRClassExtBase 同口径）。
class ExtBase:
    def __init__(self, mod: str, cls: str) -> None:
        self.mod: str = mod
        self.cls: str = cls
        self.qual: str = mod + "." + cls

# 声明类保留自有方法和按 MRO 展开的分派表。
class MethodFlags:
    def __init__(self, is_generator: bool, is_alias: bool) -> None:
        self.is_generator: bool = is_generator
        self.is_alias: bool = is_alias


METHOD_DECORATED: int = 9


class Cls:
    def __init__(self, cid: int, name: str) -> None:
        self.cid: int = cid
        self.sealed: bool = False
        self.field_index: BindingIndex = BindingIndex(0)
        self.method_index: BindingIndex = BindingIndex(0)
        self.resolved_index: BindingIndex = BindingIndex(0)
        self.abstract_methods: set[str] = set()
        self.name: str = name
        self.qual: str = ""
        self.dyn_meta: int = 0
        self.needs_dict: int = 0
        self.fields: list[str] = []
        self.field_tys: list[str] = []
        self.methods: list[str] = []
        self.body_plans: list[BodyPlan] = []
        self.method_defs: list[Node] = []
        self.method_pnames: list[list[str]] = []
        self.method_ptys: list[list[str]] = []
        self.method_rets: list[str] = []
        self.method_flags: list[MethodFlags] = []
        self.method_slots: list[int] = []
        self.method_fidx: list[int] = []
        # T-COV B12：每自有方法一跳过 self 的 ABI 形参元信息
        # [npos,nkw,hv,hk,默认值标记...]（meth_meta；方法 call_sig 不含 self）。
        self.method_meta: list[list[int]] = []
        # 方法种类（0 普通 / 1 static / 2 classmethod / 3 property getter /
        # 4 property setter / 5 property deleter / 9 自定义装饰器链）。
        self.method_kinds: list[int] = []
        # 自定义方法装饰器应用后的类属性函数值类型（与 methods 同序；
        # "" = 无自定义装饰器）。trampoline 与类体求值都从这里取类型。
        self.method_deco_tys: list[str] = []
        self.init_slot: int = -1
        self.init_fidx: int = -1
        self.ctor_fidx: int = -1
        self.init_pnames: list[str] = []
        self.init_ptys: list[str] = []
        self.init_meta: list[int] = []
        self.vtable: list[int] = []
        # G21：隐式字段的两阶段扫描中间态（写点证据 → 空 list 类型洞
        # 使用点回填 → 布局定稿）。imp_tys 里的 "" 表示「元素类型洞待回填」。
        self.imp_names: list[str] = []
        self.imp_tys: list[str] = []
        self.imp_hint: list[int] = []
        self.imp_seq: list[int] = []
        # cover2：单继承与自定义异常类。
        # base_cid = 单继承基类在 CLASSES 里的下标（-1 = 无基类）；
        # is_exc = 自定义异常类（基类是内建异常名或另一个平异常类）；
        # rich = 带自有字段/方法的异常类（stage0 is_rich_exception，本轮 fail-closed）；
        # own_n = 本类自有方法数（methods[0:own_n] 都是自有方法）。
        self.base_cid: int = -1
        self.base_name: str = ""
        # Positive source evidence for object escape proofs.
        self.plain_base_free: bool = False
        # 基类是**属性形式**的模块类（class X(configparser.ConfigParser)）：
        # 按空基类处理，但该类可能有子类 → 不参与 sealed（虚分派）判定。
        self.modcls_base: int = 0
        # 导入基类的完整建模 —— PM_C 下标、导入基类链（叶→根）、
        # 与 vtable 平行的外部实现符号表。
        self.modcls_base_ci: int = -1
        self.ext_bases: list[ExtBase] = []
        self.vtable_ext: list[str] = []
        self.init_pm_row: int = -1
        # T-COV B05：多继承 —— 直接基类 cid（声明序）、完整 MRO（[self,...]）、
        # 布局基类 cid（MRO 里第一个有字段的基类；-1 = 无前缀），以及非布局基类
        # 的字段块起点（blk_cids[k] 的 own_fields 从字段下标 blk_starts[k] 起）。
        self.bases: list[int] = []
        self.mro: list[int] = []
        self.layout_base_cid: int = -1
        self.blk_cids: list[int] = []
        self.blk_starts: list[int] = []
        # 非布局基类 vtable 槽里的 adjustor thunk（self 先挪到该基类的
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
        # cov-class：类体求值（类属性 + 字段默认值）。
        # own_defaults/own_default_nodes 与**扫描期**自有显式字段同序
        # （i ↔ ci.fields[ci.pre_field_n + i]，布局定稿后仍成立）。
        self.own_defaults: list[int] = []
        self.own_default_nodes: list[Node] = []
        # 类属性（类体里无标注的赋值）：名字 / 值类型 / 隐藏全局下标（-1 未建）。
        self.class_attrs: list[str] = []
        self.class_attr_tys: list[str] = []
        self.class_attr_gis: list[int] = []
        # 继承类属性的 COW 写标记（子类在类外 `Cls.attr = v` 首次写时
        # 建自己那份 + 标志全局；口径 = stage0 ClassInfo::cowed_attrs）。
        self.cowed: dict[str, int] = {}
        # __match_args__ 字面量字段名表（空 = 未声明/非字面量 → 位置模式 fail-closed）。
        self.match_args: list[str] = []
        # 枚举类语义。is_enum = 1 表示基类是 `from enum import Enum`；
        # enum_members = 成员名（声明序），enum_member_vals = 对应的 int 字面量值
        # （同序）。枚举成员是编译器生成的实例对象（带 name/value 字段），
        # 不是普通类属性。
        self.is_enum: int = 0
        self.enum_members: list[str] = []
        self.enum_member_vals: list[int] = []
        # B06：类对象值模型。dec_nodes = 类装饰器表达式（stage0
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
        # 继承展开后的方法种类（与 lk_names 同序）。
        self.lk_kinds: list[int] = []
        # property 表（名字 → getter/setter/deleter 的方法下标；
        # -1 = 无）。下标是**声明类** methods 里的下标；继承展开时连同
        # 声明类 cid 一起带过来（派生类的 method_slots 下标不同）。
        self.prop_getters: dict[str, int] = {}
        self.prop_setters: dict[str, int] = {}
        self.prop_deleters: dict[str, int] = {}
        self.prop_getter_owners: dict[str, int] = {}
        self.prop_setter_owners: dict[str, int] = {}
        # property deleter 的声明类（`del obj.p` 按声明类槽号发 vcall）。
        self.prop_deleter_owners: dict[str, int] = {}

class ClassRegistry:
    # A name may occur in an annotation before its layout is available.
    def __init__(self) -> None:
        self.names: list[str] = []
        self.declared: set[str] = set()
        self.items: list[Cls] = []
        self.by_name: dict[str, int] = {}
        self.slots: list[str] = []
        self.slot_index: dict[str, int] = {}


def cls_find(scope_ctx: PyImportContext, name: str) -> int:
    return scope_ctx.registry.by_name.get(name, -1)


def slot_for(scope_ctx: PyImportContext, name: str) -> int:
    registry: ClassRegistry = scope_ctx.registry
    index: int = registry.slot_index.get(name, -1)
    if index < 0:
        index = len(registry.slots)
        registry.slots.append(name)
        registry.slot_index[name] = index
    return index


def slot_reserve(scope_ctx: PyImportContext, name: str, val: int) -> None:
    # Imported bases use their defining module’s slot numbers. Keep gaps
    # reserved and resolve duplicate spellings to the first physical slot.
    registry: ClassRegistry = scope_ctx.registry
    while len(registry.slots) <= val:
        registry.slots.append(chr(1) + "resv" + str(len(registry.slots)))
    old: str = registry.slots[val]
    if old != name and not old.startswith(chr(1)):
        unsup("method slot " + str(val) + " conflict: " + old + " vs " + name)
    registry.slots[val] = name
    if registry.slot_index.get(name, val + 1) > val:
        registry.slot_index[name] = val


def cls_field_find(ci: Cls, name: str) -> int:
    return ci.field_index.lookup(ci.fields, name)


def cls_method_find(ci: Cls, name: str) -> int:
    return ci.method_index.lookup(ci.methods, name)


def cls_lk_find(ci: Cls, name: str) -> int:
    return ci.resolved_index.lookup(ci.lk_names, name)


def meth_kind_of_dec(decs: list[Node]) -> int:
    # 方法装饰器分类：
    # 0 普通 / 1 static / 2 classmethod / 3 property getter / 4 setter /
    # 5 deleter / 9 自定义装饰器链（结果未知）。
    if not decs:
        return 0
    if len(decs) > 1:
        return 9
    d: Node = decs[0]
    if is_name_expr(d):
        dn: str = head_args(d.head)
        if dn == "staticmethod":
            return 1
        if dn == "classmethod":
            return 2
        if dn == "property":
            return 3
        return 9
    if is_attribute_expr(d):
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
    # 继承展开后的方法种类（-1 = 没有这个方法）。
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

def cls_sealed(imports_ctx: PyImportContext, ci: Cls) -> bool:
    if ci.base_name != "" and (builtin_scalar_base(ci.base_name) or
                               enum_modcls_base(imports_ctx, ci.base_name) >= 0 or
                               ci.modcls_base == 1):
        return False
    return ci.sealed

def cls_build_lk(imports_ctx: PyImportContext, ci: Cls) -> None:
    # 继承展开的方法查找表（基类在 CLASSES 序里已展开完）。
    # T-COV B05：多继承按 MRO 序合并（MRO 前者胜；基类已含其祖先项）。
    # property getter/setter/deleter **不进**普通方法查找表（它们不是
    # 可调用方法；`obj.p` 读属性走 getter 槽，`obj.p = v` 走 setter 槽）。
    if ci.modcls_base_ci >= 0:
        pymodcls_lk_merge(imports_ctx, ci)
    km: int = 1
    while km < len(ci.mro):
        b: Cls = imports_ctx.registry.items[ci.mro[km]]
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

def is_name_expr(node: Node) -> bool:
    return node.kind == "LEAF" and node.head.startswith("Name(")

def is_attribute_expr(node: Node) -> bool:
    return node.kind == "BIN" and node.head.startswith("Attribute(.")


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
        self.args: str = ""
        self.dash: int = 0
        self.encoded: str = ""
        self.uses: list[int] = []
        self.operands: IROperands = IROperands()
        self.dst: int = -1
        self.typ: str = ""
        self.line: int = 0
        # Lowering-only binding facts, consumed before IR packet serialization.
        self.local_read: int = -1
        self.local_store: int = -1
        self.local_clear: int = 0
        self.local_guard: int = 0
        self.local_zc: int = 0

class BBlk:
    def __init__(self, name: str) -> None:
        self.name: str = name
        self.insts: list[Rec] = []
        self.local_land: int = -1  # implicit edge from try entry to zero-cost handler

class ClosureEntry:
    def __init__(self, name: str, ty: str, annotated: int) -> None:
        self.name: str = name
        self.ty: str = ty
        self.annotated: int = annotated
        self.slot: int = -1  # 本地 cell 的槽；自由变量按环境顺序取值。


def closure_index(name: str, entries: list[ClosureEntry]) -> int:
    for i, entry in enumerate(entries):
        if entry.name == name:
            return i
    return -1


class ChildCaps:
    def __init__(self, name: str, entries: list[ClosureEntry]) -> None:
        self.name: str = name
        self.entries: list[ClosureEntry] = entries


class CleanupEntry:
    # Push sites finish initializing the entry before lowering any body that can suspend.
    def __init__(self, kind: str, slot: int, body: list[Node]) -> None:
        self.kind: str = kind
        self.slot: int = slot
        self.body: list[Node] = body
        self.pending_slot: int = -1
        self.manager: int = -1
        self.exit_slot: int = -1
        self.exit_type: str = ""
        self.exit_args: int = 0
        self.break_target: int = -1
        self.continue_target: int = -1
        self.loop_depth: int = 0


class YieldDelegate:
    def __init__(self, resume_block: int, exception_slot: int, child_slot: int) -> None:
        self.resume_block: int = resume_block
        self.exception_slot: int = exception_slot
        self.child_slot: int = child_slot


class SlotOwnership:
    # Writes and dynamic-value history are dense. Borrow decisions are sparse:
    # a source borrow suppresses emission, a proven borrow only affects the final frame.
    def __init__(self) -> None:
        self.acquired: list[int] = []
        self.dynamic: list[int] = []
        self.borrowed: list[int] = []
        self.refined: list[int] = []
        self.written_params: list[int] = []

    def allocate(self) -> None:
        self.acquired.append(0)
        self.dynamic.append(0)

    def acquire(self, slot: int) -> None:
        self.acquired[slot] = 1

    def mark_dynamic(self, slot: int) -> None:
        self.dynamic[slot] = 1

    def borrow(self, slot: int) -> None:
        self.borrowed.append(slot)

    def refine(self, slot: int) -> None:
        self.acquired[slot] = 0
        self.refined.append(slot)

    def check(self, slots: int, params: int) -> None:
        if len(self.acquired) != slots or len(self.dynamic) != slots:
            raise ValueError("ownership: slot count mismatch")
        for flag in self.acquired:
            if flag != 0 and flag != 1:
                raise ValueError("ownership: invalid acquisition flag")
        for flag in self.dynamic:
            if flag != 0 and flag != 1:
                raise ValueError("ownership: invalid dynamic flag")
        for s in self.borrowed:
            if s < 0 or s >= slots:
                raise ValueError("ownership: invalid borrowed slot")
        for s in self.refined:
            if s < 0 or s >= slots or self.acquired[s] != 0:
                raise ValueError("ownership: inconsistent refined slot")
        for p in self.written_params:
            if p < 0 or p >= params:
                raise ValueError("ownership: invalid parameter index")


class IrFn:
    def __init__(self, idx: int, label: str, ret: str) -> None:
        self.match_bound: list[str] = []
        self.idx: int = idx
        self.label: str = label
        self.ret: str = ret
        self.params: list[int] = []      # 形参槽号（按位置顺序）
        self.param_ty: list[str] = []
        self.slot_ty: list[str] = []
        self.ownership: SlotOwnership = SlotOwnership()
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
        # M4：每 vreg 非负打标（stage0 IRFunction::vreg_nonneg 的 lower 期口径；
        # fn_def 按 nonneg_of 规则逐条填，fn_alloc 补 0）。div-const 判据经进程内
        # 池交给 asm（lower_base_a 的 NN 池；IR 文本不变）。
        self.vnn: list[int] = []
        self.suspend_slots: list[list[int]] = []
        self.suspend_lands: list[list[int]] = []
        self.loops_end: list[int] = []
        self.loops_cont: list[int] = []
        # cover2：每个循环进入点的 cleanup 栈深度（break/continue 穿出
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
        # Snapshots share completed entries, never the mutable stack itself.
        self.cleanups: list[CleanupEntry] = []
        self.close_snapshots: list[list[CleanupEntry]] = []
        self.replaying_close: bool = False
        # 当前是否在零开销 try 保护区内：决定 raise 走 pa_eh_raise*（_Unwind 版）。
        self.zc_depth: int = 0
        # 词法上包住当前 try 的 finally 层数（stage0 collect_zero_cost_tries
        # 的 under_finally 集合口径：pf = 自带 finally 或本计数 > 0）。
        self.under_fin: int = 0
        # legacy setjmp：函数里出现过 HandlerPush（老 try 路径/with）。
        # stage0 backend 在 -O0 只把它用于 regalloc 的 handler-hazard 判据
        # （保护区内写过的槽不提升到 callee-saved 寄存器）；IR dump 不含该
        # 标志，canonical 路径由 lower 在进程内交给 asm。
        self.has_handlers: int = 0
        # T-COV-2：嵌套函数（闭包子集）。
        #   self_name/self_idx/self_fty：本函数若是嵌套 def，其源码名/全局函数下标/
        #     func(...) 类型文本；函数体内对自身的引用发 func.addr（stage0
        #     st_->self_def 口径，不走槽/全局）。
        #   is_method：由 compile_method 建的方法体（嵌套 def 在方法里本实现
        #     fail-closed，错误信息用）。
        self.value_defs: dict[str, int] = {}
        self.value_choices: dict[str, list[int]] = {}
        self.import_choices: dict[str, list[int]] = {}
        self.call_choices: dict[int, list[int]] = {}
        self.self_name: str = ""
        self.self_idx: int = -1
        self.self_fty: str = ""
        self.is_method: int = 0
        # 多继承 adjustor thunk（本函数 = 把 self 挪 8*delta 后直调目标）。
        self.mi_thunk: int = 0
        self.mi_thunk_target: int = -1
        # T-COV-2 闭包：
        #   pnames：形参名（cell 初值 / 形参判定用）。
        # 局部 cell 和外层捕获均按字典序登记，类型与名字随记录传递。
        #   env_slot：嵌套函数隐藏的闭包环境槽（unknown，最后分配；入口 %r10 写入）。
        self.pnames: list[str] = []
        # qdebt：*args 形参槽号（load.slot 的 vreg 类型文本用 tuple[T, ...]）。
        self.vararg_slots: list[int] = []
        self.cells: list[ClosureEntry] = []
        self.captures: list[ClosureEntry] = []
        self.checked_cells: list[str] = []
        self.env_slot: int = -1
        # 嵌套 def 的捕获分析结果：按语句遍历顺序与 emit_nested_bind 一一对应
        # （Node 对象比较在 pa 子集里是类实例比较，不可用 → 用顺序游标）。
        self.child_caps: list[ChildCaps] = []
        self.child_cap_cur: int = 0
        # T-COV async：协程 resume 状态机字段。
        self.is_coro: int = 0
        # cov-gen2：可挂起帧种类（0=普通函数；1=生成器 resume；2=协程/
        # 异步生成器 resume）。is_coro 对两者都为 1（stage0 is_generator 口径），
        # 需要区分的子集判定（如「协程 for over sequence 未建模」）用本字段。
        self.gen_kind: int = 0
        # 生成器元素域（generator[Y] 的 Y）；yield 值进入动态域时按它编码。
        self.gen_yield_ty: str = ""
        self.gen_mark_slot: int = -1
        self.gen_exc_cur: int = -1
        self.gen_exc_top: int = -1
        self.gen_exc_tok: int = -1
        self.gen_async_result: str = ""
        self.gen_states: list[int] = []
        self.gen_cont: list[int] = []
        self.gen_state_next: int = 0
        # yield from 委托状态（stage0 FuncCtx::GenState 的 delegate_* 字段）。
        # 委托挂起点被 throw() 命中时要把帧里的异常取走交给子生成器（见
        # gen_dispatch_throw 的 delegate 分支），close 时要先关掉子生成器
        # （清理由内到外）。按下标与 gen_states 对齐（-1 = 非委托挂起点）。
        self.delegates: list[YieldDelegate] = []

def has_child_def(f: IrFn, name: str) -> bool:
    i: int = 0
    while i < len(f.child_caps):
        if f.child_caps[i].name == name:
            return True
        i += 1
    return False

def next_child_caps(f: IrFn) -> ChildCaps:
    ck: int = f.child_cap_cur
    f.child_cap_cur = ck + 1
    if ck >= 0 and ck < len(f.child_caps):
        return f.child_caps[ck]
    return ChildCaps("", [])

class ReleaseSites:
    def __init__(self) -> None:
        self.blocks: list[int] = []
        self.functions: list[int] = []
        self.owned: list[str] = []
        self.pending_blocks: list[int] = []
        self.pending_owned: list[str] = []


class IrMod:
    def __init__(self, srcpath: str, identity: ModuleIdentity) -> None:
        self.identity: ModuleIdentity = identity
        self.dynamic_sites: int = 0
        self.options: LowerOptions = LowerOptions()
        self.releases: ReleaseSites = ReleaseSites()
        self.imports: PyImportContext = PyImportContext(srcpath, identity.runtime_name)
        self.scanning_parent: int = 0
        self.semantic: SemanticModel = self.imports.semantic
        self.fn_defaults: dict[str, int] = {}
        self.rebound: set[str] = set()
        self.decor_types: dict[str, str] = {}
        self.wrappers: list[FtWrapper] = []
        self.import_choices: dict[str, list[int]] = {}
        self.policy: EmissionPolicy = EmissionPolicy(False)
        self.facts: LoweringFacts = LoweringFacts()
        self.mixed_globals: list[str] = []
        self.annotated_globals: set[str] = set()
        # 每次降级独享容器字面量及其使用证据，不在模块之间传递。
        self.empty_literals: set[str] = set()
        self.conflicting_lists: set[str] = set()
        self.loop_holes: set[str] = set()
        self.globals_n: list[str] = []
        self.globals_t: list[str] = []
        self.strings: list[str] = []
        # 字符串常量池按 str/bytes 分域去重（stage0 intern_lit 的 is_bytes
        # 标志）：同内容的 b"hello" 与 "hello" 是**两个**池项，IR 逐字节要求。
        # 0 = str，1 = bytes。
        self.str_bytes: list[int] = []
        # G10：big 字面量池（十进制串，含符号；按首次使用去重）。
        # 常量池跟随模块交接，文本 IR 只保存索引。
        self.bigs: list[str] = []
        self.funcs: list[IrFn] = []
        self.srcpath: str = srcpath
        self.cur_line: int = 0
        self.fn_names: list[str] = self.semantic.names
        self.default_owners: dict[int, str] = {}
        self.default_offsets: dict[int, int] = {}
        self.decor_targets: dict[int, int] = {}
        self.body_roots: list[int] = []
        self.body_plans: dict[int, BodyPlan] = {}
        self.fn_expected: list[int] = []  # 顶层函数名 -> 预期函数下标（类插入方法后仍确定）
        # T-COV covinf：缺注解推断用的函数 AST 节点表（与 fn_names 同序）。
        self.fn_nodes: list[Node] = []
        # 推断阶段需要模块语句列表（调用点证据扫描的根作用域）。
        self.mod_body: list[Node] = []
        # 每个函数 def 的行号（与 fn_names 同序）：嵌套 def 的定位键（(名字, 行)
        # 唯一，避免同作用域重名/推断顺序早于编译顺序时的下标错配）。
        self.fn_info: list[FunctionInfo] = self.semantic.signatures
        # 表达式行号口径（stage0 lower_expr 的 cur_line_ = e.line）：单行语句里
        # 外层表达式节点行号恒为语句行；f-string 内嵌表达式在子解析器里从 1 起。
        self.expr_line: int = 0
        # G17/G11：空容器字面量的「期望类型」（stage0 从 typecheck 的
        # expected 上下文拿）；AnnAssign 在求值 RHS 前置入 annotation 类型。
        self.expect: str = ""
        # T-COV-2：precompute 的函数下标游标（precompute_stmts 递归用）。
        self.fn_scan_count: int = 1
        self.vt_wrappers: list[IrFn] = []
        # T-COV async：与 fn_names 同下标的 async 标记（1=协程；双函数槽）。
        self.fn_async: list[int] = []
        self.fn_gen: list[int] = []  # T-COV B08：生成器标记（1=生成器；双函数槽）
        self.gen_count: int = 0  # 生成器表下标（gen.new gN 的 N）
        self.gen_meta: list[str] = []  # 生成器元数据行（asm 侧通道）
        # cov-class：类体求值命名空间（stage0 st_->class_body_vals /
        # class_body_attrs）。一次只求值一个类体（类内定义类未建模）。
        self.cb_names: list[str] = []
        self.cb_vals: list[int] = []
        self.cb_tys: list[str] = []
        self.cb_attr_names: list[str] = []
        self.cb_attr_gis: list[int] = []
        self.cb_attr_tys: list[str] = []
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
    m.semantic.variables = BindingIndex(0)

def gfind(m: IrMod, name: str) -> int:
    return m.semantic.variables.lookup(m.globals_n, name)

def gadd(m: IrMod, name: str, ty: str) -> int:
    gi: int = gfind(m, name)
    if gi >= 0:
        return gi
    m.globals_n.append(name)
    m.globals_t.append(ty)
    m.semantic.variables.extend(m.globals_n)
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

def intern_big(m: IrMod, dec: str) -> int:
    i: int = 0
    while i < len(m.bigs):
        if m.bigs[i] == dec:
            return i
        i += 1
    m.bigs.append(dec)
    return len(m.bigs) - 1

def list_alias_conflict(src: str, dst: str) -> bool:
    # 静态具体元素类型写入可变动态槽后，静态视图会读错；逐层剥去共同的
    # list 外壳，不把外层复制当成深拷贝。list[float] 有 elem_kind=4 动态写入守卫。
    if src == dst or not src.startswith("list[") or not dst.startswith("list["):
        return False
    while src.startswith("list[") and dst.startswith("list["):
        src = src[5:len(src) - 1]
        dst = dst[5:len(dst) - 1]
    if dst != "unknown":
        return False
    if src == "" or src == "unknown" or src == "object" or src == IR_FLOAT:
        return False
    return True

def dict_elem_share_conflict(src: str, dst: str) -> bool:
    if src == dst:
        return False
    if src.startswith("list[") and dst.startswith("list["):
        return list_alias_conflict(src, dst)
    if src.startswith("dict[") and dst.startswith("dict["):
        return dict_alias_conflict(src, dst)
    if dst != "unknown":
        return False
    if src == "" or src == "unknown" or src == "object" or src == IR_FLOAT:
        return False
    return True

def dict_alias_conflict(src: str, dst: str) -> bool:
    if src == dst or not src.startswith("dict[") or not dst.startswith("dict["):
        return False
    sp: list[str] = ty_split_top(src[5:len(src) - 1])
    dp: list[str] = ty_split_top(dst[5:len(dst) - 1])
    if len(sp) < 2 or len(dp) < 2:
        return False
    return dict_elem_share_conflict(sp[0], dp[0]) or dict_elem_share_conflict(sp[1], dp[1])

def list_int_alias_conflict(src: str, dst: str) -> bool:
    # 旧的逐层 int→unknown 检查：用于没有值节点、无法区分字面量/别名的通用绑定路径。
    if src == dst or not dst.startswith("list["):
        return False
    while src.startswith("list[") and dst.startswith("list["):
        src = src[5:len(src) - 1]
        dst = dst[5:len(dst) - 1]
    return src == IR_INT and dst == "unknown"

def check_dynamic_list_alias(src: str, dst: str) -> None:
    if list_alias_conflict(src, dst) or dict_alias_conflict(src, dst):
        unsup("int list cannot share storage with a mutable dynamic list")

def tt_type_code(nm: str) -> int:
    # isinstance 目标的运行期类型码（pa_any_type_is 第三实参）。
    # 下标序 = 类型码值序；未建模名字 -1。
    codes: list[str] = ["bool", "int", "float", "str", "bytes",
                        "list", "dict", "tuple", "set"]
    for i, item in enumerate(codes):
        if item == nm:
            return i + 1
    return -1

def gen_dict_unpack(m: IrMod, f: IrFn, env: Env, d: int, ty: str, uvn: Node) -> None:
    src_ty: str = expr_type(m, env, uvn)
    sk: str = m.semantic.types.dict_key(src_ty)
    sv: str = m.semantic.types.dict_value(src_ty)
    kt: str = m.semantic.types.dict_key(ty)
    vt: str = m.semantic.types.dict_value(ty)
    if sv in ("unknown", "object", "") and vt not in ("unknown", "object", "") and \
            sk in (kt, "unknown", "object", ""):
        if not m.policy.canonical_serialization and (dyn_target_needs_desc(m, kt) or dyn_target_needs_desc(m, vt)):
            nd: str = dyn_desc_of(m, ty)
            if nd != "" and nd != "?":
                uv0: int = gen_expr(m, f, env, uvn)
                e_call_rt_void(m, f, "pa_dyn_check_nested",
                               [uv0, e_const_str(m, f, intern_str(m, nd))])
                e_call_rt_void(m, f, "pa_dict_update", [d, uv0])
                return
        kk: list[int] = dyn_elem_check_code(m, "unknown", kt)
        vk: list[int] = dyn_elem_check_code(m, "unknown", vt)
        if kk[0] != 0 or vk[0] != 0:
            uv: int = gen_expr(m, f, env, uvn)
            e_call_rt_void(m, f, "pa_dyn_check_dict",
                           [uv, e_const_int(m, f, kk[0]), e_const_int(m, f, kk[1]),
                            e_const_int(m, f, vk[0]), e_const_int(m, f, vk[1])])
            e_call_rt_void(m, f, "pa_dict_update", [d, uv])
            return
    update: str = dict_source_op(m, env, ty, uvn, "dict unpack")
    uv2: int = gen_expr(m, f, env, uvn)
    e_call_rt_void(m, f, update, [d, uv2])

def dyn_elem_check_code(m: IrMod, src_elem: str, dst_elem: str) -> list[int]:
    if src_elem != "unknown" and src_elem != "object" and src_elem != "":
        return [0, 0]
    if dst_elem == "" or dst_elem == "unknown" or dst_elem == "object":
        return [0, 0]
    if ty_opt_inner(dst_elem) != "":
        return [0, 0]
    if dst_elem == IR_INT:
        return [5, tt_type_code(IR_INT)]
    if dst_elem == IR_STR or dst_elem == "bytes":
        c: int = tt_type_code(dst_elem)
        if c > 0:
            return [6, c]
        return [0, 0]
    if m.policy.canonical_serialization and (dst_elem == IR_FLOAT or dst_elem == IR_BOOL or dst_elem == "big"):
        return [7, 0]
    if dst_elem == IR_FLOAT:
        return [7, 3]
    if dst_elem == IR_BOOL:
        return [7, 1]
    if dst_elem == "big":
        return [7, 6]
    if ty_is_cls(m.imports, dst_elem):
        ci: int = cls_find(m.imports, dst_elem)
        if ci >= 0:
            return [2, m.imports.registry.items[ci].cid]
    return [0, 0]


def check_int_list_words(m: IrMod, f: IrFn, v: int, src: str, dst: str) -> None:
    # 动态容器绑定到静态元素容器前的运行期守卫：list 用 kind5/6/2/4，
    # dict 用 pa_dyn_check_dict 逐 key/value 校验；嵌套/类走描述串递归检查。
    if not m.policy.dynamic_values or src == IR_NONE:
        return
    if dst.startswith("dict[") and len(dst) > 6:
        dp: list[str] = ty_split_top(dst[5:len(dst) - 1])
        if not m.policy.canonical_serialization and len(dp) >= 2 and src != dst and \
                (dyn_target_needs_desc(m, dp[0]) or dyn_target_needs_desc(m, dp[1])):
            if dyn_emit_nested_check(m, f, v, dst):
                return
        if not src.startswith("dict["):
            return
        sp: list[str] = ty_split_top(src[5:len(src) - 1])
        if len(sp) < 2 or len(dp) < 2:
            return
        kk: list[int] = dyn_elem_check_code(m, sp[0], dp[0])
        vk: list[int] = dyn_elem_check_code(m, sp[1], dp[1])
        if kk[0] != 0 or vk[0] != 0:
            e_call_rt_void(m, f, "pa_dyn_check_dict",
                           [v, e_const_int(m, f, kk[0]), e_const_int(m, f, kk[1]),
                            e_const_int(m, f, vk[0]), e_const_int(m, f, vk[1])])
        return
    if not dst.startswith("list[") or len(dst) <= 6:
        return
    et: str = dst[5:len(dst) - 1]
    if not m.policy.canonical_serialization and src != dst and dyn_target_needs_desc(m, et):
        if dyn_emit_nested_check(m, f, v, dst):
            return
    if src != "list[unknown]":
        return
    if et == "" or et == "unknown" or et == "object":
        return
    if et == IR_INT:
        code: int = tt_type_code(IR_INT)
        e_call_rt_void(m, f, "pa_dyn_check", [v, e_const_int(m, f, 5), e_const_int(m, f, code)])
        return
    if et == IR_STR or et == "bytes":
        return
    dyn_assign_check(m, f, v, "unknown", dst)
