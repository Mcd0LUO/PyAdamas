/* R2: C owns allocation and publication. Only fresh outputs and private scratch are writable. */
#define PA_RC_NO_INLINE
#include "rt_internal.h"
#include <string.h>

typedef const uint8_t* Bytes;
extern int64_t kernel_rt_kmp(Bytes, int64_t, Bytes, int64_t, int64_t, int64_t*, int64_t);
extern int64_t kernel_rt_run_end(Bytes, int64_t, int64_t, int64_t);
extern int64_t kernel_rt_case(Bytes, int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_replace(Bytes, int64_t, Bytes, int64_t, Bytes, int64_t,
                                 int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_trim(Bytes, int64_t, Bytes, int64_t, int64_t);
extern int64_t kernel_rt_cp_index(Bytes, int64_t, int64_t);
#define DATA(s) ((Bytes)(s)->data)
#define MARK(fn, name) extern __typeof__(fn) pilot_##name __attribute__((alias(#fn)))

extern int64_t kernel_rt_equal(Bytes, Bytes, int64_t);
extern int64_t kernel_rt_compare(Bytes, int64_t, Bytes, int64_t);
extern int64_t kernel_rt_match(Bytes, int64_t, Bytes, int64_t, int64_t);
extern int64_t kernel_rt_classify(Bytes, int64_t, int64_t);
extern int64_t kernel_rt_decode(Bytes, int64_t);
extern int64_t kernel_rt_encode(int64_t);
extern int64_t kernel_rt_concat(Bytes, int64_t, Bytes, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_slice(Bytes, int64_t, int64_t, int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_bytes_slice(Bytes, int64_t, int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_hex(Bytes, int64_t, uint8_t*, int64_t);

/* Private aliases in the copied reference object, never the public wrappers. */
extern __typeof__(pa_str_method) original_pa_str_method;
extern __typeof__(pa_bytes_method) original_pa_bytes_method;
extern __typeof__(pa_str_slice) original_pa_str_slice;
extern __typeof__(pa_bytes_slice) original_pa_bytes_slice;
extern __typeof__(pa_str_concat) original_pa_str_concat;

int64_t pa_str_eq(PyAdamasStr* a, PyAdamasStr* b) {
    if (a == b) return 1;
    if (a->len != b->len) return 0;
    return kernel_rt_equal(DATA(a), DATA(b), a->len);
}
MARK(pa_str_eq, rt_equal);

int64_t pa_str_cmp(PyAdamasStr* a, PyAdamasStr* b) {
    return kernel_rt_compare(DATA(a), a->len, DATA(b), b->len);
}
MARK(pa_str_cmp, rt_compare);

enum { REPLACE = 11, FIND = 12, RFIND, PREFIX, SUFFIX, COUNT, ASCII_ONLY = 34 };

static PyAdamasStr* output(int64_t len);
static PyAdamasStr* publish(PyAdamasStr* s, int64_t wrote, int64_t count);

/* Cap scratch storage at 512 KiB. Larger patterns keep the C path. */
enum { SHORT_PATTERN = 32, MAX_PATTERN = 65536 };

static __attribute__((noinline)) int64_t match_range(Bytes data, int64_t size,
                                                    PyAdamasStr* pattern, int64_t op) {
    int64_t m = pattern->len;
    if (m <= SHORT_PATTERN) return kernel_rt_match(data, size, DATA(pattern), m, op);
    if (m > size) return op == COUNT ? 0 : -1;
    if (m > MAX_PATTERN) panic_c("pattern exceeds scratch limit");
    /* A kind-0 list supplies aligned integer storage, not published elements. */
    int64_t mark = pa_rc_mark();
    PyAdamasList* scratch = pa_list_new(m, 0);
    pa_rc_temp(scratch);
    int64_t result = kernel_rt_kmp(data, size, DATA(pattern), m, op, scratch->data, m);
    pa_rc_cleanup(mark);
    return result;
}

static __attribute__((noinline)) int64_t append_pair(PyAdamasStr* out, int64_t pos, Bytes a, int64_t n, Bytes b, int64_t m) {
    if (pos < 0 || pos > out->len) panic_c("invalid text output offset");
    int64_t wrote = kernel_rt_concat(a, n, b, m, (uint8_t*)out->data + pos, out->len - pos);
    if (wrote < 0 || wrote > out->len - pos) panic_c("invalid text output size");
    return pos + wrote;
}

/* Each successful search consumes at least m bytes, so rebuilding the table
   across non-overlapping hits still costs O(size) in total. */
static __attribute__((noinline)) int64_t replace_long(PyAdamasStr* s, PyAdamasStr* old, PyAdamasStr* nw,
                            int64_t limit, PyAdamasStr* out) {
    int64_t start = 0, hits = 0, pos = 0;
    while (old->len <= s->len - start && (limit < 0 || hits < limit)) {
        int64_t at = match_range(DATA(s) + start, s->len - start, old, FIND);
        if (at < 0) break;
        if (at > s->len - start - old->len) panic_c("invalid replace offset");
        if (out) pos = append_pair(out, pos, DATA(s) + start, at, DATA(nw), nw->len);
        start += at + old->len;
        ++hits;
    }
    if (!out) return hits;
    return append_pair(out, pos, DATA(s) + start, s->len - start, NULL, 0);
}

static void split_item(PyAdamasList* list, const char* data, int64_t len, int binary) {
    PyAdamasStr* item = binary ? str_new_bytes(data, len) : str_new(data, len);
    pa_list_append(list, (int64_t)(uintptr_t)item, 1);  /* Transfer initial reference. */
}

static __attribute__((noinline)) PyAdamasList* split_parts(PyAdamasStr* s, PyAdamasStr* sep,
                                                           int64_t limit, int binary) {
    if (sep && !sep->len) pa_raise_c("ValueError", "empty separator");
    PyAdamasList* parts = pa_list_new(8, 1);
    /* Like PA_PIN_SCOPE + PA_PIN_RELEASE in sm_split_to/bm_split, the caller
       owns the result and its extra GC root expires at statement cleanup. */
    pa_gc_pin(parts);
    int64_t start = 0;
    if (sep) {
        while (sep->len <= s->len - start && (limit < 0 || parts->len < limit)) {
            int64_t at = match_range(DATA(s) + start, s->len - start, sep, FIND);
            if (at < 0) break;
            if (at > s->len - start - sep->len) panic_c("invalid split offset");
            split_item(parts, s->data + start, at, binary);
            start += at + sep->len;
        }
        split_item(parts, s->data + start, s->len - start, binary);
    } else {
        while (start < s->len) {
            int64_t begin = kernel_rt_run_end(DATA(s), s->len, start, 1);
            if (begin == s->len) break;
            if (begin < start || begin > s->len) panic_c("invalid token start");
            int64_t end = kernel_rt_run_end(DATA(s), s->len, begin, 0);
            if (end <= begin || end > s->len) panic_c("invalid token end");
            split_item(parts, s->data + begin, end - begin, binary);
            start = end;
        }
    }
    return parts;
}

static __attribute__((noinline)) PyAdamasStr* join_parts(PyAdamasStr* sep, PyAdamasList* parts, int binary) {
    if (parts->elem_kind != 1) return NULL;  /* Packed or dynamic representation. */
    if (!binary && pa_rt_join_flat && !sep->len && parts->len > 1 &&
        ((PyAdamasStr*)(uintptr_t)parts->data[0])->len == 1) return NULL;
    if (parts->len == 1 && !sep->len) {
        PyAdamasStr* only = (PyAdamasStr*)(uintptr_t)parts->data[0];
        pa_rc_inc(only);
        return only;
    }
    int64_t bytes = 0, count = 0;
    for (int64_t i = 0; i < parts->len; ++i) {
        PyAdamasStr* item = (PyAdamasStr*)(uintptr_t)parts->data[i];
        if (i) {
            bytes += sep->len;
            count += sep->pub;
        }
        bytes += item->len;
        count += item->pub;
        if (bytes > UINT32_MAX) panic_c("string too large");
    }
    PyAdamasStr* result = output(bytes);
    int64_t pos = 0;
    for (int64_t i = 0; i < parts->len; ++i) {
        PyAdamasStr* item = (PyAdamasStr*)(uintptr_t)parts->data[i];
        pos = append_pair(result, pos, DATA(sep), i ? sep->len : 0, DATA(item), item->len);
    }
    return publish(result, pos, binary ? bytes : count);
}

static inline __attribute__((always_inline)) int64_t parts_method(PyAdamasStr* s, int64_t op, int64_t arg, int64_t limit, int binary) {
    if (op == 10) return (int64_t)(uintptr_t)join_parts(s, (PyAdamasList*)(uintptr_t)arg, binary);
    PyAdamasStr* sep = op == 9 ? (PyAdamasStr*)(uintptr_t)arg : NULL;
    if (sep && sep->len > MAX_PATTERN) return 0;
    return (int64_t)(uintptr_t)split_parts(s, sep, limit, binary);
}

/* Empty patterns count code-point gaps in text and byte gaps in bytes. */
static inline __attribute__((always_inline)) PyAdamasStr* replace_parts(
        PyAdamasStr* s, PyAdamasStr* old, PyAdamasStr* nw, int64_t limit, int binary) {
    if (old->len > MAX_PATTERN) return NULL;
    int64_t hits = old->len > SHORT_PATTERN ? replace_long(s, old, nw, limit, NULL) :
        kernel_rt_replace(DATA(s), s->len, DATA(old), old->len, DATA(nw), nw->len,
                          limit, binary, NULL, -1);
    int64_t units = binary ? s->len : s->pub;
    if (hits < 0 || hits > units + 1 || (limit >= 0 && hits > limit))
        panic_c("invalid replace count");
    int64_t removed = 0, added = 0;
    if (__builtin_mul_overflow(hits, old->len, &removed) || removed > s->len ||
        __builtin_mul_overflow(hits, nw->len, &added) || added > INT64_MAX - (s->len - removed))
        panic_c("string too large");
    int64_t n = s->len - removed + added;
    int64_t count = binary ? n : units - hits * old->pub + hits * nw->pub;
    PyAdamasStr* result = output(n);
    int64_t wrote = old->len > SHORT_PATTERN ? replace_long(s, old, nw, hits, result) :
        kernel_rt_replace(DATA(s), s->len, DATA(old), old->len, DATA(nw), nw->len,
                          hits, binary, (uint8_t*)result->data, n);
    return publish(result, wrote, count);
}

/* Match both method tables. Strip by a non-ASCII string set needs the
   original code-point matcher; a binary set always denotes individual bytes. */
static inline __attribute__((always_inline)) PyAdamasStr* transform(
        PyAdamasStr* s, int64_t op, int64_t arg, int bytes) {
    if (op == 0 || op == 1 || op == 21 || op == 22 || op == 36) {
        if (op == 22 && !kernel_rt_classify(DATA(s), s->len, ASCII_ONLY)) return NULL;
        PyAdamasStr* result = output(s->len);
        int64_t wrote = kernel_rt_case(DATA(s), s->len, op, (uint8_t*)result->data, s->len);
        return publish(result, wrote, bytes ? s->len : s->pub);
    }
    if (op < 2 || op > 7) return NULL;
    PyAdamasStr* chars = (PyAdamasStr*)(uintptr_t)arg;
    if (!bytes && chars && !kernel_rt_classify(DATA(chars), chars->len, ASCII_ONLY)) return NULL;
    Bytes set = chars ? DATA(chars) : NULL;
    int64_t length = chars ? chars->len : -1;
    int64_t left = 0, right = 0;
    if (op != 4 && op != 7) left = kernel_rt_trim(DATA(s), s->len, set, length, 0);
    if (op != 3 && op != 6 && left < s->len)
        right = kernel_rt_trim(DATA(s) + left, s->len - left, set, length, 1);
    if (!left && !right) {
        pa_rc_inc(s);
        return s;
    }
    int64_t n = s->len - left - right;
    PyAdamasStr* result = output(n);
    if (n) memcpy((char*)result->data, s->data + left, (size_t)n);
    return publish(result, n, bytes ? n : s->pub - left - right);
}

int64_t pa_bytes_method(PyAdamasStr* s, int64_t op, int64_t arg, int64_t start, int64_t end) {
    if (op >= 8 && op <= 10) {
        int64_t parts = parts_method(s, op, arg, start, 1);
        if (parts) return parts;
    }
    PyAdamasStr* converted = op == REPLACE
        ? replace_parts(s, (PyAdamasStr*)(uintptr_t)arg, (PyAdamasStr*)(uintptr_t)start, end, 1)
        : transform(s, op, arg, 1);
    if (converted) return (int64_t)converted;
    if (op == ASCII_ONLY) return kernel_rt_classify(DATA(s), s->len, op);
    if (op >= FIND && op <= COUNT) {
        PyAdamasStr* sub = (PyAdamasStr*)(uintptr_t)arg;
        if (op == PREFIX || op == SUFFIX)
            return kernel_rt_match(DATA(s), s->len, DATA(sub), sub->len, op);
        /* Larger patterns stay on the original search path. */
        if (sub->len <= MAX_PATTERN) {
            if (start < 0) start += s->len;
            if (start < 0) start = 0;
            if (end < 0) end += s->len;
            if (end > s->len) end = s->len;
            if (end < 0) end = 0;
            if (start > end) return op == COUNT ? 0 : -1;
            Bytes p = start ? DATA(s) + start : DATA(s);
            int64_t result = match_range(p, end - start, sub, op);
            return op == COUNT || result < 0 ? result : start + result;
        }
    }
    return original_pa_bytes_method(s, op, arg, start, end);
}
MARK(pa_bytes_method, rt_match);

extern int64_t pilot_str_method_extra(PyAdamasStr*, int64_t, int64_t, int64_t, int64_t);

int64_t pa_str_method(PyAdamasStr* s, int64_t op, int64_t arg, int64_t start, int64_t end) {
    if (op == 17 || (op >= 18 && op <= 20) || (op >= 29 && op <= 31) ||
        op == 37 || op == 39 || op == 41 || (op >= 42 && op <= 43))
        return pilot_str_method_extra(s, op, arg, start, end);
    if (op >= 8 && op <= 10) {
        int64_t parts = parts_method(s, op, arg, start, 0);
        if (parts) return parts;
    }
    PyAdamasStr* converted = op == REPLACE
        ? replace_parts(s, (PyAdamasStr*)(uintptr_t)arg, (PyAdamasStr*)(uintptr_t)start, end, 0)
        : transform(s, op, arg, 0);
    if (converted) return (int64_t)converted;
    if (op == FIND || op == RFIND || op == COUNT) {
        PyAdamasStr* sub = (PyAdamasStr*)(uintptr_t)arg;
        if (sub->len <= MAX_PATTERN) {
            if (s->pub == s->len && sub->pub == sub->len)
                return pa_bytes_method(s, op, arg, start, end);
            /* Slice bounds and the public result are in code points. */
            if (start < 0) start += s->pub;
            if (start < 0) start = 0;
            if (end < 0) end += s->pub;
            if (end > s->pub) end = s->pub;
            if (end < 0) end = 0;
            if (start > end) return op == COUNT ? 0 : -1;
            if (!sub->len) return op == COUNT ? end - start + 1 : (op == RFIND ? end : start);
            int64_t lo = str_cp_to_byte(s, start), hi = str_cp_to_byte(s, end);
            if (lo < 0 || hi < lo || hi > s->len) panic_c("invalid UTF-8 search window");
            Bytes data = DATA(s) + lo;
            int64_t found = match_range(data, hi - lo, sub, op);
            if (op == COUNT || found < 0) return found;
            int64_t index = kernel_rt_cp_index(data, hi - lo, found);
            return index < 0 ? -1 : start + index;
        }
    }
    if (op == PREFIX || op == SUFFIX) {
        PyAdamasStr* sub = (PyAdamasStr*)(uintptr_t)arg;
        return kernel_rt_match(DATA(s), s->len, DATA(sub), sub->len, op);
    }
    if (op == ASCII_ONLY || (op >= 23 && op <= 28)) {
        int64_t result = kernel_rt_classify(DATA(s), s->len, op);
        if (result >= 0) return result;
    }
    return original_pa_str_method(s, op, arg, start, end);
}
MARK(pa_str_method, rt_classify);

int64_t pa_ord(PyAdamasStr* s) {
    if (s->pub != 1 || s->len < 1)
        pa_raise_c("TypeError", "ord() expected a character, but string length differs");
    return kernel_rt_decode(DATA(s), s->len);
}
MARK(pa_ord, rt_decode);

int str_cp_encode(uint32_t cp, char* out) {
    uint64_t word = (uint64_t)kernel_rt_encode(cp);
    int n = (int)(word >> 32);
    if (n < 1 || n > 4) panic_c("bad UTF-8 kernel width");
    memcpy(out, &word, (size_t)n);
    return n;
}
MARK(str_cp_encode, rt_encode);

/* The temporary owns the new result during any stack/null guard unwind. */
static PyAdamasStr* output(int64_t len) {
    PyAdamasStr* s = str_alloc_raw(len);
    pa_rc_temp(s);
    return s;
}

static PyAdamasStr* publish(PyAdamasStr* s, int64_t wrote, int64_t count) {
    if (wrote != s->len || s->data[s->len] != 0) panic_c("invalid text kernel output");
    str_seal_n(s, count);
    pa_rc_temp_take(s);
    return s;
}

static inline __attribute__((always_inline)) PyAdamasStr* concatenate(
        PyAdamasStr* a, PyAdamasStr* b, int bytes) {
    if (a->len < 0 || b->len < 0 || b->len > INT64_MAX - a->len) panic_c("string too large");
    int64_t n = a->len + b->len;
    if (!bytes && n == 8 && pa_env_str_fused) return original_pa_str_concat(a, b);
    PyAdamasStr* s = output(n);
    int64_t wrote = kernel_rt_concat(DATA(a), a->len, DATA(b), b->len, (uint8_t*)s->data, n);
    return publish(s, wrote, bytes ? n : a->pub + b->pub);
}

PyAdamasStr* pa_str_concat(PyAdamasStr* a, PyAdamasStr* b) {
    return concatenate(a, b, 0);
}
MARK(pa_str_concat, rt_concat);

PyAdamasStr* pa_bytes_concat(PyAdamasStr* a, PyAdamasStr* b) {
    return concatenate(a, b, 1);
}
MARK(pa_bytes_concat, rt_bytes_concat);

static int64_t slice_count(int64_t lo, int64_t hi, int64_t stride) {
    /* slice_bounds has already normalized zero and the INT64_MIN sentinel. */
    int64_t span = stride > 0 ? hi - lo : lo - hi;
    return span > 0 ? 1 + (span - 1) / (stride > 0 ? stride : -stride) : 0;
}

PyAdamasStr* pa_str_slice(PyAdamasStr* s, int64_t start, int64_t stop, int64_t step) {
    int64_t lo, hi, stride;
    slice_bounds(s->pub, start, stop, step, &lo, &hi, &stride);
    int64_t count = slice_count(lo, hi, stride);
    /* Retain original empty, interned character, full and suffix-view paths. */
    if (count <= 1 || (stride == 1 && hi == s->pub))
        return original_pa_str_slice(s, start, stop, step);
    if (s->pub == s->len) {
        PyAdamasStr* result = output(count);
        int64_t wrote = kernel_rt_bytes_slice(DATA(s), s->len, lo, stride, (uint8_t*)result->data, count);
        return publish(result, wrote, count);
    }
    int64_t off = str_cp_to_byte(s, lo);
    int64_t len = kernel_rt_slice(DATA(s), s->len, off, stride, count, NULL, -1);
    if (len < count || len > s->len) return original_pa_str_slice(s, start, stop, step);
    PyAdamasStr* result = output(len);
    int64_t wrote = kernel_rt_slice(DATA(s), s->len, off, stride, count, (uint8_t*)result->data, len);
    return publish(result, wrote, count);
}
MARK(pa_str_slice, rt_slice);

PyAdamasStr* pa_bytes_slice(PyAdamasStr* s, int64_t start, int64_t stop, int64_t step) {
    int64_t lo, hi, stride;
    slice_bounds(s->len, start, stop, step, &lo, &hi, &stride);
    if (stride == 1 && hi == s->len) return original_pa_bytes_slice(s, start, stop, step);
    int64_t count = slice_count(lo, hi, stride);
    PyAdamasStr* result = output(count);
    int64_t wrote = kernel_rt_bytes_slice(DATA(s), s->len, lo, stride, (uint8_t*)result->data, count);
    return publish(result, wrote, count);
}
MARK(pa_bytes_slice, rt_bytes_slice);

PyAdamasStr* pa_bytes_hex(PyAdamasStr* s) {
    if (s->len < 0 || s->len > INT64_MAX / 2) panic_c("string too large");
    int64_t n = s->len * 2;
    PyAdamasStr* result = output(n);
    int64_t wrote = kernel_rt_hex(DATA(s), s->len, (uint8_t*)result->data, n);
    return publish(result, wrote, n);
}
MARK(pa_bytes_hex, rt_hex);
