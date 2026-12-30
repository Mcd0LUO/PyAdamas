/* Traceback RC objects and sys.exc_info/tb_frames wrappers kept in C because
   they wrap malloc-owned PyAdamasTraceFrame chains and TLS current_exc. The
   exception-class/method registries and file-like dispatch moved to
   runtime/selfhost/lang_finish_mod.py. */
#include "rt_internal.h"
#include <stdint.h>
#include <string.h>

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

/* Traceback RC object wrapping a cloned malloc physical frame chain (rodata borrowed strings).
 * Freed by pa_trace_free in destroy; no GC out-edges. */

#define PYADAMAS_TB_MAGIC 0x54424652414d4501LL  /* "TBFRAME" version 1 */
typedef struct PyAdamasTb {
    int64_t magic;
    PyAdamasTraceFrame* frames;  /* owned malloc chain, outer -> inner */
} PyAdamasTb;

void tb_destroy(void* p) {
    PyAdamasTb* tb = (PyAdamasTb*)p;
    pa_trace_free(tb->frames);
}
#define pilot_tb_destroy tb_destroy

static PyAdamasTb* tb_new(PyAdamasTraceFrame* frames) {
    PyAdamasTb* tb = (PyAdamasTb*)rc_alloc((int64_t)sizeof(PyAdamasTb),
                                           pilot_tb_destroy, NULL, PYADAMAS_RC_OBJ_TB);
    tb->magic = PYADAMAS_TB_MAGIC;
    tb->frames = frames;
    return tb;
}

static PyAdamasTb* tb_check(void* p) {
    if (!p || !pa_unknown_is_heap((int64_t)(uintptr_t)p))
        pa_raise_c("TypeError", "expected a traceback object");
    PyAdamasTb* tb = (PyAdamasTb*)p;
    if (tb->magic != PYADAMAS_TB_MAGIC)
        pa_raise_c("TypeError", "expected a traceback object");
    return tb;
}

/* sys.exc_info(): returns (exc_class, exc_value, tb) inside except, or (None, None, None) outside. */
PyAdamasList* pa_exc_info(void) {
    if (!current_exc)
        return pa_tuple_new_filled(3, 1, 0, 0,
                                   (int64_t)(uintptr_t)pa_dyn_none(), 0);
    /* Keep tuple rooted on temp stack across element allocations. */
    PyAdamasStr* tn = str_new(current_exc->type, (int64_t)strlen(current_exc->type));
    pa_rc_temp(tn);
    void* cls = pa_exc_class_obj(tn);
    pa_rc_temp(cls);
    /* Release temp ownership before dec so dec->0 cannot UAF on a subsequent temp_take. */
    pa_rc_temp_take(tn);
    pa_rc_dec(tn);
    PyAdamasExcValue* val = pa_exc_value_from_exc(current_exc);
    pa_rc_temp(val);
    PyAdamasTb* tb = tb_new(pa_trace_clone(current_exc->phys));
    pa_rc_temp(tb);
    PyAdamasList* t = pa_tuple_new_filled(3, 1, (int64_t)(uintptr_t)cls,
                                         (int64_t)(uintptr_t)val,
                                         (int64_t)(uintptr_t)tb, 0);
    /* Remove tuple from temp stack without dec after ownership transfer. */
    pa_rc_temp_take(cls);
    pa_rc_temp_take(val);
    pa_rc_temp_take(tb);
    return t;
}

/* Materialize traceback as outer->inner list[(file, line, func)]; None yields [].
   Inner tuples are mixed kind 2; outer list is heap kind 1. */
PyAdamasList* pa_tb_frames(void* p) {
    if (!p || pa_any_is_none((int64_t)(uintptr_t)p)) return pa_list_new(0, 1);
    PyAdamasTb* tb = tb_check(p);
    int64_t n = 0;
    for (const PyAdamasTraceFrame* f = tb->frames; f; f = f->next) ++n;
    PyAdamasList* out = pa_list_new(n, 1);
    pa_rc_temp(out);
    for (const PyAdamasTraceFrame* f = tb->frames; f; f = f->next) {
        PyAdamasStr* fs = str_new(f->file, (int64_t)strlen(f->file));
        pa_rc_temp(fs);
        PyAdamasStr* fn = str_new(f->func, (int64_t)strlen(f->func));
        pa_rc_temp(fn);
        PyAdamasList* tup = pa_list_new(3, 2);
        pa_rc_temp(tup);
        pa_list_append(tup, (int64_t)(uintptr_t)fs, 1);
        pa_list_append(tup, (int64_t)f->line, 0);
        pa_list_append(tup, (int64_t)(uintptr_t)fn, 1);
        pa_list_append(out, (int64_t)(uintptr_t)tup, 1);
        pa_rc_temp_take(fs);
        pa_rc_temp_take(fn);
        pa_rc_temp_take(tup);
    }
    pa_rc_temp_take(out);
    return out;
}

MARK(pa_exc_info);
MARK(pa_tb_frames);
