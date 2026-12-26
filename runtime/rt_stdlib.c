// Runtime helpers for stdlib operations specialized by element ownership kind at call sites.
#include "rt_internal.h"

/* itertools.chain.from_iterable: dispatch child iterables by runtime RC kind (list/tuple/range). */
PyAdamasList* pa_iter_chain_from_iterable(PyAdamasList* outer) {
    PyAdamasList* out = pa_list_new(0, 2);
    /* Pin out across CPYFLOAT box allocations while flattening floats. */
    PA_PIN_SCOPE(out);
    for (int64_t i = 0; i < outer->len; ++i) {
        int64_t v = outer->data[i];
        if (!pa_unknown_is_heap(v))
            pa_raise_c("TypeError", "itertools.chain.from_iterable() got a non-iterable element");
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        if (h->kind == PYADAMAS_RC_LIST) {
            PyAdamasList* src = (PyAdamasList*)(uintptr_t)v;
            /* Re-box raw doubles from list[float] into CPYFLOAT when flattening into kind-2 dynamic list. */
            if (src->elem_kind == 4) {
                for (int64_t k = 0; k < src->len; ++k) {
                    double d;
                    memcpy(&d, &src->data[k], sizeof d);
                    pa_list_append(out, pa_any_from_f64(d), 2);
                }
                continue;
            }
            for (int64_t k = 0; k < src->len; ++k) {
                int64_t e = src->data[k];
                if (src->elem_kind == 1) pa_rc_inc((void*)(uintptr_t)e);
                else if (src->elem_kind == 2) pa_rc_inc_unknown(e);
                pa_list_append(out, e, 2);
            }
            continue;
        }
        if (h->kind == PYADAMAS_RC_RANGE) {
            PyAdamasRange* r = (PyAdamasRange*)(uintptr_t)v;
            int64_t n = pa_range_len(r), st = pa_range_first(r), step = pa_range_step(r);
            for (int64_t k = 0; k < n; ++k) pa_list_append(out, st + k * step, 2);
            continue;
        }
        pa_raise_c("TypeError", "itertools.chain.from_iterable() got a non-iterable element");
    }
    PA_PIN_RELEASE(out);
    return out;
}

PyAdamasList* pa_itertools_chain(PyAdamasList* a, PyAdamasList* b, int64_t elem_kind) {
    PyAdamasList* out = pa_list_new(a->len + b->len, elem_kind);
    pa_list_extend(out, a);
    pa_list_extend(out, b);
    return out;
}

PyAdamasList* pa_itertools_repeat(int64_t v, int64_t n, int64_t elem_kind) {
    if (n < 0) n = 0;
    PyAdamasList* out = pa_list_new(n, elem_kind);
    for (int64_t i = 0; i < n; ++i) {
        pa_own_inc(elem_kind, v);
        pa_list_append(out, v, elem_kind);  /* elem_kind indicates heap ownership */
    }
    return out;
}

// Push a tuple (PyAdamasList) onto outer kind-1 list; inner tuple uses elem_kind.
static void iter_push_tuple(PyAdamasList* out, const int64_t* vals, int64_t n,
                            int64_t elem_kind) {
    PyAdamasList* tup = pa_list_new(n, elem_kind);
    for (int64_t i = 0; i < n; ++i) {
        pa_own_inc(elem_kind, vals[i]);
        pa_list_append(tup, vals[i], elem_kind);
    }
    pa_list_append(out, (int64_t)tup, 1);  /* tuple is always heap */
}

// seqs is a caller-created kind-0 list holding source list pointers.
static PyAdamasList* iter_seq_at(PyAdamasList* seqs, int64_t i) {
    return (PyAdamasList*)seqs->data[i];
}

PyAdamasList* pa_itertools_product(PyAdamasList* seqs, int64_t elem_kind, int64_t repeat) {
    const int64_t orig_n = seqs->len;
    if (repeat < 0) repeat = 0;
    if (orig_n != 0 && repeat > INT64_MAX / orig_n) repeat = 1; /* degrade to 1 on overflow */
    int64_t n = orig_n * repeat;
    int64_t total = 1;
    int has_empty = 0;
    for (int64_t i = 0; i < n; ++i) {
        int64_t len = iter_seq_at(seqs, i % orig_n)->len;
        if (len == 0) {
            has_empty = 1;
            total = 0;
            break;
        }
        if (total > INT64_MAX / len) {
            total = 0;  // unknown scale; grow on demand
            break;
        }
        total *= len;
    }
    PyAdamasList* out = pa_list_new(total > (1 << 20) ? 0 : total, 1);
    // Scope-guard out as a GC root across iter_push_tuple allocations.
    PA_PIN_SCOPE(out);
    if (n == 0) {
        int64_t none = 0;
        iter_push_tuple(out, &none, 0, elem_kind);
        PA_PIN_RELEASE(out);
        return out;
    }
    // Empty product if any input is empty (avoids non-terminating carry).
    if (has_empty) {
        PA_PIN_RELEASE(out);
        return out;
    }
    int64_t* idx = (int64_t*)calloc((size_t)n, sizeof(int64_t));
    // calloc guards against uninitialized reads on the empty boundary.
    PA_FREE_SCOPE(idx);
    int64_t* vals = (int64_t*)calloc((size_t)n, sizeof(int64_t));
    PA_FREE_SCOPE(vals);
    if (!idx || !vals) panic_c("out of memory");
    while (1) {
        for (int64_t i = 0; i < n; ++i) vals[i] = iter_seq_at(seqs, i % orig_n)->data[idx[i]];
        iter_push_tuple(out, vals, n, elem_kind);
        int64_t k = n - 1;
        while (k >= 0 && ++idx[k] == iter_seq_at(seqs, k % orig_n)->len) {
            idx[k] = 0;
            --k;
        }
        if (k < 0) break;
    }
    PA_PIN_RELEASE(out);
    return out;
}

static void iter_perm_rec(PyAdamasList* pool, int64_t r, int64_t depth, int64_t* used,
                          int64_t* cur, PyAdamasList* out, int64_t elem_kind) {
    if (depth == r) {
        iter_push_tuple(out, cur, r, elem_kind);
        return;
    }
    for (int64_t i = 0; i < pool->len; ++i) {
        if (used[i]) continue;
        used[i] = 1;
        cur[depth] = pool->data[i];
        iter_perm_rec(pool, r, depth + 1, used, cur, out, elem_kind);
        used[i] = 0;
    }
}

PyAdamasList* pa_itertools_permutations(PyAdamasList* pool, int64_t r,
                                        int64_t elem_kind) {
    int64_t n = pool->len;
    if (r < 0) r = n;  /* -1 means r was omitted; explicit negatives fail in lowering. */
    PyAdamasList* out = pa_list_new(0, 1);
    if (r > n) return out;
    int64_t* used = (int64_t*)calloc((size_t)(n ? n : 1), sizeof(int64_t));
    int64_t* cur = (int64_t*)malloc((size_t)(r ? r : 1) * sizeof(int64_t));
    if (!used || !cur) panic_c("out of memory");
    /* Pin out across recursive tuple allocations. */
    pa_gc_pin(out);
    iter_perm_rec(pool, r, 0, used, cur, out, elem_kind);
    pa_gc_unpin(out);
    free(used);
    free(cur);
    return out;
}

static void iter_comb_rec(PyAdamasList* pool, int64_t r, int64_t start, int64_t depth,
                          int64_t* cur, PyAdamasList* out, int64_t elem_kind,
                          int64_t replacement) {
    if (depth == r) {
        iter_push_tuple(out, cur, r, elem_kind);
        return;
    }
    for (int64_t i = start; i < pool->len; ++i) {
        cur[depth] = pool->data[i];
        iter_comb_rec(pool, r, replacement ? i : i + 1, depth + 1, cur, out, elem_kind,
                      replacement);
    }
}

PyAdamasList* pa_itertools_combinations(PyAdamasList* pool, int64_t r,
                                        int64_t elem_kind) {
    if (r < 0) pa_raise_c("ValueError", "r must be non-negative");
    PyAdamasList* out = pa_list_new(0, 1);
    if (r > pool->len) return out;
    int64_t* cur = (int64_t*)malloc((size_t)(r ? r : 1) * sizeof(int64_t));
    if (!cur) panic_c("out of memory");
    pa_gc_pin(out);
    iter_comb_rec(pool, r, 0, 0, cur, out, elem_kind, 0);
    pa_gc_unpin(out);
    free(cur);
    return out;
}

PyAdamasList* pa_itertools_combinations_wr(PyAdamasList* pool, int64_t r,
                                           int64_t elem_kind) {
    if (r < 0) pa_raise_c("ValueError", "r must be non-negative");
    PyAdamasList* out = pa_list_new(0, 1);
    int64_t* cur = (int64_t*)malloc((size_t)(r ? r : 1) * sizeof(int64_t));
    if (!cur) panic_c("out of memory");
    pa_gc_pin(out);
    iter_comb_rec(pool, r, 0, 0, cur, out, elem_kind, 1);
    pa_gc_unpin(out);
    free(cur);
    return out;
}

PyAdamasList* pa_itertools_zip_longest(PyAdamasList* seqs, int64_t elem_kind) {
    int64_t n = seqs->len;
    int64_t maxlen = 0;
    for (int64_t i = 0; i < n; ++i) {
        int64_t len = iter_seq_at(seqs, i)->len;
        if (len > maxlen) maxlen = len;
    }
    PyAdamasList* out = pa_list_new(maxlen, 1);
    int64_t* vals = (int64_t*)malloc((size_t)(n ? n : 1) * sizeof(int64_t));
    if (!vals) panic_c("out of memory");
    /* Pin out across iter_push_tuple allocations. */
    pa_gc_pin(out);
    for (int64_t row = 0; row < maxlen; ++row) {
        for (int64_t i = 0; i < n; ++i) {
            PyAdamasList* s = iter_seq_at(seqs, i);
            // Pad shorter sequence with None (0); iter_push_tuple skips retaining 0.
            vals[i] = row < s->len ? s->data[row] : 0;
        }
        iter_push_tuple(out, vals, n, elem_kind);
    }
    pa_gc_unpin(out);
    free(vals);
    return out;
}

PyAdamasList* pa_itertools_accumulate(PyAdamasList* xs, int64_t is_float) {
    /* Tag pure-double results as kind 4 so dynamic printing formats floats. */
    PyAdamasList* out = pa_list_new(xs->len, is_float ? 4 : xs->elem_kind);
    if (is_float) {
        double acc = 0.0;
        const double* d = (const double*)xs->data;
        for (int64_t i = 0; i < xs->len; ++i) {
            acc += d[i];
            double* o = (double*)out->data;
            o[i] = acc;
            out->len = i + 1;
        }
        return out;
    }
    int64_t acc = 0;
    for (int64_t i = 0; i < xs->len; ++i) {
        acc += xs->data[i];
        // Retain element before inserting into a heap-owning list.
        pa_own_inc(out->elem_kind, acc);
        pa_list_append(out, acc, 0);  /* acc is integer */
    }
    return out;
}

/* Sequence repetition (str/list * n) via single allocation and bulk copy. */
PyAdamasStr* pa_str_repeat(PyAdamasStr* s, int64_t n) {
    int64_t len = s ? s->len : 0;
    int64_t pub = s ? s->pub : 0;
    if (n < 0) n = 0;
    if (len == 0 || n == 0) return str_new("", 0);
    if (len > INT64_MAX / n) panic_c("string repeat: result too large");
    PyAdamasStr* out = str_alloc_raw(len * n);
    char* d = (char*)out->data;
    for (int64_t i = 0; i < n; ++i) memcpy(d + i * len, s->data, (size_t)len);
    return str_seal_n(out, pub * n);
}

/* Bytes repetition (pub == len == byte count). */
PyAdamasStr* pa_bytes_repeat(PyAdamasStr* s, int64_t n) {
    int64_t len = s ? s->len : 0;
    if (n < 0) n = 0;
    if (len == 0 || n == 0) return str_new_bytes("", 0);
    if (len > INT64_MAX / n) panic_c("string repeat: result too large");
    PyAdamasStr* out = str_alloc_raw(len * n);
    char* d = (char*)out->data;
    for (int64_t i = 0; i < n; ++i) memcpy(d + i * len, s->data, (size_t)len);
    return str_seal_n(out, len * n);
}

PyAdamasList* pa_list_repeat(PyAdamasList* l, int64_t n) {
    int64_t len = l ? l->len : 0;
    int kind = l ? (int)l->elem_kind : 0;
    if (n < 0) n = 0;
    if (len == 0 || n == 0) return pa_list_new(0, kind);
    if (len > INT64_MAX / n) panic_c("list repeat: result too large");
    int64_t total = len * n;
    PyAdamasList* out = pa_list_new(total > (1 << 20) ? 0 : total, kind);
    for (int64_t rep = 0; rep < n; ++rep) {
        for (int64_t i = 0; i < len; ++i) {
            int64_t v = l->data[i];
            pa_own_inc(kind, v);
            pa_list_append(out, v, kind == 3 ? 2 : kind);
        }
    }
    return out;
}

/* Base64 encode/decode intrinsics for stdlib/base64.py. */
static int b64val(unsigned char c) {
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return c - 'a' + 26;
    if (c >= '0' && c <= '9') return c - '0' + 52;
    if (c == '+' || c == '-') return 62;
    if (c == '/' || c == '_') return 63;
    return -1;
}

PyAdamasStr* pa_b64encode(PyAdamasStr* data, int64_t urlsafe) {
    static const char kStd[] =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    static const char kUrl[] =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    const char* tab = urlsafe ? kUrl : kStd;
    int64_t n = data ? data->len : 0;
    const unsigned char* p = (const unsigned char*)(data && data->data ? data->data : "");
    int64_t rem = n % 3;
    PyAdamasStr* out = str_alloc_raw((n / 3) * 4 + (rem ? 4 : 0));
    char* d = (char*)out->data;
    int64_t i = 0, oi = 0;
    while (i + 2 < n) {
        uint32_t v = ((uint32_t)p[i] << 16) | ((uint32_t)p[i + 1] << 8) | p[i + 2];
        d[oi++] = tab[(v >> 18) & 63];
        d[oi++] = tab[(v >> 12) & 63];
        d[oi++] = tab[(v >> 6) & 63];
        d[oi++] = tab[v & 63];
        i += 3;
    }
    if (rem == 1) {
        uint32_t v = (uint32_t)p[i] << 16;
        d[oi++] = tab[(v >> 18) & 63];
        d[oi++] = tab[(v >> 12) & 63];
        d[oi++] = '=';
        d[oi++] = '=';
    } else if (rem == 2) {
        uint32_t v = ((uint32_t)p[i] << 16) | ((uint32_t)p[i + 1] << 8);
        d[oi++] = tab[(v >> 18) & 63];
        d[oi++] = tab[(v >> 12) & 63];
        d[oi++] = tab[(v >> 6) & 63];
        d[oi++] = '=';
    }
    return str_seal_n(out, oi);  /* ASCII output */
}

PyAdamasStr* pa_b64decode(PyAdamasStr* data) {
    int64_t n = data ? data->len : 0;
    const unsigned char* p = (const unsigned char*)(data && data->data ? data->data : "");
    PyAdamasStr* out = str_alloc_raw((n / 4 + 1) * 3);
    char* d = (char*)out->data;
    int64_t oi = 0;
    uint32_t acc = 0;
    int bits = 0;
    /* Discard non-alphabet characters (CPython validate=False default); reject ndata % 4 == 1. */
    int64_t ndata = 0;
    for (int64_t i = 0; i < n; ++i) {
        unsigned char c = p[i];
        if (c == '=') continue;
        int v = b64val(c);
        if (v < 0) continue;   /* skip non-alphabet chars (newlines/whitespace/etc.) */
        ++ndata;
        acc = (acc << 6) | (uint32_t)v;
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            d[oi++] = (char)((acc >> bits) & 255);
            acc &= (1u << bits) - 1;
        }
    }
    if (ndata % 4 == 1)
        pa_raise_c("ValueError",
                   "Invalid base64-encoded string: number of data characters "
                   "cannot be 1 more than a multiple of 4");
    out->len = oi;
    return str_seal_n(out, oi);  /* bytes: pub == byte length */
}

PyAdamasDict* pa_collections_counter(PyAdamasList* src, int64_t key_kind, int64_t key_own) {
    // Treat untyped empty kind 3 conservatively as 2.
    int sk = src->elem_kind == 3 ? 2 : (int)src->elem_kind;
    if (sk > key_own) key_own = sk;
    PyAdamasDict* d = pa_dict_new(key_kind, key_own, 0, -1, -1);
    for (int64_t i = 0; i < src->len; ++i) {
        int64_t k = src->data[i];
        int64_t c = pa_dict_get_or(d, k, 0);
        // dict_set consumes the caller key reference when key_own != 0.
        pa_own_inc(key_own, k);
        pa_dict_set(d, k, c + 1);
    }
    return d;
}

typedef struct {
    int64_t key;
    int64_t val;
    int64_t idx;
} CountPair;

static int cmp_pair(const void* x, const void* y) {
    const CountPair* a = (const CountPair*)x;
    const CountPair* b = (const CountPair*)y;
    if (a->val != b->val) return a->val > b->val ? -1 : 1;
    return a->idx < b->idx ? -1 : (a->idx > b->idx ? 1 : 0);
}

PyAdamasList* pa_collections_most_common(PyAdamasDict* d, int64_t n) {
    int64_t m = d->len;
    CountPair* arr = (CountPair*)malloc(sizeof(CountPair) * (size_t)(m ? m : 1));
    if (!arr) panic_c("out of memory");
    for (int64_t i = 0; i < m; ++i) {
        arr[i].key = pa_dict_key_at(d, i);
        arr[i].val = pa_dict_val_at(d, i);
        arr[i].idx = i;
    }
    qsort(arr, (size_t)m, sizeof(CountPair), cmp_pair);
    int64_t take = m;
    if (n >= 0 && n < take) take = n;
    int tk = (d->key_own == 1 && d->val_own == 1)
                 ? 1
                 : ((d->key_own == 0 && d->val_own == 0) ? 0 : 2);
    PyAdamasList* out = pa_list_new(take, 1);
    /* Pin out across tuple allocations. */
    pa_gc_pin(out);
    for (int64_t i = 0; i < take; ++i) {
        PyAdamasList* tup = pa_list_new(2, tk);
        int th = tk == 2 ? 2 : tk;  /* avoid bitmap churn */
        pa_own_inc(d->key_own, arr[i].key);
        pa_list_append(tup, arr[i].key, th);
        pa_own_inc(d->val_own, arr[i].val);
        pa_list_append(tup, arr[i].val, th);
        pa_list_append(out, (int64_t)tup, 1);
    }
    pa_gc_unpin(out);
    free(arr);
    return out;
}

/* zip_longest with explicit fillvalue (0 means None). */
PyAdamasList* pa_itertools_zip_longest_fill(PyAdamasList* seqs, int64_t elem_kind,
                                            int64_t fill) {
    int64_t n = seqs->len;
    int64_t maxlen = 0;
    for (int64_t i = 0; i < n; ++i) {
        int64_t len = iter_seq_at(seqs, i)->len;
        if (len > maxlen) maxlen = len;
    }
    PyAdamasList* out = pa_list_new(maxlen, 1);
    int64_t* vals = (int64_t*)malloc((size_t)(n ? n : 1) * sizeof(int64_t));
    if (!vals) panic_c("out of memory");
    pa_gc_pin(out);
    for (int64_t row = 0; row < maxlen; ++row) {
        for (int64_t i = 0; i < n; ++i) {
            PyAdamasList* s = iter_seq_at(seqs, i);
            vals[i] = row < s->len ? s->data[row] : fill;
        }
        iter_push_tuple(out, vals, n, elem_kind);
    }
    pa_gc_unpin(out);
    free(vals);
    return out;
}
