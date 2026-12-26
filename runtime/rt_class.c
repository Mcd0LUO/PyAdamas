#include "rt_internal.h"


/* Instance = [vtable][field0][field1]...; zero-initialized so unset fields are None/0/False.
   Codegen writes the vtable pointer and generates dtor for heap fields. */
void* pa_obj_new(int64_t size, void (*dtor)(void*), void (*release)(void*)) {
    if (size < 8) panic_c("object size too small");
    return rc_alloc(size, dtor, release, PYADAMAS_RC_INSTANCE);
}

/* Value struct: C-layout scalar payload behind RC header (distinct RC kind, no dtor/release). */
void* pa_struct_new(int64_t size) {
    if (size < 1) panic_c("struct size must be positive");
    return rc_alloc(size, NULL, NULL, PYADAMAS_RC_STRUCT);
}

void* pa_struct_copy(void* src, int64_t size) {
    void* dst = pa_struct_new(size);
    memcpy(dst, src, (size_t)size);
    return dst;
}

/* Runtime class check (safe on arbitrary unknown words via registry probe).
   10-word metadata before vtable: MRO table, cid, vtable, own_slots, qualname,
   dict_off, dunder_table, cross-module class id, dtor, gcrel. */
static const int64_t* inst_vtable(void* obj) {
    if (!obj) return NULL;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return NULL;
    if (h->kind != PYADAMAS_RC_INSTANCE) return NULL;
    return *(int64_t**)obj;
}

void pa_dyn_check(void* v, int64_t kind, int64_t cid) {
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
                if (pa_unknown_is_heap(e->key) || pa_any_type(e->key, PA_TAG_UNK) != cid)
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
            if (pa_unknown_is_heap(e->key) || pa_any_type(e->key, PA_TAG_UNK) != cid)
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
            if (pa_unknown_is_heap(e->val) || pa_any_type(e->val, PA_TAG_UNK) != cid)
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
    dyn_dict_check_key(d, kk, kc);
    dyn_dict_check_val(d, vk, vc);
}

/* Recursively validate nested container descriptors (i/s/b/f/o/g/?/c<id>;/l<e>/d<k><v>)
   before entering static views; leave original object untouched on TypeError. */
enum {
    PA_DD_ANY = 0, PA_DD_INT, PA_DD_STR, PA_DD_BYTES, PA_DD_FLOAT,
    PA_DD_BOOL, PA_DD_BIG, PA_DD_CLASS, PA_DD_LIST, PA_DD_DICT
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

static void dyn_check_value_obj(int64_t word, const PaDynDescNode* nodes, int idx, int depth) {
    if (depth > 24)
        pa_raise_c("TypeError", "nested container annotation too deep");
    const PaDynDescNode* d = &nodes[idx];
    switch (d->kind) {
        case PA_DD_ANY: return;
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

int64_t pa_isinstance(void* obj, int64_t class_id) {
    const int64_t* vt = inst_vtable(obj);
    if (!vt) return 0;
    const int64_t* meta = vt - 10;
    const int64_t* mro = (const int64_t*)(uintptr_t)meta[0];
    if (!mro) return 0;
    int64_t n = mro[0];
    for (int64_t i = 1; i <= n; ++i) {
        const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
        if (m && m[1] == class_id) return 1;
    }
    return 0;
}


/* Unknown-domain dunder dispatch: meta[7] -> [__eq__, __lt__, __hash__, __del__, __str__, __repr__]. */
void* pa_instance_dunder_fn(void* obj, int64_t which) {
    const int64_t* vt = inst_vtable(obj);
    if (!vt || which < 0 || which > 5) return NULL;  /* 3=__del__ 4=__str__ 5=__repr__ */
    const int64_t* tab = (const int64_t*)(uintptr_t)(vt - 10)[6];
    if (!tab) return NULL;
    int64_t slot = tab[which];
    if (slot < 0) return NULL;
    return (void*)(uintptr_t)vt[slot];
}

/* Return owned __repr__ (prefer_repr=1) or __str__/__repr__ (0), or NULL for default <Name object>. */
PyAdamasStr* pa_instance_str(void* obj, int64_t prefer_repr) {
    void* fn = pa_instance_dunder_fn(obj, prefer_repr ? 5 : 4);
    if (fn) return ((PyAdamasStr* (*)(void*))fn)(obj);
    if (!prefer_repr) {
        fn = pa_instance_dunder_fn(obj, 5);
        if (fn) return ((PyAdamasStr* (*)(void*))fn)(obj);
    }
    return NULL;
}

/* Unknown-domain instance truthiness: __bool__, then __len__ != 0, else True. */
int64_t pa_instance_truth(void* obj) {
    void* fn = pa_dyn_lookup(obj, "__bool__");
    if (fn) return ((int64_t (*)(void*))fn)(obj) != 0;
    fn = pa_dyn_lookup(obj, "__len__");
    if (fn) return ((int64_t (*)(void*))fn)(obj) > 0;  /* matches static Cmp Gt 0 */
    return 1;
}

/* Default <Name object> using the final segment of the qualified name. */
PyAdamasStr* pa_instance_default_str(void* obj) {
    const int64_t* vt = inst_vtable(obj);
    const char* cn = vt ? (const char*)(uintptr_t)(vt - 10)[4] : NULL;
    const char* nm = (cn && *cn) ? cn : "object";
    if (cn) {
        const char* dot = strrchr(cn, '.');
        if (dot && dot[1]) nm = dot + 1;
    }
    char buf[192];
    int n = snprintf(buf, sizeof buf, "<%s object>", nm);
    if (n < 0) n = 0;
    if (n >= (int)sizeof buf) n = (int)sizeof buf - 1;
    return str_new(buf, n);
}

/* Return runtime class id (meta[1]), or -1 if not a class instance. */
int64_t pa_obj_class_id(void* obj) {
    const int64_t* vt = inst_vtable(obj);
    if (!vt) return -1;
    return (vt - 10)[1];   /* meta[1] is cid */
}


/* Cross-module class identity check via FNV-1a 64 hash of qualname (meta[8]). */
int64_t pa_is_instance_of(void* obj, int64_t cid) {
    if (!cid) return 0;
    const int64_t* vt = inst_vtable(obj);
    if (!vt) return 0;
    const int64_t* mro = (const int64_t*)(uintptr_t)(vt - 10)[0];
    if (!mro) return 0;
    int64_t n = mro[0];
    for (int64_t i = 1; i <= n; ++i) {
        const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
        if (m && m[7] == cid) return 1;
    }
    return 0;
}
/* Match cross-module class by qualified name (cids are module-local). */
int64_t pa_is_named_class(void* obj, PyAdamasStr* qualname) {
    if (!qualname) return 0;
    const int64_t* vt = inst_vtable(obj);
    if (!vt) return 0;
    const int64_t* meta = vt - 10;
    const int64_t* mro = (const int64_t*)(uintptr_t)meta[0];
    if (!mro) return 0;
    int64_t n = mro[0];
    for (int64_t i = 1; i <= n; ++i) {
        const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
        const char* cn = m ? (const char*)(uintptr_t)m[4] : NULL;
        if (!cn) continue;
        size_t l = strlen(cn);
        if (l == (size_t)qualname->len &&
            memcmp(cn, qualname->data, l) == 0)
            return 1;
    }
    return 0;
}


static PyAdamasClass* as_class(void* p) {
    if (!p) return NULL;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (!rc_index_has(h)) return NULL;
    PyAdamasClass* c = (PyAdamasClass*)p;
    return c->magic == PYADAMAS_CLASS_MAGIC ? c : NULL;
}

void class_destroy(void* p) {
    PyAdamasClass* c = (PyAdamasClass*)p;
    if (c->name) pa_rc_dec(c->name);
}

/* Release name string on GC shutdown (indexed leaf strings are not on the GC heap chain). */
void class_gc_release(void* p) {
    PyAdamasClass* c = (PyAdamasClass*)p;
    if (c->name) pa_gc_unref_child(c->name);
}

void* pa_class_new(int64_t cid, int64_t ctor, int64_t* vtable, PyAdamasStr* name) {
    PyAdamasClass* c = (PyAdamasClass*)rc_alloc((int64_t)sizeof(PyAdamasClass),
                                                class_destroy, class_gc_release,
                                                PYADAMAS_RC_OBJ_CLASS);
    c->magic = PYADAMAS_CLASS_MAGIC;
    c->cid = cid;
    c->ctor = ctor;
    c->vtable = vtable;
    c->name = name;  /* takes caller ref */
    return c;
}

int64_t pa_class_cid(void* cls) {
    PyAdamasClass* c = as_class(cls);
    return c ? c->cid : -1;
}

int64_t pa_class_ctor(void* cls) {
    PyAdamasClass* c = as_class(cls);
    return c ? c->ctor : 0;
}

void* pa_class_method(void* cls, int64_t slot) {
    PyAdamasClass* c = as_class(cls);
    if (!c || !c->vtable || slot < 0) return NULL;
    return (void*)(uintptr_t)c->vtable[slot];
}

/* Mapping from class id (cid) to class name.
   @classmethod receivers arrive as either a small integer cid (direct static
   calls) or a heap class-object pointer (dynamic dispatch). Values >= 64KB
   are treated as heap pointers; smaller values index g_cid_names. Entries hold
   an owning reference released by pa_gc_shutdown. */
static PyAdamasStr** g_cid_names = NULL;
static int64_t g_cid_names_cap = 0;

void pa_class_register_name(int64_t cid, PyAdamasStr* name) {
    if (cid < 0 || !name) return;
    if (cid >= g_cid_names_cap) {
        int64_t cap = g_cid_names_cap ? g_cid_names_cap : 8;
        while (cap <= cid) cap <<= 1;
        PyAdamasStr** p = (PyAdamasStr**)realloc(g_cid_names, sizeof(PyAdamasStr*) * (size_t)cap);
        if (!p) return;
        g_cid_names = p;
        for (int64_t i = g_cid_names_cap; i < cap; ++i) g_cid_names[i] = NULL;
        g_cid_names_cap = cap;
    }
    if (!g_cid_names[cid]) {
        pa_rc_inc(name);
        g_cid_names[cid] = name;
    }
}

PyAdamasStr* pa_instance_type_name(int64_t v) {
    if (!v || !pa_unknown_is_heap(v)) return NULL;
    const int64_t* vt = inst_vtable((void*)(uintptr_t)v);
    if (!vt) return NULL;
    const int64_t* meta = vt - 10;
    const int64_t* mro = (const int64_t*)(uintptr_t)meta[0];
    if (!mro || mro[0] < 1) return NULL;
    const int64_t* m = (const int64_t*)(uintptr_t)mro[1];
    const char* cn = m ? (const char*)(uintptr_t)m[4] : NULL;
    if (!cn) return NULL;
    const char* dot = strrchr(cn, '.');
    const char* start = dot ? dot + 1 : cn;
    return str_new(start, (int64_t)strlen(start));
}

PyAdamasStr* pa_class_name_any(int64_t v) {
    if (v >= 65536 && pa_unknown_is_heap(v)) return pa_class_name((void*)(uintptr_t)v);
    if (v < 0 || v >= g_cid_names_cap || !g_cid_names[v]) return pa_str_none();
    PyAdamasStr* name = g_cid_names[v];
    const char* p = name->data;
    const char* dot = NULL;
    for (const char* q = p; *q; ++q)
        if (*q == '.') dot = q;
    const char* start = dot ? dot + 1 : p;
    int64_t len = dot ? name->len - (int64_t)(start - p) : name->len;
    return str_new(start, len);
}

void pa_class_names_shutdown(void) {
    if (!g_cid_names) return;
    for (int64_t i = 0; i < g_cid_names_cap; ++i)
        if (g_cid_names[i]) pa_rc_dec(g_cid_names[i]);
    free(g_cid_names);
    g_cid_names = NULL;
    g_cid_names_cap = 0;
}

PyAdamasStr* pa_class_name(void* cls) {
    PyAdamasClass* c = as_class(cls);
    if (!c || !c->name) return pa_str_none();
    /* __name__ returns the last segment of the qualified name. */
    const char* p = c->name->data;
    const char* dot = NULL;
    for (const char* q = p; *q; ++q)
        if (*q == '.') dot = q;
    const char* start = dot ? dot + 1 : p;
    int64_t len = dot ? c->name->len - (int64_t)(start - p) : c->name->len;
    /* Always returns a new owned string. */
    return str_new(start, len);
}

PyAdamasStr* pa_class_repr(void* cls) {
    PyAdamasClass* c = as_class(cls);
    const char* name = c && c->name ? c->name->data : "?";
    int64_t n = c && c->name ? c->name->len : 1;
    /* repr shows short name, except custom exception classes show full qualified name. */
    const char* start = name;
    for (int64_t i = 0; i < n; ++i)
        if (name[i] == '.') start = name + i + 1;
    if (start != name && (pa_exc_is_registered(name) || pa_exc_is_registered(start)))
        start = name;   /* full qualified name */
    n -= (int64_t)(start - name);
    const char* pre = "<class '";
    const char* post = "'>";
    int64_t plen = 8, slen = 2;
    PyAdamasStr* s = str_alloc_raw(plen + n + slen);
    char* p = (char*)s->data;
    memcpy(p, pre, (size_t)plen);
    memcpy(p + plen, start, (size_t)n);
    memcpy(p + plen + n, post, (size_t)slen);
    return str_seal(s);
}

int64_t pa_isinstance_class(void* obj, void* cls) {
    PyAdamasClass* c = as_class(cls);
    if (!c) {
        /* Compare class name string (e.g. from type(x)). */
        if (pa_is_str(cls)) {
            PyAdamasStr* s = (PyAdamasStr*)cls;
            return pa_is_named_class(obj, s);
        }
        return 0;
    }
    /* Match by qualified name because cids are module-local. */
    if (c->name) return pa_is_named_class(obj, c->name);
    if (c->cid >= 0) return pa_isinstance(obj, c->cid);
    return 0;
}

/* super(): locate first class after `after` in MRO that declares the slot; match by qualname. */
void* pa_super_lookup(void* obj, PyAdamasStr* after_qualname, int64_t slot,
                      PyAdamasStr* name) {
    const int64_t* vt = inst_vtable(obj);
    if (!vt) {
        pa_raise_c("AttributeError", "'super' object has no attribute");
        return NULL;
    }
    const int64_t* meta = vt - 10;
    const int64_t* mro = (const int64_t*)(uintptr_t)meta[0];
    int64_t n = mro ? mro[0] : 0;
    int found = 0;
    for (int64_t i = 1; i <= n; ++i) {
        const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
        if (!m) continue;
        if (!found) {
            const char* cn = (const char*)(uintptr_t)m[4];
            if (after_qualname && cn && strlen(cn) == (size_t)after_qualname->len &&
                memcmp(cn, after_qualname->data, (size_t)after_qualname->len) == 0)
                found = 1;
            continue;
        }
        const int64_t* own = (const int64_t*)(uintptr_t)m[3];
        if (!own) continue;
        int64_t k = own[0];
        for (int64_t j = 1; j <= k; ++j) {
            if (own[j] != slot) continue;
            const int64_t* ovt = (const int64_t*)(uintptr_t)m[2];
            if (ovt) return (void*)(uintptr_t)ovt[slot];
        }
    }
    char buf[192];
    if (name && name->len >= 0 && name->len < 150) {
        snprintf(buf, sizeof buf, "'super' object has no attribute '%.*s'",
                 (int)name->len, name->data);
    } else {
        snprintf(buf, sizeof buf, "'super' object has no attribute");
    }
    pa_raise_c("AttributeError", buf);
    return NULL;
}

int64_t pa_is_exc(void* obj, PyAdamasStr* type) {
    if (!obj || !type) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return 0;
    /* Match rich exception instances by short class name via exc_is_a when language-gaps gate is active. */
    if (h->kind == PYADAMAS_RC_INSTANCE) {
        const int64_t* vt = *(const int64_t**)obj;
        if (!vt) return 0;
        const int64_t* meta = vt - 10;
        const int64_t* mro = (const int64_t*)(uintptr_t)meta[0];
        if (!mro || mro[0] < 1) return 0;
        const int64_t* m = (const int64_t*)(uintptr_t)mro[1];
        const char* cn = m ? (const char*)(uintptr_t)m[4] : NULL;
        if (!cn) return 0;
        const char* base = strrchr(cn, '.');
        base = base ? base + 1 : cn;
        char want[128];
        int64_t n = type->len;
        if (n < 0 || n >= (int64_t)sizeof(want)) return 0;
        memcpy(want, type->data, (size_t)n);
        want[n] = '\0';
        return exc_is_a(pa_exc_is_registered(cn) ? cn : base, want) ? 1 : 0;
    }
    if (h->kind != PYADAMAS_RC_OBJ_EXCVALUE || h->size < (int64_t)sizeof(PyAdamasExcValue)) return 0;
    PyAdamasExcValue* v = (PyAdamasExcValue*)obj;
    if (v->magic != PYADAMAS_EXCVAL_MAGIC) return 0;
    char want[128];
    int64_t n = type->len;
    if (n < 0 || n >= (int64_t)sizeof(want)) return 0;
    memcpy(want, type->data, (size_t)n);
    want[n] = '\0';
    return exc_is_a(v->type, want) ? 1 : 0;
}

int64_t pa_is_seq(void* obj) {
    if (!obj) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return 0;
    return h->kind == PYADAMAS_RC_LIST ? 1 : 0;
}

int64_t pa_is_dict(void* obj) {
    if (!obj) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return 0;
    return h->kind == PYADAMAS_RC_DICT ? 1 : 0;
}

/* Check unknown word for str/complex after verifying payload kind in RC registry. */
int64_t pa_str_eq_unknown(void* obj, PyAdamasStr* s) {
    if (!obj || !s) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_STR) return 0;
    return pa_str_eq((PyAdamasStr*)obj, s);
}

int64_t pa_complex_eq_unknown(void* obj, PyAdamasComplex* c) {
    if (!obj || !c) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_OBJ_COMPLEX ||
        h->size < (int64_t)sizeof(PyAdamasComplex))
        return 0;
    PyAdamasComplex* x = (PyAdamasComplex*)obj;
    if (x->magic != PYADAMAS_COMPLEX_MAGIC) return 0;
    return pa_complex_eq(x, c);
}

int64_t pa_is_str(void* obj) {
    if (!obj) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return 0;
    return h->kind == PYADAMAS_RC_STR ? 1 : 0;
}

/* Dynamic attributes: optional dict[str, unknown] slot at meta[6] (vt[-5]), lazily allocated on setattr. */
static void** attr_slot(void* obj) {
    const int64_t* vt = inst_vtable(obj);
    if (!vt) return NULL;
    // 10-word metadata block sits at vt[-10..-1]; dict_off (word 6) is at vt[-5].
    int64_t off = vt[-5];
    if (off <= 0) return NULL;
    return (void**)((char*)obj + off);
}

static PyAdamasDict* attr_dict(void* obj) {
    void** s = attr_slot(obj);
    return s ? (PyAdamasDict*)*s : NULL;
}

int64_t pa_attr_has(void* obj, PyAdamasStr* name) {
    PyAdamasDict* d = attr_dict(obj);
    if (!d || !name) return 0;
    return pa_dict_contains(d, (int64_t)(uintptr_t)name);
}

int64_t pa_attr_get(void* obj, PyAdamasStr* name, int64_t dflt) {
    PyAdamasDict* d = attr_dict(obj);
    if (!d || !name) return dflt;
    return pa_dict_get_or(d, (int64_t)(uintptr_t)name, dflt);
}

/* Borrowed dynamic attribute dict for vars() (may be NULL). */
PyAdamasDict* pa_attr_dict_view(void* obj) {
    return attr_dict(obj);
}

/* Materialize unknown iterable into an owned list[unknown] (zero-copy +1 for list/tuple,
   code points for str, keys for dict/set). Bytes share str representation. */
PyAdamasList* pa_any_iter_list(int64_t v) {
    if (!pa_unknown_is_heap(v)) {
        if (v == 0) pa_raise_c("TypeError", "'NoneType' object is not iterable");
        pa_raise_c("TypeError", "'int' object is not iterable");
    }
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    switch (h->kind) {
        case PYADAMAS_RC_LIST:
            pa_rc_inc((void*)(uintptr_t)v);
            return (PyAdamasList*)(uintptr_t)v;
        case PYADAMAS_RC_STR:
            return pa_str_to_list((PyAdamasStr*)(uintptr_t)v);
        case PYADAMAS_RC_DICT:
            return pa_dict_keys((PyAdamasDict*)(uintptr_t)v);
        case PYADAMAS_RC_OBJ_GEN:
            return pa_builtin_iter_list((void*)(uintptr_t)v);
        /* Dynamic JSON null/bool boxes are not iterable. */
        case PYADAMAS_RC_JSONNULL:
            pa_raise_c("TypeError", "'NoneType' object is not iterable");
            return NULL;
        case PYADAMAS_RC_JSONBOOL:
            pa_raise_c("TypeError", "'bool' object is not iterable");
            return NULL;
        case PYADAMAS_RC_ANYINT:
            pa_raise_c("TypeError", "'int' object is not iterable");
            return NULL;
        default:
            pa_raise_c("TypeError", "object is not iterable");
            return NULL;
    }
}


/* Dynamic subscript load: probe heap kind (list/tuple/dict/str), return owned ref.
   Words < 65536 raise TypeError; untracked scalar tuples fall back to raw list layout. */
int64_t pa_any_index(int64_t v, int64_t i) {
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        switch (h->kind) {
            case PYADAMAS_RC_LIST: {
                PyAdamasList* l = (PyAdamasList*)(uintptr_t)v;
                int64_t e = pa_list_get(l, i);
                /* Box unboxed doubles from list[float] into CPYFLOAT when crossing into unknown domain. */
                if (l->elem_kind == 4) {
                    double d;
                    memcpy(&d, &e, sizeof d);
                    return pa_any_from_f64(d);
                }
                pa_rc_inc_unknown(e);
                return e;
            }
            case PYADAMAS_RC_DICT: {
                int64_t e = pa_dict_get((PyAdamasDict*)(uintptr_t)v, i);
                pa_rc_inc_unknown(e);
                return e;
            }
            case PYADAMAS_RC_STR:
                return (int64_t)(uintptr_t)pa_str_char_at((PyAdamasStr*)(uintptr_t)v, i);
            case PYADAMAS_RC_JSONNULL:
                pa_raise_c("TypeError", "'NoneType' object is not subscriptable");
                return 0;
            case PYADAMAS_RC_JSONBOOL:
                pa_raise_c("TypeError", "'bool' object is not subscriptable");
                return 0;
            case PYADAMAS_RC_ANYINT:
                pa_raise_c("TypeError", "'int' object is not subscriptable");
                return 0;
            case PYADAMAS_RC_INSTANCE: {
                int64_t out = 0;
                if (pa_dyn_call_getitem(v, i, &out)) return out;
                pa_raise_c("TypeError", "object is not subscriptable");
                return 0;
            }
            default:
                pa_raise_c("TypeError", "object is not subscriptable");
                return 0;
        }
    }
    /* Non-heap probe: words < 65536 are int/None/bool (TypeError); larger words may be
       untracked kind-0 scalar tuples and fall back to PyAdamasList layout. */
    if (v == 0) pa_raise_c("TypeError", "'NoneType' object is not subscriptable");
    if (v < 65536) pa_raise_c("TypeError", "'int' object is not subscriptable");
    int64_t e = pa_list_get((PyAdamasList*)(uintptr_t)v, i);
    pa_rc_inc_unknown(e);
    return e;
}


/* Dynamic len(unknown): probe heap kind (list/tuple/dict/str/range); words < 65536 raise TypeError. */
int64_t pa_any_len(int64_t v) {
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        switch (h->kind) {
            case PYADAMAS_RC_LIST:
                return ((PyAdamasList*)(uintptr_t)v)->len;
            case PYADAMAS_RC_DICT:
                /* PyAdamasDict.len is also at offset 0. */
                return ((PyAdamasDict*)(uintptr_t)v)->len;
            case PYADAMAS_RC_STR:
                /* Use pub (+0, code-point count), not byte length (+8), matching static IrOp::Len. */
                return ((PyAdamasStr*)(uintptr_t)v)->pub;
            case PYADAMAS_RC_RANGE:
                return pa_range_len((PyAdamasRange*)(uintptr_t)v);
            case PYADAMAS_RC_JSONNULL:
                pa_raise_c("TypeError", "object of type 'NoneType' has no len()");
                return 0;
            case PYADAMAS_RC_JSONBOOL:
                pa_raise_c("TypeError", "object of type 'bool' has no len()");
                return 0;
            case PYADAMAS_RC_ANYINT:
                pa_raise_c("TypeError", "object of type 'int' has no len()");
                return 0;
            default:
                /* Reject other heap kinds without a direct length contract. */
                pa_raise_c("TypeError", "object has no len()");
                return 0;
        }
    }
    if (v == 0) pa_raise_c("TypeError", "object of type 'NoneType' has no len()");
    if (v < 65536) pa_raise_c("TypeError", "object of type 'int' has no len()");
    return ((PyAdamasList*)(uintptr_t)v)->len;
}

/* Dynamic `in` check matching CPython semantics (str needle for str, keys for dict/set,
   values for list/tuple, ints for range); other types raise TypeError. */
int64_t pa_any_contains(int64_t hay, int64_t needle) {
    if (pa_unknown_is_heap(hay)) {
        PyAdamasRc* h =
            (PyAdamasRc*)(uintptr_t)((uint64_t)hay - (uint64_t)PYADAMAS_RC_HDR);
        switch (h->kind) {
            case PYADAMAS_RC_LIST:
                /* kind 3 (unknown): compare via list_value_eq */
                return pa_list_contains((PyAdamasList*)(uintptr_t)hay, needle, 3);
            case PYADAMAS_RC_DICT: {
                PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)hay;
                if (d->key_kind == 1) {
                    /* Static str key domain: reject non-str needles instead of hashing arbitrary words. */
                    if (pa_unknown_is_heap(needle) &&
                        ((PyAdamasRc*)(uintptr_t)((uint64_t)needle -
                                                  (uint64_t)PYADAMAS_RC_HDR))->kind ==
                            PYADAMAS_RC_STR)
                        return pa_dict_contains_str(d, needle);
                    return 0;
                }
                if (d->key_kind == 2 && pa_unknown_is_heap(needle)) {
                    /* Float key domain stores raw double bits; unknown floats are boxed. */
                    PyAdamasRc* nh = (PyAdamasRc*)(uintptr_t)((uint64_t)needle -
                                                              (uint64_t)PYADAMAS_RC_HDR);
                    if (nh->kind == PYADAMAS_RC_CPYFLOAT) {
                        int64_t bits;
                        memcpy(&bits, (void*)(uintptr_t)needle, sizeof bits);
                        return pa_dict_contains(d, bits);
                    }
                    return 0;
                }
                /* Remaining key domains dispatch safely at runtime. */
                return pa_dict_contains(d, needle);
            }
            case PYADAMAS_RC_STR:
                if (!pa_unknown_is_heap(needle) ||
                    ((PyAdamasRc*)(uintptr_t)((uint64_t)needle -
                                              (uint64_t)PYADAMAS_RC_HDR))->kind !=
                        PYADAMAS_RC_STR)
                    pa_raise_c("TypeError",
                               "'in <str>' requires a string as left operand");
                return pa_str_contains((PyAdamasStr*)(uintptr_t)hay,
                                       (PyAdamasStr*)(uintptr_t)needle);
            case PYADAMAS_RC_RANGE:
                if (pa_unknown_is_heap(needle))
                    pa_raise_c("TypeError",
                               "'in <range>' requires an integer as left operand");
                return pa_range_contains((PyAdamasRange*)(uintptr_t)hay, needle);
            case PYADAMAS_RC_JSONNULL:
                pa_raise_c("TypeError", "argument of type 'NoneType' is not iterable");
                return 0;
            case PYADAMAS_RC_JSONBOOL:
                pa_raise_c("TypeError", "argument of type 'bool' is not iterable");
                return 0;
            case PYADAMAS_RC_ANYINT:
                pa_raise_c("TypeError", "argument of type 'int' is not iterable");
                return 0;
            default:
                pa_raise_c("TypeError", "argument is not a container");
                return 0;
        }
    }
    /* Non-heap: small ints/None raise TypeError; untracked scalar tuples fall back to list layout. */
    if (hay == 0) pa_raise_c("TypeError", "argument of type 'NoneType' is not iterable");
    if (hay < 65536) pa_raise_c("TypeError", "argument of type 'int' is not iterable");
    return pa_list_contains((PyAdamasList*)(uintptr_t)hay, needle, 3);
}

/* Dynamic subscript store/delete: probe heap kind (list/dict); tuple rejection is emitted
   statically where known because tuple and list share RC_LIST. */
int64_t pa_any_setindex(int64_t v, int64_t k, int64_t val) {
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        switch (h->kind) {
            case PYADAMAS_RC_LIST: {
                PyAdamasList* l = (PyAdamasList*)(uintptr_t)v;
                int64_t i = k;
                if (i < 0) i += l->len;
                if (i < 0 || i >= l->len)
                    pa_raise_c("IndexError", "list assignment index out of range");
                /* Preserve elem_kind 4 (unboxed doubles) on store: convert numeric values to raw double bits
                   and reject non-numerics with TypeError so existing doubles are never mixed with heap pointers. */
                if (l->elem_kind == 4) {
                    double d = pa_any_to_f64(val);   /* raises TypeError for non-numeric */
                    int64_t bits;
                    memcpy(&bits, &d, sizeof bits);
                    /* Pass heap=4 (not 0) so pa_list_store_kind does not widen kind 4 to mixed kind 2. */
                    pa_list_set(l, i, bits, 4);
                    return 0;
                }
                pa_list_set(l, i, val, pa_unknown_is_heap(val));
                return 0;
            }
            case PYADAMAS_RC_DICT: {
                PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)v;
                /* Validate key/value kinds against static dict key_kind/val_own before mutating;
                   mismatch raises TypeError instead of dereferencing wrong-kind words. */
                int kh = pa_unknown_is_heap(k) ? 1 : 0;
                int kk = (int)d->key_kind;
                int64_t kbox = 0;
                if (kh && kk == 0 && pa_any_int_box_value(k, &kbox)) kh = 0;
                if (kk == 1) {
                    PyAdamasRc* hk = kh
                        ? (PyAdamasRc*)(uintptr_t)((uint64_t)k - (uint64_t)PYADAMAS_RC_HDR)
                        : NULL;
                    if (!hk || hk->kind != PYADAMAS_RC_STR)
                        pa_raise_c("TypeError", "dict keys must be str");
                } else if (kk == 0 || kk == 2) {
                    if (kh)
                        pa_raise_c("TypeError", "dict keys have the wrong type");
                }
                /* Reject heap values in scalar val_own==0 dicts (and vice versa). */
                if (d->val_own == 0 && pa_unknown_is_heap(val))
                    pa_raise_c("TypeError", "dict values have the wrong type");
                pa_dict_set(d, k, val);
                return 0;
            }
            case PYADAMAS_RC_STR:
                pa_raise_c("TypeError", "'str' object does not support item assignment");
                return 0;
            case PYADAMAS_RC_JSONNULL:
                pa_raise_c("TypeError", "'NoneType' object does not support item assignment");
                return 0;
            case PYADAMAS_RC_JSONBOOL:
                pa_raise_c("TypeError", "'bool' object does not support item assignment");
                return 0;
            case PYADAMAS_RC_ANYINT:
                pa_raise_c("TypeError", "'int' object does not support item assignment");
                return 0;
            default:
                pa_raise_c("TypeError", "object does not support item assignment");
                return 0;
        }
    }
    if (v == 0)
        pa_raise_c("TypeError", "'NoneType' object does not support item assignment");
    if (v < 65536) pa_raise_c("TypeError", "'int' object does not support item assignment");
    /* Untracked scalar tuple: raise tuple TypeError. */
    pa_raise_c("TypeError", "'tuple' object does not support item assignment");
    return 0;
}

int64_t pa_any_delindex(int64_t v, int64_t k) {
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        switch (h->kind) {
            case PYADAMAS_RC_LIST: {
                PyAdamasList* l = (PyAdamasList*)(uintptr_t)v;
                int64_t i = k;
                if (i < 0) i += l->len;
                if (i < 0 || i >= l->len)
                    pa_raise_c("IndexError", "list assignment index out of range");
                pa_list_del_index(l, i);
                return 0;
            }
            case PYADAMAS_RC_DICT: {
                PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)v;
                if (!pa_dict_contains(d, k)) {
                    /* KeyError message uses key repr (CPython semantics). */
                    PyAdamasStr* rs = pa_repr_any(k);
                    pa_raise_c("KeyError", rs ? rs->data : "key not found");
                }
                pa_dict_remove(d, k, 0);
                return 0;
            }
            case PYADAMAS_RC_STR:
                pa_raise_c("TypeError", "'str' object doesn't support item deletion");
                return 0;
            case PYADAMAS_RC_JSONNULL:
                pa_raise_c("TypeError", "'NoneType' object doesn't support item deletion");
                return 0;
            case PYADAMAS_RC_JSONBOOL:
                pa_raise_c("TypeError", "'bool' object doesn't support item deletion");
                return 0;
            case PYADAMAS_RC_ANYINT:
                pa_raise_c("TypeError", "'int' object doesn't support item deletion");
                return 0;
            default:
                pa_raise_c("TypeError", "object doesn't support item deletion");
                return 0;
        }
    }
    if (v == 0) pa_raise_c("TypeError", "'NoneType' object doesn't support item deletion");
    if (v < 65536) pa_raise_c("TypeError", "'int' object doesn't support item deletion");
    pa_raise_c("TypeError", "'tuple' object doesn't support item deletion");
    return 0;
}
/* Tagged iteration helper: precise tags avoid RC-index probing (including untracked scalar tuples).
   Falls back to pa_any_iter_list when tag is UNK. */
PyAdamasList* pa_any_iter_list_t(int64_t v, int64_t tag) {
    switch (tag) {
        case PA_TAG_TUPLE: {
            pa_rc_inc((void*)(uintptr_t)v);
            return (PyAdamasList*)(uintptr_t)v;
        }
        case PA_TAG_SET:
            return pa_dict_keys((PyAdamasDict*)(uintptr_t)v);
        case PA_TAG_STR:
        case PA_TAG_BYTES:
            return pa_str_to_list((PyAdamasStr*)(uintptr_t)v);
        case PA_TAG_HEAP: {
            PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
            switch (h->kind) {
                case PYADAMAS_RC_LIST:
                    pa_rc_inc((void*)(uintptr_t)v);
                    return (PyAdamasList*)(uintptr_t)v;
                case PYADAMAS_RC_DICT:
                    return pa_dict_keys((PyAdamasDict*)(uintptr_t)v);
                case PYADAMAS_RC_STR:
                    return pa_str_to_list((PyAdamasStr*)(uintptr_t)v);
                case PYADAMAS_RC_ANYINT:
                    pa_raise_c("TypeError", "'int' object is not iterable");
                    return NULL;
                default:
                    pa_raise_c("TypeError", "object is not iterable");
                    return NULL;
            }
        }
        case PA_TAG_NONE:
            pa_raise_c("TypeError", "'NoneType' object is not iterable");
            return NULL;
        case PA_TAG_UNK:
            return pa_any_iter_list(v);
        default:
            /* non-iterable scalar/class/big tags */
            if (tag == PA_TAG_BOOL)
                pa_raise_c("TypeError", "'bool' object is not iterable");
            else if (tag == PA_TAG_INT)
                pa_raise_c("TypeError", "'int' object is not iterable");
            else if (tag == PA_TAG_FRAW || tag == PA_TAG_FBOX)
                pa_raise_c("TypeError", "'float' object is not iterable");
            else
                pa_raise_c("TypeError", "object is not iterable");
            return NULL;
    }
}

/* Materialize unknown dict into (key, value) pairs (for dynamic pprint). */
PyAdamasList* pa_any_dict_items(int64_t v, int64_t tag) {
    PyAdamasDict* d = NULL;
    if (tag == PA_TAG_HEAP) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        if (h->kind == PYADAMAS_RC_DICT) d = (PyAdamasDict*)(uintptr_t)v;
    } else if (tag == PA_TAG_UNK) {
        if (pa_unknown_is_heap(v)) {
            PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
            if (h->kind == PYADAMAS_RC_DICT) d = (PyAdamasDict*)(uintptr_t)v;
        }
    } else if (tag >= PA_TAG_FBOX && tag <= PA_TAG_STR) {
        /* FBOX/STR and other non-dict heap tags cannot be dicts. */
    }
    if (!d) {
        pa_raise_c("TypeError", "object is not a dict");
        return NULL;
    }
    return pa_dict_items(d);
}
void pa_attr_set(void* obj, PyAdamasStr* name, int64_t value) {
    void** s = attr_slot(obj);
    if (!name || !s) {
        pa_raise_c("AttributeError", "attribute assignment is not enabled for this class");
        return;
    }
    PyAdamasDict* d = (PyAdamasDict*)*s;
    if (!d) {
        d = pa_dict_new(1, 1, 2, -1, -1);
        *s = d;
    }
    pa_own_inc(1, (int64_t)(uintptr_t)name);
    pa_own_inc(2, value);
    pa_dict_set(d, (int64_t)(uintptr_t)name, value);
}

int64_t pa_is_complex(void* obj) {
    if (!obj) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_OBJ_COMPLEX ||
        h->size < (int64_t)sizeof(PyAdamasComplex))
        return 0;
    return ((PyAdamasComplex*)obj)->magic == PYADAMAS_COMPLEX_MAGIC ? 1 : 0;
}
