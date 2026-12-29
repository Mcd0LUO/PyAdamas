/* Filesystem Path wrappers closing runtime/rt_path.c remaining 14/29 exports.
   Glob segment matching and dot-name checks run as kernels. */
#include "rt_internal.h"

extern int64_t kernel_rt_path_glob_match(const uint8_t* pat, int64_t pn,
                                         const uint8_t* name, int64_t sn);
extern int64_t kernel_rt_path_is_dot(const uint8_t* name, int64_t n);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

#include <dirent.h>
#include <errno.h>
#include <sys/stat.h>
#include <unistd.h>
#if defined(_WIN32)
#include <ctype.h>
#include "win_shim/utf8.h"
static inline int dt_is_sep(char c) { return c == '/' || c == '\\'; }
static inline int64_t dt_win_drive(const char* p, int64_t n) {
    if (n >= 2 && isalpha((unsigned char)p[0]) && p[1] == ':') return 2;
    return 0;
}
static int dt_win_stat_utf8(const char* path, struct _stat64* st) {
    size_t len = strlen(path);
    char* tmp = NULL;
    const char* target = path;
    while (len > 1 && dt_is_sep(path[len - 1])) {
        if (len == 3 && dt_win_drive(path, 3) == 2) break;
        --len;
    }
    if (path[len] != '\0') {
        tmp = (char*)malloc(len + 1);
        if (!tmp) { errno = ENOMEM; return -1; }
        memcpy(tmp, path, len);
        tmp[len] = '\0';
        target = tmp;
    }
    wchar_t* w = pa_win_path(target);
    free(tmp);
    if (!w) return -1;
    int rc = _wstat64(w, st);
    free(w);
    return rc;
}
#else
static inline int dt_is_sep(char c) { return c == '/'; }
#endif

#define PYADAMAS_PATH_MAGIC 0x5041544800000001LL  /* "PATH" */

struct PyAdamasPath {
    int64_t magic;
    PyAdamasStr* path; /* owned */
};

static void pilot_path_destroy(void* p) {
    PyAdamasPath* pp = (PyAdamasPath*)p;
    if (pp->path) pa_rc_dec(pp->path);
}

/* Adopt a newly produced string (rc=1) without incrementing (use after str_alloc_raw/str_seal). */
static PyAdamasPath* pa_path_adopt(PyAdamasStr* s) {
    pa_gc_pin(s);
    PyAdamasPath* p = (PyAdamasPath*)rc_alloc((int64_t)sizeof(PyAdamasPath), pilot_path_destroy, NULL, PYADAMAS_RC_OBJ_PATH);
    p->magic = PYADAMAS_PATH_MAGIC;
    p->path = s;
    pa_gc_unpin(s);
    return p;
}

/* Normalize per CPython PurePosixPath: collapse "//", drop ".", trim trailing "/", keep "..". */
static PyAdamasStr* path_norm(const char* s, int64_t n) {
    if (!s || n <= 0) return pa_str_from_cstr(".");
#if defined(_WIN32)
    int64_t drv = dt_win_drive(s, n);
    char sep = (memchr(s, '\\', (size_t)n) != NULL) ? '\\' : '/';
    int absolute = n > drv && dt_is_sep(s[drv]);
    int64_t i = drv;
#else
    int64_t drv = 0;
    char sep = '/';
    int absolute = s[0] == '/';
    int64_t i = 0;
#endif
    char* buf = (char*)malloc((size_t)n + 3);
    if (!buf) pa_raise_c("MemoryError", "path normalization");
    int64_t k = 0;
    for (int64_t d = 0; d < drv; ++d) buf[k++] = s[d];
    int any = 0;
    while (i < n) {
        while (i < n && dt_is_sep(s[i])) ++i;
        int64_t st = i;
        while (i < n && !dt_is_sep(s[i])) ++i;
        int64_t len = i - st;
        if (len == 0) continue;
        if (len == 1 && s[st] == '.') continue;
        if (any) buf[k++] = sep;
        else if (absolute) buf[k++] = sep;
        memcpy(buf + k, s + st, (size_t)len);
        k += len;
        any = 1;
    }
    if (k == drv) buf[k++] = absolute ? sep : '.';
    buf[k] = 0;
    PyAdamasStr* out = pa_str_from_cstr(buf);
    free(buf);
    return out;
}

static PyAdamasPath* pilot_local_pa_path_new(PyAdamasStr* s) {
    /* Pin borrowed/temporary arg s across rc_alloc so GC cannot sweep it before rc_inc. */
    pa_gc_pin(s);
    PyAdamasPath* p = (PyAdamasPath*)rc_alloc((int64_t)sizeof(PyAdamasPath), pilot_path_destroy, NULL, PYADAMAS_RC_OBJ_PATH);
    p->magic = PYADAMAS_PATH_MAGIC;
    /* Normalize on construction (PurePosixPath semantics). */
    p->path = s ? path_norm(s->data, s->len) : pa_str_from_cstr(".");
    pa_gc_unpin(s);
    return p;
}

/* Returns an owned reference. */
static PyAdamasStr* pilot_local_pa_path_str(PyAdamasPath* p) {
    if (p->path) pa_rc_inc(p->path);
    return p->path;
}

/* Convert unknown path-like (str or Path) to an owned str; other types raise TypeError. */
static PyAdamasStr* pilot_local_pa_any_path_str(int64_t v) {
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        if (h->kind == PYADAMAS_RC_OBJ_PATH) return pilot_local_pa_path_str((PyAdamasPath*)(uintptr_t)v);
        if (h->kind == PYADAMAS_RC_STR) {
            pa_rc_inc((void*)(uintptr_t)v);
            return (PyAdamasStr*)(uintptr_t)v;
        }
        pa_raise_c("TypeError", "expected str or Path object");
        return NULL;
    }
    pa_raise_c("TypeError", "expected str or Path object");
    return NULL;
}

/* Insert '/' only when neither side already has a separator. */
static PyAdamasPath* pilot_local_pa_path_join(PyAdamasPath* p, PyAdamasStr* s) {
    /* Absolute RHS replaces LHS (CPython semantics). */
#if defined(_WIN32)
    if (s && s->len > 0 && (dt_win_drive(s->data, s->len) == 2 || dt_is_sep(s->data[0])))
        return pilot_local_pa_path_new(s);
#else
    if (s && s->len > 0 && s->data[0] == '/') return pilot_local_pa_path_new(s);
#endif
    PyAdamasStr* a = p->path;
    int64_t an = a ? a->len : 0;
    int64_t bn = s ? s->len : 0;
    int sep = an > 0 && bn > 0 && !dt_is_sep(a->data[an - 1]) && !dt_is_sep(s->data[0]);
#if defined(_WIN32)
    char sepch = (an > 0 && memchr(a->data, '\\', (size_t)an) != NULL) ? '\\' : '/';
#else
    char sepch = '/';
#endif
    PyAdamasStr* out = str_alloc_raw(an + bn + (sep ? 1 : 0));
    char* d = (char*)out->data;
    if (an) memcpy(d, a->data, (size_t)an);
    int64_t k = an;
    if (sep) d[k++] = sepch;
    if (bn) memcpy(d + k, s->data, (size_t)bn);
    return pa_path_adopt(str_seal_n(out, (a ? a->pub : 0) + (s ? s->pub : 0) + (sep ? 1 : 0)));
}

/* Start of final component (ignoring trailing separator). */
static int64_t path_last_seg(const char* s, int64_t n) {
#if defined(_WIN32)
    int64_t drv = dt_win_drive(s, n);
    int64_t end = n;
    while (end > drv && dt_is_sep(s[end - 1])) --end;
    int64_t i = end;
    while (i > drv && !dt_is_sep(s[i - 1])) --i;
    return i;
#else
    int64_t end = n;
    while (end > 0 && s[end - 1] == '/') --end;
    int64_t i = end;
    while (i > 0 && s[i - 1] != '/') --i;
    return i;
#endif
}

static PyAdamasStr* pilot_local_pa_path_name(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    if (n == 0) return str_new("", 0);
    int64_t i = path_last_seg(s->data, n);
    int64_t end = n;
    while (end > i && dt_is_sep(s->data[end - 1])) --end;
    return str_new(s->data + i, end - i);
}

static PyAdamasStr* pilot_local_pa_path_suffix(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    if (n == 0) return str_new("", 0);
    int64_t start = path_last_seg(s->data, n);
    int64_t end = n;
    while (end > start && dt_is_sep(s->data[end - 1])) --end;
    for (int64_t i = end - 1; i > start; --i)
        if (s->data[i] == '.') return str_new(s->data + i, end - i);
    return str_new("", 0);
}

static PyAdamasPath* pilot_local_pa_path_with_suffix(PyAdamasPath* p, PyAdamasStr* suffix) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    int64_t start = path_last_seg(s->data, n);
    int64_t end = n;
    while (end > start && dt_is_sep(s->data[end - 1])) --end;
    int64_t cut = end;
    for (int64_t i = end - 1; i > start; --i)
        if (s->data[i] == '.') {
            cut = i;
            break;
        }
    int64_t sn = suffix ? suffix->len : 0;
    PyAdamasStr* out = str_alloc_raw(cut + sn);
    if (cut) memcpy((char*)out->data, s->data, (size_t)cut);
    if (sn) memcpy((char*)out->data + cut, suffix->data, (size_t)sn);
    return pa_path_adopt(str_seal(out));
}


// Path.with_name(name): replace final path component.
// Empty name, name with "/", empty path, or trailing "/" raise ValueError.
static PyAdamasPath* pilot_local_pa_path_with_name(PyAdamasPath* p, PyAdamasStr* name) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    int64_t nn = name ? name->len : 0;
    if (nn == 0) pa_raise_c("ValueError", "empty name");
    for (int64_t i = 0; i < nn; ++i)
        if (dt_is_sep(name->data[i])) pa_raise_c("ValueError", "Invalid name");
    if (n == 0) pa_raise_c("ValueError", "empty path has no name");
    int64_t start = path_last_seg(s->data, n);
    int64_t end = n;
    while (end > start && dt_is_sep(s->data[end - 1])) --end;
    if (end == start) pa_raise_c("ValueError", "has an empty name");
    // CPython treats '.' and '..' as having no name (PurePath("").name == "").
    if (end - start == 1 && s->data[start] == '.')
        pa_raise_c("ValueError", "empty name");
    if (end - start == 2 && s->data[start] == '.' && s->data[start + 1] == '.')
        pa_raise_c("ValueError", "empty name");
    PyAdamasStr* out = str_alloc_raw(start + nn);
    if (start) memcpy((char*)out->data, s->data, (size_t)start);
    if (nn) memcpy((char*)out->data + start, name->data, (size_t)nn);
    return pa_path_adopt(str_seal(out));
}

static PyAdamasList* pilot_local_pa_path_parts(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    PyAdamasList* out = pa_list_new(0, 1);
    /* Pin out across str_new allocations inside loop. */
    pa_gc_pin(out);
    int64_t i = 0;
#if defined(_WIN32)
    int64_t drv = dt_win_drive(s->data, n);
    if (drv == 2) {
        if (n > 2 && dt_is_sep(s->data[2])) {
            pa_list_append(out, (int64_t)str_new(s->data, 3), 2);
            i = 3;
        } else {
            pa_list_append(out, (int64_t)str_new(s->data, 2), 2);
            i = 2;
        }
    } else if (n > 0 && dt_is_sep(s->data[0])) {
        pa_list_append(out, (int64_t)str_new(s->data, 1), 2);
        i = 1;
    }
#else
    if (n > 0 && s->data[0] == '/') {
        pa_list_append(out, (int64_t)str_new("/", 1), 2);
        i = 1;
    }
#endif
    while (i < n) {
        while (i < n && dt_is_sep(s->data[i])) ++i;
        int64_t start = i;
        while (i < n && !dt_is_sep(s->data[i])) ++i;
        int64_t len = i - start;
        if (len == 0) continue;
        if (len == 1 && s->data[start] == '.') continue;
        pa_list_append(out, (int64_t)str_new(s->data + start, len), 2);
    }
    pa_gc_unpin(out);
    return out;
}

static PyAdamasStr* pilot_local_pa_path_stem(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    if (n == 0) return str_new("", 0);
    int64_t start = path_last_seg(s->data, n);
    int64_t end = n;
    while (end > start && dt_is_sep(s->data[end - 1])) --end;
    for (int64_t i = end - 1; i > start; --i)
        if (s->data[i] == '.') return str_new(s->data + start, i - start);
    return str_new(s->data + start, end - start);
}

static PyAdamasPath* pilot_local_pa_path_parent(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
#if defined(_WIN32)
    int64_t drv = dt_win_drive(s->data, n);
    int64_t root_end = (n > drv && dt_is_sep(s->data[drv])) ? drv + 1 : drv;
    int64_t end = n;
    while (end > root_end && dt_is_sep(s->data[end - 1])) --end;
    int64_t i = end;
    while (i > root_end && !dt_is_sep(s->data[i - 1])) --i;
    int64_t cut = i;
    while (cut > root_end && dt_is_sep(s->data[cut - 1])) --cut;
    if (cut == 0 && root_end > 0) cut = root_end;
#else
    int64_t end = n;
    while (end > 0 && s->data[end - 1] == '/') --end;
    int64_t i = end;
    while (i > 0 && s->data[i - 1] != '/') --i;
    int64_t cut = i;
    while (cut > 1 && s->data[cut - 1] == '/') --cut;
#endif
    PyAdamasStr* out = str_alloc_raw(cut);
    if (cut) memcpy((char*)out->data, s->data, (size_t)cut);
    return pa_path_adopt(str_seal(out));
}

static void path_parents_push(PyAdamasList* out, const char* data, int64_t n) {
    PyAdamasStr* s = str_alloc_raw(n);
    if (n > 0) memcpy((char*)s->data, data, (size_t)n);
    /* Adopt normalized parent slice directly without allocating another string. */
    pa_list_append(out, (int64_t)pa_path_adopt(str_seal(s)), 2);
}

/* Parents from immediate parent to root (relative paths end with "."). */
static PyAdamasList* pilot_local_pa_path_parents(PyAdamasPath* p) {
    PyAdamasList* out = pa_list_new(0, 1);
    pa_gc_pin(out);
    PyAdamasStr* s = p ? p->path : NULL;
    int64_t n = s ? s->len : 0;
    char* buf = (char*)malloc((size_t)n + 2);
    if (!buf) {
        pa_gc_unpin(out);
        panic_c("out of memory");
    }
    if (n > 0) memcpy(buf, s->data, (size_t)n);
    buf[n] = 0;
    int64_t len = n;
    if (len <= 0) {
        buf[0] = '.';
        buf[1] = 0;
        len = 1;
    }
    while (1) {
        if (len == 1 && buf[0] == '.') break;
#if defined(_WIN32)
        int64_t drv = dt_win_drive(buf, len);
        if (drv == 2 && (len == 2 || (len == 3 && dt_is_sep(buf[2])))) break;
        int64_t root_end = (len > drv && dt_is_sep(buf[drv])) ? drv + 1 : drv;
        int64_t end = len;
        while (end > root_end && dt_is_sep(buf[end - 1])) --end;
        int64_t i = end;
        while (i > root_end && !dt_is_sep(buf[i - 1])) --i;
        int64_t cut = i;
        while (cut > root_end && dt_is_sep(buf[cut - 1])) --cut;
        if (cut == 0 && root_end > 0) cut = root_end;
#else
        if (len == 1 && buf[0] == '/') break;
        int64_t end = len;
        while (end > 0 && buf[end - 1] == '/') --end;
        int64_t i = end;
        while (i > 0 && buf[i - 1] != '/') --i;
        int64_t cut = i;
        while (cut > 1 && buf[cut - 1] == '/') --cut;
#endif
        if (cut == len) break;
        if (cut == 0) {
            path_parents_push(out, ".", 1);
            break;
        }
        path_parents_push(out, buf, cut);
        buf[cut] = 0;
        len = cut;
    }
    free(buf);
    pa_gc_unpin(out);
    return out;
}

static char* path_cstr(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    char* b = (char*)malloc((size_t)n + 1);
    if (!b) panic_c("out of memory");
    if (n) memcpy(b, s->data, (size_t)n);
    b[n] = '\0';
    return b;
}

/* Compare component-by-component (PurePath._parts order, where absolute paths start with "/"). */
static int path_seg_next(const PyAdamasStr* s, int64_t* pos, const char** out,
                         int64_t* olen) {
    const int64_t n = s ? s->len : 0;
    const char* d = s ? s->data : NULL;
    int64_t p = *pos;
    if (p < n && dt_is_sep(d[p])) {
        *out = "/";
        *olen = 1;
        *pos = p + 1;
        return 1;
    }
    if (p >= n) return 0;
    const int64_t st = p;
    while (p < n && !dt_is_sep(d[p])) ++p;
    *out = d + st;
    *olen = p - st;
    *pos = p;
    return 1;
}

static int64_t pilot_local_pa_path_cmp(PyAdamasPath* a, PyAdamasPath* b) {
    const PyAdamasStr* x = a ? a->path : NULL;
    const PyAdamasStr* y = b ? b->path : NULL;
    int64_t xi = 0, yi = 0;
    for (;;) {
        const char* xs = NULL;
        const char* ys = NULL;
        int64_t xn = 0, yn = 0;
        const int hx = path_seg_next(x, &xi, &xs, &xn);
        const int hy = path_seg_next(y, &yi, &ys, &yn);
        if (!hx && !hy) return 0;
        if (!hx) return -1;
        if (!hy) return 1;
        const int64_t m = xn < yn ? xn : yn;
        const int c = m ? memcmp(xs, ys, (size_t)m) : 0;
        if (c != 0) return c < 0 ? -1 : 1;
        if (xn != yn) return xn < yn ? -1 : 1;
    }
}

int64_t pa_path_exists(PyAdamasPath* p) {
    char* c = path_cstr(p);
#if defined(_WIN32)
    struct _stat64 st;
    int ok = dt_win_stat_utf8(c, &st) == 0;
#else
    struct stat st;
    int ok = stat(c, &st) == 0;
#endif
    free(c);
    return ok ? 1 : 0;
}

int64_t pa_path_is_file(PyAdamasPath* p) {
    char* c = path_cstr(p);
#if defined(_WIN32)
    struct _stat64 st;
    int ok = dt_win_stat_utf8(c, &st) == 0 && S_ISREG(st.st_mode);
#else
    struct stat st;
    int ok = stat(c, &st) == 0 && S_ISREG(st.st_mode);
#endif
    free(c);
    return ok ? 1 : 0;
}

int64_t pa_path_is_dir(PyAdamasPath* p) {
    char* c = path_cstr(p);
#if defined(_WIN32)
    struct _stat64 st;
    int ok = dt_win_stat_utf8(c, &st) == 0 && S_ISDIR(st.st_mode);
#else
    struct stat st;
    int ok = stat(c, &st) == 0 && S_ISDIR(st.st_mode);
#endif
    free(c);
    return ok ? 1 : 0;
}

/* Read raw bytes (pub == len == byte count; content may not be valid UTF-8). */
static PyAdamasStr* path_read_all(PyAdamasPath* p) {
    char* c = path_cstr(p);
#if defined(_WIN32)
    wchar_t* w = pa_win_path(c);
    FILE* f = w ? _wfopen(w, L"rb") : NULL;
    free(w);
#else
    FILE* f = fopen(c, "rb");
#endif
    if (!f) {
        free(c);
        pa_raise_c("FileNotFoundError", "No such file or directory");
    }
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    if (sz < 0) sz = 0;
    fseek(f, 0, SEEK_SET);
    PyAdamasStr* out = str_alloc_raw(sz);
    size_t got = sz ? fread((char*)out->data, 1, (size_t)sz, f) : 0;
    out->len = (int64_t)got;
    out->pub = (int64_t)got;
    fclose(f);
    free(c);
    return out;
}

/* Read text via pa_file_open/read for UTF-8 validation, errors policy, universal newlines,
   and code-point pub count. */
PyAdamasStr* pa_path_read_text(PyAdamasPath* p, PyAdamasStr* encoding,
                               PyAdamasStr* errors) {
    char* c = path_cstr(p);
    PyAdamasStr* path = str_new(c, (int64_t)strlen(c));
    free(c);
    PA_PIN_SCOPE(path);
    PyAdamasStr* mode = str_new("r", 1);
    PA_PIN_SCOPE(mode);
    /* newline=-1 selects universal newlines. */
    PyAdamasFile* f = pa_file_open(path, -1, mode, -1, -1, 1);
    PA_PIN_SCOPE(f);
    PyAdamasFile* volatile f_guard = f;
    void* h = pa_handler_push();
    if (PA_C_SETJMP(h) != 0) {
        pa_handler_leave(h);
        pa_file_close(f_guard);
        pa_exc_reraise();
    }
    pa_file_config(f, encoding, errors);
    PyAdamasStr* out = pa_file_read(f, -1);
    pa_handler_leave(h);
    pa_file_close(f);
    pa_rc_dec(path);
    pa_rc_dec(mode);
    return out;
}

int64_t pa_path_write_text(PyAdamasPath* p, PyAdamasStr* text) {
    char* c = path_cstr(p);
#if defined(_WIN32)
    wchar_t* w = pa_win_path(c);
    FILE* f = w ? _wfopen(w, L"wb") : NULL;
    free(w);
#else
    FILE* f = fopen(c, "wb");
#endif
    if (!f) {
        free(c);
        pa_raise_c("OSError", "cannot open file for writing");
    }
    if (text && text->len) fwrite(text->data, 1, (size_t)text->len, f);
    fclose(f);
    free(c);
    return 0;
}

/* Read raw bytes (pub == len == byte count). */
PyAdamasStr* pa_path_read_bytes(PyAdamasPath* p) {
    return path_read_all(p);
}

int64_t pa_path_write_bytes(PyAdamasPath* p, PyAdamasStr* data) {
    return pa_path_write_text(p, data);
}

static int64_t pilot_local_pa_path_is_absolute(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
#if defined(_WIN32)
    if (!s || s->len <= 0) return 0;
    int64_t drv = dt_win_drive(s->data, s->len);
    return (drv == 2 && s->len > 2 && dt_is_sep(s->data[2])) ? 1 : 0;
#else
    return s && s->len > 0 && s->data[0] == '/' ? 1 : 0;
#endif
}

/* Base must be a component prefix of path, else ValueError. */
static PyAdamasPath* pilot_local_pa_path_relative_to(PyAdamasPath* p, PyAdamasStr* base) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
    int64_t bn = base ? base->len : 0;
    const char* sd = s ? s->data : "";
    const char* bd = base ? base->data : "";
    while (bn > 0 && dt_is_sep(bd[bn - 1])) --bn;
    int ok = n >= bn && (bn == 0 || memcmp(sd, bd, (size_t)bn) == 0);
    if (ok && n > bn && !dt_is_sep(sd[bn])) ok = 0;
    if (!ok) pa_raise_c("ValueError", "is not in the subpath of");
    int64_t off = bn < n ? bn + 1 : n;
    PyAdamasStr* out = str_alloc_raw(n - off);
    if (n > off) memcpy((char*)out->data, sd + off, (size_t)(n - off));
    return pa_path_adopt(str_seal(out));
}

/* Returns a new owned Path reference. */
static PyAdamasPath* path_clone(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    PyAdamasStr* cp = str_alloc_raw(s ? s->len : 0);
    if (s && s->len) memcpy((char*)cp->data, s->data, (size_t)s->len);
    return pa_path_adopt(str_seal(cp));
}

/* Fall back to cwd + path when realpath fails (non-existent path). */
PyAdamasPath* pa_path_resolve(PyAdamasPath* p) {
    char* c = path_cstr(p);
#if defined(_WIN32)
    wchar_t* w = pa_win_path(c);
    wchar_t* full = w ? _wfullpath(NULL, w, 0) : NULL;
    free(w);
    if (full) {
        char* u = pa_win_utf8_from_wide(full);
        free(full);
        free(c);
        if (u) {
            PyAdamasStr* s = str_new(u, (int64_t)strlen(u));
            free(u);
            return pilot_local_pa_path_new(s);
        }
        return path_clone(p);
    }
    free(c);
    return path_clone(p);
#else
    char* r = realpath(c, NULL);
    if (r) {
        PyAdamasStr* s = str_new(r, (int64_t)strlen(r));
        free(r);
        free(c);
        return pilot_local_pa_path_new(s);
    }
    free(c);
    return path_clone(p);
#endif
}

PyAdamasPath* pa_path_absolute(PyAdamasPath* p) {
    PyAdamasStr* s = p->path;
    int64_t n = s ? s->len : 0;
#if defined(_WIN32)
    if (pilot_local_pa_path_is_absolute(p)) return path_clone(p);
    wchar_t* wcwd = _wgetcwd(NULL, 0);
    char* ucwd = wcwd ? pa_win_utf8_from_wide(wcwd) : NULL;
    free(wcwd);
    const char* cwd = ucwd ? ucwd : "";
    size_t cl = strlen(cwd);
    int sep = cl > 0 && !dt_is_sep(cwd[cl - 1]);
    PyAdamasStr* out = str_alloc_raw((int64_t)cl + (sep ? 1 : 0) + n);
    char* d = (char*)out->data;
    if (cl) memcpy(d, cwd, cl);
    if (sep) d[cl++] = '\\';
    if (n) memcpy(d + cl, s->data, (size_t)n);
    free(ucwd);
    return pa_path_adopt(str_seal(out));
#else
    if (n > 0 && s->data[0] == '/') return path_clone(p);
    char cwd[4096];
    if (!getcwd(cwd, sizeof cwd)) cwd[0] = '\0';
    PyAdamasStr* out = str_alloc_raw((int64_t)strlen(cwd) + 1 + n);
    char* d = (char*)out->data;
    size_t cl = strlen(cwd);
    memcpy(d, cwd, cl);
    d[cl] = '/';
    if (n) memcpy(d + cl + 1, s->data, (size_t)n);
    return pa_path_adopt(str_seal(out));
#endif
}

int64_t pa_path_touch(PyAdamasPath* p) {
    char* c = path_cstr(p);
#if defined(_WIN32)
    wchar_t* w = pa_win_path(c);
    FILE* f = w ? _wfopen(w, L"ab") : NULL;
    free(w);
#else
    FILE* f = fopen(c, "ab");
#endif
    if (!f) {
        free(c);
        pa_raise_c("OSError", "cannot touch file");
    }
    fclose(f);
    free(c);
    return 0;
}

/* dir + sep + name without duplicating trailing separator. */
static char* path_join_cstr(const char* dir, const char* name) {
    size_t dn = strlen(dir);
    size_t nn = strlen(name);
    int sep = dn > 0 && !dt_is_sep(dir[dn - 1]);
    char* b = (char*)malloc(dn + nn + (size_t)sep + 1);
    if (!b) panic_c("out of memory");
    memcpy(b, dir, dn);
    size_t k = dn;
#if defined(_WIN32)
    if (sep) b[k++] = (memchr(dir, '\\', dn) != NULL) ? '\\' : '/';
#else
    if (sep) b[k++] = '/';
#endif
    memcpy(b + k, name, nn);
    b[k + nn] = '\0';
    return b;
}

static void path_list_push(PyAdamasList* out, const char* full) {
    size_t n = strlen(full);
    PyAdamasStr* s = str_alloc_raw((int64_t)n);
    memcpy((char*)s->data, full, n);
    str_seal(s);
    /* Ownership of pilot_local_pa_path_new result transfers directly to list. */
    pa_list_append(out, (int64_t)pilot_local_pa_path_new(s), 2);
}

static int path_is_dot(const char* name) {
    return (int)kernel_rt_path_is_dot((const uint8_t*)name, (int64_t)strlen(name));
}

PyAdamasList* pa_path_iterdir(PyAdamasPath* p) {
    char* c = path_cstr(p);
    DIR* d = opendir(c);
    if (!d) {
        free(c);
        pa_raise_c("FileNotFoundError", "No such file or directory");
    }
    PyAdamasList* out = pa_list_new(0, 1);
    /* Pin out across str_alloc/pilot_local_pa_path_new allocations inside path_list_push. */
    pa_gc_pin(out);
    struct dirent* e;
    while ((e = readdir(d)) != NULL) {
        if (path_is_dot(e->d_name)) continue;
        char* full = path_join_cstr(c, e->d_name);
        path_list_push(out, full);
        free(full);
    }
    closedir(d);
    free(c);
    pa_gc_unpin(out);
    return out;
}

/* Single-segment glob matching (* and ?; no character classes). */
static int path_pat_match(const char* p, int64_t pn, const char* s, int64_t sn) {
    return (int)kernel_rt_path_glob_match((const uint8_t*)p, pn, (const uint8_t*)s, sn);
}

typedef struct {
    const char* p;
    int64_t n;
} PatSeg;

static void glob_walk(const char* dir, const PatSeg* segs, int64_t nseg, int64_t idx,
                      PyAdamasList* out) {
    if (idx >= nseg) {
        path_list_push(out, dir);
        return;
    }
    const PatSeg* sg = &segs[idx];
    int last = idx == nseg - 1;

    /* ** matches zero or more directory segments. */
    if (sg->n == 2 && sg->p[0] == '*' && sg->p[1] == '*') {
        glob_walk(dir, segs, nseg, idx + 1, out);
        DIR* d = opendir(dir);
        if (!d) return;
        struct dirent* e;
        while ((e = readdir(d)) != NULL) {
            if (path_is_dot(e->d_name)) continue;
            char* sub = path_join_cstr(dir, e->d_name);
#if defined(_WIN32)
            struct _stat64 st;
            if (dt_win_stat_utf8(sub, &st) == 0 && S_ISDIR(st.st_mode)) glob_walk(sub, segs, nseg, idx, out);
#else
            struct stat st;
            if (stat(sub, &st) == 0 && S_ISDIR(st.st_mode)) glob_walk(sub, segs, nseg, idx, out);
#endif
            free(sub);
        }
        closedir(d);
        return;
    }

    DIR* d = opendir(dir);
    if (!d) return;
    struct dirent* e;
    while ((e = readdir(d)) != NULL) {
        if (path_is_dot(e->d_name)) continue;
        if (!path_pat_match(sg->p, sg->n, e->d_name, (int64_t)strlen(e->d_name))) continue;
        char* sub = path_join_cstr(dir, e->d_name);
        if (last) {
            path_list_push(out, sub);
        } else {
#if defined(_WIN32)
            struct _stat64 st;
            if (dt_win_stat_utf8(sub, &st) == 0 && S_ISDIR(st.st_mode)) glob_walk(sub, segs, nseg, idx + 1, out);
#else
            struct stat st;
            if (stat(sub, &st) == 0 && S_ISDIR(st.st_mode)) glob_walk(sub, segs, nseg, idx + 1, out);
#endif
        }
        free(sub);
    }
    closedir(d);
}

PyAdamasList* pa_path_glob(PyAdamasPath* p, PyAdamasStr* pattern) {
    /* Absolute patterns start at root; relative patterns start at self. */
#if defined(_WIN32)
    int64_t drv = dt_win_drive(pattern->data, pattern->len);
    int absolute = (drv == 2 && pattern->len > 2 && dt_is_sep(pattern->data[2])) ||
                   (pattern->len > 0 && dt_is_sep(pattern->data[0]));
    char* base = NULL;
    int64_t i = 0;
    if (absolute) {
        if (drv == 2) {
            base = (char*)malloc(4);
            if (!base) panic_c("out of memory");
            base[0] = pattern->data[0];
            base[1] = ':';
            base[2] = pattern->data[2];
            base[3] = '\0';
            i = 3;
        } else {
            base = (char*)malloc(2);
            if (!base) panic_c("out of memory");
            base[0] = pattern->data[0];
            base[1] = '\0';
            i = 1;
        }
    } else {
        base = path_cstr(p);
    }
#else
    int absolute = pattern->len > 0 && pattern->data[0] == '/';
    char* base = absolute ? NULL : path_cstr(p);
    if (absolute) {
        base = (char*)malloc(2);
        if (!base) panic_c("out of memory");
        base[0] = '/';
        base[1] = '\0';
    }
    int64_t i = 0;
#endif

    /* Split path segments, ignoring consecutive and trailing separators. */
    PatSeg segs[32];
    int64_t nseg = 0;
    int64_t n = pattern->len;
    while (i < n) {
        while (i < n && dt_is_sep(pattern->data[i])) ++i;
        int64_t st = i;
        while (i < n && !dt_is_sep(pattern->data[i])) ++i;
        if (i > st) {
            if (nseg >= 32) {
                free(base);
                pa_raise_c("ValueError", "pathlib: pattern has too many segments");
            }
            segs[nseg].p = pattern->data + st;
            segs[nseg].n = i - st;
            ++nseg;
        }
    }

    PyAdamasList* out = pa_list_new(0, 1);
    /* Pin out across recursive glob_walk allocations. */
    pa_gc_pin(out);
    if (nseg > 0) glob_walk(base, segs, nseg, 0, out);
    pa_gc_unpin(out);
    free(base);
    return out;
}

// Delegate rglob(pattern) to glob("**/" + pattern).
PyAdamasList* pa_path_rglob(PyAdamasPath* p, PyAdamasStr* pattern) {
    int64_t n = pattern ? pattern->len : 0;
    char* pref = (char*)malloc((size_t)n + 4);
    if (!pref) panic_c("out of memory");
    memcpy(pref, "**/", 3);
    if (n) memcpy(pref + 3, pattern->data, (size_t)n);
    PyAdamasStr* pre = str_new(pref, n + 3);
    free(pref);
    /* Pin pre across pa_path_glob allocations. */
    pa_gc_pin(pre);
    PyAdamasList* out = pa_path_glob(p, pre);
    pa_gc_unpin(pre);
    pa_rc_dec(pre);
    return out;
}

int64_t pa_path_mkdir(PyAdamasPath* p, int64_t mode, int64_t parents, int64_t exist_ok) {
    char* c = path_cstr(p);
#if defined(_WIN32)
    (void)mode;
    struct _stat64 st;
    int existed = dt_win_stat_utf8(c, &st) == 0;
    if (existed) {
        if (!S_ISDIR(st.st_mode) || !exist_ok) {
            free(c);
            pa_raise_c("FileExistsError", "File exists");
        }
        free(c);
        return 0;
    }

    if (!parents) {
        wchar_t* w = pa_win_path(c);
        int rc = w ? _wmkdir(w) : -1;
        int e = errno;
        free(w);
        free(c);
        if (rc != 0) pa_raise_c(e == ENOENT ? "FileNotFoundError" : "OSError", "cannot create directory");
        return 0;
    }

    int64_t n = (int64_t)strlen(c);
    int64_t start_i = dt_win_drive(c, n) == 2 ? 3 : 1;
    if (start_i > n) start_i = n;
    for (int64_t i = start_i; i <= n; ++i) {
        if (i != n && !dt_is_sep(c[i])) continue;
        char save = c[i];
        c[i] = '\0';
        if (c[0]) {
            wchar_t* w = pa_win_path(c);
            int rc = w ? _wmkdir(w) : -1;
            int e = errno;
            free(w);
            if (rc != 0 && e != EEXIST) {
                struct _stat64 st2;
                if (!(i < n && dt_win_stat_utf8(c, &st2) == 0 && S_ISDIR(st2.st_mode))) {
                    c[i] = save;
                    free(c);
                    pa_raise_c("OSError", "cannot create directory");
                }
            }
        }
        c[i] = save;
    }
    free(c);
    return 0;
#else
    struct stat st;
    int existed = stat(c, &st) == 0;
    if (existed) {
        if (!S_ISDIR(st.st_mode) || !exist_ok) {
            free(c);
            pa_raise_c("FileExistsError", "File exists");
        }
        free(c);
        return 0;
    }

    if (!parents) {
        if (mkdir(c, (mode_t)mode) != 0) {
            int e = errno;
            free(c);
            pa_raise_c(e == ENOENT ? "FileNotFoundError" : "OSError", "cannot create directory");
        }
        free(c);
        return 0;
    }

    int64_t n = (int64_t)strlen(c);
    for (int64_t i = 1; i <= n; ++i) {
        if (i != n && c[i] != '/') continue;
        char save = c[i];
        c[i] = '\0';
        if (c[0] && mkdir(c, (mode_t)mode) != 0 && errno != EEXIST) {
            c[i] = save;
            free(c);
            pa_raise_c("OSError", "cannot create directory");
        }
        c[i] = save;
    }
    free(c);
    return 0;
#endif
}

MARK(pa_path_exists);
MARK(pa_path_is_file);
MARK(pa_path_is_dir);
MARK(pa_path_read_text);
MARK(pa_path_write_text);
MARK(pa_path_read_bytes);
MARK(pa_path_write_bytes);
MARK(pa_path_resolve);
MARK(pa_path_absolute);
MARK(pa_path_touch);
MARK(pa_path_iterdir);
MARK(pa_path_glob);
MARK(pa_path_rglob);
MARK(pa_path_mkdir);
