// Private capture layout shared by the regex cursor and Match accessors.
#ifndef PYADAMAS_RT_RE_MATCH_H
#define PYADAMAS_RT_RE_MATCH_H

#include "rt_internal.h"

typedef struct {
    char* name;
    int group;
} ReName;

// Cursor views borrow these fields; heap matches retain text and own caps and names.
typedef struct PyAdamasMatch {
    PyAdamasStr* text;
    int64_t ngroups;
    int64_t* caps;
    ReName* names;
    int nnames;
} PyAdamasMatch;

/* One trailing word records the most recently closed capture, not the largest index. */
static inline int64_t capture_words(int64_t ngroups) { return 2 * (ngroups + 1) + 1; }

#endif
