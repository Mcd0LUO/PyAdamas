/* Nested container annotation guard closing runtime/rt_class_guard.c (3/3 exports). */
#include "rt_internal.h"
#include <stdint.h>

extern int64_t kernel_rt_dd_parse_all(const uint8_t* data, int64_t n, int64_t* buf);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

enum {
    PILOT_DD_ANY = 0, PILOT_DD_INT, PILOT_DD_STR, PILOT_DD_BYTES, PILOT_DD_FLOAT,
    PILOT_DD_BOOL, PILOT_DD_BIG, PILOT_DD_CLASS, PILOT_DD_LIST, PILOT_DD_DICT,
    PILOT_DD_NULLABLE
};

typedef struct {
    int64_t kind;
    int64_t cid;
    int64_t a;
    int64_t b;
} PilotDynDescNode;

static int pilot_dict_guard_mark_ok(PyAdamasDict* d, int64_t code, int is_key) {
    if (code != 1 && code != 3 && code != 6) return 0;
    if (is_key) {
        if (code == 3) {
            if (d->key_own != 0) return 0;
            return d->key_kind == 2 || (d->flags & DICT_F_KEYFLOAT) != 0;
        }
        if (code == 1) {
            if (d->key_own != 0) return 0;
            return (d->flags & DICT_F_KEYBOOL) != 0;
        }
        if (d->key_own != 1) return 0;
        return (d->flags & DICT_F_KEYBIG) != 0;
    }
    if (code == 3) {
        if (d->val_own != 0) return 0;
        return (d->flags & DICT_F_VALFLOAT) != 0;
    }
    if (code == 1) {
        if (d->val_own != 0) return 0;
        return (d->flags & DICT_F_VALBOOL) != 0;
    }
    if (d->val_own != 1) return 0;
    return (d->flags & DICT_F_VALBIG) != 0;
}

static void pilot_dyn_check_list_obj(void* p, const PilotDynDescNode* nodes, int64_t idx, int depth);
static void pilot_dyn_check_dict_obj(void* p, const PilotDynDescNode* nodes, int64_t idx, int depth);

static int pilot_dyn_word_type_is(int64_t w, int64_t code) {
    return pa_unknown_is_heap(w) && pa_any_type(w, PA_TAG_UNK) == code;
}

static void pilot_dyn_check_nullable(int64_t word, int64_t code) {
    if (pa_any_is_none(word)) return;
    if ((code != 2 && !pa_unknown_is_heap(word)) || pa_any_type(word, PA_TAG_UNK) != code)
        pa_raise_c("TypeError", "dynamic element does not match nullable annotation");
}

static void pilot_dyn_check_value_obj(int64_t word, const PilotDynDescNode* nodes,
                                      int64_t idx, int depth) {
    if (depth > 24)
        pa_raise_c("TypeError", "nested container annotation too deep");
    const PilotDynDescNode* d = &nodes[idx];
    switch (d->kind) {
        case PILOT_DD_ANY: return;
        case PILOT_DD_NULLABLE: pilot_dyn_check_nullable(word, d->cid); return;
        case PILOT_DD_INT:
            if (pa_unknown_is_heap(word) || pa_any_type(word, PA_TAG_UNK) != 2)
                pa_raise_c("TypeError", "dynamic list element does not match annotation");
            return;
        case PILOT_DD_STR:
        case PILOT_DD_BYTES: {
            int64_t code = d->kind == PILOT_DD_STR ? 4 : 5;
            if (!pilot_dyn_word_type_is(word, code))
                pa_raise_c("TypeError", "dynamic list element does not match annotation");
            return;
        }
        case PILOT_DD_FLOAT:
        case PILOT_DD_BOOL:
        case PILOT_DD_BIG:
            pa_raise_c("TypeError", "dynamic list element does not match annotation");
            return;
        case PILOT_DD_CLASS: {
            void* o = (void*)(uintptr_t)word;
            if (!o || !pa_is_instance_of(o, d->cid))
                pa_raise_c("TypeError", "dynamic list element is not an instance of the annotated class");
            return;
        }
        case PILOT_DD_LIST:
            pilot_dyn_check_list_obj((void*)(uintptr_t)word, nodes, idx, depth + 1);
            return;
        case PILOT_DD_DICT:
            pilot_dyn_check_dict_obj((void*)(uintptr_t)word, nodes, idx, depth + 1);
            return;
    }
}

static void pilot_dyn_check_dict_word(int64_t word, const PilotDynDescNode* nodes,
                                      int64_t idx, int depth) {
    const PilotDynDescNode* d = &nodes[idx];
    switch (d->kind) {
        case PILOT_DD_ANY: return;
        case PILOT_DD_NULLABLE: pilot_dyn_check_nullable(word, d->cid); return;
        case PILOT_DD_INT:
            if (pa_unknown_is_heap(word) || pa_any_type(word, PA_TAG_UNK) != 2)
                pa_raise_c("TypeError", "dynamic dict element does not match annotation");
            return;
        case PILOT_DD_STR:
        case PILOT_DD_BYTES: {
            int64_t code = d->kind == PILOT_DD_STR ? 4 : 5;
            if (!pilot_dyn_word_type_is(word, code))
                pa_raise_c("TypeError", "dynamic dict element does not match annotation");
            return;
        }
        case PILOT_DD_FLOAT:
        case PILOT_DD_BOOL:
        case PILOT_DD_BIG:
            pa_raise_c("TypeError", "dynamic dict elements require explicit conversion");
            return;
        case PILOT_DD_CLASS: {
            void* o = (void*)(uintptr_t)word;
            if (!o || !pa_is_instance_of(o, d->cid))
                pa_raise_c("TypeError", "dynamic dict element is not an instance of the annotated class");
            return;
        }
        case PILOT_DD_LIST:
            pilot_dyn_check_list_obj((void*)(uintptr_t)word, nodes, idx, depth + 1);
            return;
        case PILOT_DD_DICT:
            pilot_dyn_check_dict_obj((void*)(uintptr_t)word, nodes, idx, depth + 1);
            return;
    }
}

static void pilot_dyn_check_list_obj(void* p, const PilotDynDescNode* nodes,
                                     int64_t idx, int depth) {
    if (depth > 24)
        pa_raise_c("TypeError", "nested container annotation too deep");
    if (!p || !pa_unknown_is_heap((int64_t)(uintptr_t)p))
        pa_raise_c("TypeError", "dynamic value is not a list for the annotated container");
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (h->kind != PYADAMAS_RC_LIST)
        pa_raise_c("TypeError", "dynamic value is not a list for the annotated container");
    PyAdamasList* l = (PyAdamasList*)p;
    int64_t child = nodes[idx].a;
    const PilotDynDescNode* d = &nodes[child];
    switch (d->kind) {
        case PILOT_DD_ANY: return;
        case PILOT_DD_NULLABLE:
            if (l->len && (l->elem_kind == 4 || (d->cid != 2 && l->elem_kind == 0)))
                pa_raise_c("TypeError", "raw list requires nullable element conversion");
            for (int64_t i = 0; i < l->len; ++i)
                pilot_dyn_check_nullable(l->data[i], d->cid);
            return;
        case PILOT_DD_INT: {
            int k = (int)l->elem_kind;
            if (k == 4)
                pa_raise_c("TypeError", "raw float list requires element conversion");
            if (k == 0) return;
            if (k == 1) {
                for (int64_t i = 0; i < l->len; ++i) {
                    if (pa_any_type(l->data[i], PA_TAG_HEAP) != 2)
                        pa_raise_c("TypeError", "dynamic list element does not match annotation");
                }
                return;
            }
            for (int64_t i = 0; i < l->len; ++i) {
                int64_t w = l->data[i];
                if (pa_unknown_is_heap(w) || pa_any_type(w, PA_TAG_UNK) != 2)
                    pa_raise_c("TypeError", "dynamic list element does not match annotation");
            }
            return;
        }
        case PILOT_DD_STR:
        case PILOT_DD_BYTES: {
            int k = (int)l->elem_kind;
            int64_t code = d->kind == PILOT_DD_STR ? 4 : 5;
            if (k == 4)
                pa_raise_c("TypeError", "raw float list requires element conversion");
            if (k == 3 && l->len == 0) return;
            if (k != 1 && k != 2)
                pa_raise_c("TypeError", "dynamic list element does not match annotation");
            if (k == 1) {
                for (int64_t i = 0; i < l->len; ++i) {
                    if (pa_any_type(l->data[i], PA_TAG_HEAP) != code)
                        pa_raise_c("TypeError", "dynamic list element does not match annotation");
                }
                return;
            }
            for (int64_t i = 0; i < l->len; ++i) {
                if (!pilot_dyn_word_type_is(l->data[i], code))
                    pa_raise_c("TypeError", "dynamic list element does not match annotation");
            }
            return;
        }
        case PILOT_DD_CLASS: {
            for (int64_t i = 0; i < l->len; ++i) {
                void* e = (void*)(uintptr_t)l->data[i];
                if (!e || !pa_is_instance_of(e, d->cid))
                    pa_raise_c("TypeError", "dynamic list element is not an instance of the annotated class");
            }
            return;
        }
        case PILOT_DD_FLOAT:
            if (l->len == 0 || l->elem_kind == 4) return;
            pa_raise_c("TypeError", "dynamic list element does not match annotation");
            return;
        case PILOT_DD_BOOL:
            if (l->len == 0) return;
            if (l->elem_kind == 1 || l->elem_kind == 4)
                pa_raise_c("TypeError", "dynamic list element does not match annotation");
            return;
        case PILOT_DD_BIG:
            if (l->len == 0) return;
            if (l->elem_kind == 0 || l->elem_kind == 4)
                pa_raise_c("TypeError", "dynamic list element does not match annotation");
            return;
        case PILOT_DD_LIST:
        case PILOT_DD_DICT:
            if (l->elem_kind == 4)
                pa_raise_c("TypeError", "raw float list requires element conversion");
            if (l->elem_kind == 0)
                pa_raise_c("TypeError", "dynamic list element does not match annotation");
            for (int64_t i = 0; i < l->len; ++i)
                pilot_dyn_check_value_obj(l->data[i], nodes, child, depth + 1);
            return;
    }
}

static void pilot_dyn_check_dict_obj(void* p, const PilotDynDescNode* nodes,
                                     int64_t idx, int depth) {
    if (depth > 24)
        pa_raise_c("TypeError", "nested container annotation too deep");
    if (!p || !pa_unknown_is_heap((int64_t)(uintptr_t)p))
        pa_raise_c("TypeError", "dynamic value is not a dict for the annotated container");
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (h->kind != PYADAMAS_RC_DICT)
        pa_raise_c("TypeError", "dynamic value is not a dict for the annotated container");
    PyAdamasDict* d = (PyAdamasDict*)p;
    if (d->len == 0) return;
    int64_t ki = nodes[idx].a;
    int64_t vi = nodes[idx].b;
    const PilotDynDescNode* kd = &nodes[ki];
    const PilotDynDescNode* vd = &nodes[vi];
    if (kd->kind == PILOT_DD_FLOAT || kd->kind == PILOT_DD_BOOL || kd->kind == PILOT_DD_BIG) {
        int64_t code = kd->kind == PILOT_DD_FLOAT ? 3 : (kd->kind == PILOT_DD_BOOL ? 1 : 6);
        if (!pilot_dict_guard_mark_ok(d, code, 1))
            pa_raise_c("TypeError", "dynamic dict elements require explicit conversion");
    } else if (kd->kind != PILOT_DD_ANY) {
        if (d->packed_keys) {
            if (kd->kind != PILOT_DD_STR)
                pa_raise_c("TypeError", "dynamic dict element does not match annotation");
        } else if (!((kd->kind == PILOT_DD_INT && d->key_kind == 0) ||
                     (kd->kind == PILOT_DD_STR && d->key_kind == 1))) {
            for (int32_t i = 0; i < d->nent; ++i) {
                PyAdamasDictEntry* e = &d->entries[i];
                if (e->hash == 0) continue;
                pilot_dyn_check_dict_word(e->key, nodes, ki, depth + 1);
            }
        }
    }
    if (vd->kind == PILOT_DD_FLOAT || vd->kind == PILOT_DD_BOOL || vd->kind == PILOT_DD_BIG) {
        int64_t code = vd->kind == PILOT_DD_FLOAT ? 3 : (vd->kind == PILOT_DD_BOOL ? 1 : 6);
        if (!pilot_dict_guard_mark_ok(d, code, 0))
            pa_raise_c("TypeError", "dynamic dict elements require explicit conversion");
    } else if (vd->kind != PILOT_DD_ANY) {
        if (d->packed_keys) {
            if (!(vd->kind == PILOT_DD_INT && d->val_own == 0))
                pa_raise_c("TypeError", "dynamic dict element does not match annotation");
        } else if (vd->kind == PILOT_DD_INT && d->val_own == 0) {
            return;
        } else if (vd->kind == PILOT_DD_INT && d->val_own == 1) {
            pa_raise_c("TypeError", "dynamic dict element does not match annotation");
        } else {
            for (int32_t i = 0; i < d->nent; ++i) {
                PyAdamasDictEntry* e = &d->entries[i];
                if (e->hash == 0) continue;
                pilot_dyn_check_dict_word(e->val, nodes, vi, depth + 1);
            }
        }
    }
}

void pa_dyn_check_nested(void* v, PyAdamasStr* desc) {
    if (!desc || !desc->data || desc->len <= 0) return;
    int64_t buf[328];
    int64_t used = kernel_rt_dd_parse_all((const uint8_t*)desc->data, desc->len, buf);
    if (used <= 0)
        pa_raise_c("TypeError", "invalid nested container type descriptor");
    const PilotDynDescNode* nodes = (const PilotDynDescNode*)buf;
    const PilotDynDescNode* d = &nodes[0];
    if (d->kind == PILOT_DD_LIST) {
        pilot_dyn_check_list_obj(v, nodes, 0, 0);
        return;
    }
    if (d->kind == PILOT_DD_DICT) {
        pilot_dyn_check_dict_obj(v, nodes, 0, 0);
        return;
    }
    if (d->kind == PILOT_DD_CLASS) {
        if (!v || !pa_is_instance_of(v, d->cid))
            pa_raise_c("TypeError", "dynamic value is not an instance of the annotated class");
        return;
    }
    if (d->kind == PILOT_DD_ANY) return;
    pilot_dyn_check_value_obj((int64_t)(uintptr_t)v, nodes, 0, 0);
}
MARK(pa_dyn_check_nested);

/* --- Absorbed from retired runtime/rt_class_guard.c --- */
#define pa_dyn_check_nested original_pa_dyn_check_nested
// Annotation checks for dynamic values, including nested container descriptors.
#include "rt_internal.h"

void pa_dyn_check(void* v, int64_t kind, int64_t cid) {
    if (kind == 5 && cid == 2 && !pa_any_stats_on && v &&
        pa_unknown_is_heap((int64_t)(uintptr_t)v)) {
        PyAdamasRc* h = (PyAdamasRc*)v - 1;
        if (h->kind == PYADAMAS_RC_LIST) {
            PyAdamasList* l = (PyAdamasList*)v;
            if (l->elem_kind == 2) {
                int ok = 1;
                for (int64_t i = 0; i < l->len; ++i) {
                    if (l->data[i] < 0 || l->data[i] >= 65536) { ok = 0; break; }
                }
                if (ok) return;
            }
        }
    }
    if (kind == 1) {
        if (!v || !pa_isinstance(v, cid)) {
            pa_raise_c("TypeError", "dynamic value is not an instance of the annotated class");
        }
        return;
    }
    if (!v || !pa_unknown_is_heap((int64_t)(uintptr_t)v))
        pa_raise_c("TypeError", "dynamic value is not a list for the annotated container");
    PyAdamasRc* h = (PyAdamasRc*)v - 1;
    if (h->kind != PYADAMAS_RC_LIST)
        pa_raise_c("TypeError", "dynamic value is not a list for the annotated container");
    PyAdamasList* l = (PyAdamasList*)v;
    if (kind == 5) {
        if (cid == 3) {
            /* Raw double lists use elem_kind 4; reject untyped/boxed lists so pointers
               are never reinterpreted as IEEE-754 floats. */
            if (l->elem_kind == 4 || (l->elem_kind == 3 && l->len == 0)) return;
            pa_raise_c("TypeError", "dynamic list element does not match annotation");
        }
        /* Reject boxed floats/values when checking dynamic list against list[int]. */
        if (l->elem_kind == 4)
            pa_raise_c("TypeError", "raw float list requires element conversion");
        if (l->elem_kind == 0) return;
        if (l->elem_kind == 1) {
            /* Static heap lists (k==1) guarantee valid heap pointers (including immortal literals). */
            for (int64_t i = 0; i < l->len; ++i) {
                if (pa_any_type(l->data[i], PA_TAG_HEAP) != cid)
                    pa_raise_c("TypeError", "dynamic list element does not match annotation");
            }
            return;
        }
        for (int64_t i = 0; i < l->len; ++i) {
            int64_t word = l->data[i];
            if (pa_unknown_is_heap(word) || pa_any_type(word, PA_TAG_UNK) != cid)
                pa_raise_c("TypeError", "dynamic list element does not match annotation");
        }
        return;
    }
    if (kind == 6) {
        /* Validate element type codes for dynamic list -> typed heap list. */
        int k = (int)l->elem_kind;
        if (k == 4)
            pa_raise_c("TypeError", "raw float list requires element conversion");
        if (k == 3 && l->len == 0) return;
        if (k != 1 && k != 2)
            pa_raise_c("TypeError", "dynamic list element does not match annotation");
        if (k == 1) {
            for (int64_t i = 0; i < l->len; ++i) {
                if (pa_any_type(l->data[i], PA_TAG_HEAP) != cid)
                    pa_raise_c("TypeError", "dynamic list element does not match annotation");
            }
            return;
        }
        for (int64_t i = 0; i < l->len; ++i) {
            int64_t word = l->data[i];
            if (!pa_unknown_is_heap(word) || pa_any_type(word, PA_TAG_UNK) != cid)
                pa_raise_c("TypeError", "dynamic list element does not match annotation");
        }
        return;
    }
    if (kind == 2) {
        for (int64_t i = 0; i < l->len; ++i) {
            void* e = (void*)(uintptr_t)l->data[i];
            if (!e || !pa_isinstance(e, cid))
                pa_raise_c("TypeError", "dynamic list element is not an instance of the annotated class");
        }
        return;
    }
    if (kind == 3) {
        int k = (int)l->elem_kind;
        /* kind 3 = untyped empty list (compatible with any element domain); reject typed empties
           with mismatched domain or non-empty kind 3 lists. */
        if (k != 0 && k != 4 && !(k == 3 && l->len == 0))
            pa_raise_c("TypeError", "dynamic list element kind does not match the annotated scalar type");
        return;
    }
    if (kind == 4) {
        int k = (int)l->elem_kind;
        /* Same untyped-empty rule for list[class/str/container]; reject typed scalar domains. */
        if (k != 1 && !(k == 3 && l->len == 0))
            pa_raise_c("TypeError", "dynamic list element kind does not match the annotated heap type");
        return;
    }
}

static int dict_guard_mark_ok(PyAdamasDict* d, int64_t code, int is_key) {
    if (code != 1 && code != 3 && code != 6) return 0;
    if (is_key) {
        if (code == 3) {
            if (d->key_own != 0) return 0;
            return d->key_kind == 2 || (d->flags & DICT_F_KEYFLOAT) != 0;
        }
        if (code == 1) {
            if (d->key_own != 0) return 0;
            return (d->flags & DICT_F_KEYBOOL) != 0;
        }
        if (d->key_own != 1) return 0;
        return (d->flags & DICT_F_KEYBIG) != 0;
    }
    if (code == 3) {
        if (d->val_own != 0) return 0;
        return (d->flags & DICT_F_VALFLOAT) != 0;
    }
    if (code == 1) {
        if (d->val_own != 0) return 0;
        return (d->flags & DICT_F_VALBOOL) != 0;
    }
    if (d->val_own != 1) return 0;
    return (d->flags & DICT_F_VALBIG) != 0;
}

/* A low word cannot be a heap address or a NaN-boxed immediate. Keep the
   generic probes when collecting diagnostics, including their counters. */
static inline int dyn_dict_scalar_matches(int64_t word, int64_t cid) {
    if ((uint64_t)word < 65536 && !pa_any_stats_on) return cid == 2;
    return !pa_unknown_is_heap(word) && pa_any_type(word, PA_TAG_UNK) == cid;
}

static void dyn_dict_check_key(PyAdamasDict* d, int64_t kind, int64_t cid) {
    if (kind == 0 || d->len == 0) return;
    if (kind == 7) {
        if (!dict_guard_mark_ok(d, cid, 1))
            pa_raise_c("TypeError", "dynamic dict elements require explicit conversion");
        return;
    }
    if (kind == 6 && cid == 4) {
        if (d->key_kind == 1) return;
        if (!d->packed_keys && d->key_kind == 3) {
            for (int32_t i = 0; i < d->nent; ++i) {
                PyAdamasDictEntry* e = &d->entries[i];
                if (e->hash == 0) continue;
                if (!pa_unknown_is_heap(e->key) || pa_any_type(e->key, PA_TAG_UNK) != cid)
                    pa_raise_c("TypeError", "dynamic dict element does not match annotation");
            }
            return;
        }
        pa_raise_c("TypeError", "dynamic dict element does not match annotation");
    }
    if (kind == 5 && cid == 2) {
        if (d->key_kind == 0) return;
        if (!d->packed_keys && d->key_kind == 3) {
            for (int32_t i = 0; i < d->nent; ++i) {
                PyAdamasDictEntry* e = &d->entries[i];
                if (e->hash == 0) continue;
                if (!dyn_dict_scalar_matches(e->key, cid))
                    pa_raise_c("TypeError", "dynamic dict element does not match annotation");
            }
            return;
        }
        pa_raise_c("TypeError", "dynamic dict element does not match annotation");
    }
    if (d->packed_keys)
        pa_raise_c("TypeError", "dynamic dict element does not match annotation");
    for (int32_t i = 0; i < d->nent; ++i) {
        PyAdamasDictEntry* e = &d->entries[i];
        if (e->hash == 0) continue;
        if (kind == 2) {
            void* o = (void*)(uintptr_t)e->key;
            if (!o || !pa_isinstance(o, cid))
                pa_raise_c("TypeError", "dynamic dict element is not an instance of the annotated class");
        } else if (kind == 5) {
            if (!dyn_dict_scalar_matches(e->key, cid))
                pa_raise_c("TypeError", "dynamic dict element does not match annotation");
        } else if (kind == 6) {
            if (!pa_unknown_is_heap(e->key) || pa_any_type(e->key, PA_TAG_UNK) != cid)
                pa_raise_c("TypeError", "dynamic dict element does not match annotation");
        }
    }
}

static void dyn_dict_check_val(PyAdamasDict* d, int64_t kind, int64_t cid) {
    if (kind == 0 || d->len == 0) return;
    if (kind == 7) {
        if (!dict_guard_mark_ok(d, cid, 0))
            pa_raise_c("TypeError", "dynamic dict elements require explicit conversion");
        return;
    }
    if (d->packed_keys) {
        if (kind == 5 && d->val_own == 0) return;
        pa_raise_c("TypeError", "dynamic dict element does not match annotation");
    }
    if (kind == 5) {
        if (d->val_own == 0) return;
        if (d->val_own == 1)
            pa_raise_c("TypeError", "dynamic dict element does not match annotation");
        for (int32_t i = 0; i < d->nent; ++i) {
            PyAdamasDictEntry* e = &d->entries[i];
            if (e->hash == 0) continue;
            if (!dyn_dict_scalar_matches(e->val, cid))
                pa_raise_c("TypeError", "dynamic dict element does not match annotation");
        }
        return;
    }
    if (kind == 6) {
        if (d->val_own == 0)
            pa_raise_c("TypeError", "dynamic dict element does not match annotation");
        for (int32_t i = 0; i < d->nent; ++i) {
            PyAdamasDictEntry* e = &d->entries[i];
            if (e->hash == 0) continue;
            if (pa_unknown_is_heap(e->val)) {
                if (pa_any_type(e->val, PA_TAG_UNK) != cid)
                    pa_raise_c("TypeError", "dynamic dict element does not match annotation");
            } else if (d->val_own != 1) {
                pa_raise_c("TypeError", "dynamic dict element does not match annotation");
            }
        }
        return;
    }
    if (kind == 2) {
        for (int32_t i = 0; i < d->nent; ++i) {
            PyAdamasDictEntry* e = &d->entries[i];
            if (e->hash == 0) continue;
            void* o = (void*)(uintptr_t)e->val;
            if (!o || !pa_isinstance(o, cid))
                pa_raise_c("TypeError", "dynamic dict element is not an instance of the annotated class");
        }
    }
}

void pa_dyn_check_dict(void* v, int64_t kk, int64_t kc, int64_t vk, int64_t vc) {
    if (!v) return;
    PyAdamasDict* d = (PyAdamasDict*)v;
    if (kk == 5 && kc == 2 && vk == 5 && vc == 2 && !pa_any_stats_on &&
        !d->packed_keys && d->key_kind == 3 && d->val_own == 2 && d->len == d->nent) {
        int ok = 1;
        for (int32_t i = 0; i < d->nent; ++i) {
            const PyAdamasDictEntry* e = &d->entries[i];
            if (e->key < 0 || e->key >= 65536 || e->val < 0 || e->val >= 65536) {
                ok = 0;
                break;
            }
        }
        if (ok) return;
    }
    /* Prove both dynamic int views in one scan. Any high bit may denote a
       heap word or tag; defer to the ordered checks without caching across writes. */
    if (kk == 5 && kc == 2 && vk == 5 && vc == 2 && !pa_any_stats_on &&
        !d->packed_keys && d->key_kind == 3 && d->val_own == 2 && d->len == d->nent) {
        uint64_t bits = 0;
        for (int32_t i = 0; i < d->nent; ++i) {
            const PyAdamasDictEntry* e = &d->entries[i];
            bits |= (uint64_t)e->key | (uint64_t)e->val;
        }
        if (bits < 65536) return;
    }
    dyn_dict_check_key(d, kk, kc);
    dyn_dict_check_val(d, vk, vc);
}

/* Recursively validate nested container descriptors (i/s/b/f/o/g/I/O/F/?/c<id>;/l<e>/d<k><v>)
   before entering static views; leave original object untouched on TypeError. */
enum {
    PA_DD_ANY = 0, PA_DD_INT, PA_DD_STR, PA_DD_BYTES, PA_DD_FLOAT,
    PA_DD_BOOL, PA_DD_BIG, PA_DD_CLASS, PA_DD_LIST, PA_DD_DICT, PA_DD_NULLABLE
};

typedef struct {
    int kind;
    int64_t cid;
    int a;
    int b;
} PaDynDescNode;

#define PA_DYN_DESC_MAX 64

static int dyn_desc_parse(const char** cur, const char* end,
                          PaDynDescNode* nodes, int* used) {
    if (*cur >= end || *used >= PA_DYN_DESC_MAX) return -1;
    int idx = (*used)++;
    nodes[idx].kind = PA_DD_ANY;
    nodes[idx].cid = 0;
    nodes[idx].a = -1;
    nodes[idx].b = -1;
    char c = *(*cur)++;
    if (c == '?') return idx;
    if (c == 'I' || c == 'O' || c == 'F') {
        nodes[idx].kind = PA_DD_NULLABLE;
        nodes[idx].cid = c == 'I' ? 2 : c == 'O' ? 1 : 3;
        return idx;
    }
    if (c == 'i') { nodes[idx].kind = PA_DD_INT; return idx; }
    if (c == 's') { nodes[idx].kind = PA_DD_STR; return idx; }
    if (c == 'b') { nodes[idx].kind = PA_DD_BYTES; return idx; }
    if (c == 'f') { nodes[idx].kind = PA_DD_FLOAT; return idx; }
    if (c == 'o') { nodes[idx].kind = PA_DD_BOOL; return idx; }
    if (c == 'g') { nodes[idx].kind = PA_DD_BIG; return idx; }
    if (c == 'c') {
        int neg = 0;
        if (*cur < end && **cur == '-') { neg = 1; ++*cur; }
        uint64_t u = 0;
        int digits = 0;
        while (*cur < end && **cur >= '0' && **cur <= '9') {
            u = u * 10u + (uint64_t)(**cur - '0');
            ++*cur;
            ++digits;
        }
        if (!digits || *cur >= end || **cur != ';') return -1;
        ++*cur;
        nodes[idx].kind = PA_DD_CLASS;
        nodes[idx].cid = neg ? (int64_t)(~u + 1u) : (int64_t)u;
        return idx;
    }
    if (c == 'l') {
        int ch = dyn_desc_parse(cur, end, nodes, used);
        if (ch < 0) return -1;
        nodes[idx].kind = PA_DD_LIST;
        nodes[idx].a = ch;
        return idx;
    }
    if (c == 'd') {
        int k = dyn_desc_parse(cur, end, nodes, used);
        if (k < 0) return -1;
        int v = dyn_desc_parse(cur, end, nodes, used);
        if (v < 0) return -1;
        nodes[idx].kind = PA_DD_DICT;
        nodes[idx].a = k;
        nodes[idx].b = v;
        return idx;
    }
    return -1;
}

static void dyn_check_list_obj(void* p, const PaDynDescNode* nodes, int idx, int depth);
static void dyn_check_dict_obj(void* p, const PaDynDescNode* nodes, int idx, int depth);

static int dyn_word_type_is(int64_t w, int64_t code) {
    return pa_unknown_is_heap(w) && pa_any_type(w, PA_TAG_UNK) == code;
}

static void dyn_check_nullable(int64_t word, int64_t code) {
    if (pa_any_is_none(word)) return;
    /* A typed view cannot assume ownership of an immediate as a heap box. */
    if ((code != 2 && !pa_unknown_is_heap(word)) || pa_any_type(word, PA_TAG_UNK) != code)
        pa_raise_c("TypeError", "dynamic element does not match nullable annotation");
}

static void dyn_check_value_obj(int64_t word, const PaDynDescNode* nodes, int idx, int depth) {
    if (depth > 24)
        pa_raise_c("TypeError", "nested container annotation too deep");
    const PaDynDescNode* d = &nodes[idx];
    switch (d->kind) {
        case PA_DD_ANY: return;
        case PA_DD_NULLABLE: dyn_check_nullable(word, d->cid); return;
        case PA_DD_INT:
            if (pa_unknown_is_heap(word) || pa_any_type(word, PA_TAG_UNK) != 2)
                pa_raise_c("TypeError", "dynamic list element does not match annotation");
            return;
        case PA_DD_STR:
        case PA_DD_BYTES: {
            int64_t code = d->kind == PA_DD_STR ? 4 : 5;
            if (!dyn_word_type_is(word, code))
                pa_raise_c("TypeError", "dynamic list element does not match annotation");
            return;
        }
        case PA_DD_FLOAT:
        case PA_DD_BOOL:
        case PA_DD_BIG:
            pa_raise_c("TypeError", "dynamic list element does not match annotation");
            return;
        case PA_DD_CLASS: {
            void* o = (void*)(uintptr_t)word;
            if (!o || !pa_is_instance_of(o, d->cid))
                pa_raise_c("TypeError", "dynamic list element is not an instance of the annotated class");
            return;
        }
        case PA_DD_LIST:
            dyn_check_list_obj((void*)(uintptr_t)word, nodes, idx, depth + 1);
            return;
        case PA_DD_DICT:
            dyn_check_dict_obj((void*)(uintptr_t)word, nodes, idx, depth + 1);
            return;
    }
}

static void dyn_check_dict_word(int64_t word, const PaDynDescNode* nodes, int idx, int depth) {
    const PaDynDescNode* d = &nodes[idx];
    switch (d->kind) {
        case PA_DD_ANY: return;
        case PA_DD_NULLABLE: dyn_check_nullable(word, d->cid); return;
        case PA_DD_INT:
            if (pa_unknown_is_heap(word) || pa_any_type(word, PA_TAG_UNK) != 2)
                pa_raise_c("TypeError", "dynamic dict element does not match annotation");
            return;
        case PA_DD_STR:
        case PA_DD_BYTES: {
            int64_t code = d->kind == PA_DD_STR ? 4 : 5;
            if (!dyn_word_type_is(word, code))
                pa_raise_c("TypeError", "dynamic dict element does not match annotation");
            return;
        }
        case PA_DD_FLOAT:
        case PA_DD_BOOL:
        case PA_DD_BIG:
            pa_raise_c("TypeError", "dynamic dict elements require explicit conversion");
            return;
        case PA_DD_CLASS: {
            void* o = (void*)(uintptr_t)word;
            if (!o || !pa_is_instance_of(o, d->cid))
                pa_raise_c("TypeError", "dynamic dict element is not an instance of the annotated class");
            return;
        }
        case PA_DD_LIST:
            dyn_check_list_obj((void*)(uintptr_t)word, nodes, idx, depth + 1);
            return;
        case PA_DD_DICT:
            dyn_check_dict_obj((void*)(uintptr_t)word, nodes, idx, depth + 1);
            return;
    }
}

static void dyn_check_list_obj(void* p, const PaDynDescNode* nodes, int idx, int depth) {
    if (depth > 24)
        pa_raise_c("TypeError", "nested container annotation too deep");
    if (!p || !pa_unknown_is_heap((int64_t)(uintptr_t)p))
        pa_raise_c("TypeError", "dynamic value is not a list for the annotated container");
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (h->kind != PYADAMAS_RC_LIST)
        pa_raise_c("TypeError", "dynamic value is not a list for the annotated container");
    PyAdamasList* l = (PyAdamasList*)p;
    int child = nodes[idx].a;
    const PaDynDescNode* d = &nodes[child];
    switch (d->kind) {
        case PA_DD_ANY: return;
        case PA_DD_NULLABLE:
            if (l->len && (l->elem_kind == 4 || (d->cid != 2 && l->elem_kind == 0)))
                pa_raise_c("TypeError", "raw list requires nullable element conversion");
            for (int64_t i = 0; i < l->len; ++i)
                dyn_check_nullable(l->data[i], d->cid);
            return;
        case PA_DD_INT: {
            int k = (int)l->elem_kind;
            if (k == 4)
                pa_raise_c("TypeError", "raw float list requires element conversion");
            if (k == 0) return;
            if (k == 1) {
                for (int64_t i = 0; i < l->len; ++i) {
                    if (pa_any_type(l->data[i], PA_TAG_HEAP) != 2)
                        pa_raise_c("TypeError", "dynamic list element does not match annotation");
                }
                return;
            }
            for (int64_t i = 0; i < l->len; ++i) {
                int64_t w = l->data[i];
                if (pa_unknown_is_heap(w) || pa_any_type(w, PA_TAG_UNK) != 2)
                    pa_raise_c("TypeError", "dynamic list element does not match annotation");
            }
            return;
        }
        case PA_DD_STR:
        case PA_DD_BYTES: {
            int k = (int)l->elem_kind;
            int64_t code = d->kind == PA_DD_STR ? 4 : 5;
            if (k == 4)
                pa_raise_c("TypeError", "raw float list requires element conversion");
            if (k == 3 && l->len == 0) return;
            if (k != 1 && k != 2)
                pa_raise_c("TypeError", "dynamic list element does not match annotation");
            if (k == 1) {
                for (int64_t i = 0; i < l->len; ++i) {
                    if (pa_any_type(l->data[i], PA_TAG_HEAP) != code)
                        pa_raise_c("TypeError", "dynamic list element does not match annotation");
                }
                return;
            }
            for (int64_t i = 0; i < l->len; ++i) {
                if (!dyn_word_type_is(l->data[i], code))
                    pa_raise_c("TypeError", "dynamic list element does not match annotation");
            }
            return;
        }
        case PA_DD_CLASS: {
            for (int64_t i = 0; i < l->len; ++i) {
                void* e = (void*)(uintptr_t)l->data[i];
                if (!e || !pa_is_instance_of(e, d->cid))
                    pa_raise_c("TypeError", "dynamic list element is not an instance of the annotated class");
            }
            return;
        }
        case PA_DD_FLOAT:
            if (l->len == 0) return;
            if (l->elem_kind == 4) return;
            pa_raise_c("TypeError", "dynamic list element does not match annotation");
            return;
        case PA_DD_BOOL: {
            int k = (int)l->elem_kind;
            if (l->len == 0) return;
            if (k == 1 || k == 4)
                pa_raise_c("TypeError", "dynamic list element does not match annotation");
            return;
        }
        case PA_DD_BIG: {
            int k = (int)l->elem_kind;
            if (l->len == 0) return;
            if (k == 0 || k == 4)
                pa_raise_c("TypeError", "dynamic list element does not match annotation");
            return;
        }
        case PA_DD_LIST:
        case PA_DD_DICT: {
            int k = (int)l->elem_kind;
            if (k == 4)
                pa_raise_c("TypeError", "raw float list requires element conversion");
            if (k == 0)
                pa_raise_c("TypeError", "dynamic list element does not match annotation");
            for (int64_t i = 0; i < l->len; ++i)
                dyn_check_value_obj(l->data[i], nodes, child, depth + 1);
            return;
        }
    }
}

static void dyn_check_dict_obj(void* p, const PaDynDescNode* nodes, int idx, int depth) {
    if (depth > 24)
        pa_raise_c("TypeError", "nested container annotation too deep");
    if (!p || !pa_unknown_is_heap((int64_t)(uintptr_t)p))
        pa_raise_c("TypeError", "dynamic value is not a dict for the annotated container");
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (h->kind != PYADAMAS_RC_DICT)
        pa_raise_c("TypeError", "dynamic value is not a dict for the annotated container");
    PyAdamasDict* d = (PyAdamasDict*)p;
    if (d->len == 0) return;
    int ki = nodes[idx].a;
    int vi = nodes[idx].b;
    const PaDynDescNode* kd = &nodes[ki];
    const PaDynDescNode* vd = &nodes[vi];
    if (kd->kind == PA_DD_FLOAT || kd->kind == PA_DD_BOOL || kd->kind == PA_DD_BIG) {
        int64_t code = kd->kind == PA_DD_FLOAT ? 3 : (kd->kind == PA_DD_BOOL ? 1 : 6);
        if (!dict_guard_mark_ok(d, code, 1))
            pa_raise_c("TypeError", "dynamic dict elements require explicit conversion");
    } else if (kd->kind != PA_DD_ANY) {
        if (d->packed_keys) {
            if (kd->kind != PA_DD_STR)
                pa_raise_c("TypeError", "dynamic dict element does not match annotation");
        } else if (!((kd->kind == PA_DD_INT && d->key_kind == 0) ||
                     (kd->kind == PA_DD_STR && d->key_kind == 1))) {
            for (int32_t i = 0; i < d->nent; ++i) {
                PyAdamasDictEntry* e = &d->entries[i];
                if (e->hash == 0) continue;
                dyn_check_dict_word(e->key, nodes, ki, depth + 1);
            }
        }
    }
    if (vd->kind == PA_DD_FLOAT || vd->kind == PA_DD_BOOL || vd->kind == PA_DD_BIG) {
        int64_t code = vd->kind == PA_DD_FLOAT ? 3 : (vd->kind == PA_DD_BOOL ? 1 : 6);
        if (!dict_guard_mark_ok(d, code, 0))
            pa_raise_c("TypeError", "dynamic dict elements require explicit conversion");
    } else if (vd->kind != PA_DD_ANY) {
        if (d->packed_keys) {
            if (!(vd->kind == PA_DD_INT && d->val_own == 0))
                pa_raise_c("TypeError", "dynamic dict element does not match annotation");
        } else if (vd->kind == PA_DD_INT && d->val_own == 0) {
            return;
        } else if (vd->kind == PA_DD_INT && d->val_own == 1) {
            pa_raise_c("TypeError", "dynamic dict element does not match annotation");
        } else {
            for (int32_t i = 0; i < d->nent; ++i) {
                PyAdamasDictEntry* e = &d->entries[i];
                if (e->hash == 0) continue;
                dyn_check_dict_word(e->val, nodes, vi, depth + 1);
            }
        }
    }
}

void pa_dyn_check_nested(void* v, PyAdamasStr* desc) {
    if (!desc || !desc->data || desc->len <= 0) return;
    PaDynDescNode nodes[PA_DYN_DESC_MAX];
    int used = 0;
    const char* p = desc->data;
    const char* end = desc->data + desc->len;
    int root = dyn_desc_parse(&p, end, nodes, &used);
    if (root < 0 || p != end)
        pa_raise_c("TypeError", "invalid nested container type descriptor");
    const PaDynDescNode* d = &nodes[root];
    if (d->kind == PA_DD_LIST) {
        dyn_check_list_obj(v, nodes, root, 0);
        return;
    }
    if (d->kind == PA_DD_DICT) {
        dyn_check_dict_obj(v, nodes, root, 0);
        return;
    }
    if (d->kind == PA_DD_CLASS) {
        if (!v || !pa_is_instance_of(v, d->cid))
            pa_raise_c("TypeError", "dynamic value is not an instance of the annotated class");
        return;
    }
    if (d->kind == PA_DD_ANY) return;
    dyn_check_value_obj((int64_t)(uintptr_t)v, nodes, root, 0);
}

#undef pa_dyn_check_nested
MARK(pa_dyn_check);
MARK(pa_dyn_check_dict);
