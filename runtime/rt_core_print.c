#define PA_RC_NO_INLINE
#include "rt_internal.h"
#if !defined(_WIN32)
#include <pthread.h>
#endif

void pa_print_cpy_value(int64_t v) {
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind == PYADAMAS_RC_CPYFLOAT) {
        double d;
        memcpy(&d, (void*)(uintptr_t)v, sizeof d);
        pa_print_f64(d);
        return;
    }
    PyAdamasStr* s = pa_repr_any(v);
    pa_print_str(s);
    pa_rc_dec(s);
}
/* Recursive print mutex under M>1 so multi-segment prints and nested error output do not interleave. */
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
#if defined(_WIN32)
    if (pa_mt_concurrent_mode()) { InitOnceExecuteOnce(&pa_out_once, pa_out_init_cb, NULL, NULL); EnterCriticalSection(&pa_out_cs); }
#else
    if (pa_mt_concurrent_mode()) { pthread_once(&pa_out_once, pa_out_init); pthread_mutex_lock(&pa_out_mutex); }
#endif
}
void pa_print_unlock(void) {
#if defined(_WIN32)
    if (pa_mt_concurrent_mode()) LeaveCriticalSection(&pa_out_cs);
#else
    if (pa_mt_concurrent_mode()) pthread_mutex_unlock(&pa_out_mutex);
#endif
}

void pa_print_any(int64_t v) {
    if (pa_nanbox_on) {
        v = pa_nanbox_print_prep(v);
        if (!v) return;
    }
    if (pa_any_is_none(v)) {
        fputs("None", stdout);
        return;
    }
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)((uintptr_t)v - (uintptr_t)PYADAMAS_RC_HDR);
        if (h->kind == PYADAMAS_RC_STR) {
            pa_print_str((PyAdamasStr*)(uintptr_t)v);
            return;
        }
        if (h->kind == PYADAMAS_RC_OBJ_PATH) {
            PyAdamasStr* ps = pa_path_str((PyAdamasPath*)(uintptr_t)v);
            pa_print_str(ps);
            pa_rc_dec(ps);
            return;
        }
        if (h->kind == PYADAMAS_RC_BIGINT) {
            PyAdamasStr* s = pa_big_str((PyAdamasBig*)(uintptr_t)v);
            pa_print_str(s);
            pa_rc_dec(s);
            return;
        }
        if (h->kind == PYADAMAS_RC_CPYFLOAT || h->kind == PYADAMAS_RC_LIST ||
            h->kind == PYADAMAS_RC_DICT) {
            pa_print_cpy_value(v);
            return;
        }
        if (h->kind == PYADAMAS_RC_JSONNULL) {
            fputs("None", stdout);
            return;
        }
        if (h->kind == PYADAMAS_RC_JSONBOOL) {
            fputs(*(int64_t*)(uintptr_t)v ? "True" : "False", stdout);
            return;
        }
        if (h->kind == PYADAMAS_RC_ANYINT) {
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
