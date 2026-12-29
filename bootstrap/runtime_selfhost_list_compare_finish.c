/* String-list membership wrapper closing runtime/rt_list_compare.c (7/7 exports). */
#include "rt_internal.h"
#include <stdint.h>

extern int64_t kernel_rt_list_str_ptr_hit(const int64_t* data, int64_t n, int64_t target);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

int64_t pa_list_contains_str(PyAdamasList* l, PyAdamasStr* v) {
    if (kernel_rt_list_str_ptr_hit(l->data, l->len, (int64_t)(uintptr_t)v) >= 0)
        return 1;
    for (int64_t i = 0; i < l->len; ++i)
        if (pa_str_eq((PyAdamasStr*)(uintptr_t)l->data[i], v)) return 1;
    return 0;
}
MARK(pa_list_contains_str);
