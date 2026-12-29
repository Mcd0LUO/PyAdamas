/* Batch D: pure NaN-boxing bit-manipulation wrappers backed by leaf kernels.
   Matches runtime/rt_any.c without touching heap allocation or RC paths. */
#include "rt_internal.h"

extern int64_t kernel_rt_nb_encode_none(int64_t int_tag, int64_t imm);
extern int64_t kernel_rt_nb_encode_bool(int64_t b, int64_t int_tag, int64_t imm);
extern int64_t kernel_rt_nb_untag_int(uint64_t v);
extern uint64_t kernel_rt_nb_tag_ptr(uint64_t p);
extern uint64_t kernel_rt_nb_untag_ptr(uint64_t w);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

int64_t pa_nanbox_encode_none(int64_t unused) {
    (void)unused;
    return kernel_rt_nb_encode_none(pa_nanbox_int_tag, pa_nanbox_imm);
}
MARK(pa_nanbox_encode_none);

int64_t pa_nanbox_encode_bool(int64_t b) {
    return kernel_rt_nb_encode_bool(b, pa_nanbox_int_tag, pa_nanbox_imm);
}
MARK(pa_nanbox_encode_bool);

int64_t pa_nanbox_int_lenient(int64_t v) {
    if (pa_nanbox_int_tag && pa_nanbox_is_int(v))
        return kernel_rt_nb_untag_int((uint64_t)v);
    return v;
}
MARK(pa_nanbox_int_lenient);

int64_t pa_nanbox_untag_value(int64_t v) {
    if (pa_nanbox_is_int(v))
        return kernel_rt_nb_untag_int((uint64_t)v);
    return v;
}
MARK(pa_nanbox_untag_value);

int64_t pa_nanbox_tagged_ptr(void* p) {
    return (int64_t)kernel_rt_nb_tag_ptr((uint64_t)(uintptr_t)p);
}
MARK(pa_nanbox_tagged_ptr);

void* pa_nanbox_untag_ptr_raw(int64_t w) {
    return (void*)(uintptr_t)kernel_rt_nb_untag_ptr((uint64_t)w);
}
MARK(pa_nanbox_untag_ptr_raw);

int64_t pa_any_encode_heap(void* p) {
    if (pa_nanbox_int_tag) return (int64_t)kernel_rt_nb_tag_ptr((uint64_t)(uintptr_t)p);
    return (int64_t)(uintptr_t)p;
}
MARK(pa_any_encode_heap);
