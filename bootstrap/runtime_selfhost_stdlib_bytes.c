/* P2-01: stdlib byte repetition, base64, hex decoding, and int/bytes conversion.
   C owns allocation, RC/publication, bounds errors, and small-input fast paths. */
#include "rt_internal.h"
#include <limits.h>

typedef const uint8_t* Bytes;
extern int64_t kernel_rt_repeat_bytes(Bytes src, int64_t length, int64_t count,
                                      uint8_t* out, int64_t capacity);
extern int64_t kernel_rt_b64encode(Bytes src, int64_t n, int64_t urlsafe,
                                   uint8_t* out, int64_t capacity);
extern int64_t kernel_rt_b64decode(Bytes src, int64_t n, uint8_t* out, int64_t capacity);
extern int64_t kernel_rt_bytes_fromhex(Bytes src, int64_t n, uint8_t* out, int64_t capacity);
extern uint64_t kernel_rt_int_from_bytes(Bytes src, int64_t n, int64_t little);
extern int64_t kernel_rt_int_to_bytes(uint64_t value, int64_t n, int64_t little,
                                      uint8_t* out, int64_t capacity);

extern __typeof__(pa_str_repeat) original_pa_str_repeat;
extern __typeof__(pa_bytes_repeat) original_pa_bytes_repeat;
extern __typeof__(pa_b64encode) original_pa_b64encode;
extern __typeof__(pa_b64decode) original_pa_b64decode;
extern __typeof__(pa_bytes_fromhex) original_pa_bytes_fromhex;
extern __typeof__(pa_int_from_bytes) original_pa_int_from_bytes;
extern __typeof__(pa_int_to_bytes) original_pa_int_to_bytes;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

enum { STDLIB_KERNEL_MIN = 8 };

PyAdamasStr* pa_str_repeat(PyAdamasStr* s, int64_t n) {
    int64_t len = s ? s->len : 0;
    int64_t pub = s ? s->pub : 0;
    if (n <= 0 || len == 0) return original_pa_str_repeat(s, n);
    if (len > INT64_MAX / n) panic_c("string repeat: result too large");
    int64_t total = len * n;
    if (total < STDLIB_KERNEL_MIN) return original_pa_str_repeat(s, n);
    PyAdamasStr* out = str_alloc_raw(total);
    int64_t wrote = kernel_rt_repeat_bytes((Bytes)s->data, len, n, (uint8_t*)out->data, total);
    if (wrote != total || out->data[total] != 0) panic_c("invalid repeat output");
    return str_seal_n(out, pub * n);
}
MARK(pa_str_repeat);

PyAdamasStr* pa_bytes_repeat(PyAdamasStr* s, int64_t n) {
    int64_t len = s ? s->len : 0;
    if (n <= 0 || len == 0) return original_pa_bytes_repeat(s, n);
    if (len > INT64_MAX / n) panic_c("string repeat: result too large");
    int64_t total = len * n;
    if (total < STDLIB_KERNEL_MIN) return original_pa_bytes_repeat(s, n);
    PyAdamasStr* out = str_alloc_raw(total);
    int64_t wrote = kernel_rt_repeat_bytes((Bytes)s->data, len, n, (uint8_t*)out->data, total);
    if (wrote != total || out->data[total] != 0) panic_c("invalid repeat output");
    return str_seal_n(out, total);
}
MARK(pa_bytes_repeat);

PyAdamasStr* pa_b64encode(PyAdamasStr* data, int64_t urlsafe) {
    if (!data || data->len < STDLIB_KERNEL_MIN) return original_pa_b64encode(data, urlsafe);
    int64_t n = data->len;
    Bytes src = (Bytes)(data->data ? data->data : "");
    int64_t need = kernel_rt_b64encode(src, n, urlsafe, NULL, -1);
    if (need < 0) panic_c("invalid base64 length");
    PyAdamasStr* out = str_alloc_raw(need);
    int64_t wrote = kernel_rt_b64encode(src, n, urlsafe, (uint8_t*)out->data, need);
    if (wrote != need || out->data[need] != 0) panic_c("invalid base64 output");
    return str_seal_n(out, wrote);
}
MARK(pa_b64encode);

PyAdamasStr* pa_b64decode(PyAdamasStr* data) {
    if (!data || data->len < STDLIB_KERNEL_MIN) return original_pa_b64decode(data);
    int64_t n = data->len;
    Bytes src = (Bytes)(data->data ? data->data : "");
    int64_t cap = kernel_rt_b64decode(src, n, NULL, -1);
    if (cap == -2) {
        pa_raise_c("ValueError",
                   "Invalid base64-encoded string: number of data characters "
                   "cannot be 1 more than a multiple of 4");
    }
    if (cap < 0) panic_c("invalid base64 length");
    PyAdamasStr* out = str_alloc_raw(cap);
    int64_t wrote = kernel_rt_b64decode(src, n, (uint8_t*)out->data, cap);
    if (wrote != cap || out->data[cap] != 0) panic_c("invalid base64 decode output");
    out->len = wrote;
    return str_seal_n(out, wrote);
}
MARK(pa_b64decode);

PyAdamasStr* pa_bytes_fromhex(PyAdamasStr* s) {
    if (!s || s->len < STDLIB_KERNEL_MIN) return original_pa_bytes_fromhex(s);
    int64_t n = s->len;
    Bytes src = (Bytes)(s->data ? s->data : "");
    int64_t exact = kernel_rt_bytes_fromhex(src, n, NULL, -1);
    if (exact == -2) {
        pa_raise_c("ValueError", "non-hexadecimal number found in bytes.fromhex()");
        return str_new("", 0);
    }
    if (exact < 0) panic_c("invalid fromhex length");
    PyAdamasStr* out = str_alloc_raw(exact);
    int64_t wrote = kernel_rt_bytes_fromhex(src, n, (uint8_t*)out->data, exact);
    if (wrote != exact || out->data[exact] != 0) panic_c("invalid fromhex output");
    return str_seal_n(out, exact);
}
MARK(pa_bytes_fromhex);

int64_t pa_int_from_bytes(PyAdamasStr* s, int64_t little) {
    if (!s || s->len <= 0) return original_pa_int_from_bytes(s, little);
    return (int64_t)kernel_rt_int_from_bytes((Bytes)s->data, s->len, little);
}
MARK(pa_int_from_bytes);

PyAdamasStr* pa_int_to_bytes(int64_t v, int64_t n, int64_t little) {
    /* Keep original C path for invalid lengths and >8-byte shift compatibility. */
    if (n < 0 || n > 8) return original_pa_int_to_bytes(v, n, little);
    PyAdamasStr* out = str_alloc_raw(n);
    int64_t wrote = kernel_rt_int_to_bytes((uint64_t)v, n, little, (uint8_t*)out->data, n);
    if (wrote != n || out->data[n] != 0) panic_c("invalid to_bytes output");
    return str_seal_n(out, n);
}
MARK(pa_int_to_bytes);
