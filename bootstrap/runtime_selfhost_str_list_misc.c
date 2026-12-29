/* Batch E: byte search, str.partition/rpartition, and zip(strict=True) checks.
   Matches runtime/rt_str.c and runtime/rt_list_iter.c. */
#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE 1
#endif
#include "rt_internal.h"
#include <stdlib.h>
#include <string.h>

extern int64_t kernel_rt_find_bytes_fwd(const uint8_t* base, int64_t n,
                                        const uint8_t* pat, int64_t m, int64_t start);
extern int64_t kernel_rt_find_bytes_rev(const uint8_t* base, int64_t n,
                                        const uint8_t* pat, int64_t m);
extern int64_t kernel_rt_zip_first_mismatch(const int64_t* lens, int64_t k);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

int64_t pa_find_bytes(const char* base, int64_t n, const char* pat, int64_t m, int64_t from) {
    if (m <= 0) return from <= n ? from : -1;
    if (from < 0) from = 0;
    int64_t last = n - m;
    if (from > last) return -1;
#if defined(__linux__)
    if (m >= 256) {
        const char* first = (const char*)memchr(base + from, pat[0], (size_t)(last - from + 1));
        if (!first) return -1;
        const char* hit = (const char*)memmem(first, (size_t)(n - (first - base)), pat, (size_t)m);
        return hit ? (int64_t)(hit - base) : -1;
    }
#endif
    return kernel_rt_find_bytes_fwd((const uint8_t*)base, n, (const uint8_t*)pat, m, from);
}
MARK(pa_find_bytes);

PyAdamasList* pa_str_partition(PyAdamasStr* s, PyAdamasStr* sep, int64_t from_right) {
    if (!sep || sep->len == 0)
        pa_raise_c("ValueError", "empty separator");
    int64_t at;
    if (from_right)
        at = kernel_rt_find_bytes_rev((const uint8_t*)s->data, s->len,
                                      (const uint8_t*)sep->data, sep->len);
    else
        at = kernel_rt_find_bytes_fwd((const uint8_t*)s->data, s->len,
                                      (const uint8_t*)sep->data, sep->len, 0);
    PyAdamasStr* a;
    PyAdamasStr* b;
    PyAdamasStr* c;
    if (at < 0) {
        if (from_right) {
            a = str_new("", 0);
            b = str_new("", 0);
            c = s;
        } else {
            a = s;
            b = str_new("", 0);
            c = str_new("", 0);
        }
    } else {
        a = str_new(s->data, at);
        b = sep;
        c = str_new(s->data + at + sep->len, s->len - at - sep->len);
    }
    pa_rc_inc(a);
    pa_rc_inc(b);
    pa_rc_inc(c);
    PyAdamasList* out = pa_tuple_new_filled(3, 1, (int64_t)(uintptr_t)a,
                                            (int64_t)(uintptr_t)b,
                                            (int64_t)(uintptr_t)c, 0);
    pa_rc_dec(a);
    pa_rc_dec(b);
    pa_rc_dec(c);
    return out;
}
MARK(pa_str_partition);

static void zip_strict_fail_pilot(int64_t argi, int64_t ncur, int64_t n0) {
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

PyAdamasList* pa_zip_star_strict(PyAdamasList* rows, int64_t strict) {
    PyAdamasList* lists = pa_list_new(rows->len, 1);
    pa_gc_pin(lists);
    for (int64_t i = 0; i < rows->len; ++i) {
        PyAdamasList* sub = pa_any_as_list(rows->data[i]);
        pa_rc_inc(sub);
        pa_list_append(lists, (int64_t)(uintptr_t)sub, 1);
        pa_rc_dec(sub);
    }
    if (strict && lists->len >= 2) {
        int64_t k = lists->len;
        int64_t* lens = (int64_t*)malloc(sizeof(int64_t) * (size_t)k);
        if (!lens) panic_c("out of memory");
        for (int64_t i = 0; i < k; ++i) {
            PyAdamasList* cur = (PyAdamasList*)(uintptr_t)lists->data[i];
            lens[i] = cur ? cur->len : 0;
        }
        int64_t bad = kernel_rt_zip_first_mismatch(lens, k);
        if (bad > 0) {
            int64_t ncur = lens[bad - 1];
            int64_t n0 = lens[0];
            free(lens);
            pa_gc_unpin(lists);
            pa_rc_dec(lists);
            zip_strict_fail_pilot(bad, ncur, n0);
            return NULL;
        }
        free(lens);
    }
    PyAdamasList* out = pa_zipn_list(lists);
    pa_gc_unpin(lists);
    pa_rc_dec(lists);
    return out;
}
MARK(pa_zip_star_strict);
