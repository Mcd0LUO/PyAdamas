// rt_dyn.c —— M3 动态分派（0.873 数据层 + 0.874 inline cache + 0.875 调用点解析）
//
// codegen 为每个类发一张「方法名 → 槽」表（条目：name, slot, flags, min_args,
// max_args），并在模块初始化时把 {跨模块稳定类 id, 名字表指针} 注册进来。
// 运行期按接收者实例 → vtable → meta[8]（稳定类 id）→ MRO 链逐个类查名字表。
#include "rt_internal.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PA_DYN_MAX_TABLES 1024
#define PA_DYN_MAX_SITES 4096
#define PA_DYN_NAME_STRIDE 6

static const int64_t* g_dyn_tables[PA_DYN_MAX_TABLES];
static int g_dyn_ntables;

// P6 ②：动态调用兜底的签名表（codegen 按模块注册）。
// 表格式： [n, (代码地址, 位置形参数) * n]。只在「名字表失配 → 转发到
// 实例 dict/__getattr__ 取到的可调用值」的兜底路径上查；查不到（-1）表示
// 签名未知，维持旧行为（不做 arity 检查）。
#define PA_DYN_MAX_ARITY_TABLES 256
static const int64_t* g_arity_tables[PA_DYN_MAX_ARITY_TABLES];
static int g_arity_ntables;

// 动态调用点缓存（0.877：2 路多态）：每个槽是 {稳定类 id, 方法实现, env(=0)}，
// 返回 &code（+0 code、+8 env，符合间接调用的闭包约定）。两路都满时覆盖第 2 路。
typedef struct {
    int64_t cid0, code0, env0;
    int64_t cid1, code1, env1;
} PaDynSite;
static PaDynSite g_dyn_sites[PA_DYN_MAX_SITES];

static int dyn_dbg(void) {
    static int on = -1;
    if (on < 0) on = getenv("PYADAMAS_DEBUG_DYN") != NULL;
    return on;
}

_Noreturn static void dyn_fail(const char* type, const char* fmt, ...) {
    char buf[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    pa_raise_c(type, buf);
    abort();  /* pa_raise_c 是 noreturn；这行只为编译器 */
}

// P6 ②：动态调用兜底的签名表（codegen 按模块注册）。
// 表格式： [n, (代码地址, 位置形参数) * n]。只在「名字表失配 → 转发到
// 实例 dict/__getattr__ 取到的可调用值」的兜底路径上查；查不到（-1）表示
// 签名未知，维持旧行为（不做 arity 检查）。
void pa_dyn_register_arity(const int64_t* tbl) {
    if (!tbl) return;
    if (g_arity_ntables >= PA_DYN_MAX_ARITY_TABLES) return;
    g_arity_tables[g_arity_ntables++] = tbl;
    if (dyn_dbg())
        fprintf(stderr, "[dyn] register arity table #%d funcs=%lld\n", g_arity_ntables,
                (long long)tbl[0]);
}

// 代码地址 → 位置形参数；-1 = 没登记（签名未知）。
static int64_t dyn_arity_of_code(int64_t code) {
    if (!code) return -1;
    for (int i = 0; i < g_arity_ntables; ++i) {
        const int64_t* t = g_arity_tables[i];
        int64_t n = t[0];
        for (int64_t k = 0; k < n; ++k) {
            if (t[1 + 2 * k] == code) return t[2 + 2 * k];
        }
    }
    return -1;
}

// 表格式（都由 codegen 静态发出）：
//   registry: [n, (stable_id, names_ptr, fields_ptr) * n]
//   names:    [m, (name_cstr, slot, flags, min_args, max_args) * m]
//   fields:   [m, (name_cstr, offset) * m]
void pa_dyn_register_meta(const int64_t* tbl) {
    if (!tbl) return;
    if (g_dyn_ntables >= PA_DYN_MAX_TABLES) return;
    g_dyn_tables[g_dyn_ntables++] = tbl;
    if (dyn_dbg())
        fprintf(stderr, "[dyn] register table #%d classes=%lld\n", g_dyn_ntables,
                (long long)tbl[0]);
}

static const int64_t* names_of(int64_t stable_id) {
    for (int i = 0; i < g_dyn_ntables; ++i) {
        const int64_t* t = g_dyn_tables[i];
        int64_t n = t[0];
        for (int64_t k = 0; k < n; ++k) {
            if (t[1 + 3 * k] == stable_id) return (const int64_t*)(uintptr_t)t[2 + 3 * k];
        }
    }
    if (dyn_dbg()) fprintf(stderr, "[dyn] names_of id=%lld not found (tables=%d)\n", (long long)stable_id, g_dyn_ntables);
    return NULL;
}

// 沿 MRO 链找到名字表条目；返回指向条目 slot 字的指针（name 在 -1，flags 在 +1）。
static const int64_t* fields_of(int64_t stable_id) {
    for (int i = 0; i < g_dyn_ntables; ++i) {
        const int64_t* t = g_dyn_tables[i];
        int64_t n = t[0];
        for (int64_t k = 0; k < n; ++k) {
            if (t[1 + 3 * k] == stable_id) return (const int64_t*)(uintptr_t)t[3 + 3 * k];
        }
    }
    return NULL;
}

static const int64_t* find_entry(const int64_t* vt, const char* name) {
    const int64_t* meta = vt - 10;
    const int64_t* mro = (const int64_t*)(uintptr_t)meta[0];
    if (!mro) return NULL;
    int64_t n = mro[0];
    for (int64_t i = 1; i <= n; ++i) {
        const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
        if (!m) continue;

        const int64_t* tab = names_of(m[7]);
        if (!tab) continue;
        int64_t cnt = tab[0];
        for (int64_t k = 0; k < cnt; ++k) {
            const int64_t* e = tab + 1 + PA_DYN_NAME_STRIDE * k;
            const char* nm = (const char*)(uintptr_t)e[0];
            if (nm && strcmp(nm, name) == 0) return e;
        }
    }
    return NULL;
}

static int64_t slot_in_vtable(const int64_t* vt, const char* name) {
    const int64_t* e = find_entry(vt, name);
    return e ? e[1] : -1;
}

// 纯函数版本（不校验接收者）：测试与调用点 inline cache 直接复用。
int64_t pa_dyn_slot_in_vtable(int64_t* vt, const char* name) {
    if (!vt || !name) return -1;
    return slot_in_vtable(vt, name);
}

// ── 调用点 inline cache（0.874）─────────────────────────────────
//
// codegen 为每个动态调用点发 2 个字的 .bss 槽：cache[0] = 稳定类 id（0 = 空），
// cache[1] = 解析到的槽号。单态命中直接返回；类不同则重新解析并覆盖。
// 名称在同一个调用点固定，所以缓存只需按类 id 区分。
int64_t pa_dyn_slot_cached(int64_t* cache, int64_t* vt, const char* name) {
    if (!cache || !vt || !name) return -1;
    const int64_t cid = (vt - 10)[7];
    if (cid != 0 && cache[0] == cid) return cache[1];
    int64_t slot = slot_in_vtable(vt, name);
    if (slot >= 0) {
        cache[0] = cid;
        cache[1] = slot;
    }
    if (dyn_dbg())
        fprintf(stderr, "[dyn] cached %s cid=%lld slot=%lld\n", name, (long long)cid,
                (long long)slot);
    return slot;
}

void* pa_dyn_fn_cached(int64_t* cache, int64_t* vt, const char* name) {
    int64_t slot = pa_dyn_slot_cached(cache, vt, name);
    if (slot < 0) return NULL;
    return (void*)(uintptr_t)vt[slot];
}

// ── P5 dynattr 收尾：动态属性协议的运行期派发 ───────────────────
//
// CPython 的 obj.attr（默认 __getattribute__）顺序是「实例字典 → 类属性」，
// 两者都缺才走 __getattr__。静态布局已知的字段/方法/property 由降级层直接
// 发指令，只有「静态成员查不到」的点落到这里。两条入口口径一致：
//   * pa_dyn_attr_get/_f：接收者静态类已知（槽号编译期给出），实例 dict 优先，
//     未命中再调 __getattr__（返回声明类型域：_f 返回 double 位模式）。
//   * pa_dyn_get_attr：接收者静态类型 unknown，先按运行期 MRO 名字表找
//     __getattr__ 槽；__getattr__ 也是「取属性」的最后一站。
// 没有这些 dunder 的类（绝大多数）行为与改动前逐字节一致。

// 接收者校验：必须是 RC 注册表里的实例，返回它的 vtable。
static int64_t* dyn_instance_vt(void* obj, const char* what) {
    if (!obj) dyn_fail("TypeError", "%s: invalid receiver", what);
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_INSTANCE)
        dyn_fail("TypeError", "%s: receiver is not an instance", what);
    int64_t* vt = *(int64_t**)obj;
    if (!vt) dyn_fail("TypeError", "%s: receiver has no vtable", what);
    return vt;
}

// 调一个实例方法槽（统一约定：self 在第 0 个整型实参寄存器）。
typedef int64_t (*DynMethod1)(void*, PyAdamasStr*);
typedef double (*DynMethod1F)(void*, PyAdamasStr*);

// 实例 dict 命中返回 1 并写回借用值；否则返回 0。
static int dyn_dict_hit(void* obj, PyAdamasStr* name, int64_t* out) {
    if (!pa_attr_has(obj, name)) return 0;
    *out = pa_attr_get(obj, name, 0);
    return 1;
}

// 名字表条目 → __getattr__ 调用（P5 ③，unknown 接收者）。
// 条目：e[1]=槽 e[2]=flags（bit0 float 形参 / bit1 float 返回 / bit2..5 不安全）
// e[3]=min_args e[4]=max_args e[5]=float 入口包装器。
// 只认 (self, name) 形态；float 返回走包装器（按 unknown 域装箱返回）。
static int64_t dyn_call_getattr_entry(void* obj, PyAdamasStr* name_s, const int64_t* e) {
    const int64_t slot = e[1];
    const int64_t flags = e[2];
    const int64_t min_args = e[3];
    const int64_t max_args = e[4];
    const int64_t wrapper = e[5];
    if ((flags & 60) || min_args != 1 || max_args != 1)
        dyn_fail("AttributeError",
                 "dynamic attribute access: unsupported __getattr__ signature; "
                 "declare it as (self, name: str)");
    if (flags & 3) {
        // __getattr__ 的 name 是 str（整型字），只有返回 float 时才需要包装器。
        if (!(flags & 2) || !wrapper)
            dyn_fail("AttributeError",
                     "dynamic attribute access: unsupported __getattr__ signature; "
                     "declare it as (self, name: str)");
        int64_t (*w)(void*, int64_t) = (int64_t (*)(void*, int64_t))(uintptr_t)wrapper;
        return w(obj, (int64_t)(uintptr_t)name_s);
    }
    int64_t* vt = *(int64_t**)obj;
    int64_t (*fn)(void*, PyAdamasStr*) =
        (int64_t (*)(void*, PyAdamasStr*))(uintptr_t)vt[slot];
    if (!fn)
        dyn_fail("AttributeError", "dynamic attribute access: missing __getattr__");
    return fn(obj, name_s);
}

// 每个稳定类 id 的 dunder 槽缓存（未知接收者的读取热路径）：避免每次属性读都
// 走「MRO × 名字表」的 find_entry。cid=0（未注册类）不缓存。
#define PA_DYN_DUNDER_CACHE 128
typedef struct {
    int64_t cid;
    int64_t getattr_e;       /* 名字表条目指针；0 = 无 */
    int64_t getattribute_e;
} PaDynDunder;
static PaDynDunder g_dunder_cache[PA_DYN_DUNDER_CACHE];

static void dyn_dunders_of(int64_t* vt, const int64_t** ge, const int64_t** go) {
    const int64_t cid = (vt - 10)[7];
    if (cid != 0) {
        PaDynDunder* c = &g_dunder_cache[(uint64_t)cid & (PA_DYN_DUNDER_CACHE - 1)];
        if (c->cid == cid) {
            *ge = (const int64_t*)(uintptr_t)c->getattr_e;
            *go = (const int64_t*)(uintptr_t)c->getattribute_e;
            return;
        }
    }
    *ge = find_entry(vt, "__getattr__");
    *go = find_entry(vt, "__getattribute__");
    if (cid != 0) {
        PaDynDunder* c = &g_dunder_cache[(uint64_t)cid & (PA_DYN_DUNDER_CACHE - 1)];
        c->cid = cid;
        c->getattr_e = (int64_t)(uintptr_t)*ge;
        c->getattribute_e = (int64_t)(uintptr_t)*go;
    }
}

// 静态类已知的 __getattr__ 派发入口（P5 ①）：实例 dict 优先。
// 返回值按 __getattr__ 的声明域：整数/指针原样（heap 值带 +1 引用），
// float 版返回 double 的位模式（codegen 的 raw 返回通道）。
int64_t pa_dyn_attr_get(void* obj, PyAdamasStr* name_s, int64_t slot) {
    if (!obj || !name_s) dyn_fail("TypeError", "dynamic attribute access: invalid receiver");
    int64_t* vt = dyn_instance_vt(obj, "dynamic attribute access");
    if (slot < 0) dyn_fail("AttributeError", "dynamic attribute access: no __getattr__ slot");
    int64_t v = 0;
    if (dyn_dict_hit(obj, name_s, &v)) {
        pa_rc_inc_unknown(v);   // 返回**拥有引用**（dict 里那份仍归实例）
        return v;
    }
    DynMethod1 fn = (DynMethod1)(uintptr_t)vt[slot];
    if (!fn) dyn_fail("AttributeError", "dynamic attribute access: missing __getattr__");
    return fn(obj, name_s);
}

int64_t pa_dyn_attr_get_f(void* obj, PyAdamasStr* name_s, int64_t slot) {
    if (!obj || !name_s) dyn_fail("TypeError", "dynamic attribute access: invalid receiver");
    int64_t* vt = dyn_instance_vt(obj, "dynamic attribute access");
    if (slot < 0) dyn_fail("AttributeError", "dynamic attribute access: no __getattr__ slot");
    int64_t v = 0;
    double d;
    if (dyn_dict_hit(obj, name_s, &v)) {
        d = pa_any_to_f64(v);   // dict 里存的是 unknown 域（float 是盒）
    } else {
        DynMethod1F fn = (DynMethod1F)(uintptr_t)vt[slot];
        if (!fn) dyn_fail("AttributeError", "dynamic attribute access: missing __getattr__");
        d = fn(obj, name_s);
    }
    int64_t bits;
    memcpy(&bits, &d, sizeof bits);
    return bits;
}

// ── 动态属性读（0.877，普通字段；P5 增加 dunder 钩子）────────────
//
// 接收者静态类型 unknown：依次查「实例 dict → MRO 字段表 → __getattr__ 钩子」，
// 都找不到抛 AttributeError。属性/property 仍不支持。
// 名字取 C 串形式（PyAdamasStr 可能是编译期字面量，没有 NUL 结尾）。
// 返回 NULL 表示名字形态非法（NULL / 超长 / data 为空）。
static const char* dyn_name_cstr(PyAdamasStr* name_s, char* buf) {
    if (!name_s || name_s->len < 0 || name_s->len >= 255 || !name_s->data) return NULL;
    size_t nl = (size_t)name_s->len;
    memcpy(buf, name_s->data, nl);
    buf[nl] = 0;
    return buf;
}

// 实例接收者校验（属性协议入口用）：非实例/无 vtable 抛 TypeError。
static int64_t* dyn_check_receiver(void* obj) {
    if (!obj) dyn_fail("TypeError", "dynamic attribute access: invalid receiver");
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_INSTANCE)
        dyn_fail("TypeError", "dynamic attribute access: receiver is not an instance");
    int64_t* vt = *(int64_t**)obj;
    if (!vt) dyn_fail("TypeError", "dynamic attribute access: receiver has no vtable");
    return vt;
}

// ── P6 ①：动态 getattr 命中方法 → 绑定方法值（闭包）──────────────
//
// 名字表条目（name, slot, flags, min_args, max_args, wrapper）只描述方法，
// 没有运行期 descriptor 对象。CPython 的 getattr(obj, name) 对方法返回
// 绑定方法值；这里在运行期把它构造成「闭包 + 绑好的 self」，形态与降级层
// lower_method_value 生成的方法值闭包同族：
//   +0  code   = pa_dyn_boundm_tramp（C 跳板，统一调用约定入口）
//   +8  n_caps = 2
//   +16 cell0  = 单元素 list，装绑定接收者（实例，堆引用）
//   +24 cell1  = 单元素 list，装 [实现地址（含动态入口包装器）, 位置形参数,
//                flags（bit0 float 形参 / bit1 float 返回 / bit6..7 方法种类 /
//                bit8..12 float 形参位置掩码）]
//
// 站点统一约定把第 i 个调用实参放第 i 个整型寄存器；跳板按形参数把 self
// 插回第 0 个实参位，再按真实 ABI 调实现。float 形参/返回由已有的
// .Ldynw 动态入口包装器（名字表 e[5]）解盒/装箱，与动态方法调用同口径。
//
// 旧行为：方法名 find_entry 命中但属性链不认方法 → AttributeError（与
// CPython 不符）。有 __getattr__ 的类不受影响（方法命中仍然优先）。
//
// flags 的 bit6..7：方法种类位（0 普通 / 1 static / 2 class / 3 property
// getter，只在定义模块出现动态属性路径时发射）。只有普通实例方法才是
// CPython 语义下的绑定方法；其它形态维持旧的 AttributeError（不静默造
// 错值，见 docs/arch 的已知边界）。
#define PA_DYN_KIND_NORMAL 0
#define PA_DYN_FLAG_KIND_SHIFT 6

typedef int64_t (*PaDynBoundFn1)(int64_t);
typedef int64_t (*PaDynBoundFn2)(int64_t, int64_t);
typedef int64_t (*PaDynBoundFn3)(int64_t, int64_t, int64_t);
typedef int64_t (*PaDynBoundFn4)(int64_t, int64_t, int64_t, int64_t);
typedef int64_t (*PaDynBoundFn5)(int64_t, int64_t, int64_t, int64_t, int64_t);
typedef int64_t (*PaDynBoundFn6)(int64_t, int64_t, int64_t, int64_t, int64_t, int64_t);

// 按（已知的）形参数把 self 插到第 0 位再转发。指针→函数指针的转换是
// 实现定义行为，GCC/Clang 在 x86-64 上按代码地址处理（与运行期其它
// 「code 就是整数地址」的口径一致）。
static int64_t dyn_boundm_dispatch(int64_t impl, int64_t self, int64_t argc,
                                   int64_t a0, int64_t a1, int64_t a2, int64_t a3,
                                   int64_t a4) {
    switch (argc) {
        case 0: return ((PaDynBoundFn1)(uintptr_t)impl)(self);
        case 1: return ((PaDynBoundFn2)(uintptr_t)impl)(self, a0);
        case 2: return ((PaDynBoundFn3)(uintptr_t)impl)(self, a0, a1);
        case 3: return ((PaDynBoundFn4)(uintptr_t)impl)(self, a0, a1, a2);
        case 4: return ((PaDynBoundFn5)(uintptr_t)impl)(self, a0, a1, a2, a3);
        default: return ((PaDynBoundFn6)(uintptr_t)impl)(self, a0, a1, a2, a3, a4);
    }
}

// 绑定方法值闭包的入口。间接调用点传：第 i 个实参进第 i 个整型寄存器，
// 闭包对象在 %r10（统一调用约定）。这里读回闭包对象，取出绑好的 self 与
// 方法信息，把调用实参原样转发。
//
// 注意：`--asan` 的运行时用 `-mstackrealign` 编译，GCC 的栈重对齐 prologue
// 会把 %r10 当临时寄存器保存原栈指针 —— 于是「入口处 r10 = 闭包」的约定在
// ASan 构建里失效（dynattr_method_value 在 ASan 套件里错值/崩溃即此）。
// 用 naked 入口在任何 prologue 之前把 r10 搬到第 6 个整型实参寄存器 r9，
// 再跳进正常编译的 C 实现体；C 侧不再读 r10。
__attribute__((naked)) int64_t pa_dyn_boundm_tramp(int64_t, int64_t, int64_t, int64_t,
                                                   int64_t, int64_t) {
#if defined(_WIN32)
    /* MS x64: a0..a3 in rcx/rdx/r8/r9, a4 at entry 40(%rsp), env in %r10.
       Allocate 56B so rsp becomes 16B-aligned and pass (a4, env) at 32/40(%rsp). */
    __asm__ __volatile__(
        "subq $56, %rsp\n\t"
        "movq 96(%rsp), %rax\n\t"
        "movq %rax, 32(%rsp)\n\t"
        "movq %r10, 40(%rsp)\n\t"
        "call pa_dyn_boundm_body\n\t"
        "addq $56, %rsp\n\t"
        "ret\n\t");
#else
    __asm__ __volatile__("movq %r10, %r9");
    __asm__ __volatile__("jmp pa_dyn_boundm_body");
#endif
}

__attribute__((used)) static int64_t pa_dyn_boundm_body(int64_t a0, int64_t a1, int64_t a2, int64_t a3,
                                  int64_t a4, uintptr_t env) {
    if (!env) dyn_fail("TypeError", "bound method value: missing closure environment");
    int64_t* clos = (int64_t*)env;
    PyAdamasList* self_cell = (PyAdamasList*)(uintptr_t)clos[2];
    PyAdamasList* meta = (PyAdamasList*)(uintptr_t)clos[3];
    const int64_t self = self_cell->data[0];
    const int64_t impl = meta->data[0];
    const int64_t argc = meta->data[1];
    const int64_t mflags = meta->data[2];
    // 与闭包 shim 同口径：入口读走并清零调用点的三个 TLS 表示标志，避免
    // 泄漏给方法体内的嵌套间接调用（它们各自按自己的调用点重新设置）。
    //   pa_dyn_ret_f64：调用点要 double 位模式结果（赋给 float 目标）；
    //   pa_dyn_boxret ：调用点按 unknown 收结果（float 返回要装箱）；
    //   pa_dyn_argbox ：调用点已把 float 实参装箱（否则是裸位/标量）。
    const int64_t want_f64 = pa_dyn_ret_f64;
    if (want_f64) pa_dyn_ret_f64 = 0;
    const int64_t boxret = pa_dyn_boxret;
    if (boxret) pa_dyn_boxret = 0;
    const int64_t argbox = pa_dyn_argbox;
    if (argbox) pa_dyn_argbox = 0;
    int64_t args[5] = {a0, a1, a2, a3, a4};
    int64_t boxes[5];
    int nbox = 0;
    if (!boxret && !want_f64) {
        // 调用点是**静态已知签名**的间接调用（Callable 变量等）：float 形参
        // 按真实 ABI 传的是裸 double 位模式，而 .Ldynw 包装器按「unknown 域
        // 表示」解盒 —— 这里按形参掩码把位置上的裸 double 先装箱。
        int64_t argmask = (mflags >> 8) & 0x1F;
        for (int j = 0; j < 5; ++j) {
            if (!((argmask >> j) & 1)) continue;
            int64_t bits = args[j];
            double d;
            memcpy(&d, &bits, sizeof d);
            int64_t box = pa_any_from_f64(d);
            boxes[nbox++] = box;
            args[j] = box;
        }
    }
    int64_t r = dyn_boundm_dispatch(impl, self, argc, args[0], args[1], args[2], args[3],
                                    args[4]);
    // 转发用的临时盒只在上面这一次调用里有意义（包装器 pa_any_to_f64 已解盒）。
    for (int j = 0; j < nbox; ++j) pa_rc_dec_unknown(boxes[j]);
    if (want_f64 || (!boxret && (mflags & 2))) {
        // 调用点要 float 的真实 ABI 表示（裸 double 在 %rax），或要 double 位
        // 模式结果；包装器按 unknown 口径装箱了，这里换回位模式并释放盒子。
        double d = pa_any_to_f64(r);
        pa_rc_dec_unknown(r);
        int64_t bits;
        memcpy(&bits, &d, sizeof bits);
        return bits;
    }
    return r;
}

// 名字表条目 → 绑定方法值闭包；不支持的形态返回 0（调用方按「没命中」处理，
// 维持旧 AttributeError 口径，不静默造错值）。
static int64_t dyn_make_bound_method(void* obj, const int64_t* e, int64_t* vt,
                                     const char* name) {
    const int64_t flags = e[2];
    const int64_t min_args = e[3];
    const int64_t max_args = e[4];
    const int64_t wrapper = e[5];
    const int64_t slot = e[1];
    const int kind = (int)((flags >> PA_DYN_FLAG_KIND_SHIFT) & 3);
    if (kind != PA_DYN_KIND_NORMAL) return 0;
    // 统一调用约定只有 6 个整型实参寄存器（self + 5）；varargs/kwonly/
    // kwargs/没有调用签名/带默认值（运行期无法知道调用点省略了几个）都
    // 不能安全地表示成「按固定形参数转发」的绑定方法值。
    if ((flags & 60) || ((flags & 3) && !wrapper) || min_args != max_args || max_args > 5)
        return 0;
    int64_t impl = wrapper ? wrapper : vt[slot];
    if (!impl) return 0;
    PyAdamasList* self_cell = pa_list_new(1, 1);   // 单元素、全堆
    if (!self_cell) dyn_fail("TypeError", "bound method value: out of memory");
    pa_rc_temp(self_cell);
    PyAdamasList* meta = pa_list_new(3, 0);        // [实现地址, 形参数, flags]（非堆）
    if (!meta) dyn_fail("TypeError", "bound method value: out of memory");
    pa_rc_temp(meta);
    pa_rc_inc(obj);
    pa_list_append(self_cell, (int64_t)(uintptr_t)obj, 1);
    pa_list_append(meta, impl, 0);
    pa_list_append(meta, max_args, 0);
    pa_list_append(meta, flags, 0);
    void* clos = pa_closure_new((int64_t)(uintptr_t)pa_dyn_boundm_tramp, 2);
    pa_rc_temp(clos);
    ((int64_t*)clos)[2] = (int64_t)(uintptr_t)self_cell;
    ((int64_t*)clos)[3] = (int64_t)(uintptr_t)meta;
    // 两个 cell 的所有权转给闭包；闭包自己的所有权转回调用方。
    pa_rc_temp_take(self_cell);
    pa_rc_temp_take(meta);
    pa_rc_temp_take(clos);
    if (dyn_dbg())
        fprintf(stderr, "[dyn] getattr method %s -> bound closure (argc=%lld)\n", name,
                (long long)max_args);
    return (int64_t)(uintptr_t)clos;
}

// P6 ②：可调用值的（位置）形参数。cv 必须是已验证的堆闭包。
//   * 运行期构造的绑定方法值：形参数在 capture cell 里；
//   * 其它闭包：代码地址查 codegen 注册的 arity 表。
// 返回 -1 表示签名未知（不做检查，维持旧行为）。
static int64_t dyn_callable_arity(int64_t cv) {
    const int64_t* clos = (const int64_t*)(uintptr_t)cv;
    const int64_t code = clos[0];
    if (code == (int64_t)(uintptr_t)pa_dyn_boundm_tramp) {
        const PyAdamasList* meta = (const PyAdamasList*)(uintptr_t)clos[3];
        return (meta && meta->len >= 2) ? meta->data[1] : -1;
    }
    return dyn_arity_of_code(code);
}

// P6 ③：字段条目高 8 位是静态类型位（只在定义模块出现动态属性路径时打包；
// 0 = other/unknown，1 = int，2 = float，3 = bool）。低 56 位是字节偏移。
#define PA_DYN_FIELD_OFF_MASK 0x00FFFFFFFFFFFFFFLL
static int dyn_field_type(int64_t word) {
    return (int)(((uint64_t)word >> 56) & 0xFF);
}

// 完整属性解析链（P5 收尾的统一口径）：
//   __getattribute__ 覆盖所有读 → 实例 dict → MRO 字段表 → __getattr__。
// 命中返回 1，*out 写**拥有引用**的值（dict/字段命中先 inc；dunder 的返回值
// 本来就是调用方所有权）；未命中返回 0（*out 不动）。
// 调用方保证 obj 是已校验的类实例（vt 非空）。
static int dyn_attr_chain(void* obj, PyAdamasStr* name_s, const char* name,
                          int64_t* out) {
    int64_t* vt = *(int64_t**)obj;
    const int64_t* ge = NULL;
    const int64_t* go = NULL;
    dyn_dunders_of(vt, &ge, &go);
    // P5：__getattribute__ 覆盖所有读（与静态类型已知的降级口径一致）。
    if (go) {
        *out = dyn_call_getattr_entry(obj, name_s, go);
        return 1;
    }
    const int64_t* me = find_entry(vt, name);
    if (me) {
        const int kind0 = (int)((me[2] >> PA_DYN_FLAG_KIND_SHIFT) & 3);
        if (kind0 == 3) {
            int64_t impl = me[5] ? me[5] : vt[me[1]];
            if (!impl) return 0;
            int64_t (*getter)(int64_t) = (int64_t (*)(int64_t))(uintptr_t)impl;
            *out = getter((int64_t)(uintptr_t)obj);
            return 1;
        }
    }
    // P5 ①：实例字典优先（CPython 语义；dict 与静态字段名不相交，顺序不改变旧行为）。
    int64_t dv = 0;
    if (dyn_dict_hit(obj, name_s, &dv)) {
        pa_rc_inc_unknown(dv);
        *out = dv;
        return 1;
    }
    const int64_t* mro = (const int64_t*)(uintptr_t)(vt - 10)[0];
    if (mro) {
        int64_t n = mro[0];
        for (int64_t i = 1; i <= n; ++i) {
            const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
            if (!m) continue;
            const int64_t* ft = fields_of(m[7]);
            if (!ft) continue;
            int64_t cnt = ft[0];
            for (int64_t k = 0; k < cnt; ++k) {
                const char* nm = (const char*)(uintptr_t)ft[1 + 2 * k];
                if (!nm || strcmp(nm, name) != 0) continue;
                // P6 ③：高 8 位类型位（默认路径为 0，行为与旧实现一致）。
                const int64_t word = ft[2 + 2 * k];
                const int64_t off = word & PA_DYN_FIELD_OFF_MASK;
                const int ftype = dyn_field_type(word);
                int64_t v = *(int64_t*)((char*)obj + off);
                if (ftype == 2) {
                    // float 字段在实例里是裸 double 位模式；unknown 域约定是
                    // CPYFLOAT 盒（否则 print/算术会把它当整数）。
                    double d;
                    memcpy(&d, &v, sizeof d);
                    v = pa_any_from_f64(d);
                } else if (ftype == 3) {
                    // bool 字段是 0/1 机器字；unknown 域要求规范单例盒。
                    v = pa_dyn_bool(v != 0);
                } else {
                    // int 字段可能是超 i64 的 BigInt（堆对象），仍要保守 retain；
                    // 其它类型（str/list/…）本来就是堆，同一条路。
                    pa_rc_inc_unknown(v);
                }
                if (dyn_dbg())
                    fprintf(stderr, "[dyn] getattr %s off=%lld -> %lld\n", name,
                            (long long)off, (long long)v);
                *out = v;
                return 1;
            }
        }
    }
    // P6 ①：方法也是属性（CPython 的 type 层函数描述符 → 绑定方法值）。
    // 只有普通实例方法能这么表示；static/class/property getter 维持旧口径
    // （继续落到 __getattr__/AttributeError，不静默造错值）。
    if (me) {
        int64_t bm = dyn_make_bound_method(obj, me, vt, name);
        if (bm) {
            *out = bm;
            return 1;
        }
    }
    // P5 ③：字段表也没有 → __getattr__ 钩子（CPython 属性查找的最后一站）。
    if (ge) {
        *out = dyn_call_getattr_entry(obj, name_s, ge);
        return 1;
    }
    return 0;
}

// CPython 形态的 AttributeError：'Proxy' object has no attribute 'nope'
static _Noreturn void dyn_attr_missing(void* obj, const char* name) {
    const char* cn = NULL;
    if (obj) {
        PyAdamasRc* h = (PyAdamasRc*)obj - 1;
        if (rc_index_has(h) && h->kind == PYADAMAS_RC_INSTANCE) {
            int64_t* vt = *(int64_t**)obj;
            if (vt) cn = (const char*)(uintptr_t)(vt - 10)[4];
        }
    }
    if (cn) {
        const char* dot = strrchr(cn, '.');
        if (dot && dot[1]) cn = dot + 1;
    }
    char buf[512];
    if (cn && name)
        snprintf(buf, sizeof buf, "'%s' object has no attribute '%s'", cn, name);
    else
        snprintf(buf, sizeof buf, "object has no attribute '%s'", name ? name : "?");
    dyn_fail("AttributeError", buf);
}

// ── 原生堆对象的动态属性分派（自举）────────────────────────
//
// 动态接收者不一定是用户类实例：`args.output.parent` 里的 `args.output`
// 静态类型是 unknown，运行期是 argparse 用 type=Path 转换出来的 Path。旧
// 实现见到非 PYADAMAS_RC_INSTANCE 一律 TypeError。这里给原生种类加一张
// 很小的「名字 → 取值」表：Path 的属性面与静态降级（expr_assign.cpp 的
// TyKind::Path 分支）完全一致；其它原生种类仍按旧口径报错（不猜）。
// 返回：1 = 命中（*out 是**拥有引用**的值）；0 = 不是原生表覆盖的种类；
//       -1 = 种类命中但没有该属性（调用方报 AttributeError）。
static int dyn_native_attr(void* obj, int kind, const char* name, int64_t* out) {
    if (kind != PYADAMAS_RC_OBJ_PATH) return 0;
    PyAdamasPath* p = (PyAdamasPath*)obj;
    if (strcmp(name, "parent") == 0) {
        *out = (int64_t)(uintptr_t)pa_path_parent(p);
        return 1;
    }
    if (strcmp(name, "name") == 0) {
        *out = (int64_t)(uintptr_t)pa_path_name(p);
        return 1;
    }
    if (strcmp(name, "stem") == 0) {
        *out = (int64_t)(uintptr_t)pa_path_stem(p);
        return 1;
    }
    if (strcmp(name, "suffix") == 0) {
        *out = (int64_t)(uintptr_t)pa_path_suffix(p);
        return 1;
    }
    if (strcmp(name, "parts") == 0) {
        *out = (int64_t)(uintptr_t)pa_path_parts(p);
        return 1;
    }
    return -1;
}

// 原生堆值判定（unknown 域里的堆指针）：返回 RC kind，非堆返回 -1。
static int dyn_heap_kind(void* obj) {
    if (!obj) return -1;
    if ((uint64_t)obj < 65536) return -1;   // 小整数不可能是堆指针
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return -1;
    return (int)h->kind;
}

int64_t pa_dyn_get_attr(void* obj, PyAdamasStr* name_s) {
    char name_buf[256];
    const char* name = dyn_name_cstr(name_s, name_buf);
    if (!obj || !name) dyn_fail("TypeError", "dynamic attribute access: invalid receiver");
    // 接收者校验与原生分派共用**一次** rc 索引探测（实例路径是动态属性的
    // 热路径：obj_dispatch 的每次属性读都会经过这里，不能多一次探测）。
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h))
        dyn_fail("TypeError", "dynamic attribute access: receiver is not an instance");
    if (h->kind != PYADAMAS_RC_INSTANCE) {
        // 原生堆对象（Path …）先查原生属性表；其它种类维持旧口径。
        int64_t nv = 0;
        const int nr = dyn_native_attr(obj, (int)h->kind, name, &nv);
        if (nr > 0) return nv;
        if (nr < 0)
            dyn_fail("AttributeError", "'pathlib.Path' object has no attribute '%s'", name);
        dyn_fail("AttributeError",
                 "dynamic attribute '%s' is not supported on this native object yet", name);
    }
    if (!*(int64_t**)obj)
        dyn_fail("TypeError", "dynamic attribute access: receiver has no vtable");
    int64_t v = 0;
    if (dyn_attr_chain(obj, name_s, name, &v)) return v;
    dyn_fail("AttributeError",
             "dynamic attribute '%s' not found (only plain fields/methods are supported "
             "dynamically; add a type annotation or isinstance narrowing)", name);
}

// ── P5 收尾：内建 getattr()/hasattr() 的完整解析 ──────────────────
//
// 非字面量属性名走这里（接收者静态类型是类实例）。与 pa_dyn_get_attr 同一条
// 链（__getattribute__ → dict → MRO 字段 → __getattr__），但缺属性时的语义按
// 内建函数走：
//   * pa_dyn_get_attr_or：缺属性返回缺省值（CPython: getattr(o, n, dflt)）；
//   * pa_dyn_get_attr_need：缺属性抛 AttributeError（CPython: getattr(o, n)）；
//   * pa_dyn_has_attr：可解析为 True（含「类声明了 __getattr__/__getattribute__」
//     与「名字是方法」两种情况）。
// 返回值约定：get_attr_or/get_attr_need 返回**拥有引用**（缺省值也补一份 inc，
// 调用方按值语义登记临时栈）；has_attr 返回 0/1。
int64_t pa_dyn_get_attr_or(void* obj, PyAdamasStr* name_s, int64_t dflt) {
    char name_buf[256];
    const char* name = dyn_name_cstr(name_s, name_buf);
    if (!name) dyn_fail("TypeError", "getattr(): attribute name must be a string");
    int64_t v = 0;
    if (obj) {
        dyn_check_receiver(obj);
        if (dyn_attr_chain(obj, name_s, name, &v)) return v;
    }
    // 缺属性：返回缺省值。缺省表达式自己那份引用仍归调用方（临时栈负责），
    // 这里补一份所有权给返回值。
    pa_rc_inc_unknown(dflt);
    return dflt;
}

int64_t pa_dyn_get_attr_need(void* obj, PyAdamasStr* name_s) {
    char name_buf[256];
    const char* name = dyn_name_cstr(name_s, name_buf);
    if (!name) dyn_fail("TypeError", "getattr(): attribute name must be a string");
    int64_t v = 0;
    if (obj) {
        dyn_check_receiver(obj);
        if (dyn_attr_chain(obj, name_s, name, &v)) return v;
    }
    dyn_attr_missing(obj, name);
}

int64_t pa_dyn_has_attr(void* obj, PyAdamasStr* name_s) {
    char name_buf[256];
    const char* name = dyn_name_cstr(name_s, name_buf);
    if (!name) dyn_fail("TypeError", "hasattr(): attribute name must be a string");
    // None 没有任何属性（CPython: hasattr(None, n) 是 False）。
    if (!obj) return 0;
    int64_t* vt = dyn_check_receiver(obj);
    const int64_t* ge = NULL;
    const int64_t* go = NULL;
    dyn_dunders_of(vt, &ge, &go);
    // __getattribute__ 可能对任意名字返回值（它是否抛 AttributeError 在 C 层
    // 观测不到）：按「可解析」处理，与 P4 的 All 类用例一致。
    if (go) return 1;
    if (pa_attr_has(obj, name_s)) return 1;
    const int64_t* mro = (const int64_t*)(uintptr_t)(vt - 10)[0];
    if (mro) {
        int64_t n = mro[0];
        for (int64_t i = 1; i <= n; ++i) {
            const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
            if (!m) continue;
            const int64_t* ft = fields_of(m[7]);
            if (!ft) continue;
            int64_t cnt = ft[0];
            for (int64_t k = 0; k < cnt; ++k) {
                const char* nm = (const char*)(uintptr_t)ft[1 + 2 * k];
                if (nm && strcmp(nm, name) == 0) return 1;
            }
        }
    }
    // 方法名也是属性（CPython: hasattr(obj, "m") 为 True）。
    if (find_entry(vt, name)) return 1;
    if (ge) return 1;
    return 0;
}

// ── 动态属性写（0.879，普通字段）──────────────────────────────
//
// 沿 MRO 链找字段表；命中后：inc 新值（unknown 域保守 retain）、写槽、dec 旧值、
// 增量标记屏障。property/动态 dict 的写暂不支持 → AttributeError。
void pa_dyn_set_attr(void* obj, PyAdamasStr* name_s, int64_t value) {
    char name_buf[256];
    const char* name = NULL;
    if (name_s && name_s->len >= 0 && name_s->len < 255 && name_s->data) {
        size_t nl = (size_t)name_s->len;
        memcpy(name_buf, name_s->data, nl);
        name_buf[nl] = 0;
        name = name_buf;
    }
    if (!obj || !name) dyn_fail("TypeError", "dynamic attribute write: invalid receiver");
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_INSTANCE)
        dyn_fail("TypeError", "dynamic attribute write: receiver is not an instance");
    int64_t* vt = *(int64_t**)obj;
    if (!vt) dyn_fail("TypeError", "dynamic attribute write: receiver has no vtable");
    char setname[264];
    snprintf(setname, sizeof setname, "@set:%s", name);
    const int64_t* se = find_entry(vt, setname);
    if (se) {
        int64_t impl = se[5] ? se[5] : vt[se[1]];
        if (!impl) dyn_fail("AttributeError", "property '%s' has no setter", name);
        int64_t (*setter)(int64_t, int64_t) = (int64_t (*)(int64_t, int64_t))(uintptr_t)impl;
        setter((int64_t)(uintptr_t)obj, value);
        return;
    }
    const int64_t* pe = find_entry(vt, name);
    if (pe && (int)((pe[2] >> PA_DYN_FLAG_KIND_SHIFT) & 3) == 3)
        dyn_fail("AttributeError", "property '%s' has no setter", name);
    const int64_t* mro = (const int64_t*)(uintptr_t)(vt - 10)[0];
    if (mro) {
        int64_t n = mro[0];
        for (int64_t i = 1; i <= n; ++i) {
            const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
            if (!m) continue;
            const int64_t* ft = fields_of(m[7]);
            if (!ft) continue;
            int64_t cnt = ft[0];
            for (int64_t k = 0; k < cnt; ++k) {
                const char* nm = (const char*)(uintptr_t)ft[1 + 2 * k];
                if (!nm || strcmp(nm, name) != 0) continue;
                const int64_t word = ft[2 + 2 * k];
                const int64_t off = word & PA_DYN_FIELD_OFF_MASK;
                const int ftype = dyn_field_type(word);
                int64_t* slot = (int64_t*)((char*)obj + off);
                // P6 ③：标量字段按静态类型落成机器表示（float = double 位
                // 模式、bool = 0/1、int = 整数）。写 unknown 域的非堆值时
                // 就地转换，避免把 CPYFLOAT 盒指针存进 double 槽（旧实现
                // 的静默错值）。转换函数可能抛异常（类型不兼容），语义与
                // 静态 coerce 一致。
                if (ftype == 2) {
                    double d = pa_any_to_f64(value);
                    int64_t bits;
                    memcpy(&bits, &d, sizeof bits);
                    if (*slot != bits) *slot = bits;
                    if (dyn_dbg())
                        fprintf(stderr, "[dyn] setattr %s off=%lld (float)\n", name,
                                (long long)off);
                    return;
                }
                if (ftype == 1) {
                    // int 字段的静态布局是机器字：unknown 域的值按 coerce 口径
                    // 转成 i64（float→截断/溢出报错、big→低 64 位、str→TypeError）。
                    // 旧值可能是超 i64 的 BigInt（堆对象），要按 unknown 口径释放。
                    int64_t iv = pa_any_to_i64(value);
                    int64_t old = *slot;
                    if (old != iv) {
                        *slot = iv;
                        pa_rc_dec_unknown(old);
                    }
                    return;
                }
                if (ftype == 3) {
                    int64_t bv = pa_truth_unknown(value);
                    if (*slot != bv) *slot = bv;
                    return;
                }
                int64_t old = *slot;
                if (old == value) return;
                pa_rc_inc_unknown(value);
                *slot = value;
                pa_rc_dec_unknown(old);
                pa_gc_write_barrier(value);
                if (dyn_dbg())
                    fprintf(stderr, "[dyn] setattr %s off=%lld\n", name, (long long)off);
                return;
            }
        }
    }
    pa_attr_set(obj, name_s, value);
}

// ── P5 收尾：unknown 接收者的「取属性 → 调用」兜底 ──────────────
//
// 站点统一约定是「self 排第 0 个实参」，这只对**未绑定方法**成立；
// 实例 dict / __getattr__ 取到的可调用值（绑定方法、partial、嵌套函数闭包）
// 都已经是「绑定好的值」，只收调用实参。运行期拿到的闭包没有签名信息，
// 所以由降级层按站点实参数（argc）生成一个静态转发函数：它按统一约定收
// (self, a0..a_{argc-1})、丢掉 self、再把 (a0..) 转给目标闭包。这里把目标
// 闭包装进 cell、包成「适配器闭包」交给调用点（+8 起是 captures，与
// pa_closure_new 布局一致）。

// 可调用值判定：只认「堆闭包」（PYADAMAS_RC_CLOSURE）。静态闭包表里的函数值
// （零捕获函数）不在 RC 索引里，这里无法与任意整数区分 —— 宁可报清晰
// TypeError，也不把整数当代码指针调用。
static int dyn_value_is_closure(int64_t v) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_CLOSURE;
}

// 兜底取属性：__getattribute__ → 实例 dict → __getattr__（与属性读同一条链，
// 只接受闭包形态的可调用值）。
// 返回 1 = 命中且可调用（*out 拥有引用）；0 = 没取到任何值；-1 = 取到了值但
// 不是可调用闭包（调用方报 TypeError）。
static int dyn_callable_lookup(void* obj, PyAdamasStr* name_s, int64_t* out) {
    int64_t* vt = *(int64_t**)obj;
    const int64_t* ge = NULL;
    const int64_t* go = NULL;
    dyn_dunders_of(vt, &ge, &go);
    int64_t v = 0;
    int got = 0;
    if (go) {
        v = dyn_call_getattr_entry(obj, name_s, go);
        got = 1;
    } else {
        int64_t dv = 0;
        if (dyn_dict_hit(obj, name_s, &dv)) {
            pa_rc_inc_unknown(dv);
            v = dv;
            got = 1;
        } else if (ge) {
            v = dyn_call_getattr_entry(obj, name_s, ge);
            got = 1;
        }
    }
    if (!got) return 0;
    if (!dyn_value_is_closure(v)) {
        pa_rc_dec_unknown(v);
        return -1;
    }
    *out = v;
    return 1;
}

// 把「目标闭包」包成适配器闭包（adapter_code 由降级层按 argc 生成）。
// 所有权：target 的引用转给 cell，cell 转给闭包；返回的闭包由调用方持有。
static int64_t dyn_make_adapter(int64_t adapter_code, int64_t target) {
    PyAdamasList* cell = pa_list_new(1, 2);
    // 构造期间 cell 只在本函数局部：先挂临时栈（GC 根 + 异常路径兜底），
    // 交给闭包后再 take。
    pa_rc_temp(cell);
    pa_list_append(cell, target, 2);
    void* clos = pa_closure_new(adapter_code, 1);
    ((int64_t*)clos)[2] = (int64_t)(uintptr_t)cell;
    pa_rc_temp_take(cell);
    return (int64_t)(uintptr_t)clos;
}

// ── 动态方法调用点（0.875）────────────────────────────────────
// 原生接收者（Path）的动态位置方法分派（实现在文件尾部）；
// 由 pa_dyn_resolve_site 的「非实例」分支调用。
static int64_t dyn_path_positional(void* obj, const char* name, int64_t argc);
//
// 返回「闭包」code 指针（env=0，见 gen_call 的间接调用约定）。只有真实 ABI
// 与统一调用约定兼容的方法才放行：没有 float 形参/返回、没有 varargs/kwonly/
// kwargs，且实参数正好等于形参数。否则抛 TypeError —— 宁可报错也不静默错值。
int64_t pa_dyn_resolve_site(int64_t site, void* obj, PyAdamasStr* name_s, int64_t argc,
                            int64_t adapter_code) {
    // 调用点传的是编译期字符串字面量（PyAdamasStr，可能没有 NUL 结尾）；
    // 名字都很短，拷进栈缓冲再按 C 串比较。
    char name_buf[256];
    const char* name = NULL;
    if (name_s && name_s->len >= 0 && name_s->len < 255 && name_s->data) {
        size_t nl = (size_t)name_s->len;
        memcpy(name_buf, name_s->data, nl);
        name_buf[nl] = 0;
        name = name_buf;
    }
    if (site < 0 || site >= PA_DYN_MAX_SITES)
        dyn_fail("TypeError", "dynamic method call: too many call sites");
    if (!obj || !name) dyn_fail("TypeError", "dynamic method call: invalid receiver");
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h))
        dyn_fail("TypeError", "dynamic method call: receiver is not an instance");
    if (h->kind != PYADAMAS_RC_INSTANCE) {
        // 原生接收者（Path）走位置方法表；其它原生种类维持旧口径。
        if (h->kind == PYADAMAS_RC_OBJ_PATH)
            return dyn_path_positional(obj, name, argc);
        dyn_fail("TypeError", "dynamic method call: receiver is not an instance");
    }
    int64_t* vt = *(int64_t**)obj;
    if (!vt) dyn_fail("TypeError", "dynamic method call: receiver has no vtable");
    const int64_t cid = (vt - 10)[7];
    PaDynSite* sp = &g_dyn_sites[site];
    if (sp->code0 != 0 && sp->cid0 == cid) {
        if (dyn_dbg()) fprintf(stderr, "[dyn] site %lld hit0 %s\n", (long long)site, name);
        return (int64_t)(uintptr_t)&sp->code0;
    }
    if (sp->code1 != 0 && sp->cid1 == cid) {
        if (dyn_dbg()) fprintf(stderr, "[dyn] site %lld hit1 %s\n", (long long)site, name);
        return (int64_t)(uintptr_t)&sp->code1;
    }
    const int64_t* e = find_entry(vt, name);
    if (!e) {
        // P5 收尾：CPython 的 obj.m(...) = getattr(obj, "m")(...)。名字表失配时
        // 属性仍可能来自实例 dict / __getattr__/__getattribute__；取到可调用值
        // 就按「适配器闭包」调用（丢掉站点传的 self），否则维持清晰报错。
        int64_t cv = 0;
        int r = dyn_callable_lookup(obj, name_s, &cv);
        if (r > 0) {
            if (adapter_code) {
                // P6 ②：argc 与目标可调用值的签名不符时抛 CPython 形态的
                // TypeError（CPython 对参数个数不符一律 TypeError）。旧实现
                // 直接把实参按位置塞进目标闭包 —— 少了/多了实参都会让被调
                // 读错寄存器，静默错值。签名没登记（跨模块 / 零捕获静态值）
                // 时查不到（-1），维持旧行为。
                const int64_t target_arity = dyn_callable_arity(cv);
                if (target_arity >= 0 && target_arity != argc) {
                    pa_rc_dec_unknown(cv);
                    dyn_fail("TypeError",
                             "dynamic method call: attribute '%s' resolved to a callable "
                             "taking %lld positional argument(s), got %lld",
                             name, (long long)target_arity, (long long)argc);
                }
                // 目标值先挂临时栈：pa_list_new/pa_closure_new 可能触发 GC，
                // C 局部变量不在 GC 根集合里。
                pa_rc_temp((void*)(uintptr_t)cv);
                int64_t clos = dyn_make_adapter(adapter_code, cv);
                pa_rc_temp_take((void*)(uintptr_t)cv);   // 所有权已转进 cell
                // 裸指针交给调用点，生命周期靠临时栈：临时栈既是 GC 根、
                // 又在语句边界统一释放（与运行时其它「生成临时值」同口径）。
                pa_rc_temp((void*)(uintptr_t)clos);
                if (dyn_dbg())
                    fprintf(stderr, "[dyn] site %lld fallback->closure %s\n",
                            (long long)site, name);
                return clos;
            }
            // 没有适配器（不该发生：降级层总会传）：退回「把闭包当方法调」的
            // 老约定是错的（会多传 self），明确报不支持。
            pa_rc_dec_unknown(cv);
            dyn_fail("TypeError",
                     "dynamic method call: attribute '%s' resolved to a callable value, "
                     "but this call site has no adapter", name);
        }
        if (r < 0)
            dyn_fail("TypeError",
                     "dynamic method call: attribute '%s' is not callable", name);
        dyn_fail("AttributeError",
                 "dynamic method call: method '%s' not found on receiver class", name);
    }
    const int64_t flags = e[2];
    const int64_t max_args = e[4];
    const int64_t wrapper = e[5];
    // varargs/kwonly/kwargs/参数过多 一律拒绝；float 形参/返回只有在包装器存在时才可调。
    if ((flags & 60) || ((flags & 3) && !wrapper)) {
        dyn_fail("TypeError",
                 "dynamic method call: method '%s' has a signature that cannot be called "
                 "dynamically yet; add a type annotation or isinstance narrowing",
                 name);
    }
    if (argc != max_args)
        dyn_fail("TypeError",
                 "dynamic method call: method '%s' expects %lld positional argument(s), got %lld",
                 name, (long long)max_args, (long long)argc);
    int64_t slot = e[1];
    int64_t fn = wrapper ? wrapper : vt[slot];
    if (!fn) dyn_fail("TypeError", "dynamic method call: method '%s' has no implementation", name);
    if (sp->code0 == 0) {
        sp->cid0 = cid;
        sp->code0 = fn;
        sp->env0 = 0;
        if (dyn_dbg())
            fprintf(stderr, "[dyn] site %lld miss->slot0 %s cid=%lld slot=%lld\n",
                    (long long)site, name, (long long)cid, (long long)slot);
        return (int64_t)(uintptr_t)&sp->code0;
    }
    sp->cid1 = cid;
    sp->code1 = fn;
    sp->env1 = 0;
    if (dyn_dbg())
        fprintf(stderr, "[dyn] site %lld miss->slot1 %s cid=%lld slot=%lld\n",
                (long long)site, name, (long long)cid, (long long)slot);
    return (int64_t)(uintptr_t)&sp->code1;
}

// 返回槽号；不是实例/找不到返回 -1。

// ──动态方法调用 + 关键字实参（原生接收者）──────────────────
//
// `args.output.parent.mkdir(parents=True, exist_ok=True)`：接收者静态类型是
// unknown，运行期是 Path。降级层在编译期不知道命中哪个方法，实参无法按
// 形参顺序重排，所以运行期按原生方法的**形参名表**把关键字实参绑定到位置
// 形参，再直调 pa_path_* 入口。用户类方法的运行期名字表只有 name/slot/
// flags/min/max，没有形参名，仍按清晰 TypeError 拒绝（这类程序在本轮之前
// 是编译期错误，没有行为回退）。
//
// 实参约定：vals[i] 是 unknown 域机器字；前 npos 个是位置实参，随后 nkw
// 个是关键字值。kwnames 是 0x1f 分隔的关键字名（关键字名是标识符，不会
// 含分隔符）。
#define DYN_KW_MAX 4

// unknown 域机器字 → 堆指针；不是已登记堆对象时返回 0。
static int64_t dyn_heap_ptr(int64_t v) {
    if (!pa_unknown_is_heap(v)) return 0;
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    return v;
}

// unknown 域 → str 形参（allow_none 时裸 0 视为 None，与 unknown 域口径一致）。
static PyAdamasStr* dyn_kw_str(int64_t v, const char* method, const char* param,
                               int allow_none) {
    if (!v) {
        if (allow_none) return NULL;
        dyn_fail("TypeError", "dynamic method call '%s': missing required argument '%s'",
                 method, param);
    }
    const int64_t pv = dyn_heap_ptr(v);
    if (pv) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)pv - (uint64_t)PYADAMAS_RC_HDR);
        if (h->kind == PYADAMAS_RC_STR) return (PyAdamasStr*)(uintptr_t)pv;
    }
    dyn_fail("TypeError", "dynamic method call '%s': argument '%s' must be str", method,
             param);
    return NULL;
}

static int dyn_str_is(const PyAdamasStr* s, const char* lit) {
    const size_t n = strlen(lit);
    return s && s->len == (int64_t)n && s->data && memcmp(s->data, lit, n) == 0;
}

// read_text/write_text 的 encoding=/errors=（与静态降级同口径：只接受
// utf-8 与 strict/replace/ignore，不做转码）。
static void dyn_check_text_kw(const char* method, PyAdamasStr* enc, PyAdamasStr* errs) {
    if (enc && !(dyn_str_is(enc, "utf-8") || dyn_str_is(enc, "utf8") ||
                 dyn_str_is(enc, "UTF-8"))) {
        dyn_fail("TypeError",
                 "dynamic method call '%s': only encoding=\"utf-8\" is supported "
                 "(pyadamas reads/writes UTF-8 without transcoding)",
                 method);
    }
    if (errs && !(dyn_str_is(errs, "strict") || dyn_str_is(errs, "replace") ||
                  dyn_str_is(errs, "ignore"))) {
        dyn_fail("TypeError",
                 "dynamic method call '%s': errors= must be one of "
                 "'strict'/'replace'/'ignore'",
                 method);
    }
}

// 把位置/关键字实参绑定到 params 顺序上，返回「已填槽」位掩码。
static int64_t dyn_kw_bind(const char* method, const char* const* params, int nparams,
                           int64_t npos, const PyAdamasList* vals, int64_t nkw,
                           const char* kwnames, int64_t* out) {
    if (npos > nparams) {
        dyn_fail("TypeError",
                 "dynamic method call '%s' takes at most %d positional argument(s), "
                 "got %lld",
                 method, nparams, (long long)npos);
    }
    int64_t filled = 0;
    for (int64_t i = 0; i < npos; ++i) {
        out[i] = vals->data[i];
        filled |= (int64_t)1 << i;
    }
    const char* p = kwnames;
    int64_t remain = p ? (int64_t)strlen(p) : 0;
    for (int64_t k = 0; k < nkw; ++k) {
        if (!p || remain <= 0)
            dyn_fail("TypeError", "dynamic method call '%s': missing keyword name", method);
        const char* seg = p;
        while (remain > 0 && *p != 0x1f) {
            ++p;
            --remain;
        }
        const size_t seglen = (size_t)(p - seg);
        int idx = -1;
        for (int j = 0; j < nparams; ++j) {
            if (strlen(params[j]) == seglen && memcmp(params[j], seg, seglen) == 0) {
                idx = j;
                break;
            }
        }
        if (idx < 0) {
            char nm[64];
            const size_t nl = seglen < sizeof nm - 1 ? seglen : sizeof nm - 1;
            memcpy(nm, seg, nl);
            nm[nl] = 0;
            dyn_fail("TypeError",
                     "dynamic method call '%s' got an unexpected keyword argument '%s'",
                     method, nm);
        }
        if ((filled >> idx) & 1)
            dyn_fail("TypeError",
                     "dynamic method call '%s' got multiple values for argument '%s'",
                     method, params[idx]);
        out[idx] = vals->data[npos + k];
        filled |= (int64_t)1 << idx;
        if (remain > 0) {
            ++p;
            --remain;
        }
    }
    return filled;
}

// Path 的关键字方法（与 stdlib/sigs/pathlib.pysig + method_native.cpp 的静态
// 降级面一致；这里只登记带关键字的入口）。
static int64_t dyn_path_call_kw(PyAdamasPath* p, const char* method, int64_t npos,
                                PyAdamasList* vals, int64_t nkw, const char* kwnames) {
    static const char* const kMkdirParams[] = {"mode", "parents", "exist_ok"};
    static const char* const kWriteParams[] = {"data", "encoding", "errors"};
    static const char* const kReadParams[] = {"encoding", "errors"};
    if (strcmp(method, "mkdir") == 0) {
        int64_t a[DYN_KW_MAX] = {0, 0, 0, 0};
        const int64_t filled =
            dyn_kw_bind(method, kMkdirParams, 3, npos, vals, nkw, kwnames, a);
        const int64_t mode = (filled & 1) ? pa_any_to_i64(a[0]) : 0777;
        const int64_t parents = (filled & 2) ? pa_truth_unknown(a[1]) : 0;
        const int64_t exist_ok = (filled & 4) ? pa_truth_unknown(a[2]) : 0;
        return pa_path_mkdir(p, mode, parents, exist_ok);
    }
    if (strcmp(method, "write_text") == 0) {
        int64_t a[DYN_KW_MAX] = {0, 0, 0, 0};
        const int64_t filled =
            dyn_kw_bind(method, kWriteParams, 3, npos, vals, nkw, kwnames, a);
        PyAdamasStr* data = dyn_kw_str((filled & 1) ? a[0] : 0, method, "data", 0);
        dyn_check_text_kw(method, (filled & 2) ? dyn_kw_str(a[1], method, "encoding", 1) : NULL,
                          (filled & 4) ? dyn_kw_str(a[2], method, "errors", 1) : NULL);
        return pa_path_write_text(p, data);
    }
    if (strcmp(method, "read_text") == 0) {
        int64_t a[DYN_KW_MAX] = {0, 0, 0, 0};
        const int64_t filled =
            dyn_kw_bind(method, kReadParams, 2, npos, vals, nkw, kwnames, a);
        PyAdamasStr* enc = (filled & 1) ? dyn_kw_str(a[0], method, "encoding", 1) : NULL;
        PyAdamasStr* errs = (filled & 2) ? dyn_kw_str(a[1], method, "errors", 1) : NULL;
        dyn_check_text_kw(method, enc, errs);
        return (int64_t)(uintptr_t)pa_path_read_text(p, enc, errs);
    }
    dyn_fail("TypeError",
             "dynamic method call: 'pathlib.Path.%s' with keyword arguments is not "
             "supported yet; add a type annotation or isinstance narrowing",
             method);
    return 0;
}

int64_t pa_dyn_call_kw(void* obj, PyAdamasStr* name_s, int64_t npos, int64_t nkw,
                       PyAdamasList* vals, PyAdamasStr* kwnames) {
    char name_buf[256];
    const char* name = dyn_name_cstr(name_s, name_buf);
    if (!obj || !name) dyn_fail("TypeError", "dynamic method call: invalid receiver");
    if (!vals || npos < 0 || nkw < 0 || vals->len != npos + nkw)
        dyn_fail("TypeError", "dynamic method call: invalid argument list");
    char kw_buf[512];
    const char* kw = NULL;
    if (kwnames) {
        if (kwnames->len < 0 || kwnames->len >= (int64_t)(sizeof kw_buf) || !kwnames->data)
            dyn_fail("TypeError", "dynamic method call: invalid keyword name list");
        memcpy(kw_buf, kwnames->data, (size_t)kwnames->len);
        kw_buf[kwnames->len] = 0;
        kw = kw_buf;
    }
    if (nkw > 0 && !kw)
        dyn_fail("TypeError", "dynamic method call: missing keyword names");
    const int kind = dyn_heap_kind(obj);
    if (kind == PYADAMAS_RC_INSTANCE) {
        dyn_fail("TypeError",
                 "dynamic method call '%.128s' with keyword arguments on a user-defined "
                 "class is not supported yet; add a type annotation or isinstance narrowing",
                 name);
    }
    if (kind == PYADAMAS_RC_OBJ_PATH)
        return dyn_path_call_kw((PyAdamasPath*)obj, name, npos, vals, nkw, kw);
    dyn_fail("TypeError",
             "dynamic method call '%s' with keyword arguments: receiver is not a class "
             "instance or a supported native object",
             name);
    return 0;
}

int64_t pa_dyn_lookup_slot(void* obj, const char* name) {
    if (!obj || !name) return -1;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_INSTANCE) return -1;
    int64_t* vt = *(int64_t**)obj;
    if (!vt) return -1;
    int64_t slot = slot_in_vtable(vt, name);
    if (dyn_dbg()) fprintf(stderr, "[dyn] lookup %s -> %lld\n", name, (long long)slot);
    return slot;
}

// 返回方法实现指针；找不到返回 NULL。
void* pa_dyn_lookup(void* obj, const char* name) {
    if (!obj || !name) return NULL;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_INSTANCE) return NULL;
    int64_t* vt = *(int64_t**)obj;
    if (!vt) return NULL;
    int64_t slot = slot_in_vtable(vt, name);
    if (slot < 0) return NULL;
    return (void*)(uintptr_t)vt[slot];
}

int pa_dyn_call_getitem(int64_t obj, int64_t idx, int64_t* out) {
    if (!obj || !pa_unknown_is_heap(obj)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)obj - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_INSTANCE) return 0;
    int64_t* vt = *(int64_t**)(uintptr_t)obj;
    if (!vt) return 0;
    const int64_t* e = find_entry(vt, "__getitem__");
    if (!e) return 0;
    const int64_t flags = e[2];
    const int64_t max_args = e[4];
    const int64_t wrapper = e[5];
    if (max_args != 1 || (flags & 60) || ((flags & 3) && !wrapper)) return 0;
    int64_t impl = wrapper ? wrapper : vt[e[1]];
    if (!impl) return 0;
    int64_t (*fn)(int64_t, int64_t) = (int64_t (*)(int64_t, int64_t))(uintptr_t)impl;
    *out = fn(obj, idx);
    return 1;
}

int pa_dyn_call_float(int64_t obj, double* out) {
    if (!obj || !pa_unknown_is_heap(obj)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)obj - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_INSTANCE) return 0;
    int64_t* vt = *(int64_t**)(uintptr_t)obj;
    if (!vt) return 0;
    const int64_t* e = find_entry(vt, "__float__");
    if (!e) return 0;
    const int64_t flags = e[2];
    const int64_t max_args = e[4];
    const int64_t wrapper = e[5];
    if (max_args != 0 || (flags & 60) || ((flags & 3) && !wrapper)) return 0;
    int64_t impl = wrapper ? wrapper : vt[e[1]];
    if (!impl) return 0;
    int64_t (*fn)(int64_t) = (int64_t (*)(int64_t))(uintptr_t)impl;
    int64_t w = fn(obj);
    if (w == obj) return 0;
    double dv = pa_any_to_f64(w);
    pa_rc_dec_unknown(w);
    *out = dv;
    return 1;
}

// ──原生接收者的动态位置方法（DynResolveSite 的 Path 分支）──
//
// 动态方法调用点（无关键字）原先只支持用户类实例，Path 等原生对象报
// "receiver is not an instance"。这里把 Path 的位置方法映射到真实 C 入口，
// 用「绑定方法值」同款跳板闭包转发（pa_dyn_boundm_tramp + captures
// [绑定的 self, 方法信息]）：调用点按统一约定传 (self, a0..)，跳板按
// 形参数调 impl(self, a0..)。方法面与静态降级
// （cpp-final:src/lower/method/method_native.cpp 的 TyKind::Path 分支）一致；不在表里的
// 方法仍报清晰 TypeError（宁报错不静默）。
//
// impl 一律按「self + 最多 5 个 unknown 机器字」调用；0 实参方法直接复用
// 原生入口（SysV 下多余实参被忽略，与运行期其它「code 就是地址」的强转
// 同口径），需要转换的 1 实参方法用下面的薄包装。

// 1 个 str 实参 → 原生入口（glob/rglob/with_suffix/with_name/write_text）。
static int64_t dyn_path_m_glob(int64_t self, int64_t a0) {
    return (int64_t)(uintptr_t)pa_path_glob(
        (PyAdamasPath*)(uintptr_t)self, dyn_kw_str(a0, "glob", "pattern", 0));
}
static int64_t dyn_path_m_rglob(int64_t self, int64_t a0) {
    return (int64_t)(uintptr_t)pa_path_rglob(
        (PyAdamasPath*)(uintptr_t)self, dyn_kw_str(a0, "rglob", "pattern", 0));
}
static int64_t dyn_path_m_with_suffix(int64_t self, int64_t a0) {
    return (int64_t)(uintptr_t)pa_path_with_suffix(
        (PyAdamasPath*)(uintptr_t)self, dyn_kw_str(a0, "with_suffix", "suffix", 0));
}
static int64_t dyn_path_m_with_name(int64_t self, int64_t a0) {
    return (int64_t)(uintptr_t)pa_path_with_name(
        (PyAdamasPath*)(uintptr_t)self, dyn_kw_str(a0, "with_name", "name", 0));
}
static int64_t dyn_path_m_write_text(int64_t self, int64_t a0) {
    return pa_path_write_text((PyAdamasPath*)(uintptr_t)self,
                              dyn_kw_str(a0, "write_text", "data", 0));
}
// 1 个 path-like 实参（relative_to）：CPython 收 str 或 Path。
static int64_t dyn_path_m_relative_to(int64_t self, int64_t a0) {
    PyAdamasStr* s = pa_any_path_str(a0);   // 拥有引用（str 原样 / Path 取内部串）
    pa_rc_temp(s);
    PyAdamasPath* r = pa_path_relative_to((PyAdamasPath*)(uintptr_t)self, s);
    pa_rc_temp_take(s);
    pa_rc_dec(s);
    return (int64_t)(uintptr_t)r;
}
// read_text() 无实参（encoding/errors 只走关键字版本 pa_dyn_call_kw）。
static int64_t dyn_path_m_read_text0(int64_t self, int64_t a0) {
    (void)a0;
    return (int64_t)(uintptr_t)pa_path_read_text((PyAdamasPath*)(uintptr_t)self, NULL, NULL);
}

typedef int64_t (*PaDynPathFn)(int64_t, int64_t);
typedef struct {
    const char* name;
    int argc;
    PaDynPathFn fn;
} PaDynPathMethod;

static const PaDynPathMethod g_path_methods[] = {
    // 0 实参：直接复用原生入口（多余形参在 SysV 下被忽略）。
    {"exists", 0, (PaDynPathFn)(uintptr_t)pa_path_exists},
    {"is_file", 0, (PaDynPathFn)(uintptr_t)pa_path_is_file},
    {"is_dir", 0, (PaDynPathFn)(uintptr_t)pa_path_is_dir},
    {"is_absolute", 0, (PaDynPathFn)(uintptr_t)pa_path_is_absolute},
    {"read_bytes", 0, (PaDynPathFn)(uintptr_t)pa_path_read_bytes},
    {"iterdir", 0, (PaDynPathFn)(uintptr_t)pa_path_iterdir},
    {"resolve", 0, (PaDynPathFn)(uintptr_t)pa_path_resolve},
    {"absolute", 0, (PaDynPathFn)(uintptr_t)pa_path_absolute},
    {"touch", 0, (PaDynPathFn)(uintptr_t)pa_path_touch},
    {"read_text", 0, dyn_path_m_read_text0},
    // 1 实参（str / path-like 转换）。
    {"glob", 1, dyn_path_m_glob},
    {"rglob", 1, dyn_path_m_rglob},
    {"with_suffix", 1, dyn_path_m_with_suffix},
    {"with_name", 1, dyn_path_m_with_name},
    {"write_text", 1, dyn_path_m_write_text},
    {"relative_to", 1, dyn_path_m_relative_to},
};

// 构造「原生绑定方法」闭包（布局与 dyn_make_bound_method 一致）：
//   +0 code = pa_dyn_boundm_tramp；+16 cell0 = [self]；+24 cell1 = [impl, argc, flags]
static int64_t dyn_make_native_bound(int64_t impl, void* obj, int64_t argc) {
    PyAdamasList* self_cell = pa_list_new(1, 1);   // 单元素、全堆
    if (!self_cell) dyn_fail("TypeError", "native bound method: out of memory");
    pa_rc_temp(self_cell);
    PyAdamasList* meta = pa_list_new(3, 0);        // [实现地址, 形参数, flags]（非堆）
    if (!meta) dyn_fail("TypeError", "native bound method: out of memory");
    pa_rc_temp(meta);
    pa_rc_inc(obj);
    pa_list_append(self_cell, (int64_t)(uintptr_t)obj, 1);
    pa_list_append(meta, impl, 0);
    pa_list_append(meta, argc, 0);
    pa_list_append(meta, 0, 0);
    void* clos = pa_closure_new((int64_t)(uintptr_t)pa_dyn_boundm_tramp, 2);
    pa_rc_temp(clos);
    ((int64_t*)clos)[2] = (int64_t)(uintptr_t)self_cell;
    ((int64_t*)clos)[3] = (int64_t)(uintptr_t)meta;
    // 两个 cell 的所有权转给闭包；闭包本身**留在临时栈上**（语句边界统一
    // 释放）——pa_dyn_resolve_site 把裸指针交给调用点做一次间接调用，调用点
    // 不接管所有权（与 P5 收尾兜底闭包同口径，否则每次动态原生方法调用
    // 漏一个闭包 + 绑定 self 的引用）。
    pa_rc_temp_take(self_cell);
    pa_rc_temp_take(meta);
    return (int64_t)(uintptr_t)clos;
}

static int64_t dyn_path_positional(void* obj, const char* name, int64_t argc) {
    for (size_t i = 0; i < sizeof g_path_methods / sizeof g_path_methods[0]; ++i) {
        const PaDynPathMethod* m = &g_path_methods[i];
        if (strcmp(m->name, name) != 0) continue;
        if (m->argc != argc) {
            dyn_fail("TypeError",
                     "dynamic method call: 'pathlib.Path.%s' expects %d positional "
                     "argument(s), got %lld",
                     name, m->argc, (long long)argc);
        }
        return dyn_make_native_bound((int64_t)(uintptr_t)m->fn, obj, argc);
    }
    dyn_fail("TypeError",
             "dynamic method call: 'pathlib.Path.%s' is not supported dynamically yet; "
             "add a type annotation or isinstance narrowing",
             name);
    return 0;
}
