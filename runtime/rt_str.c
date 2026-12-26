// rt_str.c —— 字符串与字符串方法
#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE 1 /* memmem */
#endif
#include "rt_internal.h"

/* ── 短串内联拷贝 / 比较 ────────────────────────────────────────
   字符串方法里最常见的形态是「对每个元素做一次 memcpy/memcmp」——
   join、逐字符比较、startswith、find 都是。元素长度分布极偏：
   拼接单字符、跟字面量比单字符，n 几乎总是 <= 8。

   这种情形走 PLT 调 libc 的固定成本（保存被调用者寄存器 + IFUNC 跳板 +
   长度分派）比真正的搬运贵一个数量级。实测 str_build：
   8.8% 的采样落在 __memmove_evex_unaligned_erms 上，其中**绝大多数是
   n == 0 的空分隔符拷贝**和 n == 1 的单字符拷贝 —— 每次都在付跳板钱。
   5.1% 落在 __memcmp_evex_movbe 上，全是 1 字节比较。

   这里给 n <= 8 的内联路径：小 n 用定长循环，gcc 展开成几条 mov，
   比 PLT 调用便宜；n > 8 才回落到 libc（长串上 libc 的向量化仍然是
   最优的，不能为了短串牺牲长串）。 */
static inline void sm_copy_bytes(char* dst, const char* src, int64_t n) {
    if (n <= 0) return;
    if (n <= 8) {
        for (int64_t i = 0; i < n; ++i) dst[i] = src[i];
        return;
    }
    memcpy(dst, src, (size_t)n);
}

static inline int sm_bytes_eq(const char* a, const char* b, int64_t n) {
    if (n <= 0) return 1;
    if (n <= 8) {
        for (int64_t i = 0; i < n; ++i)
            if (a[i] != b[i]) return 0;
        return 1;
    }
    return memcmp(a, b, (size_t)n) == 0;
}

/* 返回 -1 / 0 / +1（调用方只判符号，不必是 memcmp 的原始差值）。 */
static inline int sm_bytes_cmp(const char* a, const char* b, int64_t n) {
    if (n <= 0) return 0;
    if (n <= 8) {
        for (int64_t i = 0; i < n; ++i) {
            unsigned char x = (unsigned char)a[i], y = (unsigned char)b[i];
            if (x != y) return x < y ? -1 : 1;
        }
        return 0;
    }
    return memcmp(a, b, (size_t)n);
}

/* 元组的 repr：CPython 打印 (1, 2)，单元素带尾逗号 (1,)。
   元素按静态类型渲染：kind 0 int / 1 float / 2 str / 3 bool / 4 None。
   长度事先不知道，用可增长缓冲区拼。 */
static void tuple_buf_put(char** buf, size_t* cap, size_t* len, const char* p, size_t n) {
    if (*len + n + 1 > *cap) {
        size_t nc = *cap ? *cap : 64;
        while (*len + n + 1 > nc) nc *= 2;
        char* nb = (char*)realloc(*buf, nc);
        if (!nb) panic_c("out of memory");
        *buf = nb;
        *cap = nc;
    }
    memcpy(*buf + *len, p, n);
    *len += n;
    (*buf)[*len] = 0;
}

/* ── unknown 值的通用 repr（异形容器打印用）──────────────────────
   unknown 里分不开 int/float，只能按堆探针分派：堆对象按真实种类递归
   （str 带引号、list/dict 递归），非堆值一律按 int。这是 0.317 记录过的
   固有边界（没有运行期类型标签）；对常见的「int/str 混合」已足够。 */
typedef struct {
    char* p;
    size_t n, cap;
} AnyReprBuf;

static void ar_put(AnyReprBuf* b, const char* p, size_t n) {
    if (b->n + n + 1 > b->cap) {
        size_t cap = b->cap ? b->cap : 64;
        while (b->n + n + 1 > cap) cap *= 2;
        char* q = (char*)realloc(b->p, cap);
        if (!q) panic_c("out of memory");
        b->p = q;
        b->cap = cap;
    }
    memcpy(b->p + b->n, p, n);
    b->n += n;
    b->p[b->n] = 0;
}

static void ar_cstr(AnyReprBuf* b, const char* s) { ar_put(b, s, strlen(s)); }

static void repr_any_into(AnyReprBuf* b, int64_t v);
static void repr_any_bytes_into(AnyReprBuf* b, PyAdamasStr* s);

/* dict 的 unknown repr：{key: value, ...}。键值都可能又是容器。 */
static void repr_any_dict_into(AnyReprBuf* b, PyAdamasDict* d) {
    ar_cstr(b, "{");
    for (int64_t i = 0; i < d->len; ++i) {
        if (i) ar_cstr(b, ", ");
        repr_any_into(b, pa_dict_key_at(d, i));
        ar_cstr(b, ": ");
        repr_any_into(b, pa_dict_val_at(d, i));
    }
    ar_cstr(b, "}");
}

static void repr_any_into(AnyReprBuf* b, int64_t v) {
    if (pa_nanbox_on) {
        const uint64_t t = (uint64_t)v >> 48;
        if (t == PA_NANBOX_INT_TAG) {
            PyAdamasStr* s = pa_str_from_i64(pa_nanbox_untag_int(v));
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        if (t == PA_NANBOX_PTR_TAG) {
            v = pa_nanbox_untag_ptr(v);
        } else if (t == PA_NANBOX_IMM_TAG) {
            const int64_t p = pa_nanbox_imm_payload(v);
            PyAdamasStr* s = p == 0 ? pa_str_from_none() : pa_str_from_bool(p == 2 ? 1 : 0);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
    }
    if (!pa_unknown_is_heap(v)) {
        PyAdamasStr* s = pa_str_from_i64(v);
        ar_put(b, s->data, (size_t)s->len);
        pa_rc_dec(s);
        return;
    }
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    switch (h->kind) {
        case PYADAMAS_RC_STR: {
            PyAdamasStr* s = pa_repr_str((PyAdamasStr*)(uintptr_t)v);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        case PYADAMAS_RC_BIGINT: {
            PyAdamasStr* s = pa_big_str((PyAdamasBig*)(uintptr_t)v);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        case PYADAMAS_RC_LIST: {
            PyAdamasList* l = (PyAdamasList*)(uintptr_t)v;
            ar_cstr(b, "[");
            /* 0.903（A1）：elem_kind == 4 表示元素全是 float（非堆 double
               位模式）。动态域没有逐元素类型标签，容器头是唯一可用的类型
               信息；不按 double 格式化就会把 64 位位模式打成整数。 */
            if (l->elem_kind == 4) {
                for (int64_t i = 0; i < l->len; ++i) {
                    if (i) ar_cstr(b, ", ");
                    double d;
                    memcpy(&d, &l->data[i], sizeof d);
                    char tmp[64];
                    format_double(tmp, sizeof tmp, d);
                    ar_cstr(b, tmp);
                }
            } else {
                for (int64_t i = 0; i < l->len; ++i) {
                    if (i) ar_cstr(b, ", ");
                    repr_any_into(b, l->data[i]);
                }
            }
            ar_cstr(b, "]");
            return;
        }
        case PYADAMAS_RC_DICT:
            repr_any_dict_into(b, (PyAdamasDict*)(uintptr_t)v);
            return;
        case PYADAMAS_RC_CPYFLOAT: {
            double d;
            memcpy(&d, (void*)(uintptr_t)v, sizeof d);
            char tmp[64];
            format_double(tmp, sizeof tmp, d);
            ar_cstr(b, tmp);
            return;
        }
        /* 动态 JSON 的 null/bool 盒：repr 按 Python 值语义印（None/True/False），
           和裸 unknown 域里 None/bool 退化成 int 的旧边界不同 —— 它们有盒，
           能精确还原。 */
        case PYADAMAS_RC_JSONNULL:
            ar_cstr(b, "None");
            return;
        case PYADAMAS_RC_JSONBOOL:
            ar_cstr(b, *(int64_t*)(uintptr_t)v ? "True" : "False");
            return;
        case PYADAMAS_RC_ANYINT: {
            PyAdamasStr* s = pa_str_from_i64(*(int64_t*)(uintptr_t)v);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        /* BUG-3：类实例（异构容器里的元素）。以前落到 default 按机器字印
           指针 —— 调试时看到一串数字。这里按 repr 语义调用户实现的
           __repr__；没有实现退回 <Name object>（与静态路径同形）。 */
        case PYADAMAS_RC_INSTANCE: {
            PyAdamasStr* s = pa_instance_str((void*)(uintptr_t)v, 1);
            if (!s) s = pa_instance_default_str((void*)(uintptr_t)v);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        default: {
            /* P4（lang_gaps）：类对象（异常类当值）→ <class '...'>。
               门控关时类对象值不存在，探针不会命中魔数。 */
            if (pa_is_class_obj((void*)(uintptr_t)v)) {
                PyAdamasStr* s = pa_class_repr((void*)(uintptr_t)v);
                ar_put(b, s->data, (size_t)s->len);
                pa_rc_dec(s);
                return;
            }
            /* P4 块3（lang_gaps 门控开）：异常值过 unknown 的 repr →
               CPython 口径 Name('arg', ...)。门控关逐字旧样（印机器字）。 */
            if (pa_lang_gaps_rt && h->kind == PYADAMAS_RC_OBJ_EXCVALUE &&
                ((PyAdamasExcValue*)(uintptr_t)v)->magic == PYADAMAS_EXCVAL_MAGIC) {
                PyAdamasExcValue* ev = (PyAdamasExcValue*)(uintptr_t)v;
                ar_cstr(b, ev->type);
                ar_cstr(b, "(");
                int64_t n = ev->args ? ev->args->len : 0;
                /* 单空串 args 按无参印（raise E() 的 pa 表示是空消息串，
                   与 CPython 无参构造同形；E("") 的 repr 差异文档化）。 */
                if (n == 1) {
                    PyAdamasStr* a0 = (PyAdamasStr*)(uintptr_t)ev->args->data[0];
                    if (a0 && a0->len == 0) n = 0;
                }
                for (int64_t i = 0; i < n; ++i) {
                    if (i) ar_cstr(b, ", ");
                    PyAdamasStr* a = (PyAdamasStr*)(uintptr_t)ev->args->data[i];
                    PyAdamasStr* r = pa_repr_str(a);
                    ar_put(b, r->data, (size_t)r->len);
                    pa_rc_dec(r);
                }
                ar_cstr(b, ")");
                return;
            }
            PyAdamasStr* s = pa_str_from_i64(v);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
    }
}

PyAdamasStr* pa_repr_any(int64_t v) {
    AnyReprBuf b = {NULL, 0, 0};
    ar_cstr(&b, "");
    repr_any_into(&b, v);
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    return out;
}

/* P4 块4（lang_gaps）：静态 bytes 的 repr。bytes/str 同运行期表示（无标志
   位），探针口径分不出，静态已知是 bytes 时走这里（b'...' + \xNN 转义，
   CPython 口径；与带 tag 路径的 repr_any_bytes_into 同一实现）。 */
PyAdamasStr* pa_repr_bytes(void* s) {
    AnyReprBuf b = {NULL, 0, 0};
    repr_any_bytes_into(&b, (PyAdamasStr*)s);
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    return out;
}

/* P4 块4（lang_gaps）：静态 set 的 repr。set 的运行期表示是 dict（值恒 0），
   探针口径（repr_any_into）分不出 set 与 {k: 0} 字典，会印成 {1: 0, ...}；
   静态类型已知是 set 时走这里：按键迭代、元素按 unknown 探针 repr，
   空集印 set()（CPython 口径）。元素是嵌套 set 时仍按字典印（探针边界，
   与 P2 容器元素无 tag 口径一致）。 */
PyAdamasStr* pa_repr_set(void* s) {
    AnyReprBuf b = {NULL, 0, 0};
    PyAdamasDict* d = (PyAdamasDict*)s;
    if (!d || d->len == 0) {
        ar_cstr(&b, "set()");
    } else {
        ar_cstr(&b, "{");
        for (int64_t i = 0; i < d->len; ++i) {
            if (i) ar_cstr(&b, ", ");
            repr_any_into(&b, pa_dict_key_at(d, i));
        }
        ar_cstr(&b, "}");
    }
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    return out;
}


/* ══════════════════════════════════════════════════════════════════
 P2（0.340）：带 tag 的 unknown repr（docs/numeric-types-design.md §2）
   与 repr_any_into 的探针路径并存：有精确 tag 时按 tag 分派（None/True/
   False/bytes/tuple/set/类对象都能印对），UNK 仍回退旧探针路径。
   嵌套元素没有 tag 来源（容器只存 8B 值），仍按探针口径 —— 文档化边界。
   ══════════════════════════════════════════════════════════════════ */

/* bytes 的 repr：CPython 口径 b'...'（可打印 ASCII 原样，\t\n\r 用转义，
   单引号/反斜杠转义，其余字节 \xNN）。 */
static void repr_any_bytes_into(AnyReprBuf* b, PyAdamasStr* s) {
    /* CPython 的定界符选择：内容含单引号且不含双引号时用双引号，否则用
       单引号（内部单引号转义）。 */
    const unsigned char* p = (const unsigned char*)s->data;
    int has_single = 0, has_double = 0;
    for (int64_t i = 0; i < s->len; ++i) {
        if (p[i] == '\'') has_single = 1;
        else if (p[i] == '"') has_double = 1;
    }
    const char quote = (has_single && !has_double) ? '"' : '\'';
    ar_cstr(b, "b");
    ar_put(b, &quote, 1);
    for (int64_t i = 0; i < s->len; ++i) {
        unsigned char c = p[i];
        if (c == '\\') { ar_cstr(b, "\\\\"); continue; }
        if (c == (unsigned char)quote) {
            ar_cstr(b, quote == '"' ? "\\\"" : "\\'");
            continue;
        }
        if (c == '\t') { ar_cstr(b, "\\t"); continue; }
        if (c == '\n') { ar_cstr(b, "\\n"); continue; }
        if (c == '\r') { ar_cstr(b, "\\r"); continue; }
        if (c >= 0x20 && c < 0x7f) { ar_put(b, (const char*)&p[i], 1); continue; }
        char tmp[8];
        snprintf(tmp, sizeof tmp, "\\x%02x", (unsigned)c);
        ar_cstr(b, tmp);
    }
    ar_put(b, &quote, 1);
}

/* tuple 的 repr：与 pa_repr_tuple 同口径（单元素带尾逗号），元素按未知
   值探针渲染（容器里没有逐元素 tag）。 */
static void repr_any_tuple_into(AnyReprBuf* b, PyAdamasList* t) {
    ar_cstr(b, "(");
    for (int64_t i = 0; i < t->len; ++i) {
        if (i) ar_cstr(b, ", ");
        repr_any_into(b, t->data[i]);
    }
    if (t->len == 1) ar_cstr(b, ",");
    ar_cstr(b, ")");
}

/* set 的 repr：set 复用 dict（值恒 0），按键迭代；空集是 "set()"。 */
static void repr_any_set_into(AnyReprBuf* b, PyAdamasDict* d) {
    if (d->len == 0) { ar_cstr(b, "set()"); return; }
    ar_cstr(b, "{");
    for (int64_t i = 0; i < d->len; ++i) {
        if (i) ar_cstr(b, ", ");
        repr_any_into(b, pa_dict_key_at(d, i));
    }
    ar_cstr(b, "}");
}

static void repr_any_tag_into(AnyReprBuf* b, int64_t v, int64_t tag) {
    if (pa_nanbox_int_tag && pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
    switch (tag) {
        case PA_TAG_NONE: ar_cstr(b, "None"); return;
        case PA_TAG_BOOL: ar_cstr(b, v ? "True" : "False"); return;
        case PA_TAG_INT: {
            PyAdamasStr* s = pa_str_from_i64(v);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        case PA_TAG_FRAW: {
            double d;
            memcpy(&d, &v, sizeof d);
            char tmp[64];
            format_double(tmp, sizeof tmp, d);
            ar_cstr(b, tmp);
            return;
        }
        case PA_TAG_FBOX: {
            double d;
            memcpy(&d, (void*)(uintptr_t)v, sizeof d);
            char tmp[64];
            format_double(tmp, sizeof tmp, d);
            ar_cstr(b, tmp);
            return;
        }
        case PA_TAG_STR: {
            PyAdamasStr* s = pa_repr_str((PyAdamasStr*)(uintptr_t)v);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        case PA_TAG_BYTES:
            repr_any_bytes_into(b, (PyAdamasStr*)(uintptr_t)v);
            return;
        case PA_TAG_TUPLE:
            repr_any_tuple_into(b, (PyAdamasList*)(uintptr_t)v);
            return;
        case PA_TAG_SET:
            repr_any_set_into(b, (PyAdamasDict*)(uintptr_t)v);
            return;
        case PA_TAG_CLASS: {
            PyAdamasStr* s = pa_class_repr((void*)(uintptr_t)v);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        default:
            /* HEAP / UNK：头 kind 分派（str 带引号、list/dict 递归、
               CPYFLOAT 按 double；其余按旧口径）。 */
            repr_any_into(b, v);
            return;
    }
}

PyAdamasStr* pa_repr_any_t(int64_t v, int64_t tag) {
    AnyReprBuf b = {NULL, 0, 0};
    ar_cstr(&b, "");
    repr_any_tag_into(&b, v, tag);
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    return out;
}

void pa_print_any_repr_t(int64_t v, int64_t tag) {
    PyAdamasStr* s = pa_repr_any_t(v, tag);
    pa_print_str(s);
    pa_rc_dec(s);
}
PyAdamasStr* pa_repr_dict_any(PyAdamasDict* d) {
    AnyReprBuf b = {NULL, 0, 0};
    ar_cstr(&b, "");
    repr_any_dict_into(&b, d);
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    return out;
}

PyAdamasStr* pa_repr_tuple(PyAdamasList* t, int64_t kind) {
    size_t cap = 64, len = 0;
    char* buf = (char*)malloc(cap);
    if (!buf) panic_c("out of memory");
    buf[0] = 0;
    tuple_buf_put(&buf, &cap, &len, "(", 1);
    for (int64_t i = 0; i < t->len; ++i) {
        if (i) tuple_buf_put(&buf, &cap, &len, ", ", 2);
        int64_t v = t->data[i];
        PyAdamasStr* s;
        if (kind == 1) {
            double f;
            memcpy(&f, &v, sizeof f);
            s = pa_str_from_f64(f);
        } else if (kind == 2) {
            s = pa_repr_str((PyAdamasStr*)(uintptr_t)v);
        } else if (kind == 3) {
            s = pa_str_from_bool(v);
        } else if (kind == 4) {
            s = pa_str_from_none();
        } else {
            s = pa_str_from_i64(v);
        }
        tuple_buf_put(&buf, &cap, &len, s->data, (size_t)s->len);
        // **s 是这一轮新建的临时字符串，必须还掉。**
        //
        // exact-RC 模式下字符串是 untracked leaf：不进 GC 堆链，只能靠 RC
        // 精确释放。漏掉这一句在保守模式（有全局索引）下会被 GC 兜住，
        // 但 exact-RC 下直接泄漏 —— 实测 75_tuple_repr 漏 96 字节。
        pa_rc_dec(s);
    }
    if (t->len == 1) tuple_buf_put(&buf, &cap, &len, ",", 1);
    tuple_buf_put(&buf, &cap, &len, ")", 1);
    PyAdamasStr* out = str_new(buf, (int64_t)len);
    free(buf);
    return out;
}
/* 拼接结果的 chash 预算开关（入口序言按 PYADAMAS_STR_HASH_FUSE 初始化）。
   **默认关（opt-in）**：短结果（<=8 字节）在拷贝时顺带做一次 FNV+mix64
   把 chash 填好，对「拼接完立刻当字典键」的负载（wordfreq）省掉懒算的
   重扫 + 函数调用（实测 −1.3% Ir）；但对「拼接只为拼长串」的负载
   （log_parse）是纯浪费（实测 +0.5% Ir），所以默认关、=1 显式开。 */
int pa_env_str_fused = 0;

/* 融合拷贝+哈希（opt-in 专用）。noinline 是刻意的：默认路径的函数体要和
   基线一样瘦，否则多出来的寄存器保存/栈帧会反噬「拼接但不查字典」的负载
   （log_parse 实测 +0.8% Ir）。 */
static __attribute__((noinline)) PyAdamasStr* str_concat_fused(PyAdamasStr* s,
                                                               PyAdamasStr* a,
                                                               PyAdamasStr* b) {
    const int64_t alen = a->len, blen = b->len;
    const int64_t n = alen + blen;
    const char* ad = a->data;
    const char* bd = b->data;
    char* p = (char*)s->data;
    uint64_t h = 1469598103934665603ull;
    int64_t i = 0;
    for (; i < alen; ++i) {
        const unsigned char c = (unsigned char)ad[i];
        p[i] = (char)c;
        h = (h ^ c) * 1099511628211ull;
    }
    for (int64_t j = 0; j < blen; ++j, ++i) {
        const unsigned char c = (unsigned char)bd[j];
        p[i] = (char)c;
        h = (h ^ c) * 1099511628211ull;
    }
    p[n] = '\0';
    s->chash = pa_str_hash_final(h);
    s->pub = a->pub + b->pub;
    return s;
}

/* str 拼接：pub 直接相加（O(1) 计长），字节照旧整段拷贝。

   PYADAMAS_STR_HASH_FUSE=1（opt-in）时，短结果（<=8 字节）把字节拷贝和
   chash 计算融合成一遍：这类结果最常直接当字典键，懒算要再扫一遍字节并
   付一次函数调用（wordfreq 实测 −1.4% Ir）。默认关：拼接结果是否当键
   无法静态预知，「只为拼长串」的负载（log_parse / str_build）多付的哈希
   是纯浪费，所以默认走原来的两段 memcpy、chash 留 0 懒算。 */
PyAdamasStr* pa_str_concat(PyAdamasStr* a, PyAdamasStr* b) {
    const int64_t n = a->len + b->len;
    /* The tiny-copy path is independent of SSO capacity. Retain the
       opt-in fused hash path for 8-byte concatenations. */
    if (__builtin_expect(n < 8, 0)) {
        PyAdamasStr* ss = str_alloc_raw(n);
        char* sp = (char*)ss->data;
        const char* ad = a->data;
        const char* bd = b->data;
        int64_t k = 0;
        while (k < a->len) { sp[k] = ad[k]; ++k; }
        while (k < n) { sp[k] = bd[k - a->len]; ++k; }
        sp[n] = '\0';
        ss->pub = a->pub + b->pub;
        return ss;
    }
    PyAdamasStr* s = str_alloc_raw(n);
    if (__builtin_expect(pa_env_str_fused && n <= 8 && n > 0, 0))
        return str_concat_fused(s, a, b);
    char* p = (char*)s->data;
    memcpy(p, a->data, (size_t)a->len);
    memcpy(p + a->len, b->data, (size_t)b->len);
    return str_seal_n(s, a->pub + b->pub);
}

/* bytes 拼接：pub == len，字节语义不变。 */
PyAdamasStr* pa_bytes_concat(PyAdamasStr* a, PyAdamasStr* b) {
    PyAdamasStr* s = str_alloc_raw(a->len + b->len);
    char* p = (char*)s->data;
    memcpy(p, a->data, (size_t)a->len);
    memcpy(p + a->len, b->data, (size_t)b->len);
    return str_seal_n(s, a->len + b->len);
}

/* ── 非 ASCII 串的码点边界索引 ─────────────────────────────────────
   码点到字节偏移的索引按需分配；存储位置由 pa_str_index_slot 决定。

 背景：只有「全 ASCII」串能走 O(1) 下标；非 ASCII 串此前只有
   <= 64KB 的串能建整表，更大的串每次下标都从字节 0 重扫 -> O(n^2)
   （581KB 的 pydoc_data/topics.py 顺序扫一遍实测 244s 量级）。

   现在的做法：
     - 渐进建表：只填到**本次用到的码点**，容量按 2 倍增长（首块 32 条）；
       顺序遍历的总代价 O(n)，单次访问摊还 O(1)，而「只访问 s[0]」不会
       像整表方案那样先付 O(n)。
     - 条目是 int32 偏移（4 字节/码点，旧实现 8 字节）：581KB 文件约
       2.3MB 表。偏移超过 int32 的串（len > 2GB-8）不建条目，只用 hint。
     - 表满（STR_CP_INDEX_MAX_ENTRIES）/超长串时保留 hint：记录最近一次
       扫到的 (码点, 字节偏移)，之后的访问从最近的已知点续扫。顺序遍历
       仍是摊还 O(1)（每步只解一个码点），随机访问按距离线性 —— 不会比
       基线的「一律从 0 扫」差。
     - 与 str_cp_to_byte 原本的扫描语义逐字节一致（含非法 UTF-8 时
       seq_len 越过 len 的宽松兜底）：非法序列的剩余项统一停在末尾偏移。

   正确性/生命周期：表纯粹是缓存，内容不可变（字符串不可变；唯一的原地
   改写 pa_str_iadd_slot 会先还掉表再改内容）。RC/GC 的每个块释放路径
   （str_pool_put / gc_free_body / gc_free_body_fast_exit）都调
   str_cp_index_free。GC 不移动对象，指针可安全挂在 payload 里。

   开关：PYADAMAS_STR_CP_INDEX（默认开；=0 回退旧策略：只给 <=64KB 串建
   索引、条目上限 64K 码点）。失败一律降级为线性扫描（fail-closed）。 */
#define STR_CP_INDEX_INIT_CAP 32
/* 每条目 int32：1M 条 = 4MiB/串。超出后靠 hint 继续摊还 O(1) 顺序扫描。 */
#define STR_CP_INDEX_MAX_ENTRIES (1 << 20)
/* =0 回退模式的旧上限（与旧实现 STR_CP_INDEX_MAX 同口径：64KB 字节）。 */
#define STR_CP_INDEX_LEGACY_MAX (64 * 1024)
/* 反向 hint 只在「往回 <= 4096 个码点」时尝试（倒序/小步长反向遍历命中；
   大步跳回不值得逐码点倒扫，直接走正向锚点）。 */
#define STR_CP_INDEX_BACK_MAX 4096
/* int32 偏移的安全上界（扫描可能越过 len 最多 3 字节）。 */
#define STR_CP_INDEX_MAX_LEN ((int64_t)2147483647 - 8)

typedef struct {
    int64_t cap;      /* entries 已分配槽数 */
    int64_t count;    /* entries[0..count) 有效：码点 [0,count) 的起始字节偏移 */
    int64_t hint_cp;  /* 上次线性扫描到达的码点（<0 = 无） */
    int64_t hint_off; /* 该码点的起始字节偏移 */
    /* 索引推进（按 str_seq_len 走）与「pub = 非续字节数」的定义是否一致。
       合法 UTF-8 恒为 0；含非法序列时置 1（只影响能否复用增量数前缀的快路，
       见 cp_index_from；数值语义仍走原来的从头计数）。 */
    int64_t irregular;
    int32_t entries[];
} StrCpIndex;

/* -1 = 还没读过环境变量；0 = 关（旧 64K 策略）；1 = 开。 */
static int str_cp_index_mode = -1;

static int str_cp_index_on(void) {
    int v = str_cp_index_mode;
    if (__builtin_expect(v < 0, 0)) {
        const char* e = getenv("PYADAMAS_STR_CP_INDEX");
        v = (e && e[0] == '0' && e[1] == '\0') ? 0 : 1;
        str_cp_index_mode = v;
    }
    return v;
}

/* 取/建索引块并保证码点 cp 的条目已填（cp 由调用方夹到 [0,pub]）。
   返回 NULL = 不可缓存（调用方退回逐字节扫描）；返回非 NULL 时
   entries[0..count) 一定有效，cp 是否落在其中由调用方看 count。 */
static StrCpIndex* str_cp_index_ensure(PyAdamasStr* s, int64_t cp) {
    const int on = str_cp_index_on();
    if (!on && s->len > STR_CP_INDEX_LEGACY_MAX) return NULL;
    /* M>1 并发模式（RC 原子化）：堆对象可能被多个 M 共享访问，而本索引的
       渐进增长（realloc）+ hint 写是对共享 payload 的并发写 —— 这里直接
       不建，回退基线的逐字节线性扫描（正确性优先；M=1 默认路径不受影响）。
       基线的懒表只在 <=64KB 串上单次分配，本次改动才把可写范围扩大到
       任意长串，所以并发下新增的这层保护是必要的 fail-closed。 */
    if (__builtin_expect(pa_rc_atomic_enabled != 0, 0)) return NULL;
    void** slot = pa_str_index_slot(s, 1);
    if (!slot) return NULL;
    StrCpIndex* ix = *slot;
    if (!ix) {
        ix = (StrCpIndex*)malloc(sizeof(StrCpIndex) +
                                 (size_t)STR_CP_INDEX_INIT_CAP * sizeof(int32_t));
        if (!ix) return NULL;
        ix->cap = STR_CP_INDEX_INIT_CAP;
        ix->count = 0;
        ix->hint_cp = -1;
        ix->hint_off = 0;
        ix->irregular = 0;
        *slot = ix;
    }
    if (cp < ix->count) return ix;
    /* 超长串不建条目（int32 偏移放不下），只留 hint。 */
    if (s->len > STR_CP_INDEX_MAX_LEN) return ix;
    const int64_t max_entries = on ? (int64_t)STR_CP_INDEX_MAX_ENTRIES
                                   : (int64_t)STR_CP_INDEX_LEGACY_MAX;
    const int64_t want = cp + 1;
    if (want > ix->cap && ix->cap < max_entries) {
        int64_t ncap = ix->cap;
        while (ncap < want && ncap < max_entries) ncap <<= 1;
        if (ncap > max_entries) ncap = max_entries;
        StrCpIndex* nix = (StrCpIndex*)realloc(
            ix, sizeof(StrCpIndex) + (size_t)ncap * sizeof(int32_t));
        if (!nix) return ix; /* 失败：保留已建部分，hint 续扫 */
        ix = nix;
        ix->cap = ncap;
        *slot = ix;
    }
    if (want > ix->cap) return ix; /* 到上限：不再扩表，hint 续扫 */
    int64_t k = ix->count;
    /* entries[k-1] 是「码点 k-1 的起始偏移」，续建要先推进一个码点到 k。 */
    int64_t off = 0;
    if (k > 0) {
        off = (int64_t)ix->entries[k - 1];
        if (off < s->len) off += str_seq_len((unsigned char)s->data[off]);
    }
    while (k <= cp) {
        ix->entries[k++] = (int32_t)off;
        if (off < s->len) {
            unsigned char b = (unsigned char)s->data[off];
            const int n = str_seq_len(b);
            /* 每个条目必须正好是「第 k 个非续字节」：起点是续字节，或
               seq_len 跨过了别的非续字节，都说明与 pub 的计数口径不一致。 */
            if ((b & 0xC0) == 0x80) ix->irregular = 1;
            for (int t = 1; t < n && off + t < s->len; ++t) {
                if (((unsigned char)s->data[off + t] & 0xC0) != 0x80) {
                    ix->irregular = 1;
                    break;
                }
            }
            off += n;
        }
    }
    ix->count = k;
    return ix;
}

/* 码点下标 cp -> 字节偏移（cp == pub 时返回 len）。 */
int64_t str_cp_to_byte(const PyAdamasStr* s, int64_t cp) {
    if (s->pub == s->len) return cp;  /* 全 ASCII：码点下标就是字节偏移 */
    if (cp >= 0 && cp <= s->pub) {
        StrCpIndex* ix = str_cp_index_ensure((PyAdamasStr*)(uintptr_t)s, cp);
        if (ix) {
            if (cp < ix->count) return (int64_t)ix->entries[cp];
            /* 未建到 / 超上限：从已知点续扫。先试 hint 的**反向**扫描
               （倒序遍历 s[n-1], s[n-2], ... 在这里才不退化），再做局部
               一致性校验；校验不过（非法 UTF-8 时 str_prev_cp 的启发式与
               seq_len 的正向链不一致）就退回纯正向扫描，保证语义不变。 */
            if (ix->hint_cp - cp <= STR_CP_INDEX_BACK_MAX && ix->hint_cp > cp &&
                ix->hint_off >= 0 && ix->hint_off <= s->len) {
                const int64_t back = ix->hint_cp - cp;
                int64_t off = ix->hint_off;
                int64_t k = 0;
                while (k < back && off > 0) {
                    off = str_prev_cp(s, off);
                    ++k;
                }
                if (k == back) {
                    int64_t t = off;
                    int64_t m = 0;
                    while (m < back && t < s->len) {
                        t += str_seq_len((unsigned char)s->data[t]);
                        ++m;
                    }
                    if (t == ix->hint_off) {
                        ix->hint_cp = cp;
                        ix->hint_off = off;
                        return off;
                    }
                }
            }
            /* 正向：从最靠上且 <= cp 的已知点续扫。 */
            int64_t start_cp = 0;
            int64_t start_off = 0;
            if (ix->count > 0) {
                start_cp = ix->count - 1;
                start_off = (int64_t)ix->entries[start_cp];
            }
            if (ix->hint_cp > start_cp && ix->hint_cp <= cp) {
                start_cp = ix->hint_cp;
                start_off = ix->hint_off;
            }
            int64_t off = start_off;
            int64_t steps = cp - start_cp;
            while (steps > 0 && off < s->len) {
                off += str_seq_len((unsigned char)s->data[off]);
                --steps;
            }
            ix->hint_cp = cp;
            ix->hint_off = off;
            return off;
        }
    }
    /* 基线路径：从 0 线性扫描（不可缓存的串 / 越界 cp）。 */
    int64_t off = 0;
    while (cp > 0 && off < s->len) {
        off += str_seq_len((unsigned char)s->data[off]);
        --cp;
    }
    return off;
}


/* str 下标：按码点。负索引加 pub；ASCII 直接查驻留表，非 ASCII 现编。 */
PyAdamasStr* pa_str_char_at(PyAdamasStr* s, int64_t i) {
    if (i < 0) i += s->pub;
    if (i < 0 || i >= s->pub) pa_raise_c("IndexError", "string index out of range");
    if (s->pub == s->len) return pa_char_str((unsigned char)s->data[i]);  /* 全 ASCII 快路径 */
    int64_t off = str_cp_to_byte(s, i);
    int n = 0;
    uint32_t cp = str_cp_at(s, off, &n);
    if (cp < 0x80) return pa_char_str((int64_t)cp);
    return pa_cp_str(cp);
}

/* 带游标的 str 下标：命中「紧接着上一次取出的码点」时 O(1)。
   降级器在顺序迭代（for ch in s / enumerate / zip / 推导式）里挂游标，
   否则朴素实现每轮从头扫，长串会退化成 O(n^2)。 */
PyAdamasStr* pa_str_char_at_cursor(PyAdamasStr* s, int64_t i, PyAdamasStrCursor* cur) {
    if (i < 0) i += s->pub;
    if (i < 0 || i >= s->pub) pa_raise_c("IndexError", "string index out of range");
    /* 全 ASCII 快路径：码点下标就是字节偏移，也不需要维护游标。
       ASCII 是绝对主流，这条路径的成本与改动前完全一致。 */
    if (s->pub == s->len) return pa_char_str((unsigned char)s->data[i]);
    int64_t off;
    if (cur && i == cur->cp + 1 && cur->off >= 0 && cur->off <= s->len) {
        off = cur->off;
    } else {
        off = str_cp_to_byte(s, i);
    }
    int n = 0;
    uint32_t cp = str_cp_at(s, off, &n);
    if (cur) {
        cur->cp = i;
        cur->off = off + n;
    }
    if (cp < 0x80) return pa_char_str((int64_t)cp);
    /* 非 ASCII 单码点走 BMP 驻留表（首次分配、之后零分配），
       和 ASCII 路径一样返回永生对象，调用方的 rc_dec 是空操作。 */
    return pa_cp_str(cp);
}

/* 字节长度出口（O(1)）：len_bytes(s)。 */
int64_t pa_len_bytes(PyAdamasStr* s) { return s ? s->len : 0; }

/* str.encode()：bytes 语义的副本。全 ASCII 时 pub == len，两种语义同值，
   直接共享同一个对象（零复制）；非 ASCII 复制字节并把 pub 改成字节数。 */
PyAdamasStr* pa_str_encode(PyAdamasStr* s) {
    if (!s) return str_new_bytes("", 0);
    if (s->pub == s->len) {
        pa_rc_inc(s);
        return s;
    }
    return str_new_bytes(s->data, s->len);
}

/* bytes.decode()：str 语义的副本。全 ASCII 零复制，否则扫描算码点数。
   注意不能拿 pub == len 当「全 ASCII」判据——bytes 的 pub 恒等于 len，
   对非 ASCII 内容同样成立，必须真的检查每个字节。 */
/* 0.952：`bytes.hex()` —— 每字节两位小写十六进制。 */
PyAdamasStr* pa_bytes_hex(PyAdamasStr* s) {
    if (!s) return str_new("", 0);
    static const char kHex[] = "0123456789abcdef";
    PyAdamasStr* out = str_alloc_raw(s->len * 2);
    char* p = (char*)out->data;
    for (int64_t i = 0; i < s->len; ++i) {
        unsigned char c = (unsigned char)s->data[i];
        p[i * 2] = kHex[c >> 4];
        p[i * 2 + 1] = kHex[c & 15];
    }
    return str_seal_n(out, s->len * 2);
}
/* 运行期抛异常统一走 pa_raise_own：消息在 longjmp 前复制进异常对象并释放两个临时串。 */
static _Noreturn void codec_raise_cstr(const char* type, const char* msg) {
    PyAdamasStr* ts = str_new(type, (int64_t)strlen(type));
    pa_gc_pin(ts);
    PyAdamasStr* ms = str_new(msg, (int64_t)strlen(msg));
    pa_gc_unpin(ts);
    pa_raise_own(ts, ms);
    abort();
}

/* LookupError 文本由前缀 + 字符串实参 + 后缀组成（实参保留原始拼写）。 */
static _Noreturn void codec_raise_lookup_parts(const char* prefix, PyAdamasStr* mid,
                                               const char* suffix) {
    const size_t pl = strlen(prefix), sl = strlen(suffix);
    const int64_t ml = mid ? mid->len : 0;
    const int64_t total = (int64_t)(pl + sl) + ml;
    PyAdamasStr* ts = str_new("LookupError", (int64_t)strlen("LookupError"));
    pa_gc_pin(ts);
    PyAdamasStr* ms = str_alloc_raw(total);
    char* p = (char*)ms->data;
    memcpy(p, prefix, pl);
    if (ml > 0) memcpy(p + pl, mid->data, (size_t)ml);
    memcpy(p + pl + ml, suffix, sl);
    p[total] = '\0';
    ms->len = total;
    ms->pub = str_count_cp(p, total);
    pa_gc_unpin(ts);
    pa_raise_own(ts, ms);
    abort();
}

/* 编码名归一化：忽略大小写与 '-'、'_'、空格。返回 1=utf-8, 2=ascii, 3=latin-1, 0=未知。 */
static int codec_encoding_id(PyAdamasStr* enc, const char** canon) {
    if (!enc) { *canon = "utf-8"; return 1; }
    char norm[64];
    int nn = 0;
    for (int64_t i = 0; i < enc->len; ++i) {
        unsigned char c = (unsigned char)enc->data[i];
        if (c == '-' || c == '_' || c == ' ') continue;
        if (nn >= 63) return 0;
        if (c >= 'a' && c <= 'z') c = (unsigned char)(c - 'a' + 'A');
        norm[nn++] = (char)c;
    }
    norm[nn] = '\0';
    if (!strcmp(norm, "UTF8")) { *canon = "utf-8"; return 1; }
    if (!strcmp(norm, "ASCII") || !strcmp(norm, "USASCII") || !strcmp(norm, "646")) {
        *canon = "ascii";
        return 2;
    }
    if (!strcmp(norm, "LATIN1") || !strcmp(norm, "L1") ||
        !strcmp(norm, "ISO88591") || !strcmp(norm, "88591")) {
        *canon = "latin-1";
        return 3;
    }
    return 0;
}

/* errors 模式：0=strict, 1=replace, 2=ignore, 3=未知名（按 CPython 惰性到出错时才查）。 */
static int codec_error_mode(PyAdamasStr* err) {
    if (!err) return 0;
    if (err->len == 6 && !memcmp(err->data, "strict", 6)) return 0;
    if (err->len == 7 && !memcmp(err->data, "replace", 7)) return 1;
    if (err->len == 6 && !memcmp(err->data, "ignore", 6)) return 2;
    return 3;
}

static void codec_check_lazy_errors(int mode, PyAdamasStr* err) {
    if (mode == 3)
        codec_raise_lookup_parts("unknown error handler name '", err, "'");
}

static void codec_raise_decode_err(const char* canon, const char* reason,
                                   unsigned b0, int64_t pos, int64_t span) {
    char buf[256];
    if (span == 1) {
        snprintf(buf, sizeof buf, "'%s' codec can't decode byte 0x%02x in position %lld: %s",
                 canon, (unsigned)b0, (long long)pos, reason);
    } else {
        snprintf(buf, sizeof buf, "'%s' codec can't decode bytes in position %lld-%lld: %s",
                 canon, (long long)pos, (long long)(pos + span - 1), reason);
    }
    codec_raise_cstr("UnicodeDecodeError", buf);
}

/* UTF-8 / ASCII / Latin-1 解码到合法 UTF-8 的 str。enc=NULL 默认 utf-8，err=NULL 默认 strict。
   空 bytes 在编码名查找前直接返回空串（与 CPython 一致）。 */
static PyAdamasStr* bytes_decode_impl(PyAdamasStr* s, PyAdamasStr* enc, PyAdamasStr* err) {
    if (!s || s->len == 0) return str_new("", 0);
    const char* canon = "utf-8";
    int kind = codec_encoding_id(enc, &canon);
    if (kind == 0) codec_raise_lookup_parts("unknown encoding: ", enc, "");
    int mode = codec_error_mode(err);
    int all_ascii = 1;
    for (int64_t k = 0; k < s->len; ++k) {
        if ((unsigned char)s->data[k] >= 0x80) { all_ascii = 0; break; }
    }
    if (all_ascii) {
        pa_rc_inc(s);
        return s;
    }
    int64_t cap = (kind == 3) ? s->len * 2 : s->len * 3;
    PyAdamasStr* out = str_alloc_raw(cap);
    char* w = (char*)out->data;
    int64_t wpos = 0, cps = 0, i = 0;
    const int64_t n = s->len;
    const unsigned char* d = (const unsigned char*)s->data;
    while (i < n) {
        unsigned b0 = d[i];
        if (b0 < 0x80) {
            w[wpos++] = (char)b0;
            ++i; ++cps;
            continue;
        }
        if (kind == 3) {
            w[wpos++] = (char)(0xC0u | (b0 >> 6));
            w[wpos++] = (char)(0x80u | (b0 & 0x3Fu));
            ++i; ++cps;
            continue;
        }
        if (kind == 2) {
            if (mode == 0)
                codec_raise_decode_err(canon, "ordinal not in range(128)", b0, i, 1);
            codec_check_lazy_errors(mode, err);
            if (mode == 1) {
                w[wpos++] = (char)0xEF; w[wpos++] = (char)0xBF; w[wpos++] = (char)0xBD;
                ++cps;
            }
            ++i;
            continue;
        }
        int need = 0;
        unsigned lo2 = 0x80, hi2 = 0xBF;
        if (b0 >= 0xC2 && b0 <= 0xDF) need = 2;
        else if (b0 == 0xE0) { need = 3; lo2 = 0xA0; }
        else if (b0 >= 0xE1 && b0 <= 0xEC) need = 3;
        else if (b0 == 0xED) { need = 3; hi2 = 0x9F; }
        else if (b0 >= 0xEE && b0 <= 0xEF) need = 3;
        else if (b0 == 0xF0) { need = 4; lo2 = 0x90; }
        else if (b0 >= 0xF1 && b0 <= 0xF3) need = 4;
        else if (b0 == 0xF4) { need = 4; hi2 = 0x8F; }
        /* 非法起始字节（need==0）本身也是一个失败单元，span 必须为 1：
           否则 span==0 会被当成完整合法序列走 memcpy(0) + i+=0 死循环。 */
        int64_t span = (need == 0) ? 1 : 0;
        const char* reason = "invalid start byte";
        if (need != 0) {
            int j = 1;
            while (j < need) {
                if (i + j >= n) {
                    span = j;
                    reason = "unexpected end of data";
                    break;
                }
                unsigned bj = d[i + j];
                int ok = (j == 1) ? (bj >= lo2 && bj <= hi2) : (bj >= 0x80 && bj <= 0xBF);
                if (!ok) {
                    span = j;
                    reason = "invalid continuation byte";
                    break;
                }
                ++j;
            }
        }
        if (span == 0) {
            memcpy(w + wpos, s->data + i, (size_t)need);
            wpos += need;
            i += need;
            ++cps;
            continue;
        }
        if (mode == 0) codec_raise_decode_err(canon, reason, b0, i, span);
        codec_check_lazy_errors(mode, err);
        if (mode == 1) {
            w[wpos++] = (char)0xEF; w[wpos++] = (char)0xBF; w[wpos++] = (char)0xBD;
            ++cps;
        }
        i += span;
    }
    w[wpos] = '\0';
    out->len = wpos;
    return str_seal_n(out, cps);
}

PyAdamasStr* pa_bytes_decode_ex(PyAdamasStr* s, PyAdamasStr* enc, PyAdamasStr* err) {
    return bytes_decode_impl(s, enc, err);
}

PyAdamasStr* pa_bytes_decode(PyAdamasStr* s) {
    return bytes_decode_impl(s, NULL, NULL);
}

/* str 编码到 bytes：支持 utf-8 / ascii / latin-1 与 strict / replace / ignore（惰性校验未知名）。 */
PyAdamasStr* pa_str_encode_ex(PyAdamasStr* s, PyAdamasStr* enc, PyAdamasStr* err) {
    const char* canon = "utf-8";
    int kind = codec_encoding_id(enc, &canon);
    if (kind == 0) codec_raise_lookup_parts("unknown encoding: ", enc, "");
    if (!s) return str_new_bytes("", 0);
    if (kind == 1) return pa_str_encode(s);
    int limit = (kind == 2) ? 128 : 256;
    int mode = codec_error_mode(err);
    PyAdamasStr* out = str_alloc_raw(s->len);
    char* p = (char*)out->data;
    int64_t wpos = 0, cp_pos = 0, off = 0;
    while (off < s->len) {
        int nb = 1;
        uint32_t cp = str_cp_at(s, off, &nb);
        if ((int64_t)cp < (int64_t)limit) {
            p[wpos++] = (char)cp;
            off += nb; ++cp_pos;
            continue;
        }
        if (mode == 0) {
            int64_t joff = off + nb, jcp = cp_pos + 1;
            while (joff < s->len) {
                int nb2 = 1;
                uint32_t cp2 = str_cp_at(s, joff, &nb2);
                if ((int64_t)cp2 < (int64_t)limit) break;
                joff += nb2; ++jcp;
            }
            char buf[256];
            if (jcp - cp_pos == 1) {
                char cr[16];
                if (cp <= 0xFFu) snprintf(cr, sizeof cr, "\\x%02x", (unsigned)cp);
                else if (cp <= 0xFFFFu) snprintf(cr, sizeof cr, "\\u%04x", (unsigned)cp);
                else snprintf(cr, sizeof cr, "\\U%08x", (unsigned)cp);
                snprintf(buf, sizeof buf,
                         "'%s' codec can't encode character '%s' in position %lld: ordinal not in range(%d)",
                         canon, cr, (long long)cp_pos, limit);
            } else {
                snprintf(buf, sizeof buf,
                         "'%s' codec can't encode characters in position %lld-%lld: ordinal not in range(%d)",
                         canon, (long long)cp_pos, (long long)(jcp - 1), limit);
            }
            codec_raise_cstr("UnicodeEncodeError", buf);
        }
        codec_check_lazy_errors(mode, err);
        if (mode == 1) p[wpos++] = '?';
        off += nb; ++cp_pos;
    }
    p[wpos] = '\0';
    out->len = wpos;
    return str_seal_n(out, wpos);
}

PyAdamasStr* pa_codec_arg_str(int64_t v, int64_t tc, int64_t which, int64_t fn_kind) {
    if (tc == 1) return (PyAdamasStr*)(uintptr_t)v;
    const char* tname = "object";
    if (tc == 0) {
        if (pa_any_is_str(v)) {
            int64_t w = v;
            if (pa_nanbox_is_ptr(w)) w = pa_nanbox_untag_ptr(w);
            return (PyAdamasStr*)(uintptr_t)w;
        }
        if (!v || pa_any_is_none(v)) {
            tname = "None";
        } else {
            int64_t pt = pa_any_type(v, PA_TAG_UNK);
            switch (pt) {
                case 0: tname = "None"; break;
                case 1: tname = "bool"; break;
                case 2: case 13: tname = "int"; break;
                case 3: tname = "float"; break;
                case 5: tname = "bytes"; break;
                case 6: tname = "list"; break;
                case 7: tname = "dict"; break;
                case 8: tname = "tuple"; break;
                case 9: tname = "set"; break;
                default: tname = "object"; break;
            }
        }
    } else {
        switch (tc) {
            case 2: tname = "None"; break;
            case 3: tname = "int"; break;
            case 4: tname = "float"; break;
            case 5: tname = "bool"; break;
            case 6: tname = "bytes"; break;
            case 7: tname = "list"; break;
            case 8: tname = "tuple"; break;
            case 9: tname = "dict"; break;
            case 10: tname = "set"; break;
            default: tname = "object"; break;
        }
    }
    const char* fname = (fn_kind == 0) ? "decode" : (fn_kind == 1) ? "encode" : "bytes";
    const char* aname = (which == 0) ? "encoding" : "errors";
    char buf[160];
    snprintf(buf, sizeof buf, "%s() argument '%s' must be str, not %s", fname, aname, tname);
    codec_raise_cstr("TypeError", buf);
}

/* 两位十进制查表（"00".."99" 的连续排布）：一次写两位，除法次数减半。 */
static const char pa_dec2[] =
    "00010203040506070809"
    "10111213141516171819"
    "20212223242526272829"
    "30313233343536373839"
    "40414243444546474849"
    "50515253545556575859"
    "60616263646566676869"
    "70717273747576777879"
    "80818283848586878889"
    "90919293949596979899";

/* 十进制位数（1..20）：逐级缩小量级再把缩小倍数加回去，比逐个比较幂次
   少了近一半分支，且大部分数值在前几级就退完。 */
static inline int u64_dec_digits(uint64_t m) {
    int n = 1;
    if (m >= 10000000000ull) { m /= 10000000000ull; n += 10; }
    if (m >= 100000) { m /= 100000; n += 5; }
    if (m >= 1000) { m /= 1000; n += 3; }
    if (m >= 100) { m /= 100; n += 2; }
    if (m >= 10) n += 1;
    return n;
}

/* 把 mag 的十进制数字倒着写进以 end 结尾的缓冲区（end 本身不写），
   返回到写入区间的起点。 */
static inline char* u64_write_dec(char* end, uint64_t mag) {
    char* p = end;
    if (mag < 10u) {
        *--p = (char)('0' + (int)mag);
        return p;
    }
    do {
        unsigned r = (unsigned)(mag % 100u);
        mag /= 100u;
        p -= 2;
        p[0] = pa_dec2[r * 2];
        p[1] = pa_dec2[r * 2 + 1];
    } while (mag >= 100u);
    if (mag >= 10u) {
        p -= 2;
        p[0] = pa_dec2[(unsigned)mag * 2];
        p[1] = pa_dec2[(unsigned)mag * 2 + 1];
    } else if (mag) {
        *--p = (char)('0' + (int)mag);
    }
    return p;
}

/* 十进制渲染到调用方缓冲（不分配）：print() 直接 fwrite 用，返回字节数。 */
int64_t pa_i64_to_buf(char* dst, int64_t v) {
    uint64_t mag = v < 0 ? (uint64_t)(-(v + 1)) + 1 : (uint64_t)v;
    int len = u64_dec_digits(mag) + (v < 0);
    char* p = u64_write_dec(dst + len, mag);
    if (v < 0) *--p = '-';
    return len;
}

int64_t pa_u64_to_buf(char* dst, uint64_t v) {
    int len = u64_dec_digits(v);
    u64_write_dec(dst + len, v);
    return len;
}

/* Decimal rendering directly into the final allocation. Unlike a generic
   convert, the intermediate string has no observer and no RC lifetime. */
PyAdamasStr* pa_str_concat_i64(PyAdamasStr* prefix, int64_t v) {
    if (pa_nanbox_int_tag && pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
    uint64_t mag = v < 0 ? 0 - (uint64_t)v : (uint64_t)v;
    int64_t digits = u64_dec_digits(mag) + (v < 0);
    PyAdamasStr* s = str_alloc_raw(prefix->len + digits);
    char* p = (char*)s->data;
    memcpy(p, prefix->data, (size_t)prefix->len);
    char* first = u64_write_dec(p + s->len, mag);
    if (v < 0) *--first = '-';
    return str_seal_n(s, prefix->pub + digits);
}

PyAdamasStr* pa_str_from_i64(int64_t v) {
    /* 0.941：int-tag 实验模式下 typed 字符串化路径可能拿到 tagged int。 */
    if (pa_nanbox_int_tag && pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
    // **个位数直接返回驻留单字节串。**
    //
    // str() 的结果里单个数字占比极高（str(i % 10)、str(len(x)) 之类），
    // 而 pa_char_str 对 0x00-0x7F 是 256 项驻留表：零分配、永生、rc_inc/dec
    // 都是空操作。少一次 malloc + 一次 free + 一串 RC 记账。
    // 实测 str_build 每次外层迭代 60 次 str(i%10)，一共 396 万次分配，
    // 占该用例 __memmove/rc_alloc/str_alloc_raw 的相当一部分。
    // 注意 pa_char_str 收的是**字符编码**不是数值：str(7) 要的是 '7'（0x37），
    // 传 7 会拿到 BEL 控制字符。（这个 bug 差分测试没抓到 —— 那 187 个用例
    // 里没有 str(单个数字) 后再比较/打印的，正好是用例盲区。）
    if ((uint64_t)v < 10u) {
        /* 生成代码在 main 序言调 pa_static_strs_init 之后 pa_char_tab 恒非空；
           先读表、为空再回退 pa_char_str，保证任何早期调用路径仍正确。 */
        PyAdamasStr* d = pa_char_tab[(int)('0' + v)];
        if (d) return d;
        return pa_char_str((int64_t)('0' + v));
    }
    /* 小整数驻留表（默认开，PYADAMAS_STR_INT_CACHE=0 回退）：|v| < 1000 的
       十进制串返回永生共享对象，省掉一次分配 + 一次 RC 释放 + 一次 temp
       栈往返；字典键哈希也在建表时预计算。默认关闭时（limit==0）下面是
       两次比较直接失败，走原路径。 */
    if (v > -pa_str_int_cache_limit && v < pa_str_int_cache_limit)
        return pa_small_int_str(v);
    // 手写十进制：snprintf 的格式解析在 str(i) 这种热路径上占大头。
    // **两位数查表 + 直接写进目标串**：一次出两位把除法次数减半；先算位数再
    // 分配，数字从目标串尾部倒着写，省掉「栈缓冲 → str_new_ascii memcpy」的
    // 往返（perf 显示那段 2 字节栈写 + 8 字节回读有 store-forwarding 停顿，
    // 占本函数 30%）。
    uint64_t mag = v < 0 ? (uint64_t)(-(v + 1)) + 1 : (uint64_t)v;
    int len = u64_dec_digits(mag) + (v < 0);
    PyAdamasStr* s = str_alloc_raw(len);
    char* p = u64_write_dec((char*)s->data + len, mag);
    if (v < 0) *--p = '-';
    s->pub = len;  // 全 ASCII：码点数恒等于字节数（O(1)，免 str_count_cp）
    return s;
}

/* 无符号 64 位 → 十进制串（定宽 u64 的 str()/print() 用）。 */
PyAdamasStr* pa_str_from_u64(uint64_t v) {
    if (v < 10u) return pa_char_str((int64_t)('0' + v));
    if (v < (uint64_t)pa_str_int_cache_limit) return pa_small_int_str((int64_t)v);
    int len = u64_dec_digits(v);
    PyAdamasStr* s = str_alloc_raw(len);
    u64_write_dec((char*)s->data + len, v);
    s->pub = len;
    return s;
}

/* unknown 值的 str()：先按 RC 索引确认是不是堆字符串；是就原样返回
   （补一份引用，调用方拿到的是新引用），否则按整数格式化。判定和
   pa_print_any 一致——unknown 里分不开 int 和指针，只能查注册表。 */
PyAdamasStr* pa_str_any(int64_t v) {
    if (pa_nanbox_on) {
        const uint64_t t = (uint64_t)v >> 48;
        if (t == PA_NANBOX_INT_TAG) return pa_str_from_i64(pa_nanbox_untag_int(v));
        if (t == PA_NANBOX_PTR_TAG) {
            v = pa_nanbox_untag_ptr(v);
        } else if (t == PA_NANBOX_IMM_TAG) {
            const int64_t p = pa_nanbox_imm_payload(v);
            return p == 0 ? pa_str_from_none() : pa_str_from_bool(p == 2 ? 1 : 0);
        }
    }
    if (pa_any_is_none(v)) return pa_str_from_none();
    if (v > 4096) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v -
                                                (uint64_t)PYADAMAS_RC_HDR);
        if (pa_unknown_is_heap(v) && h->kind == PYADAMAS_RC_BIGINT)
            return pa_big_str((PyAdamasBig*)(uintptr_t)v);
        if (rc_index_has(h)) {
            if (h->kind == PYADAMAS_RC_STR) {
                pa_rc_inc((void*)(uintptr_t)v);
                return (PyAdamasStr*)(uintptr_t)v;
            }
            /* 0.953：unknown 域规范 None/bool 盒的 str() 值语义。 */
            if (h->kind == PYADAMAS_RC_JSONNULL)
                return pa_str_from_none();
            if (h->kind == PYADAMAS_RC_JSONBOOL)
                return pa_str_from_bool(*(int64_t*)(uintptr_t)v != 0);
            /* unknown 域里的 Path（例如 argparse type=Path 的解析结果）
               按 str(path) 口径转成路径串 —— 与静态 TyKind::Path 的降级
               （expr_convert.cpp 的 Path→str）一致，不再落到下面按整数打印
               指针。pa_path_str 返回拥有引用，符合本函数的返回值约定。 */
            if (h->kind == PYADAMAS_RC_OBJ_PATH)
                return pa_path_str((PyAdamasPath*)(uintptr_t)v);
            /* 0.324：unknown 域的 float 用 CPYFLOAT 盒携带标签。
                str(float) 与 CPython 一致走双精度格式化。 */
            if (h->kind == PYADAMAS_RC_CPYFLOAT) {
                double d;
                memcpy(&d, (void*)(uintptr_t)v, sizeof d);
                return pa_str_from_f64(d);
            }
            if (h->kind == PYADAMAS_RC_ANYINT)
                return pa_str_from_i64(*(int64_t*)(uintptr_t)v);
            /* str(list) == repr(list)，str(dict) == repr(dict)。 */
            if (h->kind == PYADAMAS_RC_LIST || h->kind == PYADAMAS_RC_DICT)
                return pa_repr_any(v);
            /* P4（lang_gaps）：str(类对象) == repr(类对象)（CPython 口径）。 */
            if (pa_is_class_obj((void*)(uintptr_t)v))
                return pa_class_repr((void*)(uintptr_t)v);
        }
        /* P4 块3（lang_gaps 门控开）：str(异常值) == 消息（CPython 口径）。
           用 pa_unknown_is_heap 而非 rc_index_has：exact-RC 模式（无索引）
           也认得。门控关逐字旧样。 */
        if (pa_lang_gaps_rt && pa_unknown_is_heap(v)) {
            PyAdamasRc* h2 = (PyAdamasRc*)(uintptr_t)((uint64_t)v -
                                                    (uint64_t)PYADAMAS_RC_HDR);
            if (h2->kind == PYADAMAS_RC_OBJ_EXCVALUE &&
                ((PyAdamasExcValue*)(uintptr_t)v)->magic == PYADAMAS_EXCVAL_MAGIC)
                return pa_exc_value_str((PyAdamasExcValue*)(uintptr_t)v);
        }
    }
    return pa_str_from_i64(v);
}

/* 0.952：float.hex() —— CPython 口径 `0x1.XXXXp+N`：C 的 %a 会省掉尾随 0，
   这里补成 13 位小数位（IEEE double 精确表示位）。零与 -0 的特例按 CPython。 */
PyAdamasStr* pa_float_hex(double x) {
    if (x == 0.0) {
        const int neg = signbit(x) ? 1 : 0;
        const char* z = neg ? "-0x0.0p+0" : "0x0.0p+0";
        return str_new(z, (int64_t)strlen(z));
    }
    char buf[64];
    snprintf(buf, sizeof buf, "%a", x);
    /* 形如 [-]0x1.abcp+3；拆出符号/尾数/指数，尾数补到 13 位。 */
    char out[96];
    char* o = out;
    const char* p = buf;
    if (*p == '-') { *o++ = *p++; }
    char mant[40];
    int mi = 0;
    while (*p && *p != 'p') mant[mi++] = *p++;
    mant[mi] = 0;
    int exp = 0;
    if (*p == 'p') exp = (int)strtol(p + 1, NULL, 10);
    char ipart[40] = "0";
    char frac[64] = "";
    const char* dot = strchr(mant, '.');
    if (dot) {
        size_t il = (size_t)(dot - mant);
        if (il > sizeof ipart - 1) il = sizeof ipart - 1;
        memcpy(ipart, mant, il);
        ipart[il] = 0;
        snprintf(frac, sizeof frac, "%s", dot + 1);
    } else {
        snprintf(ipart, sizeof ipart, "%s", mant);
    }
    char pad[16];
    memset(pad, '0', 13);
    pad[13] = 0;
    for (int k = 0; k < 13 && frac[k]; ++k) pad[k] = frac[k];
    snprintf(o, (size_t)(sizeof out - (size_t)(o - out)), "%s.%sp%+d", ipart, pad, exp);
    return str_new(out, (int64_t)strlen(out));
}

/* 0.952：int.to_bytes(length, byteorder) —— bytes 在 PA 里就是 str 表示。 */
/* 0.952：int.from_bytes(str*, little) —— bytes 在 PA 里与 str 同表示。 */
int64_t pa_int_from_bytes(PyAdamasStr* s, int64_t little) {
    if (!s) return 0;
    uint64_t u = 0;
    int64_t n = s->len;
    if (n > 8) n = 8;  /* 超出 i64 的部分截断（CPython 会溢出报错；这里只保留低 64 位） */
    for (int64_t i = 0; i < n; ++i) {
        const uint8_t b = (uint8_t)s->data[i];
        const int64_t shift = little ? (8 * i) : (8 * (n - 1 - i));
        u |= (uint64_t)b << (uint64_t)shift;
    }
    return (int64_t)u;
}

/* 0.952：float.fromhex(str*) —— C 的 strtod 在 C99 起接受十六进制浮点。 */
double pa_float_fromhex(PyAdamasStr* s) {
    if (!s) return 0.0;
    char buf[128];
    int64_t n = s->len;
    if (n > (int64_t)sizeof buf - 1) n = (int64_t)sizeof buf - 1;
    memcpy(buf, s->data, (size_t)n);
    buf[n] = 0;
    while (n > 0 && (buf[n - 1] == ' ' || buf[n - 1] == '\t')) buf[--n] = 0;
    char* end = NULL;
    double v = strtod(buf, &end);
    if (end == buf) pa_raise_c("ValueError", "invalid hexadecimal floating-point string");
    return v;
}

/* 0.952：bytes.fromhex(str*) —— 忽略空白，每两个十六进制数字一个字节。 */
PyAdamasStr* pa_bytes_fromhex(PyAdamasStr* s) {
    if (!s) return str_new("", 0);
    int64_t cap = s->len / 2 + 1;
    char* buf = (char*)malloc((size_t)cap + 1);
    if (!buf) panic_c("bytes.fromhex: out of memory");
    int64_t o = 0;
    int hi = -1;
    for (int64_t i = 0; i < s->len; ++i) {
        const char c = s->data[i];
        int d;
        if (c >= '0' && c <= '9') d = c - '0';
        else if (c >= 'a' && c <= 'f') d = c - 'a' + 10;
        else if (c >= 'A' && c <= 'F') d = c - 'A' + 10;
        else if (c == ' ' || c == '\t' || c == '\n' || c == '\r') continue;
        else { free(buf); pa_raise_c("ValueError", "non-hexadecimal number found in bytes.fromhex()"); return str_new("", 0); }
        if (hi < 0) hi = d; else { buf[o++] = (char)((hi << 4) | d); hi = -1; }
    }
    if (hi >= 0) { free(buf); pa_raise_c("ValueError", "non-hexadecimal number found in bytes.fromhex()"); return str_new("", 0); }
    /* bytes 不变式：pub == len == 字节数（非 ASCII 字节对不能按码点算）。 */
    PyAdamasStr* out = str_new_bytes(buf, o);
    free(buf);
    return out;
}

PyAdamasStr* pa_int_to_bytes(int64_t v, int64_t n, int64_t little) {
    if (n < 0) pa_raise_c("ValueError", "length argument must be non-negative");
    if (n > 4096) pa_raise_c("OverflowError", "int.to_bytes: length too large");
    char buf[4096];
    uint64_t u = (uint64_t)v;
    for (int64_t i = 0; i < n; ++i) {
        int64_t pos = little ? i : (n - 1 - i);
        buf[pos] = (char)((u >> (8 * (uint64_t)i)) & 0xFF);
    }
    return str_new_bytes(buf, n);  /* bytes：pub == 字节数 */
}

PyAdamasStr* pa_str_from_f64(double v) {
    char buf[64];
    format_double(buf, sizeof buf, v);
    return str_new(buf, (int64_t)strlen(buf));
}

PyAdamasStr* pa_str_from_bool(int64_t v) {
    return v ? pa_str_true() : pa_str_false();
}

PyAdamasStr* pa_str_from_none(void) { return pa_str_none(); }

/* ── 字符串/数值转换 ────────────────────────────────────────────
   字符串是字节串；int()/float() 的解析按 CPython 的规则做（允许
   前后空白、下划线、0x/0o/0b 前缀），失败抛 ValueError。 */

static int digit_val(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'z') return c - 'a' + 10;
    if (c >= 'A' && c <= 'Z') return c - 'A' + 10;
    return -1;
}

static int is_space(char c) {
    return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\v' || c == '\f';
}

/* CPython 口径：invalid literal for int() with base %d: %r。
   exc_new 会复制消息，临时缓冲在 longjmp 前释放，不留泄漏。 */
static _Noreturn void int_literal_error(PyAdamasStr* s, int base) {
    PyAdamasStr* r = pa_repr_str(s);
    char head[64];
    int hn = snprintf(head, sizeof head, "invalid literal for int() with base %d: ", base);
    if (hn < 0) hn = 0;
    size_t total = (size_t)hn + (size_t)r->len + 1;
    char* msg = (char*)malloc(total);
    if (!msg) panic_c("out of memory");
    memcpy(msg, head, (size_t)hn);
    memcpy(msg + hn, r->data, (size_t)r->len);
    msg[total - 1] = '\0';
    PyAdamasException* e = exc_new("ValueError", msg);
    free(msg);
    pa_rc_dec(r);
    exc_free(pending_exc);
    pending_exc = e;
    exc_longjmp();
}

int64_t pa_str_to_i64(PyAdamasStr* s, int64_t base) {
    if (base != 0 && (base < 2 || base > 36))
        pa_raise_c("ValueError", "int() base must be >= 2 and <= 36");
    const char* p = s->data;
    const char* end = s->data + s->len;
    while (p < end && is_space(*p)) ++p;
    int neg = 0;
    if (p < end && (*p == '+' || *p == '-')) {
        neg = *p == '-';
        ++p;
    }
    int b = (int)(base == 0 ? 10 : base);
    if (p + 1 < end && p[0] == '0' &&
        (p[1] == 'x' || p[1] == 'X' || p[1] == 'o' || p[1] == 'O' || p[1] == 'b' ||
         p[1] == 'B')) {
        int pref = p[1] == 'x' || p[1] == 'X' ? 16 : p[1] == 'o' || p[1] == 'O' ? 8 : 2;
        if (base != 0 && base != pref)
            int_literal_error(s, (int)base);
        b = pref;
        p += 2;
    }
    uint64_t acc = 0;
    int any = 0;
    while (p < end) {
        char c = *p;
        if (c == '_') {
            if (!any) break;
            ++p;
            continue;
        }
        int d = digit_val(c);
        if (d < 0 || d >= b) break;
        acc = acc * (uint64_t)b + (uint64_t)d;
        any = 1;
        ++p;
    }
    while (p < end && is_space(*p)) ++p;
    if (!any || p != end) int_literal_error(s, b);
    return neg ? (int64_t)(0 - acc) : (int64_t)acc;
}

/* Clinger 快速路径：|尾数| < 2^53 且 |十进制指数| <= 22 时，10^k 可被 double
   精确表示，mant * 10^exp（或 /）只发生一次舍入，结果与正确舍入的 strtod
   完全一致。f-string 的 "%.6f" 之类输出都落在这里，避开 glibc strtod 的
   大数慢路径（str_to_mpn / round_and_return）。不满足条件返回 0 回落 strtod。 */
static int f64_fast_path(const char* p, int64_t n, double* out) {
    static const double pow10[] = {
        1e0,  1e1,  1e2,  1e3,  1e4,  1e5,  1e6,  1e7,  1e8,  1e9,  1e10, 1e11,
        1e12, 1e13, 1e14, 1e15, 1e16, 1e17, 1e18, 1e19, 1e20, 1e21, 1e22,
    };
    int64_t i = 0;
    while (i < n && is_space(p[i])) ++i;
    int neg = 0;
    if (i < n && (p[i] == '+' || p[i] == '-')) {
        neg = p[i] == '-';
        ++i;
    }
    uint64_t mant = 0;
    int digits = 0, any = 0, exp10 = 0;
    while (i < n && p[i] >= '0' && p[i] <= '9') {
        if (mant || p[i] != '0') {
            if (++digits > 15) return 0;  /* 超过 2^53 可精确表示的范围 */
            mant = mant * 10 + (uint64_t)(p[i] - '0');
        }
        any = 1;
        ++i;
    }
    if (i < n && p[i] == '.') {
        ++i;
        while (i < n && p[i] >= '0' && p[i] <= '9') {
            if (mant || p[i] != '0') {
                if (++digits > 15) return 0;
                mant = mant * 10 + (uint64_t)(p[i] - '0');
            }
            any = 1;
            --exp10;
            ++i;
        }
    }
    if (!any) return 0;  /* "", ".", "inf", "nan", 十六进制浮点等交给 strtod */
    if (i < n && (p[i] == 'e' || p[i] == 'E')) {
        ++i;
        int eneg = 0;
        if (i < n && (p[i] == '+' || p[i] == '-')) {
            eneg = p[i] == '-';
            ++i;
        }
        if (i >= n || p[i] < '0' || p[i] > '9') return 0;  /* "1e" 等非法尾巴 */
        int ev = 0;
        while (i < n && p[i] >= '0' && p[i] <= '9') {
            if (ev < 1000) ev = ev * 10 + (p[i] - '0');
            ++i;
        }
        exp10 += eneg ? -ev : ev;
    }
    while (i < n && is_space(p[i])) ++i;
    if (i != n) return 0;  /* 有多余字符（含 '_' 等），交回 strtod 报错 */
    if (exp10 > 22 || exp10 < -22) return 0;
    double v = (double)mant;
    if (exp10 > 0) v *= pow10[exp10];
    else if (exp10 < 0) v /= pow10[-exp10];
    *out = neg ? -v : v;
    return 1;
}

double pa_str_to_f64(PyAdamasStr* s) {
    double fast = 0.0;
    if (f64_fast_path(s->data, s->len, &fast)) return fast;
    char stackbuf[64];
    char* buf = stackbuf;
    if (s->len + 1 > (int64_t)sizeof stackbuf) {
        buf = (char*)malloc((size_t)s->len + 1);
        if (!buf) panic_c("out of memory");
    }
    memcpy(buf, s->data, (size_t)s->len);
    buf[s->len] = 0;
    char* endp = NULL;
    double v = strtod(buf, &endp);
    int bad = (endp == buf);
    while (endp && *endp && is_space(*endp)) ++endp;
    if (endp && *endp) bad = 1;
    if (buf != stackbuf) free(buf);
    if (bad) {
        /* CPython 口径：could not convert string to float: %r */
        PyAdamasStr* r = pa_repr_str(s);
        const char* head = "could not convert string to float: ";
        size_t hn = strlen(head);
        size_t total = hn + (size_t)r->len + 1;
        char* msg = (char*)malloc(total);
        if (!msg) panic_c("out of memory");
        memcpy(msg, head, hn);
        memcpy(msg + hn, r->data, (size_t)r->len);
        msg[total - 1] = '\0';
        PyAdamasException* e = exc_new("ValueError", msg);
        free(msg);
        pa_rc_dec(r);
        exc_free(pending_exc);
        pending_exc = e;
        exc_longjmp();
    }
    return v;
}

int64_t pa_ord(PyAdamasStr* s) {
    if (s->pub != 1)
        pa_raise_c("TypeError", "ord() expected a character, but string length differs");
    int n = 0;
    return (int64_t)str_cp_at(s, 0, &n);
}

PyAdamasStr* pa_chr(int64_t c) {
    /* 码点语义：0..0x10FFFF；代理区无法编成 UTF-8，按 CPython 的
       ValueError 口径拒绝（这是有意的差异，见 compatibility.md）。 */
    if (c < 0 || c > 0x10FFFF || (c >= 0xD800 && c <= 0xDFFF))
        pa_raise_c("ValueError", "chr() arg not in range(0x110000)");
    return pa_cp_str((uint32_t)c);
}

/* 2/8/16 的分组查表：一次写一组（2 位十六进制 = 1 字节，8 位二进制 = 1 字节，
   3 位八进制 = 9 位），把位数循环压缩到原来的 1/8、1/2、1/3。
   hex/bin/oct 每次都要重建短串，位数循环 + 栈缓冲拷贝曾是主要成本。 */
static const char pa_hex2[] =
    "000102030405060708090a0b0c0d0e0f"
    "101112131415161718191a1b1c1d1e1f"
    "202122232425262728292a2b2c2d2e2f"
    "303132333435363738393a3b3c3d3e3f"
    "404142434445464748494a4b4c4d4e4f"
    "505152535455565758595a5b5c5d5e5f"
    "606162636465666768696a6b6c6d6e6f"
    "707172737475767778797a7b7c7d7e7f"
    "808182838485868788898a8b8c8d8e8f"
    "909192939495969798999a9b9c9d9e9f"
    "a0a1a2a3a4a5a6a7a8a9aaabacadaeaf"
    "b0b1b2b3b4b5b6b7b8b9babbbcbdbebf"
    "c0c1c2c3c4c5c6c7c8c9cacbcccdcecf"
    "d0d1d2d3d4d5d6d7d8d9dadbdcdddedf"
    "e0e1e2e3e4e5e6e7e8e9eaebecedeeef"
    "f0f1f2f3f4f5f6f7f8f9fafbfcfdfeff";

static const char pa_bin8[] =
    "00000000" "00000001" "00000010" "00000011"
    "00000100" "00000101" "00000110" "00000111"
    "00001000" "00001001" "00001010" "00001011"
    "00001100" "00001101" "00001110" "00001111"
    "00010000" "00010001" "00010010" "00010011"
    "00010100" "00010101" "00010110" "00010111"
    "00011000" "00011001" "00011010" "00011011"
    "00011100" "00011101" "00011110" "00011111"
    "00100000" "00100001" "00100010" "00100011"
    "00100100" "00100101" "00100110" "00100111"
    "00101000" "00101001" "00101010" "00101011"
    "00101100" "00101101" "00101110" "00101111"
    "00110000" "00110001" "00110010" "00110011"
    "00110100" "00110101" "00110110" "00110111"
    "00111000" "00111001" "00111010" "00111011"
    "00111100" "00111101" "00111110" "00111111"
    "01000000" "01000001" "01000010" "01000011"
    "01000100" "01000101" "01000110" "01000111"
    "01001000" "01001001" "01001010" "01001011"
    "01001100" "01001101" "01001110" "01001111"
    "01010000" "01010001" "01010010" "01010011"
    "01010100" "01010101" "01010110" "01010111"
    "01011000" "01011001" "01011010" "01011011"
    "01011100" "01011101" "01011110" "01011111"
    "01100000" "01100001" "01100010" "01100011"
    "01100100" "01100101" "01100110" "01100111"
    "01101000" "01101001" "01101010" "01101011"
    "01101100" "01101101" "01101110" "01101111"
    "01110000" "01110001" "01110010" "01110011"
    "01110100" "01110101" "01110110" "01110111"
    "01111000" "01111001" "01111010" "01111011"
    "01111100" "01111101" "01111110" "01111111"
    "10000000" "10000001" "10000010" "10000011"
    "10000100" "10000101" "10000110" "10000111"
    "10001000" "10001001" "10001010" "10001011"
    "10001100" "10001101" "10001110" "10001111"
    "10010000" "10010001" "10010010" "10010011"
    "10010100" "10010101" "10010110" "10010111"
    "10011000" "10011001" "10011010" "10011011"
    "10011100" "10011101" "10011110" "10011111"
    "10100000" "10100001" "10100010" "10100011"
    "10100100" "10100101" "10100110" "10100111"
    "10101000" "10101001" "10101010" "10101011"
    "10101100" "10101101" "10101110" "10101111"
    "10110000" "10110001" "10110010" "10110011"
    "10110100" "10110101" "10110110" "10110111"
    "10111000" "10111001" "10111010" "10111011"
    "10111100" "10111101" "10111110" "10111111"
    "11000000" "11000001" "11000010" "11000011"
    "11000100" "11000101" "11000110" "11000111"
    "11001000" "11001001" "11001010" "11001011"
    "11001100" "11001101" "11001110" "11001111"
    "11010000" "11010001" "11010010" "11010011"
    "11010100" "11010101" "11010110" "11010111"
    "11011000" "11011001" "11011010" "11011011"
    "11011100" "11011101" "11011110" "11011111"
    "11100000" "11100001" "11100010" "11100011"
    "11100100" "11100101" "11100110" "11100111"
    "11101000" "11101001" "11101010" "11101011"
    "11101100" "11101101" "11101110" "11101111"
    "11110000" "11110001" "11110010" "11110011"
    "11110100" "11110101" "11110110" "11110111"
    "11111000" "11111001" "11111010" "11111011"
    "11111100" "11111101" "11111110" "11111111";

static inline int u64_bit_length(uint64_t m) {
    return m ? 64 - __builtin_clzll(m) : 0;
}

/* base 位数（2/8/16 用位长算，其余走除法循环）。 */
static int u64_base_digits(uint64_t mag, int64_t base) {
    if (base == 16) {
        int b = u64_bit_length(mag);
        return b ? (b + 3) / 4 : 1;
    }
    if (base == 2) {
        int b = u64_bit_length(mag);
        return b ? b : 1;
    }
    if (base == 8) {
        int b = u64_bit_length(mag);
        return b ? (b + 2) / 3 : 1;
    }
    int n = 1;
    while (mag >= (uint64_t)base) { mag /= (uint64_t)base; ++n; }
    return n;
}

/* 把 mag 按 base 写成数字（从 dst 尾部往前），返回字符数。
   2/8/16 一次写一组：2 位十六进制 = 1 字节、8 位二进制 = 1 字节、
   3 位八进制 = 9 位；其余 base 保留通用除法路径。 */
static int u64_to_base_rev(char* dst_end, uint64_t mag, int64_t base) {
    static const char* digits = "0123456789abcdef";
    char* q = dst_end;
    int n = 0;
    switch (base) {
        case 2:
            while (mag >= 256u) {
                unsigned g = (unsigned)(mag & 255u);
                mag >>= 8;
                q -= 8;
                memcpy(q, pa_bin8 + (size_t)g * 8, 8);
                n += 8;
            }
            do {
                *--q = (char)('0' + (int)(mag & 1));
                mag >>= 1;
                ++n;
            } while (mag);
            break;
        case 8:
            while (mag >= 512u) {
                unsigned g = (unsigned)(mag & 511u);
                mag >>= 9;
                q -= 3;
                q[0] = (char)('0' + (int)(g >> 6));
                q[1] = (char)('0' + (int)((g >> 3) & 7));
                q[2] = (char)('0' + (int)(g & 7));
                n += 3;
            }
            if (mag >= 64u) {
                *--q = (char)('0' + (int)(mag & 7));
                *--q = (char)('0' + (int)((mag >> 3) & 7));
                *--q = (char)('0' + (int)(mag >> 6));
                n += 3;
                break;
            }
            do {
                *--q = (char)('0' + (int)(mag & 7));
                mag >>= 3;
                ++n;
            } while (mag);
            break;
        case 16:
            while (mag >= 256u) {
                unsigned g = (unsigned)(mag & 255u);
                mag >>= 8;
                q -= 2;
                q[0] = pa_hex2[g * 2];
                q[1] = pa_hex2[g * 2 + 1];
                n += 2;
            }
            do {
                *--q = digits[mag & 15];
                mag >>= 4;
                ++n;
            } while (mag);
            break;
        default:
            do {
                *--q = digits[mag % (uint64_t)base];
                mag /= (uint64_t)base;
                ++n;
            } while (mag);
            break;
    }
    return n;
}

PyAdamasStr* pa_int_to_base(int64_t v, int64_t base) {
    uint64_t mag = v < 0 ? (uint64_t)(-(v + 1)) + 1 : (uint64_t)v;
    int n = u64_base_digits(mag, base);
    int k = n + 2 + (v < 0);
    PyAdamasStr* s = str_alloc_raw(k);
    char* out = (char*)s->data;
    int o = 0;
    if (v < 0) out[o++] = '-';
    out[o++] = '0';
    out[o++] = base == 16 ? 'x' : base == 8 ? 'o' : 'b';
    u64_to_base_rev(out + k, mag, base);
    /* 结果必然是 ASCII：prefix + 数字，码点数 == 字节数，省掉 seal 扫描。 */
    s->pub = k;
    return s;
}

/* 无符号 64 位 → 0x/0o/0b 串（定宽 u64 的 hex()/bin()/oct()）。
   u64 的 ≥ 2^63 值在 pa_int_to_base 里会被解释成负数并加 '-'，语义错。 */
PyAdamasStr* pa_uint_to_base(uint64_t v, int64_t base) {
    int n = u64_base_digits(v, base);
    PyAdamasStr* s = str_alloc_raw(n + 2);
    char* out = (char*)s->data;
    out[0] = '0';
    out[1] = base == 16 ? 'x' : base == 8 ? 'o' : 'b';
    u64_to_base_rev(out + n + 2, v, base);
    s->pub = n + 2;
    return s;
}

double pa_round_f64(double x, int64_t ndigits) {
    if (!isfinite(x) || x == 0.0 || ndigits > 323) return x;
    if (ndigits < -308) return copysign(0.0, x);
    if (ndigits == 0) return nearbyint(x);
    /* At most 309 integer digits and 323 fractional digits. */
    char buf[640];
    if (ndigits > 0) {
        snprintf(buf, sizeof buf, "%.*f", (int)ndigits, x);
        return strtod(buf, NULL);
    }
    /* Round the exact integer digits, not a rounded binary quotient. */
    double whole;
    double fraction = modf(fabs(x), &whole);
    buf[0] = '0';
    int n = snprintf(buf + 1, sizeof buf - 1, "%.0f", whole);
    int cut = n + (int)ndigits + 1;
    if (cut <= 0) return copysign(0.0, x);
    int sticky = fraction != 0.0;
    for (int i = cut + 1; i <= n; ++i) sticky |= buf[i] != '0';
    int up = buf[cut] > '5' || (buf[cut] == '5' && (sticky || (buf[cut-1] & 1)));
    memset(buf + cut, '0', n + 1 - cut);
    for (int j = cut - 1; up; --j) {
        up = buf[j] == '9';
        buf[j] = up ? '0' : buf[j] + 1;
    }
    double result = strtod(buf, NULL);
    if (isinf(result)) pa_raise_c("OverflowError", "rounded value too large to represent");
    return copysign(result, x);
}

int64_t pa_round_i64(int64_t v, int64_t ndigits) {
    if (ndigits >= 0) return v;
    if (ndigits < -19) return 0;
    uint64_t p = 1, mag = v < 0 ? 0ULL - (uint64_t)v : (uint64_t)v;
    for (int i = 0; i < -ndigits; ++i) p *= 10;
    uint64_t q = mag / p, r = mag % p;
    if (r > p / 2 || (r == p / 2 && (q & 1))) ++q;
    return (int64_t)(v < 0 ? 0ULL - q * p : q * p);
}
int64_t pa_str_eq(PyAdamasStr* a, PyAdamasStr* b) {
    // 同一对象（字面量自比、驻留单字符自比）直接命中。
    if (a == b) return 1;
    const int64_t n = a->len;
    if (n != b->len) return 0;
    // 单字节是最常见的情形：下标取字符后跟单字符字面量比较（s[i] == "0"
    // 这类），一次字节比较就够，连循环都不用建。str_build 里这条路径
    // 每轮迭代命中 60 次。
    if (n == 1) return a->data[0] == b->data[0];
    return sm_bytes_eq(a->data, b->data, n);
}

/* 三路比较，供 `<` / `<=` / `>` / `>=` 用。
   UTF-8 的字节序与码点序一致，所以 memcmp 的结果就是 Python 的结果。 */
int64_t pa_str_cmp(PyAdamasStr* a, PyAdamasStr* b) {
    int64_t n = a->len < b->len ? a->len : b->len;
    int c = sm_bytes_cmp(a->data, b->data, n);
    if (c != 0) return c < 0 ? -1 : 1;
    if (a->len == b->len) return 0;
    return a->len < b->len ? -1 : 1;
}

/* ── 字符串方法（按字节串语义，op 与 src/ir.h 的 StrOp 同序） ──── */

static int sm_is_space(char c) {
    return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\v' || c == '\f';
}
static int sm_is_digit(char c) { return c >= '0' && c <= '9'; }
static int sm_is_alpha(char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');
}
static int sm_is_alnum(char c) { return sm_is_digit(c) || sm_is_alpha(c); }
static char sm_lower(char c) {
    return (c >= 'A' && c <= 'Z') ? (char)(c - 'A' + 'a') : c;
}
static char sm_upper(char c) {
    return (c >= 'a' && c <= 'z') ? (char)(c - 'a' + 'A') : c;
}

/* join 的公共填充逻辑（str / bytes 两版共用）。
   返回写入的字节数；码点数由调用方另外累加。

   **两个关键点：**
   1. 空分隔符（"".join 是最常见的写法）要整个跳过拷贝 —— 原来对第 2..n 个
      元素都做一次 memcpy(dst, sep->data, 0)，即 n-1 次纯 PLT 往返。
      str_build 每轮 120 次，是 8.8% memmove 采样的主因。
   2. 元素拷贝走 sm_copy_bytes：单字符元素占绝对多数，内联几次 mov 即可，
      不必每次调 libc。 */
static int64_t sm_join_fill(PyAdamasStr* out, PyAdamasList* parts, PyAdamasStr* sep) {
    char* p = (char*)out->data;
    const int64_t slen = sep->len;
    int64_t pos = 0;
    const int64_t npart = parts->len;
    /* 空分隔符（"".join 是最常见写法）整段拿掉「i > 0 && slen > 0」两个分支，
       并把单字节元素（join 单字符列表的绝对多数）降成一次字节写。
       str_build 每轮 2 次 join、各 60 个单字符元素，全部命中。 */
    if (slen == 0) {
        for (int64_t i = 0; i < npart; ++i) {
            PyAdamasStr* part = (PyAdamasStr*)parts->data[i];
            const int64_t len = part->len;
            if (len == 1) p[pos] = part->data[0];
            else sm_copy_bytes(p + pos, part->data, len);
            pos += len;
        }
        return pos;
    }
    for (int64_t i = 0; i < npart; ++i) {
        if (i > 0 && slen > 0) {
            sm_copy_bytes(p + pos, sep->data, slen);
            pos += slen;
        }
        PyAdamasStr* part = (PyAdamasStr*)parts->data[i];
        sm_copy_bytes(p + pos, part->data, part->len);
        pos += part->len;
    }
    return pos;
}

static int64_t sm_join_owned(PyAdamasStr* s, PyAdamasList* parts);

static void sm_push_str(PyAdamasList* l, PyAdamasStr* s) {
    // str_new 的初始引用直接转交给列表，列表析构时统一 dec。
    // 容量够时直接写槽，避开跨 TU 的 pa_list_append 调用。
    if (l->len < l->cap) {
        l->data[l->len++] = (int64_t)s;
        return;
    }
    pa_list_append(l, (int64_t)s, 2);
}

static int sm_char_in_set(char c, PyAdamasStr* set) {
    for (int64_t i = 0; i < set->len; ++i)
        if (set->data[i] == c) return 1;
    return 0;
}

/* 码点是否在 chars 集合里（按码点比较，不按字节）。 */
static int cp_in_cp_set(uint32_t cp, PyAdamasStr* set) {
    int64_t off = 0;
    while (off < set->len) {
        int n = 0;
        uint32_t c = str_cp_at(set, off, &n);
        if (c == cp) return 1;
        off += n;
    }
    return 0;
}

/* 在 base[0..n) 的 [from, n-m] 区间里找 pat[0..m)。先用 memchr 定位首字节，
   只对首字节命中的位置做整段 memcmp；m==1 时 memchr 的结果就是答案。 */
/* 0.952：`str.partition(sep)` / `str.rpartition(sep)`。

   返回 3 元组 (before, sep, after)；找不到分隔符时 partition 给 (s, "", "")、
   rpartition 给 ("", "", s) —— 与 CPython 一致。

   为什么用运行期函数而不是降级里拼：需要「找不到」分支，在表达式降级里做
   分支会把块结构搞复杂；这里一次分配、一次扫描就够。 */
PyAdamasList* pa_str_partition(PyAdamasStr* s, PyAdamasStr* sep, int64_t from_right) {
    if (!sep || sep->len == 0)
        pa_raise_c("ValueError", "empty separator");
    int64_t at = -1;
    if (from_right) {
        for (int64_t i = s->len - sep->len; i >= 0; --i) {
            if (memcmp(s->data + i, sep->data, (size_t)sep->len) == 0) {
                at = i;
                break;
            }
        }
    } else {
        at = pa_find_bytes(s->data, s->len, sep->data, sep->len, 0);
    }
    PyAdamasStr* a;
    PyAdamasStr* b;
    PyAdamasStr* c;
    if (at < 0) {
        if (from_right) {
            a = str_new("", 0);
            b = str_new("", 0);
            c = s;
        } else {
            a = s;
            b = str_new("", 0);
            c = str_new("", 0);
        }
    } else {
        a = str_new(s->data, at);
        b = sep;
        c = str_new(s->data + at + sep->len, s->len - at - sep->len);
    }
    /* 元组持有引用：三个元素各 retain 一份（a/b/c 里有两个可能是入参本身）。 */
    pa_rc_inc(a);
    pa_rc_inc(b);
    pa_rc_inc(c);
    PyAdamasList* out = pa_tuple_new_filled(3, 1, (int64_t)(uintptr_t)a,
                                            (int64_t)(uintptr_t)b,
                                            (int64_t)(uintptr_t)c, 0);
    pa_rc_dec(a);
    pa_rc_dec(b);
    pa_rc_dec(c);
    return out;
}
int64_t pa_find_bytes(const char* base, int64_t n, const char* pat, int64_t m,
                        int64_t from) {
    if (m <= 0) return from <= n ? from : -1;
    if (from < 0) from = 0;
    int64_t last = n - m;
    if (from > last) return -1;
#if defined(__linux__)
    /* 长模式的重复前缀会让逐字节 memcmp 退化到 O(nm)。先保留首字节
       快速排除，再用 libc 的长模式搜索（显式长度，支持内嵌 NUL）。 */
    if (m >= 256) {
        const char* first = memchr(base + from, pat[0], (size_t)(last - from + 1));
        if (!first) return -1;
        const char* hit = memmem(first, (size_t)(n - (first - base)), pat, (size_t)m);
        return hit ? (int64_t)(hit - base) : -1;
    }
#endif
    int64_t i = from;
    while (i <= last) {
        const char* hit = (const char*)memchr(base + i, pat[0], (size_t)(last - i + 1));
        if (!hit) return -1;
        i = (int64_t)(hit - base);
        if (m == 1 || memcmp(hit, pat, (size_t)m) == 0) return i;
        ++i;
    }
    return -1;
}

/* 字节偏移 -> 码点下标。off 必须落在码点边界上（匹配结果天然满足）。 */
static int64_t cp_index_of(const PyAdamasStr* s, int64_t off) {
    if (s->pub == s->len) return off;
    return str_count_cp(s->data, off);
}

/* 已知命中 off >= bstart，且 start 是 bstart 处的码点下标：只数 [bstart, off)
   的非续字节，避免每次命中都从串首重数（P2 的 find_utf 二次退化）。
   非法 UTF-8 下索引的推进与 pub 的计数口径可能不一致，这类串（irregular）
   或索引未建到 start 时退回从头计数，数值语义与旧实现完全一致。 */
static int64_t cp_index_from(PyAdamasStr* s, int64_t start, int64_t bstart,
                             int64_t off) {
    if (s->pub == s->len) return off;  /* 全 ASCII：码点下标 == 字节偏移 */
    StrCpIndex* ix = str_cp_index_ensure(s, start);
    if (ix && !ix->irregular && ix->count > start &&
        (int64_t)ix->entries[start] == bstart)
        return start + str_count_cp(s->data + bstart, off - bstart);
    return str_count_cp(s->data, off);
}

/* find/rfind 的 start/end 按 CPython 是码点下标：先夹到 [0, pub]，再换算
   成字节偏移去匹配；匹配到的字节下标再换算回码点下标返回。 */
static int64_t sm_find_from(PyAdamasStr* s, PyAdamasStr* sub, int64_t start, int64_t end) {
    if (start < 0) start += s->pub;
    if (start < 0) start = 0;
    if (end < 0) end += s->pub;
    if (end > s->pub) end = s->pub;
    if (end < 0) end = 0;
    if (sub->len == 0) return start <= end ? start : -1;
    if (start > end) return -1;
    int64_t bstart = str_cp_to_byte(s, start);
    int64_t bend = str_cp_to_byte(s, end);
    int64_t hit = pa_find_bytes(s->data, bend, sub->data, sub->len, bstart);
    if (hit < 0) return -1;
    return cp_index_from(s, start, bstart, hit);
}

/* 单遍 capwords：不建中间词表，直接写进一个输出字符串。
   语义与 string.capwords 一致：按 ASCII 空白切词，词首大写、其余小写。 */
PyAdamasStr* pa_str_capwords(PyAdamasStr* s) {
    PyAdamasStr* out = str_alloc_raw(s->len);
    char* p = (char*)out->data;
    int64_t i = 0;
    int64_t pos = 0;
    int first = 1;
    while (i < s->len) {
        while (i < s->len && sm_is_space(s->data[i])) ++i;
        if (i >= s->len) break;
        if (!first) p[pos++] = ' ';
        first = 0;
        int lead = 1;
        while (i < s->len && !sm_is_space(s->data[i])) {
            char c = s->data[i++];
            if (lead) {
                c = sm_upper(c);
                lead = 0;
            } else {
                c = sm_lower(c);
            }
            p[pos++] = c;
        }
    }
    out->len = pos;
    p[pos] = '\0';
    return str_seal(out);  /* 空白被折叠后码点数会变，扫描算 */
}

/* ── str 方法：码点语义 ────────────────────────────────────────
   字节级的匹配（find/replace/split 的匹配本身）继续按字节做——对合法
   UTF-8，合法 needle 的字节匹配位置必然落在码点边界上（多字节序列的
   首字节不会是 0x80-0xBF）。需要换算的是「对外暴露/接收的下标」与
   「输出串的 pub」。大小写/字符类别仍只认 ASCII（已知差异，见
   compatibility.md）。 */


/* 0.952：非 ASCII 码点按「常见文字区块」判字母 —— 不是完整 Unicode 表，
   但覆盖中文/日文/韩文/希腊/西里尔/拉丁扩展等常用文字区，让
   `"中".isalpha()` 与 CPython 一致；emoji / 标点仍判 False。 */
static int cp_is_letter(uint32_t cp) {
    if (cp < 0x80) return sm_is_alpha((char)cp);
    if (cp == 0xAA || cp == 0xB5 || cp == 0xBA) return 1;
    if (cp >= 0xC0 && cp <= 0xD6) return 1;
    if (cp >= 0xD8 && cp <= 0xF6) return 1;
    if (cp >= 0xF8 && cp <= 0x2FF) return 1;
    if (cp >= 0x370 && cp <= 0x3FF) return 1;   /* 希腊 */
    if (cp >= 0x400 && cp <= 0x52F) return 1;   /* 西里尔 */
    if (cp >= 0x531 && cp <= 0x58F) return 1;   /* 亚美尼亚 */
    if (cp >= 0x5D0 && cp <= 0x5EA) return 1;   /* 希伯来 */
    if (cp >= 0x620 && cp <= 0x64A) return 1;   /* 阿拉伯 */
    if (cp >= 0x900 && cp <= 0x97F) return 1;   /* 天城文 */
    if (cp >= 0xE00 && cp <= 0xE7F) return 1;   /* 泰文 */
    if (cp >= 0x1E00 && cp <= 0x1FFF) return 1; /* 拉丁扩展附加 */
    if (cp >= 0x3040 && cp <= 0x30FF) return 1; /* 平假名/片假名 */
    if (cp >= 0x3400 && cp <= 0x4DBF) return 1; /* CJK 扩展 A */
    if (cp >= 0x4E00 && cp <= 0x9FFF) return 1; /* CJK 基本区 */
    if (cp >= 0xAC00 && cp <= 0xD7A3) return 1; /* 韩文音节 */
    if (cp >= 0xF900 && cp <= 0xFAFF) return 1; /* CJK 兼容 */
    if (cp >= 0xFF21 && cp <= 0xFF3A) return 1; /* 全角大写 */
    if (cp >= 0xFF41 && cp <= 0xFF5A) return 1; /* 全角小写 */
    if (cp >= 0x20000 && cp <= 0x2FA1F) return 1; /* CJK 扩展 B+ */
    return 0;
}

/* startswith(tuple) / endswith(tuple) 的公共逐候选匹配。
   cands 是 tuple（与 list 同一布局的 PyAdamasList）；空元组 → False
   （CPython 3.11+ 的语义，与更早的 True/TypeError 差异见 compatibility）。 */
static int64_t sm_affix_any(PyAdamasStr* s, PyAdamasList* cands, int is_end) {
    if (!cands) return 0;
    const int64_t n = cands->len;
    for (int64_t i = 0; i < n; ++i) {
        PyAdamasStr* affix = (PyAdamasStr*)(uintptr_t)cands->data[i];
        if (!affix || affix->len > s->len) continue;
        const int64_t at = is_end ? s->len - affix->len : 0;
        if (affix->len == 0) return 1;  /* 空串恒匹配（与单串形态一致） */
        if (memcmp(s->data + at, affix->data, (size_t)affix->len) == 0) return 1;
    }
    return 0;
}

/* Empty regions contain neither live descriptors nor owner references.
   Keep at most one bounded region per mutator; GC sweep can still free
   every active allocation directly. Do not mask stale accesses in ASan. */
static __thread PaTextArena* spare_text;
int pa_text_span_on, pa_region_on, pa_probe_reuse_on;

void pa_text_shutdown(void) {
    free(spare_text);
    spare_text = NULL;
}

void pa_text_release(PaTextArena* a) {
    if (!a) return;
#if !defined(__SANITIZE_ADDRESS__) && !defined(PYADAMAS_ALLOC_DEBUG)
    if (pa_region_on && !a->owner && a->capacity <= 65536 && !spare_text) {
        size_t cap = a->capacity;
        *a = (PaTextArena){.capacity=cap};
        spare_text = a;
        return;
    }
#endif
    free(a);
}

static __attribute__((cold,noinline)) PaTextArena* text_grow(PaTextArena* a, size_t need) {
    size_t cap = a ? a->capacity + a->capacity/2 : 4096;
    if (cap < need) cap = need;
    if (cap > UINT32_MAX) cap = UINT32_MAX;
    PaTextArena* b = realloc(a, sizeof(*b) + cap);
    if (!b) return NULL;
    if (!a) *b = (PaTextArena){0};
    b->capacity = cap;
    return b;
}

PaTextArena* pa_text_reserve(PaTextArena* a, size_t extra) {
    if (!a && spare_text && extra <= spare_text->capacity) {
        a = spare_text;
        spare_text = NULL;
        return a;
    }
    size_t used = a ? a->used : 0;
    if (extra > UINT32_MAX - used) return NULL;
    if (a && used + extra <= a->capacity) return a;
    return text_grow(a, used + extra);
}

static inline void split_add(PyAdamasList* out, const char* bytes, int64_t n, int packed) {
    if (packed) pa_strvec_push_span(out, bytes, n);
    else sm_push_str(out, str_new(bytes, n));
}

/* One tokenizer, two storage policies. Only nonescaping outputs may pack. */
static int64_t sm_split_to(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int packed) {
    if (op == 8) {
        // 先数一遍词数，按精确容量建表，避免 append 过程中的 realloc。
        int64_t count = 0;
        int64_t i = 0;
        while (i < s->len) {
            while (i < s->len && sm_is_space(s->data[i])) ++i;
            if (i >= s->len) break;
            ++count;
            while (i < s->len && !sm_is_space(s->data[i])) ++i;
        }
        PyAdamasList* out = pa_list_new(count, 1);
        // 循环里每个 str_new 都是一次 GC 分配点，out 只在这个 C 局部
        // 变量里 —— RAII 守卫挂根，不再手工配对 unpin。
        PA_PIN_SCOPE(out);
        i = 0;
        while (i < s->len) {
            while (i < s->len && sm_is_space(s->data[i])) ++i;
            if (i >= s->len) break;
            int64_t b = i;
            while (i < s->len && !sm_is_space(s->data[i])) ++i;
            split_add(out, s->data + b, i - b, packed);
        }
        PA_PIN_RELEASE(out);
        return (int64_t)out;
    }
    { /* split(sep, maxsplit) */
        PyAdamasStr* sep = (PyAdamasStr*)a0;
        int64_t maxsplit = a1;
        if (sep->len == 0) pa_raise_c("ValueError", "empty separator");
        // 短分隔符走 memchr；单遍填充，容量从 8 起（常见 2-6 段不 realloc）。
        PyAdamasList* out = pa_list_new(8, 1);
        // 同 split() 按空白：str_new 在循环里触发主收集时 out 必须可见。
        PA_PIN_SCOPE(out);
        int64_t i = 0;
        int64_t done = 0;
        while (i <= s->len) {
            if (maxsplit >= 0 && done >= maxsplit) break;
            int64_t j = pa_find_bytes(s->data, s->len, sep->data, sep->len, i);
            if (j < 0) break;
            split_add(out, s->data + i, j - i, packed);
            i = j + sep->len;
            ++done;
        }
        split_add(out, s->data + i, s->len - i, packed);
        PA_PIN_RELEASE(out);
        return (int64_t)out;
    }
}

int64_t pa_strvec_split(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2) {
    (void)a2;
    return sm_split_to(s, op, a0, a1, pa_strvec_enabled);
}

/* A span is length-delimited, not a C string. Preflight the complete
   split before publishing any offsets. A failed proof keeps the copying
   tokenizer, including its exceptions and arbitrary-width fields. */
static PyAdamasList* split_spans(PyAdamasStr* src, int64_t op, PyAdamasStr* sep, int64_t limit) {
    if (!pa_text_span_on || src->len < 256 || src->len > UINT32_MAX ||
        (op == 9 && (!sep || !sep->len)) || pa_rc_atomic_enabled) return NULL;
    PyAdamasRc* h = (PyAdamasRc*)src - 1;
    if (h->rc != PYADAMAS_RC_IMMORTAL && (pa_str_is_view(h) ||
        !(h->marked & (PYADAMAS_RC_UNTRACKED | PYADAMAS_RC_LEAF)))) return NULL;
    PyAdamasList* out = NULL;
    int64_t count = 0;
    for (int pass=0; pass<2; ++pass) {
        int64_t start = 0, fields = 0, retained = 0;
        while (start <= src->len) {
            int64_t end;
            if (op == 8) {
                while (start < src->len && sm_is_space(src->data[start])) ++start;
                if (start == src->len) break;
                end = start;
                while (end < src->len && !sm_is_space(src->data[end])) ++end;
            } else {
                end = limit < 0 || fields < limit ? pa_find_bytes(src->data, src->len, sep->data, sep->len, start) : -1;
                if (end < 0) end = src->len;
            }
            int64_t n = end-start;
            if (!pass) {
                if (n > INT16_MAX) return NULL;
                retained += n;
            } else {
                int64_t pub = src->pub == src->len ? n : str_count_cp(src->data+start, n);
                out->data[fields] = pa_text_word((size_t)start, n, pub);
            }
            ++fields;
            if (end == src->len) break;
            start = end + (op == 8 ? 1 : sep->len);
        }
        if (!pass) {
            if (fields < 16 || 2*(retained + 8*fields) < src->len) return NULL;
            if (h->rc != PYADAMAS_RC_IMMORTAL && h->size > 2*(retained + 8*fields + 32)) return NULL;
            count = fields;
            pa_rc_inc(src);
            out = pa_list_new(count, 1);
            PaTextArena* a = calloc(1, sizeof(*a));
            if (!a) panic_c("out of memory");
            a->owner = src;
            out->heap_bits = (uint64_t*)a;
            out->elem_kind = PA_STRVEC_KIND;
        }
    }
    out->len = count;
    return out;
}

int64_t pa_strvec_split_read(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2) {
    PyAdamasList* spans = split_spans(s, op, (PyAdamasStr*)(uintptr_t)a0, a1);
    return spans ? (int64_t)(uintptr_t)spans : pa_strvec_split(s, op, a0, a1, a2);
}

static PyAdamasStr* sm_join_packed(PyAdamasStr* sep, PyAdamasList* parts) {
    PaTextArena* arena = (PaTextArena*)parts->heap_bits;
    PyAdamasStr tmp;
    int64_t total = 0, pub = 0;
    for (int64_t i=0; i<parts->len; ++i) {
        const PyAdamasStr* item = pa_text_read(arena, parts->data[i], &tmp);
        total += item->len + (i ? sep->len : 0);
        if (total > UINT32_MAX) panic_c("string too large");
        pub += item->pub + (i ? sep->pub : 0);
    }
    PyAdamasStr* out = str_alloc_raw(total);
    char* p = (char*)out->data;
    for (int64_t i=0; i<parts->len; ++i) {
        const PyAdamasStr* item = pa_text_read(arena, parts->data[i], &tmp);
        if (i && sep->len) { memcpy(p, sep->data, (size_t)sep->len); p += sep->len; }
        memcpy(p, item->data, (size_t)item->len);
        p += item->len;
    }
    return str_seal_n(out, pub);
}

int64_t pa_str_method(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2) {
    switch (op) {
        case 0:   /* upper */
        case 1: { /* lower */
            PyAdamasStr* out = str_alloc_raw(s->len);
            char* p = (char*)out->data;
            for (int64_t i = 0; i < s->len; ++i)
                p[i] = op == 0 ? sm_upper(s->data[i]) : sm_lower(s->data[i]);
            return (int64_t)str_seal_n(out, s->pub);
        }
        case 2:   /* strip */
        case 3:   /* lstrip */
        case 4:   /* rstrip */
        case 5:   /* strip(chars) */
        case 6:   /* lstrip(chars) */
        case 7: { /* rstrip(chars) */
            PyAdamasStr* chars = (PyAdamasStr*)a0;
            int left = op == 2 || op == 3 || op == 5 || op == 6;
            int right = op == 2 || op == 4 || op == 5 || op == 7;
            int64_t b = 0, e = s->len, nb = 0, ne = s->pub;
            /* chars 按码点集合匹配：否则 strip("中") 永远剥不掉多字节字符。
               默认空白仍只认 ASCII 六种（CPython 还认 Unicode 空白，属已知差异）。 */
            if (left) {
                while (b < e) {
                    int n = 0;
                    uint32_t cp = str_cp_at(s, b, &n);
                    if (chars ? cp_in_cp_set(cp, chars) : (cp < 0x80 && sm_is_space((char)cp))) {
                        b += n;
                        ++nb;
                    } else {
                        break;
                    }
                }
            }
            if (right) {
                while (e > b) {
                    int64_t off = str_prev_cp(s, e);
                    int n = 0;
                    uint32_t cp = str_cp_at(s, off, &n);
                    if (chars ? cp_in_cp_set(cp, chars) : (cp < 0x80 && sm_is_space((char)cp))) {
                        e = off;
                        --ne;
                    } else {
                        break;
                    }
                }
            }
            /* 没有可剥离的字符时按 CPython 的做法直接共享原串。 */
            if (b == 0 && e == s->len) {
                pa_rc_inc(s);
                return (int64_t)s;
            }
            PyAdamasStr* out = str_alloc_raw(e - b);
            if (e > b) memcpy((char*)out->data, s->data + b, (size_t)(e - b));
            return (int64_t)str_seal_n(out, ne - nb);
        }
        case 8: case 9: return sm_split_to(s, op, a0, a1, 0);
        case 10: { /* join(parts) */
            PyAdamasList* parts = (PyAdamasList*)a0;
            if (parts->elem_kind == PA_STRVEC_KIND) return (int64_t)sm_join_packed(s, parts);
            /* 空分隔符拼单个元素等价于原串；CPython 也返回同一对象。 */
            if (parts->len == 1 && s->len == 0) {
                PyAdamasStr* only = (PyAdamasStr*)parts->data[0];
                pa_rc_inc(only);
                return (int64_t)only;
            }
            /* 全单字节元素快路径（PYADAMAS_JOIN_FLAT=0 回退）。
               len==1 的 str 只可能是单字节：结果字节数 = 元素数，码点数也
               = 元素数（pub 不变量：空串才有 pub==0，len==1 的串 pub 必为 1）。
               于是省掉「先求和再填充」的第一遍：按 npart 直接分配、一遍填充；
               一旦遇到 len != 1 就释放半成品、落回通用两遍路径。 */
            if (__builtin_expect(pa_rt_join_flat != 0 && s->len == 0, 1) &&
                parts->len > 0) {
                const int64_t npart = parts->len;
                const int64_t* pd = parts->data;
                /* 首元素不是单字节就直接走通用路径：常见形态元素长度一致，避免
                   「join 多字符串」白付一次分配+回收。 */
                if (((const PyAdamasStr*)pd[0])->len == 1) {
                    PyAdamasStr* out = str_alloc_raw(npart);
                    char* w = (char*)out->data;
                    int64_t i = 0;
                    for (; i < npart; ++i) {
                        const PyAdamasStr* part = (const PyAdamasStr*)pd[i];
                        if (__builtin_expect(part->len != 1, 0)) break;
                        w[i] = part->data[0];
                    }
                    if (__builtin_expect(i == npart, 1))
                        return (int64_t)str_seal_n(out, npart);
                    pa_rc_dec(out);
                }
            }
            int64_t total = 0, total_cp = 0;
            for (int64_t i = 0; i < parts->len; ++i) {
                PyAdamasStr* part = (PyAdamasStr*)parts->data[i];
                total += part->len;
                total_cp += part->pub;
            }
            if (parts->len > 1) {
                total += s->len * (parts->len - 1);
                total_cp += s->pub * (parts->len - 1);
            }
            PyAdamasStr* out = str_alloc_raw(total);
            sm_join_fill(out, parts, s);
            return (int64_t)str_seal_n(out, total_cp);
        }
        case 11: { /* replace(old, new, count) */
            PyAdamasStr* old = (PyAdamasStr*)a0;
            PyAdamasStr* nw = (PyAdamasStr*)a1;
            int64_t count = a2;
            // 先数出现次数（空 old 特殊：在每对码点之间插入，所以是 pub+1 个位置）
            int64_t hits = 0;
            if (old->len == 0) {
                hits = s->pub + 1;
                if (count >= 0 && hits > count) hits = count;
            } else if (count == 0) {
                /* CPython 语义：count == 0 表示一次都不替换（负数是全部）。
                   以前这里先 ++hits 再比 count，count==0 会替换一次（静默错值）。 */
                hits = 0;
            } else {
                int64_t i = 0;
                while (i + old->len <= s->len) {
                    int64_t j = pa_find_bytes(s->data, s->len, old->data,
                                                old->len, i);
                    if (j < 0) break;
                    ++hits;
                    if (count >= 0 && hits >= count) break;
                    i = j + old->len;
                }
            }
            int64_t newlen = s->len + hits * (nw->len - old->len);
            if (old->len == 0 && s->len > 0) newlen = s->len + hits * nw->len;
            /* 码点数：非空 old 时命中次数与码点数无关，直接算；空 old 是逐码点
               插入，码点数 = s->pub + hits×nw->pub。 */
            int64_t newcp;
            if (old->len == 0) newcp = s->pub + hits * nw->pub;
            else newcp = s->pub + hits * (nw->pub - old->pub);
            PyAdamasStr* out = str_alloc_raw(newlen);
            char* p = (char*)out->data;
            int64_t pos = 0, used = 0, i = 0;
            if (old->len == 0) {
                /* 空 old：在每对码点之间插入 new（以前是逐字节，会把多字节
                   序列切开）。 */
                int64_t off = 0;
                while (off < s->len) {
                    if (used < hits) {
                        memcpy(p + pos, nw->data, (size_t)nw->len);
                        pos += nw->len;
                        ++used;
                    }
                    int n = str_seq_len((unsigned char)s->data[off]);
                    memcpy(p + pos, s->data + off, (size_t)n);
                    pos += n;
                    off += n;
                }
                if (used < hits) {
                    memcpy(p + pos, nw->data, (size_t)nw->len);
                    pos += nw->len;
                    ++used;
                }
            } else {
                while (i < s->len) {
                    if (used >= hits || i + old->len > s->len) {
                        memcpy(p + pos, s->data + i, (size_t)(s->len - i));
                        pos += s->len - i;
                        break;
                    }
                    int64_t j = pa_find_bytes(s->data, s->len, old->data,
                                                old->len, i);
                    if (j < 0) {
                        memcpy(p + pos, s->data + i, (size_t)(s->len - i));
                        pos += s->len - i;
                        break;
                    }
                    if (j > i) {
                        memcpy(p + pos, s->data + i, (size_t)(j - i));
                        pos += j - i;
                        i = j;
                    }
                    if (memcmp(s->data + i, old->data, (size_t)old->len) == 0) {
                        memcpy(p + pos, nw->data, (size_t)nw->len);
                        pos += nw->len;
                        i += old->len;
                        ++used;
                    } else {
                        p[pos++] = s->data[i++];
                    }
                }
            }
            return (int64_t)str_seal_n(out, newcp);
        }
        case 12: { /* find(sub, start, end) */
            return sm_find_from(s, (PyAdamasStr*)a0, a1, a2);
        }
        case 13: { /* rfind */
            PyAdamasStr* sub = (PyAdamasStr*)a0;
            int64_t start = a1, end = a2;
            if (start < 0) start += s->pub;
            if (start < 0) start = 0;
            if (end < 0) end += s->pub;
            if (end > s->pub) end = s->pub;
            if (end < 0) end = 0;
            if (sub->len == 0) return end >= start ? end : -1;
            if (start > end) return -1;
            int64_t bstart = str_cp_to_byte(s, start);
            int64_t bend = str_cp_to_byte(s, end);
            for (int64_t i = bend - sub->len; i >= bstart; --i) {
                /* 起点必须落在码点边界上，否则会从续字节里开始比。 */
                if (((unsigned char)s->data[i] & 0xC0) == 0x80) continue;
                if (memcmp(s->data + i, sub->data, (size_t)sub->len) == 0)
                    return cp_index_of(s, i);
            }
            return -1;
        }
        case 14:   /* startswith */
        case 15: { /* endswith */
            PyAdamasStr* affix = (PyAdamasStr*)a0;
            if (affix->len > s->len) return 0;
            if (op == 14)
                return memcmp(s->data, affix->data, (size_t)affix->len) == 0 ? 1 : 0;
            return memcmp(s->data + s->len - affix->len, affix->data,
                          (size_t)affix->len) == 0
                       ? 1
                       : 0;
        }
        case 16: { /* count(sub) ——此后也接受 start/end（CPython 口径） */
            /* 与 find 同口径的码点下标夹取（start 不设上界：start > pub
               时按空窗口处理，与 CPython 的 ADJUST_INDICES 一致）；空子串
               计数为 end - start + 1。 */
            PyAdamasStr* sub = (PyAdamasStr*)a0;
            int64_t start = a1, end = a2;
            if (start < 0) start += s->pub;
            if (start < 0) start = 0;
            if (end < 0) end += s->pub;
            if (end > s->pub) end = s->pub;
            if (end < 0) end = 0;
            if (start > end) return 0;
            if (sub->len == 0) return end - start + 1;
            int64_t bstart = str_cp_to_byte(s, start);
            int64_t bend = str_cp_to_byte(s, end);
            int64_t n = 0, i = bstart;
            for (;;) {
                int64_t j = pa_find_bytes(s->data, bend, sub->data, sub->len, i);
                if (j < 0) break;
                ++n;
                i = j + sub->len;
            }
            return n;
        }
        case 17: { /* zfill(width) */
            int64_t width = a0;
            if (width <= s->pub) return (int64_t)str_new(s->data, s->len);
            int64_t pad = width - s->pub;
            PyAdamasStr* out = str_alloc_raw(s->len + pad);
            char* p = (char*)out->data;
            int64_t pos = 0;
            int64_t start = 0;
            if (s->len > 0 && (s->data[0] == '+' || s->data[0] == '-')) {
                p[pos++] = s->data[0];
                start = 1;
            }
            for (int64_t i = 0; i < pad; ++i) p[pos++] = '0';
            memcpy(p + pos, s->data + start, (size_t)(s->len - start));
            return (int64_t)str_seal_n(out, width);
        }
        case 18:   /* ljust(width, fill) */
        case 19:   /* rjust */
        case 20: { /* center */
            int64_t width = a0;
            PyAdamasStr* fill = (PyAdamasStr*)a1;
            char fbuf[4];
            int flen = 1;
            fbuf[0] = ' ';
            if (fill) {
                if (fill->pub != 1)
                    pa_raise_c("TypeError", "The fill character must be exactly one character long");
                flen = 0;
                uint32_t cp = str_cp_at(fill, 0, &flen);
                str_cp_encode(cp, fbuf);
            }
            if (width <= s->pub) return (int64_t)str_new(s->data, s->len);
            int64_t pad = width - s->pub;
            /* center：CPython 是 left = pad/2 + (pad & width & 1)，宽度与余量
               都为奇数时多出的一个补在左侧（"中文".center(3,"·") == "·中文"）。 */
            int64_t left = op == 18 ? 0
                          : op == 19 ? pad
                          : pad / 2 + (pad & width & 1);
            int64_t right = pad - left;
            PyAdamasStr* out = str_alloc_raw(s->len + (int64_t)(left + right) * flen);
            char* p = (char*)out->data;
            int64_t pos = 0;
            for (int64_t i = 0; i < left; ++i) {
                memcpy(p + pos, fbuf, (size_t)flen);
                pos += flen;
            }
            memcpy(p + pos, s->data, (size_t)s->len);
            pos += s->len;
            for (int64_t i = 0; i < right; ++i) {
                memcpy(p + pos, fbuf, (size_t)flen);
                pos += flen;
            }
            return (int64_t)str_seal_n(out, width);
        }
        case 21: { /* capitalize */
            /* 只有 ASCII 字节会被改大小写；多字节序列的续字节 sm_upper 原样返回，
               所以按字节循环不会破坏 UTF-8。pub 不变。 */
            PyAdamasStr* out = str_alloc_raw(s->len);
            char* p = (char*)out->data;
            for (int64_t i = 0; i < s->len; ++i)
                p[i] = i == 0 ? sm_upper(s->data[i]) : sm_lower(s->data[i]);
            return (int64_t)str_seal_n(out, s->pub);
        }
        case 22: { /* title */
            /* 必须逐码点判词边界：按字节时非 ASCII 的续字节会被当成「非字母」
               反复重置词边界，多字节字符会被拆着改。 */
            PyAdamasStr* out = str_alloc_raw(s->len);
            char* p = (char*)out->data;
            int word = 1;
            int64_t off = 0;
            while (off < s->len) {
                int n = str_seq_len((unsigned char)s->data[off]);
                if (n == 1) {
                    char c = s->data[off];
                    p[off] = word ? sm_upper(c) : sm_lower(c);
                    word = !sm_is_alpha(c);
                } else {
                    memcpy(p + off, s->data + off, (size_t)n);
                    word = 0;  /* 非 ASCII 码点按「非字母」处理（已知差异） */
                }
                off += n;
            }
            return (int64_t)str_seal_n(out, s->pub);
        }
        case 36: { /* swapcase */
            /* 与 capitalize/title 同口径：只改 ASCII 字节；多字节序列的续字节
               sm_* 原样返回，按字节循环不会破坏 UTF-8。pub 不变。 */
            PyAdamasStr* out = str_alloc_raw(s->len);
            char* p = (char*)out->data;
            for (int64_t i = 0; i < s->len; ++i) {
                char c = s->data[i];
                if (c >= 'a' && c <= 'z') p[i] = sm_upper(c);
                else if (c >= 'A' && c <= 'Z') p[i] = sm_lower(c);
                else p[i] = c;
            }
            return (int64_t)str_seal_n(out, s->pub);
        }
        case 37: { /* expandtabs */
            /* 制表符展开：列号按**码点**推进（与 CPython 一致）；tabsize <= 0
               时制表符被去掉；非 ASCII 字节原样透传。 */
            int64_t tabs = a0;
            if (tabs < 0) tabs = 0;
            const int64_t per = tabs > 0 ? tabs : 1;
            char* buf = (char*)malloc((size_t)(s->len * per + 16));
            if (!buf) panic_c("expandtabs: out of memory");
            int64_t o = 0, col = 0;
            for (int64_t i = 0; i < s->len; ++i) {
                unsigned char ch = (unsigned char)s->data[i];
                if (ch == '\t') {
                    if (tabs > 0) {
                        int64_t n = tabs - (col % tabs);
                        for (int64_t k = 0; k < n; ++k) buf[o++] = ' ';
                        col += n;
                    }
                } else {
                    buf[o++] = (char)ch;
                    if (ch == '\n' || ch == '\r')
                        col = 0;  /* 换行后列号归零（与 CPython 一致） */
                    else if ((ch & 0xC0) != 0x80)
                        ++col;  /* 续字节不推进列 */
                }
            }
            PyAdamasStr* out = str_alloc_raw(o);
            if (o) memcpy((char*)out->data, buf, (size_t)o);
            free(buf);
            return (int64_t)str_seal(out);
        }
        case 38: { /* translate(table)：按码点查表替换/删除（表 dict[int, str|None|int]） */
            PyAdamasDict* table = (PyAdamasDict*)(uintptr_t)a0;
            if (!table) { pa_rc_inc(s); return (int64_t)(uintptr_t)s; }
            int64_t cap = s->len + 16;
            char* buf = (char*)malloc((size_t)cap);
            if (!buf) panic_c("translate: out of memory");
            int64_t o = 0;
            int64_t off = 0;
            while (off < s->len) {
                int n = 0;
                uint32_t cp = str_cp_at(s, off, &n);
                if (pa_dict_contains(table, (int64_t)cp)) {
                    int64_t v = pa_dict_get(table, (int64_t)cp);
                    int tr_del = 0;
                    int tr_int = 0;
                    int64_t tr_iv = 0;
                    PyAdamasStr* tr_rs = NULL;
                    if (table->val_own == 2) {
                        /* 动态值域：None 是 JSONNULL 单例盒，bool/int 可能是
                           盒（JSONBOOL/ANYINT）或裸整数；其它堆值必须是 str。 */
                        if (pa_any_is_none(v)) {
                            tr_del = 1;
                        } else if (pa_any_intlike_box_value(v, &tr_iv)) {
                            tr_int = 1;
                        } else if (pa_unknown_is_heap(v)) {
                            int64_t pv = v;
                            if (pa_nanbox_is_ptr(pv)) pv = pa_nanbox_untag_ptr(pv);
                            PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)
                                ((uint64_t)pv - (uint64_t)PYADAMAS_RC_HDR);
                            if (h->kind != PYADAMAS_RC_STR) {
                                free(buf);
                                pa_raise_c("TypeError",
                                    "character mapping must return integer, None or str");
                            }
                            tr_rs = (PyAdamasStr*)(uintptr_t)pv;
                        } else {
                            tr_iv = v;
                            tr_int = 1;
                        }
                    } else if (table->val_own == 1) {
                        if (v == 0) {
                            tr_del = 1;
                        } else {
                            PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)
                                ((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
                            if (h->kind != PYADAMAS_RC_STR) {
                                free(buf);
                                pa_raise_c("TypeError",
                                    "character mapping must return integer, None or str");
                            }
                            tr_rs = (PyAdamasStr*)(uintptr_t)v;
                        }
                    } else {
                        /* 静态标量域：raw 0 是整数码点 0（输出 NUL），不是删除。 */
                        tr_iv = v;
                        tr_int = 1;
                    }
                    if (tr_del) { off += n; continue; }
                    if (tr_rs) {
                        while (o + tr_rs->len + 1 > cap) {
                            cap *= 2;
                            buf = (char*)realloc(buf, (size_t)cap);
                            if (!buf) panic_c("translate: out of memory");
                        }
                        memcpy(buf + o, tr_rs->data, (size_t)tr_rs->len);
                        o += tr_rs->len;
                    } else if (tr_int) {
                        char eb[8];
                        int en = str_cp_encode((uint32_t)tr_iv, eb);
                        while (o + en + 1 > cap) {
                            cap *= 2;
                            buf = (char*)realloc(buf, (size_t)cap);
                            if (!buf) panic_c("translate: out of memory");
                        }
                        memcpy(buf + o, eb, (size_t)en);
                        o += en;
                    }
                } else {
                    while (o + n + 1 > cap) {
                        cap *= 2;
                        buf = (char*)realloc(buf, (size_t)cap);
                        if (!buf) panic_c("translate: out of memory");
                    }
                    memcpy(buf + o, s->data + off, (size_t)n);
                    o += n;
                }
                off += n;
            }
            PyAdamasStr* out = str_alloc_raw(o);
            if (o) memcpy((char*)out->data, buf, (size_t)o);
            free(buf);
            return (int64_t)str_seal(out);
        }
        case 39: { /* rsplit(sep, maxsplit)：从右往左找分隔符，结果顺序仍从左到右 */
            PyAdamasStr* sep = (PyAdamasStr*)a0;
            int64_t maxsplit = a1;
            if (sep->len == 0) pa_raise_c("ValueError", "empty separator");
            /* 先从右往左记录至多 maxsplit 个分隔符位置（倒序），再翻转成升序。 */
            int64_t m = 0;
            int64_t* marks = NULL;
            int64_t pos = s->len;
            while (maxsplit < 0 || m < maxsplit) {
                if (pos < sep->len) break;
                int64_t k = -1;
                for (int64_t i = pos - sep->len; i >= 0; --i) {
                    if (memcmp(s->data + i, sep->data, (size_t)sep->len) == 0) {
                        k = i;
                        break;
                    }
                }
                if (k < 0) break;
                int64_t* nm = (int64_t*)realloc(marks, (size_t)(m + 1) * sizeof(int64_t));
                if (!nm) panic_c("rsplit: out of memory");
                marks = nm;
                marks[m++] = k;
                pos = k;
            }
            for (int64_t i = 0, j = m - 1; i < j; ++i, --j) {
                int64_t tmp = marks[i];
                marks[i] = marks[j];
                marks[j] = tmp;
            }
            PyAdamasList* out = pa_list_new(8, 1);
            PA_PIN_SCOPE(out);
            int64_t start = 0;
            for (int64_t i = 0; i < m; ++i) {
                sm_push_str(out, str_new(s->data + start, marks[i] - start));
                start = marks[i] + sep->len;
            }
            sm_push_str(out, str_new(s->data + start, s->len - start));
            free(marks);
            PA_PIN_RELEASE(out);
            return (int64_t)out;
        }
        case 40: { /* split(None, maxsplit)：按空白切，至多 maxsplit 次，剩余整段保留 */
            int64_t maxsplit = a0;
            PyAdamasList* out = pa_list_new(8, 1);
            PA_PIN_SCOPE(out);
            int64_t i = 0, n = s->len, done = 0;
            while (i < n && ((unsigned char)s->data[i] == ' ' || (unsigned char)s->data[i] == '\t' ||
                             (unsigned char)s->data[i] == '\n' || (unsigned char)s->data[i] == '\r' ||
                             (unsigned char)s->data[i] == '\f' || (unsigned char)s->data[i] == '\v'))
                ++i;
            while (i < n && (maxsplit < 0 || done < maxsplit)) {
                int64_t j = i;
                while (j < n && !((unsigned char)s->data[j] == ' ' || (unsigned char)s->data[j] == '\t' ||
                                  (unsigned char)s->data[j] == '\n' || (unsigned char)s->data[j] == '\r' ||
                                  (unsigned char)s->data[j] == '\f' || (unsigned char)s->data[j] == '\v'))
                    ++j;
                sm_push_str(out, str_new(s->data + i, j - i));
                ++done;
                while (j < n && ((unsigned char)s->data[j] == ' ' || (unsigned char)s->data[j] == '\t' ||
                                 (unsigned char)s->data[j] == '\n' || (unsigned char)s->data[j] == '\r' ||
                                 (unsigned char)s->data[j] == '\f' || (unsigned char)s->data[j] == '\v'))
                    ++j;
                i = j;
            }
            if (i < n) {
                /* maxsplit 触顶后的剩余段：CPython 只剥前导空白，**保留尾部空白**
                   （"  a  b  ".split(None, 0) == ["a  b  "]）。 */
                sm_push_str(out, str_new(s->data + i, n - i));
            }
            PA_PIN_RELEASE(out);
            return (int64_t)out;
        }
        case 41: { /* rsplit(None, maxsplit)：从右往左按空白切，剩余整段保留（只剥尾部空白） */
            int64_t maxsplit = a0;
            PyAdamasList* out = pa_list_new(8, 1);
            PA_PIN_SCOPE(out);
            int64_t n = s->len, e = n, done = 0;
#define PA_IS_SP(c) ((unsigned char)(c) == ' ' || (unsigned char)(c) == '\t' || \
                     (unsigned char)(c) == '\n' || (unsigned char)(c) == '\r' || \
                     (unsigned char)(c) == '\f' || (unsigned char)(c) == '\v')
            while (e > 0 && PA_IS_SP(s->data[e - 1])) --e;
            int64_t cap = 8, cnt = 0;
            int64_t* starts = (int64_t*)malloc((size_t)cap * sizeof(int64_t));
            int64_t* ends = (int64_t*)malloc((size_t)cap * sizeof(int64_t));
            if (!starts || !ends) panic_c("rsplit: out of memory");
            while (e > 0 && (maxsplit < 0 || done < maxsplit)) {
                int64_t a = e;
                while (a > 0 && !PA_IS_SP(s->data[a - 1])) --a;
                if (cnt == cap) {
                    cap *= 2;
                    starts = (int64_t*)realloc(starts, (size_t)cap * sizeof(int64_t));
                    ends = (int64_t*)realloc(ends, (size_t)cap * sizeof(int64_t));
                    if (!starts || !ends) panic_c("rsplit: out of memory");
                }
                starts[cnt] = a;
                ends[cnt] = e;
                ++cnt;
                ++done;
                e = a;
                while (e > 0 && PA_IS_SP(s->data[e - 1])) --e;
            }
            if (e > 0) {
                /* maxsplit 触顶：剩余段保留前导空白，尾部空白已在上面的跳过中剥离 */
                sm_push_str(out, str_new(s->data, e));
            }
            for (int64_t i = cnt - 1; i >= 0; --i)
                sm_push_str(out, str_new(s->data + starts[i], ends[i] - starts[i]));
            free(starts);
            free(ends);
#undef PA_IS_SP
            PA_PIN_RELEASE(out);
            return (int64_t)out;
        }
        case 23:   /* isdigit */
        case 24:   /* isalpha */
        case 25:   /* isspace */
        case 26:   /* isupper */
        case 27:   /* islower */
        case 28: { /* isalnum */
            if (s->pub == 0) return 0;
            int cased = 0;
            int64_t off = 0;
            while (off < s->len) {
                int n = 0;
                uint32_t cp = str_cp_at(s, off, &n);
                /* 非 ASCII 码点按「非字母/非数字/非空白」处理（已知差异，
                   见 compatibility.md）；对 isupper/islower 它不影响 cased。 */
                char c = cp < 0x80 ? (char)cp : (char)1;
                // 0.952：非 ASCII 走 Unicode 字母区块表（isalpha/isalnum 用）。
                const int uni_alpha = cp_is_letter(cp);
                int ok = 0;
                switch (op) {
                    case 23: ok = sm_is_digit(c); break;
                    case 24: ok = cp < 0x80 ? sm_is_alpha(c) : uni_alpha; break;
                    case 25: ok = sm_is_space(c); break;
                    case 26:
                        if (sm_is_alpha(c)) {
                            ++cased;
                            ok = !(c >= 'a' && c <= 'z');
                        } else {
                            ok = 1;
                        }
                        break;
                    case 27:
                        if (sm_is_alpha(c)) {
                            ++cased;
                            ok = !(c >= 'A' && c <= 'Z');
                        } else {
                            ok = 1;
                        }
                        break;
                    default: ok = cp < 0x80 ? sm_is_alnum(c) : uni_alpha; break;
                }
                if (!ok) return 0;
                off += n;
            }
            if ((op == 26 || op == 27) && cased == 0) return 0;
            return 1;
        }
        case 29:   /* removeprefix */
        case 30: { /* removesuffix */
            PyAdamasStr* affix = (PyAdamasStr*)a0;
            if (affix->len > s->len) return (int64_t)str_new(s->data, s->len);
            if (op == 29) {
                if (memcmp(s->data, affix->data, (size_t)affix->len) != 0)
                    return (int64_t)str_new(s->data, s->len);
                PyAdamasStr* out = str_alloc_raw(s->len - affix->len);
                if (s->len > affix->len)
                    memcpy((char*)out->data, s->data + affix->len,
                           (size_t)(s->len - affix->len));
                return (int64_t)str_seal_n(out, s->pub - affix->pub);
            }
            if (memcmp(s->data + s->len - affix->len, affix->data,
                       (size_t)affix->len) != 0)
                return (int64_t)str_new(s->data, s->len);
            PyAdamasStr* out = str_alloc_raw(s->len - affix->len);
            if (s->len > affix->len)
                memcpy((char*)out->data, s->data, (size_t)(s->len - affix->len));
            return (int64_t)str_seal_n(out, s->pub - affix->pub);
        }
        case 31: { /* splitlines */
            PyAdamasList* out = pa_list_new(4, 1);
            // 每个换行点一次 str_new：out 只在本帧 C 局部里，用 RAII 挂根。
            PA_PIN_SCOPE(out);
            int64_t b = 0, i = 0;
            while (i < s->len) {
                char c = s->data[i];
                if (c == '\n' || c == '\r') {
                    sm_push_str(out, str_new(s->data + b, i - b));
                    if (c == '\r' && i + 1 < s->len && s->data[i + 1] == '\n') ++i;
                    ++i;
                    b = i;
                } else {
                    ++i;
                }
            }
            if (b < s->len) sm_push_str(out, str_new(s->data + b, s->len - b));
            PA_PIN_RELEASE(out);
            return (int64_t)out;
        }
        case 32: /* encode：str -> bytes 的真实转换（S2） */
            return (int64_t)pa_str_encode(s);
        case 35: { /* rindex：rfind + 找不到抛 ValueError */
            PyAdamasStr* sub = (PyAdamasStr*)a0;
            int64_t start = a1, end = a2;
            if (start < 0) start += s->pub;
            if (start < 0) start = 0;
            if (end < 0) end += s->pub;
            if (end > s->pub) end = s->pub;
            if (end < 0) end = 0;
            if (sub->len == 0 && end >= start) return end;
            if (start <= end) {
                int64_t bstart = str_cp_to_byte(s, start);
                int64_t bend = str_cp_to_byte(s, end);
                for (int64_t i = bend - sub->len; i >= bstart; --i) {
                    if (((unsigned char)s->data[i] & 0xC0) == 0x80) continue;
                    if (memcmp(s->data + i, sub->data, (size_t)sub->len) == 0)
                        return cp_index_of(s, i);
                }
            }
            pa_raise_c("ValueError", "substring not found");
            return -1;
        }
        case 34: { /* isascii：所有码点 < 0x80 */
            int64_t off = 0;
            while (off < s->len) {
                int n = 0;
                if (str_cp_at(s, off, &n) >= 0x80) return 0;
                off += n;
            }
            return 1;
        }
        case 42:   /* startswith(tuple) */
        case 43: { /* endswith(tuple) */
            return sm_affix_any(s, (PyAdamasList*)(uintptr_t)a0, op == 43);
        }
        case 44: /* join(parts) + 释放 parts 引用（所有权转交；见 sm_join_owned）。 */
            return sm_join_owned(s, (PyAdamasList*)(uintptr_t)a0);
        /* builder 收尾（同样转交 builder 引用；见 pa_sb_finish）。降级器
           只在空分隔符 + 全 str 元素 + 列表不逃逸的形状下发出。 */
        case 45: /* builder 收尾 */
            return pa_sb_finish((PyAdamasList*)(uintptr_t)a0);
        /* pub 按「码点-字节差」累计的 builder 收尾（PYADAMAS_SB_PUBDELTA，
           与 pa_sb_append2 配对；见 rt_list.c 的 pa_sb_finish2）。 */
        case 46: /* builder 字节+码点差 */
            return pa_sb_finish2((PyAdamasList*)(uintptr_t)a0);
        default:
            pa_raise_c("ValueError", "unknown string method");
    }
    return 0;
}

/* ── bytes 方法：字节语义（与 str 分家） ────────────────────────
   bytes 的 len/索引/切片/方法全部按字节，与改动前逐字节一致；pub 恒等于
   字节数。大小写/字符类别本来就只有 ASCII 映射，字节版与码点版在 ASCII
   上等价，但 strip(chars)/find 下标/宽度这些必须走字节口径。 */
int64_t pa_bytes_method(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2) {
    switch (op) {
        case 21: /* capitalize */
        case 22: /* title */
        case 36: /* swapcase */
            /* ASCII 字节语义与 str 的 ASCII 部分一致：借道，结果仍是 bytes 表示。 */
            return pa_str_method(s, op, a0, a1, a2);
        case 0:   /* upper */
        case 1: { /* lower */
            PyAdamasStr* out = str_alloc_raw(s->len);
            char* p = (char*)out->data;
            for (int64_t i = 0; i < s->len; ++i)
                p[i] = op == 0 ? sm_upper(s->data[i]) : sm_lower(s->data[i]);
            return (int64_t)str_seal_n(out, s->len);
        }
        case 2:   /* strip */
        case 3:   /* lstrip */
        case 4:   /* rstrip */
        case 5:   /* strip(chars) */
        case 6:   /* lstrip(chars) */
        case 7: { /* rstrip(chars) */
            PyAdamasStr* chars = (PyAdamasStr*)a0;
            int left = op == 2 || op == 3 || op == 5 || op == 6;
            int right = op == 2 || op == 4 || op == 5 || op == 7;
            int64_t b = 0, e = s->len;
            if (left)
                while (b < e && (chars ? sm_char_in_set(s->data[b], chars)
                                       : sm_is_space(s->data[b])))
                    ++b;
            if (right)
                while (e > b && (chars ? sm_char_in_set(s->data[e - 1], chars)
                                       : sm_is_space(s->data[e - 1])))
                    --e;
            if (b == 0 && e == s->len) {
                pa_rc_inc(s);
                return (int64_t)s;
            }
            return (int64_t)str_new_bytes(s->data + b, e - b);
        }
        case 8: { /* split() 按空白 */
            int64_t count = 0;
            int64_t i = 0;
            while (i < s->len) {
                while (i < s->len && sm_is_space(s->data[i])) ++i;
                if (i >= s->len) break;
                ++count;
                while (i < s->len && !sm_is_space(s->data[i])) ++i;
            }
            PyAdamasList* out = pa_list_new(count, 1);
            PA_PIN_SCOPE(out);
            i = 0;
            while (i < s->len) {
                while (i < s->len && sm_is_space(s->data[i])) ++i;
                if (i >= s->len) break;
                int64_t b = i;
                while (i < s->len && !sm_is_space(s->data[i])) ++i;
                sm_push_str(out, str_new_bytes(s->data + b, i - b));
            }
            PA_PIN_RELEASE(out);
            return (int64_t)out;
        }
        case 9: { /* split(sep, maxsplit) */
            PyAdamasStr* sep = (PyAdamasStr*)a0;
            int64_t maxsplit = a1;
            if (sep->len == 0) pa_raise_c("ValueError", "empty separator");
            PyAdamasList* out = pa_list_new(8, 1);
            PA_PIN_SCOPE(out);
            int64_t i = 0;
            int64_t done = 0;
            while (i <= s->len) {
                if (maxsplit >= 0 && done >= maxsplit) break;
                int64_t j = pa_find_bytes(s->data, s->len, sep->data, sep->len, i);
                if (j < 0) break;
                sm_push_str(out, str_new_bytes(s->data + i, j - i));
                i = j + sep->len;
                ++done;
            }
            sm_push_str(out, str_new_bytes(s->data + i, s->len - i));
            PA_PIN_RELEASE(out);
            return (int64_t)out;
        }
        case 10: { /* join(parts) */
            PyAdamasList* parts = (PyAdamasList*)a0;
            if (parts->len == 1 && s->len == 0) {
                PyAdamasStr* only = (PyAdamasStr*)parts->data[0];
                pa_rc_inc(only);
                return (int64_t)only;
            }
            int64_t total = 0;
            for (int64_t i = 0; i < parts->len; ++i)
                total += ((PyAdamasStr*)parts->data[i])->len;
            if (parts->len > 1) total += s->len * (parts->len - 1);
            PyAdamasStr* out = str_alloc_raw(total);
            int64_t pos = sm_join_fill(out, parts, s);
            return (int64_t)str_seal_n(out, pos);
        }
        case 11: { /* replace(old, new, count) */
            PyAdamasStr* old = (PyAdamasStr*)a0;
            PyAdamasStr* nw = (PyAdamasStr*)a1;
            int64_t count = a2;
            int64_t hits = 0;
            if (old->len == 0) {
                hits = s->len + 1;
                if (count >= 0 && hits > count) hits = count;
            } else if (count == 0) {
                /* CPython 语义：count == 0 表示一次都不替换（负数是全部）。
                   以前这里先 ++hits 再比 count，count==0 会替换一次（静默错值）。 */
                hits = 0;
            } else {
                int64_t i = 0;
                while (i + old->len <= s->len) {
                    int64_t j = pa_find_bytes(s->data, s->len, old->data, old->len, i);
                    if (j < 0) break;
                    ++hits;
                    if (count >= 0 && hits >= count) break;
                    i = j + old->len;
                }
            }
            int64_t newlen = s->len + hits * (nw->len - old->len);
            if (old->len == 0 && s->len > 0) newlen = s->len + hits * nw->len;
            PyAdamasStr* out = str_alloc_raw(newlen);
            char* p = (char*)out->data;
            int64_t pos = 0, used = 0, i = 0;
            if (old->len == 0) {
                for (int64_t k = 0; k <= s->len; ++k) {
                    if (used < hits) {
                        memcpy(p + pos, nw->data, (size_t)nw->len);
                        pos += nw->len;
                        ++used;
                    }
                    if (k < s->len) p[pos++] = s->data[k];
                }
            } else {
                while (i < s->len) {
                    if (used >= hits || i + old->len > s->len) {
                        memcpy(p + pos, s->data + i, (size_t)(s->len - i));
                        pos += s->len - i;
                        break;
                    }
                    int64_t j = pa_find_bytes(s->data, s->len, old->data, old->len, i);
                    if (j < 0) {
                        memcpy(p + pos, s->data + i, (size_t)(s->len - i));
                        pos += s->len - i;
                        break;
                    }
                    if (j > i) {
                        memcpy(p + pos, s->data + i, (size_t)(j - i));
                        pos += j - i;
                        i = j;
                    }
                    if (memcmp(s->data + i, old->data, (size_t)old->len) == 0) {
                        memcpy(p + pos, nw->data, (size_t)nw->len);
                        pos += nw->len;
                        i += old->len;
                        ++used;
                    } else {
                        p[pos++] = s->data[i++];
                    }
                }
            }
            return (int64_t)str_seal_n(out, pos);
        }
        case 12: { /* find(sub, start, end)：字节下标 */
            PyAdamasStr* sub = (PyAdamasStr*)a0;
            int64_t start = a1, end = a2;
            if (start < 0) start += s->len;
            if (start < 0) start = 0;
            if (end < 0) end += s->len;
            if (end > s->len) end = s->len;
            if (end < 0) end = 0;
            if (sub->len == 0) return start <= end ? start : -1;
            return pa_find_bytes(s->data, end, sub->data, sub->len, start);
        }
        case 13: { /* rfind：字节下标 */
            PyAdamasStr* sub = (PyAdamasStr*)a0;
            int64_t start = a1, end = a2;
            if (start < 0) start += s->len;
            if (start < 0) start = 0;
            if (end < 0) end += s->len;
            if (end > s->len) end = s->len;
            if (end < 0) end = 0;
            if (sub->len == 0) return end >= start ? end : -1;
            for (int64_t i = end - sub->len; i >= start; --i)
                if (memcmp(s->data + i, sub->data, (size_t)sub->len) == 0) return i;
            return -1;
        }
        case 14:   /* startswith */
        case 15: { /* endswith */
            PyAdamasStr* affix = (PyAdamasStr*)a0;
            if (affix->len > s->len) return 0;
            if (op == 14)
                return memcmp(s->data, affix->data, (size_t)affix->len) == 0 ? 1 : 0;
            return memcmp(s->data + s->len - affix->len, affix->data,
                          (size_t)affix->len) == 0
                       ? 1
                       : 0;
        }
        case 16: { /* count(sub, start, end) */
            PyAdamasStr* sub = (PyAdamasStr*)a0;
            int64_t start = a1, end = a2;
            if (start < 0) start += s->len;
            if (start < 0) start = 0;
            if (end < 0) end += s->len;
            if (end > s->len) end = s->len;
            if (end < 0) end = 0;
            if (start > end) return 0;
            if (sub->len == 0) return end - start + 1;
            if (start == end) return 0;

            int64_t n = 0, i = start;
            while (i + sub->len <= end) {
                int64_t j = pa_find_bytes(s->data, end, sub->data, sub->len, i);
                if (j < 0) break;
                ++n;
                i = j + sub->len;
            }
            return n;
        }
        case 31: { /* splitlines */
            PyAdamasList* out = pa_list_new(4, 1);
            PA_PIN_SCOPE(out);
            int64_t b = 0, i = 0;
            while (i < s->len) {
                char c = s->data[i];
                if (c == '\n' || c == '\r') {
                    sm_push_str(out, str_new_bytes(s->data + b, i - b));
                    if (c == '\r' && i + 1 < s->len && s->data[i + 1] == '\n') ++i;
                    ++i;
                    b = i;
                } else {
                    ++i;
                }
            }
            if (b < s->len) sm_push_str(out, str_new_bytes(s->data + b, s->len - b));
            PA_PIN_RELEASE(out);
            return (int64_t)out;
        }
        case 32: /* decode：bytes -> str 的真实转换（S2） */
            return (int64_t)pa_bytes_decode(s);
        case 35: { /* rindex：字节下标版 */
            PyAdamasStr* sub = (PyAdamasStr*)a0;
            int64_t start = a1, end = a2;
            if (start < 0) start += s->len;
            if (start < 0) start = 0;
            if (end < 0) end += s->len;
            if (end > s->len) end = s->len;
            if (end < 0) end = 0;
            if (sub->len == 0 && end >= start) return end;
            if (start <= end) {
                for (int64_t i = end - sub->len; i >= start; --i) {
                    if (memcmp(s->data + i, sub->data, (size_t)sub->len) == 0) return i;
                }
            }
            pa_raise_c("ValueError", "subsection not found");
            return -1;
        }
        case 47: { /* index(sub, start, end)：未命中与 rindex 使用同一异常 */
            PyAdamasStr* sub = (PyAdamasStr*)a0;
            int64_t start = a1, end = a2;
            if (start < 0) start += s->len;
            if (start < 0) start = 0;
            if (end < 0) end += s->len;
            if (end > s->len) end = s->len;
            if (end < 0) end = 0;
            if (start > end) {
                pa_raise_c("ValueError", "subsection not found");
                return -1;
            }
            if (sub->len == 0) return start;
            if (start == end) {
                pa_raise_c("ValueError", "subsection not found");
                return -1;
            }
            int64_t found = pa_find_bytes(s->data, end, sub->data, sub->len, start);
            if (found < 0) {
                pa_raise_c("ValueError", "subsection not found");
                return -1;
            }
            return found;
        }
        case 34: { /* isascii：所有字节 < 0x80 */
            for (int64_t i = 0; i < s->len; ++i)
                if ((unsigned char)s->data[i] >= 0x80) return 0;
            return 1;
        }
        case 42:   /* startswith(tuple)：字节语义 */
        case 43: { /* endswith(tuple) */
            return sm_affix_any(s, (PyAdamasList*)(uintptr_t)a0, op == 43);
        }
        default:
            pa_raise_c("ValueError", "unknown bytes method");
    }
    return 0;
}

/* sys.intern(s)：返回同一份字符串（+1）。pa 没有驻留表：语义上 interning
   是优化，相等性不变；唯一差异是「动态构造的相等串」不保证同一对象
 （CPython 会返回同一份）。见 docs/frontend-gaps.md。 */
PyAdamasStr* pa_sys_intern(PyAdamasStr* s) {
    pa_rc_inc(s);
    return s;
}

/* join(parts) 且调用方转交 parts 的引用 —— 语义 = pa_str_method(s, 10, parts)
   之后 pa_rc_dec(parts)。降级器只在「parts 槽除 append / 本次 join / 出口 dec
   外无其它读写」的形状下把 op 从 Join(10) 改成 44。

   融合快路径：空分隔符 + 全单字节元素 + 列表唯一持有（rc==1）+ 元素全是驻留
   串时，把「填充」和「元素释放」合成一趟，填完把列表按空表销毁 —— 省掉
   list_destroy 的第二趟逐元素扫描（slice_fast）与一次 pa_rc_dec 调用。
   任一条件不满足就退回通用 join + 普通 dec，语义不变。
   atomic RC 模式（多线程）下 rc 可能被并发修改，跳过融合。 */
static int64_t sm_join_owned(PyAdamasStr* s, PyAdamasList* parts) {
    if (parts->len == 1 && s->len == 0) {
        PyAdamasStr* only = (PyAdamasStr*)parts->data[0];
        pa_rc_inc(only);
        pa_rc_dec(parts);
        return (int64_t)only;
    }
    if (__builtin_expect(pa_rt_join_flat != 0 && s->len == 0, 1) && parts->len > 0 &&
        parts->elem_kind == 1 && __builtin_expect(pa_rc_atomic_enabled == 0, 1)) {
        const int64_t npart = parts->len;
        const int64_t* pd = parts->data;
        if (((const PyAdamasRc*)(uintptr_t)parts - 1)->rc == 1 &&
            ((const PyAdamasStr*)pd[0])->len == 1) {
            PyAdamasStr* out = str_alloc_raw(npart);
            char* w = (char*)out->data;
            int64_t i = 0;
            for (; i < npart; ++i) {
                const PyAdamasStr* part = (const PyAdamasStr*)pd[i];
                if (__builtin_expect(part->len != 1, 0)) break;
                if (__builtin_expect(((const PyAdamasRc*)part - 1)->rc != PYADAMAS_RC_IMMORTAL, 0))
                    break;
                w[i] = part->data[0];
            }
            if (__builtin_expect(i == npart, 1)) {
                /* 元素全是驻留串：本列表唯一持有（rc==1）且元素不需要 dec，
                   置空表后按空表销毁，元素指针不会再被碰到。 */
                parts->len = 0;
                pa_rc_dec(parts);
                return (int64_t)str_seal_n(out, npart);
            }
            pa_rc_dec(out);
        }
    }
    PyAdamasStr* out = (PyAdamasStr*)(uintptr_t)pa_str_method(s, 10, (int64_t)(uintptr_t)parts, 0, 0);
    pa_rc_dec(parts);
    return (int64_t)out;
}
