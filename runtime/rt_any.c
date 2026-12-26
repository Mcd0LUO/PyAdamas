// rt_any.c - dynamic (unknown) value boxing, arithmetic, and comparison.
//
// Floats entering the unknown domain are boxed as PYADAMAS_RC_CPYFLOAT so
// they stay distinguishable from ints/None/bools via heap probe + RC kind.
// Typed paths do not call into this file.

#include "rt_internal.h"

#include <math.h>

int unknown_kind_value_eq(int64_t a, int64_t b, int depth);

/* Must match opcodes in src/lower_expr_ops.cpp. */
enum {
    PA_ANY_ADD = 0,
    PA_ANY_SUB = 1,
    PA_ANY_MUL = 2,
    PA_ANY_DIV = 3,
    PA_ANY_FLOORDIV = 4,
    PA_ANY_MOD = 5,
};

enum {
    PA_ANY_EQ = 0,
    PA_ANY_NE = 1,
    PA_ANY_LT = 2,
    PA_ANY_LE = 3,
    PA_ANY_GT = 4,
    PA_ANY_GE = 5,
};

typedef enum {
    ANY_INT = 0,
    ANY_FLOAT = 1,
    ANY_STR = 2,
    ANY_OTHER = 3,
    ANY_BIG = 4,
} AnyKind;

typedef struct {
    AnyKind kind;
    int64_t i;
    double f;
    PyAdamasStr* s;
} AnyVal;

static void pa_any_census(int64_t w);
static void any_decode(int64_t v, AnyVal* o);

/* desc matches any_desc in src/lower_expr_ops.cpp: 'i' int/bool, 'f' raw
   double bits, 's' str, 'b' bigint, 'o' heap object, 'x' unknown. */
static void any_decode_typed(int64_t v, int64_t desc, AnyVal* o) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    switch (desc) {
        case 'i':
            if (pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
            o->kind = ANY_INT;
            o->i = v;
            o->f = 0.0;
            o->s = NULL;
            return;
        case 'f':
            o->kind = ANY_FLOAT;
            o->i = 0;
            memcpy(&o->f, &v, sizeof o->f);
            o->s = NULL;
            return;
        case 's':
            o->kind = ANY_STR;
            o->i = 0;
            o->f = 0.0;
            o->s = (PyAdamasStr*)(uintptr_t)v;
            return;
        case 'b':
        case 'o':
            o->kind = desc == 'b' ? ANY_BIG : ANY_OTHER;
            o->i = v;
            o->f = 0.0;
            o->s = NULL;
            return;
        default: break;
    }
    any_decode(v, o);
}

static void any_decode(int64_t v, AnyVal* o) {
    if (__builtin_expect(pa_any_stats_on, 0)) pa_any_census(v);
    const uint64_t nb_tag = (uint64_t)v >> 48;
    if (pa_nanbox_int_tag && nb_tag == PA_NANBOX_INT_TAG) {
        o->kind = ANY_INT;
        o->i = pa_nanbox_untag_int(v);
        o->f = 0.0;
        o->s = NULL;
        return;
    }
    if (pa_nanbox_int_tag && nb_tag == PA_NANBOX_IMM_TAG) {
        /* Map None/False/True immediates to 0/0/1 for arithmetic/comparison. */
        const int64_t p = pa_nanbox_imm_payload(v);
        o->kind = ANY_INT;
        o->i = p == 0 ? 0 : p - 1;
        o->f = 0.0;
        o->s = NULL;
        return;
    }
    if ((pa_nanbox_on || pa_nanbox_int_tag) && nb_tag == PA_NANBOX_PTR_TAG) {
        v = pa_nanbox_untag_ptr(v);
        o->kind = ANY_OTHER;
        o->i = v;
        o->f = 0.0;
        o->s = NULL;
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        switch (h->kind) {
            case PYADAMAS_RC_BIGINT: o->kind = ANY_BIG; break;
            case PYADAMAS_RC_CPYFLOAT:
                o->kind = ANY_FLOAT;
                memcpy(&o->f, (void*)(uintptr_t)v, sizeof o->f);
                break;
            case PYADAMAS_RC_STR: o->kind = ANY_STR; o->s = (PyAdamasStr*)(uintptr_t)v; break;
            case PYADAMAS_RC_ANYINT:
                o->kind = ANY_INT;
                o->i = *(int64_t*)(uintptr_t)v;
                break;
            default: o->kind = ANY_OTHER; break;
        }
        return;
    }
    o->kind = ANY_INT;
    o->i = v;
    o->f = 0.0;
    o->s = NULL;
    if (!pa_unknown_is_heap(v)) return;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    switch (h->kind) {
        case PYADAMAS_RC_ANYINT:
            o->kind = ANY_INT;
            o->i = *(int64_t*)(uintptr_t)v;
            return;
        case PYADAMAS_RC_JSONBOOL:
            o->kind = ANY_INT;
            o->i = *(int64_t*)(uintptr_t)v;
            return;
        case PYADAMAS_RC_BIGINT:
            o->kind = ANY_BIG;
            return;
        case PYADAMAS_RC_CPYFLOAT:
            o->kind = ANY_FLOAT;
            memcpy(&o->f, (void*)(uintptr_t)v, sizeof o->f);
            return;
        case PYADAMAS_RC_STR:
            o->kind = ANY_STR;
            o->s = (PyAdamasStr*)(uintptr_t)v;
            return;
        default:
            o->kind = ANY_OTHER;
            return;
    }
}

static void any_fcache_roots_ensure(void);
/* Unbox a float argument passed via the uniform calling convention. Call sites
   box only statically float arguments, so integer arguments may arrive raw. */
double pa_dyn_unbox_f64(int64_t w) {
    if (__builtin_expect(pa_any_stats_on, 0)) pa_any_census(w);
    double d = 0.0;
    if (!w) return d;
    if ((uint64_t)w < 65536) return (double)(int64_t)w;
    if (!pa_unknown_is_heap(w)) return (double)(int64_t)w;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)w - 1;
    if (h->kind != PYADAMAS_RC_CPYFLOAT) return d;
    memcpy(&d, (void*)(uintptr_t)w, sizeof d);
    return d;
}

static int64_t any_float_box(double d) {
    /* Register cache roots lazily before the first box enters the cache. */
    any_fcache_roots_ensure();
    int64_t* p = (int64_t*)rc_alloc((int64_t)sizeof(int64_t), NULL, NULL,
                                    PYADAMAS_RC_CPYFLOAT);
    memcpy(p, &d, sizeof d);
    return (int64_t)(uintptr_t)p;
}

/* 8-byte leaf int box used when raw 0 must stay distinct from None; keeps
   int64 wrap semantics rather than promoting to BIGINT. */
int64_t pa_any_box_int(int64_t v) {
    int64_t* p = (int64_t*)rc_alloc((int64_t)sizeof(int64_t), NULL, NULL,
                                    PYADAMAS_RC_ANYINT);
    *p = v;
    return (int64_t)(uintptr_t)p;
}

/* Return the value of a dynamic integer box, without treating other
   heap objects as integers. Used by dynamic dispatch paths in other files. */
int pa_any_int_box_value(int64_t v, int64_t* out) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_ANYINT) return 0;
    if (out) *out = *(int64_t*)(uintptr_t)v;
    return 1;
}

/* Matches ANYINT and JSONBOOL boxes, but never JSONNULL. */
int pa_any_intlike_box_value(int64_t v, int64_t* out) {
    if (pa_any_int_box_value(v, out)) return 1;
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_JSONBOOL) return 0;
    if (out) *out = *(int64_t*)(uintptr_t)v;
    return 1;
}

/* Direct-mapped cache of boxed float constants (cache holds one ref each). */
#define ANY_FLOAT_CACHE_SLOTS 256
static int64_t any_fcache[ANY_FLOAT_CACHE_SLOTS];

int pa_any_stats_on;
int64_t pa_stat_any_from_f64;
int64_t pa_stat_any_from_f64_hit;
int64_t pa_stat_any_from_f64_alloc;
int64_t pa_stat_any_to_f64;
int64_t pa_stat_unknown_is_heap;
int64_t pa_stat_any_heap_legacy;
int64_t pa_stat_any_small_int;
int64_t pa_stat_any_raw_word;
int64_t pa_stat_any_raw_double_like;
int64_t pa_stat_any_tagged;
int pa_nanbox_check_on;
int pa_nanbox_on;
int pa_nanbox_int_tag;
int pa_nanbox_imm;

int64_t pa_nanbox_encode_none(int64_t unused) {
    (void)unused;
    return (pa_nanbox_int_tag && pa_nanbox_imm) ? PA_NANBOX_NONE_WORD : 0;
}
int64_t pa_nanbox_encode_bool(int64_t b) {
    if (!(pa_nanbox_int_tag && pa_nanbox_imm)) return b ? 1 : 0;
    return b ? PA_NANBOX_TRUE_WORD : PA_NANBOX_FALSE_WORD;
}
/* Untag tagged ints and pass everything else through unchanged. */
int64_t pa_nanbox_int_lenient(int64_t v) {
    if (pa_nanbox_int_tag && pa_nanbox_is_int(v)) return pa_nanbox_untag_int(v);
    return v;
}
static int64_t pa_dyn_none_slot;
static int64_t pa_dyn_false_slot;
static int64_t pa_dyn_true_slot;

static int64_t dyn_singleton(int64_t* slot, int64_t kind, int64_t payload) {
    if (__builtin_expect(*slot != 0, 1)) return *slot;
    int64_t* p = (int64_t*)rc_alloc_leaf(sizeof(int64_t), NULL, NULL, kind);
    if (!p) panic_c("out of memory");
    *p = payload;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)(uintptr_t)p -
                                            (uint64_t)PYADAMAS_RC_HDR);
    h->rc = PYADAMAS_RC_IMMORTAL;
    *slot = (int64_t)(uintptr_t)p;
    return *slot;
}

int64_t pa_dyn_none(void) {
    return dyn_singleton(&pa_dyn_none_slot, PYADAMAS_RC_JSONNULL, 0);
}

int64_t pa_dyn_bool(int64_t b) {
    if (b) return dyn_singleton(&pa_dyn_true_slot, PYADAMAS_RC_JSONBOOL, 1);
    return dyn_singleton(&pa_dyn_false_slot, PYADAMAS_RC_JSONBOOL, 0);
}

int64_t pa_dyn_is_bool(int64_t v, int64_t want) {
    if (pa_nanbox_is_imm(v)) return pa_nanbox_imm_payload(v) == (want ? 2 : 1) ? 1 : 0;
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_JSONBOOL) return 0;
    return (*(int64_t*)(uintptr_t)v != 0 ? 1 : 0) == (want ? 1 : 0) ? 1 : 0;
}

int64_t pa_dyn_from_optional(int64_t v) {
    return v == 0 ? pa_dyn_none() : v;
}

/* Tag-preserving variant for type-tagged builds: static -> unknown passes
   tuple/set/bytes/class tags through (their heap headers share LIST/DICT/STR
   kinds). Returns {value, tag}; a null static pointer becomes the canonical
   None singleton with HEAP tag so pa_dyn_borrow normalizes it to NONE. */
PaAnyPair pa_dyn_from_optional_t(int64_t v, int64_t tag) {
    PaAnyPair r;
    r.v = v == 0 ? pa_dyn_none() : v;
    r.tag = v == 0 ? PA_TAG_HEAP : tag;
    return r;
}

int64_t pa_dyn_to_optional(int64_t v) {
    return pa_any_is_none(v) ? 0 : v;
}

/* Optional[int] (want_bool==2) shares the pa_dyn_none() sentinel with the
   dynamic domain; Optional[bool] and Optional[float] still use False/0.0 as
   their static empty sentinel, so tagged None cannot enter them losslessly. */
int64_t pa_dyn_to_optional_scalar(int64_t v, int64_t want_bool) {
    if (want_bool == 2) return pa_any_is_none(v) ? pa_dyn_none() : pa_any_to_i64(v);
    if (pa_any_is_none(v)) {
        pa_raise_c("TypeError",
                   want_bool
                       ? "cannot convert None to Optional[bool]: False is the static null sentinel; keep the value as object/unknown or use a tagged container"
                       : "cannot convert None to Optional[int]: 0 is the static null sentinel; keep the value as object/unknown or use a tagged container");
        return 0;
    }
    return want_bool ? pa_truth_unknown(v) : pa_any_to_i64(v);
}

double pa_dyn_to_optional_f64(int64_t v) {
    if (pa_any_is_none(v)) {
        pa_raise_c("TypeError",
                   "cannot convert None to Optional[float]: 0.0 is the static null sentinel; keep the value as object/unknown or use a tagged container");
        return 0.0;
    }
    return pa_any_to_f64(v);
}

int64_t pa_any_is_str(int64_t v) {
    AnyVal a;
    any_decode(v, &a);
    return a.kind == ANY_STR;
}

static int64_t pa_dyn_is_tagged_none(int64_t v) {
    PyAdamasRc* h;
    if (!pa_unknown_is_heap(v)) return 0;
    h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_JSONNULL;
}

/* Reject tagged None boxes before converting containers into numeric Optional
   slots whose static empty sentinel collides with 0/False/0.0. */
int64_t pa_dyn_optional_container_guard(
        int64_t container, int64_t is_dict,
        int64_t check_keys, int64_t check_values) {
    if (container == 0) return 0;
    if (is_dict) {
        PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)container;
        if (d->len <= 0 || d->entries == NULL) return 0;
        if ((check_values && d->val_own != 0) ||
            (check_keys && d->key_own != 0)) {
            int64_t i;
            for (i = 0; i < d->nent; ++i) {
                PyAdamasDictEntry* e = &d->entries[i];
                if (e->hash == 0) continue;
                if (check_keys && d->key_own != 0 &&
                    pa_dyn_is_tagged_none(e->key)) {
                    pa_raise_c("TypeError",
                        "cannot convert a tagged dynamic None in a container key to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep the tagged container or explicitly validate and convert elements");
                    return 0;
                }
                if (check_values && d->val_own != 0 &&
                    pa_dyn_is_tagged_none(e->val)) {
                    pa_raise_c("TypeError",
                        "cannot convert a tagged dynamic None in a container value to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep the tagged container or explicitly validate and convert elements");
                    return 0;
                }
            }
        }
        return 0;
    }

    PyAdamasList* l = (PyAdamasList*)(uintptr_t)container;
    if (l->len <= 0 || l->data == NULL) return 0;
    if (l->elem_kind == 0 || l->elem_kind == 4) return 0;
    if (!check_values) return 0;
    int64_t i;
    for (i = 0; i < l->len; ++i) {
        if (pa_dyn_is_tagged_none(l->data[i])) {
            pa_raise_c("TypeError",
                "cannot convert a tagged dynamic None in a container element to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep list[object]/list[unknown] or explicitly validate and convert elements");
            return 0;
        }
    }
    return 0;
}

/* Only None and str may enter Optional[str]; integer 0 must not masquerade as NULL. */
int64_t pa_dyn_to_optional_str(int64_t v) {
    if (pa_any_is_none(v)) return 0;
    if (!pa_any_is_str(v)) {
        pa_raise_c("TypeError", "expected str or None when converting to Optional[str]");
        return 0;
    }
    return v;
}

int64_t pa_any_is_none(int64_t v) {
    if (pa_nanbox_is_imm(v)) return pa_nanbox_imm_payload(v) == 0 ? 1 : 0;
    if (pa_dyn_none_slot != 0 && v == pa_dyn_none_slot) return 1;
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_JSONNULL ? 1 : 0;
}

int64_t pa_nanbox_untag_value(int64_t v) {
    if (pa_nanbox_is_int(v)) return pa_nanbox_untag_int(v);
    return v;
}

int64_t pa_any_encode_int(int64_t v) {
    if (!pa_nanbox_on || !pa_nanbox_int_tag) return v;
    if (v == 0) return 0;  /* preserve raw 0 for fast None/0 checks */
    /* Leave non-BIGINT heap values untagged when flowing through int slots. */
    if (pa_unknown_is_heap_slow(v)) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        if (h->kind == PYADAMAS_RC_BIGINT) return pa_nanbox_tagged_ptr((void*)(uintptr_t)v);
        return v;
    }
    if (v >= -(1LL << 47) && v < (1LL << 47))
        return (int64_t)((PA_NANBOX_INT_TAG << 48) | ((uint64_t)v & PA_NANBOX_PAYLOAD_MASK));
    /* Keep out-of-range raw int64 untagged to match static container layout. */
    return v;
}
int64_t pa_any_encode_f64(double v) {
    return pa_any_from_f64(v);
}
int64_t pa_any_encode_heap(void* p) {
    if (pa_nanbox_int_tag) return pa_nanbox_tagged_ptr(p);
    return (int64_t)(uintptr_t)p;
}
void pa_nanbox_set_mode(int on) { pa_nanbox_on = on ? 1 : 0; }
void pa_nanbox_set_int_tag(int on) { pa_nanbox_int_tag = on ? 1 : 0; }

int64_t pa_any_kind_probe(int64_t v) {
    AnyVal a;
    any_decode(v, &a);
    return (int64_t)a.kind;
}

int64_t pa_nanbox_tagged_ptr(void* p) {
    return (int64_t)((0xFFF8ULL << 48) | ((uintptr_t)p & 0xFFFFFFFFFFFFULL));
}
void* pa_nanbox_untag_ptr_raw(int64_t w) {
    return (void*)((uintptr_t)w & 0xFFFFFFFFFFFFULL);
}

static int pa_any_raw_looks_double(int64_t w) {
    const uint64_t u = (uint64_t)w;
    const uint64_t exp = (u >> 52) & 0x7FFULL;
    return exp >= 0x7F0ULL;
}

static void pa_any_census(int64_t w) {
    if ((uint64_t)w >= 0xFFF8000000000000ULL &&
        (uint64_t)w <= 0xFFFAFFFFFFFFFFFFULL) {
        ++pa_stat_any_tagged;
        return;
    }
    if (w == 0) {
        ++pa_stat_any_raw_word;
        return;
    }
    if (pa_unknown_is_heap(w)) {
        ++pa_stat_any_heap_legacy;
        return;
    }
    if (w > -0x100000000LL && w < 0x100000000LL) {
        ++pa_stat_any_small_int;
        return;
    }
    ++pa_stat_any_raw_word;
    if (pa_any_raw_looks_double(w)) {
        ++pa_stat_any_raw_double_like;
        if (pa_nanbox_check_on)
            fprintf(stderr, "[nanbox-check] raw double-like word in unknown domain: 0x%016llx\n",
                    (unsigned long long)(uint64_t)w);
    }
}
static uint64_t any_fcache_bits[ANY_FLOAT_CACHE_SLOTS];

/* Register cache slots as GC roots lazily (after pa_gc_init resets root list)
   so conservative major GC cannot sweep boxes held only by the cache. */
static void* any_fcache_roots[ANY_FLOAT_CACHE_SLOTS];
static int any_fcache_roots_ready;
static void any_fcache_roots_ensure(void) {
    if (any_fcache_roots_ready) return;
    any_fcache_roots_ready = 1;
    for (size_t i = 0; i < ANY_FLOAT_CACHE_SLOTS; ++i)
        any_fcache_roots[i] = (void*)&any_fcache[i];
    pa_gc_add_roots(any_fcache_roots, (int64_t)ANY_FLOAT_CACHE_SLOTS);
}

int64_t pa_any_from_f64(double v) {
    if (pa_any_stats_on) ++pa_stat_any_from_f64;
    uint64_t bits;
    memcpy(&bits, &v, sizeof bits);
    /* Use top 8 bits after mixing: common float constants have zero low mantissa
       bits and would otherwise collide into slot 0. */
    uint64_t h = bits ^ (bits >> 32);
    h *= 0x9e3779b97f4a7c15ull;
    const size_t slot = (size_t)(h >> 56) & (ANY_FLOAT_CACHE_SLOTS - 1);
    if (any_fcache[slot]) {
        if (any_fcache_bits[slot] == bits) {
            if (pa_any_stats_on) ++pa_stat_any_from_f64_hit;
            pa_rc_inc((void*)(uintptr_t)any_fcache[slot]);
            return any_fcache[slot];
        }
        /* Do not evict an occupied slot; fall back to fresh box allocation. */
        if (pa_any_stats_on) ++pa_stat_any_from_f64_alloc;
        return any_float_box(v);
    }
    if (pa_any_stats_on) ++pa_stat_any_from_f64_alloc;
    int64_t box = any_float_box(v);
    any_fcache[slot] = box;
    any_fcache_bits[slot] = bits;
    /* One ref stays in the cache; the other is returned to the caller. */
    pa_rc_inc((void*)(uintptr_t)box);
    return box;
}

void pa_any_float_cache_shutdown(void) {
    for (size_t i = 0; i < ANY_FLOAT_CACHE_SLOTS; ++i) {
        if (any_fcache[i]) {
            int64_t box = any_fcache[i];
            any_fcache[i] = 0;
            pa_rc_dec((void*)(uintptr_t)box);
        }
    }
}

int64_t pa_any_is_float(int64_t v) {
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_CPYFLOAT ? 1 : 0;
}

__attribute__((constructor)) static void pa_any_stats_ctor(void) { pa_any_stats_init(); }

int64_t pa_nanbox_print_prep(int64_t v) {
    if (!pa_nanbox_on) return v;
    /* Print 0 explicitly so caller does not treat return value 0 as "handled". */
    if (v == 0) {
        pa_print_i64(0);
        return 0;
    }
    const uint64_t t = (uint64_t)v >> 48;
    if (t == PA_NANBOX_INT_TAG) {
        pa_print_i64(pa_nanbox_untag_int(v));
        return 0;
    }
    if (t == PA_NANBOX_PTR_TAG) return pa_nanbox_untag_ptr(v);
    if (t == PA_NANBOX_IMM_TAG) {
        const int64_t p = pa_nanbox_imm_payload(v);
        if (p == 0) pa_print_str(pa_str_from_none());
        else pa_print_str(pa_str_from_bool(p == 2 ? 1 : 0));
        return 0;
    }
    return v;  /* fall through for legacy words */
}

void pa_any_stats_init(void) {
    static int done;
    if (done) return;
    done = 1;
    pa_any_stats_on = getenv("PYADAMAS_ANY_STATS") != NULL;
    pa_nanbox_check_on = getenv("PYADAMAS_NANBOX_CHECK") != NULL;
    pa_nanbox_on = getenv("PYADAMAS_NANBOX") != NULL;
    pa_nanbox_int_tag = getenv("PYADAMAS_NANBOX_INT_TAG") != NULL;
    pa_nanbox_imm = getenv("PYADAMAS_NANBOX_IMM") != NULL;
}

void pa_any_stats_dump(void) {
    static int dumped;
    if (dumped) return;
    dumped = 1;
    if (!pa_any_stats_on) return;
    fprintf(stderr,
                 "[any-stats] from_f64=%lld cache_hit=%lld alloc=%lld to_f64=%lld "
                 "unknown_is_heap=%lld\n",
                 (long long)pa_stat_any_from_f64, (long long)pa_stat_any_from_f64_hit,
                 (long long)pa_stat_any_from_f64_alloc, (long long)pa_stat_any_to_f64,
                 (long long)pa_stat_unknown_is_heap);
    fprintf(stderr,
            "[any-census] heap=%lld small_int=%lld raw_word=%lld raw_double_like=%lld "
            "tagged=%lld\n",
            (long long)pa_stat_any_heap_legacy, (long long)pa_stat_any_small_int,
            (long long)pa_stat_any_raw_word, (long long)pa_stat_any_raw_double_like,
            (long long)pa_stat_any_tagged);
}

double pa_any_to_f64(int64_t v) {
    if (pa_any_stats_on) ++pa_stat_any_to_f64;
    AnyVal a;
    any_decode(v, &a);
    switch (a.kind) {
        case ANY_FLOAT: return a.f;
        case ANY_INT: return (double)a.i;
        case ANY_BIG: return pa_big_to_f64((PyAdamasBig*)(uintptr_t)a.i);
        case ANY_STR:
            pa_raise_c("TypeError", "must be real number, not str");
            return 0.0;
        default: {
            double dv = 0.0;
            if (a.kind == ANY_OTHER && pa_dyn_call_float(a.i, &dv)) return dv;
            pa_raise_c("TypeError", "must be real number, not object");
            return 0.0;
        }
    }
}

int64_t pa_any_to_i64(int64_t v) {
    AnyVal a;
    any_decode(v, &a);
    switch (a.kind) {
        case ANY_FLOAT:
            if (!isfinite(a.f) || a.f >= 9223372036854775808.0 ||
                a.f < -9223372036854775808.0)
                pa_int_from_f64_check(a.f);
            return (int64_t)a.f;
        case ANY_INT: return a.i;
        case ANY_BIG: return pa_big_to_i64((PyAdamasBig*)(uintptr_t)a.i);
        case ANY_STR:
            pa_raise_c("TypeError", "int() argument must be a number, not str");
            return 0;
        default:
            pa_raise_c("TypeError", "int() argument must be a number, not object");
            return 0;
    }
}

int64_t pa_any_index_i64(int64_t v) {
    AnyVal a;
    any_decode(v, &a);
    switch (a.kind) {
        case ANY_INT: return a.i;
        case ANY_BIG: return pa_big_to_i64((PyAdamasBig*)(uintptr_t)a.i);
        case ANY_FLOAT:
            pa_raise_c("TypeError", "indices must be integers or slices, not float");
            return 0;
        case ANY_STR:
            pa_raise_c("TypeError", "indices must be integers or slices, not str");
            return 0;
        default:
            pa_raise_c("TypeError", "indices must be integers or slices, not object");
            return 0;
    }
}

static PyAdamasBig* any_big_ptr(AnyVal a) {
    return (PyAdamasBig*)(uintptr_t)a.i;
}

PyAdamasBig* pa_any_to_big(int64_t v) {
    AnyVal a;
    any_decode(v, &a);
    switch (a.kind) {
        case ANY_BIG:
            pa_rc_inc(any_big_ptr(a));
            return any_big_ptr(a);
        case ANY_INT: return pa_big_from_i64(a.i);
        case ANY_FLOAT: return pa_big_from_f64(a.f);
        default: pa_raise_c("TypeError", "cannot convert object to big");
    }
    return NULL;
}

/* Fresh conversions transfer their initial reference to the temporary stack,
   which protects them both against collection and exceptional exits. */
static PyAdamasBig* any_big_operand(AnyVal a) {
    if (a.kind == ANY_BIG) return any_big_ptr(a);
    PyAdamasBig* b = a.kind == ANY_INT ? pa_big_from_i64(a.i) : pa_big_from_f64(a.f);
    pa_rc_temp(b);
    return b;
}

/* Python floor-div and modulo (truncating toward -inf) with INT64_MIN/-1 guard. */
static int64_t any_int_floordiv(int64_t a, int64_t b) {
    if (b == 0) {
        pa_panic_div0();
        return 0;
    }
    if (a == INT64_MIN && b == -1) {
        pa_panic_overflow();
        return 0;
    }
    int64_t q = a / b;
    int64_t r = a % b;
    if (r != 0 && ((r < 0) != (b < 0))) --q;
    return q;
}

static int64_t any_int_mod(int64_t a, int64_t b) {
    if (b == 0) {
        pa_panic_div0();
        return 0;
    }
    if (a == INT64_MIN && b == -1) return 0;
    int64_t r = a % b;
    if (r != 0 && ((r < 0) != (b < 0))) r += b;
    return r;
}

static double any_floor_div_d(double a, double b) { return pa_math_floor_div(a, b); }
static double any_mod_d(double a, double b) { return pa_math_float_mod(a, b); }

static bool any_num(AnyVal a) {
    return a.kind == ANY_INT || a.kind == ANY_FLOAT || a.kind == ANY_BIG;
}

/* A big operand selects the same integer promotion as the static big path. */
static PaAnyPair any_big_arith(int64_t op, AnyVal x, AnyVal y) {
    if (!any_num(x) || !any_num(y)) pa_raise_c("TypeError", "unsupported operand type(s)");
    int64_t mark = pa_rc_mark();
    PyAdamasBig* a = any_big_operand(x);
    PyAdamasBig* b = any_big_operand(y);
    PyAdamasBig* r = NULL;
    switch (op) {
        case PA_ANY_ADD: r = pa_big_add(a, b); break;
        case PA_ANY_SUB: r = pa_big_sub(a, b); break;
        case PA_ANY_MUL: r = pa_big_mul(a, b); break;
        case PA_ANY_FLOORDIV: r = pa_big_floordiv(a, b); break;
        case PA_ANY_MOD: r = pa_big_mod(a, b); break;
        case PA_ANY_DIV: {
            double d = pa_big_truediv(a, b);
            pa_rc_cleanup(mark);
            return (PaAnyPair){any_float_box(d), PA_TAG_FBOX};
        }
        default: pa_raise_c("TypeError", "unsupported big arithmetic operation");
    }
    pa_rc_cleanup(mark);
    return (PaAnyPair){(int64_t)(uintptr_t)r, PA_TAG_BIG};
}

static int64_t any_big_cmp(AnyVal x, AnyVal y) {
    if (y.kind == ANY_FLOAT) return pa_big_cmp_f64(any_big_ptr(x), y.f);
    if (x.kind == ANY_FLOAT) {
        int64_t c = pa_big_cmp_f64(any_big_ptr(y), x.f);
        return c == -2 ? c : -c;
    }
    int64_t mark = pa_rc_mark();
    PyAdamasBig* a = any_big_operand(x);
    PyAdamasBig* b = any_big_operand(y);
    int64_t c = pa_big_cmp(a, b);
    pa_rc_cleanup(mark);
    return c;
}

static int64_t pa_nanbox_encode_any_result(int64_t r) {
    if (!pa_nanbox_int_tag || r == 0) return r;
    if (pa_unknown_is_heap_slow(r)) return r;
    return pa_any_encode_int(r);
}

static int64_t any_reuse_float_box_untagged(int64_t v, double d);

static int64_t pa_any_arith_raw(int64_t op, int64_t a, int64_t b, int64_t desc_a, int64_t desc_b) {
    AnyVal x, y;
    any_decode_typed(a, desc_a, &x);
    any_decode_typed(b, desc_b, &y);

    if (x.kind == ANY_BIG || y.kind == ANY_BIG) return any_big_arith(op, x, y).v;

    if (x.kind == ANY_STR || y.kind == ANY_STR) {
        if (op == PA_ANY_MUL) {
            /* Accept unspecialized raw ints decoded as non-heap ANY_OTHER. */
            int l_str = x.kind == ANY_STR, r_str = y.kind == ANY_STR;
            if (l_str || r_str) {
                AnyVal* o = l_str ? &y : &x;
                int64_t n = 0;
                int ok = 1;
                if (o->kind == ANY_INT) n = o->i;
                else if (o->kind == ANY_FLOAT) n = (int64_t)o->f;
                else if (o->kind == ANY_OTHER && !pa_unknown_is_heap(o->i)) n = o->i;
                else ok = 0;
                if (!ok)
                    pa_raise_c("TypeError",
                               "can't multiply sequence by non-int of type 'object'");
                return (int64_t)(uintptr_t)pa_str_repeat(l_str ? x.s : y.s, n);
            }
        }
        if (op != PA_ANY_ADD || x.kind != ANY_STR || y.kind != ANY_STR)
            pa_raise_c("TypeError", "unsupported operand type(s) for str");
        PyAdamasStr* s = pa_str_concat(x.s, y.s);
        return (int64_t)(uintptr_t)s;
    }

    bool numeric = (x.kind == ANY_INT || x.kind == ANY_FLOAT) &&
                   (y.kind == ANY_INT || y.kind == ANY_FLOAT);
    if (!numeric) pa_raise_c("TypeError", "unsupported operand type(s)");

    int use_float = (x.kind == ANY_FLOAT || y.kind == ANY_FLOAT);
    if (op == PA_ANY_DIV) use_float = 1;

    if (!use_float) {
        switch (op) {
            case PA_ANY_ADD: return (int64_t)((uint64_t)x.i + (uint64_t)y.i); /* wrap as int64 */
            case PA_ANY_SUB: return (int64_t)((uint64_t)x.i - (uint64_t)y.i);
            case PA_ANY_MUL: return (int64_t)((uint64_t)x.i * (uint64_t)y.i);
            case PA_ANY_FLOORDIV: return any_int_floordiv(x.i, y.i);
            case PA_ANY_MOD: return any_int_mod(x.i, y.i);
            default: break;
        }
    }

    double da = x.kind == ANY_FLOAT ? x.f : (double)x.i;
    double db = y.kind == ANY_FLOAT ? y.f : (double)y.i;
    double r;
    switch (op) {
        case PA_ANY_ADD: r = da + db; break;
        case PA_ANY_SUB: r = da - db; break;
        case PA_ANY_MUL: r = da * db; break;
        case PA_ANY_DIV:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float division by zero");
            r = da / db;
            break;
        case PA_ANY_FLOORDIV:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float floor division by zero");
            r = any_floor_div_d(da, db);
            break;
        case PA_ANY_MOD:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float modulo");
            r = any_mod_d(da, db);
            break;
        default:
            return 0;
    }
    {

        int64_t reused = any_reuse_float_box_untagged(a, r);

        if (!reused) reused = any_reuse_float_box_untagged(b, r);

        if (reused) return reused;

    }
    return any_float_box(r);
}

int64_t pa_any_arith(int64_t op, int64_t a, int64_t b, int64_t desc_a, int64_t desc_b) {
    if (pa_nanbox_int_tag && op <= 2) {
        const int a_int = (a == 0) || pa_nanbox_is_int(a);
        const int b_int = (b == 0) || pa_nanbox_is_int(b);
        if (a_int && b_int) {
            const int64_t x = a == 0 ? 0 : pa_nanbox_untag_int(a);
            const int64_t y = b == 0 ? 0 : pa_nanbox_untag_int(b);
            int64_t r;
            switch (op) {
                case 0: r = x + y; break;
                case 1: r = x - y; break;
                default: r = x * y; break;
            }
            return pa_any_encode_int(r);
        }
    }
    return pa_nanbox_encode_any_result(pa_any_arith_raw(op, a, b, desc_a, desc_b));
}

int64_t pa_any_neg(int64_t v, int64_t dv) {
    AnyVal a;
    any_decode_typed(v, dv, &a);
    if (a.kind == ANY_BIG) return (int64_t)(uintptr_t)pa_big_neg(any_big_ptr(a));
    if (a.kind == ANY_FLOAT) return any_float_box(-a.f);
    if (a.kind == ANY_INT) return (int64_t)(0u - (uint64_t)a.i);
    pa_raise_c("TypeError", "bad operand type for unary -");
    return 0;
}

/* Note: lists and tuples share PYADAMAS_RC_LIST, so untagged [..] == (..)
   compares elementwise. */
static int any_unknown_eq(int64_t a, int64_t b, int depth) {
    if (a == b) return 1;
    if (depth > 32) return 0;  /* guard against cyclic containers */
    {
        int64_t av = 0, bv = 0;
        const int abox = pa_any_intlike_box_value(a, &av);
        const int bbox = pa_any_intlike_box_value(b, &bv);
        if (abox || bbox) {
            if (abox && bbox) return av == bv;
            if (abox)
                return !pa_unknown_is_heap(b) && !pa_nanbox_is_int(b) && av == b;
            return !pa_unknown_is_heap(a) && !pa_nanbox_is_int(a) && bv == a;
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
    if (ha->kind == PYADAMAS_RC_ANYINT || hb->kind == PYADAMAS_RC_ANYINT) {
        int64_t av = a, bv = b;
        if (ha->kind == PYADAMAS_RC_ANYINT) av = *(int64_t*)(uintptr_t)a;
        if (hb->kind == PYADAMAS_RC_ANYINT) bv = *(int64_t*)(uintptr_t)b;
        if ((ha->kind == PYADAMAS_RC_ANYINT || !pa_unknown_is_heap(a)) &&
            (hb->kind == PYADAMAS_RC_ANYINT || !pa_unknown_is_heap(b)))
            return av == bv;
        return unknown_kind_value_eq(a, b, depth);
    }
    if (ha->kind == PYADAMAS_RC_BIGINT && hb->kind == PYADAMAS_RC_BIGINT)
        return pa_big_cmp((PyAdamasBig*)a, (PyAdamasBig*)b) == 0;
    if (ha->kind == PYADAMAS_RC_LIST && hb->kind == PYADAMAS_RC_LIST) {
        return unknown_kind_value_eq(a, b, depth);
    }
    return 0;
}

int64_t pa_any_cmp(int64_t op, int64_t a, int64_t b, int64_t desc_a, int64_t desc_b) {
    AnyVal x, y;
    any_decode_typed(a, desc_a, &x);
    any_decode_typed(b, desc_b, &y);
    int eq = 0, lt = 0, gt = 0;

    bool x_num = (x.kind == ANY_INT || x.kind == ANY_FLOAT);
    bool y_num = (y.kind == ANY_INT || y.kind == ANY_FLOAT);
    if (any_num(x) && any_num(y) && (x.kind == ANY_BIG || y.kind == ANY_BIG)) {
        int64_t c = any_big_cmp(x, y);
        eq = c == 0;
        lt = c == -1;
        gt = c == 1;
    } else if (x.kind == ANY_INT && y.kind == ANY_INT) {
        /* Compare ints exactly in int64 to avoid precision loss above 2^53. */
        eq = x.i == y.i;
        lt = x.i < y.i;
        gt = x.i > y.i;
    } else if (x_num && y_num) {
        double da = x.kind == ANY_FLOAT ? x.f : (double)x.i;
        double db = y.kind == ANY_FLOAT ? y.f : (double)y.i;
        eq = da == db;
        lt = da < db;
        gt = da > db;
    } else if (x.kind == ANY_STR && y.kind == ANY_STR) {
        int64_t c = pa_str_cmp(x.s, y.s);
        eq = c == 0;
        lt = c < 0;
        gt = c > 0;
    } else if (op == PA_ANY_EQ || op == PA_ANY_NE) {
        eq = any_unknown_eq(a, b, 0);
    } else {
        /* Synthesize ordering from __lt__ slot (slot 1) and equality. */
        int64_t(*fa)(int64_t, int64_t) =
            (int64_t(*)(int64_t, int64_t))pa_instance_dunder_fn((void*)(uintptr_t)a, 1);
        int64_t(*fb)(int64_t, int64_t) =
            (int64_t(*)(int64_t, int64_t))pa_instance_dunder_fn((void*)(uintptr_t)b, 1);
        if (!fa && !fb)
            pa_raise_c("TypeError", "unsupported comparison between different types");
        if (fa && fa(a, b)) lt = 1;
        else if (fb && fb(b, a)) gt = 1;
        else if (any_unknown_eq(a, b, 0)) eq = 1;
        else gt = 1;
    }
    switch (op) {
        case PA_ANY_EQ: return eq;
        case PA_ANY_NE: return !eq;
        case PA_ANY_LT: return lt;
        case PA_ANY_LE: return lt || eq;
        case PA_ANY_GT: return gt;
        case PA_ANY_GE: return gt || eq;
        default: return 0;
    }
}

/* Side-channel for unknown parameter tags across calls; callees consume and
   clear both fields and ignore them on length mismatch. */
PA_MT_TLS int64_t pa_ptag_in;
PA_MT_TLS int64_t pa_ptag_len;

static void any_decode_tag(int64_t v, int64_t tag, AnyVal* o) {
    if (tag == PA_TAG_HEAP) {
        PaDynamic value = pa_dyn_borrow(v, tag);
        v = value.v;
        tag = value.tag;
    }
    o->i = v;
    o->f = 0.0;
    o->s = NULL;
    switch (tag) {
        case PA_TAG_INT:
            if (pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
            o->i = v;
            o->kind = ANY_INT;
            return;
        case PA_TAG_FRAW:
            o->kind = ANY_FLOAT;
            memcpy(&o->f, &v, sizeof o->f);
            return;
        case PA_TAG_FBOX:
            o->kind = ANY_FLOAT;
            memcpy(&o->f, (void*)(uintptr_t)v, sizeof o->f);
            return;
        case PA_TAG_STR:
            o->kind = ANY_STR;
            o->s = (PyAdamasStr*)(uintptr_t)v;
            return;
        case PA_TAG_NONE:
            o->kind = ANY_OTHER;
            o->i = 0;
            return;
        case PA_TAG_BOOL:
            if (pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
            o->i = v;
            o->kind = ANY_INT;
            return;
        case PA_TAG_BYTES:
            o->kind = ANY_STR;
            o->s = (PyAdamasStr*)(uintptr_t)v;
            return;
        case PA_TAG_TUPLE:
        case PA_TAG_SET:
        case PA_TAG_CLASS:
            o->kind = ANY_OTHER;
            return;
        case PA_TAG_BIG:
            o->kind = ANY_BIG;
            return;
        case PA_TAG_HEAP: {
            PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
            if (h->kind == PYADAMAS_RC_CPYFLOAT) {
                o->kind = ANY_FLOAT;
                memcpy(&o->f, (void*)(uintptr_t)v, sizeof o->f);
            } else if (h->kind == PYADAMAS_RC_BIGINT) {
                o->kind = ANY_BIG;
            } else if (h->kind == PYADAMAS_RC_STR) {
                o->kind = ANY_STR;
                o->s = (PyAdamasStr*)(uintptr_t)v;
            } else {
                o->kind = ANY_OTHER;
            }
            return;
        }
        default:
            any_decode(v, o);
            return;
    }
}

int64_t pa_any_load_tag(int64_t v) {
    if (!pa_unknown_is_heap(v)) return PA_TAG_INT;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind == PYADAMAS_RC_CPYFLOAT) return PA_TAG_FBOX;
    if (h->kind == PYADAMAS_RC_STR) return PA_TAG_STR;
    if (h->kind == PYADAMAS_RC_BIGINT) return PA_TAG_BIG;
    return PA_TAG_HEAP;
}

/* Only the legacy boundary probes untyped words. A known tag is authoritative. */
PaDynamic pa_dyn_borrow(int64_t v, int64_t tag) {
    if (tag == PA_TAG_UNK) tag = pa_any_load_tag(v);
    if (tag == PA_TAG_HEAP && v) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)v - 1;
        if (h->kind == PYADAMAS_RC_ANYINT) return (PaDynamic){*(int64_t*)(uintptr_t)v, PA_TAG_INT};
        if (h->kind == PYADAMAS_RC_JSONBOOL) return (PaDynamic){*(int64_t*)(uintptr_t)v, PA_TAG_BOOL};
        if (h->kind == PYADAMAS_RC_JSONNULL) return (PaDynamic){0, PA_TAG_NONE};
    }
    return (PaDynamic){v, tag};
}

static int dyn_has_reference(PaDynamic value) {
    switch (value.tag) {
        case PA_TAG_FBOX: case PA_TAG_STR: case PA_TAG_HEAP: case PA_TAG_TUPLE:
        case PA_TAG_SET: case PA_TAG_BYTES: case PA_TAG_CLASS: case PA_TAG_BIG:
            return value.v != 0;
        default: return 0;
    }
}

PaDynamic pa_dyn_retain(PaDynamic value) {
    if (dyn_has_reference(value)) pa_rc_inc((void*)(uintptr_t)value.v);
    return value;
}

PaDynamic pa_dyn_move(PaDynamic* slot) {
    PaDynamic value = *slot;
    *slot = (PaDynamic){0, PA_TAG_NONE};
    return value;
}

void pa_dyn_release(PaDynamic* slot) {
    PaDynamic value = pa_dyn_move(slot);
    if (dyn_has_reference(value)) pa_rc_dec((void*)(uintptr_t)value.v);
}

/* Reuse a uniquely owned CPYFLOAT box in place (rc becomes 2: slot + result). */
static int64_t any_reuse_float_box_untagged(int64_t v, double d) {
    if (pa_rc_stats_on_fast || gc_sweeping) return 0;
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_CPYFLOAT || h->rc != 1) return 0;
    memcpy((void*)(uintptr_t)v, &d, sizeof d);
    h->rc = 2;
    return v;
}
static int64_t any_reuse_float_box(int64_t v, int64_t tag, double d, int64_t reuse_ok) {
    if (!reuse_ok || tag != PA_TAG_FBOX) return 0;
    if (pa_rc_stats_on_fast || gc_sweeping) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_CPYFLOAT || h->rc != 1) return 0;
    memcpy((void*)(uintptr_t)v, &d, sizeof d);
    h->rc = 2;
    return v;
}

static PaAnyPair any_pair_i64(int64_t v) { PaAnyPair p = {v, PA_TAG_INT}; return p; }
// Matches lower_any_big_binary. Do not use these opcodes with pa_any_arith.
enum { PA_ANY_BIT_AND, PA_ANY_BIT_OR, PA_ANY_BIT_XOR, PA_ANY_BIT_POW,
       PA_ANY_BIT_SHL, PA_ANY_BIT_SHR };

static int64_t any_word_bitop(int64_t op, int64_t a, int64_t b) {
    unsigned n = (unsigned)((uint64_t)b & 63);
    switch (op) {
        case PA_ANY_BIT_AND: return a & b;
        case PA_ANY_BIT_OR: return a | b;
        case PA_ANY_BIT_XOR: return a ^ b;
        // x86 shlq/sarq mask the count, even when its signed value is negative.
        case PA_ANY_BIT_SHL: return (int64_t)((uint64_t)a << n);
        case PA_ANY_BIT_SHR:
            return a >= 0 ? (int64_t)((uint64_t)a >> n)
                          : ~(int64_t)(~(uint64_t)a >> n);
        case PA_ANY_BIT_POW: return pa_pow_i64(a, b);
        default: panic_c("invalid dynamic bit operator"); return 0;
    }
}

static PaAnyPair any_big_binary(int64_t op, int64_t a, int64_t b, AnyVal x, AnyVal y,
                                bool u64_a, bool u64_b) {
    if (x.kind != ANY_BIG && y.kind != ANY_BIG)
        return any_pair_i64(any_word_bitop(op, a, b));
    if (!any_num(x) || !any_num(y) ||
        (op != PA_ANY_BIT_POW && (x.kind == ANY_FLOAT || y.kind == ANY_FLOAT)))
        pa_raise_c("TypeError", "unsupported operand type(s)");
    int64_t mark = pa_rc_mark();
    PyAdamasBig* p = u64_a ? pa_big_from_u64((uint64_t)a) : any_big_operand(x);
    if (u64_a) pa_rc_temp(p);
    PyAdamasBig* q = u64_b ? pa_big_from_u64((uint64_t)b) : any_big_operand(y);
    if (u64_b) pa_rc_temp(q);
    PyAdamasBig* r = NULL;
    switch (op) {
        case PA_ANY_BIT_AND: r = pa_big_and(p, q); break;
        case PA_ANY_BIT_OR: r = pa_big_or(p, q); break;
        case PA_ANY_BIT_XOR: r = pa_big_xor(p, q); break;
        case PA_ANY_BIT_POW: r = pa_big_pow(p, q); break;
        case PA_ANY_BIT_SHL: r = pa_big_lshift(p, q); break;
        case PA_ANY_BIT_SHR: r = pa_big_rshift(p, q); break;
        default: panic_c("invalid dynamic big operator");
    }
    pa_rc_cleanup(mark);
    return (PaAnyPair){(int64_t)(uintptr_t)r, PA_TAG_BIG};
}

static PaAnyPair any_invert(int64_t v, AnyVal x) {
    if (x.kind == ANY_BIG)
        return (PaAnyPair){(int64_t)(uintptr_t)pa_big_not(any_big_ptr(x)), PA_TAG_BIG};
    return any_pair_i64(~v);
}

int64_t pa_any_big_binary(int64_t op, int64_t a, int64_t b, int64_t da, int64_t db) {
    AnyVal x, y;
    any_decode_typed(a, da == 'u' ? 'i' : da, &x);
    any_decode_typed(b, db == 'u' ? 'i' : db, &y);
    return any_big_binary(op, a, b, x, y, da == 'u', db == 'u').v;
}

int64_t pa_any_invert(int64_t v, int64_t desc) {
    AnyVal x;
    any_decode_typed(v, desc, &x);
    return any_invert(v, x).v;
}

PaAnyPair pa_any_big_binary_t(int64_t op, int64_t a, int64_t tag_a, int64_t b, int64_t tag_b) {
    // -1 is an argument-only hint for statically u64 operands, not a stored tag.
    AnyVal x, y;
    any_decode_tag(a, tag_a == -1 ? PA_TAG_INT : tag_a, &x);
    any_decode_tag(b, tag_b == -1 ? PA_TAG_INT : tag_b, &y);
    return any_big_binary(op, a, b, x, y, tag_a == -1, tag_b == -1);
}

PaAnyPair pa_any_invert_t(int64_t v, int64_t tag) {
    AnyVal x;
    any_decode_tag(v, tag, &x);
    return any_invert(v, x);
}

static PaAnyPair any_pair_f64(double d) {
    PaAnyPair p = {any_float_box(d), PA_TAG_FBOX};
    return p;
}

PaAnyPair pa_any_arith_t(int64_t op, int64_t a, int64_t tag_a,
                         int64_t b, int64_t tag_b, int64_t reuse_ok) {
    AnyVal x, y;
    any_decode_tag(a, tag_a, &x);
    any_decode_tag(b, tag_b, &y);

    if (x.kind == ANY_BIG || y.kind == ANY_BIG) return any_big_arith(op, x, y);

    if (x.kind == ANY_STR || y.kind == ANY_STR) {
        if (op == PA_ANY_MUL) {
            int l_str = x.kind == ANY_STR, r_str = y.kind == ANY_STR;
            if (l_str || r_str) {
                AnyVal* o = l_str ? &y : &x;
                int64_t n = 0;
                int ok = 1;
                if (o->kind == ANY_INT) n = o->i;
                else if (o->kind == ANY_FLOAT) n = (int64_t)o->f;
                else if (o->kind == ANY_OTHER && !pa_unknown_is_heap(o->i)) n = o->i;
                else ok = 0;
                if (!ok)
                    pa_raise_c("TypeError",
                               "can't multiply sequence by non-int of type 'object'");
                PyAdamasStr* rp = pa_str_repeat(l_str ? x.s : y.s, n);
                PaAnyPair q = {(int64_t)(uintptr_t)rp, PA_TAG_STR};
                return q;
            }
        }
        if (op != PA_ANY_ADD || x.kind != ANY_STR || y.kind != ANY_STR)
            pa_raise_c("TypeError", "unsupported operand type(s) for str");
        PyAdamasStr* s = pa_str_concat(x.s, y.s);
        PaAnyPair p = {(int64_t)(uintptr_t)s, PA_TAG_STR};
        return p;
    }

    bool numeric = (x.kind == ANY_INT || x.kind == ANY_FLOAT) &&
                   (y.kind == ANY_INT || y.kind == ANY_FLOAT);
    if (!numeric) pa_raise_c("TypeError", "unsupported operand type(s)");

    int use_float = (x.kind == ANY_FLOAT || y.kind == ANY_FLOAT);
    if (op == PA_ANY_DIV) use_float = 1;

    if (!use_float) {
        switch (op) {
            case PA_ANY_ADD: return any_pair_i64((int64_t)((uint64_t)x.i + (uint64_t)y.i));
            case PA_ANY_SUB: return any_pair_i64((int64_t)((uint64_t)x.i - (uint64_t)y.i));
            case PA_ANY_MUL: return any_pair_i64((int64_t)((uint64_t)x.i * (uint64_t)y.i));
            case PA_ANY_FLOORDIV: return any_pair_i64(any_int_floordiv(x.i, y.i));
            case PA_ANY_MOD: return any_pair_i64(any_int_mod(x.i, y.i));
            default: break;
        }
    }

    double da = x.kind == ANY_FLOAT ? x.f : (double)x.i;
    double db = y.kind == ANY_FLOAT ? y.f : (double)y.i;
    double r = 0.0;
    switch (op) {
        case PA_ANY_ADD: r = da + db; break;
        case PA_ANY_SUB: r = da - db; break;
        case PA_ANY_MUL: r = da * db; break;
        case PA_ANY_DIV:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float division by zero");
            r = da / db; break;
        case PA_ANY_FLOORDIV:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float floor division by zero");
            r = any_floor_div_d(da, db); break;
        case PA_ANY_MOD:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float modulo");
            r = any_mod_d(da, db); break;
        default: break;
    }
    int64_t reused = any_reuse_float_box(a, tag_a, r, reuse_ok);
    if (!reused) reused = any_reuse_float_box(b, tag_b, r, reuse_ok);
    if (reused) { PaAnyPair p = {reused, PA_TAG_FBOX}; return p; }
    return any_pair_f64(r);
}

PaAnyPair pa_any_neg_t(int64_t v, int64_t tag, int64_t reuse_ok) {
    AnyVal a;
    any_decode_tag(v, tag, &a);
    if (a.kind == ANY_FLOAT) {
        int64_t reused = any_reuse_float_box(v, tag, -a.f, reuse_ok);
        if (reused) { PaAnyPair p = {reused, PA_TAG_FBOX}; return p; }
        return any_pair_f64(-a.f);
    }
    if (a.kind == ANY_BIG)
        return (PaAnyPair){(int64_t)(uintptr_t)pa_big_neg(any_big_ptr(a)), PA_TAG_BIG};
    if (a.kind == ANY_INT) return any_pair_i64((int64_t)(0u - (uint64_t)a.i));
    pa_raise_c("TypeError", "bad operand type for unary -");
    return any_pair_i64(0);
}

int64_t pa_any_cmp_t(int64_t op, int64_t a, int64_t tag_a,
                     int64_t b, int64_t tag_b) {
    AnyVal x, y;
    any_decode_tag(a, tag_a, &x);
    any_decode_tag(b, tag_b, &y);
    int eq = 0, lt = 0, gt = 0;
    bool x_num = (x.kind == ANY_INT || x.kind == ANY_FLOAT);
    bool y_num = (y.kind == ANY_INT || y.kind == ANY_FLOAT);
    if (any_num(x) && any_num(y) && (x.kind == ANY_BIG || y.kind == ANY_BIG)) {
        int64_t c = any_big_cmp(x, y);
        eq = c == 0;
        lt = c == -1;
        gt = c == 1;
    } else if (x.kind == ANY_INT && y.kind == ANY_INT) {
        eq = x.i == y.i;
        lt = x.i < y.i;
        gt = x.i > y.i;
    } else if (x_num && y_num) {
        double da = x.kind == ANY_FLOAT ? x.f : (double)x.i;
        double db = y.kind == ANY_FLOAT ? y.f : (double)y.i;
        eq = da == db;
        lt = da < db;
        gt = da > db;
    } else if (x.kind == ANY_STR && y.kind == ANY_STR) {
        int64_t c = pa_str_cmp(x.s, y.s);
        eq = c == 0;
        lt = c < 0;
        gt = c > 0;
    } else if (op == PA_ANY_EQ || op == PA_ANY_NE) {
        eq = any_unknown_eq(a, b, 0);
    } else {
        /* Synthesize ordering from __lt__ slot (slot 1) and equality. */
        int64_t(*fa)(int64_t, int64_t) =
            (int64_t(*)(int64_t, int64_t))pa_instance_dunder_fn((void*)(uintptr_t)a, 1);
        int64_t(*fb)(int64_t, int64_t) =
            (int64_t(*)(int64_t, int64_t))pa_instance_dunder_fn((void*)(uintptr_t)b, 1);
        if (!fa && !fb)
            pa_raise_c("TypeError", "unsupported comparison between different types");
        if (fa && fa(a, b)) lt = 1;
        else if (fb && fb(b, a)) gt = 1;
        else if (any_unknown_eq(a, b, 0)) eq = 1;
        else gt = 1;
    }
    switch (op) {
        case PA_ANY_EQ: return eq;
        case PA_ANY_NE: return !eq;
        case PA_ANY_LT: return lt;
        case PA_ANY_LE: return lt || eq;
        case PA_ANY_GT: return gt;
        case PA_ANY_GE: return gt || eq;
        default: return 0;
    }
}

int64_t pa_any_is_float_t(int64_t v, int64_t tag) {
    if (tag == PA_TAG_FBOX || tag == PA_TAG_FRAW) return 1;
    if (tag == PA_TAG_HEAP) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        return h->kind == PYADAMAS_RC_CPYFLOAT ? 1 : 0;
    }
    if (tag == PA_TAG_UNK) return pa_any_is_float(v);
    return 0;
}

double pa_any_to_f64_t(int64_t v, int64_t tag) {
    AnyVal a;
    any_decode_tag(v, tag, &a);
    switch (a.kind) {
        case ANY_FLOAT: return a.f;
        case ANY_INT: return (double)a.i;
        case ANY_BIG: return pa_big_to_f64((PyAdamasBig*)(uintptr_t)a.i);
        case ANY_STR:
            pa_raise_c("TypeError", "must be real number, not str");
            return 0.0;
        default: {
            double dv = 0.0;
            if (a.kind == ANY_OTHER && pa_dyn_call_float(a.i, &dv)) return dv;
            pa_raise_c("TypeError", "must be real number, not object");
            return 0.0;
        }
    }
}

int64_t pa_any_to_i64_t(int64_t v, int64_t tag) {
    AnyVal a;
    any_decode_tag(v, tag, &a);
    switch (a.kind) {
        case ANY_FLOAT:
            if (!isfinite(a.f) || a.f >= 9223372036854775808.0 ||
                a.f < -9223372036854775808.0)
                pa_int_from_f64_check(a.f);
            return (int64_t)a.f;
        case ANY_INT: return a.i;
        case ANY_BIG: return pa_big_to_i64((PyAdamasBig*)(uintptr_t)a.i);
        case ANY_STR:
            pa_raise_c("TypeError", "int() argument must be a number, not str");
            return 0;
        default:
            pa_raise_c("TypeError", "int() argument must be a number, not object");
            return 0;
    }
}


/* Runtime type codes and isinstance predicates.
   - Exact tags (NONE/BOOL/FBOX/STR/BYTES/TUPLE/SET/CLASS) resolve directly.
   - tag==HEAP inspects the object header kind.
   - tag==UNK runs the heap probe first, then inspects header kind.
   Known boundary: untagged heap values loaded from containers/fields share
   header kinds (tuple/list -> LIST, set/dict -> DICT, bytes/ASCII str -> STR);
   untagged non-heap values report INT. */
enum {
    PA_TYPE_NONE   = 0,
    PA_TYPE_BOOL   = 1,
    PA_TYPE_INT    = 2,
    PA_TYPE_FLOAT  = 3,
    PA_TYPE_STR    = 4,
    PA_TYPE_BYTES  = 5,
    PA_TYPE_LIST   = 6,
    PA_TYPE_DICT   = 7,
    PA_TYPE_TUPLE  = 8,
    PA_TYPE_SET    = 9,
    PA_TYPE_OBJECT = 10,
    PA_TYPE_CLASS  = 11,
    PA_TYPE_OTHER  = 12,
    PA_TYPE_BIG    = 13,
};

static int64_t any_type_from_heap(int64_t v) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    switch (h->kind) {
        case PYADAMAS_RC_STR: return PA_TYPE_STR;
        case PYADAMAS_RC_LIST: return PA_TYPE_LIST;
        case PYADAMAS_RC_DICT: return PA_TYPE_DICT;
        case PYADAMAS_RC_CPYFLOAT: return PA_TYPE_FLOAT;
        case PYADAMAS_RC_BIGINT: return PA_TYPE_BIG;
        case PYADAMAS_RC_OBJ_DATETIME: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_TIMEDELTA: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_PATH: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_DEQUE: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_FILE: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_AWAIT: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_TIMEOUT: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_COMPLEX: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_EXCVALUE: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_TB: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_RANDOM: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_MATCH: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_REGEX: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_PROC: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_POPEN: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_EVENT: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_LOCK: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_QUEUE: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_TASKGROUP: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_TEMPLATE: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_INTERP: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_VT: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_CHAN: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_SEM: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_INSTANCE: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_JSONNULL: return PA_TYPE_NONE;
        case PYADAMAS_RC_JSONBOOL: return PA_TYPE_BOOL;
        case PYADAMAS_RC_ANYINT: return PA_TYPE_INT;
        case PYADAMAS_RC_OBJ_GEN:
            return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_CLASS: {
            /* Only payloads matching PYADAMAS_CLASS_MAGIC are class objects. */
            if (h->size >= (int64_t)sizeof(PyAdamasClass)) {
                PyAdamasClass* c = (PyAdamasClass*)(uintptr_t)v;
                if (c->magic == PYADAMAS_CLASS_MAGIC) return PA_TYPE_CLASS;
            }
            return PA_TYPE_OBJECT;
        }
        default: return PA_TYPE_OBJECT;
    }
}

int64_t pa_any_type(int64_t v, int64_t tag) {
    switch (tag) {
        case PA_TAG_NONE: return PA_TYPE_NONE;
        case PA_TAG_BOOL: return PA_TYPE_BOOL;
        case PA_TAG_INT: return PA_TYPE_INT;
        case PA_TAG_FRAW: case PA_TAG_FBOX: return PA_TYPE_FLOAT;
        case PA_TAG_STR: return PA_TYPE_STR;
        case PA_TAG_BYTES: return PA_TYPE_BYTES;
        case PA_TAG_TUPLE: return PA_TYPE_TUPLE;
        case PA_TAG_SET: return PA_TYPE_SET;
        case PA_TAG_CLASS: return PA_TYPE_CLASS;
        case PA_TAG_BIG: return PA_TYPE_BIG;
        case PA_TAG_HEAP: return any_type_from_heap(v);
        default: /* PA_TAG_UNK */
            if (pa_nanbox_is_imm(v))
                return pa_nanbox_imm_payload(v) == 0 ? PA_TYPE_NONE : PA_TYPE_BOOL;
            if (!pa_unknown_is_heap(v)) return PA_TYPE_INT;
            return any_type_from_heap(v);
    }
}

PyAdamasStr* pa_any_type_name(int64_t v) {
    if (v >= 65536 && pa_unknown_is_heap(v) && pa_is_slice((void*)(uintptr_t)v))
        return str_new("slice", 5);
    int64_t t = pa_any_type(v, PA_TAG_UNK);
    if (t == PA_TYPE_CLASS) return pa_class_name_any(v);
    if (t == PA_TYPE_OBJECT) {
        PyAdamasStr* nm = pa_instance_type_name(v);
        if (nm) return nm;
        return str_new("object", 6);
    }
    const char* n = "object";
    switch (t) {
        case PA_TYPE_NONE: n = "NoneType"; break;
        case PA_TYPE_BOOL: n = "bool"; break;
        case PA_TYPE_INT: n = "int"; break;
        case PA_TYPE_FLOAT: n = "float"; break;
        case PA_TYPE_STR: n = "str"; break;
        case PA_TYPE_BYTES: n = "bytes"; break;
        case PA_TYPE_LIST: n = "list"; break;
        case PA_TYPE_DICT: n = "dict"; break;
        case PA_TYPE_TUPLE: n = "tuple"; break;
        case PA_TYPE_SET: n = "set"; break;
        case PA_TYPE_BIG: n = "int"; break;
        default: n = "object"; break;
    }
    return str_new(n, (int64_t)strlen(n));
}

int64_t pa_any_type_is(int64_t v, int64_t tag, int64_t code) {
    if (code == PA_TYPE_OBJECT) return 1;
    int64_t t;
    if (tag == PA_TAG_UNK) {
        if (pa_nanbox_is_imm(v))
            t = pa_nanbox_imm_payload(v) == 0 ? PA_TYPE_NONE : PA_TYPE_BOOL;
        else if (pa_nanbox_is_int(v)) t = PA_TYPE_INT;
        else if (!pa_unknown_is_heap(v)) t = PA_TYPE_INT;
        else t = any_type_from_heap(v);
    } else {
        t = pa_any_type(v, tag);
    }
    if (code == PA_TYPE_INT) return t == PA_TYPE_INT || t == PA_TYPE_BOOL || t == PA_TYPE_BIG;
    return t == code ? 1 : 0;
}
