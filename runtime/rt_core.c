// rt_core.c —— 引用计数、临时值栈、闭包、字符串分配、循环收集器
#define PA_RC_NO_INLINE   /* 本文件提供 pa_rc_inc/dec 的外部符号 */
#include "rt_internal.h"
#include "rt_rc_internal.h"
#include "rt_gc_internal.h"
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
void pa_weakref_dtor_forward(void* p);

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

void pa_dbg_free(PyAdamasRc* h) {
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
int mstat_on = -1;
int64_t mstat_alloc_n[16], mstat_free_n[16], mstat_cross_n[16];
int mstat_slot(void) {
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

PaHeap g_heaps[16];

/* 0.884：per-M 模式缓存（跨 M 路由只在该模式下启用；默认单堆 = 永远同 M）。 */
int pa_heap_per_m_fast;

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
int pa_rc_owner_m(const PyAdamasRc* h) {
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
PaPendingBatch* pending_head(PaHeap* hp) {
    return __atomic_load_n(&hp->pend_head, __ATOMIC_ACQUIRE);
}

void pending_lock(PaHeap* hp) {
#if !defined(_WIN32)
    pthread_mutex_lock(&hp->pend_lock);
#else
    while (__atomic_exchange_n(&hp->pend_lock, 1, __ATOMIC_ACQUIRE) != 0) {
        __builtin_ia32_pause();
    }
#endif
}

void pending_unlock(PaHeap* hp) {
#if !defined(_WIN32)
    pthread_mutex_unlock(&hp->pend_lock);
#else
    __atomic_store_n(&hp->pend_lock, 0, __ATOMIC_RELEASE);
#endif
}

void pa_heap_route_free(PyAdamasRc* h) {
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
PA_MT_TLS int idx_ctx_shared;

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
int gc_incr_mark_on;
int pa_gc_incr_mark_fast;
/* 只累计各次实际推进的耗时，不把两次分配点之间的程序时间算入 GC。 */
PA_MT_TLS double gc_incr_ms, gc_major_ms;
PA_MT_TLS size_t gc_major_size;
PA_MT_TLS int64_t gc_major_freed;
PA_MT_TLS int64_t gc_incr_calls, gc_incr_objs;
double gc_now_ms(void);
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

void gc_defer_flush(void) {
    for (size_t i = 0; i < gc_defer_len; ++i) free(gc_defer_buf[i]);
    gc_defer_len = 0;
}

void gc_incr_step(void);
void gc_free_body(PyAdamasRc* h);
void gc_alloc_black(PyAdamasRc* h);
static void rc_leaf_free(PyAdamasRc* h, void* p);

void gc_collect(int major);
void gc_pend_add(int64_t v);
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
void str_pool_put(PyAdamasRc* h);

void gc_phase_dec(PyAdamasRc* h, void* p) {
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
int rc_index_readonly;

/* exact-RC 模式（= 索引关闭）下，字符串这类叶子对象不进 GC 堆链：
   RC 是精确的，不可达字符串在 rc 归零时就释放了，GC 永远不需要看到
   它们；而它们又不可能成环。标记没进链的对象用 marked=2 区分，
   清扫垃圾容器时对这类子对象直接走正常 RC 释放。 */
int gc_untracked_leaves;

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
int gc_untracked_seen;

/*（bt2）：本轮三项运行期快路径的总开关（PYADAMAS_RC_FASTPATH，默认开）。
 * =0 时三项全部退回改动前行为（逐条同语义，只为回退/排障）：
 *   1. rc_index_put_hot 的同页 put 缓存（回落通用 rc_index_put）；
 *   2. rc_link/rc_unlink 的单线程 GC 记账计数器普通读写（回落原子）；
 *   3. pa_gc_shutdown 在「从未出现非永生叶子」时跳过 release 段。
 * 由 pa_rc_stats_init 解析一次；产物不变（运行期环境变量，n-a 缓存键）。 */
int rc_fastpath_on = 1;

/* **索引叶子模式**（PYADAMAS_RC_LEAF，0.321）：索引维护开启时（非
   exact-RC），str/bytes 也不进 GC 记账，只在索引里留成员资格。
   PYADAMAS_GC_CONSERVATIVE=1 时关掉，回到旧的「字符串全跟踪」口径，
   作为行为对照 / 排障回退。入口 pa_gc_init 里一次性设定。 */
int gc_leaf_mode;

/* RC/GC 统计：PYADAMAS_RC_STATS=1 时在退出时打印。
   统计本身只是一个可预测的全局分支，不改变所有权语义。 */
int pa_rc_stats_on_fast;   /* rc_stats_on 的公开别名（内联快路径要读） */
#define rc_stats_on pa_rc_stats_on_fast
PA_MT_TLS int64_t stat_rc_inc;
PA_MT_TLS int64_t stat_rc_inc_unknown;
PA_MT_TLS int64_t stat_rc_dec;
PA_MT_TLS int64_t stat_rc_dec_unknown;
PA_MT_TLS int64_t stat_rc_temp;
PA_MT_TLS int64_t stat_rc_cleanup;
PA_MT_TLS int64_t stat_rc_free;
PA_MT_TLS int64_t stat_gc_runs;
PA_MT_TLS int64_t stat_gc_minor;
PA_MT_TLS int64_t stat_gc_major;
PA_MT_TLS int64_t stat_gc_freed;
PA_MT_TLS int64_t stat_gc_live;
PA_MT_TLS int64_t stat_take_calls;
PA_MT_TLS int64_t stat_take_steps;

/* ── GC 诊断（PYADAMAS_GC_STATS=1）与收窄回退（PYADAMAS_GC_CONSERVATIVE=1）
   ─────────────────────────────────────────────────────────────────
   两个开关都只在入口 pa_gc_init 里各读一次环境变量、缓存成全局 int；
   之后只在 GC 路径上判断，分配 / RC 热路径一个字节都不多读。
   诊断统计关闭时 GC 走原来的单遍扫描路径，行为与加统计前完全一致。 */
int gc_stats_on;
int gc_conservative;
/* 0.876：统一 GC 策略（RC+分代+增量 的可组合开关）。默认 rc+gen。
   PYADAMAS_GC_STRATEGY=rc|rc+gen|rc+gen+incr|rc+gen+incr+thread|off；
   单个旧开关（GC_INCR_MARK/GC_THREAD/GC_DISABLE）仍然优先。 */
const char* gc_strategy_name = "rc+gen";
int gc_off_req;
int gc_thread_req;
/* 统计模式的保守根阶段：非 0 时 gc_mark/gc_mark_direct 会给「首次由
   保守根发现」的对象打上 PYADAMAS_RC_CONS 并计入本轮保留量。 */
PA_MT_TLS int gc_cons_phase;
PA_MT_TLS int gc_cons_src;  /* 0 = 临时区 / 1 = unknown 槽 / 2 = 寄存器 */
PA_MT_TLS int64_t gc_cons_objs[3];
PA_MT_TLS int64_t gc_cons_bytes[3];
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
void gc_cons_note(PyAdamasRc* h) {
    if (h->marked & PYADAMAS_RC_CONS) return;
    h->marked |= PYADAMAS_RC_CONS;
    gc_cons_objs[gc_cons_src] += 1;
    gc_cons_bytes[gc_cons_src] += h->size + PYADAMAS_RC_HDR;
}

/* 本轮根扫描分解 + 位图收窄量。只在统计模式调用：O(帧数 + 位图字数)。 */
void gc_stats_roots(int with_regs) {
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
void gc_stats_report(int major, size_t n_set, int64_t freed, double ms) {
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
void gc_stats_dump(void) {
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

void rc_stats_dump(void) {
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
PA_MT_TLS PyAdamasRc* str_pool[STR_POOL_CLASSES];
PA_MT_TLS int str_pool_count[STR_POOL_CLASSES];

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

void str_return_slot(PyAdamasRc* h) {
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

void str_slab_shutdown(void) {
    for (unsigned i=0; i<STR_SLAB_CLASSES; ++i) {
        StrSlab* page = str_partial[i];
        if (page && !page->live) {
            str_unlist(&str_partial[i], page);
            str_discard_page(page);
        }
    }
}

/* Only the storage selected at construction owns an optional index. */
void str_cp_index_free(PyAdamasStr* s) {
    void** slot = pa_str_index_slot(s, 0);
    if (slot && *slot) {
        free(*slot);
        *slot = NULL;
    }
}

void str_pool_put(PyAdamasRc* h) {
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
PA_MT_TLS unsigned str_sso_budget = STR_POOL_MAX_SMALL;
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
void str_sso_free_fast(PyAdamasRc* h) {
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
PA_MT_TLS PyAdamasRc* list_pool;
PA_MT_TLS int list_pool_count;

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
PA_MT_TLS DictPoolNode dict_pool[DICT_POOL_MAX];
PA_MT_TLS int dict_pool_count;
static __thread DictPoolNode dict_last_got;

static PA_DBG_UNUSED PyAdamasRc* dict_pool_get(void) {
    if (!dict_pool_count) return NULL;
    DictPoolNode n = dict_pool[--dict_pool_count];
    dict_last_got = n;
    return n.h;
}

void dict_pool_put(PyAdamasRc* h) {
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
PA_MT_TLS PyAdamasRc* float_box_pool;
PA_MT_TLS int float_box_pool_count;

static PA_DBG_UNUSED PyAdamasRc* float_box_pool_get(void) {
    PyAdamasRc* h = float_box_pool;
    if (h) {
        float_box_pool = h->next;
        float_box_pool_count--;
    }
    return h;
}

void float_box_pool_put(PyAdamasRc* h) {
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

void list_pool_put(PyAdamasRc* h) {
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
void list_inline_pool_put(PyAdamasRc* h) {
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

void tuple_itup_pool_put(PyAdamasRc* h) {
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
PA_MT_TLS PyAdamasRc* pa_list_inline4_pool;
PA_MT_TLS int pa_list_inline4_pool_count;

static PA_DBG_UNUSED PyAdamasRc* list_inline4_pool_get(void) {
    PyAdamasRc* h = pa_list_inline4_pool;
    if (h) {
        pa_list_inline4_pool = h->next;
        pa_list_inline4_pool_count--;
    }
    return h;
}

void list_inline4_pool_put(PyAdamasRc* h) {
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
int inst_pool_put(PyAdamasRc* h) {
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
void leaf_index_shutdown(void) {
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
void untracked_index_del(PyAdamasRc* h) {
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
void rc_page_shutdown(void) {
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
void rc_index_selftest(int verbose) {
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



PA_MT_TLS int64_t pa_dyn_boxret;  /* 0.864：间接调用收 unknown 结果时装箱 float 返回值 */


PA_MT_TLS int64_t pa_dyn_argbox;  /* 0.864：本次间接调用的 float 实参已装箱 */
PA_MT_TLS int64_t pa_dyn_ret_f64;  /* 0.908（C1）：调用点要求把返回值直接给成 double 位模式 */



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

/* 分模块编译：init 是模块顶层生成的 void(void)，ready 是模块 .bss 里的
   一次性标志。标志在调用前设置，初始化失败不会重试（与 Python 移除
   失败模块的行为不同，但至少不会死循环）。 */
void pa_import_module(int64_t* ready, void (*init)(void)) {
    if (!ready || !init || *ready) return;
    *ready = 1;
    init();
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
void pa_weakref_dtor_forward(void* p) { pa_weakref_dtor(p); }
