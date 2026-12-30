/* Weakref side-table wrappers closing runtime/rt_core_weakref.c (6/6 exports).
   Match and shared-reuse decisions run as kernels. */
#define PA_RC_NO_INLINE
#include "rt_internal.h"
#include "rt_gc_internal.h"

extern int64_t kernel_rt_weakref_matches(int64_t target, int64_t payload, int64_t rc);
extern int64_t kernel_rt_weakref_reuse_ok(int64_t shared, int64_t payload);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

/* Optional weakref destruction hook; NULL when weakrefs are unused. */
void (*pa_weak_hook)(void*);

/* Weakref side table (doubly linked list): target is unowned and cleared on target death via pa_weak_hook. */
typedef struct PaWeakRefObj {
    int64_t target;              /* Target payload; 0 = cleared. */
    struct PaWeakRefObj* next;
    struct PaWeakRefObj* prev;
    int shared;                  /* 1 = shared plain weakref node; 0 = dedicated entry. */
} PaWeakRefObj;

#define pa_weakref_head (pa_heap()->weakrefs)

/* Deferred release may keep zero-RC nodes alive before their dtor unlinks them. */
static int pa_weakref_matches(PaWeakRefObj* w, int64_t payload) {
    int64_t rc = (int64_t)((PyAdamasRc*)w - 1)->rc;
    return (int)kernel_rt_weakref_matches(w->target, payload, rc);
}

static void pa_weakref_dtor(void* p) {
    PaWeakRefObj* w = (PaWeakRefObj*)p;
    if (w->prev) w->prev->next = w->next;
    else pa_weakref_head = w->next;
    if (w->next) w->next->prev = w->prev;
}

static void pa_weakref_target_dying(void* payload) {
    const int64_t pv = (int64_t)(uintptr_t)payload;
    /* Incremental sweep may resume mutator code before unlinking; never reuse a dying node. */
    for (PaWeakRefObj* w = pa_weakref_head; w; w = w->next)
        if (w->target == pv || w == payload) w->target = 0;
}

void pa_weakref_enable(void) {
    if (!pa_weak_hook) pa_weak_hook = pa_weakref_target_dying;
}

int64_t pa_weakref_new(int64_t payload, int64_t shared) {
    pa_weakref_enable();
    if (kernel_rt_weakref_reuse_ok(shared, payload)) {
        for (PaWeakRefObj* w = pa_weakref_head; w; w = w->next) {
            if (w->shared && pa_weakref_matches(w, payload)) {
                pa_rc_inc(w);
                gc_write_barrier((int64_t)(uintptr_t)w);
                return (int64_t)(uintptr_t)w;
            }
        }
    }
    PaWeakRefObj* w = (PaWeakRefObj*)rc_alloc((int64_t)sizeof(PaWeakRefObj),
                                              pa_weakref_dtor, NULL,
                                              PYADAMAS_RC_WEAKREF);
    w->target = payload;
    w->shared = shared != 0;
    w->prev = NULL;
    w->next = pa_weakref_head;
    if (pa_weakref_head) pa_weakref_head->prev = w;
    pa_weakref_head = w;
    return (int64_t)(uintptr_t)w;
}

int64_t pa_weakref_get(int64_t refobj) {
    if (!refobj) return 0;
    int64_t target = ((PaWeakRefObj*)(uintptr_t)refobj)->target;
    /* Weak edges are unscanned, so resurrected targets must go through the write barrier. */
    gc_write_barrier(target);
    return target;
}

int64_t pa_weakref_count(int64_t payload) {
    if (!payload) return 0;  /* 0 is the cleared sentinel. */
    int64_t count = 0;
    for (PaWeakRefObj* w = pa_weakref_head; w; w = w->next)
        if (pa_weakref_matches(w, payload)) ++count;
    return count;
}

/* Self-test (PYADAMAS_WEAKREF_SELFTEST=1): verify invalidation on target release. */
void pa_weakref_selftest(void);
void pa_weakref_selftest(void) {
    PyAdamasStr* t = str_alloc_raw(3);
    int64_t ref = pa_weakref_new((int64_t)(uintptr_t)t, 1);
    if (pa_weakref_get(ref) == 0) {
        fprintf(stderr, "[weakref-selftest] FAIL: ref is null while target is alive\n");
        return;
    }
    int64_t ref2 = pa_weakref_new((int64_t)(uintptr_t)t, 0);
    pa_rc_dec(t);
    if (pa_weakref_get(ref) != 0 || pa_weakref_get(ref2) != 0) {
        fprintf(stderr, "[weakref-selftest] FAIL: target freed but ref is still non-null\n");
        return;
    }
    pa_rc_dec((void*)(uintptr_t)ref);
    pa_rc_dec((void*)(uintptr_t)ref2);
    if (pa_weakref_head != NULL) {
        fprintf(stderr, "[weakref-selftest] FAIL: side table not cleared after ref release\n");
        return;
    }
    fprintf(stderr, "[weakref-selftest] PASS\n");
}
void pa_weakref_dtor_forward(void* p) { pa_weakref_dtor(p); }

MARK(pa_weakref_count);
MARK(pa_weakref_dtor_forward);
MARK(pa_weakref_enable);
MARK(pa_weakref_get);
MARK(pa_weakref_new);
MARK(pa_weakref_selftest);
