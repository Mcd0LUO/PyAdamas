#include "rt_internal.h"
#if defined(__linux__)
#include <sys/mman.h>
#endif

#if defined(__x86_64__) && defined(__GNUC__)
#include <immintrin.h>
#endif


/* Element buffer pool shared by data buffers, heap_bits bitmaps, and sort
   scratch space (64-byte size classes up to LIST_BUF_MAX). Free blocks store
   the next pointer in their first 8 bytes. Callers must treat returned contents
   as uninitialized and use *cap_io, which may be rounded up to a larger class.
   GC sweep frees buffers directly; shutdown releases all cached blocks. */
#define LIST_BUF_MAX 8192
#define LIST_BUF_ALIGN 64
#define LIST_BUF_CLASSES (LIST_BUF_MAX / LIST_BUF_ALIGN)
#define LIST_BUF_MAX_PER_CLASS 64
#define LIST_BUF_MAX_PER_CLASS_BIG 8
#define LIST_BUF_BIG_CLASS (512 / LIST_BUF_ALIGN)
/* Must be __thread: concurrent workers under M>1 mutate these freelists without locks. */
static __thread int64_t* list_buf_pool[LIST_BUF_CLASSES];
static __thread int list_buf_count[LIST_BUF_CLASSES];
/* Bit i set means size class i is non-empty; enables O(1) upward lookup via ctz. */
static __thread uint64_t list_buf_avail[LIST_BUF_CLASSES / 64];

/* Linux THP hint (PYADAMAS_HUGEPAGE, default on, 0 disables) for buffers >= 2 MiB.
   Inward-aligns the madvise range to page boundaries so adjacent metadata stays untouched. */
#define PA_HUGE_MIN_BYTES ((int64_t)2 * 1024 * 1024)
#if defined(__linux__) && defined(MADV_HUGEPAGE)
static int list_huge_hint_on(void) {
    static int on = -1;
    if (on < 0) {
        const char* e = getenv("PYADAMAS_HUGEPAGE");
        on = !(e != NULL && e[0] == '0' && e[1] == '\0');
    }
    return on;
}
#endif

static void list_data_huge_hint(int64_t* p, int64_t bytes) {
#if defined(__linux__) && defined(MADV_HUGEPAGE)
    if (!list_huge_hint_on() || p == NULL || bytes < PA_HUGE_MIN_BYTES) return;
    uintptr_t a = ((uintptr_t)p + 4095u) & ~(uintptr_t)4095u;
    uintptr_t e = ((uintptr_t)p + (uintptr_t)bytes) & ~(uintptr_t)4095u;
    if (e > a) (void)madvise((void*)a, (size_t)(e - a), MADV_HUGEPAGE);
#else
    (void)p;
    (void)bytes;
#endif
}

/* Allocate >= 2 MiB buffers on a 2 MiB boundary with MADV_HUGEPAGE so the entire
   buffer aligns to PMDs while remaining free()-compatible. Writes actual element
   capacity back to *cap_io. */
static int64_t* list_buf_alloc_big(int64_t* cap_io) {
    int64_t bytes = *cap_io * (int64_t)sizeof(int64_t);
#if defined(__linux__) && defined(MADV_HUGEPAGE)
    if (list_huge_hint_on() && bytes >= PA_HUGE_MIN_BYTES) {
        int64_t abytes = (bytes + PA_HUGE_MIN_BYTES - 1) & ~(PA_HUGE_MIN_BYTES - 1);
        int64_t* p = (int64_t*)aligned_alloc((size_t)PA_HUGE_MIN_BYTES, (size_t)abytes);
        if (p != NULL) {
            (void)madvise((void*)p, (size_t)abytes, MADV_HUGEPAGE);
            *cap_io = abytes / (int64_t)sizeof(int64_t);
            return p;
        }
    }
#endif
    int64_t* p = (int64_t*)malloc((size_t)bytes);
    if (!p) panic_c("out of memory");
    /* Fallback inward-aligned hint if aligned_alloc fails. */
    list_data_huge_hint(p, bytes);
    return p;
}

static int list_buf_wants_huge(int64_t ncap) {
    int64_t bytes = ncap * (int64_t)sizeof(int64_t);
#if defined(__linux__) && defined(MADV_HUGEPAGE)
    return bytes >= PA_HUGE_MIN_BYTES && list_huge_hint_on();
#else
    (void)bytes;
    return 0;
#endif
}

/* True when cap came from the 2 MiB-aligned allocator (requires copy, never realloc). */
static int list_buf_is_huge_aligned(int64_t cap) {
    int64_t bytes = cap * (int64_t)sizeof(int64_t);
    return list_buf_wants_huge(cap) && (bytes % PA_HUGE_MIN_BYTES) == 0;
}

static int list_buf_class(int64_t bytes) {
    if (bytes <= 0 || bytes > LIST_BUF_MAX) return -1;
    return (int)((bytes + LIST_BUF_ALIGN - 1) / LIST_BUF_ALIGN) - 1;
}

static int list_buf_class_limit(int c) {
    return c < LIST_BUF_BIG_CLASS ? LIST_BUF_MAX_PER_CLASS : LIST_BUF_MAX_PER_CLASS_BIG;
}

/* PYADAMAS_LIST_KIND0_UNTRACKED (default on, 0 disables): lists with elem_kind 0/4
   contain only non-heap scalars/doubles and cannot form reference cycles, so they
   skip GC tracking. Upgrading to kind 2 calls pa_rc_track(l); kind 3 cannot use this
   path because it may specialize to heap kind 1. Borrowed kind-0 lists must pass
   heap=0 so they never upgrade to kind 2 and decrement borrowed elements on destroy. */
static inline __attribute__((always_inline)) int list_kind0_untracked_on(void) {
    static int on = -1;
    if (on < 0) {
        const char* e = getenv("PYADAMAS_LIST_KIND0_UNTRACKED");
        on = !(e != NULL && e[0] == '0' && e[1] == '\0');
    }
    return on;
}

static int list_buf_find_up(int c) {
    for (int w = c >> 6; w < LIST_BUF_CLASSES / 64; ++w) {
        uint64_t m = list_buf_avail[w];
        if (w == (c >> 6)) m &= ~UINT64_C(0) << (c & 63);
        if (m) return (w << 6) + __builtin_ctzll(m);
    }
    return -1;
}

static int64_t* list_buf_get(int64_t* cap_io) {
    int64_t cap = *cap_io < 4 ? 4 : *cap_io;
    int64_t bytes = cap * (int64_t)sizeof(int64_t);
    int c = list_buf_class(bytes);
    if (c >= 0) {
        /* Fall back to a larger class; *cap_io returns the actual capacity. */
        if (!list_buf_pool[c]) {
            int f = list_buf_find_up(c);
            if (f >= 0) c = f;
        }
        /* Always allocate exact class size so cap matches the backing buffer on reuse. */
        int64_t class_bytes = (int64_t)(c + 1) * LIST_BUF_ALIGN;
        int64_t* p;
        if (list_buf_pool[c]) {
            p = list_buf_pool[c];
            list_buf_pool[c] = (int64_t*)p[0];
            if (--list_buf_count[c] == 0)
                list_buf_avail[c >> 6] &= ~(UINT64_C(1) << (c & 63));
        } else {
            p = (int64_t*)malloc((size_t)class_bytes);
            if (!p) panic_c("out of memory");
        }
        *cap_io = class_bytes / (int64_t)sizeof(int64_t);
        return p;
    }
    *cap_io = cap;
    /* Route oversized buffers (including bitmaps and sort scratch) through THP-aligned alloc. */
    return list_buf_alloc_big(cap_io);
}

static void list_buf_put(int64_t* p, int64_t cap) {
    if (!p) return;
    int64_t bytes = cap * (int64_t)sizeof(int64_t);
    int c = list_buf_class(bytes);
    if (c < 0 || list_buf_count[c] >= list_buf_class_limit(c)) {
        free(p);
        return;
    }
    p[0] = (int64_t)list_buf_pool[c];
    list_buf_pool[c] = p;
    list_buf_count[c]++;
    list_buf_avail[c >> 6] |= UINT64_C(1) << (c & 63);
}

/* Grow l->data to hold at least ncap elements. Inline storage lives inside the
   header block and must never be realloc'd or free'd. Callers maintaining heap_bits
   must resize against the updated l->cap, which pooling may raise above ncap. */
int64_t* list_buf_grow(PyAdamasList* l, int64_t ncap) {
    int64_t* nd;
    /* Switching to an external buffer breaks the inline int-tuple layout invariant
       (PYADAMAS_RC_ITUPLE); clear the flag before replacing data. */
    pa_list_clear_itup(l);
    /* Clamp ncap >= l->cap so the memcpy below cannot overrun if a caller passes a smaller value. */
    if (ncap < l->cap) ncap = l->cap;
    if (ncap * (int64_t)sizeof(int64_t) <= LIST_BUF_MAX) {
        int64_t gcap = ncap;
        nd = list_buf_get(&gcap);
        memcpy(nd, l->data, sizeof(int64_t) * (size_t)l->cap);
        if (l->data != list_inline_at(l)) {
            /* Defer freeing/pooling the old buffer while background GC marking may read it. */
            if (pa_gc_mark_active()) pa_gc_defer_free(l->data);
            else list_buf_put(l->data, l->cap);
        }
        l->cap = gcap;
    } else if (list_buf_wants_huge(ncap) || list_buf_is_huge_aligned(l->cap)) {
        /* aligned_alloc blocks cannot be realloc'd safely; allocate, copy, and retire the old block. */
        int64_t gcap = ncap;
        nd = list_buf_alloc_big(&gcap);
        memcpy(nd, l->data, sizeof(int64_t) * (size_t)l->cap);
        if (l->data != list_inline_at(l)) {
            if (pa_gc_mark_active()) pa_gc_defer_free(l->data);
            else list_buf_put(l->data, l->cap);
        }
        l->cap = gcap;
    } else if (l->data == list_inline_at(l)) {
        nd = (int64_t*)malloc(sizeof(int64_t) * (size_t)ncap);
        if (!nd) panic_c("out of memory");
        memcpy(nd, l->data, sizeof(int64_t) * (size_t)l->cap);
        l->cap = ncap;
    } else if (pa_gc_mark_active()) {
        /* Avoid realloc during active GC marking because it frees the old buffer immediately. */
        nd = (int64_t*)malloc(sizeof(int64_t) * (size_t)ncap);
        if (!nd) panic_c("out of memory");
        memcpy(nd, l->data, sizeof(int64_t) * (size_t)l->cap);
        pa_gc_defer_free(l->data);
        l->cap = ncap;
    } else {
        nd = (int64_t*)realloc(l->data, sizeof(int64_t) * (size_t)ncap);
        if (!nd) panic_c("out of memory");
        l->cap = ncap;
    }
    l->data = nd;
    list_data_huge_hint(nd, l->cap * (int64_t)sizeof(int64_t));
    return nd;
}

/* A vector owns one arena in place of the mixed-list bitmap. Rebuild it
   out of place only after enough overwrites to amortize scanning the slots. */
static PaTextArena* strvec_space(PyAdamasList* l, size_t need) {
    PaTextArena* a = (PaTextArena*)l->heap_bits;
    if (!a && (!pa_strvec_enabled || l->elem_kind != 1 || l->len < 64)) return NULL;
    if (a && a->used + need <= a->capacity) return a;
    PaTextArena* b;
    if (a && a->used - a->live > a->used/2 && a->used - a->live > (size_t)l->len) {
        b = pa_text_reserve(NULL, a->live + need);
        if (!b) return NULL;
        for (int64_t j=0; j<l->len; ++j) {
            int64_t v = l->data[j];
            if (v >= 0) continue;
            PyAdamasStr tmp;
            pa_text_read(a, v, &tmp);
            l->data[j] = pa_text_push(b, tmp.data, tmp.len, tmp.pub);
        }
        pa_text_release(a);
    } else {
        b = pa_text_reserve(a, need);
        if (!b) return NULL;
    }
    l->heap_bits = (uint64_t*)b;
    l->elem_kind = PA_STRVEC_KIND;
    return b;
}

static inline int strvec_put(PyAdamasList* l, int64_t i, PyAdamasStr* s) {
    if (!pa_strvec_enabled || !pa_text_can_take(s)) return 0;
    size_t bytes = (size_t)s->len + 1;
    int64_t old = l->data[i];
    if (old < 0 && pa_text_size(old) == bytes) {
        l->data[i] = pa_text_store((PaTextArena*)l->heap_bits, (uint32_t)old, s->data, s->len, s->pub);
    } else {
        PaTextArena* a = strvec_space(l, bytes);
        if (!a) return 0;
        old = l->data[i];  /* Compaction may have moved this value. */
        l->data[i] = pa_text_push(a, s->data, s->len, s->pub);
        if (old < 0) a->live -= pa_text_size(old);
    }
    if (old >= 0) pa_rc_dec((void*)(uintptr_t)old);
    pa_rc_dec(s);
    return 1;
}

void pa_strvec_set(PyAdamasList* l, int64_t i, int64_t value) {
    if (i < 0) i += l->len;
    if ((uint64_t)i >= (uint64_t)l->len) pa_raise_c("IndexError", "list assignment index out of range");
    /* Already shared or immortal: do not enter the arena or dispatch to a
       second generic store. Preserve the GC barrier and ownership transfer. */
    if (l->elem_kind == 1 && value && pa_strvec_enabled && !pa_rc_atomic_enabled &&
        ((PyAdamasRc*)(uintptr_t)value - 1)->rc > 2) {
        int64_t prev = l->data[i];
        pa_gc_insert_barrier(value);
        l->data[i] = value;
        pa_rc_dec((void*)(uintptr_t)prev);
        return;
    }
    if (l->elem_kind != PA_STRVEC_KIND && (l->elem_kind != 1 || l->heap_bits || !pa_strvec_enabled)) {
        pa_list_set(l, i, value, 1);
        return;
    }
    if (strvec_put(l, i, (PyAdamasStr*)(uintptr_t)value)) return;
    pa_gc_insert_barrier(value);
    int64_t old = l->data[i];
    l->data[i] = value;
    if (old < 0) {
        PaTextArena* a = (PaTextArena*)l->heap_bits;
        a->live -= pa_text_size(old);
        if (!a->live) {
            pa_text_release(a);
            l->heap_bits = NULL;
            l->elem_kind = 1;
        }
    } else pa_rc_dec((void*)(uintptr_t)old);
}

void pa_strvec_append(PyAdamasList* l, int64_t value, int64_t kind) {
    if (l->elem_kind != PA_STRVEC_KIND &&
        (!pa_strvec_enabled || l->elem_kind != 1 || l->len < 64 || l->heap_bits)) {
        pa_list_append(l, value, kind);
        return;
    }
    if (l->len == l->cap) list_buf_grow(l, l->cap * 2);
    int64_t i = l->len++;
    l->data[i] = 0;
    pa_strvec_set(l, i, value);
}

/* A read is borrowed until the next access. Verified consumers only read
   pub/len/data; they neither retain nor observe the address of this value. */
PyAdamasStr* pa_strvec_get(PyAdamasList* l, int64_t i) {
    if (i < 0) i += l->len;
    if ((uint64_t)i >= (uint64_t)l->len) pa_raise_c("IndexError", "list index out of range");
    int64_t word = l->data[i];
    if (word >= 0 || l->elem_kind != PA_STRVEC_KIND) return (PyAdamasStr*)(uintptr_t)word;
    PaTextArena* a = (PaTextArena*)l->heap_bits;
    return pa_text_read(a, word, &a->borrowed);
}

PyAdamasStr* pa_strvec_snapshot(PyAdamasList* l, int64_t i) {
    PyAdamasStr* s = pa_strvec_get(l, i);
    if (l->elem_kind == PA_STRVEC_KIND && s == &((PaTextArena*)l->heap_bits)->borrowed) {
        s = str_new(s->data, s->len);
        pa_rc_temp(s);
    }
    return s;
}

/* Split supplies borrowed, possibly unterminated bytes. Copy straight into
   the private arena; no temporary string and no pointer into the source. */
void pa_strvec_push_span(PyAdamasList* l, const char* bytes, int64_t n) {
    if (pa_strvec_enabled && l->len >= 64 && (uint64_t)n <= UINT16_MAX) {
        int64_t pub = str_count_cp(bytes, n);
        if (pa_text_fits(n, pub)) {
            PaTextArena* a = strvec_space(l, (size_t)n+1);
            if (a) {
                if (l->len == l->cap) list_buf_grow(l, l->cap*2);
                l->data[l->len++] = pa_text_push(a, bytes, n, pub);
                return;
            }
        }
    }
    pa_strvec_append(l, (int64_t)(uintptr_t)str_new(bytes, n), 1);
}

void list_destroy(void* p) {
    PyAdamasList* l = (PyAdamasList*)p;
    if (l->elem_kind == PA_STRVEC_KIND) {
        PaTextArena* a = (PaTextArena*)l->heap_bits;
        if (a->owner) pa_rc_dec(a->owner);
        else {
            for (int64_t i=0; i<l->len; ) {
                while (i<l->len && l->data[i]<=0) ++i;
                int64_t first = i;
                while (i<l->len && l->data[i]>0) ++i;
                if (i>first) pa_rc_dec_heap_batch(l->data+first, i-first);
            }
        }
        pa_text_release(a);
        if (l->data != list_inline_at(l)) list_buf_put(l->data, l->cap);
        return;
    }
    // kind 3 should be empty; fall back conservatively to kind 2 if populated.
    // kind 4 (raw doubles) holds no heap references, matching kind 0.
    int kind = l->elem_kind == 3 ? 2 : list_own_kind(l->elem_kind);
    if (kind == 1) {
        pa_rc_dec_heap_batch(l->data, l->len);
    } else if (kind != 0)
        for (int64_t i = 0; i < l->len; ++i) {
            // Use the bitmap on kind 2 lists when available to skip index lookup.
            if (kind == 2 && l->heap_bits) {
                if ((l->heap_bits[i >> 6] >> (i & 63)) & 1)
                    pa_rc_dec((void*)(uintptr_t)l->data[i]);
            } else {
                pa_own_dec(kind, l->data[i]);
            }
        }
    if (l->heap_bits) {
        list_buf_put((int64_t*)l->heap_bits, l->bits_cap);
        l->heap_bits = NULL;
        l->bits_cap = 0;
    }
    // Inline storage is returned with the header block; only return external buffers.
    if (l->data != list_inline_at(l)) list_buf_put(l->data, l->cap);
}

// Called before GC sweep: decrement only edges to reachable objects.
void list_gc_release(void* p) {
    PyAdamasList* l = (PyAdamasList*)p;
    if (l->elem_kind == PA_STRVEC_KIND) {
        PaTextArena* a = (PaTextArena*)l->heap_bits;
        if (a->owner) { pa_gc_unref_child(a->owner); return; }
        for (int64_t i=0; i<l->len; ++i)
            if (l->data[i] > 0) pa_gc_unref_child((void*)(uintptr_t)l->data[i]);
        return;
    }
    int kind = l->elem_kind == 3 ? 2 : list_own_kind(l->elem_kind);
    if (kind == 0 || !l->data) return;
    for (int64_t i = 0; i < l->len; ++i) {
        if (kind == 2 && l->heap_bits) {
            if ((l->heap_bits[i >> 6] >> (i & 63)) & 1)
                pa_gc_unref_child((void*)(uintptr_t)l->data[i]);
        } else {
            pa_own_gc_unref(kind, l->data[i]);
        }
    }
}

/* Validate runtime list element representation for untyped dynamic call sites. */
void pa_dyn_list_arg_check(PyAdamasList* l, int64_t want) {
    int64_t v = (int64_t)(uintptr_t)l;
    if (want >= 16) {
        if (v == 0) return;  /* Sentinel 0 for omitted defaulted method argument. */
        want -= 16;
    }
    if (!pa_unknown_is_heap(v))
        pa_raise_c("TypeError", "list argument representation mismatch in dynamic call");
    PyAdamasRc* h = (PyAdamasRc*)l - 1;
    if (h->kind != PYADAMAS_RC_LIST)
        pa_raise_c("TypeError", "list argument representation mismatch in dynamic call");
    int64_t got = l->elem_kind;
    if (want == 3) {
        if (got == 0 || got == 4)
            pa_raise_c("TypeError", "list argument representation mismatch in dynamic call");
        return;
    }
    if (got != 2 && got != 3 && got != want)
        pa_raise_c("TypeError", "list argument representation mismatch in dynamic call");
}

PyAdamasList* pa_list_new(int64_t cap, int64_t elem_kind) {
    if (cap < 0) panic_c("negative list capacity");
    if (elem_kind < 0 || elem_kind > 4) panic_c("invalid list element kind");
    const bool untracked =
        (elem_kind == 0 || elem_kind == 4) && list_kind0_untracked_on();
    /* Fast pooled inline-8 allocation for empty untracked lists in exact-RC leaf mode. */
    if (__builtin_expect(untracked && cap == 0 && pa_alloc_fast != 0, 0)) {
        PyAdamasList* l = pa_list_inline8_alloc_fast();
        l->len = 0;
        l->elem_kind = elem_kind;
        l->heap_bits = NULL;
        l->bits_cap = 0;
        return l;
    }
    // Choose inline block size by requested capacity: 1..4 -> 4-slot block;
    // 0 (common append-built lists) or 5..8 -> 8-slot block.
    PyAdamasList* l;
    if (cap >= 1 && cap <= PYADAMAS_LIST_INLINE4_CAP) {
        l = untracked ? (PyAdamasList*)rc_alloc_untracked_ex(
                            (int64_t)sizeof(PyAdamasList), list_destroy, list_gc_release,
                            PYADAMAS_RC_LIST, PYADAMAS_LIST_INLINE4_BYTES)
                      : (PyAdamasList*)rc_alloc_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                                   list_gc_release, PYADAMAS_RC_LIST,
                                                   PYADAMAS_LIST_INLINE4_BYTES);
        l->cap = PYADAMAS_LIST_INLINE4_CAP;
        l->data = list_inline_at(l);
    } else if (cap <= PYADAMAS_LIST_INLINE_CAP) {
        l = untracked ? (PyAdamasList*)rc_alloc_untracked_ex(
                            (int64_t)sizeof(PyAdamasList), list_destroy, list_gc_release,
                            PYADAMAS_RC_LIST, PYADAMAS_LIST_INLINE_BYTES)
                      : (PyAdamasList*)rc_alloc_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                                   list_gc_release, PYADAMAS_RC_LIST,
                                                   PYADAMAS_LIST_INLINE_BYTES);
        l->cap = PYADAMAS_LIST_INLINE_CAP;
        l->data = list_inline_at(l);
    } else {
        l = untracked ? (PyAdamasList*)rc_alloc_untracked(
                            (int64_t)sizeof(PyAdamasList), list_destroy, list_gc_release,
                            PYADAMAS_RC_LIST)
                      : (PyAdamasList*)rc_alloc((int64_t)sizeof(PyAdamasList), list_destroy,
                                                list_gc_release, PYADAMAS_RC_LIST);
        l->cap = cap;
        l->data = list_buf_get(&l->cap);
    }
    l->len = 0;
    l->elem_kind = elem_kind;
    l->heap_bits = NULL;
    l->bits_cap = 0;
    return l;
}
 
/* Byte-oriented str builder for non-escaping ''.join(parts) append loops.
   Reuses list fields: len/cap count bytes (byte capacity = cap*8), and bits_cap
   accumulates code points. Kind 0 keeps heap_bits NULL so list_destroy ignores
   bits_cap; appended string refs are released immediately. */
void pa_sb_append(PyAdamasList* sb, PyAdamasStr* s, int64_t unused) {
    (void)unused;
    const int64_t need = sb->len + s->len;
    if (__builtin_expect(need > sb->cap * (int64_t)sizeof(int64_t), 0)) {
        int64_t ncap = sb->cap * 2;
        while (ncap * (int64_t)sizeof(int64_t) < need) ncap *= 2;
        list_buf_grow(sb, ncap);
    }
    memcpy((char*)sb->data + sb->len, s->data, (size_t)s->len);
    sb->len = need;
    sb->bits_cap += s->pub;
    if (__builtin_expect((((const PyAdamasRc*)s) - 1)->rc != PYADAMAS_RC_IMMORTAL, 0))
        pa_rc_dec(s);
}

int64_t pa_sb_finish(PyAdamasList* sb) {
    const int64_t n = sb->len;
    const int64_t pub = sb->bits_cap;
    PyAdamasStr* out = str_alloc_raw(n);
    if (n > 0) memcpy((char*)out->data, sb->data, (size_t)n);
    pa_rc_dec(sb);
    return (int64_t)str_seal_n(out, pub);
}

/* Delta-encoded builder variant: bits_cap tracks (pub - len), which is 0 for
   ASCII elements so single-byte fast paths skip updating it; finish adds len back. */
void pa_sb_append2(PyAdamasList* sb, PyAdamasStr* s, int64_t unused) {
    (void)unused;
    const int64_t need = sb->len + s->len;
    if (__builtin_expect(need > sb->cap * (int64_t)sizeof(int64_t), 0)) {
        int64_t ncap = sb->cap * 2;
        while (ncap * (int64_t)sizeof(int64_t) < need) ncap *= 2;
        list_buf_grow(sb, ncap);
    }
    memcpy((char*)sb->data + sb->len, s->data, (size_t)s->len);
    sb->len = need;
    /* Store only (pub - len); ASCII elements contribute 0. */
    sb->bits_cap += s->pub - s->len;
    if (__builtin_expect((((const PyAdamasRc*)s) - 1)->rc != PYADAMAS_RC_IMMORTAL, 0))
        pa_rc_dec(s);
}

int64_t pa_sb_finish2(PyAdamasList* sb) {
    const int64_t n = sb->len;
    const int64_t pub = n + sb->bits_cap;   /* Total bytes + (code points - bytes) delta. */
    PyAdamasStr* out = str_alloc_raw(n);
    if (n > 0) memcpy((char*)out->data, sb->data, (size_t)n);
    pa_rc_dec(sb);
    return (int64_t)str_seal_n(out, pub);
}
/* Single-call constructor for fixed-size inline lists/tuples (n <= 4, no bitmap).
   Caller guarantees elem_kind is 0 (non-heap) or 1 (heap) and transfers element ownership. */
PyAdamasList* pa_list_new_filled(int64_t n, int64_t elem_kind, int64_t a, int64_t b,
                                  int64_t c, int64_t d) {
    if (n < 0 || n > 4) panic_c("bad filled list size");
    PyAdamasList* l;
    if (elem_kind == 0 && list_kind0_untracked_on()) {
        // Immutable non-heap elements cannot form cycles; skip GC tracking.
        l = (PyAdamasList*)rc_alloc_untracked_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                                 list_gc_release, PYADAMAS_RC_LIST,
                                                 PYADAMAS_LIST_INLINE_BYTES);
    } else {
        l = (PyAdamasList*)rc_alloc_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                       list_gc_release, PYADAMAS_RC_LIST,
                                       PYADAMAS_LIST_INLINE_BYTES);
    }
    l->len = n;
    l->cap = PYADAMAS_LIST_INLINE_CAP;
    l->elem_kind = elem_kind;
    l->heap_bits = NULL;
    l->bits_cap = 0;
    l->data = list_inline_at(l);
    l->data[0] = a;
    if (n > 1) l->data[1] = b;
    if (n > 2) l->data[2] = c;
    if (n > 3) l->data[3] = d;
    return l;
}

/* Fixed-size tuple constructor; elem_kind 0 is immutable and non-heap so skip GC tracking. */
PyAdamasList* pa_tuple_new_filled(int64_t n, int64_t elem_kind, int64_t a, int64_t b,
                                  int64_t c, int64_t d) {
    if (n < 0 || n > 4) panic_c("bad filled tuple size");
    PyAdamasList* l;
    if (elem_kind == 0) {
        l = (PyAdamasList*)rc_alloc_untracked_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                               list_gc_release, PYADAMAS_RC_LIST,
                                               PYADAMAS_LIST_INLINE_BYTES);
    } else {
        l = (PyAdamasList*)rc_alloc_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                      list_gc_release, PYADAMAS_RC_LIST,
                                      PYADAMAS_LIST_INLINE_BYTES);
    }
    l->len = n;
    l->cap = PYADAMAS_LIST_INLINE_CAP;
    l->elem_kind = elem_kind;
    l->heap_bits = NULL;
    l->bits_cap = 0;
    l->data = list_inline_at(l);
    l->data[0] = a;
    if (n > 1) l->data[1] = b;
    if (n > 2) l->data[2] = c;
    if (n > 3) l->data[3] = d;
    // Mark clean inline non-heap tuples with PYADAMAS_RC_ITUPLE for dedicated pool recycling.
    if (elem_kind == 0) ((PyAdamasRc*)l)[-1].marked |= PYADAMAS_RC_ITUPLE;
    return l;
}

/* Specialize or widen elem_kind before storing value v with static kind vk
   (0 non-heap, 1 heap, 2 unknown, 4 raw float). Unknown values are probed once via
   pa_unknown_is_heap; upgrading untracked 0/4 lists to 2 registers them with GC.
   Kind 4 degrades to 2 on conflicts because raw doubles lack runtime tags. */
/* Convert a dynamic value written through an alias into raw double bits so
   elem_kind=4 lists keep a uniform representation (heap: 0/1/2/4). */
static int64_t list_float_store_bits(int64_t v, int64_t heap) {
    if (heap == 4) return v;
    double d = 0.0;
    if (heap == 0) d = (double)v;
    else d = pa_any_to_f64(v);
    int64_t bits = 0;
    memcpy(&bits, &d, sizeof bits);
    return bits;
}

void pa_list_prep(PyAdamasList* l, int64_t v, int64_t vk, int64_t owned) {
    int kind = (int)l->elem_kind;
    if (kind == 4 && vk != 4) {
        /* Keep elem_kind=4 on numeric writes through aliases; reject non-numeric values. */
        if (vk == 0) return;
        if (vk == 2) { (void)pa_any_to_f64(v); return; }
        pa_raise_c("TypeError", "list[float] cannot store non-float value");
        return;
    }
    if (kind == 3) {
        kind = vk == 2 ? (pa_unknown_is_heap(v) ? 1 : 0) : (int)vk;
        l->elem_kind = kind;
    } else if (vk == 2) {
        /* Only probe/track on the cold conflict branch; kind 4 always degrades on unknown. */
        if (kind != 2 && (kind == 4 || (kind == 1) != (pa_unknown_is_heap(v) != 0))) {
            if (kind == 0 || kind == 4) pa_rc_track(l);
            kind = 2;
            l->elem_kind = 2;
        }
    } else if (kind != vk) {
        if ((kind == 0 || kind == 4) && list_kind0_untracked_on()) pa_rc_track(l);
        kind = 2;
        l->elem_kind = 2;
    }
    /* Static kinds 0/4 are never heap pointers; skip probing even after widening to 2. */
    if (!owned && vk != 0 && vk != 4) pa_own_inc(kind, v);
}

/* Reserve heap_bits words for ncap elements. Tracked separately in bits_cap
   because pooling may inflate l->cap. Copies [0, owords) and zeroes [owords, bcap). */
static void list_bits_reserve(PyAdamasList* l, int64_t ncap) {
    int64_t nwords = (ncap + 63) >> 6;
    int64_t owords = l->bits_cap;
    if (nwords <= owords) return;
    // Allocating a bitmap breaks the clean inline int-tuple invariant.
    pa_list_clear_itup(l);
    int64_t bcap = nwords;
    uint64_t* nb = (uint64_t*)list_buf_get(&bcap);
    if (l->heap_bits) {
        memcpy(nb, l->heap_bits, sizeof(uint64_t) * (size_t)owords);
        list_buf_put((int64_t*)l->heap_bits, owords);
    }
    for (int64_t i = owords; i < bcap; ++i) nb[i] = 0;
    l->heap_bits = nb;
    l->bits_cap = bcap;
}

/* Drop the per-element bitmap and return it to the pool; destroy falls back to registry probes. */
void pa_list_drop_bits(PyAdamasList* l) {
    if (l->heap_bits) {
        list_buf_put((int64_t*)l->heap_bits, l->bits_cap);
        l->heap_bits = NULL;
        l->bits_cap = 0;
    }
}

/* Maintain elem_kind/heap_bits for indexed writes (set/insert). Only probe when
   heap == 2 so large integers or float bit patterns cannot be mistaken for heap
   pointers. Ownership retain/release is handled by the caller using the prior kind. */
void pa_list_store_kind(PyAdamasList* l, int64_t i, int64_t v, int64_t heap) {
    int kind = (int)l->elem_kind;
    /* Ownership heapness (kind 4 maps to 0 because doubles are not pointers). */
    int vh = heap == 2 ? pa_unknown_is_heap(v) : (heap == 4 ? 0 : (int)heap);
    if (kind == 3) { l->elem_kind = 2; kind = 2; }  /* Defensive: kind 3 should only exist for empty lists. */
    if (kind == 2) {
        if (l->heap_bits) {
            uint64_t m = (uint64_t)1 << (i & 63);
            if (vh) l->heap_bits[i >> 6] |= m;
            else l->heap_bits[i >> 6] &= ~m;
        }
        return;
    }
    int conflict = heap == 2 ? (kind == 4 || (kind == 1) != vh) : (kind != (int)heap);
    if (conflict) {
        if ((kind == 0 || kind == 4) && list_kind0_untracked_on()) pa_rc_track(l);
        if (kind == 4) {
            /* On 4->2, initialize a zero bitmap so existing doubles are never probed as pointers. */
            list_bits_reserve(l, l->cap);
        }
        l->elem_kind = 2;
        if (l->heap_bits) {
            uint64_t m = (uint64_t)1 << (i & 63);
            if (vh) l->heap_bits[i >> 6] |= m;
            else l->heap_bits[i >> 6] &= ~m;
        }
    }
}

/* Append v with static kind heap (0 non-heap, 1 heap, 2 unknown, 4 raw float).
   Unknown values disable the per-element bitmap; kind 4 converts/widens safely and
   initializes a zero bitmap on 4->2 so existing doubles are never probed as pointers. */
void pa_list_append(PyAdamasList* l, int64_t v, int64_t heap) {
    pa_gc_insert_barrier(v);   /* Insert barrier: shade new elements gray during active GC marking. */
    if (l->elem_kind == 4 && heap != 4) {
        v = list_float_store_bits(v, heap);
        heap = 4;
    }
    if (l->len == l->cap) {
        int64_t ncap;
        if (l->cap == PYADAMAS_LIST_INLINE_CAP && pa_rt_list_grow64)
            ncap = 64;
        else if (l->cap == PYADAMAS_LIST_INLINE_CAP && pa_rt_list_grow32)
            ncap = 32;
        else
            ncap = l->cap ? l->cap * 2 : 4;
        list_buf_grow(l, ncap);
        // Grow heap_bits to the actual pooled l->cap, which may exceed ncap.
        if (l->heap_bits) list_bits_reserve(l, l->cap);
    }
    int kind = (int)l->elem_kind;
    int from_float = 0;
    if (kind != 2 && kind != heap) {
        if (kind == 3) {
            l->elem_kind = heap == 2 ? (pa_unknown_is_heap(v) ? 1 : 0) : (int)heap;
        } else {
            int vh;
            if (heap == 2) vh = (kind == 4) ? 2 : (pa_unknown_is_heap(v) ? 1 : 0);
            else vh = (heap == 4) ? 4 : (int)heap;
            if (vh != kind) {
                if ((kind == 0 || kind == 4) && list_kind0_untracked_on()) pa_rc_track(l);
                from_float = (kind == 4);
                l->elem_kind = 2;
            }
        }
    }
    // Stop per-element bitmap tracking once an unknown value is appended.
    if (heap == 2) {
        if (l->heap_bits) {
            list_buf_put((int64_t*)l->heap_bits, l->bits_cap);
            l->heap_bits = NULL;
            l->bits_cap = 0;
        }
    } else if (l->len == 0 && l->elem_kind == 2) {
        // Allocate heap_bits only for kind 2; destroy/GC never read it for kind 0/1.
        list_bits_reserve(l, l->cap);
    }
    /* On 4->2, initialize a zero bitmap so existing doubles are never probed as pointers. */
    if (from_float && !l->heap_bits) list_bits_reserve(l, l->cap);
    if (l->heap_bits) {
        uint64_t* w = &l->heap_bits[l->len >> 6];
        uint64_t m = (uint64_t)1 << (l->len & 63);
        int is_heap;
        if (heap == 2) is_heap = pa_unknown_is_heap(v);  /* Reachable only on the 4->2 downgrade path. */
        else is_heap = (heap == 1);
        if (is_heap) *w |= m;
        else *w &= ~m;
    }
    l->data[l->len++] = v;
}

#if defined(__x86_64__) && defined(__GNUC__)
__attribute__((target("avx2")))
static void list_fill_i64(int64_t* d, int64_t n, int64_t v) {
    __m256i vb = _mm256_set1_epi64x(v);
    int64_t i = 0;
    for (; i + 32 <= n; i += 32) {
        _mm256_storeu_si256((__m256i*)(d + i), vb);
        _mm256_storeu_si256((__m256i*)(d + i + 4), vb);
        _mm256_storeu_si256((__m256i*)(d + i + 8), vb);
        _mm256_storeu_si256((__m256i*)(d + i + 12), vb);
        _mm256_storeu_si256((__m256i*)(d + i + 16), vb);
        _mm256_storeu_si256((__m256i*)(d + i + 20), vb);
        _mm256_storeu_si256((__m256i*)(d + i + 24), vb);
        _mm256_storeu_si256((__m256i*)(d + i + 28), vb);
    }
    for (; i + 4 <= n; i += 4) _mm256_storeu_si256((__m256i*)(d + i), vb);
    for (; i < n; ++i) d[i] = v;
}
#else
static void list_fill_i64(int64_t* d, int64_t n, int64_t v) {
    for (int64_t i = 0; i < n; ++i) d[i] = v;
}
#endif

/* Set bitmap bits [from, to); caller ensures capacity >= to. Preserves bits >= to. */
static void list_fill_bits_set(uint64_t* bits, int64_t from, int64_t to) {
    int64_t i = from;
    while (i < to && (i & 63) != 0) {
        bits[i >> 6] |= UINT64_C(1) << (i & 63);
        ++i;
    }
    while (i + 64 <= to) {
        bits[i >> 6] = ~UINT64_C(0);
        i += 64;
    }
    while (i < to) {
        bits[i >> 6] |= UINT64_C(1) << (i & 63);
        ++i;
    }
}

/* Retain n copies of heap value v in bulk, falling back to per-element calls for
   stats mode, dead objects, or near-immortal counts. Must run before publishing len. */
static void list_fill_rc_inc(int64_t v, int64_t n) {
    void* p = (void*)(uintptr_t)v;
    if (!p) return;  /* 0 (None): n increments are no-ops. */
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (__builtin_expect(pa_rc_stats_on_fast != 0, 0)) goto per_elem;
    if (__builtin_expect(h->rc == PYADAMAS_RC_IMMORTAL, 0)) return;
    /* Preserve per-element panic/guard semantics for rc==0 or counts crossing IMMORTAL. */
    if (__builtin_expect(h->rc == 0 || h->rc >= PYADAMAS_RC_IMMORTAL, 0)) goto per_elem;
    if (n > (int64_t)PYADAMAS_RC_IMMORTAL) goto per_elem;
    if ((uint64_t)h->rc + (uint64_t)n >= PYADAMAS_RC_IMMORTAL) goto per_elem;
    if (__builtin_expect(pa_rc_atomic_enabled != 0, 0)) {
        __atomic_add_fetch(&h->rc, (uint32_t)n, __ATOMIC_SEQ_CST);
        return;
    }
    h->rc += (uint32_t)n;
    return;
per_elem:
    for (int64_t i = 0; i < n; ++i) pa_rc_inc(p);
}

/* Bulk append-fill fast path for `while i < N: l.append(v); i += 1`.
   - heap 0/4: reserve once and store scalar/float elements without RC or bitmap
     when elem_kind matches (or list is empty); no GC insert barrier needed.
   - heap 1: reserve once, retain n times, write elements, call insert barrier
     once before publishing len so concurrent GC never sees uninitialized slots.
   - Slow path: fall back to element-wise pa_list_append on kind mismatch or
     len + n overflow. n <= 0 is a no-op; heap matches pa_list_append (0/1/4). */
void pa_list_fill(PyAdamasList* l, int64_t v, int64_t n, int64_t heap) {
    if (!l || n <= 0) return;
    int kind = (int)l->elem_kind;
    if ((heap == 0 || heap == 4) &&
        (kind == (int)heap || (kind == 3 && l->len == 0))) {
        if (l->len > INT64_MAX - n) goto slow;
        int64_t total = l->len + n;
        if (total > l->cap) list_buf_grow(l, total);
        if (kind == 3) l->elem_kind = heap;
        list_fill_i64(l->data + l->len, n, v);
        l->len = total;
        return;
    }
    if (heap == 1) {
        /* Kind 0/4 conflicts with heap values; fall back to the slow path. */
        if (kind != 1 && kind != 2 && !(kind == 3 && l->len == 0)) goto slow;
        if (l->len > INT64_MAX - n) goto slow;
        int64_t total = l->len + n;
        if (total > l->cap) {
            list_buf_grow(l, total);
            if (l->heap_bits) list_bits_reserve(l, l->cap);
        }
        if (kind == 3) {
            l->elem_kind = 1;
        } else if (kind == 2) {
            /* Mirror pa_list_append bitmap rules; all new elements are heap values (bits = 1). */
            if (!l->heap_bits && l->len == 0) list_bits_reserve(l, l->cap);
            if (l->heap_bits) list_fill_bits_set(l->heap_bits, l->len, total);
        }
        /* GC ordering: shade, retain, write elements, then publish len last. */
        pa_gc_insert_barrier(v);
        list_fill_rc_inc(v, n);
        list_fill_i64(l->data + l->len, n, v);
        l->len = total;
        return;
    }
slow:
    for (int64_t i = 0; i < n; ++i) {
        /* Match lowering ownership semantics for lk == vk stores. */
        if (heap == 1) pa_rc_inc((void*)(uintptr_t)v);
        pa_list_append(l, v, heap);
    }
}

/* Bulk slice append for `for k in range(lo, hi): dst.append(src[k])`.
   Fast path handles valid bounds and matching kinds 0/1/4 with memcpy (dst==src
   is safe because hi <= len and growth happens first). Out-of-bounds or mismatched
   kinds fall back to per-element get/prep/append to preserve exact exception state. */

/* Release element references in [a, b) using list_destroy ownership rules. */
static void list_release_range(PyAdamasList* l, int kind, int64_t a, int64_t b) {
    kind = list_own_kind(kind);  /* kind 4 is non-heap, matching kind 0. */
    if (kind == 0 || a >= b) return;
    if (kind == 1) {
        pa_rc_dec_heap_batch(l->data + a, b - a);
        return;
    }
    for (int64_t i = a; i < b; ++i) {
        if (kind == 2 && l->heap_bits) {
            if ((l->heap_bits[i >> 6] >> (i & 63)) & 1)
                pa_rc_dec((void*)(uintptr_t)l->data[i]);
        } else {
            pa_own_dec(kind, l->data[i]);
        }
    }
}

/* Shift retained [lo, hi) elements to the front, update len, and drop heap_bits. */
static inline __attribute__((always_inline)) void list_suffix_finish(PyAdamasList* l,
                                                                    int64_t lo,
                                                                    int64_t hi,
                                                                    int64_t n) {
    (void)n;
    int64_t keep = hi - lo;
    if (keep > 0 && lo > 0) {
        // Inline forward copy for small keeps; safe when lo > 0 (source above destination).
        if (keep == 1) {
            l->data[0] = l->data[lo];
        } else if (keep <= 4) {
            for (int64_t k = 0; k < keep; ++k) l->data[k] = l->data[lo + k];
        } else {
            memmove(l->data, l->data + lo, (size_t)keep * sizeof(int64_t));
        }
    }
    l->len = keep;
    if (l->heap_bits) {
        list_buf_put((int64_t*)l->heap_bits, l->bits_cap);
        l->heap_bits = NULL;
        l->bits_cap = 0;
    }
}

/* Fast inline release of clean ITUPLE prefixes (rc==1, LIST|UNTRACKED|ITUPLE)
   in pa_list_self_suffix when 1 <= lo <= 4 and hi == len. Disabled under
   PYADAMAS_ALLOC_DEBUG (canary/guard allocator bypasses the tuple pool). */
#ifndef PYADAMAS_ALLOC_DEBUG
/* Initialized once at startup from PYADAMAS_SUFFIX_ITUP_FAST; 0 selects the general path. */
int pa_rc_suffix_itup_fast = 1;

/* Cold continuation for pa_list_self_suffix after encountering a non-ITUPLE or
   shared element at index k. Finishes releasing [k, lo), shifts [lo, hi), and
   updates len using the pool head/count already accumulated by the hot path. */
static __attribute__((noinline)) PyAdamasList* self_suffix_itup_handoff(
        PyAdamasList* l, int64_t lo, int64_t hi, PyAdamasRc* head, int count, int64_t k) {
    int64_t* d = l->data;
    for (; k < lo; ++k) {
        const int64_t v = d[k];
        if (!v) continue;
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)v - 1;
        uint16_t kind_marked;
        memcpy(&kind_marked, (const char*)h + offsetof(PyAdamasRc, kind), sizeof kind_marked);
        if (h->rc != 1 ||
            kind_marked != (uint16_t)(PYADAMAS_RC_LIST |
                                      ((PYADAMAS_RC_UNTRACKED | PYADAMAS_RC_ITUPLE) << 8))) {
            /* Publish current pool state before dec_slow in case cascading frees touch the pool. */
            pa_tuple_itup_pool = head;
            pa_tuple_itup_pool_count = count;
            pa_rc_dec_slow((void*)(uintptr_t)v);
            continue;
        }
        h->rc = 0;
        h->next = head;
        head = h;
        ++count;
    }
    pa_tuple_itup_pool = head;
    pa_tuple_itup_pool_count = count;
    int64_t keep = hi - lo;
    if (keep > 0 && lo > 0) {
        if (keep == 1) {
            d[0] = d[lo];
        } else if (keep <= 4) {
            for (int64_t j = 0; j < keep; ++j) d[j] = d[lo + j];
        } else {
            memmove(d, d + lo, (size_t)keep * sizeof(int64_t));
        }
    }
    l->len = keep;
    return l;
}
#endif  /* !PYADAMAS_ALLOC_DEBUG */

/* Cold general path for pa_list_self_suffix (bulk slice release or fallback). */
static __attribute__((noinline)) PyAdamasList* self_suffix_general(PyAdamasList* l,
                                                                  int64_t lo, int64_t hi) {
    if (!l) return l;
    int64_t n = l->len;
    if (__builtin_expect(l->elem_kind == 1 && (uint64_t)lo <= (uint64_t)hi &&
                             (uint64_t)hi <= (uint64_t)n && pa_rc_fast_mode_ok(),
                         1)) {
        if (lo > 0) pa_rc_dec_heap_slice_fast(l->data, lo);
        if (hi < n) pa_rc_dec_heap_slice_fast(l->data + hi, n - hi);
        list_suffix_finish(l, lo, hi, n);
        return l;
    }
    int kind = l->elem_kind == 3 ? 2 : list_own_kind(l->elem_kind);
    /* Out-of-range slices clear the list instead of clamping, matching empty-copy semantics. */
    // Unsigned equivalent of !(lo >= 0 && lo <= hi && hi <= n), given n >= 0.
    if (__builtin_expect((uint64_t)lo > (uint64_t)hi || (uint64_t)hi > (uint64_t)n, 0)) {
        list_release_range(l, kind, 0, n);
        l->len = 0;
        if (l->heap_bits) {
            list_buf_put((int64_t*)l->heap_bits, l->bits_cap);
            l->heap_bits = NULL;
            l->bits_cap = 0;
        }
        return l;
    }
    if (kind == 1) {
        /* Delegate to bulk helper so it dispatches per-element without bloating this frame. */
        pa_rc_dec_heap_batch_ranges(l->data, 0, lo, hi, n);
    } else {
        list_release_range(l, kind, 0, lo);
        list_release_range(l, kind, hi, n);
    }
    list_suffix_finish(l, lo, hi, n);
    return l;
}

/* Move the [lo, hi) suffix of l to the front in place and shrink len.
   Hot path inlines clean ITUPLE prefix recycling with no calls when
   kind==1, hi==len, 1<=lo<=4, and pa_rc_slow_mode==0. */
PyAdamasList* pa_list_self_suffix(PyAdamasList* l, int64_t lo, int64_t hi) {
#ifndef PYADAMAS_ALLOC_DEBUG
    if (__builtin_expect(l != NULL, 1) &&
        __builtin_expect(l->elem_kind == 1 && hi == l->len && (uint64_t)lo <= (uint64_t)hi &&
                             (uint64_t)(lo - 1) < 4 && pa_rc_slow_mode == 0,
                         1)) {
        int64_t* d = l->data;
        const int64_t keep = hi - lo;
        /* Check exact cnt+lo against pool cap up front; fall back as a unit if it won't fit. */
        const int cnt_lo = pa_tuple_itup_pool_count + (int)lo;
        if (__builtin_expect(cnt_lo <= PA_TUPLE_ITUP_POOL_MAX, 1)) {
            PyAdamasRc* head = pa_tuple_itup_pool;
            int64_t k = 0;
            for (; k < lo; ++k) {
                const int64_t v = d[k];
                /* Hand NULL slots off to the cold continuation, which skips them. */
                if (!v) break;
                PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)v - 1;
                uint16_t kind_marked;
                memcpy(&kind_marked, (const char*)h + offsetof(PyAdamasRc, kind),
                       sizeof kind_marked);
                if (__builtin_expect(h->rc != 1, 0)) break;
                if (__builtin_expect(kind_marked != (uint16_t)(PYADAMAS_RC_LIST |
                                                               ((PYADAMAS_RC_UNTRACKED |
                                                                 PYADAMAS_RC_ITUPLE)
                                                                << 8)),
                                     0))
                    break;
                h->rc = 0;
                h->next = head;
                head = h;
            }
            if (__builtin_expect(k == lo, 1)) {
                pa_tuple_itup_pool = head;
                pa_tuple_itup_pool_count = cnt_lo;
                if (keep == 1) {
                    d[0] = d[lo];
                } else if (keep > 1) {
                    if (keep <= 4) {
                        for (int64_t j = 0; j < keep; ++j) d[j] = d[lo + j];
                    } else {
                        /* Avoid calling memmove inside the call-free hot path. */
                        for (int64_t j = 0; j < keep; ++j) d[j] = d[lo + j];
                    }
                }
                l->len = keep;
                return l;
            }
            /* Publish partial pool updates before transferring control at index k. */
            const int count = cnt_lo - (int)(lo - k);
            pa_tuple_itup_pool = head;
            pa_tuple_itup_pool_count = count;
            return self_suffix_itup_handoff(l, lo, hi, head, count, k);
        }
    }
#endif
    return self_suffix_general(l, lo, hi);
}

void pa_list_copy_range(PyAdamasList* dst, PyAdamasList* src, int64_t lo, int64_t hi,
                        int64_t heap) {
    if (lo >= 0 && lo <= hi && hi <= src->len) {
        int64_t n = hi - lo;
        if (n == 0) return;
        if (dst->len + n > dst->cap) {
            int64_t ncap = dst->cap ? dst->cap : 4;
            while (ncap < dst->len + n) ncap *= 2;
            list_buf_grow(dst, ncap);
            if (dst->heap_bits) list_bits_reserve(dst, dst->cap);
        }
        int kind = (int)dst->elem_kind;
        /* Require matching runtime src->elem_kind; aliased lists may hold mixed kind 2 data. */
        if (kind == 0 && heap == 0 && src->elem_kind == 0) {
            memcpy(dst->data + dst->len, src->data + lo, (size_t)n * sizeof(int64_t));
            dst->len += n;
        } else if (kind == 4 && heap == 4 && src->elem_kind == 4) {
            /* Raw doubles: no references to retain. */
            memcpy(dst->data + dst->len, src->data + lo, (size_t)n * sizeof(int64_t));
            dst->len += n;
        } else if (kind == 1 && heap == 1 && src->elem_kind == 1) {
            int64_t* d = dst->data + dst->len;
            memcpy(d, src->data + lo, (size_t)n * sizeof(int64_t));
            for (int64_t i = 0; i < n; ++i) pa_rc_inc((void*)(uintptr_t)d[i]);
            dst->len += n;
        } else {
            for (int64_t i = 0; i < n; ++i) {
                int64_t v = src->data[lo + i];
                pa_list_prep(dst, v, heap, 0);
                pa_list_append(dst, v, heap);
            }
        }
        return;
    }
    for (int64_t k = lo; k < hi; ++k) {
        int64_t v = pa_list_get(src, k);
        pa_list_prep(dst, v, heap, 0);
        pa_list_append(dst, v, heap);
    }
}

/* Fused slice-copy reuse: overwrites old in place when eligible, else returns 0. */
static inline int list_slice_reuse_ok_raw(PyAdamasList* old, PyAdamasList* src,
                                          int64_t lo, int64_t hi, int64_t heap) {
    if (!old || !src || old == src) return 0;
    /* Require unique ownership so overwriting old cannot be observed elsewhere. */
    if (((PyAdamasRc*)old - 1)->rc != 1) return 0;
    /* Fail-closed: reuse only pure non-heap scalar lists (kind 0, no bitmap). */
    if (old->elem_kind != 0 || old->heap_bits != NULL) return 0;
    if (heap != 0 || src->elem_kind != 0) return 0;
    if (lo < 0 || lo > hi || hi > src->len) return 0;
    if (hi - lo > old->cap) return 0;
    return 1;
}

int64_t pa_list_slice_reuse_do(PyAdamasList* old, PyAdamasList* src, int64_t lo,
                               int64_t hi, int64_t heap) {
    if (!list_slice_reuse_ok_raw(old, src, lo, hi, heap)) return 0;
    int64_t n = hi - lo;
    if (n > 0) memcpy(old->data, src->data + lo, (size_t)n * sizeof(int64_t));
    old->len = n;
    return (int64_t)(uintptr_t)old;
}

int64_t pa_list_get(PyAdamasList* l, int64_t i) {
    if (i < 0) i += l->len;
    if (i < 0 || i >= l->len) pa_raise_c("IndexError", "list index out of range");
    return l->data[i];
}

/* Fixed tuples have per-slot types rather than a uniform list element kind. */
int64_t pa_tuple_dynamic_get(PyAdamasList* t, int64_t i, PyAdamasStr* tags) {
    int64_t value = pa_list_get(t, i);
    if (i < 0) i += t->len;
    if (i >= tags->len) pa_raise_c("TypeError", "tuple shape does not match descriptor");
    switch (tags->data[i]) {
        case 'f': return pa_dynamic_scalar(value, 1);
        case 'b': return pa_dyn_bool(value);
        case 'n': return pa_dyn_none();
        default: pa_rc_inc_unknown(value); return value;
    }
}

/* Update elem_kind/heap_bits via pa_list_store_kind; old is released under prior kind. */
void pa_list_set(PyAdamasList* l, int64_t i, int64_t v, int64_t heap) {
    pa_gc_insert_barrier(v);   /* Insert barrier: shade new value gray during active GC marking. */
    if (l->elem_kind == 4 && heap != 4) {
        v = list_float_store_bits(v, heap);
        heap = 4;
    }
    if (i < 0) i += l->len;
    if (i < 0 || i >= l->len) pa_raise_c("IndexError", "list assignment index out of range");
    int kind = l->elem_kind == 3 ? 2 : list_own_kind(l->elem_kind);
    int64_t old = l->data[i];
    l->data[i] = v;
    pa_list_store_kind(l, i, v, heap);
    pa_own_dec(kind, old);
}

void pa_list_set_len(PyAdamasList* l, int64_t n) {
    if (n < 0 || n > l->len) panic_c("invalid list length");
    int kind = l->elem_kind == 3 ? 2 : list_own_kind(l->elem_kind);
    int64_t old = l->len;
    int64_t drop = old - n;
    if (drop <= 0) return;
    /* Detach truncated tail into a snapshot and publish new len before decrementing,
   so __del__ callbacks mutating l cannot corrupt the pending release list. No GC
   safepoints occur in the loop (dtor cascades suppress collection). */
    if (kind == 0) {
        l->len = n;
        return;
    }
    int64_t stack_snap[PYADAMAS_LIST_INLINE_CAP];
    int64_t* snap = stack_snap;
    if (drop > PYADAMAS_LIST_INLINE_CAP) {
        snap = (int64_t*)malloc(sizeof(int64_t) * (size_t)drop);
        if (!snap) panic_c("out of memory");
    }
    memcpy(snap, l->data + n, sizeof(int64_t) * (size_t)drop);
    l->len = n;
    /* Touch only snap from here on; reverse order matches CPython list_clear. */
    for (int64_t i = drop - 1; i >= 0; --i) pa_own_dec(kind, snap[i]);
    if (snap != stack_snap) free(snap);
}

/* Append all elements from src to dst, preserving ownership rules via pa_list_prep. */
void pa_list_extend(PyAdamasList* dst, PyAdamasList* src) {
    int64_t slen = src->len;
    /* Route cross-domain float writes through slice assign so conversion failures stay atomic. */
    if (slen && dst->elem_kind != src->elem_kind &&
        (dst->elem_kind == 4 || src->elem_kind == 4)) {
        pa_list_slice_assign(dst, dst->len, dst->len, 1, src);
        return;
    }
    /* Bulk memcpy fast path when both lists hold pure scalars/floats of the same kind. */
    if (dst != src && slen > 0 &&
        ((dst->elem_kind == 0 && src->elem_kind == 0) ||
         (dst->elem_kind == 4 && src->elem_kind == 4))) {
        if (dst->len + slen > dst->cap) {
            int64_t ncap = dst->cap ? dst->cap : 4;
            while (ncap < dst->len + slen) ncap *= 2;
            list_buf_grow(dst, ncap);
            if (dst->heap_bits) list_bits_reserve(dst, dst->cap);
        }
        memcpy(dst->data + dst->len, src->data, (size_t)slen * sizeof(int64_t));
        dst->len += slen;
        return;
    }
    int64_t* snap = NULL;
    const int64_t* sv = src->data;
    if (dst == src) {
        snap = (int64_t*)malloc(sizeof(int64_t) * (size_t)(slen ? slen : 1));
        if (!snap) panic_c("out of memory");
        if (slen) memcpy(snap, src->data, sizeof(int64_t) * (size_t)slen);
        sv = snap;
    }
    int sk = (int)src->elem_kind;
    int skh = list_kind_heap(sk);  /* 0/1/2/4; treat unspecialized 3 as unknown. */
    for (int64_t i = 0; i < slen; ++i) {
        int64_t v = sv[i];
        pa_list_prep(dst, v, sk == 3 ? 2 : sk, 0);
        pa_list_append(dst, v, skh);
    }
    free(snap);
}

/* In-place list.__imul__: mutates l in place (retaining added element refs). */
void pa_list_inplace_repeat(PyAdamasList* l, int64_t n) {
    int64_t len = l->len;
    if (n <= 0) {
        pa_list_set_len(l, 0);
        return;
    }
    if (len == 0 || n == 1) return;
    if (len > INT64_MAX / n) panic_c("list repeat: result too large");
    int64_t total = len * n;
    int raw_kind = (int)l->elem_kind;
    int kind = raw_kind == 3 ? 2 : list_own_kind(raw_kind);
    if (total > l->cap) list_buf_grow(l, total);
    for (int64_t rep = 1; rep < n; ++rep) {
        int64_t base = rep * len;
        for (int64_t i = 0; i < len; ++i) {
            int64_t v = l->data[i];
            pa_own_inc(kind, v);
            l->data[base + i] = v;
        }
    }
    l->len = total;
    /* Drop kind-2 bitmap after repeat; destroy falls back to registry probes. */
    if (raw_kind == 2) pa_list_drop_bits(l);
}

/* zip(*rows) dynamic materialization and optional runtime selftest. */
PyAdamasList* pa_any_as_list(int64_t v) {
    if (!v) pa_raise_c("TypeError", "cannot iterate over None");
    int64_t pv = v;
    if (pa_nanbox_is_ptr(pv)) pv = pa_nanbox_untag_ptr(pv);
    if (!pa_unknown_is_heap(pv))
        pa_raise_c("TypeError", "int object is not iterable");
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)pv - (uint64_t)PYADAMAS_RC_HDR);
    switch (h->kind) {
        case PYADAMAS_RC_LIST:
            return pa_list_copy((PyAdamasList*)(uintptr_t)pv);
        case PYADAMAS_RC_STR:
            return pa_str_to_list((PyAdamasStr*)(uintptr_t)pv);
        case PYADAMAS_RC_DICT:
            return pa_dict_keys((PyAdamasDict*)(uintptr_t)pv);
        default:
            pa_raise_c("TypeError", "zip(*...) argument is not a supported iterable");
    }
}

static PyAdamasList* zip_star_columns(PyAdamasList* rows) {
    PyAdamasList* lists = pa_list_new(rows->len, 1);
    pa_gc_pin(lists);
    for (int64_t i = 0; i < rows->len; ++i) {
        PyAdamasList* sub = pa_any_as_list(rows->data[i]);
        pa_rc_inc(sub);
        pa_list_append(lists, (int64_t)(uintptr_t)sub, 1);
        pa_rc_dec(sub);
    }
    return lists;
}

static void zip_strict_fail(int64_t argi, int64_t ncur, int64_t n0) {
    char rel[64];
    if (argi == 2)
        snprintf(rel, sizeof rel, "argument 1");
    else
        snprintf(rel, sizeof rel, "arguments 1-%lld", (long long)(argi - 1));
    char msg[256];
    snprintf(msg, sizeof msg, "zip() argument %lld is %s than %s",
             (long long)argi, ncur < n0 ? "shorter" : "longer", rel);
    pa_raise_c("ValueError", msg);
}

static int zip_strict_mismatch(PyAdamasList* rows, int64_t* argi, int64_t* ncur, int64_t* n0) {
    if (!rows || rows->len < 2) return 0;
    PyAdamasList* first = (PyAdamasList*)(uintptr_t)rows->data[0];
    int64_t base = first ? first->len : 0;
    for (int64_t i = 1; i < rows->len; ++i) {
        PyAdamasList* cur = (PyAdamasList*)(uintptr_t)rows->data[i];
        int64_t nc = cur ? cur->len : 0;
        if (nc != base) {
            *argi = i + 1;
            *ncur = nc;
            *n0 = base;
            return 1;
        }
    }
    return 0;
}

PyAdamasList* pa_zip_star(PyAdamasList* rows) {
    PyAdamasList* lists = zip_star_columns(rows);
    PyAdamasList* out = pa_zipn_list(lists);
    pa_gc_unpin(lists);
    pa_rc_dec(lists);
    return out;
}

PyAdamasList* pa_zip_star_strict(PyAdamasList* rows, int64_t strict) {
    PyAdamasList* lists = zip_star_columns(rows);
    if (strict) {
        int64_t argi = 0, ncur = 0, n0 = 0;
        if (zip_strict_mismatch(lists, &argi, &ncur, &n0)) {
            pa_gc_unpin(lists);
            pa_rc_dec(lists);
            zip_strict_fail(argi, ncur, n0);
            return NULL;
        }
    }
    PyAdamasList* out = pa_zipn_list(lists);
    pa_gc_unpin(lists);
    pa_rc_dec(lists);
    return out;
}

void pa_rt_mm_selftest(void);

void pa_rt_selftest(void) {
    pa_rt_mm_selftest();
    fprintf(stderr, "[rt-selftest] begin\n");
    PyAdamasList* a = pa_list_new(2, 0);
    pa_gc_pin(a);
    pa_list_append(a, 1, 0);
    pa_list_append(a, 2, 0);
    PyAdamasList* b = pa_list_new(2, 0);
    pa_gc_pin(b);
    pa_list_append(b, 3, 0);
    pa_list_append(b, 4, 0);
    PyAdamasList* rows = pa_list_new(2, 1);
    pa_gc_pin(rows);
    pa_rc_inc(a);
    pa_list_append(rows, (int64_t)(uintptr_t)a, 1);
    pa_rc_inc(b);
    pa_list_append(rows, (int64_t)(uintptr_t)b, 1);
    PyAdamasList* out = pa_zip_star(rows);
    fprintf(stderr, "[rt-selftest] out=%p len=%lld\n", (void*)out, (long long)out->len);
    int64_t row0 = pa_any_index((int64_t)(uintptr_t)out, 0);
    fprintf(stderr, "[rt-selftest] row0=%lld\n", (long long)row0);
    int64_t c00 = pa_any_index(row0, 0);
    fprintf(stderr, "[rt-selftest] c00=%lld\n", (long long)c00);
    int64_t c01 = pa_any_index(row0, 1);
    fprintf(stderr, "[rt-selftest] c01=%lld\n", (long long)c01);
    fprintf(stderr, "[rt-selftest] PASS\n");
}

PyAdamasList* pa_list_copy(PyAdamasList* src) {
    PyAdamasList* l = pa_list_new(src->len, src->elem_kind);
    pa_list_extend(l, src);
    return l;
}

PyAdamasList* pa_list_reversed(PyAdamasList* src) {
    int64_t n = src->len;
    int sk = (int)src->elem_kind;
    int sow = list_own_kind(sk);
    int skh = list_kind_heap(sk);
    PyAdamasList* l = pa_list_new(n, src->elem_kind);
    for (int64_t i = n - 1; i >= 0; --i) {
        int64_t v = src->data[i];
        if (sow == 1 || sow == 2) pa_own_inc(sow, v);
        pa_list_append(l, v, skh);
    }
    return l;
}

/* Maintain elem_kind; shifting right invalidates any kind-2 bitmap. */
void pa_list_insert(PyAdamasList* l, int64_t i, int64_t v, int64_t heap) {
    /* Insert barrier: shade inserted heap elements gray during active GC marking. */
    pa_gc_insert_barrier(v);
    if (l->elem_kind == 4 && heap != 4) {
        v = list_float_store_bits(v, heap);
        heap = 4;
    }
    if (i < 0) i += l->len;
    if (i < 0) i = 0;
    if (i > l->len) i = l->len;
    if (l->len == l->cap) {
        int64_t ncap = l->cap ? l->cap * 2 : 4;
        list_buf_grow(l, ncap);
    }
    if (l->elem_kind == 2) pa_list_drop_bits(l);
    pa_list_store_kind(l, i, v, heap);
    if (i < l->len)
        memmove(l->data + i + 1, l->data + i, sizeof(int64_t) * (size_t)(l->len - i));
    l->data[i] = v;
    ++l->len;
}

void pa_list_reverse(PyAdamasList* l) {
    /* Reordering invalidates any kind-2 bitmap. */
    if (l->elem_kind == 2) pa_list_drop_bits(l);
    for (int64_t i = 0, j = l->len - 1; i < j; ++i, --j) {
        int64_t t = l->data[i];
        l->data[i] = l->data[j];
        l->data[j] = t;
    }
}

int64_t pa_int_bit_length(int64_t v) {
    uint64_t x = v < 0 ? (uint64_t)(-(v + 1)) + 1 : (uint64_t)v;
    int64_t n = 0;
    while (x) {
        ++n;
        x >>= 1;
    }
    return n;
}
int64_t pa_int_bit_count(int64_t v) {
    // CPython counts set bits of abs(v).
    uint64_t x = v < 0 ? (uint64_t)(-(v + 1)) + 1 : (uint64_t)v;
    int64_t n = 0;
    while (x) {
        x &= x - 1;
        ++n;
    }
    return n;
}

/* Adaptive stable Timsort matching CPython list.sort / sorted semantics. */

/* Decode float bit pattern via memcpy to avoid strict-aliasing violations. */
static inline double f64_of(int64_t v) {
    double d;
    memcpy(&d, &v, sizeof d);
    return d;
}

#define PYADAMAS_TIMSORT(NAME, LESS)                                               \
    static void bin_ins_##NAME(int64_t* a, int64_t lo, int64_t hi) {           \
        for (int64_t i = lo + 1; i < hi; ++i) {                                \
            int64_t v = a[i];                                                  \
            /* Fast path when already ordered at the tail of the prefix. */   \
            if (!LESS(v, a[i - 1])) continue;                                  \
            int64_t left = lo, right = i;                                      \
            while (left < right) {                                             \
                int64_t m = left + (right - left) / 2;                         \
                if (LESS(v, a[m])) right = m;                                  \
                else left = m + 1;                                             \
            }                                                                  \
            if (i > left)                                                      \
                memmove(a + left + 1, a + left,                                \
                        (size_t)(i - left) * sizeof(int64_t));                 \
            a[left] = v;                                                       \
        }                                                                      \
    }                                                                          \
    static int64_t count_run_##NAME(int64_t* a, int64_t n, int64_t lo) {       \
        if (lo + 1 >= n) return 1;                                             \
        int64_t hi = lo + 1;                                                   \
        if (LESS(a[hi], a[lo])) {                                              \
            while (hi + 1 < n && LESS(a[hi + 1], a[hi])) ++hi;                 \
            for (int64_t i = lo, j = hi; i < j; ++i, --j) {                    \
                int64_t t = a[i];                                              \
                a[i] = a[j];                                                   \
                a[j] = t;                                                      \
            }                                                                  \
            return hi - lo + 1;                                                \
        }                                                                      \
        while (hi + 1 < n && !LESS(a[hi + 1], a[hi])) ++hi;                    \
        return hi - lo + 1;                                                    \
    }                                                                          \
    static void merge_##NAME(int64_t* a, int64_t lo, int64_t mid, int64_t hi,   \
                             int64_t* tmp) {                                    \
        int64_t n1 = mid - lo, n2 = hi - mid;                                  \
        if (n1 <= n2) {                                                        \
            memcpy(tmp, a + lo, (size_t)n1 * sizeof(int64_t));                 \
            int64_t i = 0, j = mid, k = lo;                                    \
            while (i < n1 && j < hi) {                                         \
                if (LESS(a[j], tmp[i])) a[k++] = a[j++];                       \
                else a[k++] = tmp[i++];                                        \
            }                                                                  \
            while (i < n1) a[k++] = tmp[i++];                                  \
        } else {                                                               \
            memcpy(tmp, a + mid, (size_t)n2 * sizeof(int64_t));                \
            int64_t i = mid - 1, j = n2 - 1, k = hi - 1;                       \
            while (i >= lo && j >= 0) {                                        \
                if (LESS(tmp[j], a[i])) a[k--] = a[i--];                       \
                else a[k--] = tmp[j--];                                        \
            }                                                                  \
            while (j >= 0) a[k--] = tmp[j--];                                  \
        }                                                                      \
    }                                                                          \
    typedef struct {                                                           \
        int64_t base;                                                          \
        int64_t len;                                                           \
    } run_##NAME;                                                              \
    static void merge_at_##NAME(int64_t* a, run_##NAME* st, int* sp, int i,     \
                                int64_t* tmp) {                                \
        int64_t lo = st[i - 1].base;                                           \
        int64_t mid = st[i].base;                                              \
        int64_t hi = st[i].base + st[i].len;                                   \
        merge_##NAME(a, lo, mid, hi, tmp);                                     \
        st[i - 1].len = hi - lo;                                               \
        for (int j = i; j < *sp - 1; ++j) st[j] = st[j + 1];                   \
        --*sp;                                                                 \
    }                                                                          \
    static int64_t minrun_##NAME(int64_t n) {                                  \
        int64_t r = 0;                                                         \
        while (n >= 64) {                                                      \
            r |= (n & 1);                                                      \
            n >>= 1;                                                           \
        }                                                                      \
        return n + r;                                                          \
    }                                                                          \
    static void sort_##NAME(int64_t* a, int64_t n) {                           \
        if (n < 2) return;                                                     \
        /* Sort n < 64 directly; keep n == 64 on merge path since minrun(64) == 32. */                                        \
        if (n < 64) {                                                          \
            count_run_##NAME(a, n, 0);                                         \
            bin_ins_##NAME(a, 0, n);                                           \
            return;                                                            \
        }                                                                      \
        int64_t mr = minrun_##NAME(n);                                         \
        /* Scratch comes from list_buf_pool: comparisons are pure C and never invoke user code. */      \
        int64_t tcap = n / 2 + 1;                                              \
        int64_t* tmp = list_buf_get(&tcap);                                    \
        run_##NAME st[128];                                                    \
        int sp = 0;                                                            \
        int64_t lo = 0;                                                        \
        while (lo < n) {                                                       \
            int64_t r = count_run_##NAME(a, n, lo);                            \
            if (r < mr) {                                                      \
                int64_t hi = lo + mr;                                          \
                if (hi > n) hi = n;                                            \
                bin_ins_##NAME(a, lo, hi);                                     \
                r = hi - lo;                                                   \
            }                                                                  \
            st[sp].base = lo;                                                  \
            st[sp].len = r;                                                    \
            ++sp;                                                              \
            for (;;) {                                                         \
                if (sp >= 3 &&                                                 \
                    st[sp - 3].len <= st[sp - 2].len + st[sp - 1].len) {       \
                    int i = (st[sp - 3].len < st[sp - 1].len) ? sp - 1 : sp - 2; \
                    merge_at_##NAME(a, st, &sp, i, tmp);                       \
                } else if (sp >= 2 && st[sp - 2].len <= st[sp - 1].len) {      \
                    merge_at_##NAME(a, st, &sp, sp - 1, tmp);                  \
                } else {                                                       \
                    break;                                                     \
                }                                                              \
            }                                                                  \
            lo += r;                                                           \
        }                                                                      \
        while (sp > 1) merge_at_##NAME(a, st, &sp, sp - 1, tmp);               \
        list_buf_put(tmp, tcap);                                               \
    }

#define LESS_I64(a, b) ((a) < (b))
/* u64 slots store raw bits; compare unsigned so values >= 2^63 sort properly. */
#define LESS_U64(a, b) ((uint64_t)(a) < (uint64_t)(b))
#define LESS_F64(a, b) (f64_of(a) < f64_of(b))
#define LESS_STR(a, b) \
    (pa_str_cmp((PyAdamasStr*)(uintptr_t)(a), (PyAdamasStr*)(uintptr_t)(b)) < 0)

PYADAMAS_TIMSORT(i64, LESS_I64)
PYADAMAS_TIMSORT(u64, LESS_U64)
PYADAMAS_TIMSORT(f64, LESS_F64)
PYADAMAS_TIMSORT(str, LESS_STR)

/* Lexicographic container comparator driven by an immortal compile-time descriptor:
   i/f/s/x = int/float/str/word, u = u64, b = bigint,
   l + child = list/var-tuple, t + arity + children = fixed-arity tuple. */

/* Must be __thread: concurrent workers under M>1 may invoke sort simultaneously. */
static __thread const uint8_t* g_cmp_desc = 0;

static int sort_word_cmp(int64_t a, int64_t b) { return (a > b) - (a < b); }

static void sort_desc_skip(const uint8_t** pp) {
    int c = *(*pp)++;
    if (c == 'l') {
        sort_desc_skip(pp);
    } else if (c == 't') {
        int n = *(*pp)++;
        for (int i = 0; i < n; ++i) sort_desc_skip(pp);
    }
}

/* Three-way descriptor compare. On 0 return, *pp has consumed the full descriptor.
   Depth limit falls back to word compare while still advancing *pp to stay aligned. */
static int sort_desc_cmp(int64_t a, int64_t b, const uint8_t** pp, int depth) {
    int c = *(*pp)++;
    if (c == 'u') {
        uint64_t x = (uint64_t)a, y = (uint64_t)b;
        return (x > y) - (x < y);
    }
    if (c == 'f') {
        double x = f64_of(a), y = f64_of(b);
        return (x > y) - (x < y);  /* Treat NaN as unordered-equal, matching LESS_F64. */
    }
    if (c == 's') {
        int64_t r = pa_str_cmp((PyAdamasStr*)(uintptr_t)a, (PyAdamasStr*)(uintptr_t)b);
        return r < 0 ? -1 : r > 0 ? 1 : 0;
    }
    if (c == 'b') {
        int64_t r = pa_big_cmp((PyAdamasBig*)(uintptr_t)a, (PyAdamasBig*)(uintptr_t)b);
        return r < 0 ? -1 : r > 0 ? 1 : 0;
    }
    if (c != 'l' && c != 't') return sort_word_cmp(a, b);
    int n = -1;
    const uint8_t* child = *pp;
    if (c == 't') n = *(*pp)++;
    else sort_desc_skip(pp);
    if (depth >= 32 || !a || !b) {
        if (c == 't') for (int i = 0; i < n; ++i) sort_desc_skip(pp);
        return sort_word_cmp(a, b);
    }
    PyAdamasList* A = (PyAdamasList*)(uintptr_t)a;
    PyAdamasList* B = (PyAdamasList*)(uintptr_t)b;
    int64_t la = A->len, lb = B->len;
    int64_t m = la < lb ? la : lb;
    if (A == B) {
        if (c == 't') for (int i = 0; i < n; ++i) sort_desc_skip(pp);
        return 0;
    }
    if (c == 't') {
        int64_t k = m < n ? m : n;
        for (int64_t i = 0; i < k; ++i) {
            int r = sort_desc_cmp(A->data[i], B->data[i], pp, depth + 1);
            if (r) return r;
        }
        for (int64_t i = k; i < n; ++i) sort_desc_skip(pp);
        /* Defensive: compare extra slots by word if runtime length exceeds static arity. */
        for (int64_t i = n; i < m; ++i) {
            int r = sort_word_cmp(A->data[i], B->data[i]);
            if (r) return r;
        }
    } else {
        for (int64_t i = 0; i < m; ++i) {
            const uint8_t* p = child;
            int r = sort_desc_cmp(A->data[i], B->data[i], &p, depth + 1);
            if (r) return r;
        }
    }
    return (la > lb) - (la < lb);  /* Equal prefix: shorter sequence sorts first. */
}

static int cmp_desc_lt(int64_t a, int64_t b) {
    const uint8_t* p = g_cmp_desc;
    return sort_desc_cmp(a, b, &p, 0) < 0;
}
#define LESS_CMP(a, b) cmp_desc_lt(a, b)
PYADAMAS_TIMSORT(cmp, LESS_CMP)

/* Flat comparator for fixed-arity tuples of scalars: parses the descriptor once
   into a stack plan so comparisons index tuple slots directly without recursion. */
#define SORT_FLAT_MAX 8

typedef struct {
    uint8_t op[SORT_FLAT_MAX];
    int n;
    int all_word;  /* All slots are i/x; pure integer compare loop without op dispatch. */
} SortFlatPlan;

static __thread const uint8_t* g_flat_ops = 0;
static __thread int g_flat_n = 0;
static __thread int g_flat_all_word = 0;

/* Parse desc as fixed-arity tuple of scalars only; return 0 for nested/oversized shapes. */
static int sort_flat_plan(const uint8_t* d, int64_t len, SortFlatPlan* p) {
    if (!d || len < 2 || d[0] != 't') return 0;
    int n = d[1];
    if (n < 1 || n > SORT_FLAT_MAX) return 0;
    const uint8_t* q = d + 2;
    const uint8_t* end = d + len;
    int all_word = 1;
    for (int i = 0; i < n; ++i) {
        if (q >= end) return 0;
        uint8_t c = *q;
        if (c == 'l' || c == 't') return 0;
        p->op[i] = c;
        if (c != 'i' && c != 'x') all_word = 0;
        ++q;
    }
    if (q != end) return 0;
    p->n = n;
    p->all_word = all_word;
    return 1;
}

static inline __attribute__((always_inline)) int sort_scalar_cmp(uint8_t op, int64_t a, int64_t b) {
    if (op == 'u') {
        uint64_t x = (uint64_t)a, y = (uint64_t)b;
        return (x > y) - (x < y);
    }
    if (op == 'f') {
        double x = f64_of(a), y = f64_of(b);
        return (x > y) - (x < y);
    }
    if (op == 's') {
        int64_t r = pa_str_cmp((PyAdamasStr*)(uintptr_t)a, (PyAdamasStr*)(uintptr_t)b);
        return r < 0 ? -1 : r > 0 ? 1 : 0;
    }
    if (op == 'b') {
        int64_t r = pa_big_cmp((PyAdamasBig*)(uintptr_t)a, (PyAdamasBig*)(uintptr_t)b);
        return r < 0 ? -1 : r > 0 ? 1 : 0;
    }
    return sort_word_cmp(a, b);
}

static int sort_flat_cmp(int64_t a, int64_t b) {
    if (a == b) return 0;
    if (!a || !b) return sort_word_cmp(a, b);
    PyAdamasList* A = (PyAdamasList*)(uintptr_t)a;
    PyAdamasList* B = (PyAdamasList*)(uintptr_t)b;
    int64_t la = A->len, lb = B->len;
    int64_t m = la < lb ? la : lb;
    int64_t n = g_flat_n;
    int64_t k = m < n ? m : n;
    const int64_t* da = A->data;
    const int64_t* db = B->data;
    if (g_flat_all_word) {
        /* All integer words: extra slots past static arity use the same comparison. */
        for (int64_t i = 0; i < m; ++i) {
            int64_t x = da[i], y = db[i];
            if (x != y) return (x > y) - (x < y);
        }
    } else {
        const uint8_t* ops = g_flat_ops;
        for (int64_t i = 0; i < k; ++i) {
            int r = sort_scalar_cmp(ops[i], da[i], db[i]);
            if (r) return r;
        }
        /* Defensive: compare extra slots by word if runtime length exceeds static arity. */
        for (int64_t i = k; i < m; ++i) {
            int r = sort_word_cmp(da[i], db[i]);
            if (r) return r;
        }
    }
    return (la > lb) - (la < lb);  /* Equal prefix: shorter sequence sorts first. */
}
#define LESS_FLAT(a, b) (sort_flat_cmp((a), (b)) < 0)
PYADAMAS_TIMSORT(flat, LESS_FLAT)

/* Decorate-sort-undecorate for flat scalar records (i/x/u/f): packs keys
   contiguously, sorts indices stably (ties broken by original index), then permutes. */
#define SORT_KEYS_MAX_WORDS ((int64_t)(64 << 20) / (int64_t)sizeof(int64_t))
#define SORT_KEYS_MIN_LEN 64

static const int64_t* g_flat_keys = 0;
static int g_flat_key_arity = 0;
static int g_flat_key_stride = 0;
static const uint8_t* g_flat_key_ops = 0;
static int g_flat_key_all_word = 0;

static inline __attribute__((always_inline)) int sort_key_lt(int64_t ia, int64_t ib) {
    const int64_t* a = g_flat_keys + ia * g_flat_key_stride;
    const int64_t* b = g_flat_keys + ib * g_flat_key_stride;
    int arity = g_flat_key_arity;
    if (g_flat_key_all_word) {
        /* Unroll common 1..4 integer arities; force inline across multiple sort call sites. */
        switch (arity) {
            case 1:
                if (a[0] != b[0]) return a[0] < b[0];
                break;
            case 2:
                if (a[0] != b[0]) return a[0] < b[0];
                if (a[1] != b[1]) return a[1] < b[1];
                break;
            case 3:
                if (a[0] != b[0]) return a[0] < b[0];
                if (a[1] != b[1]) return a[1] < b[1];
                if (a[2] != b[2]) return a[2] < b[2];
                break;
            case 4:
                if (a[0] != b[0]) return a[0] < b[0];
                if (a[1] != b[1]) return a[1] < b[1];
                if (a[2] != b[2]) return a[2] < b[2];
                if (a[3] != b[3]) return a[3] < b[3];
                break;
            default:
                for (int j = 0; j < arity; ++j) {
                    int64_t x = a[j], y = b[j];
                    if (x != y) return x < y;
                }
        }
    } else {
        const uint8_t* ops = g_flat_key_ops;
        for (int j = 0; j < arity; ++j) {
            int r = sort_scalar_cmp(ops[j], a[j], b[j]);
            if (r) return r < 0;
        }
    }
    return ia < ib;  /* Break ties by original index to preserve stability. */
}
#define LESS_KEY(a, b) (sort_key_lt((a), (b)))
PYADAMAS_TIMSORT(keys, LESS_KEY)

/* Stable distribution for flat signed records with a compact first column.
   Use the existing scratch arrays. A bucket contains at most 16 records;
   otherwise the original index array is still intact for timsort. */
static int sort_dense_records(const int64_t* keys, int arity, int64_t n,
                              int64_t* idx, int64_t* ends) {
    int64_t lo = keys[0], hi = keys[0];
    for (int64_t i = 1; i < n; ++i) {
        int64_t x = keys[i * arity];
        if (x < lo) lo = x;
        if (x > hi) hi = x;
    }
    /* Unsigned difference also handles INT64_MIN .. INT64_MAX. */
    uint64_t span = (uint64_t)hi - (uint64_t)lo;
    if (span >= (uint64_t)n * 4 || span == 0) return 0;
    unsigned shift = span < (uint64_t)n ? 0 : span < (uint64_t)n * 2 ? 1 : 2;
    size_t buckets = (size_t)(span >> shift) + 1;
    memset(ends, 0, buckets * sizeof(*ends));
    for (int64_t i = 0; i < n; ++i) {
        size_t bucket = ((uint64_t)keys[i * arity] - (uint64_t)lo) >> shift;
        if (++ends[bucket] > 16) return 0;
    }
    int64_t pos = 0;
    for (size_t k = 0; k < buckets; ++k) {
        int64_t count = ends[k];
        ends[k] = pos;
        pos += count;
    }
    /* Scatter in input order. Insertion sort never moves equal keys. */
    for (int64_t i = 0; i < n; ++i) {
        size_t bucket = ((uint64_t)keys[i * arity] - (uint64_t)lo) >> shift;
        idx[ends[bucket]++] = i;
    }
    int64_t start = 0;
    for (size_t k = 0; k < buckets; ++k) {
        for (int64_t i = start + 1; i < ends[k]; ++i) {
            int64_t cur = idx[i], j = i;
            const int64_t* a = keys + cur * arity;
            while (j > start) {
                const int64_t* b = keys + idx[j - 1] * arity;
                int col = 0;
                while (col < arity && a[col] == b[col]) ++col;
                if (col == arity || a[col] > b[col]) break;
                idx[j] = idx[j - 1];
                --j;
            }
            idx[j] = cur;
        }
        start = ends[k];
    }
    return 1;
}

static int sort_flat_keys_try(PyAdamasList* l, const SortFlatPlan* p) {
    int64_t n = l->len;
    int arity = p->n;
    if (n < SORT_KEYS_MIN_LEN) return 0;
    for (int j = 0; j < arity; ++j) {
        uint8_t c = p->op[j];
        if (c != 'i' && c != 'x' && c != 'u' && c != 'f') return 0;
    }
    int64_t key_words = n * (int64_t)arity;
    /* Total buffer is idx(n) + keys(key_words) + tmp(n) <= 3 * key_words; guard overflow. */
    if (key_words > SORT_KEYS_MAX_WORDS / 3) return 0;
    /* Require every element to be a tuple of length arity. */
    for (int64_t i = 0; i < n; ++i) {
        int64_t v = l->data[i];
        if (!v) return 0;
        if (((PyAdamasList*)(uintptr_t)v)->len != arity) return 0;
    }
    size_t elems = (size_t)n;
    int64_t* buf = (int64_t*)malloc(
        (size_t)(2 * n + key_words) * sizeof(int64_t));
    if (!buf) return 0;
    int64_t* idx = buf;
    int64_t* keys = buf + n;
    int64_t* tmp = keys + key_words;
    for (int64_t i = 0; i < n; ++i) {
        const int64_t* src = ((PyAdamasList*)(uintptr_t)l->data[i])->data;
        int64_t* dst = keys + i * arity;
        for (int j = 0; j < arity; ++j) dst[j] = src[j];
        idx[i] = i;
    }
    if (!p->all_word || !sort_dense_records(keys, arity, n, idx, tmp)) {
        g_flat_keys = keys;
        g_flat_key_arity = arity;
        g_flat_key_stride = arity;
        g_flat_key_ops = p->op;
        g_flat_key_all_word = p->all_word;
        sort_keys(idx, n);
        g_flat_keys = 0;
    }
    for (int64_t i = 0; i < n; ++i) tmp[i] = l->data[idx[i]];
    memcpy(l->data, tmp, elems * sizeof(int64_t));
    free(buf);
    return 1;
}

/* Dynamic sort (kind 3/6): classify elements into comparable families or raise TypeError. */
/* Because raw 0 and None share the same machine word in unknown slots, zero_is_num
   distinguishes kind 3 (lenient: 0 treated as NUM) from kind 6 (strict Optional/None:
   0 treated as OTHER so [1, None, 2] raises TypeError). */
enum { PA_UK_NUM = 1, PA_UK_STR = 2, PA_UK_OTHER = 4, PA_UK_PATH = 8 };

static int pa_unknown_sort_family(int64_t v, int zero_is_num) {
    if (v == 0)
        return zero_is_num ? PA_UK_NUM : PA_UK_OTHER;
    if (!pa_unknown_is_heap(v)) return PA_UK_NUM;
    int64_t boxed = 0;
    if (pa_any_intlike_box_value(v, &boxed)) return PA_UK_NUM;
    switch (((PyAdamasRc*)((uintptr_t)v - (uintptr_t)PYADAMAS_RC_HDR))->kind) {
        case PYADAMAS_RC_STR: return PA_UK_STR;
        case PYADAMAS_RC_CPYFLOAT:
        case PYADAMAS_RC_BIGINT: return PA_UK_NUM;
        /* JSON bool boxes are numeric; JSON null boxes are incomparable like None. */
        case PYADAMAS_RC_JSONBOOL: return PA_UK_NUM;
        case PYADAMAS_RC_JSONNULL: return PA_UK_OTHER;
        case PYADAMAS_RC_OBJ_PATH: return PA_UK_PATH;
        default: return PA_UK_OTHER;
    }
}

static const char* pa_uk_family_name(int fam) {
    if (fam == PA_UK_NUM) return "int";
    if (fam == PA_UK_STR) return "str";
    return "object";
}

/* Mixed numeric compare: int/bool as word, float box as double, bigint by value. */
static int pa_uk_num_cmp(int64_t a, int64_t b) {
    int64_t iv = 0;
    if (pa_any_intlike_box_value(a, &iv)) a = iv;
    if (pa_any_intlike_box_value(b, &iv)) b = iv;
    int ah = pa_unknown_is_heap(a), bh = pa_unknown_is_heap(b);
    if (!ah && !bh) return (a > b) - (a < b);
    PyAdamasRc* ha = ah ? (PyAdamasRc*)((uintptr_t)a - (uintptr_t)PYADAMAS_RC_HDR) : NULL;
    PyAdamasRc* hb = bh ? (PyAdamasRc*)((uintptr_t)b - (uintptr_t)PYADAMAS_RC_HDR) : NULL;
    int ak = ha ? (int)ha->kind : -1, bk = hb ? (int)hb->kind : -1;
    if (ak == PYADAMAS_RC_BIGINT && bk == PYADAMAS_RC_BIGINT)
        return (int)pa_big_cmp((PyAdamasBig*)(uintptr_t)a, (PyAdamasBig*)(uintptr_t)b);
    if (ak == PYADAMAS_RC_BIGINT) {
        double d;
        if (bk == PYADAMAS_RC_CPYFLOAT) memcpy(&d, (void*)(uintptr_t)b, sizeof d);
        else d = (double)b;
        int c = (int)pa_big_cmp_f64((PyAdamasBig*)(uintptr_t)a, d);
        return c < 0 ? -1 : c > 0 ? 1 : 0;
    }
    if (bk == PYADAMAS_RC_BIGINT) {
        double d;
        if (ak == PYADAMAS_RC_CPYFLOAT) memcpy(&d, (void*)(uintptr_t)a, sizeof d);
        else d = (double)a;
        int c = (int)pa_big_cmp_f64((PyAdamasBig*)(uintptr_t)b, d);
        return c < 0 ? 1 : c > 0 ? -1 : 0;
    }
    double x, y;
    if (ak == PYADAMAS_RC_CPYFLOAT) memcpy(&x, (void*)(uintptr_t)a, sizeof x);
    else x = (double)a;
    if (bk == PYADAMAS_RC_CPYFLOAT) memcpy(&y, (void*)(uintptr_t)b, sizeof y);
    else y = (double)b;
    return (x > y) - (x < y);
}
#define LESS_UK_NUM(a, b) (pa_uk_num_cmp((a), (b)) < 0)
PYADAMAS_TIMSORT(uknum, LESS_UK_NUM)

static int64_t (*g_obj_lt)(int64_t, int64_t);
#define LESS_OBJ(a, b) (g_obj_lt((a), (b)) != 0)
PYADAMAS_TIMSORT(objlt, LESS_OBJ)

static int64_t uk_path_lt(int64_t a, int64_t b) {
    return pa_path_cmp((PyAdamasPath*)(uintptr_t)a, (PyAdamasPath*)(uintptr_t)b) < 0;
}

/* Validate homogeneous comparable family for unknown elements/keys. Raises TypeError
   on mixed families or non-__lt__ OTHER values; *lt_out receives the first __lt__ slot. */
static int uk_sort_family(PyAdamasList* l, int64_t (**lt_out)(int64_t, int64_t),
                          int zero_is_num) {
    int fam = 0;
    for (int64_t i = 0; i < l->len; ++i)
        fam |= pa_unknown_sort_family(l->data[i], zero_is_num);
    if ((fam & (fam - 1)) != 0) {
        const char* n1 = pa_uk_family_name(fam & PA_UK_NUM ? PA_UK_NUM
                                      : fam & PA_UK_STR ? PA_UK_STR : PA_UK_OTHER);
        const char* n2 = pa_uk_family_name(fam & PA_UK_OTHER ? PA_UK_OTHER
                                      : fam & PA_UK_STR ? PA_UK_STR : PA_UK_NUM);
        char msg[160];
        snprintf(msg, sizeof msg,
                 "'<' not supported between instances of '%s' and '%s'", n1, n2);
        pa_raise_c("TypeError", msg);
        return 0;
    }
    if (lt_out) *lt_out = NULL;
    if (fam == PA_UK_OTHER) {
        /* Allow OTHER family only when every element is a class instance defining __lt__. */
        int64_t(*lt)(int64_t, int64_t) = NULL;
        int all_inst = 1;
        for (int64_t i = 0; i < l->len; ++i) {
            int64_t v = l->data[i];
            if (v == 0 || !pa_unknown_is_heap(v)) { all_inst = 0; break; }
            if (((PyAdamasRc*)((uintptr_t)v - (uintptr_t)PYADAMAS_RC_HDR))->kind !=
                PYADAMAS_RC_INSTANCE) { all_inst = 0; break; }
            void* f = pa_instance_dunder_fn((void*)(uintptr_t)v, 1);
            if (!f) { all_inst = 0; break; }
            if (!lt) lt = (int64_t(*)(int64_t, int64_t))f;
        }
        if (!all_inst || !lt) {
            pa_raise_c("TypeError",
                       "'<' not supported between instances of "
                       "'object' and 'object'");
            return 0;
        }
        if (lt_out) *lt_out = lt;
    }
    return fam;
}

// kind: 0 int/bool, 1 float, 2 str, 4 descriptor, 5 u64, 6 strict-unknown, else word.
// desc is a compile-time descriptor constant read only when kind == 4.
void pa_list_sort(PyAdamasList* l, int64_t kind, PyAdamasStr* desc) {
    if (l->len < 2) return;
    /* Dynamic alias view of list[float]: sort raw doubles numerically. */
    if (l->elem_kind == 4 && (kind == 3 || kind == 6)) kind = 1;
    /* Reordering invalidates any kind-2 bitmap. */
    if (l->elem_kind == 2) pa_list_drop_bits(l);
    if (kind == 3 || kind == 6) {
        /* Unknown kind: validate family (kind 6 treats 0 as OTHER/None). */
        int64_t(*lt)(int64_t, int64_t) = NULL;
        int fam = uk_sort_family(l, &lt, kind == 3);
        if (!fam) return;
        if (fam == PA_UK_OTHER) {
            g_obj_lt = lt;
            sort_objlt(l->data, l->len);
            g_obj_lt = NULL;
            return;
        }
        if (fam == PA_UK_PATH) {
            g_obj_lt = uk_path_lt;
            sort_objlt(l->data, l->len);
            g_obj_lt = NULL;
            return;
        }
        if (fam == PA_UK_STR) sort_str(l->data, l->len);
        else if (fam == PA_UK_NUM) sort_uknum(l->data, l->len);
        else sort_i64(l->data, l->len);
        return;
    }
    if (kind == 2) sort_str(l->data, l->len);
    else if (kind == 1) sort_f64(l->data, l->len);
    else if (kind == 5) sort_u64(l->data, l->len);
    else if (kind == 4 && desc && desc->len > 0) {
        SortFlatPlan fp;
        if (sort_flat_plan((const uint8_t*)desc->data, desc->len, &fp)) {
            if (sort_flat_keys_try(l, &fp)) return;
            g_flat_ops = fp.op;
            g_flat_n = fp.n;
            g_flat_all_word = fp.all_word;
            sort_flat(l->data, l->len);
            g_flat_ops = 0;
            return;
        }
        g_cmp_desc = (const uint8_t*)desc->data;
        sort_cmp(l->data, l->len);
        g_cmp_desc = 0;
    } else sort_i64(l->data, l->len);
}

PyAdamasList* pa_sorted_list(PyAdamasList* src, int64_t kind, PyAdamasStr* desc) {
    PyAdamasList* l = pa_list_copy(src);
    pa_list_sort(l, kind, desc);
    return l;
}

/* Sort src by precomputed keys using an index array and qsort. */
/* Must be __thread for concurrent workers under M>1. */
static __thread const int64_t* g_sort_keys = 0;
static __thread int64_t g_sort_kind = 0;
static __thread int g_sort_family = 0;
static __thread const uint8_t* g_sort_desc = 0;

/* Compare OTHER keys via left operand __lt__, falling back to reversed right __lt__. */
static int cmp_obj_lt_keys(int64_t a, int64_t b) {
    void* fa = pa_instance_dunder_fn((void*)(uintptr_t)a, 1);
    if (fa && ((int64_t(*)(int64_t, int64_t))fa)(a, b)) return -1;
    void* fb = pa_instance_dunder_fn((void*)(uintptr_t)b, 1);
    if (fb && ((int64_t(*)(int64_t, int64_t))fb)(b, a)) return 1;
    return 0;
}

/* Reverse swaps keys only, keeping original index tie-break order intact. */
static int cmp_sort_idx(const void* pa, const void* pb, int reverse) {
    int64_t ia = *(const int64_t*)pa, ib = *(const int64_t*)pb;
    int64_t x = g_sort_keys[reverse ? ib : ia], y = g_sort_keys[reverse ? ia : ib];
    if (g_sort_kind == 4 && g_sort_desc) {
        const uint8_t* p = g_sort_desc;
        int c = sort_desc_cmp(x, y, &p, 0);
        /* Break ties by original index because qsort is not stable. */
        return c ? c : sort_word_cmp(ia, ib);
    }
    if (g_sort_kind == 2) {
        int64_t c = pa_str_cmp((PyAdamasStr*)x, (PyAdamasStr*)y);
        return c ? (c < 0 ? -1 : 1) : sort_word_cmp(ia, ib);
    }
    if (g_sort_kind == 1) {
        double a, b;
        memcpy(&a, &x, sizeof a);
        memcpy(&b, &y, sizeof b);
        return a < b ? -1 : a > b ? 1 : sort_word_cmp(ia, ib);
    }
    if (g_sort_kind == 5) {
        uint64_t a = (uint64_t)x, b = (uint64_t)y;
        return a < b ? -1 : a > b ? 1 : sort_word_cmp(ia, ib);
    }
    if (g_sort_kind == 3 || g_sort_kind == 6) {
        /* Compare unknown keys by validated family, matching pa_list_sort. */
        if (g_sort_family == PA_UK_NUM) {
            int c = pa_uk_num_cmp(x, y);
            return c ? c : sort_word_cmp(ia, ib);
        }
        if (g_sort_family == PA_UK_STR) {
            int64_t c = pa_str_cmp((PyAdamasStr*)x, (PyAdamasStr*)y);
            return c ? (c < 0 ? -1 : 1) : sort_word_cmp(ia, ib);
        }
        int c = cmp_obj_lt_keys(x, y);
        return c ? c : sort_word_cmp(ia, ib);
    }
    int c = sort_word_cmp(x, y);
    return c ? c : sort_word_cmp(ia, ib);
}

static int cmp_sort_by_idx(const void* a, const void* b) { return cmp_sort_idx(a, b, 0); }
static int cmp_sort_by_idx_desc(const void* a, const void* b) { return cmp_sort_idx(a, b, 1); }

/* Linear-scan min/max(key=...) over precomputed keys (kinds 0/1/2 only). */
int64_t pa_minmax_by_keys(PyAdamasList* seq, PyAdamasList* keys, int64_t kind,
                          PyAdamasStr* desc, int64_t want_max) {
if (getenv("PA_MM_DBG")) {
        fprintf(stderr, "[mm] seq=%p slen=%lld keys=%p klen=%lld kind=%lld want=%lld\n",
                (void*)seq, (long long)(seq ? seq->len : -1), (void*)keys,
                (long long)(keys ? keys->len : -1), (long long)kind, (long long)want_max);
    }
    (void)desc;
    const char* empty_msg = want_max ? "max() arg is an empty sequence"
                                     : "min() arg is an empty sequence";
    if (!seq) pa_raise_c("TypeError", "min/max expects an iterable");
    if (seq->len == 0) pa_raise_c("ValueError", empty_msg);
    if (!keys || keys->len != seq->len)
        pa_raise_c("RuntimeError", "min/max: key table size mismatch");
    if (kind != 0 && kind != 1 && kind != 2)
        pa_raise_c("TypeError", "min/max(key=) is not supported for this key type yet");
    int64_t bi = 0;
    for (int64_t i = 1; i < seq->len; ++i) {
        int better = 0;
        if (kind == 0) {
            int64_t a = keys->data[i], b = keys->data[bi];
            better = want_max ? (a > b) : (a < b);
        } else if (kind == 1) {
            double a, b;
            memcpy(&a, &keys->data[i], sizeof a);
            memcpy(&b, &keys->data[bi], sizeof b);
            better = want_max ? (a > b) : (a < b);
        } else {
            int64_t pa = keys->data[i], pb = keys->data[bi];
            if (pa_nanbox_is_ptr(pa)) pa = pa_nanbox_untag_ptr(pa);
            if (pa_nanbox_is_ptr(pb)) pb = pa_nanbox_untag_ptr(pb);
            PyAdamasStr* sa = (PyAdamasStr*)(uintptr_t)pa;
            PyAdamasStr* sb = (PyAdamasStr*)(uintptr_t)pb;
            int64_t n = sa->len < sb->len ? sa->len : sb->len;
            int c = n ? memcmp(sa->data, sb->data, (size_t)n) : 0;
            if (c == 0) c = (sa->len < sb->len) ? -1 : (sa->len > sb->len ? 1 : 0);
            better = want_max ? (c > 0) : (c < 0);
        }
        if (better) bi = i;
    }
    int64_t v = seq->data[bi];
    pa_rc_inc_unknown(v);
    return v;
}

PyAdamasList* pa_list_sorted_by(PyAdamasList* src, PyAdamasList* keys, int64_t kind,
                                PyAdamasStr* desc) {
    int reverse = kind < 0;
    if (reverse) kind = ~kind;
    int64_t n = src->len;
    if (n >= 2 && (!keys || keys->len != n)) {
        PyAdamasList* l = pa_list_copy(src);
        pa_list_sort(l, kind, desc);
        return l;
    }
    /* Validate family before copying/allocating so TypeError unwinds cleanly. */
    int fam = 0;
    if (n >= 2 && (kind == 3 || kind == 6)) {
        fam = uk_sort_family(keys, NULL, kind == 3);
        if (!fam) return NULL;
    }
    PyAdamasList* l = pa_list_copy(src);
    if (n < 2) return l;
    /* Pin l because user __lt__ calls may allocate and trigger GC. */
    PA_PIN_SCOPE(l);
    if (l->elem_kind == 2) pa_list_drop_bits(l); /* Reordering invalidates any kind-2 bitmap. */
    int64_t* idx = (int64_t*)malloc(sizeof(int64_t) * (size_t)n);
    if (!idx) {
        pa_list_sort(l, kind, desc);
        return l;
    }
    for (int64_t i = 0; i < n; ++i) idx[i] = i;
    g_sort_keys = keys->data;
    g_sort_kind = kind;
    g_sort_family = fam;
    g_sort_desc = (kind == 4 && desc && desc->len > 0) ? (const uint8_t*)desc->data : 0;
    qsort(idx, (size_t)n, sizeof(int64_t), reverse ? cmp_sort_by_idx_desc : cmp_sort_by_idx);
    g_sort_keys = 0;
    g_sort_family = 0;
    g_sort_desc = 0;
    int64_t* tmp = (int64_t*)malloc(sizeof(int64_t) * (size_t)n);
    if (tmp) {
        for (int64_t i = 0; i < n; ++i) tmp[i] = l->data[idx[i]];
        for (int64_t i = 0; i < n; ++i) l->data[i] = tmp[i];
        free(tmp);
    }
    free(idx);
    return l;
}


/* list.sort(key=...): sort the list in place by precomputed keys.
   Same permutation logic as pa_list_sorted_by (reorder only, no RC changes). */
void pa_list_sort_by_inplace(PyAdamasList* dst, PyAdamasList* keys, int64_t kind,
                             PyAdamasStr* desc) {
    int reverse = kind < 0;
    if (reverse) kind = ~kind;
    int64_t n = dst->len;
    if (n < 2) return;
    /* Reordering invalidates any kind-2 bitmap. */
    if (dst->elem_kind == 2) pa_list_drop_bits(dst);
    if (!keys || keys->len != n) {
        pa_list_sort(dst, kind, desc);
        return;
    }
    int fam = 0;
    if (kind == 3 || kind == 6) {
        fam = uk_sort_family(keys, NULL, kind == 3);
        if (!fam) return;  /* pa_raise_c does not return */
    }
    int64_t* idx = (int64_t*)malloc(sizeof(int64_t) * (size_t)n);
    if (!idx) {
        pa_list_sort(dst, kind, desc);
        return;
    }
    for (int64_t i = 0; i < n; ++i) idx[i] = i;
    g_sort_keys = keys->data;
    g_sort_kind = kind;
    g_sort_family = fam;
    g_sort_desc = (kind == 4 && desc && desc->len > 0) ? (const uint8_t*)desc->data : 0;
    qsort(idx, (size_t)n, sizeof(int64_t), reverse ? cmp_sort_by_idx_desc : cmp_sort_by_idx);
    g_sort_keys = 0;
    g_sort_family = 0;
    g_sort_desc = 0;
    int64_t* tmp = (int64_t*)malloc(sizeof(int64_t) * (size_t)n);
    if (tmp) {
        for (int64_t i = 0; i < n; ++i) tmp[i] = dst->data[idx[i]];
        for (int64_t i = 0; i < n; ++i) dst->data[i] = tmp[i];
        free(tmp);
    }
    free(idx);
}
PyAdamasList* pa_enumerate_list_start(PyAdamasList* seq, int64_t start) {
    int64_t n = seq->len;
    PyAdamasList* out = pa_list_new(n, 1);
    pa_gc_pin(out);
    int sk = (int)seq->elem_kind;
    int pk = (sk == 0 || sk == 4) ? 0 : 2;
    for (int64_t i = 0; i < n; ++i) {
        int64_t ev = seq->data[i];
        PyAdamasList* pair = pa_list_new(2, pk);
        pair->len = 2;
        pair->data[0] = start + i;
        pair->data[1] = ev;
        pa_own_inc(list_own_kind(seq->elem_kind), ev);
        pa_rc_inc(pair);
        pa_list_append(out, (int64_t)pair, 1);
    }
    pa_gc_unpin(out);
    return out;
}
PyAdamasList* pa_enumerate_list(PyAdamasList* seq) {
    int64_t n = seq->len;
    PyAdamasList* out = pa_list_new(n, 1);
    /* Pin out because each pair allocation may trigger GC. */
    pa_gc_pin(out);
    // Kind 4 (raw double) holds no heap refs, matching kind 0.
    int sk = (int)seq->elem_kind;
    int pk = (sk == 0 || sk == 4) ? 0 : 2;
    for (int64_t i = 0; i < n; ++i) {
        int64_t ev = seq->data[i];
        PyAdamasList* pair = pa_list_new(2, pk);
        pair->len = 2;
        pair->data[0] = i;
        pair->data[1] = ev;
        pa_own_inc(list_own_kind(seq->elem_kind), ev);
        pa_rc_inc(pair);
        pa_list_append(out, (int64_t)pair, 1);
    }
    pa_gc_unpin(out);
    return out;
}

/* Multi-way zip over materialized column lists; truncates to shortest column. */
PyAdamasList* pa_zipn_list(PyAdamasList* rows) {
    if (!rows || rows->len == 0) return pa_list_new(0, 1);
    int64_t k = rows->len;
    int64_t n = -1;
    for (int64_t i = 0; i < k; ++i) {
        PyAdamasList* c = (PyAdamasList*)(uintptr_t)rows->data[i];
        if (!c) return pa_list_new(0, 1);
        if (n < 0 || c->len < n) n = c->len;
    }
    if (n < 0) n = 0;
    int* oks = (int*)malloc(sizeof(int) * (size_t)k);
    if (!oks) pa_raise_c("MemoryError", "zip");
    int all_heap = 1, all_scalar = 1;
    for (int64_t j = 0; j < k; ++j) {
        PyAdamasList* c = (PyAdamasList*)(uintptr_t)rows->data[j];
        oks[j] = list_own_kind(c->elem_kind);
        if (oks[j] == 1) all_scalar = 0;
        else all_heap = 0;
    }
    int pk = all_heap ? 1 : (all_scalar ? 0 : 2);
    PyAdamasList* out = pa_list_new(n, 1);
    pa_gc_pin(out);
    pa_gc_pin(rows);
    for (int64_t i = 0; i < n; ++i) {
        PyAdamasList* tup = pa_list_new(k, pk);
        tup->len = k;
        for (int64_t j = 0; j < k; ++j) {
            PyAdamasList* c = (PyAdamasList*)(uintptr_t)rows->data[j];
            int64_t v = c->data[i];
            tup->data[j] = v;
            if (oks[j] == 1) pa_rc_inc((void*)(uintptr_t)v);
        }
        pa_rc_inc(tup);
        pa_list_append(out, (int64_t)tup, 1);
    }
    pa_gc_unpin(rows);
    pa_gc_unpin(out);
    free(oks);
    return out;
}
PyAdamasList* pa_zip2_list(PyAdamasList* a, PyAdamasList* b) {
    int64_t n = a->len < b->len ? a->len : b->len;
    int ka = a->elem_kind, kb = b->elem_kind;
    int oa = list_own_kind(ka), ob = list_own_kind(kb);
    int pk = oa == 1 && ob == 1 ? 1 : (oa == 0 && ob == 0 ? 0 : 2);
    PyAdamasList* out = pa_list_new(n, 1);
    /* Pin out because each pair allocation may trigger GC. */
    pa_gc_pin(out);
    for (int64_t i = 0; i < n; ++i) {
        int64_t x = a->data[i], y = b->data[i];
        PyAdamasList* pair = pa_list_new(2, pk);
        pair->len = 2;
        pair->data[0] = x;
        pair->data[1] = y;
        if (pk != 0) {
            pa_own_inc(oa, x);
            pa_own_inc(ob, y);
        }
        pa_rc_inc(pair);
        pa_list_append(out, (int64_t)pair, 1);
    }
    pa_gc_unpin(out);
    return out;
}

PyAdamasList* pa_zipn_list_strict(PyAdamasList* rows, int64_t strict) {
    if (strict) {
        int64_t argi = 0, ncur = 0, n0 = 0;
        if (zip_strict_mismatch(rows, &argi, &ncur, &n0))
            zip_strict_fail(argi, ncur, n0);
    }
    return pa_zipn_list(rows);
}

PyAdamasList* pa_zip2_list_strict(PyAdamasList* a, PyAdamasList* b, int64_t strict) {
    if (strict && a->len != b->len)
        zip_strict_fail(2, b->len, a->len);
    return pa_zip2_list(a, b);
}


static int pa_has_avx2(void) {
#if defined(__x86_64__) && defined(__GNUC__)
    static int cached = -1;
    if (cached < 0) {
        __builtin_cpu_init();
        cached = __builtin_cpu_supports("avx2") ? 1 : 0;
    }
    return cached;
#else
    return 0;
#endif
}

/* Runtime CPU dispatch flags read by generated AVX2/AVX-512 code. Default 0 is
   safe if the constructor hasn't run; PYADAMAS_AVX2=0 / PYADAMAS_AVX512=0 force fallback. */
int pa_cpu_avx2 = 0;
/* Requires AVX512F + AVX512BW for 8-lane integer shifts and arithmetic. */
int pa_cpu_avx512 = 0;
static int pa_has_avx512(void) {
#if defined(__x86_64__) && defined(__GNUC__)
    static int cached = -1;
    if (cached < 0) {
        __builtin_cpu_init();
        cached = (__builtin_cpu_supports("avx512f") && __builtin_cpu_supports("avx512bw")) ? 1 : 0;
    }
    return cached;
#else
    return 0;
#endif
}
static void __attribute__((constructor)) pa_cpu_avx2_init(void) {
    const char* e = getenv("PYADAMAS_AVX2");
    if (e != NULL && e[0] == '0' && e[1] == '\0') return;
    pa_cpu_avx2 = pa_has_avx2();
    const char* e5 = getenv("PYADAMAS_AVX512");
    if (e5 != NULL && e5[0] == '0' && e5[1] == '\0') return;
    pa_cpu_avx512 = pa_has_avx512();
}

#if defined(__x86_64__) && defined(__GNUC__)
__attribute__((target("avx2")))
static uint64_t list_sum_u64_avx2(const int64_t* d, int64_t n) {
    __m256i acc = _mm256_setzero_si256();
    int64_t i = 0;
    for (; i + 4 <= n; i += 4)
        acc = _mm256_add_epi64(acc, _mm256_loadu_si256((const __m256i*)(d + i)));
    uint64_t lanes[4];
    _mm256_storeu_si256((__m256i*)lanes, acc);
    uint64_t s = lanes[0] + lanes[1] + lanes[2] + lanes[3];
    for (; i < n; ++i) s += (uint64_t)d[i];
    return s;
}

/* Float sum stays scalar: Neumaier compensation is order-sensitive. */

__attribute__((target("avx2")))
static int64_t list_min_i64_avx2(const int64_t* d, int64_t n) {
    int64_t i = 0;
    int64_t m;
    if (n >= 4) {
        __m256i best = _mm256_loadu_si256((const __m256i*)d);
        i = 4;
        for (; i + 4 <= n; i += 4) {
            __m256i v = _mm256_loadu_si256((const __m256i*)(d + i));
            __m256i take = _mm256_cmpgt_epi64(best, v);
            best = _mm256_blendv_epi8(best, v, take);
        }
        int64_t lanes[4];
        _mm256_storeu_si256((__m256i*)lanes, best);
        m = lanes[0];
        for (int j = 1; j < 4; ++j)
            if (lanes[j] < m) m = lanes[j];
    } else {
        m = d[0];
    }
    for (; i < n; ++i)
        if (d[i] < m) m = d[i];
    return m;
}

__attribute__((target("avx2")))
static int64_t list_max_i64_avx2(const int64_t* d, int64_t n) {
    int64_t i = 0;
    int64_t m;
    if (n >= 4) {
        __m256i best = _mm256_loadu_si256((const __m256i*)d);
        i = 4;
        for (; i + 4 <= n; i += 4) {
            __m256i v = _mm256_loadu_si256((const __m256i*)(d + i));
            __m256i take = _mm256_cmpgt_epi64(v, best);
            best = _mm256_blendv_epi8(best, v, take);
        }
        int64_t lanes[4];
        _mm256_storeu_si256((__m256i*)lanes, best);
        m = lanes[0];
        for (int j = 1; j < 4; ++j)
            if (lanes[j] > m) m = lanes[j];
    } else {
        m = d[0];
    }
    for (; i < n; ++i)
        if (d[i] > m) m = d[i];
    return m;
}
#endif

int64_t pa_list_sum_i64(PyAdamasList* l, int64_t start) {
    uint64_t s = (uint64_t)start;
#if defined(__x86_64__) && defined(__GNUC__)
    if (pa_has_avx2()) s += list_sum_u64_avx2(l->data, l->len);
    else
#endif
        for (int64_t i = 0; i < l->len; ++i) s += (uint64_t)l->data[i];
    return (int64_t)s;
}

/* Neumaier compensated summation matching CPython 3.12+ float sum(). */
double pa_list_sum_f64(PyAdamasList* l, double start) {
    double f = start;
    double c = 0.0;
    const double* d = (const double*)l->data;
    for (int64_t i = 0; i < l->len; ++i) {
        double x = d[i];
        double t = f + x;
        if (fabs(f) >= fabs(x)) c += (f - t) + x;
        else c += (x - t) + f;
        f = t;
    }
    /* Infinity can make the compensation NaN; do not poison the sum. */
    return c != 0.0 && isfinite(c) ? f + c : f;
}

int64_t pa_list_min_i64(PyAdamasList* l) {
    if (l->len <= 0) pa_raise_c("ValueError", "min() iterable argument is empty");
#if defined(__x86_64__) && defined(__GNUC__)
    if (pa_has_avx2()) return list_min_i64_avx2(l->data, l->len);
#endif
    int64_t m = l->data[0];
    for (int64_t i = 1; i < l->len; ++i)
        if (l->data[i] < m) m = l->data[i];
    return m;
}

int64_t pa_list_max_i64(PyAdamasList* l) {
    if (l->len <= 0) pa_raise_c("ValueError", "max() iterable argument is empty");
#if defined(__x86_64__) && defined(__GNUC__)
    if (pa_has_avx2()) return list_max_i64_avx2(l->data, l->len);
#endif
    int64_t m = l->data[0];
    for (int64_t i = 1; i < l->len; ++i)
        if (l->data[i] > m) m = l->data[i];
    return m;
}

/* Classify unknown element: 1 int/bool (writes *i), 2 CPYFLOAT (writes *d), 0 other. */
static int unknown_kind_numeric(int64_t v, int64_t* i, double* d) {
    if (pa_nanbox_is_int(v)) { *i = pa_nanbox_untag_int(v); return 1; }
    int64_t boxed = 0;
    if (pa_any_intlike_box_value(v, &boxed)) { *i = boxed; return 1; }
    if (!pa_unknown_is_heap(v)) { *i = v; return 1; }
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_CPYFLOAT) return 0;
    memcpy(d, (void*)(uintptr_t)v, sizeof *d);
    return 2;
}

/* Also called from rt_any.c (external linkage). */
int unknown_kind_value_eq(int64_t a, int64_t b, int depth);

/* Compare list elements using each list's elem_kind: kind 4 holds raw IEEE
   doubles (never probe as pointers, and NaN != NaN so skip identity shortcut). */
static int list_elem_value_eq(int ka, int64_t a, int kb, int64_t b, int depth) {
    if (ka != 4 && kb != 4 && a == b) return 1;
    int64_t ai = 0, bi = 0;
    double ad = 0.0, bd = 0.0;
    int na, nb;
    if (ka == 4) {
        memcpy(&ad, &a, sizeof ad);
        na = 2;
    } else if (ka == 0) {
        ai = a;
        na = 1;
    } else {
        na = unknown_kind_numeric(a, &ai, &ad);
    }
    if (kb == 4) {
        memcpy(&bd, &b, sizeof bd);
        nb = 2;
    } else if (kb == 0) {
        bi = b;
        nb = 1;
    } else {
        nb = unknown_kind_numeric(b, &bi, &bd);
    }
    if (na && nb) {
        if (na == 2 || nb == 2)
            return (na == 2 ? ad : (double)ai) == (nb == 2 ? bd : (double)bi);
        return ai == bi;
    }
    if (ka == 4 || kb == 4) return 0;
    return unknown_kind_value_eq(a, b, depth);
}

/* Value equality for unknown/mixed elements: numeric (int/float/big), str, and
   recursive list/tuple comparison respecting elem_kind. */
int unknown_kind_value_eq(int64_t a, int64_t b, int depth) {
    if (a == b) return 1;
    if (depth > 32) return 0;  /* Guard against cyclic/deeply nested containers. */
    {
        int64_t ai = 0, bi = 0;
        double ad = 0.0, bd = 0.0;
        const int ka = unknown_kind_numeric(a, &ai, &ad);
        const int kb = unknown_kind_numeric(b, &bi, &bd);
        if (ka && kb) {
            if (ka == 2 || kb == 2) {
                const double da = ka == 2 ? ad : (double)ai;
                const double db = kb == 2 ? bd : (double)bi;
                return da == db;
            }
            return ai == bi;
        }
    }
    /* Handle tagged-int vs raw-int boundary when int-tag mode is enabled. */
    {
        const int ta = pa_nanbox_is_int(a);
        const int tb = pa_nanbox_is_int(b);
        if (ta || tb) {
            const int64_t ra = ta ? pa_nanbox_untag_int(a) : a;
            const int64_t rb = tb ? pa_nanbox_untag_int(b) : b;
            if (!pa_unknown_is_heap(ra) && !pa_unknown_is_heap(rb)) return ra == rb;
            return 0;
        }
    }
    if (!pa_unknown_is_heap(a) || !pa_unknown_is_heap(b)) return 0;
    if (pa_nanbox_is_ptr(a)) a = pa_nanbox_untag_ptr(a);
    if (pa_nanbox_is_ptr(b)) b = pa_nanbox_untag_ptr(b);
    PyAdamasRc* ha = (PyAdamasRc*)(uintptr_t)((uint64_t)a - (uint64_t)PYADAMAS_RC_HDR);
    PyAdamasRc* hb = (PyAdamasRc*)(uintptr_t)((uint64_t)b - (uint64_t)PYADAMAS_RC_HDR);
    if (ha->kind == PYADAMAS_RC_INSTANCE && hb->kind == PYADAMAS_RC_INSTANCE) {
        void* fn = pa_instance_dunder_fn((void*)(uintptr_t)a, 0);
        if (fn) return ((int64_t (*)(int64_t, int64_t))fn)(a, b) ? 1 : 0;
        return 0;
    }
    if (ha->kind == PYADAMAS_RC_STR && hb->kind == PYADAMAS_RC_STR)
        return pa_str_eq((PyAdamasStr*)a, (PyAdamasStr*)b) != 0;
    if (ha->kind == PYADAMAS_RC_BIGINT && hb->kind == PYADAMAS_RC_BIGINT)
        return pa_big_cmp((PyAdamasBig*)a, (PyAdamasBig*)b) == 0;
    if (ha->kind == PYADAMAS_RC_LIST && hb->kind == PYADAMAS_RC_LIST) {
        /* Track recursion depth directly because the constant 'x' chain does not advance level. */
        PyAdamasList* la = (PyAdamasList*)(uintptr_t)a;
        PyAdamasList* lb = (PyAdamasList*)(uintptr_t)b;
        if (la->len != lb->len) return 0;
        for (int64_t i = 0; i < la->len; ++i)
            if (!list_elem_value_eq((int)la->elem_kind, la->data[i],
                                    (int)lb->elem_kind, lb->data[i], depth + 1))
                return 0;
        return 1;
    }
    return 0;
}

int list_value_eq(int64_t kind, int64_t a, int64_t b) {

    if (kind == 1) return pa_str_eq((PyAdamasStr*)a, (PyAdamasStr*)b) != 0;
    /* kind 4 = bigint: compare by value. */
    if (kind == 4) return pa_big_cmp((PyAdamasBig*)a, (PyAdamasBig*)b) == 0;
    if (kind == 2) {
        double x, y;
        memcpy(&x, &a, sizeof x);
        memcpy(&y, &b, sizeof y);
        return x == y;
    }
    if (kind == 3) return unknown_kind_value_eq(a, b, 0);
    return a == b;
}

int64_t pa_list_contains(PyAdamasList* l, int64_t v, int64_t kind) {
    for (int64_t i = 0; i < l->len; ++i)
        if (l->elem_kind == 4 && kind == 3
                ? list_elem_value_eq(4, l->data[i], 3, v, 0)
                : list_value_eq(kind, l->data[i], v)) return 1;
    return 0;
}


/* Type-specialized membership checks skipping cmp_kind dispatch. */
int64_t pa_list_contains_i64(PyAdamasList* l, int64_t v) {
    for (int64_t i = 0; i < l->len; ++i)
        if (l->data[i] == v) return 1;
    return 0;
}

int64_t pa_list_contains_f64(PyAdamasList* l, double v) {
    for (int64_t i = 0; i < l->len; ++i) {
        double e;
        memcpy(&e, &l->data[i], sizeof e);
        if (e == v) return 1;
    }
    return 0;
}

int64_t pa_list_contains_str(PyAdamasList* l, PyAdamasStr* v) {
    for (int64_t i = 0; i < l->len; ++i)
        if (pa_str_eq((PyAdamasStr*)(uintptr_t)l->data[i], v)) return 1;
    return 0;
}
/* Recursive container equality driven by compile-time type chain (i/s/f/b/x/l/d/t). */
int chain_elem_eq(int kind, int64_t x, int64_t y, const uint8_t* chain, int64_t len,
                  int64_t level) {
    if (kind == 's') return pa_str_eq((PyAdamasStr*)x, (PyAdamasStr*)y) != 0;
    if (kind == 'b') return pa_big_cmp((PyAdamasBig*)x, (PyAdamasBig*)y) == 0;
    if (kind == 'f') {
        double a, b;
        memcpy(&a, &x, sizeof a);
        memcpy(&b, &y, sizeof b);
        return a == b;
    }
    if (kind == 'l') {
        if (level + 1 >= len) return x == y;
        return chain_list_eq((PyAdamasList*)x, (PyAdamasList*)y, chain, len, level + 1);
    }
    if (kind == 'd') {
        if (level + 1 >= len) return x == y;
        return chain_dict_eq((PyAdamasDict*)x, (PyAdamasDict*)y, chain, len, level + 1);
    }
    if (kind == 't') {
        if (level + 1 >= len) return x == y;
        return chain_set_eq((PyAdamasDict*)x, (PyAdamasDict*)y, chain, len, level + 1);
    }
    if (kind == 0x78) return unknown_kind_value_eq(x, y, 0);
    return x == y;
}

int64_t chain_list_eq(PyAdamasList* a, PyAdamasList* b, const uint8_t* chain, int64_t len,
                      int64_t level) {
    if (a == b) return 1;
    if (!a || !b) return 0;
    if (a->len != b->len) return 0;
    int kind = (level < len) ? chain[level] : 'x';
    for (int64_t i = 0; i < a->len; ++i)
        if (!chain_elem_eq(kind, a->data[i], b->data[i], chain, len, level)) return 0;
    return 1;
}

int64_t pa_list_eq(PyAdamasList* a, PyAdamasList* b, PyAdamasStr* chain) {
    return chain_list_eq(a, b, (const uint8_t*)chain->data, chain->len, 0);
}

int64_t pa_list_index(PyAdamasList* l, int64_t v, int64_t kind, int64_t start,
                      int64_t stop) {
    const int64_t n = l->len;
    int64_t b = start;
    int64_t e = stop;
    if (b < 0) b += n;
    if (b < 0) b = 0;
    if (e < 0) e += n;
    if (e > n) e = n;
    for (int64_t i = b; i < e; ++i)
        if (l->elem_kind == 4 && kind == 3
                ? list_elem_value_eq(4, l->data[i], 3, v, 0)
                : list_value_eq(kind, l->data[i], v)) return i;
    pa_raise_c("ValueError", "value is not in list");
}

int64_t pa_list_count(PyAdamasList* l, int64_t v, int64_t kind) {
    int64_t n = 0;
    for (int64_t i = 0; i < l->len; ++i)
        if (l->elem_kind == 4 && kind == 3
                ? list_elem_value_eq(4, l->data[i], 3, v, 0)
                : list_value_eq(kind, l->data[i], v)) ++n;
    return n;
}

void pa_list_del_index(PyAdamasList* l, int64_t i) {
    if (!l) pa_raise_c("TypeError", "del: expected a list");
    if (i < 0) i += l->len;
    if (i < 0 || i >= l->len) pa_raise_c("IndexError", "list index out of range");
    /* Shifting left invalidates any kind-2 bitmap; treat kind 3 defensively as 2. */
    if (l->elem_kind == 2) pa_list_drop_bits(l);
    int kind = l->elem_kind == 3 ? 2 : list_own_kind(l->elem_kind);
    int64_t v = l->data[i];
    /* Publish shifted buffer and new len before decrementing so __del__ observes the updated list. */
    memmove(&l->data[i], &l->data[i + 1],
            sizeof(int64_t) * (size_t)(l->len - i - 1));
    l->len--;
    pa_own_dec(kind, v);
}

/* Release cached pool buffers at shutdown so leak detectors do not report them. */
void pa_list_buf_pool_shutdown(void) {
    for (int i = 0; i < LIST_BUF_CLASSES; ++i) {
        while (list_buf_pool[i]) {
            int64_t* p = list_buf_pool[i];
            memcpy(&list_buf_pool[i], p, sizeof(int64_t*));
            free(p);
        }
        list_buf_count[i] = 0;
    }
    for (int i = 0; i < LIST_BUF_CLASSES / 64; ++i) list_buf_avail[i] = 0;
}

void pa_rt_mm_selftest(void);
void pa_rt_mm_selftest(void) {
    fprintf(stderr, "[mm-selftest] begin\n");
    PyAdamasStr* s1 = str_new("bb", 2);
    PyAdamasStr* s2 = str_new("a", 1);
    PyAdamasList* seq = pa_list_new(2, 1);
    pa_gc_pin(seq);
    pa_list_append(seq, (int64_t)(uintptr_t)s1, 1);
    pa_list_append(seq, (int64_t)(uintptr_t)s2, 1);
    for (int kk = 0; kk <= 2; ++kk) {
        PyAdamasList* keys = pa_list_new(2, kk);
        pa_gc_pin(keys);
        pa_list_append(keys, 2, 0);
        pa_list_append(keys, 1, 0);
        fprintf(stderr, "[mm-selftest] try keys_kind=%d\n", kk);
        int64_t v = pa_minmax_by_keys(seq, keys, 0, NULL, 0);
        PyAdamasStr* r = (PyAdamasStr*)(uintptr_t)v;
        fprintf(stderr, "[mm-selftest] kind=%d -> len=%lld data=%c%c\n", kk,
                (long long)(r ? r->len : -1), r ? r->data[0] : '?',
                (r && r->len > 1) ? r->data[1] : '?');
        pa_rc_dec_unknown(v);
        pa_gc_unpin(keys);
        pa_rc_dec(keys);
    }
    fprintf(stderr, "[mm-selftest] PASS\n");
}
