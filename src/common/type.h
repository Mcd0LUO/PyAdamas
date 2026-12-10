// common/type.h —— 类型内核：TyKind/Type/TypePtr、纯判定、工厂与 per-kind traits
//
// 只放纯数据与纯函数（不依赖 AST / TypeChecker / IR）。所有需要 ClassInfo、
// FuncInfo、StructInfo 完整定义的东西留在 typecheck/types.h。
#pragma once

#include <cstdint>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace pyadamas {

// C 互操作边界上的参数/返回种类。Type::celem 与 cimport 共用，故定义在这里
// （唯一一份，cimport/cimport.h 只 include 本头）。
enum class CKind : uint8_t {
    None,
    Int,      // long (i64)
    Int32,    // int
    UInt32,   // unsigned
    Float,    // double
    Float32,  // C float（单精度）：PyAdamas 侧仍是 double，边界做 cvt 转换
    Bool,     // _Bool
    Str,      // char*（非空）
    Ptr,      // void* / T*
    OptStr,   // 可空 char*
    // 带字段的 .cpya struct 按值传递；结构体名记在 ptr_struct/ret_struct。
    Struct,
    // C 回调参数（函数指针）：调用点传入 PyAdamas 函数，由生成的跳板适配。
    Callback,
    // 以下只由 lower 在调用点根据实参类型选择，.cpya 不能声明：
    BufF64,    // list[float] -> double*
    BufI64,    // list[int] -> long*
    BufBytes,  // bytes -> uint8_t*
    BufBuffer, // 0.536：pa_buffer 的连续 data 指针（data 在对象 +8）
    // P1 收尾：窄/无符号 C 类型，PyAdamas 侧映射到定宽 TyKind。追加在末尾，
    // 既有枚举值不变。
    Int8,
    Int16,
    UInt8,
    UInt16,
    UInt64,
};

enum class TyKind : uint8_t {
    Unknown,  // 推断失败 / 放弃检查
    None,     // None
    Bool,
    Int,  // 默认整数 = i64 机器字；定宽标注用下面的 I8..U64
    // ── 定宽整数（P1，docs/numeric-types-design.md §1）──
    // 机器表示统一 8 字节 i64 槽：有符号在槽内**符号扩展**，无符号**零扩展**。
    // 运算按宽度截断回绕（C 式），不是 CPython 无限精度；要无限精度用 big（P3）。
    // I64 不单列：Int 就是 i64（i64/long 标注解析成 Int）。
    I8,   // i8 / char（char = i8 别名，C 式字节）
    I16,  // i16 / short
    I32,  // i32
    U8,   // u8 / uchar
    U16,  // u16
    U32,  // u32
    U64,  // u64（无符号 64 位：存储与 Int 同为 i64 槽，语义无符号）
    Float,
    Complex,
    Str,
    Bytes,  // b"..."：运行时和 str 同一套表示，类型上区分
    List,
    Range,   // range 对象：惰性序列，sub[0] 是元素类型（int）
    Buffer,  // 0.536：RC 管理的连续内存（runtime pa_buffer）；sub[0] 是元素类型
    Set,
    Dict,
    Tuple,
    Optional,   // sub[0] 是内层类型；None 是合法值
    Func,
    BoundMethod,  // 尚未调用的方法，sub[0] 是接收者
    Class,        // 类实例，cls 指向编译期确定的布局
    Generator,    // sub[0] 是 yield 产生的元素类型
    Coroutine,    // sub[0] 是 await / asyncio.run 得到的结果类型
    Task,         // asyncio.create_task 返回的已调度协程；sub[0] 是结果类型
    AsyncGenerator, // async def + yield；sub[0] 是产出类型
    Future,       // asyncio.Future；sub[0] 是结果类型
    AsyncEvent,   // asyncio.Event
    AsyncLock,    // asyncio.Lock
    AsyncQueue,   // asyncio.Queue；sub[0] 是元素类型
    TypeObj,      // type(x) 的类型对象；sub[0] 是被表示的类型
    ClassObj,     // 类名当值：运行期类对象；sub[0] 是 mk_class(cls)
    AsyncTimeout, // asyncio.timeout
    AsyncTaskGroup, // asyncio.TaskGroup
    AsyncSemaphore, // asyncio.Semaphore
    Exception,    // 异常值（type name 放在 Type::name）；args 是 message 列表
    File,         // open() 返回的文件对象
    Random,       // random.Random() 返回的随机数生成器
    CompletedProcess,  // subprocess.run() 返回的结果对象
    StatResult,        // os.stat()/lstat() 的结果对象（10 个整数属性）
    StructTime,        // time.localtime()/gmtime()/strptime() 的结果（9 个 tm_* 属性）
    UnameInfo,         // os.uname() 的结果（5 个字符串属性）
    FloatInfo,         // sys.float_info（11 个属性，float/int 混合；属性走原生 getter）
    SysFlags,          // sys.flags（14 个 int 属性；值为 pyadamas 的实际值，全 0）
    Popen,        // subprocess.Popen() 返回的进程句柄
    Regex,        // re.compile() 返回的 Pattern
    Match,        // re.search()/match() 返回的 Match
    DateTime,     // datetime.date / datetime.datetime
    TimeDelta,    // datetime.timedelta
    Path,         // pathlib.Path
    Deque,        // collections.deque
    Struct,       // 值类型 struct 的实例，st 指向编译期布局
    StructPtr,    // addr(struct) 得到的指针；机器表示与 Struct 相同
    DYLIB,         // dylib.load() 的动态库句柄；机器表示是 dlopen 返回的整数地址
    VThread,      // go f(args) 返回的虚拟线程 handle（vthread 先验）
    Chan,         // make_chan(T, cap) 通道；sub[0] 是元素类型
    // ── P3（docs/numeric-types-design.md §1/§4）──追加在尾部，既有编号不动。
    Big,          // big：任意精度整数，BigInt 堆对象（rt_big.c），BIG tag=12
    Template,     // 0.567：PEP 750 t"..." 的结果；Interpolation 也用这个 kind
};

struct Type;
using TypePtr = std::shared_ptr<Type>;
struct FuncInfo;
using FuncInfoPtr = std::shared_ptr<FuncInfo>;
struct ClassInfo;
using ClassInfoPtr = std::shared_ptr<ClassInfo>;
struct StructInfo;

struct Type {
    TyKind kind = TyKind::Unknown;
    // List/Set: [elem]   Dict: [key, val]   Tuple: elems
    // BoundMethod: [recv]   Optional: [inner]
    std::vector<TypePtr> sub;
    FuncInfoPtr fn;    // kind == Func
    // kind == Class。裸指针：ClassInfo 由 TypeChecker 拥有，而 ClassInfo
    // 的字段类型又指回 Type —— 两边都用 shared_ptr 会成环，永远不会释放。
    ClassInfo* cls = nullptr;
    // kind == Struct / StructPtr。所有权在 TypeChecker::all_structs_。
    StructInfo* st = nullptr;
    std::string name;  // BoundMethod 的方法名
    // 元素类型是否由标注固定。字面量推出来的容器是「开放」的：
    // d = {}; d['k'] = 1; d['k2'] = 's' 在 Python 里合法，
    // 只有 x: dict[str, int] 才应该拒绝 's'。
    bool locked = false;
    // Tuple 专用：长度不定（tuple(x)、切片、*args）。元素类型只有 sub[0]。
    bool variadic = false;
    // kind == Optional 且内层是 int 的 C 指针（ptr[T]）：T 的机器种类。
    // 用于 p[i] 解引用；None 表示不透明指针（ptr / void*）。
    CKind celem = CKind::None;
    // .cpya 定长数组字段的「地址视图」：非空表示这个地址还要再走
    // cdims.size() 层下标（每步 elem_size * prod(cdims[1:]) 字节）。
    std::vector<int64_t> cdims;
};

// IR vreg / 块编号：common/block_bitset.h 与 IR 共用同一编号类型，定义在内核里
// 以免 common 反向依赖 ir。
using VReg = uint32_t;
inline constexpr VReg kNoReg = 0xFFFFFFFFu;

// ── per-kind traits ────────────────────────────────────────────────
//
// TyKind 的「全表」：新增一个 kind 只需改 enum 一行 + 本表一行（再按需补
// 运行期/测试），其余层不再各写一份 switch。索引 == static_cast<size_t>(kind)，
// 追加新 kind 时**在表尾加一行**。

// unknown 值平行 tag 的编码（与 runtime/rt_any.c 的 PA_TAG_* 逐字对应）。
enum PaTag : int64_t {
    kTagUnk = 0, kTagInt = 1, kTagFraw = 2,
    kTagFbox = 3, kTagStr = 4, kTagHeap = 5,
    kTagNone = 6, kTagBool = 7,
    kTagTuple = 8, kTagSet = 9, kTagBytes = 10, kTagClass = 11,
    kTagBig = 12,  // 预留：P3 big BigInt 落地时用（堆）
};

struct TyKindTraits {
    bool heap;                  // RC 堆对象（ir_is_heap 主表；Optional 递归判子类）
    bool numeric;               // is_num（数值域）
    uint8_t int_width;          // 0 = 非整数；8/16/32/64
    bool int_signed;
    int64_t runtime_tag;        // unknown 平行 tag：P3 默认口径（type_tags 关）
    int64_t runtime_tag_typed;  // type_tags 打开时的 tag；未受门控者与上一项相同
    bool tag_gated;             // true：只有 type_tags 打开时才用 runtime_tag_typed
    uint8_t wire_tag;           // .pya 接口 tag；0xFF = 不导出（按 unknown 落 0）
                                // 带 payload 的 kind 记录基础 tag（变体见 ir/module.cpp）
    const char* display;        // type_name 的基础显示名
};

inline constexpr size_t kTyKindCount = static_cast<size_t>(TyKind::Template) + 1;

inline constexpr TyKindTraits ty_kind_traits[kTyKindCount] = {
    /* Unknown          */ {false, false, 0, true, kTagUnk, kTagUnk, false, 0, "unknown"},
    /* None             */ {false, false, 0, true, kTagInt, kTagNone, true, 1, "None"},
    /* Bool             */ {false, true, 0, true, kTagInt, kTagBool, true, 2, "bool"},
    /* Int              */ {false, true, 64, true, kTagInt, kTagInt, false, 3, "int"},
    /* I8               */ {false, true, 8, true, kTagUnk, kTagUnk, false, 17, "i8"},
    /* I16              */ {false, true, 16, true, kTagUnk, kTagUnk, false, 18, "i16"},
    /* I32              */ {false, true, 32, true, kTagUnk, kTagUnk, false, 19, "i32"},
    /* U8               */ {false, true, 8, false, kTagUnk, kTagUnk, false, 20, "u8"},
    /* U16              */ {false, true, 16, false, kTagUnk, kTagUnk, false, 21, "u16"},
    /* U32              */ {false, true, 32, false, kTagUnk, kTagUnk, false, 22, "u32"},
    /* U64              */ {false, true, 64, false, kTagUnk, kTagUnk, false, 23, "u64"},
    /* Float            */ {false, true, 0, true, kTagFraw, kTagFraw, false, 4, "float"},
    /* Complex          */ {true, false, 0, true, kTagHeap, kTagHeap, false, 0xFF, "complex"},
    /* Str              */ {true, false, 0, true, kTagStr, kTagStr, false, 5, "str"},
    /* Bytes            */ {true, false, 0, true, kTagHeap, kTagBytes, true, 12, "bytes"},
    /* List             */ {true, false, 0, true, kTagHeap, kTagHeap, false, 6, "list"},
    /* Range            */ {true, false, 0, true, kTagHeap, kTagHeap, false, 45, "range"},
    /* Buffer           */ {true, false, 0, true, kTagHeap, kTagHeap, false, 37, "buffer"},
    /* Set              */ {true, false, 0, true, kTagHeap, kTagSet, true, 7, "set"},
    /* Dict             */ {true, false, 0, true, kTagHeap, kTagHeap, false, 8, "dict"},
    /* Tuple            */ {true, false, 0, true, kTagHeap, kTagTuple, true, 9, "tuple"},
    /* Optional         */ {false, false, 0, true, kTagUnk, kTagUnk, false, 10, "?"},
    /* Func             */ {true, false, 0, true, kTagHeap, kTagHeap, false, 11, "func"},
    /* BoundMethod      */ {false, false, 0, true, kTagUnk, kTagUnk, false, 0xFF, "method"},
    /* Class            */ {true, false, 0, true, kTagHeap, kTagHeap, false, 13, "class"},
    /* Generator        */ {true, false, 0, true, kTagHeap, kTagHeap, false, 14, "generator"},
    /* Coroutine        */ {true, false, 0, true, kTagHeap, kTagHeap, false, 15, "coroutine"},
    /* Task             */ {true, false, 0, true, kTagHeap, kTagHeap, false, 0xFF, "task"},
    /* AsyncGenerator   */ {true, false, 0, true, kTagHeap, kTagHeap, false, 16, "asyncgen"},
    /* Future           */ {true, false, 0, true, kTagHeap, kTagHeap, false, 0xFF, "future"},
    /* AsyncEvent       */ {true, false, 0, true, kTagHeap, kTagHeap, false, 0xFF, "asyncio.Event"},
    /* AsyncLock        */ {true, false, 0, true, kTagHeap, kTagHeap, false, 0xFF, "asyncio.Lock"},
    /* AsyncQueue       */ {true, false, 0, true, kTagHeap, kTagHeap, false, 0xFF, "asyncio.Queue"},
    /* TypeObj          */ {true, false, 0, true, kTagHeap, kTagClass, true, 0xFF, "type"},
    /* ClassObj         */ {true, false, 0, true, kTagHeap, kTagClass, true, 26, "type"},
    /* AsyncTimeout     */ {true, false, 0, true, kTagHeap, kTagHeap, false, 0xFF, "asyncio.Timeout"},
    /* AsyncTaskGroup   */ {true, false, 0, true, kTagHeap, kTagHeap, false, 0xFF, "asyncio.TaskGroup"},
    /* AsyncSemaphore   */ {true, false, 0, true, kTagHeap, kTagHeap, false, 0xFF, "asyncio.Semaphore"},
    /* Exception        */ {true, false, 0, true, kTagHeap, kTagHeap, false, 0xFF, "Exception"},
    /* File             */ {true, false, 0, true, kTagHeap, kTagHeap, false, 0xFF, "file"},
    /* Random           */ {true, false, 0, true, kTagHeap, kTagHeap, false, 44, "random.Random"},
    /* CompletedProcess */ {true, false, 0, true, kTagHeap, kTagHeap, false, 43, "subprocess.CompletedProcess"},
    /* StatResult       */ {true, false, 0, true, kTagHeap, kTagHeap, false, 42, "os.stat_result"},
    /* StructTime       */ {true, false, 0, true, kTagHeap, kTagHeap, false, 38, "time.struct_time"},
    /* UnameInfo        */ {true, false, 0, true, kTagHeap, kTagHeap, false, 39, "posix.uname_result"},
    /* FloatInfo        */ {true, false, 0, true, kTagHeap, kTagHeap, false, 40, "sys.float_info"},
    /* SysFlags         */ {true, false, 0, true, kTagHeap, kTagHeap, false, 41, "sys.flags"},
    /* Popen            */ {true, false, 0, true, kTagHeap, kTagHeap, false, 36, "subprocess.Popen"},
    /* Regex            */ {true, false, 0, true, kTagHeap, kTagHeap, false, 34, "re.Pattern"},
    /* Match            */ {true, false, 0, true, kTagHeap, kTagHeap, false, 35, "re.Match"},
    /* DateTime         */ {true, false, 0, true, kTagHeap, kTagHeap, false, 31, "datetime"},
    /* TimeDelta        */ {true, false, 0, true, kTagHeap, kTagHeap, false, 32, "timedelta"},
    /* Path             */ {true, false, 0, true, kTagHeap, kTagHeap, false, 33, "pathlib.Path"},
    /* Deque            */ {true, false, 0, true, kTagHeap, kTagHeap, false, 30, "collections.deque"},
    /* Struct           */ {true, false, 0, true, kTagHeap, kTagHeap, false, 27, "struct"},
    // StructPtr 不是 RC 对象（旧 ir_is_heap 也不含它）：addr(struct) 得到的裸指针
    // 可能指向 C 内存；标 heap=true 会让 RC dec 落到非堆指针上（104_cstruct 崩）。
    /* StructPtr        */ {false, false, 0, true, kTagUnk, kTagUnk, false, 28, "ptr"},
    /* DYLIB            */ {false, false, 0, true, kTagUnk, kTagUnk, false, 0xFF, "dylib"},
    /* VThread          */ {true, false, 0, true, kTagHeap, kTagHeap, false, 0xFF, "vthread"},
    /* Chan             */ {true, false, 0, true, kTagHeap, kTagHeap, false, 0xFF, "chan"},
    /* Big              */ {true, true, 0, true, kTagBig, kTagBig, false, 24, "big"},
    /* Template         */ {false, false, 0, true, kTagUnk, kTagUnk, false, 47, "Template"},
};
static_assert(sizeof(ty_kind_traits) / sizeof(ty_kind_traits[0]) == kTyKindCount,
              "ty_kind_traits 必须与 TyKind 枚举顺序/数量一一对应（新 kind 追加到表尾）");

inline constexpr const TyKindTraits& traits_of(TyKind k) {
    return ty_kind_traits[static_cast<size_t>(k)];
}

// unknown 平行 tag（PYADAMAS_TYPE_TAGS 关闭时用 runtime_tag，打开时门控 kind
// 用 runtime_tag_typed）。与旧 switch 逐 kind 等价。
inline int64_t runtime_tag_of(TyKind k, bool type_tags) {
    const TyKindTraits& tr = traits_of(k);
    if (!tr.tag_gated) return tr.runtime_tag;
    return type_tags ? tr.runtime_tag_typed : tr.runtime_tag;
}

// ── 定宽整数分类（typecheck/promote.h 下沉）────────────────────────
struct IntInfo {
    int width = 64;
    bool is_signed = true;
};
inline bool is_fixed_int_kind(TyKind k) {
    const TyKindTraits& tr = traits_of(k);
    return tr.int_width != 0 && k != TyKind::Int;
}
// 整数种类：默认 Int(i64) + 全部定宽。Bool 不算（单独判）。
inline bool is_int_kind(TyKind k) { return traits_of(k).int_width != 0; }
inline std::optional<IntInfo> int_info_of(TyKind k) {
    const TyKindTraits& tr = traits_of(k);
    if (tr.int_width == 0) return std::nullopt;
    return IntInfo{tr.int_width, tr.int_signed};
}
inline std::optional<IntInfo> int_info_of(const TypePtr& t) {
    if (!t) return std::nullopt;
    return int_info_of(t->kind);
}
// 判定与显示（typecheck/query.h 下沉的纯函数部分）。
inline bool is_unknown(const TypePtr& t) { return !t || t->kind == TyKind::Unknown; }
inline bool is_num(const TypePtr& t) { return t && traits_of(t->kind).numeric; }

// 数值标量：None 与 0 的**同形冲突域**（0.952）。生成代码把 None 物化成 0，
// 所以 int 0 / bool false / +0.0 与 None 在机器字上无法区分。
// 这条判据有两个使用者，必须共用同一份定义、避免漂移：
//   * lower：静态类型落在这些类型上时 `x is None` 才允许折成常量；
//   * typecheck：调用点观测到「可能为 None」的未标注形参，不允许被单态
//     回填成这些类型（None 收不进数值槽，且折叠会静默错值）。
inline bool ty_num_none_ambiguous(const TypePtr& t) {
    if (!t) return false;
    switch (t->kind) {
        case TyKind::Bool:
        case TyKind::Int:
        case TyKind::I8:
        case TyKind::I16:
        case TyKind::I32:
        case TyKind::U8:
        case TyKind::U16:
        case TyKind::U32:
        case TyKind::U64:
        case TyKind::Float:
            return true;
        default:
            return false;
    }
}

// 引用计数管理的堆类型。unknown 故意不算：它的机器表示可能是整数，
// 按指针 dec 会直接段错误。宁可泄漏，不可误杀。
inline bool ir_is_heap(const TypePtr& t) {
    if (!t) return false;
    if (t->kind == TyKind::Optional) return !t->sub.empty() && ir_is_heap(t->sub[0]);
    return traits_of(t->kind).heap;
}

// 判断 needle 是否出现在 hay 的子树里。容器元素类型可能指向容器自身
// （d['k'] = d），直接写进 sub 会形成环，打印类型时无限递归。
inline bool type_contains(const TypePtr& hay, const TypePtr& needle, int depth = 0) {
    if (!hay || depth > 8) return false;
    if (hay == needle) return true;
    for (auto& s : hay->sub)
        if (type_contains(s, needle, depth + 1)) return true;
    return false;
}

inline void lock_type(const TypePtr& t) {
    if (!t) return;
    switch (t->kind) {
        case TyKind::List:
        case TyKind::Set:
        case TyKind::Dict:
        case TyKind::Tuple:
        case TyKind::Optional:
            break;
        default:
            return;  // 标量类型是共享单例，不要改
    }
    if (t->locked) return;
    t->locked = true;
    for (auto& s : t->sub) lock_type(s);
}

// ── 工厂 ──────────────────────────────────────────────────────────

inline TypePtr new_ty(TyKind k) {
    auto t = std::make_shared<Type>();
    t->kind = k;
    return t;
}

inline const TypePtr& t_unknown() {
    static TypePtr v = new_ty(TyKind::Unknown);
    return v;
}
inline const TypePtr& t_none() {
    static TypePtr v = new_ty(TyKind::None);
    return v;
}
inline const TypePtr& t_bool() {
    static TypePtr v = new_ty(TyKind::Bool);
    return v;
}
inline const TypePtr& t_int() {
    static TypePtr v = new_ty(TyKind::Int);
    return v;
}
// 定宽整数单例。标注解析、提升结果、cast 目标都用它们，
// 这样同一种宽度/符号在世界里只有一个 Type 节点（type_eq 走指针等值）。
inline const TypePtr& t_i8() {
    static TypePtr v = new_ty(TyKind::I8);
    return v;
}
inline const TypePtr& t_i16() {
    static TypePtr v = new_ty(TyKind::I16);
    return v;
}
inline const TypePtr& t_i32() {
    static TypePtr v = new_ty(TyKind::I32);
    return v;
}
inline const TypePtr& t_u8() {
    static TypePtr v = new_ty(TyKind::U8);
    return v;
}
inline const TypePtr& t_u16() {
    static TypePtr v = new_ty(TyKind::U16);
    return v;
}
inline const TypePtr& t_u32() {
    static TypePtr v = new_ty(TyKind::U32);
    return v;
}
inline const TypePtr& t_u64() {
    static TypePtr v = new_ty(TyKind::U64);
    return v;
}
// P3 big 单例（t_big 定义在后面，先前向声明）。
inline const TypePtr& t_big();
// 显式转换函数名（cast_i8 / cast_u8 / ...）→ 目标类型。不是 cast 名返回 nullptr。
inline TypePtr cast_target_of(std::string_view n) {
    if (n == "cast_i8") return t_i8();
    if (n == "cast_i16") return t_i16();
    if (n == "cast_i32") return t_i32();
    if (n == "cast_i64" || n == "cast_int") return t_int();
    if (n == "cast_u8") return t_u8();
    if (n == "cast_u16") return t_u16();
    if (n == "cast_u32") return t_u32();
    if (n == "cast_u64") return t_u64();
    // P3：cast_big（int/定宽/bool/float/str → big）。
    if (n == "cast_big") return t_big();
    return nullptr;
}

// 按 TyKind 取定宽单例；不是整数返回 nullptr。
inline TypePtr int_ty_of(TyKind k) {
    switch (k) {
        case TyKind::I8: return t_i8();
        case TyKind::I16: return t_i16();
        case TyKind::I32: return t_i32();
        case TyKind::Int: return t_int();
        case TyKind::U8: return t_u8();
        case TyKind::U16: return t_u16();
        case TyKind::U32: return t_u32();
        case TyKind::U64: return t_u64();
        default: return nullptr;
    }
}
inline const TypePtr& t_float() {
    static TypePtr v = new_ty(TyKind::Float);
    return v;
}
// P3：big 单例（与定宽单例同口径，type_eq 走指针等值）。
inline const TypePtr& t_big() {
    static TypePtr v = new_ty(TyKind::Big);
    return v;
}
inline const TypePtr& t_complex() {
    static TypePtr v = new_ty(TyKind::Complex);
    return v;
}
// 0.567：t-string 的 Template / Interpolation（同一 kind，属性名区分）。
inline TypePtr t_template() {
    static TypePtr v = new_ty(TyKind::Template);
    return v;
}
inline const TypePtr& t_str() {
    static TypePtr v = new_ty(TyKind::Str);
    return v;
}
inline const TypePtr& t_bytes() {
    static TypePtr v = new_ty(TyKind::Bytes);
    return v;
}
inline const TypePtr& t_file() {
    static TypePtr v = new_ty(TyKind::File);
    return v;
}
inline const TypePtr& t_random() {
    static TypePtr v = new_ty(TyKind::Random);
    return v;
}
inline const TypePtr& t_completed() {
    static TypePtr v = new_ty(TyKind::CompletedProcess);
    return v;
}
inline const TypePtr& t_float_info() {
    static TypePtr v = new_ty(TyKind::FloatInfo);
    return v;
}
inline const TypePtr& t_sys_flags() {
    static TypePtr v = new_ty(TyKind::SysFlags);
    return v;
}
inline const TypePtr& t_uname() {
    static TypePtr v = new_ty(TyKind::UnameInfo);
    return v;
}
inline const TypePtr& t_struct_time() {
    static TypePtr v = new_ty(TyKind::StructTime);
    return v;
}
inline const TypePtr& t_stat() {
    static TypePtr v = new_ty(TyKind::StatResult);
    return v;
}
inline const TypePtr& t_popen() {
    static TypePtr v = new_ty(TyKind::Popen);
    return v;
}
inline const TypePtr& t_regex() {
    static TypePtr v = new_ty(TyKind::Regex);
    return v;
}
inline const TypePtr& t_match() {
    static TypePtr v = new_ty(TyKind::Match);
    return v;
}
inline const TypePtr& t_dylib() {
    static TypePtr v = new_ty(TyKind::DYLIB);
    return v;
}

// 可变的类型洞：容器元素类型未知时用它占位，后续插入时原地填上
inline TypePtr fresh_hole() { return new_ty(TyKind::Unknown); }

// ── 联合类型（0.488 修 Bug A）────────────────────────────────────
// 表示法：TyKind::Unknown + 非空 sub（成员表）。刻意复用 Unknown：运行期
// 表示/降级/coercion 全部沿用 unknown 的 8 字节字，只有 assignable 与
// type_name 要认它。洞（fresh_hole）与联合的区别就是 sub 是否为空。
inline bool is_union_ty(const TypePtr& t) {
    return t && t->kind == TyKind::Unknown && !t->sub.empty() && t.get() != t_unknown().get();
}

inline TypePtr mk_list(TypePtr e) {
    auto t = new_ty(TyKind::List);
    t->sub.push_back(std::move(e));
    return t;
}
inline TypePtr mk_deque(TypePtr e) {
    auto t = new_ty(TyKind::Deque);
    t->sub.push_back(std::move(e));
    return t;
}
inline TypePtr mk_buffer(TypePtr e) {  // 0.536：连续内存（float64/int64/i32/f32）
    auto t = new_ty(TyKind::Buffer);
    t->sub.push_back(std::move(e));
    return t;
}
inline TypePtr mk_range(TypePtr e) {
    auto t = new_ty(TyKind::Range);
    t->sub.push_back(std::move(e));
    return t;
}
inline TypePtr mk_set(TypePtr e) {
    auto t = new_ty(TyKind::Set);
    t->sub.push_back(std::move(e));
    return t;
}
inline TypePtr mk_dict(TypePtr k, TypePtr v) {
    auto t = new_ty(TyKind::Dict);
    t->sub.push_back(std::move(k));
    t->sub.push_back(std::move(v));
    return t;
}
inline TypePtr mk_tuple(std::vector<TypePtr> elems) {
    auto t = new_ty(TyKind::Tuple);
    t->sub = std::move(elems);
    return t;
}
// 长度未知、元素同构的元组：tuple(x)、t[a:b]、*args
inline TypePtr mk_tuple_rest(TypePtr elem) {
    auto t = mk_tuple({std::move(elem)});
    t->variadic = true;
    return t;
}
inline TypePtr mk_optional(TypePtr inner) {
    if (!inner || inner->kind == TyKind::Unknown || inner->kind == TyKind::None) return t_unknown();
    auto t = new_ty(TyKind::Optional);
    t->sub.push_back(std::move(inner));
    return t;
}

inline TypePtr mk_struct(StructInfo* s) {
    auto t = new_ty(TyKind::Struct);
    t->st = s;
    return t;
}
inline TypePtr mk_struct_ptr(StructInfo* s) {
    auto t = new_ty(TyKind::StructPtr);
    t->st = s;
    return t;
}
inline TypePtr mk_bound(TypePtr recv, std::string method) {
    auto t = new_ty(TyKind::BoundMethod);
    t->sub.push_back(std::move(recv));
    t->name = std::move(method);
    return t;
}

inline TypePtr mk_class(ClassInfo* c) {
    auto t = new_ty(TyKind::Class);
    t->cls = c;
    return t;
}
// Generator[Y, S, R]：sub[0]=yield 类型，sub[1]=send 值类型，
// sub[2]=return 值类型（StopIteration.value，目前只做记录）。
inline TypePtr mk_generator(TypePtr elem, TypePtr send = nullptr, TypePtr result = nullptr) {
    auto t = new_ty(TyKind::Generator);
    t->sub.push_back(std::move(elem));
    if (send || result) t->sub.push_back(std::move(send));
    if (result) t->sub.push_back(std::move(result));
    return t;
}
inline TypePtr mk_coroutine(TypePtr result) {
    auto t = new_ty(TyKind::Coroutine);
    t->sub.push_back(std::move(result));
    return t;
}
inline TypePtr mk_task(TypePtr result) {
    auto t = new_ty(TyKind::Task);
    t->sub.push_back(std::move(result));
    return t;
}
inline TypePtr mk_async_generator(TypePtr elem) {
    auto t = new_ty(TyKind::AsyncGenerator);
    t->sub.push_back(std::move(elem));
    return t;
}
inline TypePtr mk_future(TypePtr result) {
    auto t = new_ty(TyKind::Future);
    t->sub.push_back(std::move(result));
    return t;
}
inline TypePtr mk_typeobj(TypePtr inner) {
    auto t = new_ty(TyKind::TypeObj);
    t->sub.push_back(std::move(inner));
    return t;
}
inline TypePtr mk_class_obj(TypePtr cls_ty) {
    auto t = new_ty(TyKind::ClassObj);
    t->sub.push_back(std::move(cls_ty));
    return t;
}
// 类对象类型里的 ClassInfo；不是类对象返回 nullptr。
inline ClassInfo* class_obj_cls(const TypePtr& t) {
    if (!t || t->kind != TyKind::ClassObj || t->sub.empty() || !t->sub[0]) return nullptr;
    return t->sub[0]->kind == TyKind::Class ? t->sub[0]->cls : nullptr;
}
inline TypePtr mk_async_timeout() { return new_ty(TyKind::AsyncTimeout); }
inline TypePtr mk_async_taskgroup() { return new_ty(TyKind::AsyncTaskGroup); }
inline TypePtr mk_async_semaphore() { return new_ty(TyKind::AsyncSemaphore); }
inline TypePtr mk_async_event() { return new_ty(TyKind::AsyncEvent); }
inline TypePtr mk_async_lock() { return new_ty(TyKind::AsyncLock); }
inline TypePtr mk_async_queue(TypePtr elem) {
    auto t = new_ty(TyKind::AsyncQueue);
    t->sub.push_back(std::move(elem));
    return t;
}
inline TypePtr mk_exception(const std::string& name) {
    auto t = new_ty(TyKind::Exception);
    t->name = name;
    return t;
}
inline TypePtr mk_vthread() { return new_ty(TyKind::VThread); }
inline TypePtr mk_chan(TypePtr elem) {
    auto t = new_ty(TyKind::Chan);
    t->sub.push_back(std::move(elem));
    return t;
}

// ── 数值判定与提升规则（typecheck/promote.h 下沉）─────────────────
//
// 判定与提升规则集中在这里：**类型检查、降级、代码生成必须共用同一套
// 判断**。提升规则是静默算错的重灾区（C 的 signed/unsigned 坑）。

// 任意整数（含 bool）。索引/长度/计数的位置用它。
inline bool is_int_like(const TypePtr& t) {
    return t && (is_int_kind(t->kind) || t->kind == TyKind::Bool);
}

inline bool is_unsigned_int(const TypePtr& t) {
    auto i = int_info_of(t);
    return i && !i->is_signed;
}

// Value-comparison gates for containers whose nested element domain is known.
inline bool has_big_value(const TypePtr& t) {
    if (!t) return false;
    if (t->kind == TyKind::Big) return true;
    for (const auto& member : t->sub)
        if (has_big_value(member)) return true;
    return false;
}

inline bool is_fixed_int(const TypePtr& t) {
    return t && is_fixed_int_kind(t->kind);
}

// 定宽整数的值域。字面量 coerce 的范围检查与 cast 语义都用它。
inline void int_range_of(TyKind k, int64_t& lo, int64_t& hi) {
    auto i = int_info_of(k);
    if (!i) { lo = INT64_MIN; hi = INT64_MAX; return; }
    if (i->is_signed) {
        lo = -static_cast<int64_t>(static_cast<uint64_t>(1) << (i->width - 1));
        hi = static_cast<int64_t>((static_cast<uint64_t>(1) << (i->width - 1)) - 1);
    } else {
        lo = 0;
        hi = i->width == 64 ? INT64_MAX
                            : static_cast<int64_t>((static_cast<uint64_t>(1) << i->width) - 1);
    }
}

// 把 64 位宽的原始结果按定宽类型截断回绕成规范值（符号扩展/零扩展）。
// 常量折叠（opt/opt.cpp）与正常化路径共用同一套语义：回绕是 pa 的确定行为。
inline int64_t int_narrow_value(const TypePtr& t, uint64_t v) {
    auto ii = int_info_of(t);
    if (!ii || ii->width == 64) return static_cast<int64_t>(v);
    const uint64_t mask = (static_cast<uint64_t>(1) << ii->width) - 1;
    uint64_t w = v & mask;
    if (ii->is_signed && ii->width < 64) {
        const uint64_t sign = static_cast<uint64_t>(1) << (ii->width - 1);
        if (w & sign) w |= ~mask;
    }
    return static_cast<int64_t>(w);
}

// 字面量 v 能否隐式放进定宽类型 t（不截断、不回绕）。
inline bool int_literal_fits(const TypePtr& t, int64_t v) {
    if (!t || !is_int_kind(t->kind)) return true;
    int64_t lo = 0, hi = 0;
    int_range_of(t->kind, lo, hi);
    return v >= lo && v <= hi;
}

// ── 提升规则（§1.2，定死）──────────────────────────────────────────
//
// 1. 任一 Float → float（F32 未实现，全部 f64）。
// 2. Bool 参与 → 提升为对方的整数类型（bool+bool → int，CPython True+True==2）。
// 3. 纯整数：取较宽宽度；**同宽 signed+unsigned → unsigned**（C 口径）；
//    默认 int(i64) 与定宽混 → i64 最宽；i64+u64 同宽 → u64。
// 4. 非数值域（unknown/Optional/None 混进来）→ int（旧行为，保守）。
inline TypePtr int_promote(const TypePtr& l, const TypePtr& r) {
    if (!l || !r) return t_int();
    if (l->kind == TyKind::Big || r->kind == TyKind::Big) return t_big();
    if (l->kind == TyKind::Float || r->kind == TyKind::Float) return t_float();
    if (l->kind == TyKind::Bool && r->kind == TyKind::Bool) return t_int();
    if (l->kind == TyKind::Bool) return is_int_kind(r->kind) ? r : t_int();
    if (r->kind == TyKind::Bool) return is_int_kind(l->kind) ? l : t_int();
    auto li = int_info_of(l->kind);
    auto ri = int_info_of(r->kind);
    if (!li || !ri) return t_int();
    if (li->width > ri->width) return l;
    if (ri->width > li->width) return r;
    // 同宽：signed+unsigned → unsigned。宽度 64 的无符号只有 U64，
    // 其余宽度 r 与 l 的种类相同，取 r 即可。
    if (!li->is_signed || !ri->is_signed) return ri->width == 64 ? t_u64() : r;
    return l;
}

// 移位：结果类型跟随**左**操作数（C：结果取提升后的左操作数类型）。
inline TypePtr int_shift_result(const TypePtr& l) {
    if (!l) return t_int();
    if (is_int_kind(l->kind)) return l;
    if (l->kind == TyKind::Big) return l;   // P3：big << n 仍是 big
    return t_int();
}

// ── 类型相等 ──────────────────────────────────────────────────────
//
// Func 的签名比较需要 FuncInfo 完整定义（依赖 AST），实现在 typecheck 层
// （typecheck/query.cpp）。其余 kind 全部是纯数据比较。
bool type_eq_func_sig(const TypePtr& a, const TypePtr& b);

inline bool type_eq(const TypePtr& a, const TypePtr& b) {
    if (a == b) return true;
    if (!a || !b) return false;
    if (a->kind != b->kind) return false;
    if (a->kind == TyKind::Func) return type_eq_func_sig(a, b);
    if (a->kind == TyKind::BoundMethod) return a->name == b->name && type_eq(a->sub[0], b->sub[0]);
    if (a->kind == TyKind::Class) return a->cls == b->cls;
    if (a->kind == TyKind::Struct || a->kind == TyKind::StructPtr) return a->st == b->st;
    if (a->kind == TyKind::Exception) return true;  // 异常值统一按 Exception 处理
    if (a->kind == TyKind::Tuple && a->variadic != b->variadic) return false;
    if (a->sub.size() != b->sub.size()) return false;
    for (size_t i = 0; i < a->sub.size(); ++i)
        if (!type_eq(a->sub[i], b->sub[i])) return false;
    return true;
}

}  // namespace pyadamas
