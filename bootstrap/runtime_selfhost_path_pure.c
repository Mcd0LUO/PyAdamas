/* Pure POSIX Path wrappers backed by selfhost leaf kernels (runtime/rt_path.c). */
#include "rt_internal.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define PYADAMAS_PATH_MAGIC 0x5041544800000001LL

struct PyAdamasPath {
    int64_t magic;
    PyAdamasStr* path;
};

extern void path_destroy(void* p);
extern int64_t kernel_rt_path_norm_posix(const uint8_t* s, int64_t n, uint8_t* out, int64_t cap);
extern int64_t kernel_rt_path_last_seg_posix(const uint8_t* s, int64_t n);
extern int64_t kernel_rt_path_parent_cut_posix(const uint8_t* s, int64_t n);
extern int64_t kernel_rt_path_suffix_cut_posix(const uint8_t* s, int64_t n);
extern int64_t kernel_rt_path_has_slash(const uint8_t* s, int64_t n);
extern int64_t kernel_rt_path_rel_prefix_len(const uint8_t* s, int64_t n,
                                             const uint8_t* base, int64_t bn);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static inline PyAdamasPath* pp_adopt(PyAdamasStr* s) {
    pa_gc_pin(s);
    PyAdamasPath* p = (PyAdamasPath*)rc_alloc((int64_t)sizeof(PyAdamasPath),
                                              path_destroy, NULL, PYADAMAS_RC_OBJ_PATH);
    p->magic = PYADAMAS_PATH_MAGIC;
    p->path = s;
    pa_gc_unpin(s);
    return p;
}

static PyAdamasStr* pp_norm(const char* s, int64_t n) {
    if (!s || n <= 0) return pa_str_from_cstr(".");
    int64_t cap = n + 3;
    char* buf = (char*)malloc((size_t)cap);
    if (!buf) pa_raise_c("MemoryError", "path normalization");
    int64_t k = kernel_rt_path_norm_posix((const uint8_t*)s, n, (uint8_t*)buf, cap - 1);
    buf[k] = 0;
    PyAdamasStr* out = str_new(buf, k);
    free(buf);
    return out;
}

PyAdamasPath* pa_path_new(PyAdamasStr* s) {
    pa_gc_pin(s);
    PyAdamasPath* p = (PyAdamasPath*)rc_alloc((int64_t)sizeof(PyAdamasPath),
                                              path_destroy, NULL, PYADAMAS_RC_OBJ_PATH);
    p->magic = PYADAMAS_PATH_MAGIC;
    p->path = s ? pp_norm(s->data, s->len) : pa_str_from_cstr(".");
    pa_gc_unpin(s);
    return p;
}
MARK(pa_path_new);

PyAdamasStr* pa_path_str(PyAdamasPath* p) {
    if (p->path) pa_rc_inc(p->path);
    return p->path;
}
MARK(pa_path_str);

PyAdamasStr* pa_any_path_str(int64_t v) {
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        if (h->kind == PYADAMAS_RC_OBJ_PATH) return pa_path_str((PyAdamasPath*)(uintptr_t)v);
        if (h->kind == PYADAMAS_RC_STR) {
            pa_rc_inc((void*)(uintptr_t)v);
            return (PyAdamasStr*)(uintptr_t)v;
        }
    }
    pa_raise_c("TypeError", "expected str or Path object");
    return NULL;
}
MARK(pa_any_path_str);

PyAdamasPath* pa_path_join(PyAdamasPath* p, PyAdamasStr* s) {
    if (s && s->len > 0 && s->data[0] == '/') return pa_path_new(s);
    PyAdamasStr* a = p->path;
    int64_t an = a ? a->len : 0;
    int64_t bn = s ? s->len : 0;
    int sep = an > 0 && bn > 0 && a->data[an - 1] != '/' && s->data[0] != '/';
    PyAdamasStr* out = str_alloc_raw(an + bn + (sep ? 1 : 0));
    char* d = (char*)out->data;
    if (an) memcpy(d, a->data, (size_t)an);
    int64_t k = an;
    if (sep) d[k++] = '/';
    if (bn) memcpy(d + k, s->data, (size_t)bn);
    return pp_adopt(str_seal_n(out, (a ? a->pub : 0) + (s ? s->pub : 0) + (sep ? 1 : 0)));
}
MARK(pa_path_join);

PyAdamasPath* pa_path_with_suffix(PyAdamasPath* p, PyAdamasStr* suffix) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    int64_t cut = n > 0 ? kernel_rt_path_suffix_cut_posix((const uint8_t*)s->data, n) : 0;
    int64_t sn = suffix ? suffix->len : 0;
    PyAdamasStr* out = str_alloc_raw(cut + sn);
    if (cut) memcpy((char*)out->data, s->data, (size_t)cut);
    if (sn) memcpy((char*)out->data + cut, suffix->data, (size_t)sn);
    return pp_adopt(str_seal(out));
}
MARK(pa_path_with_suffix);

PyAdamasPath* pa_path_with_name(PyAdamasPath* p, PyAdamasStr* name) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    int64_t nn = name ? name->len : 0;
    if (nn == 0) pa_raise_c("ValueError", "empty name");
    if (kernel_rt_path_has_slash((const uint8_t*)name->data, nn))
        pa_raise_c("ValueError", "Invalid name");
    if (n == 0) pa_raise_c("ValueError", "empty path has no name");
    int64_t start = kernel_rt_path_last_seg_posix((const uint8_t*)s->data, n);
    int64_t end = n;
    while (end > start && s->data[end - 1] == '/') --end;
    if (end == start) pa_raise_c("ValueError", "has an empty name");
    if (end - start == 1 && s->data[start] == '.') pa_raise_c("ValueError", "empty name");
    if (end - start == 2 && s->data[start] == '.' && s->data[start + 1] == '.')
        pa_raise_c("ValueError", "empty name");
    PyAdamasStr* out = str_alloc_raw(start + nn);
    if (start) memcpy((char*)out->data, s->data, (size_t)start);
    if (nn) memcpy((char*)out->data + start, name->data, (size_t)nn);
    return pp_adopt(str_seal(out));
}
MARK(pa_path_with_name);

PyAdamasList* pa_path_parts(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    PyAdamasList* out = pa_list_new(0, 1);
    pa_gc_pin(out);
    int64_t i = 0;
    if (n > 0 && s->data[0] == '/') {
        pa_list_append(out, (int64_t)str_new("/", 1), 2);
        i = 1;
    }
    while (i < n) {
        while (i < n && s->data[i] == '/') ++i;
        int64_t start = i;
        while (i < n && s->data[i] != '/') ++i;
        int64_t len = i - start;
        if (len == 0 || (len == 1 && s->data[start] == '.')) continue;
        pa_list_append(out, (int64_t)str_new(s->data + start, len), 2);
    }
    pa_gc_unpin(out);
    return out;
}
MARK(pa_path_parts);

PyAdamasPath* pa_path_parent(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    int64_t cut = n > 0 ? kernel_rt_path_parent_cut_posix((const uint8_t*)s->data, n) : 0;
    PyAdamasStr* out = str_alloc_raw(cut);
    if (cut) memcpy((char*)out->data, s->data, (size_t)cut);
    return pp_adopt(str_seal(out));
}
MARK(pa_path_parent);

PyAdamasList* pa_path_parents(PyAdamasPath* p) {
    PyAdamasList* out = pa_list_new(0, 1);
    pa_gc_pin(out);
    PyAdamasStr* s = p ? p->path : NULL;
    int64_t n = s ? s->len : 0;
    char* buf = (char*)malloc((size_t)n + 2);
    if (!buf) { pa_gc_unpin(out); panic_c("out of memory"); }
    if (n > 0) memcpy(buf, s->data, (size_t)n);
    buf[n] = 0;
    int64_t len = n;
    if (len <= 0) { buf[0] = '.'; buf[1] = 0; len = 1; }
    while (1) {
        if (len == 1 && (buf[0] == '.' || buf[0] == '/')) break;
        int64_t cut = kernel_rt_path_parent_cut_posix((const uint8_t*)buf, len);
        if (cut == len) break;
        if (cut == 0) {
            PyAdamasStr* dot = str_new(".", 1);
            pa_list_append(out, (int64_t)pp_adopt(dot), 2);
            break;
        }
        PyAdamasStr* ps = str_alloc_raw(cut);
        memcpy((char*)ps->data, buf, (size_t)cut);
        pa_list_append(out, (int64_t)pp_adopt(str_seal(ps)), 2);
        buf[cut] = 0;
        len = cut;
    }
    free(buf);
    pa_gc_unpin(out);
    return out;
}
MARK(pa_path_parents);

static int pp_seg_next(const PyAdamasStr* s, int64_t* pos, const char** out, int64_t* olen) {
    int64_t n = s ? s->len : 0;
    const char* d = s ? s->data : NULL;
    int64_t p = *pos;
    if (p < n && d[p] == '/') {
        *out = "/";
        *olen = 1;
        *pos = p + 1;
        return 1;
    }
    if (p >= n) return 0;
    int64_t st = p;
    while (p < n && d[p] != '/') ++p;
    *out = d + st;
    *olen = p - st;
    *pos = p;
    return 1;
}

int64_t pa_path_cmp(PyAdamasPath* a, PyAdamasPath* b) {
    const PyAdamasStr* x = a ? a->path : NULL;
    const PyAdamasStr* y = b ? b->path : NULL;
    int64_t xi = 0, yi = 0;
    for (;;) {
        const char* xs = NULL;
        const char* ys = NULL;
        int64_t xn = 0, yn = 0;
        int hx = pp_seg_next(x, &xi, &xs, &xn);
        int hy = pp_seg_next(y, &yi, &ys, &yn);
        if (!hx && !hy) return 0;
        if (!hx) return -1;
        if (!hy) return 1;
        int64_t m = xn < yn ? xn : yn;
        int c = m ? memcmp(xs, ys, (size_t)m) : 0;
        if (c != 0) return c < 0 ? -1 : 1;
        if (xn != yn) return xn < yn ? -1 : 1;
    }
}
MARK(pa_path_cmp);

int64_t pa_path_is_absolute(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    return s && s->len > 0 && s->data[0] == '/' ? 1 : 0;
}
MARK(pa_path_is_absolute);

PyAdamasPath* pa_path_relative_to(PyAdamasPath* p, PyAdamasStr* base) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    int64_t bn = base ? base->len : 0;
    const uint8_t* sd = (const uint8_t*)(s ? s->data : "");
    const uint8_t* bd = (const uint8_t*)(base ? base->data : "");
    int64_t off = kernel_rt_path_rel_prefix_len(sd, n, bd, bn);
    if (off < 0) pa_raise_c("ValueError", "is not in the subpath of");
    PyAdamasStr* out = str_alloc_raw(n - off);
    if (n > off) memcpy((char*)out->data, sd + off, (size_t)(n - off));
    return pp_adopt(str_seal(out));
}
MARK(pa_path_relative_to);
