/* Task, future, lock, event, queue, semaphore and taskgroup wrappers closing
   runtime/rt_task.c (43/43 exports). Queue/semaphore/task state decisions run as kernels. */
#include "rt_internal.h"

extern int64_t kernel_rt_task_result_kind(int64_t kind);
extern int64_t kernel_rt_task_defer_kind(int64_t sub_kind);
extern int64_t kernel_rt_task_kind_matches(int64_t is_await, int64_t kind, int64_t want);
extern int64_t kernel_rt_queue_full_check(int64_t maxsize, int64_t length);
extern int64_t kernel_rt_queue_empty_check(int64_t length);
extern int64_t kernel_rt_sem_has_permit(int64_t value);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

void cancel_chain(void* w);
#define pilot_cancel_chain cancel_chain

/* Closure ABI trampoline: passes closure pointer in %r10 with platform-specific arg registers. */
/* Platform C callers pass (fn, arg) in (rdi, rsi) on SysV and (rcx, rdx) on Win64;
   generated body expects arg in the first ABI register (SysV rdi, Win64 rcx). */
#if defined(_WIN32)
__asm__(
    ".text\n"
    ".globl pa_call1\n"
    ".globl pilot_pa_call1\n"
    PA_TYPE_FUNC(pa_call1)
    PA_TYPE_FUNC(pilot_pa_call1)
    "pa_call1:\n"
    "pilot_pa_call1:\n"
    "\tmovq %rcx, %r10\n"
    "\tmovq (%rcx), %r11\n"
    "\tmovq %rdx, %rcx\n"
    "\tjmp *%r11\n"
    PA_SIZE_FUNC(pa_call1));
#else
__asm__(
    ".text\n"
    ".globl pa_call1\n"
    ".globl pilot_pa_call1\n"
    PA_TYPE_FUNC(pa_call1)
    PA_TYPE_FUNC(pilot_pa_call1)
    "pa_call1:\n"
    "pilot_pa_call1:\n"
    "\tmovq %rdi, %r10\n"
    "\tmovq (%rdi), %r11\n"
    "\tmovq %rsi, %rdi\n"
    "\txorl %eax, %eax\n"
    "\tjmp *%r11\n"
    PA_SIZE_FUNC(pa_call1));
#endif

/* Invoke done callbacks synchronously with future as argument; exceptions propagate. */
static void future_run_callbacks(PyAdamasAwait* f) {
    PyAdamasList* cbs = f->callbacks;
    if (!cbs || cbs->len == 0) return;
    // Clear callback list before invoking so callbacks registered during completion fire immediately.
    int64_t n = cbs->len;
    cbs->len = 0;
    for (int64_t i = 0; i < n; ++i) {
        int64_t cb = cbs->data[i];
        pa_call1((void*)(uintptr_t)cb, (int64_t)f);
        pa_rc_dec_unknown(cb);
    }
}

void* pa_asyncio_create_task(void* coro, int64_t result_kind) {
    result_kind = kernel_rt_task_result_kind(result_kind);
    if (!frame_is_coro(coro)) {
        // Also wrap Future/sleep/fd/gather awaitables directly inside a Task.
        if (!is_await_obj(coro))
            pa_raise_c("TypeError", "asyncio.create_task() expects an awaitable");
        loop_ensure();
        PyAdamasAwait* t = await_new(3);
        t->result_kind = result_kind;
        t->driver_gen = (int64_t)coro;
        pa_rc_inc(coro);
        pa_rc_inc(coro);  // start_awaitable takes ownership
        /* Pin t across start_awaitable allocations. */
        pa_gc_pin(t);
        // Track driver tasks in loop_pending so asyncio.run cancels/cleans them on exit.
        if (((PyAdamasAwait*)coro)->kind == 4) {
            pa_rc_inc(t);
            pa_list_append(loop_pending, (int64_t)t, 2);
        }
        start_awaitable(coro, t);
        pa_gc_unpin(t);
        return t;
    }
    loop_ensure();
    int64_t* p = (int64_t*)coro;
    if (p[1] != 0)
        pa_raise_c("RuntimeError", "coroutine was already awaited");
    PyAdamasAwait* t = await_new(3);
    t->result_kind = result_kind;
    t->task_coro = (int64_t)coro;
    pa_rc_inc(coro);
    pa_list_append(loop_pending, (int64_t)t, 2);  // retains task ref
    p[7] = (int64_t)t;
    pa_rc_inc(t);
    p[1] = 4;
    pa_rc_inc(coro);
    ready_push(coro);
    // pending owns one ref; caller receives a separate ref.
    pa_rc_inc(t);
    return t;
}

int64_t pa_asyncio_task_done(void* t) {
    int ok = is_await_obj(t);
    int kind = ok ? (int)((PyAdamasAwait*)t)->kind : 0;
    return kernel_rt_task_kind_matches(ok, kind, 3) && ((PyAdamasAwait*)t)->done;
}

int64_t pa_asyncio_task_cancel(void* t) {
    if (!is_await_obj(t) || ((PyAdamasAwait*)t)->kind != 3)
        pa_raise_c("TypeError", "cancel() expects a task");
    PyAdamasAwait* w = (PyAdamasAwait*)t;
    if (w->done) return 0;
    if (!w->task_coro && w->driver_gen) {
        // Propagate cancellation down awaited child chain.
        void* sub = (void*)w->driver_gen;
        pa_rc_inc(sub);
        int64_t sub_kind = is_await_obj(sub) ? ((PyAdamasAwait*)sub)->kind : 0;
        /* Leave task pending when child will deliver completion back (wait_for/agen cleanup ordering). */
        int defer = (int)kernel_rt_task_defer_kind(sub_kind);
        if (defer) {
            w->cancelled = 1;
            pilot_cancel_chain(sub);
            pa_rc_dec(sub);
            return 1;
        }
        // Complete driver task and propagate cancellation downstream.
        w->done = 1;
        w->cancelled = 1;
        PyAdamasException* e = exc_new("CancelledError", "");
        if (w->waiters && w->waiters->len > 0) {
            int64_t n = w->waiters->len;
            w->waiters->len = 0;
            for (int64_t i = 0; i < n; ++i)
                deliver_owned((void*)w->waiters->data[i], w, 0, exc_clone(e), 1);
        }
        w->exc = (int64_t)e;
        pilot_cancel_chain(sub);
        pa_rc_dec(sub);
        return 1;
    }
    void* c = (void*)w->task_coro;
    if (!c) return 0;
    w->cancelled = 1;
    int64_t* p = (int64_t*)c;
    PyAdamasException* e = exc_new("CancelledError", "");
    if (p[1] == 4) {
        // Already queued for resume: inject exception without enqueueing twice.
        if (p[8]) exc_free(e);
        else p[8] = (int64_t)e;
        return 1;
    }
    if (p[1] == 3) {
        cancel_suspended(c, e);
        return 1;
    }
    if (p[1] == 0) {
        coro_inject(c, e);
        return 1;
    }
    exc_free(e);
    return 0;
}

static void pilot_gather_cancel(PyAdamasAwait* g) {
    if (g->done) return;
    if (g->children)
        for (int64_t i = 0; i < g->children->len; ++i)
            pilot_cancel_chain((void*)g->children->data[i]);
    g->done = 1;
    void* owned = pending_take(g);
    void* a = (void*)g->waiter;
    g->waiter = 0;
    PyAdamasException* e = exc_new("CancelledError", "");
    if (a) deliver_owned(a, g, 0, e, 1);
    else g->exc = (int64_t)e;
    if (owned) pa_rc_dec(owned);
}

static void pilot_future_cancel(PyAdamasAwait* f) {
    if (f->done) return;
    f->done = 1;
    f->cancelled = 1;
    PyAdamasException* stored = exc_new("CancelledError", "");
    if (f->waiters) {
        int64_t n = f->waiters->len;
        f->waiters->len = 0;
        for (int64_t i = 0; i < n; ++i)
            deliver_owned((void*)f->waiters->data[i], f, 0, exc_clone(stored), 1);
    }
    f->exc = (int64_t)stored;
    void* owned = pending_take(f);
    if (owned) pa_rc_dec(owned);
    future_run_callbacks(f);
}

/* Detach/complete leaf awaitables (sleep/fd) with no inner chain. */
static void pilot_simple_wait_cancel(PyAdamasAwait* w) {
    if (w->done) return;
    w->done = 1;
    PyAdamasList* lst = w->kind == 1 ? loop_timers : (w->kind == 6 ? loop_fds : NULL);
    int64_t list_owned = 0;
    if (lst)
        for (int64_t i = 0; i < lst->len; ++i)
            if (lst->data[i] == (int64_t)w) {
                list_owned = list_take_at(lst, i);
                break;
            }
    void* a = (void*)w->waiter;
    w->waiter = 0;
    PyAdamasException* e = exc_new("CancelledError", "");
    if (a) deliver_owned(a, w, 0, e, 1);
    else w->exc = (int64_t)e;
    if (list_owned) pa_rc_dec((void*)list_owned);
}

/* Propagate cancellation down the await chain (caller keeps w alive). */
void cancel_chain(void* w) {
    if (!w) return;
    if (frame_is_coro(w)) {
        cancel_suspended(w, exc_new("CancelledError", ""));
        return;
    }
    if (!is_await_obj(w)) return;
    PyAdamasAwait* aw = (PyAdamasAwait*)w;
    switch (aw->kind) {
        case 1:
        case 6: pilot_simple_wait_cancel(aw); break;
        case 2: pilot_gather_cancel(aw); break;
        case 3: pa_asyncio_task_cancel(w); break;
        case 4: {
            if (aw->done || !aw->driver_gen) break;
            int64_t* p = (int64_t*)aw->driver_gen;
            /* Cancel only the internal await owned by this driver; child resumes the driver. */
            if (aw->pending && p[9]) {
                void* child = (void*)p[9];
                PA_PIN_SCOPE(child);
                pilot_cancel_chain(child);
            } else {
                aw->cancelled = 1;
            }
            break;
        }
        case 5: pilot_future_cancel(aw); break;
        case 8: wait_for_cancel(aw); break;
        default: break;
    }
}

static void pilot_future_settle(PyAdamasAwait* f, int64_t value, PyAdamasException* exc) {
    if (f->done) {
        if (exc) exc_free(exc);
        else if (f->result_kind) pa_rc_dec_unknown(value);
        return;
    }
    f->done = 1;
    f->result = value;
    f->exc = (int64_t)exc;
    if (f->waiters) {
        int64_t n = f->waiters->len;
        f->waiters->len = 0;
        for (int64_t i = 0; i < n; ++i) {
            int64_t copy = value;
            if (copy && f->result_kind) pa_rc_inc_unknown(copy);
            deliver_owned((void*)f->waiters->data[i], f, copy, exc_clone(exc),
                          f->result_kind);
        }
    }
    void* owned = pending_take(f);
    if (owned) pa_rc_dec(owned);
    future_run_callbacks(f);
}

void* pa_asyncio_future_new(void) {
    loop_ensure();
    PyAdamasAwait* f = await_new(5);
    /* Pin f across both waiter list allocations. */
    pa_gc_pin(f);
    f->waiters = pa_list_new(4, 1);
    f->callbacks = pa_list_new(2, 1);
    pa_gc_unpin(f);
    return f;
}

void pa_future_set_result(void* fp, int64_t value) {
    PyAdamasAwait* f = (PyAdamasAwait*)fp;
    if (!is_await_obj(fp) || f->kind != 5)
        pa_raise_c("TypeError", "set_result() expects a Future");
    if (f->done) pa_raise_c("RuntimeError", "future is already done");
    pilot_future_settle(f, value, NULL);
}

/* set_exception stores a message string under type Exception. */
void pa_future_set_exception(void* fp, PyAdamasStr* msg) {
    PyAdamasAwait* f = (PyAdamasAwait*)fp;
    if (!is_await_obj(fp) || f->kind != 5)
        pa_raise_c("TypeError", "set_exception() expects a Future");
    if (f->done) pa_raise_c("RuntimeError", "future is already done");
    PyAdamasException* e = exc_new("Exception", msg ? msg->data : "");
    pilot_future_settle(f, 0, e);
}

void pa_future_set_exception_value(void* fp, PyAdamasExcValue* exc) {
    PyAdamasAwait* f = (PyAdamasAwait*)fp;
    if (!is_await_obj(fp) || f->kind != 5)
        pa_raise_c("TypeError", "set_exception() expects a Future");
    if (f->done) pa_raise_c("RuntimeError", "future is already done");
    pilot_future_settle(f, 0, pa_exc_from_value(exc));
}

void pa_future_add_callback(void* fp, int64_t cb) {
    PyAdamasAwait* f = (PyAdamasAwait*)fp;
    if (!is_await_obj(fp) || f->kind != 5)
        pa_raise_c("TypeError", "add_done_callback() expects a Future");
    if (f->done) {
        // Caller transferred cb ownership; release after synchronous call.
        pa_call1((void*)(uintptr_t)cb, (int64_t)f);
        pa_rc_dec_unknown(cb);
        return;
    }
    if (!f->callbacks) f->callbacks = pa_list_new(2, 1);
    pa_list_append(f->callbacks, cb, 2);  // takes cb ownership
}

int64_t pa_future_done(void* fp) {
    int ok = is_await_obj(fp);
    int kind = ok ? (int)((PyAdamasAwait*)fp)->kind : 0;
    return kernel_rt_task_kind_matches(ok, kind, 5) && ((PyAdamasAwait*)fp)->done;
}

int64_t pa_future_cancelled(void* fp) {
    if (!is_await_obj(fp) || ((PyAdamasAwait*)fp)->kind != 5) return 0;
    PyAdamasAwait* f = (PyAdamasAwait*)fp;
    return f->done && f->cancelled;
}

int64_t pa_future_cancel(void* fp) {
    if (!is_await_obj(fp) || ((PyAdamasAwait*)fp)->kind != 5)
        pa_raise_c("TypeError", "cancel() expects a Future");
    PyAdamasAwait* f = (PyAdamasAwait*)fp;
    if (f->done) return 0;
    pilot_future_cancel(f);
    return 1;
}

static void pilot_raise_exception_copy(PyAdamasException* e, const char* fallback) {
    PyAdamasException* copy = e ? exc_clone(e) : exc_new("RuntimeError", fallback);
    exc_free(pending_exc);
    pending_exc = copy;
    exc_longjmp();
}

int64_t pa_future_result(void* fp) {
    if (!is_await_obj(fp) || ((PyAdamasAwait*)fp)->kind != 5)
        pa_raise_c("TypeError", "result() expects a Future");
    PyAdamasAwait* f = (PyAdamasAwait*)fp;
    if (!f->done) pa_raise_c("RuntimeError", "future is not done");
    if (f->exc) pilot_raise_exception_copy((PyAdamasException*)f->exc, "future failed");
    int64_t v = f->result;
    if (v && f->result_kind) pa_rc_inc_unknown(v);
    return v;
}

PyAdamasExcValue* pa_future_exception(void* fp) {
    if (!is_await_obj(fp) || ((PyAdamasAwait*)fp)->kind != 5)
        pa_raise_c("TypeError", "exception() expects a Future");
    PyAdamasAwait* f = (PyAdamasAwait*)fp;
    if (!f->done) pa_raise_c("RuntimeError", "future is not done");
    if (!f->exc) return NULL;
    return pa_exc_value_from_exc((PyAdamasException*)f->exc);
}

int64_t pa_asyncio_task_result(void* tp) {
    if (!is_await_obj(tp) || ((PyAdamasAwait*)tp)->kind != 3)
        pa_raise_c("TypeError", "result() expects a Task");
    PyAdamasAwait* t = (PyAdamasAwait*)tp;
    if (!t->done) pa_raise_c("RuntimeError", "task is not done");
    if (t->exc) pilot_raise_exception_copy((PyAdamasException*)t->exc, "task failed");
    int64_t v = t->result;
    if (v) pa_rc_inc_unknown(v);
    return v;
}

PyAdamasExcValue* pa_asyncio_task_exception(void* tp) {
    if (!is_await_obj(tp) || ((PyAdamasAwait*)tp)->kind != 3)
        pa_raise_c("TypeError", "exception() expects a Task");
    PyAdamasAwait* t = (PyAdamasAwait*)tp;
    if (!t->done) pa_raise_c("RuntimeError", "task is not done");
    if (!t->exc) return NULL;
    return pa_exc_value_from_exc((PyAdamasException*)t->exc);
}

int64_t pa_asyncio_task_cancelled(void* tp) {
    if (!is_await_obj(tp) || ((PyAdamasAwait*)tp)->kind != 3) return 0;
    PyAdamasAwait* t = (PyAdamasAwait*)tp;
    if (!t->done || !t->exc) return 0;
    return strcmp(((PyAdamasException*)t->exc)->type, "CancelledError") == 0;
}


typedef struct {
    int64_t set;
    PyAdamasList* waiters; /* Future* */
} PyAdamasEvent;

typedef struct {
    int64_t locked;
    PyAdamasList* waiters; /* Future* */
    int64_t waiters_head;
} PyAdamasLock;

typedef struct {
    PyAdamasList* items;    /* kind 0 raw / kind 2 heap */
    PyAdamasList* getters;  /* Future* */
    PyAdamasList* putters;  /* blocked put Future* */
    PyAdamasList* pvalues;  /* values matching putters (same kind as items) */
    PyAdamasList* joiners;  /* join() Future* */
    int64_t maxsize;
    int64_t unfinished;
    int64_t kind;           /* 0 raw (float bits) / 1 heap ref */
    int64_t items_head;
    int64_t getters_head;
    int64_t putters_head;
    int64_t pvalues_head;
} PyAdamasQueue;

/* O(1) FIFO pop using a head cursor; zeroes the popped slot and compacts lazily. */
static int64_t fifo_pop_front(PyAdamasList* q, int64_t* head) {
    int64_t h = *head;
    int64_t v = q->data[h];
    q->data[h] = 0;
    h += 1;
    if (h >= q->len) {
        q->len = 0;
        *head = 0;
    } else if (h >= 64 && h * 2 >= q->len) {
        int64_t rem = q->len - h;
        memmove(q->data, q->data + h, (size_t)rem * sizeof(int64_t));
        q->len = rem;
        *head = 0;
    } else {
        *head = h;
    }
    return v;
}

void event_destroy(void* p) {
    PyAdamasEvent* e = (PyAdamasEvent*)p;
    if (e->waiters) pa_rc_dec(e->waiters);
}
void lock_destroy(void* p) {
    PyAdamasLock* l = (PyAdamasLock*)p;
    if (l->waiters) pa_rc_dec(l->waiters);
}
void queue_destroy(void* p) {
    PyAdamasQueue* q = (PyAdamasQueue*)p;
    if (q->items) pa_rc_dec(q->items);
    if (q->getters) pa_rc_dec(q->getters);
    if (q->putters) pa_rc_dec(q->putters);
    if (q->pvalues) pa_rc_dec(q->pvalues);
    if (q->joiners) pa_rc_dec(q->joiners);
}
#define pilot_event_destroy event_destroy
#define pilot_lock_destroy lock_destroy
#define pilot_queue_destroy queue_destroy

void* pa_event_new(void) {
    loop_ensure();
    PyAdamasEvent* e = (PyAdamasEvent*)rc_alloc((int64_t)sizeof(PyAdamasEvent), pilot_event_destroy, NULL,
                                        PYADAMAS_RC_OBJ_EVENT);
    pa_gc_pin(e);  /* waiters alloc may trigger GC */
    e->waiters = pa_list_new(4, 1);
    pa_gc_unpin(e);
    return e;
}

void pa_event_set(void* ep) {
    if (!ep) pa_raise_c("TypeError", "set() expects an Event");
    PyAdamasEvent* e = (PyAdamasEvent*)ep;
    e->set = 1;
    int64_t n = e->waiters->len;
    for (int64_t i = 0; i < n; ++i)
        pa_future_set_result((void*)(uintptr_t)e->waiters->data[i], 1);
    pa_list_set_len(e->waiters, 0);
}

int64_t pa_event_is_set(void* ep) {
    if (!ep) return 0;
    return ((PyAdamasEvent*)ep)->set;
}

void* pa_event_wait(void* ep) {
    if (!ep) pa_raise_c("TypeError", "wait() expects an Event");
    PyAdamasEvent* e = (PyAdamasEvent*)ep;
    void* f = pa_asyncio_future_new();
    if (e->set) {
        pa_future_set_result(f, 1);
        return f;
    }
    pa_rc_inc(f);
    pa_list_append(e->waiters, (int64_t)f, 2);
    return f;
}

void* pa_lock_new(void) {
    loop_ensure();
    PyAdamasLock* l = (PyAdamasLock*)rc_alloc((int64_t)sizeof(PyAdamasLock), pilot_lock_destroy, NULL,
                                      PYADAMAS_RC_OBJ_LOCK);
    pa_gc_pin(l);  /* waiters alloc may trigger GC */
    l->waiters = pa_list_new(4, 1);
    pa_gc_unpin(l);
    return l;
}

void* pa_lock_acquire(void* lp) {
    if (!lp) pa_raise_c("TypeError", "acquire() expects a Lock");
    PyAdamasLock* l = (PyAdamasLock*)lp;
    void* f = pa_asyncio_future_new();
    if (!l->locked) {
        l->locked = 1;
        pa_future_set_result(f, 1);
        return f;
    }
    pa_rc_inc(f);
    pa_list_append(l->waiters, (int64_t)f, 2);
    return f;
}

void pa_lock_release(void* lp) {
    if (!lp) pa_raise_c("TypeError", "release() expects a Lock");
    PyAdamasLock* l = (PyAdamasLock*)lp;
    if (!l->locked) pa_raise_c("RuntimeError", "release unlocked lock");
    if (l->waiters->len > l->waiters_head) {
        void* f = (void*)(uintptr_t)fifo_pop_front(l->waiters, &l->waiters_head);
        pa_gc_pin(f);
        pa_future_set_result(f, 1);
        pa_gc_unpin(f);
        pa_rc_dec(f);
        return;  /* transfer lock ownership directly to next waiter */
    }
    l->locked = 0;
}

int64_t pa_lock_locked(void* lp) {
    if (!lp) return 0;
    return ((PyAdamasLock*)lp)->locked;
}

void* pa_queue_new(int64_t maxsize, int64_t kind) {
    loop_ensure();
    PyAdamasQueue* q = (PyAdamasQueue*)rc_alloc((int64_t)sizeof(PyAdamasQueue), pilot_queue_destroy, NULL,
                                        PYADAMAS_RC_OBJ_QUEUE);
    q->kind = kind ? 1 : 0;
    int64_t lk = q->kind ? 2 : 0;
    /* Pin q across the 5 internal list allocations. */
    pa_gc_pin(q);
    q->items = pa_list_new(4, lk);
    q->getters = pa_list_new(4, 1);
    q->putters = pa_list_new(4, 1);
    q->pvalues = pa_list_new(4, lk);
    q->joiners = pa_list_new(4, 1);
    q->maxsize = maxsize > 0 ? maxsize : 0;
    pa_gc_unpin(q);
    return q;
}

static void* queue_ready_future(void) {
    void* f = pa_asyncio_future_new();
    pa_future_set_result(f, 0);
    return f;
}

static void queue_push_item(PyAdamasQueue* q, int64_t v) {
    ++q->unfinished;
    if (q->kind) pa_rc_inc_unknown(v);
    pa_list_append(q->items, v, 2);
}

void* pa_queue_put(void* qp, int64_t v) {
    if (!qp) pa_raise_c("TypeError", "put() expects a Queue");
    PyAdamasQueue* q = (PyAdamasQueue*)qp;
    if (q->getters->len > q->getters_head) {
        void* f = (void*)(uintptr_t)fifo_pop_front(q->getters, &q->getters_head);
        pa_gc_pin(f);
        pa_future_set_result(f, v);
        pa_gc_unpin(f);
        pa_rc_dec(f);
        return queue_ready_future();
    }
    if (kernel_rt_queue_full_check(q->maxsize, q->items->len - q->items_head)) {
        void* f = pa_asyncio_future_new();
        pa_rc_inc(f);
        pa_list_append(q->putters, (int64_t)f, 2);
        if (q->kind) pa_rc_inc_unknown(v);
        pa_list_append(q->pvalues, v, 2);
        return f;
    }
    queue_push_item(q, v);
    return queue_ready_future();
}

void* pa_queue_get(void* qp) {
    if (!qp) pa_raise_c("TypeError", "get() expects a Queue");
    PyAdamasQueue* q = (PyAdamasQueue*)qp;
    if (q->items->len > q->items_head) {
        int64_t v = fifo_pop_front(q->items, &q->items_head);
        // Keep ref on pop; transfer ownership to Future/caller.
        if (q->putters->len > q->putters_head) {
            // Move one blocked put value into the newly freed slot.
            void* pf = (void*)(uintptr_t)fifo_pop_front(q->putters, &q->putters_head);
            int64_t pv = fifo_pop_front(q->pvalues, &q->pvalues_head);
            pa_gc_pin(pf);
            pa_future_set_result(pf, 0);
            pa_gc_unpin(pf);
            pa_rc_dec(pf);
            queue_push_item(q, pv);  // transfer ref from pvalues to items
        }
        void* f = pa_asyncio_future_new();
        ((PyAdamasAwait*)f)->result_kind = q->kind;
        pa_future_set_result(f, v);
        return f;
    }
    void* f = pa_asyncio_future_new();
    ((PyAdamasAwait*)f)->result_kind = q->kind;
    pa_rc_inc(f);
    pa_list_append(q->getters, (int64_t)f, 2);
    return f;
}

int64_t pa_queue_qsize(void* qp) {
    if (!qp) return 0;
    PyAdamasQueue* q = (PyAdamasQueue*)qp;
    return q->items->len - q->items_head;
}

int64_t pa_queue_empty(void* qp) {
    if (!qp) return 1;
    PyAdamasQueue* q = (PyAdamasQueue*)qp;
    return kernel_rt_queue_empty_check(q->items->len - q->items_head);
}

int64_t pa_queue_full(void* qp) {
    if (!qp) return 0;
    PyAdamasQueue* q = (PyAdamasQueue*)qp;
    return kernel_rt_queue_full_check(q->maxsize, q->items->len - q->items_head);
}

void* pa_queue_join(void* qp) {
    if (!qp) pa_raise_c("TypeError", "join() expects a Queue");
    PyAdamasQueue* q = (PyAdamasQueue*)qp;
    if (q->unfinished == 0) return queue_ready_future();
    void* f = pa_asyncio_future_new();
    pa_rc_inc(f);
    pa_list_append(q->joiners, (int64_t)f, 2);
    return f;
}

void pa_queue_task_done(void* qp) {
    if (!qp) pa_raise_c("TypeError", "task_done() expects a Queue");
    PyAdamasQueue* q = (PyAdamasQueue*)qp;
    if (q->unfinished <= 0)
        pa_raise_c("ValueError", "task_done() called too many times");
    --q->unfinished;
    if (q->unfinished == 0 && q->joiners->len > 0) {
        int64_t n = q->joiners->len;
        for (int64_t i = 0; i < n; ++i)
            pa_future_set_result((void*)(uintptr_t)q->joiners->data[i], 0);
        pa_list_set_len(q->joiners, 0);
    }
}

void pa_queue_put_nowait(void* qp, int64_t v) {
    if (!qp) pa_raise_c("TypeError", "put_nowait() expects a Queue");
    PyAdamasQueue* q = (PyAdamasQueue*)qp;
    if (kernel_rt_queue_full_check(q->maxsize, q->items->len - q->items_head))
        pa_raise_c("QueueFull", "queue is full");
    if (q->getters->len > q->getters_head) {
        void* f = (void*)(uintptr_t)fifo_pop_front(q->getters, &q->getters_head);
        pa_gc_pin(f);
        pa_future_set_result(f, v);
        pa_gc_unpin(f);
        pa_rc_dec(f);
        return;
    }
    queue_push_item(q, v);
}

int64_t pa_queue_get_nowait(void* qp) {
    if (!qp) pa_raise_c("TypeError", "get_nowait() expects a Queue");
    PyAdamasQueue* q = (PyAdamasQueue*)qp;
    if (q->items->len <= q->items_head) pa_raise_c("QueueEmpty", "queue is empty");
    int64_t v = fifo_pop_front(q->items, &q->items_head);
    if (q->putters->len > q->putters_head) {
        void* pf = (void*)(uintptr_t)fifo_pop_front(q->putters, &q->putters_head);
        int64_t pv = fifo_pop_front(q->pvalues, &q->pvalues_head);
        pa_gc_pin(pf);
        pa_future_set_result(pf, 0);
        pa_gc_unpin(pf);
        pa_rc_dec(pf);
        queue_push_item(q, pv);
    }
    return v;
}


typedef struct {
    PyAdamasList* tasks; /* Task* (owned) */
} PyAdamasTaskGroup;

void taskgroup_destroy(void* p) {
    PyAdamasTaskGroup* g = (PyAdamasTaskGroup*)p;
    if (g->tasks) pa_rc_dec(g->tasks);
}
#define pilot_taskgroup_destroy taskgroup_destroy

void* pa_taskgroup_new(void) {
    loop_ensure();
    PyAdamasTaskGroup* g = (PyAdamasTaskGroup*)rc_alloc((int64_t)sizeof(PyAdamasTaskGroup),
                                                pilot_taskgroup_destroy, NULL, PYADAMAS_RC_OBJ_TASKGROUP);
    pa_gc_pin(g);  /* tasks alloc may trigger GC */
    g->tasks = pa_list_new(4, 1);
    pa_gc_unpin(g);
    return g;
}

void* pa_taskgroup_add(void* gp, void* coro) {
    if (!gp) pa_raise_c("TypeError", "create_task() expects a TaskGroup");
    PyAdamasTaskGroup* g = (PyAdamasTaskGroup*)gp;
    void* t = pa_asyncio_create_task(coro, 2);  // TaskGroup ignores result; release as unknown
    pa_rc_inc(t);                       // returned ref to caller
    pa_list_append(g->tasks, (int64_t)t, 2);  // transfer create_task ref
    return t;
}

/* Wait on all group tasks via gather, propagating any exception. */
void* pa_taskgroup_exit(void* gp) {
    if (!gp) pa_raise_c("TypeError", "__aexit__() expects a TaskGroup");
    PyAdamasTaskGroup* g = (PyAdamasTaskGroup*)gp;
    int64_t n = g->tasks->len;
    PyAdamasList* L = pa_list_new(n > 0 ? n : 1, 1);
    for (int64_t i = 0; i < n; ++i) {
        int64_t t = g->tasks->data[i];
        pa_rc_inc((void*)t);
        pa_list_append(L, t, 2);
    }
    /* Pin L across gather list allocations. */
    pa_gc_pin(L);
    void* fut = pa_asyncio_gather(L, 2);  // unknown result kind
    pa_gc_unpin(L);
    pa_rc_dec(L);
    return fut;
}

void pa_taskgroup_cancel(void* gp) {
    if (!gp) return;
    PyAdamasTaskGroup* g = (PyAdamasTaskGroup*)gp;
    for (int64_t i = 0; i < g->tasks->len; ++i)
        pa_asyncio_task_cancel((void*)(uintptr_t)g->tasks->data[i]);
}


typedef struct {
    int64_t value;
    PyAdamasList* waiters; /* Future* */
    int64_t waiters_head;
} PyAdamasSem;

void sem_destroy(void* p) {
    PyAdamasSem* s = (PyAdamasSem*)p;
    if (s->waiters) pa_rc_dec(s->waiters);
}
#define pilot_sem_destroy sem_destroy

void* pa_sem_new(int64_t value) {
    loop_ensure();
    PyAdamasSem* s = (PyAdamasSem*)rc_alloc((int64_t)sizeof(PyAdamasSem), pilot_sem_destroy, NULL, PYADAMAS_RC_OBJ_SEM);
    s->value = value > 0 ? value : 0;
    pa_gc_pin(s);  /* waiters alloc may trigger GC */
    s->waiters = pa_list_new(4, 1);
    pa_gc_unpin(s);
    return s;
}

void* pa_sem_acquire(void* sp) {
    if (!sp) pa_raise_c("TypeError", "acquire() expects a Semaphore");
    PyAdamasSem* s = (PyAdamasSem*)sp;
    void* f = pa_asyncio_future_new();
    if (kernel_rt_sem_has_permit(s->value)) {
        --s->value;
        pa_future_set_result(f, 1);
        return f;
    }
    pa_rc_inc(f);
    pa_list_append(s->waiters, (int64_t)f, 2);
    return f;
}

void pa_sem_release(void* sp) {
    if (!sp) pa_raise_c("TypeError", "release() expects a Semaphore");
    PyAdamasSem* s = (PyAdamasSem*)sp;
    if (s->waiters->len > s->waiters_head) {
        void* f = (void*)(uintptr_t)fifo_pop_front(s->waiters, &s->waiters_head);
        pa_gc_pin(f);
        pa_future_set_result(f, 1);
        pa_gc_unpin(f);
        pa_rc_dec(f);
        return; /* transfer permit directly to waiter */
    }
    ++s->value;
}

int64_t pa_sem_locked(void* sp) {
    if (!sp) return 0;
    return ((PyAdamasSem*)sp)->value == 0 ? 1 : 0;
}

MARK(pa_asyncio_create_task);
MARK(pa_asyncio_future_new);
MARK(pa_asyncio_task_cancel);
MARK(pa_asyncio_task_cancelled);
MARK(pa_asyncio_task_done);
MARK(pa_asyncio_task_exception);
MARK(pa_asyncio_task_result);
MARK(pa_event_is_set);
MARK(pa_event_new);
MARK(pa_event_set);
MARK(pa_event_wait);
MARK(pa_future_add_callback);
MARK(pa_future_cancel);
MARK(pa_future_cancelled);
MARK(pa_future_done);
MARK(pa_future_exception);
MARK(pa_future_result);
MARK(pa_future_set_exception);
MARK(pa_future_set_exception_value);
MARK(pa_future_set_result);
MARK(pa_lock_acquire);
MARK(pa_lock_locked);
MARK(pa_lock_new);
MARK(pa_lock_release);
MARK(pa_queue_empty);
MARK(pa_queue_full);
MARK(pa_queue_get);
MARK(pa_queue_get_nowait);
MARK(pa_queue_join);
MARK(pa_queue_new);
MARK(pa_queue_put);
MARK(pa_queue_put_nowait);
MARK(pa_queue_qsize);
MARK(pa_queue_task_done);
MARK(pa_sem_acquire);
MARK(pa_sem_locked);
MARK(pa_sem_new);
MARK(pa_sem_release);
MARK(pa_taskgroup_add);
MARK(pa_taskgroup_cancel);
MARK(pa_taskgroup_exit);
MARK(pa_taskgroup_new);
