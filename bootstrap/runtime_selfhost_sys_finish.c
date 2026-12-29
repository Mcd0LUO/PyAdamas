/* Print, panic and sys wrappers closing the remaining 24 exports of runtime/rt_math.c.
   Bytes quoting/escape classes, float-info slots and recursion-limit validation run as kernels. */
#include "rt_internal.h"
#include <float.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern int64_t kernel_rt_print_bytes_quote(int64_t has_single, int64_t has_double);
extern int64_t kernel_rt_print_bytes_action(int64_t c, int64_t quote);
extern int64_t kernel_rt_sys_float_info_i(int64_t which);
extern int64_t kernel_rt_sys_recursion_limit_ok(int64_t n);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))
extern PyAdamasList* sys_argv_list;

/* Lazily materialize sys.argv on first access; prologue only saves argc/argv pointers. */
static int64_t sys_argc;
static char** sys_argv_raw;
static int sys_argv_pending;

/* Register the sys_argv_list slot address as a GC root once. */
static int sys_argv_root_registered;

/* Explicitly dec sys.argv at shutdown because exact-RC strings are not on the GC heap chain. */
void pa_sys_argv_shutdown(void) {
    sys_argv_pending = 0;
    if (!sys_argv_list) return;
    PyAdamasRc* h = (PyAdamasRc*)sys_argv_list - 1;
    void* p = sys_argv_list;
    sys_argv_list = NULL;
    if (h->rc != PYADAMAS_RC_IMMORTAL) pa_rc_dec(p);
}

void pa_sys_set_args(int64_t argc, char** argv) {
    /* Save pointers only; list is built lazily. */
    sys_argc = argc;
    sys_argv_raw = argv;
    sys_argv_pending = 1;
}

#ifdef _WIN32
/* Self-contained CommandLineToArgvW-compatible parser to avoid linking SHELL32.dll
   and its USER32/GDI32 startup dependencies. */
typedef struct {
    char** v;
    int argc;
    int cap;
} SysWinArgVec;

static int sys_win_argvec_push(SysWinArgVec* a, char* s) {
    if (a->argc == a->cap) {
        int ncap = a->cap ? a->cap * 2 : 8;
        char** nv = (char**)realloc(a->v, (size_t)ncap * sizeof(char*));
        if (!nv) return 0;
        a->v = nv;
        a->cap = ncap;
    }
    a->v[a->argc++] = s;
    return 1;
}

static void sys_win_argvec_free(SysWinArgVec* a) {
    for (int i = 0; i < a->argc; ++i) free(a->v[i]);
    free(a->v);
}

static char* sys_win_utf8_span(const wchar_t* w, int len) {
    if (len == 0) {
        char* z = (char*)malloc(1);
        if (z) z[0] = '\0';
        return z;
    }
    int need = WideCharToMultiByte(CP_UTF8, 0, w, len, NULL, 0, NULL, NULL);
    if (need <= 0) return NULL;
    char* out = (char*)malloc((size_t)need + 1);
    if (!out) return NULL;
    if (WideCharToMultiByte(CP_UTF8, 0, w, len, out, need, NULL, NULL) != need) {
        free(out);
        return NULL;
    }
    out[need] = '\0';
    return out;
}

static int sys_win_cmd_space(wchar_t c) { return c == L' ' || c == L'\t'; }

static int sys_win_parse_arg0(const wchar_t** pcur, wchar_t* out) {
    const wchar_t* p = *pcur;
    int n = 0;
    if (*p == L'"') {
        ++p;
        while (*p && *p != L'"') out[n++] = *p++;
        if (*p == L'"') ++p;
    } else {
        while (*p && !sys_win_cmd_space(*p)) out[n++] = *p++;
    }
    out[n] = L'\0';
    *pcur = p;
    return n;
}

/* Returns 1 when an argument is parsed (*out_len may be 0), 0 at end of input. */
static int sys_win_parse_arg(const wchar_t** pcur, wchar_t* out, int* out_len) {
    const wchar_t* p = *pcur;
    while (sys_win_cmd_space(*p)) ++p;
    if (!*p) { *pcur = p; return 0; }
    int n = 0;
    int in_quotes = 0;
    for (;;) {
        wchar_t c = *p;
        if (!c) break;
        if (!in_quotes && sys_win_cmd_space(c)) break;
        if (c == L'\\') {
            const wchar_t* q = p;
            while (*q == L'\\') ++q;
            int cnt = (int)(q - p);
            if (*q == L'"') {
                for (int k = 0; k < cnt / 2; ++k) out[n++] = L'\\';
                if (cnt & 1) {
                    out[n++] = L'"';
                    p = q + 1;
                } else {
                    int was = in_quotes;
                    in_quotes = !in_quotes;
                    p = q + 1;
                    if (was && !in_quotes && *p == L'"') {
                        out[n++] = L'"';
                        ++p;
                    }
                }
            } else {
                for (int k = 0; k < cnt; ++k) out[n++] = L'\\';
                p = q;
            }
        } else if (c == L'"') {
            int was = in_quotes;
            in_quotes = !in_quotes;
            ++p;
            if (was && !in_quotes && *p == L'"') {
                out[n++] = L'"';
                ++p;
            }
        } else {
            out[n++] = c;
            ++p;
        }
    }
    out[n] = L'\0';
    *out_len = n;
    *pcur = p;
    return 1;
}

static char** sys_win_argv_utf8(int* out_argc) {
    const wchar_t* cmd = GetCommandLineW();
    size_t wlen = cmd ? wcslen(cmd) : 0;
    wchar_t* scratch = (wchar_t*)malloc((wlen + 1) * sizeof(wchar_t));
    if (!scratch) return NULL;
    SysWinArgVec a = {0};
    const wchar_t* p = cmd ? cmd : L"";
    if (*p) {
        int n = sys_win_parse_arg0(&p, scratch);
        char* u = sys_win_utf8_span(scratch, n);
        if (!u || !sys_win_argvec_push(&a, u)) {
            free(u);
            free(scratch);
            sys_win_argvec_free(&a);
            return NULL;
        }
        int len = 0;
        while (sys_win_parse_arg(&p, scratch, &len)) {
            u = sys_win_utf8_span(scratch, len);
            if (!u || !sys_win_argvec_push(&a, u)) {
                free(u);
                free(scratch);
                sys_win_argvec_free(&a);
                return NULL;
            }
        }
    }
    free(scratch);
    if (!a.v) {
        a.v = (char**)malloc(sizeof(char*));  /* return freeable non-NULL array even for 0 args */
        if (!a.v) return NULL;
    }
    *out_argc = a.argc;
    return a.v;
}
#endif

static void sys_argv_build(void) {
    sys_argv_pending = 0;
    if (sys_argv_list) return;   /* already initialized before prologue */
    /* Register root slot before allocating list/strings so GC sees them during construction. */
    if (!sys_argv_root_registered) {
        void* root_slot[1] = {(void*)&sys_argv_list};
        pa_gc_add_roots(root_slot, 1);
        sys_argv_root_registered = 1;
    }
#ifdef _WIN32
    int argc = 0;
    char** argv = sys_win_argv_utf8(&argc);
    if (!argv) panic_c("cannot parse Windows command line");
#else
    const int64_t argc = sys_argc;
    char** argv = sys_argv_raw;
#endif
    PyAdamasList* out = pa_list_new(argc > 0 ? argc : 0, 1);
    sys_argv_list = out;
    for (int64_t i = 0; i < argc; ++i) {
#ifdef _WIN32
        const char* s = argv[i];
#else
        const char* s = argv[i] ? argv[i] : "";
#endif
        PyAdamasStr* str = str_new(s, (int64_t)strlen(s));
#ifdef _WIN32
        free(argv[i]);
#endif
        pa_list_append(out, (int64_t)str, 2);
    }
#ifdef _WIN32
    free(argv);
#endif
}

PyAdamasList* pa_sys_argv(void) {
    if (sys_argv_pending) sys_argv_build();
    if (!sys_argv_list) sys_argv_list = pa_list_new(0, 1);
    return sys_argv_list;
}

/* sys.executable returns argv[0], borrowed from sys_argv_list (lives until shutdown). */
PyAdamasStr* pa_sys_executable(void) {
    PyAdamasList* l = pa_sys_argv();
    if (l->len == 0) return str_new("", 0);
    return (PyAdamasStr*)(uintptr_t)l->data[0];
}

void pa_sys_exit(int64_t code) { exit((int)code); }

/* sys.exit(str): print message to stderr and exit(1) (no SystemExit exception class). */
void pa_sys_exit_str(PyAdamasStr* msg) {
    if (msg && msg->len > 0) fwrite(msg->data, 1, (size_t)msg->len, stderr);
    fputc('\n', stderr);
    fflush(stderr);
    exit(1);
}
/* Native getters for sys.float_info backed by <float.h> DBL_* constants. */
double pa_sys_float_info_f(int64_t which) {
    if (which == 0) return DBL_EPSILON;
    if (which == 1) return DBL_MAX;
    return DBL_MIN;
}

int64_t pa_sys_float_info_i(int64_t which) {
    return kernel_rt_sys_float_info_i(which);
}

/* sys.flags fields are all 0 (unsupported flags). */
int64_t pa_sys_flag_field(int64_t which) {
    (void)which;
    return 0;
}

static int64_t pa_recursion_limit = 1000;
int64_t pa_sys_getrecursionlimit(void) { return pa_recursion_limit; }
int64_t pa_sys_setrecursionlimit(int64_t n) {
    if (!kernel_rt_sys_recursion_limit_ok(n)) panic_c("recursion limit must be >= 1");
    int64_t old = pa_recursion_limit;
    pa_recursion_limit = n;
    return old;
}


/* Render decimal ints directly into a stack buffer + fwrite to avoid printf overhead. */
void pa_print_i64(int64_t v) {
    /* Normalize tagged int if present before typed printing. */
    if (pa_nanbox_int_tag && pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
    char buf[24];
    int64_t n = pa_i64_to_buf(buf, v);
    fwrite(buf, 1, (size_t)n, stdout);
}

/* Unsigned 64-bit print helper. */
void pa_print_u64(uint64_t v) {
    char buf[24];
    int64_t n = pa_u64_to_buf(buf, v);
    fwrite(buf, 1, (size_t)n, stdout);
}

void pa_print_f64(double v) {
    char buf[64];
    format_double(buf, sizeof buf, v);
    fputs(buf, stdout);
}

void pa_print_bool(int64_t v) { fputs(v ? "True" : "False", stdout); }

void pa_print_str(PyAdamasStr* s) { fwrite(s->data, 1, (size_t)s->len, stdout); }

// Bytes indexing returns an int in 0..255.
static int64_t pilot_local_pa_bytes_at(PyAdamasStr* s, int64_t i) {
    if (!s) return 0;
    if (i < 0) i += s->len;
    if (i < 0 || i >= s->len) pa_raise_c("IndexError", "bytes index out of range");
    return (unsigned char)s->data[i];
}

// Bytes repr: escape non-printables as \xNN; use double quotes only if content has ' and no ".
void pa_print_bytes(PyAdamasStr* s) {
    int has_s = 0, has_d = 0;
    for (int64_t i = 0; i < s->len; ++i) {
        if (s->data[i] == '\'') has_s = 1;
        if (s->data[i] == '"') has_d = 1;
    }
    int quote = (int)kernel_rt_print_bytes_quote(has_s, has_d);
    putchar('b');
    putchar(quote);
    for (int64_t i = 0; i < s->len; ++i) {
        int c = (int)(unsigned char)s->data[i];
        int act = (int)kernel_rt_print_bytes_action(c, quote);
        if (act == 1) {
            putchar('\\');
            putchar(quote);
        } else if (act == 2) {
            fputs("\\\\", stdout);
        } else if (act == 3) {
            fputs("\\n", stdout);
        } else if (act == 4) {
            fputs("\\r", stdout);
        } else if (act == 5) {
            fputs("\\t", stdout);
        } else if (act == 0) {
            putchar(c);
        } else {
            printf("\\x%02x", (unsigned)c);
        }
    }
    putchar(quote);
}

void pa_print_none(void) { fputs("None", stdout); }

void pa_print_sep(void) { fputc(' ', stdout); }

void pa_print_flush(void) { fflush(stdout); }
void pa_print_end(void) {
    fputc('\n', stdout);
    /* Flush line immediately so concurrent/exit output does not leave partial lines. */
    if (pa_mt_concurrent_mode()) fflush(stdout);
}

void pa_panic(PyAdamasStr* msg) {
    pa_raise_c("RuntimeError", msg->data);
}

void pa_panic_div0(void) {
    pa_raise_c("ZeroDivisionError", "integer division or modulo by zero");
}

void pa_panic_overflow(void) {
    pa_raise_c("OverflowError", "integer division result too large for int64");
}


/* Domain check slow path for int(float) when cvttsd2siq returns INT64_MIN sentinel
   (valid -2^63 is already filtered out): NaN -> ValueError, +-inf/overflow -> OverflowError. */
static void pilot_local_pa_int_from_f64_check(double v) {
    if (isnan(v)) pa_raise_c("ValueError", "cannot convert float NaN to integer");
    if (isinf(v)) pa_raise_c("OverflowError", "cannot convert float infinity to integer");
    pa_raise_c("OverflowError", "integer conversion overflow: value out of int64 range");
}

static int64_t pilot_local_pa_pow_i64(int64_t base, int64_t exp) {
    if (exp < 0) return 0;
    uint64_t r = 1, factor = (uint64_t)base;
    while (exp > 0) {
        if (exp & 1) r *= factor;
        factor *= factor;
        exp >>= 1;
    }
    return (int64_t)r;
}

/* Wrapping abs(int), matching two's-complement integer arithmetic. */
static int64_t pilot_local_pa_abs_i64(int64_t v) { return v < 0 ? (int64_t)(0ULL - (uint64_t)v) : v; }

MARK(pa_panic);
MARK(pa_panic_div0);
MARK(pa_panic_overflow);
MARK(pa_print_bool);
MARK(pa_print_bytes);
MARK(pa_print_end);
MARK(pa_print_f64);
MARK(pa_print_flush);
MARK(pa_print_i64);
MARK(pa_print_none);
MARK(pa_print_sep);
MARK(pa_print_str);
MARK(pa_print_u64);
MARK(pa_sys_argv);
MARK(pa_sys_argv_shutdown);
MARK(pa_sys_executable);
MARK(pa_sys_exit);
MARK(pa_sys_exit_str);
MARK(pa_sys_flag_field);
MARK(pa_sys_float_info_f);
MARK(pa_sys_float_info_i);
MARK(pa_sys_getrecursionlimit);
MARK(pa_sys_set_args);
MARK(pa_sys_setrecursionlimit);
