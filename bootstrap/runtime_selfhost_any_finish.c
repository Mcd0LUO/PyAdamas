/* Float box cache, statistics and nanbox mode switches closing runtime/rt_any.c (6/6 remaining exports). */
#include "rt_internal.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern int64_t kernel_rt_any_fcache_slot(uint64_t bits);
extern int64_t kernel_rt_any_flag_bool(int64_t on);
extern int64_t kernel_rt_any_stats_init_should(int64_t done);
extern int64_t kernel_rt_any_stats_dump_action(int64_t dumped, int64_t stats_on);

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

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

#define ANY_FLOAT_CACHE_SLOTS 256
static int64_t pilot_any_fcache[ANY_FLOAT_CACHE_SLOTS];
static uint64_t pilot_any_fcache_bits[ANY_FLOAT_CACHE_SLOTS];
static void* pilot_any_fcache_roots[ANY_FLOAT_CACHE_SLOTS];
static int pilot_any_fcache_roots_ready;

static void pilot_any_fcache_roots_ensure(void) {
    if (pilot_any_fcache_roots_ready) return;
    pilot_any_fcache_roots_ready = 1;
    for (size_t i = 0; i < ANY_FLOAT_CACHE_SLOTS; ++i)
        pilot_any_fcache_roots[i] = (void*)&pilot_any_fcache[i];
    pa_gc_add_roots(pilot_any_fcache_roots, (int64_t)ANY_FLOAT_CACHE_SLOTS);
}

static int64_t pilot_any_float_box(double d) {
    int64_t* p = (int64_t*)rc_alloc((int64_t)sizeof(int64_t), NULL, NULL,
                                    PYADAMAS_RC_CPYFLOAT);
    memcpy(p, &d, sizeof d);
    return (int64_t)(uintptr_t)p;
}

int64_t pa_any_from_f64(double v) {
    if (pa_any_stats_on) ++pa_stat_any_from_f64;
    if (pa_mt_concurrent_mode()) return pilot_any_float_box(v);
    pilot_any_fcache_roots_ensure();
    uint64_t bits;
    memcpy(&bits, &v, sizeof bits);
    const size_t slot = (size_t)kernel_rt_any_fcache_slot(bits);
    if (pilot_any_fcache[slot]) {
        if (pilot_any_fcache_bits[slot] == bits) {
            if (pa_any_stats_on) ++pa_stat_any_from_f64_hit;
            pa_rc_inc((void*)(uintptr_t)pilot_any_fcache[slot]);
            return pilot_any_fcache[slot];
        }
        if (pa_any_stats_on) ++pa_stat_any_from_f64_alloc;
        return pilot_any_float_box(v);
    }
    if (pa_any_stats_on) ++pa_stat_any_from_f64_alloc;
    int64_t box = pilot_any_float_box(v);
    pilot_any_fcache[slot] = box;
    pilot_any_fcache_bits[slot] = bits;
    pa_rc_inc((void*)(uintptr_t)box);
    return box;
}
MARK(pa_any_from_f64);

void pa_any_float_cache_shutdown(void) {
    for (size_t i = 0; i < ANY_FLOAT_CACHE_SLOTS; ++i) {
        if (pilot_any_fcache[i]) {
            int64_t box = pilot_any_fcache[i];
            pilot_any_fcache[i] = 0;
            pa_rc_dec((void*)(uintptr_t)box);
        }
    }
}
MARK(pa_any_float_cache_shutdown);

void pa_any_stats_init(void) {
    static int done;
    if (kernel_rt_any_stats_init_should(done)) return;
    done = 1;
    pa_any_stats_on = getenv("PYADAMAS_ANY_STATS") != NULL;
    pa_nanbox_check_on = getenv("PYADAMAS_NANBOX_CHECK") != NULL;
    pa_nanbox_on = getenv("PYADAMAS_NANBOX") != NULL;
    pa_nanbox_int_tag = getenv("PYADAMAS_NANBOX_INT_TAG") != NULL;
    pa_nanbox_imm = getenv("PYADAMAS_NANBOX_IMM") != NULL;
}
MARK(pa_any_stats_init);

void pa_any_stats_dump(void) {
    static int dumped;
    int64_t act = kernel_rt_any_stats_dump_action(dumped, pa_any_stats_on ? 1 : 0);
    if (act < 0) return;
    dumped = 1;
    if (act == 0) return;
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
MARK(pa_any_stats_dump);

void pa_nanbox_set_mode(int on) {
    pa_nanbox_on = (int)kernel_rt_any_flag_bool(on);
}
MARK(pa_nanbox_set_mode);

void pa_nanbox_set_int_tag(int on) {
    pa_nanbox_int_tag = (int)kernel_rt_any_flag_bool(on);
}
MARK(pa_nanbox_set_int_tag);

/* 16-byte PaAnyPair return wrappers for any_num_cmp_mod.py helpers. */
extern int64_t pa_any_arith_t_v(int64_t op, int64_t a, int64_t tag_a,
                                int64_t b, int64_t tag_b, int64_t reuse_ok,
                                int64_t* out_tag);
extern int64_t pa_any_neg_t_v(int64_t v, int64_t tag, int64_t reuse_ok,
                              int64_t* out_tag);
extern int64_t pa_any_big_binary_t_v(int64_t op, int64_t a, int64_t tag_a,
                                     int64_t b, int64_t tag_b, int64_t* out_tag);
extern int64_t pa_any_invert_t_v(int64_t v, int64_t tag, int64_t* out_tag);

PaAnyPair pa_any_arith_t(int64_t op, int64_t a, int64_t tag_a,
                         int64_t b, int64_t tag_b, int64_t reuse_ok) {
    PaAnyPair r;
    /* Fast path for small non-negative ints in untyped/int arithmetic (+, -, *):
       avoids crossing into pa_any_arith_t_v and guarantees no int64 overflow. */
    if (__builtin_expect(!pa_nanbox_on && !pa_nanbox_int_tag && !pa_any_stats_on &&
                         (uint64_t)op <= 2 && (uint64_t)tag_a <= 1 && (uint64_t)tag_b <= 1 &&
                         (uint64_t)a < 65536 && (uint64_t)b < 65536, 1)) {
        r.v = op == 0 ? a + b : (op == 1 ? a - b : a * b);
        r.tag = 1;
        return r;
    }
    r.v = pa_any_arith_t_v(op, a, tag_a, b, tag_b, reuse_ok, &r.tag);
    return r;
}
MARK(pa_any_arith_t);

PaAnyPair pa_any_neg_t(int64_t v, int64_t tag, int64_t reuse_ok) {
    PaAnyPair r;
    r.v = pa_any_neg_t_v(v, tag, reuse_ok, &r.tag);
    return r;
}
MARK(pa_any_neg_t);

PaAnyPair pa_any_big_binary_t(int64_t op, int64_t a, int64_t tag_a,
                              int64_t b, int64_t tag_b) {
    PaAnyPair r;
    r.v = pa_any_big_binary_t_v(op, a, tag_a, b, tag_b, &r.tag);
    return r;
}
MARK(pa_any_big_binary_t);

PaAnyPair pa_any_invert_t(int64_t v, int64_t tag) {
    PaAnyPair r;
    r.v = pa_any_invert_t_v(v, tag, &r.tag);
    return r;
}
MARK(pa_any_invert_t);
