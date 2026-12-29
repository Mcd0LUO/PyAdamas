/* Event-loop run and coroutine rethrow wrappers closing runtime/rt_async.c (2/2 exports). */
#include "rt_internal.h"
#include <time.h>

extern int64_t kernel_rt_async_loop_timeout(int64_t best, int64_t now);
extern int64_t kernel_rt_async_run_state_ok(int64_t status);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

/* Snapshot live tasks before cancelling (cancellation mutates Future waiters); cancel once,
   then drain loop so awaitable finally blocks can run. */
static PyAdamasList* pilot_cancel_background_tasks(void) {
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

/* Drain the ready queue through the base helper so its head index resets consistently. */
static void pilot_ready_clear(void) {
    void* c;
    while ((c = ready_pop()) != NULL) pa_rc_dec(c);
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
MARK(pa_coro_rethrow);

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
    if (!kernel_rt_async_run_state_ok(p[1])) {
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
                closing = pilot_cancel_background_tasks();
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
            timeout = kernel_rt_async_loop_timeout(best, now);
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
    pilot_ready_clear();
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
MARK(pa_asyncio_run);
