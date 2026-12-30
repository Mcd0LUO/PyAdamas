/* Temporary stack wrappers closing runtime/rt_tempstack.c (6/6 exports).
   Cleanup mark validation and take-scan decisions run as kernels. */
#include "rt_tempstack_internal.h"

extern int64_t kernel_rt_temp_cleanup_action(int64_t mark, int64_t n);
extern int64_t kernel_rt_temp_take_scan(const int64_t* stack, int64_t n, int64_t p);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))
#include "rt_internal.h"

/* Expression temporary stack: newly created heap values enter with rc=1 (ownership
   transferred from producer) and are bulk-released at statement/loop/function marks. */
/* Per-M TLS state; vthread switches save/restore globals via vt_save/load_globals. */
PA_MT_TLS void** temp_stack;
PA_MT_TLS int64_t temp_len;
PA_MT_TLS int64_t temp_cap;

int64_t pa_rc_mark(void) { pa_any_stats_init(); return temp_len; }


void pa_rc_temp(void* p) {
    if (rc_stats_on) stat_rc_temp++;
    if (!p) return;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (pa_rc_count_snapshot(h) == PYADAMAS_RC_IMMORTAL) return;
    if (temp_len == temp_cap) {
        int64_t ncap = temp_cap ? temp_cap * 2 : 64;
        void** ns = (void**)realloc(temp_stack, sizeof(void*) * (size_t)ncap);
        if (!ns) panic_c("out of memory");
        temp_stack = ns;
        temp_cap = ncap;
    }
    temp_stack[temp_len++] = p;
    if (pa_diag_rc_on > 0) pa_diag_temp("push", p, temp_len);
}

void pa_rc_cleanup(int64_t mark) {
    if (rc_stats_on) stat_rc_cleanup++;
    // Fast return when stack watermark is unchanged; keep panic check for invalid marks.
    int64_t act = kernel_rt_temp_cleanup_action(mark, temp_len);
    if (act == 0) return;
    if (act < 0) panic_c("invalid temporary stack mark");
    while (temp_len > mark) {
        void* q = temp_stack[--temp_len];
        if (pa_diag_rc_on > 0) pa_diag_temp("pop", q, temp_len);
        pa_rc_dec(q);
    }
}

/* Remove a newly produced temporary so ownership moves to a slot/field/return value.
   Scan backward to allow intervening temporaries. */
void pa_rc_temp_take(void* p) {
    if (rc_stats_on) stat_take_calls++;
    if (!p) return;
    // Immortal values are never pushed onto temp_stack; skip scan.
    PyAdamasRc* hh = (PyAdamasRc*)p - 1;
    if (pa_rc_count_snapshot(hh) == PYADAMAS_RC_IMMORTAL) return;
    // Fast path for top-of-stack push-then-take (common in container literals).
    int64_t idx = kernel_rt_temp_take_scan((const int64_t*)temp_stack, temp_len, (int64_t)(uintptr_t)p);
    if (idx < 0) return;
    if (rc_stats_on) {
        if (idx == temp_len - 1) stat_take_steps++;
        else stat_take_steps += temp_len - 1 - idx;
    }
    if (idx == temp_len - 1) {
        --temp_len;
        return;
    }
    temp_stack[idx] = temp_stack[--temp_len];
}

/* Push unknown value only if it is a heap object (unknown may carry raw integers). */
void pa_rc_temp_unknown(int64_t v) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    if (!v) return;
    /* Match inc/dec_unknown: untracked leaves must also enter temp_stack in exact-RC mode. */
    if (!pa_unknown_is_heap(v)) return;
    pa_rc_temp((void*)(uintptr_t)v);
}

/* Release any remaining temporaries (e.g. from top-level or unwinding) before freeing
   the stack buffer, since untracked leaves are not on the GC heap chain. */
void pa_rc_shutdown(void) {
    while (temp_len > 0) pa_rc_dec(temp_stack[--temp_len]);
    free(temp_stack);
    temp_stack = NULL;
    temp_len = 0;
    temp_cap = 0;
    pa_any_stats_dump();
}

MARK(pa_rc_cleanup);
MARK(pa_rc_mark);
MARK(pa_rc_shutdown);
MARK(pa_rc_temp);
MARK(pa_rc_temp_take);
MARK(pa_rc_temp_unknown);
