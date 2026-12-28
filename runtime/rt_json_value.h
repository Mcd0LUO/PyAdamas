#ifndef PA_RT_JSON_VALUE_H
#define PA_RT_JSON_VALUE_H

#include "rt_internal.h"

/* Dynamic JSON (json.parse / json.stringify / json.* helpers).
   null and bool are boxed (PYADAMAS_RC_JSONNULL / JSONBOOL) so they remain
   distinguishable from raw 0/1 ints inside untagged unknown containers. */

enum {
    JC_NONHEAP = 0,
    JC_NULL,
    JC_BOOL,
    JC_STR,
    JC_FLOAT,
    JC_LIST,
    JC_DICT,
    JC_BIG,
    JC_INTBOX,
    JC_OTHER,
};

static inline int json_classify(int64_t v) {
    if (!pa_unknown_is_heap(v)) return JC_NONHEAP;
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    switch (h->kind) {
        case PYADAMAS_RC_JSONNULL: return JC_NULL;
        case PYADAMAS_RC_JSONBOOL: return JC_BOOL;
        case PYADAMAS_RC_STR: return JC_STR;
        case PYADAMAS_RC_CPYFLOAT: return JC_FLOAT;
        case PYADAMAS_RC_LIST: return JC_LIST;
        case PYADAMAS_RC_DICT: return JC_DICT;
        case PYADAMAS_RC_BIGINT: return JC_BIG;
        case PYADAMAS_RC_ANYINT: return JC_INTBOX;
        default: return JC_OTHER;
    }
}

static inline int64_t json_null_new(void) { return pa_dyn_none(); }

static inline int64_t json_bool_new(int64_t v) {
    return pa_dyn_bool(v != 0);
}

static inline int64_t json_bool_payload(int64_t v) { return *(int64_t*)(uintptr_t)v; }

#endif
