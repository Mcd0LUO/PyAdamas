// backend/vect_hoist.cpp —— 向量循环入口守卫 setup 的提升（R5 / vecthoist）
//
// 背景（callgrind --dump-instr 实测，nbody 94.54M Ir）：通用向量化在内层循环
// 入口（体块头部）发一整套守卫：j 范围、每 list kind、每基址仿射上界、跨组
// 地址区间不相交、不变量广播；每个外层迭代重发一次。nbody advance 的内层 j
// 循环（trip 4/3/2/1）入口前缀约 76 条指令 × 15 万次全量进入 ≈ 11.4M Ir（12%）。
//
// 跨外层运行时 LICM 的可行性（R5 结论，负）：这些守卫里绝大多数依赖外层归纳
// 变量（inv = i*7，出现在仿射上界与不相交判据两侧）或内层归纳变量 j，不能跨
// 外层提升；且内层 j 循环的全量进入次数（15 万）比直接外层 i 循环体（25 万）
// 还少 —— 提到直接外层是净亏。真能跨两层不变的只剩 kind/len/广播常量约 7 条/次
// ≈ 0.7M（0.7%），还要加「发射前预扫描 + 跨外层暂存」架构，性价比不成立。
// 详见 docs/arch/35-r5-vect-hoist.md。
//
// 本文件做**编译期**能定的那一半，判据通用：守卫上界
//     value = coef*(n-1) + inv + off        （要求 value < len）
// 当循环上界 n 是编译期立即数时，coef*(n-1)+off 是常量；原实现每个入口现算
//     movq n → imul coef → jo → add (off-coef) → jo
// 折成一条 mov 立即数。n 常量的循环（range(字面量)）是普遍形状，不依赖任何
// 基准名/循环形状/字面量。
//
// 只折 b.inv == kNoReg 的守卫，因此整段都是常量：原序列每一步都 jo 跳标量尾，
// 而操作数全是常量 ⇒ 是否溢出与运行期无关 ⇒ 某步溢出 ⇔ 原码运行期必跳标量尾。
// 这条等价是构造性的，所以「溢出 → 无条件 jmp tail」逐条等价，不放松任何语义。
// 不在 inv 存在时折：那时运行期加法有真实溢出检查，折叠会改变「中间溢出即保守
// 退出」的时机（可能让本应退出的路径继续走向量），不值得为省 1-2 条指令承担它。
//
// =0 回退：vect_hoist_on() 返回 false → vect_guard_n_const 恒返回 kNoFold →
// 发射序列逐字节同旧版（构造性）。
#include "backend/vect_hoist.h"

#include <cstdlib>
#include <cstring>

namespace pyadamas {

bool vect_hoist_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_VECT_HOIST");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

VectNConstFold vect_guard_n_const(const MOperand& n_op, int64_t coef, int64_t off) {
    if (!vect_hoist_on()) return {};
    if (n_op.kind != MOperandKind::Imm) return {};
    return vect_n_const_fold(n_op.imm, coef, off);
}

bool vect_guard_opt_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_VECT_GUARD_OPT");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

bool vect_guard_prov_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_VECT_GUARD_PROV");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

// R21：组件轴 SLP（默认开；=0 时 slp 恒 false、产物逐字节不变）。
bool vect_slp_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_VECT_SLP");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

}  // namespace pyadamas
