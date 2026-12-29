/* Print lock and value dispatch wrappers closing runtime/rt_core_print.c (4/4 exports). */
#include "rt_internal.h"
#if !defined(_WIN32)
#include <pthread.h>
#endif

extern int64_t kernel_rt_print_heap_action(int64_t kind);
extern int64_t kernel_rt_print_cpy_is_float(int64_t kind);
extern int64_t kernel_rt_print_is_zero(int64_t v);
extern int64_t kernel_rt_print_concurrent(int64_t concurrent);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

void pa_print_cpy_value(int64_t v) {
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (kernel_rt_print_cpy_is_float(h->kind)) {
        double d;
        memcpy(&d, (void*)(uintptr_t)v, sizeof d);
        pa_print_f64(d);
        return;
    }
    PyAdamasStr* s = pa_repr_any(v);
    pa_print_str(s);
    pa_rc_dec(s);
}
MARK(pa_print_cpy_value);

#if defined(_WIN32)
static CRITICAL_SECTION pa_out_cs;
static INIT_ONCE pa_out_once = INIT_ONCE_STATIC_INIT;
static BOOL CALLBACK pa_out_init_cb(PINIT_ONCE once, PVOID param, PVOID* ctx) {
    (void)once; (void)param; (void)ctx;
    InitializeCriticalSection(&pa_out_cs);
    return TRUE;
}
#else
static pthread_mutex_t pa_out_mutex;
static pthread_once_t pa_out_once = PTHREAD_ONCE_INIT;
static void pa_out_init(void) {
    pthread_mutexattr_t a;
    pthread_mutexattr_init(&a);
    pthread_mutexattr_settype(&a, PTHREAD_MUTEX_RECURSIVE);
    pthread_mutex_init(&pa_out_mutex, &a);
    pthread_mutexattr_destroy(&a);
}
#endif

void pa_print_lock(void) {
    if (!kernel_rt_print_concurrent(pa_mt_concurrent_mode() ? 1 : 0)) return;
#if defined(_WIN32)
    InitOnceExecuteOnce(&pa_out_once, pa_out_init_cb, NULL, NULL);
    EnterCriticalSection(&pa_out_cs);
#else
    pthread_once(&pa_out_once, pa_out_init);
    pthread_mutex_lock(&pa_out_mutex);
#endif
}
MARK(pa_print_lock);

void pa_print_unlock(void) {
    if (!kernel_rt_print_concurrent(pa_mt_concurrent_mode() ? 1 : 0)) return;
#if defined(_WIN32)
    LeaveCriticalSection(&pa_out_cs);
#else
    pthread_mutex_unlock(&pa_out_mutex);
#endif
}
MARK(pa_print_unlock);

void pa_print_any(int64_t v) {
    if (pa_nanbox_on) {
        v = pa_nanbox_print_prep(v);
        if (kernel_rt_print_is_zero(v)) return;
    }
    if (pa_any_is_none(v)) {
        fputs("None", stdout);
        return;
    }
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)((uintptr_t)v - (uintptr_t)PYADAMAS_RC_HDR);
        int act = (int)kernel_rt_print_heap_action(h->kind);
        if (act == 1) {
            pa_print_str((PyAdamasStr*)(uintptr_t)v);
            return;
        }
        if (act == 2) {
            PyAdamasStr* ps = pa_path_str((PyAdamasPath*)(uintptr_t)v);
            pa_print_str(ps);
            pa_rc_dec(ps);
            return;
        }
        if (act == 3) {
            PyAdamasStr* s = pa_big_str((PyAdamasBig*)(uintptr_t)v);
            pa_print_str(s);
            pa_rc_dec(s);
            return;
        }
        if (act == 4) {
            pa_print_cpy_value(v);
            return;
        }
        if (act == 5) {
            fputs("None", stdout);
            return;
        }
        if (act == 6) {
            fputs(*(int64_t*)(uintptr_t)v ? "True" : "False", stdout);
            return;
        }
        if (act == 7) {
            pa_print_i64(*(int64_t*)(uintptr_t)v);
            return;
        }
        if (pa_is_class_obj((void*)(uintptr_t)v)) {
            PyAdamasStr* s = pa_class_repr((void*)(uintptr_t)v);
            pa_print_str(s);
            pa_rc_dec(s);
            return;
        }
        if (pa_lang_gaps_rt && h->kind == PYADAMAS_RC_OBJ_EXCVALUE &&
            ((PyAdamasExcValue*)(uintptr_t)v)->magic == PYADAMAS_EXCVAL_MAGIC) {
            PyAdamasStr* s = pa_exc_value_str((PyAdamasExcValue*)(uintptr_t)v);
            pa_print_str(s);
            pa_rc_dec(s);
            return;
        }
        if (h->kind == PYADAMAS_RC_INSTANCE) {
            PyAdamasStr* s = pa_instance_str((void*)(uintptr_t)v, 0);
            if (!s) s = pa_instance_default_str((void*)(uintptr_t)v);
            pa_print_str(s);
            pa_rc_dec(s);
            return;
        }
    }
    pa_print_i64(v);
}
MARK(pa_print_any);
