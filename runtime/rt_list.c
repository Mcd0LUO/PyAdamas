#include "rt_internal.h"
#include "rt_list_internal.h"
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
#if defined(__linux__) && defined(MADV_HUGEPAGE)
static int list_huge_hint_on(void) {
    static PA_MT_TLS int on = -1;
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
    static PA_MT_TLS int on = -1;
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
    /* A zero-initialized scalar workspace has no RC header or inline data.
       Borrow once without triggering GC; list_destroy returns the actual capacity. */
    if (!l->data && !l->cap) {
        l->cap = ncap;
        l->data = list_buf_get(&l->cap);
        return l->data;
    }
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
#ifdef PYADAMAS_ALLOC_DEBUG
/* RC initialization still references the gate when the pool path is absent. */
int pa_rc_suffix_itup_fast = 0;
#else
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
#endif  /* PYADAMAS_ALLOC_DEBUG */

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
   kind==1, hi==len, 1<=lo<=4, and pa_rc_slow_mode==0. Both the hot loop
   and its handoff bypass tuple_itup_pool_put, so require the index off. */
PyAdamasList* pa_list_self_suffix(PyAdamasList* l, int64_t lo, int64_t hi) {
#ifndef PYADAMAS_ALLOC_DEBUG
    if (__builtin_expect(l != NULL, 1) &&
        __builtin_expect(l->elem_kind == 1 && hi == l->len && (uint64_t)lo <= (uint64_t)hi &&
                             (uint64_t)(lo - 1) < 4 && pa_rc_slow_mode == 0 && rc_index_off,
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
