// Shared slot encoding, dense row layout and string hash cache rules.
#ifndef PA_RT_DICT_LAYOUT_H
#define PA_RT_DICT_LAYOUT_H

#include "rt_internal.h"

/* 32-bit index slot encoding:
     bits  0..23: entry index + 1 (0 = empty)
     bits 24..31: hash tag (hash >> 56)
     0xFFFFFFFF : tombstone (cannot collide since max entry index + 1 < 0xFFFFFF) */
#define DICT_IDX_MASK 0xFFFFFFu
#define DICT_IDX_TOMB ((int32_t)-1)

static inline int32_t dict_idx_hash_tag(int64_t hash) {
    return (int32_t)((uint64_t)hash >> 56);
}
static inline int32_t dict_idx_make(int64_t hash, int64_t e) {
    return (int32_t)(((uint32_t)dict_idx_hash_tag(hash) << 24) | (uint32_t)(e + 1));
}
static inline int64_t dict_idx_entry(int32_t slot) {
    return (int64_t)((uint32_t)slot & DICT_IDX_MASK) - 1;
}
static inline int dict_idx_tag_eq(int32_t slot, int64_t hash) {
    return ((uint32_t)slot >> 24) == (uint32_t)dict_idx_hash_tag(hash);
}

/* Caller ensures the index has at least one empty slot. */
static inline int64_t dict_place_slot(PyAdamasDict* d, int64_t hash) {
    int64_t mask = d->icap - 1;
    int64_t i = (int64_t)((uint64_t)hash & (uint64_t)mask);
    int64_t tomb = -1;
    for (;;) {
        int32_t slot = d->index[i];
        if (!slot) return tomb >= 0 ? tomb : i;
        if (slot == DICT_IDX_TOMB && tomb < 0) tomb = i;
        i = (i + 1) & mask;
    }
}

/* Private insert-only maps do not expose ordered iteration or deletion.
   The index still stores entry numbers; the payload needs no prev/next. */
typedef struct { int64_t hash, key, val; } DenseEntry;
_Static_assert(sizeof(DenseEntry) == 24, "dense string map layout");

static inline DenseEntry* map_rows(PyAdamasDict* d) {
    return (DenseEntry*)d->entries;
}

/* short literals have zero at +16 and live in read-only storage.
   Recompute on that legacy miss; never write through an immortal pointer. */
static inline int64_t str_hash_miss(PyAdamasStr* s) {
    int64_t hv = pa_str_hash_bytes(s->data, s->len);
    if (((const PyAdamasRc*)s - 1)->rc != PYADAMAS_RC_IMMORTAL) s->chash = hv;
    return hv;
}

static inline int64_t dict_str_hash(PyAdamasStr* s) {
    return s->chash ? s->chash : str_hash_miss(s);
}

#endif
