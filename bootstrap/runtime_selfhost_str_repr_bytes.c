/* Bytes repr wrapper backed by two-pass leaf kernels (runtime/rt_str_repr.c). */
#include "rt_internal.h"
#include <stdint.h>

extern int64_t kernel_rt_bytes_repr_quote(const uint8_t* src, int64_t n);
extern int64_t kernel_rt_bytes_repr_write(const uint8_t* src, int64_t n, int64_t quote,
                                          uint8_t* out, int64_t cap);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

PyAdamasStr* pa_repr_bytes(void* s_ptr) {
    PyAdamasStr* s = (PyAdamasStr*)s_ptr;
    int64_t q = kernel_rt_bytes_repr_quote((const uint8_t*)s->data, s->len);
    uint8_t dummy = 0;
    int64_t need = kernel_rt_bytes_repr_write((const uint8_t*)s->data, s->len, q, &dummy, 0);
    PyAdamasStr* out = str_alloc_raw(need);
    (void)kernel_rt_bytes_repr_write((const uint8_t*)s->data, s->len, q,
                                     (uint8_t*)out->data, need);
    return str_seal_n(out, need);
}
MARK(pa_repr_bytes);
