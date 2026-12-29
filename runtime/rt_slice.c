#include "rt_internal.h"

/* Slice object: 4-slot kind-0 list [marker, start, stop, step]; None uses pa_dyn_none().
   marker is a static C address checked by pa_is_slice. */
static const int64_t pa_slice_marker = 0;

int64_t pa_is_slice(void* obj) {
    if (!obj) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (rc_index_has(h)) {
        if (h->kind != PYADAMAS_RC_LIST) return 0;
    } else {
        // Exact-RC mode skips the live-heap index; slice is an untracked kind-0 list.
        if (!rc_index_off) return 0;
        if ((uintptr_t)obj < 65536 || ((uintptr_t)h & 15) != 0) return 0;
        if (h->kind != PYADAMAS_RC_LIST) return 0;
    }
    PyAdamasList* l = (PyAdamasList*)obj;
    if (l->len != 4 || l->elem_kind != 0 || !l->data) return 0;
    return l->data[0] == (int64_t)(uintptr_t)&pa_slice_marker;
}

void* pa_slice_new(int64_t start, int64_t stop, int64_t step) {
    PyAdamasList* l = pa_list_new(4, 0);
    l->len = 4;
    l->data[0] = (int64_t)(uintptr_t)&pa_slice_marker;
    l->data[1] = start;
    l->data[2] = stop;
    l->data[3] = step;
    return l;
}

int64_t pa_slice_field(void* obj, int64_t idx) {
    if (!pa_is_slice(obj)) pa_raise_c("TypeError", "slice expected");
    PyAdamasList* l = (PyAdamasList*)obj;
    if (idx < 0 || idx > 2) return 0;
    return l->data[1 + idx];
}

/* Map Optional[int] slice bound (raw int or pa_dyn_none()) to INT64_MIN sentinel. */
int64_t pa_slice_bound_opt(int64_t v) {
    if (pa_any_is_none(v)) return INT64_MIN;
    return pa_any_to_i64(v);
}

int64_t pa_str_contains(PyAdamasStr* hay, PyAdamasStr* needle) {
    if (needle->len == 0) return 1;
    if (needle->len > hay->len) return 0;
    return pa_find_bytes(hay->data, hay->len, needle->data, needle->len, 0) >= 0;
}


/* INT64_MIN serves as the omitted-bound sentinel. */
void slice_bounds(int64_t len, int64_t start, int64_t stop, int64_t step,
                         int64_t* out_start, int64_t* out_stop, int64_t* out_step) {
    int has_start = start != INT64_MIN;
    int has_stop = stop != INT64_MIN;
    int has_step = step != INT64_MIN;
    if (!has_step) step = 1;
    if (step == 0) pa_raise_c("ValueError", "slice step cannot be zero");

    if (step > 0) {
        if (!has_start) start = 0;
        else {
            if (start < 0) start += len;
            if (start < 0) start = 0;
            if (start > len) start = len;
        }
        if (!has_stop) stop = len;
        else {
            if (stop < 0) stop += len;
            if (stop < 0) stop = 0;
            if (stop > len) stop = len;
        }
    } else {
        if (!has_start) start = len - 1;
        else {
            if (start < 0) start += len;
            if (start < 0) start = -1;
            if (start >= len) start = len - 1;
        }
        if (!has_stop) stop = -1;
        else {
            if (stop < 0) stop += len;
            if (stop < 0) stop = -1;
            if (stop >= len) stop = len - 1;
        }
    }
    *out_start = start;
    *out_stop = stop;
    *out_step = step;
}

int64_t slice_total(int64_t start, int64_t stop, int64_t step) {
    if (step > 0) {
        if (start >= stop) return 0;
        return (stop - start + step - 1) / step;
    }
    if (start <= stop) return 0;
    return (start - stop + (-step) - 1) / (-step);
}

PyAdamasList* pa_list_slice(PyAdamasList* src, int64_t start, int64_t stop, int64_t step) {
    int64_t lo, hi, st;
    slice_bounds(src->len, start, stop, step, &lo, &hi, &st);
    int64_t count = slice_total(lo, hi, st);
    PyAdamasList* out = pa_list_new(count, src->elem_kind);
    /* Preserve source runtime elem_kind (including kind 4 for unboxed floats). */
    int sk = list_kind_heap(src->elem_kind);
    int sow = list_own_kind(src->elem_kind);
    for (int64_t i = lo; st > 0 ? i < hi : i > hi; i += st) {
        int64_t v = src->data[i];
        if (sow == 1 || sow == 2) pa_own_inc(sow, v);
        pa_list_append(out, v, sk);
    }
    return out;
}

/* Advance st code points (may be negative) from UTF-8 byte offset off; caller ensures bounds. */
static int64_t cp_step(const PyAdamasStr* s, int64_t off, int64_t st) {
    if (st > 0) {
        for (int64_t k = 0; k < st && off < s->len; ++k)
            off += str_seq_len((unsigned char)s->data[off]);
        return off;
    }
    for (int64_t k = 0; k < -st && off > 0; ++k) off = str_prev_cp(s, off);
    return off;
}

/* Slice str in code-point space (pub), then convert bounds to byte offsets (O(bytes) scan for step 1). */
PyAdamasStr* pa_str_slice(PyAdamasStr* src, int64_t start, int64_t stop, int64_t step) {
    int64_t lo, hi, st;
    slice_bounds(src->pub, start, stop, step, &lo, &hi, &st);
    int64_t count = slice_total(lo, hi, st);
    /* Fast paths for full-string slice (shared ref) and single-code-point slice (interned char). */
    if (st == 1 && lo == 0 && hi == src->pub) {
        pa_rc_inc(src);
        return src;
    }
    if (count == 1) {
        int64_t off = str_cp_to_byte(src, lo);
        int n = 0;
        uint32_t cp = str_cp_at(src, off, &n);
        if (cp < 0x80) return pa_char_str((int64_t)cp);
        PyAdamasStr* one = str_alloc_raw(n);
        memcpy((char*)one->data, src->data + off, (size_t)n);
        return str_seal_n(one, 1);
    }
    if (count == 0) return str_new("", 0);
    /* Compute both byte offsets in a single monotonic pass when step > 0. */
    int64_t blo = str_cp_to_byte(src, lo);
    if (st == 1) {
        int64_t bhi = str_cp_to_byte(src, hi);
        if (bhi == src->len) {
            PyAdamasStr* view = pa_str_suffix_view(src, blo, count);
            if (view) return view;
        }
        PyAdamasStr* out = str_alloc_raw(bhi - blo);
        memcpy((char*)out->data, src->data + blo, (size_t)(bhi - blo));
        return str_seal_n(out, count);
    }
    /* Non-unit step: pass 1 measures output bytes, pass 2 copies selected code points. */
    int64_t need = 0;
    {
        int64_t off = blo;
        for (int64_t k = 0; k < count; ++k) {
            need += str_seq_len((unsigned char)src->data[off]);
            off = cp_step(src, off, st);
        }
    }
    PyAdamasStr* out = str_alloc_raw(need);
    char* p = (char*)out->data;
    int64_t j = 0;
    int64_t off = blo;
    for (int64_t k = 0; k < count; ++k) {
        int n = str_seq_len((unsigned char)src->data[off]);
        memcpy(p + j, src->data + off, (size_t)n);
        j += n;
        off = cp_step(src, off, st);
    }
    return str_seal_n(out, count);
}

/* Bytes slice operates purely on byte offsets (pub == len). */
PyAdamasStr* pa_bytes_slice(PyAdamasStr* src, int64_t start, int64_t stop, int64_t step) {
    int64_t lo, hi, st;
    slice_bounds(src->len, start, stop, step, &lo, &hi, &st);
    int64_t count = slice_total(lo, hi, st);
    if (st == 1 && lo == 0 && hi == src->len) {
        pa_rc_inc(src);
        return src;
    }
    if (st == 1 && hi == src->len) {
        PyAdamasStr* view = pa_str_suffix_view(src, lo, count);
        if (view) return view;
    }
    PyAdamasStr* out = str_alloc_raw(count);
    if (st == 1) {
        if (count) memcpy((char*)out->data, src->data + lo, (size_t)count);
        return str_seal_n(out, count);
    }
    char* p = (char*)out->data;
    int64_t j = 0;
    for (int64_t i = lo; st > 0 ? i < hi : i > hi; i += st) p[j++] = src->data[i];
    return str_seal_n(out, count);
}

/* Slice assign transfers/retains src refs for kind 1; snapshots if src == dst. */
void pa_list_slice_assign(PyAdamasList* dst, int64_t start, int64_t stop, int64_t step,
                            PyAdamasList* src) {
    int64_t lo, hi, st;
    slice_bounds(dst->len, start, stop, step, &lo, &hi, &st);
    /* With step 1 and start > stop, the slice is empty and insertion happens at start (CPython). */
    if (st > 0 && lo > hi) hi = lo;
    int64_t n = slice_total(lo, hi, st);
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
    /* Convert before mutating dst; unwind cleans up the temporary list on error. */
    PyAdamasList* converted = NULL;
    int dk = (int)dst->elem_kind;
    int sk = (int)src->elem_kind;
    if (!slen) sk = dk;
    if (dk != sk && (dk == 4 || sk == 4)) {
        /* Box unboxed values in untyped empty lists so later mixed writes stay safe. */
        if (dk != 4 && dk != 2 && dk != 3)
            pa_raise_c("TypeError", "cannot store floats in this list");
        converted = pa_list_new(slen, dk == 4 ? 4 : 2);
        pa_rc_temp(converted);
        for (int64_t i = 0; i < slen; ++i) {
            if (dk == 4) {
                /* Share int conversion and dynamic numeric unboxing with append. */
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
    // Merge element kinds: adopt src kind if dst is untyped (3); widen to conservative 2
    // when either is 2 or kinds conflict (0/1).
    if (sk != 3) {
        if (dk == 3) dst->elem_kind = sk;
        else if (dk != sk) dst->elem_kind = 2;
    }
    /* Discard kind2 bitmap after moving/overwriting elements; link promoted kind0->2 list into GC chain. */
    if (dst->elem_kind == 2) {
        pa_list_drop_bits(dst);
        if (dk == 0) pa_rc_track(dst);
    }
    int kind = (int)dst->elem_kind;
    /* kind 4 (unboxed doubles) has no heap out-edges, like kind 0. */
    int own = list_own_kind(kind);
    int sown = list_own_kind(sk);
    /* Snapshot source refs on self-assignment before overwriting dst. */
    if (sown != 0) {
        for (int64_t i = 0; i < slen; ++i) {
            pa_gc_insert_barrier(sv[i]);
            pa_own_inc(sown, sv[i]);
        }
    }
    if (st != 1) {
        for (int64_t i = 0; i < n; ++i) {
            int64_t idx = lo + i * st;
            int64_t v = sv[i];
            int64_t old = dst->data[idx];
            dst->data[idx] = v;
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
        memmove(&dst->data[hi + delta], &dst->data[hi],
                sizeof(int64_t) * (size_t)(dst->len - hi));
        dst->len += delta;
    } else if (delta < 0) {
        // Release old elements in [lo+slen, hi) before memmove overwrites them.
        if (own != 0)
            for (int64_t i = lo + slen; i < hi; ++i)
                pa_own_dec(own, dst->data[i]);
        memmove(&dst->data[lo + slen], &dst->data[hi],
                sizeof(int64_t) * (size_t)(dst->len - hi));
        dst->len += delta;
    }
    for (int64_t i = 0; i < slen; ++i) {
        int64_t v = sv[i];
        int64_t old = i < n ? dst->data[lo + i] : 0;
        dst->data[lo + i] = v;
        // memmove duplicates tail elements into [hi, hi+delta) without adding refs;
        // only the original [lo, hi) slice is owned and released here.
        if (own != 0 && i < n) pa_own_dec(own, old);
    }
done:
    if (converted) pa_gc_unpin(converted);
    free(snap);
}

/* Delete selected slice indices in place (supports extended steps). */
void pa_list_slice_del(PyAdamasList* dst, int64_t start, int64_t stop, int64_t step) {
    int64_t lo, hi, st;
    slice_bounds(dst->len, start, stop, step, &lo, &hi, &st);
    if (st > 0 ? lo >= hi : lo <= hi) return;  /* empty range */
    int kind = (int)dst->elem_kind;
    int own = list_own_kind(kind);
    int64_t w = 0;
    for (int64_t i = 0; i < dst->len; ++i) {
        int hit = st > 0 ? (i >= lo && i < hi && (i - lo) % st == 0)
                         : (i <= lo && i > hi && (lo - i) % (-st) == 0);
        if (hit) {
            if (own != 0) pa_own_dec(own, dst->data[i]);
            continue;
        }
        if (w != i) dst->data[w] = dst->data[i];
        ++w;
    }
    dst->len = w;
    if (kind == 2) pa_list_drop_bits(dst);  /* bitmap invalid after shift */
}

/* Split str into code points in a single O(n) byte-cursor pass. */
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
        pa_list_append(out, (int64_t)ch, 1);  /* elements are heap strs */
        off += n;
    }
    pa_gc_unpin(out);
    return out;
}

/* Iterating bytes yields ints in 0..255. */
PyAdamasList* pa_bytes_to_list(PyAdamasStr* s) {
    PyAdamasList* out = pa_list_new(s->len, 0);
    for (int64_t i = 0; i < s->len; ++i)
        pa_list_append(out, (int64_t)(unsigned char)s->data[i], 0);
    return out;
}

/* list[int] -> bytes; raises ValueError for out-of-range elements. */
PyAdamasStr* pa_bytes_from_list(PyAdamasList* items) {
    int64_t n = items ? items->len : 0;
    PyAdamasStr* s = str_alloc_raw(n);
    char* out = (char*)s->data;
    for (int64_t i = 0; i < n; ++i) {
        int64_t v = pa_list_get(items, i);
        if (v < 0 || v > 255) pa_raise_c("ValueError", "bytes must be in range(0, 256)");
        out[i] = (char)(unsigned char)v;
    }
    return str_seal_n(s, n);  /* bytes: pub == byte length */
}

/* bytes(n): n zero bytes. */
PyAdamasStr* pa_bytes_zeros(int64_t n) {
    if (n < 0) {
        pa_raise_c("ValueError", "negative count");
        return NULL;
    }
    if (n == 0) return str_new_bytes("", 0);
    PyAdamasStr* s = str_alloc_raw(n);
    /* str_alloc_raw leaves payload uninitialized; zero-fill explicitly. */
    memset((char*)s->data, 0, (size_t)n);
    return str_seal_n(s, n);
}

/* Wrap a single string into [s]. */
PyAdamasList* pa_str_wrap_list(PyAdamasStr* s) {
    PyAdamasList* out = pa_list_new(1, 1);
    pa_rc_inc(s);
    pa_list_append(out, (int64_t)s, 1);
    return out;
}


/* Lazy range storing only start/stop/step; elements are computed on demand. */
PyAdamasRange* pa_range_new(int64_t start, int64_t stop, int64_t step) {
    if (step == 0) pa_raise_c("ValueError", "range() arg 3 must not be zero");
    int64_t n;
    // Use (stop - start - 1) / step + 1 to reduce overflow risk at boundaries.
    if (step > 0)
        n = stop > start ? (stop - start - 1) / step + 1 : 0;
    else
        n = stop < start ? (start - stop - 1) / (-step) + 1 : 0;
    PyAdamasRange* r = (PyAdamasRange*)rc_alloc((int64_t)sizeof(PyAdamasRange), NULL, NULL,
                                        PYADAMAS_RC_RANGE);
    r->start = start;
    r->stop = stop;
    r->step = step;
    r->len = n;
    return r;
}

int64_t pa_range_len(PyAdamasRange* r) { return r->len; }

int64_t pa_range_first(PyAdamasRange* r) { return r->start; }

int64_t pa_range_step(PyAdamasRange* r) { return r->step; }

int64_t pa_range_stop(PyAdamasRange* r) { return r->stop; }

int64_t pa_range_get(PyAdamasRange* r, int64_t i) {
    if (i < 0) i += r->len;
    if (i < 0 || i >= r->len)
        pa_raise_c("IndexError", "range object index out of range");
    return r->start + i * r->step;
}

int64_t pa_range_contains(PyAdamasRange* r, int64_t v) {
    if (r->len == 0) return 0;
    if (r->step > 0) {
        if (v < r->start || v >= r->stop) return 0;
    } else {
        if (v > r->start || v <= r->stop) return 0;
    }
    return ((v - r->start) % r->step) == 0 ? 1 : 0;
}

int64_t pa_range_eq(PyAdamasRange* a, PyAdamasRange* b) {
    if (a == b) return 1;
    if (a->len != b->len) return 0;
    if (a->len == 0) return 1;
    if (a->start != b->start) return 0;
    if (a->len == 1) return 1;
    return a->step == b->step ? 1 : 0;
}

int64_t pa_range_sum_i64(PyAdamasRange* r, int64_t start) {
    int64_t s = start;
    for (int64_t i = 0; i < r->len; ++i) s += r->start + i * r->step;
    return s;
}

double pa_range_sum_f64(PyAdamasRange* r, double start) {
    double s = start;
    for (int64_t i = 0; i < r->len; ++i) s += (double)(r->start + i * r->step);
    return s;
}

int64_t pa_range_min_i64(PyAdamasRange* r) {
    if (r->len == 0) pa_raise_c("ValueError", "min() iterable argument is empty");
    return r->step > 0 ? r->start : r->start + (r->len - 1) * r->step;
}

int64_t pa_range_max_i64(PyAdamasRange* r) {
    if (r->len == 0) pa_raise_c("ValueError", "max() iterable argument is empty");
    return r->step > 0 ? r->start + (r->len - 1) * r->step : r->start;
}

int64_t pa_range_any(PyAdamasRange* r) {
    for (int64_t i = 0; i < r->len; ++i)
        if (r->start + i * r->step) return 1;
    return 0;
}

int64_t pa_range_all(PyAdamasRange* r) {
    for (int64_t i = 0; i < r->len; ++i)
        if (!(r->start + i * r->step)) return 0;
    return 1;
}

/* Materialize a range into a list. */
PyAdamasList* pa_range_to_list(PyAdamasRange* r) {
    PyAdamasList* out = pa_list_new(r->len, 0);
    for (int64_t i = 0; i < r->len; ++i)
        pa_list_append(out, r->start + i * r->step, 0);
    return out;
}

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
