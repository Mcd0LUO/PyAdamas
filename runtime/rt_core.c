// rt_core.c —— 引用计数、临时值栈、闭包、字符串分配、循环收集器
#define PA_RC_NO_INLINE   /* 本文件提供 pa_rc_inc/dec 的外部符号 */
#include "rt_internal.h"
#if !defined(_WIN32)
#include <pthread.h>
#endif
#include <stdatomic.h>
#include <stddef.h>

/* (dtor, release) 常量表（下标 = kind）：13 个 universal kind + 26 个 OBJ 子 kind
   全部有表项，其余下标静态零初始化兜底。OBJ / INSTANCE 两项是 thunk：OBJ 的 0.695
   起是空实现，INSTANCE 转读类元数据（meta[8]/[9]）；查表仍是「mask + 表基址 + load」。 */
void pa_rc_dtor_indirect(void* p) {
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    (void)h;  /* 0.695: dtor 已在 kind 表 / 类元数据里 */
}
/* 0.694：实例的 dtor/gcrel 存在类元数据（payload[0] -> vt -> meta[8]/[9]），
   RC 头里不再存这两个指针（0.694 起；0.695 头压到 32 字节）。 */
void pa_rc_dtor_instance(void* p) {
    const int64_t* vt = p ? *(const int64_t**)p : NULL;
    if (!vt) return;
    void (*f)(void*) = (void (*)(void*))(uintptr_t)(vt - 10)[8];
    if (f) f(p);
}
void pa_rc_release_instance(void* p) {
    const int64_t* vt = p ? *(const int64_t**)p : NULL;
    if (!vt) return;
    void (*f)(void*) = (void (*)(void*))(uintptr_t)(vt - 10)[9];
    if (f) f(p);
}
void pa_rc_release_indirect(void* p) {
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    (void)h;  /* 0.695: release 已在 kind 表 / 类元数据里 */
}
static void pa_weakref_dtor_forward(void* p);

const PaRcOps pa_rc_ops[64] = {
    /* STR      */ {NULL, NULL},
    /* LIST     */ {list_destroy, list_gc_release},
    /* OBJ      */ {pa_rc_dtor_indirect, pa_rc_release_indirect},
    /* CLOSURE  */ {closure_destroy, closure_gc_release},
    /* DICT     */ {dict_destroy, dict_gc_release},
    /* INSTANCE */ {pa_rc_dtor_instance, pa_rc_release_instance},
    /* RANGE    */ {NULL, NULL},
    /* STRUCT   */ {NULL, NULL},
    /* CPYFLOAT */ {NULL, NULL},
    /* BIGINT   */ {NULL, NULL},
    /* JSONNULL */ {NULL, NULL},
    /* JSONBOOL */ {NULL, NULL},
    /* BUFFER   */ {buffer_destroy, NULL},
    /* GEN      */ {gen_destroy, pa_gen_release_indirect},
    /* OBJ_DATETIME */ {dt_destroy, NULL},
    /* OBJ_TIMEDELTA */ {td_destroy, NULL},
    /* OBJ_PATH */ {path_destroy, NULL},
    /* OBJ_DEQUE */ {dq_destroy, NULL},
    /* OBJ_FILE */ {file_destroy, NULL},
    /* OBJ_AWAIT */ {await_destroy, await_gc_release},
    /* OBJ_TIMEOUT */ {timeout_destroy, NULL},
    /* OBJ_CLASS */ {class_destroy, class_gc_release},
    /* OBJ_COMPLEX */ {NULL, NULL},
    /* OBJ_EXCVALUE */ {exc_value_destroy, exc_value_gc_release},
    /* OBJ_TB */ {tb_destroy, NULL},
    /* OBJ_RANDOM */ {NULL, NULL},
    /* OBJ_MATCH */ {match_dtor, NULL},
    /* OBJ_REGEX */ {regex_dtor, NULL},
    /* OBJ_PROC */ {proc_destroy, NULL},
    /* OBJ_POPEN */ {popen_destroy, NULL},
    /* OBJ_EVENT */ {event_destroy, NULL},
    /* OBJ_LOCK */ {lock_destroy, NULL},
    /* OBJ_QUEUE */ {queue_destroy, NULL},
    /* OBJ_TASKGROUP */ {taskgroup_destroy, NULL},
    /* OBJ_TEMPLATE */ {template_destroy, NULL},
    /* OBJ_INTERP */ {interp_destroy, NULL},
    /* OBJ_VT */ {vt_destroy, NULL},
    /* OBJ_CHAN */ {chan_destroy, NULL},
    /* OBJ_SEM */ {sem_destroy, NULL},
    /* WEAKREF */ {pa_weakref_dtor_forward, NULL},
    /* ANYINT */ {NULL, NULL},
};  /* 其余下标默认 NULL（静态区零初始化） */

/* ══════════════════════════════════════════════════════════════════
   分配器调试模式：尾部 canary / guard page（PYADAMAS_CANARY / PYADAMAS_GUARD）

   **零开销的达成方式**：这些钩子只有在「另编一遍 runtime」的 rt_allocdbg.o
   里才展开成真正的分配器（CMake 用 -DPYADAMAS_ALLOC_DEBUG=1 重编
   runtime 目录下的每个 rt_*.c 得到它）。默认 rt.o 里 PA_DBG_MALLOC/PA_DBG_FREE 逐字
   展开成改动前的 malloc/free —— 生成程序链接的运行时对象不变，12 个
   基准的 instructions:u 逐项相同。为什么不用运行期 if：一个分支也是
   指令，验收要求关的时候指令数完全不变。
   Python 驱动在 PYADAMAS_CANARY / PYADAMAS_GUARD 非空时改链 rt_allocdbg.o。

   模式（运行期从环境变量解析一次，只在 rt_allocdbg.o 里读）：
     PYADAMAS_CANARY=1   尾部 32 字节区：前 16 字节固定 0xC5；释放时校验。
     PYADAMAS_CANARY=2   同上 + 校验头字（size/kind 与分配时记录的一致、
                         rc 在合理范围内）。
     PYADAMAS_GUARD=1    每个对象单独 mmap：数据页尾部对齐 + 紧跟一页
                         PROT_NONE；越界写立刻 SIGSEGV；释放时 munmap。

   覆盖范围：所有走 rc_alloc/rc_alloc_ex/rc_alloc_untracked(_ex) 的对象
   （str/list/dict/实例/闭包/生成器帧/异常/range/class/big/JSON 盒…）。
   **不覆盖**：容器内部的二级 malloc 缓冲（list->data、dict->entries、
   big 的 limb 在块内所以覆盖）、生成代码的栈/帧内联槽、静态字面量。
   ================================================================ */
#ifdef PYADAMAS_ALLOC_DEBUG
#if !defined(_WIN32)
#include <sys/mman.h>
#include <unistd.h>
#endif
/* 调试版不用池取块（rc_alloc_core 里绕开），5 个 pool_get 变成未使用。 */
#define PA_DBG_UNUSED __attribute__((unused))

#define PA_DBG_CANARY 16
#define PA_DBG_CANARY_TOTAL 32 /* 16 字节 canary + 16 字节头字期望值 */
#define PA_DBG_FILL 0xC5

enum {
    PA_DBG_MODE_OFF = 0,
    PA_DBG_MODE_CANARY = 1,
    PA_DBG_MODE_CANARY_HEAD = 2,
    PA_DBG_MODE_GUARD = 3,
};

static __thread int pa_dbg_mode_cache = -1;

static int pa_dbg_mode(void) {
    int m = pa_dbg_mode_cache;
    if (__builtin_expect(m >= 0, 1)) return m;
#if defined(_WIN32)
    m = PA_DBG_MODE_CANARY; /* Windows 只支持 canary（无 mmap guard page） */
#else
    const char* g = getenv("PYADAMAS_GUARD");
    if (g && g[0] != '\0' && strcmp(g, "0") != 0) {
        m = PA_DBG_MODE_GUARD;
    } else {
        const char* c = getenv("PYADAMAS_CANARY");
        if (!c || c[0] == '\0' || strcmp(c, "0") == 0) m = PA_DBG_MODE_OFF;
        else m = (strcmp(c, "2") == 0) ? PA_DBG_MODE_CANARY_HEAD : PA_DBG_MODE_CANARY;
    }
#endif
    pa_dbg_mode_cache = m;
    return m;
}

#if !defined(_WIN32)
static size_t pa_dbg_page(void) {
    static size_t p;
    if (!p) p = (size_t)sysconf(_SC_PAGESIZE);
    if (!p) p = 4096;
    return p;
}
#endif

static void pa_dbg_panic_canary(PyAdamasRc* h, int i, unsigned char want,
                               unsigned char got) {
    char msg[320];
    snprintf(msg, sizeof msg,
             "canary 被踩：对象 kind=%lld size=%lld 偏移=%d 期望=0x%02x 实际=0x%02x",
             (long long)h->kind, (long long)h->size, i, (unsigned)want, (unsigned)got);
    panic_c(msg);
}

/* 分配：返回 RC 头指针（payload = h + sizeof(PyAdamasRc)）。 */
static PyAdamasRc* pa_dbg_alloc(int64_t alloc_size) {
    int mode = pa_dbg_mode();
    if (mode == PA_DBG_MODE_GUARD) {
#if defined(_WIN32)
        panic_c("PYADAMAS_GUARD 只支持 POSIX（Windows 用 PYADAMAS_CANARY）");
#else
        size_t page = pa_dbg_page();
        size_t total = (size_t)PYADAMAS_RC_HDR + (size_t)alloc_size;
        /* payload 起点保持 16 字节对齐（与普通 malloc 版一致）；尾部会有
           最多 15 字节尾隙，超出对象末尾的写仍会撞 guard 页。 */
        total = (total + 15) & ~(size_t)15;
        size_t data_pages = (total + page - 1) / page;
        if (data_pages == 0) data_pages = 1;
        size_t maplen = (data_pages + 1) * page;
        char* base = (char*)mmap(NULL, maplen, PROT_READ | PROT_WRITE,
                                 MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (base == MAP_FAILED) panic_c("out of memory (guard mmap)");
        char* data_end = base + data_pages * page;
        if (mprotect(data_end, page, PROT_NONE) != 0)
            panic_c("guard: mprotect(PROT_NONE) failed");
        return (PyAdamasRc*)(data_end - total);
#endif
    }
    size_t total = (size_t)PYADAMAS_RC_HDR + (size_t)alloc_size + PA_DBG_CANARY_TOTAL;
    PyAdamasRc* h = (PyAdamasRc*)malloc(total);
    if (!h) panic_c("out of memory");
    memset((char*)h + PYADAMAS_RC_HDR + alloc_size, PA_DBG_FILL,
           PA_DBG_CANARY_TOTAL);
    return h;
}

/* 头字都填好之后调用（size/kind 已就位）：mode 2 把期望值存进 canary
   区尾部，释放时对照。 */
static void pa_dbg_head_init(PyAdamasRc* h) {
    if (pa_dbg_mode() != PA_DBG_MODE_CANARY_HEAD) return;
    char* c = (char*)h + PYADAMAS_RC_HDR + (size_t)h->size + PA_DBG_CANARY;
    memcpy(c, &h->size, sizeof h->size);
    memcpy(c + sizeof h->size, &h->kind, sizeof h->kind);
}

static void pa_dbg_free(PyAdamasRc* h) {
    int mode = pa_dbg_mode();
    if (mode == PA_DBG_MODE_GUARD) {
#if !defined(_WIN32)
        size_t page = pa_dbg_page();
        size_t total = (size_t)PYADAMAS_RC_HDR + (size_t)h->size;
        total = (total + 15) & ~(size_t)15;
        char* data_end = (char*)h + total;
        if (((uintptr_t)data_end & (page - 1)) != 0) {
            char msg[192];
            snprintf(msg, sizeof msg,
                     "guard: 对象尾部未对齐到页边界（头字被踩？kind=%lld size=%lld）",
                     (long long)h->kind, (long long)h->size);
            panic_c(msg);
        }
        size_t data_pages = (total + page - 1) / page;
        char* base = data_end - data_pages * page;
        if (munmap(base, (data_pages + 1) * page) != 0)
            panic_c("guard: munmap failed");
        return;
#endif
    }
    unsigned char* c = (unsigned char*)h + PYADAMAS_RC_HDR + (size_t)h->size;
    for (int i = 0; i < PA_DBG_CANARY; ++i)
        if (c[i] != PA_DBG_FILL) pa_dbg_panic_canary(h, i, PA_DBG_FILL, c[i]);
    if (mode == PA_DBG_MODE_CANARY_HEAD) {
        int64_t exp_size = 0, exp_kind = 0;
        memcpy(&exp_size, c + PA_DBG_CANARY, sizeof exp_size);
        memcpy(&exp_kind, c + PA_DBG_CANARY + sizeof exp_size, sizeof exp_kind);
        /* 0.695：rc 现在是 u32，不再有负值；上界检查改成 u32 的哨兵值。 */
        if (exp_size != (int64_t)h->size || exp_kind != (int64_t)h->kind ||
            h->rc == PYADAMAS_RC_IMMORTAL) {
            char msg[320];
            snprintf(msg, sizeof msg,
                     "canary: 头字被踩：kind=%lld/%lld size=%lld/%lld rc=%lld",
                     (long long)h->kind, (long long)exp_kind, (long long)h->size,
                     (long long)exp_size, (long long)h->rc);
            panic_c(msg);
        }
    }
    free(h);
}

#define PA_DBG_MALLOC(alloc_size) pa_dbg_alloc(alloc_size)
#define PA_DBG_FREE(h) pa_dbg_free(h)
#define PA_DBG_HEAD_INIT(h) pa_dbg_head_init(h)
#else  /* !PYADAMAS_ALLOC_DEBUG：默认运行时，逐字展开成改动前的调用 */
#define PA_DBG_UNUSED
#define PA_DBG_MALLOC(alloc_size) malloc(sizeof(PyAdamasRc) + (size_t)(alloc_size))
#define PA_DBG_FREE(h) free(h)
#define PA_DBG_HEAD_INIT(h) ((void)0)
#endif

/* ── 引用计数 ─────────────────────────────────────────────────── */

/* 隐藏头放在负载前面，负载指针（字符串的 len、对象的 vtable）保持原样。
   字面量在 .data.rel.ro 里静态构造，rc 是 INT64_MIN，inc/dec 直接跳过。

   头同时是循环收集器的注册表节点：
   - dtor：正常引用计数归零时调用（负责 dec 子对象、释放列表 data）；
   - release：GC 判断对象不可达时调用，只把「指向可达对象的引用」减掉，
     不释放任何东西（子对象由清扫阶段统一处理）；
   - size/kind：GC 保守扫描负载时要知道范围。 */

/* 0.882：heap_head 收进 PaHeap（字段 + 宏别名，行为不变）。 */
/* 0.897：alloc_since_gc 收进 PaHeap（per-M，M>1 并发分配不再共享计数）。 */
int gc_ready;
/* 0.906：worker M 的堆越过 GC 阈值时不能自己收集（GC 只允许主 M 做），
   置位请求由主 M 在自己的分配慢路径里代收（临时切 pa_cur_m 到目标 M）。 */
static _Atomic int gc_remote_req[16];
static __thread int gc_remote_collect_tls;
int pa_gc_remote_collect_active(void) { return gc_remote_collect_tls; }
/* 分配热路径的快速判断标志：0 = 什么都不用做（绝大多数情况）。
   见 rc_alloc 里的说明。 */
int gc_need_check;
int gc_sweeping;
/* 链上的对象数（叶子不进链，不计）。增量维护，收集时不用再数一遍。 */
size_t gc_tracked_count;
/* 链上「负载需要保守扫描」的对象数（OBJ/实例）。为 0 且 exact-RC 时
   GC 可以走精确快速路径：不需要地址表。 */
size_t gc_conservative_count;

#define PYADAMAS_RC_MARK 1
#define PYADAMAS_RC_YOUNG 4
/* 诊断模式专用：该对象首次是在保守根扫描阶段被发现的（没有精确根能到
   它）。只用于统计误报保留量，正常模式下永远不置位。 */
#define PYADAMAS_RC_CONS 8
/* **索引叶子**（0.321）：对象不进 GC 堆链、不进新生代、不进本轮集合，
   但仍留在存活堆索引里（unknown 值探针靠索引识别堆指针，不能整体
   untrack，否则 unknown 槽里的字符串会漏释放）。

   适用对象：str / bytes（PYADAMAS_RC_STR）。字符串不可变、没有出边，
   不可能处在环里，生死完全由 RC 决定 —— GC 永远收不到它们。让它们
   参与 GC 记账（堆链、新生代、阈值计数、mark/sweep 遍历）是纯开销：
   b1_log_parse 实测字符串分配把 GC 触发次数从 0 抬到 8 次，堆链/新生代
   的插摘又是每次分配一笔（见 CHANGELOG 0.321 的取证）。

   与 UNTRACKED 的区别：UNTRACKED 是 exact-RC 模式（索引整体关闭）的
   叶子，连索引都不进；LEAF 保留索引成员资格，只是不参与 GC 记账。
   与 0.276「kind-0 元组 rc_alloc_untracked」同思路，区别是元组连索引
   都不需要（它们只出现在静态类型已知的槽里）。 */
/* PYADAMAS_RC_LEAF is shared with the string layout helpers. */
/* **延迟释放位**（GC 阶段1，0.330）：增量标记/清扫期 RC 归零的对象不立即
   free，而是标灰保活、登记 gc_pend，本轮收尾统一释放。该位标记「已登记延迟
   释放」，防止同一对象重复入 pend（收尾会二次释放）。仅 gc_incr_mark_on 时
   使用；flag-off  legacy 路径不置位。收尾清空 marked 时一并清除。 */
#define PYADAMAS_RC_DEFER 32
/* **__del__ 已调用**（marked 的空闲 bit 0x80）：实例首次归零释放时置位，
   之后即使被 __del__ 复活、再次归零也不再调用用户析构（CPython 口径：析构
   至多一次）。GC 清 marked 时必须保留这一位（增量收尾、major 装配、
   全量收尾三处都按掩码清除）。释放回池后由下一次分配的 marked 初始化清掉。 */
#define PYADAMAS_RC_DEL_CALLED 128

/* ── 分代收集状态（分配热路径和 rc_link 都要用） ──────────────
   young_buf 是上次收集后分配、还没晋升的对象；marked 高位是它在数组里
   的下标，正常 RC 释放时 O(1) 摘除。old_bytes 是老生代存活字节，用来
   决定 major 的触发阈值。 */
__thread int64_t pa_cur_m;       /* 0.865：当前线程的 M id（root=0） */
/* 0.865（P2 第 13 步）：堆对象的 M 归属统计（观测，默认关）。
   目的：per-M 隔离堆上线前先量清楚「有多少对象在别的 M 上被释放」——
   这是必须走共享堆/special handle 的那部分；隔离干净的程序应当接近 0。
   owner 借用 RC 头里的 pad 字段（uint16，原本无使用者），分配时写入当前 M id。 */
static int mstat_on = -1;
static int64_t mstat_alloc_n[16], mstat_free_n[16], mstat_cross_n[16];
static inline int mstat_slot(void) {
    int64_t m = pa_cur_m;
    if (m < 0 || m > 15) m = 0;
    return (int)m;
}

void pa_mstat_dump(void) {
    if (mstat_on <= 0) return;
    int64_t tot_a = 0, tot_f = 0, tot_c = 0;
    for (int i = 0; i < 16; ++i) {
        tot_a += mstat_alloc_n[i];
        tot_f += mstat_free_n[i];
        tot_c += mstat_cross_n[i];
    }
    if (!tot_a && !tot_f) return;
    fprintf(stderr, "[vt-stats] M     alloc      free   crossM\n");
    for (int i = 0; i < 16; ++i) {
        if (!mstat_alloc_n[i] && !mstat_free_n[i]) continue;
        fprintf(stderr, "[vt-stats] %d  %8lld  %8lld  %7lld\n", i,
                (long long)mstat_alloc_n[i], (long long)mstat_free_n[i],
                (long long)mstat_cross_n[i]);
    }
    fprintf(stderr, "[vt-stats] all %8lld  %8lld  %7lld\n", (long long)tot_a,
            (long long)tot_f, (long long)tot_c);
}

#define LEAF_PAGE_SHIFT 12
#define LEAF_PAGE_BYTES ((uintptr_t)1 << LEAF_PAGE_SHIFT)
#define LEAF_PAGE_MASK (LEAF_PAGE_BYTES - 1)
#define LEAF_PAGE_SLOTS (LEAF_PAGE_BYTES / 16)        /* 256 个 16 字节槽 */
#define LEAF_PAGE_WORDS (LEAF_PAGE_SLOTS / 64)        /* 4 个 64 位字 */
#define LEAF_BUCKET_BITS 11
#define LEAF_BUCKETS ((size_t)1 << LEAF_BUCKET_BITS)
#define LEAF_BUCKET_MASK (LEAF_BUCKETS - 1)

/* 0.882：页表类型的先向声明（结构定义在下面）。 */
struct PyAdamasLeafPage;
struct RcPageEnt;

/* Each queued entry owns the last RC until the allocating M consumes it.
   Grow by blocks: object headers remain linked into the owner heap. */
enum { PA_PENDING_SLOTS = 256 };
typedef struct PaPendingBatch {
    struct PaPendingBatch* next;
    size_t len;
    PyAdamasRc* items[PA_PENDING_SLOTS];
} PaPendingBatch;

typedef struct PaHeap {
    PyAdamasRc** young_buf;
    size_t young_len;
    size_t young_cap;
    int64_t old_bytes;
    int gc_mark_sweep;
    int64_t alloc_since_major;
    int64_t alloc_since_gc;
    int64_t young_threshold;
    int64_t major_threshold;
    int gc_zero_free_streak;
    int gc_incr_state;
    size_t gc_incr_sweep_pos;
    int gc_incr_remaining;
    /* 0.882：RC 堆链头与 GC 工作缓冲（目前单实例；下一步按 M 索引后即 per-M）。 */
    PyAdamasRc* heap_head;
    PyAdamasRc** gc_work_buf;
    size_t gc_work_buf_cap;
    PaPendingBatch* pend_head;
    PaPendingBatch* pend_tail;
    int pend_draining;  /* owner-only; suppress reentry during a detached batch */
#if !defined(_WIN32)
    pthread_mutex_t pend_lock;
#else
    int pend_lock;
#endif
    /* 0.885b：RC 索引页表 / leaf 页表按 M（配合跨 M 路由重测）。 */
    struct PyAdamasLeafPage* leaf_page_tab[LEAF_BUCKETS];
    struct RcPageEnt* rc_page_tab;
    size_t rc_page_cap;
    size_t rc_page_fill;
    size_t rc_page_live;
} PaHeap;

/* 0.951（评估 P0）：**g_heaps 必须落 .bss，不能落 .data**。

   原来这里给数组首元素加了非零初值（`young_threshold` / `major_threshold`），
   于是整个 1.3 MB 的 g_heaps 被算成「已初始化数据」丢进 `.data` —— 每个可执行
   文件都背 1.34 MB 的静态零，hello 产物 1.51 MB（其中 90.3% 是零字节，strip
   之后仍有 1.48 MB）。同类 hello 在 11-24 还有 88 KB，11-30 起变成 1.51 MB，
   10 天没被任何门禁发现（当时没有体积断言）。

   改成零初值 + 运行时惰性填默认值：数组整体落 `.bss`（不占文件字节），
   首次取用某个 M 的堆时把两个阈值补上。判定「是否已初始化」用
   `young_threshold == 0`（合法的阈值恒 > 0）。

   注意 `pa_heap()` 是热路径（每次分配都走），所以初始化检查放在返回前，
   是一次可预测的分支；不可能为了省体积把它做成函数调用。 */
static PaHeap g_heaps[16];   /* 零初值 → .bss */

/* always_inline 是硬性要求（原注释这里就写着「不可能为了省体积把它做成
   函数调用」）：热路径（每次分配/释放）都走它，一旦被 GCC 因为 TU 变长
   而踢出内联，rc_alloc_core / rc_unlink / pa_rc_dec_slow 的每条内存路径
   都多一次 call/ret。实测 rt_core.c 只加了几十行无关代码，queue_sim 的
   pa_heap 就从 9.6M Ir 涨到 22.9M（+13.3M）—— 这是 inlining 决策漂移，
   不是逻辑改动，固定住它避免后续再次漂移。 */
static inline __attribute__((always_inline)) PaHeap* pa_heap(void) {
    // 0.881（实验）：PYADAMAS_HEAP_PER_M=1 时按 TLS pa_cur_m 索引（每 M 一份 GC 记账）。
    // 默认 0 = 单实例，行为与 0.880 完全一致；隔离模式语料用于验证。
    static int per_m = -1;
    if (per_m < 0) {
        const char* pm = getenv("PYADAMAS_HEAP_PER_M");
        // 0.885：M>1 时默认 per-M（堆链 + GC 记账 + 跨 M 路由已落地）；
        // 单线程程序（M<=1）保持单实例，热路径与 0.880 之前一致（性能不回退）。
        // PYADAMAS_HEAP_PER_M=0 强制单实例，=1 强制 per-M。
        int vt_m = 1;
        const char* ms = getenv("PYADAMAS_VT_M");
        if (ms) { vt_m = atoi(ms); if (vt_m < 1) vt_m = 1; }
        if (pm && pm[0] == '0') per_m = 0;
        else if (pm && pm[0] == '1') per_m = 1;
        else per_m = (vt_m > 1) ? 1 : 0;
    }
    PaHeap* h = !per_m ? &g_heaps[0] : &g_heaps[(pa_cur_m < 0 || pa_cur_m >= 16) ? 0 : pa_cur_m];
    // 0.951：惰性填默认阈值（数组本身零初值以落 .bss，见 g_heaps 的说明）。
    // 合法的阈值恒 > 0，所以 `== 0` 就是「还没初始化」。每个 M 只走一次。
    if (__builtin_expect(h->young_threshold == 0, 0)) {
        h->young_threshold = PYADAMAS_GC_THRESHOLD;
        h->major_threshold = 4 * PYADAMAS_GC_THRESHOLD;
    }
    return h;
}

/* 0.884：per-M 模式缓存（跨 M 路由只在该模式下启用；默认单堆 = 永远同 M）。 */
static int pa_heap_per_m_fast;

static inline PaHeap* pa_heap_at(int m) {
    if (m < 0 || m >= 16) m = 0;
    return &g_heaps[m];
}

/* 0.902：pad 里编码「归属 M」。共享对象用 0xF000|owner_m 表示（低 4 位 = 分配它的 M）。
   旧实现把共享对象 pad 直接写成 0xFFFF，丢掉了 owner M —— 但 GC 堆链/young_buf/索引
   都是**按分配 M 分离**的：M>1 并发下共享对象的最后一个引用可能落在任意 M，旧代码对
   共享对象跳过跨 M 路由、就地 unlink，于是摘错堆链/清错索引（释放当一个 M 的堆链头
   时会把该 M 的 heap_head 留成悬垂指针），退出期表现为 free(): invalid size/pointer。
   现在所有对象都保留 owner M：最后一个引用落在非 owner M 时统一路由回 owner 的延迟
   释放队列，由 owner 在正常上下文里 unlink/free。 */
#define PA_PAD_SHARED_BASE 0xF000u
static inline int pa_rc_is_shared(const PyAdamasRc* h) {
    return h->pad >= PA_PAD_SHARED_BASE;
}
static inline int pa_rc_owner_m(const PyAdamasRc* h) {
    return (h->pad >= PA_PAD_SHARED_BASE) ? (int)(h->pad & 0x000Fu) : (int)h->pad;
}

/* 把「最后一个引用已被外部 M 释放」的对象挂到 owner 的延迟释放队列。 */
int pa_heap_per_m_mode(void) {
    if (pa_heap_per_m_fast) return 1;
    /* 0.900：vt_ensure 可能早于 gc_init；未初始化时按 env 现算，避免并发模式判定不生效。 */
    const char* pm = getenv("PYADAMAS_HEAP_PER_M");
    if (pm && pm[0] == '0') return 0;
    if (pm && pm[0] == '1') return 1;
    int vt_m = 1;
    const char* ms = getenv("PYADAMAS_VT_M");
    if (ms) { vt_m = atoi(ms); if (vt_m < 1) vt_m = 1; }
    return vt_m > 1;
}

/* The atomic head is only an empty-queue hint outside the lock. Producers
   may append to a published block; only a detached chain can be consumed. */
static inline PaPendingBatch* pending_head(PaHeap* hp) {
    return __atomic_load_n(&hp->pend_head, __ATOMIC_ACQUIRE);
}

static inline void pending_lock(PaHeap* hp) {
#if !defined(_WIN32)
    pthread_mutex_lock(&hp->pend_lock);
#else
    while (__atomic_exchange_n(&hp->pend_lock, 1, __ATOMIC_ACQUIRE) != 0) {
        __builtin_ia32_pause();
    }
#endif
}

static inline void pending_unlock(PaHeap* hp) {
#if !defined(_WIN32)
    pthread_mutex_unlock(&hp->pend_lock);
#else
    __atomic_store_n(&hp->pend_lock, 0, __ATOMIC_RELEASE);
#endif
}

static void pa_heap_route_free(PyAdamasRc* h) {
    PaHeap* hp = pa_heap_at(pa_rc_owner_m(h));
    if (getenv("PYADAMAS_DEBUG_ROUTE"))
        fprintf(stderr, "[route] obj owner=%lld cur=%lld\n", (long long)h->pad, (long long)pa_cur_m);
    pending_lock(hp);
    PaPendingBatch* b = hp->pend_tail;
    if (!b || b->len == PA_PENDING_SLOTS) {
        PaPendingBatch* next = malloc(sizeof(*next));
        if (!next) {
            pending_unlock(hp);
            panic_c("out of memory routing a cross-M release");
            return;
        }
        next->len = 0;
        next->next = NULL;
        if (b) b->next = next;
        hp->pend_tail = b = next;
    }
    b->items[b->len++] = h;
    if (!pending_head(hp)) __atomic_store_n(&hp->pend_head, b, __ATOMIC_RELEASE);
    pending_unlock(hp);
}

/* Single consumer on the owner M. Never call a destructor under pend_lock:
   it can allocate or publish more releases, including to an earlier M. */
static int pa_heap_drain_pending(PaHeap* hp) {
    if (hp->pend_draining) return 0;
    pending_lock(hp);
    PaPendingBatch* b = pending_head(hp);
    __atomic_store_n(&hp->pend_head, NULL, __ATOMIC_RELEASE);
    hp->pend_tail = NULL;
    pending_unlock(hp);
    if (!b) return 0;
    hp->pend_draining = 1;
    size_t count = 0;
    while (b) {
        PaPendingBatch* next = b->next;
        for (size_t i = 0; i < b->len; ++i) pa_rc_dec(b->items[i] + 1);
        count += b->len;
        free(b);
        b = next;
    }
    hp->pend_draining = 0;
    if (getenv("PYADAMAS_DEBUG_ROUTE"))
        fprintf(stderr, "[route] drain M=%lld n=%zu\n", (long long)pa_cur_m, count);
    return 1;
}

/* Shutdown only, with all workers quiescent. Cascading destruction can
   route work back to an owner already visited in the current pass. */
void pa_heap_drain_all(void) {
    if (!pa_heap_per_m_fast) return;
    int64_t saved = pa_cur_m;
    int progress;
    do {
        progress = 0;
        for (int m = 0; m < 16; ++m) {
            PaHeap* hp = pa_heap_at(m);
            if (!pending_head(hp)) continue;
            pa_cur_m = m;
            progress |= pa_heap_drain_pending(hp);
        }
    } while (progress);
    pa_cur_m = saved;
}

#define young_buf (pa_heap()->young_buf)
#define young_len (pa_heap()->young_len)
#define young_cap (pa_heap()->young_cap)
#define old_bytes (pa_heap()->old_bytes)
#define gc_mark_sweep (pa_heap()->gc_mark_sweep)
#define alloc_since_major (pa_heap()->alloc_since_major)
#define alloc_since_gc (pa_heap()->alloc_since_gc)
#define young_threshold (pa_heap()->young_threshold)
#define major_threshold (pa_heap()->major_threshold)
#define gc_zero_free_streak (pa_heap()->gc_zero_free_streak)
#define gc_incr_state (pa_heap()->gc_incr_state)
#define gc_incr_sweep_pos (pa_heap()->gc_incr_sweep_pos)
#define gc_incr_remaining (pa_heap()->gc_incr_remaining)
#define heap_head (pa_heap()->heap_head)
#define gc_work_buf (pa_heap()->gc_work_buf)
#define gc_work_buf_cap (pa_heap()->gc_work_buf_cap)
/* 0.888：共享对象表（P2 第 22 步）。channel/vthread 句柄等跨 M 对象放这里，
   任意 M 都能通过「先本 M 后共享」的双层查询看到（详见 rc_index_*）。
   0.902：共享对象的判定/归属 M 见 pa_rc_is_shared/pa_rc_owner_m（pad 高位段编码）。 */
static struct PyAdamasLeafPage* g_shared_leaf_page_tab[LEAF_BUCKETS];
static struct RcPageEnt* g_shared_rc_page_tab;
static size_t g_shared_rc_page_cap;
static size_t g_shared_rc_page_fill;
static size_t g_shared_rc_page_live;
/* 索引内部操作时临时选择的表：0=本 M，1=共享。 */
/* 0.891：M>1 并发模式下多个 M 并发访问索引，表选择上下文必须是线程局部的。 */
static _Thread_local int idx_ctx_shared;

/* 0.891：共享索引在 M>1 并发模式下会被多个 M 并发 put/has（channel/句柄），用一把
   全局互斥保护（只覆盖共享表操作；per-M 表只有 owner 自己访问，无需锁）。 */
#if defined(_WIN32)
static SRWLOCK g_shared_idx_lock = SRWLOCK_INIT;
#else
#include <pthread.h>
static pthread_mutex_t g_shared_idx_lock = PTHREAD_MUTEX_INITIALIZER;
#endif
static inline void shared_idx_lock(void) {
#if defined(_WIN32)
    if (pa_mt_concurrent_mode()) AcquireSRWLockExclusive(&g_shared_idx_lock);
#else
    if (pa_mt_concurrent_mode()) pthread_mutex_lock(&g_shared_idx_lock);
#endif
}
static inline void shared_idx_unlock(void) {
#if defined(_WIN32)
    if (pa_mt_concurrent_mode()) ReleaseSRWLockExclusive(&g_shared_idx_lock);
#else
    if (pa_mt_concurrent_mode()) pthread_mutex_unlock(&g_shared_idx_lock);
#endif
}

#define leaf_page_tab (*(idx_ctx_shared ? &g_shared_leaf_page_tab : &pa_heap()->leaf_page_tab))
#define rc_page_tab (*(idx_ctx_shared ? &g_shared_rc_page_tab : &pa_heap()->rc_page_tab))
#define rc_page_cap (*(idx_ctx_shared ? &g_shared_rc_page_cap : &pa_heap()->rc_page_cap))
#define rc_page_fill (*(idx_ctx_shared ? &g_shared_rc_page_fill : &pa_heap()->rc_page_fill))
#define rc_page_live (*(idx_ctx_shared ? &g_shared_rc_page_live : &pa_heap()->rc_page_live))
/* 0.885b 实验：页表/leaf 表按 M 分离（配合 0.884 跨 M 释放路由重测）。 */

/* 收集阶段：非 0 时 pa_rc_dec 只调整集合内对象的计数，不直接释放。 */
#define GC_PHASE_NONE 0
#define GC_PHASE_TRIAL 1
#define GC_PHASE_RESTORE 2
#define GC_PHASE_SWEEP 3
/* 增量标记期间：RC 的 dec 不能立即释放（标记队列可能还指向它），
   也不能像 TRIAL/RESTORE 那样只调计数 —— 统一登记到 gc_pend，
   本轮收尾时统一处理。 */
#define GC_PHASE_INCR_MARK 4
int pa_gc_phase_fast;   /* gc_phase 的公开别名，供内联 inc/dec 判断 */
#define gc_phase pa_gc_phase_fast
/* major 走经典标记-清扫，minor 走 trial-deletion。清扫时的子引用规则
   不同：标记-清扫只减可达子对象，trial 模式跳过集合内（已减过）、
   收集集合外的边。 */
/* gc_mark_sweep 在 PaHeap 里（0.880）。 */

/* minor 按新生代分配量触发；major 按「上次 major 以来」的分配量触发，
   阈值随老生代存活字节增长（和旧的全堆扫描同一个摊还口径）。 */
/* alloc_since_major 在 PaHeap 里（0.880）。 */
/* young_threshold 在 PaHeap 里（0.880，初值见 pa_heap_init）。 */
/* major_threshold 在 PaHeap 里（0.880）。 */
/* 连续「major 零回收」的次数，用于退避（见 gc_collect 收尾）。 */
/* gc_zero_free_streak 在 PaHeap 里（0.880）。 */

/* 每个分配点推进多少个对象的标记。Go 用「扫描字节数」算预算，
   这里简化成对象数 —— 我们的对象大小分布比 Go 集中（字符串/列表为主）。 */
/* 标记预算：每次分配点推进多少个对象的标记。 */
#define GC_MARK_BUDGET 64
/* 清扫预算：清扫比标记便宜（只是 free + 跑 dtor），可以批量更大。
 *
 * 本地化优化：Go 的 sweep 是后台 goroutine 持续做的，我们挂在分配点上，
 * 每次调用的固定开销（函数调用 + 状态判断）占比更高。实测 64 太小 ——
 * 每次分配都进一次 gc_incr_step，吞吐掉 5ms。调到 512 后固定开销摊薄。 */
#define GC_SWEEP_BUDGET 512
/* 增量阶段两次推进之间隔多少次分配。
 *
 * 本地化优化（Go 没有对应物）：Go 的后台 worker 是独立 goroutine，推进
 * 与分配完全解耦；我们挂在分配点上，每次分配都判断一次状态有固定开销。
 * 加一层倒计数器，把「每次分配一次调用」摊成「每 N 次一次」。
 *
 * 取 16：清扫预算 512 个对象 / 16 次分配 ≈ 每次分配摊 32 个对象的清扫量，
 * 单次停顿仍在亚毫秒级，但函数调用次数降到 1/16。 */
#define GC_INCR_STRIDE 16
/* 集合小于这个规模时同步清扫（不分片）。见 gc_collect 里的说明。 */
#define GC_INCR_MIN_SET 20000

/* 增量标记的状态：0 = 空闲，1 = 标记中，2 = 清扫中。 */
/* gc_incr_state 在 PaHeap 里（0.880）。 */
/* 默认同步标记、大集合分片清扫；增量标记时分片标记，结束后同步清扫。 */
static int gc_incr_mark_on;
int pa_gc_incr_mark_fast;
/* 只累计各次实际推进的耗时，不把两次分配点之间的程序时间算入 GC。 */
static __thread double gc_incr_ms, gc_major_ms;
static __thread size_t gc_major_size;
static __thread int64_t gc_major_freed;
static __thread int64_t gc_incr_calls, gc_incr_objs;
static double gc_now_ms(void);
static void gc_incr_finish(void);
/* **0.705: defer frees of secondary buffers during marking (B plan, no lock).** */
#define GC_DEFER_CAP 4096
static __thread void* gc_defer_buf[GC_DEFER_CAP];
static __thread size_t gc_defer_len;

int pa_gc_mark_active(void) { return gc_incr_state == 1; }

void pa_gc_defer_free(void* q) {
    if (!q) return;
    if (gc_defer_len < GC_DEFER_CAP) { gc_defer_buf[gc_defer_len++] = q; return; }
    free(q);
}

static void gc_defer_flush(void) {
    for (size_t i = 0; i < gc_defer_len; ++i) free(gc_defer_buf[i]);
    gc_defer_len = 0;
}

static void gc_incr_step(void);
static void gc_free_body(PyAdamasRc* h);
static void gc_alloc_black(PyAdamasRc* h);
static void rc_leaf_free(PyAdamasRc* h, void* p);

static void gc_collect(int major);
static void gc_pend_add(int64_t v);
void gc_mark(uintptr_t v);   /* 删除屏障 shade 用（定义在本文件后段） */

static void young_add(PyAdamasRc* h) {
    if (young_len == young_cap) {
        size_t ncap = young_cap ? young_cap * 2 : 1024;
        PyAdamasRc** ns = (PyAdamasRc**)realloc(young_buf, sizeof(PyAdamasRc*) * ncap);
        if (!ns) panic_c("out of memory");
        young_buf = ns;
        young_cap = ncap;
    }
    /* 0.695：young 代下标独立成 u32 字段（原先挤在 marked 高位）。 */
    h->young_idx = (uint32_t)young_len;
    h->marked = (uint8_t)PYADAMAS_RC_YOUNG;
    young_buf[young_len++] = h;
}

static void young_del(PyAdamasRc* h) {
    size_t i = (size_t)h->young_idx;
    if (i >= young_len || young_buf[i] != h) return;
    size_t last = --young_len;
    if (i != last) {
        PyAdamasRc* m = young_buf[last];
        young_buf[i] = m;
        m->young_idx = (uint32_t)i;
    }
    h->marked = 0;
}

/* 收集期间的子引用处理：
   - trial：集合内对象 rc--（试探性减计数）；
   - restore：集合内对象 rc++（把存活对象的出边加回去）；
   - sweep：集合内对象已经减过，跳过；集合外（老对象）的边攒进 pending，
     回合结束后按正常 RC 释放，避免清扫中重入释放。
   永生字面量在入口就跳过了；exact 模式下的叶子不在集合里，清扫时按
   普通引用释放。 */
// 0.680：字符串释放要走池（清码点索引），gc_phase_dec 在它定义之前就要用。
static void str_pool_put(PyAdamasRc* h);

static void gc_phase_dec(PyAdamasRc* h, void* p) {
    if (gc_phase == GC_PHASE_TRIAL) {
        if (h->marked & PYADAMAS_RC_YOUNG) h->rc--;
        return;
    }
    if (gc_phase == GC_PHASE_RESTORE) {
        if (h->marked & PYADAMAS_RC_YOUNG) h->rc++;
        return;
    }
    if (gc_phase == GC_PHASE_INCR_MARK) {
        if (gc_incr_mark_on) {
            /* **Yuasa 删除屏障（shade-on-delete）**——GC 阶段1 核心。
               标记期 mutator 的 RC 把对象最后一个引用删掉（rc 归零）时：
               不能立即 free（标记队列/快照可能还指向它 → 13_gc UAF），
               也不能只延后 free 而不标灰（白色对象会被清扫误收，且与
               gc_pend 收尾二次释放 → 174 漏 21KB）。协议：
                 1. rc>1 的 dec 正常减计数（对象仍活，无需屏障）；
                 2. rc==1 的归零 dec：shade（标灰入 gc_work，标记器会扫到
                    它并保住其子树），置 DEFER 位防重复入队，登记 gc_pend，
                    **rc 保持 1 保活**到本轮标记排空 + gc_incr_finish 收尾。
               收尾时 gc_phase 已复位，pa_rc_dec 把 rc 1→0 正常释放（跑 dtor
               级联）。shade 用 gc_mark：集合内对象标灰入队；新对象不在快照
               查表落空（no-op），靠 DEFER+pend 收尾释放，不被清扫（不在 set）。
               归零对象必无环（环会保 rc>=1），故 shade 的子树与活对象共享时
               由标记器保住，收尾 dtor 再正常 dec —— 不会误收活对象。 */
            if (h->rc > 1) { h->rc--; return; }
            if (!(h->marked & PYADAMAS_RC_DEFER)) {
                h->marked |= PYADAMAS_RC_DEFER;
                gc_mark((uintptr_t)p);
                gc_pend_add((int64_t)(uintptr_t)p);
            }
            return;   /* rc 保持 1，保活到收尾 */
        }
        // legacy（flag-off）：标记期间对象归零统一登记待释放，本轮收尾处理。
        // 不区分新老对象 —— 新对象也会进 gc_pend，而 gc_incr_finish 里
        // gc_phase 已复位，pa_rc_dec 会走正常释放路径。
        gc_pend_add((int64_t)(uintptr_t)p);
        return;
    }
    if (h->marked & PYADAMAS_RC_UNTRACKED) {
        if (h->rc > 0 && --h->rc == 0) {
            if (__builtin_expect(pa_weak_hook != NULL, 0)) pa_weak_hook(p);
            rc_index_del(h);
            if (h->kind == PYADAMAS_RC_STR) str_pool_put(h);
            else PA_DBG_FREE(h);
        }
        return;
    }
    // 索引叶子：不在本轮集合里，trial/restore 不会碰它（marked 没有
    // YOUNG 位）；清扫阶段容器交出引用时按普通 RC 就地归零释放 ——
    // 与 exact-RC 的 untracked 叶子同一套论证，只是还要维护索引成员资格、
    // 走 freelist 回收（str_pool）。
    if (h->marked & PYADAMAS_RC_LEAF) {
        if (h->rc > 0 && --h->rc == 0) rc_leaf_free(h, p);
        return;
    }
    if (gc_mark_sweep) {
        if ((h->marked & PYADAMAS_RC_MARK) && h->rc > 0) h->rc--;
        return;
    }
    if (h->marked & PYADAMAS_RC_YOUNG) return;
    gc_pend_add((int64_t)(uintptr_t)p);
}

/* 存活堆索引只服务 unknown 值的保守 retain/dec（值可能是整数，必须先
   确认是堆指针）。整程序没有任何 unknown 时，入口会调用
   pa_disable_unknown_index 关掉它，省掉每个堆对象的插入/删除。
   0.303：非 static —— rt_internal.h 的共享探针快路要读它判断是否
   exact-RC 模式（常规模式 rc_index_has 命中即返回，省一层函数调用）。 */
int rc_index_off;

/* weakref 释放钩子：NULL 时零开销；pa_weakref_enable() 安装。 */
void (*pa_weak_hook)(void*);
/* **只读模式**：索引维护关闭，但查询仍然工作（返回「不知道」）。
 *
 * 用途见 docs/archive/roadmap.md 的方案 C：编译器能证明一个模块从不做「反查这个字
 * 是不是堆对象」的操作时（纯同步容器代码、没有生成器/协程/异常类/unknown
 * 槽），索引的插入和删除是纯开销 —— 实测 bench_rc_gen 里占 22ms（102 → 80）。
 *
 * 与 rc_index_off 的区别：rc_index_off 是「索引不存在」，所有查询都失败；
 * rc_index_readonly 是「索引不更新」，查询也返回失败，但语义上调用方应该
 * 已经知道不会有依赖索引的代码路径（由编译器保证）。 */
static int rc_index_readonly;

/* exact-RC 模式（= 索引关闭）下，字符串这类叶子对象不进 GC 堆链：
   RC 是精确的，不可达字符串在 rc 归零时就释放了，GC 永远不需要看到
   它们；而它们又不可能成环。标记没进链的对象用 marked=2 区分，
   清扫垃圾容器时对这类子对象直接走正常 RC 释放。 */
static int gc_untracked_leaves;

/*（bt2）：**堆里是否出现过「不可跟踪叶子」的 sticky 标志**。
 *
 * 退出清扫 pa_gc_shutdown 的 release 阶段，目的是把 tracked 对象引用的
 * untracked/leaf 子对象（运行时字符串、float 盒、kind0 元组、leaf 容器、
 * 无 dtor 的叶子实例…）按 RC 释放；对**全 tracked 出边**，sweep 相位里
 * gc_phase_dec 只检查 MARK 位就返回，整段是纯空转。
 *
 * 这里只记「是否曾经出现过 rc 非永生的 untracked/leaf 对象」（单调，不清零）：
 *   - 0 → 整堆只有 tracked 对象，release 阶段可整段跳过（链上对象由下面的
 *     fast-exit 循环统一释放，语义不变）；
 *   - 1 → 完全走原路径，行为与改动前逐条一致。
 * 永生静态字面量不计入（dec 本来就不碰它们），所以纯数字/类程序不会因为
 * 模块里有字符串字面量而失效。任何漏记只会让标志偏大 → 回落原路径，安全。 */
static int gc_untracked_seen;

/*（bt2）：本轮三项运行期快路径的总开关（PYADAMAS_RC_FASTPATH，默认开）。
 * =0 时三项全部退回改动前行为（逐条同语义，只为回退/排障）：
 *   1. rc_index_put_hot 的同页 put 缓存（回落通用 rc_index_put）；
 *   2. rc_link/rc_unlink 的单线程 GC 记账计数器普通读写（回落原子）；
 *   3. pa_gc_shutdown 在「从未出现非永生叶子」时跳过 release 段。
 * 由 pa_rc_stats_init 解析一次；产物不变（运行期环境变量，n-a 缓存键）。 */
static int rc_fastpath_on = 1;

/* **索引叶子模式**（PYADAMAS_RC_LEAF，0.321）：索引维护开启时（非
   exact-RC），str/bytes 也不进 GC 记账，只在索引里留成员资格。
   PYADAMAS_GC_CONSERVATIVE=1 时关掉，回到旧的「字符串全跟踪」口径，
   作为行为对照 / 排障回退。入口 pa_gc_init 里一次性设定。 */
static int gc_leaf_mode;

/* RC/GC 统计：PYADAMAS_RC_STATS=1 时在退出时打印。
   统计本身只是一个可预测的全局分支，不改变所有权语义。 */
int pa_rc_stats_on_fast;   /* rc_stats_on 的公开别名（内联快路径要读） */
#define rc_stats_on pa_rc_stats_on_fast
static __thread int64_t stat_rc_inc;
static __thread int64_t stat_rc_inc_unknown;
static __thread int64_t stat_rc_dec;
static __thread int64_t stat_rc_dec_unknown;
static __thread int64_t stat_rc_temp;
static __thread int64_t stat_rc_cleanup;
static __thread int64_t stat_rc_free;
static __thread int64_t stat_gc_runs;
static __thread int64_t stat_gc_minor;
static __thread int64_t stat_gc_major;
static __thread int64_t stat_gc_freed;
static __thread int64_t stat_gc_live;
static __thread int64_t stat_take_calls;
static __thread int64_t stat_take_steps;

/* ── GC 诊断（PYADAMAS_GC_STATS=1）与收窄回退（PYADAMAS_GC_CONSERVATIVE=1）
   ─────────────────────────────────────────────────────────────────
   两个开关都只在入口 pa_gc_init 里各读一次环境变量、缓存成全局 int；
   之后只在 GC 路径上判断，分配 / RC 热路径一个字节都不多读。
   诊断统计关闭时 GC 走原来的单遍扫描路径，行为与加统计前完全一致。 */
static int gc_stats_on;
static int gc_conservative;
/* 0.876：统一 GC 策略（RC+分代+增量 的可组合开关）。默认 rc+gen。
   PYADAMAS_GC_STRATEGY=rc|rc+gen|rc+gen+incr|rc+gen+incr+thread|off；
   单个旧开关（GC_INCR_MARK/GC_THREAD/GC_DISABLE）仍然优先。 */
static const char* gc_strategy_name = "rc+gen";
static int gc_off_req;
static int gc_thread_req;
/* 统计模式的保守根阶段：非 0 时 gc_mark/gc_mark_direct 会给「首次由
   保守根发现」的对象打上 PYADAMAS_RC_CONS 并计入本轮保留量。 */
static __thread int gc_cons_phase;
static __thread int gc_cons_src;  /* 0 = 临时区 / 1 = unknown 槽 / 2 = 寄存器 */
static __thread int64_t gc_cons_objs[3];
static __thread int64_t gc_cons_bytes[3];
/* 本轮根扫描分解（gc_stats_roots 填）。 */
static __thread int64_t gc_stat_frames;
static __thread int64_t gc_stat_slots;
static __thread int64_t gc_stat_temp_words_full;
static __thread int64_t gc_stat_temp_words_scanned;
static __thread int64_t gc_stat_reg_words;
/* 全程累计。 */
static __thread int64_t gc_stat_runs;
static __thread int64_t gc_stat_minor;
static __thread int64_t gc_stat_major;
static __thread double gc_stat_total_ms;
static __thread double gc_stat_max_ms;
static __thread int64_t gc_stat_cons_objs_total[3];
static __thread int64_t gc_stat_cons_bytes_total[3];

/* 记录「只由保守根发现」的对象：同一个对象只记一次（CONS 位）。
   字节数按负载 + 隐藏头算，和 GC 自己的记账口径一致。 */
static void gc_cons_note(PyAdamasRc* h) {
    if (h->marked & PYADAMAS_RC_CONS) return;
    h->marked |= PYADAMAS_RC_CONS;
    gc_cons_objs[gc_cons_src] += 1;
    gc_cons_bytes[gc_cons_src] += h->size + PYADAMAS_RC_HDR;
}

/* 本轮根扫描分解 + 位图收窄量。只在统计模式调用：O(帧数 + 位图字数)。 */
static void gc_stats_roots(int with_regs) {
    gc_stat_frames = 0;
    gc_stat_slots = 0;
    gc_stat_temp_words_full = 0;
    gc_stat_temp_words_scanned = 0;
    for (PyAdamasFrame* f = pa_frame_top; f; f = f->prev) {
        gc_stat_frames++;
        gc_stat_slots += f->n;
        if (f->scan_words <= 0 || !f->scan_base) continue;
        gc_stat_temp_words_full += f->scan_words;
        if (f->scan_mask && !gc_conservative) {
            int64_t n = 0;
            for (int64_t w = 0; w < f->scan_words; ++w)
                n += (int64_t)((f->scan_mask[w >> 6] >> (w & 63)) & 1);
            gc_stat_temp_words_scanned += n;
        } else {
            gc_stat_temp_words_scanned += f->scan_words;
        }
    }
    // jmp_buf 按机器字整段扫，字数固定；用 / 8 避免 sizeof 数组除法的告警。
    gc_stat_reg_words = with_regs ? (int64_t)(sizeof(jmp_buf) / 8) : 0;
}

/* 每回合一行诊断：规模、耗时、存活量、根扫描分解、误报保留量。 */
static void gc_stats_report(int major, size_t n_set, int64_t freed, double ms) {
    gc_stat_runs++;
    if (major) gc_stat_major++;
    else gc_stat_minor++;
    gc_stat_total_ms += ms;
    if (ms > gc_stat_max_ms) gc_stat_max_ms = ms;
    int64_t cons_objs = 0, cons_bytes = 0;
    for (int i = 0; i < 3; ++i) {
        cons_objs += gc_cons_objs[i];
        cons_bytes += gc_cons_bytes[i];
        gc_stat_cons_objs_total[i] += gc_cons_objs[i];
        gc_stat_cons_bytes_total[i] += gc_cons_bytes[i];
    }
    fprintf(stderr,
            "[gcstats] #%lld %s %.3fms set=%zu freed=%lld live_objs=%zu "
            "live_bytes=%lld\n",
            (long long)gc_stat_runs, major ? "major" : "minor", ms, n_set,
            (long long)freed, gc_tracked_count, (long long)old_bytes);
    fprintf(stderr,
            "[gcstats]   roots frames=%lld slots=%lld temp_words=%lld/%lld "
            "reg_words=%lld mask=%s\n",
            (long long)gc_stat_frames, (long long)gc_stat_slots,
            (long long)gc_stat_temp_words_scanned,
            (long long)gc_stat_temp_words_full, (long long)gc_stat_reg_words,
            gc_conservative ? "off(conservative)"
                            : ((gc_stat_temp_words_full > gc_stat_temp_words_scanned)
                                   ? "on" : "none"));
    fprintf(stderr,
            "[gcstats]   cons_kept %lld objs / %lld bytes "
            "(temp=%lld/%lld slot=%lld/%lld reg=%lld/%lld)\n",
            (long long)cons_objs, (long long)cons_bytes,
            (long long)gc_cons_objs[0], (long long)gc_cons_bytes[0],
            (long long)gc_cons_objs[1], (long long)gc_cons_bytes[1],
            (long long)gc_cons_objs[2], (long long)gc_cons_bytes[2]);
}

/* 退出时打全程汇总。 */
static void gc_stats_dump(void) {
    fprintf(stderr,
            "[gcstats] strategy=%s total runs=%lld minor=%lld major=%lld total_ms=%.3f "
            "avg_ms=%.3f max_ms=%.3f\n",
            gc_strategy_name, (long long)gc_stat_runs, (long long)gc_stat_minor,
            (long long)gc_stat_major, gc_stat_total_ms,
            gc_stat_runs ? gc_stat_total_ms / (double)gc_stat_runs : 0.0,
            gc_stat_max_ms);
    fprintf(stderr,
            "[gcstats] cons_kept total=%lld objs / %lld bytes "
            "(temp=%lld/%lld slot=%lld/%lld reg=%lld/%lld)\n",
            (long long)(gc_stat_cons_objs_total[0] + gc_stat_cons_objs_total[1] +
                        gc_stat_cons_objs_total[2]),
            (long long)(gc_stat_cons_bytes_total[0] + gc_stat_cons_bytes_total[1] +
                        gc_stat_cons_bytes_total[2]),
            (long long)gc_stat_cons_objs_total[0],
            (long long)gc_stat_cons_bytes_total[0],
            (long long)gc_stat_cons_objs_total[1],
            (long long)gc_stat_cons_bytes_total[1],
            (long long)gc_stat_cons_objs_total[2],
            (long long)gc_stat_cons_bytes_total[2]);
    // incremental_ms 是 total_ms 的子集（分配方推进的标记和清扫）。
    fprintf(stderr, "[gcstats] incremental_ms=%.3f calls=%lld objs=%lld\n",
            gc_incr_ms, (long long)gc_incr_calls, (long long)gc_incr_objs);
}

static void rc_stats_dump(void) {
    fprintf(stderr,
            "[rc] inc=%lld inc_unknown=%lld dec=%lld dec_unknown=%lld temp=%lld "
            "cleanup=%lld free=%lld gc_runs=%lld gc_minor=%lld gc_major=%lld "
            "gc_freed=%lld gc_live=%lld take=%lld take_steps=%lld\n",
            (long long)stat_rc_inc, (long long)stat_rc_inc_unknown,
            (long long)stat_rc_dec,
            (long long)stat_rc_dec_unknown, (long long)stat_rc_temp,
            (long long)stat_rc_cleanup, (long long)stat_rc_free,
            (long long)stat_gc_runs, (long long)stat_gc_minor,
            (long long)stat_gc_major, (long long)stat_gc_freed,
            (long long)stat_gc_live, (long long)stat_take_calls,
            (long long)stat_take_steps);
}

/* 短字符串 freelist。split / capitalize / join 这类路径会高频产生
   几个字节的小字符串，每次都 malloc/free 会把内存分配变成热点。
   按 8 字节粒度分档（<=128 字节），每档最多缓存 64 块。复用时块容量
   一定 >= 请求大小（分配时向上取整到同一档），字符串仍按自己的 len 访问。 */
#define STR_POOL_MAX_SIZE 128
#define STR_POOL_CLASSES (STR_POOL_MAX_SIZE / 8)
/* 每档最多缓存多少个块。
 *
 * 原来统一 64。实测 `text.split()` 场景：每轮创建 160 个内联短串
 * （sizeof(PyAdamasStr)=32 字节，落在 class 3），池只能存 64 个 ——
 * 360021 次放入里 **232082 次（64%）溢出**直接 free。
 *
 * 这里按档位区分：小档（<= 40 字节，覆盖内联串和短堆串）给更大容量，
 * 大档保持 64（大对象缓存太多不值，内存代价高）。
 *
 * 内存代价：小档多缓存 (512-64) 个 × ~48 字节 ≈ 22KB/档，可接受。 */
#define STR_POOL_MAX_PER_CLASS 64
/* 小档（含内联字符串 32 字节）的容量上限。 */
#define STR_POOL_MAX_SMALL 512
/* 小档的上界字节数（含内联串的 32 + 短堆串的几十字节）。 */
#define STR_POOL_SMALL_LIMIT 40
static __thread PyAdamasRc* str_pool[STR_POOL_CLASSES];
static __thread int str_pool_count[STR_POOL_CLASSES];

static int str_pool_class(int64_t size) {
    if (size <= 0 || size > STR_POOL_MAX_SIZE) return -1;
    return (int)((size + 7) / 8) - 1;
}

static PA_DBG_UNUSED PyAdamasRc* str_pool_get(int64_t size) {
    int c = str_pool_class(size);
    if (c < 0 || !str_pool[c]) return NULL;
    PyAdamasRc* h = str_pool[c];
    str_pool[c] = h->next;
    str_pool_count[c]--;
    return h;
}

/* Leaf slots keep the public pointer and all codegen offsets intact.
   [characters incl. NUL, rounded to 16][RC suffix:16][str:32].
   The last 16 character bytes are the inactive next/prev union, never
   shared with a neighbour. young_idx is free because leaves never age. */
#define STR_SLAB_BYTES 32768u
/* One geometry per 16-byte class; 255-byte payloads still leave over
   a hundred independently reclaimable slots per 32 KiB page. */
#define STR_SLAB_CLASSES 16u
#define STR_SLOT_FIXED (sizeof(PyAdamasStr) + sizeof(PyAdamasRc) - offsetof(PyAdamasRc, rc))
_Static_assert(STR_SLOT_FIXED == 48, "compact string metadata");
typedef struct StrSlab {
    struct StrSlab *next, *prev;
    PyAdamasRc* recycled;
    void** indices;
    uint32_t used, live, slots, stride;
} StrSlab;
_Static_assert(sizeof(StrSlab) % 16 == 0, "slot alignment");
static __thread StrSlab* str_partial[STR_SLAB_CLASSES];
static int str_slab_on, str_views_on;
int pa_strvec_enabled;

#if defined(__SANITIZE_ADDRESS__)
#include <sanitizer/asan_interface.h>
#define SLAB_POISON(p,n) __asan_poison_memory_region((p),(n))
#define SLAB_RESTORE(p,n) __asan_unpoison_memory_region((p),(n))
#else
#define SLAB_POISON(p,n) ((void)0)
#define SLAB_RESTORE(p,n) ((void)0)
#endif

static inline StrSlab* str_slab_of(PyAdamasRc* h) {
    return (StrSlab*)((char*)h - h->young_idx);
}

/* Do not charge ASCII strings for an index pointer. Allocate the page
   side table only on a real Unicode index request, never on release. */
void** pa_str_slab_index(PyAdamasRc* h, int create) {
    StrSlab* page = str_slab_of(h);
    if (!page->indices && create) page->indices = calloc(page->slots, sizeof(void*));
    if (!page->indices) return NULL;
    return &page->indices[(h->young_idx - sizeof(*page)) / page->stride];
}

static inline void str_unlist(StrSlab** first, StrSlab* page) {
    if (page->prev) page->prev->next = page->next;
    else *first = page->next;
    if (page->next) page->next->prev = page->prev;
}

static inline void str_discard_page(StrSlab* page) {
    free(page->indices);
    SLAB_RESTORE(page, STR_SLAB_BYTES);
    free(page);
}

static inline __attribute__((always_inline)) PyAdamasRc* str_take_slot(unsigned c) {
    StrSlab** first = &str_partial[c];
    StrSlab* page = *first;
    if (__builtin_expect(!page, 0)) {
#if defined(__SANITIZE_ADDRESS__)
        page = calloc(1, STR_SLAB_BYTES);
#else
        page = malloc(STR_SLAB_BYTES);
#endif
        if (!page) panic_c("out of memory");
        unsigned stride = STR_SLOT_FIXED + 16 * (c+1);
        *page = (StrSlab){.stride=stride, .slots=(STR_SLAB_BYTES-sizeof(*page))/stride};
        SLAB_POISON(page+1, STR_SLAB_BYTES - sizeof(*page));
        *first = page;
    }
    PyAdamasRc* h = page->recycled;
    if (h) {
        SLAB_RESTORE((char*)h - c*16, page->stride);
        page->recycled = h->next;
    } else {
        unsigned off = sizeof(*page) + page->used++ * page->stride;
        SLAB_RESTORE((char*)page + off, page->stride);
        h = (PyAdamasRc*)((char*)page + off + 16*c);
        h->young_idx = off + 16*c;
        h->size = page->stride - sizeof(PyAdamasRc);
        h->kind = PYADAMAS_RC_STR;
    }
    if (++page->live == page->slots) str_unlist(first, page);
    return h;
}

static inline __attribute__((always_inline)) void str_return_slot(PyAdamasRc* h) {
    StrSlab* page = str_slab_of(h);
    unsigned c = (page->stride - STR_SLOT_FIXED)/16 - 1;
    StrSlab** first = &str_partial[c];
    if (__builtin_expect(page->live-- == page->slots, 0)) {
        page->prev = NULL;
        page->next = *first;
        if (*first) (*first)->prev = page;
        *first = page;
    }
    /* Drop empty pages immediately except the sole partially available page. */
    if (__builtin_expect(!page->live && (page->prev || page->next), 0)) {
        str_unlist(first, page);
        str_discard_page(page);
        return;
    }
    h->next = page->recycled;
    page->recycled = h;
    SLAB_POISON((char*)h - 16*c, page->stride);
}

static void str_slab_shutdown(void) {
    for (unsigned i=0; i<STR_SLAB_CLASSES; ++i) {
        StrSlab* page = str_partial[i];
        if (page && !page->live) {
            str_unlist(&str_partial[i], page);
            str_discard_page(page);
        }
    }
}

/* Only the storage selected at construction owns an optional index. */
static void str_cp_index_free(PyAdamasStr* s) {
    void** slot = pa_str_index_slot(s, 0);
    if (slot && *slot) {
        free(*slot);
        *slot = NULL;
    }
}

static void str_pool_put(PyAdamasRc* h) {
    /* Both index builders bypass byte-addressable strings. */
    PyAdamasStr* s = (PyAdamasStr*)(h + 1);
    if (s->pub != s->len) str_cp_index_free(s);
    if (h->marked & PYADAMAS_STR_SPECIAL) {
        if (!pa_str_is_view(h)) {
            str_return_slot(h);
            return;
        }
        PyAdamasStr* owner = *(PyAdamasStr**)(s + 1);
        pa_rc_dec(owner);
    }
    /* 调试版（canary/guard）不缓存：直接释放（canary 在这里校验）。 */
#ifdef PYADAMAS_ALLOC_DEBUG
    PA_DBG_FREE(h);
    return;
#endif
    int c = str_pool_class(h->size);
    int64_t cap = ((c + 1) * 8 <= STR_POOL_SMALL_LIMIT) ? STR_POOL_MAX_SMALL
                                                       : STR_POOL_MAX_PER_CLASS;
    if (c < 0 || str_pool_count[c] >= cap) {

        free(h);
        return;
    }
    h->next = str_pool[c];
    h->prev = NULL;
    str_pool[c] = h;
    str_pool_count[c]++;
}

/* ── SSO 叶子串专用分配/释放快路径 ────────────────────────────
   字符复用空闲链域，载荷大小恒为 sizeof(PyAdamasStr)。通用 rc_alloc_core
   对这类固定形状的分配要付「kind 分派 + GC 阈值记账 + per-M 路由 +
   诊断钩子」的一整套判断，而其中绝大多数对 exact-RC 叶子串是常量。

   门槛（任一不满足就回落通用路径，语义逐位相同）：
     * exact-RC 叶子模式（gc_untracked_leaves）且索引关闭（rc_index_off）：
       字符串不进索引/堆链、不驱动 GC 阈值，热路径只需 rc/pad/marked；
     * 单 M 堆（!pa_heap_per_m_fast）：跨 M 延迟释放队列的排空仍在通用路径；
     * 诊断全关（mstat_on==0 && pa_diag_rc_on==0）：-1（未初始化）也回落，
       让通用路径完成 getenv 初始化；统计开启时保持原有逐项记账。
   非 exact-RC / 索引开启 / 保守 GC / 诊断模式下走原路径，行为不变。 */
#define STR_SSO_OBJ_SIZE ((int64_t)sizeof(PyAdamasStr))
#define STR_SSO_CLASS ((int)((STR_SSO_OBJ_SIZE + 7) / 8) - 1)

/* 快路径模式缓存：入口序言（pa_static_strs_init，在所有用户代码之前）把
   所有前提一次性判好写进这个全局，热路径只剩一次 load + 可预测分支。
   0（默认，含「序言没跑过」）= 一律走通用路径，语义与改动前逐位相同。 */
int pa_str_sso_fast;

/* exact-RC 叶子模式的「通用小对象池化快路径」总开关（默认 = pa_str_sso_fast，
   * 额外受 PYADAMAS_STR_ALLOC_FAST=0 回退控制）。它把 SSO 串那套「门禁全常量假」
   * 的推理推广到：任意长度的小串（池档 <= STR_POOL_MAX_SIZE）与 8 槽内联小列表。
   * 0 = 这些对象一律走通用 rc_alloc_core/pa_rc_dec_slow（行为与改动前逐位相同）。 */
int pa_alloc_fast;

static inline int str_sso_fast_ok(void) {
#ifdef PYADAMAS_ALLOC_DEBUG
    /* 分配器调试版（canary/guard）的块布局与池不兼容：一律走通用路径。 */
    return 0;
#else
    return pa_str_sso_fast;
#endif
}

/* 一次性判定（pa_static_strs_init 调用）。条件与 str_sso_alloc_fast 的
   前提一一对应；任一为假就回通用路径。 */
void pa_str_fast_mode_init(void) {
#ifdef PYADAMAS_ALLOC_DEBUG
    pa_str_sso_fast = 0;
#else
    /* PYADAMAS_VT_STATS 的 mstat_on 原本由 rc_alloc_core 懒初始化；这里提前
       定死，保证快路径的「统计关闭」判断不依赖「是否发生过一次通用分配」。 */
    if (mstat_on < 0) mstat_on = getenv("PYADAMAS_VT_STATS") ? 1 : 0;
    const int diag_on = pa_diag_rc_init();
    /* rc_stats_on 也并进这一次性判定：它在 main 序言里（pa_rc_stats_init）
       早于本函数就固定下来，热路径的释放快判因此少一次全局读。 */
    pa_str_sso_fast = (gc_untracked_leaves && rc_index_off && !pa_heap_per_m_fast &&
                       mstat_on == 0 && diag_on == 0 && rc_stats_on == 0)
                          ? 1
                          : 0;
    pa_alloc_fast = pa_str_sso_fast;
    if (pa_alloc_fast) {
        const char* e = getenv("PYADAMAS_STR_ALLOC_FAST");
        if (e != NULL && e[0] == '0' && e[1] == '\0') pa_alloc_fast = 0;
    }
    const char* slabs = getenv("PYADAMAS_STR_SLAB");
    const char* views = getenv("PYADAMAS_STR_VIEWS");
    const char* fast = getenv("PYADAMAS_STR_ALLOC_FAST");
    int compact = gc_leaf_mode && !pa_heap_per_m_fast && !pa_rc_atomic_enabled &&
                  !mstat_on && !diag_on && !rc_stats_on && (!fast || strcmp(fast,"0"));
    str_slab_on = compact && (!slabs || strcmp(slabs,"0"));
    str_views_on = compact && (!views || strcmp(views,"0"));
    const char* packed = getenv("PYADAMAS_STR_VECTOR");
    pa_strvec_enabled = compact && pa_str_sso_fast && (!packed || strcmp(packed,"0"));
    const char* spans = getenv("PYADAMAS_TEXT_SPAN");
    const char* region = getenv("PYADAMAS_TEXT_REGION");
    const char* reuse = getenv("PYADAMAS_DICT_REUSE");
    pa_text_span_on = pa_strvec_enabled && (!spans || strcmp(spans,"0"));
    pa_region_on = pa_strvec_enabled && (!region || strcmp(region,"0"));
    pa_probe_reuse_on = pa_strvec_enabled && (!reuse || strcmp(reuse,"0"));
#endif
}

/* A bounded first tier amortizes very short lifetimes without pinning
   sparsely populated slabs in the ordinary free list. Once exhausted,
   misses go to compact pages; only standalone blocks enter str_pool. */
static __thread unsigned str_sso_budget = STR_POOL_MAX_SMALL;
static inline PyAdamasStr* str_sso_alloc_fast(void) {
    PyAdamasRc* h = str_pool_get(STR_SSO_OBJ_SIZE);
    if (__builtin_expect(!h, 0)) {
        if (str_slab_on) {
            if (!str_sso_budget) return NULL;
            str_sso_budget--;
        }
        h = (PyAdamasRc*)PA_DBG_MALLOC(STR_SSO_OBJ_SIZE);
        if (!h) panic_c("out of memory");
        h->size = (uint32_t)STR_SSO_OBJ_SIZE;
        h->kind = (uint8_t)PYADAMAS_RC_STR;
    }
    h->rc = 1;
    h->pad = (uint16_t)pa_cur_m;
    /* Unlinked: str_allocate fills str_inline, not a list of GC links. */
    h->marked = PYADAMAS_RC_UNTRACKED;
    gc_untracked_seen = 1;
    return (PyAdamasStr*)((char*)h + PYADAMAS_RC_HDR);
}

/* SSO leaf: fixed pool class; the first link becomes available again on release. */
static inline void str_sso_free_fast(PyAdamasRc* h) {
    if (__builtin_expect(str_pool_count[STR_SSO_CLASS] >= STR_POOL_MAX_SMALL, 0)) {
        PA_DBG_FREE(h);
        return;
    }
    h->next = str_pool[STR_SSO_CLASS];
    h->prev = NULL;
    str_pool[STR_SSO_CLASS] = h;
    str_pool_count[STR_SSO_CLASS]++;
}

/* SSO 之外的「小串池化分配」快路径。total = sizeof(PyAdamasStr) + len + 1，
   按 8 字节取整落 str_pool 档（与 rc_alloc_core 的 STR 分支完全一致），超出
   STR_POOL_MAX_SIZE 或快路径关闭时返回 NULL，调用方回落通用 rc_alloc。
   exact-RC 叶子模式下 rc_alloc_core 对这一档的全部门禁（GC 阈值记账 / 索引 /
   per-M 路由 / 诊断）都是常量假，头初始化与 str_sso_alloc_fast 同形。 */
PyAdamasStr* pa_str_alloc_pool_fast(int64_t total) {
    if (!pa_alloc_fast || total <= 0) return NULL;
    int64_t alloc_size = (total + 7) & ~(int64_t)7;
    if (alloc_size > STR_POOL_MAX_SIZE) return NULL;
    PyAdamasRc* h = str_pool_get(alloc_size);
    if (__builtin_expect(!h, 0)) {
        h = (PyAdamasRc*)PA_DBG_MALLOC(alloc_size);
        if (!h) panic_c("out of memory");
        h->size = (uint32_t)alloc_size;
        h->kind = (uint8_t)PYADAMAS_RC_STR;
    }
    h->rc = 1;
    h->pad = (uint16_t)pa_cur_m;
    /* The caller initializes the live str_index member. */
    h->marked = PYADAMAS_RC_UNTRACKED;
    gc_untracked_seen = 1;
    return (PyAdamasStr*)((char*)h + PYADAMAS_RC_HDR);
}

/* 列表结构体 freelist：PyAdamasList 固定 32 字节，单独一档。data 缓冲
   由 rt_list.c 的 list_buf_pool 管理。 */
#define LIST_POOL_MAX 64
static __thread PyAdamasRc* list_pool;
static __thread int list_pool_count;

/* ── dict 对象池 ───────────────────────────────────────────────
 *
 * `list_pool` 只收 `size == sizeof(PyAdamasList)` 的对象，而
 * `sizeof(PyAdamasDict) == 136` —— dict 从来不进池，每次创建都 malloc、
 * 每次销毁都 free。
 *
 * 实测 `bench_rc_literals`：每轮创建 1 list + 1 tuple + 1 dict，共 3 万次
 * 容器分配；其中 1 万次 dict 全部走 malloc/free。单开一个 dict 池。
 *
 * 容量取 256：dict 对象大（136 字节），缓存 256 个约 35KB，可接受；
 * 而热循环里同时存活的 dict 通常只有个位数。 */
#define DICT_POOL_MAX 256
/* 0.281：小 dict 的三块缓冲（entries/order/index）随头一起池化。
   rec_memo 每轮新建 memo dict：3 次 malloc + 增长 reindex + 销毁 free，
   malloc/free/reindex 合计占运行时 14%。缓冲保留后池命中零 malloc、
   零增长（缓冲已是上一世的高水位）。缓冲指针寄存在池节点里 ——
   payload 会被 rc_alloc_core 的 memset 清零，不能留在 payload；
   cap>64 / icap>128 的大 dict 缓冲直接 free 不保留，防池囤内存。 */
typedef struct {
    PyAdamasRc* h;
    PyAdamasDictEntry* entries;
    int32_t* order;
    int32_t* index;
    int32_t cap, icap;
} DictPoolNode;
static __thread DictPoolNode dict_pool[DICT_POOL_MAX];
static __thread int dict_pool_count;
static __thread DictPoolNode dict_last_got;

static PA_DBG_UNUSED PyAdamasRc* dict_pool_get(void) {
    if (!dict_pool_count) return NULL;
    DictPoolNode n = dict_pool[--dict_pool_count];
    dict_last_got = n;
    return n.h;
}

static void dict_pool_put(PyAdamasRc* h) {
#ifdef PYADAMAS_ALLOC_DEBUG
    /* 调试版不缓存 dict 缓冲：dtor（dict_destroy）不解二级缓冲，这里
       由 put 负责还掉，再释放头块（canary 在这里校验）。 */
    PyAdamasDict* dd = (PyAdamasDict*)(h + 1);
    free(dd->entries);
    free(dd->order);
    free(dd->index);
    PA_DBG_FREE(h);
    return;
#endif
    PyAdamasDict* d = (PyAdamasDict*)(h + 1);
    DictPoolNode n;
    n.h = h;
    if (d->entries && d->order && d->cap <= 64 && d->icap <= 128) {
        n.entries = d->entries;
        n.order = d->order;
        n.index = d->index;
        n.cap = (int32_t)d->cap;
        n.icap = (int32_t)d->icap;
    } else {
        free(d->entries);
        free(d->order);
        free(d->index);
        n.entries = NULL;
        n.order = NULL;
        n.index = NULL;
        n.cap = 0;
        n.icap = 0;
    }
    if (dict_pool_count >= DICT_POOL_MAX) {
        free(n.entries);
        free(n.order);
        free(n.index);
        free(h);
        return;
    }
    dict_pool[dict_pool_count++] = n;
}

static PA_DBG_UNUSED PyAdamasRc* list_pool_get(void) {
    PyAdamasRc* h = list_pool;
    if (h) {
        list_pool = h->next;
        list_pool_count--;
    }
    return h;
}

/* CPYFLOAT（8 字节 double payload）盒子池：unknown 域的动态 float 结果
   每算一次就要一个盒。盒子无出边、大小固定，回收时挂 freelist，复用
   时由 rc_alloc_core 重新 rc_link/rc_index_put（与 list/dict 池同款）。 */
#define FLOAT_BOX_POOL_MAX 1024
static __thread PyAdamasRc* float_box_pool;
static __thread int float_box_pool_count;

static PA_DBG_UNUSED PyAdamasRc* float_box_pool_get(void) {
    PyAdamasRc* h = float_box_pool;
    if (h) {
        float_box_pool = h->next;
        float_box_pool_count--;
    }
    return h;
}

static void float_box_pool_put(PyAdamasRc* h) {
#ifdef PYADAMAS_ALLOC_DEBUG
    PA_DBG_FREE(h);
    return;
#endif
    if (float_box_pool_count >= FLOAT_BOX_POOL_MAX) {
        free(h);
        return;
    }
    h->next = float_box_pool;
    h->prev = NULL;
    float_box_pool = h;
    float_box_pool_count++;
}

static void list_pool_put(PyAdamasRc* h) {
#ifdef PYADAMAS_ALLOC_DEBUG
    PA_DBG_FREE(h);
    return;
#endif
    if (list_pool_count >= LIST_POOL_MAX) {
        free(h);
        return;
    }
    h->next = list_pool;
    h->prev = NULL;
    list_pool = h;
    list_pool_count++;
}

/* 小列表合并分配 freelist：RC 头 + PyAdamasList + 8 元素内联缓冲一块
   （RC 头 32 + 48 + 64 = 144 字节；h->size 记 payload 112）。建表时一次
   池操作同时拿到头和缓冲，销毁时整块挂回（缓冲是否还内联由 list_destroy
   按指针判断）。增长过的列表缓冲已换外部块，但头块仍是 144 字节，照样挂回这里，
   下次复用时重新启用内联缓冲。
   0.301：上限 64 -> 512。sort_struct 每轮 500 个元组同时存活，旧上限
   64 让每轮 ~436 个头块走裸 malloc/free（perf：_int_malloc 9% 全在
   rc_alloc_core、_int_free 族 15% 全在 pa_rc_dec_heap_batch）——列表
   data 缓冲入池后它们才是 malloc 大头。512 覆盖 500 元素表，第二轮起
   头块零 malloc；512×144B≈72KB 缓存上限，shutdown 全部释放。 */
#define LIST_INLINE_POOL_MAX 512
/* 导出给生成代码：kind-0 元组分配内联快路径直接弹这个池（0.280）。
   不变量见 rc_alloc_core：池块的 dtor/release/kind/size 恒定。 */
PA_MT_TLS PyAdamasRc* pa_list_inline_pool;
PA_MT_TLS int pa_list_inline_pool_count;

static PA_DBG_UNUSED PyAdamasRc* list_inline_pool_get(void) {
    PyAdamasRc* h = pa_list_inline_pool;
    if (h) {
        pa_list_inline_pool = h->next;
        pa_list_inline_pool_count--;
    }
    return h;
}

/* 批量释放热路径（pa_rc_dec_heap_batch / 小元组整块释放）每元素都调，
   always_inline 掉 call/ret 与寄存器保存（实测 queue_sim 每程序 ~1.7M 次）。 */
static inline __attribute__((always_inline)) void list_inline_pool_put(PyAdamasRc* h) {
#ifdef PYADAMAS_ALLOC_DEBUG
    PA_DBG_FREE(h);
    return;
#endif
    if (pa_list_inline_pool_count >= LIST_INLINE_POOL_MAX) {
        free(h);
        return;
    }
    h->next = pa_list_inline_pool;
    h->prev = NULL;
    pa_list_inline_pool = h;
    pa_list_inline_pool_count++;
}

/* 8 槽内联块（kind 0/4 untracked 空列表）的分配快路径。
   与 rc_alloc_untracked_ex(sizeof(PyAdamasList), ..., LIST, INLINE_BYTES) 逐位
   同形：exact-RC 叶子模式下那条通用路径的 GC 阈值检查 / 索引登记 / 诊断/统计
   记账全是常量假。pa_alloc_fast==0 时调用方不走这里（回退通用分配）。
   只返回头 + 内联缓冲；载荷字段由调用方（rt_list.c 的 pa_list_new）填。 */
PyAdamasList* pa_list_inline8_alloc_fast(void) {
    PyAdamasRc* h = pa_list_inline_pool;
    if (h) {
        pa_list_inline_pool = h->next;
        pa_list_inline_pool_count--;
    } else {
        h = (PyAdamasRc*)PA_DBG_MALLOC((int64_t)sizeof(PyAdamasList) +
                                       PYADAMAS_LIST_INLINE_BYTES);
        if (!h) panic_c("out of memory");
        h->size = (uint32_t)((int64_t)sizeof(PyAdamasList) + PYADAMAS_LIST_INLINE_BYTES);
        h->kind = (uint8_t)PYADAMAS_RC_LIST;
    }
    h->rc = 1;
    h->pad = (uint16_t)pa_cur_m;
    h->prev = NULL;
    h->next = NULL;
    h->marked = PYADAMAS_RC_UNTRACKED;
    gc_untracked_seen = 1;
    PyAdamasList* l = (PyAdamasList*)((char*)h + PYADAMAS_RC_HDR);
    l->cap = PYADAMAS_LIST_INLINE_CAP;
    l->data = list_inline_at(l);
    return l;
}

/* 「干净内联整型元组」专用 freelist（不变量见 rt_internal.h 的
   PYADAMAS_RC_ITUPLE）。与 list_inline_pool 分开是**不变量**要求：本池只收
   marked 含 ITUPLE 的块，其载荷恒为干净形态（cap=8 / data 内联 / elem_kind=0 /
   无位图），于是 gen_tuple_inline 的 itup 分支弹块时只需重写 rc/len/元素。
  上限 512 与其它内联池一致（144B/块 ⇒ 72KB 封顶）。 */
#define TUPLE_ITUP_POOL_MAX PA_TUPLE_ITUP_POOL_MAX
PA_MT_TLS PyAdamasRc* pa_tuple_itup_pool;
PA_MT_TLS int pa_tuple_itup_pool_count;

static inline __attribute__((always_inline)) void tuple_itup_pool_put(PyAdamasRc* h) {
#ifdef PYADAMAS_ALLOC_DEBUG
    PA_DBG_FREE(h);
    return;
#endif
    if (pa_tuple_itup_pool_count >= TUPLE_ITUP_POOL_MAX) {
        free(h);
        return;
    }
    h->next = pa_tuple_itup_pool;
    /* 不再写 prev —— 本池的消费点（生成代码 gen_tuple_inline / shutdown）
       只读 h->next，prev 从未被读取；空闲块写它是每元组白付一条存储。 */
    pa_tuple_itup_pool = h;
    pa_tuple_itup_pool_count++;
}

/* 4 槽内联块（RC 头 32 + 48 + 32 = 112B；h->size = payload 80）的池：只服务
   「请求容量 1..4 的列表字面量」。
   与 8 槽池分开是**不变量**要求：rc_alloc_core 的池命中路径不重写
   h->size，同池块的 size 必须恒定（payload 80 vs 112）。上限同样 512。 */
static __thread PyAdamasRc* pa_list_inline4_pool;
static __thread int pa_list_inline4_pool_count;

static PA_DBG_UNUSED PyAdamasRc* list_inline4_pool_get(void) {
    PyAdamasRc* h = pa_list_inline4_pool;
    if (h) {
        pa_list_inline4_pool = h->next;
        pa_list_inline4_pool_count--;
    }
    return h;
}

static inline __attribute__((always_inline)) void list_inline4_pool_put(PyAdamasRc* h) {
#ifdef PYADAMAS_ALLOC_DEBUG
    PA_DBG_FREE(h);
    return;
#endif
    if (pa_list_inline4_pool_count >= LIST_INLINE_POOL_MAX) {
        free(h);
        return;
    }
    h->next = pa_list_inline4_pool;
    h->prev = NULL;
    pa_list_inline4_pool = h;
    pa_list_inline4_pool_count++;
}

/* ── 小类实例 slab 分配器────────────────────────────────────
 *
 * 背景：binary_trees 这类程序每轮分配 4095 个 24 字节类实例（vtable + 2
 * 字段），生命周期完全由 RC 决定。callgrind 逐指令定量：glibc malloc/free
 * 一对占该基准总指令的 23%（_int_malloc/_int_free 族 ~1.39M / 6.07M），
 * 而实例分配点形状固定 —— kind 恒 INSTANCE、dtor/release 不在 RC 头里
 * （类元数据，见 pa_rc_dtor_instance）、payload 恒 8 字节倍数。正是
 * freelist + slab 的最佳目标。
 *
 * 结构：按 payload 大小 8 字节分档（8..128，16 档）。每档一条 freelist；
 * freelist 空时一次 malloc 取 INST_SLAB_BLOCKS 个块、全部挂进本档 freelist。
 * 释放把块挂回本档。块在 slab 切出时写一次 h->size/h->kind（同档恒定），
 * 复用块带着上一世的正确值 —— 与其它池同一条不变量。
 *
 * 三条硬约束：
 *   1. **16 字节对齐**：rc_index 的页位图按 16 字节槽登记对象头，块 stride
 *      向上取整到 16（slab 基址来自 malloc，16 对齐；payload/头都派生自它）。
 *   2. **同档同 size/kind**：payload 大小必须 8 的倍数（类布局保证），
 *      不满足的分配点（防御）直接回落 malloc 路径。
 *   3. **调试/ASan 版关闭**：分配器调试版（canary/guard）的块布局与池不
 *      兼容；ASan 版关闭是为了保住「每对象独立 malloc 块」的堆溢出检测
 *      （池化后一个 slab 内相邻对象没有 redzone）。两处都用编译期开关，
 *      默认 rt.o 里池代码照常展开。
 *
 * 内存：slab 从 malloc 取、永不归还（与其它池一致），总量由**峰值存活块数**
 * 界定（每块只从 slab 切一次，释放回 freelist 复用），不是累计分配次数。
 *
 * 回退：PYADAMAS_INST_POOL=0（运行期环境变量，不改产物）。
 */
#if defined(PYADAMAS_ALLOC_DEBUG) || defined(__SANITIZE_ADDRESS__)
#define PA_INST_POOL_OFF 1
#else
#define PA_INST_POOL_OFF 0
#endif

#if !PA_INST_POOL_OFF
#define INST_POOL_MAX_SIZE 128
#define INST_POOL_CLASSES (INST_POOL_MAX_SIZE / 8)
#define INST_SLAB_BLOCKS 64

static __thread PyAdamasRc* inst_pool[INST_POOL_CLASSES];
/* 三态：-1 = 还没解析过环境变量（默认启用），0 = 关闭（回退 malloc），
   1 = 启用。**首次 refill 才 getenv**：不分配实例的程序（12 个基准里 11 个）
   一个指令都不付 —— 实测构造器里无条件 getenv 会给每个程序加 ~440 指令
   固定开销（12 基准 Ir 全体 +440 的来源）。 */
static int pa_inst_pool_on = -1;

/* 档 c 的块 stride：RC 头 + payload，16 字节向上取整（约束 1）。 */
static inline size_t inst_pool_stride(int c) {
    return ((size_t)(c + 1) * 8 + (size_t)PYADAMAS_RC_HDR + 15) & ~(size_t)15;
}

/* freelist 空：一次 malloc 取一整条 slab，全部挂进本档再弹一块。 */
static PyAdamasRc* inst_pool_refill(int c) {
    int on = pa_inst_pool_on;
    if (__builtin_expect(on < 0, 0)) {
        const char* e = getenv("PYADAMAS_INST_POOL");
        on = (e && e[0] == '0') ? 0 : 1;
        pa_inst_pool_on = on;
    }
    /* 关闭时返回 NULL，rc_alloc_core 回落 malloc 路径。这里复查局部变量而
       不是全局：M>1 时两个线程可能同时首次 refill，A 把全局改成 0 之后 B
       必须也看到关闭（否则 B 会拿到 slab 内部的块、释放时被 free 掉）。 */
    if (!on) return NULL;
    size_t stride = inst_pool_stride(c);
    char* slab = (char*)malloc(stride * INST_SLAB_BLOCKS);
    if (!slab) panic_c("out of memory");
    for (int i = 0; i < INST_SLAB_BLOCKS; ++i) {
        PyAdamasRc* b = (PyAdamasRc*)(slab + (size_t)i * stride);
        b->size = (uint32_t)((c + 1) * 8);
        b->kind = (uint8_t)PYADAMAS_RC_INSTANCE;
        b->next = inst_pool[c];
        inst_pool[c] = b;
    }
    PyAdamasRc* h = inst_pool[c];
    inst_pool[c] = h->next;
    return h;
}

static inline PyAdamasRc* inst_pool_get(int64_t size) {
    int c = (int)(size >> 3) - 1;
    PyAdamasRc* h = inst_pool[c];
    if (__builtin_expect(h == NULL, 0)) return inst_pool_refill(c);
    inst_pool[c] = h->next;
    return h;
}

/* 返回 0 表示这个块不归池（调用方照旧 free）。kind/size 由调用方判定过
   一部分，这里只复核 size 形状（池只在 8..128/8 倍数的档上服务）。 */
static inline int inst_pool_put(PyAdamasRc* h) {
    int64_t size = (int64_t)h->size;
    if (__builtin_expect(pa_inst_pool_on != 1 || size < 8 ||
                             size > INST_POOL_MAX_SIZE || (size & 7) != 0,
                         0))
        return 0;
    int c = (int)(size >> 3) - 1;
    h->next = inst_pool[c];
    h->prev = NULL;
    inst_pool[c] = h;
    return 1;
}
#endif /* !PA_INST_POOL_OFF */

static void rc_index_put_ctx(PyAdamasRc* h);
static void rc_index_del_ctx(PyAdamasRc* h);
static int rc_index_has_ctx(PyAdamasRc* h);

/* 0.888：索引访问的表选择——put/del 按对象 pad（共享对象进共享表），
   has 先查本 M、miss 再查共享表（has 的入参可能不是合法对象，不能解引用）。 */
void rc_index_put(PyAdamasRc* h) {
    if (!pa_heap_per_m_fast) { rc_index_put_ctx(h); return; }
    int saved = idx_ctx_shared;
    idx_ctx_shared = pa_rc_is_shared(h);
    if (idx_ctx_shared) shared_idx_lock();
    rc_index_put_ctx(h);
    if (idx_ctx_shared) shared_idx_unlock();
    idx_ctx_shared = saved;
}

void rc_index_del(PyAdamasRc* h) {
    if (!pa_heap_per_m_fast) { rc_index_del_ctx(h); return; }
    int saved = idx_ctx_shared;
    idx_ctx_shared = pa_rc_is_shared(h);
    if (idx_ctx_shared) shared_idx_lock();
    rc_index_del_ctx(h);
    if (idx_ctx_shared) shared_idx_unlock();
    idx_ctx_shared = saved;
}

/* 0.952：readonly 模式（索引维护被关闭）下仍要登记**叶子**。
 *
 * 背景：`pa_unknown_is_heap` 在索引开启时只查索引（`rc_index_has`），不在索引里
 * 就判非堆。readonly 模式原本连叶子都不登记，于是 unknown 域里的 untracked 叶子
 * （kind0 小元组、字符串）全被判成非堆：
 *   - 判等走错分支（静默错值）：`list(enumerate([(1,2)]))[0][1] == (1,2)` → False；
 *   - 容器里的这类元素永不释放（内存泄漏）。
 * readonly 的性能目标是「不维护容器哈希索引」，叶子（页位图）开销小得多，
 * 且查询侧本来就没关 —— 补上登记即可恢复探针精度。
 */
void rc_index_put_leaf(PyAdamasRc* h) {
    if (rc_index_off) return;
    int saved_ro = rc_index_readonly;
    rc_index_readonly = 0;
    rc_index_put(h);
    rc_index_readonly = saved_ro;
}

void rc_index_del_leaf(PyAdamasRc* h) {
    if (rc_index_off) return;
    int saved_ro = rc_index_readonly;
    rc_index_readonly = 0;
    rc_index_del(h);
    rc_index_readonly = saved_ro;
}

int rc_index_has(PyAdamasRc* h) {
    if (!pa_heap_per_m_fast) return rc_index_has_ctx(h);
    int saved = idx_ctx_shared;
    idx_ctx_shared = 0;
    int r = rc_index_has_ctx(h);
    if (!r) { idx_ctx_shared = 1; shared_idx_lock(); r = rc_index_has_ctx(h); shared_idx_unlock(); }
    idx_ctx_shared = saved;
    return r;
}

/* 索引叶子的「归零释放」：普通 RC 路径走 dec_slow 的 rc==0 分支，
   收集期（容器交出引用）走这里。口径与 dec_slow 一致 ——
   撤销索引成员资格 → dtor → freelist 回收。 */
static void rc_leaf_free(PyAdamasRc* h, void* p) {
    if (__builtin_expect(pa_weak_hook != NULL, 0)) pa_weak_hook(p);
    // 0.865：释放归属统计（owner != 当前 M = 跨 M 释放，per-M 隔离堆的硬约束）。
    if (mstat_on > 0) {
        int msl = mstat_slot();
        mstat_free_n[msl]++;
        if ((int)h->pad != msl) mstat_cross_n[msl]++;
    }
    if (rc_stats_on) stat_rc_free++;
    if (__builtin_expect(pa_diag_rc_on != 0, 0)) pa_diag_rc_free(p, (int32_t)h->kind);
    // __del__ 必须在 rc_unlink **之前** 调：inst_vtable 需要对象仍在 RC 索引里
    // （rc_index_has）。放在后面会让 vtable 查不到、__del__ 静默不执行。
    if (pa_has_del_classes && h->kind == PYADAMAS_RC_INSTANCE) pa_instance_call_del(p);  /* 0.539 */
    rc_unlink(h);
    if (pa_rc_dtor_of(h)) pa_rc_dtor_of(h)(p);
    if (h->kind == PYADAMAS_RC_STR) str_pool_put(h);
    else if (h->kind == PYADAMAS_RC_CPYFLOAT) float_box_pool_put(h);
    else PA_DBG_FREE(h);
}

/* exact-RC 模式下可以完全绕开 GC 的对象：没有任何堆字段（没有出边），
   不可能处在环里。字符串是典型；没有堆字段的类实例（生成代码不给
   dtor/release）同理。它们的生死完全由 RC 决定。 */
static int rc_leaf_untracked(const PyAdamasRc* h) {
    if (!gc_untracked_leaves) return 0;
    if (h->kind == PYADAMAS_RC_STR) return 1;
    // 0.324：unknown 域的 float 盒无出边、不可变，按叶子处理。
    if (h->kind == PYADAMAS_RC_CPYFLOAT) return 1;
    /* 动态整数盒同样无出边，按叶子处理。 */
    if (h->kind == PYADAMAS_RC_ANYINT) return 1;
    // range 只存边界，没有堆字段（出边为零），不可能处在环里。
    if (h->kind == PYADAMAS_RC_RANGE) return 1;
    // 值类型 struct：payload 只有标量字段，同样没有出边。
    if (h->kind == PYADAMAS_RC_STRUCT) return 1;
    if (h->kind == PYADAMAS_RC_INSTANCE && !pa_rc_dtor_of(h) && !pa_rc_release_of(h)) return 1;
    return 0;
}

void panic_c(const char* msg);

/* ── 索引取证统计（PYADAMAS_RC_INDEX_STATS=1，仅诊断用）─────────────
 * 回答三件事：命中率、哈希平均探测长度、结构规模（峰值容量 / 页数 /
 * 地址跨度）。关闭时每个统计点只多读一个全局 int（可预测分支），与
 * PYADAMAS_RC_STATS 同一套路；数字本身不进任何决策路径。 */
static int rc_istats_on;
static __thread int64_t ist_has, ist_hash_hit, ist_leaf_hit, ist_miss;
static __thread int64_t ist_has_al16, ist_has_unal16, ist_has_leafmode;
static __thread int64_t ist_page_hit, ist_page_peak, ist_page_cap_peak;
/* 页位图的验收计数：put 进来的**非对齐**对象只能是静态字面量（rc=IMMORTAL，
   payload-1 是奇数地址）。非对齐的**真堆对象**会让位图漏判（假阴性 -> 漏
   回收），所以 unaligned_heap 必须在全套件 + ASan 下恒为 0。 */
static __thread int64_t ist_put_page, ist_put_lit, ist_put_unaligned_heap;
static __thread int64_t ist_miss_al, ist_miss_unal;
static __thread int64_t ist_probes;   /* 主表槽位读取次数（含终止空槽） */
static __thread int64_t ist_probes_hit, ist_probes_miss;
static __thread int64_t ist_probe_hist[9];   /* 1..8+ 步 */
static __thread int64_t ist_put, ist_del;
static __thread int64_t ist_peak_cap, ist_peak_live, ist_peak_fill;
static __thread int64_t ist_leaf_pages, ist_leaf_pages_peak;
static __thread uintptr_t ist_min_page = (uintptr_t)-1, ist_max_page;

static void rc_istats_dump(void) {
    fprintf(stderr,
            "[rcidx] has=%lld al16=%lld unal16=%lld hash_hit=%lld "
            "leaf_queries=%lld leaf_hit=%lld miss=%lld\n",
            (long long)ist_has, (long long)ist_has_al16,
            (long long)ist_has_unal16, (long long)ist_hash_hit,
            (long long)ist_has_leafmode, (long long)ist_leaf_hit,
            (long long)ist_miss);
    double avg = ist_has ? (double)ist_probes / (double)ist_has : 0.0;
    fprintf(stderr, "[rcidx] main probes=%lld avg=%.3f hist=",
            (long long)ist_probes, avg);
    for (int i = 0; i < 8; ++i)
        fprintf(stderr, "%s%d:%lld", i ? " " : "", i + 1,
                (long long)ist_probe_hist[i]);
    fprintf(stderr, " 9+:%lld\n", (long long)ist_probe_hist[8]);
    fprintf(stderr,
            "[rcidx] hash: hit=%lld (%lld probes)  hash_miss_probes=%lld "
            "page_hit=%lld  leaf_hit=%lld  miss al/unal=%lld/%lld\n",
            (long long)ist_hash_hit, (long long)ist_probes_hit,
            (long long)ist_probes_miss, (long long)ist_page_hit,
            (long long)ist_leaf_hit, (long long)ist_miss_al,
            (long long)ist_miss_unal);
    fprintf(stderr,
            "[rcidx] put=%lld del=%lld peak cap=%lld live=%lld fill=%lld "
            "(load=%s)\n",
            (long long)ist_put, (long long)ist_del, (long long)ist_peak_cap,
            (long long)ist_peak_live, (long long)ist_peak_fill,
            ist_peak_cap ? "" : "-");
    if (ist_peak_cap)
        fprintf(stderr, "[rcidx] peak fill/cap=%.1f%%  live/cap=%.1f%%\n",
                100.0 * (double)ist_peak_fill / (double)ist_peak_cap,
                100.0 * (double)ist_peak_live / (double)ist_peak_cap);
    fprintf(stderr, "[rcidx] page_map: peak_live_pages=%lld peak_cap=%lld "
            "put(page/literal)=%lld/%lld unaligned_heap_put=%lld\n",
            (long long)ist_page_peak, (long long)ist_page_cap_peak,
            (long long)ist_put_page, (long long)ist_put_lit,
            (long long)ist_put_unaligned_heap);
    fprintf(stderr, "[rcidx] leaf pages live=%lld peak=%lld  "
            "page_span=%llu pages (min=%llu max=%llu)\n",
            (long long)ist_leaf_pages, (long long)ist_leaf_pages_peak,
            (unsigned long long)(ist_min_page == (uintptr_t)-1
                                     ? 0
                                     : ist_max_page - ist_min_page + 1),
            (unsigned long long)(ist_min_page == (uintptr_t)-1 ? 0 : ist_min_page),
            (unsigned long long)ist_max_page);
}

static void __attribute__((constructor(102))) rc_istats_init(void) {
    if (!getenv("PYADAMAS_RC_INDEX_STATS")) return;
    rc_istats_on = 1;
    atexit(rc_istats_dump);
}

/* ── 索引叶子的分页登记表（0.321）─────────────────────────────
 *
 * 字符串是索引叶子（PYADAMAS_RC_LEAF）：不进 GC 记账，但必须留在「这个
 * 机器字是不是堆对象」的注册表里 —— unknown 值的 rc_inc_unknown /
 * dec_unknown 靠它识别堆指针。
 *
 * **为什么不放主索引**：主索引是「每对象一个槽」的开放寻址哈希表，字符
 * 串密集脚本每分配/释放一次字符串就要探一次哈希（b1 实测 rc_index_put
 * 6.6% + rc_index_del 5.1%，是运行时最大的一块）。字符串地址高度聚集，
 * 用「页 + 位图」表示同样精确：4KB 页 → 256 个 16 字节槽 → 32 字节
 * 位图，整个工作集只有几十 KB（主表要几百 KB），put/del 退化成
 * 「页哈希 + 置/清一位」，命中判定不需要解引用对象。
 *
 * **精确性**（与主索引逐元素相同的集合，不是概率结构）：
 *   - 位图标记的是「这个 16 字节槽位上恰好有一个活着的字符串头」；
 *   - 堆对象头都来自 malloc（ABI 保证 16 字节对齐），两个堆块不会落在
 *     同一 16 字节槽里，所以位与对象一一对应；
 *   - 释放时清位，之后落在这个地址的整数（v = addr + 64）与主索引一样
 *     不会命中（主索引靠删除 + 墓碑保证同一件事）；
 *   - 8 字节对齐的静态驻留串（表项按 104 字节排布，一半落在 8 mod 16）
 *     无法用 16 字节槽表示，仍走主索引 —— 路由判据只依赖地址对齐与
 *     kind，put/del/has 三处一致。
 *
 * 开关：gc_leaf_mode（PYADAMAS_GC_CONSERVATIVE=1 时关闭，回到全跟踪 +
 * 全量主索引口径）。 */

/* 空页节点回收上限：字符串在页之间来回时避免反复 malloc/free。 */
#define LEAF_PAGE_CACHE_MAX 64

typedef struct PyAdamasLeafPage {
    struct PyAdamasLeafPage* next;
    uintptr_t base;                     /* 页基址（addr & ~4095） */
    int32_t live;                       /* 本页活着的字符串个数 */
    uint64_t bits[LEAF_PAGE_WORDS];     /* 16 字节槽位图 */
} PyAdamasLeafPage;

/* 0.885b：leaf_page_tab 在 PaHeap。 */
static __thread PyAdamasLeafPage* leaf_page_cache;
static __thread int leaf_page_cache_count;

static inline size_t leaf_bucket(uintptr_t base) {
    uint64_t x = (uint64_t)(base >> LEAF_PAGE_SHIFT);
    x *= 0x9e3779b97f4a7c15ull;
    x ^= x >> 32;
    return (size_t)x & LEAF_BUCKET_MASK;
}

static PyAdamasLeafPage* leaf_page_new(void) {
    PyAdamasLeafPage* p = leaf_page_cache;
    if (p) {
        leaf_page_cache = p->next;
        leaf_page_cache_count--;
        return p;
    }
    p = (PyAdamasLeafPage*)malloc(sizeof(PyAdamasLeafPage));
    if (!p) panic_c("out of memory");
    return p;
}

static void leaf_page_release(PyAdamasLeafPage* p) {
    if (leaf_page_cache_count >= LEAF_PAGE_CACHE_MAX) {
        free(p);
        return;
    }
    p->next = leaf_page_cache;
    leaf_page_cache = p;
    leaf_page_cache_count++;
}

/* 字符串头 h 能不能用 16 字节槽位表示（见上面的精确性说明）。 */
static inline int leaf_slot_ok(uintptr_t h) { return (h & 15) == 0; }

static void leaf_index_put(PyAdamasRc* h) {
    uintptr_t a = (uintptr_t)h;
    uintptr_t base = a & ~LEAF_PAGE_MASK;
    size_t b = leaf_bucket(base);
    PyAdamasLeafPage* pg = leaf_page_tab[b];
    while (pg && pg->base != base) pg = pg->next;
    if (!pg) {
        pg = leaf_page_new();
        pg->base = base;
        pg->live = 0;
        memset(pg->bits, 0, sizeof pg->bits);
        pg->next = leaf_page_tab[b];
        leaf_page_tab[b] = pg;
        if (rc_istats_on && ++ist_leaf_pages > ist_leaf_pages_peak)
            ist_leaf_pages_peak = ist_leaf_pages;
    }
    size_t slot = (a & LEAF_PAGE_MASK) >> 4;
    uint64_t bit = (uint64_t)1 << (slot & 63);
    if (!(pg->bits[slot >> 6] & bit)) {
        pg->bits[slot >> 6] |= bit;
        pg->live++;
    }
}

static void leaf_index_del(PyAdamasRc* h) {
    uintptr_t a = (uintptr_t)h;
    uintptr_t base = a & ~LEAF_PAGE_MASK;
    size_t b = leaf_bucket(base);
    PyAdamasLeafPage** pp = &leaf_page_tab[b];
    PyAdamasLeafPage* pg = *pp;
    while (pg && pg->base != base) {
        pp = &pg->next;
        pg = pg->next;
    }
    if (!pg) return;
    size_t slot = (a & LEAF_PAGE_MASK) >> 4;
    uint64_t bit = (uint64_t)1 << (slot & 63);
    if (!(pg->bits[slot >> 6] & bit)) return;
    pg->bits[slot >> 6] &= ~bit;
    if (--pg->live == 0) {
        *pp = pg->next;
        leaf_page_release(pg);
        if (rc_istats_on) ist_leaf_pages--;
    }
}

/* 注意：h 可能是任意整数减过头的地址，**不能解引用**。 */
static int leaf_index_has(const PyAdamasRc* h) {
    uintptr_t a = (uintptr_t)h;
    uintptr_t base = a & ~LEAF_PAGE_MASK;
    PyAdamasLeafPage* pg = leaf_page_tab[leaf_bucket(base)];
    while (pg && pg->base != base) pg = pg->next;
    if (!pg) return 0;
    size_t slot = (a & LEAF_PAGE_MASK) >> 4;
    return (int)((pg->bits[slot >> 6] >> (slot & 63)) & 1);
}

/* 进程退出时还掉页节点（atexit：必须晚于 pa_rc_shutdown —— 它可能还会
   释放临时栈上的字符串，触发 leaf_index_del）。 */
static void leaf_index_shutdown(void) {
    /* 先把表指针取出来：leaf_page_tab 宏每次展开都要读 TLS idx_ctx_shared
       并调 pa_heap()，2048 次循环里是笔固定开销（~5µs）。 */
    PyAdamasLeafPage** tab = leaf_page_tab;
    for (size_t i = 0; i < LEAF_BUCKETS; ++i) {
        PyAdamasLeafPage* pg = tab[i];
        while (pg) {
            PyAdamasLeafPage* nx = pg->next;
            free(pg);
            pg = nx;
        }
        tab[i] = NULL;
    }
    while (leaf_page_cache) {
        PyAdamasLeafPage* p = leaf_page_cache;
        leaf_page_cache = p->next;
        free(p);
    }
    leaf_page_cache_count = 0;
}

/* ── 统一页位图索引（PYADAMAS_RC_INDEX=bitmap，默认实现）───────────
 *
 * **为什么换掉主哈希表**：perf 取证（pprint 基准）显示 rc_index_has 是最大
 * 热点，但代价不在哈希计算，而在**失败的线性探测**：字符串/浮点盒不在
 * 主表里（它们在叶子位图），每次查询却先探一遍主表 —— 表装载 67%、
 * 又因容器 churn 积满墓碑，失败探测平均 10.1 个槽（= 10 次随机 cache
 * line 读）。6.76M 次查询共 57M 次槽位读。
 *
 * **结构**：堆对象头一律来自 malloc（x86-64 保证 16 字节对齐），所以
 * 「是不是对象起点」可以按 16 字节槽位精确表示：4KB 页 = 256 槽 = 4 个
 * 64 位字。页表项 {base, live, bits[4]} 共 48 字节，**正好一条 cache line**，
 * 定位页表项用开放寻址（装载 <= 50%，无链、无 per-page malloc）：
 *
 *     has(h):  i = hash(h >> 12) & mask;  查表项 -> base 相等 -> 测一位
 *
 * 命中 1 次访存（旧实现：哈希 1 次 + 线性探测 2..10 次 + 位图 2 次）。
 * 表本身也小得多：每 16 字节 1 位（= 每 8 字节 1 位）+ 50% 空槽，
 * 相比「每对象 8 字节 + 43% 余量」，64 字节对象省 10 倍。
 *
 * **精确性**（与主索引逐元素相同，不是概率结构）：
 *   - 位标记「这个 16 字节槽位上恰好有一个活对象头」，清位在释放路径上；
 *   - 两个活堆块不可能落在同一 16 字节槽（malloc 16 字节对齐 + 块不重叠），
 *     所以位与对象一一对应，无假阳性；
 *   - put/del/has 三处用**同一个判据**（地址 & 15）路由，所以查询命中当且仅当
 *     对象在集合里，无假阴性；
 *   - 8 字节对齐的静态字面量（pa_register_literals 注册的 payload-1，奇数地址）
 *     进主哈希表 —— 那是哈希表**唯一**的居民，通常为空（cap==0 直接返回）。
 *
 * **生命周期置位/清位点**：rc_index_put 在 rc_link（对象首次可见）与
 * rc_alloc_leaf 分支调用；rc_index_del 在 rc_unlink / pa_rc_track 调用 ——
 * 与旧索引完全同一批调用点，没有新增钩子。
 *
 * 回退：PYADAMAS_RC_INDEX=hash 走旧实现（主哈希 + 字符串叶子位图），
 * 逐字节等价于改动前；两者集合相同，只有代价不同。 */

#define RC_PAGE_EMPTY ((uintptr_t)0)   /* 空槽（页基址不可能为 0） */
#define RC_PAGE_TOMB ((uintptr_t)1)    /* 墓碑：本页已无活对象 */

typedef struct RcPageEnt {
    uintptr_t base;                  /* 页基址；0 空 / 1 墓碑 */
    int32_t live;                    /* 本页存活对象数 */
    uint32_t pad_;
    uint64_t bits[LEAF_PAGE_WORDS];  /* 16 字节槽位图（256 位） */
} RcPageEnt;

/*（bt2）：**同页连续 put 的上一页缓存**。
 *
 * 分配路径上 rc_link → rc_index_put 的页位图定位（pa_heap/per-M 解析 →
 * 页表堆哈希 → 开放寻址探测 → 取表项）在「同一 slab/页里连续分配」的形态下
 * 每次都重复同一件事：二进制树基准 4095 个节点里 98% 的 put 落在同一页。
 * 缓存上一个页基址 + 表项指针 + 页表代号，命中时只做位设置（~20 Ir），
 * 跳过 ~70 Ir 的定位。语义与 rc_page_put 逐位相同（同一个 bits/live 更新）。
 *
 * 失效规则（三条，缺一不可）：
 *   1. 每次 rc_page_rehash 递增 rc_page_gen_g —— 旧表项指针整表失效；
 *   2. rc_page_del 把页摘成墓碑时清缓存 —— 否则「清空后再分配同页」会把位
 *      写进墓碑表项，rc_page_has 看不到（索引假阴性）；
 *   3. 只在单堆 + 非原子 RC（单线程）模式启用 —— M>1 并发模式下共享页表
 *      可能被别的线程 rehash，缓存指针的「代号比对」不是原子协议；此时
 *      一律回落到通用 rc_index_put。
 * 缓存只用 TLS 字段，any 模式下写入也不会被其他线程读到。 */
static __thread uintptr_t rc_put_cache_base;   /* 0 = 无缓存（页基址非 0） */
static __thread RcPageEnt* rc_put_cache_ent;
static __thread uint32_t rc_put_cache_gen;
static uint32_t rc_page_gen_g = 1;             /* 每次 rehash 递增（0 保留给无效） */

/* 0.885b：rc_page_tab/cap/fill/live 在 PaHeap。 */

/*（realbench）：页表视图 —— 把「本 M / 共享表」的选择与 pa_heap()
   解析在**一次 put/del/has 之内只做一次**，之后只走指针。
 *
 * 旧实现每读一个字段就展开一次下标宏（rc_page_tab/cap/fill/live 各是一次
 * idx_ctx_shared 判定 + pa_heap() 定位），而 pa_heap() 本身带 per-M 判定 +
 * 惰性阈值检查；rc_page_find 的探测循环里每轮还要再展开一次。实测 b1/
 * b2 这类保持 RC 索引的字符串密集程序里，索引 put/del 合计占 17-21% 的
 * 指令（callgrind：rc_index_put_ctx 118 Ir/次、rc_index_del_ctx 91 Ir/次），
 * 其中相当一部分是同一操作内的重复宏解析。
 *
 * 视图里存的是「表变量本身的地址」而不是表内容：rehash 只改 tab/cap/
 * fill/live 指向的值，视图对调用方始终有效（不会悬空）。语义与逐字段展开
 * 宏逐条相同 —— 只是把重复解析收敛成一次。 */
typedef struct RcPageView {
    RcPageEnt** tab;
    size_t* cap;
    size_t* fill;
    size_t* live;
} RcPageView;

/* 下面要直接写 PaHeap 的字段名，临时撤掉同名的对象式选择宏，视图函数之后
   按原样恢复（对象式宏的替换列表里 pa_heap()->rc_page_tab 是自引用，恢复后
   不会递归展开）。 */
#undef rc_page_tab
#undef rc_page_cap
#undef rc_page_fill
#undef rc_page_live

static inline __attribute__((always_inline)) RcPageView rc_page_view(void) {
    RcPageView v;
    if (idx_ctx_shared) {
        v.tab = &g_shared_rc_page_tab;
        v.cap = &g_shared_rc_page_cap;
        v.fill = &g_shared_rc_page_fill;
        v.live = &g_shared_rc_page_live;
    } else {
        PaHeap* hp = pa_heap();
        v.tab = &hp->rc_page_tab;
        v.cap = &hp->rc_page_cap;
        v.fill = &hp->rc_page_fill;
        v.live = &hp->rc_page_live;
    }
    return v;
}

#define rc_page_tab (*(idx_ctx_shared ? &g_shared_rc_page_tab : &pa_heap()->rc_page_tab))
#define rc_page_cap (*(idx_ctx_shared ? &g_shared_rc_page_cap : &pa_heap()->rc_page_cap))
#define rc_page_fill (*(idx_ctx_shared ? &g_shared_rc_page_fill : &pa_heap()->rc_page_fill))
#define rc_page_live (*(idx_ctx_shared ? &g_shared_rc_page_live : &pa_heap()->rc_page_live))

static inline size_t rc_page_slot(uintptr_t base, size_t cap) {
    uint64_t x = (uint64_t)(base >> LEAF_PAGE_SHIFT);
    x *= 0x9e3779b97f4a7c15ull;
    x ^= x >> 32;
    return (size_t)x & (cap - 1);
}

static void rc_page_rehash(RcPageView* v, size_t ncap) {
    rc_page_gen_g++;   /*（bt2）：让同页缓存里的旧表项指针整表失效 */
    RcPageEnt* old = *v->tab;
    size_t ocap = *v->cap;
    RcPageEnt* nt = (RcPageEnt*)calloc(ncap, sizeof(RcPageEnt));
    if (!nt) panic_c("out of memory");
    *v->tab = nt;
    *v->cap = ncap;
    *v->fill = 0;
    if (rc_istats_on && (size_t)ist_page_cap_peak < ncap)
        ist_page_cap_peak = (int64_t)ncap;
    for (size_t i = 0; i < ocap; ++i) {
        if (old[i].base == RC_PAGE_EMPTY || old[i].base == RC_PAGE_TOMB) continue;
        size_t s = rc_page_slot(old[i].base, ncap);
        while (nt[s].base != RC_PAGE_EMPTY)
            s = (s + 1) & (ncap - 1);
        nt[s] = old[i];
        (*v->fill)++;
    }
    free(old);
}

/* 取/建一个页表项；返回 NULL 表示只查不建（has 用）。 */
/* always_inline：索引页探测在每次 put/has/del 上，和 pa_heap 同属「不能
   因 TU 变长被踢出内联」的小热函数（实测被 outlined 后 binary_trees 的
   rc_page_find 从 0 变成 49 万 Ir）。 */
static inline __attribute__((always_inline)) RcPageEnt* rc_page_find(const RcPageView* v,
                                                                     uintptr_t base) {
    const size_t cap = *v->cap;
    RcPageEnt* tab = *v->tab;
    size_t s = rc_page_slot(base, cap);
    for (;;) {
        RcPageEnt* e = &tab[s];
        if (e->base == base) return e;
        if (e->base == RC_PAGE_EMPTY) return NULL;
        s = (s + 1) & (cap - 1);
    }
}

static inline RcPageEnt* rc_page_obtain(const RcPageView* v, uintptr_t base) {
    const size_t cap = *v->cap;
    RcPageEnt* tab = *v->tab;
    size_t s = rc_page_slot(base, cap);
    size_t tomb = (size_t)-1;
    for (;;) {
        RcPageEnt* e = &tab[s];
        if (e->base == base) return e;
        if (e->base == RC_PAGE_EMPTY) break;
        if (e->base == RC_PAGE_TOMB && tomb == (size_t)-1) tomb = s;
        s = (s + 1) & (cap - 1);
    }
    if (tomb != (size_t)-1) s = tomb;   /* 复用墓碑，不增加 fill */
    else (*v->fill)++;
    RcPageEnt* e = &tab[s];
    e->base = base;
    e->live = 0;
    memset(e->bits, 0, sizeof e->bits);
    (*v->live)++;
    return e;
}

static void rc_page_put(PyAdamasRc* h) {
    RcPageView v = rc_page_view();
    uintptr_t a = (uintptr_t)h;
    uintptr_t base = a & ~LEAF_PAGE_MASK;
    if (*v.cap == 0) {
        rc_page_rehash(&v, 64);
    } else if ((*v.fill + 1) * 2 >= *v.cap) {
        // 活页少、墓碑多时原地压缩，否则翻倍（与主哈希同策略）。
        size_t ncap = (*v.live + 1) * 4 >= *v.cap ? *v.cap * 2 : *v.cap;
        rc_page_rehash(&v, ncap);
    }
    RcPageEnt* e = rc_page_obtain(&v, base);
    size_t slot = (a & LEAF_PAGE_MASK) >> 4;
    uint64_t bit = (uint64_t)1 << (slot & 63);
    if (!(e->bits[slot >> 6] & bit)) {
        e->bits[slot >> 6] |= bit;
        e->live++;
    }
    /*（bt2）：记住本页表项，下一次同页 put 直接置位（见 rc_put_cache 说明）。
       =0 回退时缓存从不被读，直接跳过这三条 store。 */
    if (__builtin_expect(rc_fastpath_on, 1)) {
        rc_put_cache_base = base;
        rc_put_cache_ent = e;
        rc_put_cache_gen = rc_page_gen_g;
    }
    if (rc_istats_on && (size_t)ist_page_peak < *v.live)
        ist_page_peak = (int64_t)*v.live;
}

static void rc_page_del(PyAdamasRc* h) {
    RcPageView v = rc_page_view();
    if (*v.cap == 0) return;
    uintptr_t a = (uintptr_t)h;
    RcPageEnt* e = rc_page_find(&v, a & ~LEAF_PAGE_MASK);
    if (!e) return;
    size_t slot = (a & LEAF_PAGE_MASK) >> 4;
    uint64_t bit = (uint64_t)1 << (slot & 63);
    if (!(e->bits[slot >> 6] & bit)) return;
    e->bits[slot >> 6] &= ~bit;
    if (--e->live == 0) {
        /* 页空了：位图清零、页表项转墓碑（从查找路径摘除）。清零是防御性
           的 —— 墓碑永远不会被 rc_page_find 返回，但地址复用后旧位留在
           表里是最难查的一类假阳性，干脆不留。 */
        memset(e->bits, 0, sizeof e->bits);
        e->base = RC_PAGE_TOMB;
        (*v.live)--;
        /*（bt2）：页摘成墓碑后同页缓存必须失效 —— 否则同页地址复用后会把位
           写进墓碑表项（base 已是 TOMB），rc_page_find 找不到该页，索引出现
           假阴性（unknown 探针漏判）。 */
        if (rc_put_cache_base == ((uintptr_t)h & ~LEAF_PAGE_MASK))
            rc_put_cache_base = 0;
    }
}

static int rc_index_bitmap;   /* 定义在下方（默认 1，位图索引）；此处前向声明供内联撤销用 */

/* 释放路径的索引撤销（内联版）。与 rc_index_del 逐位同语义，唯一区别
   是位图索引（默认模式、对象 16 字节对齐）直接清页位图，省一次跨文件调用。
   索引关闭/只读时无操作 —— index-off 的 exact-RC 程序（12 基准多数）
   每个 untracked 账号只多一条可预测分支，不碰哈希表。 */
static inline __attribute__((always_inline)) void untracked_index_del(PyAdamasRc* h) {
    if (rc_index_off || rc_index_readonly) return;
    if (rc_index_bitmap && ((uintptr_t)h & 15) == 0) {
        rc_page_del(h);
        return;
    }
    rc_index_del(h);
}

/*（bt2）：分配热路径的索引登记快路径（同页缓存），见 rc_put_cache 说明。
 * 仅在「单堆 + 非原子 RC（单线程）+ 位图索引 + 16 字节对齐」时尝试命中，
 * 其余情形（含索引关闭/只读、哈希索引、M>1 并发模式）原样回落
 * rc_index_put —— 语义与改动前逐位相同，只是少一次页表定位。 */
static inline __attribute__((always_inline)) void rc_index_put_hot(PyAdamasRc* h) {
    if (__builtin_expect(!rc_fastpath_on, 0)) {   /* PYADAMAS_RC_FASTPATH=0 回退 */
        rc_index_put(h);
        return;
    }
    if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0 &&
                             rc_index_bitmap && !pa_heap_per_m_fast &&
                             !pa_rc_atomic_enabled && !rc_istats_on &&
                             (((uintptr_t)h & 15) == 0), 1)) {
        uintptr_t a = (uintptr_t)h;
        uintptr_t base = a & ~LEAF_PAGE_MASK;
        if (__builtin_expect(base == rc_put_cache_base &&
                                 rc_put_cache_gen == rc_page_gen_g, 1)) {
            RcPageEnt* e = rc_put_cache_ent;
            size_t slot = (a & LEAF_PAGE_MASK) >> 4;
            uint64_t bit = (uint64_t)1 << (slot & 63);
            if (!(e->bits[slot >> 6] & bit)) {
                e->bits[slot >> 6] |= bit;
                e->live++;
            }
            return;
        }
    }
    rc_index_put(h);
}

/* 注意：h 可能是任意整数减过头的地址，**不能解引用**。 */
static inline int rc_page_has(const PyAdamasRc* h) {
    RcPageView v = rc_page_view();
    if (*v.cap == 0) return 0;
    uintptr_t a = (uintptr_t)h;
    const RcPageEnt* e = rc_page_find(&v, a & ~LEAF_PAGE_MASK);
    if (!e) return 0;
    size_t slot = (a & LEAF_PAGE_MASK) >> 4;
    return (int)((e->bits[slot >> 6] >> (slot & 63)) & 1);
}

/* 进程退出时还掉页表（atexit：必须晚于 pa_rc_shutdown —— 它可能还会
   释放临时栈上的对象，触发 rc_index_del）。 */
static void rc_page_shutdown(void) {
    free(rc_page_tab);
    rc_page_tab = NULL;
    rc_page_cap = rc_page_fill = rc_page_live = 0;
}

/* 索引实现选择：默认页位图，PYADAMAS_RC_INDEX=hash 回退旧实现。
   构造函数里读一次（早于 main 里的字面量注册）；静态初值就是默认值，
   所以即使构造函数没跑也自洽（put/has 看到同一个值）。 */
static int rc_index_bitmap = 1;

static void __attribute__((constructor(101))) rc_index_mode_init(void) {
    const char* m = getenv("PYADAMAS_RC_INDEX");
    if (m && m[0] && (m[0] == 'h' || m[0] == '0')) rc_index_bitmap = 0;
    /* 页表必须活到 pa_rc_shutdown 之后（它还会释放临时栈上的对象，
       触发 rc_index_del），所以用 atexit 而不是 shutdown 钩子。 */
    if (rc_index_bitmap) atexit(rc_page_shutdown);
}

/* ── 索引自检（PYADAMAS_RC_INDEX_SELFTEST=1）────────────────────
 * 入口 pa_gc_init 里跑一次，验收三条最容易埋雷的不变量：
 *   1. 批量登记后每个地址精确命中（无假阴性）；
 *   2. 全部撤销后**每个地址都不再命中**（地址复用不留假阳性），
 *      活页数与存活对象数回到测试前；
 *   3. 上述两条在**真实对象**（rc_alloc -> rc_link -> rc_unlink -> free）
 *      的完整链路上同样成立。
 * 失败直接 panic（CI 里跑套件就会红），成功打一行 PASS。 */
static void rc_selftest_dtor(void* p) { (void)p; }

static size_t rc_page_live_entries(void) {
    size_t n = 0;
    for (size_t i = 0; i < rc_page_cap; ++i) {
        uintptr_t b = rc_page_tab[i].base;
        if (b != RC_PAGE_EMPTY && b != RC_PAGE_TOMB) n++;
    }
    return n;
}

/* verbose = 0：静默（只 panic），1：打印一行 PASS 摘要（=2 时开启，
   因为套件会逐字比对程序 stderr，静默模式才能全量跑）。 */
static void rc_index_selftest(int verbose) {
    if (rc_index_off || rc_index_readonly) {
        if (verbose) fprintf(stderr, "[rcidx-selftest] skipped (index off)\n");
        return;
    }
    const size_t pages0 = rc_page_live;
    const size_t objs0 = rc_index_live;
    /* 1) 合成地址：16 页 × 128 槽。只当地址用，不 deref。仅位图模式 ——
       哈希模式的 put/del 要读 kind 做叶子路由，假地址会直接崩。 */
    enum { NSYNTH = 2048 };
    uintptr_t synth = (uintptr_t)0x6a6a00000000ull;
    int miss = 0, stale = 0;
    if (rc_index_bitmap) {
        for (int i = 0; i < NSYNTH; ++i)
            rc_index_put((PyAdamasRc*)(synth + (uintptr_t)i * 16));
        for (int i = 0; i < NSYNTH; ++i)
            if (!rc_index_has((PyAdamasRc*)(synth + (uintptr_t)i * 16))) miss++;
        for (int i = 0; i < NSYNTH; ++i)
            rc_index_del((PyAdamasRc*)(synth + (uintptr_t)i * 16));
        for (int i = 0; i < NSYNTH; ++i)
            if (rc_index_has((PyAdamasRc*)(synth + (uintptr_t)i * 16))) stale++;
    }
    /* 2) 真实对象：整条 RC 链（link/unlink + 分配器）。 */
    enum { NREAL = 512 };
    PyAdamasRc* objs[NREAL];
    for (int i = 0; i < NREAL; ++i)
        objs[i] = (PyAdamasRc*)rc_alloc(8, rc_selftest_dtor, NULL,
                                        PYADAMAS_RC_OBJ) - 1;
    int rmiss = 0;
    for (int i = 0; i < NREAL; ++i)
        if (!rc_index_has(objs[i])) rmiss++;
    for (int i = 0; i < NREAL; ++i)
        pa_rc_dec((char*)objs[i] + PYADAMAS_RC_HDR);
    int rstale = 0;
    for (int i = 0; i < NREAL; ++i)
        if (rc_index_has(objs[i])) rstale++;
    /* 3) 计数归零：页表项与存活对象都回到测试前。 */
    const size_t pages1 = rc_page_live;
    const size_t objs1 = rc_index_live;
    const int ok = (miss == 0 && stale == 0 && rmiss == 0 && rstale == 0 &&
                    pages1 == pages0 && objs1 == objs0);
    if (verbose >= 1)
    fprintf(stderr,
            "[rcidx-selftest] %s mode=%s synth(%d) miss=%d stale=%d  real(%d) "
            "miss=%d stale=%d  live_pages %zu->%zu  live_objs %zu->%zu  "
            "entries=%zu\n",
            ok ? "PASS" : "FAIL", rc_index_bitmap ? "bitmap" : "hash", NSYNTH,
            miss, stale, NREAL, rmiss, rstale, pages0, pages1, objs0, objs1,
            rc_page_live_entries());
    if (!ok) panic_c("rc_index self-test failed");
}

/* 存活堆对象索引：unknown 值的静态类型看不见，不能直接 rc_inc（可能
   是整数），先按 payload 查注册表；查到才说明它真是堆对象。索引只用于
   这条保守 retain 路径，开放寻址 + 墓碑。 */
PyAdamasRc** rc_index;
size_t rc_index_cap;
size_t rc_index_fill;  // 非空槽（存活 + 墓碑）
size_t rc_index_live;  // 存活对象数
PyAdamasRc* const RC_TOMB = (PyAdamasRc*)(intptr_t)-1;

size_t rc_index_slot(PyAdamasRc* h) {
    uint64_t x = (uint64_t)(uintptr_t)h >> 4;
    x *= 0x9e3779b97f4a7c15ull;
    x ^= x >> 29;
    return (size_t)x & (rc_index_cap - 1);
}

void rc_index_rehash(size_t ncap) {
    PyAdamasRc** old = rc_index;
    size_t ocap = rc_index_cap;
    rc_index = (PyAdamasRc**)calloc(ncap, sizeof(PyAdamasRc*));
    if (!rc_index) panic_c("out of memory");
    rc_index_cap = ncap;
    rc_index_fill = 0;
    for (size_t i = 0; i < ocap; ++i) {
        PyAdamasRc* h = old[i];
        if (!h || h == RC_TOMB) continue;
        size_t s = rc_index_slot(h);
        while (rc_index[s]) s = (s + 1) & (ncap - 1);
        rc_index[s] = h;
        rc_index_fill++;
    }
    free(old);
}

/* 注册表路由：索引叶子（16 字节对齐的 str/bytes）进分页位图，其余
   （容器 / 闭包 / 异常 / 8 字节对齐的静态驻留串…）进主索引。判据只依赖
   地址对齐 + kind，put/del 严格一致；has 不能读 kind（h 可能是整数减出来
   的地址），所以主索引未命中时无条件再查一次位图。 */
static inline int rc_index_is_leaf_obj(const PyAdamasRc* h) {
    return gc_leaf_mode &&
           (h->kind == PYADAMAS_RC_STR || h->kind == PYADAMAS_RC_CPYFLOAT ||
            h->kind == PYADAMAS_RC_ANYINT) &&
           leaf_slot_ok((uintptr_t)h);
}

static void rc_hash_put(PyAdamasRc* h) {
    if (rc_index_cap == 0) {
        rc_index_rehash(64);
    } else if ((rc_index_fill + 1) * 10 >= rc_index_cap * 7) {
        // 存活对象少、墓碑多时原地压缩，否则翻倍。
        size_t ncap = (rc_index_live + 1) * 10 >= rc_index_cap * 4
                          ? rc_index_cap * 2
                          : rc_index_cap;
        rc_index_rehash(ncap);
    }
    size_t s = rc_index_slot(h);
    size_t tomb = (size_t)-1;
    while (rc_index[s]) {
        if (rc_index[s] == RC_TOMB && tomb == (size_t)-1) tomb = s;
        s = (s + 1) & (rc_index_cap - 1);
    }
    if (tomb != (size_t)-1) {
        rc_index[tomb] = h;  // 复用墓碑，不增加 fill
    } else {
        rc_index[s] = h;
        rc_index_fill++;
    }
    rc_index_live++;
    if (rc_istats_on) {
        if (rc_index_cap > (size_t)ist_peak_cap) ist_peak_cap = rc_index_cap;
        if (rc_index_live > (size_t)ist_peak_live) ist_peak_live = rc_index_live;
        if (rc_index_fill > (size_t)ist_peak_fill) ist_peak_fill = rc_index_fill;
    }
}

static void rc_index_put_ctx(PyAdamasRc* h) {
    if (rc_index_off || rc_index_readonly) return;
    if (rc_istats_on) {
        ist_put++;
        uintptr_t pg = (uintptr_t)h >> 12;
        if (pg < ist_min_page) ist_min_page = pg;
        if (pg > ist_max_page) ist_max_page = pg;
    }
    /* **对齐路由**（新实现）：16 字节对齐的对象一律进页位图（见上面的
       结构说明）—— 那是对齐对象的全集，所以 put/del/has 三处可以只看
       对齐就决定去哪个结构。非对齐的只剩静态字面量（payload-1），进哈希。 */
    if (rc_index_bitmap) {
        if (((uintptr_t)h & 15) == 0) {
            if (rc_istats_on) ist_put_page++;
            rc_page_put(h);
        } else {
            /* 对齐保证见 rc_page_* 的说明：malloc 16B 对齐 + 64B 头，
               所以真堆对象的头一定 16 对齐。这里把「非对齐却非字面量」
               的登记记下来 —— 那是位图会漏判的唯一入口。 */
            if (rc_istats_on && h->rc == PYADAMAS_RC_IMMORTAL) ist_put_lit++;
            /* **硬断言**：非对齐的只能是永生静态串（BSS 表 / 字面量表）。
               真堆对象一旦走到这里，页位图就会漏判（假阴性 -> 漏回收），
               所以当场 panic 而不是静默记一笔。这条分支只对字面量执行。 */
            if (h->rc != PYADAMAS_RC_IMMORTAL) {
                if (rc_istats_on) ist_put_unaligned_heap++;
                panic_c("rc_index: 非 16 字节对齐的堆对象进入页位图索引");
            }
            rc_hash_put(h);
        }
        return;
    }
    /* 旧实现：索引叶子（str/float 盒）进分页位图，其余进主哈希。 */
    if (rc_index_is_leaf_obj(h)) {
        leaf_index_put(h);
        return;
    }
    rc_hash_put(h);
}

static void rc_hash_del(PyAdamasRc* h) {
    if (rc_index_cap == 0) return;
    size_t s = rc_index_slot(h);
    while (rc_index[s]) {
        if (rc_index[s] == h) {
            rc_index[s] = RC_TOMB;
            rc_index_live--;
            return;
        }
        s = (s + 1) & (rc_index_cap - 1);
    }
}

static void rc_index_del_ctx(PyAdamasRc* h) {
    if (rc_index_off || rc_index_readonly) return;
    if (rc_istats_on) ist_del++;
    if (rc_index_bitmap) {
        if (((uintptr_t)h & 15) == 0) rc_page_del(h);
        else rc_hash_del(h);
        return;
    }
    if (rc_index_is_leaf_obj(h)) {
        leaf_index_del(h);
        return;
    }
    rc_hash_del(h);
}

/* 主哈希探测（bitmap 模式下只剩静态字面量会走到这里）。 */
static int rc_hash_has(PyAdamasRc* h) {
    if (rc_index_cap == 0) return 0;
    size_t s = rc_index_slot(h);
    size_t n = 0;
    while (rc_index[s]) {
        n++;
        if (rc_index[s] == h) {
            if (rc_istats_on) {
                ist_hash_hit++;
                ist_probes += n;
                ist_probes_hit += n;
                ist_probe_hist[n < 9 ? n - 1 : 8]++;
            }
            return 1;
        }
        s = (s + 1) & (rc_index_cap - 1);
    }
    if (rc_istats_on) {
        ist_probes += n + 1;
        ist_probes_miss += n + 1;
        ist_probe_hist[n < 8 ? n : 8]++;
    }
    return 0;
}

static int rc_index_has_ctx(PyAdamasRc* h) {
    if (rc_index_off) return 0;
    // RC_TOMB 是墓碑哨兵（(PyAdamasRc*)-1）。unknown 值 v 减去 32 字节头后
    // 可能正好等于它（v == 31），探测时不能把墓碑当成命中。
    if (h == RC_TOMB) return 0;
    const int al16 = ((uintptr_t)h & 15) == 0;
    if (rc_istats_on) {
        ist_has++;
        if (al16) ist_has_al16++;
        else ist_has_unal16++;
    }
    int r;
    if (rc_index_bitmap) {
        /* 对齐路由与 put/del 逐字一致：对齐对象在页位图里，非对齐在哈希。 */
        r = al16 ? rc_page_has(h) : rc_hash_has(h);
        if (rc_istats_on && r && al16) ist_page_hit++;
    } else {
        r = rc_hash_has(h);
        // 索引叶子（字符串）不在主索引里，位图是精确的第二半。
        if (!r && gc_leaf_mode) {
            if (rc_istats_on) ist_has_leafmode++;
            r = leaf_index_has(h);
            if (rc_istats_on && r) ist_leaf_hit++;
        }
    }
    if (rc_istats_on && !r) {
        ist_miss++;
        if (al16) ist_miss_al++;
        else ist_miss_unal++;
    }
    return r;
}

/* 代码生成把静态字符串字面量指针列表放在 .Lstrtab，模块入口在跑用户
   代码前调用这里登记。字面量 rc=0x80000000 永生，不进 GC 堆链，但
   unknown 值的运行期类型检查要靠 RC 索引确认指针确实指向 PyAdamasStr。 */
/* 0.952：内联池元组（kind0，`tuple.new` 快路径）补登记。
 * 快路径直接弹池、不经过 rc_link，对象既不在堆链也不在 RC 索引里；
 * 而 pa_unknown_is_heap 在索引维护模式下只查索引 → 这类元组进入 unknown 域
 * （容器元素、enumerate 产物等）会被判成非堆：判等静默错值、chain.from_iterable
 * 等按对象分派的运行时功能失效。
 * 生成代码只在「本模块维护索引」时调用这里（编译器知道模式）；
 * 不维护索引的模块按第 106 轮的分析保证没有 unknown 值，无需登记。
 */
int64_t pa_tuple_inline_finish(int64_t base) {
    rc_index_put((PyAdamasRc*)(uintptr_t)base);
    return base + PYADAMAS_RC_HDR;
}

void pa_register_literals(void** objs, int64_t n) {
    for (int64_t i = 0; i < n; ++i) {
        if (!objs[i]) continue;
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)objs[i] - 1;
        if (rc_index_has(h)) continue;
        if (rc_index_readonly) rc_index_put_leaf(h);
        else rc_index_put(h);
    }
}

/* 对 unknown 值做保守 retain：不是堆指针就什么也不做。查不到的对象
   包括静态字面量（永生，不需要 inc）和整数。 */
int64_t pa_rc_inc_unknown(int64_t v) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);  /* 0.916 tagged 指针 */
    if (!v) return 0;
    // **廉价排除小整数，再做哈希探测。**
    //
    // unknown 值里绝大多数是标量（下标、长度、循环变量、布尔）。它们减去
    // RC 头之后落在极低地址，一条比较就能否掉，不必走 rc_index_has 的
    // 哈希 + 线性探测。
    //
    // 实测 bench_heapq：60 万次 inc_unknown，元素是 0-999 的整数，
    // 全部被这道短路拦下。
    if ((uint64_t)v < 65536) return 0;
    if (rc_stats_on) stat_rc_inc_unknown++;
    /* P3-1b（0.328）：与 dec_unknown 同一份判定（pa_unknown_is_heap，含
       exact-RC 回退）。原来只查 rc_index_has：exact-RC 模式下索引关闭，
       leaf（str/bytes/float 盒）的 inc 恒空操作而 dec 走回退会真 dec ——
       保留/释放不对称（stdlib-batch1 §四半移交的 leaf×unknown 洞）。
       常规模式行为逐字不变（索引命中即返回，未命中且索引开着同样否掉）。 */
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->rc == PYADAMAS_RC_IMMORTAL) return 1;
    if (gc_sweeping) {
        /* DEL_CALLED 是新加的非 GC 位，清扫期「marked 判真 = 本轮活」
           的口径不能因此改变。 */
        if (h->marked & (uint8_t)~PYADAMAS_RC_DEL_CALLED) h->rc++;
        return 1;
    }
    if (h->rc <= 0) return 1;
    if (__builtin_expect(pa_rc_atomic_enabled, 0)) {
        __atomic_add_fetch(&h->rc, 1, __ATOMIC_SEQ_CST);
        return 1;
    }
    h->rc++;
    return 1;
}

void pa_rc_dec(void* p);

/* unknown 值的保守释放：先按注册表确认是堆指针，再走正常 dec。
   用于「结果类型静态不可知」的跨 await/gather 值。 */
/* 判断 unknown 值 v 是不是一个「可以安全 dec」的堆对象。
 *
 * 常规路径查 rc_index（精确）。但 exact-RC 模式下索引被关掉
 * （rc_index_off=1，省掉每个堆对象的插入/删除），此时索引恒不命中 ——
 * 混合类型容器（elem_kind=2）里的堆元素就永远 dec 不掉，整批泄漏。
 *
 * 回退判断必须**绝不误判整数**，否则 dec 会按错误的对象头解引用而段错误
 * （试过只用「对象头自洽性」，53_json / 89_bytes_final 直接崩）。
 *
 * 这里用两条硬约束：
 *   1. 对齐：堆指针 16 字节对齐（rc_alloc 走 malloc，对齐是保证的）；
 *   2. 必须**真的在 GC 堆链上** —— 遍历 heap_head 链表确认。
 *
 * 第 2 条是关键：链表上的每个节点都是 rc_link 挂进去的真实对象，
 * 整数不可能出现在链表里。代价是 O(n) 遍历，只在 exact-RC 模式下
 * 且只在 unknown dec 时走，测试规模可以接受。
 *
 * 注意 exact-RC 模式下字符串等叶子**不进链**（rc_leaf_untracked），
 * 所以这条回退对它们无效 —— 那些对象的 dec 由容器自己的 elem_kind=1
 * 路径（pa_rc_dec）负责，不经过这里。 */
/* always_inline（0.302，0.285 同款教训）：共享探针 pa_unknown_is_heap_slow
   让它多了第二个调用点，gcc 把它从 dec_unknown 里 outline 成公共函数，
   大值 dec_unknown 每次多一层 call/ret。强制内联恢复紧形态。 */
static inline __attribute__((always_inline))
int unknown_is_heap(PyAdamasRc* h) {
    if (rc_index_has(h)) return 1;
    if (!rc_index_off) return 0;
    // **先排除小整数。**
    //
    // 裸 unknown 值可能是任意 int64：下标、长度、循环变量、布尔结果。
    // 减掉 32 字节头之后，这些小整数落在极低地址（几十到几千字节），
    // 对齐检查**挡不住**（336 就是 16 的倍数），直接读 h->marked 会段错误。
    //
    // 堆对象一律来自 malloc，Linux 用户态不可能分配到 64KB 以下；
    // 这个下限足以排除全部小整数，同时远低于任何真实堆地址。
    if ((uintptr_t)h < 65536) return 0;
    if (((uintptr_t)h & 15) != 0) return 0;
    // exact-RC 模式下，字符串 / range / struct 是 untracked leaf：
    // 它们不进 GC 堆链（rc_link 里 rc_leaf_untracked 分支把 marked 设成
    // PYADAMAS_RC_UNTRACKED 且 prev/next 置 NULL）。这类对象的 marked
    // 恰好就是 2，而链上对象的 marked 低位不含 UNTRACKED。
    //
    // 混合容器（elem_kind=2）里出现的堆元素绝大多数就是这种叶子，
    // 先按 marked 命中，避免 O(n) 遍历。
    // kind-0 内联整型元组在 UNTRACKED 之上多置 ITUPLE bit（0x40），
    // 这里必须按掩码比较（只掩掉 ITUPLE），否则它在 unknown 域会被判成
    // 非堆 → 判等静默错值 / 容器不释放。
    if ((h->marked & (uint8_t)~PYADAMAS_RC_ITUPLE) == PYADAMAS_RC_UNTRACKED) return 1;
    // 其余（真正的容器）在链上，遍历确认。
    for (PyAdamasRc* p = heap_head; p; p = p->next)
        if (p == h) return 1;
    return 0;
}

/* 0.302：共享探针实体 —— 与 dec_unknown 的「该不该 dec」判定逐位一致
   （含 exact-RC 回退）。dict 的 saw_heap 用它判断「这个值销毁时是否值得
   RC 做工」：探针说 0 的值，dec_unknown 必然空操作，跳过链游安全。
   头文件里的内联包装先排除小整数，标量不进这个调用。 */
int pa_unknown_is_heap_slow(int64_t v) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);  /* 0.916 tagged 指针 */
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return unknown_is_heap(h);
}

void pa_rc_dec_unknown(int64_t v) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);  /* 0.916 tagged 指针 */
    if (!v) return;
    // 同 inc_unknown：先廉价排除小整数（见那里的说明）。
    if ((uint64_t)v < 65536) return;
    if (rc_stats_on) stat_rc_dec_unknown++;
    if (!pa_unknown_is_heap(v)) return;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->rc == PYADAMAS_RC_IMMORTAL) return;
    pa_rc_dec((void*)(uintptr_t)v);
}

void pa_gc_collect(void);
void pa_gc_shutdown(void);
void pa_gc_unref_child(void* p);
void pa_gc_add_roots(void** roots, int64_t n_roots);
void dict_gc_release(void* p);

PyAdamasList* pa_list_new(int64_t cap, int64_t elem_kind);
void pa_list_buf_pool_shutdown(void);
void pa_sys_argv_shutdown(void);
void pa_exc_shutdown(void);
void pa_list_append(PyAdamasList* l, int64_t v, int64_t heap);

void panic_c(const char* msg) {
    fprintf(stderr, "pyadamas: runtime error: %s\n", msg);
    exit(1);
}

/* 分配一个「不可能成环」的对象：不进 GC 堆链，只由 RC 管理。
 *
 * 适用前提（由调用方保证）：对象没有任何堆字段，也不是可达环的一部分。
 * 例子：元素全是非堆值的元组 —— 元组不可变，元素类别又固定为 0，
 * 所以它永远不会有出边，谈不上环。
 *
 * 走这条路省掉 rc_link/rc_unlink、新生代登记；对象在 rc 归零时照常由
 * dtor 释放，GC 永远看不到它。
 *
 * 实现上直接按 UNTRACKED 状态分配（复用 freelist 与 GC 记账逻辑），
 * 不进堆链、不进 RC 索引、不进新生代 —— 与「先 link 再立刻 unlink」的
 * 旧实现观察态完全一致（对象存活期间本来就不在索引/链上），但省掉
 * 链插摘、索引 put/del（各一次哈希探测）、young add/del 的往返。
 * 旧实现每个元组出生还在索引里留一个墓碑，现在连墓碑都没有。 */
static void* rc_alloc_core(int64_t size, void (*dtor)(void*), void (*release)(void*),
                           int64_t kind, int64_t extra, int untracked, int leaf);

void* rc_alloc_untracked_ex(int64_t size, void (*dtor)(void*), void (*release)(void*),
                            int64_t kind, int64_t extra) {
    return rc_alloc_core(size, dtor, release, kind, extra, 1, 0);
}

/* 叶子形状但需要 unknown 探针识别的对象（dict[str, 标量]）：不进 GC
   堆链/新生代，但保留 rc_index 成员资格。见 rc_alloc_core 的 leaf 分支。 */
void* rc_alloc_leaf(int64_t size, void (*dtor)(void*), void (*release)(void*),
                    int64_t kind) {
    return rc_alloc_core(size, dtor, release, kind, 0, 0, 1);
}

void* rc_alloc_untracked(int64_t size, void (*dtor)(void*), void (*release)(void*),
                         int64_t kind) {
    return rc_alloc_untracked_ex(size, dtor, release, kind, 0);
}

void rc_link(PyAdamasRc* h) {
    if (rc_leaf_untracked(h)) {
        h->prev = NULL;
        h->next = NULL;
        h->marked = PYADAMAS_RC_UNTRACKED;
        gc_untracked_seen = 1;
        // 0.952：索引开启时仍要登记 —— unknown 探针（pa_unknown_is_heap）靠索引
        // 识别堆对象；漏登记会让容器里的这类值（kind0 小元组等）永不释放、
        // 判等走错分支。与下面 gc_leaf_mode 对字符串的处理同构。
        if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
            rc_index_put_hot(h);
        else if (rc_index_off == 0)
            rc_index_put_leaf(h);
        return;
    }
    // 索引叶子（str/bytes）：不进链、不进新生代、不参与 GC 记账，但必须
    // 留在存活堆索引里（unknown 探针的识别依据）。见 PYADAMAS_RC_LEAF。
    if (gc_leaf_mode &&
        (h->kind == PYADAMAS_RC_STR || h->kind == PYADAMAS_RC_CPYFLOAT ||
         h->kind == PYADAMAS_RC_ANYINT)) {
        h->prev = NULL;
        h->next = NULL;
        h->marked = PYADAMAS_RC_LEAF;
        gc_untracked_seen = 1;
        if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
            rc_index_put_hot(h);
        else if (rc_index_off == 0)
            rc_index_put_leaf(h);
        return;
    }
    h->prev = NULL;
    h->next = heap_head;
    if (heap_head) heap_head->prev = h;
    heap_head = h;
    /*（bt2）：单线程模式（M<=1 且非 per-M 堆）下 GC 记账计数器只有本线程
       读写，不需要 locked 指令 —— lock add 每次约 20 cycle，分配热路径上每个
       对象两次。M>1 并发（pa_rc_atomic_enabled）或 per-M 堆（多 M 共享这两个
       全局计数）保持原子实现，语义与改动前逐条相同。 */
    if (__builtin_expect(!rc_fastpath_on || pa_rc_atomic_enabled || pa_heap_per_m_fast, 0)) {
        __atomic_add_fetch(&gc_tracked_count, 1, __ATOMIC_RELAXED);
        if (pa_rc_kind_is_obj_payload(h->kind) || h->kind == PYADAMAS_RC_INSTANCE)
            __atomic_add_fetch(&gc_conservative_count, 1, __ATOMIC_RELAXED);
    } else {
        gc_tracked_count++;
        if (pa_rc_kind_is_obj_payload(h->kind) || h->kind == PYADAMAS_RC_INSTANCE)
            gc_conservative_count++;
    }
    // **内联判断 rc_index_off，避免热路径上的函数调用。**
    //
    // rc_index_put 内部第一件事就是 `if (rc_index_off || rc_index_readonly) return;`，
    // 但函数调用本身的代价（call/ret + 寄存器保存）还在。exact-RC 模式下
    // 索引全程关闭，这个调用纯属浪费 —— 实测 bench_rc_gen 有 65.6 万次分配，
    // rc_link 占 gprof 采样的 50%。
    if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
        rc_index_put_hot(h);
    young_add(h);
    gc_alloc_black(h);
}

void rc_unlink(PyAdamasRc* h) {
    if (h->marked & PYADAMAS_RC_UNTRACKED) {
        if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
            rc_index_del(h);
        else if (rc_index_off == 0)
            rc_index_del_leaf(h);
        return;
    }
    // 索引叶子不在堆链 / 新生代上，只需要撤销索引成员资格。
    if (h->marked & PYADAMAS_RC_LEAF) {
        if (rc_index_readonly && rc_index_off == 0) rc_index_del_leaf(h);
        else rc_index_del(h);
        return;
    }
    // 正常 RC 释放时把新生代 O(1) 摘掉；收集期间由收集器统一收尾。
    if (!gc_phase) {
        if (h->marked & PYADAMAS_RC_YOUNG) young_del(h);
        else old_bytes -= h->size + PYADAMAS_RC_HDR;
    }
    if (h->prev) h->prev->next = h->next;
    else heap_head = h->next;
    if (h->next) h->next->prev = h->prev;
    /*（bt2）：与 rc_link 同款快慢分支（单线程模式用普通读写）。 */
    if (__builtin_expect(!rc_fastpath_on || pa_rc_atomic_enabled || pa_heap_per_m_fast, 0)) {
        __atomic_sub_fetch(&gc_tracked_count, 1, __ATOMIC_RELAXED);
        if (pa_rc_kind_is_obj_payload(h->kind) || h->kind == PYADAMAS_RC_INSTANCE)
            __atomic_sub_fetch(&gc_conservative_count, 1, __ATOMIC_RELAXED);
    } else {
        gc_tracked_count--;
        if (pa_rc_kind_is_obj_payload(h->kind) || h->kind == PYADAMAS_RC_INSTANCE)
            gc_conservative_count--;
    }
    /* exact-RC 模式索引全程关闭：内联守卫省掉一次 call/ret（rc_link 已经这么做）。 */
    if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
        rc_index_del(h);
}

/* 0.303：把 untracked 对象补进 GC 堆链（kind0 小元组经 unknown 写入升级
   成 kind2 后有了堆出边，可能成环）。与 rc_alloc_core 的 tracked 分支同
   形态：清 UNTRACKED 位再 rc_link（堆链 + 索引 + 新生代）。young_add 不
   改 rc，gc_alloc_black 是占位空操作 —— 存活对象的引用计数不受影响。
   收集期间用户代码不运行，写入路径不会在 gc_phase 里调到这里；即使增量
   标记进行中，新入链对象不在本轮 gc_set 快照里，不会被清扫（与新生对象
   同一安全性论证，见 gc_alloc_black 注释）。已 tracked 时空操作。 */
void pa_rc_track(void* p) {
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (h->marked & PYADAMAS_RC_LEAF) {
        // 叶子形状的 dict 被写进堆值 / own 升级：先从索引里摘掉，再按
        // tracked 重新入链（rc_link 会重新 rc_index_put）。
        rc_index_del(h);
        h->marked = 0;
        rc_link(h);
        return;
    }
    if (!(h->marked & PYADAMAS_RC_UNTRACKED)) return;
    /* untracked 分配时已经 rc_index_put（unknown 探针需要），rc_link 里会
       再 put 一次。位图索引的 put 幂等，但 hash 索引（PYADAMAS_RC_INDEX=0/h）
       不查重 —— 重复入表后 free 只 del 一次，会留下一个永远命中的陈旧登记。
       与 LEAF 分支同口径：先摘旧登记，交给 rc_link 重新登记。 */
    rc_index_del(h);
    h->marked = 0;
    rc_link(h);
}

void* rc_alloc(int64_t size, void (*dtor)(void*), void (*release)(void*),
                      int64_t kind) {
    return rc_alloc_core(size, dtor, release, kind, 0, 0, 0);
}

void* rc_alloc_ex(int64_t size, void (*dtor)(void*), void (*release)(void*),
                      int64_t kind, int64_t extra) {
    return rc_alloc_core(size, dtor, release, kind, extra, 0, 0);
}

static void* rc_alloc_core(int64_t size, void (*dtor)(void*), void (*release)(void*),
                           int64_t kind, int64_t extra, int untracked, int leaf) {
    // 0.884：owner M 在任何分配点先排空跨 M 延迟释放队列（有内容才进入）。
    if (__builtin_expect(pa_heap_per_m_fast && pending_head(pa_heap()), 0))
        pa_heap_drain_pending(pa_heap());
    if (size < 0) panic_c("negative allocation size");
    // **热路径优化：把 GC 相关判断合并成一个全局标志。**
    //
    // 原来这里要读 gc_ready、heap_head、gc_incr_remaining、alloc_since_major、
    // alloc_since_gc、major_threshold、young_threshold —— 7 个全局变量。
    // bench_rc_gen 有 65 万次分配，这就是 455 万次内存访问。
    //
    // 合并成 gc_need_check：值为 0 时直接跳过整块（绝大多数分配的路径），
    // 非 0 时才进慢路径做完整判断。这个标志在「增量有待办」或「分配量接近
    // 阈值」时置 1，其余时候保持 0。
    // 0.696：热路径只读 gc_need_check 这一个全局（原来还连着读 gc_ready /
    // heap_head，三次 L1 命中在 1M 次分配上就是 300 万次 load）。后两个判断
    // 只在慢分支里才需要。
    if (__builtin_expect(__atomic_load_n(&gc_need_check, __ATOMIC_RELAXED), 0) && gc_ready && heap_head) {
        // **Go 的 mark assist：让分配方为 GC 付账。**
        //
        // 增量标记进行中时，每次分配推进一小步（有界预算），把一次几毫秒
        // 的停顿摊成几百次几十微秒的小步。这正是 Go 用 gcBgMarkWorker +
        // gcAssistAlloc 做的事，只是我们单线程，靠分配点天然分片。
        // **本地化优化：增量状态用「剩余步数」而非每次判断。**
        //
        // gc_incr_remaining > 0 表示还有待做的增量工作，每分配一次减一，
        // 归零时才真正调 gc_incr_step。这样热路径只有「读全局 + 减 + 判断」
        // 三条指令，没有函数调用。
        //
        // 实测 180_codepoint_perf：不加这层时 GC 开销 82ms（占总 46%），
        // 全是 gc_incr_step 的调用开销（GC 实际工作时间只有 0.007ms）。
        if (gc_incr_remaining > 0) {
            if (--gc_incr_remaining == 0) gc_incr_step();
        } else if (!gc_phase) {
            int need = (alloc_since_major >= major_threshold) ? 1
                     : (alloc_since_gc >= young_threshold ? 2 : 0);
            if (!pa_vt_gc_preempt_enabled()) {
                /* 默认路径（0.905 及以前）：只有主 M 收集，其它 M 的分配越过阈值也不收。 */
                if (need == 1) gc_collect(1);
                else if (need == 2) gc_collect(0);
                else __atomic_store_n(&gc_need_check, 0, __ATOMIC_RELAXED);
            } else if (pa_cur_m != 0) {
                /* 实验路径：GC 只由主 M 做；worker 越过阈值时把请求挂给主 M。 */
                int m = (int)pa_cur_m;
                if (need && m > 0 && m < 16)
                    atomic_store_explicit(&gc_remote_req[m], 1, memory_order_release);
                __atomic_store_n(&gc_need_check, 0, __ATOMIC_RELAXED);
            } else {
                /* 实验路径：主 M 代收各 worker 的请求（切 pa_cur_m 让 GC 记账/清扫落在目标堆）。 */
                for (int m = 1; m < 16; ++m) {
                    if (!atomic_exchange_explicit(&gc_remote_req[m], 0, memory_order_acq_rel)) continue;
                    int64_t saved = pa_cur_m;
                    gc_remote_collect_tls = 1;
                    pa_cur_m = m;
                    gc_collect(1);
                    pa_cur_m = saved;
                    gc_remote_collect_tls = 0;
                }
                if (need == 1) gc_collect(1);
                else if (need == 2) gc_collect(0);
                else __atomic_store_n(&gc_need_check, 0, __ATOMIC_RELAXED);
            }
            // 无动作就清标志：唯一的旧清除点是 gc_incr_finish，小堆同步
            // 收集从不走增量 → 标志首次置 1 后永久滞留，每次分配都白跑
            // 检查块（也挡住生成代码的元组内联快路径）。清掉是安全的：
            // 记账在每次被跟踪分配接近 7/8 阈值时重新置 1，增量启动也会
            // 置 1，触发时机不变。
        }
    }
    // 短字符串按 8 字节取整，freelist 里的块容量和档位严格对应。
    // extra 是尾部内联缓冲（小列表合并分配），计入块容量与 GC 记账。
    int64_t alloc_size = size + extra;
    /* 0.696：STR 的 8 字节取整原先是无条件算的（lea+and 每条分配都要付），
       移进下面 STR 分支内部，只对字符串付。 */
    PyAdamasRc* h = NULL;
#ifndef PYADAMAS_ALLOC_DEBUG
    /* 调试版（canary/guard）不复用池块：guard 的块是 mmap 的、不能进
       freelist；canary 版统一走 malloc 路径让每个块的 canary 位置一致。 */
    if (kind == PYADAMAS_RC_LIST && size == (int64_t)sizeof(PyAdamasList))
        /* 8 槽块先判：append 构建的列表（req==0）走这条，是热路径；
           4 槽块只服务请求容量 1..4 的字面量，多一次比较无所谓。 */
        h = extra == PYADAMAS_LIST_INLINE_BYTES ? list_inline_pool_get()
            : extra == PYADAMAS_LIST_INLINE4_BYTES ? list_inline4_pool_get()
            : list_pool_get();
    else if (kind == PYADAMAS_RC_STR) {
        if (size > 0 && size <= STR_POOL_MAX_SIZE) alloc_size = (size + 7) & ~(int64_t)7;
        h = str_pool_get(alloc_size);
    }
    else if (kind == PYADAMAS_RC_CPYFLOAT && size == (int64_t)sizeof(int64_t))
        h = float_box_pool_get();
    else if (kind == PYADAMAS_RC_DICT && size == (int64_t)sizeof(PyAdamasDict))
        h = dict_pool_get();
#if !PA_INST_POOL_OFF
    else if (kind == PYADAMAS_RC_INSTANCE && pa_inst_pool_on != 0 && size >= 8 &&
             size <= INST_POOL_MAX_SIZE && (size & 7) == 0)
        h = inst_pool_get(size);
#endif
#endif
    const int pooled = h != NULL;
    if (!h) {
        h = (PyAdamasRc*)PA_DBG_MALLOC(alloc_size);
        if (!h) panic_c("out of memory");
        h->size = (uint32_t)alloc_size;
        (void)dtor; (void)release;   /* 0.695：dtor/release 已移出 RC 头 */
        h->kind = (uint8_t)kind;
        /* 调试版：mode 2 在 canary 区尾部记录 size/kind 期望值。
           默认 rt.o 里这个宏展开成空操作。 */
        PA_DBG_HEAD_INIT(h);
    }
    // **池命中不重写 dtor/release/kind/size**：每个池按 kind 路由
    // （dec_slow / gc_free_body），同池块的这四个字段恒定 ——
    //   str_pool:        STR / NULL / NULL（str 分配点全在 rt_core，恒 NULL）
    //   list_pool(48):   LIST / list_destroy / list_gc_release
    //   list_inline4(80): LIST / list_destroy / list_gc_release
    //   list_inline(112):同上
    //   dict_pool:       DICT / dict_destroy / dict_gc_release
    // 运行期没有任何代码改写活对象的这四个头字段（已 grep 核实），
    // GC 清扫直接 free 不回池，所以复用块带着上一世的正确值。
    // 新增池化分配点必须维持「同池同 dtor/release/kind」不变量。
    h->rc = 1;
    // 0.883：owner M **总是**记录（跨 M 引用路由的前置：free/查询要按 owner 路由）；
    // 0.888：channel/vthread 句柄等跨 M 对象标记为「共享」，索引进共享表。
    // 0.902：共享对象保留 owner M（0xF000|m），最后一个引用落在别的 M 时也要路由回
    // owner —— 堆链/young_buf 是按分配 M 分离的，就地 unlink 会摘错堆。
    h->pad = (kind == PYADAMAS_RC_OBJ_CHAN || kind == PYADAMAS_RC_OBJ_VT)
                  ? (uint16_t)(PA_PAD_SHARED_BASE | (uint16_t)(pa_cur_m & 0xF))
                  : (uint16_t)pa_cur_m;
    if (mstat_on < 0) mstat_on = getenv("PYADAMAS_VT_STATS") ? 1 : 0;
    if (mstat_on) mstat_alloc_n[mstat_slot()]++;
    if (untracked) {
        // 调用方保证无出边、不成环：直接置 UNTRACKED，跳过 link/unlink
        // 往返（见 rc_alloc_untracked_ex 的说明）。
        h->prev = NULL;
        h->next = NULL;
        h->marked = PYADAMAS_RC_UNTRACKED;
        gc_untracked_seen = 1;
        /* 0.952：索引开启时仍要登记 —— pa_unknown_is_heap 在索引开启时只查
           索引；漏登记会让这类对象（kind0 小元组等）在 unknown 域被当成
           非堆（判等走错分支、容器里永不释放）。unlink 侧已配对删除。
           readonly 模式（不维护容器索引）同样要登记叶子，否则探针在
           这类模块里恒 false（静默错值）。 */
        if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
            rc_index_put_hot(h);
        else if (rc_index_off == 0)
            rc_index_put_leaf(h);
    } else if (kind == PYADAMAS_RC_STR && gc_untracked_leaves) {
        // exact-RC 默认模式：str 是叶子（与 rc_leaf_untracked 的判定一致），
        // 直接置 UNTRACKED。rc_link 里必然走到同一分支，这里内联掉那次
        // 函数调用 —— 40_map / str(int) / repr / format 分配字符串数千次。
        h->prev = NULL;
        h->next = NULL;
        h->marked = PYADAMAS_RC_UNTRACKED;
        gc_untracked_seen = 1;
        if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
            rc_index_put_hot(h);
        else if (rc_index_off == 0)
            rc_index_put_leaf(h);
    } else if (leaf && gc_leaf_mode) {
        // 调用方保证出边全是叶子/标量（dict[str, 标量]）：不可能成环，
        // 不进堆链/新生代；但要留在 rc_index 里，unknown 域的探针靠它
        // 识别「这是堆对象」。rc_alloc_leaf 的调用方负责在形状变化
        // （own 升级 / 装堆值）时用 pa_rc_track 重新入链。
        h->prev = NULL;
        h->next = NULL;
        h->marked = PYADAMAS_RC_LEAF;
        gc_untracked_seen = 1;
        if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
            rc_index_put_hot(h);
    } else {
        h->marked = 0;
        rc_link(h);
    }
    // 叶子对象不可能成环，exact-RC 模式下也不进链，不必驱动 GC 频率。
    // **分配计数只在 GC 启用时累加。**
    //
    // 原来这里无条件累加两个全局变量（每次分配 2 次内存读 + 2 次写 + 1 次
    // rc_leaf_untracked 调用）。实测 bench_rc_gen 有 65 万次分配，这块占
    // rc_alloc 总耗时的显著比例。
    //
    // gc_ready 为 0 时（GC 禁用）这些计数根本不会有人读 —— 直接跳过。
    //
    // **untracked 对象不入 GC 记账**：调用方保证无出边、不成环，生死全由
    // RC 管理，GC 永远收不到它们。让它们驱动 GC 频率纯属浪费 —— queue_sim
    // 实测 gc_runs=231 而 gc_freed=0，全是元组churn 触发的空收集。排除后
    // GC 只由被跟踪对象的分配量驱动（环只可能出现在被跟踪对象之间）。
    // 入口的 gc_need_check 检查块不受影响：untracked 分配点仍是 mark
    // assist / 收集的触发点，只是不再累加阈值计数。
    // 叶子（exact-RC 的 UNTRACKED / 非 exact 的 LEAF）都不驱动 GC 频率：
    // 它们不可能成环，GC 永远收不到，计数它们只会制造空收集。
    if (gc_ready && !untracked &&
        !(h->marked & (PYADAMAS_RC_UNTRACKED | PYADAMAS_RC_LEAF))) {
        alloc_since_gc += alloc_size + PYADAMAS_RC_HDR;
        alloc_since_major += alloc_size + PYADAMAS_RC_HDR;
        // 接近阈值时打开快速判断标志。用 7/8 作为提前量：真正的阈值比较
        // 只在最后 1/8 的分配上做。
        if (alloc_since_major >= (major_threshold - major_threshold / 8) ||
            alloc_since_gc >= (young_threshold - young_threshold / 8))
            __atomic_store_n(&gc_need_check, 1, __ATOMIC_RELAXED);
    }
    void* p = (char*)h + sizeof(PyAdamasRc);
    // LIST 不清零：三个构造点（pa_list_new / pa_list_new_filled /
    // pa_tuple_new_filled）都显式写满全部 6 个字段；data 缓冲只读
    // [0, len)，append/filled 先写后读，池块里的陈旧内容永远不会被
    // 读到。省掉每次列表/元组分配的一次 memset（queue_sim 热路径）。
    // STR 同样不清零：str_alloc_raw 显式写 pub/len/chash/data，
    // SSO 缓冲写到 data[len]（含结尾 NUL），之后只按 len 读；堆串路径
    // 还额外写 hash。短串分配在 str(int)/repr/format 上极热，省掉一次
    // memset@plt 调用。
    // DICT 也不清零：pa_dict_new 会写满全部字段，这里只需保证 entries
    // 为 NULL（新块/无缓冲池命中时它据此走 malloc 分支）。
    if (kind != PYADAMAS_RC_LIST && kind != PYADAMAS_RC_STR &&
        kind != PYADAMAS_RC_DICT)
        memset(p, 0, (size_t)alloc_size);
    // dict 池命中：把寄存的缓冲写回 payload。entries 非空是 pa_dict_new
    // 识别「带缓冲池命中」的判据；否则显式置空。
    if (kind == PYADAMAS_RC_DICT && pooled && dict_last_got.entries) {
        PyAdamasDict* d = (PyAdamasDict*)p;
        d->entries = dict_last_got.entries;
        d->order = dict_last_got.order;
        d->index = dict_last_got.index;
        d->cap = dict_last_got.cap;
        d->icap = dict_last_got.icap;
    } else if (kind == PYADAMAS_RC_DICT) {
        ((PyAdamasDict*)p)->entries = NULL;
    }
    // size 用调用方请求的字节数（不含 RC 头），和 ASan 报的口径一致，
    // 方便两边对照。alloc_size 是池化后的容量，会偏大。
    //
    // 诊断钩子放在这里、而不是 pa_rc_inc/dec：那两个函数会被内联到极热
    // 路径，多一次调用就改变寄存器分配（实测把 88_defaultdict 的 1.5 算成
    // 垃圾值）。rc_alloc 本来就要走 malloc/池，多一次调用无影响。
    // **热路径内联判断，避免每次分配都进 pa_diag_rc_alloc。**
    //
    // 原来无条件调用 pa_diag_rc_alloc，它内部再调 diag_rc_enabled() 读
    // 环境变量并判断。gprof 实测：bench_rc_gen 有 65.6 万次分配，
    // diag_rc_enabled 被调用 130.6 万次（alloc + free 各一次）。
    //
    // pa_diag_rc_on 是公开变量（-1 = 未初始化，0 = 关，1 = 开）。
    // 这里一次比较就能跳过，省掉函数调用 + 内部判断。 */
    if (__builtin_expect(pa_diag_rc_on != 0, 0)) pa_diag_rc_alloc(p, size, (int32_t)kind);
    return p;
}

// unknown 值的 print：先查堆探针判断是不是堆对象，命中就按真实类型
// 分派，否则按整数。探针与 dec_unknown 同一份判定（含 exact-RC 回退）。
// str 原样输出；unknown 域的 float 盒 / list / dict 走 pa_print_cpy_value
// （定义在下方）；int/bool 在 unknown 里分不开，保持按整数输出。
void pa_print_cpy_value(int64_t v) {
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind == PYADAMAS_RC_CPYFLOAT) {
        double d;
        memcpy(&d, (void*)(uintptr_t)v, sizeof d);
        pa_print_f64(d);
        return;
    }
    PyAdamasStr* s = pa_repr_any(v);
    pa_print_str(s);
    pa_rc_dec(s);
}
/* 0.899：print 语句级输出锁。M>1 并发模式下多个 M 同时 print 时，一条 print 由多段
   fwrite 组成（值、sep、end），没有锁会交错；recursive 是因为异常打印可能发生在
   已持锁的 print 里（同一线程）。M=1 模式完全无锁开销。 */
#if defined(_WIN32)
static CRITICAL_SECTION pa_out_cs;
static INIT_ONCE pa_out_once = INIT_ONCE_STATIC_INIT;
static BOOL CALLBACK pa_out_init_cb(PINIT_ONCE once, PVOID param, PVOID* ctx) {
    (void)once; (void)param; (void)ctx;
    InitializeCriticalSection(&pa_out_cs);
    return TRUE;
}
#else
static pthread_mutex_t pa_out_mutex;
static pthread_once_t pa_out_once = PTHREAD_ONCE_INIT;
static void pa_out_init(void) {
    pthread_mutexattr_t a;
    pthread_mutexattr_init(&a);
    pthread_mutexattr_settype(&a, PTHREAD_MUTEX_RECURSIVE);
    pthread_mutex_init(&pa_out_mutex, &a);
    pthread_mutexattr_destroy(&a);
}
#endif
void pa_print_lock(void) {
#if defined(_WIN32)
    if (pa_mt_concurrent_mode()) { InitOnceExecuteOnce(&pa_out_once, pa_out_init_cb, NULL, NULL); EnterCriticalSection(&pa_out_cs); }
#else
    if (pa_mt_concurrent_mode()) { pthread_once(&pa_out_once, pa_out_init); pthread_mutex_lock(&pa_out_mutex); }
#endif
}
void pa_print_unlock(void) {
#if defined(_WIN32)
    if (pa_mt_concurrent_mode()) LeaveCriticalSection(&pa_out_cs);
#else
    if (pa_mt_concurrent_mode()) pthread_mutex_unlock(&pa_out_mutex);
#endif
}

void pa_print_any(int64_t v) {
    if (pa_nanbox_on) {
        v = pa_nanbox_print_prep(v);
        if (!v) return;
    }
    if (pa_any_is_none(v)) {
        fputs("None", stdout);
        return;
    }
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)((uintptr_t)v - (uintptr_t)PYADAMAS_RC_HDR);
        if (h->kind == PYADAMAS_RC_STR) {
            pa_print_str((PyAdamasStr*)(uintptr_t)v);
            return;
        }
        /* unknown 域里的 Path 按 str(path) 打印（CPython print(Path) 口径），
           不再落到下面按机器字印指针。 */
        if (h->kind == PYADAMAS_RC_OBJ_PATH) {
            PyAdamasStr* ps = pa_path_str((PyAdamasPath*)(uintptr_t)v);
            pa_print_str(ps);
            pa_rc_dec(ps);
            return;
        }
        if (h->kind == PYADAMAS_RC_BIGINT) {
            PyAdamasStr* s = pa_big_str((PyAdamasBig*)(uintptr_t)v);
            pa_print_str(s);
            pa_rc_dec(s);
            return;
        }
        if (h->kind == PYADAMAS_RC_CPYFLOAT || h->kind == PYADAMAS_RC_LIST ||
            h->kind == PYADAMAS_RC_DICT) {
            pa_print_cpy_value(v);
            return;
        }
        /* 动态 JSON 的 null/bool 盒：print 按 Python 值语义印。 */
        if (h->kind == PYADAMAS_RC_JSONNULL) {
            fputs("None", stdout);
            return;
        }
        if (h->kind == PYADAMAS_RC_JSONBOOL) {
            fputs(*(int64_t*)(uintptr_t)v ? "True" : "False", stdout);
            return;
        }
        /* 与 None/0 区分的动态整数盒，按普通整数打印。 */
        if (h->kind == PYADAMAS_RC_ANYINT) {
            pa_print_i64(*(int64_t*)(uintptr_t)v);
            return;
        }
        /* P4（lang_gaps）：print(类对象) 按 <class '...'> 印（CPython 口径）。 */
        if (pa_is_class_obj((void*)(uintptr_t)v)) {
            PyAdamasStr* s = pa_class_repr((void*)(uintptr_t)v);
            pa_print_str(s);
            pa_rc_dec(s);
            return;
        }
        /* P4 块3（lang_gaps 门控开）：print(异常值) 印消息（CPython 口径）。 */
        if (pa_lang_gaps_rt && h->kind == PYADAMAS_RC_OBJ_EXCVALUE &&
            ((PyAdamasExcValue*)(uintptr_t)v)->magic == PYADAMAS_EXCVAL_MAGIC) {
            PyAdamasStr* s = pa_exc_value_str((PyAdamasExcValue*)(uintptr_t)v);
            pa_print_str(s);
            pa_rc_dec(s);
            return;
        }
        /* BUG-3：类实例走 str 语义（__str__ → __repr__ → <Name object>）。
           以前 unknown 槽里的实例落到下面按机器字印指针。 */
        if (h->kind == PYADAMAS_RC_INSTANCE) {
            PyAdamasStr* s = pa_instance_str((void*)(uintptr_t)v, 0);
            if (!s) s = pa_instance_default_str((void*)(uintptr_t)v);
            pa_print_str(s);
            pa_rc_dec(s);
            return;
        }
    }
    pa_print_i64(v);
}

/* 生成代码调用的是这两个符号（codegen 直接 emit call pa_rc_inc）。
   头文件里另有同名 static inline 版本供运行时内部使用 —— C 语言里
   static inline 不会产生外部符号，所以这里必须再定义一次。 */
void pa_rc_inc(void* p);
void pa_rc_dec(void* p);

/* 慢路径：只在统计模式或异常计数时进入。
   正常路径由头文件里的 pa_rc_inc 内联完成。 */
int pa_rc_atomic_enabled;   /* 0.895：M>1 并发模式下的共享对象原子 RC */

/* 四个热路径慢模式开关的合并快判位（见 rt_internal.h 的
   pa_rc_fast_mode_ok）。任何写那四个全局的地方都要调用一次本函数；
   GC 相位切换/并发模式开启/诊断与统计初始化都是低频事件。 */
int pa_rc_slow_mode = 1;   /* 初始化前保守走慢路径，序言会刷新 */

void pa_rc_mode_refresh(void) {
    /* 把 PYADAMAS_SUFFIX_ITUP_FAST=0 也并进来 —— self_suffix 的 hot 路径
       只判这一个合并位，=0 时整条 hot 路径关掉（回退慢路径、输出不变）。 */
    pa_rc_slow_mode = (pa_rc_stats_on_fast != 0 || pa_gc_phase_fast != 0 ||
                       pa_diag_rc_on != 0 || pa_rc_atomic_enabled != 0 ||
                       pa_rc_suffix_itup_fast == 0)
                          ? 1
                          : 0;
}

void pa_rc_inc_slow(void* p) {
    if (rc_stats_on) stat_rc_inc++;
    if (!p) return;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (h->rc == PYADAMAS_RC_IMMORTAL) return;
    if (h->rc <= 0) panic_c("refcount increment on a freed object");
    if (__builtin_expect(pa_rc_atomic_enabled, 0)) {
        __atomic_add_fetch(&h->rc, 1, __ATOMIC_SEQ_CST);
        return;
    }
    h->rc++;
}

/* ══════════════════════════════════════════════════════════════════════
 深链析构的迭代回灌（trashcan）
   ──────────────────────────────────────────────────────────────────────
   问题：容器析构是 C 递归。嵌套 list 的释放链是
       list_destroy → pa_rc_dec_heap_slice_fast → pa_rc_dec_slow → list_destroy
   每层约 3 个 C 帧。纯迭代构造 N 层嵌套 list 后 drop，N≈6 万（8 MiB
 主栈）即爆栈 SIGSEGV（实测 N=7 万崩、5 万 OK；gdb 17.4 万帧）。
   vthread 的 mmap 栈只有 256 KiB（runtime/rt_vthread.c 的 vt_stack_bytes），
   触发深度还要低一个数量级；退出路径（生成代码释放模块全局根）走同一条
   链，所以「活到进程退出」同样崩。静默崩溃可被用户数据触发，必须修。

   方案（照 CPython 的 trashcan）：dtor 递归深度达到
   RC_DESTROY_DEPTH_LIMIT 时不再递归调用 dtor，而是把**已归零待释放**
   对象压进本线程的显式栈；最外层释放体把深度降回 0 时再逐个弹出、重走
   同一份归零释放本体（rc_release_zeroed）。C 递归深度恒 ≤ LIMIT，
   总工作量保持线性。

   语义：
   - 引用计数不变：压栈对象 rc==0、**仍在 GC 堆链上**（延迟点选在
     rc_unlink 之前），且 trash 非空（⇔ 有未完成的 dtor 级联）期间禁止
     发起新的 GC 收集（见 gc_collect），所以 GC 永远看不到「已交给回灌
     栈、但还没析构」的半死对象；它的出边引用也照旧有效。
   - 析构顺序：链式结构（每层单子节点）与递归逐位相同；分叉结构只有
     **深度超过 LIMIT** 时，先被压栈的分支会晚于同一父节点里后处理的
     兄弟节点（与 CPython trashcan 同类的可观测差异，见 docs/arch/
     118-r54-rcdestroy.md）。
   - 退出路径、GC 收尾的 gc_pend 回灌都走同一道闸。

   顺带修掉一个既有 UAF（基线 master 可复现，ASan 实测 heap-use-after-free）：
   级联中途的 __del__ 里发生分配触发 major GC 时，会把这棵「父容器已摘链、
   子引用还挂在它缓冲里」的活跃子树当垃圾 free 掉，dtor 继续 dec 已释放块。
   现在 rc_destroy_depth > 0 期间（任何 dtor 级联中）不发起新收集，收集推迟
 到级联结束后的下一次分配。详见 docs/arch/118-r54-rcdestroy.md。
   ══════════════════════════════════════════════════════════════════════ */

/* 128 = 主栈 8 MiB / vthread 栈 256 KiB 都不会爆、且正常嵌套几乎不会
   触发的折中：实测 -O2 下每层约 150 B 的 C 栈、ASan 下更大，128 层连
   「ASan + 256 KiB vthread 栈」都还留着一个数量级余量。 */
#define RC_DESTROY_DEPTH_LIMIT 128

static PA_MT_TLS int rc_destroy_depth;   /* 当前 C 栈上未完成的 dtor 层数 */
static PA_MT_TLS int rc_drain_active;    /* 正在排空 trash（防重入 drain） */
static PA_MT_TLS PyAdamasRc** rc_trash;  /* 深度闸前压下的待释放对象（LIFO） */
static PA_MT_TLS int64_t rc_trash_len;
static PA_MT_TLS int64_t rc_trash_cap;

static void rc_release_zeroed(PyAdamasRc* h, void* p);

/* 压栈：只在深度闸命中（每 LIMIT 层一次）时调用，懒分配。 */
static void rc_trash_push(PyAdamasRc* h) {
    if (__builtin_expect(rc_trash_len == rc_trash_cap, 0)) {
        int64_t ncap = rc_trash_cap ? rc_trash_cap * 2 : 256;
        PyAdamasRc** ns = (PyAdamasRc**)realloc(rc_trash, sizeof(PyAdamasRc*) * (size_t)ncap);
        if (!ns) panic_c("out of memory");
        rc_trash = ns;
        rc_trash_cap = ncap;
    }
    rc_trash[rc_trash_len++] = h;
}

/* 深度回到 0 时排空 trash：弹出的对象直接重走归零释放本体。
   rc_release_zeroed 内部可能再压入新条目（它又递归到 LIMIT），while 续排。 */
static void rc_destroy_drain(void) {
    rc_drain_active = 1;
    while (rc_trash_len > 0) {
        PyAdamasRc* h = rc_trash[--rc_trash_len];
        rc_release_zeroed(h, (char*)h + PYADAMAS_RC_HDR);
    }
    rc_drain_active = 0;
}

/* 慢路径：计数归零时的真正释放，或收集期间的特殊处理。
   正常路径（rc 从 N 减到 N-1，N-1 > 0）由头文件里的 pa_rc_dec 内联完成。 */
void pa_rc_dec_slow(void* p) {
    /* 0.953：SSO 串「归零释放」的入口快判。生成代码对 str 临时值的
       dec 在 rc<=1 时直接调本函数；通用释放本体要先过统计/GC 阶段/原子 RC/
       per-M/弱引用钩子/诊断/__del__ 一整套门禁（实测每轮 65 Ir），而
       exact-RC 叶子模式下这些门禁全部是常量假、串也没有 dtor/码点索引。
       这里一次判完后直接按固定档位挂回 str_pool，与函数尾部已有的 SSO
       快分支逐位同语义；任一条件不成立就落回原路径，行为完全不变。
       （pa_str_sso_fast 已蕴含 mstat_on==0 / 诊断关闭 / 非 per-M / 非调试
       分配器；这里额外要求 rc_stats_on==0、非收集期、非原子 RC、无弱引用
       钩子 —— 它们都是入口序言之后仍可能变化的全局。） */
    if (__builtin_expect(p != NULL, 1)) {
        PyAdamasRc* fh = (PyAdamasRc*)p - 1;
        /* kind 放最前：非串对象的 rc_dec_slow 只多付 3 条比较就回落。 */
        if (__builtin_expect(fh->kind == PYADAMAS_RC_STR && pa_str_sso_fast &&
                                 (fh->marked & ~PYADAMAS_STR_SPECIAL) == PYADAMAS_RC_UNTRACKED &&
                                 fh->rc == 1 && pa_gc_phase_fast == 0 &&
                                 !pa_rc_atomic_enabled && pa_weak_hook == NULL,
                             0)) {
            if (fh->marked & PYADAMAS_STR_SPECIAL) {
                /* Inline strings cannot own a view or a Unicode index. */
                if (fh->size == sizeof(PyAdamasStr)) str_return_slot(fh);
                else str_pool_put(fh);
                return;
            }
            if (__builtin_expect(fh->size == (uint32_t)STR_SSO_OBJ_SIZE, 1)) {
                str_sso_free_fast(fh);
                return;
            }
            /* SSO 之外的池档小串（STR_INLINE_MAX < len，总大小 <= STR_POOL_MAX_SIZE）同
               理直落 str_pool：exact-RC 叶子下通用尾部的统计/诊断/__del__/
               unlink/dtor 门禁全是常量假，串恒无 dtor；超档由 str_pool_put
               内部判定直接 free。 */
            if (__builtin_expect(pa_alloc_fast != 0, 1)) {
                str_pool_put(fh);
                return;
            }
        }
        /* 8 槽内联 kind-0 列表（builder 是主要形态）的释放快路径：
           通用尾部只会做 untracked_index_del（索引关闭时 no-op）+ list_destroy
           （kind 0 无元素/无位图/内联缓冲 → 空操作）+ 挂回 list_inline_pool。
           形状被改坏（增长过 / 有元素种类 / 有位图）时落回通用路径。 */
        if (__builtin_expect(pa_alloc_fast && fh->kind == PYADAMAS_RC_LIST &&
                                 fh->marked == PYADAMAS_RC_UNTRACKED &&
                                 fh->rc == 1 &&
                                 fh->size == (uint32_t)((int64_t)sizeof(PyAdamasList) +
                                                        PYADAMAS_LIST_INLINE_BYTES) &&
                                 pa_gc_phase_fast == 0 && !pa_rc_atomic_enabled &&
                                 pa_weak_hook == NULL,
                             0)) {
            PyAdamasList* l = (PyAdamasList*)p;
            if (__builtin_expect(l->elem_kind == 0 && l->heap_bits == NULL &&
                                     l->data == list_inline_at(l), 1)) {
                fh->rc = 0;
                list_inline_pool_put(fh);
                return;
            }
        }
    }
    if (rc_stats_on) stat_rc_dec++;
    if (!p) return;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (h->rc == PYADAMAS_RC_IMMORTAL) return;
    if (gc_phase) {
        // 收集期间只调整计数或登记待释放的边，绝不重入释放。
        gc_phase_dec(h, p);
        return;
    }
    int atomic_zero = 0;
    if (__builtin_expect(pa_rc_atomic_enabled, 0)) {
        for (;;) {
            uint32_t cur = __atomic_load_n(&h->rc, __ATOMIC_ACQUIRE);
            if (cur > 1) {
                if (__atomic_compare_exchange_n(&h->rc, &cur, cur - 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return;
                continue;
            }
            if (cur == 1) {
                if (__atomic_compare_exchange_n(&h->rc, &cur, 0, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
                    atomic_zero = 1;
                    break;
                }
                continue;
            }
            panic_c("refcount decrement on a freed object");
        }
    }
    if (atomic_zero && pa_heap_per_m_fast && pa_rc_owner_m(h) != (int)pa_cur_m) {
        /* 原子模式下命中「外来 M 释放最后一个引用」：把计数恢复成 1 交给 owner
           的延迟释放队列（owner 会对 rc=1 走正常释放路径）。 */
        __atomic_store_n(&h->rc, 1, __ATOMIC_RELEASE);
        pa_heap_route_free(h);
        return;
    }
    if (!atomic_zero) {
        if (h->rc <= 0) panic_c("refcount decrement on a freed object");
    }
    // 0.884：per-M 模式下，外来 M 释放最后一个引用时不本地释放——对象还在 owner M 的
    // 堆链上，本地 unlink 会破坏链头；挂到 owner 的延迟释放队列，由 owner 正常释放。
    if (__builtin_expect(pa_heap_per_m_fast && h->rc == 1 &&
                         pa_rc_owner_m(h) != (int)pa_cur_m, 0)) {
        pa_heap_route_free(h);
        return;
    }
    if (atomic_zero || --h->rc == 0) {
        /* 深链闸：C 递归深度到顶、且对象自身带 dtor（会再 dec 子对象）
           时不再递归，压进显式栈交给最外层收尾时迭代释放。无 dtor 的对象
           没有出边、不可能递归，照旧直落本体。 */
        if (__builtin_expect(rc_destroy_depth >= RC_DESTROY_DEPTH_LIMIT, 0) &&
            pa_rc_dtor_of(h) != NULL) {
            rc_trash_push(h);
            return;
        }
        rc_release_zeroed(h, p);
    }
}

/* 归零释放本体（原 pa_rc_dec_slow 的 rc==0 分支，逐位搬出）。
   调用约定：h->rc == 0、不在收集期（gc_phase == 0）、非跨 M 路由对象。
   分出来是为了让深度闸的排空路径复用同一份逻辑（dtor/池/统计/诊断都
   只跑一次）。 */
static void rc_release_zeroed(PyAdamasRc* h, void* p) {
    void (*dtor)(void*) = pa_rc_dtor_of(h);
    /* SSO 串释放快路径（与 str_sso_alloc_fast 配对）：exact-RC 下字符串
       是 untracked leaf、dtor 恒 NULL、不进索引 —— 直接按固定档位挂回
       str_pool，省掉后面的归属统计/诊断/__del__/unlink/dtor 分派与
       str_pool_put 的通用入口（码点索引检查 + 档位计算）。先比 kind
       （非串对象一次比较就退出），统计/诊断开启或形状不符时照旧走通用
       路径，逐位同语义。 */
    if (__builtin_expect(h->kind == PYADAMAS_RC_STR, 1) &&
        __builtin_expect(pa_str_sso_fast && h->marked == PYADAMAS_RC_UNTRACKED &&
                             h->size == (uint32_t)STR_SSO_OBJ_SIZE &&
                             mstat_on == 0 && !rc_stats_on && pa_diag_rc_on == 0 &&
                             !pa_has_del_classes && pa_weak_hook == NULL,
                         1)) {
        str_sso_free_fast(h);
        return;
    }
    /* __del__ 的保活引用与「至多一次析构」。归零释放到这里时 rc==0，
       直接交给用户 __del__ 会让其中的 retain（alias=self / append(self)）
       命中 freed 检测。先补一份临时引用（0→1）再调用，返回后撤掉：仍有引用
       ⇒ 已复活，保持堆链/索引登记，不跑字段 dtor、不回池、不计 free 统计。
       DEL_CALLED 调用前置位，复活对象再次归零不再进用户析构。原子/普通模式
       分别读写；复活早退同样回退深度闸计数并尝试排空。 */
    int depth_held = 0;
    if (h->kind == PYADAMAS_RC_INSTANCE && pa_has_del_classes &&
        !(h->marked & PYADAMAS_RC_DEL_CALLED) && !pa_in_user_del &&
        pa_instance_dunder_fn(p, 3) != NULL) {
        if (dtor) { rc_destroy_depth++; depth_held = 1; }
        h->marked |= PYADAMAS_RC_DEL_CALLED;
        int is_atomic = pa_rc_atomic_enabled;
        if (is_atomic) __atomic_store_n(&h->rc, 1, __ATOMIC_SEQ_CST);
        else h->rc = 1;
        pa_instance_call_del(p);
        int64_t after = is_atomic
                            ? (int64_t)__atomic_sub_fetch(&h->rc, 1, __ATOMIC_SEQ_CST)
                            : (int64_t)--h->rc;
        if (after > 0) {
            if (depth_held) {
                rc_destroy_depth--;
                if (__builtin_expect(rc_destroy_depth == 0 && !rc_drain_active &&
                                         rc_trash_len != 0, 0))
                    rc_destroy_drain();
            }
            return;
        }
    }
    /* __del__ 内目标仍可见，且可能复活。仅在确认最终死亡后、拆字段或回池前
       通知旁表；也覆盖 __del__ 内新建的弱引用。 */
    if (__builtin_expect(pa_weak_hook != NULL, 0)) pa_weak_hook(p);
    // 0.865：释放归属统计（owner != 当前 M = 跨 M 释放，per-M 隔离堆的硬约束）。
    if (mstat_on > 0) {
        int msl = mstat_slot();
        mstat_free_n[msl]++;
        if ((int)h->pad != msl) mstat_cross_n[msl]++;
    }
    if (rc_stats_on) stat_rc_free++;
    if (__builtin_expect(pa_diag_rc_on != 0, 0)) pa_diag_rc_free(p, (int32_t)h->kind);
    // **干净内联整型元组**（marked 含 ITUPLE）—— LIST 命中后整块挂回
    // 专用池。形状由不变量保证（专用池只收这种块、变异入口清标记），无需
    // 逐项检查；旧路径（marked 恰为 UNTRACKED 的其它元组）留在下面。
    if (h->kind == PYADAMAS_RC_LIST && (h->marked & PYADAMAS_RC_ITUPLE)) {
        /* 已知缺口：ITUPLE 元组的 rc_index 登记（pa_tuple_inline_finish）
 在前就没有配套撤销，这里保持原口径以免 queue_sim 的
           1.7M 次元组释放每块多付一条索引检查。取消登记需要同时把
           pa_tuple_inline_finish 的登记改成「仅 unknown 探针真的需要时」
           （编译期口径），不在本轮范围。 */
        h->rc = 0;
        tuple_itup_pool_put(h);
        return;
    }
    // **untracked 小元组释放快路径**：kind 0 + 无位图 + 内联缓冲时
    // list_destroy 是空操作（无元素可 dec、无位图可 free、无外部
    // 缓冲可还），整块直接挂回内联池，省一次函数调用 + 三个分支。
    // 条件不满足（增长过 / 混合种类）照走 dtor 原路径。
    if (h->kind == PYADAMAS_RC_LIST && (h->marked & PYADAMAS_RC_UNTRACKED)) {
        PyAdamasList* l = (PyAdamasList*)p;
        /* untracked 列表（kind0/4）在分配时进过 rc_index —— unknown
           探针（pa_unknown_is_heap）在索引维护模式下只查索引，漏登记会把
           堆对象判成非堆。释放时必须与 tracked 一样撤销登记：池块在复用
           前，陈旧登记会让探针对已释放地址命中，借用引用/整数巧合一旦
           指向它就会对 rc==0 的块再 dec。索引关闭/只读时根本没登记，
           内联守卫掉整个调用（index-off 程序 1 条可预测分支）。
 ITUPLE 元组的快路径不在此列：那是前的既有登记口径，
           其陈旧登记录入已知缺口（见下方 ITUPLE 分支注释）。 */
        untracked_index_del(h);
        if (h->size == (int64_t)sizeof(PyAdamasList) + PYADAMAS_LIST_INLINE_BYTES) {
            if (l->elem_kind == 0 && !l->heap_bits && l->data == list_inline_at(l)) {
                list_inline_pool_put(h);
                return;
            }
        } else if (h->size == (int64_t)sizeof(PyAdamasList) + PYADAMAS_LIST_INLINE4_BYTES) {
            if (l->elem_kind == 0 && !l->heap_bits && l->data == list_inline_at(l)) {
                list_inline4_pool_put(h);
                return;
            }
        }
    }
    // **untracked leaf 不在堆链上，跳过 rc_unlink 的函数调用。**
    //
    // rc_unlink 的第一行就是 `if (h->marked & UNTRACKED) return;`，
    // 但函数调用本身（call/ret + 寄存器保存）已经付了。exact-RC 模式下
    // 字符串/range/struct 全是 untracked leaf —— bench_rc_gen 的 65 万次
    // 释放里绝大多数是字符串，每次省一次 61 条指令的函数调用。
    /* dtor 级联深度只统计「带 dtor 的对象」——只有它们会再 dec
       子对象。深度闸命中时由上面的 pa_rc_dec_slow 压栈，不走到这里。 */
    if (dtor && !depth_held) rc_destroy_depth++;
    if (!(h->marked & PYADAMAS_RC_UNTRACKED)) rc_unlink(h);
    else untracked_index_del(h);   /* untracked 的配对撤销，见上方列表快路径 */
    if (dtor) dtor(p);
    if (dtor) {
        rc_destroy_depth--;
        /* 深度回到 0：把闸前压下的对象在本帧（仍是原来那个最外层释放
           调用）里迭代排空，池回收放在其后 —— 与递归版「子先于父回池」
           的顺序一致。drain 内部再触发的排空由 rc_drain_active 挡住。 */
        if (__builtin_expect(rc_destroy_depth == 0 && !rc_drain_active &&
                                 rc_trash_len != 0, 0))
            rc_destroy_drain();
    }
    if (h->kind == PYADAMAS_RC_STR) str_pool_put(h);
    else if (h->kind == PYADAMAS_RC_CPYFLOAT) float_box_pool_put(h);
    else if (h->kind == PYADAMAS_RC_LIST && h->size == (int64_t)sizeof(PyAdamasList))
        list_pool_put(h);
    else if (h->kind == PYADAMAS_RC_LIST &&
             h->size == (int64_t)sizeof(PyAdamasList) + PYADAMAS_LIST_INLINE_BYTES)
        list_inline_pool_put(h);
    else if (h->kind == PYADAMAS_RC_LIST &&
             h->size == (int64_t)sizeof(PyAdamasList) + PYADAMAS_LIST_INLINE4_BYTES)
        list_inline4_pool_put(h);
    else if (h->kind == PYADAMAS_RC_DICT && h->size == (int64_t)sizeof(PyAdamasDict))
        dict_pool_put(h);
#if !PA_INST_POOL_OFF
    else if (h->kind == PYADAMAS_RC_INSTANCE && inst_pool_put(h)) {
        /* 实例块归 slab 池（见 inst_pool_* 的约束说明）。 */
    }
#endif
    else PA_DBG_FREE(h);
}

/* kind-1 区间批量释放的快路径本体。调用方已确认四条模式开关全 0。
   与 pa_rc_dec_heap_batch 原来内联在循环里的逻辑逐位一致；抽出来是为了让
   pa_list_self_suffix 的「丢前缀 + 丢后缀」两段只做一次模式检查、一次调用
   （见 pa_rc_dec_heap_batch_ranges）。 */
void pa_rc_dec_heap_slice_fast(int64_t* vals, int64_t n) {
    int64_t i = 0;
    /* 连续 4 个元素都「空 / 永生」时整组跳过（单字符 join 的列表元素
       全是驻留单字节串：每元素 ~10.2 Ir -> ~7 Ir）。遇到第一个需要真处理
       的元素就交回通用循环（该组会被重查一遍，语义不变）。
       PYADAMAS_DEC_IMM4=0 回退。 */
    if (__builtin_expect(pa_rt_dec_imm4 != 0, 1)) {
        for (; i + 4 <= n; i += 4) {
            const int64_t* q = vals + i;
            int64_t v = q[0];
            if (v && ((const PyAdamasRc*)(uintptr_t)v - 1)->rc != PYADAMAS_RC_IMMORTAL) break;
            v = q[1];
            if (v && ((const PyAdamasRc*)(uintptr_t)v - 1)->rc != PYADAMAS_RC_IMMORTAL) break;
            v = q[2];
            if (v && ((const PyAdamasRc*)(uintptr_t)v - 1)->rc != PYADAMAS_RC_IMMORTAL) break;
            v = q[3];
            if (v && ((const PyAdamasRc*)(uintptr_t)v - 1)->rc != PYADAMAS_RC_IMMORTAL) break;
        }
    }
    for (; i < n; ++i) {
        int64_t v = vals[i];
        if (!v) continue;
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)v - 1;
        /* 先判 rc==1 再判 kind/marked —— rc==1 是 kind-1 批量释放的
           主流形态（列表独占元素；queue_sim 的 1.742M 次元组释放全命中），
           而 immortal / rc>1 / rc<=0 三种通用检查对 rc==1 恒为假。重排后热
           元素少 3~4 条比较，少数 rc!=1 的元素落到下面按**原顺序**处理，
           语义逐位不变（immortal=0x80000000、rc>1、rc<=0 都不等于 1）。 */
        if (__builtin_expect(h->rc == 1, 1)) {
            // rc == 1：untracked 小元组直接挂回内联池（条件与 dec_slow 一致）。
            // 两个字段相邻（kind/marked 各 1 字节）：合成一次 16 位比较，要求
            // kind==LIST 且 marked 恰为 UNTRACKED。marked 还带其它位的块会落到
            // 逐元素慢路径（只是少一次池化，语义不变）。
            uint16_t kind_marked;
            memcpy(&kind_marked, (const char*)h + offsetof(PyAdamasRc, kind),
                   sizeof kind_marked);
            // 干净内联整型元组（LIST + UNTRACKED|ITUPLE）：一次 16 位比较命中后
            // 直接挂回专用池 —— 跳过 size/elem_kind/heap_bits/data 四项检查
            // （专用池只收这种形状，见 rt_internal.h 的 PYADAMAS_RC_ITUPLE 不变量）。
            if (kind_marked == (uint16_t)(PYADAMAS_RC_LIST |
                                          ((PYADAMAS_RC_UNTRACKED | PYADAMAS_RC_ITUPLE) << 8))) {
                /* 已知缺口：ITUPLE 元组的索引登记不撤销（前既有口径，
                   见 pa_rc_dec_slow 同分支说明；queue_sim 的热路径）。
 核对：queue_sim 这类「编译期无 unknown 域」的程序根本不
                   登记（codegen 的 pa_tuple_inline_finish 调用被整段省掉），
                   本分支不付索引成本。 */
                h->rc = 0;
                tuple_itup_pool_put(h);
                continue;
            }
            if (kind_marked == (uint16_t)(PYADAMAS_RC_LIST | (PYADAMAS_RC_UNTRACKED << 8))) {
                /* untracked 块进过 rc_index，释放前要与 tracked 一样撤销登记。
                   索引维护开启时交回 pa_rc_dec_slow（同款配对撤销 + 入池），
                   避免在批量热循环里多一个可能带 call 的冷分支改变寄存器分配；
                   index-off/readonly（绝大多数基准）照旧走下面的内联池化。 */
                if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 0)) {
                    pa_rc_dec_slow((void*)(uintptr_t)v);
                    continue;
                }
                if (h->size == (int64_t)sizeof(PyAdamasList) + PYADAMAS_LIST_INLINE_BYTES) {
                    PyAdamasList* t = (PyAdamasList*)(h + 1);
                    if (t->elem_kind == 0 && !t->heap_bits && t->data == list_inline_at(t)) {
                        // 必须归零再入池：池块的不变量是 rc==0（dec_slow 的
                        // 「dec on freed」panic 靠它挡二次释放；留着 rc==1 会让
                        //  stray dec 静默二次 free → 池里出现重复块 → 两个活对象
                        // 共享一块内存）。0.274 引入时漏了这一步。
                        h->rc = 0;
                        list_inline_pool_put(h);
                        continue;
                    }
                } else if (h->size == (int64_t)sizeof(PyAdamasList) + PYADAMAS_LIST_INLINE4_BYTES) {
                    PyAdamasList* t = (PyAdamasList*)(h + 1);
                    if (t->elem_kind == 0 && !t->heap_bits && t->data == list_inline_at(t)) {
                        h->rc = 0;
                        list_inline4_pool_put(h);
                        continue;
                    }
                }
            }
            pa_rc_dec_slow((void*)(uintptr_t)v);
            continue;
        }
        if (h->rc == PYADAMAS_RC_IMMORTAL) continue;
        if (h->rc > 1) {
            h->rc--;
            continue;
        }
        panic_c("refcount decrement on a freed object");
    }
}

void pa_rc_dec_heap_batch(int64_t* vals, int64_t n) {
    if (__builtin_expect(pa_rc_stats_on_fast != 0 || pa_gc_phase_fast != 0 ||
                         pa_diag_rc_on != 0 || pa_rc_atomic_enabled != 0, 0)) {
        for (int64_t i = 0; i < n; ++i) pa_rc_dec((void*)(uintptr_t)vals[i]);
        return;
    }
    pa_rc_dec_heap_slice_fast(vals, n);
}

/* base 上两段区间各批量释放一次（pa_list_self_suffix 的丢前缀 + 丢后缀）：
   模式检查只做一次、快路径只进一次（原先每段一次 pa_rc_dec_heap_batch 调用 +
   一次模式检查）。语义与逐段调用逐位一致。 */
void pa_rc_dec_heap_batch_ranges(int64_t* base, int64_t a0, int64_t b0, int64_t a1,
                                 int64_t b1) {
    if (b0 <= a0 && b1 <= a1) return;
    if (__builtin_expect(pa_rc_stats_on_fast != 0 || pa_gc_phase_fast != 0 ||
                         pa_diag_rc_on != 0 || pa_rc_atomic_enabled != 0, 0)) {
        for (int64_t i = a0; i < b0; ++i) pa_rc_dec((void*)(uintptr_t)base[i]);
        for (int64_t i = a1; i < b1; ++i) pa_rc_dec((void*)(uintptr_t)base[i]);
        return;
    }
    if (b0 > a0) pa_rc_dec_heap_slice_fast(base + a0, b0 - a0);
    if (b1 > a1) pa_rc_dec_heap_slice_fast(base + a1, b1 - a1);
}

/* 表达式临时值栈：每个新堆值在产生时带着 rc=1 入栈，语句/循环/函数
   边界按 mark 统一释放。这样不需要做活跃性分析，也不会漏掉某条路径。
   入栈不增加计数——栈接管的是「产生者」本来就持有的那一个引用。 */
/* 0.852（P2）：temp 栈是「执行中 vthread」的状态；P1 由全局串行语义保证同一时刻只有一个 M 跑用户代码，
   做成 __thread 后每 M 各一份，切换 vthread 时仍由 vt_save_globals/vt_load_globals 搬进搬出。
    M=1 语义不变。 */
PA_MT_TLS void** temp_stack;
PA_MT_TLS int64_t temp_len;
PA_MT_TLS int64_t temp_cap;
PA_MT_TLS int64_t pa_dyn_boxret;  /* 0.864：间接调用收 unknown 结果时装箱 float 返回值 */


PA_MT_TLS int64_t pa_dyn_argbox;  /* 0.864：本次间接调用的 float 实参已装箱 */
PA_MT_TLS int64_t pa_dyn_ret_f64;  /* 0.908（C1）：调用点要求把返回值直接给成 double 位模式 */

int64_t pa_rc_mark(void) { pa_any_stats_init(); return temp_len; }


void pa_rc_temp(void* p) {
    if (rc_stats_on) stat_rc_temp++;
    if (!p) return;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (h->rc == PYADAMAS_RC_IMMORTAL) return;
    if (temp_len == temp_cap) {
        int64_t ncap = temp_cap ? temp_cap * 2 : 64;
        void** ns = (void**)realloc(temp_stack, sizeof(void*) * (size_t)ncap);
        if (!ns) panic_c("out of memory");
        temp_stack = ns;
        temp_cap = ncap;
    }
    temp_stack[temp_len++] = p;
    if (pa_diag_rc_on > 0) pa_diag_temp("push", p, temp_len);
}

void pa_rc_cleanup(int64_t mark) {
    if (rc_stats_on) stat_rc_cleanup++;
    // **快速返回：栈水位没变时什么都不用做。**
    //
    // 实测 bench_rc_gen：cleanup 被调用 65.6 万次，但 temp 只 push 了 55 万次
    // —— 至少 10 万次 cleanup 是空操作（`temp_len == mark`）。
    // 原来这些也要走边界检查 + while 判断；提到最前面一次比较就能返回。
    //
    // 用 unsigned 比较同时覆盖 mark < 0（转成巨大值）和 mark > temp_len 两种
    // 非法情况 —— 但为了保留原来的 panic 语义，正常路径只比较相等。
    if (__builtin_expect((uint64_t)mark == (uint64_t)temp_len, 0)) return;
    if (mark < 0 || mark > temp_len) panic_c("invalid temporary stack mark");
    while (temp_len > mark) {
        void* q = temp_stack[--temp_len];
        if (pa_diag_rc_on > 0) pa_diag_temp("pop", q, temp_len);
        pa_rc_dec(q);
    }
}

/* 把临时栈上的一个新值取走：所有权转给槽/字段/返回值，cleanup 不再
   释放它。降级器只在「刚产生、未被别名」的值上调用，所以最多命中一次；
   从后往前找，允许中间还夹着别的临时值。 */
void pa_rc_temp_take(void* p) {
    if (rc_stats_on) stat_take_calls++;
    if (!p) return;
    // 0.286：永生值从不入栈（pa_rc_temp 跳过），无可取 —— 省掉整条
    // 栈扫描。str_build 的字符串 take 原来每次白扫一遍。
    PyAdamasRc* hh = (PyAdamasRc*)p - 1;
    if (hh->rc == PYADAMAS_RC_IMMORTAL) return;
    // **栈顶快速路径**：最常见的模式是「刚 push 就 take」（容器构造时
    // 每个元素都这样），这时 p 就在栈顶，一次比较就能命中。
    //
    // 实测 bench_rc_gen：30 万次 take 共 75 万步，平均 2.5 步 —— 说明
    // 有相当一部分不在栈顶。拆出栈顶检查后，那部分仍走原循环，但栈顶
    // 命中的不用进循环（省掉循环变量初始化、边界判断）。
    if (temp_len > 0 && temp_stack[temp_len - 1] == p) {
        --temp_len;
        if (rc_stats_on) stat_take_steps++;
        return;
    }
    for (int64_t i = temp_len - 2; i >= 0; --i) {
        if (rc_stats_on) stat_take_steps++;
        if (temp_stack[i] == p) {
            temp_stack[i] = temp_stack[--temp_len];
            return;
        }
    }
}

/* unknown 值入临时栈：先按 RC 索引确认是堆对象，再接管调用者的引用。
   unknown 里可能是整数，直接 pa_rc_temp 会按指针读头部。 */
void pa_rc_temp_unknown(int64_t v) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    if (!v) return;
    /* 与 inc/dec_unknown 同一份判定（P3-1b）：exact-RC 模式下 leaf 也要
       能入临时栈，否则产生者那份引用无人接管（同族所有权洞）。 */
    if (!pa_unknown_is_heap(v)) return;
    pa_rc_temp((void*)(uintptr_t)v);
}

/* 程序退出前由入口函数调用：临时栈此时已经清空，把栈本身的存储还掉。 */
void pa_rc_shutdown(void) {
    // 临时栈里可能还有残留：正常路径上每个 mark/cleanup 都配对，
    // 但进程退出前若栈非空（顶层表达式的临时值、异常展开中途退出等），
    // 直接 free(temp_stack) 会让那些对象的引用计数永远停在 1 ——
    // 它们是 untracked leaf（exact-RC 模式下不在 GC 堆链上），只能靠
    // RC 释放，于是永久泄漏。
    //
    // ASan 实测 53_json 泄漏 96 字节（inline 短串，栈指向 pa_json_dumps）。
    while (temp_len > 0) pa_rc_dec(temp_stack[--temp_len]);
    free(temp_stack);
    temp_stack = NULL;
    temp_len = 0;
    temp_cap = 0;
    pa_any_stats_dump();
}

/* ── 闭包 ─────────────────────────────────────────────────────── */

/* 闭包负载 = [code, n_caps, cell0, cell1…]。
   code 是静态代码地址（不是堆指针）；cell 是单元素 list，闭包持有引用。 */
void closure_destroy(void* p) {
    int64_t* c = (int64_t*)p;
    for (int64_t i = 0; i < c[1]; ++i) pa_rc_dec((void*)c[2 + i]);
}

void closure_gc_release(void* p) {
    int64_t* c = (int64_t*)p;
    for (int64_t i = 0; i < c[1]; ++i) pa_gc_unref_child((void*)c[2 + i]);
}

void* pa_closure_new(int64_t code, int64_t n_caps) {
    if (n_caps < 0) panic_c("negative closure capture count");
    void* p = rc_alloc(16 + 8 * n_caps, closure_destroy, closure_gc_release,
                       PYADAMAS_RC_CLOSURE);
    ((int64_t*)p)[0] = code;
    ((int64_t*)p)[1] = n_caps;
    return p;
}

/* A string leaf has no GC edges; its dormant links can hold a small value. */
#define STR_INLINE_MAX PYADAMAS_STR_INLINE_MAX

/* ── UTF-8 工具 ────────────────────────────────────────────────
   码点数 = 非续字节（(b & 0xC0) != 0x80）的个数。对合法 UTF-8 精确，
   对非法字节也安全（「每个非续字节算 1 码点」的宽松定义），永远不会
   越界或返回负值——二进制文件读进来的字节直通串靠这条兜住。 */
/* 数 UTF-8 码点数。
 *
 * 原实现逐字节判断「是否续字节（0b10xxxxxx）」，n 次循环 + n 次分支。
 * 实测这是 `text.split()` 的主要开销：text 有 880 字节、拆成 160 个词，
 * 每个词都调一次 str_new → str_seal → 这里，累计扫 880 次。
 *
 * **本地化优化：先按机器字批量判断「整块是否全 ASCII」。**
 * 纯 ASCII 时码点数 == 字节数，直接跳过逐字节扫描。英文文本绝大多数
 * 是这种情况（基准里 text.split() 的每个词都是）。
 *
 * 判断方法：取 8 字节，检查最高位是否全为 0。`(w & 0x8080808080808080) == 0`
 * 一次位运算就能排除 8 个字节。命中后整块直接算 8 个码点。 */
int64_t str_count_cp(const char* p, int64_t n) {
    int64_t k = 0;
    int64_t i = 0;
    // 8 字节批量：整块全 ASCII 时直接 +8。
    while (i + 8 <= n) {
        uint64_t w;
        memcpy(&w, p + i, sizeof w);
        if (w & 0x8080808080808080ULL) break;   /* 有非 ASCII，退回逐字节 */
        k += 8;
        i += 8;
    }
    // 剩余（或遇到非 ASCII 之后）逐字节处理。
    for (; i < n; ++i)
        if (((unsigned char)p[i] & 0xC0) != 0x80) ++k;
    return k;
}

/* 首字节 b 领起的 UTF-8 序列长度；非法首字节按 1 处理（宽松兜底）。 */
int str_seq_len(unsigned char b) {
    if (b < 0x80) return 1;
    if ((b & 0xE0) == 0xC0) return 2;
    if ((b & 0xF0) == 0xE0) return 3;
    if ((b & 0xF8) == 0xF0) return 4;
    return 1;
}

/* 非 ASCII 串的懒码点边界索引：实现与设计说明在 runtime/rt_str.c
   （str_cp_to_byte / str_cp_index_*）。放那边是为了不让 rt_core.c
   继续变长 —— 实测这个 TU 的长度会改变 GCC 对 pa_heap/rc 热路径的
   内联决策（见 pa_heap 注释）；释放路径用的 str_cp_index_free 留在本文件。 */

/* 从字节偏移 off 起取一个码点（返回码点值，*plen 填字节数）。 */
uint32_t str_cp_at(const PyAdamasStr* s, int64_t off, int* plen) {
    const unsigned char* p = (const unsigned char*)s->data + off;
    unsigned char b = p[0];
    int n = str_seq_len(b);
    int64_t remain = s->len - off;
    if (n > remain) n = (int)(remain > 0 ? remain : 1);
    uint32_t cp;
    switch (n) {
        case 2: cp = ((uint32_t)(b & 0x1F) << 6) | (uint32_t)(p[1] & 0x3F); break;
        case 3:
            cp = ((uint32_t)(b & 0x0F) << 12) | ((uint32_t)(p[1] & 0x3F) << 6) |
                 (uint32_t)(p[2] & 0x3F);
            break;
        case 4:
            cp = ((uint32_t)(b & 0x07) << 18) | ((uint32_t)(p[1] & 0x3F) << 12) |
                 ((uint32_t)(p[2] & 0x3F) << 6) | (uint32_t)(p[3] & 0x3F);
            break;
        default: cp = b; n = 1; break;
    }
    if (plen) *plen = n;
    return cp;
}

/* 从字节偏移 off 回退到「前一个码点」的首字节（负步长切片用）。
   off == 0 时返回 0（调用方保证不会用到）。 */
int64_t str_prev_cp(const PyAdamasStr* s, int64_t off) {
    if (off <= 0) return 0;
    int64_t b = off - 1;
    while (b > 0 && ((unsigned char)s->data[b] & 0xC0) == 0x80) --b;
    return b;
}

/* 码点 -> UTF-8 字节数。 */
int str_cp_bytes(uint32_t cp) {
    if (cp < 0x80) return 1;
    if (cp < 0x800) return 2;
    if (cp < 0x10000) return 3;
    return 4;
}

/* 码点 -> UTF-8 字节串（写入 out，返回字节数）。 */
int str_cp_encode(uint32_t cp, char* out) {
    if (cp < 0x80) {
        out[0] = (char)cp;
        return 1;
    }
    if (cp < 0x800) {
        out[0] = (char)(0xC0 | (cp >> 6));
        out[1] = (char)(0x80 | (cp & 0x3F));
        return 2;
    }
    if (cp < 0x10000) {
        out[0] = (char)(0xE0 | (cp >> 12));
        out[1] = (char)(0x80 | ((cp >> 6) & 0x3F));
        out[2] = (char)(0x80 | (cp & 0x3F));
        return 3;
    }
    out[0] = (char)(0xF0 | (cp >> 18));
    out[1] = (char)(0x80 | ((cp >> 12) & 0x3F));
    out[2] = (char)(0x80 | ((cp >> 6) & 0x3F));
    out[3] = (char)(0x80 | (cp & 0x3F));
    return 4;
}

/* ── 构造 API ──────────────────────────────────────────────────
   契约：str_alloc_raw 只分配并把 pub 置 -1（哨兵），调用方填完字符区
   必须调 str_seal（扫描算码点数）或 str_seal_n（已知码点数，O(1)）。
   漏了 seal 的对象 pub 会停在 -1，len() 立刻能看出来；PYADAMAS_STR_DEBUG=1
   时消费者会 panic 而不是静默算错。 */
/* On a leaf the two unused links hold either 15 bytes + NUL or the
   lazy Unicode index. Full GC needs those links: store short bytes in
   the tail, or reserve one pointer before a longer tail instead. */
static inline __attribute__((always_inline)) PyAdamasStr* str_allocate(int64_t len, int64_t cap) {
    if (len < 0) panic_c("negative string length");
    const int leaf = gc_untracked_leaves || gc_leaf_mode;
    const int small = len <= STR_INLINE_MAX;
    PyAdamasStr* s;
    char* bytes;
    if (small && cap == len && str_sso_fast_ok() && (s = str_sso_alloc_fast())) {
        bytes = ((PyAdamasRc*)s - 1)->str_inline;
    } else if (str_slab_on && (uint64_t)cap < STR_SLAB_CLASSES*16 && cap >= len &&
        !pa_rc_atomic_enabled && !__atomic_load_n(&gc_need_check, __ATOMIC_RELAXED)) {
        unsigned c = (unsigned)cap >> 4;
        PyAdamasRc* h = str_take_slot(c);
        h->rc = 1;
        h->pad = (uint16_t)pa_cur_m;
        h->marked = PYADAMAS_STR_SPECIAL | (gc_untracked_leaves ? PYADAMAS_RC_UNTRACKED : PYADAMAS_RC_LEAF);
        gc_untracked_seen = 1;
        if (__builtin_expect(!rc_index_off, 0)) {
            if (rc_index_readonly) rc_index_put_leaf(h);
            else rc_index_put_hot(h);
        }
        s = (PyAdamasStr*)(h + 1);
        bytes = (char*)h - c*16;
    } else if (small && leaf) {
        s = (PyAdamasStr*)rc_alloc(sizeof(*s), NULL, NULL, PYADAMAS_RC_STR);
        bytes = ((PyAdamasRc*)s - 1)->str_inline;
    } else {
        if (small || cap < len) cap = len;
        const int extra = !leaf && !small ? (int)sizeof(void*) : 0;
        if (cap > (int64_t)UINT32_MAX - (int64_t)sizeof(*s) - extra - 1)
            panic_c("string too large");
        const int64_t total = (int64_t)sizeof(*s) + extra + cap + 1;
        s = pa_str_alloc_pool_fast(total);
        if (!s) s = (PyAdamasStr*)rc_alloc(total, NULL, NULL, PYADAMAS_RC_STR);
        bytes = (char*)(s + 1) + extra;
        if (extra) *(void**)(s + 1) = NULL;
        else if (leaf) ((PyAdamasRc*)s - 1)->str_index = NULL;
    }
    s->pub = -1;
    s->len = len;
    s->chash = 0;
    s->data = bytes;
    bytes[len] = '\0';
    return s;
}

PyAdamasStr* str_alloc_raw(int64_t len) {
    return str_allocate(len, len);
}

PyAdamasStr* str_alloc_raw_cap(int64_t len, int64_t cap) {
    return str_allocate(len, cap);
}

/* A view owns a single, flat reference to a root string. The backing bytes
   must end at a real NUL, and the retained allocation must be proportionate
   to the slice. The view uses a normal leaf header with one owner word. */
PyAdamasStr* pa_str_suffix_view(PyAdamasStr* src, int64_t off, int64_t count) {
    int64_t n = src->len - off;
    if (!str_views_on || pa_rc_atomic_enabled || off <= 0 || n < (int64_t)sizeof(PyAdamasStr)) return NULL;
    PyAdamasRc* parent = (PyAdamasRc*)src - 1;
    if (pa_str_is_view(parent)) {
        src = *(PyAdamasStr**)(src + 1);
        parent = (PyAdamasRc*)src - 1;
    }
    if (parent->rc != PYADAMAS_RC_IMMORTAL) {
        if (parent->kind != PYADAMAS_RC_STR || !(parent->marked & (PYADAMAS_RC_UNTRACKED | PYADAMAS_RC_LEAF))) return NULL;
        /* Compare with the original allocation, not the previous view. */
        if ((int64_t)parent->size - (int64_t)sizeof(*src) > 2*n || src->len > 2*n) return NULL;
    }
    if (src->data[src->len] != 0) return NULL;
    pa_rc_inc(src);
    PyAdamasStr* s = rc_alloc(STR_VIEW_SIZE, NULL, NULL, PYADAMAS_RC_STR);
    PyAdamasRc* h = (PyAdamasRc*)s - 1;
    h->marked |= PYADAMAS_STR_SPECIAL;
    h->str_index = NULL;
    *(PyAdamasStr**)(s + 1) = src;
    *s = (PyAdamasStr){.pub=count, .len=n, .data=src->data + (src->len-n)};
    return s;
}

/* B1（0.845）：`s = s + t` 的原地追加。slot 持有 a 的唯一引用时，在额外容量够用
   的情况下直接把 t 追加到 a 的 inline 字符区并返回同一对象；否则分配一个带
   增长余量的新串、拷贝、dec 旧值。总语义：**消费 slot 里旧值的引用**，把结果
   写回 slot。b 必须是调用方借来的 str（本函数不接管它的引用）。 */
void pa_str_iadd_slot(PyAdamasStr** slot, PyAdamasStr* b) {
    PyAdamasStr* a = *slot;
    int64_t blen = b ? b->len : 0;
    if (a) {
        PyAdamasRc* h = (PyAdamasRc*)a - 1;
        if (h->rc == 1 && h->kind == PYADAMAS_RC_STR) {
            int64_t cap;
            if (pa_str_is_view(h)) cap = -1;
            else if (h->marked & PYADAMAS_STR_SPECIAL)
                cap = (int64_t)h->size + PYADAMAS_RC_HDR - STR_SLOT_FIXED - 1;
            else if (a->data == h->str_inline) cap = STR_INLINE_MAX;
            else if (a->data == (const char*)(a + 1)) cap = h->size - (int64_t)sizeof(*a) - 1;
            else if (a->data == (const char*)(a + 1) + sizeof(void*))
                cap = h->size - (int64_t)sizeof(*a) - (int64_t)sizeof(void*) - 1;
            else cap = -1;
            if (blen <= cap - a->len) {
                str_cp_index_free(a);
                if (blen) memcpy((char*)a->data + a->len, b->data, (size_t)blen);
                a->len += blen;
                ((char*)a->data)[a->len] = '\0';
                if (a->pub >= 0 && (!b || b->pub == blen)) a->pub += blen;
                else a->pub = (int64_t)str_count_cp(a->data, a->len);
                a->chash = 0;
                return;
            }
        }
    }
    /* 慢路径：新串带 2x 增长余量，供后续追加原地用。 */
    int64_t alen = a ? a->len : 0;
    int64_t nlen = alen + blen;
    int64_t ncap = nlen * 2 + 16;
    PyAdamasStr* s = str_alloc_raw_cap(nlen, ncap);
    if (alen) memcpy((char*)s->data, a->data, (size_t)alen);
    if (blen) memcpy((char*)s->data + alen, b->data, (size_t)blen);
    ((char*)s->data)[nlen] = '\0';
    if ((!a || a->pub == alen) && (!b || b->pub == blen)) s->pub = nlen;
    else s->pub = (int64_t)str_count_cp(s->data, s->len);
    if (a) pa_rc_dec(a);
    *slot = s;
}

/* 扫描字符区算码点数写进 pub。 */
PyAdamasStr* str_seal(PyAdamasStr* s) {
    s->pub = str_count_cp(s->data, s->len);
    return s;
}

/* 已知码点数直接写（O(1)）；debug 下校验范围。 */
PyAdamasStr* str_seal_n(PyAdamasStr* s, int64_t pub) {
    if (pub < 0 || pub > s->len) panic_c("string seal: bad codepoint count");
    s->pub = pub;
    return s;
}

/* 默认 str 语义：复制后扫一遍算码点数（最安全，调用点无需知道内容）。 */
PyAdamasStr* str_new(const char* p, int64_t len) {
    PyAdamasStr* s = str_alloc_raw(len);
    memcpy((char*)s->data, p, (size_t)len);
    return str_seal(s);
}

/* bytes 语义：pub == len == 字节数，O(1)。 */
PyAdamasStr* str_new_bytes(const char* p, int64_t len) {
    PyAdamasStr* s = str_alloc_raw(len);
    memcpy((char*)s->data, p, (size_t)len);
    s->pub = len;
    return s;
}

/* 已知全 ASCII：pub == len，O(1)。 */
PyAdamasStr* str_new_ascii(const char* p, int64_t len) {
    PyAdamasStr* s = str_alloc_raw(len);
    memcpy((char*)s->data, p, (size_t)len);
    s->pub = len;
    return s;
}

PyAdamasStr* pa_str_from_cstr(const char* p) {
    if (!p) p = "";
    return str_new(p, (int64_t)strlen(p));
}

PyAdamasStr* pa_str_from_cstr_opt(const char* p) {
    if (!p) return NULL;
    return str_new(p, (int64_t)strlen(p));
}

/* ── 静态驻留字符串 ─────────────────────────────────────────────
   字符串迭代/下标每取一个字符都会造一个单字节串；bool/None 转字符串
   也在 print/repr 里反复出现。字符串不可变，这些结果可以做成永生对象：
   256 个单字节串 + "True"/"False"/"None"，首次用到时初始化并登记进
   RC 索引（unknown 值的运行期类型检查要靠它）。 */
typedef struct {
    PyAdamasRc h;
    PyAdamasStr s;
    char c[8];
} PyAdamasStaticStr;

static PyAdamasStaticStr char_tab[256];
static PyAdamasStaticStr kw_true_s, kw_false_s, kw_none_s;
static int static_strs_ready;

/* 驻留表的**载荷指针**数组（256 项），供生成代码直接索引。
 *
 * 单字节 ASCII 字符串字面量会被 codegen 直接映射到这里 —— 于是
 * `s[i] == "0"` 两边是同一个对象，pa_str_eq 的第一行 `a == b` 直接命中，
 * 连长度检查和字节比较都不用做。这也和 CPython 的 latin1 驻留行为一致。
 *
 * 生成代码在 main 的序言里调 pa_static_strs_init() 保证这张表已填好，
 * 所以函数体里不需要再判 static_strs_ready。 */
PyAdamasStr* pa_char_tab[256];

/* 非 ASCII 单码点串的惰性驻留表（BMP，0x80-0xFFFF）。字符串不可变，
   和 ASCII 的 char_tab 一样做成永生对象：CJK 文本的下标/迭代每轮都要
   取单字符，原来每次 malloc + memcpy + RC 记账，是 52_index_cjk 的主要
   成本。表是 BSS，只有实际用到的页才会被映射。 */
static PyAdamasStr* cp_str_cache[0x10000];

/* ── 星平面（>= 0x10000）单码点串的惰性驻留 ──────────────────────
   **编译器契约（PYADAMAS_RC_IMMORTAL）**：取单个码点的运行时路径（str 下标
   / 逐字符迭代等）结果必须是 immortal 对象（rc_inc/rc_dec/rc_temp 全是空
   操作）。ASCII/BMP 早已满足（char_tab / cp_str_cache），但星平面码点原先
   每次 str_alloc_raw 新分配 —— 编译器若按「下标结果 RC 惰性」删 inc/dec 就会
   漏计引用。这里把星平面码点也做成永久驻留，契约在整个码点空间成立。
   字符串不可变，共享对象语义不可见；与 BMP 表同构，首次出现时创建
   immortal 对象并登记 RC 索引（unknown 探针靠它认类型）。内存上限 = 进程
   实际取到过的不同星平面码点数（全 Unicode 才 1M 个），不回收；常见程序只
   碰到几个 emoji，代价可忽略。 */
typedef struct {
    uint32_t cp1;  /* 码点 + 1；0 = 空槽 */
    PyAdamasStr* s;
} PaAstralStrSlot;
static PaAstralStrSlot* astral_str_tab;
static uint32_t astral_str_cap;  /* 2 的幂 */
static uint32_t astral_str_cnt;

static uint32_t astral_str_hash(uint32_t cp) {
    cp ^= cp >> 16;
    cp *= 0x7feb352du;
    cp ^= cp >> 15;
    return cp;
}

static PyAdamasStr* astral_str_lookup(uint32_t cp) {
    if (astral_str_cap == 0) return NULL;
    const uint32_t mask = astral_str_cap - 1;
    uint32_t i = astral_str_hash(cp) & mask;
    for (;;) {
        if (astral_str_tab[i].cp1 == 0) return NULL;
        if (astral_str_tab[i].cp1 == cp + 1) return astral_str_tab[i].s;
        i = (i + 1) & mask;
    }
}

static void astral_str_rehash(uint32_t ncap) {
    PaAstralStrSlot* nt = (PaAstralStrSlot*)calloc((size_t)ncap, sizeof *nt);
    if (!nt) panic_c("out of memory");
    const uint32_t mask = ncap - 1;
    for (uint32_t k = 0; k < astral_str_cap; ++k) {
        if (astral_str_tab[k].cp1 == 0) continue;
        uint32_t i = astral_str_hash(astral_str_tab[k].cp1 - 1) & mask;
        while (nt[i].cp1 != 0) i = (i + 1) & mask;
        nt[i] = astral_str_tab[k];
    }
    free(astral_str_tab);
    astral_str_tab = nt;
    astral_str_cap = ncap;
}

static void astral_str_insert(uint32_t cp, PyAdamasStr* s) {
    if (astral_str_cap == 0) astral_str_rehash(64);
    else if ((astral_str_cnt + 1) * 4 >= astral_str_cap * 3) astral_str_rehash(astral_str_cap * 2);
    const uint32_t mask = astral_str_cap - 1;
    uint32_t i = astral_str_hash(cp) & mask;
    while (astral_str_tab[i].cp1 != 0) i = (i + 1) & mask;
    astral_str_tab[i].cp1 = cp + 1;
    astral_str_tab[i].s = s;
    ++astral_str_cnt;
}

/* ── 小整数十进制串驻留表（str(int) 零分配快路径）─────────────────
   str(i) 是运行时最常见的字符串创建点之一（计数/下标/格式化）。单个数位
   已有 char_tab（0..9），但 10..999 这类小的多位数仍然每次 malloc + RC
   记账 + 释放。这里对 |v| < PA_INT_STR_CACHE_N 的十进制串做与 char_tab
   同款的永久驻留：首次用到时创建 immortal 对象（登记 RC 索引，与
   pa_cp_str 的 BMP 表同构），之后零分配、零 RC。字符串不可变，共享安全；
   chash 在 static_str_init 里预算好，因此这类串当字典键时哈希也是零成本。

   pa_str_int_cache_limit 由 static_strs_init（入口序言调用）按环境变量
   PYADAMAS_STR_INT_CACHE 初始化：不设 = 1000（默认开），=0 = 关闭（回退
   到旧路径：每次 str(int) 新分配）。表本身惰性填充，未用到的值不占堆。 */
#define PA_INT_STR_CACHE_N 1000
static PyAdamasStr* int_str_cache[2 * PA_INT_STR_CACHE_N - 1];
int64_t pa_str_int_cache_limit;
/* 字符串/列表运行期快路径开关（默认开；PYADAMAS_*=0 回退）。
   由 static_strs_init 按环境变量初始化，热路径只读一个全局。 */
int pa_rt_join_flat = 1;    /* PYADAMAS_JOIN_FLAT=0：join 全单字节单遍快路径 */
int pa_rt_list_grow32 = 1;  /* PYADAMAS_LIST_GROW32=0：8 槽后直接跳 32 槽 */
/* PYADAMAS_LIST_GROW64（默认开）：内联 8 槽用满后直接跳 64 槽。
   str_build 这类「append 构建 ~60 元素列表再一次性消费」的形态少一次
 增长+拷贝+池往返；=0 回退到的 8->32->64。 */
int pa_rt_list_grow64 = 1;
int pa_rt_dec_imm4 = 1;     /* PYADAMAS_DEC_IMM4=0：批量 dec 的 4 元快扫 */

static void static_str_init(PyAdamasStaticStr* e, const char* p, int64_t n, int64_t pub) {
    e->h.next = NULL;
    e->h.prev = NULL;
    e->h.rc = PYADAMAS_RC_IMMORTAL;
    e->h.size = (uint32_t)sizeof(PyAdamasStr);
    e->h.kind = (uint8_t)PYADAMAS_RC_STR;
    e->h.marked = (uint8_t)PYADAMAS_RC_UNTRACKED;
    e->s.len = n;
    e->s.pub = pub;
    memcpy(e->c, p, (size_t)n);
    e->c[n] = '\0';
    e->s.data = e->c;
    /* Static storage is immutable once published; precompute even for malloc-backed entries. */
    e->s.chash = pa_str_hash_bytes(e->s.data, n);
    if (!rc_index_off) {
        /* readonly 模式下容器索引不维护，但静态串必须可被 unknown 探针识别
           （否则 str/int 混判——如 str.translate 把替换值当整数编码）。 */
        if (rc_index_readonly) rc_index_put_leaf(&e->h);
        else rc_index_put(&e->h);
    }
}

static void static_strs_init(void) {
    /* 0x00-0x7F 是合法单码点 UTF-8；0x80-0xFF 的单字节序列不是合法 UTF-8，
       不能当 str 暴露（bytes 不需要它们：bytes 下标是 int，bytes 切片走字节
       实现）。这些槽仍然初始化成 pub=1 的对象，只为让 pa_char_str 的越界
       调用有一个确定的对象可返回，代码里不再从 str 路径取到它们。 */
    for (int i = 0; i < 256; ++i) {
        char ch = (char)i;
        static_str_init(&char_tab[i], &ch, 1, i < 0x80 ? 1 : 0);
        pa_char_tab[i] = &char_tab[i].s;
    }
    static_str_init(&kw_true_s, "True", 4, 4);
    static_str_init(&kw_false_s, "False", 5, 5);
    static_str_init(&kw_none_s, "None", 4, 4);
    /* str(int) 小整数驻留表开关（默认开；=0 回退）。放在这里的原因：
       入口序言保证在任何用户代码之前调用过本函数，热路径只读一个全局。 */
    {
        const char* ic = getenv("PYADAMAS_STR_INT_CACHE");
        pa_str_int_cache_limit =
            (ic && ic[0] == '0' && ic[1] == '\0') ? 0 : PA_INT_STR_CACHE_N;
    }
    /* 拼接结果 chash 预算开关（默认关；=1 开启，见 docs/runtime.md）。 */
    /* 字符串/列表快路径回退开关（只认字符串 "0"，其它值保持默认开）。 */
    {
        const char* e = getenv("PYADAMAS_JOIN_FLAT");
        if (e && e[0] == '0' && e[1] == '\0') pa_rt_join_flat = 0;
        e = getenv("PYADAMAS_LIST_GROW32");
        if (e && e[0] == '0' && e[1] == '\0') pa_rt_list_grow32 = 0;
        e = getenv("PYADAMAS_LIST_GROW64");
        if (e && e[0] == '0' && e[1] == '\0') pa_rt_list_grow64 = 0;
        e = getenv("PYADAMAS_DEC_IMM4");
        if (e && e[0] == '0' && e[1] == '\0') pa_rt_dec_imm4 = 0;
    }
    {
        const char* hf = getenv("PYADAMAS_STR_HASH_FUSE");
        pa_env_str_fused = (hf && hf[0] == '1' && hf[1] == '\0');
    }
    /* SSO 串分配/释放快路径模式：所有前提在这里一次判好（热路径只读一个
       全局）。必须在 pa_disable_unknown_index 之后调用 —— 生成代码的
       main 序言顺序是 pa_gc_init -> pa_disable_unknown_index ->
       pa_static_strs_init。 */
    pa_str_fast_mode_init();
    static_strs_ready = 1;
}

static void static_strs_ensure(void) {
    if (!static_strs_ready) static_strs_init();
}

/* 生成代码在 main 序言里调用一次，保证 pa_char_tab 在函数体执行前可用。 */
void pa_static_strs_init(void) { static_strs_ensure(); }

/* 单码点串：ASCII 走 256 项驻留表（零分配），其余码点现编 1-4 字节。
   0x80-0xFF 不再是合法的单字节 str，ASCII 之外的码点必须走 pa_cp_str。 */
PyAdamasStr* pa_char_str(int64_t c) {
    static_strs_ensure();
    return &char_tab[(int)(c & 0xff)].s;
}

PyAdamasStr* pa_cp_str(uint32_t cp) {
    if (cp < 0x80) return pa_char_str((int64_t)cp);
    if (cp < 0x10000) {
        PyAdamasStr* hit = cp_str_cache[cp];
        if (hit) return hit;
    } else {
        PyAdamasStr* hit = astral_str_lookup(cp);
        if (hit) return hit;
    }
    char buf[4];
    int n = str_cp_encode(cp, buf);
    /* 单码点串一律永生（编译器契约，见上）：首次遇到时分配一个永生对象并
       登记进 RC 索引（unknown 探针要靠它识别类型），之后整个进程生命周期
       内复用。BMP 走定长表，星平面走哈希表。 */
    PyAdamasStaticStr* e = (PyAdamasStaticStr*)malloc(sizeof *e);
    if (!e) panic_c("out of memory");
    static_str_init(e, buf, n, 1);
    if (cp < 0x10000) cp_str_cache[cp] = &e->s;
    else astral_str_insert(cp, &e->s);
    return &e->s;
}

PyAdamasStr* pa_str_true(void) {
    static_strs_ensure();
    return &kw_true_s.s;
}

PyAdamasStr* pa_str_false(void) {
    static_strs_ensure();
    return &kw_false_s.s;
}

PyAdamasStr* pa_str_none(void) {
    static_strs_ensure();
    return &kw_none_s.s;
}

/* 小整数十进制串：命中驻留表则直接返回（零分配）；首次遇到才创建
   immortal 对象并登记进 RC 索引。返回值对调用方恒为「一份引用」——
   immortal 的 inc/dec 都是空操作，所有权语义与 str_alloc_raw 的结果
   一致（临时栈也会跳过 immortal，见 pa_rc_temp）。 */
PyAdamasStr* pa_small_int_str(int64_t v) {
    int64_t slot = v >= 0 ? v : PA_INT_STR_CACHE_N + (-v - 1);
    PyAdamasStr* hit = int_str_cache[slot];
    if (__builtin_expect(hit != NULL, 1)) return hit;
    char buf[24];
    int64_t n = pa_i64_to_buf(buf, v);
    PyAdamasStaticStr* e = (PyAdamasStaticStr*)malloc(sizeof *e);
    if (!e) panic_c("out of memory");
    static_str_init(e, buf, n, n);
    int_str_cache[slot] = &e->s;
    return &e->s;
}

/* ── 分代循环收集器 ─────────────────────────────────────────────
   对象按「是否在当前收集集合」分两代：上次收集后分配、还没晋升的是
   新生代（young_buf），其余存活对象是老生代。minor 只对新生代做
   trial-deletion；老对象的引用按真实 rc 计入外部引用，天然是根，
   所以不需要写屏障。老生代增长到阈值时做 major（集合 = 整堆）。

   一个回合（stop-the-world）分四步：
   1. 试探减计数：对集合内每个对象执行 release 回调，把每条出边从
      子对象的 rc 减掉。减完 rc > 0 的对象被集合外引用，是根。
   2. 标记：从根出发沿出边走一遍（gc_scan_object），未标记的集合成员
      就是环垃圾。
   3. 恢复：标记对象再走一遍 release，把出边计数加回去并晋升。
   4. 清扫：垃圾对象先走 release（指向集合外的边攒进 pending），再
      统一释放；回合结束后 pending 按正常 RC 释放。

   marked 低 8 位是标志（1 本轮可达 / 2 叶子不在链上 / 4 在集合里），
   高位是 young_buf 下标，正常 RC 释放时 O(1) 摘除。
   ─────────────────────────────────────────────────────────────── */

void** gc_globals;
int64_t gc_n_globals;
int64_t gc_globals_cap;
uintptr_t gc_stack_top;
PyAdamasRc** gc_work;
size_t gc_work_len;
/* 工作栈、本轮集合、集合地址表、清扫后待释放的老对象，全部跨回合复用。 */
/* 0.882：gc_work_buf / cap 收进 PaHeap。 */

/* **0.703：后台标记线程（B 路线阶段 2 最小切片）。**
   标记从「mutator 分配点分片推进」改成「独立线程持续 drain」：mutator 只负责
   一次性拍好根快照（STW），之后线程在另一个核上扫描，mutator 继续跑；
   队列排空后线程置 gc_bg_done 退出，mutator 在下一个分配点看到标志就做
   mark-termination（flush 屏障缓冲 + 清扫 + 收尾，仍是 STW）。
   前提是 0.700 验证过的「标记期不释放任何对象」不变量 —— 线程读对象安全。
   工作栈 push/pop 用自旋锁：push 只发生在屏障 flush 与扫描内部（批量），
   不是每次写入；扫描时不持锁（gc_scan_object 内部的 push 自己加锁）。 */
static int gc_bg_on;
static int gc_bgstat_on;
static int64_t gc_bg_spawns, gc_bg_terms;
static void gc_bgstat_report(void);
static void gc_bg_spawn(void);
static double gc_bg_spawn_ms, gc_bg_term_ms;
static atomic_flag gc_wq_flag = ATOMIC_FLAG_INIT;
static atomic_int gc_bg_done;
static atomic_int gc_bg_stop;

static inline void gc_wq_acquire(void) {
    while (atomic_flag_test_and_set_explicit(&gc_wq_flag, memory_order_acquire)) {
    }
}
static inline void gc_wq_release(void) {
    atomic_flag_clear_explicit(&gc_wq_flag, memory_order_release);
}
/* **0.706：标记线程的私有工作栈。**
   线程每扫一个对象都要 push（gcbench 约 60 万次），走共享栈就要 60 万次原子 RMW
   （~20ns/次 ≈ 12ms）。改成线程 push 到自己私有的 LIFO 数组（纯 store），
   只有当私有栈空时才去搬共享栈里 mutator 屏障 flush 进来的对象 ——
   原子操作从「每对象一次」降到「每批一次」。 */
#define GC_TL_CAP 4096
static __thread PyAdamasRc* gc_tl_stack[GC_TL_CAP];
static __thread size_t gc_tl_len;
static __thread int gc_in_bg_marker;

static inline void gc_push_work(PyAdamasRc* h) {
    if (gc_in_bg_marker && gc_tl_len < GC_TL_CAP) {
        gc_tl_stack[gc_tl_len++] = h;
        return;
    }
    if (gc_in_bg_marker) {
        /* 私有栈满：整批搬进共享栈（批量，不是逐对象）。 */
        gc_wq_acquire();
        for (size_t i = 0; i < gc_tl_len && gc_work_len < gc_work_buf_cap; ++i)
            gc_work[gc_work_len++] = gc_tl_stack[i];
        gc_tl_len = 0;
        if (gc_work_len < gc_work_buf_cap) {
            gc_work[gc_work_len++] = h;
            gc_wq_release();
            return;
        }
        gc_wq_release();
    } else {
        gc_wq_acquire();
        if (gc_work_len < gc_work_buf_cap) {
            gc_work[gc_work_len++] = h;
            gc_wq_release();
            return;
        }
        gc_wq_release();
    }
    /* 两个栈都满：挂进待释放链不算对象，先直接标记失败场景下丢弃（容量按集合规模给足）。 */
}
static PyAdamasRc** gc_set;
static size_t gc_set_len;
static PyAdamasRc** gc_set_buf;
static size_t gc_set_buf_cap;
static PyAdamasRc** gc_tab;
static size_t gc_tab_cap;
static PyAdamasRc** gc_tab_buf;
static size_t gc_tab_buf_cap;
static void** gc_pend;
static size_t gc_pend_len;
static size_t gc_pend_cap;

#if defined(__SANITIZE_ADDRESS__)
#define PYADAMAS_NO_ASAN __attribute__((no_sanitize_address))
#else
#define PYADAMAS_NO_ASAN
#endif

size_t gc_hash(uintptr_t p) {
    return (size_t)((p >> 4) * 11400714819323198485ull);
}

static void gc_reserve_set(size_t need) {
    if (need <= gc_set_buf_cap) return;
    size_t ncap = gc_set_buf_cap ? gc_set_buf_cap : 1024;
    while (ncap < need) ncap *= 2;
    PyAdamasRc** ns = (PyAdamasRc**)realloc(gc_set_buf, sizeof(PyAdamasRc*) * ncap);
    if (!ns) panic_c("out of memory");
    gc_set_buf = ns;
    gc_set_buf_cap = ncap;
}

static void gc_pend_add(int64_t v) {
    if (gc_pend_len == gc_pend_cap) {
        size_t ncap = gc_pend_cap ? gc_pend_cap * 2 : 256;
        void** ns = (void**)realloc(gc_pend, sizeof(void*) * ncap);
        if (!ns) panic_c("out of memory");
        gc_pend = ns;
        gc_pend_cap = ncap;
    }
    gc_pend[gc_pend_len++] = (void*)(uintptr_t)v;
}

/* 集合地址表：键是负载地址，值是对应头部。minor 时集合通常远小于整堆，
   比旧的全堆地址表便宜；major 时和旧表的规模一致。 */
static void gc_tab_build(void) {
    size_t cap = 64;
    while (cap < gc_set_len * 2) cap <<= 1;
    if (cap > gc_tab_buf_cap) {
        free(gc_tab_buf);
        gc_tab_buf = (PyAdamasRc**)calloc(cap, sizeof(PyAdamasRc*));
        if (!gc_tab_buf) panic_c("out of memory");
        gc_tab_buf_cap = cap;
    } else {
        memset(gc_tab_buf, 0, cap * sizeof(PyAdamasRc*));
    }
    gc_tab = gc_tab_buf;
    gc_tab_cap = cap;
    size_t mask = cap - 1;
    for (size_t i = 0; i < gc_set_len; ++i) {
        PyAdamasRc* h = gc_set[i];
        size_t s = gc_hash((uintptr_t)h + (uintptr_t)PYADAMAS_RC_HDR) & mask;
        while (gc_tab[s]) s = (s + 1) & mask;
        gc_tab[s] = h;
    }
}

static PyAdamasRc* gc_tab_find(uintptr_t v) {
    if (!gc_tab_cap) return NULL;
    size_t mask = gc_tab_cap - 1;
    size_t s = gc_hash(v) & mask;
    while (gc_tab[s]) {
        if ((uintptr_t)gc_tab[s] + (uintptr_t)PYADAMAS_RC_HDR == v) return gc_tab[s];
        s = (s + 1) & mask;
    }
    return NULL;
}

void gc_mark(uintptr_t v) {
    if (!v) return;
    /* 0.917（nanbox）：保守扫描可能拿到 tagged 堆指针，先还原成 payload 指针。 */
    if (pa_nanbox_is_ptr((int64_t)v))
        v = (uintptr_t)pa_nanbox_untag_ptr((int64_t)v);
    PyAdamasRc* h = gc_tab_find(v);
    if (!h || (h->marked & PYADAMAS_RC_MARK)) return;
    h->marked |= PYADAMAS_RC_MARK;
    if (gc_cons_phase) gc_cons_note(h);
    if (gc_bg_on) gc_push_work(h); else gc_work[gc_work_len++] = h;
}

/* 静态类型已知的堆指针：直接读头部，不查表。字面量（永生）和不在本轮
   集合里的老对象都不用标记。 */
static void gc_mark_direct(uintptr_t v) {
    if (!v) return;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)(v - (uintptr_t)PYADAMAS_RC_HDR);
    if (h->rc == PYADAMAS_RC_IMMORTAL) return;
    if (!(h->marked & PYADAMAS_RC_YOUNG)) return;
    if (h->marked & PYADAMAS_RC_MARK) return;
    h->marked |= PYADAMAS_RC_MARK;
    if (gc_cons_phase) gc_cons_note(h);
    if (gc_bg_on) gc_push_work(h); else gc_work[gc_work_len++] = h;
}

PYADAMAS_NO_ASAN static void gc_scan_range(const void* begin, const void* end) {
    uintptr_t a = (uintptr_t)begin;
    uintptr_t b = (uintptr_t)end;
    if (a >= b) return;
    for (; a + sizeof(uintptr_t) <= b; a += sizeof(uintptr_t)) {
        uintptr_t v;
        memcpy(&v, (const void*)a, sizeof v);
        gc_mark(v);
    }
}

/* 位图扫描：只读置位的字。位图由 codegen 按静态类型算出，是超集
   （宁多勿少）——少扫一个真正含指针的字就会提前释放，所以只有确实
   「证明不可能装指针」的字才允许不置位。 */
PYADAMAS_NO_ASAN static void gc_scan_masked(const void* base, const uint64_t* mask,
                                            int64_t words) {
    for (int64_t w = 0; w < words; ++w) {
        if (!(mask[w >> 6] & ((uint64_t)1 << (w & 63)))) continue;
        uintptr_t v;
        memcpy(&v, (const char*)base + (size_t)w * sizeof(uintptr_t), sizeof v);
        gc_mark(v);
    }
}

// setjmp 会把 callee-saved 寄存器存进 jmp_buf；生成代码里常驻寄存器的
// 堆指针（槽位提升、全局 vreg）就靠这一段兜住。
PYADAMAS_NO_ASAN static void gc_scan_registers(void) {
    jmp_buf regs;
    /* pa_win_setjmp only writes 80 bytes of Win64's 256-byte jmp_buf (and
       platform jmp_buf may leave tail padding untouched); zero first so stale
       stack words are never scanned as conservative GC roots. */
    memset(&regs, 0, sizeof regs);
    if (PA_C_SETJMP(regs) == 0) gc_scan_range(&regs, (char*)&regs + sizeof regs);
}

/* 0.906：GC 抢占时扫描已停住 worker 的寄存器快照（rt_vthread.c 调用）。 */
void pa_gc_scan_regs_range(const void* base, int64_t bytes) {
    gc_scan_range((const char*)base, (const char*)base + bytes);
}

/* 帧记录扫描的拆分方式：正常路径一次扫完（GC_FRAMES_ALL）；诊断模式
   把「已知堆槽」「保守槽」「临时区」拆成三遍，分别统计是哪种根在兜底。 */
#define GC_FRAMES_ALL 0
#define GC_FRAMES_TEMP 1
#define GC_FRAMES_SLOTS_EXACT 2
#define GC_FRAMES_SLOTS_CONS 3

/* 从指定帧链头做完整扫描（临时区位图 + 槽）。vthread 挂起栈的精确根
   扫描复用这一份逻辑（rt_vthread.c 的 pa_vt_gc_scan 逐 VT 调用）。 */
void pa_gc_scan_frames_from(PyAdamasFrame* top) {
    for (PyAdamasFrame* f = top; f; f = f->prev) {
        if (f->scan_words > 0 && f->scan_base) {
            if (f->scan_mask && !gc_conservative)
                gc_scan_masked(f->scan_base, f->scan_mask, f->scan_words);
            else
                gc_scan_range(f->scan_base,
                              (char*)f->scan_base +
                                  sizeof(uintptr_t) * (size_t)f->scan_words);
        }
        for (int64_t i = 0; i < f->n; ++i) {
            uintptr_t addr = (uintptr_t)f->slots[i];
            int64_t v = *(int64_t*)(addr & ~PA_FRAME_FLAGS);
            if (!v) continue;
            if (addr & PA_FRAME_FLAGS) gc_mark((uintptr_t)v);
            else gc_mark_direct((uintptr_t)v);
        }
    }
}

/* 保守标记一个机器字（vthread temp 栈扫描用）。 */
void pa_gc_mark_word(uintptr_t v) { gc_mark(v); }

/* 保守根只扫帧记录登记过的地址：
   - 借来的 unknown 槽（bit1，只扫描不释放）；
   - 带 unknown 标志的拥有槽（bit0）；
   - 可能装指针的帧的临时区（scan_base/scan_words，按 scan_mask 位图
     收窄；位图为 NULL 或 PYADAMAS_GC_CONSERVATIVE=1 时整段扫描）。
   纯类型化帧和栈上的其它内容（返回地址、保存的寄存器、填充）一律
   不扫。 */
static void gc_scan_frames(int mode) {
    for (PyAdamasFrame* f = pa_frame_top; f; f = f->prev) {
        if (mode == GC_FRAMES_ALL || mode == GC_FRAMES_TEMP) {
            if (f->scan_words > 0 && f->scan_base) {
                if (f->scan_mask && !gc_conservative)
                    gc_scan_masked(f->scan_base, f->scan_mask, f->scan_words);
                else
                    gc_scan_range(f->scan_base,
                                  (char*)f->scan_base +
                                      sizeof(uintptr_t) * (size_t)f->scan_words);
            }
        }
        if (mode == GC_FRAMES_TEMP) continue;
        for (int64_t i = 0; i < f->n; ++i) {
            uintptr_t addr = (uintptr_t)f->slots[i];
            uintptr_t low = addr & PA_FRAME_FLAGS;
            if (mode == GC_FRAMES_SLOTS_EXACT && low) continue;
            if (mode == GC_FRAMES_SLOTS_CONS && !low) continue;
            int64_t v = *(int64_t*)(addr & ~PA_FRAME_FLAGS);
            if (!v) continue;
            if (low) gc_mark((uintptr_t)v);        // unknown / 只扫描
            else gc_mark_direct((uintptr_t)v);     // 已知堆槽
        }
    }
}

void gc_scan_object(PyAdamasRc* h) {
    void* p = (char*)h + PYADAMAS_RC_HDR;
    switch (h->kind) {
        case PYADAMAS_RC_STR:
        case PYADAMAS_RC_BUFFER:  // 0.536：连续内存，元素只有标量，无出边
            break;
        case PYADAMAS_RC_LIST: {
            PyAdamasList* l = (PyAdamasList*)p;
            if (!l->data) break;
            // exact-RC 模式：0/4 是纯数值元素（4 = 全 float，双精度位模式，
            // 不是指针、无出边）；1 是静态类型已知的堆指针；
            // 2/3 是推不出来的元素，保守查集合表标记。
            if (gc_untracked_leaves) {
                if (l->elem_kind == PA_STRVEC_KIND) {
                    PaTextArena* a = (PaTextArena*)l->heap_bits;
                    if (a->owner) { gc_mark_direct((uintptr_t)a->owner); break; }
                    for (int64_t i = 0; i < l->len; ++i)
                        if (l->data[i] > 0) gc_mark_direct((uintptr_t)l->data[i]);
                } else if (l->elem_kind == 1)
                    for (int64_t i = 0; i < l->len; ++i)
                        gc_mark_direct((uintptr_t)l->data[i]);
                else if (l->elem_kind == 2 || l->elem_kind == 3)
                    for (int64_t i = 0; i < l->len; ++i)
                        gc_mark((uintptr_t)l->data[i]);
            } else {
                for (int64_t i = 0; i < l->len; ++i) gc_mark((uintptr_t)l->data[i]);
            }
            break;
        }
        case PYADAMAS_RC_DICT: {
            PyAdamasDict* d = (PyAdamasDict*)p;
            int precise = gc_untracked_leaves;
            for (int64_t i = 0; i < d->len; ++i) {
                int64_t k = pa_dict_key_at(d, i);
                int64_t v = pa_dict_val_at(d, i);
                if (precise && d->key_own == 1)
                    gc_mark_direct((uintptr_t)k);
                else if (!precise || d->key_own == 2)
                    gc_mark((uintptr_t)k);
                if (precise && d->val_own == 1)
                    gc_mark_direct((uintptr_t)v);
                else if (!precise || d->val_own == 2)
                    gc_mark((uintptr_t)v);
            }
            break;
        }
        case PYADAMAS_RC_RANGE:
            // range 的负载是四个整数，没有子对象要标记。
            break;
        case PYADAMAS_RC_CLOSURE:
        case PYADAMAS_RC_OBJ_GEN:
        case PYADAMAS_RC_OBJ_DATETIME:
        case PYADAMAS_RC_OBJ_TIMEDELTA:
        case PYADAMAS_RC_OBJ_PATH:
        case PYADAMAS_RC_OBJ_DEQUE:
        case PYADAMAS_RC_OBJ_FILE:
        case PYADAMAS_RC_OBJ_AWAIT:
        case PYADAMAS_RC_OBJ_TIMEOUT:
        case PYADAMAS_RC_OBJ_CLASS:
        case PYADAMAS_RC_OBJ_COMPLEX:
        case PYADAMAS_RC_OBJ_EXCVALUE:
        case PYADAMAS_RC_OBJ_TB:
        case PYADAMAS_RC_OBJ_RANDOM:
        case PYADAMAS_RC_OBJ_MATCH:
        case PYADAMAS_RC_OBJ_REGEX:
        case PYADAMAS_RC_OBJ_PROC:
        case PYADAMAS_RC_OBJ_POPEN:
        case PYADAMAS_RC_OBJ_EVENT:
        case PYADAMAS_RC_OBJ_LOCK:
        case PYADAMAS_RC_OBJ_QUEUE:
        case PYADAMAS_RC_OBJ_TASKGROUP:
        case PYADAMAS_RC_OBJ_TEMPLATE:
        case PYADAMAS_RC_OBJ_INTERP:
        case PYADAMAS_RC_OBJ_VT:
        case PYADAMAS_RC_OBJ_CHAN:
        case PYADAMAS_RC_OBJ_SEM:
        case PYADAMAS_RC_OBJ:
        case PYADAMAS_RC_INSTANCE: {
            // 闭包负载 = [code, n_caps, cell…]，cell 都是堆上的 list；
            // exact-RC 模式下可以精确标记。OBJ / INSTANCE 形态不固定
            // （异常、文件、类实例），仍按保守扫描。
            if (h->kind == PYADAMAS_RC_CLOSURE && gc_untracked_leaves) {
                int64_t* c = (int64_t*)p;
                for (int64_t i = 0; i < c[1]; ++i) gc_mark_direct((uintptr_t)c[2 + i]);
                break;
            }
            for (int64_t off = 0; off + (int64_t)sizeof(uintptr_t) <= h->size;
                 off += (int64_t)sizeof(uintptr_t)) {
                uintptr_t v;
                memcpy(&v, (const char*)p + off, sizeof v);
                gc_mark(v);
            }
            break;
        }
        default:
            break;
    }
}

void pa_gc_add_roots(void** roots, int64_t n_roots) {
    if (!roots || n_roots <= 0) return;
    if (gc_n_globals + n_roots > gc_globals_cap) {
        int64_t ncap = gc_globals_cap ? gc_globals_cap : 64;
        while (ncap < gc_n_globals + n_roots) ncap *= 2;
        void** ns = (void**)realloc(gc_globals, sizeof(void*) * (size_t)ncap);
        if (!ns) panic_c("out of memory");
        gc_globals = ns;
        gc_globals_cap = ncap;
    }
    // 根表本身是静态存储，这里只复制槽地址。
    for (int64_t i = 0; i < n_roots; ++i) gc_globals[gc_n_globals++] = roots[i];
}

void pa_gc_init(void** roots, int64_t n_roots, void* stack_top) {
    /* 诊断 / 收窄回退开关：整个进程只在这里各读一次环境变量，之后全都
       走缓存全局，分配热路径不碰。 */
    if (getenv("PYADAMAS_GC_STATS")) {
        gc_stats_on = 1;
        atexit(gc_stats_dump);
    }
    if (getenv("PYADAMAS_GC_CONSERVATIVE")) gc_conservative = 1;
    {
        const char* st = getenv("PYADAMAS_GC_STRATEGY");
        if (st && *st) {
            gc_strategy_name = st;
            if (strcmp(st, "off") == 0 || strcmp(st, "none") == 0) {
                gc_off_req = 1;
            } else if (strstr(st, "incr")) {
                gc_incr_mark_on = 1;
                if (strstr(st, "thread")) gc_thread_req = 1;
            } else if (strcmp(st, "rc") == 0) {
                // 纯 RC：不做环收集（会漏检循环引用），等价旧 GC_DISABLE。
                gc_off_req = 1;
            }
        }
        // 阈值可调：PYADAMAS_GC_THRESHOLD_MB 覆盖 young 阈值（major = 4x）。
        const char* mb = getenv("PYADAMAS_GC_THRESHOLD_MB");
        if (mb && *mb) {
            long v = strtol(mb, NULL, 10);
            if (v > 0) {
                young_threshold = (int64_t)v * 1024 * 1024;
                major_threshold = young_threshold * 4;
            }
        }
    }
    /* 增量标记总开关（0.330）：=1 启用分片标记 + 删除/插入屏障；默认 0
       同步标记（现状）。只读 "1"，"0"/未设都关，flag-off 零变化。 */
    { const char* im = getenv("PYADAMAS_GC_INCR_MARK"); if (im && im[0] == '1') gc_incr_mark_on = 1; }
    { const char* th = getenv("PYADAMAS_GC_THREAD"); if (th && th[0] == '1' && gc_incr_mark_on) gc_bg_on = 1; }
    if (gc_thread_req && gc_incr_mark_on) gc_bg_on = 1;
    { const char* bs = getenv("PYADAMAS_GC_BGSTATS"); if (bs && bs[0] == '1') gc_bgstat_on = 1; }
    if (gc_bgstat_on) atexit(gc_bgstat_report);
    pa_gc_incr_mark_fast = gc_incr_mark_on;
    // 0.884：per-M 堆模式（跨 M 路由 + per-M 记账）。
    {
        const char* pm = getenv("PYADAMAS_HEAP_PER_M");
        int vt_m = 1;
        const char* ms = getenv("PYADAMAS_VT_M");
        if (ms) { vt_m = atoi(ms); if (vt_m < 1) vt_m = 1; }
        if (pm && pm[0] == '0') pa_heap_per_m_fast = 0;
        else if (pm && pm[0] == '1') pa_heap_per_m_fast = 1;
        else pa_heap_per_m_fast = (vt_m > 1) ? 1 : 0;
    }
#if !defined(_WIN32)
    /* Only per-M heaps accept routed releases. Initialize before starting workers. */
    pthread_mutex_init(&g_heaps[0].pend_lock, NULL);
    if (pa_heap_per_m_fast) {
        for (int i = 1; i < 16; ++i) pthread_mutex_init(&g_heaps[i].pend_lock, NULL);
    }
#endif
    if (getenv("PYADAMAS_DEBUG_ROUTE"))
        fprintf(stderr, "[route] per_m=%d\n", pa_heap_per_m_fast);
    // 索引叶子模式：保守回退关掉（字符串回到旧的全跟踪口径）。
    gc_leaf_mode = !gc_conservative;
    if (gc_leaf_mode) atexit(leaf_index_shutdown);
    /* 索引自检：PYADAMAS_RC_INDEX_SELFTEST=1 静默跑（失败 panic），
       =2 额外打印一行 PASS 摘要。放在建根之前，此时堆是空的。 */
    { const char* stenv = getenv("PYADAMAS_RC_INDEX_SELFTEST");
      if (stenv) rc_index_selftest(stenv[0] == '2'); }
    gc_globals = NULL;
    gc_n_globals = 0;
    gc_globals_cap = 0;
    pa_gc_add_roots(roots, n_roots);
    gc_stack_top = (uintptr_t)stack_top;
    // 嵌入/基准场景可以关掉循环收集，只靠引用计数（会漏检环）。
    if (gc_off_req || getenv("PYADAMAS_GC_DISABLE")) return;
    gc_ready = 1;
}

/* 入口调用：按环境变量打开 RC/GC 统计。统计关闭时热路径只有一个
   可预测的全局分支。 */
void pa_rc_stats_init(void) {
    if (getenv("PYADAMAS_RT_SELFTEST")) pa_rt_selftest();
    if (getenv("PYADAMAS_WEAKREF_SELFTEST")) pa_weakref_selftest();
    /*（bt2）：运行期快路径总开关（默认开，=0 全回退）。 */
    {
        const char* e = getenv("PYADAMAS_RC_FASTPATH");
        if (e != NULL && e[0] == '0' && e[1] == 0) rc_fastpath_on = 0;
    }
    /* self_suffix 的 queue 前进内联释放（默认开，=0 回退行为）。
       在序言一次性解析环境变量，热路径只读一个全局字节。 */
    {
        const char* e = getenv("PYADAMAS_SUFFIX_ITUP_FAST");
        if (e != NULL && e[0] == '0' && e[1] == '\0') pa_rc_suffix_itup_fast = 0;
    }
    /* 合并快判位要在宿主动态开关都定下来之后刷新一次（含 suffix 开关）。 */
    pa_rc_mode_refresh();
    if (!getenv("PYADAMAS_RC_STATS")) return;
    rc_stats_on = 1;
    atexit(rc_stats_dump);
    pa_rc_mode_refresh();
}

/* 整程序无 unknown 值、不涉及 asyncio/生成器时，入口调用这里关掉
   存活堆索引；此后 rc_index_put/del/has 都是空操作。RC 变精确后，
   字符串这类叶子对象也移出 GC 堆链（不可能成环，RC 归零即释放）。 */
/* 编译器证明本模块不需要「反查这个字是不是堆对象」时调用。
 *
 * 与 pa_disable_unknown_index 的区别：
 *   - disable：索引彻底不建，所有查询失败（exact-RC，要求代码里没有任何
 *     unknown 值参与 dec —— 由编译器静态证明）；
 *   - readonly：索引不维护，查询也返回失败，但**允许**代码里存在 unknown
 *     值，只是那些 unknown 必须走容器位图 / 帧记录等不依赖索引的路径。
 *
 * 实测收益：bench_rc_gen 这类「大量短命容器 + 大存活堆」的负载，索引的
 * 插入删除占 22ms（102ms → 80ms），而它一个查询都没用到。 */
void pa_set_index_readonly(void) {
    rc_index_readonly = 1;
}

void pa_disable_unknown_index(void) {
    rc_index_off = 1;
    gc_untracked_leaves = 1;
}

void pa_gc_unref_child(void* p) {
    if (!p) return;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (h->rc == PYADAMAS_RC_IMMORTAL) return;
    if (gc_phase) {
        gc_phase_dec(h, p);
        return;
    }
    // release 回调只在收集期间调用；这里兜底按正常引用释放。
    pa_rc_dec(p);
}

/* 生成器帧的堆槽释放（GC release 与异常逃出共用）：清扫阶段顺带清零，
   之后重复调用是空操作；trial/restore 阶段只调整计数、不动槽。 */
typedef struct PyAdamasExcSave PyAdamasExcSave;
void pa_exc_free_save_chain(PyAdamasExcSave* s);

void pa_gen_slot_release(int64_t* slot, int64_t own) {
    int64_t v = *slot;
    if (!v) return;
    // **非 trial/restore 阶段一律清零。**
    //
    // 原来只在 sweep 阶段清槽：普通销毁路径（协程异常收尾 + 正常收尾都跑
    // gcrel）上槽里会留一个已释放的指针，第二次释放就撞野指针 ——
    // `refcount decrement on a freed object`。
    //
    // 不能在 trial/restore 阶段清：那时只是试算计数，帧的内容之后还要用。
    if (gc_phase != GC_PHASE_TRIAL && gc_phase != GC_PHASE_RESTORE) *slot = 0;
    // own: 1 = 堆、2 = 可能非堆（注册表）、3 = 异常对象、4 = save 链。
    //
    // 3/4 是生成器 except 块里挂起时 exc_leave 写进帧槽的非 RC 对象：
    // 3 是 PyAdamasException*（裸 malloc），4 是 PyAdamasExcSave* 链。
    // 必须走各自的释放函数，不能 pa_rc_dec（那会按 RC 头读到 malloc 块前面）。
    // 0.680：trial/restore 阶段**只能试算，不能真释放**——帧的内容之后还要用。
    // 上面那句 `*slot = 0` 已经按这条不变量跳过，但 3/4 分支自己无条件 exc_free
    // 并清槽，把不变量绕过去了：生成器在 `except` 里 yield、随后任意一次 minor GC，
    // gen 帧是被跟踪对象，trial pass 会真 free 掉那个异常对象并清零，restore 阶段
    // 看到 0 回滚不了 → 恢复后 `raise` 变 RuntimeError（实测）。
    const bool trial_phase = gc_phase == GC_PHASE_TRIAL || gc_phase == GC_PHASE_RESTORE;
    if (own == 3) {
        if (trial_phase) return;
        exc_free((PyAdamasException*)(uintptr_t)v);
        *slot = 0;
        return;
    }
    if (own == 4) {
        if (trial_phase) return;
        pa_exc_free_save_chain((PyAdamasExcSave*)(uintptr_t)v);
        *slot = 0;
        return;
    }
    if (own == 2) pa_rc_dec_unknown(v);
    else pa_rc_dec((void*)(uintptr_t)v);
}

void gc_drain(void) {
    while (gc_work_len) gc_scan_object(gc_work[--gc_work_len]);
}

/* 增量收集收尾：晋升存活对象、释放清扫期攒下的引用、复位状态。 */
static void gc_incr_finish(void) {
    gc_defer_flush();   /* 0.705: deferred secondary buffers */
    /* 0.703：确保后台标记线程已退出，再释放工作栈。 */
    if (gc_bg_on) {
        double _t0 = gc_bgstat_on ? gc_now_ms() : 0.0;
        atomic_store_explicit(&gc_bg_stop, 1, memory_order_release);
        while (!atomic_load_explicit(&gc_bg_done, memory_order_acquire)) { }
        atomic_store_explicit(&gc_bg_stop, 0, memory_order_release);
        if (gc_bgstat_on) { gc_bg_term_ms += gc_now_ms() - _t0; gc_bg_terms++; }
    }
    // **重算 old_bytes，不要在旧值上累加。**
    //
    // gc_set 里的对象是本轮**全部**存活对象（major 时就是整堆），它们的
    // 字节数必须**覆盖**而不是叠加到 old_bytes 上。原来写成 `old_bytes +=`
    // 会让每轮翻倍，major_threshold = old_bytes * 2 随之暴涨……但更糟的是
    // 分片清扫路径下 gc_set 被反复遍历，old_bytes 累加到失真，阈值反而
    // 变得比实际堆小，触发 28 万次 GC（实测 gc_runs=283676）。
    int64_t live_bytes = 0, freed = 0;
    for (size_t i = 0; i < gc_set_len; ++i) {
        PyAdamasRc* h = gc_set[i];
        if (!h) { ++freed; continue; }
        /* 保留 __del__ 已调用位（存活对象可能已析构过并被复活）。 */
        h->marked = (uint8_t)(h->marked & PYADAMAS_RC_DEL_CALLED);
        live_bytes += h->size + PYADAMAS_RC_HDR;
    }
    old_bytes = live_bytes;
    // **先把 gc_phase 复位，再处理 gc_pend。**
    //
    // 顺序反了会死循环：pa_rc_dec 看到 gc_phase != 0 就把对象重新登记进
    // gc_pend（gc_phase_dec 的 INCR_MARK 分支），而这里正在遍历 gc_pend ——
    // 对象永远释放不掉。实测 174_gc_construct_roots 漏 21KB 就是这个原因。
    gc_phase = GC_PHASE_NONE;
    pa_rc_mode_refresh();
    gc_mark_sweep = 0;
    gc_incr_state = 0;
    gc_incr_remaining = 0;
    pa_rc_mode_refresh();
    __atomic_store_n(&gc_need_check, 0, __ATOMIC_RELAXED);   /* 本轮增量做完，清标志 */
    gc_set = NULL;
    gc_set_len = 0;
    gc_tab = NULL;
    gc_tab_cap = 0;
    gc_work = NULL;
    gc_work_len = 0;
    gc_sweeping = 0;
    // 现在 gc_phase 是 0，pa_rc_dec 会走正常释放路径。
    // 注意 pa_rc_dec 可能级联释放更多对象（改 gc_pend 吗？不会 —— 此时
    // gc_phase 已为 0，走的是直接 free 路径）。
    int64_t pend_n = gc_pend_len;
    gc_pend_len = 0;
    for (int64_t i = 0; i < pend_n; ++i) pa_rc_dec(gc_pend[i]);
    stat_gc_live = old_bytes;
    alloc_since_gc = 0;
    // 按 Go pacer 公式重算下一轮 minor 阈值（同 gc_collect 里的逻辑）。
    {
        int64_t live = old_bytes;
        int64_t roots = (int64_t)temp_len * (int64_t)sizeof(void*);
        int64_t target = live + (live + roots);
        if (target < (int64_t)PYADAMAS_GC_THRESHOLD)
            target = (int64_t)PYADAMAS_GC_THRESHOLD;
        young_threshold = target;
    }
    // 至少连续两轮空扫才退避，避免刚完成晋升就推迟第一轮真实回收。
    alloc_since_major = 0;
    if (freed) gc_zero_free_streak = 0;
    else if (gc_zero_free_streak < 3) ++gc_zero_free_streak;
    int64_t mt = old_bytes * (gc_zero_free_streak >= 2 ? 1 << gc_zero_free_streak : 2);
    const int64_t floor = 4 * (int64_t)PYADAMAS_GC_THRESHOLD;
    major_threshold = mt < floor ? floor : mt;
    if (gc_stats_on) gc_major_freed = freed;
}

/* 推进增量标记/清扫。**有界步数**，由分配点驱动（Go 的 mark assist）。 */
/* ── 写屏障（照抄 Go 的 Dijkstra 插入屏障）────────────────────
 *
 * Go 的写屏障（runtime/mwbbuf.go）：标记期间任何指针写入，都把**新值**
 * 记进每 P 的缓冲区；缓冲区满了就 flush，把里面指向白色对象的指针标记
 * 成灰色并放进标记队列。这样「标记开始后才建立的可达关系」不会漏标。
 *
 * 我们的情况：增量标记期间对象图会变（13_gc 里 a.next = b 就是例子）。
 * 没有屏障的话：a 在标记前已被扫描（标记成黑色），之后 a.next = b 写入，
 * b 永远扫不到 → 被误判为垃圾回收掉 → 段错误。
 *
 * 本地化：不做每 P 缓冲区（我们单线程、没有 P），直接「写入即标灰」。
 * 代价是每次写入多一次判断 + 可能的入队，换来正确性。 */
/* Go 的 allocate-black：标记期间新分配的对象直接标黑。
 *
 * 理由（Go 的设计文档同样如此）：新分配的对象一定可达（刚被创建，
 * 调用方还持有引用），所以它不可能在本轮被回收；而且它可能引用更老的
 * 对象 —— 但那些老对象要么已经被扫描过、要么会在后续队列里被扫到。
 *
 * 不标黑会怎样：新对象在 gc_set 里没有位置（gc_set 是标记开始时拍的
 * 快照），清扫阶段扫不到它 —— 它会被当成垃圾 free 掉，而调用方还拿着
 * 指针。这正是 13_gc 段错误的原因。
 *
 * 注意：标黑只对**本轮集合内**的对象有意义，但新对象不在集合里，所以
 * 这里只是把它从「可能被扫到」变成「明确跳过」—— 实际实现是：让
 * gc_free_body 不碰它，靠 rc 正常释放。 */
/* Go 的 allocate-black：标记期间新分配的对象**直接视为存活**。
 *
 * 关键点：新对象不在本轮 gc_set 快照里，所以清扫阶段扫不到它 ——
 * 它天然不会被 GC 回收。**不能**给它打 MARK 位：MARK 位的语义是
 * 「本轮集合内、已标记存活」，而新对象根本不在集合里，打上去会让
 * 后续逻辑（gc_incr_finish 的晋升循环、增量清扫）把它当成集合成员
 * 处理，反而漏掉它 —— 实测 174_gc_construct_roots 漏 21KB。
 *
 * 所以这里是**空操作**，只作为语义占位：新对象靠 RC 正常释放，
 * 不参与本轮 GC。真正需要保证的是「新对象引用的老对象不被误回收」，
 * 那由写屏障负责（见 gc_write_barrier）。 */
static void gc_alloc_black(PyAdamasRc* h) {
    (void)h;
}

/* **0.702：缓冲式写屏障（照 Go wbBuf 的思路）。**
   原来每次屏障直调 gc_mark：读对象头（可能跨缓存行、冷）、查 IMMORTAL/YOUNG/
   MARK 三个位、再推标记栈 —— 每次几条指令 + 一到两次可能未命中的 cache 访问。
   改成先把裸指针存进缓冲，满了再批量走 gc_mark：屏障本体缩成
   「门控 + 一次 store + 一次自增 + 比较」，把去重和入栈摊销到批量上，
   且批量遍历缓冲是顺序访问（预取友好）。

   正确性：标记栈上的对象只是「待扫描」，扫描发生在标记结束时统一进行；
   本缓冲里的值同理 —— **只要在进入清扫之前把缓冲排空**，就不会漏标。
   排空点：gc_incr_step 的 state1→2 转换前、gc_incr_finish 开头、以及本函数
   满缓冲时。三者覆盖全部「标记结束」路径。 */
#define GC_WB_CAP 4096
static int64_t gc_wb_buf[GC_WB_CAP];
static size_t gc_wb_len;

static void gc_wb_flush(void) {
    size_t n = gc_wb_len;
    gc_wb_len = 0;
    for (size_t i = 0; i < n; ++i) gc_mark((uintptr_t)gc_wb_buf[i]);
}

static void gc_write_barrier(int64_t v) {
    // 只在标记阶段生效；清扫/空闲阶段写入不需要屏障。
    if (gc_incr_state != 1) return;
    if (!v) return;
    gc_wb_buf[gc_wb_len++] = v;
    if (gc_wb_len == GC_WB_CAP) gc_wb_flush();
}

void pa_gc_write_barrier(int64_t v) { gc_write_barrier(v); }

#if !defined(_WIN32)
/* 0.703: background marker thread body. */
static void* gc_bg_marker(void* arg) {
    (void)arg;
    gc_in_bg_marker = 1;
    gc_tl_len = 0;
    for (;;) {
        if (atomic_load_explicit(&gc_bg_stop, memory_order_acquire)) break;
        PyAdamasRc* h = NULL;
        if (gc_tl_len) {
            h = gc_tl_stack[--gc_tl_len];   /* 私有栈优先，无原子操作 */
        } else {
            gc_wq_acquire();
            if (gc_work_len) h = gc_work[--gc_work_len];
            gc_wq_release();
        }
        if (!h) break;
        gc_scan_object(h);
        if (gc_stats_on) ++gc_incr_objs;
    }
    /* 退出前把私有栈里的残余搬回共享栈，让 mutator 的 termination 能看见。 */
    if (gc_tl_len) {
        gc_wq_acquire();
        for (size_t i = 0; i < gc_tl_len && gc_work_len < gc_work_buf_cap; ++i)
            gc_work[gc_work_len++] = gc_tl_stack[i];
        gc_tl_len = 0;
        gc_wq_release();
    }
    gc_in_bg_marker = 0;
    atomic_store_explicit(&gc_bg_done, 1, memory_order_release);
    return NULL;
}
#endif

static void gc_bgstat_report(void) {
    fprintf(stderr, "[bgstats] spawns=%lld spawn_ms=%.2f | term_waits=%lld term_ms=%.2f\n",
            (long long)gc_bg_spawns, gc_bg_spawn_ms, (long long)gc_bg_terms, gc_bg_term_ms);
}

static void gc_bg_spawn(void) {
#if defined(_WIN32)
    /* Win64 运行期暂无线程池：后台标记线程关闭，走纯增量标记。 */
    gc_bg_on = 0;
#else
    pthread_t t;
    atomic_store_explicit(&gc_bg_done, 0, memory_order_release);
    double _t0 = gc_bgstat_on ? gc_now_ms() : 0.0;
    if (pthread_create(&t, NULL, gc_bg_marker, NULL) != 0) { gc_bg_on = 0; return; }
    pthread_detach(t);
    if (gc_bgstat_on) { gc_bg_spawn_ms += gc_now_ms() - _t0; gc_bg_spawns++; }
#endif
}

/* 所有清扫共用两阶段协议。必须在释放首个本体前交还全部白对象的出边，
   否则死→活边残留在 rc 上，或后续 release 会看见已拆掉的对象。
   大集合两次分片之间会恢复用户代码，弱引用也必须在第一片前全部失效。 */
static void gc_begin_sweep(void) {
    gc_phase = GC_PHASE_SWEEP;
    gc_sweeping = 1;
    pa_rc_mode_refresh();
    for (size_t i = 0; i < gc_set_len; ++i) {
        PyAdamasRc* h = gc_set[i];
        if ((h->marked & PYADAMAS_RC_MARK) || h->rc == PYADAMAS_RC_IMMORTAL) continue;
        void* p = (char*)h + PYADAMAS_RC_HDR;
        if (__builtin_expect(pa_weak_hook != NULL, 0)) pa_weak_hook(p);
        if (pa_rc_release_of(h)) pa_rc_release_of(h)(p);
    }
}

static void gc_sweep_major(size_t budget) {
    while (gc_incr_sweep_pos < gc_set_len && budget-- > 0) {
        size_t pos = gc_incr_sweep_pos++;
        PyAdamasRc* h = gc_set[pos];
        if (gc_stats_on && gc_incr_state) ++gc_incr_objs;
        if ((h->marked & PYADAMAS_RC_MARK) || h->rc == PYADAMAS_RC_IMMORTAL) continue;
        if (rc_stats_on) ++stat_gc_freed;
        gc_free_body(h);
        gc_set[pos] = NULL;
    }
    if (gc_incr_sweep_pos == gc_set_len) gc_incr_finish();
}

static void gc_stats_major_slice(double start, int step) {
    double ms = gc_now_ms() - start;
    gc_major_ms += ms;
    if (step) { ++gc_incr_calls; gc_incr_ms += ms; }
    if (!gc_incr_state) gc_stats_report(1, gc_major_size, gc_major_freed, gc_major_ms);
}

static void gc_incr_advance(void);
static void gc_incr_step_body(void) {
    double start = gc_stats_on ? gc_now_ms() : 0;
    gc_incr_advance();
    if (gc_stats_on) gc_stats_major_slice(start, 1);
}

/* 未拿到收集许可时，保留下一次分配点重试的倒计数。 */
static void gc_incr_step(void) {
    if (!pa_vt_gc_may_collect()) { gc_incr_remaining = GC_INCR_STRIDE; return; }
    gc_incr_step_body();
    pa_vt_gc_leave();
}
static void gc_incr_advance(void) {
    // 本轮做完后重新装填，直到整个清扫完成。
    gc_incr_remaining = GC_INCR_STRIDE;
    __atomic_store_n(&gc_need_check, 1, __ATOMIC_RELAXED);   /* 增量有待办 */
    int budget = GC_MARK_BUDGET;
    if (gc_incr_state == 1) {
        if (gc_bg_on) {
            /* 标记在后台线程跑；线程排空后由 mutator 做 mark-termination。
               线程退出后屏障可能又推进新对象 —— 这里同步排掉残余，
               **不重新起线程**（每次 pthread_create ~50us，实测让 thread 模式
               比纯增量还慢 10%）。残余量很小（屏障缓冲 4K 一批）。 */
            if (!atomic_load_explicit(&gc_bg_done, memory_order_acquire)) return;
            gc_wb_flush();
            gc_wq_acquire();
            budget = (int)gc_work_len;
            gc_wq_release();
            while (budget-- > 0) {
                PyAdamasRc* wh = NULL;
                gc_wq_acquire();
                if (gc_work_len) wh = gc_work[--gc_work_len];
                gc_wq_release();
                if (!wh) break;
                gc_scan_object(wh);
                if (gc_stats_on) ++gc_incr_objs;
            }
            gc_wq_acquire();
            budget = (int)gc_work_len;
            gc_wq_release();
            if (budget > 0) return;   /* 还有残余，下一轮继续 */
        } else {
            while (gc_work_len && budget-- > 0) { gc_scan_object(gc_work[--gc_work_len]); if (gc_stats_on) ++gc_incr_objs; }
        }
        if (gc_work_len == 0) {
            // 最后一批屏障可能又标灰了对象；其传递闭包同样要在清扫前扫完。
            gc_wb_flush();
            if (gc_work_len) return;
            gc_begin_sweep();
            gc_sweep_major(gc_set_len);
        }
        return;
    }
    gc_sweep_major(GC_SWEEP_BUDGET);
}

/* 诊断模式的根扫描顺序：先精确根（已知堆槽），再保守根（临时区、
   unknown 槽、寄存器），每一段都排空工作栈。根集合最终仍是并集，
   与一次扫完等价；区别只是能统计「第二、三段新标记的对象」——它们
   就是没有精确根能到、只被保守根维持的那批（误报保留的直接度量）。 */
static void gc_scan_roots_split(void) {
    gc_scan_frames(GC_FRAMES_SLOTS_EXACT);
    gc_drain();
    gc_cons_phase = 1;
    gc_cons_src = 0;
    gc_scan_frames(GC_FRAMES_TEMP);
    gc_drain();
    gc_cons_src = 1;
    gc_scan_frames(GC_FRAMES_SLOTS_CONS);
    gc_drain();
    gc_cons_src = 2;
    gc_scan_registers();
    pa_vt_gc_scan_parked_regs();
    gc_drain();
    gc_cons_phase = 0;
}

static double gc_now_ms(void);
static double gc_now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1e3 + (double)ts.tv_nsec / 1e6;
}

static void gc_free_body(PyAdamasRc* h) {
    // 清扫绕过 dtor，弱引用节点必须自行从旁表摘链。
    if (h->kind == PYADAMAS_RC_WEAKREF) pa_weakref_dtor_forward((char*)h + PYADAMAS_RC_HDR);
    rc_unlink(h);
    if (pa_rc_kind_is_obj_payload(h->kind))
        free_attached_exception((char*)h + PYADAMAS_RC_HDR, h->size);
    if (h->kind == PYADAMAS_RC_LIST) {
        PyAdamasList* l = (PyAdamasList*)((char*)h + PYADAMAS_RC_HDR);
        // 合并分配的小列表：data 内联在头块尾部，随 free(h) 一起还掉。
        if (l->data != list_inline_at(l)) free(l->data);
        // 逐元素堆位图也是堆内存，必须一起还掉（GC 清扫路径不走 list_destroy）。
        free(l->heap_bits);
        l->heap_bits = NULL;
    } else if (h->kind == PYADAMAS_RC_DICT) {
        PyAdamasDict* d = (PyAdamasDict*)((char*)h + PYADAMAS_RC_HDR);
        free(d->entries);
        free(d->order);
        free(d->index);
    } else if (h->kind == PYADAMAS_RC_STR) {
        // 非 ASCII 串可能挂着懒码点索引（GC 清扫不走 str_pool_put）。
        str_cp_index_free((PyAdamasStr*)((char*)h + PYADAMAS_RC_HDR));
    } else if (h->kind == PYADAMAS_RC_BUFFER) {
        // 0.537：buffer 的连续内存块（GC 清扫路径不走 buffer_destroy）。
        pa_buffer_release_data((char*)h + PYADAMAS_RC_HDR);
    }
#if !PA_INST_POOL_OFF
    if (h->kind == PYADAMAS_RC_INSTANCE && inst_pool_put(h)) return;
#endif
    PA_DBG_FREE(h);
}

/* 退出快速释放（PYADAMAS_FAST_EXIT，默认开，=0 回退）：与 gc_free_body 同一套
   kind 分支，但**跳过 rc_unlink** —— 退出时堆链与 RC 索引页表马上整表丢弃，
   逐对象摘链/删索引是纯记账。只用于 pa_gc_shutdown 的「整堆皆垃圾」阶段。 */
static void gc_free_body_fast_exit(PyAdamasRc* h) {
    if (h->kind == PYADAMAS_RC_WEAKREF) pa_weakref_dtor_forward((char*)h + PYADAMAS_RC_HDR);
    if (pa_rc_kind_is_obj_payload(h->kind))
        free_attached_exception((char*)h + PYADAMAS_RC_HDR, h->size);
    if (h->kind == PYADAMAS_RC_LIST) {
        PyAdamasList* l = (PyAdamasList*)((char*)h + PYADAMAS_RC_HDR);
        if (l->data != list_inline_at(l)) free(l->data);
        free(l->heap_bits);
    } else if (h->kind == PYADAMAS_RC_DICT) {
        PyAdamasDict* d = (PyAdamasDict*)((char*)h + PYADAMAS_RC_HDR);
        free(d->entries);
        free(d->order);
        free(d->index);
    } else if (h->kind == PYADAMAS_RC_STR) {
        str_cp_index_free((PyAdamasStr*)((char*)h + PYADAMAS_RC_HDR));
    } else if (h->kind == PYADAMAS_RC_BUFFER) {
        pa_buffer_release_data((char*)h + PYADAMAS_RC_HDR);
    }
    /* 实例块是 slab（inst_pool_refill 一次 malloc 64 个 stride，块是子切片，
       不能单独 free）——与 gc_free_body 同口径挂回池。 */
#if !PA_INST_POOL_OFF
    if (h->kind == PYADAMAS_RC_INSTANCE && inst_pool_put(h)) return;
#endif
    PA_DBG_FREE(h);
}

/* PYADAMAS_FAST_EXIT（默认开，=0 回退）：退出清扫跳过逐对象摘链/删索引。 */
static int pa_rt_fast_exit_on(void) {
    static int on = -1;
    if (on < 0) {
        const char* e = getenv("PYADAMAS_FAST_EXIT");
        on = !(e != NULL && e[0] == '0' && e[1] == '\0');
    }
    return on;
}

/* ── 增量标记（照抄 Go 的并发标记结构，本地化为 RC+GC 混合）─────
 *
 * Go 的做法（src/runtime/mgcmark.go 的 gcDrain）：
 *   1. 标记工作放在全局队列（gcWork）+ 每 P 本地队列；
 *   2. 后台 worker goroutine 不断从队列取对象、扫描、把子对象入队；
 *   3. 写屏障保证「标记期间新写入的指针」也被记录，不会漏标；
 *   4. 分配速率太快时，分配方（mutator）自己「辅助」标记（mark assist）。
 *
 * 我们的情况：单线程、没有 goroutine 调度，但**有天然的分片点** ——
 * 每次 rc_alloc 都是一次「回到运行时的机会」。所以：
 *
 *   - gc_collect 不再一口气标完，只做根扫描 + 启动增量标记；
 *   - 每次 rc_alloc 推进固定预算（GC_MARK_BUDGET 个对象）；
 *   - 队列清空后进入清扫阶段，同样按预算分片；
 *   - 全程 gc_phase 非 0，rc_alloc 的触发逻辑要尊重它。
 *
 * 这就是 Go 的 mark assist 思想：**让分配方为 GC 付账**，把一次几毫秒的
 * 停顿摊成几百次几十微秒的小步。 */


static void gc_collect_body(int major);
static void gc_collect(int major) {
    // 显式收集也不能在分片之间覆盖尚未完成的快照。
    if (gc_phase) return;
    if (getenv("PYADAMAS_VT_GC_PREEMPT_DEBUG")) fprintf(stderr, "[gc] collect major=%d\n", major);
    /* dtor 级联（含深链闸待排空的 rc_trash）期间不发起新收集。
       级联中途的父容器已摘链、子引用还挂在它的缓冲里，新开的 major GC
       会把这批「只有半死父容器指向」的对象当垃圾 free 掉，随后 dtor
       继续 dec 已释放块（基线可复现的 UAF，见 118 文档）。收集推迟到级联
       结束后的下一次分配：分配记账/阈值不清，gc_need_check 也保持置位，
       所以只是延后，不会漏收。 */
    if (__builtin_expect(rc_destroy_depth != 0 || rc_trash_len != 0, 0)) return;
    if (!pa_vt_gc_may_collect()) return;
    /* A parked owner may be inside a destructor with a detached batch. */
    if (!pa_heap_per_m_fast || !pa_heap()->pend_draining) gc_collect_body(major);
    pa_vt_gc_leave();
}
static void gc_collect_body(int major) {
    if (!gc_ready || !heap_head || !gc_stack_top) {
        alloc_since_gc = 0;
        return;
    }
    /* 诊断模式：单独计本回合耗时，并把「保守根兜底」计数清零。 */
    double st0 = 0;
    if (gc_stats_on) {
        st0 = gc_now_ms();
        for (int i = 0; i < 3; ++i) {
            gc_cons_objs[i] = 0;
            gc_cons_bytes[i] = 0;
        }
    }
    double t0 = 0, t1 = 0, t2 = 0, t3 = 0, t4 = 0, t5 = 0, t6 = 0;
    if (getenv("PYADAMAS_GC_TIMING")) t0 = gc_now_ms();

    // 1. 组装本轮集合。
    if (major) {
        gc_reserve_set(gc_tracked_count);
        gc_set_len = 0;
        for (PyAdamasRc* h = heap_head; h; h = h->next) {
            /* 保留 __del__ 已调用位。 */
            h->marked = (uint8_t)(PYADAMAS_RC_YOUNG |
                                 (h->marked & PYADAMAS_RC_DEL_CALLED));
            gc_set_buf[gc_set_len++] = h;
        }
        young_len = 0;
        old_bytes = 0;
    } else {
        gc_reserve_set(young_len);
        if (young_len) memcpy(gc_set_buf, young_buf, sizeof(PyAdamasRc*) * young_len);
        gc_set_len = young_len;
        young_len = 0;
    }
    gc_set = gc_set_buf;
    if (gc_set_len == 0) {
        alloc_since_gc = 0;
        return;
    }
    if (rc_stats_on) {
        stat_gc_runs++;
        if (major) stat_gc_major++;
        else stat_gc_minor++;
    }
    if (gc_set_len > gc_work_buf_cap) {
        free(gc_work_buf);
        gc_work_buf = (PyAdamasRc**)malloc(sizeof(PyAdamasRc*) * gc_set_len);
        if (!gc_work_buf) panic_c("out of memory");
        gc_work_buf_cap = gc_set_len;
    }
    gc_work = gc_work_buf;
    gc_work_len = 0;
    gc_tab_build();
    /* IMMORTAL（rc = INT64_MIN）对象语义上是永久根，但它们既不在
       gc_globals 里、也不在栈/寄存器上（例如 sys_stream_files 只是
       C 静态数组），根扫描扫不到。必须在集合装配后显式标活并入队，
       否则 minor 的 trial-deletion 会把它当垃圾清扫掉 —— 实测
       sys.stdout/sys.stderr 的文件对象被 minor GC 误 free。 */
    for (size_t i = 0; i < gc_set_len; ++i) {
        PyAdamasRc* ih = gc_set[i];
        if (ih->rc == PYADAMAS_RC_IMMORTAL)
            gc_mark((uintptr_t)ih + (uintptr_t)PYADAMAS_RC_HDR);
    }
    /* A major collection cannot infer these roots from positive RC alone.
       Workers are quiescent; mark only entries in this collection set. */
    if (major && pa_heap_per_m_fast) {
        PaHeap* hp = pa_heap();
        pending_lock(hp);
        for (PaPendingBatch* b = pending_head(hp); b; b = b->next)
            for (size_t i = 0; i < b->len; ++i) gc_mark((uintptr_t)(b->items[i] + 1));
        pending_unlock(hp);
    }
    if (t0) t1 = gc_now_ms();

    gc_mark_sweep = major;
    if (major) {
        gc_incr_sweep_pos = 0;
        if (gc_stats_on) {
            gc_major_size = gc_set_len;
            gc_major_ms = 0;
            gc_stats_roots(1);
        }
        for (int64_t i = 0; i < gc_n_globals; ++i)
            gc_mark((uintptr_t)*(void**)gc_globals[i]);
        pa_exc_mark_saved();
        for (int64_t i = 0; i < temp_len; ++i) gc_mark((uintptr_t)temp_stack[i]);
        // 分段统计会同步排空工作栈；增量标记时不能让诊断改变工作分布。
        if (gc_stats_on && !gc_incr_mark_on) gc_scan_roots_split();
        else {
            gc_scan_frames(GC_FRAMES_ALL);
            gc_scan_registers();
            pa_vt_gc_scan_parked_regs();
        }
        pa_vt_gc_scan();   /* 挂起 vthread 的帧链 + temp 栈 */
        if (t0) t2 = gc_now_ms();
        if (gc_incr_mark_on) {
            gc_incr_state = 1;
            gc_incr_remaining = GC_INCR_STRIDE;
            __atomic_store_n(&gc_need_check, 1, __ATOMIC_RELAXED);
            gc_phase = GC_PHASE_INCR_MARK;
            pa_rc_mode_refresh();
            if (gc_bg_on) gc_bg_spawn();
        } else {
            gc_wb_flush();
            gc_drain();
            gc_begin_sweep();
            if (gc_set_len < GC_INCR_MIN_SET) {
                gc_sweep_major(gc_set_len);
            } else {
                // 白对象已交还出边。后续分片只释放本体；片间的普通 dec
                // 暂存到 gc_pend，以免释放仍在快照里的存活对象。
                gc_incr_state = 2;
                gc_incr_remaining = GC_INCR_STRIDE;
                __atomic_store_n(&gc_need_check, 1, __ATOMIC_RELAXED);
                gc_phase = GC_PHASE_INCR_MARK;
                pa_rc_mode_refresh();
            }
        }
        if (gc_stats_on) gc_stats_major_slice(st0, 0);
        if (t0) fprintf(stderr, "[gc] major roots=%.2f ms state=%d\n", t2 - t1, gc_incr_state);
        return;
    } else {
        // 2. 试探减计数：集合内对象之间的出边全部减掉。
        gc_phase = GC_PHASE_TRIAL;
        pa_rc_mode_refresh();
        for (size_t i = 0; i < gc_set_len; ++i) {
            PyAdamasRc* h = gc_set[i];
            if (pa_rc_release_of(h)) pa_rc_release_of(h)((char*)h + PYADAMAS_RC_HDR);
        }
        if (t0) t2 = gc_now_ms();

        // 3. 根：减完仍 > 0 的说明被集合外引用；再保守扫帧记录和寄存器兜住
        //    unknown 局部槽这类「借来的」引用（它们不计入 rc）。exact-RC 模式下
        //    所有引用都归某个槽/临时值/容器所有，真实 rc 已经够用。
        for (size_t i = 0; i < gc_set_len; ++i) {
            PyAdamasRc* h = gc_set[i];
            /* IMMORTAL 的 rc 是 INT64_MIN，用 `rc > 0` 判定会把它当死对象；
               它已经在集合装配后被标活，这里再放行一次作为防御。 */
            if ((h->rc > 0 || h->rc == PYADAMAS_RC_IMMORTAL) &&
                !(h->marked & PYADAMAS_RC_MARK)) {
                h->marked |= PYADAMAS_RC_MARK;
                gc_work[gc_work_len++] = h;
            }
        }
        if (!gc_untracked_leaves) {
            if (gc_stats_on) {
                gc_stats_roots(1);
                gc_scan_roots_split();
            } else {
                gc_scan_frames(GC_FRAMES_ALL);
                gc_scan_registers();
                pa_vt_gc_scan_parked_regs();
            }
            pa_vt_gc_scan();   /* 挂起 vthread 的帧链 + temp 栈 */
        } else if (gc_stats_on) {
            // exact-RC 模式：所有引用都归槽/临时值/容器所有，没有保守根。
            gc_stats_roots(0);
        }
        gc_drain();
        if (t0) t3 = gc_now_ms();

        // 4. 恢复存活对象的出边计数。
        gc_phase = GC_PHASE_RESTORE;
        pa_rc_mode_refresh();
        for (size_t i = 0; i < gc_set_len; ++i) {
            PyAdamasRc* h = gc_set[i];
            if ((h->marked & PYADAMAS_RC_MARK) && pa_rc_release_of(h))
                pa_rc_release_of(h)((char*)h + PYADAMAS_RC_HDR);
        }
        if (t0) t4 = gc_now_ms();
    }

    // 5. minor 的集合内引用已经试减，只需交还集合外的引用。
    gc_begin_sweep();
    int64_t freed = 0;
    for (size_t i = 0; i < gc_set_len; ++i) {
        PyAdamasRc* h = gc_set[i];
        /* IMMORTAL 永不回收（集合装配时已标活，这里再兜一次）。 */
        if (h->rc == PYADAMAS_RC_IMMORTAL) continue;
        if (h->marked & PYADAMAS_RC_MARK) continue;
        if (rc_stats_on) stat_gc_freed++;
        freed++;
        gc_free_body(h);
        /* 释放过的槽清空：后面的晋升阶段还要遍历这张表，而这里的 free
           可能把整页还给系统（Windows 的堆管理器会直接 decommit），
           再去读 h->marked 就是访问已释放内存。放在这里清空，晋升阶段
           只需要判空，语义上与「marked 里没有 MARK」完全等价。 */
        gc_set[i] = NULL;
    }
    gc_sweeping = 0;
    gc_phase = GC_PHASE_NONE;
    pa_rc_mode_refresh();
    gc_mark_sweep = 0;
    if (t0) t5 = gc_now_ms();

    // 6. 晋升：本轮存活的新生代变成老生代。被清扫掉的槽已经是 NULL，
    // 这里不能再解引用它们。
    for (size_t i = 0; i < gc_set_len; ++i) {
        PyAdamasRc* h = gc_set[i];
        if (!h) continue;
        /* 保留 __del__ 已调用位，复活对象再次归零时不再进用户析构。 */
        h->marked = (uint8_t)(h->marked & PYADAMAS_RC_DEL_CALLED);
        old_bytes += h->size + PYADAMAS_RC_HDR;
    }
    // 7. 清扫期攒下的老对象引用，现在按正常 RC 释放（可能级联）。
    for (size_t i = 0; i < gc_pend_len; ++i) pa_rc_dec(gc_pend[i]);
    gc_pend_len = 0;
    if (t0) t6 = gc_now_ms();

    size_t n_set = gc_set_len;
    gc_set = NULL;
    gc_set_len = 0;
    gc_tab = NULL;
    gc_tab_cap = 0;
    gc_work = NULL;
    gc_work_len = 0;
    stat_gc_live = old_bytes;
    alloc_since_gc = 0;
    // **按 Go pacer 的思路算下一轮 minor 的触发阈值。**
    //
    // 原来 young_threshold 是固定 2MB，与存活堆大小无关：小堆上太保守
    // （频繁扫描），大堆上又太激进（扫得贵却没换来回収量）。
    //
    // Go 的目标堆公式（docs/gc-guide 的 GOGC 一节）：
    //     Target heap = Live heap + (Live heap + GC roots) * GOGC / 100
    // 即「下次收集前允许再分配的新内存 ≈ 存活堆 * GOGC%」。
    //
    // 取 GOGC=100（新分配量达到存活堆一倍时再收集），下限 PYADAMAS_GC_THRESHOLD
    // （2MB）—— 与 Go 的 4MiB 最小堆同理，避免小堆上阈值退化到几百字节、
    // 每次分配都触发收集。
    {
        int64_t live = old_bytes;
        int64_t roots = (int64_t)temp_len * (int64_t)sizeof(void*);
        int64_t target = live + (live + roots);   /* GOGC=100 */
        if (target < (int64_t)PYADAMAS_GC_THRESHOLD)
            target = (int64_t)PYADAMAS_GC_THRESHOLD;
        young_threshold = target;
    }
    if (gc_stats_on) gc_stats_report(0, n_set, freed, gc_now_ms() - st0);
    if (t0)
        fprintf(stderr,
                "[gc] %s n=%zu freed=%lld live=%lld tab=%.2f trial=%.2f mark=%.2f "
                "restore=%.2f sweep=%.2f pend=%.2f ms\n",
                major ? "major" : "minor", n_set, (long long)freed,
                (long long)old_bytes, t1 - t0, t2 - t1, t3 - t2, t4 - t3, t5 - t4,
                t6 - t5);
}

void pa_gc_collect(void) { gc_collect(1); }

// 程序退出：所有还活着的堆对象（包括环）一次性还给系统。
void pa_gc_shutdown(void) {
    pa_class_names_shutdown();
    pa_any_stats_dump();
    pa_heap_drain_all();
    // 分片清扫开始前已交还白对象的出边。必须真正扫完，否则下面的
    // 全堆 release 会对剩余白对象重复交还。退出时已经没有并行 mutator。
    while (gc_incr_state) gc_incr_step_body();
    // Future 和挂起帧中的异常记录可长于值本体，整堆清扫前先交还这些引用。
    pa_exc_detach_values();
    // 先放掉全局根：sys.argv 的字符串在 exact-RC 模式下不在 GC 堆链上，
    // 只能靠 RC 释放（见 pa_sys_argv_shutdown 的注释）。
    pa_sys_argv_shutdown();
    // 常量 float 盒缓存持有引用：必须**在堆链清扫之前**归还。默认（索引
    // 叶子模式）盒不在链上，但 PYADAMAS_GC_CONSERVATIVE=1 时盒是 tracked
    // 对象、随链 free；清扫后再 dec 会读已释放的头。池本身留到最后清。
    pa_any_float_cache_shutdown();
    // **先按「整堆都是垃圾」的 sweep 口径把出边交出来，再统一 free。**
    //
    // 字符串（以及 exact-RC 模式的其它叶子）不在堆链上，只靠 RC 释放：
    // 如果直接 free 容器，它们引用着的字符串永远到不了 rc==0，LeakSanitizer
    // 会报 Direct leak。以前字符串全在链上、随链一起 free 所以看不出来；
    // 0.321 起字符串是索引叶子，必须在释放容器之前减掉这些边。
    //
    // 语义与 major sweep 完全一致（gc_mark_sweep=1：集合内子对象本来就要
    // 跟着 free，不参与 dec；集合外叶子由 gc_phase_dec 的就地释放 / gc_pend
    // 处理），只是这里没有 trial/mark —— 退出时一切皆垃圾。
    gc_sweeping = 1;
    gc_mark_sweep = 1;
    gc_wb_flush();  /* 0.702: 清扫前排空缓冲式写屏障，否则漏标 */
    gc_phase = GC_PHASE_SWEEP;
    pa_rc_mode_refresh();
    /*（bt2）：堆里从未出现过非永生 untracked/leaf 对象时，release 阶段
       对全 tracked 出边是纯空转（sweep 相位下 gc_phase_dec 只查 MARK 位就
       返回）—— 整段跳过。链上对象全部由本函数后面的 fast-exit 循环释放，
       语义不变；只要出现过任何叶子就完全走原路径。见 gc_untracked_seen。 */
    if (__builtin_expect(gc_untracked_seen || !rc_fastpath_on, 1)) {
        for (PyAdamasRc* h = heap_head; h; h = h->next) {
            if (pa_rc_release_of(h)) pa_rc_release_of(h)((char*)h + PYADAMAS_RC_HDR);
        }
    }
    gc_phase = GC_PHASE_NONE;
    pa_rc_mode_refresh();
    gc_mark_sweep = 0;
    // **先还清扫期攒下的「集合外」引用，再 free 整条堆链。**
    //
    // 增量标记打开时（PYADAMAS_GC_INCR_MARK=1）gc_pend 里可能混进「链上、
    // 但仍属集合内」的对象（gc_phase_dec 的 INCR_MARK 分支不区分新老对象）。
    // 原来顺序是先 `while (heap_head) gc_free_body()` 再 dec pend：链上对象
    // 已被 free，pend 里还指着它们 → ASan heap-use-after-free（读已释放的
    // rc 头）。先 dec 会让这些对象的引用归零、顺手从链上摘掉，后续 free 循环
    // 只剩真正没人引用的对象；集合外叶子也照旧在此处级联释放。
    {
        size_t pn = gc_pend_len;
        gc_pend_len = 0;
        for (size_t i = 0; i < pn; ++i) pa_rc_dec(gc_pend[i]);
    }
    if (pa_heap_per_m_fast) pa_heap_drain_all();
    /* PYADAMAS_FAST_EXIT（默认开，=0 回退）：退出时整堆都是垃圾，用不摘链/
       不删索引的快速释放替代 gc_free_body，最后整表释放索引页。必须放在
       release 阶段与 gc_pend dec 之后（那两步仍会查索引）。per-M 堆不共用
       这条路径（索引页按 M 分离，收尾在下面统一切）。 */
    if (!pa_heap_per_m_fast && pa_rt_fast_exit_on()) {
        while (heap_head) {
            PyAdamasRc* h = heap_head;
            heap_head = h->next;
            gc_free_body_fast_exit(h);
        }
        /* 索引里现在全是已释放块的陈旧登记：整表释放（退出路径不再查索引；
           留着反而会让 rc_shutdown 的残留临时值探针命中悬空地址）。索引本来就
           没建（exact-RC 关索引）时跳过：leaf_index_shutdown 要扫满桶表，
           在热退出路径上是固定 ~56K Ir。 */
        if (rc_index_off == 0) {
            leaf_index_shutdown();
            rc_page_shutdown();
        }
    } else {
        while (heap_head) gc_free_body(heap_head);
    }
    gc_sweeping = 0;
    alloc_since_gc = 0;
    alloc_since_major = 0;
    old_bytes = 0;
    young_len = 0;
    free(young_buf);
    young_buf = NULL;
    young_cap = 0;
    free(gc_globals);
    gc_globals = NULL;
    gc_n_globals = 0;
    gc_globals_cap = 0;
    free(gc_work_buf);
    gc_work_buf = NULL;
    gc_work_buf_cap = 0;
    free(gc_set_buf);
    gc_set_buf = NULL;
    gc_set_buf_cap = 0;
    free(gc_tab_buf);
    gc_tab_buf = NULL;
    gc_tab_buf_cap = 0;
    free(gc_pend);
    gc_pend = NULL;
    gc_pend_len = 0;
    gc_pend_cap = 0;
    // 分配器缓存也要还掉。字符串池和列表 freelist 是**纯缓存**：
    // 回收对象时不立刻 free，而是挂进池里等复用。进程退出时这些块
    // 还挂在池里，既不在 GC 堆链上、也没有所有者 ——
    // ASan 的 LeakSanitizer 会把它们报成「Direct leak」（实测每个用例
    // 120-464 字节，来自 sys.argv 等全局字符串）。
    //
    // 这不影响正确性（进程都要退出了），但会让 ASan 的泄漏报告淹没有
    // 价值的信号。顺手还掉，也顺便验证 shutdown 路径是完整的。
    for (int i = 0; i < STR_POOL_CLASSES; ++i) {
        while (str_pool[i]) {
            PyAdamasRc* h = str_pool[i];
            str_pool[i] = h->next;
            free(h);
        }
        str_pool_count[i] = 0;
    }
    str_slab_shutdown();
    pa_text_shutdown();
    str_sso_budget = STR_POOL_MAX_SMALL;
    pa_gen_release_report();
    while (list_pool) {
        PyAdamasRc* h = list_pool;
        list_pool = h->next;
        free(h);
    }
    list_pool_count = 0;
    while (pa_list_inline_pool) {
        PyAdamasRc* h = pa_list_inline_pool;
        pa_list_inline_pool = h->next;
        free(h);
    }
    pa_list_inline_pool_count = 0;
    while (pa_list_inline4_pool) {
        PyAdamasRc* h = pa_list_inline4_pool;
        pa_list_inline4_pool = h->next;
        free(h);
    }
    pa_list_inline4_pool_count = 0;
    // 内联整型元组专用池（同 list_inline_pool：纯缓存，退出时还掉）。
    while (pa_tuple_itup_pool) {
        PyAdamasRc* h = pa_tuple_itup_pool;
        pa_tuple_itup_pool = h->next;
        free(h);
    }
    pa_tuple_itup_pool_count = 0;
    // float 盒 freelist：缓存引用已在入口归还，清扫过程也可能把盒挂进来。
    while (float_box_pool) {
        PyAdamasRc* h = float_box_pool;
        float_box_pool = h->next;
        free(h);
    }
    float_box_pool_count = 0;
    // 0.888：per-M 模式下清理所有 M 的索引页表与共享表（atexit 只清当前 M）。
    if (pa_heap_per_m_fast) {
        int64_t saved = pa_cur_m;
        for (int m = 0; m < 16; ++m) {
            pa_cur_m = m;
            leaf_index_shutdown();
            rc_page_shutdown();
        }
        int csaved = idx_ctx_shared;
        idx_ctx_shared = 1;
        leaf_index_shutdown();
        rc_page_shutdown();
        idx_ctx_shared = csaved;
        pa_cur_m = saved;
    }
    // dict 池也要清空（头块和寄存的缓冲都是裸 malloc，必须 free）。
    for (int i = 0; i < dict_pool_count; ++i) {
        free(dict_pool[i].entries);
        free(dict_pool[i].order);
        free(dict_pool[i].index);
        free(dict_pool[i].h);
    }
    dict_pool_count = 0;
    pa_list_buf_pool_shutdown();
    // 本线程的深链析构回灌栈（只在触发过深度闸时才会分配；正常退出
    // 时它已排空，这里只是还缓存）。
    free(rc_trash);
    rc_trash = NULL;
    rc_trash_len = 0;
    rc_trash_cap = 0;
    // 异常子系统的全局表（handler freelist / 挂起表 / 登记表 / 嵌套节点）。
    // 见 pa_exc_shutdown 的说明：都是缓存，但不清会让 LeakSanitizer 报一堆
    // 没有信息量的 Direct leak。
    pa_exc_shutdown();
}

/* 分模块编译：init 是模块顶层生成的 void(void)，ready 是模块 .bss 里的
   一次性标志。标志在调用前设置，初始化失败不会重试（与 Python 移除
   失败模块的行为不同，但至少不会死循环）。 */
void pa_import_module(int64_t* ready, void (*init)(void)) {
    if (!ready || !init || *ready) return;
    *ready = 1;
    init();
}

/* 生成代码调用的入口（codegen 直接 emit call pa_rc_inc）。
   运行时内部的其他 .c 用头文件里的 static inline 版本，不经过这里。 */
void pa_rc_inc(void* p) {
    if (!p) return;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (h->rc == PYADAMAS_RC_IMMORTAL) return;
    if (h->rc <= 0) { pa_rc_inc_slow(p); return; }
    if (pa_rc_stats_on_fast) { pa_rc_inc_slow(p); return; }
    if (__builtin_expect(pa_rc_atomic_enabled, 0)) {
        __atomic_add_fetch(&h->rc, 1, __ATOMIC_SEQ_CST);
        return;
    }
    h->rc++;
}

void pa_rc_dec(void* p) {
    if (!p) return;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (h->rc == PYADAMAS_RC_IMMORTAL) return;
    if (__builtin_expect(pa_rc_atomic_enabled, 0)) {
        pa_rc_dec_slow(p);   /* 原子模式统一走慢路径（CAS 归零/跨 M 路由） */
        return;
    }
    if (pa_rc_stats_on_fast || pa_gc_phase_fast || h->rc <= 1) {
        pa_rc_dec_slow(p);
        return;
    }
    h->rc--;
}

/* 程序退出时释放全局根（lower 的 release_globals 发这个调用；开关
   PYADAMAS_EXIT_DEC_ELIDE，默认开，=0 时 lower 直接发 pa_rc_dec，本函数不发射）。

   动机：类实例一定在 GC 堆链上（pa_obj_new → rc_alloc 的 tracked 分支），而
   pa_gc_shutdown 就在这几条 dec 之后，按「整堆皆垃圾」口径把链上所有对象
   统一 release + free。在没有 __del__ 的类（pa_has_del_classes == 0）时，
   逐个实例做 RC 级联只是把同一批对象先走一遍 dtor/unlink/池回收，再让
   gc_shutdown 走第二遍 —— 纯重复工作（binary_trees 深树实测占 Ir 约 35%）。
   其余值（str/list/dict/…）仍走 pa_rc_dec：untracked 叶子不在链上，必须靠
   RC 归零回池；tracked 容器重复 dec 也无害（gc_shutdown 不依赖 rc）。

   安全性：跳过实例 dec 时，其字段的出边由 gc_shutdown 的 release 阶段交出
   （与 dtor 同一份生成代码，只是不调 __del__），叶子照常在 rc 归零时释放；
   有 __del__ 的类保留原逐对象路径（__del__ 的退出时序不变）。 */
void pa_rc_dec_exit(void* p) {
    if (p != NULL && __builtin_expect(pa_has_del_classes == 0, 1)) {
        PyAdamasRc* h = (PyAdamasRc*)p - 1;
        if (h->kind == PYADAMAS_RC_INSTANCE &&
            !(h->marked & (PYADAMAS_RC_UNTRACKED | PYADAMAS_RC_LEAF)))
            return;   /* 交给 pa_gc_shutdown 整链释放 */
    }
    pa_rc_dec(p);
}

/* ── weakref 最小切片（0.953 第 2 步）：旁表 + 释放钩子 ────────────────
   对象布局：RC 头 + payload{target, next, prev, shared}。target 是目标 payload 指针，
   **不持有引用**（否则目标永不释放）；确认目标死亡时 pa_weak_hook 通知，
   把匹配的 ref->target 置 0。ref 自己的 dtor 从旁表摘链（防 UAF）。
   旁表用双链表：ref 数量通常极少，目标死亡时 O(n) 清扫足够；等 Python API
   稳定后再按施工图换哈希。 */
typedef struct PaWeakRefObj {
    int64_t target;              /* 目标 payload；0 = 已失效 */
    struct PaWeakRefObj* next;
    struct PaWeakRefObj* prev;
    int shared;                  /* 无回调的普通 ref 共享节点，容器条目独占 */
} PaWeakRefObj;

static PaWeakRefObj* pa_weakref_head;

/* 深链释放闸可能暂存已归零、尚未执行摘链 dtor 的节点。 */
static int pa_weakref_matches(PaWeakRefObj* w, int64_t payload) {
    return w->target == payload && ((PyAdamasRc*)w - 1)->rc > 0;
}

static void pa_weakref_dtor(void* p) {
    PaWeakRefObj* w = (PaWeakRefObj*)p;
    if (w->prev) w->prev->next = w->next;
    else pa_weakref_head = w->next;
    if (w->next) w->next->prev = w->prev;
}

static void pa_weakref_target_dying(void* payload) {
    const int64_t pv = (int64_t)(uintptr_t)payload;
    /* 分片清扫会在实际摘链前恢复用户代码；已判死的节点不可再被复用。 */
    for (PaWeakRefObj* w = pa_weakref_head; w; w = w->next)
        if (w->target == pv || w == payload) w->target = 0;
}

void pa_weakref_enable(void) {
    if (!pa_weak_hook) pa_weak_hook = pa_weakref_target_dying;
}

int64_t pa_weakref_new(int64_t payload, int64_t shared) {
    pa_weakref_enable();
    if (shared && payload) {
        for (PaWeakRefObj* w = pa_weakref_head; w; w = w->next) {
            if (w->shared && pa_weakref_matches(w, payload)) {
                pa_rc_inc(w);
                gc_write_barrier((int64_t)(uintptr_t)w);
                return (int64_t)(uintptr_t)w;
            }
        }
    }
    PaWeakRefObj* w = (PaWeakRefObj*)rc_alloc((int64_t)sizeof(PaWeakRefObj),
                                              pa_weakref_dtor, NULL,
                                              PYADAMAS_RC_WEAKREF);
    w->target = payload;
    w->shared = shared != 0;
    w->prev = NULL;
    w->next = pa_weakref_head;
    if (pa_weakref_head) pa_weakref_head->prev = w;
    pa_weakref_head = w;
    return (int64_t)(uintptr_t)w;
}

int64_t pa_weakref_get(int64_t refobj) {
    if (!refobj) return 0;
    int64_t target = ((PaWeakRefObj*)(uintptr_t)refobj)->target;
    /* 弱边不参与扫描，但通过它取得的目标可能成为新的强根。 */
    gc_write_barrier(target);
    return target;
}

int64_t pa_weakref_count(int64_t payload) {
    if (!payload) return 0;  /* 已失效的节点以 0 为哨兵 */
    int64_t count = 0;
    for (PaWeakRefObj* w = pa_weakref_head; w; w = w->next)
        if (pa_weakref_matches(w, payload)) ++count;
    return count;
}

/* 自检（PYADAMAS_WEAKREF_SELFTEST=1）：目标释放后 ref 自动失效。 */
void pa_weakref_selftest(void);
void pa_weakref_selftest(void) {
    PyAdamasStr* t = str_alloc_raw(3);  /* 选一个普通 RC 叶子当目标 */
    int64_t ref = pa_weakref_new((int64_t)(uintptr_t)t, 1);
    if (pa_weakref_get(ref) == 0) {
        fprintf(stderr, "[weakref-selftest] FAIL: 目标存活时 ref 为空\n");
        return;
    }
    int64_t ref2 = pa_weakref_new((int64_t)(uintptr_t)t, 0);
    pa_rc_dec(t);  /* 最后一个引用 → 触发 hook */
    if (pa_weakref_get(ref) != 0 || pa_weakref_get(ref2) != 0) {
        fprintf(stderr, "[weakref-selftest] FAIL: 目标已释放但 ref 仍非空\n");
        return;
    }
    pa_rc_dec((void*)(uintptr_t)ref);
    pa_rc_dec((void*)(uintptr_t)ref2);
    if (pa_weakref_head != NULL) {
        fprintf(stderr, "[weakref-selftest] FAIL: ref 释放后旁表未清空\n");
        return;
    }
    fprintf(stderr, "[weakref-selftest] PASS\n");
}
static void pa_weakref_dtor_forward(void* p) { pa_weakref_dtor(p); }
