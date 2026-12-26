#include "rt_internal.h"


/* Runtime awaitable (sleep/gather/etc.); magic distinguishes it from coroutine frames.
   waiter owns one ref to a coroutine or parent awaitable, transferred on completion. */

PyAdamasList* loop_ready;
PyAdamasList* loop_timers;
PyAdamasList* loop_pending;  /* live pending gather / Task / Future / fd */
PyAdamasList* loop_fds;
void* loop_roots[4];
int loop_roots_registered;
int loop_running;
void* loop_root;
int loop_root_state;  /* 0 pending, 1 done, 2 failed */
int64_t loop_root_result;
PyAdamasException* loop_root_exc;

int64_t now_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0;
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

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

void loop_ensure(void) {
    /* Register the four global slot addresses as GC roots before allocating lists so
       a major GC triggered mid-init cannot sweep earlier lists. */
    if (!loop_roots_registered) {
        loop_roots[0] = (void*)&loop_ready;
        loop_roots[1] = (void*)&loop_timers;
        loop_roots[2] = (void*)&loop_pending;
        loop_roots[3] = (void*)&loop_fds;
        pa_gc_add_roots((void**)loop_roots, 4);
        loop_roots_registered = 1;
    }
    if (!loop_ready) {
        loop_ready = pa_list_new(8, 1);
        loop_timers = pa_list_new(8, 1);
        loop_pending = pa_list_new(8, 1);
        loop_fds = pa_list_new(8, 1);
    }
}

void ready_push(void* c) { pa_list_append(loop_ready, (int64_t)c, 2); }

/* Ready queue uses head index + amortized compaction (when head > len/2 and >= 1024).
   Clear popped slots (without dec: ownership transferred) so GC root loop_ready does not retain them. */
static int64_t ready_head;

/* Push to front for direct awaits completing synchronously (no scheduling point in CPython).
   Reuse space before head if available, else shift elements right. */
static void ready_push_front(void* c) {
    if (loop_ready && ready_head > 0) {
        loop_ready->data[--ready_head] = (int64_t)c;
        return;
    }
    pa_list_append(loop_ready, (int64_t)c, 2);
    int64_t n = loop_ready->len;
    if (n > 1) {
        memmove(&loop_ready->data[1], &loop_ready->data[0],
                sizeof(int64_t) * (size_t)(n - 1));
        loop_ready->data[0] = (int64_t)c;
    }
    ready_head = 0;
}

void* ready_pop(void) {
    if (!loop_ready || ready_head >= loop_ready->len) {
        if (loop_ready) loop_ready->len = 0;
        ready_head = 0;
        return NULL;
    }
    void* c = (void*)loop_ready->data[ready_head];
    loop_ready->data[ready_head] = 0;
    ++ready_head;
    if (ready_head >= loop_ready->len) {
        loop_ready->len = 0;
        ready_head = 0;
    } else if (ready_head >= 1024 && ready_head * 2 >= loop_ready->len) {
        int64_t rest = loop_ready->len - ready_head;
        memmove(&loop_ready->data[0], &loop_ready->data[ready_head],
                sizeof(int64_t) * (size_t)rest);
        loop_ready->len = rest;
        ready_head = 0;
    }
    return c;
}

/* Remove entry i and transfer ownership to caller. */
int64_t list_take_at(PyAdamasList* l, int64_t i) {
    int64_t v = l->data[i];
    memmove(&l->data[i], &l->data[i + 1], sizeof(int64_t) * (size_t)(l->len - i - 1));
    l->len--;
    return v;
}

void list_clear_owned(PyAdamasList* l) {
    if (!l) return;
    int64_t n = l->len;
    l->len = 0;
    for (int64_t i = 0; i < n; ++i) {
        if (!l->data[i]) continue;  // consumed slots are already zeroed
        pa_rc_dec((void*)l->data[i]);
    }
}

static void ready_clear(void) {
    ready_head = 0;
    list_clear_owned(loop_ready);
}

void* pending_take(void* w) {
    if (!loop_pending) return NULL;
    for (int64_t i = 0; i < loop_pending->len; ++i)
        if (loop_pending->data[i] == (int64_t)w) {
            list_take_at(loop_pending, i);
            return w;
        }
    return NULL;
}

void deliver_owned(void* waiter, void* child, int64_t value, PyAdamasException* exc,
                   int64_t value_kind);
void start_awaitable(void* w, void* waiter);
void finish_gather(PyAdamasAwait* g);
void coro_inject(void* c, PyAdamasException* e);
void agen_drive(PyAdamasAwait* d);
void cancel_chain(void* w);
void cancel_suspended(void* c, PyAdamasException* e);
void future_cancel(PyAdamasAwait* f);
void gather_cancel(PyAdamasAwait* g);

/* gather result element ownership: 0 raw, 1 heap ref, 2 unknown. */
static void gather_release_result(int64_t value, int64_t kind) {
    if (!value) return;
    if (kind == 1) pa_rc_dec((void*)(uintptr_t)value);
    else if (kind == 2) pa_rc_dec_unknown(value);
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


typedef struct {
    PyAdamasAwait* timer; /* registered kind-9 timer (may already have fired) */
    int64_t expired;
    double secs;
} PyAdamasTimeout;

void* loop_active_coro; /* active coroutine during coro_step */
static void* await_sync_waiter; /* parent coroutine starting a synchronous awaitable */

static void timeout_detach(PyAdamasTimeout* to) {
    PyAdamasAwait* t = to->timer;
    if (!t) return;
    to->timer = NULL;
    if (loop_timers)
        for (int64_t i = 0; i < loop_timers->len; ++i)
            if (loop_timers->data[i] == (int64_t)t) {
                list_take_at(loop_timers, i);
                pa_rc_dec(t); /* timer table ref */
                break;
            }
    pa_rc_dec(t); /* timeout ref; dtor decs driver_gen */
}

void timeout_destroy(void* p) { timeout_detach((PyAdamasTimeout*)p); }

void* pa_timeout_new(double secs) {
    loop_ensure();
    PyAdamasTimeout* to = (PyAdamasTimeout*)rc_alloc((int64_t)sizeof(PyAdamasTimeout),
                                             timeout_destroy, NULL, PYADAMAS_RC_OBJ_TIMEOUT);
    to->secs = secs;
    return to;
}

void pa_timeout_enter(void* tp) {
    if (!tp) pa_raise_c("TypeError", "__aenter__() expects a Timeout");
    PyAdamasTimeout* to = (PyAdamasTimeout*)tp;
    if (to->timer) pa_raise_c("RuntimeError", "timeout is already active");
    if (!loop_active_coro)
        pa_raise_c("RuntimeError", "timeout() must be used inside a coroutine");
    PyAdamasAwait* t = await_new(9);
    // remaining holds raw borrowed pointers; driver_gen is freed in dtor.
    t->remaining = (int64_t)(uintptr_t)to;
    t->driver_gen = (int64_t)(uintptr_t)loop_active_coro;
    pa_rc_inc(loop_active_coro);
    int64_t ms = 0;
    if (to->secs > 0) {
        double v = to->secs * 1000.0;
        ms = v > 9e15 ? (int64_t)9e15 : (int64_t)(v + 0.5);
    }
    t->deadline_ms = now_ms() + ms;
    pa_rc_inc(t); /* timer table ref */
    pa_list_append(loop_timers, (int64_t)t, 2);
    to->timer = t;
}

int64_t pa_timeout_exit(void* tp) {
    if (!tp) return 0;
    PyAdamasTimeout* to = (PyAdamasTimeout*)tp;
    int64_t expired = to->expired;
    timeout_detach(to);
    return expired;
}

int64_t pa_timeout_expired(void* tp) {
    if (!tp) return 0;
    return ((PyAdamasTimeout*)tp)->expired;
}

/* Timer fired: mark timeout and inject TimeoutError; consumes both refs held by timer table. */
static void timeout_fire(PyAdamasAwait* t) {
    PyAdamasTimeout* to = (PyAdamasTimeout*)(uintptr_t)t->remaining;
    void* target = (void*)(uintptr_t)t->driver_gen;
    if (to) {
        to->expired = 1;
        to->timer = NULL;
    }
    if (target) cancel_suspended(target, exc_new("TimeoutError", ""));
    // driver_gen is released by await_destroy; release only the timer refs here.
    pa_rc_dec(t);
    pa_rc_dec(t);
}


static void timer_remove(PyAdamasAwait* w) {
    for (int64_t i = 0; i < loop_timers->len; ++i)
        if (loop_timers->data[i] == (int64_t)w) {
            list_take_at(loop_timers, i);
            pa_rc_dec(w);
            return;
        }
}

void* pa_asyncio_wait_for(void* aw, double secs) {
    loop_ensure();
    if (!frame_is_coro(aw) && !is_await_obj(aw))
        pa_raise_c("TypeError", "asyncio.wait_for() expects an awaitable");
    PyAdamasAwait* w = await_new(8);
    /* Pin w across children list and create_task allocations. */
    pa_gc_pin(w);
    w->children = pa_list_new(1, 1);
    double v = secs * 1000.0;
    int64_t ms = 0;
    if (secs > 0) ms = v > 9e15 ? (int64_t)9e15 : (int64_t)(v + 0.5);
    w->deadline_ms = now_ms() + ms;
    void* t = pa_asyncio_create_task(aw, 2);  // internal awaitable type is opaque; release as unknown
    pa_list_append(w->children, (int64_t)t, 2);  // takes create_task ref
    pa_gc_unpin(w);
    return w;
}

/* Request child cancellation on timeout; defer TimeoutError delivery until child finishes
   cleanup (finally may await). Consumes timer-table ref. */
static void wait_for_timeout(PyAdamasAwait* w) {
    if (!w->done && !w->cancelled) {
        w->cancelled = 1;
        if (w->children && w->children->len > 0) {
            void* t = (void*)(uintptr_t)w->children->data[0];
            pa_rc_inc(t);
            cancel_chain(t);
            pa_rc_dec(t);
        }
        /* Keep w alive via loop_pending and child waiter until completion. If cancel_chain completes
           synchronously (w->done set), do not touch w after returning. */
    }
    pa_rc_dec(w);
}

/* Race itself cancelled: cancel child, detach timer, deliver CancelledError. */
void wait_for_cancel(PyAdamasAwait* w) {
    if (w->done) return;
    w->done = 1;
    if (w->children && w->children->len > 0) {
        void* t = (void*)(uintptr_t)w->children->data[0];
        pa_rc_inc(t);
        cancel_chain(t);
        pa_rc_dec(t);
    }
    if (w->children) {
        pa_rc_dec(w->children);
        w->children = NULL;
    }
    timer_remove(w);
    void* owned = pending_take(w);
    void* a = (void*)w->waiter;
    w->waiter = 0;
    if (a) deliver_owned(a, w, 0, exc_new("CancelledError", ""), 1);
    if (owned) pa_rc_dec(owned);
}

void start_awaitable(void* obj, void* waiter) {
    PyAdamasAwait* w = (PyAdamasAwait*)obj;
    if (w->kind == 6) {
        if (w->done) {
            pa_rc_inc(waiter);
            pa_rc_inc_unknown(w->result);
            PyAdamasException* e = exc_clone((PyAdamasException*)w->exc);
            deliver_owned(waiter, w, w->result, e, w->result_kind);
            pa_rc_dec(w);
            return;
        }
        if (w->waiter) {
            pa_rc_dec(w);
            coro_inject(waiter, exc_new("RuntimeError", "fd wait is already awaited"));
            return;
        }
        w->waiter = (int64_t)waiter;
        pa_rc_inc(waiter);
        pa_list_append(loop_fds, (int64_t)w, 2);  // takes caller ref
        return;
    }
    if (w->kind == 5) {
        if (w->done) {
            pa_rc_inc(waiter);
            if (w->result_kind) pa_rc_inc_unknown(w->result);
            PyAdamasException* e = exc_clone((PyAdamasException*)w->exc);
            deliver_owned(waiter, w, w->result, e, w->result_kind);
            pa_rc_dec(w);
            return;
        }
        pa_rc_inc(waiter);
        pa_list_append(w->waiters, (int64_t)waiter, 2);
        if (!w->pending) {
            w->pending = 1;
            pa_list_append(loop_pending, (int64_t)w, 2);  // takes caller ref
        } else {
            pa_rc_dec(w);
        }
        return;
    }
    if (w->kind == 4) {
        if (w->done || w->waiter) {
            /* One-shot driver; waiter may be a coroutine frame, Task, or another driver. */
            const char* msg = w->done ? "cannot reuse already awaited async generator operation"
                                      : "awaitable is already awaited";
            pa_rc_inc(waiter);
            deliver_owned(waiter, w, 0, exc_new("RuntimeError", msg), 0);
            pa_rc_dec(w);
            return;
        }
        w->waiter = (int64_t)waiter;
        pa_rc_inc(waiter);
        pa_list_append(loop_pending, (int64_t)w, 2);  // takes caller ref
        // Enqueue driver on ready queue instead of resuming recursively on caller stack.
        pa_rc_inc(w);
        ready_push(w);
        return;
    }
    if (w->kind == 3) {
        if (w->done) {
            pa_rc_inc(waiter);
            pa_rc_inc_unknown(w->result);
            PyAdamasException* e = exc_clone((PyAdamasException*)w->exc);
            deliver_owned(waiter, w, w->result, e, w->result_kind);
            pa_rc_dec(w);  // caller ref
            return;
        }
        // Multiple coroutines may await one Task; deliver to all waiters on completion.
        if (!w->waiters) w->waiters = pa_list_new(4, 1);
        pa_rc_inc(waiter);
        pa_list_append(w->waiters, (int64_t)waiter, 2);
        // loop_pending keeps task alive until done; drop local ref.
        pa_rc_dec(w);
        return;
    }
    if (w->kind == 8) {
        if (w->done) {
            pa_rc_inc(waiter);
            int64_t v = w->result;
            w->result = 0;
            PyAdamasException* e = (PyAdamasException*)w->exc;
            w->exc = 0;
            deliver_owned(waiter, w, v, e, w->result_kind);
            pa_rc_dec(w);
            return;
        }
        if (w->waiter) {
            pa_rc_dec(w);
            coro_inject(waiter, exc_new("RuntimeError", "awaitable is already awaited"));
            return;
        }
        w->waiter = (int64_t)waiter;
        pa_rc_inc(waiter);
        pa_list_append(loop_pending, (int64_t)w, 2);  // takes caller ref
        w->pending = 1;
        pa_rc_inc(w);
        pa_list_append(loop_timers, (int64_t)w, 2);  // timer table ref
        if (w->children && w->children->len > 0) {
            void* t = (void*)(uintptr_t)w->children->data[0];
            pa_rc_inc(t);
            start_awaitable(t, w);  // deliver completion to race
        }
        return;
    }
    if (w->done) {
        pa_rc_inc(waiter);
        int64_t v = w->result;
        w->result = 0;
        PyAdamasException* e = (PyAdamasException*)w->exc;
        w->exc = 0;
        deliver_owned(waiter, w, v, e, w->result_kind);
        pa_rc_dec(w);  // caller ref
        return;
    }
    if (w->kind == 1) {
        if (w->deadline_ms <= now_ms()) {
            w->done = 1;
            pa_rc_inc(waiter);
            deliver_owned(waiter, w, 0, NULL, 1);
            pa_rc_dec(w);
        } else {
            w->waiter = (int64_t)waiter;
            pa_rc_inc(waiter);
            pa_list_append(loop_timers, (int64_t)w, 2);  // takes caller ref
        }
        return;
    }
    start_gather(w, waiter);
}

/* Deliver result/exception to waiter (consumes waiter ref).
   value_kind==0 marks raw non-ref values (skip all inc/dec). */
void deliver_owned(void* waiter, void* child, int64_t value, PyAdamasException* exc,
                   int64_t value_kind) {
    if (frame_is_coro(waiter)) {
        int64_t* p = (int64_t*)waiter;
        if (p[1] == 1 || p[1] == 2) {
            // Drop late result if coroutine already finished (e.g. cancelled).
            if (exc) exc_free(exc);
            else if (value_kind) pa_rc_dec_unknown(value);
            pa_rc_dec(waiter);
            return;
        }
        /* Resume parent at queue front when direct await or pre-completed Task/Future finishes
           without yielding (matches CPython); sleep(0) and pending Task/Future completions go to back. */
        int child_kind = is_await_obj(child) ? (int)((PyAdamasAwait*)child)->kind : 0;
        int direct = p[9] == (int64_t)child &&
            (frame_is_coro(child) ||
             ((child_kind == 3 || child_kind == 5) && waiter == await_sync_waiter));
        p[9] = 0;
        if (exc) p[8] = (int64_t)exc;
        else p[2] = value;
        p[1] = 4;
        if (direct) ready_push_front(waiter);
        else ready_push(waiter);
        return;
    }
    if (!is_await_obj(waiter)) {
        if (exc) exc_free(exc);
        else if (value_kind) pa_rc_dec_unknown(value);
        pa_rc_dec(waiter);
        return;
    }
    PyAdamasAwait* g = (PyAdamasAwait*)waiter;
    if (g->kind == 4) {
        // Async generator awaiting inner object: re-enqueue driver to avoid recursive resume.
        if (!g->done && g->driver_gen) {
            void* gen = (void*)g->driver_gen;
            int64_t* p = (int64_t*)gen;
            p[9] = 0;
            if (exc) p[8] = (int64_t)exc;
            else p[2] = value;
            // Result already stored in frame slot; next agen_drive must not overwrite with driver_sent.
            g->driver_await_result = 1;
            // Ready but exclusively owned by driver until agen_drive consumes it.
            ready_push(waiter);  // transfer child waiter ref to ready queue
        } else {
            if (value_kind) pa_rc_dec_unknown(value);
            if (exc) exc_free(exc);
            pa_rc_dec(waiter);
        }
        return;
    }
    if (g->kind == 3) {
        // Task: store result for future awaits and deliver independent refs to all waiters.
        if (!g->done) {
            g->done = 1;
            void* owned = pending_take(g);
            if (g->task_coro) {
                pa_rc_dec((void*)g->task_coro);
                g->task_coro = 0;
            }
            g->result = value;
            g->exc = (int64_t)exc;
            if (g->waiters && g->waiters->len > 0) {
                int64_t n = g->waiters->len;
                g->waiters->len = 0;
                for (int64_t i = 0; i < n; ++i) {
                    int64_t copy = value;
                    if (copy && g->result_kind) pa_rc_inc_unknown(copy);
                    deliver_owned((void*)g->waiters->data[i], g, copy,
                                  exc_clone(exc), g->result_kind);
                }
            }
            if (owned) pa_rc_dec(owned);
        } else {
            if (value_kind) pa_rc_dec_unknown(value);
            if (exc) exc_free(exc);
        }
        pa_rc_dec(waiter);
        return;
    }
    if (g->kind == 8) {
        if (g->done) {
            if (exc) exc_free(exc);
            else if (value_kind) pa_rc_dec_unknown(value);
            pa_rc_dec(waiter);
            return;
        }
        g->done = 1;
        timer_remove(g);
        void* owned = pending_take(g);
        if (g->children) {
            pa_rc_dec(g->children);
            g->children = NULL;
        }
        /* Timeout fired while waiting on child cleanup: cancelled -> TimeoutError,
           suppressed return -> value, other exception -> propagate. */
        if (g->cancelled && exc && strcmp(exc->type, "CancelledError") == 0) {
            exc_free(exc);
            exc = exc_new("TimeoutError", "operation timed out");
        }
        void* a = (void*)g->waiter;
        g->waiter = 0;
        if (a) deliver_owned(a, g, value, exc, value_kind);
        else {
            g->result = value;
            g->exc = (int64_t)exc;
        }
        if (owned) pa_rc_dec(owned);
        pa_rc_dec(waiter);
        return;
    }
    if (g->kind != 2) {
        if (exc) exc_free(exc);
        else if (value_kind) pa_rc_dec_unknown(value);
        pa_rc_dec(waiter);
        return;
    }
    if (g->done) {
        // Drop late child result if gather already completed/cancelled.
        if (exc) exc_free(exc);
        else gather_release_result(value, g->results ? g->results->elem_kind : 2);
        pa_rc_dec(waiter);
        return;
    }
    int64_t idx = -1;
    if (g->children)
        for (int64_t i = 0; i < g->children->len; ++i)
            if (g->children->data[i] == (int64_t)child) {
                idx = i;
                break;
            }
    if (exc) {
        if (!g->exc) g->exc = (int64_t)exc;
        else exc_free(exc);
    } else if (value) {
        if (g->exc || idx < 0 || !g->results) {
            gather_release_result(value, g->results ? g->results->elem_kind : 2);
        } else {
            g->results->data[idx] = value;  // results owns this ref
        }
    }
    if (g->remaining > 0) --g->remaining;
    /* Deliver first error immediately; uncancelled siblings discard late results under g->done. */
    if (!g->starting && !g->done && (g->exc || g->remaining == 0))
        finish_gather(g);
    pa_rc_dec(waiter);  // consume child waiter ref
}

void coro_inject(void* c, PyAdamasException* e) {
    int64_t* p = (int64_t*)c;
    if (p[8]) exc_free(e);
    else p[8] = (int64_t)e;
    p[1] = 4;
    pa_rc_inc(c);
    ready_push(c);
}

void coro_finish(void* c, int64_t value, PyAdamasException* exc) {
    int64_t* p = (int64_t*)c;
    p[1] = 1;
    p[9] = 0;
    void* waiter = (void*)p[7];
    p[7] = 0;
    if (waiter) {
        deliver_owned(waiter, c, value, exc, 1);
    } else if (c == loop_root) {
        loop_root_state = exc ? 2 : 1;
        loop_root_result = value;
        loop_root_exc = exc;
    } else {
        if (exc) exc_free(exc);
        else pa_rc_dec_unknown(value);
    }
}

/* Suspend coroutine on awaitable and register with event loop. */
void await_from_coro(void* c, void* w) {
    if (frame_is_coro(w)) {
        int64_t* p = (int64_t*)w;
        if (p[1] != 0) {
            pa_rc_dec(w);
            coro_inject(c, exc_new("RuntimeError", "coroutine was already awaited"));
            return;
        }
        p[7] = (int64_t)c;
        pa_rc_inc(c);
        p[1] = 4;
        ((int64_t*)c)[9] = (int64_t)w;
        /* A direct await continues the same task until a real suspension.
           Reuse the popped queue cell, without recursing on the C stack. */
        ready_push_front(w);
        return;
    }
    if (is_await_obj(w)) {
        ((int64_t*)c)[9] = (int64_t)w;
        void* prev_sync = await_sync_waiter;
        await_sync_waiter = c;
        start_awaitable(w, c);
        await_sync_waiter = prev_sync;
        return;
    }
    coro_inject(c, exc_new("TypeError", "object is not awaitable"));
}

void coro_step(void* c) {
    int64_t* p = (int64_t*)c;
    p[1] = 0;
    p[5] = 0;
    p[9] = 0;  // running: no pending awaitable
    PyAdamasHandler h;
    h.prev = handler_top;
    h.mark = pa_rc_mark();
    h.frame = pa_frame_top;
    h.suspend_owner = NULL;
    h.heap_alloc = 0;  /* stack record: never return to freelist */
    handler_top = &h;
    void* prev_active = loop_active_coro;
    loop_active_coro = c;
    int64_t exc_depth0 = pa_exc_depth();
    /* Coroutine bodies always use setjmp; clear pa_eh_depth across resume so exc_longjmp
       does not unwind past this handler when called inside a zero-cost try. */
    int saved_eh_depth = pa_eh_depth;
    pa_eh_depth = 0;
    if (PA_SETJMP(h.env) != 0) {
        loop_active_coro = prev_active;
        handler_top = h.prev;
        PyAdamasException* e = pending_exc;
        pending_exc = NULL;
        // PEP 479: escaping StopIteration becomes RuntimeError.
        pa_exc_pep479(e, "coroutine raised StopIteration");
        pa_trace_attach(e, c);
        pa_rc_cleanup(h.mark);
        p[1] = 2;
        p[5] = 0;
        p[2] = 0;
        p[3] = 0;
        p[8] = 0;
        // Exception bypassed normal resume epilogue; release frame heap slots now.
        pa_gen_release_slots(c);
        pa_exc_unwind(exc_depth0);
        pa_eh_depth = saved_eh_depth;
        coro_finish(c, 0, e);  // escaped exception: deliver to waiter or root
        return;
    }
    ((void (*)(void*, int64_t))(uintptr_t)p[4])(c, 0);
    loop_active_coro = prev_active;
    pa_exc_unwind(exc_depth0);
    pa_eh_depth = saved_eh_depth;
    handler_top = h.prev;
    pa_rc_cleanup(h.mark);
    p[5] = 0;
    p[2] = 0;
    int64_t status = p[1];
    if (status != 3) p[1] = 0;
    if (status == 1) {
        int64_t v = p[3];
        p[3] = 0;
        coro_finish(c, v, NULL);
    } else if (status == 2) {
        PyAdamasException* e = (PyAdamasException*)p[8];
        p[8] = 0;
        coro_finish(c, 0, e);
    } else if (status == 3) {
        void* w = (void*)p[3];
        p[3] = 0;
        p[1] = 3;  // suspended on awaitable; used for cancellation propagation
        await_from_coro(c, w);
    } else {
        coro_finish(c, 0, NULL);
    }
}

/* Called by generated throw dispatch to raise injected exception inside resume. */
void pa_coro_rethrow(void* g) {
    int64_t* p = (int64_t*)g;
    PyAdamasException* e = (PyAdamasException*)p[8];
    p[8] = 0;
    if (!e) e = exc_new("RuntimeError", "coroutine resumed with no exception");
    exc_free(pending_exc);
    pending_exc = e;
    pa_exc_chain_injected(e);
    exc_longjmp();
}

/* Process one detached expired timer (consumes table-owned ref). */
static void fire_one_timer(PyAdamasAwait* w) {
    if (w->kind == 8) {
        wait_for_timeout(w);
        return;
    }
    if (w->kind == 9) {
        timeout_fire(w);
        return;
    }
    w->done = 1;
    void* a = (void*)w->waiter;
    w->waiter = 0;
    if (a) deliver_owned(a, w, 0, NULL, 1);
    pa_rc_dec(w);
}

/* Reusable scratch buffer for expired timers on the event-loop thread. */
static int64_t* timer_scratch;
static int64_t timer_scratch_cap;

/* Fire all expired timers in O(N) via stable partition (preserving deadline order),
   zeroing slots before firing so callbacks can cancel later timers safely. */
int fire_due_timers(int64_t now) {
    if (!loop_timers || loop_timers->len == 0) return 0;
    int64_t n = loop_timers->len;
    int64_t due = 0;
    for (int64_t i = 0; i < n; ++i)
        if (((PyAdamasAwait*)loop_timers->data[i])->deadline_ms <= now) ++due;
    if (!due) return 0;
    if (timer_scratch_cap < n) {
        int64_t* p = (int64_t*)realloc(timer_scratch, sizeof(int64_t) * (size_t)n);
        if (p) {
            timer_scratch = p;
            timer_scratch_cap = n;
        }
    }
    if (!timer_scratch || timer_scratch_cap < n) {
        /* OOM fallback: pop one by one (correct, O(N^2)). */
        int fired = 0;
        int64_t i = 0;
        while (i < loop_timers->len) {
            PyAdamasAwait* w = (PyAdamasAwait*)loop_timers->data[i];
            if (w->deadline_ms <= now) {
                list_take_at(loop_timers, i);
                fire_one_timer(w);
                fired = 1;
            } else {
                ++i;
            }
        }
        return fired;
    }
    int64_t* tmp = timer_scratch;
    for (int64_t i = 0; i < n; ++i) tmp[i] = loop_timers->data[i];
    int64_t wr = 0;
    for (int64_t i = 0; i < n; ++i)
        if (((PyAdamasAwait*)tmp[i])->deadline_ms <= now)
            loop_timers->data[wr++] = tmp[i];
    for (int64_t i = 0; i < n; ++i)
        if (((PyAdamasAwait*)tmp[i])->deadline_ms > now)
            loop_timers->data[wr++] = tmp[i];
    int fired = 0;
    int64_t i = 0;
    while (i < loop_timers->len) {
        PyAdamasAwait* w = (PyAdamasAwait*)loop_timers->data[i];
        if (!w || w->deadline_ms > now) break;  /* end of expired partition */
        loop_timers->data[i] = 0;  /* transfer table ref; prevents duplicate cancel lookup */
        ++i;
        fire_one_timer(w);
        fired = 1;
    }
    if (i > 0) {
        int64_t rest = loop_timers->len - i;
        memmove(&loop_timers->data[0], &loop_timers->data[i],
                sizeof(int64_t) * (size_t)rest);
        loop_timers->len = rest;
    }
    return fired;
}

int64_t earliest_deadline(void) {
    int64_t best = 0;
    for (int64_t i = 0; i < loop_timers->len; ++i) {
        PyAdamasAwait* w = (PyAdamasAwait*)loop_timers->data[i];
        if (i == 0 || w->deadline_ms < best) best = w->deadline_ms;
    }
    return best;
}

void* pa_asyncio_sleep(double secs) {
    loop_ensure();
    PyAdamasAwait* w = await_new(1);
    int64_t ms = 0;
    if (secs > 0) {
        double v = secs * 1000.0;
        ms = v > 9e15 ? (int64_t)9e15 : (int64_t)(v + 0.5);
    }
    w->deadline_ms = now_ms() + ms;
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

/* Detach coroutine from its currently awaited awaitable (for cancellation). */
void detach_cur(void* c) {
    int64_t* p = (int64_t*)c;
    void* w = (void*)p[9];
    p[9] = 0;
    if (!w) return;
    if (frame_is_coro(w)) {
        int64_t* q = (int64_t*)w;
        if (q[7] == (int64_t)c) {
            q[7] = 0;
            pa_rc_dec(c);
        }
        return;
    }
    if (!is_await_obj(w)) return;
    PyAdamasAwait* aw = (PyAdamasAwait*)w;
    if (aw->waiter == (int64_t)c) {
        aw->waiter = 0;
        pa_rc_dec(c);
    }
    if (aw->kind == 1 && !aw->done) {
        // sleep: remove and release timer-table ref
        for (int64_t i = 0; i < loop_timers->len; ++i)
            if (loop_timers->data[i] == (int64_t)w) {
                list_take_at(loop_timers, i);
                pa_rc_dec(w);
                break;
            }
    } else if (aw->kind == 5) {
        // future: remove and release waiter ref
        if (aw->waiters)
            for (int64_t i = 0; i < aw->waiters->len; ++i)
                if (aw->waiters->data[i] == (int64_t)c) {
                    list_take_at(aw->waiters, i);
                    pa_rc_dec(c);
                    break;
                }
    } else if (aw->kind == 3) {
        // task: remove and release waiter ref
        if (aw->waiters)
            for (int64_t i = 0; i < aw->waiters->len; ++i)
                if (aw->waiters->data[i] == (int64_t)c) {
                    list_take_at(aw->waiters, i);
                    pa_rc_dec(c);
                    break;
                }
    } else if (aw->kind == 6) {
        // fd wait: remove from poll table
        for (int64_t i = 0; i < loop_fds->len; ++i)
            if (loop_fds->data[i] == (int64_t)w) {
                list_take_at(loop_fds, i);
                pa_rc_dec(w);
                break;
            }
    }
    // gather/task/driver: let it finish with waiter cleared to 0
}

/* Keep direct await links intact: inject once at the leaf. Its eventual
   result (including a suppressed cancellation) resumes each parent. */
void cancel_suspended(void* c, PyAdamasException* e) {
    int64_t* p = (int64_t*)c;
    while (p[1] == 3 && frame_is_coro((void*)p[9])) {
        int64_t* child = (int64_t*)p[9];
        if (child[7] != (int64_t)c) break;
        c = child;
        p = child;
    }
    if (p[1] == 4) {
        if (p[8]) exc_free(e);
        else p[8] = (int64_t)e;
        return;
    }
    if (p[1] == 1 || p[1] == 2) {
        exc_free(e);
        return;
    }
    void* w = (void*)p[9];
    if (is_await_obj(w) && ((PyAdamasAwait*)w)->kind == 4 &&
        ((PyAdamasAwait*)w)->waiter == (int64_t)c && exc_is_a(e->type, "CancelledError")) {
        exc_free(e);
        cancel_chain(w);
        return;
    }
    int heap = w && (frame_is_coro(w) || is_await_obj(w));
    int detach_owns = 0;
    if (heap) {
        pa_rc_inc(w);
        if (is_await_obj(w)) {
            int64_t kind = ((PyAdamasAwait*)w)->kind;
            detach_owns = (kind == 1 || kind == 6);  // detach_cur removes and releases it
        }
    }
    /* The timer/future may own the last reference to a delegated frame. */
    pa_gc_pin(c);
    detach_cur(c);
    if (heap) {
        if (!detach_owns) cancel_chain(w);
        pa_rc_dec(w);
    }
    coro_inject(c, e);
    pa_gc_unpin(c);
}

/* Snapshot live tasks before cancelling (cancellation mutates Future waiters); cancel once,
   then drain loop so awaitable finally blocks can run. */
static PyAdamasList* cancel_background_tasks(void) {
    PyAdamasList* tasks = NULL;
    for (int64_t i = 0; i < loop_pending->len; ++i) {
        PyAdamasAwait* t = (PyAdamasAwait*)loop_pending->data[i];
        if (t->kind != 3 || t->done) continue;
        if (!tasks) {
            tasks = pa_list_new(loop_pending->len, 1);
            pa_gc_pin(tasks);
            pa_rc_dec(tasks);  /* snapshot holds only the temp-stack ref */
        }
        pa_rc_inc(t);
        pa_list_append(tasks, (int64_t)t, 1);
    }
    if (tasks) {
        for (int64_t i = 0; i < tasks->len; ++i) {
            PyAdamasAwait* t = (PyAdamasAwait*)tasks->data[i];
            if (!t->cancelled) pa_asyncio_task_cancel(t);
        }
    }
    return tasks;
}

int64_t pa_asyncio_run(void* coro) {
    if (!frame_is_coro(coro))
        pa_raise_c("TypeError", "asyncio.run() expects a coroutine");
    /* Atomically claim the process-global event loop via test-and-set so concurrent
       asyncio.run calls deterministically fail with "already running" instead of racing. */
    if (__atomic_exchange_n(&loop_running, 1, __ATOMIC_SEQ_CST))
        pa_raise_c("RuntimeError",
                    "event loop is already running (asyncio.run cannot be called "
                    "from two threads/vthreads at once; the event loop is "
                    "process-global)");
    int64_t* p = (int64_t*)coro;
    if (p[1] != 0) {
        __atomic_store_n(&loop_running, 0, __ATOMIC_RELEASE);
        pa_raise_c("RuntimeError", "coroutine was already awaited");
    }
    loop_ensure();
    loop_root = coro;
    loop_root_state = 0;
    loop_root_result = 0;
    loop_root_exc = NULL;
    p[1] = 4;
    pa_rc_inc(coro);
    ready_push(coro);

    PyAdamasList* closing = NULL;
    int64_t next_task = 0;
    void* result_pin = NULL;
    for (;;) {
        if (loop_root_state != 0) {
            if (!closing) {
                if (!loop_pending->len) break;
                if (pa_unknown_is_heap(loop_root_result)) {
                    result_pin = (void*)(uintptr_t)loop_root_result;
                    if (pa_nanbox_is_ptr(loop_root_result))
                        result_pin = (void*)(uintptr_t)pa_nanbox_untag_ptr(loop_root_result);
                    pa_gc_pin(result_pin);
                }
                closing = cancel_background_tasks();
                if (!closing) break;
            }
            while (next_task < closing->len &&
                   ((PyAdamasAwait*)closing->data[next_task])->done) ++next_task;
            if (next_task == closing->len) break;
        }
        void* c = ready_pop();
        if (c) {
            /* Pin popped runnable across user code execution. */
            pa_gc_pin(c);
            // Ready queue holds both coroutine frames and async generator drivers.
            if (is_await_obj(c) && ((PyAdamasAwait*)c)->kind == 4)
                agen_drive((PyAdamasAwait*)c);
            else
                coro_step(c);
            pa_gc_unpin(c);
            pa_rc_dec(c);
            continue;
        }
        int64_t timeout = -1;
        if (loop_timers->len) {
            int64_t now = now_ms();
            if (fire_due_timers(now)) continue;
            int64_t best = earliest_deadline();
            timeout = best > now ? best - now : 0;
        }
        if (loop_fds->len) {
            // Wait in poll up to the nearest timer deadline when fds are pending.
            poll_fds(timeout > 0x7fffffff ? 0x7fffffff : (int)timeout);
            continue;
        }
        if (timeout >= 0) {
            struct timespec ts;
            ts.tv_sec = (time_t)(timeout / 1000);
            ts.tv_nsec = (long)((timeout % 1000) * 1000000);
            nanosleep(&ts, NULL);
            continue;
        }
        if (closing) break;  /* no pending events; preserve root result/exception */
        loop_root_state = 2;
        loop_root_exc = exc_new("RuntimeError", "event loop stalled: root coroutine is pending");
    }
    if (closing) pa_gc_unpin(closing);

    int64_t result = loop_root_result;
    PyAdamasException* err = loop_root_exc;
    loop_root_result = 0;
    loop_root_exc = NULL;
    loop_root = NULL;
    int failed = (loop_root_state == 2);
    loop_root_state = 0;
    /* Clear ready queue head and slots before allowing a subsequent asyncio.run. */
    ready_clear();
    list_clear_owned(loop_timers);
    list_clear_owned(loop_pending);
    list_clear_owned(loop_fds);
    pa_gc_unpin(result_pin);
    __atomic_store_n(&loop_running, 0, __ATOMIC_RELEASE);
    if (failed) {
        if (!err) err = exc_new("RuntimeError", "event loop failed");
        exc_free(pending_exc);
        pending_exc = err;
        exc_longjmp();
    }
    return result;
}

/* Shortest round-trip decimal repr (CPython rules: append .0 for integers; scientific only
   when decimal exponent <= -4 or > 16, rather than %g precision threshold). */
void format_double(char* buf, size_t n, double v) {
    if (isnan(v)) {
        snprintf(buf, n, "nan");
        return;
    }
    if (isinf(v)) {
        snprintf(buf, n, v > 0 ? "inf" : "-inf");
        return;
    }

    /* Search upward from shortest precision to find the first exact strtod round-trip. */
    char sci[64];
    int prec = 0;
    for (prec = 1; prec <= 17; ++prec) {
        snprintf(sci, sizeof sci, "%.*e", prec - 1, v);
        if (strtod(sci, NULL) == v) break;
    }

    const char* s = sci;
    int neg = 0;
    if (*s == '-') {
        neg = 1;
        ++s;
    }
    char digits[32];
    int nd = 0;
    while (*s && *s != 'e') {
        if (*s >= '0' && *s <= '9') digits[nd++] = *s;
        ++s;
    }
    int e10 = (*s == 'e') ? atoi(s + 1) : 0;
    while (nd > 1 && digits[nd - 1] == '0') --nd; /* keep single "0" for 0.0 */

    int decpt = e10 + 1; /* value = 0.<digits> * 10^decpt */
    char out[64];
    int k = 0;
    if (neg) out[k++] = '-';
    if (decpt <= -4 || decpt > 16) {
        out[k++] = digits[0];
        if (nd > 1) {
            out[k++] = '.';
            for (int i = 1; i < nd; ++i) out[k++] = digits[i];
        }
        int ex = decpt - 1 < 0 ? 1 - decpt : decpt - 1;
        out[k++] = 'e';
        out[k++] = decpt - 1 < 0 ? '-' : '+';
        if (ex < 10) out[k++] = '0';
        k += snprintf(out + k, sizeof out - (size_t)k, "%d", ex);
    } else if (decpt <= 0) {
        out[k++] = '0';
        out[k++] = '.';
        for (int i = 0; i < -decpt; ++i) out[k++] = '0';
        for (int i = 0; i < nd; ++i) out[k++] = digits[i];
    } else if (decpt >= nd) {
        for (int i = 0; i < nd; ++i) out[k++] = digits[i];
        for (int i = nd; i < decpt; ++i) out[k++] = '0';
        out[k++] = '.';
        out[k++] = '0';
    } else {
        for (int i = 0; i < decpt; ++i) out[k++] = digits[i];
        out[k++] = '.';
        for (int i = decpt; i < nd; ++i) out[k++] = digits[i];
    }
    out[k] = '\0';
    snprintf(buf, n, "%s", out);
}
