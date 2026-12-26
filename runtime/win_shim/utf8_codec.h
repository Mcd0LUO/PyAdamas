// Win64 iconv replacement for UTF-8, ISO-8859-1 (latin-1), and ASCII with strict validation
// and chunked EILSEQ/EINVAL/E2BIG error reporting.
#pragma once
#include <errno.h>
#include <stdint.h>
#include <string.h>

typedef int iconv_t;

enum {
    PA_CD_UTF8 = 1,
    PA_CD_LATIN1_TO_UTF8 = 2,
    PA_CD_UTF8_TO_LATIN1 = 3,
    PA_CD_ASCII_TO_UTF8 = 4,
    PA_CD_UTF8_TO_ASCII = 5,
};

static inline int _pa_codec_eq(const char* a, const char* b) {
    while (*a && *b) {
        unsigned char ca = (unsigned char)*a++;
        unsigned char cb = (unsigned char)*b++;
        if (ca >= 'a' && ca <= 'z') ca = (unsigned char)(ca - 'a' + 'A');
        if (cb >= 'a' && cb <= 'z') cb = (unsigned char)(cb - 'a' + 'A');
        if (ca != cb) return 0;
    }
    return *a == 0 && *b == 0;
}

static inline int _pa_codec_kind(const char* name) {
    if (_pa_codec_eq(name, "UTF-8") || _pa_codec_eq(name, "UTF8")) return 1;
    if (_pa_codec_eq(name, "ISO-8859-1") || _pa_codec_eq(name, "LATIN1") || _pa_codec_eq(name, "ISO88591")) return 2;
    if (_pa_codec_eq(name, "ASCII") || _pa_codec_eq(name, "US-ASCII") || _pa_codec_eq(name, "USASCII")) return 3;
    return 0;
}

static inline iconv_t iconv_open(const char* to, const char* from) {
    int tk = _pa_codec_kind(to);
    int fk = _pa_codec_kind(from);
    if (tk == 1 && fk == 1) return PA_CD_UTF8;
    if (tk == 1 && fk == 2) return PA_CD_LATIN1_TO_UTF8;
    if (tk == 2 && fk == 1) return PA_CD_UTF8_TO_LATIN1;
    if (tk == 1 && fk == 3) return PA_CD_ASCII_TO_UTF8;
    if (tk == 3 && fk == 1) return PA_CD_UTF8_TO_ASCII;
    return -1;
}

static inline void iconv_close(iconv_t cd) { (void)cd; }

/* Decode one UTF-8 scalar value from p[0..avail).
 * Returns sequence length (1..4), or 0 with *err set to EINVAL/EILSEQ. */
static inline size_t _pa_utf8_next(const unsigned char* p, size_t avail, uint32_t* cp, int* err) {
    unsigned char b = p[0];
    if (b < 0x80) {
        *cp = b;
        return 1;
    }
    if (b < 0xc2 || b > 0xf4) {
        *err = EILSEQ;
        return 0;
    }
    size_t len = b < 0xe0 ? 2 : b < 0xf0 ? 3 : 4;
    for (size_t i = 1; i < len; ++i) {
        if (i == avail) {
            *err = EINVAL;
            return 0;
        }
        unsigned char c = p[i];
        if ((c & 0xc0) != 0x80 || (i == 1 &&
            ((b == 0xe0 && c < 0xa0) || (b == 0xed && c >= 0xa0) ||
             (b == 0xf0 && c < 0x90) || (b == 0xf4 && c >= 0x90)))) {
            *err = EILSEQ;
            return 0;
        }
    }
    if (len == 2) {
        *cp = ((uint32_t)(b & 0x1f) << 6) | (uint32_t)(p[1] & 0x3f);
    } else if (len == 3) {
        *cp = ((uint32_t)(b & 0x0f) << 12) | ((uint32_t)(p[1] & 0x3f) << 6) | (uint32_t)(p[2] & 0x3f);
    } else {
        *cp = ((uint32_t)(b & 0x07) << 18) | ((uint32_t)(p[1] & 0x3f) << 12) |
              ((uint32_t)(p[2] & 0x3f) << 6) | (uint32_t)(p[3] & 0x3f);
    }
    return len;
}

static inline size_t iconv(iconv_t cd, char** in, size_t* left, char** out, size_t* space) {
    if (!in || !*in) return 0; /* stateless */
    const unsigned char* p = (const unsigned char*)*in;
    unsigned char* dst = (unsigned char*)*out;
    size_t consumed = 0;
    size_t produced = 0;
    int err = 0;
    if (cd == PA_CD_UTF8) {
        while (consumed < *left) {
            uint32_t cp = 0;
            size_t len = _pa_utf8_next(p + consumed, *left - consumed, &cp, &err);
            if (!len) break;
            if (produced + len > *space) { err = E2BIG; break; }
            consumed += len;
            produced += len;
        }
        memcpy(dst, p, consumed);
    } else if (cd == PA_CD_LATIN1_TO_UTF8) {
        while (consumed < *left) {
            unsigned char b = p[consumed];
            size_t need = b < 0x80 ? 1 : 2;
            if (produced + need > *space) { err = E2BIG; break; }
            if (need == 1) {
                dst[produced++] = b;
            } else {
                dst[produced++] = (unsigned char)(0xc0 | (b >> 6));
                dst[produced++] = (unsigned char)(0x80 | (b & 0x3f));
            }
            consumed++;
        }
    } else if (cd == PA_CD_UTF8_TO_LATIN1) {
        while (consumed < *left) {
            uint32_t cp = 0;
            size_t len = _pa_utf8_next(p + consumed, *left - consumed, &cp, &err);
            if (!len) break;
            if (cp > 0xff) { err = EILSEQ; break; }
            if (produced + 1 > *space) { err = E2BIG; break; }
            dst[produced++] = (unsigned char)cp;
            consumed += len;
        }
    } else if (cd == PA_CD_ASCII_TO_UTF8) {
        while (consumed < *left) {
            unsigned char b = p[consumed];
            if (b >= 0x80) { err = EILSEQ; break; }
            if (produced + 1 > *space) { err = E2BIG; break; }
            dst[produced++] = b;
            consumed++;
        }
    } else if (cd == PA_CD_UTF8_TO_ASCII) {
        while (consumed < *left) {
            uint32_t cp = 0;
            size_t len = _pa_utf8_next(p + consumed, *left - consumed, &cp, &err);
            if (!len) break;
            if (cp >= 0x80) { err = EILSEQ; break; }
            if (produced + 1 > *space) { err = E2BIG; break; }
            dst[produced++] = (unsigned char)cp;
            consumed += len;
        }
    } else {
        errno = EINVAL;
        return (size_t)-1;
    }
    *out += produced;
    *space -= produced;
    *in += consumed;
    *left -= consumed;
    if (!err) return 0;
    errno = err;
    return (size_t)-1;
}
