// runtime/win_min/rt_win_min.c —— Win64 最小运行期（0.739，hello-world 级）
//
// 目标：让 `--target=win64` 产出的 COFF 对象能用 mingw 链接成 .exe，并在
// Windows/Wine 上跑通 hello-world 级程序（print(str/int/bool/None)、静态字符串、
// 空 RC/GC 生命周期）。这是 Windows 运行期移植的第一块，不是完整运行时：
// 容器/异常/格式化/生成器等仍走 POSIX 运行时（未移植）。
//
// 与主运行时的契约（必须逐位一致，否则 header/payload 错位）：
//   * PyAdamasRc 32 字节：next/prev(0/8)、rc u32(+16)、size u32(+20)、
//     kind u8(+24)、marked u8(+25)、pad u16(+26)、young u32(+28)；
//   * PyAdamasStr 40 字节：pub(+0)、len(+8)、hash(+16)、data(+24)、chash(+32)，
//     对象指针 = RC 头 + 32；
//   * 静态字面量 rc = 0x80000000（永生），kind=STR(0)、marked=UNTRACKED(2)。
#include <fcntl.h>
#include <io.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// 构造期把 stdout/stderr 切二进制模式：Windows CRT 文本模式会把 \n 写成
// \r\n，生成代码按字节输出，必须切掉才能与 Linux 输出逐字节一致。
__attribute__((constructor)) static void win_min_console_binary(void) {
    _setmode(_fileno(stdout), _O_BINARY);
    _setmode(_fileno(stderr), _O_BINARY);
}

#define PA_RC_IMMORTAL ((uint32_t)0x80000000u)
#define PA_RC_KIND_STR 0u
#define PA_RC_UNTRACKED 2u

typedef struct PaRcMin {
    struct PaRcMin* next;
    struct PaRcMin* prev;
    uint32_t rc;
    uint32_t size;
    uint8_t kind;
    uint8_t marked;
    uint16_t pad;
    uint32_t young;
} PaRcMin;

typedef struct PaStrMin {
    int64_t pub;
    int64_t len;
    int64_t hash;
    const char* data;
    int64_t chash;
} PaStrMin;
typedef PaStrMin PyAdamasStrMin;

typedef char pa_rc_size_check[(sizeof(PaRcMin) == 32) ? 1 : -1];
typedef char pa_str_size_check[(sizeof(PaStrMin) == 40) ? 1 : -1];

/* ── 输出 ─────────────────────────────────────────────────────── */

void pa_print_str(PaStrMin* s) {
    if (!s) return;
    fwrite(s->data, 1, (size_t)s->len, stdout);
}

void pa_print_i64(int64_t v) { printf("%lld", (long long)v); }

void pa_print_bool(int64_t v) { fputs(v ? "True" : "False", stdout); }

void pa_print_none(void) { fputs("None", stdout); }

void pa_print_sep(void) { fputc(' ', stdout); }

void pa_print_end(void) { fputc('\n', stdout); }

/* CPython repr 近似：在 1..17 位有效数字里找能从 strtod 精确还原的最短形式。
   与 CPython 的浮点 repr 对绝大多数值一致（Gay 短表示）；整数形态补 ".0"。 */
static void fmt_f64_repr(double v, char* out, size_t cap) {
    if (v != v) { strncpy(out, "nan", cap); return; }
    if (v > 1.7976931348623157e308) { strncpy(out, "inf", cap); return; }
    if (v < -1.7976931348623157e308) { strncpy(out, "-inf", cap); return; }
    for (int prec = 1; prec <= 17; ++prec) {
        snprintf(out, cap, "%.*g", prec, v);
        char* end = NULL;
        double back = strtod(out, &end);
        if (end && *end == '\0' && memcmp(&back, &v, sizeof v) == 0) break;
    }
    /* 整数形态没有 '.'/'e' 时补 ".0"（CPython: 7.0 而不是 7） */
    if (!strchr(out, '.') && !strchr(out, 'e') && !strchr(out, 'E') && !strchr(out, 'n') &&
        !strchr(out, 'i')) {
        size_t n = strlen(out);
        if (n + 3 <= cap) { out[n] = '.'; out[n + 1] = '0'; out[n + 2] = '\0'; }
    }
}

void pa_print_f64(double v) {
    char buf[64];
    fmt_f64_repr(v, buf, sizeof buf);
    fputs(buf, stdout);
}

/* ── 静态字符串表（生成代码在 main 序言调用一次） ─────────────── */

typedef struct {
    PaRcMin h;
    PaStrMin s;
    char c[8];
} PaStaticStrMin;

static PaStaticStrMin char_tab[256];
static PaStaticStrMin kw_true_s, kw_false_s, kw_none_s;
PaStrMin* pa_char_tab[256];

static void static_str_init(PaStaticStrMin* e, const char* p, int64_t n, int64_t pub) {
    memset(e, 0, sizeof *e);
    e->h.rc = PA_RC_IMMORTAL;
    e->h.kind = (uint8_t)PA_RC_KIND_STR;
    e->h.marked = PA_RC_UNTRACKED;
    e->s.pub = pub;
    e->s.len = n;
    memcpy(e->c, p, (size_t)n);
    e->c[n] = '\0';
    e->s.data = e->c;
}

void pa_static_strs_init(void) {
    static int ready;
    if (ready) return;
    ready = 1;
    for (int i = 0; i < 256; ++i) {
        char ch = (char)i;
        static_str_init(&char_tab[i], &ch, 1, i < 0x80 ? 1 : 0);
        pa_char_tab[i] = &char_tab[i].s;
    }
    static_str_init(&kw_true_s, "True", 4, 4);
    static_str_init(&kw_false_s, "False", 5, 5);
    static_str_init(&kw_none_s, "None", 4, 4);
}

void pa_register_literals(void** objs, int64_t n) { (void)objs; (void)n; }

/* ── RC / GC 生命周期（最小实现：静态对象不动，堆对象暂时不回收） ── */

int pa_gc_phase_fast = 0;
/* 生成代码的向量化派发字节；最小运行期不做 AVX-512 路径，保守 0。 */
int pa_cpu_avx512 = 0;
int pa_cpu_avx2 = 0;
int pa_rc_stats_on_fast = 0;
int64_t temp_len = 0;
int64_t temp_cap = 0;
void** temp_stack = NULL;

void pa_gc_init(void** roots, int64_t n_roots, void* stack_top) {
    (void)roots; (void)n_roots; (void)stack_top;
}

void pa_gc_shutdown(void) {}

void pa_rc_stats_init(void) {}

void pa_rc_shutdown(void) {}

void pa_disable_unknown_index(void) {}

void pa_debug_register(const void* table) { (void)table; }

void pa_vt_shutdown(void) {}

void pa_sys_set_args(int64_t argc, char** argv) { (void)argc; (void)argv; }

void pa_rc_inc_slow(void* p) {
    if (!p) return;
    PaRcMin* h = (PaRcMin*)p - 1;
    if (h->rc == PA_RC_IMMORTAL) return;
    ++h->rc;
}


void* pa_rc_temp(void* p) { return p; }

void pa_rc_cleanup(int64_t mark) { (void)mark; }

/* ── 堆字符串与格式化（01_basics 级：f-string / 拼接 / int 格式化） ── */

static PaStrMin* min_str_new(const char* p, int64_t n, int64_t pub) {
    size_t total = sizeof(PaRcMin) + sizeof(PaStrMin) + (size_t)n + 1;
    PaRcMin* h = (PaRcMin*)malloc(total);
    if (!h) { fputs("out of memory\n", stderr); exit(1); }
    h->next = NULL;
    h->prev = NULL;
    h->rc = 1;
    h->size = (uint32_t)total;
    h->kind = (uint8_t)PA_RC_KIND_STR;
    h->marked = 0;
    h->pad = 0;
    h->young = 0;
    PaStrMin* s = (PaStrMin*)(h + 1);
    char* data = (char*)(s + 1);
    if (n > 0 && p) memcpy(data, p, (size_t)n);
    data[n] = '\0';
    s->pub = pub;
    s->len = n;
    s->hash = 0;
    s->data = data;
    s->chash = 0;
    return s;
}

void pa_rc_dec_slow(void* p) {
    if (!p) return;
    PaRcMin* h = (PaRcMin*)p - 1;
    if (h->rc == PA_RC_IMMORTAL) return;
    if (h->rc > 0) {
        --h->rc;
        if (h->rc == 0) free(h);
    }
}

int64_t pa_pow_i64(int64_t base, int64_t exp) {
    if (exp < 0) return 0;
    int64_t r = 1;
    while (exp > 0) {
        if (exp & 1) r *= base;
        base *= base;
        exp >>= 1;
    }
    return r;
}

PyAdamasStrMin* pa_str_concat(PyAdamasStrMin* a, PyAdamasStrMin* b) {
    int64_t n = a->len + b->len;
    PaStrMin* s = min_str_new(NULL, n, a->pub + b->pub);
    char* dst = (char*)s->data;
    memcpy(dst, a->data, (size_t)a->len);
    memcpy(dst + a->len, b->data, (size_t)b->len);
    dst[n] = '\0';
    return (PyAdamasStrMin*)s;
}

PyAdamasStrMin* pa_fmt_i64(int64_t v, PyAdamasStrMin* spec) {
    (void)spec;
    char buf[32];
    int n = snprintf(buf, sizeof buf, "%lld", (long long)v);
    return (PyAdamasStrMin*)min_str_new(buf, (int64_t)n, (int64_t)n);
}

PyAdamasStrMin* pa_fmt_str(PyAdamasStrMin* v, PyAdamasStrMin* spec) {
    (void)spec;
    if (!v) return (PyAdamasStrMin*)min_str_new("None", 4, 4);
    return (PyAdamasStrMin*)min_str_new(v->data, v->len, v->pub);
}

int pa_diag_rc_on = 0;

/* ── str(x) 转换（03_functions 级） ───────────────────────────── */

PyAdamasStrMin* pa_str_from_i64(int64_t v) {
    char buf[32];
    int n = snprintf(buf, sizeof buf, "%lld", (long long)v);
    return (PyAdamasStrMin*)min_str_new(buf, (int64_t)n, (int64_t)n);
}

PyAdamasStrMin* pa_str_concat_i64(PyAdamasStrMin* a, int64_t v) {
    return pa_str_concat(a, pa_str_from_i64(v));
}

PyAdamasStrMin* pa_str_from_f64(double v) {
    char buf[64];
    fmt_f64_repr(v, buf, sizeof buf);
    int64_t n = (int64_t)strlen(buf);
    return (PyAdamasStrMin*)min_str_new(buf, n, n);
}

PyAdamasStrMin* pa_str_from_bool(int64_t v) {
    return v ? (PyAdamasStrMin*)min_str_new("True", 4, 4)
             : (PyAdamasStrMin*)min_str_new("False", 5, 5);
}

PyAdamasStrMin* pa_str_from_none(void) {
    return (PyAdamasStrMin*)min_str_new("None", 4, 4);
}

/* 字符串相等：先比指针（静态驻留/同一对象），再比长度与字节。 */
int64_t pa_str_eq(PyAdamasStrMin* a, PyAdamasStrMin* b) {
    if (a == b) return 1;
    if (!a || !b) return 0;
    if (a->len != b->len) return 0;
    if (a->len == 0) return 1;
    return memcmp(a->data, b->data, (size_t)a->len) == 0 ? 1 : 0;
}

/* ── 帧链头与字符串方法（05_strings / 06_operators 级） ─────────── */

void* pa_frame_top = NULL;

static int64_t utf8_cp_len(unsigned char c) {
    if (c < 0x80) return 1;
    if ((c & 0xE0) == 0xC0) return 2;
    if ((c & 0xF0) == 0xE0) return 3;
    if ((c & 0xF8) == 0xF0) return 4;
    return 1;
}

PyAdamasStrMin* pa_str_char_at(PyAdamasStrMin* s, int64_t i) {
    if (i < 0) i += s->pub;
    if (i < 0 || i >= s->pub) {
        fputs("IndexError: string index out of range\n", stderr);
        exit(1);
    }
    const unsigned char* p = (const unsigned char*)s->data;
    int64_t cp = 0, off = 0;
    while ((int64_t)cp < i) {
        int64_t n = utf8_cp_len(p[off]);
        off += n;
        ++cp;
    }
    int64_t n = utf8_cp_len(p[off]);
    if (n == 1) return (PyAdamasStrMin*)pa_char_tab[p[off]];
    return (PyAdamasStrMin*)min_str_new((const char*)p + off, n, 1);
}

/* UTF-8 字节序与码点序一致，直接按字节比较即可。 */
int64_t pa_str_cmp(PyAdamasStrMin* a, PyAdamasStrMin* b) {
    if (a == b) return 0;
    int64_t n = a->len < b->len ? a->len : b->len;
    int c = memcmp(a->data, b->data, (size_t)n);
    if (c != 0) return c < 0 ? -1 : 1;
    if (a->len == b->len) return 0;
    return a->len < b->len ? -1 : 1;
}

_Noreturn void pa_panic_div0(void) {
    fputs("ZeroDivisionError: division by zero\n", stderr);
    exit(1);
}

_Noreturn void pa_panic_overflow(void) {
    fputs("OverflowError: integer overflow\n", stderr);
    exit(1);
}

typedef struct { int64_t cp; int64_t off; } PaStrCursorMin;

PyAdamasStrMin* pa_str_char_at_cursor(PyAdamasStrMin* s, int64_t i, PaStrCursorMin* cur) {
    if (i < 0) i += s->pub;
    if (i < 0 || i >= s->pub) {
        fputs("IndexError: string index out of range\n", stderr);
        exit(1);
    }
    const unsigned char* p = (const unsigned char*)s->data;
    int64_t cp = 0, off = 0;
    while (cp < i) { off += utf8_cp_len(p[off]); ++cp; }
    int64_t n = utf8_cp_len(p[off]);
    if (cur) { cur->cp = i; cur->off = off + n; }
    if (n == 1) return (PyAdamasStrMin*)pa_char_tab[p[off]];
    return (PyAdamasStrMin*)min_str_new((const char*)p + off, n, 1);
}

PyAdamasStrMin* pa_fmt_f64(double v, PyAdamasStrMin* spec) {
    (void)spec;
    char buf[64];
    fmt_f64_repr(v, buf, sizeof buf);
    int64_t n = (int64_t)strlen(buf);
    return (PyAdamasStrMin*)min_str_new(buf, n, n);
}

/* ── 最小 list（07_coerce 级：字面量/索引/赋值；元素位模式按 8 字节存）── */

typedef struct {
    int64_t len;
    int64_t cap;
    int64_t* data;
    int64_t elem_kind;
    uint64_t* heap_bits;
    int64_t bits_cap;
} PaListMin;

static PaListMin* list_new_min(int64_t cap, int64_t kind) {
    if (cap < 0) cap = 0;
    size_t total = sizeof(PaRcMin) + sizeof(PaListMin);
    PaRcMin* h = (PaRcMin*)malloc(total);
    if (!h) { fputs("out of memory\n", stderr); exit(1); }
    h->next = NULL; h->prev = NULL; h->rc = 1;
    h->size = (uint32_t)total; h->kind = 1; /* PYADAMAS_RC_LIST */
    h->marked = 0; h->pad = 0; h->young = 0;
    PaListMin* l = (PaListMin*)(h + 1);
    int64_t c = cap < 4 ? 4 : cap;
    l->len = 0; l->cap = c;
    l->data = (int64_t*)malloc((size_t)c * 8);
    if (!l->data) { fputs("out of memory\n", stderr); exit(1); }
    l->elem_kind = kind; l->heap_bits = NULL; l->bits_cap = 0;
    return l;
}

__declspec(dllexport) PaListMin* pa_list_new(int64_t cap, int64_t elem_kind) {
    return list_new_min(cap, elem_kind);
}

__declspec(dllexport) void pa_list_append(PaListMin* l, int64_t v, int64_t heap) {
    (void)heap;
    if (l->len == l->cap) {
        int64_t nc = l->cap * 2;
        int64_t* nd = (int64_t*)realloc(l->data, (size_t)nc * 8);
        if (!nd) { fputs("out of memory\n", stderr); exit(1); }
        l->data = nd; l->cap = nc;
    }
    l->data[l->len++] = v;
}

__declspec(dllexport) int64_t pa_list_get(PaListMin* l, int64_t i) {
    if (i < 0) i += l->len;
    if (i < 0 || i >= l->len) { fputs("IndexError: list index out of range\n", stderr); exit(1); }
    return l->data[i];
}

__declspec(dllexport) void pa_list_set(PaListMin* l, int64_t i, int64_t v, int64_t heap) {
    (void)heap;
    if (i < 0) i += l->len;
    if (i < 0 || i >= l->len) { fputs("IndexError: list assignment index out of range\n", stderr); exit(1); }
    l->data[i] = v;
}

/* Private string vectors use the standard list layout in win_min. */
__declspec(dllexport) int64_t pa_strvec_get(PaListMin* l, int64_t i) { return pa_list_get(l,i); }
__declspec(dllexport) int64_t pa_strvec_snapshot(PaListMin* l, int64_t i) { return pa_list_get(l,i); }
__declspec(dllexport) void pa_strvec_set(PaListMin* l, int64_t i, int64_t v) { pa_list_set(l,i,v,1); }
__declspec(dllexport) void pa_strvec_append(PaListMin* l, int64_t v, int64_t k) { pa_list_append(l,v,k); }

__declspec(dllexport) void pa_list_set_len(PaListMin* l, int64_t n) {
    if (n >= 0 && n <= l->len) l->len = n;
}
