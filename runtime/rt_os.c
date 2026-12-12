// rt_os.c —— os 模块：目录与文件系统操作
#include "rt_internal.h"

#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/utsname.h>
#include <unistd.h>
#if defined(_WIN32)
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

void pa_os_mkdir(PyAdamasStr* path) {
    if (mkdir(path->data, 0777) != 0) os_raise("mkdir", errno);
}

void pa_os_rmdir(PyAdamasStr* path) {
    if (rmdir(path->data) != 0) os_raise("rmdir", errno);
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
    struct stat st;
    if (lstat(path->data, &st) != 0) return 0;
    return S_ISLNK(st.st_mode) ? 1 : 0;
}

void pa_os_close(int64_t fd) {
    if (close((int)fd) != 0) os_raise("close", errno);
}

void pa_os_rename(PyAdamasStr* from, PyAdamasStr* to) {
    if (rename(from->data, to->data) != 0) os_raise("rename", errno);
}

PyAdamasStr* pa_os_getcwd(void) {
    char buf[4096];
    if (!getcwd(buf, sizeof buf)) os_raise("getcwd", errno);
    return str_new(buf, (int64_t)strlen(buf));
}

int64_t pa_os_cpu_count(void) {
    long n = sysconf(_SC_NPROCESSORS_ONLN);
    return n > 0 ? (int64_t)n : 1;
}

/* os.path.join 的 posix 语义：后一段以 '/' 开头就整体替换，
   否则按需补一个分隔符；空段照样补分隔符（join("a", "") == "a/"）。 */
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
    struct stat st;
    return stat(path->data, &st) == 0 && S_ISDIR(st.st_mode) ? 1 : 0;
}

int64_t pa_os_path_isfile(PyAdamasStr* path) {
    struct stat st;
    return stat(path->data, &st) == 0 && S_ISREG(st.st_mode) ? 1 : 0;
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
    const char* v = getenv(name->data);
    // 0.952：没给 default 时返回 NULL（None）。堆类型的 None 就是 NULL 指针，
    // 与空串（非 NULL）可区分 —— 这是 None/0 分家在堆类型上的那一半。
    if (!v) return def ? str_new(def->data, def->len) : NULL;
    return str_new(v, (int64_t)strlen(v));
}

/* ── os.path 文本处理 ────────────────────────────────────────── */

static int64_t last_slash(const char* p, int64_t n) {
    for (int64_t i = n - 1; i >= 0; --i)
        if (p[i] == '/') return i;
    return -1;
}

PyAdamasStr* pa_os_path_basename(PyAdamasStr* s) {
    int64_t i = last_slash(s->data, s->len);
    return str_new(s->data + i + 1, s->len - i - 1);
}

/* posixpath：去掉 head 末尾的分隔符，但纯根目录原样保留。 */
static int64_t path_head_len(const char* path, int64_t end) {
    int64_t n = end;
    while (n && path[n - 1] == '/') --n;
    return n ? n : end;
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
    int64_t initial_slashes = 0;
    if (n > 0 && p[0] == '/') {
        initial_slashes = 1;
        if (n > 1 && p[1] == '/' && (n < 3 || p[2] != '/')) initial_slashes = 2;
    }
    int64_t cap = 16, cnt = 0;
    PathComp* comps = (PathComp*)malloc(sizeof(PathComp) * (size_t)cap);
    if (!comps) panic_c("out of memory");
    int64_t i = 0;
    while (i < n) {
        while (i < n && p[i] == '/') ++i;
        int64_t start = i;
        while (i < n && p[i] != '/') ++i;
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
    int64_t total = initial_slashes;
    for (int64_t k = 0; k < cnt; ++k) total += comps[k].n + (k ? 1 : 0);
    if (total == 0) {
        free(comps);
        if (initial_slashes) return str_new("/", initial_slashes);
        return str_new(".", 1);
    }
    PyAdamasStr* out = str_alloc_raw(total);
    char* q = (char*)out->data;
    int64_t pos = 0;
    for (int64_t k = 0; k < initial_slashes; ++k) q[pos++] = '/';
    for (int64_t k = 0; k < cnt; ++k) {
        if (k) q[pos++] = '/';
        memcpy(q + pos, comps[k].p, (size_t)comps[k].n);
        pos += comps[k].n;
    }
    free(comps);
    return str_seal(out);
}

PyAdamasStr* pa_os_path_abspath(PyAdamasStr* s) {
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
}

/* os.path.relpath(path, start=".")：CPython 的 posixpath 语义（两边先 abspath
   归一化，再按组件找公共前缀）。纯字符串算法，不碰文件系统；path 为空时与
   CPython 一样抛 ValueError。start 缺省由降级层填 "."。 */
PyAdamasStr* pa_os_path_relpath(PyAdamasStr* path, PyAdamasStr* start) {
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

    /* 数组件。两边都是绝对路径（abspath 的结果），开头的 '/' 之后才是组件。 */
    int64_t sn = 0, pn = 0, k = 0;
    while (k < sabs->len) {
        while (k < sabs->len && sabs->data[k] == '/') ++k;
        if (k >= sabs->len) break;
        ++sn;
        while (k < sabs->len && sabs->data[k] != '/') ++k;
    }
    k = 0;
    while (k < pabs->len) {
        while (k < pabs->len && pabs->data[k] == '/') ++k;
        if (k >= pabs->len) break;
        ++pn;
        while (k < pabs->len && pabs->data[k] != '/') ++k;
    }
    int64_t* sst = (int64_t*)malloc(sizeof(int64_t) * (size_t)(sn > 0 ? sn : 1));
    int64_t* sln = (int64_t*)malloc(sizeof(int64_t) * (size_t)(sn > 0 ? sn : 1));
    int64_t* pst = (int64_t*)malloc(sizeof(int64_t) * (size_t)(pn > 0 ? pn : 1));
    int64_t* pln = (int64_t*)malloc(sizeof(int64_t) * (size_t)(pn > 0 ? pn : 1));
    if (!sst || !sln || !pst || !pln) panic_c("out of memory");
    k = 0;
    for (int64_t c = 0; c < sn; ++c) {
        while (k < sabs->len && sabs->data[k] == '/') ++k;
        int64_t st = k;
        while (k < sabs->len && sabs->data[k] != '/') ++k;
        sst[c] = st;
        sln[c] = k - st;
    }
    k = 0;
    for (int64_t c = 0; c < pn; ++c) {
        while (k < pabs->len && pabs->data[k] == '/') ++k;
        int64_t st = k;
        while (k < pabs->len && pabs->data[k] != '/') ++k;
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
    while (i < s->len && s->data[i] != '/') ++i;
    if (i != 1) return str_new(s->data, s->len);  // ~user 暂不支持
    const char* home = getenv("HOME");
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

/* os.urandom(n)：读 /dev/urandom。返回 bytes（pub == len，与 str 同形）。 */
PyAdamasStr* pa_os_urandom(int64_t n) {
    if (n < 0) pa_raise_c("ValueError", "negative argument not allowed");
    PyAdamasStr* s = str_alloc_raw(n);
    char* p = (char*)s->data;
    if (n > 0) {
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
    if (chdir(path->data) != 0) os_raise("chdir", errno);
}

void pa_os_chmod(PyAdamasStr* path, int64_t mode) {
    if (chmod(path->data, (mode_t)mode) != 0) os_raise("chmod", errno);
}

int64_t pa_os_access(PyAdamasStr* path, int64_t mode) {
#if defined(_WIN32)
    wchar_t* w = pa_win_path(path->data);
    if (!w) return 0;
    int rc = _waccess(w, (int)mode);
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
    for (int64_t i = 1; i <= n; ++i) {
        if (i < n && buf[i] != '/') continue;
        char save = buf[i];
        buf[i] = '\0';
        if (mkdir(buf, 0777) != 0) {
            int e = errno;
            if (e != EEXIST || (i == n && !exist_ok)) {
                buf[i] = save;
                free(buf);
                os_raise("makedirs", e);
            }
        }
        buf[i] = save;
    }
    free(buf);
}

PyAdamasStr* pa_os_path_realpath(PyAdamasStr* s) {
    char* r = realpath(s->data, NULL);
    if (!r) return str_new(s->data, s->len);
    PyAdamasStr* out = str_new(r, (int64_t)strlen(r));
    free(r);
    return out;
}

int64_t pa_os_path_getsize(PyAdamasStr* s) {
#if defined(_WIN32)
    struct _stat64 st;
    wchar_t* w = pa_win_path(s->data);
    if (!w) os_raise("getsize", errno);
    int rc = _wstat64(w, &st);
    int err = errno;
    free(w);
    if (rc) os_raise("getsize", err);
#else
    struct stat st;
    if (stat(s->data, &st) != 0) os_raise("getsize", errno);
#endif
    return (int64_t)st.st_size;
}

double pa_os_path_getmtime(PyAdamasStr* s) {
    struct stat st;
    if (stat(s->data, &st) != 0) os_raise("getmtime", errno);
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
    struct stat sa, sb;
    if (stat(a->data, &sa) != 0 || stat(b->data, &sb) != 0) return 0;
    return sa.st_dev == sb.st_dev && sa.st_ino == sb.st_ino;
}


/* ── os.environ：只读快照 dict[str,str] ─────────────────────────────
   每次访问重新从进程环境构造一份（环境很小，代价可接受）。写
   os.environ["K"] = "v" 在降级阶段显式报「只读快照」错误，不会静默不生效。 */
PyAdamasDict* pa_os_environ(void) {
    extern char** environ;
    PyAdamasDict* out = pa_dict_new(1, 1, 1, -1, -1);
    for (char** e = environ; e && *e; ++e) {
        const char* eq = strchr(*e, '=');
        if (!eq) continue;
        PyAdamasStr* k = str_new(*e, (int64_t)(eq - *e));
        PyAdamasStr* v = str_new(eq + 1, (int64_t)strlen(eq + 1));
        pa_dict_set(out, (int64_t)k, (int64_t)v);
    }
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
            snprintf(path, sizeof path, "%s/%s", dir->data, de->d_name);
            struct stat st;
            int isdir = 0;
            if (lstat(path, &st) == 0) isdir = S_ISDIR(st.st_mode) ? 1 : 0;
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
        /* 子目录路径压栈：字符串一创建就进（被 pin 的）栈，GC 看得见。 */
        for (int64_t i = 0; i < dirs->len; ++i) {
            PyAdamasStr* nm = (PyAdamasStr*)dirs->data[i];
            char path[4096];
            snprintf(path, sizeof path, "%s/%s", dir->data, nm->data);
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
    struct stat st;
    int rc = follow ? stat(path, &st) : lstat(path, &st);
    if (rc != 0) os_raise_path(path, errno);
    PyAdamasList* l = pa_list_new(10, 0);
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
/* ── os.system：返回 C system() 的 wait status（CPython/Unix 口径）── */
int64_t pa_os_system(PyAdamasStr* cmd) {
    return (int64_t)system(cmd->data);
}
