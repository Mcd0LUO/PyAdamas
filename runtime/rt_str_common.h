#ifndef PA_RT_STR_COMMON_H
#define PA_RT_STR_COMMON_H

#include "rt_internal.h"

/* Stateless primitives shared by the text and bytes dispatchers. */
static inline int sm_is_space(char c) {
    return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\v' || c == '\f';
}
static inline char sm_lower(char c) {
    return (c >= 'A' && c <= 'Z') ? (char)(c - 'A' + 'a') : c;
}
static inline char sm_upper(char c) {
    return (c >= 'a' && c <= 'z') ? (char)(c - 'a' + 'A') : c;
}

static inline void sm_copy_bytes(char* dst, const char* src, int64_t n) {
    if (n <= 0) return;
    if (n <= 8) {
        for (int64_t i = 0; i < n; ++i) dst[i] = src[i];
        return;
    }
    memcpy(dst, src, (size_t)n);
}

/* Shared join fill helper; skips zero-length sep copies and inlines tiny copies. */
static inline int64_t sm_join_fill(PyAdamasStr* out, PyAdamasList* parts, PyAdamasStr* sep) {
    char* p = (char*)out->data;
    const int64_t slen = sep->len;
    int64_t pos = 0;
    const int64_t npart = parts->len;
    if (slen == 0) {
        for (int64_t i = 0; i < npart; ++i) {
            PyAdamasStr* part = (PyAdamasStr*)parts->data[i];
            const int64_t len = part->len;
            if (len == 1) p[pos] = part->data[0];
            else sm_copy_bytes(p + pos, part->data, len);
            pos += len;
        }
        return pos;
    }
    for (int64_t i = 0; i < npart; ++i) {
        if (i > 0 && slen > 0) {
            sm_copy_bytes(p + pos, sep->data, slen);
            pos += slen;
        }
        PyAdamasStr* part = (PyAdamasStr*)parts->data[i];
        sm_copy_bytes(p + pos, part->data, part->len);
        pos += part->len;
    }
    return pos;
}

static inline void sm_push_str(PyAdamasList* l, PyAdamasStr* s) {
    // Transfers ownership of str_new's initial ref to the list; skips call when cap suffices.
    if (l->len < l->cap) {
        l->data[l->len++] = (int64_t)s;
        return;
    }
    pa_list_append(l, (int64_t)s, 2);
}

/* Multi-affix check for startswith/endswith(tuple); empty tuple returns False. */
static inline int64_t sm_affix_any(PyAdamasStr* s, PyAdamasList* cands, int is_end) {
    if (!cands) return 0;
    const int64_t n = cands->len;
    for (int64_t i = 0; i < n; ++i) {
        PyAdamasStr* affix = (PyAdamasStr*)(uintptr_t)cands->data[i];
        if (!affix || affix->len > s->len) continue;
        const int64_t at = is_end ? s->len - affix->len : 0;
        if (affix->len == 0) return 1;
        if (memcmp(s->data + at, affix->data, (size_t)affix->len) == 0) return 1;
    }
    return 0;
}

/* UTF-8 continuation bytes cannot start a line break. Match the three
   non-ASCII separators by their complete encodings, not by a low byte. */
static inline int sm_linebreak_width(const unsigned char* p, int64_t left, bool text) {
    if (*p == '\n') return 1;
    if (*p == '\r') return left > 1 && p[1] == '\n' ? 2 : 1;
    if (!text) return 0;
    if (*p == '\v' || *p == '\f' || (*p >= 0x1c && *p <= 0x1e)) return 1;
    if (*p == 0xc2 && left >= 2 && p[1] == 0x85) return 2;  /* NEL */
    if (*p == 0xe2 && left >= 3 && p[1] == 0x80 && (p[2] == 0xa8 || p[2] == 0xa9))
        return 3;  /* Line separator or paragraph separator. */
    return 0;
}

static inline int64_t sm_splitlines(PyAdamasStr* s, bool keepends, bool text) {
    PyAdamasList* out = pa_list_new(4, 1);
    PA_PIN_SCOPE(out);
    const unsigned char* data = (const unsigned char*)s->data;
    int64_t start = 0;
    while (start < s->len) {
        int64_t end = start;
        int width = 0;
        while (end < s->len) {
            width = sm_linebreak_width(data + end, s->len - end, text);
            if (width) break;
            ++end;
        }
        int64_t n = end - start + (keepends ? width : 0);
        const char* line = s->data + start;
        sm_push_str(out, text ? str_new(line, n) : str_new_bytes(line, n));
        start = end + width;
    }
    PA_PIN_RELEASE(out);
    return (int64_t)out;
}

#endif
