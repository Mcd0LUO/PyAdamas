#include "rt_str_common.h"

PyAdamasStr* pa_bytes_concat(PyAdamasStr* a, PyAdamasStr* b) {
    PyAdamasStr* s = str_alloc_raw(a->len + b->len);
    char* p = (char*)s->data;
    memcpy(p, a->data, (size_t)a->len);
    memcpy(p + a->len, b->data, (size_t)b->len);
    return str_seal_n(s, a->len + b->len);
}

int64_t pa_len_bytes(PyAdamasStr* s) { return s ? s->len : 0; }

/* Cannot use pub == len as an ASCII test for bytes because bytes always has pub == len. */
PyAdamasStr* pa_bytes_hex(PyAdamasStr* s) {
    if (!s) return str_new("", 0);
    static const char kHex[] = "0123456789abcdef";
    PyAdamasStr* out = str_alloc_raw(s->len * 2);
    char* p = (char*)out->data;
    for (int64_t i = 0; i < s->len; ++i) {
        unsigned char c = (unsigned char)s->data[i];
        p[i * 2] = kHex[c >> 4];
        p[i * 2 + 1] = kHex[c & 15];
    }
    return str_seal_n(out, s->len * 2);
}

PyAdamasStr* pa_bytes_fromhex(PyAdamasStr* s) {
    if (!s) return str_new("", 0);
    int64_t cap = s->len / 2 + 1;
    char* buf = (char*)malloc((size_t)cap + 1);
    if (!buf) panic_c("bytes.fromhex: out of memory");
    int64_t o = 0;
    int hi = -1;
    for (int64_t i = 0; i < s->len; ++i) {
        const char c = s->data[i];
        int d;
        if (c >= '0' && c <= '9') d = c - '0';
        else if (c >= 'a' && c <= 'f') d = c - 'a' + 10;
        else if (c >= 'A' && c <= 'F') d = c - 'A' + 10;
        else if (c == ' ' || c == '\t' || c == '\n' || c == '\r') continue;
        else { free(buf); pa_raise_c("ValueError", "non-hexadecimal number found in bytes.fromhex()"); return str_new("", 0); }
        if (hi < 0) hi = d; else { buf[o++] = (char)((hi << 4) | d); hi = -1; }
    }
    if (hi >= 0) { free(buf); pa_raise_c("ValueError", "non-hexadecimal number found in bytes.fromhex()"); return str_new("", 0); }
    /* Preserve bytes invariant: pub == len (do not count UTF-8 code points). */
    PyAdamasStr* out = str_new_bytes(buf, o);
    free(buf);
    return out;
}

int64_t pa_int_from_bytes(PyAdamasStr* s, int64_t little) {
    if (!s) return 0;
    uint64_t u = 0;
    int64_t n = s->len;
    if (n > 8) n = 8;  /* Truncate beyond 8 bytes to fit int64 (does not raise OverflowError). */
    for (int64_t i = 0; i < n; ++i) {
        const uint8_t b = (uint8_t)s->data[i];
        const int64_t shift = little ? (8 * i) : (8 * (n - 1 - i));
        u |= (uint64_t)b << (uint64_t)shift;
    }
    return (int64_t)u;
}

PyAdamasStr* pa_int_to_bytes(int64_t v, int64_t n, int64_t little) {
    if (n < 0) pa_raise_c("ValueError", "length argument must be non-negative");
    if (n > 4096) pa_raise_c("OverflowError", "int.to_bytes: length too large");
    char buf[4096];
    uint64_t u = (uint64_t)v;
    for (int64_t i = 0; i < n; ++i) {
        int64_t pos = little ? i : (n - 1 - i);
        buf[pos] = (char)((u >> (8 * (uint64_t)i)) & 0xFF);
    }
    return str_new_bytes(buf, n);  /* bytes: pub == byte length. */
}

static int sm_char_in_set(char c, PyAdamasStr* set) {
    for (int64_t i = 0; i < set->len; ++i)
        if (set->data[i] == c) return 1;
    return 0;
}

static int64_t bm_split_space(PyAdamasStr* s) {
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
        sm_push_str(out, str_new_bytes(s->data + b, i - b));
    }
    PA_PIN_RELEASE(out);
    return (int64_t)out;
}

static int64_t bm_split(PyAdamasStr* s, PyAdamasStr* sep, int64_t maxsplit) {
    if (sep->len == 0) pa_raise_c("ValueError", "empty separator");
    PyAdamasList* out = pa_list_new(8, 1);
    PA_PIN_SCOPE(out);
    int64_t i = 0;
    int64_t done = 0;
    while (i <= s->len) {
        if (maxsplit >= 0 && done >= maxsplit) break;
        int64_t j = pa_find_bytes(s->data, s->len, sep->data, sep->len, i);
        if (j < 0) break;
        sm_push_str(out, str_new_bytes(s->data + i, j - i));
        i = j + sep->len;
        ++done;
    }
    sm_push_str(out, str_new_bytes(s->data + i, s->len - i));
    PA_PIN_RELEASE(out);
    return (int64_t)out;
}

static int64_t bm_replace(PyAdamasStr* s, PyAdamasStr* old, PyAdamasStr* nw, int64_t count) {
    int64_t hits = 0;
    if (old->len == 0) {
        hits = s->len + 1;
        if (count >= 0 && hits > count) hits = count;
    } else if (count == 0) {
        /* count == 0 performs no replacements (negative means replace all). */
        hits = 0;
    } else {
        int64_t i = 0;
        while (i + old->len <= s->len) {
            int64_t j = pa_find_bytes(s->data, s->len, old->data, old->len, i);
            if (j < 0) break;
            ++hits;
            if (count >= 0 && hits >= count) break;
            i = j + old->len;
        }
    }
    int64_t newlen = s->len + hits * (nw->len - old->len);
    if (old->len == 0 && s->len > 0) newlen = s->len + hits * nw->len;
    PyAdamasStr* out = str_alloc_raw(newlen);
    char* p = (char*)out->data;
    int64_t pos = 0, used = 0, i = 0;
    if (old->len == 0) {
        for (int64_t k = 0; k <= s->len; ++k) {
            if (used < hits) {
                memcpy(p + pos, nw->data, (size_t)nw->len);
                pos += nw->len;
                ++used;
            }
            if (k < s->len) p[pos++] = s->data[k];
        }
    } else {
        while (i < s->len) {
            if (used >= hits || i + old->len > s->len) {
                memcpy(p + pos, s->data + i, (size_t)(s->len - i));
                pos += s->len - i;
                break;
            }
            int64_t j = pa_find_bytes(s->data, s->len, old->data, old->len, i);
            if (j < 0) {
                memcpy(p + pos, s->data + i, (size_t)(s->len - i));
                pos += s->len - i;
                break;
            }
            if (j > i) {
                memcpy(p + pos, s->data + i, (size_t)(j - i));
                pos += j - i;
                i = j;
            }
            if (memcmp(s->data + i, old->data, (size_t)old->len) == 0) {
                memcpy(p + pos, nw->data, (size_t)nw->len);
                pos += nw->len;
                i += old->len;
                ++used;
            } else {
                p[pos++] = s->data[i++];
            }
        }
    }
    return (int64_t)str_seal_n(out, pos);
}

/* Byte-oriented bytes methods (pub always equals byte length). */
int64_t pa_bytes_method(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2) {
    switch (op) {
        case 21: /* capitalize */
        case 22: /* title */
        case 36: /* swapcase */
            /* Reuse ASCII-only str folding; bytes representation is preserved. */
            return pa_str_method(s, op, a0, a1, a2);
        case 0:   /* upper */
        case 1: { /* lower */
            PyAdamasStr* out = str_alloc_raw(s->len);
            char* p = (char*)out->data;
            for (int64_t i = 0; i < s->len; ++i)
                p[i] = op == 0 ? sm_upper(s->data[i]) : sm_lower(s->data[i]);
            return (int64_t)str_seal_n(out, s->len);
        }
        case 2:   /* strip */
        case 3:   /* lstrip */
        case 4:   /* rstrip */
        case 5:   /* strip(chars) */
        case 6:   /* lstrip(chars) */
        case 7: { /* rstrip(chars) */
            PyAdamasStr* chars = (PyAdamasStr*)a0;
            int left = op == 2 || op == 3 || op == 5 || op == 6;
            int right = op == 2 || op == 4 || op == 5 || op == 7;
            int64_t b = 0, e = s->len;
            if (left)
                while (b < e && (chars ? sm_char_in_set(s->data[b], chars)
                                       : sm_is_space(s->data[b])))
                    ++b;
            if (right)
                while (e > b && (chars ? sm_char_in_set(s->data[e - 1], chars)
                                       : sm_is_space(s->data[e - 1])))
                    --e;
            if (b == 0 && e == s->len) {
                pa_rc_inc(s);
                return (int64_t)s;
            }
            return (int64_t)str_new_bytes(s->data + b, e - b);
        }
        case 8: return bm_split_space(s);
        case 9: return bm_split(s, (PyAdamasStr*)(uintptr_t)a0, a1);
        case 10: { /* join(parts) */
            PyAdamasList* parts = (PyAdamasList*)a0;
            if (parts->len == 1 && s->len == 0) {
                PyAdamasStr* only = (PyAdamasStr*)parts->data[0];
                pa_rc_inc(only);
                return (int64_t)only;
            }
            int64_t total = 0;
            for (int64_t i = 0; i < parts->len; ++i)
                total += ((PyAdamasStr*)parts->data[i])->len;
            if (parts->len > 1) total += s->len * (parts->len - 1);
            PyAdamasStr* out = str_alloc_raw(total);
            int64_t pos = sm_join_fill(out, parts, s);
            return (int64_t)str_seal_n(out, pos);
        }
        case 11: return bm_replace(s, (PyAdamasStr*)(uintptr_t)a0, (PyAdamasStr*)(uintptr_t)a1, a2);
        case 12: { /* find(sub, start, end) */
            PyAdamasStr* sub = (PyAdamasStr*)a0;
            int64_t start = a1, end = a2;
            if (start < 0) start += s->len;
            if (start < 0) start = 0;
            if (end < 0) end += s->len;
            if (end > s->len) end = s->len;
            if (end < 0) end = 0;
            if (sub->len == 0) return start <= end ? start : -1;
            return pa_find_bytes(s->data, end, sub->data, sub->len, start);
        }
        case 13: { /* rfind */
            PyAdamasStr* sub = (PyAdamasStr*)a0;
            int64_t start = a1, end = a2;
            if (start < 0) start += s->len;
            if (start < 0) start = 0;
            if (end < 0) end += s->len;
            if (end > s->len) end = s->len;
            if (end < 0) end = 0;
            if (sub->len == 0) return end >= start ? end : -1;
            for (int64_t i = end - sub->len; i >= start; --i)
                if (memcmp(s->data + i, sub->data, (size_t)sub->len) == 0) return i;
            return -1;
        }
        case 14:   /* startswith */
        case 15: { /* endswith */
            PyAdamasStr* affix = (PyAdamasStr*)a0;
            if (affix->len > s->len) return 0;
            if (op == 14)
                return memcmp(s->data, affix->data, (size_t)affix->len) == 0 ? 1 : 0;
            return memcmp(s->data + s->len - affix->len, affix->data,
                          (size_t)affix->len) == 0
                       ? 1
                       : 0;
        }
        case 16: { /* count(sub, start, end) */
            PyAdamasStr* sub = (PyAdamasStr*)a0;
            int64_t start = a1, end = a2;
            if (start < 0) start += s->len;
            if (start < 0) start = 0;
            if (end < 0) end += s->len;
            if (end > s->len) end = s->len;
            if (end < 0) end = 0;
            if (start > end) return 0;
            if (sub->len == 0) return end - start + 1;
            if (start == end) return 0;

            int64_t n = 0, i = start;
            while (i + sub->len <= end) {
                int64_t j = pa_find_bytes(s->data, end, sub->data, sub->len, i);
                if (j < 0) break;
                ++n;
                i = j + sub->len;
            }
            return n;
        }
        case 31: return sm_splitlines(s, a0 != 0, false);
        case 32: /* decode: bytes -> str */
            return (int64_t)pa_bytes_decode(s);
        case 35: { /* rindex */
            PyAdamasStr* sub = (PyAdamasStr*)a0;
            int64_t start = a1, end = a2;
            if (start < 0) start += s->len;
            if (start < 0) start = 0;
            if (end < 0) end += s->len;
            if (end > s->len) end = s->len;
            if (end < 0) end = 0;
            if (sub->len == 0 && end >= start) return end;
            if (start <= end) {
                for (int64_t i = end - sub->len; i >= start; --i) {
                    if (memcmp(s->data + i, sub->data, (size_t)sub->len) == 0) return i;
                }
            }
            pa_raise_c("ValueError", "subsection not found");
            return -1;
        }
        case 47: { /* index(sub, start, end) */
            PyAdamasStr* sub = (PyAdamasStr*)a0;
            int64_t start = a1, end = a2;
            if (start < 0) start += s->len;
            if (start < 0) start = 0;
            if (end < 0) end += s->len;
            if (end > s->len) end = s->len;
            if (end < 0) end = 0;
            if (start > end) {
                pa_raise_c("ValueError", "subsection not found");
                return -1;
            }
            if (sub->len == 0) return start;
            if (start == end) {
                pa_raise_c("ValueError", "subsection not found");
                return -1;
            }
            int64_t found = pa_find_bytes(s->data, end, sub->data, sub->len, start);
            if (found < 0) {
                pa_raise_c("ValueError", "subsection not found");
                return -1;
            }
            return found;
        }
        case 34: { /* isascii */
            for (int64_t i = 0; i < s->len; ++i)
                if ((unsigned char)s->data[i] >= 0x80) return 0;
            return 1;
        }
        case 42:   /* startswith(tuple) */
        case 43: { /* endswith(tuple) */
            return sm_affix_any(s, (PyAdamasList*)(uintptr_t)a0, op == 43);
        }
        default:
            pa_raise_c("ValueError", "unknown bytes method");
    }
    return 0;
}
