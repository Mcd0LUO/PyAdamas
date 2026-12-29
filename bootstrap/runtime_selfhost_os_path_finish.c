/* Remaining os.path wrappers closing runtime/rt_os_path.c (12/12 exports). */
#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE 1
#endif
#include "rt_os_private.h"
#include <stdlib.h>
#include <unistd.h>

typedef const uint8_t* Bytes;
extern int64_t kernel_rt_path_join_append(Bytes part, int64_t n, int64_t cur, int64_t flags,
                                          uint8_t* out, int64_t cap);
extern int64_t kernel_rt_path_relpath_write(Bytes path, int64_t pn, Bytes start, int64_t sn,
                                            uint8_t* out, int64_t cap);
extern int64_t kernel_rt_path_expand_user(Bytes src, int64_t n, Bytes home, int64_t hn,
                                          int64_t has_home, uint8_t* out, int64_t cap);

extern __typeof__(pa_os_path_join) original_pa_os_path_join;
extern __typeof__(pa_os_path_abspath) original_pa_os_path_abspath;
extern __typeof__(pa_os_path_relpath) original_pa_os_path_relpath;
extern __typeof__(pa_os_path_expanduser) original_pa_os_path_expanduser;
extern __typeof__(pa_os_path_realpath) original_pa_os_path_realpath;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

PyAdamasStr* pa_os_path_join(PyAdamasList* parts) {
#if defined(_WIN32)
    return original_pa_os_path_join(parts);
#else
    int64_t total = 1;
    for (int64_t i = 0; i < parts->len; ++i) {
        PyAdamasStr* p = (PyAdamasStr*)(uintptr_t)parts->data[i];
        total += p->len + 1;
    }
    char* out = (char*)malloc((size_t)total);
    if (!out) panic_c("out of memory");
    int64_t cur = 0;
    int64_t last_slash = 0;
    for (int64_t i = 0; i < parts->len; ++i) {
        PyAdamasStr* p = (PyAdamasStr*)(uintptr_t)parts->data[i];
        int64_t flags = 0;
        if (cur > 0) flags |= 1;
        if (last_slash) flags |= 2;
        if (p->len > 0 && p->data[0] == '/') flags |= 4;
        int64_t ncur = kernel_rt_path_join_append((Bytes)p->data, p->len, cur, flags,
                                                  (uint8_t*)out, total);
        if (ncur < 0 || ncur > total) panic_c("invalid join output");
        cur = ncur;
        last_slash = (cur > 0 && out[cur - 1] == '/') ? 1 : 0;
    }
    out[cur] = '\0';
    PyAdamasStr* res = str_new(out, cur);
    free(out);
    return res;
#endif
}
MARK(pa_os_path_join);

PyAdamasStr* pa_os_path_abspath(PyAdamasStr* s) {
#if defined(_WIN32)
    return original_pa_os_path_abspath(s);
#else
    if (s->len > 0 && s->data[0] == '/') return pa_os_path_normpath(s);
    char cwd[4096];
    if (!getcwd(cwd, sizeof cwd)) os_raise("getcwd", errno);
    size_t cl = strlen(cwd);
    char* joined = (char*)malloc(cl + 1 + (size_t)s->len + 1);
    if (!joined) panic_c("out of memory");
    memcpy(joined, cwd, cl);
    joined[cl] = '/';
    memcpy(joined + cl + 1, s->data, (size_t)s->len);
    joined[cl + 1 + (size_t)s->len] = 0;
    PyAdamasStr* tmp = str_new(joined, (int64_t)(cl + 1 + (size_t)s->len));
    free(joined);
    pa_gc_pin(tmp);
    PyAdamasStr* out = pa_os_path_normpath(tmp);
    pa_gc_unpin(tmp);
    pa_rc_dec(tmp);
    return out;
#endif
}
MARK(pa_os_path_abspath);

PyAdamasStr* pa_os_path_relpath(PyAdamasStr* path, PyAdamasStr* start) {
#if defined(_WIN32)
    return original_pa_os_path_relpath(path, start);
#else
    if (!path || path->len == 0) pa_raise_c("ValueError", "no path specified");
    int start_owned = 0;
    if (!start) {
        start = str_new(".", 1);
        start_owned = 1;
    }
    pa_gc_pin(start);
    PyAdamasStr* pabs = (path->len > 0 && path->data[0] == '/')
                            ? pa_os_path_normpath(path)
                            : pa_os_path_abspath(path);
    pa_gc_pin(pabs);
    PyAdamasStr* sabs = (start->len > 0 && start->data[0] == '/')
                            ? pa_os_path_normpath(start)
                            : pa_os_path_abspath(start);
    pa_gc_pin(sabs);
    int64_t total = kernel_rt_path_relpath_write((Bytes)pabs->data, pabs->len,
                                                 (Bytes)sabs->data, sabs->len, NULL, -1);
    if (total < 1) panic_c("invalid relpath length");
    char* buf = (char*)malloc((size_t)total + 1);
    if (!buf) panic_c("out of memory");
    int64_t wrote = kernel_rt_path_relpath_write((Bytes)pabs->data, pabs->len,
                                                 (Bytes)sabs->data, sabs->len,
                                                 (uint8_t*)buf, total);
    if (wrote != total) panic_c("invalid relpath output");
    PyAdamasStr* out = str_new(buf, wrote);
    free(buf);
    pa_gc_unpin(sabs);
    pa_gc_unpin(pabs);
    pa_gc_unpin(start);
    pa_rc_dec(sabs);
    pa_rc_dec(pabs);
    if (start_owned) pa_rc_dec(start);
    return out;
#endif
}
MARK(pa_os_path_relpath);

PyAdamasStr* pa_os_path_expanduser(PyAdamasStr* s) {
#if defined(_WIN32)
    return original_pa_os_path_expanduser(s);
#else
    const char* home = getenv("HOME");
    int64_t hn = home ? (int64_t)strlen(home) : 0;
    int64_t has_home = home ? 1 : 0;
    Bytes hb = (Bytes)(home ? home : "");
    int64_t total = kernel_rt_path_expand_user((Bytes)s->data, s->len, hb, hn,
                                               has_home, NULL, -1);
    if (total < 0) panic_c("invalid expanduser length");
    char* buf = (char*)malloc((size_t)total + 1);
    if (!buf) panic_c("out of memory");
    int64_t wrote = kernel_rt_path_expand_user((Bytes)s->data, s->len, hb, hn,
                                               has_home, (uint8_t*)buf, total);
    if (wrote != total) panic_c("invalid expanduser output");
    PyAdamasStr* out = str_new(buf, wrote);
    free(buf);
    return out;
#endif
}
MARK(pa_os_path_expanduser);

PyAdamasStr* pa_os_path_realpath(PyAdamasStr* s) {
#if defined(_WIN32)
    return original_pa_os_path_realpath(s);
#else
    char* r = realpath(s->data, NULL);
    if (!r) return str_new(s->data, s->len);
    PyAdamasStr* out = str_new(r, (int64_t)strlen(r));
    free(r);
    return out;
#endif
}
MARK(pa_os_path_realpath);
