// rt_eh.c - runtime glue for table-driven zero-cost exceptions.
//
// Works alongside rt_exc.c (which owns PyAdamasException, matching, handler
// records, and the setjmp/longjmp path):
//   - pa_eh_throw wraps an exception in _Unwind_Exception and unwinds;
//   - pa_eh_landing restores the global state expected by landing pads;
//   - pa_eh_done deletes the unwind wrapper (idempotent);
//   - pa_frame_unwind_to_cfa releases skipped frames during phase 2 before
//     the landing pad runs.
//
// Ownership:
//   - PaEhExc is allocated here and freed only in exception_cleanup (via
//     _Unwind_DeleteException). It is never tracked by RC/GC.
//   - exc, inst, and args are moved out of globals on throw (clearing the
//     globals) and moved back on landing or uncaught return; rt_exc.c retains
//     lifetime ownership of those objects.
//
// Table-driven exceptions are emitted only on gnu_cfi targets (Linux x86-64),
// though this file builds on all platforms.

#include "rt_internal.h"

#include <stddef.h>
#include <unwind.h>

/* Itanium C++ ABI requires _Unwind_Exception at offset 0 with max alignment
   (16 bytes on x86-64; guaranteed by glibc malloc). */
#define PA_EH_WRAPPER_MAGIC 0x5041454857524150ULL /* "PAEHWRAP" */

typedef struct PaEhExc {
    struct _Unwind_Exception unwind; /* must be first for libgcc */
    uint64_t magic;
    PyAdamasException* exc;          /* borrowed during unwind */
    void* inst;                      /* borrowed rich exception instance (RC) */
    PyAdamasList* args;              /* borrowed args list (RC) */
} PaEhExc;

_Static_assert(offsetof(PaEhExc, unwind) == 0, "unwind object must be at the same address as _Unwind_Exception");
_Static_assert(_Alignof(PaEhExc) >= 16, "libgcc requires 16-byte aligned unwind objects");

/* Active unwind wrapper; must be TLS so concurrent M>1 unwinds do not
   clobber each other's state. */
PA_MT_TLS void* pa_eh_current;

/* Destructors running during unwind can trigger GC while side payloads live
   in PaEhExc instead of globals; w->exc is already rooted in rt_exc.c. */
void pa_eh_mark_payload(void) {
    PaEhExc* w = (PaEhExc*)pa_eh_current;
    gc_mark((uintptr_t)w->inst);
    gc_mark((uintptr_t)w->args);
}

/* Installed by constructor below so rt_personality.c stays self-contained. */
extern void (*pa_personality_frame_hook)(uint64_t ex_class, uintptr_t target_cfa);

#ifdef PA_PERSONALITY_TRACE
/* Trace counters for test harnesses; absent in production builds. */
volatile int pa_dbg_eh_throws;
volatile int pa_dbg_eh_landings;
volatile int pa_dbg_eh_dones;
volatile int pa_dbg_eh_uncaught;
volatile int pa_dbg_eh_foreign;
volatile int pa_dbg_eh_wrappers_live;
volatile int pa_dbg_frame_release_calls;
volatile int pa_dbg_frames_released;
volatile int pa_dbg_frame_release_skipped;
#endif

static PaEhExc* pa_eh_wrapper_new(void) {
    PaEhExc* w = (PaEhExc*)malloc(sizeof(PaEhExc));
    if (!w) panic_c("out of memory");
    memset(w, 0, sizeof(PaEhExc));
    w->unwind.exception_class = PA_EH_EXC_CLASS;
    w->unwind.exception_cleanup = NULL;
    w->magic = PA_EH_WRAPPER_MAGIC;
#ifdef PA_PERSONALITY_TRACE
    ++pa_dbg_eh_wrappers_live;
#endif
    return w;
}

/* Frees only the wrapper; exc/inst/args ownership stays with rt_exc.c. */
static void pa_eh_exception_cleanup(_Unwind_Reason_Code reason,
                                    struct _Unwind_Exception* unwound) {
    PaEhExc* w = (PaEhExc*)unwound;
    (void)reason;
    if (!w || w->magic != PA_EH_WRAPPER_MAGIC) return;
    w->magic = 0;
    free(w);
#ifdef PA_PERSONALITY_TRACE
    --pa_dbg_eh_wrappers_live;
#endif
}

int pa_eh_throw(PyAdamasException* e) {
    pa_exc_unwind_handled();
    _Unwind_Reason_Code rc;
    PaEhExc* w;

    if (!e) panic_c("pa_eh_throw: null exception object");

    /* Drop any prior unfinished wrapper before allocating a new one. */
    if (pa_eh_current) pa_eh_done();

    w = pa_eh_wrapper_new();
    w->unwind.exception_cleanup = pa_eh_exception_cleanup;
#if !defined(__SEH__)
    /* Unwinder scratch words must start zeroed (Win64 SEH uses private_[6],
       already zeroed by memset). */
    w->unwind.private_1 = 0;
    w->unwind.private_2 = 0;
#endif

    /* Move pending_exc into w->exc and clear the global so w->exc is the sole
       owner during unwind; otherwise destructor error paths calling
       pa_exc_clear() would free the in-flight exception. */
    if (pending_exc && pending_exc != e) exc_free(pending_exc);
    pending_exc = NULL;
    w->exc = e;

    w->inst = current_exc_inst;
    current_exc_inst = NULL;
    w->args = pending_exc_args;
    pending_exc_args = NULL;

    pa_eh_current = w;
#ifdef PA_PERSONALITY_TRACE
    ++pa_dbg_eh_throws;
#endif

    rc = _Unwind_RaiseException(&w->unwind);

    /* Reached only when no landing pad was installed; restore globals. */
    pending_exc = w->exc;
    current_exc_inst = w->inst;
    pending_exc_args = w->args;
    w->exc = NULL;
    w->inst = NULL;
    w->args = NULL;
    if (rc == _URC_END_OF_STACK) {
#ifdef PA_PERSONALITY_TRACE
        ++pa_dbg_eh_uncaught;
#endif
        return PA_EH_UNCAUGHT;
    }
    return PA_EH_FATAL;
}

PyAdamasException* pa_eh_landing(void* unwound) {
    PaEhExc* w = (PaEhExc*)unwound;

    if (!w) panic_c("pa_eh_landing: null unwind object pointer");
    /* Check exception_class before reading magic: foreign exceptions only
       guarantee the _Unwind_Exception header. */
    if (w->unwind.exception_class != PA_EH_EXC_CLASS) {
#ifdef PA_PERSONALITY_TRACE
        ++pa_dbg_eh_foreign;
#endif
        return NULL;
    }
    if (w->magic != PA_EH_WRAPPER_MAGIC) panic_c("pa_eh_landing: wrapper magic mismatch");

    /* Restore globals to match post-longjmp state. Leave current_exc and
       exc_save_top untouched because no generated code ran during unwind. */
    if (pending_exc && pending_exc != w->exc) exc_free(pending_exc);
    pending_exc = w->exc;
    w->exc = NULL;
    if (current_exc_inst) pa_rc_dec(current_exc_inst);
    current_exc_inst = w->inst;
    w->inst = NULL;
    if (pending_exc_args) pa_rc_dec(pending_exc_args);
    pending_exc_args = w->args;
    w->args = NULL;

    pa_eh_current = w;
#ifdef PA_PERSONALITY_TRACE
    ++pa_dbg_eh_landings;
#endif
    return pending_exc;
}

void pa_eh_done(void) {
    PaEhExc* w = (PaEhExc*)pa_eh_current;
    if (!w) return;
    pa_eh_current = NULL;
    if (w->magic != PA_EH_WRAPPER_MAGIC) panic_c("pa_eh_done: wrapper magic mismatch");
#ifdef PA_PERSONALITY_TRACE
    ++pa_dbg_eh_dones;
#endif
    _Unwind_DeleteException(&w->unwind);
}

/* Must be TLS so concurrent unwinds do not trigger a false reentrancy panic. */
static PA_MT_TLS int in_frame_release;

/* Matches pa_frame_unwind in rt_exc.c: clear each slot before decrementing so
   GC or destructors never see a dangling or double-released reference. */
static void pa_eh_release_frame_slots(PyAdamasFrame* f) {
    for (int64_t i = 0; i < f->n; ++i) {
        uintptr_t addr = (uintptr_t)f->slots[i];
        if (addr & PA_FRAME_SCAN_ONLY) continue;
        int unknown = (int)(addr & PA_FRAME_UNKNOWN);
        int64_t* p = (int64_t*)(addr & ~PA_FRAME_FLAGS);
        int64_t v = *p;
        if (!v) continue;
        *p = 0;
        if (unknown)
            pa_rc_dec_unknown(v);
        else
            pa_rc_dec((void*)(uintptr_t)v);
    }
}

void pa_frame_unwind_to_cfa(uintptr_t target_cfa) {
    int64_t released = 0;

    if (in_frame_release)
        panic_c("pa_frame_unwind_to_cfa: exception unwind during frame release (reentry)");
    in_frame_release = 1;

    /* Use <= rather than <: in phase 2 libgcc's _Unwind_GetCFA(ctx) reports
       the handler frame's call-site rsp (equal to its direct callee's frame
       CFA), not the handler frame's own DWARF CFA. Thus cfa <= target_cfa
       matches every frame strictly deeper than the handler frame. */
    while (pa_frame_top && pa_frame_top->cfa <= target_cfa) {
        PyAdamasFrame* f = pa_frame_top;
        pa_eh_release_frame_slots(f);
        /* Unlink only after every slot in the frame has been released. */
        pa_frame_top = f->prev;
        ++released;
    }

    in_frame_release = 0;
    (void)released;

    if (pa_frame_top && pa_frame_top->cfa <= target_cfa)
        panic_c("pa_frame_unwind_to_cfa: frame chain cfa not monotonic (incomplete release)");

#ifdef PA_PERSONALITY_TRACE
    ++pa_dbg_frame_release_calls;
    pa_dbg_frames_released += (int)released;
#endif
}

/* Only touch pa_frame_top for our own exception class; skip foreign ones. */
static void pa_eh_phase2_frame_release(uint64_t ex_class, uintptr_t target_cfa) {
    if (ex_class != PA_EH_EXC_CLASS) {
#ifdef PA_PERSONALITY_TRACE
        ++pa_dbg_frame_release_skipped;
#endif
        return;
    }
    /* Record handler_cfa here instead of truncating the captured traceback:
       a mismatching landing pad will rethrow, so only the final catcher's
       CFA applies. */
    if (pa_lang_gaps_rt && pa_eh_current) {
        PaEhExc* w = (PaEhExc*)pa_eh_current;
        if (w->magic == PA_EH_WRAPPER_MAGIC && w->exc)
            w->exc->handler_cfa = target_cfa;
    }
    pa_frame_unwind_to_cfa(target_cfa);
}

/* Registered via constructor so rt_personality.c can compile standalone. */
static void __attribute__((constructor)) pa_eh_install_personality_hook(void) {
    pa_personality_frame_hook = pa_eh_phase2_frame_release;
}

/* Entry points for generated code inside --zero-cost-exc try blocks.
   These reuse rt_exc.c construction helpers but dispatch through _Unwind
   instead of exc_longjmp (zero-cost frames have no setjmp handler). */

static _Noreturn void pa_eh_throw_or_exit(PyAdamasException* e) {
    int rc = pa_eh_throw(e);
    if (rc == PA_EH_UNCAUGHT) {
        exc_print_uncaught(pending_exc ? pending_exc : e);
        /* Release wrapper and exception before exit to keep LeakSanitizer clean. */
        pa_eh_done();
        pa_exc_clear();
        exit(1);
    }
    panic_c("pa_eh_throw: _Unwind_RaiseException internal error");
    exit(1); /* panic_c is not declared noreturn */
}

/* Prepares pending_exc and stores a borrowed copy in out_slot for same-frame
   direct jumps (pending_exc retains ownership). */
PyAdamasException* pa_eh_raise_prep(PyAdamasStr* type, PyAdamasStr* msg,
                                    PyAdamasException** out_slot) {
    PyAdamasException* e = pa_raise_prep(type, msg);
    *out_slot = e;
    return e;
}

_Noreturn void pa_eh_raise(PyAdamasStr* type, PyAdamasStr* msg) {
    PyAdamasException* slot = NULL;
    pa_eh_throw_or_exit(pa_eh_raise_prep(type, msg, &slot));
}

PyAdamasException* pa_eh_raise_prep_value(PyAdamasExcValue* v, PyAdamasExcValue* cause,
                                         PyAdamasException** out_slot) {
    PyAdamasException* e = pa_raise_value_from_prep(v, cause);
    *out_slot = e;
    return e;
}

_Noreturn void pa_eh_raise_value_from(PyAdamasExcValue* v, PyAdamasExcValue* cause) {
    PyAdamasException* slot = NULL;
    pa_eh_throw_or_exit(pa_eh_raise_prep_value(v, cause, &slot));
}

/* Keeps current_exc_inst populated for same-frame direct jumps. */
PyAdamasException* pa_eh_raise_prep_instance(void* inst, PyAdamasStr* type,
                                            PyAdamasException** out_slot) {
    PyAdamasException* e = pa_raise_instance_prep(inst, type);
    *out_slot = e;
    return e;
}

_Noreturn void pa_eh_reraise(void) {
    pa_exc_prepare_reraise();
    pa_eh_throw_or_exit(pending_exc);
}

_Noreturn void pa_eh_rethrow(void) {
    if (!pending_exc) panic_c("pa_eh_rethrow: no pending exception to rethrow");
    pa_eh_throw_or_exit(pending_exc);
}

/* Landing pad entry: unwound arrives in GR0 (%rax on x86-64). Restore
   globals and delete the wrapper immediately; payloads live in globals now. */
void pa_eh_land(void* unwound) {
    PyAdamasException* e = pa_eh_landing(unwound);
    if (!e) panic_c("pa_eh_land: foreign exception reached a PyAdamas landing pad (Z2 unsupported)");
    pa_eh_done();
}
