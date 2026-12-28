/* P1-2a: scalar int64/uint64 in-place sort and integer key min/max fast paths.
   Float, str, descriptor, unknown, reverse, and non-aliased key sorts stay in C. */
#include "rt_internal.h"
#include <stdlib.h>

extern int64_t kernel_rt_sort_i64(int64_t* data, int64_t n);
extern int64_t kernel_rt_sort_u64(int64_t* data, int64_t n);
extern int64_t kernel_rt_minmax_i64(const int64_t* keys, int64_t n, int64_t want_max);

extern __typeof__(pa_list_sort) original_pa_list_sort;
extern __typeof__(pa_list_sort_by_inplace) original_pa_list_sort_by_inplace;
extern __typeof__(pa_minmax_by_keys) original_pa_minmax_by_keys;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

enum { SORT_KERNEL_MIN = 8 };

void pa_list_sort(PyAdamasList* l, int64_t kind, PyAdamasStr* desc) {
    if (l->len < 2) return;
    if (l->elem_kind == 0 && l->len >= SORT_KERNEL_MIN && (kind == 0 || kind == 5)) {
        int64_t done = kind == 5 ? kernel_rt_sort_u64(l->data, l->len)
                                 : kernel_rt_sort_i64(l->data, l->len);
        if (done != l->len) panic_c("invalid scalar sort length");
        return;
    }
    original_pa_list_sort(l, kind, desc);
}
MARK(pa_list_sort);

void pa_list_sort_by_inplace(PyAdamasList* dst, PyAdamasList* keys, int64_t kind,
                             PyAdamasStr* desc) {
    if (dst->len < 2) return;
    if (dst == keys && dst->elem_kind == 0 && desc == NULL &&
        dst->len >= SORT_KERNEL_MIN && (kind == 0 || kind == 5)) {
        int64_t done = kind == 5 ? kernel_rt_sort_u64(dst->data, dst->len)
                                 : kernel_rt_sort_i64(dst->data, dst->len);
        if (done != dst->len) panic_c("invalid scalar sort length");
        return;
    }
    original_pa_list_sort_by_inplace(dst, keys, kind, desc);
}
MARK(pa_list_sort_by_inplace);

int64_t pa_minmax_by_keys(PyAdamasList* seq, PyAdamasList* keys, int64_t kind,
                          PyAdamasStr* desc, int64_t want_max) {
    if (getenv("PA_MM_DBG"))
        return original_pa_minmax_by_keys(seq, keys, kind, desc, want_max);
    const char* empty_msg = want_max ? "max() arg is an empty sequence"
                                     : "min() arg is an empty sequence";
    if (!seq) pa_raise_c("TypeError", "min/max expects an iterable");
    if (seq->len == 0) pa_raise_c("ValueError", empty_msg);
    if (!keys || keys->len != seq->len)
        pa_raise_c("RuntimeError", "min/max: key table size mismatch");
    if (kind != 0 && kind != 1 && kind != 2)
        pa_raise_c("TypeError", "min/max(key=) is not supported for this key type yet");
    if (kind == 0 && seq->len >= SORT_KERNEL_MIN) {
        int64_t bi = kernel_rt_minmax_i64(keys->data, keys->len, want_max);
        if (bi < 0 || bi >= seq->len) panic_c("invalid minmax index");
        int64_t v = seq->data[bi];
        pa_rc_inc_unknown(v);
        return v;
    }
    return original_pa_minmax_by_keys(seq, keys, kind, desc, want_max);
}
MARK(pa_minmax_by_keys);
