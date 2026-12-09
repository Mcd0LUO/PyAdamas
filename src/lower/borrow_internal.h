// lower/borrow_internal.h —— borrow 遍的运行时分类/根分类工具（0.745）
//
// 从 borrow.cpp 拆出（文件规模预算）：这些函数是纯分析工具，不碰
// Lowerer/Ctx 状态，单独成 TU 后 borrow.cpp 只留 BorrowPass 主体。
#pragma once

#include <vector>

#include "lower/impl.h"

namespace pyadamas {

// 运行时调用分类：recv 出参 = 接收者实参下标（0 表示 args[0]）。
//
// Sync：只做同步/输出屏障、**不接收任何对象实参**的 RtFn（print 语句的
// 锁/解锁与 stdout flush）。按语义属性归类而不是按名字：这类入口不可能
// 捕获借用值（没有实参可存）、不分配堆对象（不是分配触发的 GC 点）、不跑
// 用户代码（不能改/释放根容器），所以对借用分析等价于 Pure —— 可以出现在
// 借用窗口内，既不清空借用集，也不该把整个函数判成 Bad。
// 0.899 新增 pa_print_lock/pa_print_unlock 后它们落 default→Bad，导致含
// print 的 __pa_main 整函数被跳过（obj_dispatch 的借用收益归零）。
enum class RtClass { Pure, Sync, Dispatch, ListMut, Susp, Bad };
RtClass classify_rt(RtFn f, int& recv);

bool is_fresh_alloc(const Inst* in);
bool is_container_ty(const TypePtr& t);
bool contains_class(const TypePtr& t);

// 借用根（判定见 borrow.cpp 顶部注释）。
struct Root {
    enum Kind { Bad, Param, Global, FreshLocal, PrivateGlobal } kind = Bad;
    int idx = -1;
    const Inst* alloc = nullptr;  // FreshLocal/PrivateGlobal：新分配定义指令
};

// 入口模块私有全局：除 __pa_main 外没有任何函数 Load/StoreGlobal，且全模块
// 没有 GlobalAddr。与 opt/global_promote.cpp 的 entry_private_globals 同口径。
std::vector<char> entry_private_globals_of(const IRModule& m);

}  // namespace pyadamas
