/* Process, environment and system wrappers closing runtime/rt_os_system.c
   (18/18 exports). CPU-count, urandom and env-name validation decisions run as kernels. */
#include "rt_os_private.h"

extern int64_t kernel_rt_os_urandom_ok(int64_t n);
extern int64_t kernel_rt_os_cpu_clamp(int64_t n);
extern int64_t kernel_rt_os_env_name_ok(int64_t n, int64_t has_eq, int64_t c_len);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

#include <fcntl.h>
#include <stdlib.h>
#include <wchar.h>
#include <sys/stat.h>
#if defined(_WIN32)
#include <io.h>
#endif
#include <sys/types.h>
#include <sys/utsname.h>
#include <unistd.h>

int64_t pa_os_cpu_count(void) {
    long n = sysconf(_SC_NPROCESSORS_ONLN);
    return kernel_rt_os_cpu_clamp((int64_t)n);
}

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

/* os.urandom(n): /dev/urandom on POSIX, RtlGenRandom on Windows. */
PyAdamasStr* pa_os_urandom(int64_t n) {
    if (!kernel_rt_os_urandom_ok(n)) pa_raise_c("ValueError", "negative argument not allowed");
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

PyAdamasStr* pa_os_strerror(int64_t code) {
    const char* m = strerror((int)code);
    if (!m) m = "Unknown error";
    return str_new(m, (int64_t)strlen(m));
}

/* os.uname() carries 5 strings accessed via ListGet lowering. */

/* Read uname fields on demand via uname(2) to avoid list ownership conflicts across assignments. */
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

int64_t pa_os_uname(void) { return 0; }  /* placeholder; attribute reads use pa_os_uname_field */

/* Return C system() wait status (CPython/Unix semantics). */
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
    // Return NULL (None) when default is omitted so None is distinct from "".
    if (!v) return def ? str_new(def->data, def->len) : NULL;
    return str_new(v, (int64_t)strlen(v));
#endif
}

void pa_os_environ_set(PyAdamasStr* k, PyAdamasStr* v) {
    if (!k || !v || k->len <= 0)
        pa_raise_c("ValueError", "empty environment variable name");
    int has_eq = memchr(k->data, '=', (size_t)k->len) != NULL ? 1 : 0;
    int64_t kc = (int64_t)strlen(k->data);
    if (!kernel_rt_os_env_name_ok(k->len, has_eq, kc) ||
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
    int64_t klen = k ? k->len : 0;
    int has_eq = 0;
    int64_t kc = 0;
    if (k && klen > 0) {
        has_eq = memchr(k->data, '=', (size_t)klen) != NULL ? 1 : 0;
        kc = (int64_t)strlen(k->data);
    }
    if (!kernel_rt_os_env_name_ok(klen, has_eq, kc))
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

/* Read current environ[k] for augmented assign; raises KeyError if missing, returns owned str. */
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

/* os.environ.pop(key[, default]): dec default on hit, transfer default to caller on miss. */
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

/* Update process environment in dict insertion order. */
void pa_os_environ_update_dict(PyAdamasDict* d) {
    if (!d) return;
    int64_t n = d->len;
    for (int64_t i = 0; i < n; ++i) {
        PyAdamasStr* k = (PyAdamasStr*)(uintptr_t)pa_dict_key_at(d, i);
        PyAdamasStr* v = (PyAdamasStr*)(uintptr_t)pa_dict_val_at(d, i);
        pa_os_environ_set(k, v);
    }
}

/* Build dict[str, str] snapshot from process environment (GetEnvironmentStringsW -> UTF-8 on Win64).
   Mutations are lowered directly to pa_os_environ_set/unset. */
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
                    /* Producer ref from str_new transfers directly to pa_dict_set. */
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

MARK(pa_os_cpu_count);
MARK(pa_os_environ);
MARK(pa_os_environ_get_req);
MARK(pa_os_environ_pop);
MARK(pa_os_environ_set);
MARK(pa_os_environ_unset);
MARK(pa_os_environ_update_dict);
MARK(pa_os_getenv);
MARK(pa_os_geteuid);
MARK(pa_os_getpid);
MARK(pa_os_getppid);
MARK(pa_os_getuid);
MARK(pa_os_strerror);
MARK(pa_os_system);
MARK(pa_os_umask);
MARK(pa_os_uname);
MARK(pa_os_uname_field);
MARK(pa_os_urandom);
