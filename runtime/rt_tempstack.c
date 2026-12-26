#include "rt_internal.h"
#include "rt_tempstack_internal.h"

/* 表达式临时值栈：每个新堆值在产生时带着 rc=1 入栈，语句/循环/函数
   边界按 mark 统一释放。这样不需要做活跃性分析，也不会漏掉某条路径。
   入栈不增加计数——栈接管的是「产生者」本来就持有的那一个引用。 */
/* 0.852（P2）：temp 栈是「执行中 vthread」的状态；P1 由全局串行语义保证同一时刻只有一个 M 跑用户代码，
   做成 __thread 后每 M 各一份，切换 vthread 时仍由 vt_save_globals/vt_load_globals 搬进搬出。
    M=1 语义不变。 */
PA_MT_TLS void** temp_stack;
PA_MT_TLS int64_t temp_len;
PA_MT_TLS int64_t temp_cap;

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
