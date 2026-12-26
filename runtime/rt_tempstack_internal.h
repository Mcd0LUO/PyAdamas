#ifndef RT_TEMPSTACK_INTERNAL_H
#define RT_TEMPSTACK_INTERNAL_H

#include "rt_internal.h"

#define rc_stats_on pa_rc_stats_on_fast

extern PA_MT_TLS int64_t stat_rc_temp;
extern PA_MT_TLS int64_t stat_rc_cleanup;
extern PA_MT_TLS int64_t stat_take_calls;
extern PA_MT_TLS int64_t stat_take_steps;

#endif
