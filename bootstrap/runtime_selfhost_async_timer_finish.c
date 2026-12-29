/* Sleep, wait_for and Timeout wrappers closing runtime/rt_async_timer.c (6/6 exports). */
#include "rt_internal.h"

extern int64_t kernel_rt_timer_secs_positive(double secs);
extern int64_t kernel_rt_timer_ms_overflow(double v);
extern int64_t kernel_rt_timeout_enter_action(int64_t has_timer, int64_t has_coro);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

typedef struct {
    PyAdamasAwait* timer; /* registered kind-9 timer (may already have fired) */
    int64_t expired;
    double secs;
} PyAdamasTimeout;

static void pilot_timeout_detach(PyAdamasTimeout* to) {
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

static int64_t pilot_timer_ms(double secs) {
    int64_t ms = 0;
    if (kernel_rt_timer_secs_positive(secs)) {
        double v = secs * 1000.0;
        if (kernel_rt_timer_ms_overflow(v)) ms = 9000000000000000LL;
        else ms = (int64_t)(v + 0.5);
    }
    return ms;
}

void* pa_timeout_new(double secs) {
    loop_ensure();
    PyAdamasTimeout* to = (PyAdamasTimeout*)rc_alloc((int64_t)sizeof(PyAdamasTimeout),
                                             timeout_destroy, NULL, PYADAMAS_RC_OBJ_TIMEOUT);
    to->secs = secs;
    return to;
}
MARK(pa_timeout_new);

void pa_timeout_enter(void* tp) {
    if (!tp) pa_raise_c("TypeError", "__aenter__() expects a Timeout");
    PyAdamasTimeout* to = (PyAdamasTimeout*)tp;
    int64_t action = kernel_rt_timeout_enter_action(to->timer != NULL,
                                                    loop_active_coro != NULL);
    if (action == 1) pa_raise_c("RuntimeError", "timeout is already active");
    if (action == 2)
        pa_raise_c("RuntimeError", "timeout() must be used inside a coroutine");
    PyAdamasAwait* t = await_new(9);
    // remaining holds raw borrowed pointers; driver_gen is freed in dtor.
    t->remaining = (int64_t)(uintptr_t)to;
    t->driver_gen = (int64_t)(uintptr_t)loop_active_coro;
    pa_rc_inc(loop_active_coro);
    t->deadline_ms = now_ms() + pilot_timer_ms(to->secs);
    pa_rc_inc(t); /* timer table ref */
    pa_list_append(loop_timers, (int64_t)t, 2);
    to->timer = t;
}
MARK(pa_timeout_enter);

int64_t pa_timeout_exit(void* tp) {
    if (!tp) return 0;
    PyAdamasTimeout* to = (PyAdamasTimeout*)tp;
    int64_t expired = to->expired;
    pilot_timeout_detach(to);
    return expired;
}
MARK(pa_timeout_exit);

int64_t pa_timeout_expired(void* tp) {
    if (!tp) return 0;
    return ((PyAdamasTimeout*)tp)->expired;
}
MARK(pa_timeout_expired);

void* pa_asyncio_wait_for(void* aw, double secs) {
    loop_ensure();
    if (!frame_is_coro(aw) && !is_await_obj(aw))
        pa_raise_c("TypeError", "asyncio.wait_for() expects an awaitable");
    PyAdamasAwait* w = await_new(8);
    /* Pin w across children list and create_task allocations. */
    pa_gc_pin(w);
    w->children = pa_list_new(1, 1);
    w->deadline_ms = now_ms() + pilot_timer_ms(secs);
    void* t = pa_asyncio_create_task(aw, 2);  // internal awaitable type is opaque; release as unknown
    pa_list_append(w->children, (int64_t)t, 2);  // takes create_task ref
    pa_gc_unpin(w);
    return w;
}
MARK(pa_asyncio_wait_for);

void* pa_asyncio_sleep(double secs) {
    loop_ensure();
    PyAdamasAwait* w = await_new(1);
    w->deadline_ms = now_ms() + pilot_timer_ms(secs);
    return w;
}
MARK(pa_asyncio_sleep);
