// backend/vect_f64wide.cpp —— 通用循环向量化的 8-lane 浮点（AVX-512F/DQ）
//
// P11 · R3：把浮点循环从 SSE2 2-lane 扩到 8 lane，**归约仍保序**。
// 门控 PYADAMAS_VECT_F64WIDE=1（默认关）：默认 asm 逐字节不变。
//
// 核心观察（本文件的存在理由）：浮点归约「与标量逐位一致」的约束只落在
// **水平累加顺序**上，不约束乘积/分母这些逐元素独立的表达式。所以：
//   * 8 个连续元素的整数下标算术（i64 lane：vpaddq/vpmuludq/vpsrlq）、
//     i64→f64 折算（vpmovqd + vcvtdq2pd，32 位守卫快路径）、
//     浮点运算（vaddpd/vsubpd/vmulpd/vdivpd）全部在 zmm 里逐 lane 并行算；
//   * 归约点按 lane 顺序 0..7 逐个 vaddsd 进标量累加器 —— 与标量循环的
//     加法顺序、舍入次数完全相同（无 packed 水平求和、无 FMA 重结合），
//     因此结果**逐位一致**，可被 difftest / 输出比对直接验收。
//
// 适用面（只依赖 IR 结构，不含任何基准名/字面量）：
//   Load（coef==1 的 list 元素读）、float/int Bin、i64→f64 Convert（32 位
//   守卫快路径）、MapStore（coef==1）、float RedStore（累加器在寄存器、+=）。
//   其余形状 → 一个字节都不发，返回 false，调用方照旧发 SSE2 2-lane 路径。
//
// 为什么值得做（spectral_norm 类内层循环，trip=600）：2-lane 体里每对元素
// 要一条 divpd（吞吐 ~8–16 cyc），是最贵的单条指令；8-lane 用一条 vdivpd
// zmm 摊到 8 个元素；整数下标算术 2→8 lane 再摊 4 倍。归约链仍是每元素
// 一条 addsd（保序的固有下界，latency 3–4 cyc/元素），所以本改造是「把
// 除法/整数算术从吞吐瓶颈里拿掉、只留下保序链」。
//
// 寄存器：值寄存器沿用 2-lane 计划的分配结果（xmmN 与 zmmN 是同一物理寄存器
// 的两种宽度视图），**不新增任何分配** —— 所以默认 asm 与本开关无关。宽循环
// 私有 scratch 用 zmm16–31（2-lane 计划从不分配它们；宽循环内无调用、原子
// 进出，故不需要保存）。
//
// 派发/回退：cmpl $0, pa_cpu_avx512(%rip)（runtime/rt_list.c 的构造函数在
// main 之前写好；初值 0 是保守值）。0 → jmp fallback（调用方传进来的 2-lane
// 回退标签），非 AVX-512 机器上一条 EVEX 指令都不会执行。
#include <charconv>
#include "backend/impl.h"

#include <cstdio>
#include <cstdlib>
#include <vector>

namespace pyadamas {

namespace {

std::string zr(MReg r) {
    return "%zmm" + std::to_string(static_cast<int>(r) - static_cast<int>(kXmm0));
}
std::string zidx(int i) { return "%zmm" + std::to_string(i); }
std::string mem8(int64_t disp, MReg base, MReg idx, int scale) {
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
bool in_pool(MReg r) { return r >= kXmm0 && r <= kXmm15; }
bool gpr_ok(MReg r) { return r != kMRegNone && r != kRax && r >= kRax && r <= kR15; }

// 宽循环私有 scratch（zmm16–31；EVEX-only 编码，2-lane 计划不分配）。
constexpr int kZJv = 31;    // [j, j+1, ..., j+7]（每轮 += 8）
constexpr int kZOff = 30;   // 常量 [0..7]
constexpr int kZStep = 29;  // 常量 broadcast 8
constexpr int kZTmp = 24;   // 折算临时 / lane 抽取临时

}  // namespace

// 编译期开关（调用点在 backend/vect_planner_loop.cpp）。
bool AsmGen::vect_f64w_enabled() const {
    const char* v = std::getenv("PYADAMAS_VECT_F64WIDE");
    return v != nullptr && v[0] != '\0' && v[0] != '0';
}

// 发射：运行时派发 + 8-lane 循环。计划（dry-run）失败 → 一个字节都不发。
// *vexit 收回循环出口标签（调用方在既有 SSE2 出口区之后 label 出来）。
bool AsmGen::vect_f64w_emit(const VAvx2Ctx& c, const std::string& fallback,
                            std::string* vexit) {
    if (vexit == nullptr || fallback.empty()) return false;
    if (!vect_f64w_enabled()) return false;
    if (c.body == nullptr || c.role == nullptr || c.acc == nullptr ||
        c.acc_at == nullptr || c.bases == nullptr || c.reds == nullptr ||
        c.xmm_of == nullptr || c.uniq_inv == nullptr || c.inv_reg == nullptr ||
        c.kcoefs == nullptr || c.kreg == nullptr || c.resolve == nullptr ||
        c.fast_mul == nullptr || c.fast_div == nullptr || c.fast_conv == nullptr)
        return false;
    if (!gpr_ok(c.jreg) || c.jreg == kRax) return false;
    if (!c.kcoefs->empty()) return false;          // coef>1 跨步访问不做 gather
    if (c.body->empty()) return false;

    // ── 1) 计划（全量 dry-run：任何一条不满足 → 返回 false，一个字节不发）──
    struct Step {
        enum Kind : uint8_t { Load, Bin, Convert, Store, Red } kind = Load;
        bool is_float = false;   // Bin：浮点 lane 运算
        char op = 0;             // '+', '-', '*', '/', 'c'（恒等复制）
        int sh = -1;             // 整数 // 2^sh
        std::string dst, a, b;   // 向量值（zmm 名）
        std::string src, expr;   // Store 的值 / Red 的表达式
        std::string acc;         // Red：标量累加器（xmm 名）
        MReg base = kMRegNone;
        int64_t off = 0;         // 元素偏移
    };
    std::vector<Step> steps;
    std::vector<MReg> bcast;     // 需要 zmm 广播的不变量
    bool has_j = false;

    for (VReg v : *c.uniq_inv) {
        auto it = c.inv_reg->find(v);
        if (it == c.inv_reg->end() || !in_pool(it->second)) return false;
        TypePtr t = ty_of(v);
        if (!t || (t->kind != TyKind::Int && t->kind != TyKind::Float)) return false;
        bcast.push_back(it->second);
    }

    // 值 → 8-lane 寄存器名。归纳变量物化值（c.jvec）用 kZJv：宽循环自己维护
    // [j..j+7]，比 2-lane 的 [j, j+1] 多 6 个 lane。
    auto zn = [&](VReg v, std::string* out) -> bool {
        MReg r = (*c.xmm_of)(v);
        if (r == kMRegNone) return false;
        if (c.jvec != kMRegNone && r == c.jvec) {
            has_j = true;
            *out = zidx(kZJv);
            return true;
        }
        if (!in_pool(r)) return false;
        *out = zr(r);
        return true;
    };

    for (size_t i = 0; i < c.body->size(); ++i) {
        const Inst& in = (*c.body)[i];
        const int at = (*c.acc_at)[i];
        switch ((*c.role)[i]) {
            case VRole::Skip:
                continue;
            case VRole::Load: {
                if (at < 0 || static_cast<size_t>(at) >= c.acc->size()) return false;
                const VAccess& a = (*c.acc)[static_cast<size_t>(at)];
                if (a.coef != 1 || a.off < 0 || a.off > kAffMaxOff) return false;
                if (a.bidx < 0 || static_cast<size_t>(a.bidx) >= c.bases->size()) return false;
                TypePtr t = ty_of(in.dst);
                if (!t || (t->kind != TyKind::Int && t->kind != TyKind::Float)) return false;
                Step s;
                s.kind = Step::Load;
                if (!zn(in.dst, &s.dst)) return false;
                s.base = (*c.bases)[static_cast<size_t>(a.bidx)].reg;
                s.off = a.off;
                if (!gpr_ok(s.base)) return false;
                steps.push_back(s);
                break;
            }
            case VRole::Bin: {
                if (in.op == IrOp::Cmp || in.op == IrOp::CallRt) return false;
                TypePtr td = ty_of(in.dst);
                TypePtr ta = ty_of(in.a);
                if (!td || !ta) return false;
                Step s;
                if (in.op == IrOp::Convert) {
                    // i64→f64 必须走 32 位守卫快路径（int_fast_plan 已证
                    // 0 <= 值 < 2^31）：vpmovqd 截低 32 位 + vcvtdq2pd 对
                    // [0,2^31) 精确，与标量 cvtsi2sdq 逐位一致。
                    if (td->kind != TyKind::Float || ta->kind != TyKind::Int) return false;
                    if (c.fast_conv->count((*c.resolve)(in.dst)) == 0) return false;
                    s.kind = Step::Convert;
                    if (!zn(in.a, &s.a)) return false;
                    if (!zn(in.dst, &s.dst)) return false;
                    steps.push_back(s);
                    break;
                }
                TypePtr tb = in.b != kNoReg ? ty_of(in.b) : nullptr;
                if (td->kind == TyKind::Int) {
                    if (!tb || ta->kind != TyKind::Int || tb->kind != TyKind::Int) return false;
                    switch (in.bop) {
                        case BinKind::Add: s.op = '+'; break;
                        case BinKind::Sub: s.op = '-'; break;
                        case BinKind::Mul:
                            // 32 位守卫快路径：两操作数非负 < 2^32 →
                            // vpmuludq 逐 lane 低 32 位无符号乘 = 精确 64 位积。
                            if (c.fast_mul->count((*c.resolve)(in.dst)) == 0) return false;
                            s.op = '*';
                            break;
                        case BinKind::FloorDiv: {
                            // 32 位守卫快路径：被除数非负 → vpsrlq = floor 除 2^m
                            //（与标量 sarq 在非负域同结果）。
                            int dsh = -1;
                            if (!vect_div_pow2(in.b, &dsh)) return false;
                            if (dsh < 0 || dsh > 62) return false;
                            if (c.fast_div->count((*c.resolve)(in.dst)) == 0) return false;
                            if (dsh == 0) {   // x // 1 == x
                                s.kind = Step::Bin;
                                s.op = 'c';
                                if (!zn(in.a, &s.a)) return false;
                                if (!zn(in.dst, &s.dst)) return false;
                                steps.push_back(s);
                                continue;     // 已入计划，别掉进下面的公共尾部
                            }
                            s.op = '/';
                            s.sh = dsh;
                            break;
                        }
                        default: return false;   // Mod / 非 2 的幂除法 → 2-lane
                    }
                } else if (td->kind == TyKind::Float) {
                    if (!tb || ta->kind != TyKind::Float || tb->kind != TyKind::Float)
                        return false;
                    switch (in.bop) {
                        case BinKind::Add: s.op = '+'; break;
                        case BinKind::Sub: s.op = '-'; break;
                        case BinKind::Mul: s.op = '*'; break;
                        case BinKind::Div: s.op = '/'; break;
                        default: return false;
                    }
                    s.is_float = true;
                } else {
                    return false;
                }
                s.kind = Step::Bin;
                if (!zn(in.a, &s.a)) return false;
                if (in.b != kNoReg && !zn(in.b, &s.b)) return false;
                if (!zn(in.dst, &s.dst)) return false;
                steps.push_back(s);
                break;
            }
            case VRole::MapStore: {
                if (at < 0 || static_cast<size_t>(at) >= c.acc->size()) return false;
                const VAccess& a = (*c.acc)[static_cast<size_t>(at)];
                if (a.coef != 1 || a.off < 0 || a.off > kAffMaxOff) return false;
                if (a.bidx < 0 || static_cast<size_t>(a.bidx) >= c.bases->size()) return false;
                TypePtr tc = ty_of(in.c);
                if (!tc || (tc->kind != TyKind::Int && tc->kind != TyKind::Float)) return false;
                Step s;
                s.kind = Step::Store;
                if (!zn(in.c, &s.src)) return false;
                s.base = (*c.bases)[static_cast<size_t>(a.bidx)].reg;
                s.off = a.off;
                if (!gpr_ok(s.base)) return false;
                steps.push_back(s);
                break;
            }
            case VRole::RedStore: {
                const VRed* r = nullptr;
                for (const VRed& x : *c.reds)
                    if (x.slot == in.idx) r = &x;
                if (r == nullptr || !r->is_float) return false;
                if (r->is_sub || r->acc_stack) return false;   // 减号/栈累加器留 2-lane
                if (r->XT == kMRegNone || !in_pool(r->XT)) return false;
                Step s;
                s.kind = Step::Red;
                if (!zn(r->expr, &s.expr)) return false;
                s.acc = std::string(mreg_name(r->XT));
                steps.push_back(s);
                break;
            }
            default:
                return false;
        }
    }
    if (steps.empty()) return false;
    bool any_float = false;
    bool any_red = false;
    for (const Step& s : steps) {
        if (s.is_float || s.kind == Step::Convert) any_float = true;
        if (s.kind == Step::Red) any_red = true;
    }
    if (!any_float || !any_red) return false;

    // ── 2) 发射：运行时派发 + 8-lane 循环 ────────────────────────────────
    const std::string v8 = fresh_label("vectf8");
    *vexit = fresh_label("vectfexit");
    if (std::getenv("PYADAMAS_VECT_DBG"))
        std::fprintf(stderr, "[vect] f64wide 8-lane float (steps=%zu inv=%zu j=%d)\n",
                     steps.size(), bcast.size(), has_j ? 1 : 0);
    comment("VECT F64WIDE 8-lane float: 宽表达式 + 按 lane 序 addsd (PYADAMAS_VECT_F64WIDE)");
    line("cmpl $0, pa_cpu_avx512(%rip)");
    emit_jmp(MOp::kJe, fallback);
    // 不足 8 个元素 → 交给 2-lane 循环（它自带 j+1<n 入口守卫）。
    emit2(MOp::kLeaq, op_mem(c.jreg, 7), kRax);
    emit2(MOp::kCmpq, c.n_op, kRax);
    emit_jmp(MOp::kJge, fallback);
    for (MReg r : bcast) line("vpbroadcastq " + std::string(mreg_name(r)) + ", " + zr(r));
    if (has_j) {
        // [0..7] 常量：8 个字节 00..07 → vpmovzxbq 零扩展成 8 个 i64 lane。
        line("movabsq $0x0706050403020100, %rax");
        line("vmovq %rax, %xmm" + std::to_string(kZTmp));
        line("vpmovzxbq %xmm" + std::to_string(kZTmp) + ", " + zidx(kZOff));
        // jv = broadcast(j) + [0..7]；每轮 += 8。
        line("vpbroadcastq " + std::string(mreg_name(c.jreg)) + ", " + zidx(kZJv));
        line("vpaddq " + zidx(kZOff) + ", " + zidx(kZJv) + ", " + zidx(kZJv));
        line("movq $8, %rax");
        line("vpbroadcastq %rax, " + zidx(kZStep));
    }
    label(v8);
    for (const Step& s : steps) {
        switch (s.kind) {
            case Step::Load:
                line("vmovupd " + mem8(s.off * 8, s.base, c.jreg, 8) + ", " + s.dst);
                break;
            case Step::Store:
                line("vmovupd " + s.src + ", " + mem8(s.off * 8, s.base, c.jreg, 8));
                break;
            case Step::Convert:
                // i64 lane 低 32 位 → 8 个 dword（值在 [0,2^31)，截断即精确），
                // 再 vcvtdq2pd 成 8 个 double。
                line("vpmovqd " + s.a + ", %ymm" + std::to_string(kZTmp));
                line("vcvtdq2pd %ymm" + std::to_string(kZTmp) + ", " + s.dst);
                break;
            case Step::Bin:
                if (s.is_float) {
                    const char* op = s.op == '+' ? "vaddpd" : s.op == '-' ? "vsubpd"
                                   : s.op == '*' ? "vmulpd" : "vdivpd";
                    line(std::string(op) + " " + s.b + ", " + s.a + ", " + s.dst);
                } else if (s.op == '+') {
                    line("vpaddq " + s.b + ", " + s.a + ", " + s.dst);
                } else if (s.op == '-') {
                    line("vpsubq " + s.b + ", " + s.a + ", " + s.dst);
                } else if (s.op == '*') {
                    line("vpmuludq " + s.b + ", " + s.a + ", " + s.dst);
                } else if (s.op == '/') {
                    line("vpsrlq $" + std::to_string(s.sh) + ", " + s.a + ", " + s.dst);
                } else if (s.op == 'c') {
                    line("vmovdqa64 " + s.a + ", " + s.dst);
                } else {
                    return false;
                }
                break;
            case Step::Red: {
                // 保序累加：按 lane 顺序 0..7 逐个 vaddsd（低 lane → 高 lane）。
                // 与标量循环的加法顺序、舍入次数完全一致；无 packed 水平求和。
                // lane0/1 在低 128 位；lane2k/2k+1 用 vextractf64x2 取到临时。
                const std::string ex = "%zmm" + s.expr.substr(4);
                const std::string xlo = "%xmm" + s.expr.substr(4);
                const std::string tmp = "%xmm" + std::to_string(kZTmp);
                line("vaddsd " + xlo + ", " + s.acc + ", " + s.acc);
                line("vunpckhpd " + xlo + ", " + xlo + ", " + tmp);
                line("vaddsd " + tmp + ", " + s.acc + ", " + s.acc);
                for (int ch = 1; ch < 4; ++ch) {
                    line("vextractf64x2 $" + std::to_string(ch) + ", " + ex + ", " + tmp);
                    line("vaddsd " + tmp + ", " + s.acc + ", " + s.acc);
                    line("vunpckhpd " + tmp + ", " + tmp + ", " + tmp);
                    line("vaddsd " + tmp + ", " + s.acc + ", " + s.acc);
                }
                break;
            }
        }
    }
    if (has_j) line("vpaddq " + zidx(kZStep) + ", " + zidx(kZJv) + ", " + zidx(kZJv));
    emit_imm(MOp::kAddq, 8, c.jreg);                  // j += 8
    if (c.j_stack) emit2(MOp::kMovq, c.jreg, c.jloc); // while 形状：j 写回槽
    emit2(MOp::kLeaq, op_mem(c.jreg, 7), kRax);
    emit2(MOp::kCmpq, c.n_op, kRax);
    emit_jmp(MOp::kJl, v8);
    line("vzeroupper");
    emit_jmp(MOp::kJmp, *vexit);
    return true;
}

}  // namespace pyadamas
