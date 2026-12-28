#ifndef PA_RT_JSON_CODEC_H
#define PA_RT_JSON_CODEC_H

#include "rt_internal.h"

#include <stdlib.h>

// Descriptor syntax:
//   i int, b bool, f float, s str, n None, u unknown (dynamic)
//   (l<d>) list, (d<k><v>) dict, (t<d>...) fixed tuple
static inline size_t desc_len(const char* d) {
    if (*d != '(') return 1;
    int depth = 0;
    size_t i = 0;
    do {
        if (d[i] == '(') depth++;
        else if (d[i] == ')') depth--;
        i++;
    } while (depth > 0 && d[i] != '\0');
    return i;
}

#define JSON_DYN_MAX_DEPTH 512

static inline void json_check_depth(int64_t depth) {
    if (depth > JSON_DYN_MAX_DEPTH) {
        char msg[96];
        snprintf(msg, sizeof msg, "maximum nesting depth exceeded (%d)",
                 (int)JSON_DYN_MAX_DEPTH);
        pa_raise_c("ValueError", msg);
    }
}

/* Byte storage shared by escaped string decoding and JSON output. */
typedef struct {
    char* buf;
    size_t len;
    size_t cap;
} JBuf;

/* Outlined cold growth path; NUL is added only by str_alloc_raw. */
static __attribute__((noinline)) void jb_grow(JBuf* b, size_t need) {
    size_t cap = b->cap ? b->cap : 128;
    while (need > cap) cap *= 2;
    char* nb = (char*)realloc(b->buf, cap);
    if (!nb) panic_c("out of memory");
    b->buf = nb;
    b->cap = cap;
}

static inline void jb_raw(JBuf* b, const char* p, size_t n) {
    if (b->len + n + 1 > b->cap) jb_grow(b, b->len + n + 1);
    char* dst = b->buf + b->len;
    if (n <= 8) {
        for (size_t i = 0; i < n; ++i) dst[i] = p[i];
    } else {
        memcpy(dst, p, n);
    }
    b->len += n;
}

static inline void jb_ch(JBuf* b, char c) {
    if (b->len + 2 > b->cap) jb_grow(b, b->len + 2);
    b->buf[b->len++] = c;
}

#endif
