#include "rt_internal.h"

int64_t now_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0;
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

typedef struct {
    PyAdamasAwait* timer; /* registered kind-9 timer (may already have fired) */
    int64_t expired;
    double secs;
} PyAdamasTimeout;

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
