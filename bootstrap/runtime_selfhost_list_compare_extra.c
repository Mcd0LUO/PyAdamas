/* P1-2b: integer fast paths for pa_list_eq and pa_list_contains.
   Non-'i' chains, mixed numeric/float/str/unknown, and nested equality stay in C. */
#include "rt_internal.h"

extern int64_t kernel_rt_eq_words(const int64_t* a, const int64_t* b, int64_t n);
extern int64_t kernel_rt_contains_words(const int64_t* data, int64_t n, int64_t value);

extern __typeof__(pa_list_eq) original_pa_list_eq;
extern __typeof__(pa_list_contains) original_pa_list_contains;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

enum { CMP_KERNEL_MIN = 8 };

int64_t pa_list_eq(PyAdamasList* a, PyAdamasList* b, PyAdamasStr* chain) {
    if (a == b) return 1;
    if (!a || !b) return 0;
    if (a->len != b->len) return 0;
    if (a->len >= CMP_KERNEL_MIN && a->elem_kind == 0 && b->elem_kind == 0 &&
        chain && chain->len == 1 && chain->data[0] == 'i') {
        return kernel_rt_eq_words(a->data, b->data, a->len);
    }
    return original_pa_list_eq(a, b, chain);
}
MARK(pa_list_eq);

int64_t pa_list_contains(PyAdamasList* l, int64_t v, int64_t kind) {
    if (l->elem_kind == 0 && kind == 0 && l->len >= CMP_KERNEL_MIN) {
        return kernel_rt_contains_words(l->data, l->len, v);
    }
    return original_pa_list_contains(l, v, kind);
}
MARK(pa_list_contains);
