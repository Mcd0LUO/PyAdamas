#ifndef RT_CORE_INTERNAL_H
#define RT_CORE_INTERNAL_H

#include "rt_internal.h"

/* h->pad encodes owner M; shared objects set PA_PAD_SHARED_BASE | (owner_m & 0xF).
   Heap chains, young_buf, and per-M indices are separated by owner M, so even
   shared objects must route final release back to their owner M. */
#define PA_PAD_SHARED_BASE 0xF000u

void pa_str_fast_mode_init(void);
void rc_index_put_leaf(PyAdamasRc* h);

#endif
