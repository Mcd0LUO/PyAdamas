/* R2: borrow input bytes only. The C boundary owns all stores and allocations. */
#include "rt_internal.h"
#include <string.h>

typedef const uint8_t* Bytes;
#define DATA(s) ((Bytes)(s)->data)
#define MARK(fn, name) extern __typeof__(fn) pilot_##name __attribute__((alias(#fn)))

extern int64_t kernel_rt_equal(Bytes, Bytes, int64_t);
extern int64_t kernel_rt_compare(Bytes, int64_t, Bytes, int64_t);
extern int64_t kernel_rt_match(Bytes, int64_t, Bytes, int64_t, int64_t);
extern int64_t kernel_rt_classify(Bytes, int64_t, int64_t);
extern int64_t kernel_rt_decode(Bytes, int64_t);
extern int64_t kernel_rt_encode(int64_t);
extern int64_t kernel_rt_concat(Bytes, int64_t, Bytes, int64_t);
extern int64_t kernel_rt_slice(Bytes, int64_t, int64_t, int64_t);

/* Private aliases in the copied reference object, never the public wrappers. */
extern __typeof__(pa_str_method) original_pa_str_method;
extern __typeof__(pa_bytes_method) original_pa_bytes_method;
extern __typeof__(pa_str_slice) original_pa_str_slice;
extern __typeof__(pa_str_concat) original_pa_str_concat;

int64_t pa_str_eq(PyAdamasStr* a, PyAdamasStr* b) {
    if (a == b) return 1;
    if (a->len != b->len) return 0;
    return kernel_rt_equal(DATA(a), DATA(b), a->len);
}
MARK(pa_str_eq, rt_equal);

int64_t pa_str_cmp(PyAdamasStr* a, PyAdamasStr* b) {
    return kernel_rt_compare(DATA(a), a->len, DATA(b), b->len);
}
MARK(pa_str_cmp, rt_compare);

enum { FIND = 12, RFIND, PREFIX, SUFFIX, COUNT, ASCII_ONLY = 34 };

int64_t pa_bytes_method(PyAdamasStr* s, int64_t op, int64_t arg, int64_t start, int64_t end) {
    if (op == ASCII_ONLY) return kernel_rt_classify(DATA(s), s->len, op);
    if (op >= FIND && op <= COUNT) {
        PyAdamasStr* sub = (PyAdamasStr*)(uintptr_t)arg;
        if (op == PREFIX || op == SUFFIX)
            return kernel_rt_match(DATA(s), s->len, DATA(sub), sub->len, op);
        /* Keep long needles on the native search path, including memmem. */
        if (sub->len <= 32) {
            if (start < 0) start += s->len;
            if (start < 0) start = 0;
            if (end < 0) end += s->len;
            if (end > s->len) end = s->len;
            if (end < 0) end = 0;
            if (start > end) return op == COUNT ? 0 : -1;
            Bytes p = start ? DATA(s) + start : DATA(s);
            int64_t result = kernel_rt_match(p, end - start, DATA(sub), sub->len, op);
            return op == COUNT || result < 0 ? result : start + result;
        }
    }
    return original_pa_bytes_method(s, op, arg, start, end);
}
MARK(pa_bytes_method, rt_match);

int64_t pa_str_method(PyAdamasStr* s, int64_t op, int64_t arg, int64_t start, int64_t end) {
    /* For ASCII only, byte offsets are already the public character offsets. */
    if ((op == FIND || op == RFIND || op == COUNT) && s->pub == s->len) {
        PyAdamasStr* sub = (PyAdamasStr*)(uintptr_t)arg;
        if (sub->pub == sub->len && sub->len <= 32)
            return pa_bytes_method(s, op, arg, start, end);
    }
    if (op == PREFIX || op == SUFFIX) {
        PyAdamasStr* sub = (PyAdamasStr*)(uintptr_t)arg;
        return kernel_rt_match(DATA(s), s->len, DATA(sub), sub->len, op);
    }
    if (op == ASCII_ONLY || (op >= 23 && op <= 28)) {
        int64_t result = kernel_rt_classify(DATA(s), s->len, op);
        if (result >= 0) return result;
    }
    return original_pa_str_method(s, op, arg, start, end);
}
MARK(pa_str_method, rt_classify);

int64_t pa_ord(PyAdamasStr* s) {
    if (s->pub != 1 || s->len < 1)
        pa_raise_c("TypeError", "ord() expected a character, but string length differs");
    return kernel_rt_decode(DATA(s), s->len);
}
MARK(pa_ord, rt_decode);

int str_cp_encode(uint32_t cp, char* out) {
    uint64_t word = (uint64_t)kernel_rt_encode(cp);
    int n = (int)(word >> 32);
    if (n < 1 || n > 4) panic_c("bad UTF-8 kernel width");
    memcpy(out, &word, (size_t)n);
    return n;
}
MARK(str_cp_encode, rt_encode);

/* Packed results use the little-endian SysV target. */
PyAdamasStr* pa_str_concat(PyAdamasStr* a, PyAdamasStr* b) {
    if (a->len >= 8 || b->len >= 8 - a->len) return original_pa_str_concat(a, b);
    int64_t n = a->len + b->len;
    int64_t word = kernel_rt_concat(DATA(a), a->len, DATA(b), b->len);
    PyAdamasStr* result = str_alloc_raw(n);
    memcpy((char*)result->data, &word, (size_t)n);
    return str_seal_n(result, a->pub + b->pub);
}
MARK(pa_str_concat, rt_concat);

PyAdamasStr* pa_str_slice(PyAdamasStr* s, int64_t start, int64_t stop, int64_t step) {
    /* Preserve full references, suffix views and the single-character cache. */
    if (s->pub == s->len && step != 1 && step != INT64_MIN && step != 0) {
        int64_t lo, hi, stride;
        slice_bounds(s->len, start, stop, step, &lo, &hi, &stride);
        int64_t span = stride > 0 ? hi - lo : lo - hi;
        int64_t magnitude = stride > 0 ? stride : -stride;
        int64_t count = span > 0 ? 1 + (span - 1) / magnitude : 0;
        if (count >= 2 && count <= 8) {
            int64_t word = kernel_rt_slice(DATA(s), lo, stride, count);
            return str_new_ascii((const char*)&word, count);
        }
    }
    return original_pa_str_slice(s, start, stop, step);
}
MARK(pa_str_slice, rt_slice);
