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

/* Only normal exhaustion consumes the default. A raised exception always
   follows the normal driver failure path, including errors after an await. */
static void agen_exhausted(PyAdamasAwait* d) {
    if (!d->driver_default) {
        driver_complete(d, 0, exc_new("StopAsyncIteration", ""));
        return;
    }
    int64_t value = d->result;
    d->result = 0;
    driver_complete(d, value, NULL);
}

void driver_complete(PyAdamasAwait* d, int64_t value, PyAdamasException* exc) {
    if (d->done) {
        if (exc) exc_free(exc);
        else pa_rc_dec_unknown(value);
        return;
    }
    d->done = 1;
    if (d->driver_default) {
        int64_t fallback = d->result;
        d->result = 0;
        d->driver_default = 0;
        pa_rc_dec_unknown(fallback);
    }
    void* owned = pending_take(d);
    if (d->driver_gen) {
        pa_rc_dec((void*)d->driver_gen);
        d->driver_gen = 0;
    }
    if (d->driver_sent) {
        pa_rc_dec_unknown(d->driver_sent);
        d->driver_sent = 0;
    }
    void* a = (void*)d->waiter;
    d->waiter = 0;
    if (a) deliver_owned(a, d, value, exc, 1);
    else {
        d->result = value;
        d->exc = (int64_t)exc;
    }
    if (owned) pa_rc_dec(owned);
}

void agen_drive(PyAdamasAwait* d) {
    if (!d || d->done) return;
    void* g = (void*)d->driver_gen;
    if (!g) {
        driver_complete(d, 0, exc_new("RuntimeError", "anext driver has no generator"));
        return;
    }
    int64_t* p = (int64_t*)g;
    int closing = d->driver_close != 0;
    int throwing = d->driver_throw != 0;
    int internal = d->driver_await_result != 0;
    d->driver_await_result = 0;
    d->pending = 0;
    if (d->cancelled) {
        d->cancelled = 0;
        if (!internal) {
            driver_complete(d, 0, exc_new("CancelledError", ""));
            return;
        }
        if (!p[8]) {
            pa_rc_dec_unknown(p[2]);
            p[2] = 0;
            p[8] = (int64_t)exc_new("CancelledError", "");
        }
    }

    if (p[1] == 3 && !internal) {
        driver_complete(d, 0, exc_new("RuntimeError", "async generator is already running"));
        return;
    }
    if (closing && !internal) {
        if (p[1] == 1 || p[1] == 2) {
            driver_complete(d, 0, NULL);
            return;
        }
        if (p[0] == 0) {
            p[1] = 1;
            pa_gen_release_slots(g);
            driver_complete(d, 0, NULL);
            return;
        }
        p[8] = (int64_t)exc_new("GeneratorExit", "");
    } else if (throwing) {
        if (p[1] == 1 || p[1] == 2) {
            exc_free((PyAdamasException*)d->driver_throw);
            d->driver_throw = 0;
            driver_complete(d, 0, exc_new("StopAsyncIteration", ""));
            return;
        }
        if (p[8]) exc_free((PyAdamasException*)p[8]);
        p[8] = d->driver_throw;
        d->driver_throw = 0;
        p[1] = 0;
    } else {
        if (p[1] == 1 || (p[1] == 2 && !p[8])) {
            agen_exhausted(d);
            return;
        }
        if (p[1] == 2) {
            PyAdamasException* e = (PyAdamasException*)p[8];
            p[8] = 0;
            driver_complete(d, 0, e);
            return;
        }
    }

    p[1] = 0;
    p[5] = 0;
    p[9] = 0;
    int64_t sent = d->driver_sent;
    d->driver_sent = 0;
    if (!internal) p[2] = sent;
    else if (sent) pa_rc_dec_unknown(sent);
    PyAdamasHandler h;
    h.prev = handler_top;
    h.mark = pa_rc_mark();
    h.frame = pa_frame_top;
    h.suspend_owner = NULL;
    h.heap_alloc = 0;
    handler_top = &h;
    int64_t exc_depth0 = pa_exc_depth();
    int saved_eh_depth = pa_eh_depth;
    pa_eh_depth = 0;
    if (PA_SETJMP(h.env) != 0) {
        handler_top = h.prev;
        PyAdamasException* e = pending_exc;
        pending_exc = NULL;
        pa_rc_cleanup(h.mark);
        p[1] = 2;
        p[5] = 0;
        p[2] = 0;
        p[3] = 0;
        if (sent) pa_rc_dec_unknown(sent);
        pa_gen_release_slots(g);
        pa_exc_unwind(exc_depth0);
        pa_eh_depth = saved_eh_depth;
        if (e && exc_is_a(e->type, "StopAsyncIteration"))
            pa_exc_generator_error(e, "async generator raised StopAsyncIteration");
        else
            pa_exc_pep479(e, "async generator raised StopIteration");
        pa_trace_attach(e, g);
        if (closing && e && strcmp(e->type, "GeneratorExit") == 0) {
            exc_free(e);
            driver_complete(d, 0, NULL);
        } else {
            driver_complete(d, 0, e);
        }
        return;
    }
    ((void (*)(void*, int64_t))(uintptr_t)p[4])(g, sent);
    handler_top = h.prev;
    pa_exc_unwind(exc_depth0);
    pa_eh_depth = saved_eh_depth;
    pa_rc_cleanup(h.mark);
    p[5] = 0;
    p[2] = 0;
    if (sent) pa_rc_dec_unknown(sent);
    int64_t status = p[1];
    if (status == 3) {
        void* w = (void*)p[3];
        p[3] = 0;
        p[9] = (int64_t)w;
        d->pending = 1;
        p[1] = 3;
        if (frame_is_coro(w)) {
            int64_t* q = (int64_t*)w;
            if (q[1] != 0) {
                pa_rc_dec(w);
                driver_complete(d, 0,
                                exc_new("RuntimeError", "coroutine was already awaited"));
                return;
            }
            q[7] = (int64_t)d;
            pa_rc_inc(d);
            q[1] = 4;
            ready_push(w);
        } else if (is_await_obj(w)) {
            start_awaitable(w, d);
        } else {
            driver_complete(d, 0, exc_new("TypeError", "object is not awaitable"));
            return;
        }
        return;
    }
    if (status == 1) {
        if (closing) driver_complete(d, 0, NULL);
        else agen_exhausted(d);
        return;
    }
    if (status == 2) {
        PyAdamasException* e = (PyAdamasException*)p[8];
        p[8] = 0;
        driver_complete(d, 0, e);
        return;
    }
    {
        int64_t v = p[3];
        p[3] = 0;
        if (closing) {
            pa_rc_dec_unknown(v);
            driver_complete(d, 0, exc_new("RuntimeError", "async generator ignored GeneratorExit"));
            return;
        }
        if (d->driver_default) v = pa_dynamic_scalar(v, d->driver_default - 1);
        driver_complete(d, v, NULL);
    }
}
