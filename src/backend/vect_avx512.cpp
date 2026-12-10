// backend/vect_avx512.cpp —— 通用循环向量化的 AVX-512 8-lane（0.741）
//
// 与 backend/vect_avx2.cpp 同一份体块计划（VAvx2Ctx），只把宽度从 4 改成 8：
//   * 装载/写出 64 字节（vmovupd zmm）；
//   * 不变量广播 vpbroadcastq %xmm,%zmm；
//   * 加/减/乘/除（2 的幂）/取模/归约，全部逐 64 位 lane，模 2^64 精确；
//   * 出口折叠：zmm → ymm（vextracti64x4 + vpaddq）→ xmm（vextracti128 +
//     vpaddq）→ 复用 SSE2 出口的水平求和，与标量逐位一致。
//
// 派发：cmpl $0, pa_cpu_avx512(%rip) → 0 时跳到 AVX2 4-lane 入口（调用方
// 传进来的 fallback 标签；AVX2 再自己判 pa_cpu_avx2，最终回退 SSE2）。
//
// 本轮只支持「coef==1、无归纳变量 j 物化、无跨步写」的子集（即 matmul 形状）；
// 其余形状直接返回 false，不发射任何字节（AVX2/SSE2 路径照旧）。
#include <charconv>
#include "backend/impl.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <algorithm>

namespace pyadamas {

namespace {

bool avx512_compile_on() {
    const char* v = std::getenv("PYADAMAS_AVX512");
    return !(v != nullptr && v[0] == '0' && v[1] == '\0');
}

std::string xr512(MReg r) { return std::string(mreg_name(r)); }
std::string yr512(MReg r) {
    return "%ymm" + std::to_string(static_cast<int>(r) - static_cast<int>(kXmm0));
}
std::string zr512(MReg r) {
    return "%zmm" + std::to_string(static_cast<int>(r) - static_cast<int>(kXmm0));
}
std::string mem512(int64_t disp, MReg base, MReg idx, int scale) {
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
bool in_xmm_pool512(MReg r) { return r >= kXmm0 && r <= kXmm15; }
bool gpr_scratch_ok512(MReg r) { return r != kMRegNone && r != kRax && r >= kRax && r <= kR15; }

}  // namespace

bool AsmGen::vect_avx512_emit(const VAvx2Ctx& c, std::string* vexit,
                              const std::string& fallback) {
    if (vexit == nullptr || !c.int_ok || !avx512_compile_on()) return false;
    if (fallback.empty()) return false;
    if (c.body == nullptr || c.role == nullptr || c.acc == nullptr ||
        c.acc_at == nullptr || c.bases == nullptr || c.reds == nullptr ||
        c.xmm_of == nullptr || c.uniq_inv == nullptr || c.inv_reg == nullptr ||
        c.kcoefs == nullptr || c.kreg == nullptr || c.vec == nullptr)
        return false;
    if (!gpr_scratch_ok512(c.jreg) || c.jreg == kRax) return false;
    // 本轮不支持跨步访问 / 归纳变量物化（coef != 1 或 has_j）。
    if (c.has_j) return false;
    // R12：不变量步长（q += p）的跨步散射写由 4-lane 发射器处理（AVX-512
    // 只有 4-lane 的计划器认识 stride，8-lane 没有跨步写路径）→ 零字节拒绝。
    if (c.has_stride) return false;
    for (int64_t co : *c.kcoefs)
        if (co != 1) return false;

    // ── 1) 计划：与 4-lane 同构，只允许 coef==1 的装载/写出 ─────────────
    struct Step {
        enum Kind : uint8_t { Load, Add, Sub, Mul, Div, Mod, Store, Red } kind = Load;
        int sh = 0;
        MReg dst = kMRegNone, a = kMRegNone, b = kMRegNone;
        MReg base = kMRegNone, src = kMRegNone, expr = kMRegNone;
        int64_t off = 0;
    };
    std::vector<Step> steps;
    std::vector<MReg> iaccs;
    bool need_mul = false, need_div = false;
    for (size_t i = 0; i < c.body->size(); ++i) {
        const Inst& in = (*c.body)[i];
        const int at = (*c.acc_at)[i];
        Step s;
        switch ((*c.role)[i]) {
            case VRole::Skip: continue;
            case VRole::Load: {
                if (at < 0 || static_cast<size_t>(at) >= c.acc->size()) return false;
                const VAccess& a = (*c.acc)[static_cast<size_t>(at)];
                if (a.coef != 1 || a.off < 0 || a.off > kAffMaxOff) return false;
                if (a.bidx < 0 || static_cast<size_t>(a.bidx) >= c.bases->size()) return false;
                s.kind = Step::Load;
                s.base = (*c.bases)[static_cast<size_t>(a.bidx)].reg;
                s.off = a.off;
                s.dst = (*c.xmm_of)(in.dst);
                if (!gpr_scratch_ok512(s.base) || !in_xmm_pool512(s.dst)) return false;
                break;
            }
            case VRole::Bin: {
                if (in.op == IrOp::Convert) return false;
                TypePtr td = ty_of(in.dst), ta = ty_of(in.a), tb = ty_of(in.b);
                if (!td || td->kind != TyKind::Int || !ta || ta->kind != TyKind::Int ||
                    !tb || tb->kind != TyKind::Int)
                    return false;
                int dsh = -1;
                const bool intdiv2 = (in.bop == BinKind::FloorDiv || in.bop == BinKind::Mod) &&
                                     vect_div_pow2(in.b, &dsh);
                switch (in.bop) {
                    case BinKind::Add: s.kind = Step::Add; break;
                    case BinKind::Sub: s.kind = Step::Sub; break;
                    case BinKind::Mul: s.kind = Step::Mul; need_mul = true; break;
                    case BinKind::FloorDiv:
                    case BinKind::Mod:
                        if (!intdiv2) return false;
                        s.kind = (in.bop == BinKind::Mod) ? Step::Mod : Step::Div;
                        s.sh = dsh;
                        if (s.kind == Step::Div && dsh > 0) need_div = true;
                        break;
                    default: return false;
                }
                s.dst = (*c.xmm_of)(in.dst);
                s.a = (*c.xmm_of)(in.a);
                if (!in_xmm_pool512(s.dst) || !in_xmm_pool512(s.a)) return false;
                s.b = (s.kind == Step::Div || s.kind == Step::Mod)
                          ? kMRegNone : (*c.xmm_of)(in.b);
                if (s.b != kMRegNone && !in_xmm_pool512(s.b)) return false;
                break;
            }
            case VRole::MapStore: {
                if (at < 0 || static_cast<size_t>(at) >= c.acc->size()) return false;
                const VAccess& a = (*c.acc)[static_cast<size_t>(at)];
                if (a.coef != 1 || a.off < 0 || a.off > kAffMaxOff) return false;
                if (a.bidx < 0 || static_cast<size_t>(a.bidx) >= c.bases->size()) return false;
                TypePtr tc = ty_of(in.c);
                if (!tc || tc->kind != TyKind::Int) return false;
                s.kind = Step::Store;
                s.src = (*c.xmm_of)(in.c);
                s.base = (*c.bases)[static_cast<size_t>(a.bidx)].reg;
                s.off = a.off;
                if (!gpr_scratch_ok512(s.base) || !in_xmm_pool512(s.src)) return false;
                break;
            }
            case VRole::RedStore: {
                const VRed* r = nullptr;
                for (const VRed& x : *c.reds)
                    if (x.slot == in.idx) r = &x;
                if (r == nullptr || r->is_float) return false;
                if (!in_xmm_pool512(r->IACC)) return false;
                s.kind = Step::Red;
                s.src = r->IACC;
                s.expr = (*c.xmm_of)(r->expr);
                if (!in_xmm_pool512(s.expr)) return false;
                if (std::find(iaccs.begin(), iaccs.end(), r->IACC) == iaccs.end())
                    iaccs.push_back(r->IACC);
                break;
            }
            default: return false;
        }
        steps.push_back(s);
    }
    if (steps.empty()) return false;
    if (need_mul && (!in_xmm_pool512(c.seq1) || !in_xmm_pool512(c.seq2))) return false;
    if (need_div && !in_xmm_pool512(c.seq1)) return false;
    if (!iaccs.empty() && !in_xmm_pool512(c.hscr)) return false;

    std::vector<MReg> bcast;
    for (VReg v : *c.uniq_inv) {
        auto it = c.inv_reg->find(v);
        if (it == c.inv_reg->end() || !in_xmm_pool512(it->second)) return false;
        bcast.push_back(it->second);
    }

    // ── 2) 发射 ─────────────────────────────────────────────────────
    const std::string v8 = fresh_label("vect8");
    *vexit = fresh_label("vectexit512");
    if (std::getenv("PYADAMAS_VECT_DBG"))
        std::fprintf(stderr, "[vect] avx512 8-lane (steps=%zu reds=%zu inv=%zu)\n",
                     steps.size(), iaccs.size(), bcast.size());
    comment("VECT AVX512 8-lane: int map/reduction, 运行时派发 pa_cpu_avx512");
    line("cmpl $0, pa_cpu_avx512(%rip)");
    emit_jmp(MOp::kJe, fallback);
    // 不足 8 个元素 → 交给 AVX2 4-lane（它自带入口守卫）。
    emit2(MOp::kLeaq, op_mem(c.jreg, 7), kRax);
    emit2(MOp::kCmpq, c.n_op, kRax);
    emit_jmp(MOp::kJge, fallback);
    for (MReg r : bcast) line("vpbroadcastq " + xr512(r) + ", " + zr512(r));
    if (!iaccs.empty()) {
        // 累加器初值：低 128 位 = [槽前值, 0]（SSE2 前奏已铺好），高 384 位必须
        // 清零 —— 初值只能加一次，不能广播成 8 份。先清 ymm scratch，再
        // 保留低 128 插入高 128，最后把高 256 清零。
        line("vpxorq " + yr512(c.hscr) + ", " + yr512(c.hscr) + ", " + yr512(c.hscr));
        for (MReg r : iaccs) {
            line("vinserti128 $1, " + xr512(c.hscr) + ", " + yr512(r) + ", " + yr512(r));
            line("vinserti64x4 $1, " + yr512(c.hscr) + ", " + zr512(r) + ", " + zr512(r));
        }
    }
    label(v8);
    for (const Step& s : steps) {
        switch (s.kind) {
            case Step::Load:
                line("vmovupd " + mem512(s.off * 8, s.base, c.jreg, 8) + ", " + zr512(s.dst));
                break;
            case Step::Add:
                line("vpaddq " + zr512(s.b) + ", " + zr512(s.a) + ", " + zr512(s.dst));
                break;
            case Step::Sub:
                line("vpsubq " + zr512(s.b) + ", " + zr512(s.a) + ", " + zr512(s.dst));
                break;
            case Step::Mul: {
                line("vmovdqa64 " + zr512(s.b) + ", " + zr512(c.seq1));
                line("vpsrlq $32, " + zr512(c.seq1) + ", " + zr512(c.seq1));
                line("vpmuludq " + zr512(s.a) + ", " + zr512(c.seq1) + ", " + zr512(c.seq1));
                line("vmovdqa64 " + zr512(s.a) + ", " + zr512(c.seq2));
                line("vpsrlq $32, " + zr512(c.seq2) + ", " + zr512(c.seq2));
                line("vpmuludq " + zr512(s.b) + ", " + zr512(c.seq2) + ", " + zr512(c.seq2));
                line("vpaddq " + zr512(c.seq2) + ", " + zr512(c.seq1) + ", " + zr512(c.seq1));
                line("vpsllq $32, " + zr512(c.seq1) + ", " + zr512(c.seq1));
                line("vpmuludq " + zr512(s.b) + ", " + zr512(s.a) + ", " + zr512(s.dst));
                line("vpaddq " + zr512(c.seq1) + ", " + zr512(s.dst) + ", " + zr512(s.dst));
                break;
            }
            case Step::Div: {
                if (s.sh == 0) {
                    line("vmovdqa64 " + zr512(s.a) + ", " + zr512(s.dst));
                    break;
                }
                line("vpsrad $31, " + zr512(s.a) + ", " + zr512(c.seq1));
                line("vpshufd $245, " + zr512(c.seq1) + ", " + zr512(c.seq1));
                line("vpsllq $" + std::to_string(64 - s.sh) + ", " + zr512(c.seq1) + ", " +
                     zr512(c.seq1));
                line("vpsrlq $" + std::to_string(s.sh) + ", " + zr512(s.a) + ", " + zr512(s.dst));
                line("vporq " + zr512(c.seq1) + ", " + zr512(s.dst) + ", " + zr512(s.dst));
                break;
            }
            case Step::Mod:
                if (s.sh == 0) {
                    line("vpxorq " + zr512(s.dst) + ", " + zr512(s.dst) + ", " + zr512(s.dst));
                    break;
                }
                line("vpsllq $" + std::to_string(64 - s.sh) + ", " + zr512(s.a) + ", " + zr512(s.dst));
                line("vpsrlq $" + std::to_string(64 - s.sh) + ", " + zr512(s.dst) + ", " + zr512(s.dst));
                break;
            case Step::Store:
                line("vmovupd " + zr512(s.src) + ", " + mem512(s.off * 8, s.base, c.jreg, 8));
                break;
            case Step::Red:
                line("vpaddq " + zr512(s.expr) + ", " + zr512(s.src) + ", " + zr512(s.src));
                break;
        }
    }
    emit_imm(MOp::kAddq, 8, c.jreg);
    if (c.j_stack) emit2(MOp::kMovq, c.jreg, c.jloc);
    emit2(MOp::kLeaq, op_mem(c.jreg, 7), kRax);
    emit2(MOp::kCmpq, c.n_op, kRax);
    emit_jmp(MOp::kJl, v8);
    // 出口折叠：zmm → ymm（高低 256 相加）→ xmm（高低 128 相加）→ SSE2 水平求和。
    for (MReg r : iaccs) {
        line("vextracti64x4 $1, " + zr512(r) + ", " + yr512(c.hscr));
        line("vpaddq " + yr512(c.hscr) + ", " + yr512(r) + ", " + yr512(r));
        line("vextracti128 $1, " + yr512(r) + ", " + xr512(c.hscr));
        line("vpaddq " + xr512(c.hscr) + ", " + xr512(r) + ", " + xr512(r));
    }
    line("vzeroupper");
    emit_jmp(MOp::kJmp, *vexit);
    return true;
}


// ── AVX-512F 8-lane 浮点 map（0.748）────────────────────────────────
//
// 只做**纯 map**循环（Load / float Bin / Store，无归约、无 Cmp、无跨步）：
// 逐元素运算相互独立，8 lane 与标量/2-lane 逐位一致（IEEE 语义不变）。
// 浮点归约仍只在 SSE2 2-lane（保序），不进这里。
bool AsmGen::vect_avx512f_emit(const VAvx2Ctx& c, std::string* vexit,
                               const std::string& fallback) {
    if (vexit == nullptr || !avx512_compile_on()) return false;
    if (c.body == nullptr || c.role == nullptr || c.acc == nullptr ||
        c.acc_at == nullptr || c.bases == nullptr || c.reds == nullptr ||
        c.xmm_of == nullptr || c.uniq_inv == nullptr || c.inv_reg == nullptr ||
        c.kcoefs == nullptr || c.kreg == nullptr || c.vec == nullptr)
        return false;
    if (!gpr_scratch_ok512(c.jreg) || c.jreg == kRax) return false;
    if (c.has_j) return false;
    if (c.has_stride) return false;               // 跨步写不在 8-lane 浮点 map 范围
    if (!c.reds->empty()) return false;           // 浮点归约必须保序
    for (int64_t co : *c.kcoefs)
        if (co != 1) return false;
    // R18：派发失败的目标可以是 AVX2 4-lane 浮点入口（链式回退）；空串表示
    // 直接回 SSE2 2-lane 循环。
    const std::string& fb = fallback.empty() ? *c.vec : fallback;

    struct FStep {
        enum Kind : uint8_t { Load, Add, Sub, Mul, Div, Store } kind = Load;
        MReg dst = kMRegNone, a = kMRegNone, b = kMRegNone, src = kMRegNone;
        MReg base = kMRegNone;
        int64_t off = 0;
    };
    std::vector<FStep> steps;
    for (size_t i = 0; i < c.body->size(); ++i) {
        const Inst& in = (*c.body)[i];
        const int at = (*c.acc_at)[i];
        FStep s;
        switch ((*c.role)[i]) {
            case VRole::Skip: continue;
            case VRole::Load: {
                if (at < 0 || static_cast<size_t>(at) >= c.acc->size()) return false;
                const VAccess& a = (*c.acc)[static_cast<size_t>(at)];
                if (a.coef != 1 || a.off < 0 || a.off > kAffMaxOff) return false;
                if (a.bidx < 0 || static_cast<size_t>(a.bidx) >= c.bases->size()) return false;
                TypePtr t = ty_of(in.dst);
                if (!t || t->kind != TyKind::Float) return false;
                s.kind = FStep::Load;
                s.base = (*c.bases)[static_cast<size_t>(a.bidx)].reg;
                s.off = a.off;
                s.dst = (*c.xmm_of)(in.dst);
                if (!gpr_scratch_ok512(s.base) || !in_xmm_pool512(s.dst)) return false;
                break;
            }
            case VRole::Bin: {
                if (in.op == IrOp::Convert) return false;
                TypePtr td = ty_of(in.dst), ta = ty_of(in.a), tb = ty_of(in.b);
                if (!td || td->kind != TyKind::Float || !ta || ta->kind != TyKind::Float ||
                    !tb || tb->kind != TyKind::Float)
                    return false;
                switch (in.bop) {
                    case BinKind::Add: s.kind = FStep::Add; break;
                    case BinKind::Sub: s.kind = FStep::Sub; break;
                    case BinKind::Mul: s.kind = FStep::Mul; break;
                    case BinKind::Div: s.kind = FStep::Div; break;
                    default: return false;
                }
                s.dst = (*c.xmm_of)(in.dst);
                s.a = (*c.xmm_of)(in.a);
                s.b = (*c.xmm_of)(in.b);
                if (!in_xmm_pool512(s.dst) || !in_xmm_pool512(s.a) || !in_xmm_pool512(s.b))
                    return false;
                break;
            }
            case VRole::MapStore: {
                if (at < 0 || static_cast<size_t>(at) >= c.acc->size()) return false;
                const VAccess& a = (*c.acc)[static_cast<size_t>(at)];
                if (a.coef != 1 || a.off < 0 || a.off > kAffMaxOff) return false;
                if (a.bidx < 0 || static_cast<size_t>(a.bidx) >= c.bases->size()) return false;
                TypePtr tc = ty_of(in.c);
                if (!tc || tc->kind != TyKind::Float) return false;
                s.kind = FStep::Store;
                s.src = (*c.xmm_of)(in.c);
                s.base = (*c.bases)[static_cast<size_t>(a.bidx)].reg;
                s.off = a.off;
                if (!gpr_scratch_ok512(s.base) || !in_xmm_pool512(s.src)) return false;
                break;
            }
            default: return false;
        }
        steps.push_back(s);
    }
    if (steps.empty()) return false;

    std::vector<MReg> bcast;
    for (VReg v : *c.uniq_inv) {
        auto it = c.inv_reg->find(v);
        if (it == c.inv_reg->end() || !in_xmm_pool512(it->second)) return false;
        TypePtr t = ty_of(v);
        if (!t || t->kind != TyKind::Float) return false;   // 整数不变量在纯浮点 map 里用不到
        bcast.push_back(it->second);
    }

    const std::string v8 = fresh_label("vect8f");
    *vexit = fresh_label("vectexit512f");
    if (std::getenv("PYADAMAS_VECT_DBG"))
        std::fprintf(stderr, "[vect] avx512f 8-lane float map (steps=%zu inv=%zu)\n",
                     steps.size(), bcast.size());
    comment("VECT AVX512F 8-lane: float map, 运行时派发 pa_cpu_avx512");
    line("cmpl $0, pa_cpu_avx512(%rip)");
    emit_jmp(MOp::kJe, fb);
    emit2(MOp::kLeaq, op_mem(c.jreg, 7), kRax);
    emit2(MOp::kCmpq, c.n_op, kRax);
    emit_jmp(MOp::kJge, fb);
    for (MReg r : bcast) line("vbroadcastsd " + xr512(r) + ", " + zr512(r));
    label(v8);
    for (const FStep& s : steps) {
        switch (s.kind) {
            case FStep::Load:
                line("vmovupd " + mem512(s.off * 8, s.base, c.jreg, 8) + ", " + zr512(s.dst));
                break;
            case FStep::Add:
                line("vaddpd " + zr512(s.b) + ", " + zr512(s.a) + ", " + zr512(s.dst));
                break;
            case FStep::Sub:
                line("vsubpd " + zr512(s.b) + ", " + zr512(s.a) + ", " + zr512(s.dst));
                break;
            case FStep::Mul:
                line("vmulpd " + zr512(s.b) + ", " + zr512(s.a) + ", " + zr512(s.dst));
                break;
            case FStep::Div:
                line("vdivpd " + zr512(s.b) + ", " + zr512(s.a) + ", " + zr512(s.dst));
                break;
            case FStep::Store:
                line("vmovupd " + zr512(s.src) + ", " + mem512(s.off * 8, s.base, c.jreg, 8));
                break;
        }
    }
    emit_imm(MOp::kAddq, 8, c.jreg);
    if (c.j_stack) emit2(MOp::kMovq, c.jreg, c.jloc);
    emit2(MOp::kLeaq, op_mem(c.jreg, 7), kRax);
    emit2(MOp::kCmpq, c.n_op, kRax);
    emit_jmp(MOp::kJl, v8);
    line("vzeroupper");
    emit_jmp(MOp::kJmp, *vexit);
    return true;
}

}  // namespace pyadamas
