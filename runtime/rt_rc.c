#define PA_RC_NO_INLINE
#include "rt_internal.h"
#include "rt_rc_internal.h"
#include <stdatomic.h>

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

PA_MT_TLS int rc_destroy_depth;   /* 当前 C 栈上未完成的 dtor 层数 */
static PA_MT_TLS int rc_drain_active;    /* 正在排空 trash（防重入 drain） */
PA_MT_TLS PyAdamasRc** rc_trash;  /* 深度闸前压下的待释放对象（LIFO） */
PA_MT_TLS int64_t rc_trash_len;
PA_MT_TLS int64_t rc_trash_cap;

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
