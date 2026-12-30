/* List reductions and in-place reversal borrow validated storage; ranges use plain words. */
#include "rt_internal.h"

typedef const int64_t* Words;
typedef const double* Floats;
extern int64_t kernel_rt_sum_i64(Words, int64_t, int64_t);
extern double kernel_rt_sum_f64(Floats, int64_t, double);
extern int64_t kernel_rt_min_i64(Words, int64_t);
extern int64_t kernel_rt_max_i64(Words, int64_t);
extern int64_t kernel_rt_reverse_inplace(int64_t*, int64_t);
extern double kernel_rt_range_sum_f64(int64_t, int64_t, int64_t, double);

#if defined(__x86_64__) && defined(__GNUC__)
#include <immintrin.h>
#endif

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

int pa_cpu_avx2 = 0;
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

static int64_t original_pa_list_sum_i64(PyAdamasList* l, int64_t start) {
    uint64_t s = (uint64_t)start;
#if defined(__x86_64__) && defined(__GNUC__)
    if (pa_cpu_avx2) s += list_sum_u64_avx2(l->data, l->len);
    else
#endif
        for (int64_t i = 0; i < l->len; ++i) s += (uint64_t)l->data[i];
    return (int64_t)s;
}

static double original_pa_list_sum_f64(PyAdamasList* l, double start) {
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
    return c != 0.0 && isfinite(c) ? f + c : f;
}

static int64_t original_pa_list_min_i64(PyAdamasList* l) {
    if (l->len <= 0) pa_raise_c("ValueError", "min() iterable argument is empty");
#if defined(__x86_64__) && defined(__GNUC__)
    if (pa_cpu_avx2) return list_min_i64_avx2(l->data, l->len);
#endif
    int64_t m = l->data[0];
    for (int64_t i = 1; i < l->len; ++i)
        if (l->data[i] < m) m = l->data[i];
    return m;
}

static int64_t original_pa_list_max_i64(PyAdamasList* l) {
    if (l->len <= 0) pa_raise_c("ValueError", "max() iterable argument is empty");
#if defined(__x86_64__) && defined(__GNUC__)
    if (pa_cpu_avx2) return list_max_i64_avx2(l->data, l->len);
#endif
    int64_t m = l->data[0];
    for (int64_t i = 1; i < l->len; ++i)
        if (l->data[i] > m) m = l->data[i];
    return m;
}

static void original_pa_list_reverse(PyAdamasList* l) {
    if (l->elem_kind == 2) pa_list_drop_bits(l);
    for (int64_t i = 0, j = l->len - 1; i < j; ++i, --j) {
        int64_t t = l->data[i];
        l->data[i] = l->data[j];
        l->data[j] = t;
    }
}

static double original_pa_range_sum_f64(PyAdamasRange* r, double start) {
    double s = start;
    for (int64_t i = 0; i < r->len; ++i) s += (double)(r->start + i * r->step);
    return s;
}
#define MARK(fn, name) extern __typeof__(fn) pilot_##name __attribute__((alias(#fn)))

/* Small inputs keep the tight C loops; larger ones enter the kernels. */
enum { REDUCE_KERNEL_MIN = 8 };

int64_t pa_list_sum_i64(PyAdamasList* l, int64_t start) {
    if (l->len < REDUCE_KERNEL_MIN || pa_cpu_avx2)
        return original_pa_list_sum_i64(l, start);
    return kernel_rt_sum_i64(l->data, l->len, start);
}
MARK(pa_list_sum_i64, rt_sum_i64);

double pa_list_sum_f64(PyAdamasList* l, double start) {
    if (l->len < REDUCE_KERNEL_MIN) return original_pa_list_sum_f64(l, start);
    return kernel_rt_sum_f64((const double*)l->data, l->len, start);
}
MARK(pa_list_sum_f64, rt_sum_f64);

int64_t pa_list_min_i64(PyAdamasList* l) {
    if (l->len < REDUCE_KERNEL_MIN || pa_cpu_avx2) return original_pa_list_min_i64(l);
    return kernel_rt_min_i64(l->data, l->len);
}
MARK(pa_list_min_i64, rt_min_i64);

int64_t pa_list_max_i64(PyAdamasList* l) {
    if (l->len < REDUCE_KERNEL_MIN || pa_cpu_avx2) return original_pa_list_max_i64(l);
    return kernel_rt_max_i64(l->data, l->len);
}
MARK(pa_list_max_i64, rt_max_i64);

void pa_list_reverse(PyAdamasList* l) {
    if (l->len < REDUCE_KERNEL_MIN) return original_pa_list_reverse(l);
    /* Reordering invalidates any kind-2 bitmap. */
    if (l->elem_kind == 2) pa_list_drop_bits(l);
    if (kernel_rt_reverse_inplace(l->data, l->len) != l->len)
        panic_c("invalid reversed list length");
}
MARK(pa_list_reverse, rt_reverse_inplace);

double pa_range_sum_f64(PyAdamasRange* r, double start) {
    if (r->len < REDUCE_KERNEL_MIN) return original_pa_range_sum_f64(r, start);
    return kernel_rt_range_sum_f64(r->start, r->step, r->len, start);
}
MARK(pa_range_sum_f64, rt_range_sum_f64);
