// backend/vect_planner_body.cpp —— SSE2 2-lane 向量循环体的发射（R5 尾处理共用）
//
// 从 backend/vect_planner_loop.cpp 的 try_loop 里整段搬出（R5）。搬出原因：
// loop.cpp 已超 1200 行（ALLOW_FILES），而 R5 的「尾处理泛化」需要在同一份
// 循环体上发两次——一次整对（两个 lane 都写），一次 hi-only（只写高 lane，
// 低 lane 是已处理过的元素，写回会重复累加）。两份共用同一份发射代码，
// 判据只有 hi_only 一个布尔量，没有基准名/循环形状特判。
//
// hi_only 语义：本次迭代的两个 lane 中，lane0 对应的元素**已经处理过**
//（它是上一次成对迭代的高 lane），lane1 才是尚未处理的余数元素：
//   * Load/Bin/Convert/Cmp/CallRt：两 lane 照常计算（lane0 的值只作垃圾丢弃；
//     地址仍由入口守卫证明在界内，不会越界读）；
//   * MapStore / AccStore / RedStore：只保留 lane1 的写（lane0 的写会重复
//     累加，对 `a[j] += x` 这类原地 map 是静默错值）；
//   * CallRt(sqrt) 的负数守卫在 hi_only 下跳 tf_redo（回退标量尾），不跳 tail：
//     此时 JREG 已被减 1，回退前要先恢复。
#include <charconv>
#include <climits>
#include <cstdlib>
#include <cstring>

#include "backend/vect_planner.h"

#include "backend/impl.h"   // AsmGen 完整定义

namespace pyadamas {

namespace {

bool vect_tail_fast_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_VECT_TAIL_FAST");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

// PYADAMAS_VECT_IMMSTORE（默认开；=0 逐字节回退）：向量循环里「跨步/散射写
// 常量整数」的 lane 写出用 `movq $imm, m64` 一条指令，替代「广播值 movsd +
// movhlps 抽高 lane + movsd」三条。判据只有「写出值是编译期整型常量且能放进
// imm32」+ 该形状本来就逐 lane 标量 store，与循环形状/基准无关。
bool vect_immstore_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_VECT_IMMSTORE");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

// PYADAMAS_VECT_SQRTPD（默认开；=0 与改动前逐字节相同）：2-lane 浮点 sqrt 用
// 一条 packed `sqrtpd` 替代「两条 sqrtsd + movlhps 把高 lane 拼回」三条。
// 语义逐位一致：sqrtpd 与 sqrtsd 都是 IEEE 正确舍入的平方根，且负数/NaN 在
// 本序列里已由前面的 comisd 守卫拦下（失败跳标量尾），所以两条路的结果和
// ValueError 时机相同。判据只有「本指令是 2-lane 向量体里的 sqrt」，与循环
// 形状/基准无关。=0 时发射序列与改动前逐字节相同。
bool vect_sqrtpd_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_VECT_SQRTPD");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

// PYADAMAS_VECT_SQRTNONNEG（默认开；=0 时 compute_nonneg 的结果不被采用，发射
// 序列与改动前逐字节相同）：sqrt 的输入若已在体块内被静态证明「不 < 0」
// （x*x 或 非负+非负，见 VectPlanner::Loop::compute_nonneg），负数/NaN 守卫
// 整段省掉 —— 标量路径对非负输入不会抛 ValueError，packed sqrtpd 与 sqrtsd
// 对非负/NaN 输入逐位一致。判据只有「本指令是 2-lane 向量体里的 sqrt」+
// 体块内非负证明，无基准名/循环形状特判。
bool vect_sqrt_nonneg_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_VECT_SQRTNONNEG");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

// PYADAMAS_VECT_TAIL_SCALAR（R20，默认开；=0 时 tf_scalar 恒 false，发射序列与
// 改动前逐字节相同）：2-lane 覆盖不到的奇余数（恰 1 个元素）不再用 hi-only
// 2-lane 体（lane0 = 已处理过的元素，白算一遍、还要抽高 lane 存回），而是用
// 「单 lane 标量体」按原始 IR 顺序逐条发射：入口守卫已经证完 kind/len/界内，
// 标量体只需 movsd 装载、标量算术、movsd 写回。判据只有体块角色与类型
// （tf_scalar_ok），与基准名/循环形状无关。
bool vect_tail_scalar_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_VECT_TAIL_SCALAR");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}
}  // namespace

bool VectPlanner::Loop::emit_body(bool hi_only) {
    for (size_t i = 0; i < BI.size(); ++i) {
        const Inst& in = BI[i];
        switch (role[i]) {
            case Role::Load: {
                VReg r = resolve_src(in.dst);
                MReg rd = tmp_reg[r];
                const Access& a = accesses[static_cast<size_t>(acc_at[i])];
                // coef==0（循环内不变下标）不需要跨步计数器，发射侧走广播装载。
                MReg kb = (a.coef == 1 || a.coef == 0) ? kMRegNone : kreg[a.coef];
                owner_.vect_affine_load(bases[static_cast<size_t>(a.bidx)].reg, JREG, kb,
                                 a.coef, a.off, rd, GSCR);
                break;
            }
            case Role::Bin: {
                VReg r = resolve_src(in.dst);
                MReg rd = tmp_reg[r];
                // P5b：归纳变量当整数算术操作数 —— 本轮首个使用点物化一次
                // [j, j+1]（序列与 Convert 的 j_src 分支同一份）。
                if (JVEC != kMRegNone && static_cast<int>(i) == j_first)
                    owner_.vect_jvec2(JREG, 0, JVEC, SEQ1);
                if (in.op == IrOp::Cmp) {
                    // 整数 Eq/Ne -> 0/1 的 64 位 lane（与标量 sete/setne 一致）：
                    //   t = pcmpeqd(a,b); SEQ1 = swap_adjacent_dwords(t)（B1）;
                    //   t &= SEQ1（64 位 lane 全 1 <=> 两半都相等）；Ne 取反；t >>= 63。
                    MReg ra = xmm_of(in.a);
                    MReg rb = xmm_of(in.b);
                    if (ra == kMRegNone || rb == kMRegNone || SEQ1 == kMRegNone) return false;
                    if (rd != ra) gen_.emit2(MOp::kMovapd, ra, rd);
                    gen_.emit2(MOp::kPcmpeqd, rb, rd);
                    gen_.emit2(MOp::kMovapd, rd, SEQ1);
                    pshufd(0xB1, SEQ1);
                    gen_.emit2(MOp::kPand, SEQ1, rd);
                    if (in.cop == CmpKind::Ne) {
                        gen_.emit2(MOp::kPcmpeqd, SEQ1, SEQ1);
                        gen_.emit2(MOp::kPxor, SEQ1, rd);
                    }
                    gen_.emit_imm(MOp::kPsrlq, 63, rd);
                    break;
                }                if (in.op == IrOp::Convert) {
                    // i64→f64 折算（与标量 cvtsi2sdq 逐位一致，任意 i64）：
                    //   x = hi_s*2^32 + lo_u（hi_s 算术高32 ∈ [-2^31,2^31)，
                    //   lo_u 无符号低32 ∈ [0,2^32)）。hi_f=cvtdq2pd(hi_s) 精确
                    //   （|hi_s|<2^53），×2^32 是 2 的幂缩放仍精确；lo 修正：
                    //   psrad(lo,31) 符号掩码 → cvtdq2pd = -1.0/0.0 → ×2^32 =
                    //   -2^32/+0.0 → lo_s_f 减之 = lo_u（精确，<2^53；lo=0 时
                    //   +0-+0=+0）。末条 addpd 两精确操作数之和恰为整数 x →
                    //   单次 RN 舍入 = cvtsi2sdq(x)（任何 MXCSR 舍入模式同理，
                    //   中间量全精确）。INT64_MIN：hi_s=-2^31, lo_u=0 → -2^63 精确。
                    const VClass& cc = cls[r];
                    if (intfast_conv.count(r) != 0) {
                        // 32 位守卫快路径（0.418）：守卫保证值在 [0, 2^31)。
                        // 取两个 lane 的低 32 位（dword 0/2）后一条 cvtdq2pd
                        // 精确折算，代替拆高低 32 位的 13 条通用序列。
                        MReg ra = xmm_of(in.a);
                        if (ra == kMRegNone) return false;
                        if (rd != ra) gen_.emit2(MOp::kMovapd, ra, rd);
                        pshufd(0x88, rd);              // [lo0, lo1, lo0, lo1]
                        gen_.emit2(MOp::kCvtdq2pd, rd, rd);
                        break;
                    }
                    if (cc.j_src) {
                        // 构造 [j+off, j+off+1]（j 任意 i64，折算无需范围守卫）。
                        owner_.vect_jvec2(JREG, cc.off, rd, SEQ1);
                    } else {
                        MReg ra = xmm_of(in.a);
                        if (ra == kMRegNone) return false;  // 不应发生（dry-run 完备）
                        if (rd != ra) gen_.emit2(MOp::kMovapd, ra, rd);
                    }
                    // 注意 cvtdq2pd 源是 m64：转 dword0/dword1（低 64 位内
                    // 两个 i32），不是每 lane 低 32。2-lane i64 向量 dword 布局
                    // [lo0,hi0,lo1,hi1] → pshufd 0xDD 聚 [hi0,hi1]、0x88 聚
                    // [lo0,lo1] 到低 64 位再转。
                    gen_.emit2(MOp::kMovapd, rd, SEQ1);
                    pshufd(0xDD, SEQ1);                    // [hi0,hi1,hi0,hi1]
                    gen_.emit2(MOp::kCvtdq2pd, SEQ1, SEQ1);     // hi_s 按 signed i32，精确
                    gen_.emit2(MOp::kMulpd, TWO32, SEQ1);       // hi_f*2^32 精确
                    gen_.emit2(MOp::kMovapd, rd, SEQ2);
                    gen_.emit_imm(MOp::kPsrad, 31, SEQ2);       // 逐 dword 符号掩码
                    pshufd(0x88, SEQ2);                    // [s(lo0),s(lo1),...]
                    gen_.emit2(MOp::kCvtdq2pd, SEQ2, SEQ2);     // -1.0 / 0.0
                    gen_.emit2(MOp::kMulpd, TWO32, SEQ2);       // -2^32 / +0.0
                    pshufd(0x88, rd);                      // [lo0,lo1,lo0,lo1]
                    gen_.emit2(MOp::kCvtdq2pd, rd, rd);         // lo_s_f（signed i32）
                    gen_.emit2(MOp::kSubpd, SEQ2, rd);          // lo_u_f 精确
                    gen_.emit2(MOp::kAddpd, SEQ1, rd);          // 单次舍入 = cvtsi2sdq
                    break;
                }
                if (in.op == IrOp::CallRt) {
                    // math.sqrt 的 2-lane 序列（与标量 sqrtsd fast path 逐位一致）：
                    // 低/高 lane 分别 sqrtsd，movlhps 拼回。任一 lane 为负（或
                    // NaN → 走标量只是慢一点，结果同 NaN）跳标量尾；x<0 的
                    // ValueError 由标量路径按原时机抛出。
                    MReg ra = xmm_of(in.args[0]);
                    if (ra == kMRegNone) return false;   // 不应发生（dry-run 完备）
                    if (rd != ra) gen_.emit2(MOp::kMovapd, ra, rd);
                    // R19（PYADAMAS_VECT_SQRTNONNEG，默认开）：输入已证不 < 0 → 标量
                    // 路径也不会抛 ValueError，守卫两条 comisd 整段省掉（sqrtpd 对
                    // 非负/NaN 输入与 sqrtsd 逐位一致）。
                    if (!(vect_sqrt_nonneg_on() &&
                          nonneg.count(resolve_src(in.args[0])) != 0)) {
                        gen_.emit2(MOp::kXorpd, SQRZ, SQRZ);       // 0.0（借用 scratch，现清）
                        gen_.emit2(MOp::kComisd, SQRZ, rd);          // rd ? 0
                        gen_.emit_jmp(MOp::kJb, hi_only ? tf_redo : tail);               // rd<0 或 NaN → 标量尾
                        gen_.emit2(MOp::kMovapd, rd, SQRTMP);
                        gen_.emit2(MOp::kMovhlps, SQRTMP, SQRTMP); // 高 lane 复制到低
                        gen_.emit2(MOp::kComisd, SQRZ, SQRTMP);
                        gen_.emit_jmp(MOp::kJb, hi_only ? tf_redo : tail);
                    }
                    if (vect_sqrtpd_on()) {
                        gen_.emit2(MOp::kSqrtpd, rd, rd);          // 两个 lane 一次 sqrt
                    } else {
                        gen_.emit2(MOp::kSqrtsd, rd, rd);          // 低 lane sqrt
                        gen_.emit2(MOp::kSqrtsd, SQRTMP, SQRTMP);  // 高 lane sqrt
                        gen_.emit2(MOp::kMovlhps, SQRTMP, rd);     // rd.hi = sqrt(hi)
                    }
                    break;
                }
                // int // 与 %（除数为 2 的幂常量）：只读被除数，除数只用
                // 编译期移位量（不占寄存器、不参与广播）。
                int dsh = -1;
                const bool intdiv2 =
                    (in.bop == BinKind::FloorDiv || in.bop == BinKind::Mod) &&
                    owner_.vect_div_pow2(in.b, &dsh);
                MReg ra = xmm_of(in.a);
                MReg rb = intdiv2 ? kMRegNone : xmm_of(in.b);
                if (ra == kMRegNone || (!intdiv2 && rb == kMRegNone)) return false;  // 不应发生
                if (intdiv2 && in.bop == BinKind::FloorDiv && dsh > 0 &&
                    SEQ1 == kMRegNone) return false;                     // 不应发生
                if (rd != ra) gen_.emit2(MOp::kMovapd, ra, rd);
                if (intdiv2) {
                    if (in.bop == BinKind::FloorDiv && intfast_div.count(r) != 0) {
                        // 32 位守卫快路径：被除数非负 → 逻辑右移就是 floor 除
                        // 2^m（标量 sarq 对非负值同结果），省掉符号修正合成。
                        if (dsh > 0) gen_.emit_imm(MOp::kPsrlq, dsh, rd);
                        break;
                    }
                    owner_.vect_intdiv2(rd, SEQ1, in.bop == BinKind::Mod, dsh);
                    break;
                }
                const bool is_int = gen_.ty_of(in.dst) && gen_.ty_of(in.dst)->kind == TyKind::Int;
                MOp op = MOp::kAddpd;
                if (is_int) {
                    if (in.bop == BinKind::Mul) {
                        if (intfast_mul.count(r) != 0) {
                            // 32 位守卫快路径：两操作数非负且 < 2^32，pmuludq
                            // 逐 lane 取低 32 位无符号乘 = 精确 64 位积，无需
                            // 交叉项拼装与符号修正（10 条 → 1 条）。
                            gen_.emit2(MOp::kPmuludq, rb, rd);
                            break;
                        }
                        // 全 i64 乘重建（rd=A 已装好，rb=B 保持不动）：
                        //   a*b mod 2^64 = a_lo*b_lo + ((a_lo*b_hi + a_hi*b_lo) mod 2^32)<<32
                        // a_lo/a_hi 是 64 位 lane 的低/高 32 位（无符号拆半，对负数
                        // 补码同样成立）。pmuludq 逐 lane 取低 32 位无符号乘 → 精确
                        // 64 位积（<2^64）；paddq/psllq 的模 2^64/丢高位恰好实现上式
                        // 的 mod 2^32 与 <<32 → 与标量 imulq 低 64 位逐位一致，
                        // 任意 i64（含负数/INT64_MIN）无需值域守卫。
                        gen_.emit2(MOp::kMovapd, rb, SEQ1);
                        gen_.emit_imm(MOp::kPsrlq, 32, SEQ1);      // SEQ1 = b_hi
                        gen_.emit2(MOp::kPmuludq, rd, SEQ1);       // SEQ1 = a_lo*b_hi
                        gen_.emit2(MOp::kMovapd, rd, SEQ2);
                        gen_.emit_imm(MOp::kPsrlq, 32, SEQ2);      // SEQ2 = a_hi
                        gen_.emit2(MOp::kPmuludq, rb, SEQ2);       // SEQ2 = b_lo*a_hi
                        gen_.emit2(MOp::kPaddq, SEQ2, SEQ1);       // 交叉项和（mod 2^64）
                        gen_.emit_imm(MOp::kPsllq, 32, SEQ1);      // 只留低 32 并 <<32
                        gen_.emit2(MOp::kPmuludq, rb, rd);         // rd = a_lo*b_lo（精确）
                        gen_.emit2(MOp::kPaddq, SEQ1, rd);         // rd = a*b mod 2^64
                        break;
                    }
                    switch (in.bop) {
                        case BinKind::Add: op = MOp::kPaddq; break;
                        case BinKind::Sub: op = MOp::kPsubq; break;
                        default: return false;
                    }
                } else {
                    switch (in.bop) {
                        case BinKind::Add: op = MOp::kAddpd; break;
                        case BinKind::Sub: op = MOp::kSubpd; break;
                        case BinKind::Mul: op = MOp::kMulpd; break;
                        case BinKind::Div: op = MOp::kDivpd; break;
                        default: return false;
                    }
                }
                gen_.emit2(op, rb, rd);
                break;
            }
            case Role::MapStore: {
                const Access& a = accesses[static_cast<size_t>(acc_at[i])];
                MReg rc = xmm_of(in.c);
                if (rc == kMRegNone) return false;
                MReg bs = bases[static_cast<size_t>(a.bidx)].reg;
                // 常量整数散射写（通用）：写出值若是编译期整型常量且能放进
                // imm32，x86-64 的 `movq $imm, m64` 一条指令就能逐 lane 写内存，
                // 不必「广播值 → movsd + movhlps 抽高 lane → 再 movsd」。
                // 只影响每 lane 一条标量 store 的形状（跨步/散射），连续形状
                // 仍是单条 movupd，不在此列。判据只看 IR 常量，无形状特判。
                const Inst* cdef = gen_.simd_def(in.c);
                const bool imm_store = vect_immstore_on() && cdef != nullptr &&
                                       cdef->op == IrOp::ConstInt &&
                                       cdef->imm >= INT32_MIN && cdef->imm <= INT32_MAX;
                if (has_stride && a.coef == 1) {
                    // 不变量步长散射写：lane0 → base + q*8 + off*8；
                    // lane1 → base + (q+p)*8 + off*8（高 lane 抽出后 movsd）。
                    // hi-only 尾处理不支持步长形状（入口判定已排除）。
                    if (hi_only) return false;
                    if (imm_store) {
                        gen_.emit2(MOp::kMovq, AsmGen::op_imm(cdef->imm),
                                   AsmGen::op_mem(bs, JREG, 8, a.off * 8));
                        gen_.emit2(MOp::kMovq, AsmGen::op_imm(cdef->imm),
                                   AsmGen::op_mem(bs, J1REG, 8, a.off * 8));
                        break;
                    }
                    if (SCATMP == kMRegNone) return false;
                    gen_.emit2(MOp::kMovsd, rc, AsmGen::op_mem(bs, JREG, 8, a.off * 8));
                    gen_.emit2(MOp::kMovhlps, rc, SCATMP);
                    gen_.emit2(MOp::kMovsd, SCATMP,
                               AsmGen::op_mem(bs, J1REG, 8, a.off * 8));
                } else if (a.coef == 1) {
                    if (!hi_only) {
                        owner_.vect_affine_store(bs, JREG, a.off, rc);
                    } else {
                        // hi-only：只写高 lane（lane1 的地址 = base+(JREG+1)*8+off*8）。
                        // 高 lane 抽取借 SCATMP（单条指令内原子使用，跨指令不 live）。
                        if (SCATMP == kMRegNone) return false;
                        gen_.emit2(MOp::kMovhlps, rc, SCATMP);
                        gen_.emit2(MOp::kMovsd, SCATMP,
                                   AsmGen::op_mem(bs, JREG, 8, (a.off + 1) * 8));
                    }
                } else {
                    // 散射写：lane0 → base + K + off*8（K 已按 coef*16 跨步），
                    // lane1 → 再 + coef*8。x86 没有 packed scatter，两条 movsd。
                    if (imm_store) {
                        MReg kb = kreg[a.coef];
                        if (!hi_only)
                            gen_.emit2(MOp::kMovq, AsmGen::op_imm(cdef->imm),
                                       AsmGen::op_mem(bs, kb, 1, a.off * 8));
                        gen_.emit2(MOp::kMovq, AsmGen::op_imm(cdef->imm),
                                   AsmGen::op_mem(bs, kb, 1, (a.off + a.coef) * 8));
                        break;
                    }
                    if (SCATMP == kMRegNone) return false;      // 不应发生
                    MReg kb = kreg[a.coef];
                    if (!hi_only)
                        gen_.emit2(MOp::kMovsd, rc, AsmGen::op_mem(bs, kb, 1, a.off * 8));
                    gen_.emit2(MOp::kMovhlps, rc, SCATMP);      // SCATMP.lo = rc.hi
                    gen_.emit2(MOp::kMovsd, SCATMP,
                               AsmGen::op_mem(bs, kb, 1, (a.off + a.coef) * 8));
                }
                break;
            }
            case Role::AccStore: {
                // 重复地址原地累加写：两个 lane 写同一地址 → 有序合并成一次写。
                //   tt = 配对的广播装载寄存器 [t, t]
                //   ACCTMP.lo = et.hi（lane1 的增量）
                //   tt.lo = (t ± e0) ± e1      ← 两条单精度标量运算，顺序/舍入与
                //                                标量逐位一致（保序）
                //   store tt.lo → addr
                const Access& a = accesses[static_cast<size_t>(acc_at[i])];
                auto asi = acc_store_at.find(static_cast<int>(i));
                if (asi == acc_store_at.end() || ACCTMP == kMRegNone) return false;
                const VAccStore& as = acc_stores[static_cast<size_t>(asi->second)];
                MReg tt = xmm_of(as.load);
                MReg et = xmm_of(as.expr);
                if (tt == kMRegNone || et == kMRegNone) return false;
                gen_.emit2(MOp::kMovhlps, et, ACCTMP);       // ACCTMP.lo = et.hi
                const MOp fop = as.is_sub ? MOp::kSubsd : MOp::kAddsd;
                // hi-only：只累加 lane1 的增量（lane0 的已在上一次成对迭代里写过；
                // 再写一次 = 重复累加，静默错值）。
                if (!hi_only) gen_.emit2(fop, et, tt);         // tt.lo = t ± e0
                gen_.emit2(fop, ACCTMP, tt);                  // tt.lo = (t ± e0) ± e1
                gen_.emit2(MOp::kMovsd, tt,
                           AsmGen::op_mem(bases[static_cast<size_t>(a.bidx)].reg, a.off * 8));
                break;
            }
            case Role::RedStore: {
                const Red* rp = red_of_slot(in.idx);
                if (!rp) return false;                    // 不应发生
                MReg re = xmm_of(rp->expr);
                if (re == kMRegNone) return false;
                if (rp->is_float && gen_.vect_fastfloat()) {
                    // packed 累加：acc[0..1] += expr[0..1]，两条独立链；不保序（默认关）。
                    // packed 累加没有「只加高 lane」的形态 → hi-only 尾不使用（入口已排除）。
                    if (hi_only) return false;
                    gen_.emit2(MOp::kAddpd, re, rp->XT);
                } else if (rp->is_float) {
                    // 保序提取累加：acc += e0; acc += e1（或 acc -= e0; acc -= e1，
                    // 减号归约按同一 lane 顺序 subsd → 与标量逐位一致）。
                    // expr 被共享（末次使用晚于本 store）→ scratch 副本提取，
                    // 不破坏后续使用者。
                    MReg ex = re;
                    auto lu = last_use.find(resolve_src(rp->expr));
                    if (lu != last_use.end() && lu->second > rp->store_pos) {
                        if (FSCR == kMRegNone) return false;  // 不应发生
                        gen_.emit2(MOp::kMovapd, re, FSCR);
                        ex = FSCR;
                    }
                    const MOp fop = rp->is_sub ? MOp::kSubsd : MOp::kAddsd;
                    // hi-only：只加 lane1 的贡献（保序：e0 已在上一对里加过）。
                    if (!hi_only) gen_.emit2(fop, ex, rp->XT);
                    gen_.emit2(MOp::kMovhlps, ex, ex);
                    gen_.emit2(fop, ex, rp->XT);
                    if (rp->acc_stack) gen_.emit2(MOp::kMovsd, rp->XT, rp->loc);
                } else {
                    // int：paddq 2-lane 累加（模 2^64 精确），出口水平求和。
                    if (!hi_only) {
                        gen_.emit2(MOp::kPaddq, re, rp->IACC);
                    } else {
                        // hi-only：只累加 lane1 → [0, e1]。HSCR 在出口水平求和之前
                        // 是死值，可当 scratch；pxor 先把高 lane 清零。
                        if (HSCR == kMRegNone) return false;
                        gen_.emit2(MOp::kPxor, HSCR, HSCR);
                        gen_.emit2(MOp::kMovhlps, re, HSCR);
                        gen_.emit2(MOp::kPaddq, HSCR, rp->IACC);
                    }
                }
                break;
            }
            default: break;
        }
    }

    return true;
}

// R20：单 lane 标量奇尾体的发射（PYADAMAS_VECT_TAIL_SCALAR）。
//
// 进入时（与 hi-only 尾同一入口 tf_odd）：JREG == n-1、K == coef*8*(n-1)、入口
// 守卫（kind/len/仿射界内/别名）已全部通过。本函数只处理**元素 n-1**：按原始
// IR 顺序发标量指令（movsd 装载 / 标量算术 / movsd 写回），语义与标量原循环
// 逐位一致。角色白名单由 tf_scalar_ok 预证：Load(float)/Bin(float 算术或已证
// 非负的 sqrt)/MapStore(float)/AccStore(float)/Skip；归约、int 值、Cmp、Convert
// 等一律不启用本路径、回退 hi-only 尾。
// 单条标量体指令发射（R20 奇尾 / R21 SLP 余数组共用）。
bool VectPlanner::Loop::emit_scalar_instr(size_t i) {
    const Inst& in = BI[i];
    auto addr_of = [&](const Access& a) -> MOperand {
        const MReg bs = bases[static_cast<size_t>(a.bidx)].reg;
        if (a.coef == 0) return AsmGen::op_mem(bs, a.off * 8);
        if (a.coef == 1) return AsmGen::op_mem(bs, JREG, 8, a.off * 8);
        if (slp) return AsmGen::op_mem(bs, slp_disp + a.off * 8);
        auto it = kreg.find(a.coef);
        return AsmGen::op_mem(bs, it->second, 1, a.off * 8);
    };
    {
        switch (role[i]) {
            case Role::Skip:
                return true;
            case Role::Load: {
                MReg rd = tmp_reg[resolve_src(in.dst)];
                if (rd == kMRegNone) return false;   // 不应发生（tf_scalar_ok 已证）
                const Access& a = accesses[static_cast<size_t>(acc_at[i])];
                gen_.emit2(MOp::kMovsd, addr_of(a), rd);
                break;
            }
            case Role::Bin: {
                MReg rd = tmp_reg[resolve_src(in.dst)];
                if (rd == kMRegNone) return false;
                if (in.op == IrOp::CallRt) {
                    // 只有 sqrt：输入已证不 < 0，标量路径不会抛 ValueError。
                    MReg ra = xmm_of(in.args[0]);
                    if (ra == kMRegNone) return false;
                    if (rd != ra) gen_.emit2(MOp::kMovapd, ra, rd);
                    gen_.emit2(MOp::kSqrtsd, rd, rd);
                    break;
                }
                MReg ra = xmm_of(in.a);
                MReg rb = xmm_of(in.b);
                if (ra == kMRegNone || rb == kMRegNone) return false;
                MOp op = MOp::kAddsd;
                switch (in.bop) {
                    case BinKind::Add: op = MOp::kAddsd; break;
                    case BinKind::Sub: op = MOp::kSubsd; break;
                    case BinKind::Mul: op = MOp::kMulsd; break;
                    case BinKind::Div: op = MOp::kDivsd; break;
                    default: return false;   // 不应发生
                }
                if (rd != ra) gen_.emit2(MOp::kMovapd, ra, rd);
                gen_.emit2(op, rb, rd);
                break;
            }
            case Role::MapStore: {
                MReg rc = xmm_of(in.c);
                if (rc == kMRegNone) return false;
                const Access& a = accesses[static_cast<size_t>(acc_at[i])];
                gen_.emit2(MOp::kMovsd, rc, addr_of(a));
                break;
            }
            case Role::AccStore: {
                auto asi = acc_store_at.find(static_cast<int>(i));
                if (asi == acc_store_at.end()) return false;
                const VAccStore& as = acc_stores[static_cast<size_t>(asi->second)];
                MReg tt = xmm_of(as.load);
                MReg et = xmm_of(as.expr);
                if (tt == kMRegNone || et == kMRegNone) return false;
                const Access& a = accesses[static_cast<size_t>(acc_at[i])];
                // 配对的 Load 已把 t 装进 tt（低 lane）；标量体只加/减元素 n-1
                // 这一次的增量，顺序与标量原循环一致（含减法形态）。
                gen_.emit2(as.is_sub ? MOp::kSubsd : MOp::kAddsd, et, tt);
                gen_.emit2(MOp::kMovsd, tt, addr_of(a));
                break;
            }
            default:
                return false;   // RedStore / Fail：不应出现（tf_scalar_ok 已拒）
        }
    }
    return true;
}

// R20：单 lane 标量奇尾体的发射（PYADAMAS_VECT_TAIL_SCALAR）。
bool VectPlanner::Loop::emit_body_scalar() {
    for (size_t i = 0; i < BI.size(); ++i)
        if (!emit_scalar_instr(i)) return false;
    return true;
}

// R21：组件轴 SLP 的展开发射（PYADAMAS_VECT_SLP）。
bool VectPlanner::Loop::emit_body_slp() {
    for (int it = 0; it < slp_iters; ++it) {
        slp_disp = slp_coef * (slp_lo + it) * 8;
        for (size_t i = 0; i < BI.size(); ++i) {
            if (role[i] == Role::Skip) continue;
            if (slp_packed.find(static_cast<int>(i)) == slp_packed.end()) {
                if (!emit_scalar_instr(i)) return false;
                continue;
            }
            const Inst& in = BI[i];
            switch (role[i]) {
                case Role::Load: {
                    MReg rd = tmp_reg[resolve_src(in.dst)];
                    if (rd == kMRegNone) return false;
                    const Access& a = accesses[static_cast<size_t>(acc_at[i])];
                    gen_.emit2(MOp::kMovupd,
                               AsmGen::op_mem(bases[static_cast<size_t>(a.bidx)].reg,
                                              slp_disp + a.off * 8),
                               rd);
                    break;
                }
                case Role::Bin: {
                    if (in.op != IrOp::Bin) return false;
                    MReg rd = tmp_reg[resolve_src(in.dst)];
                    MReg ra = xmm_of(in.a);
                    MReg rb = xmm_of(in.b);
                    if (rd == kMRegNone || ra == kMRegNone || rb == kMRegNone) return false;
                    MOp op = MOp::kAddpd;
                    switch (in.bop) {
                        case BinKind::Add: op = MOp::kAddpd; break;
                        case BinKind::Sub: op = MOp::kSubpd; break;
                        case BinKind::Mul: op = MOp::kMulpd; break;
                        case BinKind::Div: op = MOp::kDivpd; break;
                        default: return false;
                    }
                    if (rd != ra) gen_.emit2(MOp::kMovapd, ra, rd);
                    gen_.emit2(op, rb, rd);
                    break;
                }
                case Role::MapStore: {
                    MReg rc = xmm_of(in.c);
                    if (rc == kMRegNone) return false;
                    const Access& a = accesses[static_cast<size_t>(acc_at[i])];
                    gen_.emit2(MOp::kMovupd, rc,
                               AsmGen::op_mem(bases[static_cast<size_t>(a.bidx)].reg,
                                              slp_disp + a.off * 8));
                    break;
                }
                default: return false;
            }
        }
    }
    return true;
}

// R20：标量奇尾的可行性判定（纯 IR/角色/类型判据，无基准名/形状特判）。
bool VectPlanner::Loop::tf_scalar_ok() {
    if (!vect_tail_scalar_on() || !tf) return false;
    for (size_t i = 0; i < BI.size(); ++i) {
        const Inst& in = BI[i];
        switch (role[i]) {
            case Role::Skip:
                continue;
            case Role::Load: {
                TypePtr t = gen_.ty_of(in.dst);
                if (!t || t->kind != TyKind::Float) return false;
                if (static_cast<size_t>(acc_at[i]) >= accesses.size()) return false;
                const Access& a = accesses[static_cast<size_t>(acc_at[i])];
                if (a.bidx < 0 || static_cast<size_t>(a.bidx) >= bases.size()) return false;
                if (a.coef != 0 && a.coef != 1 && kreg.find(a.coef) == kreg.end())
                    return false;
                if (tmp_reg[resolve_src(in.dst)] == kMRegNone) return false;
                break;
            }
            case Role::Bin: {
                if (in.op == IrOp::Cmp || in.op == IrOp::Convert) return false;
                if (in.op == IrOp::CallRt) {
                    if (in.args.empty() ||
                        static_cast<RtFn>(in.imm) != RtFn::MathSqrt) return false;
                    // 非负证明在才启用（否则标量体也要发负数守卫，留给 hi-only 尾）。
                    if (nonneg.count(resolve_src(in.args[0])) == 0) return false;
                    if (xmm_of(in.args[0]) == kMRegNone) return false;
                    if (tmp_reg[resolve_src(in.dst)] == kMRegNone) return false;
                    break;
                }
                TypePtr td = gen_.ty_of(in.dst);
                TypePtr ta = gen_.ty_of(in.a);
                TypePtr tb = gen_.ty_of(in.b);
                if (!td || td->kind != TyKind::Float) return false;
                if (!ta || ta->kind != TyKind::Float) return false;
                if (!tb || tb->kind != TyKind::Float) return false;
                if (in.op != IrOp::Bin) return false;
                if (in.bop != BinKind::Add && in.bop != BinKind::Sub &&
                    in.bop != BinKind::Mul && in.bop != BinKind::Div)
                    return false;
                if (tmp_reg[resolve_src(in.dst)] == kMRegNone) return false;
                if (xmm_of(in.a) == kMRegNone || xmm_of(in.b) == kMRegNone) return false;
                break;
            }
            case Role::MapStore: {
                TypePtr tc = gen_.ty_of(in.c);
                if (!tc || tc->kind != TyKind::Float) return false;
                if (static_cast<size_t>(acc_at[i]) >= accesses.size()) return false;
                const Access& a = accesses[static_cast<size_t>(acc_at[i])];
                if (a.bidx < 0 || static_cast<size_t>(a.bidx) >= bases.size()) return false;
                if (a.coef != 0 && a.coef != 1 && kreg.find(a.coef) == kreg.end())
                    return false;
                if (xmm_of(in.c) == kMRegNone) return false;
                break;
            }
            case Role::AccStore: {
                auto asi = acc_store_at.find(static_cast<int>(i));
                if (asi == acc_store_at.end()) return false;
                const VAccStore& as = acc_stores[static_cast<size_t>(asi->second)];
                TypePtr te = gen_.ty_of(as.expr);
                if (!te || te->kind != TyKind::Float) return false;
                if (xmm_of(as.load) == kMRegNone || xmm_of(as.expr) == kMRegNone)
                    return false;
                if (static_cast<size_t>(acc_at[i]) >= accesses.size()) return false;
                const Access& a = accesses[static_cast<size_t>(acc_at[i])];
                if (a.bidx < 0 || static_cast<size_t>(a.bidx) >= bases.size()) return false;
                if (a.coef != 0 && a.coef != 1 && kreg.find(a.coef) == kreg.end())
                    return false;
                break;
            }
            default:
                return false;   // RedStore / Fail
        }
    }
    return true;
}

// R5 尾快路径的形状/寄存器可行性判定（分析全部完成后调用；判据只有 IR 结构与
// 寄存器分配结果，无基准名/循环形状特判）。AVX 相关收紧在 try_loop 发射点做
//（那里才有 L.avx_int 的结论）。
bool VectPlanner::Loop::tf_ok() const {
    if (!vect_tail_fast_on()) return false;
    // 1) 不变量步长（lane 是 q / q+p）的退出条件是 J1 < n，尾部语义不同。
    if (has_stride) return false;
    // 2) packed 浮点累加（PYADAMAS_VECT_FASTFLOAT）没有「只加高 lane」的形态。
    if (gen_.vect_fastfloat())
        for (const Red& r : reds) if (r.is_float) return false;
    // 3) hi-only 体的写只要涉及 map 写就要抽高 lane 的 scratch（SCATMP；正常
    // 路径在散射写/累加写时才分配它）。没有写的循环（纯归约）不需要。
    bool any_write = false;
    for (const Access& a : accesses) if (a.write) any_write = true;
    if (any_write && SCATMP == kMRegNone) return false;
    // 4) int 归约的 hi-only 累加用 HSCR 当 scratch（出口水平求和之前是死值）。
    for (const Red& r : reds)
        if (!r.is_float && HSCR == kMRegNone) return false;
    // 5) float 归约的 hi-only 提取在 expr 被共享时要 FSCR 副本。
    for (const Red& r : reds) {
        if (!r.is_float) continue;
        auto lu = last_use.find(resolve_src(r.expr));
        if (lu != last_use.end() && lu->second > r.store_pos && FSCR == kMRegNone) return false;
    }
    return true;
}

// PYADAMAS_VECT_TEMP_DEAD（默认开）：循环出口死值判定。
//
// lowering 的临时槽是**函数级**复用的：兄弟循环（如 nbody advance 的中层 i
// 循环与末尾 for i in range(5) 更新循环）会共用同一个槽号。旧判据见到
// 「循环内写、循环外读」就整段拒绝向量化，但其中绝大多数是死值：读它的兄弟
// 循环在读到之前会先重写该槽。打开后该条件改由 simd_slot_dead_after_loop
// 判定（从循环出口出发、读到之前是否必先写），死值才跳过该 store。
// 默认开（通用改进）；=0 回退到旧判据（产物与改动前逐字节相同）。
bool vect_temp_dead_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_VECT_TEMP_DEAD");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

}  // namespace pyadamas
