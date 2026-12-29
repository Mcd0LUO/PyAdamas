/* Closure allocation wrapper closing runtime/rt_closure.c (1/1 exports). */
#include "rt_api_memory.h"
#include <stdint.h>

extern int64_t kernel_rt_closure_size(int64_t n_caps);
extern void closure_destroy(void* p);
extern void closure_gc_release(void* p);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

void* pa_closure_new(int64_t code, int64_t n_caps) {
    int64_t size = kernel_rt_closure_size(n_caps);
    if (size < 0) panic_c("negative closure capture count");
    void* p = rc_alloc(size, closure_destroy, closure_gc_release, PYADAMAS_RC_CLOSURE);
    ((int64_t*)p)[0] = code;
    ((int64_t*)p)[1] = n_caps;
    return p;
}
MARK(pa_closure_new);
