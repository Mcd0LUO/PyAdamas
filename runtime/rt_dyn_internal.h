#ifndef PA_RT_DYN_INTERNAL_H
#define PA_RT_DYN_INTERNAL_H

#include "rt_internal.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>

// Bound method closure layout:
//   +0 code = pa_dyn_boundm_tramp, +8 n_caps = 2,
//   +16 cell0 = [self], +24 cell1 = [impl, argc, flags].
// flags bits 6..7 encode method kind (0 normal, 1 static, 2 class, 3 property).
int64_t pa_dyn_boundm_tramp(int64_t, int64_t, int64_t, int64_t, int64_t, int64_t);

_Noreturn static void dyn_fail(const char* type, const char* fmt, ...) {
    char buf[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    pa_raise_c(type, buf);
    abort();
}

#endif
