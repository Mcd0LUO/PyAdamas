/* Immortal static string tables and caches closing runtime/rt_core_str.c (9/9 exports). */
#include "rt_internal.h"
#include "rt_rc_internal.h"
#include "rt_core_internal.h"
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

extern int64_t kernel_rt_core_str_char_index(int64_t c);
extern int64_t kernel_rt_core_str_small_slot(int64_t v);
extern int64_t kernel_rt_core_str_env_match(const uint8_t* s, int64_t n, int64_t ch);
extern int64_t kernel_rt_core_str_astral_hash(int64_t cp);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

/* Base runtime owns these globals; the bridge populates them. */
extern PyAdamasStr* pa_char_tab[256];
extern int64_t pa_str_int_cache_limit;
extern int pa_env_str_fused;
extern int pa_rt_join_flat;
extern int pa_rt_list_grow32;
extern int pa_rt_list_grow64;
extern int pa_rt_dec_imm4;

PyAdamasStr* pa_str_from_cstr(const char* p) {
    if (!p) p = "";
    return str_new(p, (int64_t)strlen(p));
}
MARK(pa_str_from_cstr);

PyAdamasStr* pa_str_from_cstr_opt(const char* p) {
    if (!p) return NULL;
    return str_new(p, (int64_t)strlen(p));
}
MARK(pa_str_from_cstr_opt);

typedef struct {
    PyAdamasRc h;
    PyAdamasStr s;
    char c[8];
} PyAdamasStaticStr;

static PyAdamasStaticStr char_tab[256];
static PyAdamasStaticStr kw_true_s, kw_false_s, kw_none_s;
static int static_strs_ready;

static PyAdamasStr* cp_str_cache[0x10000];

typedef struct {
    uint32_t cp1;
    PyAdamasStr* s;
} PaAstralStrSlot;
static PaAstralStrSlot* astral_str_tab;
static uint32_t astral_str_cap;
static uint32_t astral_str_cnt;

static uint32_t astral_str_hash(uint32_t cp) {
    return (uint32_t)kernel_rt_core_str_astral_hash((int64_t)cp);
}

static PyAdamasStr* astral_str_lookup(uint32_t cp) {
    if (astral_str_cap == 0) return NULL;
    const uint32_t mask = astral_str_cap - 1;
    uint32_t i = astral_str_hash(cp) & mask;
    for (;;) {
        if (astral_str_tab[i].cp1 == 0) return NULL;
        if (astral_str_tab[i].cp1 == cp + 1) return astral_str_tab[i].s;
        i = (i + 1) & mask;
    }
}

static void astral_str_rehash(uint32_t ncap) {
    PaAstralStrSlot* nt = (PaAstralStrSlot*)calloc((size_t)ncap, sizeof *nt);
    if (!nt) panic_c("out of memory");
    const uint32_t mask = ncap - 1;
    for (uint32_t k = 0; k < astral_str_cap; ++k) {
        if (astral_str_tab[k].cp1 == 0) continue;
        uint32_t i = astral_str_hash(astral_str_tab[k].cp1 - 1) & mask;
        while (nt[i].cp1 != 0) i = (i + 1) & mask;
        nt[i] = astral_str_tab[k];
    }
    free(astral_str_tab);
    astral_str_tab = nt;
    astral_str_cap = ncap;
}

static void astral_str_insert(uint32_t cp, PyAdamasStr* s) {
    if (astral_str_cap == 0) astral_str_rehash(64);
    else if ((astral_str_cnt + 1) * 4 >= astral_str_cap * 3) astral_str_rehash(astral_str_cap * 2);
    const uint32_t mask = astral_str_cap - 1;
    uint32_t i = astral_str_hash(cp) & mask;
    while (astral_str_tab[i].cp1 != 0) i = (i + 1) & mask;
    astral_str_tab[i].cp1 = cp + 1;
    astral_str_tab[i].s = s;
    ++astral_str_cnt;
}

#define PA_INT_STR_CACHE_N 1000
static PyAdamasStr* int_str_cache[2 * PA_INT_STR_CACHE_N - 1];
static atomic_flag int_str_lock = ATOMIC_FLAG_INIT;

static void static_str_init(PyAdamasStaticStr* e, const char* p, int64_t n, int64_t pub) {
    e->h.next = NULL;
    e->h.prev = NULL;
    e->h.rc = PYADAMAS_RC_IMMORTAL;
    e->h.size = (uint32_t)sizeof(PyAdamasStr);
    e->h.kind = (uint8_t)PYADAMAS_RC_STR;
    e->h.marked = (uint8_t)PYADAMAS_RC_UNTRACKED;
    e->h.pad = PA_PAD_SHARED_BASE;
    e->s.len = n;
    e->s.pub = pub;
    memcpy(e->c, p, (size_t)n);
    e->c[n] = '\0';
    e->s.data = e->c;
    e->s.chash = pa_str_hash_bytes(e->s.data, n);
    if (!rc_index_off) {
        if (rc_index_readonly) rc_index_put_leaf(&e->h);
        else rc_index_put(&e->h);
    }
}

static int env_eq(const char* s, int64_t n, char ch) {
    return (int)kernel_rt_core_str_env_match((const uint8_t*)(s ? s : ""), s ? n : 0,
                                             (int64_t)(unsigned char)ch);
}

static void static_strs_init(void) {
    for (int i = 0; i < 256; ++i) {
        char ch = (char)i;
        static_str_init(&char_tab[i], &ch, 1, i < 0x80 ? 1 : 0);
        pa_char_tab[i] = &char_tab[i].s;
    }
    static_str_init(&kw_true_s, "True", 4, 4);
    static_str_init(&kw_false_s, "False", 5, 5);
    static_str_init(&kw_none_s, "None", 4, 4);
    {
        const char* ic = getenv("PYADAMAS_STR_INT_CACHE");
        pa_str_int_cache_limit =
            (ic && env_eq(ic, (int64_t)strlen(ic), '0')) ? 0 : PA_INT_STR_CACHE_N;
    }
    {
        const char* e = getenv("PYADAMAS_JOIN_FLAT");
        if (e && env_eq(e, (int64_t)strlen(e), '0')) pa_rt_join_flat = 0;
        e = getenv("PYADAMAS_LIST_GROW32");
        if (e && env_eq(e, (int64_t)strlen(e), '0')) pa_rt_list_grow32 = 0;
        e = getenv("PYADAMAS_LIST_GROW64");
        if (e && env_eq(e, (int64_t)strlen(e), '0')) pa_rt_list_grow64 = 0;
        e = getenv("PYADAMAS_DEC_IMM4");
        if (e && env_eq(e, (int64_t)strlen(e), '0')) pa_rt_dec_imm4 = 0;
    }
    {
        const char* hf = getenv("PYADAMAS_STR_HASH_FUSE");
        pa_env_str_fused = (hf && env_eq(hf, (int64_t)strlen(hf), '1'));
    }
    pa_str_fast_mode_init();
    static_strs_ready = 1;
}

static void static_strs_ensure(void) {
    if (!static_strs_ready) static_strs_init();
}

void pa_static_strs_init(void) { static_strs_ensure(); }
MARK(pa_static_strs_init);

PyAdamasStr* pa_char_str(int64_t c) {
    static_strs_ensure();
    return &char_tab[(int)kernel_rt_core_str_char_index(c)].s;
}
MARK(pa_char_str);

PyAdamasStr* pa_cp_str(uint32_t cp) {
    if (cp < 0x80) return pa_char_str((int64_t)cp);
    if (cp < 0x10000) {
        PyAdamasStr* cached = __atomic_load_n(&cp_str_cache[cp], __ATOMIC_ACQUIRE);
        if (cached) return cached;
    }
    static atomic_flag lock = ATOMIC_FLAG_INIT;
    while (atomic_flag_test_and_set_explicit(&lock, memory_order_acquire)) {}
    PyAdamasStr* hit = cp < 0x10000 ? __atomic_load_n(&cp_str_cache[cp], __ATOMIC_RELAXED)
                                    : astral_str_lookup(cp);
    if (!hit) {
        char buf[4];
        int n = str_cp_encode(cp, buf);
        PyAdamasStaticStr* e = (PyAdamasStaticStr*)malloc(sizeof *e);
        if (!e) panic_c("out of memory");
        static_str_init(e, buf, n, 1);
        hit = &e->s;
        if (cp < 0x10000) __atomic_store_n(&cp_str_cache[cp], hit, __ATOMIC_RELEASE);
        else astral_str_insert(cp, hit);
    }
    atomic_flag_clear_explicit(&lock, memory_order_release);
    return hit;
}
MARK(pa_cp_str);

PyAdamasStr* pa_str_true(void) {
    static_strs_ensure();
    return &kw_true_s.s;
}
MARK(pa_str_true);

PyAdamasStr* pa_str_false(void) {
    static_strs_ensure();
    return &kw_false_s.s;
}
MARK(pa_str_false);

PyAdamasStr* pa_str_none(void) {
    static_strs_ensure();
    return &kw_none_s.s;
}
MARK(pa_str_none);

PyAdamasStr* pa_small_int_str(int64_t v) {
    int64_t slot = kernel_rt_core_str_small_slot(v);
    PyAdamasStr* hit = __atomic_load_n(&int_str_cache[slot], __ATOMIC_ACQUIRE);
    if (__builtin_expect(hit != NULL, 1)) return hit;
    while (atomic_flag_test_and_set_explicit(&int_str_lock, memory_order_acquire)) {}
    hit = __atomic_load_n(&int_str_cache[slot], __ATOMIC_RELAXED);
    if (!hit) {
        char buf[24];
        int64_t n = pa_i64_to_buf(buf, v);
        PyAdamasStaticStr* e = (PyAdamasStaticStr*)malloc(sizeof *e);
        if (!e) panic_c("out of memory");
        static_str_init(e, buf, n, n);
        hit = &e->s;
        __atomic_store_n(&int_str_cache[slot], hit, __ATOMIC_RELEASE);
    }
    atomic_flag_clear_explicit(&int_str_lock, memory_order_release);
    return hit;
}
MARK(pa_small_int_str);
