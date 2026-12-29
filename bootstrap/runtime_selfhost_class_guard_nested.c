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
