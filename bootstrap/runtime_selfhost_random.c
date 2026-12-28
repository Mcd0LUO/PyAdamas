/* P2-05: MT19937 Random instance kernels matching runtime/rt_random.c.
   Global RNG (r == NULL or pa_random_g*), auto time seeding, and libm
   distributions remain on the original C path. */
#define PA_RC_NO_INLINE
#include "rt_internal.h"
#include <stddef.h>

#define MT_N 624

struct PyAdamasRandom {
    uint32_t mt[MT_N];
    int64_t index;
};
_Static_assert(sizeof(PyAdamasRandom) == 2504 && offsetof(PyAdamasRandom, index) == 2496,
               "random payload layout changed");

extern int64_t kernel_rt_mt_seed_i64(uint32_t* state, int64_t seed);
extern double kernel_rt_mt_next_double(uint32_t* state, int64_t index,
                                       int64_t* out_index, int64_t capacity);
extern uint64_t kernel_rt_mt_getrandbits(uint32_t* state, int64_t index, int64_t bits,
                                         int64_t* out_index, int64_t capacity);
extern uint64_t kernel_rt_mt_randbelow(uint32_t* state, int64_t index, uint64_t n,
                                       int64_t* out_index, int64_t capacity);
extern int64_t kernel_rt_mt_shuffle(int64_t* data, int64_t n, uint32_t* state, int64_t index,
                                    int64_t* out_index, int64_t capacity);
extern double kernel_rt_uniform_from(double a, double b, double u);

extern __typeof__(pa_random_new_i64) original_pa_random_new_i64;
extern __typeof__(pa_random_seed_i64) original_pa_random_seed_i64;
extern __typeof__(pa_random_new) original_pa_random_new;
extern __typeof__(pa_random_seed) original_pa_random_seed;
extern __typeof__(pa_random_next) original_pa_random_next;
extern __typeof__(pa_random_getrandbits) original_pa_random_getrandbits;
extern __typeof__(pa_random_randint) original_pa_random_randint;
extern __typeof__(pa_random_randrange) original_pa_random_randrange;
extern __typeof__(pa_random_choice) original_pa_random_choice;
extern __typeof__(pa_random_shuffle) original_pa_random_shuffle;
extern __typeof__(pa_random_uniform) original_pa_random_uniform;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static __attribute__((noinline)) void seed_obj(PyAdamasRandom* r, int64_t seed) {
    int64_t next_idx = kernel_rt_mt_seed_i64(r->mt, seed);
    if (next_idx != MT_N) panic_c("invalid MT19937 seed index");
    r->index = next_idx;
}

static __attribute__((noinline)) uint64_t randbelow_obj(PyAdamasRandom* r, uint64_t n) {
    int64_t out_idx = r->index;
    uint64_t v = kernel_rt_mt_randbelow(r->mt, r->index, n, &out_idx, 1);
    if (out_idx < 0 || out_idx > MT_N) panic_c("invalid MT19937 index");
    r->index = out_idx;
    return v;
}

PyAdamasRandom* pa_random_new_i64(int64_t seed) {
    PyAdamasRandom* r = (PyAdamasRandom*)rc_alloc(
        (int64_t)sizeof(PyAdamasRandom), NULL, NULL, PYADAMAS_RC_OBJ_RANDOM);
    seed_obj(r, seed);
    return r;
}
MARK(pa_random_new_i64);

void pa_random_seed_i64(PyAdamasRandom* r, int64_t seed) {
    seed_obj(r, seed);
}
MARK(pa_random_seed_i64);

PyAdamasRandom* pa_random_new(int64_t seed) {
    if (seed == INT64_MIN) return original_pa_random_new(seed);
    return pa_random_new_i64(seed);
}
MARK(pa_random_new);

void pa_random_seed(PyAdamasRandom* r, int64_t seed) {
    if (seed == INT64_MIN) {
        original_pa_random_seed(r, seed);
        return;
    }
    seed_obj(r, seed);
}
MARK(pa_random_seed);

double pa_random_next(PyAdamasRandom* r) {
    int64_t out_idx = r->index;
    double v = kernel_rt_mt_next_double(r->mt, r->index, &out_idx, 1);
    if (out_idx < 0 || out_idx > MT_N) panic_c("invalid MT19937 index");
    r->index = out_idx;
    return v;
}
MARK(pa_random_next);

int64_t pa_random_getrandbits(PyAdamasRandom* r, int64_t k) {
    if (!r) return original_pa_random_getrandbits(r, k);
    if (k < 0) pa_raise_c("ValueError", "number of bits must be greater than zero");
    int64_t out_idx = r->index;
    uint64_t bits = kernel_rt_mt_getrandbits(r->mt, r->index, k, &out_idx, 1);
    if (out_idx < 0 || out_idx > MT_N) panic_c("invalid MT19937 index");
    r->index = out_idx;
    return (int64_t)(bits & 0x7fffffffffffffffULL);
}
MARK(pa_random_getrandbits);

int64_t pa_random_randint(PyAdamasRandom* r, int64_t a, int64_t b) {
    if (a > b) pa_raise_c("ValueError", "empty range for randrange()");
    uint64_t width = (uint64_t)b - (uint64_t)a + 1;
    return (int64_t)((uint64_t)a + randbelow_obj(r, width));
}
MARK(pa_random_randint);

int64_t pa_random_randrange(PyAdamasRandom* r, int64_t a, int64_t b, int64_t step) {
    if (!r) return original_pa_random_randrange(r, a, b, step);
    int64_t n;
    if (step > 0) {
        if (b <= a) pa_raise_c("ValueError", "empty range for randrange()");
        n = (b - a + step - 1) / step;
    } else {
        if (b >= a) pa_raise_c("ValueError", "empty range for randrange()");
        n = (a - b + (-step) - 1) / (-step);
    }
    int64_t k = (int64_t)randbelow_obj(r, (uint64_t)n);
    return a + step * k;
}
MARK(pa_random_randrange);

int64_t pa_random_choice(PyAdamasRandom* r, PyAdamasList* seq) {
    if (!seq || seq->len == 0)
        pa_raise_c("IndexError", "cannot choose from an empty sequence");
    return seq->data[randbelow_obj(r, (uint64_t)seq->len)];
}
MARK(pa_random_choice);

void pa_random_shuffle(PyAdamasRandom* r, PyAdamasList* seq) {
    if (seq->elem_kind == 2) pa_list_drop_bits(seq);
    if (seq->len <= 1) return;
    int64_t out_idx = r->index;
    int64_t done = kernel_rt_mt_shuffle(seq->data, seq->len, r->mt, r->index, &out_idx, 1);
    if (done != seq->len || out_idx < 0 || out_idx > MT_N) panic_c("invalid MT19937 shuffle");
    r->index = out_idx;
}
MARK(pa_random_shuffle);

double pa_random_uniform(PyAdamasRandom* r, double a, double b) {
    int64_t out_idx = r->index;
    double u = kernel_rt_mt_next_double(r->mt, r->index, &out_idx, 1);
    if (out_idx < 0 || out_idx > MT_N) panic_c("invalid MT19937 index");
    r->index = out_idx;
    return kernel_rt_uniform_from(a, b, u);
}
MARK(pa_random_uniform);
