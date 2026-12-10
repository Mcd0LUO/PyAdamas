// backend/vect_avx2_util.h —— AVX2 4-lane 发射器的共享小工具
//
// R18：vect_avx2.cpp（整数 4-lane）与 vect_avx2f.cpp（浮点 4-lane）共用。
// 这些是纯字符串/寄存器编号工具，没有状态；inline 避免多 TU 重复符号。
#ifndef VECT_AVX2_UTIL_H_
#define VECT_AVX2_UTIL_H_

#include "backend/impl.h"

namespace pyadamas {

// 定义在 vect_avx2.cpp（编译期开关/特性开关）。
bool avx2_compile_on();
bool vect_avx2f_on();

inline std::string xr(MReg r) { return std::string(mreg_name(r)); }          // %xmmN
inline std::string yr(MReg r) {                                             // %ymmN
    return "%ymm" + std::to_string(static_cast<int>(r) - static_cast<int>(kXmm0));
}

// disp(%base,%index,scale) —— 与 op_mem(base,index,scale,disp) 同字节。
inline std::string mem_op(int64_t disp, MReg base, MReg idx, int scale) {
    std::string s = std::to_string(disp);
    s += '(';
    s += mreg_name(base);
    s += ',';
    s += mreg_name(idx);
    s += ',';
    s += std::to_string(scale);
    s += ')';
    return s;
}

inline bool in_xmm_pool(MReg r) { return r >= kXmm0 && r <= kXmm15; }
inline bool gpr_scratch_ok(MReg r) { return r != kMRegNone && r != kRax && r >= kRax && r <= kR15; }

}  // namespace pyadamas

#endif  // VECT_AVX2_UTIL_H_
