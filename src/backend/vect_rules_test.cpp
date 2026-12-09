// backend/vect_rules_test.cpp —— backend/vect_rules.h / common/intmath.h 的编译期真值表。
//
// 这个翻译单元不产生任何代码，只靠 static_assert 在**每次构建**时验证判据。
// 改动任何一条规则，这里都会立刻报错或者需要同步补真值 —— 这正是 0.391 那类
// 故障（规则藏在 lambda 里、没人知道它的存在）的解药。
#include "common/intmath.h"
#include "backend/vect_rules.h"
#include "backend/vect_hoist.h"

namespace {
using pyadamas::is_pow2;
using pyadamas::pow2_log2;
using pyadamas::vect::float_operand_ok;
using pyadamas::vect::index_affine_ok;
using pyadamas::vect::int_operand_ok;
using pyadamas::vect::reducible_ok;
using pyadamas::vect::VK;

// ── 整数操作数：J 必须算（0.391 的教训）────────────────────────────
static_assert(int_operand_ok(VK::J), "归纳变量必须能参与整数算术");
static_assert(int_operand_ok(VK::VecI));
static_assert(int_operand_ok(VK::InvI));
static_assert(!int_operand_ok(VK::Affine), "Affine 是下标中间态，不直接参与算术");
static_assert(!int_operand_ok(VK::VecF), "浮点值不能进整数算式");
static_assert(!int_operand_ok(VK::InvF));
static_assert(!int_operand_ok(VK::Acc));
static_assert(!int_operand_ok(VK::InvPtr));
static_assert(!int_operand_ok(VK::Fail));

// ── 浮点操作数 ──────────────────────────────────────────────────
static_assert(float_operand_ok(VK::InvF));
static_assert(float_operand_ok(VK::VecF));
static_assert(!float_operand_ok(VK::J), "归纳变量是整数，混进浮点要先 Convert");
static_assert(!float_operand_ok(VK::VecI));
static_assert(!float_operand_ok(VK::InvI));
static_assert(!float_operand_ok(VK::Fail));

// ── 下标仿射 ────────────────────────────────────────────────────
static_assert(index_affine_ok(VK::J));
static_assert(index_affine_ok(VK::Affine));
static_assert(!index_affine_ok(VK::VecI), "算出来的值不再是仿射下标");
static_assert(!index_affine_ok(VK::InvI));

// ── reduction 承载者 ────────────────────────────────────────────
static_assert(reducible_ok(VK::Acc));
static_assert(reducible_ok(VK::VecF));
static_assert(reducible_ok(VK::VecI));
static_assert(!reducible_ok(VK::J));

// ── 2 的幂（common/intmath.h）──────────────────────────────────────────
static_assert(is_pow2(1));
static_assert(is_pow2(2));
static_assert(is_pow2(1024));
static_assert(is_pow2(int64_t{1} << 62));
static_assert(!is_pow2(0), "0 不是 2 的幂（也是除零）");
static_assert(!is_pow2(-2), "负数不算；除法路径按正除数处理");
static_assert(!is_pow2(3));
static_assert(!is_pow2(6));

static_assert(pow2_log2(1) == 0);
static_assert(pow2_log2(2) == 1);
static_assert(pow2_log2(1024) == 10);
static_assert(pow2_log2(int64_t{1} << 62) == 62);
static_assert(pow2_log2(3) == -1);
static_assert(pow2_log2(0) == -1);

// ── 守卫 setup 的编译期提升（backend/vect_hoist.h / PYADAMAS_VECT_HOIST）──────
// 守卫上界 = coef*(n-1) + off（inv 不存在时整段常量）；原发射序列是
// rcx = n; imul coef; jo; add (off-coef); jo。真值表覆盖常见形状 + 两个边界。
using pyadamas::VectNConstFold;
using pyadamas::vect_n_const_fold;

constexpr VectNConstFold kFold34 = vect_n_const_fold(5, 7, 6);
static_assert(kFold34.kind == VectNConstFold::Kind::kConst && kFold34.value == 34,
              "7*(5-1)+6 = 34");
constexpr VectNConstFold kFold33 = vect_n_const_fold(5, 7, 5);
static_assert(kFold33.kind == VectNConstFold::Kind::kConst && kFold33.value == 33,
              "7*(5-1)+5 = 33");
constexpr VectNConstFold kFoldAdd = vect_n_const_fold(5, 1, 3);
static_assert(kFoldAdd.kind == VectNConstFold::Kind::kConst && kFoldAdd.value == 7,
              "1*(5-1)+3 = 7（coef==1 时原序列没有 imul）");
constexpr VectNConstFold kFoldNeg = vect_n_const_fold(0, 7, 0);
static_assert(kFoldNeg.kind == VectNConstFold::Kind::kConst && kFoldNeg.value == -7,
              "n=0：0*7 + (0-7) = -7（守卫随后按 len 比较，负数行不通但算术要准）");
// n 超出 movq 立即数范围 → 不折（原码 movabs 路径）。
static_assert(vect_n_const_fold(int64_t{1} << 40, 7, 6).kind ==
                  VectNConstFold::Kind::kNoFold,
              "n 超 int32 → 不折");
// coef*n 在编译期溢出 → 原码运行期必 jo 跳标量尾 → kAlwaysBail。
// （调用方有 coef <= 2^24 的约束，这条是防御性的：约束放宽时仍等价。）
static_assert(vect_n_const_fold(2147483647, int64_t{1} << 40, 0).kind ==
                  VectNConstFold::Kind::kAlwaysBail,
              "coef*n 溢出 → 无条件 jmp 标量尾");
// 结果超出 movq 立即数范围（但没溢出）→ 不折。
static_assert(vect_n_const_fold(2000000000, 2, 0).kind == VectNConstFold::Kind::kNoFold,
              "折完 4e9 > int32 → 不折（仍走原序列）");

}  // namespace
