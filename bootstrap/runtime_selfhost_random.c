/* Complete MT19937 runtime bridge backed by self-hosted leaf kernels.
   Owns the single module-level g_rng so every pa_random_* entry point uses
   the same PRNG state and kernel implementation without original_* fallbacks. */
#define PA_RC_NO_INLINE
#include "rt_internal.h"
#include <math.h>
#include <stddef.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>

#define MT_N 624
#define NV_MAGICCONST 1.7155277699214135
#define SG_MAGICCONST 2.504077396776274
#define LOG4_CONST 1.3862943611198906
#define E_CONST 2.718281828459045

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

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static PyAdamasRandom g_rng;
static int g_rng_ready = 0;

static __attribute__((noinline)) void seed_obj(PyAdamasRandom* r, int64_t seed) {
    int64_t next_idx = kernel_rt_mt_seed_i64(r->mt, seed);
    if (next_idx != MT_N) panic_c("invalid MT19937 seed index");
    r->index = next_idx;
}

static __attribute__((noinline)) double next_double_obj(PyAdamasRandom* r) {
    int64_t out_idx = r->index;
    double v = kernel_rt_mt_next_double(r->mt, r->index, &out_idx, 1);
    if (out_idx < 0 || out_idx > MT_N) panic_c("invalid MT19937 index");
    r->index = out_idx;
    return v;
}

static __attribute__((noinline)) uint32_t next32_obj(PyAdamasRandom* r) {
    int64_t out_idx = r->index;
    uint64_t w = kernel_rt_mt_getrandbits(r->mt, r->index, 32, &out_idx, 1);
    if (out_idx < 0 || out_idx > MT_N) panic_c("invalid MT19937 index");
    r->index = out_idx;
    return (uint32_t)w;
}

static __attribute__((noinline)) uint64_t randbelow_obj(PyAdamasRandom* r, uint64_t n) {
    int64_t out_idx = r->index;
    uint64_t v = kernel_rt_mt_randbelow(r->mt, r->index, n, &out_idx, 1);
    if (out_idx < 0 || out_idx > MT_N) panic_c("invalid MT19937 index");
    r->index = out_idx;
    return v;
}

static void mt_time_seed_obj(PyAdamasRandom* r) {
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    uint64_t x = (uint64_t)ts.tv_nsec ^ ((uint64_t)ts.tv_sec << 20) ^
                 ((uint64_t)getpid() << 40);
    seed_obj(r, (int64_t)(x >> 1));
}

static PyAdamasRandom* global_rng(void) {
    if (!g_rng_ready) {
        mt_time_seed_obj(&g_rng);
        g_rng_ready = 1;
    }
    return &g_rng;
}

static inline PyAdamasRandom* rng_of(PyAdamasRandom* r) {
    return r ? r : global_rng();
}

static PyAdamasRandom* random_alloc(void) {
    return (PyAdamasRandom*)rc_alloc((int64_t)sizeof(PyAdamasRandom), NULL, NULL,
                                     PYADAMAS_RC_OBJ_RANDOM);
}

PyAdamasRandom* pa_random_new_i64(int64_t seed) {
    PyAdamasRandom* r = random_alloc();
    seed_obj(r, seed);
    return r;
}
MARK(pa_random_new_i64);

PyAdamasRandom* pa_random_new_auto(void) {
    PyAdamasRandom* r = random_alloc();
    mt_time_seed_obj(r);
    return r;
}
MARK(pa_random_new_auto);

void pa_random_seed_i64(PyAdamasRandom* r, int64_t seed) {
    seed_obj(r, seed);
}
MARK(pa_random_seed_i64);

void pa_random_seed_auto(PyAdamasRandom* r) {
    mt_time_seed_obj(r);
}
MARK(pa_random_seed_auto);

PyAdamasRandom* pa_random_new(int64_t seed) {
    return seed == INT64_MIN ? pa_random_new_auto() : pa_random_new_i64(seed);
}
MARK(pa_random_new);

void pa_random_seed(PyAdamasRandom* r, int64_t seed) {
    if (seed == INT64_MIN) mt_time_seed_obj(r);
    else seed_obj(r, seed);
}
MARK(pa_random_seed);

double pa_random_next(PyAdamasRandom* r) {
    return next_double_obj(r);
}
MARK(pa_random_next);

int64_t pa_random_randint(PyAdamasRandom* r, int64_t a, int64_t b) {
    if (a > b) pa_raise_c("ValueError", "empty range for randrange()");
    uint64_t width = (uint64_t)b - (uint64_t)a + 1;
    return (int64_t)((uint64_t)a + randbelow_obj(r, width));
}
MARK(pa_random_randint);

int64_t pa_random_choice(PyAdamasRandom* r, PyAdamasList* seq) {
    if (!seq || seq->len == 0)
        pa_raise_c("IndexError", "cannot choose from an empty sequence");
    return seq->data[randbelow_obj(r, (uint64_t)seq->len)];
}
MARK(pa_random_choice);

double pa_random_uniform(PyAdamasRandom* r, double a, double b) {
    return kernel_rt_uniform_from(a, b, next_double_obj(r));
}
MARK(pa_random_uniform);

void pa_random_shuffle(PyAdamasRandom* r, PyAdamasList* seq) {
    if (seq->elem_kind == 2) pa_list_drop_bits(seq);
    if (seq->len <= 1) return;
    int64_t out_idx = r->index;
    int64_t done = kernel_rt_mt_shuffle(seq->data, seq->len, r->mt, r->index, &out_idx, 1);
    if (done != seq->len || out_idx < 0 || out_idx > MT_N) panic_c("invalid MT19937 shuffle");
    r->index = out_idx;
}
MARK(pa_random_shuffle);

void pa_random_gseed_i64(int64_t seed) {
    seed_obj(&g_rng, seed);
    g_rng_ready = 1;
}
MARK(pa_random_gseed_i64);

void pa_random_gseed_auto(void) {
    mt_time_seed_obj(&g_rng);
    g_rng_ready = 1;
}
MARK(pa_random_gseed_auto);

void pa_random_gseed(int64_t seed) {
    if (seed == INT64_MIN) pa_random_gseed_auto();
    else pa_random_gseed_i64(seed);
}
MARK(pa_random_gseed);

double pa_random_gnext(void) {
    return next_double_obj(global_rng());
}
MARK(pa_random_gnext);

int64_t pa_random_grandint(int64_t a, int64_t b) {
    return pa_random_randint(global_rng(), a, b);
}
MARK(pa_random_grandint);

int64_t pa_random_gchoice(PyAdamasList* seq) {
    return pa_random_choice(global_rng(), seq);
}
MARK(pa_random_gchoice);

double pa_random_guniform(double a, double b) {
    return pa_random_uniform(global_rng(), a, b);
}
MARK(pa_random_guniform);

void pa_random_gshuffle(PyAdamasList* seq) {
    pa_random_shuffle(global_rng(), seq);
}
MARK(pa_random_gshuffle);

int64_t pa_random_randrange(PyAdamasRandom* r, int64_t a, int64_t b, int64_t step) {
    PyAdamasRandom* g = rng_of(r);
    int64_t n;
    if (step > 0) {
        if (b <= a) pa_raise_c("ValueError", "empty range for randrange()");
        n = (b - a + step - 1) / step;
    } else {
        if (b >= a) pa_raise_c("ValueError", "empty range for randrange()");
        n = (a - b + (-step) - 1) / (-step);
    }
    int64_t k = (int64_t)randbelow_obj(g, (uint64_t)n);
    return a + step * k;
}
MARK(pa_random_randrange);

PyAdamasStr* pa_random_randbytes(int64_t n) {
    if (n < 0) pa_raise_c("ValueError", "negative argument not allowed");
    PyAdamasStr* s = str_alloc_raw(n);
    char* p = (char*)s->data;
    if (n > 0) {
        PyAdamasRandom* g = global_rng();
        const int64_t k = n * 8;
        const int64_t words = (k - 1) / 32 + 1;
        for (int64_t i = 0; i < words; ++i) {
            uint32_t rv = next32_obj(g);
            if (i == words - 1) rv >>= (uint32_t)(32 * words - k);
            for (int b = 0; b < 4; ++b) {
                int64_t idx = i * 4 + b;
                if (idx >= n) break;
                p[idx] = (char)((rv >> (8 * b)) & 0xFFu);
            }
        }
    }
    return str_seal_n(s, n);
}
MARK(pa_random_randbytes);

int64_t pa_random_getrandbits(PyAdamasRandom* r, int64_t k) {
    if (k < 0) pa_raise_c("ValueError", "number of bits must be greater than zero");
    PyAdamasRandom* g = rng_of(r);
    int64_t out_idx = g->index;
    uint64_t bits = kernel_rt_mt_getrandbits(g->mt, g->index, k, &out_idx, 1);
    if (out_idx < 0 || out_idx > MT_N) panic_c("invalid MT19937 index");
    g->index = out_idx;
    return (int64_t)(bits & 0x7fffffffffffffffULL);
}
MARK(pa_random_getrandbits);

double pa_random_gnormalvariate(double mu, double sigma) {
    for (;;) {
        double u1 = pa_random_gnext();
        double u2 = 1.0 - pa_random_gnext();
        double z = NV_MAGICCONST * (u1 - 0.5) / u2;
        double zz = z * z / 4.0;
        if (zz <= -log(u2)) return mu + z * sigma;
    }
}
MARK(pa_random_gnormalvariate);

double pa_random_ggammavariate(double alpha, double beta) {
    if (alpha <= 0.0 || beta <= 0.0)
        pa_raise_c("ValueError", "gammavariate: alpha and beta must be > 0.0");
    if (alpha > 1.0) {
        double ainv = sqrt(2.0 * alpha - 1.0);
        double bbb = alpha - LOG4_CONST;
        double ccc = alpha + ainv;
        for (;;) {
            double u1 = pa_random_gnext();
            if (!(u1 > 1e-7 && u1 < 0.9999999)) continue;
            double u2 = 1.0 - pa_random_gnext();
            double v = log(u1 / (1.0 - u1)) / ainv;
            double x = alpha * exp(v);
            double z = u1 * u1 * u2;
            double r = bbb + ccc * v - x;
            if (r + SG_MAGICCONST - 4.5 * z >= 0.0 || r >= log(z)) return x * beta;
        }
    } else if (alpha == 1.0) {
        return -log(1.0 - pa_random_gnext()) * beta;
    } else {
        for (;;) {
            double u = pa_random_gnext();
            double b = (E_CONST + alpha) / E_CONST;
            double p = b * u;
            double x;
            if (p <= 1.0)
                x = pow(p, 1.0 / alpha);
            else
                x = -log((b - p) / alpha);
            double u1 = pa_random_gnext();
            if (p > 1.0) {
                if (u1 <= pow(x, alpha - 1.0)) return x * beta;
            } else if (u1 <= exp(-x)) {
                return x * beta;
            }
        }
    }
}
MARK(pa_random_ggammavariate);

double pa_random_gbetavariate(double alpha, double beta) {
    double y = pa_random_ggammavariate(alpha, 1.0);
    if (y) return y / (y + pa_random_ggammavariate(beta, 1.0));
    return 0.0;
}
MARK(pa_random_gbetavariate);

double pa_random_glognormvariate(double mu, double sigma) {
    return exp(pa_random_gnormalvariate(mu, sigma));
}
MARK(pa_random_glognormvariate);

double pa_random_gparetovariate(double alpha) {
    double u = 1.0 - pa_random_gnext();
    return pow(u, -1.0 / alpha);
}
MARK(pa_random_gparetovariate);

double pa_random_gweibullvariate(double alpha, double beta) {
    double u = 1.0 - pa_random_gnext();
    return alpha * pow(-log(u), 1.0 / beta);
}
MARK(pa_random_gweibullvariate);

double pa_random_gauss(PyAdamasRandom* r, double mu, double sigma) {
    PyAdamasRandom* g = rng_of(r);
    double u1 = next_double_obj(g);
    double u2 = next_double_obj(g);
    if (u1 < 1e-300) u1 = 1e-300;
    double z = sqrt(-2.0 * log(u1)) * cos(6.283185307179586 * u2);
    return mu + sigma * z;
}
MARK(pa_random_gauss);

double pa_random_expovariate(PyAdamasRandom* r, double lambd) {
    if (lambd <= 0) pa_raise_c("ValueError", "lambda must be positive");
    double u = next_double_obj(rng_of(r));
    if (u <= 0) u = 1e-300;
    return -log(u) / lambd;
}
MARK(pa_random_expovariate);

double pa_random_triangular(PyAdamasRandom* r, double low, double high, double mode) {
    if (high < low) pa_raise_c("ValueError", "high must be >= low");
    if (mode < low || mode > high) pa_raise_c("ValueError", "mode must be between low and high");
    double u = next_double_obj(rng_of(r));
    double c = (mode - low) / (high - low);
    if (u > c) {
        u = 1.0 - u;
        c = 1.0 - c;
        double t = low;
        low = high;
        high = t;
    }
    return low + (high - low) * sqrt(u * c);
}
MARK(pa_random_triangular);

static int64_t sample_setsize(int64_t k) {
    if (k <= 5) return 21;
    double x = log((double)k * 3.0) / log(4.0);
    int64_t c = (int64_t)ceil(x);
    int64_t p = 1;
    for (int64_t i = 0; i < c && p < (INT64_MAX / 4); ++i) p *= 4;
    return 21 + p;
}

PyAdamasList* pa_random_sample(PyAdamasRandom* r, PyAdamasList* seq, int64_t k) {
    int64_t n = seq ? seq->len : 0;
    if (k < 0) pa_raise_c("ValueError", "sample size must be non-negative");
    if (k > n) pa_raise_c("ValueError", "sample larger than population");
    PyAdamasRandom* g = rng_of(r);
    if (n > sample_setsize(k)) {
        int64_t cap = 8;
        while (cap < k * 2) cap *= 2;
        int64_t* tab = (int64_t*)malloc(sizeof(int64_t) * (size_t)cap);
        if (!tab) panic_c("out of memory");
        for (int64_t i = 0; i < cap; ++i) tab[i] = -1;
        PyAdamasList* out = pa_list_new(k, seq->elem_kind);
        pa_gc_pin(out);
        for (int64_t i = 0; i < k; ++i) {
            int64_t j = (int64_t)randbelow_obj(g, (uint64_t)n);
            for (;;) {
                int64_t h = (int64_t)(((uint64_t)j * 0x9e3779b97f4a7c15ULL) >> 40) & (cap - 1);
                while (tab[h] != -1 && tab[h] != j) h = (h + 1) & (cap - 1);
                if (tab[h] == -1) {
                    tab[h] = j;
                    break;
                }
                j = (int64_t)randbelow_obj(g, (uint64_t)n);
            }
            int64_t v = seq->data[j];
            pa_own_inc(list_own_kind(seq->elem_kind), v);
            pa_list_append(out, v, list_kind_heap(seq->elem_kind));
        }
        pa_gc_unpin(out);
        free(tab);
        return out;
    }
    PyAdamasList* pool = pa_list_copy(seq);
    int64_t* sel = k > 0 ? (int64_t*)malloc(sizeof(int64_t) * (size_t)k) : NULL;
    if (k > 0 && !sel) panic_c("out of memory");
    for (int64_t i = 0; i < k; ++i) {
        int64_t j = (int64_t)randbelow_obj(g, (uint64_t)(n - i));
        sel[i] = pool->data[j];
        pool->data[j] = pool->data[n - i - 1];
    }
    for (int64_t i = 0; i < k; ++i) pool->data[i] = sel[i];
    free(sel);
    for (int64_t i = k; i < n; ++i) pa_own_dec(pool->elem_kind, pool->data[i]);
    pool->len = k;
    return pool;
}
MARK(pa_random_sample);

PyAdamasList* pa_random_choices(PyAdamasRandom* r, PyAdamasList* seq, int64_t k) {
    int64_t n = seq ? seq->len : 0;
    if (n == 0) pa_raise_c("IndexError", "Cannot choose from an empty sequence");
    if (k < 0) pa_raise_c("ValueError", "number of choices must be non-negative");
    PyAdamasRandom* g = rng_of(r);
    PyAdamasList* out = pa_list_new(k, seq->elem_kind);
    for (int64_t i = 0; i < k; ++i) {
        int64_t j = (int64_t)(next_double_obj(g) * (double)n);
        if (j >= n) j = n - 1;
        int64_t v = seq->data[j];
        pa_own_inc(list_own_kind(seq->elem_kind), v);
        pa_list_append(out, v, list_kind_heap(seq->elem_kind));
    }
    return out;
}
MARK(pa_random_choices);
