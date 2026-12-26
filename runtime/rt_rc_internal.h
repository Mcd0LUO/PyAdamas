#ifndef RT_RC_INTERNAL_H
#define RT_RC_INTERNAL_H

#include "rt_internal.h"

#define rc_stats_on pa_rc_stats_on_fast

extern PA_MT_TLS int64_t stat_rc_inc;
extern PA_MT_TLS int64_t stat_rc_inc_unknown;
extern PA_MT_TLS int64_t stat_rc_dec;
extern PA_MT_TLS int64_t stat_rc_dec_unknown;
extern PA_MT_TLS int64_t stat_rc_temp;
extern PA_MT_TLS int64_t stat_rc_cleanup;
extern PA_MT_TLS int64_t stat_rc_free;
extern PA_MT_TLS int64_t stat_gc_runs;
extern PA_MT_TLS int64_t stat_gc_minor;
extern PA_MT_TLS int64_t stat_gc_major;
extern PA_MT_TLS int64_t stat_gc_freed;
extern PA_MT_TLS int64_t stat_gc_live;
extern PA_MT_TLS int64_t stat_take_calls;
extern PA_MT_TLS int64_t stat_take_steps;

#ifndef PYADAMAS_RC_DEL_CALLED
#define PYADAMAS_RC_DEL_CALLED 128
#endif
#define STR_SSO_OBJ_SIZE ((int64_t)sizeof(PyAdamasStr))
#ifndef gc_phase
#define gc_phase pa_gc_phase_fast
#endif

extern int pa_heap_per_m_fast;
extern int mstat_on;
extern int64_t mstat_free_n[16];
extern int64_t mstat_cross_n[16];
extern int rc_index_readonly;
extern PA_MT_TLS int rc_destroy_depth;
extern PA_MT_TLS PyAdamasRc** rc_trash;
extern PA_MT_TLS int64_t rc_trash_len;
extern PA_MT_TLS int64_t rc_trash_cap;

int mstat_slot(void);
int pa_rc_owner_m(const PyAdamasRc* h);
void pa_heap_route_free(PyAdamasRc* h);
void gc_phase_dec(PyAdamasRc* h, void* p);
void str_return_slot(PyAdamasRc* h);
void str_pool_put(PyAdamasRc* h);
void str_sso_free_fast(PyAdamasRc* h);
void list_inline_pool_put(PyAdamasRc* h);
void tuple_itup_pool_put(PyAdamasRc* h);
void list_inline4_pool_put(PyAdamasRc* h);
int inst_pool_put(PyAdamasRc* h);
void untracked_index_del(PyAdamasRc* h);
void float_box_pool_put(PyAdamasRc* h);
void list_pool_put(PyAdamasRc* h);
void dict_pool_put(PyAdamasRc* h);
void pa_dbg_free(PyAdamasRc* h);
#ifdef PYADAMAS_ALLOC_DEBUG
#define PA_DBG_FREE(h) pa_dbg_free(h)
#else
#define PA_DBG_FREE(h) free(h)
#endif

#endif
