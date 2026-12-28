#define PA_RC_NO_INLINE
#include "rt_internal.h"
#include "rt_rc_internal.h"
#include "rt_core_internal.h"
#include <stdatomic.h>

/* UTF-8 helpers: count non-continuation bytes ((b & 0xC0) != 0x80) so invalid
   byte sequences stay bounded and non-negative. */
/* Fast 8-byte ASCII check before falling back to byte-by-byte scanning. */
int64_t str_count_cp(const char* p, int64_t n) {
    int64_t k = 0;
    int64_t i = 0;
    while (i + 8 <= n) {
        uint64_t w;
        memcpy(&w, p + i, sizeof w);
        if (w & 0x8080808080808080ULL) break;   /* Non-ASCII byte found; fall back to scalar loop. */
        k += 8;
        i += 8;
    }
    for (; i < n; ++i)
        if (((unsigned char)p[i] & 0xC0) != 0x80) ++k;
    return k;
}

/* Return UTF-8 sequence length for lead byte b; invalid lead bytes count as 1. */
int str_seq_len(unsigned char b) {
    if (b < 0x80) return 1;
    if ((b & 0xE0) == 0xC0) return 2;
    if ((b & 0xF0) == 0xE0) return 3;
    if ((b & 0xF8) == 0xF0) return 4;
    return 1;
}

/* Lazy codepoint-to-byte index lives in runtime/rt_str.c; str_cp_index_free stays here for release. */

uint32_t str_cp_at(const PyAdamasStr* s, int64_t off, int* plen) {
    const unsigned char* p = (const unsigned char*)s->data + off;
    unsigned char b = p[0];
    int n = str_seq_len(b);
    int64_t remain = s->len - off;
    if (n > remain) n = (int)(remain > 0 ? remain : 1);
    uint32_t cp;
    switch (n) {
        case 2: cp = ((uint32_t)(b & 0x1F) << 6) | (uint32_t)(p[1] & 0x3F); break;
        case 3:
            cp = ((uint32_t)(b & 0x0F) << 12) | ((uint32_t)(p[1] & 0x3F) << 6) |
                 (uint32_t)(p[2] & 0x3F);
            break;
        case 4:
            cp = ((uint32_t)(b & 0x07) << 18) | ((uint32_t)(p[1] & 0x3F) << 12) |
                 ((uint32_t)(p[2] & 0x3F) << 6) | (uint32_t)(p[3] & 0x3F);
            break;
        default: cp = b; n = 1; break;
    }
    if (plen) *plen = n;
    return cp;
}

/* Step back from byte offset off to the start of the previous codepoint. */
int64_t str_prev_cp(const PyAdamasStr* s, int64_t off) {
    if (off <= 0) return 0;
    int64_t b = off - 1;
    while (b > 0 && ((unsigned char)s->data[b] & 0xC0) == 0x80) --b;
    return b;
}

int str_cp_bytes(uint32_t cp) {
    if (cp < 0x80) return 1;
    if (cp < 0x800) return 2;
    if (cp < 0x10000) return 3;
    return 4;
}

int str_cp_encode(uint32_t cp, char* out) {
    if (cp < 0x80) {
        out[0] = (char)cp;
        return 1;
    }
    if (cp < 0x800) {
        out[0] = (char)(0xC0 | (cp >> 6));
        out[1] = (char)(0x80 | (cp & 0x3F));
        return 2;
    }
    if (cp < 0x10000) {
        out[0] = (char)(0xE0 | (cp >> 12));
        out[1] = (char)(0x80 | ((cp >> 6) & 0x3F));
        out[2] = (char)(0x80 | (cp & 0x3F));
        return 3;
    }
    out[0] = (char)(0xF0 | (cp >> 18));
    out[1] = (char)(0x80 | ((cp >> 12) & 0x3F));
    out[2] = (char)(0x80 | ((cp >> 6) & 0x3F));
    out[3] = (char)(0x80 | (cp & 0x3F));
    return 4;
}

PyAdamasStr* str_seal(PyAdamasStr* s) {
    s->pub = str_count_cp(s->data, s->len);
    return s;
}

PyAdamasStr* str_seal_n(PyAdamasStr* s, int64_t pub) {
    if (pub < 0 || pub > s->len) panic_c("string seal: bad codepoint count");
    s->pub = pub;
    return s;
}

PyAdamasStr* str_new(const char* p, int64_t len) {
    PyAdamasStr* s = str_alloc_raw(len);
    memcpy((char*)s->data, p, (size_t)len);
    return str_seal(s);
}

PyAdamasStr* str_new_bytes(const char* p, int64_t len) {
    PyAdamasStr* s = str_alloc_raw(len);
    memcpy((char*)s->data, p, (size_t)len);
    s->pub = len;
    return s;
}

PyAdamasStr* str_new_ascii(const char* p, int64_t len) {
    PyAdamasStr* s = str_alloc_raw(len);
    memcpy((char*)s->data, p, (size_t)len);
    s->pub = len;
    return s;
}

PyAdamasStr* pa_str_from_cstr(const char* p) {
    if (!p) p = "";
    return str_new(p, (int64_t)strlen(p));
}

PyAdamasStr* pa_str_from_cstr_opt(const char* p) {
    if (!p) return NULL;
    return str_new(p, (int64_t)strlen(p));
}

/* Immortal interned single-byte strings and "True"/"False"/"None", registered in RC index. */
typedef struct {
    PyAdamasRc h;
    PyAdamasStr s;
    char c[8];
} PyAdamasStaticStr;

static PyAdamasStaticStr char_tab[256];
static PyAdamasStaticStr kw_true_s, kw_false_s, kw_none_s;
static int static_strs_ready;

/* Payload pointers for 256 single-byte entries, initialized by pa_static_strs_init in main prologue. */
PyAdamasStr* pa_char_tab[256];

/* Lazy immortal intern table for BMP single-codepoint strings (0x80..0xFFFF). */
static PyAdamasStr* cp_str_cache[0x10000];

/* Lazy immortal intern table for astral codepoints (>= 0x10000).
   Required by compiler contract: all single-codepoint lookups return immortal strings. */
typedef struct {
    uint32_t cp1;  /* codepoint + 1; 0 = empty slot */
    PyAdamasStr* s;
} PaAstralStrSlot;
static PaAstralStrSlot* astral_str_tab;
static uint32_t astral_str_cap;  /* Power of two. */
static uint32_t astral_str_cnt;

static uint32_t astral_str_hash(uint32_t cp) {
    cp ^= cp >> 16;
    cp *= 0x7feb352du;
    cp ^= cp >> 15;
    return cp;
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

/* Lazy immortal decimal-string cache for |v| < PA_INT_STR_CACHE_N (PYADAMAS_STR_INT_CACHE=0 disables). */
#define PA_INT_STR_CACHE_N 1000
static PyAdamasStr* int_str_cache[2 * PA_INT_STR_CACHE_N - 1];
static atomic_flag int_str_lock = ATOMIC_FLAG_INIT;
int64_t pa_str_int_cache_limit;
/* Runtime fast-path toggles initialized once in static_strs_init (0 disables). */
int pa_rt_join_flat = 1;    /* PYADAMAS_JOIN_FLAT=0 disables single-pass byte join. */
int pa_rt_list_grow32 = 1;  /* PYADAMAS_LIST_GROW32=0 disables jumping from 8 to 32 slots. */
/* PYADAMAS_LIST_GROW64=0 disables jumping from 8 to 64 slots. */
int pa_rt_list_grow64 = 1;
int pa_rt_dec_imm4 = 1;     /* PYADAMAS_DEC_IMM4=0 disables 4-element immortal fast scan. */

static void static_str_init(PyAdamasStaticStr* e, const char* p, int64_t n, int64_t pub) {
    e->h.next = NULL;
    e->h.prev = NULL;
    e->h.rc = PYADAMAS_RC_IMMORTAL;
    e->h.size = (uint32_t)sizeof(PyAdamasStr);
    e->h.kind = (uint8_t)PYADAMAS_RC_STR;
    e->h.marked = (uint8_t)PYADAMAS_RC_UNTRACKED;
    e->h.pad = PA_PAD_SHARED_BASE;  /* Immortal static strings are visible to every M. */
    e->s.len = n;
    e->s.pub = pub;
    memcpy(e->c, p, (size_t)n);
    e->c[n] = '\0';
    e->s.data = e->c;
    /* Static storage is immutable once published; precompute even for malloc-backed entries. */
    e->s.chash = pa_str_hash_bytes(e->s.data, n);
    if (!rc_index_off) {
        /* Register static strings even in readonly mode so unknown probes distinguish str from int. */
        if (rc_index_readonly) rc_index_put_leaf(&e->h);
        else rc_index_put(&e->h);
    }
}

static void static_strs_init(void) {
    /* 0x80..0xFF are initialized as slots for deterministic pa_char_str indexing; valid str codepoints use pa_cp_str. */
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
            (ic && ic[0] == '0' && ic[1] == '\0') ? 0 : PA_INT_STR_CACHE_N;
    }
    {
        const char* e = getenv("PYADAMAS_JOIN_FLAT");
        if (e && e[0] == '0' && e[1] == '\0') pa_rt_join_flat = 0;
        e = getenv("PYADAMAS_LIST_GROW32");
        if (e && e[0] == '0' && e[1] == '\0') pa_rt_list_grow32 = 0;
        e = getenv("PYADAMAS_LIST_GROW64");
        if (e && e[0] == '0' && e[1] == '\0') pa_rt_list_grow64 = 0;
        e = getenv("PYADAMAS_DEC_IMM4");
        if (e && e[0] == '0' && e[1] == '\0') pa_rt_dec_imm4 = 0;
    }
    {
        const char* hf = getenv("PYADAMAS_STR_HASH_FUSE");
        pa_env_str_fused = (hf && hf[0] == '1' && hf[1] == '\0');
    }
    /* Must run after pa_disable_unknown_index in the main prologue. */
    pa_str_fast_mode_init();
    static_strs_ready = 1;
}

static void static_strs_ensure(void) {
    if (!static_strs_ready) static_strs_init();
}

void pa_static_strs_init(void) { static_strs_ensure(); }

/* Non-ASCII codepoints must go through pa_cp_str. */
PyAdamasStr* pa_char_str(int64_t c) {
    static_strs_ensure();
    return &char_tab[(int)(c & 0xff)].s;
}

PyAdamasStr* pa_cp_str(uint32_t cp) {
    if (cp < 0x80) return pa_char_str((int64_t)cp);
    if (cp < 0x10000) {
        PyAdamasStr* cached = __atomic_load_n(&cp_str_cache[cp], __ATOMIC_ACQUIRE);
        if (cached) return cached;
    }
    /* Serialize registration and all astral probes: rehash frees the old table. */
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

PyAdamasStr* pa_str_true(void) {
    static_strs_ensure();
    return &kw_true_s.s;
}

PyAdamasStr* pa_str_false(void) {
    static_strs_ensure();
    return &kw_false_s.s;
}

PyAdamasStr* pa_str_none(void) {
    static_strs_ensure();
    return &kw_none_s.s;
}

/* Returns an immortal string (inc/dec and temp stack skip it). */
PyAdamasStr* pa_small_int_str(int64_t v) {
    int64_t slot = v >= 0 ? v : PA_INT_STR_CACHE_N + (-v - 1);
    PyAdamasStr* hit = __atomic_load_n(&int_str_cache[slot], __ATOMIC_ACQUIRE);
    if (__builtin_expect(hit != NULL, 1)) return hit;
    /* Register exactly one immortal string per slot. The index must already
       contain the object when a different M first observes the pointer. */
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
