// User __del__ hook called when RC drops to zero, before dtor.
// GC cycle collection does not call __del__; re-entrant __del__ calls are skipped.
// Raising inside __del__ aborts immediately (matching C++ std::terminate).
#include "rt_internal.h"

#include <stdio.h>

/* Non-zero while executing user __del__. Guards against re-entrant destructors and
   causes exc_longjmp to abort before unwinding (matching C++ std::terminate). */
int pa_in_user_del = 0;

/* Strong symbol 1 emitted by codegen when any class defines __del__; weak 0 otherwise. */
#if defined(_WIN32)
/* PE/COFF lacks GNU weak symbol semantics; keep a plain 0 symbol on Win64. */
int64_t pa_has_del_classes = 0;
#else
__attribute__((weak)) int64_t pa_has_del_classes = 0;
#endif

void pa_instance_call_del(void* p) {
    if (!p || pa_in_user_del) return;
    void (*fn)(void*) = (void (*)(void*))pa_instance_dunder_fn(p, 3);
    if (!fn) return;
    /* Do not catch/swallow exceptions here: clearing or unwinding during a destructor can
           UAF an in-flight exception. Set pa_in_user_del so exc_longjmp aborts before unwinding. */
    pa_in_user_del = 1;
    fn(p);
    pa_in_user_del = 0;
}
