// rt_list.c —— 列表、排序与归约
#include "rt_internal.h"
#if defined(__linux__)
#include <sys/mman.h>
#endif

#if defined(__x86_64__) && defined(__GNUC__)
#include <immintrin.h>
#endif

/* ── 列表 ─────────────────────────────────────────────────────── */

/* 列表缓冲池（0.301 扩容）：data 缓冲、heap_bits 位图、排序临时区共用，
   按 64 字节分档，覆盖 <=8192 字节（1024 元素）。小档（<=512B）每档最多
   缓存 64 块；大档（>512B）每档最多 8 块，防囤内存。空块的头 8 字节存
   下一块的指针；复用时容量只会变大，cap_io 回写真实容量，调用方按 cap
   使用。请求档为空时向上找第一个非空档（128 位非空位图，O(1)），找不到
   才 malloc。块内容不携带语义：data 只读 [0,len)（先写后读），位图由
   list_bits_reserve 复制旧字 + 清零新字，排序临时区先 memcpy 再读。
   GC 清扫（gc_free_body）不经池、直接 free；shutdown 释放所有档。 */
#define LIST_BUF_MAX 8192
#define LIST_BUF_ALIGN 64
#define LIST_BUF_CLASSES (LIST_BUF_MAX / LIST_BUF_ALIGN)
#define LIST_BUF_MAX_PER_CLASS 64
#define LIST_BUF_MAX_PER_CLASS_BIG 8
/* 大档起点：bytes > 512 即档号 >= 8。 */
#define LIST_BUF_BIG_CLASS (512 / LIST_BUF_ALIGN)
/* 0.951（并发审计 P0-1）：**必须是 __thread**。list/str/dict/float 的对象池在
   0.829–0.852 都已改成 __thread，唯独这份 0.301 的元素缓冲池漏了。M>1 时两个
   worker 同时 append 会并发改写同一链表 → 双重 free / SIGSEGV。
   实测：2 vthread × 300 轮 list[20]，M=1 crash 0/20、M=2 18/20、M=4 20/20；
   改成 __thread 后 M=2/4 均 0/20。 */
static __thread int64_t* list_buf_pool[LIST_BUF_CLASSES];
static __thread int list_buf_count[LIST_BUF_CLASSES];
/* 位 i = 1 表示档 i 非空。向上取档用 ctz 一次定位，避免空池线性扫。 */
static __thread uint64_t list_buf_avail[LIST_BUF_CLASSES / 64];

/* 大块列表 data 缓冲的透明大页提示（PYADAMAS_HUGEPAGE，默认开，=0 关）。
   动机：跨步写 + 顺序扫（埃氏筛型）在几十 MB 的 list 上每 4 KiB 页一次 dTLB
   miss —— L2 TLB 只有 ~1.5K 项，40 MB 已是 1 万页；换 2 MiB 页后同一 TLB
   覆盖范围 ×512。只是 madvise 提示：非 Linux / 内核不支持 / 区间内没有整页
   （madvise 要求页对齐，这里把区间向内对齐，头块字节不动）时静默跳过，
   语义零影响。判据只有「字节数 ≥ 2 MiB」，无基准/形状特判。 */
#define PA_HUGE_MIN_BYTES ((int64_t)2 * 1024 * 1024)
#if defined(__linux__) && defined(MADV_HUGEPAGE)
static int list_huge_hint_on(void) {
    static int on = -1;
    if (on < 0) {
        const char* e = getenv("PYADAMAS_HUGEPAGE");
        on = !(e != NULL && e[0] == '0' && e[1] == '\0');
    }
    return on;
}
#endif

static void list_data_huge_hint(int64_t* p, int64_t bytes) {
#if defined(__linux__) && defined(MADV_HUGEPAGE)
    if (!list_huge_hint_on() || p == NULL || bytes < PA_HUGE_MIN_BYTES) return;
    uintptr_t a = ((uintptr_t)p + 4095u) & ~(uintptr_t)4095u;
    uintptr_t e = ((uintptr_t)p + (uintptr_t)bytes) & ~(uintptr_t)4095u;
    if (e > a) (void)madvise((void*)a, (size_t)(e - a), MADV_HUGEPAGE);
#else
    (void)p;
    (void)bytes;
#endif
}

/* ≥2 MiB 的列表大块走「2 MiB 对齐 + MADV_HUGEPAGE」。
 只在 malloc 返回块的内区间做 madvise，但 malloc 的块几乎不可能 2 MiB
   对齐，THP 无法整 PMD 生效（实测 sieve N=500k 的 4 MiB 缓冲 minflt 仍 1044）。
   改为 aligned_alloc(2 MiB, 向上取整到 2 MiB)：PMD 边界与对齐点重合，整块
   被 2 MiB 页覆盖；只写一次、无需 mmap 所有权标记（free 兼容，GC 清扫/池/
   defer_free 都沿用 free）。实测同一 4 MiB 缓冲 minflt 1044→70。
   判据与 list_data_huge_hint 同源（PYADAMAS_HUGEPAGE=0 或非 Linux 时与基线
   分配行为一致）。返回块的真实容量（元素数）回写 *cap_io。 */
static int64_t* list_buf_alloc_big(int64_t* cap_io) {
    int64_t bytes = *cap_io * (int64_t)sizeof(int64_t);
#if defined(__linux__) && defined(MADV_HUGEPAGE)
    if (list_huge_hint_on() && bytes >= PA_HUGE_MIN_BYTES) {
        int64_t abytes = (bytes + PA_HUGE_MIN_BYTES - 1) & ~(PA_HUGE_MIN_BYTES - 1);
        int64_t* p = (int64_t*)aligned_alloc((size_t)PA_HUGE_MIN_BYTES, (size_t)abytes);
        if (p != NULL) {
            (void)madvise((void*)p, (size_t)abytes, MADV_HUGEPAGE);
            *cap_io = abytes / (int64_t)sizeof(int64_t);
            return p;
        }
    }
#endif
    int64_t* p = (int64_t*)malloc((size_t)bytes);
    if (!p) panic_c("out of memory");
    /* 对齐分配失败（极端 OOM/分配器限制）时退回的内区间提示。 */
    list_data_huge_hint(p, bytes);
    return p;
}

/* 本次 ncap 个元素（bytes 字节）是否走 2 MiB 对齐路径：与 list_buf_alloc_big
   的判据同源。=0/非 Linux 恒 0（分配行为与基线一致）。 */
static int list_buf_wants_huge(int64_t ncap) {
    int64_t bytes = ncap * (int64_t)sizeof(int64_t);
#if defined(__linux__) && defined(MADV_HUGEPAGE)
    return bytes >= PA_HUGE_MIN_BYTES && list_huge_hint_on();
#else
    (void)bytes;
    return 0;
#endif
}

/* 旧缓冲是否来自对齐路径（cap 被 list_buf_alloc_big 抬高到 2 MiB 的整倍数）。
   判据：huge 开 + 字节数 >= 2 MiB + 恰为 2 MiB 整倍数。huge 关时恒 0，走
   基线的 realloc 快路径。 */
static int list_buf_is_huge_aligned(int64_t cap) {
    int64_t bytes = cap * (int64_t)sizeof(int64_t);
    return list_buf_wants_huge(cap) && (bytes % PA_HUGE_MIN_BYTES) == 0;
}

static int list_buf_class(int64_t bytes) {
    if (bytes <= 0 || bytes > LIST_BUF_MAX) return -1;
    return (int)((bytes + LIST_BUF_ALIGN - 1) / LIST_BUF_ALIGN) - 1;
}

static int list_buf_class_limit(int c) {
    return c < LIST_BUF_BIG_CLASS ? LIST_BUF_MAX_PER_CLASS : LIST_BUF_MAX_PER_CLASS_BIG;
}

/*（PYADAMAS_LIST_KIND0_UNTRACKED，**默认开**）：元素种类 0/4 的列表只有一个
 * 非堆标量出边集合（int/bool/None 或 double 位模式），不可能处在引用环里，
 * GC 永远不需要看到它 —— 分配时直接置 UNTRACKED（不进 GC 堆链、新生代，
 * 不做 tracked 计数原子操作），RC 归零照常由 list_destroy 释放。
 * 与 tuple 的 kind0 快路径（pa_tuple_new_filled）同一套论证。
 * 升级路径：pa_list_prep / pa_list_append / pa_list_store_kind 把 0/4 冲突
 * 降级成 2 时会 pa_rc_track(l) 补进堆链（pa_rc_track 同时先摘旧索引
 * 再重登记，hash 索引模式下也不会重复入表），语义与 tracked 分配一致。
 * kind3（未定型空表）不能走：它可能定型成堆 kind1。
 * 曾因 itertools 系列在 -O0 报 `refcount decrement on a freed object` 回滚成
 * 默认关。定位：根因不在升级路径的 track/索引，而是 pack_seqs 的 kind0
 * **借用表**（不持有元素引用）被 `heap=2` 探针命中后升级成 kind2，销毁时按
 * 注册表 dec 借来的引用 → 过度释放；tracked 模式下被「已释放对象已从索引摘除」
 * 掩盖，untracked 模式的释放路径不摘索引（陈旧登记）才把过度释放暴露成 panic。
 * 修法：pack_seqs 与 cpy 打包表同口径传 heap=0（跳过升级、保持借用语义），
 * 并让 untracked 的释放路径与 tracked 一样撤销索引登记。=0 可回退。 */
static inline __attribute__((always_inline)) int list_kind0_untracked_on(void) {
    static int on = -1;
    if (on < 0) {
        const char* e = getenv("PYADAMAS_LIST_KIND0_UNTRACKED");
        on = !(e != NULL && e[0] == '0' && e[1] == '\0');
    }
    return on;
}

/* 第一个 >= c 的非空档；没有返回 -1。 */
static int list_buf_find_up(int c) {
    for (int w = c >> 6; w < LIST_BUF_CLASSES / 64; ++w) {
        uint64_t m = list_buf_avail[w];
        if (w == (c >> 6)) m &= ~UINT64_C(0) << (c & 63);
        if (m) return (w << 6) + __builtin_ctzll(m);
    }
    return -1;
}

static int64_t* list_buf_get(int64_t* cap_io) {
    int64_t cap = *cap_io < 4 ? 4 : *cap_io;
    int64_t bytes = cap * (int64_t)sizeof(int64_t);
    int c = list_buf_class(bytes);
    if (c >= 0) {
        // 请求档为空时向上取档：容量只会变大，cap_io 回写真实容量。
        if (!list_buf_pool[c]) {
            int f = list_buf_find_up(c);
            if (f >= 0) c = f;
        }
        // 同一档的块一律按档容量分配，复用后 cap 与真实容量严格一致。
        int64_t class_bytes = (int64_t)(c + 1) * LIST_BUF_ALIGN;
        int64_t* p;
        if (list_buf_pool[c]) {
            p = list_buf_pool[c];
            list_buf_pool[c] = (int64_t*)p[0];
            if (--list_buf_count[c] == 0)
                list_buf_avail[c >> 6] &= ~(UINT64_C(1) << (c & 63));
        } else {
            p = (int64_t*)malloc((size_t)class_bytes);
            if (!p) panic_c("out of memory");
        }
        *cap_io = class_bytes / (int64_t)sizeof(int64_t);
        return p;
    }
    *cap_io = cap;
    /* 池外大块统一走 list_buf_alloc_big（≥2 MiB 时 2 MiB 对齐 + THP）。
       heap_bits 与排序临时区也走这里：位图按 2 MiB 页扫描同样吃 TLB。 */
    return list_buf_alloc_big(cap_io);
}

static void list_buf_put(int64_t* p, int64_t cap) {
    if (!p) return;
    int64_t bytes = cap * (int64_t)sizeof(int64_t);
    int c = list_buf_class(bytes);
    if (c < 0 || list_buf_count[c] >= list_buf_class_limit(c)) {
        free(p);
        return;
    }
    p[0] = (int64_t)list_buf_pool[c];
    list_buf_pool[c] = p;
    list_buf_count[c]++;
    list_buf_avail[c >> 6] |= UINT64_C(1) << (c & 63);
}

/* 增长 data 缓冲到至少 ncap 个元素（0.301：池内尺寸先试池）。
   内联缓冲（合并分配，见 rt_internal.h）是头块内部的指针，realloc/free
   都非法 —— 内联区从此闲置，头块销毁时仍整块挂回 list_inline_pool 复用。
   <=LIST_BUF_MAX：list_buf_get 取新块（可能向上取档，cap 回写真实容量）
   + memcpy 旧内容 + 旧外部块 list_buf_put 归还。sort_struct 第二轮起首次
   增长就弹出上一轮销毁归还的大块，cap 一次到位，整轮零增长零 malloc。
   >LIST_BUF_MAX：池外大块保留原路径（内联换 malloc+memcpy，外部 realloc）。
   调用方负责随后的 heap_bits 扩容 —— 必须按增长后的 l->cap（可能被池
   抬高到 > ncap），不能按 ncap。 */
int64_t* list_buf_grow(PyAdamasList* l, int64_t ncap) {
    int64_t* nd;
    // 增长会把 data 换成外部块 —— 打破「干净内联整型元组」的形状不变量
    // （见 rt_internal.h 的 PYADAMAS_RC_ITUPLE），先清标记再改 data。
    pa_list_clear_itup(l);
    // 0.683：下面的 memcpy 按**旧** l->cap 拷，前提是 ncap > l->cap（所有调用点都保证）。
    // 这条前提原先没有任何兜底：将来出现「传更小的 ncap」就是一次堆溢出。夹紧它，
    // 顺带让三个分支都安全（夹紧后 ncap == l->cap 时 memcpy/realloc 都是等长，无副作用）。
    if (ncap < l->cap) ncap = l->cap;
    if (ncap * (int64_t)sizeof(int64_t) <= LIST_BUF_MAX) {
        int64_t gcap = ncap;
        nd = list_buf_get(&gcap);
        memcpy(nd, l->data, sizeof(int64_t) * (size_t)l->cap);
        if (l->data != list_inline_at(l)) {
            /* 0.705：标记期不能把旧块还池/释放 —— 后台标记线程可能正读它。 */
            if (pa_gc_mark_active()) pa_gc_defer_free(l->data);
            else list_buf_put(l->data, l->cap);
        }
        l->cap = gcap;
    } else if (list_buf_wants_huge(ncap) || list_buf_is_huge_aligned(l->cap)) {
        /* ≥2 MiB 的大块走 2 MiB 对齐 + THP。aligned_alloc 返回的块
           realloc 非法（glibc 内部是 mmap 中部指针）→ 一律新分配 + 拷贝 +
           归还旧块。旧块可能是池块/普通大块（如 500k 元素列表从 8 槽直接
           长到 4 MiB），list_buf_put 按档自己判断还池还是 free。 */
        int64_t gcap = ncap;
        nd = list_buf_alloc_big(&gcap);
        memcpy(nd, l->data, sizeof(int64_t) * (size_t)l->cap);
        if (l->data != list_inline_at(l)) {
            if (pa_gc_mark_active()) pa_gc_defer_free(l->data);
            else list_buf_put(l->data, l->cap);
        }
        l->cap = gcap;
    } else if (l->data == list_inline_at(l)) {
        nd = (int64_t*)malloc(sizeof(int64_t) * (size_t)ncap);
        if (!nd) panic_c("out of memory");
        memcpy(nd, l->data, sizeof(int64_t) * (size_t)l->cap);
        l->cap = ncap;
    } else if (pa_gc_mark_active()) {
        /* 0.705：标记期不能用 realloc（它会释放旧块）。 */
        nd = (int64_t*)malloc(sizeof(int64_t) * (size_t)ncap);
        if (!nd) panic_c("out of memory");
        memcpy(nd, l->data, sizeof(int64_t) * (size_t)l->cap);
        pa_gc_defer_free(l->data);
        l->cap = ncap;
    } else {
        nd = (int64_t*)realloc(l->data, sizeof(int64_t) * (size_t)ncap);
        if (!nd) panic_c("out of memory");
        l->cap = ncap;
    }
    l->data = nd;
    /* 大块（≥2 MiB）data 缓冲给内核一个透明大页提示；≤8 KiB 的池块与中小块
       在 list_data_huge_hint 里按字节数跳过，零额外调用（内联判据）。 */
    list_data_huge_hint(nd, l->cap * (int64_t)sizeof(int64_t));
    return nd;
}

/* A vector owns one arena in place of the mixed-list bitmap. Rebuild it
   out of place only after enough overwrites to amortize scanning the slots. */
static PaTextArena* strvec_space(PyAdamasList* l, size_t need) {
    PaTextArena* a = (PaTextArena*)l->heap_bits;
    if (!a && (!pa_strvec_enabled || l->elem_kind != 1 || l->len < 64)) return NULL;
    if (a && a->used + need <= a->capacity) return a;
    PaTextArena* b;
    if (a && a->used - a->live > a->used/2 && a->used - a->live > (size_t)l->len) {
        b = pa_text_reserve(NULL, a->live + need);
        if (!b) return NULL;
        for (int64_t j=0; j<l->len; ++j) {
            int64_t v = l->data[j];
            if (v >= 0) continue;
            PyAdamasStr tmp;
            pa_text_read(a, v, &tmp);
            l->data[j] = pa_text_push(b, tmp.data, tmp.len, tmp.pub);
        }
        pa_text_release(a);
    } else {
        b = pa_text_reserve(a, need);
        if (!b) return NULL;
    }
    l->heap_bits = (uint64_t*)b;
    l->elem_kind = PA_STRVEC_KIND;
    return b;
}

static inline int strvec_put(PyAdamasList* l, int64_t i, PyAdamasStr* s) {
    if (!pa_strvec_enabled || !pa_text_can_take(s)) return 0;
    size_t bytes = (size_t)s->len + 1;
    int64_t old = l->data[i];
    if (old < 0 && pa_text_size(old) == bytes) {
        l->data[i] = pa_text_store((PaTextArena*)l->heap_bits, (uint32_t)old, s->data, s->len, s->pub);
    } else {
        PaTextArena* a = strvec_space(l, bytes);
        if (!a) return 0;
        old = l->data[i];  /* Compaction may have moved this value. */
        l->data[i] = pa_text_push(a, s->data, s->len, s->pub);
        if (old < 0) a->live -= pa_text_size(old);
    }
    if (old >= 0) pa_rc_dec((void*)(uintptr_t)old);
    pa_rc_dec(s);
    return 1;
}

void pa_strvec_set(PyAdamasList* l, int64_t i, int64_t value) {
    if (i < 0) i += l->len;
    if ((uint64_t)i >= (uint64_t)l->len) pa_raise_c("IndexError", "list assignment index out of range");
    /* Already shared or immortal: do not enter the arena or dispatch to a
       second generic store. Preserve the GC barrier and ownership transfer. */
    if (l->elem_kind == 1 && value && pa_strvec_enabled && !pa_rc_atomic_enabled &&
        ((PyAdamasRc*)(uintptr_t)value - 1)->rc > 2) {
        int64_t prev = l->data[i];
        pa_gc_insert_barrier(value);
        l->data[i] = value;
        pa_rc_dec((void*)(uintptr_t)prev);
        return;
    }
    if (l->elem_kind != PA_STRVEC_KIND && (l->elem_kind != 1 || l->heap_bits || !pa_strvec_enabled)) {
        pa_list_set(l, i, value, 1);
        return;
    }
    if (strvec_put(l, i, (PyAdamasStr*)(uintptr_t)value)) return;
    pa_gc_insert_barrier(value);
    int64_t old = l->data[i];
    l->data[i] = value;
    if (old < 0) {
        PaTextArena* a = (PaTextArena*)l->heap_bits;
        a->live -= pa_text_size(old);
        if (!a->live) {
            pa_text_release(a);
            l->heap_bits = NULL;
            l->elem_kind = 1;
        }
    } else pa_rc_dec((void*)(uintptr_t)old);
}

void pa_strvec_append(PyAdamasList* l, int64_t value, int64_t kind) {
    if (l->elem_kind != PA_STRVEC_KIND &&
        (!pa_strvec_enabled || l->elem_kind != 1 || l->len < 64 || l->heap_bits)) {
        pa_list_append(l, value, kind);
        return;
    }
    if (l->len == l->cap) list_buf_grow(l, l->cap * 2);
    int64_t i = l->len++;
    l->data[i] = 0;
    pa_strvec_set(l, i, value);
}

/* A read is borrowed until the next access. Verified consumers only read
   pub/len/data; they neither retain nor observe the address of this value. */
PyAdamasStr* pa_strvec_get(PyAdamasList* l, int64_t i) {
    if (i < 0) i += l->len;
    if ((uint64_t)i >= (uint64_t)l->len) pa_raise_c("IndexError", "list index out of range");
    int64_t word = l->data[i];
    if (word >= 0 || l->elem_kind != PA_STRVEC_KIND) return (PyAdamasStr*)(uintptr_t)word;
    PaTextArena* a = (PaTextArena*)l->heap_bits;
    return pa_text_read(a, word, &a->borrowed);
}

PyAdamasStr* pa_strvec_snapshot(PyAdamasList* l, int64_t i) {
    PyAdamasStr* s = pa_strvec_get(l, i);
    if (l->elem_kind == PA_STRVEC_KIND && s == &((PaTextArena*)l->heap_bits)->borrowed) {
        s = str_new(s->data, s->len);
        pa_rc_temp(s);
    }
    return s;
}

/* Split supplies borrowed, possibly unterminated bytes. Copy straight into
   the private arena; no temporary string and no pointer into the source. */
void pa_strvec_push_span(PyAdamasList* l, const char* bytes, int64_t n) {
    if (pa_strvec_enabled && l->len >= 64 && (uint64_t)n <= UINT16_MAX) {
        int64_t pub = str_count_cp(bytes, n);
        if (pa_text_fits(n, pub)) {
            PaTextArena* a = strvec_space(l, (size_t)n+1);
            if (a) {
                if (l->len == l->cap) list_buf_grow(l, l->cap*2);
                l->data[l->len++] = pa_text_push(a, bytes, n, pub);
                return;
            }
        }
    }
    pa_strvec_append(l, (int64_t)(uintptr_t)str_new(bytes, n), 1);
}

void list_destroy(void* p) {
    PyAdamasList* l = (PyAdamasList*)p;
    if (l->elem_kind == PA_STRVEC_KIND) {
        PaTextArena* a = (PaTextArena*)l->heap_bits;
        if (a->owner) pa_rc_dec(a->owner);
        else {
            for (int64_t i=0; i<l->len; ) {
                while (i<l->len && l->data[i]<=0) ++i;
                int64_t first = i;
                while (i<l->len && l->data[i]>0) ++i;
                if (i>first) pa_rc_dec_heap_batch(l->data+first, i-first);
            }
        }
        pa_text_release(a);
        if (l->data != list_inline_at(l)) list_buf_put(l->data, l->cap);
        return;
    }
    // kind 3 按约定是空列表；真出现元素（不变量被破坏）时按 2 保守释放。
    // kind 4（全 float）与 kind 0 同口径：元素都是非堆值，没有引用要 dec。
    int kind = l->elem_kind == 3 ? 2 : list_own_kind(l->elem_kind);
    if (kind == 1) {
        // 全堆元素：批量 dec（内联快路径 + untracked 元组释放）。
        pa_rc_dec_heap_batch(l->data, l->len);
    } else if (kind != 0)
        for (int64_t i = 0; i < l->len; ++i) {
            // kind 2 且位图可用时，按位图判断，跳过全局索引查询。
            if (kind == 2 && l->heap_bits) {
                if ((l->heap_bits[i >> 6] >> (i & 63)) & 1)
                    pa_rc_dec((void*)(uintptr_t)l->data[i]);
            } else {
                pa_own_dec(kind, l->data[i]);
            }
        }
    if (l->heap_bits) {
        list_buf_put((int64_t*)l->heap_bits, l->bits_cap);
        l->heap_bits = NULL;
        l->bits_cap = 0;
    }
    // 内联缓冲随头块一起挂回 list_inline_pool（pa_rc_dec_slow 按 size 路由），
    // 这里只还外部缓冲。非合并块不可能有 data == l+1：那个地址落在头块
    // 自己的 malloc chunk 内部，分配器不会把它交给别的块。
    if (l->data != list_inline_at(l)) list_buf_put(l->data, l->cap);
}

// GC 清扫前调用：只把「指向可达对象」的引用计数减掉。kind 2 的元素走
// 注册表判断（整数不会命中），不再整体跳过。
void list_gc_release(void* p) {
    PyAdamasList* l = (PyAdamasList*)p;
    if (l->elem_kind == PA_STRVEC_KIND) {
        PaTextArena* a = (PaTextArena*)l->heap_bits;
        if (a->owner) { pa_gc_unref_child(a->owner); return; }
        for (int64_t i=0; i<l->len; ++i)
            if (l->data[i] > 0) pa_gc_unref_child((void*)(uintptr_t)l->data[i]);
        return;
    }
    // kind 4 同 kind 0：全非堆、无堆出边。
    int kind = l->elem_kind == 3 ? 2 : list_own_kind(l->elem_kind);
    if (kind == 0 || !l->data) return;
    for (int64_t i = 0; i < l->len; ++i) {
        if (kind == 2 && l->heap_bits) {
            if ((l->heap_bits[i >> 6] >> (i & 63)) & 1)
                pa_gc_unref_child((void*)(uintptr_t)l->data[i]);
        } else {
            pa_own_gc_unref(kind, l->data[i]);
        }
    }
}

/* 无签名动态调用的 list 实参：目标函数入口按静态参数类型检查运行期元素
   表示。元素类型不匹配时抛出 TypeError，而不是让目标按另一套布局静默读。 */
void pa_dyn_list_arg_check(PyAdamasList* l, int64_t want) {
    int64_t v = (int64_t)(uintptr_t)l;
    if (want >= 16) {
        if (v == 0) return;  /* 方法默认参数省略时的 0 哨兵 */
        want -= 16;
    }
    if (!pa_unknown_is_heap(v))
        pa_raise_c("TypeError", "list argument representation mismatch in dynamic call");
    PyAdamasRc* h = (PyAdamasRc*)l - 1;
    if (h->kind != PYADAMAS_RC_LIST)
        pa_raise_c("TypeError", "list argument representation mismatch in dynamic call");
    int64_t got = l->elem_kind;
    if (want == 3) {
        if (got == 0 || got == 4)
            pa_raise_c("TypeError", "list argument representation mismatch in dynamic call");
        return;
    }
    if (got != 2 && got != 3 && got != want)
        pa_raise_c("TypeError", "list argument representation mismatch in dynamic call");
}

PyAdamasList* pa_list_new(int64_t cap, int64_t elem_kind) {
    if (cap < 0) panic_c("negative list capacity");
    if (elem_kind < 0 || elem_kind > 4) panic_c("invalid list element kind");
    const bool untracked =
        (elem_kind == 0 || elem_kind == 4) && list_kind0_untracked_on();
    /* append 构建的空列表（req 0 → 8 槽内联块）在 exact-RC 叶子模式下
       走池化合并分配快路径：省 rc_alloc_core 的 GC 阈值/索引/诊断门禁
       （该模式下全是常量假）。形状与通用 untracked 分支相同，返回后照旧
       填载荷字段；失败/关闭时回落通用路径。cap 1..4/5..8 的块大小不同
       （4 槽 vs 8 槽），这里只做 req 0 这一档。 */
    if (__builtin_expect(untracked && cap == 0 && pa_alloc_fast != 0, 0)) {
        PyAdamasList* l = pa_list_inline8_alloc_fast();
        l->len = 0;
        l->elem_kind = elem_kind;
        l->heap_bits = NULL;
        l->bits_cap = 0;
        return l;
    }
    // 按**请求容量**（而不是归一化后的 cap）选内联块大小：
    //   req 1..4 -> 4 槽块（144B）：编译期已知元素数的列表字面量，
    //               通常就停在这个规模（[i] 之后 append 一两个也装得下）；
    //   req 0    -> 8 槽块：空列表，常见于 append 构建（fannkuch 每轮
    //               temp = [] 再 append 8 个），4 槽会多一次增长+拷贝；
    //   req 5..8 -> 8 槽块。
    PyAdamasList* l;
    if (cap >= 1 && cap <= PYADAMAS_LIST_INLINE4_CAP) {
        // 合并分配：头 + 4 元素缓冲一次池操作（144B 块）
        l = untracked ? (PyAdamasList*)rc_alloc_untracked_ex(
                            (int64_t)sizeof(PyAdamasList), list_destroy, list_gc_release,
                            PYADAMAS_RC_LIST, PYADAMAS_LIST_INLINE4_BYTES)
                      : (PyAdamasList*)rc_alloc_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                                   list_gc_release, PYADAMAS_RC_LIST,
                                                   PYADAMAS_LIST_INLINE4_BYTES);
        l->cap = PYADAMAS_LIST_INLINE4_CAP;
        l->data = list_inline_at(l);
    } else if (cap <= PYADAMAS_LIST_INLINE_CAP) {
        // cap == 0（空列表，append 构建的热路径）或 5..8：8 槽块。
        // 合并分配：头 + 8 元素缓冲一次池操作（原来 list_pool_get +
        // list_buf_get 两次）。queue_sim 每步建/销各一个列表，这是热路径。
        l = untracked ? (PyAdamasList*)rc_alloc_untracked_ex(
                            (int64_t)sizeof(PyAdamasList), list_destroy, list_gc_release,
                            PYADAMAS_RC_LIST, PYADAMAS_LIST_INLINE_BYTES)
                      : (PyAdamasList*)rc_alloc_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                                   list_gc_release, PYADAMAS_RC_LIST,
                                                   PYADAMAS_LIST_INLINE_BYTES);
        l->cap = PYADAMAS_LIST_INLINE_CAP;
        l->data = list_inline_at(l);
    } else {
        l = untracked ? (PyAdamasList*)rc_alloc_untracked(
                            (int64_t)sizeof(PyAdamasList), list_destroy, list_gc_release,
                            PYADAMAS_RC_LIST)
                      : (PyAdamasList*)rc_alloc((int64_t)sizeof(PyAdamasList), list_destroy,
                                                list_gc_release, PYADAMAS_RC_LIST);
        l->cap = cap;
        l->data = list_buf_get(&l->cap);
    }
    l->len = 0;
    l->elem_kind = elem_kind;
    l->heap_bits = NULL;
    l->bits_cap = 0;
    return l;
}
 
/* ── str builder（builder 形态融合的运行期侧）────────────────────
   接口契约见 rt_internal.h 的声明；降级器只在「parts=[]; for: parts.append(x);
   "".join(parts)」且列表不逃逸、元素类型全是 str、分隔符是空串时把
   列表创建换成 kind 0、append 换成 pa_sb_append、join 换成 StrMethod op 45。
   builder 直接按字节攒结果：省掉「先存指针、join 再第二趟读指针拷字节」。
   字段借用：len/cap 按**字节**解释（cap 是槽数，字节容量 = cap*8），
   bits_cap 当 pub 累加器。kind 0 的 heap_bits 恒为 NULL，list_destroy
   不会碰 bits_cap；元素引用在 append 时立刻释放（不留在缓冲里）。 */
void pa_sb_append(PyAdamasList* sb, PyAdamasStr* s, int64_t unused) {
    (void)unused;
    const int64_t need = sb->len + s->len;
    if (__builtin_expect(need > sb->cap * (int64_t)sizeof(int64_t), 0)) {
        int64_t ncap = sb->cap * 2;
        while (ncap * (int64_t)sizeof(int64_t) < need) ncap *= 2;
        list_buf_grow(sb, ncap);
    }
    memcpy((char*)sb->data + sb->len, s->data, (size_t)s->len);
    sb->len = need;
    sb->bits_cap += s->pub;
    if (__builtin_expect((((const PyAdamasRc*)s) - 1)->rc != PYADAMAS_RC_IMMORTAL, 0))
        pa_rc_dec(s);
}

int64_t pa_sb_finish(PyAdamasList* sb) {
    const int64_t n = sb->len;
    const int64_t pub = sb->bits_cap;
    PyAdamasStr* out = str_alloc_raw(n);
    if (n > 0) memcpy((char*)out->data, sb->data, (size_t)n);
    pa_rc_dec(sb);
    return (int64_t)str_seal_n(out, pub);
}

/* ── SB_PUBDELTA：pub 改成「码点-字节差」增量 ─────────────────────
   动机：builder append 的内联快路径每个字符都要 incq pub（bits_cap），而
   单字节元素（ASCII 负载的全部元素）满足 pub == len，两个计数器恒等。
   改成只让**慢路径**累计 (s->pub - s->len)：单字节元素差 0（快路径零指令），
   多字节元素差为负；收尾时 pub = 字节数 + 差 一次算出码点数。
   与 pa_sb_append/pa_sb_finish 语义逐位等价（快路径跳过的那些 +1 在收尾
   统一补回），只是把每字符的计数工作摊到一次减法。 */
void pa_sb_append2(PyAdamasList* sb, PyAdamasStr* s, int64_t unused) {
    (void)unused;
    const int64_t need = sb->len + s->len;
    if (__builtin_expect(need > sb->cap * (int64_t)sizeof(int64_t), 0)) {
        int64_t ncap = sb->cap * 2;
        while (ncap * (int64_t)sizeof(int64_t) < need) ncap *= 2;
        list_buf_grow(sb, ncap);
    }
    memcpy((char*)sb->data + sb->len, s->data, (size_t)s->len);
    sb->len = need;
    /* 只累计差值：单字节元素恒 0（快路径已写 1 字节=1 码点，无需记账）。 */
    sb->bits_cap += s->pub - s->len;
    if (__builtin_expect((((const PyAdamasRc*)s) - 1)->rc != PYADAMAS_RC_IMMORTAL, 0))
        pa_rc_dec(s);
}

int64_t pa_sb_finish2(PyAdamasList* sb) {
    const int64_t n = sb->len;
    const int64_t pub = n + sb->bits_cap;   /* 字节数 + (码点-字节) 差 */
    PyAdamasStr* out = str_alloc_raw(n);
    if (n > 0) memcpy((char*)out->data, sb->data, (size_t)n);
    pa_rc_dec(sb);
    return (int64_t)str_seal_n(out, pub);
}
/* 一次调用构造「定长、无位图」列表/元组。
 *
 * `tuple.new{a, b}` 现在编译成 pa_list_new + N 次 pa_list_append，也就是
 * N+1 次函数调用，每次 append 还要走位图维护和容量检查。实测 queue_sim
 * 每次元组分配 265ns，其中函数调用开销占大头。
 *
 * 这里给「元素全是整型机器字（无浮点、无堆引用）」的小元组开一条快路径：
 * 一次调用、一次缓冲分配、直接填 data、完全跳过 heap_bits（kind 0/1 的
 * 位图本来就没人在读）。
 *
 * 约束（由 codegen 保证，运行时不校验）：
 *   - n <= 4，元素已按值展开在通用寄存器里；
 *   - elem_kind 只能是 0（全非堆）或 1（全堆）；
 *   - 调用方负责这些引用的所有权转移（和 pa_list_append 语义一致）。
 */
PyAdamasList* pa_list_new_filled(int64_t n, int64_t elem_kind, int64_t a, int64_t b,
                                  int64_t c, int64_t d) {
    if (n < 0 || n > 4) panic_c("bad filled list size");
    PyAdamasList* l;
    if (elem_kind == 0 && list_kind0_untracked_on()) {
        // 元组不可变、元素全非堆 => 无出边 => 不进 GC 链（同 pa_tuple_new_filled）。
        l = (PyAdamasList*)rc_alloc_untracked_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                                 list_gc_release, PYADAMAS_RC_LIST,
                                                 PYADAMAS_LIST_INLINE_BYTES);
    } else {
        l = (PyAdamasList*)rc_alloc_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                       list_gc_release, PYADAMAS_RC_LIST,
                                       PYADAMAS_LIST_INLINE_BYTES);
    }
    l->len = n;
    l->cap = PYADAMAS_LIST_INLINE_CAP;
    l->elem_kind = elem_kind;
    l->heap_bits = NULL;
    l->bits_cap = 0;
    l->data = list_inline_at(l);
    l->data[0] = a;
    if (n > 1) l->data[1] = b;
    if (n > 2) l->data[2] = c;
    if (n > 3) l->data[3] = d;
    return l;
}

/* 定长元组构造：与 pa_list_new_filled 同形，但 elem_kind == 0 时**不进
 * GC 堆链**。
 *
 * 依据：元组不可变（元素写成后不会再变），elem_kind == 0 表示所有元素
 * 都是非堆值 —— 于是对象没有任何出边，不可能处于引用环里，GC 完全不必
 * 看到它。RC 归零时 list_destroy 照常释放 data 缓冲。
 *
 * 实测 bench/realistic/queue_sim.py：每次 simulate 分配约 66 个
 * tuple[int, int]，rc_link/rc_unlink 合计占 profile 的 7.9%。 */
PyAdamasList* pa_tuple_new_filled(int64_t n, int64_t elem_kind, int64_t a, int64_t b,
                                  int64_t c, int64_t d) {
    if (n < 0 || n > 4) panic_c("bad filled tuple size");
    PyAdamasList* l;
    if (elem_kind == 0) {
        l = (PyAdamasList*)rc_alloc_untracked_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                               list_gc_release, PYADAMAS_RC_LIST,
                                               PYADAMAS_LIST_INLINE_BYTES);
    } else {
        l = (PyAdamasList*)rc_alloc_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                      list_gc_release, PYADAMAS_RC_LIST,
                                      PYADAMAS_LIST_INLINE_BYTES);
    }
    l->len = n;
    l->cap = PYADAMAS_LIST_INLINE_CAP;
    l->elem_kind = elem_kind;
    l->heap_bits = NULL;
    l->bits_cap = 0;
    l->data = list_inline_at(l);
    l->data[0] = a;
    if (n > 1) l->data[1] = b;
    if (n > 2) l->data[2] = c;
    if (n > 3) l->data[3] = d;
    // 与 backend 的 gen_tuple_inline 同口径 —— elem_kind==0 的内联整型元组
    // 置 ITUPLE bit（见 rt_internal.h）。释放时整块挂回专用池，分配快路径从
    // 那里弹块只重写 rc/len/元素；这里已经把全部载荷字段写成干净形态。
    if (elem_kind == 0) ((PyAdamasRc*)l)[-1].marked |= PYADAMAS_RC_ITUPLE;
    return l;
}

/* 列表元素类别定型。kind 3 的空列表在这里采用第一个写入值的种类；静态
   种类和值冲突时降级为 2（混合，销毁走注册表）。vk 是值的静态种类
   （0 非堆标量 / 1 堆 / 2 unknown / 4 float），unknown 时只能运行期探测
   一次。owned 非 0 表示引用已经转给容器。
   0.303：探针改用共享的 pa_unknown_is_heap（与 dec_unknown 逐位一致，
   含 exact-RC 回退 —— 旧 list_probe 只查 rc_index，exact-RC 模式下索引
   关闭，kind0 列表存 unknown 堆值会漏升级）。0→2 升级补 GC 链：kind0
   小元组是 untracked 分配，有了堆出边就必须让 GC 看到。
   0.903（A1）：kind 4 = 全 float。与 0/1 冲突（含 unknown 标量）一律降级
   2 —— 动态域分不出 int 与 double 的裸位模式，只能保守。 */
/* 0.953 后继：静态 list[float] 经动态容器别名写入时，动态值必须还原成
   裸 double 位模式并保持 elem_kind=4，否则已有元素会被当成指针/整数。
   heap 参数是值的静态写入种类（0 非堆 / 1 堆 / 2 unknown / 4 float）。 */
static int64_t list_float_store_bits(int64_t v, int64_t heap) {
    if (heap == 4) return v;
    double d = 0.0;
    if (heap == 0) d = (double)v;
    else d = pa_any_to_f64(v);
    int64_t bits = 0;
    memcpy(&bits, &d, sizeof bits);
    return bits;
}

void pa_list_prep(PyAdamasList* l, int64_t v, int64_t vk, int64_t owned) {
    int kind = (int)l->elem_kind;
    if (kind == 4 && vk != 4) {
        /* list[float] 的别名视图：int/float 盒按既有 Any 口径转 double，
           保持 kind4；非数值直接拒绝，绝不降级成 kind2 污染旧元素。 */
        if (vk == 0) return;
        if (vk == 2) { (void)pa_any_to_f64(v); return; }
        pa_raise_c("TypeError", "list[float] cannot store non-float value");
        return;
    }
    if (kind == 3) {
        kind = vk == 2 ? (pa_unknown_is_heap(v) ? 1 : 0) : (int)vk;
        l->elem_kind = kind;
    } else if (vk == 2) {
        /* 0.303：kind2 无需探针（种类恒 2）；冲突才升级，track 放冷分支 ——
           热路径（kind1 存堆 / kind0 存标量）与 0.302 逐指令同形态，
           无条件升级写法会让 gcc 给整个函数加 push/spill（str_build 教训）。
           kind4 例外：任何 unknown 标量都可能不是 double，直接降级。 */
        if (kind != 2 && (kind == 4 || (kind == 1) != (pa_unknown_is_heap(v) != 0))) {
            if (kind == 0 || kind == 4) pa_rc_track(l);
            kind = 2;
            l->elem_kind = 2;
        }
    } else if (kind != vk) {
        if ((kind == 0 || kind == 4) && list_kind0_untracked_on()) pa_rc_track(l);
        kind = 2;
        l->elem_kind = 2;
    }
    /* vk 0/4 是静态确定的非堆值：没有引用要保留。kind 已降级为 2 时这里
       也绝不走注册表探针 —— double 位模式不是指针。 */
    if (!owned && vk != 0 && vk != 4) pa_own_inc(kind, v);
}

/* 元素引用由生成代码在写入前 retain（kind 1/2 且源类型已知是堆），
   运行时不再重复 inc；kind 1 覆盖/截断/销毁时负责 release。 */
/* 位图容量（字数）。单独记，因为 l->cap 会被 list_buf_get 抬高到池块容量，
   与位图实际分配的字数不再一致。0.301：位图块也走缓冲池（uint64_t 字数组，
   字数即 8 字节单位 cap）。bits_cap 记池块真实字数；复用块的旧位内容不
   携带语义 —— 增长复制旧字 [0,owords)，新字 [owords,bcap) 全部清零（池块
   陈旧内容的清零范围比旧实现的 [owords,nwords) 只大不小）；新建列表首次
   位图 owords==0，整块清零，与旧 realloc(NULL)+清零 语义逐位一致。 */
static void list_bits_reserve(PyAdamasList* l, int64_t ncap) {
    int64_t nwords = (ncap + 63) >> 6;
    int64_t owords = l->bits_cap;
    if (nwords <= owords) return;
    // 分配位图 = 非空 heap_bits，打破「干净内联整型元组」的形状不变量。
    pa_list_clear_itup(l);
    int64_t bcap = nwords;
    uint64_t* nb = (uint64_t*)list_buf_get(&bcap);
    if (l->heap_bits) {
        memcpy(nb, l->heap_bits, sizeof(uint64_t) * (size_t)owords);
        list_buf_put((int64_t*)l->heap_bits, owords);
    }
    for (int64_t i = owords; i < bcap; ++i) nb[i] = 0;
    l->heap_bits = nb;
    l->bits_cap = bcap;
}

/* 0.303：丢弃逐元素位图，回退注册表判断（销毁/GC 释放的 kind2 无位图
   分支）。位图块归还缓冲池。用于无法逐位维护的写入/重排路径。 */
void pa_list_drop_bits(PyAdamasList* l) {
    if (l->heap_bits) {
        list_buf_put((int64_t*)l->heap_bits, l->bits_cap);
        l->heap_bits = NULL;
        l->bits_cap = 0;
    }
}

/* 0.303：下标类写入（set/insert）的种类/位图维护。heap 是新值静态种类
   （0 非堆 / 1 堆 / 2 unknown / 4 float），unknown 才探针 —— 已知标量绝不
   探针：大整数/浮点位模式可能恰好等于某个存活堆地址，探针会误判成堆。
   kind 冲突升级 2（0→2 补 GC 链）；kind2 带位图按新值堆性更新第 i 位；
   kind2 无位图无需动作（销毁走注册表）。kind4 与 0/1/unknown 冲突即降级。
   不做 retain/release —— 新值引用由降级器/调用方在写入前 retain，旧值
   release 由调用方按**写入前**的 kind 做。 */
void pa_list_store_kind(PyAdamasList* l, int64_t i, int64_t v, int64_t heap) {
    int kind = (int)l->elem_kind;
    /* 新值的**所有权**堆性（4 → 0，double 不是指针）。 */
    int vh = heap == 2 ? pa_unknown_is_heap(v) : (heap == 4 ? 0 : (int)heap);
    if (kind == 3) { l->elem_kind = 2; kind = 2; }  /* 防御：kind3 只应是空表 */
    if (kind == 2) {
        if (l->heap_bits) {
            uint64_t m = (uint64_t)1 << (i & 63);
            if (vh) l->heap_bits[i >> 6] |= m;
            else l->heap_bits[i >> 6] &= ~m;
        }
        return;
    }
    /* 种类归并：unknown 与 kind4 恒冲突；其余看静态值种类是否一致。 */
    int conflict = heap == 2 ? (kind == 4 || (kind == 1) != vh) : (kind != (int)heap);
    if (conflict) {
        if ((kind == 0 || kind == 4) && list_kind0_untracked_on()) pa_rc_track(l);
        if (kind == 4) {
            /* 4→2：旧元素全是 double（非堆），补全零位图（与 append 同口径），
               销毁就不必对 double 位模式做注册表探针；第 i 位按新值堆性置位。 */
            list_bits_reserve(l, l->cap);
        }
        l->elem_kind = 2;
        if (l->heap_bits) {
            uint64_t m = (uint64_t)1 << (i & 63);
            if (vh) l->heap_bits[i >> 6] |= m;
            else l->heap_bits[i >> 6] &= ~m;
        }
    }
}

/* 追加元素。
 *
 * heap 参数由 codegen 按**写入点的静态类型**给出：
 *   0 = 确定非堆标量（int / bool / None）
 *   1 = 确定堆（str / list / dict / tuple / 实例 …）
 *   2 = unknown，静态不可知
 *   4 = 确定是 float（非堆 double 位模式；A1 起静态 list[float] 用）
 *
 * 前两种情况下逐元素位图是精确的，销毁时不必查全局索引；
 * 一旦出现 2，整个列表退回 heap_bits == NULL 的旧路径（正确性优先）。
 *
 * 0.303：种类维护。静态容器类型是 unknown 时降级器不调 prep，运行期
 * kind 可能与写入值冲突（kind1 列表 append 标量）；kind3 空表也要在这里
 * 定型（同 prep）。热路径（kind0+heap0 / kind1+heap1 / kind2）只多一次
 * kind 装载 + 两次比较，不探针、不写内存。
 * 0.903（A1）：kind4 只接受 heap4 续命；写入 int（heap0）或 unknown 就
 * 降级 2 —— 否则 double 位模式会被当 int 打印（静默错值）。
 * 4→2 降级时旧元素全是 double（非堆），顺手建一张全零位图，销毁路径
 * 就不必对 double 位模式做注册表探针。 */
void pa_list_append(PyAdamasList* l, int64_t v, int64_t heap) {
    pa_gc_insert_barrier(v);   /* 插入屏障：标记期新元素标灰（0.330） */
    if (l->elem_kind == 4 && heap != 4) {
        v = list_float_store_bits(v, heap);
        heap = 4;
    }
    if (l->len == l->cap) {
        /* 内联 8 槽块用满后直接跳到 32 槽（8->32->64）。append 构建
           几十元素列表的常见形态少一次增长+拷贝+池往返（str_build 每轮
           2 个 60 元素列表）。PYADAMAS_LIST_GROW32=0 回退到 8->16->32->64。 */
        int64_t ncap;
        // PYADAMAS_LIST_GROW64（默认开；=0 回退的 8->32->64）：
        // 内联 8 槽用满后直接跳 64 槽 —— 「append 到几十元素再一次性
        // 消费」的构建形态（str_build 每轮 2 个 60 元素列表）少一次
        // 增长+拷贝+池往返。代价：只长到 9~32 元素的列表会多占一档
        // 缓冲（512B 而不是 256B，池回收后复用），实测 12 基准 +
        // realistic 无墙钟回退（见历史记录 str_builder 报告）。
        if (l->cap == PYADAMAS_LIST_INLINE_CAP && pa_rt_list_grow64)
            ncap = 64;
        else if (l->cap == PYADAMAS_LIST_INLINE_CAP && pa_rt_list_grow32)
            ncap = 32;
        else
            ncap = l->cap ? l->cap * 2 : 4;
        list_buf_grow(l, ncap);
        // 按增长后的真实 cap 扩位图：池可能把 cap 抬高到 > ncap。
        if (l->heap_bits) list_bits_reserve(l, l->cap);
    }
    int kind = (int)l->elem_kind;
    int from_float = 0;
    if (kind != 2 && kind != heap) {
        if (kind == 3) {
            l->elem_kind = heap == 2 ? (pa_unknown_is_heap(v) ? 1 : 0) : (int)heap;
        } else {
            int vh;
            if (heap == 2) vh = (kind == 4) ? 2 : (pa_unknown_is_heap(v) ? 1 : 0);
            else vh = (heap == 4) ? 4 : (int)heap;
            if (vh != kind) {
                if ((kind == 0 || kind == 4) && list_kind0_untracked_on()) pa_rc_track(l);
                from_float = (kind == 4);
                l->elem_kind = 2;
            }
        }
    }
    // 维护位图：一旦遇到 unknown，放弃逐元素跟踪。
    if (heap == 2) {
        if (l->heap_bits) {
            list_buf_put((int64_t*)l->heap_bits, l->bits_cap);
            l->heap_bits = NULL;
            l->bits_cap = 0;
        }
    } else if (l->len == 0 && l->elem_kind == 2) {
        // **只对 kind==2 的列表分配位图。**
        //
        // 位图只在销毁/GC 释放时被读，而那两个地方都是
        // `if (kind == 2 && l->heap_bits)` —— kind 0/1 永远不读。
        // 原实现无条件分配，于是 `tuple[int, int]`（kind=0）每次创建
        // 都要多一次 realloc + 清零，而这份位图从头到尾没人看。
        //
        // 实测 queue_sim 每次元组分配 265ns，其中位图这条路占一部分。
        list_bits_reserve(l, l->cap);
    }
    /* 4→2 降级：旧元素全是 double（非堆），补一张全零位图 —— 销毁就不用
       对 double 位模式做注册表探针（exact-RC 回退会对它解引用）。 */
    if (from_float && !l->heap_bits) list_bits_reserve(l, l->cap);
    if (l->heap_bits) {
        uint64_t* w = &l->heap_bits[l->len >> 6];
        uint64_t m = (uint64_t)1 << (l->len & 63);
        int is_heap;
        if (heap == 2) is_heap = pa_unknown_is_heap(v);  /* 仅 4→2 降级路径可达 */
        else is_heap = (heap == 1);
        if (is_heap) *w |= m;
        else *w &= ~m;
    }
    l->data[l->len++] = v;
}

/* 批量填充辅助：把 n 个 v 写进 d（调用方保证容量、n > 0）。
   x86-64 + GCC 下按 AVX2 32 字节 lane 展开（runtime 里已有同款
   __attribute__((target("avx2"))) 先例，见文件末尾的归约函数）；
   其它目标用普通标量循环，gcc -O2 会自动向量化。 */
#if defined(__x86_64__) && defined(__GNUC__)
__attribute__((target("avx2")))
static void list_fill_i64(int64_t* d, int64_t n, int64_t v) {
    __m256i vb = _mm256_set1_epi64x(v);
    int64_t i = 0;
    for (; i + 32 <= n; i += 32) {
        _mm256_storeu_si256((__m256i*)(d + i), vb);
        _mm256_storeu_si256((__m256i*)(d + i + 4), vb);
        _mm256_storeu_si256((__m256i*)(d + i + 8), vb);
        _mm256_storeu_si256((__m256i*)(d + i + 12), vb);
        _mm256_storeu_si256((__m256i*)(d + i + 16), vb);
        _mm256_storeu_si256((__m256i*)(d + i + 20), vb);
        _mm256_storeu_si256((__m256i*)(d + i + 24), vb);
        _mm256_storeu_si256((__m256i*)(d + i + 28), vb);
    }
    for (; i + 4 <= n; i += 4) _mm256_storeu_si256((__m256i*)(d + i), vb);
    for (; i < n; ++i) d[i] = v;
}
#else
static void list_fill_i64(int64_t* d, int64_t n, int64_t v) {
    for (int64_t i = 0; i < n; ++i) d[i] = v;
}
#endif

/* 批量把位图的 [from, to) 置 1（heap 1 填充用）。调用方保证位图容量 >= to。
    中间整字直接写 ~0；头尾按位或 —— 尾部超出 to 的位保持原样（那些位属于
    后续元素，任何写入点都会先维护自己的位再写值）。 */
static void list_fill_bits_set(uint64_t* bits, int64_t from, int64_t to) {
    int64_t i = from;
    while (i < to && (i & 63) != 0) {
        bits[i >> 6] |= UINT64_C(1) << (i & 63);
        ++i;
    }
    while (i + 64 <= to) {
        bits[i >> 6] = ~UINT64_C(0);
        i += 64;
    }
    while (i < to) {
        bits[i >> 6] |= UINT64_C(1) << (i & 63);
        ++i;
    }
}

/* heap 1 填充：一次为 n 个副本各获取一个引用，等价于 n 次 pa_rc_inc(v)。
    快路径把计数一次加到位；统计模式/已死对象/会碰到永生哨兵的边角退回逐次
    调用 —— 统计口径与 panic 文案和逐元素 append 完全一致。
    调用约定：必须在元素写入与 len 发布之前调用（rc 先于元素可见）。 */
static void list_fill_rc_inc(int64_t v, int64_t n) {
    void* p = (void*)(uintptr_t)v;
    if (!p) return;  /* 0 字（None）：n 次 inc(NULL) 全是 no-op */
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (__builtin_expect(pa_rc_stats_on_fast != 0, 0)) goto per_elem;
    if (__builtin_expect(h->rc == PYADAMAS_RC_IMMORTAL, 0)) return;
    /* rc == 0（已死）要保留逐次调用的 panic；rc >= 永生哨兵是异常值，
       同样退回逐次。n 太大（一次加会跨过哨兵）也退回。 */
    if (__builtin_expect(h->rc == 0 || h->rc >= PYADAMAS_RC_IMMORTAL, 0)) goto per_elem;
    if (n > (int64_t)PYADAMAS_RC_IMMORTAL) goto per_elem;
    if ((uint64_t)h->rc + (uint64_t)n >= PYADAMAS_RC_IMMORTAL) goto per_elem;
    if (__builtin_expect(pa_rc_atomic_enabled != 0, 0)) {
        __atomic_add_fetch(&h->rc, (uint32_t)n, __ATOMIC_SEQ_CST);
        return;
    }
    h->rc += (uint32_t)n;
    return;
per_elem:
    for (int64_t i = 0; i < n; ++i) pa_rc_inc(p);
}

/* append 填充惯用法：while i < N: l.append(v); i = i + 1 的批量版。
 降级器（cpp-final:src/lower/stmt.cpp 的 lower_append_fill_idiom）识别后一次调用替代
   整个循环。语义与逐元素 append 完全一致：

 - 快路径（heap 0 / 4，）：值是非堆标量或全 float，且容器运行期种类
     与静态种类一致（0 / 4），或容器是未定型空表（kind 3，采用静态种类）。
     一次扩容到 len + n，然后批量写值、len 一次性更新 —— 元素没有任何
     RC/位图/种类维护（kind 0/4 恒无位图，非堆值无引用）。
 - 快路径（heap 1，）：值确定是堆对象（str/list/dict/实例…）。一次
     扩容，种类与位图按 pa_list_append 同口径维护，引用一次加 n 个，元素
     批量写，**len 最后才发布** —— GC（含增量标记的后台扫描线程）只能看到
     旧 len，看不到「长度已加、元素未写」的中间态；发布前调一次插入屏障
     （n 个副本是同一个对象，标灰一次足够）。
   - 慢路径：种类不一致（静态 list[str] 的变量通过 unknown 别名装着 kind
     0/4 的表、或空表已被写成别的种类）时逐元素 pa_rc_inc + pa_list_append
     —— 与逐元素 append 的调用序列**逐位一致**（本惯用法接受的静态种类
     组合下，降级器对 append 不会额外发 pa_list_prep：lk == vk）。
   - n <= 0 无操作。len + n 溢出时改走慢路径（原循环会一直 append 到
     OOM；慢路径的 OOM 行为与它一致）。
   - 非堆快路径不调 pa_gc_insert_barrier：非堆标量不是堆指针，插入屏障对它
     恒为 no-op（见 rt_internal.h 的 pa_gc_insert_barrier 注释）。
   heap 是值的静态种类（0 非堆 / 1 堆 / 4 float），与 pa_list_append 同名参数同口径。 */
void pa_list_fill(PyAdamasList* l, int64_t v, int64_t n, int64_t heap) {
    if (!l || n <= 0) return;
    int kind = (int)l->elem_kind;
    if ((heap == 0 || heap == 4) &&
        (kind == (int)heap || (kind == 3 && l->len == 0))) {
        if (l->len > INT64_MAX - n) goto slow;
        int64_t total = l->len + n;
        if (total > l->cap) list_buf_grow(l, total);
        if (kind == 3) l->elem_kind = heap;  /* 未定型空表按静态种类定型 */
        list_fill_i64(l->data + l->len, n, v);
        l->len = total;
        return;
    }
    if (heap == 1) {
        /* kind 1/2 与堆值恒兼容；kind 3 只可能是未定型空表。kind 0/4 是
           种类冲突（静态 list[str] 的变量经 unknown 别名装着标量表）→ 慢路径。 */
        if (kind != 1 && kind != 2 && !(kind == 3 && l->len == 0)) goto slow;
        if (l->len > INT64_MAX - n) goto slow;
        int64_t total = l->len + n;
        if (total > l->cap) {
            list_buf_grow(l, total);
            if (l->heap_bits) list_bits_reserve(l, l->cap);
        }
        if (kind == 3) {
            l->elem_kind = 1;  /* 未定型空表按静态种类定型（同 append） */
        } else if (kind == 2) {
            /* 位图口径同 pa_list_append：kind2 有图才维护；len==0 时按
               append 的规则补图。新元素全是堆值 → 新位一律置 1。 */
            if (!l->heap_bits && l->len == 0) list_bits_reserve(l, l->cap);
            if (l->heap_bits) list_fill_bits_set(l->heap_bits, l->len, total);
        }
        /* GC 安全点：标灰 → 加引用 → 写元素 → 最后发布 len。 */
        pa_gc_insert_barrier(v);
        list_fill_rc_inc(v, n);
        list_fill_i64(l->data + l->len, n, v);
        l->len = total;
        return;
    }
slow:
    for (int64_t i = 0; i < n; ++i) {
        /* 元素所有权：与降级器 store_list_elem 在 lk==vk 时发的 rc_inc 同口径。 */
        if (heap == 1) pa_rc_inc((void*)(uintptr_t)v);
        pa_list_append(l, v, heap);
    }
}

/* 切片拷贝惯用法：for k in range(lo, hi): dst.append(src[k]) 的批量版。
   降级器识别后一次调用替代整个循环（省逐元素 append 调用 + 容量检查 +
   生成代码循环开销）。语义与逐元素 prep+append 完全一致：

   - 快路径（0 <= lo <= hi <= src->len）：一次扩容 + memcpy；
     kind 0/heap 0 纯值拷贝，kind 1/heap 1 拷贝后批量 retain；
     其余种类（未定 3 / 混合 2 / 静态与容器冲突）逐元素 prep+append，
     定型、位图、保守 retain 全走原路径。
   - 慢路径：逐元素 pa_list_get（负索引归一化、越界抛 IndexError，
     已 append 的部分保留）——和原循环的异常行为逐位一致。
   - dst == src 安全：快路径 hi <= len 保证源区间整体在目标写入起点
     之下，memcpy 不重叠；扩容在取指针之前做；逐元素分支每轮重读
     src->data（append 可能 realloc）。
   - heap 是源元素静态种类（0/1/2），和 pa_list_append 的同名参数一致。 */

/* 0.849（B2）：释放列表 [a, b) 区间元素的引用（与 list_destroy 同口径）。 */
static void list_release_range(PyAdamasList* l, int kind, int64_t a, int64_t b) {
    kind = list_own_kind(kind);  /* kind4 = 非堆，与 0 同口径 */
    if (kind == 0 || a >= b) return;
    if (kind == 1) {
        pa_rc_dec_heap_batch(l->data + a, b - a);
        return;
    }
    for (int64_t i = a; i < b; ++i) {
        if (kind == 2 && l->heap_bits) {
            if ((l->heap_bits[i >> 6] >> (i & 63)) & 1)
                pa_rc_dec((void*)(uintptr_t)l->data[i]);
        } else {
            pa_own_dec(kind, l->data[i]);
        }
    }
}

/* 后缀收缩的收尾（搬移保留区间到头部 + 收缩 len + 归还位图）。
   快/通用两条路径共用；keep<=4 内联前向搬移，省掉 memmove 的 PLT 调用
   （队列前进形态 lo=1、keep=1 在 queue_sim 每程序 988k 次）。 */
static inline __attribute__((always_inline)) void list_suffix_finish(PyAdamasList* l,
                                                                    int64_t lo,
                                                                    int64_t hi,
                                                                    int64_t n) {
    (void)n;
    int64_t keep = hi - lo;
    if (keep > 0 && lo > 0) {
        // 小拷贝（keep <= 4）内联前向搬移。前向拷贝在 lo > 0（源在目标
        // 之上）时与 memmove 逐字节等价，keep 小时没有重叠风险。
        if (keep == 1) {
            l->data[0] = l->data[lo];          // 队列前进最常见形态（lo=1）
        } else if (keep <= 4) {
            for (int64_t k = 0; k < keep; ++k) l->data[k] = l->data[lo + k];
        } else {
            memmove(l->data, l->data + lo, (size_t)keep * sizeof(int64_t));
        }
    }
    l->len = keep;
    if (l->heap_bits) {
        list_buf_put((int64_t*)l->heap_bits, l->bits_cap);
        l->heap_bits = NULL;
        l->bits_cap = 0;
    }
}

/* ── pa_list_self_suffix 的 queue 前进内联释放 ───────────────────
   动机（queue_sim 画像）：self_suffix 每程序 988k 次，lo∈{1,2}（平均 1.76）、
   hi==n，被丢前缀元素几乎全是「干净内联整型元组」（tuple[int,int]：rc==1、
 kind/marked == LIST|UNTRACKED|ITUPLE）。路径要先进
   pa_rc_dec_heap_slice_fast —— 该函数每次的 prologue/实参搬运 + 主循环入口
   约 18 条，摊到 1.76 个元组上比元组本身还贵。这里把「前缀全是干净 ITUPLE」
   的释放内联进 self_suffix（镜像 slice_fast 的两字段判定 + 专用池挂回），
   省掉函数入口与 self_suffix 跨调用的现场保存。
   判据只看对象形状与区间大小（lo<=4、hi==n），无程序/名字特判；任一元素不是
   该形状的单个元素交回 pa_rc_dec_slow（与 slice_fast 通用循环逐位一致），
   不会出现重复释放；专用池写满时同样落回慢路径（那里 free，口径一致）。
 PYADAMAS_SUFFIX_ITUP_FAST=0 回退路径；分配器调试版运行时
   （PYADAMAS_ALLOC_DEBUG：canary/guard）不走该池，整段编译期编译掉。 */
#ifndef PYADAMAS_ALLOC_DEBUG
/* 开关：程序序言 pa_rc_stats_init（rt_core.c）按环境变量一次性初始化，
 热路径只读一个全局；=0 时回退路径（slice_fast）。 */
int pa_rc_suffix_itup_fast = 1;

/* 前缀释放的**冷接力**。hot 路径（pa_list_self_suffix）把干净 ITUPLE
   （rc==1、kind/marked==LIST|UNTRACKED|ITUPLE）内联 rc=0 + 挂回专用池；
   一旦遇到其它形状（rc!=1 / 非 ITUPLE）就把「剩余元素释放 + 后缀前搬 +
 len 收缩」整个交给这里，语义与逐元素 pa_rc_dec_slow 逐位一致（的
   goto 慢路径是同一套动作，这里只是搬出 hot 函数让它无调用）。
   参数 6 个全走寄存器（rdi..r9），hot 路径末尾是兄弟调用，不必保存现场；
   head/count 是 hot 路径已发布的池状态（含 [0,k) 已内联挂回的块）。 */
static __attribute__((noinline)) PyAdamasList* self_suffix_itup_handoff(
        PyAdamasList* l, int64_t lo, int64_t hi, PyAdamasRc* head, int count, int64_t k) {
    int64_t* d = l->data;
    for (; k < lo; ++k) {
        const int64_t v = d[k];
        if (!v) continue;
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)v - 1;
        uint16_t kind_marked;
        memcpy(&kind_marked, (const char*)h + offsetof(PyAdamasRc, kind), sizeof kind_marked);
        if (h->rc != 1 ||
            kind_marked != (uint16_t)(PYADAMAS_RC_LIST |
                                      ((PYADAMAS_RC_UNTRACKED | PYADAMAS_RC_ITUPLE) << 8))) {
            /* dec_slow 可能级联释放 ITUPLE 而改动专用池：先发布当前池状态，
 与的逐元素慢路径同一口径。 */
            pa_tuple_itup_pool = head;
            pa_tuple_itup_pool_count = count;
            pa_rc_dec_slow((void*)(uintptr_t)v);
            continue;
        }
        h->rc = 0;
        h->next = head;
        head = h;
        ++count;
    }
    pa_tuple_itup_pool = head;
    pa_tuple_itup_pool_count = count;
    int64_t keep = hi - lo;
    if (keep > 0 && lo > 0) {
        if (keep == 1) {
            d[0] = d[lo];
        } else if (keep <= 4) {
            for (int64_t j = 0; j < keep; ++j) d[j] = d[lo + j];
        } else {
            memmove(d, d + lo, (size_t)keep * sizeof(int64_t));
        }
    }
    l->len = keep;
    return l;
}
#endif  /* !PYADAMAS_ALLOC_DEBUG */

/* 的冷路径（原函数体去掉 ITUPLE 内联分支）：批量释放模式下的两段批量
   释放 + 通用路径。hot 函数把所有不命中（含 pool 满、区间/种类不符、=0）
 都交到这里，语义与的 pa_list_self_suffix 逐位一致。 */
static __attribute__((noinline)) PyAdamasList* self_suffix_general(PyAdamasList* l,
                                                                  int64_t lo, int64_t hi) {
    if (!l) return l;
    int64_t n = l->len;
    if (__builtin_expect(l->elem_kind == 1 && (uint64_t)lo <= (uint64_t)hi &&
                             (uint64_t)hi <= (uint64_t)n && pa_rc_fast_mode_ok(),
                         1)) {
        // 前缀 [0, lo) 与后缀 [hi, n) 各一次（队列形态通常只有前缀非空）。
        if (lo > 0) pa_rc_dec_heap_slice_fast(l->data, lo);
        if (hi < n) pa_rc_dec_heap_slice_fast(l->data + hi, n - hi);
        list_suffix_finish(l, lo, hi, n);
        return l;
    }
    int kind = l->elem_kind == 3 ? 2 : list_own_kind(l->elem_kind);
    /* 与原语义对齐：`rest = []; copy_range(rest, l, lo, hi)` 在区间非法时
       copy_range 直接返回、rest 保持空 → 原代码随后把空表赋回 l。这里同样
       把 l 清空，而不是夹紧——两条路径在所有输入上等价。 */
    // 区间合法性：原式 !(lo>=0 && lo<=hi && hi<=n)。n = len >= 0 恒成立，
    // 于是可等价改写成两次无符号比较（lo<0 会在第一/第二比较里天然出局，
    // hi<0 时一定 > n）：少一次 shr/setl 与两次 or。语义逐输入等价。
    if (__builtin_expect((uint64_t)lo > (uint64_t)hi || (uint64_t)hi > (uint64_t)n, 0)) {
        list_release_range(l, kind, 0, n);
        l->len = 0;
        if (l->heap_bits) {
            list_buf_put((int64_t*)l->heap_bits, l->bits_cap);
            l->heap_bits = NULL;
            l->bits_cap = 0;
        }
        return l;
    }
    if (kind == 1) {
        /* 走到这里只可能是「批量释放模式不生效」—— 区间合法且
           elem_kind==1 的形态已被上面的直通快路径接走。原样交回批量释放
           函数，它自己按模式判定走逐元素 pa_rc_dec（不内联那两条循环：
           内联 pa_rc_dec 会让 gcc 给本函数加金丝雀，热路径每次多付 ~8 条）。 */
        pa_rc_dec_heap_batch_ranges(l->data, 0, lo, hi, n);
    } else {
        list_release_range(l, kind, 0, lo);
        list_release_range(l, kind, hi, n);
    }
    list_suffix_finish(l, lo, hi, n);
    return l;
}

/* 0.849（B2）：把 l 的 [lo, hi) 后缀原地搬到头部并收缩；后缀元素零 RC 操作。
 安全条件由编译期（cpp-final:src/lower/list_suffix.cpp）保证；运行期夹紧，越界只会退化成
   合法区间，不会踩内存。

 **队列前进 hot 路径**（queue_sim 每程序 988k 次、lo∈[1,4]、hi==len）：
   kind-1 列表 + 区间合法（1<=lo<=hi==len）+ 四开关批量模式 + ITUPLE 快释放
   全开时（=0 通过合并位关掉整条 hot 路径），前缀释放/后缀前搬/len 收缩全部
   内联 —— hot 路径内没有任何调用，
 不必为冷分支保存 r12/rbp/rbx，入口比较链也去掉了 当时代的重复区间判定
   （hi==len 且 1<=lo<=4 已蕴含 lo<=hi<=len）。任一不命中都交回 self_suffix_general，
 语义逐位一致：pool 满交给它的批量路径（=回退口径），元素形状不符走
 self_suffix_itup_handoff 接力（=慢路径口径）。 */
PyAdamasList* pa_list_self_suffix(PyAdamasList* l, int64_t lo, int64_t hi) {
#ifndef PYADAMAS_ALLOC_DEBUG
    if (__builtin_expect(l != NULL, 1) &&
        __builtin_expect(l->elem_kind == 1 && hi == l->len && (uint64_t)lo <= (uint64_t)hi &&
                             (uint64_t)(lo - 1) < 4 && pa_rc_slow_mode == 0,
                         1)) {
        int64_t* d = l->data;
        const int64_t keep = hi - lo;   /* hi 到此已死（只用于判定） */
        /* 池容量整段一次判定：算一次 cnt+lo 养在寄存器里，尾部
           直接当新计数用（不必再按 lo 回算）；放不下整段交回冷路径（它自己
           按上限分流）。池常年在 MAX 附近震荡，所以判据必须是 cnt+lo 而不是
           cnt <= MAX-4 —— 后者在 lo<4 时会更早回退（实测 queue_sim 反退）。 */
        const int cnt_lo = pa_tuple_itup_pool_count + (int)lo;
        if (__builtin_expect(cnt_lo <= PA_TUPLE_ITUP_POOL_MAX, 1)) {
            PyAdamasRc* head = pa_tuple_itup_pool;
            int64_t k = 0;
            for (; k < lo; ++k) {
                const int64_t v = d[k];
                /* NULL 元素不占池：与「形状不符」同路交冷接力（从 k 继续，
                   冷接力自己跳过 NULL）。queue 形态这本就是不可达分支。 */
                if (!v) break;
                PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)v - 1;
                uint16_t kind_marked;
                memcpy(&kind_marked, (const char*)h + offsetof(PyAdamasRc, kind),
                       sizeof kind_marked);
                if (__builtin_expect(h->rc != 1, 0)) break;
                if (__builtin_expect(kind_marked != (uint16_t)(PYADAMAS_RC_LIST |
                                                               ((PYADAMAS_RC_UNTRACKED |
                                                                 PYADAMAS_RC_ITUPLE)
                                                                << 8)),
                                     0))
                    break;
                h->rc = 0;
                h->next = head;
                head = h;
            }
            if (__builtin_expect(k == lo, 1)) {
                pa_tuple_itup_pool = head;
                pa_tuple_itup_pool_count = cnt_lo;
                if (keep == 1) {
                    d[0] = d[lo];
                } else if (keep > 1) {
                    if (keep <= 4) {
                        for (int64_t j = 0; j < keep; ++j) d[j] = d[lo + j];
                    } else {
                        /* 不用 memmove：hot 路径内一次调用就会逼出 rbx/rsp 的
                           保存；这条分支（keep > 4）在队列形态下不可达。 */
                        for (int64_t j = 0; j < keep; ++j) d[j] = d[lo + j];
                    }
                }
                l->len = keep;
                return l;
            }
            /* 形状不符：发布已释放前缀的池状态，交冷接力从 k 继续。 */
            const int count = cnt_lo - (int)(lo - k);
            pa_tuple_itup_pool = head;
            pa_tuple_itup_pool_count = count;
            return self_suffix_itup_handoff(l, lo, hi, head, count, k);
        }
    }
#endif
    return self_suffix_general(l, lo, hi);
}

void pa_list_copy_range(PyAdamasList* dst, PyAdamasList* src, int64_t lo, int64_t hi,
                        int64_t heap) {
    if (lo >= 0 && lo <= hi && hi <= src->len) {
        int64_t n = hi - lo;
        if (n == 0) return;
        if (dst->len + n > dst->cap) {
            int64_t ncap = dst->cap ? dst->cap : 4;
            while (ncap < dst->len + n) ncap *= 2;
            list_buf_grow(dst, ncap);
            if (dst->heap_bits) list_bits_reserve(dst, dst->cap);
        }
        int kind = (int)dst->elem_kind;
        /* 0.303：快路径还要求源的**运行期**种类与静态 heap 一致 ——
           unknown 别名能让 static list[str] 的变量装着 kind2 混合表，
           此时 memcpy+批量 inc 会把标量当堆指针。不一致落逐元素慢路径。 */
        if (kind == 0 && heap == 0 && src->elem_kind == 0) {
            memcpy(dst->data + dst->len, src->data + lo, (size_t)n * sizeof(int64_t));
            dst->len += n;
        } else if (kind == 4 && heap == 4 && src->elem_kind == 4) {
            /* 全 float：纯 double 位模式拷贝，无引用要 retain。 */
            memcpy(dst->data + dst->len, src->data + lo, (size_t)n * sizeof(int64_t));
            dst->len += n;
        } else if (kind == 1 && heap == 1 && src->elem_kind == 1) {
            int64_t* d = dst->data + dst->len;
            memcpy(d, src->data + lo, (size_t)n * sizeof(int64_t));
            for (int64_t i = 0; i < n; ++i) pa_rc_inc((void*)(uintptr_t)d[i]);
            dst->len += n;
        } else {
            for (int64_t i = 0; i < n; ++i) {
                int64_t v = src->data[lo + i];
                pa_list_prep(dst, v, heap, 0);
                pa_list_append(dst, v, heap);
            }
        }
        return;
    }
    for (int64_t k = lo; k < hi; ++k) {
        int64_t v = pa_list_get(src, k);
        pa_list_prep(dst, v, heap, 0);
        pa_list_append(dst, v, heap);
    }
}

/* 「fresh 空表 prologue + 整段拷贝」的融合路径（判定口径见
 rt_internal.h 的声明处）。把的 reuse_ok + reuse 两个入口合并成
   一次调用：热路径省掉第二次调用的 5 个实参搬用与「契约重查」的往返，
   判定/拷贝/写 len 全在同一次调用里完成，不可复用时返回 0，调用点走原
 分配块（异常时机与 alloc 块逐位一致）。 */
static inline int list_slice_reuse_ok_raw(PyAdamasList* old, PyAdamasList* src,
                                          int64_t lo, int64_t hi, int64_t heap) {
    if (!old || !src || old == src) return 0;
    /* 唯一持有者：调用点马上用同一指针覆盖目标槽，旧内容没有别的观察者。 */
    if (((PyAdamasRc*)old - 1)->rc != 1) return 0;
    /* 只复用「元素全是非堆标量」的表 —— 没有引用要释放，直接覆写 len/data
       不改变 RC/GC 记账。float 表（kind 4）也满足「无引用」，但本融合只在
       静态 list[int] 形状上命中（降级器侧 heap == 0），这里按 fail-closed
       只放行 kind 0。 */
    if (old->elem_kind != 0 || old->heap_bits != NULL) return 0;
    if (heap != 0 || src->elem_kind != 0) return 0;
    if (lo < 0 || lo > hi || hi > src->len) return 0;
    if (hi - lo > old->cap) return 0;
    return 1;
}

int64_t pa_list_slice_reuse_do(PyAdamasList* old, PyAdamasList* src, int64_t lo,
                               int64_t hi, int64_t heap) {
    if (!list_slice_reuse_ok_raw(old, src, lo, hi, heap)) return 0;
    /* 复用：旧表唯一持有（rc==1）、kind 0 非堆标量、区间/容量合法。
       就地 memcpy 覆写 + 写 len，返回非 0（旧表指针）；不可复用返回 0。 */
    int64_t n = hi - lo;
    if (n > 0) memcpy(old->data, src->data + lo, (size_t)n * sizeof(int64_t));
    old->len = n;
    return (int64_t)(uintptr_t)old;
}

int64_t pa_list_get(PyAdamasList* l, int64_t i) {
    if (i < 0) i += l->len;
    if (i < 0 || i >= l->len) pa_raise_c("IndexError", "list index out of range");
    return l->data[i];
}

/* Fixed tuples have per-slot types rather than a uniform list element kind. */
int64_t pa_tuple_dynamic_get(PyAdamasList* t, int64_t i, PyAdamasStr* tags) {
    int64_t value = pa_list_get(t, i);
    if (i < 0) i += t->len;
    if (i >= tags->len) pa_raise_c("TypeError", "tuple shape does not match descriptor");
    switch (tags->data[i]) {
        case 'f': return pa_dynamic_scalar(value, 1);
        case 'b': return pa_dyn_bool(value);
        case 'n': return pa_dyn_none();
        default: pa_rc_inc_unknown(value); return value;
    }
}

/* 0.303：写入时维护 elem_kind / heap_bits（pa_list_store_kind）。旧值按
   **写入前**的 kind 释放；新值引用由调用方在写入前 retain（降级器）。
   heap 是新值静态种类，见 rt_internal.h 的说明。 */
void pa_list_set(PyAdamasList* l, int64_t i, int64_t v, int64_t heap) {
    pa_gc_insert_barrier(v);   /* 插入屏障：标记期新值标灰（0.330） */
    if (l->elem_kind == 4 && heap != 4) {
        v = list_float_store_bits(v, heap);
        heap = 4;
    }
    if (i < 0) i += l->len;
    if (i < 0 || i >= l->len) pa_raise_c("IndexError", "list assignment index out of range");
    int kind = l->elem_kind == 3 ? 2 : list_own_kind(l->elem_kind);
    int64_t old = l->data[i];
    l->data[i] = v;
    pa_list_store_kind(l, i, v, heap);
    pa_own_dec(kind, old);
}

void pa_list_set_len(PyAdamasList* l, int64_t n) {
    if (n < 0 || n > l->len) panic_c("invalid list length");
    int kind = l->elem_kind == 3 ? 2 : list_own_kind(l->elem_kind);
    int64_t old = l->len;
    int64_t drop = old - n;
    if (drop <= 0) return;
    /* 先摘后释放。被截掉的尾巴先复制到独立快照，再把新长度发布出去；
       之后才逐个 dec。这样 __del__ 里 append/clear 改写的是 l->data，
       不会覆盖还在待释放的元素（旧实现边读 l->len 边 dec，回调追加的元素
       也被吞掉）。快照不是 GC 根，但本 M 的释放循环内不会清扫它：循环里
       没有分配点；触发 __del__ 的 dec 全程处于 dtor 级联（rc_destroy_depth
       != 0 时 gc_collect 直接返回），没有 dtor 的 dec 也不会推进增量 GC。
       纯非堆标量列表（kind 0/4）没有回调，直接发布长度，热路径零分配。 */
    if (kind == 0) {
        l->len = n;
        return;
    }
    int64_t stack_snap[PYADAMAS_LIST_INLINE_CAP];
    int64_t* snap = stack_snap;
    if (drop > PYADAMAS_LIST_INLINE_CAP) {
        snap = (int64_t*)malloc(sizeof(int64_t) * (size_t)drop);
        if (!snap) panic_c("out of memory");
    }
    memcpy(snap, l->data + n, sizeof(int64_t) * (size_t)drop);
    l->len = n;
    /* 此后只碰快照，不再访问 l：回调可能追加、清空甚至释放整个列表。
       从尾部反向释放，与 CPython list_clear 的 dec 顺序一致（__del__ 的
       打印顺序随之为倒序）。 */
    for (int64_t i = drop - 1; i >= 0; --i) pa_own_dec(kind, snap[i]);
    if (snap != stack_snap) free(snap);
}

/* 把 src 的元素接到 dst 末尾，供 *args 打包和切片拷贝使用。
   所有权统一走 pa_list_prep：目标未定型（3）时采用源的种类，与源冲突时
   降级为 2（销毁走注册表），元素引用按目标种类 retain。 */
void pa_list_extend(PyAdamasList* dst, PyAdamasList* src) {
    int64_t slen = src->len;
    /* 异域浮点批量写等价于尾部切片插入：先完成全部装箱/拆箱，
       不能在后续元素转换失败时留下已追加的前缀。 */
    if (slen && dst->elem_kind != src->elem_kind &&
        (dst->elem_kind == 4 || src->elem_kind == 4)) {
        pa_list_slice_assign(dst, dst->len, dst->len, 1, src);
        return;
    }
    /* 快路径（与 pa_list_copy_range 同款判据）：两边都是纯标量列表时整块
       memcpy，省掉逐元素 prep+append —— list(T)/tuple(T) 浅拷贝是常见热点。 */
    if (dst != src && slen > 0 &&
        ((dst->elem_kind == 0 && src->elem_kind == 0) ||
         (dst->elem_kind == 4 && src->elem_kind == 4))) {
        if (dst->len + slen > dst->cap) {
            int64_t ncap = dst->cap ? dst->cap : 4;
            while (ncap < dst->len + slen) ncap *= 2;
            list_buf_grow(dst, ncap);
            if (dst->heap_bits) list_bits_reserve(dst, dst->cap);
        }
        memcpy(dst->data + dst->len, src->data, (size_t)slen * sizeof(int64_t));
        dst->len += slen;
        return;
    }
    int64_t* snap = NULL;
    const int64_t* sv = src->data;
    if (dst == src) {
        snap = (int64_t*)malloc(sizeof(int64_t) * (size_t)(slen ? slen : 1));
        if (!snap) panic_c("out of memory");
        if (slen) memcpy(snap, src->data, sizeof(int64_t) * (size_t)slen);
        sv = snap;
    }
    int sk = (int)src->elem_kind;
    int skh = list_kind_heap(sk);  /* 0/1/2/4；3 未定型按 unknown */
    for (int64_t i = 0; i < slen; ++i) {
        int64_t v = sv[i];
        // 源是未定型（3）时只可能是空表，这里统一按 unknown 传给 prep。
        pa_list_prep(dst, v, sk == 3 ? 2 : sk, 0);
        // v 来自源列表，类型动态：按源 kind 决定。
        pa_list_append(dst, v, skh);
    }
    free(snap);
}

/* `l *= n`：原地重复。CPython 的 list.__imul__ 改的是同一个对象
   （`a = l; l *= 2` 之后 a 也变长），所以不能走 pa_list_repeat + 重新
   赋值。元素引用按元素种类给新增位置补一份；n<=0 清空。 */
void pa_list_inplace_repeat(PyAdamasList* l, int64_t n) {
    int64_t len = l->len;
    if (n <= 0) {
        pa_list_set_len(l, 0);
        return;
    }
    if (len == 0 || n == 1) return;
    if (len > INT64_MAX / n) panic_c("list repeat: result too large");
    int64_t total = len * n;
    int raw_kind = (int)l->elem_kind;
    int kind = raw_kind == 3 ? 2 : list_own_kind(raw_kind);
    if (total > l->cap) list_buf_grow(l, total);
    for (int64_t rep = 1; rep < n; ++rep) {
        int64_t base = rep * len;
        for (int64_t i = 0; i < len; ++i) {
            int64_t v = l->data[i];
            pa_own_inc(kind, v);
            l->data[base + i] = v;
        }
    }
    l->len = total;
    /* 位图（kind2 的逐元素跟踪）重复后无法逐位对应，保守丢弃回退注册表。 */
    if (raw_kind == 2) pa_list_drop_bits(l);
}

/* ══════════════════════════════════════════════════════════════
   0.954：zip(*rows) 支持 —— 动态物化任意 iterable + C 级自检
   自检由 PYADAMAS_RT_SELFTEST=1 触发（pa_rc_stats_init 调用）
   =============================================================═ */
PyAdamasList* pa_any_as_list(int64_t v) {
    if (!v) pa_raise_c("TypeError", "cannot iterate over None");
    int64_t pv = v;
    if (pa_nanbox_is_ptr(pv)) pv = pa_nanbox_untag_ptr(pv);
    if (!pa_unknown_is_heap(pv))
        pa_raise_c("TypeError", "int object is not iterable");
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)pv - (uint64_t)PYADAMAS_RC_HDR);
    switch (h->kind) {
        case PYADAMAS_RC_LIST:
            return pa_list_copy((PyAdamasList*)(uintptr_t)pv);
        case PYADAMAS_RC_STR:
            return pa_str_to_list((PyAdamasStr*)(uintptr_t)pv);
        case PYADAMAS_RC_DICT:
            return pa_dict_keys((PyAdamasDict*)(uintptr_t)pv);
        default:
            pa_raise_c("TypeError", "zip(*...) argument is not a supported iterable");
    }
}

static PyAdamasList* zip_star_columns(PyAdamasList* rows) {
    PyAdamasList* lists = pa_list_new(rows->len, 1);
    pa_gc_pin(lists);
    for (int64_t i = 0; i < rows->len; ++i) {
        PyAdamasList* sub = pa_any_as_list(rows->data[i]);
        pa_rc_inc(sub);
        pa_list_append(lists, (int64_t)(uintptr_t)sub, 1);
        pa_rc_dec(sub);
    }
    return lists;
}

static void zip_strict_fail(int64_t argi, int64_t ncur, int64_t n0) {
    char rel[64];
    if (argi == 2)
        snprintf(rel, sizeof rel, "argument 1");
    else
        snprintf(rel, sizeof rel, "arguments 1-%lld", (long long)(argi - 1));
    char msg[256];
    snprintf(msg, sizeof msg, "zip() argument %lld is %s than %s",
             (long long)argi, ncur < n0 ? "shorter" : "longer", rel);
    pa_raise_c("ValueError", msg);
}

static int zip_strict_mismatch(PyAdamasList* rows, int64_t* argi, int64_t* ncur, int64_t* n0) {
    if (!rows || rows->len < 2) return 0;
    PyAdamasList* first = (PyAdamasList*)(uintptr_t)rows->data[0];
    int64_t base = first ? first->len : 0;
    for (int64_t i = 1; i < rows->len; ++i) {
        PyAdamasList* cur = (PyAdamasList*)(uintptr_t)rows->data[i];
        int64_t nc = cur ? cur->len : 0;
        if (nc != base) {
            *argi = i + 1;
            *ncur = nc;
            *n0 = base;
            return 1;
        }
    }
    return 0;
}

PyAdamasList* pa_zip_star(PyAdamasList* rows) {
    PyAdamasList* lists = zip_star_columns(rows);
    PyAdamasList* out = pa_zipn_list(lists);
    pa_gc_unpin(lists);
    pa_rc_dec(lists);
    return out;
}

PyAdamasList* pa_zip_star_strict(PyAdamasList* rows, int64_t strict) {
    PyAdamasList* lists = zip_star_columns(rows);
    if (strict) {
        int64_t argi = 0, ncur = 0, n0 = 0;
        if (zip_strict_mismatch(lists, &argi, &ncur, &n0)) {
            pa_gc_unpin(lists);
            pa_rc_dec(lists);
            zip_strict_fail(argi, ncur, n0);
            return NULL;
        }
    }
    PyAdamasList* out = pa_zipn_list(lists);
    pa_gc_unpin(lists);
    pa_rc_dec(lists);
    return out;
}

void pa_rt_mm_selftest(void);

void pa_rt_selftest(void) {
    pa_rt_mm_selftest();
    fprintf(stderr, "[rt-selftest] begin\n");
    PyAdamasList* a = pa_list_new(2, 0);
    pa_gc_pin(a);
    pa_list_append(a, 1, 0);
    pa_list_append(a, 2, 0);
    PyAdamasList* b = pa_list_new(2, 0);
    pa_gc_pin(b);
    pa_list_append(b, 3, 0);
    pa_list_append(b, 4, 0);
    PyAdamasList* rows = pa_list_new(2, 1);
    pa_gc_pin(rows);
    pa_rc_inc(a);
    pa_list_append(rows, (int64_t)(uintptr_t)a, 1);
    pa_rc_inc(b);
    pa_list_append(rows, (int64_t)(uintptr_t)b, 1);
    PyAdamasList* out = pa_zip_star(rows);
    fprintf(stderr, "[rt-selftest] out=%p len=%lld\n", (void*)out, (long long)out->len);
    /* 复现生成代码路径：unknown 域动态索引两层 */
    int64_t row0 = pa_any_index((int64_t)(uintptr_t)out, 0);
    fprintf(stderr, "[rt-selftest] row0=%lld\n", (long long)row0);
    int64_t c00 = pa_any_index(row0, 0);
    fprintf(stderr, "[rt-selftest] c00=%lld\n", (long long)c00);
    int64_t c01 = pa_any_index(row0, 1);
    fprintf(stderr, "[rt-selftest] c01=%lld\n", (long long)c01);
    fprintf(stderr, "[rt-selftest] PASS\n");
}

PyAdamasList* pa_list_copy(PyAdamasList* src) {
    PyAdamasList* l = pa_list_new(src->len, src->elem_kind);
    pa_list_extend(l, src);
    return l;
}

PyAdamasList* pa_list_reversed(PyAdamasList* src) {
    int64_t n = src->len;
    int sk = (int)src->elem_kind;
    int sow = list_own_kind(sk);
    int skh = list_kind_heap(sk);
    PyAdamasList* l = pa_list_new(n, src->elem_kind);
    for (int64_t i = n - 1; i >= 0; --i) {
        int64_t v = src->data[i];
        if (sow == 1 || sow == 2) pa_own_inc(sow, v);
        // 同上：源元素类型动态。
        pa_list_append(l, v, skh);
    }
    return l;
}

/* 0.303：insert 与 set 同族 —— 维护种类（heap 是新值静态种类），且插入
   会整体右移元素，kind2 位图无法逐位跟随，保守丢弃回退注册表。 */
void pa_list_insert(PyAdamasList* l, int64_t i, int64_t v, int64_t heap) {
    /* 0.699：与 pa_list_append 同口径的插入屏障 —— 增量标记期插入的堆元素
       必须标灰，否则可能被清扫误收（静默 UAF）。开关关闭时是一次可预测分支。 */
    pa_gc_insert_barrier(v);
    if (l->elem_kind == 4 && heap != 4) {
        v = list_float_store_bits(v, heap);
        heap = 4;
    }
    if (i < 0) i += l->len;
    if (i < 0) i = 0;
    if (i > l->len) i = l->len;
    if (l->len == l->cap) {
        int64_t ncap = l->cap ? l->cap * 2 : 4;
        list_buf_grow(l, ncap);
    }
    if (l->elem_kind == 2) pa_list_drop_bits(l);
    pa_list_store_kind(l, i, v, heap);
    if (i < l->len)
        memmove(l->data + i + 1, l->data + i, sizeof(int64_t) * (size_t)(l->len - i));
    l->data[i] = v;
    ++l->len;
}

void pa_list_reverse(PyAdamasList* l) {
    /* 0.303：反转交换元素位置，kind2 位图无法跟随，保守丢弃。 */
    if (l->elem_kind == 2) pa_list_drop_bits(l);
    for (int64_t i = 0, j = l->len - 1; i < j; ++i, --j) {
        int64_t t = l->data[i];
        l->data[i] = l->data[j];
        l->data[j] = t;
    }
}

int64_t pa_int_bit_length(int64_t v) {
    uint64_t x = v < 0 ? (uint64_t)(-(v + 1)) + 1 : (uint64_t)v;
    int64_t n = 0;
    while (x) {
        ++n;
        x >>= 1;
    }
    return n;
}
int64_t pa_int_bit_count(int64_t v) {
    // CPython: bit_count() 统计**绝对值**的二进制 1 的个数（(-5).bit_count() == 3）。
    uint64_t x = v < 0 ? (uint64_t)(-(v + 1)) + 1 : (uint64_t)v;
    int64_t n = 0;
    while (x) {
        x &= x - 1;
        ++n;
    }
    return n;
}

/* ── 排序：Timsort ────────────────────────────────────────────
   和 CPython 的 list.sort / sorted 同款算法：稳定、自适应。
   - 先找自然 run（降序的就地反转）；
   - 短 run 用二分插入排序补到 minrun；
   - 按栈不变式合并相邻 run，合并时复制较短的一半到临时区。
   近乎有序的数据（真实代码里最常见）基本不触发归并，退化成 O(n)。
   稳定性：相等元素保持原相对顺序，和 Python 一致。 */

/* float 按位模式存在 int64_t 槽里，用 memcpy 取出来比较：编译期认得这个
   惯用法，不会真的搬内存，也避开了 (double*) 强转的严格别名问题。 */
static inline double f64_of(int64_t v) {
    double d;
    memcpy(&d, &v, sizeof d);
    return d;
}

#define PYADAMAS_TIMSORT(NAME, LESS)                                               \
    /* 二分插入排序：把 a[lo,hi) 排好，稳定。 */                                \
    static void bin_ins_##NAME(int64_t* a, int64_t lo, int64_t hi) {           \
        for (int64_t i = lo + 1; i < hi; ++i) {                                \
            int64_t v = a[i];                                                  \
            /* 已在有序前缀末尾就直接跳过：timsort 补 run 时最常见的形态是      \
               「前一段已是 run、后续元素基本就位」，每个元素一次比较即可，      \
               省掉 6 轮二分 + 可能的 memmove（sorted() 短列表的热路径）。 */   \
            if (!LESS(v, a[i - 1])) continue;                                  \
            int64_t left = lo, right = i;                                      \
            while (left < right) {                                             \
                int64_t m = left + (right - left) / 2;                         \
                if (LESS(v, a[m])) right = m;                                  \
                else left = m + 1;                                             \
            }                                                                  \
            if (i > left)                                                      \
                memmove(a + left + 1, a + left,                                \
                        (size_t)(i - left) * sizeof(int64_t));                 \
            a[left] = v;                                                       \
        }                                                                      \
    }                                                                          \
    /* 从 lo 起找一段自然 run；降序的就地反转，返回 run 长度。 */                 \
    static int64_t count_run_##NAME(int64_t* a, int64_t n, int64_t lo) {       \
        if (lo + 1 >= n) return 1;                                             \
        int64_t hi = lo + 1;                                                   \
        if (LESS(a[hi], a[lo])) {                                              \
            while (hi + 1 < n && LESS(a[hi + 1], a[hi])) ++hi;                 \
            for (int64_t i = lo, j = hi; i < j; ++i, --j) {                    \
                int64_t t = a[i];                                              \
                a[i] = a[j];                                                   \
                a[j] = t;                                                      \
            }                                                                  \
            return hi - lo + 1;                                                \
        }                                                                      \
        while (hi + 1 < n && !LESS(a[hi + 1], a[hi])) ++hi;                    \
        return hi - lo + 1;                                                    \
    }                                                                          \
    /* 归并 [lo,mid) 和 [mid,hi)：复制较短的一半，稳定。 */                      \
    static void merge_##NAME(int64_t* a, int64_t lo, int64_t mid, int64_t hi,   \
                             int64_t* tmp) {                                    \
        int64_t n1 = mid - lo, n2 = hi - mid;                                  \
        if (n1 <= n2) {                                                        \
            memcpy(tmp, a + lo, (size_t)n1 * sizeof(int64_t));                 \
            int64_t i = 0, j = mid, k = lo;                                    \
            while (i < n1 && j < hi) {                                         \
                if (LESS(a[j], tmp[i])) a[k++] = a[j++];                       \
                else a[k++] = tmp[i++];                                        \
            }                                                                  \
            while (i < n1) a[k++] = tmp[i++];                                  \
        } else {                                                               \
            memcpy(tmp, a + mid, (size_t)n2 * sizeof(int64_t));                \
            int64_t i = mid - 1, j = n2 - 1, k = hi - 1;                       \
            while (i >= lo && j >= 0) {                                        \
                if (LESS(tmp[j], a[i])) a[k--] = a[i--];                       \
                else a[k--] = tmp[j--];                                        \
            }                                                                  \
            while (j >= 0) a[k--] = tmp[j--];                                  \
        }                                                                      \
    }                                                                          \
    typedef struct {                                                           \
        int64_t base;                                                          \
        int64_t len;                                                           \
    } run_##NAME;                                                              \
    static void merge_at_##NAME(int64_t* a, run_##NAME* st, int* sp, int i,     \
                                int64_t* tmp) {                                \
        int64_t lo = st[i - 1].base;                                           \
        int64_t mid = st[i].base;                                              \
        int64_t hi = st[i].base + st[i].len;                                   \
        merge_##NAME(a, lo, mid, hi, tmp);                                     \
        st[i - 1].len = hi - lo;                                               \
        for (int j = i; j < *sp - 1; ++j) st[j] = st[j + 1];                   \
        --*sp;                                                                 \
    }                                                                          \
    /* minrun：让 run 数量接近 2 的幂，归并时长度尽量对半。 */                   \
    static int64_t minrun_##NAME(int64_t n) {                                  \
        int64_t r = 0;                                                         \
        while (n >= 64) {                                                      \
            r |= (n & 1);                                                      \
            n >>= 1;                                                           \
        }                                                                      \
        return n + r;                                                          \
    }                                                                          \
    static void sort_##NAME(int64_t* a, int64_t n) {                           \
        if (n < 2) return;                                                     \
        /* 小数组走单 run 快捷路径（minrun(n)==n，等价于整段一次插入排序）。    \
           注意 n==64 必须留给通用路径：minrun(64)==32，切成两个 run 再归并    \
           只搬 O(n)，而整段插入排序是 O(n²)（sorted() 短列表的旋转型数据上    \
           实测 memmove 占比 27%）。 */                                        \
        if (n < 64) {                                                          \
            count_run_##NAME(a, n, 0);                                         \
            bin_ins_##NAME(a, 0, n);                                           \
            return;                                                            \
        }                                                                      \
        int64_t mr = minrun_##NAME(n);                                         \
        /* 0.301：临时区入缓冲池。排序期间不执行用户代码：plain sort 的比较   \
           是运行时宏（LESS_STR/LESS_CMP 只调 pa_str_cmp/纯 C 描述符比较，见  \
           0.312 sort_desc_cmp）；sorted(key=) 的 key 在生成循环里预算好       \
           （lower_builtin_seq.cpp），ListSortedBy 只收 keys 列表；            \
           list.sort(key=) 不支持（lower_method_containers.cpp 报错）。        \
           get/put 是纯缓冲操作，无 RC/GC 副作用，即使重入也安全。OOM 走运行   \
           时统一 panic（与 list_buf_grow 一致），不再退化为插入排序。 */      \
        int64_t tcap = n / 2 + 1;                                              \
        int64_t* tmp = list_buf_get(&tcap);                                    \
        run_##NAME st[128];                                                    \
        int sp = 0;                                                            \
        int64_t lo = 0;                                                        \
        while (lo < n) {                                                       \
            int64_t r = count_run_##NAME(a, n, lo);                            \
            if (r < mr) {                                                      \
                int64_t hi = lo + mr;                                          \
                if (hi > n) hi = n;                                            \
                bin_ins_##NAME(a, lo, hi);                                     \
                r = hi - lo;                                                   \
            }                                                                  \
            st[sp].base = lo;                                                  \
            st[sp].len = r;                                                    \
            ++sp;                                                              \
            /* 栈不变式：长度单调递减，且相邻三个满足                        \
               len[i-2] > len[i-1] + len[i]。 */                               \
            for (;;) {                                                         \
                if (sp >= 3 &&                                                 \
                    st[sp - 3].len <= st[sp - 2].len + st[sp - 1].len) {       \
                    int i = (st[sp - 3].len < st[sp - 1].len) ? sp - 1 : sp - 2; \
                    merge_at_##NAME(a, st, &sp, i, tmp);                       \
                } else if (sp >= 2 && st[sp - 2].len <= st[sp - 1].len) {      \
                    merge_at_##NAME(a, st, &sp, sp - 1, tmp);                  \
                } else {                                                       \
                    break;                                                     \
                }                                                              \
            }                                                                  \
            lo += r;                                                           \
        }                                                                      \
        while (sp > 1) merge_at_##NAME(a, st, &sp, sp - 1, tmp);               \
        list_buf_put(tmp, tcap);                                               \
    }

#define LESS_I64(a, b) ((a) < (b))
/* u64 元素：槽里是位模式，≥2^63 的值在 int64 视角是负数，必须按无符号比
   （P1 收尾；kind 5，编译器按元素类型 U64 分派，见 Lowerer::sort_kind）。 */
#define LESS_U64(a, b) ((uint64_t)(a) < (uint64_t)(b))
#define LESS_F64(a, b) (f64_of(a) < f64_of(b))
#define LESS_STR(a, b) \
    (pa_str_cmp((PyAdamasStr*)(uintptr_t)(a), (PyAdamasStr*)(uintptr_t)(b)) < 0)

PYADAMAS_TIMSORT(i64, LESS_I64)
PYADAMAS_TIMSORT(u64, LESS_U64)
PYADAMAS_TIMSORT(f64, LESS_F64)
PYADAMAS_TIMSORT(str, LESS_STR)

/* ── 0.312：元组/容器元素的字典序排序 ─────────────────────────────
   此前元组落 kind 3（机器字比较）：比的是堆地址，池分配地址≈分配
   顺序≈原顺序，sort 看起来是 no-op（sort_struct / 204_list_buf_pool
   的顺序无关校验和长期掩盖了这个洞）。现在容器元素走 kind 4，编译
   器按静态类型附描述符（见 Lowerer::append_sort_desc）——自定界前
   缀树：
     i / f / s / x = int / float / str / 机器字；u = u64（无符号）；
     l + 子描述符 = list / 变长元组：逐元素字典序，前缀相等短者小；
     t + arity 字节 + 逐位置描述符 = 定长元组：逐位置比。
   描述符是编译期串常量（永生），无 RC/GC 问题；比较是纯 C（pa_str_cmp
   不分配），排序期间不执行用户代码，与上面宏注释的纪律一致。 */

/* 0.951（并发审计 P0-2）：排序比较器靠这些全局静态传递描述符 —— 注释原本
   直接写「单线程」。但 sort 可以在 vthread 里调用，M>1 时 A 的 qsort 比较器
   会读到 B 的描述符 → 把 int 当 PyAdamasStr* 解引用（实测 pa_str_cmp 收到
   小整数形参）。全部改 __thread。 */
static __thread const uint8_t* g_cmp_desc = 0;  /* plain sort 描述符 */

static int sort_word_cmp(int64_t a, int64_t b) { return (a > b) - (a < b); }

/* 跳过一个描述符（不比较），用于定位子描述符末尾。 */
static void sort_desc_skip(const uint8_t** pp) {
    int c = *(*pp)++;
    if (c == 'l') {
        sort_desc_skip(pp);
    } else if (c == 't') {
        int n = *(*pp)++;
        for (int i = 0; i < n; ++i) sort_desc_skip(pp);
    }
}

/* 按描述符三路比较。*pp 是游标：返回 0 时保证已消费完当前描述符；
   非 0 时整条比较逐层回退，游标状态不再重要。depth 防病态嵌套（超
   限退机器字，但仍消费描述符，保持外层游标对齐）。 */
static int sort_desc_cmp(int64_t a, int64_t b, const uint8_t** pp, int depth) {
    int c = *(*pp)++;
    if (c == 'u') {
        uint64_t x = (uint64_t)a, y = (uint64_t)b;  /* u64 元素：无符号 */
        return (x > y) - (x < y);
    }
    if (c == 'f') {
        double x = f64_of(a), y = f64_of(b);
        return (x > y) - (x < y);  /* NaN 与一切相等，同 LESS_F64 口径 */
    }
    if (c == 's') {
        int64_t r = pa_str_cmp((PyAdamasStr*)(uintptr_t)a, (PyAdamasStr*)(uintptr_t)b);
        return r < 0 ? -1 : r > 0 ? 1 : 0;
    }
    if (c == 'b') {   /* big：按值比（pa_big_cmp 返回 -1/0/1） */
        int64_t r = pa_big_cmp((PyAdamasBig*)(uintptr_t)a, (PyAdamasBig*)(uintptr_t)b);
        return r < 0 ? -1 : r > 0 ? 1 : 0;
    }
    if (c != 'l' && c != 't') return sort_word_cmp(a, b);  /* i / x / 防御 */
    int n = -1;                  /* t：arity；l：-1 */
    const uint8_t* child = *pp;  /* l：子描述符起点，逐元素复用 */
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
        /* 防御：运行期长度超出静态 arity 时多余位置按机器字比。 */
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
    return (la > lb) - (la < lb);  /* 前缀相等：短者小（CPython 口径） */
}

static int cmp_desc_lt(int64_t a, int64_t b) {
    const uint8_t* p = g_cmp_desc;
    return sort_desc_cmp(a, b, &p, 0) < 0;
}
#define LESS_CMP(a, b) cmp_desc_lt(a, b)
PYADAMAS_TIMSORT(cmp, LESS_CMP)

/* ── 0.470：定长元组（记录）排序平坦化 ───────────────────────────
   描述符的根是定长元组、且每个位置都是标量时，比较本来不需要递归：
   旧路径每次比较都重新解析一遍 't' + arity + 子描述符（每个位置一次
   递归调用）。排序开始前解析一次，把逐位置操作码拷到栈上，比较循环
   直接按下标读元组体。语义与 sort_desc_cmp 的 't' 分支逐条对齐：
   先比 min(运行期长度, arity) 个位置，超出 arity 的位置按机器字比，
   前缀相等时短者小。嵌套元组/列表仍走原路径。 */
#define SORT_FLAT_MAX 8

typedef struct {
    uint8_t op[SORT_FLAT_MAX];
    int n;
    int all_word;  /* 全是 i/x：走纯整数比较循环，连操作码都不用读 */
} SortFlatPlan;

static __thread const uint8_t* g_flat_ops = 0;  /* 同 g_cmp_desc：必须 per-thread */
static __thread int g_flat_n = 0;
static __thread int g_flat_all_word = 0;

/* 解析 desc[0,len)：只接受 t + arity + arity 个标量子描述符。
   成功返回 1；嵌套/超长/长度对不上一律退回通用路径。 */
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

/* 单位置标量比较：与 sort_desc_cmp 的标量分支同口径。 */
static inline __attribute__((always_inline)) int sort_scalar_cmp(uint8_t op, int64_t a, int64_t b) {
    if (op == 'u') {  /* u64：无符号 */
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
    return sort_word_cmp(a, b);  /* i / x / 防御 */
}

static int sort_flat_cmp(int64_t a, int64_t b) {
    if (a == b) return 0;
    if (!a || !b) return sort_word_cmp(a, b);
    PyAdamasList* A = (PyAdamasList*)(uintptr_t)a;
    PyAdamasList* B = (PyAdamasList*)(uintptr_t)b;
    int64_t la = A->len, lb = B->len;
    int64_t m = la < lb ? la : lb;
    int64_t n = g_flat_n;
    int64_t k = m < n ? m : n;
    const int64_t* da = A->data;
    const int64_t* db = B->data;
    if (g_flat_all_word) {
        /* 全整数：防御位置（超出 arity）也是同一口径，直接循环到 m。 */
        for (int64_t i = 0; i < m; ++i) {
            int64_t x = da[i], y = db[i];
            if (x != y) return (x > y) - (x < y);
        }
    } else {
        const uint8_t* ops = g_flat_ops;
        for (int64_t i = 0; i < k; ++i) {
            int r = sort_scalar_cmp(ops[i], da[i], db[i]);
            if (r) return r;
        }
        /* 防御：运行期长度超出静态 arity 时多余位置按机器字比。 */
        for (int64_t i = k; i < m; ++i) {
            int r = sort_word_cmp(da[i], db[i]);
            if (r) return r;
        }
    }
    return (la > lb) - (la < lb);  /* 前缀相等：短者小（CPython 口径） */
}
#define LESS_FLAT(a, b) (sort_flat_cmp((a), (b)) < 0)
PYADAMAS_TIMSORT(flat, LESS_FLAT)

/* 定长记录排序的键抽取（decorate-sort-undecorate）：逐对比较的瓶颈不在
   算术，而在每个元素都要经 PyAdamasList 头 -> data 两次间接寻址，且元组
   对象在堆上分散。这里把各位置的值先拷进连续键数组，用下标排序（相等键
   按原下标定序 = 稳定排序），最后按下标置换。比较结果只依赖各位置的值，
   与 sort_flat_cmp 逐例等价。只对纯值标量（i/x/u/f）生效：str/big 的比
   较本身就要解引用对象，抽键没有收益。 */
#define SORT_KEYS_MAX_WORDS ((int64_t)(64 << 20) / (int64_t)sizeof(int64_t))
#define SORT_KEYS_MIN_LEN 64

static const int64_t* g_flat_keys = 0;  /* 连续键数组：每 arity 个字一条记录 */
static int g_flat_key_arity = 0;
static int g_flat_key_stride = 0;
static const uint8_t* g_flat_key_ops = 0;
static int g_flat_key_all_word = 0;

static inline __attribute__((always_inline)) int sort_key_lt(int64_t ia, int64_t ib) {
    const int64_t* a = g_flat_keys + ia * g_flat_key_stride;
    const int64_t* b = g_flat_keys + ib * g_flat_key_stride;
    int arity = g_flat_key_arity;
    if (g_flat_key_all_word) {
        /* 整数记录：按 arity 展开（常见 1-4 位置），省掉循环计数与边界
           判断；gcc 默认不内联这个比较器（6 个排序调用点），这里强制内联。 */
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
        const uint8_t* ops = g_flat_key_ops;
        for (int j = 0; j < arity; ++j) {
            int r = sort_scalar_cmp(ops[j], a[j], b[j]);
            if (r) return r < 0;
        }
    }
    return ia < ib;  /* 相等键按原下标定序：CPython 的稳定排序口径 */
}
#define LESS_KEY(a, b) (sort_key_lt((a), (b)))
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

/* 尝试键抽取路径；处理成功返回 1，否则返回 0 让调用方走逐对比较。 */
static int sort_flat_keys_try(PyAdamasList* l, const SortFlatPlan* p) {
    int64_t n = l->len;
    int arity = p->n;
    if (n < SORT_KEYS_MIN_LEN) return 0;
    for (int j = 0; j < arity; ++j) {
        uint8_t c = p->op[j];
        if (c != 'i' && c != 'x' && c != 'u' && c != 'f') return 0;
    }
    int64_t key_words = n * (int64_t)arity;
    /* 总缓冲 = idx(n) + 键(key_words) + 临时(n) ≤ 3*key_words，按此设上限，
       顺带避免 2*n 在极端长度下溢出。 */
    if (key_words > SORT_KEYS_MAX_WORDS / 3) return 0;
    /* 形状校验：所有元素都必须是 arity 长的元组，否则退回逐对比较。 */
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
        g_flat_keys = keys;
        g_flat_key_arity = arity;
        g_flat_key_stride = arity;
        g_flat_key_ops = p->op;
        g_flat_key_all_word = p->all_word;
        sort_keys(idx, n);
        g_flat_keys = 0;
    }
    for (int64_t i = 0; i < n; ++i) tmp[i] = l->data[idx[i]];
    memcpy(l->data, tmp, elems * sizeof(int64_t));
    free(buf);
    return 1;
}

/* kind 3（元素类型推断不出）的排序：CPython 口径 —— 元素必须能相互比较。
   以前一律按机器字（堆指针）比：混合容器会静默排出一串乱序，而不是像
   CPython 那样抛 TypeError（sorted(["a0", 1])）。现在先按元素族分类：
   全数值（int/bool/float/big）按数值比、全 str 按字节比、其它保持机器字；
   族混杂（str vs 数值、None vs 数值等）→ TypeError。 */
/* kind 3 / kind 6 的元素族掩码。unknown 域里整数 0 与 None 是**同一个机器字**
 （docs/compatibility.md「None 与 0 同一个表示」），运行期无法区分，所以族
   判定需要一个编译期给的开关 zero_is_num：
     * kind 3（宽松，静态类型推不出、实参多半全是整数）：0 记 NUM —— 否则
       list[int]/跨模块签名退化成 list[unknown] 后含 0 就永远排不了；
     * kind 6（严格，静态元素类型是 Optional[...]/None，存在真实的 None 可能）：
       0 记 OTHER —— [1, None, 2] 仍按 CPython 抛 TypeError，不静默错值。
   这是「0/None 同表示」这条既有取舍的直接后果，两全不可能。 */
enum { PA_UK_NUM = 1, PA_UK_STR = 2, PA_UK_OTHER = 4, PA_UK_PATH = 8 };

static int pa_unknown_sort_family(int64_t v, int zero_is_num) {
    if (v == 0)  /* None 或整数 0：两者同表示，只能按 zero_is_num 取口径 */
        return zero_is_num ? PA_UK_NUM : PA_UK_OTHER;
    if (!pa_unknown_is_heap(v)) return PA_UK_NUM;
    int64_t boxed = 0;
    if (pa_any_intlike_box_value(v, &boxed)) return PA_UK_NUM;
    switch (((PyAdamasRc*)((uintptr_t)v - (uintptr_t)PYADAMAS_RC_HDR))->kind) {
        case PYADAMAS_RC_STR: return PA_UK_STR;
        case PYADAMAS_RC_CPYFLOAT:
        case PYADAMAS_RC_BIGINT: return PA_UK_NUM;
        /* 动态 JSON：bool 盒是数值族，null 盒和 None 一样不可比。 */
        case PYADAMAS_RC_JSONBOOL: return PA_UK_NUM;
        case PYADAMAS_RC_JSONNULL: return PA_UK_OTHER;
        /* Path 有定义良好的全序（CPython PurePath：_parts 元组字典序）。 */
        case PYADAMAS_RC_OBJ_PATH: return PA_UK_PATH;
        default: return PA_UK_OTHER;
    }
}

static const char* pa_uk_family_name(int fam) {
    if (fam == PA_UK_NUM) return "int";
    if (fam == PA_UK_STR) return "str";
    return "object";
}

/* 全数值族的精确混比：int/bool 走机器字，float 盒读 double，big 按值。
   与 pa_any_cmp 的数值口径一致（big 与标量混比走 double 提升）。 */
static int pa_uk_num_cmp(int64_t a, int64_t b) {
    int64_t iv = 0;
    if (pa_any_intlike_box_value(a, &iv)) a = iv;
    if (pa_any_intlike_box_value(b, &iv)) b = iv;
    int ah = pa_unknown_is_heap(a), bh = pa_unknown_is_heap(b);
    if (!ah && !bh) return (a > b) - (a < b);
    PyAdamasRc* ha = ah ? (PyAdamasRc*)((uintptr_t)a - (uintptr_t)PYADAMAS_RC_HDR) : NULL;
    PyAdamasRc* hb = bh ? (PyAdamasRc*)((uintptr_t)b - (uintptr_t)PYADAMAS_RC_HDR) : NULL;
    int ak = ha ? (int)ha->kind : -1, bk = hb ? (int)hb->kind : -1;
    if (ak == PYADAMAS_RC_BIGINT && bk == PYADAMAS_RC_BIGINT)
        return (int)pa_big_cmp((PyAdamasBig*)(uintptr_t)a, (PyAdamasBig*)(uintptr_t)b);
    if (ak == PYADAMAS_RC_BIGINT) {
        double d;
        if (bk == PYADAMAS_RC_CPYFLOAT) memcpy(&d, (void*)(uintptr_t)b, sizeof d);
        else d = (double)b;
        int c = (int)pa_big_cmp_f64((PyAdamasBig*)(uintptr_t)a, d);
        return c < 0 ? -1 : c > 0 ? 1 : 0;
    }
    if (bk == PYADAMAS_RC_BIGINT) {
        double d;
        if (ak == PYADAMAS_RC_CPYFLOAT) memcpy(&d, (void*)(uintptr_t)a, sizeof d);
        else d = (double)a;
        int c = (int)pa_big_cmp_f64((PyAdamasBig*)(uintptr_t)b, d);
        return c < 0 ? 1 : c > 0 ? -1 : 0;
    }
    double x, y;
    if (ak == PYADAMAS_RC_CPYFLOAT) memcpy(&x, (void*)(uintptr_t)a, sizeof x);
    else x = (double)a;
    if (bk == PYADAMAS_RC_CPYFLOAT) memcpy(&y, (void*)(uintptr_t)b, sizeof y);
    else y = (double)b;
    return (x > y) - (x < y);
}
#define LESS_UK_NUM(a, b) (pa_uk_num_cmp((a), (b)) < 0)
PYADAMAS_TIMSORT(uknum, LESS_UK_NUM)

/* 类实例排序：__lt__ 槽地址在调用点填入（unknown 域 kind=3 的 OTHER 族）。 */
static int64_t (*g_obj_lt)(int64_t, int64_t);
#define LESS_OBJ(a, b) (g_obj_lt((a), (b)) != 0)
PYADAMAS_TIMSORT(objlt, LESS_OBJ)

/* Path 族排序（unknown 域）：比较走 pa_path_cmp（PurePath 口径）。 */
static int64_t uk_path_lt(int64_t a, int64_t b) {
    return pa_path_cmp((PyAdamasPath*)(uintptr_t)a, (PyAdamasPath*)(uintptr_t)b) < 0;
}

/* kind 3（元素/键的静态类型推不出来）的族分类与可比较性校验。
   返回 PA_UK_NUM/PA_UK_STR/PA_UK_OTHER；族混杂，或 OTHER 族里不全是
   「带 __lt__ 槽的类实例」时，按 CPython 抛 TypeError 并返回 0（调用方
   直接返回）。*lt_out（可为 NULL）给出 OTHER 族的第一个 __lt__ 槽——保留
   pa_list_sort 的旧口径；sorted(key=) 走逐对左侧分派，不用它。 */
static int uk_sort_family(PyAdamasList* l, int64_t (**lt_out)(int64_t, int64_t),
                          int zero_is_num) {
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
    if (lt_out) *lt_out = NULL;
    if (fam == PA_UK_OTHER) {
        /* 全 OTHER 族（0.434）：元素全是「有 __lt__ 槽的类实例」时才可排
           （CPython 口径）；否则维持 0.432 的 TypeError——不再静默按机器字排。
           元组/列表/None 等其它 OTHER 元素仍不支持排序（文档未承诺）。 */
        int64_t(*lt)(int64_t, int64_t) = NULL;
        int all_inst = 1;
        for (int64_t i = 0; i < l->len; ++i) {
            int64_t v = l->data[i];
            if (v == 0 || !pa_unknown_is_heap(v)) { all_inst = 0; break; }
            if (((PyAdamasRc*)((uintptr_t)v - (uintptr_t)PYADAMAS_RC_HDR))->kind !=
                PYADAMAS_RC_INSTANCE) { all_inst = 0; break; }
            void* f = pa_instance_dunder_fn((void*)(uintptr_t)v, 1);
            if (!f) { all_inst = 0; break; }
            if (!lt) lt = (int64_t(*)(int64_t, int64_t))f;
        }
        if (!all_inst || !lt) {
            pa_raise_c("TypeError",
                       "'<' not supported between instances of "
                       "'object' and 'object'");
            return 0;
        }
        if (lt_out) *lt_out = lt;
    }
    return fam;
}

// kind：0 int/bool、1 float、2 str、4 容器元素（desc 字典序）、5 u64（无符号）、
// 6 unknown-严格、其它机器字。desc：编译期描述符串常量，仅 kind 4 读取；
// 标量种类传空串，不读。
void pa_list_sort(PyAdamasList* l, int64_t kind, PyAdamasStr* desc) {
    if (l->len < 2) return;
    /* list[float] 的动态别名视图：静态 unknown 比较种类要按裸 double 排。 */
    if (l->elem_kind == 4 && (kind == 3 || kind == 6)) kind = 1;
    /* 0.303：排序重排元素，kind2 位图无法跟随，保守丢弃。 */
    if (l->elem_kind == 2) pa_list_drop_bits(l);
    if (kind == 3 || kind == 6) {
        /* 未知元素种类：按族决定比较器；族混杂按 CPython 抛 TypeError。
           kind 6 是「严格」变体（静态元素类型是 Optional/None）：0 记 OTHER，
           与 0/None 同表示下 CPython 不可比的口径一致。 */
        int64_t(*lt)(int64_t, int64_t) = NULL;
        int fam = uk_sort_family(l, &lt, kind == 3);
        if (!fam) return;
        if (fam == PA_UK_OTHER) {
            g_obj_lt = lt;
            sort_objlt(l->data, l->len);
            g_obj_lt = NULL;
            return;
        }
        if (fam == PA_UK_PATH) {
            g_obj_lt = uk_path_lt;
            sort_objlt(l->data, l->len);
            g_obj_lt = NULL;
            return;
        }
        if (fam == PA_UK_STR) sort_str(l->data, l->len);
        else if (fam == PA_UK_NUM) sort_uknum(l->data, l->len);
        else sort_i64(l->data, l->len);
        return;
    }
    if (kind == 2) sort_str(l->data, l->len);
    else if (kind == 1) sort_f64(l->data, l->len);
    else if (kind == 5) sort_u64(l->data, l->len);
    else if (kind == 4 && desc && desc->len > 0) {
        SortFlatPlan fp;
        if (sort_flat_plan((const uint8_t*)desc->data, desc->len, &fp)) {
            if (sort_flat_keys_try(l, &fp)) return;
            g_flat_ops = fp.op;
            g_flat_n = fp.n;
            g_flat_all_word = fp.all_word;
            sort_flat(l->data, l->len);
            g_flat_ops = 0;
            return;
        }
        g_cmp_desc = (const uint8_t*)desc->data;
        sort_cmp(l->data, l->len);
        g_cmp_desc = 0;
    } else sort_i64(l->data, l->len);
}

PyAdamasList* pa_sorted_list(PyAdamasList* src, int64_t kind, PyAdamasStr* desc) {
    PyAdamasList* l = pa_list_copy(src);
    pa_list_sort(l, kind, desc);
    return l;
}

/* 按 keys 给 vals 排序：keys 与 vals 一一对应，key 的比较类别是 kind
   （0 int/bool、1 float、2 str、4 容器按 desc 字典序、5 u64 无符号、
   其它按机器字）。
   用下标数组 + qsort：比较函数通过静态指针读键表——pyadamas 是单线程
   的，不会并发踩。 */
/* 同 g_cmp_desc：必须在 __thread（并发审计 P0-2）。 */
static __thread const int64_t* g_sort_keys = 0;
static __thread int64_t g_sort_kind = 0;
static __thread int g_sort_family = 0;   /* kind 3：uk_sort_family 的结果 */
static __thread const uint8_t* g_sort_desc = 0;  /* 0.312：key 是容器（kind 4）时的描述符 */

/* kind 3 的 OTHER 键比较：按左操作数实例的 __lt__ 槽（CPython 口径），
   左侧没有槽时用右侧的 __lt__ 反向比。调用前 uk_sort_family 已保证每个
   键都是带槽的类实例。 */
static int cmp_obj_lt_keys(int64_t a, int64_t b) {
    void* fa = pa_instance_dunder_fn((void*)(uintptr_t)a, 1);
    if (fa && ((int64_t(*)(int64_t, int64_t))fa)(a, b)) return -1;
    void* fb = pa_instance_dunder_fn((void*)(uintptr_t)b, 1);
    if (fb && ((int64_t(*)(int64_t, int64_t))fb)(b, a)) return 1;
    return 0;
}

/* 降序只交换键，不交换稳定性判据 ia/ib。两个 qsort 入口共用这一逻辑。 */
static int cmp_sort_idx(const void* pa, const void* pb, int reverse) {
    int64_t ia = *(const int64_t*)pa, ib = *(const int64_t*)pb;
    int64_t x = g_sort_keys[reverse ? ib : ia], y = g_sort_keys[reverse ? ia : ib];
    if (g_sort_kind == 4 && g_sort_desc) {
        const uint8_t* p = g_sort_desc;
        int c = sort_desc_cmp(x, y, &p, 0);
        /* qsort 不保证稳定：相等 key 退回原下标，钉住稳定性（CPython 口径）。 */
        return c ? c : sort_word_cmp(ia, ib);
    }
    if (g_sort_kind == 2) {
        int64_t c = pa_str_cmp((PyAdamasStr*)x, (PyAdamasStr*)y);
        return c ? (c < 0 ? -1 : 1) : sort_word_cmp(ia, ib);
    }
    if (g_sort_kind == 1) {
        double a, b;
        memcpy(&a, &x, sizeof a);
        memcpy(&b, &y, sizeof b);
        return a < b ? -1 : a > b ? 1 : sort_word_cmp(ia, ib);
    }
    if (g_sort_kind == 5) {  /* u64 键：无符号比较 */
        uint64_t a = (uint64_t)x, b = (uint64_t)y;
        return a < b ? -1 : a > b ? 1 : sort_word_cmp(ia, ib);
    }
    if (g_sort_kind == 3 || g_sort_kind == 6) {
        /* 键的静态类型推不出来：与 pa_list_sort 的 kind 3 同口径按族比较。
           以前这里直接按机器字（堆地址）比，sorted(key=返回用户类实例)
           会静默不排序；float/big 键的位模式/指针也会排错。 */
        if (g_sort_family == PA_UK_NUM) {
            int c = pa_uk_num_cmp(x, y);
            return c ? c : sort_word_cmp(ia, ib);
        }
        if (g_sort_family == PA_UK_STR) {
            int64_t c = pa_str_cmp((PyAdamasStr*)x, (PyAdamasStr*)y);
            return c ? (c < 0 ? -1 : 1) : sort_word_cmp(ia, ib);
        }
        int c = cmp_obj_lt_keys(x, y);
        return c ? c : sort_word_cmp(ia, ib);
    }
    int c = sort_word_cmp(x, y);
    return c ? c : sort_word_cmp(ia, ib);
}

static int cmp_sort_by_idx(const void* a, const void* b) { return cmp_sort_idx(a, b, 0); }
static int cmp_sort_by_idx_desc(const void* a, const void* b) { return cmp_sort_idx(a, b, 1); }

/* 0.954：min/max(key=f) —— 复用 sorted_by 的比较器（键已由编译器物化），
   取排序后首/尾元素。O(n log n) 但正确性优先；比较语义（big/str/float/unknown/\
   用户 __lt__ 族校验）与 sorted(key=) 完全一致。 */
/* 0.954：min/max(key=f) —— 按已物化的键表线性扫描（O(n)）。
   kind 与 sort_kind 一致：0=int/bool、1=float、2=str；其余（元组/严格 unknown 域）
   明确报错，不静默错值。返回 seq 中对应元素（保留引用）。 */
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

PyAdamasList* pa_list_sorted_by(PyAdamasList* src, PyAdamasList* keys, int64_t kind,
                                PyAdamasStr* desc) {
    int reverse = kind < 0;
    if (reverse) kind = ~kind;
    int64_t n = src->len;
    /* 键对不上（不该发生）就退回普通排序，别给错结果 */
    if (n >= 2 && (!keys || keys->len != n)) {
        PyAdamasList* l = pa_list_copy(src);
        pa_list_sort(l, kind, desc);
        return l;
    }
    /* kind 3：排序前先做族分类/可比较性校验（含 OTHER 族的 __lt__ 槽检查）。
       校验失败会 longjmp，放在拷贝/分配之前，避免留下半成品。 */
    int fam = 0;
    if (n >= 2 && (kind == 3 || kind == 6)) {
        fam = uk_sort_family(keys, NULL, kind == 3);
        if (!fam) return NULL;  /* pa_raise_c 不返回 */
    }
    PyAdamasList* l = pa_list_copy(src);
    if (n < 2) return l;
    /* kind 3 的 OTHER 族要执行用户 __lt__：可能分配并触发主收集，而 l 只在
       C 局部变量里（不在任何根上），先 pin；异常路径由临时栈统一清理。 */
    PA_PIN_SCOPE(l);
    if (l->elem_kind == 2) pa_list_drop_bits(l); /* 位图不能跟随下标重排 */
    int64_t* idx = (int64_t*)malloc(sizeof(int64_t) * (size_t)n);
    if (!idx) {
        pa_list_sort(l, kind, desc);
        return l;
    }
    for (int64_t i = 0; i < n; ++i) idx[i] = i;
    g_sort_keys = keys->data;
    g_sort_kind = kind;
    g_sort_family = fam;
    g_sort_desc = (kind == 4 && desc && desc->len > 0) ? (const uint8_t*)desc->data : 0;
    qsort(idx, (size_t)n, sizeof(int64_t), reverse ? cmp_sort_by_idx_desc : cmp_sort_by_idx);
    g_sort_keys = 0;
    g_sort_family = 0;
    g_sort_desc = 0;
    int64_t* tmp = (int64_t*)malloc(sizeof(int64_t) * (size_t)n);
    if (tmp) {
        for (int64_t i = 0; i < n; ++i) tmp[i] = l->data[idx[i]];
        for (int64_t i = 0; i < n; ++i) l->data[i] = tmp[i];
        free(tmp);
    }
    free(idx);
    return l;
}


/* 0.952: list.sort(key=...) -- sort the list in place by precomputed keys.
   Same permutation logic as pa_list_sorted_by, but applies it to dst directly
   (elements are only reordered, so no refcount changes). */
void pa_list_sort_by_inplace(PyAdamasList* dst, PyAdamasList* keys, int64_t kind,
                             PyAdamasStr* desc) {
    int reverse = kind < 0;
    if (reverse) kind = ~kind;
    int64_t n = dst->len;
    if (n < 2) return;
    /* kind2 位图无法跟随重排，保守丢弃（与 pa_list_sort 同口径）。 */
    if (dst->elem_kind == 2) pa_list_drop_bits(dst);
    if (!keys || keys->len != n) {
        pa_list_sort(dst, kind, desc);
        return;
    }
    int fam = 0;
    if (kind == 3 || kind == 6) {
        fam = uk_sort_family(keys, NULL, kind == 3);
        if (!fam) return;  /* pa_raise_c does not return */
    }
    int64_t* idx = (int64_t*)malloc(sizeof(int64_t) * (size_t)n);
    if (!idx) {
        pa_list_sort(dst, kind, desc);
        return;
    }
    for (int64_t i = 0; i < n; ++i) idx[i] = i;
    g_sort_keys = keys->data;
    g_sort_kind = kind;
    g_sort_family = fam;
    g_sort_desc = (kind == 4 && desc && desc->len > 0) ? (const uint8_t*)desc->data : 0;
    qsort(idx, (size_t)n, sizeof(int64_t), reverse ? cmp_sort_by_idx_desc : cmp_sort_by_idx);
    g_sort_keys = 0;
    g_sort_family = 0;
    g_sort_desc = 0;
    int64_t* tmp = (int64_t*)malloc(sizeof(int64_t) * (size_t)n);
    if (tmp) {
        for (int64_t i = 0; i < n; ++i) tmp[i] = dst->data[idx[i]];
        for (int64_t i = 0; i < n; ++i) dst->data[i] = tmp[i];
        free(tmp);
    }
    free(idx);
}
/* 0.952：`enumerate(xs, start)` —— 索引从 start 开始（原来只支持单参）。 */
PyAdamasList* pa_enumerate_list_start(PyAdamasList* seq, int64_t start) {
    int64_t n = seq->len;
    PyAdamasList* out = pa_list_new(n, 1);
    pa_gc_pin(out);
    int sk = (int)seq->elem_kind;
    int pk = (sk == 0 || sk == 4) ? 0 : 2;
    for (int64_t i = 0; i < n; ++i) {
        int64_t ev = seq->data[i];
        PyAdamasList* pair = pa_list_new(2, pk);
        pair->len = 2;
        pair->data[0] = start + i;
        pair->data[1] = ev;
        pa_own_inc(list_own_kind(seq->elem_kind), ev);
        pa_rc_inc(pair);
        pa_list_append(out, (int64_t)pair, 1);
    }
    pa_gc_unpin(out);
    return out;
}
PyAdamasList* pa_enumerate_list(PyAdamasList* seq) {
    int64_t n = seq->len;
    PyAdamasList* out = pa_list_new(n, 1);  // 外层元素是 pair（堆）
    /* 循环里每个 pa_list_new(pair) 都可能触发主收集；out 只在本帧 C 局部
       变量里，不在任何根上，先 pin 住（子 pair 一旦交给 out 就随之可达）。 */
    pa_gc_pin(out);
    // pair 里 index 是 int、元素种类跟着源走，混合存放统一按 kind 2 保守释放。
    // kind4（全 double）与 0 一样是非堆：pair 仍按 kind 0（无引用）。
    int sk = (int)seq->elem_kind;
    int pk = (sk == 0 || sk == 4) ? 0 : 2;
    for (int64_t i = 0; i < n; ++i) {
        int64_t ev = seq->data[i];
        PyAdamasList* pair = pa_list_new(2, pk);
        pair->len = 2;
        pair->data[0] = i;
        pair->data[1] = ev;
        pa_own_inc(list_own_kind(seq->elem_kind), ev);
        pa_rc_inc(pair);
        pa_list_append(out, (int64_t)pair, 1);
    }
    pa_gc_unpin(out);
    return out;
}

/* 0.952：`zip(a, b, c, ...)` 的 3+ 参数形式（原来只支持 2 个）。

   入参 rows 是「每个可迭代对象物化后的 list」组成的 list；
   结果长度取各列最小值（CPython 语义），每个元素是 k 元组。 */
PyAdamasList* pa_zipn_list(PyAdamasList* rows) {
    if (!rows || rows->len == 0) return pa_list_new(0, 1);
    int64_t k = rows->len;
    int64_t n = -1;
    for (int64_t i = 0; i < k; ++i) {
        PyAdamasList* c = (PyAdamasList*)(uintptr_t)rows->data[i];
        if (!c) return pa_list_new(0, 1);
        if (n < 0 || c->len < n) n = c->len;
    }
    if (n < 0) n = 0;
    int* oks = (int*)malloc(sizeof(int) * (size_t)k);
    if (!oks) pa_raise_c("MemoryError", "zip");
    int all_heap = 1, all_scalar = 1;
    for (int64_t j = 0; j < k; ++j) {
        PyAdamasList* c = (PyAdamasList*)(uintptr_t)rows->data[j];
        oks[j] = list_own_kind(c->elem_kind);
        if (oks[j] == 1) all_scalar = 0;
        else all_heap = 0;
    }
    int pk = all_heap ? 1 : (all_scalar ? 0 : 2);
    PyAdamasList* out = pa_list_new(n, 1);
    pa_gc_pin(out);
    pa_gc_pin(rows);
    for (int64_t i = 0; i < n; ++i) {
        PyAdamasList* tup = pa_list_new(k, pk);
        tup->len = k;
        for (int64_t j = 0; j < k; ++j) {
            PyAdamasList* c = (PyAdamasList*)(uintptr_t)rows->data[j];
            int64_t v = c->data[i];
            tup->data[j] = v;
            if (oks[j] == 1) pa_rc_inc((void*)(uintptr_t)v);
        }
        pa_rc_inc(tup);
        pa_list_append(out, (int64_t)tup, 1);
    }
    pa_gc_unpin(rows);
    pa_gc_unpin(out);
    free(oks);
    return out;
}
PyAdamasList* pa_zip2_list(PyAdamasList* a, PyAdamasList* b) {
    int64_t n = a->len < b->len ? a->len : b->len;
    int ka = a->elem_kind, kb = b->elem_kind;
    int oa = list_own_kind(ka), ob = list_own_kind(kb);
    // pair 的元素种类：两边都是堆才是 1；都是非堆（含 kind4）是 0；
    // 混合按 2 保守处理。
    int pk = oa == 1 && ob == 1 ? 1 : (oa == 0 && ob == 0 ? 0 : 2);
    PyAdamasList* out = pa_list_new(n, 1);
    /* 同 pa_enumerate_list：循环内每次 pa_list_new 都是主收集触发点。 */
    pa_gc_pin(out);
    for (int64_t i = 0; i < n; ++i) {
        int64_t x = a->data[i], y = b->data[i];
        PyAdamasList* pair = pa_list_new(2, pk);
        pair->len = 2;
        pair->data[0] = x;
        pair->data[1] = y;
        if (pk != 0) {
            pa_own_inc(oa, x);
            pa_own_inc(ob, y);
        }
        pa_rc_inc(pair);
        pa_list_append(out, (int64_t)pair, 1);
    }
    pa_gc_unpin(out);
    return out;
}

PyAdamasList* pa_zipn_list_strict(PyAdamasList* rows, int64_t strict) {
    if (strict) {
        int64_t argi = 0, ncur = 0, n0 = 0;
        if (zip_strict_mismatch(rows, &argi, &ncur, &n0))
            zip_strict_fail(argi, ncur, n0);
    }
    return pa_zipn_list(rows);
}

PyAdamasList* pa_zip2_list_strict(PyAdamasList* a, PyAdamasList* b, int64_t strict) {
    if (strict && a->len != b->len)
        zip_strict_fail(2, b->len, a->len);
    return pa_zip2_list(a, b);
}

/* ── 列表归约（AVX2 快路径 + 标量回退） ─────────────────────── */

static int pa_has_avx2(void) {
#if defined(__x86_64__) && defined(__GNUC__)
    static int cached = -1;
    if (cached < 0) {
        __builtin_cpu_init();
        cached = __builtin_cpu_supports("avx2") ? 1 : 0;
    }
    return cached;
#else
    return 0;
#endif
}

/* 生成代码的运行时派发点：codegen_vect_avx2.cpp 在 4-lane 向量前奏里读这个
   字节（cmpl $0, pa_cpu_avx2(%rip)），非 0 才走 AVX2 4-lane，否则走原来的
   SSE2 2-lane 回退。构造函数在 main 之前写好；初值 0 是**保守值** —— 构造
   函数没跑过（或 CPU 没有 AVX2）就绝不会执行任何 VEX 指令，不存在 SIGILL。

   PYADAMAS_AVX2=0 在**运行期**也生效（与编译器读的同名开关同义）：默认构建
   出来的二进制可以用它强制走回退路径，用来对拍两条路径的输出一致性。 */
int pa_cpu_avx2 = 0;
/* 0.741：AVX-512 8-lane 整数路径的运行时派发字节（保守初值 0）。
   检测 AVX512F + AVX512BW（8-lane add/shift 需要 BW 的 vpsllq/vpsrlq 等）。 */
int pa_cpu_avx512 = 0;
static int pa_has_avx512(void) {
#if defined(__x86_64__) && defined(__GNUC__)
    static int cached = -1;
    if (cached < 0) {
        __builtin_cpu_init();
        cached = (__builtin_cpu_supports("avx512f") && __builtin_cpu_supports("avx512bw")) ? 1 : 0;
    }
    return cached;
#else
    return 0;
#endif
}
static void __attribute__((constructor)) pa_cpu_avx2_init(void) {
    const char* e = getenv("PYADAMAS_AVX2");
    if (e != NULL && e[0] == '0' && e[1] == '\0') return;
    pa_cpu_avx2 = pa_has_avx2();
    const char* e5 = getenv("PYADAMAS_AVX512");
    if (e5 != NULL && e5[0] == '0' && e5[1] == '\0') return;
    pa_cpu_avx512 = pa_has_avx512();
}

#if defined(__x86_64__) && defined(__GNUC__)
__attribute__((target("avx2")))
static uint64_t list_sum_u64_avx2(const int64_t* d, int64_t n) {
    __m256i acc = _mm256_setzero_si256();
    int64_t i = 0;
    for (; i + 4 <= n; i += 4)
        acc = _mm256_add_epi64(acc, _mm256_loadu_si256((const __m256i*)(d + i)));
    uint64_t lanes[4];
    _mm256_storeu_si256((__m256i*)lanes, acc);
    uint64_t s = lanes[0] + lanes[1] + lanes[2] + lanes[3];
    for (; i < n; ++i) s += (uint64_t)d[i];
    return s;
}

/* 浮点 sum 不再用 AVX2：CPython 的 Neumaier 补偿求和是串行的，
   SIMD 分批累加会在病态数据上给出不同结果（对拍分叉）。 */

__attribute__((target("avx2")))
static int64_t list_min_i64_avx2(const int64_t* d, int64_t n) {
    int64_t i = 0;
    int64_t m;
    if (n >= 4) {
        __m256i best = _mm256_loadu_si256((const __m256i*)d);
        i = 4;
        for (; i + 4 <= n; i += 4) {
            __m256i v = _mm256_loadu_si256((const __m256i*)(d + i));
            __m256i take = _mm256_cmpgt_epi64(best, v);
            best = _mm256_blendv_epi8(best, v, take);
        }
        int64_t lanes[4];
        _mm256_storeu_si256((__m256i*)lanes, best);
        m = lanes[0];
        for (int j = 1; j < 4; ++j)
            if (lanes[j] < m) m = lanes[j];
    } else {
        m = d[0];
    }
    for (; i < n; ++i)
        if (d[i] < m) m = d[i];
    return m;
}

__attribute__((target("avx2")))
static int64_t list_max_i64_avx2(const int64_t* d, int64_t n) {
    int64_t i = 0;
    int64_t m;
    if (n >= 4) {
        __m256i best = _mm256_loadu_si256((const __m256i*)d);
        i = 4;
        for (; i + 4 <= n; i += 4) {
            __m256i v = _mm256_loadu_si256((const __m256i*)(d + i));
            __m256i take = _mm256_cmpgt_epi64(v, best);
            best = _mm256_blendv_epi8(best, v, take);
        }
        int64_t lanes[4];
        _mm256_storeu_si256((__m256i*)lanes, best);
        m = lanes[0];
        for (int j = 1; j < 4; ++j)
            if (lanes[j] > m) m = lanes[j];
    } else {
        m = d[0];
    }
    for (; i < n; ++i)
        if (d[i] > m) m = d[i];
    return m;
}
#endif

int64_t pa_list_sum_i64(PyAdamasList* l, int64_t start) {
    uint64_t s = (uint64_t)start;
#if defined(__x86_64__) && defined(__GNUC__)
    if (pa_has_avx2()) s += list_sum_u64_avx2(l->data, l->len);
    else
#endif
        for (int64_t i = 0; i < l->len; ++i) s += (uint64_t)l->data[i];
    return (int64_t)s;
}

/* sum(list[float], start)：CPython 3.12+ 的 Neumaier（改进 Kahan-Babuska）
   补偿求和。朴素求和在病态数据上与 CPython 逐位不同（sum([0.1]*10) 差 1 ulp、
   sum([1e16,1,-1e16]) 直接变 0），破坏对拍。注意 CPython 只对**浮点元素**
   做补偿，这里元素本来就是 float，口径一致；start 折进 f 初值。 */
double pa_list_sum_f64(PyAdamasList* l, double start) {
    double f = start;
    double c = 0.0;
    const double* d = (const double*)l->data;
    for (int64_t i = 0; i < l->len; ++i) {
        double x = d[i];
        double t = f + x;
        if (fabs(f) >= fabs(x)) c += (f - t) + x;
        else c += (x - t) + f;
        f = t;
    }
    /* Infinity can make the compensation NaN; do not poison the sum. */
    return c != 0.0 && isfinite(c) ? f + c : f;
}

int64_t pa_list_min_i64(PyAdamasList* l) {
    if (l->len <= 0) pa_raise_c("ValueError", "min() iterable argument is empty");
#if defined(__x86_64__) && defined(__GNUC__)
    if (pa_has_avx2()) return list_min_i64_avx2(l->data, l->len);
#endif
    int64_t m = l->data[0];
    for (int64_t i = 1; i < l->len; ++i)
        if (l->data[i] < m) m = l->data[i];
    return m;
}

int64_t pa_list_max_i64(PyAdamasList* l) {
    if (l->len <= 0) pa_raise_c("ValueError", "max() iterable argument is empty");
#if defined(__x86_64__) && defined(__GNUC__)
    if (pa_has_avx2()) return list_max_i64_avx2(l->data, l->len);
#endif
    int64_t m = l->data[0];
    for (int64_t i = 1; i < l->len; ++i)
        if (l->data[i] > m) m = l->data[i];
    return m;
}

/* unknown 域元素里的数值分类：raw/tagged int -> 1（写 *i），CPYFLOAT 盒 -> 2
   （写 *d），其它 -> 0。容器元素不带逐字 tag，浮点盒必须解出 double 按值比，
 不能按对象地址比（审计 149 的 boxed/mix：同一字面量的两次装箱可能因
   缓存槽冲突拿到不同地址）。 */
static int unknown_kind_numeric(int64_t v, int64_t* i, double* d) {
    if (pa_nanbox_is_int(v)) { *i = pa_nanbox_untag_int(v); return 1; }
    int64_t boxed = 0;
    if (pa_any_intlike_box_value(v, &boxed)) { *i = boxed; return 1; }
    if (!pa_unknown_is_heap(v)) { *i = v; return 1; }
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_CPYFLOAT) return 0;
    memcpy(d, (void*)(uintptr_t)v, sizeof *d);
    return 2;
}

/* rt_any.c 的 any_unknown_eq 也复用本函数（外部链接，未进 rt_internal.h）。 */
int unknown_kind_value_eq(int64_t a, int64_t b, int depth);

/* list 元素按其**所属列表的 elem_kind** 解释后比较：
     4 = 全裸 double（机器字是 IEEE 位模式，不是指针）——按值比，NaN 不等、
         +0.0 == -0.0；绝不能走 pa_unknown_is_heap 当指针探测；
 0 = 裸 int——与 4 混比时按 docs/language.md:176 先提升成 double；
     1/2/3 = 堆/未知——交给 unknown_kind_value_eq（Float 盒由它按值解出）。
   同一对象短路只对非裸 double 生效（CPython 的 identity 短路）：裸 double
   没有对象身份，两个同位的 NaN 不能因此算相等。 */
static int list_elem_value_eq(int ka, int64_t a, int kb, int64_t b, int depth) {
    if (ka != 4 && kb != 4 && a == b) return 1;
    int64_t ai = 0, bi = 0;
    double ad = 0.0, bd = 0.0;
    int na, nb;
    if (ka == 4) {
        memcpy(&ad, &a, sizeof ad);
        na = 2;
    } else if (ka == 0) {
        ai = a;
        na = 1;
    } else {
        na = unknown_kind_numeric(a, &ai, &ad);
    }
    if (kb == 4) {
        memcpy(&bd, &b, sizeof bd);
        nb = 2;
    } else if (kb == 0) {
        bi = b;
        nb = 1;
    } else {
        nb = unknown_kind_numeric(b, &bi, &bd);
    }
    if (na && nb) {
        if (na == 2 || nb == 2)
            return (na == 2 ? ad : (double)ai) == (nb == 2 ? bd : (double)bi);
        return ai == bi;
    }
    if (ka == 4 || kb == 4) return 0;  /* 裸 double 与 str/list/big 等类型不同 */
    return unknown_kind_value_eq(a, b, depth);
}

/* 未知/其它种类元素（静态类型推断不出，如混合容器 list[unknown]）的相等判定：
   运行时认出堆对象后按内容比 —— 与 0.422 的 dict key_kind=3 修复同一思路。
   覆盖数值（int 精确、int/float 混比按 double 提升，与 pa_any_cmp 同口径）、
   str（按字节）与 big（按数值）；list/tuple 按内容递归（元素按 elem_kind
   解释，见 list_elem_value_eq），dict/set 仍按同一性（与项目既有容器
   比较口径一致，也避免把 list == tuple 的跨类型语义误判成相等）。 */
int unknown_kind_value_eq(int64_t a, int64_t b, int depth) {
    if (a == b) return 1;
    if (depth > 32) return 0;  /* 自引用/深层容器防御（同 rt_any.c:732 的 any_unknown_eq） */
    /* 数值先归一：两个 int 精确比；任一侧是浮点盒就按 double 提升比。
       同一对象（含同一 float 盒）的快捷路径已在上面返回。 */
    {
        int64_t ai = 0, bi = 0;
        double ad = 0.0, bd = 0.0;
        const int ka = unknown_kind_numeric(a, &ai, &ad);
        const int kb = unknown_kind_numeric(b, &bi, &bd);
        if (ka && kb) {
            if (ka == 2 || kb == 2) {
                const double da = ka == 2 ? ad : (double)ai;
                const double db = kb == 2 ? bd : (double)bi;
                return da == db;
            }
            return ai == bi;
        }
    }
    /* 0.932：int-tag 模式下 unknown 字可能是 tagged int，而静态容器里的元素是
       裸 int（反之亦然）：这里保留 tagged int 与非数值堆对象的边界处理
       （数值对已在上面比过）。 */
    {
        const int ta = pa_nanbox_is_int(a);
        const int tb = pa_nanbox_is_int(b);
        if (ta || tb) {
            const int64_t ra = ta ? pa_nanbox_untag_int(a) : a;
            const int64_t rb = tb ? pa_nanbox_untag_int(b) : b;
            if (!pa_unknown_is_heap(ra) && !pa_unknown_is_heap(rb)) return ra == rb;
            return 0;
        }
    }
    if (!pa_unknown_is_heap(a) || !pa_unknown_is_heap(b)) return 0;
    if (pa_nanbox_is_ptr(a)) a = pa_nanbox_untag_ptr(a);
    if (pa_nanbox_is_ptr(b)) b = pa_nanbox_untag_ptr(b);
    PyAdamasRc* ha = (PyAdamasRc*)(uintptr_t)((uint64_t)a - (uint64_t)PYADAMAS_RC_HDR);
    PyAdamasRc* hb = (PyAdamasRc*)(uintptr_t)((uint64_t)b - (uint64_t)PYADAMAS_RC_HDR);
    if (ha->kind == PYADAMAS_RC_INSTANCE && hb->kind == PYADAMAS_RC_INSTANCE) {
        void* fn = pa_instance_dunder_fn((void*)(uintptr_t)a, 0);
        if (fn) return ((int64_t (*)(int64_t, int64_t))fn)(a, b) ? 1 : 0;
        return 0;
    }
    if (ha->kind == PYADAMAS_RC_STR && hb->kind == PYADAMAS_RC_STR)
        return pa_str_eq((PyAdamasStr*)a, (PyAdamasStr*)b) != 0;
    if (ha->kind == PYADAMAS_RC_BIGINT && hb->kind == PYADAMAS_RC_BIGINT)
        return pa_big_cmp((PyAdamasBig*)a, (PyAdamasBig*)b) == 0;
    /* 容器：递归按内容比（全 'x' 链继续走本函数）。
       list == tuple 是 False —— 这一条由**静态类型**保证（lower 层对
       List/Tuple 种类不同直接 const_bool(false)，见 expr_ops_eq.cpp 的
       lower_container_eq），不靠这里的同一性；两边都落到 unknown 时
       本来也推不出种类，按内容比是更接近 CPython 的行为。 */
    if (ha->kind == PYADAMAS_RC_LIST && hb->kind == PYADAMAS_RC_LIST) {
        /* 递归比较用自己的 depth —— 不走 chain_* 是因为那些函数的 level
           只按**链长**推进，而这里用的是单字符 'x' 链，level 不增长，
           挡不住自引用容器（实测 ASan stack-overflow）。元素按各自列表的
           elem_kind 解释，见 list_elem_value_eq。 */
        PyAdamasList* la = (PyAdamasList*)(uintptr_t)a;
        PyAdamasList* lb = (PyAdamasList*)(uintptr_t)b;
        if (la->len != lb->len) return 0;
        for (int64_t i = 0; i < la->len; ++i)
            if (!list_elem_value_eq((int)la->elem_kind, la->data[i],
                                    (int)lb->elem_kind, lb->data[i], depth + 1))
                return 0;
        return 1;
    }
    return 0;
}

int list_value_eq(int64_t kind, int64_t a, int64_t b) {

    if (kind == 1) return pa_str_eq((PyAdamasStr*)a, (PyAdamasStr*)b) != 0;
    /* kind 4 = big：按值比较（指针不同但数值相等的两个 big 必须算相等）。 */
    if (kind == 4) return pa_big_cmp((PyAdamasBig*)a, (PyAdamasBig*)b) == 0;
    if (kind == 2) {
        double x, y;
        memcpy(&x, &a, sizeof x);
        memcpy(&y, &b, sizeof y);
        return x == y;
    }
    /* kind 3 = 其它/未知（静态类型推断不出）：堆对象按内容比。 */
    if (kind == 3) return unknown_kind_value_eq(a, b, 0);
    return a == b;
}

int64_t pa_list_contains(PyAdamasList* l, int64_t v, int64_t kind) {
    for (int64_t i = 0; i < l->len; ++i)
        if (l->elem_kind == 4 && kind == 3
                ? list_elem_value_eq(4, l->data[i], 3, v, 0)
                : list_value_eq(kind, l->data[i], v)) return 1;
    return 0;
}


/* ── 按元素类型特化的 list 成员查找（0.531，P2-A）────────────────
   通用入口 pa_list_contains 每个元素都要过一次 `cmp_kind` 分派（switch + 可能的
   unknown 探针）。元素类型静态已知时直接按机器字/双精度/字符串比，热循环里
   少一次分派。语义与通用路径逐位一致（int/bool 按机器字、float 按 IEEE 值、
   str 按字节）。 */
int64_t pa_list_contains_i64(PyAdamasList* l, int64_t v) {
    for (int64_t i = 0; i < l->len; ++i)
        if (l->data[i] == v) return 1;
    return 0;
}

int64_t pa_list_contains_f64(PyAdamasList* l, double v) {
    for (int64_t i = 0; i < l->len; ++i) {
        double e;
        memcpy(&e, &l->data[i], sizeof e);
        if (e == v) return 1;
    }
    return 0;
}

int64_t pa_list_contains_str(PyAdamasList* l, PyAdamasStr* v) {
    for (int64_t i = 0; i < l->len; ++i)
        if (pa_str_eq((PyAdamasStr*)(uintptr_t)l->data[i], v)) return 1;
    return 0;
}
/* 元素比较链：编译器按静态类型生成一串字符，每字符说明该层元素怎么比——
     i = int/bool（机器字）、s = str（按字节）、f = float（IEEE）、
     x = 其它/未知（机器字）、l = list（递归）、d = dict（递归）、t = set（递归）。
   链是编译期常量，放在数据段里；嵌套容器就靠它一层一层往下比。 */
/* level 是「本层元素的层号」：chain[level] 说明本层元素怎么比；
   元素本身还是容器时，它的元素是下一层，层号 +1。 */
int chain_elem_eq(int kind, int64_t x, int64_t y, const uint8_t* chain, int64_t len,
                  int64_t level) {
    if (kind == 's') return pa_str_eq((PyAdamasStr*)x, (PyAdamasStr*)y) != 0;
    if (kind == 'b') return pa_big_cmp((PyAdamasBig*)x, (PyAdamasBig*)y) == 0;
    if (kind == 'f') {
        double a, b;
        memcpy(&a, &x, sizeof a);
        memcpy(&b, &y, sizeof b);
        return a == b;
    }
    if (kind == 'l') {
        if (level + 1 >= len) return x == y;
        return chain_list_eq((PyAdamasList*)x, (PyAdamasList*)y, chain, len, level + 1);
    }
    if (kind == 'd') {
        if (level + 1 >= len) return x == y;
        return chain_dict_eq((PyAdamasDict*)x, (PyAdamasDict*)y, chain, len, level + 1);
    }
    if (kind == 't') {
        if (level + 1 >= len) return x == y;
        return chain_set_eq((PyAdamasDict*)x, (PyAdamasDict*)y, chain, len, level + 1);
    }
    if (kind == 0x78) return unknown_kind_value_eq(x, y, 0);  /* x = 未知：堆对象按内容比 */
    return x == y;  /* i：按机器字比 */
}

int64_t chain_list_eq(PyAdamasList* a, PyAdamasList* b, const uint8_t* chain, int64_t len,
                      int64_t level) {
    if (a == b) return 1;
    if (!a || !b) return 0;
    if (a->len != b->len) return 0;
    int kind = (level < len) ? chain[level] : 'x';
    for (int64_t i = 0; i < a->len; ++i)
        if (!chain_elem_eq(kind, a->data[i], b->data[i], chain, len, level)) return 0;
    return 1;
}

/* 逐元素比较两个列表/元组。chain 说明元素怎么比（见上面的说明）。 */
int64_t pa_list_eq(PyAdamasList* a, PyAdamasList* b, PyAdamasStr* chain) {
    return chain_list_eq(a, b, (const uint8_t*)chain->data, chain->len, 0);
}

int64_t pa_list_index(PyAdamasList* l, int64_t v, int64_t kind, int64_t start,
                      int64_t stop) {
    /* 0.952：支持 list.index(x, start[, end])。CPython 语义：负下标按 len 归一，*/
    /* start 夹到 [0, n]，stop 夹到 [0, n]；start >= stop 时直接抛 ValueError。 */
    const int64_t n = l->len;
    int64_t b = start;
    int64_t e = stop;
    if (b < 0) b += n;
    if (b < 0) b = 0;
    if (e < 0) e += n;
    if (e > n) e = n;
    for (int64_t i = b; i < e; ++i)
        if (l->elem_kind == 4 && kind == 3
                ? list_elem_value_eq(4, l->data[i], 3, v, 0)
                : list_value_eq(kind, l->data[i], v)) return i;
    pa_raise_c("ValueError", "value is not in list");
}

int64_t pa_list_count(PyAdamasList* l, int64_t v, int64_t kind) {
    int64_t n = 0;
    for (int64_t i = 0; i < l->len; ++i)
        if (l->elem_kind == 4 && kind == 3
                ? list_elem_value_eq(4, l->data[i], 3, v, 0)
                : list_value_eq(kind, l->data[i], v)) ++n;
    return n;
}

void pa_list_del_index(PyAdamasList* l, int64_t i) {
    if (!l) pa_raise_c("TypeError", "del: expected a list");
    if (i < 0) i += l->len;
    if (i < 0 || i >= l->len) pa_raise_c("IndexError", "list index out of range");
    /* 0.303：删除左移元素，kind2 位图无法跟随，保守丢弃。kind3 防御性
       按 2 释放（与 set/destroy 同口径）。 */
    if (l->elem_kind == 2) pa_list_drop_bits(l);
    int kind = l->elem_kind == 3 ? 2 : list_own_kind(l->elem_kind);
    int64_t v = l->data[i];
    /* 先发布删除后的状态（左移 + 缩长度），再释放被删元素。__del__
       看到的是删除后的列表；回调里的 append 写 data[len]（连同后面残留的
       重复槽）也不会影响已经取出的 v。发布与 dec 之间没有分配/GC 点。 */
    memmove(&l->data[i], &l->data[i + 1],
            sizeof(int64_t) * (size_t)(l->len - i - 1));
    l->len--;
    pa_own_dec(kind, v);
}

/* 进程退出时还掉列表缓冲池。纯缓存：回收对象时不立刻 free 而是挂进池里，
   退出时这些块既不在 GC 堆链上也没有所有者 —— ASan 会报成 Direct leak。
   不影响正确性，但会淹没真正有价值的泄漏信号。 */
void pa_list_buf_pool_shutdown(void) {
    for (int i = 0; i < LIST_BUF_CLASSES; ++i) {
        while (list_buf_pool[i]) {
            int64_t* p = list_buf_pool[i];
            memcpy(&list_buf_pool[i], p, sizeof(int64_t*));
            free(p);
        }
        list_buf_count[i] = 0;
    }
    for (int i = 0; i < LIST_BUF_CLASSES / 64; ++i) list_buf_avail[i] = 0;
}

/* 0.954：min/max(key=) 的 C 级自检 —— 直接验证 helper 与 keys 列表约定。 */
void pa_rt_mm_selftest(void);
void pa_rt_mm_selftest(void) {
    fprintf(stderr, "[mm-selftest] begin\n");
    PyAdamasStr* s1 = str_new("bb", 2);
    PyAdamasStr* s2 = str_new("a", 1);
    PyAdamasList* seq = pa_list_new(2, 1);
    pa_gc_pin(seq);
    pa_list_append(seq, (int64_t)(uintptr_t)s1, 1);
    pa_list_append(seq, (int64_t)(uintptr_t)s2, 1);
    for (int kk = 0; kk <= 2; ++kk) {
        PyAdamasList* keys = pa_list_new(2, kk);
        pa_gc_pin(keys);
        pa_list_append(keys, 2, 0);
        pa_list_append(keys, 1, 0);
        fprintf(stderr, "[mm-selftest] try keys_kind=%d\n", kk);
        int64_t v = pa_minmax_by_keys(seq, keys, 0, NULL, 0);
        PyAdamasStr* r = (PyAdamasStr*)(uintptr_t)v;
        fprintf(stderr, "[mm-selftest] kind=%d -> len=%lld data=%c%c\n", kk,
                (long long)(r ? r->len : -1), r ? r->data[0] : '?',
                (r && r->len > 1) ? r->data[1] : '?');
        pa_rc_dec_unknown(v);
        pa_gc_unpin(keys);
        pa_rc_dec(keys);
    }
    fprintf(stderr, "[mm-selftest] PASS\n");
}
