// rt_class.c —— 对象布局与类/类型运行期检查
#include "rt_internal.h"

/* ── 对象 ─────────────────────────────────────────────────────── */

/* 对象 = [vtable 指针][字段 0][字段 1]…。分配时全部清零：0 同时是
   None / 0 / 假，和栈槽的约定一致，所以「声明了但没赋值的字段」
   天然就是 None。vtable 指针由生成代码紧接着写入。
   dtor 由代码生成按类布局生成，只 dec 堆类型字段。 */
void* pa_obj_new(int64_t size, void (*dtor)(void*), void (*release)(void*)) {
    if (size < 8) panic_c("object size too small");
    return rc_alloc(size, dtor, release, PYADAMAS_RC_INSTANCE);
}

/* 值类型 struct：payload 与 C 结构体二进制一致，前面只有隐藏的 RC 头。
   字段只有标量，没有需要递归释放的堆引用，所以 dtor/release 为空。
   kind 独立于 INSTANCE：isinstance() 不会把 payload 当成 vtable。 */
void* pa_struct_new(int64_t size) {
    if (size < 1) panic_c("struct size must be positive");
    return rc_alloc(size, NULL, NULL, PYADAMAS_RC_STRUCT);
}

void* pa_struct_copy(void* src, int64_t size) {
    void* dst = pa_struct_new(size);
    memcpy(dst, src, (size_t)size);
    return dst;
}

/* 类模式的运行期类型检查。只认用户类实例；原始整数、str、list 等
   都不是类实例。查注册表保证对任意 unknown 机器字都安全。
   vtable 前 10 个字（0.694 起）：MRO 元数据指针表、类编号、vtable、自身槽表、
   类名、动态属性槽偏移（第 6）、dunder 槽表（第 7，unknown 域相等用，见 rt_any.c）、
   跨模块类 id（第 8）、类的 dtor/gcrel（第 9/10）。 */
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
        /* 动态列表到整数列表：只允许未装箱的整数，不能把盒地址当 int。 */
        if (l->elem_kind == 4)
            pa_raise_c("TypeError", "raw float list requires element conversion");
        if (l->elem_kind == 0) return;
        if (l->elem_kind == 1) {
            /* 静态堆列表（如 list[str]）元素可为未入索引的永生字面量；k==1 已保证
               元素是合法堆指针，直接按头 kind 判型码。 */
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
        /* 动态列表到 str/bytes 等带类型码的元素列表：逐元素校验类型码。 */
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
        /* kind 3 = 未定型空表（见 pa_list_prep：首个写入才定型），对任何
           标注元素域都合法；已定型为空表（0/4）但域不符，或非法地带着
           元素的 kind 3，仍然拒绝。 */
        if (k != 0 && k != 4 && !(k == 3 && l->len == 0))
            pa_raise_c("TypeError", "dynamic list element kind does not match the annotated scalar type");
        return;
    }
    if (kind == 4) {
        int k = (int)l->elem_kind;
        /* 同上：未定型空表可直接写进 list[类/str/容器]；已定型的标量域
           （0/4）与非空表不放行。 */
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

/* 嵌套容器边界：编译器生成的前缀描述串（i/s/b/f/o/g/?/c<id>;/l<e>/d<k><v>）
   递归校验动态容器进入静态视图前的元素/键值表示。空容器与标量元数据快路
   沿用 pa_dyn_check / pa_dyn_check_dict 的口径；失败先抛 TypeError，原对象不变。 */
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


/* unknown 域 dunder 分派：元数据第 7 个字 -> [__eq__, __lt__, __hash__, __del__,
   __str__, __repr__]（BUG-3 追加后两项）。which 越界/不是实例/没有实现都
   返回 NULL；调用方按签名 cast 后直接调用。调用点是 C 运行时 → 编译方法，
   方法内的 raise 走展开器（ASan 全量覆盖）。 */
void* pa_instance_dunder_fn(void* obj, int64_t which) {
    const int64_t* vt = inst_vtable(obj);
    if (!vt || which < 0 || which > 5) return NULL;  /* 3=__del__ 4=__str__ 5=__repr__ */
    const int64_t* tab = (const int64_t*)(uintptr_t)(vt - 10)[6];
    if (!tab) return NULL;
    int64_t slot = tab[which];
    if (slot < 0) return NULL;
    return (void*)(uintptr_t)vt[slot];
}

/* BUG-3：实例的 str/repr 文本（unknown 域的 print / 容器 repr 用）。
   prefer_repr=1 只认 __repr__（容器内的 repr 语义，CPython 口径）；0 先
   __str__ 再 __repr__（print 语义）。没有可用实现返回 NULL，调用方退回
   pa_instance_default_str 的 <Name object>（与降级层 class_default_str 同形）。
   返回**拥有引用**的新串，调用方负责 dec。 */
PyAdamasStr* pa_instance_str(void* obj, int64_t prefer_repr) {
    void* fn = pa_instance_dunder_fn(obj, prefer_repr ? 5 : 4);
    if (fn) return ((PyAdamasStr* (*)(void*))fn)(obj);
    if (!prefer_repr) {
        fn = pa_instance_dunder_fn(obj, 5);
        if (fn) return ((PyAdamasStr* (*)(void*))fn)(obj);
    }
    return NULL;
}

/* unknown 域实例真值（CPython 协议）：先 __bool__，没有再看 __len__ 是否
   非零，都没有才是对象默认真。静态类型已知时降级层直接发 dunder 调用；
   这条供 if/bool()/not 的 unknown 路径（pa_truth_unknown）使用。
   pa_dyn_lookup 沿 MRO 名字表取零参方法，未命中返回 NULL（不抛）。 */
int64_t pa_instance_truth(void* obj) {
    void* fn = pa_dyn_lookup(obj, "__bool__");
    if (fn) return ((int64_t (*)(void*))fn)(obj) != 0;
    fn = pa_dyn_lookup(obj, "__len__");
    if (fn) return ((int64_t (*)(void*))fn)(obj) > 0;  /* 与静态路径 Cmp Gt 0 同口径 */
    return 1;
}

/* 没有 __str__/__repr__ 时的缺省文本：<Name object>。名字取元数据里的
   限定名最后一段（与 pa_class_repr 的 __name__ 口径一致）。 */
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

/* 实例的运行期类编号；不是类实例返回 -1。读类属性时用它按实际类型
   选择存储槽——静态类型可能是基类，值却是子类。 */
int64_t pa_obj_class_id(void* obj) {
    const int64_t* vt = inst_vtable(obj);
    if (!vt) return -1;
    return (vt - 10)[1];   /* 元数据第 1 个字是类编号 */
}


/* 跨模块稳定的类 id 比较（0.531）：元数据第 8 个字是限定名的 FNV-1a 64，
   定义模块与导入方各算一次、天然一致；沿 MRO 做**整数**比较，取代
   pa_is_named_class 的 strlen+memcmp。 */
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
/* 跨模块类模式：类编号只在模块内唯一，用「模块名.类名」比较。 */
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

/* ── 运行期类对象 ───────────────────────────────────────────── */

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

/* GC 清扫口径的出边归还（与 exc_value_gc_release 同模式）：字符串是
   索引叶子，不在堆链上，只靠 RC 释放。类对象若活到 GcShutdown（P4 异常类
   单例由注册表持永久引用），没有 release 回调的话 name 串永远到不了
   rc==0 → LeakSanitizer Direct leak。普通用户类单例在模块退出时经 RC
   先释放（走 class_destroy），这条回调对它们是纯加法。 */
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
    c->name = name;  /* 接管调用方的引用 */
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

/* ── cid → 类名表（0.954）────────────────────────────────────────
   @classmethod 的 cls 有两种运行期表示：
 - 静态直调路径传**类 id**（小整数，见 cpp-final:src/lower/method/method.cpp）；
   - 动态分派路径传**类对象指针**（emit_dynamic_method）。
   继承调用时方法体只有声明类一份，cls.__name__ 必须用运行期真正的类 →
   pa_class_name_any 按值的形态分派（>=64KB 视为堆指针，否则按 cid 查表）。
   指针路径等价旧 ClassName；cid 路径查登记表（调用点用 ClassRegName 登记）。
   表项名字 +1 引用，pa_gc_shutdown 统一释放。 */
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
    /* 跨模块类对象存的是限定名，__name__ 只取最后一段。 */
    const char* p = c->name->data;
    const char* dot = NULL;
    for (const char* q = p; *q; ++q)
        if (*q == '.') dot = q;
    const char* start = dot ? dot + 1 : p;
    int64_t len = dot ? c->name->len - (int64_t)(start - p) : c->name->len;
    /* 总是返回新字符串：调用方按临时堆值管理。 */
    return str_new(start, len);
}

PyAdamasStr* pa_class_repr(void* cls) {
    PyAdamasClass* c = as_class(cls);
    const char* name = c && c->name ? c->name->data : "?";
    int64_t n = c && c->name ? c->name->len : 1;
    /* 类对象存的是限定名；repr 与 __name__ 一样只显示最后一段。
       P4（lang_gaps）例外：自定义异常类按 CPython 显示完整限定名
       （<class '__main__.MyErr'>）。判据是裸名在异常注册表里——异常类
       对象只在门控开时存在，普通用户类的 repr 口径一字不变。 */
    const char* start = name;
    for (int64_t i = 0; i < n; ++i)
        if (name[i] == '.') start = name + i + 1;
    if (start != name && (pa_exc_is_registered(name) || pa_exc_is_registered(start)))
        start = name;   /* 完整限定名 */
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
        /* type(x) 之类返回的字符串：按类名比较。 */
        if (pa_is_str(cls)) {
            PyAdamasStr* s = (PyAdamasStr*)cls;
            return pa_is_named_class(obj, s);
        }
        return 0;
    }
    /* 类编号只在模块内唯一；类对象存的是限定名，统一按限定名比较，
       避免导入模块的对象 MRO 里出现同号的别的类。 */
    if (c->name) return pa_is_named_class(obj, c->name);
    if (c->cid >= 0) return pa_isinstance(obj, c->cid);
    return 0;
}

/* super()：从实例的动态 MRO 里找 after 类之后的第一个「自己声明了
   该槽」的类，返回它的实现。没有就按 AttributeError 抛。
   类编号只在模块内唯一，跨模块 super 必须按限定名定位 after 类。 */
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
    /* P4（lang_gaps）：富异常实例（vtable 对象）也按异常类名判父子。
       自定义异常类在 pa_exc_register 里登记的是裸类名，MRO 元数据存的是
       限定名——取最后一段再走 exc_is_a。门控关时异常类当值不存在，
       isinstance(x, ValueError) 的第二参是 0，到不了这条新分支。 */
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

/* unknown 值上的字符串/复数模式：先按 RC 注册表确认载荷类型，再比较。 */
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

/* ── 动态属性 ─────────────────────────────────────────────────
   带动态属性的类在实例末尾留一个字，指向 dict[str, unknown]；偏移由
   vtable 元数据第 6 个字给出（0 = 没有槽）。槽在第一次 setattr 时
   惰性分配，不用动态属性的类一个字节都不多花。 */
static void** attr_slot(void* obj) {
    const int64_t* vt = inst_vtable(obj);
    if (!vt) return NULL;
    // 元数据第 6 字（dict_off）：0.694 起是 **10** 字元数据块（vt[-10..-1]；
    // 第 8 字是类 id、第 9/10 字是 dtor/gcrel），所以 dict_off 在 vt[-5]。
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

/* vars() 合并用：返回实例的动态属性表（借用，可能 NULL）。 */
PyAdamasDict* pa_attr_dict_view(void* obj) {
    return attr_dict(obj);
}

/* for x in unknown / list(unknown)：按运行期种类物化成 list[unknown]。
   list/tuple 原样 +1 返回（零拷贝）；str 拆码点；dict/set 取键。
   返回的列表带一份引用（调用方 push_temp 接管）。bytes 与 str 同形
   （无运行期标签），按 str 口径拆——文档化边界。
   放在 rt_class.c（与动态属性同族），不动 rt_any.c（P3 并行在改）。 */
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
        /* 动态 JSON 的 null/bool 盒：消息和 CPython 的不可迭代类型一致。 */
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


/* unknown 值上的下标（读）：静态类型推不出容器种类时，**不能**按机器
   语义把 8 字节当容器指针解引用（int 被当成列表指针 → 段错误或垃圾）。
   探针确认是堆对象时按头上 kind 分派：list/tuple 取元素、dict 取值、str 取
   码点；堆上的非容器（实例、range…）抛 TypeError。探针说不是堆时按下面的
   注释处理（小整数/None 抛 TypeError，标量元组沿用机器语义）。
   返回值是**拥有引用**（元素先 inc，str 返回新串），与降级层「unknown 结果
   进临时栈」的约定一致。bytes 与 str 同形（无运行期标签），按 str 口径取
   码点——与 pa_any_iter_list 的文档化边界同一口径。 */
int64_t pa_any_index(int64_t v, int64_t i) {
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        switch (h->kind) {
            case PYADAMAS_RC_LIST: {
                PyAdamasList* l = (PyAdamasList*)(uintptr_t)v;
                int64_t e = pa_list_get(l, i);
                /* 0.903（A1）：list[float] 的元素是裸 double 位模式，进入
                   unknown 域必须装箱成 CPYFLOAT —— unknown 域的 float 约定
                   就是盒（否则 print/str/算术会把它当 int）。 */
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
    /* 探针说不是堆对象：可能是 int/None/bool，也可能是**没进 RC 索引的
       标量元组**（kind-0 元组 rc_alloc_untracked：不进索引/堆链，探针看不见
       它 —— pa_any_iter_list 有同一个文档化边界）。两者在运行期分不开，所以
       下面沿用改动前的机器语义（按 PyAdamasList 布局取元素）：标量元组因此
       保持正确。唯一能安全排除的是**小整数**：malloc 不会返回 64KB 以下的
       地址（与 pa_unknown_is_heap 同一口径），所以 v < 65536 一定是 None/
       int/bool，直接抛 TypeError。大整数上的下标仍是已知缺口（要彻底修需要
 P2 类型标签，见 docs/frontend-fixes.md）。 */
    if (v == 0) pa_raise_c("TypeError", "'NoneType' object is not subscriptable");
    if (v < 65536) pa_raise_c("TypeError", "'int' object is not subscriptable");
    int64_t e = pa_list_get((PyAdamasList*)(uintptr_t)v, i);
    pa_rc_inc_unknown(e);
    return e;
}


/* unknown 值上的 len（0.951 补）：与 pa_any_index 同一探针 + kind 分派。

   背景：`IrOp::Len` 的 codegen 原来是**无条件**两条指令（`movq a; movq (%rax)`），
   即直接按 PyAdamasList 布局读 +0 的 len 字段，不做任何类型判定。于是

       def h(x): return len(x)
       print(h([1,2])); print(h(7))    # 多态 -> 形参退化成 unknown

   在第二个调用点把整数 7 当指针解引用（ASan: SEGV on address 0x7），
   **进程直接段错误**（不可捕获、无 traceback）。0.476/0.558/0.924/0.951
   四个自包含构建全部复现，是长期存在的既有缺陷。

   同族的 `x[0]` / `x + 1` 早已走 `pa_any_index` / 算术探针并正确抛 TypeError，
   只有 Len 这一条漏了。本函数补齐它，codegen 侧对 unknown 操作数改走这里。

   int/None/bool 直接抛 TypeError（CPython: object of type 'int' has no len()）。
   小整数用 65536 阈值排除（malloc 不返回 64KB 以下地址，与 pa_any_index 同口径）。 */
int64_t pa_any_len(int64_t v) {
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        switch (h->kind) {
            case PYADAMAS_RC_LIST:
                return ((PyAdamasList*)(uintptr_t)v)->len;
            case PYADAMAS_RC_DICT:
                /* PyAdamasDict.len 也在偏移 0（见 rt_internal.h），直接读。 */
                return ((PyAdamasDict*)(uintptr_t)v)->len;
            case PYADAMAS_RC_STR:
                /* 用 +0 的 pub（码点数），**不是** pa_len_bytes（+8 字节数）。
                   rt_internal.h:244 写明「pub +0 是码点数」，静态路径 IrOp::Len
                   读的也正是 +0；这里用字节数会让同一对象两个答案（'中文' 3 码点
                   报 6）。pa_any_index 的 str 分支用 pa_str_char_at 是按码点的，
                   是对的。 */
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
                /* deque / buffer / 类实例等：要么有 __len__ 走 dunder，要么抛错。
                   这里保守抛 TypeError，宁可报错也不静默读错偏移。 */
                pa_raise_c("TypeError", "object has no len()");
                return 0;
        }
    }
    if (v == 0) pa_raise_c("TypeError", "object of type 'NoneType' has no len()");
    if (v < 65536) pa_raise_c("TypeError", "object of type 'int' has no len()");
    return ((PyAdamasList*)(uintptr_t)v)->len;
}

/* unknown 值上的 `in`（容器静态类型推不出来时，例如 json.parse 的结果、
   subprocess 输出）。与 pa_any_len/pa_any_index 同一探针口径：先判堆，再按
   头上 kind 分派。语义按 CPython：str 只收 str needle、dict/set 按键、
   list/tuple 按值、range 收整数；其它种类抛 TypeError（不静默返回 False）。 */
int64_t pa_any_contains(int64_t hay, int64_t needle) {
    if (pa_unknown_is_heap(hay)) {
        PyAdamasRc* h =
            (PyAdamasRc*)(uintptr_t)((uint64_t)hay - (uint64_t)PYADAMAS_RC_HDR);
        switch (h->kind) {
            case PYADAMAS_RC_LIST:
                /* kind=3（未知）：list_value_eq 按运行期值判型比较。 */
                return pa_list_contains((PyAdamasList*)(uintptr_t)hay, needle, 3);
            case PYADAMAS_RC_DICT: {
                PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)hay;
                if (d->key_kind == 1) {
                    /* 静态 str 键域：非 str needle 按机器字哈希会解引用错误
                       地址；CPython 口径下不同域也不可能命中。 */
                    if (pa_unknown_is_heap(needle) &&
                        ((PyAdamasRc*)(uintptr_t)((uint64_t)needle -
                                                  (uint64_t)PYADAMAS_RC_HDR))->kind ==
                            PYADAMAS_RC_STR)
                        return pa_dict_contains_str(d, needle);
                    return 0;
                }
                if (d->key_kind == 2 && pa_unknown_is_heap(needle)) {
                    /* float 键域是裸 double 位模式；unknown 的 float 是盒。 */
                    PyAdamasRc* nh = (PyAdamasRc*)(uintptr_t)((uint64_t)needle -
                                                              (uint64_t)PYADAMAS_RC_HDR);
                    if (nh->kind == PYADAMAS_RC_CPYFLOAT) {
                        int64_t bits;
                        memcpy(&bits, (void*)(uintptr_t)needle, sizeof bits);
                        return pa_dict_contains(d, bits);
                    }
                    return 0;
                }
                /* 其余键域（int/unknown/raw-or-big）运行期分派本身安全。 */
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
    /* 非堆：None/整数一定不可迭代；标量元组不进 RC 索引（与 pa_any_len
       同一文档化边界），沿用机器语义按 list 布局读。 */
    if (hay == 0) pa_raise_c("TypeError", "argument of type 'NoneType' is not iterable");
    if (hay < 65536) pa_raise_c("TypeError", "argument of type 'int' is not iterable");
    return pa_list_contains((PyAdamasList*)(uintptr_t)hay, needle, 3);
}

/* unknown 值上的下标写/删（0.516）：与 pa_any_index 同一分派结构 —— 先探针
   判堆，再按头上 kind 分派 list/dict，其它堆对象抛 TypeError。tuple 与 list
   在运行期同形（都是 RC_LIST），所以 tuple 的 TypeError 由**调用点按静态类型**
 发射（lower/import_stdlib.cpp），这里只兜 unknown 的底。 */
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
                /* 0.951：**全 float 列表（elem_kind 4）必须保持 kind 4**。

                   这种列表的元素是**裸 double 位模式**（不是堆指针）。原来无条件
                   走 pa_list_set(val, probe)，int 值会让 kind 从 4 降级到 2，
                   但**已有元素仍是裸 double** —— 之后按 mixed 口径读/销毁会把
                   它们当指针。实测：`probe([1.5, 2.5], 9)` 打出
                   `[9, 4612811918334230528]`（2.5 的位模式被当 int 打印）。

                   修法：kind 4 时把新值转成 double 存原始位模式，kind 不变。
                   非数值新值直接抛 TypeError —— 静态 list[float] 本来也装不下，
                   而混进非数值会让上面那个不一致重新出现。 */
                if (l->elem_kind == 4) {
                    double d = pa_any_to_f64(val);   /* 非数值在这里抛 TypeError */
                    int64_t bits;
                    memcpy(&bits, &d, sizeof bits);
                    /* heap=4："非堆 double"。必须传 4 而不是 0 —— pa_list_store_kind
                       用 (kind != heap) 判冲突，传 0 会把 kind 4 降级成 2，已有元素
                       的裸 double 就被当指针了（正是要修的那个形态）。 */
                    pa_list_set(l, i, bits, 4);
                    return 0;
                }
                pa_list_set(l, i, val, pa_unknown_is_heap(val));
                return 0;
            }
            case PYADAMAS_RC_DICT: {
                PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)v;
                /* 0.951：**先判键/值种类**，再写入。

                   PyAdamas 的 dict 是静态类型的容器（`dict[str,int]` 的 key_kind
                   在创建时就定死），而 pa_dict_set 会**按该种类解释**传入的
                   键的机器字：key_kind==1 时直接 `((PyAdamasStr*)key)->chash`。
                   于是 `dict[str,int]` 上写 int 键 = 解引用地址 0 —— 实测
                   `def h(x): x[0] = 42` 传 `{'k': 1}` 确定性 SEGV（ASan：
                   dict_hash_key_inline / rt_dict.c:247）。

                   种类不匹配就抛 TypeError（静态类型本来就装不下），不尝试
                   运行期转换 —— dict 的种类是编译期契约，改判会让既有代码
                   的读写口径不一致。 */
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
                /* 值同理：val_own==0 表示值域是非堆标量，写进堆值会让销毁路径
                   漏 dec（泄漏）且读出来是垃圾。 */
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
    /* 探针看不见的标量元组（kind-0 untracked）：按 tuple 口径抛。 */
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
                    /* CPython 的 KeyError 消息是键的 repr（`KeyError: 'zz'`）。 */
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
/* P2（0.340，PYADAMAS_TYPE_TAGS）：带 tag 的迭代物化。tag 有精确信息时
   免探针（关键收益：**未被 RC 索引跟踪的标量元组**也能迭代 —— 旧的
   pa_any_iter_list 靠探针判堆，标量元组探针落空后报 'int' not iterable）。
   tag 6/7（None/bool）与非堆标签按 CPython 口径报 TypeError；UNK 回退
   旧探针路径。 */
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
            /* INT / BOOL / FRAW / FBOX / CLASS / BIG：不可迭代 */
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

/* P2：unknown dict 的 (key, value) 对物化（pprint 递归取键值用）。
   未知值不支持方法调用（.items() 在 unknown 上被 codegen 拒绝），所以
   由运行时按类型码取表。只有 dict 可以；set 用迭代（键即元素）。 */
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
        /* FBOX/STR 不可能是 dict；其它精确堆子类也不是 dict。 */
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
