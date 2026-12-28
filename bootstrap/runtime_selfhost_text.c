/* R2: C owns allocation and publication. Only fresh outputs are writable. */
#define PA_RC_NO_INLINE
#include "rt_internal.h"
#include <string.h>

typedef const uint8_t* Bytes;
extern int64_t kernel_rt_case(Bytes, int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_replace(Bytes, int64_t, Bytes, int64_t, Bytes, int64_t,
                                 int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_trim(Bytes, int64_t, Bytes, int64_t, int64_t);
extern int64_t kernel_rt_cp_index(Bytes, int64_t, int64_t);
#define DATA(s) ((Bytes)(s)->data)
#define MARK(fn, name) extern __typeof__(fn) pilot_##name __attribute__((alias(#fn)))

extern int64_t kernel_rt_equal(Bytes, Bytes, int64_t);
extern int64_t kernel_rt_compare(Bytes, int64_t, Bytes, int64_t);
extern int64_t kernel_rt_match(Bytes, int64_t, Bytes, int64_t, int64_t);
extern int64_t kernel_rt_classify(Bytes, int64_t, int64_t);
extern int64_t kernel_rt_decode(Bytes, int64_t);
extern int64_t kernel_rt_encode(int64_t);
extern int64_t kernel_rt_concat(Bytes, int64_t, Bytes, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_slice(Bytes, int64_t, int64_t, int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_bytes_slice(Bytes, int64_t, int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_hex(Bytes, int64_t, uint8_t*, int64_t);

/* Private aliases in the copied reference object, never the public wrappers. */
extern __typeof__(pa_str_method) original_pa_str_method;
extern __typeof__(pa_bytes_method) original_pa_bytes_method;
extern __typeof__(pa_str_slice) original_pa_str_slice;
extern __typeof__(pa_bytes_slice) original_pa_bytes_slice;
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

enum { REPLACE = 11, FIND = 12, RFIND, PREFIX, SUFFIX, COUNT, ASCII_ONLY = 34 };

static PyAdamasStr* output(int64_t len);
static PyAdamasStr* publish(PyAdamasStr* s, int64_t wrote, int64_t count);

/* Long patterns retain the optimized C search. Empty patterns count gaps,
   not bytes, for text. Bound both products before allocating the output. */
static inline __attribute__((always_inline)) PyAdamasStr* replace_short(
        PyAdamasStr* s, PyAdamasStr* old, PyAdamasStr* nw, int64_t limit, int binary) {
    if (old->len > 32) return NULL;
    int64_t hits = kernel_rt_replace(DATA(s), s->len, DATA(old), old->len, DATA(nw), nw->len,
                                     limit, binary, NULL, -1);
    int64_t units = binary ? s->len : s->pub;
    if (hits < 0 || hits > units + 1 || (limit >= 0 && hits > limit))
        panic_c("invalid replace count");
    int64_t removed, added;
    if (__builtin_mul_overflow(hits, old->len, &removed) || removed > s->len ||
        __builtin_mul_overflow(hits, nw->len, &added) || added > INT64_MAX - (s->len - removed))
        panic_c("string too large");
    int64_t n = s->len - removed + added;
    int64_t count = binary ? n : units - hits * old->pub + hits * nw->pub;
    PyAdamasStr* result = output(n);
    int64_t wrote = kernel_rt_replace(DATA(s), s->len, DATA(old), old->len, DATA(nw), nw->len,
                                      hits, binary, (uint8_t*)result->data, n);
    return publish(result, wrote, count);
}

/* Match both method tables. Strip by a non-ASCII string set needs the
   original code-point matcher; a binary set always denotes individual bytes. */
static inline __attribute__((always_inline)) PyAdamasStr* transform(
        PyAdamasStr* s, int64_t op, int64_t arg, int bytes) {
    if (op == 0 || op == 1 || op == 21 || op == 22 || op == 36) {
        if (op == 22 && !kernel_rt_classify(DATA(s), s->len, ASCII_ONLY)) return NULL;
        PyAdamasStr* result = output(s->len);
        int64_t wrote = kernel_rt_case(DATA(s), s->len, op, (uint8_t*)result->data, s->len);
        return publish(result, wrote, bytes ? s->len : s->pub);
    }
    if (op < 2 || op > 7) return NULL;
    PyAdamasStr* chars = (PyAdamasStr*)(uintptr_t)arg;
    if (!bytes && chars && !kernel_rt_classify(DATA(chars), chars->len, ASCII_ONLY)) return NULL;
    Bytes set = chars ? DATA(chars) : NULL;
    int64_t length = chars ? chars->len : -1;
    int64_t left = 0, right = 0;
    if (op != 4 && op != 7) left = kernel_rt_trim(DATA(s), s->len, set, length, 0);
    if (op != 3 && op != 6 && left < s->len)
        right = kernel_rt_trim(DATA(s) + left, s->len - left, set, length, 1);
    if (!left && !right) {
        pa_rc_inc(s);
        return s;
    }
    int64_t n = s->len - left - right;
    PyAdamasStr* result = output(n);
    if (n) memcpy((char*)result->data, s->data + left, (size_t)n);
    return publish(result, n, bytes ? n : s->pub - left - right);
}

int64_t pa_bytes_method(PyAdamasStr* s, int64_t op, int64_t arg, int64_t start, int64_t end) {
    PyAdamasStr* converted = op == REPLACE
        ? replace_short(s, (PyAdamasStr*)(uintptr_t)arg, (PyAdamasStr*)(uintptr_t)start, end, 1)
        : transform(s, op, arg, 1);
    if (converted) return (int64_t)converted;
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
    PyAdamasStr* converted = op == REPLACE
        ? replace_short(s, (PyAdamasStr*)(uintptr_t)arg, (PyAdamasStr*)(uintptr_t)start, end, 0)
        : transform(s, op, arg, 0);
    if (converted) return (int64_t)converted;
    if (op == FIND || op == RFIND || op == COUNT) {
        PyAdamasStr* sub = (PyAdamasStr*)(uintptr_t)arg;
        if (sub->len <= 32) {
            if (s->pub == s->len && sub->pub == sub->len)
                return pa_bytes_method(s, op, arg, start, end);
            /* Slice bounds and the public result are in code points. */
            if (start < 0) start += s->pub;
            if (start < 0) start = 0;
            if (end < 0) end += s->pub;
            if (end > s->pub) end = s->pub;
            if (end < 0) end = 0;
            if (start > end) return op == COUNT ? 0 : -1;
            if (!sub->len) return op == COUNT ? end - start + 1 : (op == RFIND ? end : start);
            int64_t lo = str_cp_to_byte(s, start), hi = str_cp_to_byte(s, end);
            if (lo < 0 || hi < lo || hi > s->len) panic_c("invalid UTF-8 search window");
            Bytes data = DATA(s) + lo;
            int64_t found = kernel_rt_match(data, hi - lo, DATA(sub), sub->len, op);
            if (op == COUNT || found < 0) return found;
            int64_t index = kernel_rt_cp_index(data, hi - lo, found);
            return index < 0 ? -1 : start + index;
        }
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

/* The temporary owns the new result during any stack/null guard unwind. */
static PyAdamasStr* output(int64_t len) {
    PyAdamasStr* s = str_alloc_raw(len);
    pa_rc_temp(s);
    return s;
}

static PyAdamasStr* publish(PyAdamasStr* s, int64_t wrote, int64_t count) {
    if (wrote != s->len || s->data[s->len] != 0) panic_c("invalid text kernel output");
    str_seal_n(s, count);
    pa_rc_temp_take(s);
    return s;
}

static inline __attribute__((always_inline)) PyAdamasStr* concatenate(
        PyAdamasStr* a, PyAdamasStr* b, int bytes) {
    if (a->len < 0 || b->len < 0 || b->len > INT64_MAX - a->len) panic_c("string too large");
    int64_t n = a->len + b->len;
    if (!bytes && n == 8 && pa_env_str_fused) return original_pa_str_concat(a, b);
    PyAdamasStr* s = output(n);
    int64_t wrote = kernel_rt_concat(DATA(a), a->len, DATA(b), b->len, (uint8_t*)s->data, n);
    return publish(s, wrote, bytes ? n : a->pub + b->pub);
}

PyAdamasStr* pa_str_concat(PyAdamasStr* a, PyAdamasStr* b) {
    return concatenate(a, b, 0);
}
MARK(pa_str_concat, rt_concat);

PyAdamasStr* pa_bytes_concat(PyAdamasStr* a, PyAdamasStr* b) {
    return concatenate(a, b, 1);
}
MARK(pa_bytes_concat, rt_bytes_concat);

static int64_t slice_count(int64_t lo, int64_t hi, int64_t stride) {
    /* slice_bounds has already normalized zero and the INT64_MIN sentinel. */
    int64_t span = stride > 0 ? hi - lo : lo - hi;
    return span > 0 ? 1 + (span - 1) / (stride > 0 ? stride : -stride) : 0;
}

PyAdamasStr* pa_str_slice(PyAdamasStr* s, int64_t start, int64_t stop, int64_t step) {
    int64_t lo, hi, stride;
    slice_bounds(s->pub, start, stop, step, &lo, &hi, &stride);
    int64_t count = slice_count(lo, hi, stride);
    /* Retain original empty, interned character, full and suffix-view paths. */
    if (count <= 1 || (stride == 1 && hi == s->pub))
        return original_pa_str_slice(s, start, stop, step);
    if (s->pub == s->len) {
        PyAdamasStr* result = output(count);
        int64_t wrote = kernel_rt_bytes_slice(DATA(s), s->len, lo, stride, (uint8_t*)result->data, count);
        return publish(result, wrote, count);
    }
    int64_t off = str_cp_to_byte(s, lo);
    int64_t len = kernel_rt_slice(DATA(s), s->len, off, stride, count, NULL, -1);
    if (len < count || len > s->len) return original_pa_str_slice(s, start, stop, step);
    PyAdamasStr* result = output(len);
    int64_t wrote = kernel_rt_slice(DATA(s), s->len, off, stride, count, (uint8_t*)result->data, len);
    return publish(result, wrote, count);
}
MARK(pa_str_slice, rt_slice);

PyAdamasStr* pa_bytes_slice(PyAdamasStr* s, int64_t start, int64_t stop, int64_t step) {
    int64_t lo, hi, stride;
    slice_bounds(s->len, start, stop, step, &lo, &hi, &stride);
    if (stride == 1 && hi == s->len) return original_pa_bytes_slice(s, start, stop, step);
    int64_t count = slice_count(lo, hi, stride);
    PyAdamasStr* result = output(count);
    int64_t wrote = kernel_rt_bytes_slice(DATA(s), s->len, lo, stride, (uint8_t*)result->data, count);
    return publish(result, wrote, count);
}
MARK(pa_bytes_slice, rt_bytes_slice);

PyAdamasStr* pa_bytes_hex(PyAdamasStr* s) {
    if (s->len < 0 || s->len > INT64_MAX / 2) panic_c("string too large");
    int64_t n = s->len * 2;
    PyAdamasStr* result = output(n);
    int64_t wrote = kernel_rt_hex(DATA(s), s->len, (uint8_t*)result->data, n);
    return publish(result, wrote, n);
}
MARK(pa_bytes_hex, rt_hex);
