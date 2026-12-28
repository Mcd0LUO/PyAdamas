/* P1-1c: int() and Clinger fast-path float() parsing kernels.
   Error formatting and non-Clinger strtod paths fall back to original C functions. */
#include "rt_internal.h"

typedef const uint8_t* Bytes;
extern int64_t kernel_rt_parse_i64(Bytes src, int64_t n, int64_t base,
                                   int64_t* out, int64_t capacity);
extern int64_t kernel_rt_parse_f64_clinger(Bytes src, int64_t n,
                                           double* out_val, int64_t capacity);

extern __typeof__(pa_str_to_i64) original_pa_str_to_i64;
extern __typeof__(pa_str_to_f64) original_pa_str_to_f64;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

int64_t pa_str_to_i64(PyAdamasStr* s, int64_t base) {
    int64_t value = 0;
    if (s && kernel_rt_parse_i64((Bytes)s->data, s->len, base, &value, 1) == 1)
        return value;
    return original_pa_str_to_i64(s, base);
}
MARK(pa_str_to_i64);

double pa_str_to_f64(PyAdamasStr* s) {
    double value = 0.0;
    if (s && kernel_rt_parse_f64_clinger((Bytes)s->data, s->len, &value, 1) == 1)
        return value;
    return original_pa_str_to_f64(s);
}
MARK(pa_str_to_f64);
