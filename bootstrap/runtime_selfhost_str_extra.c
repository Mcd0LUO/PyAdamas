/* P1-1b: remaining str methods (zfill, ljust/rjust/center, removeprefix/removesuffix,
   splitlines, expandtabs, rsplit, startswith/endswith tuple).
   Other opcodes delegate directly to original_pa_str_method. */
#include "rt_internal.h"
#include <stdlib.h>

typedef const uint8_t* Bytes;
extern int64_t kernel_rt_zfill(Bytes src, int64_t n, int64_t pub, int64_t width,
                               uint8_t* out, int64_t capacity);
extern int64_t kernel_rt_justify(Bytes src, int64_t n, int64_t pub, Bytes fill, int64_t flen,
                                 int64_t op, int64_t width, uint8_t* out, int64_t capacity);
extern int64_t kernel_rt_affix_eq(Bytes src, int64_t n, Bytes affix, int64_t m, int64_t suffix);
extern int64_t kernel_rt_expandtabs(Bytes src, int64_t n, int64_t tabs,
                                    uint8_t* out, int64_t capacity);
extern int64_t kernel_rt_line_break(Bytes src, int64_t n, int64_t start,
                                    int64_t* out, int64_t capacity);
extern int64_t kernel_rt_rfind_bytes(Bytes src, int64_t end, Bytes sep, int64_t m);
extern int64_t kernel_rt_rsplit_space_step(Bytes src, int64_t end, int64_t* out, int64_t capacity);

extern __typeof__(pa_str_method) original_pa_str_method;

static void push_str(PyAdamasList* out, PyAdamasStr* item) {
    pa_list_append(out, (int64_t)(uintptr_t)item, 1);
}

static int64_t wrap_zfill(PyAdamasStr* s, int64_t width) {
    int64_t total = kernel_rt_zfill((Bytes)s->data, s->len, s->pub, width, NULL, -1);
    if (total < 0) panic_c("invalid zfill length");
    PyAdamasStr* out = str_alloc_raw(total);
    int64_t wrote = kernel_rt_zfill((Bytes)s->data, s->len, s->pub, width,
                                    (uint8_t*)out->data, total);
    if (wrote != total || out->data[total] != 0) panic_c("invalid zfill output");
    return (int64_t)str_seal_n(out, width > s->pub ? width : s->pub);
}

static int64_t wrap_justify(PyAdamasStr* s, int64_t op, int64_t width, PyAdamasStr* fill) {
    char fbuf[4] = {' ', 0, 0, 0};
    int flen = 1;
    if (fill) {
        if (fill->pub != 1)
            pa_raise_c("TypeError", "The fill character must be exactly one character long");
        flen = 0;
        uint32_t cp = str_cp_at(fill, 0, &flen);
        str_cp_encode(cp, fbuf);
    }
    int64_t total = kernel_rt_justify((Bytes)s->data, s->len, s->pub, (Bytes)fbuf, flen,
                                      op, width, NULL, -1);
    if (total < 0) panic_c("invalid justify length");
    PyAdamasStr* out = str_alloc_raw(total);
    int64_t wrote = kernel_rt_justify((Bytes)s->data, s->len, s->pub, (Bytes)fbuf, flen,
                                      op, width, (uint8_t*)out->data, total);
    if (wrote != total || out->data[total] != 0) panic_c("invalid justify output");
    return (int64_t)str_seal_n(out, width > s->pub ? width : s->pub);
}

static int64_t wrap_remove_affix(PyAdamasStr* s, PyAdamasStr* affix, int64_t suffix) {
    if (!kernel_rt_affix_eq((Bytes)s->data, s->len, (Bytes)affix->data, affix->len, suffix))
        return (int64_t)str_new(s->data, s->len);
    int64_t remain = s->len - affix->len;
    PyAdamasStr* out = str_alloc_raw(remain);
    if (remain > 0) {
        const char* base = suffix ? s->data : (s->data + affix->len);
        memcpy((char*)out->data, base, (size_t)remain);
    }
    return (int64_t)str_seal_n(out, s->pub - affix->pub);
}

static int64_t wrap_affix_any(PyAdamasStr* s, PyAdamasList* cands, int64_t suffix) {
    if (!cands) return 0;
    for (int64_t i = 0; i < cands->len; ++i) {
        PyAdamasStr* affix = (PyAdamasStr*)(uintptr_t)cands->data[i];
        if (!affix) continue;
        if (kernel_rt_affix_eq((Bytes)s->data, s->len, (Bytes)affix->data, affix->len, suffix))
            return 1;
    }
    return 0;
}

static int64_t wrap_expandtabs(PyAdamasStr* s, int64_t tabs) {
    int64_t total = kernel_rt_expandtabs((Bytes)s->data, s->len, tabs, NULL, -1);
    if (total < 0) panic_c("expandtabs: out of memory");
    PyAdamasStr* out = str_alloc_raw(total);
    int64_t wrote = kernel_rt_expandtabs((Bytes)s->data, s->len, tabs,
                                         (uint8_t*)out->data, total);
    if (wrote != total || out->data[total] != 0) panic_c("invalid expandtabs output");
    return (int64_t)str_seal(out);
}

static int64_t wrap_splitlines(PyAdamasStr* s, int keepends) {
    PyAdamasList* out = pa_list_new(4, 1);
    PA_PIN_SCOPE(out);
    int64_t start = 0;
    int64_t brk[2];
    while (start < s->len) {
        if (kernel_rt_line_break((Bytes)s->data, s->len, start, brk, 2) != 2)
            panic_c("invalid line break scan");
        int64_t end = brk[0], next = brk[1];
        int64_t n = (keepends ? next : end) - start;
        push_str(out, str_new(s->data + start, n));
        start = next;
    }
    PA_PIN_RELEASE(out);
    return (int64_t)out;
}

static int64_t wrap_rsplit(PyAdamasStr* s, PyAdamasStr* sep, int64_t maxsplit) {
    if (sep->len == 0) pa_raise_c("ValueError", "empty separator");
    PyAdamasList* out = pa_list_new(8, 1);
    PA_PIN_SCOPE(out);
    int64_t pos = s->len;
    while (maxsplit < 0 || out->len < maxsplit) {
        int64_t k = kernel_rt_rfind_bytes((Bytes)s->data, pos, (Bytes)sep->data, sep->len);
        if (k < 0) break;
        int64_t start = k + sep->len;
        push_str(out, str_new(s->data + start, pos - start));
        pos = k;
    }
    push_str(out, str_new(s->data, pos));
    pa_list_reverse(out);
    PA_PIN_RELEASE(out);
    return (int64_t)out;
}

static int64_t wrap_rsplit_space(PyAdamasStr* s, int64_t maxsplit) {
    PyAdamasList* out = pa_list_new(8, 1);
    PA_PIN_SCOPE(out);
    int64_t e = s->len, done = 0;
    int64_t cap = 8, cnt = 0;
    int64_t* starts = (int64_t*)malloc((size_t)cap * sizeof(int64_t));
    int64_t* ends = (int64_t*)malloc((size_t)cap * sizeof(int64_t));
    if (!starts || !ends) panic_c("rsplit: out of memory");
    int64_t tok[2];
    while (e > 0 && (maxsplit < 0 || done < maxsplit)) {
        int64_t found = kernel_rt_rsplit_space_step((Bytes)s->data, e, tok, 2);
        if (found == 0) {
            e = 0;
            break;
        }
        if (found != 2) panic_c("invalid rsplit scan");
        if (cnt == cap) {
            cap *= 2;
            starts = (int64_t*)realloc(starts, (size_t)cap * sizeof(int64_t));
            ends = (int64_t*)realloc(ends, (size_t)cap * sizeof(int64_t));
            if (!starts || !ends) panic_c("rsplit: out of memory");
        }
        starts[cnt] = tok[0];
        ends[cnt] = tok[1];
        ++cnt;
        ++done;
        e = tok[0];
    }
    if (e > 0) {
        int64_t rem[2];
        int64_t found = kernel_rt_rsplit_space_step((Bytes)s->data, e, rem, 2);
        if (found == 2) push_str(out, str_new(s->data, rem[1]));
    }
    for (int64_t i = cnt - 1; i >= 0; --i)
        push_str(out, str_new(s->data + starts[i], ends[i] - starts[i]));
    free(starts);
    free(ends);
    PA_PIN_RELEASE(out);
    return (int64_t)out;
}

int64_t pilot_str_method_extra(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2) {
    switch (op) {
        case 17: return wrap_zfill(s, a0);
        case 18:
        case 19:
        case 20: return wrap_justify(s, op, a0, (PyAdamasStr*)(uintptr_t)a1);
        case 29: return wrap_remove_affix(s, (PyAdamasStr*)(uintptr_t)a0, 0);
        case 30: return wrap_remove_affix(s, (PyAdamasStr*)(uintptr_t)a0, 1);
        case 31: return wrap_splitlines(s, a0 != 0);
        case 37: return wrap_expandtabs(s, a0);
        case 39: return wrap_rsplit(s, (PyAdamasStr*)(uintptr_t)a0, a1);
        case 41: return wrap_rsplit_space(s, a0);
        case 42: return wrap_affix_any(s, (PyAdamasList*)(uintptr_t)a0, 0);
        case 43: return wrap_affix_any(s, (PyAdamasList*)(uintptr_t)a0, 1);
        default: return original_pa_str_method(s, op, a0, a1, a2);
    }
}
