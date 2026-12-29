/* Remaining string method and byte-length wrappers closing
   runtime/rt_str_methods.c (6/6) and runtime/rt_str_bytes.c (7/7). */
#include "rt_str_common.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef const uint8_t* Bytes;
extern int64_t kernel_rt_capwords(Bytes src, int64_t n, uint8_t* out, int64_t cap);
extern int64_t kernel_rt_cp_scan(Bytes src, int64_t n, int64_t idx, int64_t* out, int64_t cap);
extern int64_t kernel_rt_cp_decode(Bytes src, int64_t n, int64_t off, int64_t* out, int64_t cap);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

int64_t pa_len_bytes(PyAdamasStr* s) { return s ? s->len : 0; }
MARK(pa_len_bytes);

PyAdamasStr* pa_str_capwords(PyAdamasStr* s) {
    PyAdamasStr* out = str_alloc_raw(s->len);
    int64_t wrote = kernel_rt_capwords((Bytes)s->data, s->len, (uint8_t*)out->data, s->len);
    if (wrote < 0 || wrote > s->len) panic_c("invalid capwords output");
    ((char*)out->data)[wrote] = '\0';
    out->len = wrote;
    return str_seal(out);
}
MARK(pa_str_capwords);

PyAdamasStr* pa_str_char_at(PyAdamasStr* s, int64_t i) {
    if (i < 0) i += s->pub;
    if (i < 0 || i >= s->pub) pa_raise_c("IndexError", "string index out of range");
    if (s->pub == s->len) return pa_char_str((unsigned char)s->data[i]);
    int64_t info[2] = {0, 0};
    int64_t cp = kernel_rt_cp_scan((Bytes)s->data, s->len, i, info, 2);
    if (cp < 0) panic_c("invalid string index scan");
    if (cp < 0x80) return pa_char_str(cp);
    return pa_cp_str((uint32_t)cp);
}
MARK(pa_str_char_at);

PyAdamasStr* pa_str_char_at_cursor(PyAdamasStr* s, int64_t i, PyAdamasStrCursor* cur) {
    if (i < 0) i += s->pub;
    if (i < 0 || i >= s->pub) pa_raise_c("IndexError", "string index out of range");
    if (s->pub == s->len) return pa_char_str((unsigned char)s->data[i]);
    int64_t off = 0;
    int64_t width = 0;
    int64_t cp = 0;
    if (cur && i == cur->cp + 1 && cur->off >= 0 && cur->off <= s->len) {
        int64_t wbuf[1] = {0};
        off = cur->off;
        cp = kernel_rt_cp_decode((Bytes)s->data, s->len, off, wbuf, 1);
        if (cp < 0) panic_c("invalid string cursor decode");
        width = wbuf[0];
    } else {
        int64_t sbuf[2] = {0, 0};
        cp = kernel_rt_cp_scan((Bytes)s->data, s->len, i, sbuf, 2);
        if (cp < 0) panic_c("invalid string index scan");
        off = sbuf[0];
        width = sbuf[1];
    }
    if (cur) {
        cur->cp = i;
        cur->off = off + width;
    }
    if (cp < 0x80) return pa_char_str(cp);
    return pa_cp_str((uint32_t)cp);
}
MARK(pa_str_char_at_cursor);

static inline void split_push(PyAdamasList* out, const char* bytes, int64_t n, int packed) {
    if (packed) pa_strvec_push_span(out, bytes, n);
    else sm_push_str(out, str_new(bytes, n));
}

static int64_t pilot_split_to(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int packed) {
    if (op == 8) {
        int64_t count = 0;
        int64_t i = 0;
        while (i < s->len) {
            while (i < s->len && sm_is_space(s->data[i])) ++i;
            if (i >= s->len) break;
            ++count;
            while (i < s->len && !sm_is_space(s->data[i])) ++i;
        }
        PyAdamasList* out = pa_list_new(count, 1);
        PA_PIN_SCOPE(out);
        i = 0;
        while (i < s->len) {
            while (i < s->len && sm_is_space(s->data[i])) ++i;
            if (i >= s->len) break;
            int64_t b = i;
            while (i < s->len && !sm_is_space(s->data[i])) ++i;
            split_push(out, s->data + b, i - b, packed);
        }
        PA_PIN_RELEASE(out);
        return (int64_t)(uintptr_t)out;
    }
    PyAdamasStr* sep = (PyAdamasStr*)(uintptr_t)a0;
    int64_t maxsplit = a1;
    if (sep->len == 0) pa_raise_c("ValueError", "empty separator");
    PyAdamasList* out = pa_list_new(8, 1);
    PA_PIN_SCOPE(out);
    int64_t i = 0;
    int64_t done = 0;
    while (i <= s->len) {
        if (maxsplit >= 0 && done >= maxsplit) break;
        int64_t j = pa_find_bytes(s->data, s->len, sep->data, sep->len, i);
        if (j < 0) break;
        split_push(out, s->data + i, j - i, packed);
        i = j + sep->len;
        ++done;
    }
    split_push(out, s->data + i, s->len - i, packed);
    PA_PIN_RELEASE(out);
    return (int64_t)(uintptr_t)out;
}

int64_t pa_strvec_split(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2) {
    (void)a2;
    return pilot_split_to(s, op, a0, a1, pa_strvec_enabled);
}
MARK(pa_strvec_split);

/* Read-only split returns packed borrowed spans when the source qualifies. */
static PyAdamasList* pilot_split_spans(PyAdamasStr* src, int64_t op, PyAdamasStr* sep,
                                       int64_t limit) {
    if (!pa_text_span_on || src->len < 256 || src->len > UINT32_MAX ||
        (op == 9 && (!sep || !sep->len)) || pa_rc_atomic_enabled) return NULL;
    PyAdamasRc* h = (PyAdamasRc*)src - 1;
    if (h->rc != PYADAMAS_RC_IMMORTAL && (pa_str_is_view(h) ||
        !(h->marked & (PYADAMAS_RC_UNTRACKED | PYADAMAS_RC_LEAF)))) return NULL;
    PyAdamasList* out = NULL;
    int64_t count = 0;
    for (int pass = 0; pass < 2; ++pass) {
        int64_t start = 0, fields = 0, retained = 0;
        while (start <= src->len) {
            int64_t end;
            if (op == 8) {
                while (start < src->len && sm_is_space(src->data[start])) ++start;
                if (start == src->len) break;
                end = start;
                while (end < src->len && !sm_is_space(src->data[end])) ++end;
            } else {
                end = limit < 0 || fields < limit
                          ? pa_find_bytes(src->data, src->len, sep->data, sep->len, start)
                          : -1;
                if (end < 0) end = src->len;
            }
            int64_t n = end - start;
            if (!pass) {
                if (n > INT16_MAX) return NULL;
                retained += n;
            } else {
                int64_t pub = src->pub == src->len ? n : str_count_cp(src->data + start, n);
                out->data[fields] = pa_text_word((size_t)start, n, pub);
            }
            ++fields;
            if (end == src->len) break;
            start = end + (op == 8 ? 1 : sep->len);
        }
        if (!pass) {
            if (fields < 16 || 2 * (retained + 8 * fields) < src->len) return NULL;
            if (h->rc != PYADAMAS_RC_IMMORTAL && h->size > 2 * (retained + 8 * fields + 32))
                return NULL;
            count = fields;
            pa_rc_inc(src);
            out = pa_list_new(count, 1);
            PaTextArena* a = calloc(1, sizeof(*a));
            if (!a) panic_c("out of memory");
            a->owner = src;
            out->heap_bits = (uint64_t*)a;
            out->elem_kind = PA_STRVEC_KIND;
        }
    }
    out->len = count;
    return out;
}

int64_t pa_strvec_split_read(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2) {
    PyAdamasList* spans = pilot_split_spans(s, op, (PyAdamasStr*)(uintptr_t)a0, a1);
    return spans ? (int64_t)(uintptr_t)spans : pa_strvec_split(s, op, a0, a1, a2);
}
MARK(pa_strvec_split_read);
