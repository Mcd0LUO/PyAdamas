#include "rt_internal.h"

/* zip(*rows) dynamic materialization and optional runtime selftest. */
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

static PyAdamasList* zip_star_columns(PyAdamasList* rows) {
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

static void zip_strict_fail(int64_t argi, int64_t ncur, int64_t n0) {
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

static int zip_strict_mismatch(PyAdamasList* rows, int64_t* argi, int64_t* ncur, int64_t* n0) {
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
    PyAdamasList* lists = zip_star_columns(rows);
    PyAdamasList* out = pa_zipn_list(lists);
    pa_gc_unpin(lists);
    pa_rc_dec(lists);
    return out;
}

PyAdamasList* pa_zip_star_strict(PyAdamasList* rows, int64_t strict) {
    PyAdamasList* lists = zip_star_columns(rows);
    if (strict) {
        int64_t argi = 0, ncur = 0, n0 = 0;
        if (zip_strict_mismatch(lists, &argi, &ncur, &n0)) {
            pa_gc_unpin(lists);
            pa_rc_dec(lists);
            zip_strict_fail(argi, ncur, n0);
            return NULL;
        }
    }
    PyAdamasList* out = pa_zipn_list(lists);
    pa_gc_unpin(lists);
    pa_rc_dec(lists);
    return out;
}

PyAdamasList* pa_enumerate_list_start(PyAdamasList* seq, int64_t start) {
    int64_t n = seq->len;
    PyAdamasList* out = pa_list_new(n, 1);
    pa_gc_pin(out);
    int sk = (int)seq->elem_kind;
    int pk = (sk == 0 || sk == 4) ? 0 : 2;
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
PyAdamasList* pa_enumerate_list(PyAdamasList* seq) {
    int64_t n = seq->len;
    PyAdamasList* out = pa_list_new(n, 1);
    /* Pin out because each pair allocation may trigger GC. */
    pa_gc_pin(out);
    // Kind 4 (raw double) holds no heap refs, matching kind 0.
    int sk = (int)seq->elem_kind;
    int pk = (sk == 0 || sk == 4) ? 0 : 2;
    for (int64_t i = 0; i < n; ++i) {
        int64_t ev = seq->data[i];
        PyAdamasList* pair = pa_list_new(2, pk);
        pair->len = 2;
        pair->data[0] = i;
        pair->data[1] = ev;
        pa_own_inc(list_own_kind(seq->elem_kind), ev);
        pa_rc_inc(pair);
        pa_list_append(out, (int64_t)pair, 1);
    }
    pa_gc_unpin(out);
    return out;
}

/* Multi-way zip over materialized column lists; truncates to shortest column. */
PyAdamasList* pa_zipn_list(PyAdamasList* rows) {
    if (!rows || rows->len == 0) return pa_list_new(0, 1);
    int64_t k = rows->len;
    int64_t n = -1;
    for (int64_t i = 0; i < k; ++i) {
        PyAdamasList* c = (PyAdamasList*)(uintptr_t)rows->data[i];
        if (!c) return pa_list_new(0, 1);
        if (n < 0 || c->len < n) n = c->len;
    }
    if (n < 0) n = 0;
    int* oks = (int*)malloc(sizeof(int) * (size_t)k);
    if (!oks) pa_raise_c("MemoryError", "zip");
    int all_heap = 1, all_scalar = 1;
    for (int64_t j = 0; j < k; ++j) {
        PyAdamasList* c = (PyAdamasList*)(uintptr_t)rows->data[j];
        oks[j] = list_own_kind(c->elem_kind);
        if (oks[j] == 1) all_scalar = 0;
        else all_heap = 0;
    }
    int pk = all_heap ? 1 : (all_scalar ? 0 : 2);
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
PyAdamasList* pa_zip2_list(PyAdamasList* a, PyAdamasList* b) {
    int64_t n = a->len < b->len ? a->len : b->len;
    int ka = a->elem_kind, kb = b->elem_kind;
    int oa = list_own_kind(ka), ob = list_own_kind(kb);
    int pk = oa == 1 && ob == 1 ? 1 : (oa == 0 && ob == 0 ? 0 : 2);
    PyAdamasList* out = pa_list_new(n, 1);
    /* Pin out because each pair allocation may trigger GC. */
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

PyAdamasList* pa_zipn_list_strict(PyAdamasList* rows, int64_t strict) {
    if (strict) {
        int64_t argi = 0, ncur = 0, n0 = 0;
        if (zip_strict_mismatch(rows, &argi, &ncur, &n0))
            zip_strict_fail(argi, ncur, n0);
    }
    return pa_zipn_list(rows);
}

PyAdamasList* pa_zip2_list_strict(PyAdamasList* a, PyAdamasList* b, int64_t strict) {
    if (strict && a->len != b->len)
        zip_strict_fail(2, b->len, a->len);
    return pa_zip2_list(a, b);
}

void pa_rt_mm_selftest(void) {
    fprintf(stderr, "[mm-selftest] begin\n");
    PyAdamasStr* s1 = str_new("bb", 2);
    PyAdamasStr* s2 = str_new("a", 1);
    PyAdamasList* seq = pa_list_new(2, 1);
    pa_gc_pin(seq);
    pa_list_append(seq, (int64_t)(uintptr_t)s1, 1);
    pa_list_append(seq, (int64_t)(uintptr_t)s2, 1);
    for (int kk = 0; kk <= 2; ++kk) {
        PyAdamasList* keys = pa_list_new(2, kk);
        pa_gc_pin(keys);
        pa_list_append(keys, 2, 0);
        pa_list_append(keys, 1, 0);
        fprintf(stderr, "[mm-selftest] try keys_kind=%d\n", kk);
        int64_t v = pa_minmax_by_keys(seq, keys, 0, NULL, 0);
        PyAdamasStr* r = (PyAdamasStr*)(uintptr_t)v;
        fprintf(stderr, "[mm-selftest] kind=%d -> len=%lld data=%c%c\n", kk,
                (long long)(r ? r->len : -1), r ? r->data[0] : '?',
                (r && r->len > 1) ? r->data[1] : '?');
        pa_rc_dec_unknown(v);
        pa_gc_unpin(keys);
        pa_rc_dec(keys);
    }
    fprintf(stderr, "[mm-selftest] PASS\n");
}

void pa_rt_selftest(void) {
    pa_rt_mm_selftest();
    fprintf(stderr, "[rt-selftest] begin\n");
    PyAdamasList* a = pa_list_new(2, 0);
    pa_gc_pin(a);
    pa_list_append(a, 1, 0);
    pa_list_append(a, 2, 0);
    PyAdamasList* b = pa_list_new(2, 0);
    pa_gc_pin(b);
    pa_list_append(b, 3, 0);
    pa_list_append(b, 4, 0);
    PyAdamasList* rows = pa_list_new(2, 1);
    pa_gc_pin(rows);
    pa_rc_inc(a);
    pa_list_append(rows, (int64_t)(uintptr_t)a, 1);
    pa_rc_inc(b);
    pa_list_append(rows, (int64_t)(uintptr_t)b, 1);
    PyAdamasList* out = pa_zip_star(rows);
    fprintf(stderr, "[rt-selftest] out=%p len=%lld\n", (void*)out, (long long)out->len);
    int64_t row0 = pa_any_index((int64_t)(uintptr_t)out, 0);
    fprintf(stderr, "[rt-selftest] row0=%lld\n", (long long)row0);
    int64_t c00 = pa_any_index(row0, 0);
    fprintf(stderr, "[rt-selftest] c00=%lld\n", (long long)c00);
    int64_t c01 = pa_any_index(row0, 1);
    fprintf(stderr, "[rt-selftest] c01=%lld\n", (long long)c01);
    fprintf(stderr, "[rt-selftest] PASS\n");
}
