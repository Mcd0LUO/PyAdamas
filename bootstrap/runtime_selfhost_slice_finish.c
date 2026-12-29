/* Remaining slice/range/str wrappers closing runtime/rt_slice.c (31/31). */
#include "rt_internal.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern int64_t kernel_rt_range_calc_len(int64_t start, int64_t stop, int64_t step);
extern int64_t kernel_rt_slice_del_hit(int64_t i, int64_t lo, int64_t hi, int64_t st);
extern int64_t kernel_rt_slice_del_compact_words(int64_t* data, int64_t n,
                                                 int64_t lo, int64_t hi, int64_t st);
extern int64_t kernel_rt_slice_shift_words(int64_t* data, int64_t src_off,
                                           int64_t dst_off, int64_t count);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static const int64_t pilot_slice_marker = 0;

int64_t pa_is_slice(void* obj) {
    if (!obj) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (rc_index_has(h)) {
        if (h->kind != PYADAMAS_RC_LIST) return 0;
    } else {
        if (!rc_index_off) return 0;
        if ((uintptr_t)obj < 65536 || ((uintptr_t)h & 15) != 0) return 0;
        if (h->kind != PYADAMAS_RC_LIST) return 0;
    }
    PyAdamasList* l = (PyAdamasList*)obj;
    if (l->len != 4 || l->elem_kind != 0 || !l->data) return 0;
    return l->data[0] == (int64_t)(uintptr_t)&pilot_slice_marker;
}
MARK(pa_is_slice);

void* pa_slice_new(int64_t start, int64_t stop, int64_t step) {
    PyAdamasList* l = pa_list_new(4, 0);
    l->len = 4;
    l->data[0] = (int64_t)(uintptr_t)&pilot_slice_marker;
    l->data[1] = start;
    l->data[2] = stop;
    l->data[3] = step;
    return l;
}
MARK(pa_slice_new);

int64_t pa_slice_field(void* obj, int64_t idx) {
    if (!pa_is_slice(obj)) pa_raise_c("TypeError", "slice expected");
    PyAdamasList* l = (PyAdamasList*)obj;
    if (idx < 0 || idx > 2) return 0;
    return l->data[1 + idx];
}
MARK(pa_slice_field);

static inline int64_t sf_total(int64_t start, int64_t stop, int64_t step) {
    if (step > 0) return start >= stop ? 0 : (stop - start + step - 1) / step;
    return start <= stop ? 0 : (start - stop + (-step) - 1) / (-step);
}

void pa_list_slice_assign(PyAdamasList* dst, int64_t start, int64_t stop, int64_t step,
                          PyAdamasList* src) {
    int64_t lo, hi, st;
    slice_bounds(dst->len, start, stop, step, &lo, &hi, &st);
    if (st > 0 && lo > hi) hi = lo;
    int64_t n = sf_total(lo, hi, st);
    int64_t* snap = NULL;
    const int64_t* sv = src->data;
    int64_t slen = src->len;
    if (st != 1 && slen != n) {
        char msg[128];
        snprintf(msg, sizeof msg,
                 "attempt to assign sequence of size %lld to extended slice of size %lld",
                 (long long)slen, (long long)n);
        pa_raise_c("ValueError", msg);
    }
    PyAdamasList* converted = NULL;
    int dk = (int)dst->elem_kind;
    int sk = (int)src->elem_kind;
    if (!slen) sk = dk;
    if (dk != sk && (dk == 4 || sk == 4)) {
        if (dk != 4 && dk != 2 && dk != 3)
            pa_raise_c("TypeError", "cannot store floats in this list");
        converted = pa_list_new(slen, dk == 4 ? 4 : 2);
        pa_rc_temp(converted);
        for (int64_t i = 0; i < slen; ++i) {
            if (dk == 4) {
                pa_list_append(converted, sv[i], sk);
            } else {
                double d;
                memcpy(&d, &sv[i], sizeof d);
                pa_list_append(converted, pa_any_from_f64(d), 2);
            }
        }
        sv = converted->data;
        sk = (int)converted->elem_kind;
    }
    if (src == dst) {
        snap = (int64_t*)malloc(sizeof(int64_t) * (size_t)(slen ? slen : 1));
        if (!snap) panic_c("out of memory");
        if (slen) memcpy(snap, src->data, sizeof(int64_t) * (size_t)slen);
        sv = snap;
    }
    if (sk != 3) {
        if (dk == 3) dst->elem_kind = sk;
        else if (dk != sk) dst->elem_kind = 2;
    }
    if (dst->elem_kind == 2) {
        pa_list_drop_bits(dst);
        if (dk == 0) pa_rc_track(dst);
    }
    int kind = (int)dst->elem_kind;
    int own = list_own_kind(kind);
    int sown = list_own_kind(sk);
    if (sown != 0) {
        for (int64_t i = 0; i < slen; ++i) {
            pa_gc_insert_barrier(sv[i]);
            pa_own_inc(sown, sv[i]);
        }
    }
    if (st != 1) {
        for (int64_t i = 0; i < n; ++i) {
            int64_t idx = lo + i * st;
            int64_t old = dst->data[idx];
            dst->data[idx] = sv[i];
            pa_own_dec(own, old);
        }
        goto done;
    }
    int64_t delta = slen - n;
    if (delta > 0) {
        if (dst->len + delta > dst->cap) {
            int64_t ncap = dst->cap ? dst->cap : 4;
            while (ncap < dst->len + delta) ncap *= 2;
            list_buf_grow(dst, ncap);
        }
        (void)kernel_rt_slice_shift_words(dst->data, hi, hi + delta, dst->len - hi);
        dst->len += delta;
    } else if (delta < 0) {
        if (own != 0)
            for (int64_t i = lo + slen; i < hi; ++i)
                pa_own_dec(own, dst->data[i]);
        (void)kernel_rt_slice_shift_words(dst->data, hi, lo + slen, dst->len - hi);
        dst->len += delta;
    }
    for (int64_t i = 0; i < slen; ++i) {
        int64_t old = i < n ? dst->data[lo + i] : 0;
        dst->data[lo + i] = sv[i];
        if (own != 0 && i < n) pa_own_dec(own, old);
    }
done:
    if (converted) pa_gc_unpin(converted);
    free(snap);
}
MARK(pa_list_slice_assign);

void pa_list_slice_del(PyAdamasList* dst, int64_t start, int64_t stop, int64_t step) {
    int64_t lo, hi, st;
    slice_bounds(dst->len, start, stop, step, &lo, &hi, &st);
    if (st > 0 ? lo >= hi : lo <= hi) return;
    int kind = (int)dst->elem_kind;
    int own = list_own_kind(kind);
    if (own == 0) {
        dst->len = kernel_rt_slice_del_compact_words(dst->data, dst->len, lo, hi, st);
        return;
    }
    int64_t w = 0;
    for (int64_t i = 0; i < dst->len; ++i) {
        if (kernel_rt_slice_del_hit(i, lo, hi, st)) {
            pa_own_dec(own, dst->data[i]);
            continue;
        }
        if (w != i) dst->data[w] = dst->data[i];
        ++w;
    }
    dst->len = w;
    if (kind == 2) pa_list_drop_bits(dst);
}
MARK(pa_list_slice_del);

PyAdamasList* pa_str_to_list(PyAdamasStr* s) {
    PyAdamasList* out = pa_list_new(s->pub, 1);
    pa_gc_pin(out);
    int64_t off = 0;
    while (off < s->len) {
        int n = 0;
        uint32_t cp = str_cp_at(s, off, &n);
        PyAdamasStr* ch;
        if (cp < 0x80) {
            ch = pa_char_str((int64_t)cp);
        } else {
            ch = str_alloc_raw(n);
            memcpy((char*)ch->data, s->data + off, (size_t)n);
            ch->pub = 1;
        }
        pa_list_append(out, (int64_t)ch, 1);
        off += n;
    }
    pa_gc_unpin(out);
    return out;
}
MARK(pa_str_to_list);

PyAdamasList* pa_str_wrap_list(PyAdamasStr* s) {
    PyAdamasList* out = pa_list_new(1, 1);
    pa_rc_inc(s);
    pa_list_append(out, (int64_t)s, 1);
    return out;
}
MARK(pa_str_wrap_list);

PyAdamasRange* pa_range_new(int64_t start, int64_t stop, int64_t step) {
    if (step == 0) pa_raise_c("ValueError", "range() arg 3 must not be zero");
    int64_t n = kernel_rt_range_calc_len(start, stop, step);
    PyAdamasRange* r = (PyAdamasRange*)rc_alloc((int64_t)sizeof(PyAdamasRange), NULL, NULL,
                                                PYADAMAS_RC_RANGE);
    r->start = start;
    r->stop = stop;
    r->step = step;
    r->len = n;
    return r;
}
MARK(pa_range_new);

PyAdamasStr* pa_range_repr(PyAdamasRange* r) {
    char buf[96];
    int n;
    if (r->step == 1)
        n = snprintf(buf, sizeof buf, "range(%lld, %lld)", (long long)r->start,
                     (long long)r->stop);
    else
        n = snprintf(buf, sizeof buf, "range(%lld, %lld, %lld)", (long long)r->start,
                     (long long)r->stop, (long long)r->step);
    return str_new(buf, (int64_t)n);
}
MARK(pa_range_repr);
