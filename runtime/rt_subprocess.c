#include "rt_internal.h"

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#if !defined(_WIN32)
#include <sys/wait.h>
#endif
#include <unistd.h>

/* Packed flags (0=capture_output, 1=text, 2=check, 3=shell) and 3 signed 21-bit stdio modes
   (0=inherit, -1=PIPE, -2=STDOUT for stderr, -3=DEVNULL, >0=parent fd) to fit ABI registers. */
static int64_t sp_mode(int64_t modes, int shift) {
    return (int64_t)(((uint64_t)modes << (43 - shift))) >> 43;
}

/* In-place CRLF -> LF normalization for text=True (buf_append keeps trailing NUL). */
static void sp_fold_crlf(char* buf, size_t* len) {
    if (!buf || !len || *len == 0) return;
    size_t r = 0, w = 0;
    while (r < *len) {
        if (buf[r] == '\r' && r + 1 < *len && buf[r + 1] == '\n') {
            buf[w++] = '\n';
            r += 2;
        } else {
            buf[w++] = buf[r++];
        }
    }
    *len = w;
    buf[w] = '\0';
}

/* Validate env entry as non-empty NUL-free str key (no "=") and NUL-free str value;
   probe own==2 words before inspecting header kind. Returns NULL on error. */
static int sp_env_item(PyAdamasDict* env, int64_t i, PyAdamasStr** kp, PyAdamasStr** vp) {
    int64_t kw = pa_dict_key_at(env, i);
    int64_t vw = pa_dict_val_at(env, i);
    PyAdamasStr* k = NULL;
    PyAdamasStr* v = NULL;
    if (!pa_nanbox_is_imm(kw) && pa_unknown_is_heap(kw)) {
        if (pa_nanbox_is_ptr(kw)) kw = pa_nanbox_untag_ptr(kw);
        PyAdamasRc* hk = (PyAdamasRc*)(uintptr_t)kw - 1;
        if (rc_index_has(hk) && hk->kind == PYADAMAS_RC_STR) k = (PyAdamasStr*)(uintptr_t)kw;
    }
    if (!pa_nanbox_is_imm(vw) && pa_unknown_is_heap(vw)) {
        if (pa_nanbox_is_ptr(vw)) vw = pa_nanbox_untag_ptr(vw);
        PyAdamasRc* hv = (PyAdamasRc*)(uintptr_t)vw - 1;
        if (rc_index_has(hv) && hv->kind == PYADAMAS_RC_STR) v = (PyAdamasStr*)(uintptr_t)vw;
    }
    *kp = k;
    *vp = v;
    if (!k || !v || k->len <= 0 || (int64_t)strlen(k->data) != k->len ||
        memchr(k->data, '=', (size_t)k->len) != NULL ||
        (int64_t)strlen(v->data) != v->len)
        return 0;
    return 1;
}

#if defined(_WIN32)
#include "win_shim/utf8.h"

/* Win64 backend: CreateProcess + anonymous pipes wrapped in CRT fds via _open_osfhandle. */

#define PYADAMAS_POPEN_MAGIC 0x504f50454e000001LL /* "POPEN" */

/* Stdio modes: 0=inherit, -1=PIPE, -2=STDOUT (stderr only), -3=DEVNULL. */
#define PYADAMAS_SP_PIPE (-1)
#define PYADAMAS_SP_STDOUT (-2)
#define PYADAMAS_SP_DEVNULL (-3)

struct PyAdamasProc {
    int64_t returncode;
    PyAdamasStr* out; /* owned */
    PyAdamasStr* err; /* owned */
};

struct PyAdamasPopen {
    int64_t magic;
    int64_t pid;
    int64_t status;
    int64_t has_rc;
    int64_t rc;
    int64_t in_fd, out_fd, err_fd; /* set to -1 after ownership moves to file object */
    PyAdamasFile* in_obj;
    PyAdamasFile* out_obj;
    PyAdamasFile* err_obj;
    int64_t hproc; /* process HANDLE; 0 after wait/reap */
};

void proc_destroy(void* p) {
    PyAdamasProc* q = (PyAdamasProc*)p;
    if (q->out) pa_rc_dec(q->out);
    if (q->err) pa_rc_dec(q->err);
}

static double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec / 1e9;
}

static void buf_append(char** buf, size_t* len, size_t* cap, const char* p, size_t n) {
    if (*len + n + 1 > *cap) {
        size_t ncap = *cap ? *cap : 256;
        while (*len + n + 1 > ncap) ncap *= 2;
        char* nb = (char*)realloc(*buf, ncap);
        if (!nb) panic_c("out of memory");
        *buf = nb;
        *cap = ncap;
    }
    memcpy(*buf + *len, p, n);
    *len += n;
    (*buf)[*len] = '\0';
}

static int win_valid(HANDLE h) { return h != NULL && h != INVALID_HANDLE_VALUE; }

static void win_close(HANDLE* h) {
    if (win_valid(*h)) CloseHandle(*h);
    *h = NULL;
}

/* Command-line quoting matching CPython subprocess.list2cmdline. */

typedef struct {
    char* p;
    size_t len;
    size_t cap;
} WinCmdLine;

static void wcl_reserve(WinCmdLine* c, size_t extra) {
    if (c->len + extra + 1 > c->cap) {
        size_t ncap = c->cap ? c->cap : 256;
        while (c->len + extra + 1 > ncap) ncap *= 2;
        char* np = (char*)realloc(c->p, ncap);
        if (!np) panic_c("out of memory");
        c->p = np;
        c->cap = ncap;
    }
}

static void wcl_putn(WinCmdLine* c, const char* s, size_t n) {
    wcl_reserve(c, n);
    memcpy(c->p + c->len, s, n);
    c->len += n;
}

static void wcl_puts(WinCmdLine* c, const char* s) { wcl_putn(c, s, strlen(s)); }

static void wcl_putc(WinCmdLine* c, char ch) {
    wcl_reserve(c, 1);
    c->p[c->len++] = ch;
}

/* Quote on space/tab; double backslashes before quotes or trailing inside quotes. */
static void wcl_arg(WinCmdLine* c, const char* a) {
    int quote = (a[0] == '\0');
    const char* p;
    for (p = a; *p; ++p) {
        if (*p == ' ' || *p == '\t') {
            quote = 1;
            break;
        }
    }
    if (quote) wcl_putc(c, '"');
    size_t bs = 0;
    for (p = a; *p; ++p) {
        if (*p == '\\') {
            ++bs;
            continue;
        }
        if (*p == '"') {
            for (size_t i = 0; i < bs * 2 + 1; ++i) wcl_putc(c, '\\');
            wcl_putc(c, '"');
            bs = 0;
            continue;
        }
        for (size_t i = 0; i < bs; ++i) wcl_putc(c, '\\');
        wcl_putc(c, *p);
        bs = 0;
    }
    if (quote) {
        for (size_t i = 0; i < bs * 2; ++i) wcl_putc(c, '\\');
        wcl_putc(c, '"');
    } else {
        for (size_t i = 0; i < bs; ++i) wcl_putc(c, '\\');
    }
}

static char* win_command_line(PyAdamasList* argv, int64_t n, int64_t shell) {
    WinCmdLine c = {NULL, 0, 0};
    if (shell) {
        /* shell=True invokes COMSPEC /c; single-string cmd is passed verbatim, lists are quoted. */
        const char* comspec = getenv("COMSPEC");
        if (!comspec || !*comspec) comspec = "cmd.exe";
        wcl_puts(&c, comspec);
        wcl_puts(&c, " /c \"");
        if (n == 1) {
            wcl_puts(&c, ((PyAdamasStr*)argv->data[0])->data);
        } else {
            for (int64_t i = 0; i < n; ++i) {
                if (i) wcl_putc(&c, ' ');
                wcl_arg(&c, ((PyAdamasStr*)argv->data[i])->data);
            }
        }
        wcl_putc(&c, '"');
    } else {
        for (int64_t i = 0; i < n; ++i) {
            if (i) wcl_putc(&c, ' ');
            wcl_arg(&c, ((PyAdamasStr*)argv->data[i])->data);
        }
    }
    wcl_reserve(&c, 0);
    c.p[c.len] = '\0';
    return c.p;
}


static int win_pipe(HANDLE* rd, HANDLE* wr) {
    SECURITY_ATTRIBUTES sa;
    sa.nLength = (DWORD)sizeof sa;
    sa.lpSecurityDescriptor = NULL;
    sa.bInheritHandle = TRUE;
    *rd = NULL;
    *wr = NULL;
    if (!CreatePipe(rd, wr, &sa, 0)) return -1;
    return 0;
}

static HANDLE win_nul_handle(void) {
    SECURITY_ATTRIBUTES sa;
    sa.nLength = (DWORD)sizeof sa;
    sa.lpSecurityDescriptor = NULL;
    sa.bInheritHandle = TRUE;
    HANDLE h = CreateFileW(L"NUL", GENERIC_READ | GENERIC_WRITE,
                           FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, OPEN_EXISTING, 0, NULL);
    return win_valid(h) ? h : NULL;
}

/* Duplicate parent std handle as inheritable without mutating parent handle flags. */
static HANDLE win_inherit_dup(HANDLE h, int* owned) {
    HANDLE d = NULL;
    *owned = 0;
    if (!win_valid(h)) return NULL;
    if (DuplicateHandle(GetCurrentProcess(), h, GetCurrentProcess(), &d, 0, TRUE,
                        DUPLICATE_SAME_ACCESS)) {
        *owned = 1;
        return d;
    }
    return h;
}

/* Double-NUL-terminated UTF-16 "KEY=VALUE\0...\0\0" env block (NULL inherits; caller frees). */
static wchar_t* sp_env_block_win(PyAdamasDict* env) {
    if (!env) return NULL;
    pa_gc_pin(env);
    int64_t n = env->len;
    size_t cap = 64, used = 0;
    wchar_t* block = (wchar_t*)malloc(cap * sizeof(wchar_t));
    if (!block) {
        pa_gc_unpin(env);
        panic_c("out of memory");
    }
    for (int64_t i = 0; i < n; ++i) {
        PyAdamasStr* k = NULL;
        PyAdamasStr* v = NULL;
        if (!sp_env_item(env, i, &k, &v)) {
            free(block);
            pa_gc_unpin(env);
            pa_raise_c("ValueError", "illegal environment variable name or value (need dict[str, str])");
        }
        wchar_t* wk = pa_win_path(k->data);
        wchar_t* wv = pa_win_path(v->data);
        if (!wk || !wv) {
            free(wk);
            free(wv);
            free(block);
            pa_gc_unpin(env);
            pa_raise_c("ValueError", "invalid UTF-8 in environment variable");
        }
        size_t kl = wcslen(wk), vl = wcslen(wv);
        size_t need = used + kl + 1 + vl + 1 + 1; /* includes entry NUL + final double NUL */
        if (need > cap) {
            size_t ncap = cap * 2;
            while (ncap < need) ncap *= 2;
            wchar_t* nb = (wchar_t*)realloc(block, ncap * sizeof(wchar_t));
            if (!nb) {
                free(wk);
                free(wv);
                free(block);
                pa_gc_unpin(env);
                panic_c("out of memory");
            }
            block = nb;
            cap = ncap;
        }
        memcpy(block + used, wk, kl * sizeof(wchar_t));
        used += kl;
        block[used++] = L'=';
        memcpy(block + used, wv, vl * sizeof(wchar_t));
        used += vl;
        block[used++] = L'\0';
        free(wk);
        free(wv);
    }
    /* Append terminating NUL for double-NUL ending (two NULs when empty). */
    block[used] = L'\0';
    if (used == 0) block[1] = L'\0';
    pa_gc_unpin(env);
    return block;
}

static int win_spawn(const char* cmdline, const char* cwd, HANDLE hin, HANDLE hout, HANDLE herr,
                     int use_std, PROCESS_INFORMATION* pi, DWORD* werr, wchar_t* env_block) {
    wchar_t* wcmd = pa_win_path(cmdline);
    wchar_t* wcwd = (cwd && cwd[0]) ? pa_win_path(cwd) : NULL;
    if (!wcmd || (cwd && cwd[0] && !wcwd)) {
        free(wcmd);
        free(wcwd);
        *werr = GetLastError();
        if (*werr == 0) *werr = ERROR_NO_UNICODE_TRANSLATION;
        return -1;
    }
    STARTUPINFOW si;
    memset(&si, 0, sizeof si);
    si.cb = (DWORD)sizeof si;
    if (use_std) {
        si.dwFlags = STARTF_USESTDHANDLES;
        si.hStdInput = hin;
        si.hStdOutput = hout;
        si.hStdError = herr;
    }
    memset(pi, 0, sizeof *pi);
    DWORD cflags = env_block ? CREATE_UNICODE_ENVIRONMENT : 0;
    BOOL ok = CreateProcessW(NULL, wcmd, NULL, NULL, TRUE, cflags, env_block, wcwd, &si, pi);
    if (!ok) *werr = GetLastError();
    free(wcmd);
    free(wcwd);
    return ok ? 0 : -1;
}

/* Wrap pipe HANDLE in CRT fd (transfers ownership to fd/FILE). */
static int64_t win_take_fd(HANDLE h, int write_end) {
    int flags = (write_end ? _O_WRONLY : _O_RDONLY) | _O_BINARY;
    int fd = _open_osfhandle((intptr_t)h, flags);
    if (fd < 0) {
        CloseHandle(h);
        return -1;
    }
    return (int64_t)fd;
}

/* Read until no data remains; *ph becomes NULL at EOF. */
static void win_pipe_pump(HANDLE* ph, char** buf, size_t* len, size_t* cap) {
    HANDLE h = *ph;
    if (!win_valid(h)) {
        *ph = NULL;
        return;
    }
    /* Cap per-call read at 1 MiB so timeout loops can re-check deadlines. */
    size_t budget = (size_t)1 << 20;
    while (budget > 0) {
        DWORD avail = 0;
        if (!PeekNamedPipe(h, NULL, 0, NULL, &avail, NULL)) {
            /* writer closed: ReadFile returns 0/ERROR_BROKEN_PIPE */
            char tmp[8192];
            DWORD got = 0;
            if (ReadFile(h, tmp, (DWORD)sizeof tmp, &got, NULL) && got > 0)
                buf_append(buf, len, cap, tmp, (size_t)got);
            else
                win_close(ph);
            return;
        }
        if (avail == 0) return;
        DWORD want = avail > 8192u ? 8192u : avail;
        if ((size_t)want > budget) want = (DWORD)budget;
        char tmp[8192];
        DWORD got = 0;
        if (!ReadFile(h, tmp, want, &got, NULL) || got == 0) {
            win_close(ph);
            return;
        }
        buf_append(buf, len, cap, tmp, (size_t)got);
        budget -= (size_t)got;
    }
}

static int64_t win_exit_code(DWORD code) {
    /* Return unsigned DWORD exit code on Windows (CPython semantics). */
    return (int64_t)(uint32_t)code;
}


/* Duplicate inheritable HANDLE from a parent CRT fd. */
static HANDLE win_dup_fd(int64_t fd) {
    intptr_t raw = _get_osfhandle((int)fd);
    if (raw == -1) return NULL;
    HANDLE d = NULL;
    if (DuplicateHandle(GetCurrentProcess(), (HANDLE)raw, GetCurrentProcess(), &d, 0, TRUE,
                        DUPLICATE_SAME_ACCESS))
        return d;
    return NULL;
}

PyAdamasProc* pa_subprocess_run(PyAdamasList* argv, int64_t flags, double timeout,
                               PyAdamasStr* cwd, int64_t modes, PyAdamasStr* input,
                               PyAdamasDict* env) {
    const int64_t capture = flags & 1;
    const int64_t text = flags & 2;
    const int64_t check = flags & 4;
    const int64_t shell = flags & 8;
    /* Always returns str (not bytes); text!=0 additionally normalizes CRLF -> LF. */
    int64_t stdin_mode = sp_mode(modes, 0);
    int64_t stdout_mode = sp_mode(modes, 21);
    int64_t stderr_mode = sp_mode(modes, 42);
    int64_t n = argv ? argv->len : 0;
    if (n == 0) pa_raise_c("ValueError", "subprocess.run() needs a non-empty argument list");
    char* cmdline = win_command_line(argv, n, shell);

    /* capture_output implies PIPE unless explicit stdout=/stderr= overrides. */
    if (capture) {
        if (stdout_mode == 0) stdout_mode = PYADAMAS_SP_PIPE;
        if (stderr_mode == 0) stderr_mode = PYADAMAS_SP_PIPE;
    }
    if (stdout_mode == PYADAMAS_SP_STDOUT) {
        free(cmdline);
        pa_raise_c("ValueError", "subprocess.STDOUT can only be used for stderr");
    }
    if (input && stdin_mode != 0) {
        free(cmdline);
        pa_raise_c("ValueError", "stdin and input arguments may not both be used.");
    }
    if (input) stdin_mode = PYADAMAS_SP_PIPE;
    const int capture_out = stdout_mode == PYADAMAS_SP_PIPE;
    const int capture_err = stderr_mode == PYADAMAS_SP_PIPE;

    HANDLE op[2] = {NULL, NULL}, ep[2] = {NULL, NULL}, ip[2] = {NULL, NULL};
    if (capture_out) {
        if (win_pipe(&op[0], &op[1]) != 0) {
            free(cmdline);
            pa_raise_c("OSError", "subprocess: pipe failed");
        }
        /* Keep parent read end non-inheritable so child does not prevent EOF. */
        SetHandleInformation(op[0], HANDLE_FLAG_INHERIT, 0);
    }
    if (capture_err) {
        if (win_pipe(&ep[0], &ep[1]) != 0) {
            free(cmdline);
            win_close(&op[0]);
            win_close(&op[1]);
            pa_raise_c("OSError", "subprocess: pipe failed");
        }
        SetHandleInformation(ep[0], HANDLE_FLAG_INHERIT, 0);
    }
    if (stdin_mode == PYADAMAS_SP_PIPE) {
        /* Close stdin write end immediately if no input, or right after writing input. */
        if (win_pipe(&ip[0], &ip[1]) != 0) {
            free(cmdline);
            win_close(&op[0]);
            win_close(&op[1]);
            win_close(&ep[0]);
            win_close(&ep[1]);
            pa_raise_c("OSError", "subprocess: pipe failed");
        }
        SetHandleInformation(ip[1], HANDLE_FLAG_INHERIT, 0);
    }

    /* Explicitly pass duplicated inheritable handles for all three standard streams. */
    HANDLE nul = NULL;
    int in_owned = 0, out_owned = 0, err_owned = 0;
    HANDLE h_in, h_out, h_err;
    if (stdin_mode == PYADAMAS_SP_PIPE)
        h_in = ip[0];
    else if (stdin_mode == PYADAMAS_SP_DEVNULL) {
        nul = win_nul_handle();
        h_in = nul;
    } else if (stdin_mode > 0) {
        h_in = win_dup_fd(stdin_mode);
        in_owned = 1;
    } else
        h_in = win_inherit_dup(GetStdHandle(STD_INPUT_HANDLE), &in_owned);
    if (capture_out)
        h_out = op[1];
    else if (stdout_mode == PYADAMAS_SP_DEVNULL) {
        if (!nul) nul = win_nul_handle();
        h_out = nul;
    } else if (stdout_mode > 0) {
        h_out = win_dup_fd(stdout_mode);
        out_owned = 1;
    } else
        h_out = win_inherit_dup(GetStdHandle(STD_OUTPUT_HANDLE), &out_owned);
    if (stderr_mode == PYADAMAS_SP_STDOUT)
        h_err = h_out; /* merge into stdout */
    else if (capture_err)
        h_err = ep[1];
    else if (stderr_mode == PYADAMAS_SP_DEVNULL) {
        if (!nul) nul = win_nul_handle();
        h_err = nul;
    } else if (stderr_mode > 0) {
        h_err = win_dup_fd(stderr_mode);
        err_owned = 1;
    } else
        h_err = win_inherit_dup(GetStdHandle(STD_ERROR_HANDLE), &err_owned);

    PROCESS_INFORMATION pi;
    DWORD werr = 0;
    wchar_t* wenv = sp_env_block_win(env);
    int sp_ok = win_spawn(cmdline, cwd ? cwd->data : NULL, h_in, h_out, h_err, 1, &pi, &werr, wenv);
    free(wenv);
    if (sp_ok != 0) {
        if (in_owned) CloseHandle(h_in);
        if (out_owned) CloseHandle(h_out);
        if (err_owned) CloseHandle(h_err);
        if (ip[0]) win_close(&ip[0]);
        if (ip[1]) win_close(&ip[1]);
        win_close(&op[0]);
        win_close(&op[1]);
        win_close(&ep[0]);
        win_close(&ep[1]);
        if (nul) win_close(&nul);
        free(cmdline);
        char msg[160];
        snprintf(msg, sizeof msg, "subprocess: CreateProcess failed (error %lu)",
                 (unsigned long)werr);
        pa_raise_c("OSError", msg);
    }
    free(cmdline);
    if (in_owned) CloseHandle(h_in);
    if (out_owned) CloseHandle(h_out);
    if (err_owned) CloseHandle(h_err);
    if (capture_out) win_close(&op[1]);
    if (capture_err) win_close(&ep[1]);
    win_close(&ip[0]);
    /* Close stdin write end after sending input; ignore BrokenPipe if child exited early. */
    if (input && win_valid(ip[1])) {
        size_t off = 0, total = (size_t)input->len;
        const char* p = input->data;
        while (off < total) {
            size_t rem = total - off;
            DWORD chunk = rem > (size_t)(1u << 20) ? (DWORD)(1u << 20) : (DWORD)rem;
            DWORD written = 0;
            if (!WriteFile(ip[1], p + off, chunk, &written, NULL) || written == 0) break;
            off += (size_t)written;
        }
    }
    win_close(&ip[1]);
    if (nul) win_close(&nul);
    CloseHandle(pi.hThread);
    HANDLE hproc = pi.hProcess;

    char* obuf = NULL;
    char* ebuf = NULL;
    size_t olen = 0, ocap = 0, elen = 0, ecap = 0;
    double deadline = timeout >= 0.0 ? now_sec() + timeout : -1.0;
    DWORD code = 0;
    int exited = 0;

    if (!capture_out && !capture_err) {
        for (;;) {
            if (deadline >= 0.0 && now_sec() >= deadline) {
                TerminateProcess(hproc, 1);
                WaitForSingleObject(hproc, INFINITE);
                CloseHandle(hproc);
                char msg[256];
                snprintf(msg, sizeof msg, "Command timed out after %g seconds", timeout);
                pa_raise_c("TimeoutExpired", msg);
            }
            DWORD w = WaitForSingleObject(hproc, 10);
            if (w == WAIT_OBJECT_0) break;
            if (w == WAIT_FAILED) {
                CloseHandle(hproc);
                pa_raise_c("OSError", "subprocess: wait failed");
            }
        }
        if (!GetExitCodeProcess(hproc, &code)) code = (DWORD)-1;
        CloseHandle(hproc);
    } else {
        HANDLE out_h = capture_out ? op[0] : NULL;
        HANDLE err_h = capture_err ? ep[0] : NULL;
        op[0] = ep[0] = NULL;
        for (;;) {
            if (deadline >= 0.0 && now_sec() >= deadline) {
                TerminateProcess(hproc, 1);
                WaitForSingleObject(hproc, INFINITE);
                CloseHandle(hproc);
                win_close(&out_h);
                win_close(&err_h);
                free(obuf);
                free(ebuf);
                char msg[256];
                snprintf(msg, sizeof msg, "Command timed out after %g seconds", timeout);
                pa_raise_c("TimeoutExpired", msg);
            }
            if (out_h) win_pipe_pump(&out_h, &obuf, &olen, &ocap);
            if (err_h) win_pipe_pump(&err_h, &ebuf, &elen, &ecap);
            if (!exited) {
                DWORD w = WaitForSingleObject(hproc, 0);
                if (w == WAIT_OBJECT_0) {
                    if (!GetExitCodeProcess(hproc, &code)) code = (DWORD)-1;
                    exited = 1;
                } else if (w == WAIT_FAILED) {
                    win_close(&out_h);
                    win_close(&err_h);
                    CloseHandle(hproc);
                    free(obuf);
                    free(ebuf);
                    pa_raise_c("OSError", "subprocess: wait failed");
                }
            }
            if (exited && !out_h && !err_h) break;
            Sleep(1);
        }
        CloseHandle(hproc);
    }

    int64_t rc = win_exit_code(code);

    if (text) {
        sp_fold_crlf(obuf, &olen);
        sp_fold_crlf(ebuf, &elen);
    }

    if (check && rc != 0) {
        free(obuf);
        free(ebuf);
        char msg[256];
        snprintf(msg, sizeof msg, "Command returned non-zero exit status %lld", (long long)rc);
        pa_raise_c("CalledProcessError", msg);
    }

    PyAdamasProc* proc =
        (PyAdamasProc*)rc_alloc((int64_t)sizeof(PyAdamasProc), proc_destroy, NULL, PYADAMAS_RC_OBJ_PROC);
    /* Pin proc across both str_new allocations. */
    pa_gc_pin(proc);
    proc->returncode = rc;
    proc->out = str_new(obuf ? obuf : "", (int64_t)olen);
    proc->err = str_new(ebuf ? ebuf : "", (int64_t)elen);
    pa_gc_unpin(proc);
    free(obuf);
    free(ebuf);
    return proc;
}

int64_t pa_subprocess_returncode(PyAdamasProc* p) { return p->returncode; }

PyAdamasStr* pa_subprocess_stdout(PyAdamasProc* p) {
    if (!p || !p->out) return str_new("", 0);
    return str_new(p->out->data, p->out->len);
}

PyAdamasStr* pa_subprocess_stderr(PyAdamasProc* p) {
    if (!p || !p->err) return str_new("", 0);
    return str_new(p->err->data, p->err->len);
}


static int64_t popen_reap(PyAdamasPopen* p, int64_t block);

void popen_destroy(void* p) {
    PyAdamasPopen* q = (PyAdamasPopen*)p;
    if (q->in_fd >= 0) {
        _close((int)q->in_fd);
        q->in_fd = -1;
    }
    if (q->out_fd >= 0) {
        _close((int)q->out_fd);
        q->out_fd = -1;
    }
    if (q->err_fd >= 0) {
        _close((int)q->err_fd);
        q->err_fd = -1;
    }
    if (q->in_obj) {
        pa_rc_dec(q->in_obj);
        q->in_obj = NULL;
    }
    if (q->out_obj) {
        pa_rc_dec(q->out_obj);
        q->out_obj = NULL;
    }
    if (q->err_obj) {
        pa_rc_dec(q->err_obj);
        q->err_obj = NULL;
    }
    /* Fire-and-forget destructor (CPython): reap non-blockingly, else only close parent handles. */
    if (!q->has_rc && q->hproc) popen_reap(q, 0);
    if (q->hproc) {
        CloseHandle((HANDLE)(intptr_t)q->hproc);
        q->hproc = 0;
    }
}

/* Reap child (blocking or non-blocking); returns 1 once exit code is recorded. */
static int64_t popen_reap(PyAdamasPopen* p, int64_t block) {
    if (p->has_rc) return 1;
    if (!p->hproc) {
        p->has_rc = 1;
        p->rc = -1;
        return 1;
    }
    HANDLE h = (HANDLE)(intptr_t)p->hproc;
    DWORD w = WaitForSingleObject(h, block ? INFINITE : 0);
    if (w == WAIT_OBJECT_0) {
        DWORD code = 0;
        if (!GetExitCodeProcess(h, &code)) code = (DWORD)-1;
        p->rc = win_exit_code(code);
        p->has_rc = 1;
        CloseHandle(h);
        p->hproc = 0;
        return 1;
    }
    if (w == WAIT_FAILED) {
        p->rc = -1;
        p->has_rc = 1;
        CloseHandle(h);
        p->hproc = 0;
        return 1;
    }
    return 0;
}

PyAdamasPopen* pa_popen_new(PyAdamasList* argv, int64_t shell, PyAdamasStr* cwd, int64_t modes,
                          PyAdamasDict* env) {
    int64_t stdin_mode = sp_mode(modes, 0);
    int64_t stdout_mode = sp_mode(modes, 21);
    int64_t stderr_mode = sp_mode(modes, 42);
    int64_t n = argv ? argv->len : 0;
    if (n == 0) pa_raise_c("ValueError", "Popen() needs a non-empty argument list");
    char* cmdline = win_command_line(argv, n, shell);

    HANDLE ip[2] = {NULL, NULL}, op[2] = {NULL, NULL}, ep[2] = {NULL, NULL};
    HANDLE nul = NULL;
    HANDLE child_in = NULL, child_out = NULL, child_err = NULL;
    int err_is_out = 0;
    int64_t in_fd = -1, out_fd = -1, err_fd = -1;
    const char* failmsg = "Popen: pipe failed";
    DWORD werr = 0;

    if (stdin_mode == PYADAMAS_SP_PIPE) {
        if (win_pipe(&ip[0], &ip[1]) != 0) goto fail;
        SetHandleInformation(ip[1], HANDLE_FLAG_INHERIT, 0);
        child_in = ip[0];
        {
            HANDLE h = ip[1];
            ip[1] = NULL;
            in_fd = win_take_fd(h, 1);
            if (in_fd < 0) {
                failmsg = "Popen: cannot wrap stdin pipe";
                goto fail;
            }
        }
    } else if (stdin_mode == PYADAMAS_SP_DEVNULL) {
        nul = win_nul_handle();
        if (!nul) goto fail;
        child_in = nul;
    }

    if (stdout_mode == PYADAMAS_SP_PIPE) {
        if (win_pipe(&op[0], &op[1]) != 0) goto fail;
        SetHandleInformation(op[0], HANDLE_FLAG_INHERIT, 0);
        child_out = op[1];
        {
            HANDLE h = op[0];
            op[0] = NULL;
            out_fd = win_take_fd(h, 0);
            if (out_fd < 0) {
                failmsg = "Popen: cannot wrap stdout pipe";
                goto fail;
            }
        }
    } else if (stdout_mode == PYADAMAS_SP_DEVNULL) {
        if (!nul) nul = win_nul_handle();
        if (!nul) goto fail;
        child_out = nul;
    }

    if (stderr_mode == PYADAMAS_SP_STDOUT) {
        err_is_out = 1;
    } else if (stderr_mode == PYADAMAS_SP_PIPE) {
        if (win_pipe(&ep[0], &ep[1]) != 0) goto fail;
        SetHandleInformation(ep[0], HANDLE_FLAG_INHERIT, 0);
        child_err = ep[1];
        {
            HANDLE h = ep[0];
            ep[0] = NULL;
            err_fd = win_take_fd(h, 0);
            if (err_fd < 0) {
                failmsg = "Popen: cannot wrap stderr pipe";
                goto fail;
            }
        }
    } else if (stderr_mode == PYADAMAS_SP_DEVNULL) {
        if (!nul) nul = win_nul_handle();
        if (!nul) goto fail;
        child_err = nul;
    }

    int own_in = 0, own_out = 0, own_err = 0;
    HANDLE h_in, h_out, h_err;
    if (child_in)
        h_in = child_in;
    else
        h_in = win_inherit_dup(GetStdHandle(STD_INPUT_HANDLE), &own_in);
    if (child_out)
        h_out = child_out;
    else
        h_out = win_inherit_dup(GetStdHandle(STD_OUTPUT_HANDLE), &own_out);
    if (err_is_out) {
        h_err = h_out;
        own_err = 0;
    } else if (child_err) {
        h_err = child_err;
    } else {
        h_err = win_inherit_dup(GetStdHandle(STD_ERROR_HANDLE), &own_err);
    }

    PROCESS_INFORMATION pi;
    wchar_t* wenv = sp_env_block_win(env);
    int sp_ok = win_spawn(cmdline, cwd ? cwd->data : NULL, h_in, h_out, h_err, 1, &pi, &werr, wenv);
    free(wenv);
    if (sp_ok != 0) {
        if (own_in) CloseHandle(h_in);
        if (own_out) CloseHandle(h_out);
        if (own_err) CloseHandle(h_err);
        failmsg = "Popen: CreateProcess failed";
        goto fail;
    }
    free(cmdline);
    cmdline = NULL;
    if (own_in) CloseHandle(h_in);
    if (own_out) CloseHandle(h_out);
    if (own_err) CloseHandle(h_err);
    win_close(&ip[0]);
    win_close(&op[1]);
    win_close(&ep[1]);
    win_close(&nul);
    CloseHandle(pi.hThread);

    PyAdamasPopen* p =
        (PyAdamasPopen*)rc_alloc((int64_t)sizeof(PyAdamasPopen), popen_destroy, NULL, PYADAMAS_RC_OBJ_POPEN);
    p->magic = PYADAMAS_POPEN_MAGIC;
    p->pid = (int64_t)pi.dwProcessId;
    p->status = 0;
    p->has_rc = 0;
    p->rc = 0;
    p->in_fd = in_fd;
    p->out_fd = out_fd;
    p->err_fd = err_fd;
    p->in_obj = NULL;
    p->out_obj = NULL;
    p->err_obj = NULL;
    p->hproc = (int64_t)(intptr_t)pi.hProcess;
    return p;

fail:
    win_close(&ip[0]);
    win_close(&ip[1]);
    win_close(&op[0]);
    win_close(&op[1]);
    win_close(&ep[0]);
    win_close(&ep[1]);
    win_close(&nul);
    if (in_fd >= 0) _close((int)in_fd);
    if (out_fd >= 0) _close((int)out_fd);
    if (err_fd >= 0) _close((int)err_fd);
    free(cmdline);
    {
        char msg[200];
        if (strcmp(failmsg, "Popen: CreateProcess failed") == 0)
            snprintf(msg, sizeof msg, "%s (error %lu)", failmsg, (unsigned long)werr);
        else
            snprintf(msg, sizeof msg, "%s", failmsg);
        pa_raise_c("OSError", msg);
    }
}

int64_t pa_popen_pid(PyAdamasPopen* p) { return p->pid; }
int64_t pa_popen_returncode(PyAdamasPopen* p) { return p->rc; }

static PyAdamasFile* popen_wrap(int64_t* fd, const char* mode) {
    /* Open pipes in binary mode to avoid CRT CRLF translation and 0x1A EOF handling. */
    const char* wmode = mode[0] == 'r' ? "rb" : "wb";
    PyAdamasStr* m = str_new(wmode, (int64_t)strlen(wmode));
    /* Pin m across pa_file_open allocations. */
    pa_gc_pin(m);
    PyAdamasFile* f = pa_file_open(NULL, *fd, m, 0, 0, 1);
    pa_gc_unpin(m);
    pa_rc_dec(m);
    *fd = -1; /* ownership transferred to file object */
    return f;
}

PyAdamasFile* pa_popen_stdout(PyAdamasPopen* p) {
    if (!p->out_obj) {
        if (p->out_fd < 0)
            pa_raise_c("AttributeError", "stdout was not opened with PIPE");
        p->out_obj = popen_wrap(&p->out_fd, "r");
    }
    pa_rc_inc(p->out_obj);
    return p->out_obj;
}

PyAdamasFile* pa_popen_stderr(PyAdamasPopen* p) {
    if (!p->err_obj) {
        if (p->err_fd < 0)
            pa_raise_c("AttributeError", "stderr was not opened with PIPE");
        p->err_obj = popen_wrap(&p->err_fd, "r");
    }
    pa_rc_inc(p->err_obj);
    return p->err_obj;
}

PyAdamasFile* pa_popen_stdin(PyAdamasPopen* p) {
    if (!p->in_obj) {
        if (p->in_fd < 0) pa_raise_c("AttributeError", "stdin was not opened with PIPE");
        p->in_obj = popen_wrap(&p->in_fd, "w");
    }
    pa_rc_inc(p->in_obj);
    return p->in_obj;
}

int64_t pa_popen_wait(PyAdamasPopen* p, double timeout) {
    if (popen_reap(p, 0)) return p->rc;
    if (timeout < 0.0) {
        popen_reap(p, 1);
        return p->rc;
    }
    double deadline = now_sec() + timeout;
    for (;;) {
        if (popen_reap(p, 0)) return p->rc;
        if (now_sec() >= deadline) {
            char msg[256];
            snprintf(msg, sizeof msg, "Timeout %g expired", timeout);
            pa_raise_c("TimeoutExpired", msg);
        }
        Sleep(1);
    }
}

void pa_popen_kill(PyAdamasPopen* p) {
    if (!p->has_rc && p->hproc) TerminateProcess((HANDLE)(intptr_t)p->hproc, 1);
}

void pa_popen_terminate(PyAdamasPopen* p) {
    if (!p->has_rc && p->hproc) TerminateProcess((HANDLE)(intptr_t)p->hproc, 1);
}

void pa_popen_send_signal(PyAdamasPopen* p, int64_t sig) {
    /* Windows lacks POSIX signals; terminate process via TerminateProcess. */
    if (!p->has_rc && p->hproc && sig != 0)
        TerminateProcess((HANDLE)(intptr_t)p->hproc, 1);
}

/* Read until no data remains; *fd becomes -1 when closed. */
static void win_fd_pump(int64_t* fd, char** buf, size_t* len, size_t* cap) {
    int f = (int)*fd;
    intptr_t hv = _get_osfhandle(f);
    if (hv == -1) {
        _close(f);
        *fd = -1;
        return;
    }
    HANDLE h = (HANDLE)hv;
    size_t budget = (size_t)1 << 20;
    while (budget > 0) {
        DWORD avail = 0;
        if (!PeekNamedPipe(h, NULL, 0, NULL, &avail, NULL)) {
            char tmp[8192];
            int got = _read(f, tmp, (unsigned)sizeof tmp);
            if (got > 0)
                buf_append(buf, len, cap, tmp, (size_t)got);
            else {
                _close(f);
                *fd = -1;
            }
            return;
        }
        if (avail == 0) return;
        char tmp[8192];
        DWORD want = avail > 8192u ? 8192u : avail;
        if ((size_t)want > budget) want = (DWORD)budget;
        int got = _read(f, tmp, (unsigned)want);
        if (got <= 0) {
            _close(f);
            *fd = -1;
            return;
        }
        buf_append(buf, len, cap, tmp, (size_t)got);
        budget -= (size_t)got;
    }
}

/* communicate(input): write input, close stdin, drain stdout/stderr, reap; returns [stdout, stderr]. */
PyAdamasList* pa_popen_communicate(PyAdamasPopen* p, PyAdamasStr* input) {
    if (input && p->in_obj) {
        pa_file_write(p->in_obj, input);
        pa_file_close(p->in_obj);
    } else if (p->in_fd >= 0) {
        if (input && input->len) {
            const char* q = input->data;
            size_t left = (size_t)input->len;
            while (left > 0) {
                unsigned chunk = left > (size_t)(1u << 20) ? (unsigned)(1u << 20) : (unsigned)left;
                int w = _write((int)p->in_fd, q, chunk);
                if (w > 0) {
                    q += w;
                    left -= (size_t)w;
                } else if (w < 0 && errno != EINTR) {
                    break;
                }
            }
        }
        _close((int)p->in_fd);
        p->in_fd = -1;
    }

    char* obuf = NULL;
    char* ebuf = NULL;
    size_t olen = 0, ocap = 0, elen = 0, ecap = 0;

    if (p->out_obj && p->err_obj) {
        /* Read sequentially once both pipes are wrapped in file objects. */
        PyAdamasStr* a = pa_file_read(p->out_obj, -1);
        /* Pin a across the second read allocation. */
        pa_gc_pin(a);
        PyAdamasStr* b = pa_file_read(p->err_obj, -1);
        buf_append(&obuf, &olen, &ocap, a->data, (size_t)a->len);
        buf_append(&ebuf, &elen, &ecap, b->data, (size_t)b->len);
        pa_gc_unpin(a);
        pa_rc_dec(a);
        pa_rc_dec(b);
    } else if (p->out_obj) {
        PyAdamasStr* a = pa_file_read(p->out_obj, -1);
        buf_append(&obuf, &olen, &ocap, a->data, (size_t)a->len);
        pa_rc_dec(a);
        if (p->err_fd >= 0) win_fd_pump(&p->err_fd, &ebuf, &elen, &ecap);
    } else if (p->err_obj) {
        PyAdamasStr* b = pa_file_read(p->err_obj, -1);
        buf_append(&ebuf, &elen, &ecap, b->data, (size_t)b->len);
        pa_rc_dec(b);
        if (p->out_fd >= 0) win_fd_pump(&p->out_fd, &obuf, &olen, &ocap);
    } else {
        while (p->out_fd >= 0 || p->err_fd >= 0) {
            if (p->out_fd >= 0) win_fd_pump(&p->out_fd, &obuf, &olen, &ocap);
            if (p->err_fd >= 0) win_fd_pump(&p->err_fd, &ebuf, &elen, &ecap);
            if (p->out_fd < 0 && p->err_fd < 0) break;
            Sleep(1);
        }
    }

    popen_reap(p, 1);

    PyAdamasList* out = pa_list_new(2, 1);
    /* Pin out/so/se across sequential allocations. */
    pa_gc_pin(out);
    PyAdamasStr* so = str_new(obuf ? obuf : "", (int64_t)olen);
    pa_gc_pin(so);
    PyAdamasStr* se = str_new(ebuf ? ebuf : "", (int64_t)elen);
    pa_list_append(out, (int64_t)so, 2);
    pa_list_append(out, (int64_t)se, 2);
    pa_gc_unpin(so);
    pa_gc_unpin(out);
    free(obuf);
    free(ebuf);
    return out;
}

#else /* !defined(_WIN32) */

extern char** environ;

struct PyAdamasProc {
    int64_t returncode;
    PyAdamasStr* out; /* owned */
    PyAdamasStr* err; /* owned */
};

void proc_destroy(void* p) {
    PyAdamasProc* q = (PyAdamasProc*)p;
    if (q->out) pa_rc_dec(q->out);
    if (q->err) pa_rc_dec(q->err);
}

static double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec / 1e9;
}

static void buf_append(char** buf, size_t* len, size_t* cap, const char* p, size_t n) {
    if (*len + n + 1 > *cap) {
        size_t ncap = *cap ? *cap : 256;
        while (*len + n + 1 > ncap) ncap *= 2;
        char* nb = (char*)realloc(*buf, ncap);
        if (!nb) panic_c("out of memory");
        *buf = nb;
        *cap = ncap;
    }
    memcpy(*buf + *len, p, n);
    *len += n;
    (*buf)[*len] = '\0';
}

/* Child setup: dup2 stdio, close inherited parent pipe ends in close_list, chdir, exec. */
static void child_setup(int c_in, int c_out, int c_err, const int* close_list, int nclose,
                        const char* cwd, char** argv, int64_t shell, char** envp) {
    if (c_in >= 0 && c_in != 0) dup2(c_in, 0);
    if (c_out >= 0 && c_out != 1) dup2(c_out, 1);
    if (c_err >= 0 && c_err != 2) dup2(c_err, 2);
    for (int i = 0; i < nclose; ++i)
        if (close_list[i] >= 0) close(close_list[i]);
    if (cwd && cwd[0] && chdir(cwd) != 0) _exit(127);
    /* Non-NULL envp replaces environ completely (env={} gives an empty environment). */
    if (envp) environ = envp;
    if (shell) {
        int64_t n = 0;
        while (argv[n]) ++n;
        /* CPython shell=True: sh -c argv[0] argv[1] ... */
        char** sa = (char**)malloc(sizeof(char*) * (size_t)(n + 3));
        if (!sa) _exit(127);
        sa[0] = (char*)"sh";
        sa[1] = (char*)"-c";
        for (int64_t i = 0; i < n; ++i) sa[i + 2] = argv[i];
        sa[n + 2] = NULL;
        execv("/bin/sh", sa);
        _exit(127);
    }
    execvp(argv[0], argv);
    _exit(127);
}

/* Stdio modes: 0=inherit, -1=PIPE, -2=STDOUT (stderr only), -3=DEVNULL, >0=parent fd. */
#define PYADAMAS_SP_PIPE (-1)
#define PYADAMAS_SP_STDOUT (-2)
#define PYADAMAS_SP_DEVNULL (-3)

/* Only close inherited parent fds > 2 so standard streams 0/1/2 stay open after dup2. */
static void push_close_fd(int* cl, int* ncl, int fd) {
    if (fd > 2 && *ncl < 10) cl[(*ncl)++] = fd;
}

/* NULL-terminated POSIX envp vector; NULL inherits parent environ, else freed by sp_env_free. */
static char** sp_env_build(PyAdamasDict* env) {
    if (!env) return NULL;
    pa_gc_pin(env);
    int64_t n = env->len;
    char** envp = (char**)malloc(sizeof(char*) * (size_t)(n + 1));
    if (!envp) {
        pa_gc_unpin(env);
        panic_c("out of memory");
    }
    int64_t done = 0;
    for (int64_t i = 0; i < n; ++i) {
        PyAdamasStr* k = NULL;
        PyAdamasStr* v = NULL;
        if (!sp_env_item(env, i, &k, &v)) {
            for (int64_t j = 0; j < done; ++j) free(envp[j]);
            free(envp);
            pa_gc_unpin(env);
            pa_raise_c("ValueError", "illegal environment variable name or value (need dict[str, str])");
        }
        size_t kl = (size_t)k->len, vl = (size_t)v->len;
        char* item = (char*)malloc(kl + 1 + vl + 1);
        if (!item) {
            for (int64_t j = 0; j < done; ++j) free(envp[j]);
            free(envp);
            pa_gc_unpin(env);
            panic_c("out of memory");
        }
        memcpy(item, k->data, kl);
        item[kl] = '=';
        memcpy(item + kl + 1, v->data, vl);
        item[kl + 1 + vl] = '\0';
        envp[i] = item;
        done++;
    }
    envp[n] = NULL;
    pa_gc_unpin(env);
    return envp;
}

static void sp_env_free(char** envp) {
    if (!envp) return;
    for (char** p = envp; *p; ++p) free(*p);
    free(envp);
}

PyAdamasProc* pa_subprocess_run(PyAdamasList* argv, int64_t flags, double timeout,
                                PyAdamasStr* cwd, int64_t modes, PyAdamasStr* input,
                                PyAdamasDict* env) {
    const int64_t capture = flags & 1;
    const int64_t text = flags & 2;
    const int64_t check = flags & 4;
    const int64_t shell = flags & 8;
    /* Always returns str (not bytes); text!=0 additionally normalizes CRLF -> LF. */
    int64_t stdin_mode = sp_mode(modes, 0);
    int64_t stdout_mode = sp_mode(modes, 21);
    int64_t stderr_mode = sp_mode(modes, 42);
    int64_t n = argv ? argv->len : 0;
    if (n == 0) pa_raise_c("ValueError", "subprocess.run() needs a non-empty argument list");
    char** cargv = (char**)malloc(sizeof(char*) * (size_t)(n + 1));
    if (!cargv) panic_c("out of memory");
    for (int64_t i = 0; i < n; ++i) cargv[i] = (char*)((PyAdamasStr*)argv->data[i])->data;
    cargv[n] = NULL;

    /* capture_output implies PIPE unless explicit stdout=/stderr= overrides. */
    if (capture) {
        if (stdout_mode == 0) stdout_mode = PYADAMAS_SP_PIPE;
        if (stderr_mode == 0) stderr_mode = PYADAMAS_SP_PIPE;
    }
    if (stdout_mode == PYADAMAS_SP_STDOUT) {
        free(cargv);
        pa_raise_c("ValueError", "subprocess.STDOUT can only be used for stderr");
    }
    if (input && stdin_mode != 0) {
        free(cargv);
        pa_raise_c("ValueError", "stdin and input arguments may not both be used.");
    }
    if (input) stdin_mode = PYADAMAS_SP_PIPE;
    const int capture_out = stdout_mode == PYADAMAS_SP_PIPE;
    const int capture_err = stderr_mode == PYADAMAS_SP_PIPE;

    int op[2] = {-1, -1}, ep[2] = {-1, -1}, ip[2] = {-1, -1};
    int devnull = -1;
    if (capture_out && pipe(op) != 0) {
        free(cargv);
        pa_raise_c("OSError", "subprocess: pipe failed");
    }
    if (capture_err && pipe(ep) != 0) {
        free(cargv);
        if (op[0] >= 0) close(op[0]);
        if (op[1] >= 0) close(op[1]);
        pa_raise_c("OSError", "subprocess: pipe failed");
    }
    int child_in = -1, child_out = -1, child_err = -1;
    if (stdin_mode == PYADAMAS_SP_PIPE) {
        /* Close stdin write end immediately if no input, or right after writing input. */
        if (pipe(ip) != 0) {
            free(cargv);
            if (op[0] >= 0) close(op[0]);
            if (op[1] >= 0) close(op[1]);
            if (ep[0] >= 0) close(ep[0]);
            if (ep[1] >= 0) close(ep[1]);
            pa_raise_c("OSError", "subprocess: pipe failed");
        }
        child_in = ip[0];
    } else if (stdin_mode == PYADAMAS_SP_DEVNULL) {
        devnull = open("/dev/null", O_RDONLY);
        if (devnull < 0) {
            free(cargv);
            pa_raise_c("OSError", "subprocess: cannot open /dev/null");
        }
        child_in = devnull;
    } else if (stdin_mode > 0) {
        child_in = (int)stdin_mode;
    }
    if (capture_out) {
        child_out = op[1];
    } else if (stdout_mode == PYADAMAS_SP_DEVNULL) {
        if (devnull < 0) devnull = open("/dev/null", O_WRONLY);
        if (devnull < 0) pa_raise_c("OSError", "subprocess: cannot open /dev/null");
        child_out = devnull;
    } else if (stdout_mode > 0) {
        child_out = (int)stdout_mode;
    }
    if (stderr_mode == PYADAMAS_SP_STDOUT) {
        /* Merge stderr into stdout (fall back to fd 1 if inherited). */
        child_err = child_out >= 0 ? child_out : 1;
    } else if (capture_err) {
        child_err = ep[1];
    } else if (stderr_mode == PYADAMAS_SP_DEVNULL) {
        if (devnull < 0) devnull = open("/dev/null", O_WRONLY);
        if (devnull < 0) pa_raise_c("OSError", "subprocess: cannot open /dev/null");
        child_err = devnull;
    } else if (stderr_mode > 0) {
        child_err = (int)stderr_mode;
    }

    char** envp = sp_env_build(env);
    pid_t pid = fork();
    if (pid < 0) {
        sp_env_free(envp);
        free(cargv);
        pa_raise_c("OSError", "subprocess: fork failed");
    }
    if (pid == 0) {
        int cl[10];
        int ncl = 0;
        push_close_fd(cl, &ncl, ip[0]);
        push_close_fd(cl, &ncl, ip[1]);
        push_close_fd(cl, &ncl, op[0]);
        push_close_fd(cl, &ncl, op[1]);
        push_close_fd(cl, &ncl, ep[0]);
        push_close_fd(cl, &ncl, ep[1]);
        push_close_fd(cl, &ncl, devnull);
        push_close_fd(cl, &ncl, (int)stdin_mode);
        push_close_fd(cl, &ncl, (int)stdout_mode);
        push_close_fd(cl, &ncl, (int)stderr_mode);
        child_setup(child_in, child_out, child_err, cl, ncl,
                    cwd ? cwd->data : NULL, cargv, shell, envp);
    }
    free(cargv);
    sp_env_free(envp);
    /* Close child/temp fds in parent; retain capture ends for poll loop. */
    if (ip[0] >= 0) close(ip[0]);
    int in_w = ip[1];
    ip[1] = -1;
    if (op[1] >= 0) close(op[1]);
    if (ep[1] >= 0) close(ep[1]);
    if (devnull >= 0) close(devnull);
    /* Temporarily ignore SIGPIPE while writing input; ignore EPIPE and restore handler before closing. */
    if (input && in_w >= 0) {
        struct sigaction sa_ign, sa_old;
        memset(&sa_ign, 0, sizeof sa_ign);
        sa_ign.sa_handler = SIG_IGN;
        sigemptyset(&sa_ign.sa_mask);
        sigaction(SIGPIPE, &sa_ign, &sa_old);
        size_t off = 0, total = (size_t)input->len;
        const char* p = input->data;
        while (off < total) {
            ssize_t w = write(in_w, p + off, total - off);
            if (w > 0) {
                off += (size_t)w;
            } else if (w < 0 && errno == EINTR) {
                continue;
            } else {
                break;
            }
        }
        sigaction(SIGPIPE, &sa_old, NULL);
    }
    if (in_w >= 0) close(in_w);
    int ofd = -1, efd = -1;
    if (capture_out) ofd = op[0];
    if (capture_err) efd = ep[0];

    char* obuf = NULL;
    char* ebuf = NULL;
    size_t olen = 0, ocap = 0, elen = 0, ecap = 0;
    double deadline = timeout >= 0.0 ? now_sec() + timeout : -1.0;
    int status = 0, reaped = 0;

    for (;;) {
        if (deadline >= 0.0 && now_sec() >= deadline) {
            kill(pid, SIGKILL);
            waitpid(pid, &status, 0);
            if (ofd >= 0) close(ofd);
            if (efd >= 0) close(efd);
            free(obuf);
            free(ebuf);
            char msg[256];
            snprintf(msg, sizeof msg, "Command timed out after %g seconds", timeout);
            pa_raise_c("TimeoutExpired", msg);
        }
        int pipes_open = ofd >= 0 || efd >= 0;
        if (reaped && !pipes_open) break;
        if (pipes_open) {
            struct pollfd pfds[2];
            int nf = 0;
            if (ofd >= 0) {
                pfds[nf].fd = ofd;
                pfds[nf].events = POLLIN;
                pfds[nf].revents = 0;
                nf++;
            }
            if (efd >= 0) {
                pfds[nf].fd = efd;
                pfds[nf].events = POLLIN;
                pfds[nf].revents = 0;
                nf++;
            }
            int wait_ms = -1;
            if (deadline >= 0.0) {
                double rem = deadline - now_sec();
                if (rem < 0.0) rem = 0.0;
                wait_ms = (int)(rem * 1000.0) + 1;
            }
            int pr = poll(pfds, (nfds_t)nf, wait_ms);
            if (pr > 0) {
                for (int i = 0; i < nf; ++i) {
                    if (!pfds[i].revents) continue;
                    int fd = pfds[i].fd;
                    char tmp[8192];
                    ssize_t got = read(fd, tmp, sizeof tmp);
                    if (got > 0) {
                        if (fd == ofd)
                            buf_append(&obuf, &olen, &ocap, tmp, (size_t)got);
                        else
                            buf_append(&ebuf, &elen, &ecap, tmp, (size_t)got);
                    } else if (got == 0 ||
                               (got < 0 && errno != EINTR && errno != EAGAIN)) {
                        close(fd);
                        if (fd == ofd)
                            ofd = -1;
                        else
                            efd = -1;
                    }
                }
            } else if (pr < 0 && errno != EINTR) {
                if (ofd >= 0) {
                    close(ofd);
                    ofd = -1;
                }
                if (efd >= 0) {
                    close(efd);
                    efd = -1;
                }
            }
        } else {
            int wait_ms = 10;
            if (deadline >= 0.0) {
                double rem = deadline - now_sec();
                if (rem < 0.0) rem = 0.0;
                int rms = (int)(rem * 1000.0) + 1;
                if (rms < wait_ms) wait_ms = rms;
            }
            poll(NULL, 0, wait_ms);
        }
        if (!reaped) {
            pid_t w = waitpid(pid, &status, WNOHANG);
            if (w == pid || (w < 0 && errno == ECHILD)) reaped = 1;
        }
    }

    int rc;
    if (WIFEXITED(status))
        rc = WEXITSTATUS(status);
    else if (WIFSIGNALED(status))
        rc = -WTERMSIG(status);
    else
        rc = -1;

    if (text) {
        sp_fold_crlf(obuf, &olen);
        sp_fold_crlf(ebuf, &elen);
    }

    if (check && rc != 0) {
        free(obuf);
        free(ebuf);
        char msg[256];
        snprintf(msg, sizeof msg, "Command returned non-zero exit status %lld", (long long)rc);
        pa_raise_c("CalledProcessError", msg);
    }

    PyAdamasProc* proc =
        (PyAdamasProc*)rc_alloc((int64_t)sizeof(PyAdamasProc), proc_destroy, NULL, PYADAMAS_RC_OBJ_PROC);
    /* Pin proc across both str_new allocations. */
    pa_gc_pin(proc);
    proc->returncode = rc;
    proc->out = str_new(obuf ? obuf : "", (int64_t)olen);
    proc->err = str_new(ebuf ? ebuf : "", (int64_t)elen);
    pa_gc_unpin(proc);
    free(obuf);
    free(ebuf);
    return proc;
}

int64_t pa_subprocess_returncode(PyAdamasProc* p) { return p->returncode; }

PyAdamasStr* pa_subprocess_stdout(PyAdamasProc* p) {
    if (!p || !p->out) return str_new("", 0);
    return str_new(p->out->data, p->out->len);
}

PyAdamasStr* pa_subprocess_stderr(PyAdamasProc* p) {
    if (!p || !p->err) return str_new("", 0);
    return str_new(p->err->data, p->err->len);
}


#define PYADAMAS_POPEN_MAGIC 0x504f50454e000001LL /* "POPEN" */

struct PyAdamasPopen {
    int64_t magic;
    int64_t pid;
    int64_t status;
    int64_t has_rc;
    int64_t rc;
    int64_t in_fd, out_fd, err_fd; /* set to -1 after ownership moves to file object */
    PyAdamasFile* in_obj;
    PyAdamasFile* out_obj;
    PyAdamasFile* err_obj;
};

static int64_t popen_reap(PyAdamasPopen* p, int64_t block);

void popen_destroy(void* p) {
    PyAdamasPopen* q = (PyAdamasPopen*)p;
    if (q->in_fd >= 0) {
        close((int)q->in_fd);
        q->in_fd = -1;
    }
    if (q->out_fd >= 0) {
        close((int)q->out_fd);
        q->out_fd = -1;
    }
    if (q->err_fd >= 0) {
        close((int)q->err_fd);
        q->err_fd = -1;
    }
    if (q->in_obj) {
        pa_rc_dec(q->in_obj);
        q->in_obj = NULL;
    }
    if (q->out_obj) {
        pa_rc_dec(q->out_obj);
        q->out_obj = NULL;
    }
    if (q->err_obj) {
        pa_rc_dec(q->err_obj);
        q->err_obj = NULL;
    }
    /* Fire-and-forget destructor (CPython): reap non-blockingly, else only close parent pipe fds. */
    if (!q->has_rc && q->pid > 0) popen_reap(q, 0);
}

/* Reap child (blocking or non-blocking); returns 1 once exit code is recorded. */
static int64_t popen_reap(PyAdamasPopen* p, int64_t block) {
    if (p->has_rc) return 1;
    int st = 0;
    pid_t w = waitpid((pid_t)p->pid, &st, block ? 0 : WNOHANG);
    if (w == (pid_t)p->pid || (w < 0 && errno == ECHILD)) {
        p->status = st;
        if (WIFEXITED(st))
            p->rc = WEXITSTATUS(st);
        else if (WIFSIGNALED(st))
            p->rc = -WTERMSIG(st);
        else
            p->rc = -1;
        p->has_rc = 1;
        return 1;
    }
    return 0;
}

PyAdamasPopen* pa_popen_new(PyAdamasList* argv, int64_t shell, PyAdamasStr* cwd, int64_t modes,
                          PyAdamasDict* env) {
    int64_t stdin_mode = sp_mode(modes, 0);
    int64_t stdout_mode = sp_mode(modes, 21);
    int64_t stderr_mode = sp_mode(modes, 42);
    int64_t n = argv ? argv->len : 0;
    if (n == 0) pa_raise_c("ValueError", "Popen() needs a non-empty argument list");
    char** cargv = (char**)malloc(sizeof(char*) * (size_t)(n + 1));
    if (!cargv) panic_c("out of memory");
    for (int64_t i = 0; i < n; ++i) cargv[i] = (char*)((PyAdamasStr*)argv->data[i])->data;
    cargv[n] = NULL;

    int ip[2] = {-1, -1}, op[2] = {-1, -1}, ep[2] = {-1, -1};
    int devnull = -1;
    int child_in = -1, child_out = -1, child_err = -1;

    if (stdin_mode == PYADAMAS_SP_PIPE) {
        if (pipe(ip) != 0) {
            free(cargv);
            pa_raise_c("OSError", "Popen: pipe failed");
        }
        child_in = ip[0];
    } else if (stdin_mode == PYADAMAS_SP_DEVNULL) {
        devnull = open("/dev/null", O_RDWR);
        child_in = devnull;
    }
    if (stdout_mode == PYADAMAS_SP_PIPE) {
        if (pipe(op) != 0) {
            free(cargv);
            pa_raise_c("OSError", "Popen: pipe failed");
        }
        child_out = op[1];
    } else if (stdout_mode == PYADAMAS_SP_DEVNULL) {
        if (devnull < 0) devnull = open("/dev/null", O_RDWR);
        child_out = devnull;
    }
    if (stderr_mode == PYADAMAS_SP_STDOUT) {
        /* Merge stderr into stdout (fall back to fd 1 if inherited). */
        child_err = child_out >= 0 ? child_out : 1;
    } else if (stderr_mode == PYADAMAS_SP_PIPE) {
        if (pipe(ep) != 0) {
            free(cargv);
            pa_raise_c("OSError", "Popen: pipe failed");
        }
        child_err = ep[1];
    } else if (stderr_mode == PYADAMAS_SP_DEVNULL) {
        if (devnull < 0) devnull = open("/dev/null", O_RDWR);
        child_err = devnull;
    }

    char** envp = sp_env_build(env);
    pid_t pid = fork();
    if (pid < 0) {
        sp_env_free(envp);
        free(cargv);
        pa_raise_c("OSError", "Popen: fork failed");
    }
    if (pid == 0) {
        int cl[7] = {ip[0], ip[1], op[0], op[1], ep[0], ep[1], devnull};
        child_setup(child_in, child_out, child_err, cl, 7, cwd ? cwd->data : NULL, cargv,
                    shell, envp);
    }
    free(cargv);
    sp_env_free(envp);

    if (ip[0] >= 0) close(ip[0]);
    if (op[1] >= 0) close(op[1]);
    if (ep[1] >= 0) close(ep[1]);
    if (devnull >= 0) close(devnull);

    PyAdamasPopen* p =
        (PyAdamasPopen*)rc_alloc((int64_t)sizeof(PyAdamasPopen), popen_destroy, NULL, PYADAMAS_RC_OBJ_POPEN);
    p->magic = PYADAMAS_POPEN_MAGIC;
    p->pid = (int64_t)pid;
    p->status = 0;
    p->has_rc = 0;
    p->rc = 0;
    p->in_fd = ip[1];
    p->out_fd = op[0];
    p->err_fd = ep[0];
    p->in_obj = NULL;
    p->out_obj = NULL;
    p->err_obj = NULL;
    return p;
}

int64_t pa_popen_pid(PyAdamasPopen* p) { return p->pid; }
int64_t pa_popen_returncode(PyAdamasPopen* p) { return p->rc; }

static PyAdamasFile* popen_wrap(int64_t* fd, const char* mode) {
    /* Open POSIX pipe fds in binary buffered mode (matches CPython Popen.stdout and avoids unbuffered text error). */
    const char* wmode = mode[0] == 'r' ? "rb" : "wb";
    PyAdamasStr* m = str_new(wmode, (int64_t)strlen(wmode));
    /* Pin m across pa_file_open allocations. */
    pa_gc_pin(m);
    PyAdamasFile* f = pa_file_open(NULL, *fd, m, -1, 0, 1);
    pa_gc_unpin(m);
    pa_rc_dec(m);
    *fd = -1; /* ownership transferred to file object */
    return f;
}

PyAdamasFile* pa_popen_stdout(PyAdamasPopen* p) {
    if (!p->out_obj) {
        if (p->out_fd < 0)
            pa_raise_c("AttributeError", "stdout was not opened with PIPE");
        p->out_obj = popen_wrap(&p->out_fd, "r");
    }
    pa_rc_inc(p->out_obj);
    return p->out_obj;
}

PyAdamasFile* pa_popen_stderr(PyAdamasPopen* p) {
    if (!p->err_obj) {
        if (p->err_fd < 0)
            pa_raise_c("AttributeError", "stderr was not opened with PIPE");
        p->err_obj = popen_wrap(&p->err_fd, "r");
    }
    pa_rc_inc(p->err_obj);
    return p->err_obj;
}

PyAdamasFile* pa_popen_stdin(PyAdamasPopen* p) {
    if (!p->in_obj) {
        if (p->in_fd < 0) pa_raise_c("AttributeError", "stdin was not opened with PIPE");
        p->in_obj = popen_wrap(&p->in_fd, "w");
    }
    pa_rc_inc(p->in_obj);
    return p->in_obj;
}

int64_t pa_popen_wait(PyAdamasPopen* p, double timeout) {
    if (popen_reap(p, 0)) return p->rc;
    if (timeout < 0.0) {
        popen_reap(p, 1);
        return p->rc;
    }
    double deadline = now_sec() + timeout;
    for (;;) {
        if (popen_reap(p, 0)) return p->rc;
        if (now_sec() >= deadline) {
            char msg[256];
            snprintf(msg, sizeof msg, "Timeout %g expired", timeout);
            pa_raise_c("TimeoutExpired", msg);
        }
        poll(NULL, 0, 1);
    }
}

void pa_popen_kill(PyAdamasPopen* p) {
    if (!p->has_rc) kill((pid_t)p->pid, SIGKILL);
}

void pa_popen_terminate(PyAdamasPopen* p) {
    if (!p->has_rc) kill((pid_t)p->pid, SIGTERM);
}

void pa_popen_send_signal(PyAdamasPopen* p, int64_t sig) {
    if (!p->has_rc) kill((pid_t)p->pid, (int)sig);
}

/* Drain fd until EOF into buffer. */
static void drain(int64_t* fd, char** buf, size_t* len, size_t* cap) {
    char tmp[8192];
    for (;;) {
        ssize_t got = read((int)*fd, tmp, sizeof tmp);
        if (got > 0) {
            buf_append(buf, len, cap, tmp, (size_t)got);
        } else if (got == 0) {
            close((int)*fd);
            *fd = -1;
            return;
        } else if (errno != EINTR) {
            close((int)*fd);
            *fd = -1;
            return;
        }
    }
}

/* communicate(input): write input, close stdin, drain stdout/stderr, reap; returns [stdout, stderr]. */
PyAdamasList* pa_popen_communicate(PyAdamasPopen* p, PyAdamasStr* input) {
    if (input && p->in_obj) {
        pa_file_write(p->in_obj, input);
        pa_file_close(p->in_obj);
    } else if (p->in_fd >= 0) {
        if (input && input->len) {
            const char* q = input->data;
            size_t left = (size_t)input->len;
            while (left > 0) {
                ssize_t w = write((int)p->in_fd, q, left);
                if (w > 0) {
                    q += w;
                    left -= (size_t)w;
                } else if (w < 0 && errno != EINTR) {
                    break;
                }
            }
        }
        close((int)p->in_fd);
        p->in_fd = -1;
    }

    char* obuf = NULL;
    char* ebuf = NULL;
    size_t olen = 0, ocap = 0, elen = 0, ecap = 0;

    if (p->out_obj && p->err_obj) {
        /* Read sequentially once both pipes are wrapped in file objects. */
        PyAdamasStr* a = pa_file_read(p->out_obj, -1);
        /* Pin a across the second read allocation. */
        pa_gc_pin(a);
        PyAdamasStr* b = pa_file_read(p->err_obj, -1);
        buf_append(&obuf, &olen, &ocap, a->data, (size_t)a->len);
        buf_append(&ebuf, &elen, &ecap, b->data, (size_t)b->len);
        pa_gc_unpin(a);
        pa_rc_dec(a);
        pa_rc_dec(b);
    } else if (p->out_obj) {
        PyAdamasStr* a = pa_file_read(p->out_obj, -1);
        buf_append(&obuf, &olen, &ocap, a->data, (size_t)a->len);
        pa_rc_dec(a);
        if (p->err_fd >= 0) drain(&p->err_fd, &ebuf, &elen, &ecap);
    } else if (p->err_obj) {
        PyAdamasStr* b = pa_file_read(p->err_obj, -1);
        buf_append(&ebuf, &elen, &ecap, b->data, (size_t)b->len);
        pa_rc_dec(b);
        if (p->out_fd >= 0) drain(&p->out_fd, &obuf, &olen, &ocap);
    } else {
        while (p->out_fd >= 0 || p->err_fd >= 0) {
            struct pollfd pfds[2];
            int nf = 0;
            if (p->out_fd >= 0) {
                pfds[nf].fd = (int)p->out_fd;
                pfds[nf].events = POLLIN;
                pfds[nf].revents = 0;
                nf++;
            }
            if (p->err_fd >= 0) {
                pfds[nf].fd = (int)p->err_fd;
                pfds[nf].events = POLLIN;
                pfds[nf].revents = 0;
                nf++;
            }
            int pr = poll(pfds, (nfds_t)nf, -1);
            if (pr < 0) {
                if (errno == EINTR) continue;
                break;
            }
            for (int i = 0; i < nf; ++i) {
                if (!pfds[i].revents) continue;
                if ((int64_t)pfds[i].fd == p->out_fd)
                    drain(&p->out_fd, &obuf, &olen, &ocap);
                else
                    drain(&p->err_fd, &ebuf, &elen, &ecap);
            }
        }
    }

    popen_reap(p, 1);

    PyAdamasList* out = pa_list_new(2, 1);
    /* Pin out/so/se across sequential allocations. */
    pa_gc_pin(out);
    PyAdamasStr* so = str_new(obuf ? obuf : "", (int64_t)olen);
    pa_gc_pin(so);
    PyAdamasStr* se = str_new(ebuf ? ebuf : "", (int64_t)elen);
    pa_list_append(out, (int64_t)so, 2);
    pa_list_append(out, (int64_t)se, 2);
    pa_gc_unpin(so);
    pa_gc_unpin(out);
    free(obuf);
    free(ebuf);
    return out;
}
#endif

/* Non-blocking poll returning None box (pa_dyn_none()) if running, else raw exit code. */
int64_t pa_popen_poll(PyAdamasPopen* p) {
    if (p && popen_reap(p, 0)) return p->rc;
    return pa_dyn_none();
}
