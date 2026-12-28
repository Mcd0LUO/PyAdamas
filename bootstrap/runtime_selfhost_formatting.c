/* R5: decimal/base formatting and integer rounding; C owns allocation and cache paths. */
#include "rt_internal.h"
#include <string.h>

extern int64_t kernel_rt_u64_dec(uint64_t value, int64_t neg, uint8_t* out, int64_t capacity);
extern int64_t kernel_rt_u64_base(uint64_t value, int64_t base, uint8_t* out, int64_t capacity);
extern uint64_t kernel_rt_round_mag(uint64_t mag, int64_t digits);
extern __typeof__(pa_str_from_i64) original_pa_str_from_i64;
extern __typeof__(pa_str_from_u64) original_pa_str_from_u64;
extern __typeof__(pa_int_to_base) original_pa_int_to_base;
extern __typeof__(pa_uint_to_base) original_pa_uint_to_base;
#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static inline uint64_t format_mag(int64_t v, int64_t* neg) {
    if (v < 0) {
        *neg = 1;
        return (uint64_t)(-(v + 1)) + 1;
    }
    *neg = 0;
    return (uint64_t)v;
}

int64_t pa_i64_to_buf(char* dst, int64_t v) {
    int64_t neg = 0;
    uint64_t mag = format_mag(v, &neg);
    int64_t n = kernel_rt_u64_dec(mag, neg, (uint8_t*)dst, 20);
    if (n < 1 || n > 20) panic_c("invalid decimal length");
    return n;
}
MARK(pa_i64_to_buf);

int64_t pa_u64_to_buf(char* dst, uint64_t v) {
    int64_t n = kernel_rt_u64_dec(v, 0, (uint8_t*)dst, 20);
    if (n < 1 || n > 20) panic_c("invalid decimal length");
    return n;
}
MARK(pa_u64_to_buf);

PyAdamasStr* pa_str_from_i64(int64_t v) {
    if (pa_nanbox_int_tag && pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
    if ((uint64_t)v < 10u || (v > -pa_str_int_cache_limit && v < pa_str_int_cache_limit))
        return original_pa_str_from_i64(v);
    int64_t neg = 0;
    uint64_t mag = format_mag(v, &neg);
    int64_t n = kernel_rt_u64_dec(mag, neg, NULL, -1);
    if (n < 1 || n > 20) panic_c("invalid decimal length");
    PyAdamasStr* s = str_alloc_raw(n);
    pa_rc_temp(s);
    int64_t wrote = kernel_rt_u64_dec(mag, neg, (uint8_t*)s->data, n);
    if (wrote != n || s->data[n] != 0) panic_c("invalid decimal output");
    str_seal_n(s, n);
    pa_rc_temp_take(s);
    return s;
}
MARK(pa_str_from_i64);

PyAdamasStr* pa_str_from_u64(uint64_t v) {
    if (v < 10u || v < (uint64_t)pa_str_int_cache_limit)
        return original_pa_str_from_u64(v);
    int64_t n = kernel_rt_u64_dec(v, 0, NULL, -1);
    if (n < 1 || n > 20) panic_c("invalid decimal length");
    PyAdamasStr* s = str_alloc_raw(n);
    pa_rc_temp(s);
    int64_t wrote = kernel_rt_u64_dec(v, 0, (uint8_t*)s->data, n);
    if (wrote != n || s->data[n] != 0) panic_c("invalid decimal output");
    str_seal_n(s, n);
    pa_rc_temp_take(s);
    return s;
}
MARK(pa_str_from_u64);

PyAdamasStr* pa_str_concat_i64(PyAdamasStr* prefix, int64_t v) {
    if (pa_nanbox_int_tag && pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
    int64_t neg = 0;
    uint64_t mag = format_mag(v, &neg);
    int64_t n = kernel_rt_u64_dec(mag, neg, NULL, -1);
    if (n < 1 || n > 20 || prefix->len > INT64_MAX - n) panic_c("string too large");
    PyAdamasStr* s = str_alloc_raw(prefix->len + n);
    if (prefix->len) memcpy((char*)s->data, prefix->data, (size_t)prefix->len);
    int64_t wrote = kernel_rt_u64_dec(mag, neg, (uint8_t*)s->data + prefix->len, n);
    if (wrote != n || s->data[prefix->len + n] != 0) panic_c("invalid decimal output");
    return str_seal_n(s, prefix->pub + n);
}
MARK(pa_str_concat_i64);

PyAdamasStr* pa_int_to_base(int64_t v, int64_t base) {
    if (base < 2 || base > 16) return original_pa_int_to_base(v, base);
    int64_t neg = 0;
    uint64_t mag = format_mag(v, &neg);
    int64_t digits = kernel_rt_u64_base(mag, base, NULL, -1);
    if (digits < 1 || digits > 64) panic_c("invalid base length");
    int64_t k = digits + 2 + neg;
    PyAdamasStr* s = str_alloc_raw(k);
    char* out = (char*)s->data;
    int64_t o = 0;
    if (neg) out[o++] = '-';
    out[o++] = '0';
    out[o++] = base == 16 ? 'x' : base == 8 ? 'o' : 'b';
    int64_t wrote = kernel_rt_u64_base(mag, base, (uint8_t*)out + o, digits);
    if (wrote != digits || s->data[k] != 0) panic_c("invalid base output");
    return str_seal_n(s, k);
}
MARK(pa_int_to_base);

PyAdamasStr* pa_uint_to_base(uint64_t v, int64_t base) {
    if (base < 2 || base > 16) return original_pa_uint_to_base(v, base);
    int64_t digits = kernel_rt_u64_base(v, base, NULL, -1);
    if (digits < 1 || digits > 64) panic_c("invalid base length");
    int64_t k = digits + 2;
    PyAdamasStr* s = str_alloc_raw(k);
    char* out = (char*)s->data;
    out[0] = '0';
    out[1] = base == 16 ? 'x' : base == 8 ? 'o' : 'b';
    int64_t wrote = kernel_rt_u64_base(v, base, (uint8_t*)out + 2, digits);
    if (wrote != digits || s->data[k] != 0) panic_c("invalid base output");
    return str_seal_n(s, k);
}
MARK(pa_uint_to_base);

int64_t pa_round_i64(int64_t v, int64_t ndigits) {
    if (ndigits >= 0) return v;
    if (ndigits < -19) return 0;
    uint64_t mag = v < 0 ? 0ULL - (uint64_t)v : (uint64_t)v;
    uint64_t rounded = kernel_rt_round_mag(mag, -ndigits);
    return (int64_t)(v < 0 ? 0ULL - rounded : rounded);
}
MARK(pa_round_i64);
