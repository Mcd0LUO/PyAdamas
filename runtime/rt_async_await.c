#include "rt_internal.h"

/* Runtime awaitable (sleep/gather/etc.); magic distinguishes it from coroutine frames.
   waiter owns one ref to a coroutine or parent awaitable, transferred on completion. */

int frame_is_coro(void* p) {
    if (!p) return 0;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (!rc_index_has(h)) return 0;
    if (h->kind != PYADAMAS_RC_OBJ_GEN || h->size < (int64_t)PYADAMAS_GEN_HEADER * 8) return 0;
    return ((int64_t*)p)[6] == PYADAMAS_CORO_MAGIC;
}

int frame_is_agen(void* p) {
    if (!p) return 0;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (!rc_index_has(h)) return 0;
    if (h->kind != PYADAMAS_RC_OBJ_GEN || h->size < (int64_t)PYADAMAS_GEN_HEADER * 8) return 0;
    return ((int64_t*)p)[6] == PYADAMAS_AGEN_MAGIC;
}

int is_await_obj(void* p) {
    if (!p) return 0;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (!rc_index_has(h)) return 0;
    if (h->kind != PYADAMAS_RC_OBJ_AWAIT || h->size < (int64_t)sizeof(PyAdamasAwait)) return 0;
    return *(int64_t*)p == PYADAMAS_AWAIT_MAGIC;
}

void await_destroy(void* p) {
    PyAdamasAwait* w = (PyAdamasAwait*)p;
    if (w->result_kind) pa_rc_dec_unknown(w->result);
    if (w->exc) exc_free((PyAdamasException*)w->exc);
    if (w->waiter) pa_rc_dec((void*)w->waiter);
    if (w->task_coro) pa_rc_dec((void*)w->task_coro);
    if (w->driver_gen) pa_rc_dec((void*)w->driver_gen);
    if (w->driver_sent) pa_rc_dec_unknown(w->driver_sent);
    if (w->driver_throw) exc_free((PyAdamasException*)w->driver_throw);
    if (w->waiters) pa_rc_dec(w->waiters);
    if (w->results) pa_rc_dec(w->results);
    if (w->children) pa_rc_dec(w->children);
    if (w->callbacks) pa_rc_dec(w->callbacks);
}

void await_gc_release(void* p) {
    PyAdamasAwait* w = (PyAdamasAwait*)p;
    /* Future result may be a raw integer; do not treat nonzero word as a heap ref. */
    if (w->result_kind) pa_own_gc_unref(2, w->result);
    if (w->waiter) pa_gc_unref_child((void*)w->waiter);
    if (w->task_coro) pa_gc_unref_child((void*)w->task_coro);
    if (w->driver_gen) pa_gc_unref_child((void*)w->driver_gen);
    pa_own_gc_unref(2, w->driver_sent);
    if (w->waiters) pa_gc_unref_child(w->waiters);
    if (w->results) pa_gc_unref_child(w->results);
    if (w->children) pa_gc_unref_child(w->children);
    if (w->callbacks) pa_gc_unref_child(w->callbacks);
}

/* GC sweep/shutdown skips dtors; free malloc-backed exception objects explicitly here. */
void free_attached_exception(void* payload, int64_t size) {
    if (!payload || size < 8) return;
    int64_t* p = (int64_t*)payload;
    if (p[0] == PYADAMAS_EXCVAL_MAGIC && size >= (int64_t)sizeof(PyAdamasExcValue)) {
        // Free malloc-backed exception value type/message (dtor does not run on GC sweep).
        PyAdamasExcValue* v = (PyAdamasExcValue*)payload;
        free(v->type);
        free(v->message);
        /* Release physical frame chain too; explicit causes may form cycles. */
        pa_trace_free(v->trace);
        pa_trace_free(v->trace_extra);
        v->type = NULL;
        v->message = NULL;
        return;
    }
    if (p[0] == PYADAMAS_AWAIT_MAGIC && size >= (int64_t)sizeof(PyAdamasAwait)) {
        PyAdamasAwait* w = (PyAdamasAwait*)payload;
        if (w->driver_throw) {
            exc_free((PyAdamasException*)w->driver_throw);
            w->driver_throw = 0;
        }
        if (w->exc) {
            exc_free((PyAdamasException*)w->exc);
            w->exc = 0;
        }
        return;
    }
    if (size >= (int64_t)PYADAMAS_GEN_HEADER * 8 &&
        (p[6] == PYADAMAS_CORO_MAGIC || p[6] == PYADAMAS_AGEN_MAGIC)) {
        if (p[8]) {
            exc_free((PyAdamasException*)p[8]);
            p[8] = 0;
        }
    }
}

PyAdamasAwait* await_new(int64_t kind) {
    PyAdamasAwait* w = (PyAdamasAwait*)rc_alloc((int64_t)sizeof(PyAdamasAwait), await_destroy,
                                        await_gc_release, PYADAMAS_RC_OBJ_AWAIT);
    w->magic = PYADAMAS_AWAIT_MAGIC;
    w->kind = kind;
    // Result defaults to heap ownership; Queue[float] futures clear this to 0.
    w->result_kind = 1;
    return w;
}

void* pa_asyncio_gather(PyAdamasList* coros, int64_t result_kind) {
    loop_ensure();
    PyAdamasAwait* w = await_new(2);
    /* Pin w across children and results list allocations. */
    pa_gc_pin(w);
    int64_t n = coros ? coros->len : 0;
    w->children = pa_list_new(n, 1);
    // Result ownership comes from call-site static type (0 raw, 1 heap, 2 unknown);
    // map kind 4 (unboxed doubles) to 0 so bits never enter unknown heap probes.
    if (result_kind == 4) result_kind = 0;
    else if (result_kind < 0 || result_kind > 2) result_kind = 2;
    w->results = pa_list_new(n, result_kind);
    for (int64_t i = 0; i < n; ++i) {
        int64_t v = coros->data[i];
        pa_rc_inc((void*)v);
        pa_list_append(w->children, v, 2);
        pa_list_append(w->results, 0, 2);
    }
    w->remaining = n;
    pa_gc_unpin(w);
    return w;
}

/* Complete gather, deliver result/exception to waiter, and release pending ref. */
void finish_gather(PyAdamasAwait* g) {
    if (g->done) return;
    g->done = 1;
    void* owned = pending_take(g);
    void* a = (void*)g->waiter;
    g->waiter = 0;
    if (g->exc) {
        PyAdamasException* e = (PyAdamasException*)g->exc;
        g->exc = 0;
        if (a) deliver_owned(a, g, 0, e, 1);
        else exc_free(e);
    } else {
        int64_t r = (int64_t)g->results;
        g->results = 0;
        if (a) deliver_owned(a, g, r, NULL, 1);
        else g->result = r;
    }
    if (owned) pa_rc_dec(owned);
}

void gather_child_fail(PyAdamasAwait* g, PyAdamasException* e) {
    if (!g->exc) g->exc = (int64_t)e;
    else exc_free(e);
    if (g->remaining > 0) --g->remaining;
}

/* Start awaitable; takes ownership of caller ref w. */
void start_gather(PyAdamasAwait* w, void* waiter) {
    w->waiter = (int64_t)waiter;
    pa_rc_inc(waiter);
    pa_list_append(loop_pending, (int64_t)w, 2);  // takes caller ref
    w->starting = 1;
    for (int64_t i = 0; i < w->children->len; ++i) {
        void* child = (void*)w->children->data[i];
        if (frame_is_coro(child)) {
            int64_t* p = (int64_t*)child;
            if (p[1] != 0) {
                gather_child_fail(w, exc_new("RuntimeError", "coroutine was already awaited"));
            } else {
                p[7] = (int64_t)w;
                pa_rc_inc(w);
                p[1] = 4;
                pa_rc_inc(child);
                ready_push(child);
            }
        } else if (is_await_obj(child)) {
            pa_rc_inc(child);
            /* Pin child across start_awaitable allocations. */
            pa_gc_pin(child);
            start_awaitable(child, w);
            pa_gc_unpin(child);
        } else {
            gather_child_fail(w, exc_new("TypeError", "gather() argument is not awaitable"));
        }
    }
    w->starting = 0;
    /* Deliver the first error immediately; remaining children run and discard results when g->done is set. */
    if (!w->done && (w->remaining <= 0 || w->exc)) finish_gather(w);
}
