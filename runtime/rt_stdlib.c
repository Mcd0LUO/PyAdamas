// rt_stdlib.c —— 标准库里按调用点静态特化的辅助函数
//
// itertools/collections 没有泛型，编译器在调用点按实参类型特化，
// 这里只提供类型无关的机械操作（元素所有权类别由调用点传入）。
#include "rt_internal.h"

/* 0.952：itertools.chain.from_iterable(xs) —— 把「可迭代的迭代对象」摊平成列表。
   子迭代对象按运行时 RC kind 分派：list/tuple（同表示）、range；其余明确报错。 */
PyAdamasList* pa_iter_chain_from_iterable(PyAdamasList* outer) {
    PyAdamasList* out = pa_list_new(0, 2);
    /* 摊平 float 时要新建 CPYFLOAT 盒（可能触发 GC），out 只在本帧局部
       变量里，必须先挂根。 */
    PA_PIN_SCOPE(out);
    for (int64_t i = 0; i < outer->len; ++i) {
        int64_t v = outer->data[i];
        if (!pa_unknown_is_heap(v))
            pa_raise_c("TypeError", "itertools.chain.from_iterable() got a non-iterable element");
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        if (h->kind == PYADAMAS_RC_LIST) {
            PyAdamasList* src = (PyAdamasList*)(uintptr_t)v;
            /* list[float] 的元素是裸 double 位模式；摊平进动态列表（kind 2）
               后会被当整数打印/比较。逐个重建 CPYFLOAT 盒再入表（盒的
               rc=1 所有权直接转给 out，不额外 retain）。 */
            if (src->elem_kind == 4) {
                for (int64_t k = 0; k < src->len; ++k) {
                    double d;
                    memcpy(&d, &src->data[k], sizeof d);
                    pa_list_append(out, pa_any_from_f64(d), 2);
                }
                continue;
            }
            for (int64_t k = 0; k < src->len; ++k) {
                int64_t e = src->data[k];
                if (src->elem_kind == 1) pa_rc_inc((void*)(uintptr_t)e);
                else if (src->elem_kind == 2) pa_rc_inc_unknown(e);
                pa_list_append(out, e, 2);
            }
            continue;
        }
        if (h->kind == PYADAMAS_RC_RANGE) {
            PyAdamasRange* r = (PyAdamasRange*)(uintptr_t)v;
            int64_t n = pa_range_len(r), st = pa_range_first(r), step = pa_range_step(r);
            for (int64_t k = 0; k < n; ++k) pa_list_append(out, st + k * step, 2);
            continue;
        }
        pa_raise_c("TypeError", "itertools.chain.from_iterable() got a non-iterable element");
    }
    PA_PIN_RELEASE(out);
    return out;
}

PyAdamasList* pa_itertools_chain(PyAdamasList* a, PyAdamasList* b, int64_t elem_kind) {
    PyAdamasList* out = pa_list_new(a->len + b->len, elem_kind);
    pa_list_extend(out, a);
    pa_list_extend(out, b);
    return out;
}

PyAdamasList* pa_itertools_repeat(int64_t v, int64_t n, int64_t elem_kind) {
    if (n < 0) n = 0;
    PyAdamasList* out = pa_list_new(n, elem_kind);
    for (int64_t i = 0; i < n; ++i) {
        pa_own_inc(elem_kind, v);
        pa_list_append(out, v, elem_kind);  /* 0.303：种类即堆性 */
    }
    return out;
}

// 生成一个元组（运行时用 PyAdamasList 表示）挂到外层列表上。外层列表的
// 元素类别固定为 1（元组都是堆对象），元组内部按 elem_kind 持有引用。
static void iter_push_tuple(PyAdamasList* out, const int64_t* vals, int64_t n,
                            int64_t elem_kind) {
    PyAdamasList* tup = pa_list_new(n, elem_kind);
    for (int64_t i = 0; i < n; ++i) {
        pa_own_inc(elem_kind, vals[i]);
        pa_list_append(tup, vals[i], elem_kind);  /* 0.303 */
    }
    pa_list_append(out, (int64_t)tup, 1);  /* 0.303：元组必是堆 */
}

// 源列表数组：seqs 是调用点临时构造的 kind 0 列表，data 里装源列表指针。
static PyAdamasList* iter_seq_at(PyAdamasList* seqs, int64_t i) {
    return (PyAdamasList*)seqs->data[i];
}

PyAdamasList* pa_itertools_product(PyAdamasList* seqs, int64_t elem_kind, int64_t repeat) {
    const int64_t orig_n = seqs->len;
    if (repeat < 0) repeat = 0;
    if (orig_n != 0 && repeat > INT64_MAX / orig_n) repeat = 1; /* 溢出退化为 1 次 */
    int64_t n = orig_n * repeat;
    int64_t total = 1;
    int has_empty = 0;
    for (int64_t i = 0; i < n; ++i) {
        int64_t len = iter_seq_at(seqs, i % orig_n)->len;
        if (len == 0) {
            has_empty = 1;
            total = 0;
            break;
        }
        if (total > INT64_MAX / len) {
            total = 0;  // 规模不可枚举，按需增长
            break;
        }
        total *= len;
    }
    PyAdamasList* out = pa_list_new(total > (1 << 20) ? 0 : total, 1);
    // RAII：out 的作用域守卫。循环里每次 iter_push_tuple 都分配元组，
    // out 只在本帧 C 局部变量里，必须挂根 —— 但不再需要手工配对 unpin。
    PA_PIN_SCOPE(out);
    if (n == 0) {
        int64_t none = 0;
        iter_push_tuple(out, &none, 0, elem_kind);
        PA_PIN_RELEASE(out);
        return out;
    }
    // 任一源序列为空 → 笛卡尔积为空（混合进制进位在长度为 0 时不会终止）。
    if (has_empty) {
        PA_PIN_RELEASE(out);
        return out;
    }
    int64_t* idx = (int64_t*)calloc((size_t)n, sizeof(int64_t));
    // calloc 而非 malloc：n==0 的边界已提前返回，但 GCC 证不出；
    // 且多一层防御，避免将来改逻辑时留下未初始化读取。
    PA_FREE_SCOPE(idx);
    int64_t* vals = (int64_t*)calloc((size_t)n, sizeof(int64_t));
    PA_FREE_SCOPE(vals);
    if (!idx || !vals) panic_c("out of memory");
    while (1) {
        for (int64_t i = 0; i < n; ++i) vals[i] = iter_seq_at(seqs, i % orig_n)->data[idx[i]];
        iter_push_tuple(out, vals, n, elem_kind);
        int64_t k = n - 1;
        while (k >= 0 && ++idx[k] == iter_seq_at(seqs, k % orig_n)->len) {
            idx[k] = 0;
            --k;
        }
        if (k < 0) break;
    }
    PA_PIN_RELEASE(out);
    return out;
}

static void iter_perm_rec(PyAdamasList* pool, int64_t r, int64_t depth, int64_t* used,
                          int64_t* cur, PyAdamasList* out, int64_t elem_kind) {
    if (depth == r) {
        iter_push_tuple(out, cur, r, elem_kind);
        return;
    }
    for (int64_t i = 0; i < pool->len; ++i) {
        if (used[i]) continue;
        used[i] = 1;
        cur[depth] = pool->data[i];
        iter_perm_rec(pool, r, depth + 1, used, cur, out, elem_kind);
        used[i] = 0;
    }
}

PyAdamasList* pa_itertools_permutations(PyAdamasList* pool, int64_t r,
                                        int64_t elem_kind) {
    int64_t n = pool->len;
    if (r < 0) r = n;  /* -1 = 省略 r；显式负数在 stage0 lower 入口已拒绝 */
    PyAdamasList* out = pa_list_new(0, 1);
    if (r > n) return out;
    int64_t* used = (int64_t*)calloc((size_t)(n ? n : 1), sizeof(int64_t));
    int64_t* cur = (int64_t*)malloc((size_t)(r ? r : 1) * sizeof(int64_t));
    if (!used || !cur) panic_c("out of memory");
    /* 递归里每个叶子都分配一个元组；out 只在本帧 C 局部变量里。 */
    pa_gc_pin(out);
    iter_perm_rec(pool, r, 0, used, cur, out, elem_kind);
    pa_gc_unpin(out);
    free(used);
    free(cur);
    return out;
}

static void iter_comb_rec(PyAdamasList* pool, int64_t r, int64_t start, int64_t depth,
                          int64_t* cur, PyAdamasList* out, int64_t elem_kind,
                          int64_t replacement) {
    if (depth == r) {
        iter_push_tuple(out, cur, r, elem_kind);
        return;
    }
    for (int64_t i = start; i < pool->len; ++i) {
        cur[depth] = pool->data[i];
        iter_comb_rec(pool, r, replacement ? i : i + 1, depth + 1, cur, out, elem_kind,
                      replacement);
    }
}

PyAdamasList* pa_itertools_combinations(PyAdamasList* pool, int64_t r,
                                        int64_t elem_kind) {
    if (r < 0) pa_raise_c("ValueError", "r must be non-negative");
    PyAdamasList* out = pa_list_new(0, 1);
    if (r > pool->len) return out;
    int64_t* cur = (int64_t*)malloc((size_t)(r ? r : 1) * sizeof(int64_t));
    if (!cur) panic_c("out of memory");
    pa_gc_pin(out);
    iter_comb_rec(pool, r, 0, 0, cur, out, elem_kind, 0);
    pa_gc_unpin(out);
    free(cur);
    return out;
}

PyAdamasList* pa_itertools_combinations_wr(PyAdamasList* pool, int64_t r,
                                           int64_t elem_kind) {
    if (r < 0) pa_raise_c("ValueError", "r must be non-negative");
    PyAdamasList* out = pa_list_new(0, 1);
    int64_t* cur = (int64_t*)malloc((size_t)(r ? r : 1) * sizeof(int64_t));
    if (!cur) panic_c("out of memory");
    pa_gc_pin(out);
    iter_comb_rec(pool, r, 0, 0, cur, out, elem_kind, 1);
    pa_gc_unpin(out);
    free(cur);
    return out;
}

PyAdamasList* pa_itertools_zip_longest(PyAdamasList* seqs, int64_t elem_kind) {
    int64_t n = seqs->len;
    int64_t maxlen = 0;
    for (int64_t i = 0; i < n; ++i) {
        int64_t len = iter_seq_at(seqs, i)->len;
        if (len > maxlen) maxlen = len;
    }
    PyAdamasList* out = pa_list_new(maxlen, 1);
    int64_t* vals = (int64_t*)malloc((size_t)(n ? n : 1) * sizeof(int64_t));
    if (!vals) panic_c("out of memory");
    /* 每行一次 iter_push_tuple（分配元组）；out 只在本帧 C 局部变量里。 */
    pa_gc_pin(out);
    for (int64_t row = 0; row < maxlen; ++row) {
        for (int64_t i = 0; i < n; ++i) {
            PyAdamasList* s = iter_seq_at(seqs, i);
            // 短的那个补 None（0）；iter_push_tuple 会跳过 0 的 retain。
            vals[i] = row < s->len ? s->data[row] : 0;
        }
        iter_push_tuple(out, vals, n, elem_kind);
    }
    pa_gc_unpin(out);
    free(vals);
    return out;
}

PyAdamasList* pa_itertools_accumulate(PyAdamasList* xs, int64_t is_float) {
    /* is_float：结果全是 double —— 打 kind4（非堆 float），动态 print 才能
       按 double 格式化；非 float 沿用源种类。 */
    PyAdamasList* out = pa_list_new(xs->len, is_float ? 4 : xs->elem_kind);
    if (is_float) {
        double acc = 0.0;
        const double* d = (const double*)xs->data;
        for (int64_t i = 0; i < xs->len; ++i) {
            acc += d[i];
            double* o = (double*)out->data;
            o[i] = acc;
            out->len = i + 1;
        }
        return out;
    }
    int64_t acc = 0;
    for (int64_t i = 0; i < xs->len; ++i) {
        acc += xs->data[i];
        // 元素类别非 0 时列表销毁会 dec，写入前必须配一次 inc。
        pa_own_inc(out->elem_kind, acc);
        pa_list_append(out, acc, 0);  /* 0.303：acc 是整数 */
    }
    return out;
}

/* str * n / list * n：一次分配、批量拷贝（CPython 的重复语义）。 */
PyAdamasStr* pa_str_repeat(PyAdamasStr* s, int64_t n) {
    int64_t len = s ? s->len : 0;
    int64_t pub = s ? s->pub : 0;
    if (n < 0) n = 0;
    if (len == 0 || n == 0) return str_new("", 0);
    if (len > INT64_MAX / n) panic_c("string repeat: result too large");
    PyAdamasStr* out = str_alloc_raw(len * n);
    char* d = (char*)out->data;
    for (int64_t i = 0; i < n; ++i) memcpy(d + i * len, s->data, (size_t)len);
    return str_seal_n(out, pub * n);
}

/* bytes 重复：字节语义，pub == len == 字节数。 */
PyAdamasStr* pa_bytes_repeat(PyAdamasStr* s, int64_t n) {
    int64_t len = s ? s->len : 0;
    if (n < 0) n = 0;
    if (len == 0 || n == 0) return str_new_bytes("", 0);
    if (len > INT64_MAX / n) panic_c("string repeat: result too large");
    PyAdamasStr* out = str_alloc_raw(len * n);
    char* d = (char*)out->data;
    for (int64_t i = 0; i < n; ++i) memcpy(d + i * len, s->data, (size_t)len);
    return str_seal_n(out, len * n);
}

PyAdamasList* pa_list_repeat(PyAdamasList* l, int64_t n) {
    int64_t len = l ? l->len : 0;
    int kind = l ? (int)l->elem_kind : 0;
    if (n < 0) n = 0;
    if (len == 0 || n == 0) return pa_list_new(0, kind);
    if (len > INT64_MAX / n) panic_c("list repeat: result too large");
    int64_t total = len * n;
    PyAdamasList* out = pa_list_new(total > (1 << 20) ? 0 : total, kind);
    for (int64_t rep = 0; rep < n; ++rep) {
        for (int64_t i = 0; i < len; ++i) {
            int64_t v = l->data[i];
            pa_own_inc(kind, v);
            pa_list_append(out, v, kind == 3 ? 2 : kind);  /* 0.303 */
        }
    }
    return out;
}

/* base64：stdlib/base64.py 的 b64 编解码走 C intrinsic。 */
static int b64val(unsigned char c) {
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return c - 'a' + 26;
    if (c >= '0' && c <= '9') return c - '0' + 52;
    if (c == '+' || c == '-') return 62;
    if (c == '/' || c == '_') return 63;
    return -1;
}

PyAdamasStr* pa_b64encode(PyAdamasStr* data, int64_t urlsafe) {
    static const char kStd[] =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    static const char kUrl[] =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    const char* tab = urlsafe ? kUrl : kStd;
    int64_t n = data ? data->len : 0;
    const unsigned char* p = (const unsigned char*)(data && data->data ? data->data : "");
    int64_t rem = n % 3;
    PyAdamasStr* out = str_alloc_raw((n / 3) * 4 + (rem ? 4 : 0));
    char* d = (char*)out->data;
    int64_t i = 0, oi = 0;
    while (i + 2 < n) {
        uint32_t v = ((uint32_t)p[i] << 16) | ((uint32_t)p[i + 1] << 8) | p[i + 2];
        d[oi++] = tab[(v >> 18) & 63];
        d[oi++] = tab[(v >> 12) & 63];
        d[oi++] = tab[(v >> 6) & 63];
        d[oi++] = tab[v & 63];
        i += 3;
    }
    if (rem == 1) {
        uint32_t v = (uint32_t)p[i] << 16;
        d[oi++] = tab[(v >> 18) & 63];
        d[oi++] = tab[(v >> 12) & 63];
        d[oi++] = '=';
        d[oi++] = '=';
    } else if (rem == 2) {
        uint32_t v = ((uint32_t)p[i] << 16) | ((uint32_t)p[i + 1] << 8);
        d[oi++] = tab[(v >> 18) & 63];
        d[oi++] = tab[(v >> 12) & 63];
        d[oi++] = tab[(v >> 6) & 63];
        d[oi++] = '=';
    }
    return str_seal_n(out, oi);  /* base64 输出全是 ASCII */
}

PyAdamasStr* pa_b64decode(PyAdamasStr* data) {
    int64_t n = data ? data->len : 0;
    const unsigned char* p = (const unsigned char*)(data && data->data ? data->data : "");
    PyAdamasStr* out = str_alloc_raw((n / 4 + 1) * 3);
    char* d = (char*)out->data;
    int64_t oi = 0;
    uint32_t acc = 0;
    int bits = 0;
    /* 0.951（对齐 CPython `validate=False` 的默认口径）：**字母表外的字符
       直接丢弃**，不报错。

       以前这里是 `pa_raise_c("ValueError", "invalid base64 character")` ——
       于是 `base64.b64decode(b'YQ==\n')`（从文件/PEM 读出来的 base64 必然带
       换行）直接抛异常。CPython 的文档写明：validate=False 时「neither in the
       normal base-64 alphabet nor the alternative alphabet are discarded prior
       to the padding check」。实测 CPython：
           b64decode(b'YQ==\n')   → b'a'
           b64decode(b'Y Q = =')  → b'a'
           b64decode(b'!!!')      → b''（全部丢弃）
       同时对 `ndata % 4 == 1` 报 CPython 同款错误（剩下的字符数不可能是
       合法的 base64 —— 一个字符连 6 位都凑不满）。 */
    int64_t ndata = 0;
    for (int64_t i = 0; i < n; ++i) {
        unsigned char c = p[i];
        if (c == '=') continue;
        int v = b64val(c);
        if (v < 0) continue;   /* 丢弃字母表外字符（换行/空白/其它），同 CPython */
        ++ndata;
        acc = (acc << 6) | (uint32_t)v;
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            d[oi++] = (char)((acc >> bits) & 255);
            acc &= (1u << bits) - 1;
        }
    }
    if (ndata % 4 == 1)
        pa_raise_c("ValueError",
                   "Invalid base64-encoded string: number of data characters "
                   "cannot be 1 more than a multiple of 4");
    out->len = oi;
    return str_seal_n(out, oi);  /* bytes：pub == 字节数 */
}

PyAdamasDict* pa_collections_counter(PyAdamasList* src, int64_t key_kind, int64_t key_own) {
    // 3（未定型）只可能出现在空列表上，按最保守的 2 处理。
    int sk = src->elem_kind == 3 ? 2 : (int)src->elem_kind;
    if (sk > key_own) key_own = sk;
    PyAdamasDict* d = pa_dict_new(key_kind, key_own, 0, -1, -1);
    for (int64_t i = 0; i < src->len; ++i) {
        int64_t k = src->data[i];
        int64_t c = pa_dict_get_or(d, k, 0);
        // dict_set 的约定：key_own 非 0 时它「消费」传入的 key 引用。
        pa_own_inc(key_own, k);
        pa_dict_set(d, k, c + 1);
    }
    return d;
}

typedef struct {
    int64_t key;
    int64_t val;
    int64_t idx;
} CountPair;

static int cmp_pair(const void* x, const void* y) {
    const CountPair* a = (const CountPair*)x;
    const CountPair* b = (const CountPair*)y;
    if (a->val != b->val) return a->val > b->val ? -1 : 1;
    return a->idx < b->idx ? -1 : (a->idx > b->idx ? 1 : 0);
}

PyAdamasList* pa_collections_most_common(PyAdamasDict* d, int64_t n) {
    int64_t m = d->len;
    CountPair* arr = (CountPair*)malloc(sizeof(CountPair) * (size_t)(m ? m : 1));
    if (!arr) panic_c("out of memory");
    for (int64_t i = 0; i < m; ++i) {
        arr[i].key = pa_dict_key_at(d, i);
        arr[i].val = pa_dict_val_at(d, i);
        arr[i].idx = i;
    }
    qsort(arr, (size_t)m, sizeof(CountPair), cmp_pair);
    int64_t take = m;
    if (n >= 0 && n < take) take = n;
    int tk = (d->key_own == 1 && d->val_own == 1)
                 ? 1
                 : ((d->key_own == 0 && d->val_own == 0) ? 0 : 2);
    PyAdamasList* out = pa_list_new(take, 1);
    /* 循环里每个元组都是一次分配；out 只在本帧 C 局部变量里。 */
    pa_gc_pin(out);
    for (int64_t i = 0; i < take; ++i) {
        PyAdamasList* tup = pa_list_new(2, tk);
        int th = tk == 2 ? 2 : tk;  /* 0.303：同 pa_dict_items，避免位图 churn */
        pa_own_inc(d->key_own, arr[i].key);
        pa_list_append(tup, arr[i].key, th);
        pa_own_inc(d->val_own, arr[i].val);
        pa_list_append(tup, arr[i].val, th);
        pa_list_append(out, (int64_t)tup, 1);  /* 0.303 */
    }
    pa_gc_unpin(out);
    free(arr);
    return out;
}

/* zip_longest(fillvalue=f)（0.955）：短序列缺位补 f（默认 None=0）。 */
PyAdamasList* pa_itertools_zip_longest_fill(PyAdamasList* seqs, int64_t elem_kind,
                                            int64_t fill) {
    int64_t n = seqs->len;
    int64_t maxlen = 0;
    for (int64_t i = 0; i < n; ++i) {
        int64_t len = iter_seq_at(seqs, i)->len;
        if (len > maxlen) maxlen = len;
    }
    PyAdamasList* out = pa_list_new(maxlen, 1);
    int64_t* vals = (int64_t*)malloc((size_t)(n ? n : 1) * sizeof(int64_t));
    if (!vals) panic_c("out of memory");
    pa_gc_pin(out);
    for (int64_t row = 0; row < maxlen; ++row) {
        for (int64_t i = 0; i < n; ++i) {
            PyAdamasList* s = iter_seq_at(seqs, i);
            vals[i] = row < s->len ? s->data[row] : fill;
        }
        iter_push_tuple(out, vals, n, elem_kind);
    }
    pa_gc_unpin(out);
    free(vals);
    return out;
}
