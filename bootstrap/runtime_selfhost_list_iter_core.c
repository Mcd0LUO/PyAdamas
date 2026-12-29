/* Remaining zip/enumerate/any_as_list wrappers from runtime/rt_list_iter.c. */
#include "rt_internal.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

extern int64_t kernel_rt_zip_min_len(const int64_t* lens, int64_t k);
extern int64_t kernel_rt_zip_pair_kind(int64_t oa, int64_t ob);
extern int64_t kernel_rt_zip_all_kind(const int64_t* owns, int64_t k);
extern int64_t kernel_rt_enum_pair_kind(int64_t sk);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

PyAdamasList* pa_any_as_list(int64_t v) {
    if (!v) pa_raise_c("TypeError", "cannot iterate over None");
    int64_t pv = v;
    if (pa_nanbox_is_ptr(pv)) pv = pa_nanbox_untag_ptr(pv);
    if (!pa_unknown_is_heap(pv))
        pa_raise_c("TypeError", "int object is not iterable");
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)pv - (uint64_t)PYADAMAS_RC_HDR);
    switch (h->kind) {
        case PYADAMAS_RC_LIST:
            return pa_list_copy((PyAdamasList*)(uintptr_t)pv);
        case PYADAMAS_RC_STR:
            return pa_str_to_list((PyAdamasStr*)(uintptr_t)pv);
        case PYADAMAS_RC_DICT:
            return pa_dict_keys((PyAdamasDict*)(uintptr_t)pv);
        default:
            pa_raise_c("TypeError", "zip(*...) argument is not a supported iterable");
    }
}
MARK(pa_any_as_list);

static PyAdamasList* li_zip_star_columns(PyAdamasList* rows) {
    PyAdamasList* lists = pa_list_new(rows->len, 1);
    pa_gc_pin(lists);
    for (int64_t i = 0; i < rows->len; ++i) {
        PyAdamasList* sub = pa_any_as_list(rows->data[i]);
        pa_rc_inc(sub);
        pa_list_append(lists, (int64_t)(uintptr_t)sub, 1);
        pa_rc_dec(sub);
    }
    return lists;
}

static void li_zip_strict_fail(int64_t argi, int64_t ncur, int64_t n0) {
    char rel[64];
    if (argi == 2)
        snprintf(rel, sizeof rel, "argument 1");
    else
        snprintf(rel, sizeof rel, "arguments 1-%lld", (long long)(argi - 1));
    char msg[256];
    snprintf(msg, sizeof msg, "zip() argument %lld is %s than %s",
             (long long)argi, ncur < n0 ? "shorter" : "longer", rel);
    pa_raise_c("ValueError", msg);
}

static int li_zip_strict_mismatch(PyAdamasList* rows, int64_t* argi, int64_t* ncur, int64_t* n0) {
    if (!rows || rows->len < 2) return 0;
    PyAdamasList* first = (PyAdamasList*)(uintptr_t)rows->data[0];
    int64_t base = first ? first->len : 0;
    for (int64_t i = 1; i < rows->len; ++i) {
        PyAdamasList* cur = (PyAdamasList*)(uintptr_t)rows->data[i];
        int64_t nc = cur ? cur->len : 0;
        if (nc != base) {
            *argi = i + 1;
            *ncur = nc;
            *n0 = base;
            return 1;
        }
    }
    return 0;
}

PyAdamasList* pa_zip_star(PyAdamasList* rows) {
    PyAdamasList* lists = li_zip_star_columns(rows);
    PyAdamasList* out = pa_zipn_list(lists);
    pa_gc_unpin(lists);
    pa_rc_dec(lists);
    return out;
}
MARK(pa_zip_star);

PyAdamasList* pa_enumerate_list_start(PyAdamasList* seq, int64_t start) {
    int64_t n = seq->len;
    PyAdamasList* out = pa_list_new(n, 1);
    pa_gc_pin(out);
    int pk = (int)kernel_rt_enum_pair_kind((int64_t)seq->elem_kind);
    for (int64_t i = 0; i < n; ++i) {
        int64_t ev = seq->data[i];
        PyAdamasList* pair = pa_list_new(2, pk);
        pair->len = 2;
        pair->data[0] = start + i;
        pair->data[1] = ev;
        pa_own_inc(list_own_kind(seq->elem_kind), ev);
        pa_rc_inc(pair);
        pa_list_append(out, (int64_t)pair, 1);
    }
    pa_gc_unpin(out);
    return out;
}
MARK(pa_enumerate_list_start);

PyAdamasList* pa_enumerate_list(PyAdamasList* seq) {
    return pa_enumerate_list_start(seq, 0);
}
MARK(pa_enumerate_list);

PyAdamasList* pa_zipn_list(PyAdamasList* rows) {
    if (!rows || rows->len == 0) return pa_list_new(0, 1);
    int64_t k = rows->len;
    int64_t* lens = (int64_t*)malloc(sizeof(int64_t) * (size_t)k);
    int64_t* oks = (int64_t*)malloc(sizeof(int64_t) * (size_t)k);
    if (!lens || !oks) {
        free(lens);
        free(oks);
        pa_raise_c("MemoryError", "zip");
    }
    for (int64_t i = 0; i < k; ++i) {
        PyAdamasList* c = (PyAdamasList*)(uintptr_t)rows->data[i];
        if (!c) {
            free(lens);
            free(oks);
            return pa_list_new(0, 1);
        }
        lens[i] = c->len;
        oks[i] = list_own_kind(c->elem_kind);
    }
    int64_t n = kernel_rt_zip_min_len(lens, k);
    int pk = (int)kernel_rt_zip_all_kind(oks, k);
    free(lens);
    PyAdamasList* out = pa_list_new(n, 1);
    pa_gc_pin(out);
    pa_gc_pin(rows);
    for (int64_t i = 0; i < n; ++i) {
        PyAdamasList* tup = pa_list_new(k, pk);
        tup->len = k;
        for (int64_t j = 0; j < k; ++j) {
            PyAdamasList* c = (PyAdamasList*)(uintptr_t)rows->data[j];
            int64_t v = c->data[i];
            tup->data[j] = v;
            if (oks[j] == 1) pa_rc_inc((void*)(uintptr_t)v);
        }
        pa_rc_inc(tup);
        pa_list_append(out, (int64_t)tup, 1);
    }
    pa_gc_unpin(rows);
    pa_gc_unpin(out);
    free(oks);
    return out;
}
MARK(pa_zipn_list);

PyAdamasList* pa_zip2_list(PyAdamasList* a, PyAdamasList* b) {
    int64_t n = a->len < b->len ? a->len : b->len;
    int oa = list_own_kind(a->elem_kind), ob = list_own_kind(b->elem_kind);
    int pk = (int)kernel_rt_zip_pair_kind(oa, ob);
    PyAdamasList* out = pa_list_new(n, 1);
    pa_gc_pin(out);
    for (int64_t i = 0; i < n; ++i) {
        int64_t x = a->data[i], y = b->data[i];
        PyAdamasList* pair = pa_list_new(2, pk);
        pair->len = 2;
        pair->data[0] = x;
        pair->data[1] = y;
        if (pk != 0) {
            pa_own_inc(oa, x);
            pa_own_inc(ob, y);
        }
        pa_rc_inc(pair);
        pa_list_append(out, (int64_t)pair, 1);
    }
    pa_gc_unpin(out);
    return out;
}
MARK(pa_zip2_list);

PyAdamasList* pa_zipn_list_strict(PyAdamasList* rows, int64_t strict) {
    if (strict) {
        int64_t argi = 0, ncur = 0, n0 = 0;
        if (li_zip_strict_mismatch(rows, &argi, &ncur, &n0))
            li_zip_strict_fail(argi, ncur, n0);
    }
    return pa_zipn_list(rows);
}
MARK(pa_zipn_list_strict);

PyAdamasList* pa_zip2_list_strict(PyAdamasList* a, PyAdamasList* b, int64_t strict) {
    if (strict && a->len != b->len)
        li_zip_strict_fail(2, b->len, a->len);
    return pa_zip2_list(a, b);
}
MARK(pa_zip2_list_strict);
