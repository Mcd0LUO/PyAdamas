// rt_dyn.c —— M3 动态分派的数据层（0.873）
//
// codegen 为每个类发一张「方法名 → 槽」表，并在模块初始化时把
// {跨模块稳定类 id, 名字表指针} 注册进来。运行期按接收者实例 → vtable →
// meta[8]（稳定类 id）→ MRO 链逐个类查名字表，命中就返回槽号/函数指针。
// 这是「按名字查方法」的唯一入口；调用点的 inline cache 建在它之上。
#include "rt_internal.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PA_DYN_MAX_TABLES 1024

static const int64_t* g_dyn_tables[PA_DYN_MAX_TABLES];
static int g_dyn_ntables;

// 表格式（都由 codegen 静态发出）：
//   registry: [n, (stable_id, names_ptr) * n]
//   names:    [m, (name_cstr, slot) * m]
void pa_dyn_register_meta(const int64_t* tbl) {
    if (!tbl) return;
    if (g_dyn_ntables >= PA_DYN_MAX_TABLES) return;
    g_dyn_tables[g_dyn_ntables++] = tbl;
    if (getenv("PYADAMAS_DEBUG_DYN"))
        fprintf(stderr, "[dyn] register table #%d classes=%lld\n", g_dyn_ntables,
                (long long)tbl[0]);
}

static const int64_t* names_of(int64_t stable_id) {
    for (int i = 0; i < g_dyn_ntables; ++i) {
        const int64_t* t = g_dyn_tables[i];
        int64_t n = t[0];
        for (int64_t k = 0; k < n; ++k) {
            if (t[1 + 2 * k] == stable_id) return (const int64_t*)(uintptr_t)t[2 + 2 * k];
        }
    }
    return NULL;
}

static int64_t lookup_slot_in(const int64_t* vt, const char* name) {
    const int64_t* meta = vt - 10;
    const int64_t* mro = (const int64_t*)(uintptr_t)meta[0];
    if (!mro) return -1;
    int64_t n = mro[0];
    for (int64_t i = 1; i <= n; ++i) {
        const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
        if (!m) continue;
        const int64_t* tab = names_of(m[8]);
        if (!tab) continue;
        int64_t cnt = tab[0];
        for (int64_t k = 0; k < cnt; ++k) {
            const char* nm = (const char*)(uintptr_t)tab[1 + 2 * k];
            if (nm && strcmp(nm, name) == 0) return tab[2 + 2 * k];
        }
    }
    return -1;
}


// 纯函数版本（不校验接收者）：测试与调用点 inline cache 直接复用。
int64_t pa_dyn_slot_in_vtable(int64_t* vt, const char* name) {
    if (!vt || !name) return -1;
    return lookup_slot_in(vt, name);
}

// ── 调用点 inline cache（0.874）─────────────────────────────────
//
// codegen 为每个动态调用点发 2 个字的 .bss 槽：cache[0] = 稳定类 id（0 = 空），
// cache[1] = 解析到的槽号。单态命中直接返回；类不同则重新解析并覆盖。
// 名称在同一个调用点固定，所以缓存只需按类 id 区分。
int64_t pa_dyn_slot_cached(int64_t* cache, int64_t* vt, const char* name) {
    if (!cache || !vt || !name) return -1;
    const int64_t cid = (vt - 10)[8];
    if (cid != 0 && cache[0] == cid) return cache[1];
    int64_t slot = lookup_slot_in(vt, name);
    if (slot >= 0) {
        cache[0] = cid;
        cache[1] = slot;
    }
    if (getenv("PYADAMAS_DEBUG_DYN"))
        fprintf(stderr, "[dyn] cached %s cid=%lld slot=%lld\n", name, (long long)cid,
                (long long)slot);
    return slot;
}

// 同上，直接返回方法实现指针。
void* pa_dyn_fn_cached(int64_t* cache, int64_t* vt, const char* name) {
    int64_t slot = pa_dyn_slot_cached(cache, vt, name);
    if (slot < 0) return NULL;
    return (void*)(uintptr_t)vt[slot];
}

// 返回槽号；不是实例/找不到返回 -1。
int64_t pa_dyn_lookup_slot(void* obj, const char* name) {
    if (!obj || !name) return -1;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_INSTANCE) return -1;
    int64_t* vt = *(int64_t**)obj;
    if (!vt) return -1;
    int64_t slot = lookup_slot_in(vt, name);
    if (getenv("PYADAMAS_DEBUG_DYN"))
        fprintf(stderr, "[dyn] lookup %s -> %lld\n", name, (long long)slot);
    return slot;
}

// 返回方法实现指针；找不到返回 NULL。
void* pa_dyn_lookup(void* obj, const char* name) {
    if (!obj || !name) return NULL;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_INSTANCE) return NULL;
    int64_t* vt = *(int64_t**)obj;
    if (!vt) return NULL;
    int64_t slot = lookup_slot_in(vt, name);
    if (slot < 0) return NULL;
    return (void*)(uintptr_t)vt[slot];
}
