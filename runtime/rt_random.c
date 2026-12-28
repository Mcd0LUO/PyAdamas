// MT19937 PRNG matching CPython _randommodule.c bit-for-bit for identical seeds.
#include "rt_internal.h"

#include <unistd.h>

#define MT_N 624
#define MT_M 397
#define MT_MATRIX_A 0x9908b0dfU
#define MT_UPPER_MASK 0x80000000U
#define MT_LOWER_MASK 0x7fffffffU

struct PyAdamasRandom {
    uint32_t mt[MT_N];
    int64_t index;
};

static void mt_init_genrand(PyAdamasRandom* r, uint32_t s) {
    r->mt[0] = s;
    for (uint32_t i = 1; i < MT_N; ++i)
        r->mt[i] = 1812433253U * (r->mt[i - 1] ^ (r->mt[i - 1] >> 30)) + i;
    r->index = MT_N;
}

/* CPython init_by_array double-pass mixing on 32-bit seed words. */
static void mt_init_by_array(PyAdamasRandom* r, const uint32_t* key, int64_t key_len) {
    mt_init_genrand(r, 19650218U);
    int64_t i = 1, j = 0;
    int64_t k = MT_N > key_len ? MT_N : key_len;
    for (; k; k--) {
        r->mt[i] = (r->mt[i] ^ ((r->mt[i - 1] ^ (r->mt[i - 1] >> 30)) * 1664525U)) +
                   key[j] + (uint32_t)j;
        i++;
        j++;
        if (i >= MT_N) {
            r->mt[0] = r->mt[MT_N - 1];
            i = 1;
        }
        if (j >= key_len) j = 0;
    }
    for (k = MT_N - 1; k; k--) {
        r->mt[i] = (r->mt[i] ^ ((r->mt[i - 1] ^ (r->mt[i - 1] >> 30)) * 1566083941U)) -
                   (uint32_t)i;
        i++;
        if (i >= MT_N) {
            r->mt[0] = r->mt[MT_N - 1];
            i = 1;
        }
    }
    r->mt[0] = 0x80000000U;
}

/* CPython seed(int, version=2): little-endian 32-bit words of abs(int); 0 uses [0]. */
static void mt_seed_i64(PyAdamasRandom* r, int64_t seed) {
    uint64_t n = seed < 0 ? (uint64_t)(-(seed + 1)) + 1 : (uint64_t)seed;
    uint32_t key[2];
    int64_t kn = 0;
    if (n == 0) {
        key[0] = 0;
        kn = 1;
    } else {
        while (n && kn < 2) {
            key[kn++] = (uint32_t)(n & 0xffffffffU);
            n >>= 32;
        }
    }
    mt_init_by_array(r, key, kn);
}

static uint32_t mt_next32(PyAdamasRandom* r) {
    static const uint32_t mag01[2] = {0U, MT_MATRIX_A};
    uint32_t y;
    if (r->index >= MT_N) {
        int64_t kk;
        for (kk = 0; kk < MT_N - MT_M; ++kk) {
            y = (r->mt[kk] & MT_UPPER_MASK) | (r->mt[kk + 1] & MT_LOWER_MASK);
            r->mt[kk] = r->mt[kk + MT_M] ^ (y >> 1) ^ mag01[y & 1U];
        }
        for (; kk < MT_N - 1; ++kk) {
            y = (r->mt[kk] & MT_UPPER_MASK) | (r->mt[kk + 1] & MT_LOWER_MASK);
            r->mt[kk] = r->mt[kk + (MT_M - MT_N)] ^ (y >> 1) ^ mag01[y & 1U];
        }
        y = (r->mt[MT_N - 1] & MT_UPPER_MASK) | (r->mt[0] & MT_LOWER_MASK);
        r->mt[MT_N - 1] = r->mt[MT_M - 1] ^ (y >> 1) ^ mag01[y & 1U];
        r->index = 0;
    }
    y = r->mt[r->index++];
    y ^= y >> 11;
    y ^= (y << 7) & 0x9d2c5680U;
    y ^= (y << 15) & 0xefc60000U;
    y ^= y >> 18;
    return y;
}

static double mt_next_double(PyAdamasRandom* r) {
    uint32_t a = mt_next32(r) >> 5;
    uint32_t b = mt_next32(r) >> 6;
    return ((double)a * 67108864.0 + (double)b) * (1.0 / 9007199254740992.0);
}

/* CPython getrandbits word consumption (k<=32 fast path, else 32-bit chunks with final shift).
   Result is truncated to uint64 while keeping exact word consumption so sequences never drift. */
static uint64_t mt_getrandbits(PyAdamasRandom* r, int64_t k) {
    if (k <= 0) return 0;
    if (k <= 32) return (uint64_t)(mt_next32(r) >> (32 - k));
    uint64_t res = 0;
    int64_t left = k;
    int64_t shift = 0;
    while (left > 0) {
        uint32_t rv = mt_next32(r);
        if (left < 32) rv >>= (32 - left);
        if (shift < 64) res |= (uint64_t)rv << shift;
        shift += 32;
        left -= 32;
    }
    return res;
}

/* CPython _randbelow rejection sampling. */
static uint64_t mt_randbelow(PyAdamasRandom* r, uint64_t n) {
    if (n == 0) return 0;
    int64_t k = 0;
    for (uint64_t t = n; t; t >>= 1) k++;
    uint64_t v = mt_getrandbits(r, k);
    while (v >= n) v = mt_getrandbits(r, k);
    return v;
}

static void mt_time_seed(PyAdamasRandom* r) {
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    uint64_t x = (uint64_t)ts.tv_nsec ^ ((uint64_t)ts.tv_sec << 20) ^
                 ((uint64_t)getpid() << 40);
    mt_seed_i64(r, (int64_t)(x >> 1));
}

static PyAdamasRandom* random_alloc(void) {
    return (PyAdamasRandom*)rc_alloc((int64_t)sizeof(PyAdamasRandom), NULL, NULL,
                                     PYADAMAS_RC_OBJ_RANDOM);
}

PyAdamasRandom* pa_random_new_i64(int64_t seed) {
    PyAdamasRandom* r = random_alloc();
    mt_seed_i64(r, seed);
    return r;
}

PyAdamasRandom* pa_random_new_auto(void) {
    PyAdamasRandom* r = random_alloc();
    mt_time_seed(r);
    return r;
}

void pa_random_seed_i64(PyAdamasRandom* r, int64_t seed) { mt_seed_i64(r, seed); }
void pa_random_seed_auto(PyAdamasRandom* r) { mt_time_seed(r); }

/* Keep sentinel decoding confined to entry points used by older emitters. */
PyAdamasRandom* pa_random_new(int64_t seed) {
    return seed == INT64_MIN ? pa_random_new_auto() : pa_random_new_i64(seed);
}

void pa_random_seed(PyAdamasRandom* r, int64_t seed) {
    if (seed == INT64_MIN) mt_time_seed(r);
    else mt_seed_i64(r, seed);
}

double pa_random_next(PyAdamasRandom* r) { return mt_next_double(r); }

int64_t pa_random_randint(PyAdamasRandom* r, int64_t a, int64_t b) {
    if (a > b) pa_raise_c("ValueError", "empty range for randrange()");
    uint64_t width = (uint64_t)b - (uint64_t)a + 1;
    return (int64_t)((uint64_t)a + mt_randbelow(r, width));
}

/* Returns borrowed element; caller retains per static element type. */
int64_t pa_random_choice(PyAdamasRandom* r, PyAdamasList* seq) {
    if (!seq || seq->len == 0)
        pa_raise_c("IndexError", "cannot choose from an empty sequence");
    return seq->data[mt_randbelow(r, (uint64_t)seq->len)];
}

double pa_random_uniform(PyAdamasRandom* r, double a, double b) {
    return a + (b - a) * mt_next_double(r);
}

void pa_random_shuffle(PyAdamasRandom* r, PyAdamasList* seq) {
    /* Shuffling reorders elements; discard kind2 bitmap conservatively. */
    if (seq->elem_kind == 2) pa_list_drop_bits(seq);
    for (int64_t i = seq->len - 1; i > 0; --i) {
        uint64_t j = mt_randbelow(r, (uint64_t)(i + 1));
        int64_t tmp = seq->data[i];
        seq->data[i] = seq->data[(int64_t)j];
        seq->data[(int64_t)j] = tmp;
    }
}


static PyAdamasRandom g_rng;
static int g_rng_ready = 0;

static PyAdamasRandom* global_rng(void) {
    if (!g_rng_ready) {
        mt_time_seed(&g_rng);
        g_rng_ready = 1;
    }
    return &g_rng;
}

void pa_random_gseed_i64(int64_t seed) {
    mt_seed_i64(&g_rng, seed);
    g_rng_ready = 1;
}

void pa_random_gseed_auto(void) {
    mt_time_seed(&g_rng);
    g_rng_ready = 1;
}

void pa_random_gseed(int64_t seed) {
    if (seed == INT64_MIN) pa_random_gseed_auto();
    else pa_random_gseed_i64(seed);
}

double pa_random_gnext(void) { return mt_next_double(global_rng()); }

int64_t pa_random_grandint(int64_t a, int64_t b) {
    return pa_random_randint(global_rng(), a, b);
}

int64_t pa_random_gchoice(PyAdamasList* seq) { return pa_random_choice(global_rng(), seq); }

double pa_random_guniform(double a, double b) {
    return pa_random_uniform(global_rng(), a, b);
}

void pa_random_gshuffle(PyAdamasList* seq) { pa_random_shuffle(global_rng(), seq); }

/* Shared global RNG convention: r == NULL selects the module-level RNG. */

static PyAdamasRandom* rng_of(PyAdamasRandom* r) { return r ? r : global_rng(); }

/* Caller guarantees nonzero step and valid direction. */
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
    /* Use rejection sampling via _randbelow (not random()*n) to match CPython sequences. */
    int64_t k = (int64_t)mt_randbelow(g, (uint64_t)n);
    return a + step * k;
}

/* Matches CPython getrandbits(8*n).to_bytes(n, "little") word consumption. */
PyAdamasStr* pa_random_randbytes(int64_t n) {
    if (n < 0) pa_raise_c("ValueError", "negative argument not allowed");
    PyAdamasStr* s = str_alloc_raw(n);
    char* p = (char*)s->data;
    if (n > 0) {
        PyAdamasRandom* g = rng_of(NULL);
        const int64_t k = n * 8;
        const int64_t words = (k - 1) / 32 + 1;
        for (int64_t i = 0; i < words; ++i) {
            uint32_t rv = mt_next32(g);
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

int64_t pa_random_getrandbits(PyAdamasRandom* r, int64_t k) {
    /* Negative k rejected; getrandbits(0) returns 0 without consuming any words. */
    if (k < 0) pa_raise_c("ValueError", "number of bits must be greater than zero");
    /* Preserves CPython word consumption; truncates to low 63 non-negative bits for k>63. */
    uint64_t bits = mt_getrandbits(rng_of(r), k);
    return (int64_t)(bits & 0x7fffffffffffffffULL);
}


/* Distribution formulas matching CPython Lib/random.py constants and evaluation order. */
#define NV_MAGICCONST 1.7155277699214135 /* 4*exp(-0.5)/sqrt(2.0) */
#define SG_MAGICCONST 2.504077396776274  /* 1.0 + log(4.5) */
#define LOG4_CONST 1.3862943611198906    /* log(4.0) */
#define E_CONST 2.718281828459045        /* exp(1.0) */

/* Kinderman-Monahan ratio method (zz = z*z/4.0 as in CPython). */
double pa_random_gnormalvariate(double mu, double sigma) {
    for (;;) {
        double u1 = pa_random_gnext();
        double u2 = 1.0 - pa_random_gnext();
        double z = NV_MAGICCONST * (u1 - 0.5) / u2;
        double zz = z * z / 4.0;
        if (zz <= -log(u2)) return mu + z * sigma;
    }
}

double pa_random_ggammavariate(double alpha, double beta) {
    if (alpha <= 0.0 || beta <= 0.0)
        pa_raise_c("ValueError", "gammavariate: alpha and beta must be > 0.0");
    if (alpha > 1.0) {
        /* R.C.H. Cheng, non-integral shape parameters. */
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
        /* ALGORITHM GS of Statistical Computing - Kennedy & Gentle */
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

double pa_random_gbetavariate(double alpha, double beta) {
    double y = pa_random_ggammavariate(alpha, 1.0);
    if (y) return y / (y + pa_random_ggammavariate(beta, 1.0));
    return 0.0;
}

double pa_random_glognormvariate(double mu, double sigma) {
    return exp(pa_random_gnormalvariate(mu, sigma));
}

double pa_random_gparetovariate(double alpha) {
    double u = 1.0 - pa_random_gnext();
    return pow(u, -1.0 / alpha);
}

double pa_random_gweibullvariate(double alpha, double beta) {
    double u = 1.0 - pa_random_gnext();
    return alpha * pow(-log(u), 1.0 / beta);
}
double pa_random_gauss(PyAdamasRandom* r, double mu, double sigma) {
    PyAdamasRandom* g = rng_of(r);
    double u1 = mt_next_double(g);
    double u2 = mt_next_double(g);
    if (u1 < 1e-300) u1 = 1e-300;
    /* Box-Muller; hard-code 2*pi to avoid M_PI macro dependencies. */
    double z = sqrt(-2.0 * log(u1)) * cos(6.283185307179586 * u2);
    return mu + sigma * z;
}

double pa_random_expovariate(PyAdamasRandom* r, double lambd) {
    if (lambd <= 0) pa_raise_c("ValueError", "lambda must be positive");
    double u = mt_next_double(rng_of(r));
    if (u <= 0) u = 1e-300;
    return -log(u) / lambd;
}

double pa_random_triangular(PyAdamasRandom* r, double low, double high, double mode) {
    if (high < low) pa_raise_c("ValueError", "high must be >= low");
    if (mode < low || mode > high) pa_raise_c("ValueError", "mode must be between low and high");
    double u = mt_next_double(rng_of(r));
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

/* Same threshold as CPython sample(): small population shuffles a copy, large uses open-addressed set. */
static int64_t sample_setsize(int64_t k) {
    if (k <= 5) return 21;
    double x = log((double)k * 3.0) / log(4.0);
    int64_t c = (int64_t)ceil(x);
    int64_t p = 1;
    for (int64_t i = 0; i < c && p < (INT64_MAX / 4); ++i) p *= 4;
    return 21 + p;
}

/* Copy and partially shuffle to take first k elements. */
PyAdamasList* pa_random_sample(PyAdamasRandom* r, PyAdamasList* seq, int64_t k) {
    int64_t n = seq ? seq->len : 0;
    if (k < 0) pa_raise_c("ValueError", "sample size must be non-negative");
    if (k > n) pa_raise_c("ValueError", "sample larger than population");
    PyAdamasRandom* g = rng_of(r);
    if (n > sample_setsize(k)) {
        /* Open-addressed set of selected non-negative indices (-1 = empty). */
        int64_t cap = 8;
        while (cap < k * 2) cap *= 2;
        int64_t* tab = (int64_t*)malloc(sizeof(int64_t) * (size_t)cap);
        if (!tab) panic_c("out of memory");
        for (int64_t i = 0; i < cap; ++i) tab[i] = -1;
        PyAdamasList* out = pa_list_new(k, seq->elem_kind);
        pa_gc_pin(out);
        for (int64_t i = 0; i < k; ++i) {
            int64_t j = (int64_t)mt_randbelow(g, (uint64_t)n);
            for (;;) {
                int64_t h = (int64_t)(((uint64_t)j * 0x9e3779b97f4a7c15ULL) >> 40) & (cap - 1);
                while (tab[h] != -1 && tab[h] != j) h = (h + 1) & (cap - 1);
                if (tab[h] == -1) {
                    tab[h] = j;
                    break;
                }
                j = (int64_t)mt_randbelow(g, (uint64_t)n);
            }
            int64_t v = seq->data[j];
            pa_own_inc(list_own_kind(seq->elem_kind), v);
            pa_list_append(out, v, list_kind_heap(seq->elem_kind));
        }
        pa_gc_unpin(out);
        free(tab);
        return out;
    }
    /* Pool invariant: unselected items stay in pool[0:n-i]. Stage picks in temp buffer
       so writes to the front do not overwrite unpicked candidates. */
    PyAdamasList* pool = pa_list_copy(seq);
    int64_t* sel = k > 0 ? (int64_t*)malloc(sizeof(int64_t) * (size_t)k) : NULL;
    if (k > 0 && !sel) panic_c("out of memory");
    for (int64_t i = 0; i < k; ++i) {
        int64_t j = (int64_t)mt_randbelow(g, (uint64_t)(n - i));
        sel[i] = pool->data[j];
        pool->data[j] = pool->data[n - i - 1];
    }
    for (int64_t i = 0; i < k; ++i) pool->data[i] = sel[i];
    free(sel);
    // Truncate [k, n) copies so unused duplicate references do not leak.
    for (int64_t i = k; i < n; ++i) pa_own_dec(pool->elem_kind, pool->data[i]);
    pool->len = k;
    return pool;
}

PyAdamasList* pa_random_choices(PyAdamasRandom* r, PyAdamasList* seq, int64_t k) {
    int64_t n = seq ? seq->len : 0;
    if (n == 0) pa_raise_c("IndexError", "Cannot choose from an empty sequence");
    if (k < 0) pa_raise_c("ValueError", "number of choices must be non-negative");
    PyAdamasRandom* g = rng_of(r);
    PyAdamasList* out = pa_list_new(k, seq->elem_kind);
    for (int64_t i = 0; i < k; ++i) {
        int64_t j = (int64_t)(mt_next_double(g) * (double)n);
        if (j >= n) j = n - 1;
        int64_t v = seq->data[j];
        pa_own_inc(list_own_kind(seq->elem_kind), v);
        pa_list_append(out, v, list_kind_heap(seq->elem_kind));
    }
    return out;
}
