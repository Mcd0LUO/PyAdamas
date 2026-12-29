/* Dynamic numeric comparison, arithmetic, boxing, and decode wrappers from
   runtime/rt_any.c (30/36 remaining exports; cache/stats/mode stay in C). */
#include "rt_internal.h"
#include <math.h>
#include <stdint.h>
#include <string.h>

extern int64_t kernel_rt_num_cmp_i64_f64(int64_t i, uint64_t bits);
extern int64_t kernel_rt_any_cmp_result(int64_t op, int64_t c);
extern int64_t kernel_rt_any_word_bitop(int64_t op, int64_t a, int64_t b);
extern int64_t kernel_rt_any_int_floordiv_ok(int64_t a, int64_t b);
extern uint64_t kernel_rt_any_encode_int_word(int64_t v, int64_t on, int64_t int_tag_on);
extern int64_t kernel_rt_any_nanbox_tag_class(uint64_t w, int64_t on, int64_t int_tag_on);
extern int64_t kernel_rt_any_arith_use_float(int64_t op, int64_t ka, int64_t kb);

extern int unknown_kind_value_eq(int64_t a, int64_t b, int depth);
extern int64_t pa_stat_any_to_f64;
extern int64_t pa_stat_any_heap_legacy;
extern int64_t pa_stat_any_small_int;
extern int64_t pa_stat_any_raw_word;
extern int64_t pa_stat_any_raw_double_like;
extern int64_t pa_stat_any_tagged;
extern int pa_nanbox_check_on;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

enum {
    PILOT_ANY_ADD = 0,
    PILOT_ANY_SUB = 1,
    PILOT_ANY_MUL = 2,
    PILOT_ANY_DIV = 3,
    PILOT_ANY_FLOORDIV = 4,
    PILOT_ANY_MOD = 5,
};

enum {
    PILOT_ANY_EQ = 0,
    PILOT_ANY_NE = 1,
    PILOT_ANY_LT = 2,
    PILOT_ANY_LE = 3,
    PILOT_ANY_GT = 4,
    PILOT_ANY_GE = 5,
};

enum {
    PILOT_BIT_AND = 0,
    PILOT_BIT_OR = 1,
    PILOT_BIT_XOR = 2,
    PILOT_BIT_POW = 3,
    PILOT_BIT_SHL = 4,
    PILOT_BIT_SHR = 5,
};

typedef enum {
    PILOT_KIND_INT = 0,
    PILOT_KIND_FLOAT = 1,
    PILOT_KIND_STR = 2,
    PILOT_KIND_OTHER = 3,
    PILOT_KIND_BIG = 4,
} PilotAnyKind;

typedef struct {
    PilotAnyKind kind;
    int64_t i;
    double f;
    PyAdamasStr* s;
} PilotAnyVal;

static void pilot_any_census(int64_t w) {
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
    const uint64_t exp = ((uint64_t)w >> 52) & 0x7FFULL;
    if (exp >= 0x7F0ULL) {
        ++pa_stat_any_raw_double_like;
        if (pa_nanbox_check_on)
            fprintf(stderr, "[nanbox-check] raw double-like word in unknown domain: 0x%016llx\n",
                    (unsigned long long)(uint64_t)w);
    }
}

static void pilot_any_decode(int64_t v, PilotAnyVal* o) {
    if (__builtin_expect(pa_any_stats_on, 0)) pilot_any_census(v);
    int64_t cls = kernel_rt_any_nanbox_tag_class((uint64_t)v, pa_nanbox_on, pa_nanbox_int_tag);
    if (cls == 1) {
        o->kind = PILOT_KIND_INT;
        o->i = pa_nanbox_untag_int(v);
        o->f = 0.0;
        o->s = NULL;
        return;
    }
    if (cls == 2) {
        const int64_t p = pa_nanbox_imm_payload(v);
        o->kind = PILOT_KIND_INT;
        o->i = p == 0 ? 0 : p - 1;
        o->f = 0.0;
        o->s = NULL;
        return;
    }
    if (cls == 3) {
        v = pa_nanbox_untag_ptr(v);
        o->kind = PILOT_KIND_OTHER;
        o->i = v;
        o->f = 0.0;
        o->s = NULL;
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        switch (h->kind) {
            case PYADAMAS_RC_BIGINT: o->kind = PILOT_KIND_BIG; break;
            case PYADAMAS_RC_CPYFLOAT:
                o->kind = PILOT_KIND_FLOAT;
                memcpy(&o->f, (void*)(uintptr_t)v, sizeof o->f);
                break;
            case PYADAMAS_RC_STR:
                o->kind = PILOT_KIND_STR;
                o->s = (PyAdamasStr*)(uintptr_t)v;
                break;
            case PYADAMAS_RC_ANYINT:
                o->kind = PILOT_KIND_INT;
                o->i = *(int64_t*)(uintptr_t)v;
                break;
            default: o->kind = PILOT_KIND_OTHER; break;
        }
        return;
    }
    o->kind = PILOT_KIND_INT;
    o->i = v;
    o->f = 0.0;
    o->s = NULL;
    if (!pa_unknown_is_heap(v)) return;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    switch (h->kind) {
        case PYADAMAS_RC_ANYINT:
        case PYADAMAS_RC_JSONBOOL:
            o->kind = PILOT_KIND_INT;
            o->i = *(int64_t*)(uintptr_t)v;
            return;
        case PYADAMAS_RC_BIGINT:
            o->kind = PILOT_KIND_BIG;
            return;
        case PYADAMAS_RC_CPYFLOAT:
            o->kind = PILOT_KIND_FLOAT;
            memcpy(&o->f, (void*)(uintptr_t)v, sizeof o->f);
            return;
        case PYADAMAS_RC_STR:
            o->kind = PILOT_KIND_STR;
            o->s = (PyAdamasStr*)(uintptr_t)v;
            return;
        default:
            o->kind = PILOT_KIND_OTHER;
            return;
    }
}

static void pilot_any_decode_typed(int64_t v, int64_t desc, PilotAnyVal* o) {
    if (desc != 'f' && pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    switch (desc) {
        case 'i':
            if (pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
            o->kind = PILOT_KIND_INT;
            o->i = v;
            o->f = 0.0;
            o->s = NULL;
            return;
        case 'f':
            o->kind = PILOT_KIND_FLOAT;
            o->i = 0;
            memcpy(&o->f, &v, sizeof o->f);
            o->s = NULL;
            return;
        case 's':
            o->kind = PILOT_KIND_STR;
            o->i = 0;
            o->f = 0.0;
            o->s = (PyAdamasStr*)(uintptr_t)v;
            return;
        case 'b':
        case 'o':
            o->kind = desc == 'b' ? PILOT_KIND_BIG : PILOT_KIND_OTHER;
            o->i = v;
            o->f = 0.0;
            o->s = NULL;
            return;
        default: break;
    }
    pilot_any_decode(v, o);
}

static void pilot_any_decode_tag(int64_t v, int64_t tag, PilotAnyVal* o) {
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
        case PA_TAG_BOOL:
            if (pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
            o->i = v;
            o->kind = PILOT_KIND_INT;
            return;
        case PA_TAG_FRAW:
            o->kind = PILOT_KIND_FLOAT;
            memcpy(&o->f, &v, sizeof o->f);
            return;
        case PA_TAG_FBOX:
            o->kind = PILOT_KIND_FLOAT;
            memcpy(&o->f, (void*)(uintptr_t)v, sizeof o->f);
            return;
        case PA_TAG_STR:
        case PA_TAG_BYTES:
            o->kind = PILOT_KIND_STR;
            o->s = (PyAdamasStr*)(uintptr_t)v;
            return;
        case PA_TAG_NONE:
            o->kind = PILOT_KIND_OTHER;
            o->i = 0;
            return;
        case PA_TAG_TUPLE:
        case PA_TAG_SET:
        case PA_TAG_CLASS:
            o->kind = PILOT_KIND_OTHER;
            return;
        case PA_TAG_BIG:
            o->kind = PILOT_KIND_BIG;
            return;
        case PA_TAG_HEAP: {
            PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
            if (h->kind == PYADAMAS_RC_CPYFLOAT) {
                o->kind = PILOT_KIND_FLOAT;
                memcpy(&o->f, (void*)(uintptr_t)v, sizeof o->f);
            } else if (h->kind == PYADAMAS_RC_BIGINT) {
                o->kind = PILOT_KIND_BIG;
            } else if (h->kind == PYADAMAS_RC_STR) {
                o->kind = PILOT_KIND_STR;
                o->s = (PyAdamasStr*)(uintptr_t)v;
            } else {
                o->kind = PILOT_KIND_OTHER;
            }
            return;
        }
        default:
            pilot_any_decode(v, o);
            return;
    }
}

static int64_t pilot_any_float_box(double d) {
    int64_t* p = (int64_t*)rc_alloc((int64_t)sizeof(int64_t), NULL, NULL,
                                    PYADAMAS_RC_CPYFLOAT);
    memcpy(p, &d, sizeof d);
    return (int64_t)(uintptr_t)p;
}

static inline int pilot_any_num(PilotAnyVal a) {
    return a.kind == PILOT_KIND_INT || a.kind == PILOT_KIND_FLOAT || a.kind == PILOT_KIND_BIG;
}

static inline PyAdamasBig* pilot_any_big_ptr(PilotAnyVal a) {
    return (PyAdamasBig*)(uintptr_t)a.i;
}

static PyAdamasBig* pilot_any_big_operand(PilotAnyVal a) {
    if (a.kind == PILOT_KIND_BIG) return pilot_any_big_ptr(a);
    PyAdamasBig* b = a.kind == PILOT_KIND_INT ? pa_big_from_i64(a.i) : pa_big_from_f64(a.f);
    pa_rc_temp(b);
    return b;
}

double pa_dyn_unbox_f64(int64_t w) {
    if (__builtin_expect(pa_any_stats_on, 0)) pilot_any_census(w);
    double d = 0.0;
    if (!w) return d;
    if ((uint64_t)w < 65536) return (double)(int64_t)w;
    if (!pa_unknown_is_heap(w)) return (double)(int64_t)w;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)w - 1;
    if (h->kind != PYADAMAS_RC_CPYFLOAT) return d;
    memcpy(&d, (void*)(uintptr_t)w, sizeof d);
    return d;
}
MARK(pa_dyn_unbox_f64);

int64_t pa_any_box_int(int64_t v) {
    int64_t* p = (int64_t*)rc_alloc((int64_t)sizeof(int64_t), NULL, NULL,
                                    PYADAMAS_RC_ANYINT);
    *p = v;
    return (int64_t)(uintptr_t)p;
}
MARK(pa_any_box_int);

int pa_any_int_box_value(int64_t v, int64_t* out) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_ANYINT) return 0;
    if (out) *out = *(int64_t*)(uintptr_t)v;
    return 1;
}
MARK(pa_any_int_box_value);

int pa_any_intlike_box_value(int64_t v, int64_t* out) {
    if (pa_any_int_box_value(v, out)) return 1;
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_JSONBOOL) return 0;
    if (out) *out = *(int64_t*)(uintptr_t)v;
    return 1;
}
MARK(pa_any_intlike_box_value);

int64_t pa_any_is_str(int64_t v) {
    PilotAnyVal a;
    pilot_any_decode(v, &a);
    return a.kind == PILOT_KIND_STR;
}
MARK(pa_any_is_str);

int64_t pa_any_encode_int(int64_t v) {
    if (!pa_nanbox_on || !pa_nanbox_int_tag || v == 0) return v;
    if (pa_unknown_is_heap_slow(v)) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        if (h->kind == PYADAMAS_RC_BIGINT) return pa_nanbox_tagged_ptr((void*)(uintptr_t)v);
        return v;
    }
    return (int64_t)kernel_rt_any_encode_int_word(v, pa_nanbox_on, pa_nanbox_int_tag);
}
MARK(pa_any_encode_int);

int64_t pa_any_encode_f64(double v) {
    return pa_any_from_f64(v);
}
MARK(pa_any_encode_f64);

int64_t pa_any_kind_probe(int64_t v) {
    PilotAnyVal a;
    pilot_any_decode(v, &a);
    return (int64_t)a.kind;
}
MARK(pa_any_kind_probe);

int64_t pa_any_is_float(int64_t v) {
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_CPYFLOAT ? 1 : 0;
}
MARK(pa_any_is_float);

int64_t pa_any_is_float_t(int64_t v, int64_t tag) {
    if (tag == PA_TAG_FBOX || tag == PA_TAG_FRAW) return 1;
    if (tag == PA_TAG_HEAP) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        return h->kind == PYADAMAS_RC_CPYFLOAT ? 1 : 0;
    }
    if (tag == PA_TAG_UNK) return pa_any_is_float(v);
    return 0;
}
MARK(pa_any_is_float_t);

int64_t pa_nanbox_print_prep(int64_t v) {
    if (!pa_nanbox_on) return v;
    if (v == 0) {
        pa_print_i64(0);
        return 0;
    }
    int64_t cls = kernel_rt_any_nanbox_tag_class((uint64_t)v, pa_nanbox_on, pa_nanbox_int_tag);
    if (cls == 1) {
        pa_print_i64(pa_nanbox_untag_int(v));
        return 0;
    }
    if (cls == 3) return pa_nanbox_untag_ptr(v);
    if (cls == 2) {
        const int64_t p = pa_nanbox_imm_payload(v);
        if (p == 0) pa_print_str(pa_str_from_none());
        else pa_print_str(pa_str_from_bool(p == 2 ? 1 : 0));
        return 0;
    }
    return v;
}
MARK(pa_nanbox_print_prep);

double pa_any_to_f64(int64_t v) {
    if (pa_any_stats_on) ++pa_stat_any_to_f64;
    PilotAnyVal a;
    pilot_any_decode(v, &a);
    switch (a.kind) {
        case PILOT_KIND_FLOAT: return a.f;
        case PILOT_KIND_INT: return (double)a.i;
        case PILOT_KIND_BIG: return pa_big_to_f64((PyAdamasBig*)(uintptr_t)a.i);
        case PILOT_KIND_STR:
            pa_raise_c("TypeError", "must be real number, not str");
            return 0.0;
        default: {
            double dv = 0.0;
            if (a.kind == PILOT_KIND_OTHER && pa_dyn_call_float(a.i, &dv)) return dv;
            pa_raise_c("TypeError", "must be real number, not object");
            return 0.0;
        }
    }
}
MARK(pa_any_to_f64);

double pa_any_to_f64_t(int64_t v, int64_t tag) {
    PilotAnyVal a;
    pilot_any_decode_tag(v, tag, &a);
    switch (a.kind) {
        case PILOT_KIND_FLOAT: return a.f;
        case PILOT_KIND_INT: return (double)a.i;
        case PILOT_KIND_BIG: return pa_big_to_f64((PyAdamasBig*)(uintptr_t)a.i);
        case PILOT_KIND_STR:
            pa_raise_c("TypeError", "must be real number, not str");
            return 0.0;
        default: {
            double dv = 0.0;
            if (a.kind == PILOT_KIND_OTHER && pa_dyn_call_float(a.i, &dv)) return dv;
            pa_raise_c("TypeError", "must be real number, not object");
            return 0.0;
        }
    }
}
MARK(pa_any_to_f64_t);

int64_t pa_any_to_i64(int64_t v) {
    PilotAnyVal a;
    pilot_any_decode(v, &a);
    switch (a.kind) {
        case PILOT_KIND_FLOAT:
            if (!isfinite(a.f) || a.f >= 9223372036854775808.0 ||
                a.f < -9223372036854775808.0)
                pa_int_from_f64_check(a.f);
            return (int64_t)a.f;
        case PILOT_KIND_INT: return a.i;
        case PILOT_KIND_BIG: return pa_big_to_i64((PyAdamasBig*)(uintptr_t)a.i);
        case PILOT_KIND_STR:
            pa_raise_c("TypeError", "int() argument must be a number, not str");
            return 0;
        default:
            pa_raise_c("TypeError", "int() argument must be a number, not object");
            return 0;
    }
}
MARK(pa_any_to_i64);

int64_t pa_any_to_i64_t(int64_t v, int64_t tag) {
    PilotAnyVal a;
    pilot_any_decode_tag(v, tag, &a);
    switch (a.kind) {
        case PILOT_KIND_FLOAT:
            if (!isfinite(a.f) || a.f >= 9223372036854775808.0 ||
                a.f < -9223372036854775808.0)
                pa_int_from_f64_check(a.f);
            return (int64_t)a.f;
        case PILOT_KIND_INT: return a.i;
        case PILOT_KIND_BIG: return pa_big_to_i64((PyAdamasBig*)(uintptr_t)a.i);
        case PILOT_KIND_STR:
            pa_raise_c("TypeError", "int() argument must be a number, not str");
            return 0;
        default:
            pa_raise_c("TypeError", "int() argument must be a number, not object");
            return 0;
    }
}
MARK(pa_any_to_i64_t);

int64_t pa_any_index_i64(int64_t v) {
    PilotAnyVal a;
    pilot_any_decode(v, &a);
    switch (a.kind) {
        case PILOT_KIND_INT: return a.i;
        case PILOT_KIND_BIG: return pa_big_to_i64((PyAdamasBig*)(uintptr_t)a.i);
        case PILOT_KIND_FLOAT:
            pa_raise_c("TypeError", "indices must be integers or slices, not float");
            return 0;
        case PILOT_KIND_STR:
            pa_raise_c("TypeError", "indices must be integers or slices, not str");
            return 0;
        default:
            pa_raise_c("TypeError", "indices must be integers or slices, not object");
            return 0;
    }
}
MARK(pa_any_index_i64);

PyAdamasBig* pa_any_to_big(int64_t v) {
    PilotAnyVal a;
    pilot_any_decode(v, &a);
    switch (a.kind) {
        case PILOT_KIND_BIG:
            pa_rc_inc(pilot_any_big_ptr(a));
            return pilot_any_big_ptr(a);
        case PILOT_KIND_INT: return pa_big_from_i64(a.i);
        case PILOT_KIND_FLOAT: return pa_big_from_f64(a.f);
        default: pa_raise_c("TypeError", "cannot convert object to big");
    }
    return NULL;
}
MARK(pa_any_to_big);

int64_t pa_num_cmp_i64_f64(int64_t i, double d) {
    uint64_t bits = 0;
    memcpy(&bits, &d, sizeof bits);
    return kernel_rt_num_cmp_i64_f64(i, bits);
}
MARK(pa_num_cmp_i64_f64);

static int pilot_numeric_compare(PilotAnyVal x, PilotAnyVal y) {
    if (x.kind == PILOT_KIND_BIG) {
        if (y.kind == PILOT_KIND_BIG) return (int)pa_big_cmp(pilot_any_big_ptr(x), pilot_any_big_ptr(y));
        if (y.kind == PILOT_KIND_FLOAT) return (int)pa_big_cmp_f64(pilot_any_big_ptr(x), y.f);
        return (int)pa_big_cmp_i64(pilot_any_big_ptr(x), y.i);
    }
    if (y.kind == PILOT_KIND_BIG || (x.kind == PILOT_KIND_FLOAT && y.kind == PILOT_KIND_INT)) {
        int cmp = pilot_numeric_compare(y, x);
        return cmp == PA_NUM_UNORDERED ? cmp : -cmp;
    }
    if (x.kind == PILOT_KIND_INT && y.kind == PILOT_KIND_INT) return (x.i > y.i) - (x.i < y.i);
    if (x.kind == PILOT_KIND_INT) return (int)pa_num_cmp_i64_f64(x.i, y.f);
    if (isnan(x.f) || isnan(y.f)) return PA_NUM_UNORDERED;
    return (x.f > y.f) - (x.f < y.f);
}

static PilotAnyVal pilot_numeric_word(int64_t word, int kind) {
    PilotAnyVal value;
    if (kind == 0) return (PilotAnyVal){.kind = PILOT_KIND_INT, .i = word};
    if (kind == 4) {
        value = (PilotAnyVal){.kind = PILOT_KIND_FLOAT};
        memcpy(&value.f, &word, sizeof value.f);
    } else {
        pilot_any_decode(word, &value);
    }
    return value;
}

int pa_num_cmp_words(int64_t a, int ka, int64_t b, int kb) {
    PilotAnyVal x = pilot_numeric_word(a, ka);
    PilotAnyVal y = pilot_numeric_word(b, kb);
    if (!pilot_any_num(x) || !pilot_any_num(y)) return PA_NUM_NONNUMERIC;
    return pilot_numeric_compare(x, y);
}
MARK(pa_num_cmp_words);

int pa_num_probe_key(int64_t word, int64_t kind, int64_t* key) {
    PilotAnyVal x;
    pilot_any_decode(word, &x);
    if (!pilot_any_num(x)) return 0;
    if (kind == 2) {
        double d;
        if (x.kind == PILOT_KIND_FLOAT) {
            d = x.f;
        } else if (x.kind == PILOT_KIND_BIG) {
            if (!pa_big_exact_f64(pilot_any_big_ptr(x), &d)) return 0;
        } else {
            d = (double)x.i;
            if (pa_num_cmp_i64_f64(x.i, d) != 0) return 0;
        }
        memcpy(key, &d, sizeof d);
        return 1;
    }
    if (x.kind == PILOT_KIND_FLOAT) {
        if (!(x.f >= -0x1p63 && x.f < 0x1p63)) return 0;
        *key = (int64_t)x.f;
        return pa_num_cmp_i64_f64(*key, x.f) == 0;
    }
    if (x.kind == PILOT_KIND_BIG) {
        *key = pa_big_to_i64(pilot_any_big_ptr(x));
        return pa_big_cmp_i64(pilot_any_big_ptr(x), *key) == 0;
    }
    *key = x.i;
    return 1;
}
MARK(pa_num_probe_key);

static int64_t pilot_any_int_floordiv(int64_t a, int64_t b) {
    int64_t st = kernel_rt_any_int_floordiv_ok(a, b);
    if (st == -1) { pa_panic_div0(); return 0; }
    if (st == -2) { pa_panic_overflow(); return 0; }
    int64_t q = a / b;
    int64_t r = a % b;
    if (r != 0 && ((r < 0) != (b < 0))) --q;
    return q;
}

static int64_t pilot_any_int_mod(int64_t a, int64_t b) {
    int64_t st = kernel_rt_any_int_floordiv_ok(a, b);
    if (st == -1) { pa_panic_div0(); return 0; }
    if (st == -2) return 0;
    int64_t r = a % b;
    if (r != 0 && ((r < 0) != (b < 0))) r += b;
    return r;
}

static int64_t pilot_reuse_float_box_untagged(int64_t v, double d) {
    if (pa_rc_stats_on_fast || gc_sweeping) return 0;
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_CPYFLOAT || h->rc != 1) return 0;
    memcpy((void*)(uintptr_t)v, &d, sizeof d);
    h->rc = 2;
    return v;
}

static int64_t pilot_reuse_float_box(int64_t v, int64_t tag, double d, int64_t reuse_ok) {
    if (!reuse_ok || tag != PA_TAG_FBOX) return 0;
    if (pa_rc_stats_on_fast || gc_sweeping) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_CPYFLOAT || h->rc != 1) return 0;
    memcpy((void*)(uintptr_t)v, &d, sizeof d);
    h->rc = 2;
    return v;
}

static PaAnyPair pilot_any_big_arith(int64_t op, PilotAnyVal x, PilotAnyVal y) {
    if (!pilot_any_num(x) || !pilot_any_num(y))
        pa_raise_c("TypeError", "unsupported operand type(s)");
    int64_t mark = pa_rc_mark();
    PyAdamasBig* a = pilot_any_big_operand(x);
    PyAdamasBig* b = pilot_any_big_operand(y);
    PyAdamasBig* r = NULL;
    switch (op) {
        case PILOT_ANY_ADD: r = pa_big_add(a, b); break;
        case PILOT_ANY_SUB: r = pa_big_sub(a, b); break;
        case PILOT_ANY_MUL: r = pa_big_mul(a, b); break;
        case PILOT_ANY_FLOORDIV: r = pa_big_floordiv(a, b); break;
        case PILOT_ANY_MOD: r = pa_big_mod(a, b); break;
        case PILOT_ANY_DIV: {
            double d = pa_big_truediv(a, b);
            pa_rc_cleanup(mark);
            return (PaAnyPair){pilot_any_float_box(d), PA_TAG_FBOX};
        }
        default: pa_raise_c("TypeError", "unsupported big arithmetic operation");
    }
    pa_rc_cleanup(mark);
    return (PaAnyPair){(int64_t)(uintptr_t)r, PA_TAG_BIG};
}

static int64_t pilot_any_arith_raw(int64_t op, int64_t a, int64_t b, int64_t desc_a, int64_t desc_b) {
    PilotAnyVal x, y;
    pilot_any_decode_typed(a, desc_a, &x);
    pilot_any_decode_typed(b, desc_b, &y);
    if (x.kind == PILOT_KIND_BIG || y.kind == PILOT_KIND_BIG)
        return pilot_any_big_arith(op, x, y).v;
    if (x.kind == PILOT_KIND_STR || y.kind == PILOT_KIND_STR) {
        if (op == PILOT_ANY_MUL) {
            int l_str = x.kind == PILOT_KIND_STR;
            PilotAnyVal* o = l_str ? &y : &x;
            int64_t n = 0;
            int ok = 1;
            if (o->kind == PILOT_KIND_INT) n = o->i;
            else if (o->kind == PILOT_KIND_FLOAT) n = (int64_t)o->f;
            else if (o->kind == PILOT_KIND_OTHER && !pa_unknown_is_heap(o->i)) n = o->i;
            else ok = 0;
            if (!ok)
                pa_raise_c("TypeError", "can't multiply sequence by non-int of type 'object'");
            return (int64_t)(uintptr_t)pa_str_repeat(l_str ? x.s : y.s, n);
        }
        if (op != PILOT_ANY_ADD || x.kind != PILOT_KIND_STR || y.kind != PILOT_KIND_STR)
            pa_raise_c("TypeError", "unsupported operand type(s) for str");
        return (int64_t)(uintptr_t)pa_str_concat(x.s, y.s);
    }
    if (!((x.kind == PILOT_KIND_INT || x.kind == PILOT_KIND_FLOAT) &&
          (y.kind == PILOT_KIND_INT || y.kind == PILOT_KIND_FLOAT)))
        pa_raise_c("TypeError", "unsupported operand type(s)");
    if (!kernel_rt_any_arith_use_float(op, (int64_t)x.kind, (int64_t)y.kind)) {
        switch (op) {
            case PILOT_ANY_ADD: return (int64_t)((uint64_t)x.i + (uint64_t)y.i);
            case PILOT_ANY_SUB: return (int64_t)((uint64_t)x.i - (uint64_t)y.i);
            case PILOT_ANY_MUL: return (int64_t)((uint64_t)x.i * (uint64_t)y.i);
            case PILOT_ANY_FLOORDIV: return pilot_any_int_floordiv(x.i, y.i);
            case PILOT_ANY_MOD: return pilot_any_int_mod(x.i, y.i);
            default: break;
        }
    }
    double da = x.kind == PILOT_KIND_FLOAT ? x.f : (double)x.i;
    double db = y.kind == PILOT_KIND_FLOAT ? y.f : (double)y.i;
    double r = 0.0;
    switch (op) {
        case PILOT_ANY_ADD: r = da + db; break;
        case PILOT_ANY_SUB: r = da - db; break;
        case PILOT_ANY_MUL: r = da * db; break;
        case PILOT_ANY_DIV:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float division by zero");
            r = da / db; break;
        case PILOT_ANY_FLOORDIV:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float floor division by zero");
            r = pa_math_floor_div(da, db); break;
        case PILOT_ANY_MOD:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float modulo");
            r = pa_math_float_mod(da, db); break;
        default: return 0;
    }
    int64_t reused = pilot_reuse_float_box_untagged(a, r);
    if (!reused) reused = pilot_reuse_float_box_untagged(b, r);
    if (reused) return reused;
    return pilot_any_float_box(r);
}

int64_t pa_any_arith(int64_t op, int64_t a, int64_t b, int64_t desc_a, int64_t desc_b) {
    if (pa_nanbox_int_tag && op <= 2) {
        const int a_int = (a == 0) || pa_nanbox_is_int(a);
        const int b_int = (b == 0) || pa_nanbox_is_int(b);
        if (a_int && b_int) {
            const int64_t x = a == 0 ? 0 : pa_nanbox_untag_int(a);
            const int64_t y = b == 0 ? 0 : pa_nanbox_untag_int(b);
            int64_t r = op == 0 ? x + y : (op == 1 ? x - y : x * y);
            return pa_any_encode_int(r);
        }
    }
    int64_t r = pilot_any_arith_raw(op, a, b, desc_a, desc_b);
    if (!pa_nanbox_int_tag || r == 0 || pa_unknown_is_heap_slow(r)) return r;
    return pa_any_encode_int(r);
}
MARK(pa_any_arith);

PaAnyPair pa_any_arith_t(int64_t op, int64_t a, int64_t tag_a,
                         int64_t b, int64_t tag_b, int64_t reuse_ok) {
    PilotAnyVal x, y;
    pilot_any_decode_tag(a, tag_a, &x);
    pilot_any_decode_tag(b, tag_b, &y);
    if (x.kind == PILOT_KIND_BIG || y.kind == PILOT_KIND_BIG)
        return pilot_any_big_arith(op, x, y);
    if (x.kind == PILOT_KIND_STR || y.kind == PILOT_KIND_STR) {
        if (op == PILOT_ANY_MUL) {
            int l_str = x.kind == PILOT_KIND_STR;
            PilotAnyVal* o = l_str ? &y : &x;
            int64_t n = 0;
            int ok = 1;
            if (o->kind == PILOT_KIND_INT) n = o->i;
            else if (o->kind == PILOT_KIND_FLOAT) n = (int64_t)o->f;
            else if (o->kind == PILOT_KIND_OTHER && !pa_unknown_is_heap(o->i)) n = o->i;
            else ok = 0;
            if (!ok)
                pa_raise_c("TypeError", "can't multiply sequence by non-int of type 'object'");
            PyAdamasStr* rp = pa_str_repeat(l_str ? x.s : y.s, n);
            return (PaAnyPair){(int64_t)(uintptr_t)rp, PA_TAG_STR};
        }
        if (op != PILOT_ANY_ADD || x.kind != PILOT_KIND_STR || y.kind != PILOT_KIND_STR)
            pa_raise_c("TypeError", "unsupported operand type(s) for str");
        PyAdamasStr* s = pa_str_concat(x.s, y.s);
        return (PaAnyPair){(int64_t)(uintptr_t)s, PA_TAG_STR};
    }
    if (!((x.kind == PILOT_KIND_INT || x.kind == PILOT_KIND_FLOAT) &&
          (y.kind == PILOT_KIND_INT || y.kind == PILOT_KIND_FLOAT)))
        pa_raise_c("TypeError", "unsupported operand type(s)");
    if (!kernel_rt_any_arith_use_float(op, (int64_t)x.kind, (int64_t)y.kind)) {
        switch (op) {
            case PILOT_ANY_ADD: return (PaAnyPair){(int64_t)((uint64_t)x.i + (uint64_t)y.i), PA_TAG_INT};
            case PILOT_ANY_SUB: return (PaAnyPair){(int64_t)((uint64_t)x.i - (uint64_t)y.i), PA_TAG_INT};
            case PILOT_ANY_MUL: return (PaAnyPair){(int64_t)((uint64_t)x.i * (uint64_t)y.i), PA_TAG_INT};
            case PILOT_ANY_FLOORDIV: return (PaAnyPair){pilot_any_int_floordiv(x.i, y.i), PA_TAG_INT};
            case PILOT_ANY_MOD: return (PaAnyPair){pilot_any_int_mod(x.i, y.i), PA_TAG_INT};
            default: break;
        }
    }
    double da = x.kind == PILOT_KIND_FLOAT ? x.f : (double)x.i;
    double db = y.kind == PILOT_KIND_FLOAT ? y.f : (double)y.i;
    double r = 0.0;
    switch (op) {
        case PILOT_ANY_ADD: r = da + db; break;
        case PILOT_ANY_SUB: r = da - db; break;
        case PILOT_ANY_MUL: r = da * db; break;
        case PILOT_ANY_DIV:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float division by zero");
            r = da / db; break;
        case PILOT_ANY_FLOORDIV:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float floor division by zero");
            r = pa_math_floor_div(da, db); break;
        case PILOT_ANY_MOD:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float modulo");
            r = pa_math_float_mod(da, db); break;
        default: break;
    }
    int64_t reused = pilot_reuse_float_box(a, tag_a, r, reuse_ok);
    if (!reused) reused = pilot_reuse_float_box(b, tag_b, r, reuse_ok);
    if (reused) return (PaAnyPair){reused, PA_TAG_FBOX};
    return (PaAnyPair){pilot_any_float_box(r), PA_TAG_FBOX};
}
MARK(pa_any_arith_t);

int64_t pa_any_neg(int64_t v, int64_t dv) {
    PilotAnyVal a;
    pilot_any_decode_typed(v, dv, &a);
    if (a.kind == PILOT_KIND_BIG) return (int64_t)(uintptr_t)pa_big_neg(pilot_any_big_ptr(a));
    if (a.kind == PILOT_KIND_FLOAT) return pilot_any_float_box(-a.f);
    if (a.kind == PILOT_KIND_INT) return (int64_t)(0u - (uint64_t)a.i);
    pa_raise_c("TypeError", "bad operand type for unary -");
    return 0;
}
MARK(pa_any_neg);

PaAnyPair pa_any_neg_t(int64_t v, int64_t tag, int64_t reuse_ok) {
    PilotAnyVal a;
    pilot_any_decode_tag(v, tag, &a);
    if (a.kind == PILOT_KIND_FLOAT) {
        int64_t reused = pilot_reuse_float_box(v, tag, -a.f, reuse_ok);
        if (reused) return (PaAnyPair){reused, PA_TAG_FBOX};
        return (PaAnyPair){pilot_any_float_box(-a.f), PA_TAG_FBOX};
    }
    if (a.kind == PILOT_KIND_BIG)
        return (PaAnyPair){(int64_t)(uintptr_t)pa_big_neg(pilot_any_big_ptr(a)), PA_TAG_BIG};
    if (a.kind == PILOT_KIND_INT) return (PaAnyPair){(int64_t)(0u - (uint64_t)a.i), PA_TAG_INT};
    pa_raise_c("TypeError", "bad operand type for unary -");
    return (PaAnyPair){0, PA_TAG_INT};
}
MARK(pa_any_neg_t);

static int pilot_unknown_eq(int64_t a, int64_t b, int depth) {
    if (a == b) return 1;
    int64_t av = 0, bv = 0;
    const int abox = pa_any_intlike_box_value(a, &av);
    const int bbox = pa_any_intlike_box_value(b, &bv);
    if (abox || bbox) {
        if (abox && bbox) return av == bv;
        if (abox) return !pa_unknown_is_heap(b) && !pa_nanbox_is_int(b) && av == b;
        return !pa_unknown_is_heap(a) && !pa_nanbox_is_int(a) && bv == a;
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
        int64_t av2 = a, bv2 = b;
        if (ha->kind == PYADAMAS_RC_ANYINT) av2 = *(int64_t*)(uintptr_t)a;
        if (hb->kind == PYADAMAS_RC_ANYINT) bv2 = *(int64_t*)(uintptr_t)b;
        if ((ha->kind == PYADAMAS_RC_ANYINT || !pa_unknown_is_heap(a)) &&
            (hb->kind == PYADAMAS_RC_ANYINT || !pa_unknown_is_heap(b)))
            return av2 == bv2;
        return unknown_kind_value_eq(a, b, depth);
    }
    if (ha->kind == PYADAMAS_RC_BIGINT && hb->kind == PYADAMAS_RC_BIGINT)
        return pa_big_cmp((PyAdamasBig*)a, (PyAdamasBig*)b) == 0;
    if (ha->kind == PYADAMAS_RC_LIST && hb->kind == PYADAMAS_RC_LIST)
        return unknown_kind_value_eq(a, b, depth);
    return 0;
}

static int64_t pilot_any_compare(int64_t op, int64_t a, int64_t b, PilotAnyVal x, PilotAnyVal y) {
    int c = PA_NUM_UNORDERED;
    if (pilot_any_num(x) && pilot_any_num(y)) {
        c = pilot_numeric_compare(x, y);
    } else if (x.kind == PILOT_KIND_STR && y.kind == PILOT_KIND_STR) {
        int64_t sc = pa_str_cmp(x.s, y.s);
        c = sc < 0 ? -1 : (sc > 0 ? 1 : 0);
    } else if (op == PILOT_ANY_EQ || op == PILOT_ANY_NE) {
        c = pilot_unknown_eq(a, b, 0) ? 0 : PA_NUM_UNORDERED;
    } else {
        int64_t(*fa)(int64_t, int64_t) =
            (int64_t(*)(int64_t, int64_t))pa_instance_dunder_fn((void*)(uintptr_t)a, 1);
        int64_t(*fb)(int64_t, int64_t) =
            (int64_t(*)(int64_t, int64_t))pa_instance_dunder_fn((void*)(uintptr_t)b, 1);
        if (!fa && !fb)
            pa_raise_c("TypeError", "unsupported comparison between different types");
        if (fa && fa(a, b)) c = -1;
        else if (fb && fb(b, a)) c = 1;
        else if (pilot_unknown_eq(a, b, 0)) c = 0;
        else c = 1;
    }
    return kernel_rt_any_cmp_result(op, (int64_t)c);
}

int64_t pa_any_cmp(int64_t op, int64_t a, int64_t b, int64_t desc_a, int64_t desc_b) {
    PilotAnyVal x, y;
    pilot_any_decode_typed(a, desc_a, &x);
    pilot_any_decode_typed(b, desc_b, &y);
    return pilot_any_compare(op, a, b, x, y);
}
MARK(pa_any_cmp);

int64_t pa_any_cmp_t(int64_t op, int64_t a, int64_t tag_a, int64_t b, int64_t tag_b) {
    PilotAnyVal x, y;
    pilot_any_decode_tag(a, tag_a, &x);
    pilot_any_decode_tag(b, tag_b, &y);
    return pilot_any_compare(op, a, b, x, y);
}
MARK(pa_any_cmp_t);

static PaAnyPair pilot_any_big_binary(int64_t op, int64_t a, int64_t b,
                                      PilotAnyVal x, PilotAnyVal y,
                                      int u64_a, int u64_b) {
    if (x.kind != PILOT_KIND_BIG && y.kind != PILOT_KIND_BIG) {
        int64_t r = op == PILOT_BIT_POW ? pa_pow_i64(a, b) : kernel_rt_any_word_bitop(op, a, b);
        if (op > PILOT_BIT_SHR || op < 0) panic_c("invalid dynamic bit operator");
        return (PaAnyPair){r, PA_TAG_INT};
    }
    if (!pilot_any_num(x) || !pilot_any_num(y) ||
        (op != PILOT_BIT_POW && (x.kind == PILOT_KIND_FLOAT || y.kind == PILOT_KIND_FLOAT)))
        pa_raise_c("TypeError", "unsupported operand type(s)");
    int64_t mark = pa_rc_mark();
    PyAdamasBig* p = u64_a ? pa_big_from_u64((uint64_t)a) : pilot_any_big_operand(x);
    if (u64_a) pa_rc_temp(p);
    PyAdamasBig* q = u64_b ? pa_big_from_u64((uint64_t)b) : pilot_any_big_operand(y);
    if (u64_b) pa_rc_temp(q);
    PyAdamasBig* r = NULL;
    switch (op) {
        case PILOT_BIT_AND: r = pa_big_and(p, q); break;
        case PILOT_BIT_OR: r = pa_big_or(p, q); break;
        case PILOT_BIT_XOR: r = pa_big_xor(p, q); break;
        case PILOT_BIT_POW: r = pa_big_pow(p, q); break;
        case PILOT_BIT_SHL: r = pa_big_lshift(p, q); break;
        case PILOT_BIT_SHR: r = pa_big_rshift(p, q); break;
        default: panic_c("invalid dynamic big operator");
    }
    pa_rc_cleanup(mark);
    return (PaAnyPair){(int64_t)(uintptr_t)r, PA_TAG_BIG};
}

int64_t pa_any_big_binary(int64_t op, int64_t a, int64_t b, int64_t da, int64_t db) {
    PilotAnyVal x, y;
    pilot_any_decode_typed(a, da == 'u' ? 'i' : da, &x);
    pilot_any_decode_typed(b, db == 'u' ? 'i' : db, &y);
    return pilot_any_big_binary(op, a, b, x, y, da == 'u', db == 'u').v;
}
MARK(pa_any_big_binary);

PaAnyPair pa_any_big_binary_t(int64_t op, int64_t a, int64_t tag_a, int64_t b, int64_t tag_b) {
    PilotAnyVal x, y;
    pilot_any_decode_tag(a, tag_a == -1 ? PA_TAG_INT : tag_a, &x);
    pilot_any_decode_tag(b, tag_b == -1 ? PA_TAG_INT : tag_b, &y);
    return pilot_any_big_binary(op, a, b, x, y, tag_a == -1, tag_b == -1);
}
MARK(pa_any_big_binary_t);

int64_t pa_any_invert(int64_t v, int64_t desc) {
    PilotAnyVal x;
    pilot_any_decode_typed(v, desc, &x);
    if (x.kind == PILOT_KIND_BIG) return (int64_t)(uintptr_t)pa_big_not(pilot_any_big_ptr(x));
    return ~v;
}
MARK(pa_any_invert);

PaAnyPair pa_any_invert_t(int64_t v, int64_t tag) {
    PilotAnyVal x;
    pilot_any_decode_tag(v, tag, &x);
    if (x.kind == PILOT_KIND_BIG)
        return (PaAnyPair){(int64_t)(uintptr_t)pa_big_not(pilot_any_big_ptr(x)), PA_TAG_BIG};
    return (PaAnyPair){~v, PA_TAG_INT};
}
MARK(pa_any_invert_t);
