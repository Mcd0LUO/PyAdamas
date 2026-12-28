/* R4: list reductions and in-place reversal borrow validated storage; ranges use plain words. */
#include "rt_internal.h"

typedef const int64_t* Words;
typedef const double* Floats;
extern int64_t kernel_rt_sum_i64(Words, int64_t, int64_t);
extern double kernel_rt_sum_f64(Floats, int64_t, double);
extern int64_t kernel_rt_min_i64(Words, int64_t);
extern int64_t kernel_rt_max_i64(Words, int64_t);
extern int64_t kernel_rt_reverse_inplace(int64_t*, int64_t);
extern double kernel_rt_range_sum_f64(int64_t, int64_t, int64_t, double);
extern int pa_cpu_avx2;
extern __typeof__(pa_list_sum_i64) original_pa_list_sum_i64;
extern __typeof__(pa_list_sum_f64) original_pa_list_sum_f64;
extern __typeof__(pa_list_min_i64) original_pa_list_min_i64;
extern __typeof__(pa_list_max_i64) original_pa_list_max_i64;
extern __typeof__(pa_list_reverse) original_pa_list_reverse;
extern __typeof__(pa_range_sum_f64) original_pa_range_sum_f64;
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
