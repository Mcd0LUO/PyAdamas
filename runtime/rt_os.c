// rt_os.c —— os 模块：目录与文件系统操作
#include "rt_internal.h"

#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include <errno.h>
#include <sys/stat.h>
#if defined(_WIN32)
#include <io.h>
#else
#include <sys/statvfs.h>
#endif
#include <sys/types.h>
#include <sys/utsname.h>
#include <unistd.h>
#if defined(_WIN32)
#include <ctype.h>
#include "win_shim/utf8.h"
#endif

static void os_raise(const char* what, int err) {
    const char* type = "OSError";
    switch (err) {
        case ENOENT: type = "FileNotFoundError"; break;
        case EEXIST: type = "FileExistsError"; break;
        case EACCES:
        case EPERM: type = "PermissionError"; break;
        case ENOTDIR: type = "NotADirectoryError"; break;
        case EISDIR: type = "IsADirectoryError"; break;
        default: break;
    }
    char buf[512];
    snprintf(buf, sizeof buf, "%s: %s", what, strerror(err));
    pa_raise_c(type, buf);
}

#if defined(_WIN32)
static inline int os_is_sep(char c) { return c == '/' || c == '\\'; }

static inline int64_t os_win_drive(const char* p, int64_t n) {
    if (n >= 2 && isalpha((unsigned char)p[0]) && p[1] == ':') return 2;
    return 0;
}

static int win_stat_utf8(const char* path, struct _stat64* st) {
    size_t len = strlen(path);
    char* tmp = NULL;
    const char* target = path;
    while (len > 1 && os_is_sep(path[len - 1])) {
        if (len == 3 && os_win_drive(path, 3) == 2) break;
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
    int err = errno;
    free(w);
    errno = err;
    return rc;
}

static int win_map_last_error(DWORD e) {
    switch (e) {
        case ERROR_FILE_NOT_FOUND:
        case ERROR_PATH_NOT_FOUND: return ENOENT;
        case ERROR_FILE_EXISTS:
        case ERROR_ALREADY_EXISTS: return EEXIST;
        case ERROR_ACCESS_DENIED:
        case ERROR_SHARING_VIOLATION: return EACCES;
        case ERROR_DIRECTORY: return ENOTDIR;
        case ERROR_NOT_SAME_DEVICE: return EXDEV;
        default: return EIO;
    }
}
#else
static inline int os_is_sep(char c) { return c == '/'; }
#endif

void pa_os_mkdir(PyAdamasStr* path) {
#if defined(_WIN32)
    wchar_t* w = pa_win_path(path->data);
    if (!w) os_raise("mkdir", errno);
    int rc = _wmkdir(w);
    int err = errno;
    free(w);
    if (rc != 0) os_raise("mkdir", err);
#else
    if (mkdir(path->data, 0777) != 0) os_raise("mkdir", errno);
#endif
}

void pa_os_rmdir(PyAdamasStr* path) {
#if defined(_WIN32)
    wchar_t* w = pa_win_path(path->data);
    if (!w) os_raise("rmdir", errno);
    int rc = _wrmdir(w);
    int err = errno;
    free(w);
    if (rc != 0) os_raise("rmdir", err);
#else
    if (rmdir(path->data) != 0) os_raise("rmdir", errno);
#endif
}

void pa_os_remove(PyAdamasStr* path) {
#if defined(_WIN32)
    wchar_t* w = pa_win_path(path->data);
    if (!w) os_raise("remove", errno);
    int rc = _wunlink(w);
    int err = errno;
    free(w);
    if (rc) os_raise("remove", err);
#else
    if (unlink(path->data) != 0) os_raise("remove", errno);
#endif
}

int64_t pa_os_path_islink(PyAdamasStr* path) {
#if defined(_WIN32)
    wchar_t* w = pa_win_path(path->data);
    if (!w) return 0;
    DWORD attr = GetFileAttributesW(w);
    free(w);
    if (attr == INVALID_FILE_ATTRIBUTES) return 0;
    return (attr & FILE_ATTRIBUTE_REPARSE_POINT) ? 1 : 0;
#else
    struct stat st;
    if (lstat(path->data, &st) != 0) return 0;
    return S_ISLNK(st.st_mode) ? 1 : 0;
#endif
}

void pa_os_close(int64_t fd) {
    if (close((int)fd) != 0) os_raise("close", errno);
}

void pa_os_rename(PyAdamasStr* from, PyAdamasStr* to) {
#if defined(_WIN32)
    wchar_t* wf = pa_win_path(from->data);
    if (!wf) os_raise("rename", errno);
    wchar_t* wt = pa_win_path(to->data);
    if (!wt) { int err = errno; free(wf); os_raise("rename", err); }
    BOOL ok = MoveFileExW(wf, wt, MOVEFILE_REPLACE_EXISTING);
    DWORD gle = ok ? 0 : GetLastError();
    free(wf);
    free(wt);
    if (!ok) os_raise("rename", win_map_last_error(gle));
#else
    if (rename(from->data, to->data) != 0) os_raise("rename", errno);
#endif
}

PyAdamasStr* pa_os_getcwd(void) {
#if defined(_WIN32)
    wchar_t* w = _wgetcwd(NULL, 0);
    if (!w) os_raise("getcwd", errno);
    char* u = pa_win_utf8_from_wide(w);
    int err = errno;
    free(w);
    if (!u) os_raise("getcwd", err);
    PyAdamasStr* res = str_new(u, (int64_t)strlen(u));
    free(u);
    return res;
#else
    char buf[4096];
    if (!getcwd(buf, sizeof buf)) os_raise("getcwd", errno);
    return str_new(buf, (int64_t)strlen(buf));
#endif
}

int64_t pa_os_cpu_count(void) {
    long n = sysconf(_SC_NPROCESSORS_ONLN);
    return n > 0 ? (int64_t)n : 1;
}

/* os.path.join：POSIX 按 '/'，Windows 兼容 '/'、'\\' 与盘符（优先沿用已存在的分隔符）。 */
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

int64_t pa_os_path_exists(PyAdamasStr* path) {
    return pa_os_access(path, F_OK);
}

int64_t pa_os_path_isdir(PyAdamasStr* path) {
#if defined(_WIN32)
    struct _stat64 st;
    return win_stat_utf8(path->data, &st) == 0 && S_ISDIR(st.st_mode) ? 1 : 0;
#else
    struct stat st;
    return stat(path->data, &st) == 0 && S_ISDIR(st.st_mode) ? 1 : 0;
#endif
}

int64_t pa_os_path_isfile(PyAdamasStr* path) {
#if defined(_WIN32)
    struct _stat64 st;
    return win_stat_utf8(path->data, &st) == 0 && S_ISREG(st.st_mode) ? 1 : 0;
#else
    struct stat st;
    return stat(path->data, &st) == 0 && S_ISREG(st.st_mode) ? 1 : 0;
#endif
}

/* os.path.isabs：Win64 逐字符对齐 CPython 3.14 ntpath.isabs（前 3 个码点把 '/' 归一为 '\' 后，
   要求第 2 码点 ':' 且第 3 码点分隔符，或前两个码点都是分隔符）；POSIX 看首字节 '/'。 */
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

/* os.path.commonprefix：最长公共前缀；s->len 是 UTF-8 字节数，字节前缀回退到
   UTF-8 码点首字节边界即可避免把多字节汉字/emoji 切半个。 */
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

/* ── os 扩展：目录枚举、环境变量 ─────────────────────────────── */

PyAdamasList* pa_os_listdir(PyAdamasStr* path) {
    DIR* d = opendir(path->data);
    if (!d) os_raise("listdir", errno);
    PyAdamasList* out = pa_list_new(0, 1);
    /* 目录项多时循环里的 str_new 必然会撞上主收集；out 只在 C 局部变量里。 */
    pa_gc_pin(out);
    struct dirent* e;
    while ((e = readdir(d)) != NULL) {
        if (strcmp(e->d_name, ".") == 0 || strcmp(e->d_name, "..") == 0) continue;
        PyAdamasStr* s = str_new(e->d_name, (int64_t)strlen(e->d_name));
        pa_list_append(out, (int64_t)s, 2);
    }
    closedir(d);
    pa_gc_unpin(out);
    return out;
}

PyAdamasStr* pa_os_getenv(PyAdamasStr* name, PyAdamasStr* def) {
#if defined(_WIN32)
    wchar_t* wn = pa_win_path(name->data);
    const wchar_t* wv = wn ? _wgetenv(wn) : NULL;
    free(wn);
    if (!wv) return def ? str_new(def->data, def->len) : NULL;
    char* uv = pa_win_utf8_from_wide(wv);
    if (!uv) return def ? str_new(def->data, def->len) : NULL;
    PyAdamasStr* res = str_new(uv, (int64_t)strlen(uv));
    free(uv);
    return res;
#else
    const char* v = getenv(name->data);
    // 0.952：没给 default 时返回 NULL（None）。堆类型的 None 就是 NULL 指针，
    // 与空串（非 NULL）可区分 —— 这是 None/0 分家在堆类型上的那一半。
    if (!v) return def ? str_new(def->data, def->len) : NULL;
    return str_new(v, (int64_t)strlen(v));
#endif
}

/* ── os.path 文本处理 ────────────────────────────────────────── */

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

/* posixpath：去掉 head 末尾的分隔符，但纯根目录（及 Windows 盘符根）原样保留。 */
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
        // basename 里点号前面必须还有非点字符，".bashrc" 不算扩展名
        int64_t k = sep + 1;
        while (k < dot && s->data[k] == '.') ++k;
        if (k < dot) cut = dot;
    }
    PyAdamasList* out = pa_list_new(2, 1);
    /* 三次分配：out、root、ext 依次是「只在本帧 C 局部变量里」的对象，
       后一次分配触发主收集时前一个必须已经在根上。 */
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
    /* normpath 内部还要分配；tmp 只在本帧 C 局部变量里。 */
    pa_gc_pin(tmp);
    PyAdamasStr* out = pa_os_path_normpath(tmp);
    pa_gc_unpin(tmp);
    pa_rc_dec(tmp);
    return out;
#endif
}

/* os.path.relpath(path, start=".")：CPython 口径（两边先 abspath 归一化，再按组件找公共前缀）。 */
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

    /* 结果 = "../" × (sn-common) + path 的剩余组件；空结果按 CPython 返回 "."。 */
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
    if (i != 1) return str_new(s->data, s->len);  // ~user 暂不支持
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

/* ── 补充的常用项 ───────────────────────────────────────────── */

int64_t pa_os_getpid(void) { return (int64_t)getpid(); }

int64_t pa_os_getuid(void) { return (int64_t)getuid(); }
int64_t pa_os_geteuid(void) { return (int64_t)geteuid(); }
int64_t pa_os_getppid(void) { return (int64_t)getppid(); }

int64_t pa_os_umask(int64_t mask) {
#if defined(_WIN32)
    return (int64_t)_umask((int)mask);
#else
    return (int64_t)umask((mode_t)mask);
#endif
}

/* os.urandom(n)：POSIX 读 /dev/urandom；Windows 走 RtlGenRandom。 */
PyAdamasStr* pa_os_urandom(int64_t n) {
    if (n < 0) pa_raise_c("ValueError", "negative argument not allowed");
    PyAdamasStr* s = str_alloc_raw(n);
    char* p = (char*)s->data;
    if (n > 0) {
#if defined(_WIN32)
        if (pa_win_urandom(p, (size_t)n) != 0) os_raise("urandom", EIO);
#else
        int fd = open("/dev/urandom", O_RDONLY);
        if (fd < 0) os_raise("urandom", errno);
        int64_t got = 0;
        while (got < n) {
            ssize_t r = read(fd, p + got, (size_t)(n - got));
            if (r <= 0) {
                int err = errno ? errno : EIO;
                close(fd);
                os_raise("urandom", err);
            }
            got += (int64_t)r;
        }
        close(fd);
#endif
    }
    return str_seal_n(s, n);
}

/* os.strerror(code)：strerror(3) 的文本。 */
PyAdamasStr* pa_os_strerror(int64_t code) {
    const char* m = strerror((int)code);
    if (!m) m = "Unknown error";
    return str_new(m, (int64_t)strlen(m));
}

void pa_os_chdir(PyAdamasStr* path) {
#if defined(_WIN32)
    wchar_t* w = pa_win_path(path->data);
    if (!w) os_raise("chdir", errno);
    int rc = _wchdir(w);
    int err = errno;
    free(w);
    if (rc != 0) os_raise("chdir", err);
#else
    if (chdir(path->data) != 0) os_raise("chdir", errno);
#endif
}

void pa_os_chmod(PyAdamasStr* path, int64_t mode) {
#if defined(_WIN32)
    wchar_t* w = pa_win_path(path->data);
    if (!w) os_raise("chmod", errno);
    int m = (mode & 0200) ? (_S_IREAD | _S_IWRITE) : _S_IREAD;
    int rc = _wchmod(w, m);
    int err = errno;
    free(w);
    if (rc != 0) os_raise("chmod", err);
#else
    if (chmod(path->data, (mode_t)mode) != 0) os_raise("chmod", errno);
#endif
}

int64_t pa_os_access(PyAdamasStr* path, int64_t mode) {
#if defined(_WIN32)
    wchar_t* w = pa_win_path(path->data);
    if (!w) return 0;
    int rc = _waccess(w, (int)mode & 6);
    free(w);
    return rc == 0;
#else
    return access(path->data, (int)mode) == 0 ? 1 : 0;
#endif
}

/* makedirs：逐级创建。中间层已存在直接跳过；最后一级已存在时，只有
   exist_ok 为真才不报错（和 CPython 一致）。 */
void pa_os_makedirs(PyAdamasStr* path, int64_t exist_ok) {
    int64_t n = path->len;
    if (n == 0) pa_raise_c("FileNotFoundError", "No such file or directory");
    char* buf = (char*)malloc((size_t)n + 1);
    if (!buf) panic_c("out of memory");
    memcpy(buf, path->data, (size_t)n);
    buf[n] = '\0';
#if defined(_WIN32)
    int64_t start_i = os_win_drive(buf, n) == 2 ? 3 : 1;
    if (start_i > n) start_i = n;
#else
    int64_t start_i = 1;
#endif
    for (int64_t i = start_i; i <= n; ++i) {
        if (i < n && !os_is_sep(buf[i])) continue;
        char save = buf[i];
        buf[i] = '\0';
#if defined(_WIN32)
        wchar_t* w = pa_win_path(buf);
        if (!w) { int e = errno; buf[i] = save; free(buf); os_raise("makedirs", e); }
        int rc = _wmkdir(w);
        int e = errno;
        free(w);
        if (rc != 0) {
            if (e != EEXIST || (i == n && !exist_ok)) {
                struct _stat64 st;
                if (!(i < n && win_stat_utf8(buf, &st) == 0 && S_ISDIR(st.st_mode))) {
                    buf[i] = save;
                    free(buf);
                    os_raise("makedirs", e);
                }
            }
        }
#else
        if (mkdir(buf, 0777) != 0) {
            int e = errno;
            if (e != EEXIST || (i == n && !exist_ok)) {
                buf[i] = save;
                free(buf);
                os_raise("makedirs", e);
            }
        }
#endif
        buf[i] = save;
    }
    free(buf);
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

int64_t pa_os_path_getsize(PyAdamasStr* s) {
#if defined(_WIN32)
    struct _stat64 st;
    if (win_stat_utf8(s->data, &st) != 0) os_raise("getsize", errno);
#else
    struct stat st;
    if (stat(s->data, &st) != 0) os_raise("getsize", errno);
#endif
    return (int64_t)st.st_size;
}

double pa_os_path_getmtime(PyAdamasStr* s) {
#if defined(_WIN32)
    struct _stat64 st;
    if (win_stat_utf8(s->data, &st) != 0) os_raise("getmtime", errno);
#else
    struct stat st;
    if (stat(s->data, &st) != 0) os_raise("getmtime", errno);
#endif
    return (double)st.st_mtime;
}

/* os.path.split：拆成 (head, tail)，规则与 posixpath 一致。 */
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
    // **不要再 inc。** str_new 返回的串本来就带 rc=1（产生者持有），
    // 而 pa_list_append 只存指针、不加引用 —— 直接把那份产生者引用转给
    // 列表即可。原来多 inc 一次，没人释放产生者那份：
    // ASan 实测 81_os_extra 泄漏 120 字节（os.path.split 的 head/tail）。
    pa_list_append(out, (int64_t)head, 2);
    pa_list_append(out, (int64_t)tail, 2);
    pa_gc_unpin(out);
    pa_gc_unpin(tail);
    pa_gc_unpin(head);
    return out;
}

int64_t pa_os_path_samefile(PyAdamasStr* a, PyAdamasStr* b) {
#if defined(_WIN32)
    wchar_t* wa = pa_win_path(a->data);
    if (!wa) return 0;
    wchar_t* wb = pa_win_path(b->data);
    if (!wb) { free(wa); return 0; }
    HANDLE ha = CreateFileW(wa, 0, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                            NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, NULL);
    HANDLE hb = CreateFileW(wb, 0, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                            NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, NULL);
    free(wa);
    free(wb);
    if (ha == INVALID_HANDLE_VALUE || hb == INVALID_HANDLE_VALUE) {
        if (ha != INVALID_HANDLE_VALUE) CloseHandle(ha);
        if (hb != INVALID_HANDLE_VALUE) CloseHandle(hb);
        return 0;
    }
    BY_HANDLE_FILE_INFORMATION ia, ib;
    BOOL ok = GetFileInformationByHandle(ha, &ia) && GetFileInformationByHandle(hb, &ib);
    CloseHandle(ha);
    CloseHandle(hb);
    if (!ok) return 0;
    return ia.dwVolumeSerialNumber == ib.dwVolumeSerialNumber &&
           ia.nFileIndexHigh == ib.nFileIndexHigh &&
           ia.nFileIndexLow == ib.nFileIndexLow;
#else
    struct stat sa, sb;
    if (stat(a->data, &sa) != 0 || stat(b->data, &sb) != 0) return 0;
    return sa.st_dev == sb.st_dev && sa.st_ino == sb.st_ino;
#endif
}


/* ── os.environ：每次访问从进程环境重新构造的 dict[str,str] 快照 ─────────
   Win64 走宽字符环境块（GetEnvironmentStringsW）转 UTF-8，避免 ANSI 代码页
   损坏非 ASCII 键值；下标写删由 lower 拦截直调 pa_os_environ_set/unset 写回
   真实进程环境。 */
void pa_os_environ_set(PyAdamasStr* k, PyAdamasStr* v) {
    if (!k || !v || k->len <= 0)
        pa_raise_c("ValueError", "empty environment variable name");
    if (memchr(k->data, '=', (size_t)k->len) ||
        (int64_t)strlen(k->data) != k->len ||
        (int64_t)strlen(v->data) != v->len)
        pa_raise_c("ValueError", "illegal environment variable name or value");
#if defined(_WIN32)
    wchar_t* wk = pa_win_path(k->data);
    if (!wk) os_raise("setenv", errno);
    wchar_t* wv = pa_win_path(v->data);
    if (!wv) { int err = errno; free(wk); os_raise("setenv", err); }
    int rc = _wputenv_s(wk, wv);
    free(wk);
    free(wv);
    if (rc != 0) os_raise("setenv", rc);
#else
    if (setenv(k->data, v->data, 1) != 0) os_raise("setenv", errno);
#endif
}

void pa_os_environ_unset(PyAdamasStr* k) {
    if (!k || k->len <= 0 || memchr(k->data, '=', (size_t)k->len) ||
        (int64_t)strlen(k->data) != k->len)
        pa_raise_c("ValueError", "illegal environment variable name");
#if defined(_WIN32)
    wchar_t* wk = pa_win_path(k->data);
    if (!wk) os_raise("unsetenv", errno);
    if (!_wgetenv(wk)) { free(wk); pa_raise_c("KeyError", k->data); }
    int rc = _wputenv_s(wk, L"");
    free(wk);
    if (rc != 0) os_raise("unsetenv", rc);
#else
    if (!getenv(k->data)) pa_raise_c("KeyError", k->data);
    if (unsetenv(k->data) != 0) os_raise("unsetenv", errno);
#endif
}

/* environ[k] 增强赋值读取现值：缺失抛 KeyError，返回新串（+1 归调用方）。 */
PyAdamasStr* pa_os_environ_get_req(PyAdamasStr* k) {
    if (!k || k->len <= 0) pa_raise_c("KeyError", k ? k->data : "");
#if defined(_WIN32)
    wchar_t* wk = pa_win_path(k->data);
    if (!wk) os_raise("getenv", errno);
    const wchar_t* wv = _wgetenv(wk);
    char* uv = wv ? pa_win_utf8_from_wide(wv) : NULL;
    free(wk);
    if (!uv) pa_raise_c("KeyError", k->data);
    PyAdamasStr* out = str_new(uv, (int64_t)strlen(uv));
    free(uv);
    return out;
#else
    const char* v = getenv(k->data);
    if (!v) pa_raise_c("KeyError", k->data);
    return str_new(v, (int64_t)strlen(v));
#endif
}

/* os.environ.pop(key[, default])：命中则删除并返回原值；缺失时返回 default 或抛 KeyError。
   default 的所有权移交规则与 pa_dict_pop 一致：命中时在 C 侧递减一份，缺失时转交调用方。 */
PyAdamasStr* pa_os_environ_pop(PyAdamasStr* k, int64_t has_def, PyAdamasStr* def) {
    if (!k || k->len <= 0) pa_raise_c("KeyError", k ? k->data : "");
    PyAdamasStr* cur = pa_os_getenv(k, NULL);
    if (!cur) {
        if (has_def) return def;
        pa_raise_c("KeyError", k->data);
    }
    if (has_def) pa_rc_dec((void*)def);
    pa_gc_pin(cur);
    pa_os_environ_unset(k);
    pa_gc_unpin(cur);
    return cur;
}

/* os.environ.update(dict[str, str])：按 dict 插入顺序逐项写回进程环境。 */
void pa_os_environ_update_dict(PyAdamasDict* d) {
    if (!d) return;
    int64_t n = d->len;
    for (int64_t i = 0; i < n; ++i) {
        PyAdamasStr* k = (PyAdamasStr*)(uintptr_t)pa_dict_key_at(d, i);
        PyAdamasStr* v = (PyAdamasStr*)(uintptr_t)pa_dict_val_at(d, i);
        pa_os_environ_set(k, v);
    }
}

PyAdamasDict* pa_os_environ(void) {
    PyAdamasDict* out = pa_dict_new(1, 1, 1, -1, -1);
    pa_gc_pin(out);
#if defined(_WIN32)
    wchar_t* block = GetEnvironmentStringsW();
    if (block) {
        wchar_t* p = block;
        while (*p) {
            wchar_t* eq = wcschr(p, L'=');
            size_t plen = wcslen(p);
            if (eq && eq != p) {
                size_t kn = (size_t)(eq - p);
                wchar_t* kw = (wchar_t*)malloc((kn + 1) * sizeof(wchar_t));
                if (!kw) {
                    FreeEnvironmentStringsW(block);
                    pa_gc_unpin(out);
                    panic_c("out of memory");
                }
                memcpy(kw, p, kn * sizeof(wchar_t));
                kw[kn] = L'\0';
                char* ku = pa_win_utf8_from_wide(kw);
                char* vu = pa_win_utf8_from_wide(eq + 1);
                free(kw);
                if (ku && vu) {
                    PyAdamasStr* k = str_new(ku, (int64_t)strlen(ku));
                    pa_gc_pin(k);
                    PyAdamasStr* v = str_new(vu, (int64_t)strlen(vu));
                    pa_gc_pin(v);
                    /* str_new 的产生者引用随 pa_dict_set 移交字典，不额外 inc。 */
                    pa_dict_set(out, (int64_t)k, (int64_t)v);
                    pa_gc_unpin(v);
                    pa_gc_unpin(k);
                }
                if (ku) free(ku);
                if (vu) free(vu);
            }
            p += plen + 1;
        }
        FreeEnvironmentStringsW(block);
    }
#else
    extern char** environ;
    char** envp = environ;
    for (char** e = envp; e && *e; ++e) {
        const char* eq = strchr(*e, '=');
        if (!eq || eq == *e) continue;
        PyAdamasStr* k = str_new(*e, (int64_t)(eq - *e));
        pa_gc_pin(k);
        PyAdamasStr* v = str_new(eq + 1, (int64_t)strlen(eq + 1));
        pa_gc_pin(v);
        pa_dict_set(out, (int64_t)k, (int64_t)v);
        pa_gc_unpin(v);
        pa_gc_unpin(k);
    }
#endif
    pa_gc_unpin(out);
    return out;
}

/* ── os.walk：立即求值（非生成器）的 [(root, dirs, files), ...] ──────
   顺序 = 目录 readdir 顺序（不排序，与 CPython 一致）；followlinks=False，
   符号链接目录按 lstat 判定为目录时也不进入（与 CPython 默认语义一致：
   os.walk 用 scandir 的 is_dir(follow_symlinks=False) 过滤，不跟随链接）。 */
/* 迭代式 os.walk（0.518 修 heap-use-after-free）：原实现是 C 递归，每层把
   dirs/files/tup 只放在 C 局部变量里；递归期间不断 str_new 分配字符串，
   一旦触发主收集，这些对象在根集合的四处都看不见，整棵子图被当垃圾清扫。
   现在改成显式栈（堆上的 list），并把 `out` 与栈都用 pa_gc_pin 挂成 GC 根
   —— 按 rt_internal.h 的「容器 + 逐个填充」约定，GC 从根标记整棵子图。
   顺序与递归版一致：每层先产出 (root, dirs, files)，再按 readdir 顺序下钻。 */
PyAdamasList* pa_os_walk(PyAdamasStr* top) {
    PyAdamasList* out = pa_list_new(0, 1);
    PyAdamasList* stack = pa_list_new(4, 1);
    pa_gc_pin(out);
    pa_gc_pin(stack);
    pa_list_append(stack, (int64_t)str_new(top->data, top->len), 1);
    while (stack->len > 0) {
        int64_t last = stack->len - 1;
        PyAdamasStr* dir = (PyAdamasStr*)stack->data[last];
        pa_rc_inc(dir);              /* 弹出前自持一份，栈释放它自己的 */
        pa_list_del_index(stack, last);
        DIR* dp = opendir(dir->data);
        if (!dp) {
            pa_rc_dec(dir);
            os_raise("walk", errno);
            pa_gc_unpin(stack);
            pa_gc_unpin(out);
            return out;
        }
        PyAdamasList* dirs = pa_list_new(0, 1);
        PyAdamasList* files = pa_list_new(0, 1);
        pa_gc_pin(dirs);
        pa_gc_pin(files);
        struct dirent* de;
        while ((de = readdir(dp)) != NULL) {
            if (strcmp(de->d_name, ".") == 0 || strcmp(de->d_name, "..") == 0) continue;
            char path[4096];
            int64_t dlen = dir->len;
            const char* sep = (dlen > 0 && os_is_sep(dir->data[dlen - 1])) ? "" : "/";
            snprintf(path, sizeof path, "%s%s%s", dir->data, sep, de->d_name);
            int isdir = 0;
#if defined(_WIN32)
            struct _stat64 st;
            if (win_stat_utf8(path, &st) == 0) {
                isdir = S_ISDIR(st.st_mode) ? 1 : 0;
                if (isdir) {
                    wchar_t* wp = pa_win_path(path);
                    if (wp) {
                        DWORD attr = GetFileAttributesW(wp);
                        free(wp);
                        if (attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_REPARSE_POINT))
                            isdir = 0;
                    }
                }
            }
#else
            struct stat st;
            if (lstat(path, &st) == 0) isdir = S_ISDIR(st.st_mode) ? 1 : 0;
#endif
            PyAdamasStr* nm = str_new(de->d_name, (int64_t)strlen(de->d_name));
            if (isdir) pa_list_append(dirs, (int64_t)nm, 1);
            else pa_list_append(files, (int64_t)nm, 1);
        }
        closedir(dp);
        PyAdamasList* tup = pa_list_new(0, 1);
        pa_gc_pin(tup);
        pa_list_append(tup, (int64_t)str_new(dir->data, dir->len), 1);
        pa_list_append(tup, (int64_t)dirs, 1);
        pa_list_append(tup, (int64_t)files, 1);
        pa_list_append(out, (int64_t)tup, 1);
        pa_gc_unpin(tup);
        /* 子目录路径逆序压栈：LIFO 弹出顺序才与 dirs（readdir 顺序）一致；
           字符串一创建就进（被 pin 的）栈，GC 看得见。 */
        for (int64_t i = dirs->len - 1; i >= 0; --i) {
            PyAdamasStr* nm = (PyAdamasStr*)dirs->data[i];
            char path[4096];
            int64_t dlen = dir->len;
            const char* sep = (dlen > 0 && os_is_sep(dir->data[dlen - 1])) ? "" : "/";
            snprintf(path, sizeof path, "%s%s%s", dir->data, sep, nm->data);
            pa_list_append(stack, (int64_t)str_new(path, (int64_t)strlen(path)), 1);
        }
        pa_gc_unpin(files);
        pa_gc_unpin(dirs);
        pa_rc_dec(dir);
    }
    pa_gc_unpin(stack);
    pa_gc_unpin(out);
    return out;
}


/* ── 文件描述符面（0.518 B 部分）：open/read/write/lseek/dup/fdopen ──────
   O_* 常量由 pysig 声明，值必须与宿主 C 宏一致 —— 下面的静态断言在编译期
   校验（换平台时数值不符会直接编译失败，不会静默错）。 */
#if !defined(_WIN32)
_Static_assert(O_RDONLY == 0, "O_RDONLY");
_Static_assert(O_WRONLY == 1, "O_WRONLY");
_Static_assert(O_RDWR == 2, "O_RDWR");
_Static_assert(O_CREAT == 64, "O_CREAT");
_Static_assert(O_EXCL == 128, "O_EXCL");
_Static_assert(O_TRUNC == 512, "O_TRUNC");
_Static_assert(O_APPEND == 1024, "O_APPEND");
_Static_assert(O_NONBLOCK == 2048, "O_NONBLOCK");
#else
/* os.pysig 是跨目标共享的，只有访问模式能原样传给 CRT。 */
_Static_assert(O_RDONLY == 0 && O_WRONLY == 1 && O_RDWR == 2, "O_* 基础值");
#endif

/* CPython 的 OSError 文本：`[Errno N] strerror: 'path'`（os_raise 的
   `what: strerror` 是既有风格，这里只给新的 fd 面用 CPython 口径）。 */
static void os_raise_path(const char* path, int e) {
    char buf[512];
    snprintf(buf, sizeof buf, "[Errno %d] %s: '%s'", e, strerror(e), path);
    pa_raise_c("OSError", buf);
}

int64_t pa_os_open(PyAdamasStr* path, int64_t flags, int64_t mode) {
#if defined(_WIN32)
    /* 未映射的位（含 O_NONBLOCK）不能静默解释为同值的 CRT 标志。 */
    if ((flags & ~(3 | 64 | 128 | 512 | 1024)) || (flags & 3) == 3)
        os_raise_path(path->data, EINVAL);
    int native = (int)(flags & 3) | _O_BINARY;
    if (flags & 64) native |= _O_CREAT;
    if (flags & 128) native |= _O_EXCL;
    if (flags & 512) native |= _O_TRUNC;
    if (flags & 1024) native |= _O_APPEND;
    wchar_t* w = pa_win_path(path->data);
    if (!w) os_raise_path(path->data, errno);
    int fd = _wopen(w, native, (int)mode & (_S_IREAD | _S_IWRITE));
    int err = errno;
    free(w);
    if (fd < 0) os_raise_path(path->data, err);
#else
    int fd = open(path->data, (int)flags, (mode_t)mode);
    if (fd < 0) os_raise_path(path->data, errno);
#endif
    return (int64_t)fd;
}

PyAdamasStr* pa_os_read(int64_t fd, int64_t n) {
    if (n < 0) n = 0;
    char* buf = (char*)malloc((size_t)n + 1);
    if (!buf) panic_c("out of memory");
    ssize_t got = read((int)fd, buf, (size_t)n);
    if (got < 0) {
        free(buf);
        os_raise("read", errno);
    }
    /* os.read 的静态类型是 bytes：pub 必须是字节数（str_new 会按 UTF-8
       数码点，非 ASCII 二进制内容下 len() 偏小）。 */
    PyAdamasStr* s = str_new_bytes(buf, (int64_t)got);
    free(buf);
    return s;
}

int64_t pa_os_write(int64_t fd, PyAdamasStr* data) {
    ssize_t w = write((int)fd, data->data, (size_t)data->len);
    if (w < 0) os_raise("write", errno);
    return (int64_t)w;
}

int64_t pa_os_lseek(int64_t fd, int64_t pos, int64_t whence) {
#if defined(_WIN32)
    int64_t r = _lseeki64((int)fd, pos, (int)whence);
#else
    off_t r = lseek((int)fd, (off_t)pos, (int)whence);
#endif
    if (r < 0) os_raise("lseek", errno);
    return (int64_t)r;
}

int64_t pa_os_dup(int64_t fd) {
    int nf = dup((int)fd);
    if (nf < 0) os_raise("dup", errno);
    return (int64_t)nf;
}

PyAdamasFile* pa_os_fdopen(int64_t fd, PyAdamasStr* mode) {
    /* closefd=1：文件对象关闭时一并关掉这个 fd（与 CPython 的 os.fdopen 一致）。 */
    return pa_file_open(str_new("", 0), fd, mode, -1, -1, 1);
}

/* ── os.stat / os.lstat（0.518 C 部分）─────────────────────────────
   返回 os.stat_result：运行期用**10 个整数的 list** 承载（顺序与 CPython 的
   stat_result tuple 一致：mode, ino, dev, nlink, uid, gid, size, atime, mtime,
   ctime），属性读由降级层按名字映射成 ListGet(obj, i) —— 不新增 RC kind，
   也不需要新的运行期对象模型。 */
static PyAdamasList* stat_fill(const char* path, int follow) {
#if defined(_WIN32)
    (void)follow;
    struct _stat64 st;
    if (win_stat_utf8(path, &st) != 0) os_raise_path(path, errno);
    int64_t atime_ns = (int64_t)st.st_atime * 1000000000LL;
    int64_t mtime_ns = (int64_t)st.st_mtime * 1000000000LL;
    int64_t ctime_ns = (int64_t)st.st_ctime * 1000000000LL;
#else
    struct stat st;
    int rc = follow ? stat(path, &st) : lstat(path, &st);
    if (rc != 0) os_raise_path(path, errno);
    int64_t atime_ns = (int64_t)st.st_atim.tv_sec * 1000000000LL + (int64_t)st.st_atim.tv_nsec;
    int64_t mtime_ns = (int64_t)st.st_mtim.tv_sec * 1000000000LL + (int64_t)st.st_mtim.tv_nsec;
    int64_t ctime_ns = (int64_t)st.st_ctim.tv_sec * 1000000000LL + (int64_t)st.st_ctim.tv_nsec;
#endif
    /* 前 10 项保持 CPython stat_result 十个整数项顺序；尾部追加纳秒字段。 */
    PyAdamasList* l = pa_list_new(13, 0);
    pa_list_append(l, (int64_t)st.st_mode, 0);
    pa_list_append(l, (int64_t)st.st_ino, 0);
    pa_list_append(l, (int64_t)st.st_dev, 0);
    pa_list_append(l, (int64_t)st.st_nlink, 0);
    pa_list_append(l, (int64_t)st.st_uid, 0);
    pa_list_append(l, (int64_t)st.st_gid, 0);
    pa_list_append(l, (int64_t)st.st_size, 0);
    pa_list_append(l, (int64_t)st.st_atime, 0);
    pa_list_append(l, (int64_t)st.st_mtime, 0);
    pa_list_append(l, (int64_t)st.st_ctime, 0);
    pa_list_append(l, atime_ns, 0);
    pa_list_append(l, mtime_ns, 0);
    pa_list_append(l, ctime_ns, 0);
    return l;
}

PyAdamasList* pa_os_stat(PyAdamasStr* path) { return stat_fill(path->data, 1); }
PyAdamasList* pa_os_lstat(PyAdamasStr* path) { return stat_fill(path->data, 0); }

/* os.uname()（0.520）：5 个字符串放进 list 承载（sysname/nodename/release/version/machine），
   属性读由降级层映射成 ListGet(obj, 常量下标)。 */

/* os.uname()（0.520）：属性按需取值（每次 uname(2)，开销可忽略）。
   不在运行期承载 list —— 那个 list 在「赋值给变量」的路径上会被 temp 栈与
   槽各释放一次（实测 refcount 报错），而 uname 的属性本来就该是只读快照。 */
PyAdamasStr* pa_os_uname_field(int64_t which) {
    struct utsname u;
    if (uname(&u) != 0) os_raise("uname", errno);
    const char* s = which == 0   ? u.sysname
                    : which == 1 ? u.nodename
                    : which == 2 ? u.release
                    : which == 3 ? u.version
                                 : u.machine;
    return str_new(s, (int64_t)strlen(s));
}

int64_t pa_os_uname(void) { return 0; }  /* 占位值：属性访问走 pa_os_uname_field */

PyAdamasList* pa_os_disk_usage(PyAdamasStr* path) {
    int64_t t, u, f;
#if defined(_WIN32)
    wchar_t* w = pa_win_path(path->data);
    if (!w) os_raise("disk_usage", errno);
    ULARGE_INTEGER avail, total, total_free;
    BOOL ok = GetDiskFreeSpaceExW(w, &avail, &total, &total_free);
    DWORD e = ok ? 0 : GetLastError();
    free(w);
    if (!ok) os_raise("disk_usage", win_map_last_error(e));
    t = (int64_t)total.QuadPart;
    f = (int64_t)avail.QuadPart;
    u = (int64_t)(total.QuadPart - total_free.QuadPart);
#else
    struct statvfs st;
    if (statvfs(path->data, &st) != 0) os_raise("disk_usage", errno);
    int64_t fr = (int64_t)(st.f_frsize ? st.f_frsize : st.f_bsize);
    t = (int64_t)st.f_blocks * fr;
    f = (int64_t)st.f_bavail * fr;
    u = (int64_t)(st.f_blocks - st.f_bfree) * fr;
#endif
    PyAdamasList* out = pa_list_new(3, 0);
    pa_list_append(out, t, 0);
    pa_list_append(out, u, 0);
    pa_list_append(out, f, 0);
    return out;
}
/* ── os.system：返回 C system() 的 wait status（CPython/Unix 口径）── */
int64_t pa_os_system(PyAdamasStr* cmd) {
#if defined(_WIN32)
    int wlen = MultiByteToWideChar(CP_UTF8, 0, cmd->data, -1, NULL, 0);
    if (wlen > 0) {
        wchar_t* wcmd = (wchar_t*)malloc((size_t)wlen * sizeof(wchar_t));
        if (wcmd) {
            MultiByteToWideChar(CP_UTF8, 0, cmd->data, -1, wcmd, wlen);
            int rc = _wsystem(wcmd);
            free(wcmd);
            return (int64_t)rc;
        }
    }
#endif
    return (int64_t)system(cmd->data);
}
