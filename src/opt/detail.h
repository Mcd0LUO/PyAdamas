// opt/detail.h —— O2 优化遍之间共享的内部声明
#pragma once

#include "opt/opt.h"

#include <cstdint>
#include <memory>
#include <unordered_map>
#include <utility>
#include <vector>
#include <climits>

namespace pyadamas {
namespace optdetail {

struct CVal {
    bool is_float = false;
    int64_t i = 0;
    double f = 0.0;
};

bool bin_is_safe_int(BinKind b);
bool bin_is_safe_float(BinKind b);
void set_const_int(Inst& in, int64_t v);
void set_const_float(Inst& in, double f);
bool inst_is_pure(const Inst& in);
void dce_function(IRFunction& fn);

/* 「这条指令执行时可能在运行期抛异常吗？」——**唯一事实来源**。
 *
 * 四处共用：fold（DCE / 删死值：删掉会静默吞异常）、loop（LICM 外提：
 * 外提会让异常提前/让零次循环也抛）、global_promote（循环出口延迟写回：
 * 异常展开跳过写回 → 被 catch 后读到陈旧全局）、ifconv（then 块被改成
 * 无条件执行：可能多抛）。0.676 前 loop 与 global_promote 各自维护一份，
 * 两处都漏了 float→int Convert，-O2 实测错值；此后只准走这一个入口。
 *
 * fn 用来取操作数静态类型。**fn == nullptr 表示拿不到类型上下文，按保守
 * 口径**（Convert 目标为任何整数种类都算可能抛；多拒绝几个 int→int 转换
 * 只是少一档优化）。有 fn 时精确到 codegen 的真实行为（backend/ops.cpp
 * 的 gen_convert / 除法路径）：
 *   - Convert 目标 Int：源 float / unknown / 取不到类型 → 可能抛
 *     （cvttsd2si 的 INT64_MIN 哨兵检查抛 ValueError / OverflowError）；
 *   - Convert 目标定宽整数（I8..U64）：裸 cvttsd2si + 截断，不抛；
 *   - Convert 目标 Bool / Float / 其它：不抛；
 *   - 调用族、IndexLoad / IndexStore、Setjmp、Div / Mod / FloorDiv → 可能抛。 */
bool opt_may_raise(const Inst& in, const IRFunction* fn);

std::unordered_map<int, int> collect_static_func_globals(const IRModule& m);
std::vector<char> recursive_functions(const IRModule& m,
                                      const std::unordered_map<int, int>& gfunc);
bool inline_calls_in_function(IRModule& m, IRFunction& fn, int fi,
                              const std::unordered_map<int, int>& gfunc,
                              const std::vector<char>& recursive,
                              bool inline_opt = false);
bool rewrite_direct_calls(IRModule& m, IRFunction& fn,
                          const std::unordered_map<int, int>& gfunc);
// inline.cpp 的通用内联工具（R54 起被 opt/tailr1.cpp 复用）：analyze_callee
// 从 callee 快照算一次调用点事实，inline_at 把 callee 克隆进 fn 的 (bi, ii)。
// 调用方负责先用快照与站点解耦（inline_at 读 callee 的同时在改 fn）。
struct InlineFacts {
    // 槽 → 只读形参下标；-1 表示这个槽要在调用点复制一份。
    std::vector<int> subst;
    // 可能读到未赋值值的槽：内联入口要补一次清零。
    std::vector<bool> need_zero;
    // callee vreg 在 callee 内的使用次数，用于单返回直写的融合判断。
    std::vector<int> uses;
    int n_returns = 0;
};
InlineFacts analyze_callee(const IRFunction& callee);
void inline_at(IRFunction& fn, size_t bi, size_t ii, const IRFunction& callee,
               const Inst& call, const InlineFacts& facts, int debug_origin = -1);
// INLINE_OPT P3：纯标量自递归单层展开（严格界）。见 opt/inline.cpp。
// layer=1 为原单层展开；layer=2 是 R52 实验的「再展开一层」（界放宽，只命中
// 已单层展开过的 fib 形状；默认层数 1 时行为/产物与改动前逐字节相同）。
bool self_unroll_function(IRModule& m, IRFunction& fn, int fi, int layer = 1);

bool licm_function(IRFunction& fn, size_t n_globals);
// RC 冗余消除：删掉互相抵消的 temp/temp_take 对。
bool rc_redundant_pairs(IRFunction& fn);
bool rc_unknown_specialize(IRFunction& fn);
// RC 惰性值消除（R24，PYADAMAS_RC_IMMORTAL 默认开；=0 回退）：数据流证明
// vreg / 槽的值恒为 immortal 对象或 NULL（str 下标单码点结果、单字节 ASCII
// str 字面量、0 常量、堆槽入口 0 + StoreSlot 传播）→ 删掉其 inc/dec/temp。
// 见 opt/rc.cpp。
bool rc_immortal_elide(IRFunction& fn, const IRModule& m);
// R32（PYADAMAS_AND_FUSE 默认开，=0 回退）：短路 and 链急切求值融合 ——
// 把 cmp.eq(x_i,0) 的链式分支合并成「OR 三个值 + 单分支」。见 opt/and_chain.cpp。
bool and_chain_function(IRFunction& fn);
// R36（PYADAMAS_ARG_HOIST 默认开，=0 回退）：调用实参的纯计算链上提到块内
// 第一个调用之前，让只读形参的全部读取落在「任何破坏实参寄存器之前」，
// 后端据此把形参全程留在入口 ABI 实参寄存器里。见 opt/arg_hoist.cpp。
bool arg_hoist_function(IRFunction& fn);
// R33（PYADAMAS_AFFINE_PTR 默认开，=0 回退）：list data 缓存槽的仿射下标强度
// 削减 —— 循环内 `data[iv ± C]` 的缓存槽改存派生指针，访问降成「指针 + iv」
// 或「指针[0]」。与 list_data_ptr 同一 opt_stats 注册点内调用。见 affine_ptr.cpp。
bool affine_ptr_function(IRFunction& fn);
// 槽位转发与分支线程化：短路布尔值不再经临时槽往返，直接按比较结果分支。
void forward_slot_loads(IRFunction& fn);
// 常量 trip count 循环全展开（R18，PYADAMAS_UNROLL_CONST 默认开）：范围
// LO/HI/STEP 全为编译期常量、trip 小（≤8）的计数循环展开成直线代码，每轮
// 归纳变量以常量代入，循环体里由它派生的下标/边界运算随后续 fold 折掉。
// 放在 forward_slot_loads#1 之后：循环变量读已归一到私有计数器槽，起始常量
// 才可证；放在内层循环优化之前，展开出来的内层循环还能吃 BCE/旋转/向量化。
bool unroll_const_loops(IRFunction& fn);
// `d[k] = d.get(k, def) + delta` 融合成一次 pa_dict_bump（省一次哈希+探测）。
bool fuse_dict_bump(IRFunction& fn);
// 简单菱形 if-conversion：`if cond: acc ±= 1`（then 块只有累加、else 空）压成单块，
// 让循环体满足向量化器的「单块直线」要求。见 opt/ifconv.cpp。
bool if_convert_accumulators(IRFunction& fn);
// R55（PYADAMAS_PARITY_FUSE 默认开，=0 逐字节回退）：奇偶分派循环的
// 「奇数臂 + 后续偶数步」融合 —— 奇数臂算出的值奇偶性可证为偶时，把
// 偶数臂的除法与计数 +1 直接融进奇数臂（等价于 g++ 对 Collatz 的算法级
// 融合，判据是纯 IR 结构 + 局部奇偶格）。见 opt/parity_fuse.cpp。
bool parity_fuse_function(IRFunction& fn);
bool fuse_dict_tryget(IRFunction& fn);
void forward_global_loads(IRFunction& fn);
// 循环内全局变量寄存器化：把全局缓存到局部槽、出口写回。入口模块里
// 模块私有的标量全局允许循环体有调用（其它函数/模块仍要求无调用）。
bool promote_globals_in_loops(IRFunction& fn, const IRModule& m);
bool version_bounds_function(IRFunction& fn);
// 整数循环优化（PYADAMAS_LOOP_OPT 门控，默认关）：见 opt/intloop.cpp。
bool thread_jump_blocks(IRFunction& fn);
bool dedup_block_loads(IRFunction& fn);
// 返回每个函数下标是否「容器形状不变」：不改写任何入参/全局列表的长度或
// 元素种类（不 append/setlen/非标量 index.set，不调非形状不变函数）。
std::vector<char> shape_inert_functions(const IRModule& m);
// PYADAMAS_GUARD_SPEC（opt-in，默认关）：入口 ILV 守卫的「跨调用不变」
// 检查在递归自调用点已证成立时，给被调函数生成一份省掉这些检查的克隆体。
bool guard_spec_on();
// PYADAMAS_GUARD_SPEC_ENTRY（opt-in，默认关）：R16 GUARD_SPEC 的「第二入口」
// 版本 —— 不复制热循环体，只在函数末尾追加精简守卫副本 + 同函数第二入口。
bool guard_spec_entry_on();
// 守卫特化克隆请求：src 里 sites 指向的调用点，以及克隆体里同一
// (块 id, 指令下标) 的调用点，都要改写成调用克隆体（下标由驱动在 append
// 之后回填）。src 与克隆体是逐指令复制，块 id 相同。
struct GuardCloneReq {
    IRFunction* src = nullptr;
    std::unique_ptr<IRFunction> fn;
    std::vector<std::pair<uint32_t, int>> sites;
    int self_idx = -1;
};
bool version_bounds_affine_function(IRFunction& fn,
                                    const std::vector<char>* shape_inert = nullptr,
                                    int self_fi = -1,
                                    std::vector<GuardCloneReq>* clones = nullptr);
// R22 while 形态「循环条件即下标上界」BCE（PYADAMAS_WHILE_BCE，默认开）：
// `while i < n` 且 n == len(base)（循环内不变）、i 从 0 每轮 +1 时，把体入口里
// `base[i]` 的边界检查直接去掉（不版本化不加守卫）。见 opt/intloop_bce.cpp。
bool loop_bound_bce_function(IRFunction& fn, const std::vector<char>* shape_inert);
// R33 双 IV 对消循环（`while i < m: a[i]; a[m] = ...`，i 每轮 +1、m 每轮 -1）
// 的检查型下标版本化（PYADAMAS_DUAL_IV_BCE，默认开）：入口守卫 m0 < len(base)
// + 存储基址 elem_kind==0，通过走 unchecked 克隆循环，失败走原检查循环。
bool dual_iv_bce_function(IRFunction& fn, const std::vector<char>* shape_inert);
// R53 单 IV 左移复制循环（`while j < i: a[j] = a[j+1]; j += 1`）的检查型
// 下标版本化（PYADAMAS_SHIFT_BCE，默认开）：入口守卫 i < len(a) + 基址
// elem_kind==0，通过走 unchecked 克隆循环，失败走原检查循环。
bool shift_bce_function(IRFunction& fn, const std::vector<char>* shape_inert);
// R53：槽级「运行期 elem_kind 恒 0」静态证明（R33/R53 守卫共用）：证明成立
// 时版本化 BCE 省掉运行期 elem_kind==0 守卫。fail-closed，判据见实现注释
// （opt/intloop_bce_guard.cpp 的 il_kind0_slots）。
std::vector<char> il_kind0_slots(const IRFunction& fn);
// 循环旋转：把条件计算复制到循环体之后，回边直接走 latch，消掉每次
// 迭代的无条件跳转（代码生成会把「跳到下一块」的 jmp 省掉）。
bool rotate_loops_function(IRFunction& fn);
// R54 INLINE_OPT P4：尾递归模加法（TRMA）—— 纯标量双自递归 f(n)=A(n)+f(n-k)
// 改写成「累加器循环 + 单自调用」（g++ tailr1 的同类变换）。levels>=2 时在
// 变换后的唯一自调用点把函数体再内联 levels-1 层（循环套循环）。判据/语义
// 见 src/opt/inline.cpp 的 tailr1_function 注释与 docs/arch/117。
bool tailr1_function(IRFunction& fn, int fi, int levels);
// 循环旋转泛化（R12，PYADAMAS_LOOP_ROTATE 默认开）：头块 branch 后继不必
// 是回边块（for/continue 多块循环体也能旋转）。必须排在 BCE/ILV 之后 ——
// 旋转会改变自然循环回边位置，先旋转会让 BCE 匹配不到。
bool rotate_loops_relaxed_function(IRFunction& fn);
// 跨块公共子表达式消除：循环条件块算过的纯表达式（如 zr*zr）在体块里
// 直接复用，不再重算。需要前驱出口状态一致，因此放在 CFG 定形之后。
bool cse_function(IRFunction& fn);

}  // namespace optdetail
}  // namespace pyadamas
