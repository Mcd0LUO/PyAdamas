// backend/div_const.cpp —— 常数除数的强度削减（// 与 %）。
//
// 从 backend/ops.cpp 搬出来（那段把它顶到 1248 行，超了 1200 行硬限制）。
// 逻辑零改动，只有落点变了。
//
// 两条路径：
//   * **正 2 的幂**：// 是一条 sarq（算术右移就是 floor 除法），% 是一条 andq，
//     trunc 用 `(x + ((x>>63) & (m-1))) >> k`。三条式子对全部 int64 成立，
//     不依赖任何溢出假设（本语言 int 溢出回绕，非负性证明在这里没用）。
//   * **其他常数**：魔数乘（`udiv_magic`），被除数可证非负时省掉 abs/符号还原。

#include <charconv>
#include <cstdlib>
#include "backend/impl.h"

#include "backend/div.h"
#include <climits>

namespace pyadamas {

// PYADAMAS_DIVMULHI（R22，默认开，=0 逐字节回退）：非 2 的幂常数除数、
// 被除数可证非负时，用「单次 mulhi + 移位」的魔数算商（udiv_magic_mulhi），
// 取代 65 位魔数必付的 addq 与被除数暂存；余数按 src 重读被除数再减。
// 少 3~4 条/次（queue_sim 的 t%7 每程序 1.74M 次 ⇒ 约 −7M Ir）。
bool divmulhi_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_DIVMULHI");
        return !(e != nullptr && e[0] == '0' && e[1] == '\0');
    }();
    return on;
}

// PYADAMAS_DIVMEM（R26，默认开；=0 逐字节回退）：magic 常量原先是每次
// `movabsq $magic, %rcx; mulq %rcx` 两条；改成常量放 .rodata、直接
// `mulq .Lxxx(%rip)` 一条 —— 少一条 10 字节装载、少一个被破坏的 %rcx。
// 只在 ELF 目标上发 .pushsection/.popsection，COFF（Win64）回退旧形态。
bool AsmGen::div_mem_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_DIVMEM");
        return !(e != nullptr && e[0] == '0' && e[1] == '\0');
    }();
    return on;
}

// R35 PYADAMAS_DIVPOW2WIDE（默认开；=0 逐字节回退）：正 2 的幂除数即使超过
// INT32_MAX（典型 2^31，如 LCG 的 % 2147483648）也走「移位/掩码」快路径。
// 原来 gen_div_const 的 INT32 范围检查是给通用魔数路径的 `imulq $d`（imm32
// 限制）挡的，把 2^31 也一起挡掉了，退化成 idivq（~25 周期 + 一条会 #DE 的
// 除数检查链）。2 的幂情形根本不用 imulq：掩码 d-1 <= INT32_MAX 仍可用
// imm32 编码（2^31-1 = INT32_MAX），// 是 sarq、% 是 andq、trunc 是
// andq+sarq，三条式子对全部 int64 成立（证明见本文件幂快路径注释）。
// 只放宽到 2^31（更大的幂掩码超 imm32，仍走 idivq）。
bool AsmGen::div_pow2_wide_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_DIVPOW2WIDE");
        return !(e != nullptr && e[0] == '0' && e[1] == '\0');
    }();
    return on;
}

// idiv 在除数为 0、以及 INT64_MIN / -1 时都会触发 #DE，
    // 那个信号没法带任何上下文。提前挡掉，给一条能看懂的消息。

void AsmGen::gen_div_const_emit(int64_t d, int mode, bool a_nonneg) {
        const uint64_t ad = d < 0 ? static_cast<uint64_t>(-(d + 1)) + 1
                                  : static_cast<uint64_t>(d);
        const int pl = pow2_log2(ad);
        uint64_t mp = 0;
        int L = 0;
        bool ok = false;
        if (pl >= 0) {
            L = pl;
            ok = true;
        } else {
            ok = udiv_magic(ad, &mp, &L);
        }
        if (!ok) { line("# internal: no magic for constant divisor"); }

        // 被除数可证非负且除数为正：|x| == x，商非负，余数天然落在
        // [0, d) —— 省掉 abs/符号还原（4 条）与余数符号修正（test+jns+
        // add，3 条）。2 的幂：商是逻辑右移，mod 退化成一条 AND。
        // 魔数本来就按无符号域算（udiv_magic），x>=0 时直接复用。
        if (a_nonneg && d > 0) {
            if (pl >= 0) {
                line("movq %r9, %rax");
                if (mode == kDivModeMod) {
                    if (pl > 0) emit_imm(MOp::kAndq, static_cast<int64_t>(ad - 1), kRax);
                } else if (pl > 0) {
                    emit_imm(MOp::kShrq, pl, kRax);
                }
                return;
            }
            emit2(MOp::kMovq, kR9, kR11);
            if (div_mem_on() && gnu_cfi()) {
                line("mulq " + emit_ro_const64(mp, "divm") + "(%rip)");  // rdx = mulhu(x, m')
            } else {
                emit_imm_hex(MOp::kMovabsq, mp, kRcx);
                line("mulq %rcx");            // rdx = mulhu(x, m')
            }
            emit2(MOp::kAddq, kR11, kRdx);
            emit_imm(MOp::kShrq, L, kRdx);
            if (mode != kDivModeMod) {
                line("movq %rdx, %rax");  // trunc == floor（x>=0, d>0）
                return;
            }
            emit2(MOp::kMovq, kRdx, kRcx);
            emit_imm(MOp::kImulq, d, kRcx);
            emit2(MOp::kMovq, kR9, kRax);
            emit2(MOp::kSubq, kRcx, kRax);      // r = x - q*d ∈ [0, d)
            return;
        }

        // **正 2 的幂除数**：三种模式各有更短的闭式，不再走「算商 → 算余数 →
        // 按余数符号修正」那条通用尾巴（那条要多 5 条指令 + 一个数据相关分支）。
        // 三条式子对全部 int64 都成立（含负数、含 INT64_MIN），不依赖任何
        // 溢出假设 —— 溢出的语义是回绕，所以「非负性证明」在这里用不上。
        //
        // 唯一没覆盖的是 d<0（floor/ceil 的符号换算另有分支），继续走老路。
        if (pl >= 0 && d > 0 && pl > 0) {
            const int64_t mask = static_cast<int64_t>(ad - 1);
            line("movq %r9, %rax");
            if (mode == kDivModeMod) {
                // Python 的 % 对正整数除数取「与除数同号」，配合二进制补码，
                // 结果恰好等于 x & (2^k-1)：-7 % 4 == 1 == (-7 & 3)。一条 AND。
                emit_imm(MOp::kAndq, mask, kRax);
            } else if (mode == kDivModeFloor) {
                // **算术右移本身就是 floor 除法**（二进制补码的定义），不需要
                // 任何修正：-7 >> 1 == -4 == -7 // 2。-2^63 也天然正确
                // （-2^63 能被任何 2^k 整除）。
                emit_imm(MOp::kSarq, pl, kRax);
            } else {
                // trunc(x / 2^k) = (x + ((x>>63) & (2^k-1))) >> k
                emit2(MOp::kMovq, kRax, kRcx);
                emit_imm(MOp::kSarq, 63, kRcx);
                emit_imm(MOp::kAndq, mask, kRcx);
                emit2(MOp::kAddq, kRcx, kRax);
                emit_imm(MOp::kSarq, pl, kRax);
            }
            return;
        }
        if (pl >= 0) {
            // 2 的幂（除数为负）：trunc(x / 2^L) = (x + (x>>63 & (2^L-1))) >> L
            line("movq %r9, %rax");
            if (pl > 0) {
                emit2(MOp::kMovq, kRax, kRcx);
                emit_imm(MOp::kSarq, 63, kRcx);
                emit_imm(MOp::kAndq, static_cast<int64_t>(ad - 1), kRcx);
                emit2(MOp::kAddq, kRcx, kRax);
                emit_imm(MOp::kSarq, pl, kRax);
            }
        } else {
            // ax = |x|（无符号域），q_abs = (mulhu(ax, m') + ax) >> L
            line("movq %r9, %r8");
            line("sarq $63, %r8");        // r8 = 0 或 -1
            line("movq %r9, %rax");
            line("xorq %r8, %rax");
            line("subq %r8, %rax");       // rax = ax
            emit2(MOp::kMovq, kRax, kR11);
            if (div_mem_on() && gnu_cfi()) {
                line("mulq " + emit_ro_const64(mp, "divm") + "(%rip)");  // rdx = mulhu(ax, m')
            } else {
                emit_imm_hex(MOp::kMovabsq, mp, kRcx);
                line("mulq %rcx");            // rdx:rax = ax * m', rdx = mulhu
            }
            emit2(MOp::kAddq, kR11, kRdx);
            emit_imm(MOp::kShrq, L, kRdx);
            line("movq %rdx, %rax");
            line("xorq %r8, %rax");
            line("subq %r8, %rax");       // 按符号还原成有符号商
        }
        // 除数为负：trunc(x/d) = -trunc(x/|d|)。
        if (d < 0) line("negq %rax");
        if (mode == kDivModeTrunc) return;

        // 余数 r = x - q*d。q 先挪到 %rcx，|d| <= 2^31 所以能用 32 位立即数。
        line("movq %rax, %rcx");
        emit_imm(MOp::kImulq, d, kRcx);
        line("movq %r9, %rdx");
        line("subq %rcx, %rdx");
        std::string done = fresh_label("dcdiv");
        line("testq %rdx, %rdx");
        // r 与除数异号时才要修正。除数的符号编译期已知，省掉一次 xor。
        emit_jmp(d > 0 ? "jns" : "jle", done);
        if (mode == kDivModeFloor) {
            line("decq %rax");
            label(done);
            return;
        }
        // Python 的 % 结果与除数同号：r 异号时补一个 d。
        emit_imm(MOp::kAddq, d, kRdx);
        label(done);
        line("movq %rdx, %rax");
}

bool AsmGen::gen_div_const(const Inst& in, int mode) {
        if (in.a == kNoReg || in.b == kNoReg) return false;
        int64_t d = 0;
        if (!operand_const_imm(src_op(in.b), &d)) {
            // R35 DIVPOW2WIDE：除数不一定以立即数操作数出现 —— 超出 imm32
            // 的常数（如 2^31）会被物化成寄存器的 ConstInt vreg（常见于
            // LICM 提到循环前缀）。定义唯一且是 ConstInt 时按同一常量处理，
            // 才能把 `% 2147483648` 从 idivq 降成一条 AND。=0 时整段不生效，
            // 行为与改动前逐字节一致（超范围常数继续走 idivq）。
            if (!div_pow2_wide_on()) return false;
            const Inst* rd = vreg_def_inst(in.b);
            if (rd == nullptr || rd->op != IrOp::ConstInt) return false;
            d = rd->imm;
        }
        // 除数 0 交给通用路径（它调 pa_panic_div0 给可读报错）；除数 -1 也要
        // 走通用路径：x * -1 的 INT64_MIN 溢出保护省不得，而魔数法算不出那个
        // 上溢（它会安静地给出 INT64_MIN）。
        if (d == 0 || d == -1 || d == INT64_MIN) return false;
        if (d < INT32_MIN || d > INT32_MAX) {
            // R35 DIVPOW2WIDE：2^31 这类正 2 的幂除数也放进幂快路径（掩码
            // d-1 仍是 imm32）；=0 或更大的幂/非幂按旧行为回退 idivq。
            const bool wide_pow2 =
                div_pow2_wide_on() && d > 0 && d <= (INT64_C(1) << 31) &&
                (d & (d - 1)) == 0;
            if (!wide_pow2) return false;
        }
        if (mode == kDivModeMod && d == 1) { line("xorq %rax, %rax"); return true; }
        // 被除数已由调用方（gen_bin_int / gen_bin_int_fixed）装入 %rax，
        // 这里不要重复 emit mov src,%rax —— 每条常数除/取模的快路径都会
        // 因此多出一条冗余 mov（Collatz 内层循环每轮两次，占 12% 指令数）。
        if (d == 1) return true;

        // **正 2 的幂：直接复用 %rax 里的被除数，不经过 %r9 暂存。**
        // gen_div_const_emit 的通用路径为了还原余数要先 `movq src,%r9`，
        // 再用时又 `movq %r9,%rax` —— 这两条在幂情形纯属浪费（不需要余数）。
        if (d > 0 && (d & (d - 1)) == 0) {
            const int pl = pow2_log2(static_cast<uint64_t>(d));
            const int64_t mask = d - 1;
            // %rax 已经在调用方装好 src，直接用。
            if (mode == kDivModeMod) {
                emit_imm(MOp::kAndq, mask, kRax);
            } else if (mode == kDivModeFloor) {
                emit_imm(MOp::kSarq, pl, kRax);
            } else {
                emit2(MOp::kMovq, kRax, kRcx);
                emit_imm(MOp::kSarq, 63, kRcx);
                emit_imm(MOp::kAndq, mask, kRcx);
                emit2(MOp::kAddq, kRcx, kRax);
                emit_imm(MOp::kSarq, pl, kRax);
            }
            return true;
        }

        // 被除数可证非负（降级期打标）→ 无符号魔数路径。优化遍新建的
        // vreg 没有标（越界按 false），保守走有符号路径。
        bool a_nn = static_cast<size_t>(in.a) < f_->vreg_nonneg.size() &&
                    f_->vreg_nonneg[static_cast<size_t>(in.a)] != 0;
        // R22 mulhi-only 魔数（PYADAMAS_DIVMULHI，默认开）：%rax 在入口已装好
        // 被除数（gen_bin_int/gen_bin_int_fixed 的约定），mulq 只破坏 rax/rdx。
        // 商 = mulhi(x, m) >> s 直接落在 %rdx，不再需要 65 位魔数的 addq；
        // 余数按 src 重读被除数再减 q*d（省掉原来的 %r9 暂存 mov）。
        // 单次 mulhi 只在 x ∈ [0, 2^63) 上精确 —— a_nn 保证；否则回退 65 位版。
        if (a_nn && d > 0 && divmulhi_on()) {
            uint64_t hm = 0;
            int hs = 0;
            if (udiv_magic_mulhi(static_cast<uint64_t>(d), &hm, &hs)) {
                // 余数要再减一次被除数：mulq 会把 %rax 改成低半积，所以被除数
                // 在 %rax 里时（优化遍把上一条结果别名到 %rax 是常态，例如
                // `(i % 5) % 3` 的内层结果）必须先存进 %r9。被除数在其它寄存器
                // / 内存时直接按 src 重读。
                const bool mod = mode == kDivModeMod;
                const bool src_is_rax =
                    src_mop(in.a).text == mreg_operand(kRax).text;
                if (mod && src_is_rax) emit2(MOp::kMovq, kRax, kR9);
                if (div_mem_on() && gnu_cfi()) {
                    line("mulq " + emit_ro_const64(hm, "divm") + "(%rip)");  // rdx = mulhi(x, m)
                } else {
                    emit_imm_hex(MOp::kMovabsq, hm, kRcx);
                    line("mulq %rcx");            // rdx = mulhi(x, m)
                }
                if (hs > 0) emit_imm(MOp::kShrq, hs, kRdx);
                if (!mod) {
                    line("movq %rdx, %rax");  // x>=0 且 d>0：trunc == floor
                    return true;
                }
                emit_imm(MOp::kImulq, d, kRdx);           // rdx = q*d
                if (src_is_rax) {
                    emit2(MOp::kSubq, kRdx, kR9);         // r = x - q*d（x 在 r9）
                    emit2(MOp::kMovq, kR9, kRax);
                } else {
                    emit2(MOp::kMovq, src_mop(in.a), kRax);
                    emit2(MOp::kSubq, kRdx, kRax);
                }
                return true;
            }
        }
        // %r9 暂存被除数：算完商之后还原余数还要用它。%r9 是块内临时寄存器，
        // 不受槽分配影响（vreg 只用 callee pool：rbx/r12-r15/rbp）。
        emit2(MOp::kMovq, src_mop(in.a), kR9);
        gen_div_const_emit(d, mode, a_nn);
        return true;
}


}  // namespace pyadamas
