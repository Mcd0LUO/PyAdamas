// rt_del.c —— 用户类 __del__（0.539）
//
// RC 归零释放实例时、调 dtor 之前，经元数据 dunder 表第 4 项（下标 3）取 __del__
// 并调用一次。
//
// **0.951 语义变更：__del__ 里抛异常 = 立刻 abort**（对齐 C++ 的 std::terminate）。
//
// 原实现用 pa_handler_push + setjmp 把异常兜住、打一行继续。两个问题：
//   (a) UAF —— 析构可能在异常展开途中触发，兜底路径会去动**正在 _Unwind 的那个
//       异常对象**（实测 -O0/-O1 SIGSEGV、ASan 报 heap-use-after-free in
//       pa_exc_matches）；
//   (b) 「吞掉」让析构失败被静默掩盖。
//
// 现在：置 pa_in_user_del、直接调用；抛出时 exc_longjmp 在**展开之前**看到标志
// 就 abort。诊断文案在 exc_longjmp 里统一打，这里不碰异常机制。
//
// 不保证：GC 环回收（gc_free_body）**不调用** __del__（与 CPython 的差异，文档写明）。
// 防重入：`__del__` 里触发另一个对象的析构时，那一次的 __del__ 被跳过（文档写明）。
#include "rt_internal.h"

#include <stdio.h>

/* 0.951（方案 C，对齐 C++ 的 terminate 语义）：**正在执行用户 __del__**。

   它有两个作用，第二个是新增的：
   1. 防重入：__del__ 里触发另一个对象的析构时，那一次的 __del__ 跳过；
   2. **析构期间抛出 = 立刻 abort**（C++ 的 std::terminate 语义）。

   为什么是 abort 而不是吞掉：析构发生的时机用户控制不了（可能是任何一次
   RC 归零、可能在异常展开途中），状态已经不可信；吞掉会把不一致静默带进
   后续逻辑，传播则会在不可预期的位置炸（实测 -O0/-O1 段错误，ASan 报
   heap-use-after-free in pa_exc_matches）。C++ 的选择就是 terminate。

   exc_longjmp 在**展开之前**检查这个标志并 abort —— 一旦开始 _Unwind/longjmp，
   析构已经把帧/异常对象的状态改坏了，再想干净退出就来不及了。 */
int pa_in_user_del = 0;

/* 程序里有没有带 __del__ 的类：codegen 在「有」时发射强符号 1 覆盖这个弱定义。
   绝大多数程序没有 __del__，释放路径因此只多一次全局读（实测 binary_trees
   不加这条会 +8.3%，因为每个实例释放都要做一次 rc_index_has 查表）。 */
#if defined(_WIN32)
/* COFF/PE 链接器不解析 GNU 风格的 COFF weak 定义（weak 符号在 PE 里是
   另一套导出机制），Win64 用普通符号；带 __del__ 的类由 codegen 发射强
   定义时会重复符号 —— 目前 Win64 不做该优化，保持 0 即可。 */
int64_t pa_has_del_classes = 0;
#else
__attribute__((weak)) int64_t pa_has_del_classes = 0;
#endif

void pa_instance_call_del(void* p) {
    if (!p || pa_in_user_del) return;
    void (*fn)(void*) = (void (*)(void*))pa_instance_dunder_fn(p, 3);
    if (!fn) return;
    /* 0.951（方案 C）：这里**不再 setjmp 兜底、不再吞异常**。

       旧实现用 pa_handler_push + setjmp 把 __del__ 的异常兜住，打一行继续。
       两个问题：
       (a) 它把用户异常塞回 pending_exc 之外的另一条路，而展开期间调用
           pa_exc_clear() 会把**正在 _Unwind 的异常对象**释放掉（UAF 根因）；
       (b) 「吞掉」让析构失败被静默掩盖 —— 编译型语言的析构是三不管地带，
           C++ 用 noexcept + terminate，Rust 在展开期 panic 直接 abort。

       现在：置标志、直接调用。若 __del__ 里抛异常，exc_longjmp 在**展开之前**
       看到 pa_in_user_del 就 abort —— 与 C++ 的 std::terminate 同语义。
       析构函数正常返回时清标志，重入保护照旧（析构里的析构跳过）。 */
    pa_in_user_del = 1;
    fn(p);
    pa_in_user_del = 0;
}
