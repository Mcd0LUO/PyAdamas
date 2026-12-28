#pragma once
#include "rt_internal.h"

/* Capacity rounding allowance shared by list allocation and sort overflow checks. */
#define PA_HUGE_MIN_BYTES ((int64_t)2 * 1024 * 1024)

/* Decode float bit pattern via memcpy to avoid strict-aliasing violations. */
static inline double f64_of(int64_t v) {
    double d;
    memcpy(&d, &v, sizeof d);
    return d;
}
