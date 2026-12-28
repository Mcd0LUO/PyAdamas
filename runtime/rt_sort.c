#include "rt_internal.h"
#include "rt_list_internal.h"

/* Adaptive stable Timsort matching CPython list.sort / sorted semantics. */

/* Flat comparator for fixed-arity tuples of scalars: parses the descriptor once
   into a stack plan so comparisons index tuple slots directly without recursion. */
#define SORT_FLAT_MAX 8

typedef struct {
    uint8_t op[SORT_FLAT_MAX];
    int n;
    int all_word;  /* All slots are i/x; pure integer compare loop without op dispatch. */
} SortFlatPlan;

/* Each invocation owns the plan, including nested calls from a user comparator. */
typedef struct {
    const SortFlatPlan* flat;
    const uint8_t* desc;
    const int64_t* keys;
    int64_t* scratch;
    int64_t kind;
    int family;
    bool reverse;
} PaSortContext;

#define PYADAMAS_TIMSORT(NAME, LESS)                                               \
    static void bin_ins_##NAME(const PaSortContext* ctx, int64_t* a, int64_t lo, int64_t hi) { \
        for (int64_t i = lo + 1; i < hi; ++i) {                                \
            int64_t v = a[i];                                                  \
            /* Fast path when already ordered at the tail of the prefix. */   \
            if (!LESS(ctx, v, a[i - 1])) continue;                             \
            int64_t left = lo, right = i;                                      \
            while (left < right) {                                             \
                int64_t m = left + (right - left) / 2;                         \
                if (LESS(ctx, v, a[m])) right = m;                             \
                else left = m + 1;                                             \
            }                                                                  \
            if (i > left)                                                      \
                memmove(a + left + 1, a + left,                                \
                        (size_t)(i - left) * sizeof(int64_t));                 \
            a[left] = v;                                                       \
        }                                                                      \
    }                                                                          \
    static int64_t count_run_##NAME(const PaSortContext* ctx, int64_t* a, int64_t n, int64_t lo) { \
        if (lo + 1 >= n) return 1;                                             \
        int64_t hi = lo + 1;                                                   \
        if (LESS(ctx, a[hi], a[lo])) {                                         \
            while (hi + 1 < n && LESS(ctx, a[hi + 1], a[hi])) ++hi;            \
            for (int64_t i = lo, j = hi; i < j; ++i, --j) {                    \
                int64_t t = a[i];                                              \
                a[i] = a[j];                                                   \
                a[j] = t;                                                      \
            }                                                                  \
            return hi - lo + 1;                                                \
        }                                                                      \
        while (hi + 1 < n && !LESS(ctx, a[hi + 1], a[hi])) ++hi;               \
        return hi - lo + 1;                                                    \
    }                                                                          \
    static void merge_##NAME(const PaSortContext* ctx, int64_t* a, int64_t lo, int64_t mid, int64_t hi, \
                             int64_t* tmp) {                                    \
        int64_t n1 = mid - lo, n2 = hi - mid;                                  \
        if (n1 <= n2) {                                                        \
            memcpy(tmp, a + lo, (size_t)n1 * sizeof(int64_t));                 \
            int64_t i = 0, j = mid, k = lo;                                    \
            while (i < n1 && j < hi) {                                         \
                if (LESS(ctx, a[j], tmp[i])) a[k++] = a[j++];                  \
                else a[k++] = tmp[i++];                                        \
            }                                                                  \
            while (i < n1) a[k++] = tmp[i++];                                  \
        } else {                                                               \
            memcpy(tmp, a + mid, (size_t)n2 * sizeof(int64_t));                \
            int64_t i = mid - 1, j = n2 - 1, k = hi - 1;                       \
            while (i >= lo && j >= 0) {                                        \
                if (LESS(ctx, tmp[j], a[i])) a[k--] = a[i--];                  \
                else a[k--] = tmp[j--];                                        \
            }                                                                  \
            while (j >= 0) a[k--] = tmp[j--];                                  \
        }                                                                      \
    }                                                                          \
    typedef struct {                                                           \
        int64_t base;                                                          \
        int64_t len;                                                           \
    } run_##NAME;                                                              \
    static void merge_at_##NAME(const PaSortContext* ctx, int64_t* a, run_##NAME* st, int* sp, int i, \
                                int64_t* tmp) {                                \
        int64_t lo = st[i - 1].base;                                           \
        int64_t mid = st[i].base;                                              \
        int64_t hi = st[i].base + st[i].len;                                   \
        merge_##NAME(ctx, a, lo, mid, hi, tmp);                                \
        st[i - 1].len = hi - lo;                                               \
        for (int j = i; j < *sp - 1; ++j) st[j] = st[j + 1];                   \
        --*sp;                                                                 \
    }                                                                          \
    static int64_t minrun_##NAME(int64_t n) {                                  \
        int64_t r = 0;                                                         \
        while (n >= 64) {                                                      \
            r |= (n & 1);                                                      \
            n >>= 1;                                                           \
        }                                                                      \
        return n + r;                                                          \
    }                                                                          \
    static void sort_##NAME(const PaSortContext* ctx, int64_t* a, int64_t n) { \
        if (n < 2) return;                                                     \
        /* At 64 elements minrun is 32. */                                     \
        if (n < 64) {                                                          \
            count_run_##NAME(ctx, a, n, 0);                                    \
            bin_ins_##NAME(ctx, a, 0, n);                                      \
            return;                                                            \
        }                                                                      \
        int64_t mr = minrun_##NAME(n);                                         \
        /* Callbacks borrow unwind-safe scratch from the permutation owner. */ \
        PyAdamasList workspace = {0};                                          \
        int64_t* tmp = ctx && ctx->scratch ? ctx->scratch                      \
                        : list_buf_grow(&workspace, n / 2 + 1);                \
        run_##NAME st[128];                                                    \
        int sp = 0;                                                            \
        int64_t lo = 0;                                                        \
        while (lo < n) {                                                       \
            int64_t r = count_run_##NAME(ctx, a, n, lo);                       \
            if (r < mr) {                                                      \
                int64_t hi = lo + mr;                                          \
                if (hi > n) hi = n;                                            \
                bin_ins_##NAME(ctx, a, lo, hi);                                \
                r = hi - lo;                                                   \
            }                                                                  \
            st[sp].base = lo;                                                  \
            st[sp].len = r;                                                    \
            ++sp;                                                              \
            for (;;) {                                                         \
                if (sp >= 3 &&                                                 \
                    st[sp - 3].len <= st[sp - 2].len + st[sp - 1].len) {       \
                    int i = (st[sp - 3].len < st[sp - 1].len) ? sp - 1 : sp - 2; \
                    merge_at_##NAME(ctx, a, st, &sp, i, tmp);                  \
                } else if (sp >= 2 && st[sp - 2].len <= st[sp - 1].len) {      \
                    merge_at_##NAME(ctx, a, st, &sp, sp - 1, tmp);             \
                } else {                                                       \
                    break;                                                     \
                }                                                              \
            }                                                                  \
            lo += r;                                                           \
        }                                                                      \
        while (sp > 1) merge_at_##NAME(ctx, a, st, &sp, sp - 1, tmp);          \
        if (workspace.data) list_destroy(&workspace);                          \
    }

#define LESS_I64(ctx, a, b) ((void)(ctx), (a) < (b))
/* u64 slots store raw bits; compare unsigned so values >= 2^63 sort properly. */
#define LESS_U64(ctx, a, b) ((void)(ctx), (uint64_t)(a) < (uint64_t)(b))
#define LESS_F64(ctx, a, b) ((void)(ctx), f64_of(a) < f64_of(b))
#define LESS_STR(ctx, a, b)                                                              \
    ((void)(ctx), pa_str_cmp((PyAdamasStr*)(uintptr_t)(a), (PyAdamasStr*)(uintptr_t)(b)) < 0)

PYADAMAS_TIMSORT(i64, LESS_I64)
PYADAMAS_TIMSORT(u64, LESS_U64)
PYADAMAS_TIMSORT(f64, LESS_F64)
PYADAMAS_TIMSORT(str, LESS_STR)

/* Lexicographic container comparator driven by an immortal compile-time descriptor:
   i/f/s/x = int/float/str/word, u = u64, b = bigint,
   l + child = list/var-tuple, t + arity + children = fixed-arity tuple. */

static int sort_word_cmp(int64_t a, int64_t b) { return (a > b) - (a < b); }

static void sort_desc_skip(const uint8_t** pp) {
    int c = *(*pp)++;
    if (c == 'l') {
        sort_desc_skip(pp);
    } else if (c == 't') {
        int n = *(*pp)++;
        for (int i = 0; i < n; ++i) sort_desc_skip(pp);
    }
}

/* Three-way descriptor compare. On 0 return, *pp has consumed the full descriptor.
   Depth limit falls back to word compare while still advancing *pp to stay aligned. */
static int sort_desc_cmp(int64_t a, int64_t b, const uint8_t** pp, int depth) {
    int c = *(*pp)++;
    if (c == 'u') {
        uint64_t x = (uint64_t)a, y = (uint64_t)b;
        return (x > y) - (x < y);
    }
    if (c == 'f') {
        double x = f64_of(a), y = f64_of(b);
        return (x > y) - (x < y);  /* Treat NaN as unordered-equal, matching LESS_F64. */
    }
    if (c == 's') {
        int64_t r = pa_str_cmp((PyAdamasStr*)(uintptr_t)a, (PyAdamasStr*)(uintptr_t)b);
        return r < 0 ? -1 : r > 0 ? 1 : 0;
    }
    if (c == 'b') {
        int64_t r = pa_big_cmp((PyAdamasBig*)(uintptr_t)a, (PyAdamasBig*)(uintptr_t)b);
        return r < 0 ? -1 : r > 0 ? 1 : 0;
    }
    if (c != 'l' && c != 't') return sort_word_cmp(a, b);
    int n = -1;
    const uint8_t* child = *pp;
    if (c == 't') n = *(*pp)++;
    else sort_desc_skip(pp);
    if (depth >= 32 || !a || !b) {
        if (c == 't') for (int i = 0; i < n; ++i) sort_desc_skip(pp);
        return sort_word_cmp(a, b);
    }
    PyAdamasList* A = (PyAdamasList*)(uintptr_t)a;
    PyAdamasList* B = (PyAdamasList*)(uintptr_t)b;
    int64_t la = A->len, lb = B->len;
    int64_t m = la < lb ? la : lb;
    if (A == B) {
        if (c == 't') for (int i = 0; i < n; ++i) sort_desc_skip(pp);
        return 0;
    }
    if (c == 't') {
        int64_t k = m < n ? m : n;
        for (int64_t i = 0; i < k; ++i) {
            int r = sort_desc_cmp(A->data[i], B->data[i], pp, depth + 1);
            if (r) return r;
        }
        for (int64_t i = k; i < n; ++i) sort_desc_skip(pp);
        /* Defensive: compare extra slots by word if runtime length exceeds static arity. */
        for (int64_t i = n; i < m; ++i) {
            int r = sort_word_cmp(A->data[i], B->data[i]);
            if (r) return r;
        }
    } else {
        for (int64_t i = 0; i < m; ++i) {
            const uint8_t* p = child;
            int r = sort_desc_cmp(A->data[i], B->data[i], &p, depth + 1);
            if (r) return r;
        }
    }
    return (la > lb) - (la < lb);  /* Equal prefix: shorter sequence sorts first. */
}

static int cmp_desc_lt(const PaSortContext* ctx, int64_t a, int64_t b) {
    const uint8_t* p = ctx->desc;
    return sort_desc_cmp(a, b, &p, 0) < 0;
}
#define LESS_CMP(ctx, a, b) cmp_desc_lt(ctx, a, b)
PYADAMAS_TIMSORT(cmp, LESS_CMP)

/* Parse desc as fixed-arity tuple of scalars only; return 0 for nested/oversized shapes. */
static int sort_flat_plan(const uint8_t* d, int64_t len, SortFlatPlan* p) {
    if (!d || len < 2 || d[0] != 't') return 0;
    int n = d[1];
    if (n < 1 || n > SORT_FLAT_MAX) return 0;
    const uint8_t* q = d + 2;
    const uint8_t* end = d + len;
    int all_word = 1;
    for (int i = 0; i < n; ++i) {
        if (q >= end) return 0;
        uint8_t c = *q;
        if (c == 'l' || c == 't') return 0;
        p->op[i] = c;
        if (c != 'i' && c != 'x') all_word = 0;
        ++q;
    }
    if (q != end) return 0;
    p->n = n;
    p->all_word = all_word;
    return 1;
}

static inline __attribute__((always_inline)) int sort_scalar_cmp(uint8_t op, int64_t a, int64_t b) {
    if (op == 'u') {
        uint64_t x = (uint64_t)a, y = (uint64_t)b;
        return (x > y) - (x < y);
    }
    if (op == 'f') {
        double x = f64_of(a), y = f64_of(b);
        return (x > y) - (x < y);
    }
    if (op == 's') {
        int64_t r = pa_str_cmp((PyAdamasStr*)(uintptr_t)a, (PyAdamasStr*)(uintptr_t)b);
        return r < 0 ? -1 : r > 0 ? 1 : 0;
    }
    if (op == 'b') {
        int64_t r = pa_big_cmp((PyAdamasBig*)(uintptr_t)a, (PyAdamasBig*)(uintptr_t)b);
        return r < 0 ? -1 : r > 0 ? 1 : 0;
    }
    return sort_word_cmp(a, b);
}

static int sort_flat_cmp(const SortFlatPlan* plan, int64_t a, int64_t b) {
    if (a == b) return 0;
    if (!a || !b) return sort_word_cmp(a, b);
    PyAdamasList* A = (PyAdamasList*)(uintptr_t)a;
    PyAdamasList* B = (PyAdamasList*)(uintptr_t)b;
    int64_t la = A->len, lb = B->len;
    int64_t m = la < lb ? la : lb;
    int64_t n = plan->n;
    int64_t k = m < n ? m : n;
    const int64_t* da = A->data;
    const int64_t* db = B->data;
    if (plan->all_word) {
        /* All integer words: extra slots past static arity use the same comparison. */
        for (int64_t i = 0; i < m; ++i) {
            int64_t x = da[i], y = db[i];
            if (x != y) return (x > y) - (x < y);
        }
    } else {
        const uint8_t* ops = plan->op;
        for (int64_t i = 0; i < k; ++i) {
            int r = sort_scalar_cmp(ops[i], da[i], db[i]);
            if (r) return r;
        }
        /* Defensive: compare extra slots by word if runtime length exceeds static arity. */
        for (int64_t i = k; i < m; ++i) {
            int r = sort_word_cmp(da[i], db[i]);
            if (r) return r;
        }
    }
    return (la > lb) - (la < lb);  /* Equal prefix: shorter sequence sorts first. */
}
#define LESS_FLAT(ctx, a, b) (sort_flat_cmp((ctx)->flat, (a), (b)) < 0)
PYADAMAS_TIMSORT(flat, LESS_FLAT)

/* Decorate-sort-undecorate for flat scalar records (i/x/u/f): packs keys
   contiguously, sorts indices stably (ties broken by original index), then permutes. */
#define SORT_KEYS_MAX_WORDS ((int64_t)(64 << 20) / (int64_t)sizeof(int64_t))
#define SORT_KEYS_MIN_LEN 64

static inline __attribute__((always_inline)) int sort_key_lt(const PaSortContext* ctx, int64_t ia, int64_t ib) {
    const int64_t* a = ctx->keys + ia * ctx->flat->n;
    const int64_t* b = ctx->keys + ib * ctx->flat->n;
    int arity = ctx->flat->n;
    if (ctx->flat->all_word) {
        /* Unroll common 1..4 integer arities; force inline across multiple sort call sites. */
        switch (arity) {
            case 1:
                if (a[0] != b[0]) return a[0] < b[0];
                break;
            case 2:
                if (a[0] != b[0]) return a[0] < b[0];
                if (a[1] != b[1]) return a[1] < b[1];
                break;
            case 3:
                if (a[0] != b[0]) return a[0] < b[0];
                if (a[1] != b[1]) return a[1] < b[1];
                if (a[2] != b[2]) return a[2] < b[2];
                break;
            case 4:
                if (a[0] != b[0]) return a[0] < b[0];
                if (a[1] != b[1]) return a[1] < b[1];
                if (a[2] != b[2]) return a[2] < b[2];
                if (a[3] != b[3]) return a[3] < b[3];
                break;
            default:
                for (int j = 0; j < arity; ++j) {
                    int64_t x = a[j], y = b[j];
                    if (x != y) return x < y;
                }
        }
    } else {
        const uint8_t* ops = ctx->flat->op;
        for (int j = 0; j < arity; ++j) {
            int r = sort_scalar_cmp(ops[j], a[j], b[j]);
            if (r) return r < 0;
        }
    }
    return ia < ib;  /* Break ties by original index to preserve stability. */
}
#define LESS_KEY(ctx, a, b) sort_key_lt(ctx, a, b)
PYADAMAS_TIMSORT(keys, LESS_KEY)

/* Stable distribution for flat signed records with a compact first column.
   Use the existing scratch arrays. A bucket contains at most 16 records;
   otherwise the original index array is still intact for timsort. */
static int sort_dense_records(const int64_t* keys, int arity, int64_t n,
                              int64_t* idx, int64_t* ends) {
    int64_t lo = keys[0], hi = keys[0];
    for (int64_t i = 1; i < n; ++i) {
        int64_t x = keys[i * arity];
        if (x < lo) lo = x;
        if (x > hi) hi = x;
    }
    /* Unsigned difference also handles INT64_MIN .. INT64_MAX. */
    uint64_t span = (uint64_t)hi - (uint64_t)lo;
    if (span >= (uint64_t)n * 4 || span == 0) return 0;
    unsigned shift = span < (uint64_t)n ? 0 : span < (uint64_t)n * 2 ? 1 : 2;
    size_t buckets = (size_t)(span >> shift) + 1;
    memset(ends, 0, buckets * sizeof(*ends));
    for (int64_t i = 0; i < n; ++i) {
        size_t bucket = ((uint64_t)keys[i * arity] - (uint64_t)lo) >> shift;
        if (++ends[bucket] > 16) return 0;
    }
    int64_t pos = 0;
    for (size_t k = 0; k < buckets; ++k) {
        int64_t count = ends[k];
        ends[k] = pos;
        pos += count;
    }
    /* Scatter in input order. Insertion sort never moves equal keys. */
    for (int64_t i = 0; i < n; ++i) {
        size_t bucket = ((uint64_t)keys[i * arity] - (uint64_t)lo) >> shift;
        idx[ends[bucket]++] = i;
    }
    int64_t start = 0;
    for (size_t k = 0; k < buckets; ++k) {
        for (int64_t i = start + 1; i < ends[k]; ++i) {
            int64_t cur = idx[i], j = i;
            const int64_t* a = keys + cur * arity;
            while (j > start) {
                const int64_t* b = keys + idx[j - 1] * arity;
                int col = 0;
                while (col < arity && a[col] == b[col]) ++col;
                if (col == arity || a[col] > b[col]) break;
                idx[j] = idx[j - 1];
                --j;
            }
            idx[j] = cur;
        }
        start = ends[k];
    }
    return 1;
}

static int sort_flat_keys_try(PyAdamasList* l, const SortFlatPlan* p) {
    int64_t n = l->len;
    int arity = p->n;
    if (n < SORT_KEYS_MIN_LEN) return 0;
    for (int j = 0; j < arity; ++j) {
        uint8_t c = p->op[j];
        if (c != 'i' && c != 'x' && c != 'u' && c != 'f') return 0;
    }
    if (n > SORT_KEYS_MAX_WORDS / (3 * arity)) return 0;
    int64_t key_words = n * (int64_t)arity;
    /* Require every element to be a tuple of length arity. */
    for (int64_t i = 0; i < n; ++i) {
        int64_t v = l->data[i];
        if (!v) return 0;
        if (((PyAdamasList*)(uintptr_t)v)->len != arity) return 0;
    }
    size_t elems = (size_t)n;
    int64_t* buf = (int64_t*)malloc(
        (size_t)(2 * n + key_words) * sizeof(int64_t));
    if (!buf) return 0;
    int64_t* idx = buf;
    int64_t* keys = buf + n;
    int64_t* tmp = keys + key_words;
    for (int64_t i = 0; i < n; ++i) {
        const int64_t* src = ((PyAdamasList*)(uintptr_t)l->data[i])->data;
        int64_t* dst = keys + i * arity;
        for (int j = 0; j < arity; ++j) dst[j] = src[j];
        idx[i] = i;
    }
    if (!p->all_word || !sort_dense_records(keys, arity, n, idx, tmp)) {
        PaSortContext ctx = {.flat = p, .keys = keys, .scratch = tmp};
        sort_keys(&ctx, idx, n);
    }
    for (int64_t i = 0; i < n; ++i) tmp[i] = l->data[idx[i]];
    memcpy(l->data, tmp, elems * sizeof(int64_t));
    free(buf);
    return 1;
}

/* Dynamic sort (kind 3/6): classify elements into comparable families or raise TypeError. */
/* Because raw 0 and None share the same machine word in unknown slots, zero_is_num
   distinguishes kind 3 (lenient: 0 treated as NUM) from kind 6 (strict Optional/None:
   0 treated as OTHER so [1, None, 2] raises TypeError). */
enum { PA_UK_NUM = 1, PA_UK_STR = 2, PA_UK_OTHER = 4, PA_UK_PATH = 8 };

static int pa_unknown_sort_family(int64_t v, int zero_is_num) {
    if (v == 0)
        return zero_is_num ? PA_UK_NUM : PA_UK_OTHER;
    if (!pa_unknown_is_heap(v)) return PA_UK_NUM;
    int64_t boxed = 0;
    if (pa_any_intlike_box_value(v, &boxed)) return PA_UK_NUM;
    switch (((PyAdamasRc*)((uintptr_t)v - (uintptr_t)PYADAMAS_RC_HDR))->kind) {
        case PYADAMAS_RC_STR: return PA_UK_STR;
        case PYADAMAS_RC_CPYFLOAT:
        case PYADAMAS_RC_BIGINT: return PA_UK_NUM;
        /* JSON bool boxes are numeric; JSON null boxes are incomparable like None. */
        case PYADAMAS_RC_JSONBOOL: return PA_UK_NUM;
        case PYADAMAS_RC_JSONNULL: return PA_UK_OTHER;
        case PYADAMAS_RC_OBJ_PATH: return PA_UK_PATH;
        default: return PA_UK_OTHER;
    }
}

static const char* pa_uk_family_name(int fam) {
    if (fam == PA_UK_NUM) return "int";
    if (fam == PA_UK_STR) return "str";
    return "object";
}

static int pa_uk_num_cmp(int64_t a, int64_t b) {
    return pa_num_cmp_words(a, 3, b, 3);
}
#define LESS_UK_NUM(ctx, a, b) ((void)(ctx), pa_uk_num_cmp((a), (b)) == -1)
PYADAMAS_TIMSORT(uknum, LESS_UK_NUM)

static int64_t uk_path_lt(int64_t a, int64_t b) {
    return pa_path_cmp((PyAdamasPath*)(uintptr_t)a, (PyAdamasPath*)(uintptr_t)b) < 0;
}

/* Validate homogeneous comparable family for unknown elements/keys. Raises TypeError
   on mixed families or non-__lt__ OTHER values. */
static int uk_sort_family(PyAdamasList* l, int zero_is_num) {
    int fam = 0;
    for (int64_t i = 0; i < l->len; ++i)
        fam |= pa_unknown_sort_family(l->data[i], zero_is_num);
    if ((fam & (fam - 1)) != 0) {
        const char* n1 = pa_uk_family_name(fam & PA_UK_NUM ? PA_UK_NUM
                                      : fam & PA_UK_STR ? PA_UK_STR : PA_UK_OTHER);
        const char* n2 = pa_uk_family_name(fam & PA_UK_OTHER ? PA_UK_OTHER
                                      : fam & PA_UK_STR ? PA_UK_STR : PA_UK_NUM);
        char msg[160];
        snprintf(msg, sizeof msg,
                 "'<' not supported between instances of '%s' and '%s'", n1, n2);
        pa_raise_c("TypeError", msg);
        return 0;
    }
    if (fam == PA_UK_OTHER) {
        /* Allow OTHER family only when every element is a class instance defining __lt__. */
        int all_inst = 1;
        for (int64_t i = 0; i < l->len; ++i) {
            int64_t v = l->data[i];
            if (v == 0 || !pa_unknown_is_heap(v)) { all_inst = 0; break; }
            if (((PyAdamasRc*)((uintptr_t)v - (uintptr_t)PYADAMAS_RC_HDR))->kind !=
                PYADAMAS_RC_INSTANCE) { all_inst = 0; break; }
            void* f = pa_instance_dunder_fn((void*)(uintptr_t)v, 1);
            if (!f) { all_inst = 0; break; }
        }
        if (!all_inst) {
            pa_raise_c("TypeError",
                       "'<' not supported between instances of "
                       "'object' and 'object'");
            return 0;
        }
    }
    return fam;
}

/* Timsort is stable. Reverse the comparison, never the original tie order. */
static int sort_index_lt(const PaSortContext* ctx, int64_t ia, int64_t ib) {
    int64_t a = ctx->keys[ctx->reverse ? ib : ia];
    int64_t b = ctx->keys[ctx->reverse ? ia : ib];
    if (ctx->kind == 4 && ctx->desc) {
        const uint8_t* p = ctx->desc;
        return sort_desc_cmp(a, b, &p, 0) < 0;
    }
    if (ctx->kind == 2 || ctx->family == PA_UK_STR) return LESS_STR(ctx, a, b);
    if (ctx->kind == 1) return LESS_F64(ctx, a, b);
    if (ctx->kind == 5) return LESS_U64(ctx, a, b);
    if (ctx->family == PA_UK_NUM) return LESS_UK_NUM(ctx, a, b);
    if (ctx->family == PA_UK_PATH) return uk_path_lt(a, b);
    if (ctx->family == PA_UK_OTHER) {
        int64_t (*lt)(int64_t, int64_t) = pa_instance_dunder_fn((void*)(uintptr_t)a, 1);
        if (!lt) pa_raise_c("TypeError", "sort key has no __lt__");
        return lt(a, b) != 0;
    }
    return a < b;
}
PYADAMAS_TIMSORT(indices, sort_index_lt)

static void sort_permutation(PyAdamasList* dst, PyAdamasList* keys, PaSortContext ctx) {
    int64_t n = dst->len;
    if (n > (INT64_MAX - PA_HUGE_MIN_BYTES) / (2 * (int64_t)sizeof(int64_t)))
        panic_c("sort workspace too large");
    PA_PIN_SCOPE(dst);
    int64_t mark = pa_rc_mark();
    /* A user comparison can raise, allocate, or re-enter sort. Keep the input
       live and sort only indices until all comparisons have succeeded. */
    if (ctx.family == PA_UK_OTHER) {
        keys = pa_list_copy(keys);
        pa_rc_temp(keys);
    }
    ctx.keys = keys->data;
    /* A single scalar buffer owns both ranges. Its temp-stack entry is also
       released on exception unwinding, unlike a malloc cleanup attribute. */
    PyAdamasList* work = pa_list_new(2 * n, 0);
    pa_rc_temp(work);
    int64_t* idx = work->data;
    ctx.scratch = idx + n;
    for (int64_t i = 0; i < n; ++i) idx[i] = i;
    sort_indices(&ctx, idx, n);
    if (dst->len != n) pa_raise_c("ValueError", "list modified during sort");
    for (int64_t i = 0; i < n; ++i) ctx.scratch[i] = dst->data[idx[i]];
    if (dst->elem_kind == 2) pa_list_drop_bits(dst);
    memcpy(dst->data, ctx.scratch, (size_t)n * sizeof(int64_t));
    pa_rc_cleanup(mark);
}

void pa_list_sort(PyAdamasList* l, int64_t kind, PyAdamasStr* desc) {
    if (l->len < 2) return;
    if (kind < 0) {
        pa_list_sort_by_inplace(l, l, kind, desc);
        return;
    }
    int fam = 0;
    if (kind == 3 || kind == 6) {
        if (l->elem_kind == 4) kind = 1;
        else fam = uk_sort_family(l, kind == 3);
    }
    if (fam == PA_UK_OTHER || fam == PA_UK_PATH) {
        sort_permutation(l, l, (PaSortContext){.kind = kind, .family = fam});
        return;
    }
    if (l->elem_kind == 2) pa_list_drop_bits(l);
    if (kind == 2 || fam == PA_UK_STR) sort_str(NULL, l->data, l->len);
    else if (kind == 1) sort_f64(NULL, l->data, l->len);
    else if (kind == 5) sort_u64(NULL, l->data, l->len);
    else if (fam == PA_UK_NUM) sort_uknum(NULL, l->data, l->len);
    else if (kind == 4 && desc && desc->len > 0) {
        SortFlatPlan fp;
        PaSortContext ctx = {.desc = (const uint8_t*)desc->data};
        if (sort_flat_plan(ctx.desc, desc->len, &fp)) {
            if (sort_flat_keys_try(l, &fp)) return;
            ctx.flat = &fp;
            sort_flat(&ctx, l->data, l->len);
        } else sort_cmp(&ctx, l->data, l->len);
    } else sort_i64(NULL, l->data, l->len);
}

PyAdamasList* pa_sorted_list(PyAdamasList* src, int64_t kind, PyAdamasStr* desc) {
    PyAdamasList* l = pa_list_copy(src);
    pa_rc_temp(l);
    pa_list_sort(l, kind, desc);
    pa_rc_temp_take(l);
    return l;
}

/* Linear-scan min/max(key=...) over precomputed keys (kinds 0/1/2 only). */
int64_t pa_minmax_by_keys(PyAdamasList* seq, PyAdamasList* keys, int64_t kind,
                          PyAdamasStr* desc, int64_t want_max) {
if (getenv("PA_MM_DBG")) {
        fprintf(stderr, "[mm] seq=%p slen=%lld keys=%p klen=%lld kind=%lld want=%lld\n",
                (void*)seq, (long long)(seq ? seq->len : -1), (void*)keys,
                (long long)(keys ? keys->len : -1), (long long)kind, (long long)want_max);
    }
    (void)desc;
    const char* empty_msg = want_max ? "max() arg is an empty sequence"
                                     : "min() arg is an empty sequence";
    if (!seq) pa_raise_c("TypeError", "min/max expects an iterable");
    if (seq->len == 0) pa_raise_c("ValueError", empty_msg);
    if (!keys || keys->len != seq->len)
        pa_raise_c("RuntimeError", "min/max: key table size mismatch");
    if (kind != 0 && kind != 1 && kind != 2)
        pa_raise_c("TypeError", "min/max(key=) is not supported for this key type yet");
    int64_t bi = 0;
    for (int64_t i = 1; i < seq->len; ++i) {
        int better = 0;
        if (kind == 0) {
            int64_t a = keys->data[i], b = keys->data[bi];
            better = want_max ? (a > b) : (a < b);
        } else if (kind == 1) {
            double a, b;
            memcpy(&a, &keys->data[i], sizeof a);
            memcpy(&b, &keys->data[bi], sizeof b);
            better = want_max ? (a > b) : (a < b);
        } else {
            int64_t pa = keys->data[i], pb = keys->data[bi];
            if (pa_nanbox_is_ptr(pa)) pa = pa_nanbox_untag_ptr(pa);
            if (pa_nanbox_is_ptr(pb)) pb = pa_nanbox_untag_ptr(pb);
            PyAdamasStr* sa = (PyAdamasStr*)(uintptr_t)pa;
            PyAdamasStr* sb = (PyAdamasStr*)(uintptr_t)pb;
            int64_t n = sa->len < sb->len ? sa->len : sb->len;
            int c = n ? memcmp(sa->data, sb->data, (size_t)n) : 0;
            if (c == 0) c = (sa->len < sb->len) ? -1 : (sa->len > sb->len ? 1 : 0);
            better = want_max ? (c > 0) : (c < 0);
        }
        if (better) bi = i;
    }
    int64_t v = seq->data[bi];
    pa_rc_inc_unknown(v);
    return v;
}

void pa_list_sort_by_inplace(PyAdamasList* dst, PyAdamasList* keys, int64_t kind,
                             PyAdamasStr* desc) {
    if (dst->len < 2) return;
    if (!keys || keys->len != dst->len)
        pa_raise_c("RuntimeError", "sort: key table size mismatch");
    PaSortContext ctx = {.kind = kind < 0 ? ~kind : kind, .reverse = kind < 0};
    if (ctx.kind == 3 || ctx.kind == 6) {
        if (keys->elem_kind == 4) ctx.kind = 1;
        else ctx.family = uk_sort_family(keys, ctx.kind == 3);
    }
    if (ctx.kind == 4 && desc && desc->len > 0) ctx.desc = (const uint8_t*)desc->data;
    sort_permutation(dst, keys, ctx);
}

PyAdamasList* pa_list_sorted_by(PyAdamasList* src, PyAdamasList* keys, int64_t kind,
                                PyAdamasStr* desc) {
    PyAdamasList* l = pa_list_copy(src);
    pa_rc_temp(l);
    pa_list_sort_by_inplace(l, keys, kind, desc);
    pa_rc_temp_take(l);
    return l;
}
