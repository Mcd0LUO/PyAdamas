/* Non-mutating sorted wrappers closing runtime/rt_sort.c (5/5 exports). */
#include "rt_internal.h"
#include <stdint.h>

extern int64_t kernel_rt_sort_need_work(int64_t n);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

PyAdamasList* pa_sorted_list(PyAdamasList* src, int64_t kind, PyAdamasStr* desc) {
    PyAdamasList* l = pa_list_copy(src);
    if (!kernel_rt_sort_need_work(l->len)) return l;
    pa_rc_temp(l);
    pa_list_sort(l, kind, desc);
    pa_rc_temp_take(l);
    return l;
}
MARK(pa_sorted_list);

PyAdamasList* pa_list_sorted_by(PyAdamasList* src, PyAdamasList* keys, int64_t kind,
                                PyAdamasStr* desc) {
    PyAdamasList* l = pa_list_copy(src);
    if (!kernel_rt_sort_need_work(l->len)) return l;
    pa_rc_temp(l);
    pa_list_sort_by_inplace(l, keys, kind, desc);
    pa_rc_temp_take(l);
    return l;
}
MARK(pa_list_sorted_by);
