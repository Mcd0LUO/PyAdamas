#include "rt_os_private.h"

#include <stdlib.h>
#include <wchar.h>
#include <unistd.h>

/* os.path.join: '/' on POSIX; Windows handles '/', '\\', and drive prefixes. */
PyAdamasStr* pa_os_path_join(PyAdamasList* parts) {
    size_t cap = 64, len = 0;
    char* out = (char*)malloc(cap);
    if (!out) panic_c("out of memory");
    out[0] = '\0';
    for (int64_t i = 0; i < parts->len; ++i) {
        PyAdamasStr* p = (PyAdamasStr*)parts->data[i];
        int64_t n = p->len;
        size_t need = len + (size_t)n + 2;
        if (need > cap) {
            while (need > cap) cap *= 2;
            char* nb = (char*)realloc(out, cap);
            if (!nb) panic_c("out of memory");
            out = nb;
        }
#if defined(_WIN32)
        int64_t pdrv = os_win_drive(p->data, n);
        if (pdrv > 0) {
            memcpy(out, p->data, (size_t)n);
            len = (size_t)n;
        } else if (n > 0 && os_is_sep(p->data[0])) {
            size_t keep = (len >= 2 && os_win_drive(out, (int64_t)len) == 2) ? 2 : 0;
            memcpy(out + keep, p->data, (size_t)n);
            len = keep + (size_t)n;
        } else if (len == 0 || os_is_sep(out[len - 1]) || (len == 2 && os_win_drive(out, 2) == 2)) {
            memcpy(out + len, p->data, (size_t)n);
            len += (size_t)n;
        } else {
            char sep = (memchr(out, '\\', len) != NULL) ? '\\' : '/';
            out[len++] = sep;
            memcpy(out + len, p->data, (size_t)n);
            len += (size_t)n;
        }
#else
        if (n > 0 && p->data[0] == '/') {
            memcpy(out, p->data, (size_t)n);
            len = (size_t)n;
        } else if (len == 0 || out[len - 1] == '/') {
            memcpy(out + len, p->data, (size_t)n);
            len += (size_t)n;
        } else {
            out[len++] = '/';
            memcpy(out + len, p->data, (size_t)n);
            len += (size_t)n;
        }
#endif
        out[len] = '\0';
    }
    PyAdamasStr* res = str_new(out, (int64_t)len);
    free(out);
    return res;
}

/* os.path.isabs: Windows matches CPython ntpath.isabs; POSIX checks leading '/'. */
int64_t pa_os_path_isabs(PyAdamasStr* s) {
    if (!s || s->len <= 0) return 0;
#if defined(_WIN32)
    int64_t n = s->len;
    const char* d = s->data;
    int64_t off = 1;
    if ((unsigned char)d[0] >= 0x80) {
        while (off < n && ((unsigned char)d[off] & 0xC0) == 0x80) ++off;
    }
    int c1_sep = (n >= 2 && (d[0] == '\\' || d[0] == '/') && (d[1] == '\\' || d[1] == '/'));
    int drv_sep = (off < n && d[off] == ':' && off + 1 < n && (d[off + 1] == '\\' || d[off + 1] == '/'));
    return (c1_sep || drv_sep) ? 1 : 0;
#else
    return s->data[0] == '/' ? 1 : 0;
#endif
}

/* os.path.commonprefix: back off to a UTF-8 code-point leading byte so multibyte chars are not split. */
PyAdamasStr* pa_os_path_commonprefix(PyAdamasList* paths) {
    if (!paths || paths->len == 0) return str_new("", 0);
    PyAdamasStr* first = (PyAdamasStr*)paths->data[0];
    int64_t n = first->len;
    for (int64_t k = 1; k < paths->len && n > 0; ++k) {
        PyAdamasStr* s = (PyAdamasStr*)paths->data[k];
        int64_t lim = n < s->len ? n : s->len;
        int64_t i = 0;
        while (i < lim && first->data[i] == s->data[i]) ++i;
        n = i;
    }
    while (n > 0 && ((unsigned char)first->data[n] & 0xC0) == 0x80) --n;
    return str_new(first->data, n);
}

static int64_t last_slash(const char* p, int64_t n) {
#if defined(_WIN32)
    int64_t drv = os_win_drive(p, n);
    for (int64_t i = n - 1; i >= drv; --i)
        if (os_is_sep(p[i])) return i;
    return drv - 1;
#else
    for (int64_t i = n - 1; i >= 0; --i)
        if (p[i] == '/') return i;
    return -1;
#endif
}

PyAdamasStr* pa_os_path_basename(PyAdamasStr* s) {
    int64_t i = last_slash(s->data, s->len);
    return str_new(s->data + i + 1, s->len - i - 1);
}

/* Strip trailing separators from head unless it is a pure root (or Windows drive root). */
static int64_t path_head_len(const char* path, int64_t end) {
    int64_t n = end;
#if defined(_WIN32)
    int64_t drv = os_win_drive(path, end);
    while (n > drv && os_is_sep(path[n - 1])) --n;
    return n > drv ? n : end;
#else
    while (n && path[n - 1] == '/') --n;
    return n ? n : end;
#endif
}

PyAdamasStr* pa_os_path_dirname(PyAdamasStr* s) {
    int64_t end = path_head_len(s->data, last_slash(s->data, s->len) + 1);
    return str_new(s->data, end);
}

PyAdamasList* pa_os_path_split(PyAdamasStr* s) {
    int64_t n = s->len;
    int64_t i = last_slash(s->data, n) + 1;
    int64_t head_len = path_head_len(s->data, i);
    PyAdamasStr* head = str_new(s->data, head_len);
    pa_gc_pin(head);
    PyAdamasStr* tail = str_new(s->data + i, n - i);
    pa_gc_pin(tail);
    PyAdamasList* out = pa_list_new(2, 1);
    pa_gc_pin(out);
    // Do not inc: transfer producer rc=1 from str_new directly into pa_list_append.
    pa_list_append(out, (int64_t)head, 2);
    pa_list_append(out, (int64_t)tail, 2);
    pa_gc_unpin(out);
    pa_gc_unpin(tail);
    pa_gc_unpin(head);
    return out;
}

PyAdamasList* pa_os_path_splitext(PyAdamasStr* s) {
    int64_t sep = last_slash(s->data, s->len);
    int64_t dot = -1;
    for (int64_t i = s->len - 1; i > sep; --i)
        if (s->data[i] == '.') {
            dot = i;
            break;
        }
    int64_t cut = s->len;
    if (dot > sep) {
        // Leading dots only (e.g. ".bashrc") are not file extensions.
        int64_t k = sep + 1;
        while (k < dot && s->data[k] == '.') ++k;
        if (k < dot) cut = dot;
    }
    PyAdamasList* out = pa_list_new(2, 1);
    /* Root each allocated object across subsequent allocations in splitext. */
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
}

typedef struct {
    const char* p;
    int64_t n;
} PathComp;

PyAdamasStr* pa_os_path_normpath(PyAdamasStr* s) {
    const char* p = s->data;
    int64_t n = s->len;
#if defined(_WIN32)
    int64_t drv = os_win_drive(p, n);
    char out_sep = (memchr(p, '\\', (size_t)n) != NULL) ? '\\' : '/';
    int64_t i = drv;
    int64_t initial_slashes = 0;
    if (i < n && os_is_sep(p[i])) {
        initial_slashes = 1;
        if (drv == 0 && i + 1 < n && os_is_sep(p[i + 1]) && (i + 2 >= n || !os_is_sep(p[i + 2])))
            initial_slashes = 2;
        i += initial_slashes;
    }
#else
    int64_t drv = 0;
    char out_sep = '/';
    int64_t initial_slashes = 0;
    if (n > 0 && p[0] == '/') {
        initial_slashes = 1;
        if (n > 1 && p[1] == '/' && (n < 3 || p[2] != '/')) initial_slashes = 2;
    }
    int64_t i = 0;
#endif
    int64_t cap = 16, cnt = 0;
    PathComp* comps = (PathComp*)malloc(sizeof(PathComp) * (size_t)cap);
    if (!comps) panic_c("out of memory");
    while (i < n) {
        while (i < n && os_is_sep(p[i])) ++i;
        int64_t start = i;
        while (i < n && !os_is_sep(p[i])) ++i;
        int64_t len = i - start;
        if (len == 0 || (len == 1 && p[start] == '.')) continue;
        int is_dotdot = len == 2 && p[start] == '.' && p[start + 1] == '.';
        if (is_dotdot) {
            int top_is_dotdot = cnt > 0 && comps[cnt - 1].n == 2 &&
                                comps[cnt - 1].p[0] == '.' && comps[cnt - 1].p[1] == '.';
            if (cnt > 0 && !top_is_dotdot) {
                --cnt;
                continue;
            }
            if (!initial_slashes || top_is_dotdot) {
                if (cnt == cap) {
                    cap *= 2;
                    comps = (PathComp*)realloc(comps, sizeof(PathComp) * (size_t)cap);
                    if (!comps) panic_c("out of memory");
                }
                comps[cnt].p = p + start;
                comps[cnt].n = len;
                ++cnt;
            }
            continue;
        }
        if (cnt == cap) {
            cap *= 2;
            comps = (PathComp*)realloc(comps, sizeof(PathComp) * (size_t)cap);
            if (!comps) panic_c("out of memory");
        }
        comps[cnt].p = p + start;
        comps[cnt].n = len;
        ++cnt;
    }
    int64_t total = drv + initial_slashes;
    for (int64_t k = 0; k < cnt; ++k) total += comps[k].n + (k ? 1 : 0);
    if (total == 0) {
        free(comps);
        return str_new(".", 1);
    }
    PyAdamasStr* out = str_alloc_raw(total);
    char* q = (char*)out->data;
    int64_t pos = 0;
    for (int64_t k = 0; k < drv; ++k) q[pos++] = p[k];
    for (int64_t k = 0; k < initial_slashes; ++k) q[pos++] = out_sep;
    for (int64_t k = 0; k < cnt; ++k) {
        if (k) q[pos++] = out_sep;
        memcpy(q + pos, comps[k].p, (size_t)comps[k].n);
        pos += comps[k].n;
    }
    free(comps);
    return str_seal(out);
}

PyAdamasStr* pa_os_path_abspath(PyAdamasStr* s) {
#if defined(_WIN32)
    const char* raw = (s && s->len > 0) ? s->data : ".";
    wchar_t* w = pa_win_path(raw);
    if (!w) os_raise("abspath", errno);
    wchar_t* full = _wfullpath(NULL, w, 0);
    int err = errno;
    free(w);
    if (!full) os_raise("abspath", err);
    char* u = pa_win_utf8_from_wide(full);
    err = errno;
    free(full);
    if (!u) os_raise("abspath", err);
    PyAdamasStr* out = str_new(u, (int64_t)strlen(u));
    free(u);
    return out;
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
    /* Pin tmp across normpath allocation. */
    pa_gc_pin(tmp);
    PyAdamasStr* out = pa_os_path_normpath(tmp);
    pa_gc_unpin(tmp);
    pa_rc_dec(tmp);
    return out;
#endif
}

/* os.path.relpath(path, start="."): normalize both via abspath and drop common components. */
PyAdamasStr* pa_os_path_relpath(PyAdamasStr* path, PyAdamasStr* start) {
    if (!path || path->len == 0) pa_raise_c("ValueError", "no path specified");
    int start_owned = 0;
    if (!start) {
        start = str_new(".", 1);
        start_owned = 1;
    }
    pa_gc_pin(start);
#if defined(_WIN32)
    PyAdamasStr* pabs = pa_os_path_abspath(path);
    pa_gc_pin(pabs);
    PyAdamasStr* sabs = pa_os_path_abspath(start);
    pa_gc_pin(sabs);
    int64_t pdrv = os_win_drive(pabs->data, pabs->len);
    int64_t sdrv = os_win_drive(sabs->data, sabs->len);
    if (pdrv != sdrv || (pdrv == 2 && tolower((unsigned char)pabs->data[0]) != tolower((unsigned char)sabs->data[0]))) {
        pa_gc_unpin(sabs);
        pa_gc_unpin(pabs);
        pa_gc_unpin(start);
        pa_rc_dec(sabs);
        pa_rc_dec(pabs);
        if (start_owned) pa_rc_dec(start);
        pa_raise_c("ValueError", "path is on different drive");
    }
#else
    int64_t pdrv = 0, sdrv = 0;
    PyAdamasStr* pabs = (path->len > 0 && path->data[0] == '/')
                            ? pa_os_path_normpath(path)
                            : pa_os_path_abspath(path);
    pa_gc_pin(pabs);
    PyAdamasStr* sabs = (start->len > 0 && start->data[0] == '/')
                            ? pa_os_path_normpath(start)
                            : pa_os_path_abspath(start);
    pa_gc_pin(sabs);
#endif

    int64_t sn = 0, pn = 0, k = sdrv;
    while (k < sabs->len) {
        while (k < sabs->len && os_is_sep(sabs->data[k])) ++k;
        if (k >= sabs->len) break;
        ++sn;
        while (k < sabs->len && !os_is_sep(sabs->data[k])) ++k;
    }
    k = pdrv;
    while (k < pabs->len) {
        while (k < pabs->len && os_is_sep(pabs->data[k])) ++k;
        if (k >= pabs->len) break;
        ++pn;
        while (k < pabs->len && !os_is_sep(pabs->data[k])) ++k;
    }
    int64_t* sst = (int64_t*)malloc(sizeof(int64_t) * (size_t)(sn > 0 ? sn : 1));
    int64_t* sln = (int64_t*)malloc(sizeof(int64_t) * (size_t)(sn > 0 ? sn : 1));
    int64_t* pst = (int64_t*)malloc(sizeof(int64_t) * (size_t)(pn > 0 ? pn : 1));
    int64_t* pln = (int64_t*)malloc(sizeof(int64_t) * (size_t)(pn > 0 ? pn : 1));
    if (!sst || !sln || !pst || !pln) panic_c("out of memory");
    k = sdrv;
    for (int64_t c = 0; c < sn; ++c) {
        while (k < sabs->len && os_is_sep(sabs->data[k])) ++k;
        int64_t st = k;
        while (k < sabs->len && !os_is_sep(sabs->data[k])) ++k;
        sst[c] = st;
        sln[c] = k - st;
    }
    k = pdrv;
    for (int64_t c = 0; c < pn; ++c) {
        while (k < pabs->len && os_is_sep(pabs->data[k])) ++k;
        int64_t st = k;
        while (k < pabs->len && !os_is_sep(pabs->data[k])) ++k;
        pst[c] = st;
        pln[c] = k - st;
    }
    int64_t common = 0;
    while (common < sn && common < pn) {
        if (sln[common] != pln[common] ||
            memcmp(sabs->data + sst[common], pabs->data + pst[common],
                   (size_t)sln[common]) != 0)
            break;
        ++common;
    }

    /* Empty relative result returns "." (CPython semantics). */
    int64_t need = 2;
    for (int64_t c = common; c < sn; ++c) need += 3;
    for (int64_t c = common; c < pn; ++c) need += pln[c] + 1;
    char* buf = (char*)malloc((size_t)need + 1);
    if (!buf) panic_c("out of memory");
    int64_t pos = 0;
    for (int64_t c = common; c < sn; ++c) {
        if (pos) buf[pos++] = '/';
        buf[pos++] = '.';
        buf[pos++] = '.';
    }
    for (int64_t c = common; c < pn; ++c) {
        if (pos) buf[pos++] = '/';
        memcpy(buf + pos, pabs->data + pst[c], (size_t)pln[c]);
        pos += pln[c];
    }
    if (pos == 0) buf[pos++] = '.';
    PyAdamasStr* out = str_new(buf, pos);
    free(buf);
    free(sst);
    free(sln);
    free(pst);
    free(pln);
    pa_gc_unpin(sabs);
    pa_gc_unpin(pabs);
    pa_gc_unpin(start);
    pa_rc_dec(sabs);
    pa_rc_dec(pabs);
    if (start_owned) pa_rc_dec(start);
    return out;
}

PyAdamasStr* pa_os_path_expanduser(PyAdamasStr* s) {
    if (s->len == 0 || s->data[0] != '~') return str_new(s->data, s->len);
    int64_t i = 1;
    while (i < s->len && !os_is_sep(s->data[i])) ++i;
    if (i != 1) return str_new(s->data, s->len);  // ~user not supported
    const char* home = getenv("HOME");
#if defined(_WIN32)
    char win_home[MAX_PATH * 3];
    if (!home || !*home) {
        home = getenv("USERPROFILE");
        if (!home || !*home) {
            const char* hd = getenv("HOMEDRIVE");
            const char* hp = getenv("HOMEPATH");
            if (hd && hp) {
                snprintf(win_home, sizeof win_home, "%s%s", hd, hp);
                home = win_home;
            }
        }
    }
#endif
    if (!home) return str_new(s->data, s->len);
    size_t hl = strlen(home);
    char* joined = (char*)malloc(hl + (size_t)(s->len - 1) + 1);
    if (!joined) panic_c("out of memory");
    memcpy(joined, home, hl);
    memcpy(joined + hl, s->data + 1, (size_t)(s->len - 1));
    joined[hl + (size_t)(s->len - 1)] = 0;
    PyAdamasStr* out = str_new(joined, (int64_t)(hl + (size_t)(s->len - 1)));
    free(joined);
    return out;
}

PyAdamasStr* pa_os_path_realpath(PyAdamasStr* s) {
#if defined(_WIN32)
    return pa_os_path_abspath(s);
#else
    char* r = realpath(s->data, NULL);
    if (!r) return str_new(s->data, s->len);
    PyAdamasStr* out = str_new(r, (int64_t)strlen(r));
    free(r);
    return out;
#endif
}
