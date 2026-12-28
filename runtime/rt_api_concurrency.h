/* Generators, async loop state, virtual threads and channels. */
#pragma once
#include "rt_api_layout.h"

extern __thread int64_t pa_cur_m;      /* Current OS thread M id (root = 0). */
void pa_mstat_dump(void);             /* Per-M heap ownership stats dump (PYADAMAS_VT_STATS). */

typedef struct {
    int64_t magic;
    int64_t kind;      /* 1 sleep, 2 gather, 3 task, 4 asyncgen, 5 future, 6 fd, 8 wait_for */
    int64_t done;
    int64_t starting;  /* Gather is starting children; defer completion until launch ends. */
    int64_t result;    /* owned */
    int64_t result_kind; /* Result ownership: 0 = raw value (e.g. double bits), 1 = RC reference. */
    int64_t exc;       /* PyAdamasException* */
    int64_t waiter;    /* owned ref */
    int64_t deadline_ms;
    int64_t remaining;
    int64_t task_coro; /* task: wrapped coroutine (owned). */
    int64_t cancelled;
    int64_t driver_gen; /* kind 4: driven async generator (owned). */
    int64_t driver_sent; /* kind 4: value passed to asend (owned). */
    int64_t driver_close; /* kind 4: aclose mode. */
    int64_t driver_throw; /* kind 4: injected exception (owned PyAdamasException*). */
    int64_t driver_await_result; /* kind 4: frame slot populated by inner await result/exception. */
    int64_t driver_default; /* kind 4: nonzero = 1 + yield boxing flags; result owns the default */
    int64_t pending;    /* future/fd: queued in loop_pending/loop_fds. */
    int64_t fd;         /* kind 6: awaited fd. */
    int64_t write;      /* kind 6: 0 = read, 1 = write. */
    PyAdamasList* waiters;  /* kind 3/5: waiter list (owned refs). */
    PyAdamasList* results;
    PyAdamasList* children;
    PyAdamasList* callbacks; /* kind 5: add_done_callback list (owned refs). */
} PyAdamasAwait;

#define PYADAMAS_GEN_HEADER 10
#define PYADAMAS_CORO_MAGIC 0x434f524f00000001LL
#define PYADAMAS_AGEN_MAGIC 0x4147454e00000001LL
#define PYADAMAS_AWAIT_MAGIC 0x4157414954000001LL

extern PyAdamasList* loop_ready;
extern PyAdamasList* loop_timers;
extern void* loop_active_coro; /* Borrowed during coro_step; timers retain their driver. */
extern PyAdamasList* loop_pending;
extern PyAdamasList* loop_fds;
extern void* loop_roots[4];
extern int loop_roots_registered;
extern int loop_running;
extern void* loop_root;
extern int loop_root_state;
extern int64_t loop_root_result;
extern PyAdamasException* loop_root_exc;

void gen_destroy(void* g);
void* pa_gen_new(int64_t n_slots, int64_t resume, int64_t release, int64_t kind);
int64_t gen_run(void* g, int64_t sent, int* done);
void* pa_builtin_iter(void* source, int64_t kind, int64_t own);
PyAdamasList* pa_builtin_iter_list(void* frame);
int64_t pa_dynamic_scalar(int64_t v, int64_t box);
int64_t pa_next_default(void* g, int64_t fallback, int64_t own, int64_t box);
void pa_check_seq_send(int64_t sent);
int64_t pa_gen_next(void* g);
int64_t pa_gen_next_opt(void* g, int64_t* ok);
int64_t pa_gen_send(void* g, int64_t sent, int64_t non_none);
int64_t pa_gen_send_opt(void* g, int64_t sent, int64_t* ok);
/* Inject exception at suspended point; throws to caller if already finished. */
int64_t pa_gen_throw(void* g, PyAdamasExcValue* exc);
/* yield from forwarding: exc is owned PyAdamasException*; ok=1 yielded, ok=0 returned. */
int64_t pa_gen_throw_opt(void* g, int64_t exc, int64_t* ok);
void pa_gen_close(void* g);
int64_t pa_gen_close_value(void* g);
void pa_gen_finalize(void* g);
/* Release all owning frame slots via generated gcrel (idempotent). */
void pa_gen_release_slots(void* g);
int64_t now_ms(void);
int frame_is_coro(void* p);
int frame_is_agen(void* p);
int is_await_obj(void* p);
void free_attached_exception(void* payload, int64_t size);
PyAdamasAwait* await_new(int64_t kind);
void loop_ensure(void);
void ready_push(void* c);
void* ready_pop(void);
int64_t list_take_at(PyAdamasList* l, int64_t i);
void list_clear_owned(PyAdamasList* l);
void* pending_take(void* w);
/* Invoke single-argument closure (code pointer at slot 0, env in %r10). */
void* pa_call1(void* fn, int64_t arg);
void finish_gather(PyAdamasAwait* g);
void gather_child_fail(PyAdamasAwait* g, PyAdamasException* e);
void start_gather(PyAdamasAwait* w, void* waiter);
void start_awaitable(void* obj, void* waiter);
void deliver_owned(void* waiter, void* child, int64_t value, PyAdamasException* exc,
                   int64_t value_kind);
void coro_inject(void* c, PyAdamasException* e);
void coro_finish(void* c, int64_t value, PyAdamasException* exc);
void await_from_coro(void* c, void* w);
void coro_step(void* c);
void pa_coro_rethrow(void* g);
int fire_due_timers(int64_t now);
int64_t earliest_deadline(void);
void* pa_asyncio_sleep(double secs);
void* pa_asyncio_gather(PyAdamasList* coros, int64_t result_kind);
void detach_cur(void* c);
void cancel_suspended(void* c, PyAdamasException* e);
void* pa_asyncio_create_task(void* coro, int64_t result_kind);
int64_t pa_asyncio_task_done(void* t);
int64_t pa_asyncio_task_cancel(void* t);
void gather_cancel(PyAdamasAwait* g);
void future_cancel(PyAdamasAwait* f);
void simple_wait_cancel(PyAdamasAwait* w);
void cancel_chain(void* w);
void future_settle(PyAdamasAwait* f, int64_t value, PyAdamasException* exc);
void* pa_asyncio_future_new(void);
void pa_future_set_result(void* fp, int64_t value);
int64_t pa_future_done(void* fp);
int64_t pa_future_cancelled(void* fp);
int64_t pa_future_cancel(void* fp);
void raise_exception_copy(PyAdamasException* e, const char* fallback);
int64_t pa_future_result(void* fp);
PyAdamasExcValue* pa_future_exception(void* fp);
int64_t pa_asyncio_task_result(void* tp);
PyAdamasExcValue* pa_asyncio_task_exception(void* tp);
int64_t pa_asyncio_task_cancelled(void* tp);

void* pa_event_new(void);
void pa_event_set(void* e);
int64_t pa_event_is_set(void* e);
void* pa_event_wait(void* e);
void* pa_lock_new(void);
void* pa_lock_acquire(void* l);
void pa_lock_release(void* l);
int64_t pa_lock_locked(void* l);
void* pa_queue_new(int64_t maxsize, int64_t kind);
void* pa_queue_put(void* q, int64_t v);
void* pa_queue_get(void* q);
int64_t pa_queue_qsize(void* q);
int64_t pa_queue_empty(void* q);
int64_t pa_queue_full(void* q);
void* pa_queue_join(void* q);
void pa_queue_task_done(void* q);
void pa_queue_put_nowait(void* q, int64_t v);
int64_t pa_queue_get_nowait(void* q);
void* pa_timeout_new(double secs);
void pa_timeout_enter(void* t);
int64_t pa_timeout_exit(void* t);
int64_t pa_timeout_expired(void* t);
void* pa_taskgroup_new(void);
void* pa_taskgroup_add(void* g, void* coro);
void* pa_taskgroup_exit(void* g);
void pa_taskgroup_cancel(void* g);
void* pa_sem_new(int64_t value);
void* pa_sem_acquire(void* s);
void pa_sem_release(void* s);
int64_t pa_sem_locked(void* s);
void* pa_asyncio_wait_for(void* aw, double secs);
void wait_for_cancel(PyAdamasAwait* w);
void* pa_asyncio_wait_fd(int64_t fd, int64_t write);
int poll_fds(int timeout_ms);
void* pa_asyncgen_anext(void* gen);
void* pa_asyncgen_anext_default(void* gen, int64_t fallback, int64_t box);
void* pa_asyncgen_asend(void* gen, int64_t sent);
void* pa_asyncgen_aclose(void* gen);
void* pa_asyncgen_athrow(void* gen, PyAdamasExcValue* exc);
void driver_complete(PyAdamasAwait* d, int64_t value, PyAdamasException* exc);
void agen_drive(PyAdamasAwait* d);
int64_t pa_asyncio_run(void* coro);

/* Per-M mode query and GC gating under M>1 concurrent mode. */
int pa_heap_per_m_mode(void);
int pa_vt_gc_may_collect(void);
int pa_mt_concurrent_mode(void);
/* Cooperative GC preemption hooks for workers. */
void pa_vt_gc_safepoint(void);
void pa_vt_gc_leave(void);
void pa_vt_gc_scan_parked_regs(void);
/* Set while main M collects a worker heap so GC gating permits non-zero pa_cur_m. */
int pa_gc_remote_collect_active(void);
/* Toggle for cooperative GC preemption (PYADAMAS_VT_GC_PREEMPT=1, default off). */
int pa_vt_gc_preempt_enabled(void);
/* Scan conservative root byte range (e.g. parked worker jmp_buf). */
void pa_gc_scan_regs_range(const void* base, int64_t bytes);

/* Virtual threads and channels (RC OBJ). spawn takes closure ownership;
   chan send takes heap value ownership and recv transfers ownership to caller. */
void* pa_vt_spawn(int64_t fn);
void pa_vt_join(int64_t h);
void pa_vt_sleep(int64_t ms);
/* Non-zero while running inside the vthread scheduler. */
int64_t pa_vt_active(void);
/* Cached M>1 concurrent mode flag (0 -> 1 latch set in vt_ensure) for rt_net.c fast paths. */
extern int pa_mt_concurrent_flag;
/* Wait on fd in vthread scheduler (events: 1 readable, 2 writable). */
int64_t pa_vt_wait_fd(int64_t fd, int64_t events, int64_t timeout_ms);
/* Like pa_vt_wait_fd, but skips poll(0) precheck after EAGAIN. */
int64_t pa_vt_wait_fd_nowait(int64_t fd, int64_t events);
/* M>1 adaptive blocking recv folding (SO_RCVTIMEO); always 0 on M=1. */
int pa_vt_block_recv_ok(void);
void pa_vt_block_recv_timeout(void);
/* M>1 spin prefill: MSG_DONTWAIT recv into wait-first reader buffer.
   Returns 1 ready, -1 EAGAIN, 0 not prefillable (fall back to poll). */
int pa_net_spin_prefill(int64_t fd, int64_t token);
int pa_net_spin_prefillable(int64_t fd, int64_t token);
/* Current vthread identity token (PaVt* as int64_t; 0 outside vthread). */
int64_t pa_vt_current_token(void);
/* Flush hooks for buffered sends before vthread block/exit. */
void pa_net_sbuf_on_vt_block(void);
void pa_net_sbuf_on_vt_exit(void);
void pa_net_sbuf_on_vt_exit_noraise(void);
/* Per-vthread send buffer slot (owned exclusively by home-pinned vthread). */
void** pa_vt_net_sbuf_slot(void);
/* Best-effort flush and free for abandoned/destroyed vthread send buffers. */
void pa_net_sbuf_vt_dispose(void** slot);
void pa_vt_shutdown(void);
void pa_vt_gc_scan(void);
void* pa_chan_new(int64_t kind, int64_t cap);
void pa_chan_send(void* c, int64_t v);
int64_t pa_chan_recv(void* c);
void pa_chan_send_f(void* c, double v);
double pa_chan_recv_f(void* c);

void pa_future_add_callback(void* fp, int64_t cb);
void pa_future_set_exception(void* fp, PyAdamasStr* msg);
void pa_future_set_exception_value(void* fp, PyAdamasExcValue* exc);
