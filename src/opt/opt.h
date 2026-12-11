// opt/opt.h —— IR 优化遍入口
#pragma once

#include "ir/ir.h"

namespace pyadamas {

// opt_level >= 2 时运行常量折叠/分支化简/DCE。
// loop_opt：整数循环优化位掩码（PYADAMAS_LOOP_OPT，默认 0 全关）。
// bit0=跳转线程化 bit1=仿射IV边界检查消除 bit2=同块load去重。
// inline_opt：内联/devirt 深化（PYADAMAS_INLINE_OPT，R52 起 -O2 默认 true，显式 =0 可关）。
void optimize_ir(IRModule& m, int opt_level, int loop_opt = 0, bool inline_opt = false);

// R26（opt/loop.cpp）：热循环里同一 list 的 data 指针（对象 +16）提升进
// callee-saved 缓存槽。门控 PYADAMAS_LIST_PTR（默认开，=0 逐字节回退）。
// 判据/变换见 loop.cpp 顶部注释；只在 optimize_ir 的最后一步（所有 CFG/
// 类型变换之后）调用，因此后端之外没有别的遍看见 Inst::raw_data_base。
bool list_data_ptr_on();
bool list_data_ptr_function(IRFunction& fn, const std::vector<char>& shape_inert);

// R39 E2（opt/itup_load.cpp）：内联元组元素定偏移读。证明元组值来自本函数内
// 构造（tuple.new <=8 元素 / 本地「只 append 内联元组」的 list）时，把
// IndexLoadUnchecked 标成 Inst::inline_tuple_base，后端按 base+48+8*idx 直接
// 寻址、省掉 data 指针装载。门控 PYADAMAS_ITUP_LOAD（opt-in，默认关；=1 开）。
bool itup_load_on();
bool inline_tuple_load_function(IRFunction& fn);

// 方案 A 第二步（opt/exc_direct.cpp）：同一帧零开销 try 里的 raise 直接跳
// land_direct，绕开 _Unwind。门控 PYADAMAS_EXC_DIRECT（默认关）。
bool exc_direct_function(IRFunction& fn);

// 间接调用去虚拟化（opt/devirt.cpp）：把「经全局/槽函数变量调用、且能证明
// 目标唯一」的 call 改写成 call.direct。判据只看 IR 结构（全局/槽只写一次 +
// 值是已知函数的 func.addr + 实参/返回类型与被调逐项一致），与优化等级无关，
// lower_module 在每个 -O 等级都调用它（-O0/-O1 没有别的优化遍）。
bool devirt_module(IRModule& m);

// 虚调用去虚拟化（opt/devirt.cpp 的 devirt_vcall_module）：入口模块且无 import
// 时，VCall 改 CallDirect（省两次查表 + 间接跳转，让内联看见已知 callee）。
// 两条规则取并集：A 槽的全部非空实现指向同一函数（P5）；B 接收者静态类的
// 子类闭包内槽实现唯一（P7，按 fn.vreg_ty 特化）。只改 op/idx/args，不动 CFG/槽表。
// 门控 PYADAMAS_DEVIRT_VCALL（默认关）；由 optimize_ir 在最前面（内联之前）调用，
// 因此只在 -O2/-O3 生效。
bool devirt_vcall_on();
bool devirt_vcall_module(IRModule& m);

// 多实现 VCall 的 2 路守卫直调（opt/devirt.cpp 的 devirt_guard_module）：
// 接收者静态类的子类闭包内该槽恰好两种实现（闭包/槽表静态可枚举）时，把两个
// 候选记到 Inst::guard_fn*（A/B 规则先行，单实现仍直调）；后端发射
// 「比较实现指针 → 命中直调 / 未命中回退原 vcall」。门控 PYADAMAS_DEVIRT_GUARD
// （默认关）；开启时 A/B 规则一并生效，由 optimize_ir 在最前面（内联之前）调用。
bool devirt_guard_on();
bool devirt_guard_module(IRModule& m);

}  // namespace pyadamas
