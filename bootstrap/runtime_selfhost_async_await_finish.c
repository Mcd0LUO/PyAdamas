/* Gather awaitable wrapper closing runtime/rt_async_await.c (1/1 export). */
#include "rt_internal.h"

extern int64_t kernel_rt_gather_result_kind(int64_t result_kind);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

void* pa_asyncio_gather(PyAdamasList* coros, int64_t result_kind) {
    loop_ensure();
    PyAdamasAwait* w = await_new(2);
    /* Pin w across children and results list allocations. */
    pa_gc_pin(w);
    int64_t n = coros ? coros->len : 0;
    w->children = pa_list_new(n, 1);
    /* Result ownership comes from call-site static type (0 raw, 1 heap, 2 unknown);
       map kind 4 (unboxed doubles) to 0 so bits never enter unknown heap probes. */
    result_kind = kernel_rt_gather_result_kind(result_kind);
    w->results = pa_list_new(n, result_kind);
    for (int64_t i = 0; i < n; ++i) {
        int64_t v = coros->data[i];
        pa_rc_inc((void*)(uintptr_t)v);
        pa_list_append(w->children, v, 2);
        pa_list_append(w->results, 0, 2);
    }
    w->remaining = n;
    pa_gc_unpin(w);
    return w;
}
MARK(pa_asyncio_gather);
