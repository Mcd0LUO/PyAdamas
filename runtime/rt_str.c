#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE 1 /* memmem */
#endif
#include "rt_internal.h"

/* Inline comparisons for n <= 8; delegate larger n to libc. */
static inline int sm_bytes_eq(const char* a, const char* b, int64_t n) {
    if (n <= 0) return 1;
    if (n <= 8) {
        for (int64_t i = 0; i < n; ++i)
            if (a[i] != b[i]) return 0;
        return 1;
    }
    return memcmp(a, b, (size_t)n) == 0;
}

/* Returns -1 / 0 / +1 (sign only, not raw memcmp delta). */
static inline int sm_bytes_cmp(const char* a, const char* b, int64_t n) {
    if (n <= 0) return 0;
    if (n <= 8) {
        for (int64_t i = 0; i < n; ++i) {
            unsigned char x = (unsigned char)a[i], y = (unsigned char)b[i];
            if (x != y) return x < y ? -1 : 1;
        }
        return 0;
    }
    return memcmp(a, b, (size_t)n);
}

/* Opt-in (PYADAMAS_STR_HASH_FUSE=1): compute chash while copying short (<=8B) concats. */
int pa_env_str_fused = 0;

/* Keep noinline so the default concat path stays slim without extra spills. */
static __attribute__((noinline)) PyAdamasStr* str_concat_fused(PyAdamasStr* s,
                                                               PyAdamasStr* a,
                                                               PyAdamasStr* b) {
    const int64_t alen = a->len, blen = b->len;
    const int64_t n = alen + blen;
    const char* ad = a->data;
    const char* bd = b->data;
    char* p = (char*)s->data;
    uint64_t h = 1469598103934665603ull;
    int64_t i = 0;
    for (; i < alen; ++i) {
        const unsigned char c = (unsigned char)ad[i];
        p[i] = (char)c;
        h = (h ^ c) * 1099511628211ull;
    }
    for (int64_t j = 0; j < blen; ++j, ++i) {
        const unsigned char c = (unsigned char)bd[j];
        p[i] = (char)c;
        h = (h ^ c) * 1099511628211ull;
    }
    p[n] = '\0';
    s->chash = pa_str_hash_final(h);
    s->pub = a->pub + b->pub;
    return s;
}

/* Concatenate str objects (pub adds in O(1)); fused short hashing is opt-in. */
PyAdamasStr* pa_str_concat(PyAdamasStr* a, PyAdamasStr* b) {
    const int64_t n = a->len + b->len;
    /* The tiny-copy path is independent of SSO capacity. Retain the
       opt-in fused hash path for 8-byte concatenations. */
    if (__builtin_expect(n < 8, 0)) {
        PyAdamasStr* ss = str_alloc_raw(n);
        char* sp = (char*)ss->data;
        const char* ad = a->data;
        const char* bd = b->data;
        int64_t k = 0;
        while (k < a->len) { sp[k] = ad[k]; ++k; }
        while (k < n) { sp[k] = bd[k - a->len]; ++k; }
        sp[n] = '\0';
        ss->pub = a->pub + b->pub;
        return ss;
    }
    PyAdamasStr* s = str_alloc_raw(n);
    if (__builtin_expect(pa_env_str_fused && n <= 8 && n > 0, 0))
        return str_concat_fused(s, a, b);
    char* p = (char*)s->data;
    memcpy(p, a->data, (size_t)a->len);
    memcpy(p + a->len, b->data, (size_t)b->len);
    return str_seal_n(s, a->pub + b->pub);
}

int64_t pa_ord(PyAdamasStr* s) {
    if (s->pub != 1)
        pa_raise_c("TypeError", "ord() expected a character, but string length differs");
    int n = 0;
    return (int64_t)str_cp_at(s, 0, &n);
}

PyAdamasStr* pa_chr(int64_t c) {
    /* Reject surrogates (U+D800..U+DFFF) with ValueError; UTF-8 cannot encode them. */
    if (c < 0 || c > 0x10FFFF || (c >= 0xD800 && c <= 0xDFFF))
        pa_raise_c("ValueError", "chr() arg not in range(0x110000)");
    return pa_cp_str((uint32_t)c);
}

int64_t pa_str_eq(PyAdamasStr* a, PyAdamasStr* b) {
    if (a == b) return 1;
    const int64_t n = a->len;
    if (n != b->len) return 0;
    if (n == 1) return a->data[0] == b->data[0];
    return sm_bytes_eq(a->data, b->data, n);
}

/* Three-way compare; UTF-8 byte order matches Unicode code-point order. */
int64_t pa_str_cmp(PyAdamasStr* a, PyAdamasStr* b) {
    int64_t n = a->len < b->len ? a->len : b->len;
    int c = sm_bytes_cmp(a->data, b->data, n);
    if (c != 0) return c < 0 ? -1 : 1;
    if (a->len == b->len) return 0;
    return a->len < b->len ? -1 : 1;
}

/* str.partition / rpartition -> 3-tuple (before, sep, after). */
PyAdamasList* pa_str_partition(PyAdamasStr* s, PyAdamasStr* sep, int64_t from_right) {
    if (!sep || sep->len == 0)
        pa_raise_c("ValueError", "empty separator");
    int64_t at = -1;
    if (from_right) {
        for (int64_t i = s->len - sep->len; i >= 0; --i) {
            if (memcmp(s->data + i, sep->data, (size_t)sep->len) == 0) {
                at = i;
                break;
            }
        }
    } else {
        at = pa_find_bytes(s->data, s->len, sep->data, sep->len, 0);
    }
    PyAdamasStr* a;
    PyAdamasStr* b;
    PyAdamasStr* c;
    if (at < 0) {
        if (from_right) {
            a = str_new("", 0);
            b = str_new("", 0);
            c = s;
        } else {
            a = s;
            b = str_new("", 0);
            c = str_new("", 0);
        }
    } else {
        a = str_new(s->data, at);
        b = sep;
        c = str_new(s->data + at + sep->len, s->len - at - sep->len);
    }
    /* Tuple owns one ref per slot (inputs may be reused directly). */
    pa_rc_inc(a);
    pa_rc_inc(b);
    pa_rc_inc(c);
    PyAdamasList* out = pa_tuple_new_filled(3, 1, (int64_t)(uintptr_t)a,
                                            (int64_t)(uintptr_t)b,
                                            (int64_t)(uintptr_t)c, 0);
    pa_rc_dec(a);
    pa_rc_dec(b);
    pa_rc_dec(c);
    return out;
}

/* Find pat[0..m) in base[from..n) using memchr on first byte then memcmp. */
int64_t pa_find_bytes(const char* base, int64_t n, const char* pat, int64_t m,
                        int64_t from) {
    if (m <= 0) return from <= n ? from : -1;
    if (from < 0) from = 0;
    int64_t last = n - m;
    if (from > last) return -1;
#if defined(__linux__)
    /* Avoid O(nm) worst case on long repetitive needles via memmem (binary-safe). */
    if (m >= 256) {
        const char* first = memchr(base + from, pat[0], (size_t)(last - from + 1));
        if (!first) return -1;
        const char* hit = memmem(first, (size_t)(n - (first - base)), pat, (size_t)m);
        return hit ? (int64_t)(hit - base) : -1;
    }
#endif
    int64_t i = from;
    while (i <= last) {
        const char* hit = (const char*)memchr(base + i, pat[0], (size_t)(last - i + 1));
        if (!hit) return -1;
        i = (int64_t)(hit - base);
        if (m == 1 || memcmp(hit, pat, (size_t)m) == 0) return i;
        ++i;
    }
    return -1;
}

/* No intern table; returns s with +1 ref (equality holds, identity not guaranteed). */
PyAdamasStr* pa_sys_intern(PyAdamasStr* s) {
    pa_rc_inc(s);
    return s;
}

/* Empty regions contain neither live descriptors nor owner references.
   Keep at most one bounded region per mutator; GC sweep can still free
   every active allocation directly. Do not mask stale accesses in ASan. */
static __thread PaTextArena* spare_text;
int pa_text_span_on, pa_region_on, pa_probe_reuse_on;

void pa_text_shutdown(void) {
    free(spare_text);
    spare_text = NULL;
}

void pa_text_release(PaTextArena* a) {
    if (!a) return;
#if !defined(__SANITIZE_ADDRESS__) && !defined(PYADAMAS_ALLOC_DEBUG)
    if (pa_region_on && !a->owner && a->capacity <= 65536 && !spare_text) {
        size_t cap = a->capacity;
        *a = (PaTextArena){.capacity=cap};
        spare_text = a;
        return;
    }
#endif
    free(a);
}

static __attribute__((cold,noinline)) PaTextArena* text_grow(PaTextArena* a, size_t need) {
    size_t cap = a ? a->capacity + a->capacity/2 : 4096;
    if (cap < need) cap = need;
    if (cap > UINT32_MAX) cap = UINT32_MAX;
    PaTextArena* b = realloc(a, sizeof(*b) + cap);
    if (!b) return NULL;
    if (!a) *b = (PaTextArena){0};
    b->capacity = cap;
    return b;
}

PaTextArena* pa_text_reserve(PaTextArena* a, size_t extra) {
    if (!a && spare_text && extra <= spare_text->capacity) {
        a = spare_text;
        spare_text = NULL;
        return a;
    }
    size_t used = a ? a->used : 0;
    if (extra > UINT32_MAX - used) return NULL;
    if (a && used + extra <= a->capacity) return a;
    return text_grow(a, used + extra);
}
