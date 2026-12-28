/* P1-1a: list copy, repeat, slice, extend, insert, delete, and inplace repeat.
   RC, ownership, GC barriers, kind-2 bitmaps, and float conversions remain in C. */
#include "rt_internal.h"
#include <limits.h>

extern int64_t kernel_rt_copy_words(const int64_t* src, int64_t n, int64_t* out, int64_t capacity);
extern int64_t kernel_rt_repeat_words(const int64_t* src, int64_t length, int64_t count,
                                      int64_t* out, int64_t capacity);
extern int64_t kernel_rt_repeat_inplace_words(int64_t* data, int64_t length, int64_t count);
extern int64_t kernel_rt_slice_bounds(int64_t length, int64_t start, int64_t stop, int64_t step,
                                      int64_t* out, int64_t capacity);
extern int64_t kernel_rt_slice_copy_words(const int64_t* src, int64_t lo, int64_t hi, int64_t st,
                                          int64_t* out, int64_t capacity);
extern int64_t kernel_rt_shift_right_words(int64_t* data, int64_t length, int64_t idx);
extern int64_t kernel_rt_shift_left_words(int64_t* data, int64_t length, int64_t idx);

extern __typeof__(pa_list_repeat) original_pa_list_repeat;
extern __typeof__(pa_list_copy) original_pa_list_copy;
extern __typeof__(pa_list_slice) original_pa_list_slice;
extern __typeof__(pa_list_extend) original_pa_list_extend;
extern __typeof__(pa_list_insert) original_pa_list_insert;
extern __typeof__(pa_list_del_index) original_pa_list_del_index;
extern __typeof__(pa_list_inplace_repeat) original_pa_list_inplace_repeat;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

enum { LIST_KERNEL_MIN = 8, LIST_REPEAT_PREALLOC_CAP = (1 << 20) };

static int is_plain_kind(int64_t kind) {
    return kind == 0 || kind == 4;
}

PyAdamasList* pa_list_repeat(PyAdamasList* l, int64_t n) {
    int64_t len = l ? l->len : 0;
    int64_t kind = l ? l->elem_kind : 0;
    if (n <= 0 || len == 0 || !is_plain_kind(kind))
        return original_pa_list_repeat(l, n);
    if (len > INT64_MAX / n) panic_c("list repeat: result too large");
    int64_t total = len * n;
    if (total < LIST_KERNEL_MIN || total > LIST_REPEAT_PREALLOC_CAP)
        return original_pa_list_repeat(l, n);
    PyAdamasList* out = pa_list_new(total, kind);
    if (kernel_rt_repeat_words(l->data, len, n, out->data, total) != total)
        panic_c("invalid list repeat output");
    out->len = total;
    return out;
}
MARK(pa_list_repeat);

PyAdamasList* pa_list_copy(PyAdamasList* src) {
    if (!src || src->len < LIST_KERNEL_MIN || !is_plain_kind(src->elem_kind))
        return original_pa_list_copy(src);
    PyAdamasList* out = pa_list_new(src->len, src->elem_kind);
    if (kernel_rt_copy_words(src->data, src->len, out->data, src->len) != src->len)
        panic_c("invalid list copy output");
    out->len = src->len;
    return out;
}
MARK(pa_list_copy);

PyAdamasList* pa_list_slice(PyAdamasList* src, int64_t start, int64_t stop, int64_t step) {
    int64_t bounds[4];
    int64_t rc = kernel_rt_slice_bounds(src->len, start, stop, step, bounds, 4);
    if (rc == -2) pa_raise_c("ValueError", "slice step cannot be zero");
    if (rc != 4) panic_c("invalid slice bounds");
    int64_t lo = bounds[0], hi = bounds[1], st = bounds[2], count = bounds[3];
    if (count < LIST_KERNEL_MIN || !is_plain_kind(src->elem_kind))
        return original_pa_list_slice(src, start, stop, step);
    PyAdamasList* out = pa_list_new(count, src->elem_kind);
    if (kernel_rt_slice_copy_words(src->data, lo, hi, st, out->data, count) != count)
        panic_c("invalid list slice output");
    out->len = count;
    return out;
}
MARK(pa_list_slice);

void pa_list_extend(PyAdamasList* dst, PyAdamasList* src) {
    int64_t slen = src->len;
    if (dst == src || slen < LIST_KERNEL_MIN || dst->heap_bits ||
        !((dst->elem_kind == 0 && src->elem_kind == 0) ||
          (dst->elem_kind == 4 && src->elem_kind == 4))) {
        original_pa_list_extend(dst, src);
        return;
    }
    if (dst->len + slen > dst->cap) {
        int64_t ncap = dst->cap ? dst->cap : 4;
        while (ncap < dst->len + slen) ncap *= 2;
        list_buf_grow(dst, ncap);
    }
    if (kernel_rt_copy_words(src->data, slen, dst->data + dst->len, slen) != slen)
        panic_c("invalid list extend output");
    dst->len += slen;
}
MARK(pa_list_extend);

void pa_list_insert(PyAdamasList* l, int64_t i, int64_t v, int64_t heap) {
    if (!is_plain_kind(l->elem_kind) || (l->elem_kind == 4 && heap != 4)) {
        original_pa_list_insert(l, i, v, heap);
        return;
    }
    int64_t orig_i = i;
    if (i < 0) i += l->len;
    if (i < 0) i = 0;
    if (i > l->len) i = l->len;
    if (l->len - i < LIST_KERNEL_MIN) {
        original_pa_list_insert(l, orig_i, v, heap);
        return;
    }
    if (l->len == l->cap) {
        int64_t ncap = l->cap ? l->cap * 2 : 4;
        list_buf_grow(l, ncap);
    }
    pa_list_store_kind(l, i, v, heap);
    if (kernel_rt_shift_right_words(l->data, l->len, i) != l->len - i)
        panic_c("invalid list insert shift");
    l->data[i] = v;
    ++l->len;
}
MARK(pa_list_insert);

void pa_list_del_index(PyAdamasList* l, int64_t i) {
    if (!l || !is_plain_kind(l->elem_kind)) {
        original_pa_list_del_index(l, i);
        return;
    }
    int64_t orig_i = i;
    if (i < 0) i += l->len;
    if (i < 0 || i >= l->len || l->len - i - 1 < LIST_KERNEL_MIN) {
        original_pa_list_del_index(l, orig_i);
        return;
    }
    if (kernel_rt_shift_left_words(l->data, l->len, i) != l->len - i - 1)
        panic_c("invalid list delete shift");
    l->len--;
}
MARK(pa_list_del_index);

void pa_list_inplace_repeat(PyAdamasList* l, int64_t n) {
    int64_t len = l->len;
    if (n <= 1 || len == 0 || !is_plain_kind(l->elem_kind)) {
        original_pa_list_inplace_repeat(l, n);
        return;
    }
    if (len > INT64_MAX / n) panic_c("list repeat: result too large");
    int64_t total = len * n;
    if (total < LIST_KERNEL_MIN) {
        original_pa_list_inplace_repeat(l, n);
        return;
    }
    if (total > l->cap) list_buf_grow(l, total);
    if (kernel_rt_repeat_inplace_words(l->data, len, n) != total)
        panic_c("invalid list inplace repeat");
    l->len = total;
}
MARK(pa_list_inplace_repeat);
