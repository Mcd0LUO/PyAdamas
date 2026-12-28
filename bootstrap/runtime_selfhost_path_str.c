/* P2-02: pure POSIX string kernels for os.path and Path getters.
   Windows paths and filesystem operations keep their original C paths. */
#include "rt_os_private.h"

typedef const uint8_t* Bytes;
extern int64_t kernel_rt_path_isabs(Bytes data, int64_t n);
extern int64_t kernel_rt_path_last_slash(Bytes data, int64_t n);
extern int64_t kernel_rt_path_head_len(Bytes data, int64_t end);
extern int64_t kernel_rt_path_splitext_cut(Bytes data, int64_t n);
extern int64_t kernel_rt_path_common_len(Bytes a, int64_t an, Bytes b, int64_t bn, int64_t limit);
extern int64_t kernel_rt_path_utf8_lead(Bytes data, int64_t size, int64_t n);
extern int64_t kernel_rt_path_norm_scan(Bytes src, int64_t n, int64_t* segs, int64_t slot_cap);
extern int64_t kernel_rt_path_norm_write(Bytes src, int64_t n, const int64_t* segs, int64_t cnt,
                                         uint8_t* out, int64_t capacity);
extern int64_t kernel_rt_path_pure_cut(Bytes data, int64_t n, int64_t* out, int64_t capacity);

extern __typeof__(pa_os_path_isabs) original_pa_os_path_isabs;
extern __typeof__(pa_os_path_basename) original_pa_os_path_basename;
extern __typeof__(pa_os_path_dirname) original_pa_os_path_dirname;
extern __typeof__(pa_os_path_split) original_pa_os_path_split;
extern __typeof__(pa_os_path_splitext) original_pa_os_path_splitext;
extern __typeof__(pa_os_path_normpath) original_pa_os_path_normpath;
extern __typeof__(pa_os_path_commonprefix) original_pa_os_path_commonprefix;
extern __typeof__(pa_path_name) original_pa_path_name;
extern __typeof__(pa_path_suffix) original_pa_path_suffix;
extern __typeof__(pa_path_stem) original_pa_path_stem;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

/* Mirror private PyAdamasPath header from runtime/rt_path.c. */
struct PyAdamasPath {
    int64_t magic;
    PyAdamasStr* path;
};

enum { PATH_KERNEL_MIN = 8, NORM_STACK_SLOTS = 64 };

int64_t pa_os_path_isabs(PyAdamasStr* s) {
#if defined(_WIN32)
    return original_pa_os_path_isabs(s);
#else
    if (!s || s->len <= 0) return 0;
    return kernel_rt_path_isabs((Bytes)s->data, s->len);
#endif
}
MARK(pa_os_path_isabs);

PyAdamasStr* pa_os_path_basename(PyAdamasStr* s) {
#if defined(_WIN32)
    return original_pa_os_path_basename(s);
#else
    if (!s || s->len < PATH_KERNEL_MIN) return original_pa_os_path_basename(s);
    int64_t i = kernel_rt_path_last_slash((Bytes)s->data, s->len);
    if (i < -1 || i >= s->len) panic_c("invalid basename offset");
    return str_new(s->data + i + 1, s->len - i - 1);
#endif
}
MARK(pa_os_path_basename);

PyAdamasStr* pa_os_path_dirname(PyAdamasStr* s) {
#if defined(_WIN32)
    return original_pa_os_path_dirname(s);
#else
    if (!s || s->len < PATH_KERNEL_MIN) return original_pa_os_path_dirname(s);
    int64_t slash = kernel_rt_path_last_slash((Bytes)s->data, s->len);
    if (slash < -1 || slash >= s->len) panic_c("invalid dirname slash");
    int64_t end = kernel_rt_path_head_len((Bytes)s->data, slash + 1);
    if (end < 0 || end > s->len) panic_c("invalid dirname length");
    return str_new(s->data, end);
#endif
}
MARK(pa_os_path_dirname);

PyAdamasList* pa_os_path_split(PyAdamasStr* s) {
#if defined(_WIN32)
    return original_pa_os_path_split(s);
#else
    if (!s || s->len < PATH_KERNEL_MIN) return original_pa_os_path_split(s);
    int64_t n = s->len;
    int64_t slash = kernel_rt_path_last_slash((Bytes)s->data, n);
    if (slash < -1 || slash >= n) panic_c("invalid split slash");
    int64_t i = slash + 1;
    int64_t head_len = kernel_rt_path_head_len((Bytes)s->data, i);
    if (head_len < 0 || head_len > i) panic_c("invalid split head length");
    PyAdamasStr* head = str_new(s->data, head_len);
    pa_gc_pin(head);
    PyAdamasStr* tail = str_new(s->data + i, n - i);
    pa_gc_pin(tail);
    PyAdamasList* out = pa_list_new(2, 1);
    pa_gc_pin(out);
    pa_list_append(out, (int64_t)head, 2);
    pa_list_append(out, (int64_t)tail, 2);
    pa_gc_unpin(out);
    pa_gc_unpin(tail);
    pa_gc_unpin(head);
    return out;
#endif
}
MARK(pa_os_path_split);

PyAdamasList* pa_os_path_splitext(PyAdamasStr* s) {
#if defined(_WIN32)
    return original_pa_os_path_splitext(s);
#else
    if (!s || s->len < PATH_KERNEL_MIN) return original_pa_os_path_splitext(s);
    int64_t cut = kernel_rt_path_splitext_cut((Bytes)s->data, s->len);
    if (cut < 0 || cut > s->len) panic_c("invalid splitext cut");
    PyAdamasList* out = pa_list_new(2, 1);
    pa_gc_pin(out);
    PyAdamasStr* root = str_new(s->data, cut);
    pa_gc_pin(root);
    PyAdamasStr* ext = str_new(s->data + cut, s->len - cut);
    pa_gc_pin(ext);
    pa_list_append(out, (int64_t)root, 2);
    pa_list_append(out, (int64_t)ext, 2);
    pa_gc_unpin(ext);
    pa_gc_unpin(root);
    pa_gc_unpin(out);
    return out;
#endif
}
MARK(pa_os_path_splitext);

PyAdamasStr* pa_os_path_normpath(PyAdamasStr* s) {
#if defined(_WIN32)
    return original_pa_os_path_normpath(s);
#else
    if (!s || s->len < PATH_KERNEL_MIN) return original_pa_os_path_normpath(s);
    int64_t segs[NORM_STACK_SLOTS * 2];
    int64_t cnt = kernel_rt_path_norm_scan((Bytes)s->data, s->len, segs, NORM_STACK_SLOTS);
    if (cnt == -1) return original_pa_os_path_normpath(s);
    if (cnt < 0) panic_c("invalid normpath scan");
    int64_t total = kernel_rt_path_norm_write((Bytes)s->data, s->len, segs, cnt, NULL, -1);
    if (total < 1) panic_c("invalid normpath length");
    PyAdamasStr* out = str_alloc_raw(total);
    int64_t wrote = kernel_rt_path_norm_write((Bytes)s->data, s->len, segs, cnt,
                                              (uint8_t*)out->data, total);
    if (wrote != total || out->data[total] != 0) panic_c("invalid normpath output");
    return str_seal(out);
#endif
}
MARK(pa_os_path_normpath);

PyAdamasStr* pa_os_path_commonprefix(PyAdamasList* paths) {
    if (!paths || paths->len == 0) return str_new("", 0);
    PyAdamasStr* first = (PyAdamasStr*)paths->data[0];
    int64_t n = first->len;
    if (n < PATH_KERNEL_MIN && paths->len < 2)
        return original_pa_os_path_commonprefix(paths);
    for (int64_t k = 1; k < paths->len && n > 0; ++k) {
        PyAdamasStr* s = (PyAdamasStr*)paths->data[k];
        n = kernel_rt_path_common_len((Bytes)first->data, first->len,
                                      (Bytes)s->data, s->len, n);
        if (n < 0 || n > first->len) panic_c("invalid commonprefix length");
    }
    n = kernel_rt_path_utf8_lead((Bytes)first->data, first->len, n);
    if (n < 0 || n > first->len) panic_c("invalid commonprefix lead");
    return str_new(first->data, n);
}
MARK(pa_os_path_commonprefix);

static inline __attribute__((always_inline)) PyAdamasStr* pure_part(PyAdamasPath* p, int which) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    if (n == 0) return str_new("", 0);
    int64_t cuts[3];
    if (kernel_rt_path_pure_cut((Bytes)s->data, n, cuts, 3) != 3)
        panic_c("invalid path cut");
    int64_t start = cuts[0], dot = cuts[1], end = cuts[2];
    if (start < 0 || start > dot || dot > end || end > n)
        panic_c("invalid path cut bounds");
    if (which == 0) return str_new(s->data + start, end - start);
    if (which == 1) return str_new(s->data + dot, end - dot);
    return str_new(s->data + start, dot - start);
}

PyAdamasStr* pa_path_name(PyAdamasPath* p) {
#if defined(_WIN32)
    return original_pa_path_name(p);
#else
    if (!p || !p->path || p->path->len < PATH_KERNEL_MIN) return original_pa_path_name(p);
    return pure_part(p, 0);
#endif
}
MARK(pa_path_name);

PyAdamasStr* pa_path_suffix(PyAdamasPath* p) {
#if defined(_WIN32)
    return original_pa_path_suffix(p);
#else
    if (!p || !p->path || p->path->len < PATH_KERNEL_MIN) return original_pa_path_suffix(p);
    return pure_part(p, 1);
#endif
}
MARK(pa_path_suffix);

PyAdamasStr* pa_path_stem(PyAdamasPath* p) {
#if defined(_WIN32)
    return original_pa_path_stem(p);
#else
    if (!p || !p->path || p->path->len < PATH_KERNEL_MIN) return original_pa_path_stem(p);
    return pure_part(p, 2);
#endif
}
MARK(pa_path_stem);
