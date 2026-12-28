#include "rt_list_internal.h"

typedef struct {
    PyAdamasList *a, *b;
    int64_t next;
} ListEqFrame;

/* Return -1 for an unequal-identity list pair that needs a child walk. */
static int eq_step(int ka, int64_t a, int kb, int64_t b, ListEqFrame* child) {
    if (ka == 0 && kb == 0) return a == b;
    if (ka == 4 || kb == 4 || !ka || !kb)
        return pa_num_cmp_words(a, ka, b, kb) == 0;
    if (a == b) return 1;
    int cmp = pa_num_cmp_words(a, 3, b, 3);
    if (cmp != PA_NUM_NONNUMERIC) return cmp == 0;
    if (!pa_unknown_is_heap(a) || !pa_unknown_is_heap(b)) return 0;
    if (pa_nanbox_is_ptr(a)) a = pa_nanbox_untag_ptr(a);
    if (pa_nanbox_is_ptr(b)) b = pa_nanbox_untag_ptr(b);
    PyAdamasRc* ha = (PyAdamasRc*)(uintptr_t)((uint64_t)a - (uint64_t)PYADAMAS_RC_HDR);
    PyAdamasRc* hb = (PyAdamasRc*)(uintptr_t)((uint64_t)b - (uint64_t)PYADAMAS_RC_HDR);
    if (ha->kind == PYADAMAS_RC_INSTANCE && hb->kind == PYADAMAS_RC_INSTANCE) {
        void* fn = pa_instance_dunder_fn((void*)(uintptr_t)a, 0);
        if (fn) {
            void* left = (void*)(uintptr_t)a;
            void* right = (void*)(uintptr_t)b;
            PA_PIN_SCOPE(left);
            PA_PIN_SCOPE(right);
            return ((int64_t (*)(int64_t, int64_t))fn)(a, b) ? 1 : 0;
        }
        return 0;
    }
    if (ha->kind == PYADAMAS_RC_STR && hb->kind == PYADAMAS_RC_STR)
        return pa_str_eq((PyAdamasStr*)a, (PyAdamasStr*)b) != 0;
    if (ha->kind == PYADAMAS_RC_LIST && hb->kind == PYADAMAS_RC_LIST) {
        child->a = (PyAdamasList*)(uintptr_t)a;
        child->b = (PyAdamasList*)(uintptr_t)b;
        child->next = 0;
        return -1;
    }
    return 0;
}

/* Only active pairs are cycles. Popped siblings may legitimately share a DAG.
   Keep the traversal off the vthread call stack, even for deep input. */
static int eq_lists(ListEqFrame child) {
    ListEqFrame local[8], *stack = local;
    size_t used = 0, cap = sizeof local / sizeof local[0];
    int result = -1;
    for (;;) {
        if (result < 0) {
            if (child.a->len != child.b->len) return 0;
            for (size_t i = 0; i < used; ++i)
                if (stack[i].a == child.a && stack[i].b == child.b) return 0;
            /* User comparisons may detach a parent or raise. Temp roots also
               unwind on exceptions, unlike C cleanup attributes on longjmp. */
            pa_gc_pin(child.a);
            pa_gc_pin(child.b);
            if (used == cap) {
                if (cap > SIZE_MAX / 2 / sizeof *stack) panic_c("list comparison too deep");
                cap *= 2;
                void* storage = pa_buffer_new((int64_t)(cap * sizeof *stack / sizeof(int64_t)), 0);
                pa_rc_temp(storage);
                ListEqFrame* next = pa_buffer_data(storage);
                memcpy(next, stack, used * sizeof *stack);
                stack = next;
            }
            stack[used++] = child;
        }
        while (used) {
            ListEqFrame* frame = &stack[used - 1];
            if (frame->a->len != frame->b->len) return 0;
            if (frame->next < frame->a->len) break;
            --used;
            pa_gc_unpin(frame->b);
            pa_gc_unpin(frame->a);
        }
        if (!used) return 1;
        ListEqFrame* top = &stack[used - 1];
        int64_t i = top->next++;
        result = eq_step(top->a->elem_kind, top->a->data[i],
                         top->b->elem_kind, top->b->data[i], &child);
        if (!result) return 0;
    }
}

int unknown_kind_value_eq(int64_t a, int64_t b, int depth) {
    (void)depth; /* Retain the existing runtime entry signature. */
    ListEqFrame child;
    int result = eq_step(3, a, 3, b, &child);
    if (result >= 0) return result;
    int64_t mark = pa_rc_mark();
    int equal = eq_lists(child);
    pa_rc_cleanup(mark);
    return equal;
}

int list_value_eq(int64_t kind, int64_t a, int64_t b) {

    if (kind == 1) return pa_str_eq((PyAdamasStr*)a, (PyAdamasStr*)b) != 0;
    /* kind 4 = bigint: compare by value. */
    if (kind == 4) return pa_big_cmp((PyAdamasBig*)a, (PyAdamasBig*)b) == 0;
    if (kind == 2) {
        double x, y;
        memcpy(&x, &a, sizeof x);
        memcpy(&y, &b, sizeof y);
        return x == y;
    }
    if (kind == 3) return unknown_kind_value_eq(a, b, 0);
    if (kind == 5) return pa_num_cmp_i64_f64(b, f64_of(a)) == 0;
    if (kind == 6) return pa_num_cmp_i64_f64(a, f64_of(b)) == 0;
    if (kind == 7 || kind == 8) return pa_num_cmp_words(a, kind == 7 ? 4 : 0, b, 3) == 0;
    return a == b;
}

int64_t pa_list_contains(PyAdamasList* l, int64_t v, int64_t kind) {
    for (int64_t i = 0; i < l->len; ++i)
        if (l->elem_kind == 4 && kind == 3
                ? pa_num_cmp_words(l->data[i], 4, v, 3) == 0
                : list_value_eq(kind, l->data[i], v)) return 1;
    return 0;
}


/* Type-specialized membership checks skipping cmp_kind dispatch. */
int64_t pa_list_contains_i64(PyAdamasList* l, int64_t v) {
    for (int64_t i = 0; i < l->len; ++i)
        if (l->data[i] == v) return 1;
    return 0;
}

int64_t pa_list_contains_f64(PyAdamasList* l, double v) {
    for (int64_t i = 0; i < l->len; ++i) {
        double e;
        memcpy(&e, &l->data[i], sizeof e);
        if (e == v) return 1;
    }
    return 0;
}

int64_t pa_list_contains_str(PyAdamasList* l, PyAdamasStr* v) {
    for (int64_t i = 0; i < l->len; ++i)
        if (pa_str_eq((PyAdamasStr*)(uintptr_t)l->data[i], v)) return 1;
    return 0;
}
/* Recursive equality: F/I specify the float/integer order for mixed numeric slots. */
int chain_elem_eq(int kind, int64_t x, int64_t y, const uint8_t* chain, int64_t len,
                  int64_t level) {
    if (kind == 's') return pa_str_eq((PyAdamasStr*)x, (PyAdamasStr*)y) != 0;
    if (kind == 'b') return pa_big_cmp((PyAdamasBig*)x, (PyAdamasBig*)y) == 0;
    if (kind == 'f') {
        double a, b;
        memcpy(&a, &x, sizeof a);
        memcpy(&b, &y, sizeof b);
        return a == b;
    }
    if (kind == 'l') {
        if (level + 1 >= len) return x == y;
        return chain_list_eq((PyAdamasList*)x, (PyAdamasList*)y, chain, len, level + 1);
    }
    if (kind == 'd') {
        if (level + 1 >= len) return x == y;
        return chain_dict_eq((PyAdamasDict*)x, (PyAdamasDict*)y, chain, len, level + 1);
    }
    if (kind == 't') {
        if (level + 1 >= len) return x == y;
        return chain_set_eq((PyAdamasDict*)x, (PyAdamasDict*)y, chain, len, level + 1);
    }
    if (kind == 'F') return pa_num_cmp_i64_f64(y, f64_of(x)) == 0;
    if (kind == 'I') return pa_num_cmp_i64_f64(x, f64_of(y)) == 0;
    if (kind == 0x78) return unknown_kind_value_eq(x, y, 0);
    return x == y;
}

int64_t chain_list_eq(PyAdamasList* a, PyAdamasList* b, const uint8_t* chain, int64_t len,
                      int64_t level) {
    if (a == b) return 1;
    if (!a || !b) return 0;
    if (a->len != b->len) return 0;
    int kind = (level < len) ? chain[level] : 'x';
    for (int64_t i = 0; i < a->len; ++i) {
        if (kind == 'x' && (a->elem_kind == 4 || b->elem_kind == 4)) {
            if (pa_num_cmp_words(a->data[i], a->elem_kind, b->data[i], b->elem_kind) != 0)
                return 0;
        } else if (!chain_elem_eq(kind, a->data[i], b->data[i], chain, len, level)) return 0;
    }
    return 1;
}

int64_t pa_list_eq(PyAdamasList* a, PyAdamasList* b, PyAdamasStr* chain) {
    return chain_list_eq(a, b, (const uint8_t*)chain->data, chain->len, 0);
}

int64_t pa_list_index(PyAdamasList* l, int64_t v, int64_t kind, int64_t start,
                      int64_t stop) {
    const int64_t n = l->len;
    int64_t b = start;
    int64_t e = stop;
    if (b < 0) b += n;
    if (b < 0) b = 0;
    if (e < 0) e += n;
    if (e > n) e = n;
    for (int64_t i = b; i < e; ++i)
        if (l->elem_kind == 4 && kind == 3
                ? pa_num_cmp_words(l->data[i], 4, v, 3) == 0
                : list_value_eq(kind, l->data[i], v)) return i;
    pa_raise_c("ValueError", "value is not in list");
}

int64_t pa_list_count(PyAdamasList* l, int64_t v, int64_t kind) {
    int64_t n = 0;
    for (int64_t i = 0; i < l->len; ++i)
        if (l->elem_kind == 4 && kind == 3
                ? pa_num_cmp_words(l->data[i], 4, v, 3) == 0
                : list_value_eq(kind, l->data[i], v)) ++n;
    return n;
}
