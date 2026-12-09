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
int64_t pa_dyn_get_attr(void* obj, PyAdamasStr* name_s) {
    char name_buf[256];
    const char* name = NULL;
    if (name_s && name_s->len >= 0 && name_s->len < 255 && name_s->data) {
        size_t nl = (size_t)name_s->len;
        memcpy(name_buf, name_s->data, nl);
        name_buf[nl] = 0;
        name = name_buf;
    }
    if (!obj || !name) dyn_fail("TypeError", "dynamic attribute access: invalid receiver");
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_INSTANCE)
        dyn_fail("TypeError", "dynamic attribute access: receiver is not an instance");
    int64_t* vt = *(int64_t**)obj;
    if (!vt) dyn_fail("TypeError", "dynamic attribute access: receiver has no vtable");
    // P5：__getattribute__ 覆盖所有读（与静态类型已知的降级口径一致）。
    const int64_t* ge = NULL;
    const int64_t* go = NULL;
    dyn_dunders_of(vt, &ge, &go);
    if (go) return dyn_call_getattr_entry(obj, name_s, go);
    // P5 ①：实例字典优先（CPython 语义；dict 与静态字段名不相交，顺序不改变旧行为）。
    int64_t dv = 0;
    if (dyn_dict_hit(obj, name_s, &dv)) {
        pa_rc_inc_unknown(dv);
        return dv;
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
                int64_t off = ft[2 + 2 * k];
                int64_t v = *(int64_t*)((char*)obj + off);
                pa_rc_inc_unknown(v);
                if (dyn_dbg())
                    fprintf(stderr, "[dyn] getattr %s off=%lld -> %lld\n", name,
                            (long long)off, (long long)v);
                return v;
            }
        }
    }
    // P5 ③：字段表也没有 → __getattr__ 钩子（CPython 属性查找的最后一站）。
    if (ge) return dyn_call_getattr_entry(obj, name_s, ge);
    dyn_fail("AttributeError",
             "dynamic attribute '%s' not found (only plain fields are supported dynamically; "
             "add a type annotation or isinstance narrowing)", name);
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
                int64_t off = ft[2 + 2 * k];
                int64_t* slot = (int64_t*)((char*)obj + off);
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
    dyn_fail("AttributeError",
             "dynamic attribute '%s' is not a plain field (property/dict writes are not "
             "supported dynamically yet; add a type annotation or isinstance narrowing)",
             name);
}

// ── 动态方法调用点（0.875）────────────────────────────────────
//
// 返回「闭包」code 指针（env=0，见 gen_call 的间接调用约定）。只有真实 ABI
// 与统一调用约定兼容的方法才放行：没有 float 形参/返回、没有 varargs/kwonly/
// kwargs，且实参数正好等于形参数。否则抛 TypeError —— 宁可报错也不静默错值。
int64_t pa_dyn_resolve_site(int64_t site, void* obj, PyAdamasStr* name_s, int64_t argc) {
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
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_INSTANCE)
        dyn_fail("TypeError", "dynamic method call: receiver is not an instance");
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
    if (!e)
        dyn_fail("AttributeError",
                 "dynamic method call: method '%s' not found on receiver class", name);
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
