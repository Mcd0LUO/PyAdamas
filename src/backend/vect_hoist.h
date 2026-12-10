// backend/vect_hoist.h —— 向量循环入口守卫 setup 的提升（R5 / vecthoist）
//
// 见 backend/vect_hoist.cpp 文件头：本条只做「编译期可定的那一半」——
// 循环上界 n 是编译期常量时，守卫上界 coef*(n-1)+off 是常量，原实现却在
// 每个入口用 mov/imul/jo/add/jo 现算。纯分析与判定，无发射。
#pragma once

#include <cstdint>
#include <limits>

#include "backend/mach_instr.h"

namespace pyadamas {

// PYADAMAS_VECT_HOIST（默认开；=0 回退旧发射序列，产物逐字节不变）。
bool vect_hoist_on();

// PYADAMAS_VECT_GUARD_OPT（默认开；=0 回退旧守卫发射序列，产物逐字节不变）。
// 向量循环入口守卫的通用减量：守卫里由归纳变量/不变量派生的地址算术直接算进
// 结果寄存器（省掉「movq $0 + addq」两条），折叠成编译期常量的边界直接以
// cmpq $imm 比较（省掉「movq $imm + cmpq」一条）。判据只有「操作数是不是常量」
// 与「inv 是否存在」，无基准名/循环形状特判。
bool vect_guard_opt_on();

// PYADAMAS_VECT_GUARD_PROV（默认开；=0 时发射序列与改动前逐字节相同）。
// 守卫 prologue 的值缓存：同一入口可读操作数（list 对象指针 / inv 来源）在
// 「守卫 + setup」这条直线段里只装一次，后续使用点直接读该寄存器。
// 判据只有「操作数是不是内存操作数」与缓存容量（2 个 scratch），无基准名/
// 循环形状/字面量特判。
bool vect_guard_prov_on();

// PYADAMAS_VECT_SLP（R21，默认开；=0 时 slp 恒 false、产物逐字节不变）：
// 组件轴 SLP —— 循环体由 K 条结构完全相同、只有元素偏移差 1 的语句组成时，
// 把 lane 轴从「循环迭代」换成「组件偏移」，相邻两条语句合成一条 2-lane
// packed 操作（相邻地址 movupd 装载/写出 + packed 算术）；只在 trip 与起始值
// 都是编译期常量时启用并把循环整体展开（见 vect_planner.h 的字段注释）。
bool vect_slp_on();

// movq 立即数的可编码范围（符号扩展 32 位）；超出范围原码走 movabs，折了不省。
constexpr bool vect_imm_movq_fits(int64_t v) {
    return v >= std::numeric_limits<int32_t>::min() && v <= std::numeric_limits<int32_t>::max();
}

// 守卫上界里由循环上界 n 派生的那段常量计算：
//   原发射序列（b.inv == kNoReg 时整段都是常量）：
//     rcx = n; [imul coef; jo]; [add (off-coef); jo]
// 结果：kNoFold = 不折（n 超出 movq 立即数范围 / 折完超出）；kConst = 折成常量；
//       kAlwaysBail = 某步在编译期就溢出 ⇒ 原码运行期必跳标量尾（发无条件 jmp）。
struct VectNConstFold {
    enum class Kind : uint8_t { kNoFold, kConst, kAlwaysBail };
    Kind kind = Kind::kNoFold;
    int64_t value = 0;
};

// 纯算术部分（可 constexpr，backend/vect_rules_test.cpp 里有编译期真值表）。
// 调用方保证 coef >= 1、off-coef 在 int32 内（vect_affine_guard/vect_affine_disjoint
// 的前置检查）；n 只接受 movq 立即数可编码的值，否则不折。
constexpr VectNConstFold vect_n_const_fold(int64_t n, int64_t coef, int64_t off) {
    VectNConstFold r;
    if (!vect_imm_movq_fits(n)) return r;
    __int128 v = static_cast<__int128>(n);
    if (coef != 1) {
        v *= static_cast<__int128>(coef);
        if (v < std::numeric_limits<int64_t>::min() || v > std::numeric_limits<int64_t>::max()) {
            r.kind = VectNConstFold::Kind::kAlwaysBail;
            return r;
        }
    }
    const int64_t d = off - coef;
    if (d != 0) v += static_cast<__int128>(d);
    if (v < std::numeric_limits<int64_t>::min() || v > std::numeric_limits<int64_t>::max()) {
        r.kind = VectNConstFold::Kind::kAlwaysBail;
        return r;
    }
    const int64_t c = static_cast<int64_t>(v);
    if (!vect_imm_movq_fits(c)) return r;
    r.kind = VectNConstFold::Kind::kConst;
    r.value = c;
    return r;
}

// 发射期判定：开关、n_op 是否为立即数，然后走上面的纯算术。
// 返回 kNoFold 时调用方必须走原发射序列（=0 回退路径逐字节同旧版）。
VectNConstFold vect_guard_n_const(const MOperand& n_op, int64_t coef, int64_t off);

}  // namespace pyadamas
