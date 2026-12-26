#include "rt_internal.h"
#include "rt_rc_internal.h"
#include "rt_gc_internal.h"
#include <stdatomic.h>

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

void gc_pend_add(int64_t v) {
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
void gc_alloc_black(PyAdamasRc* h) {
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

void gc_write_barrier(int64_t v) {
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
void gc_incr_step(void) {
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

double gc_now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1e3 + (double)ts.tv_nsec / 1e6;
}

void gc_free_body(PyAdamasRc* h) {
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
void gc_collect(int major) {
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
