/* stub_personality.c -- the "fake" personality routine used in step 1.
 *
 * Deliberately does not parse LSDA: the landing pad address is hardcoded (z1_step1_lp),
 * and it only checks whether _Unwind_GetIP falls inside z1_step1_fn to tell if the frame is its own.
 * It stays in the repo for comparison: once step 2 switches to the real pa_personality, behavior should match.
 */
#include <unwind.h>
#include <stdint.h>
#include <stdio.h>

extern char z1_step1_fn[];
extern char z1_step1_end[];
extern char z1_step1_lp[];

/* Observation points: driver asserts these counters to prove both phases are reached. */
volatile int z1_stub_calls;           /* total personality invocations */
volatile int z1_stub_search_calls;    /* _UA_SEARCH_PHASE calls */
volatile int z1_stub_cleanup_calls;   /* _UA_CLEANUP_PHASE calls */
volatile int z1_stub_handler_frame;   /* calls carrying _UA_HANDLER_FRAME */
volatile int z1_stub_found;           /* returns of HANDLER_FOUND */
volatile int z1_stub_installs;        /* returns of INSTALL_CONTEXT */

#ifndef Z1_TRACE_DEFAULT
#define Z1_TRACE_DEFAULT 0
#endif
volatile int z1_stub_trace = Z1_TRACE_DEFAULT;  /* 1 = log each call to stderr */

/* Must be non-static + used: .cfi_personality keeps only a symbol reference, and under -O2
   a static function not referenced by C code is dropped as dead code. */
__attribute__((used))
_Unwind_Reason_Code
z1_stub_personality(int version, _Unwind_Action actions,
                    _Unwind_Exception_Class ex_class,
                    struct _Unwind_Exception *exc,
                    struct _Unwind_Context *ctx)
{
    (void)version;
    (void)ex_class;
    uintptr_t ip = (uintptr_t)_Unwind_GetIP(ctx);

    ++z1_stub_calls;

    /* Only claim the frame when IP falls inside its own function body. The unwinder gives
       the return address after the call site, which for step 1 is always within [z1_step1_fn, z1_step1_end). */
    if (ip < (uintptr_t)z1_step1_fn || ip >= (uintptr_t)z1_step1_end) {
        if (z1_stub_trace)
            fprintf(stderr, "[stub] ip=%#lx 不在本帧 [%p,%p)，CONTINUE\n",
                    (unsigned long)ip, (void *)z1_step1_fn, (void *)z1_step1_end);
        return _URC_CONTINUE_UNWIND;
    }

    if (actions & _UA_SEARCH_PHASE) {
        ++z1_stub_search_calls;
        ++z1_stub_found;
        if (z1_stub_trace)
            fprintf(stderr, "[stub] SEARCH ip=%#lx -> HANDLER_FOUND\n", (unsigned long)ip);
        return _URC_HANDLER_FOUND;
    }

    ++z1_stub_cleanup_calls;
    if (actions & _UA_HANDLER_FRAME)
        ++z1_stub_handler_frame;
    if (z1_stub_trace)
        fprintf(stderr, "[stub] CLEANUP ip=%#lx actions=%#x handler_frame=%d -> INSTALL %p\n",
                (unsigned long)ip, (unsigned)actions,
                (actions & _UA_HANDLER_FRAME) ? 1 : 0, (void *)z1_step1_lp);

    /* Put the exception pointer into GR0 (x86-64 = %rax), then set IP to the hardcoded
       landing pad. Returning INSTALL_CONTEXT makes the unwinder jump there. */
    _Unwind_SetGR(ctx, 0, (uintptr_t)exc);
    _Unwind_SetIP(ctx, (uintptr_t)z1_step1_lp);
    ++z1_stub_installs;
    return _URC_INSTALL_CONTEXT;
}
