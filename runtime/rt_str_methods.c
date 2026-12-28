#include "rt_str_common.h"

/* Lazy progressive code-point-to-byte-offset index for non-ASCII strings.
   Grows exponentially as int32 entries up to STR_CP_INDEX_MAX_ENTRIES (len <= 2GB-8);
   beyond that, or on failure, falls back to a last-position hint and linear scan.
   Pure immutable cache freed by str_cp_index_free on release (PYADAMAS_STR_CP_INDEX=0
   selects the 64KB cap legacy limit). */
#define STR_CP_INDEX_INIT_CAP 32
#define STR_CP_INDEX_MAX_ENTRIES (1 << 20)
/* Legacy cap when PYADAMAS_STR_CP_INDEX=0. */
#define STR_CP_INDEX_LEGACY_MAX (64 * 1024)
/* Attempt backward hint scan only within 4096 code points. */
#define STR_CP_INDEX_BACK_MAX 4096
/* Leave headroom because str_seq_len may step up to 3 bytes past len. */
#define STR_CP_INDEX_MAX_LEN ((int64_t)2147483647 - 8)

typedef struct {
    int64_t cap;
    int64_t count;    /* entries[0..count): start byte offset of code points [0, count). */
    int64_t hint_cp;  /* Last scanned code point (<0 if unset). */
    int64_t hint_off;
    /* 1 if irregular UTF-8 causes str_seq_len to diverge from non-continuation counting. */
    int64_t irregular;
    int32_t entries[];
} StrCpIndex;

/* -1 unset, 0 legacy 64K cap, 1 progressive. */
static int str_cp_index_mode = -1;

static int str_cp_index_on(void) {
    int v = str_cp_index_mode;
    if (__builtin_expect(v < 0, 0)) {
        const char* e = getenv("PYADAMAS_STR_CP_INDEX");
        v = (e && e[0] == '0' && e[1] == '\0') ? 0 : 1;
        str_cp_index_mode = v;
    }
    return v;
}

/* Ensure index entries up to cp; returns NULL when caching is disabled (caller scans linearly). */
static StrCpIndex* str_cp_index_ensure(PyAdamasStr* s, int64_t cp) {
    /* Skip caching under M>1 atomic RC to avoid concurrent realloc/writes on shared strings. */
    if (__builtin_expect(pa_rc_atomic_enabled != 0, 0)) return NULL;
    const int on = str_cp_index_on();
    if (!on && s->len > STR_CP_INDEX_LEGACY_MAX) return NULL;
    void** slot = pa_str_index_slot(s, 1);
    if (!slot) return NULL;
    StrCpIndex* ix = *slot;
    if (!ix) {
        ix = (StrCpIndex*)malloc(sizeof(StrCpIndex) +
                                 (size_t)STR_CP_INDEX_INIT_CAP * sizeof(int32_t));
        if (!ix) return NULL;
        ix->cap = STR_CP_INDEX_INIT_CAP;
        ix->count = 0;
        ix->hint_cp = -1;
        ix->hint_off = 0;
        ix->irregular = 0;
        *slot = ix;
    }
    if (cp < ix->count) return ix;
    /* Offsets past int32 range cannot be indexed; keep only hint. */
    if (s->len > STR_CP_INDEX_MAX_LEN) return ix;
    const int64_t max_entries = on ? (int64_t)STR_CP_INDEX_MAX_ENTRIES
                                   : (int64_t)STR_CP_INDEX_LEGACY_MAX;
    const int64_t want = cp + 1;
    if (want > ix->cap && ix->cap < max_entries) {
        int64_t ncap = ix->cap;
        while (ncap < want && ncap < max_entries) ncap <<= 1;
        if (ncap > max_entries) ncap = max_entries;
        StrCpIndex* nix = (StrCpIndex*)realloc(
            ix, sizeof(StrCpIndex) + (size_t)ncap * sizeof(int32_t));
        if (!nix) return ix;
        ix = nix;
        ix->cap = ncap;
        *slot = ix;
    }
    if (want > ix->cap) return ix;
    int64_t k = ix->count;
    /* entries[k-1] is start of cp k-1; advance one sequence to reach cp k. */
    int64_t off = 0;
    if (k > 0) {
        off = (int64_t)ix->entries[k - 1];
        if (off < s->len) off += str_seq_len((unsigned char)s->data[off]);
    }
    while (k <= cp) {
        ix->entries[k++] = (int32_t)off;
        if (off < s->len) {
            unsigned char b = (unsigned char)s->data[off];
            const int n = str_seq_len(b);
            /* Flag irregular UTF-8 when str_seq_len disagrees with non-continuation byte boundaries. */
            if ((b & 0xC0) == 0x80) ix->irregular = 1;
            for (int t = 1; t < n && off + t < s->len; ++t) {
                if (((unsigned char)s->data[off + t] & 0xC0) != 0x80) {
                    ix->irregular = 1;
                    break;
                }
            }
            off += n;
        }
    }
    ix->count = k;
    return ix;
}

/* Map code-point index cp to byte offset (cp == pub yields len). */
int64_t str_cp_to_byte(const PyAdamasStr* s, int64_t cp) {
    if (s->pub == s->len) return cp;
    if (cp >= 0 && cp <= s->pub) {
        StrCpIndex* ix = str_cp_index_ensure((PyAdamasStr*)(uintptr_t)s, cp);
        if (ix) {
            if (cp < ix->count) return (int64_t)ix->entries[cp];
            /* Try backward scan from hint, verifying forward alignment for invalid UTF-8 safety. */
            if (ix->hint_cp - cp <= STR_CP_INDEX_BACK_MAX && ix->hint_cp > cp &&
                ix->hint_off >= 0 && ix->hint_off <= s->len) {
                const int64_t back = ix->hint_cp - cp;
                int64_t off = ix->hint_off;
                int64_t k = 0;
                while (k < back && off > 0) {
                    off = str_prev_cp(s, off);
                    ++k;
                }
                if (k == back) {
                    int64_t t = off;
                    int64_t m = 0;
                    while (m < back && t < s->len) {
                        t += str_seq_len((unsigned char)s->data[t]);
                        ++m;
                    }
                    if (t == ix->hint_off) {
                        ix->hint_cp = cp;
                        ix->hint_off = off;
                        return off;
                    }
                }
            }
            /* Forward scan from highest known position <= cp. */
            int64_t start_cp = 0;
            int64_t start_off = 0;
            if (ix->count > 0) {
                start_cp = ix->count - 1;
                start_off = (int64_t)ix->entries[start_cp];
            }
            if (ix->hint_cp > start_cp && ix->hint_cp <= cp) {
                start_cp = ix->hint_cp;
                start_off = ix->hint_off;
            }
            int64_t off = start_off;
            int64_t steps = cp - start_cp;
            while (steps > 0 && off < s->len) {
                off += str_seq_len((unsigned char)s->data[off]);
                --steps;
            }
            ix->hint_cp = cp;
            ix->hint_off = off;
            return off;
        }
    }
    int64_t off = 0;
    while (cp > 0 && off < s->len) {
        off += str_seq_len((unsigned char)s->data[off]);
        --cp;
    }
    return off;
}


PyAdamasStr* pa_str_char_at(PyAdamasStr* s, int64_t i) {
    if (i < 0) i += s->pub;
    if (i < 0 || i >= s->pub) pa_raise_c("IndexError", "string index out of range");
    if (s->pub == s->len) return pa_char_str((unsigned char)s->data[i]);
    int64_t off = str_cp_to_byte(s, i);
    int n = 0;
    uint32_t cp = str_cp_at(s, off, &n);
    if (cp < 0x80) return pa_char_str((int64_t)cp);
    return pa_cp_str(cp);
}

/* Cursor-accelerated code-point indexing for sequential iteration in O(1) amortized time. */
PyAdamasStr* pa_str_char_at_cursor(PyAdamasStr* s, int64_t i, PyAdamasStrCursor* cur) {
    if (i < 0) i += s->pub;
    if (i < 0 || i >= s->pub) pa_raise_c("IndexError", "string index out of range");
    /* All-ASCII fast path: code-point index equals byte offset; no cursor update needed. */
    if (s->pub == s->len) return pa_char_str((unsigned char)s->data[i]);
    int64_t off;
    if (cur && i == cur->cp + 1 && cur->off >= 0 && cur->off <= s->len) {
        off = cur->off;
    } else {
        off = str_cp_to_byte(s, i);
    }
    int n = 0;
    uint32_t cp = str_cp_at(s, off, &n);
    if (cur) {
        cur->cp = i;
        cur->off = off + n;
    }
    if (cp < 0x80) return pa_char_str((int64_t)cp);
    /* Non-ASCII single code points come from the immortal BMP intern table. */
    return pa_cp_str(cp);
}

static int64_t cp_index_of(const PyAdamasStr* s, int64_t off) {
    if (s->pub == s->len) return off;
    return str_count_cp(s->data, off);
}

/* Count only [bstart, off) when index is populated and UTF-8 is regular; else count from 0. */
static int64_t cp_index_from(PyAdamasStr* s, int64_t start, int64_t bstart,
                             int64_t off) {
    if (s->pub == s->len) return off;
    StrCpIndex* ix = str_cp_index_ensure(s, start);
    if (ix && !ix->irregular && ix->count > start &&
        (int64_t)ix->entries[start] == bstart)
        return start + str_count_cp(s->data + bstart, off - bstart);
    return str_count_cp(s->data, off);
}

/* Clamp code-point start/end to [0, pub], match on bytes, convert hit back to code point. */
static int64_t sm_find_from(PyAdamasStr* s, PyAdamasStr* sub, int64_t start, int64_t end) {
    if (start < 0) start += s->pub;
    if (start < 0) start = 0;
    if (end < 0) end += s->pub;
    if (end > s->pub) end = s->pub;
    if (end < 0) end = 0;
    if (sub->len == 0) return start <= end ? start : -1;
    if (start > end) return -1;
    int64_t bstart = str_cp_to_byte(s, start);
    int64_t bend = str_cp_to_byte(s, end);
    int64_t hit = pa_find_bytes(s->data, bend, sub->data, sub->len, bstart);
    if (hit < 0) return -1;
    return cp_index_from(s, start, bstart, hit);
}

static int sm_is_digit(char c) { return c >= '0' && c <= '9'; }
static int sm_is_alpha(char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');
}
static int sm_is_alnum(char c) { return sm_is_digit(c) || sm_is_alpha(c); }

static int cp_in_cp_set(uint32_t cp, PyAdamasStr* set) {
    int64_t off = 0;
    while (off < set->len) {
        int n = 0;
        uint32_t c = str_cp_at(set, off, &n);
        if (c == cp) return 1;
        off += n;
    }
    return 0;
}

/* Single-pass capwords splitting on ASCII whitespace. */
PyAdamasStr* pa_str_capwords(PyAdamasStr* s) {
    PyAdamasStr* out = str_alloc_raw(s->len);
    char* p = (char*)out->data;
    int64_t i = 0;
    int64_t pos = 0;
    int first = 1;
    while (i < s->len) {
        while (i < s->len && sm_is_space(s->data[i])) ++i;
        if (i >= s->len) break;
        if (!first) p[pos++] = ' ';
        first = 0;
        int lead = 1;
        while (i < s->len && !sm_is_space(s->data[i])) {
            char c = s->data[i++];
            if (lead) {
                c = sm_upper(c);
                lead = 0;
            } else {
                c = sm_lower(c);
            }
            p[pos++] = c;
        }
    }
    out->len = pos;
    p[pos] = '\0';
    return str_seal(out);  /* Recompute pub because whitespace runs collapse. */
}

/* Common script ranges for non-ASCII isalpha/isalnum (not full Unicode tables). */
static int cp_is_letter(uint32_t cp) {
    if (cp < 0x80) return sm_is_alpha((char)cp);
    if (cp == 0xAA || cp == 0xB5 || cp == 0xBA) return 1;
    if (cp >= 0xC0 && cp <= 0xD6) return 1;
    if (cp >= 0xD8 && cp <= 0xF6) return 1;
    if (cp >= 0xF8 && cp <= 0x2FF) return 1;
    if (cp >= 0x370 && cp <= 0x3FF) return 1;
    if (cp >= 0x400 && cp <= 0x52F) return 1;
    if (cp >= 0x531 && cp <= 0x58F) return 1;
    if (cp >= 0x5D0 && cp <= 0x5EA) return 1;
    if (cp >= 0x620 && cp <= 0x64A) return 1;
    if (cp >= 0x900 && cp <= 0x97F) return 1;
    if (cp >= 0xE00 && cp <= 0xE7F) return 1;
    if (cp >= 0x1E00 && cp <= 0x1FFF) return 1;
    if (cp >= 0x3040 && cp <= 0x30FF) return 1;
    if (cp >= 0x3400 && cp <= 0x4DBF) return 1;
    if (cp >= 0x4E00 && cp <= 0x9FFF) return 1;
    if (cp >= 0xAC00 && cp <= 0xD7A3) return 1;
    if (cp >= 0xF900 && cp <= 0xFAFF) return 1;
    if (cp >= 0xFF21 && cp <= 0xFF3A) return 1;
    if (cp >= 0xFF41 && cp <= 0xFF5A) return 1;
    if (cp >= 0x20000 && cp <= 0x2FA1F) return 1;
    return 0;
}

static inline void split_add(PyAdamasList* out, const char* bytes, int64_t n, int packed) {
    if (packed) pa_strvec_push_span(out, bytes, n);
    else sm_push_str(out, str_new(bytes, n));
}

/* One tokenizer, two storage policies. Only nonescaping outputs may pack. */
static int64_t sm_split_to(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int packed) {
    if (op == 8) {
        // Pre-count tokens to allocate exact capacity.
        int64_t count = 0;
        int64_t i = 0;
        while (i < s->len) {
            while (i < s->len && sm_is_space(s->data[i])) ++i;
            if (i >= s->len) break;
            ++count;
            while (i < s->len && !sm_is_space(s->data[i])) ++i;
        }
        PyAdamasList* out = pa_list_new(count, 1);
        // Pin out across str_new allocations inside the loop.
        PA_PIN_SCOPE(out);
        i = 0;
        while (i < s->len) {
            while (i < s->len && sm_is_space(s->data[i])) ++i;
            if (i >= s->len) break;
            int64_t b = i;
            while (i < s->len && !sm_is_space(s->data[i])) ++i;
            split_add(out, s->data + b, i - b, packed);
        }
        PA_PIN_RELEASE(out);
        return (int64_t)out;
    }
    { /* split(sep, maxsplit) */
        PyAdamasStr* sep = (PyAdamasStr*)a0;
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
            split_add(out, s->data + i, j - i, packed);
            i = j + sep->len;
            ++done;
        }
        split_add(out, s->data + i, s->len - i, packed);
        PA_PIN_RELEASE(out);
        return (int64_t)out;
    }
}

int64_t pa_strvec_split(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2) {
    (void)a2;
    return sm_split_to(s, op, a0, a1, pa_strvec_enabled);
}

/* A span is length-delimited, not a C string. Preflight the complete
   split before publishing any offsets. A failed proof keeps the copying
   tokenizer, including its exceptions and arbitrary-width fields. */
static PyAdamasList* split_spans(PyAdamasStr* src, int64_t op, PyAdamasStr* sep, int64_t limit) {
    if (!pa_text_span_on || src->len < 256 || src->len > UINT32_MAX ||
        (op == 9 && (!sep || !sep->len)) || pa_rc_atomic_enabled) return NULL;
    PyAdamasRc* h = (PyAdamasRc*)src - 1;
    if (h->rc != PYADAMAS_RC_IMMORTAL && (pa_str_is_view(h) ||
        !(h->marked & (PYADAMAS_RC_UNTRACKED | PYADAMAS_RC_LEAF)))) return NULL;
    PyAdamasList* out = NULL;
    int64_t count = 0;
    for (int pass=0; pass<2; ++pass) {
        int64_t start = 0, fields = 0, retained = 0;
        while (start <= src->len) {
            int64_t end;
            if (op == 8) {
                while (start < src->len && sm_is_space(src->data[start])) ++start;
                if (start == src->len) break;
                end = start;
                while (end < src->len && !sm_is_space(src->data[end])) ++end;
            } else {
                end = limit < 0 || fields < limit ? pa_find_bytes(src->data, src->len, sep->data, sep->len, start) : -1;
                if (end < 0) end = src->len;
            }
            int64_t n = end-start;
            if (!pass) {
                if (n > INT16_MAX) return NULL;
                retained += n;
            } else {
                int64_t pub = src->pub == src->len ? n : str_count_cp(src->data+start, n);
                out->data[fields] = pa_text_word((size_t)start, n, pub);
            }
            ++fields;
            if (end == src->len) break;
            start = end + (op == 8 ? 1 : sep->len);
        }
        if (!pass) {
            if (fields < 16 || 2*(retained + 8*fields) < src->len) return NULL;
            if (h->rc != PYADAMAS_RC_IMMORTAL && h->size > 2*(retained + 8*fields + 32)) return NULL;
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
    PyAdamasList* spans = split_spans(s, op, (PyAdamasStr*)(uintptr_t)a0, a1);
    return spans ? (int64_t)(uintptr_t)spans : pa_strvec_split(s, op, a0, a1, a2);
}

static PyAdamasStr* sm_join_packed(PyAdamasStr* sep, PyAdamasList* parts) {
    PaTextArena* arena = (PaTextArena*)parts->heap_bits;
    PyAdamasStr tmp;
    int64_t total = 0, pub = 0;
    for (int64_t i=0; i<parts->len; ++i) {
        const PyAdamasStr* item = pa_text_read(arena, parts->data[i], &tmp);
        total += item->len + (i ? sep->len : 0);
        if (total > UINT32_MAX) panic_c("string too large");
        pub += item->pub + (i ? sep->pub : 0);
    }
    PyAdamasStr* out = str_alloc_raw(total);
    char* p = (char*)out->data;
    for (int64_t i=0; i<parts->len; ++i) {
        const PyAdamasStr* item = pa_text_read(arena, parts->data[i], &tmp);
        if (i && sep->len) { memcpy(p, sep->data, (size_t)sep->len); p += sep->len; }
        memcpy(p, item->data, (size_t)item->len);
        p += item->len;
    }
    return str_seal_n(out, pub);
}

/* join(parts) taking ownership of parts. Fast path fuses copy + teardown for
   uniquely-owned kind-1 lists of immortal single-byte strings (disabled under atomic RC). */
static int64_t sm_join_owned(PyAdamasStr* s, PyAdamasList* parts) {
    if (parts->len == 1 && s->len == 0) {
        PyAdamasStr* only = (PyAdamasStr*)parts->data[0];
        pa_rc_inc(only);
        pa_rc_dec(parts);
        return (int64_t)only;
    }
    if (__builtin_expect(pa_rt_join_flat != 0 && s->len == 0, 1) && parts->len > 0 &&
        parts->elem_kind == 1 && __builtin_expect(pa_rc_atomic_enabled == 0, 1)) {
        const int64_t npart = parts->len;
        const int64_t* pd = parts->data;
        if (((const PyAdamasRc*)(uintptr_t)parts - 1)->rc == 1 &&
            ((const PyAdamasStr*)pd[0])->len == 1) {
            PyAdamasStr* out = str_alloc_raw(npart);
            char* w = (char*)out->data;
            int64_t i = 0;
            for (; i < npart; ++i) {
                const PyAdamasStr* part = (const PyAdamasStr*)pd[i];
                if (__builtin_expect(part->len != 1, 0)) break;
                if (__builtin_expect(((const PyAdamasRc*)part - 1)->rc != PYADAMAS_RC_IMMORTAL, 0))
                    break;
                w[i] = part->data[0];
            }
            if (__builtin_expect(i == npart, 1)) {
                /* All elements are immortal and parts has rc==1; clear len so destroy skips element decrefs. */
                parts->len = 0;
                pa_rc_dec(parts);
                return (int64_t)str_seal_n(out, npart);
            }
            pa_rc_dec(out);
        }
    }
    PyAdamasStr* out = (PyAdamasStr*)(uintptr_t)pa_str_method(s, 10, (int64_t)(uintptr_t)parts, 0, 0);
    pa_rc_dec(parts);
    return (int64_t)out;
}

static int64_t sm_strip(PyAdamasStr* s, int64_t op, PyAdamasStr* chars) {
    int left = op == 2 || op == 3 || op == 5 || op == 6;
    int right = op == 2 || op == 4 || op == 5 || op == 7;
    int64_t b = 0, e = s->len, nb = 0, ne = s->pub;
    /* Match chars by code point; default whitespace is ASCII-only. */
    if (left) {
        while (b < e) {
            int n = 0;
            uint32_t cp = str_cp_at(s, b, &n);
            if (chars ? cp_in_cp_set(cp, chars) : (cp < 0x80 && sm_is_space((char)cp))) {
                b += n;
                ++nb;
            } else {
                break;
            }
        }
    }
    if (right) {
        while (e > b) {
            int64_t off = str_prev_cp(s, e);
            int n = 0;
            uint32_t cp = str_cp_at(s, off, &n);
            if (chars ? cp_in_cp_set(cp, chars) : (cp < 0x80 && sm_is_space((char)cp))) {
                e = off;
                --ne;
            } else {
                break;
            }
        }
    }
    /* Share original string when nothing is stripped. */
    if (b == 0 && e == s->len) {
        pa_rc_inc(s);
        return (int64_t)s;
    }
    PyAdamasStr* out = str_alloc_raw(e - b);
    if (e > b) memcpy((char*)out->data, s->data + b, (size_t)(e - b));
    return (int64_t)str_seal_n(out, ne - nb);
}

static int64_t sm_join(PyAdamasStr* s, PyAdamasList* parts) {
    if (parts->elem_kind == PA_STRVEC_KIND) return (int64_t)sm_join_packed(s, parts);
    if (parts->len == 1 && s->len == 0) {
        PyAdamasStr* only = (PyAdamasStr*)parts->data[0];
        pa_rc_inc(only);
        return (int64_t)only;
    }
    /* Single-byte fast path (PYADAMAS_JOIN_FLAT=0 disables): len==1 implies pub==1, so fill in one pass. */
    if (__builtin_expect(pa_rt_join_flat != 0 && s->len == 0, 1) &&
        parts->len > 0) {
        const int64_t npart = parts->len;
        const int64_t* pd = parts->data;
        /* Bail early before allocating if the first part isn't single-byte. */
        if (((const PyAdamasStr*)pd[0])->len == 1) {
            PyAdamasStr* out = str_alloc_raw(npart);
            char* w = (char*)out->data;
            int64_t i = 0;
            for (; i < npart; ++i) {
                const PyAdamasStr* part = (const PyAdamasStr*)pd[i];
                if (__builtin_expect(part->len != 1, 0)) break;
                w[i] = part->data[0];
            }
            if (__builtin_expect(i == npart, 1))
                return (int64_t)str_seal_n(out, npart);
            pa_rc_dec(out);
        }
    }
    int64_t total = 0, total_cp = 0;
    for (int64_t i = 0; i < parts->len; ++i) {
        PyAdamasStr* part = (PyAdamasStr*)parts->data[i];
        total += part->len;
        total_cp += part->pub;
    }
    if (parts->len > 1) {
        total += s->len * (parts->len - 1);
        total_cp += s->pub * (parts->len - 1);
    }
    PyAdamasStr* out = str_alloc_raw(total);
    sm_join_fill(out, parts, s);
    return (int64_t)str_seal_n(out, total_cp);
}

static int64_t sm_replace(PyAdamasStr* s, PyAdamasStr* old, PyAdamasStr* nw, int64_t count) {
    // Empty old inserts between every code point (pub + 1 positions).
    int64_t hits = 0;
    if (old->len == 0) {
        hits = s->pub + 1;
        if (count >= 0 && hits > count) hits = count;
    } else if (count == 0) {
        /* count == 0 performs no replacements (negative means replace all). */
        hits = 0;
    } else {
        int64_t i = 0;
        while (i + old->len <= s->len) {
            int64_t j = pa_find_bytes(s->data, s->len, old->data,
                                        old->len, i);
            if (j < 0) break;
            ++hits;
            if (count >= 0 && hits >= count) break;
            i = j + old->len;
        }
    }
    int64_t newlen = s->len + hits * (nw->len - old->len);
    if (old->len == 0 && s->len > 0) newlen = s->len + hits * nw->len;
    int64_t newcp;
    if (old->len == 0) newcp = s->pub + hits * nw->pub;
    else newcp = s->pub + hits * (nw->pub - old->pub);
    PyAdamasStr* out = str_alloc_raw(newlen);
    char* p = (char*)out->data;
    int64_t pos = 0, used = 0, i = 0;
    if (old->len == 0) {
        /* Empty old inserts between code points, never splitting multibyte sequences. */
        int64_t off = 0;
        while (off < s->len) {
            if (used < hits) {
                memcpy(p + pos, nw->data, (size_t)nw->len);
                pos += nw->len;
                ++used;
            }
            int n = str_seq_len((unsigned char)s->data[off]);
            memcpy(p + pos, s->data + off, (size_t)n);
            pos += n;
            off += n;
        }
        if (used < hits) {
            memcpy(p + pos, nw->data, (size_t)nw->len);
            pos += nw->len;
            ++used;
        }
    } else {
        while (i < s->len) {
            if (used >= hits || i + old->len > s->len) {
                memcpy(p + pos, s->data + i, (size_t)(s->len - i));
                pos += s->len - i;
                break;
            }
            int64_t j = pa_find_bytes(s->data, s->len, old->data,
                                        old->len, i);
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
    return (int64_t)str_seal_n(out, newcp);
}

static int64_t sm_justify(PyAdamasStr* s, int64_t op, int64_t width, PyAdamasStr* fill) {
    char fbuf[4];
    int flen = 1;
    fbuf[0] = ' ';
    if (fill) {
        if (fill->pub != 1)
            pa_raise_c("TypeError", "The fill character must be exactly one character long");
        flen = 0;
        uint32_t cp = str_cp_at(fill, 0, &flen);
        str_cp_encode(cp, fbuf);
    }
    if (width <= s->pub) return (int64_t)str_new(s->data, s->len);
    int64_t pad = width - s->pub;
    /* Match CPython odd-width bias: left = pad/2 + (pad & width & 1). */
    int64_t left = op == 18 ? 0
                  : op == 19 ? pad
                  : pad / 2 + (pad & width & 1);
    int64_t right = pad - left;
    PyAdamasStr* out = str_alloc_raw(s->len + (int64_t)(left + right) * flen);
    char* p = (char*)out->data;
    int64_t pos = 0;
    for (int64_t i = 0; i < left; ++i) {
        memcpy(p + pos, fbuf, (size_t)flen);
        pos += flen;
    }
    memcpy(p + pos, s->data, (size_t)s->len);
    pos += s->len;
    for (int64_t i = 0; i < right; ++i) {
        memcpy(p + pos, fbuf, (size_t)flen);
        pos += flen;
    }
    return (int64_t)str_seal_n(out, width);
}

static int64_t sm_expandtabs(PyAdamasStr* s, int64_t tabs) {
    /* Advance column by code point; negative tabsize strips tabs. */
    if (tabs < 0) tabs = 0;
    const int64_t per = tabs > 0 ? tabs : 1;
    char* buf = (char*)malloc((size_t)(s->len * per + 16));
    if (!buf) panic_c("expandtabs: out of memory");
    int64_t o = 0, col = 0;
    for (int64_t i = 0; i < s->len; ++i) {
        unsigned char ch = (unsigned char)s->data[i];
        if (ch == '\t') {
            if (tabs > 0) {
                int64_t n = tabs - (col % tabs);
                for (int64_t k = 0; k < n; ++k) buf[o++] = ' ';
                col += n;
            }
        } else {
            buf[o++] = (char)ch;
            if (ch == '\n' || ch == '\r')
                col = 0;
            else if ((ch & 0xC0) != 0x80)
                ++col;  /* Continuation bytes do not advance the column. */
        }
    }
    PyAdamasStr* out = str_alloc_raw(o);
    if (o) memcpy((char*)out->data, buf, (size_t)o);
    free(buf);
    return (int64_t)str_seal(out);
}

static int64_t sm_translate(PyAdamasStr* s, PyAdamasDict* table) {
    if (!table) { pa_rc_inc(s); return (int64_t)(uintptr_t)s; }
    int64_t cap = s->len + 16;
    char* buf = (char*)malloc((size_t)cap);
    if (!buf) panic_c("translate: out of memory");
    int64_t o = 0;
    int64_t off = 0;
    while (off < s->len) {
        int n = 0;
        uint32_t cp = str_cp_at(s, off, &n);
        if (pa_dict_contains(table, (int64_t)cp)) {
            int64_t v = pa_dict_get(table, (int64_t)cp);
            int tr_del = 0;
            int tr_int = 0;
            int64_t tr_iv = 0;
            PyAdamasStr* tr_rs = NULL;
            if (table->val_own == 2) {
                /* Dynamic values: JSONNULL deletes, int-like boxes/raw ints encode code points, else must be str. */
                if (pa_any_is_none(v)) {
                    tr_del = 1;
                } else if (pa_any_intlike_box_value(v, &tr_iv)) {
                    tr_int = 1;
                } else if (pa_unknown_is_heap(v)) {
                    int64_t pv = v;
                    if (pa_nanbox_is_ptr(pv)) pv = pa_nanbox_untag_ptr(pv);
                    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)
                        ((uint64_t)pv - (uint64_t)PYADAMAS_RC_HDR);
                    if (h->kind != PYADAMAS_RC_STR) {
                        free(buf);
                        pa_raise_c("TypeError",
                            "character mapping must return integer, None or str");
                    }
                    tr_rs = (PyAdamasStr*)(uintptr_t)pv;
                } else {
                    tr_iv = v;
                    tr_int = 1;
                }
            } else if (table->val_own == 1) {
                if (v == 0) {
                    tr_del = 1;
                } else {
                    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)
                        ((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
                    if (h->kind != PYADAMAS_RC_STR) {
                        free(buf);
                        pa_raise_c("TypeError",
                            "character mapping must return integer, None or str");
                    }
                    tr_rs = (PyAdamasStr*)(uintptr_t)v;
                }
            } else {
                /* Static scalar dict: raw 0 is code point U+0000, not deletion. */
                tr_iv = v;
                tr_int = 1;
            }
            if (tr_del) { off += n; continue; }
            if (tr_rs) {
                while (o + tr_rs->len + 1 > cap) {
                    cap *= 2;
                    buf = (char*)realloc(buf, (size_t)cap);
                    if (!buf) panic_c("translate: out of memory");
                }
                memcpy(buf + o, tr_rs->data, (size_t)tr_rs->len);
                o += tr_rs->len;
            } else if (tr_int) {
                char eb[8];
                int en = str_cp_encode((uint32_t)tr_iv, eb);
                while (o + en + 1 > cap) {
                    cap *= 2;
                    buf = (char*)realloc(buf, (size_t)cap);
                    if (!buf) panic_c("translate: out of memory");
                }
                memcpy(buf + o, eb, (size_t)en);
                o += en;
            }
        } else {
            while (o + n + 1 > cap) {
                cap *= 2;
                buf = (char*)realloc(buf, (size_t)cap);
                if (!buf) panic_c("translate: out of memory");
            }
            memcpy(buf + o, s->data + off, (size_t)n);
            o += n;
        }
        off += n;
    }
    PyAdamasStr* out = str_alloc_raw(o);
    if (o) memcpy((char*)out->data, buf, (size_t)o);
    free(buf);
    return (int64_t)str_seal(out);
}

static int64_t sm_rsplit(PyAdamasStr* s, PyAdamasStr* sep, int64_t maxsplit) {
    if (sep->len == 0) pa_raise_c("ValueError", "empty separator");
    /* Append suffixes as found. Only the output list needs to grow. */
    PyAdamasList* out = pa_list_new(8, 1);
    PA_PIN_SCOPE(out);
    int64_t pos = s->len;
    while (maxsplit < 0 || out->len < maxsplit) {
        if (pos < sep->len) break;
        int64_t k = -1;
        for (int64_t i = pos - sep->len; i >= 0; --i) {
            if (memcmp(s->data + i, sep->data, (size_t)sep->len) == 0) {
                k = i;
                break;
            }
        }
        if (k < 0) break;
        int64_t start = k + sep->len;
        sm_push_str(out, str_new(s->data + start, pos - start));
        pos = k;
    }
    sm_push_str(out, str_new(s->data, pos));
    pa_list_reverse(out);
    PA_PIN_RELEASE(out);
    return (int64_t)out;
}

static int64_t sm_split_space(PyAdamasStr* s, int64_t maxsplit) {
    PyAdamasList* out = pa_list_new(8, 1);
    PA_PIN_SCOPE(out);
    int64_t i = 0, n = s->len, done = 0;
    while (i < n && sm_is_space(s->data[i]))
        ++i;
    while (i < n && (maxsplit < 0 || done < maxsplit)) {
        int64_t j = i;
        while (j < n && !sm_is_space(s->data[j]))
            ++j;
        sm_push_str(out, str_new(s->data + i, j - i));
        ++done;
        while (j < n && sm_is_space(s->data[j]))
            ++j;
        i = j;
    }
    if (i < n) {
        /* Remainder after maxsplit strips leading whitespace only, preserving trailing whitespace. */
        sm_push_str(out, str_new(s->data + i, n - i));
    }
    PA_PIN_RELEASE(out);
    return (int64_t)out;
}

static int64_t sm_rsplit_space(PyAdamasStr* s, int64_t maxsplit) {
    PyAdamasList* out = pa_list_new(8, 1);
    PA_PIN_SCOPE(out);
    int64_t n = s->len, e = n, done = 0;
    while (e > 0 && sm_is_space(s->data[e - 1])) --e;
    int64_t cap = 8, cnt = 0;
    int64_t* starts = (int64_t*)malloc((size_t)cap * sizeof(int64_t));
    int64_t* ends = (int64_t*)malloc((size_t)cap * sizeof(int64_t));
    if (!starts || !ends) panic_c("rsplit: out of memory");
    while (e > 0 && (maxsplit < 0 || done < maxsplit)) {
        int64_t a = e;
        while (a > 0 && !sm_is_space(s->data[a - 1])) --a;
        if (cnt == cap) {
            cap *= 2;
            starts = (int64_t*)realloc(starts, (size_t)cap * sizeof(int64_t));
            ends = (int64_t*)realloc(ends, (size_t)cap * sizeof(int64_t));
            if (!starts || !ends) panic_c("rsplit: out of memory");
        }
        starts[cnt] = a;
        ends[cnt] = e;
        ++cnt;
        ++done;
        e = a;
        while (e > 0 && sm_is_space(s->data[e - 1])) --e;
    }
    if (e > 0) {
        /* Remainder after maxsplit strips trailing whitespace only, preserving leading whitespace. */
        sm_push_str(out, str_new(s->data, e));
    }
    for (int64_t i = cnt - 1; i >= 0; --i)
        sm_push_str(out, str_new(s->data + starts[i], ends[i] - starts[i]));
    free(starts);
    free(ends);
    PA_PIN_RELEASE(out);
    return (int64_t)out;
}

static int64_t sm_classify(PyAdamasStr* s, int64_t op) {
    if (s->pub == 0) return 0;
    int cased = 0;
    int64_t off = 0;
    while (off < s->len) {
        int n = 0;
        uint32_t cp = str_cp_at(s, off, &n);
        /* Non-ASCII is non-digit/non-space; isalpha/isalnum additionally check cp_is_letter(). */
        char c = cp < 0x80 ? (char)cp : (char)1;
        const int uni_alpha = cp_is_letter(cp);
        int ok = 0;
        switch (op) {
            case 23: ok = sm_is_digit(c); break;
            case 24: ok = cp < 0x80 ? sm_is_alpha(c) : uni_alpha; break;
            case 25: ok = sm_is_space(c); break;
            case 26:
                if (sm_is_alpha(c)) {
                    ++cased;
                    ok = !(c >= 'a' && c <= 'z');
                } else {
                    ok = 1;
                }
                break;
            case 27:
                if (sm_is_alpha(c)) {
                    ++cased;
                    ok = !(c >= 'A' && c <= 'Z');
                } else {
                    ok = 1;
                }
                break;
            default: ok = cp < 0x80 ? sm_is_alnum(c) : uni_alpha; break;
        }
        if (!ok) return 0;
        off += n;
    }
    if ((op == 26 || op == 27) && cased == 0) return 0;
    return 1;
}

/* str methods match on UTF-8 bytes (valid needles land on code-point boundaries) while exposing code-point indices and pub. */
int64_t pa_str_method(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2) {
    switch (op) {
        case 0:   /* upper */
        case 1: { /* lower */
            PyAdamasStr* out = str_alloc_raw(s->len);
            char* p = (char*)out->data;
            for (int64_t i = 0; i < s->len; ++i)
                p[i] = op == 0 ? sm_upper(s->data[i]) : sm_lower(s->data[i]);
            return (int64_t)str_seal_n(out, s->pub);
        }
        case 2:   /* strip */
        case 3:   /* lstrip */
        case 4:   /* rstrip */
        case 5:   /* strip(chars) */
        case 6:   /* lstrip(chars) */
        case 7: /* rstrip(chars) */ return sm_strip(s, op, (PyAdamasStr*)(uintptr_t)a0);
        case 8: case 9: return sm_split_to(s, op, a0, a1, 0);
        case 10: return sm_join(s, (PyAdamasList*)(uintptr_t)a0);
        case 11: return sm_replace(s, (PyAdamasStr*)(uintptr_t)a0, (PyAdamasStr*)(uintptr_t)a1, a2);
        case 12: { /* find(sub, start, end) */
            return sm_find_from(s, (PyAdamasStr*)a0, a1, a2);
        }
        case 13: { /* rfind */
            PyAdamasStr* sub = (PyAdamasStr*)a0;
            int64_t start = a1, end = a2;
            if (start < 0) start += s->pub;
            if (start < 0) start = 0;
            if (end < 0) end += s->pub;
            if (end > s->pub) end = s->pub;
            if (end < 0) end = 0;
            if (sub->len == 0) return end >= start ? end : -1;
            if (start > end) return -1;
            int64_t bstart = str_cp_to_byte(s, start);
            int64_t bend = str_cp_to_byte(s, end);
            for (int64_t i = bend - sub->len; i >= bstart; --i) {
                /* Skip UTF-8 continuation bytes so matches start on code-point boundaries. */
                if (((unsigned char)s->data[i] & 0xC0) == 0x80) continue;
                if (memcmp(s->data + i, sub->data, (size_t)sub->len) == 0)
                    return cp_index_of(s, i);
            }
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
            /* Do not upper-clamp start so start > pub yields 0; empty sub counts end - start + 1. */
            PyAdamasStr* sub = (PyAdamasStr*)a0;
            int64_t start = a1, end = a2;
            if (start < 0) start += s->pub;
            if (start < 0) start = 0;
            if (end < 0) end += s->pub;
            if (end > s->pub) end = s->pub;
            if (end < 0) end = 0;
            if (start > end) return 0;
            if (sub->len == 0) return end - start + 1;
            int64_t bstart = str_cp_to_byte(s, start);
            int64_t bend = str_cp_to_byte(s, end);
            int64_t n = 0, i = bstart;
            for (;;) {
                int64_t j = pa_find_bytes(s->data, bend, sub->data, sub->len, i);
                if (j < 0) break;
                ++n;
                i = j + sub->len;
            }
            return n;
        }
        case 17: { /* zfill(width) */
            int64_t width = a0;
            if (width <= s->pub) return (int64_t)str_new(s->data, s->len);
            int64_t pad = width - s->pub;
            PyAdamasStr* out = str_alloc_raw(s->len + pad);
            char* p = (char*)out->data;
            int64_t pos = 0;
            int64_t start = 0;
            if (s->len > 0 && (s->data[0] == '+' || s->data[0] == '-')) {
                p[pos++] = s->data[0];
                start = 1;
            }
            for (int64_t i = 0; i < pad; ++i) p[pos++] = '0';
            memcpy(p + pos, s->data + start, (size_t)(s->len - start));
            return (int64_t)str_seal_n(out, width);
        }
        case 18:   /* ljust(width, fill) */
        case 19:   /* rjust */
        case 20: /* center */ return sm_justify(s, op, a0, (PyAdamasStr*)(uintptr_t)a1);
        case 21: { /* capitalize */
            /* ASCII-only case folding leaves UTF-8 continuation bytes untouched; pub unchanged. */
            PyAdamasStr* out = str_alloc_raw(s->len);
            char* p = (char*)out->data;
            for (int64_t i = 0; i < s->len; ++i)
                p[i] = i == 0 ? sm_upper(s->data[i]) : sm_lower(s->data[i]);
            return (int64_t)str_seal_n(out, s->pub);
        }
        case 22: { /* title */
            /* Iterate by code point so multibyte continuation bytes do not reset word state. */
            PyAdamasStr* out = str_alloc_raw(s->len);
            char* p = (char*)out->data;
            int word = 1;
            int64_t off = 0;
            while (off < s->len) {
                int n = str_seq_len((unsigned char)s->data[off]);
                if (n == 1) {
                    char c = s->data[off];
                    p[off] = word ? sm_upper(c) : sm_lower(c);
                    word = !sm_is_alpha(c);
                } else {
                    memcpy(p + off, s->data + off, (size_t)n);
                    word = 0;  /* Non-ASCII code points are treated as non-letters. */
                }
                off += n;
            }
            return (int64_t)str_seal_n(out, s->pub);
        }
        case 36: { /* swapcase */
            /* ASCII-only case folding leaves UTF-8 continuation bytes untouched; pub unchanged. */
            PyAdamasStr* out = str_alloc_raw(s->len);
            char* p = (char*)out->data;
            for (int64_t i = 0; i < s->len; ++i) {
                char c = s->data[i];
                if (c >= 'a' && c <= 'z') p[i] = sm_upper(c);
                else if (c >= 'A' && c <= 'Z') p[i] = sm_lower(c);
                else p[i] = c;
            }
            return (int64_t)str_seal_n(out, s->pub);
        }
        case 37: return sm_expandtabs(s, a0);
        case 38: return sm_translate(s, (PyAdamasDict*)(uintptr_t)a0);
        case 39: return sm_rsplit(s, (PyAdamasStr*)(uintptr_t)a0, a1);
        case 40: return sm_split_space(s, a0);
        case 41: return sm_rsplit_space(s, a0);
        case 23:   /* isdigit */
        case 24:   /* isalpha */
        case 25:   /* isspace */
        case 26:   /* isupper */
        case 27:   /* islower */
        case 28: /* isalnum */ return sm_classify(s, op);
        case 29:   /* removeprefix */
        case 30: { /* removesuffix */
            PyAdamasStr* affix = (PyAdamasStr*)a0;
            if (affix->len > s->len) return (int64_t)str_new(s->data, s->len);
            if (op == 29) {
                if (memcmp(s->data, affix->data, (size_t)affix->len) != 0)
                    return (int64_t)str_new(s->data, s->len);
                PyAdamasStr* out = str_alloc_raw(s->len - affix->len);
                if (s->len > affix->len)
                    memcpy((char*)out->data, s->data + affix->len,
                           (size_t)(s->len - affix->len));
                return (int64_t)str_seal_n(out, s->pub - affix->pub);
            }
            if (memcmp(s->data + s->len - affix->len, affix->data,
                       (size_t)affix->len) != 0)
                return (int64_t)str_new(s->data, s->len);
            PyAdamasStr* out = str_alloc_raw(s->len - affix->len);
            if (s->len > affix->len)
                memcpy((char*)out->data, s->data, (size_t)(s->len - affix->len));
            return (int64_t)str_seal_n(out, s->pub - affix->pub);
        }
        case 31: return sm_splitlines(s, a0 != 0, true);
        case 32: /* encode: str -> bytes */
            return (int64_t)pa_str_encode(s);
        case 35: { /* rindex */
            PyAdamasStr* sub = (PyAdamasStr*)a0;
            int64_t start = a1, end = a2;
            if (start < 0) start += s->pub;
            if (start < 0) start = 0;
            if (end < 0) end += s->pub;
            if (end > s->pub) end = s->pub;
            if (end < 0) end = 0;
            if (sub->len == 0 && end >= start) return end;
            if (start <= end) {
                int64_t bstart = str_cp_to_byte(s, start);
                int64_t bend = str_cp_to_byte(s, end);
                for (int64_t i = bend - sub->len; i >= bstart; --i) {
                    if (((unsigned char)s->data[i] & 0xC0) == 0x80) continue;
                    if (memcmp(s->data + i, sub->data, (size_t)sub->len) == 0)
                        return cp_index_of(s, i);
                }
            }
            pa_raise_c("ValueError", "substring not found");
            return -1;
        }
        case 34: { /* isascii */
            int64_t off = 0;
            while (off < s->len) {
                int n = 0;
                if (str_cp_at(s, off, &n) >= 0x80) return 0;
                off += n;
            }
            return 1;
        }
        case 42:   /* startswith(tuple) */
        case 43: { /* endswith(tuple) */
            return sm_affix_any(s, (PyAdamasList*)(uintptr_t)a0, op == 43);
        }
        case 44: /* join(parts) consuming caller's parts ref */
            return sm_join_owned(s, (PyAdamasList*)(uintptr_t)a0);
        /* str builder finish (consumes builder ref) */
        case 45:
            return pa_sb_finish((PyAdamasList*)(uintptr_t)a0);
        /* Delta-encoded str builder finish (consumes builder ref) */
        case 46:
            return pa_sb_finish2((PyAdamasList*)(uintptr_t)a0);
        default:
            pa_raise_c("ValueError", "unknown string method");
    }
    return 0;
}
