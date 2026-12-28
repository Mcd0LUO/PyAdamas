#include "rt_internal.h"

/* Share self when all-ASCII (pub == len); otherwise copy with pub = byte length. */
PyAdamasStr* pa_str_encode(PyAdamasStr* s) {
    if (!s) return str_new_bytes("", 0);
    if (s->pub == s->len) {
        pa_rc_inc(s);
        return s;
    }
    return str_new_bytes(s->data, s->len);
}

static _Noreturn void codec_raise_cstr(const char* type, const char* msg) {
    PyAdamasStr* ts = str_new(type, (int64_t)strlen(type));
    pa_gc_pin(ts);
    PyAdamasStr* ms = str_new(msg, (int64_t)strlen(msg));
    pa_gc_unpin(ts);
    pa_raise_own(ts, ms);
    abort();
}

static _Noreturn void codec_raise_lookup_parts(const char* prefix, PyAdamasStr* mid,
                                               const char* suffix) {
    const size_t pl = strlen(prefix), sl = strlen(suffix);
    const int64_t ml = mid ? mid->len : 0;
    const int64_t total = (int64_t)(pl + sl) + ml;
    PyAdamasStr* ts = str_new("LookupError", (int64_t)strlen("LookupError"));
    pa_gc_pin(ts);
    PyAdamasStr* ms = str_alloc_raw(total);
    char* p = (char*)ms->data;
    memcpy(p, prefix, pl);
    if (ml > 0) memcpy(p + pl, mid->data, (size_t)ml);
    memcpy(p + pl + ml, suffix, sl);
    p[total] = '\0';
    ms->len = total;
    ms->pub = str_count_cp(p, total);
    pa_gc_unpin(ts);
    pa_raise_own(ts, ms);
    abort();
}

/* Normalize encoding name (ignore case, '-', '_', ' '): 1 utf-8, 2 ascii, 3 latin-1, 0 unknown. */
static int codec_encoding_id(PyAdamasStr* enc, const char** canon) {
    if (!enc) { *canon = "utf-8"; return 1; }
    char norm[64];
    int nn = 0;
    for (int64_t i = 0; i < enc->len; ++i) {
        unsigned char c = (unsigned char)enc->data[i];
        if (c == '-' || c == '_' || c == ' ') continue;
        if (nn >= 63) return 0;
        if (c >= 'a' && c <= 'z') c = (unsigned char)(c - 'a' + 'A');
        norm[nn++] = (char)c;
    }
    norm[nn] = '\0';
    if (!strcmp(norm, "UTF8")) { *canon = "utf-8"; return 1; }
    if (!strcmp(norm, "ASCII") || !strcmp(norm, "USASCII") || !strcmp(norm, "646")) {
        *canon = "ascii";
        return 2;
    }
    if (!strcmp(norm, "LATIN1") || !strcmp(norm, "L1") ||
        !strcmp(norm, "ISO88591") || !strcmp(norm, "88591")) {
        *canon = "latin-1";
        return 3;
    }
    return 0;
}

/* Error modes: 0 strict, 1 replace, 2 ignore, 3 unknown (validated lazily on error). */
static int codec_error_mode(PyAdamasStr* err) {
    if (!err) return 0;
    if (err->len == 6 && !memcmp(err->data, "strict", 6)) return 0;
    if (err->len == 7 && !memcmp(err->data, "replace", 7)) return 1;
    if (err->len == 6 && !memcmp(err->data, "ignore", 6)) return 2;
    return 3;
}

static void codec_check_lazy_errors(int mode, PyAdamasStr* err) {
    if (mode == 3)
        codec_raise_lookup_parts("unknown error handler name '", err, "'");
}

static void codec_raise_decode_err(const char* canon, const char* reason,
                                   unsigned b0, int64_t pos, int64_t span) {
    char buf[256];
    if (span == 1) {
        snprintf(buf, sizeof buf, "'%s' codec can't decode byte 0x%02x in position %lld: %s",
                 canon, (unsigned)b0, (long long)pos, reason);
    } else {
        snprintf(buf, sizeof buf, "'%s' codec can't decode bytes in position %lld-%lld: %s",
                 canon, (long long)pos, (long long)(pos + span - 1), reason);
    }
    codec_raise_cstr("UnicodeDecodeError", buf);
}

/* Decode UTF-8/ASCII/Latin-1 bytes to str; empty bytes returns '' before encoding lookup. */
static PyAdamasStr* bytes_decode_impl(PyAdamasStr* s, PyAdamasStr* enc, PyAdamasStr* err) {
    if (!s || s->len == 0) return str_new("", 0);
    const char* canon = "utf-8";
    int kind = codec_encoding_id(enc, &canon);
    if (kind == 0) codec_raise_lookup_parts("unknown encoding: ", enc, "");
    int mode = codec_error_mode(err);
    int all_ascii = 1;
    for (int64_t k = 0; k < s->len; ++k) {
        if ((unsigned char)s->data[k] >= 0x80) { all_ascii = 0; break; }
    }
    if (all_ascii) {
        pa_rc_inc(s);
        return s;
    }
    int64_t cap = (kind == 3) ? s->len * 2 : s->len * 3;
    PyAdamasStr* out = str_alloc_raw(cap);
    char* w = (char*)out->data;
    int64_t wpos = 0, cps = 0, i = 0;
    const int64_t n = s->len;
    const unsigned char* d = (const unsigned char*)s->data;
    while (i < n) {
        unsigned b0 = d[i];
        if (b0 < 0x80) {
            w[wpos++] = (char)b0;
            ++i; ++cps;
            continue;
        }
        if (kind == 3) {
            w[wpos++] = (char)(0xC0u | (b0 >> 6));
            w[wpos++] = (char)(0x80u | (b0 & 0x3Fu));
            ++i; ++cps;
            continue;
        }
        if (kind == 2) {
            if (mode == 0)
                codec_raise_decode_err(canon, "ordinal not in range(128)", b0, i, 1);
            codec_check_lazy_errors(mode, err);
            if (mode == 1) {
                w[wpos++] = (char)0xEF; w[wpos++] = (char)0xBF; w[wpos++] = (char)0xBD;
                ++cps;
            }
            ++i;
            continue;
        }
        int need = 0;
        unsigned lo2 = 0x80, hi2 = 0xBF;
        if (b0 >= 0xC2 && b0 <= 0xDF) need = 2;
        else if (b0 == 0xE0) { need = 3; lo2 = 0xA0; }
        else if (b0 >= 0xE1 && b0 <= 0xEC) need = 3;
        else if (b0 == 0xED) { need = 3; hi2 = 0x9F; }
        else if (b0 >= 0xEE && b0 <= 0xEF) need = 3;
        else if (b0 == 0xF0) { need = 4; lo2 = 0x90; }
        else if (b0 >= 0xF1 && b0 <= 0xF3) need = 4;
        else if (b0 == 0xF4) { need = 4; hi2 = 0x8F; }
        /* Invalid lead byte (need==0) consumes span 1 to prevent an infinite loop. */
        int64_t span = (need == 0) ? 1 : 0;
        const char* reason = "invalid start byte";
        if (need != 0) {
            int j = 1;
            while (j < need) {
                if (i + j >= n) {
                    span = j;
                    reason = "unexpected end of data";
                    break;
                }
                unsigned bj = d[i + j];
                int ok = (j == 1) ? (bj >= lo2 && bj <= hi2) : (bj >= 0x80 && bj <= 0xBF);
                if (!ok) {
                    span = j;
                    reason = "invalid continuation byte";
                    break;
                }
                ++j;
            }
        }
        if (span == 0) {
            memcpy(w + wpos, s->data + i, (size_t)need);
            wpos += need;
            i += need;
            ++cps;
            continue;
        }
        if (mode == 0) codec_raise_decode_err(canon, reason, b0, i, span);
        codec_check_lazy_errors(mode, err);
        if (mode == 1) {
            w[wpos++] = (char)0xEF; w[wpos++] = (char)0xBF; w[wpos++] = (char)0xBD;
            ++cps;
        }
        i += span;
    }
    w[wpos] = '\0';
    out->len = wpos;
    return str_seal_n(out, cps);
}

PyAdamasStr* pa_bytes_decode_ex(PyAdamasStr* s, PyAdamasStr* enc, PyAdamasStr* err) {
    return bytes_decode_impl(s, enc, err);
}

PyAdamasStr* pa_bytes_decode(PyAdamasStr* s) {
    return bytes_decode_impl(s, NULL, NULL);
}

PyAdamasStr* pa_str_encode_ex(PyAdamasStr* s, PyAdamasStr* enc, PyAdamasStr* err) {
    const char* canon = "utf-8";
    int kind = codec_encoding_id(enc, &canon);
    if (kind == 0) codec_raise_lookup_parts("unknown encoding: ", enc, "");
    if (!s) return str_new_bytes("", 0);
    if (kind == 1) return pa_str_encode(s);
    int limit = (kind == 2) ? 128 : 256;
    int mode = codec_error_mode(err);
    PyAdamasStr* out = str_alloc_raw(s->len);
    char* p = (char*)out->data;
    int64_t wpos = 0, cp_pos = 0, off = 0;
    while (off < s->len) {
        int nb = 1;
        uint32_t cp = str_cp_at(s, off, &nb);
        if ((int64_t)cp < (int64_t)limit) {
            p[wpos++] = (char)cp;
            off += nb; ++cp_pos;
            continue;
        }
        if (mode == 0) {
            int64_t joff = off + nb, jcp = cp_pos + 1;
            while (joff < s->len) {
                int nb2 = 1;
                uint32_t cp2 = str_cp_at(s, joff, &nb2);
                if ((int64_t)cp2 < (int64_t)limit) break;
                joff += nb2; ++jcp;
            }
            char buf[256];
            if (jcp - cp_pos == 1) {
                char cr[16];
                if (cp <= 0xFFu) snprintf(cr, sizeof cr, "\\x%02x", (unsigned)cp);
                else if (cp <= 0xFFFFu) snprintf(cr, sizeof cr, "\\u%04x", (unsigned)cp);
                else snprintf(cr, sizeof cr, "\\U%08x", (unsigned)cp);
                snprintf(buf, sizeof buf,
                         "'%s' codec can't encode character '%s' in position %lld: ordinal not in range(%d)",
                         canon, cr, (long long)cp_pos, limit);
            } else {
                snprintf(buf, sizeof buf,
                         "'%s' codec can't encode characters in position %lld-%lld: ordinal not in range(%d)",
                         canon, (long long)cp_pos, (long long)(jcp - 1), limit);
            }
            codec_raise_cstr("UnicodeEncodeError", buf);
        }
        codec_check_lazy_errors(mode, err);
        if (mode == 1) p[wpos++] = '?';
        off += nb; ++cp_pos;
    }
    p[wpos] = '\0';
    out->len = wpos;
    return str_seal_n(out, wpos);
}

PyAdamasStr* pa_codec_arg_str(int64_t v, int64_t tc, int64_t which, int64_t fn_kind) {
    if (tc == 1) return (PyAdamasStr*)(uintptr_t)v;
    const char* tname = "object";
    if (tc == 0) {
        if (pa_any_is_str(v)) {
            int64_t w = v;
            if (pa_nanbox_is_ptr(w)) w = pa_nanbox_untag_ptr(w);
            return (PyAdamasStr*)(uintptr_t)w;
        }
        if (!v || pa_any_is_none(v)) {
            tname = "None";
        } else {
            int64_t pt = pa_any_type(v, PA_TAG_UNK);
            switch (pt) {
                case 0: tname = "None"; break;
                case 1: tname = "bool"; break;
                case 2: case 13: tname = "int"; break;
                case 3: tname = "float"; break;
                case 5: tname = "bytes"; break;
                case 6: tname = "list"; break;
                case 7: tname = "dict"; break;
                case 8: tname = "tuple"; break;
                case 9: tname = "set"; break;
                default: tname = "object"; break;
            }
        }
    } else {
        switch (tc) {
            case 2: tname = "None"; break;
            case 3: tname = "int"; break;
            case 4: tname = "float"; break;
            case 5: tname = "bool"; break;
            case 6: tname = "bytes"; break;
            case 7: tname = "list"; break;
            case 8: tname = "tuple"; break;
            case 9: tname = "dict"; break;
            case 10: tname = "set"; break;
            default: tname = "object"; break;
        }
    }
    const char* fname = (fn_kind == 0) ? "decode" : (fn_kind == 1) ? "encode" : "bytes";
    const char* aname = (which == 0) ? "encoding" : "errors";
    char buf[160];
    snprintf(buf, sizeof buf, "%s() argument '%s' must be str, not %s", fname, aname, tname);
    codec_raise_cstr("TypeError", buf);
}
