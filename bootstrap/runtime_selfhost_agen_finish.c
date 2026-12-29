/* Async-generator awaitable wrappers closing runtime/rt_agen.c (5/5 exports). */
#include "rt_internal.h"

extern int64_t kernel_rt_agen_await_kind(int64_t ok);
extern int64_t kernel_rt_agen_default_flag(int64_t box);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static PyAdamasAwait* pilot_agen_new(void* gen, const char* msg) {
    int64_t kind = kernel_rt_agen_await_kind(frame_is_agen(gen));
    if (kind == 0) pa_raise_c("TypeError", msg);
    loop_ensure();
    PyAdamasAwait* d = await_new(kind);
    d->driver_gen = (int64_t)gen;
    pa_rc_inc(gen);
    return d;
}

void* pa_asyncgen_anext(void* gen) {
    PyAdamasAwait* d = pilot_agen_new(gen, "__anext__() expects an async generator");
    d->driver_sent = pa_dyn_none();
    return d;
}
MARK(pa_asyncgen_anext);

void* pa_asyncgen_anext_default(void* gen, int64_t fallback, int64_t box) {
    PyAdamasAwait* d = (PyAdamasAwait*)pa_asyncgen_anext(gen);
    d->driver_default = (int64_t)kernel_rt_agen_default_flag(box);
    d->result = fallback;
    pa_rc_inc_unknown(fallback);
    return d;
}
MARK(pa_asyncgen_anext_default);

void* pa_asyncgen_asend(void* gen, int64_t sent) {
    PyAdamasAwait* d = pilot_agen_new(gen, "asend() expects an async generator");
    d->driver_sent = sent;  // caller transfers ownership
    return d;
}
MARK(pa_asyncgen_asend);

void* pa_asyncgen_aclose(void* gen) {
    PyAdamasAwait* d = pilot_agen_new(gen, "aclose() expects an async generator");
    d->driver_sent = pa_dyn_none();
    d->driver_close = 1;
    return d;
}
MARK(pa_asyncgen_aclose);

void* pa_asyncgen_athrow(void* gen, PyAdamasExcValue* exc) {
    PyAdamasAwait* d = pilot_agen_new(gen, "athrow() expects an async generator");
    d->driver_sent = pa_dyn_none();
    d->driver_throw = (int64_t)pa_exc_from_value(exc);
    return d;
}
MARK(pa_asyncgen_athrow);
