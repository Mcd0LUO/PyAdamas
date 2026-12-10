// backend/vect_avx2.cpp —— 通用循环向量化的 AVX2 4-lane（P3）
//
// 设计见 docs/vectorization-generalization.md §「P3 · 4-lane（AVX2）」。
//
// 范围**只有整数路径**：int map（out[j] = a[j]*2 + 1）、int reduction
// （s += a[j]*b[j]）以及整数 Eq/Ne 比较的 predicate 归约（s += (a[j] == c)，
// R9 起支持，vpcmpeqq 逐 64 位 lane + >>63）发 4 lane ymm。
// 浮点路径**保持** SSE2 2-lane —— 浮点
// reduction 必须保序累加（逐位一致），4-lane 分批累加拿不到收益也不允许
// 换语义（文档 §P3 与 §5）。
//
// 结构（三步，全部只依赖 IR 结构，不含任何基准名或基准字面量）：
//
// 1) 计划（emit 前半段）：按 backend/vect.cpp 已经判定的角色表（VRole）把
//    体块摊平成 4-lane 步骤，寄存器/偏移/系数全部取 SSE2 路径**同一份**
//    分配结果（tmp_reg / inv_reg / bases / kreg）。任何一条证不出来
//    （非 int 值、写出跨步、缺 scratch、寄存器不在 xmm 池）→ 直接返回
//    false，**一个字节都不发**，SSE2 路径照旧。
// 2) 运行时派发：前奏读运行时写好的 CPU 能力字节 pa_cpu_avx2（见
//    runtime/rt_list.c：构造函数在 main 之前用 CPUID 写好；初值 0 是保守
//    值）。非 0 才进 4-lane 循环，0 直接跳到现有 SSE2 2-lane 循环 ——
//    非 AVX2 机器上一条 VEX 指令都不会执行，所以不会 SIGILL。
// 3) 出口：4 lane 累加器折回 2 lane（vextracti128 + vpaddq），让 SSE2 的
//    水平求和出口**原样复用**；离开 AVX2 段前发 vzeroupper（后面全是
//    legacy SSE，不清会吃 AVX-SSE 过渡惩罚）。
//
// 装载/写出：coef==1 用 vmovupd 一次 32 字节；coef>1（跨步装载，SSE2 里是
// 两次 movsd + unpcklpd）用 vmovq + vpinsrq 把 4 个标量拼成 ymm[0..3]，
// 只要 1 个 scratch。写出仍只支持 coef==1（不做 scatter，与 2-lane 同口径）。
//
// 寄存器：4-lane 沿用 2-lane 的寄存器编号（ymmN 与 xmmN 是同一个物理寄存器
// 的两种宽度视图），所以分配结果直接复用，不需要第二套分配器；两条循环互斥
// 执行，不存在「谁把谁的 xmm 写坏」的问题。
#include <charconv>
#include "backend/impl.h"

#include <climits>
#include <cstdio>
#include <algorithm>
#include <cstdlib>
#include <cstring>

namespace pyadamas {

bool vect_avx2_cmp_on() {
    static const bool on = [] {
        const char* c = std::getenv("PYADAMAS_AVX2_CMP");
        const char* a = std::getenv("PYADAMAS_AVX2");
        const bool cmp_on = !(c != nullptr && c[0] == '0' && c[1] == '\0');
        const bool avx2_on = !(a != nullptr && a[0] == '0' && a[1] == '\0');
        return cmp_on && avx2_on;
    }();
    return on;
}

// R12：不变量步长（q += p）的 4-lane 跨步散射写（PYADAMAS_AVX2_SCATTER，
// 默认开）。判据只有 IR 结构（步长形状 + 写出值是 imm32 常量 + 寄存器够），
// 无基准名/形状特判；=0 时 planner 把步长循环整段留给 SSE2，产物与基线
// 逐字节相同。
bool vect_avx2_scatter_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_AVX2_SCATTER");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

// R12：4-lane Eq 谓词归约融合（PYADAMAS_AVX2_CMPFUSE，默认开）。
//
// 形态：`acc += (a[i] == c)` —— 4-lane 里比较结果是逐 64 位 lane 的 0/1，
// 紧接着被 vpaddq 累加。若 0/1 结果只被归约的加法使用（使用点 1 个）且
// 比较步骤与归约步骤相邻，则 vpcmpeqq 的全 1/0 掩码可以**直接**从累加器
// 里减掉（-(-1) = +1）：省掉 vpsrlq $63 与 vpaddq 两条，每 4 个元素只留
// vpcmpeqq + vpsubq。每 lane 的累加值模 2^64 与「先转 0/1 再 paddq」逐位
// 相同（减法/加法在 Z/2^64 上同一群），出口水平求和不变。
// 只融合 Eq（Ne 需要额外全 1 掩码取反）；判据只有 IR 使用关系，无基准特判。
// =0 时回到「vpcmpeqq + vpsrlq + vpaddq」的原序列（产物逐字节回退）。
bool vect_avx2_cmpfuse_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_AVX2_CMPFUSE");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

// R13：4-lane 整数归约循环的两项通用优化（PYADAMAS_AVX2_RED_UNROLL，默认开）：
//   a) 装载折叠：Eq 谓词归约的比较操作数来自「紧邻的单使用点 coef==1 4-lane
//      装载」时，把 vmovupd 折进 vpcmpeqq 的 rm 内存操作数（每 4 元素省 1 条）；
//   b) 多累加器展开：空闲 xmm 池够时把 4-lane 体展开 U=4（否则 2）组，每组一个
//      独立累加器，循环尾的「j+=4 / lea j+3 / cmp / jl」由 U 组分摊。
// 判据只有 IR 结构 + 寄存器可用性（见 vect_avx2_emit 的计划段），无基准名/
// 形状特判；=0 时两项都不做，产物与 R12 逐字节相同。
bool vect_avx2_red_unroll_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_AVX2_RED_UNROLL");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

// R13：4-lane 跨步散射循环的 4 组展开（PYADAMAS_AVX2_SCATTER_UNROLL，默认开）。
// 每轮 16 个元素（4 组 × 4 lane），组间只多一个「下一组 lane3 下标」临时寄存器
// 与一个预计算上界；需要 5 个空闲 GPR scratch（3 负基址 + JT + lim），不够时
// 原 4-lane 循环原样发射（字节不变）。=0 时产物与 R12 逐字节相同。
bool vect_avx2_scatter_unroll_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_AVX2_SCATTER_UNROLL");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

// R18：AVX2 4-lane 浮点路径（PYADAMAS_AVX2F，默认开）。
//
// 范围：浮点 map（Load / 浮点 Bin / MapStore，逐元素独立）与**保序**浮点
// 归约（s += e：按 lane 0..3 的顺序逐条 addsd/subsd 累加，与标量/SSE2 2-lane
// 逐位一致）。浮点体块里的整数中间值（归纳变量物化、int 加/乘/除 2^m、
// int→float 折算）走 4-lane i64；intfast 集合命中时用单条 vpmuludq / vpsrlq /
// pshufd+vcvtdq2pd，未命中走与 SSE2 同一份通用 i64 重建/折算序列。
//
// 运行时派发读 pa_cpu_avx2（运行时构造函数写好；0 = 无 AVX2/未初始化），失败
// 跳 SSE2 2-lane；成功循环后 vzeroupper 跳出口（余 0..3 个元素交标量尾）。
// 形态证不出来（跨步访问/重复地址累加写/整数归约/sqrt/栈上累加器/寄存器不够）
// 时返回 false 且**一个字节都不发**，SSE2 路径照旧。=0 时产物与基线逐字节相同。
bool vect_avx2f_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_AVX2F");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

namespace {

// 4-lane 体的一条步骤。分析期把寄存器/偏移全部定死，发射期只做文本展开，
// 不再有任何判断 —— dry-run 完备：不可能「发到一半 return false」。
struct Avx2Step {
    // Div / Mod：整数 // 与 %（除数是 2 的幂常量，判据与 2-lane 同源，见
    // codegen_vect_intdiv.cpp）。除数不占寄存器，只用编译期移位量 sh。
    enum Kind : uint8_t { Load, Add, Sub, Mul, Div, Mod, Cmp, Store, Red } kind = Load;
    int sh = 0;               // Div / Mod 的移位量 m（除数 == 2^m）
    CmpKind cop = CmpKind::Eq;  // Cmp 的比较种类（只支持 int Eq/Ne，与 2-lane 同口径）
    MReg dst = kMRegNone;     // Load / Add / Sub / Mul / Div / Mod / Cmp 的目标
    MReg a = kMRegNone;       // Add / Sub / Mul / Div / Mod / Cmp 左操作数
    MReg b = kMRegNone;       // Add / Sub / Mul / Cmp 右操作数
    MReg base = kMRegNone;    // Load / Store 的基址（data + inv*8）
    MReg src = kMRegNone;     // Store 的值 / Red 的累加器
    MReg expr = kMRegNone;    // Red 的表达式
    MReg k = kMRegNone;       // coef>1 的运行期跨步计数器
    int64_t coef = 1;
    int64_t off = 0;
    // 结果 vreg：Cmp 用（谓词归约融合数使用点）、Load 用（装载折叠数使用点）。
    VReg vdst = kNoReg;
    bool skip = false;        // 已融合进 Red 的 Cmp（不单独发射）
    bool fused_cmp = false;   // Red：表达式是紧邻的 Eq 比较结果 → vpcmpeqq+vpsubq
    // R13：装载折叠（见 vect_avx2_emit 的计划段）。Eq 谓词归约的某个比较操作数
    // 直接来自一条「紧邻、单使用点、coef==1」的 4-lane 装载时，装载折进
    // vpcmpeqq 的 rm 内存操作数；这里记下该装载的基址/元素偏移与被替换的一侧
    // （Eq 对称，另一侧留作寄存器源）。
    bool has_mem = false;
    bool mem_repl_a = false;
    MReg mbase = kMRegNone;
    int64_t moff = 0;
};

// 编译期开关：PYADAMAS_AVX2=0 时不发 4-lane（只发 SSE2），默认开。
// 运行时有没有 AVX2 由 pa_cpu_avx2 在派发点判断，这里只管「发不发」。
bool avx2_compile_on() {
    const char* v = std::getenv("PYADAMAS_AVX2");
    return !(v != nullptr && v[0] == '0' && v[1] == '\0');
}

std::string xr(MReg r) { return std::string(mreg_name(r)); }          // %xmmN
std::string yr(MReg r) {                                             // %ymmN
    return "%ymm" + std::to_string(static_cast<int>(r) - static_cast<int>(kXmm0));
}

// disp(%base,%index,scale) —— 与 op_mem(base,index,scale,disp) 同字节。
std::string mem_op(int64_t disp, MReg base, MReg idx, int scale) {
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

bool in_xmm_pool(MReg r) { return r >= kXmm0 && r <= kXmm15; }
bool gpr_scratch_ok(MReg r) { return r != kMRegNone && r != kRax && r >= kRax && r <= kR15; }

}  // namespace

bool AsmGen::vect_avx2_emit(const VAvx2Ctx& c, std::string* vexit) {
    if (vexit == nullptr || !c.int_ok || !avx2_compile_on()) return false;
    if (c.body == nullptr || c.role == nullptr || c.acc == nullptr ||
        c.acc_at == nullptr || c.bases == nullptr || c.reds == nullptr ||
        c.xmm_of == nullptr || c.uniq_inv == nullptr || c.inv_reg == nullptr ||
        c.kcoefs == nullptr || c.kreg == nullptr || c.vec == nullptr)
        return false;
    // j 必须是真寄存器（栈上 j 已在前奏提到 JREG），且不能是 rax（循环临时）。
    if (!gpr_scratch_ok(c.jreg) || c.jreg == kRax) return false;

    // 不变量步长（q += p）形状走独立的 4-lane 散射写发射器（见文件末尾）。
    if (c.has_stride) return vect_avx2_scatter_emit(c, vexit);

    // ── 1) 计划：把体块摊平成 4-lane 步骤 ────────────────────────────────
    std::vector<Avx2Step> steps;
    std::vector<MReg> iaccs;                    // int reduction 的 4-lane 累加器
    bool need_mul = false;
    bool need_div = false;                      // // 2^m 的符号修正要 1 个 scratch
    bool need_j = false;                        // 归纳变量 4-lane 物化要 1 个 scratch
    for (size_t i = 0; i < c.body->size(); ++i) {
        const Inst& in = (*c.body)[i];
        const int at = (*c.acc_at)[i];
        Avx2Step s;
        switch ((*c.role)[i]) {
            case VRole::Skip:
                continue;
            case VRole::Load: {
                if (at < 0 || static_cast<size_t>(at) >= c.acc->size()) return false;
                const VAccess& a = (*c.acc)[static_cast<size_t>(at)];
                if (a.coef < 1 || a.coef > kAffMaxCoef) return false;
                if (a.off < 0 || a.off > kAffMaxOff) return false;
                if (a.bidx < 0 || static_cast<size_t>(a.bidx) >= c.bases->size()) return false;
                s.kind = Avx2Step::Load;
                s.base = (*c.bases)[static_cast<size_t>(a.bidx)].reg;
                s.coef = a.coef;
                s.off = a.off;
                s.dst = (*c.xmm_of)(in.dst);
                s.vdst = in.dst;
                if (!gpr_scratch_ok(s.base) || !in_xmm_pool(s.dst)) return false;
                if (a.coef != 1) {
                    // 跨步装载要两次标量装载打包，靠 1 个 scratch + 跨步计数器。
                    auto k = c.kreg->find(a.coef);
                    if (k == c.kreg->end() || c.gscr == kMRegNone) return false;
                    if (!in_xmm_pool(c.gscr) || !gpr_scratch_ok(k->second)) return false;
                    s.k = k->second;
                }
                break;
            }
            case VRole::Bin: {
                // R9：整数 Eq/Ne 比较（`count += (a[i] == c)` 这类 predicate 归约）
                // 的 4-lane 序列。AVX2 有 64 位 lane 的 vpcmpeqq，不需要 2-lane 的
                // dword 双半掩码合成；语义同为「每 lane 0/1」，与标量 setcc 一致。
                // 有序比较 / 非整型操作数（含指针判等）仍整段留给 SSE2 2-lane。
                if (in.op == IrOp::Cmp) {
                    auto int_like = [](const TypePtr& t) {
                        return t && (t->kind == TyKind::Int || t->kind == TyKind::Bool);
                    };
                    if (in.cop != CmpKind::Eq && in.cop != CmpKind::Ne) return false;
                    if (!int_like(ty_of(in.a)) || !int_like(ty_of(in.b))) return false;
                    s.kind = Avx2Step::Cmp;
                    s.cop = in.cop;
                    s.dst = (*c.xmm_of)(in.dst);
                    s.a = (*c.xmm_of)(in.a);
                    s.b = (*c.xmm_of)(in.b);
                    s.vdst = in.dst;
                    if (!in_xmm_pool(s.dst) || !in_xmm_pool(s.a) || !in_xmm_pool(s.b))
                        return false;
                    // Ne 取反要一份全 1 掩码：借 SEQ1（has_cmp 时 planner 必分配）。
                    if (in.cop == CmpKind::Ne && !in_xmm_pool(c.seq1)) return false;
                    if (c.has_j && (s.a == c.jvec || s.b == c.jvec)) need_j = true;
                    break;
                }
                // 4-lane 只认 int 加/减/乘；Convert（i64→f64）留在 2-lane。
                if (in.op == IrOp::Convert) return false;
                TypePtr td = ty_of(in.dst);
                TypePtr ta = ty_of(in.a);
                TypePtr tb = ty_of(in.b);
                if (!td || td->kind != TyKind::Int || !ta || ta->kind != TyKind::Int ||
                    !tb || tb->kind != TyKind::Int)
                    return false;
                // P5：// 与 % 的除数是 2 的幂常量 → 4-lane 也能做（判据与
                // 2-lane 同源：只看除数是不是编译期正的 2 的幂）。除数不进
                // 寄存器、不参与广播，只用编译期移位量。
                int dsh = -1;
                const bool intdiv2 =
                    (in.bop == BinKind::FloorDiv || in.bop == BinKind::Mod) &&
                    vect_div_pow2(in.b, &dsh);
                switch (in.bop) {
                    case BinKind::Add: s.kind = Avx2Step::Add; break;
                    case BinKind::Sub: s.kind = Avx2Step::Sub; break;
                    case BinKind::Mul: s.kind = Avx2Step::Mul; need_mul = true; break;
                    case BinKind::FloorDiv:
                    case BinKind::Mod:
                        if (!intdiv2) return false;       // 非 2 的幂除数：留给标量
                        s.kind = (in.bop == BinKind::Mod) ? Avx2Step::Mod : Avx2Step::Div;
                        s.sh = dsh;
                        if (s.kind == Avx2Step::Div && dsh > 0) need_div = true;
                        break;
                    default: return false;
                }
                s.dst = (*c.xmm_of)(in.dst);
                s.a = (*c.xmm_of)(in.a);
                if (!in_xmm_pool(s.dst) || !in_xmm_pool(s.a)) return false;
                s.b = (s.kind == Avx2Step::Div || s.kind == Avx2Step::Mod)
                          ? kMRegNone : (*c.xmm_of)(in.b);   // // 与 % 不读除数
                if (s.b != kMRegNone && !in_xmm_pool(s.b)) return false;
                // P5b：归纳变量当算术操作数 → 4-lane 循环顶部要物化 [j..j+3]。
                if (c.has_j && (s.a == c.jvec || s.b == c.jvec)) need_j = true;
                break;
            }
            case VRole::MapStore: {
                if (at < 0 || static_cast<size_t>(at) >= c.acc->size()) return false;
                const VAccess& a = (*c.acc)[static_cast<size_t>(at)];
                // 写出只支持相邻 4 lane（和 2-lane 一样不做 scatter）。
                if (a.coef != 1 || a.off < 0 || a.off > kAffMaxOff) return false;
                if (a.bidx < 0 || static_cast<size_t>(a.bidx) >= c.bases->size()) return false;
                TypePtr tc = ty_of(in.c);
                if (!tc || tc->kind != TyKind::Int) return false;
                s.kind = Avx2Step::Store;
                s.src = (*c.xmm_of)(in.c);
                s.base = (*c.bases)[static_cast<size_t>(a.bidx)].reg;
                s.off = a.off;
                if (!gpr_scratch_ok(s.base) || !in_xmm_pool(s.src)) return false;
                break;
            }
            case VRole::RedStore: {
                const VRed* r = nullptr;
                for (const VRed& x : *c.reds)
                    if (x.slot == in.idx) r = &x;
                if (r == nullptr || r->is_float) return false;   // 浮点累加必须保序
                if (!in_xmm_pool(r->IACC)) return false;
                s.kind = Avx2Step::Red;
                s.src = r->IACC;
                s.expr = (*c.xmm_of)(r->expr);
                if (!in_xmm_pool(s.expr)) return false;
                if (std::find(iaccs.begin(), iaccs.end(), r->IACC) == iaccs.end())
                    iaccs.push_back(r->IACC);
                break;
            }
            default:
                return false;                        // Fail 不该传到发射器
        }
        steps.push_back(s);
    }
    if (steps.empty()) return false;
    if (need_mul && (!in_xmm_pool(c.seq1) || !in_xmm_pool(c.seq2))) return false;
    // R12：Eq 谓词归约融合（PYADAMAS_AVX2_CMPFUSE，默认开）。Cmp 步骤与
    // Red 步骤相邻、Cmp 的结果 vreg 在体块里只有归约加法一个使用点时，
    // 把「vpcmpeqq → 0/1 → vpaddq」压成「vpcmpeqq → vpsubq」两条。
    // 掩码用 SEQ1（has_cmp 时 planner 必分配，且它在单条步骤内原子使用、
    // 跨指令不 live），不使用 Cmp 的 dst 寄存器（它的活跃区间已结束，可能
    // 已被后面的临时值复用）。
    if (vect_avx2_cmpfuse_on() && in_xmm_pool(c.seq1)) {
        for (size_t i = 0; i + 1 < steps.size(); ++i) {
            Avx2Step& cs = steps[i];
            Avx2Step& rr = steps[i + 1];
            if (cs.kind != Avx2Step::Cmp || cs.cop != CmpKind::Eq || cs.skip) continue;
            if (rr.kind != Avx2Step::Red || rr.fused_cmp) continue;
            if (cs.dst != rr.expr || cs.vdst == kNoReg) continue;
            int uses = 0;
            for (const Inst& in : *c.body) {
                if (in.a == cs.vdst) ++uses;
                if (in.b == cs.vdst) ++uses;
                if (in.c == cs.vdst) ++uses;
                for (VReg ar : in.args) if (ar == cs.vdst) ++uses;
            }
            if (uses != 1) continue;
            cs.skip = true;
            rr.fused_cmp = true;
            rr.a = cs.a;
            rr.b = cs.b;
        }
    }
    // R13：Eq 谓词归约的装载折叠（PYADAMAS_AVX2_RED_UNROLL，默认开）。
    //
    // 已融合的 Red（vpcmpeqq + vpsubq）里，若比较的某一侧是**紧邻在 Cmp 之前**
    // 的 Load 步骤（coef==1 的连续 4-lane 装载）且该装载结果在体块里只有这一个
    // 使用点，就把装载折进 vpcmpeqq 的 rm 内存操作数（AVX2 的 VEX 内存源不要求
    // 对齐）：每 4 元素省 1 条 vmovupd。只做「紧邻」是因为其它顺序下折叠会把
    // 装载移到中间步骤之后（体块可能有写）→ 可能改变读值；Ne / 未融合序列保持
    // 原样。判据只有 IR 使用关系 + 步骤相邻，无基准名/形状特判。
    if (vect_avx2_red_unroll_on() && in_xmm_pool(c.seq1)) {
        for (size_t i = 2; i < steps.size(); ++i) {
            Avx2Step& rr = steps[i];
            if (rr.kind != Avx2Step::Red || !rr.fused_cmp || rr.has_mem) continue;
            const Avx2Step& cs = steps[i - 1];
            Avx2Step& ld = steps[i - 2];
            if (cs.kind != Avx2Step::Cmp || !cs.skip) continue;
            if (ld.kind != Avx2Step::Load || ld.skip || ld.coef != 1) continue;
            if (cs.a == cs.b) continue;              // 两侧同源：没有寄存器侧可留
            if (ld.vdst == kNoReg || (ld.dst != cs.a && ld.dst != cs.b)) continue;
            int uses = 0;
            for (const Inst& in : *c.body) {
                if (in.a == ld.vdst) ++uses;
                if (in.b == ld.vdst) ++uses;
                if (in.c == ld.vdst) ++uses;
                for (VReg ar : in.args) if (ar == ld.vdst) ++uses;
            }
            if (uses != 1) continue;                 // 还有别的使用点：不折
            // 关键：装载的寄存器在本段步骤里只能被这一个比较读（Cmp 与融合后的
            // Red 是同一个比较）。多个 vreg 可能因装载 CSE 共用同一寄存器
            //（如 `if xs[i]==1: k+=1` 与 `s+=xs[i]` 共用一次装载），此时该寄存
            // 器的活跃区间延到后面步骤，折叠会丢读 → 必须整段扫描读点。
            bool reg_busy = false;
            for (size_t si = 0; si < steps.size() && !reg_busy; ++si) {
                if (si == i - 2 || si == i - 1 || si == i) continue;
                const Avx2Step& o = steps[si];
                reg_busy = (o.a == ld.dst || o.b == ld.dst || o.src == ld.dst ||
                            o.expr == ld.dst);
            }
            if (reg_busy) continue;
            ld.skip = true;
            rr.has_mem = true;
            rr.mem_repl_a = (ld.dst == cs.a);
            rr.mbase = ld.base;
            rr.moff = ld.off;
        }
    }
    if (need_div && !in_xmm_pool(c.seq1)) return false;
    // 归纳变量 4-lane 物化：借用任一序列/gather/水平求和 scratch 拼高 128 位
    //（物化在循环体最前面原子完成，之后 scratch 才被各自的步骤复用）。
    MReg jscr = kMRegNone;
    if (need_j) {
        if (!c.has_j || !in_xmm_pool(c.jvec)) return false;
        for (MReg cand : {c.seq1, c.gscr, c.hscr})
            if (cand != c.jvec && in_xmm_pool(cand)) { jscr = cand; break; }
        if (jscr == kMRegNone) return false;      // 没有 scratch → 交给 2-lane
    }
    // 累加器折回 2 lane 要一个 xmm scratch（SSE2 出口的水平求和 scratch，
    // 分配在 IACC 之后，保证互不冲突）。
    if (!iaccs.empty() && !in_xmm_pool(c.hscr)) return false;

    // 不变量广播清单：4-lane 体里所有不变量都要 ymm 副本（SSE2 前奏已经把值
    // 铺在 xmm 低 64 位，vpbroadcastq 直接铺满 4 lane）。
    std::vector<MReg> bcast;
    for (VReg v : *c.uniq_inv) {
        auto it = c.inv_reg->find(v);
        if (it == c.inv_reg->end() || !in_xmm_pool(it->second)) return false;
        bcast.push_back(it->second);
    }
    // 跨步计数器推进量：一条 4-lane 迭代消费 4 个 lane × coef 个元素 × 8 字节。
    std::vector<std::pair<MReg, int64_t>> ksteps;
    for (int64_t co : *c.kcoefs) {
        auto it = c.kreg->find(co);
        if (it == c.kreg->end() || !gpr_scratch_ok(it->second)) return false;
        ksteps.emplace_back(it->second, co * 32);
    }

    // R13：4-lane 整数归约的多累加器展开（PYADAMAS_AVX2_RED_UNROLL，默认开）。
    //
    // 每轮 4 元素里固定的 4 条循环尾（j+=4 / lea j+3 / cmp / jl）在 U 组展开后
    // 由 U 组元素分摊；每组体只多一条「并回累加器」的代价（出口一次）。
    // 判据（IR 结构 + 寄存器可用性，无基准名/形状特判）：
    //   1) 至少一个 int 归约（纯 map 循环不在本轮范围，收益模型不同）；
    //   2) 归纳变量不参与算术（need_j==false）：展开后每组要物化 [j+4g..]；
    //   3) 所有 Load / MapStore 的 coef==1（跨步装载的 k 计数器按组不同，不做）；
    //   4) 空闲 xmm 池够 (U-1)×归约数 个额外累加器：U=4 优先、否则 2、否则不展开。
    //      「空闲」= planner 的 xmm free list 里、且不在本段任何步骤/scratch/
    //      广播/累加器里出现（后者防临时寄存器的死值被复用）。
    // 额外累加器初始全 0；出口先 vpaddq 并回 IACC 再走原折回序列。逐 lane 加法
    // 模 2^64（Z/2^64 交换群）→ 与标量/原 4-lane 逐位一致，任意 int64 值域安全。
    int unroll_groups = 1;
    std::vector<std::vector<MReg>> group_acc;   // [组][归约下标]（组 0 = IACC）
    std::vector<MReg> extra_accs;
    if (vect_avx2_red_unroll_on() && !iaccs.empty() && !need_j && c.xmm_pool != nullptr) {
        bool coef1_ok = true;
        for (const Avx2Step& s : steps)
            if (!s.skip && (s.kind == Avx2Step::Load || s.kind == Avx2Step::Store) &&
                s.coef != 1)
                coef1_ok = false;
        if (coef1_ok) {
            std::vector<int> used;
            auto mark = [&](MReg r) {
                if (in_xmm_pool(r)) used.push_back(static_cast<int>(r));
            };
            for (const Avx2Step& s : steps) {
                mark(s.dst); mark(s.a); mark(s.b); mark(s.src); mark(s.expr);
            }
            for (MReg r : bcast) mark(r);
            for (MReg r : iaccs) mark(r);
            mark(c.hscr); mark(c.gscr); mark(c.seq1); mark(c.seq2); mark(c.jvec);
            std::vector<MReg> free_regs;
            for (MReg r : *c.xmm_pool) {
                if (!in_xmm_pool(r)) continue;
                if (std::find(used.begin(), used.end(), static_cast<int>(r)) != used.end())
                    continue;
                free_regs.push_back(r);
            }
            const size_t nred = iaccs.size();
            if (free_regs.size() >= 3 * nred) unroll_groups = 4;
            else if (free_regs.size() >= nred) unroll_groups = 2;
            if (unroll_groups > 1) {
                group_acc.assign(static_cast<size_t>(unroll_groups),
                                 std::vector<MReg>(nred, kMRegNone));
                for (size_t i = 0; i < nred; ++i) group_acc[0][i] = iaccs[i];
                for (int g = 1; g < unroll_groups; ++g)
                    for (size_t i = 0; i < nred; ++i) {
                        const MReg r = free_regs[extra_accs.size()];
                        extra_accs.push_back(r);
                        group_acc[static_cast<size_t>(g)][i] = r;
                    }
            }
        }
    }

    // ── 2) 发射：运行时派发 + 4-lane 循环 ────────────────────────────────
    const std::string vexit_lbl = fresh_label("vectexit");
    const std::string v4 = fresh_label("vect4");
    // R13：多累加器展开的两个新标签（unroll==1 时不创建，保证 =0 逐字节回退）。
    std::string v4u;
    std::string vfold;
    if (unroll_groups > 1) {
        v4u = fresh_label("vect4u");
        vfold = fresh_label("vectfold");
    }
    *vexit = vexit_lbl;
    if (std::getenv("PYADAMAS_VECT_DBG"))
        std::fprintf(stderr, "[vect] avx2 4-lane (steps=%zu reds=%zu inv=%zu)\n",
                     steps.size(), iaccs.size(), bcast.size());
    comment("VECT AVX2 4-lane: int map/reduction, 运行时派发 pa_cpu_avx2");
    // 派发：pa_cpu_avx2 由运行时构造函数写好（0 = 无 AVX2 / 未初始化）。
    line("cmpl $0, pa_cpu_avx2(%rip)");
    emit_jmp(MOp::kJe, *c.vec);
    // 不足 4 个元素 → 交给 2-lane 循环（它自带 j+1<n 入口守卫）。
    emit2(MOp::kLeaq, op_mem(c.jreg, 3), kRax);
    emit2(MOp::kCmpq, c.n_op, kRax);
    emit_jmp(MOp::kJge, *c.vec);
    for (MReg r : bcast) line("vpbroadcastq " + xr(r) + ", " + yr(r));
    if (!iaccs.empty()) {
        // 低 128 位 = [槽前值, 0]（SSE2 前奏的 movq 已保证），高 128 位补 0：
        // 累加初值只能加一次，不能广播成 4 份。
        line("vpxor " + xr(c.hscr) + ", " + xr(c.hscr) + ", " + xr(c.hscr));
        for (MReg r : iaccs)
            line("vinserti128 $1, " + xr(c.hscr) + ", " + yr(r) + ", " + yr(r));
    }
    // R13：体块发射一次 —— lane_off 是 4-lane 组偏移（只作用于连续访存的下标），
    // group 是累加器组（只作用于 Red 步骤落到的累加器；组 0 = IACC）。
    // unroll_groups==1 时两者恒为 0，发射文本与 R12 逐字节相同。
    auto emit_group = [&](int lane_off, int group) {
    bool j_built = false;
    for (const Avx2Step& s : steps) {
        if (s.skip) continue;                  // 已融合进相邻 Red 的 Cmp
        // P5b：归纳变量物化 —— 首个使用点（每轮迭代一次）拼 [j, j+1, j+2, j+3]。
        // 低 128 位用 vmovq/vpinsrq 从 JREG 直接拼进 xmm(jvec)，高 128 位拼到
        // jscr 再 vinserti128 插入。j 是任意 i64（含负数），与 2-lane 路径
        // 逐 lane 同值；这里没有任何值域假设。
        if (need_j && !j_built &&
            (s.a == c.jvec || s.b == c.jvec || s.src == c.jvec || s.expr == c.jvec)) {
            emit2(MOp::kLeaq, op_mem(c.jreg, 0), kRax);
            line("vmovq %rax, " + xr(c.jvec));
            emit2(MOp::kLeaq, op_mem(c.jreg, 1), kRax);
            line("vpinsrq $1, %rax, " + xr(c.jvec) + ", " + xr(c.jvec));
            emit2(MOp::kLeaq, op_mem(c.jreg, 2), kRax);
            line("vmovq %rax, " + xr(jscr));
            emit2(MOp::kLeaq, op_mem(c.jreg, 3), kRax);
            line("vpinsrq $1, %rax, " + xr(jscr) + ", " + xr(jscr));
            line("vinserti128 $1, " + xr(jscr) + ", " + yr(c.jvec) + ", " + yr(c.jvec));
            j_built = true;
        }
        switch (s.kind) {
            case Avx2Step::Load:
                if (s.coef == 1) {
                    // 4 个相邻 i64 = 32 字节，一条 32 字节装载。
                    line("vmovupd " + mem_op((s.off + lane_off) * 8, s.base, c.jreg, 8) +
                         ", " + yr(s.dst));
                } else {
                    // 跨步装载：逐 lane 64 位装载 + vpinsrq 打包（无 gather 指令；
                    // 下标已由守卫证完 coef*(n-1)+inv+off < len，4 个都越不了界）。
                    line("vmovq " + mem_op(s.off * 8, s.base, s.k, 1) + ", " + xr(s.dst));
                    line("vpinsrq $1, " + mem_op((s.off + s.coef) * 8, s.base, s.k, 1) + ", " +
                         xr(s.dst) + ", " + xr(s.dst));
                    line("vmovq " + mem_op((s.off + 2 * s.coef) * 8, s.base, s.k, 1) + ", " +
                         xr(c.gscr));
                    line("vpinsrq $1, " + mem_op((s.off + 3 * s.coef) * 8, s.base, s.k, 1) + ", " +
                         xr(c.gscr) + ", " + xr(c.gscr));
                    line("vinserti128 $1, " + xr(c.gscr) + ", " + yr(s.dst) + ", " + yr(s.dst));
                }
                break;
            case Avx2Step::Add:
            case Avx2Step::Sub:
                // 三操作数 VEX：目标可以和源同寄存器，和 SSE2 的 movapd 拷贝等价。
                line(std::string(s.kind == Avx2Step::Add ? "vpaddq " : "vpsubq ") + yr(s.b) +
                     ", " + yr(s.a) + ", " + yr(s.dst));
                break;
            case Avx2Step::Mul: {
                // 全 i64 乘重建（与 SSE2 的 pmuludq 序列同一推导，4 个 lane 各自
                // 成立）：a*b mod 2^64 = a_lo*b_lo + ((a_lo*b_hi + a_hi*b_lo) mod
                // 2^32) << 32。vpsrlq/vpmuludq/vpaddq 都是逐 64 位 lane，模 2^64
                // 与标量 imulq 低 64 位逐位一致，任意 i64 无需值域守卫。
                line("vmovdqa " + yr(s.b) + ", " + yr(c.seq1));
                line("vpsrlq $32, " + yr(c.seq1) + ", " + yr(c.seq1));       // b_hi
                line("vpmuludq " + yr(s.a) + ", " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vmovdqa " + yr(s.a) + ", " + yr(c.seq2));
                line("vpsrlq $32, " + yr(c.seq2) + ", " + yr(c.seq2));       // a_hi
                line("vpmuludq " + yr(s.b) + ", " + yr(c.seq2) + ", " + yr(c.seq2));
                line("vpaddq " + yr(c.seq2) + ", " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vpsllq $32, " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vpmuludq " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                line("vpaddq " + yr(c.seq1) + ", " + yr(s.dst) + ", " + yr(s.dst));
                break;
            }
            case Avx2Step::Div: {
                // floor(x / 2^m)：AVX2 同样没有 64 位 lane 的算术右移（vpsraq
                // 要 AVX-512），按 2 的补码恒等式合成（推导见 codegen_vect_intdiv.cpp）：
                //   x >>a m == (x >>u m) | (mask & ~((1<<(64-m)) - 1))
                //   mask    = 每 lane 符号掩码（x >= 0 时 0，x < 0 时全 1）
                // 四/五条都是逐 64 位 lane 的运算，任意 i64（含 INT64_MIN）成立。
                if (s.sh == 0) {                         // x // 1 == x
                    line("vmovdqa " + yr(s.a) + ", " + yr(s.dst));
                    break;
                }
                // 符号掩码：vpsrad $31（每 dword 符号）→ vpshufd 0xF5（每 64 位
                // lane 取高 dword 掩码，复制满整 lane）。不能用「psrlq $63 再
                // psllq」，那只置 1 位而不是高 m 位。
                line("vpsrad $31, " + yr(s.a) + ", " + yr(c.seq1));
                line("vpshufd $245, " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vpsllq $" + std::to_string(64 - s.sh) + ", " + yr(c.seq1) + ", " +
                     yr(c.seq1));
                line("vpsrlq $" + std::to_string(s.sh) + ", " + yr(s.a) + ", " + yr(s.dst));
                line("vpor " + yr(c.seq1) + ", " + yr(s.dst) + ", " + yr(s.dst));
                break;
            }
            case Avx2Step::Mod:
                // x % 2^m == x & (2^m-1)：左移丢高位、再逻辑右移回来（低 m 位
                // 就是补码余数，负数同样成立）；x % 1 == 0。
                if (s.sh == 0) {
                    line("vpxor " + yr(s.dst) + ", " + yr(s.dst) + ", " + yr(s.dst));
                    break;
                }
                line("vpsllq $" + std::to_string(64 - s.sh) + ", " + yr(s.a) + ", " + yr(s.dst));
                line("vpsrlq $" + std::to_string(64 - s.sh) + ", " + yr(s.dst) + ", " + yr(s.dst));
                break;
            case Avx2Step::Cmp:
                // 每 64 位 lane 的整数 Eq/Ne → 0/1（与标量 sete/setne 一致）：
                // vpcmpeqq 逐 lane 出全 1/全 0；逻辑右移 63 得 0/1；Ne 再与
                // 全 1 掩码异或取反。vpcmpeqq 是 AVX2（VEX.256）指令。
                line("vpcmpeqq " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                if (s.cop == CmpKind::Ne) {
                    line("vpcmpeqd " + yr(c.seq1) + ", " + yr(c.seq1) + ", " + yr(c.seq1));
                    line("vpxor " + yr(c.seq1) + ", " + yr(s.dst) + ", " + yr(s.dst));
                }
                line("vpsrlq $63, " + yr(s.dst) + ", " + yr(s.dst));
                break;
            case Avx2Step::Store:
                line("vmovupd " + yr(s.src) + ", " +
                     mem_op((s.off + lane_off) * 8, s.base, c.jreg, 8));
                break;
            case Avx2Step::Red:
                {
                    // 组 0 用 planner 分配的 IACC；展开组用额外累加器（初始全 0）。
                    MReg acc = s.src;
                    if (group > 0) {
                        for (size_t ai = 0; ai < iaccs.size(); ++ai)
                            if (iaccs[ai] == s.src)
                                acc = group_acc[static_cast<size_t>(group)][ai];
                    }
                    if (s.fused_cmp) {
                        // Eq 谓词归约融合：掩码（全 1 = 相等）直接 vpsubq 从累加器
                        // 减掉 → 每个相等元素 +1；模 2^64 与先转 0/1 再 paddq 同值。
                        // R13 装载折叠：比较的内存侧直接作 vpcmpeqq 的 rm 操作数。
                        if (s.has_mem) {
                            const MReg other = s.mem_repl_a ? s.b : s.a;
                            line("vpcmpeqq " +
                                 mem_op((s.moff + lane_off) * 8, s.mbase, c.jreg, 8) +
                                 ", " + yr(other) + ", " + yr(c.seq1));
                        } else {
                            line("vpcmpeqq " + yr(s.b) + ", " + yr(s.a) + ", " +
                                 yr(c.seq1));
                        }
                        line("vpsubq " + yr(c.seq1) + ", " + yr(acc) + ", " +
                             yr(acc));
                        break;
                    }
                    // paddq 模 2^64 精确（加法结合律/交换律成立）→ 与标量逐位一致。
                    line("vpaddq " + yr(s.expr) + ", " + yr(acc) + ", " + yr(acc));
                }
                break;
        }
    }
    };

    // ── R13：多累加器展开的 U 组体（unroll_groups==1 时整段不发射）────────
    if (unroll_groups > 1) {
        // 入口守卫：j+4U-1 < n（不足一组展开 → 直接进 4-lane 循环；上面的派发
        // 守卫已证 j+3<n，4-lane 循环入口安全）。
        emit2(MOp::kLeaq, op_mem(c.jreg, 4 * unroll_groups - 1), kRax);
        emit2(MOp::kCmpq, c.n_op, kRax);
        emit_jmp(MOp::kJge, v4);
        // 额外累加器初始**全** 0（低 128 也必须是 0；IACC 的低 128 是槽前值）。
        for (MReg r : extra_accs) line("vpxor " + xr(r) + ", " + xr(r) + ", " + xr(r));
        label(v4u);
        for (int g = 0; g < unroll_groups; ++g) emit_group(4 * g, g);
        emit_imm(MOp::kAddq, 4 * unroll_groups, c.jreg);   // j += 4U
        if (c.j_stack) emit2(MOp::kMovq, c.jreg, c.jloc);
        emit2(MOp::kLeaq, op_mem(c.jreg, 4 * unroll_groups - 1), kRax);
        emit2(MOp::kCmpq, c.n_op, kRax);
        emit_jmp(MOp::kJl, v4u);
        // 并回：各组累加器 vpaddq 进 IACC（逐 lane 模 2^64 精确，与累加顺序无关），
        // 然后看 4-lane 循环是否还够一轮；不够直接去出口折回。
        for (size_t ai = 0; ai < iaccs.size(); ++ai)
            for (int g = 1; g < unroll_groups; ++g)
                line("vpaddq " + yr(group_acc[static_cast<size_t>(g)][ai]) + ", " +
                     yr(iaccs[ai]) + ", " + yr(iaccs[ai]));
        emit2(MOp::kLeaq, op_mem(c.jreg, 3), kRax);
        emit2(MOp::kCmpq, c.n_op, kRax);
        emit_jmp(MOp::kJge, vfold);
    }
    label(v4);
    emit_group(0, 0);
    // 跨步计数器每轮 += coef*32（4 个 lane，每 lane 跨 coef 个元素）。
    for (const auto& [reg, amt] : ksteps) emit_imm(MOp::kAddq, amt, reg);
    emit_imm(MOp::kAddq, 4, c.jreg);                    // j += 4
    if (c.j_stack) emit2(MOp::kMovq, c.jreg, c.jloc);   // while 形状：j 写回槽
    emit2(MOp::kLeaq, op_mem(c.jreg, 3), kRax);         // j+3 < n ?
    emit2(MOp::kCmpq, c.n_op, kRax);
    emit_jmp(MOp::kJl, v4);
    if (unroll_groups > 1) label(vfold);
    // 折回 2 lane：低 128 = [l0+l2, l1+l3]，高 128 由 vextracti128 取出后并入。
    // 出口的 SSE2 水平求和算 lo+hi = 前值 + l0+l1+l2+l3（模 2^64 精确）。
    for (MReg r : iaccs) {
        line("vextracti128 $1, " + yr(r) + ", " + xr(c.hscr));
        line("vpaddq " + xr(c.hscr) + ", " + xr(r) + ", " + xr(r));
    }
    // 离开 AVX2 段前清 YMM 高位：后面是 legacy SSE（水平求和/标量尾）。
    line("vzeroupper");
    emit_jmp(MOp::kJmp, *vexit);
    return true;
}

// ── R12：不变量步长（q += p）形状的 4-lane 跨步散射写 ──────────────────────
//
// 形状（stride_loop_check 已在规划期证完）：体块恰好一条「跨步下标写」
// xs[q] = v，q 是归纳变量、每轮 q += p（p 是循环不变 int 槽）。2-lane 侧发的是
// 「lane0 = movq $imm,(base,q,8) / lane1 = movq $imm,(base,q+p,8) / q += 2p」，
// 每 2 个元素 6 条 = 3.0 条/元素。
//
// 4-lane：lane 下标是 q、q+p、q+2p、q+3p。把 J1REG（= q+p）复用成全下标
// J3 = q+3p，再算三个「负基址」base-8p / base-16p / base-24p：
//     (base-24p) + (q+3p)*8 = base + q*8        （lane 0）
//     (base-16p) + (q+3p)*8 = base + (q+p)*8    （lane 1）
//     (base- 8p) + (q+3p)*8 = base + (q+2p)*8   （lane 2）
//      base      + (q+3p)*8 = base + (q+3p)*8   （lane 3）
// 每轮 4 条 movq $imm + lea(J3 += 4p) + cmp + jl = 7 条 / 4 个元素 = 1.75 条/元素，
// 比 2-lane 的 3.0 条/元素省 1.25 条/元素。
//
// 为什么不做 pa_cpu_avx2 运行时派发：本段一条 VEX 指令都不发（全是标量 store
// 与 GPR 算术），在任何 x86-64 上都安全，所以直接进入。写出的值必须是编译期
// int32 常量（判据与 PYADAMAS_VECT_IMMSTORE 同源）；其余写值形态返回 false，
// 整段留给 SSE2（零字节发射）。
//
// 安全性：入口条件 q+3p < n（且无符号溢出）保证 4 个下标都在 [0,n)；仿射守卫
// 已证 [0,n) 在 list 范围内；p>=1 由 stride_loop_prologue 证完。退出时 q 从
// J3 反算（q = J3-3p）写回 j 的 home，余下 0..3 个元素交标量尾（语义原样）。
bool AsmGen::vect_avx2_scatter_emit(const VAvx2Ctx& c, std::string* vexit) {
    if (vexit == nullptr || !c.has_stride || !vect_avx2_scatter_on()) return false;
    if (c.body == nullptr || c.role == nullptr || c.acc == nullptr || c.acc_at == nullptr ||
        c.bases == nullptr || c.kcoefs == nullptr || c.kreg == nullptr || c.vec == nullptr)
        return false;
    if (!c.int_ok) return false;
    if (!gpr_scratch_ok(c.jreg) || c.jreg == kRax) return false;
    if (!gpr_scratch_ok(c.j1) || c.j1 == kRax || c.j1 == c.jreg) return false;
    if (!gpr_scratch_ok(c.s2) || c.s2 == kRax || c.s2 == c.jreg || c.s2 == c.j1) return false;
    if (c.stride_slot < 0) return false;
    // 跨步形状没有 coef>1 的访问（下标就是归纳变量本身），kcoef 必须是空的。
    if (!c.kcoefs->empty()) return false;

    // ── 1) 计划（dry-run）：只接受「一条跨步下标写 + imm32 常量写值」──────
    const VAccess* sa = nullptr;
    int64_t imm_val = 0;
    for (size_t i = 0; i < c.body->size(); ++i) {
        const VRole r = (*c.role)[i];
        if (r == VRole::Skip) continue;
        if (r != VRole::MapStore) return false;   // 归约/装载/累加写：留给 SSE2
        if (sa != nullptr) return false;
        const Inst& in = (*c.body)[i];
        const int at = (*c.acc_at)[i];
        if (at < 0 || static_cast<size_t>(at) >= c.acc->size()) return false;
        const VAccess& a = (*c.acc)[static_cast<size_t>(at)];
        if (a.coef != 1 || a.inv != kNoReg) return false;   // 真实下标必须恰是 q
        if (a.off < 0 || a.off > kAffMaxOff) return false;
        if (a.bidx < 0 || static_cast<size_t>(a.bidx) >= c.bases->size()) return false;
        const Inst* cd = simd_def(in.c);
        if (cd == nullptr || cd->op != IrOp::ConstInt) return false;
        if (cd->imm < INT32_MIN || cd->imm > INT32_MAX) return false;
        imm_val = cd->imm;
        sa = &a;
    }
    if (sa == nullptr) return false;
    const MReg base = (*c.bases)[static_cast<size_t>(sa->bidx)].reg;
    if (!gpr_scratch_ok(base)) return false;
    // 三个负基址寄存器：不能撞上 base / jreg / j1 / s2 / kreg / 彼此。
    // R13 起的 4 组展开再借 2 个：JT（下一组 lane3 下标）与 lim（展开上界）。
    MReg extra[5] = {kMRegNone, kMRegNone, kMRegNone, kMRegNone, kMRegNone};
    int ne = 0;
    auto try_take = [&](MReg r) {
        if (ne >= 5 || r == kMRegNone || r == kRax) return;
        if (r == c.jreg || r == c.j1 || r == c.s2 || r == base) return;
        for (const auto& kv : *c.kreg)
            if (kv.second == r) return;
        for (int k2 = 0; k2 < ne; ++k2)
            if (extra[k2] == r) return;
        extra[ne++] = r;
    };
    // r8-r11 是否被本函数「跨块 vreg 提升」占用（整函数独占；块内临时值都在
    // 向量代码之后才定义，不受影响）。判据与 xmm_high_free 同口径。
    auto gpr_free = [&](MReg r) {
        if (r < kR8 || r > kR11) return false;
        for (const MOperand& loc : ra_.slot_reg)
            if (loc.kind == MOperandKind::Reg && loc.reg == r) return false;
        for (size_t v = 0; v < vreg_reg_.size(); ++v) {
            if (v >= cross_block_.size() || !cross_block_[v]) continue;
            const MOperand& loc = vreg_reg_[v];
            if (loc.kind == MOperandKind::Reg && loc.reg == r) return false;
        }
        return true;
    };
    // rsi：2-lane 侧只有 j 落在栈上时才是 JREG；否则 4-lane 段可以自由使用
    //（它不在 callee 槽池里，也不可能被跨块 vreg 提升占用）。
    if (c.jreg != kRsi) try_take(kRsi);
    for (MReg r : {kR8, kR9, kR10, kR11})
        if (gpr_free(r)) try_take(r);
    if (ne < 3) return false;
    // R13：4 组展开（PYADAMAS_AVX2_SCATTER_UNROLL，默认开）要 5 个 scratch：
    // 3 个负基址 + JT（组间 lane3 下标临时）+ lim（预计算上界 n-12p）。
    const bool unroll4 = vect_avx2_scatter_unroll_on() && ne >= 5;
    const MReg jt = unroll4 ? extra[3] : kMRegNone;
    const MReg lim = unroll4 ? extra[4] : kMRegNone;

    // ── 2) 发射 ──────────────────────────────────────────────────────────
    auto gr = [](MReg r) { return std::string(mreg_name(r)); };
    const std::string vexit_lbl = fresh_label("vectexit");
    const std::string v4 = fresh_label("vect4s");
    std::string v16;
    std::string vdone;
    if (unroll4) {
        v16 = fresh_label("vect16s");
        vdone = fresh_label("vectdone");
    }
    *vexit = vexit_lbl;
    if (std::getenv("PYADAMAS_VECT_DBG"))
        std::fprintf(stderr, "[vect] avx2 4-lane scatter (stride store imm=%lld)\n",
                     static_cast<long long>(imm_val));
    comment("VECT AVX2 4-lane scatter: stride store (imm32), 4x movq, no VEX");
    // 入口：4 个 lane 都必须 < n ⇔ q+3p < n（p>=1，下标单调）。q+3p = J1+2p；
    // 结果为负 = 溢出 → 2-lane（与 stride prologue 的 js 判据同口径）。
    emit2(MOp::kLeaq, op_mem(c.j1, c.s2, 1), kRax);
    emit2(MOp::kTestq, kRax, kRax);
    emit_jmp(MOp::kJs, *c.vec);
    emit2(MOp::kCmpq, c.n_op, kRax);
    emit_jmp(MOp::kJge, *c.vec);
    // 一组 4 个 lane 的散射写（lane 下标 = J3，4 条列基址 = base-0..3p）。
    auto emit4 = [&](MReg idx) {
        emit2(MOp::kMovq, op_imm(imm_val), op_mem(base, idx, 8, sa->off * 8));
        emit2(MOp::kMovq, op_imm(imm_val), op_mem(extra[0], idx, 8, sa->off * 8));
        emit2(MOp::kMovq, op_imm(imm_val), op_mem(extra[1], idx, 8, sa->off * 8));
        emit2(MOp::kMovq, op_imm(imm_val), op_mem(extra[2], idx, 8, sa->off * 8));
    };
    if (unroll4) {
        // R13：4 组展开 —— 每轮 16 个元素。组 0 用 J3；组 1..3 用 JT = J3+4p /
        // +8p / +12p（rax = 4p 推进量）；循环条件用预计算上界 lim = n-12p，
        // 每 16 元素 = 16 store + 3 lea(JT) + 1 lea(推进) + cmp + jl = 22 条
        // （4-lane 原版 28 条 / 16 元素），即 1.375 条/元素。
        // 12p / lim 的算术与既有 8p / 3p / q+3p 同一内存上界假设（链表长度受
        // 地址空间限制，不可能接近 2^63/12），不额外做溢出分支。
        emit2(MOp::kMovq, kRax, c.j1);                     // J3 = q+3p
        line("leaq 0(," + gr(c.s2) + ",4), " + gr(jt));    // JT = 8p（临时）
        line("negq " + gr(jt));                            // JT = -8p
        line("leaq (" + gr(base) + "," + gr(jt) + "), " + gr(extra[0]));
        line("leaq (" + gr(extra[0]) + "," + gr(jt) + "), " + gr(extra[1]));
        line("leaq (" + gr(extra[1]) + "," + gr(jt) + "), " + gr(extra[2]));
        line("leaq 0(," + gr(c.s2) + ",2), " + gr(kRax)); // rax = 4p（推进量）
        line("leaq (" + gr(kRax) + "," + gr(kRax) + ",2), " + gr(jt));  // JT = 12p
        emit2(MOp::kMovq, c.n_op, lim);
        emit2(MOp::kSubq, jt, lim);                        // lim = n - 12p
        emit2(MOp::kCmpq, mreg_operand(lim), c.j1);
        emit_jmp(MOp::kJge, v4);                           // 不足 16 → 4-lane 循环
        label(v16);
        emit4(c.j1);
        line("leaq (" + gr(c.j1) + "," + gr(kRax) + "), " + gr(jt));       // +4p
        emit4(jt);
        line("leaq (" + gr(c.j1) + "," + gr(kRax) + ",2), " + gr(jt));    // +8p
        emit4(jt);
        line("leaq (" + gr(jt) + "," + gr(kRax) + "), " + gr(jt));       // +12p
        emit4(jt);
        line("leaq (" + gr(c.j1) + "," + gr(kRax) + ",4), " + gr(c.j1));  // J3 += 16p
        emit2(MOp::kCmpq, mreg_operand(lim), c.j1);
        emit_jmp(MOp::kJl, v16);
        // 展开循环退出后，J3 已是 q_next+3p，与原 4-lane 循环的入口判据同义；
        // 还够一轮就落进 4-lane 循环吃 4~15 个元素余数，否则直接去出口。
        emit2(MOp::kCmpq, c.n_op, c.j1);
        emit_jmp(MOp::kJge, vdone);
        label(v4);
        emit4(c.j1);
        line("leaq (" + gr(c.j1) + "," + gr(c.s2) + ",2), " + gr(c.j1));   // J3 += 4p
        emit2(MOp::kCmpq, c.n_op, c.j1);
        emit_jmp(MOp::kJl, v4);
        label(vdone);
    } else {
        // 三个负基址 + 全下标 J3 = q+3p：8p = 4*(2p)。
        line("leaq 0(," + gr(c.s2) + ",4), " + gr(c.j1));      // j1 = 8p
        line("negq " + gr(c.j1));                              // j1 = -8p
        line("leaq (" + gr(base) + "," + gr(c.j1) + "), " + gr(extra[0]));
        line("leaq (" + gr(extra[0]) + "," + gr(c.j1) + "), " + gr(extra[1]));
        line("leaq (" + gr(extra[1]) + "," + gr(c.j1) + "), " + gr(extra[2]));
        emit2(MOp::kMovq, kRax, c.j1);                         // J3 = q+3p
        label(v4);
        emit4(c.j1);
        line("leaq (" + gr(c.j1) + "," + gr(c.s2) + ",2), " + gr(c.j1));   // J3 += 4p
        emit2(MOp::kCmpq, c.n_op, c.j1);
        emit_jmp(MOp::kJl, v4);
    }
    // 出口：q = J3 - 3p（3p = 2p + p），写回 j 的 home（寄存器或栈槽），
    // 余下 0..3 个元素由标量尾按原语义逐个处理。
    emit2(MOp::kMovq, slot_mop(c.stride_slot), kRax);
    emit2(MOp::kLeaq, op_mem(kRax, kRax, 2), kRax);        // 3p
    emit2(MOp::kSubq, kRax, c.j1);                         // q
    if (c.j_stack) emit2(MOp::kMovq, c.j1, c.jloc);
    else emit2(MOp::kMovq, c.j1, c.jreg);
    emit_jmp(MOp::kJmp, vexit_lbl);
    return true;
}

// ── R18：AVX2 4-lane 浮点 map / 保序浮点归约（PYADAMAS_AVX2F，默认开）────────
//
// 与 vect_avx2_emit 同一套「计划 → 运行时派发 → 4-lane 循环」框架，区别：
//   * 只接**浮点**体块（int_ok==false）：整数体块由 vect_avx2_emit 的整数
//     路径处理（优先），这里不抢；
//   * 浮点归约保持**保序**语义：表达式按 4 lane 并行算，累加仍按 lane 0..3
//     顺序逐条 addsd/subsd 进标量累加器（r.XT），与标量/SSE2 2-lane 逐位一致；
//   * 浮点累加器本身就是标量 xmm（与 SSE2 出口共用），出口不需要水平求和，
//     只需 vzeroupper 后跳出口，余 0..3 个元素交标量尾按原语义处理。
//
// 判据全部是 IR 结构（VRole/VAccess/类型/使用关系），没有基准名或循环形状
// 特判。寄存器沿用 2-lane 的分配结果（ymmN 与 xmmN 是同一物理寄存器），
// 发射前 dry-run 完：任何一条证不出来就返回 false、零字节。
bool AsmGen::vect_avx2f_emit(const VAvx2Ctx& c, std::string* vexit) {
    if (vexit == nullptr || !avx2_compile_on() || !vect_avx2f_on()) return false;
    if (c.int_ok || c.fastfloat || c.has_stride) return false;
    if (c.body == nullptr || c.role == nullptr || c.acc == nullptr ||
        c.acc_at == nullptr || c.bases == nullptr || c.reds == nullptr ||
        c.xmm_of == nullptr || c.uniq_inv == nullptr || c.inv_reg == nullptr ||
        c.kcoefs == nullptr || c.kreg == nullptr || c.vec == nullptr ||
        c.resolve == nullptr)
        return false;
    if (!gpr_scratch_ok(c.jreg) || c.jreg == kRax) return false;
    // 4-lane 只做连续下标（coef==1）；跨步装载/散射写留给 SSE2。
    for (int64_t co : *c.kcoefs)
        if (co != 1) return false;
    if (c.has_j && (!in_xmm_pool(c.jvec) || c.jvec == c.seq1 || c.jvec == c.seq2))
        return false;

    struct FStep {
        enum Kind : uint8_t { Load, IAdd, ISub, IMul, IDiv, IMod, Conv,
                              FAdd, FSub, FMul, FDiv, Store, Red } kind = Load;
        MReg dst = kMRegNone, a = kMRegNone, b = kMRegNone;
        MReg src = kMRegNone, expr = kMRegNone, base = kMRegNone;
        int64_t off = 0;
        int sh = 0;
        bool fast = false;     // IMul/IDiv/IMod/Conv 的 intfast 单指令快路径
        bool is_sub = false;   // Red 的减号形态（s = s - e）
    };
    std::vector<FStep> steps;
    std::vector<MReg> raccs;              // 浮点归约累加器（沿用的 XT）
    bool need_seq1 = false, need_seq2 = false, need_two32 = false;
    bool need_scratch = false;            // 归约 lane 抽取 / Convert 打包
    for (size_t i = 0; i < c.body->size(); ++i) {
        const Inst& in = (*c.body)[i];
        const int at = (*c.acc_at)[i];
        FStep s;
        switch ((*c.role)[i]) {
            case VRole::Skip:
                continue;
            case VRole::Load: {
                if (at < 0 || static_cast<size_t>(at) >= c.acc->size()) return false;
                const VAccess& a = (*c.acc)[static_cast<size_t>(at)];
                if (a.coef != 1 || a.off < 0 || a.off > kAffMaxOff) return false;
                if (a.bidx < 0 || static_cast<size_t>(a.bidx) >= c.bases->size())
                    return false;
                TypePtr t = ty_of(in.dst);
                if (!t || t->kind != TyKind::Float) return false;  // int 装载留给 SSE2
                s.kind = FStep::Load;
                s.base = (*c.bases)[static_cast<size_t>(a.bidx)].reg;
                s.off = a.off;
                s.dst = (*c.xmm_of)(in.dst);
                if (!gpr_scratch_ok(s.base) || !in_xmm_pool(s.dst)) return false;
                break;
            }
            case VRole::Bin: {
                if (in.op == IrOp::Cmp || in.op == IrOp::CallRt) return false;
                TypePtr td = ty_of(in.dst);
                TypePtr ta = ty_of(in.a);
                TypePtr tb = ty_of(in.b);
                if (!td || !ta) return false;
                if (in.op == IrOp::Convert) {
                    // int→float：intfast 单条折算；否则走与 SSE2 同一份通用
                    // 拆高低 32 位折算（中间量全精确，末次单次舍入）。
                    if (td->kind != TyKind::Float || ta->kind != TyKind::Int) return false;
                    s.kind = FStep::Conv;
                    s.dst = (*c.xmm_of)(in.dst);
                    s.a = (*c.xmm_of)(in.a);
                    if (!in_xmm_pool(s.dst) || !in_xmm_pool(s.a)) return false;
                    const VReg rv = (*c.resolve)(in.dst);
                    s.fast = c.intfast_conv != nullptr && c.intfast_conv->count(rv) != 0;
                    need_scratch = true;                 // 打包 dword 用 1 个 scratch
                    if (!s.fast) {
                        if (!in_xmm_pool(c.seq1) || !in_xmm_pool(c.seq2) ||
                            !in_xmm_pool(c.two32))
                            return false;
                        need_seq1 = need_seq2 = need_two32 = true;
                    }
                    break;
                }
                if (td->kind == TyKind::Int) {
                    if (ta->kind != TyKind::Int) return false;
                    int dsh = -1;
                    const bool intdiv2 =
                        (in.bop == BinKind::FloorDiv || in.bop == BinKind::Mod) &&
                        vect_div_pow2(in.b, &dsh);
                    switch (in.bop) {
                        case BinKind::Add: s.kind = FStep::IAdd; break;
                        case BinKind::Sub: s.kind = FStep::ISub; break;
                        case BinKind::Mul:
                            s.kind = FStep::IMul;
                            s.fast = c.intfast_mul != nullptr &&
                                     c.intfast_mul->count((*c.resolve)(in.dst)) != 0;
                            if (!s.fast) {
                                if (!in_xmm_pool(c.seq1) || !in_xmm_pool(c.seq2))
                                    return false;
                                need_seq1 = need_seq2 = true;
                            }
                            break;
                        case BinKind::FloorDiv:
                        case BinKind::Mod:
                            if (!intdiv2) return false;   // 非 2 的幂除数：留给 SSE2
                            s.kind = (in.bop == BinKind::Mod) ? FStep::IMod : FStep::IDiv;
                            s.sh = dsh;
                            s.fast = c.intfast_div != nullptr &&
                                     c.intfast_div->count((*c.resolve)(in.dst)) != 0;
                            if (!s.fast && dsh > 0) {
                                if (!in_xmm_pool(c.seq1)) return false;
                                need_seq1 = true;
                            }
                            break;
                        default: return false;
                    }
                    s.dst = (*c.xmm_of)(in.dst);
                    s.a = (*c.xmm_of)(in.a);
                    if (!in_xmm_pool(s.dst) || !in_xmm_pool(s.a)) return false;
                    if (s.kind != FStep::IDiv && s.kind != FStep::IMod) {
                        if (!tb || tb->kind != TyKind::Int) return false;
                        s.b = (*c.xmm_of)(in.b);
                        if (!in_xmm_pool(s.b)) return false;
                    }
                    break;
                }
                if (td->kind != TyKind::Float) return false;
                if (!tb || ta->kind != TyKind::Float || tb->kind != TyKind::Float)
                    return false;
                switch (in.bop) {
                    case BinKind::Add: s.kind = FStep::FAdd; break;
                    case BinKind::Sub: s.kind = FStep::FSub; break;
                    case BinKind::Mul: s.kind = FStep::FMul; break;
                    case BinKind::Div: s.kind = FStep::FDiv; break;
                    default: return false;
                }
                s.dst = (*c.xmm_of)(in.dst);
                s.a = (*c.xmm_of)(in.a);
                s.b = (*c.xmm_of)(in.b);
                if (!in_xmm_pool(s.dst) || !in_xmm_pool(s.a) || !in_xmm_pool(s.b))
                    return false;
                break;
            }
            case VRole::MapStore: {
                if (at < 0 || static_cast<size_t>(at) >= c.acc->size()) return false;
                const VAccess& a = (*c.acc)[static_cast<size_t>(at)];
                if (a.coef != 1 || a.off < 0 || a.off > kAffMaxOff) return false;
                if (a.bidx < 0 || static_cast<size_t>(a.bidx) >= c.bases->size())
                    return false;
                TypePtr tc = ty_of(in.c);
                if (!tc || tc->kind != TyKind::Float) return false;
                s.kind = FStep::Store;
                s.src = (*c.xmm_of)(in.c);
                s.base = (*c.bases)[static_cast<size_t>(a.bidx)].reg;
                s.off = a.off;
                if (!gpr_scratch_ok(s.base) || !in_xmm_pool(s.src)) return false;
                break;
            }
            case VRole::RedStore: {
                const VRed* r = nullptr;
                for (const VRed& x : *c.reds)
                    if (x.slot == in.idx) r = &x;
                // 整型归约交给整数 4-lane / SSE2；栈上浮点累加器每轮写回的
                // 形态留给 SSE2（本发射器不接管）。
                if (r == nullptr || !r->is_float) return false;
                if (r->acc_stack || !in_xmm_pool(r->XT)) return false;
                s.kind = FStep::Red;
                s.src = r->XT;
                s.expr = (*c.xmm_of)(r->expr);
                s.is_sub = r->is_sub;
                if (!in_xmm_pool(s.expr)) return false;
                need_scratch = true;                   // lane 抽取用 1 个 scratch
                if (std::find(raccs.begin(), raccs.end(), r->XT) == raccs.end())
                    raccs.push_back(r->XT);
                break;
            }
            default:
                return false;                          // AccStore / Fail：留给 SSE2
        }
        steps.push_back(s);
    }
    if (steps.empty()) return false;
    // jvec 由本循环增量维护 [j..j+3]：不允许任何步骤把它当写出目标。
    if (c.has_j)
        for (const FStep& s : steps)
            if (s.dst == c.jvec) return false;

    // 不变量广播：float → vpbroadcastsd，int → vpbroadcastq（setup 已把值铺在
    // 低 64 位；广播到 4 lane）。
    std::vector<MReg> fbc, ibc;
    for (VReg v : *c.uniq_inv) {
        auto it = c.inv_reg->find(v);
        if (it == c.inv_reg->end() || !in_xmm_pool(it->second)) return false;
        TypePtr t = ty_of(v);
        if (!t) return false;
        if (t->kind == TyKind::Float) fbc.push_back(it->second);
        else if (t->kind == TyKind::Int) ibc.push_back(it->second);
        else return false;
        if (it->second == c.jvec) return false;
    }
    for (MReg r : raccs)
        if (r == c.jvec) return false;

    // scratch（归约 lane 抽取 / Convert 打包用）：必须是「本段任何步骤/广播/
    // 累加器/序列 scratch 都不使用」的寄存器；优先借 planner 的跨指令不 live
    // scratch（hscr/gscr/seq2/seq1），不够再从空闲池取。一个都没有 → 交给 SSE2。
    MReg fscr = kMRegNone;
    if (need_scratch) {
        std::vector<MReg> used;
        auto mark = [&](MReg r) {
            if (in_xmm_pool(r)) used.push_back(r);
        };
        for (const FStep& s : steps) {
            mark(s.dst); mark(s.a); mark(s.b); mark(s.src); mark(s.expr);
        }
        for (MReg r : fbc) mark(r);
        for (MReg r : ibc) mark(r);
        for (MReg r : raccs) mark(r);
        mark(c.jvec);
        if (need_seq1) mark(c.seq1);
        if (need_seq2) mark(c.seq2);
        if (need_two32) mark(c.two32);
        auto reg_free = [&](MReg r) {
            return in_xmm_pool(r) &&
                   std::find(used.begin(), used.end(), r) == used.end();
        };
        for (MReg cand : {c.hscr, c.gscr, c.seq2, c.seq1})
            if (reg_free(cand)) { fscr = cand; break; }
        if (fscr == kMRegNone && c.xmm_pool != nullptr)
            for (MReg cand : *c.xmm_pool)
                if (reg_free(cand)) { fscr = cand; break; }
        if (fscr == kMRegNone) return false;
    }

    // ── 发射（计划已完备，以下不再失败）────────────────────────────────
    const std::string v4 = fresh_label("vect4f");
    *vexit = fresh_label("vectexitf2");
    if (std::getenv("PYADAMAS_VECT_DBG"))
        std::fprintf(stderr, "[vect] avx2f 4-lane float (steps=%zu reds=%zu inv=%zu)\n",
                     steps.size(), raccs.size(), fbc.size() + ibc.size());
    comment("VECT AVX2 4-lane: float map/reduction (保序), 运行时派发 pa_cpu_avx2");
    line("cmpl $0, pa_cpu_avx2(%rip)");
    emit_jmp(MOp::kJe, *c.vec);
    emit2(MOp::kLeaq, op_mem(c.jreg, 3), kRax);   // 不足 4 个元素 → SSE2 2-lane
    emit2(MOp::kCmpq, c.n_op, kRax);
    emit_jmp(MOp::kJge, *c.vec);
    // [j..j+3] 的增量常量（.rodata；本发射段只在 x86_64-sysv 目标上发）。
    std::string k0123, k4444;
    if (c.has_j) {
        k0123 = fresh_label("v4f0123");
        k4444 = fresh_label("v4f4444");
        line(".pushsection .rodata");
        line(".align 32");
        label(k0123);
        line(".quad 0");
        line(".quad 1");
        line(".quad 2");
        line(".quad 3");
        label(k4444);
        line(".quad 4");
        line(".quad 4");
        line(".quad 4");
        line(".quad 4");
        line(".popsection");
    }
    // 注意：本仓 GAS 只接受 VBROADCASTSD 形式（vpbroadcastsd 报无此指令）。
    for (MReg r : fbc) line("vbroadcastsd " + xr(r) + ", " + yr(r));
    for (MReg r : ibc) line("vpbroadcastq " + xr(r) + ", " + yr(r));
    if (need_two32) line("vbroadcastsd " + xr(c.two32) + ", " + yr(c.two32));
    if (c.has_j) {
        // jvec = [j, j+1, j+2, j+3]；之后每轮 += 4（j 是任意 i64，逐 lane
        // 与 2-lane 的 [j,j+1] 物化同值）。
        emit2(MOp::kLeaq, op_mem(c.jreg, 0), kRax);
        line("vmovq %rax, " + xr(c.jvec));
        line("vpbroadcastq " + xr(c.jvec) + ", " + yr(c.jvec));
        line("vpaddq " + k0123 + "(%rip), " + yr(c.jvec) + ", " + yr(c.jvec));
    }
    label(v4);
    for (const FStep& s : steps) {
        switch (s.kind) {
            case FStep::Load:
                line("vmovupd " + mem_op(s.off * 8, s.base, c.jreg, 8) + ", " +
                     yr(s.dst));
                break;
            case FStep::IAdd:
                line("vpaddq " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                break;
            case FStep::ISub:
                line("vpsubq " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                break;
            case FStep::IMul:
                if (s.fast) {
                    // intfast：两操作数非负且 < 2^32，vpmuludq 逐 64 位 lane
                    // 取低 32 位无符号乘 = 精确积（与标量 imulq 低 64 位同值）。
                    line("vpmuludq " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                    break;
                }
                // 全 i64 乘重建（与 SSE2/整数 4-lane 同一推导，任意 i64）。
                line("vmovdqa " + yr(s.b) + ", " + yr(c.seq1));
                line("vpsrlq $32, " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vpmuludq " + yr(s.a) + ", " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vmovdqa " + yr(s.a) + ", " + yr(c.seq2));
                line("vpsrlq $32, " + yr(c.seq2) + ", " + yr(c.seq2));
                line("vpmuludq " + yr(s.b) + ", " + yr(c.seq2) + ", " + yr(c.seq2));
                line("vpaddq " + yr(c.seq2) + ", " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vpsllq $32, " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vpmuludq " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                line("vpaddq " + yr(c.seq1) + ", " + yr(s.dst) + ", " + yr(s.dst));
                break;
            case FStep::IDiv:
                if (s.kind == FStep::IDiv && s.fast) {
                    if (s.sh == 0) line("vmovdqa " + yr(s.a) + ", " + yr(s.dst));
                    else line("vpsrlq $" + std::to_string(s.sh) + ", " + yr(s.a) +
                              ", " + yr(s.dst));
                    break;
                }
                if (s.sh == 0) {
                    line("vmovdqa " + yr(s.a) + ", " + yr(s.dst));
                    break;
                }
                // floor(x / 2^m)：按 2 的补码恒等式合成（AVX2 无 64 位算术右移）。
                line("vpsrad $31, " + yr(s.a) + ", " + yr(c.seq1));
                line("vpshufd $245, " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vpsllq $" + std::to_string(64 - s.sh) + ", " + yr(c.seq1) + ", " +
                     yr(c.seq1));
                line("vpsrlq $" + std::to_string(s.sh) + ", " + yr(s.a) + ", " + yr(s.dst));
                line("vpor " + yr(c.seq1) + ", " + yr(s.dst) + ", " + yr(s.dst));
                break;
            case FStep::IMod:
                if (s.sh == 0) {
                    line("vpxor " + yr(s.dst) + ", " + yr(s.dst) + ", " + yr(s.dst));
                    break;
                }
                line("vpsllq $" + std::to_string(64 - s.sh) + ", " + yr(s.a) + ", " +
                     yr(s.dst));
                line("vpsrlq $" + std::to_string(64 - s.sh) + ", " + yr(s.dst) + ", " +
                     yr(s.dst));
                break;
            case FStep::Conv:
                if (s.fast) {
                    // intfast：4 个 i64 lane 的低 32 位（dword 0/2/4/6）聚成 4 个
                    // i32 后一次 cvtdq2pd（非负且 < 2^31，精确）。
                    line("vpshufd $136, " + yr(s.a) + ", " + yr(s.dst));
                    line("vextracti128 $1, " + yr(s.dst) + ", " + xr(fscr));
                    line("vpunpcklqdq " + xr(fscr) + ", " + xr(s.dst) + ", " + xr(fscr));
                    line("vcvtdq2pd " + xr(fscr) + ", " + yr(s.dst));
                    break;
                }
                // 通用折算：hi_s*2^32 + lo_u，中间量全精确、末条单次舍入 =
                // cvtsi2sdq（与 SSE2 同一推导，任意 i64 含 INT64_MIN）。
                line("vpshufd $221, " + yr(s.a) + ", " + yr(c.seq2));
                line("vextracti128 $1, " + yr(c.seq2) + ", " + xr(fscr));
                line("vpunpcklqdq " + xr(fscr) + ", " + xr(c.seq2) + ", " + xr(c.seq2));
                line("vcvtdq2pd " + xr(c.seq2) + ", " + yr(c.seq2));
                line("vmulpd " + yr(c.two32) + ", " + yr(c.seq2) + ", " + yr(c.seq2));
                line("vpsrad $31, " + yr(s.a) + ", " + yr(c.seq1));
                line("vpshufd $136, " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vextracti128 $1, " + yr(c.seq1) + ", " + xr(fscr));
                line("vpunpcklqdq " + xr(fscr) + ", " + xr(c.seq1) + ", " + xr(fscr));
                line("vcvtdq2pd " + xr(fscr) + ", " + yr(c.seq1));
                line("vmulpd " + yr(c.two32) + ", " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vpshufd $136, " + yr(s.a) + ", " + yr(s.dst));
                line("vextracti128 $1, " + yr(s.dst) + ", " + xr(fscr));
                line("vpunpcklqdq " + xr(fscr) + ", " + xr(s.dst) + ", " + xr(fscr));
                line("vcvtdq2pd " + xr(fscr) + ", " + yr(s.dst));
                line("vsubpd " + yr(c.seq1) + ", " + yr(s.dst) + ", " + yr(s.dst));
                line("vaddpd " + yr(c.seq2) + ", " + yr(s.dst) + ", " + yr(s.dst));
                break;
            case FStep::FAdd:
                line("vaddpd " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                break;
            case FStep::FSub:
                line("vsubpd " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                break;
            case FStep::FMul:
                line("vmulpd " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                break;
            case FStep::FDiv:
                line("vdivpd " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                break;
            case FStep::Store:
                line("vmovupd " + yr(s.src) + ", " +
                     mem_op(s.off * 8, s.base, c.jreg, 8));
                break;
            case FStep::Red: {
                // 保序提取累加：acc OP= e0; acc OP= e1; acc OP= e2; acc OP= e3。
                // 每条都是单条标量 IEEE 运算、顺序与标量/2-lane 逐位一致。
                const std::string acc = xr(s.src);
                const std::string fop = s.is_sub ? "vsubsd " : "vaddsd ";
                line(fop + xr(s.expr) + ", " + acc + ", " + acc);
                line("vunpckhpd " + xr(s.expr) + ", " + xr(s.expr) + ", " + xr(fscr));
                line(fop + xr(fscr) + ", " + acc + ", " + acc);
                line("vextractf128 $1, " + yr(s.expr) + ", " + xr(fscr));
                line(fop + xr(fscr) + ", " + acc + ", " + acc);
                line("vunpckhpd " + xr(fscr) + ", " + xr(fscr) + ", " + xr(fscr));
                line(fop + xr(fscr) + ", " + acc + ", " + acc);
                break;
            }
        }
    }
    if (c.has_j)
        line("vpaddq " + k4444 + "(%rip), " + yr(c.jvec) + ", " + yr(c.jvec));
    emit_imm(MOp::kAddq, 4, c.jreg);                    // j += 4
    if (c.j_stack) emit2(MOp::kMovq, c.jreg, c.jloc);
    emit2(MOp::kLeaq, op_mem(c.jreg, 3), kRax);
    emit2(MOp::kCmpq, c.n_op, kRax);
    emit_jmp(MOp::kJl, v4);
    line("vzeroupper");
    emit_jmp(MOp::kJmp, *vexit);
    return true;
}

}  // namespace pyadamas
